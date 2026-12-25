# -*- coding: utf-8 -*-
"""星彩闪光 UI 的"轨迹式"记录（对齐用户体验描述：闪光出现后不消失，直到移动超出距离才消失）

核心改动（相比第一版逐次截图+坐标日志）：
  1) 每 TRACK_HZ 秒检测一次（含"未命中"帧），用屏幕位置做最近邻跟踪，给每个闪光分配 track_id
  2) 同一 id 从"首次出现"到"连续丢失超过 TRACK_MISS_SEC"视为一次完整现身 -> 只产出 1 条记录
  3) 一条记录里保存：起止时间、命中帧数、玩家移动路径（世界坐标点列）、屏幕框序列
  4) 存图极度收敛：出现时 1 张、消失时 1 张 + 消失时 1 张带轨迹标注的 M 地图
  5) 同屏多个闪光各占一条轨迹，天然区分，不会混成一条

对外接口：
  rec = TrackRecorder()
  rec.feed(img, dets, st, tag="fly")   # 每帧喂一次（dets 可为空）
  rec.poll_closed()                    # 取出新关闭的轨迹（用于写日志/打印）
"""
import os, time, json, math
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
REC_DIR = os.path.join(HERE, "marks")
TRACK_DIR = os.path.join(REC_DIR, "sparkle_track")
TRACK_MAP_DIR = os.path.join(REC_DIR, "sparkle_track_map")
TRACKS_JSONL = os.path.join(REC_DIR, "sparkle_tracks.jsonl")
os.makedirs(TRACK_DIR, exist_ok=True)
os.makedirs(TRACK_MAP_DIR, exist_ok=True)

TRACK_HZ = 0.4           # s：采样间隔（含空帧），决定"消失"判定的时间精度
MATCH_PX = 150           # 屏幕中心距离上限
SIZE_RATIO = 2.8         # 尺寸比上限
MISS_SEC = 2.5           # s：连续丢失多久判定为"已消失"
MIN_SEC = 1.0            # s：存活时间下限，短于它按误检丢弃
MIN_HITS = 2             # 命中帧数下限
MERGE_PX = 110           # 同帧多个检测框中心距 < 该值视为同一个闪光（图标+光效会出两个框）
REBORN_SEC = 20.0         # s：轨迹刚消失后此时长内、同位置再次出现，视为同一目标（不新建）
REBORN_PX = 180          # 屏幕距离阈值（配 REBORN_SEC 使用）
REBORN_M = 40.0          # 世界距离阈值（配 REBORN_SEC 使用）
WEAK_REBORN_SEC = 150.0  # s：弱目标（旧轨迹几乎没动）的重现时间窗，贴边挣扎时防反复重建
WEAK_REBORN_M = 25.0     # m：弱目标重现的世界距离阈值
WEAK_REBORN_MOVED = 60.0 # m：旧轨迹位移小于该值才算弱目标（不会被正在飞行的轨迹吞并）
ACTIVE_MERGE_PX = 300    # 同帧另一个框落在"活动轨迹"附近时不新建轨迹（一个闪光会出图标框+文字框，
                         # 两者相距常超 MERGE_PX；不拦就会同目标裂成好几条并行轨迹）
ACTIVE_MERGE_SZ = 3.2    # 配 ACTIVE_MERGE_PX：尺寸比上限，太不像就不算同一目标
ACTIVE_MERGE_M = 35.0    # 世界距离阈值：角色几乎停在原地时同一异彩会在屏幕上被反复检出成多个框，
ACTIVE_MERGE_SEC = 6.0   # 配 ACTIVE_MERGE_M：活动轨迹最近更新在此秒数内才按世界位置判重
STATIC_SEC = 3.0         # s：判断角色是否静止的回看时长
STATIC_M = 25.0          # m：此时长内位移小于该值才算静止（<8m/s 的慢速/原地挣扎；巡航约 30m/s 不触发）
MPP = 1.90               # m/px（M 图世界比例，标定中位数）


