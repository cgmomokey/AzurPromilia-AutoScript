# -*- coding: utf-8 -*-
"""窗口锁定层（参考蔚蓝助手/一条龙 ALAS 的框架）
================================================
一条龙的做法：启动时按标题找到游戏窗口 → 锁定句柄；之后**每次**动作前用
GetClientRect + ClientToScreen 实时取客户区屏幕框，客户区坐标 → 屏幕坐标换算，
截图只抓客户区。窗口被拖动、换分辨率、DPI 变化都不影响，因为换算永远基于当前帧的
客户区，而不是启动时记死的坐标。

本模块把之前散落的三套坐标（全屏截图坐标 / 客户区坐标 / 窗口矩形坐标）统一到
一个入口：
  lock(hwnd)            锁定句柄（一次），并在日志里留 "已锁定窗口 ... 客户区 WxH"
  ensure()              句柄失效（UI 重启、窗口重建）按标题重锁；找不到窗口返回 0
  client_rect()         (x, y, w, h) 客户区屏幕框，实时取
  to_screen(cx, cy)     客户区坐标 → 屏幕坐标（送 SendInput 用）
  to_client(sx, sy)     屏幕坐标 → 客户区坐标（画面上量到的点换算用）
  check_move()          客户区原点/尺寸有无变化，变了就重标定并记日志
  grab_client()         只抓客户区（RGB numpy），与 to_screen 同一坐标系
  save_client(path)     抓客户区并落盘（.jpg 走 PIL 压缩，否则手写 BMP）
  require()             强制前置：锁定有效才返回，否则抛 LockLost（取帧/点击唯一入口）
  to_screen_stable()    点击专用：换算前后各取一次客户区，原点漂移则抛 LockLost

加固约定（2026-12-05，对齐大肥鱼方案）：
  1) 未锁 / 锁失效 → 抛 LockLost，**绝不静默退回全屏坐标系**（那会把遮挡窗口当游戏画面）。
  2) 锁失效自动按标题重锁一次，记 LOCK_RELOCK；PID 变化视为锁失效。
  3) 取帧失败同后端重试 2 次（间隔 80ms），仍失败才报 CAPTURE_FAIL，禁止降级全屏。
  4) BitBlt 只在窗口未被遮挡时作应急，并做尺寸/空白/帧差三重校验。

约定：本模块不做"抢焦点"，前台守护仍由 win_guard 负责（失焦让位、超时停止）。
依赖：仅 ctypes；抓图时才需要 numpy / Pillow。
"""
import ctypes
import ctypes.wintypes as wt
import struct
import time

try:
    import wgrab as _wgrab          # 遮挡无关抓屏层（PrintWindow 优先）
except Exception:                   # 单独跑老脚本、wgrab 缺失时退回旧 BitBlt
    _wgrab = None

u32 = ctypes.windll.user32
g32 = ctypes.windll.gdi32
u32.SetProcessDPIAware()

GAME_TITLE = "AzurPromilia"

_logger = [None]        # 日志回调（由主脚本注入，例如 fly_sweep.log）


def set_logger(fn):
    """注入日志函数；不注入时退化为 print。"""
    _logger[0] = fn


def log(msg):
    fn = _logger[0]
    if fn is not None:
        try:
            fn(msg)
            return
        except Exception:
            pass
    print("[win_lock] %s" % msg, flush=True)


def _pid_of(hwnd):
    """取窗口所属进程 PID（0 = 取不到）。"""
    try:
        if not hwnd:
            return 0
        pid = wt.DWORD(0)
        u32.GetWindowThreadProcessId(wt.HWND(int(hwnd)), ctypes.byref(pid))
        return int(pid.value)
    except Exception:
        return 0


class LockLost(RuntimeError):
    """窗口锁定失效：未锁 / 窗口没了 / 客户区读不到 / 换算期间窗口在动。

    取帧与点击路径遇到它必须**失败退出**（由上层停机或重锁），禁止退回全屏坐标系。
    """

    def __init__(self, reason, hwnd=0, title="", detail=""):
        self.reason = reason or "unknown"
        self.hwnd = int(hwnd or 0)
        self.title = title or ""
        self.detail = detail or ""
        msg = "LOCK_LOST reason=%s hwnd=%d title=%s" % (self.reason, self.hwnd, self.title)
        if self.detail:
            msg += " detail=%s" % self.detail
        super(LockLost, self).__init__(msg)
        try:
            log(msg)
        except Exception:
            pass


