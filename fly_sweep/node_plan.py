# -*- coding: utf-8 -*-
"""按 M 大地图传送点（星脉节点 / 简易节点 / BOSS 点）划分扫图区块。

思路（2026-12-04 按用户要求重做）：
  1) 传送点从 APbetterMap 的 poi 数据来：tc-100000.js(世界 200000=xysg 新芽山谷)
     + region-exploration-data.js（含 region outline 与 goals.points 的 map 坐标）。
     实测两边的 map 坐标与 AP 世界坐标是同一套（0..8192），无需标定。
  2) 可传送节点 = 星脉节点(star_node) + 简易节点(teleport) + BOSS 点(boss)，
     用户实测这三类点开面板都有"传送"按钮，能脱离卡机。
  3) 以节点为种子做 Voronoi 分区：每一格归属于最近的可传送节点 ->
     任何一块扫图都绑定一个"逃生传送点"，卡机时传送回该节点即可继续。
  4) 每个 Voronoi 辖区再按固定边长切块（默认 704 世界单位），
     块内统计 有效格/已扫格/缺口，输出可被扫图脚本逐块消费的清单。
  5) 有效区 = 5 个区域 outline 的多边形并集 ∪ 已扫范围，避免扫到海里。

用法：
  python node_plan.py                 # 生成 xysg 的节点分区
  python node_plan.py --block 704
  python node_plan.py --map tc-101000 # 另一张地图
输出：
  marks/nodes_<region>.json    节点+区块清单
  cov/node_plan_<region>.png   可视化
"""
import os, sys, json, re, base64, gzip, argparse, math
import numpy as np
import cv2
import map_home   # ★ 内置地图内核（2026-12-08 起唯一数据源）

HERE = os.path.dirname(os.path.abspath(__file__))
AP = map_home.MAP_CORE
POI = os.path.join(AP, "maps", "poi")
MARKS = os.path.join(HERE, "marks")
COVDIR = os.path.join(HERE, "cov")
GRID, SIZE = 512, 8192
CELL = SIZE // GRID                    # 16 世界单位/格

# region 代码 -> poi 地图文件
#   ★ F478（2027-01-02 老板）：口径与 mapdata.ZONES 对齐。
#     旧账只有 xysg→tc-100000、tc-101000→tc-101000，xll/fls 都得靠调用方临时注入
#     （block_done.py 就是自己补 fls 的），漏注入就落到 build 里 "tc-100000" 兜底，
#     等于把第一张图的数据当别的图用。这里一次补齐三个合法区。
MAP_FILE = {
    "xysg": "tc-100000",   # 新芽山谷 / 第一张图
    "fls": "tc-101000",    # 弗利斯城邦 / 第二张图
    "xll": "tc-200000",    # 夏露露村（村图；POI 有 tc-200000.js，但 region-exploration-data 未收录）
    "tc-100000": "tc-100000",
    "tc-101000": "tc-101000",
    "tc-200000": "tc-200000",
}
# 可传送的 markerType（用户实测：星脉节点、简易节点、BOSS 点都能传送）
TP_TYPES = ("star_node", "teleport", "boss")

_MAP_FILE_RE = re.compile(r"^tc-\d{6}$")


def resolve_map_file(region, where=""):
    """region 代号（或 mapId）→ POI 地图文件名（不带 .js）。非法值一律抛，绝不拼路径。

    ★ F478：与 mapdata.resolve_map_id 同一口径。旧写法 `MAP_FILE.get(region, "tc-100000")`
      对任何未知代号都静默回退第一张图 —— 脏值不报错、还拿错图数据继续算，
      比直接崩更难查。现在未知代号直接抛 ValueError，异常里带调用点。
    """
    z = str(region if region is not None else "").strip()
    if not z:
        raise ValueError("区域代号为空%s —— 拒绝解析 POI 数据文件（合法值：%s）"
                         % (("（%s）" % where) if where else "", "/".join(("xysg", "fls", "xll"))))
    if z in MAP_FILE:
        return MAP_FILE[z]
    if _MAP_FILE_RE.match(z):
        return z
    raise ValueError("非法区域代号 %r%s —— 只接受 xysg/fls/xll 或 mapId（如 tc-100000）"
                     % (z, ("（%s）" % where) if where else ""))


def imread_u(p):
    return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_UNCHANGED)


def _load_js_json(path):
    raw = open(path, encoding="utf-8", errors="ignore").read()
    i = raw.find("{")
    obj, _ = json.JSONDecoder().raw_decode(raw[i:])
    return obj


