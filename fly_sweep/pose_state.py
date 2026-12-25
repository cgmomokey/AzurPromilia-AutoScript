# -*- coding: utf-8 -*-
"""人物姿态判定 F126（2026-12-08 老板要求，优先级高）

老板要求：判定「人物骑乘陆地坐骑 / 骑乘飞行坐骑 / 走路姿态」三态，并写进日志台账。

---- 实测定标（2026-12-08 00:35~00:48 真机 AzurPromilia 1600x900，全部当场抓帧）----
硬判据：**右下角圆形技能槽数量**
  · 走路/站立：圆槽 3~4 个（Shift / Q / E / R）
  · 骑乘（含飞行）：圆槽 0 个（Q、R 槽被坐骑键位替换）
  样本 7/7 判对：pose_t0_walk / pose_t2 / exp_a_walk / exp_c_after → walk；
                pose_t1 / pose_t3 / exp_b_fast2 → ride；另有 land_a/b/c 三帧同样 0 槽。
  说明：lab/bsm_mount.detect_mount_state 在本机 7 张样本里错判 1 张（exp_b_fast2 判 False），
        所以本模块不复用它，直接用圆槽计数。

软判据（骑乘细分 陆地坐骑 / 飞行坐骑）：**当前无法用视觉定标**
  · 试过 frame_metrics 的 blue / ground / lowgrad：与姿态无相关性
    （walk 的 pose_t2 blue=0.690 比 ride 的 pose_t1 blue=0.684 还高），不可用。
  · 真机按键实测：T 是二态上下坐骑（地面走路 →T→ 骑乘离地 →T→ 回走路），
    Space 单按/长按 1.5s 画面基本不变，Ctrl / C 长按也不落地。
  · 因此细分目前走**按键契约 + 状态记忆**，视觉定标等老板给一份陆地坐骑样本再补。

冲突记录（等老板裁决，不自行挑一个执行）：
  老板口径「按 tt 两下是飞行」与真机实测不一致 —— 实测两次 T 是回到走路态（圆槽 3~4）。
  本模块两种口径都兼容：
    · T_TAP_FOR_FLY = 2 时，连续两次 T 会被当成 fly 契约；
    · 视觉一旦判到走路（圆槽回来），契约立刻作废，以视觉为准。

---- v47 修正（2026-12-08 01:2x，老板纠正 + 真机重测）----
上面「Space 单按/长按画面基本不变」的早期观察只对**单按一下**成立，不是全部结论：
真机重测（脚本 space_three.py / space_three_edge.py）确认走路态**连按 3 下空格**召唤坐骑，
**连按 2 下只跳不召唤**。间隔 0.08~0.45s 全成功，0.55s 起失效 → 写死
`SPACE_TAP_N = 3` / `SPACE_HOLD = 0.06` / `SPACE_GAP = 0.15`。
召唤到飞行或陆地坐骑是随机的，所以每次召唤完都要 `can_fly()` 复检。
`ensure_fly()` 同时改成多轮重试（不能飞 → T 取消 → 走路 → 空格×3 → 复检，最多 max_try 轮），
并接到传送后流程 `tp_teleport.safe_after_tp()` 的落地检定里（F128）。

---- v48 底层动作契约（2026-12-08 老板补充，**底层判定标准，永久生效**）----
老板原话口径：空格同一个键，在三种姿态下是三个不同动作，禁止再用"空格=召唤坐骑"这种单义口径写代码。
判定表（VK_SPACE = 空格）：

  当前姿态        按 1 下                       按 2 下                              按 3 下
  走路 WALK       跳起来（无坐骑）               跳起来 + 切/召唤飞行坐骑起飞          召唤坐骑起飞（v47 定标，随机飞行/陆行）
  陆行坐骑 LAND   跳起来                         跳起来 + 切换飞行坐骑起飞              **也是起飞**（v49 补，原写"—"是漏的）
  飞行坐骑 FLY    上升                           上升（继续持续升空）                   **连升 3 下**（v49 补，原写"—"是漏的）

---- v49 修正（2026-12-09 老板当面纠正，**覆盖 v48 那两格"—"**）----
老板原话：**「陆行三下空格也是起飞，空中三下就升 3 下」**。
所以上表里 LAND 的按 3 下不是"无动作"，FLY 的按 3 下也不是"未知"：
  · 陆行坐骑：×2 是一次机会，×3 是第二次机会，两条都指向"起飞"，`switch_fly_mount()` 按 2→3 递进试；
  · 飞行坐骑：×N = 连升 N 下，掉高/贴地脱困直接用 `climb(3)`，不要再写成一串 `_hold(SPACE)`。
禁止再把"飞行态按三下空格"当异常/未知动作丢掉。

T 键（VK_T）：
  · 二态上下坐骑：走路 →T→ 骑乘，骑乘 →T→ 回走路（真机实测，见上 v47 段）。
  · 坐骑**不确定是飞行坐骑还是陆行坐骑**时，固定判定路径为：
      按 T 取消坐骑 → 复检确认回到走路 → 空格连按 3 下起飞。
  · 但陆行坐骑上**不必先按 T**：直接空格×2 就能跳起来切飞行坐骑起飞（v48 新增捷径，
    比"T 取消再重召唤"少一次姿态回退，是 ensure_fly 的首选路径）。

与 v47「连按 2 下只跳不召唤」的关系（两句都对，作用域不同，不冲突）：
  · v47 那句话说的是**走路态**：空格×2 只跳、没坐骑，要 ×3 才召唤坐骑；
  · v48 说的是**已骑陆行坐骑**：空格×2 = 跳起来切飞行坐骑，因此对陆行坐骑是有效起飞手段。

ensure_fly 落地优先级（v48）：
  1) 视觉检定已在可飞坐骑上 → 直接过；
  2) 坐在**陆行坐骑**（can_fly() 判不能飞）→ **先试空格×2 切飞行坐骑**（且允许原地重试）；
  3) 空格×2 后仍不能飞 → 按 T 取消 → 复检回走路 → 空格×3 重召唤（v47 原路径，保留兜底）；
  4) 每轮结束都必须 can_fly() 复检，"坐上坐骑"≠成功；
  5) 全流程真实步骤写进 steps / 日志，失败照实报，不假装成功。

用法：
  python pose_state.py probe        # 抓一帧判一次，打印结论
  python pose_state.py watch [秒]   # 连续判，姿态变化才打印（默认 20 秒）
"""
from __future__ import annotations

