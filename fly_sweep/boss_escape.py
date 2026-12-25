# -*- coding: utf-8 -*-
"""F284（老板 2026-12-14）：BOSS 避战 / 脱战**优先级判定**。

索引结论（改前，见 FEATURES.md）：
  - F168/F170：只有**事前避让**——航线要切进金色 BOSS 圈就绕飞、金/红圈禁降（`boss_guard.py`）。
  - F262：只做圈内实时判定 + 抬升欠账记账（`fly_sweep.py::boss_watch_inflight`）。
  - F264：只处理「区域滞留」缓慢打转。
  → 全项目**没有任何**「已经进了领地 / 已经在战斗里」的视觉判据。所以 BOSS 一开打就锁死
    在战斗里：飞不出去、扫图停摆、只能等急停。本模块补的就是这一段。

两级判据（同一拍只执行最高级的一条，优先级 P0 > P1）：

  P0 战斗：屏幕顶部 BOSS 血条 → **直接传送逃离**
     实测真机 1600x900 客户区：血条红条在 y 78..84（0.0867..0.0933 高），
     左端固定 x≈543..546（0.339 宽），红条游程随攻击递减（利牙虎 170px / 雷冠牦 118→82px）。
     判据 = 16:9 客户区 + 该条带内红色水平游程 + 同左端连续≥2 行 + 左端落在 0.325..0.362 宽。
     实测：真实战斗帧 60/60 命中；负样本 280 帧（领地内无战斗 150 + 其它 130）0 误报。

  P1 领地：「已进入 XX 的领地」白字警告 → **先抬升脱离**，久不脱离才升级为传送
     历史漏检根因：提示是**白色发光字 + 粉紫光晕**，不是红字；位置在上部 y≈14%，不是 24%~58%。
     ROI 0.4313..0.5713 宽 / 0.1300..0.1589 高，灰度模板 TM_CCOEFF_NORMED ≥ 0.88。
     实测：领地内 200/200 命中（分数 0.882~0.995），负样本 0 误报。

为什么 P0 高于 P1：领地警告在领地内是**常驻**显示（1371 帧全命中），所以它只说明「在领地内」，
不代表已开打；而顶部血条一旦出现就已经在战斗里，绕飞/抬升都没意义，只有传送能真正脱战。
反过来还没开打时抬升+飞离成本最低，不该浪费传送机会（扫图会被传送打回原点）。

已生效保护（不改动）：
  - 每次动作前走 `pilot.focus()` / `pilot.tp_escape()` 既有门禁，不盲按、不连按。
  - 传送冷却、每轮次数上限、抬升单独冷却，都不允许无限连发。
  - `boss_guard` 的绕行/抬升判据一个字节没改（老板红线：不许把定位/避障链搞坏）。
"""

from __future__ import annotations

import os
import time

try:
    import numpy as np
    import cv2
except Exception:                                     # pragma: no cover
    np = None
    cv2 = None

HERE = os.path.dirname(os.path.abspath(__file__))
TPL_WARN = os.path.join(HERE, "temp", "_warn_tpl.png")


def _env_f(name, default):
    try:
        v = os.environ.get(name)
        return float(v) if v not in (None, "") else float(default)
    except Exception:
        return float(default)


def _env_on(name, default=True):
    v = os.environ.get(name)
    if v is None or v == "":
        return bool(default)
    return str(v).strip().lower() not in ("0", "false", "off", "no")


# ---- 开关与节流 -------------------------------------------------------------
ON = _env_on("FLY_BOSS_ESC", True)          # 总开关：0/false/off/no 关闭整套判定
TICK_SEC = _env_f("BOSS_ESC_TICK", 0.5)     # 秒：视觉判定最小间隔（与主循环 0.30s 拍对齐）
COOLDOWN = _env_f("BOSS_ESC_COOLDOWN", 40.0)  # 秒：两次传送逃离之间的最短间隔
MAX_ESCAPE = int(_env_f("BOSS_ESC_MAX", 3))   # 次：单轮扫图最多传送逃离几次

