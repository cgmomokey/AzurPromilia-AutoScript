# -*- coding: utf-8 -*-
"""基于梯度幅值的视口配准（对贴图风格/雾化更稳）。

screen_box = base_px * s + off
- 底图与屏幕模板都取 Sobel 梯度幅值（8U）再归一化匹配，规避配色差异。
- 2048 分辨率粗搜 + 细搜，最后在 4096 上用窄窗精确求偏移。
"""
import os
import sys
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import fly_sweep as F
import mapdata as M
import tp_map

TMP = os.path.join(HERE, "temp")
BOX = tp_map.MAP_BOX
SIZE = 4096
RES = 2048
TMPL = (900, 520)      # 屏幕模板（尽量大，避免误匹配）

# ---- 坐标契约：本模块所有对外坐标一律是「游戏客户区坐标」 ----
COORD_SPACE = "client"

_CACHE = {}


class CoordSuspect(F.CoordSuspect):
    """坐标系可疑：尺寸/越界/跨帧不符。抛此异常时调用方必须放弃点击。"""
    pass


def check_client_frame(shot, phase="g2", tol=2):
    """断言截图确实是客户区尺寸。全屏图混进来就是坐标错位的源头，必须当场炸。"""
    if shot is None:
        raise CoordSuspect("%s: 截图为空" % phase)
    h, w = shot.shape[:2]
    wl = F._wl()
    if wl is None:
        raise CoordSuspect("%s: win_lock 不可用，无法校验客户区" % phase)
    rect = wl.client_rect()
    if not rect:
        raise CoordSuspect("%s: 读不到客户区矩形" % phase)
    _, _, cw, ch = rect
    if abs(w - cw) > tol or abs(h - ch) > tol:
        raise CoordSuspect("%s: 截图 %dx%d != 客户区 %dx%d（抓错源，坐标不可信）"
                           % (phase, w, h, cw, ch))
    return (w, h)


def grad(img):
    gx = cv2.Sobel(img, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(img, cv2.CV_32F, 0, 1, ksize=3)
    m = cv2.magnitude(gx, gy)
    if m.max() > 0:
        m = m * (255.0 / m.max())
    return m.astype(np.uint8)


def base_grad(zone, res=RES):
    key = (zone, res)
    if key not in _CACHE:
        g = cv2.cvtColor(tp_map.imread(M.base_map_png(zone)), cv2.COLOR_BGR2GRAY)
        if res != SIZE:
            g = cv2.resize(g, (res, res), interpolation=cv2.INTER_AREA)
        _CACHE[key] = grad(g)
    return _CACHE[key]


def shot_gray(shot):
    return cv2.cvtColor(shot[BOX[1]:BOX[3], BOX[0]:BOX[2]], cv2.COLOR_BGR2GRAY)


def match(shot, zone="fls", hint=None, s_lo=0.08, s_hi=1.40, coarse=0.01):
    g = shot_gray(shot)
    h, w = g.shape
    tw, th = TMPL
    tx0, ty0 = (w - tw) // 2, (h - th) // 2
    tg = grad(g[ty0:ty0 + th, tx0:tx0 + tw])
    bg = base_grad(zone)
    if hint:
        s_lo, s_hi = max(s_lo, hint * 0.85), min(s_hi, hint * 1.18)
    best = (-1.0, None, 0.0, 0.0)
    s = s_lo
    while s <= s_hi + 1e-9:
        k = (RES / float(SIZE)) / s
        tw2, th2 = int(round(tw * k)), int(round(th * k))
        if 120 <= tw2 <= RES - 4 and 80 <= th2 <= RES - 4:
            nt = cv2.resize(tg, (tw2, th2), interpolation=cv2.INTER_AREA)
            r = cv2.matchTemplate(bg, nt, cv2.TM_CCOEFF_NORMED)
            _, mx, _, loc = cv2.minMaxLoc(r)
            if mx > best[0]:
                su = SIZE / float(RES)
                best = (float(mx), float(s), tx0 - loc[0] * su * float(s), ty0 - loc[1] * su * float(s))
        s += coarse
    if best[1] is None:
        return None
    # 细搜 s
    s0 = best[1]
    for s in np.arange(s0 - coarse, s0 + coarse + 1e-9, coarse / 5.0):
        if s <= 0.03:
            continue
        k = (RES / float(SIZE)) / float(s)
        tw2, th2 = int(round(tw * k)), int(round(th * k))
        if not (120 <= tw2 <= RES - 4 and 80 <= th2 <= RES - 4):
            continue
        nt = cv2.resize(tg, (tw2, th2), interpolation=cv2.INTER_AREA)
        r = cv2.matchTemplate(bg, nt, cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(r)
        if mx > best[0]:
            su = SIZE / float(RES)
            best = (float(mx), float(s), tx0 - loc[0] * su * float(s), ty0 - loc[1] * su * float(s))
    return {"s": round(best[1], 5), "ox": round(best[2], 1), "oy": round(best[3], 1),
            "score": round(best[0], 3)}


def shot_now(tag="g2", fullscreen=False):
    """抓图给配准用。默认抓客户区（图像坐标=客户区坐标，与 MAP_BOX/点击同一套）。

    fullscreen=True 仅供人工对照，配准链路禁止使用。
    """
    if fullscreen:
        p = os.path.join(TMP, "g2_%s_full.jpg" % tag)
        F._shot(p, client=False)
        return tp_map.imread(p)
    p = os.path.join(TMP, "g2_%s.jpg" % tag)
    F._shot(p, client=True)          # 客户区抓图；未锁窗/取帧失败直接抛 LockLost
    shot = tp_map.imread(p)
    check_client_frame(shot, phase="g2_%s" % tag)
    return shot


def draw(shot, zone, r, tag):
    vis = shot.copy()
    inside = 0
    pts = M.teleports(zone)
    for t in pts:
        px, py = M.map_to_px(M.ZONES[zone], t["lng"], t["lat"], SIZE)
        sx = px * r["s"] + r["ox"] + BOX[0]
        sy = py * r["s"] + r["oy"] + BOX[1]
        ok = BOX[0] + 8 <= sx <= BOX[2] - 8 and BOX[1] + 8 <= sy <= BOX[3] - 8
        inside += 1 if ok else 0
        cv2.drawMarker(vis, (int(sx), int(sy)), (0, 255, 0) if ok else (0, 0, 255),
                       cv2.MARKER_CROSS, 26, 2)
        cv2.putText(vis, t["name"][:4], (int(sx) + 8, int(sy) + 5),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 255, 255), 1)
    out = os.path.join(TMP, "g2_mark_%s_%s.jpg" % (zone, tag))
    tp_map.imwrite(out, vis)
    return out, inside


if __name__ == "__main__":
    zone = sys.argv[1] if len(sys.argv) > 1 else "fls"
    tag = sys.argv[2] if len(sys.argv) > 2 else "now"
    hwnd = F.find_hwnd()
    F.lock_window(hwnd)
    F.activate(hwnd, 1.5)
    t0 = time.time()
    shot = shot_now(tag)
    r = match(shot, zone)
    print("配准 %s 用时 %.1fs" % (r, time.time() - t0), flush=True)
    out, inside = draw(shot, zone, r, tag)
    print("图内 %d/%d  %s" % (inside, len(M.teleports(zone)), out), flush=True)
