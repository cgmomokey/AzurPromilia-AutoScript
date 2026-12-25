# -*- coding: utf-8 -*-
"""闪光点的「已捕捉 / 已清空」状态层（2026-12-08 老板口径）。

老板原话（2026-12-08）：
  「4点强制清空全部就行，点强制清空不需要，我只需要能手动清空已经捕捉的单个闪光就行。」
  「闪光被捕捉，map 有相关判定吗？有就自动隐藏……没有就手动吧，玩家把闪光抓了，就自己取消标记。」

因此本模块只做三件事，不猜、不自动隐藏：
  1) 单个闪光手动标记「已捕捉」→ 地图不再画它；
  2) 单个闪光手动恢复 → 重新画出来；
  3) 每天 04:00（`DAY_CUT_HOUR`，与 `apm_clear_sweep.py` 同一口径）翻篇时**全部清空**，
     昨天的标记不带进今天。

为什么不写进 sparkle_log.jsonl：
  那个文件由 `sparkle_watch.Recorder._flush()` 整份覆盖写，历史 59 条是证据，
  混进运行态会被覆盖掉。所以状态单独存 `marks/sparkle_state.json`，只读合并、原子写。

坐标取整口径：日志 x/y 是"看到闪光时玩家的位置"，精度足够做区域判定；
`Recorder.dedupe` 默认 70m，这里取 20m 一格（`CELL`），既不会把两个闪光并成一个，
也不会因为 ±1m 的抖动就认不出来。
"""
import os
import json
import time
import tempfile
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
MARKS = os.path.join(HERE, "marks")
STATE = os.path.join(MARKS, "sparkle_state.json")

DAY_CUT_HOUR = 4          # 日分界：04:00 起算新的一天（与 apm_clear_sweep.DAY_CUT_HOUR 一致）
CELL = 20                 # 坐标取整格子（米）：同一格内视为同一个闪光

OPEN = "open"             # 未捕捉（默认，不落盘）
CAPTURED = "captured"     # 已捕捉 / 玩家手动清掉 -> 地图不画


# ---------------- 基础 ----------------
def game_day(ts=None):
    """扫图日：把时刻往前推 DAY_CUT_HOUR 小时取日期，即每天 04:00 翻篇。"""
    if ts is None:
        ts = time.time()
    dt = datetime.datetime.fromtimestamp(ts) - datetime.timedelta(hours=DAY_CUT_HOUR)
    return dt.strftime("%Y-%m-%d")


def key_of(x, y, cell=CELL):
    """世界坐标 -> 状态 key（按 CELL 米取整）。"""
    try:
        return "%d,%d" % (int(round(float(x) / cell)), int(round(float(y) / cell)))
    except (TypeError, ValueError):
        return ""


def _empty(day=None):
    # cell 一并写进文件：AP 侧渲染端读它来算 key，避免两边 CELL 改不同步导致标记对不上
    return {"day": day or game_day(), "cell": CELL, "state": {}}


def _load():
    """读状态文件；不存在/损坏一律当空，不抛异常（渲染端不能因为状态坏了画不出图）。"""
    if not os.path.exists(STATE):
        return _empty()
    try:
        # utf-8-sig：被记事本/PowerShell 带 BOM 存过也能读；否则会解析失败被当成"空状态"，
        # 结果是所有已捕捉的点重新画回地图上（比报错更难发现）
        with open(STATE, encoding="utf-8-sig") as fp:
            raw = json.load(fp)
        if not isinstance(raw, dict):
            return _empty()
        data = _empty(raw.get("day"))
        state = raw.get("state")
        if isinstance(state, dict):
            for k, v in state.items():
                if not isinstance(k, str):
                    continue
                if isinstance(v, dict):
                    s = v.get("s")
                else:
                    s = v
                if s in (CAPTURED, OPEN):
                    data["state"][k] = {"s": s} if s == CAPTURED else None
            data["state"] = {k: v for k, v in data["state"].items() if v}
        return data
    except (OSError, ValueError):
        return _empty()


def _save(data):
    """原子写：临时文件 + replace，中途崩了也不会留半个文件。"""
    try:
        os.makedirs(MARKS, exist_ok=True)
        out = tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=MARKS,
                                          prefix="sparkle_state_", suffix=".tmp", delete=False)
        try:
            with out:
                json.dump(data, out, ensure_ascii=False, indent=1)
                out.write("\n")
            os.replace(out.name, STATE)
            return True
        finally:
            if os.path.exists(out.name):
                try:
                    os.remove(out.name)
                except OSError:
                    pass
    except OSError:
        return False