class _BMIH(ctypes.Structure):
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32),
                ("biHeight", ctypes.c_int32), ("biPlanes", ctypes.c_uint16),
                ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32), ("biXPPM", ctypes.c_int32),
                ("biYPPM", ctypes.c_int32), ("biClrUsed", ctypes.c_uint32),
                ("biClrImportant", ctypes.c_uint32)]


class WinLock:
    """单个游戏窗口的锁定状态。"""

    def __init__(self, hwnd=None, title=GAME_TITLE):
        self.title = title
        self.hwnd = int(hwnd) if hwnd else 0
        self.pid = 0              # 锁定时窗口所属进程 PID（PID 变了 = 游戏重启，锁作废）
        self.locked_at = 0.0
        self.relocks = 0          # 重锁次数（句柄失效后按标题重建）
        self.moves = 0            # 客户区位置/尺寸变化次数
        self._rect = None         # 上次标定的客户区框 (x, y, w, h)
        self.moved_at = 0.0
        self._last_sample = None  # 最近一次成功帧的采样（BitBlt 应急的"同帧"校验用）
        if self.hwnd:
            self.lock(self.hwnd, verbose=False)

    # ---------------- 锁定 ----------------
    def alive(self):
        """句柄是否仍指向同一个有标题的窗口。
        UI 退了/窗口重建/PID 变了 → False（PID 校验：句柄被复用给别的进程也算失效）。"""
        if not self.hwnd:
            return False
        try:
            if not u32.IsWindow(self.hwnd):
                return False
            if u32.GetWindowTextLengthW(self.hwnd) <= 0:
                return False
            if self.pid and _pid_of(self.hwnd) != self.pid:
                return False
            return True
        except Exception:
            return False

    def find(self, title=None):
        """按标题找可见窗口，返回 hwnd（找不到返回 0）。"""
        title = title or self.title
        out = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
        def cb(h, l):
            if u32.IsWindowVisible(h):
                n = u32.GetWindowTextLengthW(h)
                if n:
                    b = ctypes.create_unicode_buffer(n + 1)
                    u32.GetWindowTextW(h, b, n + 1)
                    if b.value == title:
                        out.append(int(h))
            return True

        try:
            u32.EnumWindows(cb, 0)
        except Exception:
            return 0
        return out[0] if out else 0

    def lock(self, hwnd=None, verbose=True):
        """锁定窗口（hwnd 为空则按标题找）。返回锁定后的 hwnd，失败 0。"""
        new = int(hwnd) if hwnd else self.find()
        if not new:
            if verbose:
                log("未找到游戏窗口 %s，锁定失败" % self.title)
            return 0
        old = self.hwnd
        if old and old != new and verbose:
            log("窗口句柄变更 hwnd=%d → %d，已重新锁定" % (old, new))
        self.hwnd = new
        self.pid = _pid_of(new)
        self.locked_at = time.time()
        r = self.client_rect(pin=True)
        if verbose:
            if r:
                log("已锁定窗口 %s (hwnd=%d, 客户区 %dx%d @屏幕(%d,%d))"
                    % (self.title, self.hwnd, r[2], r[3], r[0], r[1]))
            else:
                log("已锁定窗口 %s (hwnd=%d, 客户区读取失败)" % (self.title, self.hwnd))
        return self.hwnd

    def ensure(self, verbose=True):
        """句柄失效就按标题重锁一次。返回可用 hwnd；窗口确实没了返回 0（交给 win_guard 停）。"""
        if self.alive():
            return self.hwnd
        self.relocks += 1
        prev = self.hwnd
        prev_pid = self.pid
        h = self.find()
        if not h:
            if verbose:
                log("游戏窗口已不存在（%s 未找到），锁定失效" % self.title)
            return 0
        self.hwnd = 0
        got = self.lock(h, verbose=verbose)
        if got:
            log("LOCK_RELOCK old=%d new=%d pid=%d" % (prev, got, self.pid))
            if prev_pid and prev_pid != self.pid:
                log("   PID 变化 %d → %d，按游戏重启处理，客户区已重新标定" % (prev_pid, self.pid))
        return got

    def require(self, verbose=False):
        """取帧 / 点击的唯一强制前置：锁定有效返回 hwnd，否则抛 LockLost。

        - 从未锁定（hwnd=0）→ LockLost(never_locked)，这是编程错误，不做"自动按标题找窗口"兜底；
        - 句柄失效（UI 重启/游戏重启）→ ensure() 重锁一次，成功后返回新 hwnd；
        - 重锁后仍不可用 → LockLost(window_gone)；
        - 客户区读不到 → LockLost(client_unreadable)。
        """
        if not self.hwnd:
            raise LockLost("never_locked", 0, self.title)
        if not self.alive():
            got = self.ensure(verbose=verbose)
            if not got:
                raise LockLost("window_gone", self.hwnd, self.title)
        r = self.client_rect()
        if not r:
            raise LockLost("client_unreadable", self.hwnd, self.title,
                           "最小化或客户区为 0")
        return self.hwnd

    # ---------------- 客户区 ----------------
    def client_rect(self, pin=False):
        """(x, y, w, h)：客户区左上角屏幕坐标 + 客户区尺寸。每次实时取，窗口拖哪都跟得上。"""
        if not self.hwnd:
            return None
        rc = wt.RECT()
        pt = wt.POINT(0, 0)
        try:
            if not u32.GetClientRect(self.hwnd, ctypes.byref(rc)):
                return None
            if not u32.ClientToScreen(self.hwnd, ctypes.byref(pt)):
                return None
        except Exception:
            return None
        r = (int(pt.x), int(pt.y), int(rc.right), int(rc.bottom))
        if r[2] <= 0 or r[3] <= 0:
            return None
        if pin:
            self._rect = r
        return r

    def origin(self):
        r = self.client_rect()
        return (r[0], r[1]) if r else None

    def size(self):
        r = self.client_rect()
        return (r[2], r[3]) if r else None

    def check_move(self, verbose=True):
        """客户区原点/尺寸相对上次标定是否变化；变了立即重标定并记一行日志。
        返回 (dx, dy)，无变化返回 (0, 0)，窗口不可用返回 None。"""
        r = self.client_rect()
        if not r:
            return None
        old = self._rect
        self._rect = r
        if not old:
            return (0, 0)
        dx, dy = r[0] - old[0], r[1] - old[1]
        resized = (r[2], r[3]) != (old[2], old[3])
        if dx or dy or resized:
            self.moves += 1
            self.moved_at = time.time()
            if verbose:
                if resized:
                    log("窗口尺寸变化：客户区 (%d,%d) %dx%d → (%d,%d) %dx%d，已按新客户区重标定"
                        % (old[0], old[1], old[2], old[3], r[0], r[1], r[2], r[3]))
                else:
                    log("窗口移动：客户区原点 (%d,%d) → (%d,%d)，偏移 (%+d,%+d)，已重标定"
                        % (old[0], old[1], r[0], r[1], dx, dy))
            return (dx, dy)
        return (0, 0)

    def to_screen(self, cx, cy, clip=True):
        """客户区坐标 → 屏幕绝对坐标（SendInput 用）。窗口当前在哪就换算到哪。

        锁定失效直接抛 LockLost —— 不再返回"看起来合理实则错位"的坐标。"""
        self.require()
        r = self.client_rect()
        if not r:
            raise LockLost("client_unreadable", self.hwnd, self.title)
        sx, sy = int(round(r[0] + float(cx))), int(round(r[1] + float(cy)))
        if clip:
            sw, sh = u32.GetSystemMetrics(0), u32.GetSystemMetrics(1)
            if sx < 0 or sy < 0 or sx >= sw or sy >= sh:
                nx = min(max(sx, 0), max(0, sw - 1))
                ny = min(max(sy, 0), max(0, sh - 1))
                log("客户区坐标(%d,%d) → 屏幕(%d,%d) 超出屏幕范围，夹到 (%d,%d)"
                    % (cx, cy, sx, sy, nx, ny))
                sx, sy = nx, ny
        return sx, sy

    def to_screen_stable(self, cx, cy, clip=True, settle=True):
        """点击专用换算：换算前后各取一次客户区，原点/尺寸漂移则抛 LockLost(moving_during_click)。

        settle=True 时在两次采样之间让出一次时间片（sleep(0)）：否则采样间隔只有几百微秒，
        用户拖着窗口移动时极难被捕捉到，等于这道闸形同虚设。
        返回 (sx, sy, rect)。拖动窗口时宁可这一下不点，也不允许点偏到别处。
        """
        self.require()
        r1 = self.client_rect()
        if not r1:
            raise LockLost("client_unreadable", self.hwnd, self.title)
        sx, sy = self.to_screen(cx, cy, clip=clip)
        if settle:
            time.sleep(0.002)      # 让出 2ms：给"窗口正在被拖动"一个被看见的机会（代价 2ms/次点击）
        r2 = self.client_rect()
        if not r2:
            raise LockLost("client_unreadable", self.hwnd, self.title)
        if (r2[0], r2[1]) != (r1[0], r1[1]) or (r2[2], r2[3]) != (r1[2], r1[3]):
            raise LockLost("moving_during_click", self.hwnd, self.title,
                           "客户区 (%d,%d) → (%d,%d)" % (r1[0], r1[1], r2[0], r2[1]))
        return sx, sy, r2

    def to_client(self, sx, sy):
        """屏幕坐标 → 客户区坐标（截图上量到的点改用客户区语义时用）。"""
        self.require()
        r = self.client_rect()
        if not r:
            raise LockLost("client_unreadable", self.hwnd, self.title)
        return int(round(sx - r[0])), int(round(sy - r[1]))

    def inside(self, sx, sy, margin=0):
        r = self.client_rect()
        if not r:
            return False
        return (r[0] + margin <= sx < r[0] + r[2] - margin) and \
               (r[1] + margin <= sy < r[1] + r[3] - margin)

    def info(self):
        r = self.client_rect()
        if not r:
            return "hwnd=%d（客户区不可读）" % self.hwnd
        return "hwnd=%d, 客户区 %dx%d @屏幕(%d,%d)" % (self.hwnd, r[2], r[3], r[0], r[1])

    # ---------------- 抓图（只抓客户区） ----------------
    def _capture_retry(self, tries=3, gap=0.08):
        """wgrab 取帧，同一后端最多重试 tries 次（默认首次 + 2 次，间隔 80ms）。

        全部失败时记一条 CAPTURE_FAIL 并返回 (None, 0, 0, last_meta)，由调用方决定是否
        走 BitBlt 应急 —— 本函数自身绝不做任何坐标/来源降级。
        """
        if _wgrab is None:
            return None, 0, 0, {"reason": "wgrab 缺失"}
        hwnd = self.require()
        last = {}
        for i in range(tries):
            try:
                raw, w, h, meta = _wgrab.capture_raw(hwnd)
            except Exception as e:
                raw, w, h, meta = None, 0, 0, {"reason": "异常 %s" % e}
            meta = meta or {}
            last = meta
            if raw and w > 0 and h > 0 and not meta.get("blank"):
                if i:
                    log("CAPTURE_RETRY ok backend=%s hwnd=%d attempt=%d/%d"
                        % (meta.get("src") or "printwindow", hwnd, i + 1, tries))
                return raw, int(w), int(h), meta
            if i + 1 < tries:
                time.sleep(gap)
        log("CAPTURE_FAIL backend=%s hwnd=%d attempt=%d/%d reason=%s"
            % (last.get("src") or "printwindow", hwnd, tries, tries,
               last.get("reason") or ("blank" if last.get("blank") else "none")))
        return None, 0, 0, last

    def _foreground_root(self):
        """当前前台顶层窗口句柄（失败 0）。"""
        try:
            return int(u32.GetForegroundWindow() or 0)
        except Exception:
            return 0

    def _bitblt_emergency(self, tries=1):
        """wgrab 全后端失败后的应急取帧：**仅当窗口未被遮挡**才用屏幕 BitBlt。

        三重校验：尺寸必须等于客户区尺寸、帧非空白、与上一帧成功样本不完全相同。
        任一不满足即返回 (None, 0, 0) —— 宁可不给帧，也不把遮挡窗口当游戏画面。
        """
        try:
            r = self.client_rect()
            if not r:
                return None, 0, 0
            x0, y0, w, h = r
            fg = self._foreground_root()
            occluded = False
            if _wgrab is not None:
                try:
                    occluded = not _wgrab.in_foreground(self.hwnd)
                except Exception:
                    occluded = bool(fg) and fg != self.hwnd
            elif fg:
                occluded = fg != self.hwnd
            if occluded:
                log("CAPTURE_SKIP backend=bitblt hwnd=%d reason=occluded（遮挡下屏幕拷贝不可信）"
                    % self.hwnd)
                return None, 0, 0
            for i in range(max(1, tries)):
                raw, gw, gh = self._grab_client_buf_bitblt()
                if not raw:
                    if i + 1 < tries:
                        time.sleep(0.08)
                        continue
                    return None, 0, 0
                if (gw, gh) != (w, h):
                    log("CAPTURE_SKIP backend=bitblt hwnd=%d reason=size_mismatch %dx%d != %dx%d"
                        % (self.hwnd, gw, gh, w, h))
                    return None, 0, 0
                if self._buf_is_blank(raw, gw, gh):
                    log("CAPTURE_SKIP backend=bitblt hwnd=%d reason=blank" % self.hwnd)
                    return None, 0, 0
                sample = bytes(raw[:262144])
                if self._last_sample and sample == self._last_sample:
                    log("CAPTURE_SKIP backend=bitblt hwnd=%d reason=same_frame（与上一帧完全相同，疑似遮挡）"
                        % self.hwnd)
                    return None, 0, 0
                return raw, gw, gh
            return None, 0, 0
        except LockLost:
            raise
        except Exception as e:
            log("CAPTURE_SKIP backend=bitblt hwnd=%d reason=exception %s" % (self.hwnd, e))
            return None, 0, 0

    @staticmethod
    def _buf_is_blank(raw, w, h):
        """空白帧判定：整幅方差过小（单色）。阈值 4.0，仅作兜底（正常游戏帧方差远大于此）。"""
        try:
            import numpy as np
            a = np.frombuffer(raw[:w * h * 4], np.uint8).reshape(-1, 4)[:, :3]
            return float(a.var()) < 4.0
        except Exception:
            return False

    def grab_client(self):
        """抓客户区，返回 RGB numpy 数组 (H, W, 3)；取帧彻底失败返回 None。

        走 wgrab：优先 PrintWindow(PW_RENDERFULLCONTENT)，游戏被别的窗口盖住也能拿到游戏画面；
        锁定失效抛 LockLost，取帧失败返回 None —— 绝不再"退回全屏截图"。
        """
        import numpy as np
        buf, w, h = self.grab_client_buf()
        if not buf:
            return None
        a = np.frombuffer(buf, np.uint8, count=w * h * 4).reshape(h, w, 4)
        return a[:, :, :3][:, :, ::-1].copy()          # BGRX -> RGB

    def grab_client_bitblt(self):
        """旧实现：屏幕 DC BitBlt（被遮挡会拿到遮挡窗口画面），留作对比/应急。"""
        return self._grab_client_bitblt()

    def _grab_client_bitblt(self):
        """抓客户区，返回 RGB numpy 数组 (H, W, 3)；失败返回 None。"""
        import numpy as np
        self.require()
        r = self.client_rect()
        if not r:
            return None
        x0, y0, w, h = r
        hdc = u32.GetDC(0)
        mdc = g32.CreateCompatibleDC(hdc)
        bmp = g32.CreateCompatibleBitmap(hdc, w, h)
        old = g32.SelectObject(mdc, bmp)
        try:
            g32.BitBlt(mdc, 0, 0, w, h, hdc, x0, y0, 0x00CC0020)
            buf = ctypes.create_string_buffer(w * h * 4)
            bi = _BMIH()
            bi.biSize = ctypes.sizeof(_BMIH)
            bi.biWidth, bi.biHeight = w, -h
            bi.biPlanes, bi.biBitCount, bi.biCompression = 1, 32, 0
            g32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
        finally:
            try:
                g32.SelectObject(mdc, old)
            except Exception:
                pass
            g32.DeleteObject(bmp)
            g32.DeleteDC(mdc)
            u32.ReleaseDC(0, hdc)
        arr = np.frombuffer(buf, np.uint8).reshape(h, w, 4)[:, :, :3]
        return arr[:, :, ::-1].copy()          # BGR -> RGB

    def grab_client_buf(self):
        """抓客户区，返回 (BGRX 原始缓冲, w, h)；取帧彻底失败返回 (None, 0, 0)。

        锁定失效抛 LockLost（不再静默降级）；wgrab 失败先重试，再按"未遮挡"条件走 BitBlt 应急。
        """
        self.require()
        if _wgrab is None:
            return self._grab_client_buf_bitblt()
        raw, w, h, _meta = self._capture_retry()
        if raw:
            self._last_sample = bytes(raw[:262144])
            return raw, w, h
        em = self._bitblt_emergency()
        if em and em[0]:
            self._last_sample = bytes(em[0][:262144])
            return em
        return None, 0, 0

    def grab_client_buf_bitblt(self):
        """旧实现：屏幕 DC BitBlt 原始缓冲，留作对比/应急。"""
        return self._grab_client_buf_bitblt()

    def _grab_client_buf_bitblt(self):
        """抓客户区，返回 (BGRX 原始缓冲, w, h)；失败返回 (None, 0, 0)。不依赖 numpy。"""
        self.require()
        r = self.client_rect()
        if not r:
            return None, 0, 0
        x0, y0, w, h = r
        hdc = u32.GetDC(0)
        mdc = g32.CreateCompatibleDC(hdc)
        bmp = g32.CreateCompatibleBitmap(hdc, w, h)
        old = g32.SelectObject(mdc, bmp)
        try:
            g32.BitBlt(mdc, 0, 0, w, h, hdc, x0, y0, 0x00CC0020)
            buf = ctypes.create_string_buffer(w * h * 4)
            bi = _BMIH()
            bi.biSize = ctypes.sizeof(_BMIH)
            bi.biWidth, bi.biHeight = w, -h
            bi.biPlanes, bi.biBitCount, bi.biCompression = 1, 32, 0
            g32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
        finally:
            try:
                g32.SelectObject(mdc, old)
            except Exception:
                pass
            g32.DeleteObject(bmp)
            g32.DeleteDC(mdc)
            u32.ReleaseDC(0, hdc)
        return buf.raw, w, h

    def save_client(self, path, quality=85):
        """抓客户区存图：.jpg/.jpeg 走 PIL 压缩，其余手写 BMP。返回实际路径或 None。"""
        buf, w, h = self.grab_client_buf()
        if not buf:
            return None
        return save_rgbx_buf(buf, w, h, path, quality=quality)


