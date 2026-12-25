# -*- coding: utf-8 -*-
"""未扫区域补扫：默认走「固定巡回路线」（方案 A），保留旧「按传送点分区」可回退。

口径来源（老板 2026-12-07 口径 + 2026-12-11 方案 A 改口径）：
  2026-12-07："扫图方案是根据传送门分割区域，然后扫未扫过区域，也就是 map 里没有黄色涂抹的区域。"
  2026-12-11："索引，方案 A，备份目前的，然后以这个方案改变路线，设计一个巡回路线，
              从起点到终点，传送门是中途站。"
  → --route tour（默认）：全部未扫格串成一条单向巡回线，起点出发逐格推进到终点，
    传送门只在"相邻两格距离超安全直飞阈值 / 直线穿禁飞区"时当换乘站插进路线中间。
  → --route park（回退）：旧行为，按最近传送点切 Voronoi 辖区、辖区按格数降序逐个传送。

与 fill_sweep.py 的区别（勿混）：
  fill_sweep.py  从当前位置贪心就近推大格，靠腿走路转场，不分区、不认传送门。
  gap_sweep.py   默认方案 A 巡回线（tour_route.py 排线 + 本文件执行）；
                 --route park 时退化成旧分区作业（传送到辖区中心 → 只扫辖区格）。

数据源（关键）：
  "黄色涂抹"= APbetterMap 运行期的探索覆盖层。
  - 首选 GET http://127.0.0.1:8765/api/explore?k=<token>（token 读 data/lan.json）：
    返回 RGBA PNG，RGB 恒为 (120,217,255)，**alpha>0 即涂抹**，alpha==0 即未扫。
  - 兜底 data/explored/<region>.png：单通道 >100 为已扫（这是落盘快照，可能落后）。
  坐标：世界坐标 (x, y) → 底图像素 (x/16, y/16)，8192 世界单位 → 512 px。

用法：
  python gap_sweep.py --dry-run                 # 只出巡回路线表，不动人物
  python gap_sweep.py --dry-run --json          # 同时落盘 marks/tour_fls.json + gap_plan_fls.json
  python gap_sweep.py --run --minutes 120       # 按巡回线实际补扫
  python gap_sweep.py --dry-run --route park    # 回退旧分区口径看任务表
"""
import os, sys, json, math, time, argparse, urllib.request, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import cv2
import tour_route as TR                 # 方案 A：固定巡回路线（纯计算，不碰键鼠）

HERE = os.path.dirname(os.path.abspath(__file__))
MARKS = os.path.join(HERE, "marks")

# ★ 2026-12-08 内置化（老板铁律）：地图数据根目录恒为助手自带 fly_sweep/mapcore。
#   不再在 J:\GAL 下探测 APbetterMap-v* 外部安装目录，不启动、不依赖第二个软件。
import map_home
AP_BASE = map_home.MAP_CORE

GRID, SIZE = 512, 8192
CELL = SIZE // GRID                    # 16 世界单位/像素格
GROUP = {"fls": "tc-101000", "xysg": "tc-100000"}
MAP_CN = {"fls": "弗利斯城邦", "xysg": "新芽山谷"}


# ---------------------------------------------------------------- 探索涂抹层
SKIP_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "records")

# ★ F229（2026-12-10 巡检）：分区级贴界连败保护（第二道防线，配合 F228 任务表红线剔除）。
#   真机证据：PID 85972 分区 2/9「唤雷遗迹·简易节点」16:34:18~16:46:27 连 7 格全部
#   「本格放弃（贴界放弃）」，每格白飞 40~180s；目标点 map_bound.dist_at 实测为负
#   （(5504,2176)=-44.4m / (5760,1920)=-152.8m，已在官方红线外），把限时耗在空中。
#   F228 在任务表侧剔界外格；这里再加一道：同一分区连续 N 格判「贴界放弃/卡死停滞」
#   即认定本区剩余格地形不可达，剩余格一次性记入跳过台账并结束本区，不逐格白飞。
#   （红线 45m 只保证"不在界外"，不保证地形可达，故仍需本层兜底。）
_BOUND_GIVEUP_MAX = 4


def _skip_path(region):
    return os.path.join(SKIP_DIR, "skip_%s.json" % region)


def load_skips(region):
    """F225：读"贴界不可达/卡死停滞"格台账，返回 {(x, y): reason}。"""
    try:
        with open(_skip_path(region), "r", encoding="utf-8") as fp:
            data = json.load(fp)
    except Exception:
        return {}
    out = {}
    for k, v in (data.get("cells") or {}).items():
        try:
            x, y = str(k).split(",")
            out[(int(float(x)), int(float(y)))] = str(v)
        except Exception:
            continue
    return out


def add_skip(region, x, y, reason):
    """F225：把不可达格记进台账，避免后续轮次反复从传送点飞过去贴界绕圈。"""
    skips = load_skips(region)
    skips[(int(x), int(y))] = str(reason)
    try:
        os.makedirs(SKIP_DIR, exist_ok=True)
        tmp = _skip_path(region) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fp:
            json.dump({"updated": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "cells": {"%d,%d" % k: v for k, v in skips.items()}},
                      fp, ensure_ascii=False, indent=1)
        os.replace(tmp, _skip_path(region))
    except Exception as e:
        F.log("  跳过台账写入失败：%s" % e)


def ap_state():
    """★ 内置状态源（2026-12-08）：读助手自有视觉定位，不再访问 8765。

    ★ F242（2026-12-11）定位入口修复：旧实现只调 `locate_source.last_local_ok()`，
      那是**本进程内存缓存**，只有本进程亲自成功定位过一次才会有值。而首测
      （temp/run_tourA_xysg_1518.log L1「AP：None(xysg) 位置 (-,-) 状态 未出坐标 fix=False」、
      L53 起点段未定位直接跳过）跑在**新进程**里 —— 定位其实由 UI 侧进程在做，
      抓帧结果落盘在 temp/live_pos.json，本进程缓存永远是空 → 起点段必然跳过。
      现在改走 `locate_source.read_local_follow()` 的三层兜底（顺序即优先级）：
        ① 主动抓帧定位 read_local()（成功会顺手刷新 temp/live_pos.json 与进程缓存）；
        ② 读 temp/live_pos.json（UI 侧/上一轮进程写下的新鲜解，20s 内有效）；
        ③ 本进程 20s 内的最近成功值（原 last_local_ok 口径，作为最后兜底）。
      三层都拿不到才返回未定位。字段名（x/y/region/region_name/fix/state/age）与旧实现
      完全一致，wait_fix()/main() 的调用点不需要改。
    """
    try:
        import locate_source as _LS
        pos = _LS.read_local_follow()
    except Exception as e:
        return {"_err": str(e)}
    if not pos:
        return {"fix": False, "x": None, "y": None, "state": "未出坐标",
                "region": None, "region_name": None, "source": "local"}
    rg = pos.get("region")
    # age/source 尽量沿用上游标注：live_pos.json 与进程缓存会带 source="live"/"cache"
    # 与 why，便于日志分辨"这次是抓帧拿到的还是从盘上捡的"。
    age = pos.get("age")
    if age is None:
        try:
            age = _LS.last_local_ok()[1]
        except Exception:
            age = None
    d = {"fix": True, "x": pos.get("x"), "y": pos.get("y"),
         "heading": pos.get("heading"), "region": rg,
         "region_name": MAP_CN.get(rg) if rg else None,
         "state": "已定位", "source": pos.get("source") or "local", "age": age,
         "why": pos.get("why")}
    return d


