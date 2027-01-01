# -*- coding: utf-8 -*-
"""闪光 / 星空精灵 统一判据（融合版，2026-12-07 标定）
=====================================================
把两套历史方案的优点合成一套判据，供 fly_sweep 主链直接调用，不再需要独立进程。

来源 A  根目录 flash_radar/flash_radar.py (F121)
        模板匹配图标本体 60x46 + 框内紫色像素占比。
        优点：误报极低（320 张负样本仅 0.3%），命中即存整帧+放大图，一眼看出在哪。
        缺点：按 1911 宽基准定尺度，画面缩放/分辨率变化后掉分；企业内存 88.6% 召回。
来源 B  fly_sweep/sparkle_watch.py (F89/F110)
        优点：HSV 紫粉连通域召回高（97.1%）、轨迹合并、世界坐标留档。
        缺点：纯颜色判据在大地图等界面误报 21.6%；旧天空守卫会否决整帧。

本模块判据：模板分 + 框内紫色占比 双判据分级
    紫色 >= 4%   → 模板分 >= 0.85  收   （真图标紫色 4.8%~8.2%）
    紫色 2%~4%   → 模板分 >= 0.92  收
    紫色 < 2%    → 不收               （空场景紫色恒为 0）

离线实测（35 张确认含闪光的雷达命中帧 / 320 张不含闪光的大地图帧）：
    模板单用 88.6% / 0.3% ；HSV 单用 97.1% / 21.6% ；本模块 94.1% / 0.3%
    再叠主链多帧确认（2.5s 内多次采样，单帧漏检会被后续帧补上），实际漏报远低于单帧值。

天空守卫修正（2026-12-07 实测结论）：
    旧 sparkle_watch.sky_state() 命中天空条件就直接 return []。
    实测 20/20 张确认含闪光的轨迹起点帧全部满足"天空"条件
    （blue 0.85~0.89、lowgrad 0.59~0.75），因为闪光标识是屏幕空间 UI 提示，
    与镜头朝向无关，高空飞行时同样出现 → 旧守卫把真命中整段吞掉。
    现改为：天空只记录、不否决（sky_boost 默认 0.0）。
"""
import io
import json
import os
import time

import numpy as np
import cv2

REF_WIDTH = 1911
HALF_RES = 0.5
PURPLE_MIN = 0.02        # 收判据的紫色下限
PURPLE_V_MIN = 180.0     # F317（2026-12-17 老板口径）：**亮紫**亮度下限 —— 只认"亮的紫"，不认暗紫阴影
#   实测量化（temp/measure_sparkle.py）：
#     真闪光模板 assets/flash_icon_hd.png  紫像素 V mean=228.0 / purple(V>70)=0.0529 / purple(V>=180)=0.0529
#     老板提供真图标 闪光图标1.jpg          紫像素 V mean=228.1 / purple(V>=180)=0.0203  ← 两个来源亮度完全一致
#     4135,3728 那张命中图 sc086            紫像素 V mean=102.0 / max=190 / purple(V>70)=0.3401 → **purple(V>=180)=0.0000**
#     reject sc077                         紫像素 V mean=107.9 / purple(V>=180)=0.0000
#   结论：V>70 把"地上的暗紫阴影/紫色技能特效"全算成紫色，是那颗假点过 accept() 通道2 的直接原因
#   （score 0.8588>=S_STRONG 0.85 且 purple 0.5918>=PURPLE_STRONG 0.04）。亮紫门一开，假样本归零。
PURPLE_STRONG = 0.04     # 强紫色：可放宽模板分
S_STRONG = 0.85          # 强紫色时的模板分下限
S_MIN = 0.92             # 弱紫色时的模板分下限（保留旧常量，供自检脚本引用）
# --- 2026-12-08 修正：模板直通通道 ---
# 旧雷达 flash_radar.py 原始标定：真图标模板分 0.910~0.979，空场景 0.771~0.833。
# 分界在 0.87 附近，故 0.88 直通不会放进空场景；弱紫色档 0.92 会误杀下限 0.910 的真图标，降到 0.90。
TPL_PASS = 0.88          # 通道1：模板本体直通分（不看紫色）[F272 起仅作旧值留档]
S_WEAKTPL = 0.90         # 通道3：弱紫色时的模板分下限（原 0.92）

# --- 2026-12-13 F272：直通通道加严 + UI 屏蔽区复核 ---
# 现场取证：T512(score=0.89, purple=0.0000)、T507(score=0.88, purple=0.0000) 均为
# 通道1「不看紫色、分数>=0.88 直通」放进来的纯相似度误报，检测框落在 UI 屏蔽带内。
# 0.88 距空场景标定上限 0.833 只差 0.047，分界留白不足；抬到 0.93（余量 0.097）。
# 0.88~0.93 这段并非整段封死：紫色 >=2% 走通道3（0.90）仍可过，只是不再"零紫直通"。
TPL_PASS2 = float(os.environ.get("FLY_SPARKLE_TPL_PASS", "0.93"))   # 通道1 新直通分
# ★ F272-D：最近一次 distance_digits() 命中的那一行白字的纵向偏移（单位=图标高度），
#   None 表示本帧没检出成行数值。真机正样本实测 ≈ +1.24。
_LAST_DY = [None]
# ★ F288（2026-12-16）：记录被采纳数值行的**横向**中心相对图标中心的偏移（单位：图标宽 w）。
# 老板口径：距离数字一定在图标「正下方」，所以横向必须居中；旧逻辑只数白字个数，
# 带内同高度的无关白字（实测 dx 到 +2.1w 以外）会被一起算进来，导致 dy 漂移、真假分不开。
# 本字段只做观测/质检，不参与 accept()，等实测分布定阈值后再接入 dd_struct_ok()。
_LAST_DX = [None]
UIBLOCK_CHECK = os.environ.get("FLY_SPARKLE_UIBLOCK", "1") != "0"   # 检测框落 UI 屏蔽带即否决

H_LO, H_HI = 118, 178
S_MIN_HSV, V_MIN_HSV = 55, 90
AREA_MIN, AREA_MAX = 22, 3000
SIDE_MIN, SIDE_MAX = 6, 62
ASPECT = (0.45, 2.2)
WHITE_RATIO = 0.05
UI_BLOCK = [(0.00, 0.00, 0.15, 0.19),
            (0.84, 0.00, 1.00, 1.00),
            (0.00, 0.80, 1.00, 1.00),
            (0.00, 0.00, 0.04, 1.00),
            (0.00, 0.00, 1.00, 0.05)]

SCALES = (0.86, 0.93, 1.00, 1.07, 1.14, 1.22, 1.32)

# 2026-12-08 近距召回通道（老板反馈「站在闪光精灵旁边却采集不到」）：
# 贴脸时精灵图标会被放大，旧上限 SIDE_MAX=62 / AREA_MAX=3000 会把放大后的图标
# 当"太大"整只丢掉，于是无论怎么等都不出点。近距通道只放宽尺寸/形状上限，
# 判定门槛（accept 的模板分或紫色双证据）一条不改，因此不会放松误报。
AREA_MAX_NEAR = 20000
SIDE_MAX_NEAR = 140
ASPECT_NEAR = (0.30, 3.30)
WHITE_RATIO_NEAR = 0.03
NEAR_MIN_SIDE = 56          # 只补旧通道已经丢掉的"大图标"，小图标仍走原通道


def imread_u(path):
    return cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)


def purple_ratio(roi):
    """框内**亮紫**像素占比（雷达判据核心；普通 UI / 空场景恒为 0）。

    ★ F317：V 门从 70 抬到 PURPLE_V_MIN(180)。旧门只看色相不看亮度，把暗紫阴影
    （V≈102）当成闪光图标紫色，导致 4135,3728 那颗假点 score 0.8588 + purple 0.5918 通过收判据。
    真闪光图标（模板与老板提供的截图）紫像素 V≈228，抬门后占比不变。
    """
    if roi is None or roi.size == 0:
        return 0.0
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    H = hsv[..., 0].astype(np.int32)
    S = hsv[..., 1].astype(np.int32)
    V = hsv[..., 2].astype(np.int32)
    b = roi[..., 0].astype(np.int32)
    r = roi[..., 2].astype(np.int32)
    m = (H >= 120) & (H <= 170) & (S > 50) & (V >= PURPLE_V_MIN) & (b >= r - 20)   # F317：V>70 → 亮紫门
    return float(m.sum()) / float(roi.shape[0] * roi.shape[1])


