# -*- coding: utf-8 -*-
"""locate_source.py —— 统一实时定位源（助手自有坐标入口）。

背景（REQUIREMENTS 7b / F131）：
    精确坐标过去只有 MAP（APbetterMap）状态链能给，助手一直靠读
    ``127.0.0.1:8765/api/state`` 这条 AP 进程内的 LAN 接口拿 (x, y, heading)。
    也就是说：端口是本机回环，但**服务属于 AP 进程，不在助手软件内**。
    本模块把定位收进助手自身，形成两条链路：

    1. ``ap``    —— AP 状态接口（5Hz 小地图模板匹配，精度最好，AP 在跑时首选）；
    2. ``local`` —— 助手自有视觉定位：小地图 SIFT 特征匹配（nav_locate），
       AP 不在时按需计算，用严格门槛过滤假定位。

契约：``get_pos()`` 只返回「可信」的位置，拿不到就返回 None —— 不猜（REQUIREMENTS 9）。
字段：fix / x / y / heading / region / source / extra
"""

import json
import os
import time
import urllib.request

# ══════════════════════════════════════════════════════════════════════════
# ★ 2026-12-08 老板口径（最高优先级，覆盖此前一切"AP 优先"写法）：
#   MAP/APbetterMap 的定位代码**已经拷进助手**（nav_locate 特征库 + map_bound 判界
#   + heading_local 朝向 + 本地小地图 SIFT），助手自有定位功能已就绪。
#   因此主链路**不再调用外部 AP 进程、不再读 127.0.0.1:8765、也不需要它在跑**。
#   8765 仅作为"排障对照"保留：必须显式设环境变量 FLY_AP_DEBUG=1 才允许访问，
#   默认永久关闭。任何情况下都不许自动启动 APbetterMap。
# ══════════════════════════════════════════════════════════════════════════
AP_ENABLE = os.environ.get("FLY_AP_DEBUG", "") == "1"
AP_URL = "http://127.0.0.1:8765/api/state?k=_nir4xIIdlxF"
AP_TIMEOUT = 1.5

# local 档质量门槛：小地图 SIFT 的尺度是 160x160 裁剪，特征数远少于大地图，
# 不能沿用 nav_map 大地图 LOCATE 档的 60 内点（2026-12-08 实测真实小地图稳定
# 15~16 内点 / ratio 0.79 / err 0.40，按 60 卡会全被拒、本地链路永远返回 None）。
LOCAL_MIN_INLIERS = 5             # 内点数（2026-12-08：SIFT 已降为备用，实测落地帧 4 内点几何正确，
                                  #   门槛取 5 配合放宽后的散布/残差判据；主链质量由 mapcore 分数把关）
LOCAL_MIN_INLIER_RATIO = 0.40     # 内点占匹配数比例
LOCAL_MAX_MEDIAN_ERROR = 2.2      # 中位残差 px（实测 0.27~0.40）
# 实测真实小地图（1600x900 客户区）稳定匹配 scale≈2.72，原上限 2.5 会把唯一
# 正确结果卡成"比例出窗"，因此放宽到 3.4；下限保留下限 0.8 挡住明显缩放错配。
LOCAL_SCALE_RANGE = (0.8, 3.4)  # 匹配比例窗口
LOCAL_DOMINANCE = 1.6           # 首选图内点数需领先第二名这么多倍（原 2.0，备用链放宽）
LOCAL_MIN_INTERVAL = 1.5        # 两次「成功」本地定位的最小间隔（秒），别拖慢主循环
# ★ F275（2026-12-14 老板「UI 定位刷新停摆」）：失败也必须限速，否则窗口被遮/小地图不在
#   采集区时，UI 每秒抓一次帧纯属空转。这里只管"别太密"，不再吃掉成功的节流窗。
LOCAL_RETRY_INTERVAL = 0.8      # 失败/无结果后的最短重试间隔（秒）
# ★ F276（2026-12-14 老板「没以前好用，不会实时更新，地图只出现一个指针就不动了」）：
#   界面跟随（loose）单独一套成功节流门，比主循环的 1.5s 更快。UI 雷达节拍 500ms、
#   定位线程 1s 一次，0.9s 刚好让界面每拍都拿到新坐标，又不会把抓帧锁喂爆。
LOCAL_UI_INTERVAL = 0.9         # 界面跟随通道两次「成功」定位的最小间隔（秒）
# ★ F277（2026-12-14）：界面跟随通道抓帧时等锁的上限（秒）。主循环仍是 wgrab 默认 3s。
#   主循环一趟 PrintWindow 重试就可能占锁 3s+，界面 3s 空手 → 回退 live_pos 旧值 →
#   地图指针定住不动。界面是后台线程，等 6s 换一帧新画面是划算的。
LOCAL_UI_LOCK_WAIT = 6.0
# ★ F277：界面「足够新鲜」的跨进程坐标门槛（秒）。主循环/F257 探测写得勤时（1s 内），
#   界面直接用它就够了，不必自己再抢一次抓帧锁；超过这个年龄才自己抓帧。
FRESH_LIVE_S = 2.0
# ★ F278（2026-12-14 老板「不会实时更新，只出现一个指针就不动了」）：
#   界面跟随通道允许复用的"最近成功帧"最大年龄（秒）。抓帧锁是全进程唯一的
#   （主循环 / F257 现场闪光探测 / 界面跟随共用），界面自己抢锁时一轮最坏
#   6s 等锁 + 2.7s 匹配，刷新节奏被拖到 3~9s。改成优先吃任何线程刚抓到的帧：
#   0.8s 内的帧对"人在走动"仍然够新（走路速度下一帧位移最多几个像素），
#   界面一拍降到几十毫秒，且完全不占锁、不拖慢主循环与闪光探测。
#   只给 loose（界面）用；strict 链路必须自己抓帧，绝不接受别处的旧帧做点击判据。
LOC_SHARE_MAX_AGE = 0.8
WORLD_SIZE = 8192.0             # 世界坐标口径（AP 同口径）

_LAST_LOCAL = [0.0]             # F275：语义改为「最近一次成功定位时间」（严格通道）
_LAST_TRY = [0.0]               # F275：最近一次尝试时间（仅用于失败限速，严格通道）
_UI_LOCAL = [0.0]               # F276：界面跟随(loose)通道的成功定位时间
_UI_TRY = [0.0]                 # F276：界面跟随(loose)通道的尝试时间
_AP_CACHE = [0.0, None]
_LOCAL_OK = [0.0, None]   # [时间戳, 最近一次本地定位成功的结果]

# ══════════════════════════════════════════════════════════════════════════
# ★ F193（2026-12-09 老板口径）：跨进程实时位置 temp/live_pos.json
#   老板要求「UI 地图默认读玩家所在地图、实时更新人物位置，不管 UI 助手运行没有」。
#   只在界面进程内部抓帧做不到：界面没开 / 停在别的页签 / 游戏窗口被别的窗口遮住时，
#   坐标链当场断掉，地图就冻在最后一点。所以把「最近一次可信坐标」落成文件：
#     · UI 进程抓帧成功 → 写；抓帧失败（遮挡、没开游戏）→ 读它兜底；
#     · fly_sweep 挂机进程定位成功 → 也写（此时界面关着照样有人维护实时位置）；
#     · 任何进程都能读，按 ts 保鲜（LIVE_POS_TTL），过期当没有 —— 绝不拿旧值冒充现在。
#   注意：只影响「界面跟随」，不改 read_local 的契约（它失败仍是 None，主循环靠它判丢失）。
# ══════════════════════════════════════════════════════════════════════════
LIVE_POS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "temp", "live_pos.json")
LIVE_POS_TTL = 20.0       # 秒：跨进程坐标保鲜期
_LIVE_WRITE = [0.0]       # 上次写盘时间（节流，别每秒落盘）

