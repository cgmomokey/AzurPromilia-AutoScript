# -*- coding: utf-8 -*-
"""窗口守护：游戏窗口 / 前台状态异常时立刻停止扫图
================================================
两种情形分开处理，避免误停：
1) 游戏窗口句柄失效（UI 关了、进程退了、窗口没了）→ 立即停，不再发键
2) 前台不是游戏窗口（被别的窗口挡住/失焦）→ 先尝试拉回前台，连续 GRACE 秒拉不回才停
   （之前"窗口没了还乱跑"就是失焦到 APbetterMap 后脚本继续盲飞造成的）
StopSweep 继承 KeyboardInterrupt，直接复用脚本已有的停止/释放按键流程。
"""
import ctypes
import ctypes.wintypes as wt
import time

u32 = ctypes.windll.user32

GRACE = 8.0          # 秒：失焦容忍时长（期间尝试拉回前台）
RETRY_EVERY = 2.0    # 秒：拉回前台的尝试间隔
MAX_PULLS = 2        # 最多抢焦点次数；再拉不回就不再打扰用户，直接计时停止
VK_MENU, KEYEVENTF_KEYUP = 0x12, 0x0002


class StopSweep(KeyboardInterrupt):
    pass


def window_alive(hwnd):
    """窗口是否还存在且有标题（UI 关闭/进程退出 → False）"""
    if not hwnd:
        return False
    try:
        if not u32.IsWindow(hwnd):
            return False
        if u32.GetWindowTextLengthW(hwnd) <= 0:
            return False
    except Exception:
        return False
    return True


def is_foreground(hwnd):
    try:
        return u32.GetForegroundWindow() == hwnd
    except Exception:
        return False


def pull_front(hwnd):
    """温和地把游戏拉回前台（Alt 轻点 + SetForegroundWindow）"""
    try:
        u32.keybd_event(VK_MENU, 0, 0, 0)
        u32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
        u32.SetForegroundWindow(hwnd)
        u32.BringWindowToTop(hwnd)
        return is_foreground(hwnd)
    except Exception:
        return False


class Guard:
    """每帧调 check()：正常就静默返回，异常抛 StopSweep

    提供 on_pause/on_resume 时进入「让位模式」：失焦不抢焦点，立刻让位（释放按键、
    丢弃后续输入），grace 内回到游戏就自动继续，超时才停止扫图。
    未提供回调时保持旧行为：温和地尝试把游戏拉回前台，拉不回则停止。
    """

    def __init__(self, hwnd, grace=GRACE, on_pause=None, on_resume=None):
        self.hwnd = hwnd
        self.grace = float(grace)
        self.lost_since = None
        self.retry_t = 0.0
        self.warned = False
        self.pulls = 0
        self.on_pause = on_pause
        self.on_resume = on_resume
        self.paused = False

    def check(self, log=None):
        if not window_alive(self.hwnd):
            if self.paused and self.on_resume:
                self.paused = False
                try:
                    self.on_resume()
                except Exception:
                    pass
            raise StopSweep("游戏窗口已关闭（UI 已退出），停止扫图")
        if is_foreground(self.hwnd):
            if self.lost_since is not None and log:
                log("   前台已恢复为游戏窗口，继续扫图")
            if self.paused and self.on_resume:
                self.paused = False
                try:
                    self.on_resume()
                except Exception:
                    pass
            self.lost_since = None
            self.warned = False
            return
        now = time.time()
        if self.lost_since is None:
            self.lost_since = now
            if self.on_pause:
                self.paused = True
                try:
                    self.on_pause()
                except Exception:
                    pass
                if log:
                    log("   游戏不在前台，已让位（释放按键、暂停输入），%.0fs 内回到游戏即继续，"
                        "超时自动停止" % self.grace)
            return
        stayed = now - self.lost_since
        if self.on_pause:
            # 让位模式：绝不抢焦点，只等用户回来
            if stayed >= self.grace:
                raise StopSweep("游戏窗口连续 %.0f 秒不在前台（已让位），停止扫图" % stayed)
            return
        if self.pulls < MAX_PULLS and now - self.retry_t >= RETRY_EVERY:
            self.retry_t = now
            self.pulls += 1
            if pull_front(self.hwnd):
                self.lost_since = None
                if log:
                    log("   检测到失焦，已把游戏窗口拉回前台（第 %d 次）" % self.pulls)
                return
        if stayed >= self.grace:
            raise StopSweep("游戏窗口连续 %.0f 秒不在前台且拉不回，停止扫图" % stayed)
        if not self.warned and log:
            self.warned = True
            log("   ⚠ 游戏窗口不在前台（%.0fs 内尝试拉回，超时即停）" % self.grace)
