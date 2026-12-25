# -*- coding: utf-8 -*-
"""APbetterMap 地图边界读取与几何约束。

数据来源：maps/poi/region-exploration-data.js 中每个区域的 outline 多边形，
坐标系与 APbetterMap /api/state 的 x/y 完全一致（已用历史轨迹点校验）。
"""
import json
import math
import os

def _pick_ap_base():
    """★ 2026-12-08 内置化：边界数据根目录恒为助手自带的 ``fly_sweep/mapcore``。

    不探测、不回退外部 ``APbetterMap-v*`` 安装目录（老板铁律：只要一个软件）。
    函数名保留只为兼容既有调用点。
    """
    import map_home
    return map_home.MAP_CORE


AP_BASE = _pick_ap_base()
DATA_JS = os.path.join(AP_BASE, "maps", "poi", "region-exploration-data.js")

# APbetterMap region 缩写 -> region-exploration-data.js 的 maps 分组（一张大地图 = 一个分组）
# 2026-12-04 实测：两张图的区域在坐标空间大面积重叠（tc-100000 的 26 个第二图传送点
# 全都能"命中"），所以必须按分组隔离判定，否则第一张图会拿第二张图的多边形当边界。
REGION_GROUPS = {
    "xysg": "tc-100000",   # 第一张：倚风林地 / 雾叶密林 / 缘岩山地 / 狼嚎平原 / 迹影崖谷
    "fls": "tc-101000",    # 第二张：丰饶谷地 / 融冬湖 / 迷迹森林 / 终战之痕
}

# 旧版 code -> 单区域名 的强制别名。已确认 "xysg": "迷迹森林" 是错的（迷迹森林属第二张图），
# 该错误会让整场扫图用错多边形、被判成"已到边界"或"离边界很远"，是第一图撞界的根因之一。
REGION_ALIAS = {}

# 老板口述名 -> 数据里的正式区域名（数据源里没有"缘岩山脉"，只有"缘岩山地"）
NAME_ALIAS = {
    "缘岩山脉": "缘岩山地",
    "缘岩山地": "缘岩山地",
    "迹影峡谷": "迹影崖谷",
    "迹影崖谷": "迹影崖谷",
    "雾叶森林": "雾叶密林",
}


def normalize_name(name):
    """把口语区域名归一成数据里的正式名；无法归一原样返回。"""
    if not name:
        return name
    name = str(name).strip()
    if name in NAME_ALIAS:
        return NAME_ALIAS[name]
    for k, v in NAME_ALIAS.items():
        if k in name:
            return v
    return name


def find_region_by_name(name, regions=None):
    """按（口述）区域名找区域；找不到返回 None。"""
    want = normalize_name(name)
    regions = regions or load_regions()
    for r in regions:
        if r.get("name") == want:
            return r
    for r in regions:
        if want and want in (r.get("name") or ""):
            return r
    return None

_cache = {}


def load_regions(path=DATA_JS, group=None):
    """返回 [{'id','name','group','outline':[(x,y)...], 'goals':int}]

    group=None 时返回全部；传 "tc-100000"/"tc-101000" 只返回该大地图的区域。
    """
    key = (path, group)
    if key in _cache:
        return _cache[key]
    txt = open(path, encoding="utf-8").read()
    body = txt[txt.index("{"): txt.rindex("}") + 1]
    data = json.loads(body)
    out = []
    for g, regions in data.get("maps", {}).items():
        if group and g != group:
            continue
        for r in regions:
            ol = r.get("outline") or []
            if len(ol) < 3:
                continue
            out.append({
                "id": r.get("id"),
                "name": r.get("name"),
                "group": g,
                "outline": [(float(p[0]), float(p[1])) for p in ol],
                "goals": len(r.get("goals") or []),
            })
    _cache[key] = out
    return out


def point_in_poly(pt, poly):
    x, y = pt
    c = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if ((y1 > y) != (y2 > y)) and (x < (x2 - x1) * (y - y1) / (y2 - y1) + x1):
            c = not c
    return c


def find_region(x, y, region_code=None, regions=None):
    """按坐标定位区域。

    region_code 为 "xysg"/"fls" 时，只在该大地图的区域里判定，不再跨图混判；
    传入 regions 时以传入为准（老调用方兼容）。
    """
    if regions is None:
        group = REGION_GROUPS.get(region_code) if region_code else None
        regions = load_regions(group=group)
        if region_code and region_code in REGION_ALIAS:
            want = REGION_ALIAS[region_code]
            for r in regions:
                if r["name"] == want:
                    return r
    for r in regions:
        if point_in_poly((x, y), r["outline"]):
            return r
    # 兜底：最近区域
    def d(poly):
        return min(math.hypot(px - x, py - y) for px, py in poly)
    return min(regions, key=lambda r: d(r["outline"])) if regions else None


def dist_to_edge(pt, poly):
    """点到多边形边界的最近距离（内部为正距离，仅返回绝对值）。"""
    x, y = pt
    best = 1e18
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        dx, dy = x2 - x1, y2 - y1
        L2 = dx * dx + dy * dy
        if L2 <= 1e-12:
            continue
        t = ((x - x1) * dx + (y - y1) * dy) / L2
        t = max(0.0, min(1.0, t))
        px, py = x1 + t * dx, y1 + t * dy
        d = math.hypot(x - px, y - py)
        if d < best:
            best = d
    return best


