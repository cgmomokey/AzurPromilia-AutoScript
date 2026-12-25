# -*- coding: utf-8 -*-
"""前台守护 + 输入协调 + 租约（AzureAssistant ForegroundRecovery/InputCoordinator 的 Python 移植）
依赖：ctypes + 标准库 + 现有 win_lock 模块（句柄/客户区换算/抓屏）
"""
import ctypes
import ctypes.wintypes as wt
import os
import threading
import time
import math

u32 = ctypes.windll.user32
k32 = ctypes.windll.kernel32

# ---- 复用现有 win_lock（不重写句柄查找/客户区换算/抓屏）----
try:
    import win_lock
except ImportError:
    win_lock = None


# ============================================================
# 异常
# ============================================================
class ForegroundLostException(RuntimeError):
    """输入前/输入后确认目标窗口不在前台，且恢复失败。"""


class InputUnavailableException(RuntimeError):
    """输入通道不可用（被独占/被拦截）。"""


class ObservationInvalidatedException(RuntimeError):
    """观察帧已失效（窗口移动/尺寸变化/前台被抢），需要重新观察。"""


# ============================================================
# F187 看护进程等待口径（老板 2026-12-09 定，v52）
# ============================================================
# 根因（2026-12-09 13:22 实测）：老板切到 Marvis 看任务进度，Marvis 抢了前台 →
#   SetForegroundWindow 把 Marvis 顶掉 → GetLastInputInfo 变动被记成"置前被打断" →
#   30 秒内三次 → 抛「30 秒内连续三次置前被其他操作打断，一条龙已停止」→ 整条任务中止。
# 老板口径：他自己切窗口看进度是**正常行为**，不能当失败，也不能被反复抢回来。
# 新口径：前台是看护进程 → 暂停注入（先松键）、原地等待、不判失败、不计打断；
#   游戏回到前台就继续；只有超过 WG_WAIT_MAX 秒才回落原来的"置前"流程。
WAIT_PROC_ENV = "WG_WAIT_PROC"      # 逗号分隔的看护进程名（小写子串匹配），默认 marvis
WAIT_MAX_ENV = "WG_WAIT_MAX"        # 秒；0 表示不限时一直等
DEFAULT_WAIT_PROCS = ("marvis",)
DEFAULT_WAIT_MAX = 1800.0
WAIT_POLL_SEC = 0.25
WAIT_HEARTBEAT_SEC = 30.0

_PAUSE = {"paused": False, "since": 0.0, "name": "", "total": 0.0, "count": 0}
_PAUSE_HOOK = [None]


def _env_float(name, default):
    try:
        raw = os.environ.get(name)
        if raw is None or raw.strip() == "":
            return float(default)
        return float(raw)
    except Exception:
        return float(default)


def _wait_procs():
    """看护进程名单：环境变量优先，其次默认 marvis。"""
    raw = os.environ.get(WAIT_PROC_ENV)
    if raw:
        items = [x.strip().lower() for x in raw.replace(";", ",").split(",") if x.strip()]
        if items:
            return tuple(items)
    return DEFAULT_WAIT_PROCS


