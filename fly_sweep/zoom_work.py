# -*- coding: utf-8 -*-
"""zoom_work.py —— M 图「工作档」的唯一出入口（绝对第 8 档 / s=1.15516）。

为什么单独一个模块（2026-12-07 10:05 老板确认改动）：
    在此之前缩档口径散在三处且互相打架：
      · tp_ring6.py  S_MIN=1.20 → 只要 s<1.20 就上滚放大，把工作档 1.15516 直接顶掉；
      · tp_goto.py   S_MAX=1.12 / S_MIN=0.92 → 工作档 1.15516 在区间外，_fit_zoom 会主动下压；
      · tp_goto.goto()  `if att > 0` → 第 1 轮不动视野，首发用默认 s≈1.48278 认图（视野更窄）。
    现在三处一律改为「问 zoom_work 要工作档」，禁止再各自写 s 区间。

口径来源（唯一权威）：marks/zoom_truth_20261207.json（2026-12-07 09:41~09:48 实机 21 档重测）
    rank 1  = 最广   s = 0.39062
    rank 8  = 工作档 s = 1.15516   ← 按 M 开图（默认 rank 11）后**向下滚 3 格**；老板口称「第 7 档」
    rank 11 = 默认   s = 1.48278
    rank 21 = 最放大 s = 2.57460
硬规则：
    1) 读数只用 s，不得把档号当尺度用；需要档号时用 s_to_rank（绝对档号，1 基）。
    2) 方向：**下滚 = rank 变小 = s 变小 = 视野变宽**；上滚反推。别把「下滚缩档」理解成放大。
    3) 一格 ≈ 0.1093 的 s（梯子非严格等比，滚完必须复测，不许算完就点）。
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import mapsafe

TRUTH = os.path.join(HERE, "marks", "zoom_truth_20261207.json")
WORK_RANK = 8          # 绝对档号（1 基）：默认档下滚 3 格
WORK_S = 1.15516       # 工作档尺度：客户区像素 / 底图 4096 像素
TOL_S = 0.030          # 工作档容差（半档约 0.0546，取半档以内，避免跨档误判）
MAX_NOTCH = 12         # 单次最多连滚格数（防一次滚过头）
SETTLE_MIN_ZOOM = 0.35  # 滚完先等这么久再判稳定（缩放动画比开图短）

_CACHE = {}


def truth():
    """读权威表（只读一次，进程内缓存）。"""
    if "ladder" not in _CACHE:
        d = json.load(open(TRUTH, encoding="utf-8"))
        _CACHE["ladder"] = {int(x["rank"]): float(x["s"]) for x in d["ladder"]}
        _CACHE["work_rank"] = int(d.get("work_rank", {}).get("rank", WORK_RANK))
        _CACHE["work_s"] = float(d.get("work_rank", {}).get("s", WORK_S))
    return _CACHE


def s_of_rank(rank):
    """绝对档号 → 该档实测 s。超出 1..21 时按端点夹取。"""
    t = truth()
    lad = t["ladder"]
    lo, hi = min(lad), max(lad)
    r = max(lo, min(hi, int(round(rank))))
    return lad[r]


def s_to_rank(s):
    """当前 s → 最接近的绝对档号（用于日志与滚轮格数换算）。"""
    lad = truth()["ladder"]
    return min(lad, key=lambda r: abs(lad[r] - float(s)))


def notch_to_work(s):
    """还差几格、往哪滚。

    返回 (notch, up)：
        notch > 0 表示当前比工作档更放大，需要**下滚** notch 格（up=False）；
        notch < 0 表示当前比工作档更广，需要**上滚** -notch 格（up=True）；
        notch = 0 表示已在工作档那一档上。
    """
    r = s_to_rank(s)
    delta = r - truth()["work_rank"]
    return abs(delta), delta < 0


def at_work(s, tol=None):
    """当前是否已在工作档。

    ★ F243（2026-12-11）两档振荡修复：旧判据只比尺度差 `abs(s - work_s) <= TOL_S`，
      但档梯是离散的、相邻档差 ≈0.1093（1.15516 vs 1.26444…），而 TOL_S 只有 0.030。
      实测 s 的估计噪声 ±0.01~0.02 叠加后，**除了恰好落在第 8 档附近，其它任何一档都不满足**
      尺度门禁 → to_work 每轮都判"不在工作档"→ 滚一格 → 复测又判"不在"→ 反着滚回来，
      表现就是第 7/9 档来回抖（日志里 上滚1格→下滚1格 循环）。
      现在主判据换成**档号**：s_to_rank(s) == work_rank 即视为工作档（档界在中点，
      半档 0.0546 的噪声余量足够，不会跨档误判）。
      tol 的语义保留：调用方**显式**传 tol 时才走旧的尺度门禁（少数需要"尺度必须贴到
      work_s 附近"的场景），默认 None = 档号判据。
    """
    if tol is not None:
        return abs(float(s) - truth()["work_s"]) <= tol
    try:
        return int(s_to_rank(float(s))) == int(truth()["work_rank"])
    except Exception:
        return abs(float(s) - truth()["work_s"]) <= TOL_S


def to_work(zone, tag, say=None, with_boss=False, tries=3, tol=None, settle=True):
    """闭环把 M 图滚到工作档（绝对第 8 档 / s=1.15516），返回最终 s（失败 None）。

    做法：量 s → 换算成「差几格、往哪滚」→ 滚 → 复测，最多 tries 轮。
    滚轮一定先把光标压到地图中心再滚：光标停在右侧竖排按钮栏或小地图上时，滚轮事件
    会被 UI 吃掉，表现为「滚了没反应」，这是 12-06 踩过的坑。
    """
    say = say or (lambda s: None)
    tol = tol            # None = 档号判据（F243）；显式给值才用尺度门禁
    work_s = truth()["work_s"]
    s = None
    for i in range(tries):
        if settle:
            mapsafe.settle("%s_zw%d" % (tag, i), min_wait=SETTLE_MIN_ZOOM, log=say)
        import tp_ring6 as R6          # 延迟导入：回避 tp_ring6 → zoom_work 的循环引用
        st = R6.see(zone, "%s_zw%d" % (tag, i), with_boss=with_boss)
        if not st:
            say("  [zoom] 工作档判定配准失败（第%d轮）" % (i + 1))
            return None
        s = float(st["s"])
        if at_work(s, tol):
            say("  [zoom] 已在工作档 s=%.5f（第 %d 档 = 第 %d 档，档号判据）"
                % (s, s_to_rank(s), truth()["work_rank"]))
            return s
        n, up = notch_to_work(s)
        if n <= 0:
            # ★ F243：notch_to_work 返回 0 = 档号已经是工作档。旧写法 `n = min(n, MAX_NOTCH) or 1`
            #   把 0 变成 1，于是"已经在工作档却还硬滚一格"→ 下一轮又滚回来 → 两档振荡。
            #   这里直接收工，一格都不滚。
            say("  [zoom] s=%.5f 已在工作档第 %d 档（差 0 格）→ 不滚轮" % (s, s_to_rank(s)))
            return s
        n = min(n, MAX_NOTCH)
        say("  [zoom] s=%.5f（第 %d 档）≠ 工作档 s=%.5f（第 %d 档）→ %s滚 %d 格后复测"
            % (s, s_to_rank(s), work_s, truth()["work_rank"], "上" if up else "下", n))
        try:
            R6.cursor_center()
        except Exception:
            pass
        mapsafe.wheel_slow(n, up=up, gap=0.13)
        time.sleep(0.35)
    say("  [zoom] 收尾 s=%s（未进工作档第 %d 档，按当前视野继续）"
        % ("%.5f" % s if s else "?", truth()["work_rank"]))
    return s


def ensure_work(zone, tag, say=None, with_boss=False):
    """to_work 的语义别名：上层只关心「现在是工作档」，不关心滚了几次。"""
    return to_work(zone, tag, say=say, with_boss=with_boss)


if __name__ == "__main__":
    zone = sys.argv[1] if len(sys.argv) > 1 else "fls"
    tag = sys.argv[2] if len(sys.argv) > 2 else "zwcli"
    import fly_sweep as F
    hwnd = F.find_hwnd()
    F.lock_window(hwnd)
    F.activate(hwnd, 1.0)
    ok, _z = mapsafe.ensure_map(zone, tag + "_boot")
    print("ensure_map", ok, flush=True)
    s = to_work(zone, tag, say=lambda x: print(x, flush=True))
    print("WORK_S", s, "rank", s_to_rank(s) if s else None, flush=True)
    F.release_all()