# ★ F279（2026-12-14）：跨进程坐标的最低分护栏。
#   实测 `temp\f278_replay.txt`：loose 通道曾在"带 ESC 菜单的世界帧"上产出
#   `(3434,1322) score=0.400 low_conf=False`，被写进 live_pos 后所有进程都当真，
#   表现就是"UI 地图上出现一个代表玩家的指针，然后再也不动"。
#   写侧：低分坐标一律不落盘；读侧：盘上残留的低分坐标一律当没有 —— 老文件、
#   老进程写进去的假坐标也不会再被当成实时位置。strict 判定门限与此无关。
LIVE_MIN_SCORE = 0.47
_LIVE_REJECT = [0]        # 被护栏挡下的低分写入/读取次数（取证用）

# ★ F340（2026-12-19 老板：「大地图开着 → 定位暂停，脚本不按 M、不 Esc、不扰动、
#   不脱困、不传送，只空转等」）：
#   病灶 —— 大地图（M 冒险地图）开着时，小地图链路照样拿整帧去做 mapcore 模板匹配 /
#   nav_locate SIFT 兜底，把大地图内容当小地图配出一个**看着像真的假坐标**，写进
#   temp/live_pos.json；UI 跟着画指针，sparkle_watch 拿污染坐标去估闪光位置。
#   实测表现（老板 2026-12-19 复现）：按 M 进大地图拖拽画面，UI 地图上的指针跟着跑，
#   真人一步没动；拖拽后的黄色指针下还多一圈黑圆底。
#   治法 —— 抓帧之后、任何配准之前，先用 aa_ui.bigmap_open() 判一次"大地图当前是不是
#   开着"；判出 True 就整链返回 None（不写 live_pos、不更新 _LOCAL_OK），并把拒因
#   留给上层（fly_sweep 见到拒因要静默跳过，不许当"定位丢失"去收敛/脱困/传送）。
#   判出 None（认不出）时**不拦** —— 按原逻辑走，宁可直接失败也不能凭空停掉定位。
_BIGMAP_GUARD = {"ts": 0.0, "val": None}   # [上次判定时间, True/False/None]
_BIGMAP_GUARD_TTL = 0.6                    # 判定缓存：同一帧族内不重复跑模板匹配
_BIGMAP_HIT = [0.0, ""]                    # [最近一次拦截时间, 拒因文本]

# ★ F342：界外脏点剔除记录（[最近一次剔除时间, 说明]）。只做观测与日志，
#   不进 bigmap_reason —— 界外点被丢是「这一帧没坐标」，按旧口径走「待出坐标」，
#   绝不能伪装成 F340 的「大地图暂停」（那会让 fly_sweep 静默跳过而不是重试）。
_EDGE_HIT = [0.0, ""]


def edge_hit(max_age=120.0):
    """F342 观测用：最近一次界外剔除的 (年龄s, 说明)；max_age 内没发生返回 (None, "")。

    ★ 只给日志/状态栏看，**不参与** bigmap_reason 的拦截判断：
      界外点被丢 = 这一帧没有坐标（该重试），大地图暂停 = 此刻不许动（该静默跳过）。
      两者混在一起会让 fly_sweep 该重试时不重试。
    """
    try:
        ts = float(_EDGE_HIT[0] or 0.0)
    except Exception:
        ts = 0.0
    if not ts:
        return None, ""
    age = time.time() - ts
    if age > float(max_age):
        return None, ""
    return age, str(_EDGE_HIT[1] or "")


def bigmap_reason(max_age=6.0):
    """上层识别拒因用：定位是不是因为「大地图开着」被暂停的。

    返回拒因字符串（近 max_age 秒内发生过拦截），否则 None。
    fly_sweep 拿到非 None 必须**静默跳过**：不计失锁、不收敛、不脱困、不传送、不按键。
    """
    try:
        age = time.time() - float(_BIGMAP_HIT[0] or 0.0)
    except Exception:
        return None
    if age <= float(max_age) and _BIGMAP_HIT[1]:
        return _BIGMAP_HIT[1]
    return None


def bigmap_blocked():
    """调一次硬门，返回 True=大地图开着（应暂停定位）/ False=确认没开 / None=判不出。"""
    now = time.time()
    if now - _BIGMAP_GUARD["ts"] < _BIGMAP_GUARD_TTL:
        return _BIGMAP_GUARD["val"]
    val = None
    try:
        import aa_ui
        val = aa_ui.bigmap_open(img=None, tag="loc_bmg")
    except Exception:
        val = None                       # 认不出就当没开，绝不因此停掉定位
    _BIGMAP_GUARD["ts"] = now
    _BIGMAP_GUARD["val"] = val
    return val


def _bigmap_block(frame_bgr):
    """复用**已经抓好的一帧**判大地图（不额外抓帧，只跑一次模板匹配）。

    返回 True=大地图开着 / False=确认没开 / None=判不出。
    """
    now = time.time()
    if frame_bgr is not None and now - _BIGMAP_GUARD["ts"] >= _BIGMAP_GUARD_TTL:
        val = None
        try:
            import aa_ui
            val = aa_ui.bigmap_open(img=frame_bgr, tag="loc_bmg")
        except Exception:
            val = None
        _BIGMAP_GUARD["ts"] = now
        _BIGMAP_GUARD["val"] = val
        return val
    return _BIGMAP_GUARD["val"]

# ★ F280（2026-12-14 老板「UI 地图只有一个指针，就不会动了」）：两道护栏。
#   ① 视觉能力自检：界面进程必须能 import numpy + cv2 才算"自己会看地图"。
#      现场实测：承载界面的 pythonw 跑的是 Marvis 自带 runtime python311，
#      read_local(force=True) 恒返回 None、import mapcore_locate 直接
#      ModuleNotFoundError: cv2 —— 这种进程只能回读 live_pos.json 里别人写的旧坐标，
#      画出来的点当然永不动。它必须自己把这件事说清楚，而不是装作在实时定位。
#   ② 停滞哨兵：x / y / score / heading 四个字段**逐位完全一致**且持续超过 STALL_S，
#      判定"这份坐标没有在更新"。玩家真站桩时 score（浮点）与 heading（连续量）
#      不可能精确重复，所以这条判据不会误伤正常站立。
VISION = {"ok": None, "why": ""}
STALL_S = 6.0
_STALL = {"key": None, "since": 0.0}


def vision_ok():
    """本进程有没有视觉定位能力（numpy + cv2）。返回 (bool, 中文原因)。"""
    if VISION["ok"] is None:
        miss = []
        for m in ("numpy", "cv2"):
            try:
                __import__(m)
            except Exception:
                miss.append(m)
        VISION["ok"] = not miss
        VISION["why"] = ("缺 %s" % "/".join(miss)) if miss else "ok"
    return bool(VISION["ok"]), VISION["why"]


