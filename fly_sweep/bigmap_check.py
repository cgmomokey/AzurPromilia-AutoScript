"""卡住后按 M 看大地图：玩家到底在哪、是不是正贴着边界。

老板口径（2026-12-06）：
  1. 小地图红线只能当 50m 内的近距辅助（见 minimap_bound.MAX_RELIABLE_M），
     远端 54~55m 那一档全是小地图圆周描边伪影，回放 55 帧无一帧能判出真边界。
  2. 所以"我在不在边界"必须换信源：AP 坐标 + 区域 outline 算出真实米数，
     大地图截图 + 玩家标记像素位置只做现场证据，不做距离真值。
  3. 卡住不动时才按 M（正常低速不按），看完必须关图，不能把 M 图留在屏幕上
     继续飞——那会让输入全打在地图上，表现出来就是"停滞/定位丢失"。

对外接口：
    player_px(img)             -> (x, y) | None    大地图上玩家箭头像素中心
    is_bigmap(img)             -> bool             这张图是不是大地图界面
    snap(hwnd, wait, save)     -> dict             按 M 截图判玩家位置，保证关图
    describe(info)             -> str              一行日志文案
"""

import os
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
TMP = os.path.join(HERE, "temp")

# 玩家箭头：回放 3 张实地大地图帧，亮蓝 H95-112 / S>=150 / V>=150 的连通块
# 在全图**唯一**，面积稳定 84~92px、外接框 16x19。这三档是一起卡死的，
# 单放宽任何一个都会把地图上别的小蓝点（水域高亮、任务点）吃进来。
P_H_LO, P_H_HI = 95, 112
P_S_MIN = 150
P_V_MIN = 150
P_AREA_LO, P_AREA_HI = 55, 220
P_W_MIN, P_W_MAX = 11, 28
P_ASPECT_MAX = 1.7

# 小地图区域（左上角）。开着大地图时这块会被全屏地图覆盖，可以用它做二次确认。
MM_BOX = (36, 28, 208, 200)

# 边界红紫雾：大地图实测这块几乎看不见（红紫碎块合计约 1000px、无 >=800px 大块），
# 所以只当"画面里有边界"的提示，绝不拿它算距离。
STORM_LO = dict(h=(0, 12), s=90, v=90)


def _tmp(name):
    if not os.path.isdir(TMP):
        try:
            os.makedirs(TMP)
        except Exception:
            pass
    return os.path.join(TMP, name)


def player_px(img):
    """大地图上玩家标记（亮蓝箭头）的像素中心；找不到返回 None。"""
    if img is None or getattr(img, "size", 0) == 0:
        return None
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    H, S, V = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    m = ((H >= P_H_LO) & (H <= P_H_HI) & (S >= P_S_MIN) & (V >= P_V_MIN)).astype(np.uint8)
    if not m.any():
        return None
    n, _lab, st, ce = cv2.connectedComponentsWithStats(m, 8)
    cand = []
    for i in range(1, n):
        area = int(st[i, cv2.CC_STAT_AREA])
        if area < P_AREA_LO or area > P_AREA_HI:
            continue
        w = int(st[i, cv2.CC_STAT_WIDTH])
        h = int(st[i, cv2.CC_STAT_HEIGHT])
        if w < P_W_MIN or w > P_W_MAX or h < P_W_MIN or h > P_W_MAX:
            continue
        if max(w, h) / max(1.0, min(w, h)) > P_ASPECT_MAX:
            continue
        cand.append((area, float(ce[i][0]), float(ce[i][1])))
    if not cand:
        return None
    cand.sort(key=lambda x: -x[0])
    return (int(round(cand[0][1])), int(round(cand[0][2])))


def _mm_dim(img):
    """左上小地图区域是否"变暗"（大地图覆盖时会盖掉它）。"""
    if img is None or getattr(img, "size", 0) == 0:
        return None
    x0, y0, x1, y1 = MM_BOX
    h, w = img.shape[:2]
    x1, y1 = min(x1, w), min(y1, h)
    if x1 <= x0 or y1 <= y0:
        return None
    sub = img[y0:y1, x0:x1]
    return float(sub.mean())


def storm_ratio(img):
    """全图红紫雾占比，仅作提示。"""
    if img is None or getattr(img, "size", 0) == 0:
        return 0.0
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    H, S, V = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    m = ((H <= STORM_LO["h"][1]) | (H >= 168)) & (S >= STORM_LO["s"]) & (V >= STORM_LO["v"])
    return float(m.sum()) / float(m.size or 1)


def is_bigmap(img, min_tp=2):
    """是不是大地图界面：靠**大地图专有的黄色菱形传送点图标**判定。

    试过、废掉的判据（2026-12-06 实测）：
      - 左上小地图区域亮度 mm_dim：飞行帧 82~155、大地图 125~131，完全咬在一起，报废。
      - 亮蓝玩家箭头是否出现：飞行 HUD 上也有类似蓝块（e1_base 判出 (829,180)、
        e1_up1 判出 (1553,58)），单靠箭头会把它当成大地图。箭头只能在确认是大地图之后用。
    传送点图标只在 M 大地图上有，飞行画面扫不出来，这是语义级判据。
    """
    if img is None or getattr(img, "size", 0) == 0:
        return False
    try:
        import tp_map
        hits = tp_map.scan(img)
    except Exception:
        return False
    return len(hits) >= int(min_tp)