import json
import os
import sys
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

# ---- 定标参数（按画面高度等比缩放，基准 1600x900）----
SLOT_ROI_W = 0.40          # 右下角 ROI 宽 = 0.40 * 画面高
SLOT_ROI_H0 = 0.80         # 右下角 ROI 上沿 = 0.80 * 画面高
SLOT_R_MIN = 0.012         # 圆槽半径下限 = 0.012 * 画面高
SLOT_R_MAX = 0.028         # 圆槽半径上限 = 0.028 * 画面高
SLOT_MIN_DIST = 0.050      # 圆槽圆心最小间距 = 0.050 * 画面高
SLOT_HOUGH_P2 = 28         # HoughCircles 累加器阈值（实测 28 干净分开 4/3 与 0）
SLOT_WALK_MIN = 3          # ≥3 判走路（实测走路 3~4）
SLOT_RIDE_MAX = 1          # ≤1 判骑乘（实测骑乘 0，留 1 容错）

# ---- 姿态 ----
WALK = "walk"
FLY = "fly"
RIDE_LAND = "ride_land"
UNKNOWN = "unknown"

CN = {WALK: "走路姿态", FLY: "骑乘飞行坐骑", RIDE_LAND: "骑乘陆地坐骑", UNKNOWN: "未判定"}

