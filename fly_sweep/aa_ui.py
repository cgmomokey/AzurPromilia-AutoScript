# -*- coding: utf-8 -*-
"""aa_ui.py —— 界面状态识别（搬本地 AzurAssistant 的资产与判据，下称 AA）。

要解决的问题（2026-12-07 老板：会出问题的就是「认不出主界面」）：
    tp_goto v23 落地后「面板遮挡」一律固定连按 4 次 ESC。但 ESC 在这游戏里有两层语义：
        · 世界界面：第 1 次收面板，第 2 次就退到「主页面 / 主页大厅」；
        · 主页面：ESC 才是回世界的键；大地图：M 才是开关，ESC 会弹菜单。
    于是盲连按的后果就是人退进主页面，小地图 HUD 消失，AP 立刻报「小地图不可见 / LOST」，
    整条飞行链路当场假死（12-07 首飞就是这么废的）。

AA 的做法是不猜、先认：把一个界面拆成若干固定 UI 元素，每个元素只在自己那一小块 ROI 里
做灰度归一化相关（OpenCV TM_CCOEFF_NORMED），过阈值才算命中；合成场景时按
「已知页面/弹窗优先拦截 → 世界 HUD 共同确认」的顺序收口。本文件把 AA 那套资产与判据搬过来：

    资产（默认读本地 AA 安装，可用环境变量 AA_ASSETS 指到别处）
        daily/recognition.json     主界面/子页面模板（AssetVersion 2026.11.29，44 项）
        realtime/manifest.json     世界实时 HUD（Version 1.9，CCoeffNormed grayscale，1920x1080 基准，36 项）
        navigation/recognition.json 世界地图/传送面板/地区标题（SchemaVersion 2，48 项）
    判据
        Search ROI、Threshold、Channel 全部沿用 AA 原值，一个都没改；
        模板尺寸一律以 AA 的 PNG 实际尺寸为准（AA 清单里 Crop 就是模板在图上的位置）。
    基准
        1920x1080。实际客户区用等比 letterbox 归一到基准后再匹配（AA 也是按基准做）。
        2026-12-07 实测教训：直接拿 ROI 按比例缩放去套 1920x1200 的截图，分数普遍偏低，
        所以这里先把画面归一到基准，再按原 ROI 取块，避免"尺寸一换就全不认"。

对外接口：
    probe(img=None, tag=...)        认一次界面 → {"scene": world/menu/bigmap/panel/unknown, "scores": {...}}
    to_world(tag=..., tries=4)      每一步先认再按，把界面收敛回世界；返回 (ok, scene, probe)
    escape_layer(tag=...)           只退一层（给 mapsafe 这类"每隔几次退一层"的地方用）
    bigmap_open(img=None)           大地图此刻是否开着：True / False / None（判不出）

CLI：
    python aa_ui.py probe [图片]    离线判一张图（不按键）
    python aa_ui.py live            现场判一次（不按键）
    python aa_ui.py toworld         现场收敛回世界（会按 ESC/M，慎用）
"""
import json
import os
import sys
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import fly_sweep as F

REF_W, REF_H = 1920, 1080
TMP = os.path.join(HERE, "temp")
ESC = 0x1B
VK_M = 0x4D

# AA 资产根；老板机器上的实际安装位置。可用 AA_ASSETS 覆盖（换机器/换版本时只改这里）。
AA_ASSETS = os.environ.get("AA_ASSETS") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "外部资产", "AzurAssistant", "assets")

# (子目录, 清单文件名, 形态)：AA 三份清单就是全部界面判据
SOURCES = (
    ("daily", "recognition.json", "dict"),
    ("realtime", "manifest.json", "list"),
    ("navigation", "recognition.json", "dict"),
)

