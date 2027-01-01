# -*- coding: utf-8 -*-
"""星彩/闪光标识 UI 记录器（第一版）
目标：游戏画面里出现"星彩闪光标识 UI"时，记录它的大概位置（AP 世界坐标 + 截图），
      让用户事后知道"哪里有星彩"，不做精灵个体细节识别（第二版再说）。

检测依据：紫粉色图标本体（H≈118-178, S>=55, V>=90）+ 内部白高光，
          尺寸 8~60px，形状近似方/圆，位于屏幕中下部画面区（屏蔽小地图与底栏 UI）。

用法：
  pythonw sparkle_watch.py probe          # 抓 1 帧，报告是否命中，写标注图
  pythonw sparkle_watch.py watch [秒]     # 连续监视，命中即记录到 marks_sparkle.jsonl
"""
import os, sys, json, time, ctypes, subprocess
import numpy as np, cv2

try:
    import wgrab as _WG                 # 统一抓屏层（PrintWindow 优先 + 空白帧检测 + 遮挡保护）
except Exception:                       # 单独跑本脚本 / wgrab 缺失时退回本模块旧实现
    _WG = None

HERE = os.path.dirname(os.path.abspath(__file__))
REC_DIR = os.path.join(HERE, "marks")
TPL_PATH = os.path.join(HERE, "tpl_sparkle.png")
JSONL = os.path.join(REC_DIR, "sparkle_log.jsonl")
JPG_DIR = os.path.join(REC_DIR, "sparkle")
MAP_DIR = os.path.join(REC_DIR, "sparkle_map")     # 按 M 的大地图截图
os.makedirs(JPG_DIR, exist_ok=True)
os.makedirs(MAP_DIR, exist_ok=True)

# --- 截图节制：★ F161（2026-12-09 老板）——「找到闪光后截图」功能已作废，以下常量只为兼容而留 ---
#   作废理由：老板原话「现在有直接标记在 UI 界面地图的功能，可以删除那个功能了」。
#   UI 地图（助手界面 运行页）已能实时打点，再存图只是白占磁盘、还拖慢命中处理。
#   常量名保留是因为 tp_ring.py 运行期会写 SW.MAP_SHOT=False，删了会 AttributeError。
SHOTS_PER_POINT = 0         # 已作废（0=不再补场景图）
SHOT_GAP = 12.0             # 已作废
MIN_SHOT_SEC = 5.0          # 已作废
MAP_SHOT = False            # 已作废（命中不再按 M 截大地图）
# v26（2026-12-07 实测结论）：飞行途中按 M 截大地图必须关掉。
#   代价：一次 map_shot 要 2.4s 等图 + 收图 2 次识别，合计 5~8s，期间 W 被松、角色停在原地；
#   连锁后果：抬升脱障被"速度 0.0 m/s"误触发、闪光轨迹在开图黑屏时被误判"消失"而重复闭合、
#   整段扫描几乎不前进（实测 80s 只挪了 200m）。精灵位置保存靠坐标 + 局部截图已足够，
#   需要大地图留档时手工跑：python sparkle_watch.py --mode map
MAP_SHOT_PER_POINT = 1      # 每个点最多几张大地图
MAP_WAIT = 2.4              # s：按 M 后等地图加载
VK_M = 0x4D

# --- 检测参数（可在线调）---
H_LO, H_HI = 118, 178
S_MIN, V_MIN = 55, 90
AREA_MIN, AREA_MAX = 22, 3000
SIDE_MIN, SIDE_MAX = 6, 62
ASPECT = (0.45, 2.2)
WHITE_RATIO = 0.05          # 图标内白高光占比下限
# --- 天空帧门控：画面几乎全是天空/云时，说明飞得过高、镜头朝天，
#     此时闪光标识 UI 因超出有效距离（约 150m）不会出现，检测结果必为误报，直接跳过 ---
SKY_GUARD = True
SKY_BLUE_MIN = 0.72        # 上半画面天空蓝占比下限
SKY_LOWGRAD_MIN = 0.40     # 上半画面极平滑（无地形纹理）占比下限
SKY_GROUND_MAX = 0.30      # 全屏地形色（绿/棕/土）占比上限
SKY_CACHE_SEC = 1.5        # 秒：sky_state() 无参调用时缓存的有效期，超时自动抓帧重判
_LAST_METRICS = {"blue": 0.0, "ground": 0.0, "lowgrad": 0.0, "sky": False, "t": 0.0}
# ★ F272：最近一帧每条命中的「白色距离数值」证据（shadow）。
#   detect() 的 5 元组签名被 fly_sweep / 助手界面 多处消费，不改签名，只旁路寄存。
_LAST_DD = [None]
# ★ F292（2026-12-16）：最近一帧的画面尺寸 (w, h)，给「3D UI 命中 → 世界坐标粗估」用。
#   detect() 的返回签名不动（多处按 5 元组消费），只旁路寄存。
_LAST_WH = [None]
# 画面屏蔽区（窗口坐标比例）：左上小地图 / 右上任务 / 底部技能栏 / 左右黑边
UI_BLOCK = [(0.00, 0.00, 0.15, 0.19),          # 左上小地图
            (0.84, 0.00, 1.00, 1.00),          # 右侧队伍头像/任务栏整条
            (0.00, 0.80, 1.00, 1.00),          # 底部技能栏
            (0.00, 0.00, 0.04, 1.00),          # 左黑边
            (0.00, 0.00, 1.00, 0.05)]          # 顶部边条


def _hwnd(title="AzurPromilia"):
    u = ctypes.windll.user32
    res = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(h, l):
        n = u.GetWindowTextLengthW(h)
        if n:
            b = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(h, b, n + 1)
            if title.lower() in b.value.lower() and u.IsWindowVisible(h):
                res.append(h)
        return True
    u.EnumWindows(cb, 0)
    return res[0] if res else 0


class _RECT(ctypes.Structure):
    _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _BIH(ctypes.Structure):
    _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32), ("biHeight", ctypes.c_int32),
                ("biPlanes", ctypes.c_uint16), ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                ("biSizeImage", ctypes.c_uint32), ("biXPelsPerMeter", ctypes.c_int32),
                ("biYPelsPerMeter", ctypes.c_int32), ("biClrUsed", ctypes.c_uint32), ("biClrImportant", ctypes.c_uint32)]


def grab(hwnd=None):
    """抓游戏客户区（BGR），坐标系与 win_lock / minimap_bound / fly_sweep 一致，失败返回 None。

    2026-12-09 合并：主路径改走统一抓屏层 wgrab（PrintWindow 优先 + 空白帧检测 +
    遮挡保护 + 仅前台才允许 BitBlt 兜底），与项目其它抓屏入口同一底座；
    wgrab 缺失或彻底失败时才回退本模块旧实现 _grab_local（保留作兜底分支，不删）。
    """
    hwnd = hwnd or _hwnd()
    if not hwnd:
        return None
    if _WG is not None:
        try:
            img = _WG.grab(hwnd)            # 客户区 BGR；失败返回 None
            if img is not None and getattr(img, "size", 0):
                return img
        except Exception:
            pass
    return _grab_local(hwnd)


