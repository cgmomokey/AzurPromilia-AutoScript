# -*- coding: utf-8 -*-
"""mapcore_locate —— 把内置 mapcore 的 Matcher/Tracker 接进助手定位链。

2026-12-08（老板口径，〇I 铁律的落地实现）：
    地图与定位全部内置在 `fly_sweep/mapcore/`，**不允许**启 APbetterMap.exe、不允许连
    127.0.0.1:8765、不允许运行期读 `J:\\GAL\\APbetterMap-*`。所以定位能力必须来自
    `mapcore/bsm`：calibrate（找小地图圆）+ locator.Matcher（多尺度归一化模板匹配）
    + mapdata（地图金字塔）。

为什么之前"本地视觉"定位不到（已实测确认）：
    旧 `nav_locate` 只有 3 张小地图截图做 SIFT 特征库，落地帧几何基本正确，但内点 4/散布
    0.244 略低于门槛（5 / 0.28），被判"无坐标"。而内置 Matcher 走的是 AP 同一套模板匹配，
    同一张落地帧命中 fls (3328,6558) score=0.82 margin=0.24 —— 与真值（融冬湖门）相距
    353px。定位能力一直都在，只是没接上。

坐标口径：Matcher 返回 8192 尺度的 lng/lat，与 locate_source.WORLD_SIZE = 8192 同域，
和 tp_truth.json 的 `lng/lat = 3.2768*world + 2129.92` 完全一致，**无需换算**。

2026-12-08 二次修正（实测：单帧裸搜仍会掉坐标）：
    切回 fls 后主链一度报 `匹配不达标 score=0.948 margin=0.011` —— 分数很高但 margin 极低，
    单帧 global_search 无法自证"这帧唯一"，于是被判无坐标。这不是算法不行，是**没用 Tracker**。
    现在 read_frame 走内置 `bsm.locator.Tracker` 状态机（与 AP 的 `replay()` 同序）：
        fix, state, mode = tracker.step(small, now)
        必要时 matcher.global_search(SCALES → WIDE_SCALES) 投票，再 tracker.verify_search 验证
    Tracker 自带 paired / temporal（3 样本 2 秒）/ strong 三级确认与 local 连续追踪，
    单帧 margin 小不再直接判死；锁定后每帧 local 追踪只要 0.03~0.05s。
    实测同一位置连续 5 次 read_local 全部命中 fls(3330,6560)（AP 时代同源结果）。
"""
import math
import os
import sys
import threading
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
_STATE = {"maps": None, "matcher": None, "err": None, "frames": 0, "hits": 0, "last": None}
_LOCK = threading.Lock()
_TRACK = {"tr": None, "tr_loose": None}   # F276：strict / 界面跟随(loose) 各用一个 Tracker

# ★ F279（2026-12-14）：界面跟随（loose）输出可信下限。
#   实测 `temp\f278_replay.txt`：带 ESC 菜单的世界帧上，loose 通道给出了
#   `(3434,1322) score=0.400 margin=0.000 low_conf=False` —— 分数只有 0.40，却因为
#   `low_conf` 只在「loose_lock 存在」时才置位而被打成"高置信"，于是这条假坐标会被
#   `_read_mapcore` 写进 `_LOCAL_OK` 与 `live_pos`，跨进程共享给界面和主循环。
#   界面拿到的就是"出现一个代表玩家的指针，然后再也不动"。
#   loose 通道出坐标至少要过 locator 的 TRACK_SCORE（0.47，本机 local 追踪的下限）；
#   不到这个分就当作"未出坐标"，绝不把低分点当可信点抛出去。
#   strict 链路一个字节没动：主循环、点击/传送决策、闪光判定仍走它自己的严格门限。
LOOSE_MIN_SCORE = 0.47

# ★★ F300（2026-12-16 老板「定位暂盲」）：
#   现场日志形态 `Tracker=搜索中 可视=True 可用=True 锚龄=60.9s 票=xysg(962,2458)0.533/0.008`，
#   锚龄一路涨到 79.8s 仍出不来坐标，"试 157 帧 / 中 5"。这不是画面不行（可视/可用都为
#   True），而是 Tracker 的搜索被两样东西夹住：
#     ① `try_last_region=True` 时 `search_region` 退化成 `last_fix.region` —— 人早飞出那块了，
#        还一直只在那一块里投票，等于永远搜不到；
#     ② 全局搜索失败后 `global_interval` 逐次翻倍（1s → 2s → 4s 封顶），搜索越搜越稀，
#        中间几十帧全在拿"更稀的一次搜索"赌。
#   现在锚龄超过 ANCHOR_UNLOCK_S 就**解除区域束缚 + 强制一次全图搜索 + 复位搜索间隔**，
#   限频 ANCHOR_UNLOCK_COOL，并保留 ANCHOR_UNLOCK_KEEP_S 的全图窗口，之后按需恢复本图范围。
#   只改"搜哪、多久搜一次"；搜索阈值 / verify_search 门限 / 锁定条件一个字没动。
ANCHOR_UNLOCK_S = 25.0        # s：锚龄超过此值 → 解除 last_region 束缚，强制全图搜索
ANCHOR_UNLOCK_COOL = 5.0      # s：两次"解锁全图"的最小间隔
ANCHOR_UNLOCK_KEEP_S = 30.0   # s：解锁后保持全图搜索的时长（期满按需恢复本图范围）
_ANCHOR_UNLOCK = {}   # 按 strict / loose 分槽：{"t": 上次解锁时刻, "n": 次数, "until": 全图窗口期末}