def distance_digits(img, cx, cy, w, h, band=None):
    """★ F272（老板建议）：闪光 UI 出现时，图标后面必然有一段白色距离数值。

    在图标框的**紧邻带**找白色字形，返回 `(row_max, best_len)`。
    0/0 表示没看到数值。

    ★ F272-D（2026-12-13 真机校准）：两条真机正样本量出白色数值的**真实位置**是
    「图标正下方一行」，相对图标中心 dx -0.27w~+0.35w、dy ≈ +1.24h，字号高 10~12px；
    而旧取样带横向铺到 -1.0w~+2.2w，会把屏幕同高度上的无关白字（实测在 dx=2.14w~2.68w）
    一起数进来，导致「真闪光」和「纯纹理误报」的 dd 分不开。
    `band="below"` 是收窄后的下方带；`band="wide"` 保留旧带做对照。
    **默认仍走 wide（判定行为不变）**，由停机回报的数据决定是否切换。
    """
    band = band or DD_BAND
    # ★ F320：函数入口先清空记录槽。原实现只在「best_row is None」分支清空，而
    #   `img 非法 / 取样带过小 / 白像素不足 / 字形少于 2 个` 这四条提前 return 不清，
    #   造成 dd=0 的条目捎带上一帧的 dd_dy/dd_dx，样本与验收数据会误读成「有数值」。
    _LAST_DY[0] = None
    _LAST_DX[0] = None
    if img is None or img.size == 0 or w <= 2 or h <= 2:
        return 0, 0
    H, W = img.shape[0], img.shape[1]
    if band == "below":
        x0 = max(0, int(cx - w * 0.9))
        x1 = min(W, int(cx + w * 0.9))
        y0 = max(0, int(cy + h * 0.55))
        y1 = min(H, int(cy + h * 2.1))
    else:
        x0 = max(0, int(cx - w * 1.0))
        x1 = min(W, int(cx + w * 2.2))
        y0 = max(0, int(cy - h * 0.6))
        y1 = min(H, int(cy + h * 1.8))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return 0, 0
    roi = img[y0:y1, x0:x1]
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    Ss, Vv = hsv[..., 1].astype(np.int32), hsv[..., 2].astype(np.int32)
    # 白色字形：高亮 + 低饱和。阈值取宽档（V>=190, S<=80），宁可多收，
    # 现阶段目的是"看得到/看不到"的分布，不是马上当判据用。
    m = ((Vv >= 190) & (Ss <= 80)).astype(np.uint8)
    if m.sum() < 12:
        return 0, 0
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((2, 2), np.uint8))
    n, _lab, st, _cen = cv2.connectedComponentsWithStats(m, connectivity=8)
    glyphs = []
    for i in range(1, n):
        gx, gy, gw, gh, ga = (int(st[i, 0]), int(st[i, 1]), int(st[i, 2]),
                              int(st[i, 3]), int(st[i, 4]))
        if ga < 5:
            continue
        if gh < 4 or gh > max(6, int(h * 1.1)):     # 字形高度跟图标挂钩，排除大块白面
            continue
        if gw > gh * 2.2 or gw < 1:
            continue
        glyphs.append((gy + gh / 2.0, gx, gw, gh))
    if len(glyphs) < 2:
        return 0, 0
    glyphs.sort()
    rows, cur = [], [glyphs[0]]
    for g in glyphs[1:]:
        if abs(g[0] - cur[-1][0]) <= max(3.0, h * 0.18):
            cur.append(g)
        else:
            rows.append(cur)
            cur = [g]
    rows.append(cur)
    row_max = max(len(r) for r in rows)
    best_len = 0
    best_row = None
    for r in rows:
        if len(r) < 2:
            continue
        r = sorted(r, key=lambda t: t[1])
        span, run = 0, 1
        for i in range(1, len(r)):
            gap = r[i][1] - (r[i - 1][1] + r[i - 1][2])
            if gap <= max(4.0, h * 0.45):
                run += 1
            else:
                span = max(span, run)
                run = 1
        if max(span, run) > best_len:
            best_len = max(span, run)
            best_row = r
    if best_row is not None:
        # ★ F272-D：记录被采纳那一行的纵向位置（相对图标高度的倍数）。
        # 真机两条正样本的白色数值都落在 dy≈+1.24h（图标正下方一行），
        # 该值用于后续把「数值必须在图标下方一行」做成结构校验，而不是只数有没有白字。
        _dy = (sum(g[0] for g in best_row) / float(len(best_row)) + y0 - cy) / float(h)
        _LAST_DY[0] = round(_dy, 2)
        # ★ F288：同一行的横向中心偏移（数字必须在图标正下方，横向应居中）
        _xc = sum(g[1] + g[2] / 2.0 for g in best_row) / float(len(best_row)) + x0
        _LAST_DX[0] = round((_xc - cx) / float(max(1, w)), 2)
    else:
        _LAST_DY[0] = None
        _LAST_DX[0] = None
    return int(row_max), int(best_len)


# ======================= ★ F272-B 现场样本采集（2026-12-13） =======================
# 老板要求：「在第二图扫图过程中，登记闪光点，并且截取闪光UI和后面的数字字符作为数据，
#           更新闪光UI判定」。
# 采集口径：一次裁剪必须**同时包含闪光图标本体与其右侧/下方的白色距离数值**，
#   单独裁图标就没有区分"真闪光"和"纯纹理误报"的唯一证据（F272 已证实这一点：
#   T512 那类地面石块误报的紧邻带里一个白字都没有）。
# 落盘：marks/sparkle_samples/ 下两条 PNG（原尺寸 + 4 倍最近邻放大，人眼可直接读数字）
#   并追加 samples.jsonl，字段带 dd/ddlen/score/purple/src，供后续校准判定用。
SAMPLE_ON = os.environ.get("FLY_SPARKLE_SAMPLE", "1") not in ("0", "false", "False", "off")
SAMPLE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "marks", "sparkle_samples")
SAMPLE_MAX = int(os.environ.get("FLY_SPARKLE_SAMPLE_MAX", "3"))        # 每次 detect 最多存几条
SAMPLE_COOL = float(os.environ.get("FLY_SPARKLE_SAMPLE_COOL", "45"))   # 同一屏幕位置 45s 内不重复存
_SAMPLE_LAST = {}

# ★ F272-D 距离数值取样带：wide=旧带（横向 -1.0w~+2.2w）｜below=真机实测的图标下方带
# ★ F383（2026-12-23 老板口径「判定和记账必须用同一个带」）：默认改 below，
#   判定与记账共用一套带，不再 wide/below 两套并存。离线重判 400 judge 真样本 + 400 reject：
#     wide           judge 95.2% / reject 误检出 37.5%
#     below 0.55..2.1 judge 96.0% / reject 误检出 27.5%   ← 采用
#     below 0.20..2.1 judge 93.8% / reject 误检出 30.2%（放宽下限反而变差，放宽会捞进图标边缘白像素）
#   另据 4008 条带 dd_dy 的历史记录：wide 带 best_row 常落在图标上方/侧面杂字（dd_dy 出现 -0.56），
#   所以「数字位置在小范围飘」的表象主要来自 wide 带噪声行，真数字稳定在图标正下方一行。
DD_BAND = os.environ.get("FLY_SPARKLE_DD_BAND", "below")
# 调试用：把被拦候选的坐标导出到 meta["rej_rows"]，供离线对比不同取样带的区分力（默认关）
DD_DEBUG_REJ = os.environ.get("FLY_SPARKLE_DEBUG_REJ", "0") == "1"

# ★ F274-B 移动证据（2026-12-13 老板口述特征；先只记账，不改 accept()）
#   老板原话：「闪光 UI 是标记在精灵边上的，精灵会跑动，所以 UI 会飘，而人物也在高速
#   移动，UI 图标在屏幕中飘的是比较快的，导致 UI 图标下面的数字字符会快速变动」。
#   据此提炼两个天然量：
#     ① 残差 mv_rel = |图标屏幕位移 − 画面整体平移|
#        静态建筑/地表纹理上的假候选跟着背景走 → 残差≈0；
#        贴在跑动精灵上的真 UI 与背景不同步 → 残差明显。
#     ② 图标下方数字带的帧间变化（由 dd/ddlen 序列离线算，不在这里加）。
#   本轮只把证据落进 samples.jsonl，攒够正负样本再决定要不要进判据 —— 老板红线：
#   先实测再改，不许把已经好用的功能修坏。
MOTION_ON = os.environ.get("FLY_SPARKLE_MOTION", "1") not in ("0", "false", "False", "off")

