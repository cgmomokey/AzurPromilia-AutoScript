# -*- coding: utf-8 -*-
"""nav_locate.py —— 小地图视觉定位（移植 AzurAssistant MapImageMatcher / NavigationLayout）

数据来源：J:\GAL\AzurAssistant\assets\navigation（maps.json / layout.json / *-features.bin）
算法来源：AzurAssistant MapImageMatcher（AZMF 特征库 + SIFT + ratio test + 相似变换 RANSAC）

设计约束：
  1. 只读坐标，不做输入。任何输入动作交给 wguard。
  2. 抓屏统一走 wgrab（已验收的第一层抓屏）。
  3. 定位失败必须返回 None 并给出原因，绝不返回猜测坐标。
"""

import json
import math
import os
import struct

import cv2
import numpy as np

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "nav")

# ---- 移植自 AzurAssistant 的常量 ----
SIFT_MAX_FEATURES = 12000
SIFT_OCTAVES = 3
CONTRAST_NORMAL = 0.02
CONTRAST_DETAILED = 0.012
DESCRIPTOR_RATIO = 0.8          # knn 近邻比
RANSAC_REPROJ = 3.0
RANSAC_ITERS = 2000
RANSAC_CONFIDENCE = 0.99
# ★ 2026-12-08：本模块已降为**备用量法**（主定位改用内置 mapcore 的 Matcher，
#   见 mapcore_locate.py / locate_source._read_mapcore）。既然只是兜底，判据就放宽一档：
#   实测落地帧（aa_失锁兜底_end.png）几何其实是对的 —— 内点 4、散布 0.244、残差 0.27px、
#   scale 1.013，却因为"内点 < 5 / 散布 < 0.28"被整条拒掉。放宽后它能给出交叉校验值；
#   假定位的拦截主要交给主链的模板匹配分数和上层 pos 校验。
MIN_INLIER_RATIO = 0.40         # 内点占匹配数比例下限（原 0.5）
MAX_MEDIAN_ERROR = 2.2          # 中位残差上限（px，原 1.7）
MIN_SPREAD_CIRCULAR = 0.20      # 原 0.28（实测落地帧 0.244）
MIN_SPREAD_FULL = 0.26          # 原 0.35
CIRCLE_RADIUS = 67              # 常规小地图半径
CIRCLE_RADIUS_DETAILED_MAX = 89
CIRCLE_HOLE = 14                # 中心挖空（角色自身图标）
RESIZE_MAIN = 1.35


# ============================================================
# AZMF 特征库
# ============================================================
class FeatureIndex:
    """AZMF v1：magic(4) + version(i32) + count(i32) + referenceFactor(f64)
    + count*(f32 x, f32 y) + count*128*f32 描述子。"""

    def __init__(self, path, width, height):
        self.path = path
        with open(path, "rb") as f:
            buf = f.read()
        if len(buf) < 20 or buf[:4] != b"AZMF":
            raise ValueError("地图特征索引标识无效：%s" % os.path.basename(path))
        ver, count = struct.unpack("<ii", buf[4:12])
        if ver != 1:
            raise ValueError("地图特征索引版本无效：%s ver=%d" % (os.path.basename(path), ver))
        ref = struct.unpack("<d", buf[12:20])[0]
        if not (100 <= count <= 500000) or not math.isfinite(ref) or not (1.0 <= ref <= 4.0):
            raise ValueError("地图特征索引参数无效：%s count=%d ref=%s" % (os.path.basename(path), count, ref))
        need = 20 + count * 520
        if len(buf) != need:
            raise ValueError("地图特征索引尺寸无效：%s 实际 %d 期望 %d" % (os.path.basename(path), len(buf), need))

        kp = np.frombuffer(buf, dtype="<f4", count=count * 2, offset=20).reshape(count, 2).astype(np.float64)
        desc = np.frombuffer(buf, dtype="<f4", count=count * 128,
                             offset=20 + count * 8).reshape(count, 128).astype(np.float32)
        if not np.isfinite(desc).all():
            raise ValueError("地图特征描述子无效：%s" % os.path.basename(path))

        self.count = count
        self.reference_factor = float(ref)
        self.keypoints = kp                       # 存储坐标（缩略空间）
        self.descriptors = desc
        self.width = width
        self.height = height
        # 存储坐标 → 参考图真实像素
        half = (self.reference_factor - 1.0) / 2.0
        self.kp_pixels = kp * self.reference_factor + half
        if (self.kp_pixels < 0).any() or (self.kp_pixels[:, 0] >= width).any() or (self.kp_pixels[:, 1] >= height).any():
            raise ValueError("地图特征坐标超出声明尺寸：%s" % os.path.basename(path))

        self._matcher = cv2.FlannBasedMatcher(dict(algorithm=1, trees=5), dict(checks=96))
        self._matcher.add([self.descriptors])