# ══════════════════════════════════════════════════════════════════════════
# ★ F251（2026-12-12 老板：「索引，补上，实机测试全部交你了」）
#   丢锁兜底探针 —— AA 官方导航库单帧定位 → 恒定平移校正 → 回灌 Tracker。
#
#   依据（fly_sweep/output/真实节奏定位测试_20261212.md，真机 1600x900）：
#     · 丢锁态 mapcore 0/6 命中，且每帧白烧 2.2s（mean 2262.9ms）；
#     · 同一画面 AA 单帧 8/8 命中（inl 25~26/28~29、cov≈0.54、err≈0.25~0.30）；
#     · AA 定位后按恒定偏移平移、lock() 回灌 Tracker，随后 mapcore 6/6 秒级
#       tracking（mean 9.6ms / p50 9.1ms），与原生实测点偏差 dx=0.4 dy=-1.2。
#
#   所以 AA 只当"丢锁后的一根火柴"，**不替换 mapcore**：
#     · 只在 mapcore 自己没出坐标时尝试；出真锁的帧照旧走原生链路，零额外成本；
#     · 探针限速 AA_FB_MIN_INTERVAL，避免丢锁期间每次主循环都烧 1~2s；
#     · 结果先按恒定平移换算到 mapcore 坐标系，再 lock() 回灌，下一帧起由
#       mapcore 自己出真锁坐标；本帧返回值标 via="aa_fallback" 供上层区分；
#     · 平移只有 xysg / fls 有实测（AA世界 - 项目系 恒定偏移），xll 无实测
#       → 不注入、不冒充坐标（宁可不给，也不给会撞墙的坐标）。
#
#   红线不破：库全部内置在 data/nav/*-features.bin，运行时不读
#   J:\GAL\AzurAssistant 下任何路径，也不启动 APbetterMap、不连 8765。
# ══════════════════════════════════════════════════════════════════════════
AA_FB_ENABLE = os.environ.get("FLY_AA_FALLBACK", "1") != "0"   # 置 0 可整体关闭
AA_FB_PREWARM = os.environ.get("FLY_AA_PREWARM", "1") != "0"   # 后台预加载 AA 索引
AA_FB_MIN_INTERVAL = 8.0        # 两次探针最小间隔（秒）
# 质量门：单看内点数会误杀。真机实测同一引擎在不同地形差 18~26 内点，
# 但换算后与 mapcore 原生点只差 1.3px（inl=18/cov=.44/err=.21 的帧）。
# 所以"内点数"只做粗筛，真正的抗伪匹配靠 median_error（几何残差）+
# 首选对次选的内点优势倍数（伪峰通常两个候选内点接近）。
# 质量门：内点数不能当硬门。真机实测同一地点 AA 内点会停在 12~20（地形纹理决定），
# 但残差极小、坐标 8/8 帧完全一致，换算后与 mapcore 原生点只差 1~2px。
# 所以内点数只做粗筛，抗伪匹配靠 median_error（几何残差）+ 首选对次选的内点优势。
AA_FB_MIN_INLIERS = 10          # 粗筛；伪匹配通常 <8 且残差大
AA_FB_MIN_COVERAGE = 0.35
AA_FB_MAX_ERR = 0.60            # 中位残差 px：真匹配实测 0.14~0.31，伪匹配置信差
AA_FB_MIN_ADVANTAGE = 1.25      # 首选内点 / 次选内点 的最小倍数
AA_FB_JUMP_MAX = 1500.0         # 位移合理性：与 30s 内旧锚距离上限（8192 系）
AA_FB_JUMP_MAX_AGE = 30.0       # 旧锚超过这么久就不做位移校验
AA_FB_SEED_SCALE = 1.70         # 回灌 Tracker 时用的 mapcore 尺度（tracking 常态）
AA_FB_SCORE_DENOM = 30.0        # score 字段只做内点归一化展示，不是 mapcore 分数

# AA 世界坐标 - 项目 mapcore 坐标（8192 参考系恒定偏移，V4 多位置实验 + xysg 复核）
AA_FB_DELTA = {"xysg": (65.0, 57.5), "fls": (65.4, 58.5)}
# mapcore 区域键 ↔ AA 地图名
AA_FB_REGION_CN = {"xysg": "新芽山谷", "fls": "弗利斯城邦", "xll": "夏露露村"}
AA_FB_NAME_REGION = {v: k for k, v in AA_FB_REGION_CN.items()}

_AA_FB = {"cat": None, "err": None, "tries": 0, "hits": 0, "seeds": 0,
          "last_try": 0.0, "last_ms": 0.0, "last": None, "last_seed": None}


def _ensure():
    """把内置 mapcore 放进 sys.path 并构建 Matcher（首次约 0.9s，之后常驻）。"""
    if _STATE["matcher"] is not None:
        return _STATE["matcher"]
    with _LOCK:
        if _STATE["matcher"] is not None:
            return _STATE["matcher"]
        import map_home
        map_home.ensure_path()
        import bsm.mapdata as md
        from bsm.locator import Matcher
        maps = {k: md.MapData(k) for k in md.REGIONS}
        _STATE["maps"] = maps
        _STATE["matcher"] = Matcher(maps)
        return _STATE["matcher"]


def _maps():
    _ensure()
    return _STATE["maps"]


