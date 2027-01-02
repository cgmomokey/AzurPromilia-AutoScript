# -*- coding: utf-8 -*-
"""APbetterMap 地图数据层（只读，无副作用）

结论来源（2026-12-05 实测）：
1. POI 数据在 APbetterMap\\maps\\poi\\tc-*.js，内容是 window.TCMapData.receive("<mapId>","<base64(gzip(json))>")。
2. 每条 POI 同时携带两套坐标：
   - xyz    = 游戏世界坐标 (x, y高度, z)
   - map    = 地图平面坐标 {lat, lng}，取值空间 0~8192
3. xyz 的水平面 (x, z) -> map(lng, lat) 是 **纯缩放+平移、零旋转的相似变换**，
   用 26 个 teleport 点标定残差 = 0.00px（不是拟合近似，是确定性映射）。
4. map(lat, lng) -> 底图像素： px = lng*k, py = (8192-lat)*k, k = size/8192。
5. 底图 APbetterMap\\maps\\cache\\<zone>_z7_d2.png 是 4096x4096 的已拼接全图，
   等价于 8192 空间的 1/2 降采样，免去自行拼接。

用法：
    import mapdata as M
    M.calibrate("tc-101000")                     # 自检并缓存标定参数
    M.world_to_map("tc-101000", 368.7, -156.0)   # -> (lng, lat)
    M.map_to_px("tc-101000", 3338.21, 1618.80, 2048)   # -> (px, py)
    M.teleports("fls")                           # -> [ {name, named, lng, lat, xyz}, ... ]
"""
import base64
import gzip
import io
import json
import os
import re

import numpy as np

def _pick_ap_base():
    """★ 2026-12-08 内置化：地图数据根目录恒为助手自带的 ``fly_sweep/mapcore``。

    历史实现在 ``J:\\GAL`` 下 glob 找 ``APbetterMap-v*`` 外部安装目录，那是
    "再开一个软件"的依赖来源，已按老板铁律彻底废弃：不探测、不回退外部目录。
    函数名保留只为兼容既有调用点。
    """
    import map_home
    return map_home.MAP_CORE


AP_ROOT = _pick_ap_base()
POI_DIR = os.path.join(AP_ROOT, "maps", "poi")
CACHE_DIR = os.path.join(AP_ROOT, "maps", "cache")

# 区域缩写 -> 地图数据 mapId
#   ★ F478（2027-01-02 老板）：xll 补进映射。
#     实测 `maps\poi\tc-200000.js` 一直在包里（109,495 B，region-exploration-data.js
#     也是同源），但 ZONES 从来只登记 fls/xysg —— 于是任何带 "xll" 的调用都会掉进
#     `else zone` 那条兜底，被原样拼成 `poi\xll.js`。这里对齐真实资产。
ZONES = {
    "fls": "tc-101000",   # 弗利斯城邦（第二张图）
    "xysg": "tc-100000",  # 第一张图（含夏露露村、帝那图姆）
    "xll": "tc-200000",   # 夏露露村（村图，F478 补齐；只用于 POI 数据解析，不当"城邦判区"用）
}

# 区域代号白名单（对外唯一口径）：只接受这三个缩写。
ZONE_WHITELIST = ("fls", "xysg", "xll")
# 全部合法 mapId（ZONES 的值 + 允许直接传 mapId 的调用）
MAP_IDS = frozenset(ZONES.values())

_MAP_ID_RE = re.compile(r"^tc-\d{6}$")


def resolve_map_id(zone, where=""):
    r"""区域代号（或 mapId）→ POI 数据 mapId；非法值一律抛异常，**绝不拼进路径**。

    ★ F478（2027-01-02 老板）根治：v1.04 报错
      `[Errno 2] No such file or directory: '...\mapcore\maps\poi\xllxls'`
      病根就是旧写法 `ZONES[zone] if zone in ZONES else zone`：
      没登记的脏值（实测 `xllxls`）被原样当文件名，`io.open` 抛 FileNotFoundError，
      抛出来的只有 C 库那句 Errno 2，看不出是谁传的坏值、也看不出本来想要哪张图。
      现在：命中缩写走映射；本身就是合法 mapId 的原样返回（兼容老调用）；
      其它值 raise ValueError，异常里带上调用点（where），日志能直接定位来源。
    """
    z = str(zone if zone is not None else "").strip()
    if not z:
        raise ValueError("区域代号为空%s —— 拒绝解析 POI 数据文件（合法值：%s）"
                         % (("（%s）" % where) if where else "", "/".join(ZONE_WHITELIST)))
    if z in ZONES:
        return ZONES[z]
    if z in MAP_IDS or _MAP_ID_RE.match(z):
        return z
    raise ValueError("非法区域代号 %r%s —— 只接受 %s 或 mapId（如 tc-100000），"
                     "拒绝拼成 POI 文件路径"
                     % (z, ("（%s）" % where) if where else "", "/".join(ZONE_WHITELIST)))

