# -*- coding: utf-8 -*-
"""F329（2026-12-18 老板）
大地图「所在城邦」锁存 —— 一次确认，全程复用；只有跨图切换才失效。

## 为什么要这一层（12-18 06:00 真机铁证）
命令行 `--region xysg`，实时坐标 (4962.8, 6617.9)、`region=null`、`map_name="弗利斯城邦"`，
日志里 `vs fls inliers=156`、`vs xysg=0`、`底图反查：目标 xysg 配不上，画面实为 fls`，
却仍然带着 xysg 口径起飞。原因不是「没判」，而是：
  · 每一层都在**各判各的**（mapsafe.probe_zone / tp_teleport._map_zone /
    助手界面._player_region / locate_source.read_region_hint），判出来的结果**不落盘**，
    下一个消费者又要从头猜；
  · 助手界面 `_player_region()` 的优先级里，`run_region` 的任务区广播排在
    `live.map_name` 之前，而 `run_region.json` 里写的正是 `--region xysg` ——
    任务区把真实位置吞掉了。
老板口径：**第一次传送/扫图时判清在哪张图，判清了就不该再继续猜。**

## 失效条件（老板 2026-12-18 明确指定）
只有「大地图切换传送」——也就是必须点击「世界地图」按钮、经世界总览/城邦横幅换到
另一张大地图的链路 —— 才能使锁存失效。
**普通传送（点传送门 / 点 BOSS 点）不失效**：恰恰相反，门本身带 ID 与中文名，
点中它落地就是「我又确认了一次自己在哪张图」。

## 二次确认（老板：每个传送门都有 ID，同时有中文名确认）
`tp_truth.json` 的门记录里 `id` 形如 `worldmap_101.json:400289`，前缀号即城邦号
（`map_id` tc-100000→100=xysg，tc-101000→101=fls）。所以「点中哪个门」本身就等价于
一次城邦级确认，不需要再跑 sift。`zone_of_gate()` 就按这条映射反推城邦，
`gate_confirm()` 把门 ID + 中文名 + 反推出的城邦一起写进锁存证据。

## 落盘结构（temp/zone_lock.json）
{
  "zone": "fls",                 # 当前已确认所在城邦；null = 无锁（判不出/刚跨图）
  "src": "gate",                 # sift / ensure_map / gate / zone_switch / hg_pos
  "gate_id": "worldmap_101.json:400289",
  "gate_name": "瀑布湖·简易节点",
  "inl": 156,
  "ts": "2026-12-18 07:03:21",
  "ttl": 900.0,
  "hist": [ {"ts":..., "ev":"set/invalidate", "zone":..., "why":...}, ... ]   # 最近 20 条
}

## 读取口径
`get()` 只在 TTL 内 + zone 合法时返回城邦，否则 None（判不出就是判不出，不给错值）。
`invalidate()` 只由「点世界地图按钮」的跨图链调用，写 zone=null 并留 inval_why。
"""
import json
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LOCK = os.path.join(HERE, "temp", "zone_lock.json")
TRUTH = os.path.join(HERE, "marks", "tp_truth.json")

ZONES = ("xysg", "fls")
TTL_DEFAULT = 900.0        # 15 分钟：一次扫图段内锁存有效；跨任务段自然过期重判
HIST_MAX = 20

# 数据源城邦号 → 图代号。来自 tp_truth.json 每图的 map_id：
#   xysg = tc-100000、fls = tc-101000；门 id 前缀 worldmap_<号>.json 与之一一对应。
NO2ZONE = {"100": "xysg", "101": "fls"}