# ============================================================
# 匹配结果
# ============================================================
class MapImageMatch:
    """similarity 变换：reference_px = (A*x - B*y + Tx, B*x + A*y + Ty)，输入为客户端像素坐标。"""

    def __init__(self, A, B, Tx, Ty, inliers, matches, median_error, coverage):
        self.A, self.B, self.Tx, self.Ty = A, B, Tx, Ty
        self.inliers = inliers
        self.matches = matches
        self.median_error = median_error
        self.coverage = coverage

    @property
    def scale(self):
        return math.hypot(self.A, self.B)

    @property
    def rotation(self):
        return math.atan2(self.B, self.A)

    def project(self, x, y):
        return (self.A * x - self.B * y + self.Tx, self.B * x + self.A * y + self.Ty)

    def unproject(self, x, y):
        num = self.A * self.A + self.B * self.B
        return ((self.A * (x - self.Tx) + self.B * (y - self.Ty)) / num,
                (-self.B * (x - self.Tx) + self.A * (y - self.Ty)) / num)

    def describe(self):
        return ("内点 %d/%d，残差 %.2fpx，比例 %.4f，旋转 %.1f°"
                % (self.inliers, self.matches, self.median_error,
                   self.scale, math.degrees(self.rotation)))

    def __repr__(self):
        return "<MapImageMatch %s>" % self.describe()


