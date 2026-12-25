# -*- coding: utf-8 -*-
"""F379 净空走廊绕行规划（落点 → 空洞目标点，按红线距离场绕行走廊）。

病根（2026-12-22 老板核账）：花林幽境 / 执言者祭坛两侧大空洞，直线飞过去必然穿红线
警戒带（WARN 110m / HARD 45m）。现行 advance() 撞界后只会「沿边滑行 → 反向直退 → 放弃」，
滑开又朝目标直线飞回去，反复空转，最后记「贴界放弃」。不是地图没路，是飞行路线一直是直线。

本模块只做规划、不动飞行：给起点与目标点，返回一串「净空航点」，让调用方逐点接力飞，
把「直线撞墙」换成「沿距离场等距线绕行」。

口径：
- 距离场 maps/map_bound_1024.npz（1024×1024，cell=8 单位，m_per_unit≈0.305176）
- 降采样 STRIDE=4（每格 32 单位 ≈ 9.77m），8 邻域 Dijkstra，代价取欧氏米数
- 只允许走 dist >= clear_m 的格；起点/终点本就压在警戒带内时，各自就近挂到合格格
- 出图后做贪心直视压缩，每段门槛 = min(clear_m, 段两端点自身净空)，避免被起点 68m 卡死
- 压缩完的点即航点；最后一个点是终点本身，调用方自行剔除

对外只有一个函数：plan(start, goal, region=None, clear_m=CLEAR_M) -> dict
  ok       走廊是否可用（False 时调用方按原直飞逻辑降级）
  direct   直线本身净空够，无需绕行
  waypoints 中间航点 [(x, y), ...]，不含起点、不含终点
  legs      各段最小净空（米），便于日志核对
  why       失败原因
任何异常一律吞掉返回 ok=False，绝不阻断主流程。
"""

import math
import heapq

import numpy as np

try:
    import map_bound
except Exception:                     # 缺依赖时本模块整体降级
    map_bound = None

STRIDE = 4                            # 降采样步长（格）
CLEAR_M = 80.0                        # 走廊净空口径（米）：老板 2026-12-22 取舍建议值
LINE_STEP_M = 15.0                    # 直线净空采样步长（米）
_CACHE = {}


