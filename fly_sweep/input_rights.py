# -*- coding: utf-8 -*-
"""输入可达性自检（UIPI 完整性级别）—— 纯只读，不碰键鼠、不改任何设置。

★ F356（2026-12-21 老板「一键扫荡无法开始/起来即失败」真修复的护栏层）

【为什么要有这个模块】
  2026-12-21 复现定位报告（output/UI无法运行_复现定位_20261221_v2.md）实测：
  助手界面与 fly_sweep 默认以 **Medium** 完整性级别运行（未提权，继承 explorer），
  而游戏 `AzurPromilia` 由 PCLauncher 以 **High** 启动。
  Windows 的 UIPI（User Interface Privilege Isolation）会把低级别进程发往高级别窗口的
  SendInput 按键/鼠标 **静默丢弃**：`SendInput` 仍然返回"成功条数正常"，游戏里却毫无反应。
  现场表现就是「点了开始，飞起来 45 秒速度恒 0.0 m/s」「起来即失败」，而日志里一个报错都没有 ——
  这正是最难查的那类"静默失败"。

  本模块只做一件事：把「我是谁、游戏窗口是谁、输入能不能送进去」读出来，
  供两端（`助手界面.pyw` 开扫前、`fly_sweep.py` 起飞前）判定并把原因写进日志，
  把"静默丢弃"变成"当场说清"。

【取证方式（全部只读）】
  OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION) → OpenProcessToken(TOKEN_QUERY)
  → GetTokenInformation(TokenIntegrityLevel / TokenElevation)
  → GetWindowThreadProcessId / QueryFullProcessImageNameW
  不注入、不发键、不置前、不写注册表、不碰游戏进程内存。

【兼容】
  主链是 Python 3.7.6（J:\\GAL\\AzurLaneAutoScript\\toolkit\\python.exe），界面是 3.11，
  所以本文件只能用 3.7 合法语法（不用海象、不用 f-string 等号、不用 positional-only）。

用法：
    import input_rights
    d = input_rights.audit()            # 自动找游戏窗口
    if not d["ok"]:
        print(input_rights.describe(d))  # 一句中文，可直接进日志
"""

import ctypes
import os

try:
    from ctypes import wintypes as wt
except ImportError:                                        # pragma: no cover
    import ctypes.wintypes as wt

# ---- 常量 ----
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_QUERY = 0x0008
TOKEN_ELEVATION = 20
TOKEN_INTEGRITY_LEVEL = 25
ERROR_INSUFFICIENT_BUFFER = 122

GAME_TITLES = ("AzurPromilia",)

# 完整性级别 RID → 中文名（数值越大权限越高）
_LEVELS = (
    (0x0000, "Untrusted 不受信任"),
    (0x1000, "Low 低"),
    (0x2000, "Medium 中"),
    (0x2100, "MediumPlus 中高"),
    (0x3000, "High 高"),
    (0x4000, "System 系统"),
    (0x5000, "Protected 受保护"),
)

_advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_user32 = ctypes.WinDLL("user32", use_last_error=True)


class SID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Sid", ctypes.c_void_p), ("Attributes", wt.DWORD)]


class TOKEN_MANDATORY_LABEL(ctypes.Structure):
    _fields_ = [("Label", SID_AND_ATTRIBUTES)]


class TOKEN_ELEVATION_INFO(ctypes.Structure):
    _fields_ = [("TokenIsElevated", wt.DWORD)]


# ---- 函数原型（64 位句柄必须声明，否则会被截断成 32 位）----
_kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
_kernel32.OpenProcess.restype = wt.HANDLE
_kernel32.GetCurrentProcess.argtypes = []
_kernel32.GetCurrentProcess.restype = wt.HANDLE
_kernel32.CloseHandle.argtypes = [wt.HANDLE]
_kernel32.CloseHandle.restype = wt.BOOL
_kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
_kernel32.QueryFullProcessImageNameW.restype = wt.BOOL

