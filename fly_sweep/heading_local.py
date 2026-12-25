# -*- coding: utf-8 -*-
"""heading_local.py —— 助手自己算朝向 heading（复刻 AP 的纯本地视觉实现）。

结论先说（2026-12-08 老板问「heading 只有 AP 能给？」）：
    **能本地算，而且 AP 本来就是本地算的。**
    AP 那边 ``bsm/heading.py::estimate_heading(frame)`` 是对**小地图 ROI** 做纯 OpenCV：
    取小地图中心 29x29，HSV 抠金色箭头，连通域筛面积，PCA 主轴求角度；
    ``bsm/calibrate.py::detect_minimap`` 只负责从游戏客户区里自动找出小地图圆心与半径
    （纯 numpy/cv2，8ms 级）。两者都不依赖 AP 进程、不依赖 8765 接口、不联网。

本模块做三件事：
    1. 直接复用 AP 的两段纯函数（助手已 import bsm，不需要启第二个进程）；
    2. 圆心/半径自适应：本机 1600x900 客户区实测小地图 ``(120,103,r=77)``，
       AP 的 CENTER/RADIUS 常量是按 1280 宽基准定的，必须按半径比例换算 ROI；
    3. 拿不到可信箭头就返回 None —— 不猜（REQUIREMENTS 9）。

对外：
    heading_from_frame(frame) -> float|None   顺时针角度，0=正上方
    probe(frame)              -> dict          带诊断字段，给日志/自检用
"""
from __future__ import annotations

import os
import sys
import time

import numpy as np

# ★ 2026-12-08 内置化（老板铁律）：bsm 纯模块已内置到 fly_sweep/mapcore，
#   绝不再指向 J:\GAL\APbetterMap-src，也不启动任何外部地图进程。
import map_home
map_home.ensure_path()

_CACHE = {"t": 0.0, "frame_id": None, "value": None}
INFO = {}          # 最近一次诊断信息（UI/日志可读）


def _to_bgr(frame):
    """统一成 cv2 要的 BGR ndarray（PIL/np/其它都收）。"""
    if frame is None:
        return None
    if isinstance(frame, np.ndarray):
        arr = frame
        if arr.ndim == 3 and arr.shape[2] == 4:
            arr = arr[:, :, :3]
        return arr
    try:
        if hasattr(frame, "convert"):
            arr = np.asarray(frame.convert("RGB"))
            return arr[:, :, ::-1].copy()
        arr = np.asarray(frame)
        if arr.ndim == 3 and arr.shape[2] == 4:
            arr = arr[:, :, :3]
        return arr
    except Exception:
        return None


def _ap_parts():
    """惰性 import AP 的纯函数；失败返回 None（地图页会显示原因，这里静默降级）。"""
    try:
        from bsm.calibrate import detect_minimap, roi_bounds, crop_roi
        from bsm.heading import estimate_heading
        return detect_minimap, roi_bounds, crop_roi, estimate_heading
    except Exception as e:                                   # pragma: no cover
        INFO["why"] = "AP heading 模块不可用：%s: %s" % (type(e).__name__, e)
        return None


def circle_of(frame):
    """小地图圆＝固定先验圆（F349，与 mapcore_locate._circle 同一口径）。

    ★ F349（2026-12-20 老板「裁剪该按固定圆做，检测只该当健康检查用；健康检查
      失败也不许换位置」）：旧实现每帧调 detect_minimap，检测失败就返回 None →
      朝向直接算不出（F146 链路掉线）。固定位置根本不需要检测，改成直接取
      `bsm.calibrate.prior_circle`，与真机自动标定差不到 0.1px，且不再受天空/边境
      低纹理影响。
    """
    if frame is None:
        return None
    try:
        from bsm.calibrate import prior_circle
        h, w = frame.shape[:2]
        c = prior_circle(int(w), int(h))
        return float(c[0]), float(c[1]), float(c[2])
    except Exception as e:                                   # pragma: no cover
        INFO["why"] = "固定圆不可用：%s: %s" % (type(e).__name__, e)
        return None


def minimap_roi(frame, circle=None):
    """按检测到的圆心/半径裁出与 AP 同口径的小地图 ROI（310x290 量级）。"""
    parts = _ap_parts()
    if parts is None or frame is None:
        return None
    _, roi_bounds, crop_roi, _ = parts
    circle = circle or circle_of(frame)
    if not circle:
        return None
    try:
        return crop_roi(frame, roi_bounds(*circle))
    except Exception:                                        # pragma: no cover
        return None


