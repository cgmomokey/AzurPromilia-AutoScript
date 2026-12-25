#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
蓝色星原 小地图红线边界识别（v15：红线自足 + 提前绕行）
========================================================
用途：抓游戏左上角圆形小地图，检测红色边界线，给出**到这条直线的真实垂距**
      （不是圆心到最近红像素的半径），换算成米并分级，供上层"提早就绕开"。

v15 与旧版的关键差异（老板 2026-12-06 口径：边界靠红线即可确认，不需要 map）：
  1. 判界量改为 TLS 直线拟合后的垂直距离 edge_perp：
     旧版 profile() 取"圆心到最近红像素半径"，圆心不是人物、红线是斜线，
     半径量法系统性高估/低估，且被 RING_IN 截断成固定值（30/30 帧都报 11.31px）。
  2. 颜色判据排除玩家黄色箭头：(255,213,91) 旧判据 R-G=42 会漏过，现在用
     G/R≤0.78 且 B/R≥0.40 卡掉，只留暗红线（约 (166,95,80)）。
  3. RING_IN 只用于排除圆心箭头，**不再参与距离截断**。
  4. 新增分级 band()：FREE / WARN(提前绕行) / HARD(必须退避)。
     老板要求隔 100m+ 就绕行，所以 WARN 带是大范围预警，不是贴线告警。
  5. 不再需要 APbetterMap / region outline 参与判界；outline 只留给航线规划。

方位角沿用 fly_sweep 约定：0°=右(东)、90°=上(北)、逆时针递增。