_advapi32.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE)]
_advapi32.OpenProcessToken.restype = wt.BOOL
_advapi32.GetTokenInformation.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                         wt.DWORD, ctypes.POINTER(wt.DWORD)]
_advapi32.GetTokenInformation.restype = wt.BOOL
_advapi32.GetSidSubAuthorityCount.argtypes = [ctypes.c_void_p]
_advapi32.GetSidSubAuthorityCount.restype = ctypes.POINTER(ctypes.c_ubyte)
_advapi32.GetSidSubAuthority.argtypes = [ctypes.c_void_p, wt.DWORD]
_advapi32.GetSidSubAuthority.restype = ctypes.POINTER(wt.DWORD)

_user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
_user32.GetWindowThreadProcessId.restype = wt.DWORD
_user32.GetWindowTextLengthW.argtypes = [wt.HWND]
_user32.GetWindowTextLengthW.restype = ctypes.c_int
_user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
_user32.GetWindowTextW.restype = ctypes.c_int
_user32.IsWindowVisible.argtypes = [wt.HWND]
_user32.IsWindowVisible.restype = wt.BOOL


def level_name(rid):
    """RID → 中文级别名。未知返回 'RID 0x%X'。"""
    if rid is None:
        return "未知"
    for v, n in _LEVELS:
        if int(rid) == v:
            return n
    return "RID 0x%X" % int(rid)


def level_rank(rid):
    """RID → 可比较的序号（未知按 Medium 2000 计），只用来比大小。"""
    if rid is None:
        return 0x2000
    return int(rid)


def _token_of_process(h_proc):
    h_tok = wt.HANDLE()
    if not _advapi32.OpenProcessToken(h_proc, TOKEN_QUERY, ctypes.byref(h_tok)):
        return None
    return h_tok


def _token_integrity(h_tok):
    """取 TokenIntegrityLevel 的最后一个 sub-authority（就是完整性 RID）。"""
    need = wt.DWORD(0)
    _advapi32.GetTokenInformation(h_tok, TOKEN_INTEGRITY_LEVEL, None, 0, ctypes.byref(need))
    if not need.value:
        return None
    buf = ctypes.create_string_buffer(need.value)
    if not _advapi32.GetTokenInformation(h_tok, TOKEN_INTEGRITY_LEVEL, buf, need, ctypes.byref(need)):
        return None
    tml = ctypes.cast(buf, ctypes.POINTER(TOKEN_MANDATORY_LABEL)).contents
    sid = tml.Label.Sid
    if not sid:
        return None
    cnt = _advapi32.GetSidSubAuthorityCount(sid)
    if not cnt:
        return None
    n = int(cnt.contents.value)
    if n < 1:
        return None
    sub = _advapi32.GetSidSubAuthority(sid, n - 1)
    if not sub:
        return None
    return int(sub.contents.value)


def _token_elevated(h_tok):
    buf = TOKEN_ELEVATION_INFO()
    need = wt.DWORD(0)
    if not _advapi32.GetTokenInformation(h_tok, TOKEN_ELEVATION, ctypes.byref(buf),
                                         ctypes.sizeof(buf), ctypes.byref(need)):
        return None
    return bool(buf.TokenIsElevated)


def _exe_name(h_proc):
    buf = ctypes.create_unicode_buffer(1024)
    size = wt.DWORD(1024)
    if not _kernel32.QueryFullProcessImageNameW(h_proc, 0, buf, ctypes.byref(size)):
        return ""
    return buf.value or ""


def proc_info(pid):
    """pid → {pid,name,path,integrity_rid,integrity,elevated}；读不到返回 None。"""
    try:
        pid = int(pid)
    except Exception:                                      # noqa: BLE001
        return None
    if not pid:
        return None
    h_proc = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h_proc:
        # 极少数情况下受限查询被拒，退回更窄的权限重试一次
        h_proc = _kernel32.OpenProcess(0x0400, False, pid)  # PROCESS_QUERY_INFORMATION
    if not h_proc:
        return None
    try:
        path = _exe_name(h_proc)
        rid, elev = None, None
        h_tok = _token_of_process(h_proc)
        if h_tok:
            try:
                rid = _token_integrity(h_tok)
                elev = _token_elevated(h_tok)
            finally:
                _kernel32.CloseHandle(h_tok)
        return {
            "pid": pid,
            "name": os.path.basename(path) if path else "",
            "path": path,
            "integrity_rid": rid,
            "integrity": level_name(rid),
            "elevated": elev,
        }
    finally:
        _kernel32.CloseHandle(h_proc)