def _tracker(region=None, loose=False):
    """内置 Tracker 常驻单例：首次全局搜索锁定后，后续帧走 local/continuity 连续追踪。

    ★ F276：strict 与 loose 必须是两个独立实例。
      界面跟随允许低 margin 票入池（loose），一旦两者共用同一个 Tracker，loose 锁上的
      低置信锚点会被后续严格调用（闪光登记 / fly_sweep 点击与传送决策）当成"已锁定的
      追踪结果"直接继承 —— 等于绕过严格门限，把闪光点标到错误坐标上。
      分开实例后：界面自用宽松锚点，严格链路永远从自己的严格搜索走。
    """
    key = "tr_loose" if loose else "tr"
    tr = _TRACK.get(key)
    if tr is None:
        from bsm.locator import Tracker
        tr = Tracker(_ensure(), region)
        _TRACK[key] = tr
        # F251：定位链一旦跑起来就在后台把 AA 索引读好。
        # 否则真丢锁那一刻才去加载，会把"2s 白烧 + 1.9s 冷启动"叠成三四秒。
        if AA_FB_PREWARM:
            try:
                warmup_aa(block=False)
            except Exception:
                pass
    return tr


def reset_tracker():
    """丢掉追踪锚点（传送/切图后想强制重新全局搜索时用）。"""
    _TRACK["tr"] = None
    _TRACK["tr_loose"] = None


# ★★ F349（2026-12-20 老板「裁剪该按固定圆做，检测只该当健康检查用；健康检查
#   失败也不许换位置」）：
#   小地图在画布上的位置是**死的**，`bsm.calibrate.prior_circle(1600,900)` =
#   (120.42, 102.96, 76.95)，与真机自动标定输出 (120.4486, 102.9222, 76.8795)
#   差不到 0.1px —— 检测对裁剪**没有任何位移收益**，只在模板/天空纹理不足时多花
#   27 候选 ridge + lstsq 的 CPU，还会给出漂移圆或直接失败。
#   旧逻辑检测失败后切到 nav layout 固定圆 (144,125,r80)：x+23.55、y+22.08、半径+3.05，
#   裁出来的小地图整体错位 20 多像素，等于把错位的图喂给 Matcher/Tracker →
#   "定位丢失 108s" 的真实起点就在这里。
#   现在：**永远返回固定先验圆**；检测降级为健康检查（限频，只写状态，不参与裁剪），
#   检测失败或漂移都不换位置，how 恒为 "fixed"。
F349_FIXED_CIRCLE = True        # 固定圆优先总开关（留作回退：False 时走旧 detect 分支无意义，仅标记）
CIRCLE_HEALTH_PERIOD = 8.0      # 健康检查最小间隔（秒），免得每帧白烧一次标定
CIRCLE_HEALTH_DRIFT = 0.12      # 检测圆允许偏差（按半径归一），超了只记"漂移"不改裁剪
CIRCLE_HEALTH = {"ok": None, "how": "init", "det": None, "drift": None,
                 "ts": 0.0, "n": 0, "why": ""}


def _fixed_circle(width, height):
    """F349：固定先验圆（按实际帧尺寸等比，不是写死 1600x900 的像素）。"""
    from bsm.calibrate import prior_circle
    cx, cy, radius = prior_circle(int(width), int(height))
    return float(cx), float(cy), float(radius)


def circle_health():
    """F349：小地图圆健康状态（只读快照，供诊断/界面显示）。"""
    return dict(CIRCLE_HEALTH)


def _circle_health(frame, client_size, fixed):
    """F349：检测只做健康校验 —— 失败/漂移只记状态，绝不改裁剪位置。"""
    now = time.time()
    last = CIRCLE_HEALTH.get("ts") or 0.0
    if last and (now - last) < CIRCLE_HEALTH_PERIOD:
        return
    CIRCLE_HEALTH["ts"] = now
    CIRCLE_HEALTH["n"] = int(CIRCLE_HEALTH.get("n") or 0) + 1
    try:
        from bsm.calibrate import detect_minimap, prior_distance
    except Exception as e:
        CIRCLE_HEALTH.update({"ok": False, "how": "import-error", "drift": None,
                              "why": "%s: %s" % (type(e).__name__, e)})
        return
    det = None
    try:
        det = detect_minimap(frame, client_size or (frame.shape[1], frame.shape[0]))
    except Exception as e:
        CIRCLE_HEALTH.update({"ok": False, "how": "probe-error", "drift": None,
                              "why": "%s: %s" % (type(e).__name__, e)})
        return
    if not det:
        CIRCLE_HEALTH.update({"ok": False, "how": "detect-fail", "det": None,
                              "drift": None, "why": "检测无输出（纹理不足），固定圆不变"})
        return
    c = (float(det[0]), float(det[1]), float(det[2]))
    try:
        drift = float(prior_distance(c, fixed))
    except Exception:
        drift = None
    CIRCLE_HEALTH["det"] = tuple(round(v, 3) for v in c)
    CIRCLE_HEALTH["drift"] = None if drift is None else round(drift, 3)
    if drift is not None and drift > CIRCLE_HEALTH_DRIFT:
        CIRCLE_HEALTH.update({"ok": False, "how": "detect-drift",
                              "why": "检测圆偏离固定圆 %.3f×半径（不采用，固定圆不变）" % drift})
    else:
        CIRCLE_HEALTH.update({"ok": True, "how": "detect-ok", "why": ""})


