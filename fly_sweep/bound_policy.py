# -*- coding: utf-8 -*-
"""
bound_policy.py —— 撞界决策策略（行为克隆最小版 / 单文件锚点）

定位（重要，别重做已生效的东西）：
    不替代 fly_sweep 的规则判界。判界真值仍是 minimap_bound.Guard + Pilot.mb_state()
    （返回 st / d / why / safe_dir）；本文件只做一件事：
    把"撞界那一刻的状态 → 历史上哪种动作真脱困"沉淀成可查表、可增量学习的策略，
    供 fly_sweep 或 UI 询问"这次该改道 / 沿边滑 / 回退 / 传送"。

为什么不做 RL：
    没有仿真器、没有奖励函数。样本全来自自己飞坏的真机日志，
    所以这是监督学习 / 行为克隆（从成功案例抄动作），不是强化学习。
    风险：只覆盖见过的状态（distribution shift），没见过的状态一律回落到规则兜底。

纯标准库，无 torch / sklearn / numpy 依赖，Python 3.7+ 可跑。

用法：
    import bound_policy as bp
    a = bp.advise(d=23, ang=18, spd=34.0, hits=1, same=999, fix=True)
    print(a)   # {'act': '沿边滑行', 'turn': 90, 'why': '...', 'conf': 0.66, 'src': 'rule'}

命令行：
    python bound_policy.py --selftest    # 内置用例自检（不读日志，秒出）
    python bound_policy.py --train       # 扫 fly_sweep_*.log 重建规则表
    python bound_policy.py --show        # 打印当前规则表

恢复锚点：改本项目撞界逻辑前，读本文件 + DEV_NOTES.md 即可还原全貌。
"""

import os
import re
import json
import glob
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RULES = os.path.join(HERE, "bound_policy_rules.json")

# ---- 动作空间：全部是"当前已有能力"，本文件只负责选，不负责执行 ----
ACTS = ("改道", "沿边滑行", "回退", "传送")

# ---- 阈值与 fly_sweep.py 常量保持同源，改那边记得同步这里 ----
HARD_M = 15.0        # BOUND_HARD_M：距红线小于此值必须退避
DETOUR_M = 55.0      # BOUND_DETOUR_M：小于此值提前绕行
APPROACH_DEG = 75.0  # BOUND_APPROACH_DEG：航向与朝界方向夹角小于此值算"朝边界飞"
SAME_M = 70.0        # BOUND_SAME_M：连续撞界落点相距小于此值＝原地死磕
RETRY_MAX = 2        # BOUND_RETRY_MAX：连续第几次撞界才评估是否需要传送
TURN_TOL = 12.0      # BOUND_TURN_TOL：转向容差

_cache = None


def _bucket(d):
    """距界距离分档：硬停 / 提前绕 / 安全。"""
    if d is None:
        return "未知"
    d = float(d)
    if d < HARD_M:
        return "贴界"
    if d < DETOUR_M:
        return "近界"
    return "远离"


def _facing(ang):
    """ang＝航向与"朝最近红线方向"的夹角（0 正对边界，180 背向）。"""
    if ang is None:
        return "未知"
    return "朝界" if abs(float(ang)) % 360.0 < APPROACH_DEG else "非朝界"


def advise(d=None, ang=None, spd=None, hits=1, same=999.0, fix=True):
    """给出建议动作。参数全部可缺省，缺了就回落到规则兜底。

    d     距红线距离(m)，来自 mb_state 的第 2 个返回值
    ang   航向与朝界方向夹角(°)
    spd   当前地速(m/s)
    hits  本进程连续撞界次数
    same  本次落点与上次撞界落点的距离(m)，999＝没有上次
    fix   定位是否有效

    返回 {'act', 'turn', 'why', 'conf', 'src'}
        turn＝建议的转向幅度(°)，正负号交给调用方用 safe_dir 绝对化，本文件不猜符号。
    """
    b, f = _bucket(d), _facing(ang)
    learned = _load().get("%s|%s" % (b, f))

    # ---- 优先级 1：定位失效，任何策略都不成立，先收手 ----
    if not fix:
        return {"act": "回退", "turn": 0, "conf": 0.9,
                "why": "定位无效 → 先收手回退，等坐标恢复再判界", "src": "rule"}

    # ---- 优先级 2：原地死磕才允许传送（老板口径：先绕，卡住才传） ----
    if hits >= RETRY_MAX and same < SAME_M:
        return {"act": "传送", "turn": 0, "conf": 0.85,
                "why": "连续 %d 次撞界且落点相距 %.0fm＜%.0fm＝原地死磕 → 走 tp_escape()"
                       % (hits, same, SAME_M), "src": "rule"}

    # ---- 优先级 3：学到过的历史成功率压过默认规则 ----
    if learned and learned.get("n", 0) >= 3:
        act = learned.get("best") or _default_act(b, f)
        return {"act": act, "turn": _turn_for(act, ang), "conf": round(learned["rate"], 2),
                "why": "历史 %d 例同状态，%s 脱困率 %.0f%%"
                       % (learned["n"], act, learned["rate"] * 100), "src": "learned"}

    # ---- 兜底：规则表 ----
    act = _default_act(b, f)
    return {"act": act, "turn": _turn_for(act, ang), "conf": _rule_conf(b, f),
            "why": _rule_why(b, f, act, d, ang), "src": "rule"}