# ——— 场景合成用的分组（成员全部来自上面三份清单，名字即 AA 模板 Id） ———
# 主界面/主页大厅及其子页：只取「导航文字/标题」这类主界面专有元素。
# 注意：AA 的 mail-close / dining-close / home-close-hover / buildings-back 都是右上角同一个
# （或同类）关闭按钮，2026-12-07 实测在大地图上也能打到 0.96 —— 这类"通用控件"绝不能进
# 主界面判据，否则大地图会被误判成主界面。AA 自己是先确认"已在主界面"才去看关闭按钮的。
MENU_TAGS = (
    "menu-home", "menu-mail", "menu-party",
    "home-title", "home-buildings", "home-dining", "home-ranch", "home-level-title",
    "mail-title", "buildings-title", "dining-title", "ranch-title",
)
# 大地图：AA navigation 的左上标题 + 右下「世界地图」按钮。
# 2026-12-07 实测（1600x900 客户区归一到 1920x1080）：
#   adventure-title 0.92（世界 0.12）/ world-map-button 0.95（世界 0.26）→ 区分度干净；
#   world-map-title 0.22、world-map-title-compact 0.68、map-player-arrow 0.53 在本机分辨率下
#   打不到 AA 阈值（箭头还跟朝向相关），留着当补充分，不作为判据门槛。
MAP_TAGS = ("adventure-title", "world-map-button", "world-map-title", "world-map-title-compact")
MAP_STRONG = ("adventure-title", "world-map-button")
# 世界 HUD：AA realtime 的三件套（左上菜单键、右下 HUD、左下聊天键）
WORLD_TAGS = ("world-menu", "world-hud", "world-chat-hud")
# AA daily 的半透明 Esc 标记：world-ocr.json 明确说"半透明图片模板不参与世界判定"，
# 这里只当辅助分（它单独命中不算世界）
WORLD_ESC = "world-esc"
WORLD_ESC_MIN = 0.72
# 传送面板/区域详情面板：AA realtime 传送头 + navigation 传送按钮
PANEL_TAGS = (
    "teleport-button", "teleport-star-header", "teleport-basic-header", "teleport-ruin-header",
    "village-teleport-title",
)
# 地区/传送点标题（AA 里统一在右上 1490,38,420,85 那一块）：动态从清单里挑
REGION_X = 1490

_TAGS = None          # name -> 模板元数据
_GRAY = {}            # (name, channel) -> 灰度模板
_LOGGED = set()


def imread(path):
    """Windows 中文路径安全读图（cv2.imread 在这项目路径下会直接返回 None）。"""
    try:
        buf = np.fromfile(path, dtype=np.uint8)
        return cv2.imdecode(buf, cv2.IMREAD_COLOR)
    except Exception:
        return None


def _load_tags():
    """读 AA 三份清单，合并成 name -> {file, search, thr, channel, src}。"""
    out = {}
    for sub, fname, form in SOURCES:
        jp = os.path.join(AA_ASSETS, sub, fname)
        if not os.path.isfile(jp):
            continue
        try:
            d = json.load(open(jp, encoding="utf-8-sig"))
        except Exception:
            continue
        raw = d.get("Templates") or []
        items = list(raw.items()) if isinstance(raw, dict) else [(t.get("Id"), t) for t in raw]
        for tid, t in items:
            if not tid or not isinstance(t, dict) or not t.get("File"):
                continue
            s = t.get("Search") or {}
            if not all(k in s for k in ("X", "Y", "Width", "Height")):
                continue
            if tid in out and out[tid]["src"] == "navigation":
                continue                     # navigation 的 ROI 更贴地图场景，冲突时它优先
            out[tid] = {
                "file": os.path.join(AA_ASSETS, sub, t["File"]),
                "search": (int(s["X"]), int(s["Y"]), int(s["Width"]), int(s["Height"])),
                "thr": float(t.get("Threshold") or 0.85),
                "channel": t.get("Channel") or "",
                "src": sub,
            }
    return out


def tags():
    global _TAGS
    if _TAGS is None:
        _TAGS = _load_tags()
    return _TAGS


def _tpl(name):
    """取 AA 模板灰度图（按 Channel 分别缓存）；文件缺失返回 None。"""
    t = tags().get(name)
    if not t:
        return None
    ch = t["channel"]
    key = (name, ch)
    if key in _GRAY:
        return _GRAY[key]
    img = imread(t["file"])
    if img is None:
        _GRAY[key] = None
        if name not in _LOGGED:
            _LOGGED.add(name)
            F.log("  [aa] 模板缺失：%s" % t["file"])
        return None
    g = _gray(img, ch)
    _GRAY[key] = g
    return g