# ---- 骑乘细分的默认值 ----
# 真机实测（2026-12-08）：本机坐骑 T 只在「走路 ↔ 飞行坐骑」之间切，上坐骑即带翼离地，
# 从没出现过贴地骑乘样本。所以无契约、无历史证据时，骑乘按飞行坐骑记。
# 若换成陆地坐骑，把这里改成 RIDE_LAND（或在骑乘贴地时抓一帧做视觉定标后由视觉决定）。
RIDING_DEFAULT = FLY

# ---- 按键契约 ----
T_TAP_FOR_FLY = 2          # 老板口径：按 T 两下 = 飞行（实测冲突，见模块头）
T_TWICE_SEC = 1.2          # s：两次 T 的间隔上限，超过就重新计数
DEBOUNCE_FRAMES = 2        # 连续几帧一致才切换（防单帧抖动）


def cn(kind):
    """姿态中文名"""
    return CN.get(kind, kind)


def count_slots(img):
    """右下角圆形技能槽数量。走路 3~4，骑乘 0。"""
    if img is None:
        return -1
    h, w = img.shape[:2]
    x1 = max(0, int(w - SLOT_ROI_W * h))
    y1 = max(0, int(SLOT_ROI_H0 * h))
    roi = img[y1:h, x1:w]
    if roi.size == 0:
        return -1
    g = cv2.medianBlur(cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY), 5)
    c = cv2.HoughCircles(g, cv2.HOUGH_GRADIENT, dp=1.2, minDist=max(1, int(SLOT_MIN_DIST * h)),
                         param1=90, param2=SLOT_HOUGH_P2,
                         minRadius=max(2, int(SLOT_R_MIN * h)),
                         maxRadius=max(3, int(SLOT_R_MAX * h)))
    return 0 if c is None else int(c.shape[1])


def detect(img):
    """纯视觉判定：返回 dict(kind=walk/ride/unknown, mounted, slots)
    视觉只分「走路」与「骑乘」，骑乘内部的飞行/陆地细分由 PoseTracker 结合按键契约给出。"""
    n = count_slots(img)
    if n < 0:
        return {"kind": UNKNOWN, "mounted": None, "slots": n}
    if n >= SLOT_WALK_MIN:
        return {"kind": WALK, "mounted": False, "slots": n}
    if n <= SLOT_RIDE_MAX:
        return {"kind": "ride", "mounted": True, "slots": n}
    return {"kind": UNKNOWN, "mounted": None, "slots": n}


class PoseTracker(object):
    """视觉 + 按键契约 + 去抖的姿态跟踪器。

    · 视觉判到走路 → 立刻回 walk，契约作废（硬判据优先，防止契约把人判飞）；
    · 视觉判到骑乘 → 契约说飞行就是 fly，否则沿用上次的细分；都没有就按 ride_land 记。
    """

    def __init__(self, on_change=None, verbose=True):
        self.on_change = on_change
        self.verbose = verbose
        self.kind = UNKNOWN
        self.mounted = None
        self.slots = -1
        self.src = ""
        self.t = 0.0
        self._cand = None
        self._cand_n = 0
        self._taps = []          # 近期 T 按下时刻
        self._fly_hint_t = 0.0   # 契约认定飞行的时间

    # ---- 按键契约 ----
    def note_tap(self, key="T", now=None):
        """记录一次姿态相关按键。T 连按 T_TAP_FOR_FLY 次 → 契约认定为飞行。"""
        now = time.time() if now is None else now
        k = str(key).upper()
        if k not in ("T", "0X54"):
            return
        self._taps = [t for t in self._taps if now - t <= T_TWICE_SEC]
        self._taps.append(now)
        if len(self._taps) >= T_TAP_FOR_FLY:
            self._fly_hint_t = now
            self._taps = []

    def contracted_fly(self, now=None):
        """契约窗口内是否认定飞行（T 连按 T_TAP_FOR_FLY 次）。"""
        now = time.time() if now is None else now
        return self._fly_hint_t > 0 and (now - self._fly_hint_t) <= 6.0

    # ---- 主判定 ----
    def update(self, img, now=None, src="vision"):
        now = time.time() if now is None else now
        raw = detect(img)
        kind = raw["kind"]

        if kind == WALK:
            self._taps = []
            self._fly_hint_t = 0.0
            target = WALK
        elif kind == "ride":
            if self.contracted_fly(now):
                target = FLY
                src = "contract"
            elif self.kind in (FLY, RIDE_LAND):
                target = self.kind
            else:
                target = RIDING_DEFAULT
        else:
            target = self.kind if self.kind != UNKNOWN else UNKNOWN

        if target == self._cand:
            self._cand_n += 1
        else:
            self._cand = target
            self._cand_n = 1

        if self._cand_n >= DEBOUNCE_FRAMES and target != self.kind:
            old = self.kind
            self.kind = target
            self.mounted = raw["mounted"] if raw["mounted"] is not None else self.mounted
            self.slots = raw["slots"]
            self.src = src
            self.t = now
            log_event(old, target, dict(raw, src=src))     # 落地 / 掉坐骑必须留痕
            if self.verbose:
                print("[pose] %s → %s（槽=%d, src=%s）" % (cn(old), cn(target), self.slots, src))
            if self.on_change:
                try:
                    self.on_change(self.snapshot())
                except Exception as e:
                    print("[pose] 回调异常:", e)
        else:
            self.slots = raw["slots"]
            if raw["mounted"] is not None:
                self.mounted = raw["mounted"]
        return self.snapshot()

    def snapshot(self):
        return {"pose": self.kind, "pose_cn": cn(self.kind), "mounted": self.mounted,
                "slots": self.slots, "src": self.src, "t": round(self.t, 3)}