# 传送类别的展示名（数据源里 displayName 就是这两个之一，无名点统一叫"传送点"）
NAMED_PLACEHOLDER = ("传送点", "")

# 老板 2026-12-05 决策：数据源无正式名的「传送点」判定为假点，直接忽略，
# 不进真值库、不参与识别与点击。置 False 可恢复原始全量视图。
IGNORE_UNNAMED = True

# 老板 2026-12-05 追加裁定（按 POI id 精确指定，不看 zone / 显示名猜）：
#   fake = 数据源有正式名，但游戏里是虚假点，点不动 / 无法传送 -> 剔除，不识别不点击
#   skip = 能传送但会切到别的图（进村地图 / 新手村），不纳入传送环
STATUS_OVERRIDE = {
    "worldmap_100.json:200029": "fake",   # 夏露露村（tc-100000）：虚假传送点，无法传送
    "worldmap_101.json:200369": "skip",   # 新芽山谷（tc-101000）：进村传送，会进新手村地图，无需传送
    # 2026-12-05 实测：有正式名但点击只开活动/城邦面板，无传送按钮
    # ★ F406（2026-12-26 老板）：弗利斯城·星脉节点 不再覆盖成 ui_panel —— 老板要求纳入传送点账。
    #   注意：它面板右下无传送按钮（2026-12-05 实测），所以 tp_truth 里给的是 panel_btn="none"，
    #   只参与门覆盖/候选池，不进名册直传点击通道。
    # "worldmap_101.json:200283": "ui_panel",  # 弗利斯城·星脉节点（F406 解禁）
}

# 剔除原因备注（与 STATUS_OVERRIDE 配套，写进真值库备查）
STATUS_NOTE = {
    "worldmap_101.json:200283": "点击后打开「弗利斯城邦 / 星脉节点 / 奇袭对决·奇迹对决」活动面板，"
                               "右下无传送按钮，实测 2026-12-05；判定为活动入口型节点，不纳入传送环。",
}

STATUS_OK = "ok"

# ---- BOSS 点位分类（2026-12-05 实测裁定）----
# 数据源 category=boss 的点分两类，用 raw.expandId 即可确定性区分：
#   expandId <  1000  -> 地区首领/幻兽 BOSS，点开右侧面板有「传送」按钮，可传送
#   expandId >= 9000  -> 金色强敌，点开面板只有「追踪」，不能传送
# 注意：不能靠按钮模板区分——find_teleport_btn() 会把「追踪」和「传送」识别成同形按钮，
# 必须按 expandId 分组判类，按钮只做旁证。
BOSS_TP_MAX_EXPAND_ID = 1000
# 弗利斯城邦（tc-101000）的 113/114 组是蓝色幻兽 BOSS，其余可传送组都是红色地区首领
BOSS_PHANTOM_GROUPS = {113, 114}
# 实测面板信息（等级/颜色/底部主按钮），仅作旁证与识别参考，不参与可传送判定
BOSS_PROBE = {
    "雷冠牦": {"level": 74, "color": "红金", "panel_btn": "传送", "zone": "fls"},
    "炎鬃霸主": {"level": 70, "color": "红", "panel_btn": "传送", "zone": "fls"},
    "幻域兽·柯瑞夏": {"level": 74, "color": "蓝", "panel_btn": "传送", "zone": "fls"},
    "幻域兽·阿玛尔蒂亚": {"level": 76, "color": "蓝", "panel_btn": "传送", "zone": "fls"},
    "铁鬃霸主": {"level": 30, "color": "红", "panel_btn": "传送", "zone": "xysg"},
    "森彩灵蝶": {"level": 40, "color": "红紫", "panel_btn": "传送", "zone": "xysg"},
    "角斗蜥": {"level": 35, "color": "红", "panel_btn": "传送", "zone": "xysg"},
    "巨刺凶鸟": {"level": 60, "color": "紫红", "panel_btn": "传送", "zone": "xysg"},
    "怯影之翼": {"level": 45, "color": "黑红", "panel_btn": "传送", "zone": "xysg"},
}

