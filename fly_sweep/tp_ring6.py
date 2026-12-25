# -*- coding: utf-8 -*-
"""M 地图传送点「转一圈」v6（收敛式平移 + 就近选择）。

相对 v5 的关键变化：
- 目标位置不再依赖「图标是否被检测到」：predictions() 本身就是「真值 base_px × SIFT 刚体变换
  + BOX 偏移」，任何节点都有预测坐标，屏幕外的也准。之前 pan_search 因为拿不到图标就直接放弃，
  等于永远只在当前视野里找点。
- 平移改成闭环收敛：算内容位移 -> 拖 位移/0.627 -> 重新配准看真实走了多少；某方向连续两次
  走不动就认定撞地图边界，改为只走另一个轴，不再做「反向补偿」把进度拖回去。
- 点击前保证 s >= 1.20（低缩放游戏不给点，实测 s=1.05 只有静态「创建并追踪」0.771）。
"""
import json
import math
import os
import sys
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import aa_ui
import fly_sweep as F
import mapsafe
import tp_map
import tp_teleport as TT
import zoom_work
from icon_blob import blobs, predictions

TMP = tp_map.TMP
MARK = os.path.join(HERE, "marks")
TRUTH = os.path.join(MARK, "tp_truth.json")
VK_M = 0x4D
BTN_OK = 0.95
# v34（2026-12-07 10:05 老板确认改动）：旧的 S_MIN=1.20 是错的 ——
#   它把「s<1.20 就上滚放大」写成硬门禁，而工作档 s=1.15516 恰好低于 1.20，
#   于是每次缩到工作档就被自己顶回去放大，跟 tp_goto._fit_zoom 的 [0.92,1.12] 互相打架。
#   现在尺度口径只有一处：zoom_work（绝对第 8 档 / s=1.15516）。
#   S_MIN 只保留「是否已经明显低于工作档」的含义，且动作改成回工作档而不是乱放大。
WORK_S = zoom_work.truth()["work_s"]          # 1.15516
S_MIN = WORK_S - zoom_work.TOL_S              # 1.12516：低于此即判「比工作档更广」
PAN_GAIN = 0.627
CENTRE_R = 200.0         # 目标点距画面中心的上限；超过就继续拖，否则预测误差被边缘放大
BOX = tp_map.MAP_BOX         # icon_blob 配准裁剪框（含 +BOX 偏移的坐标系）
CLICK = (16, 70, 1500, 950)  # 实际可点区域（截图坐标）：客户区 1600x900 @屏幕(1,62)，去掉右侧竖排按钮栏
MARGIN = 12
DRAG_MIN_PX = 24             # F441：钳完客户区后位移小于这个像素就不拖（拖了等于点击）


# ★ F441（2026-12-25 老板「保证起点和终点都在客户区内留 8px，这个可以，但是不要触发BUG，
#   也是要通用的修改，在其他PC也能用不出错」）：
#   CLICK 是按 1600x900 客户区标定的，下沿写的是 950 —— 在 1600x900 上它本身就已经超出
#   客户区 50px，靠 in_box 的 margin 侥幸挡住一部分；一旦某次拖拽位移较大（DRAG_STEP_MAX
#   700 → 内容位移/0.627 后起终点跨上千像素），终点就落到客户区外，实测表现为「鼠标跑出
#   游戏窗口、地图还在被拖着」。
#   改法：可点区域按**实时客户区尺寸**裁剪，上界取 min(标定值, 客户区宽/高 - 1)，再交给
#   in_box 留 margin —— 任何分辨率/任何机器都只在自家客户区内活动，不再假设 1600x900。
#   读不到客户区就退回标定值（只退化，不报错）。缓存 0.3s，避免高频 in_box 反复调 WinAPI。
_CLICK_BOX_CACHE = [0.0, CLICK]


def client_click_box():
    """实际可点区域（截图/客户区坐标），按实时客户区尺寸裁剪。"""
    now = time.time()
    if now - _CLICK_BOX_CACHE[0] < 0.3:
        return _CLICK_BOX_CACHE[1]
    box = CLICK
    try:
        import win_lock
        rect = win_lock.client_rect()
        if rect:
            _ox, _oy, cw, ch = rect
            if cw > 16 and ch > 16:
                box = (CLICK[0], CLICK[1],
                       min(CLICK[2], cw - 1), min(CLICK[3], ch - 1))
    except Exception:
        box = CLICK
    _CLICK_BOX_CACHE[0], _CLICK_BOX_CACHE[1] = now, box
    return box


