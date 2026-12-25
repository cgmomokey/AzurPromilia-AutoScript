# -*- coding: utf-8 -*-
"""地形感知与脱困：
- 画面亮度 / 暗区 / 天空 / 中心纹理 判据
- 抬头看天 -> 空格上升 -> 前进试推 的爬出循环
- 八方向环视找最开阔方向
- 卡死时不再"边转边盲飞"

依赖 fly_sweep 的按键/鼠标/坐标能力。
"""
import os, sys, time, math
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np, cv2
import fly_sweep as F

TMP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "temp")
os.makedirs(TMP, exist_ok=True)

PX_PER_DEG = 1.0 / max(0.01, F.TURN_GAIN)     # ~13.3 px/度

# 方向约定：鼠标 dy 向上为负（抬头）
LOOK_UP_PX = -140      # 抬头一次约 10.5 度（配合 gain 观测）
LOOK_DN_PX = 140


def mouse_move2(dx, dy):
    """相对移动鼠标（dx 水平，dy 垂直）。"""
    dx, dy = int(round(dx)), int(round(dy))
    while dx or dy:
        sx = max(-240, min(240, dx))
        sy = max(-240, min(240, dy))
        it = F.INPUT(type=0)
        it.mi = F.MOUSEINPUT(sx, sy, 0, F.MOUSEEVENTF_MOVE, 0, 0)
        F._send(it)
        dx -= sx; dy -= sy
        if dx or dy:
            time.sleep(0.010)


def turn(deg):
    """水平转身 deg 度（正=向右）。"""
    px = int(round(deg * PX_PER_DEG))
    mouse_move2(px, 0)


def grab(tag="tg"):
    """抓一帧**客户区**画面（★F443）。取不到就返回 None，绝不回退全屏帧。

    病灶（2026-12-25 老板「1920 全屏识图导致识别失效」）：旧写法 `F._shot(p)` 走
    client=False，抓的是整块 1920x1080 桌面 —— 游戏窗口只占其中一块，桌面边距、任务栏、
    其它窗口全被摊进统计里。于是 metrics() 的 vmean/dark45/sky_top/vtop 全部偏移，
    in_cave() 恒判"不在洞里"，暗区速逃与脱困整条链形同停摆（人卡在洞里不走）。
    现在改 client=True：与地图识别同一套客户区坐标系与尺寸，判据才是同尺度的。

    取帧失败分两种，都只返回 None，**绝不降级全屏**：
      · LockLost（窗口未锁/锁失效）→ 明确打一行日志，本帧判"判不出"
      · 其它失败（CAPTURE_FAIL 等）→ 同样 None
    调用方对 None 的处理：metrics(None)=None、in_cave(None)=False（判不出，不当洞内）、
    climb_out 的"画面已开阔"判据已要求 m2 非 None（取帧失败不算脱困成功）。
    """
    p = os.path.join(TMP, "tg_%s.jpg" % tag)
    try:
        s = F._shot(p, client=True)
    except F.LockLost as e:
        F.log("   ⚠ 地形取样失败（窗口未锁/锁失效 %r）→ 本帧判不出，不回退全屏" % (e,))
        return None
    except Exception as e:
        F.log("   ⚠ 地形取样失败（%s）→ 本帧判不出，不回退全屏" % e)
        return None
    if not s:
        return None
    try:
        return cv2.imdecode(np.fromfile(s, dtype=np.uint8), cv2.IMREAD_COLOR)
    except Exception as e:
        F.log("   ⚠ 地形取样解码失败（%s）" % e)
        return None


def metrics(img):
    if img is None:
        return None
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    V = hsv[..., 2].astype(np.float32)
    S = hsv[..., 1].astype(np.float32)
    top = slice(0, int(h * 0.18)), slice(0, w)
    sky = (V > 135) & (S < 75)                      # 天空/雾/亮开阔面
    cenv = V[int(h * 0.25):int(h * 0.75), int(w * 0.2):int(w * 0.8)]
    m = dict(
        vmean=float(V.mean()),
        dark25=float((V < 25).mean()) * 100,
        dark45=float((V < 45).mean()) * 100,
        bright=float((V > 150).mean()) * 100,
        sat=float(S.mean()),
        sky_top=float(sky[top].mean()) * 100,
        sky_all=float(sky.mean()) * 100,
        vtop=float(V[0:int(h * 0.18)].mean()),
        vbot=float(V[int(h * 0.82):].mean()),
        lap=float(cv2.Laplacian(cenv, cv2.CV_32F).var()),
    )
    # 开阔度：上方亮 + 天空多 + 中区纹理低(不是贴脸岩壁)
    m["open_score"] = (m["vtop"] * 0.35 + m["sky_top"] * 1.6 + m["sky_all"] * 0.8
                       - min(60.0, m["lap"] / 25.0) - m["dark45"] * 0.6)
    return m


def fmt(m):
    if not m:
        return "无数据"
    return ("亮度%.0f 暗%.0f%% 亮%.0f%% 天空上%.0f%%/全%.0f%% 上亮%.0f 下亮%.0f "
            "纹理%.0f 开阔%.1f" %
            (m["vmean"], m["dark45"], m["bright"], m["sky_top"], m["sky_all"],
             m["vtop"], m["vbot"], m["lap"], m["open_score"]))


