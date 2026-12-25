# -*- coding: utf-8 -*-
"""digit_ocr.py —— 游戏内距离数字 OCR（F385 新建）

老板口径：
  「游戏里标识距离的数字模板是通用的，不只是闪光距离，蛋的距离、宝箱距离都是相同的字体。
    标准化，以后找蛋也能通用。」

因此本模块**不绑定任何图标**，只认「白色数字 + 紧跟的小写 m」这套 UI 字体：
  · read_number(frame, box)            —— 给框，读出框内数字串（通用入口）
  · read_distance(frame, icon_box)     —— 给图标框，读它下方的距离米数（闪光/蛋/宝箱通用）
  · scan_meter_labels(frame)           —— 不给框，全帧扫「数字+m」标签，返回全部

原理：模板匹配（纯 cv2，不依赖 onnx/tesseract，符合项目「定位只走内置视觉」红线）。
模板来自 F385 真机采集的带真值字形（assets/digit_tpl/<0-9>/*.png，归一化 16x22）。

使用示例：
    import digit_ocr
    r = digit_ocr.read_distance(img, (x, y, w, h))     # 闪光图标框
    if r["ok"]:
        meters = r["m"]                                # 22
    for lab in digit_ocr.scan_meter_labels(img):       # 不知道图标在哪时
        print(lab["m"], lab["box"])
"""
import os
import glob

import cv2
import numpy as np

GLY_W, GLY_H = 16, 22          # 模板归一化尺寸
MIN_CONF = 0.65   # ★F421：0.70 -> 0.65。实测今日 57 条真点里正确链的单字最低置信下限就是 0.664，
                  # 原来的 0.70 把 s14/s32（108m）这类本来读对的串整串卡掉。
MAX_DIST_M = 999               # 合法距离上限

_TPL_CACHE = None


def _tpl_dir():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "digit_tpl")


def _load_tpl():
    """懒加载模板：{字符: [(norm_img, aspect), ...]}"""
    global _TPL_CACHE
    if _TPL_CACHE is not None:
        return _TPL_CACHE
    d = _tpl_dir()
    tpl = {}
    for ch in "0123456789":
        sub = os.path.join(d, ch)
        if not os.path.isdir(sub):
            continue
        arr = []
        for p in sorted(glob.glob(os.path.join(sub, "*.png"))):
            im = cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_GRAYSCALE)
            if im is None:
                continue
            if im.shape != (GLY_H, GLY_W):
                im = cv2.resize(im, (GLY_W, GLY_H), interpolation=cv2.INTER_AREA)
            arr.append(((im > 127).astype(np.uint8), None))
        if arr:
            tpl[ch] = arr
    _TPL_CACHE = tpl
    return tpl


def tpl_ready():
    """模板是否已就绪（至少 0-9 各有 1 个样本）"""
    t = _load_tpl()
    return all(ch in t and t[ch] for ch in "0123456789")


# ★ F387：两套白字阈值。严(V>=183,S<=88)=F385 原口径，近距准、远距会把变淡的字切断读小；
#   松(V>=160,S<=110) 远距字形完整、但近距会把相邻杂字串进来读大。门禁只判「是否超 65」，
#   故两者各读一次取「较远」者（保守方向，见 read_distance_far）。
WHITE_STRICT = (183, 88)
WHITE_LOOSE = (160, 110)


def _white_mask(img, vth=183, sth=88):
    """UI 白字掩码：白/近白、低饱和。游戏字有黑描边，此阈值实测最稳。

    vth/sth 可覆盖（F387 双掩码用）：默认值 = WHITE_STRICT，与 F385 行为一致。
    """
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    return cv2.inRange(hsv, np.array([0, 0, vth], np.uint8), np.array([180, sth, 255], np.uint8))


def _segment(mask, min_area=10, hmin=8, hmax=18, wmin=2, wmax=26):
    """在掩码里切字形（数字行尺度），按 x 排序返回 [(x,y,w,h)]"""
    n, _lab, st, _ce = cv2.connectedComponentsWithStats(mask, 8)
    out = []
    for i in range(1, n):
        x, y, w, h, a = [int(v) for v in st[i]]
        if a < min_area or not (hmin <= h <= hmax) or not (wmin <= w <= wmax):
            continue
        out.append((x, y, w, h))
    out.sort(key=lambda t: t[0])
    return out


