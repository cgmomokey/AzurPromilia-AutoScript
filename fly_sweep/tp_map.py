# -*- coding: utf-8 -*-
"""M 地图传送点识别 / 传送脱困。

模板来源：用户人工用红圈标出的可传送点图标（6 个圈心，见 USER_SRC）
命名口径（F241 2026-12-11 修订，旧名保留在 LEGACY_ALIAS）：
  - node_*  = 普通传送点图标（星脉节点 / 简易节点；星脉节点与"采矿场"图标不是一回事，采矿场不能传送）
  - boss_*  = 面板上带「传送」按钮的真 BOSS 图标
  ★ 旧版把 node_miji/node_canji/node_mufeng 三张普通点图标命名成 boss_a/boss_d/boss_e，
    又把真 BOSS 幻域兽·柯瑞夏命名成 blue_crystal（注释还写成"星脉节点"）。
    后果：boss 模板池里混进 3 张伪 BOSS，`tp_goto._anchor(want="boss")` 会把远处的
    普通节点当成 BOSS 锚点点下去（首测 far:boss_e 0.870 误锚就是这么来的）。

用法：
  tp_map.py build            从用户标注截图生成/重建模板库
  tp_map.py probe            打开地图 -> 扫描候选 -> 输出标注图（不点击）
  tp_map.py click X Y        在地图界面点击指定屏幕坐标并截图
  tp_map.py tp               扫描后逐个点击候选，命中"传送"按钮即传送（试运行前需加 --go）
  tp_map.py tp --go          真正执行传送
"""
import os
import sys
import io
import json
import os
import time
import numpy as np
import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fly_sweep as F
import aa_ui

TMP = os.path.join(HERE, "temp")
TPL_DIR = os.path.join(HERE, "templates")
os.makedirs(TMP, exist_ok=True)
os.makedirs(TPL_DIR, exist_ok=True)

VK_M, VK_ESC = 0x4D, 0x1B

# 大地图可操作安全区（避开左右两侧 UI 面板）
MAP_BOX = (110, 110, 1490, 845)
_PAN_SEQ = 0             # 拖动起手点轮换计数
_PAN_OFFSETS = [(0, 0), (150, -110), (-160, 120), (110, 150), (-140, -140), (200, 40), (-210, -50)]
# ---- 缩放档位（2026-12-05 实测，见 marks/zoom_rank_precise.json）----
# 滚轮一格 = 一档；总 21 档，按 M 打开后落在正中间第 11 档。
# 编号约定：最广 = 第 1 档，最放大 = 第 21 档。旧代码里的 "zoom_in=2/7" 是
# 「从最广起的相对滚轮格数」，不是档号，两者相差基准，别再混用。
ZOOM_RANKS = 21          # 实测总档数
ZOOM_RANK_WIDEST = 1     # 最广档
ZOOM_RANK_DEFAULT = 11   # 按 M 打开后的默认档（正中间）
ZOOM_RANK_CLOSEST = 21   # 最放大档
# 从最放大档缩到最广共需 20 格；14 只在「当前不窄于默认档」时才够，会在窄档复位不全。
ZOOM_OUT_MAX = 20


def wheel_delta(from_rank, to_rank):
    """把「档号差」换算成鼠标滚轮格数与方向：返回 (notches, up)。"""
    d = int(to_rank) - int(from_rank)      # 档号变大 = 放大 = 上滚
    return abs(d), d > 0


def rank_to_legacy_inn(rank):
    """档号 -> 旧接口的 inn（从最广起上滚的格数）。rank=1 -> 0，rank=11 -> 10。"""
    return int(rank) - ZOOM_RANK_WIDEST


def legacy_inn_to_rank(inn):
    """旧接口的 inn -> 档号。inn=2 -> 第 3 档。"""
    return int(inn) + ZOOM_RANK_WIDEST