def _default_act(b, f):
    if b == "贴界":
        return "沿边滑行" if f == "朝界" else "改道"
    if b == "近界":
        return "改道" if f == "朝界" else "改道"
    if b == "远离":
        return "改道"
    return "回退"


def _turn_for(act, ang):
    if act == "传送":
        return 0
    if act == "回退":
        return 180
    return 90.0   # 改道 / 沿边滑行 都是取朝内陆 ±90° 切线


def _rule_conf(b, f):
    return {("贴界", "朝界"): 0.8, ("近界", "朝界"): 0.75}.get((b, f), 0.6)


def _rule_why(b, f, act, d, ang):
    d_txt = "%.0fm" % d if d is not None else "未知"
    a_txt = "%.0f°" % abs(ang) if ang is not None else "未知"
    return "距界 %s(%s)、航向差 %s(%s) → %s" % (d_txt, b, a_txt, f, act)


# ============================ 学习：从日志重建规则表 ============================
HIT_RE = re.compile(r"到达地图边界\s*@\s*\((-?\d+),(-?\d+)\)(.*)")
D_RE = re.compile(r"距界\s*([\d.]+)|红线距界([\d.]+)m|红线贴近[^0-9]*([\d.]+)m")
OK_WORDS = ("已离开贴边处", "继续绕行")
NG_WORDS = ("自救绕行无效", "只挪了", "进入卡死评估", "原地只挪了")


def train(verbose=False):
    """扫日志：撞界行 → 后面 40 行内是否出现"脱困成功/失败"字样，按 (距离档,朝向档) 统计。

    标签口径照 fly_sweep 自己的日志：
      成功 ✔ 沿边滑行 xxm 已离开贴边处 → 继续绕行（不传送）
      失败 ⚠ 沿边滑行只挪了 xxm / ⚠ 自救绕行无效 / ⛔ 连续第n次撞界且原地只挪了
    """
    stat = {}
    logs = sorted(glob.glob(os.path.join(HERE, "fly_sweep_*.log")))
    for path in logs:
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError:
            continue
        for i, ln in enumerate(lines):
            m = HIT_RE.search(ln)
            if not m:
                continue
            dm = D_RE.search(m.group(3) or "")
            d = None
            if dm:
                d = float([x for x in dm.groups() if x][0])
            win = "\n".join(lines[i + 1:i + 41])
            if any(w in win for w in OK_WORDS):
                ok = True
            elif any(w in win for w in NG_WORDS):
                ok = False
            else:
                continue          # 没结果就丢，不做无标签训练
            key = "%s|%s" % (_bucket(d), "未知")
            s = stat.setdefault(key, {"n": 0, "ok": 0, "acts": {}})
            s["n"] += 1
            s["ok"] += 1 if ok else 0
            act = "沿边滑行" if ok else "回退"
            s["acts"][act] = s["acts"].get(act, 0) + 1
    out = {}
    for k, s in stat.items():
        best = max(s["acts"].items(), key=lambda kv: kv[1])[0]
        out[k] = {"n": s["n"], "ok": s["ok"], "rate": round(s["ok"] / float(s["n"]), 3),
                  "best": best}
    os.makedirs(os.path.dirname(RULES), exist_ok=True)
    tmp = RULES + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"logs": len(logs), "stat": out}, f, ensure_ascii=False, indent=2)
    os.replace(tmp, RULES)
    if verbose:
        print("训练完成：日志 %d 份，状态档 %d 个 → %s" % (len(logs), len(out), RULES))
        for k, v in sorted(out.items()):
            print("  %-10s n=%-4d 脱困率 %5.1f%%  最佳动作=%s"
                  % (k, v["n"], v["rate"] * 100, v["best"]))
    return out