def _digitish(s):
    """★F421 数字字号先验：距离数字是窄高字形（w 3~13、宽高比 <=1.10）。
    图标描边、斜杠之类的宽块宽高比常 >=1.3，留着会顶掉整条数字链。"""
    _x, _y, w, h = s
    if w < 3 or w >= 14:
        return False
    return (w / float(h if h else 1)) <= 1.10


def _classify(mask_patch, w, h):
    """单字形识别：Jaccard(0.75) + 宽高比(0.25)，返回 (字符, 置信, 次优字符, margin)"""
    tpl = _load_tpl()
    if not tpl:
        return "?", 0.0, "?", 0.0
    g = cv2.resize(mask_patch, (GLY_W, GLY_H), interpolation=cv2.INTER_AREA)
    gb = (g > 127).astype(np.uint8)
    area = int(gb.sum())
    if area < 6:
        return "?", 0.0, "?", 0.0
    ar = w / float(h)
    scored = []
    for ch, arr in tpl.items():
        best = 0.0
        for tb, _ in arr:
            inter = int(np.logical_and(gb, tb).sum())
            union = int(np.logical_or(gb, tb).sum())
            jac = inter / union if union else 0.0
            # 宽高比先验：'1' 明显窄，其余相近
            expect = 0.36 if ch == "1" else 0.68
            ars = max(0.0, 1.0 - abs(ar - expect) / 1.1)
            sc = 0.75 * jac + 0.25 * ars
            if sc > best:
                best = sc
        scored.append((best, ch))
    scored.sort(reverse=True)
    top1 = scored[0]
    top2 = scored[1] if len(scored) > 1 else (0.0, "?")
    return top1[1], round(top1[0], 3), top2[1], round(top1[0] - top2[0], 3)


def _row_chains(segs, ytol=4.0, gtol=3):
    """按 y 中心聚行，行内按 x 间隙链接成「字串」。返回 [[seg,...], ...]"""
    rows, used = [], set()
    for i, a in enumerate(segs):
        if i in used:
            continue
        grp = [a]
        used.add(i)
        ay = a[1] + a[3] / 2.0
        for j in range(i + 1, len(segs)):
            if j in used:
                continue
            b = segs[j]
            if abs((b[1] + b[3] / 2.0) - ay) <= ytol:
                grp.append(b)
                used.add(j)
        if len(grp) >= 1:
            rows.append(sorted(grp, key=lambda t: t[0]))
    chains = []
    for grp in rows:
        cur = [grp[0]]
        for s in grp[1:]:
            if s[0] - (cur[-1][0] + cur[-1][2]) <= gtol:
                cur.append(s)
            else:
                chains.append(cur)
                cur = [s]
        chains.append(cur)
    return chains