def _proc_image_name(pid):
    """进程可执行名（小写，带 .exe）。取不到返回空串，绝不抛异常。"""
    if not pid:
        return ""
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    h = 0
    try:
        _open = k32.OpenProcess
        _open.restype = ctypes.c_void_p
        _open.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        h = _open(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not h:
            return ""
        k32.QueryFullProcessImageNameW.restype = wt.BOOL
        k32.CloseHandle.restype = wt.BOOL
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(1024)
        if k32.QueryFullProcessImageNameW(ctypes.c_void_p(h), 0, buf, ctypes.byref(size)):
            return (buf.value or "").rsplit("\\", 1)[-1].lower()
        return ""
    except Exception:
        return ""
    finally:
        if h:
            try:
                k32.CloseHandle(ctypes.c_void_p(h))
            except Exception:
                pass


def set_pause_hook(fn):
    """注册等待口径回调 fn(event, info)：event="start"（开始让位）/"end"（恢复）。

    主流程用它做两件事：① 让位时松键、停注入；② 恢复时把"是不是卡住了"的时间锚点复位，
    否则老板看 3 分钟回来，第一帧就被算成"原地停滞 180s"→ 立刻紧急传送。
    """
    _PAUSE_HOOK[0] = fn


def _call_hook(event, info):
    fn = _PAUSE_HOOK[0]
    if fn is None:
        return
    try:
        fn(event, info)
    except Exception:
        pass


def _pause_begin(name, log=None):
    if _PAUSE["paused"]:
        return
    _PAUSE.update(paused=True, since=time.monotonic(), name=name or "")
    _PAUSE["count"] += 1
    _call_hook("start", {"name": name or ""})
    if log:
        log("   [门禁] 检测到 %s 在前台（老板在看进度）→ 暂停注入、原地等待，不判失败、不抢前台"
            % (name or "看护进程"))


def _pause_end():
    if not _PAUSE["paused"]:
        return
    dur = max(0.0, time.monotonic() - _PAUSE["since"])
    _PAUSE["total"] += dur
    name = _PAUSE["name"]
    _PAUSE.update(paused=False, since=0.0)
    _call_hook("end", {"seconds": dur, "name": name, "total": _PAUSE["total"]})
    _PAUSE["name"] = ""


def is_paused():
    """当前是否处于"给看护进程让位"的等待态。"""
    return bool(_PAUSE["paused"])


def pause_total():
    """本次进程生命周期内累计让位秒数（供飞行判定扣除，别把等待算成"飞不动"）。"""
    total = _PAUSE["total"]
    if _PAUSE["paused"]:
        total += max(0.0, time.monotonic() - _PAUSE["since"])
    return total


def pause_state():
    if not _PAUSE["paused"]:
        return "无等待（累计让位 %.0fs / %d 次）" % (_PAUSE["total"], _PAUSE["count"])
    return "等待 %s（已 %.0fs，累计 %.0fs / %d 次）" % (
        _PAUSE["name"] or "看护进程",
        max(0.0, time.monotonic() - _PAUSE["since"]),
        _PAUSE["total"], _PAUSE["count"])


# ============================================================
# 前台判定（第 3 项要求）
# ============================================================
class ForegroundProbe:
    """前台判定组合：GetForegroundWindow + GetAncestor(GA_ROOT) + WindowFromPoint + GetGUIThreadInfo。"""

    GA_ROOT = 2

    def __init__(self, hwnd, process_id=None, wait_procs=None):
        self.hwnd = int(hwnd)
        self.process_id = process_id or self._pid_of(self.hwnd)
        # F187：看护进程名单（前台是这些进程时只等待，不抢前台）
        self.wait_procs = tuple(wait_procs) if wait_procs else _wait_procs()

    @staticmethod
    def _pid_of(hwnd):
        pid = wt.DWORD(0)
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value

    def _root(self, hwnd):
        if not hwnd:
            return 0
        return u32.GetAncestor(hwnd, self.GA_ROOT) or hwnd

    def is_target_foreground(self):
        """目标窗口（或其根祖先）就是当前前台窗口。"""
        fg = u32.GetForegroundWindow()
        if not fg:
            return False
        return self._root(fg) == self._root(self.hwnd)

    def is_other_process_foreground(self):
        fg = u32.GetForegroundWindow()
        if not fg:
            return False
        return self._pid_of(fg) != self.process_id

    def has_input_focus(self):
        """目标窗口持有键盘焦点（GetGUIThreadInfo 的 hwndFocus 属于目标进程）。"""
        tid = u32.GetWindowThreadProcessId(self.hwnd, None)
        if not tid:
            return False
        gui = GUITHREADINFO()
        gui.cbSize = ctypes.sizeof(GUITHREADINFO)
        if not u32.GetGUIThreadInfo(tid, ctypes.byref(gui)):
            return False
        focus = gui.hwndFocus or gui.hwndActive
        if not focus:
            return False
        return self._root(focus) == self._root(self.hwnd)

    def is_covered_at(self, sx, sy):
        """屏幕点 (sx,sy) 是否被目标窗口（或其子窗口）命中——用于判断"被其它窗口遮挡"。"""
        hit = u32.WindowFromPoint(wt.POINT(int(sx), int(sy)))
        if not hit:
            return False
        return self._root(hit) == self._root(self.hwnd)

    def describe(self):
        fg = u32.GetForegroundWindow()
        fg_pid = self._pid_of(fg) if fg else 0
        return "fg=0x%X(pid=%d) target=0x%X(pid=%d) focus=%s" % (
            fg or 0, fg_pid, self.hwnd, self.process_id,
            "yes" if self.has_input_focus() else "no")

    def foreground_image(self):
        """前台窗口的进程可执行名（小写）。取不到返回空串。"""
        fg = u32.GetForegroundWindow()
        if not fg:
            return ""
        return _proc_image_name(self._pid_of(fg))

    def waiter_foreground(self):
        """F187：前台是「看护进程」（老板切过去看进度）时返回该进程名，否则返回空串。"""
        name = self.foreground_image()
        if not name:
            return ""
        stem = name[:-4] if name.endswith(".exe") else name
        for w in self.wait_procs:
            if w and (w in name or w in stem):
                return name
        return ""


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD), ("flags", wt.DWORD),
        ("hwndActive", wt.HWND), ("hwndFocus", wt.HWND),
        ("hwndCapture", wt.HWND), ("hwndMenuOwner", wt.HWND),
        ("hwndMoveSize", wt.HWND), ("hwndCaret", wt.HWND),
        ("rcCaret", wt.RECT),
    ]


