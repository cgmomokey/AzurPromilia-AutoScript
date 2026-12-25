# -*- coding: utf-8 -*-
"""F219 任务完成提醒（老板口径：任务跑完必须弹窗告诉我，不能默默结束）

编号口径：本文件的「弹窗不遮挡游戏」改动**正式编号 F226**（见 FEATURES.md / CHANGELOG.md）；
下文与 `_POPUP_SRC` 注释里出现的「F225」只是老板口语指代（F225 已被贴界低效绕行修复占用），
查账/回归一律以台账为准。

为什么单独成模块：
  1) toast.py 是右下角非阻塞浮窗，容易被全屏游戏/别的窗口盖住，也不带「确认」语义；
     老板会切到 Marvis 看进度，回来时看不到浮窗 = 等于没提醒。
  2) 弹窗必须**不阻塞**任务进程：小窗由独立 DETACHED 子进程（纯 ctypes 自绘，无 tkinter 依赖）弹，
     主进程 finally 里调一下就退出，不会卡住、不会被游戏前台门禁当成干扰。
  3) 两个通道一起上：常驻 toast（不夺前台，顺手能看到）+ 桌面醒目小窗
     （F226 起改为约 20s 自动关闭、不抢焦点、只前 3s 置顶、落右下角——老版 MessageBoxW 常驻置顶
      会把游戏小地图一起盖住，live_pos score 从 0.89 掉到 0.60 直接盲飞，见 `_POPUP_SRC` 注释）。

用法：
    import tasknotify
    tasknotify.done("扫图任务结束", "退出码 0｜区域 xysg｜用时 12.4 分钟",
                    sub="日志 output\\任务日志_20261210.md")

    # 只想要右下角浮窗、不要确认框：
    tasknotify.done("...", "...", popup=False)
"""
import os
import sys
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
# ★ 2026-12-10 黑窗修复：DETACHED_PROCESS(0x8) 只表示"不继承父控制台"，它**不抑制窗口**。
#   不带 CREATE_NO_WINDOW 时，console 子进程（python -c 弹窗）会被系统配一个**可见**控制台
#   → 每次任务提醒都闪一个黑窗（本机实测：DETACHED 父进程裸 spawn，子进程窗口 visible=1）。
DETACHED = 0x00000008 | 0x00000200 | 0x08000000   # DETACHED | NEW_PROCESS_GROUP | CREATE_NO_WINDOW

