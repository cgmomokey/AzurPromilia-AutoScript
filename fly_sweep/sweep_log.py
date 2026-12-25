# -*- coding: utf-8 -*-
"""扫图记录（方案A：扫图侧自建记录）
================================================
目的：把"哪儿已经飞过了"落盘成网格记录，避免反复扫同一片区域。
- 网格 GRID 米一格，坐标取 APbetterMap 的世界坐标（与地图一致）
- 轨迹点按 MIN_STEP 米抽稀后标记所在格，边飞边记
- best_heading()：在 8 个候选方向里挑"前方空白面积最大"的方向，用来纠偏航线
- 断点续扫：记录常驻 records/ 目录，下次启动自动加载，已扫过的格子仍在
- 覆盖率：按记录格数 / 实际到达范围估算，日志输出

不改变原脚本的任何飞行逻辑，只是被它 import 后调用。
"""
import json
import math
import os
import time

GRID = 40.0            # 米：网格边长
MIN_STEP = 18.0        # 米：轨迹点最小间隔（避免同一点刷爆）
FLUSH_SEC = 6.0        # 秒：落盘周期
RANGE_MARGIN = 2       # 格：best_heading 里给已有记录外扩一圈（认为是"可达"）

_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "records")


def data_dir():
    """记录文件所在目录（外部清空记录时用）"""
    os.makedirs(_DIR, exist_ok=True)
    return _DIR