def _grab_local(hwnd=None):
    """【兜底分支】本模块旧实现：自己 PrintWindow 抓整窗后裁客户区。
    wgrab 不可用时才走这里；无空白帧检测、无遮挡保护（被遮挡可能拿到遮挡窗口画面）。"""
    u, g = ctypes.windll.user32, ctypes.windll.gdi32
    if not hwnd:
        return None
    r = _RECT(); u.GetWindowRect(hwnd, ctypes.byref(r))
    w, h = r.r - r.l, r.b - r.t
    if w < 200 or h < 200:
        return None
    hdc = u.GetWindowDC(hwnd); mdc = g.CreateCompatibleDC(hdc)
    bmp = g.CreateCompatibleBitmap(hdc, w, h); g.SelectObject(mdc, bmp)
    u.PrintWindow(hwnd, mdc, 2)
    bi = _BIH(); bi.biSize = ctypes.sizeof(_BIH); bi.biWidth = w; bi.biHeight = -h
    bi.biPlanes, bi.biBitCount, bi.biCompression = 1, 32, 0
    buf = ctypes.create_string_buffer(w * h * 4)
    g.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
    img = np.frombuffer(buf, np.uint8).reshape(h, w, 4)[:, :, :3].copy()
    g.DeleteObject(bmp); g.DeleteDC(mdc); u.ReleaseDC(hwnd, hdc)

    # 裁到客户区：偏移 = 客户区原点 - 窗口原点（随 DPI/边框自动变化）
    try:
        cr = _RECT(); u.GetClientRect(hwnd, ctypes.byref(cr))
        pt = _POINT(0, 0); u.ClientToScreen(hwnd, ctypes.byref(pt))
        cx, cy = pt.x - r.l, pt.y - r.t
        cw, ch = cr.r - cr.l, cr.b - cr.t
        if 200 <= cw <= w and 200 <= ch <= h and 0 <= cx and 0 <= cy:
            img = img[cy:cy + ch, cx:cx + cw].copy()
    except Exception:
        pass
    return img


def frame_metrics(img):
    """返回 (blue, ground, lowgrad)：上半天空蓝占比 / 全屏地形色占比 / 上半极平滑占比。"""
    h = img.shape[0]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    Hh = hsv[:, :, 0].astype(np.int16)
    Ss, Vv = hsv[:, :, 1], hsv[:, :, 2]
    t = max(1, int(h * 0.6))
    blue = float(((Hh[:t] >= 95) & (Hh[:t] <= 135) & (Ss[:t] >= 40) & (Vv[:t] >= 60)).mean())
    ground = float(((Hh >= 18) & (Hh <= 95) & (Ss >= 35) & (Vv >= 45)).mean())
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    sob = np.abs(cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3))
    lowgrad = float((sob[:t] < 8.0).mean())
    return blue, ground, lowgrad


def sky_state(img=None, max_age=None):
    """判定当前帧是否"天空/高空视角"。img=None 时复用近期缓存，缓存过期(>SKY_CACHE_SEC)自动抓一帧重新判定。
    返回 dict。调用方（高度纠正）依赖这里给出真实结论，不能再只回一个空缓存。"""
    if img is None:
        age = time.time() - float(_LAST_METRICS.get("t", 0.0) or 0.0)
        if _LAST_METRICS.get("t", 0.0) <= 0 or age > (SKY_CACHE_SEC if max_age is None else max_age):
            try:
                img = grab()
            except Exception:
                img = None
    if img is not None:
        try:
            blue, ground, lowgrad = frame_metrics(img)
            sky = (blue >= SKY_BLUE_MIN and lowgrad >= SKY_LOWGRAD_MIN and ground <= SKY_GROUND_MAX)
            _LAST_METRICS.update(blue=blue, ground=ground, lowgrad=lowgrad, sky=bool(sky), t=time.time())
        except Exception:
            pass
    return dict(_LAST_METRICS)


_HERE_DIR = os.path.dirname(os.path.abspath(__file__))
FLASH_TPL = os.path.join(_HERE_DIR, "assets", "flash_icon_hd.png")
FLASH_SHOT_DIR = os.path.join(_HERE_DIR, "marks", "sparkle_hits")
_JUDGE = [None]
_SHOT_GATE = {"t": 0.0, "x": 0, "y": 0}


_POSE = {"t": 0.0, "kind": None}


def pose_now(img=None, max_age=0.0):
    """当前人物姿态（F126，2026-12-08 老板要求，优先级高）。
    懒加载 pose_state，失败一律返回 None，绝不影响闪光主链。
    img 给定时按该帧更新并返回；img=None 且缓存超过 max_age 返回缓存值（不额外抓帧）。"""
    if img is None and (time.time() - _POSE["t"]) <= max_age:
        return _POSE["kind"]
    try:
        import pose_state as _ps
        tr = _ps.tracker()
        if img is None:
            try:
                img = grab()
            except Exception:
                return tr.snapshot().get("pose")
        r = tr.update(img)
        _POSE.update(t=time.time(), kind=r.get("pose"))
        return r.get("pose")
    except Exception:
        return _POSE["kind"]


def _judge():
    """懒加载统一判据（模板只读一次）"""
    if _JUDGE[0] is None:
        import sparkle_judge as sj
        _JUDGE[0] = sj.Judge(FLASH_TPL)
    return _JUDGE[0]


# ★ F272-B：当前所在大地图（xysg/fls），只用于给现场样本打 region 标签。
_REGION = [""]
# ★ F274：可注册的「当前在哪张图」实时取值函数（返回 "xysg"/"fls"/""）。
#   之前 region 只在启动时按 --region 设一次，站错图就整批记错；现在后台采样每 1s 跟一次。
_REGION_GET = [None]


def set_region_getter(fn):
    """注册实时 region 取值函数（无参、返回 xysg/fls/""）。传 None 取消。"""
    _REGION_GET[0] = fn
    return True


def set_region(reg):
    """由 UI 现场 worker 或扫荡段告知当前地图，样本文件名/台账据此归档。"""
    try:
        _REGION[0] = str(reg or "")
        if _JUDGE[0] is not None:
            _JUDGE[0].region = _REGION[0]
        # ★ F273（2026-12-13）：轨迹也要知道自己在哪张大地图上。
        #   否则 sparkle_tracks.jsonl 里没有 region，embed_map 只能把全部轨迹按 xysg 画，
        #   第二张图（fls）扫到的闪光永远进不了 fls 图。
        if _TR[0] is not None:
            _TR[0].set_region(_REGION[0])
    except Exception:
        pass
    return _REGION[0]


def _announce(img, det):
    """命中提示：**只响铃，不再落截图**（F161，2026-12-09 老板）。

    老板原话：「有找到闪光后截图的命令，但是现在有直接标记在 UI 界面地图的功能，可以删除那个功能了」。
    所以这里去掉 `sparkle_judge.Judge.save_hit()` 的落盘，剩下的「一眼知道在哪」交给
    助手界面 运行页的地图实时标记（sparkle_live.jsonl → UI 打点）。
    同一位置 8 秒内只提示一次，避免一次闪光刷一屏。"""
    now = time.time()
    if now - _SHOT_GATE["t"] < 8.0 and \
       abs(det[0] - _SHOT_GATE["x"]) < 80 and abs(det[1] - _SHOT_GATE["y"]) < 80:
        return
    _SHOT_GATE.update(t=now, x=det[0], y=det[1])
    try:
        import sparkle_judge as sj
        sj.beep(strong=float(det[4]) >= 0.93)
    except Exception:
        pass


