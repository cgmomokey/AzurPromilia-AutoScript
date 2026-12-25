# -*- coding: utf-8 -*-
"""
collide_learn.py —— 碰撞学习核心模块（第 1 部分）

本文件只包含：
    1) 常量区
    2) 碰撞检测器 CollideDetector
    3) 事件记录器 CollideRecorder
    4) 危险区栅格管理器 DangerGrid

设计约束：
    - 纯 Python 3.11 + NumPy + 标准库 json，不依赖 torch / sklearn / OpenCV 图像处理
    - 单帧预算 ≤ 200ms（本部分只做坐标运算，实际开销 < 1ms）
    - 持久化写盘容忍 Ctrl+C：采用"临时文件 + os.replace"原子替换
    - 所有判定可被日志复现：每个事件带原始采样窗口

与 fly_sweep 的接口约定（本部分不直接 import fly_sweep，避免循环依赖）：
    - 外部传入 read_pos() 返回的对象，需具备 .x / .y / .heading / .fix / .score 属性
    - 外部传入 log(msg) 函数用于记日志
"""

import os
import json
import time
import math
import tempfile
from dataclasses import dataclass, field, asdict
from typing import Optional, List, Dict, Tuple, Callable, Any

import numpy as np


# =============================================================================
# 1. 常量区
# =============================================================================

# ---- 复用 fly_sweep 已有常量语义（此处以默认值落地，外部可覆盖）----
SPEED_HINT = 34.0            # m/s 巡航速度估计
STUCK_SPEED = 5.0            # m/s 低于此判被挡/落地
STUCK_MIN_TRAVEL = 15.0      # m 位移门槛

# ---- 碰撞检测窗口参数 ----
# 判定逻辑：在 WINDOW_SEC 秒的滑动窗口内，若世界坐标位移 < STUCK_MIN_TRAVEL
# 且平均速度 < STUCK_SPEED，且 heading 基本一致（说明不是主动转向），
# 且 fix 全程为 True、score 未掉线，则判为一次碰撞。
COLLIDE_WINDOW_SEC = 1.2     # 滑动窗口时长（秒）
COLLIDE_WINDOW_MIN_SAMPLES = 6   # 窗口内最少采样数，不足则跳过判定
COLLIDE_HEADING_TOL_DEG = 25.0   # 窗口内 heading 最大偏离（超过视为主动转向，不算碰撞）
COLLIDE_SCORE_MIN = 0.5      # score 低于此视为掉线，窗口作废
COLLIDE_COOLDOWN_SEC = 3.0   # 一次碰撞判定后，冷却期内不再重复判定（避免连帧刷屏）
COLLIDE_MIN_TRAVEL_M = 3.0   # 窗口内位移下限（低于此视为完全静止，可能是暂停而非碰撞）

# ---- 坐标量化噪声 ----
# AP 坐标量化步长约 2 单位，静止抖动 ±2。因此位移阈值必须显著大于 2*sqrt(2)≈2.83。
# 取 STUCK_MIN_TRAVEL=15m 作为主门槛，已远大于噪声，安全。
POS_QUANT_STEP = 2.0
POS_JITTER = 2.0

# ---- 事件记录器 ----
COLLIDE_HITS_FILE = "collide_hits.json"   # 持久化文件名（与 boundary_hits.json 风格一致）
COLLIDE_HITS_MAX = 2000                   # 文件内最多保留事件数，超出按时间淘汰最旧
COLLIDE_HITS_DEDUP_M = 4.0                # 去重半径（米）：同位置同方向 COLLIDE_HITS_DEDUP_SEC 内视为重复
COLLIDE_HITS_DEDUP_SEC = 30.0

# ---- 危险区栅格 ----
# 判定：与 SWEEP_GRID=40 对齐会太粗（40m 一格，绕行粒度不足）。
# 取 10m 一格：既能覆盖 34m/s 巡航下 ~0.3s 的位移，又足够细做局部绕行。
DANGER_GRID_M = 10.0
DANGER_DECAY_HALF_LIFE_SEC = 3600.0   # 半衰期 1 小时：1 小时前的碰撞权重减半
DANGER_CONF_MIN = 0.15                # 置信度低于此的格子视为"已遗忘"
DANGER_COUNT_CAP = 20                 # 单格碰撞计数上限（防止热点格权重爆炸）
DANGER_LIFT_BASE_M = 3.0              # 基础建议抬升量（米）
DANGER_LIFT_PER_HIT_M = 1.5           # 每多一次碰撞追加抬升量（米）
DANGER_LIFT_MAX_M = 15.0              # 建议抬升量上限（米）
DANGER_GRID_FILE = "danger_grid.json" # 栅格持久化文件名

# ---- 视觉遮挡判据（2026-12-06 实测重定）----
# 背景：坐标位移塌缩法在"滑翔侧滑贴树"场景失效。
#   实测 A 正面顶树：34.2m/1.84s = 18.6m/s，reason=no_obstacle，未检出；
#   实测 B 同线 52 帧：画面全程贴树，坐标仍 36m/2.6s = 13.9m/s，从未塌缩。
# 结论：贴树是"被顶起后沿树体侧滑"，位移不塌缩 —— 物理量选错，非参数问题。
# 改用视觉判据 skew = (p50 - p5) / (p95 - p5)，取中心 ROI 的 V 通道分位数。
#   高空巡航 skew 0.358~0.375；贴树起步 0.189，稳定后 0.073~0.085。
#   跨昼夜压力测试（6 种合成光照）分离度 d 最低 28.5，绝对亮度类指标全部崩。
VCOLLIDE_ROI_Y_MIN = 0.25     # ROI 上边界（相对高度）
VCOLLIDE_ROI_Y_MAX = 0.95     # ROI 下边界
VCOLLIDE_ROI_X_MIN = 0.20     # ROI 左边界（相对宽度）
VCOLLIDE_ROI_X_MAX = 0.80     # ROI 右边界
VCOLLIDE_SKEW_ENTER = 0.24    # 绝对兜底阈值：仅在相对基线尚未就绪时使用（前 BASE_WARM_SEC）
VCOLLIDE_SKEW_EXIT = 0.30     # 绝对兜底脱离阈值（同上）
VCOLLIDE_WINDOW_SIZE = 3      # 窗口帧数（9fps ≈ 0.33s），取中位数抗单帧噪声
VCOLLIDE_OCC_CONFIRM = 2      # 连续 2 帧窗口中位数低于 ENTER 才确认，最快 4 帧≈0.44s 触发
VCOLLIDE_CLEAR_CONFIRM = 2    # 连续 2 帧高于 EXIT 才恢复

# ---- 相对滞后基线（2026-12-06 C1/G1 实测重定，取代绝对阈值主判）----
# 证据：夜间高空 skew 基线 0.523，白天 e14 高空 0.358~0.375 —— 绝对阈值跨昼夜必然失效。
#   固定 0.24 在 G1 夜间城镇纯巡航数据上误报 21 帧（13.4~15.6s），该段实为高空俯瞰峡谷底。
# 因此改为"相对自身光照基线的跌落比"。基线必须取【滞后窗口】：
#   短窗(1.5s)会把缓慢下俯同化成基线 → 漏检；窗口过宽又滞后于遮挡 → 漏报。
#   实测 C1 俯瞰段 skew 斜率仅 -0.28/s（渐变），真遮挡为骤崩，3~4.5s 滞后窗口能分开。
VCOLLIDE_BASE_RATIO = 0.55     # skew < 此比例 × 基线 → 判遮障
VCOLLIDE_BASE_EXIT_RATIO = 0.68 # skew > 此比例 × 基线 → 判脱离（迟滞带防抖动翻转）
VCOLLIDE_BASE_LO_SEC = 3.0     # 基线窗口起点（相对当前时刻，秒）
VCOLLIDE_BASE_HI_SEC = 4.5     # 基线窗口终点（秒）
VCOLLIDE_BASE_MIN_FRAMES = 8   # 窗口内至少帧数，不足视为基线未就绪
VCOLLIDE_BASE_WARM_SEC = 3.5   # 开局该时长内不判（加载/黑屏/传送过渡）
VCOLLIDE_BASE_HIST_MAX = 48    # 历史帧容量（4.5s × 9fps ≈ 41，留余量）

# ---- 坐标停滞判据（顶死判定的决定性证据）----
# 背景：C1 实测 36.0~37.11s 坐标完全不动（spd 0~2）、skew 崩至 0.142；
#   37.11s 起坐标逐帧推进、skew 回升 —— 这才是"顶死"的真值，skew 低但仍在飞只是擦过。
# 注意：原实现把"坐标静止 > 0.5s"直接当 UI 暂停丢帧，会连带丢掉真顶死帧，必须与遮挡联合判定。
VCOLLIDE_STALL_STUCK_SEC = 0.8   # 停滞达到此时长 + 遮障 → 直接 STUCK
VCOLLIDE_STALL_GRAZE_SEC = 0.15  # 停滞达到此时长 + 遮障 → 擦撞（未顶死）

# 擦撞只作内部状态，不对外报警（2026-12-06 C1 回放定案）。
# 依据：C1 全程 11 次瞬时遮挡里，真卡死只有 36.33~37.00 一段且停滞仅 0.67s，
#   其余为高空俯瞰/掠树噪声；飞机均自行滑出。若逐次报警会让脱困动作频繁误触发，
#   而漏报自愈擦撞无实际损失（飞机已经过去了）。只有 STUCK 才需要脱困。
VCOLLIDE_EMIT_OCCLUDED = False
VCOLLIDE_STUCK_SEC = 0.8      # 遮挡持续超此时长升级为卡死
VCOLLIDE_COOLDOWN_SEC = 1.0   # 同类事件冷却，防连帧刷屏（栅格去重另有 2m/10s）
VCOLLIDE_DEDUP_M = 2.0        # 事件空间去重半径（米）
VCOLLIDE_DEDUP_SEC = 10.0     # 事件时间去重窗口（秒）
VCOLLIDE_MOVE_CONFIRM_M = 1.0 # 从 STUCK 恢复时必须确认已移动该距离
VCOLLIDE_BRIGHT_HIGH = 220.0  # ROI 平均亮度高于此判水面/反光，丢弃帧
VCOLLIDE_LOW_CT_STD = 8.0     # ROI 亮度标准差低于此判低能见度（雾/夜雾），丢弃帧
VCOLLIDE_LOW_SAT = 20.0       # ROI 饱和度均值低于此（配合上一条生效）
VCOLLIDE_AP_STILL_SEC = 0.5   # 坐标静止超此时长判 UI/暂停，丢弃帧
VCOLLIDE_AP_STILL_M = 0.5     # 坐标静止判定位移下限（米）
# v22（老板 2026-12-06）：固定 0.5m 门限对慢坐骑/短采样窗偏松，会把"真在缓慢蠕动"判成
# 坐标静止，反过来又让 OCCLUDED 在慢速短推进时误报。改为跟随实测速度：
#   门限 = max(AP_STILL_M, 当前速度 × 已静止时长 × 比例)，速度未知时退回固定值。
VCOLLIDE_STILL_SPD_RATIO = 0.35   # 相对当前速度的位移占比
VCOLLIDE_STILL_SPD_MIN = 3.0      # 当前速度低于此值时不启用速度换算
VCOLLIDE_SCENE_DIFF = 30.0    # 全图灰度差分均值高于此判传送/过场，丢弃帧
VCOLLIDE_FPS = 9.0            # 视觉泵帧率；实测单帧 抓帧50ms+判定8ms，9fps 占空比约 50%
VCOLLIDE_ENABLED = True       # 视觉通道总开关。False = 整条碰撞链路关闭（不退回坐标法）
VCOLLIDE_POS_FALLBACK = False # 无帧时是否回退坐标法。False = AP 彻底退出碰撞判定（当前口径）

