# -*- coding: utf-8 -*-
"""
蓝源扫图助手 · 图形功能面板
==========================
双击 打开助手界面.bat（或本文件）打开，选好地图和扫描方式后点“开始”。

运行页结构（2026-12-08 重构）：

  【第一步 · 选地图】
  新芽山谷（xysg，第一张图） / 弗利斯城邦（fls，第二张图）
  选了图，后面的命令会显式带 --region，两图坐标重叠也不会串数据。

  【第二步 · 选扫描方式】
  1) 全图扫描        —— 低空贴地铺满整张图，能看见地面精灵与闪光标识
  2) 高空快速扫描    —— 全程高飞不压高度，只求把全图快速铺一遍
  3) 传送点周边扫描  —— 按传送点/星脉节点绕圈补扫，默认跳过已标黄的点
  4) 未扫区域补扫    —— 读内置地图内核的涂抹层，只补 map 上没有黄色涂抹的地区

闪光提示抓图（原运行页第 7/17 项）已从运行页移出：飞行时由扫图主链自动采样，
需要手动抓一帧判定时用 fly_sweep\\sparkle_watch.py probe。

精灵蛋功能已暂停（2026-12-04 实测距离反馈不可信，扫图按 --no-egg 运行）。

窗口内热键：F7 开始、F10 停止（F8 / Ctrl+F5 / Ctrl+F6 兼容旧习惯）。
急停：游戏里按 F10，或把鼠标甩到屏幕左上角，或点本界面“停止”。
"""
import os
import re
import sys
import json
import time
import threading
import subprocess
import traceback
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext

HERE = os.path.dirname(os.path.abspath(__file__))
FLY_DIR = os.path.join(HERE, "fly_sweep")
CFG = os.path.join(HERE, "界面配置.json")

# ★ F377（2026-12-22 老板「开发者版 UI 里没看到爱发电打赏连接，也加上，免得下次做公开版上面没了」）：
#   打赏地址原本只从 界面配置.json 的 "打赏地址" 读，配置一旦被覆盖/清空（换机、重打包、
#   点一次"开始"触发 _save_cfg 之外的外部改写）按钮就整体消失。这里给一个内置默认值：
#   配置里为空时用默认地址，配置里填了其它地址则以配置为准。
TIP_URL_DEFAULT = "https://ifdian.net/a/momokey"

# ★ 2026-12-09（老板「UI 的地图很卡」）：限制 OpenCV 线程数。
#   实测 mapcore 首次全局搜索：默认 16 线程 1090ms、2 线程 342ms、1 线程 505ms
#   ——线程多了反而慢（同步开销 > 并行收益），还会把 16 核全占满，
#   同进程的地图渲染/Tk 主线程只能抢剩下的时间片，拖动和滚轮就明显掉帧。
#   这里统一压到 4：搜索够快、又给 UI 留出余量。拿不到 cv2 就跳过（地图页会自己报错）。
try:
    import cv2 as _cv2
    _cv2.setNumThreads(min(4, max(1, os.cpu_count() or 4)))
except Exception:
    pass

# ★ 2026-12-08 内置化（老板铁律）：地图内核已内置在 fly_sweep/mapcore，
#   不再借用外部 APbetterMap 的 venv，也不再引用 J:\GAL\APbetterMap-* 任何路径。
# F434：EXE 版（PyInstaller frozen）只认 exe 自己。exe 自带 cv2/numpy/PIL/psutil，
#   收到 .py 参数时按解释器模式分派执行（见打包入口 exe_entry.py）；若仍把外部
#   Python 排在前面，"独立包"就又变回"必须装 Python"，且版本与 exe 内不一致。
if getattr(sys, "frozen", False):
    PY_CANDIDATES = [sys.executable]
else:
    PY_CANDIDATES = [
        r"J:\GAL\AzurLaneAutoScript\toolkit\python.exe",   # 扫图主链（ALAS 环境）
        sys.executable,
    ]

# ---------- 雷达（观感参照内置地图内核的悬浮窗口样式） ----------
# overlay 默认 zoom=1.0（高度放大）；这里取 0.55：972x468 画布上约看到 1768x851 世界单位，
# 既是一眼能看清周边闪光/传送点的雷达尺度，又不会因放太大而丢参照。
RADAR_ZOOM = 0.55
# ★ F160（老板 2026-12-09「地图不是时时更新，不开始就不更新，黄色覆盖要像 map 那样实时」）：
#   节拍 700→500ms、定位节流 1500→1000ms，并给黄层加了变化哨兵（见 _map_tick）。
RADAR_TICK_MS = 500          # 雷达刷新节拍（定位后台线程 + 闪光/黄层变化重载 + 有变化才重绘）
IDLE_TICK_MS = 2000          # F193：地图页不可见时的节拍（只维持定位，不重绘，省 CPU）
LOC_TICK_MS = 1000           # 定位节流：本地视觉单帧 0.07~2.7s，太密会互相排队
# ★ F275（2026-12-14 老板「UI 定位刷新停摆」）：_loc_refresh 原来只靠 th.is_alive() 判忙，
#   一旦那个线程卡在抓帧锁 / PrintWindow 里变成"活着的僵尸"，is_alive() 永远 True，
#   后续每次刷新都直接 return → 界面定位永久停更（实测：UI 窗口 40s 零像素差异，
#   日志帧数冻结在 411，线程状态全是 Wait UserRequest）。
#   这里给定位线程加存活上限：超过 LOC_TH_STALE_S 还活着就判它卡死，丢弃重开。
LOC_TH_STALE_S = 15.0        # 秒：单个定位线程最长存活时间（正常一轮 ≤3s，最坏一轮 ≤9s）
# ★ F277（2026-12-14）：界面允许使用的"坐标最老年龄"（秒），与 locate_source.LIVE_POS_TTL 对齐。
#   超过这个年龄的坐标一律不拿来在图上画玩家点 —— 宁可明说"定位未出坐标"，
#   也不能拿一分钟前的点冒充实时指针。
LOC_UI_CACHE_S = 20.0
# ★ F309（2026-12-17）指针「值恒死」自愈：连续几拍坐标四元组逐位不变就重置 Tracker。
#   实测 12-17 凌晨：live_pos 每 3.05s 刷一次但 x/y/heading/score 逐位不变，
#   UI 自抓帧把上次锁定值原样回吐，2s 内又被 read_local_follow 当新鲜坐标读回（自己吃自己）。
#   F280 只看抓帧画面签名，而三拍里两拍不抓帧，判不出停滞 —— 这里补一条按「值」判死的闸。
LOC_STALL_N = 6              # 拍：连续 6 拍（约 18s）坐标逐位相同 → 记一条恒死日志（默认不自动重置）
LOC_STALL_AUTO = False       # 是否自动 reset_tracker：默认 False。04:25 实测自动重置会让
                             # 「画面静止」被误判并引发坐标大跳变（3578,3428→2416,5024），
                             # 故默认只留证据不动作；要自愈把这里改 True。
#   （04:25 首版用 3 拍 + rotate_mode，实测人物静止时被误判并触发后端轮换，
#    导致坐标跳变；收敛为 6 拍、且不再轮换抓帧源，避免换源引起画面/坐标突变）
# ★ F276（2026-12-14 老板「这次更新没以前好用，不会实时更新，地图只出现一个玩家指针就不动了」）：
#   F275 的 20s 上限太宽 —— 定位线程一旦卡在 PrintWindow 里，界面就要僵 20 秒才开始自愈，
#   表现正是"指针出现后定住不动"。实测正常一轮（抓帧 30~110ms + mapcore 单帧 0.1~3s）
#   远小于 15s。
# ★ F277（2026-12-14）：F276 把上限压到 8s，同时 F276 又保留了"强制收回抓帧锁"，
#   两者叠加反而更乱：界面线程等锁 6s + 匹配 2.7s 就可能被自己的 8s 上限判成卡死、
#   再开一条新线程去抢同一把锁（线程越堆越多，锁越来越抢不到）。
#   现在：撤掉强制收回（见 wgrab._capture），界面通道等锁封顶 6s，
#   存活上限放到 15s —— 只用来兜"真卡在 PrintWindow 里永不返回"这一种情况。
# ★ F239（2026-12-11 老板「UI 地图不会实时更新了」）：
#   旧链路的三个重绘判据（闪光台账变了 / 黄层格子数变了 / 玩家位移 >1m）全是"变化驱动"，
#   一旦某次 _map_draw 在 render 失败、取景超出、ImageTk 不可用等分支提前 return，
#   而三个判据又恰好都没再变，地图就会长时间停在旧帧，看起来就是"不实时更新"。
#   这里给"最后一次重绘尝试"加超时兜底，保证永远不会永久冻住。
MAP_HEARTBEAT_S = 3.0        # 心跳：超过这么久没重绘过，就强制排一次
MAP_FAIL_BACKOFF_S = 20.0    # 重绘失败后的退避，避免失败状态每秒刷一条日志
# ★ F314（2026-12-17 老板「小地图不要、大地图浮起来、浮层能自己改大小、运行页加上下滚动条」）：
#   F311 的"小地图浮层"整链路退役（MINI_SIZES / _mini_* 全部删除），
#   改成**大地图本体**做 root 内的 place() 浮层（不是 Toplevel、不建进程、不抢键鼠），
#   浮层自己可拖边/角改尺寸、4 档位、位置尺寸持久化；主窗口仍 resizable(False, False) 锁死。
MAPF_SIZES = ((420, 420), (560, 560), (700, 700), (860, 860))   # 档位（第一分量=画布目标边长，方图=1:1）
MAPF_MIN_W, MAPF_MIN_H = 260, 240                              # 拖边/角的下限
MAPF_DEFAULT_I = 1                                             # 默认档：560（1:1 全图能装下）
# ★ F314 补丁（离线几何实测）：浮层外框 = 标题栏 26 + 定位行 24 + 说明行 28 = 78px 装饰高，
#   若把档位直接当外框高度，画布只有 W x (W-78)，宽高比 1.10~1.23，仍然是"宽扁画布装方图"。
#   所以档位只当**画布目标边长**，外框高 = 边长 + 实测装饰高（没挂载前用 78 兜底）。
MAPF_CHROME_FALLBACK = 78
# ★ F312（2026-12-17）：浮层恢复/绘制的证据日志。pythonw 没有控制台，after 回调里抛的异常
#   会被 Tk 的 report_callback_exception 吞进虚无，现场只看到"配置 mini_on=true 但没浮层"。
MINI_LOG = os.path.join(FLY_DIR, "temp", "ui_mini.log")


def _mini_log(msg):
    try:
        d = os.path.dirname(MINI_LOG)
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        with open(MINI_LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + str(msg).rstrip() + "\n")
    except Exception:
        pass
LIVE_PROBE_SEC = 5.0         # s：UI 现场闪光探测的采样间隔（F257：只要助手窗口没最小化就采，与停在哪个页签无关）
# ★ 2026-12-09（老板「UI 的地图很卡」）：原来是 3s。实测一轮 grab+detect ≈156~197ms，
#   而地图页读的是同一块游戏画面；3s 太勤，抓帧和定位线程抢同一份 GPU/CPU，
#   操作地图时会顿。现场闪光不是实时性要求那么高的东西，5s 够用。
# ★ F310（2026-12-17 老板「一张图三个进程共用」）：闪光采样优先吃共享帧，
#   共享帧超龄就自己抓。2.5s 是"比 5s 采样间隔松、比抓帧周期紧"的折中：
#   主扫图 1~2s 抓一拍，正常情况下一定吃得到；写者停了就迅速回落到自己抓。
LIVE_SHARE_ON = os.environ.get("FLY_LIVE_SHARE", "1") != "0"
LIVE_SHARE_MAX_AGE = 2.5

# ★ F396（2026-12-23 老板「游戏窗口不存在就暂停采样和定位」）：
#   游戏关掉后，现场闪光采样线程（sparkle-live）与地图定位线程仍在按拍空转：
#   sparkle_watch.grab() 找不到窗口就返回 None，采样每 4s 醒一次白跑；_loc_refresh
#   照旧每 1s 拉起一个定位线程去 EnumWindows/PrintWindow，全部失败后再退 20s 缓存。
#   CPU 不算高，但日志/抓帧锁/进程互斥全在被无意义地搅动，且状态栏看不出"为什么不动"。
#   这里给采样与定位加一道**游戏窗口存在性闸门**：窗口不在就整段暂停（线程只 sleep，
#   定时器只空转），窗口回来立刻自愈。定时开启游戏 / 定时一键扫荡在 _auto_tick 里，
#   与本闸门无关，照常到点触发。
GAME_WIN_TITLE = "AzurPromilia"   # 与 sparkle_watch._hwnd / fly_sweep 同一判据
GAME_WIN_TTL = 2.0                # s：EnumWindows 结果的缓存时间（节拍 500ms，别每拍都枚举）

# ★F403（2026-12-24 老板「重启条件就改成无法识别、扫图失败，重启」）：
#   定时轮次里扫图非正常结束（返回码 != 0）= 扫图失败 → 关游戏、重启游戏、接着再扫一轮。
#   只对定时链生效（手动点「开始」失败不折腾），最多重扫 AUTO_SCAN_RETRY_MAX 次，
#   防止连续失败时无限重启刷屏。
AUTO_SCAN_RETRY_MAX = 1

# ---------- 地图分类（第一张 / 第二张大地图，命令里叫 region） ----------
MAPS = [
    ("xysg", "新芽山谷（第一张图）",
     "倚风林地 / 雾叶密林 / 缘岩山地 / 狼嚎平原 / 迹影崖谷"),
    ("fls", "弗利斯城邦（第二张图）",
     "丰饶谷地 / 融冬湖 / 迷迹森林 / 终战之痕"),
]


def _boot_region():
    """F193：启动时就按「玩家所在图」定地图，不再死写 xysg。

    取值顺序：temp/live_pos.json（fly_sweep 挂机进程或上一次界面进程写的实时位置，
    20s 内有效）→ 默认 xysg。只决定**首帧**看哪张图，随后由定位结果持续纠正
    （_loc_apply 按坐标切图，玩家换图界面就换图）。
    """
    try:
        if FLY_DIR not in sys.path:
            sys.path.insert(0, FLY_DIR)
        import locate_source as _LS
        live = _LS.read_live() or {}
        reg = str(live.get("region") or "")
        if reg in ("xysg", "fls"):
            return reg
    except Exception:
        pass
    return "xysg"

# ---------- 扫描方式（4 个入口，落到三条不同脚本） ----------
SCAN_TASKS = [
    ("full", "全图扫描（低空贴地）",
     "贴地飞 + 镜头对地，地面精灵与闪光标识可见；遇障碍自动抬升脱障。"
     "从头把选中的这张图铺一遍。"),
    ("high", "高空快速扫描",
     "全程高飞：不压高度、不低头、不追蛋，长航段少换道，只求把全图快速铺一遍。"),
    ("tp", "传送点周边扫描",
     "按传送点 / 星脉节点各绕一圈（外圈 + 内圈），默认跳过圆内覆盖率已达标（map 已标黄）的点。"
     "勾选“强制”则无视覆盖率全部实跑。"),
    ("gap", "未扫区域补扫（map 没黄色的地区）",
     "先读内置地图内核的涂抹层，把没有黄色涂抹的格子按最近传送点切成分区，"
     "再逐个分区：传送到该区传送点 → 只扫该区未扫格。"),
]

# 旧版任务 key → 新版 (region, task)，读老配置时自动迁移
LEGACY_TASK = {
    "low": ("xysg", "full"), "high": ("xysg", "high"),
    "dry": ("xysg", "full"),
    "ring": ("xysg", "tp"), "ring3": ("xysg", "tp"), "ringall": ("xysg", "tp"),
    "fls_low": ("fls", "full"), "fls_high": ("fls", "high"), "fls_dry": ("fls", "full"),
    "fls_ringall": ("fls", "tp"), "fls_ringboss": ("fls", "tp"),
    # 闪光相关入口已移出运行页，老配置一律落到全图扫描
    "radar": ("xysg", "full"), "sparklist": ("xysg", "full"), "sparkprobe": ("xysg", "full"),
    "eggdetect": ("xysg", "full"), "eggtest": ("xysg", "full"),
}

TASK_KEYS = [k for k, _l, _d in SCAN_TASKS]


# ---------- 软件面板数据（模组开关 / 功能台账 / 脚本分区） ----------
SW_DATA = os.path.join(FLY_DIR, "panel_data.json")   # 开关清单与脚本判定（由台账维护）
SW_CFG = os.path.join(FLY_DIR, "panel_config.json")  # 面板勾选结果，fly_sweep.py 启动时读取覆盖
LEDGER = os.path.join(FLY_DIR, "FEATURES.md")        # 功能台账唯一真值源


def _read_text(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def parse_features():
    """从 FEATURES.md 抽出功能表：ID / 功能 / 状态 / 分段 / 引入 / 说明。"""
    rows, section = [], ""
    for line in _read_text(LEDGER).splitlines():
        s = line.strip()
        if s.startswith("## "):
            section = s[3:].strip()
            continue
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if len(cells) < 4:
            continue
        fid = cells[0].strip("`").strip()
        if not re.match(r"^[A-Z]\d+$", fid):
            continue
        note = cells[-2] if len(cells) >= 6 else ""
        rows.append({"id": fid, "name": cells[1], "status": cells[2],
                     "section": section,
                     "note": re.sub(r"\*\*", "", note)[:220],
                     "intro": cells[-1] if len(cells) >= 6 else ""})
    return rows


def source_defaults():
    """抓 fly_sweep.py 里开关常量的源码默认值，用来和面板值对比。"""
    out = {}
    src = _read_text(os.path.join(FLY_DIR, "fly_sweep.py"))
    for m in re.finditer(r"^([A-Z][A-Z0-9_]{2,})\s*=\s*(True|False|\d+(?:\.\d+)?)\s*(?:#.*)?$",
                         src, re.M):
        key, val = m.group(1), m.group(2)
        if val in ("True", "False"):
            out[key] = (val == "True")
        else:
            out[key] = float(val) if "." in val else int(val)
    return out


def _python():
    for p in PY_CANDIDATES:
        if p and os.path.isfile(p):
            return p
    return "python"


class App(object):
    def __init__(self, root):
        self.root = root
        self.proc = None
        self._gate_proc = None      # F236：判闸门 gap_sweep --dry-run 的句柄，stop() 也要能杀它
        self.reader = None
        self.logfile = None
        self.region = tk.StringVar(value=_boot_region())   # 地图分类：xysg / fls（F193：启动按玩家所在图）
        self.task = tk.StringVar(value="full")     # 扫描方式：full / high / tp / gap
        self.legs = tk.StringVar(value="12")
        self.leg = tk.StringVar(value="700")
        self.lane = tk.StringVar(value="260")
        self.egg = tk.BooleanVar(value=True)
        self.force_ring = tk.BooleanVar(value=True)
        self.topmost = tk.BooleanVar(value=True)
        # F201（2026-12-09 老板）：切图自动化。switch_map 从"开扫前必先切图"降级为"强制切到所选图"
        #   （默认关：先扫玩家当前所在图，靠实时定位判图，省掉一次 20~40s 的 homegate 慢切）；
        #   sweep_all = 一键扫荡：这张图扫完自动切另一张图接着扫。
        self.switch_map = tk.BooleanVar(value=False)  # 强制开扫前先切到所选大地图（默认按实时定位自适应）
        self.sweep_all = tk.BooleanVar(value=True)    # 一键扫荡：扫完当前图自动去另一张图继续扫
        # F232（2026-12-10 老板「地图上没有星彩图标」）：地图页星彩/闪光是否连历史点一起画。
        #   默认 False=只画本游戏日（04:00 日界），和旧行为一致；放这里是为了让配置能存回来
        #   （地图页构建在 _load_cfg 之后）。
        self.map_sp_hist = tk.BooleanVar(value=False)
        # F203（2026-12-09 老板）：区块完成率闸门。
        #   老板原话："一件扫荡的地图完成率，设置为每个区块黄区占据90%就默认完成吧，加个设置选项。"
        #   "区块"= 以传送门为基点的 Voronoi 辖区（F112 node_plan.py 已实现），黄区占比由
        #   block_done.py 复用 node_plan.build 的 pct 算；这里只放阈值，0 = 不判（回到 F201 旧口径：
        #   脚本正常退出就算这张图扫完）。
        # F209（2026-12-10 老板「你来调整扫荡阈值」）：实测 xysg 27 个辖区有 17 个恒 0%
        #   （BOSS/星脉辖区面积大、环扫只覆盖内圈），"每个辖区都达标"口径下正数阈值永久拦死。
        #   故拆成两道：① 单辖区黄区阈值；② 达标辖区占比 + 不达标也切图，只记缺口。
        #   实测校准（2026-12-10，xysg 27 个辖区、当轮为新游戏日低基线 region_pct=11.86）：
        #   thr=90 → 1/27 达标、thr=50 → 4/27、thr=10 → 7/27，最高达标率仅 25.9%，
        #   故默认取 thr=50 / pass=20（单辖区涂到一半 + 两成辖区够线即算这张图扫完）。
        #   阈值偏严也不会卡死：不达标只补扫 1 轮，仍不达标记缺口继续切图。
        self.block_thr = tk.StringVar(value="50")     # 每区块黄区占比阈值 %（0=不判）
        self.pass_ratio = tk.StringVar(value="20")    # 达标辖区占比阈值 %（100=全部辖区都要达标）
        # ★ F254（老板 2026-12-12）：「UI 地图显示覆盖率 69%，希望扫到 70% 就切下一张图」。
        #   这是"整图覆盖率达标就切图"的独立判据，口径与状态栏「覆盖 x% 有效区」同源
        #   （embed_map.fraction_detail() 的 valid），老板看得见哪个数就按哪个数切。
        #   0 = 不启用，回到旧行为（区块闸门判完就切）。
        self.cov_goal = tk.StringVar(value="70")      # 整图覆盖率 ≥ __ % 就切下一张图
        self._gate_retry = {}                         # region -> 已补扫轮数（F203 闸门不达标时补扫）
        # ★ F442：补扫有效性核验——_gap_watch 记「刚插入的补扫是哪张图」，跑完读
        #   gap_sweep 的 temp/gap_result_<reg>.json 判它到底干没干活；无效不消耗轮次，
        #   只累计 futile 次数（GAP_FUTILE_MAX 上限，防定位坏掉时无限重试）。
        self._gap_watch = None
        self._gap_futile = {}
        self.GAP_FUTILE_MAX = 3
        # ★ F281（2026-12-14 老板「昨天测试的时候，扫图剩余一部分就切图了，这不太好」）：
        #   原来补扫硬编码只补 1 轮（`tries < 1`），补扫一轮仍不达标就切下一张，
        #   于是图上还剩一片没涂就跳图了。改成可配轮数，默认 2 轮：
        #   第 1 轮 gap_sweep 按 F112 分区补缺口，第 2 轮再补一次残角，之后才记缺口切图。
        #   想回退到旧行为把配置 `gate_retry` 写成 1（或 0 = 不补扫直接切）即可。
        self.gate_retry_max = 2
        self._gate_report = {}                        # region -> (ok, 说明)：本轮完成率判定留痕
        self._cur_reg = None                          # 当前正在跑的那一段归属图（闸门判定用）
        # F158/F159（2026-12-09 老板）：S 跑法 / 姿态守卫 / 旧截图清理
        self.s_run = tk.BooleanVar(value=False)       # 勾上＝飞行轨迹走曲线（S 跑法）
        self.s_mode = tk.StringVar(value="cover")     # cover=全覆盖型 / fast=省时型
        self.pose_watch = tk.BooleanVar(value=True)   # 飞行中姿态守卫（变走路/陆坐骑→空格×3 恢复）
        # F444（2026-12-25 老板）：旧截图清理改为**默认开启**，保留 3 天。
        #   老板口径「这种数据保留一天就够」——公开版 1 天，源码版 3 天（留数据测试）。
        self.auto_clean = tk.BooleanVar(value=True)   # 开扫前清理 temp 旧截图
        self.keep_days = tk.StringVar(value="3")     # 旧截图保留天数
        self._queue = []                              # 多段执行队列 [(label, cmd, cwd, reg)]
        self.pdata, self.pcfg, self.pvars = {}, {}, {}
        try:
            self.pdata = json.loads(_read_text(SW_DATA) or "{}")
        except ValueError:
            self.pdata = {}
        if os.path.exists(SW_CFG):
            try:
                self.pcfg = json.loads(_read_text(SW_CFG))
            except ValueError:
                self.pcfg = {}
        self.pdefaults = source_defaults()
        # ★ F389/F390：状态必须在 _build() 之前就位：运行页「定时一键扫荡」面板构建时要读 _auto_cfg
        #   （2026-12-23 真机实测教训：放在 _build() 之后，面板构建直接 AttributeError 静默失败）
        self._auto_cfg = {}
        self._auto_mode = False      # 本次扫图是否由定时器拉起（_finish 据此关游戏）
        self._auto_busy = False      # 定时链路正忙（防止重复开）
        self._auto_scan_retry = 0    # ★F403：定时轮次扫图失败后已重扫次数（上限 AUTO_SCAN_RETRY_MAX）
        self._auto_lastmsg = ""
        self._auto_vars = {}
        self._auto_lbl = None
        try:
            self._auto_cfg = self._auto_mod().load_cfg()
        except Exception:
            self._auto_cfg = {}
        self._build()
        self._load_cfg()
        # ★ F314：大地图浮层自动恢复（同上必须在 _load_cfg() 之后注册）
        if bool(getattr(self, "_mapf_on", True)):
            self.root.after(900, self._mapf_restore)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        # 2026-12-08：把「开始/停止」按钮的**屏幕物理坐标**自己算出来落盘，
        # 别再让上层靠截图模板匹配去猜（同一按钮先后被认成 (452,332)/(315,489) 就是这么来的）。
        self._ui_calib_path = os.path.join(FLY_DIR, "temp", "ui_buttons.json")
        self._ui_cmd_path = os.path.join(FLY_DIR, "temp", "ui_cmd.txt")
        try:
            self.root.after(600, self._ui_button_calib)
        except Exception:
            pass
        self._ui_cmd_idle = 0
        try:
            self.root.after(800, self._ui_cmd_poll)
        except Exception:
            pass
        # ★ F389（2026-12-23 老板）：定时自动开游戏 → 扫图 → 扫完关游戏。
        #   老板原话：「到点自动打开游戏扫图，扫图完毕自动关闭；定时时间玩家可手动输入 0~24 小时；
        #   只要电脑没关、UI 打开着就行」，且「首次上线自动匹配，可以」= 登录界面模板匹配点开始旅程。
        #   业务动作全在 fly_sweep\auto_sweep.py（不 import fly_sweep 主链，避免互斥/抢键鼠），
        #   这里只负责：定时轮询、调起、扫完回调、关游戏、弹窗汇报。
        try:
            self.root.after(2500, self._auto_tick)
        except Exception:
            pass

    # ---------- 按钮坐标自校准 / 外部指令通道（2026-12-08） ----------
    def _hwnd_top(self):
        """本窗口的顶层 HWND（Tk 的 winfo_id 是子窗口，父级才是真正的窗口框）。"""
        import ctypes
        u = ctypes.windll.user32
        h = self.root.winfo_id()
        p = u.GetParent(h)
        return p or h

    def _dpi_ratio(self):
        """物理像素 / Tk 逻辑像素 的实际倍率。

        不猜系统 DPI：直接拿客户区物理尺寸除 Tk 逻辑尺寸，进程是否 DPI 虚拟化都能对上，
        这样换算出来的坐标和截图（物理像素）同一个坐标系。
        """
        try:
            import ctypes
            from ctypes import wintypes
            u = ctypes.windll.user32
            hwnd = self._hwnd_top()
            cr = wintypes.RECT()
            u.GetClientRect(hwnd, ctypes.byref(cr))
            lw = max(1, self.root.winfo_width())
            lh = max(1, self.root.winfo_height())
            return (cr.right / float(lw), cr.bottom / float(lh))
        except Exception:
            return (1.0, 1.0)

    def _ui_button_calib(self):
        """把「开始/停止」按钮中心换算成屏幕物理坐标，写 temp/ui_buttons.json。

        上层要点按钮时读这个文件即可，不需要截图识别、也不受窗口位置变化影响。
        """
        try:
            import ctypes
            from ctypes import wintypes
            u = ctypes.windll.user32
            hwnd = self._hwnd_top()
            pt = wintypes.POINT(0, 0)
            u.ClientToScreen(hwnd, ctypes.byref(pt))      # 客户区左上角（屏幕物理坐标）
            sx, sy = self._dpi_ratio()
            lx, ly = self.root.winfo_rootx(), self.root.winfo_rooty()
            out = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                   "dpi_ratio": [round(sx, 4), round(sy, 4)],
                   "window": {"x": int(pt.x), "y": int(pt.y),
                              "w": int(self.root.winfo_width() * sx),
                              "h": int(self.root.winfo_height() * sy),
                              "locked": True}}
            for key, btn in (("start", getattr(self, "btn_run", None)),
                             ("stop", getattr(self, "btn_stop", None))):
                if btn is None:
                    continue
                bw = max(1, btn.winfo_width())
                bh = max(1, btn.winfo_height())
                bx = btn.winfo_rootx() - lx
                by = btn.winfo_rooty() - ly
                cx = int(pt.x + (bx + bw / 2.0) * sx)
                cy = int(pt.y + (by + bh / 2.0) * sy)
                out[key] = {"x": cx, "y": cy,
                            "w": int(bw * sx), "h": int(bh * sy)}
            d = os.path.dirname(self._ui_calib_path)
            if d and not os.path.isdir(d):
                os.makedirs(d)
            with open(self._ui_calib_path, "w", encoding="utf-8") as f:
                f.write(json.dumps(out, ensure_ascii=False, indent=1))
        except Exception as e:
            try:
                self.root.after(0, self._w, "[UI] 按钮坐标台账写入失败：%s" % e)
            except Exception:
                pass

    def _ui_cmd_poll(self):
        """读 temp/ui_cmd.txt：start / stop。不依赖窗口焦点与鼠标坐标。

        用法：把 ui_cmd.txt 内容写成 start 或 stop，界面 0.5s 内响应后把文件清空。
        """
        try:
            if os.path.exists(self._ui_cmd_path):
                try:
                    cmd = (open(self._ui_cmd_path, encoding="utf-8").read() or "").strip().lower()
                except Exception:
                    cmd = ""
                if cmd:
                    try:
                        open(self._ui_cmd_path, "w", encoding="utf-8").write("")
                    except Exception:
                        pass
                    try:
                        self.root.after(0, self._w, "[UI] 收到外部指令：%s" % cmd)
                    except Exception:
                        pass
                    if cmd in ("start", "run", "开始"):
                        self.start()
                    elif cmd in ("stop", "halt", "停止"):
                        self.stop()
        except Exception:
            pass
        try:
            self.root.after(500, self._ui_cmd_poll)
        except Exception:
            pass

    # ================= F389：定时自动扫图（到点开游戏 → 扫图 → 扫完关游戏） =================
    # 老板原话（2026-12-23）：「扫图太耗时间了，希望到点自动打开游戏扫图，扫图完毕自动关闭；
    #   时间可以手动输入，玩家可以设置 0~24 小时」「首次上线自动匹配，可以」
    #   「能关就关，不能关也没事，主要是关闭游戏」。
    # 分工：本类只管定时器与弹窗；开游戏/点开始旅程/关游戏都在 fly_sweep\auto_sweep.py。
    def _auto_mod(self):
        d = os.path.abspath(FLY_DIR)
        if d not in sys.path:
            sys.path.insert(0, d)
        import importlib
        import auto_sweep
        # F389：auto_sweep.py 改动后不用重启助手 —— 按文件 mtime 变化热重载，
        # 否则长活的 UI 进程会一直跑 sys.modules 里的旧逻辑（曾导致修好的点击判据
        # 到点触发时仍是老代码）。
        try:
            p = getattr(auto_sweep, "__file__", "")
            mt = os.path.getmtime(p) if p and os.path.isfile(p) else 0
            if getattr(self, "_auto_mod_mt", None) != mt:
                auto_sweep = importlib.reload(auto_sweep)
                self._auto_mod_mt = mt
        except Exception as e:
            try:
                with open(os.path.join(FLY_DIR, "temp", "auto_ui_err.log"), "a",
                          encoding="utf-8") as _f:
                    _f.write("[%s] reload auto_sweep 失败：%s\n"
                             % (time.strftime("%Y-%m-%d %H:%M:%S"), e))
            except Exception:
                pass
        return auto_sweep

    def _auto_state(self, text=None):
        """刷新面板状态行：启用/停用 + 下次触发 + 当前链路状态。"""
        try:
            lbl = getattr(self, "_auto_lbl", None)
            if lbl is None:
                return
            mod = self._auto_mod()
            cfg = getattr(self, "_auto_cfg", None) or mod.load_cfg()
            if text is None:
                if self._auto_busy:
                    text = "正在拉起游戏…"
                elif cfg.get("on"):
                    text = "已启用 · " + mod.next_fire_desc(cfg)
                else:
                    text = "未启用（点上面的大按钮启用）"
            lbl.configure(text=text)
            self._auto_paint()      # ★ F390：状态变了，大按钮跟着换色换字
        except Exception:
            pass

    def _auto_tick(self):
        """20s 轮询一次：到点（同一分钟只触发一次）就拉起定时链路。"""
        try:
            mod = self._auto_mod()
            cfg = mod.load_cfg()           # 每轮重读，改了配置不用重启界面
            self._auto_cfg = cfg
            if getattr(self, "_auto_busy", False):
                self._auto_state()
            elif self.proc is not None:
                self._auto_state("扫图中（定时器待命）")
            elif mod.due(cfg):
                self._auto_fire()
            else:
                self._auto_state()
        except Exception as _e:
            self._auto_state("定时器异常：%s" % _e)
        try:
            self.root.after(20000, self._auto_tick)
        except Exception:
            pass

    def _auto_fire(self, manual=False):
        if self._auto_busy:
            return
        if self.proc is not None:
            self._w("# 定时扫图：已有扫图在跑，本次跳过")
            return
        mod = self._auto_mod()
        cfg = self._auto_cfg or mod.load_cfg()
        if not manual:
            self._auto_cfg = mod.mark_fired(cfg)   # 记下触发时刻，避免同一分钟重复开
        self._auto_busy = True
        self._auto_state("正在拉起游戏…")
        # ★F453（2026-12-25 老板「停止按钮不应该灰色的，在定时扫荡后，停止按钮和 F10
        #   应该同样发挥作用，能让我停止定时扫荡，而不退出」）：
        #   定时链从触发到 `_auto_go() → start()` 之前有一段很长的准备期（prepare_game
        #   要拉启动器、等更新、点「进入游戏」，认窗最长 180s+）。这段时间 `self.proc` 还是
        #   None、start() 还没被调用，而「停止」按钮的 normal 只在 start() 里置
        #   （btn_run disabled / btn_stop normal 那一对）—— 于是整个准备期按钮都停在
        #   建窗时的 disabled 灰态，老板能看到的正好是「正在拉起游戏…」+ 点不动的停止。
        #   这里触发即把按钮切成「开始不可用 / 停止可用」，准备期点击与 F10 完全等效：
        #   stop() 会因 `_auto_busy` 给 auto_sweep 打 request_stop（它每个等待拍都查），
        #   并置「人工停止」标记，收队时不关游戏、不重启、不退出界面。
        try:
            self.btn_run.configure(state="disabled")
            self.btn_stop.configure(state="normal")
        except Exception:
            pass
        self._w("# 定时扫图触发（%s，时间 %s）" % ("手动试运行" if manual else "到点", cfg.get("time")))
        import threading
        threading.Thread(target=self._auto_worker, daemon=True).start()

    def _auto_f10_watch(self, stop_ev):
        """★F398：定时启动期间的游戏内 F10（界面没焦点时 Tk 的 bind_all 收不到 F10）。

        口径与 fly_sweep.py 的全局急停一致：`GetAsyncKeyState(VK_F10)` 50ms 轮询，
        命中即给 auto_sweep 打停止位（`request_stop`），由 auto_sweep 自己在下一个循环拍
        收手 —— 这里只读按键、不发任何键鼠事件。停止条件：本轮定时链结束（stop_ev 置位）。
        """
        try:
            import ctypes
            import time as _t
            u32 = ctypes.windll.user32
        except Exception:
            return
        VK_F10 = 0x79
        mod = self._auto_mod()
        while not stop_ev.is_set():
            try:
                if u32.GetAsyncKeyState(VK_F10) & 0x8000:
                    self._auto_stop_hit = True
                    # ★F432（2026-12-24）：定时链里游戏内按 F10 = 人主动喊停，必须打上
                    #   「人工停止」标记，否则 fly_sweep 被停后返回码非 0，_finish() 会把它
                    #   当成扫图失败 → 关游戏、重启、再扫一轮（老板看到的「按 F10 直接重启」）。
                    #   定时链期间界面通常没焦点，F10 就走这条后台轮询，不经过 UI 的 stop()。
                    self._user_stop = True
                    try:
                        mod.request_stop("F10（定时启动·游戏内）")
                    except Exception:
                        pass
                    self.root.after(0, self._w,
                                    "# 定时链：收到 F10，立即停止（不再点、不再等，含救场等待）")
                    return
            except Exception:
                return
            _t.sleep(0.05)

    def _auto_f10_watch_stop(self):
        """★F432：收掉「游戏内 F10」观察线程。整轮定时链结束时调用，幂等。

        与 `_auto_f10_watch` 配对：那条线程现在从准备阶段一直活到正式扫图结束，
        命中 F10 时会置 `_user_stop=True`，_finish() 据此判定「人工停止、不是扫图失败」。
        """
        ev = getattr(self, "_auto_f10_ev", None)
        self._auto_f10_ev = None
        if ev is not None:
            try:
                ev.set()
            except Exception:
                pass

    def _auto_worker(self):
        mod = self._auto_mod()
        import threading
        stop_ev = threading.Event()
        self._auto_stop_hit = False
        # ★F432：新一轮定时链起点，清掉上一轮遗留的「人工停止」标记。
        self._user_stop = False
        # ★F432：把观察线程的生命期挂到整轮定时链上（准备阶段 + 正式扫图阶段都要能记到 F10）。
        self._auto_f10_ev = stop_ev
        # ★F403：一轮定时链的起点把「扫图失败重扫」计数清零（只有到点触发/手动试运行才算新的一轮，
        #   失败后的自动重扫不走这里，计数保持，所以最多重扫 AUTO_SCAN_RETRY_MAX 次）。
        self._auto_scan_retry = 0
        try:
            threading.Thread(target=self._auto_f10_watch, args=(stop_ev,),
                             daemon=True, name="auto-f10-watch").start()
        except Exception:
            pass
        try:
            ok, msg = mod.prepare_game(logf=lambda s: self.root.after(0, self._w, s))
        except Exception as e:
            ok, msg = False, "准备游戏异常：%r" % (e,)
        finally:
            # ★F432（老板「定时启动里按 F10 直接重启能修吗」）：观察线程必须活到整轮定时链结束。
            #   旧实现在这里无条件 stop_ev.set()，prepare_game 一返回 watcher 就退出 ——
            #   正式开扫那一刻起，游戏内按 F10 没有任何 UI 侧记录，_finish() 只看到返回码非 0，
            #   于是判「扫图失败」去关游戏重启。现在只有准备阶段就失败才收线程，
            #   准备成功则让它继续跑到 _finish() 收队时再停（_auto_f10_watch_stop）。
            if not ok:
                self._auto_f10_watch_stop()
        _hit = bool(getattr(self, "_auto_stop_hit", False))
        if _hit and not ok:
            # ★F453：界面「停止」按钮在准备期也是人工叫停，文案不再只写 F10。
            msg = "已人工停止（界面停止 / F10）：%s" % msg
        try:
            if ok:
                self.root.after(0, self._auto_go, msg)
            else:
                self.root.after(0, self._auto_abort, msg, _hit)
        except Exception:
            pass

    def _auto_go(self, msg):
        self._auto_busy = False
        self._w("# 定时链：%s" % msg)
        if self.proc is not None:
            self._w("# 已有扫图在跑，定时链放弃本次开扫")
            self._auto_state()
            return
        self._auto_mode = True     # 标记：这轮扫完要关游戏
        self._auto_state("已开扫（扫完自动关游戏）")
        self.start()
        if self.proc is None and not self._queue:
            self._auto_mode = False
            self._w("# 定时链：开扫未启动（参数/队列问题），不执行关游戏")
            self._auto_state()

    def _auto_abort(self, msg, quiet=False):
        self._auto_busy = False
        # ★F432：放弃本轮 → 连带收掉游戏内 F10 观察线程，别留后台轮询。
        self._auto_f10_watch_stop()
        self._w("# 定时扫图放弃：%s" % msg)
        # ★F452（2026-12-25）：放弃时旧实现只弹框、不落盘，事后拿不到任何证据 ——
        #   F451 那一轮「准备游戏异常：NameError(...)」就只存在于对话框里，日志里一个字没有。
        #   现在异常原文同时写进 fly_sweep\temp\auto_sweep.log。
        try:
            _m = self._auto_mod()
            if _m is not None and hasattr(_m, "log"):
                _m.log("定时扫图放弃：%s" % msg)
        except Exception:
            pass
        self._auto_state("本次放弃：%s" % msg)
        # ★F453：定时链在准备期就放弃时，必须把按钮还原成「开始可用 / 停止灰」。
        #   这一轮 start() 从未被调用（正常路径里按钮状态由 start()/_finish() 负责切换），
        #   不在这里还原就会留下一个点不动的「开始」，老板只能重启界面。
        try:
            self.btn_run.configure(state="normal")
            self.btn_stop.configure(state="disabled")
        except Exception:
            pass
        if quiet:
            # ★F398：老板按 F10 主动叫停，不再弹「定时扫图未开跑」警告打断人
            # ★F453：同上，界面「停止」按钮在准备期也是人工叫停，同样静默。
            self._w("# 定时链：本次是人工停止（界面停止 / F10），不弹窗")
            return
        try:
            messagebox.showwarning("定时扫图未开跑", str(msg) +
                                   "\n\n详见 fly_sweep\\temp\\auto_sweep.log")
        except Exception:
            pass

    def _auto_restart_worker(self, code):
        """★F403：定时扫图失败后的救场 —— 关游戏 → 重启游戏 → 接着再扫一轮。

        老板口径：「重启条件就改成无法识别、扫图失败，重启」。
        · 「无法识别」由 auto_sweep.prepare_game 的 F403 现场确认负责（认不出界面才重启）；
        · 「扫图失败」走这里：扫图进程非正常结束（返回码 != 0）→ 关游戏、重新拉起、再扫。
        整个过程在后台线程跑，主线程不留阻塞点（F399 教训：模态弹窗会卡死主线程）。
        """
        mod = self._auto_mod()
        import threading
        self._auto_stop_hit = False
        logf = lambda s: self.root.after(0, self._w, s)
        # 与 _auto_worker 一样挂一个游戏内 F10 观察，重扫阶段也能按 F10 收手
        stop_ev = threading.Event()
        self._auto_f10_ev = stop_ev      # ★F432：重扫阶段的 F10 观察同样挂到整轮生命期上
        try:
            threading.Thread(target=self._auto_f10_watch, args=(stop_ev,),
                             daemon=True, name="auto-rescan-f10-watch").start()
        except Exception:
            pass
        try:
            _ok, _msg = mod.close_game(close_launcher=False, logf=logf)
        except Exception as e:
            _ok, _msg = False, "关游戏异常：%r" % (e,)
        try:
            self.root.after(0, self._w,
                            "# 定时链：扫图失败（返回码 %s）后关游戏：%s / %s"
                            % (code, "OK" if _ok else "FAIL", _msg))
        except Exception:
            pass
        try:
            time.sleep(float(getattr(mod, "RESCUE_AFTER_CLOSE", 8.0)))
        except Exception:
            pass
        try:
            ok, msg = mod.prepare_game(logf=logf)
        except Exception as e:
            ok, msg = False, "重启游戏异常：%r" % (e,)
        finally:
            # ★F432：同 _auto_worker —— 只有重启阶段就失败才收线程；重启成功则让 F10 观察
            #   继续覆盖接下来的重扫阶段，否则重扫里按 F10 又会被判成「扫图失败」再重启。
            if not ok:
                self._auto_f10_watch_stop()
        if getattr(self, "_user_stop", False):
            # ★F432：重启/准备过程中老板按了 F10 → 不再重扫，按人工停止收队。
            try:
                self.root.after(0, self._auto_abort, "已人工停止（界面停止 / F10）：%s" % msg, True)
            except Exception:
                pass
            return
        if ok:
            try:
                self.root.after(0, self._auto_go, "扫图失败后重启成功：%s" % msg)
            except Exception:
                pass
        else:
            try:
                self.root.after(0, self._auto_abort,
                                "扫图失败（返回码 %s）后重启也没进游戏：%s" % (code, msg),
                                bool(getattr(self, "_auto_stop_hit", False)))
            except Exception:
                pass

    def _auto_close_worker(self):
        mod = self._auto_mod()
        cfg = self._auto_cfg or mod.load_cfg()
        try:
            ok, msg = mod.close_game(close_launcher=bool(cfg.get("close_launcher", True)),
                                     logf=lambda s: self.root.after(0, self._w, s))
        except Exception as e:
            ok, msg = False, "关游戏异常：%r" % (e,)
        try:
            self.root.after(0, self._auto_closed, ok, msg)
        except Exception:
            pass

    def _auto_closed(self, ok, msg):
        self._w("# 定时扫图收队：%s" % msg)
        self._auto_state()
        try:
            if not ok:
                # 成功时不再弹第二个窗（_finish 已弹「扫荡完成」，老板要的是有提示、不是连弹）
                messagebox.showwarning("定时扫图完成，但游戏没关掉",
                                       "%s\n\n可手动关闭，或把界面以最高权限重开。" % msg)
        except Exception:
            pass

    def _auto_paint(self):
        """★ F390：按启用状态给「定时一键扫荡」大按钮换色换字（醒目即状态）。"""
        try:
            btn = getattr(self, "btn_auto", None)
            v = getattr(self, "_auto_vars", {}) or {}
            _von = v.get("on")
            on = bool(_von.get()) if _von is not None else False
            if btn is not None:
                # ★F393：按钮缩到与「开始」同宽（12 字符），文案跟着缩短
                if on:
                    btn.configure(text="定时已启用·取消", bg="#e8453c",
                                  activebackground="#c5372f")
                else:
                    btn.configure(text="定时一键扫荡", bg="#1f6feb",
                                  activebackground="#1a5fce")
        except Exception:
            pass

    def _auto_toggle(self):
        """★ F390：大按钮 = 启用/取消定时（顺带把时间输入框一起存盘）。"""
        v = getattr(self, "_auto_vars", {}) or {}
        von = v.get("on")
        if von is None:
            return
        von.set(not bool(von.get()))
        self._auto_save()

    def _auto_refresh(self):
        """★F437：手动刷掉「今天已跑过」，当天到点还能再触发一次（设置不变）。"""
        mod = self._auto_mod()
        cfg = getattr(self, "_auto_cfg", None) or mod.load_cfg()
        if not mod.reset_fire(cfg, why="界面点「刷新定时」"):
            messagebox.showerror("刷新失败", "写不了 fly_sweep\\temp\\auto_sweep.json")
            return
        self._auto_cfg = cfg
        self._auto_state()
        try:
            self.status.configure(text="定时触发记录已刷新：%s 到点会再触发一次"
                                       % (cfg.get("time") or ""))
        except Exception:
            pass
        self._w("# 定时：已刷新今天「已跑过」的记录，%s 到点可再触发" % (cfg.get("time") or ""))

    def _auto_pick_launcher(self):
        """★ F441：手选启动器 launcher.exe，写进 auto_sweep.json 的 launcher。

        老板口径是「启动游戏做成通用的，不管谁电脑第一次都搜索寻找客户端」——
        自动搜索（配置/缓存/环境变量/AzurAssistant 配置/进程反查/注册表/扫盘）覆盖不到
        的少数装法（绿色版拷在移动硬盘、目录名被改过），用这个按钮指一次就够，
        之后 launcher_path() 永远优先用这里的手填值。
        """
        try:
            from tkinter import filedialog
            p = filedialog.askopenfilename(
                title="选择游戏启动器（launcher.exe）",
                filetypes=[("启动器 exe", "*.exe"), ("所有文件", "*.*")])
        except Exception as e:
            try:
                messagebox.showerror("打开选择框失败", repr(e))
            except Exception:
                pass
            return
        if not p:
            return
        if not p.lower().endswith(".exe"):
            messagebox.showwarning("不是 exe", "请选启动器本体（launcher.exe）。")
            return
        try:
            mod = self._auto_mod()
            cfg = getattr(self, "_auto_cfg", None) or mod.load_cfg()
            cfg["launcher"] = p
            mod.save_cfg(cfg)
            self._auto_cfg = cfg
        except Exception as e:
            messagebox.showerror("保存失败", "写不了 fly_sweep\\temp\\auto_sweep.json\n%s" % (e,))
            return
        try:
            self._auto_launcher_lbl.configure(text="启动器：%s" % os.path.basename(p),
                                              foreground="#0a6b2d")
        except Exception:
            pass
        try:
            self.status.configure(text="启动器已记住：%s" % p)
        except Exception:
            pass
        self._w("# 定时：启动器已手填 → %s" % p)

    def _auto_time_commit(self, event=None):
        """★ F390：时间框回车/失焦即存。

        ★F395（2026-12-23 老板「定时有问题，可以任意输入数字，这不好，数值限定在
        24 小时内，格式错了就不行」）：格式不对就**不保存**，并把框里的坏值退回盘上
        那份合法时间 —— 不让界面上挂着一个「看着改好了、其实没存、也不会触发」的值。
        """
        v = getattr(self, "_auto_vars", {}) or {}
        t = v.get("time")
        if t is None:
            return
        mod = self._auto_mod()
        raw = str(t.get()).strip()
        hm = mod.parse_hhmm(raw)
        if hm is None:
            keep = self._auto_time_keep(mod)
            try:
                t.set(keep)          # 坏值退回上次合法值，框里不留错字
            except Exception:
                pass
            try:
                self.status.configure(
                    text="时间格式不对：%s —— 只认 HH:MM（4:30 / 04:30），0:00~23:59；"
                         "没保存，仍是 %s" % (raw, keep))
            except Exception:
                pass
            self._auto_state()
            return
        t.set(mod.fmt_hhmm(hm))
        self._auto_save()

    def _auto_time_keep(self, mod):
        """取「盘上那份合法时间」当兜底（读不到就用默认 04:30）。"""
        try:
            keep = str((getattr(self, "_auto_cfg", None) or mod.load_cfg()).get("time") or "")
        except Exception:
            keep = ""
        try:
            if mod.parse_hhmm(keep) is None:
                keep = str(mod.DEFAULT_CFG["time"])
        except Exception:
            keep = keep or "04:30"
        return keep

    def _auto_time_ok(self, proposed):
        """★F395：输入阶段就只放行「数字 + 最多一个冒号」，最长 5 个字符。

        老板「可以任意输入数字，这不好」：字母、符号、多冒号、超长在这里直接挡掉；
        真正的合法性（0:00~23:59）在回车/失焦时由 parse_hhmm 判，判不过不保存。
        本函数必须绝不抛异常 —— Tk 的 validatecommand 一旦异常会永久关掉校验。
        """
        try:
            s = str(proposed or "")
            if len(s) > 5:
                return False
            if s.count(":") + s.count("：") > 1:
                return False
            for ch in s:
                if ch not in "0123456789:：":
                    return False
            return True
        except Exception:
            return True

    def _build_auto_box_run(self, parent):
        """★ F390（2026-12-23 老板「一件扫荡在模组开关里不好，放运行里、开始下面，
        弄个醒目的大按钮 + 输入框」）：F389 面板从模组开关页迁到运行页「开始」下方。

        ★ F393（2026-12-23 老板「红色的按钮太大了，按钮和上面的开始差不多大就行，
        定时一件扫荡，时间设置在后面」）：按钮缩到与「开始」同尺寸（ttk width=12），
        触发时间从独立一行挪到按钮右边，整条压成一行：按钮 → 时间 → 试运行 → 状态。"""
        mod = self._auto_mod()
        cfg = getattr(self, "_auto_cfg", None) or mod.load_cfg()
        box = ttk.LabelFrame(
            parent, text=" 定时一键扫荡（到点自动开游戏 → 扫荡 → 扫完关游戏） ",
            padding=(10, 6))
        box.pack(fill="x", pady=(0, 8))
        r1 = ttk.Frame(box)
        r1.pack(fill="x")
        v_on = tk.BooleanVar(value=bool(cfg.get("on")))
        # ★F393（2026-12-23 老板「红色的按钮太大了，按钮和上面的开始差不多大就行，
        #   定时一件扫荡，时间设置在后面」）：按钮缩到与「开始」同尺寸（ttk width=12），
        #   时间框从独立一行挪到按钮右边，整条压成一行：按钮 → 触发时间 → 试运行 → 状态。
        self.btn_auto = tk.Button(r1, text="定时一键扫荡",
                                  font=("微软雅黑", 10), width=12, height=1,
                                  fg="white", bg="#1f6feb", activeforeground="white",
                                  activebackground="#1a5fce", relief="raised", bd=1,
                                  cursor="hand2", command=self._auto_toggle)
        self.btn_auto.pack(side="left")
        ttk.Label(r1, text="触发时间", font=("微软雅黑", 10)).pack(side="left", padx=(12, 4))
        v_time = tk.StringVar(value=str(cfg.get("time") or "04:30"))
        self._auto_time_entry = tk.Entry(r1, textvariable=v_time, width=5,
                                         font=("Consolas", 12, "bold"), justify="center",
                                         relief="solid", bd=1, fg="#0a4d8c")
        self._auto_time_entry.pack(side="left", padx=(0, 6))
        try:
            self._auto_time_entry.bind("<Return>", self._auto_time_commit)
            self._auto_time_entry.bind("<FocusOut>", self._auto_time_commit)
            # ★F395：输入阶段就只放行数字和冒号（最多 5 字符），彻底堵掉「随便敲」。
            # 注意 validate="key" 只在用户键入/粘贴时校验，程序 set() 不受影响。
            self._auto_time_entry.configure(
                validate="key",
                validatecommand=(self.root.register(self._auto_time_ok), "%P"))
        except Exception:
            pass
        ttk.Button(r1, text="立即试运行",
                   command=lambda: self._auto_fire(manual=True)).pack(side="left", padx=(6, 0))
        # ★F437：白天跑过一次后想再测定时，又不想改时间 —— 点这个就把「今天已跑过」
        #   刷掉，到点照常触发一次（只清触发记录，设置一个不动）。
        ttk.Button(r1, text="刷新定时",
                   command=self._auto_refresh).pack(side="left", padx=(6, 0))
        self._auto_lbl = ttk.Label(r1, text="", foreground="#0a6", font=("微软雅黑", 9))
        self._auto_lbl.pack(side="left", padx=8)
        r3 = ttk.Frame(box)
        r3.pack(fill="x", pady=(4, 0))
        v_close = tk.BooleanVar(value=bool(cfg.get("close_game", True)))
        tk.Checkbutton(r3, text="扫完关游戏", variable=v_close, anchor="w",
                       font=("微软雅黑", 10)).pack(side="left")
        v_launch = tk.BooleanVar(value=bool(cfg.get("close_launcher", True)))
        tk.Checkbutton(r3, text="顺手关启动器（关不掉不算失败）", variable=v_launch,
                       anchor="w", font=("微软雅黑", 10)).pack(side="left", padx=(12, 0))
        v_click = tk.BooleanVar(value=bool(cfg.get("click_start", True)))
        tk.Checkbutton(r3, text="首次上线匹配点「开始旅程」", variable=v_click, anchor="w",
                       font=("微软雅黑", 10)).pack(side="left", padx=(12, 0))
        # ★F394（2026-12-23 老板「开始游戏界面点击后是不是进入加载界面？在正确识别 3D
        #   世界界面之前，鼠标任意点击画面就行」）：月卡/公告这类 2D 层不点就进不到 3D，
        #   但没有月卡素材也不用素材 —— 认不出 3D 世界（小地图圆环）就点一下画面中心。
        v_any = tk.BooleanVar(value=bool(cfg.get("click_any", True)))
        # 单独一行：r3 行三个复选框已占 752px，最小窗口（1120）右栏只有 ~704px，再加一个会被裁。
        r3b = ttk.Frame(box)
        r3b.pack(fill="x", pady=(4, 0))
        tk.Checkbutton(r3b, text="3D 前点画面（跳月卡/公告）", variable=v_any, anchor="w",
                       font=("微软雅黑", 10)).pack(side="left")
        ttk.Label(r3b, text="没认出 3D 世界就在画面中心点一下（认得出月卡就写月卡，动作一样是点一下关掉）",
                  foreground="#666").pack(side="left", padx=(8, 0))
        self._auto_vars = {"on": v_on, "time": v_time, "close_game": v_close,
                           "close_launcher": v_launch, "click_start": v_click,
                           "click_any": v_any}
        ttk.Label(box, text="前提：电脑不关机、本界面开着；时间按本机时钟。"
                            "时间只认 HH:MM（4:30 / 04:30），限定 0:00~23:59；"
                            "写错不保存、也不会触发。"
                            "「今天已跑过」只拦同一份设置：改时间或点「刷新定时」，当天还能再测一次。"
                            "关游戏走「WM_CLOSE 3 秒没退就强杀进程树」，不会卡在游戏的确认框上。",
                  foreground="#555").pack(anchor="w", pady=(4, 0))
        # ★ F441（老板「干脆在 UI 里加个窗口的尺寸提醒」）：定时扫图要能跑，前置条件是
        #   游戏窗口化 1600×900；这里挂一行实时状态，尺寸不对直接标红，不等跑失败才发现。
        #   右边顺带给一个「选启动器…」兜底入口：自动搜索搜不到（装法特别怪/装在移动硬盘）
        #   时可以手动指一次，写进 auto_sweep.json 的 launcher，之后永远优先用它。
        r5 = ttk.Frame(box)
        r5.pack(fill="x", pady=(2, 0))
        self._auto_size_lbl = ttk.Label(
            r5, text="游戏客户区：检测中…（要求窗口化 1600×900）", foreground="#666")
        self._auto_size_lbl.pack(side="left")
        try:
            self._auto_launcher_lbl = ttk.Label(r5, text="", foreground="#666")
            self._auto_launcher_lbl.pack(side="left", padx=(10, 0))
        except Exception:
            self._auto_launcher_lbl = None
        ttk.Button(r5, text="选启动器…", width=10,
                   command=self._auto_pick_launcher).pack(side="right")
        try:
            if self._auto_launcher_lbl is not None:
                _lp = str(cfg.get("launcher") or "").strip()
                if _lp:
                    self._auto_launcher_lbl.configure(
                        text="启动器：%s" % os.path.basename(_lp), foreground="#0a6b2d")
                else:
                    self._auto_launcher_lbl.configure(text="启动器：自动搜索", foreground="#666")
        except Exception:
            pass
        self._auto_paint()
        self._auto_state()

    def _auto_save(self):
        mod = self._auto_mod()
        v = getattr(self, "_auto_vars", {})
        raw = str(v.get("time").get() if v.get("time") else "").strip()
        hm = mod.parse_hhmm(raw)
        if hm is None:
            # ★F395：坏时间一律不落盘（不保存、也不会触发），框里退回盘上合法值
            keep = self._auto_time_keep(mod)
            try:
                v["time"].set(keep)
            except Exception:
                pass
            try:
                self.status.configure(text="时间格式不对：%s —— 没保存，仍是 %s" % (raw, keep))
            except Exception:
                pass
            messagebox.showwarning(
                "时间没保存",
                "「%s」不是合法时间，已退回 %s。\n\n"
                "只认 HH:MM：小时 0~23、分钟 00~59，例如 4:30、04:30、23:59。\n"
                "纯数字（5 / 0430）、24:00、25:00 都不接受 —— 这次没有保存，也不会触发。"
                % (raw, keep))
            self._auto_state()
            return
        cfg = mod.load_cfg()
        _old_key = mod.fire_key(cfg)      # ★F437：改之前的设置指纹
        cfg.update({"on": bool(v["on"].get()),
                    "time": mod.fmt_hhmm(hm),
                    "close_game": bool(v["close_game"].get()),
                    "close_launcher": bool(v["close_launcher"].get()),
                    "click_start": bool(v["click_start"].get()),
                    "click_any": bool(v["click_any"].get())})
        if not cfg.get("close_game"):
            cfg["close_game"] = False    # 老板口径：主要是关闭游戏，但允许关掉
        if not mod.save_cfg(cfg):
            messagebox.showerror("写入失败", "写不了 fly_sweep\\temp\\auto_sweep.json")
            return
        # ★F437（2026-12-25 老板「当天成功一次后就无法二次定时启动测试了」）：
        #   设置变了（时间/开关）就把「今天已跑过」的记录刷掉，当天改完还能再触发一次
        #   做测试；设置没动就不刷，否则白天点一次大按钮就能再扫一轮，等于允许连点。
        _reflash = False
        try:
            if (mod.fire_key(cfg) != _old_key
                    and str(cfg.get("last_fire") or "").startswith(
                        time.strftime("%Y-%m-%d"))):
                mod.reset_fire(cfg, why="界面改了定时设置（%s）" % cfg.get("time"))
                _reflash = True
        except Exception as _e:
            self._w("# 定时：刷新当天触发记录失败：%s" % _e)
        self._auto_cfg = cfg
        try:
            v["time"].set(cfg["time"])
        except Exception:
            pass
        self._auto_state()
        self.status.configure(text="定时扫图已保存：%s %s%s"
                                   % ("启用" if cfg["on"] else "未启用", cfg["time"],
                                      "（今天就绪，到点会再触发）" if _reflash else ""))
        if _reflash:
            self._w("# 定时设置已改，今天「已跑过」的记录已刷新：%s 到点可再触发一次"
                    % cfg["time"])

    # ---------- 界面 ----------
    def _build(self):
        self.root.title("蓝源扫图助手")
        # ★ 2026-12-21 老板「把这张图做成蓝源扫图助手的 UI 图标」：
        #   图标放在 fly_sweep/assets/app_ui.ico（由 Downloads\UI头像.jpg 生成，
        #   多尺寸 16~256，等比镜像补边成方图）。default= 一并给上，任务栏/Alt+Tab
        #   才不会回落到 Tk 默认羽毛图标。取不到就静默跳过，绝不因图标让界面起不来。
        try:
            _ico = os.path.join(FLY_DIR, "assets", "app_ui.ico")
            if os.path.isfile(_ico):
                try:
                    self.root.iconbitmap(default=_ico)
                except Exception:
                    self.root.iconbitmap(_ico)
        except Exception as _ie:
            try:
                self._w("# UI 图标未设置：%s: %s" % (type(_ie).__name__, _ie))
            except Exception:
                pass
        # 地图要一眼看清，窗口给足；但不能超出本机屏幕（否则页签/状态栏被顶出可视区）
        try:
            sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        except Exception:
            sw, sh = 1920, 1080
        w = max(1120, min(1400, sw - 40))
        h = max(780, min(1000, sh - 110))
        self.root.geometry("%dx%d+%d+%d" % (w, h, max(0, (sw - w) // 2), max(0, (sh - h) // 2 - 24)))
        self.root.minsize(1120, 780)
        # ★ 2026-12-08 老板口径「按钮飘问题自己解决」：根因之一就是 Tk 窗口默认可拖拽缩放
        #   （宿主机改过大小后，pack 相对布局会把「开始」按钮挪到别处）。这里直接锁死尺寸。
        #   回滚：注释掉下面这行即可恢复可缩放。
        try:
            self.root.resizable(False, False)
        except Exception:
            pass
        # ★ 2026-12-08 老板口径：按钮靠截图像素坐标点不稳 —— Tk 窗口默认可拖拽缩放
        #   （这里只设了 minsize，没锁尺寸），控件全是 pack 相对布局，窗口一大一小，
        #   「开始」按钮的绝对像素位置就跟着变；叠加 Windows DPI 缩放（125%/150%）
        #   还会整体再偏移一次。所以加窗口内热键，触发路径完全不依赖坐标。
        #   F5=开始 / F6=停止，全窗口生效（焦点在输入框、日志框、地图画布时都管用）。
        # ★ F160（老板 2026-12-09）：「F5/F6 两个按键游戏里是商城快捷键，导致按键重复，
        #   所以开始/停止好像失败了」。主键改成 F7=开始 / F8=停止（F10 仍是急停，互不冲突），
        #   老习惯的 Ctrl+F5 / Ctrl+F6 继续兼容。
        # ★ F169（老板 2026-12-09 09:4x）：「F7 开始，F10 停止吧」——停止主键由 F8 提到 F10，
        #   与 fly_sweep 内部 `_panic()` 的全局 F10 急停同键，语义一致（都是停），UI 侧 stop() 幂等，
        #   双触发只是多一次"已停止"提示，不会重复杀进程；F8 保留为兼容备选不删。
        for _seq, _fn in (("<F7>", self.start), ("<F10>", self.stop), ("<F8>", self.stop),
                          ("<Control-F5>", self.start), ("<Control-F6>", self.stop)):
            try:
                self.root.bind_all(_seq, lambda e, f=_fn: (f(), "break")[1])
            except Exception:
                pass
        try:
            import tkinter.font as tkfont
            for n in ("TkDefaultFont", "TkTextFont", "TkMenuFont"):
                tkfont.nametofont(n).configure(family="微软雅黑", size=10)
        except Exception:
            pass

        top = ttk.Frame(self.root, padding=(10, 8, 10, 0))
        top.pack(fill="x")
        ttk.Label(top, text="蓝源扫图助手", font=("微软雅黑", 15, "bold")).pack(side="left")
        ttk.Label(top, text="   F7 开始　F10 停止（F10 同急停键）",
                  foreground="#b00").pack(side="left", padx=(8, 0))
        self.stat = ttk.Label(top, text="", foreground="#0a6b2d")
        self.stat.pack(side="right")
        # ★ F441（2026-12-25 老板「窗口锁定 1600X900，要修改的话很麻烦吧？干脆在 UI 里
        #   加个窗口的尺寸提醒」）：规格不动（客户区 1600x900 是坐标/抓帧/模板的长期口径，
        #   改成自适应等于把全链路的锚点重标一遍），改为在顶栏常驻提醒并在运行时实时核对
        #   当前游戏客户区 —— 尺寸不对就是定位不稳、扫图跑偏，得让人一眼看见。
        self.size_hint = ttk.Label(top, text="游戏窗口 1600×900（窗口化）", foreground="#888")
        self.size_hint.pack(side="right", padx=(0, 14))

        self.nb = ttk.Notebook(self.root, padding=(10, 6, 10, 0))
        self.nb.pack(fill="both", expand=True)

        # ★ F314（老板「ui助手界面加个上下的滑动条，现在下方的地图文字看不见」）：
        #   运行页整体套 Canvas + 竖直滚动条（照抄模组开关页 _build_tab_switch 的成熟范式）。
        #   地图本体已经挪成 root 浮层，右栏不再吃高度；但参数区+按钮+说明在小窗口下仍会超出，
        #   所以运行页保留滚动条兜底。
        _rout = ttk.Frame(self.nb)
        self.nb.add(_rout, text="  运行  ")
        self.run_tab = _rout                       # F314：仍是"运行页"的身份，供 _map_visible / 分页判断用
        self.run_cv = tk.Canvas(_rout, highlightthickness=0, bd=0)
        _rsb = ttk.Scrollbar(_rout, orient="vertical", command=self.run_cv.yview)
        self.run_cv.configure(yscrollcommand=_rsb.set)
        _rsb.pack(side="right", fill="y")
        self.run_cv.pack(side="left", fill="both", expand=True)
        mid = ttk.Frame(self.run_cv, padding=8)
        self._run_win = self.run_cv.create_window((0, 0), window=mid, anchor="nw")
        mid.bind("<Configure>",
                 lambda e: self.run_cv.configure(scrollregion=self.run_cv.bbox("all")))
        # 内容宽度永远跟可视宽度一致（否则 inner 只有请求宽度、右栏 stretch 不到边）
        self.run_cv.bind("<Configure>",
                         lambda e: self.run_cv.itemconfigure(self._run_win, width=e.width))
        # 滚轮：Tk 事件会从最深控件冒泡到 toplevel，所以挂 root 一把，内部只在运行页生效
        try:
            self.root.bind("<MouseWheel>", self._run_wheel, add="+")
        except Exception:
            pass

        # 左：先选地图分类，再选扫描方式
        left = ttk.Frame(mid)
        left.pack(side="left", fill="y")

        # ① 地图分类
        mf = ttk.LabelFrame(left, text="① 地图分类（选哪张图开始扫）", padding=8)
        mf.pack(fill="x", pady=(0, 8))
        for code, label, sub in MAPS:
            ttk.Radiobutton(mf, text=label, value=code, variable=self.region,
                            command=lambda: self._on_task(True)).pack(anchor="w", pady=2)
            ttk.Label(mf, text="     " + sub, foreground="#666",
                      wraplength=340, justify="left").pack(anchor="w", pady=(0, 3))
        ttk.Separator(mf, orient="horizontal").pack(fill="x", pady=(6, 4))
        ttk.Checkbutton(mf, text="强制先切到上面选的大地图（不用就按实时定位走）",
                        variable=self.switch_map,
                        command=self._refresh_preview).pack(anchor="w")
        ttk.Label(mf, text="     ★ 默认不勾：先用实时定位判玩家在哪张图，就地开始扫，\n"
                           "     不再白等一次 20~40s 的 homegate 传送切换。\n"
                           "     只有定位不到、或你要扫的图不是玩家当前图时才勾。",
                  foreground="#666", wraplength=340, justify="left").pack(anchor="w", pady=(0, 4))
        ttk.Checkbutton(mf, text="一键扫荡：这张图扫完，自动切另一张图接着扫",
                        variable=self.sweep_all,
                        command=self._refresh_preview).pack(anchor="w")
        ttk.Label(mf, text="     每张图跑完（脚本正常退出）就自动 homegate 切到另一张图再排队扫；\n"
                           "     中途 F10 急停 / 脚本异常退出则整体收队，不会继续切图。",
                  foreground="#666", wraplength=340, justify="left").pack(anchor="w", pady=(0, 3))
        # F203：一键扫荡的完成率闸门（老板要求"每个区块黄区 90% 才算完成"+"加个设置选项"）
        gate_row = ttk.Frame(mf)
        gate_row.pack(anchor="w", pady=(2, 0))
        ttk.Label(gate_row, text="     区块完成率 ≥").pack(side="left")
        ttk.Entry(gate_row, textvariable=self.block_thr, width=5).pack(side="left", padx=(3, 2))
        ttk.Label(gate_row, text="%").pack(side="left")
        # F209：第二道闸门——达标辖区占比（老板 2026-12-10 授权自行调整阈值）
        gate_row2 = ttk.Frame(mf)
        gate_row2.pack(anchor="w", pady=(2, 0))
        ttk.Label(gate_row2, text="     辖区达标比例 ≥").pack(side="left")
        ttk.Entry(gate_row2, textvariable=self.pass_ratio, width=5).pack(side="left", padx=(3, 2))
        ttk.Label(gate_row2, text="% 才算这张图扫完").pack(side="left")
        # ★ F254（老板 2026-12-12）：整图覆盖率达标就切图
        gate_row3 = ttk.Frame(mf)
        gate_row3.pack(anchor="w", pady=(2, 0))
        ttk.Label(gate_row3, text="     红线内覆盖率 ≥").pack(side="left")
        ttk.Entry(gate_row3, textvariable=self.cov_goal, width=5).pack(side="left", padx=(3, 2))
        ttk.Label(gate_row3, text="% 就切下一张图（0=不判）").pack(side="left")
        ttk.Label(mf, text="     区块＝以传送门为基点的分区（F112）；黄区占比取内置涂抹层。\n"
                           "     第一项＝单个辖区各自的黄区占比；第二项＝有多少辖区够线（100=全部都要）。\n"
                           "     任一填 0 = 不判，按脚本正常退出就算扫完（旧口径）。\n"
                           "     ★ 覆盖率分母已收口到「红线内 − 中心禁飞圈」（F281）：红线外那 60%\n"
                           "       永远飞不到，不再挂分母里拖低数字。\n"
                           "     ★ 不达标会先按缺口补扫（默认 2 轮，配置项 gate_retry），仍不达标才记缺口切下一张图。",
                  foreground="#666", wraplength=340, justify="left").pack(anchor="w", pady=(0, 3))

        # ② 扫描方式
        tf = ttk.LabelFrame(left, text="② 扫描方式", padding=8)
        tf.pack(fill="x", pady=(0, 8))
        for key, label, desc in SCAN_TASKS:
            ttk.Radiobutton(tf, text=label, value=key, variable=self.task,
                            command=lambda: self._on_task(True)).pack(anchor="w", pady=2)
            ttk.Label(tf, text="     " + desc, foreground="#666",
                      wraplength=340, justify="left").pack(anchor="w", pady=(0, 3))

        # 右：参数 + 日志
        right = ttk.Frame(mid)
        right.pack(side="left", fill="both", expand=True, padx=(10, 0))

        box = ttk.LabelFrame(right, text="参数", padding=8)
        box.pack(fill="x")
        row = ttk.Frame(box); row.pack(fill="x")
        ttk.Label(row, text="航段数").pack(side="left")
        self.e_legs = ttk.Entry(row, textvariable=self.legs, width=6)
        self.e_legs.pack(side="left", padx=(4, 12))
        ttk.Label(row, text="单段(米)").pack(side="left")
        self.e_leg = ttk.Entry(row, textvariable=self.leg, width=6)
        self.e_leg.pack(side="left", padx=(4, 12))
        ttk.Label(row, text="换道(米)").pack(side="left")
        self.e_lane = ttk.Entry(row, textvariable=self.lane, width=6)
        self.e_lane.pack(side="left", padx=(4, 12))

        row2 = ttk.Frame(box); row2.pack(fill="x", pady=(8, 0))
        ttk.Label(row2, text="捡蛋：已暂停（扫图固定按 --no-egg 运行）",
                  foreground="#b00").pack(side="left")
        ttk.Checkbutton(row2, text="窗口置顶", variable=self.topmost,
                        command=self._top).pack(side="left", padx=(16, 0))

        row3 = ttk.Frame(box); row3.pack(fill="x", pady=(6, 0))
        ttk.Checkbutton(row3, text="强制：传送点周边忽略覆盖率，全部实跑一圈",
                        variable=self.force_ring).pack(side="left")
        ttk.Label(row3, text="   （地图 APP 显示没标黄、但本地覆盖率已达标时勾这个）",
                  foreground="#666").pack(side="left")

        row3b = ttk.Frame(box); row3b.pack(fill="x", pady=(6, 0))
        ttk.Checkbutton(row3b, text="S 跑法（曲线起伏飞行）",
                        variable=self.s_run,
                        command=self._refresh_preview).pack(side="left")
        ttk.Combobox(row3b, textvariable=self.s_mode, width=8, state="readonly",
                     values=("cover", "fast")).pack(side="left", padx=(6, 0))
        ttk.Label(row3b, text="cover=全覆盖型（100m 内至少一次升降） / fast=省时型",
                  foreground="#666").pack(side="left", padx=(4, 0))

        row3c = ttk.Frame(box); row3c.pack(fill="x", pady=(6, 0))
        ttk.Checkbutton(row3c, text="飞行中姿态守卫（变走路/陆地坐骑→空格×3 恢复飞行）",
                        variable=self.pose_watch).pack(side="left")
        ttk.Checkbutton(row3c, text="开扫前清理旧截图，保留",
                        variable=self.auto_clean,
                        command=self._refresh_preview).pack(side="left", padx=(12, 0))
        ttk.Entry(row3c, textvariable=self.keep_days, width=4).pack(side="left", padx=(4, 0))
        ttk.Label(row3c, text="天", foreground="#666").pack(side="left", padx=(2, 0))

        row4 = ttk.Frame(box); row4.pack(fill="x", pady=(8, 0))
        ttk.Label(row4, text="将要执行：", foreground="#555").pack(side="left")
        self.cmd_preview = ttk.Label(row4, text="", foreground="#0a4d8c",
                                     wraplength=560, justify="left")
        self.cmd_preview.pack(side="left", padx=(4, 0))

        btns = ttk.Frame(right); btns.pack(fill="x", pady=8)
        self.btn_run = ttk.Button(btns, text="开始", command=self.start, width=12)
        self.btn_run.pack(side="left")
        self.btn_stop = ttk.Button(btns, text="停止", command=self.stop, width=12,
                                   state="disabled")
        self.btn_stop.pack(side="left", padx=8)
        self.btn_marks = ttk.Button(btns, text="打开闪光截图", command=self.open_marks)   # F383：改开 sparkle_samples
        self.btn_marks.pack(side="left")
        # ★ F377（2026-12-22 老板「UI助手有个以管理员启动，没用了这个功能，直接去掉」）：
        #   F369 起双击入口已由「最高权限」计划任务拉起（进程一出生就是 High），
        #   F356 那个手动提权按钮已成废件，按钮与 restart_as_admin 方法一并移除。
        # ★ F365（2026-12-21）老板口径：别人想打赏却找不到入口 —— 给一个显式"打赏支持"按钮。
        #   地址来自 界面配置.json 的 "打赏地址"（爱发电主页），由 _load_cfg() 决定是否 pack：
        #   地址为空则按钮不显示（点了没反应的按钮比没有更糟），填了地址即出现在同一行。
        self._tip_url = ""
        self.btn_tip = ttk.Button(btns, text="打赏支持", command=self.open_tip,
                                  width=10)

        # ★ F390（2026-12-23 老板「一件扫荡放运行里、在开始下面，弄个醒目的大按钮 + 输入框」）：
        #   F389 的定时扫图面板从模组开关页搬到运行页，紧贴「开始」按钮下方。
        try:
            self._build_auto_box_run(right)
        except Exception as _ae:
            import traceback
            try:
                with open(os.path.join(FLY_DIR, "temp", "auto_ui_err.log"), "a",
                          encoding="utf-8") as _f:
                    _f.write("[%s] 定时一键扫荡面板构建失败：%s\n%s\n"
                             % (time.strftime("%Y-%m-%d %H:%M:%S"), _ae,
                                traceback.format_exc()))
            except Exception:
                pass
            ttk.Label(right, text="定时一键扫荡面板未建起来：%s" % _ae,
                      foreground="#b00").pack(anchor="w", pady=4)

        # 2026-12-08 老板口径：地图替代第一页的黑框，黑框（运行数据日志）搬到独立页签。
        self._build_map_panel(right)          # 第一页右侧：地图（原「地图」页签内容）

        self.status = ttk.Label(self.root, text="就绪", anchor="w", padding=(12, 4))
        self.status.pack(fill="x", side="bottom")

        # 其余页签：运行数据（原第一页黑框日志）/ 模组开关 / 功能台账 / 脚本分区
        self._build_tab_log()          # 页签2：运行数据（黑框日志）
        self._build_tab_switch()
        self._build_tab_feat()
        self._build_tab_scripts()
        self._build_tab_dev()          # 页签6：开发备忘（DEV_NOTES + 当日任务日志）
        self._panel_status()

        self._top()
        self._on_task()
        # 运行页 / 地图页共用 self.region：任一处切图，另一处跟着换（第 4 步 region 跟随）
        try:
            self.region.trace_add("write", lambda *_a: self._map_sync_region())
        except Exception:
            pass
        # 地图现在就在第一页：开界面即画一帧；切回运行页再画一次（挂机中新闪光立刻可见）
        try:
            self.nb.bind("<<NotebookTabChanged>>", self._map_on_tab)
            # 切到「开发备忘」页签时重读一次盘上文件（add="+" 追加，不覆盖地图回调）
            self.nb.bind("<<NotebookTabChanged>>", self._dev_on_tab, add="+")
        except Exception:
            pass
        self.root.after(220, self._map_schedule)
        # ★ F356（2026-12-21）：开界面就先探一次"键能不能送进游戏"，别等点完开始才发现。
        #   探到权限不够 → 状态栏直接标红提示，日志页留一行可查的结论。
        self.root.after(1500, self._boot_rights_check)
        # ★ F193（2026-12-09）：雷达节拍常驻启动。旧版只在"运行页可见"时才 after()，
        #   界面停在其他页签/最小化就永远不定位 —— 老板「定位不更新、地图不自动切」的
        #   第一现场。现在开界面即点火，位置一直跟，切到地图页就是最新画面。
        self.root.after(300, self._map_tick_kick)
        # ★ F441：窗口尺寸提醒的节拍（只读探测，2s 一次，找到游戏窗口才更新）
        self.root.after(1200, self._size_hint_tick)
        # ★ F314：大地图浮层的恢复注册在 __init__ 的 _load_cfg() 之后（那里配置才读出来），
        #   这里不再重复注册。

    # ------------------------------------------------ F441：窗口尺寸提醒
    def _game_client_size(self):
        """只读探测游戏客户区尺寸，返回 (w, h)，没有窗口返回 None。

        ★ F441：界面上只做「提醒」，绝不去改窗口尺寸、也不 lock 窗口 ——
          锁定发生在 fly_sweep 子进程里，UI 这边只用 GetClientRect 量一下，
          量不到就当没有窗口，绝不因此报错或影响子进程。
        """
        try:
            import ctypes
            from ctypes import wintypes as wt
            u = ctypes.windll.user32
            found = []

            @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
            def cb(h, l):
                try:
                    if not u.IsWindowVisible(h):
                        return True
                    n = u.GetWindowTextLengthW(h)
                    if not n:
                        return True
                    b = ctypes.create_unicode_buffer(n + 1)
                    u.GetWindowTextW(h, b, n + 1)
                    if "azurpromilia" in (b.value or "").lower():
                        rc = wt.RECT()
                        if u.GetClientRect(h, ctypes.byref(rc)):
                            w, hh = int(rc.right - rc.left), int(rc.bottom - rc.top)
                            if w > 0 and hh > 0:
                                found.append((w, hh))
                except Exception:
                    pass
                return True

            # F441：64 位下句柄必须显式声明 argtypes，否则 ctypes 按 C int 传
            #       会把高位截断（别的机器句柄值大时静默量不到窗口）。
            # ★F453（2026-12-25 老板「用完即还原 argtypes」，并追问「源码版也是这问题，
            #   是不是和公开版同一个问题？」）：`ctypes.windll.user32` 是**进程级单例**，
            #   这里设一次就全进程生效、永久生效。同进程的 fly_sweep\auto_sweep.py 用
            #   自己的 `WINFUNCTYPE(c_bool, c_void_p, c_void_p)` 造回调去调 EnumWindows，
            #   类型对不上直接被拒（ArgumentError: expected WinFunctionType instance ...），
            #   再被它自己的 except 静默吞成「没有游戏窗口」→ 定时链永远停在「正在拉起游戏…」。
            #   这就是 F451 在 EXE 包里的根因，也是源码版必然复现的原因。
            #   修法：本段设的 argtypes/restype 先存档、用完在 finally 里还原，只在本函数
            #   调用范围内生效，不外溢成别人的坑（对老版本 auto_sweep 同样有保护作用）。
            _saved = {}
            try:
                for _fn in ("EnumWindows", "IsWindowVisible", "GetWindowTextLengthW",
                            "GetWindowTextW", "GetClientRect"):
                    _f = getattr(u, _fn, None)
                    if _f is not None:
                        _saved[_fn] = (getattr(_f, "argtypes", None),
                                       getattr(_f, "restype", None))
                u.EnumWindows.argtypes = [type(cb), wt.LPARAM]
                u.IsWindowVisible.argtypes = [wt.HWND]
                u.GetWindowTextLengthW.argtypes = [wt.HWND]
                u.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
                u.GetClientRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
                u.EnumWindows(cb, 0)
            except Exception:
                pass
            finally:
                # ★F453：还原成调用前的原值（原本是 None 就还原成 None）。
                for _fn, (_at, _rt) in _saved.items():
                    try:
                        _f = getattr(u, _fn)
                        _f.argtypes = _at
                        _f.restype = _rt
                    except Exception:
                        pass
            if not found:
                return None
            found.sort(key=lambda t: -(t[0] * t[1]))
            return found[0]
        except Exception:
            return None

    def _size_hint_tick(self):
        """F441：每 2 秒核对一次游戏客户区，和 1600×900 不一致就在顶栏/定时面板标红。"""
        try:
            sz = self._game_client_size()
            if sz is None:
                txt, fg = "游戏窗口 1600×900（窗口化）", "#888"
            elif sz == (1600, 900):
                txt, fg = "游戏客户区 1600×900 ✓", "#0a6b2d"
            else:
                txt = "⚠ 游戏客户区 %d×%d，非 1600×900，定位/扫图会跑偏" % sz
                fg = "#b00"
            try:
                self.size_hint.configure(text=txt, foreground=fg)
            except Exception:
                pass
            lbl = getattr(self, "_auto_size_lbl", None)
            if lbl is not None:
                try:
                    if sz is None:
                        lbl.configure(text="游戏客户区：未检测到游戏窗口（要求窗口化 1600×900）",
                                      foreground="#666")
                    elif sz == (1600, 900):
                        lbl.configure(text="游戏客户区 1600×900 ✓", foreground="#0a6b2d")
                    else:
                        lbl.configure(text="⚠ 当前客户区 %d×%d —— 定时扫图要求窗口化 1600×900" % sz,
                                      foreground="#b00")
                except Exception:
                    pass
        except Exception:
            pass
        try:
            self.root.after(2000, self._size_hint_tick)
        except Exception:
            pass

    def _top(self):
        try:
            self.root.attributes("-topmost", bool(self.topmost.get()))
        except Exception:
            pass

    def _on_task(self, apply_preset=False):
        t = self.task.get()
        if t not in TASK_KEYS:
            t = "full"
            self.task.set(t)
        # tp / gap 走传送与补扫计划，不吃航段参数，输入框置灰
        st = "disabled" if t in ("tp", "gap") else "normal"
        for w in (self.e_legs, self.e_leg, self.e_lane):
            w.configure(state=st)
        # 用户手动切换扫描方式时，带出一套对应预设（之后仍可手改）
        if apply_preset:
            if t == "high":
                self.legs.set("12"); self.leg.set("700"); self.lane.set("260")
            elif t == "full":
                self.legs.set("10"); self.leg.set("400"); self.lane.set("150")
        self._refresh_preview()

    def _refresh_preview(self):
        """把当前选择要执行的命令实时显示出来，避免只改显示不改行为。

        F201：预览和执行队列同源（都走 _stages()），不再各写一套切图判断——
        老版本预览里无条件显示「[切图] homegate switch」，跟真正跑的东西不一致。
        """
        if not hasattr(self, "cmd_preview"):
            return
        try:
            lines = []
            for label, cmd, _cwd, _reg in self._stages():
                lines.append("[%s] %s" % (label, " ".join(cmd)))
            try:
                _r = self._player_region()
            except Exception:
                _r = None
            lines.append("# 判图：%s" % (("玩家在 %s" % _r) if _r else "定位未出解，退回所选图"))
            shown = "\n".join(lines)
        except ValueError as e:
            shown = "参数待修正：%s" % e
        except Exception as e:
            shown = "命令生成失败：%s" % e
        self.cmd_preview.configure(text=shown)

    def _region_label(self):
        for code, label, _sub in MAPS:
            if code == self.region.get():
                return label
        return self.region.get()

    # ---------- 配置 ----------
    def _load_cfg(self):
        try:
            with open(CFG, "r", encoding="utf-8") as f:
                c = json.load(f)
            self.legs.set(str(c.get("legs", 12)))
            self.leg.set(str(c.get("leg", 700)))
            self.lane.set(str(c.get("lane", 260)))
            # 新配置：region + task 分开存；老配置只有一个旧 task 值，按映射表迁移
            reg = str(c.get("region", "") or "")
            tsk = str(c.get("task", "full"))
            if tsk in LEGACY_TASK:
                reg, tsk = LEGACY_TASK[tsk]
            if reg not in [m[0] for m in MAPS]:
                reg = "xysg"
            if tsk not in TASK_KEYS:
                tsk = "full"
            self.region.set(reg)
            self.task.set(tsk)
            self.egg.set(bool(c.get("egg", True)))
            self.force_ring.set(bool(c.get("force_ring", True)))
            self.topmost.set(bool(c.get("topmost", True)))
            self.switch_map.set(bool(c.get("switch_map", False)))   # F201：默认不再强制切图
            self.sweep_all.set(bool(c.get("sweep_all", True)))      # F201：默认一键扫荡
            self.block_thr.set(str(c.get("block_thr", "50")))       # F203：区块完成率闸门 %
            self.pass_ratio.set(str(c.get("pass_ratio", "20")))     # F209：达标辖区占比闸门 %
            _cg0 = str(c.get("cov_goal", "70") or "").strip() or "70"   # F254：配置里可能是空串（旧实例存过），空串会被 _cov_goal 当成 0=不判，必须兜底 70
            self.cov_goal.set(_cg0)         # F254：整图覆盖率达标就切图 %
            # ★ F281：补扫轮数上限（不达标时 gap_sweep 最多补几轮再认账切图）
            try:
                self.gate_retry_max = max(0, int(str(c.get("gate_retry", 2)).strip() or 2))
            except Exception:
                self.gate_retry_max = 2
            self.s_run.set(bool(c.get("s_run", False)))
            if str(c.get("s_mode", "cover")) in ("cover", "fast"):
                self.s_mode.set(str(c.get("s_mode", "cover")))
            self.pose_watch.set(bool(c.get("pose_watch", True)))
            self.auto_clean.set(bool(c.get("auto_clean", True)))    # F444：默认开
            self.keep_days.set(str(c.get("keep_days", 3)))    # F444：默认 3 天
            # F232：地图页「星彩含历史」开关（地图页在 _load_cfg 之后才 build，故做存在性保护）
            _mh = getattr(self, "map_sp_hist", None)
            if _mh is not None:
                _mh.set(bool(c.get("map_hist", False)))
            # ★ F314：大地图浮层（位置/尺寸持久化；首次迁移兼容旧 mini_xy）
            self._mapf_on = bool(c.get("mapf_on", True))
            try:
                _fx, _fy = c.get("mapf_xy") or c.get("mini_xy") or (-1, -1)
                self._mapf_geo = (int(_fx), int(_fy))
            except Exception:
                self._mapf_geo = (-1, -1)
            try:
                _fw, _fh = c.get("mapf_wh") or (0, 0)
                self._mapf_wh = (int(_fw), int(_fh)) if int(_fw) > 0 and int(_fh) > 0 else (0, 0)
            except Exception:
                self._mapf_wh = (0, 0)
            try:
                self._mapf_scale_i = c.get("mapf_scale", None)
                self._mapf_scale_i = (None if self._mapf_scale_i is None
                                      else max(0, min(len(MAPF_SIZES) - 1, int(self._mapf_scale_i))))
            except Exception:
                self._mapf_scale_i = None
            self._on_task()
            self._top()
            # ★ F365：打赏入口显隐（地址非空才显示按钮；改 json 后重开界面即生效）
            try:
                # ★ F377：配置里为空 → 回落内置默认地址（TIP_URL_DEFAULT），按钮永不再消失
                self._tip_url = (str(c.get("打赏地址", "") or "").strip()
                                 or TIP_URL_DEFAULT)
            except Exception:
                self._tip_url = TIP_URL_DEFAULT
            try:
                _bt = getattr(self, "btn_tip", None)
                if _bt is not None:
                    if self._tip_url:
                        if not _bt.winfo_manager():
                            _bt.pack(side="left", padx=8)
                    elif _bt.winfo_manager():
                        _bt.pack_forget()
            except Exception:
                pass
            _mini_log("load_cfg ok mapf_on=%r geo=%r wh=%r scale=%r tip=%r"
                      % (getattr(self, "_mapf_on", None), getattr(self, "_mapf_geo", None),
                         getattr(self, "_mapf_wh", None), getattr(self, "_mapf_scale_i", None),
                         getattr(self, "_tip_url", "")))
        except Exception:
            _mini_log("load_cfg FAIL\n" + traceback.format_exc())

    def _save_cfg(self):
        try:
            with open(CFG, "w", encoding="utf-8") as f:
                json.dump({"region": self.region.get(), "task": self.task.get(),
                           "legs": self.legs.get(), "leg": self.leg.get(),
                           "lane": self.lane.get(), "egg": self.egg.get(),
                           "force_ring": self.force_ring.get(),
                           "switch_map": self.switch_map.get(),
                           "sweep_all": self.sweep_all.get(),
                           "block_thr": self.block_thr.get(),
                           "pass_ratio": self.pass_ratio.get(),
                           "cov_goal": self.cov_goal.get(),
                           "gate_retry": str(getattr(self, "gate_retry_max", 2)),
                           "s_run": self.s_run.get(),
                           "s_mode": self.s_mode.get(),
                           "pose_watch": self.pose_watch.get(),
                           "auto_clean": self.auto_clean.get(),
                           "keep_days": self.keep_days.get(),
                           "map_hist": bool(self.map_sp_hist.get()),
                           "mapf_on": bool(getattr(self, "_mapf_on", True)),
                           "mapf_xy": list(getattr(self, "_mapf_geo", (-1, -1)) or (-1, -1)),
                           "mapf_wh": list(getattr(self, "_mapf_wh", (0, 0)) or (0, 0)),
                           "mapf_scale": getattr(self, "_mapf_scale_i", None),
                           # ★ F365：_save_cfg 是整体覆盖写，必须把打赏地址一起带上，
                           #   否则老板点一次"开始"（内部会存配置）就把地址清空了。
                           "打赏地址": getattr(self, "_tip_url", ""),
                           "topmost": self.topmost.get()}, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    # ---------- 运行 ----------
    def _cmd(self, reg=None):
        t = self.task.get()
        reg = reg or self.region.get()  # xysg=新芽山谷（第一张） / fls=弗利斯城邦（第二张）
        py = _python()
        if t in ("full", "high"):
            try:
                legs = max(1, int(float(self.legs.get())))
                leg = float(self.leg.get())
                lane = float(self.lane.get())
            except Exception:
                raise ValueError("参数要填数字：航段数 / 单段(米) / 换道(米)")
            if leg < 20 or leg > 3000:
                raise ValueError("单段(米) 建议 100~1000 之间")
            mode = "high" if t == "high" else "low"
            # 显式传 --region：两张图的区域坐标有重叠，不传会跨图误判边界
            cmd = [py, "fly_sweep.py", "--mm-scan", str(legs),
                   "--leg", ("%g" % leg), "--lane", ("%g" % lane),
                   "--mode", mode, "--region", reg,
                   "--no-egg"]          # 捡蛋已暂停
            return (cmd + self._fly_opts(), FLY_DIR)
        if t == "tp":
            # 本图所有传送点 / 星脉节点 / BOSS 周边各绕一圈；默认跳过覆盖率已达标（已标黄）的点
            cmd = [py, "tp_ring.py", "--region", reg, "--all-tp"]
            if self.force_ring.get():
                cmd.append("--force")
            return cmd, FLY_DIR
        if t == "gap":
            # 按传送点分区补扫：只扫内置地图内核涂抹层里没有黄色涂抹的格子
            return [py, "gap_sweep.py", "--region", reg, "--run"], FLY_DIR
        return ([py, "fly_sweep.py", "--mm-scan", "12", "--mode", "high",
                 "--region", reg, "--no-egg"], FLY_DIR)

    def _fly_opts(self):
        """F158/F159（2026-12-09 老板）：扫图附加开关——S 跑法 / 姿态守卫 / 旧截图清理。"""
        out = []
        if self.s_run.get():
            out += ["--s-run", "--s-run-mode", (self.s_mode.get() or "cover")]
        if not self.pose_watch.get():
            out.append("--no-pose-watch")
        if self.auto_clean.get():
            try:
                days = float(self.keep_days.get())
            except Exception:
                days = 3.0
            days = min(60.0, max(1.0, days))
            out += ["--temp-clean", ("%g" % days)]
        return out

    # ---- F201（2026-12-09 老板）：切图自动化 + 一键扫荡 ----
    def _region_from_name(self, name):
        """城镇中文名 → 图代号（与 zone_switch._reg_of / fly_sweep 同一套口径）。"""
        s = str(name or "")
        if "新芽" in s:
            return "xysg"
        if "弗利斯" in s:
            return "fls"
        return None

    def _hg_pos_region(self):
        """门账本 marks/hg_pos.json → 图代号；stale 或不合法返回 None。

        F329（2026-12-18 老板）：账本本来就是「最近一次确定性位置事件」，12-18 06:00
        那轮它明明白白写着 zone=fls / node=终战之痕·星脉节点 / stale=false，UI 却一眼
        都没看 —— 这也是「这么多前置判定还认错图」的一部分。
        """
        try:
            p = os.path.join(FLY_DIR, "marks", "hg_pos.json")
            with open(p, encoding="utf-8") as f:
                d = json.load(f)
            if not isinstance(d, dict) or d.get("stale"):
                return None
            z = str(d.get("zone") or "").strip()
            return z if z in ("xysg", "fls") else None
        except Exception:
            return None

    def _player_region(self):
        """判玩家此刻在哪张图（F329 重排优先级：一次判清就锁存，不再层层各猜一遍）。

        老板 2026-12-18 口径：
          「有图片识别能力，第一次传送扫图按 M 就能识别在哪张图，不需要坐标判定」
          「这么多前置判定，不应该出现地图认错的 BUG 才对」
        所以优先级改成「当帧硬证据 > 锁存 > 账本 > 弱旁证」，见下：

          ① live_pos.map_name —— 游戏自己报的城镇名（弗利斯城邦/新芽山谷…），当帧最硬。
             命中即顺手矫正锁存，让下游不再重复判。
          ② temp/zone_lock.json —— 底图配准或「点中带城邦号的门 ID」确认过的城邦。
          ③ marks/hg_pos.json 门账本 —— 最近一次确定性落地（stale=false 才认）。
          ④ live_pos.region 字段。
          ⑤ read_region_hint() —— 仅当它不是「任务区广播」时才采信。
             ★ 这正是旧版最大漏洞：run_region.json 写的是 --region 任务区，旧版把它排在
               第一位，任务区直接把真实位置吞掉 → 人在弗利斯、命令行 xysg → 返回 xysg。
          ⑥ 坐标兜底 —— 只认**单图命中**；两图都命中（坐标空间重叠 49.2%）一律返回 None，
             判不出就判不出，绝不按 ("xysg","fls") 顺序硬选一个。
        """
        src = "none"
        reg = None
        _lock_use, _lock_stale = None, False   # ★ F368：实际用于判区的锁（可含过期回退）
        try:
            if FLY_DIR not in sys.path:
                sys.path.insert(0, FLY_DIR)
            import locate_source as _LS
            live = _LS.read_live() or {}
            _mname = str(live.get("map_name") or "")
            _mreg = self._region_from_name(_mname)
            _lreg = str(live.get("region") or "").strip()
            _x, _y = live.get("x"), live.get("y")
            # ★ F378（2026-12-22 老板「定位又丢了」）：read_live() 里的 F341 硬锁拦会把
            #   「硬锁在 A 图时盘上写着 B 图」的坐标整条丢弃 → 返回 None，连 map_name 一起没
            #   → 上面 ① 永远读不到当帧城镇名 → 一旦锁存被误写成错图，就再没有任何证据能把它
            #   改回来（只能干等 TTL 900s 过期，过期后 F368 又拿过期锁兜底显示错图）。
            #   2026-12-22 14:15:18 现场：一帧误读「新芽山谷」把锁写成 xysg，人其实在 fls 祭坛；
            #   14:21 起 ui_locate.log 反复「锚点错死(报fls/锁xysg)→Tracker重置」，锁始终不纠偏。
            #   这里补一条**只读原始文件**的当帧通道：绕过硬锁拦拿 map_name，但门槛与 F364 一致
            #   （age ≤6s 才算当帧证据），只用于「显示 / 改锁」，不动 rank 分级与 hard 拦本身。
            if _mreg not in ("xysg", "fls"):
                try:
                    import json as _json378
                    with open(_LS.LIVE_POS_FILE, "r", encoding="utf-8") as _f378:
                        _raw378 = _json378.load(_f378)
                    _rage378 = time.time() - float(_raw378.get("ts") or 0.0)
                    if 0.0 <= _rage378 <= 6.0:
                        _rmn378 = str(_raw378.get("map_name") or "")
                        _rmr378 = self._region_from_name(_rmn378)
                        if _rmr378 in ("xysg", "fls"):
                            _mreg, _mname = _rmr378, _rmn378
                            _rreg378 = str(_raw378.get("region") or "").strip().lower()
                            if _rreg378 in ("xysg", "fls") and not _lreg:
                                _lreg = _rreg378
                            try:
                                self._w("# ★ F378 当帧原始证据：map_name=%s（%.1fs，越过硬锁拦）"
                                        % (_rmn378, _rage378))
                            except Exception:
                                pass
                except Exception:
                    pass
            _lock = None
            _ZL = None
            try:
                import zone_lock as _ZL
                _lock = _ZL.zone()
            except Exception:
                _ZL, _lock = None, None
            # ★ F368（2026-12-22 方案A）：新鲜锁拿不到时回退**过期锁**，仅用于「界面显示哪张图 /
            #   辅助判据」，不改锁、不驱动定位核心（定位仍走 mapcore 视觉 + hard_zone 收敛）。
            #   踩过的坑：F366 只补了恒死判据的过期锁通道，UI 这处仍只读新鲜 zone()，
            #   锁 TTL(900s) 一过就返回 None → 定位区一片空，看着像「定位坏了」。
            #   过期锁可能是旧图，所以 src 明确标「过期锁」，换图后由新定位覆盖。
            _lock_use = _lock
            if _ZL is not None and _lock not in ("xysg", "fls"):
                _stale = None
                try:
                    _stale = _ZL.zone(fresh_only=False)
                except Exception:
                    _stale = None
                if _stale in ("xysg", "fls"):
                    _lock_use, _lock_stale = _stale, True

            # ① 游戏自报城镇名
            if _mreg in ("xysg", "fls"):
                reg, src = _mreg, "map_name=%s" % _mname
                # ★ F364（2026-12-21）：map_name 用来**显示**可以宽，但用来**改锁存**必须窄 ——
                #   只有这一份 live_pos 足够新鲜（≤6s）时，才承认它是「当帧证据」。
                #   踩过的坑：跨图传送后定位还钉在旧图，live_pos 里 map_name 一直是「弗利斯城邦」，
                #   旧版拿它把锁存从 None 写回 fls → 定位范围又被收到 fls → 永远配不出新芽山谷，
                #   形成「定位不跟着人走」的死锁。旧坐标只许显示，不许改锁。
                _fresh = True
                try:
                    _age = live.get("age")
                    _fresh = (_age is None) or (float(_age) <= 6.0)
                except Exception:
                    _fresh = True
                if _ZL is not None and _lock != _mreg and not _fresh:
                    try:
                        self._w("# ★ F364 弃用陈旧 live_pos.map_name=%s（age=%r）改锁存："
                                "旧坐标只显示、不改锁，等新图定位出坐标" % (_mname, live.get("age")))
                    except Exception:
                        pass
                elif _ZL is not None and _lock != _mreg:
                    try:
                        _ZL.set(_mreg, src="ui_map_name",
                                why="UI 读 live_pos.map_name=%s，与旧锁存 %r 冲突 → 以当帧为准"
                                    % (_mname, _lock))
                    except Exception:
                        pass
            # ② 锁存（★ F368：含过期锁回退，src 标 /过期锁 便于查）
            elif _lock_use in ("xysg", "fls"):
                reg, src = _lock_use, ("zone_lock/过期锁" if _lock_stale else "zone_lock")
            # ③ 门账本
            elif self._hg_pos_region() in ("xysg", "fls"):
                reg, src = self._hg_pos_region(), "hg_pos"
            # ④ region 字段
            elif _lreg in ("xysg", "fls"):
                reg, src = _lreg, "live.region"
            else:
                # ⑤ 区域级 hint（任务区广播要排掉）
                hint = _LS.read_region_hint() or {}
                _hreg = str(hint.get("region") or "")
                _hsrc = str(hint.get("src") or "")
                if _hreg in ("xysg", "fls"):
                    if _hsrc == "run" and (_mname or _lock):
                        try:
                            self._w("# ★ F329 弃用 run_region 任务区广播（%s）：已有当帧证据"
                                    "（map_name=%r 锁存=%r），任务区不能当位置用"
                                    % (_hreg, _mname, _lock))
                        except Exception:
                            pass
                    else:
                        reg, src = _hreg, "hint/%s" % (_hsrc or "?")
                # ⑥ 坐标兜底：只认单图命中
                if reg is None and _x is not None and _y is not None:
                    import region_map as _RM
                    _hit = []
                    for _code in ("xysg", "fls"):
                        _r = _RM.find_region(float(_x), float(_y), region_code=_code)
                        if _r and _RM.point_in_poly((float(_x), float(_y)),
                                                    _r.get("outline") or []):
                            _hit.append(_code)
                    if len(_hit) == 1:
                        reg, src = _hit[0], "coord(唯一命中)"
                    elif len(_hit) > 1:
                        try:
                            self._w("# ★ F329 坐标双命中 %s（(%.1f, %.1f)）：两图坐标空间重叠，"
                                    "不猜 → 判不出" % ("/".join(_hit), float(_x), float(_y)))
                        except Exception:
                            pass
        except Exception:
            pass
        # ★ F368：过期锁回退只在「首次生效 / 换区」时记一条，避免每帧刷日志
        try:
            if _lock_stale and reg == _lock_use:
                if getattr(self, "_f368_stale_note", None) != reg:
                    self._f368_stale_note = reg
                    self._w("# ★ F368 新鲜锁不可用（TTL 已过）→ 界面回退过期锁 %s 显示；"
                            "只影响定位区显示/辅助判据，不改锁、不驱动定位核心" % reg)
            else:
                self._f368_stale_note = None
        except Exception:
            pass
        try:
            self.region_src = (reg, src)
        except Exception:
            pass
        return reg

    def _stages(self):
        """执行队列（F201）：按实时定位判图 → 真需要才切 → 扫 → （一键扫荡）切另一张再扫。

        老版本是「开扫前必先 homegate 切一次图」，不管玩家本来就在这张图，白等 20~40s。
        现在先信 UI 实时定位（F193 已经常驻在跑），定位到就在当前图就地开扫；
        勾了「一键扫荡」则这张图扫完自动切另一张继续。
        """
        sel = self.region.get()
        py = _python()
        now_reg = self._player_region()
        # ★ F329（2026-12-18 老板）：把「判成哪张图 / 依据是什么」直接写进界面日志。
        #   旧版一字不写，出事只能靠 fly_sweep 那边的 vs fls/xysg inliers 反推；
        #   老板点名「这么多前置判定，不应该出现地图认错的 BUG」，那就每条证据都留痕。
        try:
            _rsrc = getattr(self, "region_src", (now_reg, "?"))
            self._w("# ★ F329/F333 判图：%s（依据 %s）｜UI 地图选项 %s｜任务区 %s"
                    % (now_reg or "判不出", _rsrc[1] if _rsrc else "?", self.region.get(),
                       now_reg or ("%s（判不出 → 按 UI 所选图飞）" % self.region.get())))
        except Exception:
            pass
        task = self.task.get()
        # ★ F333（2026-12-18 老板「在哪个地区这个选项就跳到哪个地图」）：
        #   任务区一律跟随**人实际所在的图**，tp / gap / 强制切图这三个分支不再把任务区
        #   拽回手选图。F332 事故正是这么来的：人在弗利斯，tp 段却按 UI 所在的 xysg 起手
        #   → 前置传送归位按 xysg 找门 → 两图坐标空间重叠 49.2% → 门点不到 → 全程空转。
        #   判不出所在图（家园区 / 刚登录 / 无证据）才退回 UI 所选图 —— 老板口径：
        #   「家园就先保持默认，飞往 UI 上选择的地图」。
        first = now_reg or sel
        if now_reg and sel != now_reg:
            try:
                self._w("# ★ F333 任务区跟随所在图：UI 选的是 %s，人在 %s → 本段任务区按 %s"
                        % (sel, now_reg, now_reg))
            except Exception:
                pass
        if self.sweep_all.get():
            # F210（2026-12-10 老板「实现传送分区扫荡，切图传送」）：tp 从「只扫所选图」
            #   放开成一键扫荡的一员 —— 这张图的传送点辖区逐个传送+环扫完，过闸门，
            #   再 homegate 切另一张图接着分区扫。
            # ★ F233（2026-12-10 老板「实现扫完一张图，传送下一张图，现在没有」）：
            #   gap 也从「只扫所选图」放进来。老板跑的就是补扫（task=gap），旧代码这里
            #   `order = [sel]` 是写死的单图 —— 本图补扫收口后队列就空了，看起来"没实现"。
            #   现在勾「一键扫荡」时 gap 与 tp 同口径：本图补扫收口 → 过 F203 闸门 →
            #   homegate 切另一张图接着补扫。不勾仍是单图针对性任务（下面 else 分支）。
            order = [first] + [c for c, _l, _s in MAPS if c != first]
        elif task == "gap":
            order = [first]                   # 不勾一键扫荡：补扫只针对所在图
            # ★ F333：旧写法 order=[sel] 是手选图，人在另一张图时又是异区起手。
        else:
            order = [first]
        # ★ F268-B（2026-12-13 老板「现在地图覆盖率超过设定的40%，理论上修复完成后，
        #   启动会自动切图」）：开扫前先按图读一遍磁盘真值，已达标的图**不再起飞**，
        #   直接排「传送切图」跳到下一张。旧口径要等 fly_sweep 飞起来、F254 看门狗
        #   5 秒 tick 才判达标再收工 —— 中间白飞十几秒，还在已扫完的图上乱跑。
        _goal0 = self._cov_goal()
        #   ★ F268-C（2026-12-13 复测反馈「现在覆盖率超过 40% 就该自动切」）：
        #   预过滤不再限定双图模式。单图已达标也要立刻收队，别为一张扫完的图白飞一轮；
        #   双图里只保留下没达标的那张，队列的第一段自然就走 zone_switch 真传送过去。
        if _goal0 > 0:
            _keep = []
            for _r in order:
                _c = self._cov_file_pct(_r)
                if _c is not None and _c >= _goal0:
                    self._w("# ★ F268-B %s 整图覆盖率 %.1f%% ≥ %g%%（开扫前真值）"
                            "→ 本图不再起飞，直接切下一张" % (_r, _c, _goal0))
                    continue
                _keep.append(_r)
            if not _keep:
                self._w("# ★ F268-B 所有图都已达标（有效区覆盖率 ≥ %g%%）→ 本次没有图需要扫，收队" % _goal0)
                self.status.configure(text="所有图都已达标，无需扫荡")
            order = _keep
        out = []
        # F207（2026-12-09 老板，第三次点名「扫图前还是按 M 查看大地图」）：
        #   老写法 cur = now_reg（None 表示判不出），第一张必然 cur != reg → 立刻插一条
        #   homegate switch（按 M 开大地图 → 家园/世界总览/城邦横幅/传送门，20~40s，失败还重试）。
        #   老板要的是「开扫前不再手动确认大地图、扫当天所在图」，判不出就不该去翻大地图。
        #   新口径：判不出 = 就地开扫所选图（fly_sweep 自己的起点定位会按坐标归图），
        #   只有一键扫荡要换到**另一张**图时才走 homegate。
        blind = now_reg is None
        cur = now_reg if now_reg else first
        for reg in order:
            if cur != reg:
                # ★ F268（2026-12-13 老板「传送切图出现问题，修复这个BUG」）：
                #   旧写法是 homegate.py switch —— 它只做「进目标区区域图 → 关图回 3D」，
                #   角色从来没被传送，人还站在原城邦，UI 却把返回码 0 当「已到目标图」，
                #   直接进扫荡段。2026-12-13 08:55 实测就是这么假成功的：
                #   [切换] 已到 fls 并回到 3D 场景 → 起飞图脚本 sift(fls) inliers 全是 27~81
                #   的退化解（画面其实是新芽山谷）→ 前置传送归位放弃 → fls 黄层一格没涂
                #   → 覆盖率恒 0.0% → F254 看门狗永远够不到 40% → 永不切图 → 空转。
                #   现在改走 zone_switch.py：真传送到目标城邦并复核落地，失败返回码 1，
                #   由 _done 收队（失败必须停），不再假成功进扫荡段。
                out.append(("传送切图→%s" % reg,
                            [py, "zone_switch.py", reg], FLY_DIR, None))
                cur = reg
            cmd, cwd = self._cmd(reg)
            label = "扫描 %s" % reg
            if task == "gap" and len(order) > 1:
                # F233：让预览里就写清"这张补扫完会自动切下一张"，别再让老板以为只跑一张
                label = "补扫 %s（收口后自动切下一张图）" % reg
            if blind and reg == first:
                label = "扫描 %s（判不出所在图：就地开扫，不按 M 切图）" % reg
            out.append((label, cmd, cwd, reg))   # F203：第 4 位=该段归属图，供完成率闸门判定
        return out

    # ---- F203（2026-12-09 老板）：区块完成率闸门 ----
    def _thr(self):
        """完成率阈值 %：解析失败按 0（不判），范围 0~100。"""
        try:
            v = float(str(self.block_thr.get()).strip())
        except Exception:
            return 0.0
        return max(0.0, min(100.0, v))

    def _pass(self):
        """F209：达标辖区占比阈值 %（100=全部辖区都要达标）。解析失败按 100（旧口径）。"""
        try:
            v = float(str(self.pass_ratio.get()).strip())
        except Exception:
            return 100.0
        return max(0.0, min(100.0, v))

    def _cov_goal(self):
        """★ F254：整图覆盖率切图阈值 %（0 = 不判，回到旧行为）。"""
        try:
            v = float(str(self.cov_goal.get()).strip())
        except Exception:
            return 0.0
        return max(0.0, min(100.0, v))

    def _cov_snapshot(self, max_age=60.0, reg=None):
        """★ F254：取「状态栏那个覆盖率」的百分比数值（有效区口径优先，退回黄区整图）。

        老板看的就是状态栏「覆盖 x% 有效区」，所以判据必须同源，不能用另一套口径，
        否则会出现"他看着 69% 却不切 / 到了 70% 还是切"的矛盾。
        后台线程调用：只读主线程 _map_tick 缓存的快照，不碰 tkinter 变量。
        快照超过 max_age 秒视为过期（地图节拍停了）→ 返回 None，让调用方落回旧口径。

        ★ F256（老板 2026-12-13「我切到第二张图，覆盖率才 1.6，但提醒我两张图覆盖率都超过 70%」）：
          快照必须带**归属图**，调用方传了 reg 就只认同图，**不同图一律返回 None**。
          旧版只判 max_age、不判"这是哪张图的数"：地图页的区域下拉停在 xysg 时
          `_msrc` 恒为 xysg，`_cov_tick_refresh` 每隔 2s 把 xysg 的 70.0% 写进快照，
          fls 段照抄这个数 → fls 真值只有 1.6% 却被判「70.0% 达标」当场收工。
          实测真值：xysg valid=69.9964%、fls valid=1.6109%，就是老板看到的两个数。
        """
        d = getattr(self, "_cov_live", None) or {}
        try:
            if time.time() - float(d.get("ts") or 0) > max_age:
                return None
        except Exception:
            return None
        if reg:
            # 归属图不一致 = 这张快照不是本段的数，绝不能借来判本段达标
            if str(d.get("reg") or "") != str(reg):
                return None
        for k in ("valid", "whole"):
            v = d.get(k)
            if isinstance(v, (int, float)):
                return float(v) * 100.0
        return None

    def _cov_reach(self, cov, goal):
        """★ F254-B：覆盖率是否达标 —— 必须按 UI 显示的 0.1% 精度判。

        实测（2026-12-12，xysg 真值 0.6894→0.7000）：浮点直比会出现
        「状态栏已经显示 70.0%，但因为内部是 69.996% 所以不切」的口径矛盾，
        老板对的就是屏幕上的数，所以先 round 到 0.1 再比。
        """
        try:
            return round(float(cov), 1) >= round(float(goal), 1) - 1e-9
        except Exception:
            return False

    def _cov_live_write(self, min_gap=2.0):
        """F350-B：把当帧覆盖率快照落盘给 fly_sweep 侧读（fly_sweep/marks/cov_live.json）。

        为什么走文件而不是让 fly_sweep 自己算：fly_sweep 进程再建一套 MapSource 等于多加载
        一份底图（内存 + 首帧秒级），而界面本来每帧就在算这个数。脱困选门（_escape_prefer）
        只读文件，口径与状态栏「覆盖 X% 红线内」完全同源 —— 老板眼睛看到的 70%，就是闸②
        实际比较的那个 70%，不会再出现"界面 70% 但脚本认为没到"的两套数。
        节流 2 秒（_map_draw 频率很高，没必要每帧写盘）；任何失败静默，绝不拖慢界面。
        """
        try:
            _d = getattr(self, "_cov_live", None) or {}
            _v = _d.get("valid")
            _r = str(_d.get("reg") or "")
            if _v is None or not _r:
                return
            # ★ F478（2027-01-02）：运行态文件只收白名单区域代号。
            #   cov_live.json 是 fly_sweep 侧脱困闸②的数据源，脏值进来会被当成
            #   "另一张图"去比阈值。只允许 fls/xysg/xll，其它一律不落盘。
            if _r not in ("xysg", "fls", "xll"):
                return
            _now = time.time()
            if (_now - float(getattr(self, "_cov_live_wt", 0.0) or 0.0)) < float(min_gap):
                return
            self._cov_live_wt = _now
            _dir = os.path.join(FLY_DIR, "marks")
            if not os.path.isdir(_dir):
                os.makedirs(_dir)
            _p = os.path.join(_dir, "cov_live.json")
            _tmp = _p + ".tmp"
            with open(_tmp, "w", encoding="utf-8") as _f:
                json.dump({"region": _r, "valid": float(_v),
                           "whole": _d.get("whole"), "ts": _now,
                           "src": "助手界面状态栏"}, _f, ensure_ascii=False)
            os.replace(_tmp, _p)
        except Exception:
            pass

    def _cov_src_for(self, reg):
        """★ F256：给「本段归属图」单独备一份地图数据源，不再蹭地图页的区域下拉。

        为什么必须另备：`_msrc` 严格跟随 `self.region.get()`（地图页下拉），
        老板跑一键扫荡时下拉停在 xysg，于是 xysg 段、fls 段的覆盖率全用 xysg 的
        MapSource 算出来 —— fls 段拿到 xysg 的 70.0%，1.6% 的真值根本没被看过。
        这里按段归属图 reg 建独立 MapSource（缓存复用），`fraction_detail()` 读的
        `live_cells(region)` 本身按图隔离，所以算出来就是那张图自己的真值。
        """
        if not reg:
            return None
        try:
            if (getattr(self, "_cov_src_reg", None) == reg
                    and getattr(self, "_cov_src_obj", None) is not None):
                return self._cov_src_obj
        except Exception:
            pass
        obj = None
        # 段归属图正好是地图页当前那张 → 直接复用，省一次载入
        if (getattr(self, "_msrc", None) is not None
                and getattr(self, "_msrc_region", None) == reg):
            obj = self._msrc
        else:
            try:
                # pythonw 直接跑本文件时 sys.path[0] 是项目根，不含 fly_sweep（同 _map_ensure 的坑）
                if FLY_DIR not in sys.path:
                    sys.path.insert(0, FLY_DIR)
                import embed_map as _em_cov
                if not getattr(_em_cov, "available", lambda: True)():
                    self._ui_log("F256 覆盖率：内置地图内核不可用：%s"
                                 % getattr(_em_cov, "IMPORT_ERROR", "未知"))
                    return None
                obj = _em_cov.MapSource(reg)
            except Exception as e:
                self._ui_log("F256 覆盖率：载入 %s 的地图数据失败：%s: %s"
                             % (reg, type(e).__name__, e))
                return None
        self._cov_src_obj = obj
        self._cov_src_reg = reg
        return obj

    def _cov_file_pct(self, reg):
        """★ F268-B：直接按「段归属图」读磁盘黄层真值（有效区口径），返回百分比或 None。

        与看门狗同一口径（`_cov_src_for(reg).fraction_detail()['valid']`，round 到 0.1），
        区别只是时机：这里在**开扫前**读，用来判「这张图是不是早就达标了、不必再起飞」。
        老板 2026-12-13：「现在地图覆盖率超过设定的40%，理论上修复完成后，启动会自动切图」。
        """
        if not reg:
            return None
        try:
            src = self._cov_src_for(reg)
            if src is None:
                return None
            d = src.fraction_detail() or {}
            v = d.get("valid")
            if v is None:
                v = d.get("whole")
            if v is None:
                return None
            return round(float(v) * 100.0, 1)
        except Exception as e:
            self._w("# ★ F268-B 读 %s 覆盖率真值失败（不阻断，按未达标处理）：%s: %s"
                    % (reg, type(e).__name__, e))
            return None

    def _cov_region_ok(self, reg):
        """★ F256：判「实时定位是否承认人已经在本段归属图里」。

        老板 2026-12-13：「没有发生跨区传送就提醒我完成两张图的扫描」。
        覆盖率只是黄层算出来的数，它证明不了人真的到了这张图 —— 旧版 homegate
        切图成功就一路往下跑，而 fly_sweep 起手定位到 fls 段时坐标还是 xysg 的
        `(3194,6310)`（`live_pos.json` 里 region 仍是 xysg），等于人在 xysg 就给 fls 判了完成。
        所以：定位**明确指着别的图**时，本段一律不许判达标（继续扫，不切图）。
        返回 (ok, 人读说明)；定位没出坐标 / 没带图名时不否决，交给快照归属图把关。
        """
        if not reg:
            return True, ""
        pos = getattr(self, "_loc_pos", None)
        if not pos or len(pos) < 6:
            return True, ""
        # ★ F256：归属图判据统一走 `_region_from_pos()` —— 与 `_loc_apply()` 自动锁图**同一套**。
        #   （`_loc_pos` 结构是 (x, y, heading, source, map_name, region)，直接用 pos[5] 也能拿到
        #   region 码，但本地视觉链路 `region` 常是空串、只给 `map_name`="新芽山谷/弗利斯城邦"，
        #   那样就直接漏拦了。反推一次两种链路都盖住。）
        try:
            prem = self._region_from_pos(pos)
        except Exception:
            return True, ""
        if not prem or prem == str(reg):
            return True, ""
        try:
            _xy = "%.0f,%.0f" % (float(pos[0]), float(pos[1]))
        except Exception:
            _xy = "?"
        try:
            _nm = str(pos[4] or "")
        except Exception:
            _nm = ""
        return False, ("实时定位显示人在 %s%s（坐标 %s），不是本段 %s → 本段不算达标，继续扫"
                       % (prem, ("（%s）" % _nm) if _nm else "", _xy, reg))

    def _gate_cover(self, reg, max_age=300.0):
        """★ F282：读 fly_sweep 落盘的「门覆盖判断」（marks/gate_cover_<区域>.json）。

        老板 2026-12-14 原话：「切图前提改成『当天传送过本图所有传送点 + 每门附近扫一圈』，
        这不是切图条件，而是附加判断 …… 甚至简单点，当前地图上的传送门是否全被扫图覆盖？」

        所以这里**只读数、只显示**，一个字节都不参与切图判定：
          · 切图仍然只看 `cov_goal`（红线内覆盖率），见 `_sweep_gate()`；
          · 本函数拿到的「门 N/M」只用于状态栏和闸门说明文字，让人一眼看出
            「还有成片区域没去过」，以及「全部覆盖了就别再分区传送空转」。
        文件由 `fly_sweep.gate_coverage()` 落盘（每区域最多 60s 写一次）。
        返回 dict 或 None（没跑过扫荡 / 文件过期 / 读坏了都算 None，绝不抛）。
        """
        try:
            _rg = str(reg or "").strip()
            if not _rg:
                return None
            _p = os.path.join(FLY_DIR, "marks", "gate_cover_%s.json" % _rg)
            if not os.path.isfile(_p):
                return None
            with open(_p, "r", encoding="utf-8") as f:
                d = json.load(f) or {}
            if str(d.get("region") or "") != _rg:
                return None
            _age = time.time() - float(d.get("ts") or 0.0)
            if max_age and _age > float(max_age):
                return None
            if not int(d.get("total") or 0):
                return None
            return d
        except Exception:
            return None

    def _gate_cover_txt(self, reg, max_age=300.0, brief=False):
        """★ F282：把门覆盖判断拼成一句人读文案。判不出时返回 ""（不占位、不误导）。

        brief=True 只给「门 9/12」，用于状态栏（空间紧张）；
        brief=False 给「门覆盖 9/12（未覆盖：A 0.0%、B 12.3%）」，用于闸门/日志说明。
        """
        d = self._gate_cover(reg, max_age=max_age)
        if not d:
            return ""
        try:
            _tot = int(d.get("total") or 0)
            _cov = int(d.get("covered") or 0)
            _done = float(d.get("done") or 0.0) * 100.0
            if brief:
                return "门 %d/%d" % (_cov, _tot)
            _s = "门覆盖 %d/%d（≥%.0f%% 算已覆盖）" % (_cov, _tot, _done)
            _miss = d.get("missing") or []
            if not _miss:
                return _s + "，全部门辖区已被扫图覆盖"
            _s += "，未覆盖：" + "、".join(
                "%s %.1f%%" % (n, float(c) * 100.0) for n, c in _miss[:3])
            if len(_miss) > 3:
                _s += " 等 %d 个" % len(_miss)
            return _s
        except Exception:
            return ""

    def _boss_cover(self, reg, max_age=300.0):
        """★ F334：读 marks/boss_cover_<区域>.json（由 fly_sweep.boss_coverage() 落盘）。

        与 _gate_cover 同结构、同过期口径，唯一区别是文件名 —— BOSS/幻兽点**不进门覆盖
        统计**（老板 2026-12-18：「门 12 个是 12 个，BOSS 单列」）。判不出返回 None，
        状态栏据此整段不出现，不给工具栏加噪。
        """
        try:
            _rg = str(reg or "").strip()
            if not _rg:
                return None
            _p = os.path.join(FLY_DIR, "marks", "boss_cover_%s.json" % _rg)
            if not os.path.isfile(_p):
                return None
            with open(_p, "r", encoding="utf-8") as f:
                d = json.load(f) or {}
            if str(d.get("region") or "") != _rg:
                return None
            _age = time.time() - float(d.get("ts") or 0.0)
            if max_age and _age > float(max_age):
                return None
            if not int(d.get("total") or 0):
                return None
            return d
        except Exception:
            return None

    def _boss_cover_txt(self, reg, max_age=300.0, brief=False):
        """★ F334：BOSS/幻兽点单列文案。判不出时返回 ""（不占位、不误导）。

        brief=True 只给「BOSS 2/4」，用于状态栏；brief=False 给带未覆盖名单的日志口径。
        分母是**该图实际可传送 BOSS/幻兽点数**（fls 4 / xysg 5），不是 12，也不与门相加。
        """
        d = self._boss_cover(reg, max_age=max_age)
        if not d:
            return ""
        try:
            _tot = int(d.get("total") or 0)
            _cov = int(d.get("covered") or 0)
            if brief:
                return "BOSS %d/%d" % (_cov, _tot)
            _s = "BOSS/幻兽点覆盖 %d/%d（≥%.0f%% 算已覆盖）" % (
                _cov, _tot, float(d.get("done") or 0.0) * 100.0)
            _miss = d.get("missing") or []
            if not _miss:
                return _s + "，全部可传送点已被扫图覆盖"
            _s += "，未覆盖：" + "、".join(
                "%s %.1f%%" % (n, float(c) * 100.0) for n, c in _miss[:3])
            if len(_miss) > 3:
                _s += " 等 %d 个" % len(_miss)
            return _s
        except Exception:
            return ""

    def _cov_tick_refresh(self):
        """★ F254-B：主线程刷新覆盖率——地图页不可见时**连黄层一起补**，否则覆盖率是死的。

        两个必须一起修的坑（都属"之前设了阈值但没跑出来"的真实死因）：
          ① 快照只在 `_map_draw` 里更新，而 `_map_draw` 不可见就 return → 快照停更、判据过期；
          ② 更致命：黄层（`live_cells`）**只有 UI 的 `_map_draw` 在按定位涂**
             （`src.live_mark_path`，全项目仅此一处调用，fly_sweep 自己不写 explore_live.json）。
             老板扫荡时停在日志页 → 没人涂黄 → 覆盖率从 69% 冻在那儿 → 永远到不了 70%。
        所以这里不可见时也按当前定位续涂一段，并刷新快照。
        """
        src = getattr(self, "_msrc", None)
        # ★ F256：覆盖率必须按「本段归属图」算。旧版这里恒取 `_msrc`（地图页下拉那张），
        #   fls 段于是拿着 xysg 的 70.0% 判自己达标。
        _reg_cur = getattr(self, "_cur_reg", None)
        if _reg_cur:
            src = self._cov_src_for(_reg_cur) or src
        if src is None:
            return None
        # ① 续涂黄层：与 `_map_draw` 共用 `_paint_last`，谁跑谁推进，不会重复涂同一段
        try:
            pos = getattr(self, "_loc_pos", None)
            # ★ F256：定位报的图与这份数据源不是同一张 → 不许拿这个坐标往这张图涂
            #   （否则切图后人在 A 图飞，黄层全涂到 B 图上，覆盖率越跑越假）
            # ★ 2026-12-13 03:5x：归属图统一用 `_region_from_pos()` 反推（本地视觉链路 region 常为空、
            #   只给 map_name，用原始字段会漏判）。夏露露村是 2048 独立小图，反推返回 None，
            #   这里单独按图名拦掉，免得把村内坐标涂到 8192 大地图上。
            _pos_reg, _pos_name = "", ""
            try:
                if pos:
                    _pos_name = str(pos[4] or "")
                    _pos_reg = str(self._region_from_pos(pos) or "")
            except Exception:
                _pos_reg, _pos_name = "", ""
            if pos and (("夏露露" in _pos_name)
                        or (_pos_reg and _pos_reg != str(getattr(src, "region", "")))):
                pos = None
            if pos:
                prev = getattr(self, "_paint_last", None)
                pts = []
                if prev and prev[2] == src.region:
                    pts.append((prev[0], prev[1]))
                pts.append((float(pos[0]), float(pos[1])))
                if src.live_mark_path(pts):
                    self._paint_new = int(getattr(self, "_paint_new", 0)) + 1
                self._paint_last = (float(pos[0]), float(pos[1]), src.region)
        except Exception:
            pass
        # ② 刷新覆盖率快照
        try:
            fd = src.fraction_detail()
        except Exception:
            return None
        try:
            self._cov_live = {"valid": fd.get("valid"), "whole": fd.get("whole"),
                              "reg": str(getattr(src, "region", "") or ""),
                              "ts": time.time()}
        except Exception:
            return None
        self._cov_live_write()      # F350-B：同源快照落盘，给 fly_sweep 脱困选门闸②读
        return self._cov_live

    def _sweep_gate(self, reg, thr=None, sweep_all=None, pass_pct=None, cov_goal=None):
        """判这张图是否"扫完"：每块黄区占比都 ≥ 阈值才算完成。

        复用 fly_sweep/block_done.py（它内部只调 F112 node_plan.build，分区口径不多写一行）。
        返回 (ok, 人读说明)。阈值 <=0 或 reg 为空 → (True, "")，回到 F201 旧口径。
        thr / sweep_all / pass_pct / cov_goal 由调用方在主线程先取好再传入：本函数会被后台线程调用，
        直接读 tkinter 变量（StringVar/BooleanVar.get）跨线程不安全。

        ★★ F282（2026-12-14 老板原话，这是**口径纠正**，别改回去）：
          「切图前提改成『当天传送过本图所有传送点 + 每门附近扫一圈』，这不是切图条件，
            而是附加判断；当天传送过本图所有传送点这个要求是为了扫图覆盖率，每门附近扫一圈
            则不是硬性条件 —— 在自然一键扫图下，必然会传送完所有的传送点，并且在传送门附近
            扫一圈。所以都不是切图的条件，而是判断；甚至简单点，当前地图上的传送门是否全被
            扫图覆盖？」
          落在这段代码上的结论只有一句：**切图判据只有覆盖率 `cov_goal`**。
            · 「当天传送过本图所有传送点」「每门附近扫一圈」都不是条件，不在本函数里出现；
            · 「传送门是否全被扫图覆盖」由 fly_sweep.gate_coverage() 判，结果只作为
              **附加判断/说明文字** 追加在下面几句 msg 尾部（`_gate_cover_txt()`），
              让人看得出「还有成片区域没去过」，但它 **不参与 ok 的取值**。
          一句话：门覆盖可以决定「还要不要再分区传送一次」，绝不能决定「换不换下一张图」。
        """

        if thr is None:
            thr = self._thr()
        if pass_pct is None:
            pass_pct = self._pass()
        if sweep_all is None:
            sweep_all = bool(self.sweep_all.get())
        if cov_goal is None:
            cov_goal = self._cov_goal()
        # ★ F254（老板 2026-12-12）：「UI 地图显示覆盖率 69%，希望一键扫荡到 70% 就切下一张图」。
        #   这是老板此前做过设定、但一直没实测生效的那条 —— 这次先判覆盖率，再判区块：
        #     ① 覆盖率 ≥ cov_goal  → 立刻算这张图"够了"，切下一张（不看区块闸门）；
        #     ② 覆盖率 <  cov_goal 且区块闸门关着（thr<=0）→ 明确返回"不切"，
        #        交给 _after_gate 走既有「按缺口补扫 1 轮 → 仍不达标就切图」流程，不会死循环；
        #     ③ 覆盖率拿不到（地图节拍停了/快照过期）→ 落回旧口径，不强判。
        cov_goal = cov_goal if cov_goal is not None else 0.0
        if cov_goal > 0 and reg and sweep_all:
            # ★ F282：门覆盖只是**附加判断**，拼在说明文字尾巴上给人看，绝不参与 ok（见 docstring）
            _gc_t = self._gate_cover_txt(reg)
            _gc_sfx = ("｜" + _gc_t) if _gc_t else ""
            # ★ F256：必须传 reg —— 只认同图的快照，跨图借数（fls 段抄到 xysg 的 70.0%）直接作废
            cov = self._cov_snapshot(reg=reg)
            _rok, _rmsg = self._cov_region_ok(reg)
            if cov is not None and _rok and self._cov_reach(cov, cov_goal):
                msg = ("%s 整图覆盖率 %.1f%% ≥ %g%% → 达标，切下一张图%s"
                       % (reg, cov, cov_goal, _gc_sfx))
                self._gate_report[reg] = (True, msg)
                return True, msg
            if cov is not None and not _rok:
                # 覆盖率够了但人不在本图：不许算完成（老板「没发生跨区传送就说两张扫完」）
                msg = ("%s 整图覆盖率 %.1f%%，但%s → 不算完成%s"
                       % (reg, cov, _rmsg, _gc_sfx))
                self._gate_report[reg] = (False, msg)
                return False, msg
            if cov is not None and thr <= 0:
                msg = ("%s 整图覆盖率 %.1f%% < %g%%（区块闸门已关，只判覆盖率）→ 继续扫%s"
                       % (reg, cov, cov_goal, _gc_sfx))
                self._gate_report[reg] = (False, msg)
                return False, msg
        if thr <= 0 or not reg or not sweep_all:
            return True, ""
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        try:
            p = subprocess.Popen([_python(), "block_done.py", "--region", reg,
                                  "--thr", ("%g" % thr),
                                  "--pass", ("%g" % pass_pct), "--json"],
                                 cwd=FLY_DIR, stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, env=env,
                                 creationflags=0x08000000)
            raw = p.communicate()[0] or b""
            txt = raw.decode("utf-8", "replace")
        except Exception as e:
            return True, "完成率判不出（%s: %s），按旧口径放行" % (type(e).__name__, e)
        data = None
        for line in reversed(txt.splitlines()):
            line = line.strip()
            if line.startswith("{"):
                try:
                    data = json.loads(line)
                except ValueError:
                    data = None
                if data is not None:
                    break
        if not data or data.get("err"):
            return True, "完成率判不出（%s），按旧口径放行" % (
                (data or {}).get("err") or txt.strip()[-120:] or "无输出")
        # F211（2026-12-10 自测发现）：这里原来取 data["ok"]，而 block_done.py 的 ok 是
        #   "计算成功"标志，闸门结果在 all_done 里 —— 会导致 15% 达标率也被放行。
        #   改为以 all_done 为准；老版本 JSON 没 all_done 时才退回 ok。
        ok = bool(data.get("all_done", data.get("ok")))
        if not ok and data.get("ok") and ("all_done" not in data):
            ok = True
        nd, nt = int(data.get("node_done") or 0), int(data.get("node_total") or 0)
        rp = data.get("region_pct")
        ratio = float(data.get("ratio") or 0.0) * 100.0
        msg = "%s 区块完成率：%d/%d 个传送点辖区 ≥ %g%%（达标率 %.0f%%，需 %.0f%%；全图黄区 %s%%）" % (
            reg, nd, nt, thr, ratio, pass_pct,
            ("%.2f" % rp) if isinstance(rp, (int, float)) else "?")
        if not ok:
            bad = [(w.get("name") or "?", w.get("pct") or 0)
                   for w in (data.get("worst") or [])[:3]]
            if bad:
                msg += "；最低：" + "、".join(["%s %.1f%%" % (n, p) for n, p in bad])
        self._gate_report[reg] = (ok, msg)
        return ok, msg

    # ============ ★ F356（2026-12-21 老板「一键扫荡无法开始 / 起来即失败」）============
    # 复现定位报告（fly_sweep/output/UI无法运行_复现定位_20261221_v2.md）实测：
    #   助手是 Medium、游戏 AzurPromilia 由 PCLauncher 以 High 跑，
    #   Windows UIPI 会把 Medium→High 的 SendInput 静默丢弃 —— 45 秒速度恒 0.0 m/s，
    #   而 SendInput 照样返回成功，日志一条报错都没有。现场就是"点了开始、进程起来了、
    #   游戏一点反应都没有"，只能干等。
    # 修法：开扫前只读比一次完整性级别；不够就当场拦下 + 一键提权重启。
    @staticmethod
    def _input_rights():
        """import fly_sweep/input_rights.py（纯只读），拿不到返回 None。"""
        try:
            if FLY_DIR not in sys.path:
                sys.path.insert(0, FLY_DIR)
            import input_rights
            return input_rights
        except Exception:
            return None

    def _rights_audit(self, stage=""):
        """开扫前/开扫时的输入可达性自检，返回 audit() 字典（判不了按 ok 处理，不误拦）。"""
        mod = self._input_rights()
        if mod is None:
            self._w("# [输入权限] 自检模块不可用（fly_sweep\\input_rights.py 缺失），本次不拦")
            return {"ok": True, "checked": False, "reason": "模块不可用"}
        try:
            d = mod.audit()
        except Exception as e:
            self._w("# [输入权限] 自检异常（按不拦处理）：%r" % (e,))
            return {"ok": True, "checked": False, "reason": "自检异常"}
        try:
            self._rights_desc = mod.describe(d)
        except Exception:
            self._rights_desc = ""
        try:
            self._w("# %s%s" % ((stage + "：") if stage else "", self._rights_desc))
        except Exception:
            pass
        if not d.get("ok"):
            self._w("# ⚠ 输入权限自检未通过：%s" % (d.get("reason") or "权限不足"))
            self._w("#    F357 口径：只警告、不拦。真被 UIPI 拦时表现是全程 0.0 m/s，"
                    "那时用「最高权限」重启界面后再扫（F377 已移除旧提权按钮）。")
        return d

    def _boot_rights_check(self):
        """开界面后探一次输入权限：子线程只做只读取证，回主线程才碰控件。"""
        mod = self._input_rights()
        if mod is None:
            return

        def _work():
            try:
                d = mod.audit()
            except Exception:
                return
            try:
                self.root.after(0, self._boot_rights_show, d)
            except Exception:
                pass

        threading.Thread(target=_work, daemon=True).start()

    def _boot_rights_show(self, d):
        """把启动自检结论落到状态栏/日志（主线程）。"""
        if not (d.get("checked") and not d.get("ok")):
            return
        try:
            mod = self._input_rights()
            desc = mod.describe(d) if mod is not None else ""
        except Exception:
            desc = ""
        try:
            self.status.configure(text="⚠ 权限自检未通过：可按普通权限开扫，卡住请以最高权限重开界面",
                                  foreground="#b36b00")
            if desc:
                self._w("# " + desc)
            self._w("# ⚠ 权限自检未通过，但 F357 起**不拦开扫**：点「开始」照常启动。")
            self._w("#    只有真的全程 0.0 m/s（按键被 UIPI 丢弃）才需要以最高权限重开：")
            self._w("#    双击桌面「蓝源扫图助手」快捷方式（计划任务拉起，静默 High），")
            self._w("#    或右键「打开助手界面.bat」→「以管理员身份运行」。")
        except Exception:
            pass

    def start(self):
        if self.proc is not None:
            return
        try:
            stages = self._stages()
        except ValueError as e:
            messagebox.showwarning("参数有问题", str(e))
            return
        for _label, _cmd, cwd, _reg in stages:
            if not os.path.isdir(cwd):
                messagebox.showerror("找不到目录", "缺少目录：\n" + cwd)
                return
        self._save_cfg()
        self._clear()
        # ★ F356→F357（2026-12-21 老板「原来能用，现在一键扫荡不可用」）：
        #   F356 在这里弹"需要管理员权限"并 return，等于开扫前先给一道硬闸；
        #   实测老板机器上助手/游戏同为 Medium 也判 ok=False，于是 12-20 能用的路径被拦死。
        #   F357 口径：**警告不阻断** —— 只写日志 + 状态栏橙字提醒，照常启动，
        #   F377 起提权按钮已移除：双击入口本身就是计划任务的高权限链路，不需要再手动点。
        _rd = self._rights_audit("开扫前")
        if _rd.get("checked") and not _rd.get("ok"):
            self._w("# ⚠ 输入权限自检未通过（F357 警告不阻断，本轮照常启动）：%s"
                    % (_rd.get("reason") or "权限不足"))
            self._w("#   若飞起来全程 0.0 m/s，说明确实被 UIPI 拦了 → 以最高权限重开界面再开扫。")
            try:
                self.status.configure(text="⚠ 权限自检未通过，仍按普通权限开扫（卡住请以最高权限重开）",
                                      foreground="#b36b00")
            except Exception:
                pass
        ts = time.strftime("%Y%m%d_%H%M%S")
        try:
            self.logfile = open(os.path.join(HERE, "界面日志_%s.txt" % ts), "w",
                                encoding="utf-8")
        except Exception:
            self.logfile = None
        if self.logfile and getattr(self, "_rights_desc", ""):
            # F356：界面日志落盘时把权限自检结论补进去（这一行发生在 logfile 打开之前）
            try:
                self.logfile.write("# 输入权限自检：%s\n" % self._rights_desc)
                self.logfile.flush()
            except Exception:
                pass
        self.btn_run.configure(state="disabled")
        self.btn_stop.configure(state="normal")
        self._queue = list(stages)
        self._gate_retry = {}      # F203：每次开跑重置补扫计数与判定留痕
        self._gap_watch = None     # ★F442：本次插入的补扫待核验
        self._gap_futile = {}      # ★F442：region -> 连续无效补扫次数
        self._gate_report = {}
        self._cur_reg = None
        self._stop_req = False
        # ★F432（2026-12-24）：每段开跑先清「人工停止」标记。定时轮次里 F10 / 停止按钮
        #   属于人主动喊停，不是扫图失败，_finish() 靠这个标记决定"不许重启救场"。
        self._user_stop = False
        self._cov_watch = None     # F254-B：覆盖率看门狗（每段 _launch_next 时重新挂）
        self._cov_hit = None       # F254-B：覆盖率达标主动收工标志（_done 据此不当失败处理）
        if not self._queue:
            # ★ F268-B：所有图开扫前就已达标 → 不启动任何飞行，直接收队并给可见提醒
            self._w("# 队列为空：所有图开扫前就已达标（≥ %g%%），不启动扫荡" % self._cov_goal())
            self._finish(0)
            return
        self._launch_next()

    def _launch_next(self):
        """取队列里下一段执行；上一段返回码 0 才继续下一段。"""
        if not self._queue:
            return
        label, cmd, cwd, reg = self._queue.pop(0)
        self._cur_reg = reg          # F203：记住本段归属图，结束时用它判区块完成率
        self._w("# [%s] %s" % (label, " ".join(cmd)))
        self._w("# 工作目录：%s" % cwd)
        self.status.configure(text="运行中：%s…（游戏里按 F10 可急停）" % label)
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUNBUFFERED"] = "1"
        try:
            self.proc = subprocess.Popen(cmd, cwd=cwd, stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT,
                                         env=env,
                                         creationflags=0x00000200 | 0x08000000)  # NEW_PROCESS_GROUP | CREATE_NO_WINDOW：只留界面，不弹 cmd
        except Exception as e:
            self.proc = None
            self._queue = []
            messagebox.showerror("启动失败", str(e))
            self._finish(-1)
            return
        self.reader = threading.Thread(target=self._pump, daemon=True)
        self.reader.start()
        # ★ F254-B（老板 2026-12-12）：起"覆盖率看门狗"——扫荡期间每 5 秒看一次整图覆盖率，
        #   一旦达到阈值就主动收工切下一张，而不是等整轮跑完再判（那会从 70% 一路超扫到 90%+）。
        self._cov_hit = None
        self._cov_watch_kick(reg)

    def _pump(self):
        p = self.proc
        try:
            for raw in iter(p.stdout.readline, b""):
                if not raw:
                    break
                txt = raw.decode("utf-8", "replace").rstrip("\r\n")
                if "\ufffd" in txt:
                    txt = raw.decode("gbk", "replace").rstrip("\r\n")
                self.root.after(0, self._w, txt)
        except Exception as e:
            self.root.after(0, self._w, "[读取输出失败] %s" % e)
        finally:
            try:
                p.stdout.close()
            except Exception:
                pass
            code = p.wait()
            self.root.after(0, self._done, code)

    # ---------- F254-B：覆盖率达标即时切图 ----------
    def _cov_watch_kick(self, reg):
        """F254-B：一段扫荡开始后挂上看门狗（只在一键扫荡 + cov_goal>0 时生效）。"""
        self._cov_watch = None
        if not reg:
            return
        try:
            goal = self._cov_goal()
        except Exception:
            return
        if goal <= 0:
            return
        try:
            if not bool(self.sweep_all.get()):
                return
        except Exception:
            return
        # 覆盖率判据必须有 MapSource：老板很可能一次都没点开地图页就直接一键扫荡，
        # 那时 `_msrc` 是 None、快照无从产生 → 阈值永远不生效。这里一次性载入（只发生在起手，不影响节奏）。
        # ★ F256：要载的是**本段归属图**那一份，不是地图页下拉那张 —— 旧版在这里
        #   载的是 `self.region.get()` 的图，fls 段照样用 xysg 的数据源算覆盖率。
        if self._cov_src_for(reg) is None:
            self._w("# F254 覆盖率判据：%s 的地图数据载入失败 → 本图退回区块闸门口径" % reg)
            self._cov_watch = None
            return
        # ★ F256：上一段的快照绝不带进本段（reg 校验已能挡，这里再清一次，日志也可追溯）
        try:
            _pv = getattr(self, "_cov_live", None) or {}
            if str(_pv.get("reg") or "") != str(reg):
                self._cov_live = None
                self._w("# F256 覆盖率快照按图隔离：丢弃 %s 的旧快照，本段只认 %s 自己的数"
                        "（该图暂无快照，等地图节拍刷新后再判）"
                        % (_pv.get("reg") or "未知图", reg))
        except Exception:
            pass
        self._cov_watch = {"reg": reg, "goal": goal, "t0": time.time(), "last_log": 0.0}
        self.status.configure(text="运行中（覆盖率 ≥ %g%% 自动切下一张）" % goal)
        self.root.after(5000, self._cov_watch_tick)

    def _cov_watch_tick(self):
        """每 5 秒看一次当前图整图覆盖率；达标就收工，不达标就继续等。

        为什么要这一层：`_sweep_gate` 只在**一段跑完之后**才判一次，
        老板要的是「69% 扫到 70% 就切」，靠段末判定会一路扫过头（常常到 90% 才轮到判）。
        看门狗只读 `_cov_live`（地图节拍写的快照，和状态栏显示同源），不碰 tkinter 变量以外的状态。
        """
        w = getattr(self, "_cov_watch", None)
        if not w:
            return
        if self.proc is None or getattr(self, "_stop_req", False):
            self._cov_watch = None
            return
        goal = float(w.get("goal") or 0.0)
        _reg_w = w.get("reg")
        # ★ F256：快照必须按本段归属图取（旧版不传 reg，fls 段直接拿到 xysg 的 70.0%）
        cov = self._cov_snapshot(max_age=30.0, reg=_reg_w)
        if cov is not None and goal > 0 and self._cov_reach(cov, goal):
            _rok, _rmsg = self._cov_region_ok(_reg_w)
            if not _rok:
                # 覆盖率够但人不在本图：不切图、不收工，继续扫（老板「没跨区传送就报完成」）
                if not w.get("regwarn"):
                    w["regwarn"] = True
                    self._w("# ★ F256 覆盖率达标被拦下：%s 整图覆盖率 %.1f%% ≥ %g%%，但%s"
                            % (_reg_w or "?", cov, goal, _rmsg))
                self.root.after(5000, self._cov_watch_tick)
                return
            self._cov_hit = {"reg": w.get("reg"), "cov": cov, "goal": goal}
            self._w("# ★ F254 覆盖率达标：%s 整图覆盖率 %.1f%% ≥ %g%% → 停止本图扫荡，切下一张图"
                    % (w.get("reg") or "?", cov, goal))
            self._cov_cut()
            self._cov_watch = None
            return
        now = time.time()
        if now - float(w.get("last_log") or 0.0) >= 30.0:
            w["last_log"] = now
            if cov is None:
                # ★ F256：说清是"本图还没有自己的快照"，不是含糊的"取不到"——
                #   跨图误判正是被"有哪些数就用哪些数"惯出来的
                self._w("# F254 覆盖率看门狗：%s 还没有属于自己的覆盖率快照（%s），继续扫，稍后再判"
                        % (_reg_w or "?", "地图节拍未刷新/过期/快照归属图不符"))
            else:
                self._w("# F254 覆盖率看门狗：%s 当前 %.1f%%，目标 %g%%（差 %.1f 个点）"
                        % (w.get("reg") or "?", cov, goal, max(0.0, goal - cov)))
        self.root.after(5000, self._cov_watch_tick)

    def _cov_cut(self):
        """覆盖率达标后的收工动作：先杀整棵进程树，再补松键（顺序同 stop()，理由同 F236）。"""
        p = self.proc
        if p is None:
            return
        pid = p.pid
        ok = False
        try:
            r = subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               creationflags=0x08000000, timeout=5)
            ok = (r.returncode == 0)
            self._w("# 达标收工：taskkill /T /F /PID %s → 返回码 %s（含孙子进程）"
                    % (pid, r.returncode))
        except Exception as e:
            self._w("# 达标收工 taskkill 失败，回退 terminate/kill：%s" % e)
        if not ok:
            try:
                p.terminate()
            except Exception:
                pass
            def _kill():
                time.sleep(2.0)
                try:
                    p.kill()
                except Exception:
                    pass
            threading.Thread(target=_kill, daemon=True).start()
        # 硬杀不走子进程 finally，按键可能停在按下态 → 由 UI 侧补发 KEYUP
        n = self._release_all_keys() or 0
        self._w("# 达标收工：已补发 %d 个按键 KEYUP，避免松键残留让人自己继续飞" % n)
        self.status.configure(text="覆盖率达标，停止本图并准备切下一张…")

    def _cov_cut_ok(self):
        """_done 用：本次非 0 返回码是否来自"覆盖率达标主动收工"。取用即清标志。"""
        h = getattr(self, "_cov_hit", None)
        if not h:
            return False
        self._cov_hit = None
        return True

    def _done(self, code):
        self._w("# 进程结束，返回码 %s" % code)
        if code == 4:
            # ★ F356→F357：返回码 4 是 F356 时代"权限不足主动不飞"的约定。
            #   F357 起主链不再返回 4（只警告照飞），这里只留一句兜底说明，
            #   兼容仍是旧版 fly_sweep.py 的现场，不再把它渲染成"被拦下"的结论。
            self._w("# ℹ 返回码 4：旧版权限护栏的\"不飞\"约定（F357 起主链已不再返回，"
                    "若出现说明在跑的是旧版 fly_sweep.py）")
        self.proc = None
        self._cov_watch = None
        cur_reg = self._cur_reg
        self._cur_reg = None
        if code != 0:
            # ★ F254-B：达标收工会把进程硬杀掉，返回码必然非 0，这不是失败，要按达标继续切图。
            if self._cov_cut_ok():
                self._w("# 该非 0 返回码来自 F254 覆盖率达标收工 → 按达标处理，继续切下一张图")
                code = 0
            else:
                # 切图失败 / 扫描异常就不该接着扫：直接收队，让日志停在失败原因上
                if self._queue:
                    self._w("# 上一段失败（返回码 %s），后续步骤不执行" % code)
                self._queue = []
                self._finish(code)
                return
        # reg=None 的是切图段：不判完成率，直接续跑
        # reg 非空的是扫描段：即使它是队列最后一段，也必须过闸门，
        # 否则最后一张图的完成率永远不判、也不进结束弹窗。
        if cur_reg:
            # F203：返回码 0 只是"脚本跑完了"，还要过区块完成率闸门才算这张图扫完。
            # 闸门要算 Voronoi 分区 + 解码黄层位图（数秒级），必须丢到后台线程，
            # 否则 Tk 主线程被 communicate() 阻塞，界面卡死、停止按钮也点不动。
            self.status.configure(text="正在判 %s 区块完成率…" % cur_reg)
            _thr = self._thr()                      # 主线程读 tkinter 变量
            _sa = bool(self.sweep_all.get())
            _pp = self._pass()                      # F209：达标辖区占比也必须在主线程先取好
            _tk = str(self.task.get())              # F233：gap 段要追加"未扫格归零"判据
            _cg = self._cov_goal()                  # F254：整图覆盖率切图阈值（也在主线程先取）
            threading.Thread(target=self._gate_worker,
                             args=(cur_reg, code, _thr, _sa, _pp, _tk, _cg), daemon=True).start()
            return
        if self._queue:
            self._launch_next()
            return
        self._finish(code)

    def _gate_worker(self, reg, code, thr, sweep_all, pass_pct=None, task=None, cov_goal=None):
        """后台线程：跑 block_done.py 判区块完成率，结果回主线程处理。"""
        try:
            ok, msg = self._sweep_gate(reg, thr, sweep_all, pass_pct, cov_goal)
        except Exception as e:
            ok, msg = (True, "完成率判不出（%s: %s），按旧口径放行"
                             % (type(e).__name__, e))
        # ★ F254-B（老板 2026-12-12）：「覆盖率到 70% 就切下一张」是硬口径。
        #   一旦覆盖率已达标，这张图就算完成，不能再被下面"未扫格归零"的 gap 判据否掉——
        #   否则 69%→70% 达标后还会被塞一轮补扫，把老板明确不要的"超扫"又跑回来。
        _cov_ok = False
        try:
            _cg = float(cov_goal or 0.0)
            # ★ F256：复核也必须锁定本段归属图，否则又是"拿 xysg 的 70% 给 fls 放行"
            _cv = self._cov_snapshot(reg=reg)
            _crok, _crmsg = self._cov_region_ok(reg)
            _cov_ok = bool(_cg > 0 and _cv is not None and self._cov_reach(_cv, _cg)
                           and _crok)
            if _cov_ok:
                # 本函数在后台线程，日志必须回主线程写（直接 insert 会撞 Tk 主循环）
                self.root.after(0, self._w,
                                "# F254 覆盖率达标复核：%s %.1f%% ≥ %g%%（快照归属图已核对）"
                                " → 跳过未扫格判据，直接切图"
                                % (reg, _cv, _cg))
            elif _cg > 0 and not _crok:
                self.root.after(0, self._w,
                                "# ★ F256 覆盖率复核不通过：%s" % _crmsg)
        except Exception:
            _cov_ok = False
        # ★ F233（2026-12-10 老板「实现扫完一张图，传送下一张图」）：
        #   gap 段追加老板亲口要的判据 —— 本图**未扫格归零**才切下一张。
        #   block_thr<=0 时 _sweep_gate 会直接放行，那时这条就是唯一的"扫完"依据。
        if task == "gap" and sweep_all and not _cov_ok:
            try:
                total, _np, dmsg = self._gap_unswept(reg)
            except Exception as e:
                total, _np, dmsg = (None, 0, "未扫格判不出（%s: %s）"
                                    % (type(e).__name__, e))
            if total is None:
                msg = (msg + "；" + dmsg) if msg else dmsg
            elif total <= 0:
                ok = True
                msg = "未扫格已归零（%s）：%s → 切下一张图" % (reg, dmsg)
            else:
                ok = False
                msg = "未扫格未归零（%s）：%s" % (reg, dmsg)
        try:
            self.root.after(0, self._after_gate, reg, code, ok, msg)
        except Exception:
            pass

    def _gap_unswept(self, reg):
        """★ F233：判「本图未扫格是否归零」——口径就是 gap_sweep 自己的分区任务表。

        只跑 `--dry-run --json`：出任务表落 `fly_sweep/marks/gap_plan_<reg>.json`，
        **不动人物、不下发飞行**。待扫大格数已按 F228 剔除官方红线外/贴界飞不到的格、
        按 F229 做贴界连败收区，所以"为空"等于"红线圈内已无可飞未扫格"。
        返回 (格数 or None, 辖区数, 人读说明)；判不出返回 None，交给调用方按旧口径放行。
        """
        env = dict(os.environ)
        env["PYTHONIOENCODING"] = "utf-8"
        # F236（外部审计断点 B4）：dry-run 句柄必须挂到 self 上，否则 stop() 拿不到它，
        #   老板在这 180 秒窗口里点停止/F10 只置位不杀进程，任务管理器里 gap_sweep 还在动。
        _old = getattr(self, "_gate_proc", None)
        if _old is not None:
            self._gate_proc = None
            try:
                _old.kill()                # 上一次判闸门残留的句柄，先清掉再起新的
            except Exception:
                pass
        self._gate_proc = subprocess.Popen([_python(), "gap_sweep.py", "--region", reg,
                                           "--dry-run", "--json"],
                                          cwd=FLY_DIR, stdout=subprocess.PIPE,
                                          stderr=subprocess.STDOUT, env=env,
                                          creationflags=0x08000000)
        p = self._gate_proc
        try:
            p.communicate(timeout=180)     # 只读操作，但别让后台线程被卡死
        except Exception:
            try:
                p.kill()
            except Exception:
                pass
            self._gate_proc = None
            return None, 0, "gap_sweep --dry-run 180s 未出任务表"
        finally:
            self._gate_proc = None         # 正常结束/被杀/超时都置空，别留僵尸句柄
        plan = os.path.join(FLY_DIR, "marks", "gap_plan_%s.json" % reg)
        try:
            with open(plan, "r", encoding="utf-8") as f:
                doc = json.load(f)
        except Exception:
            return None, 0, "没读到任务表 %s" % plan
        parts = doc.get("parts") or []
        total = sum(len(x.get("cells") or []) for x in parts)
        return total, len(parts), ("待扫 %d 格 / %d 个辖区，黄层 %s%%（数据源 %s）"
                                   % (total, len(parts),
                                      doc.get("painted_pct"), doc.get("src") or "?"))

    def _after_gate(self, cur_reg, code, ok, msg):
        """主线程：按闸门结果决定 继续下一段 / 就地补扫 1 轮 / 收队。"""
        # ★F282：门覆盖判断只用来在日志里说清「还有哪几个门辖区是空的」，**不当条件用**
        try:
            _gt = self._gate_cover_txt(cur_reg)
        except Exception:
            _gt = ""
        if msg:
            self._w("# " + msg)
        if getattr(self, "_stop_req", False):
            self._w("# 已请求停止，闸门结果不再续跑")
            self._queue = []
            self._finish(code)
            return
        if ok:
            if self._queue:
                self._launch_next()
            else:
                self._w("# 队列已跑完，全部段结束")
                self._finish(code)
            return
        tries = self._gate_retry.get(cur_reg, 0)
        _rmax = int(getattr(self, "gate_retry_max", 2) or 0)

        # ★ F442（2026-12-25 老板「fls 才 71% 定时扫描就结束了，但我设置的是 76%，
        #   只有 sysg 才 76%」）：先核验「上一轮补扫到底干没干活」。
        #   真机现场：fls 71.6% < 76%，UI 插入 gap_sweep 补扫 2 轮，两轮补扫都因
        #   「小地图要在已采集过的区域｜内置模板匹配：试 0 帧」起手定位未就绪，
        #   30 格全记「定位丢失」、成功 0 格就正常退出。旧实现只看返回码 0 →
        #   当成「已补扫 1 轮」，把补扫轮次白白吃掉，最后按 71.6% 记缺口切图。
        #   现在读 gap_sweep 落盘的 temp/gap_result_<reg>.json：无效补扫**退回**预支
        #   的轮次，只记 futile 次数；futile 超上限才明确报「补扫条件不具备」记缺口。
        _gw = getattr(self, "_gap_watch", None)
        if _gw and _gw.get("reg") == cur_reg:
            self._gap_watch = None
            _gr = self._gap_result(cur_reg, since=_gw.get("ts"))
            if _gr and str(_gr.get("reason") or "ok") != "ok":
                self._gate_retry[cur_reg] = max(0, int(tries) - 1)
                self._gap_futile = getattr(self, "_gap_futile", {})
                _fu = int(self._gap_futile.get(cur_reg, 0)) + 1
                self._gap_futile[cur_reg] = _fu
                self._w("# ⚠ 上一轮补扫无效（%s）：计划 %s 格 / 成功 %s 格 / 定位丢失 %s 格"
                        "（%s）→ 不消耗补扫轮次（仍 %d/%d），连续无效 %d 次"
                        % (cur_reg, _gr.get("planned"), _gr.get("ok"),
                           _gr.get("lost_cells"), _gr.get("reason"),
                           self._gate_retry[cur_reg], _rmax, _fu))
                if _fu > int(getattr(self, "GAP_FUTILE_MAX", 3) or 3):
                    self._w("# 连续 %d 轮补扫都因定位未就绪/无进展跑空 → 补扫条件不具备，"
                            "本图记缺口直接切下一张（F442：这是定位硬伤，不是覆盖率不够）" % _fu)
                    self._gate_report[cur_reg] = (
                        False, "补扫条件不具备（定位未就绪，连续 %d 轮无效）" % _fu)
                    if self._queue:
                        self._launch_next()
                        return
                    self._w("# 已是最后一张图，结束")
                    self._finish(code)
                    return
                self._kick_gap(cur_reg, "定位未就绪重试第 %d 次" % _fu)
                return
            if _gr:
                self._gap_futile = getattr(self, "_gap_futile", {})
                self._gap_futile.pop(cur_reg, None)
                self._w("# 上一轮补扫有效：成功 %s 格 / 计划 %s 格 → 按补扫轮次记账"
                        % (_gr.get("ok"), _gr.get("planned")))

        if tries < _rmax:
            self._gate_retry[cur_reg] = tries + 1
            self._w("# 覆盖率未达标 → 按缺口补扫第 %d/%d 轮，再判"
                    "（★F282：切图判据只有红线内覆盖率；门覆盖只是附加判断，不当条件用）%s"
                    % (tries + 1, _rmax, ("｜" + _gt) if _gt else ""))
            self._kick_gap(cur_reg, "区块未达标第 %d/%d 轮" % (tries + 1, _rmax))
            return
        # 补扫后仍不达标：老板要的是「一张接一张扫完全部图」，不是没到 100% 就整轮收队。
        # 记缺口后直接切下一张图；队列空了才真正结束（弹窗会列出各图缺口）。
        self._w("# 已补扫 %d 轮覆盖率仍未达标 → 记入缺口，继续下一张图（不收队）%s"
                % (_rmax, ("｜" + _gt) if _gt else ""))
        if self._queue:
            self._launch_next()
            return
        self._w("# 已是最后一张图，结束")
        self._finish(code)

    # ★ F442：补扫结果核验（gap_sweep 落盘 temp/gap_result_<reg>.json）
    def _gap_result(self, reg, since=None):
        """读上一轮 gap_sweep 自证结果；文件不存在/过期（>30 分钟）/早于 since 返回 None。"""
        try:
            path = os.path.join(FLY_DIR, "temp", "gap_result_%s.json" % reg)
            with open(path, "r", encoding="utf-8") as fp:
                doc = json.load(fp)
            if not isinstance(doc, dict):
                return None
            _ts = float(doc.get("ts") or 0)
            if time.time() - _ts > 1800:
                return None
            if since and _ts < float(since) - 1:
                return None
            return doc
        except Exception:
            return None

    def _kick_gap(self, reg, nth_txt="补扫一轮"):
        """F209/F442：插入一轮 gap_sweep 补扫，并记下"下一段是补扫，跑完要核验是否有效"。"""
        cmd = [_python(), "gap_sweep.py", "--region", reg, "--run"]
        self._queue.insert(0, ("补扫 %s（%s）" % (reg, nth_txt), cmd, FLY_DIR, reg))
        self._gap_watch = {"reg": reg, "ts": time.time()}
        self._launch_next()

    def _finish(self, code):
        # ★F432：整轮收队，先收掉「游戏内 F10」观察线程（幂等；手动扫图本来就没有）。
        self._auto_f10_watch_stop()
        if self.logfile:
            try:
                self.logfile.close()
            except Exception:
                pass
            self.logfile = None
        self.proc = None
        self.btn_run.configure(state="normal")
        self.btn_stop.configure(state="disabled")
        self.status.configure(text="已结束（返回码 %s）" % code)
        # ★ F399（2026-12-24 老板「定时测试完成，但是游戏不会自动关闭」）：关游戏必须抢在弹窗之前。
        #   旧顺序是「先 messagebox（模态阻塞，等人点确定）→ 再起关游戏线程」。定时是无人值守场景，
        #   弹窗没人点，主线程就永远停在这行，close_game 一次都不会被调用 —— 这就是昨天 F391
        #   改了半天 close_game 内部（WM_CLOSE 短等 + 强杀）却没改好的真凶：根本没走到那一步。
        #   现场证据（2026-12-24 12:10 定时轮）：界面日志停在「队列已跑完，全部段结束」，
        #   auto_sweep.log 12:10 之后无任何 close_game 记录，AzurPromilia.exe 一直在跑，
        #   UI 主线程卡在「扫荡完成（返回码 0）」模态对话框上。
        _auto_close_kicked = False
        _auto_rescan = False
        # ★F432：人工停止标记要在 _auto_mode 判断之前取一次 —— 手动扫图（_auto_mode=False）
        #   结束时的弹窗也要按它改口径，别把老板按 F10 说成「任务非正常结束」。
        _user_stop = bool(getattr(self, "_user_stop", False))
        if getattr(self, "_auto_mode", False):
            self._auto_mode = False
            # ★F403（2026-12-24 老板「重启条件就改成无法识别、扫图失败，重启」）：
            #   定时轮次扫图非正常结束（返回码 != 0）= 扫图失败 → 关游戏、重启游戏、接着再扫一轮，
            #   最多 AUTO_SCAN_RETRY_MAX 次。手动点「开始」的扫图失败不走这里（不折腾）。
            _tried = int(getattr(self, "_auto_scan_retry", 0) or 0)
            # ★F432（2026-12-24 老板「定时启动里按 F10 直接重启能修吗，和正常一键扫荡一样就行。
            #   定时一键扫荡除了我故意测试，一般是不会用到 F10」）：
            #   定时轮次里的 F10 / 停止按钮是人主动喊停，**不是扫图失败**。旧实现只看返回码
            #   != 0 就判失败 → 关游戏、重启、再扫一轮，等于把老板的急停当成故障救场：
            #   按一次 F10 反而把游戏关了又拉起来重扫，正是老板说的「按 F10 直接重启」。
            #   现在先看人工停止标记：命中就按正常收队走（只关游戏、不重启、不弹失败警告），
            #   与手动点「开始」后按 F10 的效果完全一致。
            if _user_stop:
                self._w("# 定时链：本轮是人工停止（F10 / 停止按钮）→ 按正常收队处理，不重启游戏")
            if code not in (0,) and _tried < AUTO_SCAN_RETRY_MAX and not _user_stop:
                self._auto_scan_retry = _tried + 1
                _auto_rescan = True
                self._w("# 定时链：扫图失败（返回码 %s）→ 第 %d/%d 次关游戏重启后再扫"
                        % (code, self._auto_scan_retry, AUTO_SCAN_RETRY_MAX))
                self._auto_state("扫图失败，正在关游戏重启再扫…")
                import threading
                threading.Thread(target=self._auto_restart_worker, args=(code,),
                                 daemon=True, name="auto-scan-restart").start()
            elif _user_stop:
                # ★F452（2026-12-25 老板「定时的 F10 和一键扫荡的 F10 一样，停止进度就成」）：
                #   旧实现只让 _user_stop 挡住「失败→重启再扫」，代码照样落到下面的 else，
                #   _auto_close_kicked=True → 启动 _auto_close_worker() 把游戏关掉，
                #   等于按一次急停顺手把游戏也关了，跟「一键扫荡 F10」效果对不上。
                #   现在人工停止在本分支直接收队，游戏原样留着，要关由老板自己关。
                self._auto_state("已人工停止（游戏保留）")
                self._w("# 定时链：人工停止 → 只停进度，不关游戏（关闭请手动或按界面「关闭游戏」）")
            else:
                _auto_close_kicked = True
                self._auto_state("扫图结束，正在关游戏…")
                import threading
                threading.Thread(target=self._auto_close_worker, daemon=True).start()
        if _auto_rescan:
            # 重扫链要靠 root.after 回到主线程才能开跑，这里绝不能弹模态窗（F399 教训：
            # 无人值守时模态窗一挂，主线程就死在这行，重扫永远起不来）。本轮先只写界面日志，
            # 等重扫那一轮真正结束后再弹窗。
            self._w("# 定时链：本轮扫图失败，先重启重扫，结果等重扫结束再提示")
            return
        _auto_tail = ("\n\n★ 定时轮次：已经在自动关闭游戏，不用等这个窗点确定。"
                      if _auto_close_kicked else "")
        # 老板长期口径：任务结束必须给可见提醒，不能默默结束
        try:
            if _user_stop and code not in (0,):
                # ★F452（2026-12-25 老板「F10 一按弹出好多框框」）：人工停止是老板亲手按的，
                #   人就在机器前，不需要再用模态框通知。旧实现这里 showinfo，会和
                #   fly_sweep 的完成小窗、以及上一轮残留的提示框叠成一堆。
                self._w("# 定时链：已人工停止收队（返回码 %s），不弹窗" % code)
            elif self._gate_report:
                lines = [m for _ok, m in self._gate_report.values()]
                ok_n = sum(1 for _ok, _m in self._gate_report.values() if _ok)
                tot = len(self._gate_report)
                if ok_n == tot:
                    head = "扫荡完成：%d 张图的区块全部达标。" % tot
                else:
                    head = ("扫荡完成：%d 张图里 %d 张达标，其余已记缺口后继续切图扫完。"
                            % (tot, ok_n))
                messagebox.showinfo("扫荡完成（返回码 %s）" % code,
                                    head + "\n\n" + "\n".join(lines) + _auto_tail)
            elif code in (0,):
                # F208（2026-12-10 老板「正常结束也弹一个扫荡完成提示」）：闸门阈值为 0 时不判
                # 完成率，但正常结束也必须给可见提醒，不能默默结束。
                messagebox.showinfo("扫荡完成（返回码 0）",
                                    "任务已正常结束，排队的图都跑完了。\n\n"
                                    "本次未逐图判区块完成率（阈值为 0 或未开一键扫荡），"
                                    "按脚本正常退出判定。详情见界面日志。" + _auto_tail)
            else:
                messagebox.showwarning("任务结束（返回码 %s）" % code,
                                       "任务非正常结束，详情见界面日志。" + _auto_tail)
        except Exception:
            pass
        # ★ F389（2026-12-23 老板「扫图完毕自动关闭」）：定时拉起的这一轮，扫完关游戏。
        #   非定时的正常扫图（老板手动点开始）不关游戏，避免误杀。
        # ★ F399（2026-12-24）：这段判定已上移到本函数开头（弹窗之前）——留在弹窗之后等于
        #   定时无人值守时永远不执行。此处只留说明，不要再把线程启动搬回来。


    # ---------- F236：F10 / 停止按钮的真正收队链 ----------
    # 需要主动松开的虚拟键码：W/A/S/D、SPACE、CTRL(左右)、SHIFT(左右)、ESC、
    # T/F（开关面板热键）、F9（打点）、F10（急停）、数字 0-9（面板/快捷）。0x03 = 同级键。
    _STOP_KEYUP_VKS = (0x57, 0x41, 0x53, 0x44, 0x20, 0x11, 0xA2, 0xA0, 0xA1, 0x10,
                       0x1B, 0x54, 0x46, 0x78, 0x79,
                       0x30, 0x31, 0x32, 0x33, 0x34, 0x35, 0x36, 0x37, 0x38, 0x39)

    def _write_stop_flag(self, why):
        """F236（外部审计断点 B8）：停止意图落盘，带时间戳+PID+来源，事后可追溯。

        旧实现只有一个内存里的 self._stop_req 布尔，子进程读不到、日志里也没有痕迹，
        老板事后问"什么时候按的停止、停的是哪个 PID"完全无从查起。
        """
        try:
            d = os.path.join(FLY_DIR, "temp")
            os.makedirs(d, exist_ok=True)
            fp = os.path.join(d, "stop.flag")
            ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
            ms = int((time.time() % 1) * 1000)
            cp = self.proc.pid if self.proc is not None else "-"
            gp = (getattr(self, "_gate_proc", None) or None)
            gp = gp.pid if gp is not None else "-"
            with open(fp, "a", encoding="utf-8") as f:
                f.write("%s.%03d|stop requested|来源=%s|ui_pid=%s|scan_pid=%s|gate_pid=%s\n"
                        % (ts, ms, why, os.getpid(), cp, gp))
            return fp
        except Exception as e:
            self._w("# 写停止标志失败（不影响停止动作）：%s" % e)
            return None

    def _invalidate_run_region(self, why="ui_stop"):
        """★ F376（2026-12-22）：UI 停止时作废 fly_sweep 的**任务区广播**。

        temp/run_region.json 是单文件广播（写者：fly_sweep 主进程，读它的有两处）：
          · locate_source.run_region() → read_region_hint() → 界面 _player_region() 兜底
          · locate_source.run_region() → _task_region_live() → _loc_apply() 的 F285 防误跳
        正常情况下 fly_sweep 收工时会写 stopped=True（fly_sweep.py `_touch_run_region(
        force=True, stopped=True)`），但 F10 / UI 停止走 `taskkill /T /F` 强杀，Python
        的收尾不执行 → 文件里上一张图的 region 原封不动躺着，RUN_REGION_TTL(240s) 内
        它仍被当作"活任务在跑"。后果：老板停掉一键扫荡后手动传送，定位已经报出新图，
        _loc_apply 仍判「定位报 X、任务在 Y」→ 不切画布 → 不锁图、地图不跟人走；
        等 240s 自然过期又自己好 —— 这就成了"时好时坏、修几遍都修不好"。

        只改 stopped / 时间戳字段，region 原值保留（不删文件、不动 fly_sweep 主链、
        不动定位内核、不改 TTL），幂等，重复调用无副作用。
        """
        try:
            d = os.path.join(FLY_DIR, "temp")
            os.makedirs(d, exist_ok=True)
            fp = os.path.join(d, "run_region.json")
            if not os.path.exists(fp):
                return False                      # 从没广播过，本来就不用作废
            rr = {}
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    rr = json.load(f) or {}
            except Exception:
                rr = {}
            if not isinstance(rr, dict):
                return False
            _old = str(rr.get("region") or "-")
            _was = bool(rr.get("stopped"))
            rr["stopped"] = True
            rr["ts"] = time.time()
            rr["t"] = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
            rr["by"] = str(why or "ui_stop")
            with open(fp, "w", encoding="utf-8") as f:
                json.dump(rr, f, ensure_ascii=False)
            if not _was:
                # 文案口径同 F354：说清是"主动作废广播"，不是"本来就没任务"，别误导排查
                self._w("# 任务区广播已作废（run_region·%s）：stopped=true（原 region=%s）"
                        " → 停止后手动传送，地图按定位自动切图与自动锁定恢复" % (why, _old))
            return True
        except Exception as e:
            self._w("# 作废任务区广播失败（不影响停止流程）：%s" % e)
            return False

    def _release_all_keys(self):
        """F236（外部审计断点 B3）：UI 侧自己补发 KEYUP，不依赖被杀子进程的 finally。

        TerminateProcess 不走 finally，子进程 gap_sweep.py:finally 里的 F.release_all()
        永远不会执行；若被杀时正停在 keydown 中间态，游戏侧收到的是持续按下，
        人就会自己继续往前飞 —— 这正是老板说的"脚本还在运转"最像的一条。
        """
        try:
            import ctypes
            u32 = ctypes.windll.user32
        except Exception as e:
            self._w("# 松键不可用（ctypes 加载失败）：%s" % e)
            return 0
        n = 0
        for vk in self._STOP_KEYUP_VKS:
            try:
                u32.keybd_event(vk, 0, 0x0002, 0)      # KEYEVENTF_KEYUP
                n += 1
            except Exception:
                pass
        time.sleep(0.05)                              # 给系统一点时间落地
        return n

    def stop(self):
        """F236（2026-12-10 老板「F10 强制关闭没用，现在脚本还在运转」）：

        旧实现只有一个 `self.proc.terminate()` + 2 秒后 `kill()`：
          - 只杀一层，孙进程（reg_sift.py）变孤儿继续跑（断点 B5）；
          - 不松键，人还在飞（断点 B3）；
          - 不落盘，事后无痕（断点 B8）；
          - `self.proc is None` 分支（判闸门阶段）完全杀不动后台 gap_sweep --dry-run（断点 B4）。
        现口径按老板定的顺序：先写标志 → 先杀进程树（taskkill /T /F）→ 最后补松键。
        刻意"先杀后松"：子进程若还活着会继续发 keydown，UI 的 keyup 会被它顶掉，造成抖动。
        """
        # ★F398（2026-12-24 老板「F10 停止对定时启动无效，加上去，F10 也能停止定时启动」）：
        #   定时启动期间 `self.proc is None`（扫图还没开跑），旧 stop() 只管扫图子进程，
        #   按下 F10 / 点「停止」只会把界面刷成「正在停止…」，auto_sweep.prepare_game 还在
        #   那儿慢慢点、慢慢等（最狠的是救场要等 10 分钟更新）。这里补一条：只要定时链正忙，
        #   就往 auto_sweep 打停止位 —— 它每个循环拍、每次等待（_sleep/_wait_update）都查。
        if getattr(self, "_auto_busy", False):
            # ★F453（2026-12-25 老板「停止按钮和 F10 应该同样发挥作用」）：这里必须同时
            #   置 `_auto_stop_hit` —— `_auto_worker` 用它判定「这轮是人主动喊停」，
            #   命中才会把放弃路径走成 quiet（不弹「定时扫图未开跑」警告框）。旧实现只有
            #   F10 观察线程会置这个标记，界面「停止」按钮不置，于是同样停下定时链，
            #   按 F10 静默收队、点按钮却弹一个警告框 —— 两条路径行为不一致。
            self._auto_stop_hit = True
            try:
                _amod = self._auto_mod()
                _amod.request_stop("界面停止/F10（定时启动）")
                self._w("# 定时链已收到停止请求：不再点、不再等（含救场 10 分钟等待）")
            except Exception as _e:
                self._w("# 给定时链发停止请求失败（不影响扫图停止）：%s" % _e)
        self._stop_req = True
        # ★F432（2026-12-24 老板「定时启动里按 F10 直接重启能修吗，和正常一键扫荡一样就行」）：
        #   这里是 F10 / 停止按钮 / 关窗的唯一入口，统一打上「人工停止」标记。
        #   定时链的 _finish() 看到这个标记就不再走 F403「失败→关游戏→重启→再扫」，
        #   而是和手动一键扫荡一样直接收队：只关游戏、不重启、不弹失败警告。
        self._user_stop = True
        self._queue = []
        self._cov_watch = None      # F254-B：停止时立即撤掉覆盖率看门狗，别再自动杀进程
        self._cov_hit = None
        self.status.configure(text="正在停止…")
        self._w("# 停止请求：已置停止位、清空队列")
        fp = self._write_stop_flag("UI停止按钮/F10/关窗")
        if fp:
            self._w("# 已写停止标志（时间戳+PID+来源）：%s" % fp)

        # ★ F351-D2（2026-12-20 老板「fls 锁存解锁」）：UI 停止 / 关窗同样要把城邦锁作废。
        #   旧实现只置停止位 + 杀进程树，锁账里上一张图的硬锁会一直留到 TTL(900s) 自然过期；
        #   12-20 15:05 那次急停后 temp/zone_lock.json 还写着 xysg、人其实已经在 fls，
        #   下游于是继续按 xysg 选图 —— 这条就是现场那个"锁着不放"的来源之一。
        #   UI 停止是"人主动喊停"，与大地图切换一样属于锁存的合法失效时机，写在这里不算越权。
        try:
            if FLY_DIR not in sys.path:
                sys.path.insert(0, FLY_DIR)
            import zone_lock as _ZL
            _ZL.invalidate("ui_stop")
            # ★ F354（老板「C：解锁文案别误导」）：旧文案「已作废城邦锁存」跟 describe 的
            #   「无锁存文件」凑在一起读着像「本来没锁」，改成动作句。
            self._w("# 锁已失效，主动解锁（zone_lock·ui_stop）：%s" % _ZL.describe())
        except Exception as e:
            self._w("# 作废城邦锁存失败（不影响停止流程）：%s" % e)

        # ★ F376（2026-12-22 老板「F10 停止一键扫荡后，我手动选择地图传送，地图定位、
        #   自动锁定的功能就消失了」「手动传送到 xysg 后地图没跟着变过来」）：
        #   停止时把**任务区广播也一并作废**，与上面作废城邦锁是同一类「人主动喊停 = 锁存
        #   合法失效」的时机。
        #   病灶：fly_sweep 正常收工才写 stopped=True（fly_sweep.py `_touch_run_region(
        #   force=True, stopped=True)`），而 F10 / UI 停止走的是 `taskkill /T /F` 强杀，
        #   那行永远执行不到 → temp/run_region.json 里上一张图的 region 原样留着，
        #   `locate_source.run_region()` 在 RUN_REGION_TTL(240s) 内仍把它当「活任务」。
        #   于是 F285 防误跳把 `_task_region_live()` 当真值：老板传到另一张图，定位明明报了
        #   新图，_loc_apply 却判「定位报 X、任务在 Y」→ 拦掉「切画布」→ 不锁图、地图不跟人走。
        #   等 240s 自然过期又自己好了 —— 这正是老板看到的「时好时坏、修几遍都修不好」：
        #   每次改完重启再等几分钟看都是好的，现场抓不到。
        #   只写 stopped=true 作废广播，不动 fly_sweep 主链、不动定位内核、不改 TTL；
        #   下次开扫 fly_sweep 启动即 `_touch_run_region(force=True)` 写回 stopped=false。
        #   先写一次（占住广播），杀完进程树后再写一次（幂等补刀，见 stop() 末尾）——
        #   fly_sweep 的 log() 里藏着 30s 节流的 _touch_run_region()，若恰好在 taskkill
        #   落地前刷了一次，会把 stopped 又写回 false，所以必须补第二枪。
        self._invalidate_run_region("ui_stop")

        # 1) 判闸门阶段的 gap_sweep --dry-run：旧实现拿不到句柄，最长空转 180 秒
        gp = getattr(self, "_gate_proc", None)
        if gp is not None:
            self._gate_proc = None
            try:
                gp.kill()
                self._w("# 已杀掉判闸门 gap_sweep --dry-run（PID %s）" % gp.pid)
            except Exception as e:
                self._w("# 判闸门子进程收队失败（可能已自行退出）：%s" % e)

        # 2) 当前扫图子进程：连整棵进程树一起杀（含 reg_sift 孙进程）
        p = self.proc
        if p is not None:
            pid = p.pid
            ok = False
            try:
                r = subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)],
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   creationflags=0x08000000,   # 不弹黑框
                                   timeout=5)
                ok = (r.returncode == 0)
                self._w("# taskkill /T /F /PID %s → 返回码 %s（含孙子进程）" % (pid, r.returncode))
            except Exception as e:
                self._w("# taskkill 失败，回退 terminate/kill：%s" % e)
            if not ok:
                try:
                    p.terminate()
                except Exception:
                    pass

                def _kill():
                    time.sleep(2.0)
                    try:
                        p.kill()
                    except Exception:
                        pass
                threading.Thread(target=_kill, daemon=True).start()
                self._w("# 已回退 terminate，2 秒后 kill 补刀")
            # 注意：不在这里把 self.proc 置 None —— 留给 _pump 读完全部输出后
            #   走 _done() → _finish() 正常收队，避免界面卡在"正在停止…"。
        else:
            self._w("# 当前无扫图子进程（可能正卡在判闸门），已置停止位，闸门结果不再续跑")

        # 3) 最后补一轮松键：这一刻子进程已经被杀，keyup 不会再被 keydown 顶掉
        n = self._release_all_keys()
        self._w("# 已补发 %d 个按键 KEYUP（W/A/S/D/SPACE/CTRL/SHIFT/ESC/T/F/F9/F10/0-9）" % n)

        # 4) ★ F376：进程树已经杀干净，再补一枪作废任务区广播（幂等）。
        #    fly_sweep 的 log() 内置 30s 节流的 _touch_run_region()（stopped=False），
        #    若它恰在第一枪与 taskkill 之间刷了一次，第一枪会被覆盖回"在跑"，
        #    所以必须等子进程真死了再补。到这里 run_region.json 一定停在 stopped=true。
        self._invalidate_run_region("ui_stop")

    # ---------- 输出 ----------
    def _w(self, s):
        self.log.configure(state="normal")
        self.log.insert("end", s + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")
        if self.logfile:
            try:
                self.logfile.write(s + "\n")
                self.logfile.flush()
            except Exception:
                pass

    def _clear(self):
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def open_tip(self):
        """★ F365（2026-12-21）：打赏/赞助入口。

        地址只从 界面配置.json 的 "打赏地址" 读，不写死在代码里 —— 换主页/多个收款页
        只改 json 一行，不用动 pyw、也不用重打包。
        文案口径（DEV_NOTES 已记）：工具永久免费，打赏是自愿支持，不做"打赏换功能"承诺。
        """
        import webbrowser
        url = str(getattr(self, "_tip_url", "") or "").strip()
        if not url:
            messagebox.showinfo(
                "打赏支持",
                "还没有设置打赏地址。\n\n"
                "在 界面配置.json 里填 \u300c打赏地址\u300d: \u300chttps://ifdian.net/a/你的主页id\u300d 后\n"
                "重开本界面，这个按钮就会出现。",
                parent=self.root)
            return
        if not url.lower().startswith(("http://", "https://")):
            url = "https://" + url
        try:
            webbrowser.open(url)
            try:
                self.status.configure(text="已打开打赏页：%s（工具永久免费，打赏纯自愿，不换功能）" % url)
            except Exception:
                pass
        except Exception as e:
            messagebox.showerror("打不开打赏页",
                                 "用系统浏览器打开失败：%r\n\n地址：%s\n可手动复制到浏览器打开。" % (e, url),
                                 parent=self.root)

    def open_marks(self):
        """★ F383（2026-12-23 老板口径）：「UI 界面有个打开标记目标的文件夹，打开的路径是
        错了，没 UI 闪光的截图，要直接打开能看到 UI 闪光标记的截图」。
        原来固定打开 marks\\ 根目录，看不到闪光 UI 截图；现在优先打开
        marks\\sparkle_samples（闪光 UI 命中样本，含 x4 放大图，人眼可直接读距离数字）。"""
        d = os.path.join(FLY_DIR, "marks", "sparkle_samples")
        try:
            if not os.path.isdir(d):
                os.makedirs(d, exist_ok=True)
            os.startfile(d)
        except Exception as e:
            messagebox.showerror("打不开", str(e))

    def on_close(self):
        """F236（外部审计断点 B7）：关窗复用 stop()，并等子进程真消失再 destroy。

        旧实现只 terminate()、没有 2 秒补刀，也不处理判闸门的 _gate_proc 与松键：
        对不响应 terminate 的进程（卡在视觉定位/GPU 等待）关窗即留僵尸，界面没了、
        再没有任何 UI 能停它 —— 老板看到的就是"脚本还在运转"却找不到入口停。
        """
        if self.proc is not None or getattr(self, "_gate_proc", None) is not None:
            if not messagebox.askyesno("还在运行", "任务还没结束，确定要停止并关闭吗？"):
                return
            self.stop()
            # 最多等 2.5 秒确认子进程消失；期间要跑 Tk 事件循环，
            # 否则 _pump 线程 after(_done) 的回调落不了地，self.proc 永远不会变 None。
            deadline = time.time() + 2.5
            while time.time() < deadline:
                if self.proc is None and getattr(self, "_gate_proc", None) is None:
                    break
                try:
                    self.root.update()
                except Exception:
                    pass
                time.sleep(0.05)
            if self.proc is not None:
                try:
                    self.proc.kill()
                except Exception:
                    pass
                self.proc = None
            self._release_all_keys()          # 关窗前再补一轮松键，防止 keydown 残留
            self._w("# 已停止子进程并松键，关闭界面")
        self._save_cfg()
        self.root.destroy()


    # ================= 页签2：模组开关 =================
    def _build_tab_switch(self):
        tab = ttk.Frame(self.nb, padding=6)
        self.nb.add(tab, text="  模组开关  ")
        canvas = tk.Canvas(tab, highlightthickness=0)
        sb = ttk.Scrollbar(tab, orient="vertical", command=canvas.yview)
        inner = ttk.Frame(canvas)
        inner.bind("<Configure>",
                   lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.create_window((0, 0), window=inner, anchor="nw")
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        hdr = ttk.Frame(inner, padding=(8, 6, 8, 2))
        hdr.pack(fill="x")
        for t, w in (("", 2), ("开关", 24), ("源码默认", 10),
                     ("面板值", 10), ("", 10), ("说明", 40)):
            ttk.Label(hdr, text=t, width=w).pack(side="left")

        groups = {}
        for it in self.pdata.get("switches", []):
            groups.setdefault(it.get("group", "其他"), []).append(it)
        # ★ F390（2026-12-23 老板）：定时一键扫荡已迁到「运行」页「开始」下方的大按钮面板，
        #   模组开关页这里不再重复建（同一份配置只能有一个操控入口，避免两处值打架）。

        for gname, items in groups.items():
            box = ttk.LabelFrame(inner, text=" " + gname + " ", padding=(8, 4))
            box.pack(fill="x", padx=8, pady=4)
            for it in items:
                self._switch_row(box, it)
        if not groups:
            ttk.Label(inner, text="读不到 fly_sweep\\panel_data.json 的 switches 清单。",
                      foreground="#b00").pack(anchor="w", padx=10, pady=8)

        bar = ttk.Frame(inner, padding=(8, 8))
        bar.pack(fill="x")
        ttk.Button(bar, text="保存开关", command=self.save_switches).pack(side="left")
        ttk.Button(bar, text="跑自检 check_funcs",
                   command=lambda: self._run_py("check_funcs.py")).pack(side="left", padx=6)
        ttk.Button(bar, text="台账体检 feat_audit",
                   command=lambda: self._run_py("feat_audit.py")).pack(side="left")
        ttk.Label(inner, text="勾选后点「保存开关」写入 panel_config.json；"
                             "下次点「开始」跑 fly_sweep.py 时按同名全局开关生效。",
                  foreground="#555").pack(anchor="w", padx=10, pady=(0, 10))

    def _switch_row(self, parent, it):
        key = it["key"]
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=1)
        cur = self.pcfg.get(key, None)
        src = self.pdefaults.get(key, it.get("default"))
        if it.get("type") == "int":
            var = tk.StringVar(value=str(cur if cur is not None else src))
            ttk.Label(row, text=it.get("label", key), width=24, anchor="w").pack(side="left")
            ttk.Label(row, text=str(src), width=10).pack(side="left")
            ttk.Entry(row, textvariable=var, width=8).pack(side="left")
            self.pvars[key] = ("int", var)
        else:
            var = tk.BooleanVar(value=bool(cur if cur is not None else src))
            tk.Checkbutton(row, text=it.get("label", key), variable=var, anchor="w",
                           width=22, font=("微软雅黑", 10)).pack(side="left")
            ttk.Label(row, text=str(src), width=10).pack(side="left")
            tk.Label(row, text="面板已改" if (cur is not None and cur != src) else "",
                     fg="#b26a00", width=10).pack(side="left")
            self.pvars[key] = ("bool", var)
        ttk.Label(row, text=it.get("note", ""),
                  foreground="#555").pack(side="left", padx=6)

    def save_switches(self):
        out = {}
        bad = []
        for key, (typ, var) in self.pvars.items():
            if typ == "bool":
                out[key] = bool(var.get())
            else:
                try:
                    out[key] = int(str(var.get()).strip())
                except ValueError:
                    bad.append(key)
        try:
            with open(SW_CFG, "w", encoding="utf-8") as f:
                json.dump(out, f, ensure_ascii=False, indent=2)
        except Exception as e:
            messagebox.showerror("写入失败", str(e))
            return
        self.pcfg = out
        msg = "已写入 panel_config.json（%d 项）" % len(out)
        if bad:
            msg += "；这些不是整数已跳过：%s" % "、".join(bad)
        self.status.configure(text=msg)

    # ================= 第一页右侧：地图（内置内核 mapcore，不启第二个 APP） =================
    #
    # 口径（2026-12-08 老板第 3 步）：只要四件事——地图底图、扫描黄层、扫描百分比、
    # 自动标记闪光。全部由 fly_sweep\embed_map.py 在**本进程内** import 内置地图内核
    # （fly_sweep/mapcore 的 bsm 纯模块）算出来，不开任何外部地图窗口、不起第二进程、不连手机。
    #
    # 2026-12-08 老板改口径：地图搬进第一页、直接替代原来的黑框运行日志；
    # 黑框日志整体挪到「运行数据」页签（见 _build_tab_log）。
    #
    # 闪光清空只有两种（〇F）：① 本页点图标「已捕捉，清掉」单个；② 挂机跨 04:00 全部清。
    # 不做一键清全部按钮。
    def _build_map_panel(self, parent):
        # 惰性状态
        self._msrc = None                 # embed_map.MapSource
        self._msrc_region = None
        self.map_center = [4096.0, 4096.0]
        # ★ F313（2026-12-17 老板「游戏地图默认是 1:1 的，窗口不是，导致全图有像素偏移很难看；
        #   大、小地图默认最小就是 1:1 全图模式，不要像素拉伸」）：
        #   默认视角改成 **contain 全图**（整张 8192 方图等比装进画布，长宽比 1:1），
        #   不再默认 RADAR_ZOOM 放大铺满 —— 铺满时宽扁画布只能裁掉上下、还要靠边缘像素
        #   延展填空，就是老板说的"像素偏移"。
        #   map_zoom=None 表示"跟着画布尺寸自动算"，_map_fit_zoom 按 map_mode 给值。
        self.map_zoom = None
        self.map_mode = "contain"         # contain=全图（默认，1:1 不拉伸）/ cover=铺满
        self.map_follow = True            # True=雷达锁定玩家（只锁中心，不改缩放）
        # F232：「星彩含历史」布尔量在 __init__ 里就建好了（配置要存回来），此处不再重复建。
        self._map_eff_zoom = RADAR_ZOOM
        self._map_photo = None
        self._map_info = None
        self._map_drag = None
        self._map_after = None
        self._map_failed = ""
        self._loc_pos = None              # 最近一次定位结果（x, y, heading, source）
        self._map_tick_after = None

        # ★ F314（2026-12-17 老板「大地图不需要两个地图、浮起来、能自己调大小、加滚动条」）：
        #   运行页右栏只留一条「地图雷达」控制条；地图本体搬到下面那块 root 上的浮层里。
        ctl = ttk.LabelFrame(parent, text="③ 地图雷达（浮层显示 · 可拖边/角改大小）", padding=6)
        ctl.pack(fill="x", pady=(8, 0))
        r1 = ttk.Frame(ctl)
        r1.pack(fill="x")
        self.btn_mapf = ttk.Button(r1, text="浮层：开", width=9,
                                   command=lambda: self._mapf_toggle(None))
        self.btn_mapf.pack(side="left")
        ttk.Button(r1, text="刷新", width=6,
                   command=lambda: self._map_reload(True)).pack(side="left", padx=(4, 0))
        # ★ F232：默认只画本游戏日（04:00 日界）的星彩/闪光，勾上这个才看历史点
        ttk.Checkbutton(r1, text="星彩含历史", variable=self.map_sp_hist,
                        command=self._map_sp_toggle).pack(side="left", padx=(6, 0))
        r2 = ttk.Frame(ctl)
        r2.pack(fill="x", pady=(4, 0))
        ttk.Button(r2, text="－", width=3,
                   command=lambda: self._map_zoom_by(0.7)).pack(side="left")
        ttk.Button(r2, text="＋", width=3,
                   command=lambda: self._map_zoom_by(1.4)).pack(side="left")
        ttk.Button(r2, text="铺满", width=6,
                   command=lambda: self._map_fit(False)).pack(side="left", padx=(4, 0))
        ttk.Button(r2, text="全图", width=6,
                   command=lambda: self._map_fit(True)).pack(side="left", padx=(4, 0))
        self.btn_follow = ttk.Button(r2, text="雷达：开", width=8,
                                     command=self._map_toggle_follow)
        self.btn_follow.pack(side="left", padx=(4, 0))
        r3 = ttk.Frame(ctl)
        r3.pack(fill="x", pady=(4, 0))
        ttk.Label(r3, text="浮层尺寸", foreground="#0a4d8c").pack(side="left")
        for _i, _nm in enumerate(("小", "中", "大", "超大")):
            ttk.Button(r3, text=_nm, width=4,
                       command=lambda i=_i: self._mapf_scale_to(i)).pack(side="left", padx=(3, 0))
        ttk.Label(ctl, text="浮层：拖标题栏移动 / 拖边角改大小 / 滚轮缩放 / 双击回雷达",
                  foreground="#666").pack(fill="x", pady=(4, 0))

        # ---- F314 浮层本体：root 内 place()，不是 Toplevel、不建进程、不抢键鼠 ----
        w = tk.Frame(self.root, bg="#1b2229", bd=1, relief="solid")
        self.map_win = w
        _bar = tk.Frame(w, bg="#243040", height=26)
        _bar.pack(fill="x")
        _bar.pack_propagate(False)
        self._mapf_bar = _bar          # F314 补丁：档位换尺寸时要用它算装饰高
        _ttl = tk.Label(_bar, text="地图雷达", bg="#243040", fg="#d7e0e8",
                        font=("微软雅黑", 9, "bold"))
        _ttl.pack(side="left", padx=(6, 6))
        self.map_pct = tk.Label(_bar, text="覆盖 —", bg="#243040", fg="#7ee787",
                                font=("微软雅黑", 9, "bold"))
        self.map_pct.pack(side="left", padx=(0, 6))
        for _txt, _cmd, _wd in (("×", lambda: self._mapf_toggle(False), 2),
                                ("全图", lambda: self._map_fit(True), 4),
                                ("雷达", self._map_toggle_follow, 4),
                                ("＋", lambda: self._map_zoom_by(1.4), 2),
                                ("－", lambda: self._map_zoom_by(0.7), 2)):
            tk.Button(_bar, text=_txt, width=_wd, bd=0, bg="#2f3d4f", fg="#d7e0e8",
                      activebackground="#3d4f66", activeforeground="#ffffff",
                      font=("微软雅黑", 9), command=_cmd).pack(side="right",
                                                             padx=(0, 3), pady=2)
        # 只有标题栏/标题文字能拖（画布里的拖动仍然是地图平移，互不打架）
        for _wdg in (_bar, _ttl):
            _wdg.bind("<ButtonPress-1>", self._mapf_drag_start)
            _wdg.bind("<B1-Motion>", self._mapf_drag_move)
            _wdg.bind("<ButtonRelease-1>", self._mapf_drag_end)

        # 定位/朝向单独一行，后台线程刷新（避免打开地图页时被 1s 级视觉定位卡住）
        self._loc_txt = "定位 准备中…"
        self._loc_th = None
        # ★ 定高容器吃折行：Label 没有 height，文本顶高就会让 canvas 高度跟着抖，
        #   <Configure> → 重画 自激（历史实测每帧 25~68ms）。
        self._loc_box = tk.Frame(w, bg="#1b2229", height=24)
        self._loc_box.pack(side="bottom", fill="x")
        self._loc_box.pack_propagate(False)
        self.map_loc = tk.Label(self._loc_box, text=self._loc_txt, bg="#1b2229", fg="#8899a6",
                                anchor="w", justify="left", wraplength=520,
                                font=("微软雅黑", 8))
        self.map_loc.pack(fill="both", expand=True)
        self._lbl_box = tk.Frame(w, bg="#1b2229", height=28)
        self._lbl_box.pack(side="bottom", fill="x")
        self._lbl_box.pack_propagate(False)
        self.map_lbl = tk.Label(self._lbl_box, text="地图浮层载入中…", bg="#1b2229", fg="#9fc7e8",
                                anchor="w", justify="left", wraplength=520,
                                font=("微软雅黑", 8))
        self.map_lbl.pack(fill="both", expand=True)

        self.map_canvas = tk.Canvas(w, bg="#0d1117", highlightthickness=0,
                                    cursor="fleur", height=380)
        self.map_canvas.pack(fill="both", expand=True)
        self.map_canvas.bind("<Configure>", self._map_on_configure)
        self.map_canvas.bind("<ButtonPress-1>", self._map_press)
        self.map_canvas.bind("<B1-Motion>", self._map_motion)
        self.map_canvas.bind("<ButtonRelease-1>", self._map_release)
        self.map_canvas.bind("<MouseWheel>", self._map_wheel)
        self.map_canvas.bind("<Double-Button-1>", lambda e: self._map_toggle_follow(True))

        # 浮层状态（_load_cfg 里会覆盖）
        self._mapf_handles = {}
        self._mapf_geo = (-1, -1)      # 左上角；(-1,-1)=还没定，show 时落右下角
        self._mapf_wh = (0, 0)         # 0=用默认档
        self._mapf_scale_i = None      # None=按 _mapf_wh/默认档
        self._mapf_on = False
        self._mapf_rs = None           # 拖边/角会话
        self._mapf_drag = None         # 拖标题栏会话

    # ================= 页签2：运行数据（原第一页黑框日志） =================
    def _build_tab_log(self):
        tab = ttk.Frame(self.nb, padding=6)
        self.nb.add(tab, text="  运行数据  ")
        self.log_tab = tab
        top = ttk.Frame(tab)
        top.pack(fill="x", pady=(0, 4))
        ttk.Label(top, text="运行数据日志（原第一页黑框，按钮/清空等都在这里）",
                  foreground="#0a4d8c").pack(side="left")

        self.log = scrolledtext.ScrolledText(tab, height=20, wrap="none",
                                             bg="#101418", fg="#d7e0e8",
                                             insertbackground="#d7e0e8",
                                             font=("Consolas", 9))
        self.log.pack(fill="both", expand=True)
        self.log.configure(state="disabled")
        ttk.Label(tab, text="挂机进程的每一条输出都落在这里；第一页地图只看图，不再挤日志。",
                  foreground="#666").pack(fill="x", pady=(4, 0))

    # ================= F314：大地图浮层（拖动 / 拖边角改尺寸 / 档位持久化） =================
    #   老板 2026-12-17 口径：「大地图不需要两个地图，不需要 2 个地图」「浮起来」「能自己调大小」
    #   「ui 加个上下的滑动条」。F311 那套小地图浮层整链路在下线之列，这里改成**大地图本体**浮层。
    #   红线遵守：**不是第二个程序/窗口** —— 浮层是主窗口内 place() 的一块面板，依附 self.root，
    #   不建 Toplevel、不建独立进程、不抢键鼠、不注入任何输入；也**不额外抓帧**：
    #   只订阅已有 _map_ensure() 的 MapSource（内存图层）+ 已有定位结果，不进 wgrab 抓帧锁。
    #   主窗口仍 resizable(False, False) 锁死 —— 只让浮层自己变尺寸，不动页签/按钮的绝对布局。

    # ★ F315：Windows Tk8.6 只认 size_nw_se / size_ne_sw；写成 X11 的 size_nwse
    #   会在建拖拽把时抛 _tkinter.TclError: bad cursor spec，导致浮层 restore 直接失败。
    _MAPF_CURSOR = {"n": "size_ns", "s": "size_ns", "w": "size_we", "e": "size_we",
                    "nw": "size_nw_se", "se": "size_nw_se",
                    "ne": "size_ne_sw", "sw": "size_ne_sw"}

    def _mapf_chrome(self):
        """浮层上下"装饰"总高（标题栏 + 定位行 + 说明行），画布高度 = 外框高 - 它。"""
        tot = 0
        for nm in ("_mapf_bar", "_loc_box", "_lbl_box"):
            wd = getattr(self, nm, None)
            if wd is None:
                continue
            try:
                tot += int(wd.winfo_height() or 0)
            except Exception:
                pass
        return tot if tot > 20 else MAPF_CHROME_FALLBACK

    def _mapf_default_wh(self):
        i = getattr(self, "_mapf_scale_i", None)
        i = MAPF_DEFAULT_I if i is None else int(i)
        i = max(0, min(len(MAPF_SIZES) - 1, i))
        side = int(MAPF_SIZES[i][0])
        return (side, side + self._mapf_chrome())

    def _mapf_root_wh(self):
        try:
            self.root.update_idletasks()
        except Exception:
            pass
        return (max(360, int(self.root.winfo_width() or 0)),
                max(280, int(self.root.winfo_height() or 0)))

    def _mapf_clamp(self, x, y, w, h):
        rw, rh = self._mapf_root_wh()
        w = max(MAPF_MIN_W, min(int(w or 0), rw))
        h = max(MAPF_MIN_H, min(int(h or 0), rh))
        x = max(0, min(int(x or 0), rw - w))
        y = max(0, min(int(y or 0), rh - h))
        return x, y, w, h

    def _mapf_place_handles(self, W, H):
        """沿浮层四边四角铺 6px 的拖拽把（画布内部拖动仍是地图平移，互不打架）。"""
        T = 6
        spec = {"n":  (T, 0, max(1, W - 2 * T), T),
                "s":  (T, max(0, H - T), max(1, W - 2 * T), T),
                "w":  (0, T, T, max(1, H - 2 * T)),
                "e":  (max(0, W - T), T, T, max(1, H - 2 * T)),
                "nw": (0, 0, 2 * T, 2 * T),
                "ne": (max(0, W - 2 * T), 0, 2 * T, 2 * T),
                "sw": (0, max(0, H - 2 * T), 2 * T, 2 * T),
                "se": (max(0, W - 2 * T), max(0, H - 2 * T), 2 * T, 2 * T)}
        for k, (x, y, ww, hh) in spec.items():
            hd = self._mapf_handles.get(k)
            if hd is None:
                # F315：光标名不被本机 Tk 认时退回 fleur，绝不让一个光标把整个浮层搞崩
                try:
                    hd = tk.Frame(self.map_win, bg="#4a5f7a", bd=0,
                                  cursor=self._MAPF_CURSOR.get(k, "fleur"))
                except Exception:
                    hd = tk.Frame(self.map_win, bg="#4a5f7a", bd=0, cursor="fleur")
                hd.bind("<ButtonPress-1>", lambda e, d=k: self._mapf_resize_start(e, d))
                hd.bind("<B1-Motion>", self._mapf_resize_move)
                hd.bind("<ButtonRelease-1>", self._mapf_resize_end)
                self._mapf_handles[k] = hd
            try:
                hd.place(x=x, y=y, width=max(1, ww), height=max(1, hh))
                hd.lift()
            except Exception:
                pass

    def _mapf_apply(self, x, y, w, h, save=False):
        """限位 + place + 重排拖拽把 + 更新折行宽度。"""
        win = getattr(self, "map_win", None)
        if win is None:
            return
        x, y, w, h = self._mapf_clamp(x, y, w, h)
        self._mapf_geo = (int(x), int(y))
        self._mapf_wh = (int(w), int(h))
        try:
            win.place(x=x, y=y, width=w, height=h)
            win.lift()
        except Exception:
            _mini_log("mapf apply FAIL\n" + traceback.format_exc())
            return
        try:
            _wl = max(160, int(w) - 20)
            self.map_lbl.configure(wraplength=_wl)
            self.map_loc.configure(wraplength=_wl)
        except Exception:
            pass
        self._mapf_place_handles(w, h)
        if save:
            try:
                self._save_cfg()
            except Exception:
                pass

    def _mapf_show(self):
        win = getattr(self, "map_win", None)
        if win is None:
            return
        W, H = getattr(self, "_mapf_wh", (0, 0)) or (0, 0)
        if W <= 0 or H <= 0:
            W, H = self._mapf_default_wh()
        x, y = getattr(self, "_mapf_geo", (-1, -1)) or (-1, -1)
        rw, rh = self._mapf_root_wh()
        if x < 0 or y < 0:
            x, y = max(0, rw - int(W) - 14), max(0, rh - int(H) - 40)
        self._mapf_on = True
        if hasattr(self, "btn_mapf"):
            try:
                self.btn_mapf.configure(text="浮层：开")
            except Exception:
                pass
        self._mapf_apply(x, y, W, H, save=False)
        self._map_schedule()
        self._map_tick_kick()          # 保证重绘节拍在跑（不新建定时器）

    def _mapf_hide(self):
        win = getattr(self, "map_win", None)
        if win is not None:
            try:
                win.place_forget()
            except Exception:
                pass
        self._mapf_on = False
        if hasattr(self, "btn_mapf"):
            try:
                self.btn_mapf.configure(text="浮层：关")
            except Exception:
                pass

    def _mapf_toggle(self, on=None):
        want = (not bool(getattr(self, "_mapf_on", False))) if on is None else bool(on)
        if want:
            self._mapf_show()
        else:
            self._mapf_hide()
        _mini_log("mapf toggle on=%r geo=%r wh=%r"
                  % (want, getattr(self, "_mapf_geo", None),
                     getattr(self, "_mapf_wh", None)))
        try:
            self._save_cfg()
        except Exception:
            pass

    def _mapf_restore(self):
        """上次关界面时浮层开着 → 位置/尺寸从配置读回（_load_cfg 之后注册）。"""
        try:
            if not bool(getattr(self, "_mapf_on", True)):
                self._mapf_hide()
                _mini_log("restore skip mapf_on=False")
                return
            self._mapf_show()
            _mini_log("restore ok mapf geo=%r wh=%r mapped=%r"
                      % (getattr(self, "_mapf_geo", None), getattr(self, "_mapf_wh", None),
                         self.map_win.winfo_ismapped()))
        except Exception:
            _mini_log("restore FAIL\n" + traceback.format_exc())

    def _mapf_scale_to(self, i):
        """档位切尺寸（手拖过的自定义尺寸会被档位覆盖）。宽=边长，高=边长+装饰高 → 画布≈1:1。"""
        i = max(0, min(len(MAPF_SIZES) - 1, int(i)))
        self._mapf_scale_i = i
        W = int(MAPF_SIZES[i][0])
        H = W + self._mapf_chrome()
        g = getattr(self, "_mapf_geo", (-1, -1)) or (-1, -1)
        rw, rh = self._mapf_root_wh()
        x, y = int(g[0]), int(g[1])
        if x < 0 or y < 0:
            x, y = max(0, rw - W - 14), max(0, rh - H - 40)
        if not bool(getattr(self, "_mapf_on", False)):
            self._mapf_on = True
            if hasattr(self, "btn_mapf"):
                try:
                    self.btn_mapf.configure(text="浮层：开")
                except Exception:
                    pass
        self._mapf_apply(x, y, W, H, save=True)
        _mini_log("mapf scale i=%d wh=%r geo=%r" % (i, (W, H), self._mapf_geo))

    def _mapf_drag_start(self, ev):
        g = getattr(self, "_mapf_geo", (0, 0)) or (0, 0)
        self._mapf_drag = (int(ev.x_root), int(ev.y_root), int(g[0]), int(g[1]))

    def _mapf_drag_move(self, ev):
        d = getattr(self, "_mapf_drag", None)
        if not d:
            return
        x0, y0, gx, gy = d
        W, H = getattr(self, "_mapf_wh", (0, 0)) or (0, 0)
        if W <= 0 or H <= 0:
            W, H = self._mapf_default_wh()
        x, y, _w, _h = self._mapf_clamp(gx + (int(ev.x_root) - x0),
                                        gy + (int(ev.y_root) - y0), W, H)
        try:
            self.map_win.place_configure(x=x, y=y)
        except Exception:
            return
        self._mapf_geo = (x, y)
        return "break"

    def _mapf_drag_end(self, _ev=None):
        if getattr(self, "_mapf_drag", None):
            self._mapf_drag = None
            try:
                self._save_cfg()
            except Exception:
                pass
            _mini_log("mapf move geo=%r" % (getattr(self, "_mapf_geo", None),))

    def _mapf_resize_start(self, ev, d):
        g = getattr(self, "_mapf_geo", (0, 0)) or (0, 0)
        W, H = getattr(self, "_mapf_wh", (0, 0)) or (0, 0)
        if W <= 0 or H <= 0:
            W, H = self._mapf_default_wh()
        self._mapf_rs = (int(ev.x_root), int(ev.y_root),
                         int(g[0]), int(g[1]), int(W), int(H), str(d))
        return "break"

    def _mapf_resize_move(self, ev):
        s = getattr(self, "_mapf_rs", None)
        if not s:
            return
        x0, y0, X, Y, W, H, d = s
        dx, dy = int(ev.x_root) - x0, int(ev.y_root) - y0
        nx, ny, nw, nh = X, Y, W, H
        if "w" in d:
            nx, nw = X + dx, W - dx
        if "e" in d:
            nw = W + dx
        if "n" in d:
            ny, nh = Y + dy, H - dy
        if "s" in d:
            nh = H + dy
        # 到下限就钉住，别让左上角继续漂
        if nw < MAPF_MIN_W:
            if "w" in d:
                nx = X + (W - MAPF_MIN_W)
            nw = MAPF_MIN_W
        if nh < MAPF_MIN_H:
            if "n" in d:
                ny = Y + (H - MAPF_MIN_H)
            nh = MAPF_MIN_H
        self._mapf_apply(nx, ny, nw, nh, save=False)
        return "break"

    def _mapf_resize_end(self, _ev=None):
        if getattr(self, "_mapf_rs", None):
            self._mapf_rs = None
            self._mapf_scale_i = None      # 手拖过就是自定义尺寸，不再认档位
            try:
                self._save_cfg()
            except Exception:
                pass
            _mini_log("mapf resize end geo=%r wh=%r"
                      % (getattr(self, "_mapf_geo", None),
                         getattr(self, "_mapf_wh", None)))
        return "break"

    def _run_wheel(self, ev):
        """F314：运行页整体上下滚动。

        浮层画布的滚轮在 _map_wheel 里得分支都 return "break"，Tk 不会再冒泡到这里，
        所以"地图缩放"和"页面滚动"不会互相串。这里只对当前页签=运行页生效。
        """
        try:
            if str(self.nb.select()) != str(getattr(self, "run_tab", None)):
                return
            cv = getattr(self, "run_cv", None)
            if cv is None or cv.yview() == (0.0, 1.0):
                return                      # 内容没超出可视高度就不用滚
            cv.yview_scroll(-3 if int(ev.delta) > 0 else 3, "units")
        except Exception:
            pass


    def _map_on_tab(self, _ev=None):
        """切页签回来就重画一次，并保证实时雷达节拍在跑。"""
        self._map_reload(False)
        if self._map_visible():
            self._map_tick_kick()          # F193：节拍常驻，这里只是兜底保证活着
            self._live_start()

    # ---- 现场探测：老板第 4 问「站在闪光边上地图要更新」----
    def _live_start(self):
        """起一个 daemon 线程做现场采样（只在地图页可见时干活）。

        为什么 UI 要自己采：sparkle_log.jsonl / sparkle_tracks.jsonl 只在 fly_sweep 飞行
        扫图时才写；今天挂的是 ALAS，没有任何采样进程，地图就永远停在 12-07 的旧点。
        这里复用飞扫图那套判据（sparkle_watch.detect），命中就 append 到
        marks/sparkle_live.jsonl，地图 tick 会立刻读出来画上。
        """
        th = getattr(self, "_live_th", None)
        if th is not None and th.is_alive():
            return
        stop = getattr(self, "_live_stop", None)
        if stop is not None:
            stop.clear()
        else:
            self._live_stop = threading.Event()
        self._live_th = threading.Thread(target=self._live_worker, name="sparkle-live",
                                         daemon=True)
        self._live_th.start()

    def _live_worker(self):
        """循环：抓一帧 → 判闪光 → 定位 → 写 live 记录（去重靠坐标距离）。"""
        stop = self._live_stop
        sw = None
        em = None
        loc = None
        wg = None                        # ★ F310：抓帧模块，惰性导入（shared 帧用）
        last = (0.0, 0.0, 0.0)
        last_box = (-9999.0, -9999.0)    # ★ F272：上次登记时的屏幕检测框中心（像素）
        scan_chk = (0.0, False)          # (上次查询时间, 是否扫图在跑)，30s 才重查
        while not stop.is_set():
            try:
                # ★ F257（2026-12-13 老板「最初脚本发现这个 UI 图标就会登记到地图上，
                #   现在地图上看不到闪光标记」）：原来这里要求**停在地图页**才采样。
                #   老板停在「日志/开发备忘」页时整条现场探测等于停摆；而 sparkle_log /
                #   sparkle_tracks 只在 fly_sweep 飞行时才写，挂 ALAS 时没有任何别的采样源，
                #   于是「发现图标就登记」退化成了「只有盯着地图页才登记」。
                #   现在只要助手窗口没最小化就采样；地图页不可见时只写盘、不重绘。
                if not self._live_allowed():
                    stop.wait(2.0)
                    continue
                if em is None:
                    if FLY_DIR not in sys.path:
                        sys.path.insert(0, FLY_DIR)
                    import embed_map as em_mod
                    em = em_mod
                if sw is None:
                    import sparkle_watch as sw_mod
                    sw = sw_mod
                if loc is None:
                    import locate_source as loc_mod
                    loc = loc_mod
                # 扫图进程在跑就别抢帧（它自己会写轨迹，别和它抢 PrintWindow）
                if time.time() - scan_chk[0] > 30:
                    scan_chk = (time.time(), self._fly_scan_running())
                # ★ F310（2026-12-17 老板「一张图三个进程共用」）：
                #   闪光探测先吃**共享帧** —— 主扫图刚抓的那一帧，本进程零等锁直接读，
                #   拿不到（无帧/超龄/窗口不符）才自己抓。这样：
                #     ① 扫图在跑时 UI 不必整段让位 10s，闪光采样照常；
                #     ② 三路消费者（主扫图 / UI 地图定位 / UI 闪光）不再各自 PrintWindow；
                #     ③ 自己抓的分支保留"扫图在跑就让位"，绝不和主循环抢锁。
                img = None
                if LIVE_SHARE_ON:
                    try:
                        if wg is None:
                            import wgrab as wg_mod
                            wg = wg_mod
                        _h = 0
                        try:
                            _h = int(sw._hwnd() or 0)   # 严格校验：只吃本游戏窗口的帧
                        except Exception:
                            _h = 0
                        img = wg.share_frame(_h, LIVE_SHARE_MAX_AGE)
                    except Exception:
                        img = None
                if img is not None:
                    self._live_src = "share"
                    _n = getattr(self, "_live_src_n", None)
                    if _n is None:
                        _n = self._live_src_n = {}
                    _n["share"] = int(_n.get("share", 0)) + 1
                else:
                    self._live_src = "self"
                    _n = getattr(self, "_live_src_n", None)
                    if _n is None:
                        _n = self._live_src_n = {}
                    _n["self"] = int(_n.get("self", 0)) + 1
                    if scan_chk[1]:
                        stop.wait(10.0)
                        continue
                    img = sw.grab()
                if img is None:
                    stop.wait(4.0)          # 游戏窗口没开/最小化
                    continue
                # ★ F272-B：先告知采集器当前在哪张图，样本按 xysg/fls 归档
                try:
                    sw.set_region(str(getattr(self, "_cur_reg", "") or self.region.get() or ""))
                except Exception:
                    pass
                dets = sw.detect(img)
                self._live_beat = (time.time(), len(dets))   # 探针/状态栏用：心跳 + 本帧命中数
                if not dets:
                    stop.wait(LIVE_PROBE_SEC)
                    continue
                pos = loc.get_pos(allow_local=True, timeout=1.5)
                if not pos or pos.get("x") is None:
                    stop.wait(LIVE_PROBE_SEC)
                    continue
                x, y = float(pos["x"]), float(pos["y"])
                now = time.time()
                # 同一处闪光 5 分钟内只记一次，避免文件被我刷爆
                # ★ F272（老板「闪光 UI 出现在屏幕上却没登记」）：去重键原来只比玩家坐标，
                #   老板站着不动时，1600x900 画面里再出现另一处闪光（或上一帧是误报、这一帧
                #   才是真的），都会被这条 300s 规则整段吃掉 —— 表现就是「明明闪了，地图没点」。
                #   现在要求 玩家坐标 和 屏幕检测框位置 都接近才算同一处。
                _bx, _by = float(dets[0][0]), float(dets[0][1])
                if (abs(x - last[0]) < 150 and abs(y - last[1]) < 150 and now - last[2] < 300
                        and abs(_bx - last_box[0]) <= 48 and abs(_by - last_box[1]) <= 48):
                    stop.wait(LIVE_PROBE_SEC)
                    continue
                # ★ F257：定位没给 region 时**不要写空串**。sparkle_canvas_points() 把空串
                #   一律归到 xysg，老板在弗利斯城邦探到的点会被挂到新芽山谷，fls 图上永远
                #   不出现（同样是「探到了但地图上没有」）。兜底用 UI 当前锁定/归属的那张图。
                reg = self._region_from_pos((x, y, pos.get("heading"), pos.get("source"),
                                             pos.get("map_name"), pos.get("region")))
                if not reg:
                    reg = str(getattr(self, "_cur_reg", "") or "")
                _dd = None
                try:
                    _dl = sw.last_dd()          # ★ F272：白色距离数值证据（shadow，只落账不判定）
                    _dd = _dl[0] if _dl else None
                except Exception:
                    _dd = None
                # ★ F467（2026-12-31 老板反馈「点开没有截图」）：现场探测这一路原来
                #   只落账不落图 —— 今天 marks\sparkle_live.jsonl 里 53 条 tag="ui"
                #   记录全都没有 shot / mm_shot，地图上点这些图标只能看到「这一片
                #   没有留档截图」。当帧的 img 与 3D 检测框就在这里，直接按 F466 同
                #   规格存一对图（200×200 确认截图 + 小地图截图）；截图异常一律当没有
                #   图，绝不影响落账、去重口径与判定。
                _sh = None
                try:
                    import sparkle_shots as _sht
                    _sh = _sht.save_pair(img, dets[0], reg, x, y)
                except Exception:
                    _sh = None
                if em.live_append(x, y, reg, tag="ui",
                                  score=dets[0][4] if len(dets[0]) > 4 else None, dd=_dd,
                                  **(_sh or {})):
                    last = (x, y, now)
                    last_box = (_bx, _by)      # ★ F272：去重键同时记屏幕框位置
                    self._live_hits = getattr(self, "_live_hits", 0) + 1
                    # 地图页不可见时只写盘不重绘（F257：采样不再依赖地图页可见）
                    if self._map_visible():
                        try:
                            self.root.after(0, self._map_schedule)
                        except Exception:
                            pass
            except Exception:
                pass
            stop.wait(LIVE_PROBE_SEC)

    @staticmethod
    def _fly_scan_running():
        """fly_sweep.py 主扫图是否在跑：在跑就让它写轨迹，UI 不抢 PrintWindow 抓帧。

        ★ F356（2026-12-21 老板「任务栏隔十几秒闪一下黑框」）：
          原来这里每次起一个 powershell 跑 `Get-CimInstance Win32_Process` 查命令行，
          两个 30 秒定时器 ≈ 每 15 秒弹一个短命 powershell 黑框（Windows Terminal 接管默认
          终端后尤其明显）。改成直接读进程表（psutil，界面 3.11 / 主链 3.7.6 都已装），
          **全程不创建子进程** → 一个黑框都不会闪；没有 psutil 就干脆不查（宁可少抓帧）。
        只看命令行里有没有 fly_sweep.py，不碰它的进程/窗口。
        """
        try:
            import psutil
        except Exception:
            return False
        try:
            for p in psutil.process_iter(["cmdline"]):
                try:
                    cl = p.info.get("cmdline") or []
                except Exception:
                    continue
                for a in cl:
                    if a and "fly_sweep.py" in a:
                        return True
        except Exception:
            return False
        return False


    def _map_on_configure(self, e):
        """画布真变了才重画；±3px 的抖动一律不理。

        ★ 2026-12-09（老板「UI 的地图很卡」）：原来这里直接 _map_schedule()。
        两个状态栏 Label 是 wraplength=560 自动折行的，折行数一变就挤压画布高度，
        画布一变又触发重画，重画又改状态文字 —— 互相喂饭。实测画布高度 693↔642
        反复跳，每帧 25~68ms，主线程被塞满，拖动/滚轮就明显顿。
        """
        if (abs(int(e.width) - getattr(self, "_cfg_w", 0)) <= 3 and
                abs(int(e.height) - getattr(self, "_cfg_h", 0)) <= 3):
            return
        self._cfg_w, self._cfg_h = int(e.width), int(e.height)
        self._map_schedule()

    def _map_visible(self):
        """★ F314：地图不再是"运行页里的一块"，而是 root 上的浮层。

        判据改成：浮层开着（_mapf_on）、已 place 上去（ismapped）、主窗口没最小化。
        这样老板停在日志页/开发备忘页也照样出图，和 F311 小地图的取景行为一致，
        但只保留**一张**地图（老板「不需要 2 个地图」）。
        """
        try:
            if not bool(getattr(self, "_mapf_on", False)):
                return False
            win = getattr(self, "map_win", None)
            if win is None or not win.winfo_ismapped():
                return False
            if str(self.root.state()) == "iconic":
                return False
            return True
        except Exception:
            return False

    def _game_win_ok(self):
        """★F396：游戏窗口（标题含 AzurPromilia 且可见）现在在不在。

        判据与 sparkle_watch._hwnd 完全一致（EnumWindows + 标题包含 + IsWindowVisible），
        所以不会出现「闸门说在、grab 却抓不到」的两套口径。结果缓存 GAME_WIN_TTL 秒：
        雷达拍 500ms、采样拍 2s 都会来问，每拍都做一次 EnumWindows 是白烧。
        只看"窗口存在"，不看前台/最小化 —— 后台挂着、被别的窗口盖住都算在，照样采样
        （这本来就是 PrintWindow 的用法）。线程安全：两次调用之间最多重复枚举一遍，
        写缓存是无锁的标量赋值，最坏情况多枚举一次，不会出错。
        """
        try:
            import sparkle_watch as _sw
            return bool(_sw._hwnd(GAME_WIN_TITLE))
        except Exception:
            return False

    def _game_win_gate(self):
        """★F396：采样/定位的统一闸门，返回 True 表示可以干活。带缓存 + 状态变化打一行日志。"""
        now = time.time()
        chk = getattr(self, "_gwin_chk", None)
        if chk is not None and now - chk[0] < GAME_WIN_TTL:
            return chk[1]
        ok = self._game_win_ok()
        self._gwin_chk = (now, ok)
        prev = getattr(self, "_gwin_ok", None)
        self._gwin_ok = ok
        # 首次判定也报一次（prev 为 None）：否则「启动时游戏就没开」这种最常见的情况
        # 日志里一句都没有，老板会以为闸门没生效。之后只在状态翻转时各报一条。
        if prev != ok:
            # 本函数会被 sparkle-live 线程调用，_w 是直接写 Text 控件的，
            # 必须甩回主线程执行，绝不能在采样线程里碰 tk 控件。
            msg = "# 游戏窗口%s，%s（F396）" % (
                "已出现" if ok else "不存在",
                "恢复现场采样与地图定位" if ok else "暂停现场采样与地图定位")
            try:
                self.root.after(0, lambda m=msg: self._w(m))
            except Exception:
                pass
        return ok

    def _live_allowed(self):
        """★F257：现场探测的采样闸 —— 只看「助手窗口有没有被最小化」。

        老板原话：「最初，脚本发现这个 UI 图标就会登记在扫图助手 UI 的地图中标记，
        现在，我在地图上看不到闪光标记了」。旧闸是 `_map_visible()`（必须停在地图页），
        老板一停在日志/开发备忘页，采样线程就整段空转 —— 命中一次都没写进
        `marks/sparkle_live.jsonl`，地图自然一直停在旧点。

        现在：只要窗口没最小化就采（写盘与重绘分开，不可见时只写盘不重绘）；
        托盘隐藏（withdrawn）也算"在跑"，仍然采 —— 抓的是游戏窗口，与被隐藏的助手无关。

        ★F396（2026-12-23 老板「游戏窗口不存在就暂停采样和定位」）：再加一道
        **游戏窗口存在性**闸门。原来游戏关掉后本线程仍在循环里跑：先 share_frame(0)
        拿不到、再 sw.grab() 找不到窗口返回 None、`stop.wait(4.0)` 再白跑一轮，
        5s 一拍的 detect/定位链全靠运气失败。现在窗口不在就直接不采、不定位，
        线程只 wait(2.0) 睡到窗口回来（幂等自愈，窗口一出现立刻恢复采样）。
        """
        try:
            if str(self.root.state()) == "iconic":
                return False
        except Exception:
            pass
        return self._game_win_gate()

    def _map_ensure(self):
        """惰性载入 embed_map + 当前 region 的 MapSource，失败只在本页报错。"""
        if self._map_failed:
            return None
        try:
            import importlib
            # 2026-12-08 06:0x 修：pythonw 直接跑本文件时 sys.path[0] 是项目根，
            # 不含 fly_sweep，import_module("embed_map") 会 ModuleNotFoundError。
            if FLY_DIR not in sys.path:
                sys.path.insert(0, FLY_DIR)
            em = importlib.import_module("embed_map")
        except Exception as e:
            self._map_failed = "地图模块导入失败：%s: %s" % (type(e).__name__, e)
            self._ui_log(self._map_failed)
            self._map_show_text(self._map_failed +
                                "\n\n地图页要 import 内置地图内核的纯模块（mapcore/bsm，依赖 cv2/numpy/PIL）。"
                                "请用「打开助手界面.bat」启动（会自动选带这些库的 Python）；"
                                "\n其它页签不受影响。\n解释器：%s" % sys.executable)
            return None
        if not getattr(em, "available", lambda: True)():
            self._map_failed = "地图模块不可用：%s" % getattr(em, "IMPORT_ERROR", "未知")
            self._ui_log(self._map_failed)
            self._map_show_text(self._map_failed + "\n\n解释器：%s" % sys.executable)
            return None
        reg = self.region.get()
        if self._msrc is None or self._msrc_region != reg:
            try:
                self.map_lbl.configure(text="正在载入 %s 的地图数据…" % reg)
                self.root.update_idletasks()
                self._msrc = em.MapSource(reg)
                self._msrc_region = reg
            except Exception as e:
                self._map_failed = "载入 %s 失败：%s: %s" % (reg, type(e).__name__, e)
                self._map_show_text(self._map_failed)
                return None
        return self._msrc

    def _ui_log(self, msg):
        """把地图页的失败原因追加到 助手地图错误.log，方便老板双击后直接把日志给排查。

        只写失败，正常路径不落盘；文件超过 200KB 就重开一份，避免无限长。
        """
        try:
            path = os.path.join(HERE, "助手地图错误.log")
            if os.path.exists(path) and os.path.getsize(path) > 200 * 1024:
                try:
                    os.replace(path, path + ".1")
                except Exception:
                    pass
            with open(path, "a", encoding="utf-8") as f:
                f.write("%s\t%s\t%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"),
                                          os.path.basename(sys.executable), msg))
        except Exception:
            pass

    def _map_show_text(self, text):
        cv = self.map_canvas
        cv.delete("all")
        cv.create_text(24, 24, anchor="nw", fill="#d0d6dd", width=max(300, cv.winfo_width() - 48),
                       font=("微软雅黑", 10), text=text)
        self.map_pct.configure(text="覆盖 —")
        self.map_lbl.configure(text="地图页不可用", foreground="#b00")

    def _map_fit_zoom(self, w, h):
        """跟随窗口自适应的 zoom。

        cover（默认，铺满）：取画布长边，方图填满宽扁画布，不留黑色边；
        contain（全图）：取画布短边，整张 8192 方图都看得到，左右必然留边。
        """
        w = max(64, int(w or 0))
        h = max(64, int(h or 0))
        if getattr(self, "map_mode", "cover") == "contain":
            return max(0.01, min(w, h) / 8192.0)
        return max(0.01, max(w, h) / 8192.0)

    def _map_zoom_limits(self, w, h):
        """缩放下限/上限。

        2026-12-08 老板「缩小地图后正好填满画布，不要黑色」：
        下限从 contain(min/max) 改成 cover 铺满（max(w,h)/8192）—— 再往里缩，
        整张方图就小于画布，四周必然露黑底。cover 是"图依然填满画布"的最小 zoom。
        上限 2.0（约 8x 屏幕像素/世界单位），再放大只是插值糊。

        ★ F235（2026-12-10 老板「识别到的星彩到底标记上没有」）：上面这条下限一刀切，
          把「全图」按钮自己废掉了 —— 点「全图」时 `_map_fit_zoom` 算的是
          min(w,h)/8192（930×660 画布 → 0.0806），紧接着就被 clamp 抬回
          max(w,h)/8192=0.1135，所以「全图」和「铺满」实际是同一个视角，
          纵向只看到世界 y∈[1189,7003]，上下各裁掉 1189 单位：
          实测 fls 落标 3 点里 (5342,784) 屏幕 y=-46，永远画不出来。
          现在按模式给下限：cover 仍是铺满（不留黑边），contain 允许缩到整图装下。
        """
        w = max(64, int(w or 0))
        h = max(64, int(h or 0))
        lo = max(0.01, max(w, h) / 8192.0)
        if getattr(self, "map_mode", "cover") == "contain":
            lo = max(0.01, min(w, h) / 8192.0)
        return lo, 2.0

    def _map_clamp_zoom(self, z, w, h):
        lo, hi = self._map_zoom_limits(w, h)
        return max(lo, min(hi, z))

    def _map_reload(self, force):
        self._map_failed = ""
        if force:
            self._msrc = None
            self._msrc_region = None
            self.map_zoom = None
        if self._map_visible():
            self._map_schedule()

    def _map_sp_toggle(self):
        """★ F232（2026-12-10 老板）：切换「星彩含历史」——只重载星彩点，不动视角。

        为什么不走 `_map_reload(True)`：那个会把 map_zoom / map_center 一起清掉，
        老板一勾框视角就跳回整图。这里只让 MapSource 重读一遍 sparkle 数据。
        """
        src = self._msrc
        try:
            if src is not None:
                src.sp_hist = bool(self.map_sp_hist.get())
                src.load_sparkles()
            self._save_cfg()
        except Exception as e:
            self._ui_log("切星彩历史失败：%s: %s" % (type(e).__name__, e))
        if self._map_visible():
            self._map_schedule()

    def _map_region_changed(self):
        """地图页切图 → 同步运行页的 region（第 4 步：地图选项跟随）。"""
        self._msrc = None
        self._msrc_region = None
        self.map_zoom = None
        self.map_center = [4096.0, 4096.0]
        try:
            self._on_task(False)      # 顺带刷新运行页「将要执行」的 region
        except Exception:
            pass
        self._map_schedule()

    def _map_sync_region(self):
        """运行页改 region → 地图页跟着换图（由 self.region 的 trace 触发）。"""
        if self._msrc_region and self._msrc_region != self.region.get():
            self._msrc = None
            self._msrc_region = None
            self.map_zoom = None
            if self._map_visible():
                self._map_schedule()

    def _map_zoom_by(self, k):
        w, h = self.map_canvas.winfo_width(), self.map_canvas.winfo_height()
        z = self.map_zoom if self.map_zoom else self._map_fit_zoom(w, h)
        self.map_zoom = self._map_clamp_zoom(z * k, w, h)
        self._map_schedule()

    def _map_fit(self, contain=False):
        """铺满（contain=False）/ 全图（contain=True）。雷达开着时中心仍锁玩家。"""
        self.map_mode = "contain" if contain else "cover"
        self.map_zoom = None
        pos = getattr(self, "_loc_pos", None)
        if getattr(self, "map_follow", True) and pos:
            self.map_center = [float(pos[0]), float(pos[1])]
        else:
            self.map_center = [4096.0, 4096.0]
        self._map_schedule()

    # ---- 实时雷达：锁玩家 / 跟随刷新（抄 bsm/overlay.py 的 overlay 行为） ----
    def _map_toggle_follow(self, on=None):
        """雷达开关。开=视角中心锁玩家（overlay 的行为），关=自由拖动看全图区域。"""
        self.map_follow = (not getattr(self, "map_follow", True)) if on is None else bool(on)
        try:
            self.btn_follow.configure(text="雷达：开" if self.map_follow else "雷达：关")
        except Exception:
            pass
        if self.map_follow:
            self.map_mode = "cover"
            self.map_zoom = RADAR_ZOOM       # 回雷达视角就是"默认放大"
            pos = getattr(self, "_loc_pos", None)
            if pos:
                self.map_center = [float(pos[0]), float(pos[1])]
        self._map_schedule()

    def _map_tick(self):
        """雷达节拍：后台定位 + 闪光数据重载 + 只有真变了才重绘（约 500ms / 不可见 2s）。

        ★ F193（2026-12-09 老板「UI 地图要默认读玩家所在地图、实时更新人物位置，
          不管 UI 助手运行没有」）——旧版这里开头就 `if not self._map_visible(): return`，
          而且 finally 里也只有可见才续排期，造成两处硬伤：
            ① 界面停在别的页签/最小化时，定位根本不刷新，切回地图页才重新定位；
            ② 一旦切走，定时器永久停摆（只有页签事件能复活），定位就此"不更新"。
          现在定位与页面解耦：不管停在哪一页都刷新位置（地图不可见时降到 2s 一次，
          且不做重绘与闪光判断），定时器无条件续命。位置一回来 _loc_apply 就按坐标
          切图 + 移中心，切回地图页当下就是最新位置。
        """
        self._map_tick_after = None
        vis = False
        try:
            # ★ F257（2026-12-13）：现场闪光探测线程提到**可见性判断之前**启动。
            #   原来这行在 `if not vis: return` 之后，只有老板停在地图页那几拍才会被拉起；
            #   一旦老板常驻别的页签，探测线程从头到尾就没启动过 —— 「发现图标就登记」
            #   直接失效。现在节拍常驻 → 探测线程常驻（幂等，已在跑直接返回）。
            try:
                self._live_start()
            except Exception:
                pass
            # ★ F314：浮层不再单独 tick —— 大地图本体就是这张浮层，
            #   直接走下面正常的 _map_draw 节拍（_map_visible 已改成"浮层是否可见"）。
            vis = self._map_visible()
            self._loc_refresh()             # 内部自带线程互斥 + 节流；不可见也照跑
            if not vis:
                # ★ F254-B（老板 2026-12-12）：这里补一环。
                #   `_cov_live` 原本只在 `_map_draw` 里更新，而 `_map_draw` 有
                #   `if not self._map_visible(): return` —— 老板扫荡时多半停在"日志"页签，
                #   地图页不可见 → 覆盖率快照停更 → 60 秒后判据过期 → 「到 70% 就切图」永远不触发。
                #   这正是"之前做过设定但没完成测试"的直接死因，所以不可见也要刷新。
                self._cov_tick_refresh()
                return
            src = getattr(self, "_msrc", None)
            _chg = False
            if src is not None:
                # ① 闪光台账变了 → 重绘
                try:
                    if src.reload_sparkles():
                        _chg = True
                except Exception:
                    pass
                # ② ★ F160：实时黄层格子数变了 → 重绘（旧版没有这个哨兵，黄层就冻住了）
                try:
                    _lc = src.live_count()
                except Exception:
                    _lc = None
                if _lc is not None and _lc != getattr(self, "_paint_cnt", None):
                    self._paint_cnt = _lc
                    _chg = True
                # ③ ★ F160：玩家位置动了 >1m → 重绘（定位后台线程刷新后立刻跟手）
                _pos = getattr(self, "_loc_pos", None)
                if _pos:
                    _pv = getattr(self, "_paint_pos", None)
                    if (_pv is None or abs(float(_pos[0]) - _pv[0]) > 1.0
                            or abs(float(_pos[1]) - _pv[1]) > 1.0):
                        self._paint_pos = (float(_pos[0]), float(_pos[1]))
                        _chg = True
            # ④ ★ F239 心跳兜底：三条变化判据全不成立、或上次 _map_draw 半路失败
            #   return 后，地图会一直停在旧帧。这里按"最后一次重绘尝试"的时间戳兜住：
            #   正常 3s 必重绘一次，失败过则退避到 20s，任何情况下都不会永久冻住。
            if not _chg:
                try:
                    _now = time.time()
                    _last = float(getattr(self, "_map_last_draw_ts", 0.0) or 0.0)
                    _fail = float(getattr(self, "_map_fail_ts", 0.0) or 0.0)
                    _hb = (MAP_FAIL_BACKOFF_S
                           if (_now - _fail) < MAP_FAIL_BACKOFF_S else MAP_HEARTBEAT_S)
                    if (_now - max(_last, _fail)) > _hb:
                        _chg = True
                except Exception:
                    pass
            if _chg:
                self._map_schedule()
        except Exception as e:
            self._ui_log("雷达节拍异常：%s: %s" % (type(e).__name__, e))
        finally:
            # ★ F193：无条件续命。不续就等于界面自己把定位链掐死。
            try:
                self._map_tick_after = self.root.after(
                    RADAR_TICK_MS if vis else IDLE_TICK_MS, self._map_tick)
            except Exception:
                self._map_tick_after = None

    def _map_tick_kick(self):
        """F193：把常驻雷达节拍拉起来（幂等）。启动与切页签都调它。"""
        if getattr(self, "_map_tick_after", None):
            return
        try:
            self._map_tick_after = self.root.after(RADAR_TICK_MS, self._map_tick)
        except Exception:
            self._map_tick_after = None

    def _map_schedule(self):
        if self._map_after:
            try:
                self.root.after_cancel(self._map_after)
            except Exception:
                pass
        self._map_after = self.root.after(30, self._map_draw)

    def _map_draw(self):
        self._map_after = None
        if not self._map_visible():
            return
        # ★ F239：记录"最后一次重绘尝试"（成功失败都算），_map_tick 的心跳兜底靠它判断
        #   是否已经太久没画过。放在可见性判断之后——不可见本来就不该重绘。
        try:
            self._map_last_draw_ts = time.time()
        except Exception:
            pass
        # 2026-12-08 老板「地图上看不到紫色闪光」根因之一：首帧按未定型的画布尺寸(930px)
        # 算 zoom，图贴上去后画布只有 304px，只露出图像上 1/3，闪光全落在可见区外。
        # 这里先把待处理的布局跑完再取尺寸，保证渲染尺寸 == 实际画布尺寸。
        try:
            self.root.update_idletasks()
        except Exception:
            pass
        src = self._map_ensure()
        if src is None:
            return
        # ★ F313：告诉渲染器怎么填画布 —— 全图（contain）用 pad（等比方图居中、留边不拉伸），
        #   铺满（cover）才用旧的边缘像素延展。
        try:
            src.fill_mode = ("pad" if getattr(self, "map_mode", "contain") == "contain"
                             else "stretch")
        except Exception:
            pass
        # ★ F232：勾了「星彩含历史」→ 连历史点一起画（day_only=False）。
        #   只在开关真正变化时重载一次，不做每帧读盘。
        try:
            _want = bool(self.map_sp_hist.get())
            if getattr(src, "sp_hist", None) != _want:
                src.sp_hist = _want
                src.load_sparkles()
        except Exception:
            pass
        cv = self.map_canvas
        w, h = max(64, cv.winfo_width()), max(64, cv.winfo_height())
        # 2026-12-08 老板第 5 问：雷达默认必须"放大"，不是把整张 8192 方图缩成 12%。
        # 切 region / 换图会把 map_zoom 清成 None，那时不能退回 cover 铺满，
        # 要落回 RADAR_ZOOM，否则一换图视角就跳成"全图缩略"。
        if self.map_zoom:
            zoom = self.map_zoom
        else:
            # ★ F313：没手动定过缩放 → 按当前模式给（默认 contain 全图，1:1 不拉伸）。
            #   旧版这里 `elif map_follow: zoom = RADAR_ZOOM`，开界面即铺满放大，
            #   老板要的「默认最小 = 1:1 全图」永远看不到。跟随只决定取景中心，不决定缩放。
            zoom = self._map_fit_zoom(w, h)
        zoom = self._map_clamp_zoom(zoom, w, h)
        # 玩家位置提示（老板第 2 问：抄 map 那段玩家 marker）
        pos = getattr(self, "_loc_pos", None)
        player = (pos[0], pos[1], pos[2], pos[3]) if pos else None
        # 实时黄层（老板 2026-12-08「角色飞行后周围没有黄色图层」）：
        # 每帧按当前定位把「上一帧→这一帧」涂成一段黄，飞过的路会一路变黄。
        if pos:
            try:
                prev = getattr(self, "_paint_last", None)
                pts = []
                if prev and prev[2] == src.region:
                    pts.append((prev[0], prev[1]))
                pts.append((float(pos[0]), float(pos[1])))
                if src.live_mark_path(pts):
                    self._paint_new = int(getattr(self, "_paint_new", 0)) + 1
                self._paint_last = (float(pos[0]), float(pos[1]), src.region)
            except Exception:
                pass
        try:
            img, info = src.render((self.map_center[0], self.map_center[1]), zoom, w, h,
                                   player=player)
        except Exception as e:
            self._map_failed = "渲染失败：%s: %s" % (type(e).__name__, e)
            self._ui_log(self._map_failed)
            self._map_show_text(self._map_failed)
            self._map_fail_ts = time.time()      # ★ F239：失败时间戳，心跳据此退避
            return
        if img is None:
            self._map_show_text("取景超出画布，点「适应」或缩小。")
            self._map_fail_ts = time.time()      # ★ F239：同上，避免心跳空转刷屏
            return
        try:
            from PIL import ImageTk
        except Exception as e:
            self._map_failed = "PIL.ImageTk 不可用：%s" % e
            self._ui_log(self._map_failed)
            self._map_show_text(self._map_failed)
            self._map_fail_ts = time.time()      # ★ F239：同上
            return
        self._map_photo = ImageTk.PhotoImage(img)
        self._map_info = info
        self._map_eff_zoom = zoom
        cv.delete("all")
        cv.create_image(0, 0, anchor="nw", image=self._map_photo)
        # ★ 2026-12-09 修（地图卡顿/状态栏不动）：sparkle_state_summary() 是
        #   embed_map 的**模块级函数**，不是 MapSource 的方法。原来写成
        #   src.sparkle_state_summary()，每帧都在这里抛 AttributeError：
        #   → 图已经贴上去了，但状态栏永不更新、帧尾的定位触发与尺寸复查全被跳过。
        try:
            import embed_map as _em
            # ★ F235（2026-12-10 老板「识别到的星彩到底标记上没有」）：summary 必须按
            #   当前这张图的 region 与「星彩含历史」开关取值，否则状态栏是全区域+恒日界
            #   口径，会出现「说可见 4 点、图上实际只画 1 点」的口径分裂。
            st = _em.sparkle_state_summary(getattr(src, "region", None),
                                           not bool(getattr(src, "sp_hist", False)))
        except Exception as _se:
            self._ui_log("闪光状态汇总失败：%s: %s" % (type(_se).__name__, _se))
            st = {"total": 0, "today": 0, "hidden": 0, "day": None,
                  "fresh": "", "last_t": None}
        # ★ F231（2026-12-10 老板「大地图全黄了，才显示铺满 19%」）：
        #   UI 原来只挂一个 `fraction_text()`，分母是 POI 120m 缓冲膨胀出的「有效区」，
        #   既不是整图、也不是真实地形；老板拿眼睛看到的黄块去对这一个数，永远对不上。
        #   这里同时给两个口径：
        #     「有效区」= 黄层∩有效区/有效区（AP 内核口径，F203 闸门同款）
        #     「黄区整图」= 黄层/512²（肉眼"整张地图黄了多少"的真实比例）
        try:
            _fd = src.fraction_detail()
        except Exception:
            _fd = {}
        _vt = "—" if _fd.get("valid") is None else format(float(_fd["valid"]), ".1%")
        _wt = "—" if _fd.get("whole") is None else format(float(_fd["whole"]), ".1%")
        # ★ F254：把这两个覆盖率缓存给闸门线程（F254 切图判据与状态栏必须同源）
        # ★ F256：**缓存必须按"本段归属图"算**，不能直接抄上面这行 UI 口径的数。
        #   地图页可见时这里每帧都会跑，若照抄 UI 那张图（老板下拉停在 xysg）的数，
        #   就会把 fls 段刚刷新的真值又覆盖回 xysg 的 70.0% —— 同一个 bug 换个入口复发。
        #   状态栏文字仍用 UI 那张图（老板看到的必须是当前下拉图的数），两者分开。
        try:
            _cgreg = getattr(self, "_cur_reg", None)
            _cgsrc = self._cov_src_for(_cgreg) if _cgreg else src
            if _cgsrc is None:
                _cgsrc = src
            _fd2 = _cgsrc.fraction_detail()
            self._cov_live = {"valid": _fd2.get("valid"), "whole": _fd2.get("whole"),
                              "reg": str(getattr(_cgsrc, "region", "") or ""),
                              "ts": time.time()}
            self._cov_live_write()  # F350-B：状态栏这一帧的口径同步落盘给 fly_sweep
        except Exception:
            pass
        # ★ F281（2026-12-14 老板「B：红线内−禁飞」）：两个主口径都换成「红线内」，
        #   把红线外那 60% 永远飞不到的地形从分母里彻底摘掉，否则覆盖率永远虚低、
        #   cov_goal 永远够不着（xysg 天花板 69.4% / fls 63.8%）。
        #   老口径（F259 整图−禁飞 / F231 整图）保留在 fraction_detail() 的
        #   valid_nofly / whole_nofly / valid_raw / whole_raw 里做对照，不进状态栏。
        _pc_txt = "覆盖 %s 红线内｜整图 %s 红线内" % (_vt, _wt)
        # ★F282（2026-12-14 老板「当前地图上的传送门是否全被扫图覆盖？—— 这是判断，不是切图条件」）：
        #   状态栏顺手报「门 9/12」。它只是让人一眼看出「还有成片区域没去过」，
        #   切图判据仍然是上面那个红线内覆盖率，两者互不影响。
        #   判不出（本场没跑过扫荡 / 落盘文件过期）就整段不出现，不给状态栏加噪。
        try:
            _gc_br = self._gate_cover_txt(getattr(self, "_cur_reg", None) or "", brief=True)
        except Exception:
            _gc_br = ""
        if _gc_br:
            _pc_txt += "｜" + _gc_br
        # ★F334（2026-12-18 老板「门覆盖不动，BOSS/幻兽点单列」）：
        #   紧挨着「门 9/12」单列一段「BOSS 2/4」——分母是该图实际可传送 BOSS/幻兽点数
        #   （fls 4、xysg 5），**绝不并进 12 门分母**（并了就是历史 F287 明令禁止的 N/16）。
        #   判不出（没跑过扫荡 / 落盘过期）整段不出现，状态栏不会多一个空竖线。
        try:
            _bc_br = self._boss_cover_txt(getattr(self, "_cur_reg", None) or "", brief=True)
        except Exception:
            _bc_br = ""
        if _bc_br:
            _pc_txt += "｜" + _bc_br
        # ★ F238（2026-12-10 老板「第二章地图把 boss 点画成闪光星彩图标」）：
        #   星彩落点落在 boss/POI 保护圈里的一律不画（见 embed_map.POI_GUARD_*），
        #   这里把「避开了几个」显式报出来，老板才能区分「没识别到星彩」和
        #   「识别到了但压在 boss 上、故意没画」。只 >0 时才追加，避免常态加长工具栏。
        #   注意：不加到 map_lbl（那是 wraplength=560 的两行文本，加字会折出第三行被截）。
        try:
            _pb_sp = int(st.get("poi_block", 0) or 0)
        except Exception:
            _pb_sp = 0
        if _pb_sp > 0:
            _pc_txt += "｜避 boss %d" % _pb_sp
        # ★ F271（2026-12-13 老板「1477,3142 那个闪光点是错的，修复它」）：
        #   现场探测点如果站位离最近「闪光调查点」超过 SPARKLE_LIVE_GAP_M，一律不出点，
        #   这里把「弃了几个」显式报出来 —— 老板才能区分「没识别到」和
        #   「识别到了但这条定位不可信、故意没画」。
        try:
            _dr_sp = int(st.get("live_drop", 0) or 0)
        except Exception:
            _dr_sp = 0
        if _dr_sp > 0:
            _pc_txt += "｜弃定位 %d" % _dr_sp
        if _pc_txt != getattr(self, "_map_pct_txt", None):
            self._map_pct_txt = _pc_txt
            self.map_pct.configure(text=_pc_txt)
        # ★ F232：本轮被 04:00 日界挡掉、没画上去的历史星彩点数（老板看不到图标时一眼能定性）
        try:
            import embed_map as _em2
            _old_sp = int(_em2.sparkle_old_count())
        except Exception:
            _old_sp = 0
        # ★ F235（2026-12-10 老板「识别到的星彩到底标记上没有」）：落标了、但因为视口/缩放
        #   装不下而**没画到画布上**的点数。原来界面上完全没有这个数，老板只能看到"没图标"，
        #   无法区分「没识别到」和「识别到了但在视野外」——实测 fls 今日落标 3 点，
        #   cover 全图视图里 (5342,784) 这个点屏幕 y=-46 直接出界。
        try:
            _out_sp = max(0, int(st.get("total", 0) or 0) - int(info.get("shown", 0) or 0))
        except Exception:
            _out_sp = 0
        tps = info.get("teleports") or []
        prow = info.get("player") or {}
        if player and prow.get("in_view"):
            ptxt = "玩家 %.0f,%.0f（%s）" % (player[0], player[1], player[3] or "视觉")
        elif player:
            ptxt = "玩家 %.0f,%.0f 在视野外（点「雷达」回中）" % (player[0], player[1])
        else:
            ptxt = "玩家 未定位"
        fresh = st.get("fresh") or ""
        if fresh == "stale":
            ftxt = "闪光数据偏旧（最后 %s）" % (st.get("last_t") or "—")
        elif fresh == "live":
            ftxt = "闪光实时"
        else:
            ftxt = "闪光 %s" % (st.get("last_t") or "—")
        # 视角口径：雷达=跟随玩家的放大镜，别再叫"铺满"（铺满=把整张方图塞进画布）
        if getattr(self, "map_follow", True):
            vtxt = "雷达视角"
        else:
            vtxt = "全图" if getattr(self, "map_mode", "cover") == "contain" else "铺满"
        live_hits = getattr(self, "_live_hits", 0)
        # ★ 2026-12-09 修（地图"很卡"根因）：map_lbl/map_loc 是 wraplength=560 的
        #   自动折行 Label，且和 canvas 一起 pack。文本一长就多折一行 → Label 变高
        #   → canvas 被压矮 → 触发 <Configure> → _map_schedule() → 又重画又改文本，
        #   形成 30ms 级的重绘自激（实测画布高度 693↔642 反复跳）。
        #   两道闸：① 文本只在变化时才 configure；② 文本限长，保证固定 2 行不换行数。
        _lbl_txt = ("%s　%s ×%.2f　%s　%s\n"
                    "星彩可见 %d 点（画成 %d 簇，图外 %d，新 %d，现探 %d）　传送点 %d 个（标名 %d）　隐藏 %d（日界 %d）　状态日 %s　%s" %
                    (self._region_label(), vtxt,
                     float(zoom), "雷达锁定玩家" if getattr(self, "map_follow", True) else "手动视角",
                     ptxt,
                     st.get("total", 0), len(info["clusters"]), _out_sp,
                     st.get("today", 0), live_hits,
                     len(tps), info.get("tp_labels", 0),
                     st.get("hidden", 0), _old_sp, st.get("day") or "—", ftxt))
        if _lbl_txt != getattr(self, "_lbl_txt", None):
            self._lbl_txt = _lbl_txt
            self.map_lbl.configure(text=_lbl_txt, foreground="#0a4d8c")
        # 定位/朝向：开后台线程算，绝不阻塞贴图
        self._loc_refresh()
        # 首帧画布常比定型后更宽（左栏文字换行前），按旧宽度算的 zoom 会让图溢出被裁。
        # 这里发现尺寸变了就再画一次，收敛到真实画布尺寸。
        # ★ 2026-12-09：加 ±3px 容差，避免 1px 抖动又喂出一次重绘。
        try:
            self.root.update_idletasks()
        except Exception:
            pass
        if (abs(cv.winfo_width() - w) > 3 or abs(cv.winfo_height() - h) > 3):
            self._map_schedule()
        self._map_probe(info)

    # ---- 定位状态：后台线程刷新，避免打开地图页被 1s 级视觉定位卡住 ----
    def _loc_refresh(self):
        th = getattr(self, "_loc_th", None)
        # ★ F396（2026-12-23 老板「游戏窗口不存在就暂停采样和定位」）：
        #   游戏窗口不存在时整段暂停地图定位 —— 既不新起定位线程，也不抓帧。
        #   原来窗口关掉后这里照样每 LOC_TICK_MS(1s) 起一个线程：read_local_follow
        #   自己抓帧抓不到 → 退 temp/live_pos.json(20s TTL) → 再退 20s 短期缓存，
        #   每次都白跑一遍 EnumWindows/取锁/PrintWindow 失败路径。老板要的就是
        #   「窗口不在就别动」，所以这里直接 return（定时开启游戏/一键扫荡不受影响，
        #   它们在 _auto_tick，走的是另一条路）。窗口一回来，下一拍立刻恢复定位。
        #   状态变化日志统一由 _game_win_gate 打一条，这里不重复刷屏。
        if not self._game_win_gate():
            return
        if th is not None and th.is_alive():
            # ★ F275：卡死判定。正常一轮定位（抓帧+模板匹配）≤3s，超过 LOC_TH_STALE_S
            #   还 alive 就认为它卡在抓帧锁或 PrintWindow 里了 —— 丢弃重开，绝不让它
            #   一直挡住后续刷新。旧线程是 daemon，即使最终醒来也只会自己结束：
            #   它不写 self._loc_th（下面重新赋值），也不阻塞新线程取帧（wgrab 锁已带超时）。
            age = time.time() - getattr(self, "_loc_th_started", 0.0)
            if age < LOC_TH_STALE_S:
                return
            try:
                self._w("# 定位线程已存活 %.0fs（>%.0fs 上限），判卡死并重开" % (age, LOC_TH_STALE_S))
            except Exception:
                pass
            self._loc_th = None
        now = time.time()
        if now - getattr(self, "_loc_started", 0.0) < LOC_TICK_MS / 1000.0:
            return
        self._loc_started = now

        def work():
            pos = None
            hint = None
            txt = ""
            try:
                import locate_source
                # ★ 内置定位：只有助手自有视觉一条路（不再探测任何外部 map 进程/端口）
                # ★ F193（老板「不管 UI 助手运行没有」）：read_local_follow = 自己抓帧
                #   → 抓不到（游戏窗口被遮/没开游戏）就退 temp/live_pos.json 里别的进程
                #   刚写的实时位置（20s 内有效），再退本进程短期缓存。三条路都空才判失败。
                # ★ F280（2026-12-14 老板「UI 地图只有一个指针，就不会动了」）：
                #   画面签名连续 STILL_S 秒一字节不差 = 抓帧源在反复给同一张旧图
                #   （现场就是 PrintWindow 对后台的 GPU 直绘窗口持续返回旧内容）。
                #   Tracker 在死图上每拍都收敛到同一个点，界面画出来就是钉死的指针。
                #   这里轮换一次抓帧后端，下一拍重新看真实画面。
                try:
                    import wgrab
                    _still, _still_s = wgrab.still_state()
                    if _still:
                        _nm = wgrab.rotate_mode()
                        self._w("# 抓帧画面 %.0fs 无变化，判抓帧源钉死，抓帧后端轮换为 %s"
                                % (_still_s, _nm))
                except Exception:
                    pass
                # ★ F297（2026-12-16 老板「一件扫荡卡死」）：主扫图在跑时雷达线程必须让出
                #   PrintWindow。实测 UI 雷达每秒 read_local_follow(loose=True) 自己抓帧，
                #   与 fly_sweep 主进程 + 闪光线程并发打同一个 hwnd，PrintWindow 稳定返回
                #   ret=0（空帧），主扫图 100% CAPTURE_FAIL、传送按钮全点不到。
                #   无竞争者的独立进程对同一窗口 10/10 成功，故非抓帧实现本身的问题。
                #   口径沿用 L2188：_fly_scan_running 是 powershell 查询（~0.5s），30s 查一次。
                _sc = getattr(self, "_scan_chk_cache", None)
                if _sc is None or time.time() - _sc[0] > 30:
                    _sc = [time.time(), self._fly_scan_running()]
                    self._scan_chk_cache = _sc
                _main_running = bool(_sc[1])
                # ★ F301（2026-12-16 老板「1，索引，实行D方案，测试下」）：撤掉 F297/F299
                #   的"让位"分支。F297 让位的根因 —— UI 雷达线程与 fly_sweep 主链、
                #   闪光线程并发抢同一个 hwnd 的 PrintWindow 导致空帧风暴 —— 已由
                #   wgrab 的跨进程命名互斥（MUTEX_NAME）解决：三方现在**排队**，不必再让位。
                #   于是 UI 恢复自己抓帧，人物点恢复真实时，不再靠 live_pos 的 20s TTL 续命；
                #   read_local_follow(prefer_live=True) 内部仍先吃主链 2s 内的新鲜坐标
                #   （FRESH_LIVE_S=2.0），过期才自抓帧 —— 既实时又不重复劳动。
                try:
                    # F276：界面跟随走 loose 通道 —— 多纹理区（弗利斯城邦大面积贴图/雪地）
                    # 全局票 margin 常常只有 0.01~0.02，严格门限下永远"待出坐标"，
                    # 界面就只剩一个指针定在原地。loose 允许这类高分低 margin 票入池，
                    # 连读两帧位置一致 / 三样本同峰才认，并带 low_conf 标记。
                    pos = locate_source.read_local_follow(loose=True)
                except Exception:
                    pos = None
                if pos:
                    if _main_running:
                        pos["ui_note"] = "主扫图在跑·自抓帧排队(F301)"
                else:
                    # 兜底（F299 保留，但降为兜底）：真抓不到（窗口被遮/最小化/等锁超时）
                    # 才退回主链写进 temp/live_pos.json 的实时位置，绝不因为一次抓帧失败
                    # 就把人物点抹掉。
                    try:
                        pos = locate_source.read_live(max_age=LOC_UI_CACHE_S)
                    except Exception:
                        pos = None
                    if pos:
                        pos["ui_note"] = "自抓帧未得·退回主链实时位置"
                if not pos:      # 节流窗口内拿不到新结果时，用上次成功的缓存
                    # F188（老板 A 项）：缓存只在保鲜期内算"当前所在图"；更老的位置不能
                    # 拿来锁图，否则山谷里飞了半天界面还停在城邦（旧缓存坐标导致的假象）。
                    # ★ F277（2026-12-14）：60s → LOC_UI_CACHE_S(20s)，与 locate_source
                    #   的 LIVE_POS_TTL 对齐。60s 太长：定位已断流时界面仍拿一分钟前的
                    #   坐标画点，指针看着"定住不动"，老板根本分不清是没走还是没定位。
                    try:
                        _old, _age = locate_source.last_local_ok()
                    except Exception:
                        _old, _age = None, None
                    if _old and _age is not None and _age <= LOC_UI_CACHE_S:
                        pos = dict(_old)
                        pos["age"] = _age
                txt = locate_source.status_text()
                if pos:
                    # ★ 2026-12-09 修：状态文字生成失败，绝不能连累已经拿到的坐标。
                    try:
                        txt += "　" + locate_source.describe(pos)
                    except Exception as _de:
                        txt += "　（定位文案异常 %s）" % type(_de).__name__
                    # ★ F299：主扫图在跑时坐标来自 live_pos.json，状态栏标出来源，
                    #   别让"读来的实时位置"和"UI 自己定位的结果"混成一个长相。
                    if pos.get("ui_note"):
                        txt += "　%s" % pos["ui_note"]
                    # describe 里有 heading 就会自己带朝向，这里只补"判不出"的情况
                    if pos.get("heading") is None:
                        txt += "　朝向 未判出"
                else:
                    # F188（老板 A 项）：出不了坐标时不许界面"静默停在旧图"。
                    # 取一条**区域级**兜底判据（飞行任务区域真值 > 小地图连续投票），
                    # 它只决定看哪张图，绝不冒充坐标；拿不到就明说图未确认。
                    try:
                        hint = locate_source.read_region_hint()
                    except Exception:
                        hint = None
                    if hint:
                        txt += "　图未确认：%s" % (hint.get("why") or "区域兜底判据")
                    else:
                        txt += "　图未确认：定位未出坐标，当前图未必正确"
                    txt += "　朝向 待出坐标后算"
            except Exception as e:
                txt = "定位模块不可用：%s" % e
                # ★ 2026-12-09 修（玩家点消失第二处）：原来这里无条件 pos=None。
                #   只要"写状态文字"这一步出了岔子（历史上正是 describe() 的 %d 炸在
                #   None 上），刚拿到的可信坐标就会被一起丢掉 → _loc_pos=None →
                #   render(player=None) → 地图上不画玩家点。坐标与文案必须解耦。
                if not (pos and pos.get("x") is not None and pos.get("y") is not None):
                    pos = None
                hint = None
            # 2026-12-08 老板「地图没玩家位置 / 要实时雷达」：把坐标留给 _loc_apply
            # 去挪地图中心，原来这里只活一个 txt，地图永远不动。
            try:
                if pos and pos.get("x") is not None and pos.get("y") is not None:
                    self._loc_pos = (float(pos["x"]), float(pos["y"]),
                                     pos.get("heading"), str(pos.get("source") or ""),
                                     str(pos.get("map_name") or ""),
                                     str(pos.get("region") or ""))
                else:
                    self._loc_pos = None      # 位置过期就清掉，别让旧坐标继续锁图
            except Exception:
                pass
            # ★ F309（2026-12-17）：指针「值恒死」自愈 —— 恢复 3 点前那种每拍真算的行为。
            #   病灶：live_pos 的 ts 一直在刷，但 x/y/heading/score 逐位不变；UI loose 通道
            #   把上次锁定值原样回吐，2s 内又被 read_local_follow 当「新鲜坐标」读回 → 自己吃自己。
            #   F280 只认抓帧签名，而三拍里两拍不抓帧（只读 fresh live），判不出停滞。
            #   对策：按「四元组逐位相同」连续计数，满 LOC_STALL_N 拍就 reset_tracker 强制重搜。
            #         只动 Tracker，不轮换抓帧源、不动坐标计算内核。
            #   ★ 04:25 首版教训：阈值 3 拍 + rotate_mode 会把「人物静止」误判成恒死，
            #     且换抓帧源让坐标出现 380px 级跳变 —— 故收敛为 6 拍、去掉轮换。
            try:
                if pos and pos.get("x") is not None and pos.get("y") is not None:
                    _k = (round(float(pos["x"]), 3), round(float(pos["y"]), 3),
                          None if pos.get("heading") is None else round(float(pos["heading"]), 3),
                          None if pos.get("score") is None else round(float(pos["score"]), 4))
                else:
                    _k = None
            except Exception:
                _k = None
            if _k is None:
                self._loc_dead_key, self._loc_dead_n = None, 0
            elif _k == getattr(self, "_loc_dead_key", None):
                self._loc_dead_n = getattr(self, "_loc_dead_n", 0) + 1
            else:
                self._loc_dead_key, self._loc_dead_n = _k, 0
            if self._loc_dead_n >= LOC_STALL_N:
                self._loc_dead_n = 0
                self._loc_dead_key = None
                _hits = ["仅记录(LOC_STALL_AUTO=False)"]
                # ★ F364（2026-12-21 老板「从 fls 地图传送到 xysg 后，定位不会跟着」）：
                #   不恢复「一恒死就自动重置」——04:25 实测那会把人物静止误判成恒死、引发
                #   380px 级坐标跳变。改成**事件驱动**：只有「坐标恒死 且 本拍报的区与锁存区
                #   互相矛盾」才重置一次。跨图传送后锚点还锚在旧图，local 追踪就会一直回吐
                #   旧图高分假坐标（score 0.94、朝向在变、坐标 1.5h 不动），这条矛盾就是铁证。
                if not LOC_STALL_AUTO:
                    _lk, _lksrc = None, ""
                    try:
                        import zone_lock as _ZLc
                        _lk = _ZLc.zone()
                        _lksrc = "fresh"
                        # ★ F366（2026-12-21 22:20 老板「现在无法实时定位」）：
                        #   F364 的矛盾判定只调 zone()（fresh_only=True），而它 TTL 一过就返回
                        #   None —— None 不落在 ("xysg","fls") 里，整条判据直接短路，于是
                        #   「报 xysg / 锁 fls」这种最典型的错锚永远判不出来。
                        #   2026-12-21 22:12 现场：zone_lock ts=21:14:42（ttl=900 已过期），
                        #   live_pos 死报 xysg 高分假点 3564/6000 连续 40 分钟一字不动，
                        #   ui_locate.log 全是「仅记录」，一次重置都没触发；手动
                        #   reset_tracker() 后同一画面立刻算出真值 3038/3408(fls)。
                        #   故 fresh 拿不到时回退「过期锁」继续判，仍保持事件驱动，
                        #   LOC_STALL_AUTO 不动、判据阈值不动。
                        if _lk not in ("xysg", "fls"):
                            _lk2 = _ZLc.zone(fresh_only=False)
                            if _lk2 in ("xysg", "fls"):
                                _lk, _lksrc = _lk2, "stale"
                    except Exception:
                        _lk, _lksrc = None, ""
                    _pr = str((pos or {}).get("region") or "")
                    if (_lk in ("xysg", "fls")) and (_pr in ("xysg", "fls")) and _pr != _lk:
                        # F366 冷却：过期锁参与判定后，若老板其实已经换了图而锁还没更新，
                        # 每 6 拍就重置一次会让定位一直在"全局搜索"（2.9s/次）慢跑。
                        # 过期锁通道加 120s 冷却；新鲜锁通道是硬证据，不加限制。
                        _nowts = time.time()
                        if _lksrc == "stale" and (_nowts - getattr(self, "_loc_f366_ts", 0.0)) < 120.0:
                            _hits.append("锚点错死(报%s/锁%s过期锁)→冷却中不重置"
                                         % (_pr, _lk))
                        else:
                            try:
                                import mapcore_locate as _MC
                                _MC.reset_tracker()
                                self._loc_f366_ts = _nowts
                                _hits.append("锚点错死(报%s/锁%s%s)→Tracker重置"
                                             % (_pr, _lk,
                                                "/过期锁" if _lksrc == "stale" else ""))
                            except Exception as _e:
                                _hits.append("Tracker重置失败(%s)" % _e)
                if LOC_STALL_AUTO:
                    _hits = []
                    try:
                        import mapcore_locate as _MC
                        _MC.reset_tracker()
                        _hits.append("Tracker重置")
                    except Exception as _e:
                        _hits.append("Tracker重置失败(%s)" % _e)
                # ★ 不轮换抓帧后端：04:25 实测 rotate_mode 会换到不同抓帧源，
                #   画面尺寸/内容跟着变，坐标出现 380px 级跳变 —— 只重置 Tracker 就够。
                _msg = ("[%s] 坐标连续 %d 拍逐位不变→判值恒死→%s | x=%s y=%s head=%s score=%s"
                        % (time.strftime("%H:%M:%S"), LOC_STALL_N, "+".join(_hits),
                           _k[0], _k[1], _k[2], _k[3]))
                try:
                    self.root.after(0, lambda m=_msg: self._w("# " + m))
                except Exception:
                    pass
                try:
                    _lp = os.path.join(FLY_DIR, "temp", "ui_locate.log")
                    _d = os.path.dirname(_lp)
                    if not os.path.isdir(_d):
                        os.makedirs(_d, exist_ok=True)
                    with open(_lp, "a", encoding="utf-8") as _f:
                        _f.write(_msg + "\n")
                except Exception:
                    pass
            self._loc_hint = hint
            # ★ 2026-12-09：状态行固定 2 行（height=2），超长就别硬塞——只留前 160 字，
            #   完整诊断仍然在日志/DEV_NOTES 里可查。否则长诊断串会反复触发 Label 重排。
            self._loc_txt = txt if len(txt) <= 160 else (txt[:158] + "…")
            try:
                self.root.after(0, self._loc_apply)
            except Exception:
                pass

        th = threading.Thread(target=work, daemon=True)
        self._loc_th = th
        self._loc_th_started = time.time()      # F275：记录启动时刻，供上面的卡死判定
        th.start()

    def _loc_apply(self):
        # ★ 2026-12-09：只在文字真的变了才 configure，避免每秒一次无谓的 Label 重排。
        _t = self._loc_txt
        if _t != getattr(self, "_loc_shown", None):
            self._loc_shown = _t
            try:
                self.map_loc.configure(text=_t)
            except Exception:
                pass
        pos = getattr(self, "_loc_pos", None)
        hint = getattr(self, "_loc_hint", None)
        # ① 锁图：玩家在哪张图，地图就切到哪张（老板第 1 问，不再让玩家自己选）
        #   强判据 = 真有坐标；弱判据 = F188 区域兜底（只切图，界面明说"图未确认"）
        reg, weak, src = None, False, ""
        if pos:
            reg = self._region_from_pos(pos)
        if not reg and hint:
            _hr = str(hint.get("region") or "")
            if _hr in ("xysg", "fls"):
                reg, weak, src = _hr, True, str(hint.get("src") or "")
        # ★ F285（2026-12-15）：扫荡任务运行中，定位报的图和任务区冲突时不切画布。
        #   事故：fls 扫荡期间定位把坐标判成 xysg（两张大地图坐标系完全重叠），
        #   画布就跳到第一张图 —— 老板看到的「UI 地图奇怪跳转」。
        #   这里只拦「切画布」这一个动作，定位数值一律不动（绝不动定位内核）。
        if reg:
            _task = self._task_region_live()
            if _task and reg != _task:
                try:
                    self.map_lbl.configure(
                        text="⚠ 定位报 %s，任务在 %s → 画布不切（防跨图误跳）"
                             % (reg, _task))
                except Exception:
                    pass
                reg = None
        if reg and reg != self.region.get():
            try:
                self.region.set(reg)          # trace → _map_sync_region 重载地图源
                if weak:
                    self.map_lbl.configure(
                        text="图未确认（定位未出坐标）→ 按%s切到 %s"
                             % ("飞行任务区域" if src == "run" else "小地图连续投票",
                                self._region_label()))
                else:
                    self.map_lbl.configure(text="按玩家所在位置自动切到 %s" % self._region_label())
            except Exception:
                pass
        # ② 实时雷达：中心跟玩家走（overlay 的做法），只在真动了才重画
        if pos and getattr(self, "map_follow", True):
            dx = abs(float(pos[0]) - float(self.map_center[0]))
            dy = abs(float(pos[1]) - float(self.map_center[1]))
            if dx > 1.0 or dy > 1.0:
                self.map_center = [float(pos[0]), float(pos[1])]
                self._map_schedule()
        # 定位是后台算的，算完再写一次探针，否则探针永远停在"准备中"
        try:
            self._map_probe({})
        except Exception:
            pass

    @staticmethod
    def _task_region_live():
        """★ F285（2026-12-15）：当前扫荡任务区域（读 temp/run_region.json 真值）。

        只做「任务在扫哪张图」的判定用，没活任务（停止/过期）时返回 ""，
        调用方据此放行原来的自动锁图行为，不影响手动看图。
        """
        try:
            r = _LS.run_region()
            if not r:
                return ""
            return str((r or {}).get("region") or "")
        except Exception:
            return ""

    @staticmethod
    def _region_from_pos(pos):
        """从定位结果反推 region（老板第 1 问：地图读玩家锁的图，不由自己选）。

        pos 结构固定 (x, y, heading, source, map_name, region)：
        - AP 链路直接给 region=xysg/fls，优先用；
        - 本地视觉链路 region=None，但 map_name 是"新芽山谷/弗利斯城邦/夏露露村"，按名字翻；
        - 夏露露村是 2048 独立小图，不参与 8192 大地图切换，返回 None 保持原图。
        """
        reg = str(pos[5] or "") if len(pos) > 5 else ""
        name = str(pos[4] or "") if len(pos) > 4 else ""
        if reg in ("xysg", "fls"):
            return reg
        if "新芽" in name:
            return "xysg"
        if "弗利斯" in name:
            return "fls"
        return None

    def _wgrab_digest(self):
        """★ F310：抓帧通道摘要（只读、绝不抛）。

        为什么放进探针：老板要的是"一张图三个进程共用"，光看代码不算证据 ——
        `share_hit`/`bus_hit` 涨、`frame_bus.seq` 涨，才说明真吃到了别人抓的帧。
        """
        try:
            if FLY_DIR not in sys.path:
                sys.path.insert(0, FLY_DIR)
            import wgrab as _wg
            d = _wg.stats() or {}
            lk = d.get("lock") or {}
            return {
                "share_hit": d.get("share_hit"),
                "bus_hit": d.get("bus_hit"),
                "publish": d.get("publish"),
                "grab_ok": d.get("grab_ok"),
                "capture_fail": d.get("capture_fail"),
                "cross_proc": lk.get("cross_proc"),
                "frame_bus": d.get("frame_bus"),
            }
        except Exception as e:
            return {"error": "%s: %s" % (type(e).__name__, e)}

    def _map_probe(self, info):
        """自检探针：设了 MARVIS_UI_PROBE=<json路径> 时，把画布真实屏幕坐标写盘。

        目的：老板说「看不到紫色闪光UI」时，不能只靠截图猜 —— 这里给出 Canvas 的
        屏幕绝对位置和每个簇/传送点的屏幕坐标，外部就能精确点过去验证。
        """
        path = os.environ.get("MARVIS_UI_PROBE")
        if not path:
            return
        try:
            cv = self.map_canvas
            self.root.update_idletasks()
            data = {
                "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                "tab": self.nb.tab(self.nb.select(), "text").strip(),
                "canvas": {"x": cv.winfo_rootx(), "y": cv.winfo_rooty(),
                           "w": cv.winfo_width(), "h": cv.winfo_height()},
                "zoom": self._map_eff_zoom,
                "region": self.region.get(),
                "pct": self.map_pct.cget("text"),
                "status": self.map_lbl.cget("text"),
                "loc": (self.map_loc.cget("text") if getattr(self, "map_loc", None) else ""),
                "follow": bool(getattr(self, "map_follow", True)),
                # ★ F239：心跳自证字段——外部据此判断"多久没重绘过 / 上次重绘失败于何时"。
                #   静止场景下画面像素本来就不变，只能靠这两个时间戳证明刷环节拍没停。
                "draw_age": round(time.time() - float(
                    getattr(self, "_map_last_draw_ts", 0.0) or 0.0), 2),
                "fail_age": (round(time.time() - float(self._map_fail_ts), 2)
                             if float(getattr(self, "_map_fail_ts", 0.0) or 0.0) > 0 else None),
                "sparkle_error": bool(info.get("sparkle_error")),
                "live": {
                    "alive": bool(getattr(self, "_live_th", None) and self._live_th.is_alive()),
                    "hits": int(getattr(self, "_live_hits", 0)),
                    "beat_age": (round(time.time() - self._live_beat[0], 1)
                                 if getattr(self, "_live_beat", None) else None),
                    "last_dets": (self._live_beat[1] if getattr(self, "_live_beat", None) else None),
                    # ★ F310：本帧来源 share=吃共享帧 / self=自己抓；计数便于证明三合一真的生效
                    "src": str(getattr(self, "_live_src", "") or ""),
                    "src_n": dict(getattr(self, "_live_src_n", {}) or {}),
                    "wgrab": self._wgrab_digest(),
                },
                "clusters": [{"x": c["x"], "y": c["y"], "n": c["n"]}
                             for c in (info.get("clusters") or [])],
                "teleports": [{"name": n, "x": x, "y": y}
                              for n, x, y in (info.get("teleports") or [])],
                "tabs": self._probe_tabs(),
            }
            with open(path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
        except Exception:
            pass

    def _probe_tabs(self):
        """探针用：返回每个页签标签中心的屏幕坐标。"""
        out = []
        try:
            self.nb.update_idletasks()
            nx, ny = self.nb.winfo_rootx(), self.nb.winfo_rooty()
            for t in self.nb.tabs():
                b = self.nb.bbox(t)
                if not b:
                    continue
                out.append({"text": self.nb.tab(t, "text").strip(),
                            "x": nx + b[0] + b[2] // 2, "y": ny + b[1] + b[3] // 2})
        except Exception:
            pass
        return out

    # ---- 交互：拖动 / 缩放 / 点闪光 ----
    def _map_press(self, ev):
        self._map_drag = (ev.x, ev.y, list(self.map_center))

    def _map_motion(self, ev):
        if not self._map_drag:
            return
        x0, y0, c0 = self._map_drag
        if abs(ev.x - x0) <= 3 and abs(ev.y - y0) <= 3:
            return                      # 还没真的拖，别把雷达锁解掉
        if getattr(self, "map_follow", True):
            # 手动拖动 = 暂时脱离雷达（和 overlay 一样：一动视角就不再锁玩家）
            self._map_toggle_follow(False)
            self._map_drag = (ev.x, ev.y, list(self.map_center))
            return
        z = self._map_eff_zoom or 0.1
        self.map_center = [c0[0] - (ev.x - x0) / z, c0[1] - (ev.y - y0) / z]
        self._map_schedule()

    def _map_release(self, ev):
        d = self._map_drag
        self._map_drag = None
        if d and abs(ev.x - d[0]) <= 4 and abs(ev.y - d[1]) <= 4:
            self._map_click(ev)

    def _map_wheel(self, ev):
        cv = self.map_canvas
        w, h = cv.winfo_width(), cv.winfo_height()
        z = self.map_zoom if self.map_zoom else self._map_fit_zoom(w, h)
        nz = self._map_clamp_zoom(z * (1.25 if ev.delta > 0 else 1 / 1.25), w, h)
        if getattr(self, "map_follow", True):
            # 雷达模式下滚轮只改缩放半径，中心依旧是玩家（抄 overlay：不跟随鼠标点偏移）
            self.map_zoom = nz
            pos = getattr(self, "_loc_pos", None)
            if pos:
                self.map_center = [float(pos[0]), float(pos[1])]
            self._map_schedule()
            return "break"                  # F314：不再冒泡到 root 的运行页滚动
        # 屏幕位移 = 世界位移 * zoom（embed_map._geometry 里 z=zoom*factor、除以 factor 已抵消）
        wx = self.map_center[0] + (ev.x - w / 2.0) / z
        wy = self.map_center[1] + (ev.y - h / 2.0) / z
        self.map_center = [wx - (ev.x - w / 2.0) / nz,
                           wy - (ev.y - h / 2.0) / nz]
        self.map_zoom = nz
        self._map_schedule()
        return "break"                      # F314：同上，地图缩放不带动运行页滚动

    def _map_click(self, ev):
        info = self._map_info or {}
        best = None
        for c in info.get("clusters") or []:
            d = ((c["x"] - ev.x) ** 2 + (c["y"] - ev.y) ** 2) ** 0.5
            # 命中半径 22→30：图标基准 34px、大簇到 60px，太小的半径会点不到边缘
            if d <= 30 and (best is None or d < best[0]):
                best = (d, c)
        if best:
            self._map_popup_sparkle(best[1])

    def _map_popup_sparkle(self, cluster):
        """簇详情：一个图标＝100 码以内合并的一片，按钮按「整片」清。

        ★ F258（2026-12-13 老板「点已捕捉只能删 1 个，重叠的其他图标不删」）：
        列表里每一行是 100m 合并后的**代表点**，不是单条原始记录；原来按钮调
        clear_point 只 mark 一个坐标（state 一格≈65m），下一轮被合并丢弃的那条就顶上来
        当新代表，看着「删不掉」。现在改调 clear_cluster，把该片 100m 内记录一起标已捕捉。
        仍不提供全图一键清空（〇F）。
        """
        src = self._msrc
        win = tk.Toplevel(self.root)
        win.title("这簇闪光（%d 个图标点）" % cluster["n"])
        win.geometry("580x400")
        win.transient(self.root)
        px0, py0 = cluster["pts"][0][0], cluster["pts"][0][1]
        wx0, wy0 = (src.canvas_to_world(px0, py0) if src else (0, 0))
        all_n = src.sparkle_piece_count(cluster["pts"]) if src else 0
        ttk.Label(win, text="100 码以内的重复登记已合并成这 %d 个图标，背后共 %d 条记录"
                            "（世界坐标约 %.0f, %.0f）。\n"
                            "点「清掉这一片」会把该图标 100 码以内的记录一起标为已捕捉，"
                            "不再只删 1 条。" % (cluster["n"], all_n, wx0, wy0),
                  padding=(10, 8), wraplength=540, justify="left").pack(anchor="w")
        box = ttk.Frame(win, padding=(10, 0))
        box.pack(fill="both", expand=True)
        btns = []
        for i, (px, py, pid) in enumerate(cluster["pts"][:60]):
            row = ttk.Frame(box)
            row.pack(fill="x", pady=1)
            when = str(pid).replace("sparkle-", "")[:16] if pid else "—"
            wxx, wyy = (src.canvas_to_world(px, py) if src else (0, 0))
            piece_n = src.sparkle_piece_count((px, py)) if src else 1
            ttk.Label(row, text="%s  世界(%.0f, %.0f)  这一片 %d 条"
                      % (when, wxx, wyy, piece_n)).pack(side="left")
            b = ttk.Button(row, text="清掉这一片", width=12,
                           command=lambda a=px, b=py, w=win: self._map_clear_one(a, b, w))
            b.pack(side="right")
            # ★ F466（2026-12-30 老板口径）：紧挨着「清掉」放一个「看截图」，
            #   点开就是这条记录当时的确认截图 + 小地图截图（各 200×200）。
            #   放右边第一位，不挤动原来的列表宽度，也不改任何清除逻辑。
            ttk.Button(row, text="看截图", width=8,
                       command=lambda a=px, b=py, t=pid: self._map_show_shot(a, b, t)
                       ).pack(side="right", padx=(0, 4))
            btns.append((b, px, py, wxx, wyy))
        if cluster["n"] > 60:
            ttk.Label(box, text="（只列前 60 个）", foreground="#666").pack(anchor="w", pady=4)
        if cluster["n"] > 1:
            ttk.Button(win, text="清掉这一整簇（%d 个图标 / %d 条记录，只清这一簇）"
                                 % (cluster["n"], all_n),
                       command=lambda: self._map_clear_cluster(list(cluster["pts"]), win)
                       ).pack(pady=(6, 0))
        ttk.Button(win, text="关闭", command=win.destroy).pack(pady=6)
        self._popup_probe(win, btns)

    def _map_show_shot(self, px, py, pid=""):
        """★ F466（2026-12-30 老板口径）：看这个闪光标记当时的「确认截图 + 小地图截图」。

        老板原话：「175×125 这么大就差不多了，或者再大点」「和小地图截图差不多大，
        保持一致性、美观，因为位置可以由坐标和小地图互相二次确认，所以不需要整个大图」，
        所以这里只放两张 200×200 小图并排，不做整帧大图、不做点击放大。

        图按保留期过期删除（源码 3 天 / 公开版 1 天），过期、或当时的记录根本没截上图的，
        如实写「无图 / 已过期」，**不拿邻点的图充数**（匹配口径见 embed_map.live_shots_near）。

        ★ F468（2026-12-31 老板「今天截图数据还保留着，修好就应该载入今天的数据」）：
          紧挨 30m 内一条带图记录都没有时（典型就是 F467 之前「现场探测」写的那一路 tag=ui），
          再按 150m 捞一次**今天已有的留档图**显示出来，并在标题里明确标注「本条当时没存图，
          下面是邻近 xx m 的图，仅供参考」。图仍然只读、不回写账本，不伪造这条记录自己的证据。

        ★ F469（2026-12-31 老板「点开后的文字精简点，只要坐标，时间，那块传送门的区块」）：
          弹窗文字压到极简 —— 只有一行「坐标 (x, y) ｜ 时间 t」，下面是「确认截图 + 小地图」
          两张图（小地图那块就是能对着看传送门/地形的区块位）。原先的左右图说明、
          kind（小地图实标 / 3D UI 虚标候选）、src、百分位 gap、score、截图时间、
          「共 N 条可看」，以及「旧标记为什么没图 / 保留期几天」这些长文案全部删掉；
          无图时也只有一个「无留档图」。邻图分支仅保留「（邻图 xx m）」这一句极短标注。

        ★ F470（2026-12-31 老板「没写地址吗？比如在哪个传送门的区域」）：
          F469 只留了坐标和时间，区域其实没写成文字（只能靠小地图图自己认）。这里补第二行
          「区域：<最近可传送节点> xx m」——直接取 marks/nodes_<区域>.json 里最近的那个
          传送点（星脉节点 / 简易节点 / BOSS 点 / 传送点），与闪光点同一套世界坐标，
          距离换算成米。纯文案，不参与判定；节点表读不到就只显示第一行，不猜。

        ★ F471（2026-12-31 老板「区域名字你乱标呢，比如 2128.718，明明是帝纳图姆传送点区域，
          你标记到了狼嚎平原，读取索引，如果无法认清，就别标记了，反而不出问题」）：
          区域名数据源换成权威 POI 账 marks/tp_truth.json（embed_map.tps_of），不再用
          nodes_<区域>.json（xysg 那份 x/y 轴跟 fls 不一致，把帝那图姆标成狼嚎平原）。
          并且 embed_map.nearest_tp 带 250m 门限：超限或读不到直接返回 None，这里 `_zone`
          留空，弹窗只显示「坐标 ｜ 时间」一行、窗口 470x330 —— 认不清就不标。
        """
        src = self._msrc
        try:
            wxx, wyy = (src.canvas_to_world(px, py) if src else (0, 0))
        except Exception:
            wxx, wyy = (0, 0)
        t = str(pid or "").replace("sparkle-", "").strip()
        rows = []
        try:
            import embed_map as _em
            rows = _em.live_shots_near(wxx, wyy, t=t, radius_m=30.0, limit=8, fallback_m=150.0)
        except Exception as exc:
            self._ui_log("F466 找留档截图失败: %s" % exc)
            rows = []

        # ★ F470（2026-12-31 老板「点开的弹窗没写地址吗？比如在哪个传送门的区域」）：
        #   单独一行写「区域：<最近可传送节点> xx m」。节点表就是 node_plan.py 按 M 大地图
        #   传送点分区那份（marks/nodes_<区域>.json），只做文案，不参与判定、不动账本。
        _zone = ""
        try:
            import embed_map as _emz
            _rgz = str(getattr(src, "region", "") or "fls")
            _ndz = _emz.nearest_tp(wxx, wyy, region=_rgz)
            # ★ F471：nearest_tp 已带 250m 门限与权威 POI 账，返回 None 就是「认不清」，
            #   这时宁可这行字不写，也不标一个错的传送点区域。
            if _ndz and _ndz.get("name") and _ndz.get("d_m") is not None:
                _zone = "区域：%s %.0f m" % (_ndz["name"], _ndz["d_m"])
        except Exception as exc:
            self._ui_log("F470 取最近传送节点失败: %s" % exc)
            _zone = ""

        base = os.path.dirname(os.path.abspath(__file__))
        if os.path.basename(base).lower() != "fly_sweep":
            base = os.path.join(base, "fly_sweep")
        # ★ F469：弹窗不再显示保留期说明，这里也不需要 sparkle_shots.keep_days()

        def _abs(p):
            p = str(p or "")
            if not p:
                return ""
            if os.path.isabs(p):
                return p
            return os.path.join(base, p.replace("\\", "/"))

        win = tk.Toplevel(self.root)
        win.title("闪光截图 @ (%.0f, %.0f)" % (wxx, wyy))
        win.geometry("470x350" if _zone else "470x330")   # ★ F471：没有区域行就退回 F469 高度
        win.transient(self.root)
        # ★ F469（2026-12-31 老板「点开后的文字精简点，只要坐标，时间，那块传送门的区块」）：
        #   删掉全部解释性文案（左右图说明、kind/src/gap/score、「共 N 条可看」、
        #   旧标记为何没图的来龙去脉），只留一行「坐标 ｜ 时间」加两张图。
        head = ttk.Label(win, padding=(10, 8), justify="left")
        head.pack(anchor="w")
        holder = ttk.Frame(win, padding=(6, 0))
        holder.pack(fill="both", expand=True)
        bar = ttk.Frame(win, padding=(10, 6))
        bar.pack(fill="x")
        state = {"i": 0}

        def _load(path):
            try:
                from PIL import Image, ImageTk
            except Exception:
                return None
            try:
                if not path or not os.path.isfile(path):
                    return None
                im = Image.open(path)
                im.load()
                im.thumbnail((200, 200))
                return ImageTk.PhotoImage(im)
            except Exception:
                return None

        def _render():
            for w in holder.winfo_children():
                w.destroy()
            for w in bar.winfo_children():
                if getattr(w, "_f466_nav", False):
                    w.destroy()
            # ★ F468：邻图分支（本条自己没有图，退到 150m 内的当天留档图）
            # ★ F469：不管哪种分支，标题只写「坐标 ｜ 时间」，解释文案一律不写
            fb = bool(rows and rows[0].get("fb"))
            if not rows:
                head.config(text="坐标 (%.0f, %.0f) ｜ 时间 —" % (wxx, wyy)
                                 + (("\n" + _zone) if _zone else ""))
                ttk.Label(holder, foreground="#666",
                          text="无留档图").pack(anchor="w", pady=10)
                return
            r = rows[min(state["i"], len(rows) - 1)]
            phs = []
            for col, (k, cap) in enumerate((("shot", "确认截图"), ("mm_shot", "小地图"))):
                cell = ttk.Frame(holder)
                cell.grid(row=0, column=col, padx=8, pady=4)
                ttk.Label(cell, text=cap).pack()
                pth = _abs(r.get(k))
                ph = _load(pth)
                if ph is not None:
                    tk.Label(cell, image=ph, bd=1, relief="solid").pack()
                    phs.append(ph)      # 挂住引用，否则被 GC 变白框
                else:
                    tk.Label(cell, text="（无图）" if not pth else "（已过期 / 读不到）",
                             width=24, height=9, bd=1, relief="solid",
                             fg="#999").pack()
            win._f466_ph = phs
            # ★ F469：只留坐标与记录时间。邻图分支必须带一句极短距离标注，
            #   否则显示的时间不是这条记录自己的时间，会误导。
            _dm = r.get("d_m")
            _note = ""
            if r.get("fb") and isinstance(_dm, (int, float)):
                _note = "（邻图 %.0f m）" % _dm
            _head_txt = ("坐标 (%.0f, %.0f) ｜ 时间 %s%s"
                         % (wxx, wyy, r.get("t") or "—", _note))
            # ★ F470：第二行写区域（最近可传送节点 + 距离），取不到就不写
            if _zone:
                _head_txt += "\n" + _zone
            head.config(text=_head_txt)
            if len(rows) > 1:
                b = ttk.Button(bar, text="换一条（%d/%d）" % (state["i"] + 1, len(rows)),
                               command=lambda: (_next()))
                b._f466_nav = True
                b.pack(side="left")

        def _next():
            state["i"] = (state["i"] + 1) % max(1, len(rows))
            _render()

        ttk.Button(bar, text="关闭", command=win.destroy).pack(side="right")
        _render()

    def _popup_probe(self, win, btns):
        """自检探针：把弹窗每个「已捕捉，清掉」按钮的屏幕绝对坐标写盘，便于真实鼠标点击。"""
        path = os.environ.get("MARVIS_UI_PROBE")
        if not path:
            return

        def dump():
            try:
                win.update_idletasks()
                rows = []
                for b, px, py, wxx, wyy in btns:
                    rows.append({"btn": [b.winfo_rootx() + b.winfo_width() // 2,
                                         b.winfo_rooty() + b.winfo_height() // 2],
                                 "canvas": [px, py], "world": [wxx, wyy]})
                data = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"),
                        "title": win.title(),
                        "rect": [win.winfo_rootx(), win.winfo_rooty(),
                                 win.winfo_width(), win.winfo_height()],
                        "rows": rows}
                with open(path + ".popup.json", "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=1)
            except Exception:
                pass

        win.after(350, dump)

    def _map_clear_one(self, px, py, win):
        """清掉这个图标覆盖的一整片（★F258：不再只清 1 条记录）。

        px/py 是画布坐标；embed_map.clear_cluster 会把该点 MERGE_RADIUS（100m）内的
        所有原始记录（log/track/live 三源）逐条 bsm.sparkle.mark_captured —— 只 mark
        一个坐标的话，下一轮被 100m 合并丢弃的那条会顶上来，表现为「点了删不掉」。
        """
        src = self._msrc
        if src is None:
            return
        try:
            n, (wx, wy) = src.clear_cluster([(px, py)])
        except Exception as e:
            messagebox.showerror("清掉失败", "%s: %s" % (type(e).__name__, e))
            return
        try:
            win.destroy()
        except Exception:
            pass
        self._map_schedule()
        self.status.configure(
            text="已把世界(%.0f, %.0f) 这 100 码内 %d 条闪光记录全部标为已捕捉，地图上不再显示这一片"
                 % (wx, wy, n))

    def _map_clear_cluster(self, pts, win):
        """清掉这一整簇（该簇所有图标点各自 100m 内的记录），不做全图清空（〇F）。"""
        src = self._msrc
        if src is None:
            return
        try:
            n, (wx, wy) = src.clear_cluster(list(pts))
        except Exception as e:
            messagebox.showerror("清掉失败", "%s: %s" % (type(e).__name__, e))
            return
        try:
            win.destroy()
        except Exception:
            pass
        self._map_schedule()
        self.status.configure(
            text="已清掉世界(%.0f, %.0f) 附近这一整簇：%d 个图标点、共 %d 条记录" % (wx, wy, len(pts), n))

    # ================= 页签3：功能台账 =================
    def _build_tab_feat(self):
        tab = ttk.Frame(self.nb, padding=6)
        self.nb.add(tab, text="  功能台账  ")
        top = ttk.Frame(tab)
        top.pack(fill="x", pady=(0, 4))
        ttk.Label(top, text="状态：").pack(side="left")
        self.f_status = tk.StringVar(value="全部")
        cb = ttk.Combobox(top, textvariable=self.f_status, width=8, state="readonly",
                          values=["全部", "生效", "作废", "被取代"])
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda e: self.fill_feat())
        ttk.Label(top, text="   关键词：").pack(side="left")
        self.f_kw = tk.StringVar()
        ent = ttk.Entry(top, textvariable=self.f_kw, width=28)
        ent.pack(side="left")
        ent.bind("<KeyRelease>", lambda e: self.fill_feat())
        ttk.Label(top, text="（功能名 / 编号 / 说明 即时过滤）",
                  foreground="#666").pack(side="left", padx=6)

        cols = ("id", "name", "status", "section", "intro", "note")
        self.tv_feat = ttk.Treeview(tab, columns=cols, show="headings", selectmode="browse")
        for c, w, t in (("id", 54, "编号"), ("name", 320, "功能"), ("status", 60, "状态"),
                        ("section", 130, "分段"), ("intro", 110, "引入"), ("note", 400, "说明")):
            self.tv_feat.heading(c, text=t)
            self.tv_feat.column(c, width=w, anchor="w")
        sb = ttk.Scrollbar(tab, orient="vertical", command=self.tv_feat.yview)
        self.tv_feat.configure(yscrollcommand=sb.set)
        self.tv_feat.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tv_feat.tag_configure("ok", foreground="#0a6b2d")
        self.tv_feat.tag_configure("dead", foreground="#8a8a8a")
        self.fill_feat()

    def fill_feat(self):
        self.tv_feat.delete(*self.tv_feat.get_children())
        st = self.f_status.get()
        kw = self.f_kw.get().strip().lower()
        for r in parse_features():
            if st != "全部" and r["status"] != st:
                continue
            if kw and kw not in (r["id"] + r["name"] + r["note"]).lower():
                continue
            self.tv_feat.insert("", "end",
                                values=(r["id"], r["name"], r["status"],
                                        r["section"], r["intro"], r["note"]),
                                tags=("ok" if r["status"] == "生效" else "dead",))

    # ================= 页签4：脚本分区 =================
    def _build_tab_scripts(self):
        tab = ttk.Frame(self.nb, padding=6)
        self.nb.add(tab, text="  脚本分区  ")
        ttk.Label(tab, text="左列＝常驻工具；右列＝一次性 / 已归档（一次性脚本单独列开，"
                            "双击可在资源管理器定位）",
                  foreground="#555").pack(anchor="w", pady=(0, 4))
        pw = ttk.PanedWindow(tab, orient="horizontal")
        pw.pack(fill="both", expand=True)
        keep = ttk.Frame(pw)
        once = ttk.Frame(pw)
        pw.add(keep, weight=3)
        pw.add(once, weight=2)
        self.tv_keep = self._make_tree(keep, "常驻 / 工具（保留）")
        self.tv_once = self._make_tree(once, "一次性 / 已归档（单独列）")
        for r in self.pdata.get("scripts", []):
            v = r.get("verdict", "")
            vals = (r.get("file", ""), r.get("kind", ""), v, r.get("note", ""))
            if v == "保留":
                self.tv_keep.insert("", "end", values=vals)
            else:
                tag = {"删除": "del", "已归档": "arch", "待定": "pend"}.get(v, "arch")
                self.tv_once.insert("", "end", values=vals, tags=(tag,))
        self.tv_once.tag_configure("del", foreground="#a00000")
        self.tv_once.tag_configure("arch", foreground="#7a5a00")
        self.tv_once.tag_configure("pend", foreground="#00457a")
        for tv in (self.tv_keep, self.tv_once):
            tv.bind("<Double-1>", self._open_script)

    def _make_tree(self, parent, title):
        ttk.Label(parent, text=title).pack(anchor="w", padx=4, pady=(4, 2))
        f = ttk.Frame(parent)
        f.pack(fill="both", expand=True)
        tv = ttk.Treeview(f, columns=("file", "kind", "verdict", "note"),
                          show="headings", selectmode="browse")
        for c, w, t in (("file", 200, "文件"), ("kind", 74, "类别"),
                        ("verdict", 56, "判定"), ("note", 260, "说明")):
            tv.heading(c, text=t)
            tv.column(c, width=w, anchor="w")
        sb = ttk.Scrollbar(f, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        return tv

    def _open_script(self, ev):
        sel = ev.widget.selection()
        if not sel:
            return
        name = ev.widget.item(sel[0], "values")[0]
        for d in (FLY_DIR, os.path.join(FLY_DIR, "_archive_20261207"), HERE):
            path = os.path.join(d, name)
            if os.path.exists(path):
                try:
                    subprocess.Popen(["explorer", "/select,", path])
                except Exception as e:
                    messagebox.showerror("打不开", str(e))
                return
        messagebox.showinfo("没找到", "%s 不在 fly_sweep 也不在归档目录里。" % name)

    # ================= 汇总 / 小工具 =================
    def _panel_status(self):
        feats = parse_features()
        ok = sum(1 for r in feats if r["status"] == "生效")
        scripts = self.pdata.get("scripts", [])
        n_keep = sum(1 for r in scripts if r.get("verdict") == "保留")
        n_arch = sum(1 for r in scripts if r.get("verdict") == "已归档")
        n_pend = sum(1 for r in scripts if r.get("verdict") == "待定")
        self.stat.configure(text="功能 生效 %d / 非生效 %d　脚本 保留 %d / 已归档 %d / 待定 %d"
                                 % (ok, len(feats) - ok, n_keep, n_arch, n_pend))

    def _run_py(self, name):
        """后台跑一次开发自检脚本（check_funcs / feat_audit），输出落日志文件。

        ★ F357（2026-12-21 老板「弹黑窗之后又变成弹蓝窗」）：
          旧实现是 `start "" cmd /k python xxx.py` —— 由 cmd 新建一个控制台。本机默认
          终端被 Windows Terminal 接管后，这个控制台直接显示成一个**蓝色终端窗口**
          （CASCADIA_HOSTING_WINDOW_CLASS），而且 /k 让它常驻不关，看着就像助手自己
          在弹蓝窗。现在改成 CREATE_NO_WINDOW(0x08000000) 直起 python，输出写到
          output\dev_<脚本>_<时间>.log，全程零窗口，结果照样能查。
        """
        path = os.path.join(FLY_DIR, name)
        if not os.path.exists(path):
            messagebox.showinfo("缺文件", "找不到 %s" % name)
            return
        stamp = time.strftime("%Y%m%d_%H%M%S")
        logp = os.path.join(FLY_DIR, "output",
                            "dev_%s_%s.log" % (os.path.splitext(name)[0], stamp))
        try:
            d = os.path.dirname(logp)
            if d and not os.path.isdir(d):
                os.makedirs(d)
            fo = open(logp, "wb")
        except Exception as e:                      # noqa: BLE001
            messagebox.showerror("跑不了", "日志文件建不出来：%s: %s" % (type(e).__name__, e))
            return
        try:
            proc = subprocess.Popen(
                [_python(), path], cwd=FLY_DIR, stdout=fo, stderr=subprocess.STDOUT,
                creationflags=0x08000000)            # CREATE_NO_WINDOW：一个窗口都不弹
        except Exception as e:                      # noqa: BLE001
            try:
                fo.close()
            except Exception:
                pass
            messagebox.showerror("跑不了", "%s: %s" % (type(e).__name__, e))
            return
        self._w("# 已在后台跑 %s（无窗，PID %s），输出写到 %s" % (name, proc.pid, logp))
        self.status.configure(text="%s 后台运行中（无窗），日志：%s"
                                   % (name, os.path.basename(logp)))

        def _waiter():
            """等它跑完收句柄，回主线程写一行结论文案（只在主线程碰控件）。"""
            try:
                rc = proc.wait()
            finally:
                try:
                    fo.close()
                except Exception:
                    pass
            try:
                self.root.after(0, lambda: self._w(
                    "# %s 跑完（rc=%s），日志：%s" % (name, rc, logp)))
            except Exception:
                pass

        threading.Thread(target=_waiter, daemon=True).start()
        messagebox.showinfo("已在后台跑",
                            "%s 已在后台运行（不弹任何窗口）。\n\n"
                            "输出写到：\n%s\n\n跑完直接打开这个日志看结果。"
                            % (name, logp))

    # ================= 页签6：开发备忘（开发日志 + 长对话备忘录） =================
    # 2026-12-09 老板口径：界面要能一眼看到"当前开发到哪、为什么这么改"，
    # 不依赖聊天记录。这里直接读盘上的 DEV_NOTES.md / 当日任务日志 / CHANGELOG，
    # 打开界面即加载一次，切回本页签再刷一次。DEV_NOTES.md 是 AI 的可恢复锚点。
    def _dev_files(self):
        out = {"开发备忘录 DEV_NOTES.md": os.path.join(FLY_DIR, "DEV_NOTES.md")}
        day = time.strftime("%Y%m%d")
        od = os.path.join(FLY_DIR, "output")
        log = os.path.join(od, "任务日志_%s.md" % day)
        if not os.path.exists(log):
            cand = []
            try:
                for n in os.listdir(od):
                    if n.startswith("任务日志_") and n.endswith(".md"):
                        cand.append(os.path.join(od, n))
            except OSError:
                pass
            if cand:
                log = sorted(cand)[-1]          # 当天还没写就退到最近一份
        out["任务日志（尾部 200 行）"] = log
        out["变更流水 CHANGELOG（尾部 200 行）"] = os.path.join(FLY_DIR, "CHANGELOG.md")
        # F176/F178 配套（2026-12-09 12:3x）：老板问「UI 不是登记了备忘录、日志吗」——
        # 登记了，但缺「文件↔功能」索引和体检结果。这里补两项，仍是只读、不提供任何改写入口。
        out["功能关联表（文件↔功能 双向索引）"] = os.path.join(FLY_DIR, "功能关联表.md")
        rep = ""
        try:
            cand = [os.path.join(od, n) for n in os.listdir(od)
                    if n.startswith("自检报告_") and n.endswith(".md")]
            if cand:
                rep = sorted(cand)[-1]          # 最近一次体检结果
        except OSError:
            pass
        out["最新自检报告（离线自检结果）"] = rep or os.path.join(od, "自检报告_无.md")
        return out

    def _build_tab_dev(self):
        tab = ttk.Frame(self.nb, padding=6)
        self.nb.add(tab, text="  开发备忘  ")
        self.dev_tab = tab
        top = ttk.Frame(tab)
        top.pack(fill="x", pady=(0, 4))
        ttk.Label(top, text="查看：").pack(side="left")
        self.dev_sel = tk.StringVar(value="开发备忘录 DEV_NOTES.md")
        cb = ttk.Combobox(top, textvariable=self.dev_sel, width=28, state="readonly",
                          values=list(self._dev_files().keys()))
        cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>", lambda e: self._dev_reload())
        ttk.Button(top, text="刷新", width=7, command=self._dev_reload).pack(side="left", padx=6)
        ttk.Button(top, text="打开文件", width=9,
                   command=self._dev_open).pack(side="left")
        ttk.Button(top, text="打开所在目录", width=12,
                   command=lambda: self._dev_open(dir_only=True)).pack(side="left", padx=6)
        self.dev_st = ttk.Label(top, text="", foreground="#666")
        self.dev_st.pack(side="left", padx=8)

        self.dev_txt = scrolledtext.ScrolledText(tab, height=24, wrap="word",
                                                 font=("Consolas", 9), background="#fbfbfb")
        self.dev_txt.pack(fill="both", expand=True)
        self._dev_reload()

    def _dev_reload(self):
        try:
            path = self._dev_files().get(self.dev_sel.get(), "")
            txt = _read_text(path)
            self.dev_txt.configure(state="normal")
            self.dev_txt.delete("1.0", "end")
            if not txt:
                self.dev_txt.insert("end", "（读不到 %s）" % path)
                self.dev_st.configure(text="缺失：%s" % os.path.basename(path))
            else:
                if path.lower().endswith("dev_notes.md"):
                    body = txt
                else:
                    lines = txt.splitlines()
                    body = ("（只显示尾部 %d 行，全文共 %d 行）\n\n"
                            % (min(200, len(lines)), len(lines))) + "\n".join(lines[-200:])
                self.dev_txt.insert("end", body)
                mt = time.strftime("%m-%d %H:%M", time.localtime(os.path.getmtime(path)))
                self.dev_st.configure(text="%s　更新 %s　%d 字"
                                           % (os.path.basename(path), mt, len(txt)))
            self.dev_txt.configure(state="disabled")
        except Exception as e:
            self.dev_st.configure(text="读取失败：%s" % e)

    def _dev_open(self, dir_only=False):
        try:
            path = self._dev_files().get(self.dev_sel.get(), "")
            if dir_only:
                subprocess.Popen(["explorer", os.path.dirname(path)])
            else:
                os.startfile(path)
        except Exception as e:
            messagebox.showerror("打不开", str(e))

    def _dev_on_tab(self, _ev=None):
        try:
            if self.nb.index(self.nb.select()) == self.nb.index(self.dev_tab):
                self._dev_reload()
        except Exception:
            pass


# ================= 单实例 =================
# 2026-12-08：老板双击后看到"AP 不可用"。根因是同一台机器开了多个助手窗口：
# 早期用 Marvis runtime python311 起的窗口没带 itertools.batched 兼容补丁，
# 地图页会停留在"AP 纯模块不可用"；老板点到那个旧窗口就以为坏了。
# 这里用本机端口抢占做进程级单实例：已有窗口就把它切到前台然后退出。
#
# ---- F210 加固（2026-12-10 老板「增加只能一个 UI 面板的限制」）----
# 端口抢占实测拦不住：2026-12-10 00:06:35 两个进程同秒启动
#   PID 87136  J:\GAL\APbetterMap-src\.venv\Scripts\pythonw.exe  助手界面.pyw
#   PID 108012 B:\...\MarvisAgent\...\runtime\python311\pythonw.exe 助手界面.pyw
# 端口 51086 被 108012 抢到；87136 bind 失败后走 `_foreground_existing()`，
# 此时对方 Tk 窗口还没建好 → FindWindowW 返回 0 → 但它**并没有退出**，
# 变成 0 CPU / 无窗口 / 39MB 的僵尸实例，照样抢前台、干扰输入门禁、被老板当成"UI 卡了"。
# 新的判定链（三道，缺一不可）：
#   1) Windows 命名互斥体 Global\BlueStarHelper.UI.v1 —— 跨解释器、跨启动路径都认同一个名字；
#   2) temp/ui_instance.json 登记 pid / 启动时刻 —— 用来认出「活着但没有窗口」的僵尸；
#   3) 端口 51086 兜底（互斥体 Create 失败时仍能拦）。
# 处置：有可见窗口 → 置前 + 自己退出；无可见窗口且已活过 ZOMBIE_AGE 秒 → 判定僵尸，
#       直接 TerminateProcess 掉它再接管（这样"只留一个 UI 面板"才不会留下一具尸体）。
_INSTANCE_SOCK = None
_INSTANCE_MUTEX = None
_INSTANCE_FILE = os.path.join(HERE, "temp", "ui_instance.json")
INSTANCE_MUTEX_NAME = "Global\\BlueStarHelper.UI.v1"
ZOMBIE_AGE = 60.0          # s：活过这么久还没有可见窗口 → 按僵尸实例清理


def _ui_log(msg):
    """单实例判定留痕（temp/ui_single.log），事后能查出谁被顶掉、谁被当僵尸清了。"""
    try:
        p = os.path.join(HERE, "temp", "ui_single.log")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "a", encoding="utf-8") as f:
            f.write("%s [%d] %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), os.getpid(), msg))
    except Exception:
        pass


def _read_instance():
    try:
        with open(_INSTANCE_FILE, "r", encoding="utf-8") as f:
            return json.load(f) or {}
    except Exception:
        return {}


def _write_instance(pid=None):
    try:
        os.makedirs(os.path.dirname(_INSTANCE_FILE), exist_ok=True)
        with open(_INSTANCE_FILE, "w", encoding="utf-8") as f:
            json.dump({"pid": int(pid or os.getpid()), "t": time.time(),
                       "exe": sys.executable, "argv": sys.argv[:1]}, f, ensure_ascii=False)
    except Exception:
        pass


def _pid_alive(pid):
    try:
        pid = int(pid)
        if pid <= 0:
            return False
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)      # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            code = ctypes.c_ulong(0)
            if k.GetExitCodeProcess(h, ctypes.byref(code)) and code.value != 259:
                return False                        # 259 = STILL_ACTIVE
            return True
        finally:
            k.CloseHandle(h)
    except Exception:
        return False


def _kill_pid(pid):
    try:
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x0001, False, int(pid))  # PROCESS_TERMINATE
        if not h:
            return False
        try:
            return bool(k.TerminateProcess(h, 1))
        finally:
            k.CloseHandle(h)
    except Exception:
        return False


def _visible_windows(pid):
    """该进程的可见顶层窗口句柄列表（EnumWindows）。Tk 窗口建好前这里是空的。"""
    out = []
    try:
        import ctypes
        from ctypes import wintypes
        u = ctypes.windll.user32
        CB = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

        def _cb(hwnd, _l):
            try:
                p = wintypes.DWORD(0)
                u.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
                if p.value == int(pid) and u.IsWindowVisible(hwnd):
                    n = u.GetWindowTextLengthW(hwnd)
                    if n > 0:                       # 有标题才算真面板，排除隐藏的 tooltip 之类
                        out.append(hwnd)
            except Exception:
                pass
            return True

        u.EnumWindows(CB(_cb), 0)
    except Exception:
        pass
    return out


def _bring(hwnd):
    try:
        import ctypes
        u = ctypes.windll.user32
        u.ShowWindow(hwnd, 9)               # SW_RESTORE
        u.SetForegroundWindow(hwnd)
        return True
    except Exception:
        return False


def _foreground_existing(pid=None):
    """把已有实例的窗口置前。pid 为空时退回按标题找。"""
    try:
        pid = int(pid or _read_instance().get("pid") or 0)
    except Exception:
        pid = 0
    if pid and pid != os.getpid():
        ws = _visible_windows(pid)
        if ws:
            return _bring(ws[0])
    try:
        import ctypes
        hwnd = ctypes.windll.user32.FindWindowW(None, "蓝源扫图助手")
        if hwnd:
            return _bring(hwnd)
    except Exception:
        pass
    return False


def _port_free(port=51086):
    """True=端口没被占（等于没有活跃实例）。"""
    global _INSTANCE_SOCK
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", port))
        s.listen(1)
        _INSTANCE_SOCK = s
        return True
    except OSError:
        try:
            s.close()
        except Exception:
            pass
        return False


def _single_instance(port=51086):
    """True=本进程可以继续建窗口；False=已有实例（或被自己清僵尸后仍不可用）。"""
    global _INSTANCE_MUTEX
    import ctypes
    k = ctypes.windll.kernel32
    try:
        _INSTANCE_MUTEX = k.CreateMutexW(None, False, INSTANCE_MUTEX_NAME)
        dup = (k.GetLastError() == 183)          # ERROR_ALREADY_EXISTS
    except Exception:
        dup = False
    rec = _read_instance()
    old = int(rec.get("pid") or 0)
    old_alive = old and old != os.getpid() and _pid_alive(old)
    old_win = _visible_windows(old) if old_alive else []
    port_ok = _port_free(port)

    # ★ 先按窗口标题全局找一遍：venv / Marvis runtime 的 pythonw 有时是"壳进程 + 真进程"两层，
    #   登记的 pid 可能只是没窗口的壳。只要有任何一个"蓝源扫图助手"窗口在，就直接让位——
    #   绝不能因为壳进程没窗口就去杀它（实测杀壳会连带把子进程的 UI 一起弄没）。
    try:
        _hw_any = ctypes.windll.user32.FindWindowW(None, "蓝源扫图助手")
    except Exception:
        _hw_any = 0
    if _hw_any:
        _ui_log("全局已有可见窗口 hwnd=%s → 置前并退出（登记 pid=%s dup=%s）" % (_hw_any, old, dup))
        _bring(_hw_any)
        return False

    if old_alive and old_win:
        _ui_log("已有实例 PID %d 带可见窗口 → 置前并退出（dup=%s port_ok=%s）" % (old, dup, port_ok))
        _bring(old_win[0])
        return False

    if old_alive and not old_win:
        age = time.time() - float(rec.get("t") or 0)
        if age >= ZOMBIE_AGE:
            _ui_log("僵尸实例 PID %d（无可见窗口，已活 %.0fs）→ 清理后接管" % (old, age))
            _kill_pid(old)
            time.sleep(0.6)
        else:
            _ui_log("实例 PID %d 刚启动 %.0fs 还没建窗口 → 让位退出，不抢" % (old, age))
            return False

    if dup or not port_ok:
        # 互斥体/端口都说有人，但登记的 pid 已死或没窗口 → 上一任是异常退出，可以接管。
        _ui_log("互斥体/端口被占（dup=%s port_ok=%s）但无可用窗口 → 接管" % (dup, port_ok))
        if not port_ok:
            return False        # 端口被别人真正占着，别硬抢
    _write_instance(os.getpid())
    _ui_log("成为唯一实例（mutex dup=%s port_ok=%s）" % (dup, port_ok))
    return True


def _f369_self_route():
    """F369：以普通权限（Medium）双击本 .pyw 时，把自己转交给「最高权限」计划任务。

    返回 True = 已转交，调用方应立即退出。

    为什么要这一支：实测主日志的拉起者是 `pythonw3.11.exe ← explorer.exe`，
    说明老板双击的其实**是 `助手界面.pyw` 本体**（.pyw 关联到商店版 pythonw3.11.exe），
    并不经过 `打开助手界面.bat/.vbs`。所以只改 bat/vbs 对真实双击没用，这里补上。
    游戏 AzurPromilia.exe 由 PCLauncher 以 High 跑，Medium 助手发出的 SendInput 会被
    UIPI 静默丢弃（表现：进程起来了、游戏一点反应都没有、全程 0.0 m/s）。

    安全边界：
      · 已是 High → 不动作，照常启动（计划任务链里跑的就是这一支）。
      · 计划任务不存在 → 不动作，保持原来的 Medium 行为（不阻塞）。
      · 触发失败 → 独立 powershell 里自动回退直启 ps1（Medium），绝不出现「双击没反应」。
      · 必须延迟 2s 再触发：本进程要先退出，否则 启动界面.ps1 的 F210 单实例守则会
        把「还活着的自己」当成已有实例、只置前不启动，新实例永远起不来。
    """
    try:
        if not sys.platform.startswith("win"):
            return False
        if FLY_DIR not in sys.path:
            sys.path.insert(0, FLY_DIR)
        import input_rights as _ir
        _me = _ir.self_info() or {}
        if int(_me.get("integrity_rid") or 0) >= 12288:          # 已是 High，正常跑
            return False
        _task = getattr(_ir, "TASK_NAME", "")
        if not _task or not _ir.task_exists():
            return False
        _ps1 = os.path.join(HERE, "启动界面.ps1")
        _env = dict(os.environ)
        _env["F369_TASK"] = _task                     # 中文任务名/路径走环境变量，
        _env["F369_PS1"] = _ps1                       # 不进命令行，避免编码问题
        _cmd = ("Start-Sleep -Seconds 2; "
                "schtasks.exe /Run /TN $env:F369_TASK | Out-Null; "
                "if ($LASTEXITCODE -ne 0) { "
                "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden "
                "-File $env:F369_PS1 }")
        subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
             "-WindowStyle", "Hidden", "-Command", _cmd],
            creationflags=0x08000000, close_fds=True, env=_env,
        )
        try:
            _ui_log("F369 当前为 %s，已转交计划任务「%s」以 High 重启（本进程 2s 内退出）"
                    % (_me.get("integrity") or "Medium", _task))
        except Exception:
            pass
        return True
    except Exception:
        return False


if __name__ == "__main__":
    if not _single_instance():
        _foreground_existing()
        sys.exit(0)
    if _f369_self_route():
        sys.exit(0)
    root = tk.Tk()
    App(root)
    root.mainloop()
