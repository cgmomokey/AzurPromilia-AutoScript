# -*- coding: utf-8 -*-
"""F465 / F466（2026-12-30 老板口径）：闪光标记的「确认截图 + 小地图截图」留档与过期清理。

老板口径（原话要点）：
  1. 弹窗里的确认截图不要整帧大图 ——「现在打开的闪光截图里，175×125，这么大就差不多了，
     或者再大点」；「如果小地图截图大一些，这要和小地图截图差不多大，保持一致性、美观，
     因为位置可以由坐标和小地图互相二次确认」。
  2. 「源码版的一致保留三天，公开版的一天就行了」。
  3. 「小地图截图要不要带边距和放大？你看着来，合适就行，反正都会删除掉对吧」。

落地设计：
  · 目录 `marks/sparkle_shots/`，一对图共用同一个毫秒时间戳：
        ui_20261230_131556_218_fls_1684_4912.png   确认截图（闪光图标 + 右侧白色距离数字）
        mm_20261230_131556_218_fls_1684_4912.png   小地图截图（以玩家圆心为中心、带边距）
  · 两张图**统一输出 200×200**（老板要的一致性）；确认截图按原比例缩放居中、四周留深色边，
    小地图按圆盘直径 ×1.5 裁方图再缩放（自带边距 + 轻微放大）。
  · `sparkle_live.jsonl` 只新增三个附加字段：`shot` / `mm_shot`（相对 fly_sweep 的路径）、
    `shot_t`（配对时间戳）。**不改落点、不改 v/src 语义、不参与 F464 的合并中心计算**，
    纯粹是事后回溯证据。
  · 保留期：源码运行 3 天、公开版（PyInstaller EXE，sys.frozen）1 天，
    可用环境变量 FLY_SPARKLE_SHOT_DAYS 覆盖（自检用）。清理挂在 04:00 日切上，
    与 F384 的 `marks/sparkle_samples` 清理同一次触发、各自按自己的保留期算。

为什么单独建目录而不是塞进 sparkle_samples：
  F384 口径下 `marks/sparkle_samples` 是「判据样本」，带 SAMPLE_COOL 冷却、tag 有 judge/reject 之分；
  这里要的是「每个落账标记都能看到当时画面」，不该被冷却与 tag 口径影响，也不该被样本清理顺带改口径。
"""
import io
import os
import sys
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SHOT_DIR = os.path.join(HERE, "marks", "sparkle_shots")

# ---- 规格（老板：175×125 那种裁图口径，或再大点；两张图要一样大）----
SHOT_SIZE = 200          # 输出方图边长（两张图统一）
UI_MIN_W, UI_MIN_H = 160, 112   # 确认裁图原始尺寸下限，防止命中框过小裁出废图
MM_MARGIN = 1.50         # 小地图裁图边长 = 圆盘直径 × 该系数（1.5 = 带边距 + 轻微放大）

# ---- 保留期 ----
KEEP_DAYS_SRC = 3        # 源码版（老板：一致保留三天）
KEEP_DAYS_EXE = 1        # 公开版（老板：一天就行）
LOG_PATH = os.path.join(SHOT_DIR, "sparkle_shots_clean.log")


def keep_days():
    """保留天数：源码 3 天、公开版 EXE 1 天；环境变量可覆盖（自检用）。

    公开版是 PyInstaller 打出来的单文件 EXE，运行时 sys.frozen=True，
    所以不用另开配置项也不会串口径。
    """
    try:
        env = os.environ.get("FLY_SPARKLE_SHOT_DAYS")
        if env not in (None, ""):
            return max(0, int(float(env)))
    except (TypeError, ValueError):
        pass
    if getattr(sys, "frozen", False):
        return KEEP_DAYS_EXE
    return KEEP_DAYS_SRC


def game_day_start(now=None):
    """扫图日起点（04:00 翻篇），口径与 embed_map._game_day / sparkle_samples_clean 一致。

    为什么不用 now-24h：老板说的「一天」是「每天 4 点刷新地图的时候顺带删」这一个游戏日，
    滚动 24h 会让「保留 3 天」实际只剩 2 天多，跨 04:00 那批图还会提前/延后消失。
    """
    now = time.time() if now is None else float(now)
    lt = time.localtime(now - 4 * 3600)
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 4, 0, 0, 0, 0, -1))


def rel(path):
    """绝对路径 → 相对 fly_sweep 的路径（记录里存这个，整个目录搬走也不坏）。"""
    try:
        return os.path.relpath(path, HERE).replace("/", "\\")
    except (ValueError, OSError):
        return path


