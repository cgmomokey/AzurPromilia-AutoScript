# -*- coding: utf-8 -*-
"""tp_goto.py —— A 方案：按「离目标传送点最近」而不是「离玩家最近」的可靠传送。

背景（2026-12-06 实测）：
    旧链路 TP.do_teleport() 依赖 temp/tp_history.jsonl 的「屏幕坐标→世界坐标」历史映射，
    而同一节点在不同开图时屏幕位置不同（tp_teleport.screen_world_map 注释已记录），
    于是经常点到空白处 → 弹出「标记点」面板 → 永远等不到传送按钮。

本模块改用「真值坐标 + SIFT 刚体变换」定位，链路：
    ensure_map(默认档) → see() 取全部真值点在屏幕上的预测位置
    → bring_in_view() 把目标拖进视口中心（拖不动就先缩小再拖）
    → tp_map.scan() 在当前画面用图标模板锚定真实图标（距预测 ≤ ANCHOR_PX 才采用）
    → 点击图标 → 轮询右下角传送按钮模板 → 点按钮 → 等落地 → 关图
锚定这一步是关键：预测点常有 5~15px 偏差，直接点会把点击送给空白地面。

对外只暴露 goto(zone, name)。
"""
import os
import time

import aa_ui
import fly_sweep as F
import mapsafe
import tp_map
import tp_ring6 as R6
import icon_blob as IB
import tp_teleport as TT
import zoom_work

ANCHOR_PX = 40.0       # 图标模板锚点与预测点的最大容许距离
# ★ F303（2026-12-16）亮块兜底的硬门禁。
#   瀑布湖实证（fly_sweep_20261216_144354.log）：真值投影偏 188.7px，_refix 二次更正不成立，
#   亮块兜底在预测点 17.4px 处点了一下 (900,700) —— 那里是「可打标记的空地」，
#   点开弹的是「标记点」面板（地点名空、无传送按钮），白耗一轮；第二轮又「拖不进视野」。
#   结论：锚点 far 且偏差 > BLOB_MAX_OFF 时，亮块必须有同组图标支撑才允许点，否则只拖图重扫。
BLOB_MAX_OFF = 80.0    # far 状态下允许用亮块兜底的最大锚点偏差
BLOB_ICON_TOL = 16.0   # 亮块与同组图标中心的最大距离（判定「这块亮的是图标不是空地」）
# ★ F305（2026-12-16）幻兽/BOSS「特效图标」盲点通道。
#   阿玛尔蒂亚实测（15:48 标定）：真值投影 (806,468) 与地图上图标中心误差 ≤1px（视觉确认，
#   标签「Lv.96 幻域兽·阿玛尔蒂亚」就在正下方），但该图标是蓝白半透明龙形特效 ——
#   IB.blobs() 的亮块检测抓不到（最近亮块 93.7px），tp_map 模板池里也没有这类图标模板，
#   于是 F244 v50 的「必须有图标/亮块支撑才允许面板点名」把坐标完全正确的点判成盲点空地，
#   3 轮全在拖图重扫，337s/62.8s 两次实测全失败。
#   改法：坐标由 SIFT 配准（inliers）盖章，图标识别不覆盖该类特效时允许「盲点投影点」，
#   再由点开后的面板名称校验兜底；同一点名一生最多盲点 BOSS_BLIND_MAX 次，防止真空耗。
BOSS_BLIND_MAX = 2     # 单次 goto 内同一点名允许的无支撑盲点次数
BOSS_BLIND_INL = 150   # 允许盲点的最低配准 inliers（低于此说明画面/配准不可信）
BTN_POLL = 8           # 传送按钮轮询次数
BTN_GAP = 0.45         # 每次间隔
# v29（2026-12-07 老板质疑「之前传送没问题，为什么又修出问题」后的复检结论）：
#   旧链路 TP.do_teleport 开图后**会主动下滚缩档**（ZOOM_RANK_DEFAULT-3 = 第 8 档）再扫图；
#   新链路 tp_goto 走 mapsafe.ensure_map，停在默认第 11 档。实测默认档整幅画面根本没
#   画出 t5 传送点图标（最高分 0.538 < tp_map.SCORE_MIN 0.62），视野又窄，远目标还会
#   落到屏幕外 —— 这才是「以前能传、现在传不了」的真因，不是 v28 的 40px 门禁。
#   这里把缩档搬回来：目标 s≈1.046（06:09 融冬湖就是这一档成功的）。
# v30（2026-12-07 06:59 一体化验证后修正）：
#   v29 用 reset_to_rank(默认-2 = 第9档) 当"下压 2 格"，实测 s=1.264，画面依旧一个 t5 都
#   没画出来，和默认档同样失败；而 06:09 成功那次是 wheel_slow(2, up=False) × 2 → s=1.046。
#   说明档号与 s 不是线性对应，可判据只有 s 本身。改成闭环：量 s，不在区间就按方向滚，
#   最多 4 次。缩档成功后视野也变宽，远处目标更容易一次拖进视口。
# v34（2026-12-07 10:05 老板确认改动）：作废 v31/v32 的 S_MIN=0.92 / S_MAX=1.12 区间口径。
#   工作档 s=1.15516 天生在 [0.92,1.12] 之外 → _fit_zoom 每轮都把视野往外滚，同时
#   tp_ring6 的旧 S_MIN=1.20 又把视野往里推，两边互相抵消，谁也不收敛、谁也不停。
#   现在尺度口径只有一处：zoom_work（绝对第 8 档 / s=1.15516，默认档下滚 3 格）。
S_MAX = None           # 作废：不再用区间判判据，保留变量名防旧脚本引用报错
S_MIN = None           # 作废：同上；判据统一用 zoom_work.at_work()
FIT_TRIES = 3          # 回工作档的复测轮数上限（真正的闭环在 zoom_work.to_work）
ZOOM_STEPS = (2, 3, 4)  # 作废（按档号硬压 v30 已废止），保留名字防旧引用报错


def _fit_zoom(hwnd, zone, tag, say):
    """把 M 图视口滚到工作档（绝对第 8 档 / s=1.15516），返回最终 s（失败 None）。

    函数名保留给旧调用点与台账锚点，实际实现全部落到 zoom_work.to_work()：
    量 s → 换算还差几格 → 滚 → 复测。禁止再在这里写「目标区间」，
    否则又会和 tp_ring6 各写一套、互相反驳。
    """
    return zoom_work.to_work(zone, tag, say=say)