def detect(img):
    """返回 [(cx, cy, w, h, score)]，坐标为窗口客户像素。

    2026-12-07 起改用统一判据 sparkle_judge.Judge（模板本体 + 框内紫色 双判据）：
    HSV 只负责出候选，模板负责确认本体；天空只记录不再否决整帧。
    实测召回 97.1% / 大地图误报 0.3%（旧 HSV 纯色判据为 97.1% / 21.6%）。
    """
    if img is None:
        return []
    try:
        _j = _judge()
        _j.region = _REGION[0]      # F272-B：样本归档带 region
        hits, meta = _j.judge(img)
    except Exception:
        return []
    try:
        _LAST_METRICS.update(blue=meta.get("blue", 0.0), ground=meta.get("ground", 0.0),
                             lowgrad=meta.get("lowgrad", 0.0),
                             sky=bool(meta.get("sky")), t=time.time())
    except Exception:
        pass
    try:
        _LAST_DD[0] = [int(h.get("dd", 0) or 0) for h in hits]
    except Exception:
        pass
    try:
        _LAST_WH[0] = (int(img.shape[1]), int(img.shape[0]))
    except Exception:
        pass
    return [(h["cx"], h["cy"], h["w"], h["h"], h["score"]) for h in hits]


def last_dd():
    """★ F272：最近一次 detect() 每条命中的白色距离数值证据（图标后排排的白字字形数）。

    0/1 表示没看到成排的数值；>=2 才可能是真的「距离 xxx」。当前只作台账证据，
    **不参与收判**（266 帧离线回放里只有 1 帧能看到数值行，样本不够定阈值）。
    """
    v = _LAST_DD[0]
    return list(v) if v else []


# ★ F292（2026-12-16 老板口径）：3D UI 只见 → 半透明虚标（v=0），小地图确认 → 实标（v=1）。
# ★ F382（2026-12-23 老板拍板，收益最大风险最小的一条）：
#   病根：F292 的虚标位置拿 `dd` 当**米数**用，而 `dd` 是 `sparkle_judge.distance_digits()`
#   数出来的**白色字形个数（1~4）**，不是距离数值 —— 于是世界坐标只从玩家位置挪 2~4 米，
#   真目标却在几百米外，地图上就是「差几百米」的假点，老板白跑。
#   老板口径（2026-12-23 原话）：「拿不到真实坐标，就标记虚的……只要在大致范围，我就能找到，
#   最多找漏了，但是虚假标记是让我白跑一次。」
#   所以此后的硬规矩：**没有真实距离数值（米）就不许算世界坐标**。
#   宁可落「玩家当前位置 + 方位角 + conf_m 大值」这条明确低可信的虚标，也不落一个假精确点。
#   真距离只能来自真 OCR（F383 待做），在 OCR 上线前本函数一律返回 None。
_FOV_H = [float(os.environ.get("FLY_SPARKLE_FOV_H", "90") or 90.0)]
_AZ_GUESS = [os.environ.get("FLY_SPARKLE_AZ_GUESS", "1")
             not in ("0", "false", "False", "off")]
# 拿不到真实距离时，虚标的 conf_m 大值（米）：只表达「这一带，具体多远不知道」
CONF_FAR_M = 250.0

# ★ F420（2026-12-24 老板口径：「F382 做了，但是别上线，作为对照测试」）
#   把 F382 的遗留「真距离依赖真 OCR」接通，原先默认关闭当对照。
# ★ F472（2026-12-31 老板拍板：「以现在这个实际的截图，OCR 确认的米数 m 数字为判断点，
#   同时采集的小地图位置为准，这么做」）—— 本功能正式上线，默认值改为**开启 + apply**：
#     · 判断点 = 当帧截图上闪光图标下方那个距离数字（OCR 读出的真米数 m），
#       闪光簇合并中心、虚标/实标分档、减淡档位全部只认这个 m（见 embed_map F472）；
#     · 落点 = 同一帧截图里的小地图定位结果（mm_pose()，不再用 read_pos 的缓存解）；
#   仍保留环境变量回退：FLY_SPARKLE_DIST_OCR=0 可关回老行为，
#   FLY_SPARKLE_DIST_OCR_MODE=record 可只记对照字段不改落点（排障用）。
_DIST_OCR = [os.environ.get("FLY_SPARKLE_DIST_OCR", "1").strip().lower()
             not in ("0", "", "false", "off", "no")]
_DIST_OCR_MODE = [(os.environ.get("FLY_SPARKLE_DIST_OCR_MODE", "apply") or "apply").strip().lower()]
DIST_OCR_MIN_CONF = 0.70      # 单通道最低置信
_DIST_OCR_AGREE_M = 8.0       # 严/松双掩码读数差 <= 8m 才算一致取均值
_DIST_LAST = [{}]             # 最近一次 OCR 对照结果（只供日志/UI 回看，不参与判定）


def ocr_dist_m(img, bx, by, bw, bh):
    """★ F420 对照：单帧读图标下方真实距离（米）。纯只读，不判定、不落点。

    严/松双掩码各读一次（与 F385 digit_ocr 同一套模板）：
      · 两通道都成功且差值 <= _DIST_OCR_AGREE_M → 取均值，why=agree；
      · 否则取 conf 较高的单通道，why=single；
      · conf 全低于 DIST_OCR_MIN_CONF 或读不出 → m=None，why=no_read。
    返回 dict：m / conf / both(两通道原始读数) / why
    """
    out = {"m": None, "conf": None, "both": [], "why": ""}
    if img is None:
        out["why"] = "no_img"
        return out
    try:
        import digit_ocr as _do
    except Exception as _e:
        out["why"] = "no_module:%s" % _e
        return out
    ib = (int(round(bx - bw / 2.0)), int(round(by - bh / 2.0)), int(bw), int(bh))
    got = []
    for _vth, _sth in ((183, 88), (160, 110)):
        try:
            _r = _do.read_distance(img, ib, vth=_vth, sth=_sth)
        except Exception:
            _r = {"ok": False}
        if _r.get("ok") and _r.get("s") is not None:
            got.append((int(_r["s"]), float(_r.get("conf") or 0.0)))
    out["both"] = got
    _good = [(s, c) for (s, c) in got if c >= DIST_OCR_MIN_CONF and s > 0]
    if not _good:
        out["why"] = "no_read"
        return out
    if len(_good) >= 2 and abs(_good[0][0] - _good[1][0]) <= _DIST_OCR_AGREE_M:
        out["m"] = int(round((_good[0][0] + _good[1][0]) / 2.0))
        out["conf"] = round(min(_good[0][1], _good[1][1]), 3)
        out["why"] = "agree"
        return out
    _good.sort(key=lambda t: -t[1])
    out["m"] = int(_good[0][0])
    out["conf"] = round(_good[0][1], 3)
    out["why"] = "single"
    return out