def _circle(frame, client_size=None):
    """小地图圆＝固定先验圆（F349）。检测只当健康检查，失败不换位置。"""
    h, w = frame.shape[:2]
    cx, cy, radius = _fixed_circle(w, h)
    _circle_health(frame, client_size, (cx, cy, radius))
    return cx, cy, radius, "fixed"


def frame_from_client(frame, client_size=None):
    """客户区整帧 → mapcore 的 310x290 小地图帧（圆对齐 CENTER/RADIUS）。"""
    from bsm.calibrate import roi_bounds, crop_roi
    from bsm.locator import normalized
    got = _circle(frame, client_size)
    if not got:
        return None, None
    cx, cy, radius, how = got
    frame = normalized(crop_roi(frame, roi_bounds(cx, cy, radius)))
    return frame, (cx, cy, radius, how)


def read_frame(frame, client_size=None, region=None, wide=True, loose=False):
    """内置 Matcher 定位一帧。可信才返回 dict，不可信返回 None（不猜）。

    参数
        frame       客户区 BGR 整帧（不是小地图裁剪图）
        client_size (宽, 高)，缺省按帧尺寸
        region      已知区域键（fls/xysg/xll）时只搜该区，省时间；None 则全区投票
        wide        SCALES 不过门槛时是否扩到 WIDE_SCALES 再试一次
        loose       F276：允许低 margin 高分的票入池做时间一致性累积（界面跟随用）。
                    锁定仍必须 strong / paired / temporal 三选一；主循环与点击决策保持默认 False。
    """
    if frame is None or getattr(frame, "shape", (0,))[0] == 0:
        return None
    t0 = time.time()
    # ★ F341（2026-12-19 老板「fls 的时候识别里放弃 xysg」）：
    #   调用方没给范围时不再直接全区投票 —— 只要 zone_lock 里有**硬锁**
    #   （门级确认/进图双判据/map_name/on-landed 写下的锁），就把搜索范围收到锁区。
    #   两张大地图坐标系完全重叠，全区投票就是 fls 帧被投成 xysg 的物理原因；
    #   这里不动算法与阈值，只是不让它跨图投票。软锁不采信（软锁本身可能是判错的那一方）。
    _hw_zone = None
    try:
        import zone_lock as _ZL
        _hw_zone = _ZL.hard_zone()
    except Exception:
        _hw_zone = None
    if region is None and _hw_zone:
        region = _hw_zone
    try:
        matcher = _ensure()
        from bsm.locator import SCALES, WIDE_SCALES, GLOBAL_SCORE, GLOBAL_MARGIN
        from bsm.locator import STRONG_SCORE as STRONG_SCORE_LOCAL
        from bsm.locator import STRONG_MARGIN as STRONG_MARGIN_LOCAL
        from bsm.locator import CROSS_SCALE_PX
        try:
            from bsm.locator import SEARCH_INTERVAL as SEARCH_INTERVAL_LOCAL
        except Exception:
            SEARCH_INTERVAL_LOCAL = 1.0        # 与 locator.py L247 同值，仅作兜底
    except Exception as e:
        _STATE["err"] = repr(e)
        return None

    small, circle = frame_from_client(frame, client_size)
    if small is None:
        _STATE["err"] = "小地图检测失败"
        return None

    # ★ 2026-12-08（老板口径）：不再每帧裸跑 global_search 单帧判生死。
    #   改用内置 Tracker（locator.py 的定位状态机，AP 的 replay 就是喂它）：
    #   先 step() 做可见性/雾/clean 判定与连续追踪；只有没锁上（或只是临时定位）且到了
    #   搜索时间，才按 SCALES → WIDE_SCALES 全局投票，再交 verify_search 验证。
    #   好处：单帧"纹理重复 → margin 极小"不再直接判无坐标——连续两帧位置一致
    #   （Tracker 的 paired）或三样本时间一致就认；锁定后走秒级 local 连续追踪。
    tr = _tracker(region, loose=bool(loose))
    tr.loose = bool(loose)      # F276：本帧是否允许低 margin 票入池累积时间一致性证据
    tr.cross = False           # F276：双尺度互证是"本帧"结论，每帧重置，不许跨帧残留
    now = time.time()
    _STATE["frames"] += 1
    # ★ F300（2026-12-16 老板「定位暂盲」）：锚龄过老 → 解除区域束缚 + 强制全图搜索（限频）。
    #   放在 tr.step() 之前，是为了让本帧的 search_due 立刻吃到"强制搜索"的标记，
    #   否则要再等一个 global_interval（最多 4s）才轮得到搜一次。
    _unlock_txt = ""
    _au = _ANCHOR_UNLOCK.setdefault("loose" if loose else "strict",
                                    {"t": 0.0, "n": 0, "until": 0.0})
    try:
        _aft = getattr(tr, "confirmed_fix_time", None)
        if _aft and (now - float(_aft)) >= ANCHOR_UNLOCK_S:
            # ★ F341（2026-12-19）：硬锁在案时**禁止**解锁。
            #   F300 的解绑是"锚老了就放开全图搜"的自救，但两张图坐标重叠，
            #   一放开就会把 fls 的帧投票成 xysg —— 正是老板这次要根治的乱跳。
            #   硬锁意味着「门级/双判据已经确认过人在哪张图」，此时宁可暂时不出坐标
            #   （上层显示"待出坐标"，不点击/不传送，F340 红线口径），也不许跨图定位。
            #   真要换图，由传送链写新的硬锁或 invalidate 解锁，不靠锚龄猜。
            if _hw_zone and region == _hw_zone:
                _unlock_txt = "，锚龄%.0fs 但硬锁=%s → 禁止解锁全图搜索" % (
                    now - float(_aft), _hw_zone)
                _STATE["unlock_blocked"] = {"ts": now, "zone": _hw_zone,
                                            "anchor_age": now - float(_aft)}
            elif now - float(_au.get("t") or 0.0) >= ANCHOR_UNLOCK_COOL:
                _au["t"] = now
                _au["n"] = int(_au.get("n") or 0) + 1
                _au["until"] = now + ANCHOR_UNLOCK_KEEP_S
                tr.region = None               # 解除本图/上块束缚 → search_region 回全图
                tr.try_last_region = False     # 不许再退化成 last_fix.region
                tr.global_interval = SEARCH_INTERVAL_LOCAL   # 搜索间隔复位（原来已翻倍到 4s）
                tr.next_global = -math.inf     # 本帧立刻搜
                _unlock_txt = "，锚龄%.0fs→解除区束缚全图搜索#%d" % (
                    now - float(_aft), _au["n"])
                _STATE["unlock"] = {"ts": now, "n": _au["n"],
                                    "anchor_age": now - float(_aft),
                                    "chan": ("loose" if loose else "strict")}
                # 本模块不持有日志句柄：解锁事件落 _STATE["unlock"]，
                # fly_sweep / 界面侧的"未出坐标"原因串会一并带出来（见 _STATE["err"]）。
        elif (region is not None and getattr(tr, "region", None) is None
              and now >= float(_au.get("until") or 0.0)):
            # 全图窗口期满：只有在 Tracker 的锚点本就属于本图（或还没锚点）时才恢复范围限定，
            # 否则说明人真的在别的图，恢复限定等于又把搜索锁死。
            _fr2 = getattr(getattr(tr, "confirmed_fix", None), "region", None)
            if _fr2 in (None, region):
                tr.region = region
                tr.try_last_region = True
                tr.next_global = -math.inf
    except Exception as _e2:
        _unlock_txt = ""
        _STATE["err"] = "锚龄解锁异常 %r" % (_e2,)
    try:
        fix, state, mode = tr.step(small, now)
    except Exception as e:
        _STATE["err"] = "Tracker 异常 %r" % (e,)
        return None
    searched = ""
    vote_txt = ""
    cross_txt = ""
    vote = None          # F188（A 项兜底）：失败路径也要把投票候选留住，否则上层只有"未出坐标"
    if (not fix or tr.provisional) and tr.matchable and tr.search_due(now):
        scope = tr.search_region
        # ★ F341：硬锁在案时，scope 不论来自 Tracker 的 last_fix.region 还是 None（全区），
        #   一律收到锁区。这是最后一道「不许跨图投票」的闸 —— F300 解锁、last_fix 残留、
        #   调用方传 None 三条路都汇到这里。
        if _hw_zone and scope != _hw_zone:
            scope = _hw_zone
        tr.cross = False          # F276：双尺度互证是"本帧"结论，每帧重置，不许跨帧残留
        try:
            scales_vote = matcher.global_search(small, SCALES, scope, clean=tr.prepared_clean)
            vote = scales_vote
            searched = "SCALES"
            alt = None
            if wide and (vote is None or vote.score < GLOBAL_SCORE
                         or vote.margin is None or vote.margin < GLOBAL_MARGIN):
                alt = matcher.global_search(small, WIDE_SCALES, scope, clean=tr.prepared_clean)
                if alt is not None and (vote is None or alt.score >= vote.score + .01):
                    vote, searched = alt, "WIDE"
            # ★ F276（2026-12-14 老板「UI 地图指针出现后就不动」根因）：
            #   SCALES 与 WIDE_SCALES 是两套独立尺度集合。同一帧两边各自独立投票却收敛到
            #   同一点，说明 margin 小是"纹理重复、次佳峰同分"，不是"匹配错位"。
            #   实测：SCALES xysg(7840,1030)m=.0099 / WIDE xysg(7850,1032)m=.0157，相距 10.2px。
            #   该证据只经 tr.cross 交给 Tracker，且 Tracker 内部一律 `self.loose and` 才生效，
            #   所以严格链路（fly_sweep 主循环 / 闪光登记 / 点击 / 传送）行为零变化。
            if (scales_vote is not None and alt is not None
                    and str(getattr(scales_vote, "region", "")) == str(getattr(alt, "region", ""))
                    and min(float(scales_vote.score), float(alt.score)) >= GLOBAL_SCORE
                    and scales_vote.margin is not None and alt.margin is not None
                    and math.hypot(alt.x - scales_vote.x, alt.y - scales_vote.y) <= CROSS_SCALE_PX):
                tr.cross = True
                cross_txt = "，双尺度互证(距%.0fpx)" % math.hypot(
                    alt.x - scales_vote.x, alt.y - scales_vote.y)
            if vote is not None:
                vote_txt = " 票=%s(%.0f,%.0f)%.3f/%s" % (
                    vote.region, vote.x, vote.y, vote.score,
                    "—" if vote.margin is None else "%.3f" % vote.margin)
                got = tr.verify_search(vote, small, now, now, scope)
                if got is not None:
                    fix, state, mode = got, "已定位", mode or "search"
        except Exception as e:
            _STATE["err"] = "全局搜索异常 %r" % (e,)
    if not fix:
        # 失败原因写全：Tracker 状态 + 小地图可见性 + clean 可用性 + 投票分数，
        # 否则上层日志只有一句"未出坐标"，排障时只能靠猜。
        _STATE["err"] = "未出坐标（Tracker=%s 可视=%s 可用=%s 锚龄=%s%s%s%s%s）" % (
            state or "无状态",
            getattr(tr, "visible", None), getattr(tr, "matchable", None),
            ("%.1fs" % (now - tr.confirmed_fix_time)) if getattr(tr, "confirmed_fix_time", None) else "无",
            "" if not searched else "，%s 搜索未过" % searched,
            vote_txt, cross_txt, _unlock_txt)
        # ★ F188（2026-12-09 老板 A 项）：坐标没通过门限，但"投给了哪个区"往往是准的
        #   （实测失败形态是 `票=xysg(962,2458)0.533/0.008`：区域对、margin 太小）。
        #   这里只把候选记下来，**不冒充坐标**；是否敢拿来切图由 locate_source.read_region_hint 决定。
        try:
            if vote is not None and getattr(vote, "region", None):
                _STATE["vote"] = {"region": str(vote.region),
                                  "x": float(vote.x), "y": float(vote.y),
                                  "score": float(vote.score),
                                  "margin": (-1.0 if vote.margin is None else float(vote.margin)),
                                  "scale": searched or "", "ts": now}
            else:
                _STATE["vote"] = None
        except Exception:
            _STATE["vote"] = None
        # ★ F251（2026-12-12）：丢锁兜底。mapcore 自己出不了坐标时才让 AA 探针出场。
        #   它给的是"火柴"不是真锁：本帧返回一根可用坐标（via=aa_fallback），
        #   同时已把点回灌 Tracker，下一帧起由 mapcore 自己出原生精度坐标。
        #   探针限速 + 质量门在 aa_probe 内部，失败静默 —— 兜底不许影响主链语义。
        try:
            fb = aa_probe(frame, client_size, region, seed=True)
        except Exception as e:
            fb = None
            _AA_FB["err"] = "兜底探针异常 %r" % (e,)
        if fb:
            _AA_FB["hits"] += 1
            fb["ms"] = int((time.time() - t0) * 1000)
            fb["state"] = "AA兜底（mapcore 未出坐标）"
            return fb
        return None

    hd = None
    # ★ F341 出口闸：连续追踪路径（没走搜索）也可能带着别区的锚点出来。
    #   硬锁在案时，凡不是锁区的结果一律不出坐标 —— 上层按「待出坐标」处理，
    #   不点击/不传送（F340 红线口径），绝不拿错图坐标去动键鼠。
    if _hw_zone and str(getattr(fix, "region", "") or "") not in ("", _hw_zone):
        _STATE["err"] = ("硬锁=%s，追踪结果属于 %s → 不采信" %
                         (_hw_zone, getattr(fix, "region", None)))
        return None
    try:
        from bsm.heading import estimate_heading
        hd = estimate_heading(small)
    except Exception:
        hd = None
    _STATE["hits"] += 1
    # ★ F279：loose（界面跟随）出坐标前先过可信下限；strict 一律不经过这里。
    if loose and float(fix.score) < LOOSE_MIN_SCORE:
        _STATE["err"] = ("低分追踪已丢弃（score=%.3f < %.2f，未出坐标；"
                         "防止界面画出不动的假指针）" % (float(fix.score), LOOSE_MIN_SCORE))
        return None
    margin = -1.0 if fix.margin is None else float(fix.margin)
    # F276：非强证据锁（loose 入池后靠 paired/temporal 拿到的坐标）单独打标，
    #       界面要显式提示"低置信·时间一致"，任何点击/传送决策仍按严格门限重判。
    ll = getattr(tr, "loose_lock", None)
    low_conf = bool(ll) and not (
        float(fix.score) >= STRONG_SCORE_LOCAL and margin >= STRONG_MARGIN_LOCAL)
    out = {"fix": True, "source": "mapcore", "x": float(fix.x), "y": float(fix.y),
           "ts": time.time(),
           "heading": hd, "region": fix.region,
           "map_name": (getattr(fix, "region", None) or "-"),
           "score": round(float(fix.score), 3), "margin": round(margin, 3),
           "scale": round(float(fix.scale), 2), "circle": circle,
           "circle_health": circle_health(),   # F349：检测只当健康检查，不参与裁剪
           "mode": mode, "state": state, "provisional": bool(tr.provisional),
           "loose": bool(loose), "low_conf": low_conf,
           "evidence": (dict(ll) if ll else None),
           "ms": int((time.time() - t0) * 1000),
           "why": "内置模板匹配 %s score=%.3f margin=%s 圆=%s%s" % (
               mode or "search", fix.score,
               "—" if fix.margin is None else "%.3f" % fix.margin, circle[3],
               ("｜低置信·时间一致(%s)" % (ll.get("via") or "")) if low_conf else ""),
           "err": None}
    _STATE["last"] = out
    _STATE["err"] = None
    _STATE["vote"] = None            # 出了真坐标就不需要区域兜底了
    return out


