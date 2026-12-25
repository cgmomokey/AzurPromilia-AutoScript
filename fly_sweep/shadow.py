# -*- coding: utf-8 -*-
"""影子台（老板口语代称「影子模式」）—— 大版本前先把新逻辑挂成影子：只记建议、绝不改行为。

【名字对照】老板说「影子模式」= 本脚本 `shadow.py`。它是通用壳，不是某条业务规则。
首个用户是 F174 撞界策略影子（`bound_policy.py` + `bound_shadow.jsonl`），
本脚本负责把那一套做法抽成任何功能都能用的形状，并接管它的开关。

【铁律】影子只写日志，**永不返回值给主链**。主链该怎么做还怎么做，影子只在旁边记「我本来会怎么做」。
        要接管必须过门禁（样本够 + 分歧可控 + 分歧逐条解释过），不许「跑两晚就合并」。

===== 用法 =====
    python shadow.py --status               # 看全局和各 key 的开关
    python shadow.py --on [key]             # 开影子（不带 key = 全局开）
    python shadow.py --off [key]            # 关影子（不带 key = 全局关）
    python shadow.py --report [key]         # 复盘：样本/分歧率/按 why 分组/最近分歧
    python shadow.py --gate bound           # 门禁判定：够不够格谈合并
    python shadow.py --clear <key>          # 清空某 key 的样本（先确认再动手）
    python shadow.py --template             # 打印接入模板（新功能怎么挂影子）

===== 主链接入（两行，禁止多写）=====
    import shadow
    shadow.record("bound", proposal=新建议, actual=老逻辑结果, why="为什么这么建议",
                  meta={"d": 距离, "ang": 航向})
    # 开关在 temp/shadow_switch.json 里，改文件即切线，不用动代码、不用重发版本

退出码：0 正常；1 门禁没过；2 用法错。
"""
import io
import json
import os
import sys
import time

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

BASE = os.path.dirname(os.path.abspath(__file__))          # ...\fly_sweep
TEMP = os.path.join(BASE, "temp")
SWITCH = os.path.join(TEMP, "shadow_switch.json")
# 门禁默认值：样本至少这么多条，分歧率不超过这个比例，才允许谈「影子转正」
MIN_N = 100
MAX_DIV = 0.15


def _default_switch():
    return {"global": False, "keys": {}}


def load_switch():
    try:
        with io.open(SWITCH, encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict):
            return _default_switch()
        d.setdefault("global", False)
        d.setdefault("keys", {})
        return d
    except (IOError, OSError, ValueError):
        return _default_switch()


def save_switch(d):
    if not os.path.isdir(TEMP):
        os.makedirs(TEMP, exist_ok=True)
    with io.open(SWITCH, "w", encoding="utf-8") as f:
        f.write(json.dumps(d, ensure_ascii=False, indent=2))
    return SWITCH


def switch_exists():
    return os.path.exists(SWITCH)


def is_on(key, default=False):
    """主链只调这一个判断。

    优先级：单 key 设置 > 全局设置 > default。
    **开关文件根本不存在时直接返 default** —— 这样「从没碰过开关」的老行为一字不变
    （F174 撞界影子原默认是开，接入本脚本后仍必须是开，不许因为引入了影子台就把它关掉）。
    读盘异常也返 default，绝不让影子台影响挂机。
    """
    if not switch_exists():
        return bool(default)
    try:
        d = load_switch()
    except Exception:                                     # noqa: BLE001
        return bool(default)
    if key in d["keys"]:
        return bool(d["keys"][key])
    if "global" in d and d.get("_global_set"):
        return bool(d["global"])
    return bool(default)


def set_on(key, val):
    d = load_switch()
    if key:
        d["keys"][key] = bool(val)
    else:
        d["global"] = bool(val)
        d["_global_set"] = True        # 标记「全局被显式设过」，否则默认值优先
    save_switch(d)
    return is_on(key, default=False) if key else d["global"]


def _log_path(key):
    return os.path.join(BASE, "shadow_%s.jsonl" % key)


