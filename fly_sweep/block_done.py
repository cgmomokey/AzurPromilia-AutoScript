# -*- coding: utf-8 -*-
"""区块完成率判定（F203，老板 2026-12-09 夜间口径）。

口径来源（老板原话）：
  "一件扫荡的地图完成率，设置为每个区块黄区占据90%就默认完成吧，加个设置选项。"

与既有能力的分工（禁止重复造轮子，老板铁律）：
  - F112 `node_plan.py`：以传送门/星脉节点为基点做 Voronoi 分区 + 定边长切块（默认 704 世界单位），
    每块算 valid / done / gap / pct。区块划分、有效区并集、NearestNode 全在它那里，本文件一行都不重写。
  - 本文件只做**判定层**：把 node_plan.build() 的 pct 跟阈值比，回答两个问题
      ① 这个区块（传送点辖区）算不算完成？  ② 整张图算不算完成？
    给 UI「一键扫荡」当闸门用（全部区块达标才算这张图完成 → 才切下一张）。
  - 数据源唯一：`mapcore/data/explored/<region>.png`（alpha>0 = 有黄色涂抹 = 已扫），
    与 `gap_sweep.py::load_paint` 同源，不访问 8765、不启第二个软件。

两种粒度（都输出，闸门默认用 node）：
  - node ：以传送门为基点的 Voronoi 辖区（老板说的"以传送门为基点分割的扫描区块"）
  - block：辖区再切 704 世界单位的小块（node_plan 的 blocks，细粒度缺口定位用）
  默认闸门用 node —— 704 小块里零散未扫格几乎不可能 90%，拿它当闸门会永远不切图。

用法：
  python block_done.py --region xysg                       # 人读：辖区完成率表 + 结论
  python block_done.py --region xysg --thr 90 --json       # 单行 JSON（UI 子进程解析这一行）
  python block_done.py --region fls --thr 85 --unit block --top 12
退出码：0 = 全部区块达标（或阈值 <=0 表示不判）；1 = 有区块不达标；2 = 算不出（覆盖图缺失/解析失败）。
"""
import os
import sys
import io
import json
import time
import zlib
import base64
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import node_plan
import numpy as np


def _game_day():
    """游戏日（04:00 起算），与 apm_day_clear.py / embed_map._game_day 同口径。"""
    t = time.localtime(time.time() - 4 * 3600)
    return "%04d-%02d-%02d" % (t.tm_year, t.tm_mon, t.tm_mday)


def _decode_grid(encoded):
    """zlib+base64+位图 → bool[512,512]（AP ExploreGrid.export 的编码，口径同 bsm.explore.merge）。"""
    if not isinstance(encoded, str) or not encoded:
        return None
    packed_size = node_plan.GRID * node_plan.GRID // 8
    if len(encoded) > packed_size * 2:
        return None
    try:
        packed = zlib.decompress(base64.b64decode(encoded, validate=True))
    except Exception:
        return None
    if len(packed) != packed_size:
        return None
    return np.unpackbits(np.frombuffer(packed, np.uint8)).reshape(
        (node_plan.GRID, node_plan.GRID)).astype(bool)


def _paint(region):
    """取黄层 cells，返回 (cells, 说明)。

    数据源与 UI 地图完全一致，只是绕开 bsm/embed_map（`bsm.render` 用了 `return a, *b`
    扩展解包，3.7.6 主链解释器直接 SyntaxError，接口内核才 ≥3.8）：
      (a) `mapcore/data/user.json` 的 explored[region]（APbetterMap 在跑时才长）
      (b) `marks/explore_live.json` 的 regions[region]（助手按定位自己涂的实时黄层）
    两者 OR 合并，并都按 04:00 日界过滤（过期的当空黄层，与 apm_day_clear 一致）。
    **不读 data/explored/<region>.png**：2026-12-08 内置化后没有任何脚本再写那份 png。
    """
    parts, why = [], []
    day = _game_day()

    lv_path = os.path.join(HERE, "marks", "explore_live.json")
    try:
        d = json.load(io.open(lv_path, encoding="utf-8"))
        if str(d.get("day") or "") == day:
            g = _decode_grid((d.get("regions") or {}).get(region))
            if g is not None:
                parts.append(g)
                why.append("live %d 格" % int(g.sum()))
        else:
            why.append("live 过期(%s)" % d.get("day"))
    except Exception as e:
        why.append("live 读不到(%s)" % type(e).__name__)

    up_path = os.path.join(node_plan.AP, "data", "user.json")
    try:
        d = json.load(io.open(up_path, encoding="utf-8"))
        if str(d.get("explore_day") or "") in ("", day):
            g = _decode_grid((d.get("explored") or {}).get(region))
            if g is not None:
                parts.append(g)
                why.append("user.json %d 格" % int(g.sum()))
            else:
                why.append("user.json 无该区黄层")
        else:
            why.append("user.json 过期(%s)" % d.get("explore_day"))
    except Exception as e:
        why.append("user.json 读不到(%s)" % type(e).__name__)

    if not parts:
        return None, "、".join(why)
    cells = parts[0]
    for g in parts[1:]:
        cells = np.bitwise_or(cells, g)
    return cells, "、".join(why)