def _load():
    global _cache
    if _cache is not None:
        return _cache
    try:
        with open(RULES, encoding="utf-8") as f:
            _cache = json.load(f).get("stat") or {}
    except (OSError, ValueError):
        _cache = {}
    return _cache


# ================================ 影子复盘（F174）================================
def shadow_report(path=None, top=10):
    """F174 影子复盘：读 bound_shadow.jsonl，算一致率 + 分档分歧 + 最近分歧明细。

    老板 2026-12-09「影子（建议先做）」的配套账：先看影子跟老逻辑差多少、差在哪个档，
    攒够 2~3 晚真机再谈能不能接管。日志由 fly_sweep.Pilot.bp_shadow() 写入。
    """
    if path is None:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bound_shadow.jsonl")
    if not os.path.exists(path):
        print("还没有影子日志：%s" % path)
        print("（真机跑出一次撞界后才有；BP_SHADOW_ON=True 时自动写）")
        return False
    rows = []
    with open(path, "r", encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                rows.append(json.loads(ln))
            except ValueError:
                pass
    if not rows:
        print("影子日志为空：%s" % path)
        return False
    n = len(rows)
    diff = [r for r in rows if r.get("diff")]
    print("影子样本 %d 条：分歧 %d 条（%.1f%%）/ 一致 %d 条（%.1f%%）"
          % (n, len(diff), len(diff) * 100.0 / n, n - len(diff), (n - len(diff)) * 100.0 / n))
    from collections import defaultdict
    g = defaultdict(lambda: [0, 0])
    for r in rows:
        k = "%s|%s" % (r.get("bkt"), r.get("fc"))
        g[k][0] += 1
        if r.get("diff"):
            g[k][1] += 1
    print("--- 分档分歧（距离档|航向档）---")
    for k, v in sorted(g.items(), key=lambda x: -x[1][0]):
        print("  %-12s n=%-4d 分歧 %-4d (%5.1f%%)" % (k, v[0], v[1], v[1] * 100.0 / v[0]))
    if diff:
        print("--- 最近 %d 条分歧 ---" % min(top, len(diff)))
        for r in diff[-top:]:
            print("  %s %s|%s d=%s ang=%s hits=%s same=%s → 策略=%s / 老=%s（%s）"
                  % (r.get("t"), r.get("bkt"), r.get("fc"), r.get("d"), r.get("ang"),
                     r.get("hits"), r.get("same"), r.get("bp"), r.get("old"), r.get("why")))
    else:
        print("--- 暂无分歧：影子与老逻辑完全同步 ---")
    return True


# ================================ 自检 / 入口 ================================
def _selftest():
    cases = [
        dict(d=8,  ang=18, hits=1, same=999, fix=True,  want="沿边滑行"),
        dict(d=30, ang=24, hits=1, same=999, fix=True,  want="改道"),
        dict(d=10, ang=24, hits=3, same=12,  fix=True,  want="传送"),
        dict(d=None, ang=None, hits=1, same=999, fix=False, want="回退"),
        dict(d=120, ang=170, hits=1, same=999, fix=True, want="改道"),
    ]
    bad = 0
    for c in cases:
        want = c.pop("want")
        got = advise(**c)
        ok = got["act"] == want
        bad += 0 if ok else 1
        print("  %s d=%-5s ang=%-4s hits=%s fix=%s → %-6s（期望 %s）%s"
              % ("OK" if ok else "NG", c.get("d"), c.get("ang"), c.get("hits"),
                 c.get("fix"), got["act"], want, got["why"]))
    print("自检：%d/%d 通过" % (len(cases) - bad, len(cases)))
    return bad == 0


if __name__ == "__main__":
    import sys
    arg = (sys.argv[1] if len(sys.argv) > 1 else "--selftest").strip()
    if arg == "--train":
        train(verbose=True)
    elif arg == "--show":
        st = _load()
        print("规则表状态档 %d 个：%s" % (len(st), RULES if st else "（未训练）"))
        for k, v in sorted(st.items()):
            print("  %-10s n=%-4d 脱困率 %5.1f%%  最佳=%s"
                  % (k, v["n"], v["rate"] * 100, v["best"]))
    elif arg == "--shadow":
        shadow_report()
    elif arg == "--shadow-clear":
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "bound_shadow.jsonl")
        if os.path.exists(p):
            os.replace(p, p + time.strftime("_%Y%m%d_%H%M%S.bak"))
            print("已归档影子日志（不删除，改名带时间戳）")
        else:
            print("没有影子日志可归档")
    else:
        _selftest()