def reset_to_rank(hwnd=None, rank=ZOOM_RANK_DEFAULT, wait=0.8):
    """按绝对档号复位视口（推荐入口）。等价 reset_view(out=20, inn=rank-1)。"""
    return reset_view(hwnd, out=ZOOM_OUT_MAX, inn=rank_to_legacy_inn(rank), wait=wait)


# ---- 档号 -> 屏幕px/base_px 视野比例（_tpcheck 类配准尺度）----
# 数据源：marks\zoom_rank_precise.json（2026-12-05 实测）。
# 默认档(11) 与下滚 10 档、上滚 7 档为配准实测值；上滚第 8 档起 inlier 崩(<12)，
# 其 scale 是垃圾值，故只用可靠前缀，超出部分按最后一档的经验倍率外推。
_SCALE_TABLE = None
_SCALE_CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "marks", "zoom_rank_precise.json")
_UP_RELIABLE = 7          # 默认档之上可信的实测档数（rank 12..18）


def _scale_table():
    global _SCALE_TABLE
    if _SCALE_TABLE is not None:
        return _SCALE_TABLE
    tab = {ZOOM_RANK_DEFAULT: 0.33713}
    try:
        raw = json.load(io.open(_SCALE_CACHE, encoding="utf-8"))
        sd = float(raw["default_scale"])
        tab = {ZOOM_RANK_DEFAULT: sd}
        for k, v in enumerate(raw["down_scales"], 1):        # 广端：实测 10 档
            tab[ZOOM_RANK_DEFAULT - k] = float(v)
        for k, v in enumerate(raw["up_scales"][:_UP_RELIABLE], 1):   # 窄端：只用可信前缀
            tab[ZOOM_RANK_DEFAULT + k] = float(v)
    except Exception:
        pass
    _SCALE_TABLE = tab
    return tab


def view_scale(rank):
    """档号 -> 视野比例（屏幕像素 / 底图像素，1.0 表示视口内 1:1 映射底图）。

    实测区间内直接查表；窄端超出实测范围按最后一档倍率等比外推。
    """
    tab = _scale_table()
    rank = int(rank)
    if rank in tab:
        return tab[rank]
    lo, hi = min(tab), max(tab)
    if rank < lo:
        return tab[lo]
    step = tab[hi] / tab[hi - 1]          # 窄端每档倍率（约 0.94）
    return tab[hi] * (step ** (rank - hi))


