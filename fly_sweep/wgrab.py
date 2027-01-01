# -*- coding: utf-8 -*-
"""wgrab.py —— 遮挡无关抓屏层（第一层：只换抓屏，不动输入）
=================================================================
问题：旧实现（win_lock.grab_client / wlock.grab）用 BitBlt 从「屏幕 DC」取客户区，
      一旦游戏被 Edge / Marvis 等窗口盖住，取回来的是**遮挡窗口的画面**，
      下游表现就是「小地图不可见」「抓屏失败」「红线识别乱飞」。
      实测：游戏被 Marvis 盖住时 BitBlt 拿到的是 Marvis 界面（与前台画面平均差 153/255）。

方案：优先 PrintWindow(hwnd, hdc, PW_RENDERFULLCONTENT=2)
      —— 让 DWM 从该窗口自己的重定向表面取帧，被其它窗口遮挡也能拿到游戏画面。
      实测（AzurPromilia 1600x900 窗口化）：遮挡下 5/5 帧有效，单帧 38.8ms（BitBlt 33.5ms）。
      实测限制：窗口**最小化**时客户区为 0、取不到帧 → 直接判失败，不做无意义重试。

安全策略（关键）：
      PrintWindow 失败后**只在窗口确实位于前台时**才回退 BitBlt；
      后台被遮挡时绝不回退 —— 宁可返回 None 让调用方判「抓屏失败」，
      也不要把别的窗口画面当成游戏画面喂给识别，避免在错帧上继续动作。

用法：
    import wgrab
    arr, meta = wgrab.capture(hwnd)        # arr: BGR ndarray 或 None
    img = wgrab.grab(hwnd)                 # 只要图（失败返回 None）
    wgrab.set_mode("printwindow")          # 强制策略："auto"(默认) / "printwindow" / "bitblt"
    wgrab.stats()                          # 计数：pw_ok / pw_blank / fallback / fail
"""
import ctypes
import ctypes.wintypes as wt
import os
import threading
import time

# ★ F310（2026-12-17 老板「三合一 / 一图三进程共用」）：跨进程共享帧总线。
#   抓帧成功即登记一次，其它进程（助手界面 UI 雷达、闪光现场探测）可直接读同一张图，
#   不再各自 PrintWindow。导入失败（老环境 / 文件缺失）时静默降级为 F278 的进程内共享。
try:
    import frame_bus as _BUS
except Exception:
    _BUS = None

u32 = ctypes.windll.user32
g32 = ctypes.windll.gdi32
u32.SetProcessDPIAware()

PW_RENDERFULLCONTENT = 0x00000002
SRCCOPY = 0x00CC0020
SW_RESTORE = 9

# 空白判定阈值：整屏单色（std 极小）视为取帧失败
BLANK_STD = 1.0

_MODE = "auto"

# ══════════════════════════════════════════════════════════════════════════
# ★ F301（2026-12-16 老板「1，索引，实行D方案，测试下」）：抓帧锁从**进程内**
#   threading.Lock 升级为**跨进程**命名互斥。
#   病根（F297 取证）：UI 雷达线程在 `助手界面.pyw`（独立进程，subprocess.Popen 起
#   fly_sweep.py）、主链、助手闪光线程三方各持一把**自己进程的** threading.Lock，
#   谁也管不到谁，于是并发对同一 hwnd 调 PrintWindow → 稳定 ret=0 空帧。
#   F297 只能用"UI 让位"回避，代价是 UI 20s 后丢人物点（F299 也只是读文件续命）。
#   本方案让三方**排队**而不是让位：内层线程锁保证同进程线程序，外层命名互斥保证跨进程序。
#   实测排队代价（双进程并发 72 帧）：等锁 avg 2.8~3.9ms / max 54ms，
#   相对 UI 定位节拍 LOC_TICK_MS=1000 可忽略，不影响实时性。
MUTEX_NAME = "Local\\fly_sweep_wgrab_v1"   # 固定名：任何进程加载本模块都用同一把