_DEF = [None]


EVENT_LOG = os.path.join(HERE, "marks", "pose_events.jsonl")


def log_event(prev, cur, rec):
    """姿态切换留痕（F126）：marks/pose_events.jsonl 一行一条。
    落地/掉坐骑是扫图失效的前兆，事后必须能查出"哪一刻从飞行变成走路"。"""
    try:
        d = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "from": prev, "to": cur,
             "from_cn": cn(prev), "to_cn": cn(cur),
             "slots": rec.get("slots"), "src": rec.get("src")}
        os.makedirs(os.path.dirname(EVENT_LOG), exist_ok=True)
        with open(EVENT_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(d, ensure_ascii=False) + "\n")
    except Exception:
        pass


# ---- 召唤坐骑：空格连按（v47 真机定标，2026-12-08 01:2x）----
# 走路态**连按 3 下空格**才召唤坐骑；**两下只跳、不召唤**（旧「空格两下」口径已作废，见 FEATURES X08）。
# 实测间隔 0.08 / 0.10 / 0.15 / 0.20 / 0.28 / 0.35 / 0.40 / 0.45s 均出坐骑，0.55 / 0.70 / 1.00s 起失效
# → 间隔取 0.15s 居中；按住时长 0.06s（脚本 space_three.py / space_three_edge.py）。
SPACE_TAP_N = 3          # 召唤坐骑要连按几下空格
SPACE_HOLD = 0.06        # 每下按住时长（秒）
SPACE_GAP = 0.15         # 相邻两下间隔（秒）
SPACE_SETTLE = 1.4       # 按完等坐骑出现（秒）
TAP_CANCEL_HOLD = 0.06   # 按 T 取消坐骑的按住时长
TAP_CANCEL_WAIT = 1.6    # 按 T 后等姿势生效（秒）

# ---- 陆行坐骑 → 切飞行坐骑（v48 老板底层契约，2026-12-08）----
# 老板口径：**陆行坐骑状态下按 2 下空格 = 跳起来切换飞行坐骑起飞**（按 1 下只是跳）。
# 所以"坐在陆行坐骑上"不必先按 T 取消，直接空格×2 就能换成飞行坐骑，比回走路重召唤更快。
# 走路态的 ×3 仍是召唤口径（v47），两者作用域不同、不冲突（详见模块头 v48 段）。
MOUNT_SWITCH_TAP_N = 2       # 陆行坐骑上切飞行坐骑：先按几下（第 1 次机会）
MOUNT_SWITCH_TAP_MORE = 3    # ★ v49：2 下不成再补 3 下（老板 2026-12-09「陆行三下空格也是起飞」）
FLY_CLIMB_TAP_N = 3          # ★ v49：飞行态「空格×3 = 连升 3 下」默认下数
MOUNT_SWITCH_TRY = 2         # 空格×2 原地重试轮数（按键时机抖动时补一次）
MOUNT_SWITCH_SETTLE = 1.8    # 切飞行坐骑后等待时间（秒）