def _tpl_names(zone):
    """tp_truth 里本图所有「可以点传送按钮」的点名。"""
    names = set()
    try:
        import json
        d = json.load(open(os.path.join(tp_map.HERE, "marks", "tp_truth.json"), encoding="utf-8"))
        m = d["maps"][zone]
        for t in m.get("teleports", []):
            if t.get("name"):
                names.add(t["name"])
        for t in m.get("boss_teleports", []):
            if t.get("name"):
                names.add(t["name"])
    except Exception:
        pass
    return names


def _is_boss(zone, name):
    """该名是否为 tp_truth 的 boss 传送点（不在 mapdata.teleports 名单，需单独纳入预测表）。"""
    return any(b["name"] == name for b in IB.boss_teleports(zone))


def _boss_panel(zone, name):
    """F244（2026-12-11）：该 BOSS 能不能走「面板点名通道」。

    名册 marks/tp_truth.json 的 boss_teleports 每个点都带两个真值字段：
      · panel_btn：详情面板上的按钮文案 —— "传送" = 点了能飞；金色强敌只有"追踪"；
      · status   ：该点核验状态 —— "ok" = 已人工核对。
    两个字段都过关才允许走面板通道（直接点真值投影点），否则退回图标锚定+模板扫描。
    返回 {"ok": bool, "panel_btn": str|None, "status": str|None, "level": .., "color": ..}
    """
    out = {"ok": False, "panel_btn": None, "status": None, "level": None, "color": None}
    try:
        for b in IB.boss_teleports(zone):
            if b.get("name") != name:
                continue
            pb = b.get("panel_btn") or "传送"
            st = b.get("status") or "ok"
            out.update({"panel_btn": pb, "status": st,
                        "level": b.get("level"), "color": b.get("color")})
            out["ok"] = (pb == "传送" and st == "ok")
            return out
    except Exception as e:
        out["err"] = str(e)
    return out


def _kind_group(zone, name):
    """真值表里这个点属于哪类图标：teleports→'t5'，boss_teleports→'boss'。"""
    try:
        import json
        d = json.load(open(os.path.join(tp_map.HERE, "marks", "tp_truth.json"), encoding="utf-8"))
        m = d["maps"][zone]
        for t in m.get("teleports", []):
            if t.get("name") == name:
                return "t5"
        for t in m.get("boss_teleports", []):
            if t.get("name") == name:
                return "boss"
    except Exception:
        pass
    return None


def _grp_ok(kind, want):
    """图标种类是否属于本次要点的组（_anchor 内 same_group 的同款判据，供 F249 二次更正复用）。

    F241 之后：普通点组 = t5 + node_*，BOSS 组 = boss_*。二次更正拿到的是一批裸候选，
    必须按同一个组过滤 —— 否则离修正点最近的可能是"另一种"图标，改了坐标反而点错点。
    """
    k = tp_map.resolve_kind(kind or "") if hasattr(tp_map, "resolve_kind") else (kind or "")
    if want == "t5":
        return k == "t5" or k.startswith("node")
    if want == "boss":
        return k.startswith("boss")
    return True


def _anchor(img, px, py, want=None):
    """用图标模板锚定真实图标中心。

    v28（2026-12-07 06:02 实测）：v27 及以前这里只取「离预测点最近的候选」，
    既不校验图标种类、也不用 ANCHOR_PX 做门禁。实测「融冬飞瀑·简易节点」
    预测点 (814,422) 附近没有 t5 图标，于是把 166.5px 外的 boss_e（F241 后改名 node_mufeng，
    实为普通传送点图标）当锚点，点下去落空 → 等不到传送按钮 → 白跑一轮。现在：
      1) 先按真值点的图标种类筛同组候选（t5 / boss_*）；
      2) 同组最近距离仍 > ANCHOR_PX 时**不点**，返回 'far:<kind>' 让上层重来，
         宁可多扫一轮也不把点击送给错误图标。
    返回 (x, y, kind, 距离)；kind 以 'far:' 开头表示不可用。
    """
    raw = tp_map.scan(img)
    # v30（2026-12-07 07:04 实测）：右下角 (861,873) 的「世界地图」按钮会被 t5 模板
    # 命成假传送点，害得「融冬飞瀑·简易节点」每轮都报 far:t5 399.9px。MAP_BOX 之外的
    # 命中一律是 UI 按钮，直接剔除，免得将来预测点靠近右下角时被误点开世界地图页面。
    bx0, by0, bx1, by1 = tp_map.MAP_BOX
    cand = [c for c in raw if bx0 <= c[1] <= bx1 and by0 <= c[2] <= by1]
    if len(cand) < len(raw):
        F.log("  [anchor] 剔除非地图区(UI)候选 %d 个" % (len(raw) - len(cand)))
    if not cand:
        return int(px), int(py), "none", 999.0

    def dist(c):
        return ((c[1] - px) ** 2 + (c[2] - py) ** 2) ** 0.5

    def same_group(c):
        # ★ F241（2026-12-11）模板改名后：普通点图标是 node_*（星脉/简易节点），
        #   BOSS 图标是 boss_*。旧名（boss_a/boss_d/boss_e 等）已按语义改掉，
        #   这里再经 tp_map.resolve_kind 归一一次，保证历史日志/外部配置里的旧名也能对上组。
        k = tp_map.resolve_kind(c[3] or "") if hasattr(tp_map, "resolve_kind") else (c[3] or "")
        if want == "t5":
            # 普通点组 = 通用 t5 模板 + 三张具名 node_* 模板
            return k == "t5" or k.startswith("node")
        if want == "boss":
            # BOSS 组 = 只剩真 BOSS 模板（node_* 已被 F241 剔出 boss 组，不再冒充）
            return k.startswith("boss")
        return True

    pool = [c for c in cand if same_group(c)]
    c1 = min(pool, key=dist) if pool else None
    c2 = min(cand, key=dist)
    # v32（2026-12-07 07:35 实测纠错）：v28~v31 强制「真值点是 teleport 就只认 t5 图标」，
    #   于是「融冬飞瀑·简易节点」被判 far:t5 永远拒点，还被误记成「地图上没画这个点」。
    #   实测该点图标是「蓝火焰+白底座」的简易节点款，t5 模板根本不匹配它（最高 0.489），
    #   而 boss_e（F241 后名 node_mufeng，同属普通点）在 (796,448) 给出 0.788、距真值预测点
    #   仅 5px —— 图标一直在，是判据错了。
    #   现在改成：先去同组找，同组都不在 ANCHOR_PX 内就允许任意种类，唯一硬门禁是
    #   位置距离 ≤ ANCHOR_PX（真值投影实测误差仅 5.9px，足够安全）。
    for c in (c1, c2):
        if c is None:
            continue
        d = dist(c)
        if d <= ANCHOR_PX:
            return int(c[1]), int(c[2]), c[3], d
    c = c2
    d = dist(c)
    return int(px), int(py), "far:%s" % (c[3],), d