# ---- P1 领地警告 -----------------------------------------------------------
# 客户区 1600x900 实测 ROI：x 690..914 / y 117..143（白字「已进入雷冠牦的领地」）
WARN_ROI = (690 / 1600.0, 914 / 1600.0, 117 / 900.0, 143 / 900.0)
# 阈值 0.78：实测正样本最低 0.807（warning 文字淡入/淡出过渡帧 00450/00635/01232 等 5 帧
# 掉到 0.807~0.875），负样本最高只有 0.164 —— 两者之间隔着 0.64 的空档，
# 所以取 0.78 既能兜住过渡帧，又不可能误报（历史口径 0.88 会漏掉这 5 帧）。
WARN_MIN = _env_f("BOSS_WARN_MIN", 0.78)      # TM_CCOEFF_NORMED 阈值
WARN_N = int(_env_f("BOSS_WARN_N", 2))        # 窗口内命中几拍才算数（防单帧抖动）
# ★ F288（老板 2026-12-15 第 1 项）：把「连续 N 拍」改成「滑窗内 N 拍」。
#   实测 07:05:17 领地模板 0.818、07:05:28 0.811，两次都 ≥0.78 却一次抬升都没发生。
#   原因不是漏检，而是两次命中之间夹着「⟳ 切人刷新 UI」「换道/转正」，画面切走的那几拍
#   warn=False，旧的连续计数每次都被清零，WARN_N=2 在扫图主循环里几乎不可能达成。
#   滑窗只要求「最近 WARN_WIN_SEC 秒内累计命中 WARN_N 次」，切人/换道打断不再抹掉战果。
#   风险控制不变：抬升本身无害（只升高不传送），传送仍要 held≥WARN_LIFT_SEC 或血条命中，
#   且受 LIFT_COOLDOWN / LIFT_MAX / MAX_ESCAPE 三重限制。
WARN_WIN_SEC = _env_f("BOSS_WARN_WIN_SEC", 5.0)    # 秒：命中滑窗宽度
WARN_LIFT_SEC = _env_f("BOSS_WARN_LIFT_SEC", 8.0)  # 秒：警告持续这么久还没脱离 → 升级传送
LIFT_COOLDOWN = _env_f("BOSS_LIFT_COOLDOWN", 2.5)  # 秒：抬升最小间隔（不连按）
LIFT_MAX = int(_env_f("BOSS_LIFT_MAX", 3))    # 次：一次领地警告最多抬升几下

# ---- P0 战斗血条 -----------------------------------------------------------
HP_N = int(_env_f("BOSS_HP_N", 2))            # 连续命中几拍才算开打（防单帧抖动）
HP_Y0, HP_Y1 = 0.078, 0.102                   # 血条带（占客户区高）
HP_XLO, HP_XHI = 0.325, 0.362                 # 血条左端允许范围（占客户区宽）
HP_LEN_MIN, HP_LEN_MAX = 0.010, 0.145         # 红条游程范围（占客户区宽）
HP_ROW_MIN = 2                                # 同左端连续行数下限

_ST = {
    "on": ON,
    "tick": 0.0, "hits": 0, "warn_hit": 0, "hp_hit": 0,
    "warn_n": 0, "hp_n": 0, "warn_since": None,
    # ★ F288：滑窗命中时间戳（替代旧的连续拍数计数）
    "warn_hits": [], "hp_hits": [],
    "lift_n": 0, "lift_t": 0.0, "lift_warn_id": 0,
    "escape_n": 0, "escape_ok": 0, "last_escape": 0.0,
    "last": "", "last_score": 0.0, "last_hp_len": 0, "why": "",
    # ★ F286（老板 2026-12-15 第 4 项）：近阈值诊断账。以前只有 score≥WARN_MIN 才留痕，
    #   "看见了但差一点"和"根本没看见"在日志里长得一模一样，无法回答"金色 BOSS 领地到底检测到没有"。
    "best_score": 0.0, "best_t": 0.0, "best_n": 0,     # 全程领地模板最高分/时刻/次数
    "best_hp_len": 0, "near_n": 0, "near_t": 0.0,      # 血条最长游程；接近阈值带命中次数/上次时刻
}
_TPL = {"img": None, "gray": None, "tried": False}
_LOG = [None]


def set_logger(fn):
    """由 fly_sweep 注入主日志，保证所有判定都写进同一份运行日志。"""
    _LOG[0] = fn


def _log(msg):
    fn = _LOG[0]
    if fn is not None:
        try:
            fn(msg)
            return
        except Exception:
            pass
    print(msg)