# ---- 日志 ----
LOG_PREFIX = "[collide_learn]"


# =============================================================================
# 2. 碰撞检测器 CollideDetector
# =============================================================================

@dataclass
class PosSample:
    """单帧位置采样。字段与 fly_sweep.read_pos() 返回对象对齐。"""
    t: float          # 采样时间戳（time.monotonic()）
    x: float
    y: float
    heading: float    # 度
    fix: bool
    score: float


@dataclass
class CollideEvent:
    """一次碰撞事件的完整记录。"""
    ts: float                     # 事件时间戳（time.time()，用于持久化）
    x: float                      # 碰撞点世界坐标
    y: float
    heading: float                # 碰撞时朝向（度）
    collide_dir_deg: float        # 碰撞方向（= heading，即前进方向撞上障碍）
    duration_sec: float           # 窗口时长
    travel_m: float               # 窗口内实际位移
    avg_speed: float              # 窗口内平均速度
    lift_result: Optional[float] = None   # 该次尝试的抬升结果（米），由外部回填
    escaped: Optional[bool] = None        # 是否成功脱困，由外部回填
    kind: str = "blocked"                 # 碰撞类型：blocked=位移塌缩（撞树/石）；hard=完全卡死（位移≈0）
    grid_key: Optional[str] = None        # 所属扫图网格（外部可填）
    screenshot_path: Optional[str] = None # 截图路径（可选）
    samples: List[Dict[str, Any]] = field(default_factory=list)  # 原始采样窗口（可复现）

    def to_json(self) -> Dict[str, Any]:
        d = asdict(self)
        # samples 只保留必要字段，减小体积
        _s = []
        for s in self.samples:
            r = {"t": round(s["t"], 3), "x": round(s["x"], 2), "y": round(s["y"], 2),
                 "h": round(s["heading"], 1), "fix": s["fix"], "sc": round(s["score"], 3)}
            if "skew" in s and s["skew"] is not None:
                r["skew"] = s["skew"]      # 视觉判据的原始特征值，复盘/标定必用
            _s.append(r)
        d["samples"] = _s
        return d


# =============================================================================
# 2.0 视觉遮挡判据 VisualOcclusion
# =============================================================================

VIS_CLEAR = "clear"
VIS_OCCLUDED = "occluded"
VIS_STUCK = "stuck"