def _norm_region(region):
    """region 归一：支持 xysg / fls / tc-101000 三种写法。

    node_plan.MAP_FILE 里只登记了 xysg→tc-100000、tc-101000→tc-101000；
    弗利斯城邦必须用 fls 拼覆盖图（explored/fls.png），所以这里补上 poi 文件映射，
    不动 node_plan 本体（它是 F112 的只读真值）。
    """
    region = (region or "xysg").strip()
    if region in ("fls", "tc-101000", "弗利斯城邦"):
        node_plan.MAP_FILE["fls"] = "tc-101000"
        return "fls"
    return "xysg"


def assess(region="xysg", thr=90.0, unit="node", block=704.0, top=8, pass_ratio=1.0):
    """算一张图的区块完成率。返回 dict（永远返回，不抛异常，失败给 err 字段）。

    pass_ratio（F209，2026-12-10 老板「你来调整扫荡阈值」）：
      总闸门口径。F203 原口径是「每个辖区都 ≥ thr 才算完成」，但实测 xysg 27 个辖区里
      17 个恒为 0%（BOSS 点/星脉节点辖区面积大、环扫半径只覆盖内圈），正数阈值被永久拦死。
      现改为「达标辖区数 / 有块辖区总数 ≥ pass_ratio 即算完成」。
      pass_ratio <= 0 或 >= 1 时退回旧口径（全达标），便于对比与回滚。
    """
    region = _norm_region(region)
    try:
        thr = float(thr)
    except Exception:
        thr = 90.0
    gate = thr > 0
    try:
        pr = float(pass_ratio)
    except Exception:
        pr = 1.0
    pr = 1.0 if pr <= 0 else min(1.0, pr)
    out = {"region": region, "thr": thr, "gate": gate, "unit": unit,
           "ok": False, "err": None}
    cov_p = os.path.join(node_plan.AP, "data", "explored", region + ".png")
    cells, src = _paint(region)
    if cells is None:
        out["err"] = "取不到黄层（%s）；兜底 png 也不存在：%s" % (src, cov_p)
        return out
    out["paint_src"] = src
    try:
        res, _cov, _valid, _poly, _nodes, _nidx = node_plan.build(region, block, cov=cells)
    except SystemExit as e:                      # node_plan 用 SystemExit 报错
        out["err"] = "node_plan 报错：%s" % e
        return out
    except Exception as e:
        out["err"] = "算不出来：%s: %s" % (type(e).__name__, e)
        return out

    st = res["stats"]
    out["block_m"] = st["block_m"]
    out["region_pct"] = st["pct"]                # 整图黄区占比（参考值，不当闸门）
    out["valid_cells"] = st["valid_cells"]
    out["cov_cells"] = st["cov_cells"]

    # ---- 粒度一：传送点辖区（默认闸门）----
    rows = []
    for s in res["nodes"]:
        if not s["blocks"]:                      # 辖区里没有有效块（纯海面），不参与判定
            continue
        rows.append({"name": s["name"], "type": s["type"], "x": s["x"], "y": s["y"],
                     "blocks": s["blocks"], "pct": s["pct"], "gap": s["gap"],
                     "ok": (s["pct"] >= thr) if gate else True})
    rows.sort(key=lambda r: (r["pct"], -r["gap"]))

    # ---- 粒度二：704 小块 ----
    blocks = [{"node": b["node_name"], "cx": b["cx"], "cy": b["cy"], "pct": b["pct"],
               "gap": b["gap"], "valid": b["valid"],
               "ok": (b["pct"] >= thr) if gate else True}
              for b in res["blocks"]]
    blocks.sort(key=lambda b: (b["pct"], -b["gap"]))

    use = rows if unit != "block" else blocks
    total = len(use)
    done_n = sum(1 for r in use if r["ok"])
    ratio = (float(done_n) / total) if total else 0.0
    out.update({
        "blocks": total,
        "done_blocks": done_n,
        "pass_ratio": round(pr, 4),
        "ratio": round(ratio, 4),
        "all_done": bool(use) and (ratio + 1e-9 >= pr),
        "min_pct": use[0]["pct"] if use else 0.0,
        "worst": use[:max(1, top)],
        "node_total": len(rows),
        "node_done": sum(1 for r in rows if r["ok"]),
        "node_min_pct": rows[0]["pct"] if rows else 0.0,
        "quad_total": len(blocks),
        "quad_done": sum(1 for r in blocks if r["ok"]),
        "ok": True,
    })
    return out