# ---------------- 日切：04:00 强制清空全部 ----------------
def roll(now=None, quiet=True):
    """跨过 04:00 就把状态整体清空（老板要的「4 点强制清空全部」）。

    返回 True = 本次触发了清空。只改状态文件，不动 sparkle_log.jsonl 的历史证据。
    """
    data = _load()
    today = game_day(now)
    if data.get("day") == today:
        return False
    had = bool(data.get("state"))
    data = _empty(today)
    _save(data)
    if not quiet:
        print("已跨过 %02d:00，闪光标记全部清空（%s）%s"
              % (DAY_CUT_HOUR, today, "，清了 %d 条" % had if had else ""))
    return True


# ---------------- 单个读写 ----------------
def get(x, y):
    """返回该点的状态：captured / open。"""
    data = _load()
    if data.get("day") != game_day():
        return OPEN
    return CAPTURED if data.get("state", {}).get(key_of(x, y)) else OPEN


def is_captured(x, y):
    return get(x, y) == CAPTURED


def mark(x, y, state=CAPTURED):
    """把某个闪光标为已捕捉（或恢复）。返回设置后的状态。"""
    data = _load()
    today = game_day()
    if data.get("day") != today:          # 跨日旧标记先作废，避免把昨天的 key 带过来
        data = _empty(today)
    k = key_of(x, y)
    if not k:
        return OPEN
    if state == CAPTURED:
        data["state"][k] = {"s": CAPTURED}
    else:
        data["state"].pop(k, None)
    _save(data)
    return CAPTURED if k in data["state"] else OPEN


def toggle(x, y):
    """点一下切换：未捕捉 -> 已捕捉；已捕捉 -> 恢复为未捕捉。返回切换后的状态。"""
    return mark(x, y, OPEN if is_captured(x, y) else CAPTURED)


def clear(x, y):
    """手动清空单个已捕捉的闪光（= 恢复显示）。"""
    return mark(x, y, OPEN)


def reset_all(now=None):
    """手动清空全部（命令行用；界面上不提供一键按钮，按老板要求）。"""
    data = _empty(game_day(now))
    _save(data)
    return True


# ---------------- 给渲染端用 ----------------
def snapshot():
    """当前生效的 {key: 'captured'}，跨日时自动视为空。"""
    data = _load()
    if data.get("day") != game_day():
        return {}
    return {k: CAPTURED for k in data.get("state", {})}


def filter_points(rows, hide_captured=True):
    """按状态过滤点位。

    rows: 可迭代，每项需有 x、y（或本身是 (x, y) / dict）。
    返回 (kept, dropped)：kept = 仍要画的，dropped = 已捕捉不画的。
    """
    alive = snapshot()
    kept, dropped = [], []
    for it in rows:
        if isinstance(it, dict):
            x, y = it.get("x"), it.get("y")
        elif isinstance(it, (tuple, list)) and len(it) >= 2:
            x, y = it[0], it[1]
        else:
            kept.append(it)
            continue
        hit = hide_captured and alive.get(key_of(x, y))
        (dropped if hit else kept).append(it)
    return kept, dropped


# ---------------- 命令行 ----------------
def _fmt_row(it):
    s = CAPTURED if is_captured(it["x"], it["y"]) else OPEN
    mark_ = "已捕捉" if s == CAPTURED else "未捕捉"
    return "%s  (%.0f, %.0f)  %s  %s" % (it.get("t", ""), it["x"], it["y"], mark_, it.get("tag", ""))


def _cli(argv):
    cmd = argv[1] if len(argv) > 1 else "list"
    if cmd == "list":
        import sparkle_watch as W
        items = W.Recorder().items
        roll()
        print("闪光点 %d 个（日界 %02d:00，今天=%s）" % (len(items), DAY_CUT_HOUR, game_day()))
        kept, dropped = filter_points(items)
        for it in items:
            print("  " + _fmt_row(it))
        print("要画 %d 个，已捕捉隐藏 %d 个" % (len(kept), len(dropped)))
        return 0
    if cmd in ("mark", "clear", "toggle") and len(argv) >= 4:
        x, y = float(argv[2]), float(argv[3])
        if cmd == "mark":
            print("已标为已捕捉:", mark(x, y, CAPTURED))
        elif cmd == "clear":
            print("已恢复显示:", clear(x, y))
        else:
            print("切换为:", toggle(x, y))
        return 0
    if cmd == "reset":
        roll()
        reset_all()
        print("已清空全部闪光标记")
        return 0
    if cmd == "day":
        print("今天 = %s（%02d:00 翻篇），当前记录日 = %s"
              % (game_day(), DAY_CUT_HOUR, _load().get("day")))
        return 0
    print(__doc__)
    print("子命令：list | mark x y | clear x y | toggle x y | reset | day")
    return 1


if __name__ == "__main__":
    import sys
    sys.exit(_cli(sys.argv))