class VisualOcclusion:
    """
    视觉遮挡碰撞判据（取代坐标位移塌缩法）。

    原理：
        skew = (p50 - p5) / (p95 - p5)，取中心 ROI 的 HSV-V 通道分位数。
        高空画面由亮天空 + 暗地面两段组成，中位亮度落在偏亮侧 → skew 大（0.36 级）。
        贴树时树干一整块同色糊满画面，分布收窄且中位下移 → skew 小（0.19 → 0.08）。
        该量只测"镜头前有没有整块物体"，与整体亮度无关，故可跨昼夜。

    状态机：
        CLEAR --(连续 OCC_CONFIRM 帧窗口中位数 < ENTER)--> OCCLUDED（擦树）
        OCCLUDED --(持续 > STUCK_SEC)--> STUCK（卡死）
        OCCLUDED/STUCK --(连续 CLEAR_CONFIRM 帧 > EXIT)--> CLEAR
        STUCK 退出额外要求：相对进入点位移 > MOVE_CONFIRM_M（FOV 恢复不等于真脱困）

    职责边界：
        本类只管"画面是否被糊住"，世界坐标仅用于事件落点与脱困确认，
        绝不参与"是否碰撞"的判定。坐标的正当用途是涂色块统计覆盖度。
    """

    def __init__(self, log_fn: Optional[Callable[[str], None]] = None,
                 stride: int = 2):
        self._log = log_fn or (lambda m: None)
        self.stride = max(1, int(stride))
        self.state = VIS_CLEAR
        self._win = []          # type: List[float]
        self._low_cnt = 0
        self._high_cnt = 0
        self._occ_t0 = 0.0
        self._occ_pos = None    # type: Optional[Tuple[float, float]]
        self._last_skew_med = None  # type: Optional[float]
        self._prev_gray = None
        self._ap_still_t0 = None
        self._ap_last = None
        self._last_emit = {}    # type: Dict[str, float]
        self._recent = []       # type: List[Tuple[str, Tuple[float, float], float]]
        self.drop_stats = {}    # type: Dict[str, int]
        self._hist = []         # type: List[Tuple[float, float]]  仅收录"非遮挡"帧的 (t, skew)
        self._base = None       # type: Optional[float]  当前生效的相对基线
        self._still_sec = 0.0   # 坐标已静止的累计秒数
        self._t0 = None         # type: Optional[float]  首个有效帧时间，用于 warm-up

    # ---------------- 特征 ----------------
    def _roi(self, arr):
        """裁中心 ROI 并按 stride 降采样。先切后算，避免对全图做 max/std 的白工。"""
        h, w = arr.shape[:2]
        roi = arr[int(h * VCOLLIDE_ROI_Y_MIN):int(h * VCOLLIDE_ROI_Y_MAX),
                  int(w * VCOLLIDE_ROI_X_MIN):int(w * VCOLLIDE_ROI_X_MAX)]
        return roi[::self.stride, ::self.stride] if self.stride > 1 else roi

    def compute_skew(self, frame_bgr) -> float:
        """skew = (p50-p5)/(p95-p5)。V 通道 = max(B,G,R)，纯 numpy，不依赖 cv2。"""
        arr = np.asarray(frame_bgr)
        if arr.ndim not in (2, 3):
            return 0.0
        roi = self._roi(arr)
        v = roi.max(axis=2) if roi.ndim == 3 else roi
        flat = v.ravel()
        if flat.size == 0:
            return 0.0
        p5, p50, p95 = np.percentile(flat, (5, 50, 95))
        denom = float(p95 - p5)
        if denom < 1e-6:
            return 0.0
        return float((p50 - p5) / denom)

    # ---------------- 帧有效性过滤 ----------------
    def _drop(self, reason: str) -> None:
        self.drop_stats[reason] = self.drop_stats.get(reason, 0) + 1

    def _is_scene_cut(self, gray) -> bool:
        """传送/过场：灰度差分过大（贴树帧间实测 MAD≈10.6，阈值 30 有余量）。"""
        g = gray[::8, ::8]                                    # 1/8 降采样足够判过场
        g = g.max(axis=2).astype(np.uint8) if g.ndim == 3 else g.astype(np.uint8)
        if self._prev_gray is None or self._prev_gray.shape != g.shape:
            self._prev_gray = g
            return False
        diff = float(np.mean(np.abs(g.astype(np.int16) - self._prev_gray.astype(np.int16))))
        self._prev_gray = g          # 只存降采样图：旧代码此处被 gray 覆写，shape 永不匹配→过场检测恒失效
        return diff > VCOLLIDE_SCENE_DIFF

    def _is_ap_still(self, pos, now: float):
        """坐标静止检测。返回 (是否超阈值静止, 已静止秒数)。

        语义变更（2026-12-06 实测定案）：旧实现把"静止 > AP_STILL_SEC"直接当 UI 暂停丢帧，
        但真顶死时坐标同样静止 —— 那正是最关键的顶死证据，丢帧等于把正样本删掉。
        现改为只回报停滞时长，由 feed() 结合遮挡信号区分"UI 暂停"与"撞死"。

        v22：判定位移门限跟随实测速度（慢坐骑 16.9m/s 时，0.5m 在 0.03s 内就走完了，
        固定门限会把正常蠕动判成静止）。速度未知或低于 VCOLLIDE_STILL_SPD_MIN 时退回固定值。
        """
        if pos is None:
            self._still_sec = 0.0
            return False, 0.0
        if self._ap_last is None:
            self._ap_last, self._ap_still_t0 = pos, now
            return False, 0.0
        span = max(0.0, now - self._ap_still_t0)
        thr = VCOLLIDE_AP_STILL_M
        spd = _CUR_SPD or 0.0
        if spd >= VCOLLIDE_STILL_SPD_MIN:
            thr = max(thr, float(spd) * max(span, 0.2) * VCOLLIDE_STILL_SPD_RATIO)
        moved = math.hypot(pos[0] - self._ap_last[0], pos[1] - self._ap_last[1])
        if moved >= thr:
            self._ap_last, self._ap_still_t0 = pos, now
            self._still_sec = 0.0
            return False, 0.0
        self._ap_last = pos
        self._still_sec = now - self._ap_still_t0
        return (self._still_sec > VCOLLIDE_AP_STILL_SEC), self._still_sec

    def _baseline(self, now: float):
        """取滞后窗口 [now-4.5s, now-3.0s] 内非遮挡帧的 skew 中位数作为光照基线。

        为何滞后：短窗(≤1.5s)会把缓慢下俯本身吸收进基线，导致遮挡不漏；窗口过宽又会
        滞后于真实遮挡。C1 俯瞰段实测 skew 斜率仅 -0.28/s（渐变），真遮挡是骤崩，此窗口可分。
        为何只收非遮挡帧：否则持续遮挡 >4.5s 后基线被自身拉低，会自我强化地漏检。
        """
        vals = [v for (t, v) in self._hist
                if VCOLLIDE_BASE_LO_SEC <= (now - t) <= VCOLLIDE_BASE_HI_SEC]
        if len(vals) < VCOLLIDE_BASE_MIN_FRAMES:
            return None
        return float(np.median(vals))

    def _is_low_visibility(self, roi_v, roi_s) -> bool:
        """雾/夜雾：对比度和饱和度同时塌陷，此时 skew 不具判别力。"""
        return float(np.std(roi_v)) < VCOLLIDE_LOW_CT_STD and \
               float(np.mean(roi_s)) < VCOLLIDE_LOW_SAT

    def _roi_channels(self, frame_bgr):
        """返回 ROI 的 V(亮度) 与 S(饱和度) 通道，步长同 compute_skew。"""
        arr = np.asarray(frame_bgr)
        roi = self._roi(arr)
        if roi.ndim == 2:
            return roi, np.full(roi.shape, 255, dtype=roi.dtype)
        v = roi.max(axis=2)
        mn = roi.min(axis=2)
        s = np.where(v > 0, (v - mn) * 255.0 / np.maximum(v, 1), 0).astype(np.float32)
        return v, s

    # ---------------- 事件去重 ----------------
    def _should_emit(self, kind: str, pos, now: float) -> bool:
        last_t = self._last_emit.get(kind)
        if last_t is not None and (now - last_t) < VCOLLIDE_COOLDOWN_SEC:
            return False
        if pos is not None:
            for k, p, t in self._recent:
                # 只跟同类事件比：同一位置先擦树后卡死是两个不同语义的事件，都要记
                if k != kind:
                    continue
                if (now - t) < VCOLLIDE_DEDUP_SEC and \
                   math.hypot(pos[0] - p[0], pos[1] - p[1]) < VCOLLIDE_DEDUP_M:
                    return False
        self._last_emit[kind] = now
        if pos is not None:
            self._recent.append((kind, pos, now))
            if len(self._recent) > 64:
                self._recent.pop(0)
        return True

    # ---------------- 状态转移 ----------------
    def _to_occluded(self, pos, now, skew):
        self.state = VIS_OCCLUDED
        self._occ_t0 = now
        self._occ_pos = pos
        thr = (VCOLLIDE_BASE_RATIO * self._base) if self._base else VCOLLIDE_SKEW_ENTER
        self._log("%s 视觉遮挡: skew=%.3f < %.3f (基线=%s) 静止=%.2fs pos=%s → OCCLUDED（擦撞）"
                  % (LOG_PREFIX, skew, thr,
                     ("%.3f" % self._base) if self._base else "未就绪,用绝对阈值",
                     self._still_sec, pos))
        if VCOLLIDE_EMIT_OCCLUDED and self._should_emit(VIS_OCCLUDED, pos, now):
            return {"kind": "visual_occluded", "skew": skew, "pos": pos, "ts": now,
                    "stall": round(self._still_sec, 3), "base": self._base}
        return None

    def _to_stuck(self, now, skew, pos=None):
        self.state = VIS_STUCK
        s = skew if skew is not None else (self._last_skew_med or 0.0)
        if pos is not None:
            self._occ_pos = pos
        self._log("%s 视觉遮挡: 遮挡持续/静止达门限 skew=%.3f 静止=%.2fs pos=%s → STUCK（卡死）"
                  % (LOG_PREFIX, s, self._still_sec, self._occ_pos))
        if self._should_emit(VIS_STUCK, self._occ_pos, now):
            return {"kind": "visual_stuck", "skew": s, "pos": self._occ_pos, "ts": now,
                    "stall": round(self._still_sec, 3), "base": self._base}
        return None

    def _to_clear(self, pos, now) -> bool:
        # STUCK 退出必须确认真的挪动了：画面恢复不等于脱困（可能只是转了个视角）
        if self.state == VIS_STUCK and pos is not None and self._occ_pos is not None:
            if math.hypot(pos[0] - self._occ_pos[0], pos[1] - self._occ_pos[1]) < VCOLLIDE_MOVE_CONFIRM_M:
                return False
        self._log("%s 视觉遮挡解除: pos=%s skew=%s → CLEAR"
                  % (LOG_PREFIX, pos, self._last_skew_med))
        self.state = VIS_CLEAR
        self._occ_t0 = 0.0
        self._low_cnt = 0
        self._high_cnt = 0
        return True

    # ---------------- 主入口 ----------------
    def feed(self, frame_bgr, pos, now: float, moving: bool = True):
        """
        每帧调用。返回事件 dict 或 None。

        moving=False 时不判定（没在前进，画面被糊住也无所谓），但保持计时器，
        以便"贴树后松开 W"仍能升级为 STUCK 提醒脱困。
        """
        # 无帧：只推进 STUCK 计时
        if frame_bgr is None:
            if self.state == VIS_OCCLUDED and self._occ_t0 and \
               (now - self._occ_t0) > VCOLLIDE_STUCK_SEC:
                return self._to_stuck(now, None)
            return None

        arr = np.asarray(frame_bgr)
        if self._t0 is None:
            self._t0 = now

        skew = self.compute_skew(arr)
        ap_still, still_sec = self._is_ap_still(pos, now)

        # ---- 相对基线：无基线时退回绝对阈值（开局/warm-up 阶段） ----
        self._base = base = self._baseline(now)
        if base is not None:
            enter_thr = VCOLLIDE_BASE_RATIO * base
            exit_thr = VCOLLIDE_BASE_EXIT_RATIO * base
        else:
            enter_thr, exit_thr = VCOLLIDE_SKEW_ENTER, VCOLLIDE_SKEW_EXIT

        occl_hint = skew < enter_thr

        # 全黑/无对比度帧：skew 恒为 0（分母趋零），会把"传送黑屏"当成深度遮挡。
        # 但若坐标此时已长时间停滞，仍可能是镜头埋进几何体，不能一刀切丢掉。
        if skew <= 0.02 and still_sec < VCOLLIDE_STALL_STUCK_SEC:
            self._drop("no_info")
            return None

        # 过场检测每帧都要跑（灰度历史不能断），但遮挡帧不因它被丢：
        # 贴墙瞬间画面剧变，MAD 会顶到过场阈值，若照丢就是把这批正样本直接删掉。
        if self._is_scene_cut(arr) and not occl_hint:
            self._drop("scene_cut")
            return None

        v, s = self._roi_channels(arr)

        # 画面清晰时，低能见度/反光/坐标静止才可安全判为无效帧。
        # 一旦已判遮挡，这些条件恰恰是顶死证据，绝不能丢帧。
        if not occl_hint:
            if float(np.mean(v)) > VCOLLIDE_BRIGHT_HIGH:
                self._drop("bright")   # 水面/大面积反光
                return None
            if self._is_low_visibility(v, s):
                self._drop("low_vis")
                return None
            if ap_still:
                self._drop("ap_still")   # 画面清晰却坐标不动 = UI 弹出/等待，非碰撞
                return None

        # 基线历史只收非遮挡帧，避免持续遮挡把基线拉低后自我强化漏检
        if not occl_hint:
            self._hist.append((now, skew))
        if len(self._hist) > 4 * VCOLLIDE_BASE_HIST_MAX:
            self._hist = [(t, val) for (t, val) in self._hist
                          if (now - t) <= VCOLLIDE_BASE_HI_SEC]

        # warm-up：加载/黑屏/传送过渡期不计证据
        if (now - self._t0) < VCOLLIDE_BASE_WARM_SEC:
            self._low_cnt = self._high_cnt = 0
            return None

        self._win.append(skew)
        if len(self._win) > VCOLLIDE_WINDOW_SIZE:
            self._win.pop(0)
        if len(self._win) < VCOLLIDE_WINDOW_SIZE:
            return None
        med = float(np.median(self._win))
        self._last_skew_med = med

        # 迟滞计数：处于 enter~exit 中间带时计数保持不变
        if med < enter_thr:
            self._low_cnt += 1
            self._high_cnt = 0
        elif med > exit_thr:
            self._high_cnt += 1
            self._low_cnt = 0

        if not moving:
            return None

        if self.state == VIS_CLEAR:
            if self._low_cnt >= VCOLLIDE_OCC_CONFIRM:
                # 遮挡 + 坐标停滞已达顶死门限 → 直接判卡死；否则先按擦撞
                if still_sec >= VCOLLIDE_STALL_STUCK_SEC:
                    return self._to_stuck(now, med, pos)
                return self._to_occluded(pos, now, med)
        elif self.state == VIS_OCCLUDED:
            if self._occ_t0 and (now - self._occ_t0) > VCOLLIDE_STUCK_SEC:
                moved = 0.0
                if pos is not None and self._occ_pos is not None:
                    moved = math.hypot(pos[0] - self._occ_pos[0], pos[1] - self._occ_pos[1])
                if moved >= VCOLLIDE_MOVE_CONFIRM_M:
                    # 遮挡期内已自行滑出：这是擦撞不是卡死。必须在发事件前拦掉，
                    # 否则"贴着树擦过去"会被当成卡死、触发多余的脱困动作。
                    self._to_clear(pos, now)
                else:
                    return self._to_stuck(now, med, pos)
            elif self._high_cnt >= VCOLLIDE_CLEAR_CONFIRM:
                self._to_clear(pos, now)
        elif self.state == VIS_STUCK:
            if self._high_cnt >= VCOLLIDE_CLEAR_CONFIRM:
                self._to_clear(pos, now)
        return None

    def advice(self) -> str:
        if self.state == VIS_OCCLUDED:
            return "side_slip"
        if self.state == VIS_STUCK:
            return "lift_back"
        return "none"

    def reset(self) -> None:
        self.state = VIS_CLEAR
        self._win = []
        self._low_cnt = self._high_cnt = 0
        self._occ_t0 = 0.0
        self._occ_pos = None
        self._ap_last = None
        self._ap_still_t0 = None
        self._prev_gray = None
        self._hist = []              # 航段切换后光照/地形可能全变，基线必须重建
        self._base = None
        self._still_sec = 0.0
        self._t0 = None
        self._last_emit.clear()      # 每段航段重新计数去重，否则同点擦树会被上一段吞掉