def last_ok():
    """最近一次成功的定位结果与距今秒数（给节流/复用用）。"""
    d = _STATE["last"]
    if not d:
        return None, None
    return d, time.time() - float(d.get("ts") or 0)


def last_vote(max_age=30.0):
    """F188：最近一次"没出坐标但投了票"的区域候选 (vote, 距今秒数)。

    与 last_ok() 的区别：last_ok 只给通过门限的真坐标；本函数给**区域级弱判据**，
    坐标不可信（margin 常 0.00x），只能用来决定"该看哪张图"。近期没有候选返回 (None, None)。
    """
    v = _STATE.get("vote")
    if not v:
        return None, None
    age = time.time() - float(v.get("ts") or 0)
    if age > max_age:
        return None, age
    return v, age


def _aa_catalog():
    """懒加载 AA 官方导航库（内置 data/nav，首次约 1.9s，之后常驻）。

    失败返回 None 并记错误，**不抛异常** —— 兜底链自己坏掉不许拖垮主定位链。
    """
    if _AA_FB["cat"] is not None:
        return _AA_FB["cat"]
    try:
        import nav_locate
        _AA_FB["cat"] = nav_locate.get_catalog()
        _AA_FB["err"] = None
    except Exception as e:
        _AA_FB["err"] = "AA 库加载失败 %r" % (e,)
        return None
    return _AA_FB["cat"]