_PAINT_WARNED = set()      # 同一 region 的"无黄层"告警只打一次，避免热循环刷屏


def load_paint(region, save_snapshot=True):
    """返回 (painted: bool[512,512], meta)。painted=True 表示"有黄色涂抹"=已扫。

    ★ F221（2026-12-10）三级降级，与 fill_sweep.load_cov 的 F212 同口径：
      (1) 首选 block_done._paint()：与 UI 地图同源的实时黄层
          （marks/explore_live.json + AP data/user.json，按 04:00 日界过滤）；
      (2) 退废弃快照 mapcore/data/explored/<region>.png
          （2026-12-08 内置化后已无任何脚本再写这份 png）；
      (3) 都没有则返回全空黄层，**不再 SystemExit**
          （旧实现直接退出 → UI 闸门判不达标后补扫必崩，F203 之后的 P0）。
    meta 仍保证 painted_pct / src / snapshot 三键存在；新增 degraded / why / src_desc：
      src      仍给"可当路径用"的值（快照或旧 png），不写描述串，避免下游当路径读；
      src_desc 说明真实数据源，便于日志定位；
      degraded 为真表示"没拿到黄层，这份计划等于整图重扫"，不是真扫完了。
    """
    import datetime as _dt
    meta = {"region": region, "src": None, "snapshot": None,
            "painted_pct": 0.0, "degraded": False, "src_desc": None, "why": None}
    painted, why = None, ""

    # (1) 实时黄层：唯一活数据源
    try:
        import block_done as _bd
        cells, why = _bd._paint(_bd._norm_region(region))
    except Exception as e:
        cells = None
        why = "block_done._paint 异常(%s: %s)" % (type(e).__name__, e)
    meta["why"] = why
    if cells is not None:
        arr = np.asarray(cells)
        if arr.shape == (GRID, GRID):
            painted = arr.astype(bool)
            meta["src_desc"] = "live:block_done._paint"

    # (2) 废弃 png 兜底
    if painted is None:
        p = os.path.join(AP_BASE, "data", "explored", region + ".png")
        if os.path.exists(p):
            img = None
            try:
                img = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_UNCHANGED)
            except Exception as e:
                meta["why"] = "%s；png 解码异常(%s)" % (why, type(e).__name__)
            if img is not None:
                if img.ndim == 3 and img.shape[2] >= 4:
                    painted = img[..., 3] > 0          # RGBA 涂抹层：alpha 才是掩码
                elif img.ndim == 3:
                    painted = img[..., 0] > 100
                else:
                    painted = img > 100
                if painted.shape != (GRID, GRID):
                    painted = cv2.resize(painted.astype(np.uint8), (GRID, GRID),
                                         interpolation=cv2.INTER_NEAREST) > 0
                meta["src"] = p
                meta["src_desc"] = "deprecated_png"

    # (3) 全空兜底：不崩，但必须让调用侧知道"这不是真扫完了"
    if painted is None:
        painted = np.zeros((GRID, GRID), bool)
        meta["degraded"] = True
        meta["src_desc"] = "empty"
        if region not in _PAINT_WARNED:
            _PAINT_WARNED.add(region)
            print("[gap] 警告：%s 取不到黄层（%s），旧覆盖图 data/explored/%s.png 也不存在，"
                  "按全空处理；本次计划等于整图重扫，先用助手地图页/AP 跑一轮扫描出黄层。"
                  % (region, why, region))

    # 快照：统一存 bool 掩码的 0/255 灰度图（旧实现存原始 png）；文件名带毫秒避免同秒覆盖
    if save_snapshot:
        try:
            d = os.path.join(MARKS, "explore")
            os.makedirs(d, exist_ok=True)
            fn = os.path.join(d, "explore_%s_%s.png"
                              % (region, _dt.datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]))
            cv2.imencode(".png", painted.astype(np.uint8) * 255)[1].tofile(fn)
            meta["snapshot"] = fn
            if not meta["src"]:
                meta["src"] = fn
        except Exception:
            pass

    # 口径：整图 512x512 涂抹率（不等于 block_done 按 valid_cells 算的 region_pct）
    meta["painted_pct"] = round(100.0 * painted.sum() / painted.size, 2)
    return painted, meta


# ---------------------------------------------------------------- 传送点
def teleports(region):
    """返回 [(name, wx, wy, kind)]，只取可传送的真值点。

    世界坐标唯一口径：世界 x = lng，世界 y = 8192 - lat（别直接拿 lat 比 y）。
    2026-12-10 实测（xysg 8/8 传送点）：该口径与 goto 实际落地差 17~48m；
    而 marks/nodes_<region>.json 里的 x/y 实为 (lat, lng) 且未翻转，偏差 2000~4300m，
    因此 nodes 只作 tp_truth 缺 lng/lat 时的兜底，并同样换算回世界域。
    """
    out = []
    nodes_p = os.path.join(MARKS, "nodes_%s.json" % region)
    nodes = {}
    if os.path.exists(nodes_p):
        for n in json.load(open(nodes_p, encoding="utf-8")).get("nodes") or []:
            nodes[n.get("name")] = (float(n["x"]), float(n["y"]))
    tp_p = os.path.join(MARKS, "tp_truth.json")
    doc = json.load(open(tp_p, encoding="utf-8")) if os.path.exists(tp_p) else {}
    m = (doc.get("maps") or {}).get(region) or {}

    def push(item, kind):
        nm = item.get("name")
        if not nm:
            return
        # ★ 2026-12-10 14:50 坐标域修复（老板授权巡检中实测确认）：
        #   世界坐标唯一口径 = (lng, SIZE-lat)。xysg 实测 8/8 传送点
        #   goto 落地与该口径差 17~48m（定位噪声级），可信。
        #   原实现对 xysg「优先读 nodes_xysg.json 的 x/y」，但那份文件存的其实是
        #   (lat, lng)（x=lat、y=lng，且没做 8192 翻转）——实测偏差 2000~4300m，
        #   于是 partition() 按错距离给格子派传送点，分区落地即全部「过远，跳过」空转：
        #   本轮 13:56~14:39 共 115 次过远跳过、8 个分区里多数零收获。
        #   nodes 只在 tp_truth 缺 lng/lat 时兜底，且同样换算回世界域。
        lng, lat = item.get("lng"), item.get("lat")
        if lng is not None and lat is not None:
            x, y = float(lng), SIZE - float(lat)
        elif nm in nodes:
            nx, ny = nodes[nm]                 # nodes 存的是 (lat, lng)
            x, y = ny, SIZE - nx               # → 世界 = (lng, SIZE-lat)
        else:
            return
        out.append((nm, x, y, kind))

    for it in m.get("teleports") or []:
        push(it, "teleport")
    for it in m.get("boss_teleports") or []:
        push(it, "boss_tp")
    seen, uniq = set(), []
    for t in out:
        if t[0] in seen:
            continue
        seen.add(t[0])
        uniq.append(t)
    return uniq