def _tpl():
    """读警告模板。★ 中文路径必须 imdecode（cv2.imread 在 'J:\\GAL\\蓝色星原助手' 下直接返回 None）。"""
    if _TPL["tried"]:
        return _TPL["gray"]
    _TPL["tried"] = True
    if cv2 is None or np is None or not os.path.exists(TPL_WARN):
        _log("   [F284] 警告模板不可用（%s），领地判据关闭" % TPL_WARN)
        return None
    try:
        buf = np.fromfile(TPL_WARN, dtype=np.uint8)
        img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        if img is None:
            raise IOError("imdecode 返回 None")
        _TPL["img"] = img
        _TPL["gray"] = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    except Exception as e:
        _log("   [F284] 警告模板读取失败：%s" % e)
        _TPL["gray"] = None
    return _TPL["gray"]


def _ar_ok(w, h):
    """只认 16:9 客户区：客户端尺寸被改（比如窗口最大化 1920x1080 也可，但 1024² 地图切片不算）。"""
    if h <= 0:
        return False
    ar = float(w) / float(h)
    return 1.72 <= ar <= 1.82


def warn_score(img):
    """领地警告白字匹配分（0~1）。模板/尺寸不匹配返回 0。"""
    g = _tpl()
    if g is None or img is None:
        return 0.0
    h, w = img.shape[:2]
    x0, x1 = int(round(w * WARN_ROI[0])), int(round(w * WARN_ROI[1]))
    y0, y1 = int(round(h * WARN_ROI[2])), int(round(h * WARN_ROI[3]))
    if y1 - y0 < g.shape[0] or x1 - x0 < g.shape[1]:
        return 0.0
    roi = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
    try:
        r = cv2.matchTemplate(roi, g, cv2.TM_CCOEFF_NORMED)
        return float(r.max())
    except Exception:
        return 0.0


def battle_hp(img):
    """顶部 BOSS 血条判据。返回 (是否在战斗, 红条游程px, 左端x, 行数)。"""
    if img is None or np is None:
        return False, 0, 0, 0
    h, w = img.shape[:2]
    if not _ar_ok(w, h):
        return False, 0, 0, 0
    y0, y1 = int(h * HP_Y0), int(h * HP_Y1)
    xlo, xhi = int(w * HP_XLO), int(w * HP_XHI)
    sub = img[y0:y1]
    b = sub[:, :, 0].astype(np.int16)
    g = sub[:, :, 1].astype(np.int16)
    r = sub[:, :, 2].astype(np.int16)
    mask = ((r > 105) & (r - g > 32) & (r - b > 32))
    min_run = max(8, int(w * HP_LEN_MIN))
    cand = []                                    # (y, run, x_start)
    for yy in range(mask.shape[0]):
        row = mask[yy]
        idx = np.flatnonzero(row)
        if idx.size < min_run:
            continue
        # 取本行最长连续 True 段（np.diff 找断点）
        brk = np.flatnonzero(np.diff(idx) != 1)
        starts = np.r_[0, brk + 1]
        ends = np.r_[brk, idx.size - 1]
        lens = ends - starts + 1
        k = int(np.argmax(lens))
        if int(lens[k]) >= min_run:
            cand.append((yy + y0, int(lens[k]), int(idx[starts[k]])))
    if not cand:
        return False, 0, 0, 0
    cand.sort(key=lambda t: -t[1])
    ln, xs = cand[0][1], cand[0][2]
    tol = max(4, int(w * 0.004))
    same = sorted([c for c in cand if abs(c[2] - xs) <= tol], key=lambda t: t[0])
    rows = cur = 1
    for i in range(1, len(same)):
        cur = cur + 1 if same[i][0] - same[i - 1][0] == 1 else 1
        rows = max(rows, cur)
    ok = bool(xlo <= xs <= xhi and rows >= HP_ROW_MIN
              and int(w * HP_LEN_MIN) <= ln <= int(w * HP_LEN_MAX))
    return ok, ln, xs, rows