def save_rgbx_buf(buf, w, h, path, quality=85):
    """把 BGRX 原始缓冲写成 jpg/bmp。返回实际保存路径或 None。"""
    try:
        if path.lower().endswith((".jpg", ".jpeg")):
            try:
                from PIL import Image
                Image.frombuffer("RGB", (w, h), buf, "raw", "BGRX", 0, 1).save(
                    path, "JPEG", quality=quality, optimize=True)
                return path
            except Exception as e:
                log("JPG 保存失败(%s)，退回 BMP" % e)
                path = path.rsplit(".", 1)[0] + ".bmp"
        hdr = struct.pack("<2sIHHI", b"BM", 14 + 40 + len(buf), 0, 0, 54)
        info = struct.pack("<IiiHHIIiiII", 40, w, -h, 1, 32, 0, len(buf), 0, 0, 0, 0)
        with open(path, "wb") as f:
            f.write(hdr + info + buf)
        return path
    except Exception as e:
        log("保存截图失败：%s" % e)
        return None


# ==================== 模块级单例（脚本内直接调） ====================
_LOCK = WinLock()


def get():
    """取全局锁定对象。"""
    return _LOCK


def lock(hwnd=None, verbose=True):
    return _LOCK.lock(hwnd, verbose=verbose)


def ensure(verbose=True):
    return _LOCK.ensure(verbose=verbose)