def in_cave(m, vmean=85.0, dark=28.0, sky=6.0):
    """洞内/被岩体包住：整体偏暗，或上方看不到天空且亮度低。"""
    if m is None:
        return False
    if m["vmean"] < vmean:
        return True
    if m["dark45"] > dark and m["sky_top"] < sky:
        return True
    if m["sky_top"] < 2.0 and m["vtop"] < 110 and m["lap"] > 300:
        return True
    return False


def look_up(times=2):
    for _ in range(times):
        mouse_move2(0, LOOK_UP_PX)
        time.sleep(0.12)


def look_level(times=2):
    for _ in range(times):
        mouse_move2(0, LOOK_DN_PX)
        time.sleep(0.12)


def lift(p, sec=1.2, rounds=1):
    """空格上升（不松急停）。"""
    for _ in range(rounds):
        try:
            F.key_down(F.VK["SPACE"]); time.sleep(sec); F.key_up(F.VK["SPACE"])
        finally:
            F.release_all()
        time.sleep(0.35)
    p.lift_count += 1


def try_forward(p, sec=1.2, need=20.0):
    """短推 W，返回 (是否飞出去, 位移)。"""
    base = F.read_pos(timeout=1.5)
    if base is None:
        return False, 0.0
    try:
        F.key_down(F.VK["W"]); time.sleep(sec); F.key_up(F.VK["W"])
    finally:
        F.release_all()
    time.sleep(0.25)
    cur = F.read_pos(timeout=1.5)
    if cur is None:
        return False, 0.0
    d = base.dist(cur)
    return d >= need, d


def ring_scan(p, steps=8, tag="ring"):
    """原地环视：每步 45°，记录开阔度，返回 (最优转角deg, 最优指标列表)。"""
    step = 360.0 / steps
    best = (-1e9, 0.0, None)
    rows = []
    for i in range(steps):
        F.check_mark()
        img = grab("%s%d" % (tag, i))
        m = metrics(img)
        sc = m["open_score"] if m else -1e9
        rows.append((i * step, sc, m))
        F.log("   环视 %3.0f° %s" % (i * step, fmt(m)))
        if sc > best[0]:
            best = (sc, i * step, m)
        if i != steps - 1:
            turn(step)
            time.sleep(0.45)
    # 转回最优方向
    back = (best[1] - (steps - 1) * step) % 360.0
    if back > 180:
        back -= 360
    turn(back)
    time.sleep(0.4)
    return best[1], rows


def climb_out(p, rounds=4, tag="climb"):
    """爬出山洞/岩体的主流程：
    抬头看天 -> 空格升 -> 前进试推；失败则环视找开阔方向再试。
    返回 True 表示已脱困（前进有位移 或 画面已不在洞内）。"""
    F.log("  === 脱困：%s ===" % tag)
    for r in range(rounds):
        p_prev = F.read_pos(timeout=1.5)
        m0 = metrics(grab("%s_%d_before" % (tag, r)))
        F.log("  第%d轮 前：%s" % (r + 1, fmt(m0)))
        # 1) 抬头
        look_up(2)
        time.sleep(0.2)
        m1 = metrics(grab("%s_%d_up" % (tag, r)))
        F.log("  抬头后：%s" % fmt(m1))
        # 2) 上升
        lift(p, sec=1.2, rounds=2 if in_cave(m1) else 1)
        # 3) 试推
        ok, d = try_forward(p, sec=1.2, need=20.0)
        m2 = metrics(grab("%s_%d_after" % (tag, r)))
        F.log("  试推 %s 位移 %.0fm 后：%s" % ("通" if ok else "堵", d, fmt(m2)))
        # ★F443：取帧失败（m2=None，客户区帧没取到/窗口锁失效）时**不许**判「画面已开阔」——
        #   in_cave(None) 恒 False，旧写法 `not in_cave(m2)` 会把"判不出"当成"已脱困"，
        #   于是人在洞里却宣布脱困、直接去飞，下一段就撞山卡死。判不出就继续环视找路。
        if ok or (m2 is not None and not in_cave(m2)):
            F.log("  脱困成功（%s）" % ("位移正常" if ok else "画面已开阔"))
            look_level(1)
            return True
        if m2 is None and not ok:
            F.log("  取样判不出（客户区帧未取到）→ 不按「画面已开阔」判脱困，继续环视找方向")
        # 4) 环视
        deg, rows = ring_scan(p, steps=8, tag="%s_%d_ring" % (tag, r))
        F.log("  环视结论：转向 %.0f° 最开阔" % deg)
        ok2, d2 = try_forward(p, sec=1.4, need=20.0)
        F.log("  沿开阔方向试推 %s 位移 %.0fm" % ("通" if ok2 else "堵", d2))
        if ok2:
            F.log("  脱困成功（环视方向）")
            look_level(1)
            return True
    F.log("  脱困失败：建议传送")
    return False


if __name__ == "__main__":
    hwnd = F.find_hwnd()
    if not hwnd:
        raise SystemExit("找不到游戏窗口")
    p = F.Pilot(hwnd, None)
    F.EGG_ENABLE = False
    p.focus()
    m = metrics(grab("self"))
    F.log("当前 %r" % (F.read_pos(),))
    F.log("画面 %s" % fmt(m))
    F.log("洞内判定：%s" % in_cave(m))