def map_center():
    return ((MAP_BOX[0] + MAP_BOX[2]) // 2, (MAP_BOX[1] + MAP_BOX[3]) // 2)


def reset_view(hwnd=None, out=ZOOM_OUT_MAX, inn=0, wait=0.8):
    """把 M 地图视口复位到可复现状态：缩到最小（+可选固定放大 inn 格）。
    复位后同样的世界位置落在同样的屏幕像素上，历史点击坐标/扫描结果才能复用。"""
    if hwnd:
        F.activate(hwnd, 1.5)
    cx, cy = map_center()
    sx, sy = F.shot_to_screen(cx, cy)      # 截图坐标 → 当前屏幕坐标
    F.cursor_to(sx, sy)
    time.sleep(0.2)
    F.mouse_wheel(out, up=False)
    time.sleep(wait)
    if inn:
        F.mouse_wheel(inn, up=True)
        time.sleep(wait)
    return cx, cy


def pan(hwnd, dx, dy, wait=0.7, seg=None):
    """拖动地图浏览：(dx,dy) 为内容位移（像素）。

    两条硬约束（实测踩过坑）：
    1. 拖动起终点必须留在 MAP_BOX 内，不能出窗口——窗口 1600x900，
       从中心一次拖 900+ px 会拖到窗外，游戏只吃到一部分位移或直接失效。
    2. 单段拖动长度有上限，长距离要拆成多段小拖，否则中间可能丢步。
    """
    if hwnd:
        F.activate(hwnd, 0.2)          # 每次拖动前抢一次焦点即可，不用长等（长等会把单格耗时拉到 3s+）
    dx, dy = int(round(dx)), int(round(dy))
    if dx == 0 and dy == 0:
        return
    if seg is None:
        seg = int(min(MAP_BOX[2] - MAP_BOX[0], MAP_BOX[3] - MAP_BOX[1]) * 0.5)
    seg = max(120, int(seg))
    n = max(1, int(np.ceil(max(abs(dx), abs(dy)) / float(seg))))
    cx, cy = map_center()
    global _PAN_SEQ
    for _ in range(n):
        sdx, sdy = dx / float(n), dy / float(n)
        # 起点轮换：固定从地图中心按下时，一旦中心恰好压着 POI / 玩家图标，拖动会被判成点选，
        # 之后每次都拖不动（实测表现为「连反向也完全不动」）。所以每段换一个起手点。
        jx, jy = _PAN_OFFSETS[_PAN_SEQ % len(_PAN_OFFSETS)]
        _PAN_SEQ += 1
        mx, my = cx + jx, cy + jy
        x1, y1 = int(round(mx - sdx / 2.0)), int(round(my - sdy / 2.0))
        x2, y2 = int(round(mx + sdx / 2.0)), int(round(my + sdy / 2.0))
        x1 = min(max(MAP_BOX[0] + 8, x1), MAP_BOX[2] - 8)
        x2 = min(max(MAP_BOX[0] + 8, x2), MAP_BOX[2] - 8)
        y1 = min(max(MAP_BOX[1] + 8, y1), MAP_BOX[3] - 8)
        y2 = min(max(MAP_BOX[1] + 8, y2), MAP_BOX[3] - 8)
        sx1, sy1 = F.shot_to_screen(x1, y1)
        sx2, sy2 = F.shot_to_screen(x2, y2)
        F.mouse_drag(sx1, sy1, sx2, sy2, steps=14, hold=0.08)
        time.sleep(0.22)
    time.sleep(wait)


# 用户标注截图（红圈 = 可传送点）与圈心坐标
# ★ F241（2026-12-11）命名修订：旧名是按「截图顺序」随手起的（boss_a~boss_e / blue_crystal），
#   与图标真实归属完全错位。SIFT 反推 + 色相统计的取证结论（见
#   output\巨刺凶鸟登记口径与boss模板溯源_20261211.md）：
#     旧 boss_a  = 迷迹森林·星脉节点（普通传送点，绿色 node 款）→ node_miji
#     旧 boss_d  = 残迹深涧·简易节点（普通传送点，黄色 node 款）→ node_canji
#     旧 boss_e  = 沐风小径·简易节点（普通传送点，绿色 node 款）→ node_mufeng
#     旧 boss_b  = 铁鬃霸主（真 BOSS，可传送）                  → boss_tiezong
#     旧 boss_c  = 角斗蜥（真 BOSS，可传送）                    → boss_jiaodouxi
#     旧 blue_crystal = 幻域兽·柯瑞夏（真 BOSS，蓝色 BOSS 款）  → boss_koruixia
#   命名口径（F241 起固定）：node_* = 普通传送点（星脉/简易节点），boss_* = 面板带「传送」按钮的真 BOSS。
#   旧名一个都没删，全部落在 LEGACY_ALIAS 里做兼容解析 —— 历史配置、旧日志、台账锚点仍能用。
USER_SRC = [
    (r"C:\Users\MSN\Downloads\传送点2.jpg", [(999, 351, "boss_koruixia"), (302, 675, "node_miji")]),
    (r"C:\Users\MSN\Downloads\传送点.jpg", [(283, 256, "boss_tiezong"), (778, 556, "boss_jiaodouxi"),
                                            (540, 784, "node_canji"), (785, 267, "node_mufeng")]),
]

# ★ F241 旧名 → 新名（兼容映射，只用于"解析历史引用"，不参与模板扫描）
LEGACY_ALIAS = {
    "boss_a": "node_miji",
    "boss_b": "boss_tiezong",
    "boss_c": "boss_jiaodouxi",
    "boss_d": "node_canji",
    "boss_e": "node_mufeng",
    "blue_crystal": "boss_koruixia",
}
# 模板名的中文语义（清单/日志/报告共用同一份口径，别再各写一套）
KIND_CN = {
    "node_miji": "迷迹森林·星脉节点（普通传送点）",
    "node_canji": "残迹深涧·简易节点（普通传送点）",
    "node_mufeng": "沐风小径·简易节点（普通传送点）",
    "boss_tiezong": "铁鬃霸主（BOSS，面板可传送）",
    "boss_jiaodouxi": "角斗蜥（BOSS，面板可传送）",
    "boss_koruixia": "幻域兽·柯瑞夏（BOSS，面板可传送）",
    "boss_juci": "巨刺凶鸟（BOSS，面板可传送）",
    "boss_qieying": "怯影之翼（BOSS，面板可传送）",
    "boss_sencai": "森彩灵蝶（BOSS，面板可传送）",
    "node": "星脉节点（旧通用模板）",
    "t5": "简易节点（旧通用模板）",
}


def resolve_kind(name):
    """旧模板名 → 新模板名（F241 兼容入口）。

    警惕：这里**只解析名字**，不代表磁盘上还有对应模板。旧模板已按新名重建，
    旧 .png 打包进 templates/_legacy/ 存档（load_tpl 只读 templates 顶层，不会加载它们）。
    """
    return LEGACY_ALIAS.get(str(name), name)


def kind_cn(name):
    """模板名 → 中文语义（未知名字原样返回）。"""
    n = resolve_kind(name)
    return KIND_CN.get(n, n)


def tpl_path(name):
    """F241 兼容入口：按"模板名 / 旧模板名 / 文件名"取模板文件绝对路径。

    解析顺序：① 新名 tp_<name>.png；② 旧名经 LEGACY_ALIAS 归一后的新名；
    ③ templates/_legacy/tp_<旧名>.png（改名前的存档）。都找不到返回 None。
    只给诊断脚本 / 历史配置读取用，模板扫描仍只读 templates 顶层。
    """
    raw = os.path.basename(str(name))
    if raw.lower().endswith(".png"):
        raw = raw[:-4]
    if raw.startswith("tp_"):
        raw = raw[3:]
    for cand in (resolve_kind(raw), raw):
        fp = os.path.join(TPL_DIR, "tp_%s.png" % cand)
        if os.path.isfile(fp):
            return fp
    fp = os.path.join(TPL_DIR, "_legacy", "tp_%s.png" % raw)
    return fp if os.path.isfile(fp) else None


TPL_R = 34          # 模板半边长
SCALES = (0.85, 1.0, 1.15)
# v19（2026-12-06 老板口径）：开图后下滚 3 档扩大视野，图标像素同比变小。
#   默认尺度扫不到时补扫这一组，否则"缩了图就一个点都认不出"（护林员之家漏检的第二个原因）。
SCALES_WIDE = (0.40, 0.46, 0.52, 0.60, 0.70, 0.80)
SCORE_MIN = 0.62
MERGE_PX = 26


def imread(p):
    return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)