class _XProcLock(object):
    """F301：跨进程抓帧互斥，接口与 threading.Lock 兼容（acquire/release/with）。

    语义不缩水：
      · 进程内：先拿 threading.Lock —— 同进程多线程必须串行；
      · 跨进程：再拿 Windows 命名互斥 —— UI / 主链 / 闪光排队，不再并发打 PrintWindow。
      · 命名互斥创建失败时自动退化为纯进程内锁，绝不因锁机制本身阻断抓帧。

    关键防掉链子点：WAIT_ABANDONED(0x80) 必须当"已获得"处理。
      持锁进程崩溃时 Windows 把该互斥标记为 abandoned，若当失败处理，
      后续每次抓帧都会白等到超时 —— 那才是真正的掉链子。
    """

    WAIT_OBJECT_0 = 0x0
    WAIT_ABANDONED = 0x80

    def __init__(self, name=MUTEX_NAME):
        self._t = threading.Lock()
        self._name = name
        self._h = None
        self._held = False
        self._abandoned = 0
        self._create()

    def _create(self):
        # 紧急回滚开关：设环境变量 FLY_WGRAB_NOXPROC=1 → 只保留进程内锁（F301 之前的老行为），
        # 不用改代码、不用回滚文件，便于现场 A/B 与出事止损。
        if os.environ.get("FLY_WGRAB_NOXPROC", "") == "1":
            self._h = None
            return
        try:
            k32 = ctypes.windll.kernel32
            k32.CreateMutexW.restype = ctypes.c_void_p
            k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
            k32.WaitForSingleObject.restype = ctypes.c_uint32
            k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
            k32.ReleaseMutex.restype = ctypes.c_int
            k32.ReleaseMutex.argtypes = [ctypes.c_void_p]
            h = k32.CreateMutexW(None, 0, self._name)
            self._h = int(h) if h else None
        except Exception:
            self._h = None

    def acquire(self, blocking=True, timeout=-1):
        t0 = time.time()
        if timeout is None or timeout < 0:
            ok = self._t.acquire(True)
            left = -1.0
        else:
            ok = self._t.acquire(True, float(timeout))
            left = float(timeout) - (time.time() - t0)
        if not ok:
            return False
        if not self._h:
            self._held = False
            return True
        if left is None or left < 0:
            ms = 0xFFFFFFFF
        else:
            ms = int(max(0.0, left) * 1000.0)
        try:
            r = ctypes.windll.kernel32.WaitForSingleObject(self._h, ms)
        except Exception:
            r = self.WAIT_OBJECT_0
        if r == self.WAIT_OBJECT_0:
            self._held = True
            return True
        if r == self.WAIT_ABANDONED:
            # 上一持有者进程已崩溃，锁归本进程
            self._abandoned += 1
            self._held = True
            return True
        self._held = False
        try:
            self._t.release()
        except Exception:
            pass
        return False

    def release(self):
        if self._h and self._held:
            try:
                ctypes.windll.kernel32.ReleaseMutex(self._h)
            except Exception:
                pass
            self._held = False
        try:
            self._t.release()
        except Exception:
            pass

    def locked(self):
        return self._held or self._t.locked()

    def info(self):
        return {"mutex": self._name, "cross_proc": bool(self._h),
                "handle": self._h, "abandoned": self._abandoned,
                "held": self._held}

    def __enter__(self):
        self.acquire()
        return self

    def __exit__(self, *a):
        self.release()
        return False


_LOCK = _XProcLock()
# ★ F275（2026-12-14 老板「UI 定位刷新停摆」）：抓帧锁原来是裸 threading.Lock()，
#   acquire 不带超时。定位线程、UI 现场闪光探测（F257）、fly_sweep 主循环三方共用这一把锁，
#   只要有一方在锁内卡住（PrintWindow/BitBlt 卡在驱动里、窗口被挂起），其余调用全部无限阻塞，
#   线程停在 "alive 但永远等锁" 状态 —— 界面定位从此不再刷新（实测 40s 零像素差异）。
#   改成带超时：等不到就判这次抓帧失败并返回 meta.reason，绝不无限排队。
LOCK_TIMEOUT = 3.0
# ★ F277（2026-12-14）：F276 的"租约强制收回"已撤除 —— 见 _capture 内注释。
#   保留 _LOCK_HELD 仅用于把"另一线程持锁多久"写进 meta.reason 便于取证；
#   LOCK_LEASE_MAX / fail_lease_stolen 仅作历史统计字段保留，不再有强制收回行为。
LOCK_LEASE_MAX = 8.0
_LOCK_HELD = [0.0]        # 当前持锁者开始时间（0.0 = 无人持有）
_CACHE = {}      # (w, h) -> {"hdc":, "mdc":, "bmp":}
_STATS = {"pw_ok": 0, "pw_blank": 0, "fallback_bitblt": 0,
          "fail_minimized": 0, "fail_blank": 0, "fail_nohwnd": 0,
          "fail_lockbusy": 0, "fail_lease_stolen": 0, "share_hit": 0}