_PACK_CACHE = {}
_CALIB = {}


def load_pack(map_id):
    """读取并解压 tc-*.js，返回原始 dict（含 points）。

    ★ F478（2027-01-02 老板）：拼路径**之前**先校验，读盘**之前**先 isfile。
      旧实现直接 `io.open(POI_DIR\\<脏值>.js)`，坏值只会换来一句 Errno 2；
      现在非法值抛带来源的 ValueError，文件缺失抛带绝对路径的 FileNotFoundError。
    """
    if map_id in _PACK_CACHE:
        return _PACK_CACHE[map_id]
    _mid = str(map_id if map_id is not None else "").strip()
    if not _MAP_ID_RE.match(_mid):
        raise ValueError("POI mapId 非法：%r（只接受 tc-加 6 位数字，如 tc-100000），"
                         "拒绝拼成文件路径；区域代号请先过 resolve_map_id()" % (map_id,))
    path = os.path.join(POI_DIR, _mid + ".js")
    if not os.path.isfile(path):
        raise FileNotFoundError("POI 数据文件不存在: %s（mapId=%s）—— 地图数据不全或路径不对，"
                                "请核对 mapcore\\maps\\poi" % (path, _mid))
    src = io.open(path, encoding="utf-8").read()
    m = re.search(r'receive\("%s","([^"]+)"' % re.escape(_mid), src)
    if not m:
        raise ValueError("无法解析 POI 包: %s（文件 %s）" % (_mid, path))
    data = json.loads(gzip.decompress(base64.b64decode(m.group(1))).decode("utf-8"))
    _PACK_CACHE[_mid] = data
    return data


def points(map_id, category=None):
    pts = load_pack(map_id)["points"]
    if category:
        return [p for p in pts if p.get("category") == category]
    return pts


def calibrate(map_id):
    """用 teleport+boss 点标定 xyz(x,z) -> map(lng,lat) 的缩放与平移，并校验残差。"""
    if map_id in _CALIB:
        return _CALIB[map_id]
    pts = [p for p in points(map_id) if p.get("category") in ("teleport", "boss")]
    X = np.array([[p["xyz"][0], p["xyz"][2]] for p in pts], float)
    Y = np.array([[p["map"]["lng"], p["map"]["lat"]] for p in pts], float)
    sx = (Y[:, 0] * X[:, 0]).sum() / (X[:, 0] ** 2).sum() if np.any(X[:, 0]) else 0.0
    # 用最小二乘解 scale + 两轴平移（无旋转）
    A = np.zeros((len(X) * 2, 3))
    b = np.zeros(len(X) * 2)
    A[0::2, 0] = X[:, 0]
    A[0::2, 1] = 1.0
    b[0::2] = Y[:, 0]
    A[1::2, 0] = X[:, 1]
    A[1::2, 2] = 1.0
    b[1::2] = Y[:, 1]
    # scale 两轴强制一致：先分别解，再取均值复算残差
    sol, *_ = np.linalg.lstsq(A, b, rcond=None)
    scale = float(sol[0])
    ox, oy = float(sol[1]), float(sol[2])
    pred_lng = scale * X[:, 0] + ox
    pred_lat = scale * X[:, 1] + oy
    res = np.hypot(pred_lng - Y[:, 0], pred_lat - Y[:, 1])
    _CALIB[map_id] = {
        "scale": scale, "offset": (ox, oy), "n": len(pts),
        "res_mean": float(res.mean()), "res_max": float(res.max()),
    }
    return _CALIB[map_id]


def world_to_map(map_id, x, z):
    c = calibrate(map_id)
    return c["scale"] * x + c["offset"][0], c["scale"] * z + c["offset"][1]


def map_to_world(map_id, lng, lat):
    c = calibrate(map_id)
    return (lng - c["offset"][0]) / c["scale"], (lat - c["offset"][1]) / c["scale"]


def map_to_px(map_id, lng, lat, size=4096):
    """map(lng,lat)(0~8192 空间) -> 底图像素坐标；size 为底图边长（4096 或 2048）。"""
    k = size / 8192.0
    return lng * k, (8192.0 - lat) * k