def imwrite(p, img):
    cv2.imencode(os.path.splitext(p)[1], img)[1].tofile(p)


def red_mask(bgr):
    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    m1 = cv2.inRange(hsv, np.array((0, 105, 90), np.uint8), np.array((12, 255, 255), np.uint8))
    m2 = cv2.inRange(hsv, np.array((168, 105, 90), np.uint8), np.array((180, 255, 255), np.uint8))
    return m1 | m2


def build():
    n = 0
    for path, pts in USER_SRC:
        img = imread(path)
        if img is None:
            F.log("模板源缺失 %s" % path)
            continue
        for cx, cy, name in pts:
            t = img[cy - TPL_R:cy + TPL_R, cx - TPL_R:cx + TPL_R].copy()
            rm = cv2.dilate(red_mask(t), np.ones((7, 7), np.uint8))
            t[rm > 0] = 0                      # 抹掉用户画的红色圈线
            fp = os.path.join(TPL_DIR, "tp_%s.png" % name)
            imwrite(fp, t)
            F.log("模板 %s <- %s (%d,%d)" % (os.path.basename(fp), os.path.basename(path), cx, cy))
            n += 1
    F.log("共生成 %d 个传送点模板 -> %s" % (n, TPL_DIR))


def load_tpl():
    out = []
    for fn in sorted(os.listdir(TPL_DIR)):
        if not fn.startswith("tp_") or not fn.lower().endswith(".png"):
            continue
        img = imread(os.path.join(TPL_DIR, fn))
        if img is None:
            continue
        name = fn[3:-4]
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        mask = ((g > 3).astype(np.uint8)) * 255
        out.append((name, g, mask))
    return out