def warmup_aa(block=False):
    """预加载 AA 兜底库（可选）：避免丢锁那一刻再付 1.9s 冷启动。

    block=False 时起后台线程加载，失败静默；返回是否已就绪。
    """
    if not AA_FB_ENABLE:
        return False
    if _AA_FB["cat"] is not None:
        return True
    if block:
        return _aa_catalog() is not None
    threading.Thread(target=_aa_catalog, daemon=True).start()
    return False


def _seed_tracker(region, x, y, now=None, score=0.95):
    """把 AA 兜底点回灌成 Tracker 锚点：下一帧起由 mapcore 自己 tracking。

    只用公开入口 lock()：它会同时写 last_fix / anchor，并（非 provisional 时）
    写 confirmed_fix —— 正是 step() 起锚续跟踪所需。先 lose() 把丢锁残留清干净，
    避免出现"锚是新的、候选是旧的"半新半旧状态。
    """
    try:
        from bsm.locator import Fix
        tr = _tracker(region)
        now = time.time() if now is None else now
        tr.lose(preserve_global=False)
        tr.provisional = False
        tr.matchable = True
        tr.region = region
        fix = Fix(region=region, x=float(x), y=float(y),
                  scale=float(AA_FB_SEED_SCALE), score=float(score), margin=float(score))
        tr.lock(fix, now)
        _AA_FB["seeds"] += 1
        _AA_FB["last_seed"] = {"region": region, "x": float(x), "y": float(y), "ts": now}
        return True, None
    except Exception as e:
        return False, repr(e)