# ---------------------------------------------------------------- 未扫格
def region_outlines(region):
    try:
        import region_map as rm
        return rm, rm.load_regions(group=GROUP[region])
    except Exception as e:
        print("[warn] 区域轮廓加载失败（不做区域内外过滤）：%s" % e)
        return None, []


def unswept_cells(painted, region, cell_m=256.0, thresh=0.15, margin=60.0,
                  red_margin=45.0):
    """把未扫的小格聚成 cell_m 大格，只保留"在区域轮廓内、且没跨出官方红线"的格。

    ★ F227（2026-12-10 巡检）：补官方红线距离场过滤。
    原来只按 outline（AP region-exploration-data.js 的区块划分线）过滤，
    而 fly_sweep.py 里已有实测口径——outline 不是真实可飞边界（181 个顶点对官方
    红线中位偏差 321.8m、90% 顶点差 >100m），判界一律以官方 game_boundary.json
    烤成的 maps/map_bound_<region>_1024.npz 距离场为准。
    结果就是本函数把红线外 100~260m 的格当成"待扫"派下去，真机每格必撞红线
    （实测 PID 85972：目标 x≥7040 全废，撞界点固定 x≈6660，8 格只成功 3 格），
    每格白飞 30~90s 才「贴界放弃」。

    这里按格中心 + 格内 4 个内缩角点取最小距红线值，小于 red_margin（默认 45m，
    对齐 map_bound.HARD_M 硬停线：比这更近飞过去必触发红线硬停）直接剔除；
    拿不到距离场时按原逻辑降级。
    阈值实测（xysg 16:35，256m 格/thresh 0.15）：45m→留 1 格（残格 2432,1920，
    格心距红线 77.5m）；60m→0 格（把这一格也丢了）；90m→0 格。故取 45。
    """
    cg = max(1, int(round(cell_m / CELL)))
    n = GRID // cg
    rm, regs = region_outlines(region)
    # 官方红线距离场（负数=已在界外）。拿不到就 None，走原 outline 逻辑。
    mb = None
    try:
        import map_bound as _mbm
        mb = _mbm.get(region)
    except Exception as _e:
        print("[gap] 红线距离场不可用（不做红线外剔除）：%s" % _e)
    _half = cg * CELL * 0.25
    _n_red = 0
    # ★ F239（2026-12-11 老板）：禁飞区（不可飞地形）剔除。
    #   xysg 地图中心是一团蓝色漩涡，这块不能飞：2026-12-11 08:22-08:30 一键扫荡在那里
    #   「低空受阻 0.0m/s → 抬升脱障 → 停滞 → 自救」反复，40 秒没出去，最后 F10 急停。
    #   原来只剔除「官方红线外」和「区域轮廓外」，圈内格照旧派单；这里补一道，
    #   按格心 + 格内 4 个内缩角点判 nofly 圈，任一点进圈即整格剔除。
    _nf = None
    _n_nf = 0
    try:
        import nofly_zone as _nfm
        _nf = _nfm
        if not _nf.zones(region):
            _nf = None
    except Exception as _e:
        print("[gap] 禁飞区表不可用（不做禁飞区剔除）：%s" % _e)
    cells = []
    for gy in range(n):
        for gx in range(n):
            blk = painted[gy * cg:(gy + 1) * cg, gx * cg:(gx + 1) * cg]
            r = float(blk.mean())
            if r >= thresh:                       # 涂抹够了，不算缺口
                continue
            wx = (gx + 0.5) * cg * CELL
            wy = (gy + 0.5) * cg * CELL
            if _nf is not None:                   # ★ 禁飞区优先：圈内/跨圈格直接丢
                _pts = ((wx, wy), (wx - _half, wy - _half), (wx + _half, wy - _half),
                        (wx - _half, wy + _half), (wx + _half, wy + _half))
                _hit = False
                for _p in _pts:
                    try:
                        if _nf.hit(_p, region=region, pad=0.0) is not None:
                            _hit = True
                            break
                    except Exception:
                        pass
                if _hit:
                    _n_nf += 1
                    continue
            if mb is not None:                    # ★ 官方红线优先：界外/贴线格直接丢
                ds = [mb.dist_at(wx, wy)]
                for _dx, _dy in ((-_half, -_half), (_half, -_half),
                                 (-_half, _half), (_half, _half)):
                    ds.append(mb.dist_at(wx + _dx, wy + _dy))
                ds = [d for d in ds if d is not None]
                if ds and min(ds) < red_margin:
                    _n_red += 1
                    continue
            if rm is not None and regs:
                poly = None
                for rg in regs:
                    if rm.point_in_poly((wx, wy), rg["outline"]):
                        poly = rg["outline"]
                        rname = rg["name"]
                        break
                if poly is None:                  # 区域外，永远飞不进去
                    continue
                try:
                    if rm.dist_to_edge((wx, wy), poly) < margin:
                        continue
                except Exception:
                    pass
                cells.append((wx, wy, r, rname))
            else:
                cells.append((wx, wy, r, "?"))
    if _n_red:
        print("[gap] 红线外剔除 %d 格（距官方红线 < %.0fm，飞过去必撞界放弃）"
              % (_n_red, red_margin))
    if _n_nf:
        print("[gap] 禁飞区剔除 %d 格（圈内/跨圈，那块地形飞不过去，不派单）" % _n_nf)
    return cells