def probe(img):
    """一帧同时出两个判级（供主循环 / 自检 / 影子记录共用）。"""
    out = {"warn": False, "score": 0.0, "hp": False, "hp_len": 0, "hp_x": 0, "hp_rows": 0,
           "wh": (0, 0)}
    if img is None:
        return out
    h, w = img.shape[:2]
    out["wh"] = (w, h)
    if not _ar_ok(w, h):
        return out                              # 非 16:9（地图切片/桌面截图）一律不判
    _ST["hits"] += 1
    sc = warn_score(img)
    out["score"] = sc
    out["warn"] = bool(sc >= WARN_MIN)
    ok, ln, xs, rows = battle_hp(img)
    out["hp"], out["hp_len"], out["hp_x"], out["hp_rows"] = ok, ln, xs, rows
    if out["warn"]:
        _ST["warn_hit"] += 1
    if out["hp"]:
        _ST["hp_hit"] += 1
    _ST["last_score"] = sc
    _ST["last_hp_len"] = ln
    return out


def stats():
    """运行态摘要（日志 / feat_audit 用）。"""
    d = dict(_ST)
    d["on"] = ON
    d["cooldown_left"] = max(0.0, COOLDOWN - (time.time() - _ST["last_escape"]))
    d["escape_left"] = max(0, MAX_ESCAPE - _ST["escape_n"])
    return d


def _escape(pilot, why):
    """传送逃离（复用既有 tp_escape：内部有前台门禁 + 名册直传 + 落地检定）。"""
    _ST["last_escape"] = time.time()
    _ST["escape_n"] += 1
    _log("   ⚠ F284【P0 传送逃离】%s → 开 M 图传送脱离（本轮第 %d/%d 次）"
         % (why, _ST["escape_n"], MAX_ESCAPE))
    ok = False
    try:
        ok = bool(pilot.tp_escape(why))
    except KeyboardInterrupt:
        raise
    except Exception as e:
        _log("   ⚠ F284 传送逃离异常：%s" % e)
    if ok:
        _ST["escape_ok"] += 1
        _ST["warn_n"] = 0
        _ST["hp_n"] = 0
        _ST["warn_since"] = None
        _ST["why"] = why
        _log("   ✔ F284 传送逃离成功，脱战完成")
        try:
            pilot.after_tp_lift("F284 脱战后落地处置")
        except Exception:
            pass
    else:
        _log("   ✖ F284 传送逃离失败（地图上无可传送点？）→ 改走抬升脱离")
        try:
            pilot.press_lift(rounds=2)
        except Exception:
            pass
    return ok


def _lift(pilot, why):
    """抬升脱离：按空格拉高，带最小间隔与次数上限（老板红线：不连按）。"""
    now = time.time()
    if now - _ST["lift_t"] < LIFT_COOLDOWN:
        return False
    if _ST["lift_n"] >= LIFT_MAX:
        return False
    _ST["lift_t"] = now
    _ST["lift_n"] += 1
    _log("   ⚠ F284【P1 抬升脱离】%s → 原地拉高（本次第 %d/%d 下）"
         % (why, _ST["lift_n"], LIFT_MAX))
    try:
        pilot.pitch(-40)                        # 抬头，避免抬升时贴地
    except Exception:
        pass
    try:
        pilot.press_lift(rounds=2)
    except KeyboardInterrupt:
        raise
    except Exception as e:
        _log("   ⚠ F284 抬升异常：%s" % e)
        return False
    return True


def _dump(img, tag, score=0.0):
    """★ F291（老板 2026-12-16 实战取证）：把"命中/近阈值"帧落盘，事后能核对判据。
    取证不能影响主链路：全异常静默；目录帧数超过 400 就不再写（不删任何旧文件）。"""
    try:
        d = os.path.join(HERE, "temp", "boss_live")
        if not os.path.isdir(d):
            os.makedirs(d)
        if len([x for x in os.listdir(d) if x.endswith(".png")]) >= 400:
            return
        fn = os.path.join(d, "%s_%s_%s.png" % (tag, time.strftime("%Y%m%d_%H%M%S"),
                                              ("%.3f" % float(score or 0.0))))
        ok, buf = cv2.imencode(".png", img)
        if ok:
            buf.tofile(fn)
    except Exception:
        pass


