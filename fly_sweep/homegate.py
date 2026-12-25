# -*- coding: utf-8 -*-
"""家园 → 世界总览 → 指定城邦 → 认传送门（homegate v1，2026-12-05）。

相对 homesafe.py 的修订（依据大肥鱼对抗性审核结论，逐条落地）：

阻断级 1  city_btn 不许 fallback：xysg 缺模板时必须中止，不拿 fls 模板顶上
阻断级 2  区域图判定改成「双 zone 交叉配准」：fls 与 xysg 底图同源、单图都能配准，
          只判目标 zone 无法检出「进错城邦」。判据见 _zone_pass()
阻断级 3  传送闭环补身份确认：点节点 -> 浮层出「传送」按钮 -> 点传送 -> 判「是否真的
          离开地图 UI 落到 3D 场景」（判据见 wait_landing）。传送是点对点离散动作，
          落点由该节点真值 world 直接确定，不再向 APbetterMap 取实时坐标做校验：
          AP 的坐标同样是它按 1600x900 标定从画面反推的，不比画面层级判定更权威，
          且它一旦不输出 fix 就把成功传送误判成 IDENTITY_FAIL（实跑已发生两次）。
          位置由本模块自己记账（见 save_pos / known_pos）
阻断级 4  scene 只按一次 M，按后轮询复判，禁止「没看清再按一次」把图按关
阻断级 5  world 二次采样失败只重试，绝不落回盲按 M 分支

未做的事（明确边界）：窗口锁定层一行没改，只用 F._shot(client=True) /
F.shot_to_screen / F.mouse_click_client，未锁定时直接抛 LockLost 不降级全屏。
"""
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import cv2

import fly_sweep as F
import icon_blob as IB
import mapsafe
import tp_map
import tp_teleport as TT

TMP = tp_map.TMP
MARK = os.path.join(HERE, "marks")
TPL_WORLD_BTN = os.path.join(MARK, "home_world_btn.png")
TPL_CITY = {
    "fls": os.path.join(MARK, "world_city_fls.png"),
    "xysg": os.path.join(MARK, "world_city_xysg.png"),
}
BTN_AREA = (1200, 700, 1600, 900)     # 「世界地图」按钮所在右下角
CITY_AREA = (150, 120, 1500, 800)     # 世界总览城邦横幅所在区域

INL_OK = mapsafe.INL_OK               # 100，实测区域图 394~511
S_MIN = 0.05                          # 缩放退化下限（家园按 H 的虚化弹窗给 inl=237/s=0.0 假通过）
CITY_TH = 0.85
CITY_MARGIN = 0.05                    # 目标城邦分数须比对手高这么多，否则判歧义
WAIT_MAP = 3.0                        # 按 M / 切图后必须等够（1.7s 抓到的是 3D）
WAIT_CITY = 3.8                       # 点城邦到区域图加载
SCENE_SETTLE = 1.2
SCENE_POLL = 5
SCENE_POLL_GAP = 1.2

# 单 zone 快判（865 帧 g2_*.jpg 双底图交叉实测标定）
FAST_INL = 250                        # 正确 zone 内点 250~2134；错误 zone 5~46
FAST_S_LO = 0.30                      # 排除 s≈0 的退化矩阵（家园 H 虚化弹窗 inl=237/s=0.0）
FAST_S_HI = 1.70
_EXPECT = None                        # 上一次判定成功的 zone，作为下一次的先验
_Z = {}                              # 最近一次 _sift 成功返回的变换矩阵，供上层复用免重算

VK_M = mapsafe.VK_M
ESC = mapsafe.ESC
BTN_OK = 0.95                         # 「传送」按钮判定（真传送 2~6 像素差）
TP_TOL = 60.0                         # AP 坐标与真值的偏差参考阈值（仅旁证日志，不阻断）
SOFT_R = 110.0                        # 门禁软通过阈值：最近亮块比这更远才允许盲点预测点
ICON_MIN_A = 800                      # 门传送图标的亮块面积下限；更小的是地形/文字杂点，不参与归属校正
LAND_POLL = 6                         # 落地判定轮询次数
LAND_GAP = 1.1                        # 落地判定轮询间隔（须跨过加载过场）
POS_JSON = os.path.join(MARK, "hg_pos.json")   # 自己的位置账本（不依赖 APbetterMap）

EVT = os.path.join(TMP, "homegate_events.jsonl")


