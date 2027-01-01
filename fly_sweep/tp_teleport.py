# -*- coding: utf-8 -*-
"""M 地图传送：识别可传送点 -> 点击 -> 检测"传送"按钮 -> 传送 -> 传送后保高。

判据说明（2026-12-04 实测确认）：
  1) 地图上的可传送点图标与用户标注模板同形（templates/tp_*.png）
  2) 但同形图标也可能只是玩家标注/空白右键菜单，唯一可靠判据是
     点击后弹出的地点详情面板里是否有"传送"按钮
  3) 按钮位置固定在屏幕 (1218,876) 359x48 附近，文字不同即可区分
     -> 用整按钮模板粗定位 + 按钮内部像素差精判

传送后保高（2026-12-04 新增，BOSS 点专用）：
  用户实测"BOSS 点传送后会落下、免费触发战斗"。所以传送确认后立刻执行
  `safe_after_tp()`：抬头 + 连续强爬升 + 后退脱离战斗圈，再补一轮爬升；
  BOSS 点用强序列（4 轮爬升 + 后退 2.0s），星脉/简易节点用轻序列（2 轮 + 0.7s）。
  传送后的落点若落在任意 BOSS 点的 BOSS_ZONE_R(300m) 内，自动升级为强序列。

  ★ v47（老板 2026-12-08）：保高之前先做**坐骑检定** —— 没坐在能飞的坐骑上，
    就先「T 取消 → 走路 → 空格×3 召唤 → can_fly 复检」坐上飞行坐骑，再抬头爬升
    （见 pose_state.ensure_fly / F128）。不在飞行坐骑上时，保高的空格全打在地上，等于白做。

用法：
  tp_teleport.py selftest                 离线校验"传送"按钮判据（用已有截图）
  tp_teleport.py probe                    打开地图扫描候选，不点击
  tp_teleport.py go [--max N]             执行传送（最多尝试 N 个候选，默认 4）
  tp_teleport.py go --dry                 只点击不确认（采集弹窗截图）
  tp_teleport.py go --near=3464,5152      优先传送离该世界坐标最近的点（用历史落点缓存）
  tp_teleport.py go --boss                强制走 BOSS 点保高序列
"""
import os
import sys
import time
import math
import json
import numpy as np
import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fly_sweep as F
import tp_map
import mapsafe          # v48：跨区判定要用 sift/ensure_map/INL_OK

TMP = os.path.join(HERE, "temp")
TPL_DIR = os.path.join(HERE, "templates")
VK_M, VK_ESC = 0x4D, 0x1B
BTN_TPL = os.path.join(TPL_DIR, "btn_teleport.png")
BTN_SCORE = 0.70          # 粗定位阈值
BTN_DIFF = 12.0           # 按钮内部平均像素差阈值（实测：真传送 2~6，非传送 17~21）
TP_HIST = os.path.join(TMP, "tp_history.jsonl")   # 成功传送的 "地图点击位置 -> 世界坐标" 缓存


def imread(p):
    if not os.path.exists(p):
        return None
    return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)


def imwrite(p, img):
    cv2.imencode(os.path.splitext(p)[1], img)[1].tofile(p)


_btn = None


def btn_tpl():
    global _btn
    if _btn is None:
        t = imread(BTN_TPL)
        if t is None:
            return None
        _btn = cv2.cvtColor(t, cv2.COLOR_BGR2GRAY)
    return _btn