# 独立子进程里跑的弹窗代码（不依赖本模块，避免被主进程退出带走）
_POPUP_SRC = r"""
# ★ F226（2026-12-10 老板，P1 真机）：完成/巡检弹窗遮挡游戏画面 → 视觉定位失锁。
#   老板口语把这条也叫「F225 弹窗项」，但 F225 已被 15:32 的贴界低效绕行修复占用，正式编号 F226。
#   现场：本轮任务完成弹窗 + 巡检弹窗盖在游戏窗口上，把小地图糊住，live_pos 的 score 从 0.89
#   掉到 0.60、坐标冻结不动，扫描直接盲飞。
#   病根：老实现 MessageBoxW + MB_TOPMOST | MB_SETFOREGROUND —— 抢前台、一直置顶、还得人手点
#   「确定」才消失（老板睡觉/挂机时等于永久遮挡）；MessageBox 也没法指定落点，框子常出现在屏幕
#   中上部，正好压小地图。
#   现在改成**纯 ctypes 自绘弹窗**（零第三方依赖，仍在独立 DETACHED 子进程里跑，不阻塞主进程）：
#     1) 约 20 秒自动关闭（AUTO_MS），不需要任何人点确认 —— 「完成必弹窗」的要求照旧满足；
#     2) 不抢焦点：WS_EX_NOACTIVATE（不激活、不进 Alt+Tab）+ WS_EX_TOOLWINDOW，
#        显示用 ShowWindow(SW_SHOWNOACTIVATE)，抬层级只用 SetWindowPos(SWP_NOACTIVATE)；
#     3) 不长期置顶：只有前 3 秒（TOPMOST_MS）带 WS_EX_TOPMOST，WM_TIMER 到点撤成 NOTOPMOST；
#     4) 落屏幕右下角（sw-W-40, sh-H-80），主动避开左上小地图与屏幕中心准心。
#   ★ 为什么不用 tkinter：本机游戏运行时的 toolkit python（3.7.6）**能 import tkinter，但缺
#     Tcl/Tk 数据目录**（"Can't find a usable init.tcl"），建窗必抛 TclError → 静默掉进 MessageBox
#     兜底，等于没修（本轮实测踩过这个坑）。所以这里只用 ctypes 直调 user32 / gdi32。
import sys

title = sys.argv[1]
body = sys.argv[2]
_warn = (len(sys.argv) > 3 and sys.argv[3] == "warn")

AUTO_MS = 20000          # 自动关闭时长：约 20 秒
TOPMOST_MS = 3000        # 只在前 3 秒置顶，之后落回普通层级
W, H = 470, 176
WS_EX_NOACTIVATE = 0x08000000   # 显示但不激活、不进 Alt+Tab
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008


def _fallback():
    # ctypes 自绘失败时的兜底：MessageBoxTimeoutW（user32 导出，带超时自关）。
    # 注意这里**不传** MB_TOPMOST / MB_SETFOREGROUND：宁可少抢一点可见度，
    # 也不能再把它变成抢前台且必须手点的常驻遮罩。
    # （写成 # 注释而非 docstring：整段源码塞在 r 字符串里，三引号会提前闭合外层）
    import ctypes
    MB_ICONWARNING = 0x30
    MB_ICONINFORMATION = 0x40
    icon = MB_ICONWARNING if _warn else MB_ICONINFORMATION
    try:
        ctypes.windll.user32.MessageBoxTimeoutW(None, body, title, 0x0 | icon, 0, AUTO_MS)
    except Exception:
        ctypes.windll.user32.MessageBoxW(None, body, title, 0x0 | icon)


try:
    import ctypes
    import ctypes.wintypes as wt

    u32 = ctypes.windll.user32
    gdi = ctypes.windll.gdi32
    k32 = ctypes.windll.kernel32

    class _WNDCLASSEXW(ctypes.Structure):
        _fields_ = [("cbSize", wt.UINT), ("style", wt.UINT), ("lpfnWndProc", ctypes.c_void_p),
                    ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                    ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON), ("hCursor", wt.HANDLE),
                    ("hbrBackground", wt.HBRUSH), ("lpszMenuName", wt.LPCWSTR),
                    ("lpszClassName", wt.LPCWSTR), ("hIconSm", wt.HICON)]

    class _PAINTSTRUCT(ctypes.Structure):
        _fields_ = [("hdc", wt.HDC), ("fErase", wt.BOOL), ("rcPaint", wt.RECT),
                    ("fRestore", wt.BOOL), ("fIncUpdate", wt.BOOL),
                    ("rgbReserved", ctypes.c_byte * 32)]

    class _MSG(ctypes.Structure):
        _fields_ = [("hwnd", wt.HWND), ("message", wt.UINT), ("wParam", wt.WPARAM),
                    ("lParam", wt.LPARAM), ("time", wt.DWORD), ("pt", wt.POINT)]

    _WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

    WM_PAINT, WM_TIMER, WM_CLOSE, WM_DESTROY = 0x000F, 0x0113, 0x0010, 0x0002
    WS_POPUP = 0x80000000
    SW_SHOWNOACTIVATE = 4
    HWND_NOTOPMOST = -2
    SWP_NOACT = 0x0001 | 0x0002 | 0x0010          # NOSIZE | NOMOVE | NOACTIVATE
    DT_LEFT, DT_WORDBREAK, DT_NOPREFIX = 0x0, 0x10, 0x800
    DEFAULT_CHARSET, CLEARTYPE_QUALITY = 1, 5
    # COLORREF 是 BGR 顺序；配色沿用旧版：警告=浅红底/深红字，普通=浅黄底/深蓝标题
    BgBg = 0x00EAF0FD if _warn else 0x00E1F8FF
    FgTitle = 0x001C1CB7 if _warn else 0x000D47A1

    u32.CreateWindowExW.restype = wt.HWND
    u32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
                                    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID]
    u32.DefWindowProcW.restype = ctypes.c_ssize_t
    u32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    u32.DrawTextW.argtypes = [wt.HDC, wt.LPCWSTR, ctypes.c_int, ctypes.POINTER(wt.RECT), wt.UINT]
    u32.BeginPaint.restype = wt.HDC
    u32.GetMessageW.argtypes = [ctypes.POINTER(_MSG), wt.HWND, wt.UINT, wt.UINT]
    u32.FillRect.argtypes = [wt.HDC, ctypes.POINTER(wt.RECT), wt.HANDLE]
    gdi.CreateFontW.restype = wt.HANDLE
    gdi.CreateFontW.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD,
                                wt.DWORD, wt.DWORD, wt.DWORD, wt.DWORD, wt.LPCWSTR]
    gdi.CreateSolidBrush.restype = wt.HANDLE
    gdi.SelectObject.restype = wt.HANDLE
    gdi.SelectObject.argtypes = [wt.HDC, wt.HANDLE]
    gdi.SetBkMode.argtypes = [wt.HDC, ctypes.c_int]
    gdi.SetTextColor.argtypes = [wt.HDC, wt.DWORD]
    gdi.DeleteObject.argtypes = [wt.HANDLE]

    def _draw(hdc):
        rc = wt.RECT(0, 0, W, H)
        br = gdi.CreateSolidBrush(BgBg)
        u32.FillRect(hdc, ctypes.byref(rc), br)
        gdi.DeleteObject(br)
        gdi.SetBkMode(hdc, 1)                    # TRANSPARENT

        def _text(s, x, y, w, h, size, bold, color):
            f = gdi.CreateFontW(-size, 0, 0, 0, 700 if bold else 400, 0, 0, 0,
                                DEFAULT_CHARSET, 0, 0, CLEARTYPE_QUALITY, 0, "Microsoft YaHei UI")
            old = gdi.SelectObject(hdc, f)
            gdi.SetTextColor(hdc, color)
            r = wt.RECT(x, y, x + w, y + h)
            u32.DrawTextW(hdc, s, -1, ctypes.byref(r), DT_LEFT | DT_WORDBREAK | DT_NOPREFIX)
            gdi.SelectObject(hdc, old)
            gdi.DeleteObject(f)

        _text(title, 14, 10, W - 28, 26, 16, True, FgTitle)
        _text(body, 14, 40, W - 28, H - 84, 12, False, 0x00212121)
        _text("本窗口约 %d 秒后自动关闭（不抢焦点、不长期置顶，避免遮挡游戏小地图导致定位失效）"
              % (AUTO_MS // 1000), 14, H - 34, W - 28, 24, 10, False, 0x00757575)

    def _proc(hwnd, msg, wp, lp):
        if msg == WM_PAINT:
            ps = _PAINTSTRUCT()
            hdc = u32.BeginPaint(hwnd, ctypes.byref(ps))
            try:
                _draw(hdc)
            finally:
                u32.EndPaint(hwnd, ctypes.byref(ps))
            return 0
        if msg == WM_TIMER:
            if wp == 1:                          # 3 秒到：撤掉置顶
                u32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOACT)
            elif wp == 2:                        # 20 秒到：自动关闭
                u32.KillTimer(hwnd, 2)
                u32.DestroyWindow(hwnd)
            return 0
        if msg == WM_CLOSE:
            u32.DestroyWindow(hwnd)
            return 0
        if msg == WM_DESTROY:
            u32.PostQuitMessage(0)
            return 0
        return u32.DefWindowProcW(hwnd, msg, wp, lp)

    u32.SetProcessDPIAware()
    _hinst = k32.GetModuleHandleW(None)
    _cls = "MarvisTaskNotify_%d" % k32.GetCurrentProcessId()
    _wndproc = _WNDPROC(_proc)                   # 必须存全局引用，否则回调被回收
    _wc = _WNDCLASSEXW()
    _wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
    _wc.lpfnWndProc = ctypes.cast(_wndproc, ctypes.c_void_p)
    _wc.hInstance = _hinst
    _wc.lpszClassName = _cls
    _wc.hCursor = u32.LoadCursorW(None, 32512)   # IDC_ARROW
    if not u32.RegisterClassExW(ctypes.byref(_wc)):
        raise OSError("RegisterClassExW failed")

    _sw, _sh = u32.GetSystemMetrics(0), u32.GetSystemMetrics(1)
    _x, _y = max(0, _sw - W - 40), max(0, _sh - H - 80)   # 右下角：避开小地图与准心
    _hwnd = u32.CreateWindowExW(WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST, _cls, title,
                                WS_POPUP, _x, _y, W, H, None, None, _hinst, None)
    if not _hwnd:
        raise OSError("CreateWindowExW failed")
    u32.ShowWindow(_hwnd, SW_SHOWNOACTIVATE)     # 显示但**不激活**
    u32.UpdateWindow(_hwnd)
    u32.SetTimer(_hwnd, 1, TOPMOST_MS, None)
    u32.SetTimer(_hwnd, 2, AUTO_MS, None)
    _msg = _MSG()
    while u32.GetMessageW(ctypes.byref(_msg), None, 0, 0) > 0:
        u32.TranslateMessage(ctypes.byref(_msg))
        u32.DispatchMessageW(ctypes.byref(_msg))
except Exception:
    _fallback()
"""


