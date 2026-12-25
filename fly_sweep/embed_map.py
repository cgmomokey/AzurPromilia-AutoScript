# -*- coding: utf-8 -*-
"""助手进程内直接渲染 APbetterMap 地图（不再起 APbetterMap 第二进程）。

设计口径（2026-12-08 老板第 3 步要求）：
  * 只 import AP 的无窗口纯逻辑模块：mapdata / explore / poi / render / sparkle。
  * 不 import bsm.ui / bsm.app / bsm.capture，不建 Tk 根窗口，不抢热键，不连手机。
  * 助手界面拿到的就是现成的 PIL.Image，直接 ImageTk.PhotoImage 贴上 Canvas。

对外主入口：
    src = MapSource("xysg")                 # 载入一张图（带缓存，切图才重载）
    img, geo = src.render(center, zoom, w, h)   # 完整一帧（底图 + 黄层 + 闪光图标 + 百分比）
    src.fraction()                          # 扫图百分比 float|None
    src.sparkle_clusters(...)               # 聚簇点，给点击命中测试用

坐标系（2026-12-08 老板第 4 问实测结论，旧口径已作废）：
  sparkle_log.jsonl 里的 (x, y)、locate_source / AP 8765 返回的 (x, y)、POI 的 (x, y)
  **全都是 AP 画布坐标**（SIZE=8192，原点左上），三者同一套口径，不需要任何转置/翻转。
  实测（temp/verify_sparkle_coord.py，14 条带截图的闪光记录）：
    日志 (x,y) 直接当画布坐标 → 与当帧定位出的玩家位置相差 43~60 画布像素（≈11~15 米）；
    按旧口径 px=y, py=SIZE-x 转置 → 相差 1532~2319 像素（≈400~600 米），全错。
  旧代码（含 APbetterMap/bsm/sparkle.py）的 px=y, py=SIZE-x 是错的：
  它假设"日志 x = 地图 lat"，而日志 x 实际是画布 x。本模块已按实测口径直接读日志。
"""
from __future__ import annotations

import os
import sys
import json
import math
import time
import logging

import numpy as np

import map_home

# ★ 2026-12-08 老板铁律（REQUIREMENTS 〇I）：地图源码与数据全部内置在
#   fly_sweep/mapcore/，不再引用外部 AP 机理目录。AP_ROOT 名字保留只为兼容旧引用，
#   值已指向内置内核根。
AP_ROOT = map_home.MAP_CORE
FLY_DIR = os.path.dirname(os.path.abspath(__file__))
ICON_PATH = os.path.join(FLY_DIR, "assets", "flash_icon_hd.png")
ICON_ALPHA_PATH = os.path.join(FLY_DIR, "assets", "flash_icon_alpha.png")   # 抠背景后的透明版
STATE_PATH = os.path.join(FLY_DIR, "marks", "sparkle_state.json")
LOG_PATH = os.path.join(FLY_DIR, "marks", "sparkle_log.jsonl")
# 2026-12-08 老板「地图上标的闪光还是昨天的数据」根因：
# v25 开了轨迹模式后，sparkle_watch._tick_inner() 一旦有 sparkle_track，
# 命中就只喂轨迹（feed），轨迹闭合后 return 掉，**不再调用 Recorder.add()**
# → sparkle_log.jsonl 从 2026-12-04 09:06 起就没再写过一个点（实测文件 mtime 停在那）。
# 而轨迹点全在 sparkle_tracks.jsonl（12-04~12-07 共 254 条）。地图只读 log，所以永远显示旧数据。
# 这里把轨迹的"发现位置"（path[0] 世界坐标）也当闪光点数据源，两路合并去重。
TRACKS_PATH = os.path.join(FLY_DIR, "marks", "sparkle_tracks.jsonl")
# 2026-12-08 17:1x 老板：「把半径 100m 范围内的紫色 UI 图标合并为一个」。
# 旧口径按 TRACK_MERGE_PX=60 / LIVE_MERGE_PX=80 画布单位并点，60 单位只有 18m ——
# 站在同一个闪光精灵旁边走两步、UI 一闪一闪，就会被记成好几个点，地图上一片图标其实是同一处闪光。
# AP 画布 8192 单位 = 2500m（标定见 build_map_bound.py::M_PER_UNIT，368 个 POI 残差 0），
# 故 100m = 100 / 0.30518 = 327.68 画布单位。判据用**圆形距离**，不再用 60/80 的方形角判。
M_PER_UNIT = 2500.0 / 8192.0     # 0.30518 m / 画布单位
MERGE_RADIUS_M = 100.0           # 老板口径：100m 内算同一处闪光
MERGE_RADIUS_PX = MERGE_RADIUS_M / M_PER_UNIT   # 327.68 画布单位
TRACK_MERGE_PX = MERGE_RADIUS_PX  # 旧名保留（兼容外部脚本），口径已统一到 100m
# 第三路数据源：助手 UI 现场探测（老板第 4 问「站在闪光边上地图不更新」）。
# sparkle_log/sparkle_tracks 都只在 fly_sweep 飞行采样时才写，今天挂 ALAS 没有任何采样进程，
# 地图自然永远停在 12-07 的旧点。UI 雷达自己抓帧检测到命中就按行 append 这里，见
# 助手界面.pyw::_live_worker()。注意不能写 sparkle_log.jsonl —— 那个文件被
# Recorder._flush() 整份覆盖，外部 append 会被下一次 flush 抹掉。
LIVE_PATH = os.path.join(FLY_DIR, "marks", "sparkle_live.jsonl")
LIVE_MERGE_PX = MERGE_RADIUS_PX   # 与轨迹/日志同一 100m 口径，见上方 MERGE_RADIUS_PX

# ★ F238（2026-12-10 老板「UI 助手第二章的地图，把 boss 点标注成闪光星彩图标了」）：
#   星彩图标是 34px 的透明爱心，930px 宽的全图视图下一个图标就盖住约 45.7m 地面；
#   实测 fls（= 第二章 / 弗利斯城邦 / tc-101000）今日 3 个星彩落点距「地区首领」
#   只有 2.78m / 9.46m / 14.86m，而距真正的官方「闪光调查点」却有
#   150.9m / 270.5m / 543.2m —— 说明那不是星彩，是 boss 身边的东西被识别成星彩后，
#   整颗爱心贴在了 boss 头上（离线复跑 17 帧 boss 现场帧 + 7 张全图截图，判据 0 命中，
#   所以不是"boss 图标被识别成星彩"，是"落点压在了 boss 上"）。
#   boss / 关键 POI 的点位绝不能被星彩图标顶掉：落在保护圈内的一律不画，只计数不落图。
POI_GUARD_M = 30.0                       # 星彩落点与 boss/POI 的最小保护距离（米，≈一个图标半径）
POI_GUARD_PX = POI_GUARD_M / M_PER_UNIT  # 98.3 画布单位
POI_GUARD_CATS = ("地区首领",)            # 必须保护的 POI 类目（mapcore/bsm/poi 的 category）
POI_GUARD_EXEMPT_CATS = ("闪光调查点",)    # 星彩本来就该待在这些点位旁，不能当保护对象

# ★ F270（2026-12-13 老板「1477,3142 那个闪光点是错的」「狼嚎平原三个点实际上是一个」）：
#   三条记录路径（log / track / live）记的都是「**玩家当时的站位**」，不是闪光本身的位置：
#   现场探测是「画面里看到紫色闪光图标 → 记账」，人在百米外也能看到图标，于是同一次闪光
#   被记成好几个相距几十上百米的点（狼嚎平原）。实测 82 条 UI 记录里 68 条离官方
#   「闪光调查点」不到 60m（中位 46m），说明记录本身方向是对的，只是带着「人-闪光」的站位误差。
#   游戏里闪光只可能出现在官方「闪光调查点」上，所以登记口径应改成：
#   只要周围 SPARKLE_ANCHOR_M 内有「闪光调查点」，就把这条记录**吸附到那个点位**，
#   同一 POI 天然合并成一个图标，位置也用 POI 的精确坐标，不再带站位误差。
SPARKLE_ANCHOR_M = 150.0                    # 吸附半径（米）：玩家站位离闪光点最远按 150m 算
SPARKLE_ANCHOR_PX = SPARKLE_ANCHOR_M / M_PER_UNIT
# ★ F274（2026-12-13）：只认名字以「闪光调查点」开头的 POI 当吸附目标。
#   fls 索引的 category='闪光调查点' 里混了 stone1~4（不是调查点），历史吸附把它们
#   当目标，是「实地没有的点」的来源之一。空串=不过滤（回退口径）。
SPARKLE_ANCHOR_NAME = "闪光调查点"
#   开关：默认开启；要让地图重新按原始记录位置画，设环境变量 FLY_SPARKLE_ANCHOR=0 即可。
#   注意只影响「显示层」，marks/sparkle_*.jsonl 里的原始坐标一条不改，随时可回退。
SPARKLE_ANCHOR_ON = (os.environ.get("FLY_SPARKLE_ANCHOR", "1") or "1").strip() not in ("0", "false", "False", "off")

# ★ F271（2026-12-13 老板「1477,3142 那个闪光点是错的，修复它」）：
#   F270 把记录吸附到最近调查点，只能修「十几米的站位偏差」，治不了「这条记录本身就不该存在」。
#   实测 82 条 UI 现场探测到最近调查点的距离：中位 14.2m / P75 31.7m / P90 154m —— 绝大多数
#   就是贴着调查点登记的，而 `2026-12-13 04:06:39 (1476.7,3142.2)`（score 0.877，和 12-09
#   09:00:18 那条相距 4.6m）离最近调查点 140.8m，属离群记录：像素判断把别的紫色图标当成了
#   闪光，再用当时的玩家站位落了账。这类点若靠 F270 吸附，会被强行拽到 140m 外的调查点上，
#   反而画出「不是发现地」的错点。
#   所以给 UI 现场探测加一道**站位可信闸**：吸附半径收到 SPARKLE_LIVE_GAP_M，吸附不上就
#   判定「这条记录定不了位」，不画、不参与合并，只计数（明细见 sparkle_live_dropped()）。
#   只影响显示层，marks/sparkle_live.jsonl 一行不改；FLY_SPARKLE_GATE=0 可整体回退。
SPARKLE_LIVE_GAP_M = 60.0                       # UI 现场探测允许的最大站位误差（米）
SPARKLE_LIVE_GAP_PX = SPARKLE_LIVE_GAP_M / M_PER_UNIT
SPARKLE_LIVE_GATE_ON = (os.environ.get("FLY_SPARKLE_GATE", "1") or "1").strip() not in ("0", "false", "False", "off")
# ★ F274（2026-12-13）：坐标不再被吸附替换后，F271 那道「必须吸附到 60m 内调查点才出点」
#   就变成了新的误杀 —— 实测老板在弗利斯看到的闪光 UI 落在 (2842~2846,5122~5180)，
#   离最近 fls 官方调查点 122m（调查点集本身不全），15 条真实记录被整批丢空，
#   屏幕上「第二张图还是没点」。改判据：不看它离调查点多远，看它**是否持续存在**。
#   老板原话「闪光 UI 标记在精灵边上，精灵会跑所以 UI 会飘，人物也在高速移动，
#   UI 图标在屏幕中飘得比较快，下面数字字符快速变动」—— 真闪光是持续的一片，
#   误判多是单帧蹦一下。故要求同图 ±SPARKLE_LIVE_CONSIST_M 内至少有
#   SPARKLE_LIVE_MIN_HITS 条记录（含自己）才上图。
SPARKLE_LIVE_CONSIST_M = 40.0
SPARKLE_LIVE_CONSIST_PX = SPARKLE_LIVE_CONSIST_M / M_PER_UNIT
try:
    SPARKLE_LIVE_MIN_HITS = max(1, int(os.environ.get("FLY_SPARKLE_MIN_HITS", "2") or 2))
except (TypeError, ValueError):
    SPARKLE_LIVE_MIN_HITS = 2

# --- 2026-12-13 F272：轨迹质量闸（显示层）---
#   老板点名 (5060,2334) 也是假坐标。取证该点来自轨迹 T512：score=0.89、moved_m=0.0、
#   4 帧坐标完全一致、heading 全 0 —— 属"检测分不高、却原地不动"的模板误报。
#   注意不能用 gap 判它：帝那图姆等区域没有调查点数据，真点 gap 同样 400m+，
#   而全量 266 条轨迹里 gap>60m 占 82.3%、中位 201.5m，gap 闸在轨迹段会误杀一片。
#   故按检测质量判：低分 + 零位移 => 不画、只计数（明细见 sparkle_track_dropped()）。
#   只影响显示层，marks/sparkle_tracks.jsonl 一行不改；FLY_SPARKLE_TRACK_Q=0 可整体回退。
SPARKLE_TRACK_SCORE_MIN = 0.93                  # 与 sparkle_judge.TPL_PASS2 同口径
SPARKLE_TRACK_STATIC_M = 1.0                    # 位移小于 1m 视为坐标冻结
SPARKLE_TRACK_QUALITY_ON = (os.environ.get("FLY_SPARKLE_TRACK_Q", "1") or "1").strip() not in ("0", "false", "False", "off")

if AP_ROOT not in sys.path:
    sys.path.insert(0, AP_ROOT)


def _patch_itertools():
    """Python 3.11 没有 itertools.batched（3.12 才加），而 AP 的 bsm 模块用了它。

    2026-12-08 真双击复现：启动器可能选中 Marvis runtime 的 python311（PATH 上的
    python.exe 就是它），此时 `import embed_map` 报
    `ImportError: cannot import name 'batched' from 'itertools'`，地图页就显示
    "AP 纯模块不可用" —— 用户看到的就是"双击打开提示 AP 不可用"。
    这里在 import bsm 之前补一个等价实现（3.12 语义：batched(iterable, n) 返回长度为
    n 的元组批次，末尾不足 n 也照样给出），任何 3.11 解释器都能跑。
    """
    import itertools
    if hasattr(itertools, "batched"):
        return


    def batched(iterable, n, *, strict=False):
        if n < 1:
            raise ValueError("n must be at least one")
        it = iter(iterable)
        while True:
            batch = tuple(itertools.islice(it, n))
            if not batch:
                return
            if strict and len(batch) != n:
                raise ValueError("batched(): incomplete batch")
            yield batch

    itertools.batched = batched


_patch_itertools()

try:
    import bsm.mapdata as _mapdata
    import bsm.explore as _explore
    import bsm.poi as _poi
    import bsm.render as _render
    import bsm.sparkle as _sparkle
    IMPORT_ERROR = None
except Exception as _e:                                   # pragma: no cover
    _mapdata = _explore = _poi = _render = _sparkle = None
    IMPORT_ERROR = "%s: %s" % (type(_e).__name__, _e)

from PIL import Image, ImageDraw, ImageFont

SIZE = 8192                # AP 画布边长
CLUSTER_PX = 30.0          # 屏幕上多少像素内的闪光并成一簇（2026-12-08 由 20 提到 30：
                           # 之前 7 个簇挤在 26x57px 里互相压住，图上只剩一小团淡紫，老板看不见）
ICON_BASE = 34             # 单点图标基准尺寸（18→26→34，实测 26 在整图 fit 下仍不醒目）
ICON_MAX = 60              # 大簇图标上限
FLASH_GLOW = (150, 60, 255)   # 闪光光晕：高饱和紫罗兰（老板口径「紫色闪光」）
SOFT_ALPHA = 0.74             # ★F308 半透明虚标的整体不透明度（原 0.42 被老板判「太透」）
# ★ F405（2026-12-24 老板第 5 问）：「闪光图标下面的数字超出 100m，也就是 4 个字符后，
#   虚标的颜色进一步减淡，150m 几乎看不见，这样我能通过虚标的范围更直观地目测闪光离得多远」。
#   主档位用**现场记录的真实距离 gap_m**（玩家→目标，米），因为 UI 字符数被字形切碎后
#   与距离会脱钩（实测 fls 3850,4434 gap_m=134 只数到 3 个字形，按字符分档就不减淡了）。
#   距离档：<=100m 保持 0.74 原状；100~150m 压到 0.18；>150m 压到 0.10「几乎看不见」。
#   无 gap_m 的老记录退化用 UI 字符数：3 字符(10~99m)=0.74、4 字符=0.18、5+ 字符=0.10。
#   非虚标（v=1 小地图已确认的精确标）一律不透明，不受本表影响。
#   调参：FLY_SOFT_DIST="100:0.74,150:0.18,99999:0.10"（键=距离上限米，值=不透明度）
#        FLY_SOFT_TIERS="3:0.74,4:0.18,5:0.10"（键=字符数下限，值=不透明度）
SOFT_DIST_DEFAULT = "100:0.74,150:0.18,99999:0.10"
SOFT_TIERS_DEFAULT = "3:0.74,4:0.18,5:0.10"


