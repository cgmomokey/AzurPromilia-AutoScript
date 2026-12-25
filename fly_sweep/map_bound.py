# -*- coding: utf-8 -*-
"""MAP 红线边界判据（v2）：用 AP v1.7.9 官方边界（游戏内大地图红线）做距离场。

真值来源（2026-12-07 换源，老板裁决）：
  J:/GAL/APbetterMap-v1.7.9-蓝色星源扫图/APbetterMap/_internal/assets/game_boundary.json
  的 fls.outer（677 点闭合环）。首点与 /api/regions?region=fls 的 outer 首点一致，
  同一套 8192 map 空间。旧版用的是老板手绘红线瓦片，与真实边界中位差约 22.6m、
  p90 达 48.8m，已作废（可通过 build_map_bound.py --src tiles 复现旧口径）。

为什么它比小地图更好：
  小地图只有 55m 有效视距（半径 68px * 0.78m/px = 53m），且菜单/加载/全屏地图帧会给假红线
  （历史 v18 曾连抓 6 帧假 OK 19.0m）；远距离完全看不见，WARN 几乎等于"已经到墙边"。
  实测（2026-12-07，412 帧 collide 回放）：小地图 px 与官方真值距界 R²仅 0.14，
  输出的米数不可作定量判据；MAP 红线是静态几何，任何位置、任何时刻都能给出连续距离
  （画布内 0~1000m），不受视野、遮挡、heading、UI 帧影响，因此可以做到"提前绕行"。

坐标链（build_map_bound.py 已烘焙，官方 677 点在距离场自洽校验 |dist|<=5m 占 99.7%）：
  AP world (x, y) ∈ [0, 8192]（APbetterMap index.html: const SIZE = 8192）
  8192 map 单位 = 2500 m  => 1 map 单位 = 0.30518 m
  dist 距离场 1024x1024，1 格 = 8 map 单位 = 2.44 m
  dist 正 = 在红线环内（到最近红线的距离），负 = 已飞出环外

用法：
    import map_bound
    mb = map_bound.MapBound()               # 载入失败抛异常，调用方自己兜底
    r = mb.probe(x, y)                      # dict
    if r["state"] == "HARD": ...
"""
import os
import math

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
FIELD = os.path.join(HERE, "maps", "map_bound_1024.npz")          # fls 旧名（兼容）
FIELD_TMPL = os.path.join(HERE, "maps", "map_bound_%s_1024.npz")   # 按 region 的专属场

# ★ 2026-12-07 v25：一张大地图一套红线。player 所在 region 决定用哪张距离场，
#   否则在 xysg（新芽山谷）飞行时拿 fls（城邦地区）的红线判界，全是错判。
#   region 代码 -> 距离场文件：maps/map_bound_<code>_1024.npz
#   fls 老文件名为兼容保留（map_bound_1024.npz）。
GROUP_CODE = {
    "tc-101000": "fls",    # 城邦地区（丰饶谷地/融冬湖/迷迹森林/终战之痕）
    "tc-100000": "xysg",   # 新芽山谷（倚风林地/雾叶密林/缘岩山地/狼嚎平原/迹影崖谷）
}
CODE_ALIAS = {
    "城邦地区": "fls", "丰饶谷地": "fls",
    "新芽山谷": "xysg", "倚风林地": "xysg", "缘岩山地": "xysg",
    "缘岩山脉": "xysg", "狼嚎平原": "xysg", "迹影崖谷": "xysg",
    "迹影峡谷": "xysg", "雾叶密林": "xysg", "雾叶森林": "xysg",
}


def norm_code(region=None):
    """region 可以是 'fls'/'xysg'、AP region dict、或 group 名（tc-101000）。"""
    if region is None:
        return None
    if isinstance(region, dict):
        for k in ("code", "region", "group", "name"):
            v = region.get(k)
            if not v:
                continue
            c = CODE_ALIAS.get(str(v).strip()) or GROUP_CODE.get(str(v).strip())
            if c:
                return c
            s = str(v).strip().lower()
            if s in ("fls", "xysg"):
                return s
        return None
    s = str(region).strip()
    return CODE_ALIAS.get(s) or GROUP_CODE.get(s) or (s.lower() if s.lower() in ("fls", "xysg") else None)