class CollideDetector:
    """
    基于 AP 世界坐标的碰撞检测器。

    原理：
        巡航 34m/s 时，1.2s 窗口内正常应位移 ~40m。
        若窗口内位移 < STUCK_MIN_TRAVEL(15m) 且平均速度 < STUCK_SPEED(5m/s)，
        说明角色被挡住（撞树/撞石/落地卡住）。
        再用 heading 一致性排除"主动转向导致的低速"，
        用 fix/score 排除"定位丢失导致的假静止"。

    用法：
        det = CollideDetector(log_fn=fs.log)
        # 每帧调用
        ev = det.update(pos)   # pos 为 read_pos() 返回对象
        if ev is not None:
            recorder.record(ev)
    """

    def __init__(self, log_fn: Optional[Callable[[str], None]] = None):
        self._buf: List[PosSample] = []
        self._last_event_t: float = -1e9
        self._log = log_fn or (lambda m: None)
        # 视觉遮挡通道（主判据）。坐标通道见 update()，当前口径下已退出碰撞判定。
        self.vis = VisualOcclusion(log_fn=self._log)

    def reset(self) -> None:
        """清空缓冲与冷却状态（传送后、每段航段开始前调用）。"""
        self._buf.clear()
        self._last_event_t = -1e9
        self.vis.reset()
        _reset_last_advice()

    def _push(self, pos: Any) -> None:
        # 允许上层注入时间戳（pos.t），便于离线回放/自检；缺省用单调时钟
        _t = getattr(pos, "t", None)
        s = PosSample(
            t=float(_t) if _t is not None else time.monotonic(),
            x=float(getattr(pos, "x", 0.0)),
            y=float(getattr(pos, "y", 0.0)),
            heading=float(getattr(pos, "heading", getattr(pos, "h", 0.0))),
            fix=bool(getattr(pos, "fix", True)),
            score=float(getattr(pos, "score", 1.0)),
        )
        self._buf.append(s)
        # 只保留窗口时长内的采样
        cutoff = s.t - COLLIDE_WINDOW_SEC
        while self._buf and self._buf[0].t < cutoff:
            self._buf.pop(0)

    @staticmethod
    def _angle_diff_deg(a: float, b: float) -> float:
        """两个角度（度）的最小差值，范围 [0, 180]。"""
        d = abs((a - b + 180.0) % 360.0 - 180.0)
        return d

    def update(self, pos: Any, moving: bool = True) -> Optional[CollideEvent]:
        """
        每帧调用。返回 CollideEvent 表示检测到一次碰撞，否则 None。

        moving 必须由上层传入"本帧是否正在施加前进输入（W）"：
          - moving=True  且窗口位移塌缩 → 判定碰撞（这是唯一有物理含义的碰撞）
          - moving=False 且窗口位移塌缩 → 只是停机/暂停，清空缓冲直接返回 None
        不传 moving 会让"停机"被误判成"撞树"，务必显式传。
        """
        # 口径：碰撞检测由视觉通道负责（见 feed_frame）。坐标位移塌缩在侧滑贴树场景
        # 物理上不成立（实测 13.9~18.6m/s 一路不衰减），故此处不再产出碰撞事件。
        if not VCOLLIDE_POS_FALLBACK:
            # AP 坐标不参与碰撞判定（与视觉开关无关）。VCOLLIDE_ENABLED=False 表示
            # 整条碰撞链路关闭，而不是"退回坐标法"——旧条件 `ENABLED and not FALLBACK`
            # 会在关闭视觉时静默复活已证伪的坐标法，属于开关语义陷阱。
            return None

        # 未前进：不可能是碰撞，清缓冲避免静止段污染后续窗口
        if not moving:
            self._buf.clear()
            return None

        self._push(pos)
        now = self._buf[-1].t

        # 冷却期
        if now - self._last_event_t < COLLIDE_COOLDOWN_SEC:
            return None

        if len(self._buf) < COLLIDE_WINDOW_MIN_SAMPLES:
            return None

        # 窗口首尾
        first, last = self._buf[0], self._buf[-1]
        dt = last.t - first.t
        if dt < COLLIDE_WINDOW_SEC * 0.5:
            return None

        # 排除定位丢失 / score 掉线
        for s in self._buf:
            if not s.fix:
                return None
            if s.score < COLLIDE_SCORE_MIN:
                return None

        # 位移与速度
        dx = last.x - first.x
        dy = last.y - first.y
        travel = math.hypot(dx, dy)
        avg_speed = travel / dt if dt > 1e-6 else 0.0

        # 主判据：位移不足 + 速度不足
        if travel >= STUCK_MIN_TRAVEL:
            return None
        if avg_speed >= STUCK_SPEED:
            return None
        # 注意：位移低于 COLLIDE_MIN_TRAVEL_M 不再排除，那是"完全卡死"（顶在树/石上），
        # 恰恰是最典型的碰撞；停机误判已由上方的 moving 门控排除。
        # hard = 位移塌缩到"完全顶死"（按窗口时长归一，短窗口门槛同比缩小）
        _hard_thr = COLLIDE_MIN_TRAVEL_M * max(dt / COLLIDE_WINDOW_SEC, 0.5)
        kind = "hard" if travel < _hard_thr else "blocked"

        # heading 一致性：窗口内最大偏离
        h0 = first.heading
        max_dev = max(self._angle_diff_deg(s.heading, h0) for s in self._buf)
        if max_dev > COLLIDE_HEADING_TOL_DEG:
            # 主动转向导致的低速，不算碰撞
            return None

        # 判定为碰撞
        self._last_event_t = now
        ev = CollideEvent(
            ts=time.time(),
            x=last.x,
            y=last.y,
            heading=last.heading,
            collide_dir_deg=last.heading,
            duration_sec=dt,
            travel_m=travel,
            avg_speed=avg_speed,
            kind=kind,
            samples=[asdict(s) for s in self._buf],
        )
        self._log(f"{LOG_PREFIX} 碰撞判定[{kind}]: pos=({ev.x:.1f},{ev.y:.1f}) "
                  f"heading={ev.heading:.1f} travel={travel:.1f}m "
                  f"speed={avg_speed:.1f}m/s dt={dt:.2f}s")
        # 判定后清空缓冲，避免同一段静止被反复判定
        self._buf.clear()
        return ev

    def feed_frame(self, frame_bgr, pos: Any = None, now: Optional[float] = None,
                   moving: bool = True) -> Optional[CollideEvent]:
        """
        每帧喂一帧客户端画面，返回 CollideEvent 表示检测到擦树/卡死。

        参数：
            frame_bgr : PrintWindow 抓到的 BGR 帧（np.ndarray）。传 None 只推进计时。
            pos       : read_pos() 对象或 (x, y)。仅用于事件落点与脱困确认，不参与判定。
            now       : 时间戳（time.time()），缺省取当前时间。
            moving    : 本帧是否在施加前进输入。False 时不判定新遮挡，但保留 STUCK 升级。

        调用方：fly_sweep 主循环在抓帧后、施加前进输入时调用。
        """
        t = time.time() if now is None else float(now)
        px = py = None
        if pos is not None:
            if hasattr(pos, "x"):
                px, py = float(pos.x), float(pos.y)
            else:
                px, py = float(pos[0]), float(pos[1])
        heading = float(getattr(pos, "heading", 0.0)) if pos is not None and hasattr(pos, "heading") else 0.0

        raw = self.vis.feed(frame_bgr, (px, py) if px is not None else None, t, moving=moving)
        if raw is None:
            return None

        # 视觉事件 → 统一 CollideEvent（复用记录器去重与栅格落点）
        kind = raw["kind"]
        ev = CollideEvent(
            ts=t,
            x=px if px is not None else 0.0,
            y=py if py is not None else 0.0,
            heading=heading,
            collide_dir_deg=heading,
            duration_sec=VCOLLIDE_STUCK_SEC if kind == "visual_stuck" else 0.0,
            travel_m=0.0,
            avg_speed=0.0,
            kind=kind,
            samples=[{"t": t, "x": px, "y": py, "heading": heading,
                      "fix": True, "score": 1.0, "skew": round(raw["skew"], 4)}],
        )
        self._log("%s 视觉事件[%s] pos=(%.1f,%.1f) skew=%.3f advice=%s"
                  % (LOG_PREFIX, kind, ev.x, ev.y, raw["skew"], self.vis.advice()))
        return ev


# =============================================================================
# 3. 事件记录器 CollideRecorder
# =============================================================================

class CollideRecorder:
    """
    碰撞事件持久化记录器。

    特性：
        - 增量写：每次 record() 立即落盘（原子替换，容忍 Ctrl+C）
        - 去重：同位置（半径 COLLIDE_HITS_DEDUP_M）+ 同方向 + 时间窗内视为重复
        - 上限：超过 COLLIDE_HITS_MAX 淘汰最旧
        - 回填：外部可通过 update_last_result() 回填抬升结果/脱困状态
    """

    def __init__(self,
                 path: str = COLLIDE_HITS_FILE,
                 log_fn: Optional[Callable[[str], None]] = None):
        self.path = path
        self._log = log_fn or (lambda m: None)
        self._events: List[Dict[str, Any]] = []
        self._load()

    # ---- 持久化 ----
    def _load(self) -> None:
        if not os.path.exists(self.path):
            self._events = []
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                self._events = data
            elif isinstance(data, dict) and "events" in data:
                self._events = data["events"]
            else:
                self._events = []
            self._log(f"{LOG_PREFIX} 载入碰撞记录 {len(self._events)} 条 <- {self.path}")
        except Exception as e:
            self._log(f"{LOG_PREFIX} 载入碰撞记录失败: {e}，从空开始")
            self._events = []

    def _save_atomic(self) -> None:
        """原子写：写临时文件 + os.replace，容忍中途 Ctrl+C。"""
        d = os.path.dirname(os.path.abspath(self.path)) or "."
        os.makedirs(d, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".collide_hits_", suffix=".tmp", dir=d)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self._events, f, ensure_ascii=False, indent=1)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except Exception:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:
                pass
            raise

    # ---- 去重 ----
    def _is_dup(self, ev: CollideEvent) -> bool:
        for old in reversed(self._events[-50:]):  # 只查最近 50 条
            try:
                ox, oy = float(old["x"]), float(old["y"])
                ots = float(old["ts"])
                oh = float(old["heading"])
            except Exception:
                continue
            if abs(ev.ts - ots) > COLLIDE_HITS_DEDUP_SEC:
                continue
            if math.hypot(ev.x - ox, ev.y - oy) > COLLIDE_HITS_DEDUP_M:
                continue
            if CollideDetector._angle_diff_deg(ev.heading, oh) > 30.0:
                continue
            return True
        return False

    # ---- 对外接口 ----
    def record(self, ev: CollideEvent) -> bool:
        """
        记录一次碰撞事件。返回 True 表示已写入，False 表示被判为重复。
        """
        if self._is_dup(ev):
            self._log(f"{LOG_PREFIX} 碰撞事件去重跳过: ({ev.x:.1f},{ev.y:.1f})")
            return False
        self._events.append(ev.to_json())
        # 上限淘汰
        if len(self._events) > COLLIDE_HITS_MAX:
            self._events = self._events[-COLLIDE_HITS_MAX:]
        try:
            self._save_atomic()
        except Exception as e:
            self._log(f"{LOG_PREFIX} 碰撞记录落盘失败: {e}")
            return False
        return True

    def update_last_result(self,
                           lift_result: Optional[float] = None,
                           escaped: Optional[bool] = None) -> None:
        """回填最近一条事件的抬升结果 / 脱困状态。"""
        if not self._events:
            return
        if lift_result is not None:
            self._events[-1]["lift_result"] = float(lift_result)
        if escaped is not None:
            self._events[-1]["escaped"] = bool(escaped)
        try:
            self._save_atomic()
        except Exception as e:
            self._log(f"{LOG_PREFIX} 回填落盘失败: {e}")

    def all_events(self) -> List[Dict[str, Any]]:
        return list(self._events)

    def recent(self, n: int = 20) -> List[Dict[str, Any]]:
        return self._events[-n:]