# ============================================================
# 输入注入（第 4 项要求）
# ============================================================
class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.POINTER(wt.ULONG))]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.POINTER(wt.ULONG))]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class INPUT(ctypes.Structure):
    class _U(ctypes.Union):
        _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _U)]


INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008
KEYEVENTF_EXTENDEDKEY = 0x0001
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_WHEEL = 0x0800
SM_CXSCREEN = 0
SM_CYSCREEN = 1


class InputBackend:
    """SendInput 封装：绝对坐标归一化、扫描码、按下/释放成对保证、异常强制释放。"""

    def __init__(self, log=None):
        self._log = log or (lambda m: None)
        self._held_keys = set()      # 当前按下的 VK 集合
        self._held_mouse = set()     # 当前按下的鼠标键
        self._lock = threading.RLock()

    # ---- 底层 ----
    def _send(self, *inputs):
        n = len(inputs)
        arr = (INPUT * n)(*inputs)
        sent = u32.SendInput(n, arr, ctypes.sizeof(INPUT))
        if sent != n:
            raise InputUnavailableException(
                "SendInput 只发出 %d/%d，err=%d" % (sent, n, k32.GetLastError()))

    def _mouse(self, dx, dy, flags, data=0):
        mi = MOUSEINPUT(dx, dy, data, flags, 0, None)
        inp = INPUT(type=INPUT_MOUSE)
        inp.mi = mi
        return inp

    def _key(self, vk, up=False, scancode=False):
        scan = u32.MapVirtualKeyW(vk, 0) if scancode else 0
        flags = 0
        if up:
            flags |= KEYEVENTF_KEYUP
        if scancode:
            flags |= KEYEVENTF_SCANCODE
        # 扩展键（方向键/Insert/Delete/Home/End/PgUp/PgDn/NumLock 等）
        if vk in (0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x90):
            flags |= KEYEVENTF_EXTENDEDKEY
        ki = KEYBDINPUT(vk, scan, flags, 0, None)
        inp = INPUT(type=INPUT_KEYBOARD)
        inp.ki = ki
        return inp

    # ---- 坐标 ----
    @staticmethod
    def _norm(sx, sy):
        sw = u32.GetSystemMetrics(SM_CXSCREEN) or 1
        sh = u32.GetSystemMetrics(SM_CYSCREEN) or 1
        nx = int(round(sx * 65535.0 / (sw - 1))) if sw > 1 else 0
        ny = int(round(sy * 65535.0 / (sh - 1))) if sh > 1 else 0
        return max(0, min(65535, nx)), max(0, min(65535, ny))

    # ---- 鼠标 ----
    def move_abs(self, sx, sy):
        nx, ny = self._norm(sx, sy)
        self._send(self._mouse(nx, ny, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE))

    def move_rel(self, dx, dy):
        self._send(self._mouse(int(dx), int(dy), MOUSEEVENTF_MOVE))

    def click_at(self, sx, sy, button="left"):
        self.move_abs(sx, sy)
        time.sleep(0.01)
        down = MOUSEEVENTF_LEFTDOWN if button == "left" else MOUSEEVENTF_RIGHTDOWN
        up = MOUSEEVENTF_LEFTUP if button == "left" else MOUSEEVENTF_RIGHTUP
        with self._lock:
            self._held_mouse.add(button)
        try:
            self._send(self._mouse(0, 0, down))
            time.sleep(0.03)
        finally:
            self._send(self._mouse(0, 0, up))
            with self._lock:
                self._held_mouse.discard(button)

    def click_current(self, button="left"):
        down = MOUSEEVENTF_LEFTDOWN if button == "left" else MOUSEEVENTF_RIGHTDOWN
        up = MOUSEEVENTF_LEFTUP if button == "left" else MOUSEEVENTF_RIGHTUP
        with self._lock:
            self._held_mouse.add(button)
        try:
            self._send(self._mouse(0, 0, down))
            time.sleep(0.03)
        finally:
            self._send(self._mouse(0, 0, up))
            with self._lock:
                self._held_mouse.discard(button)

    def drag(self, sx0, sy0, sx1, sy1, steps=12, duration=0.25):
        self.move_abs(sx0, sy0)
        time.sleep(0.02)
        with self._lock:
            self._held_mouse.add("left")
        try:
            self._send(self._mouse(0, 0, MOUSEEVENTF_LEFTDOWN))
            for i in range(1, steps + 1):
                t = i / steps
                x = sx0 + (sx1 - sx0) * t
                y = sy0 + (sy1 - sy0) * t
                self.move_abs(x, y)
                time.sleep(duration / steps)
        finally:
            self._send(self._mouse(0, 0, MOUSEEVENTF_LEFTUP))
            with self._lock:
                self._held_mouse.discard("left")

    def scroll(self, notches):
        self._send(self._mouse(0, 0, MOUSEEVENTF_WHEEL, data=(notches * 120) & 0xFFFFFFFF))

    # ---- 键盘 ----
    def key_down(self, vk):
        with self._lock:
            self._held_keys.add(vk)
        self._send(self._key(vk, up=False, scancode=True))

    def key_up(self, vk):
        try:
            self._send(self._key(vk, up=True, scancode=True))
        finally:
            with self._lock:
                self._held_keys.discard(vk)

    def key_press(self, vk, hold=0.03):
        self.key_down(vk)
        try:
            time.sleep(hold)
        finally:
            self.key_up(vk)

    def key_hold(self, vk, duration):
        self.key_down(vk)
        try:
            time.sleep(duration)
        finally:
            self.key_up(vk)

    def release_all(self):
        """异常/退出时强制释放所有按下的键和鼠标键，防止 W 卡住。"""
        with self._lock:
            keys = list(self._held_keys)
            mice = list(self._held_mouse)
            self._held_keys.clear()
            self._held_mouse.clear()
        for vk in keys:
            try:
                self._send(self._key(vk, up=True, scancode=True))
            except Exception:
                pass
        for b in mice:
            up = MOUSEEVENTF_LEFTUP if b == "left" else MOUSEEVENTF_RIGHTUP
            try:
                self._send(self._mouse(0, 0, up))
            except Exception:
                pass