# ★ F274-C（2026-12-13 老板真机实测 + 视觉核对）：闪光 UI = 紫色菱形图标 + 图标正下方一行
#   「<数字>m」距离值（实测 39m / 82m / 81m）。142 张真实移动帧普查结果：
#     命中 129 条 → 下方全部有该数值，被采纳行位置 dy 集中在 1.24~1.34 倍图标高；
#     被拦 13 条  → 其中 11 条同样有该结构，但 score 只有 0.878~0.907，被 accept() 门限卡掉（漏收）。
#   因此新增一条**只补收、不加严**的通道：对已被拦下的候选，若同时满足
#   score>=S_DD、purple>=PURPLE_MIN、下方 1.10~1.55h 有 >=2 个白字形，则收进来。
#   accept() 本身一个字不动，既有判据（模板直通/弱紫/多目标/近距/UI屏蔽/天空不否决）全部保留。
DD_STRUCT_ON = os.environ.get("FLY_SPARKLE_DD_STRUCT", "1") not in ("0", "false", "False", "off")
S_DD = float(os.environ.get("FLY_SPARKLE_S_DD", "0.86"))   # 补收通道的模板分下限（实测被拦真样本 0.878+）
# ★ F405（2026-12-24 老板口径「数字门槛太松，那就加严，加m，一般是 10m 起步的，就算三个字符」）：
#   DD_MIN_LEN 2 → 3。老板点名的两个 fls 误标点正是卡在这条上：
#     2268,4412  花   dd=2 ddlen=1~2  score=0.866 purple=0.094
#     4718,2044  模糊花 dd=3 ddlen=2  score=0.865 purple=0.152
#   两条都不是「数字+数字+m」三连字形，只是花的高光碎片被白色字形筛捞成 2 个块。
#   离线回算（361 条样本账本）：judge 近似真样本保留 96.5%→87.7%（best_len>=3），
#   reject 近似假样本误放从 18.8% 掉到 9.9% —— 拿 8.8% 的召回换掉 9 个点的误放。
#   配 F405 几何圈圈锁后总保留率 93.0%（见 GEO_LOCK_* 注释）。
#   Nm 两位数字（如 "9m"）在 10m 以内真实存在，若实测漏收请设 FLY_SPARKLE_DD_MINLEN=2 回退。
DD_MIN_LEN = int(os.environ.get("FLY_SPARKLE_DD_MINLEN", "3"))   # 数值行最少字形数（"10m"=3、"9m"=2）
# ★ F320（2026-12-17 数值位置放宽第一刀）：旧区间 1.10~1.55 的**下界只由 2 条正样本定死**，
#   离线回算（judge 826 / reject 2058 条）显示真点只因 dy 落在 0.85~1.10 就被丢，保留率仅约 55%。
#   放宽到 0.85~1.45：真点保留约 79%，假样本误放从 5.6% 升到约 7%（仍被 S_DD=0.86 与 purple 门夹住）。
#   只放宽、不收严；accept() 与模板直通判据不动。
# ★ F321（2026-12-17 第二刀）：数字门变成硬门后，下界直接决定漏收量。回算 830 条历史采纳点：
#   下界 0.85 会砍 73 条（8.8%），其中 34 条 dy 聚集在 0.62~0.70（数字紧贴图标底边）；
#   下界 0.60 只砍 39 条（4.7%），再往下（0.55）无额外收益 —— 故定 0.60。
DD_ROW_LO = float(os.environ.get("FLY_SPARKLE_DD_ROW_LO", "0.60"))  # 采纳行允许的纵向位置下界（F321：0.85→0.60）
DD_ROW_HI = float(os.environ.get("FLY_SPARKLE_DD_ROW_HI", "1.45"))  # 上界（F320：1.55→1.45，实测 1.23~1.34）
# ★ F274-C2：底部 HUD 屏蔽带是整条全宽 (0.00,0.80,1.00,1.00)，而闪光精灵贴地时图标会落到
#   ny≈0.80 以下。真机九帧实测 (646~650,721) 被该带拦掉，放大核对确为紫菱形+81m 真闪光。
#   因此屏蔽带保留，但允许「模板分+紫色比例+下方距离数值结构」三重证据穿透。
DD_PIERCE_UIBLOCK = os.environ.get("FLY_SPARKLE_DD_PIERCE_UI", "1") not in ("0", "false", "False", "off")
# ★ F321（2026-12-17 第二刀，老板口径「把数字判定加上去」）：把「下方必须有数字」正式接进 accept()。
#   老板原话：真闪光 = 紫色蝴蝶结图标 + 下方一行距离数值，缺一不算。
#   分层落地（F319 评估结论 + F320 位置放宽回算）：
#     · 模板分 >= DD_GATE_DIRECT 直通，不查数字 —— 贴近屏幕边缘/被特效遮挡时数字可能不在画内，
#       这条保住既有高置信召回（F132「看到闪光 UI 就记录」的原始口径）。
#     · S_DD ~ DD_GATE_DIRECT 的中等分数段：必须有「下方数值结构」才收，否则一律拒。
#     · 分数 < S_DD 的低分段：本来就不收，本门不改变。
#   关闭方式：FLY_SPARKLE_DD_GATE=0（回退到 F320 判据，行为等价于旧版）。
DD_GATE_ON = os.environ.get("FLY_SPARKLE_DD_GATE", "1") not in ("0", "false", "False", "off")
DD_GATE_DIRECT = float(os.environ.get("FLY_SPARKLE_DD_GATE_DIRECT", "0.93"))  # 直通分界（=TPL_PASS2）
# ★ F323（2026-12-17 第三刀，老板问「0.859 放行、0.900 却拒」）：堵住强紫通道的数字门缺口。
#   缺口成因：通道2「紫色>=4% 且 score>=S_STRONG(0.85)」在 F321 里是**直接放行**，
#   而数字门只覆盖 [S_DD(0.86), DD_GATE_DIRECT(0.93)) —— 于是 0.85~0.86 且强紫的候选
#   一句都不问数字就通过，出现「0.859 无数字放行 / 0.900 无数字被拒」的倒挂。
#   F323 把数字门下界从 S_DD 下移到本常量（=S_STRONG=0.85），让强紫通道同样必须过数字门。
#   回退：FLY_SPARKLE_DD_GATE_LO=0.86 即恢复 F321 行为。
DD_GATE_LO = float(os.environ.get("FLY_SPARKLE_DD_GATE_LO", S_STRONG))  # 数字门下界（F323：0.86→0.85）

# ★ F405（2026-12-24 老板口径「闪光 UI 能否再加个几何形锁，比如判定 UI 图标的时候，
#   除了数字，再加两个宽松的圈圈锁，圈住判定颜色的几何范围」；参考老板附图「圈圈判定.jpg」：
#   外圈红圈套住整只紫色蝴蝶结，内圈小红圈只套住它下半身的橙色靴子）。
#   落地成两个同心圈，量的是「亮紫像素的几何聚集度」，不是区域大小：
#     内圈 = 半径 GEO_R × max(w,h) 的实心圆 —— 图标本体所在处
#     外环 = 内径 1.15×内圈 ~ 外径 2.0×内圈 —— 图标应是孤立的，四周不该也糊着紫
#     conc = in_z / (out_z + 0.005)  聚集度；紫心越集中越像图标，紫向外漫开就是花/植被
#   阈值取「宽松」档（老板原话），实测依据（361 条样本账本）：
#     judge 近似真样本 conc p10=3.51 p50=3.87，conc>=3.0 且 in_z>=0.012 时保留 94.7%
#     reject 近似假样本同条件下误放 14.5%（旧判据在这一步之后还要再过数字门）
#     老板点名的两个误标点：2268,4412 conc=2.68 in_z=0.041 ／ 4718,2044 conc=2.33 in_z=0.087
#       —— 两者 in_z 都异常高（花整体是紫的）而 out_z 也高（0.0104 / 0.0323），故聚集度低，
#       正好被这条锁住；真图标 in_z 稳定 0.018~0.025、out_z≈0，聚集度 3.5~5.0。
#   回退：FLY_SPARKLE_GEO=0。
GEO_LOCK_ON = os.environ.get("FLY_SPARKLE_GEO", "1") not in ("0", "false", "False", "off")
GEO_Z_MIN = float(os.environ.get("FLY_SPARKLE_GEO_ZMIN", "0.012"))   # 内圈亮紫占比下限
GEO_CONC_MIN = float(os.environ.get("FLY_SPARKLE_GEO_CONC", "3.0"))  # 聚集度下限
GEO_R = float(os.environ.get("FLY_SPARKLE_GEO_R", "0.85"))           # 内圈半径（× max(w,h)）
GEO_RING_IN = float(os.environ.get("FLY_SPARKLE_GEO_RING_IN", "1.15"))   # 外环内径（×内圈半径）
GEO_RING_OUT = float(os.environ.get("FLY_SPARKLE_GEO_RING_OUT", "2.0"))  # 外环外径（×内圈半径）
# 几何锁量测结果（F405）：accept_img() 判完就写进来，供 judge() 落 meta / 样本账本，
# 不清零也不跨帧污染 —— 每次都整组覆盖。
_LAST_GEO = {"in_z": None, "out_z": None, "conc": None, "ok": None}
# ★ F425（2026-12-24）：真 OCR 数字并集门 ——「白字结构门 或 真 OCR」，只加不减。
#   老板口径：不牺牲「紫花误放 0」的前提下，提高真闪光通过率。
#   落点：accept_img() 里现行路径本来会拒的帧，再给一次「真 OCR 读到距离数字」的证据机会。
#   三条硬门槛照旧：score>=OCR_GATE_LO、purple>=PURPLE_MIN、几何圈圈锁必须过（几何锁不可拆）。
#   今日 399 帧（真 22 段 / 假 307 段）实测：真段 16/22=72.7% → 20/22=90.9%，
#   假段 0/307=0.00%（不变，332 假帧 OCR 误读 0）。
OCR_UNION_ON = os.environ.get("FLY_SPARKLE_OCR_UNION", "1") not in ("0", "false", "False", "off")
OCR_GATE_LO = float(os.environ.get("FLY_SPARKLE_OCR_LO", "0.70"))     # OCR 通道最低模板分
OCR_MIN_CONF = float(os.environ.get("FLY_SPARKLE_OCR_CONF", "0.70"))  # 单字最低置信
OCR_MAX_PER_FRAME = int(os.environ.get("FLY_SPARKLE_OCR_MAX", "8"))   # 单帧 OCR 调用上限
_LAST_OCR = {"hit": False, "m": None, "conf": None, "why": ""}
_OCR_BUDGET = [0]
MOTION_SMALL_W = 640          # 背景平移估计用缩略图宽度
MOTION_LK_STEP = 24           # LK 网格步长（缩略图尺度）
MOTION_LK_MAX = 80.0          # 单点位移上限（缩略图尺度），超过视为跟踪失败
_MOT = {"prev": None, "shift": (0.0, 0.0), "resp": 0.0,
        "pc": (0.0, 0.0), "pcresp": 0.0, "hits": []}