# =============================================================================
# 4. 危险区栅格管理器 DangerGrid
# =============================================================================

class DangerGrid:
    """
    危险区栅格管理器。

    栅格：DANGER_GRID_M = 10m 一格（世界坐标 floor 分桶）。
    每格存储：
        count      : 累计碰撞次数（封顶 DANGER_COUNT_CAP）
        last_ts    : 最近一次碰撞时间戳（time.time()）
        lift_m     : 建议抬升量（米）
        conf       : 置信度 [0,1]，随时间指数衰减

    时间衰减：
        每次查询时按 DANGER_DECAY_HALF_LIFE_SEC 半衰期对 conf 做衰减，
        conf < DANGER_CONF_MIN 的格子视为已遗忘，查询时跳过。

    持久化：
        danger_grid.json，原子写。
    """

    def __init__(self,
                 path: str = DANGER_GRID_FILE,
                 log_fn: Optional[Callable[[str], None]] = None):
        self.path = path
        self._log = log_fn or (lambda m: None)
        # key: "gx,gy" -> {"count": int, "last_ts": float, "lift_m": float, "conf": float}
        self._cells: Dict[str, Dict[str, float]] = {}
        self._load()

    # ---- 坐标 <-> 栅格 ----
    @staticmethod
    def _key(x: float, y: float) -> str:
        gx = int(math.floor(x / DANGER_GRID_M))
        gy = int(math.floor(y / DANGER_GRID_M))
        return f"{gx},{gy}"

    @staticmethod
    def _key_to_center(key: str) -> Tuple[float, float]:
        gx_s, gy_s = key.split(",")
        gx, gy = int(gx_s), int(gy_s)
        return (gx + 0.5) * DANGER_GRID_M, (gy + 0.5) * DANGER_GRID_M

    # ---- 持久化 ----
    def _load(self) -> None:
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict):
                self._cells = data
            self._log(f"{LOG_PREFIX} 载入危险栅格 {len(self._cells)} 格 <- {self.path}")
        except Exception as e:
            self._log(f"{LOG_PREFIX} 载入危险栅格失败: {e}，从空开始")
            self._cells = {}

    def _save_atomic(self) -> None:
        d = os.path.dirname(os.path.abspath(self.path)) or "."
        os.makedirs(d, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".danger_grid_", suffix=".tmp", dir=d)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self._cells, f, ensure_ascii=False, indent=1)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except Exception:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:
                pass
            raise

    # ---- 时间衰减 ----
    @staticmethod
    def _decay(conf: float, age_sec: float) -> float:
        if age_sec <= 0:
            return conf
        # 半衰期衰减
        factor = 0.5 ** (age_sec / DANGER_DECAY_HALF_LIFE_SEC)
        return conf * factor

    def _effective_conf(self, cell: Dict[str, float], now_ts: float) -> float:
        age = now_ts - float(cell.get("last_ts", now_ts))
        return self._decay(float(cell.get("conf", 0.0)), age)

    # ---- 写入 ----
    def add_hit(self, x: float, y: float, ts: Optional[float] = None) -> str:
        """
        记录一次碰撞到对应栅格。返回栅格 key。
        """
        now_ts = ts if ts is not None else time.time()
        key = self._key(x, y)
        cell = self._cells.get(key)
        if cell is None:
            cell = {"count": 0, "last_ts": now_ts, "lift_m": 0.0, "conf": 0.0}
            self._cells[key] = cell
        # 先对旧 conf 做衰减，再叠加本次
        old_conf = self._effective_conf(cell, now_ts)
        cell["count"] = min(int(cell.get("count", 0)) + 1, DANGER_COUNT_CAP)
        cell["last_ts"] = now_ts
        # 置信度：每次碰撞 +0.35，封顶 1.0
        cell["conf"] = min(1.0, old_conf + 0.35)
        # 建议抬升量：基础 + 每多一次碰撞追加，封顶
        lift = DANGER_LIFT_BASE_M + DANGER_LIFT_PER_HIT_M * (int(cell["count"]) - 1)
        cell["lift_m"] = min(DANGER_LIFT_MAX_M, lift)
        try:
            self._save_atomic()
        except Exception as e:
            self._log(f"{LOG_PREFIX} 危险栅格落盘失败: {e}")
        return key

    # ---- 查询 ----
    def query_point(self, x: float, y: float,
                    now_ts: Optional[float] = None) -> Optional[Dict[str, float]]:
        """
        查询某点所在栅格的危险信息。已遗忘（conf < DANGER_CONF_MIN）返回 None。
        返回 dict: {count, conf, lift_m, last_ts, center_x, center_y}
        """
        now_ts = now_ts if now_ts is not None else time.time()
        key = self._key(x, y)
        cell = self._cells.get(key)
        if cell is None:
            return None
        conf = self._effective_conf(cell, now_ts)
        if conf < DANGER_CONF_MIN:
            return None
        cx, cy = self._key_to_center(key)
        return {
            "count": int(cell.get("count", 0)),
            "conf": conf,
            "lift_m": float(cell.get("lift_m", 0.0)),
            "last_ts": float(cell.get("last_ts", 0.0)),
            "center_x": cx,
            "center_y": cy,
        }

    def query_ahead(self,
                    x: float, y: float, heading_deg: float,
                    lookahead_m: float = 30.0,
                    now_ts: Optional[float] = None) -> List[Dict[str, float]]:
        """
        查询前方 lookahead_m 米范围内的高置信危险格。
        返回按距离升序的列表，每项含 {dist, conf, lift_m, center_x, center_y, count}。

        实现：沿 heading 方向按 DANGER_GRID_M/2 步长采样，收集命中的栅格。
        """
        now_ts = now_ts if now_ts is not None else time.time()
        rad = math.radians(heading_deg)
        dx, dy = math.cos(rad), math.sin(rad)
        step = DANGER_GRID_M * 0.5
        n_steps = max(1, int(lookahead_m / step))
        seen = set()
        hits: List[Dict[str, float]] = []
        for i in range(1, n_steps + 1):
            px = x + dx * step * i
            py = y + dy * step * i
            key = self._key(px, py)
            if key in seen:
                continue
            seen.add(key)
            info = self.query_point(px, py, now_ts)
            if info is None:
                continue
            dist = math.hypot(info["center_x"] - x, info["center_y"] - y)
            info["dist"] = dist
            hits.append(info)
        hits.sort(key=lambda d: d["dist"])
        return hits

    # ---- 维护 ----
    def prune(self, now_ts: Optional[float] = None) -> int:
        """
        清理已遗忘的栅格（conf < DANGER_CONF_MIN）。返回清理数量。
        """
        now_ts = now_ts if now_ts is not None else time.time()
        dead = [k for k, c in self._cells.items()
                if self._effective_conf(c, now_ts) < DANGER_CONF_MIN]
        for k in dead:
            del self._cells[k]
        if dead:
            try:
                self._save_atomic()
            except Exception as e:
                self._log(f"{LOG_PREFIX} 危险栅格清理落盘失败: {e}")
        return len(dead)

    def stats(self) -> Dict[str, Any]:
        """返回栅格统计信息，便于日志复现。"""
        if not self._cells:
            return {"cells": 0, "total_hits": 0, "max_conf": 0.0}
        now_ts = time.time()
        confs = [self._effective_conf(c, now_ts) for c in self._cells.values()]
        total = sum(int(c.get("count", 0)) for c in self._cells.values())
        return {
            "cells": len(self._cells),
            "total_hits": total,
            "max_conf": max(confs) if confs else 0.0,
            "alive_cells": sum(1 for c in confs if c >= DANGER_CONF_MIN),
        }

# =============================================================================
# 5. BOSS 高飞区 BossZone
# =============================================================================

# ---- BOSS 区参数 ----
# 依据：BOSS 近身触发，需在进入触发半径前完成抬升。
# 巡航 34m/s，抬升动作（LIFT_ROUNDS/LIFT_HOLD）约需 1.5~2.5s，
# 因此提前量取 60m（≈1.8s 巡航距离），留出抬升完成时间。
BOSS_ZONE_RADIUS_M = 45.0          # 高飞区半径（米）：传送点周围此半径内必须高飞
BOSS_ZONE_ENTER_LEAD_M = 60.0      # 进入提前量（米）：距边界此距离内开始抬升
BOSS_ZONE_EXIT_HOLD_M = 25.0       # 离开恢复：出边界后再多飞此距离才恢复贴地（防抖）
BOSS_ZONE_LIFT_M = 20.0            # 抬升目标高度（米），高于常规贴地
BOSS_ZONE_FILE = "boss_zones.json" # 持久化文件名
BOSS_ZONE_MIN_CONF = 0.5           # 传送点置信度下限（低于此不建区）

# ---- 避让决策参数 ----
AVOID_LOOKAHEAD_M = 30.0           # 前方危险探测距离（米）
AVOID_SLOW_CONF = 0.5              # 置信度高于此触发减速
AVOID_LIFT_CONF = 0.6              # 置信度高于此触发抬升
AVOID_DETOUR_CONF = 0.7            # 置信度高于此触发绕行
AVOID_DETOUR_ANGLE_DEG = 35.0      # 绕行角（度）
AVOID_SLOW_FACTOR = 0.6            # 减速系数（速度乘子）
AVOID_MIN_DIST_M = 8.0             # 危险格距离小于此且高置信 → 强制绕行

# ---- 与边界守卫合流的优先级 ----
# 优先级（高→低）：
#   1. BOUND_HARD_M 硬边界：立即反向/停，覆盖一切
#   2. BOSS 区抬升：进入提前量内必须抬升，覆盖避让
#   3. BOUND_DETOUR_M 软边界：绕行，覆盖危险格绕行
#   4. 危险格避让：抬升/绕行/减速
#   5. 常规贴地
# 边界红线阈值：与 fly_sweep.py 同名常量保持一致（运行期由 set_bound_dist() 覆盖真实值）。
# 这里只作为本模块的兜底默认，避免 import 顺序依赖。
BOUND_HARD_M = 15.0
BOUND_DETOUR_M = 55.0

PRIO_BOUND_HARD = 100
PRIO_BOSS_LIFT = 80
PRIO_BOUND_DETOUR = 60
PRIO_DANGER_AVOID = 40
PRIO_NORMAL = 0


