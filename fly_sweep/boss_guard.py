# -*- coding: utf-8 -*-
"""boss_guard —— 扫图 BOSS 区域防守（主线圈强避让 + 首领圈禁降）。

为什么要有这个模块（2026-12-09 老板实测）：
  之前扫图只有两套避让：MAP 红线（绕行/硬停）和一个硬编码的 BOSS 危险点，
  判据里根本没有"BOSS 区域"这一层数据 —— 贴地飞过 BOSS 区域就直接进战斗。
  M 大地图 POI 其实一直分得清两类，只是没被读进来：
    * kind="gold"（内部等级名，**不是面板颜色**）：marker.system.family == "boss"，
      该区唯一主线 BOSS（xysg=巨刺凶鸟 / fls=幻域兽·柯瑞夏、阿玛尔蒂亚），面板圈色**紫红**；
    * kind="red"：marker.type == "capturable_kibo"（可捕捉首领），面板圈色**红**。

★ F260（2026-12-13 老板纠错）：gold / red 只是内部等级名。历史日志把巨刺凶鸟印成
  「金色 BOSS」是错口径 —— 老板 F247 口径是**只看图标形态与面板圈色**，巨刺凶鸟实测紫红。
  新字段 tier / panel_color 由 boss_zones 输出，本模块原样透传，供日志按面板色显示。

本模块只做纯计算 + 读一份 json，不碰键盘、不抓帧：
  zones(region)            载入清单（marks/boss_<region>.json，缺失时返回空表）
  in_zone(pt, kind, pad)   是否落在某个 BOSS 圈内（kind=None 表示两类都算）
  nearest(pt, kind, pad)   最近的 BOSS 圈 (zone, dist)
  gold_turn(px, py, axis, leg)  航线要穿过主线圈时给出的"水平绕行航向"建议
  gold_lift(pt, ahead)     是否已经该为主线圈先抬升

坐标口径与 fly_sweep 一致：0..8192 画布坐标，y 轴向下，
方位角 axis 用 bearing 公式 atan2(-(dy), dx)（度，逆时针为正）。
★ 圈半径 r 同为画布单位（不是米）：300 画布 ≈ 77m。日志显示须换算。
"""
import os, json, math

HERE = os.path.dirname(os.path.abspath(__file__))
MARKS = os.path.join(HERE, "marks")

GOLD = "gold"
RED = "red"

# ---- 绕行参数 ----
GOLD_PAD = 60.0          # m：金圈外侧再留的安全余量（绕行目标半径 = zone.r + GOLD_PAD）
GOLD_TURN_MAX = 75.0     # 度：单次绕行的最大偏转角（超过就先缩短航段，不硬拐）
GOLD_LOOK_AHEAD = 0.65   # 航段前段多少比例内仍可能撞圈才提前拐
LIFT_PAD = 180.0         # m：距金圈这么近就先抬升，越圈时保持高空
# F191-D（2026-12-09 老板 D 项）：红圈也要绕，不能只禁降。
# 实测口径：红色是可捕捉首领，贴地进圈同样直接进战斗；原来只做"圈内禁降+抬升"，
# 等于允许贴着圈边穿过去。红圈半径 200m 比金圈 300m 小、也更好绕，
# 所以余量给小一点（40m）、允许拐得更急（90°），避免为了绕小圈把长航段拐成锯齿。
RED_PAD = 40.0           # m：红圈外侧安全余量
RED_TURN_MAX = 90.0      # 度：红圈单次绕行的最大偏转角

_CACHE = {}


def _path(region):
    return os.path.join(MARKS, "boss_%s.json" % (region or "fls"))


def zones(region="fls", reload=False):
    """载入区域 BOSS 圈清单；文件不存在时返回空表（不抛异常，扫图照常跑）。"""
    key = str(region)
    if not reload and key in _CACHE:
        return _CACHE[key]
    out = []
    try:
        with open(_path(region), encoding="utf-8") as f:
            d = json.load(f)
        for z in (d.get("zones") or []):
            try:
                out.append({"name": z.get("name") or "?",
                            "x": float(z["x"]), "y": float(z["y"]),
                            "kind": (z.get("kind") or RED),
                            "tier": (z.get("tier") or ("chief" if (z.get("kind") or RED) == GOLD else "kibo")),
                            "panel_color": (z.get("panel_color") or ("紫红" if (z.get("kind") or RED) == GOLD else "红")),
                            "r": float(z.get("r") or (300.0 if z.get("kind") == GOLD else 200.0)),
                            "area": z.get("area") or ""})
            except Exception:
                continue
    except Exception:
        out = []
    _CACHE[key] = out
    return out


def gold(region="fls"):
    return [z for z in zones(region) if z["kind"] == GOLD]


def red(region="fls"):
    return [z for z in zones(region) if z["kind"] == RED]


def _dist(px, py, z):
    return math.hypot(px - z["x"], py - z["y"])