def load_tc(map_file):
    """tc-xxxx.js 是 base64+gzip 的 points 数据（含 map.lat/lng = AP 世界坐标）。

    ★ F478：拼路径前校验 mapId 形状，读盘前 isfile；坏值不再换来一句 Errno 2。
    """
    _mf = str(map_file if map_file is not None else "").strip()
    if not _MAP_FILE_RE.match(_mf):
        raise ValueError("POI mapId 非法：%r（只接受 tc-加 6 位数字，如 tc-100000），"
                         "拒绝拼成文件路径；区域代号请先过 resolve_map_file()" % (map_file,))
    _path = os.path.join(POI, _mf + ".js")
    if not os.path.isfile(_path):
        raise FileNotFoundError("POI 数据文件不存在: %s（mapId=%s）—— 请核对 mapcore\\maps\\poi"
                                % (_path, _mf))
    raw = open(_path, encoding="utf-8", errors="ignore").read()
    name = os.path.basename(_mf)
    b64 = re.search(r'receive\("%s","([A-Za-z0-9+/=]+)"' % re.escape(name), raw).group(1)
    return json.loads(gzip.decompress(base64.b64decode(b64)).decode("utf-8"))


def load_nodes(map_file):
    """返回 (nodes, outlines, regions)；nodes 为可传送点，outlines 为区域多边形（世界坐标）。"""
    re_data = _load_js_json(os.path.join(POI, "region-exploration-data.js"))
    # ★ F478：region-exploration-data.js 只收录 tc-100000/tc-101000 两张图。
    #   过去这里直接 get(map_file, [])，未收录的图会静默变成"零区域、零节点"，
    #   上层只能看到一句"没有解析到可传送节点"，看不出是数据源根本没这张图。
    #   现在把真实收录清单写进异常，别让村图（tc-200000）被误当成"分区算崩了"。
    _maps = (re_data or {}).get("maps") or {}
    if map_file not in _maps:
        raise ValueError(
            "region-exploration-data.js 未收录地图 %r —— 该文件只收录 %s；"
            "村图 tc-200000 目前没有区域多边形/节点数据，不能用于分区统计"
            % (map_file, "/".join(sorted(_maps.keys()))))
    regions = _maps.get(map_file, [])
    outlines, nodes = [], []
    for r in regions:
        poly = r.get("outline") or []
        if len(poly) >= 3:
            outlines.append((r.get("name"), [(float(p[0]), float(p[1])) for p in poly]))
        for g in r.get("goals", []):
            for p in (g.get("points") or []):
                mt = (p.get("marker") or {}).get("markerType") or ""
                if g.get("category") != "teleport" and mt not in TP_TYPES:
                    continue
                if mt not in TP_TYPES:
                    continue
                mp = p.get("map")
                if not mp:
                    continue
                nodes.append({
                    "id": p.get("id"), "name": p.get("name") or g.get("name") or "?",
                    "type": mt, "region": r.get("name"),
                    "x": round(float(mp[0]), 1), "y": round(float(mp[1]), 1),
                    "game": p.get("game"),
                })
    # 同名去重（region-exploration 与 tc 有重复点）
    seen, uniq = set(), []
    for n in nodes:
        k = (n["name"], round(n["x"]), round(n["y"]), n["type"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(n)
    return uniq, outlines, [r.get("name") for r in regions]


def build_masks(region, outlines, cov):
    """有效掩膜 = 区域多边形并集 ∪ 已扫范围（膨胀 2 格）。"""
    poly = np.zeros((GRID, GRID), np.uint8)
    for _, pts in outlines:
        arr = np.array([[int(round(x / CELL)), int(round(y / CELL))] for x, y in pts], np.int32)
        cv2.fillPoly(poly, [arr], 1)
    valid = poly.astype(bool)
    if cov.any():
        k = np.ones((5, 5), np.uint8)
        grown = cv2.dilate(cov.astype(np.uint8), k)
        valid = valid | grown.astype(bool)
    return valid, poly.astype(bool)


def nearest_node(nodes):
    """每格最近的节点索引（欧氏距离，512x512）。"""
    yy, xx = np.mgrid[0:GRID, 0:GRID]
    wx = (xx + 0.5) * CELL
    wy = (yy + 0.5) * CELL
    best = np.full((GRID, GRID), 1e18, np.float64)
    idx = np.zeros((GRID, GRID), np.int32)
    for i, n in enumerate(nodes):
        d = (wx - n["x"]) ** 2 + (wy - n["y"]) ** 2
        m = d < best
        best[m] = d[m]
        idx[m] = i
    return idx, np.sqrt(best)


def build(region="xysg", block=704, min_valid=0.30, cov=None):
    """cov 可外部注入 512x512 bool 覆盖层（F203，2026-12-09）。

    为什么加这个口：2026-12-08 内置化后黄层改存 `mapcore/data/user.json` 的 explored
    ＋助手实时涂的 `marks/explore_live.json`，**不再写 data/explored/<region>.png**，
    所以原来只读 png 的路径在当前数据源下必然 SystemExit。这里只多一个入参，
    分区/切块/统计口径一行都不动，仍归 F112 唯一所有。
    """
    map_file = resolve_map_file(region, "node_plan.build")   # ★ F478：不再静默兜底 tc-100000
    nodes, outlines, region_names = load_nodes(map_file)
    if not nodes:
        raise SystemExit("没有解析到可传送节点")

    if cov is None:
        cov_p = os.path.join(AP, "data", "explored", region + ".png")
        img = imread_u(cov_p)
        if img is None:
            raise SystemExit("读不到覆盖图 %s（当前黄层在 user.json，请从 embed_map 注入 cov）" % cov_p)
        if img.ndim == 3:
            img = img[..., 0]
        cov = img > 100
    else:
        cov = np.asarray(cov) > 0
        if cov.shape != (GRID, GRID):
            cov = cv2.resize(cov.astype(np.uint8), (GRID, GRID),
                             interpolation=cv2.INTER_NEAREST) > 0
    valid, poly = build_masks(region, outlines, cov)
    nidx, ndist = nearest_node(nodes)

    g = max(1, int(round(block / CELL)))
    blocks = []
    for by in range(0, GRID, g):
        for bx in range(0, GRID, g):
            v = valid[by:by + g, bx:bx + g]
            c = cov[by:by + g, bx:bx + g]
            nv = int(v.sum())
            if nv < min_valid * g * g:
                continue
            nc = int((c & v).sum())
            # 块内多数格归属的节点（取块中心格）
            cy_i = min(GRID - 1, by + g // 2)
            cx_i = min(GRID - 1, bx + g // 2)
            ni = int(nidx[cy_i, cx_i])
            n = nodes[ni]
            # 邻接已扫：块外围一圈有已扫格 -> 可直达，优先
            y0, y1 = max(0, by - g), min(GRID, by + 2 * g)
            x0, x1 = max(0, bx - g), min(GRID, bx + 2 * g)
            adj = bool(cov[y0:y1, x0:x1].sum() > 0)
            blocks.append({
                "node": ni, "node_name": n["name"], "node_type": n["type"],
                "node_xy": [n["x"], n["y"]],
                "x0": bx * CELL, "y0": by * CELL,
                "x1": (bx + g) * CELL, "y1": (by + g) * CELL,
                "cx": int(bx * CELL + g * CELL // 2), "cy": int(by * CELL + g * CELL // 2),
                "valid": nv, "done": nc, "gap": nv - nc,
                "pct": round(100.0 * nc / nv, 1),
                "adj": adj,
                "node_dist": int(round(float(ndist[cy_i, cx_i]))),
            })

    # 节点汇总
    summary = []
    for i, n in enumerate(nodes):
        bs = [b for b in blocks if b["node"] == i]
        gap = sum(b["gap"] for b in bs)
        done = sum(b["done"] for b in bs)
        val = sum(b["valid"] for b in bs)
        summary.append({
            "index": i, "name": n["name"], "type": n["type"], "region": n["region"],
            "x": n["x"], "y": n["y"], "blocks": len(bs), "gap": gap,
            "pct": round(100.0 * done / val, 1) if val else 0.0,
        })
    summary.sort(key=lambda s: -s["gap"])
    order = {s["index"]: k for k, s in enumerate(summary)}
    # 块排序：先按节点缺口顺序，节点内 缺口大 + 邻接优先
    blocks.sort(key=lambda b: (order[b["node"]], not b["adj"], -b["gap"]))
    for k, b in enumerate(blocks):
        b["rank"] = k + 1
        b["node_rank"] = order[b["node"]] + 1

    stats = {
        "valid_cells": int(valid.sum()),
        "cov_cells": int((cov & valid).sum()),
        "pct": round(100.0 * (cov & valid).sum() / max(1, valid.sum()), 2),
        "nodes": len(nodes), "blocks": len(blocks),
        "gap_blocks": sum(1 for b in blocks if b["gap"] > 0),
        "block_m": g * CELL,
    }
    return {"region": region, "map_file": map_file, "region_names": region_names,
            "cell": CELL, "block_m": g * CELL, "stats": stats,
            "nodes": summary, "blocks": blocks}, cov, valid, poly, nodes, nidx


def visualize(region, res, cov, valid, poly, nodes, nidx, block):
    img = np.zeros((GRID, GRID, 3), np.uint8)
    img[valid] = (45, 45, 45)
    img[poly] = (60, 55, 45)
    img[cov & valid] = (70, 150, 70)
    g = max(1, int(round(block / CELL)))
    # Voronoi 边界
    edge = np.zeros((GRID, GRID), bool)
    edge[:-1, :] |= nidx[:-1, :] != nidx[1:, :]
    edge[:, :-1] |= nidx[:, :-1] != nidx[:, 1:]
    img[edge & valid] = (90, 60, 20)
    for b in res["blocks"]:
        bx, by = b["x0"] // CELL, b["y0"] // CELL
        if b["gap"] <= 0:
            col = (110, 190, 110)
        else:
            col = (50, 50, 230) if not b["adj"] else (60, 170, 245)
        cv2.rectangle(img, (bx, by), (bx + g - 1, by + g - 1), col, 1)
    for i, n in enumerate(nodes):
        pt = (int(n["x"] / CELL), int(n["y"] / CELL))
        c = {"star_node": (0, 220, 255), "teleport": (255, 200, 0), "boss": (0, 0, 255)}.get(n["type"], (255, 255, 255))
        cv2.drawMarker(img, pt, c, cv2.MARKER_CROSS, 9, 1)
        cv2.putText(img, n["name"].split("·")[-1][:6], (pt[0] + 3, pt[1] - 3),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.32, c, 1)
    os.makedirs(COVDIR, exist_ok=True)
    out = os.path.join(COVDIR, "node_plan_%s.png" % region)
    cv2.imencode(".png", cv2.resize(img, (1024, 1024), interpolation=cv2.INTER_NEAREST))[1].tofile(out)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", default="xysg")
    ap.add_argument("--block", type=float, default=704.0)
    ap.add_argument("--map", dest="mapfile", default=None)
    a = ap.parse_args()
    if a.mapfile:
        # ★ F478：命令行 --map 是另一个"任意串进 MAP_FILE"的入口，同样先校验形状。
        _mf = str(a.mapfile).strip()
        if not _MAP_FILE_RE.match(_mf):
            raise SystemExit("--map %s 非法：只接受 tc-加 6 位数字（如 tc-100000）" % (a.mapfile,))
        MAP_FILE[a.region] = _mf
    res, cov, valid, poly, nodes, nidx = build(a.region, a.block)
    os.makedirs(MARKS, exist_ok=True)
    fp = os.path.join(MARKS, "nodes_%s.json" % a.region)
    with open(fp, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)

    st = res["stats"]
    print("== 区域 %s（%s）可传送节点 %d 个，区块 %d 块（%.0fm）==" % (
        a.region, "/".join([x for x in res["region_names"] if x]), st["nodes"], st["blocks"], st["block_m"]))
    print("有效格 %d  已扫 %d = %.2f%%  有缺口块 %d" % (
        st["valid_cells"], st["cov_cells"], st["pct"], st["gap_blocks"]))
    print("\n-- 按传送点的辖区（缺口从多到少）--")
    for s in res["nodes"]:
        if s["blocks"] == 0:
            continue
        print("  %-20s %-9s (%4.0f,%4.0f) 块%3d  已扫%5.1f%%  缺口%6d格" % (
            s["name"], {"star_node": "星脉节点", "teleport": "简易节点", "boss": "BOSS点"}.get(s["type"], s["type"]),
            s["x"], s["y"], s["blocks"], s["pct"], s["gap"]))
    print("\n-- 待扫区块 前 15 --")
    for b in res["blocks"][:15]:
        if b["gap"] <= 0:
            break
        print("  #%-3d %-16s (%4d,%4d) 已扫%5.1f%% 缺口%5d格 距节点%4dm %s" % (
            b["rank"], b["node_name"][:14], b["cx"], b["cy"], b["pct"], b["gap"],
            b["node_dist"], "邻接" if b["adj"] else ""))
    print("\n清单:", fp)
    print("可视化:", visualize(a.region, res, cov, valid, poly, nodes, nidx, a.block))


if __name__ == "__main__":
    main()