def popup(title, body, warn=False):
    """另起独立进程弹一个约 20 秒自关的提醒窗（F225：不抢焦点、不长期置顶）。

    主进程立即返回，不阻塞。返回 pid，失败 0。
    """
    try:
        code = os.path.join(HERE, "_popup_once.py")
        # 不落盘临时脚本（避免给项目塞垃圾文件）：直接把源码交给 python -c
        p = subprocess.Popen(
            [sys.executable, "-c", _POPUP_SRC, str(title), str(body), "warn" if warn else "ok"],
            cwd=HERE, creationflags=DETACHED,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return p.pid
    except Exception:
        return 0


def toast(text, sub="", sec=0):
    """右下角浮窗；sec=0 常驻（被下一条顶掉）。失败静默，绝不影响任务退出。"""
    try:
        import toast as _t
        return _t.notify(text, sec=sec, sub=sub)
    except Exception:
        return 0


def done(title, body="", sub="", popup_box=True, warn=False):
    """任务完成统一提醒：常驻 toast + 右下角自关小窗（默认两个都发，F226：不抢焦点/不长期置顶）。"""
    line = title if not body else "%s：%s" % (title, body)
    toast(line, sub=sub, sec=0)
    if popup_box:
        txt = body or title
        if sub:
            txt = "%s\n\n%s" % (txt, sub)
        popup(title, txt, warn=warn)
    return True


if __name__ == "__main__":
    # 手工自测：python tasknotify.py "标题" "正文"
    _t = sys.argv[1] if len(sys.argv) > 1 else "Marvis 任务完成"
    _b = sys.argv[2] if len(sys.argv) > 2 else "自测弹窗：能看到就说明通道正常"
    done(_t, _b)
    print("sent", flush=True)