# ---------------------------------------------------------------- 方案 A：巡回线
def tour_groups(doc, here=None):
    """巡回路线 → 执行层可跑的分段 [(锚点tp, cells)]。

    每段 = "从某个传送门（或当前位置）出发的连续格序列"。段内顺序**严格保持巡回线顺序**，
    不按"距传送点升序"重排——那正是旧分区口径，会把单向推进的线拆成来回穿插。
    分段本身只为复用既有护栏：F225（贴界/卡死记账）、F229（连续贴界即结束本段）、
    连续失锁 3 次即结束本段并换锚点，都按"段"作用。

    锚点 tp 的 kind 为 "here" 时表示"不从任何门传送，直接从当前位置起飞到首格"，
    对应老板口径里的"起点"。
    """
    out = []
    cur_tp, cur = None, []
    # 起点段锚点用"玩家实际位置"（start_pos），没有就退化到首格坐标
    hx, hy = (doc.get("start_pos") or doc.get("start") or [0.0, 0.0])[:2]

    def _flush():
        if not cur:
            return
        tp = cur_tp if cur_tp else ("__HERE__", float(hx), float(hy), "here")
        out.append((tp, list(cur)))

    for s in doc.get("stops") or []:
        if s.get("kind") == "tp":
            _flush()
            cur = []
            cur_tp = (s.get("name"), float(s["x"]), float(s["y"]),
                      s.get("tp_kind") or "teleport")
        else:
            cur.append((float(s["x"]), float(s["y"]),
                        float(s.get("paint") or 0.0), s.get("region") or "?", 0.0))
    _flush()
    return out


def partition(cells, tps, max_assign=2600.0):
    """旧口径（--route park）：未扫格 → 最近传送点。返回 [(tp, cells)]，按分区未扫格数从多到少。"""
    bucket = {t[0]: [] for t in tps}
    tinfo = {t[0]: t for t in tps}
    for (wx, wy, r, rname) in cells:
        best = None
        for (nm, tx, ty, kind) in tps:
            d = math.hypot(wx - tx, wy - ty)
            if best is None or d < best[0]:
                best = (d, nm)
        if best is None:
            continue
        if best[0] > max_assign:                  # 太远，谁都够不着，先不派
            bucket.setdefault("(无就近传送点)", []).append((wx, wy, r, rname, best[0]))
            continue
        bucket[best[1]].append((wx, wy, r, rname, best[0]))
    out = []
    for nm, lst in bucket.items():
        if not lst:
            continue
        lst.sort(key=lambda c: c[4])
        out.append((tinfo.get(nm), lst))
    out.sort(key=lambda x: -len(x[1]))
    return out


def fmt_plan(region, painted, meta, parts, cell_m):
    lines = []
    area_cell = (cell_m * cell_m) / 1e6
    lines.append("地图：%s（%s）　涂抹覆盖 %.2f%%　数据源 %s"
                 % (MAP_CN.get(region, region), region, meta.get("painted_pct", 0), meta.get("src")))
    tot = sum(len(p[1]) for p in parts)
    lines.append("未扫大格（%.0fm 格）：%d 个 ≈ %.1f km²，分 %d 个传送点辖区"
                 % (cell_m, tot, tot * area_cell, len(parts)))
    lines.append("")
    lines.append("%-3s %-22s %6s %8s %9s %s" % ("#", "传送点", "未扫格", "估算km²", "最远(m)", "子区域分布"))
    for i, (tp, lst) in enumerate(parts, 1):
        nm = tp[0] if tp else "(无就近传送点)"
        far = max(c[4] for c in lst)
        sub = {}
        for c in lst:
            sub[c[3]] = sub.get(c[3], 0) + 1
        sub_s = "、".join("%s%d" % (k, v) for k, v in sorted(sub.items(), key=lambda kv: -kv[1]))
        lines.append("%-3d %-22s %6d %8.1f %9.0f %s"
                     % (i, nm, len(lst), len(lst) * area_cell, far, sub_s))
    return "\n".join(lines)


# ---------------------------------------------------------------- 执行层
def wait_fix(timeout=45.0, target=None):
    """传送后等 AP 真正在新的落点上稳住。

    只等 fix=True 不够：传送前 fix 本来也是 True，会立刻返回，结果拿旧位置去飞，
    实测出现「转场 0/512m 超时」然后连续定位丢失。这里要求连续两次位置自洽
    （差 < 40m），且（可选）离传入的目标落点 < 400m。
    """
    t0 = time.time()
    last, sames = None, 0
    st = ap_state()
    while time.time() - t0 < timeout:
        st = ap_state()
        if st.get("fix") and st.get("state") == "已定位" and "x" in st:
            cur = (st["x"], st["y"])
            if last is not None and math.hypot(cur[0] - last[0], cur[1] - last[1]) < 40:
                sames += 1
            else:
                sames = 0
            last = cur
            if sames >= 1 and (target is None or
                               math.hypot(cur[0] - target[0], cur[1] - target[1]) < 400):
                return st
        time.sleep(1.2)
    return st


def region_selfcheck(region, log=print):
    """F234（2026-12-10）：开扫前确认「游戏当前地图区域」就是 --region，防整轮空转。

    事故现场（19:11 fls 轮，日志 gap_run_fls_201051.log）：
      AP 未定位时 region 只能取命令行 --region；但角色其实还停在新芽山谷(xysg)。
      脚本拿 fls 底图去配准 → good≈450 却 inliers 全 0、s 退化成 0 → 15 个分区
      逐条「传送到 X 失败，跳过分区」→ 白烧一整轮限时（本轮 104 分钟）零产出。
    口径：先用目标区底图配一次（配不上再按 M 开图重试一次）；
         目标区失败就把其它已知区底图各配一次，命中别的区就报区名；
         全都配不上返回 ""（不阻断，交原流程，避免误伤地图没开/画面异常的情况）。
    返回："" = 校验通过或不阻断；非空 = 当前实际区域代号，调用方应拒绝开跑。
    """
    try:
        import mapsafe as MS
    except Exception as e:
        log("[区域自检] 跳过（mapsafe 不可用：%s）" % e)
        return ""
    ok = False
    try:
        ms_ok, _z = MS.ensure_map(region, "selfchk_boot_%s" % region)
        ok = bool(ms_ok)
    except Exception as e:
        log("[区域自检] 开图/配准异常：%s" % e)
    if ok:
        log("[区域自检] 目标区 %s 配准通过" % region)
        return ""
    for z in ("xysg", "fls", "xll"):
        if z == region:
            continue
        try:
            inl, _zz, _ = MS.sift(z, "selfchk_%s" % z)
        except Exception:
            continue
        if inl >= getattr(MS, "INL_OK", 100):
            log("[区域自检] 目标区 %s 配不上，但 %s 底图对上了 inliers=%d" % (region, z, inl))
            return z
    log("[区域自检] %s 配不上，其它区底图也没对上（可能地图没开 / 画面异常），按原流程继续"
        % region)
    return ""