def self_info():
    """当前进程自身的权限画像。"""
    return proc_info(os.getpid()) or {
        "pid": os.getpid(), "name": "", "path": "",
        "integrity_rid": None, "integrity": "未知", "elevated": None,
    }


def find_windows(titles=GAME_TITLES):
    """按标题精确找可见顶层窗口（只读 EnumWindows）。"""
    want = set(titles)
    out = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def _cb(h, _l):                                        # noqa: ANN001
        try:
            if not _user32.IsWindowVisible(h):
                return True
            n = _user32.GetWindowTextLengthW(h)
            if n <= 0:
                return True
            b = ctypes.create_unicode_buffer(n + 1)
            _user32.GetWindowTextW(h, b, n + 1)
            if b.value in want:
                out.append(int(h))
        except Exception:                                  # noqa: BLE001
            pass
        return True

    try:
        _user32.EnumWindows(_cb, 0)
    except Exception:                                      # noqa: BLE001
        return []
    return out


def hwnd_info(hwnd):
    """hwnd → 该窗口所属进程的权限画像（附 hwnd 字段）。"""
    try:
        hwnd = int(hwnd)
    except Exception:                                      # noqa: BLE001
        return None
    if not hwnd:
        return None
    pid = wt.DWORD(0)
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return None
    d = proc_info(pid.value)
    if d is None:
        return None
    d["hwnd"] = hwnd
    return d


def audit(hwnd=None, titles=GAME_TITLES):
    """核心判定：助手能否把输入送进游戏。

    返回 dict：
        ok          True=级别够（或游戏没开，不拦）
        checked     False=本机/本平台读不到，判不了（调用方按"不拦"处理）
        need_admin  True=必须提权才能注入
        self/target 两端权限画像
        reason      一句中文原因（可直接写日志）
    """
    me = self_info()
    d = {"checked": False, "ok": True, "need_admin": False,
         "self": me, "target": None, "hwnd": 0,
         "reason": "未能读到权限信息（按不拦处理）"}
    try:
        target = None
        if hwnd:
            target = hwnd_info(hwnd)
            if target is None:
                ws = [hwnd_info(h) for h in find_windows(titles)]
                target = next((w for w in ws if w), None)
        else:
            for h in find_windows(titles):
                target = hwnd_info(h)
                if target:
                    break
        if not target:
            d.update({"checked": True, "ok": True,
                      "reason": "未找到游戏窗口（不拦；找不到窗口由 fly_sweep 自己退出）"})
            return d
        d["target"] = target
        d["hwnd"] = target.get("hwnd") or 0
        s_rid = level_rank(me.get("integrity_rid"))
        t_rid = level_rank(target.get("integrity_rid"))
        d["checked"] = True
        if me.get("integrity_rid") is None or target.get("integrity_rid") is None:
            d.update({"ok": True,
                      "reason": "有一端读不到完整性级别（助手 %s / 游戏 %s）→ 无法判定，按不拦处理"
                                % (me.get("integrity"), target.get("integrity"))})
            return d
        if t_rid > s_rid:
            d.update({"ok": False, "need_admin": True,
                      "reason": "输入会被 Windows UIPI 静默丢弃：游戏 %s(%s) 权限高于助手 %s(%s)，"
                                "SendInput 不报错但游戏收不到键" %
                                (target.get("name") or "游戏", target.get("integrity"),
                                 me.get("name") or "助手", me.get("integrity"))})
            return d
        d.update({"ok": True,
                  "reason": "级别够：游戏 %s(%s) ≤ 助手 %s(%s)" %
                            (target.get("name") or "游戏", target.get("integrity"),
                             me.get("name") or "助手", me.get("integrity"))})
        return d
    except Exception as e:                                 # noqa: BLE001
        d.update({"checked": False, "ok": True,
                  "reason": "自检异常（按不拦处理）：%r" % (e,)})
        return d


