# -*- coding: utf-8 -*-
"""F375：奇波刷新区（R80）· 门辖区收益核算（只读，无副作用）。

★ 老板口径（2026-12-22 原话）：
  「传送和逃脱传送后，都选择门覆盖区孔洞最大的区域。前提是计算加上刚才做的奇波刷新区，
    减去每天的覆盖区。最后飞的是当天的，门覆盖区孔洞最大的奇波刷新未覆盖区域。」

  所以「门辖区孔洞」= 该门辖区（366m 圆内）里
       + 奇波刷新区（奇波刷新点 R80 半径并集，∩ 红线内可飞区）
       − 当天覆盖区（今日黄层，04:00 日切，与 embed_map.live_cells 同源）
     剩下的就是 GAIN（km²）。GAIN 越大 = 这个门起手最值钱。

★ 覆盖区日切（老板第 2 点「橙色和黄色的覆盖区记得每天 4 点刷新掉」）：
  本模块**不自己读盘时间戳做日切**，一律走 embed_map.live_cells() /
  gap_sweep.load_paint()（它们内部已按 04:00 日界过滤，跨日即空黄层，
  见 embed_map._game_day / _live_grid 与 gap_sweep.load_paint 注释）。
  这样「橙色有效覆盖区 / 黄色无效覆盖区」每天 04:00 自动清零，
  不会有昨天的旧黄层混进 GAIN 计算或绘图。

★ 坐标链（与 temp/step1.py、step_zone.py 同一套，已实测校准）：
  世界 (x,z) 米 --scale/offset--> 地图 lng/lat --×3.2768 等--> 8192 画布
      lng = scale * world_x + off_x
      lat = scale * world_z + off_y
      px  = lng * k            （k = size / 8192）
      py  = (8192 − lat) * k
  奇波点位真值：Cabbird plugins/RarityScan/assets/map-data.json，
      worldId 101 = fls，worldId 100 = xysg，members[].position = [x, y(高度), z]
  标定：marks/tp_truth.json → maps.<region>.coord_calibration（scale/offset/n/residual）

★ 栅格：512×512，1 格 = 16 画布单位 = 4.8828m，1 格 = 23.84 m²（与 ga p_sweep.unswept_cells 同粒度）。
  距离场 dt：每格到最近奇波刷新点的距离（米），R80 判据直接用 dt <= 80。
  红线内 insd：map_bound 官方红线距离场降采样 > 0。

★ 降级纪律：本模块任何一步失败（无 map-data.json / 无 numpy / 无红线场 / 标定缺失）
  一律返回 None 并给原因串，调用方（fly_sweep）退回 F287/F290 旧口径，绝不抛异常打断扫图。
"""
import json
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
MARKS = os.path.join(HERE, "marks")
NB = 512                      # 栅格边长（与黄层 live_cells 512×512 对齐）
CELL_CV = 8192.0 / NB         # 每格画布单位 = 16.0
M_PER_CV = 2500.0 / 8192.0    # 1 画布单位 = 0.30518m
CELL_M = CELL_CV * M_PER_CV   # 每格米数 ≈ 4.8828
CELL_M2 = CELL_M * CELL_M     # 每格面积 m² ≈ 23.84

# 奇波点位真值文件（可用环境变量覆盖，换机/换源时不必改代码）
MAP_JSON = os.environ.get("FLY_QIWO_MAP") or (
    r"C:\Users\MSN\Downloads\Cabbird-main\Cabbird-main\plugins"
    r"\RarityScan\assets\map-data.json")

# worldId → region
WORLD_ID = {101: "fls", 100: "xysg"}

_CACHE = {}                   # region -> dict(dt, insd, stamp, src)
_GRID_XY = {}                 # nb -> (cx, cy) 画布中心坐标网格


def _log(msg):
    print("[qiwo_zone] %s" % msg)


def _map_json_stamp():
    try:
        st = os.stat(MAP_JSON)
        return [int(st.st_mtime_ns), int(st.st_size)]
    except OSError:
        return None