def field_for(region=None):
    """返回该 region 的距离场路径；没有专属场时返回 None（调用方按无判据降级）。"""
    code = norm_code(region)
    if not code:
        return FIELD
    p = FIELD_TMPL % code
    if os.path.exists(p):
        return p
    if code == "fls" and os.path.exists(FIELD):
        return FIELD
    # 未登记的 region 代码：若直接按代码烤过场就认它（如 xll），否则视为无判据
    raw = str(region).strip() if not isinstance(region, dict) else ""
    if raw:
        p2 = FIELD_TMPL % raw
        if os.path.exists(p2):
            return p2
    return None

# 阈值（米，距红线）
# 老板口径："距边界 100m+ 就该绕开"。
# v2 换源后 WARN 保持 110 不动的理由：官方边界与旧手绘边界整体平行贴合，
# 但局部官方更靠内（58 个手绘贴边采样点中 19 个落到官方界外 0~36.6m），
# 若同时收窄 WARN 会让贴边绕行与硬停两个动作叠加、更容易误刹。
WARN_M = 110.0
HARD_M = 45.0
# 小地图报近界、但 MAP 距红线仍大于这个值时，判小地图假报（菜单/UI 帧/反光），不掐航线
FALSE_MM_M = 200.0


def wrap(a, ref=0.0):
    """把角度差折到 (-180, 180]。"""
    d = (float(a) - float(ref)) % 360.0
    return d - 360.0 if d > 180.0 else d