def bg_shift(img):
    """估计当前帧相对上一帧的画面整体平移（像素，当前帧尺度）。返回 (dx, dy, resp)。

    主算法：固定网格点做稀疏 LK 光流，取位移中位数 —— 屏幕上的 UI / 特效 / 怪物
    是少数点，中位数天然把它们当异常值丢掉，剩下的就是「人物移动带来的画面平移」。
    对照算法：phaseCorrelate（旧版），只写进 bg_pc* 字段供离线比对，不参与残差计算。
    resp = 有效跟踪点占比，低于 ~0.15 说明这一帧没拿到可信背景位移。
    """
    try:
        H, W = img.shape[0], img.shape[1]
        sc = float(MOTION_SMALL_W) / max(1.0, float(W))
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        g = cv2.resize(g, (MOTION_SMALL_W, max(1, int(H * sc))), interpolation=cv2.INTER_AREA)
        gh, gw = g.shape[0], g.shape[1]
        prev = _MOT.get("prev")
        dx = dy = 0.0
        resp = 0.0
        pcx = pcy = 0.0
        pcresp = 0.0
        if prev is not None and getattr(prev, "shape", None) == g.shape:
            # ---- 对照：phaseCorrelate（符号取负，实测其返回反向量）----
            try:
                (pcx, pcy), pcresp = cv2.phaseCorrelate(prev.astype(np.float32), g.astype(np.float32))
            except Exception:
                pass
            # ---- 主算：LK 网格中位数 ----
            try:
                step = int(MOTION_LK_STEP)
                xs = np.arange(step, max(step + 1, gw - step), step, dtype=np.float32)
                ys = np.arange(step, max(step + 1, gh - step), step, dtype=np.float32)
                mx, my = np.meshgrid(xs, ys)
                pts = np.stack([mx.ravel(), my.ravel()], axis=1).reshape(-1, 1, 2)
                nxt, st, _err = cv2.calcOpticalFlowPyrLK(
                    prev, g, pts, None, winSize=(21, 21), maxLevel=3,
                    criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 20, 0.03))
                if nxt is not None and st is not None:
                    good = (st.reshape(-1) == 1)
                    if int(good.sum()) >= 8:
                        d = (nxt.reshape(-1, 2) - pts.reshape(-1, 2))[good]
                        keep = (np.abs(d[:, 0]) <= MOTION_LK_MAX) & (np.abs(d[:, 1]) <= MOTION_LK_MAX)
                        d = d[keep]
                        if len(d) >= 8:
                            dx = float(np.median(d[:, 0]))
                            dy = float(np.median(d[:, 1]))
                            resp = float(len(d)) / max(1.0, float(len(good)))
            except Exception:
                pass
        _MOT["prev"] = g
        _MOT["shift"] = (dx / max(1e-6, sc), dy / max(1e-6, sc))
        _MOT["resp"] = resp
        # 符号（2026-12-14 复算）：phaseCorrelate(prev, cur) 与 LK 一致，正值同样是
        #   「内容在屏幕上的位移」，不需要取负；两者都直接可用于残差计算。
        _MOT["pc"] = (pcx / max(1e-6, sc), pcy / max(1e-6, sc))
        _MOT["pcresp"] = float(pcresp)
        return _MOT["shift"][0], _MOT["shift"][1], resp
    except Exception:
        return 0.0, 0.0, 0.0


def motion_evidence(rows, update=True, dt_max=1.6, near_px=300.0):
    """给一组候选补「屏幕位移 vs 背景平移」证据（就地写字段，绝不改判定）。

    字段：
      mv_px   与上一帧最近的同类候选之间的屏幕位移（px）
      mv_dt   两帧时间差（s）
      mv_v    屏幕速度（px/s）
      mv_rel  残差 = |位移向量 − 背景平移|（px）—— 真 UI「飘」的核心证据
      bg_px   该帧背景整体平移量（px）
      bg_resp 背景平移可信度（<0.15 基本不可信）
    """
    if not MOTION_ON:
        return
    try:
        bgx, bgy = _MOT.get("shift", (0.0, 0.0))
        resp = float(_MOT.get("resp", 0.0) or 0.0)
        bg_px = float(np.hypot(bgx, bgy))
        _pc = _MOT.get("pc", (0.0, 0.0))
        bg_pc = float(np.hypot(_pc[0], _pc[1]))
        pc_resp = float(_MOT.get("pcresp", 0.0) or 0.0)
        now = time.time()
        prev = list(_MOT.get("hits") or [])
        for d in rows:
            try:
                cx, cy = float(d.get("cx", 0)), float(d.get("cy", 0))
                best = None
                for _t, _x, _y, _s in prev:
                    _dt = now - _t
                    if _dt <= 0.0 or _dt > dt_max:
                        continue
                    dd = float(np.hypot(cx - _x, cy - _y))
                    if dd > near_px:
                        continue
                    if best is None or dd < best[0]:
                        best = (dd, _t, _x, _y)
                d["bg_px"] = round(bg_px, 1)
                d["bg_resp"] = round(resp, 3)
                d["bg_pc_px"] = round(bg_pc, 1)       # 对照：phaseCorrelate 估值
                d["bg_pc_resp"] = round(pc_resp, 3)
                if best is None:
                    d["mv_px"] = None
                    d["mv_rel"] = None
                    d["mv_dt"] = None
                    d["mv_v"] = None
                    continue
                dist, _t, _x, _y = best
                hx, hy = cx - _x, cy - _y
                d["mv_px"] = round(dist, 1)
                d["mv_dt"] = round(now - _t, 3)
                d["mv_v"] = round(dist / max(1e-3, now - _t), 1)
                d["mv_rel"] = round(float(np.hypot(hx - bgx, hy - bgy)), 1)
            except Exception:
                continue
        if update:
            _MOT["hits"] = [(now, float(d.get("cx", 0)), float(d.get("cy", 0)),
                             float(d.get("score", 0) or 0)) for d in rows]
    except Exception:
        pass

# ★ F272-C 负样本留样：0.93 门槛下「假闪光」根本不入账，也就永远收不到反例，判据无法校准。
#   这里把被拦下的近阈候选也存一张，tag=reject_* 与正样本分开。
#   双重限额防爆量：每次 detect 最多 REJECT_MAX 条，且全局两条之间至少隔 REJECT_GAP 秒。
REJECT_ON = os.environ.get("FLY_SPARKLE_REJECT", "1") not in ("0", "false", "False", "off")
REJECT_MAX = int(os.environ.get("FLY_SPARKLE_REJECT_MAX", "1"))
REJECT_SC_MIN = float(os.environ.get("FLY_SPARKLE_REJECT_SC", "0.86"))
REJECT_GAP = float(os.environ.get("FLY_SPARKLE_REJECT_GAP", "20"))
_REJECT_LAST = [0.0]


