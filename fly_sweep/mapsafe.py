# -*- coding: utf-8 -*-
"""地图状态判定与安全开图（今天踩坑后加的）。

问题：mapstate.is_map_open() 只看左上角亮度，3D 世界里遇到暗场景（雪山/夜间/骑乘遮罩）
会把「没开图」误判成「开着图」，于是脚本以为地图在、直接截图配准 —— SIFT 只有十几个内点，
预测坐标全是垃圾，点哪都不响应。今天连续三次踩到这个坑。

做法：用「SIFT 内点数」作为唯一可信的地图判据：
  inliers >= 100  -> 真在地图上（且配准可用）
  否则依次按 M / ESC 切换，直到真的在地图上。
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import cv2
import numpy as np

import fly_sweep as F
import aa_ui
import tp_map

TMP = tp_map.TMP
VK_M = 0x4D
ESC = 0x1B
INL_OK = 100

# ★ 2026-12-10 黑窗修复（老板「弹出好多黑窗口」）：
#   本模块每次配准都要起一个 console 子进程（reg_sift.py），扫图时 1~3 秒一次。
#   console 子进程若父进程**没有控制台**（助手界面是 pythonw、或被 DETACHED 拉起），
#   Windows 会给它新建一个**可见**控制台窗口 → 满屏闪黑窗。父进程有控制台时也必须显式
#   声明不建窗口，才能保证任何启动方式下都不弹。
NO_WINDOW = 0x08000000                      # CREATE_NO_WINDOW

# ── 淡入稳定等待（F86，2026-12-07 09:41 实测后落地） ──────────────────────────
# 实测（marks/zoom_truth_20261207.json 的 fade_in 段）：关图态按 M 后 0~0.5s 画面里
# 根本没有地图内容，0.5s 起模板 top 分 0.62→0.65→0.70→0.73→0.76→0.79，1.2s 仍在升；
# 与末帧灰度差 127.8 → 24.85 → 8.49 → 3.66 → 0。渐变期内单帧锚定 = 漏检/错配，
# 而 tp_ring6.see() / tp_goto._anchor() 都是「截一张就认」，裸奔的就是拖拽与缩放之后。
# 判据取「连续两帧灰度差 < 8」：比模板分稳（不依赖 SCORE_MIN 贴身），成本只有一次
# 截图 + 缩略图相减，不跑 SIFT 子进程。
SETTLE_MIN = 0.55        # 开图/切图后先等这么久（0~0.5s 是过渡黑屏，早看没用）
SETTLE_MIN_DRAG = 0.25   # 拖拽/滚轮后先用这个下限（画面已在变，帧差会很快收敛）
SETTLE_MAX = 2.5         # 上限：到点就不再等（实测 1.2s 已基本稳定）
SETTLE_DIFF = 8.0        # 相邻两帧灰度平均绝对差阈值（0~255 标度）
SETTLE_GAP = 0.18        # 采样间隔
SETTLE_NEED = 2          # 需要连续几次达标（连续两帧 = 至少稳 0.36s）



def _fg(hwnd):
    """目标窗口是否已在前台。已在前台就别再 activate（原每次配准都固定睡 1.2s）。"""
    try:
        import ctypes
        return ctypes.windll.user32.GetForegroundWindow() == int(hwnd)
    except Exception:
        return False


def ensure_foreground():
    """调用方统一保证前台，之后所有子进程配准只做纯图像运算（REG_NO_ACTIVATE=1）。"""
    try:
        hwnd = F.find_hwnd()
    except Exception:
        return False
    if _fg(hwnd):
        return True
    try:
        F.lock_window(hwnd)
        F.activate(hwnd, 1.2)
    except Exception:
        return False
    return _fg(hwnd)


S_MIN_OK = 0.25          # 合法缩放下限（底图像素 -> 屏幕像素）


def _gray_small(path, sc=8):
    """读截图并降采样成小灰度图（用于帧差，别拿全分辨率相减）。"""
    try:
        img = tp_map.imread(path)
    except Exception:
        return None
    if img is None:
        return None
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    h, w = g.shape[:2]
    if h < sc or w < sc:
        return g
    return cv2.resize(g, (w // sc, h // sc), interpolation=cv2.INTER_AREA)


def settle(tag="settle", min_wait=None, max_wait=None, diff=None, log=None):
    """等大地图画面稳定（淡入结束）再让上层截图认图。返回实际等待秒数。

    F86 落地：开图 / 拖拽 / 缩放之后画面有约 1.2s 渐变期，渐变期内单帧锚定会漏检或错配
    （实测模板 top 分从 0.62 一路升到 0.796，贴身 SCORE_MIN=0.62）。判据用「连续两帧
    灰度平均绝对差 < 8」，比模板分稳，也不需要跑 SIFT 子进程。
    取不到截图时立即返回（不让等待逻辑把主流程搞崩）。
    """
    min_wait = SETTLE_MIN if min_wait is None else min_wait
    max_wait = SETTLE_MAX if max_wait is None else max_wait
    diff = SETTLE_DIFF if diff is None else diff
    t0 = time.time()
    if min_wait > 0:
        time.sleep(min_wait)
    prev, need = None, SETTLE_NEED
    while True:
        p = os.path.join(TMP, "settle_%s.jpg" % tag)
        try:
            F._shot(p, client=True)
        except Exception:
            return time.time() - t0
        cur = _gray_small(p)
        if cur is None:
            return time.time() - t0
        if prev is not None and prev.shape == cur.shape:
            d = float(np.mean(np.abs(cur.astype(np.int16) - prev.astype(np.int16))))
            if d < diff:
                need -= 1
                if need <= 0:
                    if log:
                        log("   [稳定] %s 帧差%.1f < %.0f，画面已稳（等待%.2fs）"
                            % (tag, d, diff, time.time() - t0))
                    return time.time() - t0
            else:
                need = SETTLE_NEED
                if log:
                    log("   [稳定] %s 帧差%.1f 仍在渐变（%.2fs）" % (tag, d, time.time() - t0))
        prev = cur
        if time.time() - t0 >= max_wait:
            if log:
                log("   [稳定] %s 到 %.1fs 上限仍未收敛，按当前帧继续" % (tag, max_wait))
            return time.time() - t0
        time.sleep(SETTLE_GAP)

S_MAX_OK = 8.0           # 合法缩放上限


# ★F431（2026-12-24 老板「为什么会传送失败，源码版本没问题的」）：
#   现场（公开版 fly_sweep\temp\fly_sweep.log）：
#     [输入权限] 已同级 High→High（UIPI 放行）
#     [底图反查] 各城邦都配不上（最高 inliers=0）→ 判不出区域
#     传送兜底：跨区前置失败（unknown）→ 不盲点传送，交上层
#   根因：公开包 F427/F428 打包清单漏了 **reg_sift.py**，`subprocess.run([python, "reg_sift.py", ...])`
#   每次都以「can't open file」失败（stderr 被 DEVNULL 吞掉），下面 `json.load` 读不到 →
#   一律 return 0 —— 缺文件被静默翻译成「inliers=0、认不出区域」。于是前置传送永远在
#   `_ensure_zone` 判区那步就退出，一个传送门都不会点，看起来就是「传送一直失败」。
#   源码版没这问题正是因为它本来就有 reg_sift.py。
#   修法：① 缺脚本时**明确报错**（只报一次，别刷屏），不再伪装成配准失败；
#         ② 发布包里必须带 reg_sift.py（打包清单同步补上）。
_REG_SIFT_WARNED = [False]


def _runfile_guard():
    """§F431：配准脚本存在性检查。缺了就把话说清楚，禁止再静默算成 0 内点。"""
    fp = os.path.join(HERE, "reg_sift.py")
    if os.path.isfile(fp):
        return True
    if not _REG_SIFT_WARNED[0]:
        _REG_SIFT_WARNED[0] = True
        try:
            print("   [F431] ✖ 安装包不完整：缺 fly_sweep\\reg_sift.py（%s）\n"
                  "          → 底图配准 / 判区 / 前置传送归位 / 传送兜底 全部不可能成功。\n"
                  "          旧版本会把「子进程起不来」静默读成 inliers=0，看着像「认不出区域」。\n"
                  "          请用完整包覆盖安装（reg_sift.py 必须随包发布）。" % HERE, flush=True)
        except Exception:
            pass
    return False


def sift(zone, tag):
    """跑一次配准，返回 (inliers, 变换, 预测点列表)。

    2026-12-06：光看内点数会把「游戏世界画面」认成大地图（3D 地形和底图有大量相似纹理，
    实测误配能出 114 内点），但那种解的缩放是退化的（s=0.000），按它算的预测点全塌到一坨，
    于是后面「点哪都没反应」。所以缩放不合法一律判为没配上，内点数归零。
    """
    # ★F431：缺 reg_sift.py 直接明说，不要用「inliers=0」冒充配准失败。
    if not _runfile_guard():
        return 0, {}, []
    jp = os.path.join(TMP, "sift_%s_%s.json" % (zone, tag))
    ensure_foreground()
    env = dict(os.environ)
    env["REG_NO_ACTIVATE"] = "1"
    subprocess.run([sys.executable, "reg_sift.py", zone, tag], cwd=HERE,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env,
                   creationflags=NO_WINDOW)
    try:
        z = json.load(open(jp, encoding="utf-8"))["z"]
    except Exception:
        return 0, {}, []
    try:
        s = float(z.get("s", 0) or 0)
    except Exception:
        s = 0.0
    if not (S_MIN_OK <= s <= S_MAX_OK):
        return 0, z, []
    return int(z.get("inliers", 0)), z, []


def preds(zone, tag):
    from icon_blob import predictions
    jp = os.path.join(TMP, "sift_%s_%s.json" % (zone, tag))
    return predictions(zone, jp)


# ── F249（2026-12-12）配准可信度门控 ─────────────────────────────────────────
# 病根：判「配准能不能用」只看 inliers >= INL_OK(100) 这一个数。
#   10:58 雷冠牦失败帧 inliers=253（远超门槛）、12:54 成功帧 534，两者 x 方向差 82px；
#   内点只要集中在视野一角，RANSAC 就能给出「自洽但整体错位」的解，总数照样漂亮。
# 补三个与总数无关的度量（reg_sift.py 已输出）：
#   in_ratio 内点/良匹配   TRUST_RATIO
#   cover    内点覆盖格数  TRUST_COVER
#   med      内点重投影中位误差 px  TRUST_MED
# 重要口径：trust **不阻断配准**，只决定"敢不敢不经视觉图标确认就直接点"。
#   旧 json 没有质量字段时按可信处理，避免历史缓存一上来就把整条链判死。
# ── F249 阈值标定（2026-12-12 实测，不是拍的） ──────────────────────────────
# 拿 temp 里 12 帧真实 fls 历史整屏截图重跑同一套 SIFT 算法（temp/calib_trust.py）：
#   成功帧（点击确实弹出传送面板：lgm_pre / lgm_pan_0 / lgm_zoom_zw0 / rz_b / rz_t0）
#     s=1.155  in_ratio 0.090~0.173  cover=8~9  med=0.68~0.74  span=0.79~0.91
#   退化帧（s=0.0000/0.0001，本来就被 S_MIN_OK 挡掉那些）
#     in_ratio 0.076~0.152  cover=1      med=0.00~0.63  span=0.000~0.001
# 结论一：**in_ratio 不能用**。成功帧 0.09~0.17 与退化帧 0.076~0.152 完全重叠，
#   最初按 0.45 判会让所有正常帧都变"不可信"（每轮白跑一次二次更正）。故仅作观测。
# 结论二：**cover 最强**。真解必然铺满视野（8~9 格），退化/局部解只有 1 格；
#   阈值 5（正常下限 8 再留 3 格余量，不怕边缘漏格）。span 同向印证（真解 ≥0.79）。
# 结论三：med 正常 ≤0.74，阈值 2.0 有 2.7 倍余量，只在解自相矛盾时报。
TRUST_RATIO = 0.45          # 仅记录，不参与判定
TRUST_COVER = 5
TRUST_MED = 2.0
TRUST_SPAN = 0.50


def trust(z):
    """判一次配准解是否可信。返回 {"ok","ratio","cover","med","span","why"}。

    口径：**只做提示，不做门禁**。ok=False 时上层（tp_goto）必须多走一次
    「拿本帧真实图标反推平移」的二次更正再决定点哪里，绝不因为 ok=False 就直接放弃。
    """
    q = {"ok": True, "ratio": z.get("in_ratio"), "cover": z.get("cover"),
         "med": z.get("med"), "why": "", "span": z.get("span")}
    if "cover" not in z:
        q["why"] = "旧解无质量字段"
        return q
    bad = []
    try:
        cover = int(z.get("cover") or 0)
        med = float(z.get("med") if z.get("med") is not None else 99.0)
        span = float(z.get("span") if z.get("span") is not None else 0.0)
        if cover < TRUST_COVER:
            bad.append("cover=%d<%d" % (cover, TRUST_COVER))
        if med > TRUST_MED:
            bad.append("med=%.2f>%.2f" % (med, TRUST_MED))
        if span < TRUST_SPAN:
            bad.append("span=%.2f<%.2f" % (span, TRUST_SPAN))
    except Exception as e:
        q["why"] = "质量字段异常 %r" % (e,)
        return q
    q["ok"] = not bad
    q["why"] = "、".join(bad)
    return q


def trust_text(q):
    """trust() 结果 → 一行日志文本。"""
    if not q:
        return "质量=未知"
    return "质量=%s(inl_ratio=%s cover=%s med=%s%s)" % (
        "可信" if q.get("ok") else "不可信",
        q.get("ratio"), q.get("cover"), q.get("med"),
        "" if q.get("ok") else " " + (q.get("why") or ""))


# ── F211（2026-12-10）M 键语义修正 ───────────────────────────────────────────
# 老板问："是已经在大地图就不按 M 退出，还是 3D 世界已定位就不开 M？"
# 答：两层都要，但职责不同，不能混成一个开关——
#   ① 本函数内部：**幂等**。大地图已经开着就绝不再按 M。原实现配准一失败就 tap(VK_M)，
#      而 M 是开关：刚开好的图被自己按关，下一轮再按开，12-07~12-10 日志里成串的
#      「第1/2/3次开图失败」大量来自这里。判据用 aa_ui.bigmap_open()（大地图专有
#      标题/按钮模板，返回 True=开着 / False=确认在世界 / None=判不出）。
#   ② 调用侧（tp_goto、扫图主链）：**策略**。3D 世界已定位（AP 坐标/live_pos 可信）且本轮
#      不需要地图坐标时传 allow_open=False：只判图不开图，把 M 图留给真正要用传送
#      /二次确认坐标的调用（F207 已定：开扫前不默认按 M）。
# 另外 M 是开关，所以按 M 必须限频：连按两次等于"开了立刻关"。
OPEN_GAP = 2.6           # s：两次按 M 的最小间隔
_last_open = [0.0]


# ── F328（2026-12-18）底图反查：按 M 反复切图的根治 ──────────────────────────
# 病根（老板「按 M 时 UI 地图反复切换」+「之前多次在这个地方都传送出去了」）：
#   ensure_map(zone) 只拿**调用方给的 zone** 去配准。一旦 --region 与角色实际所在
#   城邦不一致（12-18 那轮：人留在 fls，命令行却是 --region xysg），sift 永远
#   inliers=0 → 判成「大地图已开、配准不过」→ 连续 2 次 → F273 自愈按 M 关图 →
#   外层重开又按 M，在大地图与 3D 之间来回抖，UI 上就是「地图反复切换」，
#   传送按钮一次都点不到。
#
#   历史成功路径（tp_teleport.do_teleport → _ensure_zone）本来就是对的：先反查
#   「画面到底是哪张图」，不在目标区就走 homegate.to_zone 切过去，再点名传送。
#   这里把那份「逐区双向配准」抽成公共实现，ensure_map 与 tp_teleport 共用一份，
#   不再各写一套（老板口径：不要重复造轮子）。
ZONE_CANDIDATES = ("fls", "xysg")     # 判区只在两张有红线/有判据的大城邦间双向比
#   ★ F341/F342（2026-12-19 老板）：xll（夏露露村）从判区候选里摘掉。理由：
#     ① 它没有官方红线距离场（map_bound.get('xll') 会静默回退 fls 的场），
#        界外剔除对它无判据，混在候选里等于给"判错区"留了一条无法校验的通路；
#     ② 老板口径是「fls 只认 fls、xysg 只认 xysg」，双向比只在两张图之间做才有意义；
#     ③ 万一真进了 xll，probe_zone 判不出只会返回 (None, 0)，上层走"判不出不盲切"
#        的旧口径（tp_teleport 已有 "unknown" 分支），不会乱动。

# 熔断：本进程内已确认「区域不符」时记下 (目标, 实际)，同目标区后续调用直接快速失败，
# 不再反复配准/按 M（否则每个传送点都要抖一遍，一轮下来几十次切图）。
_ZONE_MISMATCH = [None]


def probe_zone(expect=None, tag="pz", log=None, zones=None):
    """反查「当前开着的大地图属于哪个区域」，返回 (zone, inliers)；判不出返回 (None, 0)。

    逐区各跑一次 sift，取内点最高且过 INL_OK 的那个。mapsafe.sift 已把缩放退化的解
    内点归零（见 sift() 里 2026-12-06 的实测），所以错配不会靠内点数蒙过门禁。
    expect 只用于日志措辞，不参与判定。
    """
    zs = zones or ZONE_CANDIDATES
    best, bi = None, 0
    for z in zs:
        try:
            inl, _z, _p = sift(z, "%s_%s" % (tag, z))
        except Exception as _e:
            if log:
                log("   [底图反查] %s 配准异常：%s" % (z, _e))
            continue
        if log:
            log("   [底图反查] 当前帧 vs %s → inliers=%d" % (z, inl))
        if inl > bi:
            best, bi = z, inl
    if bi < INL_OK:
        return None, bi
    # ★ F329（2026-12-18 老板）：底图配准判出城邦 = 硬证据 → 立刻写锁存。
    #   老板口径「第一次传送扫图按 M 就能识别在哪张图，不需要继续坐标判定」：
    #   判出来就落盘复用，不让 mapsafe / tp_teleport / UI / locate_source 各判各的。
    try:
        import zone_lock as _ZL
        _ZL.set(best, src="sift", inl=bi, why="probe_zone 底图反查 %s" % tag)
        if log:
            log("   [锁存] ← %s（inliers=%d，%s）" % (best, bi, _ZL.describe()))
    except Exception as _e:
        if log:
            log("   [锁存] 写入异常（不影响判定）：%s" % _e)
    return best, bi


def zone_mismatch():
    """返回已确认的 (目标区, 实际区)；没确认过返回 None。给上层决定要不要切区。"""
    return _ZONE_MISMATCH[0]


def clear_zone_mismatch():
    """清熔断。切区成功后 / 新一轮任务开始时由上层调用。"""
    _ZONE_MISMATCH[0] = None


def map_state(tag="safe", log=None):
    """大地图此刻开没开：True=开着 / False=确认在世界 / None=判不出。"""
    try:
        return aa_ui.bigmap_open(tag=tag, log=log)
    except Exception as _e:
        # F214：异常原来被静默吞成 None，事后查不到"为什么又按了 M"。留痕但不改变口径。
        if log:
            log("   [地图判定] bigmap_open 异常→判不出（不是判成没开）：%s" % _e)
        return None


def _open_map(tag, log=None):
    """按 M 开图（限频）。返回 True=真的按了；False=刚按过，只等不动。"""
    now = time.time()
    gap = now - _last_open[0]
    if gap < OPEN_GAP:
        time.sleep(OPEN_GAP - gap)
        if log:
            log("   [地图判定] %.1fs 前刚按过 M，不再连按（M 是开关）" % gap)
        return False
    try:
        F.tap(VK_M)
    except Exception:
        pass
    _last_open[0] = time.time()
    return True


def ensure_map(zone, tag="safe", rounds=6, verbose=True, settle_first=True, allow_open=True):
    """保证「大地图已打开且配准可用」；成功返回 (True, z)，失败 (False, {})。

    F86：每次配准前先等画面稳定。之前 sift 是「截一张就认」，按 M 后 0.5s 内根本没有
    地图内容，内点不足会被判成「没开图」，于是紧接着 tap(M) —— 把刚开好的图按关，
    再把世界推进菜单。这一条是 12-07 反复失败的隐性来源。

    F211（2026-12-10）：配准失败之后**先判图再决定按不按键**。
      · bigmap_open()=True  → 大地图开着，只是配准不过（缩放档/画面还没稳）→ 不按 M，
        等一帧重截；连续 2 次仍不过就返回 False，交给上层的模板扫描兜底。
      · bigmap_open()=False → 确认在世界 → 需要图才按 M（allow_open 控制）。
      · bigmap_open()=None  → 判不出，保持旧逻辑：每三次退一层，其余按 M（仍限频）。
    """
    log = (lambda s: print(s, flush=True)) if verbose else None
    # ★F328：本进程已确认画面在别的城邦 → 同目标区不再反复配准/按 M，一律快速失败，
    #   把「区域不符」交给上层（_ensure_zone / 前置传送归位）去真正切区。
    _mm = _ZONE_MISMATCH[0]
    if _mm and str(_mm[0]) == str(zone):
        if verbose:
            print("   [地图判定] 区域不符熔断：目标 %s，画面实为 %s → 不再按 M，交上层切区"
                  % (_mm[0], _mm[1]), flush=True)
        return False, {}
    stuck_ok = 0
    probed = False          # ★F328：底图反查只跑一次，别每轮都起 subprocess
    heal_left = 1 if ("FLY_MAP_SELFHEAL" not in os.environ
                      or os.environ.get("FLY_MAP_SELFHEAL", "1") not in ("0", "false", "False", "off")) else 0
    for i in range(rounds):
        if i == 0 and settle_first:
            settle("%s_pre" % tag, min_wait=SETTLE_MIN, log=log)
        inl, z, _ = sift(zone, "%s_%d" % (tag, i))
        if verbose:
            print("   [地图判定] 第%d次 inliers=%d" % (i, inl), flush=True)
        if inl >= INL_OK:
            return True, z

        st = map_state("%s_bm%d" % (tag, i), log)
        if st is True:
            # ★ 大地图已经开着：绝不能按 M（按下去就是关图）。
            stuck_ok += 1
            if verbose:
                print("   [地图判定] 第%d次 大地图已开、配准不过 → 不按 M（连续第%d次）" % (i, stuck_ok), flush=True)
            if stuck_ok >= 2:
                # ★F328（2026-12-18）：按 M 之前先反查底图。
                #   配不上往往不是「图没开对」，而是「人根本在另一个城邦」：此时 F273 自愈
                #   那一下按 M 只会把图关掉，外层再按 M 打开，来回切图而永远配不上。
                #   先问一句「画面到底是哪张图」，是别的区就立刻收手，交上层切区。
                if not probed:
                    probed = True
                    _oz, _oi = probe_zone(zone, "%s_pz%d" % (tag, i), log=log)
                    if _oz and str(_oz) != str(zone):
                        _ZONE_MISMATCH[0] = (str(zone), str(_oz))
                        if verbose:
                            print("   [地图判定] 底图反查：目标 %s 配不上，画面实为 %s（inliers=%d）"
                                  " → 区域不符，不再自愈按 M，交上层切区"
                                  % (zone, _oz, _oi), flush=True)
                        _last_open[0] = 0.0
                        return False, {}
                    if verbose:
                        print("   [地图判定] 底图反查：各城邦都配不上（最高 inliers=%d）→ 判不出区域，"
                              "按原逻辑自愈" % _oi, flush=True)
                # ★ F273（2026-12-13 老板「第二次启动扫描飞行，卡在壬阳关边境，
                #   启动传统脱离卡在 M 大地图，被我退出」）：
                #   这里原来一判到"已开但配准不过"就当场 return False，上层 tp_goto 连续两次
                #   拿不到图就直接放弃传送，于是脚本卡在"大地图层残留 + 小地图不可见(AP 暂盲)"
                #   的死角里，沿边滑行永远转不到位。
                #   现在给一次自愈：先按一次 M 把这层残余的大地图收掉（escape_layer 已按
                #   world-map-button 判定层面，只在 bigmap 时按 M），回到世界后重新开图、重配准。
                #   只自愈一次，避免 M 来回抖成开关。
                if heal_left > 0:
                    heal_left -= 1
                    if verbose:
                        print("   [地图判定] 大地图残留 → F273 自愈：先退这一层再重开", flush=True)
                    try:
                        act = aa_ui.escape_layer("%s_hl%d" % (tag, i), log=log)
                        if verbose:
                            print("   [地图判定] 自愈退层动作=%s" % act, flush=True)
                    except Exception as _e:
                        if verbose:
                            print("   [地图判定] 自愈退层异常 %r → 直接返回失败" % (_e,), flush=True)
                        _last_open[0] = 0.0
                        return False, {}
                    settle("%s_hl%d" % (tag, i), min_wait=SETTLE_MIN_DRAG, log=log)
                    stuck_ok = 0
                    continue
                _last_open[0] = 0.0
                return False, {}
            settle("%s_wait%d" % (tag, i), min_wait=SETTLE_MIN, log=log)
            continue

        stuck_ok = 0
        if st is False:
            if not allow_open:
                if verbose:
                    print("   [地图判定] 第%d次 确认在世界，allow_open=False → 不开图，交上层" % i, flush=True)
                return False, {}
            _open_map("%s_o%d" % (tag, i), log)
            settle("%s_m%d" % (tag, i), min_wait=SETTLE_MIN, log=log)
            continue

        # 判不出（None）：沿用旧逻辑，每三次用 aa_ui 认界面再退一层，其余按 M。
        if i % 3 == 2:
            act = aa_ui.escape_layer("%s_%d_lay" % (tag, i), log=log)
            if act == "none" and verbose:
                print("   [地图判定] 第%d次 界面已在世界，不按 ESC" % i, flush=True)
            settle("%s_lay%d" % (tag, i), min_wait=SETTLE_MIN_DRAG, log=log)
        else:
            if not allow_open:
                if verbose:
                    print("   [地图判定] 第%d次 判不出图且 allow_open=False → 不开图，交上层" % i, flush=True)
                return False, {}
            _open_map("%s_m%d" % (tag, i), log)
            settle("%s_m%d" % (tag, i), min_wait=SETTLE_MIN, log=log)
    return False, {}


def wheel_slow(n, up=False, gap=0.13):
    for _ in range(n):
        F.mouse_wheel(1, up=up)
        time.sleep(gap)