@dataclass
class BossZone:
    """单个 BOSS 高飞区。"""
    x: float
    y: float
    radius_m: float = BOSS_ZONE_RADIUS_M
    name: str = ""
    conf: float = 1.0

    def dist_to(self, px: float, py: float) -> float:
        return math.hypot(px - self.x, py - self.y)

    def contains(self, px: float, py: float) -> bool:
        return self.dist_to(px, py) <= self.radius_m

    def in_lead(self, px: float, py: float) -> bool:
        """是否处于进入提前量区间（边界外 BOSS_ZONE_ENTER_LEAD_M 内）。"""
        d = self.dist_to(px, py)
        return self.radius_m < d <= self.radius_m + BOSS_ZONE_ENTER_LEAD_M

    def in_exit_hold(self, px: float, py: float) -> bool:
        """是否处于离开保持区（边界外 BOSS_ZONE_EXIT_HOLD_M 内）。"""
        d = self.dist_to(px, py)
        return self.radius_m < d <= self.radius_m + BOSS_ZONE_EXIT_HOLD_M


class BossZoneManager:
    """
    BOSS 高飞区管理器。

    职责：
        - 从 boss_teleports / tp_truth.json v2.3 的传送点坐标构建高飞区
        - 持久化到 boss_zones.json（原子写）
        - 提供"当前是否应高飞 / 抬升目标 / 是否处于提前量"查询

    状态机（每个区独立）：
        OUTSIDE  --进入提前量-->  LEADING  --进入半径-->  INSIDE
        INSIDE   --出半径但仍在 exit_hold-->  HOLDING  --出 exit_hold-->  OUTSIDE
    """

    def __init__(self,
                 path: str = BOSS_ZONE_FILE,
                 log_fn: Optional[Callable[[str], None]] = None):
        self.path = path
        self._log = log_fn or (lambda m: None)
        self._zones: List[BossZone] = []
        # 每个区的状态：name -> "OUTSIDE"/"LEADING"/"INSIDE"/"HOLDING"
        self._state: Dict[str, str] = {}
        self._load()

    # ---- 持久化 ----
    def _load(self) -> None:
        if not os.path.exists(self.path):
            return
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
            zones = data.get("zones", []) if isinstance(data, dict) else data
            self._zones = [
                BossZone(
                    x=float(z["x"]), y=float(z["y"]),
                    radius_m=float(z.get("radius_m", BOSS_ZONE_RADIUS_M)),
                    name=str(z.get("name", "")),
                    conf=float(z.get("conf", 1.0)),
                )
                for z in zones
            ]
            self._log(f"{LOG_PREFIX} 载入 BOSS 高飞区 {len(self._zones)} 个 <- {self.path}")
        except Exception as e:
            self._log(f"{LOG_PREFIX} 载入 BOSS 高飞区失败: {e}，从空开始")
            self._zones = []

    def _save_atomic(self) -> None:
        d = os.path.dirname(os.path.abspath(self.path)) or "."
        os.makedirs(d, exist_ok=True)
        payload = {
            "version": "1.0",
            "zones": [
                {"x": z.x, "y": z.y, "radius_m": z.radius_m,
                 "name": z.name, "conf": z.conf}
                for z in self._zones
            ],
        }
        fd, tmp = tempfile.mkstemp(prefix=".boss_zones_", suffix=".tmp", dir=d)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=1)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        except Exception:
            try:
                if os.path.exists(tmp):
                    os.remove(tmp)
            except Exception:
                pass
            raise

    # ---- 构建 ----
    def load_from_teleports(self, teleports: List[Dict[str, Any]]) -> int:
        """
        从传送点列表构建高飞区。
        teleports 每项需含 x / y，可选 name / conf。
        返回新建区数量。
        """
        added = 0
        for tp in teleports:
            try:
                x = float(tp["x"])
                y = float(tp["y"])
            except Exception:
                continue
            conf = float(tp.get("conf", 1.0))
            if conf < BOSS_ZONE_MIN_CONF:
                continue
            name = str(tp.get("name", f"boss_{len(self._zones)}"))
            # 去重：同名或同坐标 5m 内不重复建
            dup = False
            for z in self._zones:
                if z.name == name or math.hypot(z.x - x, z.y - y) < 5.0:
                    dup = True
                    break
            if dup:
                continue
            self._zones.append(BossZone(x=x, y=y, name=name, conf=conf))
            added += 1
        if added:
            try:
                self._save_atomic()
            except Exception as e:
                self._log(f"{LOG_PREFIX} BOSS 高飞区落盘失败: {e}")
            self._log(f"{LOG_PREFIX} 新建 BOSS 高飞区 {added} 个")
        return added

    # ---- 查询 ----
    def evaluate(self, px: float, py: float) -> Dict[str, Any]:
        """
        评估当前位置相对所有 BOSS 区的状态。
        返回：
            {
              "need_lift": bool,        # 是否需要高飞
              "lift_target_m": float,   # 抬升目标高度（need_lift=True 时有效）
              "in_lead": bool,          # 是否处于进入提前量
              "zone_name": str,         # 命中的区名（多个取最近）
              "dist_m": float,          # 到最近区边界距离
              "state": str,             # 最近区的状态
            }
        """
        if not self._zones:
            return {"need_lift": False, "lift_target_m": 0.0,
                    "in_lead": False, "zone_name": "", "dist_m": 1e9, "state": "OUTSIDE"}

        # 找最近的区
        best = None
        best_d = 1e18
        for z in self._zones:
            d = z.dist_to(px, py)
            if d < best_d:
                best_d = d
                best = z
        assert best is not None

        # 状态机推进
        prev = self._state.get(best.name, "OUTSIDE")
        if best.contains(px, py):
            new_state = "INSIDE"
        elif best.in_exit_hold(px, py) and prev in ("INSIDE", "HOLDING"):
            # 注意：exit_hold 半径(25m) < lead 半径(60m)，必须先判 exit_hold，
            # 否则 HOLDING 永远不可达（会被 LEADING 抢走）。
            new_state = "HOLDING"
        elif best.in_lead(px, py):
            new_state = "LEADING"
        else:
            new_state = "OUTSIDE"
        self._state[best.name] = new_state

        need_lift = new_state in ("LEADING", "INSIDE", "HOLDING")
        return {
            "need_lift": need_lift,
            "lift_target_m": BOSS_ZONE_LIFT_M if need_lift else 0.0,
            "in_lead": new_state == "LEADING",
            "zone_name": best.name,
            "dist_m": best_d - best.radius_m,
            "state": new_state,
        }

    def zones(self) -> List[BossZone]:
        return list(self._zones)


# =============================================================================
# 6. 避让决策器 AvoidPlanner
# =============================================================================

@dataclass
class Advice:
    """每帧决策建议。"""
    lift: bool = False                 # 是否抬升
    lift_target_m: float = 0.0         # 抬升目标高度
    detour_deg: float = 0.0            # 绕行角（正=右转，负=左转）
    slow_factor: float = 1.0           # 速度乘子（<1 减速）
    priority: int = PRIO_NORMAL        # 决策优先级（高覆盖低）
    reason: str = ""                   # 决策原因（日志复现用）

    def to_log(self) -> str:
        return (f"lift={self.lift}({self.lift_target_m:.1f}m) "
                f"detour={self.detour_deg:.1f}° slow={self.slow_factor:.2f} "
                f"prio={self.priority} reason={self.reason}")


class AvoidPlanner:
    """
    避让决策器：结合 DangerGrid + BossZone + 边界守卫，输出每帧建议。

    优先级（高→低）：
        1. BOUND_HARD_M 硬边界：立即停/反向（外部执行，本类只标记）
        2. BOSS 区抬升
        3. BOUND_DETOUR_M 软边界：绕行
        4. 危险格避让：抬升/绕行/减速
        5. 常规贴地

    与边界守卫合流：
        外部把当前到红线的距离 bound_dist_m 传入 plan()，
        本类按 BOUND_HARD_M / BOUND_DETOUR_M 判定优先级，
        但实际"停/反向"动作仍由 fly_sweep 的边界守卫执行，
        本类只保证不发出与之冲突的建议（高优先级覆盖低优先级）。
    """

    def __init__(self,
                 grid: DangerGrid,
                 boss: BossZoneManager,
                 log_fn: Optional[Callable[[str], None]] = None):
        self.grid = grid
        self.boss = boss
        self._log = log_fn or (lambda m: None)

    def plan(self,
             x: float, y: float, heading_deg: float,
             bound_dist_m: float = 1e9,
             now_ts: Optional[float] = None) -> Advice:
        """
        输出本帧建议。

        参数：
            x, y          : 当前世界坐标
            heading_deg   : 当前朝向（度）
            bound_dist_m  : 到最近边界红线的距离（米），由 fly_sweep 边界守卫提供
            now_ts        : 时间戳（默认 time.time()）

        返回 Advice。调用方按 priority 决定是否采纳。
        """
        now_ts = now_ts if now_ts is not None else time.time()
        adv = Advice()

        # ---- 优先级 1：硬边界 ----
        if bound_dist_m <= BOUND_HARD_M:
            adv.priority = PRIO_BOUND_HARD
            adv.slow_factor = 0.0
            adv.reason = f"BOUND_HARD dist={bound_dist_m:.1f}m"
            return adv

        # ---- 优先级 2：BOSS 区抬升 ----
        bz = self.boss.evaluate(x, y)
        if bz["need_lift"]:
            adv.priority = PRIO_BOSS_LIFT
            adv.lift = True
            adv.lift_target_m = bz["lift_target_m"]
            adv.reason = f"BOSS_ZONE {bz['zone_name']} state={bz['state']} d={bz['dist_m']:.1f}m"
            # BOSS 区抬升不覆盖硬边界，但覆盖软边界与危险格
            return adv

        # ---- 优先级 3：软边界绕行 ----
        if bound_dist_m <= BOUND_DETOUR_M:
            adv.priority = PRIO_BOUND_DETOUR
            # 绕行方向：朝远离边界方向（外部未给边界法向，用 heading 反向偏转）
            adv.detour_deg = AVOID_DETOUR_ANGLE_DEG
            adv.slow_factor = 0.8
            adv.reason = f"BOUND_DETOUR dist={bound_dist_m:.1f}m"
            return adv

        # ---- 优先级 4：危险格避让 ----
        hits = self.grid.query_ahead(x, y, heading_deg,
                                     lookahead_m=AVOID_LOOKAHEAD_M,
                                     now_ts=now_ts)
        if hits:
            # 取最近的高置信格
            top = hits[0]
            conf = top["conf"]
            dist = top["dist"]
            if conf >= AVOID_DETOUR_CONF or dist <= AVOID_MIN_DIST_M:
                adv.priority = PRIO_DANGER_AVOID
                adv.detour_deg = AVOID_DETOUR_ANGLE_DEG
                adv.slow_factor = AVOID_SLOW_FACTOR
                adv.reason = f"DANGER_DETOUR conf={conf:.2f} dist={dist:.1f}m"
                return adv
            if conf >= AVOID_LIFT_CONF:
                adv.priority = PRIO_DANGER_AVOID
                adv.lift = True
                adv.lift_target_m = float(top["lift_m"])
                adv.reason = f"DANGER_LIFT conf={conf:.2f} dist={dist:.1f}m lift={top['lift_m']:.1f}m"
                return adv
            if conf >= AVOID_SLOW_CONF:
                adv.priority = PRIO_DANGER_AVOID
                adv.slow_factor = AVOID_SLOW_FACTOR
                adv.reason = f"DANGER_SLOW conf={conf:.2f} dist={dist:.1f}m"
                return adv

        # ---- 优先级 5：常规 ----
        adv.priority = PRIO_NORMAL
        adv.reason = "NORMAL"
        return adv