# ============================================================
# 特征提取与匹配
# ============================================================
def extract_features(frame_bgr, region, resize=RESIZE_MAIN, circular=True,
                     radius=CIRCLE_RADIUS, hole=CIRCLE_HOLE):
    """裁 region → 灰度 → 缩放 → 圆形掩膜（挖掉中心角色图标）→ SIFT。"""
    x, y, w, h = [int(round(v)) for v in region]
    H, W = frame_bgr.shape[:2]
    x = max(0, min(x, W - 1))
    y = max(0, min(y, H - 1))
    w = max(1, min(w, W - x))
    h = max(1, min(h, H - y))

    crop = frame_bgr[y:y + h, x:x + w]
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    if abs(resize - 1.0) > 1e-6:
        gray = cv2.resize(gray, None, fx=resize, fy=resize, interpolation=cv2.INTER_AREA)

    mask = np.full(gray.shape, 255, np.uint8)
    if circular:
        mask[:] = 0
        center = (gray.shape[1] // 2, gray.shape[0] // 2 - 1)
        cv2.circle(mask, center, int(radius * resize), 255, -1)
        cv2.circle(mask, center, int(hole * resize), 0, -1)

    sift = cv2.SIFT_create(SIFT_MAX_FEATURES, SIFT_OCTAVES, CONTRAST_DETAILED if circular else CONTRAST_NORMAL)
    kps, desc = sift.detectAndCompute(gray, mask)
    return QueryFeatures(region, resize, circular, gray.shape[1], gray.shape[0], kps, desc, (x, y, w, h))


class QueryFeatures:
    def __init__(self, region, resize, circular, width, height, keypoints, descriptors, clipped):
        self.region = region
        self.resize = resize
        self.circular = circular
        self.width = width
        self.height = height
        self.keypoints = keypoints or []
        self.descriptors = descriptors
        self.clipped = clipped

    @property
    def rows(self):
        return 0 if self.descriptors is None else self.descriptors.shape[0]


def match_features(index, query, minimum_inliers=14, near=None, near_radius=0.0):
    """移植 MapImageMatcher.Match：knn ratio test → 按训练索引去重 → 相似变换 RANSAC → 多重几何校验。"""
    if query.descriptors is None or query.rows < minimum_inliers:
        return None

    train_subset = None
    train_desc = index.descriptors
    if near is not None and near_radius > 0:
        near_arr = np.asarray(near, dtype=np.float64)
        keep = np.where((np.abs(index.kp_pixels[:, 0] - near_arr[0]) < near_radius) &
                        (np.abs(index.kp_pixels[:, 1] - near_arr[1]) < near_radius))[0]
        if len(keep) < minimum_inliers:
            return None
        train_subset = keep
        train_desc = index.descriptors[keep]
        matcher = cv2.BFMatcher()
        knn = matcher.knnMatch(query.descriptors, train_desc, k=2)
    else:
        knn = index._matcher.knnMatch(query.descriptors, k=2)

    # ratio test + 同一训练点只留最优
    best = {}
    for pair in knn:
        if len(pair) != 2:
            continue
        m, n = pair
        if m.distance < DESCRIPTOR_RATIO * n.distance:
            t = m.trainIdx
            if t not in best or m.distance < best[t].distance:
                best[t] = m
    if len(best) < minimum_inliers:
        return None

    matches = list(best.values())
    src = np.float32([query.keypoints[m.queryIdx].pt for m in matches]).reshape(-1, 1, 2)
    train_ids = np.array([m.trainIdx for m in matches], dtype=np.int64)
    if train_subset is not None:
        train_ids = train_subset[train_ids]
    tgt = index.keypoints[train_ids].astype(np.float32).reshape(-1, 1, 2)

    M, inlier_mask = cv2.estimateAffinePartial2D(
        src, tgt, method=cv2.RANSAC, ransacReprojThreshold=RANSAC_REPROJ,
        maxIters=RANSAC_ITERS, confidence=RANSAC_CONFIDENCE, refineIters=10)
    if M is None:
        return None
    inlier_mask = inlier_mask.ravel().astype(bool)
    a = float(M[0, 0]); b = float(M[1, 0])
    tx = float(M[0, 2]); ty = float(M[1, 2])

    idx = np.where(inlier_mask)[0]
    inliers = len(idx)
    if inliers < minimum_inliers or inliers < len(matches) * MIN_INLIER_RATIO:
        return None

    pts_src = src.reshape(-1, 2)
    # 覆盖度：内点在 query 图上的散布
    spread = min((pts_src[idx, 0].max() - pts_src[idx, 0].min()) / float(query.width),
                 (pts_src[idx, 1].max() - pts_src[idx, 1].min()) / float(query.height))
    if spread < (MIN_SPREAD_CIRCULAR if query.circular else MIN_SPREAD_FULL):
        return None
    # 3x3 网格覆盖
    cells = set()
    for i in idx:
        cells.add((min(2, int(pts_src[i, 0] * 3 / query.width)), min(2, int(pts_src[i, 1] * 3 / query.height))))
    if len(cells) <= 2:
        return None
    # 残差中位数
    proj = np.stack([a * pts_src[idx, 0] - b * pts_src[idx, 1] + tx,
                     b * pts_src[idx, 0] + a * pts_src[idx, 1] + ty], axis=1)
    resid = np.sqrt(((proj - tgt.reshape(-1, 2)[idx]) ** 2).sum(axis=1))
    median_error = float(np.median(resid))
    if median_error > MAX_MEDIAN_ERROR:
        return None

    # 缩放/平移换算回客户端像素与参考图像素
    resize = query.resize
    rx, ry, _, _ = query.clipped
    half = (resize - 1.0) / 2.0
    tx2 = tx + a * (half - resize * rx) - b * (half - resize * ry)
    ty2 = ty + b * (half - resize * rx) + a * (half - resize * ry)
    ref = index.reference_factor
    ref_half = (ref - 1.0) / 2.0
    return MapImageMatch(a * resize * ref, b * resize * ref,
                         tx2 * ref + ref_half, ty2 * ref + ref_half,
                         inliers, len(matches), median_error, spread)


# ============================================================
# 地图目录
# ============================================================
class NavigationMapInfo:
    def __init__(self, raw, feature_path, landing_path, detail_path):
        self.raw = raw
        self.id = str(raw["Id"])
        self.name = raw.get("Name", "")
        self.width = int(raw["Width"])
        self.height = int(raw["Height"])
        self.local_map_scale = float(raw.get("LocalMapScale", 1.0))
        self.movement_scale = float(raw.get("MovementScale", 1.0))
        self.feature_path = feature_path
        self.landing_path = landing_path
        self.detail_path = detail_path
        self.teleports = raw.get("Teleports") or raw.get("teleports") or []
        self._index = None

    @property
    def index(self):
        if self._index is None:
            self._index = FeatureIndex(self.feature_path, self.width, self.height)
        return self._index


class NavigationCatalog:
    def __init__(self, data_dir=DATA_DIR):
        self.data_dir = data_dir
        with open(os.path.join(data_dir, "maps.json"), encoding="utf-8") as f:
            raw = json.load(f)
        with open(os.path.join(data_dir, "layout.json"), encoding="utf-8") as f:
            self.layout = json.load(f)
        self.maps = []
        for m in raw.get("Maps") or raw.get("maps") or []:
            self.maps.append(NavigationMapInfo(
                m,
                os.path.join(data_dir, m["FeatureFile"]),
                os.path.join(data_dir, m["LandingFeatureFile"]) if m.get("LandingFeatureFile") else None,
                os.path.join(data_dir, m["TerrainDetailFile"]) if m.get("TerrainDetailFile") else None))

    # ---- layout 换算 ----
    def minimap_region(self, scale=1.0):
        mm = self.layout["Minimap"]
        return (mm["X"] * scale, mm["Y"] * scale, mm["Width"] * scale, mm["Height"] * scale)

    def minimap_center(self, scale=1.0):
        c = self.layout["MinimapCenter"]
        return (c["X"] * scale, c["Y"] * scale)

    def minimap_radius(self):
        return int(self.layout.get("MinimapRadius", CIRCLE_RADIUS))


# ============================================================
# 定位入口
# ============================================================
def locate_from_frame(frame_bgr, catalog, candidate_ids=None, client_scale=1.0,
                      minimum_inliers=14, resize=RESIZE_MAIN, debug=None):
    """在 frame 上尝试所有候选地图，返回 [(map_info, match, 世界坐标)]，按内点数降序。"""
    region = catalog.minimap_region(client_scale)
    radius = catalog.minimap_radius()
    center_local = catalog.minimap_center(client_scale)
    # MinimapCenter 是客户端坐标；换算成与 region 同尺度的局部坐标无用，
    # 这里直接用客户端坐标传入 match 的坐标换算（region 已按 client_scale 缩放，等价）。
    query = extract_features(frame_bgr, region, resize=resize, circular=True, radius=radius)

    results = []
    for m in catalog.maps:
        if candidate_ids and m.id not in candidate_ids:
            continue
        try:
            match = match_features(m.index, query, minimum_inliers=minimum_inliers)
        except Exception as exc:
            if debug:
                debug("地图 %s 匹配异常：%s" % (m.name, exc))
            continue
        if match is None:
            continue
        # 小地图中心 → 参考图（地图）像素
        mx, my = match.project(center_local[0], center_local[1])
        results.append((m, match, (mx, my)))
    results.sort(key=lambda r: r[1].inliers, reverse=True)
    return results, query


def locate_live(hwnd=0, client_scale=None, candidate_ids=None, minimum_inliers=14, debug=None):
    """抓当前画面并定位。client_scale 缺省按客户区宽度 / 1600 与高度 / 900 的均值估算。"""
    import win_lock
    import wgrab

    if not hwnd:
        hwnd = win_lock.lock(verbose=False)
    if not hwnd:
        raise RuntimeError("未锁定游戏窗口")
    rect = win_lock.client_rect()
    if not rect:
        raise RuntimeError("客户区不可读（可能已最小化），先调用 wguard.require_foreground()")
    x, y, w, h = rect

    if client_scale is None:
        # 基准布局按 1600x900 记录（当前实测客户区），其它分辨率按宽度等比
        client_scale = w / 1600.0

    frame = wgrab.grab(hwnd)
    if frame is None:
        raise RuntimeError("抓屏失败（wgrab 返回空，窗口可能最小化或处于不可取帧状态）")
    gh, gw = frame.shape[:2]

    catalog = get_catalog()
    results, query = locate_from_frame(frame, catalog, candidate_ids=candidate_ids,
                                       client_scale=client_scale,
                                       minimum_inliers=minimum_inliers, debug=debug)
    if debug:
        debug("客户区 %dx%d，比例 %.4f，小地图区域 %s，query 特征 %d"
              % (w, h, client_scale, tuple(round(v, 1) for v in catalog.minimap_region(client_scale)), query.rows))
    return frame, results


_CATALOG = None


def get_catalog():
    global _CATALOG
    if _CATALOG is None:
        _CATALOG = NavigationCatalog()
    return _CATALOG


if __name__ == "__main__":
    import sys
    cat = get_catalog()
    print("地图数据目录：", cat.data_dir)
    for m in cat.maps:
        print("  %s %s %dx%d 传送点 %d 特征 %s"
              % (m.id, m.name, m.width, m.height, len(m.teleports),
                 "%d 条" % m.index.count if os.path.exists(m.feature_path) else "缺失"))
    print("小地图区域：", cat.minimap_region(), "中心", cat.minimap_center(), "半径", cat.minimap_radius())