def line_of(d):
    """一句话结论（日志/状态栏用）。"""
    if d.get("err"):
        return "区块完成率算不出：%s" % d["err"]
    if not d["gate"]:
        return "%s：已完成率闸门（阈值 0，不判）" % d["region"]
    _pr = d.get("pass_ratio", 1.0)
    _rt = 100.0 * float(d.get("ratio") or 0.0)
    if d["all_done"]:
        return ("%s 算完成：%d/%d 个区块黄区 ≥%g%%（达标率 %.0f%% ≥ 需 %.0f%%，最低块 %g%%）"
                % (d["region"], d["done_blocks"], d["blocks"], d["thr"],
                   _rt, 100.0 * _pr, d["min_pct"]))
    return ("%s 未完成：%d/%d 个区块达标（达标率 %.0f%% < 需 %.0f%%，最低块 %g%%，阈值 %g%%）"
            % (d["region"], d["done_blocks"], d["blocks"], _rt, 100.0 * _pr,
               d["min_pct"], d["thr"]))


def report(d):
    """人读表。"""
    if d.get("err"):
        print("[ERR] %s" % d["err"])
        return
    print("=" * 84)
    print("区块完成率  region=%s  阈值=%g%%  粒度=%s  块边长=%.0f 世界单位  需达标率=%.0f%%"
          % (d["region"], d["thr"], d["unit"], d.get("block_m", 0),
             100.0 * float(d.get("pass_ratio", 1.0))))
    print("整图黄区占比 %.2f%%（有效 %d 格 / 已扫 %d 格）"
          % (d.get("region_pct", 0), d.get("valid_cells", 0), d.get("cov_cells", 0)))
    print("=" * 84)
    print(line_of(d))
    print("-" * 84)
    print("%-22s %-9s %5s %7s %8s  %s" % ("区块/辖区", "类型", "块数", "黄区%", "缺口格", "判定"))
    kn = {"star_node": "星脉节点", "teleport": "简易节点", "boss": "BOSS点"}
    for r in d["worst"]:
        print("%-22s %-9s %5s %7.1f %8d  %s"
              % (r["name"][:20], kn.get(r.get("type"), ""), r.get("blocks", ""),
                 r["pct"], r["gap"], "达标" if r["ok"] else "未达标"))
    print("-" * 84)
    if not d.get("gate"):
        # F221：阈值 0 = 闸门关闭，此时 ok 恒真，再打"N/N 达标（最低 0%）"是失真计数
        print("闸门关闭（阈值 0）：不判达标；整图黄区 %.2f%%，辖区 %d 个、704 小块 %d 个仅作参考"
              % (d.get("region_pct", 0), d["node_total"], d["quad_total"]))
        return
    print("辖区：%d/%d 达标（最低 %g%%）   704 小块：%d/%d 达标（最低块见上表）"
          % (d["node_done"], d["node_total"], d["node_min_pct"],
             d["quad_done"], d["quad_total"]))


def main():
    ap = argparse.ArgumentParser(description="区块完成率判定（F203）")
    ap.add_argument("--region", default="xysg", help="xysg / fls")
    ap.add_argument("--thr", type=float, default=90.0, help="黄区占比阈值(%%)，<=0 表示不判")
    ap.add_argument("--unit", default="node", choices=["node", "block"],
                    help="闸门粒度：node=传送点辖区（默认） / block=704 小块")
    ap.add_argument("--block", type=float, default=704.0)
    ap.add_argument("--top", type=int, default=8)
    ap.add_argument("--pass", dest="pass_ratio", type=float, default=100.0,
                    help="需达标区块占比(%%)，默认 100=全部达标（旧口径）；60 表示六成辖区达标即算完成")
    ap.add_argument("--json", action="store_true", help="只输出一行 JSON（给 UI 子进程解析）")
    a = ap.parse_args()
    _pr = float(a.pass_ratio)
    _pr = 1.0 if _pr <= 0 else min(1.0, _pr / 100.0)
    d = assess(a.region, a.thr, a.unit, a.block, a.top, pass_ratio=_pr)
    if a.json:
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
        # 单个下标必须保证是"最后一行"，UI 取最后一行解析
        print(json.dumps(d, ensure_ascii=False))
        return 0 if d.get("ok") and (d.get("all_done") or not d.get("gate")) else (2 if d.get("err") else 1)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    report(d)
    if d.get("err"):
        return 2
    return 0 if (d["all_done"] or not d["gate"]) else 1


if __name__ == "__main__":
    sys.exit(main())