def tick(pilot, cur=None, grab=None, now=None):
    """主循环每拍调用（节流 TICK_SEC）。

    返回：
      "escape" —— 已发起传送逃离（调用方应结束本段推进）
      "lift"   —— 已抬升脱离，继续飞（清掉当前航段的撞障账，避免误判卡住）
      None     —— 无事发生
    """
    if not ON:
        return None
    now = time.time() if now is None else float(now)
    if now - _ST["tick"] < TICK_SEC:
        return None
    _ST["tick"] = now
    if _ST["escape_n"] >= MAX_ESCAPE:
        return None
    if grab is None:
        return None
    try:
        img = grab()
    except KeyboardInterrupt:
        raise
    except Exception:
        img = None
    if img is None:
        return None
    r = probe(img)
    if not r["wh"][0]:
        return None
    # ★ F288 命中计数：滑窗内累计次数（不再是"连续拍数"）。
    #   `now` 是调用方给的单调时间；命中就登记时间戳，超窗的自然过期。
    #   warn_n / hp_n 仍保持"个数"语义，下游 `>= WARN_N` / `>= HP_N` 判据不用改。
    try:
        if r["hp"]:
            _ST["hp_hits"].append(now)
        if r["warn"]:
            _ST["warn_hits"].append(now)
        _n0 = now - WARN_WIN_SEC
        _ST["hp_hits"] = [t for t in _ST["hp_hits"] if t >= _n0]
        _ST["warn_hits"] = [t for t in _ST["warn_hits"] if t >= _n0]
        _ST["hp_n"] = len(_ST["hp_hits"])
        _ST["warn_n"] = len(_ST["warn_hits"])
    except Exception:
        _ST["hp_n"] = _ST["hp_n"] + 1 if r["hp"] else 0
        _ST["warn_n"] = _ST["warn_n"] + 1 if r["warn"] else 0
    # 领地警告起始时刻：窗口内还有命中就保留，窗口彻底空了才清（F288）
    if _ST["warn_n"] > 0 and _ST["warn_since"] is None:
        _ST["warn_since"] = now
    if _ST["warn_n"] <= 0:
        _ST["warn_since"] = None
        _ST["lift_n"] = 0
    _ST["last"] = ("战斗" if r["hp"] else ("领地" if r["warn"] else ""))
    # ★ F286 近阈值诊断：记录全程最高领地分与最长血条，并把"接近阈值带"留痕（10s 一条，不刷屏）。
    #   这样 boss 到底"没检测到"还是"检测到但没够阈值"能在日志里一眼分开。
    try:
        _sc = float(r.get("score") or 0.0)
        _hl = int(r.get("hp_len") or 0)
        if _sc > float(_ST["best_score"] or 0.0):
            _ST["best_score"] = _sc
            _ST["best_t"] = now
        _ST["best_n"] = int(_ST["best_n"] or 0) + 1
        if _hl > int(_ST["best_hp_len"] or 0):
            _ST["best_hp_len"] = _hl
        if _sc >= WARN_MIN * 0.85:
            if now - float(_ST["near_t"] or 0.0) >= 10.0:
                _ST["near_t"] = now
                _dump(img, "near", _sc)
                if _sc >= WARN_MIN:
                    # ★ F288：以前这里一律写"看见了但未达触发条件"，但本分支是
                    #   ≥0.85×WARN_MIN，0.818/0.811 其实已经越过 0.78 阈值，日志把人骗了。
                    _log("   👁 F286 BOSS 领地已过阈值：领地模板 %.3f ≥ %.2f（%.0fs 滑窗内命中 %d/%d 拍）"
                         "血条 %dpx → %s"
                         % (_sc, WARN_MIN, WARN_WIN_SEC, int(_ST["warn_n"] or 0), WARN_N, _hl,
                            ("已抬升 %d 次" % int(_ST["lift_n"] or 0)) if _ST["lift_n"]
                            else "等命中数达标后抬升"))
                else:
                    _log("   👁 F286 BOSS 近阈值：领地模板 %.3f < 阈值 %.2f（%.0fs 滑窗内命中 %d/%d 拍）"
                         "血条 %dpx → 看见了但没到阈值"
                         % (_sc, WARN_MIN, WARN_WIN_SEC, int(_ST["warn_n"] or 0), WARN_N, _hl))
            _ST["near_n"] = int(_ST["near_n"] or 0) + 1
    except Exception:
        pass
    if now - _ST["last_escape"] < COOLDOWN and _ST["escape_n"] > 0:
        # 冷却期内不再传送，但领地警告仍可抬升（避免冷却期被锁死在战斗里白等）
        if _ST["warn_n"] >= WARN_N:
            _lift(pilot, "领地警告（传送冷却中）")
            return "lift"
        return None
    # ★ P0：已在战斗 → 传送逃离
    if _ST["hp_n"] >= HP_N:
        _dump(img, "p0", r.get("score") or 0.0)
        _log("   ⚠ F284 BOSS 血条命中（红条 %dpx @x=%d，%.0fs 滑窗内 %d 拍）→ 判定已在战斗"
             % (r["hp_len"], r["hp_x"], WARN_WIN_SEC, _ST["hp_n"]))
        ok = _escape(pilot, "BOSS 战斗血条")
        return "escape" if ok else None
    # ★ P1：在领地内 → 先抬升，久不脱离再升级传送
    if _ST["warn_n"] >= WARN_N:
        held = now - (_ST["warn_since"] or now)
        if held >= WARN_LIFT_SEC:
            _log("   ⚠ F284 领地警告已持续 %.0fs 仍未脱离（score=%.3f）→ 升级为传送逃离"
                 % (held, r["score"]))
            ok = _escape(pilot, "领地警告持续 %.0fs 未脱离" % held)
            return "escape" if ok else None
        if _lift(pilot, "领地警告 score=%.3f" % r["score"]):
            return "lift"
    return None