依赖：numpy（取窗口像素走 GDI / PrintWindow，无 cv2 依赖）
"""
import ctypes
import ctypes.wintypes as wt
import json
import math
import os
import time

import numpy as np

# ==================== 标定参数 ====================
REF_W, REF_H = 1600, 900          # 标定用客户区尺寸
REF_CX, REF_CY, REF_R = 121, 102, 77   # 该尺寸下小地图圆心/半径

M_PER_PX_DEFAULT = 0.78           # m/px：小地图像素→米（2026-12-06 实机标定，3 组 19 点，rel-std 5.4%）
CALIB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "boundary_calib.json")

RED_MIN = 95                      # 红通道下限
RED_DIFF = 45                     # R-G / R-B 差值下限
RED_G_RATIO = 0.78                # G/R 上限（排除亮黄命中）
RED_B_RATIO = 0.40                # B/R 下限（玩家箭头 B/R≈0.36，红线≈0.48）

# ---- v17 比值判据（2026-12-06 老板口径：红线 R 比地形高 10~20 点，B 更少，吸色对比差 20 点以上）----
# 实测同帧：真红线 (208,106,71) → (r-g)/r=0.481；橙黄地表 (192,153,86) → (r-g)/r=0.191。
# 绝对差 (r-g)>=45 地表也过（它是 39~45 边缘），比值才是唯一稳定分离量。
RED_RG_RATIO = 0.34               # (r-g)/r 下限：>地表 0.191，<红线 0.481
RED_RB_RATIO = 0.28               # (r-b)/r 下限：红线≈0.66，地表≈0.55，只作弱约束
ARC_SPAN_MAX = 40.0               # 单段跨度上限（°）：地表可聚成 264° 巨型假弧，真红线实测 12~29°
ARC_THICK_MAX = 12.0              # 单段径向厚度上限（px）：真红线实测 4~5px，地表假弧 20.8px

RING_IN = 13                      # 只用来忽略圆心玩家箭头，**不参与距离截断**
RING_OUT = 9                      # 距小地图边缘留空（3→9：半径 77px 处一圈描边会被判成红线）

MIN_PIX = 24                      # 直线拟合最少像素
RESID_MAX = 3.0                   # 直线残差均值上限（px）
EDGE_MIN = 1.5                    # 垂距下限（px）：低于此值多为轮廓/边缘误拟合（实测出现 0.15px 假值）
WIDTH_MIN, WIDTH_MAX = 0.8, 6.0   # 线宽合理区间（px）

# 分级默认值（米）：由上层按需覆盖
DETOUR_M = 55.0                   # 距界线小于此值 → 提前绕行（WARN；≈小地图可视上限 60m）
HARD_M = 15.0                     # 距界线小于此值 → 必须退避（HARD）
CONFIRM_N = 2                     # 连续几帧确认才升级
RELEASE_N = 3                     # 连续几帧无红线才回落 FREE

u32 = ctypes.windll.user32
g32 = ctypes.windll.gdi32
u32.SetProcessDPIAware()

try:                       # 窗口锁定层：客户区框与屏幕坐标换算的唯一来源
    import win_lock as _wl_mod
except Exception:
    _wl_mod = None

try:                       # 遮挡无关抓屏层（PrintWindow 优先）
    import wgrab as _wgrab
except Exception:
    _wgrab = None


def m_per_px():
    """小地图 m/px：优先读标定文件，没有就用默认值。"""
    try:
        with open(CALIB_PATH, "r", encoding="utf-8") as f:
            v = float(json.load(f).get("minimap_m_per_px"))
        if 0.2 <= v <= 20.0:
            return v
    except Exception:
        pass
    return M_PER_PX_DEFAULT


M_PER_PX = m_per_px()


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32),
                ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16),
                ("biCompression", ctypes.c_uint32), ("biSizeImage", ctypes.c_uint32),
                ("biXPelsPerMeter", ctypes.c_int32), ("biYPelsPerMeter", ctypes.c_int32),
                ("biClrUsed", ctypes.c_uint32), ("biClrImportant", ctypes.c_uint32)]


def client_origin(hwnd):
    """客户区框 (x, y, w, h)。优先走 win_lock（锁定的句柄 + 实时换算），
    win_lock 不可用时退回本地 GetClientRect + ClientToScreen。"""
    if _wl_mod is not None:
        try:
            wl = _wl_mod.get()
            if not wl.hwnd:
                wl.lock(hwnd, verbose=False)
            elif wl.hwnd != int(hwnd):
                wl.lock(hwnd, verbose=False)
            r = wl.client_rect()
            if r:
                return r
        except Exception:
            pass
    rc = wt.RECT()
    u32.GetClientRect(hwnd, ctypes.byref(rc))
    pt = wt.POINT(0, 0)
    u32.ClientToScreen(hwnd, ctypes.byref(pt))
    return pt.x, pt.y, rc.right, rc.bottom


def to_screen(hwnd, cx, cy):
    """小地图上量到的客户区坐标 → 屏幕坐标（供点击/拖动使用，窗口移到哪都对）。"""
    if _wl_mod is not None:
        try:
            wl = _wl_mod.get()
            if not wl.hwnd:
                wl.lock(hwnd, verbose=False)
            return wl.to_screen(cx, cy)
        except Exception:
            pass
    x0, y0, _w, _h = client_origin(hwnd)
    return int(round(x0 + cx)), int(round(y0 + cy))


def grab_client(hwnd):
    """返回客户区 RGB numpy 数组 (H,W,3)；抓不到返回 None。

    走 wgrab：PrintWindow(PW_RENDERFULLCONTENT) 优先，游戏被别的窗口盖住也能读到小地图；
    真取不到帧时返回 None（下游按"小地图不可见"处理，不会拿遮挡窗口的画面当小地图）。
    """
    if _wgrab is not None:
        arr = _wgrab.grab(hwnd)            # BGR
        if arr is None:
            return None
        return arr[:, :, ::-1].copy()      # BGR -> RGB
    return _grab_client_bitblt(hwnd)


def _grab_client_bitblt(hwnd):
    """旧实现：屏幕 DC BitBlt（被遮挡会拿到遮挡窗口画面），留作应急/对比。"""
    x0, y0, w, h = client_origin(hwnd)
    hdc = u32.GetDC(0)
    mdc = g32.CreateCompatibleDC(hdc)
    bmp = g32.CreateCompatibleBitmap(hdc, w, h)
    g32.SelectObject(mdc, bmp)
    g32.BitBlt(mdc, 0, 0, w, h, hdc, x0, y0, 0x00CC0020)
    buf = ctypes.create_string_buffer(w * h * 4)
    bi = _BITMAPINFOHEADER()
    bi.biSize = 40
    bi.biWidth = w
    bi.biHeight = -h
    bi.biPlanes = 1
    bi.biBitCount = 32
    g32.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
    g32.DeleteObject(bmp)
    g32.DeleteDC(mdc)
    u32.ReleaseDC(0, hdc)
    arr = np.frombuffer(buf, np.uint8).reshape(h, w, 4)[:, :, :3]
    return arr[:, :, ::-1].copy()          # BGR -> RGB


def geometry(w, h):
    """按客户区尺寸缩放小地图几何。"""
    s = w / float(REF_W)
    return REF_CX * s, REF_CY * s, max(20.0, REF_R * s)


def red_mask_legacy_v15(img):
    """[历史遗留，不再被调用] v15 绝对差掩膜：暗红/红棕都可，排除亮黄箭头、排除偏黄地形。

    实测对橙黄地表 (192,153,86) 也返回 True（r-g=39 贴着 RED_DIFF=45），故弃用。
    """
    r = img[:, :, 0].astype(np.float32)
    g = img[:, :, 1].astype(np.float32)
    b = img[:, :, 2].astype(np.float32)
    return (r >= RED_MIN) & ((r - g) >= RED_DIFF) & ((r - b) >= RED_DIFF) \
        & (g <= RED_G_RATIO * r) & (b >= RED_B_RATIO * r)


def profile(img=None, hwnd=None):
    """兼容旧接口：返回 (radius[360], angle_of_nearest, min_r)。仅用于方位分段/日志。"""
    if img is None:
        img = grab_client(hwnd)
    if img is None:
        return np.full(360, 999.0), None, None
    h, w = img.shape[:2]
    cx, cy, rad = geometry(w, h)
    # ROI 裁切：原版对 1600x900 全图做 mgrid+掩膜，单次 98ms，把主循环拖成 5fps
    x0, y0, x1, y1 = _roi(cx, cy, rad, w, h)
    sub = img[y0:y1, x0:x1]
    lcx, lcy = cx - x0, cy - y0
    hh, ww = sub.shape[:2]
    Y, X = np.mgrid[0:hh, 0:ww]
    d = np.hypot(X - lcx, Y - lcy)
    ang = (np.degrees(np.arctan2(-(Y - lcy), X - lcx)) + 360.0) % 360.0
    m = red_mask(sub) & (d >= RING_IN) & (d <= rad - RING_OUT)
    out = np.full(360, 999.0)
    if not m.any():
        return out, None, None
    dd, aa = d[m], ang[m]
    idx = aa.astype(np.int32) % 360
    np.minimum.at(out, idx, dd)
    best = int(np.argmin(out))
    return out, float(best), float(out[best])


def segments(prof, tol=4, maxr=999.0):
    """把红线剖面拆成连续方位段，返回 [(a0,a1,中位角,最近半径), ...]"""
    v = np.where(prof < maxr)[0]
    if len(v) == 0:
        return []
    segs, cur = [], [v[0]]
    for i in v[1:]:
        if i - cur[-1] <= tol:
            cur.append(i)
        else:
            segs.append(cur)
            cur = [i]
    segs.append(cur)
    out = []
    for s in segs:
        out.append((s[0], s[-1], float(np.median(s)), float(prof[s].min())))
    out.sort(key=lambda x: x[3])
    return out


def sector_min(prof, deg, span=25.0):
    """某世界方位 ±span 内的最近红线半径（px），无则 None。"""
    if prof is None:
        return None
    idx = [(deg + k + 360) % 360 for k in range(-int(span), int(span) + 1)]
    vals = prof[[int(i) % 360 for i in idx]]
    v = vals[vals < 900]
    return float(v.min()) if len(v) else None


# ==================== v15：TLS 直线拟合 ====================
def fit_line(xs, ys, cx, cy):
    """对圆环内红像素做总体最小二乘直线拟合。

    返回 dict(n=像素数, edge_px=圆心到直线的垂距, resid=残差均值, width=线宽,
              normal_deg=法向方位(0°=东,逆时针), r_min=圆心到最近红像素半径)
    圆心不是人物，所以这条垂距是"人物周围最近那条边界线离人物多远"的稳健估计。
    """
    dx = xs - cx
    dy = -(ys - cy)                      # 屏幕 y 向下 → 转成数学 y 向上
    pts = np.stack([dx, dy], axis=1)
    mean = pts.mean(axis=0)
    q = pts - mean
    cov = np.cov(q.T) if len(q) > 2 else np.zeros((2, 2))
    evals, evecs = np.linalg.eigh(cov)
    d = evecs[:, int(np.argmax(evals))]   # 直线方向
    n = np.array([-d[1], d[0]])          # 法向
    if n[0] < -1e-9 or (abs(n[0]) <= 1e-9 and n[1] < 0):
        n = -n                           # 法向统一到东/北半球，便于报方位
    signed = q @ n
    edge = float(abs(mean @ n))          # 圆心到直线垂距
    resid = float(np.mean(np.abs(signed)))
    width = float(np.std(signed) * 2.0)  # 线宽近似（像素带状厚度）
    normal_deg = float((math.degrees(math.atan2(n[1], n[0])) + 360.0) % 360.0)
    r_min = float(np.min(np.hypot(xs - cx, ys - cy)))
    # 圆心到直线"最近点"的方位 = 往这个方向飞会撞线（判"是不是朝边界飞"）
    p_near = mean - float(mean @ n) * n
    to_deg = float((math.degrees(math.atan2(p_near[1], p_near[0])) + 360.0) % 360.0)
    return {"n": int(len(xs)), "edge_px": edge, "resid": resid, "width": width,
            "normal_deg": normal_deg, "r_min": r_min, "to_deg": to_deg}


# ==================== v16：弧段法判界 ====================
# 2026-12-06 实测修订（老板口径：红线判不出来就一直撞墙，必须先修判据本体）
# 旧版三个致命问题：
#   1. 颜色判据只召回真实边界像素的 10.6%（实测环内候选 2150px，旧判据只命中 227px）；
#   2. 全局 TLS 拟合把"边界带 + 玩家箭头 + 别侧边界"混成一条线，resid/width 必然超标，
#      于是 shape_ok 永远 False → UNSEEN → 55m/15m 绕行逻辑从未运行；
#   3. 圆心附近有橙色三角箭头，与边界带连成同一个连通域（实测 33x135），颜色分不开。
# v16 改法：放弃"全局直线拟合"，改成"方位弧段 + 近边分位"。
#   边界在空中必然是**连续的一段弧**，噪声是零散点；用弧段连续性天然滤噪，
#   又不会像全局拟合那样被多目标污染。箭头用"内圈半径 + 航向扇区"几何排除。

R_MIN = 92                        # 红通道下限（实测边界带 R p5=138）
RG_MIN = 28                       # R-G 下限（实测 p5=31）
RB_MIN = 42                       # R-B 下限（实测 p5=47）
GR_MAX = 0.90                     # G/R 上限（实测边界带 p50=0.79 p95=0.84）
BR_MIN = 0.30                     # B/R 下限（实测 p5=0.32）

ARC_DEG_STEP = 1.0                # 方位栅格步长（°）
ARC_MIN_DEG = 12.0                # 连续弧段最短跨度（°）：短于此视为噪声
ARC_GAP_DEG = 3.0                 # 弧段允许的最大断点（°）
ARC_MIN_PIX = 30                  # 弧段最少像素
ARC_SEG_PCT = 15                  # 段内半径分位，取靠圆心一侧 → 近边缘

RING_NEAR = 22                    # 无航向信息时的内圈排除半径（≈17m，专挡玩家箭头）
RING_NEAR_HEADING = 12            # 已知航向时内圈可收到 12px，箭头改由扇区排除
ARROW_R = 20                      # 箭头长度上限（px）
ARROW_HALF_DEG = 42.0             # 箭头扇区半角（°）
NEAR_FALLBACK_PX = 26             # 近距兜底：<26px 有红像素时不信弧段，直接取最近像素
# 兜底门槛（2026-12-06 回归加）：55 张历史帧里 e3/e4/e6 系列只有 34~45 个散落红点，
# 却都稳定报"10~15m 贴边界"——那是 UI/血条/尘点噪声，不是墙。真贴边时边界带在近处，
# 弧长虽短但像素成片，npix 不会低于 60。
NEAR_FALLBACK_MIN_PIX = 60

# —— 地形排除（2026-12-06 实测加）——
# 缘岩山地实测：角色距真实边界 135m，小地图上却检测到 12.8px≈10m 的红带 → 那是红岩地形不是墙。
# 区分靠"径向厚度"：真边界是一条窄弧（径向只有 10~20px 厚），
# 红色地形是整片填充（同一方位上从圆心一路红到小地图边缘，厚度 50px+）。
TERRAIN_THICK_PX = 38.0           # 段内径向 p85-p15 超过此值 → 判为地形而非边界
TERRAIN_MIN_DEG = 25.0            # 只有跨到这么大角度的厚红块才算地形（小擦边不算）
# 更硬的一条：小地图半径 77px≈60m 视野，真边界只是 60m 外的一条窄线，
# 投影到这块 162px 的圆里绝不可能铺开。红地形占环面积 ≥14% 且合计跨度 ≥90° = 整片红色地表。
# 14% 而不是 9%：真边界弧段(2~4%)与红地形(8~12%)同框时，9% 会把真边界一起吞掉。
RED_AREA_MAX = 0.14
RED_SPAN_MAX = 90.0
# 小地图可信距离上限：再远就是 77px 圆周描边/远景色带的伪影，判出来的是画上去的东西
MAX_RELIABLE_M = 50.0


def _roi(cx, cy, rad, w, h):
    """小地图 ROI 裁切框：只在这 162x162 里算，别拿 1600x900 全图做 mgrid。"""
    pad = 2
    x0 = max(0, int(cx - rad - pad))
    x1 = min(w, int(cx + rad + pad) + 1)
    y0 = max(0, int(cy - rad - pad))
    y1 = min(h, int(cy + rad + pad) + 1)
    return x0, y0, x1, y1


def red_mask_v16(img):
    """v16 红边界掩膜：高召回，精度交给弧段连续性保证。"""
    r = img[:, :, 0].astype(np.int32)
    g = img[:, :, 1].astype(np.int32)
    b = img[:, :, 2].astype(np.int32)
    return (r >= R_MIN) & ((r - g) >= RG_MIN) & ((r - b) >= RB_MIN) \
        & (g <= GR_MAX * r) & (b >= BR_MIN * r)


def red_mask_v17(img):
    """v17 红边界掩膜：比值判据（2026-12-06 老板口径，实测唯一稳定分离量）。

    老板口径：红线 R 比地形 R 高 10 以上（一般 20 点），B 值更少，吸色对比差 20 点以上。
    实测同帧对照：
      真红线 (208,106,71) → (r-g)/r=0.481、(r-b)/r=0.625
      橙黄地表(192,153,86) → (r-g)/r=0.191、(r-b)/r=0.547
    绝对差 (r-g)>=45 对地表也成立（地表 39~45），所以只做弱下限，主判据是比值。
    效果：同帧 v16 命中 5587px（38.5% 环内、连成面），v17 命中 366px（2.5%、细线）。
    """
    r = img[:, :, 0].astype(np.int32)
    g = img[:, :, 1].astype(np.int32)
    b = img[:, :, 2].astype(np.int32)
    rr = np.maximum(r, 1)
    return (r >= RED_MIN) \
        & ((r - g) / rr >= RED_RG_RATIO) \
        & ((r - b) / rr >= RED_RB_RATIO) \
        & ((r - g) >= 10) \
        & ((r - b) >= 20)


def red_mask(img):
    """当前生产判据入口：v17 比值。保留 v16 供回退对照。"""
    return red_mask_v17(img)


def _arc_filter(arcs, terrain):
    """按跨度/厚度上限筛弧段。

    地表被误判时聚成的弧又宽又厚（实测 span=264°、thick=20.8px），
    真红线是薄弧（span 12~29°、thick 4~5px）。超限的一律降级为 terrain，
    让它们去参与'红色地表'判据，而不是冒充边界。
    """
    keep, drop = [], []
    for a in arcs:
        if float(a.get("span_deg", 0.0)) > ARC_SPAN_MAX or float(a.get("thick", 0.0)) > ARC_THICK_MAX:
            drop.append(a)
        else:
            keep.append(a)
    if not drop:
        return arcs, terrain
    return keep, list(terrain) + drop


def _polar(xs, ys, cx, cy):
    """屏幕坐标 → (半径, 方位角)。方位沿用 fly_sweep 约定：0°=东、90°=北、逆时针。"""
    dx = xs - cx
    dy = -(ys - cy)
    return np.hypot(dx, dy), (np.degrees(np.arctan2(dy, dx)) + 360.0) % 360.0


def drop_arrow(mask, cx, cy, heading=None, ring_in=RING_NEAR):
    """排掉圆心处的玩家朝向箭头。

    实测：箭头是从圆心伸出、指向航向的橙色三角，B/R≈0.41、G/R≈0.68，
    与边界带（B/R≈0.50、G/R≈0.79）颜色重叠，且和边界连成同一块，只能靠几何排除。
    已知航向时按扇区精确剔除；未知航向时整圈按 ring_in 硬切。
    """
    h, w = mask.shape[:2]
    Y, X = np.mgrid[0:h, 0:w]
    d = np.hypot(X - cx, Y - cy)
    out = mask & (d >= ring_in)
    if heading is not None:
        _, an = _polar(X.astype(np.float64), Y.astype(np.float64), cx, cy)
        diff = np.abs(((an - float(heading) + 180.0) % 360.0) - 180.0)
        arrow = (d < ARROW_R) & (diff <= ARROW_HALF_DEG)
        out = out & ~arrow
    return out


def arc_segments(mask, cx, cy, rad, ring_in=RING_NEAR, step=ARC_DEG_STEP,
                 min_deg=ARC_MIN_DEG, gap_deg=ARC_GAP_DEG, min_pix=ARC_MIN_PIX,
                 pct=ARC_SEG_PCT, thick_px=TERRAIN_THICK_PX):
    """把环内红像素按方位聚成连续弧段，返回 (asc, terrain)。

    asc     : 按近边距离升序的**真边界**候选段
    terrain : 被判为"红色地形"的厚红块，只进日志解释，绝不参与判界

    每段：dist_px(近边半径) bearing(最近方位°) span_deg npix lo hi thick(径向厚度px)
    """
    ys, xs = np.nonzero(mask)
    if len(xs) == 0:
        return [], []
    rr, an = _polar(xs.astype(np.float64), ys.astype(np.float64), cx, cy)
    ok = (rr >= ring_in) & (rr <= rad - RING_OUT)
    rr, an = rr[ok], an[ok]
    if len(rr) < min_pix:
        return [], []

    nb = int(round(360.0 / step))
    bidx = (an / step).astype(np.int32) % nb
    # 排序一次 + searchsorted 分桶，替掉原来 360 次「全数组布尔索引」的写法
    order = np.argsort(bidx, kind="stable")
    b_s, r_s = bidx[order], rr[order]
    edges = np.searchsorted(b_s, np.arange(nb + 1))
    cnt = (edges[1:] - edges[:-1]).astype(np.int32)
    near = np.full(nb, np.nan)
    far = np.full(nb, np.nan)
    for i in range(nb):
        a, b = int(edges[i]), int(edges[i + 1])
        if b - a < 2:
            continue
        v = r_s[a:b]
        near[i] = float(np.percentile(v, pct))
        far[i] = float(np.percentile(v, 100 - pct))

    valid = ~np.isnan(near)
    if not valid.any():
        return [], []

    # 从某个空档起扫，避免 0°/360° 处被硬切断
    if valid.all():
        start = 0
    else:
        start = (int(np.argmax(~valid)) + 1) % nb

    gap_max = max(1, int(round(gap_deg / step)))
    raw, cur, gap = [], [], 0
    for k in range(nb):
        i = (start + k) % nb
        if valid[i]:
            if cur and gap > gap_max:
                raw.append(cur)
                cur = []
            cur.append(i)
            gap = 0
        elif cur:
            gap += 1
    if cur:
        raw.append(cur)

    need = max(2, int(round(min_deg / step)))
    out, terr = [], []
    for s in raw:
        if len(s) < need:
            continue
        npix_seg = int(cnt[s].sum())
        if npix_seg < min_pix:
            continue
        vals = near[s]
        j = int(np.argmin(vals))
        thick = float(np.median(far[s] - near[s]))
        d = {"dist_px": float(vals[j]),
             "bearing": float(s[j] * step % 360.0),
             "span_deg": float(len(s) * step),
             "npix": npix_seg,
             "thick": thick,
             "lo": float(s[0] * step % 360.0),
             "hi": float(s[-1] * step % 360.0)}
        # 径向整片填充 = 红岩/红土等地形，不是风暴墙；小角度厚块不算（可能真是角落贴边）
        if thick > thick_px and d["span_deg"] >= TERRAIN_MIN_DEG:
            terr.append(d)
        else:
            out.append(d)
    out.sort(key=lambda x: x["dist_px"])
    terr.sort(key=lambda x: -x["npix"])
    return out, terr


def measure(img=None, hwnd=None, scale=None, heading=None, ring_in=None):
    """一次完整判界测量（纯视觉，不需要 AP / outline / 大地图）。

    返回 dict：
      status    : OK / GRAB_FAIL / SHAPE_BAD / NO_EDGE（v16 拆分，不再用 UNSEEN 混一切）
      ok        : status == OK
      edge_px   : 圆心到边界带近边缘的距离（px）
      dist_m    : edge_px * m_per_px（米）
      to_deg    : 指向最近边界的方位（°），0°=东、90°=北
      ang       : 兼容字段，同 to_deg 的主方位
      normal    : 兼容字段，同 to_deg
      width     : 边界弧段跨度（°），不是线宽
      npix      : 环内红像素数
      arcs      : 全部合格弧段（升序），arcs[1] 存在说明正处于角落困境
      fallback  : True 表示走的是近距兜底（弧段不成形但确实贴得极近）
      why       : 不可用原因
    """
    if img is None:
        img = grab_client(hwnd)
    s = M_PER_PX if scale is None else float(scale)
    res = {"ok": False, "status": "NO_EDGE", "edge_px": None, "dist_m": None,
           "ang": None, "normal": None, "to_deg": None,
           "resid": None, "width": None, "npix": 0, "shape_ok": False,
           "why": "", "segs": [], "prof": None, "scale": s,
           "arcs": [], "terrain": [], "fallback": False, "arc2": None}
    if img is None:
        res["status"] = "GRAB_FAIL"
        res["why"] = "抓屏失败（窗口锁定/前台异常）"
        return res

    h, w = img.shape[:2]
    cx, cy, rad = geometry(w, h)
    prof, ang, _r = profile(img=img)
    res["prof"], res["ang"] = prof, ang
    res["segs"] = segments(prof)

    # 只在小地图 ROI 里算（162x162），别拿 1600x900 全图做 mgrid —— 全图版单帧 200ms 会拖死主循环
    x0, y0, x1, y1 = _roi(cx, cy, rad, w, h)
    # v17（2026-12-06）：比值判据。v16 绝对差在同帧把 38.5% 环内橙黄地表判成红线、
    # 聚成 span=264°/thick=20.8px 巨型假弧报 to_deg=257°（视觉真值在 3 点方向）。
    raw = red_mask_v17(img[y0:y1, x0:x1])
    lcx, lcy = cx - x0, cy - y0
    hh, ww = raw.shape[:2]
    Y, X = np.mgrid[0:hh, 0:ww]
    d = np.hypot(X - lcx, Y - lcy)
    raw = raw & (d <= rad - RING_OUT)
    if not raw.any():
        res["status"] = "NO_EDGE"
        res["why"] = "小地图内无红线（视野内看不到边界）"
        return res
    res["npix"] = int(raw.sum())

    ri = RING_NEAR if ring_in is None else float(ring_in)
    if heading is not None and ring_in is None:
        ri = RING_NEAR_HEADING
    mask = drop_arrow(raw, lcx, lcy, heading=heading, ring_in=ri)

    arcs, terrain = arc_segments(mask, lcx, lcy, rad, ring_in=ri)
    # v17：跨度/厚度上限。地表假弧(264°/20.8px)降级为 terrain 参与地表判据，不再冒充边界。
    arcs, terrain = _arc_filter(arcs, terrain)
    res["arcs"] = arcs
    res["terrain"] = terrain

    # 面积占比判据：铺满小地图的红 = 红色地表，不是风暴墙
    # 先扣掉已识别为真边界候选的弧段像素再算占比：真边界弧段(2~4%)和红地形(8~12%)
    # 同框时不能加在一起，否则真边界会被自家地形判据一起吞掉（大肥鱼评审 2026-12-06）。
    ring_area = math.pi * max(1.0, (rad - RING_OUT) ** 2)
    arc_px = sum(int(x.get("npix", 0)) for x in arcs)
    ground_px = max(0, int(res["npix"]) - arc_px)
    ratio = ground_px / ring_area
    res["ratio"] = ratio
    all_span = sum(x["span_deg"] for x in arcs) + sum(x["span_deg"] for x in terrain)
    if ratio >= RED_AREA_MAX and all_span >= RED_SPAN_MAX:
        res["status"] = "TERRAIN"
        res["ok"] = False
        res["why"] = "红色地表非边界(地形占环面积%.0f%%,跨%.0f°)" % (ratio * 100.0, all_span)
        return res

    if arcs:
        a = arcs[0]
        dm = a["dist_px"] * s
        # 视野上限（2026-12-06 实测加）：小地图半径 77px≈60m，54~55m 那一档全是
        # 边缘描边/远处色带的伪影，不是墙。回放 55 帧，e1_* 系列十几张不同朝向的帧
        # 都稳定报 54~55m —— 同一个数就说明它不是环境，是画在小地图上的东西。
        # 小地图只保留 50m 内的近距守卫，远端交给屏幕红光/大地图复核。
        if dm > MAX_RELIABLE_M:
            res["dist_m"] = dm
            res["to_deg"] = a["bearing"]
            res["status"] = "FAR"
            res["why"] = "红线在%.0fm(小地图边缘伪影区,不判界)" % dm
            return res
        res["status"] = "OK"
        res["ok"] = True
        res["edge_px"] = a["dist_px"]
        res["dist_m"] = dm
        res["to_deg"] = a["bearing"]
        res["normal"] = a["bearing"]
        res["width"] = a["span_deg"]
        res["resid"] = float(a["npix"])
        res["shape_ok"] = True
        if len(arcs) > 1:
            res["arc2"] = arcs[1]
        return res

    # 近距兜底：贴到 26px 以内时红像素成片，噪声影响小，改用最近像素距离，
    # 否则 HARD(15m≈19px) 会因为"弧段不成形"而永远不触发——这正是老板一直撞墙的根因之一。
    # 但地形排除一旦成立就不许再兜底：否则红岩地形会被当成 10m 贴界，飞机原地退避不动。
    # 2026-12-06 修（老板：扫图开局原地撞墙 0m）：heading 未知时玩家红色箭头剔不掉，
    # 同帧对照实测 heading=None → 近距兜底 10.1m 误判贴界；heading=0/33 → 正确判"红色地形非边界"。
    # 航向未知就不许走兜底：13px 级的"贴界"多半是箭头/地形，判不出好过原地锁死。
    if res["npix"] >= NEAR_FALLBACK_MIN_PIX and not terrain and heading is not None:
        dm = d[raw & (d >= min(RING_IN, ri))]
        if len(dm):
            dmin = float(dm.min())
            if dmin <= NEAR_FALLBACK_PX:
                ys, xs = np.nonzero(raw & (d == dmin))
                _, an = _polar(float(xs[0]), float(ys[0]), lcx, lcy)
                res["status"] = "OK"
                res["ok"] = True
                res["fallback"] = True
                res["edge_px"] = dmin
                res["dist_m"] = dmin * s
                res["to_deg"] = float(an)
                res["normal"] = float(an)
                res["shape_ok"] = True
                res["why"] = "近距兜底(%.1fpx)" % dmin
                return res

    if terrain:
        t = terrain[0]
        res["status"] = "TERRAIN"
        res["why"] = "红色地形非边界(径向厚%.0fpx 跨%.0f°)" % (t["thick"], t["span_deg"])
        return res

    res["status"] = "SHAPE_BAD"
    res["why"] = "有红像素但无连续弧段(npix=%d)" % res["npix"]
    return res


def band(dist_m, detour=DETOUR_M, hard=HARD_M):
    """分级：FREE / WARN(提前绕行) / HARD(必须退避)。dist_m=None 表示看不到边界。"""
    if dist_m is None:
        return "UNSEEN"
    if dist_m <= hard:
        return "HARD"
    if dist_m <= detour:
        return "WARN"
    return "FREE"


def band_zh(state):
    return {"FREE": "自由", "WARN": "近边界", "HARD": "贴边界", "UNSEEN": "无视界"}.get(state, state)


class Guard:
    """红线避界状态机（v15）。

    老板口径：**不追求贴边扫图**，只要在 100m+ 就提前绕开，别在边界空飞。
    所以这里 WARN 才是主动作区（提前收手/换道），HARD 只是最后的硬退避。

    用法：
        g = Guard(detour_m=55, hard_m=15, m_per_px=0.78)
        st = g.step(hwnd)      # st["state"] / st["dist_m"] / st["why"]
    """

    def __init__(self, detour_m=DETOUR_M, hard_m=HARD_M, m_per_px=None,
                 confirm=CONFIRM_N, release=RELEASE_N, scale=None):
        self.detour_m = float(detour_m)
        self.hard_m = float(hard_m)
        self.scale = float(m_per_px if m_per_px is not None else (scale or M_PER_PX))
        self.confirm = int(confirm)
        self.release = int(release)
        self.state = "UNSEEN"
        self.dist_m = None
        self.hits = 0
        self.miss = 0
        self.hold = 0
        self.fails = 0
        self.status = None
        self.last = None

    def step(self, hwnd=None, img=None, scale=None, heading=None):
        """跑一帧判界并推进状态机。

        heading 可选：给了就用它把圆心箭头按扇区精确剔掉（比硬切内圈更准，
        能让 12~22px 那段边界重新可见）；不给就整圈按 RING_NEAR 硬切。
        """
        s = self.scale if scale is None else float(scale)
        info = measure(img=img, hwnd=hwnd, scale=s, heading=heading)
        self.last = info
        self.status = info.get("status", "NO_EDGE")

        # 抓屏失败：既不能当"离边界很远"（会继续撞），也不能当"贴边界"（会乱退）。
        # 保持上一状态，连续失败到 release 次才降级，避免一次抖动把守卫清零。
        if self.status == "GRAB_FAIL":
            self.fails = getattr(self, "fails", 0) + 1
            if self.fails >= self.release:
                self.state, self.dist_m = "UNSEEN", None
            out = dict(info)
            out["state"] = self.state
            out["raw"] = self.state
            out["why"] = "小地图红线：抓屏失败(%d 次)——检查窗口锁定/前台" % self.fails
            return out
        self.fails = 0

        # FAR(边缘伪影)/TERRAIN(红岩地表)/SHAPE_BAD(散点噪声) 都不给出可信距离，
        # 一律按"这一帧看不见边界"处理。否则 51m 的红岩边缘会被 band 判成 WARN，
        # 飞机又朝一个根本不在那儿的墙绕行 —— 这正是"转头脱离后回头又撞"的来源。
        dm = info["dist_m"] if info.get("ok") else None
        raw = band(dm, self.detour_m, self.hard_m)

        if raw == "HARD":
            # HARD 是安全动作：当帧立即生效，不等确认
            self.hits += 1
            self.miss = 0
            self.hold = self.release
            self.dist_m = dm
            self.state = "HARD"
        elif self.hold > 0:
            # HARD 滞回：退出要连续 release 帧不再 HARD，防止边界处进进出出抖成筛子
            self.hold -= 1
            self.hits += 1
            self.miss = 0
            if dm is not None:
                self.dist_m = dm
        elif raw == "UNSEEN":
            self.miss += 1
            self.hits = 0
            if self.miss >= self.release:
                self.state, self.dist_m = "UNSEEN", None
        else:
            self.hits += 1
            self.miss = 0
            self.dist_m = dm
            if self.hits >= self.confirm:
                self.state = raw

        out = dict(info)
        out["state"] = self.state
        out["raw"] = raw
        out["why"] = self.text()
        return out

    def text(self):
        if self.state == "UNSEEN":
            st = self.status or "NO_EDGE"
            if st == "SHAPE_BAD":
                return "红线无视界(%s)" % (self.last.get("why") or "红像素不成形")
            return "红线无视界"
        d = self.dist_m
        nm = self.last.get("to_deg") if self.last else None
        nm_s = "?" if nm is None else "%.0f°" % nm
        extra = ""
        if self.last and self.last.get("fallback"):
            extra = "·近距兜底"
        if self.last and self.last.get("arc2") is not None:
            extra += "·角落双界"
        return "红线距界%.0fm(%.1fpx,%s,朝%s)%s" % (
            d, self.last["edge_px"] or 0.0, band_zh(self.state), nm_s, extra)

    def is_warn(self):
        return self.state in ("WARN", "HARD")

    def is_hard(self):
        return self.state == "HARD"


# ==================== 兼容旧接口 ====================
def watch(hwnd, px=30.0, scale=None):
    """旧接口：dict(near=bool, r=px, ang, m, segs, prof) + v15 的 edge_px/dist_m/ok"""
    s = M_PER_PX if scale is None else scale
    info = measure(hwnd=hwnd, scale=s)
    r = info["ang"] is not None and info["prof"] is not None and info["prof"].min() < 900 \
        and float(info["prof"].min()) or None
    out = {"prof": info["prof"], "r": r, "ang": info["ang"], "segs": info["segs"],
           "m": (r * s if r is not None else None), "near": (r is not None and r <= px)}
    out.update({k: info[k] for k in ("ok", "edge_px", "dist_m", "resid", "width",
                                     "shape_ok", "npix", "why", "normal", "to_deg",
                                     "scale")})
    return out


def report(info, scale=None):
    """一行文字说明（v16：区分 抓屏失败 / 红像素不成形 / 视野内无边界）。"""
    if not info:
        return "小地图红线：不可用"
    st = info.get("status")
    if info.get("ok") and info.get("dist_m") is not None:
        tag = ""
        if info.get("fallback"):
            tag = "【近距兜底】"
        elif info.get("arc2") is not None:
            tag = "【角落双界】"
        return "小地图红线：距界%.1fpx≈%.0fm @方位%.0f°（弧段跨度%.0f°，npix=%d）%s" % (
            info["edge_px"], info["dist_m"],
            info["to_deg"] if info.get("to_deg") is not None else -1,
            info.get("width") or 0.0, info.get("npix") or 0, tag)
    if st == "GRAB_FAIL":
        return "小地图红线：抓屏失败（窗口锁定/前台异常）"
    if st == "TERRAIN":
        return "小地图红线：%s（已排除，不当边界）" % (info.get("why") or "红色地形")
    if info.get("npix"):
        return "小地图红线：有红像素但%s" % (info.get("why") or "判界不可信")
    return "小地图红线：视野内无"


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1:
        hwnd = int(sys.argv[1])
    else:
        hwnd = 0
        try:
            import win_lock
            hwnd = win_lock.get().hwnd or 0
        except Exception:
            pass
    t0 = time.time()
    info = measure(hwnd=hwnd)
    print(report(info), "| m/px=%.2f 耗时 %.0fms" % (info["scale"], (time.time() - t0) * 1000))