def _scan_at(g, tpls, scales):
    """在给定尺度列表上扫一遍，返回未合并的命中（v19 抽出，供默认/缩小两轮复用）。"""
    hits = []
    for name, tg, mask in tpls:
        for sc in scales:
            tw = max(12, int(tg.shape[1] * sc))
            th = max(12, int(tg.shape[0] * sc))
            if tw >= g.shape[1] or th >= g.shape[0]:
                continue
            t2 = cv2.resize(tg, (tw, th), interpolation=cv2.INTER_AREA)
            m2 = cv2.resize(mask, (tw, th), interpolation=cv2.INTER_NEAREST)
            try:
                res = cv2.matchTemplate(g, t2, cv2.TM_CCOEFF_NORMED, mask=m2)
            except cv2.error:
                continue
            res = np.array(res, dtype=np.float32)
            res[np.isnan(res)] = -1
            res[np.isinf(res)] = -1
            for _ in range(6):
                _, mx, _, mloc = cv2.minMaxLoc(res)
                if mx < SCORE_MIN:
                    break
                hits.append((float(mx), int(mloc[0] + tw / 2), int(mloc[1] + th / 2), name, sc))
                x, y = mloc
                res[max(0, y - th // 2):y + th // 2, max(0, x - tw // 2):x + tw // 2] = -1
    return hits


def scan(img, wide=True):
    """模板扫描。wide=True：默认尺度一个都没命中时，补扫缩小档尺度（v19）。

    老板 2026-12-06：开图后下滚 3 档看更广，图标同比变小，只用 SCALES 会全灭，
    现场就是"地图上明明有传送点，候选 0 个"。
    """
    tpls = load_tpl()
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    hits = _scan_at(g, tpls, SCALES)
    if not hits and wide:
        hits = _scan_at(g, tpls, SCALES_WIDE)
        if hits:
            F.log("  模板扫描：默认尺度空命中 → 按缩小视野档补扫，命中 %d" % len(hits))
    hits.sort(key=lambda t: -t[0])
    merged = []
    for h in hits:
        if all(abs(h[1] - m[1]) > MERGE_PX or abs(h[2] - m[2]) > MERGE_PX for m in merged):
            merged.append(h)
    return merged


def open_map(hwnd, wait=2.6):
    F.activate(hwnd, 3.0)
    F.tap(VK_M, 0.06)
    time.sleep(wait)
    p = os.path.join(TMP, "map_tp_open.jpg")
    # F444：大地图帧统一走客户区 1600×900（全屏 1920 带黑边，aa_ui.normalize 是等比+黑边
    # 而非裁剪，客户区尺度会缩小 → 模板坐标错配、probe 判 unknown）。
    return imread(F._shot(p, client=True)), p


def map_open_now(hwnd=None, shot_name="map_gate_probe.jpg", wide=False):
    """大地图此刻是否还开着：靠传送点图标判（语义级），**不能用 read_pos**。

    2026-12-06 实测：M 图开着时 APbetterMap 依旧返回上一次的位置
    （read_pos=(4520,4152 h=0)），拿它当"小地图已恢复"的证据会假通过，
    图留在屏幕上还以为关好了 —— 这就是 40 秒静默的同一类错误。
    标定（同屏两帧）：大地图帧传送点候选 2 个；飞行帧 0 个。
    返回 True=开着 / False=关着 / None=判不出。

    ★ F347（2026-12-20 老板「点开始就卡住、任务还被刷成 xysg」）：
      本函数是**开图/关图复核门**，默认 `wide=False` —— 禁止宽档补扫。
      现场实证（12-20 08:28~08:30 界面日志）：3D 野外画面走宽档尺度时假峰
      命中 50~56 个，`n>=2` 直接把"地图根本没开"判成"地图还开着"；于是
      close_map 反复按 M（其实是把图打开）、每次复核又白扫 20 秒，20 秒一轮
      无限循环，主循环一步也走不出去 —— 这就是"卡住 / F10 体感没反应"。
      宽档是给"确实在图里但图标被面板遮住"用的，那种场景下调用方显式传
      wide=True 才会补扫；复核门宁可漏判(None)也绝不许假 True。
    """
    try:
        # ★F443（2026-12-25 老板「1920 全屏识图导致识别失效」）：复核门一律抓**客户区**帧。
        #   旧写法 client=False 抓整块 1920x1080 桌面：本文件的模板（传送点图标）与 MAP_BOX
        #   (110,110,1490,845) 全部是**客户区**尺度，全屏帧里游戏画面被桌面边距/任务栏挤偏，
        #   图标恒扫不到 → map_open_now 恒返回 False/None。后果是两条都致命：
        #     · 图其实开着 → 判"已关" → close_map 一次 M 都不按，图留在屏幕上（40s 静默那类）
        #     · 图其实关着 → 判"开着" → close_map 反复按 M 把世界推进地图
        #   取帧失败（LockLost / CAPTURE_FAIL）一律判「判不出」返回 None，
        #   **绝不回退全屏帧**（回退等于把桌面当地图看，判据全假）。
        #   调用方口径已核对：close_map / tp_teleport 全部用 `is True/is False` 严格比对，
        #   None 只会落到"判不出"分支，不会被当成"已关"或"开着"去误按键。
        _p = os.path.join(TMP, shot_name)
        try:
            _s = F._shot(_p, client=True)
        except F.LockLost as _e:
            F.log("  [地图复核] 客户区取帧失败（窗口未锁/锁失效 %r）→ 判不出，不回退全屏" % (_e,))
            return None
        if not _s:
            F.log("  [地图复核] 客户区取帧为空 → 判不出（不回退全屏）")
            return None
        img = imread(_s)
        if img is None:
            return None
        # v24：先用 AzurAssistant 的强判据（左上「冒险地图」标题 / 右下「世界地图」按钮）
        # 直接确认"图确实开着"。2026-12-07 实测这两项在真空地图上 0.92/0.95，在世界界面
        # 只有 0.12/0.26，比"数传送点图标"干净得多（图标会被面板/缩放档遮住）。
        # 只采信肯定命中，不命中仍走下面的图标计数，避免把"判不出"当"已关"。
        if aa_ui.bigmap_open(img):
            return True
        n = len(scan(img, wide=bool(wide)))
    except Exception:
        return None
    if n >= 2:
        return True
    if n == 0:
        # 2026-12-06 修（老板：全图扫图开局 8 分钟全空转）：
        # 地图上叠着「创建标记」等面板时，传送点图标全被遮住 → 旧版据此判"已关"，
        # close_map 于是不按 M，图留在屏幕上，AP 一路报"小地图不可见"，后面 28 个点全跳过。
        # 现在：只有小地图能读回坐标，才敢判"真关着"；读不到一律判不出（None），交调用方按 M 复核。
        try:
            return False if F.read_pos(timeout=1.5) is not None else None
        except Exception:
            return None
    # 只扫到 1 个候选：飞行画面偶尔也能蹭到 1 个，退回"小地图能否读坐标"复核
    try:
        return F.read_pos(timeout=1.0) is None
    except Exception:
        return None


def closed_now(hwnd=None, timeout=1.2):
    """小地图是否确实回来了（=大地图已关）。判不出就当没关。"""
    return map_open_now(hwnd) is False


def close_map(hwnd, wait=1.0, verify=True, tries=3, force=False, budget=8.0,
              known_open=False):
    """关地图：用 M 再按一次（游戏设定 M 是地图开关），不用 ESC——ESC 会弹主菜单/回主页。

    ★ 2026-12-06 修（老板：`一个边界问题卡这么久`）：
      旧版按完 M 就走，不看结果。地图打开有过渡动画，这一按会被吞；
      被吞之后图留在屏幕上，后续按键全打在地图上，表现出来就是
      "人物前进一点后彻底不动 / AP 报小地图不可见 / 定位丢失"。
      10:13:33 那次 40 秒静默就是这么来的。

      现在必须拿回执：先看大地图是否还开着（已关就不按，避免再按一次把图开开），
      开着就按 M 并用传送点图标复核，未关就再按，最多 tries 次。
      返回 True=已确认关掉 / False=按了 tries 次仍在图里（调用方必须当异常处理）。

    ★ F347（2026-12-20）：加**总耗时预算** budget（秒，默认 8）。
      病灶：每次 map_open_now 复核在 3D 野外会做一次扫描，宽档下约 20 秒；
      一轮 close_map 最多 8 次复核 → 单次调用可白烧一分钟后仍返回 False，
      而调用方 tp_teleport._tidy() 用 try/except 吞掉返回值，不打日志、不降级，
      表现出来就是"点开始后整个人定住、F10 也像没反应"。
      现在超预算立刻收手：返回 False + 明确日志，把"关不掉"交给上层判，
      绝不再拿整分钟去等一个已经判不出的复核。

    ★ F359（2026-12-21 老板「优化传送耗时」）：新增 `known_open`。
      病灶（12-21 12:37:32~12:37:46 实测）：`_ensure_zone` 里 sift 刚对大地图配准通过
      （图**确定开着**，这是硬证据），`_tidy` 转手调 close_map，close_map 又拿
      `map_open_now()` 复核一遍"图到底开没开"—— 这一次复核在 3D 野外/图开着的画面上
      要扫满 14 秒且返回 None，回到循环时 `_over()` 已为 True（14s > budget 8s）→
      直接打「超预算」返回 False：**一次 M 都没按，图根本没关，白烧 14 秒**，
      还留下「图可能仍开着」的不确定状态，后续每一次按键都要重新复核。
      现在：调用方已用配准/反查证明图开着时传 `known_open=True`，跳过这段重复前置
      判断，直接按 M 关图，再按原有口径复核（后置复核保持不变，绝不把"判不出"当"已关"）。
      预估收益 5~10 秒/次传送。
    """
    _t0 = time.time()

    def _over():
        return (time.time() - _t0) > float(budget)

    if verify and not force and not known_open:
        st = map_open_now(hwnd)
        if st is False:
            return True
    if known_open:
        F.log("  [关图] 调用方已确认图开着（配准/反查命中）→ 跳过前置复核，直接按 M")
    ok = False
    for k in range(max(1, int(tries))):
        if _over():
            F.log("  ⏱ 关图复核超预算 %.0fs，停止按 M（判不出就不再盲按）" % float(budget))
            return False
        F.activate(hwnd, 1.2)
        F.tap(VK_M, 0.06)
        time.sleep(wait + 0.5 * k)
        if not verify:
            return True
        if map_open_now(hwnd) is False:
            ok = True
            break
    if not ok:
        if _over():
            F.log("  ⏱ 关图兜底跳过：已超预算 %.0fs（不连按 ESC，防把世界推回主页面）" % float(budget))
            return False
        # 兜底（2026-12-06）：M 被「创建标记」等子面板吞掉时，M 按多少次都没用。
        # v24（2026-12-07）：原来这里是无条件连按两次 ESC。大地图上第 1 下就把图关了，
        # 第 2 下直接把游戏从世界推进主页面 —— 小地图 HUD 消失，AP 立刻报 LOST。
        # 现在每按一下之间先认一次，确认"图还开着"才按第二下。
        # 只有复核确认图还开着才按 M，避免把好不容易回到场景的人再关进地图。
        F.activate(hwnd, 1.2)
        for _ in range(2):
            if _over():
                break
            F.tap(VK_ESC, 0.06)
            time.sleep(0.9)
            if map_open_now(hwnd) is not True:
                break
        if map_open_now(hwnd) is True and not _over():
            F.tap(VK_M, 0.06)
            time.sleep(wait)
        ok = (map_open_now(hwnd) is False)
    return ok


def draw(img, merged, out_path):
    vis = img.copy()
    for i, (sc, x, y, name, s) in enumerate(merged):
        cv2.rectangle(vis, (x - 30, y - 30), (x + 30, y + 30), (0, 255, 0), 2)
        cv2.putText(vis, "T%d %s %.2f" % (i, name, sc), (x - 30, y - 36),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1)
        F.log("  T%-2d (%4d,%4d) %-12s score=%.3f scale=%.2f" % (i, x, y, name, sc, s))
    imwrite(out_path, vis)
    return vis


def cmd_probe():
    hwnd = F.find_hwnd()
    F.lock_window(hwnd)   # 锁定窗口：后续坐标按客户区实时换算
    if not hwnd:
        raise SystemExit("找不到游戏窗口")
    F.EGG_ENABLE = False
    img, p = open_map(hwnd)
    if img is None:
        raise SystemExit("地图截图失败")
    F.log("地图截图 %s %dx%d" % (p, img.shape[1], img.shape[0]))
    merged = scan(img)
    F.log("传送点候选 %d 个" % len(merged))
    vp = os.path.join(TMP, "map_tp_marked.jpg")
    draw(img, merged, vp)
    F.log("标注图 %s" % vp)
    close_map(hwnd)


def cmd_click(x, y):
    hwnd = F.find_hwnd()
    F.lock_window(hwnd)   # 锁定窗口：后续坐标按客户区实时换算
    if not hwnd:
        raise SystemExit("找不到游戏窗口")
    F.activate(hwnd, 1.5)
    F.click_shot(int(x), int(y))
    time.sleep(0.9)
    p = os.path.join(TMP, "map_tp_after_click_%d_%d.jpg" % (x, y))
    F.log("点击(%d,%d) 截图 %s" % (x, y, F._shot(p)))


def cmd_tp(go=False):
    hwnd = F.find_hwnd()
    F.lock_window(hwnd)   # 锁定窗口：后续坐标按客户区实时换算
    if not hwnd:
        raise SystemExit("找不到游戏窗口")
    F.EGG_ENABLE = False
    img, p = open_map(hwnd)
    if img is None:
        raise SystemExit("地图截图失败")
    merged = scan(img)
    F.log("传送点候选 %d 个" % len(merged))
    draw(img, merged, os.path.join(TMP, "map_tp_marked.jpg"))
    if not merged:
        F.log("没找到传送点候选，关闭地图")
        close_map(hwnd)
        return
    if not go:
        F.log("试运行：未点击。加 --go 才真正传送")
        close_map(hwnd)
        return
    for i, (sc, x, y, name, s) in enumerate(merged[:6]):
        F.log("尝试 T%d (%d,%d) %s" % (i, x, y, name))
        F.click_shot(x, y, keep=True)
        time.sleep(0.9)
        shot = os.path.join(TMP, "tp_try_%d.jpg" % i)
        F._shot(shot)
        F.log("  截图 %s" % shot)
    F.log("本轮只采集弹窗截图，未自动确认传送（需先定弹窗模板）")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "probe"
    if mode == "build":
        build()
    elif mode == "probe":
        cmd_probe()
    elif mode == "click":
        cmd_click(int(sys.argv[2]), int(sys.argv[3]))
    elif mode == "tp":
        cmd_tp("--go" in sys.argv)
    else:
        print(__doc__)
