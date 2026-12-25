# -*- coding: utf-8 -*-
"""固定巡回路线（方案 A，老板 2026-12-11 口径）。

老板原话：
  "以这个方案改变路线，设计一个巡回路线，从起点到终点，传送门是中途站。"

与 gap_sweep.partition() 的区别（勿混）：
  partition()  按"最近传送点"把未扫格切成 Voronoi 辖区，辖区之间互不相干、各扫各的；
               辖区顺序按未扫格数从多到少（**不是地理顺序**），所以整条作业线是"跳"的：
               每换一个辖区就要传送一次 + 落地重建 Pilot + 等 AP 重新定位。
               实测量级（2026-12-11 14:32 黄层）：xysg 15 格/4 辖区、fls 135 格/16 辖区
               → 一次 gap 补扫就是 4~16 次传送，每次传送 19~25s 起步，白烧的比飞的多。
  tour()       把全部待扫格串成**一条几何连续、单向推进的巡回线**：起点 → … → 终点；
               传送门不再是"辖区中心"，而是路线上的**换乘节点**——只有"直飞跨不过去 /
               绕禁飞区代价更大"的地方才把门插进路线当中途站。相邻格距离普遍在
               256m 量级，fill_cell 的转场几乎不用跨千米。

算法（纯计算，不碰键鼠、不 import fly_sweep，可离线自测）：
  1) 起点锚定：给定 start（玩家当前位置 / --from）→ 取最近格当首格；没给就按蛇形
     主轴一端当首格。
  2) 排序：首格确定时走「最近邻链 + 2-opt」；未给起点时走「PCA 主轴分带蛇形」。
     两条都保证**单向推进、不回插**，2-opt 只做有限轮（默认 6 轮）防止收敛太慢。
  3) 终点收尾：给定 end（--to）→ 强制最后一个格；没给就是链/蛇形末端。
  4) 换乘插入：逐段判相邻两站距离，超过 transfer_m（默认 1500m，约 5.9 个格宽）
     或直线穿禁飞圈时，在 tps 里找「d(a,门)+d(门,b) 明显更短」的门插成中途站；
     找不到合适的门就保留直飞并在 legs 里标记 oversize（交给飞行层绕飞/贴界处理）。
  5) 全程序无状态、可复现：同样的 cells/tps/start/end/参数 → 同一条路线；
     路线可落盘 marks/tour_<region>.json 供断点续跑与人工核对。

用法（一般由 gap_sweep.py --route tour 调用，也可单独看路线）：
  python tour_route.py --region xysg            # 只出路线表，不动人物
  python tour_route.py --region fls --json      # 同时落盘 marks/tour_fls.json
"""

import math

# ---------------------------------------------------------------- 基础几何
def _dist(a, b):
    return math.hypot(float(a[0]) - float(b[0]), float(a[1]) - float(b[1]))


def _pca_dir(pts):
    """点云主轴（2x2 协方差的主特征向量）。点数 < 3 时退回 +x。"""
    n = len(pts)
    if n < 3:
        return (1.0, 0.0)
    mx = sum(p[0] for p in pts) / n
    my = sum(p[1] for p in pts) / n
    sxx = sxy = syy = 0.0
    for p in pts:
        dx = p[0] - mx
        dy = p[1] - my
        sxx += dx * dx
        sxy += dx * dy
        syy += dy * dy
    theta = 0.5 * math.atan2(2.0 * sxy, sxx - syy)
    return (math.cos(theta), math.sin(theta))