# =============================================================================
# 7. 与 fly_sweep 的接口函数（最小侵入）
# =============================================================================

# 模块级单例（fly_sweep 只需调用下面 5 个函数，不改主循环架构）
_detector: Optional[CollideDetector] = None
_recorder: Optional[CollideRecorder] = None
_grid: Optional[DangerGrid] = None
_boss: Optional[BossZoneManager] = None
_planner: Optional[AvoidPlanner] = None
_last_advice: Advice = Advice()


def _reset_last_advice() -> None:
    """清掉上一段航段遗留的避让建议，防止新航段起步就带旧结论触发脱困。"""
    global _last_advice
    _last_advice = Advice()
_log_fn: Callable[[str], None] = lambda m: None


def init_collide_learn(log_fn: Optional[Callable[[str], None]] = None,
                       hits_path: str = COLLIDE_HITS_FILE,
                       grid_path: str = DANGER_GRID_FILE,
                       boss_path: str = BOSS_ZONE_FILE,
                       boss_teleports: Optional[List[Dict[str, Any]]] = None) -> None:
    """
    初始化碰撞学习模块。fly_sweep 启动时调用一次。

    参数：
        log_fn        : 日志函数（通常传 fs.log）
        hits_path     : 碰撞事件文件路径
        grid_path     : 危险栅格文件路径
        boss_path     : BOSS 高飞区文件路径
        boss_teleports: BOSS 传送点列表（可选，用于首次建区）
    """
    global _detector, _recorder, _grid, _boss, _planner, _log_fn
    _log_fn = log_fn or (lambda m: None)
    _detector = CollideDetector(log_fn=_log_fn)
    _recorder = CollideRecorder(path=hits_path, log_fn=_log_fn)
    _grid = DangerGrid(path=grid_path, log_fn=_log_fn)
    _boss = BossZoneManager(path=boss_path, log_fn=_log_fn)
    if boss_teleports:
        _boss.load_from_teleports(boss_teleports)
    _planner = AvoidPlanner(_grid, _boss, log_fn=_log_fn)
    _log_fn(f"{LOG_PREFIX} 初始化完成: hits={len(_recorder.all_events())} "
            f"grid={_grid.stats()} boss_zones={len(_boss.zones())}")


def on_tick(pos: Any, heading: float, score: float, fix: bool,
            now: Optional[float] = None, moving: bool = True,
            frame: Optional[Any] = None) -> Optional[Advice]:
    """
    每帧调用。fly_sweep 主循环在 read_pos() 之后调用。

    参数：
        pos     : read_pos() 返回对象（需含 .x/.y），或直接传 (x,y)
        heading : 当前朝向（度）
        score   : 当前 score
        fix     : 定位是否有效
        now     : 时间戳（默认 time.time()）
        moving  : 本帧是否正在施加前进输入（W）。必须传真实值：
                  fly_sweep 在"正在赶路且已按下 W"时为 True；停飞/抬升/转向等待时为 False。

    返回本帧 Advice（同时内部更新碰撞检测与栅格）。
    """
    global _last_advice
    if _detector is None or _planner is None:
        return None

    # 兼容 pos 为对象或元组
    if hasattr(pos, "x"):
        px, py = float(pos.x), float(pos.y)
    else:
        px, py = float(pos[0]), float(pos[1])

    # 构造检测器输入（复用 PosSample 字段）
    class _P:
        pass
    p = _P()
    p.x, p.y = px, py
    p.heading = float(heading)
    p.fix = bool(fix)
    p.score = float(score)

    # 碰撞检测：有帧走视觉通道；无帧时按 VCOLLIDE_POS_FALLBACK 决定是否退回坐标法
    _t = now if now is not None else time.time()
    if frame is not None:
        ev = _detector.feed_frame(frame, p, now=_t, moving=moving)
    else:
        ev = _detector.update(p, moving=moving)
    if ev is not None and _recorder is not None and _grid is not None:
        _recorder.record(ev)
        _grid.add_hit(ev.x, ev.y, ts=ev.ts)

    # 避让决策（bound_dist_m 由外部通过 set_bound_dist 注入，默认无穷远）
    adv = _planner.plan(px, py, float(heading),
                        bound_dist_m=_bound_dist_m,
                        now_ts=now if now is not None else time.time())
    _last_advice = adv
    return adv


# 视觉泵：主循环每轮调用，在原本纯 sleep 的等待里按独立帧率抓帧喂判据
def pump(duration, pos=None, grab_fn=None, fps=None, moving=True,
         heading=0.0, score=1.0, fix=True):
    """
    在 duration 秒内按 fps 抓帧喂视觉判据，返回本段时间内产生的事件列表。

    设计意图：
        fly_sweep 的推进主循环是 ~0.3s 一轮（read_pos 卡着 HTTP 往返），
        但 skew 判据需要 ~9fps 才有意义。把主循环原本的 time.sleep(0.30)
        换成 pump(0.30, ...)，坐标照旧低频，视觉跑独立高频，互不牵连。

    参数:
        duration : 本段时间预算（秒），一般等于主循环原本的 sleep 时长
        pos      : 本段时间用的定位（上一轮 read_pos 结果，对象或 (x,y)）。可为 None
        grab_fn  : 无参可调用，返回 BGR ndarray 或 None。为 None 时退化为纯 sleep
        fps      : 视觉帧率，默认 VCOLLIDE_FPS
        moving   : 本段是否正按住 W 前进

    返回:
        events : list[CollideEvent]，本段内新产生的碰撞事件（已记账到 recorder/grid）
    """
    _t0 = time.time()
    _end = _t0 + float(duration)
    if grab_fn is None or not VCOLLIDE_ENABLED or _detector is None:
        _left = _end - time.time()
        if _left > 0:
            time.sleep(_left)
        return []

    _fps = float(fps if fps else VCOLLIDE_FPS)
    _iv = 1.0 / max(1.0, _fps)
    _p = None
    if pos is not None:
        class _P:
            pass
        _p = _P()
        if hasattr(pos, "x"):
            _p.x, _p.y = float(pos.x), float(pos.y)
        else:
            _p.x, _p.y = float(pos[0]), float(pos[1])
        _p.heading = float(heading)
        _p.fix = bool(fix)
        _p.score = float(score)

    out = []
    while True:
        _s = time.perf_counter()
        try:
            _fr = grab_fn()
        except Exception as _e:
            _fr = None
            _detector._log("%s 抓帧异常: %s" % (LOG_PREFIX, _e))
        if _fr is not None:
            _ev = _detector.feed_frame(_fr, _p, now=time.time(), moving=moving)
            if _ev is not None:
                out.append(_ev)
                if _recorder is not None and _grid is not None:
                    _recorder.record(_ev)
                    _grid.add_hit(_ev.x, _ev.y, ts=_ev.ts)
        _rest = _iv - (time.perf_counter() - _s)
        _left = _end - time.time()
        if _left <= 0:
            break
        time.sleep(min(max(0.0, _rest), _left))
    return out


# 边界距离注入（fly_sweep 边界守卫每帧调用，避免改 on_tick 签名）
_bound_dist_m: float = 1e9

# v22：当前坐骑实测速度注入（m/s）。速度未知时为 None，判据退回固定门限。
_CUR_SPD: Optional[float] = None


def set_speed(spd_ms: Optional[float]) -> None:
    """fly_sweep 每段推进前注入实测速度，供 _is_ap_still 按速度换算静止门限。"""
    global _CUR_SPD
    try:
        _CUR_SPD = float(spd_ms) if spd_ms else None
    except Exception:
        _CUR_SPD = None


def reset_visual() -> None:
    """清空视觉判据状态（传送/落地升高后必须调用）。

    传送会换场景，基线、遮挡窗口、静止计时全部作废；不重置会出现两种误判：
    传送黑屏被当深度遮挡、新场景光照被旧基线带偏。
    """
    global _last_advice
    try:
        if _detector is not None and getattr(_detector, "vis", None) is not None:
            _detector.vis.reset()
    except Exception:
        pass
    _last_advice = Advice()


def set_bound_dist(dist_m: float) -> None:
    """fly_sweep 边界守卫每帧调用，注入到最近红线的距离（米）。"""
    global _bound_dist_m
    _bound_dist_m = float(dist_m)


def on_collide(event: CollideEvent) -> None:
    """
    外部显式上报一次碰撞（例如 fly_sweep 自己检测到卡住时调用）。
    与 on_tick 内部检测互补，不重复记录（recorder 会去重）。
    """
    if _recorder is None or _grid is None:
        return
    if _recorder.record(event):
        _grid.add_hit(event.x, event.y, ts=event.ts)


def get_advice() -> Advice:
    """返回最近一帧的建议（供 fly_sweep 在动作执行处读取）。"""
    return _last_advice


def visual_hint() -> str:
    """
    返回视觉遮挡通道的脱困提示（供 fly_sweep 在动作执行处读取）：
        "none"      : 无遮挡
        "side_slip" : 擦树侧滑中，应侧向脱离而非继续前进
        "lift_back" : 已卡死，应抬升 + 后退
    """
    if _detector is None:
        return "none"
    return _detector.vis.advice()


def visual_stats() -> Dict[str, Any]:
    """视觉通道运行态，供日志/自检输出。"""
    if _detector is None:
        return {}
    v = _detector.vis
    return {"state": v.state, "skew_med": v._last_skew_med,
            "drop": dict(v.drop_stats), "hint": v.advice()}


def report_lift_result(lift_result: Optional[float] = None,
                       escaped: Optional[bool] = None) -> None:
    """fly_sweep 在抬升动作完成后调用，回填最近一次碰撞的抬升结果。"""
    if _recorder is not None:
        _recorder.update_last_result(lift_result=lift_result, escaped=escaped)


