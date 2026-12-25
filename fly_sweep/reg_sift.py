# -*- coding: utf-8 -*-
"""用 SIFT 特征匹配求底图->屏幕的相似变换（对贴图风格差异、雾化更鲁棒）。

用法： python reg_sift.py fls [tag]
输出： s / 旋转角 / 位移 / 内点数，并画匹配点与预测点
"""
import hashlib
import json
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
CACHE = os.path.join(TMP, "cache")
BOX = tp_map.MAP_BOX
SIZE = 4096
_C = {}
CACHE_SCHEMA = "1"
# 常驻调用方的环境开关：置 1 时本进程不再抢前台（SIFT 是纯图像运算，不需要窗口状态；
# 抢前台的事由调用方在每个动作前做一次，已经验证过前台就别每个子进程再睡 1.2s）
NO_ACTIVATE = os.environ.get("REG_NO_ACTIVATE") == "1"


def _ckey(png, work):
    st = os.stat(png)
    raw = "|".join([os.path.abspath(png), str(st.st_mtime_ns), str(st.st_size),
                    str(work), cv2.__version__, CACHE_SCHEMA])
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def base_kp(zone, work=2048):
    """底图特征：进程内 LRU + 磁盘 npz 冷启动缓存。

    以前每个 reg_sift 子进程都要重新解码 4096 PNG（0.30s）再重算 17870 个特征（0.34s），
    实测单次配准 1.7~1.9s 里这一半是纯重复劳动。
    """
    key = (zone, work)
    if key in _C:
        return _C[key]
    png = M.base_map_png(zone)
    cp = None
    try:
        os.makedirs(CACHE, exist_ok=True)
        cp = os.path.join(CACHE, "base_%s_%d_%s.npz" % (zone, work, _ckey(png, work)))
        if os.path.exists(cp):
            with np.load(cp) as d:
                _C[key] = (d["pts"], d["des"])
            print("底图特征: %d (磁盘缓存)" % len(_C[key][0]), flush=True)
            return _C[key]
    except Exception as e:
        print("底图缓存读取失败，回退现算: %s" % e, flush=True)
    g = cv2.cvtColor(tp_map.imread(png), cv2.COLOR_BGR2GRAY)
    k = SIZE / float(work)
    g2 = cv2.resize(g, (work, work), interpolation=cv2.INTER_AREA)
    sift = cv2.SIFT_create(nfeatures=20000)
    kp, des = sift.detectAndCompute(g2, None)
    pts = np.float32([[p.pt[0] * k, p.pt[1] * k] for p in kp])
    _C[key] = (pts, des)
    print("底图特征: %d" % len(kp), flush=True)
    if cp:
        try:
            np.savez_compressed(cp, pts=pts, des=des)
        except Exception as e:
            print("底图缓存写入失败: %s" % e, flush=True)
    return _C[key]


def foreground(hwnd):
    try:
        import ctypes
        return ctypes.windll.user32.GetForegroundWindow() == int(hwnd)
    except Exception:
        return False