def find_teleport_btn(img):
    """返回 (score, diff, cx, cy)；找不到返回 None。"""
    g = btn_tpl()
    if g is None:
        return None
    s = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    res = cv2.matchTemplate(s, g, cv2.TM_CCOEFF_NORMED)
    res = np.array(res, dtype=np.float32)
    res[np.isnan(res)] = -1
    res[np.isinf(res)] = -1
    h, w = g.shape
    best = None
    for _ in range(3):
        _, mx, _, mloc = cv2.minMaxLoc(res)
        if mx < BTN_SCORE:
            break
        x, y = mloc
        roi = s[y:y + h, x:x + w]
        diff = float(np.abs(roi.astype(np.int16) - g.astype(np.int16)).mean())
        cand = (float(mx), diff, x + w // 2, y + h // 2)
        if best is None or diff < best[1]:
            best = cand
        res[max(0, y - h // 2):y + h // 2, max(0, x - w // 2):x + w // 2] = -1
    return best


def is_teleport(img):
    r = find_teleport_btn(img)
    if r is None:
        return None
    return r if r[1] <= BTN_DIFF else None


def selftest():
    for fn in ["tp_popup_0.jpg", "tp_popup_1.jpg", "tp_popup_2.jpg"]:
        img = imread(os.path.join(TMP, fn))
        if img is None:
            print(fn, "missing")
            continue
        r = find_teleport_btn(img)
        verdict = "传送按钮" if (r and r[1] <= BTN_DIFF) else "非传送面板"
        if r:
            print("%-16s score=%.3f diff=%.1f center=(%d,%d) -> %s" % (fn, r[0], r[1], r[2], r[3], verdict))
        else:
            print("%-16s 未命中按钮模板 -> %s" % (fn, verdict))


# ==================== 历史落点缓存 ====================
def load_hist():
    out = []
    if os.path.exists(TP_HIST):
        for line in open(TP_HIST, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except Exception:
                pass
    return out


def save_hist(rec):
    os.makedirs(TMP, exist_ok=True)
    with open(TP_HIST, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def hist_near(x, y, keep=3):
    """历史里离 (x,y) 最近的若干次成功传送（用它们的屏幕点击位置复用）。"""
    h = [r for r in load_hist() if r.get("world")]
    h.sort(key=lambda r: math.hypot(r["world"][0] - x, r["world"][1] - y))
    return h[:keep]


# ==================== 扫图覆盖（选点用） ====================
# ★ 老板 2026-12-06："离玩家最远/最靠内陆"不妥 —— 那样每次都要跨图传送，
#   白白浪费一次传送时间，还会打断正在跑的扫图命令。新口径：
#     优先挑"落在未扫完区块"的传送点，其次挑离玩家最近的；
#     若覆盖检索不可用（成本高/无记录），直接退化为"最近的"。
#   实测覆盖数据就在本地 records/sweep_<REC_KEY>.json（几十 KB），一次 json.load
#   就能拿到全部已扫格，成本远低于开图本身，不需要调 APbetterMap 接口。
def load_cover():
    """读取扫图覆盖网格。返回 (cells, grid)；不可用时 (None, None)。"""
    try:
        import sweep_log as SL
    except Exception:
        return None, None
    key = getattr(F, "REC_KEY", "default")
    try:
        grid = float(getattr(F, "SWEEP_GRID", SL.GRID))
        rec = SL.Recorder(key, grid)
        if not rec.cells:
            return None, None
        return rec.cells, rec.grid
    except Exception:
        return None, None


def cell_done(cells, grid, wx, wy, ring=1):
    """(wx,wy) 所在格 + 外扩 ring 圈里已扫的格数 → (已扫, 总格数)。"""
    gx = int(math.floor(wx / grid))
    gy = int(math.floor(wy / grid))
    done = tot = 0
    for dx in range(-ring, ring + 1):
        for dy in range(-ring, ring + 1):
            tot += 1
            if "%d,%d" % (gx + dx, gy + dy) in cells:
                done += 1
    return done, tot


def screen_world_map(pm=None, tol=12.0, consistent=80.0, pm_tol=8.0):
    """历史缓存里的 屏幕点击坐标 -> 传送落点世界坐标，只保留可采信条目。

    ★ 实测（2026-12-06）：同一个传送节点在不同次开图时落在不同屏幕位置
      （例如世界(5754,4362) 先后出现在屏(862,413)/(1040,803)/(711,367)），
      M 图视口/缩放每次并不完全一样，屏幕坐标不能随便对世界坐标。
    采信规则（两条，任一成立）：
      ① 视口指纹一致：本次"玩家标记屏幕位置"与历史记录里的 pm 相差 ≤ pm_tol，
         说明两次视口平移+缩放相同 → 同一屏幕点必然是同一世界点；
      ② 交叉验证：同一屏幕位置附近有 ≥2 条历史记录，且它们的世界坐标互相一致。
    都不成立就丢弃 —— 宁可退回"按最近挑点"，也不用错映射去误判区块。
    """
    raw = []
    for r in load_hist():
        w = r.get("world")
        if not w or r.get("sx") is None or r.get("sy") is None:
            continue
        try:
            rp = r.get("pm")
            rp = (float(rp[0]), float(rp[1])) if rp else None
            raw.append((float(r["sx"]), float(r["sy"]), float(w[0]), float(w[1]), rp))
        except Exception:
            pass
    if pm is not None:
        same = [(sx, sy, wx, wy) for (sx, sy, wx, wy, rp) in raw
                if rp is not None and math.hypot(rp[0] - pm[0], rp[1] - pm[1]) <= pm_tol]
        if same:
            return same
    out = []
    for sx, sy, wx, wy, _rp in raw:
        near_ws = [(a, b) for (ox, oy, a, b, _r) in raw
                   if math.hypot(ox - sx, oy - sy) <= tol]
        if len(near_ws) < 2:
            continue          # 只有一次记录，交叉验证不了，不采信
        ok = True
        for i in range(len(near_ws)):
            for j in range(i + 1, len(near_ws)):
                if math.hypot(near_ws[i][0] - near_ws[j][0],
                              near_ws[i][1] - near_ws[j][1]) > consistent:
                    ok = False
                    break
            if not ok:
                break
        if ok:
            out.append((sx, sy, wx, wy))
    return out


def world_at(smap, x, y, tol=12.0):
    """把本次扫描到的传送点屏幕坐标对到可信世界坐标；对不上返回 None。"""
    best = None
    for sx, sy, wx, wy in smap:
        d = math.hypot(sx - x, sy - y)
        if d <= tol and (best is None or d < best[0]):
            best = (d, wx, wy)
    return (best[1], best[2]) if best else None


# ==================== 传送后保高 ====================
def safe_after_tp(hwnd, force_boss=False, node_name="", ensure_mount=True, mount_try=3):
    """传送落地后立刻保高，绝不让角色落进 BOSS 圈触发免费战斗。
    返回落点 Pos（可能为 None）。

    ★ v47（老板 2026-12-08 01:2x）：落地先做**坐骑检定** —— 没坐在能飞的坐骑上，
      就先按「T 取消 → 走路 → 空格×3 召唤 → can_fly 复检」坐上飞行坐骑（pose_state.ensure_fly），
      确认能飞再保高。否则保高那几轮空格全打在地上，人根本没升空，白等一轮。
      检定失败不阻断保高，只如实写日志（不让整条传送流程因为坐骑判定挂掉）。
    """
    p = F.Pilot(hwnd, None)
    p.focus()
    cur = F.read_pos(2.0)
    # ★ v47 传送后检定：不是飞行坐骑就先坐上飞行
    if ensure_mount:
        try:
            import pose_state as PSA
            m = PSA.ensure_fly(max_try=mount_try, log=F.log)
            F.log("  传送后坐骑检定：ok=%s（%d 轮）→ %s" % (
                m.get("ok"), m.get("tries", 0),
                "已坐上能飞的坐骑" if m.get("ok") else "没坐上飞行坐骑，保高可能无效"))
        except Exception as e:
            F.log("  传送后坐骑检定异常（不阻断保高）：%s" % e)
    is_boss = force_boss
    nb, bd = (None, 1e9)
    if cur is not None:
        nb, bd = F.nearest_tp_node(cur, kinds=["boss"])
        if nb is not None and bd <= F.BOSS_ZONE_R:
            is_boss = True
    rounds = F.TP_CLIMB_ROUNDS if is_boss else F.TP_CLIMB_ROUNDS_NORMAL
    back = F.TP_BACK_SEC if is_boss else F.TP_BACK_SEC_NORMAL
    if nb is not None and bd <= F.BOSS_ZONE_R:
        F.log("  落点 %r 距 BOSS 点「%s」%.0fm → 判定为 BOSS 点落地" % (cur, nb["name"], bd))
    F.log("  传送后保高：抬头 + 爬升 %d 轮 + 后退 %.1fs%s" % (
        rounds, back, "（BOSS 点强序列）" if is_boss else ""))
    p.press_lift(rounds=rounds)
    if back > 0:
        try:
            F.key_down(F.VK["S"])
            time.sleep(back)
            F.key_up(F.VK["S"])
        finally:
            F.release_all()
    p.press_lift(rounds=2 if is_boss else 1)
    after = F.read_pos(2.0)
    if after is not None:
        F.log("  保高完成，当前位置 %r" % (after,))
    return after


def _ensure_closed(hwnd, tries=3):
    """确保 M 大地图处于关闭、小地图可定位状态。

    传送/点击后地图常残留打开，若此时继续飞行，输入全打在地图上（表现为停滞、
    定位丢失、脱困空转），必须先关图再动作。
    """
    for i in range(tries):
        if F.read_pos(timeout=1.5) is not None:
            return True
        F.log("  小地图不可见，第%d次强制关图" % (i + 1))
        tp_map.close_map(hwnd)
        time.sleep(1.2)
    ok = F.read_pos(timeout=2.0) is not None
    if not ok:
        F.log("  !! 关图后仍无定位，小地图不可用")
    return ok


# ================= v48（2026-12-12）：跨区前置 =================
# 老板报「fls 跨区走不通」的根因（本节即修复锚点）：
#   do_teleport(zone=...) 的 zone 只被传给 teleport_by_name 去查真值名册，
#   从头到尾**没有任何跨区动作**。人在 xysg 地图上传 fls →
#   ① 名册里 fls 的节点名在 xysg 图上找不到 → 名册链路必然全部失败；
#   ② 退回模板扫描，扫到的是 xysg 自己的传送点 → 落到 xysg 内部某点；
#   ③ 日志表现为「该点不是传送点（无传送按钮）」「本轮未完成传送」，看起来是传送坏了，
#      实际是**根本没换过图**。
#   项目里早就有正规跨区通道 homegate.switch_zone（家园 → 世界总览 → 点城邦 → 回 3D，
#   F113 落地，homegate.py:442），但它只在 homegate 自己的 CLI 里被调过一次，
#   全项目没有任何业务链路接入 —— 这就是缺口。
ZONE_CANDIDATES = ("fls", "xysg")     # 已落底图的城邦；判区只在这几个里双向比


def _map_zone(tag="tpz"):
    """双向配准判「当前这张大地图属于哪个区域」，返回 (zone, inliers)。

    只认「缩放合法」的解（mapsafe.sift 已把退化解的内点归零），
    逐个区域各跑一次配准，取内点最高者。全都过低时返回 (None, 0) = 判不出。

    F328（2026-12-18）：实现已上收到 mapsafe.probe_zone()，与 ensure_map 共用**同一份**，
    本函数只保留原调用名与「[跨区]」日志前缀，不再单独维护第二套判区逻辑。
    """
    z, bi = mapsafe.probe_zone(None, tag=tag, zones=ZONE_CANDIDATES,
                               log=lambda s: F.log(s.replace("[底图反查]", "[跨区]")))
    return z, bi


def _ensure_zone(zone, hwnd=None):
    """确认大地图真在 zone；不在就调 homegate.switch_zone 切过去。

    判据口径（关键，别改成单边判定）：
      · 对目标 zone 配得过门禁            → 已在该区，直接放行，不再折腾；
      · 对目标配不过、但对**别的区**配得上 → 真在别的区，切；
      · 两个区都配不上                     → 判不出（可能只是缩放档/画面没稳），
                                             不盲切 —— 切错区把用户本来正确的区域
                                             换走的代价，远大于多跑一次传送。
    返回 (ok, how)，how ∈ {same, switched, unknown, fail}。
    """
    if hwnd is None:
        hwnd = F.find_hwnd()
    # ① 判区需要大地图在场：ensure_map 会按 M 开图、等稳定、再配准（F211 的限频与
    #    "先判图再按键"逻辑都在里面，不自己重复实现）。
    near_ok = False
    try:
        near_ok, _z = mapsafe.ensure_map(zone, tag="tpz_pre", verbose=True)
    except Exception as e:
        F.log("   [跨区] ensure_map(%s) 异常：%s" % (zone, e))
    if near_ok:
        F.log("   [跨区] 大地图对 %s 配准通过 → 无需切区" % zone)
        # ★ F329（2026-12-18 老板）：配准通过 = 硬证据，立刻锁存，下游不必再各判一遍。
        try:
            import zone_lock as _ZL
            _ZL.set(zone, src="ensure_map", why="_ensure_zone 配准通过")
            F.log("   [跨区] 锁存 ← %s（%s）" % (zone, _ZL.describe()))
        except Exception as e:
            F.log("   [跨区] 锁存写入异常（不影响判定）：%s" % e)
        _tidy(hwnd, known_open=True)
        return True, "same"
    # ② 目标区配不上，看看是不是待在别的区。
    #    注意：sift 必须对着「开着的地图」跑，3D 画面配上来毫无意义，所以先确认图开着。
    try:
        if tp_map.map_open_now(hwnd) is not True:
            F.log("   [跨区] 判区前补开会图（当前不在图上）")
            tp_map.open_map(hwnd, wait=2.2)
    except Exception as e:
        F.log("   [跨区] 补开图异常：%s" % e)
    cur, inl = _map_zone("tpz_live")
    if cur is None:
        F.log("   [跨区] 两区配准都不过门禁（最高 inliers=%d < %d）→ 判不出，不盲切"
              % (inl, mapsafe.INL_OK))
        _tidy(hwnd)
        # ★ F347（2026-12-20）：判不出**不再当放行**。
        #   旧实现 return True,"unknown"，调用方 do_teleport 于是当成"区域没问题"继续
        #   往下走，下一次判区又判不出，再返回 True …… 现场实证（12-20 08:28~08:30）
        #   就是这个 20 秒一轮的闭环：每个循环里 _tidy→close_map 的复核在 3D 野外
        #   假阳性，白扫 20 秒，主循环一步也出不去。老板看到的就是"点开始后人定住"。
        #   判不出就该如实返回失败，让上层记录"传送中止"，绝不伪装成已在目标区。
        # ★ F351-D3（2026-12-20）：判不出区时把**软锁**作废（zone_lock.invalidate_soft），
        #   免得上一轮 sift / ensure_map 之类弱证据留下的锁继续把搜索锁在一张图上，
        #   让后面每一轮都在错底图上重演同一个"配不过"。硬锁（点中城邦号的门 / 世界地图切换）不动。
        try:
            import zone_lock as _ZLd3
            if _ZLd3.invalidate_soft("ensure_unknown"):
                F.log("   [跨区] 判不出 → 已清软锁（硬锁保留）：%s" % _ZLd3.describe())
        except Exception as e:
            F.log("   [跨区] 清软锁失败（不影响返回）：%s" % e)
        return False, "unknown"
    if cur == zone:
        F.log("   [跨区] 判定已在 %s（inliers=%d），不再切" % (cur, inl))
        # ★ F340（2026-12-19 老板「76% 达标触发传送一直失败」）：已在目标区 → 撤掉
        #   mapsafe 的「区域不符熔断」，否则后面每一个 tp_goto/ensure_map 一进门就被
        #   熔断挡回（日志：区域不符熔断：目标 fls，画面实为 xysg → 不再按 M，交上层切区），
        #   名册点名传送 4/4 全灭。
        try:
            mapsafe.clear_zone_mismatch()
        except Exception:
            pass
        try:
            import zone_lock as _ZL
            _ZL.set(zone, src="sift", inl=inl, why="_ensure_zone 逐区反查命中")
            F.log("   [跨区] 锁存 ← %s（%s）" % (zone, _ZL.describe()))
        except Exception as e:
            F.log("   [跨区] 锁存写入异常（不影响判定）：%s" % e)
        _tidy(hwnd, known_open=True)
        return True, "same"
    F.log("   [跨区] 实测人在 %s（inliers=%d），目标 %s → 走家园通道切区" % (cur, inl, zone))
    # ③ 不再在这里预关地图（v48 实测教训）：close_map() 的 map_open_now 会做多尺度模板
    #    扫描，在大地图上判不出时反复重试，2026-12-12 实测白花 43 秒（10:25:36→10:26:19
    #    连打 5 条「模板扫描」）。而 switch_zone/to_zone 本身能从区域图状态正确处理
    #    （ZONE_MISMATCH → 点「世界地图」按钮回上层），实测就是这么切成功的。
    #    交给它更省时，也少一次"把图按关又被重新打开"的抖动。
    try:
        import homegate
    except Exception as e:
        F.log("   [跨区] 无法导入 homegate：%s" % e)
        return False, "fail"
    # ③-b v49：不再用 switch_zone，改用 to_zone 并且**保持区域图打开**。
    #
    # 2026-12-12 实测把这条路走死了：switch_zone 内部 to_zone 之后会 leave_map() 把区域图
    # 关掉、回到 3D，但角色**并没有被传送**到目标城邦 —— 关图只是退出地图 UI，人物还站在
    # 原城邦。铁证（diagnose temp/diag_fls_base.py）：
    #   [进图] 已确认 fls inl=532 s=1.4827   ← 确实看到了 fls 区域图
    #   [切换] 已到 fls 并回到 3D 场景 31.6s
    #   紧接着按 M 开图：vs fls inl=0，vs xysg inl=327~331 s=1.27686（三帧一致）
    #   截图人工核对：M 图显示「新芽山谷 / 狼行野径」，还是 xysg 地形。
    # 结论：M 键的「冒险地图」只画新芽山谷（xysg），fls 的地图只存在于**区域图**里。
    # 所以跨区的正确姿势是：进目标区区域图 → 在这张区域图上点名点一个传送门 → 人被送过去；
    # 而不是开关一遍地图就当切好了。
    #
    # to_zone 已经自带 ZONE_MISMATCH→点「世界地图」→世界总览→点城邦横额→进图 的全链路，
    # 且进图后连续两次双判据复核（本函数判区已先确认人确实不在 zone，不重复判）。
    try:
        ok, info = homegate.to_zone(zone, tag="tpz_sw", verbose=True)
    except KeyboardInterrupt:
        raise
    except Exception as e:
        F.log("   [跨区] to_zone 异常：%s" % e)
        return False, "fail"
    if not ok:
        F.log("   [跨区] to_zone 失败：%s" % info)
        return False, "fail"
    F.log("   [跨区] 已进 %s 区域图并保持打开：%s" % (zone, info))
    # ★ F340（2026-12-19 老板）：切区**已经成功**（to_zone 内部两次双判据复核过），
    #   必须立刻撤掉「区域不符熔断」。这是 76% 达标后传送 4/4 全失败的直接病灶：
    #   13:36:29 底图反查把画面判成 xysg → 熔断写进 mapsafe._ZONE_MISMATCH；
    #   13:36:54 homegate 已确认进 fls 区域图（inl=543）并写好 zone_lock；
    #   但熔断状态是**进程级全局**，没人清 → 13:37:01 起每个名册点的 ensure_map 进门
    #   就打「区域不符熔断：目标 fls，画面实为 xysg → 不再按 M」，连按 M 的机会都没有，
    #   4 个传送点全部失败，退回模板扫描白等 4 分钟。
    try:
        mapsafe.clear_zone_mismatch()
        F.log("   [跨区] 区域不符熔断已撤（切区成功，重新允许按 M 开图）")
    except Exception as _e:
        F.log("   [跨区] 熔断清除异常（不影响本次传送）：%s" % _e)
    # ④ 复验：区域图现在是**开着**的，直接对目标底图配准即可，不要再开关图。
    #    这里也**不能**用 mapsafe.ensure_map：它的 F211 判图逻辑在刚进图/刚关图的瞬间会
    #    把 bigmap_open() 误判成"图还开着"，于是拒绝按 M，拿 3D 画面去匹配底图 →
    #    inliers 恒 0 → 把一次**已经成功的进图**判成失败。
    #    2026-12-12 实测证据：switch_zone 日志已 [进图] 已确认 fls inl=534、[切换] 已到
    #    fls 并回到 3D 场景 24.7s，紧接着 ensure_map 三次 inliers=0。
    try:
        inl, _z, _p = mapsafe.sift(zone, "tpz_re")
    except Exception as e:
        F.log("   [跨区] 进图后复验异常：%s" % e)
        inl = None
    if inl is None:
        F.log("   [跨区] 进图后复验判不出，继续交下游门禁复核（图保持打开）")
        return True, "switched_zoneview"
    if inl >= mapsafe.INL_OK:
        F.log("   [跨区] 区域图复验通过（inliers=%d ≥ %d），图保持打开交给点名传送"
              % (inl, mapsafe.INL_OK))
        return True, "switched_zoneview"
    # 配准不过也不能判死：进图后游戏可能还在加载/缩放档不同，下游 tp_goto 有自己的
    # zoom 对齐与图标锚定门禁，点错不落地的风险已被覆盖。
    F.log("   [跨区] 区域图复验未过（inliers=%d < %d），不等于进图失败，继续交下游门禁"
          % (inl, mapsafe.INL_OK))
    return True, "switched_zoneview"


def _verify_zone_map(zone, hwnd, tries=2):
    """切区后复验：把大地图打开，再对目标底图配准。

    返回 True=配准通过 / False=开着图仍配不上 / None=判不出。
    刻意绕开 mapsafe.ensure_map（原因见 _ensure_zone ④ 的注释）。
    """
    for i in range(tries):
        try:
            if tp_map.map_open_now(hwnd) is not True:
                F.log("   [跨区] 复验：补开会图（第%d次）" % (i + 1))
                tp_map.open_map(hwnd, wait=2.4)
            else:
                time.sleep(0.9)
        except Exception as e:
            F.log("   [跨区] 复验开图异常：%s" % e)
            return None
        try:
            inl, _z, _p = mapsafe.sift(zone, "tpz_re_%d" % i)
        except Exception as e:
            F.log("   [跨区] 复验配准异常：%s" % e)
            return None
        F.log("   [跨区] 复验 vs %s → inliers=%d" % (zone, inl))
        if inl >= mapsafe.INL_OK:
            return True
    return False


def _tidy(hwnd, known_open=False):
    """判区结束时把大地图关回去，回到 3D 场景。

    为什么必须做：tp_map.open_map() 是「无脑按一次 M」，它假设调用前图是关的。
    M 是开关，本函数判区时开过图，若就这么返回，do_teleport 接着 open_map
    会**把刚开好的图按关**、截到 3D 画面 —— 这正是 12-07~12-10 成串
    「开图失败」的老病（F211）换了个入口复发。close_map 自带 verify（已关就不按），
    所以这里可以无脑调用。
    ★ F347（2026-12-20）：不再静默吞返回值。
      旧版 `except` 吞异常、且不看 close_map 的 False 回执 → 图没关掉也不留痕迹，
      上面判区/传送继续按键，全部打在地图上，表现就是"人物不动、F10 像没反应"。
      现在失败必留一行日志（含原因），排查有据。
    ★ F359（2026-12-21）：`known_open=True` 透传给 close_map，跳过那段"图到底开没开"的
      重复前置复核（实测 14 秒且返回 None，最后一次 M 都没按）。仅当调用方有配准/反查
      硬证据时传 True。
    """
    try:
        ok = tp_map.close_map(hwnd, known_open=bool(known_open))
        if not ok:
            F.log("   [跨区] 收尾关图未确认（close_map=False）→ 图可能仍开着，后续按键前需复核")
        return ok
    except Exception as e:
        F.log("   [跨区] 收尾关图异常：%s" % e)
        return False


# ================= v19：按真值名册直传（老板 2026-12-06）=================
# 为什么加：模板扫描只能认出"和图片同形"的少数图标，"护林员之家·简易节点"这类
#   普通点根本没有模板 → 候选里永远没有它，脱困就只能在 boss 点之间空转。
#   真值名册 marks/tp_truth.json 里有 fls 图全部 12 个可传送普通点 + 4 个可传送 BOSS，
#   按名字走 tp_goto（坐标投影 + 图标锚定 + 传送按钮复核）比模板扫描可靠。
TRUTH = os.path.join(HERE, "marks", "tp_truth.json")
# ★ F241（2026-12-11）更正：旧注释「templates/boss_e 是金色强敌图标，面板无传送按钮」是**错的**。
#   取证（SIFT 反推 + 色相统计）：boss_e 实为「沐风小径·简易节点」的普通传送点图标（绿色 node 款），
#   面板上有「传送」按钮。当年把它当金色强敌排除，等于白扔掉一个正常普通点，同时也是
#   tp_goto 把远处节点误锚成 BOSS 的源头（首测 run_tourA_xysg_1518.log L66 的 far:boss_e 473px）。
#   F241 起模板池已按语义净化：boss_* 只剩真 BOSS，node_* 归普通点；真正的金色强敌
#   （expandId>=9000，面板只有「追踪」不可传送）根本没有模板，靠名字排除已无必要。
#   常量名保留给旧调用点与台账锚点（FEATURES F51）。
GOLD_BOSS_TPL = ()        # 净化后不再需要按模板名排除；留空即"无排除项"


def truth_points(zone="fls"):
    """取真值名册里的可传送点：返回 (普通点列表, BOSS 点列表)，元素 (name, lng, lat, id)。"""
    try:
        with open(TRUTH, encoding="utf-8") as f:
            d = json.load(f)
    except Exception as e:
        F.log("  名册读取失败：%s" % e)
        return [], []
    m = (d.get("maps") or {}).get(zone) or {}
    norm, boss = [], []
    # ★ 坐标域换算（别搞错，否则"最近的普通点"会算成一千米外的点）：
    #   名册 lng/lat 是 M 图经纬度；AP 的 read_pos() 世界坐标与之的对应关系是
    #   x = lng、y = 8192 - lat（见 coord_calibration 的 px/py 公式：
    #   px = lng*k，py = (8192-lat)*k）。所以这里统一换成 AP 坐标域再比距离。
    def _ap(t):
        # ★ F329（2026-12-18 老板）：第 4 位带上门 ID —— 门 ID 前缀号就是城邦号
        #   （worldmap_101=fls / worldmap_100=xysg），点中它就能反推"我在哪张图"。
        return (t["name"], float(t["lng"]), 8192.0 - float(t["lat"]), t.get("id"))
    for t in m.get("teleports") or []:
        # ★ F406（2026-12-26 老板）：panel_btn="none" 的门（弗利斯城·星脉节点：点开是活动面板、
        #   右下无传送按钮）照样进门账与覆盖统计，但**不进点击传送名册**，免得白点一次空转。
        if t.get("name") and t.get("lng") is not None and t.get("lat") is not None \
                and (t.get("panel_btn") or "传送") == "传送":
            norm.append(_ap(t))
    for t in m.get("boss_teleports") or []:
        # ★ F244（2026-12-11）：BOSS 准入现在看名册的两个真值字段，不再靠模板猜：
        #   panel_btn = 该 BOSS 详情面板上的按钮文案（"传送" = 可传送；金色强敌只有"追踪"）；
        #   status    = 该点的核验状态（"ok" = 已人核；其它值一律不纳入，宁缺勿错）。
        if t.get("name") and t.get("lng") is not None and t.get("lat") is not None \
                and (t.get("panel_btn") or "传送") == "传送" \
                and (t.get("status") or "ok") == "ok":
            boss.append(_ap(t))
    return norm, boss


def _by_dist(pts, near):
    if near is None:
        return list(pts)
    try:
        x0, y0 = float(near[0]), float(near[1])
    except Exception:
        return list(pts)
    return sorted(pts, key=lambda t: math.hypot(t[1] - x0, t[2] - y0))


def teleport_by_name(near=None, zone="fls", tries=2, budget=3, boss_last=True,
                     prefer=None):
    """v19：最近的普通传送点优先 → 全失败才 BOSS 兜底。

    ★ F244（2026-12-11）：BOSS 兜底走的是「面板点名通道」——
      tp_truth.boss_teleports 里 panel_btn=="传送" 且 status=="ok" 的 BOSS 才有资格进 order，
      由 tp_goto.goto 按名册坐标投影 + bring_in_view 把该 BOSS 面板点拖进视野后点名点它，
      图标模板只作兜底定位（不再作为"是不是 BOSS"的判据）。
      旧注释「金色强敌永不参与」已过时：金色强敌（expandId>=9000、面板只有「追踪」）
      本来就被 panel_btn 字段挡在名册外，不需要再按模板名硬排除。

    返回 True 表示已传送并拿到新落点。
    """
    try:
        import tp_goto
    except Exception as e:
        F.log("  名册直传不可用（tp_goto 导入失败：%s）→ 退回模板扫描" % e)
        return False
    norm, boss = truth_points(zone)
    if not norm and not boss:
        F.log("  名册里没有「%s」图的可传送点 → 退回模板扫描" % zone)
        return False
    order = [("普通", t) for t in _by_dist(norm, near)]
    if boss_last:
        order += [("BOSS兜底", t) for t in _by_dist(boss, near)]
    # ★ F350-B（2026-12-20 老板）：脱困选门加权。上层算出「离未扫空洞最近、且不是当前所站」
    #   的那个门（fly_sweep._escape_prefer，三闸全过才给），这里只把它顶到普通点第一位：
    #   其余顺序、BOSS 兜底、budget 一个都不动 —— 优先门失败照旧按由近到远继续试。
    _pf = str(prefer or "").strip()
    if _pf:
        _hit = [t for k, t in order if k == "普通" and str(t[0]) == _pf]
        if _hit:
            order = [("普通", _hit[0])] + [(k, t) for (k, t) in order
                                           if not (k == "普通" and str(t[0]) == _pf)]
            F.log("  F350-B 脱困选门：空洞优先门「%s」顶到第一位（失败仍按由近到远兜底）" % _pf)
        else:
            F.log("  F350-B 脱困选门：prefer「%s」不在名册普通点里 → 忽略，按原顺序" % _pf)
    if near is not None:
        F.log("  名册直传：普通点 %d / BOSS 兜底 %d，按离 (%.0f,%.0f) 由近到远，最多试 %d 个"
              % (len(norm), len(boss), near[0], near[1], budget))
    else:
        F.log("  名册直传：普通点 %d / BOSS 兜底 %d（无当前坐标，按名册顺序），最多试 %d 个"
              % (len(norm), len(boss), budget))
    n = 0
    for kind, t in order:
        n += 1
        if n > budget:
            break
        dd = ""
        if near is not None:
            dd = " 距当前 %.0fm" % math.hypot(t[1] - near[0], t[2] - near[1])
        F.log("  [名册 %d/%d] %s点「%s」%s" % (n, min(budget, len(order)), kind, t[0], dd))
        try:
            pos = tp_goto.goto(zone, t[0], tries=tries, tag="tpname_%d" % n, log=F.log)
        except Exception as e:
            F.log("  名册直传「%s」异常：%s" % (t[0], e))
            pos = None
        if pos is None:
            F.log("  「%s」传送失败 → 换下一个" % t[0])
            continue
        moved = 0.0
        if near is not None:
            try:
                moved = math.hypot(pos.x - float(near[0]), pos.y - float(near[1]))
            except Exception:
                moved = 0.0
        # ★ F329（2026-12-18 老板）：点中这个门 = 一次城邦级二次确认，落地即锁存。
        #   老板口径：「每个传送门都有 ID，同时有中文名确认，所以每次点传送门、和 BOSS 点
        #   也能直接二次确认在哪里」。门 ID 形如 worldmap_101.json:400289，前缀号就是城邦号
        #   （101=fls / 100=xysg，与 tp_truth 的 map_id tc-101000 同源），所以这里拿
        #   「ID + 中文名」互相印证后写 temp/zone_lock.json，后续任何环节不必再猜。
        try:
            import zone_lock as _ZL
            _gc = _ZL.gate_confirm(zone, t[0], tag="tpname_%d" % n)
            if _gc.get("ok"):
                F.log("  ✔ 门级二次确认（%s %s）：%s"
                      % (_gc.get("gate_id"), t[0], _gc.get("why")))
            else:
                F.log("  ⚠ 门级二次确认未成：%s" % _gc.get("why"))
            # 门账本（marks/hg_pos.json）：落到这个门就等于站在它的 world 坐标上。
            # 旧版只有 teleport_node / reloc 会写，名册直传这条路一直没写 —— 12-18 06:00
            # 那轮里账本明明写着 zone=fls，UI 却完全没读，就是因为名册链没留痕。
            _rec = _ZL.gate_of(zone, t[0]) or {}
            _w = _rec.get("world")
            if _w and len(_w) >= 2:
                import homegate as _HG
                _HG.save_pos(zone, t[0], _w, src="gate")
                F.log("  ✔ 门账本已记：%s / %s world=(%.1f, %.1f)"
                      % (zone, t[0], float(_w[0]), float(_w[1])))
        except Exception as e:
            F.log("  门级二次确认/账本异常（不影响已完成的传送）：%s" % e)
        if getattr(pos, "sent", False):
            # ★ 2026-12-08：点到传送按钮即成功，坐标没恢复不算失败，绝不换点重传。
            F.log("  ✔ 已点传送按钮「%s」（落地坐标待恢复，不再换点）" % t[0])
        else:
            F.log("  ✔ 已传送到「%s」，落点 %r（位移 %.0fm）" % (t[0], pos, moved))
        try:
            safe_after_tp(F.find_hwnd(), force_boss=(kind != "普通"), node_name=t[0])
        except Exception as e:
            F.log("  传送后保高异常（不影响已完成的传送）：%s" % e)
        return True
    F.log("  名册直传全部失败 → 退回模板扫描")
    return False


def _landed_zone_recheck(zone=None, max_age=25.0, since=None, wait=3.0):
    """F351-D4：传送落地后，用 live_pos.map_name 做一次落地复核，判出城邦就按硬证据重锁。

    ★ 老板 2026-12-20「fls 锁存要能解锁」：锁存的**写入**早就够硬（门 ID + 中文名），
      缺的是「人已经换图了」这件事的确认时机。传送落地后的 1~2 秒里 live_pos.map_name
      就是游戏自己报的城镇名（弗利斯城邦 / 新芽山谷），比任何底图配准都硬：
        · 判得出 → zone_lock.set(..., src="map_name")，rank=4，把旧图硬锁直接顶掉；
        · 判不出 → **一个字都不动锁**，只在 zone_lock 历史里留一条落地复核未命中的痕迹。
      调用点在传送成功后（名册通道 / 模板通道都会经过），只读 live_pos，不按键、不抢图。
    """
    # ★ F364（2026-12-21 老板「从 fls 地图传送到 xysg 后，定位不会跟着」）：
    #   原实现有两个漏洞，合起来会造成「跨图后定位永久锁死在旧图」的死锁闭环：
    #     ① 传送后**不重置 Tracker** —— 人已换图，小地图锚点还锚在旧图，local 连续追踪
    #        继续在旧底图上配出高分假坐标（实测 score 0.92~0.97、坐标 1.5 小时一动不动、
    #        朝向却在变，正是 ui_locate.log 里那串「值恒死」）；
    #     ② 复核读的 live_pos 可能是**传送前**写的那一份（ts 早于传送动作），于是把旧图的
    #        map_name 当 rank=4 硬证据写回锁存 → zone_lock 又锁回旧图 → _zone_scope 收窄
    #        到旧图 → 定位永远配不出新图 → 回到 ①。人在 xysg，锁在 fls，坐标钉死在 fls。
    #   现在：先无条件 reset_tracker 清锚点，再等 live_pos 刷出**传送后**的新坐标（最多 wait 秒）；
    #   拿不到就不动锁、只留痕 —— 宁可这一拍不判城邦，也不许把锁写回旧图。
    try:
        import mapcore_locate as _MCr
        _MCr.reset_tracker()
        F.log("  F364 传送后已重置定位锚点（Tracker 清空，新帧走全局搜索）")
    except Exception as _e:
        F.log("  F364 重置 Tracker 失败（不影响传送）：%s" % _e)
    _live = {}
    _t_deadline = time.time() + max(0.0, float(wait))
    while True:
        try:
            _live = F._live_doc(max_age=max_age) or {}
        except Exception:
            _live = {}
        if since is None:
            break
        try:
            _ts_now = float(_live.get("ts") or 0.0)
        except Exception:
            _ts_now = 0.0
        if _ts_now and _ts_now >= float(since):
            break
        if time.time() >= _t_deadline:
            break
        time.sleep(0.4)
    # 传送后 live_pos 没刷新（定位还没吐出本图坐标）→ 本条证据作废，绝不动锁
    _stale = False
    if since is not None:
        try:
            _stale = (not float(_live.get("ts") or 0.0)) or \
                     (float(_live.get("ts") or 0.0) < float(since))
        except Exception:
            _stale = True
    _nm = str((_live or {}).get("map_name") or "").strip()
    _z = "xysg" if "新芽" in _nm else ("fls" if "弗利斯" in _nm else None)
    if _stale and _z:
        try:
            import zone_lock as _ZLs
            _ZLs.note("landed_recheck_stale",
                      why="live_pos 未在传送后刷新（ts=%r since=%.1f nm=%r）→ 不动锁"
                          % (_live.get("ts"), float(since), _nm))
        except Exception:
            pass
        F.log("  F364 落地复核作废：live_pos 还是传送前的旧坐标（%r）→ 不动锁" % _nm)
        return None
    try:
        import zone_lock as _ZL
    except Exception as e:
        F.log("  F351-D4 落地复核不可用（zone_lock 导入失败）：%s" % e)
        return None
    try:
        if _z:
            _ZL.set(_z, src="map_name", why="落地复核 live.map_name=%s" % _nm)
            F.log("  F351-D4 落地复核：live.map_name=%s → 锁存=%s" % (_nm, _ZL.describe()))
            return _z
        _ZL.note("landed_recheck_miss", why="map_name=%r zone=%r" % (_nm, zone))
        F.log("  F351-D4 落地复核：live.map_name=%r 判不出城邦 → 不动锁（已留痕）" % _nm)
    except Exception as e:
        F.log("  F351-D4 落地复核失败（不影响传送结果）：%s" % e)
    return None


def do_teleport(max_try=4, dry=False, settle=1.6, near=None, force_boss=False, no_hist=False,
                zone="fls", by_name=True, prefer=None):
    _tp_t0 = time.time()      # ★ F364：传送动作起点，落地复核只认此后写出的 live_pos
    hwnd = F.find_hwnd()
    F.lock_window(hwnd)   # 锁定窗口：后续坐标按客户区实时换算
    if not hwnd:
        F.log("找不到游戏窗口")
        return False
    _ensure_closed(hwnd)
    # ★ v48（2026-12-12）：跨区前置 —— 不先确认区域，后面名册 / 模板扫描全在错的图上找。
    #   旧实现把 zone 只当"查哪个区的名册"的键，人却还站在别的城邦，于是必然全灭，
    #   日志还伪装成"该点不是传送点（无传送按钮）"。
    try:
        _zok, _zhow = _ensure_zone(zone, hwnd=hwnd)
    except KeyboardInterrupt:
        raise
    except Exception as e:
        F.log("跨区前置异常：%s" % e)
        _zok, _zhow = False, "fail"
    if not _zok:
        if dry:
            F.log("跨区失败（%s）：dry 模式继续，仅用于采样本" % _zhow)
        else:
            F.log("跨区失败（%s）：人不在 %s，传送中止 —— 不在地图上盲点" % (_zhow, zone))
            return False
    elif _zhow == "switched":
        F.log("跨区完成，继续在 %s 上执行传送" % zone)
    elif _zhow == "switched_unverified":
        F.log("跨区动作已完成但地图复验未过（%s）：继续走名册/模板的门禁复核" % zone)
    elif _zhow == "switched_zoneview":
        # v49：已切到目标区的「区域图」并保持打开，角色仍在原城邦 —— 真正的跨区由下面
        # 的名册点名点门完成（点中区域图上的传送门，人就被送过去）。这里不能去关图，
        # 关掉就等于退出地图 UI，人还是站在原地。
        F.log("已进入 %s 区域图（图保持打开）：继续在区域图上点名传送" % zone)
    # ★ v19（老板 2026-12-06 确认）：先按真值名册直传——最近的普通传送点优先，
    #   全部失败才 BOSS 兜底，金色强敌永不参与。名册链路本身就是"按名字 + 传送按钮复核"，
    #   比模板扫描可靠得多，也是"护林员之家·简易节点"能被选中的唯一途径。
    if by_name and not dry:
        try:
            if teleport_by_name(near=near, zone=zone, tries=2,
                                budget=max(2, int(max_try)), boss_last=True, prefer=prefer):
                _landed_zone_recheck(zone, since=_tp_t0)
                return True
        except KeyboardInterrupt:
            raise
        except Exception as e:
            F.log("  名册直传异常：%s → 退回模板扫描" % e)
    img, p = tp_map.open_map(hwnd, wait=settle)
    if img is None:
        F.log("地图截图失败")
        return False
    # ★ v19：开图后下滚 3 档（老板要求），视野更广、要拖的次数更少。
    #   缩档后图标同比变小，tp_map.scan 已内置"默认尺度空命中→缩小档尺度补扫"。
    _rank = max(tp_map.ZOOM_RANK_WIDEST + 1, tp_map.ZOOM_RANK_DEFAULT - 3)
    try:
        tp_map.reset_to_rank(hwnd, rank=_rank)
        time.sleep(0.45)
        _i2 = imread(F._shot(p, client=True))   # F444：统一客户区 1600×900
        if _i2 is not None:
            img = _i2
        F.log("  M 图视口缩到第 %d 档（默认 %d → 下滚 3 档扩大视野）"
              % (_rank, tp_map.ZOOM_RANK_DEFAULT))
    except Exception as e:
        F.log("  缩档失败（继续用当前视野）：%s" % e)
    # ★ 老板 2026-12-06：开图等待从固定 2.6s 收到 1.6s，只有真扫不到才补等一次，
    #   不再"每次都先干等两秒半"。
    scanned = tp_map.scan(img)
    if not scanned:
        F.log("缩小档视野没扫到候选 → 回默认档再扫一次")
        try:
            tp_map.reset_to_rank(hwnd, rank=tp_map.ZOOM_RANK_DEFAULT)
            time.sleep(0.6)
            _i3 = imread(F._shot(p, client=True))   # F444：统一客户区 1600×900
            if _i3 is not None:
                img = _i3
            scanned = tp_map.scan(img)
        except Exception as e:
            F.log("  回默认档重扫失败：%s" % e)
    # ★ F241（2026-12-11）：本块已"空转"——GOLD_BOSS_TPL 被清空，这里恒不命中，保留仅为
    #   FEATURES F51 锚点与历史可追溯。旧注释（"金色强敌图标 boss_e 点开没有传送按钮"）是错的：
    #   boss_e 实为沐风小径·简易节点（普通传送点），真正的金色强敌 expandId>=9000、面板只有
    #   「追踪」，本来就没有图标模板，因此不需要按模板名排除任何东西。
    _gold = [s for s in scanned if s[3] in GOLD_BOSS_TPL]
    if _gold:
        F.log("  排除 %d 个金色强敌候选（面板无传送按钮，点了只会空转）" % len(_gold))
        scanned = [s for s in scanned if s[3] not in GOLD_BOSS_TPL]
    F.log("地图传送点候选 %d 个" % len(scanned))

    # ★ 选点规则（老板 2026-12-06 复改）：
    #   旧版"离玩家最远 / 最靠内陆优先"会让每次脱困都跨图远传——既浪费一次传送，
    #   又把正在跑的扫图命令打断到很远的地方。现在改成：
    #     ① 已知世界坐标且所在区块未扫完 → 优先（传过去正好继续推进扫图），同层按离玩家最近
    #     ② 世界坐标未知（历史缓存里没这个点）→ 按离玩家最近
    #     ③ 已知且所在区块已扫完 → 排最后（传过去就是重复扫）
    #   覆盖检索走本地 records/sweep_<REC_KEY>.json，一次读取，不存在"更耗时"问题；
    #   真的读不到记录时才整体退化为"离玩家最近"。
    _pm = None
    try:
        import bigmap_check as bm
        _pm = bm.player_px(img)
    except Exception:
        _pm = None

    cells, grid = load_cover()
    smap = screen_world_map(_pm)

    def _dist(x, y):
        if _pm is not None:
            return math.hypot(x - _pm[0], y - _pm[1])
        # 认不出玩家标记：视口已重置过，用视口中心近似当前位置
        return math.hypot(x - img.shape[1] / 2.0, y - img.shape[0] / 2.0)

    tagged = []
    for s in scanned:
        w = world_at(smap, s[1], s[2])
        tier = 1
        info = None
        if w is not None and cells is not None:
            done, tot = cell_done(cells, grid, w[0], w[1])
            info = (w, done, tot)
            tier = 0 if done < tot else 2        # 0=所在区块未扫完，2=已扫完
        tagged.append((tier, _dist(s[1], s[2]), s, info))
    # "未扫区块优先"要加距离约束：只在没比最近点远太多时才优先，
    # 否则为了个未扫区块横跨半个视口，反而比就近更亏（老板：别浪费一次传送）。
    # 余量取 260px（M 图视口约 1380x735，260px 仍属"附近"），够容纳同区域的几个点。
    _dmin = min([t[1] for t in tagged]) if tagged else 0.0
    _cap = max(_dmin * 1.6, _dmin + 260.0)

    def _layer(t):
        if t[0] == 0 and t[1] <= _cap:
            return 0
        return 2 if t[0] == 2 else 1

    if tagged:
        tagged.sort(key=lambda t: (_layer(t), t[1]))
    scanned = [t[2] for t in tagged]

    _where = ("玩家在 %d,%d" % (_pm[0], _pm[1])) if _pm is not None else "没认出玩家标记，用视口中心近似当前位置"
    if cells is None:
        F.log("选点规则：无扫图覆盖记录 → 只按“离玩家最近”挑点（%s）" % _where)
    else:
        _n0 = len([t for t in tagged if _layer(t) == 0])
        _n1 = len([t for t in tagged if _layer(t) == 1])
        _n2 = len([t for t in tagged if _layer(t) == 2])
        F.log("选点规则：未扫区块 %d 个 / 距离优先 %d 个 / 已扫区块 %d 个（%s，覆盖 %.0fm 网格 %d 格）"
              % (_n0, _n1, _n2, _where, grid, len(cells)))
    if tagged:
        _t = tagged[0]
        if _t[3] is not None:
            _w, _done, _tot = _t[3]
            F.log("  首选 (%d,%d) 世界(%.0f,%.0f) 区块已扫 %d/%d 格，距玩家 %.0fpx"
                  % (_t[2][1], _t[2][2], _w[0], _w[1], _done, _tot, _t[1]))
        else:
            F.log("  首选 (%d,%d) 距玩家 %.0fpx（覆盖判定不可用，按最近优先）"
                  % (_t[2][1], _t[2][2], _t[1]))

    hist_hits = []
    if near and not no_hist:
        for r in hist_near(near[0], near[1], keep=3):
            d = math.hypot(r["world"][0] - near[0], r["world"][1] - near[1])
            if d > 900:
                continue
            if cells is not None:
                _dn, _tt = cell_done(cells, grid, r["world"][0], r["world"][1])
                if _dn >= _tt:
                    continue      # 缓存点所在区块已扫完，捡回来就是重复扫
            hist_hits.append((1.0, int(r["sx"]), int(r["sy"]),
                              r.get("name") or "缓存点", None))
        if hist_hits:
            F.log("历史落点缓存 %d 个，只作补充候选（不优先于未扫区块/最近点）" % len(hist_hits))

    tp_map.draw(img, scanned, os.path.join(TMP, "tp_marked.jpg"))
    hits = list(scanned)
    seen = set((h[1] // 20, h[2] // 20) for h in hits)
    for h in hist_hits:
        if (h[1] // 20, h[2] // 20) in seen:
            continue
        hits.append(h)
    if not hits:
        F.log("当前地图视口没有传送点候选，退出地图")
        tp_map.close_map(hwnd)
        return False

    for i, (sc, x, y, name, s) in enumerate(hits[:max_try]):
        F.log("尝试 T%d (%d,%d) %s score=%.2f" % (i, x, y, name, sc))
        F.click_shot(x, y, keep=True)
        time.sleep(0.6)
        shot = os.path.join(TMP, "tp_shot_%d.jpg" % i)
        # F444：统一客户区 1600×900；取不到帧就跳过该点，不拿全屏黑边帧喂识图。
        try:
            F._shot(shot, client=True)
        except Exception as _e:
            F.log("  取帧失败（客户区不可用：%s），跳过该点" % _e)
            F.click_shot(60, 120, keep=True)
            time.sleep(0.45)
            continue
        img2 = imread(shot)
        r = is_teleport(img2) if img2 is not None else None
        if r is None:
            F.log("  该点不是传送点（无传送按钮），换下一个")
            F.click_shot(60, 120, keep=True)   # 点地图空白取消选中；不用 ESC（会关地图/回主页）
            time.sleep(0.45)
            continue
        F.log("  命中传送按钮 score=%.2f diff=%.1f center=(%d,%d)" % (r[0], r[1], r[2], r[3]))
        if dry:
            F.log("  --dry 模式，不点确认")
            F.click_shot(60, 120, keep=True)   # 同上：点空白取消选中
            time.sleep(0.45)
            continue
        before = F.read_pos(timeout=1.5)
        F.click_shot(r[2], r[3], keep=True)
        time.sleep(1.5)
        _ensure_closed(hwnd)
        # ★ 落地立刻保高，抢在掉落/贴地之前
        after = safe_after_tp(hwnd, force_boss=force_boss)
        F.log("传送前 %s -> 传送后 %s" % (before, after))
        # F444：落点存档图统一客户区 1600×900；客户区不可用时退回全屏（存档图不能丢）。
        try:
            F._shot(os.path.join(TMP, "tp_done.jpg"), client=True)
        except Exception as _e:
            F.log("  F444 落点图客户区抓图失败（%s）→ 退回全屏" % _e)
            F._shot(os.path.join(TMP, "tp_done.jpg"))
        # ★ F351-D4（2026-12-20）：模板通道以前**只落位置、不写锁存** —— 名册通道点中门有
        #   gate_confirm（门 ID + 中文名双印证），模板通道一次都没有，于是同一次"成功传送"
        #   在锁账上等于没发生，下一轮又要从零猜城邦。这里补上同等确认；合不上名册的
        #   自定义标记点再走落地 map_name 复核，两条都不成立就只留痕、不动锁。
        try:
            import zone_lock as _ZLt
            _roc = _ZLt.gate_confirm(zone, name, tag="template")
            F.log("  门级确认（模板通道）%s：%s"
                  % ("✓" if _roc.get("ok") else "✗ 未合上名册", _roc.get("why")))
        except Exception as e:
            F.log("  门级确认（模板通道）失败：%s" % e)
        _landed_zone_recheck(zone, since=_tp_t0)
        if after is not None and after.x is not None:
            if before is not None and before.x is not None:
                moved = math.hypot(after.x - before.x, after.y - before.y)
                if moved < 300:
                    F.log("  ✘ 位移仅 %.0fm，传送没真正生效（确认未触发/地图未关），换下一个" % moved)
                    tp_map.close_map(hwnd)
                    time.sleep(1.0)
                    continue
            save_hist({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "sx": x, "sy": y,
                       "name": name, "world": [round(after.x, 1), round(after.y, 1)],
                       # pm = 当时玩家标记的屏幕位置，作为视口指纹：下次开图若玩家
                       # 落在同一屏幕位置，说明视口平移+缩放一致，屏幕坐标可直接复用
                       "pm": [int(_pm[0]), int(_pm[1])] if _pm is not None else None,
                       "from": ([round(before.x, 1), round(before.y, 1)]
                                if (before is not None and before.x is not None) else None)})
            return True
    F.log("本轮未完成传送，退出地图")
    tp_map.close_map(hwnd)
    return False


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "probe"
    near = None
    for a in sys.argv[2:]:
        if a.startswith("--near="):
            xs, ys = a.split("=", 1)[1].split(",")
            near = (float(xs), float(ys))
    if mode == "selftest":
        selftest()
    elif mode == "probe":
        tp_map.cmd_probe()
    elif mode == "go":
        n = 4
        zone = "fls"
        for a in sys.argv[2:]:
            if a.startswith("--max="):
                n = int(a.split("=")[1])
            elif a.startswith("--zone="):
                # F223（2026-12-10）：手动单跑也能指定区域，避免在 xysg 里拿 fls 底图配准
                zone = a.split("=", 1)[1].strip() or "fls"
        do_teleport(max_try=n, dry=("--dry" in sys.argv), near=near, zone=zone,
                    force_boss=("--boss" in sys.argv), no_hist=("--no-hist" in sys.argv))
    else:
        print(__doc__)
