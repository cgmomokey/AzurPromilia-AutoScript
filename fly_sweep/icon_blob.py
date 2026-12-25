# -*- coding: utf-8 -*-
"""大地图图标色块检测：找高亮/高饱和小色块（传送点图标候选），与真值预测点做最近邻配对，
量化系统性偏移。

用法： python icon_blob.py fls tag
"""
import json
import math
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import fly_sweep as F
import mapdata as M
import tp_map
import reg_g2

TMP = os.path.join(HERE, "temp")
BOX = tp_map.MAP_BOX
SIZE = 4096


def boss_teleports(zone):
    """tp_truth 里本图的 boss 传送点（category=boss，不在 mapdata.teleports 名单内）。"""
    try:
        p = os.path.join(HERE, "marks", "tp_truth.json")
        d = json.load(open(p, encoding="utf-8"))
        out = []
        for t in ((d.get("maps") or {}).get(zone) or {}).get("boss_teleports") or []:
            if t.get("name") and t.get("lng") is not None and t.get("lat") is not None:
                out.append(t)
        return out
    except Exception:
        return []


def predictions(zone, sift_json, frame_wh=None, with_boss=False):
    """按 SIFT 变换把经纬度投影成客户区像素点。

    坐标契约：x/y 恒为「游戏客户区坐标」（与 MAP_BOX、click_shot 同一套）。
    frame_wh=(w,h) 或 json 里自带时，对每个点标 inside；inside=False 的点禁止点击。
    with_boss=True 时把 tp_truth 的 boss 传送点也纳入预测表（默认不纳入，保持旧行为）。
    """
    raw = json.load(open(sift_json, encoding="utf-8"))
    d = raw.get("z") or {}
    if not d:
        return []
    if frame_wh is None:
        fw = raw.get("frame_wh")
        frame_wh = (int(fw[0]), int(fw[1])) if fw else None
    t = math.radians(d["rot"])
    A = np.float64([[d["s"] * math.cos(t), -d["s"] * math.sin(t), d["ox"]],
                    [d["s"] * math.sin(t), d["s"] * math.cos(t), d["oy"]]])
    src = [{"name": tp["name"], "lng": tp["lng"], "lat": tp["lat"]} for tp in M.teleports(zone)]
    if with_boss:
        src += [{"name": b["name"], "lng": b["lng"], "lat": b["lat"]} for b in boss_teleports(zone)]
    out = []
    for tp in src:
        px, py = M.map_to_px(M.ZONES[zone], tp["lng"], tp["lat"], SIZE)
        sx = float(A[0, 0] * px + A[0, 1] * py + A[0, 2] + BOX[0])
        sy = float(A[1, 0] * px + A[1, 1] * py + A[1, 2] + BOX[1])
        if frame_wh:
            w, h = frame_wh
            ok = (BOX[0] + 10 <= sx <= min(BOX[2], w) - 10
                  and BOX[1] + 10 <= sy <= min(BOX[3], h) - 10)
        else:
            ok = BOX[0] + 10 <= sx <= BOX[2] - 10 and BOX[1] + 10 <= sy <= BOX[3] - 10
        out.append({"name": tp["name"], "x": sx, "y": sy, "inside": bool(ok)})
    return out


def near_blob(shot, x, y, r=46):
    """在预测点附近找图标色块（这才是「识别图」那一步）。

    返回 (ok, dist, blob)。预测点只是先验，必须被一个真实亮块盖章才允许点击。
    """
    cands, _ = blobs(shot)
    best, bd = None, 1e9
    for c in cands:
        d = math.hypot(c["x"] - x, c["y"] - y)
        if d < bd:
            best, bd = c, d
    if best is None:
        return False, None, None
    return (bd <= r), round(bd, 1), best


def hit_stats(shot, preds, r=46):
    """整张图的识别健康度：命中数 / 图内点数，用于链路自检。"""
    cands, _ = blobs(shot)
    inside = [p for p in preds if p.get("inside", True)]
    hit = 0
    for p in inside:
        if any(math.hypot(c["x"] - p["x"], c["y"] - p["y"]) <= r for c in cands):
            hit += 1
    return {"blobs": len(cands), "inside": len(inside), "hit": hit,
            "ratio": round(hit / float(len(inside)), 3) if inside else 0.0}