# ---- 能不能飞：行为探测 ----
VK_T = 0x54
VK_SPACE = 0x20
FLY_HOLD = 1.2           # 长按空格多久看升空
FLY_D_GROUND = -0.010    # 地面占比下降超过 1% 判确实升空
FLY_D_BLUE = 0.020       # 或天空占比上升超过 2%


def can_fly(seconds=FLY_HOLD, tap=True):
    """骑乘态长按空格看是否升空 —— 判这台坐骑能不能飞。

    老板口径（2026-12-08）：按 T 上的是"上一个骑乘的坐骑"，上次骑陆地坐骑就不会飞。
    真机实测：陆地坐骑长按空格，sky_state 的 ground 0.382 → 0.383（无升空）；
    飞行坐骑在空中的历史帧 blue≈0.68。所以"按空格后有没有升空"是可靠的行为判据，
    比视觉猜翅膀稳。
    返回 {"can_fly": bool|None, "before":{},"after":{}, "dg":float, "db":float, "why":str}
    """
    try:
        import sparkle_watch as sw
        import fly_sweep as F
    except Exception as e:
        return {"can_fly": None, "why": "依赖不可用: %s" % e}
    try:
        F.activate(F.find_hwnd())
        F.lock_window(F.find_hwnd())
    except Exception:
        pass
    img0 = sw.grab()
    if img0 is None:
        return {"can_fly": None, "why": "抓帧失败"}
    b0 = sw.sky_state(img0)
    if tap:
        try:
            F.tap(VK_SPACE, seconds)
        except Exception as e:
            return {"can_fly": None, "why": "按键失败: %s" % e}
    time.sleep(1.0)
    img1 = sw.grab()
    b1 = sw.sky_state(img1) if img1 is not None else b0
    dg = round(b1.get("ground", 0) - b0.get("ground", 0), 4)
    db = round(b1.get("blue", 0) - b0.get("blue", 0), 4)
    ok = (dg <= FLY_D_GROUND) or (db >= FLY_D_BLUE)
    why = "升空（地面-%0.3f / 天空+%0.3f）" % (-dg, db) if ok else \
          "没升空（地面%+0.3f / 天空%+0.3f）→ 这台坐骑不能飞" % (dg, db)
    return {"can_fly": ok, "before": b0, "after": b1, "dg": dg, "db": db, "why": why}


def _pose_settle(n=DEBOUNCE_FRAMES + 2, gap=0.10):
    """连续抓几帧再去抖，避免单帧 unknown 导致流程误判"""
    tr = tracker()
    snap = tr.snapshot()
    for _ in range(n):
        img = _grab()
        if img is None:
            break
        snap = tr.update(img)
        if snap.get("pose") not in (None, UNKNOWN):
            break
        time.sleep(gap)
    return snap


def summon_mount(taps=SPACE_TAP_N, hold=SPACE_HOLD, gap=SPACE_GAP, settle=SPACE_SETTLE):
    """走路态连按 taps 下空格召唤坐骑（v47 真机定标：3 下成立，2 下只跳不召唤）。

    只负责按键与等待，**不判断结果** —— 出没出坐骑、能不能飞由调用方复检。
    返回 {"taps","hold","gap","err"}。
    """
    out = {"taps": taps, "hold": hold, "gap": gap, "err": None}
    try:
        import fly_sweep as F
        for i in range(max(1, int(taps))):
            F.tap(VK_SPACE, hold)
            if i < int(taps) - 1:
                time.sleep(gap)
        time.sleep(settle)
    except Exception as e:
        out["err"] = str(e)
    return out