def _gray(bgr, channel=""):
    if channel == "RedMinusBlue":
        b, g, r = cv2.split(bgr)
        return cv2.subtract(r, b)
    if bgr.ndim == 2:
        return bgr
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)


def normalize(bgr):
    """客户区画面归一到 AA 的 1920x1080 基准（等比 + 居中黑边），非 16:9 也不变形。"""
    if bgr is None:
        return None
    h, w = bgr.shape[:2]
    if (w, h) == (REF_W, REF_H):
        return bgr
    s = min(REF_W / float(w), REF_H / float(h))
    nw, nh = max(1, int(round(w * s))), max(1, int(round(h * s)))
    interp = cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR
    r = cv2.resize(bgr, (nw, nh), interpolation=interp)
    if r.ndim == 2:
        canvas = np.zeros((REF_H, REF_W), np.uint8)
    else:
        canvas = np.zeros((REF_H, REF_W, 3), np.uint8)
    x0, y0 = (REF_W - nw) // 2, (REF_H - nh) // 2
    canvas[y0:y0 + nh, x0:x0 + nw] = r
    return canvas


def score(g, bgr, name):
    """单个 AA 模板的匹配分（ROI 内 TM_CCOEFF_NORMED 最大值）；模板缺失返回 None。"""
    t = tags().get(name)
    if not t:
        return None
    tpl = _tpl(name)
    if tpl is None:
        return None
    gx, gy, gw, gh = t["search"]
    src = _gray(bgr, t["channel"]) if t["channel"] else g
    roi = src[gy:gy + gh, gx:gx + gw]
    if roi is None or roi.size == 0:
        return 0.0
    if tpl.shape[0] > roi.shape[0] or tpl.shape[1] > roi.shape[1]:
        return 0.0
    try:
        r = cv2.matchTemplate(roi, tpl, cv2.TM_CCOEFF_NORMED)
    except Exception:
        return 0.0
    v = float(r.max())
    return 0.0 if v != v else v


def region_tags():
    return [n for n, t in tags().items() if n.endswith("-title") and t["search"][0] >= REGION_X]


def grab(tag="aa", log=None):
    """截一帧客户区并归一到 1920x1080 基准；失败返回 None。"""
    p = os.path.join(TMP, "aa_%s.png" % tag)
    try:
        F._shot(p, client=True)
    except Exception:
        return None
    img = imread(p)
    if img is None:
        return None
    return normalize(img)