def _stall_check(pos):
    """给坐标打"停滞"标记：四元组完全不变超过 STALL_S 秒就算没在更新。"""
    if not pos:
        return pos
    try:
        key = (round(float(pos.get("x")), 1), round(float(pos.get("y")), 1),
               pos.get("score"), pos.get("heading"))
    except (TypeError, ValueError):
        return pos
    now = time.time()
    if key != _STALL["key"]:
        _STALL["key"] = key
        _STALL["since"] = now
        pos["stall"] = False
        pos["stall_s"] = 0.0
        return pos
    hold = now - float(_STALL["since"] or now)
    pos["stall"] = hold >= STALL_S
    pos["stall_s"] = round(hold, 1)
    return pos


def _live_score_ok(pos):
    """跨进程坐标分数是否可信（无 score 字段的老数据放行，交给调用方 TTL 判）。"""
    sc = pos.get("score")
    if sc is None:
        return True
    try:
        return float(sc) >= LIVE_MIN_SCORE
    except (TypeError, ValueError):
        return True


def write_live(pos, min_interval=1.5, force=False):
    """把最近一次可信坐标写成 temp/live_pos.json（原子写，失败静默）。"""
    if not pos:
        return False
    if not _live_score_ok(pos):        # ★ F279：低分坐标不落盘，别污染跨进程共享
        _LIVE_REJECT[0] += 1
        return False
    now = time.time()
    if not force and now - _LIVE_WRITE[0] < min_interval:
        return False
    _LIVE_WRITE[0] = now
    try:
        # ★ F342（2026-12-19 冲突审查）：落盘的区代号只允许 fls/xysg。
        #   xll/未知区一律写 None（坐标照留，区标记不给）—— 下游 _obs_region / 判区
        #   拿到 None 会走"判不出不盲切"，而不会把村庄坐标当成城邦坐标去切图。
        _reg_w = pos.get("region")
        if str(_reg_w or "").strip().lower() not in ("xysg", "fls"):
            _reg_w = None
        d = {"ts": now,
             "x": float(pos.get("x")), "y": float(pos.get("y")),
             "heading": pos.get("heading"),
             "region": _reg_w, "map_name": pos.get("map_name"),
             "engine": pos.get("engine") or pos.get("source"),
             "score": pos.get("score"), "pid": os.getpid()}
        tmp = LIVE_POS_FILE + ".tmp"
        try:
            os.makedirs(os.path.dirname(LIVE_POS_FILE), exist_ok=True)
        except OSError:
            pass
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(tmp, LIVE_POS_FILE)
        return True
    except Exception:
        return False