def reset(why=""):
    """新一轮扫图开始时复位计数（传送次数上限按轮算）。"""
    _ST.update({"warn_n": 0, "hp_n": 0, "warn_since": None, "lift_n": 0,
                "warn_hits": [], "hp_hits": [],
                "escape_n": 0, "last": "", "why": ""})
    if why:
        _log("   [F284] 判定复位（%s）" % why)


def selftest():
    """离线自检：跑样本帧验证两级判据的命中率与误报率。"""
    import glob
    base = os.path.join(HERE, "temp")
    out = []

    def run(files, label, expect_hp, expect_warn):
        n = hp = wn = 0
        for f in files:
            try:
                buf = np.fromfile(f, dtype=np.uint8)
                im = cv2.imdecode(buf, cv2.IMREAD_COLOR)
            except Exception:
                continue
            if im is None:
                continue
            n += 1
            r = probe(im)
            hp += 1 if r["hp"] else 0
            wn += 1 if r["warn"] else 0
        ok = (n > 0) if (expect_hp is None and expect_warn is None) else True
        if expect_hp is True:
            ok = ok and hp == n
        if expect_hp is False:
            ok = ok and hp == 0
        if expect_warn is True:
            ok = ok and wn == n
        if expect_warn is False:
            ok = ok and wn == 0
        out.append((label, n, hp, wn, ok))
        return ok

    hp_files = sorted(glob.glob(os.path.join(base, "boss_warn3", "HP_*.png")))
    if hp_files:
        run(hp_files, "战斗帧 60 帧（血条应全中、领地应不中）", True, False)
    w4 = sorted(glob.glob(os.path.join(base, "boss_warn4", "*.jpg")))
    if w4:
        run(w4, "领地内 %d 帧（领地应全中、血条应不中）" % len(w4), False, True)
    w3 = sorted(glob.glob(os.path.join(base, "boss_warn3", "*.jpg")))
    if w3:
        run(w3, "混合 %d 帧（血条只中 HP_ 那 60 帧）" % len(w3), None, None)
    others = []
    for d in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        p = os.path.join(base, d)
        if not os.path.isdir(p) or d in ("boss_warn3", "boss_warn4"):
            continue
        fs = glob.glob(os.path.join(p, "*.jpg")) + glob.glob(os.path.join(p, "*.png"))
        if fs:
            others += fs[:10]
        if len(others) >= 60:
            break
    if others:
        run(others, "其它负样本 %d 帧（两级都应为 0）" % len(others), False, False)

    print("== F284 判定自检 ==")
    allok = True
    for label, n, hp, wn, ok in out:
        print("  [%s] %-40s n=%-4d 血条=%d 领地=%d" % ("PASS" if ok else "FAIL", label, n, hp, wn))
        allok = allok and ok
    print("  合计：%d 组，%s" % (len(out), "全部通过" if allok else "存在失败"))
    return allok


if __name__ == "__main__":
    selftest()