def in_zone(pt, region="fls", kind=None, pad=0.0):
    """pt 是否落在某个 BOSS 圈内（kind=gold/red/None）。"""
    if pt is None:
        return False
    px, py = float(getattr(pt, "x", pt[0]) if not isinstance(pt, dict) else pt["x"]), \
             float(getattr(pt, "y", pt[1]) if not isinstance(pt, dict) else pt["y"])
    for z in zones(region):
        if kind and z["kind"] != kind:
            continue
        if _dist(px, py, z) <= z["r"] + pad:
            return True
    return False


def in_gold(pt, region="fls", pad=0.0):
    return in_zone(pt, region, GOLD, pad)


def nearest(pt, region="fls", kind=None, pad=0.0):
    """最近 BOSS 圈 (zone, 距离)；都不在范围内返回 (None, inf)。"""
    if pt is None:
        return None, float("inf")
    px, py = float(pt[0]), float(pt[1])
    best, bd = None, float("inf")
    for z in zones(region):
        if kind and z["kind"] != kind:
            continue
        d = _dist(px, py, z)
        if d - z["r"] - pad < bd:
            best, bd = z, d - z["r"] - pad
    return best, bd


def _bearing(dx, dy):
    return math.degrees(math.atan2(-dy, dx))


def _wrap(t, c):
    return (t - c + 540.0) % 360.0 - 180.0


def _turn_of(px, py, axis, leg, zs, pad, turn_max):
    """航线 (px,py) 沿 axis 飞 leg 米是否会切进给定圈集；返回 (turn_deg, zone)。

    F191-D：金圈和红圈用同一套切线几何，只差安全余量与最大偏转角——
    原来这套算法只给金色用，红色只做禁降，实测贴地进红圈一样直接进战斗。
    """
    if not zs:
        return 0.0, None
    ux, uy = math.cos(math.radians(axis)), -math.sin(math.radians(axis))
    worst, worst_z = 0.0, None
    for z in zs:
        ox, oy = z["x"] - px, z["y"] - py
        d = math.hypot(ox, oy)
        R = z["r"] + pad
        t = ox * ux + oy * uy                  # 圆心在航线上的投影距离
        perp = abs(ox * uy - oy * ux)          # 航线到圆心的垂距
        if t < -R:                             # 圆心在身后
            continue
        if t > leg + R:                        # 圆在航段外
            continue
        if perp > R and d > R:                 # 航线不切圈
            continue
        if d <= R + 1e-6:
            # 已经在圈里：朝远离圆心方向拐（越大越急），先把人推出去
            away = _bearing(-ox, -oy)
            need = _wrap(away, axis)
            deg = max(-turn_max, min(turn_max, need))
        else:
            cb = _bearing(ox, oy)              # 圆心方位
            gap = _wrap(cb, axis)              # 圆心相对航向的偏角（正=在航向左侧）
            theta = math.degrees(math.asin(min(1.0, R / d)))   # 要偏离圆心的最小夹角
            # 从圆心更近的那一侧绕出去，尽量少改向
            target = cb - math.copysign(theta, gap)
            deg = _wrap(target, axis)
            deg = max(-turn_max, min(turn_max, deg))
        if abs(deg) > abs(worst):
            worst, worst_z = deg, z
    return worst, worst_z


def gold_turn(px, py, axis, leg, region="fls", pad=GOLD_PAD):
    """航线 (px,py) 沿 axis 飞 leg 米是否会切进金色 BOSS 圈。

    返回 (turn_deg, zone)：
      turn_deg = 0    → 不需要改向
      turn_deg != 0   → 建议把 axis 改成 axis+turn_deg（已夹在 ±GOLD_TURN_MAX）
    """
    return _turn_of(px, py, axis, leg, gold(region), pad, GOLD_TURN_MAX)


def red_turn(px, py, axis, leg, region="fls", pad=RED_PAD):
    """F191-D：红色首领圈绕行建议，语义同 gold_turn（已夹在 ±RED_TURN_MAX）。

    红圈比金圈小、绕行代价低，允许拐得更急；调用方仍应"金色优先、红圈次之"，
    不要两个角度叠加（叠加会把航向拧成锯齿，反而更靠近 BOSS）。
    """
    return _turn_of(px, py, axis, leg, red(region), pad, RED_TURN_MAX)


def gold_lift_need(pt, region="fls", ahead=LIFT_PAD):
    """是否已经接近金圈（该提前抬升、不许再压降）。返回命中的 zone 或 None。"""
    if pt is None:
        return None
    px, py = float(pt[0]), float(pt[1])
    best, bd = None, ahead
    for z in gold(region):
        d = _dist(px, py, z) - z["r"]
        if d <= bd:
            best, bd = z, d
    return best


def summary(region="fls"):
    gs, rs = gold(region), red(region)
    return "BOSS 区域 %d 个（金色 %d／红色 %d）" % (len(gs) + len(rs), len(gs), len(rs))