def read_live(max_age=None):
    """读 temp/live_pos.json，返回到期的统一 pos dict；过期/损坏/没有 → None。"""
    if max_age is None:
        max_age = LIVE_POS_TTL      # 运行期取模块值，改常量立即生效
    try:
        with open(LIVE_POS_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return None
    try:
        ts = float(d.get("ts") or 0.0)
        age = time.time() - ts
        if age < 0 or age > float(max_age):
            return None
        x, y = float(d.get("x")), float(d.get("y"))
    except Exception:
        return None
    if not _live_score_ok(d):          # ★ F279：盘上残留的低分假坐标当没有，别让指针钉死
        _LIVE_REJECT[0] += 1
        return None
    region = d.get("region")
    if region not in ("xysg", "fls"):
        # ★ F341/F342：只认两张城邦大地图。xll（夏露露村）/未知区不再当"区"用，
        #   坐标本身照样回给调用方（界面还要画点），但区标记抹成 None ——
        #   否则村庄坐标会被当成城邦坐标参与切图判定。
        region = None
    # ★ F341（2026-12-19）：硬锁在 A 图时，盘上写着 B 图的坐标一律不认。
    #   live_pos 是跨进程共享文件，写方可能是上一张图的旧进程/旧帧；不校验就会
    #   出现「fls 扫图中界面突然跳到 xysg」——老板说的那个跳转就是这个后门。
    try:
        import zone_lock as _ZL
        _hz = _ZL.hard_zone()
    except Exception:
        _hz = None
    if _hz and region and region != _hz:
        _LIVE_REJECT[0] += 1
        return None
    # ★ F342（2026-12-19）：盘上残留的界外脏点当没有（否则界面会一直画着那个黄块）
    _drop, _dwhy = out_of_bound(x, y, region, d.get("map_name"))
    if _drop:
        _LIVE_REJECT[0] += 1
        return None
    return {"fix": True, "source": "live", "x": x, "y": y,
            "heading": d.get("heading"), "region": region,
            "map_name": d.get("map_name") or _REGION_CN.get(region or "", None),
            "inliers": None, "median_error": None,
            "engine": d.get("engine") or "live", "score": d.get("score"),
            "margin": None, "age": age,
            "why": "跨进程实时位置（%.0fs 前，pid=%s）" % (age, d.get("pid"))}


# ---------------------------------------------------------------- AP 链路
def read_ap(timeout=AP_TIMEOUT):
    """读 AP 状态接口。★ 默认禁用：只有 FLY_AP_DEBUG=1 时才访问（见文件头口径）。"""
    if not AP_ENABLE:
        return None
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            d = json.loads(urllib.request.urlopen(AP_URL, timeout=1.5).read())
            if d.get("fix") and d.get("x") is not None:
                d["source"] = "ap"
                return d
        except Exception:
            pass
        time.sleep(0.2)
    return None


def ap_online(cache_sec=5.0, timeout=0.3):
    """AP 定位接口是否在线。★ 默认恒 False：内置化后助手不再探测外部 AP 进程。"""
    if not AP_ENABLE:
        return False
    now = time.time()
    if now - _AP_CACHE[0] < cache_sec and _AP_CACHE[1] is not None:
        return _AP_CACHE[1]
    ok = False
    try:
        d = json.loads(urllib.request.urlopen(AP_URL, timeout=timeout).read())
        ok = "x" in d
    except Exception:
        ok = False
    _AP_CACHE[0], _AP_CACHE[1] = now, ok
    return ok


# ---------------------------------------------------------------- 本地链路
def _accept(match, first_inliers, second_inliers, width):
    """本地定位可信吗？全部门槛不过就当"判不出"。"""
    if match is None:
        return False, "无匹配"
    if match.inliers < LOCAL_MIN_INLIERS:
        return False, "内点不足 %d<%d" % (match.inliers, LOCAL_MIN_INLIERS)
    ratio = float(match.inliers) / max(1, match.matches)
    if ratio < LOCAL_MIN_INLIER_RATIO:
        return False, "内点比例低 %.2f" % ratio
    if match.median_error > LOCAL_MAX_MEDIAN_ERROR:
        return False, "残差大 %.2fpx" % match.median_error
    lo, hi = LOCAL_SCALE_RANGE
    if not (lo <= match.scale <= hi):
        return False, "比例 %.2f 出窗" % match.scale
    if second_inliers and first_inliers < second_inliers * LOCAL_DOMINANCE:
        return False, "多图不区分 (%d vs %d)" % (first_inliers, second_inliers)
    return True, "ok"


def _to_bgr(frame):
    """统一成 cv2 要的 BGR ndarray。

    2026-12-08 踩坑：nav_locate.locate_from_frame 的入参是 frame_bgr（ndarray），
    直接塞 PIL.Image 会在 extract_features 里 AttributeError: 'Image' object has
    no attribute 'shape'，而 read_local 的 except 会把它吞成 None —— 表现就是
    "本地链路永远定位不到"。这里统一转换，wgrab.grab 已经是 BGR ndarray 时原样返回。
    """
    try:
        import numpy as np
        if isinstance(frame, np.ndarray):
            return frame
        if hasattr(frame, "convert"):          # PIL.Image
            arr = np.asarray(frame.convert("RGB"))
        else:
            arr = np.asarray(frame)
        if arr.ndim == 3 and arr.shape[2] == 4:
            arr = arr[:, :, :3]
        if arr.ndim == 3 and arr.shape[2] == 3:
            return arr[:, :, ::-1].copy()      # RGB -> BGR
        return arr
    except Exception:
        return frame


_REGION_CN = {"fls": "弗利斯城邦", "xysg": "新芽山谷", "xll": "夏露露村"}
_CN_REGION = {"弗利斯城邦": "fls", "新芽山谷": "xysg", "夏露露村": "xll"}

# ══════════════════════════════════════════════════════════════════════════
# ★ F341/F342（2026-12-19 老板两条口径合并落地）
#   F341「fls 的时候识别里放弃 xysg，xysg 的时候放弃 fls」：
#        定位匹配范围 = zone_lock 的锁存区（硬锁优先），拿不到才退 run_region 任务区；
#        有**硬锁**时禁止 region=None 的全图兜底，白名单外的结果一律不采信。
#   F342「边境外的地图也从定位判定里划去」：
#        红线外且离边界超过 EDGE_DROP_M 的坐标判为脏点，直接丢弃（不写 live_pos、
#        不参与覆盖率、不参与点击/传送判据）。判据复用 map_bound 的官方距离场，
#        与判界/覆盖率同源，不新增任何数据文件。
#   两条都可以单独回退：
#        FLY_ZONE_SCOPE=0   → 关闭 F341 白名单（回到 F285 的 run_region 行为）
#        FLY_EDGE_DROP=0    → 关闭 F342 界外剔除（回到旧行为）
# ══════════════════════════════════════════════════════════════════════════
EDGE_DROP_M_DEFAULT = 40.0     # 界外超过这个米数就算脏点（对齐 map_bound.HARD_M=45 的硬停带）
EDGE_DROP_MAX_STREAK_DEFAULT = 6   # 连续界外丢弃上限：超过就放行一次（安全阀，防定位被打死）
_EDGE_STREAK = [0]             # [连续界外丢弃次数]
_EDGE_RELAX = [0.0, ""]        # [最近一次安全阀放行时间, 说明]


def edge_max_streak():
    """连续界外丢弃上限；<=0 表示不设安全阀（一直丢）。"""
    try:
        _v = os.environ.get("FLY_EDGE_MAX_STREAK")
        if _v is not None and str(_v).strip() != "":
            return int(float(_v))
    except Exception:
        pass
    return EDGE_DROP_MAX_STREAK_DEFAULT


def edge_relax():
    """最近一次安全阀放行 (ts, why)；没放行过返回 (0.0, "")。"""
    try:
        return float(_EDGE_RELAX[0]), str(_EDGE_RELAX[1] or "")
    except Exception:
        return 0.0, ""


def zone_scope_enabled():
    try:
        return str(os.environ.get("FLY_ZONE_SCOPE", "1")).strip().lower() not in (
            "0", "false", "off", "no")
    except Exception:
        return True


def edge_drop_m():
    """界外剔除阈值（米）；返回 None 表示关闭 F342。"""
    try:
        _v = os.environ.get("FLY_EDGE_DROP")
        if _v is not None and str(_v).strip() != "":
            f = float(_v)
            return None if f <= 0 else f
    except Exception:
        pass
    return EDGE_DROP_M_DEFAULT


def bound_zone(region=None, map_name=None):
    """把 region / 中文地名收敛成 fls|xysg。

    ★ 只认这两张有官方红线距离场的地图：xll（夏露露村）与任何未登记区一律返回 None，
      调用方据此**不做**红线判据 —— 否则 map_bound.get('xll') 会静默回退到 fls 的场，
      拿城邦红线去删新芽/村庄的坐标，是比不判更糟的错。
    """
    for v in (region, map_name):
        if not v:
            continue
        s = str(v).strip()
        if s in ("fls", "xysg"):
            return s
        c = _CN_REGION.get(s)
        if c in ("fls", "xysg"):
            return c
    return None


def out_of_bound(x, y, region=None, map_name=None, margin=None):
    """F342：该坐标是否落在红线外且远离边界 —— 返回 (drop, why)。

    只判「界外且超出余量」：界内一律放行，贴边（-margin ~ 0m）也放行，
    因为贴边点本身是真实走过的（红线与可飞区域有几十米的视觉差），
    真正要清的是「定位漂到几百米外的不可飞区」那种脏点。
    拿不到距离场 / 不在 fls|xysg / 坐标出画布 → 一律放行（不猜、不误删）。
    """
    m = edge_drop_m()
    if m is None:
        return False, ""
    z = bound_zone(region, map_name)
    if not z:
        return False, ""
    try:
        import map_bound as _MB
        mb = _MB.get(z)
        if mb is None:
            return False, ""
        d = mb.dist_at(float(x), float(y))
    except Exception:
        return False, ""
    if d is None:
        return False, ""
    if d < -float(m):
        # ★ 安全阀（2026-12-19 冲突审查）：连续界外丢弃到达上限就放行一次。
        #   为什么要它：fly_sweep 有 LOSE_TRIGGER=8「连续 8 次无坐标 → 地形脱困」，
        #   万一红线场与实际地形局部差得离谱（或整图整体漂移），死丢就会把定位打死，
        #   进而在老板明令禁止的地方乱动键鼠/脱困/传送（F340 红线）。宁可偶发一格界外黄，
        #   也不许把定位整死。放行时计数清零并留痕（_EDGE_RELAX），不静默。
        _max = edge_max_streak()
        _st = int(_EDGE_STREAK[0]) + 1
        if _max and _st > _max:
            _EDGE_STREAK[0] = 0
            _EDGE_RELAX[0] = time.time()
            _EDGE_RELAX[1] = "连续 %d 次界外→安全阀放行（离界 %.0fm）" % (_st - 1, abs(d))
            return False, _EDGE_RELAX[1]
        _EDGE_STREAK[0] = _st
        return True, "红线外 %.0fm（离界 %.0fm > 容许 %.0fm）" % (abs(d), abs(d), m)
    _EDGE_STREAK[0] = 0
    return False, ""


def _zone_scope():
    """F341：定位匹配范围 —— 返回 (zone, src, strict)。

    优先级：zone_lock 锁存（硬锁 > 软锁）> run_region 任务区广播 > (None, "", False)。
    strict=True 只在「硬锁」时成立：此时禁止全图兜底，且不采信任何别区结果。
    """
    if not zone_scope_enabled():
        z = None
        try:
            _rr = run_region()
            z = str((_rr or {}).get("region") or "").strip() or None
        except Exception:
            z = None
        return z, ("run_region" if z else ""), False
    z, src, hard = None, "", None
    try:
        import zone_lock as _ZL
        z, src = _ZL.scope()
        hard = _ZL.hard_zone()
    except Exception:
        z, src, hard = None, "", None
    if not z:
        try:
            _rr = run_region()
            z = str((_rr or {}).get("region") or "").strip() or None
            src = "run_region" if z else ""
        except Exception:
            z, src = None, ""
        return z, src, False
    return z, src, bool(hard and z == hard)



def _read_mapcore(frame_bgr, client_scale=None, loose=False):
    """★ 主定位：内置 mapcore 的 Matcher（AP 同源模板匹配）。

    入参是客户区整帧；内部自己找小地图圆（calibrate.detect_minimap）再匹配。
    返回助手统一的 pos dict（source 仍记 "local"，engine 记 "mapcore"），
    失败/不达标返回 None —— 不猜。

    F276：loose=True 时允许低 margin 高分的票入池做时间一致性累积（仅界面跟随用）。
    """
    try:
        import mapcore_locate as MC
    except Exception:
        return None
    try:
        cs = None
        if client_scale:
            cs = (int(round(1600 * float(client_scale))), int(round(900 * float(client_scale))))
        # ★ F285（2026-12-15）：有活任务时把匹配范围收窄到任务区域，防跨图误判。
        #   事故：fls 一键扫荡中，read_frame 收 region=None 走全区投票，而两张大地图
        #   坐标系完全重叠 → 偶发把 fls 的坐标投成 xysg（新芽山谷），界面据此把画布
        #   跳到第一张图（老板说的「UI 地图奇怪跳转」），F256 覆盖率复核也判「人在
        #   xysg」→ fls 永远不达标、卡 62~66% 不切图。
        #   这里只「限定搜索范围」，算法与阈值一律不动；任务区搜不到就回退全区搜一次
        #   （跨图/刚传送过图的场景照旧能定位）。
        # ★ F341（2026-12-19）：范围来源从「只看 run_region」升级为
        #   「zone_lock 锁存 > run_region 任务区」，并且：
        #     · 有硬锁（门级/进图双判据/map_name/on-landed）时**禁止全区兜底** ——
        #       这就是「fls 的时候识别里放弃 xysg」的落点：锁在 fls，绝不接受 xysg 的票；
        #     · 只有软锁（sift/ensure_map）时仍允许全区兜底，但白名单外的结果照旧丢弃
        #       （锁本身可能是判错的那一方，不能拿它把定位一起锁死）。
        _task, _tsrc, _strict = _zone_scope()
        d = None
        if _task:
            try:
                d = MC.read_frame(frame_bgr, client_size=cs, region=_task,
                                  loose=bool(loose))
            except TypeError:
                d = None
            except Exception:
                d = None
            if d and str(d.get("region") or "") not in ("", _task):
                d = None          # 收了范围还吐别的区，视为无效
        if not d and not _strict:
            d = MC.read_frame(frame_bgr, client_size=cs, loose=bool(loose))
            if d and _task and str(d.get("region") or "") not in ("", _task):
                d = None          # F341：白名单外的结果一律不采信
    except Exception:
        return None
    if not d:
        return None
    # ★ F342（2026-12-19 老板「边境外的地图也从定位判定里取消」）：
    #   实测（12-19）今日 236 个定位点里 fls 有 21 个落在红线外，最远离界 268m，
    #   而 live 黄层界外格占比 fls 36.85% / xysg 26.57% —— 这些点被涂成黄格后，
    #   地图上就是「红线外一大片黄色」。根因不是黄层渲染，是自标本身漂到不可飞区。
    #   这里在**定位出口**统一剔除：界外超过阈值的点不返回、不写 live_pos、
    #   不更新 _LOCAL_OK、不参与点击/传送判据。贴边（阈值内）仍放行，因为红线与
    #   实际可飞区有几十米视觉差，那是真实走过的位置。
    _drop, _dwhy = out_of_bound(d.get("x"), d.get("y"),
                               d.get("region") or _task, d.get("map_name"))
    if _drop:
        try:
            _EDGE_HIT[0] = time.time()
            _EDGE_HIT[1] = "界外定位已剔除：%s（zone=%s，%s）" % (
                _dwhy, d.get("region") or _task or "?", "硬锁" if _strict else _tsrc)
        except Exception:
            pass
        return None
    out = {"fix": True, "source": "local", "x": float(d["x"]), "y": float(d["y"]),
           "heading": d.get("heading"), "region": d.get("region"),
           "map_name": _REGION_CN.get(d.get("region"), d.get("map_name")),
           "inliers": None, "median_error": None, "engine": "mapcore",
           "score": d.get("score"), "margin": d.get("margin"),
           # F276：低置信标记随坐标一起下发，界面必须显示；点击/传送决策不得采信
           "loose": bool(d.get("loose")), "low_conf": bool(d.get("low_conf")),
           "evidence": d.get("evidence"),
           # ★ F251（2026-12-12）：丢锁兜底坐标与原生 mapcore 坐标必须可区分 ——
           #   兜底点是 AA 单帧 + 恒定平移换算来的（等效误差量级更大），只能用来
           #   "续上链路"，不能当成精准点去点 17.5px 级别的小目标。
           "via": d.get("via"), "seeded": d.get("seeded"),
           "why": d.get("why") or "内置模板匹配"}
    # ★ F276：loose（界面跟随）的"低置信"坐标不进跨进程缓存、也不写 live_pos。
    #   否则严格链路（闪光登记 / 主循环点击与传送）会从 read_live / last_local_ok
    #   里捡到"两帧一致的低 margin 点"当成可信坐标 —— 那就是把闪光点标错图。
    #   注意只拦 low_conf：loose 通道里若真拿到强证据锁定（score/margin 双过 STRONG），
    #   那就是可信坐标，照旧共享，别把 live_pos 断供。
    if out.get("low_conf"):
        return out
    _LOCAL_OK[0], _LOCAL_OK[1] = time.time(), out
    write_live(out)          # F193：跨进程共享实时位置
    return out


def read_local(frame=None, hwnd=0, client_scale=None, force=False, loose=False):
    """助手自有视觉定位：小地图 SIFT 匹配 → 世界坐标。

    可信才返回 dict；不可信返回 None（不猜）。heading 本地算不出，返回 None。

    loose（F276）：允许 mapcore 把"低 margin 高分"的票入池做时间一致性累积。
    只给界面地图跟随用（read_local_follow 默认开）；fly_sweep 主循环与一切点击/
    传送决策必须保持 loose=False 的严格门限（老板红线：坐标不可信禁止点击）。
    """
    now = time.time()
    # ★ F341：白名单/硬锁在下面 try 里算（_zone_scope）；SIFT 兜底段在 try 之外，
    #   所以先在这里给默认值，避免 UnboundLocalError（异常提前 return 时也用不上）。
    _task, _tsrc, _strict = None, "", False
    # ★ F280：本进程没有视觉能力（缺 numpy/cv2）时立即失败，并把原因留给状态栏。
    #   旧行为是硬着头皮往下走：每次都在 import mapcore_locate 处抛异常、被 except 吞掉，
    #   外面只看到"待出坐标"，根本看不出是解释器装错了 —— 界面就退化成只会回读
    #   live_pos.json 的空壳，画出来的点当然不动。
    _vok, _vwhy = vision_ok()
    if not _vok:
        return None
    # ★ F275（2026-12-14）：节流门时序修正。旧代码在**抓帧前**就把 _LAST_LOCAL 顶到 now，
    #   后果是"一次失败也照样吃掉 1.5s 节流窗"：UI（read_local_follow）与 fly_sweep 主循环
    #   两个消费者互相顶掉，界面就长时间停在"待出坐标 / 图未确认"，而像素级实测是整窗冻结。
    #   现在拆成两道门：
    #     _LAST_TRY   —— 每次尝试都推进，只做高频重试保护（LOCAL_RETRY_INTERVAL）；
    #     _LAST_LOCAL —— 只在真的出坐标（成功）时推进，失败不再惩罚后续调用。
    # ★ F276：界面跟随（loose）与主循环各用一套节流时间戳。
    #   F275 虽然把失败不再算进成功门，但两者仍共用 _LAST_LOCAL：主循环刚出过一次坐标
    #   （贴脸点击循环里每 0.3s 一次），界面这边就会被 1.5s 成功门挡回去，
    #   表现就是"地图指针半天不动一下"。分开后界面按自己的 LOCAL_UI_INTERVAL 节奏走，
    #   主循环的严格节奏与判定完全不受影响。
    if loose:
        _ts_try, _ts_ok, _ok_gap = _UI_TRY, _UI_LOCAL, LOCAL_UI_INTERVAL
    else:
        _ts_try, _ts_ok, _ok_gap = _LAST_TRY, _LAST_LOCAL, LOCAL_MIN_INTERVAL
    if not force and now - _ts_try[0] < LOCAL_RETRY_INTERVAL:
        return None
    if not force and now - _ts_ok[0] < _ok_gap:
        return None
    _ts_try[0] = now

    try:
        import nav_locate as NL
    except Exception:
        NL = None

    frame_bgr = None
    # ★ F341（冲突审查补漏）：这里必须真正算一次范围。之前只在函数开头给了默认值，
    #   于是 SIFT 兜底段拿到的永远是 (None, "", False) —— 硬锁白名单等于没生效，
    #   「fls 的时候识别里放弃 xysg」在 SIFT 这条路上就是空的。
    _task, _tsrc, _strict = _zone_scope()
    try:
        if frame is None:
            import wgrab
            import win_lock
            if not hwnd:
                hwnd = win_lock.lock(verbose=False)
            if not hwnd:
                return None
            # ★ F278（2026-12-14）：界面跟随先吃"最近成功帧"，不再自己抢抓帧锁。
            #   旧的"自己抓帧"路径在最坏情况下要 6s 等锁 + 2.7s 匹配，而 LOC_TICK_MS=1000，
            #   界面刷新被拖到 3~9s；抢不到就回退 live_pos 旧值 —— 表现正是
            #   「指针出现一次就定在原地」。共享帧只读、零等锁，界面每拍几十毫秒。
            #   只对 loose 生效：strict（主循环/点击/传送/闪光）必须自己抓帧。
            _shared = None
            if loose:
                try:
                    _shared = wgrab.share_frame(hwnd, LOC_SHARE_MAX_AGE)
                except Exception:
                    _shared = None
            if _shared is not None:
                frame = _shared
                if client_scale is None:
                    client_scale = float(_shared.shape[1]) / 1600.0
            else:
                # ★ F278：client_rect 拿不到不能整拍报废。
                #   旧代码 `if not rect: return None`，而 win_lock.client_rect() 读的是
                #   win_lock 单例内部的 hwnd —— 调用方自己传 hwnd（主循环/F257 已持有句柄）
                #   且单例没 lock 过时恒为 None，于是这一拍既不抓帧也不定位，
                #   直接空手返回，界面/主循环只能拿旧坐标 —— 也是"不实时"的一条暗路。
                #   现在 rect 只用来算 client_scale，拿不到就用帧自身宽度兜底。
                rect = win_lock.client_rect()
                cw = int(rect[2]) if rect else 0
                # ★ F277（2026-12-14）：界面跟随通道（loose）抓帧时把锁等待放到 6s。
                #   F275 给抓帧锁加的 3s 超时对主循环是对的（快速失败不拖节奏），
                #   但对界面跟随是错的：主循环一次 PrintWindow 重试就可能占锁 3s 以上，
                #   界面这一拍直接空手，接着回退到 live_pos 旧值 —— 表现就是
                #   「地图上玩家指针出现一次后定在原地不动」。后台线程等得起，宁可多等。
                frame = wgrab.grab(hwnd, lock_wait=(LOCAL_UI_LOCK_WAIT if loose else None))
                if frame is None:
                    return None
                if client_scale is None:
                    client_scale = (cw or frame.shape[1]) / 1600.0
        frame = _to_bgr(frame)
        if frame is None or getattr(frame, "shape", (0,))[0] == 0:
            return None
        frame_bgr = frame
        # ★ 2026-12-08（老板口径）：主定位改用内置 mapcore 的 Matcher/Tracker
        #   —— 就是 AP 时代一直在用的那套多尺度归一化模板匹配，源码与瓦片都已经在
        #   `fly_sweep/mapcore/` 里（〇I 铁律：不启 AP 进程、不连 8765、不读外部目录）。
        #   实测同一张落地帧：SIFT 4 内点被判"无坐标"，mapcore 命中 fls(3328,6558)
        #   score=0.82 margin=0.24，与融冬湖门真值差 353px。
        #   所以顺序改成 mapcore 优先，nav_locate(SIFT) 只作交叉校验／备用。
        #   注意：mapcore 必须在 nav_locate 之前跑 —— 后者连特征库都加载失败时
        #   （get_catalog 抛错）不许把主链一起拖死。
        # ★ F340（2026-12-19 老板）：大地图开着 → 整条小地图定位链在这里**硬门暂停**。
        #   位置必须在 _read_mapcore 之前、也必须在 nav_locate 整帧 SIFT 兜底之前 ——
        #   只拦 _read_mapcore 没用：它失败后下面还会把整帧交给 nav_locate 去 SIFT，
        #   大地图内容照样能配出假坐标（老板实测「拖拽 → UI 指针跟着跑，人不走」）。
        #   命中就 return None：不写 live_pos、不更新 _LOCAL_OK、不猜坐标；
        #   拒因写进 _BIGMAP_HIT，让 fly_sweep 认出来静默跳过（不许当失锁去收敛/脱困/传送）。
        #   force=True 同样拦 —— 主循环 _local_pos 会拿 force 抢节流门，不能从这里绕过去。
        if _bigmap_block(frame_bgr) is True:
            _BIGMAP_HIT[0] = time.time()
            _BIGMAP_HIT[1] = "大地图开着，定位暂停（不按 M/不 Esc/不扰动/不脱困/不传送）"
            _STALL["key"] = "bigmap"
            _STALL["since"] = now
            return None
        got = _read_mapcore(frame_bgr, client_scale, loose=loose)
        if got is not None:
            _ts_ok[0] = time.time()   # F275/F276：只有真出坐标才推进本通道的成功节流门
            got["age"] = 0.0          # F277：本帧实测坐标，年龄 0
            return got
        if NL is None:
            return None
        cat = NL.get_catalog()
        results, _q = NL.locate_from_frame(frame, cat, client_scale=client_scale,
                                           minimum_inliers=LOCAL_MIN_INLIERS)
    except Exception:
        return None
    if not results:
        return None

    info, match, pos = results[0]
    second = results[1][1].inliers if len(results) > 1 else 0
    ok, why = _accept(match, match.inliers, second, info.width)
    if not ok:
        return None
    # 朝向：同一帧顺手算（AP heading 的纯视觉实现已收进 heading_local，不依赖 AP 进程）。
    # 判不出就是 None —— 不猜方向。
    hd = None
    try:
        import heading_local
        hd = heading_local.heading_from_frame(frame_bgr)
    except Exception:
        hd = None
    k = WORLD_SIZE / float(info.width or WORLD_SIZE)
    # ★ F341（2026-12-19）：SIFT 兜底过去一律输出 region=None，只留 map_name，
    #   于是 live_pos.json 里出现过 `region:null, map_name:"弗利斯城邦"` —— 下游
    #   `_obs_region` 认得出、`read_live` 却按「无区」处理，等于给跨区脏点开了个后门。
    #   现在把地图名反查成区代号，且与当前白名单/硬锁对齐：对不上就不认这次兜底。
    _sreg = _CN_REGION.get(str(info.name or "").strip()) or None
    if _strict and _task:
        # 硬锁时只认「明确同一张图」：名字登记不上（异体字/新地名）也不认，
        # 否则下面那句兜底会把异区结果强行改标成锁区，等于用错坐标画对图。
        if _sreg is None or _sreg != _task:
            return None
    if _task and _sreg is None:
        _sreg = _task                  # 未锁定/软锁：名字没登记时沿用范围，别留 None
    _sx, _sy = pos[0] * k, pos[1] * k
    _drop2, _dwhy2 = out_of_bound(_sx, _sy, _sreg, info.name)
    if _drop2:
        try:
            _EDGE_HIT[0] = time.time()
            _EDGE_HIT[1] = "SIFT 界外定位已剔除：%s（zone=%s）" % (_dwhy2, _sreg or "?")
        except Exception:
            pass
        return None
    pos_out = {"fix": True, "source": "local", "x": _sx, "y": _sy,
               "heading": hd, "region": _sreg, "map_name": info.name,
               "inliers": match.inliers, "median_error": round(match.median_error, 3),
               "why": why}
    _ts_ok[0] = time.time()           # F275/F276：SIFT 分支同样只在成功时推进本通道节流门
    _LOCAL_OK[0], _LOCAL_OK[1] = time.time(), pos_out
    write_live(pos_out)      # F193：跨进程共享实时位置
    pos_out["age"] = 0.0     # F277：本帧实测坐标，年龄 0
    return pos_out


def read_local_follow(hwnd=0, client_scale=None, allow_cache=True, loose=True,
                      prefer_live=True):
    """界面地图跟随专用入口（F193）：自己抓帧定位 → 不行就退跨进程 live_pos。

    与 read_local 的区别只在「拿不到坐标时怎么办」：
      · read_local 失败返回 None（fly_sweep 主循环靠它判"定位丢失"，必须保持）；
      · 本函数给界面用，界面不能因为一帧匹配不上就把玩家点清掉、把地图停在旧图上：
        ① 先自己抓帧定位（拿到就写 live_pos，别的进程也能用）；
        ② 抓帧失败/被节流 → 读 temp/live_pos.json（别人刚写的实时位置，20s 内有效）；
        ③ 再不行用本进程 20s 内的最近一次成功值。
    仍然遵守"不猜"：三条路都拿不到可信坐标就返回 None，界面会明确显示定位失败。

    F276：本入口默认 loose=True —— 界面要的是"跟得上"，允许 mapcore 把低 margin 高分
    的票入池做时间一致性累积（连续 2 帧位置一致才认）。拿到的是坐标事实，但会带
    low_conf=True 标记；fly_sweep 主循环读的仍是不带 loose 的 read_local，点击与传送
    决策门限一律不变。

    ★ F277（2026-12-14 老板「不会实时更新，只出现一个指针就不动了」）：
      新增 prefer_live —— 顺序反过来了。旧顺序是"自己抓帧优先"，而自己抓帧一轮
      要 1~3s，还跟主循环抢同一把抓帧锁，抢不到就什么也没有；结果界面明明有
      主循环一秒前刚写好的新鲜坐标不用，偏要自己慢慢抓，界面刷新节奏被拖到 2~4s。
      现在：live_pos 里若有 2s 内的新鲜坐标，直接拿来画（这是别的线程实测出来的
      真坐标，不是猜的）；只有它不新鲜时才自己抓帧。严格链路读的仍是 read_local，
      完全不受影响。
    """
    now = time.time()
    _vok, _vwhy = vision_ok()
    if prefer_live:
        try:
            fresh = read_live(max_age=FRESH_LIVE_S)
        except Exception:
            fresh = None
        if fresh:
            fresh = _stall_check(fresh)
            # ★ F280：这份跨进程坐标已经钉住超过 STALL_S 秒 → 不再拿它冒充"实时"，
            #   本进程有视觉能力时改走自抓帧，重新看一次真实画面。
            #   （没能力就只能如实上报停滞，绝不假装在更新 —— 见 vision_ok。）
            if not fresh.get("stall") or not _vok:
                return fresh
    got = None
    try:
        got = read_local(hwnd=hwnd, client_scale=client_scale, loose=loose)
    except Exception:
        got = None
    if got:
        if "age" not in got:
            got["age"] = 0.0
        return _stall_check(got)
    live = read_live()
    if live:
        return _stall_check(live)
    if allow_cache:
        ts, last = _LOCAL_OK[0], _LOCAL_OK[1]
        if last and (now - ts) <= LIVE_POS_TTL:
            out = dict(last)
            out["source"] = last.get("source") or "local"
            out["age"] = now - ts          # F277：让界面能说出"这坐标是几秒前的"
            out["why"] = "本地缓存（%.1fs 前）" % (now - ts)
            return _stall_check(out)
    return None


# ---------------------------------------------------------------- 对外入口
# ══════════════════════════════════════════════════════════════════════════
# F188（2026-12-09 老板 A 项）区域兜底判图：定位出不了坐标时，UI 该看哪张图。
#   实测缺陷：山谷里飞，小地图 Tracker 长时间"本地视觉未出坐标"，UI 因为拿不到坐标
#   就一直停在旧图（城邦），看起来像"判图坏了"。其实坐标级不可信 ≠ 区域级不可信。
#   三级兜底（越靠前越可信）：
#     ① run  —— fly_sweep 正在跑的任务区域（temp/run_region.json 真值，飞行任务本身
#               就是按区组织的，这比任何视觉猜测都可靠）；
#     ② vote —— 小地图投票连续 N 帧都投同一个区（坐标 margin 不够，但区域对得上）；
#     ③ None —— 什么都不给，UI 只能显示"图未确认"并沿用当前图（绝不瞎切）。
#   注意：兜底只决定"看哪张图"，**永远不产出坐标**，不冒充定位成功。
# ══════════════════════════════════════════════════════════════════════════
RUN_REGION_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "temp", "run_region.json")
RUN_REGION_TTL = 240.0      # 秒：任务区域文件的保鲜期（fly_sweep 运行期每 30s 刷新）
VOTE_TTL = 30.0             # 秒：投票候选保鲜期
VOTE_NEED = 3               # 连续多少帧投票同区才认（防单帧误判把 UI 图切走）
VOTE_MIN_SCORE = 0.50       # 弱判据最低分（locator.GLOBAL_SCORE=0.52，留余量）
_VOTE_STATE = {"ts": 0.0, "hist": []}