def probe(img=None, tag="aa", want=None, log=None):
    """认一次界面。返回 {"scene", "scores", "hits", "tag", "size"}。

    scene 取值（顺序即 AA 的优先级：已知页面/弹窗优先拦截）：
        menu    主页面/主页大厅及其子页（ESC 才能回世界）
        bigmap  大地图（M 才是开关，ESC 会弹菜单）
        world   世界界面（小地图 HUD 在场）
        panel   传送面板/区域详情等覆盖层（ESC 收一层）
        unknown 认不出（调用方必须保守处理，禁止盲连按 ESC）
    """
    if img is None:
        img = grab(tag, log)
    if img is None:
        # F214（2026-12-10 实机）：这里原来返回 "hits": []（list），而正常分支返回 dict，
        # bigmap_open() 里 h["map"] 直接下标就抛 TypeError；mapsafe.map_state() 的
        # try/except 把异常吞成 None（判不出）→ 落回旧逻辑按 M。抓帧偶发失败时就是
        # 一次多余的 M（M 是开关，按下去可能把刚开好的图按关）。结构必须与成功分支一致。
        return {"scene": "unknown", "scores": {},
                "hits": {"menu": [], "map": [], "world": [], "panel": [], "region": [],
                         "world_esc": 0.0},
                "tag": tag, "size": None}
    if img.shape[0] != REF_H or img.shape[1] != REF_W:
        img = normalize(img)
    g = _gray(img)
    names = list(want) if want else list(
        dict.fromkeys(list(MENU_TAGS) + list(MAP_TAGS) + list(WORLD_TAGS) +
                      [WORLD_ESC] + list(PANEL_TAGS) + region_tags()))
    sc = {}
    for n in names:
        v = score(g, img, n)
        if v is not None:
            sc[n] = round(v, 3)
    hit = lambda n: n in sc and sc[n] >= tags()[n]["thr"]
    menu = [n for n in MENU_TAGS if hit(n)]
    strong = [n for n in MAP_STRONG if hit(n)]
    mp = [n for n in MAP_TAGS if hit(n)]
    pnl = [n for n in PANEL_TAGS if hit(n)]
    reg = [n for n in region_tags() if hit(n)]
    wld = [n for n in WORLD_TAGS if hit(n)]
    wes = sc.get(WORLD_ESC, 0.0)
    # 2026-12-07 实测（1600x900 → letterbox 1920x1080）：
    #   世界  world-esc .933 / world-menu .882 / world-hud .970
    #   大地图  adventure-title .921 / world-map-button .946（world-map-title* 系列均未过阈）
    #   主页面  menu-home .980 / menu-mail .960 / menu-party .960
    # 所以大地图以 MAP_STRONG 为准；弱模板（world-map-title*）只在菜单没命中时兜底，
    # 避免菜单上的泛化模板把画面误判成大地图。
    if strong:
        scene = "bigmap"
    elif menu:
        scene = "menu"
    elif mp:
        scene = "bigmap"
    elif wes >= WORLD_ESC_MIN and wld:
        scene = "world"
    elif pnl or reg:
        scene = "panel"
    else:
        scene = "unknown"
    return {"scene": scene, "scores": sc, "tag": tag,
            "hits": {"menu": menu, "map": mp, "world": wld, "panel": pnl, "region": reg,
                     "world_esc": round(wes, 3)},
            "size": tuple(img.shape[1::-1])}


def brief(pr):
    """一行摘要，进日志用。"""
    h = pr.get("hits") or {}
    pick = []
    for k in ("menu", "map", "world", "panel", "region"):
        v = h.get(k) or []
        if v:
            pick.append("%s=%s" % (k, ",".join(v[:2])))
    esc = h.get("world_esc")
    return "%s%s%s" % (pr.get("scene"), (" esc=%.2f" % esc) if esc is not None else "",
                       (" [" + " ".join(pick) + "]") if pick else "")


def _press(vk, wait=1.0):
    try:
        F.tap(vk)
    except Exception:
        try:
            F.release_all()
        except Exception:
            pass
    time.sleep(wait)


def to_world(tag="aa", tries=4, log=None, settle=1.0, allow_pos=True):
    """把界面收敛回世界：每按一次键前都先认画面，按哪个键由识别结果决定。

    · menu   → ESC（主页面 ESC 就是回世界）
    · bigmap → M（M 是地图开关；这里按 ESC 会弹菜单，越退越远）
    · panel  → ESC（收一层覆盖层）
    · unknown→ 先看 AP 能否读到坐标（能读=小地图在=已在世界），读不到才按 1 次 ESC
    返回 (ok, scene, probe)。ok=True 表示已确认在世界（或认不出但 AP 有坐标）。
    """
    say = log or (lambda s: F.log(s))
    pr = None
    n = max(1, int(tries))
    for i in range(n):
        pr = probe(tag="%s_w%d" % (tag, i))
        scene = pr["scene"]
        say("  [aa] 第%d/%d次判定 %s" % (i + 1, n, brief(pr)))
        if scene == "world":
            return True, scene, pr
        if scene == "menu":
            _press(ESC, settle)
        elif scene == "bigmap":
            _press(VK_M, settle)
        elif scene == "panel":
            _press(ESC, settle)
        else:
            pos = None
            if allow_pos:
                try:
                    pos = F.read_pos(timeout=1.2)
                except Exception:
                    pos = None
            if pos:
                say("  [aa] 认不出画面，但 AP 能读到坐标 %r → 按世界处理" % (pos,))
                return True, "world?", pr
            _press(ESC, settle)
    return (pr or {}).get("scene") == "world", (pr or {}).get("scene", "unknown"), pr or {}