class Recorder:
    def __init__(self, key="default", grid=GRID):
        self.key = str(key or "default")
        self.grid = float(grid)
        os.makedirs(_DIR, exist_ok=True)
        self.path = os.path.join(_DIR, "sweep_%s.json" % self.key)
        self.seg_path = os.path.join(_DIR, "segments_%s.jsonl" % self.key)
        self.cells = {}      # "gx,gy" -> 首次记录时间
        self.last_pt = None
        self.dirty = False
        self.flush_t = 0.0
        self.marked = 0
        self.bind = 0        # 本次运行新增格数
        self.load()

    # ---------- 网格换算 ----------
    def cell(self, x, y):
        return int(math.floor(x / self.grid)), int(math.floor(y / self.grid))

    def _k(self, gx, gy):
        return "%d,%d" % (gx, gy)

    # ---------- 读写 ----------
    def load(self):
        if not os.path.isfile(self.path):
            return
        try:
            d = json.load(open(self.path, encoding="utf-8"))
        except Exception:
            return
        g = d.get("grid")
        if g and abs(float(g) - self.grid) > 0.001:
            # 网格变了，旧记录按新网格换算（保持位置不丢）
            try:
                old = float(g)
                for k in d.get("cells", {}):
                    a, b = k.split(",")
                    gx, gy = int(math.floor((int(a) + 0.5) * old / self.grid)), \
                             int(math.floor((int(b) + 0.5) * old / self.grid))
                    self.cells[self._k(gx, gy)] = 1
            except Exception:
                pass
        else:
            self.cells = d.get("cells", {}) or {}
        self.marked = len(self.cells)

    def flush(self, force=False):
        if not self.dirty:
            return
        if not force and time.time() - self.flush_t < FLUSH_SEC:
            return
        if self.last_pt is not None:
            self.cells[self._k(*self.cell(*self.last_pt))] = 1
        data = {
            "grid": self.grid,
            "cells": self.cells,
            "updated": time.strftime("%Y-%m-%d %H:%M:%S"),
            "last_pt": list(self.last_pt) if self.last_pt else None,
        }
        tmp = self.path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, self.path)
            self.dirty = False
            self.flush_t = time.time()
        except Exception:
            self.dirty = True

    # ---------- 记录 ----------
    def mark(self, x, y):
        """标记当前所在格。返回 (是否新增, 距上个记录点米数)"""
        if x is None or y is None:
            return False, 0.0
        step = 0.0
        if self.last_pt is not None:
            step = math.hypot(x - self.last_pt[0], y - self.last_pt[1])
        if self.last_pt is not None and step < MIN_STEP:
            self.flush()
            return False, step
        self.last_pt = (float(x), float(y))
        self.marked += 0
        gx, gy = self.cell(x, y)
        k = self._k(gx, gy)
        new = k not in self.cells
        if new:
            self.cells[k] = int(time.time())
            self.bind += 1
        self.dirty = True
        self.flush()
        return new, step

    def is_done(self, x, y):
        return self._k(*self.cell(x, y)) in self.cells

    def seg(self, rec):
        """追加一条航段记录（起止、方位、推进距离、结果）"""
        try:
            line = json.dumps(dict(rec, t=time.strftime("%Y-%m-%d %H:%M:%S")),
                              ensure_ascii=False)
            with open(self.seg_path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass

    # ---------- 空白评估 / 选向 ----------
    def blank(self, x, y, deg, span=300.0, step=20.0, veto=None):
        """沿 deg 方向 span 内，未扫采样点比例（0=全扫过，1=全新）。

        ★ F259（老板 2026-12-13「把地图中心这块从覆盖率/未完成区域里去掉」）：
          veto(x, y) 返回真 = 该采样点落在不可飞区（禁飞圈）内，**直接不计数**。
          以前这里只问"扫没扫过"，压根不知道禁飞圈 → 选向层每次都把中心方向算成
          "空白 93%，最值得飞"，紧接着被 nofly 绕飞改向，两套判据互相掰 →
          沿圈边界反复切向（05:27:39 / 05:28:21 实测）。
          否决后朝中心的方向可扫采样点变少，选向层自己就不再往中心挑。
          全部采样点都被否决 → 返回 0.0（这条方向没得扫，不给分）。
        """
        n = tot = 0
        dx = math.cos(math.radians(deg))
        dy = -math.sin(math.radians(deg))
        d = step
        while d <= span:
            px, py = x + dx * d, y + dy * d
            ok = True
            if veto is not None:
                try:
                    ok = not veto(px, py)
                except Exception:
                    ok = True
            if ok:
                tot += 1
                if not self.is_done(px, py):
                    n += 1
            d += step
        return (n / tot) if tot else 0.0

    def best_heading(self, x, y, axis, span=300.0, prefer=0.04, veto=None):
        """在 4 个主方向里挑空白最大的方向（拉网保持正交，不斜飞）。
        候选顺序：当前方向 → +90° → 180° → -90°，空白相同时保持顺序优先。
        返回 (deg, best_blank, cur_blank)。cur_blank 是当前 axis 的空白比例。
        prefer：给当前方向加的小偏置，让它不容易被无意义地换掉。
        veto：见 blank()，禁飞圈内采样点不参与空白率。
        """
        cur_blank = self.blank(x, y, axis, span, veto=veto)
        best, best_b = axis, cur_blank + prefer
        for d in (axis + 90.0, axis + 180.0, axis - 90.0):
            b = self.blank(x, y, d, span, veto=veto)
            if b > best_b + 1e-9:
                best, best_b = d % 360.0, b
        return best, best_b, cur_blank

    def best_lane(self, x, y, lane, span=140.0, veto=None):
        """换道方向二选一：取前方空白更大的那侧"""
        a = self.blank(x, y, lane, span, veto=veto)
        b = self.blank(x, y, lane + 180.0, span, veto=veto)
        return (lane, a) if a >= b else (lane + 180.0, b)

    # ---------- 统计 ----------
    def summary(self):
        self.flush(force=True)
        used = len(self.cells)
        if not used:
            return "扫图记录：0 格（%.0fm 网格）" % self.grid
        xs = [int(k.split(",")[0]) for k in self.cells]
        ys = [int(k.split(",")[1]) for k in self.cells]
        w = (max(xs) - min(xs) + 1) * self.grid
        h = (max(ys) - min(ys) + 1) * self.grid
        area = used * self.grid * self.grid / 1e6
        box = max(w * h / 1e6, 1e-6)
        return ("扫图记录：已记 %d 格 ≈ %.2f km²（外接框 %.0f×%.0fm，填充 %.0f%%），"
                "本次新增 %d 格" % (used, area, w, h, 100.0 * area / box, self.bind))

    def nearby_points(self, x, y, radius=600.0):
        """附近已扫格的世界坐标（调试/可视化用）"""
        out = []
        for k in self.cells:
            gx, gy = k.split(",")
            px = (int(gx) + 0.5) * self.grid
            py = (int(gy) + 0.5) * self.grid
            if math.hypot(px - x, py - y) <= radius:
                out.append((px, py))
        return out