def ui_guess_world(st, bx, by, dd, dist_m=None):
    """3D UI 命中框 + 玩家位姿 + **真实距离(米)** → (x, y, conf_m) 世界坐标。

    ★ F382 重要：`dd` 是白色字形**个数**，不是米数，禁止再拿它算坐标。
    只有 `dist_m`（真 OCR 读出的米数，或人工/调试显式传入的真值）> 0 才算坐标；
    否则返回 None，调用方落「玩家位置 + 方位角 + conf_m=CONF_FAR_M」的虚标。

    - 罗盘朝向 heading（0=北，顺时针）换算成画布方向：dx=sin, dy=-cos（画布 y 轴向南增大）；
    - conf_m = 距离误差 8% + 方位误差（FOV 假设不确定度的一半）。
    """
    try:
        import math as _m
        px, py = float(st.get("x")), float(st.get("y"))
        hd = float(st.get("heading") or 0.0)
        d = float(dist_m or 0)
    except (TypeError, ValueError):
        return None
    if d <= 0:
        return None
    wh = _LAST_WH[0]
    if not wh:
        return None
    W = float(wh[0]) or 1.0
    fov = float(_FOV_H[0])
    off = (float(bx) - W / 2.0) / W          # -0.5(左缘) .. +0.5(右缘)
    az = _m.radians(hd + off * fov)
    try:
        import embed_map as em
        k = float(em.M_PER_UNIT) or 0.30518
    except Exception:
        k = 0.30518
    gx = px + _m.sin(az) * d / k
    gy = py - _m.cos(az) * d / k
    conf = d * 0.08 + d * (_m.radians(fov) * 0.5) * 0.5
    return (gx, gy, conf)


def ui_guess_az(st, bx):
    """★ F382：屏幕横向偏角 → 世界方位角(度，0=北，顺时针)。

    只给「方位」这一条可信信息用：拿不到真实距离时，虚标落在玩家当前位置，
    靠 az 告诉老板「那个方向有货」，不假装知道多远。
    """
    try:
        wh = _LAST_WH[0]
        if not wh:
            return None
        hd = float(st.get("heading") or 0.0)
        W = float(wh[0]) or 1.0
        fov = float(_FOV_H[0])
        off = (float(bx) - W / 2.0) / W
        return round((hd + off * fov) % 360.0, 1)
    except (TypeError, ValueError, AttributeError):
        return None


# ★ F273（2026-12-13）：发现即落账（true hit → sparkle_live.jsonl 当场一条）
#   老板口径「第二张图里看不到闪光 UI」的落账侧断点：
#   旧链路要等轨迹器攒够 MIN_HITS=2 帧且 MIN_SEC=1.0s 才落盘，飞行 400m/段的高速掠过
#   常常只采到 1 帧，单帧轨迹被直接丢弃 → track 没有、live 也没有 → 地图上什么都没有。
#   这里对"判据已经放行的命中"直接落一条 live（带 region / score / dd），
#   写的是助手 UI 现场探测那张同一张表，去重口径也一致（同处 5 分钟只记一次）。
_SPARKLE_TAP = [os.environ.get("FLY_SPARKLE_TAP", "1") not in ("0", "false", "False", "off")]
_TAP_LAST = [None]          # (玩家x, 玩家y, 屏幕框x, 屏幕框y, 时刻)


def live_tap(dets=None, st=None, img=None):
    """★ F273：把已放行的命中当场写进 sparkle_live.jsonl，返回实际写入条数。

    ★ F420（2026-12-24）：新增可选 `img`（当前帧）。默认开关关着时本参数不被使用，
    行为与 F382 落地版完全一致；只有 FLY_SPARKLE_DIST_OCR=1 才会用它读真距离。
    """
    if not _SPARKLE_TAP[0] or not dets or not st:
        return 0
    # ★ F472（2026-12-31 老板口径「同时采集的小地图位置为准」）：
    #   同一帧整帧先算小地图位置，拿到就用它当落点基准（坐标 + 朝向都以这张截图为准）；
    #   算不出来（图标不在小地图可见范围、匹配分不够）才如实退回 st 里的老解，
    #   并在落账字段 pos_src 里标明这一条到底用的哪一路 —— 不混、不猜。
    _mm = None
    if _MM_POSE[0] and img is not None:
        try:
            _mm = mm_pose(img, _REGION[0] or None)
        except Exception:
            _mm = None
    _pst = st
    if _mm is not None:
        _pst = dict(st)
        _pst["x"], _pst["y"] = _mm["x"], _mm["y"]
        if _mm.get("heading") is not None:
            _pst["heading"] = _mm["heading"]
    try:
        px, py = float(_pst.get("x")), float(_pst.get("y"))
    except (TypeError, ValueError):
        return 0
    reg = _REGION[0] or ""
    now = time.time()
    n = 0
    for i, d in enumerate(dets):
        try:
            bx, by = float(d[0]), float(d[1])
        except (IndexError, TypeError, ValueError):
            continue
        last = _TAP_LAST[0]
        if last is not None and now - last[4] < 300.0 \
                and abs(bx - last[2]) <= 48 and abs(by - last[3]) <= 48 \
                and ((px - last[0]) ** 2 + (py - last[1]) ** 2) ** 0.5 <= 150.0:
            continue
        _dd = None
        try:
            v = _LAST_DD[0] or []
            _dd = v[i] if i < len(v) else None
        except Exception:
            _dd = None
        try:
            import embed_map as em
            # ★ F292：落账语义改为「候选」—— 坐标能估就估，估不出来才退回玩家坐标，
            #   并且**明确标 v=0 / src=ui3d / conf_m**，不再冒充精确点。
            #   老板口径：3D 只见先半透明虚标，等小地图读到蓝环再合并升为实标。
            # ★ F382：虚标位置＝玩家当前位置（老板要的「大致范围」），方位角单独记 az；
            #   拿不到真实距离就不许推出世界坐标 —— ui_guess_world 在无 dist_m 时恒 None。
            # ★ F420 对照（默认关）：只有开关打开才读真距离；关着时零开销、行为一字不变。
            # ★ F472：pos_src 明确写清这一条落点来自哪一路（mm=当帧小地图解算 / live=老解），
            #   pos_drift_m 记「截图解算位置」与老解相差多少米 —— 事后看飘的程度就查它。
            _dmeta = {"pos_src": ("mm" if _mm is not None else "live")}
            _dm = None
            if _mm is not None:
                _dmeta["mm_score"] = _mm.get("score")
                _dmeta["mm_ms"] = _mm.get("ms")
            else:
                _lp = _MM_POSE_LAST[0] or {}
                _dmeta["mm_why"] = _lp.get("why") or _lp.get("reject")
            try:
                _kk = float(getattr(em, "M_PER_UNIT", 0.30518) or 0.30518)
                _dmeta["pos_drift_m"] = round(
                    (((px - float(st.get("x"))) ** 2 + (py - float(st.get("y"))) ** 2) ** 0.5)
                    * _kk, 1)
            except (TypeError, ValueError):
                pass
            if _DIST_OCR[0] and img is not None and len(d) > 3:
                try:
                    _r = ocr_dist_m(img, float(d[0]), float(d[1]), float(d[2]), float(d[3]))
                    _dmeta.update({"dist_ocr": _r.get("m"), "dist_conf": _r.get("conf"),
                                   "dist_why": _r.get("why")})
                    _DIST_LAST[0] = {"dist_ocr": _r.get("m"), "dist_conf": _r.get("conf"),
                                     "dist_why": _r.get("why"),
                                     "pos_src": _dmeta.get("pos_src")}
                    if _r.get("m") and (_r.get("conf") or 0) >= DIST_OCR_MIN_CONF:
                        _dm = int(_r["m"])
                except Exception:
                    pass
            gx, gy, gc = px, py, CONF_FAR_M
            _az = ui_guess_az(_pst, bx)
            if _AZ_GUESS[0]:
                # ★ F472：默认 apply —— 「OCR 米数 m + 当帧小地图位置/朝向」直接算落点；
                #   record 模式只记对照字段，落点仍退回老虚标（排障用）。
                _g = ui_guess_world(_pst, bx, by, _dd,
                                    dist_m=(_dm if (_DIST_OCR_MODE[0] == "apply" and _dm) else None))
                if _g is not None:
                    gx, gy, gc = _g
            # ★ F466（2026-12-30 老板口径）：落账同时留两张 200×200 小图 ——
            #   shot=确认截图（闪光图标 + 右侧白色距离数字）、mm_shot=小地图截图。
            #   老板要的是「事后能拿坐标和小地图互相二次确认」，所以两张图同尺寸、同时间戳配对；
            #   截图异常一律当没有图，绝不影响落账与判定。
            _sh = None
            try:
                import sparkle_shots as _sht
                _sh = _sht.save_pair(img, d, reg, gx, gy)
            except Exception:
                _sh = None
            ok = em.live_append(gx, gy, reg, tag="tpl",
                                score=(d[4] if len(d) > 4 else None), dd=_dd,
                                v=0, src="ui3d", conf_m=gc,
                                obs_x=px, obs_y=py, az=_az, extra=_dmeta,
                                **(_sh or {}))
        except Exception:
            ok = False
        if ok:
            _TAP_LAST[0] = (px, py, bx, by, now)
            n += 1
    return n