def truth(zone):
    return json.load(open(TRUTH, encoding="utf-8"))["maps"][zone]


def center():
    return ((BOX[0] + BOX[2]) // 2, (BOX[1] + BOX[3]) // 2)


def in_box(x, y, m=MARGIN):
    # F441：改按实时客户区裁剪后的可点区域判定（见 client_click_box），不再假设 1600x900。
    b = client_click_box()
    return (b[0] + m) <= x <= (b[2] - m) and (b[1] + m) <= y <= (b[3] - m)


def cursor_center():
    cx, cy = center()
    sx, sy = F.shot_to_screen(cx, cy, space="client")
    F.cursor_to(sx, sy)
    time.sleep(0.2)


def see(zone, tag, with_boss=False, settle=False, settle_min=None, log=None, retry_trust=True):
    """配准一眼并返回 {s, ox, oy, pts, q, inl, tag}；settle=True 时先等画面淡入稳定（F86）。

    拖完 / 滚完 / 刚开图的那一帧不能直接认：实测渐变期模板 top 分贴着 SCORE_MIN，
    既会漏图标也会把预测点带偏。默认 settle=False，只有「刚动过画面」的调用点才开。

    F249（2026-12-12，老板口径「出错后再提取一次图标判定、再次更正」的第一层）：
        inliers 够数 ≠ 解对不对。内点只要挤在视野一角，RANSAC 一样能给「自洽但整体错位」
        的解（10:58 雷冠牦正是这种：inliers=253 却 x 偏 82px）。此时**重新截一帧、重新
        配准一次**再比：新解可信或内点显著变多就换用它，否则沿用首个解但把 q.ok 标成 False，
        让上层（tp_goto）不许盲点、必须走图标确认 + 二次校正。
    """
    if settle:
        mapsafe.settle(tag, min_wait=settle_min, log=log)
    inl, z, _ = mapsafe.sift(zone, tag)
    if inl < mapsafe.INL_OK:
        return None
    use_tag = tag
    q = mapsafe.trust(z)
    if retry_trust and not q.get("ok"):
        if log:
            log("   [配准] %s 内点够数但解不可信（%s）→ 重新提取一帧再配一次" % (tag, q.get("why")))
        ms2 = "%s_q2" % tag
        inl2, z2, _ = mapsafe.sift(zone, ms2)
        if inl2 >= mapsafe.INL_OK:
            q2 = mapsafe.trust(z2)
            if q2.get("ok") or inl2 > int(inl * 1.15):
                if log:
                    log("   [配准] 重提取生效：inl %d→%d，%s → %s"
                        % (inl, inl2, q.get("why") or "不可信", q2.get("why") or "可信"))
                use_tag, inl, z, q = ms2, inl2, z2, q2
            elif log:
                log("   [配准] 重提取无改善（inl=%d %s）→ 沿用首个解并标记不可信"
                    % (inl2, q2.get("why") or "不可信"))
        elif log:
            log("   [配准] 重提取未过 INL_OK（inl=%d）→ 沿用首个解并标记不可信" % inl2)
    ps = predictions(zone, os.path.join(TMP, "sift_%s_%s.json" % (zone, use_tag)),
                     with_boss=with_boss)
    return {"s": float(z.get("s", 0)), "ox": float(z.get("ox", 0)), "oy": float(z.get("oy", 0)),
            "pts": {p["name"]: (p["x"], p["y"]) for p in ps},
            "q": q, "inl": int(inl), "tag": use_tag}


SAFE_MARGIN = 26          # 拖拽起点距可点区边框的最小距离
BLOB_CLEAR = 12.0         # 起点离图标边缘的最小净空（px），图标命中区常比视觉大，要留量
DRAG_TRIES = 3
MOVE_MIN = 8.0            # 位移小于该值判定「这次拖拽被吃掉了」

# ★ F304（2026-12-16 15:36 老板「最北边幻兽域·阿玛尔蒂亚传送点不会传送，之前修过又出现」）：
#   12-16 15:14 真机实测阿玛尔蒂亚连跑 3 次全失败（337.2s），日志只有
#   `[goto] 第N次拖不进视野`，一个锚点/面板都没走到。根因两条，都在 bring_in_view：
#   ① 单步拖拽被硬限 300px，PAN_GAIN=0.627 折算后内容只走 ~188px/次；工作档 s≈1.155 视野窄，
#      目标常在数千像素外，10 轮上限 3000px 永远够不着 → 每轮都在"拖一点→配准掉线→再拖"。
#   ② stall 自愈无条件 aa_ui.escape_layer → 判到 bigmap 就按 M 关图 → 工作档缩放、
#      已拖进度（best 置 None）全部作废；重开图回到第 11 档又配不过（过渡帧），
#      ensure_map 再自愈关一次图，M 键来回抖成开关，10 轮全耗在关图重开上。
#   改法：单步上限放宽到 DRAG_STEP_MAX（终点仍落在 CLICK 内），
#         大地图内挪不动时不再关图，改成"降宽视野档继续拖"，拖近后再回升工作档精锚。
DRAG_STEP_MAX = 700.0     # 单次拖拽位移上限（原写死 300）
DRAG_WIDE_NOTCH = 2       # 拖不动时下滚的格数（下滚 = 视野变宽，s 变大）
DRAG_RESTORE_R = 420.0    # 目标进到这个半径内就回升工作档，保证锚定用清晰档
STALL_HEAL_MAX = 6        # 单次 bring_in_view 内允许的自愈次数（降宽档/回升档各算一次）
# ★ F361 回退开关（2026-12-21）：设 FLY_R6_NO_F361=1 即回到 F361 之前的自愈路径
#   （不复用 _to_wide 的帧、拖不动仍要连错两次才自愈），用于同场景 A/B 对比与线上救急。
F361_ON = os.environ.get("FLY_R6_NO_F361", "") not in ("1", "true", "True", "on", "yes")


def _shot(tag):
    """客户区截图；失败返回 None（不让安全选点逻辑把主流程搞崩）。"""
    try:
        import reg_g2
        return reg_g2.shot_now(tag)
    except Exception:
        return None


def _energy(shot, x, y, r=26):
    """局部梯度能量：图标/文字/描边处高，纯地形低。"""
    h, w = shot.shape[:2]
    x0, y0 = max(0, int(x - r)), max(0, int(y - r))
    x1, y1 = min(w, int(x + r)), min(h, int(y + r))
    if x1 - x0 < 8 or y1 - y0 < 8:
        return 1e9
    g = cv2.cvtColor(shot[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    return float(np.mean(np.abs(gx) + np.abs(gy)))


def _blob_gap(bl, x, y):
    """到最近图标边缘的净空。金色 BOSS 挑战图标、传送门图标都在这份 blob 表里。"""
    best = 1e9
    for b in bl:
        r = max(b["w"], b["h"]) / 2.0
        d = math.hypot(b["x"] - x, b["y"] - y) - r
        if d < best:
            best = d
    return best


def pick_start(shot, bl, bx, by, mx, my, want=6):
    """选一个「按下去不会点到图标」的拖拽起点。

    判据顺序：先在基点周围环形撒点 -> 离所有图标留够净空 -> 局部梯度能量低 -> 终点也在可点区内。
    不依赖语义识别（不需要知道哪个图标是 BOSS/传送门），只依赖现有色块表 + 梯度能量。
    """
    cands = []
    for rad in (0, 40, 80, 120):
        for ang in range(0, 360, 30):
            a = math.radians(ang)
            x, y = bx + rad * math.cos(a), by + rad * math.sin(a)
            if not in_box(x, y, SAFE_MARGIN):
                continue
            if not in_box(x + mx, y + my, SAFE_MARGIN):
                continue
            cands.append({"x": x, "y": y, "gap": _blob_gap(bl, x, y)})
    if not cands:
        return []
    clean = [c for c in cands if c["gap"] >= BLOB_CLEAR]
    pool = clean or cands
    for c in pool:
        c["e"] = _energy(shot, c["x"], c["y"])
    # 净空优先（>90 视为同样安全，不再拉开差距），能量次之
    pool.sort(key=lambda c: (-min(c["gap"], 90.0), c["e"]))
    return pool[:want]


def _phase(a, b, rect=None):
    """相位相关求地图内容实际位移（客户区坐标，px）。"""
    x0, y0, x1, y1 = rect or BOX
    h, w = a.shape[:2]
    x1, y1 = min(x1, w), min(y1, h)
    if x1 - x0 < 32 or y1 - y0 < 32 or a.shape != b.shape:
        return 0.0, 0.0
    sc = 0.25
    ga = cv2.resize(cv2.cvtColor(a[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY), None, fx=sc, fy=sc)
    gb = cv2.resize(cv2.cvtColor(b[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY), None, fx=sc, fy=sc)
    try:
        (px, py), _ = cv2.phaseCorrelate(np.float32(ga) / 255.0, np.float32(gb) / 255.0)
    except Exception:
        return 0.0, 0.0
    return px / sc, py / sc


def wait_moved(shot0, deadline=0.95, gap=0.06, min_move=MOVE_MIN):
    """拖完别固定睡 0.95s：轮询「地图真的动了没」，动了立刻返回。

    返回 (moved, (dx, dy))；没动说明这次按下被图标/浮层吃掉了，上层可以立刻换点重拖。
    """
    t0 = time.time()
    got = (0.0, 0.0)
    while True:
        s1 = _shot("dragp")
        if s1 is not None and shot0 is not None and s1.shape == shot0.shape:
            got = _phase(shot0, s1)
            if math.hypot(got[0], got[1]) >= min_move:
                return True, got
        if time.time() - t0 >= deadline:
            return False, got
        time.sleep(gap)


def drag_map(dx, dy):
    """平移地图。起点必须落在非交互处：点中图标/传送门/BOSS 图标这次拖拽就废了。

    做法不是「识别图标后猜空处」，而是直接用地图色块表算净空 + 梯度能量选点；
    拖完立刻用相位相关验证是否真的移动，没动就换下一个候选点重拖（每次 ~0.2s），
    不再靠上层 stall 判定 → ESC → 重开图（那条路要几十秒）。
    """
    n = max(abs(dx), abs(dy)) or 1.0
    ux, uy = dx / n, dy / n
    cx, cy = center()
    mx, my = dx / PAN_GAIN, dy / PAN_GAIN
    bx, by = cx - ux * 210, cy - uy * 210

    shot0 = _shot("drag0")
    cands, bl_n = [], 0
    if shot0 is not None:
        try:
            bl, _ = blobs(shot0)
            bl_n = len(bl)
            cands = pick_start(shot0, bl, bx, by, mx, my)
        except Exception:
            cands = []
    if not cands:
        cands = [{"x": bx, "y": by, "gap": None, "e": None}]

    info = {"blobs": bl_n, "tries": []}
    for i, c in enumerate(cands[:DRAG_TRIES]):
        # ★ F441：起点、终点都先钳进「客户区内留 8px」，再换算屏幕坐标注入。
        #   截图坐标 == 客户区坐标，在这一层钳最直观；F.mouse_drag 里还有同一口径的一层
        #   守门（覆盖其它调用点），两层都幂等，不会互相打架。
        #   钳完位移太短（< DRAG_MIN_PX）就跳过这一下：拖了也几乎不动，还可能被游戏当成点击。
        px1, py1 = c["x"], c["y"]
        px2, py2 = c["x"] + mx, c["y"] + my
        try:
            px1, py1 = F._clamp_client_pt(px1, py1)
            px2, py2 = F._clamp_client_pt(px2, py2)
        except Exception:
            pass
        if math.hypot(px2 - px1, py2 - py1) < DRAG_MIN_PX:
            info["tries"].append([i, round(c["x"]), round(c["y"]),
                                  None if c["gap"] is None else round(c["gap"], 1),
                                  0.0, 0.0, False])
            continue
        x1, y1 = F.shot_to_screen(px1, py1, space="client")
        x2, y2 = F.shot_to_screen(px2, py2, space="client")
        F.mouse_drag(x1, y1, x2, y2, steps=18, hold=0.12)
        moved, got = wait_moved(shot0)
        info["tries"].append([i, round(c["x"]), round(c["y"]),
                              None if c["gap"] is None else round(c["gap"], 1),
                              round(got[0], 1), round(got[1], 1), moved])
        if moved:
            info["moved"] = True
            info["start"] = (round(c["x"]), round(c["y"]))
            info["disp"] = (round(got[0], 1), round(got[1], 1))
            info["pick"] = i
            return info
    info["moved"] = False
    return info


def _to_wide(zone, tag, rec=None, notch=None, log=None):
    """F304：在大地图内把视野降到宽档（下滚），**不关图**。

    原来的 stall 自愈走 aa_ui.escape_layer，判到 bigmap 就按 M —— 而 M 在大地图里是
    "关图"，一按就把工作档缩放和已拖进度全废掉，重开图又要重新配准、重新滚档，
    阿玛尔蒂亚 15:14 的 10 轮空转就是这么来的。这里只滚轮改视野，图层不动。

    ★ F361（2026-12-21）：返回值从 (ok, s) 扩成 (ok, s, st)，把这次配准的完整结果一起
      交出去。它在滚轮之后、且中间没有任何拖拽/点击，就是一张稳定的静止帧 ——
      bring_in_view 可以直接接管当本轮结果，不必下一轮开头再拍一张（省 1 次 see）。
    """
    notch = DRAG_WIDE_NOTCH if notch is None else notch
    try:
        cursor_center()
        mapsafe.wheel_slow(notch, up=False, gap=0.13)
        time.sleep(0.35)
    except Exception as e:
        if rec is not None:
            rec.setdefault("wide", []).append(["wheel_fail", repr(e)])
        return False, None, None
    st = see(zone, "%s_wide" % tag, settle=True, settle_min=mapsafe.SETTLE_MIN_DRAG, log=log)
    if rec is not None:
        rec.setdefault("wide", []).append(
            ["ok" if st else "see_fail", round(float(st["s"]), 4) if st else None])
    if not st:
        return False, None, None
    return True, float(st["s"]), st


def _wide_heal(zone, tag, rec=None):
    """F304：stall 自愈第一步——只有确认"在大地图里且目标没进框"时才降宽视野。

    返回 (ok, st)：ok=True 表示已降档且配准成功，调用方直接 continue 继续拖；
    ok=False 表示当前不是稳定的大地图（真浮层/过渡帧），交给原来的 escape_layer 老路。
    ★ F361（2026-12-21）：st 为降宽后那张配准结果，调用方接管可省一次重复 see。
    """
    st = None
    try:
        st = mapsafe.map_state("%s_st" % tag)
    except Exception:
        st = None
    if st is not True:
        if rec is not None:
            rec.setdefault("heal", []).append(["not_bigmap", st])
        return False, None
    ok, s_w, st_w = _to_wide(zone, tag, rec)
    if rec is not None:
        rec.setdefault("heal", []).append(["wide" if ok else "wide_fail", s_w])
    return bool(ok), (st_w if ok else None)


def bring_in_view(zone, want, tag, rec, tries=12, with_boss=False):
    """闭环把目标挪进可点区：先试图平移；平移拖不动（默认档不允许拖动地图）就先缩小再拖。

    收敛目标不是「进可点区就算完」—— 贴边的话预测误差会被放大到百像素级，
    门禁直接判无图标（2026-12-05 实测两门 dist≈135 全因此）。所以优先拖到画面中心
    CENTRE_R 内；真拖不动（地图边界/浮层）才退回可点区内的最好结果，保证不丢试一次的机会。
    """
    cx, cy = center()
    stall, zoomed = 0, 0
    best = None            # (距中心距离, st)：可点区内最好的一次，兜底返回
    # ★ F361（2026-12-21）：拖不动自愈段省掉重复配准（实测该段 11 次 see / 31.0s 是最大单点）。
    #   _pend_st：_wide_heal 里的 _to_wide 已经 settle 过并拿到完整 st（含 pts/s），
    #   直接接管当本轮结果，不再在下一轮开头重拍一次。安全性：那张 st 就在滚轮之后、
    #   中间没有任何拖拽/点击，与下一轮 see 同档同位 —— 不是 F360 那种跨缩放档 carry。
    #   同场景 A/B 实测（靶子幽湾白陵·简易节点 3402px，动作序列完全一致）：
    #     开：bring_in_view 29.4s / see 6 次 10.6s / 复用 1 次 / 最终距中心 34.8px
    #     关：bring_in_view 31.1s / see 7 次 12.6s / 复用 0 次 / 最终距中心 34.3px
    #   → 省 1 次配准约 1.7s，收敛结果一致。
    #   回退：环境变量 FLY_R6_NO_F361=1。
    #   （原设计的"拖一次失败就快速进自愈 fast_heal"已实测为负优化并删除，见下方注释）
    _pend_st = None
    _see_n, _see_t = 0, 0.0
    for k in range(tries):
        if _pend_st is not None and F361_ON:
            st, _pend_st = _pend_st, None
            rec.setdefault("reuse", []).append([k, round(float(st["s"]), 4)])
        else:
            _t0 = time.time()
            st = see(zone, "%s_%d" % (tag, k), with_boss=with_boss,
                     settle=True, settle_min=mapsafe.SETTLE_MIN_DRAG)
            _see_t += time.time() - _t0
            _see_n += 1
        rec["see_n"], rec["see_t"] = _see_n, round(_see_t, 1)
        if not st:
            if not mapsafe.ensure_map(zone, "%s_r%d" % (tag, k)):
                return None
            cursor_center()
            continue
        if want not in st["pts"]:
            return None
        px, py = st["pts"][want]
        rec.setdefault("trace", []).append([round(st["s"], 2), int(px), int(py)])
        d_c = math.hypot(px - cx, py - cy)
        # ★ F335（2026-12-18）：回升工作档必须排在「进中心即交付」之前，否则永不执行。
        #   F304 把这段写在 CENTRE_R=200 的 return 之后 → 目标一旦被拖进 200px 就直接交付，
        #   回升分支轮不到，于是用宽档 s≈0.9367 去锚定：图标同比缩到 0.81 倍，
        #   tp_map.SCALES(0.85/1.0/1.15) 与 SCALES_WIDE 都接不住 → 锚定全灭 → kind=none 点空地。
        #   12-18 11:30 失锁兜底实证：ready 帧 (799,444) 是空白沙地，d_c 仅 6.7px 却被判交付。
        # ★ F304：宽档拖近后回升工作档，保证点击前用清晰档锚定（宽档图标小，模板易漏锚）。
        #   只在已经接近中心时回升，避免"刚放大目标又跑出框"的来回抖动。
        if (in_box(px, py, 30) and d_c <= DRAG_RESTORE_R
                and not zoom_work.at_work(st["s"]) and zoomed < 4):
            _zw = None
            try:
                _zw = zoom_work.to_work(zone, "%s_zw%d" % (tag, k))
            except Exception as _e:
                rec.setdefault("restore_err", []).append(repr(_e))
            rec.setdefault("restore", []).append(
                [round(st["s"], 4), None if _zw is None else round(float(_zw), 4)])
            stall = 0
            zoomed += 1
            best = None
            continue
        if in_box(px, py, 30):
            if best is None or d_c < best[0]:
                best = (d_c, st)
            if d_c <= CENTRE_R:
                rec["centre"] = round(d_c, 1)
                return st
        dx, dy = cx - px, cy - py
        n = max(abs(dx), abs(dy))
        # F304：单步上限 300 → DRAG_STEP_MAX。300px 拖拽经 PAN_GAIN 折算只走 ~188px 内容，
        #   工作档窄视野下目标常在三五千像素外，10 轮永远够不着（阿玛尔蒂亚 337s 全耗在这）。
        k2 = min(1.0, DRAG_STEP_MAX / n)
        before = (st["ox"], st["oy"])
        dg = drag_map(dx * k2, dy * k2)
        rec.setdefault("drag", []).append(dg)
        if not dg.get("moved"):
            # 三个候选起点都没拖动：大概率撞地图边界或被浮层吃掉，不必再花一次配准去确认
            stall += 1
            # ★ F361-b 已作废（2026-12-21 15:06 同场景 A/B 实测回滚）：
            #   曾把"一次 drag_map moved=False 且 tries 列表没凑满 DRAG_TRIES"也当硬拖不动，
            #   直接 stall=2 提前自愈。实测同一靶子（幽湾白陵·简易节点 3402px）：
            #     放宽版 bring_in_view 37.0s / 自愈 2 次 / 最终距中心 184.8px（未达锚定标准）
            #     老路径    bring_in_view 31.3s / 自愈 1 次 / 最终距中心 34.8px
            #   —— 提前自愈会多降一档，视野被过度缩小、收敛精度反而变差，是负优化，删掉。
            #   真机 pick_start 常只给 1 个净空候选，单次失败不足以证明撞边界。
            if stall >= 2:
                if zoomed >= STALL_HEAL_MAX:
                    rec["error"] = "平移始终无效"
                    return None
                # ★ F304：先认图层，再决定怎么清。
                #   确在大地图里挪不动 = 工作档窄视野 + 目标太远，不是浮层；
                #   原来无条件 escape_layer，判到 bigmap 就按 M 关图 → 缩放与进度全废。
                _wh_ok, _wh_st = _wide_heal(zone, "%s_w%d" % (tag, k), rec)
                if _wh_ok:
                    best = None
                    stall = 0
                    zoomed += 1
                    _pend_st = _wh_st      # ★ F361：接管降宽后已算出的配准结果
                    continue
                aa_ui.escape_layer("%s_clear%d" % (tag, k))
                time.sleep(0.9)
                rec.setdefault("dismiss", []).append(k)
                best = None                  # 重开图后视野已重置，旧结果作废
                if not mapsafe.ensure_map(zone, "%s_e%d" % (tag, k)):
                    return None
                stall = 0
                zoomed += 1
            continue
        st2 = see(zone, "%s_m%d" % (tag, k), with_boss=with_boss,
                  settle=True, settle_min=mapsafe.SETTLE_MIN_DRAG)
        if not st2:
            continue
        mx = abs(st2["ox"] - before[0])
        my = abs(st2["oy"] - before[1])
        rec.setdefault("moved", []).append([round(mx, 1), round(my, 1)])
        if mx + my < 8:
            stall += 1
        else:
            stall = 0
        if stall >= 2:
            # 拖不动/滚不动：以前一律当"浮层吃掉输入"，ESC 清层再重开图。
            # ★ F304：先认图层——在大地图里拖不动通常是拖到地图边界或目标太远，
            #   这时关图重开等于把已拖进度清零（阿玛尔蒂亚就是被这条锁死在原地）。
            if zoomed >= STALL_HEAL_MAX:
                rec["error"] = "平移始终无效"
                return None
            _wh_ok, _wh_st = _wide_heal(zone, "%s_w%d" % (tag, k), rec)
            if _wh_ok:
                best = None
                stall = 0
                zoomed += 1
                _pend_st = _wh_st          # ★ F361：接管降宽后已算出的配准结果
                continue
            aa_ui.escape_layer("%s_clear%d" % (tag, k))
            time.sleep(0.9)
            rec.setdefault("dismiss", []).append(k)
            best = None                      # 重开图后视野已重置，旧结果作废
            if not mapsafe.ensure_map(zone, "%s_e%d" % (tag, k)):
                return None
            stall = 0
            zoomed += 1
            continue
    if best is not None:
        rec["centre_fail"] = round(best[0], 1)
        rec["centre_fallback"] = True
        return best[1]
    return None


def click_node(x, y):
    F.click_shot(int(round(x)), int(round(y)), hold=0.06, space="client")
    best = None
    for _ in range(6):
        time.sleep(0.5)
        p = os.path.join(TMP, "r6_btn.jpg")
        F._shot(p, client=True)
        b = TT.find_teleport_btn(tp_map.imread(p))
        if b:
            if best is None or b[0] > best[0]:
                best = b
            if b[0] >= BTN_OK:
                return b
    return None


def _toast(msg, sub=""):
    """右下角提示（F77：不抢游戏焦点、不遮画面）；提示失败不许影响主流程。"""
    try:
        import toast
        toast.notify(msg, sec=15, sub=sub)
    except Exception as e:
        print("toast 失败", e, flush=True)


def verify(zone, tag, want):
    time.sleep(1.0)
    # v34 修正元组坑：ensure_map 返回 (bool, z)，`if not ensure_map(...)` 对非空元组
    # 恒为 False —— 落地后开图失败也会被当成成功，然后拿旧画面判「没对上」。
    okm, _z = mapsafe.ensure_map(zone, tag)
    if not okm:
        return None
    st = see(zone, tag + "v")      # ensure_map 内部已做淡入稳定等待（F86）
    if not st:
        return None
    cx, cy = center()
    nm, p = min(st["pts"].items(), key=lambda kv: (kv[1][0] - cx) ** 2 + (kv[1][1] - cy) ** 2)
    return {"nearest": nm, "dist": round(((p[0] - cx) ** 2 + (p[1] - cy) ** 2) ** 0.5, 1),
            "match": nm == want, "s": round(st["s"], 3)}


def main():
    # ── F236（2026-12-10 老板「F10 强制关闭没用」）：本脚本是独立进程，自己挂 F10 守护 ──
    #   旧口径全库只有 fly_sweep.py:main 启动 panic-watch（外部审计断点 B1），
    #   环扫期间按 F10 零反应。失败只告警，不阻断扫描。
    try:
        F.start_panic_watch()
    except Exception as _e:                  # noqa: BLE001
        print("[warn] F10 急停守护启动失败（不影响本次扫描）: %s" % _e, flush=True)
    zone = sys.argv[1] if len(sys.argv) > 1 else "fls"
    only = sys.argv[2:] if len(sys.argv) > 2 else None
    hwnd = F.find_hwnd()
    F.lock_window(hwnd)
    F.activate(hwnd, 1.2)

    names = [t["name"] for t in truth(zone)["teleports"]]
    todo = list(only) if only else list(names)
    recs, done = [], []
    okm, _z = mapsafe.ensure_map(zone, "boot")
    if not okm:
        print("开图失败", flush=True)
        _toast("扫图开图失败，请看一眼游戏窗口", "ensure_map(boot) 返回 False")
        return 2
    cx, cy = center()

    step = 0
    while todo and step < 40:
        step += 1
        st = see(zone, "s%d" % step)
        if not st:
            if not mapsafe.ensure_map(zone, "s%d" % step):
                break
            st = see(zone, "s%d" % step)
            if not st:
                break
        near = [(nm, st["pts"][nm]) for nm in todo if nm in st["pts"]]
        if not near:
            break
        nm, p = min(near, key=lambda kv: (kv[1][0] - cx) ** 2 + (kv[1][1] - cy) ** 2)
        rec = {"name": nm, "step": step, "s0": round(st["s"], 3)}
        st = bring_in_view(zone, nm, "t%d" % step, rec)
        if not st:
            rec.setdefault("error", "无法把目标挪进视野")
            recs.append(rec)
            todo.remove(nm)
            print("PAN FAIL", nm, rec.get("error"), flush=True)
            continue
        px, py = st["pts"][nm]
        # v34（2026-12-07 10:05）：旧写法是「s<S_MIN=1.20 就上滚 2 格放大」，
        #   而工作档 s=1.15516 天生低于 1.20 → 每次刚缩到工作档就被自己放大回去，
        #   还把 tp_goto 的缩档结果整个抵消。现在滚轮动作只有一处口径：zoom_work 工作档。
        if not zoom_work.at_work(st["s"]):
            say = lambda s: print(s, flush=True)
            s2 = zoom_work.to_work(zone, "z%d" % step, say=say)
            st = see(zone, "z%d_after" % step, settle=True,
                     settle_min=mapsafe.SETTLE_MIN_DRAG) or st
            px, py = st["pts"][nm]
            rec["work_s"] = round(s2, 5) if s2 else None
            if st["s"] < S_MIN:
                rec.setdefault("error", "回工作档后仍偏宽 s=%.3f" % st["s"])
                recs.append(rec)
                todo.remove(nm)
                print("ZOOM FAIL", nm, flush=True)
                continue
            if not in_box(px, py):
                rec.setdefault("error", "回工作档后出框")
                recs.append(rec)
                todo.remove(nm)
                print("ZOOM FAIL", nm, flush=True)
                continue
        rec["s"] = round(st["s"], 3)
        rec["pred"] = [int(round(px)), int(round(py))]
        b = click_node(px, py)
        if not b:
            rec["error"] = "点不开节点"
            recs.append(rec)
            todo.remove(nm)
            print("CLICK FAIL", nm, rec["pred"], rec["s"], flush=True)
            # v24：点不开节点多半是浮层/详情面板吃掉了点击，先认界面再退一层
            aa_ui.escape_layer("cf%d" % step)
            time.sleep(0.9)
            mapsafe.ensure_map(zone, "cf%d" % step)
            continue
        rec["btn"] = [round(b[0], 3), int(b[2]), int(b[3])]
        F.click_shot(int(b[2]), int(b[3]), hold=0.06, space="client")
        time.sleep(3.2)
        # 传送切场景同样是渐变：3.2s 只是个下限，再等画面稳定才判「还在不在图上」。
        mapsafe.settle("g%d" % step, min_wait=mapsafe.SETTLE_MIN_DRAG)
        if mapsafe.sift(zone, "g%d" % step)[0] >= mapsafe.INL_OK:
            rec["error"] = "点了传送仍在图上"
            F.tap(VK_M)
            time.sleep(1.2)
            recs.append(rec)
            todo.remove(nm)
            print("TP FAIL", nm, flush=True)
            continue
        pos = F.read_pos(timeout=6.0)
        rec["pos"] = [round(pos.x), round(pos.y)] if pos else None
        v = verify(zone, "v%d" % step, nm)
        rec["verify"] = v
        rec["ok"] = bool(v and v.get("match"))
        recs.append(rec)
        todo.remove(nm)
        if rec["ok"]:
            done.append(nm)
        print("[%d] %s %s %s" % (step, nm, "OK" if rec["ok"] else "FAIL", v), flush=True)

    jp = os.path.join(MARK, "tp_ring_%s.json" % zone)
    json.dump({"zone": zone, "done": done, "left": todo, "records": recs},
              open(jp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("完成 %d/%d 剩余 %d -> %s" % (len(done), len(todo) + len(done), len(todo), jp), flush=True)
    # 2026-12-07 10:05 老板要求：跑完必须弹提醒，别让人盯终端猜跑没跑完。
    _toast("扫图完成 %d/%d，剩余 %d" % (len(done), len(todo) + len(done), len(todo)),
           "明细 %s" % os.path.basename(jp))
    return 0


if __name__ == "__main__":
    sys.exit(main())