def aa_probe(frame, client_size=None, region=None, force=False, seed=True):
    """F251：AA 官方库单帧兜底定位 → 平移校正 → 回灌 Tracker。

    入参：客户区 BGR 整帧（**不是**小地图裁剪图）、(宽,高)、已知区域键。
    返回：换算到 mapcore 系的可信坐标 dict（带 via="aa_fallback"），否则 None。

    只在 mapcore 自己出不了坐标时由 read_frame 调用；也可被上层单独 force 探针。
    可信门用 AA 的**绝对质量度量**（inliers / coverage / median_error），不碰
    margin —— 实测 mapcore 丢锁时 margin 常为 0.000~0.001，拿它判等于没判。
    """
    if not AA_FB_ENABLE:
        return None
    if frame is None or getattr(frame, "shape", (0,))[0] == 0:
        return None
    now = time.time()
    if not force and (now - _AA_FB["last_try"]) < AA_FB_MIN_INTERVAL:
        return None
    cat = _aa_catalog()
    if cat is None:
        return None
    _AA_FB["last_try"] = now
    _AA_FB["tries"] += 1
    t0 = time.time()
    try:
        h, w = frame.shape[:2]
        cs = (float(client_size[0]) / 1600.0) if client_size else (float(w) / 1600.0)
        ids = None
        cn = AA_FB_REGION_CN.get(region or "")
        if cn:
            ids = [m.id for m in cat.maps if m.name == cn] or None
        res, _q = nav_locate_locate(frame, cat, ids, cs)
    except Exception as e:
        _AA_FB["err"] = "AA 定位异常 %r" % (e,)
        _AA_FB["last"] = {"ok": False, "why": _AA_FB["err"]}
        return None
    ms = (time.time() - t0) * 1000.0
    _AA_FB["last_ms"] = ms
    if not res:
        _AA_FB["last"] = {"ok": False, "ms": round(ms, 1), "why": "AA 未匹配到地图"}
        return None

    info, match, world = res[0]
    inl = int(getattr(match, "inliers", 0) or 0)
    cov = float(getattr(match, "coverage", 0.0) or 0.0)
    err = float(getattr(match, "median_error", 99.0) or 99.0)
    second_inl = int(getattr(res[1][1], "inliers", 0) or 0) if len(res) >= 2 else None
    adv = None if second_inl is None else inl / float(max(1, second_inl))
    name_region = AA_FB_NAME_REGION.get(getattr(info, "name", ""))
    delta = AA_FB_DELTA.get(name_region or "")
    base = {"ok": False, "ms": round(ms, 1), "name": getattr(info, "name", ""),
            "region": name_region, "inliers": inl, "coverage": round(cov, 3),
            "median_error": round(err, 3),
            "second_inliers": second_inl, "advantage": None if adv is None else round(adv, 2),
            "world": [float(world[0]), float(world[1])]}
    if inl < AA_FB_MIN_INLIERS or cov < AA_FB_MIN_COVERAGE or err > AA_FB_MAX_ERR:
        base["why"] = "AA 质量不过门（inl=%d cov=%.2f err=%.2f）" % (inl, cov, err)
        _AA_FB["last"] = base
        return None
    if adv is not None and adv < AA_FB_MIN_ADVANTAGE:
        base["why"] = "AA 首选/次选内点过于接近（%d vs %d，倍数 %.2f<%.2f），疑伪匹配" % (
            inl, second_inl, adv, AA_FB_MIN_ADVANTAGE)
        _AA_FB["last"] = base
        return None
    if not delta:
        base["why"] = "AA 命中 %s 但该区无实测平移，不注入" % (getattr(info, "name", "") or "-")
        _AA_FB["last"] = base
        return None

    mx = float(world[0]) - float(delta[0])
    my = float(world[1]) - float(delta[1])
    # 位移合理性：该区 30s 内还有旧锚时，兜底点不能离它太远，否则判误匹配
    jump = None
    try:
        _cf = getattr(_tracker(name_region), "confirmed_fix", None)
        _cft = float(getattr(_tracker(name_region), "confirmed_fix_time", 0.0) or 0.0)
        if _cf is not None and (now - _cft) <= AA_FB_JUMP_MAX_AGE:
            jump = (((mx - _cf.x) ** 2 + (my - _cf.y) ** 2)) ** 0.5
    except Exception:
        jump = None
    if jump is not None and jump > AA_FB_JUMP_MAX:
        base.update({"why": "AA 兜底点离旧锚 %.0fpx（>%.0f），疑误匹配，不注入" % (
            jump, AA_FB_JUMP_MAX), "x": mx, "y": my, "jump": round(jump, 1)})
        _AA_FB["last"] = base
        return None
    seeded, seed_err = (False, "解读关闭")
    if seed:
        seeded, seed_err = _seed_tracker(name_region, mx, my, now)
    out = {"fix": True, "source": "mapcore_aa_fallback", "x": mx, "y": my,
           "ts": time.time(), "heading": None, "region": name_region,
           "map_name": getattr(info, "name", "") or AA_FB_REGION_CN.get(name_region),
           "score": round(min(1.0, inl / AA_FB_SCORE_DENOM), 3), "margin": 0.0,
           "scale": AA_FB_SEED_SCALE, "circle": None,
           "mode": "aa_fallback", "state": "AA兜底", "provisional": True,
           "via": "aa_fallback", "seeded": bool(seeded), "seed_err": seed_err,
           "aa": {"name": getattr(info, "name", ""), "inliers": inl,
                  "coverage": round(cov, 3), "median_error": round(err, 3),
                  "second_inliers": second_inl,
                  "advantage": None if adv is None else round(adv, 2),
                  "world": [float(world[0]), float(world[1])],
                  "delta": [float(delta[0]), float(delta[1])], "ms_aa": round(ms, 1)},
           "err": None,
           "why": ("AA 官方库单帧兜底（inl=%d cov=%.2f err=%.2f ms=%.0f）→ 平移(%+.1f,%+.1f)"
                   " → (%.1f,%.1f)%s") % (
               inl, cov, err, ms, float(delta[0]), float(delta[1]), mx, my,
               "，已回灌 Tracker" if seeded else "")}
    base.update({"ok": True, "x": mx, "y": my, "seeded": bool(seeded)})
    _AA_FB["last"] = base
    return out