def record(key, proposal, actual, why="", meta=None, subject=""):
    """影子记录：只落盘，返回 None（永不把建议塞回主链）。"""
    row = {
        "t": time.strftime("%Y-%m-%d %H:%M:%S"),
        "key": key,
        "subject": subject or ((meta or {}).get("subject") if isinstance(meta, dict) else "") or "",
        "proposal": proposal,
        "actual": actual,
        "why": why,
        "diff": (str(proposal) != str(actual)),
        "meta": meta or {},
    }
    try:
        with io.open(_log_path(key), "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
    except (IOError, OSError) as e:
        print("[shadow] 写日志失败（不影响主流程）：%s" % e)
    return None


def _rows(key):
    p = _log_path(key)
    if not os.path.exists(p):
        return []
    out = []
    with io.open(p, encoding="utf-8", errors="replace") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                out.append(json.loads(ln))
            except ValueError:
                pass
    return out


def _keys():
    """已有影子的 key：本壳的 shadow_*.jsonl + 历史遗留的 bound_shadow.jsonl。"""
    out = set()
    try:
        for n in os.listdir(BASE):
            if n.startswith("shadow_") and n.endswith(".jsonl"):
                out.add(n[len("shadow_"):-len(".jsonl")])
            if n.endswith("_shadow.jsonl"):                 # F174 老命名 bound_shadow.jsonl
                out.add(n[:-len("_shadow.jsonl")])
    except OSError:
        pass
    return sorted(out)


def _rows_any(key):
    """读样本：优先本壳命名，读不到再兼容 F174 的 old 字段。"""
    rs = _rows(key)
    legacy = os.path.join(BASE, "%s_shadow.jsonl" % key)
    if not rs and os.path.exists(legacy):
        with io.open(legacy, encoding="utf-8", errors="replace") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = json.loads(ln)
                except ValueError:
                    continue
                rs.append({
                    "t": r.get("t", ""),
                    "proposal": r.get("bp"),
                    "actual": r.get("old"),
                    "why": r.get("why", ""),
                    "diff": bool(r.get("diff")),
                    "meta": {k: r.get(k) for k in ("bkt", "fc", "d", "ang", "hits", "same")},
                })
    return rs


def report(key=None, top=8):
    keys = [key] if key else _keys()
    if not keys:
        print("还没有任何影子样本（shadow_*.jsonl 不存在）。")
        print("开影子：python shadow.py --on <key>，再跑真机；主链按模板 record() 才有数据。")
        return 0
    print("=" * 92)
    print("影子复盘")
    print("=" * 92)
    for k in keys:
        rs = _rows_any(k)
        onoff = "开" if is_on(k) else "关"
        if not rs:
            print("\n[%s] 开关=%s  样本 0 条 —— 开了影子但还没记录。" % (k, onoff))
            continue
        n = len(rs)
        diff = [r for r in rs if r.get("diff")]
        rate = len(diff) * 100.0 / n
        print("\n[%s] 开关=%s  样本 %d 条：分歧 %d（%.1f%%）/ 一致 %d（%.1f%%）"
              % (k, onoff, n, len(diff), rate, n - len(diff), 100 - rate))
        g = {}
        for r in diff:
            w = (r.get("why") or "未写 why")[:40]
            g[w] = g.get(w, 0) + 1
        if g:
            print("  分歧按 why 分组（不是分歧率越低越好，要看分在哪）：")
            for w, c in sorted(g.items(), key=lambda x: -x[1])[:top]:
                print("    %-42s %d 次" % (w, c))
        for r in diff[-top:]:
            print("  · %s 建议=%s / 实际=%s（%s）" % (r.get("t"), r.get("proposal"),
                                                    r.get("actual"), (r.get("why") or "")[:36]))
        if not diff:
            print("  · 暂无分歧：影子与老逻辑完全同步。")
        ok, note = _judge(n, len(diff))
        print("  门禁：%s —— %s" % ("可谈合并" if ok else "还不能合并", note))
    return 0


def _judge(n, ndiff, min_n=MIN_N, max_div=MAX_DIV):
    if n < min_n:
        return False, "样本 %d < %d，继续攒" % (n, min_n)
    div = ndiff / float(n)
    if div > max_div:
        return False, "分歧率 %.1f%% > %.0f%%，先解释清楚每条分歧再谈" % (div * 100, max_div * 100)
    return True, "样本 %d、分歧率 %.1f%%，达标；合并后仍需真机对比一轮" % (n, div * 100)


def gate(key):
    rs = _rows_any(key)
    n = len(rs)
    nd = len([r for r in rs if r.get("diff")])
    ok, note = _judge(n, nd)
    print("[%s] %s —— %s" % (key, "可谈合并" if ok else "还不能合并", note))
    return 0 if ok else 1


def status():
    d = load_switch()
    print("开关文件：%s（%s）" % (SWITCH, "存在" if os.path.exists(SWITCH) else "尚未创建"))
    print("全局：%s" % ("开" if d["global"] else "关"))
    ks = sorted(set(list(d["keys"].keys()) + _keys()))
    if not ks:
        print("还没有任何影子 key。")
        return 0
    for k in ks:
        mine = d["keys"].get(k)
        eff = is_on(k)
        print("  %-10s 单key=%s  生效=%s  样本=%d"
              % (k, ("开" if mine else "关") if mine is not None else "未设",
                 "开" if eff else "关", len(_rows_any(k))))
    return 0


TEMPLATE = '''# ---- 新功能挂影子：主链只加这两行，其余一行不要动 ----
import shadow

if shadow.is_on("<key>"):                       # key 随便起，如 "tp" / "pose" / "bound"
    shadow.record("<key>",
                  proposal=<新逻辑算出的结论>,   # 只记录，不返回、不赋值、不影响主流程
                  actual=<老逻辑算出的结论>,
                  why="<为什么这么建议，用于分歧复盘>",
                  meta={<关键输入，如距离/航向/分数>})

# ---- 切线不改代码 ----
#   python shadow.py --on <key>    → 真机跑，攒样本
#   python shadow.py --report      → 看分歧率与 why 分布
#   python shadow.py --gate <key>  → 门禁过了才允许合并
'''


def template():
    print(TEMPLATE)
    return 0


def main():
    args = sys.argv[1:]

    def _val(flag):
        i = args.index(flag)
        if i + 1 < len(args) and not args[i + 1].startswith("-"):
            return args[i + 1]
        return ""

    if "--template" in args:
        return template()
    if "--status" in args:
        return status()
    if "--on" in args:
        k = _val("--on")
        v = set_on(k, True)
        print("已开影子：%s（开关文件 %s）" % (k or "全局", SWITCH))
        return 0 if v else 1
    if "--off" in args:
        k = _val("--off")
        set_on(k, False)
        print("已关影子：%s" % (k or "全局"))
        return 0
    if "--gate" in args:
        k = _val("--gate")
        if not k:
            print("用法：python shadow.py --gate <key>")
            return 2
        return gate(k)
    if "--clear" in args:
        k = _val("--clear")
        if not k:
            print("用法：python shadow.py --clear <key>")
            return 2
        p = _log_path(k)
        if not os.path.exists(p):
            print("没有样本文件：%s" % p)
            return 0
        bak = p + ".bak_%s" % time.strftime("%Y%m%d_%H%M%S")
        os.rename(p, bak)
        print("样本已转存（不删，可回滚）：%s" % bak)
        return 0
    if "--report" in args:
        k = _val("--report")
        return report(k or None)
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