def save_sample(img, hit, tag="", region=""):
    """把「闪光 UI + 后面的白色数字字符」裁下来存盘并记账。返回 (crop_path, zoom_path)。"""
    if not SAMPLE_ON or img is None or img.size == 0:
        return "", ""
    try:
        cx, cy = int(hit.get("cx", 0)), int(hit.get("cy", 0))
        w, h = max(8, int(hit.get("w", 8))), max(8, int(hit.get("h", 8)))
        key = (cx // 40, cy // 40)
        now = time.time()
        last = _SAMPLE_LAST.get(key)
        if last is not None and (now - last) < SAMPLE_COOL:
            return "", ""
        H, W = img.shape[0], img.shape[1]
        # 坐标越界（例如历史帧按 1600x900 存、当前 1200x675 回放）时夹到帧内，
        # 宁可位置偏一点也不产生空样本，rec 里用 clamped 标记以便剔除。
        clamped = False
        if not (0 <= cx < W and 0 <= cy < H):
            cx, cy = min(max(cx, 0), W - 1), min(max(cy, 0), H - 1)
            clamped = True
        # 右侧留 2.8w：距离数值紧跟在图标右边；下方留 2.4h：数值也可能在图标右下角
        x0, x1 = max(0, cx - int(w * 1.2)), min(W, cx + int(w * 2.8))
        y0, y1 = max(0, cy - int(h * 1.3)), min(H, cy + int(h * 2.4))
        if x1 - x0 < 12 or y1 - y0 < 12:
            return "", ""
        crop = img[y0:y1, x0:x1].copy()
        if crop.size == 0:
            return "", ""
        _SAMPLE_LAST[key] = now
        os.makedirs(SAMPLE_DIR, exist_ok=True)
        ts = time.strftime("%Y%m%d_%H%M%S")
        base = "sp_%s%03d_%s_dd%d_sc%03d" % (
            ts, int((now % 1) * 1000), (region or "na"),
            int(hit.get("dd", 0) or 0), int(round(float(hit.get("score", 0) or 0) * 100)))
        cp = os.path.join(SAMPLE_DIR, base + ".png")
        zp = os.path.join(SAMPLE_DIR, base + "_x4.png")
        cv2.imencode(".png", crop)[1].tofile(cp)
        big = cv2.resize(crop, (max(1, crop.shape[1] * 4), max(1, crop.shape[0] * 4)),
                         interpolation=cv2.INTER_NEAREST)
        cv2.imencode(".png", big)[1].tofile(zp)
        rec = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "ts": round(now, 3),
               "region": region or "", "tag": tag,
               "cx": cx, "cy": cy, "w": w, "h": h,
               "score": float(hit.get("score", 0) or 0),
               "purple": float(hit.get("purple", 0) or 0),
               "src": str(hit.get("src", "")),
               "dd": int(hit.get("dd", 0) or 0), "ddlen": int(hit.get("ddlen", 0) or 0),
               "dd_dy": hit.get("dd_dy"), "band": DD_BAND,
               # ★ F405：几何圈圈锁证据（reject 样本走 accept_img 时由 _LAST_GEO 带出）
               "geo": hit.get("geo", _LAST_GEO.get("ok")),
               "geo_in": hit.get("geo_in", _LAST_GEO.get("in_z")),
               "geo_out": hit.get("geo_out", _LAST_GEO.get("out_z")),
               "geo_conc": hit.get("geo_conc", _LAST_GEO.get("conc")),
               "mv_px": hit.get("mv_px"), "mv_rel": hit.get("mv_rel"),
               "mv_dt": hit.get("mv_dt"), "mv_v": hit.get("mv_v"),
               "bg_px": hit.get("bg_px"), "bg_resp": hit.get("bg_resp"),
               "bg_pc_px": hit.get("bg_pc_px"), "bg_pc_resp": hit.get("bg_pc_resp"),
               "frame": [W, H], "box": [x0, y0, x1, y1], "clamped": bool(clamped),
               "crop": cp, "zoom": zp}
        with io.open(os.path.join(SAMPLE_DIR, "samples.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return cp, zp
    except Exception:
        return "", ""


def sample_stats(path=None, days=None):
    """汇总 samples.jsonl：总数 / dd>=2 占比 / score 分布，用于校准判定。"""
    p = path or os.path.join(SAMPLE_DIR, "samples.jsonl")
    out = {"path": p, "n": 0, "dd_ge1": 0, "dd_ge2": 0, "dd0": 0,
           "sc_lt93": 0, "sc_ge93": 0, "regions": {}}
    if not os.path.exists(p):
        return out
    try:
        with io.open(p, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                out["n"] += 1
                dd = int(r.get("dd", 0) or 0)
                if dd >= 1:
                    out["dd_ge1"] += 1
                if dd >= 2:
                    out["dd_ge2"] += 1
                else:
                    if dd == 0:
                        out["dd0"] += 1
                if float(r.get("score", 0) or 0) >= 0.93:
                    out["sc_ge93"] += 1
                else:
                    out["sc_lt93"] += 1
                rg = r.get("region") or "na"
                out["regions"][rg] = out["regions"].get(rg, 0) + 1
    except Exception:
        pass
    return out


def sky_metrics(img):
    """返回 (blue, ground, lowgrad)：上半天空蓝占比 / 全屏地形色占比 / 上半极平滑占比"""
    h = img.shape[0]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    Hh = hsv[:, :, 0].astype(np.int16)
    Ss, Vv = hsv[:, :, 1], hsv[:, :, 2]
    t = max(1, int(h * 0.6))
    blue = float(((Hh[:t] >= 95) & (Hh[:t] <= 135) & (Ss[:t] >= 40) & (Vv[:t] >= 60)).mean())
    ground = float(((Hh >= 18) & (Hh <= 95) & (Ss >= 35) & (Vv >= 45)).mean())
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    sob = np.abs(cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3))
    lowgrad = float((sob[:t] < 8.0).mean())
    return blue, ground, lowgrad


def accept(score, purple, dd_ok=None, geo_ok=None):
    """三通道收判（2026-12-08 修正；2026-12-17 F321 加数字门）。

    通道1 模板直通：图标本体匹配度高就直接收，**不看紫色**。
          这是恢复第一版「界面出现闪光 UI 就记录」的口径：图标本体形状是硬证据，
          紫色只是渲染差异（遮挡、远景淡化、缩放抗锯齿都会让紫色掉到 2% 以下）。
          旧雷达标定真图标 0.910~0.979、空场景 0.771~0.833，0.88 落在分界之上。
          F272 修正：0.88 分界留白不足（T512=0.89、T507=0.88 零紫误报），抬到 TPL_PASS2=0.93。
    通道2 强紫色放宽：紫色 >=4% 时模板分 0.85 即可收。
    通道3 弱紫色：紫色 >=2% 时模板分 >=0.90（原 0.92 会误杀下限 0.910 的真图标）。

    F321 数字门：通道2/3 落在 [S_DD, DD_GATE_DIRECT) 的候选，还必须有「图标下方一行数字」
    （dd_ok=True）。调用点用 accept_img() 传证据；直接调 accept() 不传 dd_ok 时，
    该分数段一律按「无数字」处理（保守拒），需要旧行为请设 FLY_SPARKLE_DD_GATE=0。

    F323（2026-12-17）：数字门下界由 S_DD(0.86) 下移到 DD_GATE_LO(=S_STRONG=0.85)，
    通道2「强紫放宽」不再绕过数字门 —— 修掉「0.859 无数字放行、0.900 无数字被拒」的倒挂。

    F405（2026-12-24 老板第 3、4 问）：新增几何圈圈锁 geo_ok，并把「高分直通」从
    「无条件放行」改成「过了几何锁 OR 过了数字门才放行」——不是一刀切取消直通：
      · 直通当初为什么设（老板问「当初为什么设立的」）：F132 要恢复第一版「界面出现闪光 UI
        就记录」的口径，依据旧雷达 flash_radar.py 标定（真图标模板分 0.910~0.979、空场景
        0.771~0.833，分界约 0.87）。它要救的是「图标贴屏幕边缘 / 被特效压住，下方数字不在
        画内」这类真点——这类点数字必然读不到，一刀切砍掉就会漏收。
      · 但它的漏洞就是老板点名的 4272,3842 那种：score 0.964 直通，压根不查数字。
        所以 F405 不是取消直通，而是给它补一道「总得有一条证据」的门：几何锁或数字门。
    geo_ok=None 表示调用方没提供几何证据（离线工具/旧调用），此时直通与中段都按旧行为走，
    保证 accept() 的既有调用点不被暗中改判。
    """
    if score >= TPL_PASS2:
        if geo_ok is None and dd_ok is None:
            return True
        if not GEO_LOCK_ON:
            return True
        return bool(geo_ok is True or dd_ok is True)
    if purple >= PURPLE_STRONG and score >= S_STRONG:
        pass
    elif purple >= PURPLE_MIN and score >= S_WEAKTPL:
        pass
    else:
        return False
    if GEO_LOCK_ON and geo_ok is not None and geo_ok is not True:
        return False
    if DD_GATE_ON and DD_GATE_DIRECT > score >= DD_GATE_LO and dd_ok is not True:
        return False
    return True


def geom_lock(img, cx, cy, w, h):
    """F405：几何圈圈锁（老板附图「圈圈判定.jpg」的两个红圈落成算法）。

    内圈（紫心）半径 GEO_R×max(w,h)，外环（孤立性）1.15~2.0 倍内圈半径；
    亮紫口径沿用 purple_ratio 的 F317 门：H 120~170、S>50、V>=PURPLE_V_MIN(180)、B>=R-20。
    返回 (ok, in_z, out_z, conc)。量测值同时写入模块级 _LAST_GEO 供记账。
    任何异常/尺寸非法一律返回 False（几何锁失效时宁可交给数字门，不静默放行）。
    """
    if not GEO_LOCK_ON:
        _LAST_GEO.update({"in_z": None, "out_z": None, "conc": None, "ok": None})
        return True, None, None, None
    try:
        icx, icy = int(round(cx)), int(round(cy))
        H, W = img.shape[0], img.shape[1]
        if not (0 <= icx < W and 0 <= icy < H) or w <= 2 or h <= 2:
            raise ValueError("bad roi")
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        Hc = hsv[:, :, 0].astype(np.int32)
        Sc = hsv[:, :, 1].astype(np.int32)
        Vc = hsv[:, :, 2].astype(np.int32)
        Bc = img[:, :, 0].astype(np.int32)
        Rc = img[:, :, 2].astype(np.int32)
        z = ((Hc >= 120) & (Hc <= 170) & (Sc > 50) & (Vc >= PURPLE_V_MIN)
             & (Bc >= Rc - 20))
        r_in = max(1.0, GEO_R * float(max(w, h)))
        mi = np.zeros((H, W), np.uint8)
        cv2.circle(mi, (icx, icy), int(round(r_in)), 255, -1)
        mi_b = mi.astype(bool)
        if mi_b.sum() < 8:
            raise ValueError("empty inner")
        mo = np.zeros((H, W), np.uint8)
        cv2.circle(mo, (icx, icy), int(round(r_in * GEO_RING_OUT)), 255, -1)
        cv2.circle(mo, (icx, icy), int(round(r_in * GEO_RING_IN)), 0, -1)
        mo_b = mo.astype(bool)
        if mo_b.sum() < 8:
            raise ValueError("empty ring")
        in_z = float(z[mi_b].mean())
        out_z = float(z[mo_b].mean())
        conc = in_z / (out_z + 0.005)
        ok = bool(in_z >= GEO_Z_MIN and conc >= GEO_CONC_MIN)
    except Exception:
        _LAST_GEO.update({"in_z": None, "out_z": None, "conc": None, "ok": False})
        return False, None, None, None
    _LAST_GEO.update({"in_z": round(in_z, 4), "out_z": round(out_z, 4),
                      "conc": round(conc, 2), "ok": ok})
    return ok, round(in_z, 4), round(out_z, 4), round(conc, 2)


def ocr_gate(img, cx, cy, w, h):
    """F425：真 OCR 数字门（与 dd_struct_ok 并联的那一路数字证据）。

    和 dd_struct_ok 的区别：那个只数图标下方「白字形」的个数（数字被描边压窄、
    连笔或者只有 2 位时数不满就失手）；这个走 digit_ocr 的真字符识别，直接读
    「<数字>m」的距离值，F421 已把读数回归修到 52/54、假点误读 0。

    返回 (ok, m, conf)；未开启 / 预算用尽 / 读不出 / 置信不够一律返回 (False, None, None)。
    读到的 m 和 conf 会写进模块级 _LAST_OCR，供样本账本与调试用。
    """
    _LAST_OCR.update({"hit": False, "m": None, "conf": None, "why": ""})
    if not OCR_UNION_ON:
        _LAST_OCR["why"] = "off"
        return False, None, None
    if _OCR_BUDGET[0] >= OCR_MAX_PER_FRAME:
        _LAST_OCR["why"] = "budget"
        return False, None, None
    _OCR_BUDGET[0] += 1
    try:
        import digit_ocr as _do
    except Exception:
        _LAST_OCR["why"] = "noimport"
        return False, None, None
    _bx = int(round(cx - w / 2.0))
    _by = int(round(cy - h / 2.0))
    try:
        _r = _do.read_distance_best(img, (_bx, _by, int(w), int(h)))
    except Exception:
        _LAST_OCR["why"] = "exc"
        return False, None, None
    if not _r or not _r.get("ok"):
        _LAST_OCR["why"] = "noread"
        return False, None, None
    _m = int(_r.get("m") or 0)
    _cf = float(_r.get("conf") or 0.0)
    _LAST_OCR.update({"m": _m, "conf": round(_cf, 3)})
    if _m <= 0:
        _LAST_OCR["why"] = "m0"
        return False, _m, _cf
    if _cf < OCR_MIN_CONF:
        _LAST_OCR["why"] = "lowconf"
        return False, _m, _cf
    _LAST_OCR.update({"hit": True, "why": "ok"})
    return True, _m, _cf


def pierce_ok(img, cx, cy, w, h, sc, p):
    """F274-C2 / F425：底部 HUD 屏蔽带的穿透证据。

    老板口径的原话是「分数 + 紫色 + 下方有距离数值」三重证据才允许穿透全宽 HUD 带。
    F425 起，第二路数字证据（真 OCR 读到「<数字>m」）与白字结构证据地位相同 ——
    贴地真闪光的数字常被描边压窄，白字结构数不满，但真 OCR 读得出。
    """
    if dd_struct_ok(img, cx, cy, w, h, sc, p):
        return True
    if sc >= OCR_GATE_LO and p >= PURPLE_MIN and ocr_gate(img, cx, cy, w, h)[0]:
        return True
    return False


def accept_img(img, sc, p, cx, cy, w, h):
    """F321：带数字门的 accept 包装（唯一推荐的判定入口）。

    高分直通、低分直接判死，都不额外跑数字检测；只有夹在中间那一段才去
    图标下方扫一遍白字形（distance_digits），因此单帧最多多付 1~3 次小 ROI 扫描。
    F323：中间段下界从 S_DD 下移到 min(S_DD, DD_GATE_LO)（默认 0.85），
    让「强紫放宽通道」也不再绕过数字门。

    F405：全段接入几何圈圈锁 geom_lock()：
      · 直通段（score>=DD_GATE_DIRECT）：先量几何，过了直接收；不过则再花一次数字扫描，
        数字门过也收 —— 直通不再是「无条件」。
      · 中间段：几何锁与数字门**都要过**（双证据）。紫门本身照旧由 accept() 判。
      · 低分段（sc<_lo 或紫不够）：不量几何、不扫数字，直接交给 accept() 拒，零额外开销。
    """
    _lo = min(S_DD, DD_GATE_LO) if DD_GATE_ON else S_DD
    if not DD_GATE_ON and not GEO_LOCK_ON:
        _LAST_GEO.update({"in_z": None, "out_z": None, "conc": None, "ok": None})
        return accept(sc, p)
    if sc >= DD_GATE_DIRECT:
        if not GEO_LOCK_ON:
            _LAST_GEO.update({"in_z": None, "out_z": None, "conc": None, "ok": None})
            return True
        _g, _iz, _oz, _cc = geom_lock(img, cx, cy, w, h)
        if _g:
            return True
        _dd = dd_struct_ok(img, cx, cy, w, h, sc, p, lo=DD_GATE_LO)
        return accept(sc, p, dd_ok=_dd, geo_ok=False)
    if sc < _lo or p < PURPLE_MIN:
        # ★ F425：这一段原本直接判死。现在只对「分数进得了 OCR 通道、紫也够」的帧
        #   补一次几何锁 + 真 OCR —— 几何锁过且真读到距离数字才收，其余原路返回，
        #   不改变任何既有拒收行为。
        if GEO_LOCK_ON and sc >= OCR_GATE_LO and p >= PURPLE_MIN:
            _g2, _iz2, _oz2, _cc2 = geom_lock(img, cx, cy, w, h)
            if _g2 and ocr_gate(img, cx, cy, w, h)[0]:
                return True
        _LAST_GEO.update({"in_z": None, "out_z": None, "conc": None, "ok": None})
        return accept(sc, p)
    _g, _iz, _oz, _cc = geom_lock(img, cx, cy, w, h)
    _dd = dd_struct_ok(img, cx, cy, w, h, sc, p, lo=_lo)
    # ★ F425：白字结构门失手（数字被描边压窄 / 连笔 / 只有 2 位）时，真 OCR 读到
    #   「<数字>m」距离即放行 —— 这就是「白字门 或 真 OCR」的或门。几何锁必须过。
    if (not _dd) and _g and sc >= OCR_GATE_LO and ocr_gate(img, cx, cy, w, h)[0]:
        return True
    return accept(sc, p, dd_ok=_dd, geo_ok=_g)


def in_ui_block(cx, cy, img_w, img_h):
    """F272：检测框中心是否落在 UI 屏蔽带（小地图 / 右侧栏 / 底部 HUD / 屏幕四边）。

    candidates() 早就在 HSV 掩膜上抠掉了 UI_BLOCK，但全屏模板通道 match_full()
    从不做这项检查——这是结构性缺口：模板通道可以命中屏蔽区任意纹理。
    实测 266 条轨迹里 4 条首框落在此带内（T500/T502/T512/T518），全部为误报。
    """
    if not img_w or not img_h:
        return False
    nx = float(cx) / float(img_w)
    ny = float(cy) / float(img_h)
    for (x1, y1, x2, y2) in UI_BLOCK:
        if x1 <= nx <= x2 and y1 <= ny <= y2:
            return True
    return False


def dd_struct_ok(img, cx, cy, w, h, sc, p, lo=None):
    """F274-C2：图标正下方是否存在「<数字>m」距离数值结构。

    老板口径：闪光 UI 标记在精灵边上，精灵跑动 => UI 在屏幕里飘，人物高速移动
    => 图标下面的数字字符快速变动。真机上这行数字是距离值（实测 39m / 82m / 81m），
    行位置贴在图标正下方：F272 两条正样本实测 1.24~1.34 倍图标高，F321 回算全量样本后
    区间定为 `DD_ROW_LO~DD_ROW_HI = 0.60~1.45`（真点最低 dy≈0.62，数字可压到图标框内侧）。

    F321 起本函数成为 accept_img() 数字门的判据：中等分数段（S_DD ~ DD_GATE_DIRECT）
    必须有这条结构才算真闪光；同时继续承担 UI 屏蔽带穿透与补收通道的证据。

    调用前后保存/恢复 _LAST_DY/_LAST_DX，避免污染本帧后续命中的 dd_dy 记录。
    """
    if not DD_STRUCT_ON:
        return False
    if sc < (S_DD if lo is None else float(lo)) or p < PURPLE_MIN:
        return False
    keep_dy = _LAST_DY[0]
    keep_dx = _LAST_DX[0]
    ok = False
    try:
        _n, _l = distance_digits(img, cx, cy, w, h, band="below")
        _dy = _LAST_DY[0]
        ok = bool(_l >= DD_MIN_LEN and _dy is not None and DD_ROW_LO <= _dy <= DD_ROW_HI)
    except Exception:
        ok = False
    _LAST_DY[0] = keep_dy
    _LAST_DX[0] = keep_dx
    return ok


class Judge(object):
    """统一判据。模板只加载一次；候选邻域精判只在 HSV 候选处做局部匹配。"""

    def __init__(self, tpl_path, ref_w=REF_WIDTH):
        self.tpl = imread_u(tpl_path)
        if self.tpl is None:
            raise IOError("模板缺失: %s" % tpl_path)
        self.tpl_gray = cv2.cvtColor(self.tpl, cv2.COLOR_BGR2GRAY)
        self.ref_w = ref_w
        self._scale_cache = {}
        self._screen_w = ref_w

    def _tpl_at(self, scale):
        k = round(scale, 4)
        t = self._scale_cache.get(k)
        if t is None:
            th = max(8, int(round(self.tpl_gray.shape[0] * scale)))
            tw = max(8, int(round(self.tpl_gray.shape[1] * scale)))
            t = cv2.resize(self.tpl_gray, (tw, th), interpolation=cv2.INTER_AREA)
            if len(self._scale_cache) > 60:
                self._scale_cache.clear()
            self._scale_cache[k] = t
        return t

    # ---------- HSV 候选（沿用 F89 实测参数） ----------
    def candidates(self, img, near=False):
        """紫色候选。near=True 走"近距大图标"通道（只放宽尺寸，不下调判定门槛）。"""
        h, w = img.shape[:2]
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        H, S, V = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
        m = (((H >= H_LO) & (H <= H_HI)) & (S >= S_MIN_HSV) & (V >= V_MIN_HSV)).astype(np.uint8)
        for (x1, y1, x2, y2) in UI_BLOCK:
            m[int(y1 * h):int(y2 * h), int(x1 * w):int(x2 * w)] = 0
        if near:
            area_min, area_max = AREA_MIN, AREA_MAX_NEAR
            side_min, side_max = NEAR_MIN_SIDE, SIDE_MAX_NEAR
            aspect = ASPECT_NEAR
            white_ratio = WHITE_RATIO_NEAR
        else:
            area_min, area_max = AREA_MIN, AREA_MAX
            side_min, side_max = SIDE_MIN, SIDE_MAX
            aspect = ASPECT
            white_ratio = WHITE_RATIO
        n, lab, stats, cents = cv2.connectedComponentsWithStats(m, 8)
        out = []
        for i in range(1, n):
            x, y, ww, hh, a = stats[i]
            if not (area_min <= a <= area_max):
                continue
            if not (side_min <= ww <= side_max and side_min <= hh <= side_max):
                continue
            if not (aspect[0] <= ww / max(1, hh) <= aspect[1]):
                continue
            if a / float(ww * hh) < 0.25:
                continue
            sub_v = V[y:y + hh, x:x + ww]
            sub_s = S[y:y + hh, x:x + ww]
            if ((sub_v > 195) & (sub_s < 75)).mean() < white_ratio:
                continue
            out.append((int(cents[i][0]), int(cents[i][1]), int(ww), int(hh), int(a)))
        out.sort(key=lambda t: -t[4])
        ded = []
        for c in out:
            if all(abs(c[0] - d[0]) > 24 or abs(c[1] - d[1]) > 24 for d in ded):
                ded.append(c)
        return ded

    # ---------- 模板匹配（尺度基准一律按整屏宽度，避免 ROI 宽度导致尺度错误） ----------
    def match_full(self, img):
        self._screen_w = img.shape[1]
        small = cv2.resize(img, None, fx=HALF_RES, fy=HALF_RES, interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        base = small.shape[1] / float(self.ref_w)
        best = None
        for k in SCALES:
            t = self._tpl_at(base * k)
            if t.shape[0] >= gray.shape[0] or t.shape[1] >= gray.shape[1]:
                continue
            res = cv2.matchTemplate(gray, t, cv2.TM_CCOEFF_NORMED)
            _, mx, _, loc = cv2.minMaxLoc(res)
            if best is None or mx > best[0]:
                best = (float(mx), loc, (t.shape[1], t.shape[0]))
        if best is None:
            return 0.0, (0, 0), (0, 0)
        inv = 1.0 / HALF_RES
        return (best[0],
                (int(round((best[1][0] + best[2][0] / 2.0) * inv)),
                 int(round((best[1][1] + best[2][1] / 2.0) * inv))),
                (int(best[2][0] * inv), int(best[2][1] * inv)))

    def match_sub(self, sub, near_x, near_y):
        """候选邻域匹配：只认靠近候选中心的响应峰。"""
        small = cv2.resize(sub, None, fx=HALF_RES, fy=HALF_RES, interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        base = self._screen_w / float(self.ref_w)
        best = None
        for k in SCALES:
            t = self._tpl_at(base * k)
            if t.shape[0] >= gray.shape[0] or t.shape[1] >= gray.shape[1]:
                continue
            res = cv2.matchTemplate(gray, t, cv2.TM_CCOEFF_NORMED)
            px, py = int(near_x * HALF_RES), int(near_y * HALF_RES)
            rx = max(4, int(t.shape[1] * 1.2))
            ry = max(4, int(t.shape[0] * 1.2))
            x0 = max(0, px - rx); x1 = min(res.shape[1], px + rx + 1)
            y0 = max(0, py - ry); y1 = min(res.shape[0], py + ry + 1)
            if x0 >= x1 or y0 >= y1:
                continue
            win = res[y0:y1, x0:x1]
            mx = float(win.max())
            iy, ix = np.unravel_index(int(win.argmax()), win.shape)
            if best is None or mx > best[0]:
                best = (mx, (x0 + ix, y0 + iy), (t.shape[1], t.shape[0]))
        if best is None:
            return 0.0, (near_x, near_y), (16, 16)
        inv = 1.0 / HALF_RES
        return (best[0],
                (int(round((best[1][0] + best[2][0] / 2.0) * inv)),
                 int(round((best[1][1] + best[2][1] / 2.0) * inv))),
                (int(best[2][0] * inv), int(best[2][1] * inv)))

    # ---------- 对外主判据 ----------
    def judge(self, img, sky_boost=0.0):
        """返回 (hits, meta)。
        hits: [{'cx','cy','w','h','score','purple','src'}]，按模板分降序
        meta: {'sky','blue','ground','lowgrad','cands'}
        sky_boost 默认 0.0：天空不否决、不加码（旧守卫的否决逻辑已废弃）。
        """
        if img is None:
            return [], {"sky": False, "blue": 0.0, "ground": 0.0, "lowgrad": 0.0, "cands": 0}
        _OCR_BUDGET[0] = 0     # ★ F425：每帧重置真 OCR 预算，防止多候选拖慢单帧判定
        if MOTION_ON:
            try:
                bg_shift(img)     # ★ F274-B：每帧估一次画面整体平移，供下方残差用
            except Exception:
                pass
        blue, ground, lowgrad = sky_metrics(img)
        sky = (blue >= 0.72 and lowgrad >= 0.40 and ground <= 0.30)
        cands = self.candidates(img)
        near = self.candidates(img, near=True)
        # 近距通道只补旧通道漏掉的大图标；与常规候选 24px 内视为同一个，不重复精判
        extra = [c for c in near
                 if all(abs(c[0] - d[0]) > 24 or abs(c[1] - d[1]) > 24 for d in cands)]
        cands_all = cands + extra
        hits = []

        sc, (cx, cy), (tw, th) = self.match_full(img)
        roi = img[max(0, cy - th // 2):cy + th // 2, max(0, cx - tw // 2):cx + tw // 2]
        p = purple_ratio(roi)
        ok = accept_img(img, sc, p, cx, cy, tw, th)   # ★ F321：中等分数段必须带下方数字
        ui_blocked = 0
        rej = []   # ★ F272-C：被拦下的近阈候选，仅留样本，不参与判定
        if ok and UIBLOCK_CHECK and in_ui_block(cx, cy, img.shape[1], img.shape[0]):
            # ★ F274-C2：底部 HUD 带整条全宽会误伤贴地出现的真闪光（实测 9 帧 (646~650,721)
            #   被拦但确为紫菱形+81m）。具备「分数+紫色+下方距离数值」三重证据时允许穿透。
            if DD_PIERCE_UIBLOCK and pierce_ok(img, cx, cy, tw, th, sc, p):
                pass
            else:
                ok = False
                ui_blocked += 1
            if REJECT_ON:
                rej.append({"cx": cx, "cy": cy, "w": tw, "h": th, "score": round(sc, 4),
                            "purple": round(p, 4), "src": "tpl", "why": "uiblock"})
        if not ok and not rej and REJECT_ON and (sc >= REJECT_SC_MIN or p >= PURPLE_MIN):
            rej.append({"cx": cx, "cy": cy, "w": tw, "h": th, "score": round(sc, 4),
                        "purple": round(p, 4), "src": "tpl", "why": "reject"})
        if ok:
            hits.append({"cx": cx, "cy": cy, "w": tw, "h": th,
                         "score": round(sc, 4), "purple": round(p, 4), "src": "tpl"})

        # 多目标：每一个 HSV 候选都自己过一次邻域精判。
        # 2026-12-08 修正：原实现在第一个通过的候选后 break，导致同屏多个闪光只记得到 1 个主点 + 1 个候选，
        # 其余全部丢失（老板实测「狼嚎山谷找到了、其他没找到」的直接原因之一）。现改为全收 + 去重。
        for c in cands_all:
            if ok and abs(c[0] - cx) <= max(16, tw * 1.2) and abs(c[1] - cy) <= max(16, th * 1.2):
                continue
            r = int(max(c[2], c[3]) * 3.0) + 24
            x0, y0 = max(0, c[0] - r), max(0, c[1] - r)
            x1, y1 = min(img.shape[1], c[0] + r), min(img.shape[0], c[1] + r)
            sub = img[y0:y1, x0:x1]
            if sub.size == 0:
                continue
            sc2, (cx2, cy2), (tw2, th2) = self.match_sub(sub, c[0] - x0, c[1] - y0)
            roi2 = img[max(0, cy2 - th2 // 2):cy2 + th2 // 2, max(0, cx2 - tw2 // 2):cx2 + tw2 // 2]
            p2 = purple_ratio(roi2)
            if not accept_img(img, sc2, p2, cx2, cy2, tw2, th2):   # ★ F321：候选通道同门
                if REJECT_ON and sc2 >= REJECT_SC_MIN and len(rej) < max(1, REJECT_MAX) * 3:
                    rej.append({"cx": cx2, "cy": cy2, "w": tw2, "h": th2, "score": round(sc2, 4),
                                "purple": round(p2, 4), "src": "cand", "why": "reject"})
                continue
            if UIBLOCK_CHECK and in_ui_block(cx2, cy2, img.shape[1], img.shape[0]):
                # ★ F274-C2：同主通道，结构证据可穿透底部 HUD 带
                if not (DD_PIERCE_UIBLOCK and pierce_ok(img, cx2, cy2, tw2, th2, sc2, p2)):
                    ui_blocked += 1
                    continue
            # 同一图标可能被多个候选框住，24px 内视为同一点，不重复入账
            if any(abs(cx2 - h["cx"]) <= 24 and abs(cy2 - h["cy"]) <= 24 for h in hits):
                continue
            hits.append({"cx": cx2, "cy": cy2, "w": tw2, "h": th2,
                         "score": round(sc2, 4), "purple": round(p2, 4), "src": "cand"})

        # ★ F274-C：距离数值结构补收（只补收不加严；accept() 不动）
        #   老板口径：「闪光 UI 是标记在精灵边上的……UI 图标下面的数字字符会快速变动」。
        #   真机上这行数字就是「<数字>m」距离值，行位置稳定贴在图标正下方 1.1~1.55 倍图标高。
        #   这里只在已被 accept() 拦下的候选里做增量放行，避免把已经好用的判据改坏。
        dd_added = 0
        if DD_STRUCT_ON and rej:
            _saved_dy = _LAST_DY[0]
            _keep = []
            for d in rej:
                picked = False
                try:
                    if d.get("score", 0) >= S_DD and d.get("purple", 0) >= PURPLE_MIN:
                        # ★ F405：补收通道同样必须过几何圈圈锁，否则「花 + 两个高光碎片」
                        #   会从这条后门重新溜进来（老板点名 2268,4412 / 4718,2044 即这条路）。
                        _gok = True
                        if GEO_LOCK_ON:
                            _gok = geom_lock(img, d["cx"], d["cy"], d["w"], d["h"])[0]
                        _dn, _dl = distance_digits(img, d["cx"], d["cy"], d["w"], d["h"], band="below")
                        _ddy = _LAST_DY[0]
                        if (bool(_gok)
                                and _dl >= DD_MIN_LEN and _ddy is not None
                                and DD_ROW_LO <= _ddy <= DD_ROW_HI
                                and not any(abs(d["cx"] - h["cx"]) <= 24 and abs(d["cy"] - h["cy"]) <= 24
                                            for h in hits)):
                            hits.append({"cx": d["cx"], "cy": d["cy"], "w": d["w"], "h": d["h"],
                                         "score": d["score"], "purple": d["purple"],
                                         "src": "dd", "dd_dy": _ddy})
                            picked = True
                            dd_added += 1
                except Exception:
                    picked = False
                if not picked:
                    _keep.append(d)
            rej = _keep
            _LAST_DY[0] = _saved_dy

        # ★ F274-B：正负候选都补「屏幕位移 vs 背景平移」证据（只记账，不改 accept）
        if MOTION_ON:
            try:
                motion_evidence(rej, update=False)    # 被拦候选先算，用的是上一帧命中
                motion_evidence(hits, update=True)    # 命中再算，并把本帧写入历史
            except Exception:
                pass
        hits.sort(key=lambda d: -d["score"])
        # ★ F272：给每条命中补上「图标后是否有白色距离数值」的证据（shadow，不改判定）。
        #   sparkle_watch / live worker 会把 dd 写进台账，攒够真样本后用来自动区分
        #   「真有距离数值的真闪光」和「纯纹理误报」。
        for d in hits:
            try:
                d["dd"], d["ddlen"] = distance_digits(img, d["cx"], d["cy"], d["w"], d["h"])
                d["dd_dy"] = _LAST_DY[0]
            except Exception:
                d["dd"], d["ddlen"] = 0, 0
            # ★ F405：把几何圈圈锁的量测值一并记账（只记证据，供样本账本与离线校准）。
            try:
                _g, _iz, _oz, _cc = geom_lock(img, d["cx"], d["cy"], d["w"], d["h"])
                d["geo"], d["geo_in"], d["geo_out"], d["geo_conc"] = _g, _iz, _oz, _cc
            except Exception:
                d["geo"], d["geo_in"], d["geo_out"], d["geo_conc"] = None, None, None, None
        # ★ F272-B：现场留样本 —— 命中即裁「图标 + 后面的白色数值」，供后续校准判定用。
        if SAMPLE_ON and hits:
            _rg = getattr(self, "region", "") or ""
            for d in hits[:max(1, SAMPLE_MAX)]:
                try:
                    save_sample(img, d, tag="judge", region=_rg)
                except Exception:
                    pass
        # ★ F272-C：负样本留样 —— 被拦下的近阈候选也存一张（tag=reject_*）。
        #   全局节流：两条之间至少 REJECT_GAP 秒，避免 2.5 帧/秒时把磁盘灌满。
        if SAMPLE_ON and REJECT_ON and rej:
            _now = time.time()
            if (_now - _REJECT_LAST[0]) >= REJECT_GAP:
                _rg = getattr(self, "region", "") or ""
                for d in rej[:max(1, REJECT_MAX)]:
                    try:
                        d["dd"], d["ddlen"] = distance_digits(img, d["cx"], d["cy"], d["w"], d["h"])
                        d["dd_dy"] = _LAST_DY[0]
                    except Exception:
                        d["dd"], d["ddlen"] = 0, 0
                    try:
                        _cp, _zp = save_sample(img, d, tag="reject_" + str(d.get("why", "")), region=_rg)
                    except Exception:
                        _cp = ""
                    if _cp:
                        _REJECT_LAST[0] = time.time()
                        break
        meta = {"sky": bool(sky), "blue": round(blue, 3), "ground": round(ground, 3),
                "lowgrad": round(lowgrad, 3), "cands": len(cands_all),
                "near": len(extra), "uiblock": ui_blocked, "rej": len(rej),
                "tpl": round(sc, 4), "tpl_purple": round(p, 4),
                "dd": (hits[0].get("dd", 0) if hits else 0),
                "ddlen": (hits[0].get("ddlen", 0) if hits else 0),
                "dd_dy": (hits[0].get("dd_dy") if hits else None),
                "dd_add": dd_added}
        if DD_DEBUG_REJ and rej:
            meta["rej_rows"] = [{"cx": d["cx"], "cy": d["cy"], "w": d["w"], "h": d["h"],
                                 "score": d.get("score"), "purple": d.get("purple"),
                                 "why": d.get("why")} for d in rej[:5]]
        return hits, meta

    # ---------- 截图（保留雷达"一眼看出在哪"的体验） ----------
    @staticmethod
    def save_hit(img, hit, out_dir, tag="", extra=""):
        """存两张：整帧（画框 + 十字 + 坐标文字）与以图标为中心的 5 倍放大裁剪。
        返回 (full_path, zoom_path)。"""
        try:
            os.makedirs(out_dir, exist_ok=True)
            ts = time.strftime("%Y%m%d_%H%M%S")
            cx, cy = int(hit["cx"]), int(hit["cy"])
            tw, th = max(8, int(hit["w"])), max(8, int(hit["h"]))
            vis = img.copy()
            h, w = vis.shape[:2]
            cv2.rectangle(vis, (cx - tw // 2, cy - th // 2),
                          (cx + tw // 2, cy + th // 2), (0, 0, 255), 3)
            cv2.drawMarker(vis, (cx, cy), (0, 255, 255), cv2.MARKER_CROSS, 42, 2)
            txt = "%s (%d,%d)" % (ts, cx, cy)
            if extra:
                txt += " " + str(extra)
            cv2.putText(vis, txt, (max(8, cx - tw * 3), max(28, cy - th * 2)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.75, (0, 255, 255), 2)
            suffix = ("_" + tag) if tag else ""
            full = os.path.join(out_dir, "hit_%s%s.png" % (ts, suffix))
            cv2.imencode(".png", vis)[1].tofile(full)
            m = max(12, th)
            y0, y1 = max(0, cy - int(m * 1.4)), min(h, cy + int(m * 1.7))
            x0, x1 = max(0, cx - int(m * 1.7)), min(w, cx + int(m * 1.4))
            crop = vis[y0:y1, x0:x1]
            zoom = os.path.join(out_dir, "hit_%s%s_zoom.png" % (ts, suffix))
            if crop.size:
                cv2.imencode(".png", cv2.resize(crop, (crop.shape[1] * 5, crop.shape[0] * 5),
                                               interpolation=cv2.INTER_NEAREST))[1].tofile(zoom)
            else:
                zoom = ""
            return full, zoom
        except Exception:
            return "", ""


# ★ F269（2026-12-13 老板「闪光发现后，怎么感觉是我的手机在发出闪光警报音效，而不是音响？查一下」）
#   查清了，闪光警报**全项目只有一个声音出口**，就是下面这个 beep()：
#       sparkle_watch.py:243  sj.beep(strong=...)  ← 命中回调里唯一一次调用
#       beep() 内 winsound.Beep(1200,110) / winsound.Beep(1600,150)
#   而 `winsound.Beep(freq, dur)` **不是播放音频文件**，是调 Beep 驱动发单频方波：
#     · 有主板蜂鸣器的机器 → 响那颗机箱小喇叭，跟音响、声卡、系统音量全都无关；
#     · 没蜂鸣器的机器（多数新板）→ 由默认音频设备合成一个尖细方波。
#   两种都是"嘀——"的电子音，音色天生像手机/电子表提示音，所以老板"像手机在响"是准确观感，
#   但声源在电脑，跟手机无任何关系（全套代码里没有任何 adb 声音/手机音频通道）。
#   额外一个坏处：Beep 是**同步阻塞**，强命中要卡 110+150=260ms 探针线程，命中密集时掉采样帧。
#   现在改成：默认走音频设备（=音响，音量跟系统音量走，异步不阻塞）；
#   想回到原来那种"滴滴"就把 SPARKLE_ALERT_MODE 改成 'speaker'。
SPARKLE_ALERT_MODE = "audio"     # 'audio'=走音响/默认音频设备（异步）  'speaker'=原 Beep 蜂鸣
SPARKLE_ALERT_WAV = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "assets", "sparkle_alert.wav")   # 放这个文件就优先播它

# ★ F465（2026-12-30 老板「只响铃，不再截图，把铃声关闭了」）：
#   命中提示音**默认关闭**。F465 之后每个命中都会当场落 sparkle_live 并在地图上打点、
#   弹窗里还能翻确认截图，声音已经没用了，半夜挂机时反而吵人。
#   需要恢复：环境变量 FLY_SPARKLE_ALERT=1（或把下面的常量改 True），全项目声音出口只有
#   beep() 这一个函数，改一处即全静默，不需要动任何调用点。
SPARKLE_ALERT_ON = False


def alert_on():
    """当前是否允许响铃。默认 False（静默）；FLY_SPARKLE_ALERT=1 打开。"""
    v = os.environ.get("FLY_SPARKLE_ALERT")
    if v is None or str(v).strip() == "":
        return bool(SPARKLE_ALERT_ON)
    return str(v).strip().lower() not in ("0", "false", "off", "no", "none")


def beep(strong=True):
    """命中提示音：强命中两声，弱命中一声。**默认静默（F465）**。

    F269：默认走音频设备（音响），异步播放不阻塞探针线程；`SPARKLE_ALERT_MODE='speaker'`
    恢复原来的 winsound.Beep 蜂鸣（主板小喇叭 / 声卡合成尖音，听着像手机）。
    F465：最前面先判 alert_on()，关着时直接 return，连兜底蜂鸣也不发。
    """
    if not alert_on():
        return
    try:
        import winsound
        if SPARKLE_ALERT_MODE == "speaker":
            winsound.Beep(1200, 110)
            if strong:
                winsound.Beep(1600, 150)
            return
        # audio 通道：有自定义 WAV 就用它，否则用系统提示音；都异步、都走默认播放设备
        if SPARKLE_ALERT_WAV and os.path.isfile(SPARKLE_ALERT_WAV):
            winsound.PlaySound(SPARKLE_ALERT_WAV,
                               winsound.SND_FILENAME | winsound.SND_ASYNC
                               | winsound.SND_NODEFAULT)
            if strong:
                winsound.PlaySound(SPARKLE_ALERT_WAV,
                                   winsound.SND_FILENAME | winsound.SND_ASYNC
                                   | winsound.SND_NODEFAULT)
            return
        alias = "SystemExclamation" if strong else "SystemAsterisk"
        winsound.PlaySound(alias,
                           winsound.SND_ALIAS | winsound.SND_ASYNC
                           | winsound.SND_NODEFAULT)
    except Exception:
        # 兜底：连系统提示音都放不出来时，退回蜂鸣，至少不能哑掉
        try:
            import ctypes
            ctypes.windll.kernel32.Beep(1400, 150)
        except Exception:
            pass