def climb(taps=FLY_CLIMB_TAP_N, hold=SPACE_HOLD, gap=SPACE_GAP, settle=0.8, log=None):
    """★ v49（老板 2026-12-09「空中三下就升 3 下」）：飞行坐骑上连按 N 下空格 = 连升 N 下。

    只负责按键与等待，**不判结果** —— 升没升起来由调用方复检高度/姿态。
    掉高、贴地、脱困统一走这里，不要各处再手写一串 `_hold(SPACE)`。
    返回 {"taps","hold","gap","err"}。
    """
    out = {"taps": int(taps), "hold": hold, "gap": gap, "err": None}
    try:
        import fly_sweep as F
    except Exception as e:
        out["err"] = str(e)
        return out
    try:
        for i in range(max(1, int(taps))):
            F.tap(VK_SPACE, hold)
            if i < int(taps) - 1:
                time.sleep(gap)
        time.sleep(settle)
    except Exception as e:
        out["err"] = str(e)
    if log is not None:
        try:
            log("飞行态 空格×%d → 连升 %d 下" % (out["taps"], out["taps"]))
        except Exception:
            pass
    return out


def switch_fly_mount(taps=MOUNT_SWITCH_TAP_N, tries=MOUNT_SWITCH_TRY,
                     hold=SPACE_HOLD, gap=SPACE_GAP, settle=MOUNT_SWITCH_SETTLE, log=None):
    """v48：坐在**陆行坐骑**上时，空格×2「跳起来切换飞行坐骑起飞」。

    老板底层契约（2026-12-08）：陆行坐骑 · 空格×1 = 跳；空格×2 = 跳起来切换飞行坐骑起飞。
    只负责按键，**结果由 can_fly() 复检**（视觉看不出陆地/飞行，见模块头软判据）。
    返回 {"taps","tries","steps":[],"ok":bool,"probe":{}}；ok=True 只代表 can_fly() 判能飞。
    """
    out = {"taps": taps, "tries": 0, "steps": [], "ok": False, "probe": None}

    def _log(m):
        try:
            print("[pose] " + str(m))
        except Exception:
            pass
        if log is not None:
            try:
                log(m)
            except Exception:
                pass

    try:
        import fly_sweep as F
    except Exception as e:
        out["steps"].append({"step": "依赖不可用", "err": str(e)})
        return out

    # ★ v49（老板 2026-12-09「陆行三下空格也是起飞」）：按键数按 2 → 3 递进试，
    #   先给 v48 的 ×2 一次机会，不成再补 ×3（老口径把 ×3 只写在走路召唤，陆行等于漏了一条路）。
    _seq = []
    for _n in (int(taps), MOUNT_SWITCH_TAP_MORE):
        if _n >= 1 and _n not in _seq:
            _seq.append(_n)
    out["tap_seq"] = _seq
    for i in range(max(1, int(tries))):
        out["tries"] = i + 1
        for _tn in _seq:
            out["taps"] = _tn
            try:
                for k in range(_tn):
                    F.tap(VK_SPACE, hold)
                    if k < _tn - 1:
                        time.sleep(gap)
            except Exception as e:
                out["steps"].append({"step": "空格×%d 按键失败" % _tn, "err": str(e)})
                return out
            time.sleep(settle)
            snap = _pose_settle()
            out["steps"].append({"step": "空格×%d 后姿态（第%d次）" % (_tn, i + 1),
                                 "pose": snap["pose"]})
            if snap["pose"] == WALK:
                # 空格把人跳下坐骑了 → 说明不是"陆行坐骑切飞行"的场景，交给走路×3 路径
                out["steps"].append({"step": "空格×%d 后退回走路，非陆行坐骑场景" % _tn})
                return out
            probe = can_fly()
            out["probe"] = {k: probe.get(k) for k in ("can_fly", "dg", "db", "why")}
            out["steps"].append({"step": "空格×%d 后能不能飞（第%d次）" % (_tn, i + 1),
                                 **out["probe"]})
            if probe.get("can_fly"):
                out["ok"] = True
                _log("陆行坐骑 → 空格×%d 起飞成功" % _tn)
                return out
    _log("陆行坐骑 → 空格×2/×3 试了 %d 轮仍不能飞，改走 T 取消重召唤" % out["tries"])
    return out