def _ap_heading_scaled(roi, gold_lo=(12, 100, 185), gold_hi=(42, 255, 255)):
    """把 AP 的 estimate_heading 按本机小地图半径等比换算后重跑一遍。

    为什么需要这一步（2026-12-08 实测根因）：
        AP 的常量是 ``CENTER=(153,145) / FRAME_SIZE=(310,290) / RADIUS=123``，
        即按半径 123 的小地图定的。estimate_heading 里"金色分量面积 24~260"、
        "中心 11:18 区（±3px）"、"投影跨度 0.35px" 这些门槛全是像素量纲。
        本机 1600x900 客户区实测小地图半径只有 77 → 换算比 sx=0.626，
        箭头的真实像素面积 198，但 AP 的 normalized() 会把它放大 1.6 倍到 470，
        直接撞穿 260 上限 → estimate_heading 稳定返回 None。
        这就是"heading 像只有 AP 进程能给"的真正原因：不是能力缺失，是量纲没换算。

    做法：不做 resize（避免插值糊边），在本机 ROI 上把 CENTER / ±14 crop /
    中心 ±3 区 / 面积上下限 / 投影跨度门槛全部乘 sx，其余算法与 AP 完全一致
    （HSV 金色抠图 → 连通域 → 取离中心最近的合格分量 → PCA 主轴 → 尖端定向）。
    """
    try:
        import cv2
    except Exception:
        return None
    h, w = roi.shape[:2]
    sx = w / 310.0
    cx = int(round(153 * sx))
    cy = int(round(145 * sx))
    half = max(5, int(round(14 * sx)))
    x0, y0 = cx - half, cy - half
    crop = roi[max(0, y0):y0 + 2 * half + 1, max(0, x0):x0 + 2 * half + 1]
    if crop.shape[0] != 2 * half + 1 or crop.shape[1] != 2 * half + 1:
        return None
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    gold = cv2.inRange(hsv, gold_lo, gold_hi)
    n, labels, stats, centroids = cv2.connectedComponentsWithStats(gold, 8)
    k = max(2, int(round(3 * sx)))
    mid = half
    area_lo = max(8, int(round(24 * sx * sx)))
    area_hi = max(area_lo + 12, int(round(260 * sx * sx)))
    near = [i for i in np.unique(labels[mid - k:mid + k + 1, mid - k:mid + k + 1])
            if i and area_lo <= stats[i, cv2.CC_STAT_AREA] <= area_hi]
    if not near:
        return None
    comp = min(near, key=lambda i: float(np.hypot(centroids[i][0] - mid, centroids[i][1] - mid)))
    rows, cols = np.where(labels == comp)
    pts = np.column_stack((cols, rows)).astype(np.float32)
    centered = pts - pts.mean(axis=0)
    vals, vecs = np.linalg.eigh(centered.T @ centered)
    if vals[1] < 1.22 * vals[0]:            # 太圆 → 不像箭头
        return None
    axis = vecs[:, 1]
    proj = centered @ axis
    if abs(proj.max() + proj.min()) < 0.35 * sx:
        return None
    if proj.max() < -proj.min():
        axis = -axis
    return float(np.degrees(np.arctan2(float(axis[0]), -float(axis[1]))) % 360.0)


def probe(frame, use_cache=True, cache_sec=0.0):
    """算一次朝向，返回诊断 dict（含 heading / circle / roi / why / ms）。"""
    t0 = time.time()
    out = {"heading": None, "circle": None, "roi": None, "why": "", "ms": 0.0}
    fr = _to_bgr(frame)
    if fr is None or getattr(fr, "size", 0) == 0:
        out["why"] = "无可分析帧"
        return out
    circle = circle_of(fr)
    out["circle"] = circle
    parts = _ap_parts()
    if parts is None:
        out["why"] = INFO.get("why", "AP heading 模块不可用")
        return out
    estimate_heading = parts[3]
    roi = minimap_roi(fr, circle)
    if roi is None:
        out["why"] = "找不到小地图圆"
        return out
    out["roi"] = tuple(int(v) for v in roi.shape[:2][::-1])
    hd = None
    try:
        hd = estimate_heading(roi)
    except Exception as e:                                   # pragma: no cover
        out["why"] = "estimate_heading 异常：%s: %s" % (type(e).__name__, e)
    if hd is not None:
        out["heading"] = float(hd) % 360.0
        out["why"] = "AP heading（原版量纲）"
    else:
        alt = _ap_heading_scaled(roi)
        if alt is None:
            alt = _ap_heading_scaled(roi, gold_lo=(8, 70, 150), gold_hi=(48, 255, 255))
        if alt is not None:
            out["heading"] = alt
            out["why"] = "AP heading（按半径 %.2f 换算量纲）" % (roi.shape[1] / 310.0)
        else:
            out["why"] = "小地图中心没有可信金色箭头（不在飞行/跑图态，或界面遮挡）"
    out["ms"] = round((time.time() - t0) * 1000.0, 1)
    return out


def heading_from_frame(frame, allow_cache=True, cache_sec=0.0):
    """对外主入口：给一帧游戏客户区图，返回朝向（0=正上，顺时针）或 None。"""
    if frame is None:
        return None
    if allow_cache and cache_sec > 0 and (time.time() - _CACHE["t"]) < cache_sec:
        return _CACHE["value"]
    d = probe(frame)
    _CACHE["t"] = time.time()
    _CACHE["value"] = d["heading"]
    INFO.update(d)
    return d["heading"]


def describe(hd):
    """朝向转中文方位，给状态栏用。"""
    if hd is None:
        return "朝向未判出"
    dirs = ["正上", "右上", "右", "右下", "正下", "左下", "左", "左上"]
    return "朝向 %.0f°（%s）" % (hd, dirs[int((hd % 360) // 45) % 8])


if __name__ == "__main__":                                   # 自检
    import argparse
    import cv2
    ap = argparse.ArgumentParser()
    ap.add_argument("--frame", default="")
    a = ap.parse_args()
    f = None
    if a.frame and os.path.exists(a.frame):
        f = cv2.imread(a.frame)
    else:
        try:
            import wgrab
            import win_lock
            hwnd = win_lock.lock(verbose=False)
            f = wgrab.grab(hwnd) if hwnd else None
        except Exception as e:
            print("抓帧失败：%s" % e)
    res = probe(f)
    print(res)
    print(describe(res.get("heading")))