def read_number(frame, box, require_m=False, debug=False, edge_guard=False,
                vth=183, sth=88, min_digits=1):
    """读框内距离数字。box=(x,y,w,h)。

    返回 dict：ok / s(数字串) / m(米数) / conf(最低字置信) / box(数字串实际框) / chars
    require_m=True 时要求数字右侧存在小写 m（矮字形），防止把场景里其它白字当距离。
    edge_guard=True 时要求数字串左右各留 >=5px 空白 —— 防止「35」被切成「3」这类
    截断式误读（F385 实测：丢一位仍"合法"，必须靠留白判完整）。
    vth/sth：白字阈值（F387 双掩码用，默认 WHITE_STRICT）。

    实现：框内切成字串后**逐串试识别**，取置信最高的合法结果——避免图标内部白块、
    场景其它白字污染（F385 实测：直接取首行会被图标内白点带偏）。
    """
    if frame is None or box is None:
        return {"ok": False, "reason": "no_input"}
    H, W = frame.shape[:2]
    x, y, w, h = [int(v) for v in box]
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(W, x + w), min(H, y + h)
    if x1 - x0 < 6 or y1 - y0 < 6:
        return {"ok": False, "reason": "box_too_small"}
    roi = frame[y0:y1, x0:x1]
    mask = _white_mask(roi, vth, sth)
    segs = _segment(mask)
    if not segs:
        return {"ok": False, "reason": "no_glyph"}
    best, seen = None, []
    for ch_grp in _row_chains(segs):
        if not (1 <= len(ch_grp) <= 5):
            continue
        has_m = any(s[3] <= 8 and s[2] >= 3 for s in ch_grp)
        digits = [s for s in ch_grp if s[3] >= 9]
        # ★F421：先按字号先验剔除「非数字字号」的宽块（图标描边/斜线噪声）。
        # 实测 s34（真值 123m）里有个 15x10 的描边块被算成数字，导致 4 位超限整链被弃。
        digits = [s for s in digits if _digitish(s)]
        if not digits or len(digits) > 3 or len(digits) < min_digits:
            continue
        # 数字字必须紧邻（游戏内数字间距 <=3px），且高度一致
        hh = [s[3] for s in digits]
        if max(hh) - min(hh) > 3:
            continue
        gx0 = min(s[0] for s in digits)
        gx1 = max(s[0] + s[2] for s in digits)
        if edge_guard:
            if gx0 < 2 or (roi.shape[1] - gx1) < 2:
                seen.append("edge_cut")
                continue
            # ★F421：左右连续性判定必须「同一行」才成立。原实现只要左右 8px 内有
            # >=9 高的块就判截断，实测被 ROI 顶部那圈图标描边误触，吃掉 9 条真点里的 6 条
            # （s25/s50/s52/s56 等 2 位距离串整串被弃）。
            _yc = float(np.mean([s[1] + s[3] / 2.0 for s in digits]))
            _same_row = lambda s: abs((s[1] + s[3] / 2.0) - _yc) <= 3.0
            if any(s[0] < gx1 + 8 and s[0] + s[2] > gx1 + 1 and s[3] >= 9 and _same_row(s) for s in segs):
                seen.append("right_cont")
                continue
            if any(s[0] + s[2] > gx0 - 8 and s[0] + s[2] < gx0 - 1 and s[3] >= 9 and _same_row(s) for s in segs):
                seen.append("left_cont")
                continue
        text, confs, chars = "", [], []
        broken = False
        for sx, sy, sw, sh in digits:
            ch, conf, ch2, margin = _classify(mask[sy:sy + sh, sx:sx + sw], sw, sh)
            if ch == "?":
                broken = True
                break
            text += ch
            confs.append(conf)
            chars.append([ch, conf, ch2, margin, [sx + x0, sy + y0, sw, sh]])
        if broken or not text or not text.isdigit():
            continue
        m = int(text)
        if not (1 <= m <= MAX_DIST_M):
            continue
        conf = min(confs)
        seen.append("%s(%.2f%s)" % (text, conf, ",m" if has_m else ""))
        if require_m and not has_m:
            continue
        if conf < MIN_CONF:
            continue
        xs = [s[0] for s in digits]
        ys = [s[1] for s in digits]
        xe = max(s[0] + s[2] for s in digits)
        ye = max(s[1] + s[3] for s in digits)
        cand = {"ok": True, "s": text, "m": m, "conf": round(conf, 3),
                "box": (min(xs) + x0, min(ys) + y0, xe - min(xs), ye - min(ys)),
                "chars": chars, "has_m": has_m}
        if best is None or cand["conf"] > best["conf"]:
            best = cand
    if best is None:
        return {"ok": False, "reason": "no_valid_chain", "seen": seen if debug else None}
    return best