def _merge_same(dets):
    """同一闪光会同时出多个框（图标/光效/文字），按中心距聚类成一个，避免一个目标裂成多条轨迹。
    真正相邻的两个闪光相隔通常 >200px，110px 合并阈值不会把它们并到一起。"""
    if len(dets) < 2:
        return dets
    out = []
    for d in sorted(dets, key=lambda v: -v[4] if len(v) > 4 else 0):
        merged = False
        for i, o in enumerate(out):
            if math.hypot(d[0] - o[0], d[1] - o[1]) <= MERGE_PX:
                w = max(o[2], d[2])
                h = max(o[3], d[3])
                cx = (o[0] + d[0]) / 2.0
                cy = (o[1] + d[1]) / 2.0
                sc = max(o[4] if len(o) > 4 else 0, d[4] if len(d) > 4 else 0)
                out[i] = (cx, cy, w, h, sc)
                merged = True
                break
        if not merged:
            out.append(tuple(d))
    return out


def _save(img, path):
    try:
        import cv2
        cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 88])[1].tofile(path)
        return path
    except Exception:
        return ""


class Track:
    __slots__ = ("id", "t0", "last", "hits", "miss_s", "pts", "boxes", "shot0", "shot1",
                 "map", "tag", "score", "cx", "cy", "sz", "imgb", "det0", "dup", "region")

    def __init__(self, tid, det, st, now, tag, imgb="", region=""):
        self.id = tid
        # ★ F273（2026-12-13）：轨迹必须记住"在哪张大地图上发现的"。
        #   旧版 Track 没有 region，embed_map 只能把全部轨迹按 xysg 画，
        #   弗利斯城邦（fls）段扫到的闪光永远进不了 fls 图（老板「第二张图看不到闪光」）。
        self.region = str(region or "")
        self.t0 = now
        self.last = now
        self.hits = 1
        self.miss_s = 0.0
        self.pts = [(st.get("x", 0.0), st.get("y", 0.0), st.get("heading", 0.0), now)]
        self.boxes = [tuple(det[:4])]
        self.det0 = tuple(det[:5])
        self.imgb = imgb          # 首帧画面（jpg 字节）：轨迹确认成立后才落盘，避免误检留一堆图
        self.shot0 = ""
        self.shot1 = ""
        self.map = ""
        self.tag = tag
        self.score = det[4] if len(det) > 4 else 0.0
        self.cx, self.cy = det[0], det[1]
        self.sz = max(1, det[2] + det[3]) / 2.0
        self.dup = 0              # 被判为"同一闪光第二个框"的帧数（不新建轨迹），用于事后核查合并是否过头

    def update(self, det, st, now):
        self.last = now
        self.hits += 1
        self.miss_s = 0.0
        self.cx, self.cy = det[0], det[1]
        self.sz = max(1, det[2] + det[3]) / 2.0
        self.score = max(self.score, det[4] if len(det) > 4 else 0.0)
        self.pts.append((st.get("x", 0.0), st.get("y", 0.0), st.get("heading", 0.0), now))
        self.boxes.append(tuple(det[:4]))

    def moved(self):
        if len(self.pts) < 2:
            return 0.0
        (x0, y0, _, _), (x1, y1, _, _) = self.pts[0], self.pts[-1]
        return math.hypot(x1 - x0, y1 - y0)

    def to_dict(self):
        return {"id": self.id,
                "t0": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.t0)),
                "t1": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.last)),
                "dur": round(self.last - self.t0, 1),
                "hits": self.hits,
                "moved_m": round(self.moved(), 1),
                "score": round(self.score, 2),
                "tag": self.tag,
                "region": getattr(self, "region", ""),      # ★ F273：发现时所在大地图
                "shot_begin": self.shot0,
                "shot_end": self.shot1,
                "map": self.map,
                "path": [[round(p[0], 1), round(p[1], 1), round(p[2], 1)] for p in self.pts],
                "boxes": [[int(b[0]), int(b[1]), int(b[2]), int(b[3])] for b in self.boxes],
                "dup": getattr(self, "dup", 0)}