# ============================================================
# ForegroundRecovery（第 1 项要求）
# ============================================================
class ForegroundRecovery:
    """前台守护状态机：正常 / 需恢复 / 不可恢复。输入前确认前台，失焦主动恢复，恢复失败抛异常。"""

    LOSS_CONFIRMATION = 0.35     # 失焦确认窗口
    INTERRUPTION_WINDOW = 30.0   # 打断统计窗口
    DENIED_RETRY_INTERVAL = 5.0  # 置前被拒后的重试间隔
    MAX_INTERRUPTIONS = 3        # 30 秒内连续三次被打断 → 停止

    def __init__(self, hwnd, process_id, input_backend, log=None, cancel_event=None,
                 wait_procs=None, wait_max=None):
        self.hwnd = int(hwnd)
        self.process_id = process_id
        self.input = input_backend
        self._log = log or (lambda m: None)
        self._cancel = cancel_event or threading.Event()
        self._probe = ForegroundProbe(self.hwnd, process_id, wait_procs)
        self._pending = None          # (hwnd, pid, started, input_tick, granted)
        self._interruptions = []      # 打断时间戳列表
        # F187：看护进程等待上限（秒）；<=0 表示不限时
        self._wait_max = _env_float(WAIT_MAX_ENV, DEFAULT_WAIT_MAX if wait_max is None else wait_max)

    # ---- 可中断 sleep ----
    def _sleep(self, seconds):
        if self._cancel.wait(seconds):
            raise ForegroundLostException("取消令牌已触发")

    # ---- 状态查询 ----
    @property
    def is_target_foreground(self):
        """目标在前台且未最小化。最小化窗口仍可能是 GetForegroundWindow，必须单独排除。"""
        if u32.IsIconic(self.hwnd):
            return False
        return self._probe.is_target_foreground()

    @property
    def is_other_process_foreground(self):
        return self._probe.is_other_process_foreground()

    def describe(self):
        return self._probe.describe()

    # ---- F187：看护进程在前台时暂停等待（不判失败）----
    def wait_out_waiter(self):
        """前台是看护进程（Marvis）→ 松键、暂停注入、原地等待，不判失败、不计打断。

        返回 True：等过了，且目标窗口已经回到前台（调用方直接继续，不必再置前）。
        返回 False：现在不是看护进程在前台（含刚好恢复），按原门禁逻辑往下走。
        """
        name = self._probe.waiter_foreground()
        if not name:
            if _PAUSE["paused"]:      # 上一轮还在等，这一轮前台已经变回游戏
                _pause_end()
            return False
        _pause_begin(name, self._log)
        # 等待期间必须松键：带着 W 等，游戏回到前台时飞机早就冲出去了
        try:
            self.input.release_all()
        except Exception:
            pass
        t0 = time.monotonic()
        next_beat = WAIT_HEARTBEAT_SEC
        while True:
            if self._cancel.is_set():
                _pause_end()
                raise ForegroundLostException("取消令牌已触发")
            if self.is_target_foreground:
                waited = time.monotonic() - t0
                _pause_end()
                self.input_completed()
                self._log("   [门禁] 游戏回到前台 → 恢复注入（本次为看护进程让位 %.1fs）" % waited)
                return True
            elapsed = time.monotonic() - t0
            if self._wait_max and elapsed >= self._wait_max:
                _pause_end()
                self._log("   [门禁] 等待看护进程已达上限 %.0fs → 改走原置前流程。%s"
                          % (elapsed, self.describe()))
                return False
            if elapsed >= next_beat:
                next_beat = elapsed + WAIT_HEARTBEAT_SEC
                self._log("   [门禁] %s 仍在前台，任务挂起等待中（已 %.0fs / 上限 %.0fs）"
                          % (name, elapsed, self._wait_max))
            self._sleep(WAIT_POLL_SEC)

    # ---- 输入前：让画面稳定 ----
    def prepare_for_observation(self):
        """输入前让画面稳定、清空旧帧。这里只做前台确认，抓屏清帧由主循环负责。"""
        if not self.is_target_foreground:
            self.recover_before_input()

    # ---- 输入后：复核前台没被抢走 ----
    def reobserve_if_changed(self, frame, lost_before_dispatch=False):
        """返回 True 表示需要重新观察（前台变了/窗口动了），False 表示无需重观察。"""
        if self.is_target_foreground:
            try:
                if not lost_before_dispatch and not self._has_moved_since(frame):
                    return False
            except InputUnavailableException:
                if not self.is_target_foreground:
                    pass
                else:
                    raise
        self.input.release_all()
        try:
            if not self.is_target_foreground:
                self.recover_before_input()
        finally:
            pass
        return True

    def _has_moved_since(self, frame):
        """frame 需含 window_handle / client_rect 字段；这里用 win_lock 实时读。

        兼容：调用方直接传 wgrab.grab() 的裸 ndarray 时没有 client_rect 字段，
        此时不做窗口位移判定（前台复核仍生效），避免把「无元数据帧」误判成「窗口移动」。
        """
        if win_lock is None:
            return False
        old = getattr(frame, "client_rect", None)
        if old is None:
            return False
        cur = win_lock.client_rect()
        if not cur:
            return True
        return old != cur

    # ---- 恢复主流程 ----
    def recover_before_input(self):
        """失焦确认 → 打断统计 → 置前请求。失败抛 ForegroundLostException。"""
        # ★ v52/F187：前台是看护进程（老板切到 Marvis 看进度）时，先暂停等待。
        #   不抢前台、不判失败、不计打断——他看进度是正常操作，不是"抢窗口"。
        if self.wait_out_waiter():
            return
        t0 = time.monotonic()
        while time.monotonic() - t0 < self.LOSS_CONFIRMATION:
            self._sleep(0.035)
            if self.is_target_foreground:
                return

        now = time.monotonic()
        pending = self._pending
        if pending is not None:
            p_hwnd, p_pid, p_started, p_tick, p_granted = pending
            if p_hwnd != self.hwnd or p_pid != self.process_id or \
               now - p_started >= self.INTERRUPTION_WINDOW:
                self.input_completed()
            else:
                if p_granted and p_tick is not None and self.is_other_process_foreground:
                    cur_tick = self._last_input_tick()
                    if cur_tick is not None and (cur_tick - p_tick) > 0:
                        # 30 秒窗口内清理过期打断
                        self._interruptions = [
                            t for t in self._interruptions
                            if now - t < self.INTERRUPTION_WINDOW
                        ]
                        self._interruptions.append(now)
                        if len(self._interruptions) >= self.MAX_INTERRUPTIONS:
                            raise ForegroundLostException(
                                "30 秒内连续三次置前被其他操作打断，一条龙已停止。" + self.describe())
                        self._log("输入前置前被其他操作打断（%d/%d），重新确认前台。%s"
                                  % (len(self._interruptions), self.MAX_INTERRUPTIONS, self.describe()))
                        # 继续走置前
                elif not p_granted and now - p_started < self.DENIED_RETRY_INTERVAL:
                    return
                else:
                    self._interruptions.clear()

        self._log("操作前确认持续失焦，正在尝试置前。")
        self._request_foreground()

    def _last_input_tick(self):
        """GetLastInputInfo 返回的 tick 计数（毫秒）。"""
        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]
        li = LASTINPUTINFO()
        li.cbSize = ctypes.sizeof(LASTINPUTINFO)
        if u32.GetLastInputInfo(ctypes.byref(li)):
            return li.dwTime
        return None

    def input_completed(self):
        self._pending = None
        self._interruptions.clear()

    # ---- 置前请求（含兜底链）----
    def _request_foreground(self):
        if self._cancel.is_set():
            raise ForegroundLostException("取消令牌已触发")
        now = time.monotonic()
        already_focused = self._probe.has_input_focus()
        granted = self._try_activate_window()
        if granted and already_focused:
            self._pending = None
        else:
            self._pending = (
                self.hwnd, self.process_id,
                now if not granted else time.monotonic(),
                self._last_input_tick() if granted else None,
                granted,
            )
        if granted:
            self._log("已确认目标窗口在前台并持有输入焦点，重新观察操作目标。")
        else:
            self._log("置前未确认，等待新画面后自动重试。" + self.describe())
        return granted

    def _try_activate_window(self):
        """SetForegroundWindow 被拒时的兜底链：
        1) SetForegroundWindow
        2) ShowWindowAsync(SW_RESTORE) + 再 SetForegroundWindow
        3) AttachThreadInput 挂接输入队列 + 再 SetForegroundWindow
        4) 校验 GetForegroundWindow == 目标 hwnd
        每次重试间隔 50ms，最多 3 轮。
        """
        SW_RESTORE = 9
        for attempt in range(3):
            if self._cancel.is_set():
                return False
            # 1) 先还原最小化态，再直接置前
            if u32.IsIconic(self.hwnd):
                u32.ShowWindowAsync(self.hwnd, SW_RESTORE)
                t_restore = time.monotonic()
                while u32.IsIconic(self.hwnd) and time.monotonic() - t_restore < 1.0:
                    time.sleep(0.02)
            u32.SetForegroundWindow(self.hwnd)
            if self._verify_foreground():
                return True
            # 2) 还原 + 再置前（最小化窗口必须等还原完成，否则抓屏得到 0x0）
            if u32.IsIconic(self.hwnd):
                u32.ShowWindowAsync(self.hwnd, SW_RESTORE)
                t_restore = time.monotonic()
                while u32.IsIconic(self.hwnd) and time.monotonic() - t_restore < 1.0:
                    time.sleep(0.02)
                time.sleep(0.05)
            u32.SetForegroundWindow(self.hwnd)
            if self._verify_foreground():
                return True
            # 3) AttachThreadInput 兜底
            fg = u32.GetForegroundWindow()
            fg_tid = u32.GetWindowThreadProcessId(fg, None) if fg else 0
            my_tid = k32.GetCurrentThreadId()
            attached = False
            try:
                if fg_tid and fg_tid != my_tid:
                    attached = bool(u32.AttachThreadInput(my_tid, fg_tid, True))
                u32.SetForegroundWindow(self.hwnd)
                u32.BringWindowToTop(self.hwnd)
                if self._verify_foreground():
                    return True
            finally:
                if attached:
                    u32.AttachThreadInput(my_tid, fg_tid, False)
            time.sleep(0.05)
        return False

    def _verify_foreground(self):
        fg = u32.GetForegroundWindow()
        if not fg or u32.IsIconic(self.hwnd):
            return False
        return u32.GetAncestor(fg, ForegroundProbe.GA_ROOT) == \
               u32.GetAncestor(self.hwnd, ForegroundProbe.GA_ROOT)


