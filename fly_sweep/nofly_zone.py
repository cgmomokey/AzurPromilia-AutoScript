# -*- coding: utf-8 -*-
"""禁飞区（不可飞行区域）判定与绕飞建议 —— 纯计算层。

背景（老板 2026-12-11）：
    新芽山谷(xysg)地图中心是一团蓝色漩涡，这块区域**不能飞**。真机一键扫荡进来后
    一直「低空受阻 0.0 m/s → 抬升脱障 → 停滞 → 自救」，08:22-08:30 全程耗在中心，
    最后只能 F10 急停。根因是飞行链路里只有两类区域判据：
      · 官方红线距离场（map_bound，地图边界）
      · BOSS 圈（boss_guard，金圈绕行 / 红圈禁降）
    没有「这块地形就是飞不过去」的区域概念，于是航段照旧往中心派、目标格照旧排队。

本模块把这类区域落成数据（marks/nofly_<region>.json）并给出四件事：
    1) zones()      读禁飞圈清单
    2) hit()        点是否落在禁飞圈内（含 pad 安全边）
    3) turn()       航段是否会切进圈；需要时给出切线绕飞方位（偏转上限比 BOSS 更大）
    4) escape_deg() 已经在圈内时，背离圈心的方位（用于立即脱出，且**不往地图中心逃**）

设计约束（与 boss_guard.py 同口径）：
    · 只做纯计算 + 读 json，不碰键盘、不抓帧、不 import fly_sweep
    · 坐标口径 0..8192、y 向下，bearing = atan2(-dy, dx)，单位度
    · 数据缺失 / 解析失败一律降级为空表，绝不抛异常打断扫图主链
"""

import os
import json
import math

_HERE = os.path.dirname(os.path.abspath(__file__))
MARKS = os.path.join(_HERE, "marks")

_CACHE = {}


def path_of(region):
    return os.path.join(MARKS, "nofly_%s.json" % region)


def zones(region="xysg", reload=False):
    """返回禁飞圈清单 [{name, kind, x, y, r, src}]；文件不存在返回 []。"""
    key = str(region or "")
    if not reload and key in _CACHE:
        return _CACHE[key]
    out = []
    fp = path_of(region)
    try:
        if os.path.exists(fp):
            with open(fp, "r", encoding="utf-8") as f:
                data = json.load(f)
            raw = data.get("zones") if isinstance(data, dict) else data
            for z in (raw or []):
                try:
                    r = float(z.get("r") or 0.0)
                    if r <= 0:
                        continue
                    out.append({
                        "name": str(z.get("name") or "禁飞区"),
                        "kind": str(z.get("kind") or "nofly"),
                        "x": float(z["x"]), "y": float(z["y"]), "r": r,
                        "src": str(z.get("src") or ""),
                    })
                except Exception:
                    continue
    except Exception:
        out = []
    _CACHE[key] = out
    return out


def _xy(pt):
    """兼容 dict / 对象(.x/.y) / 序列。取不到返回 None。"""
    try:
        if isinstance(pt, dict):
            return float(pt["x"]), float(pt["y"])
        if hasattr(pt, "x") and hasattr(pt, "y"):
            return float(pt.x), float(pt.y)
        return float(pt[0]), float(pt[1])
    except Exception:
        return None


def wrap(t, c):
    return (t - c + 540.0) % 360.0 - 180.0


def hit(pt, region="xysg", pad=0.0):
    """点是否落在任一禁飞圈内（半径 r+pad）。命中返回该圈，否则 None。"""
    p = _xy(pt)
    if p is None:
        return None
    for z in zones(region):
        if math.hypot(p[0] - z["x"], p[1] - z["y"]) <= z["r"] + float(pad or 0.0):
            return z
    return None


def out_dist(pt, region="xysg", pad=0.0):
    """到最近圈**边界**的有符号距离（圈内为负）。没有禁飞区返回 None。"""
    p = _xy(pt)
    zs = zones(region)
    if p is None or not zs:
        return None
    best = None
    for z in zs:
        d = math.hypot(p[0] - z["x"], p[1] - z["y"]) - (z["r"] + float(pad or 0.0))
        if best is None or d < best:
            best = d
    return best


def escape_deg(pt, region="xysg", pad=0.0):
    """已在圈内时返回「背离最近圈心」的方位（+ 该圈）；不在圈内返回 (None, None)。"""
    p = _xy(pt)
    if p is None:
        return None, None
    best = None
    for z in zones(region):
        d = math.hypot(p[0] - z["x"], p[1] - z["y"])
        if d > z["r"] + float(pad or 0.0):
            continue
        cost = (z["r"] + float(pad or 0.0)) - d   # 需要挪出去的距离，越小越省
        if best is None or cost < best[0]:
            best = (cost, z, d)
    if best is None:
        return None, None
    _cost, z, d = best
    if d < 1.0:
        # 正好压圆心：方位不可解，交给上层的默认逃逸方向
        return None, z
    # 背离圈心 = 从圈心指向自身：atan2(-(dy), dx)，y 向下世界
    deg = math.degrees(math.atan2(-(p[1] - z["y"]), (p[0] - z["x"]))) % 360.0
    return deg, z