def main():
    zone = sys.argv[1] if len(sys.argv) > 1 else "fls"
    tag = sys.argv[2] if len(sys.argv) > 2 else "sift"
    hwnd = F.find_hwnd()
    F.lock_window(hwnd)
    if NO_ACTIVATE:
        pass                                   # 调用方已保证前台，本进程只做纯图像运算
    elif foreground(hwnd):
        pass                                   # 已在前台，别白睡 1.2s
    else:
        F.activate(hwnd, 1.2)
    jp = os.path.join(TMP, "sift_%s_%s.json" % (zone, tag))
    try:
        shot = reg_g2.shot_now(tag)
    except Exception as e:                     # LockLost / CoordSuspect：宁可不配对，也不输出可疑坐标
        err = type(e).__name__
        print("截图失败 %s: %s" % (err, e), flush=True)
        json.dump({"z": {}, "zone": zone, "err": err, "msg": str(e)},
                  open(jp, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        sys.exit(2)
    sub = shot[BOX[1]:BOX[3], BOX[0]:BOX[2]]
    g = cv2.cvtColor(sub, cv2.COLOR_BGR2GRAY)
    sift = cv2.SIFT_create(nfeatures=12000)
    kp2, des2 = sift.detectAndCompute(g, None)
    pts2 = np.float32([p.pt for p in kp2])
    print("屏幕特征: %d" % len(kp2), flush=True)
    bpts, bdes = base_kp(zone)
    if des2 is None or bdes is None:
        print("特征为空")
        return
    # trees=5/checks=16：实测 18 帧对比经 checks=80 变化 |dox|/|doy| <= 0.2px、内点差 0.5~1.5%，
    # 匹配耗时 0.387s -> 0.139s。内点 <100 的垃圾帧本来就被 INL_OK 门禁挡掉，不影响判据。
    flann = cv2.FlannBasedMatcher(dict(algorithm=1, trees=5), dict(checks=16))
    m = flann.knnMatch(bdes.astype(np.float32), des2.astype(np.float32), k=2)
    good = [a for a, b in m if a.distance < 0.75 * b.distance]
    print("ratio 筛选后: %d" % len(good), flush=True)
    if len(good) < 8:
        print("匹配不足")
        return
    src = np.float32([bpts[a.queryIdx] for a in good]).reshape(-1, 1, 2)
    dst = np.float32([pts2[a.trainIdx] for a in good]).reshape(-1, 1, 2)
    A, inl = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC,
                                         ransacReprojThreshold=4.0, maxIters=8000,
                                         confidence=0.995)
    if A is None:
        print("求变换失败")
        return
    inl = inl.ravel().astype(bool)
    s = float(np.hypot(A[0, 0], A[0, 1]))
    rot = float(np.degrees(np.arctan2(A[0, 1], A[0, 0])))
    r = {"s": round(s, 5), "rot": round(rot, 3), "ox": round(float(A[0, 2]), 1),
         "oy": round(float(A[1, 2]), 1), "inliers": int(inl.sum()), "good": len(good)}
    # ── F249（2026-12-12）配准质量度量 ──────────────────────────────────────
    # 原来只写 inliers 一个数。但 10:58 雷冠牦失败帧 inliers=253（远超 INL_OK=100），
    # x 方向却比成功帧（534）偏 82px —— 内点全挤在一角也能凑够数，光看总数发现不了
    # 「解是局部拟合出来的」。这里补三个与总数无关的量，供 mapsafe.trust() 判可信度：
    #   in_ratio 内点/良匹配   （解对全图匹配的解释力）
    #   cover    内点落进 3×3 网格的格数（1..9，视野四周都参与才可信）
    #   med      内点重投影中位误差 px（同一解的自洽程度）
    # 只加字段、不改 s/ox/oy/inliers 语义，旧调用方读到的值一个不变。
    try:
        n_in = int(inl.sum())
        src_a = src.reshape(-1, 2)[inl]
        dst_a = dst.reshape(-1, 2)[inl]
        if n_in:
            pred = (A[:, :2] @ src_a.T).T + A[:, 2]
            med = float(np.median(np.hypot(*(pred - dst_a).T)))
            hh, ww = g.shape[:2]
            gx = np.clip((dst_a[:, 0] / max(1.0, float(ww)) * 3).astype(int), 0, 2)
            gy = np.clip((dst_a[:, 1] / max(1.0, float(hh)) * 3).astype(int), 0, 2)
            cover = len(set(zip(gx.tolist(), gy.tolist())))
            # span：内点在外接矩形里铺开的范围（占屏比例），配合 cover 一起看是否局部解
            span = float(min(np.ptp(dst_a[:, 0]) / max(1.0, float(ww)),
                             np.ptp(dst_a[:, 1]) / max(1.0, float(hh))))
        else:
            med, cover, span = 99.0, 0, 0.0
        r.update({"in_ratio": round(n_in / float(max(1, len(good))), 3),
                  "cover": int(cover), "med": round(med, 2), "span": round(span, 3)})
    except Exception as _e:
        # 度量算不出来不能拖垮配准本身：记一个 q_err，mapsafe.trust() 会按"无质量字段"处理
        r.update({"q_err": repr(_e)[:80]})
    print("变换:", r, flush=True)
    vis = shot.copy()
    inside = 0
    for t in M.teleports(zone):
        px, py = M.map_to_px(M.ZONES[zone], t["lng"], t["lat"], SIZE)
        sx = px * A[0, 0] + py * A[0, 1] + A[0, 2] + BOX[0]
        sy = px * A[1, 0] + py * A[1, 1] + A[1, 2] + BOX[1]
        ok = BOX[0] + 10 <= sx <= BOX[2] - 10 and BOX[1] + 10 <= sy <= BOX[3] - 10
        inside += 1 if ok else 0
        cv2.drawMarker(vis, (int(sx), int(sy)), (0, 255, 0) if ok else (0, 0, 255),
                       cv2.MARKER_CROSS, 22, 2)
        print("  %-14s (%.0f,%.0f) %s" % (t["name"], sx, sy, "图内" if ok else "图外"), flush=True)
    for pt2 in dst[inl][:400]:
        cv2.circle(vis, (int(pt2[0][0]) + BOX[0], int(pt2[0][1]) + BOX[1]), 3, (255, 0, 255), -1)
    out = os.path.join(TMP, "sift_%s_%s.jpg" % (zone, tag))
    tp_map.imwrite(out, vis)
    json.dump({"z": r, "zone": zone, "frame_wh": [shot.shape[1], shot.shape[0]],
               "space": reg_g2.COORD_SPACE,
               "box": list(BOX)},
              open(os.path.join(TMP, "sift_%s_%s.json" % (zone, tag)), "w",
                   encoding="utf-8"), ensure_ascii=False, indent=1)
    print("图内 %d/%d -> %s" % (inside, len(M.teleports(zone)), out), flush=True)


if __name__ == "__main__":
    main()