def _calib(region):
    """从 tp_truth.json 取 (scale, off_x, off_y)；取不到返回 None。"""
    try:
        with open(os.path.join(MARKS, "tp_truth.json"), encoding="utf-8") as f:
            d = json.load(f)
        c = (d.get("maps") or {}).get(region, {}).get("coord_calibration") or {}
        return float(c["scale"]), float(c["offset"][0]), float(c["offset"][1])
    except Exception:
        return None


def _bound_field_name(region):
    try:
        import map_bound
        return getattr(map_bound, "field_for")(region)
    except Exception:
        return None


def _bound_inside(region):
    """红线内掩膜（512×512 bool）；拿不到返回 None。"""
    try:
        import numpy as np
        import map_bound
        mb = map_bound.MapBound(map_bound.field_for(region))
        dist = np.asarray(mb.dist)
        nb = dist.shape[0]
        st = max(1, int(round(nb / NB)))
        insd = dist[::st, ::st][:NB, :NB] > 0
        if insd.shape[0] != NB:
            pad = np.zeros((NB, NB), bool)
            pad[:insd.shape[0], :insd.shape[1]] = insd
            insd = pad
        return insd
    except Exception as e:
        _log("红线场不可用（%s）" % e)
        return None


def _points(region):
    """该区去重后的奇波刷新点（画布坐标，仅红线内）→ list[(px, py)]；失败返回 []。"""
    import numpy as np
    cal = _calib(region)
    if not cal:
        _log("%s 无标定（tp_truth.json coord_calibration）" % region)
        return []
    k, ox, oy = cal
    wid = None
    for w, r in WORLD_ID.items():
        if r == region:
            wid = w
            break
    if wid is None:
        return []
    try:
        with open(MAP_JSON, encoding="utf-8") as f:
            raw = json.load(f)
    except Exception as e:
        _log("map-data.json 读不到（%s）" % e)
        return []
    pts = []
    for g in raw:
        if g.get("worldId") != wid:
            continue
        for m in (g.get("members") or []):
            p = m.get("position")
            if not p:
                continue
            try:
                px = k * float(p[0]) + ox
                py = 8192.0 - (k * float(p[2]) + oy)
            except Exception:
                continue
            pts.append((px, py))
    # 5m 内去重（与 step1 同口径）
    uniq = []
    for q in pts:
        if not any((q[0] - u[0]) ** 2 + (q[1] - u[1]) ** 2 <= 25.0 for u in uniq):
            uniq.append(q)
    mb = _bound_inside(region)
    if mb is not None:
        keep = []
        for px, py in uniq:
            j, i = int(px / CELL_CV), int(py / CELL_CV)
            if 0 <= i < NB and 0 <= j < NB and bool(mb[i, j]):
                keep.append((px, py))
        uniq = keep
    return uniq


