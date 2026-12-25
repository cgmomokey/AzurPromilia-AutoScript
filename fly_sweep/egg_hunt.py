#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
蓝色星原 精灵蛋识别（纯屏幕视觉，只读，不改游戏内存）
========================================================
支持两类画面标记：
  A. 远处“发现蛋”UI：白色圆盘 + 金色蝴蝶图标 + 下方距离数字（例如 10m）
     这个 UI 在 100 多米外、蛋本体还看不见时就会出现在屏幕上，是主要的早期提示。
  B. 近处精灵蛋图标：实心白色蛋壳 + 琥珀黄花纹 + 下方距离数字（例如 9m）

做法：
  1) 只在画面中部找（排除左上小地图、底部 HUD、左右边缘）；
  2) 找"白色小块"，且下方要带距离数字；
  3) 按填充率/宽高比/金色占比区分“圆盘 UI(pin)”和“蛋壳图标(shell)”；
  4) 远处 UI 优先（发现即追），近处蛋壳图标用于最后贴近确认。

对外接口：
  find(img) -> Egg | None     img 为客户区 RGB numpy 数组
  Egg: cx, cy, w, h, score / desc()

依赖：numpy、cv2（cv2 缺失时退化为按行游程合并的简易版本）
"""
import math

import numpy as np

try:
    import cv2
except Exception:                 # pragma: no cover
    cv2 = None

# 搜索窗口（相对客户区比例）
ROI_TOP_RATIO = 0.14          # 避开小地图与顶部信息
ROI_BOT_RATIO = 0.88          # 避开底部技能栏
ROI_LEFT_RATIO = 0.05
ROI_RIGHT_RATIO = 0.95

EGG_W_MIN, EGG_W_MAX = 14, 300  # 图标宽度范围(px)：近处会撑大
EGG_H_MIN, EGG_H_MAX = 14, 340
AMBER_MIN = 20                # 白块内至少这么多琥珀像素（蛋壳花纹）
AMBER_STRONG = 45             # 花纹够多时可单独作为确认依据
FILL_MIN = 0.48               # 白像元占 bbox 比例下限（蛋壳是实心白，填充率高，可排除大片景物）
TEXT_BELOW_MIN = 8            # 图标下方"距离数字"应有的白像素数（关键判据）
TEXT_GAP = (3, 34)            # 数字相对图标底边的纵向偏移范围(px)

# ---- 远处"发现蛋"UI（白色圆盘 + 金色蝴蝶 + 下方距离数字，固定尺寸，100m 外就出现）----
PIN_FILL = (0.28, 0.86)       # 圆盘白像元填充率（圆环+蝴蝶，填充率比实心蛋壳低）
PIN_AR = (0.78, 1.32)         # 宽高比接近 1
PIN_AMBER_RATIO = 0.14        # 盘面金色像素占比很小（蝴蝶图标）
PIN_H_MAX = 110               # 远处 UI 高度上限(px)
# 2026-12-04 改版：用新 UI 截图（白圆盘 + 绿箭头 + 距离文字）当模板，并做结构校验
PIN_TPL = "templates/egg_pin2.png"  # 远处"发现蛋"UI 模板（整块 UI：圆盘+绿箭头+距离文字）
PIN_SCALES = (0.70, 0.80, 0.85, 0.90, 1.00, 1.10, 1.20)
PIN_COARSE_MIN = 0.72              # 0.5x 粗搜相似度下限
PIN_MATCH_MIN = 0.80               # 全分辨率确认相似度下限
PIN_DISC_XY = (0.43, 0.30)         # 模板内白色圆盘中心（归一化坐标）
PIN_WHITE_MIN = 260                # 模板结构校验：白像元下限
PIN_AMBER_MIN = 25                 # 模板结构校验：金色蝴蝶像元下限
PIN_GREEN_MIN = 12                 # 模板结构校验：绿箭头像元下限
GREEN_H_RANGE = (68, 90)           # 绿箭头 HSV 色域（OpenCV H 0-180）
GREEN_S_MIN = 110
GREEN_V_MIN = 110


class Egg(object):
    def __init__(self, cx, cy, w, h, score, has_text=False, kind="shell", arrow=None):
        self.cx, self.cy, self.w, self.h, self.score = cx, cy, w, h, score
        self.has_text = has_text
        self.kind = kind              # shell=近处蛋壳图标 / pin=远处"发现蛋"UI圆盘
        self.arrow = arrow            # pin 专用：绿箭头信息 dict(gx,gy,ang,tip,n,wide,high)

    def __repr__(self):
        return "<Egg(%s) (%d,%d) %dx%d s=%.2f%s>" % (self.kind, self.cx, self.cy, self.w,
                                                    self.h, self.score,
                                                    " T" if self.has_text else "")

    def desc(self):
        s = "%s@(%d,%d) 宽%dpx 高%dpx%s" % (
            "远处发现蛋UI" if self.kind == "pin" else "精灵蛋图标",
            self.cx, self.cy, self.w, self.h, " 带距离" if self.has_text else "")
        if self.arrow:
            s += " 绿箭头%.0f°(尖%.0f°,%dpx)" % (self.arrow["ang"], self.arrow["tip"],
                                               self.arrow["n"])
        return s


def masks(img):
    """白/乳白壳 + 琥珀花纹。放宽以适配不同光照（黄昏/夜晚/逆光）。"""
    a = img.astype(np.int16)
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    mx = np.maximum(np.maximum(r, g), b)
    mn = np.minimum(np.minimum(r, g), b)
    sat = mx - mn
    bright = (mx >= 150) & (sat <= 60)                       # 明亮且接近中性
    cream = (r >= 175) & (g >= 168) & (b >= 140) & (sat <= 85)  # 偏暖的乳白
    white = (bright | cream) & (mn >= 130)
    amber = ((r >= 150) & (g >= 95) & (b <= 125) & ((r - b) >= 55) & ((r - g) >= 25))
    return white.astype(np.uint8), amber.astype(np.uint8)


def _runs(row):
    """一行里连续为 1 的区间 [(x0,x1)]。"""
    if not row.any():
        return []
    d = np.diff(np.r_[0, row.astype(np.int8), 0])
    s = np.nonzero(d == 1)[0]
    e = np.nonzero(d == -1)[0]
    return list(zip(s.tolist(), (e - 1).tolist()))


def _blobs(mask):
    """返回 [(x0,y0,x1,y1)] 白色连通块 bbox 列表。"""
    if cv2 is not None:
        n, lab, stats, cent = cv2.connectedComponentsWithStats(mask, connectivity=8)
        return [(int(stats[i][0]), int(stats[i][1]),
                 int(stats[i][0] + stats[i][2] - 1), int(stats[i][1] + stats[i][3] - 1))
                for i in range(1, n) if stats[i][4] >= 20]
    # 退化路径：按行游程 + 上下行重叠合并（bbox 近似，足够筛蛋）
    out, prev = [], []
    h = mask.shape[0]
    for y in range(h):
        cur = []
        for x0, x1 in _runs(mask[y]):
            merged = None
            for b in prev:
                if not (x1 < b[0] - 1 or x0 > b[1] + 1):
                    if merged is None:
                        merged = b
                        merged[0] = min(merged[0], x0); merged[1] = max(merged[1], x1); merged[3] = y
                    else:                       # 与多个块相通，合并到第一个
                        merged[0] = min(merged[0], b[0]); merged[1] = max(merged[1], b[1])
                        b[4] = -1                   # 标记已并入
            if merged is None:
                merged = [x0, x1, y, y, 1]
            cur.append(merged)
        for b in prev:
            if b[4] != -1 and b not in cur:
                if b[3] - b[2] >= 3:
                    out.append((b[0], b[2], b[1], b[3]))
        prev = [b for b in cur if b[4] != -1]
    for b in prev:
        if b[3] - b[2] >= 3:
            out.append((b[0], b[2], b[1], b[3]))
    return out


def _integral(mask):
    return np.pad(mask.astype(np.int32).cumsum(0).cumsum(1), ((1, 0), (1, 0)), mode="constant")


_pin_tpl_cache = [None, None]


def _pin_template():
    """读取远处发现蛋 UI 模板（只读一次）。"""
    if _pin_tpl_cache[0] is not None:
        return _pin_tpl_cache[0]
    tpl = None
    try:
        import os
        from PIL import Image
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), PIN_TPL)
        tpl = np.array(Image.open(path).convert("RGB"))
    except Exception:
        tpl = None
    _pin_tpl_cache[0] = tpl
    _pin_tpl_cache[1] = True
    return tpl


def _green_mask(sub_rgb):
    """绿箭头的绿色掩码（HSV 窄色域，避开场景植被）。"""
    if cv2 is None or sub_rgb is None or sub_rgb.size == 0:
        return None
    hsv = cv2.cvtColor(sub_rgb, cv2.COLOR_RGB2HSV)
    return ((hsv[:, :, 0] >= GREEN_H_RANGE[0]) & (hsv[:, :, 0] <= GREEN_H_RANGE[1])
            & (hsv[:, :, 1] >= GREEN_S_MIN) & (hsv[:, :, 2] >= GREEN_V_MIN)).astype(np.uint8)


def _pin_struct(sub_rgb):
    """UI 结构校验：白圆盘 + 金色蝴蝶 + 绿箭头三者都要有，避免误匹配。
    返回 (ok, dict(white, amber, green))。"""
    a = sub_rgb.astype(np.int16)
    mx = a.max(2); mn = a.min(2)
    r, g, b = a[:, :, 0], a[:, :, 1], a[:, :, 2]
    white = ((mx >= 175) & ((mx - mn) <= 50))
    amber = ((r >= 150) & (g >= 95) & (b <= 130) & ((r - b) >= 55) & ((r - g) >= 25))
    gm = _green_mask(sub_rgb)
    gp = int(gm.sum()) if gm is not None else 0
    pix = {"white": int(white.sum()), "amber": int(amber.sum()), "green": gp}
    ok = (pix["white"] >= PIN_WHITE_MIN and pix["amber"] >= PIN_AMBER_MIN
          and gp >= PIN_GREEN_MIN)
    return ok, pix


def _arrow_info(sub_rgb):
    """绿箭头几何：像素数、相对圆盘中心的方位角 ang、尖端方向 tip、外接尺寸。
    角度为屏幕坐标系（0°=正右，顺时针为正，±180°）。"""
    gm = _green_mask(sub_rgb)
    if gm is None:
        return None
    ys, xs = np.nonzero(gm)
    if len(xs) < 8:
        return None
    H, W = gm.shape
    gx, gy = float(xs.mean()), float(ys.mean())
    dx0, dy0 = PIN_DISC_XY[0] * W, PIN_DISC_XY[1] * H
    ang = math.degrees(math.atan2(gy - dy0, gx - dx0))
    d = np.hypot(xs - gx, ys - gy)
    i = int(d.argmax())
    tip = math.degrees(math.atan2(float(ys[i]) - gy, float(xs[i]) - gx))
    return {"gx": gx, "gy": gy, "ang": round(ang, 1), "tip": round(tip, 1),
            "n": int(len(xs)), "wide": int(xs.max() - xs.min() + 1),
            "high": int(ys.max() - ys.min() + 1)}


def find_pin(img):
    """找"远处发现蛋"UI（白圆盘 + 绿箭头 + 距离文字）。
    两级匹配：0.5 倍粗搜定位 → 全分辨率小窗确认 → 结构校验 → 算绿箭头方位。
    返回 (cx, cy, w, h, score, arrow) 或 None。"""
    if cv2 is None:
        return None
    tpl = _pin_template()
    if tpl is None:
        return None
    th, tw = tpl.shape[:2]
    try:
        gray = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
        tgray = cv2.cvtColor(tpl, cv2.COLOR_RGB2GRAY)
        H, W = gray.shape
        small = cv2.resize(gray, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
        # ① 0.5x 粗搜
        best = None
        for sc in PIN_SCALES:
            w2, h2 = int(round(tw * 0.5 * sc)), int(round(th * 0.5 * sc))
            if w2 < 10 or h2 < 8 or w2 >= small.shape[1] or h2 >= small.shape[0]:
                continue
            t = cv2.resize(tgray, (w2, h2), interpolation=cv2.INTER_AREA)
            res = cv2.matchTemplate(small, t, cv2.TM_CCOEFF_NORMED)
            _, mx, _, ml = cv2.minMaxLoc(res)
            if mx >= PIN_COARSE_MIN and (best is None or mx > best[0]):
                best = (float(mx), sc, ml)
        if best is None:
            return None
        _, sc, (sx, sy) = best
        # ② 全分辨率小窗确认（尺度再细扫一遍）
        tw2, th2 = int(round(tw * sc)), int(round(th * sc))
        pad = 10
        rx0, ry0 = max(0, sx * 2 - pad), max(0, sy * 2 - pad)
        rx1, ry1 = min(W, sx * 2 + tw2 + pad), min(H, sy * 2 + th2 + pad)
        sub = gray[ry0:ry1, rx0:rx1]
        if sub.shape[0] <= th2 or sub.shape[1] <= tw2:
            return None
        fine = None
        for k in (0.94, 1.0, 1.06):
            w3, h3 = int(round(tw2 * k)), int(round(th2 * k))
            if w3 >= sub.shape[1] or h3 >= sub.shape[0]:
                continue
            t = cv2.resize(tgray, (w3, h3), interpolation=cv2.INTER_AREA)
            res = cv2.matchTemplate(sub, t, cv2.TM_CCOEFF_NORMED)
            _, mx, _, ml = cv2.minMaxLoc(res)
            if fine is None or mx > fine[0]:
                fine = (float(mx), ml, w3, h3)
        if fine is None or fine[0] < PIN_MATCH_MIN:
            return None
        mv, (fx, fy), w3, h3 = fine
        fx, fy = fx + rx0, fy + ry0
        # ③ 结构校验 + 绿箭头
        sub_rgb = img[fy:fy + h3, fx:fx + w3]
        ok, pix = _pin_struct(sub_rgb)
        if not ok:
            return None
        arrow = _arrow_info(sub_rgb)
        return (fx + w3 // 2, fy + h3 // 2, w3, h3, mv, arrow)
    except Exception:
        return None


def find(img, debug=False):
    """在客户区图像里找精灵蛋标记，返回 Egg 或 None（debug=True 返回候选列表）。
    img 为 None（抓屏失败/窗口不可见）时直接返回 None，不抛异常。"""
    if img is None:
        return [] if debug else None
    h, w = img.shape[:2]
    white, amber = masks(img)
    y0 = int(h * ROI_TOP_RATIO); y1 = int(h * ROI_BOT_RATIO)
    x0 = int(w * ROI_LEFT_RATIO); x1 = int(w * ROI_RIGHT_RATIO)
    roi = np.zeros((h, w), np.uint8)
    roi[y0:y1, x0:x1] = 1
    m = white & roi
    if not m.any():
        return None
    pin = find_pin(img)
    if pin is not None:
        cx, cy, pw, ph, sc, arrow = pin
        e = Egg(cx, cy, pw, ph, sc, True, "pin", arrow=arrow)
        return [e] if debug else e
    iw, ia = _integral(white), _integral(amber)
    cands = []
    for bx0, by0, bx1, by1 in _blobs(m):
        bw = bx1 - bx0 + 1
        bh = by1 - by0 + 1
        if bw < EGG_W_MIN or bw > EGG_W_MAX or bh < EGG_H_MIN or bh > EGG_H_MAX:
            continue
        area = bw * bh
        wpix = int(iw[by1 + 1, bx1 + 1] - iw[by0, bx1 + 1] - iw[by1 + 1, bx0] + iw[by0, bx0])
        apix = int(ia[by1 + 1, bx1 + 1] - ia[by0, bx1 + 1] - ia[by1 + 1, bx0] + ia[by0, bx0])
        cx = (bx0 + bx1) // 2
        cy = (by0 + by1) // 2
        # 关键判据：蛋标记下方会跟一段"距离数字"（9m 之类）的白字
        ty0, ty1 = by1 + TEXT_GAP[0], min(h - 1, by1 + TEXT_GAP[1])
        tx0, tx1 = max(0, bx0 - 20), min(w - 1, bx1 + 20)
        tpx = 0
        if ty1 > ty0:
            tpx = int(iw[ty1 + 1, tx1 + 1] - iw[ty0, tx1 + 1] - iw[ty1 + 1, tx0] + iw[ty0, tx0])
        has_text = tpx >= TEXT_BELOW_MIN
        fill = wpix / float(area)
        ar = bw / float(bh)
        amr = apix / float(area)
        # 近处蛋壳图标：实心白蛋 + 大片琥珀花纹，略高，填充率高
        shell_ok = (fill >= 0.55 and 20 <= bw <= 220 and 20 <= bh <= 260
                    and (bh >= bw * 0.70 and bh <= bw * 2.0)
                    and apix >= AMBER_MIN and amr >= 0.06)
        # 远处"发现蛋"UI：白色圆盘（圆环+蝴蝶，填充率偏低）+ 小金色蝴蝶 + 必带距离文字
        pin_ok = (has_text and PIN_FILL[0] <= fill <= PIN_FILL[1]
                  and PIN_AR[0] <= ar <= PIN_AR[1] and bh <= PIN_H_MAX
                  and amr <= PIN_AMBER_RATIO and apix >= 12)
        if shell_ok:
            kind = "shell"
        elif pin_ok:
            kind = "pin"
        else:
            continue
        score = fill + min(apix, 200) / 400.0 + (0.5 if has_text else 0.0)
        cands.append(Egg(cx, cy, bw, bh, score, has_text, kind))
    if not cands:
        return None
    # 优先"带距离数字"的候选；都没有时退回全部候选
    txt = [e for e in cands if e.has_text]
    pool = txt if txt else cands
    # 排序：越靠下、越大 = 越近；远处 UI 圆盘尺寸固定，靠 cy 判断即可
    pool.sort(key=lambda e: (e.cy * 0.6 + e.h * 2.0), reverse=True)
    if debug:
        return pool
    return pool[0]


if __name__ == "__main__":
    import sys, time
    sys.path.insert(0, ".")
    img = None
    if len(sys.argv) > 1 and sys.argv[1].isdigit() and int(sys.argv[1]):
        import minimap_bound as MB
        img = MB.grab_client(int(sys.argv[1]))
    elif len(sys.argv) > 2:
        from PIL import Image
        img = np.array(Image.open(sys.argv[2]).convert("RGB"))
    if img is None:
        print("用法: egg_hunt.py <hwnd> 或 egg_hunt.py 0 <png>"); sys.exit(1)
    t = time.time()
    c = find(img, debug=True) or []
    for e in c[:6]:
        print(e)
    el = (time.time() - t) * 1000 / max(1, len(c) + 1)
    print("best:", (c[0] if c else None), "单次约 %.0fms" % el)