def alive():
    return _LOCK.alive()


def hwnd():
    return _LOCK.hwnd


def client_rect(pin=False):
    return _LOCK.client_rect(pin=pin)


def origin():
    return _LOCK.origin()


def size():
    return _LOCK.size()


def to_screen(cx, cy, clip=True):
    return _LOCK.to_screen(cx, cy, clip=clip)


def to_screen_stable(cx, cy, clip=True):
    return _LOCK.to_screen_stable(cx, cy, clip=clip)


def require(verbose=False):
    return _LOCK.require(verbose=verbose)


def to_client(sx, sy):
    return _LOCK.to_client(sx, sy)


def check_move(verbose=True):
    return _LOCK.check_move(verbose=verbose)


def grab_client():
    return _LOCK.grab_client()


def grab_client_buf():
    return _LOCK.grab_client_buf()


def save_client(path, quality=85):
    return _LOCK.save_client(path, quality=quality)


def info():
    return _LOCK.info()


if __name__ == "__main__":
    h = lock()
    if not h:
        print("未找到游戏窗口")
        raise SystemExit(1)
    print(info())
    print("客户区坐标 (10,10) → 屏幕 %s" % str(to_screen(10, 10)))
    print("原点漂移检查：%s" % str(check_move()))
    import os
    import tempfile
    p = save_client(os.path.join(tempfile.gettempdir(), "win_lock_test.jpg"))
    print("抓客户区：%s" % p)