def ensure(region, force=False):
    """取该区刷新区距离场 → dict(dt=np.float32[NB,NB] 米, insd=bool[NB,NB], pts=int) 或 None。

    磁盘缓存 marks/qiwo_zone_<region>_512.npz；map-data.json / 标定一变就重建。
    """
    region = str(region)
    if not force:
        c = _CACHE.get(region)
        if c is not None:
            return c
    try:
        import numpy as np
    except Exception as e:
        _log("numpy 不可用（%s）→ 停机降级" % e)
        return None
    cal = _calib(region)
    stamp = [_map_json_stamp(), list(cal) if cal else None, NB]
    npz = os.path.join(MARKS, "qiwo_zone_%s_%d.npz" % (region, NB))
    if not force and cal:
        try:
            d = np.load(npz, allow_pickle=True)
            if json.loads(str(d["stamp"])) == stamp:
                out = dict(dt=d["dt"], insd=d["insd"], stamp=stamp, src="cache",
                           pts=int(d["pts"]) if "pts" in d else 0)
                _CACHE[region] = out
                return out
        except Exception:
            pass
    pts = _points(region)
    if not pts:
        _log("%s 奇波点位为空 → 停机降级" % region)
        return None
    insd = _bound_inside(region)
    if insd is None:
        return None
    dt = None
    try:
        import cv2
        seed = np.full((NB, NB), 255, np.uint8)
        for px, py in pts:
            j, i = int(px / CELL_CV), int(py / CELL_CV)
            if 0 <= i < NB and 0 <= j < NB:
                seed[i, j] = 0
        dt = (cv2.distanceTransform(seed, cv2.DIST_L2, 5) * CELL_M).astype(np.float32)
    except Exception as _e:
        _log("cv2 不可用（%s）→ 分块 numpy 兜底" % _e)
    if dt is None:
        # 无 cv2：按 32 行一条分块算，262k×625 次距离，一次性且只用于缓存生成
        px = np.array([p[0] for p in pts], np.float32)
        py = np.array([p[1] for p in pts], np.float32)
        dt = np.empty((NB, NB), np.float32)
        for i0 in range(0, NB, 32):
            yy = (np.arange(i0, min(i0 + 32, NB), dtype=np.float32)[:, None] * CELL_CV
                  + CELL_CV * 0.5)
            xx = (np.arange(NB, dtype=np.float32)[None, :] * CELL_CV + CELL_CV * 0.5)
            dd = np.full((yy.shape[0], NB), 1e9, np.float32)
            for a, b in zip(px, py):
                v = np.hypot(xx - a, yy - b)
                np.minimum(dd, v, out=dd)
            dt[i0:i0 + dd.shape[0], :] = dd * (CELL_CV * M_PER_CV)
    out = dict(dt=dt, insd=insd, pts=len(pts), stamp=stamp, src="built")
    _CACHE[region] = out
    try:
        np.savez_compressed(npz, dt=dt, insd=insd, pts=np.array(len(pts)),
                            stamp=np.array(json.dumps(stamp)))
    except Exception as e:
        _log("缓存落盘失败（%s）" % e)
    return out


def zone_mask(region, r_m=80.0):
    """奇波刷新区（R80 ∩ 红线内）→ bool[NB,NB]；不可用返回 None。"""
    e = ensure(region)
    if not e:
        return None
    return (e["dt"] <= float(r_m)) & e["insd"]


def _grid_xy(nb):
    """画布中心坐标网格 (cx, cy)，按尺寸缓存。"""
    key = int(nb)
    g = _GRID_XY.get(key)
    if g is None:
        import numpy as np
        xs = np.arange(key, dtype=np.float32) * CELL_CV + CELL_CV * 0.5
        g = (xs[None, :], xs[:, None])
        _GRID_XY[key] = g
    return g


def paint_today(region):
    """当天覆盖区（黄层）→ bool[NB,NB]；拿不到返回全 False（= 当天什么都没扫）。

    日切口径由 embed_map.live_cells() 负责（04:00）。
    """
    try:
        import numpy as np
        import embed_map as _em
        cv = _em.live_cells(region, reload=True)
        if cv is None:
            return np.zeros((NB, NB), bool)
        a = np.asarray(cv) > 0
        if a.shape[0] != NB:
            try:
                import cv2
                a = cv2.resize(a.astype(np.uint8), (NB, NB),
                               interpolation=cv2.INTER_NEAREST) > 0
            except Exception:
                out = np.zeros((NB, NB), bool)
                n = min(NB, a.shape[0])
                out[:n, :n] = a[:n, :n]
                a = out
        return a
    except Exception:
        try:
            import numpy as np
            return np.zeros((NB, NB), bool)
        except Exception:
            return None