def _soft_tiers():
    """解析 SOFT_ALPHA 字符数分档表 [(len_lower, alpha), ...]，按 len 升序。异常时退化为单档。"""
    raw = os.environ.get("FLY_SOFT_TIERS", SOFT_TIERS_DEFAULT)
    out = []
    for seg in str(raw).split(","):
        seg = seg.strip()
        if not seg or ":" not in seg:
            continue
        try:
            k, v = seg.split(":", 1)
            out.append((int(float(k)), max(0.02, min(1.0, float(v)))))
        except Exception:
            continue
    if not out:
        return [(0, SOFT_ALPHA)]
    out.sort(key=lambda t: t[0])
    return out


def _soft_dist():
    """解析距离分档表 [(dist_upper_m, alpha), ...]，按米升序。"""
    raw = os.environ.get("FLY_SOFT_DIST", SOFT_DIST_DEFAULT)
    out = []
    for seg in str(raw).split(","):
        seg = seg.strip()
        if not seg or ":" not in seg:
            continue
        try:
            k, v = seg.split(":", 1)
            out.append((float(k), max(0.02, min(1.0, float(v)))))
        except Exception:
            continue
    if not out:
        return [(99999.0, SOFT_ALPHA)]
    out.sort(key=lambda t: t[0])
    return out


SOFT_TIERS = _soft_tiers()
SOFT_DIST = _soft_dist()


def soft_alpha_for(dd_len=0, gap_m=None):
    """★ F405：取虚标不透明度。优先按真实距离 gap_m 分档，缺失时按 UI 字符数分档。"""
    try:
        g = float(gap_m) if gap_m is not None else None
    except (TypeError, ValueError):
        g = None
    if g is not None and g >= 0:
        a = SOFT_DIST[-1][1]
        for lim, v in SOFT_DIST:
            if g <= lim:
                a = v
                break
        return a
    try:
        n = int(dd_len or 0)
    except Exception:
        n = 0
    if n <= 0:
        return SOFT_TIERS[0][1]
    a = SOFT_TIERS[0][1]
    for k, v in SOFT_TIERS:
        if n >= k:
            a = v
        else:
            break
    return a
FLASH_RING = (232, 176, 255)  # 闪光外环：亮紫
# 传送点（老板 2026-12-08：「把所有传送点位置的小图标和名字放入地图」）
# 只取这三类，不能把 150~200 个「出生与传送落点」全画上，否则图标爆炸。
TELEPORT_CATS = ("传送设施", "传送点", "星脉节点")
TELEPORT_COLOR = (86, 200, 255)   # 青色，与紫色闪光明显区分
TELEPORT_LABEL_MIN_ZOOM = 0.0     # 名字标签最低缩放下限（0=任何缩放都标）
FONT_CANDIDATES = [
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
]

_icon_cache = {}
_font_cache = {}


def _font(size):
    size = max(9, int(size))
    if size in _font_cache:
        return _font_cache[size]
    f = None
    for p in FONT_CANDIDATES:
        if os.path.isfile(p):
            try:
                f = ImageFont.truetype(p, size)
                break
            except Exception:
                f = None
    if f is None:
        f = ImageFont.load_default()
    _font_cache[size] = f
    return f


def _build_alpha_icon():
    """把老板给的 flash_icon_hd.png 抠成透明底，只留中间那个图案（第 3 问）。

    素材实测：60x46 RGB，没有 alpha 通道，背景是模糊渐变的暗蓝绿叶色 + 噪点
    （不是纯色，所以"四角取一个中位色做色差"会残留右上角一块）。最终做法：
      1) 亮度+饱和度初筛图案（背景 V 60~130，图案 V 140~253）；
      2) 从四角/四边中点 floodfill 判背景（容差 50），但亮度 > 155 的像素不判背景，
         避免把图案亮部吃掉 → 右上角那块亮背景因此被正确剔掉；
      3) 形态学开运算去孤立噪点，外扩 1px 把图案边缘暗部包住，再高斯羽化 0.6；
      4) 裁掉四周全透明像素。
    结果落 assets/flash_icon_alpha.png，第二次启动直接复用（原图 mtime 变了才重建）。
    """
    try:
        import numpy as np
        from PIL import ImageFilter, ImageDraw as _IDraw
    except Exception:
        return None
    src = Image.open(ICON_PATH).convert("RGB")
    w, h = src.size
    arr = np.asarray(src).astype(np.int16)
    v = arr.max(axis=2)
    sat = v - arr.min(axis=2)
    core = (v >= 140) | ((v >= 118) & (sat >= 22))
    fg = Image.fromarray((core * 255).astype(np.uint8), "L")
    fg = fg.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(3))
    work = src.copy()
    sent = (255, 0, 255)
    for seed in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1),
                 (w // 2, 0), (w // 2, h - 1), (0, h // 2), (w - 1, h // 2)):
        try:
            _IDraw.floodfill(work, seed, sent, thresh=50)
        except Exception:
            pass
    flood = np.all(np.asarray(work) == np.array(sent, np.uint8), axis=2)
    bg = flood & (v <= 155)
    mask = (np.asarray(fg) > 128) & (~bg)
    mi = Image.fromarray((mask * 255).astype(np.uint8), "L")
    mi = mi.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.MinFilter(3))
    mi = mi.filter(ImageFilter.GaussianBlur(0.6))
    out = src.convert("RGBA")
    out.putalpha(mi)
    bbox = out.getbbox()
    if bbox:
        out = out.crop(bbox)
    try:
        out.save(ICON_ALPHA_PATH)
    except Exception:
        pass
    return out


_ALPHA_SRC = {"stamp": None, "img": None}


def _icon(size):
    """按尺寸取透明底闪光图标（只要中间图案），换尺寸才重建。"""
    size = max(10, int(round(size)))
    if size in _icon_cache:
        return _icon_cache[size]
    if not os.path.isfile(ICON_PATH):
        _icon_cache[size] = None
        return None
    base = None
    try:
        stamp = os.stat(ICON_PATH).st_mtime_ns
        if _ALPHA_SRC["stamp"] != stamp or _ALPHA_SRC["img"] is None:
            img = None
            if os.path.isfile(ICON_ALPHA_PATH):
                try:
                    if os.stat(ICON_ALPHA_PATH).st_mtime_ns >= stamp:
                        img = Image.open(ICON_ALPHA_PATH).convert("RGBA")
                except Exception:
                    img = None
            if img is None:
                img = _build_alpha_icon()
            _ALPHA_SRC["stamp"], _ALPHA_SRC["img"] = stamp, img
        base = _ALPHA_SRC["img"]
    except Exception:
        base = None
    if base is None:
        _icon_cache[size] = None
        return None
    try:
        bw, bh = base.size
        k = size / float(max(bw, bh))
        im = base.resize((max(1, int(round(bw * k))), max(1, int(round(bh * k)))),
                         Image.LANCZOS)
    except Exception:
        im = None
    _icon_cache[size] = im
    return im


def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            return json.load(f)
    except Exception:
        return None


# ---------------------------------------------------------------- 闪光日志（助手自读）
# 老板第 4 问「上面标的闪光还是昨天的数据，今天我站在闪光边上地图没更新」拆成两块：
#   ① 位置对不对：旧代码把日志 (x,y) 当 lat/lng 转置，画到了错误位置（实测差 400~600 米）；
#      → 这里直接按画布坐标读，见文件头实测说明。
#   ② 会不会自动更新：地图页此前只在切页签/点按钮时读一次，日志更新了也不重画；
#      → 这里给 reload_sparkles()（按 mtime 增量重载）+ 助手侧 1s 定时重绘。
DAY_CUT_HOUR = 4                    # 日分界，与 sparkle_state / apm_day_clear 一致
STATE_CELL_DEFAULT = 20
_SP_CACHE = {"log": None, "rows": [], "state": None, "keys": frozenset(),
             "cell": STATE_CELL_DEFAULT, "log_mtime": 0.0}


def _game_day(now=None):
    """扫图日：往前推 4 小时取日期（每天 04:00 翻篇）。"""
    import datetime
    now = now or datetime.datetime.now()
    return (now - datetime.timedelta(hours=DAY_CUT_HOUR)).strftime("%Y-%m-%d")


def _game_day_of(moment):
    """把 'YYYY-MM-DD HH:MM:SS' 转成它所属的扫图日（04:00 日界）。解析不了返回 ''。"""
    import datetime
    s = (moment or "").strip()
    if len(s) < 16:
        return ""
    try:
        dt = datetime.datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return ""
    return (dt - datetime.timedelta(hours=DAY_CUT_HOUR)).strftime("%Y-%m-%d")


def _state_key(x, y, cell=None):
    c = cell or _SP_CACHE.get("cell") or STATE_CELL_DEFAULT
    try:
        return "%d,%d" % (int(round(float(x) / c)), int(round(float(y) / c)))
    except (TypeError, ValueError):
        return ""