def _load(region=None):
    if map_bound is None:
        return None
    key = map_bound.norm_code(region) or str(region)
    if key in _CACHE:
        return _CACHE[key]
    path = map_bound.field_for(region)
    if not path:
        return None
    z = np.load(path)
    dist = z["dist"].astype(np.float32)
    cell = float(z["cell"])
    mpu = float(z["m_per_unit"])
    unit = cell * STRIDE
    g = dict(dist=dist, sub=dist[::STRIDE, ::STRIDE].copy(), cell=cell, mpu=mpu,
             unit=unit, step_m=unit * mpu, n=int(dist.shape[0] // STRIDE), path=path)
    _CACHE[key] = g
    return g


def d_at(g, x, y):
    """双线性插值距红线距离（米）；场外返回 None。"""
    px, py = float(x) / g["cell"], float(y) / g["cell"]
    n = g["dist"].shape[0]
    if not (0.0 <= px <= n - 1.001 and 0.0 <= py <= n - 1.001):
        return None
    x0, y0 = int(px), int(py)
    fx, fy = px - x0, py - y0
    d = g["dist"]
    return float(d[y0, x0] * (1 - fx) * (1 - fy) + d[y0, x0 + 1] * fx * (1 - fy)
                 + d[y0 + 1, x0] * (1 - fx) * fy + d[y0 + 1, x0 + 1] * fx * fy)


def line_min(g, p, q, step=LINE_STEP_M):
    """线段 p→q 上的最小净空（米）。"""
    L = math.hypot(q[0] - p[0], q[1] - p[1])
    if L < 1e-6:
        v = d_at(g, p[0], p[1])
        return -1e9 if v is None else v
    n = max(2, int(L / step) + 1)
    mn = 1e9
    for i in range(n + 1):
        t = i / float(n)
        v = d_at(g, p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)
        if v is None:
            return -1e9
        if v < mn:
            mn = v
    return mn


def _nearest_ok(g, ix, iy, clear_m, rad=6):
    sub, n = g["sub"], g["n"]
    best = None
    for r in range(0, rad + 1):
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                if max(abs(dx), abs(dy)) != r:
                    continue
                x, y = ix + dx, iy + dy
                if 0 <= x < n and 0 <= y < n and sub[y, x] >= clear_m:
                    dd = dx * dx + dy * dy
                    if best is None or dd < best[0]:
                        best = (dd, x, y)
        if best:
            return best[1], best[2]
    return None


def _dijkstra(g, s, t, clear_m):
    sub, n, step = g["sub"], g["n"], g["step_m"]
    sx, sy = int(round(s[0] / g["unit"])), int(round(s[1] / g["unit"]))
    tx, ty = int(round(t[0] / g["unit"])), int(round(t[1] / g["unit"]))
    ok = sub >= clear_m
    s2 = (sx, sy) if (0 <= sx < n and 0 <= sy < n and ok[sy, sx]) else _nearest_ok(g, sx, sy, clear_m)
    t2 = (tx, ty) if (0 <= tx < n and 0 <= ty < n and ok[ty, tx]) else _nearest_ok(g, tx, ty, clear_m)
    if not s2 or not t2:
        return None, "端点附近找不到 >=%.0fm 的净空格" % clear_m
    INF = 1e18
    dist = np.full((n, n), INF, dtype=np.float64)
    prev = np.full((n, n), -1, dtype=np.int32)
    ax, ay = s2
    dist[ay, ax] = 0.0
    h = [(0.0, ax, ay)]
    NB = ((-1, 0, 1.0), (1, 0, 1.0), (0, -1, 1.0), (0, 1, 1.0),
          (-1, -1, 1.41421356), (1, -1, 1.41421356), (-1, 1, 1.41421356), (1, 1, 1.41421356))
    while h:
        dcur, x, y = heapq.heappop(h)
        if dcur > dist[y, x] + 1e-9:
            continue
        if (x, y) == t2:
            break
        for dx, dy, w in NB:
            nx, ny = x + dx, y + dy
            if not (0 <= nx < n and 0 <= ny < n) or not ok[ny, nx]:
                continue
            nd = dcur + w * step
            if nd < dist[ny, nx] - 1e-9:
                dist[ny, nx] = nd
                prev[ny, nx] = y * n + x
                heapq.heappush(h, (nd, nx, ny))
    if dist[t2[1], t2[0]] >= INF:
        return None, "净空 %.0fm 下走廊不通" % clear_m
    path = []
    cx, cy = t2
    while True:
        path.append((cx, cy))
        p = prev[cy, cx]
        if p < 0:
            break
        cy, cx = divmod(int(p), n)
    path.reverse()
    return path, "ok"


def _compress(g, s, t, path, clear_m):
    pts = [s] + [(x * g["unit"], y * g["unit"]) for (x, y) in path] + [t]
    out = []
    i = 0
    last = len(pts) - 1
    while i < last:
        j = last
        while j > i + 1:
            da = d_at(g, pts[i][0], pts[i][1])
            db = d_at(g, pts[j][0], pts[j][1])
            need = min([v for v in (clear_m, da, db) if v is not None] or [clear_m])
            if line_min(g, pts[i], pts[j]) >= need:
                break
            j -= 1
        out.append(pts[j])
        i = j
    return out


def plan(start, goal, region=None, clear_m=CLEAR_M):
    """规划净空走廊航点。永不抛异常。"""
    out = dict(ok=False, direct=False, waypoints=[], legs=[], why="")
    try:
        g = _load(region)
        if g is None:
            out["why"] = "无距离场"
            return out
        s = (float(start[0]), float(start[1]))
        t = (float(goal[0]), float(goal[1]))
        mn = line_min(g, s, t)
        straight = math.hypot(t[0] - s[0], t[1] - s[1])
        if mn >= clear_m:
            out.update(ok=True, direct=True, why="直线净空 %.0fm 已够" % mn, min_clear=mn,
                       len_m=straight, straight_m=straight)
            return out
        path, why = _dijkstra(g, s, t, clear_m)
        if not path:
            out.update(why=str(why), min_clear=mn, straight_m=straight)
            return out
        comp = _compress(g, s, t, path, clear_m)
        if comp and math.hypot(comp[0][0] - s[0], comp[0][1] - s[1]) < 1e-6:
            comp = comp[1:]
        wps = []
        legs = []
        prev = s
        for p in comp:
            if math.hypot(p[0] - t[0], p[1] - t[1]) < 1e-6:
                legs.append(line_min(g, prev, p))
                prev = p
                continue
            wps.append(p)
            legs.append(line_min(g, prev, p))
            prev = p
        chain = [s] + wps + [t]
        real = 0.0
        for i in range(len(chain) - 1):
            real += math.hypot(chain[i + 1][0] - chain[i][0], chain[i + 1][1] - chain[i][1])
        out.update(ok=True, direct=False, waypoints=wps, legs=legs, len_m=real,
                   straight_m=straight, min_clear=mn, clear_m=clear_m, why="走廊")
        return out
    except Exception as e:                     # 规划失败一律降级，不阻断主流程
        out["why"] = "异常 %s" % e
        return out


if __name__ == "__main__":
    g = _load("fls")
    print("场 %s｜降采样 %dx%d｜每格 %.2fm" % (g["path"], g["n"], g["n"], g["step_m"]))
    for nm, s, t in (("花林幽境落点→东北湾对面", (1657.6, 5770.1), (1900.0, 5500.0)),
                     ("祭坛落点→东侧大空洞", (4346.7, 2482.6), (5330.0, 1930.0))):
        r = plan(s, t, region="fls")
        print("\n%s：direct=%s len=%.0fm straight=%.0fm legs=%s why=%s"
              % (nm, r["direct"], r.get("len_m", 0), r.get("straight_m", 0),
                 ["%.0f" % v for v in r["legs"]], r["why"]))
        for i, p in enumerate(r["waypoints"]):
            print("   wp%d (%.0f,%.0f) D=%.0fm" % (i + 1, p[0], p[1], d_at(g, p[0], p[1])))