# =============================================================================
# 8. __main__ 自检
# =============================================================================

if __name__ == "__main__":
    import sys

    def _log(m: str) -> None:
        print(m)

    # 用临时目录，避免污染工作区
    tmpdir = tempfile.mkdtemp(prefix="collide_learn_selftest_")
    hits_p = os.path.join(tmpdir, "collide_hits.json")
    grid_p = os.path.join(tmpdir, "danger_grid.json")
    boss_p = os.path.join(tmpdir, "boss_zones.json")

    print("=" * 60)
    print("自检 1：CollideDetector 碰撞判定")
    print("=" * 60)
    det = CollideDetector(log_fn=_log)

    class _P:
        def __init__(self, x, y, h, fix=True, sc=1.0, t=None):
            self.x, self.y, self.heading = x, y, h
            self.fix, self.score = fix, sc
            self.t = t

    def _feed(n, fn, moving=True):
        """喂 n 帧，返回期间产生的所有碰撞事件。"""
        evs = []
        for i in range(n):
            e = det.update(fn(i), moving=moving)
            if e is not None:
                evs.append(e)
        return evs

    # ---- 视觉通道判据自检 ----
    # 原坐标塌缩用例（顶树判 hard / 半速判 blocked）随坐标通道退出碰撞判定一并停用：
    # 实测贴树侧滑时 AP 位移不塌缩（e12 撞树 1.84s 仍走 34.2m），坐标法无法区分，
    # 继续保留只会让自检长期红灯。现按生产实际判据改用视觉通道验证。
    _rng = np.random.RandomState(0)
    # 注意：下面 720x1280 只是随机合成噪声图的尺寸，与真实抓帧无关。
    # 本机唯一有效口径见 README「本机运行环境口径」：客户区 1600x900，1280x720 是历史设备值。

    def _scene_clear():
        return _rng.randint(0, 255, (720, 1280, 3), dtype=np.uint8)

    def _scene_wall():
        b = _rng.normal(100, 12, (720, 1280)).clip(0, 255)
        b[_rng.rand(720, 1280) < 0.30] += 80
        g = np.clip(b, 0, 255).astype(np.uint8)
        return np.dstack([g, g, g])

    def _run(vis, n, img_fn, pos_fn, t0):
        out = []
        t = t0
        for i in range(n):
            e = vis.feed(img_fn(), pos_fn(i), t, moving=True)
            if e is not None:
                out.append(e)
            t += 0.11
        return out, t

    vis = det.vis
    vis.reset()
    e1, t = _run(vis, 45, _scene_clear, lambda i: (i * 5.0, 0.0), 0.0)
    assert not e1, f"视觉通道高空巡航误判 {len(e1)} 次"
    print("  [OK] 视觉通道：高空巡航未误判")

    e2, t = _run(vis, 25, _scene_wall, lambda i: (400.0, 0.0), t)
    kinds = [x["kind"] for x in e2]
    assert e2 and kinds[-1] == "visual_stuck", f"视觉通道顶死未判卡死：{kinds}"
    _e = e2[-1]
    print("  [OK] 视觉通道：顶死判卡死 skew=%.3f stall=%.2fs base=%.3f"
          % (_e["skew"], _e["stall"], _e["base"] or 0.0))

    vis.reset()
    e1, t = _run(vis, 45, _scene_clear, lambda i: (i * 5.0, 0.0), 0.0)
    e2, t = _run(vis, 5, _scene_wall, lambda i: (400.0, 0.0), t)
    e3, t = _run(vis, 20, _scene_clear, lambda i: (400.0 + i * 8.0, i * 8.0), t)
    assert not (e1 + e2 + e3), f"视觉通道擦过即走误报 {(e1+e2+e3)} 次"
    print("  [OK] 视觉通道：擦过即走未误报（不触发多余脱困）")

    print("=" * 60)
    print("自检 2：CollideRecorder 持久化 + 去重")
    print("=" * 60)
    rec = CollideRecorder(path=hits_p, log_fn=_log)
    ev1 = CollideEvent(ts=time.time(), x=10, y=10, heading=0,
                       collide_dir_deg=0, duration_sec=1.2,
                       travel_m=5, avg_speed=4, samples=[])
    assert rec.record(ev1) is True
    # 同位置同方向 30s 内 → 去重
    ev2 = CollideEvent(ts=time.time() + 1, x=10.5, y=10.5, heading=5,
                       collide_dir_deg=5, duration_sec=1.2,
                       travel_m=5, avg_speed=4, samples=[])
    assert rec.record(ev2) is False, "去重失败"
    print(f"  [OK] 记录 1 条，去重 1 条，文件存在={os.path.exists(hits_p)}")
    # 重新载入验证
    rec2 = CollideRecorder(path=hits_p, log_fn=_log)
    assert len(rec2.all_events()) == 1
    print("  [OK] 重新载入 1 条")

    print("=" * 60)
    print("自检 3：DangerGrid 栅格 + 衰减 + 前方查询")
    print("=" * 60)
    grid = DangerGrid(path=grid_p, log_fn=_log)
    grid.add_hit(100, 100)
    grid.add_hit(100, 100)
    info = grid.query_point(100, 100)
    assert info is not None and info["count"] == 2
    print(f"  [OK] 同格 2 次碰撞: count={info['count']} conf={info['conf']:.2f} "
          f"lift={info['lift_m']:.1f}m")
    # 前方查询：站在 (50,100) 朝 +x，应查到 (100,100) 的格
    ahead = grid.query_ahead(50, 100, 0.0, lookahead_m=80.0)
    assert len(ahead) >= 1, "前方查询未命中"
    print(f"  [OK] 前方查询命中 {len(ahead)} 格，最近 dist={ahead[0]['dist']:.1f}m")
    # 衰减：把 last_ts 拨回 2 个半衰期前
    key = DangerGrid._key(100, 100)
    grid._cells[key]["last_ts"] = time.time() - 2 * DANGER_DECAY_HALF_LIFE_SEC
    info2 = grid.query_point(100, 100)
    assert info2 is not None and info2["conf"] < info["conf"]
    print(f"  [OK] 2 半衰期后 conf={info2['conf']:.3f} < 原 {info['conf']:.3f}")

    print("=" * 60)
    print("自检 4：BossZoneManager 建区 + 状态机")
    print("=" * 60)
    boss = BossZoneManager(path=boss_p, log_fn=_log)
    n = boss.load_from_teleports([
        {"x": 500, "y": 500, "name": "boss_A"},
        {"x": 500, "y": 500, "name": "boss_A"},  # 重复，应跳过
    ])
    assert n == 1, f"建区数量错误: {n}"
    print(f"  [OK] 建区 {n} 个")
    # 远处：不抬升
    r = boss.evaluate(0, 0)
    assert r["need_lift"] is False
    print(f"  [OK] 远处 state={r['state']} need_lift={r['need_lift']}")
    # 提前量区：距边界 50m（半径 45，即距中心 95m）
    r = boss.evaluate(500 + 95, 500)
    assert r["need_lift"] is True and r["state"] == "LEADING"
    print(f"  [OK] 提前量 state={r['state']} lift_target={r['lift_target_m']:.1f}m")
    # 区内
    r = boss.evaluate(500, 500)
    assert r["need_lift"] is True and r["state"] == "INSIDE"
    print(f"  [OK] 区内 state={r['state']}")
    # 离开保持区（距中心 45+20=65m）
    r = boss.evaluate(500 + 65, 500)
    assert r["state"] == "HOLDING"
    print(f"  [OK] 离开保持 state={r['state']}")
    # 完全离开
    r = boss.evaluate(500 + 200, 500)
    assert r["state"] == "OUTSIDE"
    print(f"  [OK] 完全离开 state={r['state']}")

    print("=" * 60)
    print("自检 5：AvoidPlanner 优先级合流")
    print("=" * 60)
    planner = AvoidPlanner(grid, boss, log_fn=_log)
    # 硬边界优先
    adv = planner.plan(0, 0, 0.0, bound_dist_m=BOUND_HARD_M - 1)
    assert adv.priority == PRIO_BOUND_HARD
    print(f"  [OK] 硬边界: {adv.to_log()}")
    # BOSS 区抬升覆盖软边界
    adv = planner.plan(500, 500, 0.0, bound_dist_m=BOUND_DETOUR_M - 1)
    assert adv.priority == PRIO_BOSS_LIFT
    print(f"  [OK] BOSS 抬升覆盖软边界: {adv.to_log()}")
    # 软边界
    adv = planner.plan(0, 0, 0.0, bound_dist_m=BOUND_DETOUR_M - 1)
    assert adv.priority == PRIO_BOUND_DETOUR
    print(f"  [OK] 软边界: {adv.to_log()}")
    # 危险格绕行（站在 (50,100) 朝 +x，前方 (100,100) 有碰撞）
    # 注意：自检 3 末尾把该格 last_ts 拨回过 2 个半衰期，这里补命中把 conf 抬回可用区间
    grid.add_hit(100, 100)
    grid.add_hit(100, 100)
    adv = planner.plan(75, 100, 0.0, bound_dist_m=1e9)
    assert adv.priority == PRIO_DANGER_AVOID
    print(f"  [OK] 危险格避让: {adv.to_log()}")
    # 常规
    adv = planner.plan(-500, -500, 0.0, bound_dist_m=1e9)
    assert adv.priority == PRIO_NORMAL
    print(f"  [OK] 常规: {adv.to_log()}")

    print("=" * 60)
    print("自检 6：模块级接口 init/on_tick/get_advice")
    print("=" * 60)
    init_collide_learn(log_fn=_log,
                       hits_path=hits_p, grid_path=grid_p, boss_path=boss_p,
                       boss_teleports=[{"x": 500, "y": 500, "name": "boss_A"}])
    # 模拟一帧
    class _Pos:
        x, y = 500.0, 500.0
    adv = on_tick(_Pos(), heading=0.0, score=1.0, fix=True)
    assert adv is not None and adv.priority == PRIO_BOSS_LIFT
    print(f"  [OK] on_tick 返回 BOSS 抬升: {adv.to_log()}")
    assert get_advice().priority == PRIO_BOSS_LIFT
    print("  [OK] get_advice 一致")
    # 注入边界距离
    set_bound_dist(BOUND_HARD_M - 1)
    adv = on_tick(_Pos(), heading=0.0, score=1.0, fix=True)
    assert adv.priority == PRIO_BOUND_HARD
    print(f"  [OK] set_bound_dist 生效: {adv.to_log()}")

    print("=" * 60)
    print("全部自检通过")
    print("=" * 60)
    # 清理临时目录
    try:
        import shutil
        shutil.rmtree(tmpdir, ignore_errors=True)
    except Exception:
        pass
    sys.exit(0)