def run_plan(region, parts, a):
    """执行作业线。

    parts 由调用方给：
      方案 A（--route tour，默认）：tour_groups(tour_doc) —— 一条巡回线切成的连续段，
                                   段内顺序 = 巡回顺序，锚点可能是"当前位置"（kind=here）。
      旧口径（--route park）：partition() —— 按最近传送点切的 Voronoi 辖区。
    两种都走同一套执行与护栏，区别只在"怎么到锚点"：here 段原地起飞，其余段传送到门。
    """
    import fly_sweep as F
    import fill_sweep as FS
    import tp_goto as TG
    try:
        import toast as _TO

        def _toast(t, sub=""):
            try:
                _TO.notify(t, sec=15, sub=sub)
            except Exception:
                pass
    except Exception:
        def _toast(t, sub=""):
            pass

    F.EGG_ENABLE = False                      # 铁律：补扫不捡蛋
    hwnd = F.find_hwnd()
    if not hwnd:
        F.log("找不到游戏窗口，退出")
        return
    # ★ F285（2026-12-15）：补扫进程必须全程绑定任务区域，禁止跨图混判。
    #   事故：fls 补扫时 load_regions() 取的是全量 9 个区域，而两张大地图坐标系
    #   完全重叠 → find_region() 先把 fls 坐标命中 xysg 区域 → Pilot.region 变成
    #   新芽山谷 → MAP 红线场用 xysg（日志「MAP红线判据就绪：xysg 场」）→ 飞行中
    #   撞界/绕行/停滞 → 覆盖率卡在 62~66% 上不去，脱困还会把角色传回第一张图。
    try:
        F.REGION_CODE = region          # 让 _cur_region() 不再兜底 xysg
    except Exception:
        pass
    # ★ F333（2026-12-18 老板「在哪个地区，任务区就是哪个地区」）：补扫同样要收口。
    #   UI 传下来的 --region 可能与真机不一致（F332：人在弗利斯、任务区 xysg），
    #   不收口就会按错误的图去点传送门，两图坐标空间重叠 → 门点不到、全程空转。
    try:
        _reg2, _chg2, _src2 = F._align_task_region("补扫起手")
        if _reg2 and _reg2 != region:
            region = _reg2
            F.REGION_CODE = region
    except Exception as _e:
        F.log("   \u26a0 F333 任务区收口异常（忽略，按 --region 继续）：%s" % _e)
    try:
        _regs = F.region_map.load_regions(
            group=F.region_map.REGION_GROUPS.get(region))
    except Exception as e:
        F.log("区域轮廓加载失败：%s" % e)
        _regs = None
    _tour = getattr(a, "route", "tour") == "tour"
    _toast("巡回补扫开始" if _tour else "分区补扫开始",
           "起点→终点沿巡回线扫未涂抹区域" if _tour else "按传送点辖区扫未涂抹区域")
    t0 = time.time()
    done = fail = 0
    # ★ F442（2026-12-25 老板「fls 才 71% 定时扫描就结束了，但我设置的是 76%」）：
    #   补扫要能自证"到底干了活没有"。真机 09:24 两轮补扫都是「试 0 帧」定位未就绪，
    #   30 格全部「定位丢失跳过」、成功 0 格就收工，但 UI 只看到进程正常退出 → 当成
    #   「已补扫 1 轮」把轮次白吃掉，最后按 71.6% 记缺口切图。现在把本次补扫的
    #   计划格数 / 成功 / 定位丢失格数落盘（temp/gap_result_<region>.json），UI 据此
    #   判断「补扫无效」，不消耗补扫轮次。
    _plan_total = 0
    _lost_cells = 0
    try:
        for idx, (tp, lst) in enumerate(parts, 1):
            if not tp:
                F.log("跳过「无就近传送点」辖区（%d 格）" % len(lst))
                continue
            if a.minutes and (time.time() - t0) / 60.0 >= a.minutes:
                F.log("到达时间上限 %.0f 分钟，收工" % a.minutes)
                break
            name = tp[0] if tp else ""
            _anchor = tp[3] if (tp and len(tp) > 3) else ""
            _tag = "段落" if _anchor == "here" else "分区"
            if _anchor == "here":
                # ★ 方案 A（2026-12-11）：起点段不传送，直接从老板当前位置起飞到首格。
                st_h = wait_fix(timeout=12.0)
                if not (st_h.get("fix") and st_h.get("state") == "已定位"):
                    F.log("  起点段要当前位置，但 AP 未定位（%s）→ 跳过本段 %d 格"
                          % (st_h.get("state"), len(lst)))
                    continue
                pos = F.Pos(st_h.get("x"), st_h.get("y"))
                F.log("==== %s %d/%d  起点(%.0f,%.0f) 起巡  未扫 %d 格 ===="
                      % (_tag, idx, len(parts), pos.x, pos.y, len(lst)))
            else:
                F.log("==== %s %d/%d  %s  未扫 %d 格 ====" % (_tag, idx, len(parts), name, len(lst)))
                pos = TG.goto(region, name, tries=3, tag="gap", log=lambda m: F.log("  " + str(m)))
                if pos is None:
                    F.log("  传送到 %s 失败，跳过本段" % name)
                    continue
            st = wait_fix(target=(pos.x, pos.y))
            if not (st.get("fix") and st.get("state") == "已定位"):
                F.log("  传送后 AP 未重新定位（%s），跳过本区" % st.get("state"))
                continue
            F.log("  落地 (%.0f,%.0f) → AP (%.0f,%.0f)"
                  % (pos.x, pos.y, st.get("x", 0), st.get("y", 0)))
            # 传送后重建 Pilot：旧实例里的航向/速度/边界缓存都是上一个点的，会带偏
            robj = None
            if _regs:
                try:
                    robj = F.region_map.find_region(st.get("x"), st.get("y"), region, _regs)
                except Exception:
                    robj = None
            p = F.Pilot(hwnd, robj)
            p.focus()
            painted, _ = load_paint(region, save_snapshot=False)
            todo = []
            for c in lst:
                gx, gy = int(c[0] // CELL), int(c[1] // CELL)
                blk = painted[max(0, gy - 8):gy + 8, max(0, gx - 8):gx + 8]
                if blk.size and blk.mean() >= a.thresh:      # 飞行中 AP 已涂抹，跳过
                    continue
                todo.append(c)
            F.log("  实际待扫 %d 格" % len(todo))
            _plan_total += len(todo)
            # ★ F442：补扫起手先确认定位就绪。真机 2026-12-25 09:24 两轮补扫都是
            #   「小地图要在已采集过的区域｜内置模板匹配：试 0 帧 / 中 0」——起手定位
            #   就没就绪，于是每格 pos_soft 全 None、连丢 3 格「连续失锁 → 结束本区」，
            #   30 格实际只试了 3 格就收工。现在起手先自救一次（成功就正常开扫），
            #   仍失败才把整区格数计入定位丢失，让上层判「本轮补扫无效」。
            if F.pos_soft(timeout=1.0, wait=6.0, tag="补扫起手取位") is None:
                F.log("  补扫起手定位未就绪 → 先做一次失锁自救再判")
                try:
                    F._recover_lost_pos()
                except Exception as _e0:
                    F.log("  自救异常：%s" % _e0)
                if F.pos_soft(timeout=1.0, wait=20.0, tag="补扫起手取位") is None:
                    _lost_cells += len(todo)
                    F.log("  补扫起手仍无法定位 → 本区 %d 格全部记定位丢失，跳过本区"
                          "（不计入「已补扫」证据，见 temp/gap_result_%s.json）"
                          % (len(todo), region))
                    continue
            # ★ F225（2026-12-10）：贴界不可达/卡死停滞的格已记账，本轮及后续轮次直接跳过，
            #   否则每次都要从传送点飞几千米过去、贴着地图红线绕圈，把 104 分钟限时耗空。
            _sk = load_skips(region)
            if _sk:
                _before = len(todo)
                todo = [c for c in todo if (int(c[0]), int(c[1])) not in _sk]
                if _before != len(todo):
                    F.log("  跳过台账已拦下 %d 格（records\\skip_%s.json，贴界/卡死不可达）"
                          % (_before - len(todo), region))
            lost = 0
            giveup = 0                       # ★ F229：本区连续贴界放弃计数
            for ci, c in enumerate(todo, 1):
                if a.minutes and (time.time() - t0) / 60.0 >= a.minutes:
                    F.log("到达时间上限 %.0f 分钟，收工" % a.minutes)
                    raise KeyboardInterrupt("time")
                painted, _ = load_paint(region, save_snapshot=False)
                gx, gy = int(c[0] // CELL), int(c[1] // CELL)
                if painted[max(0, gy - 8):gy + 8, max(0, gx - 8):gx + 8].mean() >= a.thresh:
                    continue
                cur = F.pos_soft(timeout=1.5, wait=6.0, tag="分区取位")
                if cur is None:
                    lost += 1
                    _lost_cells += 1
                    F.log("  定位丢失 %d/3 跳过本格" % lost)
                    if lost >= 3:
                        F.log("  连续失锁 → 结束本区，换下一个传送点")
                        break
                    continue
                lost = 0
                if cur.dist(F.Pos(c[0], c[1])) > 2600:
                    F.log("  目标 (%.0f,%.0f) 距 %.0fm 过远，跳过（等就近传送点辖区处理）"
                          % (c[0], c[1], cur.dist(F.Pos(c[0], c[1]))))
                    continue
                tgt = (0.0, c[2], c[0], c[1], 0, 1)
                try:
                    ok = FS.fill_cell(p, painted, tgt, leg=a.leg, lane=a.lane,
                                      legs=a.legs, mode=a.mode)
                except Exception as e:
                    F.log("  补扫异常：%s" % e)
                    ok = False
                if ok:
                    done += 1
                    lost = 0
                    giveup = 0               # ★ F229：本区成功一格 → 贴界连败计数归零
                else:
                    fail += 1
                    _why_fill = str(getattr(FS, "LAST_REASON", "") or "")
                    if _why_fill in ("贴界放弃", "卡死停滞"):
                        # F225：格子本身贴界不可达 / 卡死停滞 —— 不是定位丢了。
                        #   不算失锁、不触发 _recover_lost_pos 自救（每次白等 25s）、不断本区，
                        #   只记进跳过台账后直奔下一格。
                        add_skip(region, c[0], c[1], _why_fill)
                        giveup += 1
                        F.log("  本格放弃（%s）→ 记入跳过台账，继续下一格（累计成功 %d / 失败 %d，"
                              "本区贴界连败 %d/%d）"
                              % (_why_fill, done, fail, giveup, _BOUND_GIVEUP_MAX))
                        if giveup >= _BOUND_GIVEUP_MAX:
                            # ★ F229：本区已连续 N 格贴界不可达 → 剩余格一次性记账并结束本区，
                            #   别再逐格白飞（真机实测每格白烧 40~180s）。
                            _rest = todo[ci:]
                            for _c2 in _rest:
                                add_skip(region, _c2[0], _c2[1], "贴界放弃")
                            F.log("  本区连续 %d 格贴界不可达（红线外/夹缝）→ 结束本区，"
                                  "剩余 %d 格一并记入跳过台账，换下一个传送点"
                                  % (giveup, len(_rest)))
                            break
                        continue
                    lost += 1
                    F.log("  本格失败（累计成功 %d / 失败 %d，连续失败 %d）" % (done, fail, lost))
                    # 2026-12-07 晚：原来失败不计入失锁，fill_cell 内部每格读不到定位就 False，
                    #   于是"连续失锁 3 次换传送点"永远不触发，整段时间全耗在同一区空转。
                    if lost >= 2:
                        F.log("  连续 %d 格失败 → 先做一次失锁自救，再续本区" % lost)
                        try:
                            F._recover_lost_pos()
                        except Exception as e:
                            F.log("  自救异常：%s" % e)
                        st2 = wait_fix(timeout=25.0)
                        if st2.get("fix") and st2.get("state") == "已定位":
                            F.log("  自救后已重新定位 → 继续本区")
                            lost = 0
                            p = F.Pilot(hwnd, robj)      # 旧实例的航向/速度缓存已过期
                            p.focus()
                        else:
                            F.log("  自救后仍无法定位（%s）→ 结束本区，换下一个传送点"
                                  % st2.get("state"))
                            break
            painted, meta = load_paint(region, save_snapshot=False)
            F.log("  分区完成，当前涂抹 %.2f%%（累计成功 %d 格）"
                  % (meta.get("painted_pct", 0), done))
    except KeyboardInterrupt as e:
        F.log("停止：%s" % e)
    finally:
        F.release_all()
    painted, meta = load_paint(region, save_snapshot=False)
    F.log("==== %s结束：成功 %d 格 / 失败 %d 格，涂抹覆盖 %.2f%% ===="
          % ("巡回补扫" if _tour else "分区补扫", done, fail, meta.get("painted_pct", 0)))
    # ★ F442：补扫结果落盘（UI 的 _after_gate 读它判「本轮补扫是否真的干了活」）。
    _reason = "ok"
    if _plan_total > 0 and done == 0:
        _reason = "loc_not_ready" if _lost_cells >= _plan_total else "no_progress"
    _res = {"region": region, "ok": done, "fail": fail, "planned": _plan_total,
            "lost_cells": _lost_cells, "reason": _reason,
            "painted_pct": meta.get("painted_pct", 0),
            "ts": time.time(),
            "t": time.strftime("%Y-%m-%d %H:%M:%S")}
    try:
        _rd = os.path.join(HERE, "temp")
        os.makedirs(_rd, exist_ok=True)
        _rp = os.path.join(_rd, "gap_result_%s.json" % region)
        with open(_rp + ".tmp", "w", encoding="utf-8") as _fp2:
            json.dump(_res, _fp2, ensure_ascii=False, indent=1)
        os.replace(_rp + ".tmp", _rp)
    except Exception as _e:
        F.log("  补扫结果落盘失败：%s" % _e)
    if _reason != "ok":
        F.log("⚠ 本轮补扫无效：计划 %d 格、成功 %d 格、定位丢失 %d 格（reason=%s）"
              "→ 覆盖率不会因为这一轮变好，UI 不应消耗补扫轮次（F442）"
              % (_plan_total, done, _lost_cells, _reason))
    _toast("巡回补扫结束" if _tour else "分区补扫结束",
           "成功 %d 格，涂抹 %.1f%%" % (done, meta.get("painted_pct", 0)))


def _win_class(u32, hwnd):
    """只读：取窗口类名（控制台守卫做诊断用，取不到返回空串）。"""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(256)
        n = u32.GetClassNameW(hwnd, buf, 256)
        return buf.value if n else ""
    except Exception:                        # noqa: BLE001
        return ""


def console_guard():
    """★ 2026-12-10 黑窗修复 / ★ F357（2026-12-21 老板「黑窗变成蓝窗」）加固。

    Windows 语义（本机实测）：console 子进程（python.exe / powershell / tasklist / reg_sift.py）
    只有在**父进程持有控制台**时才继承控制台；父进程没有控制台时（pythonw、DETACHED 拉起），
    系统会给每个子进程新建一个**可见**控制台窗口 —— 这就是"跑 gap_sweep 时弹出好多黑窗口"
    的机器级成因（实测：无控制台父进程裸 spawn 子进程 → 子进程 GetConsoleWindow!=0 且
    IsWindowVisible=1）。

    本函数保证本进程**始终持有一个隐藏的控制台**：没有就 AllocConsole 一个再藏起来。
    **已经有控制台则一律不动** —— 那说明老板是在自己的终端里手动跑，把人家窗口藏了就是副作用。
    此后所有子进程只继承这份（隐藏的）控制台，不会新开任何黑窗。

    F357 补充（2026-12-21 11:15 本机实测，证据见 output/F357_弹窗实证报告_20261221.md）：
      · AllocConsole() 在本机拿到的仍是 conhost 承载的 ConsoleWindowClass，
        ShowWindow(SW_HIDE) 能真正藏住（实测 visible: 1 → 0，6s/9s 后仍为 0）；
      · 但**万一**系统把新控制台委托给 Windows Terminal（HKCU 的 Console 下 Startup 两项
        指向 Terminal GUID 时确实可能发生），拿到的是 PseudoConsoleWindow 代理窗口，
        对它 ShowWindow 是**无效**的（终端窗口不归本进程管）—— 那就是老板说的"蓝窗"
        （CASCADIA_HOSTING_WINDOW_CLASS）。所以这里显式探测类名：不是真控制台就记一行
        告警，明说本函数没藏住、根治要靠各调用点的 CREATE_NO_WINDOW(0x08000000)，
        绝不假装已经解决。
    """
    if os.name != "nt":
        return
    try:
        import ctypes
        k32 = ctypes.windll.kernel32
        u32 = ctypes.windll.user32
        if k32.GetConsoleWindow():           # 已有控制台（老板自己开的终端）→ 不碰
            return
        if not k32.AllocConsole():
            return                           # 分配失败就别管，各调用点另有 CREATE_NO_WINDOW 兜底
        hwnd = k32.GetConsoleWindow()
        if not hwnd:
            return
        cls = _win_class(u32, hwnd)
        u32.ShowWindow(hwnd, 0)              # SW_HIDE
        if cls and "PseudoConsole" in cls:
            print("[warn] 本进程控制台由 Windows Terminal 代理（class=%s），"
                  "SW_HIDE 对终端窗口无效 —— 若看到蓝色终端窗口，"
                  "请在对应子进程调用上保留 CREATE_NO_WINDOW(0x08000000)。" % cls, flush=True)
        elif cls:
            print("[info] 控制台守卫：已隐藏本进程控制台（class=%s hwnd=0x%X）。"
                  % (cls, hwnd), flush=True)
    except Exception:                        # noqa: BLE001
        pass


def _parse_xy(s):
    """"x,y" / "x y" / "x，y" → (float, float)；非法返回 None。"""
    if not s:
        return None
    t = [x for x in str(s).replace("，", ",").replace("；", ",").replace(" ", ",").split(",")
         if x.strip()]
    if len(t) < 2:
        return None
    try:
        return (float(t[0]), float(t[1]))
    except (TypeError, ValueError):
        return None


def main():
    console_guard()
    # ── F236（2026-12-10 老板「F10 强制关闭没用，脚本还在运转」）────────────────
    #   本文件是独立进程（UI 的 _launch_next 直接 Popen 它），不继承 fly_sweep 的守护线程；
    #   旧口径只有 fly_sweep.py:main 启动 panic-watch，于是 gap 补扫/判闸门期间按 F10
    #   物理上没有任何监听者（外部审计断点 B1）。这里自己挂一份，失败只告警不阻断。
    try:
        # F237（2026-12-10 21:4x 巡检）：本文件顶层的 `import fly_sweep as F` 实际写在
        #   run_plan() 函数体内（局部作用域），main() 里取不到 F，F236 这段一直是
        #   NameError: name 'F' is not defined → 急停守护从未真正起来。此处补局部导入。
        import fly_sweep as F
        F.start_panic_watch()
    except Exception as _e:                  # noqa: BLE001
        print("[warn] F10 急停守护启动失败（不影响本次扫描）: %s" % _e, flush=True)
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", default=None, help="fls / xysg，默认跟 AP 当前图")
    ap.add_argument("--cell", type=float, default=256.0, help="未扫大格边长(m)")
    ap.add_argument("--thresh", type=float, default=0.15, help="格内涂抹率低于此值算未扫")
    ap.add_argument("--margin", type=float, default=150.0,
                    help="贴边多少米内不扫（红线绕行 110m、硬停 45m，故不能小于 140）")
    ap.add_argument("--max-assign", type=float, default=2600.0, help="单格离最近传送点超过此距离不派")
    # ── 方案 A（2026-12-11 老板："设计一个巡回路线，从起点到终点，传送门是中途站"）──
    ap.add_argument("--route", choices=["tour", "park"], default="tour",
                    help="tour=方案A固定巡回线（默认）；park=回退旧的按传送点分区")
    ap.add_argument("--start", default=None,
                    help="巡回起点 世界坐标 \"x,y\"，默认用 AP 当前位置")
    ap.add_argument("--end", default=None, help="巡回终点 世界坐标 \"x,y\"，默认路线末端")
    ap.add_argument("--transfer", type=float, default=1500.0,
                    help="相邻两站超过此距离就找传送门当换乘中途站（米）")
    ap.add_argument("--stretch", type=float, default=1.6,
                    help="换乘绕行容忍倍数：门的两跳里程 ≤ 直线×此值才插门")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--json", action="store_true", help="落盘分区任务表 marks/gap_plan_<region>.json")
    ap.add_argument("--run", action="store_true", help="按分区实际执行补扫")
    ap.add_argument("--minutes", type=float, default=0.0, help="执行时间上限（分钟），0 不限")
    ap.add_argument("--mode", choices=["low", "high"], default="low",
                    help="low=低空（能看见地面精灵）；high=高空快速只求覆盖率")
    ap.add_argument("--leg", type=float, default=None)
    ap.add_argument("--lane", type=float, default=None)
    ap.add_argument("--legs", type=int, default=None)
    a = ap.parse_args()
    if a.mode == "high":
        a.leg = 420.0 if a.leg is None else a.leg
        a.lane = 260.0 if a.lane is None else a.lane
        a.legs = 2 if a.legs is None else a.legs
    else:
        a.leg = 200.0 if a.leg is None else a.leg
        a.lane = 110.0 if a.lane is None else a.lane
        a.legs = 3 if a.legs is None else a.legs

    st = ap_state()
    region = a.region or st.get("region") or "fls"
    if st.get("_err"):
        print("[warn] AP 状态读不到：%s（按 %s 处理）" % (st["_err"], region))
    else:
        print("AP：%s(%s) 位置 (%s,%s) 状态 %s fix=%s"
              % (st.get("region_name"), region,
                 "%.0f" % st["x"] if st.get("x") is not None else "-",
                 "%.0f" % st["y"] if st.get("y") is not None else "-",
                 st.get("state"), st.get("fix")))

    painted, meta = load_paint(region)
    if st.get("x") is None:
        print("[warn] AP 当前未定位（%s），任务表仍按探索层生成，但着色/飞行会失败"
              % st.get("state"))
    cells = unswept_cells(painted, region, cell_m=a.cell, thresh=a.thresh, margin=a.margin)
    tps = teleports(region)
    print("传送点真值 %d 个：" % len(tps))
    for t in tps:
        print("   %-22s (%5.0f,%5.0f) %s" % (t[0], t[1], t[2], t[3]))

    tour_doc = None
    if a.route == "tour":
        # 方案 A：一条从小到大的单向巡回线，传送门只当换乘中途站。
        _sp = _parse_xy(a.start)
        # 只有 AP 当前就在这张图时，用它的位置当"起点"才有意义；
        # 人在别的图（UI 判闸门时常常如此）就用蛇形首格，免得拿异地坐标带偏整条线。
        if _sp is None and st.get("x") is not None and st.get("region") == region:
            _sp = (float(st["x"]), float(st["y"]))
        if _sp is None and st.get("x") is not None and st.get("region") != region:
            print("[warn] AP 当前在 %s，不是 --region %s → 起点改用路线首格"
                  % (st.get("region"), region))
        if _sp is None:
            print("[warn] 起点未知（AP 未定位且没给 --start）→ 蛇形首格当起点")
        _ep = _parse_xy(a.end)
        tour_doc = TR.plan(cells, tps, start=_sp, end=_ep, cell_m=a.cell,
                           transfer_m=a.transfer, region=region)
        if _sp is not None:
            tour_doc["start_pos"] = [round(_sp[0], 1), round(_sp[1], 1)]
        parts = tour_groups(tour_doc)
        print()
        print(TR.fmt(region, tour_doc, map_cn=MAP_CN.get(region, region)))
        _ts = tour_doc.get("stats") or {}
        print("\n巡回线共 %d 站（含换乘门 %d 个中途站）→ 切成 %d 个执行段，终点 %s"
              % (len(tour_doc.get("stops") or []), _ts.get("tps", 0), len(parts),
                 tuple(tour_doc.get("end") or ())))
    else:
        parts = partition(cells, tps, max_assign=a.max_assign)
        print()
        print(fmt_plan(region, painted, meta, parts, a.cell))

    if a.json:
        os.makedirs(MARKS, exist_ok=True)
        p = os.path.join(MARKS, "gap_plan_%s.json" % region)
        doc = {
            "generated": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "region": region, "map_cn": MAP_CN.get(region, region),
            "route": a.route,
            "cell_m": a.cell, "thresh": a.thresh, "margin": a.margin,
            "painted_pct": meta.get("painted_pct"), "src": meta.get("src"),
            "snapshot": meta.get("snapshot"),
            "degraded": bool(meta.get("degraded")), "why": meta.get("why"),
            "src_desc": meta.get("src_desc"),
            "parts": [{
                "teleport": tp[0] if tp else None,
                "xy": [round(tp[1], 1), round(tp[2], 1)] if tp else None,
                "kind": tp[3] if tp else None,
                "cells": [{"x": round(c[0], 1), "y": round(c[1], 1),
                           "paint": round(c[2], 3), "region": c[3],
                           "dist_tp": round(c[4], 1)} for c in lst],
            } for (tp, lst) in parts],
        }
        json.dump(doc, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("\n任务表：%s" % p)
        if tour_doc is not None:
            # 方案 A：另存完整巡回线（含换乘门中途站与每段里程），供 UI/复盘看线不看段
            pt = os.path.join(MARKS, "tour_%s.json" % region)
            json.dump(tour_doc, open(pt, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            print("巡回线：%s" % pt)

    # F221 P1 兜底：UI 闸门后的补扫命令不带 --minutes，默认 0 等于不限时；
    #   黄层正常时 fls 也有 500+ 未扫格，跑不完就一直卡着，后面几张图全排队。
    #   这里按待扫格数自动给上限（0.5 分钟/格，夹在 20~120 分钟），显式 --minutes 优先。
    if a.run and not a.minutes:
        _total = sum(len(lst) for _tp, lst in parts)
        a.minutes = max(20.0, min(120.0, _total * 0.5))
        print("[gap] 未指定 --minutes：待扫 %d 格，自动限时 %.0f 分钟%s"
              % (_total, a.minutes, "（黄层不可用，整图重扫）" if meta.get("degraded") else ""))

    if a.run:
        if not parts:
            print("[gap] 任务表为空：官方红线圈内已无可飞未扫格"
                  "（界外格按 F228 已剔除 / 该区已扫完），直接收尾")
        else:
            # F234：区域不符就别开跑，省掉整轮空转（事故见 region_selfcheck 注释）
            _mis = region_selfcheck(region, log=lambda m: print(m, flush=True))
            if _mis:
                print("[gap] 当前游戏地图是「%s」，与 --region「%s」不一致（F234）："
                      "本轮不空转，请先把角色切到「%s」再跑"
                      % (MAP_CN.get(_mis, _mis), MAP_CN.get(region, region),
                         MAP_CN.get(region, region)))
                return 2
        print()
        run_plan(region, parts, a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