def run_region(max_age=RUN_REGION_TTL):
    """读 fly_sweep 正在跑的任务区域（真值）。没有活任务返回 None。"""
    try:
        with open(RUN_REGION_FILE, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return None
    if not isinstance(d, dict) or d.get("stopped"):
        return None
    reg = str(d.get("region") or "")
    if reg not in ("xysg", "fls", "xll"):
        return None
    try:
        age = time.time() - float(d.get("ts") or 0)
    except Exception:
        return None
    if age > max_age:
        return None
    return {"region": reg, "conf": 1.0, "src": "run", "age": round(age, 1),
            "why": "飞行任务区域（fly_sweep 正在 %s 扫图）" % _REGION_CN.get(reg, reg)}


def read_region_hint(max_age=RUN_REGION_TTL):
    """定位出不了坐标时的**区域级**兜底判据；什么都不能确定时返回 None（不猜）。

    返回 {"region": xysg/fls, "conf": 0~1, "src": run/vote, "why": 中文说明}
    """
    r = run_region(max_age)
    if r:
        return r
    vote = None
    try:
        import mapcore_locate as _MC
        vote, _age = _MC.last_vote(max_age=VOTE_TTL)
    except Exception:
        vote = None
    if not vote:
        _VOTE_STATE["ts"], _VOTE_STATE["hist"] = 0.0, []
        return None
    try:
        vt = float(vote.get("ts") or 0.0)
    except Exception:
        vt = 0.0
    if vt != _VOTE_STATE["ts"]:                 # 同一帧只记一次，防重复计数
        _VOTE_STATE["ts"] = vt
        hist = _VOTE_STATE["hist"]
        hist.append((str(vote.get("region") or ""), float(vote.get("score") or 0.0)))
        if len(hist) > 6:
            hist.pop(0)
    hist = list(_VOTE_STATE["hist"])
    if len(hist) < VOTE_NEED:
        return None
    tail = hist[-VOTE_NEED:]
    if len({h[0] for h in tail}) != 1:          # 投票区域不一致 → 不可信
        return None
    reg = tail[0][0]
    if reg not in ("xysg", "fls"):
        return None
    score = min(h[1] for h in tail)
    if score < VOTE_MIN_SCORE:
        return None
    return {"region": reg, "conf": round(score, 3), "src": "vote",
            "why": "小地图连续 %d 帧投票 %s（均分 %.2f，坐标未过门限故只切图不落点）"
                   % (VOTE_NEED, _REGION_CN.get(reg, reg), score)}


def get_pos(allow_local=True, hwnd=0, timeout=AP_TIMEOUT, loose=False):
    """统一取位置：★ 只走助手自有视觉定位（2026-12-08 内置化）。

    外部 AP/8765 已永久停用（除非 FLY_AP_DEBUG=1 排障），本函数不再探测它，
    也就不存在"AP 不通"这种分支；拿不到可信坐标一律返回 None（不猜）。

    F276：loose=True 仅供界面侧（地图跟随 / 现场闪光探测取位置）放开低 margin 票入池；
    fly_sweep 主循环与一切点击/传送决策必须保持 loose=False。
    """
    if allow_local:
        d = read_local(hwnd=hwnd, loose=loose)
        if d is not None:
            return d
    return None


def describe(pos):
    """一行文字，给日志与 UI 状态栏用。"""
    if not pos:
        return "未定位"
    who = "内置定位"
    hd = pos.get("heading")
    tail = "" if hd is None else "，朝向 %.1f°" % hd
    extra = ""
    if pos.get("source") == "local" and pos.get("map_name"):
        # ★ 2026-12-09 老板「地图上的玩家点不见了」根因：
        #   mapcore（2026-12-08 起的内置主定位）结果里 inliers/median_error 恒为 None，
        #   而这里用 %d 格式化 inliers 会抛 TypeError；异常一路冒到 UI 的定位线程外层
        #   except，把"已经拿到的坐标"一起扔掉 → render(player=None) → 玩家点消失。
        #   现在内点不是数字就改报 score/margin，文案永远不抛错。
        _in = pos.get("inliers")
        if isinstance(_in, (int, float)):
            extra = "，%s 内点 %d" % (pos["map_name"], int(_in))
        else:
            _bits = []
            for _k, _lblb, _fmt in (("score", "分", "%.3f"), ("margin", "差", "%.3f")):
                _v = pos.get(_k)
                if isinstance(_v, (int, float)) and _v >= 0:
                    _bits.append(_lblb + " " + (_fmt % float(_v)))
            extra = "，%s %s" % (pos["map_name"],
                                " ".join(_bits) if _bits else "内置模板匹配")
    # F276：低置信坐标必须显式标出来（多纹理区靠时间一致性拿到的点），
    #       不许和强证据坐标一个长相 —— 老板口径：坐标不可信禁止点击。
    if pos.get("low_conf"):
        _ev = pos.get("evidence") or {}
        _via = {"paired": "两帧一致", "temporal": "三样本同峰"}.get(
            _ev.get("via") or "", _ev.get("via") or "时间一致")
        extra += "｜低置信·%s" % _via
    # ★ F277（2026-12-14 老板「地图只出现一个指针就不动了」）：坐标年龄必须写在脸上。
    #   之前界面上"有坐标"和"有新坐标"长得一模一样：定位其实已断流、界面还在用
    #   缓存/跨进程旧值画点，看上去就是指针定在原地不动，却没任何提示。
    #   年龄 > 1.5s 就明说是几秒前的坐标，别让旧值冒充实时。
    try:
        _age = float(pos.get("age") or 0.0)
    except Exception:
        _age = 0.0
    if _age > 1.5:
        extra += "｜坐标 %.0fs 前·定位未跟上" % _age
    # ★ F280：坐标钉住不动必须写在脸上，不许和"实时跟上"一个长相。
    if pos.get("stall"):
        extra += "｜坐标已 %.0fs 没变化·定位没在更新" % float(pos.get("stall_s") or 0.0)
    return "%s (%.0f, %.0f)%s%s" % (who, pos["x"], pos["y"], tail, extra)


def status_text():
    """UI 用：当前定位链路状态。

    2026-12-08 老板反馈「双击打开提示 AP 不可用」——状态栏不再出现"离线/不可用"
    这种像故障的说法，改成只说链路能不能出坐标：
      本地刚出过坐标      → "定位 本地视觉（Ns 前出坐标）"
      本地暂时没出坐标    → "定位 本地视觉（待出坐标：小地图要在已采集过的区域）"
    """
    age = time.time() - _LOCAL_OK[0]
    # ★ F280：解释器装错（缺 numpy/cv2）时直说，别再显示"待出坐标"这种像是
    #   雾天/遮挡的说法，否则永远查不到真正原因。
    _vok, _vwhy = vision_ok()
    if not _vok:
        return ("定位 本进程无视觉能力（%s）：界面解释器不对，只能回读别的进程写的旧坐标"
                % _vwhy)
    if _LOCAL_OK[1] is not None and age < 60:
        return "定位 本地视觉（%ds 前出坐标）" % int(age)
    # 待出坐标时把内置模板匹配的真实失败原因带出来（Tracker 状态 / 可视 / clean / 投票分数），
    # 否则日志只有一句"要在已采集过的区域"，看不出是雾、遮挡还是追踪门限。
    tail = ""
    try:
        import mapcore_locate as _MC
        tail = "｜" + _MC.status_text()
    except Exception:
        pass
    # ★ F342：界外剔除必须在状态栏留痕，否则老板只看到"待出坐标"，
    #   分不清是雾/遮挡、Tracker 丢了，还是定位漂到红线外被新规则丢掉了。
    _eh, _ewhy = edge_hit()
    if _eh is not None:
        tail += "｜界外点已剔除 %.0fs 前：%s" % (_eh, _ewhy)
    _rl, _rwhy = edge_relax()
    if _rl and (time.time() - _rl) < 120:
        tail += "｜安全阀放行：%s" % _rwhy
    return "定位 本地视觉（待出坐标：小地图要在已采集过的区域%s）" % tail


def last_local_ok():
    """最近一次本地定位成功的 (位置, 距今秒数)，供 sparkle_watch 记录来源。"""
    if _LOCAL_OK[1] is None:
        return None, None
    return _LOCAL_OK[1], time.time() - _LOCAL_OK[0]


if __name__ == "__main__":
    import sys
    if "--local" in sys.argv:
        p = read_local(force=True)
    else:
        p = get_pos()
    print(describe(p))
    print(json.dumps(p, ensure_ascii=False, default=str))