# ============================================================
# InputCoordinator + Lease（第 2 项要求）
# ============================================================
class InputCoordinator:
    """输入协调器：全局唯一租约，保证同一时刻只有一个功能占用输入。"""

    def __init__(self, backend, hwnd, process_id, log=None, cancel_event=None):
        self.backend = backend
        self.hwnd = hwnd
        self.process_id = process_id
        self._log = log or (lambda m: None)
        self._cancel = cancel_event or threading.Event()
        self._owner = threading.Lock()
        # 前台恢复器全进程共享：打断统计、pending 状态必须连续，不能每个租约重建
        self.focus = ForegroundRecovery(hwnd, process_id, backend, log, cancel_event)

    def lease(self):
        """上下文管理器入口。已有功能占用时抛 RuntimeError。"""
        if not self._owner.acquire(blocking=False):
            raise RuntimeError("已有功能占用游戏输入。")
        try:
            return InputLease(self, self.backend, self.hwnd, self.process_id,
                              self._log, self._cancel, self._owner, focus=self.focus)
        except Exception:
            self._owner.release()
            raise


class InputLease:
    """租约：持有期间独占输入，提供 prepare/click/drag/key/observe 全套动作。"""

    def __init__(self, owner, backend, hwnd, process_id, log, cancel_event, owner_lock, focus=None):
        self._owner = owner
        self._backend = backend
        self._hwnd = hwnd
        self._pid = process_id
        self._log = log
        self._cancel = cancel_event
        self._owner_lock = owner_lock
        self._focus = focus or ForegroundRecovery(hwnd, process_id, backend, log, cancel_event)
        self._click_interval = 0.0
        self._next_click_at = 0.0
        self._click_lock = threading.Lock()
        self._disposed = False

    # ---- 上下文管理器 ----
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.dispose()
        return False

    def dispose(self):
        if self._disposed:
            return
        self._disposed = True
        try:
            self._backend.release_all()
        finally:
            try:
                self._owner_lock.release()
            except RuntimeError:
                pass

    # ---- 配置 ----
    def set_click_interval(self, seconds):
        if seconds <= 0:
            raise ValueError("interval 必须 > 0")
        self._click_interval = seconds

    # ---- 可中断 sleep ----
    def _sleep(self, seconds):
        if self._cancel.wait(seconds):
            raise ObservationInvalidatedException("取消令牌已触发")

    # ---- 输入前：让画面稳定、清空旧帧 ----
    def prepare_for_observation(self):
        """输入前让画面稳定、清空旧帧。前台确认 + 抓屏清帧（清帧由主循环负责）。"""
        if self._disposed:
            raise RuntimeError("租约已释放")
        self._focus.prepare_for_observation()

    # ---- 输入后：等待画面变化并确认输入生效 ----
    def observe_after_input(self, frame, lost_before_dispatch=False):
        """返回 True 表示需要重新观察（前台变了/窗口动了）。"""
        if self._disposed:
            raise RuntimeError("租约已释放")
        return self._focus.reobserve_if_changed(frame, lost_before_dispatch)

    # ---- 内部：动作前检查 ----
    def _act(self, frame, action, new_interaction=True):
        if self._disposed:
            raise RuntimeError("租约已释放")
        if self._cancel.is_set():
            raise ObservationInvalidatedException("取消令牌已触发")
        # 前台复核
        if frame is not None and self._focus.reobserve_if_changed(frame):
            raise ObservationInvalidatedException("前台已变化，需重新观察")
        try:
            action()
            self._focus.input_completed()
        except InputUnavailableException as e:
            if self._focus.reobserve_if_changed(frame, isinstance(e, ForegroundLostException)):
                raise ObservationInvalidatedException("输入失败且前台已变化")
            raise

    # ---- 坐标换算（复用 win_lock）----
    def _to_screen(self, cx, cy):
        if win_lock is None:
            raise RuntimeError("win_lock 未加载")
        return win_lock.to_screen(cx, cy)

    # ---- 点击 ----
    def click(self, frame, cx, cy, button="left"):
        """客户区坐标点击，带最小间隔限流。"""
        if self._click_interval > 0:
            with self._click_lock:
                now = time.monotonic()
                wait = self._next_click_at - now
                if wait > 0:
                    self._sleep(wait)
                sx, sy = self._to_screen(cx, cy)
                self._act(frame, lambda: self._backend.click_at(sx, sy, button))
                self._next_click_at = time.monotonic() + self._click_interval
        else:
            sx, sy = self._to_screen(cx, cy)
            self._act(frame, lambda: self._backend.click_at(sx, sy, button))

    def click_current(self, frame, button="left"):
        """在当前鼠标位置点击。"""
        self._act(frame, lambda: self._backend.click_current(button))

    # ---- 拖拽 ----
    def drag(self, frame, from_cx, from_cy, to_cx, to_cy):
        sx0, sy0 = self._to_screen(from_cx, from_cy)
        sx1, sy1 = self._to_screen(to_cx, to_cy)
        try:
            self._act(frame, lambda: self._backend.drag(sx0, sy0, sx1, sy1))
        except InputUnavailableException as e:
            if self._focus.reobserve_if_changed(frame, isinstance(e, ForegroundLostException)):
                raise ObservationInvalidatedException("拖拽失败且前台已变化")
            raise

    # ---- 键盘 ----
    def key_press(self, frame, vk, hold=0.03):
        self._act(frame, lambda: self._backend.key_press(vk, hold))

    def key_hold(self, frame, vk, duration):
        self._act(frame, lambda: self._backend.key_hold(vk, duration))

    def key_down(self, frame, vk):
        self._act(frame, lambda: self._backend.key_down(vk))

    def key_up(self, frame, vk):
        self._act(frame, lambda: self._backend.key_up(vk))

    # ---- 其它 ----
    def scroll(self, frame, notches):
        self._act(frame, lambda: self._backend.scroll(notches))

    def move_pointer_relative(self, frame, dx, dy):
        self._act(frame, lambda: self._backend.move_rel(dx, dy))

    def release_all(self):
        # 兜底：无论是否已释放都必须松掉所有按下的键，避免 W 卡住导致角色持续飞行
        try:
            self._backend.release_all()
        except Exception:
            pass