def read_distance(frame, icon_box, pad_x=26, up=0.98, down=2.75, vth=183, sth=88):
    """给图标框，读它下方的距离米数（闪光 / 蛋 / 宝箱同一套字体，通用）。

    pad_x：左右外扩比例(%)；up/down：纵向范围 = 图标高的倍数（up=0.98 即从图标底部起，
    避开图标自家白色内芯 —— F385 实测从图标顶起算会被图标内白点污染分段）。
    vth/sth：白字阈值（F387 双掩码用，默认 WHITE_STRICT）。
    """
    if frame is None or icon_box is None:
        return {"ok": False, "reason": "no_input"}
    x, y, w, h = [int(v) for v in icon_box]
    bx = int(x - w * pad_x / 100.0)
    by = int(y + h * up)
    box = (bx, by, int(w * (1 + pad_x * 2 / 100.0)), int(h * (down - up)))
    # ★F421：距离串至少 2 位。今日 57 真点真值下限是 11m，而 332 条净假点里
    # 7 条误读、以及 s04/s05 被截断读成的 '1'，全都是 1 位串 —— 1 位一律不收。
    r = read_number(frame, box, require_m=False, edge_guard=True, vth=vth, sth=sth,
                    min_digits=2)
    if not r.get("ok"):
        r["icon_box"] = (x, y, w, h)
        r["scan_box"] = box
    return r


def read_distance_far(frame, icon_box, pad_x=26, up=0.98, down=2.75):
    """★ F387：双掩码各读一次，取**较远**的那个米数（门禁专用，不追求精确）。

    老板口径（2026-12-23）：1~65m 内小地图位置可信；>65m 时小地图图标会卡在边角、
    位置会歪，所以只要「判得出超 65」即可，不需要读准到个位。实测（temp\\f386_move
    21 帧真值）严掩码在远距会把变淡的数字切断：81m 读成 51m、62m 读成 52m；
    松掩码远距完整但近距会串字读大（19→1、17→174）。两者取远 →
    **只会把可达范围判得更保守（宁虚标、不歪标）**，符合「最多找漏，不许白跑」。

    返回 dict：ok / m(取远的米数) / s / conf / both(两通道读数列表) / mode
    """
    if frame is None or icon_box is None:
        return {"ok": False, "reason": "no_input"}
    rs = []
    for (vk, sk) in (WHITE_STRICT, WHITE_LOOSE):
        try:
            r = read_distance(frame, icon_box, pad_x=pad_x, up=up, down=down,
                              vth=vk, sth=sk)
        except Exception:
            r = {"ok": False, "reason": "exc"}
        if r.get("ok"):
            r["_mask"] = (vk, sk)
            rs.append(r)
    if not rs:
        return {"ok": False, "reason": "no_valid_chain", "both": []}
    far = max(rs, key=lambda z: int(z["m"]))
    out = dict(far)
    out["both"] = sorted(int(z["m"]) for z in rs)
    out["mode"] = "%d/%d" % tuple(far["_mask"])
    out.pop("_mask", None)
    return out


def read_distance_best(frame, icon_box, pad_x=26, up=0.98, down=2.75):
    """★F421：双掩码各读一次，取**单字最低置信更高**的那个（精确读数专用）。

    与 read_distance_far 的区别：F387 那个取「较远」是为门禁保守；这里取「更可信」
    是为准读数。实测（今日 57 真点）严掩码会因字变淡而误判：
    s09 103m→183m、s33 116m→115m、s36 95m→98m，三条松掩码全对；
    同时候选 conf 也正好是松掩码更高（0.79 / 0.71 / 0.73 vs 0.67 / 0.67 / 0.70），
    所以按 conf 选通道即可，不靠猜。

    返回 dict：ok / m / s / conf / both / mode
    """
    if frame is None or icon_box is None:
        return {"ok": False, "reason": "no_input"}
    rs = []
    for (vk, sk) in (WHITE_STRICT, WHITE_LOOSE):
        try:
            r = read_distance(frame, icon_box, pad_x=pad_x, up=up, down=down,
                              vth=vk, sth=sk)
        except Exception:
            r = {"ok": False, "reason": "exc"}
        if r.get("ok"):
            r["_mask"] = (vk, sk)
            rs.append(r)
    if not rs:
        return {"ok": False, "reason": "no_valid_chain", "both": []}
    best = max(rs, key=lambda z: float(z.get("conf") or 0.0))
    out = dict(best)
    out["both"] = sorted(int(z["m"]) for z in rs)
    out["mode"] = "%d/%d" % tuple(best["_mask"])
    out.pop("_mask", None)
    return out