def describe(d):
    """把 audit() 结果压成一行中文，给日志用。"""
    try:
        return "[输入权限] %s｜%s" % ("可达" if d.get("ok") else "不可达", d.get("reason") or "")
    except Exception:                                      # noqa: BLE001
        return "[输入权限] 状态未知"


def relaunch_elevated(exe, params, cwd=None, show=1):
    """以管理员身份重启本程序（UAC 弹窗由系统负责）。

    返回 (ok, code)：code 为 ShellExecuteW 返回值，32 以上=已拉起；5=用户取消 UAC。
    注意：本函数只是"拉起新进程"，调用方应在成功后结束当前实例，避免双开。
    """
    try:
        SHC = ctypes.WinDLL("shell32", use_last_error=True)
        SHC.ShellExecuteW.argtypes = [wt.HWND, wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR, wt.LPCWSTR, ctypes.c_int]
        SHC.ShellExecuteW.restype = ctypes.c_void_p
        r = SHC.ShellExecuteW(None, "runas", str(exe), str(params or ""), cwd or None, int(show))
        code = int(r) if r is not None else -1
        return (code > 32), code
    except Exception:                                      # noqa: BLE001
        return False, -1


# ============================================================================
# F369（2026-12-22 老板「A｜双击即高权限」）：
#   双击链一直是 explorer -> 商店版 pythonw3.11.exe(Medium)，游戏 AzurPromilia.exe(High)
#   由 PCLauncher 提权启动，Medium→High 的 SendInput 被 UIPI 静默丢弃 → 全程 0.0 m/s。
#   老板选定方案 A：注册一个「最高权限」计划任务（注册时管理员授权一次，之后永不问），
#   双击入口只负责 /Run 它；任务内仍复用 启动界面.ps1 的探测 + 单实例 + 无窗启动，
#   于是 UI 与它拉起的 fly_sweep 都是 High，与游戏同级。
#   注意：这里只调 schtasks.exe 触发**已注册**的任务，不伪造凭据、不绕过 UAC。
# ============================================================================
TASK_NAME = "蓝源扫图助手_公开版_默认启动"


def run_elevated_task(task=TASK_NAME):
    """静默触发「最高权限」计划任务拉起助手（不弹 UAC、不显窗口）。

    返回 (ok, info)：ok=True 表示 schtasks 返回 0；info 为返回码或原始输出片段。
    任务不存在 / 未注册时 ok=False，调用方应回退到 relaunch_elevated（runas）。
    """
    try:
        import subprocess
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0
        cp = subprocess.run(
            ["schtasks.exe", "/Run", "/TN", str(task)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            startupinfo=si, creationflags=0x08000000, timeout=20,
        )
        out = ""
        try:
            out = (cp.stdout or b"").decode("mbcs", "replace").strip()
        except Exception:                                  # noqa: BLE001
            out = ""
        if cp.returncode == 0:
            return True, out
        return False, (out or cp.returncode)
    except Exception as e:                                 # noqa: BLE001
        return False, "%s: %s" % (type(e).__name__, e)


def task_exists(task=TASK_NAME):
    """只读查询计划任务是否已注册（不触发）。"""
    try:
        import subprocess
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 0
        cp = subprocess.run(
            ["schtasks.exe", "/Query", "/TN", str(task)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            startupinfo=si, creationflags=0x08000000, timeout=15,
        )
        return cp.returncode == 0
    except Exception:                                      # noqa: BLE001
        return False


if __name__ == "__main__":
    _d = audit()
    print(describe(_d))
    for _k in ("checked", "ok", "need_admin", "hwnd"):
        print("  %-10s = %r" % (_k, _d.get(_k)))
    print("  self   = %r" % (_d.get("self"),))
    print("  target = %r" % (_d.get("target"),))
