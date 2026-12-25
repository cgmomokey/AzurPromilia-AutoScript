# -*- coding: utf-8 -*-
"""缺口驱动补扫：读 APbetterMap 的 explored 覆盖网格，找出"未覆盖大格"，
按由近到远逐个飞过去做小蛇形补齐。与 fly_sweep 共用飞行/守卫/急停。

用法：
  python fill_sweep.py --dry-run            # 只列目标，不动人物
  python fill_sweep.py --rounds 5           # 补 5 个大格
  python fill_sweep.py --rounds 999 --minutes 180
"""
import os, sys, time, json, math, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
import cv2
import fly_sweep as F

AP = F.AP_BASE      # 统一走 fly_sweep._pick_ap_base()，不再写死 v1.7.3（机器上可能同时有 v1.7.3/v1.7.9）
COV_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cov")
GRID, SIZE = 512, 8192
CELL = SIZE // GRID          # 16 世界单位/格

# F225：fill_cell 最近一次返回 False 的原因标记（"" / "贴界放弃" / "卡死停滞"）。
#   上层要区分"定位真丢"与"格子本身不可达"，否则贴界失败的格会被当成失锁，
#   误触发 _recover_lost_pos 自救（每次白等 25s）甚至结束整区。
LAST_REASON = ""


def imread_u(p):
    return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_UNCHANGED)


def load_cov(region="xysg"):
    """取黄层覆盖。返回 (bool[512,512], uint8[512,512] 染色图)。

    F212（2026-12-10 老板授权自测发现）：2026-12-08 内置化后**没有任何脚本再写**
    `mapcore/data/explored/<region>.png`，本函数原来硬读那份 png，导致
    `tp_ring.py --all-tp`（传送分区扫荡）开工即 FileNotFoundError 崩溃、UI 里 tp 任务 100% 失败。
    现改为：
      1) 首选 `block_done._paint()` —— 与 UI 地图同一份实时黄层（explore_live + user.json，
         按 04:00 日界过滤），保证「闸门判定」和「扫荡依据」同源；
      2) 再退废弃 png（老环境/手工放图仍可用）；
      3) 都没有时**不再崩**，返回全空黄层：语义 = 这张图还没涂过黄 → 分区起点全都要扫，
         正好是首轮扫 fls 这种「没有实时黄层」图的正确行为。
    """
    try:
        import block_done as _bd
        cells, why = _bd._paint(_bd._norm_region(region))
        if cells is not None and cells.shape == (GRID, GRID):
            cells = np.asarray(cells, bool)
            return cells, (cells.astype(np.uint8) * 255)
        F.log("[cov] %s 无实时黄层（%s），退回 png 或按全空黄层处理" % (region, why))
    except Exception as e:
        F.log("[cov] 读实时黄层失败（%s: %s），退回 png" % (type(e).__name__, e))
    p = os.path.join(AP, "data", "explored", region + ".png")
    if os.path.isfile(p):
        img = imread_u(p)
        if img is not None:
            if img.ndim == 3:
                img = img[..., 0]
            return img > 100, img
    F.log("[cov] %s 既无实时黄层也无可读 png，按全空黄层继续（本轮会把该图分区点全扫一遍）" % region)
    return np.zeros((GRID, GRID), bool), np.zeros((GRID, GRID), np.uint8)


def big_cells(cov, cell_m=256, thresh=0.15):
    """把覆盖网格按 cell_m 米聚合成大格，返回 [(覆盖率, 中心世界坐标, 已覆盖格数, 总格数)]"""
    cg = max(1, int(round(cell_m / CELL)))      # 一个大格含多少探索格（256m -> 16 格）
    n = GRID // cg
    out = []
    for gy in range(n):
        for gx in range(n):
            blk = cov[gy * cg:(gy + 1) * cg, gx * cg:(gx + 1) * cg]
            r = float(blk.mean())
            if r >= thresh:
                continue
            wx = int((gx + 0.5) * cg * CELL)
            wy = int((gy + 0.5) * cg * CELL)
            out.append((r, wx, wy, int(blk.sum()), blk.size))
    return out