def resolve(path):
    """记录里的路径 → 可打开的绝对路径（相对/绝对都吃）。"""
    if not path:
        return ""
    p = str(path)
    if os.path.isabs(p):
        return p
    return os.path.join(HERE, p.replace("\\", "/"))


def _write_png(path, bgr):
    try:
        d = os.path.dirname(path)
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        ok, buf = cv2.imencode(".png", bgr)
        if not ok:
            return False
        buf.tofile(path)
        return True
    except Exception:
        return False


def _fit_square(bgr, size=SHOT_SIZE, bg=(24, 24, 24), nearest=True):
    """等比缩放后居中贴到 size×size 深色画布上（两张图尺寸一致 = 老板要的一致性）。"""
    if bgr is None or getattr(bgr, "size", 0) == 0:
        return None
    h, w = bgr.shape[:2]
    if w <= 0 or h <= 0:
        return None
    s = min(size / float(w), size / float(h))
    nw = max(1, min(size, int(round(w * s))))
    nh = max(1, min(size, int(round(h * s))))
    interp = cv2.INTER_NEAREST if nearest else cv2.INTER_LINEAR
    r = cv2.resize(bgr, (nw, nh), interpolation=interp)
    canvas = np.full((size, size, 3), bg, np.uint8)
    x0 = (size - nw) // 2
    y0 = (size - nh) // 2
    canvas[y0:y0 + nh, x0:x0 + nw] = r
    return canvas


def _crop_ui(img, cx, cy, w, h):
    """确认裁图：口径与 sparkle_judge.save_sample 完全一致（左1.2w/右2.8w/上1.3h/下2.4h）。

    那个口径是实测出来的：闪光图标本体在框内，白色距离数字紧跟在图标右侧、
    也常出现在右下角，所以右侧与下方留白比左侧上方大得多。
    """
    H, W = img.shape[0], img.shape[1]
    cx = min(max(int(cx), 0), W - 1)
    cy = min(max(int(cy), 0), H - 1)
    x0, x1 = max(0, cx - int(w * 1.2)), min(W, cx + int(w * 2.8))
    y0, y1 = max(0, cy - int(h * 1.3)), min(H, cy + int(h * 2.4))
    if x1 - x0 < 12 or y1 - y0 < 12:
        return None
    crop = img[y0:y1, x0:x1].copy()
    if crop.size == 0:
        return None
    # 太小的框把裁图撑到下限尺寸（放大而不是补黑边，保证「图标 + 数字」都还看得清）
    ch, cw = crop.shape[:2]
    scale = max(1.0, UI_MIN_W / float(cw), UI_MIN_H / float(ch))
    if scale > 1.0:
        crop = cv2.resize(crop, (int(round(cw * scale)), int(round(ch * scale))),
                          interpolation=cv2.INTER_NEAREST)
    return crop


def _crop_mm(img):
    """小地图裁图：以标定圆心为中心、边长 = 圆盘直径×1.5 的方图，带边距同时略放大。"""
    try:
        import minimap_bound as mb
        H, W = img.shape[0], img.shape[1]
        gcx, gcy, rad = mb.geometry(W, H)
    except Exception:
        H, W = img.shape[0], img.shape[1]
        s = W / 1600.0
        gcx, gcy, rad = 121.0 * s, 102.0 * s, max(20.0, 77.0 * s)
    side = int(round(max(rad * 2.0 * MM_MARGIN, 96.0)))
    side = max(48, min(side, min(W, H)))
    x0 = int(round(gcx - side / 2.0))
    y0 = int(round(gcy - side / 2.0))
    # 越界时先补黑边再裁，保证输出永远是 side×side，不会因为贴边变形
    pad_l = max(0, -x0)
    pad_t = max(0, -y0)
    pad_r = max(0, x0 + side - W)
    pad_b = max(0, y0 + side - H)
    if pad_l or pad_t or pad_r or pad_b:
        img = cv2.copyMakeBorder(img, pad_t, pad_b, pad_l, pad_r,
                                 cv2.BORDER_CONSTANT, value=(0, 0, 0))
        x0 += pad_l
        y0 += pad_t
    crop = img[y0:y0 + side, x0:x0 + side]
    if crop is None or crop.size == 0:
        return None
    return crop