def _unsaddle():
    """按一次 T 取消坐骑，返回取消后的姿态快照与是否回到走路（取消后必须复检，不盲按空格）。"""
    try:
        import fly_sweep as F
        F.tap(VK_T, TAP_CANCEL_HOLD)
        time.sleep(TAP_CANCEL_WAIT)
    except Exception as e:
        return {"ok": False, "err": str(e), "pose": None}
    snap = _pose_settle()
    return {"ok": snap["pose"] == WALK, "err": None, "pose": snap["pose"], "snap": snap}


def ensure_fly(max_try=3, log=None):
    """保证骑的是**能飞**的坐骑（v47：空格三下 + 多轮重来）。

    一轮 = 检定姿态 → 已在坐骑上就先 `can_fly()`：能飞直接过
          → 不能飞：按 T 取消 → 复检回走路
          → 走路态连按 3 下空格召唤 → 复检姿态（出没出坐骑）+ `can_fly()`（能不能飞）
          → 能飞收工；新坐骑仍不能飞就按 T 取消，进入下一轮，最多 max_try 轮。

    ⚠ 召唤到的坐骑是随机的（飞行 / 陆地），所以每一轮都必须用 `can_fly()` 复检，
    不能"看到坐上坐骑"就当成功。每一步的真实结果原样写进 steps，不假装成功：
    `key_ok=False` 表示空格×3 也没召唤出坐骑（键位或时机不对，需要老板复测）。
    """
    def _log(m):
        try:
            print("[pose] " + str(m))
        except Exception:
            pass
        if log is not None:
            try:
                log(m)
            except Exception:
                pass

    out = {"steps": [], "ok": False, "key_ok": None, "tries": 0}
    for i in range(max(1, int(max_try))):
        out["tries"] = i + 1
        snap = _pose_settle()
        out["steps"].append({"step": "第%d轮检定" % (i + 1), "pose": snap["pose"]})

        if snap["pose"] == WALK:
            out["steps"].append({"step": "走路态 → 直接召唤坐骑"})
        else:
            probe = can_fly()
            out["steps"].append({"step": "当前坐骑能不能飞",
                                 **{k: probe.get(k) for k in ("can_fly", "dg", "db", "why")}})
            if probe.get("can_fly"):
                out["ok"] = True
                out["key_ok"] = True
                out["steps"].append({"step": "本来就能飞，不用换"})
                _log("本来就在能飞的坐骑上，无需换坐骑")
                return out

            # ★ v48 老板底层契约：坐在陆行坐骑上，空格×2 = 跳起来切换飞行坐骑起飞。
            #   优先走这条捷径（不用先 T 取消退回走路），失败才回到 v47 的 T 取消路径。
            sw = switch_fly_mount(log=log)
            out["steps"].append({"step": "陆行坐骑 → 空格×%d 切飞行坐骑" % sw["taps"],
                                 "ok": sw["ok"], "tries": sw["tries"], "probe": sw.get("probe")})
            if sw["ok"]:
                out["ok"] = True
                out["key_ok"] = True
                out["steps"].append({"step": "陆行坐骑切飞行成功（v48 捷径）"})
                return out

            # 快捷键没成 → v47 兜底：T 取消坐骑 → 复检回走路 → 空格×3 重召唤
            out["steps"].append({"step": "切飞行未成功 → 回到 v47 的 T 取消重召唤"})
            u = _unsaddle()
            out["steps"].append({"step": "按 T 取消不能飞的坐骑", "ok": u["ok"],
                                 "pose": u.get("pose"), "err": u.get("err")})
            if not u["ok"]:
                out["steps"].append({"step": "取消后没回到走路，本轮跳过（不盲按空格）"})
                continue

        # 走路态：连按 3 下空格召唤
        sm = summon_mount()
        out["steps"].append({"step": "走路+空格×%d 召唤" % sm["taps"],
                             "hold": sm["hold"], "gap": sm["gap"], "err": sm["err"]})
        if sm["err"]:
            return out
        snap = _pose_settle()
        out["steps"].append({"step": "召唤后姿态", "pose": snap["pose"]})
        if snap["pose"] == WALK:
            out["key_ok"] = False
            out["steps"].append({"step": "空格×%d 没召唤出坐骑" % sm["taps"]})
            continue

        probe2 = can_fly()
        out["steps"].append({"step": "新坐骑能不能飞",
                             **{k: probe2.get(k) for k in ("can_fly", "dg", "db", "why")}})
        out["key_ok"] = True
        if probe2.get("can_fly"):
            out["ok"] = True
            _log("空格×%d 召唤成功，且这台能飞" % sm["taps"])
            return out

        # 新坐骑不能飞 → 当场按 T 取消，下一轮从走路重来
        u2 = _unsaddle()
        out["steps"].append({"step": "新坐骑不能飞 → 按 T 取消重来", "ok": u2["ok"],
                             "pose": u2.get("pose"), "err": u2.get("err")})

    try:
        import toast
        toast.notify("没坐上飞行坐骑", sec=15,
                     sub="空格×%d 召唤 %d 轮未通过" % (SPACE_TAP_N, out["tries"]))
    except Exception:
        pass
    _log("ensure_fly 结束：未坐上能飞的坐骑（%d 轮）" % out["tries"])
    return out