def hood_gain(region, gates, painted=None, r_m=80.0, hood_cv=1200.0):
    """★ 核心：给每个候选门算「辖区 · 刷新区 · 当天未覆盖」收益。

    gates   : [(name, x, y), ...]  画布坐标（_tp_runxy 口径）
    painted : 当天黄层 bool[NB,NB]，None 则现取 paint_today()
    返回    : (dict {name: {...}}, 说明串)；不可用返回 (None, 原因)

    每项字段：
      gain   : 未覆盖刷新区面积 km²  ← 排序主键（越大越值钱）
      zone   : 辖区内刷新区面积 km²
      hood   : 辖区内可飞面积 km²
      cov    : 辖区内当天已覆盖面积 km²
      zone_pct / cov_pct : 百分比
      dens   : gain / hood（收益密度，同面积辖区的次键）
      x, y   : 门坐标
    """
    e = ensure(region)
    if not e:
        return None, "刷新区距离场不可用"
    try:
        import numpy as np
    except Exception:
        return None, "numpy 不可用"
    dt, insd = e["dt"], e["insd"]
    zone = (dt <= float(r_m)) & insd
    pt = paint_today(region) if painted is None else painted
    if pt is None:
        return None, "当天黄层不可用"
    pt = np.asarray(pt, bool)
    if pt.shape[0] != NB:
        try:
            import cv2
            pt = cv2.resize(pt.astype(np.uint8), (NB, NB),
                            interpolation=cv2.INTER_NEAREST) > 0
        except Exception:
            return None, "黄层尺寸不匹配（%s）" % (pt.shape,)
    cx, cy = _grid_xy(NB)
    rc2 = float(hood_cv) ** 2
    out = {}
    for g in (gates or []):
        try:
            nm, gx, gy = str(g[0]), float(g[1]), float(g[2])
        except Exception:
            continue
        m = ((cx - gx) ** 2 + (cy - gy) ** 2) <= rc2
        m &= insd
        nh = int(m.sum())
        if nh <= 0:
            continue
        z = m & zone
        zg = m & zone & ~pt
        hood_km2 = nh * CELL_M2 / 1e6
        zone_km2 = int(z.sum()) * CELL_M2 / 1e6
        gain_km2 = int(zg.sum()) * CELL_M2 / 1e6
        cov_km2 = int((m & pt).sum()) * CELL_M2 / 1e6
        out[nm] = dict(name=nm, x=gx, y=gy,
                       gain=gain_km2, zone=zone_km2, hood=hood_km2, cov=cov_km2,
                       zone_pct=(zone_km2 / hood_km2 * 100.0) if hood_km2 else 0.0,
                       cov_pct=(cov_km2 / hood_km2 * 100.0) if hood_km2 else 0.0,
                       dens=(gain_km2 / hood_km2) if hood_km2 else 0.0)
    if not out:
        return None, "没有一个候选落在可飞辖区内"
    return out, "栅格%d 点位%d 覆盖区=当天黄层(04:00日切) R=%.0fm 辖区=%.0f画布" % (
        NB, int(e.get("pts") or 0), float(r_m), float(hood_cv))


def hole_purity(region, cells, cell_cv=None, r_m=80.0):
    """★ F375：给每个"未扫大格"算它的奇波刷新区占比（0~1，按格内可飞像素归一）。

    cells   : [(wx, wy, ...), ...] 画布坐标（gap_sweep.unswept_cells 口径，8192 画布）
    cell_cv : 大格边长（画布单位）。注意 unswept_cells 的 cell_m 参数实际按
              画布单位使用（gap_sweep.CELL=16 世界单位/格，cell_m=256 → 大格 256 画布
              ≈78m），所以调用方要按 gap_sweep 真实边长传，别当米用。
    返回    : 同序 float 列表；不可用返回 None。

    用途：把「扫了也不出货」的空洞从派单池里剔掉，剩下的才是老板要的
    「门覆盖区孔洞最大的奇波刷新未覆盖区域」。
    """
    e = ensure(region)
    if not e:
        return None
    try:
        import numpy as np
    except Exception:
        return None
    zone = (e["dt"] <= float(r_m)) & e["insd"]
    insd = e["insd"]
    side = float(cell_cv or 256.0) / CELL_CV     # 大格 = 多少个 512 奇波格
    half = side * 0.5
    out = []
    for c in (cells or []):
        try:
            wx, wy = float(c[0]), float(c[1])
        except Exception:
            out.append(0.0)
            continue
        ix = wx / CELL_CV
        iy = wy / CELL_CV
        x0 = max(0, int(round(ix - half)))
        x1 = min(NB, int(round(ix + half)))
        y0 = max(0, int(round(iy - half)))
        y1 = min(NB, int(round(iy + half)))
        if x1 <= x0 or y1 <= y0:
            out.append(0.0)
            continue
        fly = insd[y0:y1, x0:x1]
        nf = int(fly.sum())
        if nf <= 0:
            out.append(0.0)
            continue
        out.append(float((zone[y0:y1, x0:x1] & fly).sum()) / float(nf))
    return out