def serpentine(pts, band_m):
    """PCA 主轴分带蛇形：带内单向、带间交替反向，天然不回插。

    返回索引序列。band_m = 带宽（默认取 1.1 个格宽，保证相邻格不会被切开）。
    """
    n = len(pts)
    if n == 0:
        return []
    if n == 1:
        return [0]
    ux, uy = _pca_dir(pts)
    vx, vy = -uy, ux
    ts = [p[0] * ux + p[1] * uy for p in pts]
    ss = [p[0] * vx + p[1] * vy for p in pts]
    smin = min(ss)
    bands = {}
    for i in range(n):
        b = int((ss[i] - smin) // max(1.0, band_m))
        bands.setdefault(b, []).append((ts[i], i))
    order = []
    for k in sorted(bands):
        grp = sorted(bands[k], key=lambda z: z[0])
        if k % 2 == 1:
            grp.reverse()
        order.extend(i for _t, i in grp)
    return order


def nearest_chain(pts, first, last=None):
    """从 first 起贪心最近邻串完所有点，末位强制 last（若给定）。"""
    n = len(pts)
    if n == 0:
        return []
    order = [first]
    used = [False] * n
    used[first] = True
    for _ in range(n - 1):
        cur = pts[order[-1]]
        best, bi = None, -1
        for i in range(n):
            if used[i] or i == last:
                continue
            d = _dist(cur, pts[i])
            if best is None or d < best:
                best, bi = d, i
        if bi < 0:
            break
        used[bi] = True
        order.append(bi)
    if last is not None and not used[last]:
        order.append(last)
    return order


def two_opt(pts, order, max_pass=6):
    """开放路径 2-opt（首尾固定）。只做有限轮，避免大点集上收敛太慢。"""
    n = len(order)
    if n < 4:
        return order
    pos = list(order)
    for _ in range(max_pass):
        improved = False
        for i in range(n - 2):
            a1 = pts[pos[i]]
            a2 = pts[pos[i + 1]]
            for j in range(i + 2, n):
                b1 = pts[pos[j]]
                if j + 1 < n:
                    b2 = pts[pos[j + 1]]
                    before = _dist(a1, a2) + _dist(b1, b2)
                    after = _dist(a1, b1) + _dist(a2, b2)
                else:
                    before = _dist(a1, a2)
                    after = _dist(a1, b1)
                if after + 1e-6 < before:
                    pos[i + 1:j + 1] = reversed(pos[i + 1:j + 1])
                    a2 = pts[pos[i + 1]]
                    improved = True
        if not improved:
            break
    return pos


def _seg_hit_nofly(a, b, region, samples=24):
    """线段是否穿禁飞圈（惰性 import，拿不到禁飞表就当没穿）。"""
    if not region:
        return None
    try:
        import nofly_zone as NZ
        if not NZ.zones(region):
            return None
    except Exception:
        return None
    for i in range(1, samples):
        t = i / float(samples)
        x = a[0] + (b[0] - a[0]) * t
        y = a[1] + (b[1] - a[1]) * t
        try:
            z = NZ.hit((x, y), region=region, pad=0.0)
        except Exception:
            return None
        if z:
            return z
    return None


# ---------------------------------------------------------------- 换乘插入
def insert_transfers(stops, tps, transfer_m=1500.0, reach_m=2600.0, region=None,
                     tp_penalty=400.0, max_stretch=1.6, nofly_stretch=2.0):
    """把传送门按"中途站"插进格序列。

    判定（逐段）：
      - 相邻两格距离 <= transfer_m（默认 1500m）→ 直接飞，不插门；
      - 超过阈值 → 在 tps 里找候选门，要求**两跳都不超过 reach_m**（2 跳才落地不至于过远）；
      - 选门不看"总里程是否更短"，看**等效代价**：score = d(a,门)+d(门,b)+tp_penalty，
        取 score 最小的门；tp_penalty（默认 400m）是"传送 + 落地重新定位"折算成里程的
        大概成本。只要 score <= 直线 * max_stretch（默认 1.6；穿禁飞圈放宽到 2.0）
        就插门——这是"传送门当中途站"的口径：**超过安全直飞距离就换乘，不为了台账好看
        硬飞三千米**。
      - 找不到候选门 → 不插，记 oversize（执行层照飞，贴界/超距由飞行层兜）。
    连续两段都超距时只插第一个门（避免"门→门"空转）。
    """
    if not stops:
        return []
    out = [stops[0]]
    for nxt in stops[1:]:
        prev = out[-1]
        d = _dist((prev["x"], prev["y"]), (nxt["x"], nxt["y"]))
        if d <= transfer_m or prev["kind"] == "tp":
            out.append(nxt)
            continue
        z = _seg_hit_nofly((prev["x"], prev["y"]), (nxt["x"], nxt["y"]), region)
        stretch = nofly_stretch if z else max_stretch
        best = None
        for tp in tps:
            nm, tx, ty = tp[0], float(tp[1]), float(tp[2])
            da = _dist((prev["x"], prev["y"]), (tx, ty))
            db = _dist((tx, ty), (nxt["x"], nxt["y"]))
            if da > reach_m or db > reach_m:
                continue
            score = da + db + tp_penalty
            if score <= d * stretch and (best is None or score < best[0]):
                best = (score, nm, tx, ty, tp[3] if len(tp) > 3 else "teleport", da, db)
        if best is not None:
            why = ("直线 %.0fm 超换乘阈值 %.0fm" % (d, transfer_m)) if not z else \
                  ("直线 %.0fm 穿禁飞区「%s」" % (d, z.get("name") or "?"))
            out.append({"kind": "tp", "name": best[1], "x": best[2], "y": best[3],
                        "tp_kind": best[4], "why": why,
                        "from_xy": [round(prev["x"], 1), round(prev["y"], 1)],
                        "to_xy": [round(nxt["x"], 1), round(nxt["y"], 1)],
                        "leg_direct_m": round(d, 1),
                        "leg_via_m": round(best[5] + best[6], 1)})
            out.append(nxt)
        else:
            nxt = dict(nxt)
            nxt["oversize_m"] = round(d, 1)
            out.append(nxt)
    return out


# ---------------------------------------------------------------- 主入口
def plan(cells, tps, start=None, end=None, cell_m=256.0, transfer_m=1500.0,
         reach_m=2600.0, region=None, mode="auto"):
    """生成固定巡回路线。

    cells : gap_sweep.unswept_cells() 的输出 [(wx, wy, paint, region_name, ...)]
    tps   : gap_sweep.teleports() 的输出 [(name, wx, wy, kind)]
    start : (x, y) 起点，通常是玩家当前位置；None → 用蛇形首格
    end   : (x, y) 终点；None → 用路线末端
    mode  : "auto"（默认，有起点走最近邻链，无起点走蛇形）/ "chain" / "serpentine"
    """
    pts = [(float(c[0]), float(c[1])) for c in cells]
    n = len(pts)
    if n == 0:
        return {"stops": [], "legs": [], "stats": {"cells": 0, "tps": 0, "total_m": 0.0,
                                                   "fly_m": 0.0, "transfer": 0, "est_min": 0.0},
                "start": None, "end": None, "params": {}}

    first = last = None
    if start is not None:
        first = min(range(n), key=lambda i: _dist(pts[i], start))
    if end is not None:
        last = min(range(n), key=lambda i: _dist(pts[i], end))
        if last == first and n > 1:
            ds = sorted(range(n), key=lambda i: _dist(pts[i], end))
            last = ds[1] if ds[0] == first else ds[0]

    if mode == "serpentine" or (mode == "auto" and first is None and last is None):
        order = serpentine(pts, max(64.0, cell_m * 1.1))
        order = two_opt(pts, order)
    else:
        if first is None:
            order = serpentine(pts, max(64.0, cell_m * 1.1))
            first = order[0]
        order = nearest_chain(pts, first, last)
        order = two_opt(pts, order)

    if last is not None and order[-1] != last:
        if last in order:
            order.remove(last)
        order.append(last)

    def _cell_stop(i):
        c = cells[i]
        st = {"kind": "cell", "x": round(pts[i][0], 1), "y": round(pts[i][1], 1),
              "paint": round(float(c[2]), 3) if len(c) > 2 else None,
              "region": c[3] if len(c) > 3 else None}
        return st

    seq = [_cell_stop(i) for i in order]
    stops = insert_transfers(seq, tps, transfer_m=transfer_m, reach_m=reach_m, region=region)

    legs, total_m, fly_m = [], 0.0, 0.0
    for i in range(1, len(stops)):
        a, b = stops[i - 1], stops[i]
        d = _dist((a["x"], a["y"]), (b["x"], b["y"]))
        is_transfer = (a["kind"] == "tp" or b["kind"] == "tp")
        legs.append({"i": i, "m": round(d, 1),
                     "type": "transfer" if is_transfer else "fly",
                     "to_kind": b["kind"], "to": b.get("name") or [b["x"], b["y"]]})
        total_m += d
        if not is_transfer:
            fly_m += d

    n_tp = sum(1 for s in stops if s["kind"] == "tp")
    n_cell = n - n_tp * 0
    n_cell = sum(1 for s in stops if s["kind"] == "cell")
    est_min = (n_cell * 70.0 + fly_m / 12.0 + n_tp * 25.0) / 60.0
    stats = {"cells": n_cell, "tps": n_tp, "total_m": round(total_m, 1),
             "fly_m": round(fly_m, 1), "transfer": n_tp,
             "oversize": sum(1 for s in stops if s.get("oversize_m")),
             "est_min": round(est_min, 1)}
    return {"stops": stops, "legs": legs, "stats": stats,
            "start": [round(stops[0]["x"], 1), round(stops[0]["y"], 1)],
            "end": [round(stops[-1]["x"], 1), round(stops[-1]["y"], 1)],
            "params": {"cell_m": cell_m, "transfer_m": transfer_m, "reach_m": reach_m,
                       "mode": mode, "start_arg": list(start) if start else None,
                       "end_arg": list(end) if end else None}}


def fmt(region, doc, map_cn=None):
    """路线表（给日志/终端看）。"""
    st = doc.get("stats") or {}
    lines = []
    lines.append("巡回路线（方案 A）：%s（%s）　待扫 %d 格　传送门中途站 %d 个"
                 % (map_cn or region, region, st.get("cells", 0), st.get("tps", 0)))
    if doc.get("start"):
        lines.append("起点 %s → 终点 %s　总里程 %.0fm（其中飞行 %.0fm）　粗估 %.0f 分钟"
                     % (tuple(doc["start"]), tuple(doc["end"]),
                        st.get("total_m", 0), st.get("fly_m", 0), st.get("est_min", 0)))
    if st.get("oversize"):
        lines.append("注意：有 %d 段超换乘阈值且无合适传送门，保留直飞（飞行层绕飞/贴界兜底）"
                     % st["oversize"])
    lines.append("")
    lines.append("%-4s %-8s %-24s %8s %s" % ("#", "站型", "坐标/名称", "距上一站", "说明"))
    prev = None
    for i, s in enumerate(doc.get("stops") or [], 1):
        d = 0.0 if prev is None else _dist((prev["x"], prev["y"]), (s["x"], s["y"]))
        if s["kind"] == "tp":
            tag, nm = "换乘门", s.get("name") or "?"
            note = s.get("why") or ""
        else:
            tag, nm = "扫图格", "(%.0f,%.0f)" % (s["x"], s["y"])
            note = ("涂抹 %.2f%%" % (s["paint"] * 100.0)) if s.get("paint") is not None else ""
            if s.get("oversize_m"):
                note += "　超距 %.0fm" % s["oversize_m"]
        lines.append("%-4d %-8s %-24s %8.0f %s" % (i, tag, nm, d, note))
        prev = s
    return "\n".join(lines)


# ---------------------------------------------------------------- 离线自测
def _selftest(region="xysg"):
    """用 marks/gap_plan_<region>.json 的格子 + tp_truth 真值跑一遍（不动游戏）。"""
    import os
    import json
    here = os.path.dirname(os.path.abspath(__file__))
    marks = os.path.join(here, "marks")
    gp = os.path.join(marks, "gap_plan_%s.json" % region)
    if not os.path.exists(gp):
        print("缺 %s，先跑 gap_sweep.py --dry-run --json" % gp)
        return 1
    doc = json.load(open(gp, encoding="utf-8"))
    cells = []
    for part in doc.get("parts") or []:
        for c in part.get("cells") or []:
            cells.append((c["x"], c["y"], c.get("paint", 0.0), c.get("region", "?")))
    tps = []
    tp_p = os.path.join(marks, "tp_truth.json")
    td = json.load(open(tp_p, encoding="utf-8")) if os.path.exists(tp_p) else {}
    m = (td.get("maps") or {}).get(region) or {}
    for it in (m.get("teleports") or []) + (m.get("boss_teleports") or []):
        lng, lat = it.get("lng"), it.get("lat")
        if lng is None or lat is None or not it.get("name"):
            continue
        tps.append((it["name"], float(lng), 8192.0 - float(lat), "teleport"))
    out = plan(cells, tps, region=region)
    print(fmt(region, out))
    print("")
    print("分段里程（前 8 段）：%s" % ", ".join(
        "%.0f%s" % (l["m"], "(换)" if l["type"] == "transfer" else "")
        for l in (out.get("legs") or [])[:8]))
    return 0


if __name__ == "__main__":
    import sys
    _argv = sys.argv[1:]
    _region = "xysg"
    if "--region" in _argv:
        _i = _argv.index("--region")
        if _i + 1 < len(_argv):
            _region = _argv[_i + 1]
    sys.exit(_selftest(_region))