# ★ F278（2026-12-14 老板「不会实时更新，只出现一个指针就不动了」）：
#   抓帧锁是全进程唯一的一把，主循环 / F257 现场闪光探测 / 界面跟随三方共用。
#   界面跟随原来"自己抢锁抓帧"，一轮最坏 6s 等锁 + 2.7s 匹配，刷新节奏被拖到 3~9s，
#   抢不到就退回旧坐标 → 指针定在原地。这里保存"最近一次成功抓到的帧"，
#   界面跟随（loose）直接吃它，一拍只要几十毫秒，完全绕开锁竞争。
#   只读共享、不改帧；strict（主循环/点击/传送）永远不用它，必须自己抓帧。
_LAST_FRAME = {"ts": 0.0, "hwnd": 0, "frame": None}


def _lease_log(msg):
    """租约相关日志：只写追加行，绝不因日志失败影响抓帧主链。"""
    try:
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "temp", "wgrab_lease.log")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), msg))
    except Exception:
        pass


class _BMIH(ctypes.Structure):
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32),
                ("biHeight", ctypes.c_int32), ("biPlanes", ctypes.c_uint16),
                ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32), ("biXPPM", ctypes.c_int32),
                ("biYPPM", ctypes.c_int32), ("biClrUsed", ctypes.c_uint32),
                ("biClrImportant", ctypes.c_uint32)]


def set_mode(mode):
    """auto = PrintWindow 优先；bitblt = 回到旧行为（应急回滚）。"""
    global _MODE
    if mode not in ("auto", "printwindow", "bitblt"):
        raise ValueError("mode 只能是 auto / printwindow / bitblt")
    _MODE = mode
    return _MODE


def mode():
    return _MODE


def stats():
    d = dict(_STATS)
    d["mode"] = _MODE
    # ★ F301：把跨进程锁状态一并吐出来，方便日志/自检确认"排队是否真的生效"
    try:
        d["lock"] = _LOCK.info()
    except Exception:
        d["lock"] = {}
    # ★ F310：把跨进程帧总线状态一并吐出来，一眼看出"别家抓的帧有没有真的被复用"。
    try:
        d["frame_bus"] = _BUS.info() if _BUS is not None else {"enabled": False}
    except Exception:
        d["frame_bus"] = {}
    return d


def reset_stats():
    for k in _STATS:
        _STATS[k] = 0


# ---------------------------------------------------------------- 基础
def client_size(hwnd):
    rc = wt.RECT()
    if not hwnd or not u32.GetClientRect(hwnd, ctypes.byref(rc)):
        return 0, 0
    return int(rc.right), int(rc.bottom)


def is_minimized(hwnd):
    return bool(u32.IsIconic(hwnd))


def in_foreground(hwnd):
    return u32.GetForegroundWindow() == hwnd


def window_rect(hwnd):
    """整窗矩形 (x, y, w, h)；失败返回 None。"""
    rc = wt.RECT()
    if not hwnd or not u32.GetWindowRect(hwnd, ctypes.byref(rc)):
        return None
    return int(rc.left), int(rc.top), int(rc.right - rc.left), int(rc.bottom - rc.top)


def client_offset(hwnd):
    """客户区原点相对窗口左上角的偏移 (dx, dy) —— 即边框宽与标题栏高。"""
    wr = window_rect(hwnd)
    pt = wt.POINT(0, 0)
    if wr is None or not u32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return None
    return int(pt.x) - wr[0], int(pt.y) - wr[1]


def _free(v):
    """释放一份 GDI 资源。"""
    try:
        g32.SelectObject(v["mdc"], v["old"])
    except Exception:
        pass
    try:
        g32.DeleteObject(v["bmp"])
    except Exception:
        pass
    try:
        g32.DeleteDC(v["mdc"])
    except Exception:
        pass
    try:
        u32.ReleaseDC(0, v["hdc"])
    except Exception:
        pass