# ★ F472（2026-12-31 老板口径：「同时采集的小地图位置为准」）
#   落点不再只靠 read_pos() 那条链 —— 它会把 2s 内的旧解当实时值放行，玩家一移动整簇就飘
#   （12-31 实测 (3348,1842) 与同秒真值 (1692,2540) 差 1797m、(1290,3636) 与 (2462,2486) 差 501m）。
#   这里改成**当帧整帧**直接经 mapcore 解小地图圆心：与主链同一套模板匹配与 Tracker，
#   拿到的是「这一张截图里玩家在哪、朝哪」，算不出就返回 None 如实退回老路，绝不猜。
_MM_POSE = [os.environ.get("FLY_SPARKLE_MM_POSE", "1").strip().lower()
            not in ("0", "", "false", "off", "no")]
_MM_POSE_MIN_SCORE = float(os.environ.get("FLY_SPARKLE_MM_SCORE", "0.55") or 0.55)
_MM_POSE_LAST = [{}]           # 最近一次小地图解算结果（只给日志/UI 回看，不参与判定）


def mm_pose(img, region=None):
    """★ F472：当帧截图 → 小地图定位 → 玩家位姿 dict；算不出/低置信返回 None。

    返回 {x, y, heading, score, margin, region, low_conf, loose, ms, source="mm_shot"}
    与 read_pos() 的区别只有一条：**不用任何缓存解**，只认这一帧图上算出来的结果。
    """
    if img is None or getattr(img, "size", 0) == 0:
        _MM_POSE_LAST[0] = {"why": "no_img"}
        return None
    wh = _LAST_WH[0]
    if not wh:
        _MM_POSE_LAST[0] = {"why": "no_wh"}
        return None
    try:
        import mapcore_locate as _ml
    except Exception as _e:
        _MM_POSE_LAST[0] = {"why": "no_module:%r" % (_e,)}
        return None
    t0 = time.time()
    try:
        r = _ml.read_frame(img, (int(wh[0]), int(wh[1])),
                           region=(region or _REGION[0] or None))
    except Exception as _e:
        _MM_POSE_LAST[0] = {"why": "err:%r" % (_e,), "ms": int((time.time() - t0) * 1000)}
        return None
    ms = int((time.time() - t0) * 1000)
    if not r or not r.get("fix"):
        _MM_POSE_LAST[0] = {"why": "no_fix",
                            "err": (r or {}).get("err"), "ms": ms}
        return None
    try:
        score = (None if r.get("score") is None else float(r.get("score")))
    except (TypeError, ValueError):
        score = None
    out = {"x": float(r["x"]), "y": float(r["y"]),
           "heading": (None if r.get("heading") is None else float(r["heading"])),
           "score": score,
           "margin": r.get("margin"),
           "region": r.get("region"),
           "low_conf": bool(r.get("low_conf")),
           "loose": bool(r.get("loose")),
           "ms": ms, "source": "mm_shot"}
    _MM_POSE_LAST[0] = dict(out)
    # 两道不许放行的口子：低置信（界面假指针）与匹配分过低 —— 都不许拿来当落点。
    if out["low_conf"]:
        _MM_POSE_LAST[0]["reject"] = "low_conf"
        return None
    if score is not None and score < _MM_POSE_MIN_SCORE:
        _MM_POSE_LAST[0]["reject"] = "low_score"
        return None
    return out


def read_pos(timeout=2.0):
    """取当前坐标 dict {x, y, heading, fix}；取不到可信坐标返回 None（不猜，REQUIREMENTS 9）。

    2026-12-09 合并（老板口径：相同逻辑合并，兜底分支保留）：
      取位全项目只有一套权威实现 —— `fly_sweep._local_pos`，它比本模块老写法多三层兜底：
        ① read_local(force=True) 抢 read_local 的 1.5s 节流门（别把"被节流"当"定位失败"）
        ② 2s 内刚算过的解直接复用作实时值
        ③ 60s 内旧解标 stale 返回
      老写法直接调 locate_source.get_pos()，既拿不到这三层兜底，还会自己先占掉节流窗口，
      把主链定位挤成 None（`_local_pos` 注释里点名的"闪光采样抢占"隐患）。
      所以主路径改为复用主链函数；但**闪光登记要求实时位置**，stale 解在这里主动丢弃，
      不用 60s 前的旧坐标把闪光标到错地方。
      主链不可用（单独跑本脚本、没有 fly_sweep 上下文）时，退回老路 locate_source.get_pos，
      行为与改前完全一致 —— 这条兜底分支保留，不删。

    注：timeout 只作用于兜底分支。主链 `_local_pos` 不接受超时参数（内部 read_local 自身
    有节流与耗时上界），原实现里 get_pos(timeout=...) 其实也没用到该参数。
    """
    try:
        import fly_sweep as _fs
        p = _fs._local_pos()
    except Exception:
        p = None
    if p is not None:
        if getattr(p, "stale", False):
            return None                     # 闪光只认新鲜解，拒绝 stale 兜底
        if getattr(p, "x", None) is not None and getattr(p, "y", None) is not None:
            # ★ Pos 用 __slots__ 且朝向字段名是 h（不是 heading）；不能靠 getattr 兜默认值，
            #   否则朝向会静默变 0、闪光记录的角度全错。
            try:
                _src = _fs.LOCAL_SRC[0] or "local"
            except Exception:
                _src = "local"
            return {"x": float(p.x), "y": float(p.y),
                    "heading": float(getattr(p, "h", 0.0) or 0.0),
                    "fix": True, "source": _src}
    # ---- 兜底分支：主链不可用时的老路径（无 stale 兜底，与改前一致）----
    try:
        import locate_source
    except Exception:
        return None
    d = locate_source.get_pos(timeout=timeout)
    if d is not None and d.get("x") is not None:
        d.setdefault("fix", True)
    return d


