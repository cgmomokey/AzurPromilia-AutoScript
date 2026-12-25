# -*- coding: utf-8 -*-
"""toast.py —— 屏幕右下角常驻提示条（不抢焦点、置顶、可跨脚本调用）。

老板 2026-12-07 口径：
    游戏在前台窗口，对话里的"请点击确定"基本看不到，所以凡是需要老板介入
    （点确认/切窗口/手动操作）时，除了对话回复，还要在**屏幕右下角**弹一条提示。

为什么放右下角：
    实测游戏窗口 rect=(70,40)-(1686,979)，客户区 1600x900 @(78,71)；屏幕 1920x1200。
    窗口正下方 y>979 整条 1920px 全宽都是空桌面，竖条 x>1686 也空着。
    提示条固定贴在右下角（y 约 1088~1184），既醒目又**完全不覆盖游戏客户区**，
    不会污染任何按客户区截图的模板匹配（tp_map.scan / SIFT 配准）。

两种用法：
    # 1) 命令行（最常用，不阻塞调用方）
    python toast.py "需要在对话里点确定" --sec 20
    python toast.py "扫图已暂停，请勿操作鼠标" --sec 0      # 0 = 常驻，直到被下一条顶掉

    # 2) 代码内非阻塞调用
    import toast
    toast.notify("需要在对话里点确定", sec=20)              # 立即返回，弹窗活在自己的进程里
    toast.notify_wait("倒计时结束自动关", sec=5)            # 阻塞版，测试用

设计约束：
    - 不抢焦点：窗口置 WS_EX_NOACTIVATE + WS_EX_TOOLWINDOW，出现时不切前台、不夺键鼠。
    - 只保留一条：新提示出现时先关掉上一条（避免叠成一摞挡住桌面）。
    - 纯标准库（tkinter + ctypes），不依赖项目其它模块，任何脚本都能 import。
"""
import ctypes
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = os.path.join(HERE, "temp")
PID_FILE = os.path.join(TMP, "toast_pid.json")

W, H = 560, 104          # 提示条尺寸
MARGIN = 16              # 距屏幕右/下边距
BG = "#101418"           # 深底
FG = "#FFD24A"           # 亮黄字（游戏画面偏亮，黄字最容易扫到）
SUB = "#9AA4AE"          # 次要灰
BORDER = "#FFD24A"

GWL_EXSTYLE = -20
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TOOLWINDOW = 0x00000080
HWND_TOPMOST = -1
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040


def _screen():
    """主屏尺寸（DPI 感知后取）。"""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    u = ctypes.windll.user32
    return u.GetSystemMetrics(0), u.GetSystemMetrics(1)


def _kill_prev():
    """关掉上一条提示，避免叠成一摞。"""
    try:
        if not os.path.exists(PID_FILE):
            return
        d = json.load(open(PID_FILE, encoding="utf-8"))
        pid = int(d.get("pid") or 0)
        if pid:
            subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                           capture_output=True, creationflags=0x08000000)
    except Exception:
        pass
    try:
        os.remove(PID_FILE)
    except Exception:
        pass


def _no_activate(win):
    """把窗口标成「不激活」工具窗，并重新贴顶，出现时不抢前台。"""
    u = ctypes.windll.user32
    hwnd = int(win.winfo_id())
    # tkinter 的 winfo_id 是子窗，取顶层 root 的句柄
    hwnd = int(u.GetParent(hwnd)) or hwnd
    style = u.GetWindowLongW(hwnd, GWL_EXSTYLE)
    u.SetWindowLongW(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
    u.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                   SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW)
    return hwnd


def show(text, sec=20, sub=""):
    """显示一条右下角提示；sec<=0 表示常驻（被下一条顶掉或进程被杀才消失）。"""
    import tkinter as tk

    _kill_prev()
    sw, sh = _screen()
    x = sw - W - MARGIN
    y = sh - H - MARGIN

    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.configure(bg=BORDER)
    root.geometry("%dx%d+%d+%d" % (W, H, x, y))

    inner = tk.Frame(root, bg=BG)
    inner.place(x=2, y=2, width=W - 4, height=H - 4)

    tk.Label(inner, text=text, bg=BG, fg=FG, font=("Microsoft YaHei", 13, "bold"),
             anchor="w", justify="left", wraplength=W - 40).place(x=16, y=14)
    tip = sub or ("%d 秒后自动消失" % sec if sec and sec > 0 else "常驻提示 · 新提示会顶掉本条")
    tk.Label(inner, text=tip, bg=BG, fg=SUB, font=("Microsoft YaHei", 9),
             anchor="w").place(x=16, y=H - 34)

    root.update_idletasks()
    _no_activate(root)
    try:
        json.dump({"pid": os.getpid(), "text": text, "ts": time.time()},
                  open(PID_FILE, "w", encoding="utf-8"), ensure_ascii=False)
    except Exception:
        pass

    if sec and sec > 0:
        root.after(int(sec * 1000), root.destroy)
    else:
        root.after(600000, root.destroy)      # 兜底 10 分钟，防止僵尸窗口
    root.mainloop()
    try:
        os.remove(PID_FILE)
    except Exception:
        pass


def notify(text, sec=20, sub=""):
    """非阻塞：另起独立进程弹提示，立即返回（主流程/游戏操作不被卡住）。"""
    try:
        p = subprocess.Popen(
            [sys.executable, os.path.abspath(__file__), str(text),
             "--sec", str(int(sec)), "--sub", str(sub or "")],
            cwd=HERE, creationflags=0x08000000,          # DETACHED_PROCESS
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return p.pid
    except Exception:
        return 0


def notify_wait(text, sec=5, sub=""):
    """阻塞版：弹到关闭为止（给测试/需要确保被看到的一次性提示用）。"""
    return show(text, sec=sec, sub=sub)


def main(argv):
    text = argv[1] if len(argv) > 1 else "Marvis 提示"
    sec = 20
    sub = ""
    i = 2
    while i < len(argv):
        if argv[i] == "--sec" and i + 1 < len(argv):
            sec = int(float(argv[i + 1])); i += 2
        elif argv[i] == "--sub" and i + 1 < len(argv):
            sub = argv[i + 1]; i += 2
        else:
            i += 1
    show(text, sec=sec, sub=sub)


if __name__ == "__main__":
    main(sys.argv)