# ============================================================
# 模块级便捷入口（供 fly_sweep 直接调用）
# ============================================================
_STATE = {"backend": None, "coord": None, "hwnd": 0, "pid": 0}


def install(hwnd=0, pid=0, log=None):
    """初始化输入后端与协调器。hwnd 为 0 时自动从 win_lock 取当前锁定句柄。"""
    if hwnd == 0:
        if win_lock is None:
            raise RuntimeError("win_lock 未加载，无法自动取句柄")
        hwnd = win_lock.get()
    # 兼容 win_lock.get() 返回 WinLock 实例的情况
    if hasattr(hwnd, "hwnd"):
        hwnd = getattr(hwnd, "hwnd")
    hwnd = int(hwnd or 0)
    if not hwnd:
        raise RuntimeError("未找到游戏窗口句柄")
    if pid == 0:
        pid = ForegroundProbe(hwnd).process_id
    backend = InputBackend(log=log)
    coord = InputCoordinator(backend, hwnd, pid, log=log)
    _STATE.update(backend=backend, coord=coord, hwnd=hwnd, pid=pid)
    return coord


def coordinator():
    if _STATE["coord"] is None:
        install()
    return _STATE["coord"]


def lease():
    """with wguard.lease() as l: l.click(frame, cx, cy)"""
    return coordinator().lease()


def require_foreground():
    """输入前门禁：确认游戏在前台，不在则强制抢回，失败抛 ForegroundLostException。"""
    coord = coordinator()
    coord.focus.recover_before_input()
    return True


def describe():
    coord = coordinator()
    return "%s | hwnd=0x%X pid=%d" % (coord.focus.describe(), _STATE["hwnd"], _STATE["pid"])


def release_all():
    if _STATE["backend"] is not None:
        _STATE["backend"].release_all()