def nav_locate_locate(frame, cat, ids, client_scale):
    """隔离 nav_locate 的调用点：库缺失/接口变动只影响兜底，不影响主链。"""
    import nav_locate
    return nav_locate.locate_from_frame(frame, cat, candidate_ids=ids,
                                        client_scale=client_scale,
                                        minimum_inliers=AA_FB_MIN_INLIERS)


def aa_fallback_stats():
    """兜底探针累计统计（给日志/自检看）。"""
    d = {k: _AA_FB[k] for k in ("tries", "hits", "seeds", "last_ms", "err")}
    d["enabled"] = bool(AA_FB_ENABLE)
    d["loaded"] = _AA_FB["cat"] is not None
    d["last"] = _AA_FB["last"]
    d["last_seed"] = _AA_FB["last_seed"]
    return d


def status_text():
    """一行状态，给日志用。"""
    if _STATE["err"]:
        return "内置模板匹配未出坐标（%s，试 %d 帧 / 中 %d）" % (
            _STATE["err"], _STATE["frames"], _STATE["hits"])
    return "内置模板匹配：试 %d 帧 / 中 %d" % (_STATE["frames"], _STATE["hits"])


def stats():
    return {"frames": _STATE["frames"], "hits": _STATE["hits"],
            "err": _STATE["err"], "ready": _STATE["matcher"] is not None,
            # F251：兜底探针用量，方便判"是在靠兜底续命还是原生就够"
            "fallback": {"enabled": bool(AA_FB_ENABLE), "loaded": _AA_FB["cat"] is not None,
                         "tries": _AA_FB["tries"], "hits": _AA_FB["hits"],
                         "seeds": _AA_FB["seeds"],
                         "last_ms": round(_AA_FB["last_ms"], 1), "err": _AA_FB["err"]}}


if __name__ == "__main__":
    # 自检：拿真实截图跑一遍（只读，不改任何状态文件）
    import cv2
    import numpy as np
    paths = sys.argv[1:] or [os.path.join(_HERE, "temp", "aa_失锁兜底_end.png")]
    for p in paths:
        img = cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)
        print(p, "->", read_frame(img))
    print("stats", stats())