# ★ F341（2026-12-19 老板「fls 的时候识别里放弃 xysg，xysg 的时候放弃 fls」）：
#   锁存加了「证据等级」守门 —— 弱证据不许推翻强证据。
#   事故链（12-19 实测 hist）：13:36:54 门级/进图双判据已确认 fls（hard），
#   13:41:15 被一次 ensure_map 的底图配准（soft）改写成 xysg → 整段扫图口径翻转，
#   UI 把 fls 的点画到 xysg，覆盖率也按错图算。
#   老板口径：「传送点、世界地图之类可以验证判断在哪个图……只要认定了地图，就先锁上」。
#   所以：硬证据写进来自带等级，等级更高者才能改掉不同区的锁；同区弱证据只续期不降级。
RANK = {
    "to_zone": 4,             # homegate 进图：连续两次双判据一致（最硬）
    "gate": 4,                # 点中传送门/BOSS 点：门 ID 城邦号 + 中文名互相印证
    "map_name": 4,            # 游戏自己报的城镇名（live_pos.map_name）
    "worldmap_probe": 4,      # 世界地图/家园通道双判据探针
    "zone_switch_landed": 3,  # 切图落地复核报的实际城邦（判错也是证据）
    "hg_pos": 2,              # 门账本回填
    "sift": 2,                # 底图配准（probe_zone / _map_zone）
    "ensure_map": 2,          # mapsafe.ensure_map 配准通过
    "ui_map_name": 1,         # 界面线程读到的地图名（最弱，只补空白）
    "cli": 1,
}
RANK_DEFAULT = 2
HARD_RANK = 3                 # ≥3 视为硬证据：定位侧据此「只认这张图」且禁止全区兜底


def rank_of(src):
    """证据等级（未登记的 src 按 RANK_DEFAULT 算）。"""
    return int(RANK.get(str(src or ""), RANK_DEFAULT))


def rank_enabled():
    """允许用环境变量 FLY_ZONE_RANK=0 一键退回旧行为（弱证据照样覆盖）。"""
    try:
        return str(os.environ.get("FLY_ZONE_RANK", "1")).strip().lower() not in (
            "0", "false", "off", "no")
    except Exception:
        return True