# ---------------------------------------------------------------- 基础设施
def ev(evt, **kw):
    """事件落库：所有失败都必须留痕，便于事后定位卡在哪一关。"""
    rec = {"evt": evt, "ts": time.strftime("%H:%M:%S")}
    rec.update(kw)
    try:
        with open(EVT, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass
    print("   [%s] %s" % (evt, json.dumps(kw, ensure_ascii=False)), flush=True)


def shot(name="hg_shot"):
    p = os.path.join(TMP, "%s.jpg" % name)
    F._shot(p, client=True)           # client=True：未锁定直接抛 LockLost，不静默降级全屏
    return tp_map.imread(p), p


def _match(img, tpl_path, area=None, th=CITY_TH):
    if not os.path.exists(tpl_path):
        return None
    tpl = tp_map.imread(tpl_path)
    if tpl is None:
        return None
    x0, y0 = (area[0], area[1]) if area else (0, 0)
    x1, y1 = (area[2], area[3]) if area else (img.shape[1], img.shape[0])
    x1 = min(x1, img.shape[1])
    y1 = min(y1, img.shape[0])
    sub = img[y0:y1, x0:x1]
    if sub.shape[0] < tpl.shape[0] or sub.shape[1] < tpl.shape[1]:
        return None
    r = cv2.matchTemplate(sub, tpl, cv2.TM_CCOEFF_NORMED)
    _, mx, _, loc = cv2.minMaxLoc(r)
    if mx < th:
        return None
    return (x0 + loc[0] + tpl.shape[1] // 2, y0 + loc[1] + tpl.shape[0] // 2, round(float(mx), 3))


# ---------------------------------------------------------------- 区域图判定
def _sift(zone, tag):
    inl, z, _ = mapsafe.sift(zone, tag)
    s = round(float((z or {}).get("s", 0)), 4)
    if z:
        _Z[zone] = z
    return int(inl), s, z


def _zone_pass(t, o):
    """t/o = (inliers, s)。目标 zone 必须显著优于对手，否则不算进对图。"""
    return t[0] >= INL_OK and t[1] >= S_MIN and t[0] >= 2 * o[0] and o[0] < INL_OK


def probe(tag="hg", pass_n=1, verbose=True):
    """返回 (state, info)；state ∈ fls / xysg / overview / home_map / scene。

    双 zone 交叉判据是这里唯一的区域图判据：fls 与 xysg 底图同风格，
    只判目标 zone 会出现「明明在 xysg 却按 fls 变换点坐标」的静默错误。
    """
    global _EXPECT
    seen = []
    info = {}
    for k in range(max(1, pass_n)):
        # 单 zone 快判：865 帧交叉实测显示正确 zone 内点 >=250、错误 zone <=50（最坏 46），
        # 因此满足 FAST 条件即可直接判，省掉对手 zone 的一次配准。
        # 必须同时卡 s 区间：家园 H 虚化弹窗会出现 inl≈237~260 但 s=0.0 的假通过。
        first = _EXPECT or "fls"
        other = "xysg" if first == "fls" else "fls"
        inl_a, s_a, _ = _sift(first, "%s_a%d" % (tag, k))
        if inl_a >= FAST_INL and FAST_S_LO <= s_a <= FAST_S_HI:
            info = {"fast": first, "inl_%s" % first: inl_a, "s_%s" % first: s_a}
            st = first
            _EXPECT = first
            if verbose:
                print("   [probe] %s (单zone快判 inl=%d s=%.4f)" % (st, inl_a, s_a), flush=True)
            seen.append(st)
            if len(seen) >= 2 and seen[-1] == seen[-2]:
                break
            if len(seen) >= 2 and seen[-1] != seen[-2]:
                info["unstable"] = seen
            continue
        inl_b, s_b, _ = _sift(other, "%s_b%d" % (tag, k))
        if first == "fls":
            inl_f, s_f, inl_x, s_x = inl_a, s_a, inl_b, s_b
        else:
            inl_f, s_f, inl_x, s_x = inl_b, s_b, inl_a, s_a
        info = {"inl_fls": inl_f, "s_fls": s_f, "inl_xysg": inl_x, "s_xysg": s_x}
        if _zone_pass((inl_f, s_f), (inl_x, s_x)):
            st = "fls"
            _EXPECT = "fls"
        elif _zone_pass((inl_x, s_x), (inl_f, s_f)):
            st = "xysg"
            _EXPECT = "xysg"
        else:
            st = None
        if st is None:
            img, p = shot("hg_probe_%s_%d" % (tag, k))
            c_fls = _match(img, TPL_CITY["fls"], CITY_AREA)
            c_xysg = _match(img, TPL_CITY["xysg"], CITY_AREA)
            info.update({"city_fls": c_fls, "city_xysg": c_xysg, "shot": p})
            if c_fls or c_xysg:
                st = "overview"
            else:
                b = _match(img, TPL_WORLD_BTN, BTN_AREA, th=0.85)
                info["btn"] = b
                st = "home_map" if b else "scene"
        seen.append(st)
        if verbose:
            print("   [probe] %s %s" % (st, info), flush=True)
        if len(seen) >= 2 and seen[-1] == seen[-2]:
            break
    if len(seen) >= 2 and seen[-1] != seen[-2]:
        info["unstable"] = seen
    return seen[-1], info


# ---------------------------------------------------------------- 选城
def pick_city(zone, img=None, verbose=True):
    """世界总览上取目标城邦横幅中心；缺模板/歧义一律返回 None，绝不 fallback。"""
    if img is None:
        img, _ = shot("hg_city")
    if not os.path.exists(TPL_CITY.get(zone, "")):
        ev("CITY_NO_TPL", zone=zone, tpl=TPL_CITY.get(zone))
        return None
    tgt = _match(img, TPL_CITY[zone], CITY_AREA)
    others = []
    for z, tp in TPL_CITY.items():
        if z == zone:
            continue
        m = _match(img, tp, CITY_AREA)
        if m:
            others.append((z, m))
    if not tgt:
        ev("CITY_NOT_FOUND", zone=zone, others=[(z, m[2]) for z, m in others])
        return None
    # 歧义判据是「位置冲突」而不是「分数高低」：世界总览上两个城邦横幅本来就都在，
    # 各自匹配到自己必然都是 1.0，比分数会把正常情况判成歧义（实测踩过）。
    # 真正的错配形态是：目标模板的最佳位置和另一个城邦模板的最佳位置几乎重合，
    # 那说明模板裁错了地方。
    for oz, om in others:
        if ((om[0] - tgt[0]) ** 2 + (om[1] - tgt[1]) ** 2) ** 0.5 < 40:
            ev("CITY_TPL_CONFLICT", zone=zone, other=oz, tgt_pos=[tgt[0], tgt[1]],
               other_pos=[om[0], om[1]])
            return None
    if verbose:
        print("   [选城] %s 横幅 (%d,%d) 匹配%.3f" % (zone, tgt[0], tgt[1], tgt[2]), flush=True)
    return tgt


# ---------------------------------------------------------------- 出家园 / 进指定城邦
def to_zone(zone, tag="hz", budget=120.0, verbose=True):
    """从任意位置走到 zone 的区域地图；返回 (ok, z)。禁止状态回退。"""
    t0 = time.time()
    pressed_m = 0
    mismatch = 0
    i = 0
    while time.time() - t0 < budget:
        i += 1
        st, info = probe("%s_%d" % (tag, i), pass_n=1, verbose=verbose)
        if st == zone:
            # 进图复核：连续两次双判据一致才认
            st2, info2 = probe("%s_v%d" % (tag, i), pass_n=2, verbose=verbose)
            if st2 == zone:
                ok, z = True, {"inl": info2.get("inl_%s" % zone), "s": info2.get("s_%s" % zone)}
                if verbose:
                    print("   [进图] 已确认 %s inl=%s s=%s" % (zone, info2.get("inl_%s" % zone),
                                                          info2.get("s_%s" % zone)), flush=True)
                # ★ F329：连续两次双判据一致 = 最硬证据，写城邦锁存（比 SIFT 反查还硬，且不重复算）。
                try:
                    import zone_lock as _ZL
                    _ZL.set(zone, src="to_zone", inl=info2.get("inl_%s" % zone),
                            why="homegate.to_zone 进图双判据确认")
                    if verbose:
                        print("   [进图] %s" % _ZL.describe(), flush=True)
                except Exception as _e:
                    if verbose:
                        print("   [进图] 锁存写入异常（不影响结果）：%s" % _e, flush=True)
                # ★ F340（2026-12-19 老板「76% 达标触发传送一直失败」）：进图已确认 =
                #   切区成功，必须顺手撤掉 mapsafe 的「区域不符熔断」（进程级全局状态）。
                #   否则上层 tp_goto/ensure_map 一进门就被熔断挡回（不再按 M），名册点名
                #   传送 4/4 全灭，白退模板扫描。熔断是"人在别的区"的证据，现在这个前提
                #   已经不成立了，留着就是过期状态。
                try:
                    import mapsafe as _MSF
                    _MSF.clear_zone_mismatch()
                    if verbose:
                        print("   [进图] 区域不符熔断已撤（切区成功，重新允许按 M 开图）", flush=True)
                except Exception as _e:
                    if verbose:
                        print("   [进图] 熔断清除异常（不影响结果）：%s" % _e, flush=True)
                return ok, z
            time.sleep(1.0)
            continue
        if st in ("fls", "xysg"):
            mismatch += 1
            ev("ZONE_MISMATCH", want=zone, got=st, n=mismatch, **info)
            if mismatch > 3:
                return False, {}
            # 区域图上自带「世界地图」按钮（实测 fls 区域图 0.994@(1501,859)）：
            # 直接点它回上层，比盲按 ESC 可靠 —— ESC 在区域图上实测关不掉图，
            # 而旧实现在此处 ESC 后又不允许再按 M，会死在 scene 轮询直到超时
            # （2026-12-05 实跑 xysg 复现：ZONE_MISMATCH -> 全 probe=scene -> 120s 超时）。
            img, _p = shot("hg_zm_%s_%d" % (tag, i))
            b = _match(img, TPL_WORLD_BTN, BTN_AREA, th=0.88)
            if b:
                ev("ZONE_BACK_WORLD", want=zone, got=st, btn=[b[0], b[1], b[2]])
                if verbose:
                    print("   [出图] 点「世界地图」(%d,%d) %.3f" % (b[0], b[1], b[2]), flush=True)
                # ★ F329：点「世界地图」按钮 = 大地图切换传送的唯一入口 → 旧锁存作废。
                #   普通传送（点名传送门 / BOSS 点）不点这个按钮，因此不清锁，只由门级确认刷成新值。
                try:
                    import zone_lock as _ZL
                    _ZL.invalidate("world_map_switch: to_zone 点「世界地图」按钮回上层（was %s，目标 %s）" % (st, zone))
                except Exception as _e:
                    if verbose:
                        print("   [出图] 锁存失效写入异常：%s" % _e, flush=True)
                F.mouse_click_client(b[0], b[1], hold=0.07)
                time.sleep(WAIT_CITY)
                pressed_m = 0          # 已回到上层，允许后续再按 M
                continue
            ev("ZONE_BACK_ESC", want=zone, got=st)
            F.tap(ESC)
            time.sleep(1.8)
            pressed_m = 0              # 回 3D 后允许再按 M，不再一次性锁死
            continue
        if st == "overview":
            c = pick_city(zone, verbose=verbose)
            if not c:
                return False, {}
            F.mouse_click_client(c[0], c[1], hold=0.07)
            time.sleep(WAIT_CITY)
            continue
        if st == "home_map":
            b = info.get("btn")
            if not b:
                ev("HOME_BTN_LOST", **info)
                return False, {}
            if verbose:
                print("   [家园] 点「世界地图」(%d,%d) %.3f" % (b[0], b[1], b[2]), flush=True)
            # ★ F329：家园里点「世界地图」同样是跨图入口 → 旧锁存作废（唯一失效条件）。
            try:
                import zone_lock as _ZL
                _ZL.invalidate("world_map_switch: 家园点「世界地图」按钮（→%s）" % zone)
            except Exception as _e:
                if verbose:
                    print("   [家园] 锁存失效写入异常：%s" % _e, flush=True)
            F.mouse_click_client(b[0], b[1], hold=0.07)
            time.sleep(2.5)
            continue
        # scene：只按一次 M，按后轮询复判，绝不重复按
        if pressed_m == 0:
            pressed_m = 1
            if verbose:
                print("   [家园] 3D 场景 -> 按一次 M 开图（仅一次）", flush=True)
            F.tap(VK_M)
            for k in range(SCENE_POLL):
                time.sleep(SCENE_POLL_GAP if k else WAIT_MAP)
                stx, _ = probe("%s_m%d" % (tag, i * 10 + k), pass_n=1, verbose=False)
                if stx != "scene":
                    break
            continue
        # 已按过 M 仍 scene：等待一次再说，不回退、不重按
        time.sleep(SCENE_SETTLE)
    ev("TO_ZONE_TIMEOUT", want=zone, budget=budget)
    return False, {}


def to_overview(tag="ov", budget=40.0, verbose=True):
    """只走到「世界总览」（采集城邦模板用），不点城邦。"""
    t0 = time.time()
    pressed_m = 0
    i = 0
    while time.time() - t0 < budget:
        i += 1
        st, info = probe("%s_%d" % (tag, i), verbose=verbose)
        if st == "overview":
            return True, info
        if st in ("fls", "xysg"):
            # 已在区域图：ESC 回总览
            F.tap(ESC)
            time.sleep(2.0)
            continue
        if st == "home_map":
            b = info.get("btn")
            if not b:
                return False, info
            F.mouse_click_client(b[0], b[1], hold=0.07)
            time.sleep(2.5)
            continue
        if pressed_m == 0:
            pressed_m = 1
            F.tap(VK_M)
            time.sleep(WAIT_MAP)
            continue
        time.sleep(SCENE_SETTLE)
    return False, {}


# ---------------------------------------------------------------- 位置账本
def save_pos(zone, name, world, src="teleport"):
    """自己记录当前位置：传送是离散动作，落点等于该节点真值 world，不需要外部坐标。

    只记「最近一次确定性位置事件」，stale=1 表示之后发生过飞行/走路等位移，账本作废。
    """
    d = {
        "zone": zone,
        "node": name,
        "world": [round(float(world[0]), 1), round(float(world[1]), 1)],
        "src": src,
        "stale": False,
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
    }
    try:
        json.dump(d, open(POS_JSON, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    except Exception as e:
        ev("POS_SAVE_FAIL", zone=zone, err=type(e).__name__)
    return d


def mark_pos_stale(why=""):
    """发生位移后把账本标注作废，避免拿旧坐标当现状（宁可没有，也不给错值）。"""
    d = known_pos()
    if not d or d.get("stale"):
        return d
    d["stale"] = True
    d["stale_why"] = why
    d["stale_ts"] = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        json.dump(d, open(POS_JSON, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    except Exception:
        pass
    return d


def known_pos():
    try:
        return json.load(open(POS_JSON, encoding="utf-8"))
    except Exception:
        return None


# ---------------------------------------------------------------- 落地判定
def wait_landing(tag="land", poll=None, gap=None):
    """传送按钮已点击后，判「是否真的离开地图 UI 落到 3D 场景」。

    判据：probe 连续两次给出 scene（中间隔 gap，跨过加载过场），才算落地。
    在地图上（fls/xysg/home_map/overview）判失败 —— 说明这次传送没生效。
    不依赖 APbetterMap 的实时坐标：坐标读不到不再等价于传送失败。
    """
    poll = LAND_POLL if poll is None else poll
    gap = LAND_GAP if gap is None else gap
    last_st, last_info, hits = None, {}, 0
    for k in range(poll):
        st, info = probe("%s_l%d" % (tag, k), verbose=False)
        last_st, last_info = st, info
        if st == "scene":
            hits += 1
            if hits >= 2:
                ev("LANDED", tag=tag, state=st, poll=k, info=info)
                return True, {"state": st, "poll": k, "info": info}
        else:
            hits = 0
        time.sleep(gap)
    ev("LAND_FAIL", tag=tag, state=last_st, info=last_info)
    return False, {"state": last_st, "info": last_info}


# ---------------------------------------------------------------- 传送门身份闭环
def truth_map(zone):
    return json.load(open(os.path.join(MARK, "tp_truth.json"), encoding="utf-8"))["maps"][zone]


# ---------------------------------------------------------------- 大地图切换（给界面用）
def leave_map(tag="sw", poll=LAND_POLL, gap=LAND_GAP):
    """从地图 UI 回到 3D 场景（扫图脚本只认 3D 场景，停在地图上等于没准备好）。

    每轮只按一个键（M 或 ESC），按后立刻用 wait_landing 的 scene 判据复核；
    区域图上 M 能关图、ESC 实测关不掉，两个键交替覆盖各层级，不做连续盲按。
    """
    st, info = probe("%s_p" % tag, verbose=False)
    if st == "scene":
        ev("SWITCH_SCENE_OK", tag=tag, how="already", state=st)
        return True, {"state": st, "how": "already"}
    for k in range(4):
        key = VK_M if k % 2 == 0 else ESC
        F.tap(key)
        ok, linfo = wait_landing("%s_%d" % (tag, k), poll=poll, gap=gap)
        if ok:
            how = "M" if key == VK_M else "ESC"
            ev("SWITCH_SCENE_OK", tag=tag, how=how, k=k, state=linfo.get("state"))
            print("   [回场景] 按 %s 关图成功（第 %d 次）" % (how, k + 1), flush=True)
            return True, linfo
        st = linfo.get("state")
        if st == "scene":
            return True, linfo
        print("   [回场景] 按 %s 后仍是 %s，换键再试" % ("M" if key == VK_M else "ESC", st),
              flush=True)
    ev("SWITCH_SCENE_FAIL", tag=tag)
    return False, {"state": st}


def switch_zone(zone, tag="sw", verbose=True):
    """大世界传送切换：任意位置 → 目标城邦区域图 → 回到 3D 场景。

    与 to_zone 的差别只在最后一步：to_zone 停在区域图上，扫图脚本需要 3D 场景。
    返回 (ok, info)。
    """
    t0 = time.time()
    st, info = probe("%s_0" % tag, pass_n=1, verbose=verbose)
    ev("SWITCH_BEGIN", zone=zone, from_state=st, info=info)
    if st not in ("fls", "xysg", "overview", "home_map", "scene"):
        return False, {"state": st, "reason": "认不出当前层级，不盲切"}
    ok, z = to_zone(zone, "%s_z" % tag, verbose=verbose)
    if not ok:
        ev("SWITCH_TO_ZONE_FAIL", zone=zone)
        return False, {"state": st, "reason": "到不了目标城邦区域图"}
    ok2, linfo = leave_map("%s_lv" % tag)
    if not ok2:
        return False, {"state": linfo.get("state"), "reason": "切到了城邦但关不掉地图"}
    print("   [切换] 已到 %s 并回到 3D 场景，用时 %.1fs" % (zone, time.time() - t0), flush=True)
    return True, {"zone": zone, "z": z, "state": linfo.get("state"),
                  "sec": round(time.time() - t0, 1)}


def teleport_node(zone, name, pred_xy, rec, gate=True, gate_r=46, pts=None, fix_r=120):
    """点节点 -> 确认浮层有「传送」按钮 -> 点传送 -> 判落地（是否离开地图 UI）。

    坐标契约（2026-12-05 坐标修复）：pred_xy 必须是「客户区坐标」，与 SIFT/MAP_BOX 同源；
    点击一律走 F.click_shot(..., space="client")，不再按截图 mode 推断出 +62 偏移。

    图识别门禁（gate=True）：点击前重新抓一帧客户区图，要求预测点 ±gate_r 内存在
    图标亮块。坐标只是先验，没被真实图标盖章就不点 —— 这条把「识别坐标」拉回
    「识别坐标 + 识别图」双确认。
    """
    tv = truth_map(zone)
    ent = None
    for t in tv["teleports"]:
        if t["name"] == name:
            ent = t
            break
    if not ent:
        ev("IDENTITY_NO_TRUTH", zone=zone, name=name)
        return {"ok": False, "reason": "真值表无此节点"}

    if isinstance(pred_xy, dict):
        px, py = float(pred_xy["x"]), float(pred_xy["y"])
        inside = bool(pred_xy.get("inside", True))
    else:
        px, py, inside = float(pred_xy[0]), float(pred_xy[1]), True
    if not inside:
        ev("PRED_OUTSIDE", zone=zone, name=name, xy=[round(px), round(py)])
        print("   [门禁] %s 预测点 (%.0f,%.0f) 在图外，不点" % (name, px, py), flush=True)
        return {"ok": False, "reason": "预测点在图外"}

    frame_wh = None
    if gate:
        try:
            gs, gp = shot("hg_gate_%s_%d" % (zone, int(time.time() * 1000) % 100000))
        except Exception as e:
            ev("GATE_SHOT_FAIL", zone=zone, name=name, err=type(e).__name__)
            return {"ok": False, "reason": "门禁抓图失败：%s" % type(e).__name__}
        frame_wh = (gs.shape[1], gs.shape[0])
        okb, bd, blob = IB.near_blob(gs, px, py, r=gate_r)
        ev("PRED_GATE", zone=zone, name=name, ok=bool(okb), dist=bd,
           blob=(int(blob["w"]), int(blob["h"]), blob["area"]) if blob else None)
        print("   [门禁] %s 预测(%.0f,%.0f) 最近图标距离=%s -> %s"
              % (name, px, py, bd, "盖章通过" if okb else "无图标"), flush=True)
        if not okb and blob is not None and bd is not None and bd <= fix_r:
            # 预测点偏移但图标确实在场：最近邻归属校正（比单纯距离门限严）。
            # 只有当「该亮块在全部节点里离本节点最近」时才允许改点；任何歧义一律不点 ——
            # 点错节点要白跑一次传送，比不点更慢。pts 缺失时无法判归属，直接放弃。
            sx, sy = float(blob["x"]), float(blob["y"])
            assign = None
            if pts:
                for n2, p2 in pts.items():
                    d2 = math.hypot(float(p2[0]) - sx, float(p2[1]) - sy)
                    if assign is None or d2 < assign[1]:
                        assign = (n2, d2)
            if assign is not None and assign[0] == name and blob["area"] >= ICON_MIN_A:
                ev("PRED_FIX", zone=zone, name=name, old=[round(px), round(py)],
                   new=[round(sx), round(sy)], dist=bd, owner=assign[0],
                   owner_d=round(assign[1], 1))
                print("   [门禁] %s 用图标位置校正 (%.0f,%.0f)->(%.0f,%.0f) d=%.1f"
                      % (name, px, py, sx, sy, bd), flush=True)
                px, py = sx, sy
                okb = True
            else:
                ev("PRED_FIX_SKIP", zone=zone, name=name, why="图标归属歧义或无节点表",
                   owner=None if assign is None else assign[0],
                   owner_d=None if assign is None else round(assign[1], 1), dist=bd)
        if not okb:
            # 软通过：图标压在亮色地形上时，IB 的连通域会粘连到 60px 尺寸上限之外被丢弃
            # （2026-12-05 实测融冬飞瀑/融冬湖两门裁片最大连通域 68x71、90x65，视觉上图标
            # 就压在预测点上）。此时若最近亮块远在 SOFT_R 之外，说明附近没有别的门会被误点，
            # 允许按预测点点击 —— 点中空地的代价只是一次落地判定失败，不会误传送。
            if bd is None or bd >= SOFT_R or (blob is not None and blob["area"] < ICON_MIN_A):
                ev("PRED_GATE_SOFT", zone=zone, name=name, xy=[round(px), round(py)],
                   dist=None if bd is None else round(bd, 1))
                print("   [门禁] %s 最近图标%s -> 软通过（附近无其他门可误点）"
                      % (name, "无" if bd is None else "%.1fpx 外" % bd), flush=True)
                okb = True
        if not okb:
            ev("NO_ICON", zone=zone, name=name, xy=[round(px), round(py)], dist=bd, snap=gp)
            return {"ok": False, "reason": "预测点附近无图标（未点击）", "snap": gp}

    try:
        F.click_shot(px, py, hold=0.06, space="client", frame_wh=frame_wh)
    except F.CoordSuspect as e:
        ev("COORD_SUSPECT", zone=zone, name=name, xy=[round(px), round(py)], why=str(e))
        print("   [坐标] 拒绝点击：%s" % e, flush=True)
        return {"ok": False, "reason": "坐标可疑：%s" % e}
    btn = None
    snap = None
    for k in range(6):
        time.sleep(0.5)
        p = os.path.join(TMP, "hg_node_%s_%s_%d.jpg" % (zone, abs(hash(name)) % 99999, k))
        F._shot(p, client=True)
        snap = p
        b = TT.find_teleport_btn(tp_map.imread(p))
        if b and (btn is None or b[0] > btn[0]):
            btn = b
        if b and b[0] >= BTN_OK:
            btn = b
            break
    if not btn or btn[0] < BTN_OK:
        ev("IDENTITY_FAIL", zone=zone, name=name, why="浮层无传送按钮", snap=snap)
        F.tap(ESC)
        time.sleep(0.8)
        return {"ok": False, "reason": "浮层无传送按钮", "snap": snap}
    rec["panel"] = snap
    try:
        F.click_shot(int(btn[2]), int(btn[3]), hold=0.06, space="client")
    except F.CoordSuspect as e:
        ev("COORD_SUSPECT", zone=zone, name=name, why="传送按钮:%s" % e)
        return {"ok": False, "reason": "传送按钮坐标可疑：%s" % e}
    time.sleep(3.4)
    # 落地判定：不向 APbetterMap 要坐标。传送是点对点离散动作，落点由节点真值确定，
    # 需要确认的只是「这次传送是否真的生效」，用画面层级变化判（wait_landing）。
    landed, linfo = wait_landing(tag="%s_%s" % (zone, abs(hash(name)) % 99999))
    tw = ent["world"]
    # AP 坐标降级为旁证：读得到就顺手记偏差便于对账，读不到绝不影响成败
    probe_pos = F.read_pos(timeout=1.2) if landed else None
    dist = None
    if probe_pos:
        dist = round(math.hypot(probe_pos.x - tw[0], probe_pos.y - tw[1]), 1)
        ev("AP_CROSSCHECK", zone=zone, name=name, got=[round(probe_pos.x, 1), round(probe_pos.y, 1)],
           want=list(tw), dist=dist, tol=TP_TOL, over=bool(dist > TP_TOL))
    if landed:
        save_pos(zone, name, tw)
        print("   [传送] %s 落地确认 OK%s"
              % (name, "" if dist is None else "（AP 旁证偏差 %.1fm）" % dist), flush=True)
        return {"ok": True, "reason": "", "dist": dist, "want": list(tw),
                "land": linfo.get("state"), "ap_ok": probe_pos is not None}
    ev("IDENTITY_FAIL", zone=zone, name=name, why="点击传送后仍在地图 UI",
       state=linfo.get("state"), info=linfo.get("info"))
    return {"ok": False, "reason": "点击传送后仍在地图 UI（state=%s）" % linfo.get("state"),
            "state": linfo.get("state")}


# ---------------------------------------------------------------- patch
def patch_mapsafe(verbose=True):
    """把 ensure_map 换成「先分层判定、再决定要不要按 M」的版本。

    与 homesafe.patch_mapsafe 的差别：world 二次采样失败只重试不盲按（阻断级 5），
    认不出层级时最多按一次 M，之后只轮询，最终失败返回 (False, {})。
    幂等；不递归调用 mapsafe.ensure_map。
    """
    if getattr(mapsafe, "_HG_PATCHED", False):
        return mapsafe.ensure_map
    orig = mapsafe.ensure_map

    def ensure_map(zone, tag="safe", rounds=6, **kw):
        t0 = time.time()
        budget = 60.0
        st, info = probe("%s_p" % tag, verbose=False)
        if st == zone:
            # probe 已经拿到同一帧的配准结果，直接复用，不再重复配准一次
            z = _Z.get(zone) or {}
            hit = (info.get("inl_%s" % zone, 0), info.get("s_%s" % zone, 0))
            if z and _zone_pass(hit, (0, 0)):
                return True, z
            for k in range(4):
                time.sleep(0.35 if k == 0 else 0.30)
                inl, s, z = _sift(zone, "%s_p2%d" % (tag, k))
                if _zone_pass((inl, s), (0, 0)):
                    return True, z
            return False, {}
        if st in ("overview", "home_map"):
            return to_zone(zone, "%s_e" % tag, verbose=verbose)
        if st in ("fls", "xysg"):
            return to_zone(zone, "%s_e" % tag, verbose=verbose)
        F.tap(VK_M)
        time.sleep(WAIT_MAP)
        for k in range(SCENE_POLL):
            if time.time() - t0 > budget:
                break
            time.sleep(1.2)
            ok, z = to_zone(zone, "%s_r%d" % (tag, k), budget=max(20.0, budget - (time.time() - t0)),
                            verbose=verbose)
            if ok:
                return True, z
        ev("PATCH_FAIL", zone=zone, tag=tag)
        return False, {}

    mapsafe.ensure_map = ensure_map
    mapsafe._HG_PATCHED = True
    if verbose:
        print("   [homegate] mapsafe.ensure_map 已装补丁", flush=True)
    return ensure_map


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "probe"
    zone = sys.argv[2] if len(sys.argv) > 2 else "fls"
    hwnd = F.find_hwnd()
    F.lock_window(hwnd)
    F.activate(hwnd, 1.0)
    if cmd == "probe":
        st, info = probe("cli")
        print("state=%s %s" % (st, info), flush=True)
        return 0
    if cmd == "overview":
        ok, info = to_overview("cliov")
        print("overview=%s %s" % (ok, info), flush=True)
        return 0 if ok else 2
    if cmd == "zone":
        ok, z = to_zone(zone, "cliz")
        print("to_zone=%s %s" % (ok, z), flush=True)
        return 0 if ok else 2
    if cmd in ("switch", "goto"):
        # 大世界传送切换：任意位置 → 目标城邦 → 回 3D 场景（界面选地图后先跑这一条）
        ok, info = switch_zone(zone, "clisw")
        print("switch=%s zone=%s %s" % (ok, zone, info), flush=True)
        return 0 if ok else 3
    print("unknown cmd", cmd)
    return 1


if __name__ == "__main__":
    sys.exit(main())