def blobs(shot):
    sub = shot[BOX[1]:BOX[3], BOX[0]:BOX[2]]
    hsv = cv2.cvtColor(sub, cv2.COLOR_BGR2HSV)
    h, s, v = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    mask = ((v > 170) & ((s > 90) | (s < 40))).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    n, lab, stats, cent = cv2.connectedComponentsWithStats(mask, 8)
    out = []
    for i in range(1, n):
        x, y, w, hh, area = stats[i]
        if area < 40 or area > 2500:
            continue
        if w < 6 or hh < 6 or w > 60 or hh > 60:
            continue
        fill = area / float(w * hh)
        if fill < 0.35:
            continue
        cx, cy = cent[i]
        hue = float(np.median(h[lab == i]))
        sat = float(np.median(s[lab == i]))
        out.append({"x": cx + BOX[0], "y": cy + BOX[1], "w": int(w), "h": int(hh),
                    "area": int(area), "fill": round(fill, 2), "hue": int(hue), "sat": int(sat)})
    return out, mask


def main():
    zone = sys.argv[1] if len(sys.argv) > 1 else "fls"
    tag = sys.argv[2] if len(sys.argv) > 2 else "blob"
    hwnd = F.find_hwnd()
    F.lock_window(hwnd)
    F.activate(hwnd, 1.2)
    shot = reg_g2.shot_now(tag)
    preds = predictions(zone, os.path.join(TMP, "sift_%s_sift1.json" % zone))
    bl, mask = blobs(shot)
    print("色块候选 %d 个，预测点 %d 个" % (len(bl), len(preds)))
    vis = shot.copy()
    for b in bl:
        cv2.rectangle(vis, (int(b["x"] - b["w"] / 2), int(b["y"] - b["h"] / 2)),
                      (int(b["x"] + b["w"] / 2), int(b["y"] + b["h"] / 2)), (255, 0, 255), 1)
    rows = []
    for p in preds:
        best, bd = None, 1e9
        for b in bl:
            d = math.hypot(b["x"] - p["x"], b["y"] - p["y"])
            if d < bd:
                bd, best = d, b
        if not (BOX[0] < p["x"] < BOX[2] and BOX[1] < p["y"] < BOX[3]):
            print("  %-14s 预测图外 (%.0f,%.0f)" % (p["name"], p["x"], p["y"]))
            continue
        if best is None or bd > 45:
            print("  %-14s 无近邻 (%.0f,%.0f) 最近 %.0f" % (p["name"], p["x"], p["y"], bd))
            continue
        dx, dy = best["x"] - p["x"], best["y"] - p["y"]
        rows.append([p["name"], dx, dy])
        print("  %-14s 预测(%.0f,%.0f) 色块(%.0f,%.0f) 偏移(%+.1f,%+.1f) d=%.1f 尺寸%dx%d 填充%.2f"
              % (p["name"], p["x"], p["y"], best["x"], best["y"], dx, dy, bd,
                 best["w"], best["h"], best["fill"]))
        cv2.drawMarker(vis, (int(p["x"]), int(p["y"])), (0, 0, 255), cv2.MARKER_CROSS, 18, 1)
        cv2.line(vis, (int(p["x"]), int(p["y"])), (int(best["x"]), int(best["y"])), (0, 255, 0), 1)
    if rows:
        arr = np.float32([[r[1], r[2]] for r in rows])
        print("偏移均值 (%+.1f,%+.1f) 标准差 (%.1f,%.1f) n=%d"
              % (arr[:, 0].mean(), arr[:, 1].mean(), arr[:, 0].std(), arr[:, 1].std(), len(rows)))
    tp_map.imwrite(os.path.join(TMP, "blob_%s_%s.jpg" % (zone, tag)), vis)
    tp_map.imwrite(os.path.join(TMP, "blobmask_%s_%s.png" % (zone, tag)), mask)


if __name__ == "__main__":
    main()