def scan_meter_labels(frame, min_area=12):
    """全帧扫「数字+m」标签，不依赖任何图标模板。返回 [{m,s,conf,box}]，按置信降序。"""
    if frame is None:
        return []
    mask = _white_mask(frame)
    segs = _segment(mask, min_area=min_area)
    if not segs:
        return []
    # 按行聚类（y 中心差 <= 3）
    rows, used = [], set()
    for i, a in enumerate(segs):
        if i in used:
            continue
        grp = [a]
        used.add(i)
        ay = a[1] + a[3] / 2.0
        for j in range(i + 1, len(segs)):
            if j in used:
                continue
            b = segs[j]
            if abs((b[1] + b[3] / 2.0) - ay) <= 3.0:
                grp.append(b)
                used.add(j)
        if len(grp) >= 2:
            rows.append(sorted(grp, key=lambda t: t[0]))
    out = []
    for grp in rows:
        # 允许字间 0~3px 间隙
        chain, cur = [], [grp[0]]
        for s in grp[1:]:
            if s[0] - (cur[-1][0] + cur[-1][2]) <= 3:
                cur.append(s)
            else:
                if len(cur) >= 2:
                    chain.append(cur)
                cur = [s]
        if len(cur) >= 2:
            chain.append(cur)
        for ch_grp in chain:
            has_m = any(s[3] <= 8 for s in ch_grp)
            digits = [s for s in ch_grp if s[3] >= 9]
            if not digits or not has_m or len(digits) > 3:
                continue
            text, confs = "", []
            for sx, sy, sw, sh in digits:
                ch, conf, _c2, _mg = _classify(mask[sy:sy + sh, sx:sx + sw], sw, sh)
                if ch == "?":
                    text = ""
                    break
                text += ch
                confs.append(conf)
            if not text or not text.isdigit():
                continue
            conf = min(confs)
            if conf < MIN_CONF:
                continue
            xs = [s[0] for s in ch_grp]
            ys = [s[1] for s in ch_grp]
            xe = max(s[0] + s[2] for s in ch_grp)
            ye = max(s[1] + s[3] for s in ch_grp)
            out.append({"m": int(text), "s": text, "conf": round(conf, 3),
                        "box": (min(xs), min(ys), xe - min(xs), ye - min(ys))})
    out.sort(key=lambda d: -d["conf"])
    return out

def read_distance_vote(frames, icon_boxes, mm_hint=None, tol_ratio=0.30, tol_m=6.0):
    """多帧投票读距离 —— 单帧 OCR 会偶发「丢一位仍合法」（F385 实测 '35'→'3'），
    必须靠多帧众数 + 小地图距离先验（mm_hint，单位米）交叉校验才能当真实距离用。

    frames / icon_boxes：等长序列（同一目标连续多帧）。
    mm_hint：该帧由小地图复刻得到的距离（米）；给了就做一致性闸门，
             |读数 - mm_hint| <= max(tol_m, mm_hint*tol_ratio) 才计入投票。
    返回 dict：ok / m(米) / votes / samples / conf；票数不足或全被闸门拒 -> ok=False。
    """
    votes, samples = {}, []
    seq = mm_hint if isinstance(mm_hint, (list, tuple)) else None
    n = min(len(frames), len(icon_boxes)) if icon_boxes is not None else 0
    for i in range(n):
        rd = read_distance(frames[i], icon_boxes[i])
        if not rd.get("ok"):
            continue
        m = rd["m"]
        hint = seq[i] if seq is not None else mm_hint
        if hint:
            lim = max(tol_m, hint * tol_ratio)
            if abs(m - hint) > lim:
                samples.append((i, m, "gate", round(abs(m - hint), 1)))
                continue
        votes[m] = votes.get(m, 0) + 1
        samples.append((i, m, "ok", rd.get("conf")))
    if not votes:
        return {"ok": False, "reason": "no_vote", "samples": samples}
    top = max(votes.items(), key=lambda kv: kv[1])
    return {"ok": True, "m": top[0], "votes": "%d/%d" % (top[1], n), "samples": samples}