def _blob_has_icon(pts, bb, want=None, tol=None):
    """F303：判断这块亮块「是不是图标本身」。

    瀑布湖失败的机械原因：far 状态下亮块兜底只看「离预测点多近」，不看「亮的是什么」，
    于是把空地高亮（可打标记的地皮）当成传送点图标点了。
    这里用当前帧已检出的图标中心做支撑校验：亮块旁 tol 内有同组图标 → 才算图标。
    返回 (ok, kind, dist)。
    """
    tol = BLOB_ICON_TOL if tol is None else tol
    if not pts or not bb:
        return False, None, None
    bx, by = float(bb["x"]), float(bb["y"])
    best, bd = None, 1e9
    for c in pts:
        try:
            d = ((float(c[1]) - bx) ** 2 + (float(c[2]) - by) ** 2) ** 0.5
        except Exception:
            continue
        if d < bd:
            bd, best = d, c
    if best is not None and bd <= tol and _grp_ok(best[3], want):
        return True, best[3], bd
    return False, (best[3] if best is not None else None), (bd if best is not None else None)


def _wait_btn(tag, tries=BTN_POLL):
    """点完图标后轮询传送按钮，返回 (ok, 按钮坐标)。"""
    for i in range(tries):
        time.sleep(BTN_GAP)
        p = os.path.join(tp_map.TMP, "%s_btn%d.jpg" % (tag, i))
        F._shot(p, client=True)
        img = tp_map.imread(p)
        if TT.is_teleport(img):
            r = TT.find_teleport_btn(img)
            return True, (int(r[2]), int(r[3]))
    return False, None