class TrackRecorder:
    def __init__(self):
        self.active = []
        self.next_id = 1
        self.closed = []
        self.items = []          # 历史轨迹（磁盘）
        self._last = 0.0
        self._gone = []          # (时刻, 屏幕cx, 屏幕cy, 世界x, 世界y)：刚消失的目标，防重复新建
        self._hist = []          # (时刻, x, y)：最近位置，用于判断角色是否几乎停住
        self.region = ""         # ★ F273：当前所在大地图（xysg/fls），交给新轨迹落账

    def set_region(self, reg):
        """★ F273：由 sparkle_watch.set_region() 同步过来，新开的轨迹带 region。"""
        self.region = str(reg or "")
        return self.region

    # ---------- 喂帧 ----------
    def feed(self, img, dets, st, tag="fly", force=False):
        now = time.time()
        if not force and now - self._last < TRACK_HZ:
            return []
        self._last = now
        dets = _merge_same(list(dets or []))
        self._push_hist(st, now)

        # 1) 匹配：按屏幕中心距离做最近邻（同屏多目标会各自匹配到最近的框）
        used = [False] * len(dets)
        for tk in self.active:
            best, bd = -1, 1e9
            for i, d in enumerate(dets):
                if used[i]:
                    continue
                dist = math.hypot(d[0] - tk.cx, d[1] - tk.cy)
                if dist > MATCH_PX:
                    continue
                sz = max(1, d[2] + d[3]) / 2.0
                if not (1.0 / SIZE_RATIO <= sz / tk.sz <= SIZE_RATIO):
                    continue
                if dist < bd:
                    best, bd = i, dist
            if best >= 0:
                used[best] = True
                tk.update(dets[best], st, now)

        # 2) 关闭超时轨迹（= 闪光已消失）
        #    必须排在"新建"之前：同帧里刚超时的目标先落盘进 _gone，新建时 _is_reborn 才拦得住，
        #    否则同一目标消失 2.5s 后同一帧又会被判成新目标（T99/T100 那种并存就是这么来的）
        new_closed = []
        for tk in list(self.active):
            if tk is not None and now - tk.last > MISS_SEC:
                self.active.remove(tk)
                if tk.hits >= MIN_HITS and (tk.last - tk.t0) >= MIN_SEC:
                    self._finalize(tk, img)
                    new_closed.append(tk)
                    self.closed.append(tk)
                    self._gone.append((now, tk.cx, tk.cy,
                                       tk.pts[-1][0], tk.pts[-1][1],
                                       self._moved(tk), tk.hits))
                    if len(self._gone) > 40:
                        del self._gone[:20]

        # 3) 未匹配的检测 -> 新轨迹（先只在内存留首帧，确认成立后再落盘）
        #    刚消失的同位置目标不新建（同一闪光会被反复检测到，避免一条目标裂成好几条轨迹）
        for i, d in enumerate(dets):
            if used[i]:
                continue
            if self._is_reborn(d, st, now):
                continue
            dup = self._active_near(d, st, now)
            if dup is not None:
                # 同一闪光的另一个框（图标/光效/文字）：不新建轨迹，只记一次重复计数
                dup.dup = getattr(dup, "dup", 0) + 1
                continue
            tk = Track(self.next_id, d, st, now, tag, imgb=self._enc(img),
                       region=getattr(self, "region", ""))
            self.next_id += 1
            self.active.append(tk)
        return new_closed

    def _push_hist(self, st, now):
        wx = st.get("x") if isinstance(st, dict) else None
        if wx is None:
            return
        self._hist.append((now, wx, st.get("y", 0.0)))
        if len(self._hist) > 30:
            del self._hist[:15]

    def _is_static(self, now):
        """角色最近 STATIC_SEC 内位移是否很小（卡地形/脱困原地挣扎时成立）。

        只有此时才允许用"世界位置近"判重，正常飞行时不会把屏幕左右两个异彩并成一条。
        """
        if not self._hist:
            return False
        cur = self._hist[-1]
        ref = None
        for t, x, y in self._hist:
            ref = (t, x, y)
            if cur[0] - t <= STATIC_SEC:
                break
        if ref is None:
            return False
        return math.hypot(cur[1] - ref[1], cur[2] - ref[2]) <= STATIC_M

    def _active_near(self, det, st=None, now=None):
        """该检测框是否落在某条活动轨迹附近（= 同一闪光的另一个框）。返回那条轨迹或 None。

        两条判据：
        1) 屏幕距离近 + 尺寸像：同一闪光的图标框/文字框；
        2) 世界位置近：角色近乎停住（脱困、卡地形）时同一异彩会被反复检出成多个框，
           屏幕上可能拉开几百像素，但世界坐标几乎不动，靠这条拦住"原地反复新建轨迹"。
        """
        wx = st.get("x") if isinstance(st, dict) else None
        wy = st.get("y") if isinstance(st, dict) else None
        best, bd = None, 1e9
        for tk in self.active:
            dist = math.hypot(det[0] - tk.cx, det[1] - tk.cy)
            ok = False
            if dist <= ACTIVE_MERGE_PX:
                sz = max(1, det[2] + det[3]) / 2.0
                if tk.sz > 0 and (1.0 / ACTIVE_MERGE_SZ <= sz / tk.sz <= ACTIVE_MERGE_SZ):
                    ok = True
            if not ok and wx is not None and now is not None \
                    and (now - tk.last) <= ACTIVE_MERGE_SEC and self._is_static(now):
                p = tk.pts[-1]
                if math.hypot(wx - p[0], wy - p[1]) <= ACTIVE_MERGE_M:
                    ok = True
            if ok and dist < bd:
                best, bd = tk, dist
        return best

    @staticmethod
    def _moved(tk):
        try:
            p0, p1 = tk.pts[0], tk.pts[-1]
            return math.hypot(p1[0] - p0[0], p1[1] - p0[1])
        except Exception:
            return 0.0

    def _is_reborn(self, det, st, now):
        """该检测是否属于"刚刚消失的同一个闪光"。

        两级判定：
        1) 常规：REBORN_SEC 内 + 屏幕近 或 世界近；
        2) 弱目标兜底：旧轨迹几乎没动（贴边/卡地形时异彩长期同屏、检测断续），
           把时间窗放宽到 150s，世界距离收紧到 25m，避免同一处异彩被反复重建。
        """
        wx = st.get("x") if isinstance(st, dict) else None
        wy = st.get("y") if isinstance(st, dict) else None
        for item in self._gone:
            t, cx, cy, twx, twy = item[0], item[1], item[2], item[3], item[4]
            omoved = item[5] if len(item) > 5 else 0.0
            dt = now - t
            if dt <= REBORN_SEC:
                if math.hypot(det[0] - cx, det[1] - cy) <= REBORN_PX:
                    return True
                if wx is not None and twx is not None \
                        and math.hypot(wx - twx, wy - twy) <= REBORN_M:
                    return True
            elif dt <= WEAK_REBORN_SEC and omoved <= WEAK_REBORN_MOVED:
                if wx is not None and twx is not None \
                        and math.hypot(wx - twx, wy - twy) <= WEAK_REBORN_M:
                    return True
        return False

    # ---------- 存图 ----------
    @staticmethod
    def _enc(img):
        """首帧压成 jpg 字节留在内存（不落盘）：轨迹确认成立后才写文件，避免误检留一堆图"""
        try:
            import cv2
            if img is None:
                return ""
            ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
            return buf.tobytes() if ok else ""
        except Exception:
            return ""

    @staticmethod
    def _dec(raw):
        try:
            import cv2
            if not raw:
                return None
            return cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
        except Exception:
            return None

    def _snap(self, img, det, tid, suffix="begin"):
        try:
            import cv2
            if img is None:
                return ""
            vis = img.copy()
            cx, cy, ww, hh = int(det[0]), int(det[1]), int(det[2]), int(det[3])
            cv2.rectangle(vis, (cx - ww, cy - hh), (cx + ww, cy + hh), (0, 0, 255), 2)
            cv2.putText(vis, "T%d" % tid, (cx + ww + 4, cy), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
            p = os.path.join(TRACK_DIR, "T%03d_%s_%s.jpg" % (tid, time.strftime("%Y%m%d_%H%M%S"), suffix))
            return _save(cv2.resize(vis, None, fx=0.75, fy=0.75), p)
        except Exception:
            return ""

    def _finalize(self, tk, img=None, shot_map=True):
        """轨迹结束：补一张开始帧 + 一张消失帧场景图 + 一张带轨迹的 M 地图，并落盘一行。"""
        # 出现帧（首帧在内存里，成立才落盘）
        if not tk.shot0 and tk.imgb:
            tk.shot0 = self._snap(self._dec(tk.imgb), tk.det0, tk.id, "begin")
        tk.imgb = ""
        # 消失帧
        try:
            import cv2
            if img is not None and tk.boxes:
                b = tk.boxes[-1]
                tk.shot1 = self._snap(img, (b[0], b[1], b[2], b[3], tk.score), tk.id, "end")
        except Exception:
            pass
        # M 地图 + 轨迹曲线（退出时不做按键截图，避免误操作游戏）
        try:
            import sparkle_watch as W
            x, y, hd = tk.pts[-1][0], tk.pts[-1][1], tk.pts[-1][2]
            mp = W.map_shot({"x": x, "y": y, "heading": hd}, resume_w=(tk.tag == "fly")) if shot_map else ""
            if mp and os.path.exists(mp):
                img2 = cv2.imdecode(np.fromfile(mp, dtype=np.uint8), cv2.IMREAD_COLOR)
                if img2 is not None:
                    h2, w2 = img2.shape[:2]
                    ccx, ccy = w2 / 2.0, h2 / 2.0
                    kb = 0.8                       # map_shot 保存时缩过 0.8
                    cols = [(0, 0, 255), (0, 200, 0), (255, 128, 0), (255, 0, 255), (0, 220, 220)]
                    prevp = None
                    for (px, py, ph, pt) in tk.pts:
                        gx = int(ccx + (px - x) / MPP * kb)
                        gy = int(ccy + (py - y) / MPP * kb)
                        if prevp:
                            cv2.line(img2, prevp, (gx, gy), cols[tk.id % len(cols)], 2)
                        prevp = (gx, gy)
                    if prevp:
                        cv2.circle(img2, prevp, 5, cols[tk.id % len(cols)], -1)
                        cv2.putText(img2, "T%d" % tk.id, (prevp[0] + 8, prevp[1] + 18),
                                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, cols[tk.id % len(cols)], 2)
                    p = os.path.join(TRACK_MAP_DIR, "T%03d_%s.jpg" % (tk.id, time.strftime("%Y%m%d_%H%M%S")))
                    cv2.imencode(".jpg", img2, [int(cv2.IMWRITE_JPEG_QUALITY), 88])[1].tofile(p)
                    tk.map = p
        except Exception:
            pass
        d = tk.to_dict()
        self.items.append(d)
        try:
            with open(TRACKS_JSONL, "a", encoding="utf-8") as f:
                f.write(json.dumps(d, ensure_ascii=False) + "\n")
        except Exception:
            pass

    def close_all(self):
        """收尾：把还挂着的轨迹强制落地（退出/停止时调用）。不按 M，避免误操作游戏。"""
        img = None
        try:                      # 只抓当前屏做消失帧，不按任何按键
            import sparkle_watch as W
            img = W.grab_now()
        except Exception:
            img = None
        for tk in list(self.active):
            if tk.hits >= MIN_HITS and (tk.last - tk.t0) >= MIN_SEC:
                self._finalize(tk, img, shot_map=False)
                self.closed.append(tk)
        self.active.clear()

    def count(self):
        return len(self.items)

    def load(self):
        if os.path.exists(TRACKS_JSONL):
            for line in open(TRACKS_JSONL, encoding="utf-8"):
                line = line.strip()
                if line:
                    try:
                        self.items.append(json.loads(line))
                    except Exception:
                        pass
        if self.items:
            try:
                self.next_id = max(int(i.get("id", 0)) for i in self.items) + 1
            except Exception:
                pass
        return self.items


# ---------------- 汇总：一张图看清所有轨迹 ----------------
def render_summary(out_path=None, max_w=2600):
    import cv2
    rec = TrackRecorder()
    items = rec.load()
    if not items:
        return ""
    xs, ys = [], []
    for it in items:
        for p in it.get("path", []):
            xs.append(p[0]); ys.append(p[1])
    if not xs:
        return ""
    pad = 150.0
    x0, x1 = min(xs) - pad, max(xs) + pad
    y0, y1 = min(ys) - pad, max(ys) + pad
    spanx, spany = max(1.0, x1 - x0), max(1.0, y1 - y0)
    scale = min(max_w / spanx, 2000 / spany)
    scale = max(0.05, min(scale, 4.0))
    W_, H_ = int(spanx * scale), int(spany * scale)
    canvas = np.full((H_, W_, 3), 26, np.uint8)

    def P(wx, wy):
        return int((wx - x0) * scale), int(H_ - (wy - y0) * scale)   # 北朝上

    # 200m 网格
    gx = math.floor(x0 / 200) * 200
    while gx < x1:
        cv2.line(canvas, P(gx, y0), P(gx, y1), (48, 48, 48), 1)
        cv2.putText(canvas, "%d" % gx, (P(gx, y1)[0] + 2, H_ - 6),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.4, (90, 90, 90), 1)
        gx += 200
    gy = math.floor(y0 / 200) * 200
    while gy < y1:
        cv2.line(canvas, P(x0, gy), P(x1, gy), (48, 48, 48), 1)
        cv2.putText(canvas, "%d" % gy, (4, P(x0, gy)[1] - 3),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.4, (90, 90, 90), 1)
        gy += 200

    cols = [(0, 80, 255), (0, 220, 0), (255, 150, 0), (255, 0, 200), (0, 230, 230),
            (200, 0, 255), (0, 140, 255), (120, 220, 255), (255, 0, 90), (0, 255, 150)]
    legend = []
    for i, it in enumerate(items):
        c = cols[i % len(cols)]
        path = it.get("path") or []
        for a, b in zip(path, path[1:]):
            cv2.line(canvas, P(a[0], a[1]), P(b[0], b[1]), c, 2, cv2.LINE_AA)
        if path:
            s = P(path[0][0], path[0][1])
            e = P(path[-1][0], path[-1][1])
            cv2.circle(canvas, s, 4, c, -1)                      # 出现点
            cv2.circle(canvas, e, 7, c, 2)                       # 消失点
            cv2.putText(canvas, "T%s" % it.get("id"), (e[0] + 9, e[1] + 5),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.6, c, 2)
        legend.append("T%-3s %s~%s  %ds  %df  move %.0fm" % (
            it.get("id"), (it.get("t0") or "")[-8:], (it.get("t1") or "")[-8:],
            int(it.get("dur", 0)), it.get("hits", 0), it.get("moved_m", 0)))
    # 图例
    lh = 24 + 26 * len(legend)
    cv2.rectangle(canvas, (8, 8), (8 + 620, 8 + lh), (0, 0, 0), -1)
    for k, s in enumerate(legend):
        cv2.putText(canvas, s, (16, 34 + 26 * k), cv2.FONT_HERSHEY_SIMPLEX, 0.62,
                    cols[k % len(cols)], 2)
    out_path = out_path or os.path.join(REC_DIR, "sparkle_tracks_汇总.jpg")
    cv2.imencode(".jpg", canvas, [int(cv2.IMWRITE_JPEG_QUALITY), 90])[1].tofile(out_path)
    return out_path


def list_tracks():
    rec = TrackRecorder()
    items = rec.load()
    lines = []
    for it in items:
        lines.append("T%-3s %s ~ %s  %5.0fs  %3d帧  %6.0fm  score=%.2f  图:%s" % (
            it.get("id"), it.get("t0"), it.get("t1"), it.get("dur", 0),
            it.get("hits", 0), it.get("moved_m", 0), it.get("score", 0),
            os.path.basename(it.get("map") or "")))
    return lines