def px_to_map(map_id, px, py, size=4096):
    k = 8192.0 / size
    return px * k, 8192.0 - py * k


def base_map_png(zone):
    return os.path.join(CACHE_DIR, "%s_z7_d2.png" % zone)


def normalize_name(s):
    for ch in ("·", "-", "—", "・", "_", " ", "\u3000"):
        s = s.replace(ch, "")
    return s.strip()


def teleport_status(pid):
    """POI id -> 状态：ok / fake / skip / ui_panel（未列入 OVERRIDE 的即 ok）。"""
    return STATUS_OVERRIDE.get(pid, STATUS_OK)


def teleports(zone, include_unnamed=None, status=STATUS_OK):
    """返回该区域的传送设施列表，附带世界坐标、正式名与可传送状态。

    默认按 IGNORE_UNNAMED 过滤掉数据源无正式名的「传送点」（判为假点）。
    include_unnamed=True 可强制返回全量。
    status：默认 "ok" 只要真正可传送的点；传 "all" 或状态列表可取 fake/skip 备查。
    """
    map_id = resolve_map_id(zone, "teleports")   # ★ F478：非法代号在这里就抛，不再拼路径
    keep_unnamed = (not IGNORE_UNNAMED) if include_unnamed is None else include_unnamed
    if status == "all" or status is None:
        allowed = None
    elif isinstance(status, str):
        allowed = {status}
    else:
        allowed = set(status)
    out = []
    for p in points(map_id, "teleport"):
        x, _, z = p["xyz"]
        named = p["displayName"] not in NAMED_PLACEHOLDER
        if not named and not keep_unnamed:
            continue
        st = teleport_status(p["id"])
        if allowed is not None and st not in allowed:
            continue
        out.append({
            "id": p["id"],
            "name": p["displayName"],
            "named": named,
            "status": st,
            "note": STATUS_NOTE.get(p["id"], ""),
            "lng": p["map"]["lng"],
            "lat": p["map"]["lat"],
            "xyz": (x, z),
            "map_id": map_id,
        })
    out.sort(key=lambda q: q["lat"])
    return out


def boss_kind(expand_id, zone=None):
    """按 expandId 判 BOSS 类别：boss=红色地区首领 / phantom=蓝色幻兽 / elite=金色强敌。"""
    if expand_id is None:
        return "unknown"
    if expand_id >= 9000:
        return "elite"
    if expand_id in BOSS_PHANTOM_GROUPS and (zone is None or ZONES.get(zone) == "tc-101000"):
        return "phantom"
    return "boss"


def bosses(zone, teleportable_only=False):
    """返回该区域 category=boss 的点位，附 expandId 分类与是否可传送。

    可传送判据（2026-12-05 实测 9/9 成立）：expandId < BOSS_TP_MAX_EXPAND_ID。
    expandId >= 9000 的是金色强敌，面板只有「追踪」，不能传送，teleportable=False。
    """
    map_id = resolve_map_id(zone, "bosses")      # ★ F478：同上，非法代号不拼路径
    out = []
    for p in points(map_id, "boss"):
        x, _, z = p["xyz"]
        eid = p.get("raw", {}).get("expandId")
        kind = boss_kind(eid, zone)
        rec = {
            "id": p["id"],
            "name": p["displayName"],
            "expand_id": eid,
            "kind": kind,
            "teleportable": kind in ("boss", "phantom"),
            "lng": p["map"]["lng"],
            "lat": p["map"]["lat"],
            "xyz": (x, z),
            "map_id": map_id,
        }
        rec.update(BOSS_PROBE.get(p["displayName"], {}))
        if teleportable_only and not rec["teleportable"]:
            continue
        out.append(rec)
    out.sort(key=lambda q: (not q["teleportable"], q["name"]))
    return out


if __name__ == "__main__":
    for z, mid in ZONES.items():
        c = calibrate(mid)
        tp = teleports(z)
        named = sum(1 for t in tp if t["named"])
        print("%s (%s): scale=%.6f offset=(%.2f, %.2f) 残差 mean=%.4fpx max=%.4fpx  n=%d"
              % (z, mid, c["scale"], c["offset"][0], c["offset"][1],
                 c["res_mean"], c["res_max"], c["n"]))
        print("   传送设施 %d（有名 %d / 无名 %d）  首领 %d  底图存在=%s"
              % (len(tp), named, len(tp) - named, len(bosses(z)), os.path.exists(base_map_png(z))))