def ray_reach(origin, deg, poly, limit=1e9):
    """从 origin 沿方位 deg（0=东，90=北，y 轴向下）在多边形内可直行的最远距离。"""
    x0, y0 = origin
    dx = math.cos(math.radians(deg))
    dy = -math.sin(math.radians(deg))
    best = limit
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        ex, ey = x2 - x1, y2 - y1
        den = dx * ey - dy * ex
        if abs(den) < 1e-12:
            continue
        # 解 origin + t*d = p1 + u*e
        t = ((x1 - x0) * ey - (y1 - y0) * ex) / den
        u = ((x1 - x0) * dy - (y1 - y0) * dx) / den
        if t > 1e-6 and -1e-9 <= u <= 1 + 1e-9:
            if t < best:
                best = t
    return max(0.0, best)


def bbox(poly):
    xs = [p[0] for p in poly]
    ys = [p[1] for p in poly]
    return min(xs), min(ys), max(xs), max(ys)


def polygon_area(poly):
    s = 0.0
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


# ---------- 覆盖式扫描规划 ----------
def _axis_vectors(deg):
    u = (math.cos(math.radians(deg)), -math.sin(math.radians(deg)))   # 扫描方向
    v = (-u[1], u[0])                                                  # 垂直于扫描方向（侧移）
    return u, v


def line_spans(poly, origin, deg, t, margin=0.0):
    """直线 origin + s*u + t*v 落在多边形内部的 s 区间列表（已两侧收 margin）。"""
    u, v = _axis_vectors(deg)
    ox = origin[0] + t * v[0]
    oy = origin[1] + t * v[1]
    ss = []
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        ex, ey = x2 - x1, y2 - y1
        den = u[0] * ey - u[1] * ex
        if abs(den) < 1e-12:
            continue
        s = ((x1 - ox) * ey - (y1 - oy) * ex) / den
        q = ((x1 - ox) * u[1] - (y1 - oy) * u[0]) / den
        if -1e-9 <= q <= 1 + 1e-9:
            ss.append(s)
    ss.sort()
    spans = []
    for k in range(0, len(ss) - 1, 2):
        a, b = ss[k] + margin, ss[k + 1] - margin
        if b - a >= 20.0:
            spans.append((a, b))
    return spans


def region_axis(poly, deg=None):
    """扫描主方向：默认取包围盒长边方向。"""
    x0, y0, x1, y1 = bbox(poly)
    if deg is not None:
        return float(deg) % 180.0
    return 0.0 if (x1 - x0) >= (y1 - y0) else 90.0


def build_scan(poly, origin=None, deg=None, lane=150.0, margin=35.0, max_lines=200):
    """生成区域内覆盖式扫描航段 [(x0,y0,x1,y1), ...]（蛇形顺序）。"""
    if origin is None:
        # 以多边形质心附近点作为参数原点
        ox = sum(p[0] for p in poly) / len(poly)
        oy = sum(p[1] for p in poly) / len(poly)
        origin = (ox, oy)
    deg = region_axis(poly, deg)
    u, v = _axis_vectors(deg)
    # 端点沿 v 的投影范围
    ts = [(p[0] - origin[0]) * v[0] + (p[1] - origin[1]) * v[1] for p in poly]
    t0, t1 = min(ts), max(ts)
    segs = []
    t = t0 + margin
    flip = False
    while t <= t1 - margin and len(segs) < max_lines:
        spans = line_spans(poly, origin, deg, t, margin=margin)
        for (a, b) in spans:
            pa = (origin[0] + a * u[0] + t * v[0], origin[1] + a * u[1] + t * v[1])
            pb = (origin[0] + b * u[0] + t * v[0], origin[1] + b * u[1] + t * v[1])
            if flip:
                pa, pb = pb, pa
            segs.append((pa[0], pa[1], pb[0], pb[1]))
        flip = not flip
        t += lane
    return segs, deg


def seg_lengths(segs):
    return [math.hypot(s[2] - s[0], s[3] - s[1]) for s in segs]


if __name__ == "__main__":
    regs = load_regions()
    print("区域总数:", len(regs))
    for r in regs:
        x0, y0, x1, y1 = bbox(r["outline"])
        print("  %-6s %-8s id=%s 点数=%d 面积=%.0f bbox=(%.0f,%.0f)-(%.0f,%.0f) 目标=%d"
              % (r["group"], r["name"], r["id"], len(r["outline"]),
                 polygon_area(r["outline"]), x0, y0, x1, y1, r["goals"]))
    r = find_region(4604, 608, "xysg")
    print("\nxysg 解析 ->", r["name"], r["group"])
    print("当前点(4604,608) 在区域内:", point_in_poly((4604, 608), r["outline"]))
    print("距边界: %.0f m" % dist_to_edge((4604, 608), r["outline"]))
    for deg in (0, 45, 90, 180, 225, 270, 315):
        print("  方位 %3d° 可直行 %.0f m" % (deg, ray_reach((4604, 608), deg, r["outline"])))