def _med(v):
    """中位数（纯 Python，不引 numpy）。空列表返回 0.0。"""
    if not v:
        return 0.0
    s = sorted(v)
    n = len(s)
    return float(s[n // 2]) if n % 2 else 0.5 * (float(s[n // 2 - 1]) + float(s[n // 2]))


FIX_R = 110.0     # 图标↔真值预测点 的最大配对距离（必须能容忍 10:58 那种 82px 整体漂移）
FIX_MIN = 3       # 至少要几对配对才允许求校正（少于 3 对纯属瞎猜）
FIX_MAX = 180.0   # 位移上限，超过说明不是"平移偏了"而是换了图/尺度错，不许改
FIX_MAD = 18.0    # 配对残差中位数上限，超过说明配对不干净（有错配/图标认错）


def _refix(shot, pts):
    """F249（2026-12-12）**二次视觉更正**：用当前帧实际检出的图标，反推投影的平移偏差。

    老板口径（2026-12-12）：「你最初是根据视觉图标确认位置然后换算定位的，那么，出错后
    能增加一次重新提取视觉图标的判定，再次更正的功能吗？」—— 本函数就是这一步。

    不再信 SIFT 的全局解，而是做一次**独立于配准**的对照：
        真值(px,py) --当前配准--> 预测屏幕点 p_i
        当前帧模板扫描 ------> 实际图标屏幕点 c_j
        最近邻一对一配对 ----> shift = median(c_j - p_i) 即这一帧的真实平移误差
    只有配对 ≥FIX_MIN 对、残差一致（MAD ≤ FIX_MAD）、位移合理（≤ FIX_MAX）才采用；
    否则返回 None —— 宁可不改，也不乱改。乱改比不改更危险（会把点击送去另一个点）。

    返回 {"dx","dy","n","mad","cands"} 或 None；cands 是本次扫描结果，供上层复用免二次扫描。
    """
    try:
        bx0, by0, bx1, by1 = tp_map.MAP_BOX
        raw = tp_map.scan(shot)
        # MAP_BOX 外的命中一律是 UI 按钮（v30 实测右下角"世界地图"会被 t5 模板命中）
        cands = [c for c in raw if bx0 <= c[1] <= bx1 and by0 <= c[2] <= by1]
        if not cands or not pts:
            return None
        grid = []
        for nm, (x, y) in pts.items():
            for ci, c in enumerate(cands):
                d = ((c[1] - x) ** 2 + (c[2] - y) ** 2) ** 0.5
                if d <= FIX_R:
                    grid.append((d, nm, ci))
        if len(grid) < FIX_MIN:
            return None
        grid.sort(key=lambda t: t[0])
        used_p, used_c, pairs = set(), set(), []
        for _d, nm, ci in grid:
            if nm in used_p or ci in used_c:
                continue          # 一对一：一个真值点配一个图标，一个图标也只配一个真值点
            used_p.add(nm)
            used_c.add(ci)
            x, y = pts[nm]
            pairs.append((float(cands[ci][1]) - x, float(cands[ci][2]) - y))
        if len(pairs) < FIX_MIN:
            return None
        dx = _med([p[0] for p in pairs])
        dy = _med([p[1] for p in pairs])
        mad = _med([((p[0] - dx) ** 2 + (p[1] - dy) ** 2) ** 0.5 for p in pairs])
        if (dx * dx + dy * dy) ** 0.5 > FIX_MAX or mad > FIX_MAD:
            return None
        return {"dx": dx, "dy": dy, "n": len(pairs), "mad": mad, "cands": cands}
    except Exception as e:
        F.log("  [refix] 二次更正计算异常：%r" % (e,))
        return None


class TpSent(object):
    """★ 2026-12-08 老板口径：**点到传送按钮就算传送成功**。

    传送按钮点下去，角色一定会被拉走；之后读不到坐标只是"落地那一帧定位还没恢复"
    （加载慢／面板遮挡／小地图刚回），不是"没传成"。旧写法这里返回 None，上层
    `if not r: continue` 就换下一个门重传 —— 实测表现就是"一直在传送却不飞"。

    本哨兵为真值（bool=True），但 fresh() 恒 False，任何"拿它判到达/判撞墙"的地方
    都会自己退开，不会拿它当真实坐标使。
    """

    sent = True
    x = None
    y = None
    heading = None
    region = None

    def fresh(self, *_a, **_k):
        return False

    def __bool__(self):
        return True

    def __repr__(self):
        return "<已传送·坐标待恢复>"


TP_SENT = TpSent()


def settle_after_fail(tag="tpfail", log=None, hwnd=None):
    """★F443（2026-12-25 老板口径「失败了才识图，是 M 大地图就按 M 退出」）：
    传送**失败出口**的界面收口 —— 与成功分支 727-733 完全同一口径。

    为什么必须收口：失败返回后上层大多会「就地扰动等定位」或「继续原地拉网」，
    一旦此时人还停在大地图/菜单里，后面所有 read_pos 恒 None、所有按键都打在地图上，
    表现就是「传送失败了，之后彻底不动」。而反过来「失败就无条件按 M」更是事故源 ——
    M 是地图开关（本文件 722-726 已记 2026-12-07 07:14 回归：落地图本来就是关的，
    一按把世界推进地图/菜单，AP 报「小地图不可见」的假故障）。所以只认界面再按键：

        scene == "bigmap" → tp_map.close_map(hwnd)   按 M 关图（自带前置复核：图已关则零按键）
        scene == "menu"   → aa_ui.to_world(...)      ESC 回世界
        scene == "world"  → 一个键都不按
        判不出/None/异常   → 只打一行日志，一个键都不按

    取帧一律走 aa_ui（内部 client=True 客户区帧），**禁止**改用 tp_map.map_open_now
    或其他全屏取帧入口 —— 1920 全屏帧与模板/判据尺度不符，识图会恒判不出。
    幂等：图已关时 close_map 前置复核直接返回 True，零按键；世界界面零按键。
    """
    say = log or (lambda s: F.log(s))
    try:
        _sc = (aa_ui.probe(tag="%s_sc" % tag, log=say) or {}).get("scene")
    except Exception as _e:
        say("  [收口] %s 认界面异常（不按键）%r" % (tag, _e))
        return None
    try:
        if _sc == "bigmap":
            tp_map.close_map(hwnd)
            time.sleep(0.6)
        elif _sc == "menu":
            aa_ui.to_world("%s_tw" % tag, tries=3, log=say)
    except Exception as _e:
        say("  [收口] %s 界面=%s 收口异常（不再按键）%r" % (tag, _sc, _e))
        return _sc
    say("  [收口] %s 失败出口界面=%s（world/判不出则一个键都不按）" % (tag, _sc))
    return _sc


def goto(zone, name, tries=3, tag="goto", log=None):
    """可靠传送到 zone 图里名为 name 的真值节点。

    返回：落地 Pos（最好）／TP_SENT 哨兵（已点到传送按钮，坐标还没恢复）／None（没传成）。
    语义分离是 2026-12-08 老板点名改的：传送成功 ≠ 定位成功，后者不该倒推前者失败。
    """
    say = log or (lambda s: F.log(s))
    hwnd = F.find_hwnd()
    F.lock_window(hwnd)
    names = _tpl_names(zone)
    if name not in names:
        base = name.split("·")[0]
        hit = [n for n in names if n.split("·")[0] == base]
        if len(hit) == 1:
            say("  [goto] 「%s」按前缀归一为「%s」" % (name, hit[0]))
            name = hit[0]
    if name not in names:
        say("  [goto] 「%s」不在真值可传送名单" % name)
        return None
    is_boss = _is_boss(zone, name)
    boot_fail = 0
    deep_heal = 0
    _blind_n = 0      # F305：本次 goto 已用掉的无支撑盲点次数
    # ★ F273：改 while（原来是 for range(tries)），这样"清层自愈"可以动态再要一轮。
    att = -1
    while att + 1 < tries:
        att += 1
        F.activate(hwnd, 1.0)
        okm, _z = mapsafe.ensure_map(zone, "%s_%d_boot" % (tag, att))
        if not okm:
            # v29：ensure_map 返回 (bool, zone)，旧写法 `if not ensure_map(...)` 对元组
            # 恒为 False，开图失败会被当成成功继续往下走，白耗一轮还在世界界面配准。
            # F211（2026-12-10）：ensure_map 现在会先判图再决定按不按 M（图开着就不按），
            # 所以失败通常意味着"图开着但配准不过"。连续两次拿不到就交上层模板扫描，
            # 别再一轮一轮按 M（M 是开关，按多了就是把图关掉又打开）。
            boot_fail += 1
            say("  [goto] 第%d次开图失败（连续 %d 次）" % (att + 1, boot_fail))
            if boot_fail >= 2:
                # ★ F273（2026-12-13 老板「启动传统脱离，卡在 M 大地图，被我退出」）：
                #   连续两次拿不开图 = 界面层残留（大地图/面板没收干净，小地图看不见）。
                #   原来直接 return None 交上层，上层"停止换门"→ 脚本就停在残层里不动了。
                #   现在先认界面、退干净回到世界，再给一次开图机会；仍不行才放弃。
                if deep_heal < 1:
                    deep_heal += 1
                    say("  [goto] 连续两次开图失败 → F273 先清层回世界，再给一次机会")
                    try:
                        _w, _sc, _pr = aa_ui.to_world("%s_%d_dw" % (tag, att), tries=3, log=say)
                        say("  [goto] 清层结果 scene=%s" % _sc)
                    except Exception as _e:
                        say("  [goto] 清层异常 %r" % (_e,))
                    mapsafe.settle("%s_%d_dws" % (tag, att), min_wait=mapsafe.SETTLE_MIN, log=say)
                    boot_fail = 0
                    tries += 1          # ★ F273：清层后再要一轮开图机会
                    continue
                say("  [goto] 连续两次拿不到可用大地图 → 放弃本次传送，交上层兜底")
                return None
            continue
        boot_fail = 0
        # v34（2026-12-07 10:05 老板确认改动）：取消 v32 的「第 1 轮不动视野」。
        #   v32 之所以那么改，是因为当时的工作档被错记成 s=1.046（图标缩到认不出）。
        #   现在权威表写实：工作档是绝对第 8 档 s=1.15516，实测在同一档上简易节点、
        #   t5、boss 图标都清晰可锚。所以第 1 轮就先回工作档，别拿默认 s≈1.48278
        #   的窄视野去认图（窄视野 = 远处目标全在框外，白拖 10 轮）。
        _fit_zoom(hwnd, zone, "%s_%d_z" % (tag, att), say)
        st = R6.see(zone, "%s_%d_a" % (tag, att), with_boss=is_boss)
        if not st:
            say("  [goto] 第%d次配准失败" % (att + 1))
            continue
        if name not in st["pts"]:
            say("  [goto] 预测表里没有「%s」" % name)
            # ★F443：失败出口收口。此处人正站在**大地图**上（配准刚过就发现没这个门），
            #   不收图就走，上层「继续原地拉网」的每一个按键都会打在地图上。
            settle_after_fail("%s_nopt" % tag, log=say, hwnd=hwnd)
            return None
        rec = {"name": name, "step": att}
        st = R6.bring_in_view(zone, name, "%s_%d" % (tag, att), rec, tries=10, with_boss=is_boss)
        if not st:
            say("  [goto] 第%d次拖不进视野" % (att + 1))
            continue
        px, py = st["pts"][name]
        p = os.path.join(tp_map.TMP, "%s_%d_ready.jpg" % (tag, att))
        # F86：ready 这张图直接拿去跑图标模板，渐变期截图 = 模板分贴阈值 = 漏锚。
        mapsafe.settle("%s_ready%d" % (tag, att), min_wait=mapsafe.SETTLE_MIN_DRAG, log=say)
        F._shot(p, client=True)
        want = _kind_group(zone, name)
        _shot_img = tp_map.imread(p)
        tx, ty, kind, dd = _anchor(_shot_img, px, py, want)
        say("  [goto] 第%d次 目标屏(%d,%d) s=%.3f%s 锚点(%d,%d) kind=%s 偏差%.1fpx"
            % (att + 1, px, py, st["s"],
               "" if zoom_work.at_work(st["s"]) else "[非工作档!]",
               tx, ty, kind, dd))
        # ★ F249（2026-12-12）①：点击前的「二次视觉更正」。
        #   触发条件任一成立就走：
        #     a) 配准解自评不可信（mapsafe.trust 判 in_ratio/cover/med 不合格）——
        #        10:58 雷冠牦正是这种：inliers=253 够数，x 却偏了 82px；
        #     b) 图标锚定没命中（far:*）—— 就近没有同组图标，说明投影与真图标对不上。
        #   做法：拿当前帧**已经检出的图标**和真值投影做最近邻配对，反推这一帧的平移偏差，
        #   把投影点改到修正位置；再从同一批候选里挑离修正点最近的图标当落点。
        #   px/py 会被更新 —— 后面的面板点名顺位和 near_blob 都用修正后的点，
        #   这恰好补上 v50 卡住雷冠牦的缺口（拿一个偏 82px 的点去找亮块，当然找不到）。
        _q = (st or {}).get("q") or {}
        _far0 = isinstance(kind, str) and kind.startswith("far:")
        if _far0 or not _q.get("ok", True):
            _fix = _refix(_shot_img, st["pts"])
            if _fix:
                _nx, _ny = px + _fix["dx"], py + _fix["dy"]
                _best, _bd = None, 1e9
                for _c in _fix["cands"]:
                    # 必须同组：otherwise 最近的那个可能是另一种图标，改了坐标就点错点
                    if not _grp_ok(_c[3], want):
                        continue
                    _d2 = ((_c[1] - _nx) ** 2 + (_c[2] - _ny) ** 2) ** 0.5
                    if _d2 < _bd:
                        _bd, _best = _d2, _c
                say("  [goto] 第%d次 ★二次更正：图标配对 %d 对，平移(%+.1f,%+.1f) MAD %.1fpx，"
                    "投影(%d,%d)→(%d,%d)"
                    % (att + 1, _fix["n"], _fix["dx"], _fix["dy"], _fix["mad"],
                       px, py, int(_nx), int(_ny)))
                px, py = int(_nx), int(_ny)
                if _best is not None and _bd <= ANCHOR_PX:
                    tx, ty, kind, dd = int(_best[1]), int(_best[2]), _best[3], _bd
                    say("  [goto] 第%d次 更正后落点 %s(%d,%d) 距修正点 %.1fpx"
                        % (att + 1, kind, tx, ty, dd))
                else:
                    # 同组图标在 ANCHOR_PX 内仍没有 → 保持原锚定结论不动（原本 far 就还是 far），
                    # 只把修正后的投影点交给下面的亮块/面板顺位，绝不凭空造一个落点。
                    say("  [goto] 第%d次 修正点 %.0fpx 内无同组图标（最近 %s）→ 保留原锚定 %s"
                        % (att + 1, ANCHOR_PX,
                           "%.1fpx" % _bd if _bd < 1e9 else "无", kind))
            else:
                say("  [goto] 第%d次 二次更正不成立（图标配对不足/残差过大）→ 沿用原投影"
                    % (att + 1))
        # ★ F244（2026-12-11）BOSS 类传送：面板点名优先，图标锚定降为兜底。
        #   依据：tp_truth.boss_teleports 每个点都有 panel_btn（"传送"/"追踪"）与 status（"ok"）
        #   两个真值字段 —— "这个点能不能飞"是**名册已经确认过的事实**，不需要再让模板去猜。
        #   旧链路恰好相反：先让灰度模板判断"像不像 BOSS"，而模板池里混着 3 张普通点图标
        #   （F241 已净化），首测 run_tourA_xysg_1518.log L66 就是 far:boss_e 473.3px 误锚、
        #   L95 传送巨刺凶鸟失败。现在点击顺位固定为：
        #     ① 面板点名：真值投影点（名册坐标经当前配准换算，误差实测 5.9px）——
        #        只有 panel_btn=="传送" 且 status=="ok" 才进这一顺位；
        #     ② 图标锚定：_anchor 同组命中的图标中心（不再 far 就直接放弃）；
        #     ③ 亮块兜底：预测点 ANCHOR_PX 内的尺寸合理亮块。
        #   每一顺位点完都等一次「传送按钮」；等不到才降下一顺位，点空最多白跑一轮。
        clicks = []
        need_pan = None
        if is_boss:
            pb = _boss_panel(zone, name)
            bx0_, by0_, bx1_, by1_ = tp_map.MAP_BOX
            if pb.get("ok"):
                if bx0_ <= px <= bx1_ and by0_ <= py <= by1_:
                    # ★ v50（2026-12-12 雷冠牦实证）：面板点名点也必须「有图标/亮块支撑」才允许点。
                    #   雷冠牦真值 px=2671.71 py=416.34 极靠地图上缘，投影到 (882,221)，
                    #   附近同组图标偏差 167px、最近亮块 123.7px —— 等于盲点空地，
                    #   两轮都只换来「点图标后没有传送按钮」+ 136s 白耗。
                    okbp, dbp, bbp = IB.near_blob(_shot_img, px, py, r=ANCHOR_PX)
                    if okbp and bbp is not None:
                        clicks.append((int(px), int(py), "panel"))
                        say("  [goto] 第%d次 BOSS 面板点名通道：先点真值投影(%d,%d)"
                            "（panel_btn=%s status=%s Lv.%s %s）"
                            % (att + 1, int(px), int(py), pb.get("panel_btn"), pb.get("status"),
                               pb.get("level"), pb.get("color")))
                    elif (_blind_n < BOSS_BLIND_MAX
                          and int((st or {}).get("inl") or 0) >= BOSS_BLIND_INL):
                        # ★ F305：坐标由配准盖章但图标是特效类（亮块/模板都不覆盖）→ 允许盲点。
                        _blind_n += 1
                        clicks.append((int(px), int(py), "panel_blind"))
                        say("  [goto] 第%d次 BOSS 投影(%d,%d) 周围 %.0fpx 无亮块（最近 %s），"
                            "但配准 inliers=%d 已确认坐标 → 允许盲点第%d/%d次，"
                            "由面板名称校验兜底"
                            % (att + 1, int(px), int(py), ANCHOR_PX,
                               "%.1fpx" % dbp if dbp is not None else "无",
                               int((st or {}).get("inl") or 0), _blind_n, BOSS_BLIND_MAX))
                    else:
                        need_pan = (int(px), int(py))
                        say("  [goto] 第%d次 BOSS 投影(%d,%d) 周围 %.0fpx 无图标/亮块支撑"
                            "（最近 %s，inliers=%s，盲点已用 %d/%d）→ 不盲点，先把该点拖进视野中心"
                            % (att + 1, int(px), int(py), ANCHOR_PX,
                               "%.1fpx" % dbp if dbp is not None else "无",
                               (st or {}).get("inl"), _blind_n, BOSS_BLIND_MAX))
                else:
                    say("  [goto] 第%d次 BOSS 投影点(%d,%d) 落在地图区外 → 跳过面板点名顺位"
                        % (att + 1, int(px), int(py)))
            else:
                say("  [goto] 第%d次 名册不允许面板点名（panel_btn=%s status=%s）→ 退回图标锚定"
                    % (att + 1, pb.get("panel_btn"), pb.get("status")))
        _no_anchor = (kind == "none")
        far = isinstance(kind, str) and (kind.startswith("far:") or _no_anchor)
        if not far:
            clicks.append((tx, ty, "anchor:%s" % kind))
        elif _no_anchor:
            # ★ F335（2026-12-18）：_anchor 零候选时返回 kind="none"（偏差写死 999.0），
            #   px,py 只是纯投影、零图标支撑 —— 绝不能点。12-18 11:30 就是这条把
            #   (799,444) 那片空白沙地点下去，两轮 8 张 btn 全是空的。
            #   改判失败：不点，转拖图重扫（need_pan 由下面的 v50 通道消费）。
            say("  [goto] 第%d次 锚点识别为空 kind=none（偏差 %.1fpx，零图标支撑）"
                "→ 不点投影点，改拖图重扫" % (att + 1, dd))
            if need_pan is None:
                need_pan = (int(px), int(py))
        else:
            # v28：最近同组图标都超出 ANCHOR_PX，说明预测点这次偏了（拖动后预测未同步/尺度档差异）。
            # 不点空、也不点错图标（点错会弹详情面板，白耗一轮），先记日志，交给后面的亮块兜底。
            say("  [goto] 第%d次 最近同组图标 %s 偏差 %.1fpx > %.0fpx"
                % (att + 1, kind[4:], dd, ANCHOR_PX))
        okb, db, bb = IB.near_blob(_shot_img, px, py, r=ANCHOR_PX)
        # ★ F303（2026-12-16）亮块兜底必须「亮的是图标」，不能是空地高亮。
        #   瀑布湖实证：投影偏 188.7px → 亮块 (900,700) 距预测 17.4px 但那是可打标记的空地，
        #   点开弹「标记点」面板（地点名空、无传送按钮），白耗两轮。
        _blob_ok = bool(okb and bb is not None)
        if _blob_ok and far and dd > BLOB_MAX_OFF:
            _sup, _sk, _sd = _blob_has_icon((st or {}).get("pts") or [], bb, want)
            if not _sup:
                say("  [goto] 第%d次 亮块(%d,%d) 距预测%.1fpx，但 %.0fpx 内无同组图标支撑（最近 %s）"
                    "→ 判空地高亮，不盲点；锚点偏差 %.0fpx > %.0fpx，改为拖图重扫"
                    % (att + 1, int(bb["x"]), int(bb["y"]), db, BLOB_ICON_TOL,
                       ("%s %.1fpx" % (_sk, _sd)) if _sk else "无", dd, BLOB_MAX_OFF))
                _blob_ok = False
                if need_pan is None:
                    need_pan = (int(px), int(py))
            else:
                say("  [goto] 第%d次 亮块(%d,%d) 有同组图标支撑（%s 距 %.1fpx）→ 允许兜底点击"
                    % (att + 1, int(bb["x"]), int(bb["y"]), _sk, _sd))
        if _blob_ok:
            clicks.append((int(bb["x"]), int(bb["y"]), "blob"))
            if far:
                say("  [goto] 第%d次 亮块兜底 预测(%d,%d) → 亮块(%d,%d) 距%.1fpx"
                    % (att + 1, px, py, int(bb["x"]), int(bb["y"]), db))
        elif far:
            say("  [goto] 第%d次 预测点 %.0fpx 内无可用亮块（最近 %s），下一轮重扫"
                % (att + 1, ANCHOR_PX, "%.1fpx" % db if db is not None else "无"))
        if not clicks and need_pan is not None:
            # ★ v50：三点顺位全空但投影点在框内 → 说明该 BOSS 当前在视野外缘/被 UI 压住。
            #   把地图内容拖一段，让该点靠近地图中心后再重扫（真值不动，只动视口）。
            tx0, ty0 = need_pan
            try:
                cx_, cy_ = tp_map.map_center()
            except Exception:
                cx_, cy_ = (bx0_ + bx1_) // 2, (by0_ + by1_) // 2
            ddx, ddy = int(cx_ - tx0), int(cy_ - ty0)
            if abs(ddx) < 8 and abs(ddy) < 8:
                ddx, ddy = 0, 60
            say("  [goto] 第%d次 拖动地图 (%+d,%+d) 把「%s」拉向中心后重扫"
                % (att + 1, ddx, ddy, name))
            try:
                tp_map.pan(hwnd, ddx, ddy, wait=0.6)
            except Exception as e:
                say("  [goto] 第%d次 拖动失败：%s（本轮放弃）" % (att + 1, e))
            continue
        if not clicks:
            continue
        ok = False
        btn = None
        for _ci, (_cx, _cy, _src) in enumerate(clicks):
            if _ci:
                # 降顺位前必须先收掉上一顺位点出来的东西：点中图标会弹「地点详情」面板，
                # 面板盖在地图上，直接点下一顺位很可能点在面板上（历史上就是"一直传送却不飞"）。
                # 交给 aa_ui 认界面收一层：面板→ESC、大地图→M、世界→不动。
                _lay = aa_ui.escape_layer("%s_%d_pre%d" % (tag, att, _ci), log=say)
                say("  [goto] 第%d次 上一顺位（%s）没等到传送按钮，收面层=%s → 试 %s (%d,%d)"
                    % (att + 1, clicks[_ci - 1][2], _lay, _src, _cx, _cy))
            F.click_shot(_cx, _cy, hold=0.06, space="client")
            ok, btn = _wait_btn("%s_%d_%d" % (tag, att, _ci))
            if ok:
                say("  [goto] 第%d次 命中传送按钮（点击来源=%s）" % (att + 1, _src))
                break
        if not ok:
            say("  [goto] 第%d次 点图标后没有传送按钮 → 先做二次更正（重新提取图标判定，"
                "再更正一次定位），不成再清场重来" % (att + 1))
            # ★ F249（2026-12-12）②：点空之后的「重新提取视觉图标 → 再次更正」。
            #   老板口径就是这一条：视觉确认过就换算定位，出错要能再判一次、再修一次。
            #   为什么不在下一轮 att 里做：下一轮要重新开图 + 回工作档 + 重新配准，
            #   实测一次 40~60s（10:58 那次直接白耗 52s 才退出）。这里就地补一次成本低得多。
            #   前置：点空可能伴随弹面板/菜单 → 先认界面，只有确认站在大地图上才继续。
            _sc0 = (aa_ui.probe(tag="%s_%d_fsc0" % (tag, att), log=say) or {}).get("scene")
            if _sc0 != "bigmap":
                _lay0 = aa_ui.escape_layer("%s_%d_fcl0" % (tag, att), log=say)
                say("  [goto] 第%d次 二次更正前界面=%s，收面层=%s" % (att + 1, _sc0, _lay0))
                _sc1 = (aa_ui.probe(tag="%s_%d_fsc1" % (tag, att), log=say) or {}).get("scene")
                if _sc1 != "bigmap":
                    # ★ 注意 ensure_map 返回 (bool, zone) 元组，不能直接 `if not ensure_map(...)`
                    #   （v29 已记过这个坑：元组恒为真，失败会被当成成功继续往下走）
                    _okm2, _ = mapsafe.ensure_map(zone, "%s_%d_fmap" % (tag, att))
                    if not _okm2:
                        say("  [goto] 第%d次 二次更正前重新开图失败 → 下一轮" % (att + 1))
                        continue
            _st2 = R6.see(zone, "%s_%d_fix" % (tag, att), with_boss=is_boss,
                          settle=True, settle_min=mapsafe.SETTLE_MIN_DRAG, log=say)
            if not _st2 or name not in _st2["pts"]:
                say("  [goto] 第%d次 二次更正前配准失败 → 下一轮" % (att + 1))
            else:
                _p2 = os.path.join(tp_map.TMP, "%s_%d_fix.jpg" % (tag, att))
                mapsafe.settle("%s_fix%d" % (tag, att), min_wait=mapsafe.SETTLE_MIN_DRAG, log=say)
                F._shot(_p2, client=True)
                _img2 = tp_map.imread(_p2)
                _x2, _y2 = _st2["pts"][name]
                say("  [goto] 第%d次 二次更正帧 %s，投影(%d,%d)"
                    % (att + 1, mapsafe.trust_text(_st2.get("q")), int(_x2), int(_y2)))
                _fx2 = _refix(_img2, _st2["pts"])
                if _fx2:
                    _x2, _y2 = _x2 + _fx2["dx"], _y2 + _fx2["dy"]
                    say("  [goto] 第%d次 ★二次更正：图标配对 %d 对，平移(%+.1f,%+.1f) "
                        "MAD %.1fpx → 投影更正为(%d,%d)"
                        % (att + 1, _fx2["n"], _fx2["dx"], _fx2["dy"], _fx2["mad"],
                           int(_x2), int(_y2)))
                else:
                    say("  [goto] 第%d次 二次更正不成立（配对不足/残差过大）→ 直接用新帧投影"
                        % (att + 1))
                _tx2, _ty2, _k2, _d2 = _anchor(_img2, _x2, _y2, want)
                say("  [goto] 第%d次 二次提取图标 → (%d,%d) kind=%s 偏差%.1fpx"
                    % (att + 1, _tx2, _ty2, _k2, _d2))
                # ★ F335（2026-12-18）：none 与 far: 同等对待 —— 零图标命中时 _tx2,_ty2 只是纯投影，
                #   12-18 11:31:06 就是这条在二次更正后又把同一片空地重点了一次。
                _bad2 = isinstance(_k2, str) and (_k2.startswith("far:") or _k2 == "none")
                if not _bad2:
                    F.click_shot(_tx2, _ty2, hold=0.06, space="client")
                    ok, btn = _wait_btn("%s_%d_fix" % (tag, att))
                    if ok:
                        say("  [goto] 第%d次 ★二次更正点击命中传送按钮（来源=%s）"
                            % (att + 1, _k2))
                    else:
                        say("  [goto] 第%d次 二次更正点击未弹传送按钮" % (att + 1))
                else:
                    say("  [goto] 第%d次 二次更正未锚到图标（%s）→ 不点空地" % (att + 1, _k2))
            if not ok:
                # v24：旧逻辑是「ESC 两次硬清场」。ESC 在世界界面按第二下就退进主页面，
                # 小地图随之消失 → 后面开图/配准全废。改成交给 aa_ui 每退一层都先认：
                # 面板→ESC、大地图→M、世界→不动，最多退两层。
                for _ in range(2):
                    if aa_ui.escape_layer("%s_%d_clean" % (tag, att), log=say) == "none":
                        break
                continue
        say("  [goto] 点传送按钮 %s（★ 点到即算传送成功，坐标只等恢复）" % (btn,))
        F.click_shot(btn[0], btn[1], hold=0.06, space="client")
        pos = None
        for i in range(12):
            time.sleep(1.0)
            pos = F.read_pos(timeout=1.0)
            if pos:
                break
        if not pos:
            # v22：落地后常留一层面板（区域信息/星脉/商城）盖住小地图，小地图不可见时
            # read_pos 恒 None。这是可恢复遮挡，不是传送失败——不先收面板就返回 None，
            # 上层会当成"点名失败"再传一次，表现就是"一直在传送却不飞"。
            # v23：落地加载慢 + 多层面板叠加（大地图/区域信息/星脉）时，2 次 ESC 不够。
            # v24（2026-12-07 首飞实锤）：v23 的「固定连按 4 次 ESC」本身就是事故源——
            # 第 1 次 ESC 收掉真面板后，第 2~4 次把游戏从世界退进主页面/主页大厅，
            # 小地图 HUD 随之消失，AP 报「小地图不可见 / x,y=null / LOST」，试飞当场中止。
            # 现在改成先认再按：aa_ui（搬 AzurAssistant 的模板/ROI/阈值/场景判据）
            #   主页面 → ESC 回世界；大地图 → M 关图；面板 → ESC 收一层；世界 → 立刻收手。
            say("  [goto] 落地读不到坐标（疑似面板遮挡）→ 先认界面再决定按键")
            okw, scene, _pr = aa_ui.to_world("%s_land" % tag, tries=3, log=say)
            pos = F.read_pos(timeout=1.5)
            if pos:
                say("  [goto] 界面已收口 scene=%s，定位恢复 %r" % (scene, pos))
            if not pos:
                # 收口没救回来：传送其实是成功的，只是读坐标被挡住；返回 None 会让上层
                # 误判"没传成"于是换点再传。这里给一次宽限读，宁可多等也不误判。
                # ★ 2026-12-08：宽限读再加长一轮（落地加载慢时 20s 都读不出来），
                #   仍读不到也不再让 goto 失败 —— 下面统一返回 TP_SENT。
                time.sleep(2.5)
                pos = F.read_pos(timeout=2.0) or F.read_pos(timeout=2.0, allow_stale=True)
                if pos:
                    say("  [goto] 宽限读定位恢复 %r" % (pos,))
                else:
                    for _k in range(6):
                        time.sleep(2.0)
                        pos = F.read_pos(timeout=2.0)
                        if pos:
                            say("  [goto] 二次宽限读定位恢复 %r（等 %ds）" % (pos, 5 + 2 * (_k + 1)))
                            break
        # v31（2026-12-07 07:18 实测）：旧写法无条件 `close_map(hwnd, force=True)`，
        # 跳过「图还开着吗」的回执直接按 M。可落地时地图本来就是关的（传送会自动关图），
        # 这一按把刚回到的世界又推进地图/菜单，07:14 回归就出现 goto 返回 (3530,2104)
        # 成功后场景停在 menu、AP 报「小地图不可见」的假故障。
        # 现在按 F73/F75 口径先认界面再决定：世界→一下都不按；大地图→M 关图；菜单→ESC 回世界。
        _sc = (aa_ui.probe(tag="%s_end" % tag, log=say) or {}).get("scene")
        if _sc == "bigmap":
            tp_map.close_map(hwnd)
            time.sleep(0.6)
        elif _sc == "menu":
            aa_ui.to_world("%s_end" % tag, tries=3, log=say)
        say("  [goto] 收口后界面=%s（世界则不按键）" % _sc)
        pos2 = F.read_pos(timeout=1.5)
        if pos2 or pos:
            return pos2 or pos
        # ★ 按钮已经点过了 = 传送成功。这里返回哨兵而不是 None，上层就不会换门重传。
        say("  [goto] 传送已成功，落地坐标待恢复 → 返回 TP_SENT（不再换门重传）")
        return TP_SENT
    # ★F443：主失败出口（tries 用尽）收口 —— 直接复用上面成功分支 727-733 的同一口径：
    #   世界→一个键都不按、大地图→按 M 关图、菜单→ESC 回世界、判不出→只打日志。
    #   不收口就走：上层会「就地扰动等定位 / 继续原地拉网」，而按键全打在地图或菜单上，
    #   表现出来就是「传不过去，然后人彻底不动」。绝不在这里无条件按 M（M 是开关）。
    settle_after_fail("%s_fail" % tag, log=say, hwnd=hwnd)
    return None


if __name__ == "__main__":
    import sys
    zone = sys.argv[1] if len(sys.argv) > 1 else "fls"
    name = sys.argv[2] if len(sys.argv) > 2 else "终战之痕·星脉节点"
    r = goto(zone, name)
    print("RESULT", r, flush=True)
    # 2026-12-07 10:05 老板要求：长任务跑完必须弹右下角提示，别让人盯着终端猜跑没跑完。
    try:
        import toast
        toast.notify("传送%s：%s" % ("成功" if r else "失败", name), sec=15,
                     sub="落地 %s" % (r,) if r else "RESULT=None，看日志")
    except Exception as _e:
        print("toast 失败", _e, flush=True)
    F.release_all()