def _resources(w, h):
    """按尺寸缓存 GDI 资源。

    ★ 必须支持多尺寸并存：PrintWindow 走整窗尺寸、BitBlt 走客户区尺寸，
      两种尺寸会交替出现；单尺寸缓存会导致每次切换都重建 GDI 资源。
    """
    cur = _CACHE.get((w, h))
    if cur:
        return cur
    while len(_CACHE) >= 4:                       # 超出上限时淘汰最早的一份
        _free(_CACHE.pop(next(iter(_CACHE))))
    hdc = u32.GetDC(0)
    mdc = g32.CreateCompatibleDC(hdc)
    bmp = g32.CreateCompatibleBitmap(hdc, w, h)
    old = g32.SelectObject(mdc, bmp)
    cur = {"hdc": hdc, "mdc": mdc, "bmp": bmp, "old": old}
    _CACHE[(w, h)] = cur
    return cur


def close():
    """释放缓存资源（进程退出前可调，不调也会随进程回收）。"""
    with _LOCK:
        for k in list(_CACHE.keys()):
            _free(_CACHE.pop(k))


def _read_raw(mdc, bmp, w, h):
    """取回 BGRX 原始缓冲（bytes），无 numpy 依赖。"""
    buf = ctypes.create_string_buffer(w * h * 4)
    bi = _BMIH()
    bi.biSize = ctypes.sizeof(_BMIH)
    bi.biWidth, bi.biHeight = w, -h
    bi.biPlanes, bi.biBitCount, bi.biCompression = 1, 32, 0
    g32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
    return buf.raw


def _raw_to_bgr(raw, w, h):
    """BGRX 原始缓冲 -> BGR ndarray。"""
    import numpy as np
    return np.frombuffer(raw, np.uint8).reshape(h, w, 4)[:, :, :3].copy()


def _is_blank_bgr(arr):
    if arr is None or arr.size == 0:
        return True
    return float(arr.std()) < BLANK_STD