def edge_cells(cov, cell_m=256):
    """哪些大格"边上已有探索"——用于优先补已经到过附近的区域。"""
    cg = max(1, int(round(cell_m / CELL)))
    n = GRID // cg
    mask = np.zeros((n, n), bool)
    hit = np.zeros((n, n), bool)
    for gy in range(n):
        for gx in range(n):
            blk = cov[gy * cg:(gy + 1) * cg, gx * cg:(gx + 1) * cg]
            mask[gy, gx] = blk.any()
            hit[gy, gx] = blk.mean() > 0.02
    # 邻域有覆盖的空白格
    near = np.zeros((n, n), bool)
    src = hit.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            near |= np.roll(np.roll(src, dy, 0), dx, 1)
    return near


def cov_stats(cov):
    return 100.0 * cov.sum() / cov.size


def cov_stats_box(cov):
    """外接框内覆盖率：排除地图四周永远到不了的空白，更贴近"已探索区域填满程度"。"""
    ys, xs = np.where(cov)
    if len(xs) == 0:
        return 0.0
    sub = cov[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    return 100.0 * sub.sum() / sub.size


def pick_chain(cur, cov, pack=6, cell_m=256, max_hop=900.0, near_only=True, p=None):
    """生成一条"就近串行"补扫链：从当前位置贪心取最近的未覆盖大格，
    相邻两格间距不超过 max_hop，避免每格都长距离往返转场。"""
    tg, _ = pick_targets(cur, cov, keep=600, cell_m=cell_m, near_only=near_only, p=p)
    chain, pool = [], list(tg)
    pos = F.Pos(cur.x, cur.y)
    while pool and len(chain) < pack:
        pool.sort(key=lambda t: math.hypot(t[2] - pos.x, t[3] - pos.y))
        pick = None
        for t in pool:
            d = math.hypot(t[2] - pos.x, t[3] - pos.y)
            if not chain or d <= max_hop:
                pick = t
                break
        if pick is None:
            break
        chain.append(pick)
        pool.remove(pick)
        pos = F.Pos(pick[2], pick[3])
    return chain


def pick_targets(cur, cov, keep=8, cell_m=256, near_only=True, p=None, margin=60.0):
    cand = big_cells(cov, cell_m=cell_m)
    near = edge_cells(cov, cell_m=cell_m)
    cg = max(1, int(round(cell_m / CELL)))
    n = GRID // cg
    scored = []
    for (r, wx, wy, got, tot) in cand:
        gx = min(n - 1, max(0, int(wx / (cg * CELL))))
        gy = min(n - 1, max(0, int(wy / (cg * CELL))))
        if near_only and not near[gy, gx]:
            continue
        # 区域外 / 贴边的格永远飞不进去：直接剔除，否则会整轮空转贴边
        if p is not None:
            try:
                if getattr(p, "poly", None) and p.edge_dist(F.Pos(wx, wy)) < margin:
                    continue
            except Exception:
                pass
        # ★ F239（2026-12-11 老板）：禁飞区（不可飞地形，如 xysg 中心蓝色漩涡）里的格不派单。
        #   派下去必然「低空受阻 0.0 m/s → 抬升 → 停滞 → 自救」，整轮白飞还容易把人陷在里面。
        #   用圈心距判（pad=margin 留一点余量），与 NOFLY 数据同源，圈内格跳过不记账。
        try:
            if F.NOFLY_ENABLE and F.in_nofly_zone(F.Pos(wx, wy), pad=margin):
                continue
        except Exception:
            pass
        d = math.hypot(wx - cur.x, wy - cur.y)
        scored.append((d, r, wx, wy, got, tot))
    scored.sort()
    return scored[:keep], cand


def _corridor_region():
    """当前任务区 code（供 corridor 选距离场）；取不到返回 None（corridor 内部退 fls 场）。"""
    try:
        return F._cur_region()
    except Exception:
        return None


def _corridor_plan(cur, goal):
    """F379：包一层 corridor.plan，任何异常都降级成「不绕行」。"""
    try:
        import corridor as _C
        return _C.plan((cur.x, cur.y), (goal.x, goal.y), region=_corridor_region())
    except Exception as _e:
        F.log("  走廊规划异常（降级直飞）：%s" % _e)
        return None


def _fly_corridor(p, cur, wps, low_scan, arrive=25.0):
    """按净空航点接力飞。返回 (是否走完, 最后坐标)；任一航点推不动即整体失败。"""
    total = len(wps)
    for i, wp in enumerate(wps):
        tgt = F.Pos(wp[0], wp[1])
        done = False
        for _k in range(6):
            F.check_mark()
            cur = F.pos_soft(timeout=1.5, wait=5.0, tag="走廊中继") or cur
            if cur is None:
                F.log("    走廊 %d/%d 取位丢失" % (i + 1, total))
                return False, None
            d = cur.dist(tgt)
            if d <= arrive:
                F.log("    走廊 %d/%d 到位 (%.0f,%.0f) 距 %.0fm" % (i + 1, total, wp[0], wp[1], d))
                done = True
                break
            deg = F.bearing(cur, tgt)
            seg = min(d, float(getattr(F, "SEG_MAX_M", 450.0)))
            tt = F.Pos(cur.x + seg * math.cos(math.radians(deg)),
                       cur.y - seg * math.sin(math.radians(deg)))
            ok, got_m, why = p.advance(seg, tt, deg=deg, low=(low_scan and seg < 160))
            F.log("    走廊 %d/%d 段%.0fm 得%.0fm 剩%.0fm %s"
                  % (i + 1, total, seg, got_m, d, why))
            if max(0.0, float(got_m or 0.0)) < 3.0:
                return False, cur
        if not done:
            return False, cur
    return True, cur


def fill_cell(p, cov, tgt, leg=200.0, lane=110.0, legs=3, mode="low"):
    """在目标大格内做小范围蛇形。返回是否成功。

    mode="low"  低空扫描（默认）：贴地飞，地面精灵可见，边走边观察
    mode="high" 高空快速全图扫描：全程高飞只求覆盖，不追精灵、不受贴地摩擦限制
    """
    global LAST_REASON
    LAST_REASON = ""
    d, r, wx, wy, got, tot = tgt
    cur = F.pos_soft(timeout=2.5, tag="补扫取位")
    if cur is None:
        F.log("  定位丢失（等待+自救后仍无坐标），跳过")
        return False
    low_scan = (mode == "low")
    if not low_scan:
        F.refresh_ui("高空补扫前", force=True)   # 快速模式跑得急，先保证 UI 数据是新的
    deg = F.bearing(cur, F.Pos(wx, wy))
    dist = cur.dist(F.Pos(wx, wy))
    F.log("→ 目标 (%d,%d) 覆盖率 %.0f%% 距 %.0fm 方位 %.0f° 模式 %s"
          % (wx, wy, r * 100, dist, deg, mode))
    if dist > 30:
        p.align(deg, tol=12, rounds=3)
        cur = F.pos_soft(timeout=2.0, tag="转场取位") or cur
        # ★ F379（2026-12-22 老板「花林幽境和祭坛两边大空洞能不能飞到」）：
        #   病根：目标洞常压在红线警戒带外侧的内凹湾里，直线转场必然穿 WARN(110m) 带，
        #   advance 撞界→沿边滑行挪开→下一段又朝目标直线飞回去，反复空转，最后记「贴界放弃」。
        #   不是地图没路，是路线一直是直线。这里先按红线距离场求一条 >=80m 净空的走廊，
        #   按航点接力飞过去；走廊规划失败/飞行受阻一律降级回原来的直飞逻辑，不动 F224/F225。
        if dist > 30 and cur is not None:
            _cp = _corridor_plan(cur, F.Pos(wx, wy))
            if _cp and _cp.get("ok") and not _cp.get("direct") and _cp.get("waypoints"):
                F.log("  ✦ F379 净空走廊：直线最小净空 %.0fm < %.0fm，改走 %d 个航点"
                      "（折线 %.0fm / 直线 %.0fm，各段净空 %s）"
                      % (_cp.get("min_clear", 0), _cp.get("clear_m", 80.0), len(_cp["waypoints"]),
                         _cp.get("len_m", 0), _cp.get("straight_m", 0),
                         ",".join("%.0f" % v for v in _cp.get("legs", []))))
                _cok, _cpos = _fly_corridor(p, cur, _cp["waypoints"], low_scan)
                if _cok and _cpos is not None:
                    cur = _cpos
                    dist = cur.dist(F.Pos(wx, wy))
                    F.log("  ✦ 走廊走完，距目标 %.0fm，转回直线收尾" % dist)
                else:
                    LAST_REASON = "走廊受阻"
                    F.log("  ✖ 走廊受阻，放弃本格（不再沿边滑行硬顶边界）")
                    return False
            elif _cp and _cp.get("ok") and _cp.get("direct"):
                F.log("  F379 直线净空 %.0fm 已够，不绕行" % _cp.get("min_clear", 0))
        # 2026-12-07 晚：长转场拆中继。一次性推 800~2000m 期间 AP 只能"宽范围搜索"，
        #   实测转场越大越容易整段失锁（日志 AP 暂盲 → 航向测不出 → 0m 超时）。
        #   拆成 ≤SEG_MAX_M 的段、段间停 0.4s 静止读一次，静止帧匹配成功率明显高于运动中。
        remain = dist
        # ★ F224（2026-12-10 老板，P0 真机）：转场段零位移死循环。
        #   现场日志 temp\gap_run_xysg_1450.log 从 14:55 起每 ~4s 重复一行
        #   「转场 段4m 得0m 剩4m 到位」，坐标冻结 (6656,4066)、score 0.60~0.62、距红线 19m → 永不退出。
        #   病根：Pilot.advance() 的到位判据是 `gone >= meters - ARRIVE_EPS`（ARRIVE_EPS=12m，见
        #   fly_sweep.py 常量），所以**段长 ≤12m 时必然判「到位」**；而此时实测 gone 只有 0m
        #   （贴界撞墙推不动 / 定位帧冻结不更新，tt 就在原地）→ remain 一点不减 → 原逻辑只拦
        #   "卡死" 这一个关键词，于是无限重发同一段 4m，W 键原地按着、人不动、日志刷屏。
        #   修法两级（不破坏 advance() 自带 "卡死" 判定）：
        #     ① 剩余 ≤ ARRIVE_EPS 直接按到位收尾——这种段本来就在到位容差里，没有任何推进意义；
        #     ② 连续 STALL_MAX 段实测位移 <1m 且 advance 未自报「卡死」→ 判"卡死式停滞"，
        #        打印连续次数 / 实测位移 / 当前坐标后 return False，交上层换目标或自救/传送脱困；
        #     ③ 只要有 >=1m 正常位移就立刻清零停滞计数，不误伤真在飞的长转场。
        _ARRIVE_EPS = float(getattr(F, "ARRIVE_EPS", 12.0))
        STALL_MAX = 3                # 连续零位移段数上限（3 段 × ~4s ≈ 12s 就能判定，不再拖死）
        _stall_n = 0
        # ★ F225（2026-12-10 老板，P1 真机）：贴界低效绕行，格子永远补不完。
        #   现场同一日志 15:24:37 起连续 6 段：
        #     「转场 段266m 得39m 剩266m 地图边界(沿边滑行142m，继续绕行)」
        #     「转场 段227m 得30m 剩227m 地图边界(沿边滑行102m，继续绕行)」
        #     「转场 段197m 得23m 剩197m …」「段173m 得2m …」「段171m 得40m …」「段132m 得60m …」
        #   每段都被红线守卫收手 → advance 只走了 2~60m 就"到达边界"，then 沿边滑行挪开，
        #   下一段又朝目标方向飞回去继续撞界。段长递减说明 remain 几乎没减，时间全耗在绕圈上，
        #   而目标格压在地图边缘/界外，沿边绕行根本进不去。
        #   修法与 F224 互补（F224 管 <1m 的零位移，这里管 1m~50% 段的低效推进）：
        #     连续 BOUND_MAX 段"边界类受阻 且 实测 <段长 50%" → 判本格不可达，return False
        #     交上层换格；只要有 >=50% 段长的正常推进就清零计数，不误伤偶发贴界的长转场。
        BOUND_MAX = 4
        _bound_n = 0
        while remain > 1.0:
            if remain <= _ARRIVE_EPS:
                F.log("  转场 余%.0fm ≤ 到位容差%.0fm，按到位收尾（不再拆小段空推）"
                      % (remain, _ARRIVE_EPS))
                break
            seg = min(remain, float(getattr(F, "SEG_MAX_M", 450.0)))
            cur = F.pos_soft(timeout=1.5, wait=5.0, tag="转场中继") or cur
            if cur is not None:
                deg = F.bearing(cur, F.Pos(wx, wy))
            tt = F.Pos(cur.x + seg * math.cos(math.radians(deg)),
                       cur.y - seg * math.sin(math.radians(deg)))
            ok, got_m, why = p.advance(seg, tt, deg=deg, low=(low_scan and seg < 160))
            F.log("  转场 段%.0fm 得%.0fm 剩%.0fm %s" % (seg, got_m, remain, why))
            if "卡死" in why:
                # ★ F225 补记（2026-12-10，真机 15:51）：advance 内部沿边滑行/凸角回退/自救绕行
                #   全部推 0m 后会自带"卡死"返回，这条不走下面的通用分支。若此前已连续 2 段以上
                #   判过"贴界低效"，本质仍是格子压在地图边缘不可达，按贴界放弃记账（不是定位丢），
                #   否则上层会当失锁 lost+1、白等 25s 自救、甚至提前结束整个分区。
                if _bound_n >= 2:
                    LAST_REASON = "贴界放弃"
                    F.log("  ✖ 贴界受阻 %d 段后卡死（advance 自救也推不动）→ 判本格不可达（贴界放弃）"
                          % _bound_n)
                return False
            _moved = max(0.0, float(got_m or 0.0))
            if _moved < 1.0:
                _stall_n += 1
                F.log("  转场 无进展 %d/%d：段%.0fm 实测位移 %.1fm 当前坐标 (%s,%s) 剩%.0fm %s"
                      % (_stall_n, STALL_MAX, seg, _moved,
                         "%d" % cur.x if cur is not None else "?",
                         "%d" % cur.y if cur is not None else "?",
                         remain, why))
                if _stall_n >= STALL_MAX:
                    F.log("  ✖ 转场连续 %d 段零位移（贴界撞墙 / 定位帧冻结），判卡死式停滞 → "
                          "退出本航段，交上层换目标/自救/传送脱困" % _stall_n)
                    LAST_REASON = "卡死停滞"
                    return False
            else:
                _stall_n = 0
            # ★ F225：边界类受阻且推进不到半段 → 记贴界低效；连续 BOUND_MAX 段判本格不可达
            _why_s = str(why or "")
            _bound_hit = any(k in _why_s for k in ("地图边界", "红线贴界", "贴边界", "边界在前方"))
            if _bound_hit and _moved < seg * 0.5:
                _bound_n += 1
                F.log("  转场 贴界低效 %d/%d：段%.0fm 只走了 %.0fm（<50%%）坐标 (%s,%s) 剩%.0fm %s"
                      % (_bound_n, BOUND_MAX, seg, _moved,
                         "%d" % cur.x if cur is not None else "?",
                         "%d" % cur.y if cur is not None else "?",
                         remain, _why_s))
                if _bound_n >= BOUND_MAX:
                    F.log("  ✖ 转场连续 %d 段贴界受阻（目标压在地图边缘/界外，沿边绕行也进不去）"
                          " → 放弃本格，不硬顶边界，交上层换格" % _bound_n)
                    LAST_REASON = "贴界放弃"
                    return False
            elif _moved >= seg * 0.5:
                _bound_n = 0
            remain -= _moved
            if remain > 1.0:
                time.sleep(0.4)
    # 就地小蛇形
    axis = deg
    for i in range(legs):
        F.check_mark()
        cur = F.pos_soft(timeout=2.0, tag="蛇形取位")
        if cur is None:
            return False
        tgt2 = F.Pos(cur.x + leg * math.cos(math.radians(axis)),
                     cur.y - leg * math.sin(math.radians(axis)))
        _, got_m, why = p.advance(leg, tgt2, deg=axis, low=low_scan)
        F.log("  补扫 %d/%d %.0fm %s" % (i + 1, legs, got_m, why))
        if "卡死" in why:
            return False
        if i == legs - 1:
            break
        lane_deg = axis + 90.0
        cur = F.pos_soft(timeout=2.0, tag="换道取位")
        if cur is None:
            return False
        lt = F.Pos(cur.x + lane * math.cos(math.radians(lane_deg)),
                   cur.y - lane * math.sin(math.radians(lane_deg)))
        _, ld, lwhy = p.advance(lane, lt, deg=lane_deg, low=low_scan)
        F.log("  换道 %.0f° %.0fm %s" % (lane_deg, ld, lwhy))
        axis += 180.0
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["low", "high"], default="low",
                    help="low=低空扫描（贴地飞、精灵可见）；high=高空快速全图扫描（只求覆盖）")
    ap.add_argument("--rounds", type=int, default=5)
    ap.add_argument("--cell", type=float, default=None)
    ap.add_argument("--leg", type=float, default=None)
    ap.add_argument("--lane", type=float, default=None)
    ap.add_argument("--legs", type=int, default=None)
    ap.add_argument("--minutes", type=float, default=0.0)
    ap.add_argument("--target", type=float, default=None,
                    help="目标：外接框内覆盖率(%%)，达到即停")
    ap.add_argument("--pack", type=int, default=6, help="每批串行补几个就近大格（减少转场浪费）")
    ap.add_argument("--hop", type=float, default=900.0, help="串行批内相邻大格最大间距(m)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--region", default="xysg")
    a = ap.parse_args()

    # v10：两套扫描配置
    #   low  低空扫描：小步距贴地飞，抓地面精灵（默认，与原来一致）
    #   high 高空快速全图扫描：大步距全程高飞，只求覆盖效率，不追精灵
    if a.mode == "high":
        a.cell = 384.0 if a.cell is None else a.cell
        a.leg = 420.0 if a.leg is None else a.leg
        a.lane = 260.0 if a.lane is None else a.lane
        a.legs = 2 if a.legs is None else a.legs
        a.target = 60.0 if a.target is None else a.target
    else:
        a.cell = 256.0 if a.cell is None else a.cell
        a.leg = 200.0 if a.leg is None else a.leg
        a.lane = 110.0 if a.lane is None else a.lane
        a.legs = 3 if a.legs is None else a.legs
        a.target = 90.0 if a.target is None else a.target

    F.EGG_ENABLE = False          # 铁律：补扫不捡蛋

    cov, _ = load_cov(a.region)
    base = cov_stats(cov)
    box0 = cov_stats_box(cov)
    F.log("==== 缺口补扫 区域 %s 模式 %s 起始覆盖 全图 %.2f%% / 外接框 %.2f%% 目标 %.0f%% ===="
          % (a.region, "高空快速全图" if a.mode == "high" else "低空扫描", base, box0, a.target))

    if a.dry_run:
        cur = F.read_pos() or F.Pos(4096, 4096)
        tg, cand = pick_targets(cur, cov, keep=12, cell_m=a.cell)
        _hw = F.find_hwnd()
        _pp = None
        if _hw:
            try:
                # ★ F285：dry-run 走同一口径，只在本任务区域内判归属
                _rg = F.region_map.find_region(
                    cur.x, cur.y, a.region,
                    F.region_map.load_regions(
                        group=F.region_map.REGION_GROUPS.get(a.region)))
                _pp = F.Pilot(_hw, _rg)
            except Exception:
                _pp = None
        ch = pick_chain(cur, cov, pack=a.pack, cell_m=a.cell, max_hop=a.hop, p=_pp)
        F.log("当前 %r  未覆盖大格(%.0fm) %d 个" % (cur, a.cell, len(cand)))
        for t in tg:
            F.log("  目标 (%d,%d) 覆盖%.0f%% 距%.0fm" % (t[2], t[3], t[1] * 100, t[0]))
        F.log("串行批次（%d 格）：" % len(ch))
        for i, t in enumerate(ch, 1):
            F.log("  %d) (%d,%d) 距 %.0fm" % (i, t[2], t[3], t[0]))
        return

    hwnd = F.find_hwnd()
    if not hwnd:
        F.log("找不到游戏窗口，退出"); return
    # 加载区域轮廓：没有 poly 就分不清"区域外"，选点会一直指向飞不到的地方
    region = None
    try:
        # ★ F285（2026-12-15）：只装任务区域的轮廓，禁止跨图混判（坐标系重叠）。
        regions = F.region_map.load_regions(
            group=F.region_map.REGION_GROUPS.get(a.region))
        cur0 = F.read_pos()
        if cur0 is not None:
            # 按坐标判定当前所在区域（限定在本任务区域内），a.region 是区域码
            region = F.region_map.find_region(cur0.x, cur0.y, a.region, regions)
        if region:
            poly = region.get("outline") or []
            F.log("区域轮廓：%s  顶点 %d 个" % (region.get("name") or a.region, len(poly)))
    except Exception as e:
        F.log("区域轮廓加载失败（边界过滤失效）：%s" % e)
    p = F.Pilot(hwnd, region)
    p.focus()
    F.log("红线守卫：%s  急停 F10" % ("开" if F.MM_ENABLE else "关"))

    t0 = time.time()
    done = 0
    fail = 0
    skip = set()
    reached = False
    try:
        for rd in range(a.rounds):
            if a.minutes and (time.time() - t0) / 60.0 >= a.minutes:
                F.log("到达时间上限 %.0f 分钟，收工" % a.minutes); break
            cov, _ = load_cov(a.region)
            if cov_stats_box(cov) >= a.target:
                F.log("已达目标：外接框覆盖 %.2f%% >= %.0f%%，收工" % (cov_stats_box(cov), a.target))
                reached = True
                break
            cur = F.read_pos()
            if cur is None:
                F.log("定位丢失，等 3s"); time.sleep(3); continue
            # 一批就近缺口串行补扫，减少长距离往返转场
            chain = pick_chain(cur, cov, pack=a.pack, cell_m=a.cell, max_hop=a.hop, p=p)
            chain = [t for t in chain if (t[2] // 100, t[3] // 100) not in skip]
            if not chain:
                F.log("没有可补的邻接缺口了，停"); break
            F.log("---- 第 %d 批：%d 格  覆盖 全图 %.2f%% / 外接框 %.2f%% ----"
                  % (rd + 1, len(chain), cov_stats(cov), cov_stats_box(cov)))
            for tgt in chain:
                if a.minutes and (time.time() - t0) / 60.0 >= a.minutes:
                    F.log("到达时间上限 %.0f 分钟，收工" % a.minutes); break
                cov_i, _ = load_cov(a.region)
                if cov_stats_box(cov_i) >= a.target:
                    reached = True
                    break
                if not fill_cell(p, cov_i, tgt, leg=a.leg, lane=a.lane, legs=a.legs,
                                 mode=a.mode):
                    skip.add((tgt[2] // 100, tgt[3] // 100))
                    fail += 1
                    F.log("  本格失败，跳过大格，换下一个")
                    if fail >= 6 and done == 0:
                        F.log("连续失败过多且无进展，停（检查定位/红线守卫/卡山）")
                        raise KeyboardInterrupt("连续失败")
                    continue
                done += 1
                fail = 0
                cov2, _ = load_cov(a.region)
                F.log("   本格结束 全图 %.2f%% / 外接框 %.2f%%（累计 %d 格）"
                      % (cov_stats(cov2), cov_stats_box(cov2), done))
            if reached:
                break
    except KeyboardInterrupt as e:
        F.log("停止：%s" % e)
    finally:
        F.release_all()
    cov, _ = load_cov(a.region)
    F.log("==== 结束：完成 %d 个大格，外接框覆盖 %.2f%% → %.2f%%（全图 %.2f%% → %.2f%%）%s ===="
          % (done, box0, cov_stats_box(cov), base, cov_stats(cov), " 已达目标" if reached else ""))


if __name__ == "__main__":
    main()