def save_pair(img, det, region="", wx=None, wy=None):
    """存一对图（确认 + 小地图），返回可直接塞进 live 记录的附加字段 dict。

    失败一律返回 {}，绝不抛异常——挂机主流程不能被截图拖垮。
    """
    try:
        if img is None or getattr(img, "size", 0) == 0:
            return {}
        # det=None：本次只有小地图那一路命中（同帧 3D 视口没看到图标框），
        # 那就只出小地图截图 —— 绝不拿小地图裁图冒充「确认截图」。
        cx = cy = 0
        w = h = 0
        if det is not None:
            cx, cy = int(det[0]), int(det[1])
            w, h = max(8, int(det[2])), max(8, int(det[3]))
        now = time.time()
        stamp = time.strftime("%Y%m%d_%H%M%S", time.localtime(now)) + "_%03d" % int((now % 1) * 1000)
        reg = (region or "na").replace("\\", "").replace("/", "")
        name = "%s_%s_%d_%d" % (stamp, reg,
                                int(round(float(wx or 0))), int(round(float(wy or 0))))
        out = {"shot_t": stamp}
        ui = _crop_ui(img, cx, cy, w, h) if det is not None else None
        if ui is not None:
            sq = _fit_square(ui)
            if sq is not None:
                p = os.path.join(SHOT_DIR, "ui_" + name + ".png")
                if _write_png(p, sq):
                    out["shot"] = rel(p)
        mm = _crop_mm(img)
        if mm is not None:
            sq = _fit_square(mm, nearest=False)
            if sq is not None:
                p = os.path.join(SHOT_DIR, "mm_" + name + ".png")
                if _write_png(p, sq):
                    out["mm_shot"] = rel(p)
        # 一张都没落成时返回空 dict：live 记录里就不会出现指向不存在文件的 shot_t
        if "shot" not in out and "mm_shot" not in out:
            return {}
        return out
    except Exception:
        return {}


def exists(path):
    try:
        p = resolve(path)
        return bool(p) and os.path.isfile(p)
    except Exception:
        return False


def clean(days=None, apply=False, log_path=None, now=None):
    """按 mtime 删过期截图。返回统计 dict（也用于自检断言）。"""
    if days is None:
        days = keep_days()
    try:
        days = max(0, int(days))
    except (TypeError, ValueError):
        days = keep_days()
    now = float(now if now is not None else time.time())
    # 保留 N 天 = 含今天在内的 N 个游戏日：days=1 只留当天，days=3 留今天+前两天。
    cut = game_day_start(now) - (max(1, days) - 1) * 86400.0
    out = {"dir": SHOT_DIR, "days": days, "apply": bool(apply),
           "scanned": 0, "expired": 0, "removed": 0, "kept": 0,
           "ui": 0, "mm": 0, "other": 0, "err": 0, "miss_dir": False}
    try:
        if not os.path.isdir(SHOT_DIR):
            out["miss_dir"] = True
            return out
        names = os.listdir(SHOT_DIR)
    except OSError:
        out["miss_dir"] = True
        return out
    for nm in names:
        low = nm.lower()
        if not low.endswith((".png", ".jpg", ".jpeg")):
            continue
        p = os.path.join(SHOT_DIR, nm)
        if not os.path.isfile(p):
            continue
        out["scanned"] += 1
        if low.startswith("ui_"):
            out["ui"] += 1
        elif low.startswith("mm_"):
            out["mm"] += 1
        else:
            out["other"] += 1
        try:
            mt = os.path.getmtime(p)
        except OSError:
            out["err"] += 1
            continue
        if mt >= cut:
            out["kept"] += 1
            continue
        out["expired"] += 1
        if not apply:
            continue
        try:
            os.remove(p)
            out["removed"] += 1
        except OSError:
            out["err"] += 1
    return out


def log_clean(res, path=None):
    """清理结果写一份小日志（合法目录，失败不影响挂机）。"""
    try:
        p = path or LOG_PATH
        d = os.path.dirname(p)
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        line = ("%s  days=%s apply=%s scanned=%d expired=%d removed=%d kept=%d "
                "ui=%d mm=%d other=%d err=%d miss_dir=%s\n"
                % (time.strftime("%Y-%m-%d %H:%M:%S"), res.get("days"), res.get("apply"),
                   res.get("scanned", 0), res.get("expired", 0), res.get("removed", 0),
                   res.get("kept", 0), res.get("ui", 0), res.get("mm", 0),
                   res.get("other", 0), res.get("err", 0), res.get("miss_dir")))
        with io.open(p, "a", encoding="utf-8") as f:
            f.write(line)
        return p
    except Exception:
        return ""


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="闪光确认截图/小地图截图 过期清理")
    ap.add_argument("--days", type=int, default=None, help="保留天数（默认：源码3 / 公开版1）")
    ap.add_argument("--apply", action="store_true", help="真的删除；不加只统计")
    a = ap.parse_args()
    r = clean(a.days, a.apply)
    print(r)
    print("log:", log_clean(r))