def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _load():
    try:
        with open(LOCK, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save(d):
    try:
        os.makedirs(os.path.dirname(LOCK), exist_ok=True)
        tmp = LOCK + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(tmp, LOCK)
        return True
    except Exception:
        return False


def _push_hist(d, rec):
    h = d.get("hist")
    if not isinstance(h, list):
        h = []
    h.append(rec)
    d["hist"] = h[-HIST_MAX:]


def zone_of_gate(gate_id):
    """门 ID → 所属城邦。`worldmap_101.json:400289` → fls；认不出返回 None。

    这条映射是 tp_truth.json 的真值（map_id tc-101000 对应 worldmap_101.json），
    不是猜的 —— 所以「点中这个门」就是一次硬确认。
    """
    if not gate_id:
        return None
    s = str(gate_id)
    base = s.split(":", 1)[0]                     # worldmap_101.json
    num = ""
    low = base.lower()
    if low.startswith("worldmap_") and low.endswith(".json"):
        num = base[len("worldmap_"):-len(".json")]
    elif low.startswith("tc-"):
        n = base[3:]
        num = str(int(n) // 1000) if n.isdigit() else ""
    if not num:
        return None
    return NO2ZONE.get(num)


def gate_of(zone, name):
    """按中文名在真值名册里找该门的完整记录（含 id / world / 类型）。找不到返回 None。"""
    if not zone or not name:
        return None
    try:
        with open(TRUTH, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return None
    m = (d.get("maps") or {}).get(zone) or {}
    for key, kind in (("teleports", "normal"), ("boss_teleports", "boss")):
        for t in (m.get(key) or []):
            if str(t.get("name") or "") == str(name):
                r = dict(t)
                r["_kind"] = kind
                r["_zone"] = zone
                return r
    return None


def name_by_id(gate_id):
    """门 ID → (中文名, 城邦)；认不出返回 (None, None)。用于二次确认日志。"""
    z = zone_of_gate(gate_id)
    if not z:
        return None, None
    try:
        with open(TRUTH, encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return None, z
    m = (d.get("maps") or {}).get(z) or {}
    for key in ("teleports", "boss_teleports"):
        for t in (m.get(key) or []):
            if str(t.get("id") or "") == str(gate_id):
                return t.get("name"), z
    return None, z


def set(zone, src="sift", gate_id=None, gate_name=None, inl=None, why="", ttl=None):
    """写入/刷新锁存。zone 非法则不写并返回 None（宁可不给，也不给错）。

    ★ F341 守门（老板「认定了就先锁上」）：
      ① 无锁 / 已过期 / 同区 → 正常写（同区弱证据只续期，不把 src 降级）；
      ② 有锁且新证据等级 ≥ 旧等级 → 写（硬证据可以纠正硬证据）；
      ③ 有锁、跨区、新证据更弱 → **拒绝写**，只在 hist 留一条 refused 说明。
    回退开关：FLY_ZONE_RANK=0（旧行为：谁最后写谁算）。
    """
    if zone not in ZONES:
        return None
    d = _load()
    old = d.get("zone")
    _now_s = _now()
    _ttl = float(ttl if ttl is not None else TTL_DEFAULT)
    _r_new = rank_of(src)

    # 旧锁是否仍在有效期内（与 get() 同一口径）
    _fresh, _r_old = False, -1
    if old in ZONES:
        try:
            _age = time.time() - time.mktime(
                time.strptime(d.get("ts") or "", "%Y-%m-%d %H:%M:%S"))
            _fresh = 0 <= _age <= float(d.get("ttl") or TTL_DEFAULT)
        except Exception:
            _fresh = False
        _r_old = rank_of(d.get("src"))

    if rank_enabled() and _fresh and _r_new < _r_old:
        if zone == old:
            # 同区弱证据：只续期，保留原 src/等级 —— 别让一次 ensure_map 把门级锁降级，
            # 否则下一次跨区弱证据就能推开它。
            d.update({"ts": _now_s, "ttl": _ttl})
            _push_hist(d, {"ts": _now_s, "ev": "refresh", "zone": zone,
                           "src": d.get("src"), "by": src, "why": why or ""})
            _save(d)
            return d
        # 跨区且更弱 → 拒绝（这就是 13:41 那次 xysg 覆盖 fls 的挡板）
        _push_hist(d, {"ts": _now_s, "ev": "refused", "zone": old, "was": old,
                       "src": d.get("src"), "by": src,
                       "want": zone, "want_rank": _r_new, "have_rank": _r_old,
                       "why": why or ""})
        _save(d)
        return None

    d.update({
        "zone": zone,
        "src": src,
        "gate_id": gate_id,
        "gate_name": gate_name,
        "inl": inl,
        "ts": _now_s,
        "ttl": _ttl,
        "rank": _r_new,
    })
    d.pop("invalidated_at", None)
    d.pop("invalid_why", None)
    _push_hist(d, {"ts": d["ts"], "ev": "set", "zone": zone, "src": src,
                   "gate_id": gate_id, "gate_name": gate_name,
                   "was": old, "rank": _r_new, "why": why or ""})
    _save(d)
    return d


def gate_confirm(zone, name, tag=""):
    """点中传送门 / BOSS 点后的**二次确认**：门 ID + 中文名 → 城邦 → 写锁存 + 打日志。

    老板口径（2026-12-18）：每个传送门都有 ID，同时有中文名确认，点中它就能直接
    确认自己在哪张图，不该再靠坐标兜底猜。返回 dict（含 ok/zone/gate_id/gate_name/why）。
    """
    out = {"ok": False, "zone": None, "gate_id": None, "gate_name": name, "why": ""}
    rec = gate_of(zone, name)
    if not rec:
        out["why"] = "名册里查不到「%s」的 ID（无法做门级确认）" % name
        return out
    gid = rec.get("id")
    gz = zone_of_gate(gid)
    out["gate_id"] = gid
    out["zone"] = gz
    if gz is None:
        out["why"] = "门 ID %r 认不出城邦号" % gid
        return out
    if gz != zone:
        out["why"] = ("门 ID %r 属于 %s，与目标 %s 不符 —— 拒绝用这个门做确认"
                      % (gid, gz, zone))
        return out
    set(gz, src="gate", gate_id=gid, gate_name=name,
        why="点中传送门二次确认%s" % ("（%s）" % tag if tag else ""))
    out["ok"] = True
    out["why"] = "门 ID %r（%s）→ %s" % (gid, name, gz)
    return out


def get(fresh_only=True):
    """读锁存：返回 dict（zone/src/ts/...）；无锁/过期/非法返回 None。"""
    d = _load()
    z = d.get("zone")
    if z not in ZONES:
        return None
    if not fresh_only:
        return d
    ts = d.get("ts")
    ttl = float(d.get("ttl") or TTL_DEFAULT)
    try:
        age = time.time() - time.mktime(time.strptime(ts, "%Y-%m-%d %H:%M:%S"))
    except Exception:
        return None
    if age < 0 or age > ttl:
        return None
    return d


def zone(fresh_only=True):
    """只要城邦代号：'fls' / 'xysg' / None。"""
    d = get(fresh_only=fresh_only)
    return d.get("zone") if d else None


def hard_zone():
    """★ F341：只返回「硬证据」锁的城邦（等级 ≥ HARD_RANK），否则 None。

    定位侧（locate_source / mapcore_locate）用它决定「只认这张图、不许全区兜底」。
    软锁（sift / ensure_map）不享受这个待遇：它本身就可能是判错的那一方，
    拿它去封死全区搜索只会把定位一起锁死。
    """
    d = get()
    if not d:
        return None
    z = d.get("zone")
    if z not in ZONES:
        return None
    if rank_of(d.get("src")) < HARD_RANK:
        return None
    return z


def scope():
    """★ F341：定位匹配范围（白名单）——返回 (zone, src)。

    优先级：硬锁 > 任意有效锁 > (None, "") 交给调用方自己再退（如 run_region 广播）。
    """
    d = get()
    if d and d.get("zone") in ZONES:
        return d.get("zone"), str(d.get("src") or "")
    return None, ""


def last_refused():
    """最近一条被守门拒绝的跨区弱证据（给日志/自检看），没有返回 None。"""
    d = _load()
    for rec in reversed(d.get("hist") or []):
        if rec.get("ev") == "refused":
            return rec
    return None


def invalidate(why="world_map_switch", keep_hist=True):
    """使锁存失效 —— **只允许「大地图切换传送（点世界地图按钮）」这条链调用**。

    普通传送门 / BOSS 点传送**不调**本函数：点中门本身就是一次城邦确认。
    """
    d = _load() if keep_hist else {}
    old = d.get("zone")
    d.update({
        "zone": None,
        "src": "invalidated",
        "gate_id": None,
        "gate_name": None,
        "inl": None,
        "ts": _now(),
        "ttl": float(d.get("ttl") or TTL_DEFAULT),
        "invalidated_at": _now(),
        "invalid_why": why,
    })
    _push_hist(d, {"ts": d["ts"], "ev": "invalidate", "zone": None,
                   "was": old, "why": why})
    _save(d)
    return d


def invalidate_soft(why="ensure_unknown"):
    """只失效「软锁」：当前锁证据等级 < HARD_RANK 时清掉，硬锁（rank>=HARD_RANK）原样保留。

    ★ F351-D3（2026-12-20 老板「fls 锁存要能解锁」）：
      底图两个区都配不过（判不出）时，弱证据（sift / ensure_map / ui_map_name）留下的锁
      会让下游只在那一张图上搜，越搜越偏 —— 这种锁本来就该扔。但「点中带城邦号的门」
      「世界地图切换」这类 rank>=HARD_RANK 的硬锁是实打实确认过的，判不出区**不动它**。
    返回 True=已清软锁，False=没清（无锁 / 已是硬锁）。
    """
    try:
        d = get(fresh_only=False)
    except Exception:
        return False
    z = (d or {}).get("zone")
    s = str((d or {}).get("src") or "")
    if not z:
        return False
    try:
        if int(rank_of(s)) >= int(HARD_RANK):
            return False
    except Exception:
        return False
    invalidate(why=why, keep_hist=True)
    return True


def note(ev, why=""):
    """只往历史里记一条事件，**不动当前锁**（F351-D4：落地复核判不出时留痕用）。

    锁存的历史是排查跨区问题的唯一账本；"判不出所以什么都没发生"本身也要留一条，
    否则事后只能看到一段空白。
    """
    try:
        d = _load()
        _push_hist(d, {"ts": _now(), "ev": str(ev), "zone": d.get("zone"), "why": str(why)})
        _save(d)
        return True
    except Exception:
        return False


def same_as(zone_want):
    """锁存是否与 zone_want 一致：True / False / None（无锁）。"""
    z = zone()
    if not z:
        return None
    return z == zone_want


def describe():
    """一行摘要，给日志/自检用。

    ★ F354（2026-12-20 老板「C：急停/解锁日志别误导」）：
      旧版这里走 get(fresh_only=False)，而 get() 在 zone 不在 ZONES 时直接返回 None →
      invalidate() 刚写下的「已主动解锁」现场（zone=None / src=invalidated）也会被读成
      「无锁存文件」，日志读起来像「本来就没锁」，跟 F351 的「主动解锁」正好相反。
      改成直读文件：invalidated 就报「锁存=空（已主动解锁：why @ ts）」，真没文件才报
      「无锁存文件」。只改这一行摘要的读法与措辞，锁存写入/TTL/rank 规则一律不动。
    """
    d = _load()
    if not d:
        return "无锁存文件"
    if d.get("zone") in ZONES:
        _r = rank_of(d.get("src"))
        _rf = last_refused()
        _tail = ""
        if _rf and str(_rf.get("want") or "") != str(d.get("zone") or ""):
            _tail = "｜已挡回弱证据 %s→%s" % (_rf.get("by"), _rf.get("want"))
        return ("锁存=%s src=%s rank=%d(%s) gate=%r(%r) ts=%s%s"
                % (d.get("zone"), d.get("src"), _r,
                   "硬" if _r >= HARD_RANK else "软", d.get("gate_name"),
                   d.get("gate_id"), d.get("ts"), _tail))
    if d.get("invalid_why") or str(d.get("src") or "") == "invalidated":
        return "锁存=空（已主动解锁：%s @ %s）" % (
            d.get("invalid_why") or "invalidated", d.get("ts"))
    return "锁存=空（%s @ %s）" % (d.get("invalid_why") or "判不出", d.get("ts"))


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "clear":
        invalidate("cli_clear")
        print("已失效：", describe())
    elif len(sys.argv) > 1 and sys.argv[1] == "set":
        set(sys.argv[2] if len(sys.argv) > 2 else "", src="cli")
        print("已写入：", describe())
    else:
        print(describe())
        print("门 ID 反推自检：",
              zone_of_gate("worldmap_101.json:400289"),
              zone_of_gate("worldmap_100.json:200128"))
        # F341 证据等级自检：不碰真实锁存，只用只读口径验证守门规则
        print("证据等级：gate=%d to_zone=%d sift=%d ensure_map=%d（硬门线 %d）"
              % (rank_of("gate"), rank_of("to_zone"), rank_of("sift"),
                 rank_of("ensure_map"), HARD_RANK))
        print("硬锁=%r 匹配范围=%r 守门=%s"
              % (hard_zone(), scope(), "开" if rank_enabled() else "关(FLY_ZONE_RANK=0)"))