def escape_layer(tag="aa", log=None, settle=1.1, unknown="esc"):
    """只退一层：给 mapsafe.ensure_map 的"每三次退一层"、tp_goto 的"没按钮先清场"用，
    替掉原来的盲按 ESC。

    必须先认：menu/panel → ESC；bigmap → M（ESC 会弹菜单，越退越远）；world → 不动。
    认不出时（unknown）默认按 1 次 ESC —— 未知弹窗/标记面板只能靠 ESC 收，但每次都重新识别，
    所以最多退一层，不会像旧逻辑那样连击到进主页面。若 AP 能读到坐标（小地图在=已在世界），
    则不动，避免无谓按键。传 unknown="none" 可关掉这个兜底。
    返回实际动作："esc" / "M" / "none"。
    """
    say = log or (lambda s: F.log(s))
    pr = probe(tag="%s_esc" % tag)
    scene = pr["scene"]
    say("  [aa] 退层前判定 %s" % brief(pr))
    if scene == "bigmap":
        _press(VK_M, settle)
        return "M"
    if scene == "menu" or scene == "panel":
        _press(ESC, settle)
        return "esc"
    if scene == "world":
        return "none"
    if unknown != "esc":
        return "none"
    pos = None
    try:
        pos = F.read_pos(timeout=1.2)
    except Exception:
        pos = None
    if pos:
        say("  [aa] 认不出画面，但 AP 能读到坐标 %r → 不动" % (pos,))
        return "none"
    _press(ESC, settle)
    return "esc"


def bigmap_open(img=None, tag="aa_map", log=None):
    """大地图此刻是否开着。判据全部照搬 AzurAssistant：

    · 强判据（MAP_STRONG）：左上「冒险地图」标题 adventure-title、右下「世界地图」按钮
      world-map-button —— 2026-12-07 实测大地图 .921/.946 过阈，世界界面 .12/.37 不过。
    · 反证：世界 HUD（world-menu / world-hud / world-chat-hud）齐命中且左下 world-esc
      过 0.72 → 确认不在图里。

    返回 True=开着 / False=确认没开 / None=判不出（调用方必须走自己的旧逻辑，不能当已关）。
    """
    pr = probe(img=img, tag=tag, want=list(MAP_TAGS) + list(WORLD_TAGS) + [WORLD_ESC])
    # F214：hits 在某些历史返回形态里可能是 list，硬下标会抛异常、被上层吞成"判不出"，
    # 于是又落回盲按 M。这里统一按"判不出"返回 None，绝不让异常穿过。
    h = pr.get("hits")
    if not isinstance(h, dict):
        return None
    if any(n in MAP_STRONG for n in (h.get("map") or [])):
        return True
    if h.get("world") and (pr.get("scores") or {}).get(WORLD_ESC, 0.0) >= WORLD_ESC_MIN:
        return False
    return None


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "probe"
    tg = tags()
    print("AA 资产 %s" % AA_ASSETS)
    print("模板 %d 项；菜单 %d / 地图 %d / 世界 %d / 面板 %d / 地区标题 %d"
          % (len(tg), len(MENU_TAGS), len(MAP_TAGS), len(WORLD_TAGS), len(PANEL_TAGS), len(region_tags())))
    if cmd == "probe":
        if len(sys.argv) > 2:
            img = normalize(imread(sys.argv[2]))
            pr = probe(img=img, tag=os.path.basename(sys.argv[2]))
        else:
            pr = probe(tag="cli")
        print("scene =", pr["scene"], "|", brief(pr))
        for k, v in sorted(pr["scores"].items(), key=lambda kv: -kv[1])[:14]:
            print("   %-28s %.3f  thr=%.2f%s" % (k, v, tg[k]["thr"],
                                                "  <-- 命中" if v >= tg[k]["thr"] else ""))
    elif cmd == "live":
        pr = probe(tag="cli_live")
        print("scene =", pr["scene"], "|", brief(pr))
    elif cmd == "toworld":
        ok, scene, pr = to_world(tag="cli_tw", log=print)
        print("to_world ->", ok, scene)
    else:
        print("用法：python aa_ui.py [probe 图片路径 | live | toworld]")


if __name__ == "__main__":
    main()