def _is_blank_raw(raw, w, h):
    """空白帧判定（抽样）。

    ★ 空白检测只需判断"整幅几乎无内容"，不必对 5.76MB 全图算 std。
      按 ~2 万像素步长抽样，结果与全图 std 判据等价，但省掉 25~30ms/帧。
    """
    n = w * h
    if n <= 0:
        return True
    try:
        import numpy as np
        a = np.frombuffer(raw, np.uint8)
        if a.size < n * 4:
            return True
        step = max(1, n // 20000)
        idx = np.arange(0, n, step, dtype=np.int64) * 4
        s = a[np.concatenate((idx, idx + 1, idx + 2))]
        return float(s.std()) < BLANK_STD
    except Exception:
        return _is_blank_bgr(_raw_to_bgr(raw, w, h))


# ---------------------------------------------------------------- 两种取帧
def _printwindow_raw(hwnd, w, h):
    """PrintWindow 以【整窗尺寸】抓取，再裁出客户区 (w x h)。

    ★ 关键修正：PrintWindow 的绘制原点永远是窗口左上角 (0, 0)，不是客户区原点。
      若直接拿客户区尺寸去建 bitmap，抓到的其实是"整窗内容的左上角一块"，
      结果整体偏移 (边框宽, 标题栏高) —— 实测 1600x900 客户区的窗口偏移 (8, 31) px，
      会让所有按像素坐标的识别、裁剪、点击全部错位。
      裁剪偏移在运行时从 GetWindowRect / ClientToScreen 实测，不写死。
    """
    wr = window_rect(hwnd)
    off = client_offset(hwnd)
    if wr is None or off is None:
        return 0, b""
    ww, wh = wr[2], wr[3]
    ox, oy = off
    if ww < w or wh < h or ox < 0 or oy < 0 or ox + w > ww or oy + h > wh:
        return 0, b""                       # 几何关系异常，交给上层回退
    res = _resources(ww, wh)
    ret = u32.PrintWindow(hwnd, res["mdc"], PW_RENDERFULLCONTENT)
    if not ret:
        return 0, b""
    full = _read_raw(res["mdc"], res["bmp"], ww, wh)
    if ox == 0 and oy == 0 and ww == w and wh == h:
        return int(ret), full               # 无边框窗口，无需裁剪
    try:                                    # numpy 可用时一次切完（快 ~10 倍）
        import numpy as np
        arr = np.frombuffer(full, np.uint8).reshape(wh, ww, 4)[oy:oy + h, ox:ox + w]
        return int(ret), np.ascontiguousarray(arr).tobytes()
    except Exception:
        pass
    src_stride = ww * 4                     # 无 numpy 时逐行裁
    dst_stride = w * 4
    out = bytearray(dst_stride * h)
    for row in range(h):
        s0 = (oy + row) * src_stride + ox * 4
        out[row * dst_stride:(row + 1) * dst_stride] = full[s0:s0 + dst_stride]
    return int(ret), bytes(out)


def _bitblt_raw(hwnd, w, h):
    pt = wt.POINT(0, 0)
    if not u32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return 0, b""
    res = _resources(w, h)
    g32.BitBlt(res["mdc"], 0, 0, w, h, res["hdc"], int(pt.x), int(pt.y), SRCCOPY)
    return 1, _read_raw(res["mdc"], res["bmp"], w, h)


# ---------------------------------------------------------------- 抓帧源钉死自愈
# ★ F280（2026-12-14 老板「UI 地图只有一个指针，不会再动」）：
#   现场实测：界面进程每 2s 成功"定位"一次，写进 temp/live_pos.json 的
#   x / y / heading / score 四个字段**逐位完全相同**（956.0 / 6674.0 /
#   82.2544176009217 / 0.911），只有 ts 在跳；同一时刻用独立进程抓帧，
#   帧间差异 57%~99%，说明游戏画面在动、只有界面抓到的那张图不动。
#   PrintWindow 对 GPU 直绘 / 处于后台的窗口会持续返回同一份旧内容，
#   于是 Tracker 每拍都在同一帧上收敛到同一个点 —— 界面上就是一个钉死的指针。
#   这里加"帧签名"哨兵：连续 STILL_S 秒签名一字节不差就判抓帧源疑似钉死，
#   上报给调用方（界面明示 + 强制换后端重抓），不再让死帧冒充实时。
STILL_S = 4.0                 # 秒：签名完全不变超过这么久算"画面钉死"
_FRAME_WATCH = {"sig": None, "since": 0.0, "still": False, "still_s": 0.0,
                "rotations": 0}


def frame_sig(arr):
    """取一张图的 12x16 抽样签名（不依赖 cv2，纯 python，成本可忽略）。"""
    try:
        h, w = int(arr.shape[0]), int(arr.shape[1])
        if h <= 0 or w <= 0:
            return None
        out = bytearray()
        for i in range(12):
            y = min(h - 1, int(h * (i + 0.5) / 12.0))
            row = arr[y]
            for j in range(16):
                x = min(w - 1, int(w * (j + 0.5) / 16.0))
                out.append(int(row[x][0]))
        return bytes(out)
    except Exception:
        return None


def notice_frame(arr):
    """登记一帧的签名，返回 {"still": bool, "still_s": 秒, "still_n": 次数}。

    still=True 表示这份帧内容和 STILL_S 秒前完全一致 —— 抓帧源没在动。
    """
    sig = frame_sig(arr)
    now = time.time()
    if sig is None:
        return {"still": False, "still_s": 0.0, "still_n": 0}
    if sig != _FRAME_WATCH["sig"]:
        _FRAME_WATCH["sig"] = sig
        _FRAME_WATCH["since"] = now
        _FRAME_WATCH["still"] = False
        _FRAME_WATCH["still_s"] = 0.0
        return {"still": False, "still_s": 0.0, "still_n": 0}
    hold = now - float(_FRAME_WATCH["since"] or now)
    _FRAME_WATCH["still_s"] = hold
    _FRAME_WATCH["still"] = hold >= STILL_S
    return {"still": _FRAME_WATCH["still"], "still_s": round(hold, 1), "still_n": 0}


def still_state():
    """当前是否判定为"抓帧源钉死"，以及已持续多少秒。"""
    return bool(_FRAME_WATCH["still"]), round(float(_FRAME_WATCH["still_s"]), 1)


def rotate_mode():
    """F280：钉死时把抓帧后端轮换一次（auto → bitblt → printwindow → auto）。

    PrintWindow 卡在旧内容时，换成前台屏幕拷贝往往能拿到真画面；屏幕拷贝被遮挡
    会自动失败（调用方照常按抓帧失败处理），不会拿错图冒充。
    """
    global _MODE
    order = ["auto", "bitblt", "printwindow"]
    try:
        cur = _MODE if _MODE in order else "auto"
        _MODE = order[(order.index(cur) + 1) % len(order)]
    except Exception:
        _MODE = "auto"
    _FRAME_WATCH["rotations"] = int(_FRAME_WATCH.get("rotations", 0)) + 1
    return _MODE


# ---------------------------------------------------------------- 对外主入口
def _capture(hwnd, mode_override=None, lock_wait=None):
    """抓客户区，返回 (arr_bgr 或 None, meta dict)。

    meta: src(printwindow/bitblt/None) / ok / blank / minimized / occluded /
          size / ms / reason

    lock_wait（F277）：本次取锁最多等几秒，None=用默认 LOCK_TIMEOUT。
      只给界面跟随通道用（那里等得起，一秒一拍、后台线程）；
      fly_sweep 主循环与 capture_raw 的默认行为保持 3s 快速失败，节奏不变。
    """
    t0 = time.perf_counter()
    md = mode_override or _MODE
    wait = LOCK_TIMEOUT if lock_wait is None else max(0.1, float(lock_wait))
    meta = {"src": None, "ok": False, "blank": False, "minimized": False,
            "occluded": False, "size": None, "ms": 0.0, "reason": ""}

    # ★ F275：带超时取锁，取不到就立刻返回失败（调用方按"这次抓帧失败"处理，可重试）。
    # ★ F277（2026-12-14）：撤掉 F276 的"租约强制收回"。跨线程 release 别人的 Lock
    #   会让两个线程同时进临界区做 PrintWindow，反而更卡、还可能出现空帧风暴；
    #   而且原持锁线程在 finally 里会再 release 一次，锁状态彻底错乱。
    #   改为按调用方给的时间窗等待：主循环 3s（快速失败不拖节奏），界面跟随 6s（等得起）。
    if not _LOCK.acquire(timeout=wait):
        age = time.time() - _LOCK_HELD[0] if _LOCK_HELD[0] else -1.0
        _STATS["fail_lockbusy"] += 1
        meta["reason"] = ("F301 抓帧锁等待超时 %.1fs（另一抓帧方持锁 %.1fs，"
                          "跨进程序已生效=%s，仍在正常抓帧）"
                          % (wait, max(0.0, age), bool(_LOCK._h)))
        meta["ms"] = (time.perf_counter() - t0) * 1000.0
        return None, 0, 0, meta
    _LOCK_HELD[0] = time.time()
    try:
        if not hwnd or not u32.IsWindow(hwnd):
            _STATS["fail_nohwnd"] += 1
            meta["reason"] = "窗口句柄无效"
            meta["ms"] = (time.perf_counter() - t0) * 1000.0
            return None, 0, 0, meta

        w, h = client_size(hwnd)
        meta["size"] = (w, h)
        occluded = not in_foreground(hwnd)
        meta["occluded"] = occluded
        if w <= 0 or h <= 0 or is_minimized(hwnd):
            _STATS["fail_minimized"] += 1
            meta["minimized"] = is_minimized(hwnd)
            meta["reason"] = "窗口已最小化或客户区为 0（DrawFrame 无内容，抓不到）"
            meta["ms"] = (time.perf_counter() - t0) * 1000.0
            return None, w, h, meta

        if md in ("auto", "printwindow"):
            ret, raw = _printwindow_raw(hwnd, w, h)
            if ret != 0 and not _is_blank_raw(raw, w, h):
                _STATS["pw_ok"] += 1
                meta.update(src="printwindow", ok=True)
                meta["ms"] = (time.perf_counter() - t0) * 1000.0
                return raw, w, h, meta
            meta["blank"] = True
            _STATS["pw_blank"] += 1
            meta["reason"] = "PrintWindow 返回空帧（ret=%d）" % ret
            if md == "printwindow":
                _STATS["fail_blank"] += 1
                meta["ms"] = (time.perf_counter() - t0) * 1000.0
                return None, w, h, meta

        # 回退：只有窗口确实在前台，屏幕拷贝才等于游戏画面
        if occluded and md != "bitblt":
            _STATS["fail_blank"] += 1
            meta["reason"] = (meta["reason"] or "取帧失败") + "；窗口被遮挡，拒绝用屏幕拷贝（会拿到遮挡窗口画面）"
            meta["ms"] = (time.perf_counter() - t0) * 1000.0
            return None, w, h, meta

        ret, raw = _bitblt_raw(hwnd, w, h)
        if raw and not _is_blank_raw(raw, w, h):
            _STATS["fallback_bitblt"] += 1
            meta.update(src="bitblt", ok=True)
            # ★ F346（2026-12-20）：BitBlt 回退拿到有效帧后**必须复位 blank**。
            #   上面 PrintWindow 空帧分支会把 meta["blank"] 置 True，回退成功把它
            #   冲掉；而 win_lock._capture_retry 用的是
            #   `if raw and w > 0 and h > 0 and not meta.get("blank")`，
            #   blank 残留 True 就把这张好帧判成失败 → 3 次重试全废 → CAPTURE_FAIL。
            #   现场（07:40 老板手动切入游戏后）：PrintWindow 恒 ret=0，BitBlt 实际
            #   成功（src=bitblt、帧方差正常），却连刷 CAPTURE_FAIL 导致进程秒退。
            #   注意：本函数全部失败分支仍然保留 blank=True（语义不变）。
            meta["blank"] = False
            meta["reason"] = ""
            meta["ms"] = (time.perf_counter() - t0) * 1000.0
            return raw, w, h, meta

        _STATS["fail_blank"] += 1
        meta["blank"] = True
        meta["reason"] = (meta["reason"] or "") + "；BitBlt 也为空"
        meta["ms"] = (time.perf_counter() - t0) * 1000.0
        return None, w, h, meta
    finally:
        # ★ F275：任何分支（含异常）都必须释放锁，否则一次异常就把抓帧链永久锁死。
        # ★ F276：同时清租约时间戳，避免正常路径把下一次超时误判成"持锁卡死"。
        _LOCK_HELD[0] = 0.0
        try:
            _LOCK.release()
        except Exception:
            pass


def capture_raw(hwnd, mode_override=None):
    """抓客户区，返回 (BGRX raw bytes 或 None, w, h, meta)。不需要 numpy 的调用方用这个。"""
    return _capture(hwnd, mode_override)


def capture(hwnd, mode_override=None, lock_wait=None):
    """抓客户区，返回 (BGR ndarray 或 None, meta)。失败时 arr 为 None，调用方按抓屏失败处理。

    lock_wait（F277）：本次取锁最多等几秒，None=用默认 LOCK_TIMEOUT(3s)。
    """
    raw, w, h, meta = _capture(hwnd, mode_override, lock_wait)
    if not raw:
        return None, meta
    arr = _raw_to_bgr(raw, w, h)
    # ★ F278：把这次成功帧登记为"最近帧"，供界面跟随通道共享（见 share_frame）。
    try:
        _LAST_FRAME["ts"] = time.time()
        _LAST_FRAME["hwnd"] = int(hwnd or 0)
        _LAST_FRAME["frame"] = arr
    except Exception:
        pass
    # ★ F310：同一帧再登记到跨进程总线 —— 别的进程（UI 雷达 / 闪光探测）由此直接复用，
    #   不必再调 PrintWindow。发布失败不影响本次抓帧结果（已拿到的 arr 照常返回）。
    if _BUS is not None:
        try:
            _BUS.publish(arr, hwnd=int(hwnd or 0))
        except Exception:
            pass
    # ★ F280：登记帧签名，让调用方能看出"图是不是一直在重复同一张"。
    try:
        meta["still"] = notice_frame(arr)
    except Exception:
        pass
    return arr, meta


def share_frame(hwnd=0, max_age=0.8):
    """F278 / F310：取最近一次**已成功抓到**的帧（任何线程、任何进程抓的都算）。

    返回 ndarray 副本（调用方可随意读写）或 None。约束：
      · hwnd 非 0 时必须与登记帧的窗口一致，绝不把别的窗口画面当成游戏帧；
      · 帧龄超过 max_age 秒视为过期，返回 None（宁可自己抓新的，也不拿旧帧冒充实时）；
      · 只读不抢锁 —— 这是它存在的意义：界面跟随不再进 _LOCK，不会拖慢也不会被拖慢。

    ★ F310：先看本进程 _LAST_FRAME（更快、零系统调用），未命中再读**跨进程**帧总线
      —— 主扫图进程抓的那一帧，UI 进程也能直接吃，这就是"一图三进程共用"。
    """
    f = _LAST_FRAME.get("frame")
    if f is not None:
        try:
            if not (hwnd and int(_LAST_FRAME.get("hwnd") or 0) != int(hwnd)):
                age = time.time() - float(_LAST_FRAME.get("ts") or 0.0)
                if 0.0 <= age <= float(max_age):
                    _STATS["share_hit"] = int(_STATS.get("share_hit", 0)) + 1
                    return f.copy()
        except Exception:
            pass
    if _BUS is not None:
        try:
            arr = _BUS.read(hwnd=int(hwnd or 0), max_age=float(max_age))
            if arr is not None:
                _STATS["share_hit"] = int(_STATS.get("share_hit", 0)) + 1
                _STATS["bus_hit"] = int(_STATS.get("bus_hit", 0)) + 1
                return arr
        except Exception:
            pass
    return None


def share_pair(hwnd=0, max_age=0.8):
    """F310：取 (当前帧, 上一帧, 帧号) —— 给**差分类**消费者用（闪光 `dd` 采样）。

    为什么必须给"上一帧"：三进程共用同一帧后，若消费者只拿 cur 与 cur 自己比，
    差分恒为 0，`sparkle_live.jsonl` 里的 `dd` 会集体失真（历史已出现 15 条 `dd=0`）。
    上一帧不可用（首帧 / 写者刚重启）时返回 (cur, None, seq)，调用方应按"本帧无差分"处理，
    不能拿别的东西凑。

    只读不抢锁，与 share_frame 同源：进程内 → 跨进程总线。
    """
    if _BUS is not None:
        try:
            cur, prev, seq = _BUS.read_pair(hwnd=int(hwnd or 0), max_age=float(max_age))
            if cur is not None:
                _STATS["share_hit"] = int(_STATS.get("share_hit", 0)) + 1
                _STATS["bus_pair"] = int(_STATS.get("bus_pair", 0)) + 1
                return cur, prev, seq
        except Exception:
            pass
    f = share_frame(hwnd, max_age)
    return f, None, 0


def share_age(hwnd=0):
    """F278：最近共享帧的年龄（秒）；无帧或窗口不符返回 None。只为取证用。"""
    try:
        f = _LAST_FRAME.get("frame")
        if f is None:
            return None
        if hwnd and int(_LAST_FRAME.get("hwnd") or 0) != int(hwnd):
            return None
        return time.time() - float(_LAST_FRAME.get("ts") or 0.0)
    except Exception:
        return None


def grab(hwnd, mode_override=None, lock_wait=None):
    """只要图像；失败返回 None（调用方应按「抓屏失败」处理，不要继续猜）。

    lock_wait（F277）：界面跟随通道用 6s —— 后台线程等得起，宁可多等一会儿
    也要拿到新帧；主循环不传，保持 3s 快速失败不拖节奏。
    """
    arr, _ = capture(hwnd, mode_override=mode_override, lock_wait=lock_wait)
    return arr


# ---------------------------------------------------------------- 自检
if __name__ == "__main__":
    import sys
    from PIL import Image

    title = sys.argv[1] if len(sys.argv) > 1 else "AzurPromilia"
    out = 0

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def cb(h, l):
        global out
        n = u32.GetWindowTextLengthW(h)
        if n:
            b = ctypes.create_unicode_buffer(n + 1)
            u32.GetWindowTextW(h, b, n + 1)
            if b.value == title:
                out = int(h)
        return True

    u32.EnumWindows(cb, 0)
    print("hwnd =", out, "前台 =", in_foreground(out))
    arr, meta = capture(out)
    print("meta =", meta)
    if arr is not None:
        Image.fromarray(arr[:, :, ::-1]).save("_wgrab_selftest.png")
        print("saved _wgrab_selftest.png", arr.shape)
    print("stats =", stats())