def snap(hwnd=None, wait=1.6, save=None, ap_pos=None):
    """按 M 打开大地图，截一张，定位玩家标记，然后**保证关图**。

    返回 dict：
        ok       是否成功完成（截图 + 关图）
        player   玩家标记像素坐标 (x, y) 或 None
        ratio    红紫雾占比
        mm_dim   左上小地图区域亮度（提示用）
        shot     截图落盘路径
        why      一句话说明
    """
    import tp_map

    out = {"ok": False, "player": None, "ratio": 0.0, "mm_dim": None,
           "shot": None, "why": ""}
    if hwnd is None:
        try:
            import fly_sweep as F
            hwnd = F.find_hwnd()
        except Exception as e:
            out["why"] = "找不到窗口：%s" % e
            return out
    img = None
    # 按 M 之前先松 W：带着 W 按 M，截图那一刻角色还在往前飘，
    # 图上落点不是"卡住的那个位置"，据此判距界就是错的（大肥鱼评审 2026-12-06）。
    try:
        import fly_sweep as F
        F.key_up(F.VK["W"])
    except Exception:
        pass
    time.sleep(0.25)
    try:
        img, _p = tp_map.open_map(hwnd, wait=wait)
    except Exception as e:
        out["why"] = "打开大地图异常：%s" % e
    try:
        if img is None or getattr(img, "size", 0) == 0:
            out["why"] = out["why"] or "大地图截图失败"
            return out
        path = save or _tmp("bigmap_check.jpg")
        try:
            cv2.imwrite(path, img)
        except Exception:
            path = None
        out["shot"] = path
        out["ratio"] = storm_ratio(img)
        out["mm_dim"] = _mm_dim(img)
        # 先确认这真的是大地图，再谈玩家标记：没这层确认，飞行 HUD 上的蓝块
        # 会被当成"玩家在 (829,180)"，据此判边界就是在看错东西。
        try:
            import tp_map
            out["tp_n"] = len(tp_map.scan(img))
        except Exception:
            out["tp_n"] = 0
        out["bigmap"] = False
        if out["tp_n"] >= 2:
            out["bigmap"] = True
        elif out["tp_n"] >= 1:
            # 只扫到 1 个点：飞行画面也能蹭到 1 个（实测 e1_up1 / nav_frame / client_probe 都是 1），
            # 这时用"小地图是否已被覆盖"复核——大地图开着时 read_pos 一定失败。
            try:
                import fly_sweep as F
                out["bigmap"] = F.read_pos(timeout=0.9) is None
            except Exception:
                out["bigmap"] = False
        else:
            out["bigmap"] = False
        out["player"] = player_px(img) if out["bigmap"] else None
        out["ok"] = True
        if not out["bigmap"]:
            out["why"] = "按 M 后没认成大地图（传送点候选 %d 个）" % out["tp_n"]
        elif out["player"] is None:
            out["why"] = "大地图已开但没认出玩家标记"
        else:
            out["why"] = "玩家标记(%d,%d)" % out["player"]
        return out
    finally:
        # 无论中间发生什么，地图必须关掉：M 图留在屏幕上时后续按键全打在地图上。
        # 这里不看 bigmap 判定结果——tp_n==1 被误判成"不是大地图"时也必须关
        # （大肥鱼评审 2026-12-06 专门点了这条）。
        # ★ 2026-12-06 再修：关图必须拿回执。旧版 close_map 按完 M 就走，被地图
        #   过渡动画吞掉时图就留在屏幕上，外面还以为关好了 → 40 秒静默空转。
        try:
            closed = bool(tp_map.close_map(hwnd, wait=0.9, verify=True, tries=3,
                                           force=bool(out.get("bigmap"))))
        except Exception:
            closed = False
        out["closed"] = closed
        if not closed:
            out["ok"] = False
            out["why"] = (out["why"] + "｜关图失败，地图可能仍在屏幕上").strip("｜")


def judge(pos, dist_m, at_edge_m=40.0, dead_m=0.0):
    """结合 AP 距界给出"在不在边界"的结论。

    dist_m 由调用方用 AP 坐标 + 区域 outline 算，本模块不自己算距离：
    大地图上像素距离→米数需要按缩放档标定，误差比 outline 大一个量级。
    """
    if dist_m is None:
        return {"at_edge": None, "why": "无距界数据"}
    dist_m = float(dist_m)
    if dist_m < dead_m:
        return {"at_edge": True, "why": "距界%.0fm(负值/出界)" % dist_m}
    if dist_m <= at_edge_m:
        return {"at_edge": True, "why": "距界%.0fm(贴边界)" % dist_m}
    return {"at_edge": False, "why": "距界%.0fm(不贴边界)" % dist_m}


def describe(info):
    if not info:
        return "大地图检查无结果"
    bits = []
    if info.get("player"):
        bits.append("玩家@%d,%d" % info["player"])
    if info.get("ratio") is not None:
        bits.append("红紫雾%.1f%%" % (info["ratio"] * 100.0))
    if info.get("shot"):
        bits.append("图%s" % os.path.basename(info["shot"]))
    return "大地图检查：" + ("·".join(bits) if bits else (info.get("why") or "无内容"))


if __name__ == "__main__":
    import sys
    args = sys.argv[1:]
    if args and args[0] == "img" and len(args) > 1:
        im = cv2.imread(args[1])
        print("player =", player_px(im))
        print("bigmap =", is_bigmap(im))
        print("storm  = %.2f%%" % (storm_ratio(im) * 100.0))
        print("mm_dim =", _mm_dim(im))
    else:
        r = snap()
        print(describe(r))
        print(r)