class Recorder:
    """记录星彩闪光标识：按坐标去重（同一片区域只记一次）。"""

    def __init__(self, dedupe_m=70.0):
        self.dedupe = dedupe_m
        self.items = []
        if os.path.exists(JSONL):
            try:
                for line in open(JSONL, encoding="utf-8"):
                    line = line.strip()
                    if line:
                        self.items.append(json.loads(line))
            except Exception:
                pass

    def near(self, x, y):
        for it in self.items:
            if it.get("x") is None:
                continue
            if ((it["x"] - x) ** 2 + (it["y"] - y) ** 2) ** 0.5 < self.dedupe:
                return it
        return None

    def _save(self, img, sub, prefix):
        # ★ F161（2026-12-09 老板）：此方法已作废，add() 不再调用（保留仅为兼容外部脚本）。
        ts = time.strftime("%Y%m%d_%H%M%S")
        f = os.path.join(sub, "%s_%s.jpg" % (prefix, ts))
        try:
            cv2.imencode(".jpg", img)[1].tofile(f)
            return f
        except Exception:
            return ""

    def _flush(self, it=None):
        """整份覆盖写：一个点只占一行，补图也不会写重复行。"""
        try:
            os.makedirs(REC_DIR, exist_ok=True)
            with open(JSONL, "w", encoding="utf-8") as fp:
                for x in self.items:
                    fp.write(json.dumps(x, ensure_ascii=False) + "\n")
        except Exception:
            pass

    def add(self, img, det, st, tag=""):
        """命中一次：**只记坐标台账，不再落盘截图**（F161，2026-12-09 老板）。

        原来的「存 1 张场景图 + 1 张大地图 / 老点补图」整段删掉 —— 闪光标记现在由
        助手界面地图页直接打点，图片冗余。`shot` / `shots` / `maps` 三个字段仍保留
        （空串/空列表），老 jsonl 与 UI 读取都不用改，读到空的就是"没有图"。
        返回新建的条目或 None。
        """
        x, y = st.get("x"), st.get("y")
        if x is None:
            return None
        now = time.time()
        old = self.near(x, y)
        if old is not None:
            # 已记录过这个点：只刷新最后看见时间，不补图、不重复建条目
            old["last_ts"] = now
            return None
        it = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "x": round(x, 1), "y": round(y, 1),
              "heading": round(st.get("heading") or 0.0, 1), "region": st.get("region"),
              "loc": st.get("source", "ap"),
              "sx": det[0], "sy": det[1], "sw": det[2], "sh": det[3], "score": det[4],
              # ★ F272：白色距离数值证据（shadow）。det 的第 6 位存在就落账；
              #   只作证据，不改判定（老调用方传 5 元组时这里恒为空）。
              "dd": (int(det[5]) if len(det) > 5 and det[5] is not None else None),
              "shot": "", "shots": [], "maps": [], "tag": tag,
              "pose": pose_now(img),   # F126：命中这一刻人物是走路/陆地坐骑/飞行坐骑
              "last_ts": now}
        self.items.append(it)
        self._flush(it)
        return it


# ---- 供 fly_sweep 调用的节流钩子 ----
HZ_SEC = 0.4                 # s：轨迹采样最小间隔（越密，"出现/消失"时刻越准）
_REC = None
_LAST = [0.0]
_LAST_SHOT = [0.0]
_TICK_BUSY = [False]         # 主循环与后台线程互斥：同一时刻只允许一个 tick 抓帧

# ---- 04:00 日切：老板 2026-12-08 口径「4点强制清空全部闪光标记」。
#      这里只负责"到点把标记翻篇"，不删 sparkle_log.jsonl 的历史记录。----
_ROLL_LAST = [0.0]
_ROLL_SEC = 60.0

# ---- 第 5 步「每天 4 点后智能清除」：黄层 + 刷奇波记录。
#      ★ 2026-12-08 内置化（老板铁律）：存档与地图内核都在 fly_sweep/mapcore，
#      apm_day_clear.py 用**本进程同一个解释器**跑即可，不再借用外部 APbetterMap 的 venv，
#      也不再依赖"AP 是否正开着"这个外部前提。
#      同一扫图日成功后不再试；失败隔 10 分钟再试。----
AP_VENV_PY = sys.executable
# 历史变量名保留（兼容旧引用），语义已是"内置内核用的解释器"
APM_DAY_CLEAR = os.path.join(HERE, "apm_day_clear.py")
_ROLL_APM = {"day": "", "try_at": 0.0}
_ROLL_APM_GAP = 600.0


def _roll_apm_progress():
    """跨 04:00 时清内置地图内核的当日进度。任何异常都吞掉，绝不打断挂机。"""
    now = time.time()
    day = time.strftime("%Y-%m-%d", time.localtime(now - 4 * 3600))   # 04:00 翻篇
    if _ROLL_APM["day"] == day:
        return
    if now - _ROLL_APM["try_at"] < _ROLL_APM_GAP:
        return
    _ROLL_APM["try_at"] = now
    if not (os.path.isfile(AP_VENV_PY) and os.path.isfile(APM_DAY_CLEAR)):
        return
    try:
        # ★ 2026-12-10 黑窗修复：console 子进程必须带 CREATE_NO_WINDOW，否则父进程
        #   无控制台（pythonw / DETACHED）时系统会新开一个可见控制台窗口。
        proc = subprocess.run([AP_VENV_PY, APM_DAY_CLEAR, "clear"],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=180,
                              creationflags=0x08000000)
        out = (proc.stdout or b"").decode("utf-8", "replace").strip().replace("\n", " | ")
        print("[apm_day_clear] rc=%s %s" % (proc.returncode, out))
        if proc.returncode == 0:
            _ROLL_APM["day"] = day
    except Exception as exc:
        print("[apm_day_clear] 日清跳过: %s" % exc)


# ---- ★ F384（老板 2026-12-23 口径）：「全删除了，就保留当天的，每天 4 点刷新地图的时候
#      顺带把以前的截图删除了」。
#      `marks/sparkle_samples` 以前从来没有被任何策略清过（最长堆到十天前、1258MB）。
#      这里挂在 04:00 日切上，跟黄层/刷奇波记录一起翻篇，同一天只跑一次。
#      清理脚本自己会写 sparkle_samples_clean.log，失败不影响挂机。----
SPARKLE_CLEAN = os.path.join(HERE, "sparkle_samples_clean.py")
_ROLL_SAMPLES = {"day": ""}