def tracker():
    """进程内单例（sparkle_watch / fly_sweep 共用同一份姿态状态）"""
    if _DEF[0] is None:
        _DEF[0] = PoseTracker()
    return _DEF[0]


def current(img=None):
    """当前姿态快照；img=None 时自己抓一帧。抓不到就返回上一份快照。"""
    tr = tracker()
    if img is None:
        try:
            import sparkle_watch as sw
            img = sw.grab()
        except Exception:
            img = None
    if img is None:
        return tr.snapshot()
    return tr.update(img)


# ---- CLI ----
def _grab():
    try:
        import sparkle_watch as sw
        return sw.grab()
    except Exception as e:
        print("抓帧失败:", e)
        return None


def _main():
    args = sys.argv[1:]
    cmd = args[0] if args else "probe"
    if cmd == "probe":
        tr = PoseTracker(verbose=False)
        r = None
        for _ in range(DEBOUNCE_FRAMES + 1):     # 去抖需要连续几帧，单帧会得到「未判定」
            img = _grab()
            if img is None:
                return 2
            r = detect(img)
            snap = tr.update(img)
            time.sleep(0.08)
        print("视觉：槽=%d → %s" % (r["slots"], cn(r["kind"])))
        print("综合：", snap)
        return 0
    if cmd == "watch":
        sec = float(args[1]) if len(args) > 1 else 20.0
        tr = PoseTracker()
        t0 = time.time()
        while time.time() - t0 < sec:
            img = _grab()
            if img is not None:
                tr.update(img)
            time.sleep(0.5)
        print("结束：", tr.snapshot())
        return 0
    if cmd == "flyprobe":
        print("能不能飞：", can_fly())
        return 0
    if cmd == "ensurefly":
        n = 3
        if len(args) > 1:
            try:
                n = max(1, int(args[1]))
            except Exception:
                n = 3
        r = ensure_fly(max_try=n)
        for s in r["steps"]:
            print("  ", s)
        print("结论：ok=%s key_ok=%s 轮数=%s" % (r["ok"], r["key_ok"], r["tries"]))
        return 0 if r["ok"] else 3
    if cmd == "summon":
        print("空格×%d 召唤：" % SPACE_TAP_N, summon_mount())
        print("召唤后：", _pose_settle())
        return 0
    print("用法：python pose_state.py probe | watch [秒] | flyprobe | ensurefly [轮数] | summon")
    return 1


if __name__ == "__main__":
    sys.exit(_main())