class MapBound(object):
    """MAP 红线边界距离场。"""

    def __init__(self, path=None, warn_m=WARN_M, hard_m=HARD_M, region=None):
        if path is None:
            path = field_for(region)
        if not path:
            raise IOError("区域 %r 没有红线距离场（先跑 build_map_bound.py --region %s）"
                          % (region, norm_code(region) or "?"))
        if not os.path.exists(path):
            raise IOError("缺少红线距离场：%s（先跑 build_map_bound.py）" % path)
        self.region = norm_code(region)
        z = np.load(path)
        self.dist = z["dist"].astype(np.float32)      # (grid, grid) 米，正=环内
        self.grid = int(z["grid"]) if "grid" in z.files else self.dist.shape[0]
        self.cell = float(z["cell"]) if "cell" in z.files else 8.0
        self.m_per_unit = float(z["m_per_unit"]) if "m_per_unit" in z.files else 2500.0 / 8192.0
        self.warn_m = float(warn_m)
        self.hard_m = float(hard_m)
        self.path = path
        # 预存梯度方向（每格），用于"朝内陆"的方向，运行时不必再算
        self._gy, self._gx = np.gradient(self.dist)
        self.inside_ratio = float((self.dist > 0).mean())
        self._miss = 0

    # ---- 基础查询 ----
    def _idx(self, x, y):
        return float(x) / self.cell, float(y) / self.cell

    def dist_at(self, x, y):
        """双线性插值距红线距离（米）。画布外返回 None。"""
        try:
            px, py = self._idx(x, y)
        except (TypeError, ValueError):
            return None
        if not (0.0 <= px <= self.grid - 1.001 and 0.0 <= py <= self.grid - 1.001):
            self._miss += 1
            return None
        x0, y0 = int(px), int(py)
        fx, fy = px - x0, py - y0
        d = self.dist
        v = (d[y0, x0] * (1 - fx) * (1 - fy) + d[y0, x0 + 1] * fx * (1 - fy)
             + d[y0 + 1, x0] * (1 - fx) * fy + d[y0 + 1, x0 + 1] * fx * fy)
        return float(v)

    def grad_at(self, x, y):
        """距离场梯度（每格米/格），指向"距界变大"即环内方向。"""
        px, py = self._idx(x, y)
        x0 = min(max(int(px), 0), self.grid - 2)
        y0 = min(max(int(py), 0), self.grid - 2)
        return float(self._gx[y0, x0]), float(self._gy[y0, x0])

    def safe_deg(self, x, y):
        """朝"安全（环内更深处）"的世界方位角，0=+y 方向约定见 bearing_deg。"""
        gx, gy = self.grad_at(x, y)
        if gx == 0.0 and gy == 0.0:
            return None
        return math.degrees(math.atan2(-gy, gx)) % 360.0

    def edge_deg(self, x, y):
        """朝"最近红线"的方向。"""
        s = self.safe_deg(x, y)
        return None if s is None else (s + 180.0) % 360.0

    # ---- 对外主接口 ----
    def probe(self, x, y):
        """返回 dict：ok/dist_m/inside/state/why/safe_deg/edge_deg。

        state ∈ FREE / WARN / HARD / UNSEEN
          HARD : 已飞出轨外，或距红线 < hard_m  —— 必须收手
          WARN : 距红线 < warn_m               —— 朝边界飞就该提前绕行
          FREE : 距红线 >= warn_m
          UNSEEN: 坐标拿不到或落在画布外
        """
        d = self.dist_at(x, y)
        if d is None:
            return {"ok": False, "dist_m": None, "inside": None, "state": "UNSEEN",
                    "why": "MAP红线无覆盖(x=%s,y=%s)" % (x, y), "safe_deg": None, "edge_deg": None}
        inside = d >= 0.0
        if not inside:
            state = "HARD"
            why = "已飞出红线圈 %.0fm" % abs(d)
        elif d <= self.hard_m:
            state = "HARD"
            why = "距红线 %.0fm" % d
        elif d <= self.warn_m:
            state = "WARN"
            why = "距红线 %.0fm" % d
        else:
            state = "FREE"
            why = "距红线 %.0fm" % d
        return {"ok": True, "dist_m": d, "inside": inside, "state": state, "why": why,
                "safe_deg": self.safe_deg(x, y), "edge_deg": self.edge_deg(x, y)}

    def state(self, x, y):
        """兼容 mm_state 风格的 (state, dist_m, why)。"""
        r = self.probe(x, y)
        return r["state"], r["dist_m"], r["why"]

    def approach(self, x, y, deg, tol=55.0):
        """航向 deg 是否朝着最近那堵红线飞。True/False/None(判不出)。"""
        if deg is None:
            return None
        e = self.edge_deg(x, y)
        if e is None:
            return None
        return abs(wrap(float(deg) % 360.0, e)) <= tol

    def cap_reach(self, x, y, deg, cur_len, margin=None):
        """沿当前航段允许的剩余长度：距红线不足时封顶，避免把航线画到墙上。

        不看航向——只要距界不足，任何向前推进都可能撞上，封顶最安全。
        """
        d = self.dist_at(x, y)
        if d is None:
            return cur_len
        m = self.hard_m if margin is None else float(margin)
        return max(0.0, min(float(cur_len), d - m))


_CACHE = {}


def get(region=None):
    """按 region 的进程内单例，载入失败返回 None（调用方按"无 MAP 判据"降级）。

    region 可为 'fls'/'xysg'/AP region dict/group 名；不传等价 fls（旧行为）。
    """
    code = norm_code(region) or "fls"
    if code in _CACHE:
        return _CACHE[code] or None
    try:
        _CACHE[code] = MapBound(region=code)
    except Exception as e:
        # 该区域无专属场/读不到：缓存 False，避免每帧重复载入刷日志
        _CACHE[code] = False
        try:
            print("[map_bound] region=%s 载入失败：%s" % (code, e))
        except Exception:
            pass
    return _CACHE[code] or None


if __name__ == "__main__":
    import sys
    regs = sys.argv[1:] or ["fls", "xysg"]
    for reg in regs:
        try:
            mb = MapBound(region=reg)
        except Exception as e:
            print("[%s] 不可用：%s" % (reg, e))
            continue
        print("[%s] 距离场 %s：%d x %d，1 格 %.0f map 单位，环内占比 %.3f"
              % (reg, os.path.basename(mb.path), mb.grid, mb.grid, mb.cell, mb.inside_ratio))
        for name, (x, y) in [("地图中心", (4096, 4096)), ("传送点1", (3000, 3000)),
                             ("画布外", (-10, -10))]:
            print("  %s (%s,%s) -> %s" % (name, x, y, mb.probe(x, y)))