def _roll_samples_clean():
    """04:00 日切顺带清 sparkle_samples：只留当天，之前的截图全删。异常一律吞掉。"""
    now = time.time()
    day = time.strftime("%Y-%m-%d", time.localtime(now - 4 * 3600))   # 04:00 翻篇
    if _ROLL_SAMPLES["day"] == day:
        return
    if not (os.path.isfile(AP_VENV_PY) and os.path.isfile(SPARKLE_CLEAN)):
        return
    try:
        proc = subprocess.run(
            [AP_VENV_PY, SPARKLE_CLEAN, "--days", "1", "--apply"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300,
            creationflags=0x08000000)     # 同 _roll_apm_progress：防 pythonw 下弹黑窗
        out = (proc.stdout or b"").decode("utf-8", "replace").strip().replace("\n", " | ")
        print("[sparkle_samples_clean] rc=%s %s" % (proc.returncode, out))
        if proc.returncode == 0:
            _ROLL_SAMPLES["day"] = day
    except Exception as exc:
        print("[sparkle_samples_clean] 清理跳过: %s" % exc)


# ---- ★ F466（2026-12-30 老板口径）：「源码版的一致保留三天，公开版的一天就行了」。
#      marks/sparkle_shots 是 F466 新增的「确认截图 + 小地图截图」留档，**不跟 sparkle_samples
#      混清**：那边是判据样本（SAMPLE_COOL / judge|reject 口径），这边是事后回溯证据，
#      保留期也不同（源码 3 天 / 公开版 1 天，sparkle_shots.keep_days() 自己判）。
#      同样挂 04:00 日切、同一天只跑一次；天数由脚本自己算，这里不传 --days。
_ROLL_SHOTS = {"day": ""}


def _roll_sparkle_shots():
    """04:00 日切顺带清 sparkle_shots 过期截图。异常一律吞掉，失败下次日切再试。"""
    day = time.strftime("%Y-%m-%d", time.localtime(time.time() - 4 * 3600))
    if _ROLL_SHOTS["day"] == day:
        return
    try:
        import sparkle_shots as _ss
        res = _ss.clean(None, True)          # days=None → 源码3天/公开版1天
        _ss.log_clean(res)
        print("[sparkle_shots_clean] %s" % (res,))
        _ROLL_SHOTS["day"] = day
    except Exception as exc:
        print("[sparkle_shots_clean] 清理跳过: %s" % exc)


def _roll_state():
    """每 60s 检查一次是否跨过 04:00。出错一律吞掉，不能影响挂机主流程。"""
    now = time.time()
    if now - _ROLL_LAST[0] < _ROLL_SEC:
        return
    _ROLL_LAST[0] = now
    try:
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        import sparkle_state as SS
        if SS.roll():
            print(f"[sparkle_state] 已过 04:00，闪光标记整体清空 -> {SS.game_day()}")
    except Exception as exc:
        print(f"[sparkle_state] 日切检查跳过: {exc}")
    _roll_apm_progress()      # 第 5 步：黄层 + 刷奇波记录也一起翻篇
    _roll_samples_clean()     # ★ F384：顺带把 marks/sparkle_samples 里非当天的截图删掉
    _roll_sparkle_shots()     # ★ F466：顺带清 marks/sparkle_shots（源码3天/公开版1天）


# 轨迹式记录（推荐路径）：把"一次现身"归并为一条轨迹，而非逐次截图
try:
    import atexit as _atexit
    import sparkle_track as _ST
    _TR = [_ST.TrackRecorder()]
    _TR[0].load()
    _atexit.register(lambda: _TR[0].close_all())
except Exception:
    _ST = None
    _TR = [None]


# ---- 后台高频采样：主推进循环每轮要 1s 以上（定位/守卫/边界检查），轨迹只剩几个点；
#      这里用独立线程按 HZ_SEC 补帧，让"出现→消失"的路径足够密 ----
_BG = {"th": None, "stop": False, "getter": None, "err": 0}


def _bg_loop():
    _rg_t = 0.0
    while not _BG["stop"]:
        try:
            # ★ F274：每 1s 跟一次「此刻真的在哪张图」，避免整轮采样都挂在启动时的
            #   --region 常量上（老板：每张图的 UI 只能标在自己图上）。
            _now = time.time()
            if _now - _rg_t >= 1.0 and _REGION_GET[0] is not None:
                _rg_t = _now
                try:
                    _v = _REGION_GET[0]()
                    if _v and _v != _REGION[0]:
                        _old = _REGION[0]
                        set_region(_v)
                        logging.info("★ F274 采样归属地图 %s → %s（实时定位）", _old or "空", _v)
                except Exception:
                    _BG["err"] += 1
            g = _BG["getter"]
            pos = g() if g else None
            if pos is not None:
                tick(pos, tag="fly")
        except Exception:
            _BG["err"] += 1
        time.sleep(0.05)


def start_background(getter):
    """getter() -> (x, y, heading) 或 None（拿不到定位就跳过本帧）。重复调用无副作用。"""
    if _BG["th"] is not None:
        _BG["getter"] = getter
        return True
    try:
        import threading as _th
        _BG["getter"] = getter
        _BG["stop"] = False
        t = _th.Thread(target=_bg_loop, name="sparkle-bg", daemon=True)
        t.start()
        _BG["th"] = t
        return True
    except Exception:
        return False


def stop_background():
    _BG["stop"] = True
    _BG["th"] = None


def grab_now():
    """只抓当前游戏画面（不按任何键）：退出收尾时补消失帧用。失败返回 None。"""
    try:
        h = _hwnd()
        if not h:
            return None
        return grab(h)
    except Exception:
        return None


def map_shot(st, wait=None, resume_w=True):
    """按 M 打开大地图截一张（以玩家为中心），标出玩家坐标/朝向，再收图回世界。
    返回图片路径；失败返回空串。

    v26（2026-12-07）：收图改成"认画面收敛"，不再盲按一次 M 了事。
      实测事故：第二次 M 被吞 → 大地图残留 → 小地图不可见 → AP 全程失锁，
      上层把失锁当"洞内"疯狂脱困/传送，整轮扫描报废。
      现在收图后调用 aa_ui.to_world() 逐次认画面按键，确认回到世界才返回，
      否则最多重试 3 轮；仍收不掉就把残留状态写日志，让上层知道要收图。
    """
    try:
        import fly_sweep as F
        hwnd = F.find_hwnd() or _hwnd()
        if not hwnd:
            return ""
        F.activate(hwnd, 0.8)
        F.release_all()
        F.tap(VK_M, 0.06)
        time.sleep(MAP_WAIT if wait is None else wait)
        img = grab(hwnd)
        path = ""
        if img is not None:
            vis = img.copy()
            h, w = vis.shape[:2]
            cx, cy = w // 2, h // 2
            cv2.drawMarker(vis, (cx, cy), (0, 0, 255), cv2.MARKER_CROSS, 60, 2)
            txt = "P(%.0f,%.0f) h=%.0f  %s" % (st.get("x", 0), st.get("y", 0),
                                               st.get("heading", 0), time.strftime("%H:%M:%S"))
            cv2.putText(vis, txt, (cx + 20, cy - 20), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)
            path = os.path.join(MAP_DIR, "map_%s.jpg" % time.strftime("%Y%m%d_%H%M%S"))
            cv2.imencode(".jpg", cv2.resize(vis, None, fx=0.8, fy=0.8))[1].tofile(path)
        # ---- 收图：认画面收敛，确认回到世界 ----
        ok = False
        try:
            import aa_ui
            for _i in range(3):
                ok, scene, _pr = aa_ui.to_world(tag="map_shot", tries=2, log=None)
                if ok:
                    break
        except Exception:
            F.tap(VK_M, 0.06)
            time.sleep(0.8)
            ok = True
        if not ok:
            try:
                F.log("   ⚠ 大地图没收敛回世界（闪光留档收图失败）→ 已放弃留档")
            except Exception:
                pass
            try:
                F.release_all()
                F.tap(VK_M, 0.06)
                time.sleep(0.8)
            except Exception:
                pass
        if resume_w:                      # 飞行中按 M 会松开 W，回来要重新按住，否则原地停住
            try:
                F.key_down(F.VK["W"])
            except Exception:
                pass
        return path
    except Exception:
        return ""


def _rec():
    global _REC
    if _REC is None:
        _REC = Recorder()
    return _REC


def count():
    try:
        if _TR[0] is not None:
            return _TR[0].count()
    except Exception:
        pass
    try:
        return len(_rec().items)
    except Exception:
        return 0


def tick(pos=None, tag="fly"):
    """每帧调用。轨迹式：同一闪光只在"消失"那一刻产出 1 条记录（含完整移动路径）。
    返回刚结束的那条轨迹（dict，含 x/y=发现位置），没有则 None。"""
    if _TICK_BUSY[0]:
        return None          # 另一个采样者正在抓帧，直接跳过，避免同帧重复喂
    _TICK_BUSY[0] = True
    try:
        return _tick_inner(pos, tag)
    finally:
        _TICK_BUSY[0] = False


def _tick_inner(pos=None, tag="fly"):
    now = time.time()
    if now - _LAST[0] < HZ_SEC:
        return None
    _LAST[0] = now
    _roll_state()            # 04:00 日切检查（内部 60s 节流）
    try:
        img = grab()
        if img is None:
            return None
        pose_now(img)            # F126：每帧刷新人物姿态（走路/陆地坐骑/飞行坐骑），供轨迹与命中共用
        dets = detect(img)
        if dets:
            _announce(img, dets[0])
        if pos is not None:
            st = {"x": pos[0], "y": pos[1], "heading": pos[2] if len(pos) > 2 else 0.0, "fix": True}
        else:
            st = read_pos(1.2)
        if not st or st.get("x") is None:
            return None
        live_tap(dets, st, img=img)   # ★ F273：判据放行的命中当场落 live，不等轨迹 2 帧门槛
                                      # ★ F420：带上当前帧；仅 FLY_SPARKLE_DIST_OCR=1 时用于读真距离
        if _ST is not None and _TR[0] is not None:
            closed = _TR[0].feed(img, dets, st, tag=tag, force=True)
            if not closed:
                return None
            tk = closed[0]
            d = tk.to_dict()
            d["x"], d["y"] = tk.pts[0][0], tk.pts[0][1]
            # 落盘时附上画面指标：事后可回看"这条轨迹到底是在天空里还是在贴地画面里"
            sk = sky_state()          # 无参=取最近一次 detect() 算出的缓存，不额外抓帧
            d["blue"] = round(float(sk.get("blue", 0.0)), 3)
            d["ground"] = round(float(sk.get("ground", 0.0)), 3)
            d["lowgrad"] = round(float(sk.get("lowgrad", 0.0)), 3)
            d["pose"] = pose_now(max_age=2.0)   # F126：这条轨迹飞/走/骑的现场姿态
            if pos is not None and len(pos) > 3 and pos[3] is not None:
                try:
                    d["z"] = round(float(pos[3]), 1)   # 若调用方给出高度分量，一并记录
                except Exception:
                    pass
            return d
        if not dets:
            return None
        return _rec().add(img, dets[0], st, tag=tag)
    except Exception:
        return None


def summary():
    """列出已记录的星彩/闪光位置，并写一份纯文本汇总，方便直接看"哪里有"。"""
    rec = Recorder()
    items = rec.items
    if not items:
        print("还没有记录。飞行时检测到闪光标识会自动记到 %s" % JSONL)
        return []
    cur = read_pos(1.5)
    lines = ["# 星彩/闪光标识记录（大约位置）", "共 %d 处；文件：%s" % (len(items), JSONL), ""]
    rows = []
    for it in items:
        d = ""
        if cur and cur.get("x") is not None:
            dd = ((it["x"] - cur["x"]) ** 2 + (it["y"] - cur["y"]) ** 2) ** 0.5
            d = "距当前 %.0fm" % dd
        rows.append((d, it))
    rows.sort(key=lambda t: t[1]["t"])
    for i, (d, it) in enumerate(rows, 1):
        line = "%2d) %s  坐标 (%.0f, %.0f)  朝向 %.0f°  %s  场景图%d张  地图%d张  %s" % (
            i, it["t"], it["x"], it["y"], it.get("heading", 0), d,
            len([s for s in (it.get("shots") or [it.get("shot")]) if s]),
            len([s for s in (it.get("maps") or []) if s]), it.get("shot", ""))
        print(line)
        lines.append(line)
    out = os.path.join(REC_DIR, "sparkle_summary.txt")
    try:
        with open(out, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        print("\n汇总已写入 %s" % out)
    except Exception:
        pass
    return items


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "probe"
    hwnd = _hwnd()
    print("游戏窗口 hwnd=%s" % hwnd)
    if mode in ("list", "summary"):
        summary()
        raise SystemExit(0)
    if mode in ("tracks", "track"):
        if _ST is None:
            print("sparkle_track 不可用")
            raise SystemExit(1)
        ls = _ST.list_tracks()
        print("共 %d 条轨迹（%s）" % (len(ls), _ST.TRACKS_JSONL))
        for s in ls:
            print(s)
        raise SystemExit(0)
    if mode in ("trackmap", "tmap"):
        if _ST is None:
            print("sparkle_track 不可用")
            raise SystemExit(1)
        p = _ST.render_summary()
        print("汇总图: %s" % (p or "无轨迹，未生成"))
        raise SystemExit(0)
    if mode == "map":
        st = read_pos()
        if not st:
            print("读不到 AP 坐标，按 0,0 截")
            st = {"x": 0, "y": 0, "heading": 0}
        f = map_shot(st, resume_w=False)
        print("大地图截图: %s" % (f or "失败"))
        raise SystemExit(0)
    if mode == "probe":
        img = grab(hwnd)
        if img is None:
            print("抓不到游戏画面")
            raise SystemExit(1)
        res = detect(img)
        print("命中 %d 个: %s" % (len(res), res))
        vis = img.copy()
        for (cx, cy, ww, hh, sc) in res:
            cv2.rectangle(vis, (cx - ww, cy - hh), (cx + ww, cy + hh), (0, 0, 255), 2)
            cv2.putText(vis, "%.2f" % sc, (cx + 6, cy - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
        out = os.path.join(REC_DIR, "probe_marked.jpg")
        cv2.imencode(".jpg", cv2.resize(vis, None, fx=0.8, fy=0.8))[1].tofile(out)
        cv2.imencode(".png", img)[1].tofile(os.path.join(REC_DIR, "probe_raw.png"))
        print("标注图 %s" % out)
        if res:
            st = read_pos()
            print("AP 状态: %s" % (None if st is None else (st.get("x"), st.get("y"), st.get("fix")),))
    else:
        sec = float(sys.argv[2]) if len(sys.argv) > 2 else 60.0
        rec = Recorder()
        t0 = time.time(); hit = 0
        while time.time() - t0 < sec:
            img = grab(hwnd)
            res = detect(img) if img is not None else []
            if res:
                st = read_pos(1.5)
                if st:
                    it = rec.add(img, res[0], st, tag="watch")
                    if it:
                        hit += 1
                        print("记录 %s @ (%.0f,%.0f) score=%.2f" % (it["t"], it["x"], it["y"], it["score"]))
            time.sleep(1.0)
        print("监视结束，新增 %d 条，累计 %d 条" % (hit, len(rec.items)))