def _turn_one(px, py, axis, leg, z, pad, turn_max):
    """单圈切线绕飞。需要改向返回 (新绝对方位, 偏转角)，否则 None。"""
    R = z["r"] + float(pad or 0.0)
    rx, ry = z["x"] - px, z["y"] - py
    dist = math.hypot(rx, ry)
    axis = axis % 360.0
    if dist <= R:
        # 已在圈内：直接朝背离圈心方向走（这一步由上层做位置守卫，这里也给建议）
        deg = math.degrees(math.atan2(-(py - z["y"]), (px - z["x"]))) % 360.0
        return deg, wrap(deg, axis)
    # 圆心相对航向的方位与夹角
    cang = math.degrees(math.atan2(-ry, rx)) % 360.0
    delta = wrap(cang, axis)            # >0 圆心在右手侧（y 向下世界）
    if abs(delta) >= 90.0 and dist > R + float(leg):
        return None                     # 圆心在屁股后面且够远，不管
    # 航段垂距：|dist*sin(delta)|
    perp = abs(dist * math.sin(math.radians(delta)))
    ahead = dist * math.cos(math.radians(delta))   # 沿航向的投影
    if perp >= R:
        return None                     # 垂距够远，航段擦不过圈，不用改向
    if ahead < -R:
        return None                     # 圆心在正后方
    if ahead - math.sqrt(max(0.0, R * R - perp * perp)) > float(leg):
        return None                     # 切点在航段终点之后，本段不会撞上
    alpha = math.degrees(math.asin(min(1.0, R / max(1e-6, dist))))
    # 从圆心另一侧掠过：圆心在右 → 往左偏（cang + alpha）；圆心在左 → 往右偏
    tgt = (cang + alpha) % 360.0 if delta > 0 else (cang - alpha) % 360.0
    turn = wrap(tgt, axis)
    if abs(turn) > turn_max:
        turn = math.copysign(turn_max, turn)
        tgt = (axis + turn) % 360.0
    return tgt, turn


def turn(px, py, axis, leg, region="xysg", pad=0.0, turn_max=100.0):
    """航段绕飞建议：返回 (新绝对方位, 偏转角, 圈)；无需绕飞返回 (None, None, None)。

    取「绝对偏转最小」的圈优先（少绕路）；圈内情形永远排最前（必须先出来）。
    """
    best = None
    for z in zones(region):
        r = _turn_one(px, py, axis, leg, z, pad, turn_max)
        if r is None:
            continue
        deg, tv = r
        inside = math.hypot(px - z["x"], py - z["y"]) <= z["r"] + float(pad or 0.0)
        rank = (0 if inside else 1, abs(tv))
        if best is None or rank < best[0]:
            best = (rank, deg, tv, z)
    if best is None:
        return None, None, None
    return best[1], best[2], best[3]


def r_m(zone, region="xysg"):
    """★ F259：圈半径（画布单位）→ 米，只给日志/报告用。

    老板 2026-12-13 追问「中心这块到底多大」时暴露出老口径错误：
    marks/nofly_<区域>.json 里的 x/y/r 全是**画布单位**（0..8192，与 POI 同一套），
    旧 report() 直接印成「r=585m」，看着像 700m 大圈，实际约 150m。
    计算逻辑一律用画布单位，只有对外显示才换成米。
    """
    try:
        return float((zone or {}).get("r") or 0.0) * _m_per_px(region)
    except Exception:
        return 0.0


def _m_per_px(region="xysg"):
    """m / 画布单位。与 mapcore 内核同一套标定，不在这里写第二份数字。"""
    try:
        from mapcore.bsm.render import METERS_PER_PIXEL
        v = float(METERS_PER_PIXEL.get(region) or 0.256348)
    except Exception:
        v = 0.256348
    return v if 0.01 < v < 10.0 else 0.256348


def report(region="xysg"):
    """一行摘要，给日志用（半径按米显示，内部计算仍是画布单位）。"""
    zs = zones(region)
    if not zs:
        return "禁飞区：%s 无" % region
    parts = ["%s(%.0f,%.0f r=%.0fm)" % (z["name"], z["x"], z["y"], r_m(z, region))
             for z in zs]
    return "禁飞区：%s 共 %d 个｜%s" % (region, len(zs), "；".join(parts))