def sparkle_rows():
    """读 sparkle_log.jsonl → [(region, t, x, y)]，按 (mtime_ns, size) 缓存。"""
    try:
        st = os.stat(LOG_PATH)
        stamp = (st.st_mtime_ns, st.st_size)
        _SP_CACHE["log_mtime"] = st.st_mtime
    except OSError:
        _SP_CACHE["log"] = None
        _SP_CACHE["rows"] = []
        _SP_CACHE["log_mtime"] = 0.0
        return []
    if stamp == _SP_CACHE["log"]:
        return _SP_CACHE["rows"]
    rows = []
    try:
        with open(LOG_PATH, "r", encoding="utf-8-sig", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    it = json.loads(line)
                    x = float(it["x"])
                    y = float(it["y"])
                except Exception:
                    continue
                rows.append((str(it.get("region") or ""), str(it.get("t") or ""), x, y))
    except OSError:
        rows = []
    _SP_CACHE["log"] = stamp
    _SP_CACHE["rows"] = rows
    return rows


def track_rows():
    """读 sparkle_tracks.jsonl → [(t, x, y, dup, region)]，取每条轨迹的发现位置（path[0]）。

    轨迹记录字段：id / t0 / t1 / path[[x,y,heading],...] / hits / dup / region …
    坐标是 AP 画布坐标（与 sparkle_log 同口径，已是 8192 尺度）。
    ★ F273（2026-12-13）：F273 起轨迹带 region（发现时所在大地图）。历史记录没这个字段，
    返回空串，由显示层按 xysg 兜底 —— 与日志里 region=None 的处理一致。
    """
    try:
        st = os.stat(TRACKS_PATH)
        stamp = (st.st_mtime_ns, st.st_size)
        _SP_CACHE["tracks_mtime"] = st.st_mtime
    except OSError:
        _SP_CACHE["tracks"] = None
        _SP_CACHE["trows"] = []
        _SP_CACHE["tdrop"] = []
        _SP_CACHE["tracks_mtime"] = 0.0
        return []
    if stamp == _SP_CACHE.get("tracks"):
        return _SP_CACHE.get("trows") or []
    trows = []
    tdrop = []
    try:
        with open(TRACKS_PATH, "r", encoding="utf-8-sig", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    it = json.loads(line)
                    path = it.get("path") or []
                    if not path:
                        continue
                    x = float(path[0][0])
                    y = float(path[0][1])
                except Exception:
                    continue
                # ★ F272：轨迹质量闸（显示层，不动原始 jsonl）
                #   现场取证 T512 (5060,2334)：score=0.89、moved_m=0.0、4 帧坐标完全一致、
                #   heading 全 0，是"低分 + 坐标冻结"的模板误报。这类点 gap 可达 508m，
                #   但 gap 闸不能用来判它（帝那图姆等区域本身没有调查点数据，真点 gap 也大），
                #   所以按检测质量判：低分且完全没位移 => 不画只计数。
                _sc, _mv = 0.0, 0.0
                try:
                    _sc = float(it.get("score") or 0.0)
                    _mv = float(it.get("moved_m") or 0.0)
                except (TypeError, ValueError):
                    pass
                if SPARKLE_TRACK_QUALITY_ON and _sc < SPARKLE_TRACK_SCORE_MIN and _mv < SPARKLE_TRACK_STATIC_M:
                    tdrop.append({"t": str(it.get("t0") or ""), "x": round(x, 1), "y": round(y, 1),
                                  "score": round(_sc, 3), "moved": round(_mv, 1),
                                  "id": it.get("id"), "src": "track"})
                    continue
                trows.append((str(it.get("t0") or ""), x, y, int(it.get("dup") or 0),
                              str(it.get("region") or "")))
    except OSError:
        trows = []
    _SP_CACHE["tracks"] = stamp
    _SP_CACHE["trows"] = trows
    _SP_CACHE["tdrop"] = tdrop
    return trows


def live_rows():
    """读 sparkle_live.jsonl（助手 UI 现场探测写入）→ [(t, x, y, region)]，按 mtime+size 增量。"""
    try:
        st = os.stat(LIVE_PATH)
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        _SP_CACHE["live"] = None
        _SP_CACHE["lrows"] = []
        return []
    if stamp == _SP_CACHE.get("live"):
        return _SP_CACHE.get("lrows") or []
    lrows = []
    try:
        with open(LIVE_PATH, "r", encoding="utf-8-sig", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    it = json.loads(line)
                    lrows.append((str(it.get("t") or ""), float(it["x"]), float(it["y"]),
                                  str(it.get("region") or "")))
                except Exception:
                    continue
    except OSError:
        lrows = []
    _SP_CACHE["live"] = stamp
    _SP_CACHE["lrows"] = lrows
    return lrows


def live_rows_ex():
    """读 sparkle_live.jsonl → [dict]（字段原样保留，给 F292 合并/统计用）。

    与 live_rows() 的区别：live_rows 返回定长 4 元组、被外部按位置解包，
    这里**不改它**，另给一个不破坏既有调用方的全字段版本。
    """
    out = []
    try:
        with open(LIVE_PATH, "r", encoding="utf-8-sig", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    it = json.loads(line)
                except Exception:
                    continue
                if isinstance(it, dict):
                    out.append(it)
    except OSError:
        return []
    return out


def merge_live_candidates(cx, cy, region="", radius_m=None, day_only=True):
    """★ F292（2026-12-16 老板口径）：小地图看到标记 → 把圈内候选全部合并成一个已验标记。

    老板原话：「有小地图标记就把圈内的标记全部合并进去」「合并半径 100m」
            「两个相邻精灵并成一个没什么问题，真人飞过去不管几个都是抓，
              重点是这地方有没有闪光精灵」。

    行为：
      - 半径内、同图、**v != 1**（还没被小地图确认过）的行，坐标统一改写为 (cx, cy)，
        v=1、src="mm"，原坐标存进 x0/y0 供追溯；
      - 半径外的行、已验行、非当天行，一律原样不动（不篡改历史账本）；
      - 改写前先把整理个 sparkle_live.jsonl 备份成 `sparkle_live.jsonl.bak_F292_<ts>`，
        再写临时文件 + os.replace 原子替换，避免半截文件。
    返回 {"merged": 合并条数, "cand": 半径内候选数, "bak": 备份路径或空, "radius_m": 半径}
    """
    r_m = float(radius_m if radius_m is not None else MERGE_RADIUS_M)
    r_px = r_m / M_PER_UNIT
    try:
        cx = float(cx)
        cy = float(cy)
    except (TypeError, ValueError):
        return {"merged": 0, "cand": 0, "bak": "", "radius_m": r_m}
    rows = live_rows_ex()
    if not rows:
        return {"merged": 0, "cand": 0, "bak": "", "radius_m": r_m}
    cur = _game_day()
    hit = 0
    merged = 0
    bak = ""
    for it in rows:
        try:
            x, y = float(it["x"]), float(it["y"])
        except (KeyError, TypeError, ValueError):
            continue
        if math.hypot(x - cx, y - cy) > r_px:
            continue
        r = region_by_xy(x, y, rec=str(it.get("region") or ""))
        if region and r and r != region:
            continue
        if region and not r:
            continue
        hit += 1
        try:
            if int(it.get("v", 0)) == 1:
                continue
        except (TypeError, ValueError):
            pass
        if day_only:
            gd = _game_day_of(str(it.get("t") or ""))
            if gd and gd != cur:
                continue
        if not bak:
            try:
                import shutil as _sh
                bak = LIVE_PATH + ".bak_F292_" + time.strftime("%Y%m%d_%H%M%S")
                _sh.copyfile(LIVE_PATH, bak)
            except (OSError, IOError):
                bak = ""
        if "x0" not in it:
            it["x0"] = it.get("x")
        if "y0" not in it:
            it["y0"] = it.get("y")
        it["x"] = round(cx, 1)
        it["y"] = round(cy, 1)
        it["v"] = 1
        it["src"] = "mm"
        it["mr"] = round(r_m, 1)
        merged += 1
    if merged:
        tmp = LIVE_PATH + ".tmp_F292"
        try:
            d = os.path.dirname(LIVE_PATH)
            if d and not os.path.isdir(d):
                os.makedirs(d, exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                for it in rows:
                    f.write(json.dumps(it, ensure_ascii=False) + "\n")
            os.replace(tmp, LIVE_PATH)
            _SP_CACHE["live"] = None
        except (OSError, IOError):
            try:
                if os.path.isfile(tmp):
                    os.remove(tmp)
            except OSError:
                pass
            merged = 0
    return {"merged": merged, "cand": hit, "bak": bak, "radius_m": r_m}


def live_append(x, y, region="", tag="ui", score=None, dd=None,
                v=None, src=None, conf_m=None, obs_x=None, obs_y=None,
                x0=None, y0=None, az=None, extra=None):
    """助手 UI 现场探测命中时追加一行（append，不覆盖别人）。返回是否写入成功。

    ★ F271（2026-12-13）：落账时顺手把「该点到最近闪光调查点的距离」写成 gap_m，
    以后每条记录自带可定位证据 —— 到底是真贴着调查点发现的，还是像素误判 + 站位偏移，
    看 gap_m 一眼就能判（实测正常记录中位 14.2m，1477,3142 那条 140.8m）。
    只加字段，不改判定；显示层要不要画由 sparkle_canvas_points 的站位闸决定。
    """
    rec = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "x": round(float(x), 1),
           "y": round(float(y), 1), "region": region or "", "tag": tag}
    if score is not None:
        try:
            rec["score"] = round(float(score), 3)
        except (TypeError, ValueError):
            pass
    # ★ F272（老板建议）：闪光 UI 出现时图标后面必然有白色距离数值。
    #   落账时把检测到的数值行长度写成 dd，攒够现场真样本后用来自动区分真闪光与纹理误报。
    #   只加字段，不改判定。
    if dd is not None:
        try:
            rec["dd"] = int(dd)
        except (TypeError, ValueError):
            pass
    # ★ F292（2026-12-16 老板口径）：两级标记。
    #   v=0 候选（3D UI 只见，半透明虚标，位置是屏幕偏角估计，带 conf_m 误差）
    #   v=1 已验（小地图读到蓝环，坐标由小地图反算，可作为精确标）
    #   src: ui3d / mm      conf_m: 估计误差（米）      obs_x/obs_y: 观测时玩家位置
    #   x0/y0: 合并前原始坐标（保留追溯，老板要求可回查）
    if v is not None:
        try:
            rec["v"] = int(v)
        except (TypeError, ValueError):
            pass
    if src:
        rec["src"] = str(src)
    # ★ F382（2026-12-23 老板口径）：拿不到真实距离时，虚标落「玩家位置 + 方位角 az」，
    #   az = 世界方位角（度，0=北，顺时针），只表达方向，不表达距离。
    if az is not None:
        try:
            rec["az"] = round(float(az), 1)
        except (TypeError, ValueError):
            pass
    if conf_m is not None:
        try:
            rec["conf_m"] = round(float(conf_m), 1)
        except (TypeError, ValueError):
            pass
    for _k, _val in (("obs_x", obs_x), ("obs_y", obs_y),
                     ("x0", x0), ("y0", y0)):
        if _val is not None:
            try:
                rec[_k] = round(float(_val), 1)
            except (TypeError, ValueError):
                pass
    # ★ F420（2026-12-24 对照测试）：附加对照字段（如 dist_ocr / dist_conf / dist_why）。
    #   只往记录里加字段，不改落点、不改判定、不影响任何读账逻辑。
    if extra:
        try:
            for _k2, _v2 in dict(extra).items():
                if _v2 is not None:
                    rec[str(_k2)] = _v2
        except (TypeError, ValueError):
            pass
    try:
        _g = _sparkle_nearest_anchor_m(region or "xysg", float(x), float(y))
        if _g is not None:
            rec["gap_m"] = round(_g, 1)
    except Exception:
        pass
    try:
        d = os.path.dirname(LIVE_PATH)
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        with open(LIVE_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        return False
    _SP_CACHE["live"] = None        # 强制下次重读
    return True


# ---------------------------------------------------------------- 实时黄层（老板 2026-12-08）
# 老板：「角色飞行后周围没有黄色图层，map 里黄色代表扫图区域」。
# 根因：黄色涂抹层只有 APbetterMap.exe 自己实时涂（bsm/explore.py），它没在跑，
#       user.json 里就只剩 12-08 早上那次留下的 fls 数据；助手的地图只读 user.json，
#       所以助手再飞、再定位也不会长出新的黄色 —— 跟闪光的毛病同源。
# 口径：助手自己按定位坐标涂，每个定位点按「该区扫描半径」画一段（与 AP 同款
#       ExploreGrid.mark/scan_radius，CELL=16，画布坐标口径），存本地
#       marks/explore_live.json，渲染时与 AP 的 user.json 黄层 OR 合并。
#       04:00 日界：文件里带 day，跨日即当空黄层（与 user.json 的 explore_day 同口径）。
LIVE_CELLS_PATH = os.path.join(FLY_DIR, "marks", "explore_live.json")
LIVE_CELLS_SAVE_SEC = 5.0        # 落盘节流：内存里立即生效，磁盘 5 秒一次
_LIVE_MEM = {"day": None, "grids": {}, "last_save": 0.0}
_LIVE_STAMP = {}                 # F336：region -> 读入时用的 (mtime_ns, size)


def _live_cells_raw():
    d = _read_json(LIVE_CELLS_PATH)
    return d if isinstance(d, dict) else {}


def _live_file_stamp():
    """F336：黄层文件的 (mtime_ns, size)；读不到返回 None。"""
    try:
        st = os.stat(LIVE_CELLS_PATH)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def _live_grid(region, reload=False):
    """取该区的内存工作副本 ExploreGrid；跨 04:00 自动换空网格。

    ★ F336（2026-12-18）reload=True：给「只读方」用（fly_sweep 子进程）。

    病根：本函数首版「有内存就 return」，于是一个从 11:58 起跑的长命进程，
    整轮都拿着启动那版黄层做判据 —— 真机 12:05:42/12:13:17/12:25:24/12:31:38
    四次门覆盖完全一字不差（5/12、贡多洛镇 7.8%、护林员之家 0.0%、丰饶谷地 34.21%），
    而同一时刻用当前文件复算是 99.22% / 98.62% / 76.27%。
    黄层本身是好的：写入方只有 UI 进程（助手界面.pyw 的 live_mark_path），
    它每 5 秒落盘一次，文件一直是新的；坏的是读方从不抬头。

    改法：reload=True 时先看文件 (mtime_ns, size)，跟上次读入时不一样才重建该区网格，
    一样就直接用内存（不重复解码）。沿用 F144 闪光日志 reload_sparkles() 的同一口径。
    默认 reload=False —— 写入方 UI 不传，它的内存才是真值：若 UI 也按文件重载，
    会出现「刚涂完 A 已落盘、B 还没落盘 → 重载把 B 冲掉」的窗口。
    """
    today = _game_day()
    if _LIVE_MEM.get("day") != today:
        _LIVE_MEM["day"] = today
        _LIVE_MEM["grids"] = {}
        _LIVE_STAMP.clear()
    g = _LIVE_MEM["grids"].get(region)
    stamp = _live_file_stamp() if reload else None
    if g is not None:
        if not reload:
            return g
        if stamp is not None and _LIVE_STAMP.get(region) == stamp:
            return g                      # 文件没换版，省一次解码
    g = _explore.ExploreGrid()
    d = _live_cells_raw()
    if str(d.get("day") or "") == today:
        enc = (d.get("regions") or {}).get(region)
        if enc:
            try:
                g.merge(enc)
            except Exception:
                pass
    _LIVE_MEM["grids"][region] = g
    if reload:
        _LIVE_STAMP[region] = stamp
    return g


def live_cells(region, reload=False):
    """本地实时黄层 cells（uint8 512×512，0/255）；没有就返回 None。

    reload=True：只读方（fly_sweep）传，文件一换版就重读，判据不再吃启动那一刻的死快照。
    """
    try:
        g = _live_grid(region, reload=reload)
    except Exception:
        return None
    return g.cells if g.cells.any() else None


def live_cells_mark(region, pts, radius_m=None):
    """按画布坐标点涂黄层（同一批点合成一段路，避免一帧一帧断点）。

    pts: [(x, y), ...] 画布坐标，按时间顺序。
    返回是否真的涂上了新格子。
    """
    if not region or not pts:
        return False
    try:
        g = _live_grid(region)
        try:
            r = _explore.scan_radius(region) if radius_m is None else float(radius_m)
        except Exception:
            r = 60.0
        before = int(g.cells.sum())
        # ★ F342：涂黄前先判红线 —— 界外（超出容许余量）的点根本不落格。
        #   这是"红线外一片黄"的源头闸：以前只判 0<=x<=SIZE，自标一漂就整片涂出去。
        _keep = bound_keep_mask(region, int(g.cells.shape[0]))
        prev = None
        for x, y in pts:
            try:
                x, y = float(x), float(y)
            except (TypeError, ValueError):
                continue
            if not (0 <= x <= SIZE and 0 <= y <= SIZE):
                continue
            if _keep is not None:
                _s = int(_keep.shape[0])
                _i = int(y / SIZE * _s)
                _j = int(x / SIZE * _s)
                if not (0 <= _i < _s and 0 <= _j < _s) or not bool(_keep[_i, _j]):
                    prev = None      # 断链：别让线段从界内直穿到界外再连回来
                    continue
            if prev is None:
                g.mark(x, y, r)
            else:
                g.mark_segment(prev, (x, y), r)
            prev = (x, y)
        changed = int(g.cells.sum()) != before
    except Exception:
        return False
    now = time.time()
    if changed and now - float(_LIVE_MEM.get("last_save") or 0) >= LIVE_CELLS_SAVE_SEC:
        live_cells_save()
    return changed


def live_cells_save(force=True):
    """把内存黄层落盘（合并已有内容后再写，绝不丢别的区/别的进程刚写的）。"""
    today = _game_day()
    if _LIVE_MEM.get("day") != today:
        return False
    regions = {}
    for reg, g in (_LIVE_MEM.get("grids") or {}).items():
        try:
            enc = g.export()
        except Exception:
            enc = None
        if enc:
            regions[reg] = enc
    if not regions:
        return False
    rec = {"day": today, "t": time.strftime("%Y-%m-%d %H:%M:%S"), "regions": regions}
    try:
        d = os.path.dirname(LIVE_CELLS_PATH)
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        tmp = LIVE_CELLS_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(rec, f, ensure_ascii=False)
        os.replace(tmp, LIVE_CELLS_PATH)
    except OSError:
        return False
    _LIVE_MEM["last_save"] = time.time()
    return True


def sparkle_hidden():
    """当天 sparkle_state 里「已捕捉/已清空」的 key 集合 + 格子大小（按 mtime 缓存）。"""
    try:
        st = os.stat(STATE_PATH)
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        _SP_CACHE["state"] = None
        _SP_CACHE["keys"] = frozenset()
        return _SP_CACHE["keys"], _SP_CACHE["cell"]
    if stamp == _SP_CACHE["state"]:
        return _SP_CACHE["keys"], _SP_CACHE["cell"]
    raw = _read_json(STATE_PATH)
    keys, cell = frozenset(), STATE_CELL_DEFAULT
    try:
        if isinstance(raw, dict) and raw.get("day") == _game_day():
            cell = int(raw.get("cell") or STATE_CELL_DEFAULT)
            st_map = raw.get("state") or {}
            good = []
            for k, v in st_map.items():
                if isinstance(v, dict):
                    v = v.get("s", v.get("state"))
                if v in ("captured", "cleared", True, 1) and isinstance(k, str):
                    good.append(k)
            keys = frozenset(good)
    except (TypeError, ValueError):
        keys, cell = frozenset(), STATE_CELL_DEFAULT
    _SP_CACHE["state"] = stamp
    _SP_CACHE["keys"] = keys
    _SP_CACHE["cell"] = cell
    return keys, cell


_POI_GUARD_CACHE = {}


def _poi_guard_points(region):
    """★ F238：该图必须保护的 boss/POI 画布坐标 [(name, x, y)]（按 region 缓存一次）。

    数据源直接用地图自己在用的 POI 索引（mapcore/bsm/poi.POIIndex.load），
    坐标口径与星彩点完全相同（8192 画布，y = 8192 - lat），不再引入 tp_truth 那套
    lng/lat 换算，避免两套口径再次错位。
    只保护 POI_GUARD_CATS（boss「地区首领」）；「闪光调查点」本身是星彩的正主，
    放进 POI_GUARD_EXEMPT_CATS 排除，否则真闪光点会被自己的保护圈屏蔽掉。
    """
    reg = region or "xysg"
    if reg in _POI_GUARD_CACHE:
        return _POI_GUARD_CACHE[reg]
    out = []
    try:
        if _poi is not None:
            idx = _poi.POIIndex.load(reg)
            for p in (getattr(idx, "points", []) or []):
                cat = str(getattr(p, "category", "") or "")
                if cat in POI_GUARD_EXEMPT_CATS or cat not in POI_GUARD_CATS:
                    continue
                out.append((str(getattr(p, "name", "") or ""), float(p.x), float(p.y)))
    except Exception:
        out = []
        logging.warning("F238：%s 的 boss 保护点读取失败，本次不做保护圈屏蔽", reg)
    _POI_GUARD_CACHE[reg] = out
    return out


def _poi_guard_hit(region, x, y):
    """★ F238：星彩落点是否压在 boss/POI 保护圈内 → (name, 距离米)，否则 None。

    ★ F239（2026-12-11 老板「UI 地图不会实时更新了」）：整个判定必须自己兜住异常。
      它是 sparkle_canvas_points() 里每个点都要过的闸——一旦 POI 索引读取出问题抛出来，
      星彩链路整轮报废，reload_sparkles()/summary 跟着异常，UI 地图就停在旧帧。
      这里按「判不出就不拦」处理：宁可少挡一个点，也绝不掐断刷新链。
    """
    try:
        best = None
        for nm, px, py in _poi_guard_points(region):
            d = math.hypot(px - x, py - y)
            if d <= POI_GUARD_PX and (best is None or d < best[1]):
                best = (nm, d)
        if best is None:
            return None
        return (best[0], best[1] * M_PER_UNIT)
    except Exception:
        logging.warning("F239：boss 保护圈判定异常，该点按未压 boss 处理", exc_info=True)
        return None


_SP_ANCHOR_CACHE = {}


def _sparkle_anchor_points(region):
    """★ F270：该图所有官方「闪光调查点」的画布坐标 [(name, x, y)]（按 region 缓存一次）。

    与 _poi_guard_points() 同一个 POI 索引、同一坐标口径，只是这里要的正是被保护圈
    豁免掉的那一类（闪光调查点）。
    """
    reg = region or "xysg"
    if reg in _SP_ANCHOR_CACHE:
        return _SP_ANCHOR_CACHE[reg]
    out = []
    try:
        if _poi is not None:
            idx = _poi.POIIndex.load(reg)
            for p in (getattr(idx, "points", []) or []):
                cat = str(getattr(p, "category", "") or "")
                if cat not in POI_GUARD_EXEMPT_CATS:
                    continue
                # ★ F274（2026-12-13 老板「2711,5703 我操控去看了，没有」）：
                #   fls 索引里混了 4 个 stone1~4 的点，category 也是「闪光调查点」
                #   （见 _sparkle_anchor_points('fls')：stone1=(3211.1,5556.8)
                #    stone2=(3046.2,5730.6) stone3=(2916.7,5591.3) stone4=(2711.3,5702.6)）。
                #   它们不是官方调查点，却一直在当吸附目标，把真实记录 2778,5870
                #   拉到 55m 外的 stone4 上，于是地图上凭空多了个实地没有的点。
                #   真调查点命名一律是「闪光调查点*」，这里只认这个前缀。
                _nm = str(getattr(p, "name", "") or "")
                if SPARKLE_ANCHOR_NAME and not _nm.startswith(SPARKLE_ANCHOR_NAME):
                    continue
                out.append((_nm, float(p.x), float(p.y)))
    except Exception:
        out = []
        logging.warning("F270：%s 的闪光调查点读取失败，本轮按原坐标画", reg)
    _SP_ANCHOR_CACHE[reg] = out
    return out


def sparkle_anchor(region, x, y, max_m=None):
    """★ F270：把一条星彩记录锚到最近的官方「闪光调查点」。

    返回 (ax, ay, name, d_m)；SPARKLE_ANCHOR_M 内没有调查点则返回 None（保留原坐标）。
    意义：记录位置是「玩家站位」，而闪光只在调查点上 —— 锚定后同一点位的多条记录
    坐标完全一致，100m 合并自然合成一个图标，也不再出现「点在闪光旁 100m」的错位。

    ★ F271：max_m 可按来源收紧吸附半径（UI 现场探测传 SPARKLE_LIVE_GAP_M），
    吸附不上就当「定位不可信」处理，由调用方决定丢弃。

    和 F239 一样，判不出就不动：异常按未锚定处理，绝不让星彩链路整轮报废。
    """
    try:
        if not SPARKLE_ANCHOR_ON:
            return None
        lim = SPARKLE_ANCHOR_PX if max_m is None else (float(max_m) / M_PER_UNIT)
        best = None
        for nm, px, py in _sparkle_anchor_points(region):
            d = math.hypot(px - x, py - y)
            if d <= lim and (best is None or d < best[1]):
                best = (px, py, nm, d)
        if best is None:
            return None
        return (best[0], best[1], best[2], best[3] * M_PER_UNIT)
    except Exception:
        logging.warning("F270：闪光调查点锚定异常，该点按原坐标画", exc_info=True)
        return None


def _sparkle_nearest_anchor_m(region, x, y):
    """★ F271：该点离最近官方「闪光调查点」多少米（没有调查点或异常返回 None）。

    只用来给丢弃明细/日志提供证据（"这条记录离最近的闪光调查点 140.8m"），
    不参与判定；判定一律走 sparkle_anchor(max_m=...)。
    """
    try:
        best = None
        for _nm, px, py in _sparkle_anchor_points(region or "xysg"):
            d = math.hypot(px - x, py - y)
            if best is None or d < best:
                best = d
        if best is None:
            return None
        return best * M_PER_UNIT
    except Exception:
        return None


def region_by_xy(x, y, fallback="", rec=""):
    """★ F274：判定一条记录属于哪张大地图。**不再跨图比较坐标距离**。

    ★ 为什么推翻 F273 的写法（2026-12-13 老板「都不在一个 XY 轴的地图上啊，太离谱了」）：
      xysg 与 fls 是两张**各自独立坐标系**的底图，都画在 0..SIZE 这一块画布上，
      坐标范围完全重叠（实测 xysg 全部 POI x∈[631,7739] y∈[407,7967]，
      fls x∈[377,7684] y∈[575,7603]；闪光调查点 xysg 90 个 / fls 135 个，
      fls 那 135 个还全挤在左下角）。所以「离谁家调查点近」纯属巧合，没有任何
      地理含义 —— 实测 (2842,5124) 在 fls 图上离最近 fls 调查点 122m，
      却离 xysg 一个调查点 51m，F273 就把它判成 xysg，把老板在弗利斯看到的
      闪光点整批搬到新芽山谷去画了。

    ★ 现在的口径（老板：「每一张图的 UI 只能标注在该地图上」）：
      ① rec（记录写入时的 region）是**唯一权威来源** —— 那是人真的站在这张图上拍到的；
      ② rec 缺失的老记录（实测 sparkle_log.jsonl 57/59 条、sparkle_tracks.jsonl 252/252 条
         没有 region）才退回「单图内可及性」弱判：只有**恰好一张图**的官方调查点
         在 SPARKLE_ANCHOR_PX 内时才算命中；
      ③ 两张图都能解释、或两张都解释不了 → 返回 ""，**宁可不画，也绝不搬到另一张图上**。
      ④ fallback 仍按老语义兜底（调用方已按 region 过滤过的场景）。

    返回 "xysg" / "fls" / ""。
    """
    for cand in (rec, fallback):
        if cand in ("xysg", "fls"):
            return cand
    try:
        hits = []
        for _r in ("xysg", "fls"):
            _best = None
            for _nm, px, py in _sparkle_anchor_points(_r):
                d = math.hypot(px - x, py - y)
                if _best is None or d < _best:
                    _best = d
            if _best is not None and _best <= SPARKLE_ANCHOR_PX:
                hits.append(_r)
        if len(hits) == 1:
            return hits[0]
    except Exception:
        logging.warning("F274：region 缺失记录的单图可及性判定异常，按无法归属处理", exc_info=True)
    return ""


def sparkle_live_dropped(region=None):
    """★ F271：上一轮 sparkle_canvas_points 里因「站位离闪光调查点过远」没画的现场探测点。

    返回明细 [{"t","x","y","d_m","src"}]，给状态栏/排查用 ——
    老板要能一眼看出「不是没识别到，是识别到的那条定不了位，故意没画」。
    """
    try:
        return list((_SP_CACHE.get("live_drop") or {}).get(region or "all") or [])
    except Exception:
        return []


def sparkle_track_dropped():
    """★ F272：因「低分 + 零位移」被判定为误报、没画的轨迹点明细。

    返回 [{"t","x","y","score","moved","id","src"}]。
    与 sparkle_live_dropped() 一样只是排查入口，不参与判定；
    老板要能区分「没检测到」和「检测到了但证据不足，故意不画」。
    """
    try:
        return list(_SP_CACHE.get("tdrop") or [])
    except Exception:
        return []


def sparkle_poi_block_count(region=None):
    """★ F238：上一轮 sparkle_canvas_points 里因压在 boss/POI 保护圈而没画的星彩点。

    返回明细 [{"t","x","y","poi","d_m"}]，给状态栏「避开 boss/POI N 点」用 ——
    老板要能一眼看出「不是没识别到，是识别到的那几个点压在 boss 上，故意没画」。
    """
    try:
        return list((_SP_CACHE.get("poi_block") or {}).get(region or "all") or [])
    except Exception:
        return []


def sparkle_canvas_points(region=None, day_only=True):
    """闪光点画布坐标 [(px, py, id)]。

    - 日志 (x, y) 直接就是画布坐标（实测，见文件头），不做转置翻转；
    - 第二路数据源：sparkle_tracks.jsonl 的轨迹发现位置（path[0]），
      修「轨迹模式上线后 sparkle_log 不再写入 → 地图永远是旧数据」；
    - region 过滤：早期记录没写 region 或写成字符串 "None"，一律按 xysg（与 AP 一致）；
    - 当天 sparkle_state 标成已捕捉/已清空的点不返回（04:00 日切后状态自动失效）；
    - **day_only（2026-12-08 老板口径）**：只返回「本游戏日」写入的点。闪光记录本身
      不清（〇F 规定日志不删），但地图上过了 04:00 就一律不显示昨天的点 ——
      这就是老板说的「昨天的新芽山谷数据，今天 4 点打开软件就该没了」。
      时间解析不出来的老记录保守保留，不当旧数据误杀。
      `_SP_CACHE["old_cnt"]` 记录本轮被日界挡掉的旧点数，供状态栏说明。
    """
    rows = sparkle_rows()
    keys, cell = sparkle_hidden()
    cur = _game_day()
    out, seen = [], set()
    # ★ F274：与 out 平行的「合并键」—— 吸附坐标只用来判断"是不是同一个闪光"，
    #   真正画上去的坐标一律是原始记录位置（老板：2711,5703 实地没有）。
    out_key = []
    # ★ F273：与 out 平行的归属列表 —— 100m 合并只能在同一张图内做。
    #   旧版不给 region 的 out 做合并判断，两张图的点坐标系几何重叠时会被互相吞掉
    #   （实测 region=None 汇总 37 点，而两图相加 25+14=39，差 2 就是这么吞的）。
    out_reg = []
    old_cnt = 0
    # ★ F238：压在 boss/POI 保护圈里、故意不画的点数（按 region 记明细，给状态栏用）
    blk_key = region or "all"
    blk = []
    try:
        _SP_CACHE.setdefault("poi_block", {})[blk_key] = blk
    except Exception:
        pass
    for reg, moment, x, y in rows:
        # ★ F273：日志记录的 region 也不可信（早期写 null 或界面兜底值），先按坐标反查归属
        r = region_by_xy(x, y, rec=reg)
        if not r or (region and r != region):
            continue
        if day_only:
            gd = _game_day_of(moment)
            if gd and gd != cur:
                old_cnt += 1
                continue
        if keys and _state_key(x, y, cell) in keys:
            continue
        if not (0 <= x <= SIZE and 0 <= y <= SIZE):
            continue
        # ★ F270/F274：吸附结果只当「合并键」，x/y 保留原始记录坐标。
        #   旧版拿吸附坐标覆盖 x,y，等于把「人在哪看到」改成「最近的调查点在哪」，
        #   实测 2778,5870 被 stone4 拉走 55m → 地图上凭空出现实地没有的 2711,5703。
        _a = sparkle_anchor(r, x, y)
        _kx, _ky = (_a[0], _a[1]) if _a else (x, y)
        k = (round(x, 1), round(y, 1))
        if k in seen:
            continue
        # ★ F238：压 boss 的点不画（否则 34px 爱心把 boss 位置整个盖掉）
        _hit = _poi_guard_hit(r, x, y)
        if _hit:
            blk.append({"t": str(moment), "x": round(float(x), 1), "y": round(float(y), 1),
                        "poi": _hit[0], "d_m": round(_hit[1], 2), "src": "log"})
            continue
        # 同一路日志点之间也按 100m 合并（老板：「半径 100m 范围内的紫色 UI 图标合并为一个」）
        # ★ F273：只在同图内合并（跨图合并会把 fls 的点吞进 xysg，反之亦然）
        if any(out_reg[_i] == r
               and math.hypot(out_key[_i][0] - _kx, out_key[_i][1] - _ky) <= MERGE_RADIUS_PX
               for _i in range(len(out))):
            continue
        seen.add(k)
        out.append((float(x), float(y), str(moment)))
        out_reg.append(r)
        out_key.append((_kx, _ky))
    # 轨迹点并入
    # ★ F273（2026-12-13）：旧版这里写死 `if not region or region == "xysg":`，
    #   且把吸附/守护都按 "xysg" 硬传 —— 结果第二张图（fls）扫到的轨迹永远画不出来，
    #   甚至会被错画到 xysg 图上。现在按每条轨迹自己的 region 过滤与吸附。
    for moment, x, y, _dup, _treg in track_rows():
        # ★ F273：先按坐标反查归属（历史轨迹没有 region，靠 xysg 硬兜底会画错图）
        r = region_by_xy(x, y, rec=_treg)
        if not r or (region and r != region):
            continue
        if not (0 <= x <= SIZE and 0 <= y <= SIZE):
            continue
        if day_only:
            gd = _game_day_of(moment)
            if gd and gd != cur:
                old_cnt += 1
                continue
        if keys and _state_key(x, y, cell) in keys:
            continue
        _a = sparkle_anchor(r, x, y)      # ★ F274：吸附只当合并键，坐标保留原值
        _kx, _ky = (_a[0], _a[1]) if _a else (x, y)
        _hit = _poi_guard_hit(r, x, y)
        if _hit:
            blk.append({"t": str(moment), "x": round(float(x), 1), "y": round(float(y), 1),
                        "poi": _hit[0], "d_m": round(_hit[1], 2), "src": "track"})
            continue
        near = False
        for _i in range(len(out)):
            if out_reg[_i] == r and math.hypot(out_key[_i][0] - _kx,
                                               out_key[_i][1] - _ky) <= TRACK_MERGE_PX:   # 100m 圆形半径
                near = True
                break
        if near:
            continue
        out.append((float(x), float(y), str(moment) or "轨迹"))
        out_reg.append(r)
        out_key.append((_kx, _ky))
    # 现场探测点并入（老板第 4 问：站在闪光边上要立刻出现在地图上）
    drop = []                                     # ★ F271：站位不可信、不画的现场点
    try:
        _SP_CACHE.setdefault("live_drop", {})[blk_key] = drop
    except Exception:
        pass
    # ★ F292（2026-12-16）：给现场点带上 v —— 0=3D UI 只见、半透明虚标；
    #   1=小地图读到标记后合并出的精确标。这里只做一张坐标→v 的映射给绘制层查，
    #   **不改 out 的 3 元组结构**（外面多处按位置解包）。
    _lv_v = {}
    # ★ F405（2026-12-24 老板第 5 问）：再收一张「坐标 → UI 数字字符数」，
    #   给虚标按距离减淡用。老板原话「超过 100m 也就是 4 个字符后，虚标颜色进一步减淡，
    #   150m 几乎看不见，这样我能通过虚标的范围更直观地目测闪光离得多远」。
    #   字符数取现场判定时数出来的 dd（图标下方白字形行最长连续段），
    #   它天然就是距离档位：3 字符≈10~99m、4 字符≈100~999m、5 字符≈1000m+。
    _lv_dd = {}
    # ★ F405：同时收「坐标 → 现场记录的玩家距离 gap_m（米）」，作为虚标减淡的主档位。
    _lv_gap = {}
    try:
        for _r in live_rows_ex():
            try:
                _k = (round(float(_r["x"]), 1), round(float(_r["y"]), 1))
                _lv_v[_k] = int(_r.get("v", 0) or 0)
                if _r.get("dd") is not None:
                    _lv_dd[_k] = int(_r.get("dd") or 0)
                if _r.get("gap_m") is not None:
                    _lv_gap[_k] = float(_r.get("gap_m"))
            except (KeyError, TypeError, ValueError):
                continue
    except Exception:
        _lv_v = {}
        _lv_dd = {}
        _lv_gap = {}
    _vmap = {}
    _dmap = {}
    _gmap = {}
    _lrows_all = live_rows()
    for moment, x, y, reg in _lrows_all:
        # ★ F273：同样按坐标反查归属 —— 旧 live 记录的 region 是界面状态兜底值，
        #   实测过半与坐标锚点矛盾，直接信它会把点画到另一张图上。
        r = region_by_xy(x, y, rec=reg)
        if not r or (region and r != region):
            continue
        if not (0 <= x <= SIZE and 0 <= y <= SIZE):
            continue
        if day_only:
            gd = _game_day_of(moment)
            if gd and gd != cur:
                old_cnt += 1
                continue
        if keys and _state_key(x, y, cell) in keys:
            continue
        # ★ F274：吸附只当合并键（画布坐标保留现场记录的真实位置）
        _a = sparkle_anchor(r, x, y)
        _kx, _ky = (_a[0], _a[1]) if _a else (x, y)
        # ★ F274：真伪闸 = 多帧一致（同图 ±40m 内至少 N 条）。取代 F271 的「必须吸附」。
        # ★ F292（2026-12-16 老板口径「重点是有没有提示这地方有没有闪光精灵」）：
        #   带 v 字段的新记录（3D UI 判据命中 → v=0；小地图确认 → v=1）**不再走
        #   多帧一致闸**：v=0 就是"疑似有货"的半透明虚标，单帧出现就该上图；
        #   v=1 是小地图确认过的精确标，合并后只剩一条也应照画。
        #   没有 v 字段的历史记录（老账本）仍按 F274 原样处理，不动。
        _has_v = (round(float(x), 1), round(float(y), 1)) in _lv_v
        if SPARKLE_LIVE_GATE_ON and SPARKLE_LIVE_MIN_HITS > 1 and not _has_v:
            _peers = 0
            for _m2, _x2, _y2, _r2 in _lrows_all:
                if region_by_xy(_x2, _y2, rec=_r2) != r:
                    continue
                if math.hypot(_x2 - x, _y2 - y) <= SPARKLE_LIVE_CONSIST_PX + 20.0:
                    _peers += 1
                    if _peers >= SPARKLE_LIVE_MIN_HITS:
                        break
            if _peers < SPARKLE_LIVE_MIN_HITS:
                _d = _sparkle_nearest_anchor_m(r, x, y)
                drop.append({"t": str(moment), "x": round(float(x), 1), "y": round(float(y), 1),
                             "d_m": (round(_d, 1) if _d is not None else None),
                             "peers": _peers, "src": "live"})
                logging.info("★ F274 现场探测点 (%s) 同图 %0.f m 内只有 %d 帧（要求 %d），"
                             "按单帧误判丢弃", (round(x, 1), round(y, 1)),
                             SPARKLE_LIVE_CONSIST_M, _peers, SPARKLE_LIVE_MIN_HITS)
                continue
        _hit = _poi_guard_hit(r, x, y)
        if _hit:
            blk.append({"t": str(moment), "x": round(float(x), 1), "y": round(float(y), 1),
                        "poi": _hit[0], "d_m": round(_hit[1], 2), "src": "live"})
            continue
        near = False
        for _i in range(len(out)):
            if out_reg[_i] == r and math.hypot(out_key[_i][0] - _kx,
                                               out_key[_i][1] - _ky) <= LIVE_MERGE_PX:   # 100m 圆形半径
                near = True
                break
        if near:
            continue
        out.append((float(x), float(y), str(moment)))
        out_reg.append(r)
        out_key.append((_kx, _ky))
        # ★ F292：记下这个现场点的验证级别（0=半透明虚标 / 1=小地图已确认实标）
        try:
            _ck = (round(float(x), 1), round(float(y), 1))
            _vmap[_ck] = _lv_v.get(_ck, 0)
            # ★ F405：同步记下该点的 UI 数字字符数与真实距离，绘制层据此分档减淡
            if _ck in _lv_dd:
                _dmap[_ck] = _lv_dd[_ck]
            if _ck in _lv_gap:
                _gmap[_ck] = _lv_gap[_ck]
        except Exception:
            pass
    _SP_CACHE["v"] = _vmap
    _SP_CACHE["dd"] = _dmap
    _SP_CACHE["gap"] = _gmap
    _SP_CACHE["old_cnt"] = old_cnt
    return out


def sparkle_all_points(region=None, day_only=True):
    """★ F258：三源（log / track / live）**未合并**的原始闪光记录 [(x, y, src)]。

    与 sparkle_canvas_points() 的区别：那个为了「100m 内重叠成一个图标」会把同簇其余
    记录直接丢掉，只剩代表点；这里要的是被丢掉的那些，用于「点一次清一整片」。

    region 归属、04:00 日界口径与 sparkle_canvas_points() 完全一致；
    不在这里滤 sparkle_state 已捕捉点（调用方按需自己滤 key）。
    """
    cur = _game_day()
    out = []
    for reg, moment, x, y in sparkle_rows():
        # ★ F273：log 记录的 region 也可能是空/兜底值，统一按坐标反查
        r = region_by_xy(x, y, rec=reg)
        if not r or (region and r != region):
            continue
        if day_only:
            gd = _game_day_of(moment)
            if gd and gd != cur:
                continue
        if not (0 <= x <= SIZE and 0 <= y <= SIZE):
            continue
        out.append((float(x), float(y), "log"))
    # ★ F273：轨迹源与上面同口径，按每条轨迹自己的 region 过滤（不再只认 xysg）
    for moment, x, y, _dup, _treg in track_rows():
        r = region_by_xy(x, y, rec=_treg)
        if not r or (region and r != region):
            continue
        if not (0 <= x <= SIZE and 0 <= y <= SIZE):
            continue
        if day_only:
            gd = _game_day_of(moment)
            if gd and gd != cur:
                continue
        out.append((float(x), float(y), "track"))
    for moment, x, y, reg in live_rows():
        # ★ F273：同样按坐标反查归属 —— 旧 live 记录的 region 是界面状态兜底值，
        #   实测过半与坐标锚点矛盾，直接信它会把点画到另一张图上。
        r = region_by_xy(x, y, rec=reg)
        if not r or (region and r != region):
            continue
        if not (0 <= x <= SIZE and 0 <= y <= SIZE):
            continue
        if day_only:
            gd = _game_day_of(moment)
            if gd and gd != cur:
                continue
        out.append((float(x), float(y), "live"))
    return out


def sparkle_old_count():
    """★ F232：上一轮 sparkle_canvas_points 里被 04:00 日界挡掉、没画到地图上的旧点数。

    老板「地图上没有星彩图标」需要一眼能看到是「今天真没探到」还是「昨天有一堆被日界藏了」，
    所以把 `_SP_CACHE["old_cnt"]` 暴露出来给状态栏用。
    """
    try:
        return int(_SP_CACHE.get("old_cnt") or 0)
    except (TypeError, ValueError):
        return 0


def sparkle_state_summary(region=None, day_only=None):
    """给状态栏用：数据日、已隐藏数、当前可见数、最后写入时间、今日新增数。

    老板第 4 问要能一眼看出「图上的闪光是不是旧的」，所以这里额外给：
      last_t   最后一条记录的写入时间（取自日志 t 字段）
      age_sec  距现在多少秒（None=没有日志）
      today    今天（04:00 日切）新增的点数
      fresh    数据新鲜度：'live' <10min，'stale' >1h，其余 'recent'

    ★ F235（2026-12-10 老板「识别到的星彩到底标记上没有」）：
      本函数原来**不带参数**，内部固定 `sparkle_canvas_points()`（不带 region、日界恒定 True），
      于是状态栏的「星彩可见 N 点 / 隐藏 X（日界 Y）」是**全区域 + 恒日界**口径，
      跟当前这张图真正画上去的点完全对不上：实测 xysg 今日只画 1 点，状态栏却说 4 点；
      勾了「星彩含历史」后画面画 47 点，状态栏仍写 4 点；日界数写 345，xysg 真值 322、fls 23。
      现在 region / day_only 由调用方按当前图与「星彩含历史」开关传进来，
      保证「可见点数」= 真正落标到这张图的点数。
    """
    if day_only is None:
        day_only = True
    rows = sparkle_rows()
    trows = track_rows()
    lrows = live_rows()
    today = _game_day()
    today_cnt = 0
    last_t = ""
    age = None

    def _want(r):
        # ★ F274：无归属（""）的记录不计入任何一张图的统计，与画布口径一致
        return bool(r) and ((not region) or r == region)

    for reg, moment, _x, _y in rows:
        # ★ F273：统计口径与画布一致 —— 一律先按坐标反查归属
        _rr = region_by_xy(_x, _y, rec=reg)
        if not _want(_rr):
            continue
        if moment > last_t:
            last_t = moment
        if _game_day_of(moment) == today:
            today_cnt += 1
    # ★ F273：轨迹按自身 region 归属（历史记录无 region → xysg），与 sparkle_canvas_points 同口径
    for moment, _x, _y, _dup, _treg in trows:
        _rr = region_by_xy(_x, _y, rec=_treg)
        if not _want(_rr):
            continue
        if moment > last_t:
            last_t = moment
        if _game_day_of(moment) == today:
            today_cnt += 1
    for moment, _x, _y, _reg in lrows:
        _rr = region_by_xy(_x, _y, rec=_reg)
        if not _want(_rr):
            continue
        if moment > last_t:
            last_t = moment
        if _game_day_of(moment) == today:
            today_cnt += 1
    if last_t:
        try:
            import datetime
            dt = datetime.datetime.strptime(last_t, "%Y-%m-%d %H:%M:%S")
            age = (datetime.datetime.now() - dt).total_seconds()
        except Exception:
            age = None
    if age is None:
        fresh = "none"
    elif age < 600:
        fresh = "live"
    elif age > 3600:
        fresh = "stale"
    else:
        fresh = "recent"
    keys, _cell = sparkle_hidden()
    # 必须先跑一次 sparkle_canvas_points，_SP_CACHE["old_cnt"] 才是本轮真实值
    # ★ F235：这里显式带 region / day_only，让 total 与 old 都收敛到"这张图这个开关"的口径。
    #   另外把 today 从"今日记录条数"改成"今日**可见点**数"（= 日界下的落标点数）：
    #   原来 today 数的是磁盘记录行数，会大于图上点数，老板照旧对不上（实测 fls 记录 4 条、
    #   图上 3 点）。old 固定取"日界挡掉的点数"，与开关无关，勾上含历史也照样显示被挡了多少。
    _pts_today = sparkle_canvas_points(region, day_only=True)
    old_cnt = int(_SP_CACHE.get("old_cnt") or 0)
    _pts_now = _pts_today if day_only else sparkle_canvas_points(region, day_only=False)
    # ★ F238：与 total 同一口径（最后一次 sparkle_canvas_points 的结果），
    #   报「因压在 boss/POI 保护圈而没画的点数」，让老板能区分"没识别到"和"识别到但不敢画"。
    _blk = sparkle_poi_block_count(region)
    # ★ F271：同一口径报「因站位离闪光调查点过远、判定定位不可信而没画的现场探测点数」，
    #   与 poi_block 并列，老板才不会把「不敢画」误当成「没识别到」。
    _drop = sparkle_live_dropped(region)
    return {"day": today, "hidden": len(keys), "total": len(_pts_now),
            "raw": len(rows), "last_t": last_t, "age_sec": age,
            "today": len(_pts_today), "fresh": fresh, "old": old_cnt,
            "raw_today": today_cnt, "poi_block": len(_blk),
            "poi_block_rows": _blk[:8],
            "live_drop": len(_drop), "live_drop_rows": _drop[:8],
            "region": region or "all", "hist": not day_only}


_NOFLY_CELL_CACHE = {}


def nofly_cells(region, side, cell=16):
    """★ F259（老板 2026-12-13）：禁飞圈覆盖的画布格 mask（bool，side×side）。

    背景：xysg 地图中心是蓝色漩涡，**不可飞**（marks/nofly_<区域>.json，圈半径约 150m）。
    这块地形涂不到，但它一直算在覆盖率分母里 ——
    实测中心圈占 `playable_mask` 分母的 40.7%（含 40m 余量 46.6%），
    也就是说这张图的覆盖率天花板只有约 53%，老板看到的数永远虚高且永远切不了图。
    老板要求：把这块从覆盖率里去掉，未完成区域选择也避开它。

    圈半径 x/y/r 全是**画布单位**（与 POI 同一套，0..8192），这里按格心换算，不涉米制。
    拿不到禁飞数据返回 None（调用方按旧口径，绝不静默改变分母）。
    """
    key = (str(region or ""), int(side), int(cell))
    if key in _NOFLY_CELL_CACHE:
        return _NOFLY_CELL_CACHE[key]
    out = None
    try:
        import nofly_zone as _nz
        zs = _nz.zones(region)
        if zs:
            yy, xx = np.mgrid[0:int(side), 0:int(side)]
            gx = (xx.astype(np.float64) + 0.5) * float(cell)
            gy = (yy.astype(np.float64) + 0.5) * float(cell)
            m = np.zeros((int(side), int(side)), dtype=bool)
            for z in zs:
                r = float(z.get("r") or 0.0)
                if r <= 0:
                    continue
                dx = gx - float(z.get("x") or 0.0)
                dy = gy - float(z.get("y") or 0.0)
                m |= (dx * dx + dy * dy) <= (r * r)
            if m.any():
                out = m
    except Exception:
        out = None
    _NOFLY_CELL_CACHE[key] = out
    return out


_BOUND_CELL_CACHE = {}

# ★ F281 覆盖率红线口径的「距界余量」（米）。
#   0  = 只要在环内就算（默认，老板 2026-12-14 选的 B 方案）
#   45 = 连贴界硬停带（map_bound.HARD_M）一起剔掉（C 方案，未启用）
# 回退开关：环境变量 FLY_COV_BOUND=0 → 整个 fraction_detail 退回 F259 口径。
BOUND_MIN_M_DEFAULT = 0.0


def cov_bound_min_m():
    """读红线口径余量；返回 None 表示关闭红线收口（退回 F259 口径）。"""
    try:
        _off = str(os.environ.get("FLY_COV_BOUND", "1")).strip().lower()
        if _off in ("0", "false", "off", "no"):
            return None
        _v = os.environ.get("FLY_COV_BOUND_MIN_M")
        if _v is None or str(_v).strip() == "":
            return BOUND_MIN_M_DEFAULT
        return float(_v)
    except Exception:
        return BOUND_MIN_M_DEFAULT


def bound_cells(region, side, cell=16, min_m=0.0):
    """★ F281（老板 2026-12-14）：红线内（距界 > min_m 米）的画布格 mask。

    背景：覆盖率分母原先是「整图 − 禁飞圈」，但**红线外那 60% 永远飞不到**，
    一直挂在分母里就是永久的欠账。实测（2026-12-14）红线内占比：
      xysg 105212/262144 = 40.1%，fls 99670/262144 = 38.0%。
    故分母改为「红线内 − 禁飞圈」，覆盖率约放大 2.5 倍（分母缩小同倍数）。

    数据源复用 `map_bound.get(region)` 的官方红线距离场（1024×1024，1 格 8 map
    单位，正=环内），不新增任何文件、不新增依赖。判界与扫荡用的是同一个场，
    所以口径与「飞得到的地方」严格同源。

    参数 min_m：距红线多少米以内算「进不去」。0 = 只要在环内就算；
    传 `map_bound.HARD_M`（45m）则把贴界硬停带也剔掉（飞机到那儿会被硬停）。

    拿不到距离场返回 None（调用方按旧口径，绝不静默改分母）。
    """
    key = (str(region or ""), int(side), int(cell), round(float(min_m), 3))
    if key in _BOUND_CELL_CACHE:
        return _BOUND_CELL_CACHE[key]
    out = None
    try:
        import map_bound as _mbm
        mb = _mbm.get(region)
        if mb is not None:
            d = np.asarray(mb.dist, dtype=np.float64)
            n = int(d.shape[0])
            s = int(side)
            if s <= 0:
                s = n
            if n == s:
                d2 = d
            elif n % s == 0:
                # 1034→512 这类整数倍：按块均值下采样，等价于在格心做双线性插值
                f = n // s
                d2 = d.reshape(s, f, s, f).mean(axis=(1, 3))
            else:
                # 非整数倍：按 512 网格格心直接双线性采样（不依赖形状对齐）
                _fcell = float(getattr(mb, "cell", 8.0) or 8.0)
                gy, gx = np.mgrid[0:s, 0:s]
                px = (gx.astype(np.float64) + 0.5) * float(cell) / _fcell - 0.5
                py = (gy.astype(np.float64) + 0.5) * float(cell) / _fcell - 0.5
                x0 = np.clip(np.floor(px).astype(int), 0, n - 2)
                y0 = np.clip(np.floor(py).astype(int), 0, n - 2)
                fx = np.clip(px - x0, 0.0, 1.0)
                fy = np.clip(py - y0, 0.0, 1.0)
                d2 = (d[y0, x0] * (1 - fx) * (1 - fy) + d[y0, x0 + 1] * fx * (1 - fy)
                      + d[y0 + 1, x0] * (1 - fx) * fy + d[y0 + 1, x0 + 1] * fx * fy)
            m = d2 > float(min_m)
            if m.any():
                out = m
    except Exception:
        out = None
    _BOUND_CELL_CACHE[key] = out
    return out


# ══════════════════════════════════════════════════════════════════════════
# ★ F342（2026-12-19 老板「边境外的地图也从定位判定里取消」）：
#   定位出口已经不再产生界外点（locate_source.out_of_bound），但盘上还留着历史脏格，
#   屏幕上就是「红线外一大片黄色」。这里给显示层与涂黄口加同一把尺子：
#     · live_cells_mark 涂黄前先判红线 —— 新点根本不落格；
#     · render 出图前把界外旧格压掉 —— 只改画面，不改 explore_live.json、
#       不改 fraction 分子分母（F281 覆盖率口径一个字都不动，避免和 F340 达标线冲突）。
#   容许余量取 FLY_EDGE_DROP（默认 40m，与 locate_source 同一个环境变量、同一个口径）：
#   红线与实际可飞区有几十米视觉差，贴边的格是真走过的，只清「漂到几百米外」的。
# ══════════════════════════════════════════════════════════════════════════
EDGE_DROP_M_DEFAULT = 40.0


def edge_drop_m():
    """界外容许余量（米）；返回 None 表示关闭 F342 显示/涂黄过滤。"""
    try:
        _v = os.environ.get("FLY_EDGE_DROP")
        if _v is not None and str(_v).strip() != "":
            f = float(_v)
            return None if f <= 0 else f
    except Exception:
        pass
    return EDGE_DROP_M_DEFAULT


def bound_keep_mask(region, side):
    """该区「允许涂黄/显示」的格 mask（True=保留）；不做判据时返回 None。

    ★ 只对 fls/xysg 生效，其余（含 xll）一律返回 None 不判。原因（2026-12-19 实测）：
      maps/ 下确实有 map_bound_xll_1024.npz，但 map_bound.norm_code('xll') 不认识 xll，
      field_for('xll') 直接 return FIELD（= fls 的 map_bound_1024.npz），get('xll') 也回退
      fls 场 —— 实测两份 dist 数组完全相等（maxdiff=0.0）。拿城邦红线去删村庄黄格就是纯误伤，
      所以边界判据只认两张有独立场的大城邦，别的图宁可不判（老板口径：宁可不出，不出错）。
    """
    z = str(region or "").strip().lower()
    if z not in ("fls", "xysg"):
        return None
    try:
        import map_bound as _mbm
        if _mbm.field_for(z) is None:
            return None
    except Exception:
        return None
    m = edge_drop_m()
    if m is None:
        return None
    s = int(side)
    if s <= 0:
        return None
    try:
        return bound_cells(region, s, cell=max(1, int(round(SIZE / float(s)))),
                           min_m=-float(m))
    except Exception:
        return None


class MapSource(object):
    """一张大地图的渲染数据源。构造即载入，切图请新建或 set_region。"""

    def __init__(self, region="xysg"):
        if IMPORT_ERROR:
            raise RuntimeError("AP 纯模块导入失败：%s" % IMPORT_ERROR)
        self.region = region
        self.data = None
        self.index = None
        self.pts = []
        self._tps = None
        self._cells = None
        self._cells_stamp = None
        self._frac = None
        self._frac_stamp = None
        # F232：星彩/闪光是否连历史点一起画（UI「星彩含历史」勾选框改这个）
        self.sp_hist = False
        # ★ F313（2026-12-17 老板「游戏地图默认 1:1，窗口不是，导致全图有像素偏移很难看」）：
        #   画布填充方式。
        #     "stretch"（旧口径）：小图四周用最近边缘像素延展，铺满画布、无黑边（雷达铺满用）。
        #        问题：全图时 8192 方图只有 min(w,h) 见方，宽扁画布要靠"把边缘列复制出去"
        #        才填满，看过去就是像素被横向拉长的假拉伸。
        #     "pad"（新口径）：等比方图**居中**贴进画布，空白填底色 —— 全图模式下整张地图
        #        长宽比严格 1:1，不做任何延展拉伸。
        self.fill_mode = "stretch"
        self.load(region)

    # ---------- 载入 / 刷新 ----------
    def load(self, region=None):
        if region:
            self.region = region
        t0 = time.perf_counter()
        self.data = _mapdata.MapData(self.region)
        try:
            self.index = _poi.POIIndex.load(self.region)
        except Exception:
            self.index = None
        self._cells = None
        self._cells_stamp = None
        self._frac = None
        self._frac_stamp = None
        self._tps = None
        self.load_sparkles()
        self.load_s = time.perf_counter() - t0
        return self

    def load_sparkles(self, day_only=None):
        """重载闪光点（画布坐标）。日志/状态文件一变就换新数据。

        ★ F232（2026-12-10 老板「地图上没有星彩图标，是没有发现吗？」）：
          `sp_hist=True` 时连历史点一起画（day_only=False），默认仍只画本游戏日。
          老板在 xysg 看不到图标，是因为今日（04:00 后）该图 0 条命中，
          345 个旧点全被日界挡掉且界面上没有任何提示 —— 不是没识别、也不是没画。
        """
        if day_only is None:
            day_only = not bool(getattr(self, "sp_hist", False))
        try:
            self.pts = sparkle_canvas_points(self.region, day_only=day_only)
        except Exception:
            self.pts = []
        # ★ F274（2026-12-13 老板「保留当天历史挺好的，只要当天的，4 点清空」）：
        #   F273 在这里加过一条兜底 —— 本图当日 0 点就把**全部历史点**拉上屏。
        #   那等于让昨天（甚至上周）的点冒充今天的闪光，老板看到的就是「实地没有的点」。
        #   现在撤掉这条兜底：显示口径严格收敛到「本游戏日（04:00 切）的记录」。
        #   注意：**只改显示，不删任何账本** —— sparkle_log / sparkle_tracks /
        #   sparkle_live / sparkle_state 一条不删，昨天的点随时能查账。
        #   本图当日 0 点时由状态栏说明「今日 0 点，历史 N 点已过 04:00 日界」，
        #   需要回看历史请勾「星彩含历史」（sp_hist=True → day_only=False）。
        self.pts_hist = False
        if day_only and not self.pts:
            try:
                _old = int(_SP_CACHE.get("old_cnt") or 0)
            except (TypeError, ValueError):
                _old = 0
            if _old > 0:
                try:
                    logging.info("★ F274 %s 本游戏日 0 点，历史 %d 点按 04:00 日界隐藏"
                                 "（账本未删，勾「星彩含历史」可回看）",
                                 self.region or "全部", _old)
                except Exception:
                    pass
        return self.pts

    def reload_sparkles(self, force=False):
        """实时刷新的入口：日志 / 轨迹 / 状态文件 mtime 变了才真重载，返回是否变了。"""
        before = _SP_CACHE.get("log")
        try:
            st = os.stat(LOG_PATH)
            now_stamp = (st.st_mtime_ns, st.st_size)
        except OSError:
            now_stamp = None
        try:
            st2 = os.stat(STATE_PATH)
            st2_stamp = (st2.st_mtime_ns, st2.st_size)
        except OSError:
            st2_stamp = None
        try:
            st3 = os.stat(TRACKS_PATH)
            tr_stamp = (st3.st_mtime_ns, st3.st_size)
        except OSError:
            tr_stamp = None
        try:
            st4 = os.stat(LIVE_PATH)
            lv_stamp = (st4.st_mtime_ns, st4.st_size)
        except OSError:
            lv_stamp = None
        if not force and now_stamp == before and st2_stamp == _SP_CACHE.get("state") \
                and tr_stamp == _SP_CACHE.get("tracks") \
                and lv_stamp == _SP_CACHE.get("live"):
            return False
        self.load_sparkles()
        return True

    # ---------- 黄层 / 百分比 ----------
    def _user_stamp(self):
        p = os.path.join(AP_ROOT, "data", "user.json")
        try:
            st = os.stat(p)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def cells(self, force=False):
        """黄层 cells（AP 的 user.json ⊕ 助手实时涂的 explore_live.json）。

        2026-12-08 老板「角色飞行后周围没有黄色图层」：AP 的涂抹层只有 APbetterMap.exe
        在跑时才长，助手读的 user.json 是静态文件，所以必须把助手自己按定位坐标涂的
        那份（live_cells）OR 进来，飞行时才会看到周围变黄。
        """
        stamp = self._user_stamp()
        if force or self._cells is None or stamp != self._cells_stamp:
            d = _read_json(os.path.join(AP_ROOT, "data", "user.json")) or {}
            g = _explore.ExploreGrid()
            # 04:00 日界：user.json 里的 explore_day 不是本游戏日就当空黄层，
            # 免得 apm_day_clear.py 没跑/APbetterMap 在跑时，跨日后地图还挂着昨天的黄。
            day_ok = str(d.get("explore_day") or "") in ("", _game_day())
            if day_ok:
                try:
                    g.merge((d.get("explored") or {}).get(self.region))
                except Exception:
                    pass
            self._cells = g.cells
            self._cells_stamp = stamp
            self._grid = g
        lv = live_cells(self.region)
        if lv is None:
            return self._cells
        return np.bitwise_or(self._cells, lv)

    def live_mark(self, x, y, radius_m=None):
        """按定位坐标往实时黄层涂一个点（返回是否新增了格子）。"""
        return live_cells_mark(self.region, [(float(x), float(y))], radius_m=radius_m)

    def live_mark_path(self, pts, radius_m=None):
        """按一串定位坐标涂一段（飞行轨迹），返回是否新增了格子。"""
        return live_cells_mark(self.region, pts, radius_m=radius_m)

    def live_count(self):
        """★ F160：助手自己实时涂的格子数（UI 拿它当"黄层变了没"的哨兵）。

        为什么要有它：UI 以前只有闪光文件变了才重绘，黄层（explore_live.json）变了没有
        任何触发点 → 不重绘就不涂、不涂就不变、不变就不重绘，老板看到的就是"地图不实时更新"。
        """
        try:
            lv = live_cells(self.region)
        except Exception:
            return 0
        return 0 if lv is None else int(lv.sum())

    def fraction(self, force=False):
        """扫图百分比 float 0~1（可玩区被涂抹的比例），拿不到返回 None。

        ★ F259：分母与分子都剔除中心禁飞圈（不可飞地形涂不到，算进去只会虚高）。
        """
        lv = live_cells(self.region)
        stamp = (self._user_stamp(), int(lv.sum()) if lv is not None else -1)
        if not force and self._frac_stamp == stamp:
            return self._frac
        cells = self.cells(force=force)
        fr = None
        try:
            g = _explore.ExploreGrid()
            g.cells = cells
            if self.index is not None:
                mask = _explore.playable_mask(self.index.points, _explore.scan_radius(self.region))
            else:
                mask = _explore.playable_mask(())
            nfc = nofly_cells(self.region, cells.shape[0])
            if nfc is not None:
                # ExploreGrid.fraction() 走 cv2.bitwise_and，必须保持 uint8 0/255
                mask = np.where(nfc, 0, mask).astype(np.uint8)
            fr = g.fraction(mask)
        except Exception:
            fr = None
        self._frac = fr
        self._frac_stamp = stamp
        return fr

    def fraction_detail(self, force=False):
        """★ F231（2026-12-10 老板「UI 大地图全黄了，才显示铺满 19%」）：一次给出两种覆盖口径。

        背景：UI 原来只显示 `fraction()` 一个数，而它的分母是
        `playable_mask()` —— 把所有 POI 按 120m 缓冲膨胀出来的估算「有效区」，
        既不是整张 512×512，也不是真实地形。于是出现两种撕裂：
          ① 图上黄层铺满（整图 50%+），分母只算有效区 → 显示 50%~79%，看着还行；
          ② 有效区外还有大片黄层没进分子 → 老板按「眼睛看到的黄」算，永远对不上。

        ★ F259（老板 2026-12-13「把新芽山谷地图中心这块从覆盖率计算里去掉」）：
          `valid` / `whole` 主口径已改为**剔除中心禁飞圈**（不可飞地形，涂不到）。
          实测 xysg（2026-12-13 真值脚本）：圈 4200 格 / 有效区 154098 格 = 2.72%，
          剔除后 valid 21.15% → 20.72%、whole 12.46% → 12.10%（分子里圈内的 95 格一并扣）。
          占比不大，但口径要诚实：这块永远涂不到，算进分母就是永久的"欠账"。
          ⚠ 旧版本注释里写的 40.7% / 8.61% 是错的 —— 那是把圈半径 585**画布单位**
          误当 585m 算出来的（真实半径 150m，面积差 15 倍），已按真值改正。
          原值保留在 `valid_raw` / `whole_raw`，方便对照「是不是我们改口径改动了数」。

        ★ F281（老板 2026-12-14「B：红线内−禁飞」）：`valid` / `whole` 主口径
          再收口到**红线内 − 中心禁飞圈**。红线外的地形根本飞不进去，实测
          xysg 环内 105212 格（40.1%）、fls 99670 格（38.0%），即原分母里有
          六成是永久欠账 —— 覆盖率因此虚低 2.5 倍，`cov_goal` 也永远够不着
          （xysg 有效区口径天花板只有 69.4%，老板看着 69% 却怎么都切不了图）。
          红线掩码取自 `map_bound` 官方距离场（与判界绕飞同一个场，`.get(region)` 单例），
          不新增数据文件。拿不到距离场时自动退回 F259 口径，绝不静默改分母。
          回退开关：环境变量 `FLY_COV_BOUND=0`。

        返回 dict：
          valid     = 黄层 ∩ 有效区' / 有效区'（有效区' = 有效区 ∩ 红线内 − 中心禁飞圈）
          whole     = 黄层'' / (红线内 − 中心禁飞圈)
          valid_nofly / whole_nofly = F259 口径（整图 − 禁飞圈），改口径前后对照用
          valid_raw / whole_raw     = F231 旧口径（整图 / 有效区，未剔任何东西）
          bound       = 红线内格数（红线距离场 > 0 的画布格）
          den         = 当前生效的分母格数（红线内 − 禁飞圈）
          playable_red= 有效区 ∩ 红线内 − 禁飞圈 格数（valid 的分母）
          nofly       = 中心禁飞圈格数（0 = 该区域没有禁飞数据）
          cells       = 黄层格子数（user.json ⊕ explore_live.json 并集，已按 04:00 日界处理）
          playable    = 有效区格子数（估算值，不是真实可玩地形）
          total       = 整图格子数（512×512=262144）
        算不出来的项为 None，UI 显示「—」，绝不拿 0 冒充。
        """
        out = {"valid": None, "whole": None, "valid_raw": None, "whole_raw": None,
               "valid_nofly": None, "whole_nofly": None,
               "bound": 0, "den": 0, "playable_red": 0,
               "nofly": 0, "cells": 0, "playable": 0, "total": 0}
        try:
            cells = self.cells(force=force)
            total = int(cells.shape[0]) * int(cells.shape[1])
            out["total"] = total
            _cb = np.asarray(cells).astype(bool)
            painted = int(np.count_nonzero(_cb))
            out["cells"] = painted
            if total:
                out["whole_raw"] = float(painted) / float(total)
            if self.index is not None:
                mask = _explore.playable_mask(self.index.points, _explore.scan_radius(self.region))
            else:
                mask = _explore.playable_mask(())
            _mb = np.asarray(mask).astype(bool)
            pv = int(np.count_nonzero(_mb))
            out["playable"] = pv
            if pv:
                out["valid_raw"] = float(np.count_nonzero(_cb & _mb)) / float(pv)
            # ---- F259：剔除中心禁飞圈后再算一遍（存 nofly 档） ----
            nfc = nofly_cells(self.region, cells.shape[0])
            _nfly = np.zeros_like(_cb) if nfc is None else np.asarray(nfc).astype(bool)
            if nfc is not None:
                _nc = int(np.count_nonzero(_nfly))
                out["nofly"] = _nc
                _in = int(np.count_nonzero(_cb & _nfly))         # 圈内已涂格（分子要扣）
                _mask2 = _mb & (~_nfly)
                _pv2 = int(np.count_nonzero(_mask2))
                if _pv2 > 0:
                    out["valid_nofly"] = float(max(0, np.count_nonzero(_cb & _mask2))) / float(_pv2)
                _tot2 = total - _nc
                if _tot2 > 0:
                    out["whole_nofly"] = float(max(0, painted - _in)) / float(_tot2)
            else:
                out["valid_nofly"] = out["valid_raw"]
                out["whole_nofly"] = out["whole_raw"]
            # ---- F281：分母再收口到「红线内 − 禁飞圈」（老板 2026-12-14） ----
            # 红线外那 60% 永远飞不到（实测 xysg 环内 40.1%、fls 38.0%），挂在分母里
            # 就是永久的欠账：覆盖率永远虚低，cov_goal 也永远够不着（xysg 有效区口径
            # 的天花板只有 69.4%，老板看着 69% 却怎么都切不了图）。
            # 拿不到红线距离场时 bound_cells() 返回 None → 原样退回 nofly 档，不静默改数。
            try:
                _bmm = cov_bound_min_m()
                _bc = None if _bmm is None else bound_cells(self.region, _cb.shape[0], min_m=_bmm)
            except Exception:
                _bc = None
            if _bc is not None:
                _brd = np.asarray(_bc).astype(bool)
                _dom = _brd & (~_nfly)                           # 红线内 − 禁飞圈
                _dc = int(np.count_nonzero(_dom))
                out["bound"] = int(np.count_nonzero(_brd))
                out["den"] = _dc
                if _dc > 0:
                    out["whole"] = float(np.count_nonzero(_cb & _dom)) / float(_dc)
                    _md = _mb & _dom                             # 有效区 ∩ 红线内 − 禁飞圈
                    _pvd = int(np.count_nonzero(_md))
                    out["playable_red"] = _pvd
                    if _pvd > 0:
                        out["valid"] = float(np.count_nonzero(_cb & _md)) / float(_pvd)
            if out["whole"] is None:
                out["whole"] = out["whole_nofly"]
            if out["valid"] is None:
                out["valid"] = out["valid_nofly"]
        except Exception:
            pass
        return out

    def fraction_text(self):
        fr = self.fraction()
        return "—" if fr is None else format(fr, ".1%")

    # ---------- 闪光 ----------
    def sparkle_points(self):
        """画布坐标 [(px, py, id)]，已按 sparkle_state 过滤掉手动/跨日清掉的点。

        日志 (x, y) 本身就是画布坐标（2026-12-08 实测，见文件头），不做转置翻转。
        要给 mark_captured 传参，直接把画布坐标传回去即可（canvas_to_log 同值）。
        """
        return [(float(px), float(py), str(tag)) for px, py, tag in self.pts]

    @staticmethod
    def canvas_to_log(px, py):
        """画布坐标 → sparkle_log 里的 (x, y)。实测同口径，原样返回。"""
        return float(px), float(py)

    # 兼容旧调用名（旧逻辑是转置+翻转，已作废）
    @staticmethod
    def canvas_to_world(px, py):
        """画布坐标 → 世界坐标。2026-12-08 实测两者同口径，原样返回。

        旧实现 `px=y, py=SIZE-x` 已作废（见文件头与 FEATURES F142）。
        """
        return float(px), float(py)

    def clear_point(self, px, py):
        """把单个闪光标成已捕捉（仅这一个，〇F 允许的两种清空之一）。"""
        if _sparkle is None:
            raise RuntimeError("AP 闪光模块不可用：%s" % IMPORT_ERROR)
        wx, wy = self.canvas_to_log(px, py)
        _sparkle.mark_captured(wx, wy, True)
        self.load_sparkles()
        return wx, wy

    # ---------- ★ F258：按「一个图标」清，而不是按「一条记录」清 ----------
    def _sparkle_clear_day(self, day_only):
        """清点时的日界口径跟随地图当前显示（开了「星彩含历史」就一起清，否则清了不消失）。"""
        if day_only is not None:
            return bool(day_only)
        return not bool(getattr(self, "sp_hist", False))

    def _sparkle_piece_records(self, points, radius=None, day_only=None):
        """一个图标覆盖到的原始记录 [(x, y)]（画布坐标），已按 state key 去重、滤掉已捕捉。

        points 是该图标里所有代表点的画布坐标；每个代表点以 MERGE_RADIUS_PX（100m）为半径，
        与 sparkle_canvas_points() 的合并口径严格同源，不会扩大到 100m 之外。

        ★ F270：图标位置已改成「吸附到闪光调查点」后的坐标，而原始记录最多偏
        SPARKLE_ANCHOR_M（150m）；清一片的半径必须跟着放大到同一口径，
        否则图标画在调查点上、点它却清不到当初记在百米外的那条记录。
        """
        _base = max(float(MERGE_RADIUS_PX), float(SPARKLE_ANCHOR_PX))
        rad = float(_base if radius is None else radius)
        day_only = self._sparkle_clear_day(day_only)
        keys, cell = sparkle_hidden()
        # ★ 兼容两种入参：[(px,py)] 与 cluster["pts"] 的 [(px,py,id)]（只取前两位）
        centers = [self.canvas_to_log(p[0], p[1]) for p in points]
        hit, seen = [], set()
        for x, y, _src in sparkle_all_points(getattr(self, "region", None), day_only=day_only):
            k = _state_key(x, y, cell)
            if not k or k in seen:
                continue
            if keys and k in keys:
                continue
            if any(math.hypot(x - cx, y - cy) <= rad for cx, cy in centers):
                seen.add(k)
                hit.append((x, y))
        return hit

    def sparkle_piece_count(self, points, radius=None, day_only=None):
        """该图标背后真实记录条数（弹窗里显示「这一片 N 条」，不是合并后的点数）。"""
        try:
            if isinstance(points, (tuple, list)) and points and not isinstance(points[0], (tuple, list)):
                points = [points]
            return len(self._sparkle_piece_records(points, radius, day_only))
        except Exception:
            return 0

    def clear_cluster(self, points, radius=None, day_only=None):
        """★ F258：点一个闪光图标 → 把它覆盖的**整片**原始记录一起标成已捕捉。

        真因（老板 2026-12-13）：「闪光 UI 图标每一步都登记在地图上，100 码以内重叠成一个；
        点『已捕捉，清掉』只删掉 1 个，重叠的其他图标不删」——
        sparkle_canvas_points() 做 100m 合并时把同簇其余记录**丢弃**了，弹窗列的是合并后的
        代表点，原来的 clear_point 只 mark 这 1 个坐标（state 一格 20 单位≈65m），
        下一轮被丢弃的那条就顶上来当新代表，看着像「删不掉」。

        现在：片内每条记录都 mark_captured（state 会写入它们各自所在的格子），
        清完这一片地图上才真的消失；100m 之外的闪光不受影响，也不做全图清空（〇F）。
        返回 (清掉的记录条数, 片心世界坐标)。
        """
        if _sparkle is None:
            raise RuntimeError("AP 闪光模块不可用：%s" % IMPORT_ERROR)
        pts = list(points or [])
        if pts and not isinstance(pts[0], (tuple, list)):
            pts = [pts]
        # ★ 兼容两种入参：[(px,py)] 与 cluster["pts"] 的 [(px,py,id)]（只取前两位）
        centers = [self.canvas_to_log(p[0], p[1]) for p in pts]
        recs = self._sparkle_piece_records(pts, radius, day_only)
        for x, y in recs:
            _sparkle.mark_captured(x, y, True)
        self.load_sparkles()
        return len(recs), (centers[0] if centers else (0.0, 0.0))

    def teleports(self):
        """所有传送点（画布坐标）：[(name, px, py, category)]。

        口径（2026-12-08 老板要求「所有传送点位置的小图标和名字」）：
        只取 TELEPORT_CATS 三类真·可传送节点；POI 里 150~200 个
        「出生与传送落点」是出生/落点不是传送门，全画会把地图糊死。
        """
        if self._tps is not None:
            return self._tps
        out = []
        try:
            for p in (getattr(self.index, "points", None) or []):
                cat = getattr(p, "category", "") or ""
                if cat in TELEPORT_CATS:
                    out.append((str(getattr(p, "name", "") or ""),
                                float(p.x), float(p.y), cat))
        except Exception:
            out = []
        # 同名同位置去重（POI 里偶有重复登记）
        seen = set()
        uniq = []
        for name, x, y, cat in out:
            k = (name, round(x, 1), round(y, 1))
            if k in seen:
                continue
            seen.add(k)
            uniq.append((name, x, y, cat))
        self._tps = uniq
        return self._tps

    def teleport_screen(self, center, zoom, width, height, offset):
        """传送点的屏幕坐标：[(name, sx, sy)]，供 UI 命中/自检用。"""
        res = []
        for name, wx, wy, _cat in self.teleports():
            sx, sy = self.project(wx, wy, center, zoom, width, height, offset)
            if -40 <= sx <= width + 40 and -40 <= sy <= height + 40:
                res.append((name, sx, sy))
        return res

    # ---------- 渲染 ----------
    @staticmethod
    def _geometry(center, zoom, width, height):
        """与 bsm.render.viewport_image 完全一致的取景几何，用于世界→屏幕换算。"""
        factor = 8 if zoom <= .125 else 2
        if zoom >= .75:
            factor = 1
        z = zoom * factor
        left = center[0] / factor - width / (2 * z)
        top = center[1] / factor - height / (2 * z)
        x1, y1 = max(0, math.floor(left)), max(0, math.floor(top))
        return factor, z, left, top, x1, y1

    def project(self, wx, wy, center, zoom, width, height, offset):
        """世界坐标 → 屏幕像素（与 render 返回值 offset 对齐）。"""
        factor, z, left, top, x1, y1 = self._geometry(center, zoom, width, height)
        ox, oy = offset
        return (wx / factor - x1) * z + ox, (wy / factor - y1) * z + oy

    def cluster(self, center, zoom, width, height, offset, radius=CLUSTER_PX):
        """屏幕近邻聚簇：返回 [{'x','y','n','pts'}...]，pts 为该簇的画布坐标 (px, py, id)。"""
        pts = self.sparkle_points()
        # ★ F292：簇的验证级别 —— 簇里只要有一个点还没被小地图确认，整簇按半透明虚标画
        #   （老板口径：100m 内是精确标，超出精确范围但 3D UI 仍看得到的按半透明）。
        _vmap = _SP_CACHE.get("v") or {}
        _dmap = _SP_CACHE.get("dd") or {}
        _gmap = _SP_CACHE.get("gap") or {}
        buckets = []
        for wx, wy, pid in pts:
            sx, sy = self.project(wx, wy, center, zoom, width, height, offset)
            if not (-radius <= sx <= width + radius and -radius <= sy <= height + radius):
                continue
            try:
                _k = (round(float(wx), 1), round(float(wy), 1))
                _v = int(_vmap.get(_k, 1))
                _dd = int(_dmap.get(_k, 0) or 0)
                _gp = _gmap.get(_k)
            except Exception:
                _v, _dd, _gp = 1, 0, None
            for b in buckets:
                if (b["x"] - sx) ** 2 + (b["y"] - sy) ** 2 <= radius * radius:
                    b["n"] += 1
                    b["sx_sum"] += sx
                    b["sy_sum"] += sy
                    b["x"] = b["sx_sum"] / b["n"]
                    b["y"] = b["sy_sum"] / b["n"]
                    b["pts"].append((wx, wy, pid))
                    if _v == 0:
                        b["v"] = 0
                    # ★ F405：簇的减淡档位取簇内**最远**那条（字符数最多 / 距离最大），
                    #   宁可画淡也不要把远处的点画得跟近处一样醒目。
                    if _dd > b["dd"]:
                        b["dd"] = _dd
                    if _gp is not None and (b["gap"] is None or _gp > b["gap"]):
                        b["gap"] = _gp
                    break
            else:
                buckets.append({"x": sx, "y": sy, "n": 1, "sx_sum": sx, "sy_sum": sy,
                                "v": _v, "dd": _dd, "gap": _gp, "pts": [(wx, wy, pid)]})
        return [{"x": b["x"], "y": b["y"], "n": b["n"], "v": int(b.get("v", 1)),
                 "dd": int(b.get("dd", 0)), "gap": b.get("gap"),
                 "pts": b["pts"]} for b in buckets]

    def render(self, center, zoom, width, height, explored=True, sparkles=True,
               cluster_px=CLUSTER_PX, teleports=True, player=None, hud=True):
        """出完整一帧。返回 (PIL.Image, info dict)。

        绘制顺序：底图 + 黄层（AP render）→ 闪光簇 → 传送点（图标+名字）→ 玩家 →
        HUD 文字（★F238 起星彩簇改到传送点之前画，POI 图标永远压在星彩上面）。

        player: (px, py, heading) 或 (px, py, None)，画布坐标；None 表示当前没有定位。
        """
        width, height = max(16, int(width)), max(16, int(height))
        cells = self.cells() if explored else None
        # ★ F342（2026-12-19 老板「红线外还有许多黄色图层」）：出图前把界外旧黄压掉。
        #   只压「画什么」：盘上的 explore_live.json 与 coverage 分子都不动（老板要的是
        #   地图上别再出现界外黄，不是把达标率改小把欠账藏起来）。
        if cells is not None:
            try:
                _keep = bound_keep_mask(self.region, int(cells.shape[0]))
                if _keep is not None and _keep.shape == cells.shape:
                    cells = np.where(_keep, cells, 0).astype(cells.dtype)
            except Exception:
                pass
        out = _render.viewport_image(self.data, center, zoom, width, height, cells,
                                     theme_name="dark")
        if not out:
            return None, {"error": "取景超出画布"}
        img, ox, oy = out
        # 2026-12-08 根因修复：小 zoom（<=.125 时 AP 的 factor=8）下 viewport_image 返回的
        # 是「世界尺寸×zoom」的小图（实测 459x459），而传送点/闪光坐标是按 width×height
        # 画布 + offset 算出来的，直接画在小图上会被裁掉——老板「UI 地图上看不到紫色闪光」
        # 就是这个原因。
        # 2026-12-08 第 5 问再修：原先这里用 (10,12,16) 深色填满空白，缩小时四周就是
        # 一圈黑边（老板「缩小后还是有黑色」）。改成边缘像素延展（复制最近的一行/列），
        # 画布永远被地形填满，任何缩放下都没有黑边——和 map 悬浮窗一样是"铺满的雷达"。
        # ★ F313：全图（1:1）模式走 pad —— 等比方图居中，不做边缘延展拉伸。
        if getattr(self, "fill_mode", "stretch") == "pad":
            img = _pad_canvas(img, ox, oy, width, height)
        else:
            img = _fill_canvas(img, ox, oy, width, height)
        info = {"offset": (ox, oy), "zoom": zoom, "center": center,
                "clusters": [], "shown": 0, "teleports": [], "tp_labels": 0,
                "player": None}
        # ★ F238（2026-12-10 老板「第二章地图把 boss 点画成闪光星彩图标」）：
        #   顺序改「星彩簇先画 → 传送点后画」。原来传送点先画、星彩后贴透明爱心，
        #   同位置的传送点/星脉节点会被星星压掉；现在 POI 图标永远在最上层。
        #   （真正贴 boss 的点已在 sparkle_canvas_points 里按 POI_GUARD_* 保护圈排掉，
        #    这里只是把「万一还有漏的」兜住，保证任何情况下 POI 都不被星彩盖住。）
        if sparkles and self.pts:
            # ★ F239（2026-12-11 老板「UI 地图不会实时更新了」）：这整段是 F238 新加的
            #   绘制闸，任何异常都必须当场吃掉——它一抛，render() 就整体失败，UI 走
            #   「渲染失败」分支直接 return，地图永远停在旧帧（老板看到的"不实时更新"）。
            #   兜底策略：星彩画不成也要把地形/传送点/玩家照常贴上去。
            clusters = []
            _gp = []
            _dropped = []
            try:
                clusters = self.cluster(center, zoom, width, height, (ox, oy), cluster_px)
                # ★ F238：贴图前拿 boss/POI 的**屏幕坐标**做最后一道闸（详见 draw_clusters）
                _gp = self.guard_screen(center, zoom, width, height, (ox, oy))
                draw_clusters(img, clusters, guard_pts=_gp, dropped=_dropped)
            except Exception:
                info["sparkle_error"] = True
                logging.warning("F239：星彩簇绘制异常，本帧跳过星彩只贴底图", exc_info=True)
                clusters, _dropped = [], []
            info["clusters"] = clusters
            info["sparkle_dropped"] = _dropped
            info["shown"] = max(0, sum(c["n"] for c in clusters)
                                - sum(int(x["n"]) for x in _dropped))
        if teleports:
            tps = self.teleport_screen(center, zoom, width, height, (ox, oy))
            info["teleports"] = tps
            info["tp_labels"] = draw_teleports(img, tps)
        if player:
            info["player"] = self.draw_player(img, player, center, zoom, width, height,
                                              (ox, oy))
        if hud and info.get("player"):
            draw_hud(img, info)
        return img, info

    def guard_screen(self, center, zoom, width, height, offset):
        """★F238：boss/POI 保护点的屏幕坐标 [(sx, sy, 名字)]，给 draw_clusters 兜底用。

        数据层 sparkle_canvas_points() 已按 POI_GUARD_M 世界距离排除贴 boss 的星彩点；
        但图标是固定像素尺寸（ICON_BASE~ICON_MAX），缩放一变它在**世界**里覆盖的范围就变
        （contain 全图时 34px ≈ 91m 宽），所以还要在屏幕坐标系上再判一次，才谈得上
        「boss 点绝不被星彩图标盖住」。
        """
        out = []
        for nm, wx, wy in _poi_guard_points(getattr(self, "region", None)):
            # ★ F239：单点异常不许连累整帧（project 坐标异常/POI 字段脏都会抛）
            try:
                pos = self.project(wx, wy, center, zoom, width, height, offset)
                if not pos:
                    continue
                sx, sy = pos
                if sx != sx or sy != sy:      # NaN 保护
                    continue
                out.append((float(sx), float(sy), "boss:" + str(nm)))
            except Exception:
                continue
        return out

    def player_screen(self, player, center, zoom, width, height, offset):
        """玩家画布坐标 → 屏幕像素。"""
        try:
            px, py = float(player[0]), float(player[1])
        except (TypeError, ValueError, IndexError):
            return None
        sx, sy = self.project(px, py, center, zoom, width, height, offset)
        if sx != sx or sy != sy:
            return None
        return sx, sy

    def draw_player(self, img, player, center, zoom, width, height, offset):
        """在图上画玩家：黄色箭头指朝向 + 白色圆环 + 左下角坐标/朝向。

        老板第 2 问「UI 地图上没有玩家位置提示，把 map 这一段复制下来」：
        抄的是 AP 悬浮窗 bsm/overlay.py 的做法——那里把 bsm/render.player_marker(heading)
        按朝向旋转后贴在画布正中；助手这张图是固定视角（不是以玩家为中心滚动），
        所以不能贴正中，改成按 project() 把玩家投影出来的真实屏幕位置画标记。
        """
        pos = self.player_screen(player, center, zoom, width, height, offset)
        if pos is None:
            return None
        sx, sy = pos
        heading = player[2] if len(player) > 2 else None
        draw_player_marker(img, sx, sy, heading)
        return {"sx": sx, "sy": sy, "px": float(player[0]), "py": float(player[1]),
                "heading": heading,
                "src": player[3] if len(player) > 3 else None,
                "in_view": (-20 <= sx <= width + 20 and -20 <= sy <= height + 20)}


def _pad_canvas(img, ox, oy, width, height, bg=(10, 12, 16)):
    """★ F313：把 viewport_image 返回的图**按原样**贴进 width×height 画布，空白填底色。

    与 `_fill_canvas` 的唯一区别：空白处**不做边缘像素延展**。
    全图（contain）时 8192 方图渲染出来是 min(w,h) 见方的方图，宽扁画布左右必然留边；
    旧代码用"复制最近一行/列"把边填满，等于把地图左右各拉长一截，老板看到的就是
    「全图像素偏移、拉伸很难看」。这里改成底色留边，地图本体长宽比严格 1:1。
    offset 语义不变（小图贴在画布的 (ox, oy)），因此闪光/传送点/玩家的投影坐标不受影响。
    """
    ox, oy = int(round(ox or 0)), int(round(oy or 0))
    if img.size == (width, height) and ox == 0 and oy == 0:
        return img
    canvas = Image.new("RGB", (width, height), bg)
    canvas.paste(img, (ox, oy))
    return canvas


def _fill_canvas(img, ox, oy, width, height):
    """把 viewport_image 返回的（可能更小的）图铺满 width×height 画布，无黑边。

    offset 语义：小图应贴在画布的 (ox, oy) 处。空白部分用最近边缘像素延展，
    这样缩小地图时四周是地形颜色的延续，而不是一圈黑。
    """
    ox, oy = int(round(ox or 0)), int(round(oy or 0))
    if img.size == (width, height) and ox == 0 and oy == 0:
        return img
    try:
        import numpy as np
    except Exception:
        canvas = Image.new("RGB", (width, height), (10, 12, 16))
        canvas.paste(img, (ox, oy))
        return canvas
    arr = np.asarray(img.convert("RGB"))
    h, w = arr.shape[:2]
    ys = np.clip(np.arange(height) - oy, 0, h - 1)
    xs = np.clip(np.arange(width) - ox, 0, w - 1)
    return Image.fromarray(arr[ys][:, xs], "RGB")


PLAYER_COLOR = (255, 205, 60)        # 玩家标记：金黄（与青色传送点、紫色闪光都不撞色）
PLAYER_RING = (255, 255, 255)


def draw_player_marker(img, sx, sy, heading=None):
    """玩家标记：朝向箭头 + 金黄圆点 + 白描边（朝向未知时只画圆点）。"""
    draw = ImageDraw.Draw(img, "RGBA")
    R = 9
    # 深色底衬，压在黄色扫描层/浅色地形上也能看见
    draw.ellipse([sx - R - 4, sy - R - 4, sx + R + 4, sy + R + 4], fill=(8, 10, 16, 150))
    if heading is not None:
        try:
            ang = math.radians(float(heading))
        except (TypeError, ValueError):
            ang = None
        if ang is not None:
            # 屏幕坐标 y 向下；heading 0°=正北(上)，顺时针。箭头尖端 = 朝向。
            tip = R + 15
            w = 0.42
            pts = [(sx + tip * math.sin(ang), sy - tip * math.cos(ang)),
                   (sx + R * math.sin(ang + w), sy - R * math.cos(ang + w)),
                   (sx + R * math.sin(ang - w), sy - R * math.cos(ang - w))]
            draw.polygon(pts, fill=PLAYER_COLOR + (245,),
                         outline=PLAYER_RING + (240,))
    draw.ellipse([sx - R, sy - R, sx + R, sy + R], fill=PLAYER_COLOR + (255,),
                 outline=PLAYER_RING + (255,), width=2)
    draw.ellipse([sx - 3, sy - 3, sx + 3, sy + 3], fill=(24, 18, 8, 235))


def draw_hud(img, info):
    """左下角一行定位文字：坐标 / 朝向 / 定位来源。"""
    pl = info.get("player") or {}
    if not pl:
        return
    txt = "你 %d,%d" % (pl.get("px") or 0, pl.get("py") or 0)
    if pl.get("heading") is not None:
        txt += "  %d°" % int(round(pl["heading"]))
    if pl.get("src"):
        txt += "  (%s)" % pl["src"]
    draw = ImageDraw.Draw(img, "RGBA")
    f = _font(11)
    bb = draw.textbbox((0, 0), txt, font=f)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    x, y = 8, img.size[1] - th - 10
    draw.rectangle([x - 4, y - 3, x + tw + 4, y + th + 3], fill=(8, 10, 16, 170))
    try:
        draw.text((x, y), txt, font=f, fill=(255, 235, 170, 250),
                  stroke_width=1, stroke_fill=(6, 8, 12, 220))
    except TypeError:
        draw.text((x, y), txt, font=f, fill=(255, 235, 170, 250))


def draw_teleports(img, items, color=TELEPORT_COLOR):
    """画传送点：青色菱形小图标 + 名字（白字黑描边），重叠的标签自动跳过不叠字。

    items: [(name, sx, sy)]。返回真正标出名字的条数。
    """
    if not items:
        return 0
    draw = ImageDraw.Draw(img, "RGBA")
    W, H = img.size
    f = _font(11)
    placed = []

    def _hit(box):
        for a in placed:
            if not (box[2] < a[0] or box[0] > a[2] or box[3] < a[1] or box[1] > a[3]):
                return True
        return False

    labeled = 0
    for name, x, y in items:
        # teleport_screen 已按 ±40px 过滤视野，这里不再二次丢弃：
        # 2026-12-08 实测这层二次判断会把画布内的点误判掉，14 个点只剩 9 个标名。
        x, y = float(x), float(y)
        if x != x or y != y:              # NaN 防护
            continue
        r = 6
        # 图标：菱形 + 黑描边 + 白心，任何底色上都跳出来
        draw.polygon([(x, y - r - 1), (x + r + 1, y), (x, y + r + 1), (x - r - 1, y)],
                     fill=(12, 16, 22, 235))
        draw.polygon([(x, y - r), (x + r, y), (x, y + r), (x - r, y)],
                     fill=color + (238,), outline=(255, 255, 255, 240))
        draw.ellipse([x - 2, y - 2, x + 2, y + 2], fill=(255, 255, 255, 245))
        if not name:
            continue
        bb = draw.textbbox((0, 0), name, font=f)
        tw, th = bb[2] - bb[0], bb[3] - bb[1]
        # 老板要「所有传送点的名字都能看到」：右→左→上→下四个位置找空位，并把标签
        # 坐标夹回画布内（夹回后仍算有效）；四个方向都被占就强制标在右侧。
        # 旧逻辑"撞了就 continue"实测 14 个点只会标出 6 个，老板一眼看不到刷新点。
        cands = [(x + r + 4, y - th / 2.0 - 1),
                 (x - r - 4 - tw, y - th / 2.0 - 1),
                 (x - tw / 2.0, y - r - th - 4),
                 (x - tw / 2.0, y + r + 4)]
        chosen = None
        for bx, by in cands:
            bx = min(max(bx, 1.0), max(1.0, W - tw - 1.0))
            by = min(max(by, 1.0), max(1.0, H - th - 3.0))
            b = (bx - 2, by - 2, bx + tw + 2, by + th + 3)
            if _hit(b):
                continue
            chosen = (bx, by, b)
            break
        if chosen is None:
            bx = min(max(x + r + 4, 1.0), max(1.0, W - tw - 1.0))
            by = min(max(y - th / 2.0 - 1, 1.0), max(1.0, H - th - 3.0))
            chosen = (bx, by, (bx - 2, by - 2, bx + tw + 2, by + th + 3))
        bx, by, b = chosen
        placed.append(b)
        try:
            draw.text((bx, by), name, font=f, fill=(255, 255, 255, 250),
                      stroke_width=2, stroke_fill=(6, 10, 16, 235))
        except TypeError:                     # 老版 PIL 不支持描边
            draw.text((bx + 1, by + 1), name, font=f, fill=(6, 10, 16, 235))
            draw.text((bx, by), name, font=f, fill=(255, 255, 255, 250))
        labeled += 1
    return labeled


def draw_clusters(img, clusters, outline=(24, 18, 8), glow=FLASH_GLOW,
                  guard_pts=None, dropped=None):
    """在帧上画闪光簇：只贴透明底的图标图案 + 数量角标（第 3 问）。

    2026-12-08 老板「你地图上标的闪光图标搞成透明的，只要中间那个图案」：
      删掉原先的黑色底衬圆、紫色实心圆盘、白色靶标十字和外环描边——那些都是为了让
      图标在深色地形上"被看见"而加的人造底盘，恰恰就是老板说的"不透明"。
      现在只 paste 抠过背景的 PNG（alpha 通道生效），簇数量用右下角一个小红角标表示。
    大簇仍然加大图标尺寸 + 相邻簇外推，保证数量多的位置不互相压死。
    """
    if not clusters:
        return img
    draw = ImageDraw.Draw(img, "RGBA")
    # 2026-12-08 二次合并：整图 fit 时相邻簇只差 20~30px，图标必然叠成一团（实测
    # 4 簇挤在 56x62px 里只看得出一个模糊图标）。显示阶段按 MERGE_PX 再聚一次，
    # 数量相加，落成一个又大又清楚的图标。
    MERGE_PX = 48.0
    merged = []
    for c in sorted(clusters, key=lambda c: -c["n"]):
        cx, cy = float(c["x"]), float(c["y"])
        _cv = int(c.get("v", 1))
        for m in merged:
            if math.hypot(cx - m["x"], cy - m["y"]) <= MERGE_PX:
                m["n"] += c["n"]
                m["parts"].append(c)
                if _cv == 0:          # ★ F292：任一子簇未验证 → 合并后仍是虚标
                    m["v"] = 0
                # ★ F405：合并后取最远那条的字符数/距离，避免远的被近的"提亮"
                if int(c.get("dd", 0) or 0) > int(m.get("dd", 0) or 0):
                    m["dd"] = int(c.get("dd", 0) or 0)
                _cg = c.get("gap")
                if _cg is not None and (m.get("gap") is None or float(_cg) > float(m["gap"])):
                    m["gap"] = float(_cg)
                break
        else:
            merged.append({"x": cx, "y": cy, "n": c["n"], "parts": [c], "v": _cv,
                           "dd": int(c.get("dd", 0) or 0), "gap": c.get("gap")})
    merged.sort(key=lambda m: -m["n"])
    placed = []
    for c in merged:
        n = c["n"]
        size = ICON_BASE if n <= 1 else min(ICON_MAX, ICON_BASE + 8 * int(math.log2(n)))
        cx, cy = float(c["x"]), float(c["y"])
        for (px, py, ps) in placed:      # 与已画簇的间距不足就外推
            dx, dy = cx - px, cy - py
            d = math.hypot(dx, dy) or 1.0
            need = (size + ps) * 0.62
            if d < need:
                cx, cy = px + dx / d * need, py + dy / d * need
        ic = _icon(size)
        # ★ F292（2026-12-16 老板口径）：v=0 是「3D UI 只见、小地图还没确认」的候选点，
        #   按半透明虚标画——老板原话「超出精确标记 100m 的按半透明标记」；
        #   v=1 是小地图读到标记后 100m 内合并出来的精确标，实心不透明。
        # ★ F308（2026-12-17 老板「半透明太透了，透明度降低」）：42% → 74%，
        #   虚标仍可区分，但不再淡到看不清。
        _soft = int(c.get("v", 1)) == 0
        if _soft and ic is not None:
            # ★ F405（2026-12-24 老板第 5 问）：虚标按 UI 数字字符数分档减淡——
            #   「超出 100m，也就是 4 个字符后，虚标的颜色进一步减淡，150m 几乎看不见」。
            #   3 字符(10~99m)=0.74 现状不变；4 字符(100~999m)=0.18；5+ 字符=0.10。
            #   见 SOFT_TIERS / soft_alpha_for()，可用 FLY_SOFT_TIERS 调参。
            try:
                _a = soft_alpha_for(c.get("dd", 0), c.get("gap"))
            except Exception:
                _a = SOFT_ALPHA
            try:
                ic = ic.copy()
                ic.putalpha(ic.getchannel("A").point(lambda _p: int(_p * _a)))
            except Exception:
                _soft = False
        gw, gh = (ic.size if ic is not None else (size, size))
        # ★ F238（2026-12-10 老板「第二章地图把 boss 点画成闪光星彩图标」）：
        #   屏幕级最后一道闸——这个图标真正要贴的位置如果压到 boss/POI，就整簇不画。
        #   数据层的 30m 保护圈（POI_GUARD_*）管「世界坐标贴太近」，
        #   这里管「缩放/簇放大/相邻外推之后图标框仍然盖住了 boss」，两者互补：
        #   contain 全图时 1px≈2.69m，34px 图标半径≈45m，光靠 30m 世界圈挡不住。
        if guard_pts:
            _hit = None
            for (_gx, _gy, _gnm) in guard_pts:
                if abs(cx - _gx) <= gw / 2.0 and abs(cy - _gy) <= gh / 2.0:
                    _hit = (_gnm, _gx, _gy)
                    break
            if _hit:
                if dropped is not None:
                    dropped.append({"poi": _hit[0], "n": int(n),
                                    "icon": [round(cx, 1), round(cy, 1)],
                                    "poi_xy": [round(_hit[1], 1), round(_hit[2], 1)],
                                    "size": int(size)})
                continue
        placed.append((cx, cy, size))
        if ic is not None:
            w, h = ic.size
            img.paste(ic, (int(round(cx - w / 2.0)), int(round(cy - h / 2.0))), ic)
        else:
            # 图标缺失（素材不存在/抠图失败）时退化为一个紫色亮点，绝不静默不画。
            r = size / 2.0
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=glow + (245,),
                         outline=(255, 255, 255, 250), width=2)
        if n > 1:
            txt = str(n) if n < 100 else "99+"
            f = _font(max(10, int(size * 0.42)))
            bb = draw.textbbox((0, 0), txt, font=f)
            tw, th = bb[2] - bb[0], bb[3] - bb[1]
            bx, by = cx + size * 0.34, cy + size * 0.30
            draw.ellipse([bx - tw / 2 - 4, by - th / 2 - 4, bx + tw / 2 + 4, by + th / 2 + 4],
                         fill=(200, 36, 36, 238), outline=(255, 255, 255, 235), width=1)
            draw.text((bx - tw / 2, by - th / 2 - 1), txt, font=f, fill=(255, 255, 255, 255))
    return img


def available():
    return IMPORT_ERROR is None