def rank(gates, gains, skip=None, min_km2=0.0):
    """按 GAIN 降序排名 → [(name, gain, dens, cov_pct), ...]；无有效项返回 []。"""
    rows = []
    for nm, v in (gains or {}).items():
        if skip and str(nm) == str(skip):
            continue
        if float(v.get("gain") or 0.0) < float(min_km2):
            continue
        rows.append((str(nm), float(v.get("gain") or 0.0), float(v.get("dens") or 0.0),
                     float(v.get("cov_pct") or 0.0)))
    rows.sort(key=lambda a: (-a[1], -a[2]))
    return rows


def paint_day(region):
    """F375：当天覆盖区的「扫图日」与日界说明 —— 只给日志/自检看，不参与计算。

    老板 2026-12-22 原话：「橙色和黄色的覆盖区记得每天 4 点刷新掉」。
    橙（有效覆盖区）/ 黄（无效覆盖区）都来自同一份今日黄层，日界在 embed_map：
    DAY_CUT_HOUR=4，_game_day() 往前推 4 小时取日期，跨日即换空网格。
    这里把当前生效的扫图日打出来，方便对日志确认「现在吃到的是哪一天的覆盖区」。
    返回 (扫图日 'YYYY-MM-DD' 或 '', 黄层格数)。
    """
    day, cells = "", 0
    try:
        import numpy as np
        import embed_map as _em
        day = str(_em._game_day())
        cv = paint_today(region)
        if cv is not None:
            cells = int(np.asarray(cv).sum())
    except Exception:
        pass
    return day, cells


def zone_report(region, r_m=80.0):
    """自检/日志用：刷新区总览（不改任何状态）。"""
    e = ensure(region)
    if not e:
        return None
    import numpy as np
    insd, dt = e["insd"], e["dt"]
    pt = paint_today(region)
    zone = (dt <= float(r_m)) & insd
    fly = int(insd.sum()) * CELL_M2 / 1e6
    a = int(zone.sum()) * CELL_M2 / 1e6
    hit = int((zone & pt).sum()) * CELL_M2 / 1e6
    return dict(region=region, pts=int(e.get("pts") or 0),
                fly_km2=fly, zone_km2=a, opt=(a / fly * 100.0) if fly else 0.0,
                hit_km2=hit, left_km2=a - hit,
                left_pct=((a - hit) / a * 100.0) if a else 0.0,
                painted_km2=int((pt & insd).sum()) * CELL_M2 / 1e6,
                src=e.get("src"))


if __name__ == "__main__":
    import sys
    for _rg in (sys.argv[1:] or ["fls", "xysg"]):
        print("=" * 60)
        t0 = time.time()
        rp = zone_report(_rg)
        print(_rg, rp, "耗时 %.2fs" % (time.time() - t0))
        _d, _c = paint_day(_rg)
        print("   当天覆盖区（橙=有效/黄=无效 同一份黄层）：扫图日 %s，黄层格 %d"
              "（04:00 日切，跨日自动清空）" % (_d or "?", _c))
