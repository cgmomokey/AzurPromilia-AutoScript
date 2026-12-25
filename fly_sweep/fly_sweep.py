#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
蓝色星原 自动飞行扫图执行器 v2
===============================================
坐标：助手自有视觉定位（内置小地图 SIFT + 朝向）；★ 不调用 APbetterMap / 8765
输入：SendInput 扫描码键鼠（与 AzurAssistant 同方案）
高度：无回传，采用时间开环 + 事件闭环
      巡航时周期性轻压 Ctrl 压低高度；
      检测到位移停滞（阻挡/贴地）→ 空格抬升，恢复后延时再压低。
急停：F10 / 鼠标甩到左上角 / Ctrl+C
标记：飞行途中按 F9 = 记录当前坐标 + 存一张全屏截图到 marks\
"""
import ctypes, ctypes.wintypes as wt, json, math, os, random, statistics, sys, time
import urllib.request, urllib.parse
import region_map

try:                       # 遮挡无关抓屏层（PrintWindow 优先，窗口被盖住也能取帧）
    import wgrab
except Exception as _e:
    wgrab = None
    print("[warn] wgrab 不可用，退回 BitBlt 抓屏: %s" % _e)

try:                       # 视觉碰撞判据（skew 相对基线 + 停滞证据，见 collide_learn.py）
    import collide_learn
except Exception as _e:
    collide_learn = None
    print("[warn] collide_learn 不可用，视觉碰撞通道关闭: %s" % _e)

try:                       # F174 撞界决策策略（影子接入：只记建议，不改变飞行）
    import bound_policy as _bp
except Exception as _e:
    _bp = None
    print("[warn] bound_policy 不可用，F174 影子通道关闭: %s" % _e)

try:                       # 输入前门禁（窗口锁定 / 失焦抢回 / 打断熔断）
    import wguard
except Exception as _e:
    wguard = None
    print("[warn] wguard 不可用，输入门禁关闭: %s" % _e)

try:                       # 小地图红线边界识别（游戏自带小地图）
    import minimap_bound
except Exception as _e:    # 缺依赖时不阻断主流程，只是失去红线守卫
    minimap_bound = None
    print("[warn] minimap_bound 不可用: %s" % _e)

try:                       # ★ MAP 红线边界判据（老板手绘外环 → 1024 距离场，全域无盲区）
    import map_bound
except Exception as _e:    # 缺依赖/缺距离场时降级回小地图判据，不阻断主流程
    map_bound = None
    print("[warn] map_bound 不可用: %s" % _e)

try:                       # 精灵蛋识别（白蛋图标 + 黄色花纹）
    import egg_hunt
except Exception as _e:    # 缺依赖时不阻断主流程，只是失去自动捡蛋
    egg_hunt = None
    print("[warn] egg_hunt 不可用: %s" % _e)

try:                       # 扫图记录（方案A）：哪儿飞过了、下一步往哪飞
    import sweep_log
except Exception as _e:
    sweep_log = None
    print("[warn] sweep_log 不可用: %s" % _e)

try:                       # 窗口守护：游戏 UI 关了/长时间失焦就停，不盲飞
    import win_guard
except Exception as _e:
    win_guard = None
    print("[warn] win_guard 不可用: %s" % _e)

try:                       # 窗口锁定：一次锁句柄 + 客户区实时换算（蔚蓝助手/一条龙同框架）
    import win_lock
    from win_lock import LockLost
except Exception as _e:    # 缺模块时退回旧的"全屏坐标"行为，不阻断主流程
    win_lock = None

    class LockLost(RuntimeError):
        """win_lock 缺失时的占位异常（此时不会抛）。"""
        reason = "win_lock_missing"

    print("[warn] win_lock 不可用: %s" % _e)

try:                       # 星彩/闪光标识 UI 记录：出现即记大概位置，便于事后知道哪里有
    import sparkle_watch
except Exception as _e:
    sparkle_watch = None
    print("[warn] sparkle_watch 不可用: %s" % _e)

try:                       # F158（2026-12-09 老板）S 跑法：纯计算模块，加载失败就退回直线跑法
    import s_run
except Exception as _e:
    s_run = None
    print("[warn] s_run 不可用（S 跑法关闭）: %s" % _e)

try:                       # F159（2026-12-09 老板）temp 旧截图定期清理
    import temp_clean
except Exception as _e:
    temp_clean = None
    print("[warn] temp_clean 不可用: %s" % _e)

try:                       # F168（2026-12-09 老板）BOSS 区域防守：金色世界 BOSS 绕行 + 金红圈禁降
    import boss_guard
except Exception as _e:
    boss_guard = None
    print("[warn] boss_guard 不可用（BOSS 圈防守关闭，退回旧硬编码危险点）: %s" % _e)

try:                       # F284（2026-12-14 老板）BOSS 避战/脱战优先级判定：领地白字 + 顶部血条
    import boss_escape
except Exception as _e:
    boss_escape = None
    print("[warn] boss_escape 不可用（BOSS 脱战判定关闭，进战斗只能等急停）: %s" % _e)

try:                       # F239（2026-12-11 老板）禁飞区（不可飞地形）绕飞：地图中心蓝色漩涡等
    import nofly_zone
except Exception as _e:
    nofly_zone = None
    print("[warn] nofly_zone 不可用（禁飞区绕飞关闭，中心漩涡会照旧卡死）: %s" % _e)

try:                       # ★ F356（2026-12-21 老板）输入可达性自检：UIPI 完整性级别比对（纯只读）
    import input_rights
except Exception as _e:
    input_rights = None
    print("[warn] input_rights 不可用（输入权限自检关闭，UIPI 静默丢弃将无法提前预警）: %s" % _e)

# ---- F158/F159：2026-12-09 老板 6 条建议对应的开关（默认全保守）----
S_RUN_ENABLE = False         # True=启用 S 跑法（曲线起伏飞行）；界面勾选「S 跑法」或 --s-run 打开
S_RUN_MODE = "cover"         # cover=全覆盖型（A=10m/半波30m） / fast=省时型（A=6m/半波50m）
S_RUN_PITCH_LEVEL = True     # True=S 跑法期间做视角水平校正（防止镜头往下把人带低）
POSE_WATCH = True            # True=飞行中实时姿态守卫（变走路/陆坐骑 → 空格×3 恢复飞行）
POSE_WATCH_EVERY = 1.2       # s：飞行中姿态判定间隔
POSE_WATCH_TRIGGER = 2       # 连续几次判"非飞行"才动手（抗单帧误判）
# ★ F273（2026-12-13 老板）：连续几次"召唤不出飞行坐骑"就判姿态失锁（贴地 0 m/s 打转）。
#   21:36 那轮实测：坐骑掉了以后每拍都尝试恢复、每拍都失败，日志还谎报成功，
#   人贴地走 + 贴界 → 低空受阻/地形脱困/边界绕行全无效，25 分钟耗到 F10。
POSE_RECOVER_MAX_FAIL = 2    # 次：连续恢复失败达到此数 → 转传送脱困，传不了就中止本轮
# F211（2026-12-10 老板）：坐骑丢失误判降权。老板口径「坐骑姿态右下有速度面板（停止也有 0），
#   走路姿态没有面板」——面板判据后续按实测定标再加；这一版先用零成本的运动学硬证据：
#   实测位移速度。走路最快几米每秒，骑行/飞行是 30~47 m/s，高于阈值就绝不可能是走路，
#   此时视觉 walk/ride_land 一律作废，不许再空格×3/T 去干扰正在飞的坐骑。
POSE_VETO_SPD = 12.0         # m/s：实测位移高于此值 → 视觉"走路/陆地坐骑"判据作废
POSE_VETO_DT = 3.5           # s：两次采样间隔上限，超过就不算瞬时速度（AP 暂盲后不可信）
# F210（2026-12-10 老板）：红线判据降权并与"学习碰撞框架"合流。红线来自官方边界烘焙的距离场，
#   是几何真值但不是"真墙"：空旷区一慢就被判贴界收手，现场就是反复撞界/传送。
#   collide_learn 的视觉遮挡通道（skew+停滞证据）是"真的撞到东西"的独立判据，两者交叉：
#   红线说贴界、视觉通道却说一路无遮挡且人还在动 → 红线降权为预警，改道继续飞，不收手不传送。
BOUND_VIS_VETO = True        # True=红线 HARD 先过学习碰撞通道复核
BOUND_VIS_VETO_SPD = 15.0    # m/s：实测速度高于此值才算"还在飞"，才允许否决红线（F266：8.0 太低，
                             #   12-12 那轮 45 次降权里 6 次实测只有 10.2~13.0 m/s，属贴墙低速被放过）
BOUND_AWAY_DEG = 70.0        # F215：航向与 MAP 安全侧夹角在此内算"背离边界"，红线封顶放行
BOUND_MIN_LEG = 40.0         # F217：距界不足起步航段时给的最小起步长度（视觉无遮挡才给）
TEMP_CLEAN_DAYS = 1.0         # F444：>0=开扫前清理 temp 里超过 N 天的旧截图；0=不动

# ---- 星彩闪光记录 ----
SPARKLE_WATCH = True         # ★ v25（2026-12-07 老板：开启闪光/异彩精灵记录，保存精灵位置）：飞行途中采样闪光标识 UI 并存位置
SPARKLE_WATCH_OLD = False    # v24 原值（保留供回滚）
_SPARKLE_WATCH_OFF = False   # v24（2026-12-07 老板：若干扰就处理掉）：默认关闭，飞行途中不再采样闪光/星彩 UI（曾挤占飞行预算）
_LP = [None]                 # 最近一次定位 (x, y, heading)：供后台闪光采样线程使用
# v26：周期大地图留档改为默认关闭（0）。
#   实测教训（2026-12-07 14:54）：map_shot 按 M 开图截完再按 M 收图，一旦第二次 M 被吞，
#   大地图就残留 → 小地图不可见 → AP 全程失锁 → 连续丢失被误判成"洞内"→ 地形脱困 → 传送兜底，
#   整轮扫描报废。夜间无人值守用不起这种风险，留档交给"闪光命中时"那一次按需截图。
MAP_SHOT_EVERY = 0           # 秒：飞行途中每隔多久按 M 截一张大地图（0=关闭）
# ---- 扫图记录 ----
SWEEP_REC = True             # 是否启用扫图记录（去重 + 断点续扫）
SWEEP_GRID = 40.0            # m：记录网格边长
SWEEP_LOOKAHEAD = 300.0      # m：评估"前方扫没扫过"的视距
SWEEP_REPICK = 0.55          # 当前方向空白比例低于此值 → 改朝空白最多的方向
SWEEP_REPICK_GAIN = 0.12     # 改向的收益门槛（新方向空白至少高这么多）
SWEEP_LANE_PICK = True       # 换道时二选一，优先往未扫侧
REC_KEY = "xysg"             # 记录文件名标识（--region 会同步覆盖）
# ---- 窗口守护 ----
WIN_GUARD = True             # 是否启用前台/窗口存活校验
WIN_GUARD_GRACE = 30.0       # s：失焦容忍时长（先让位不抢焦点），超时即停
WIN_LOCK = True              # 窗口锁定：锁句柄 + 客户区实时换算，窗口拖动/改分辨率不点偏
WIN_LOCK_CHECK = 0.2         # s：客户区原点漂移检查最短间隔（漂移即重标定并记日志）

# ==================== 配置 ====================
import map_home as _mh


def _pick_ap_base():
    """★ 2026-12-08 老板铁律（REQUIREMENTS 〇I）：地图源码+数据已内置。

    历史上这里是在 ``J:\\GAL`` 下 glob 找 ``APbetterMap-v*`` 安装目录，
    属于"必须装/必须开外部 MAP"的遗留依赖。现在一律返回内置内核根
    ``fly_sweep/mapcore``（bsm 包 + assets + data + maps 全在里面），
    不再探测、不再回退外部目录。函数名保留只为兼容既有引用。
    """
    return _mh.MAP_CORE


AP_BASE = _pick_ap_base()
SEG_MAX_M = 450.0            # s：长转场单段上限（超过就拆中继，段间停 0.4s 静止读一次定位）
GAME_TITLE = "AzurPromilia"

TURN_GAIN = 0.075            # °/px，实测（600px ≈ 45°）
LEG_METERS = 600.0           # 单条航段长度
LANE_METERS = 150.0          # 相邻航段间距
LEGS = 10                    # 总航段数（偶数跑回程才对得上）
ARRIVE_EPS = 12.0
ALIGN_TOL = 10.0
SPEED_HINT = 34.0            # m/s：兜底速度（v21 起真实速度走 self.speed()，按坐骑实测）
STUCK_SPEED = 5.0            # m/s，低于此判定被挡/落地
STUCK_MIN_TRAVEL = 15.0

# ==================== v21 坐骑速度自适应（2026-12-06 老板：不同坐骑速度不一样）====================
# 问题：原脚本把 34m/s 当常量，用于「按 W 多久」「分段采样多长」「判定慢/卡阈值」。
#      换快坐骑 → 同样的 hold 飞得更远（贴边采样会直接撞线）；换慢坐骑 → 推不动、
#      被误判卡住/撞墙。所以速度必须实测，再反算时长，而不是写死秒数。
SPEED_FALLBACK = SPEED_HINT   # 测速失败/过期时的兜底 m/s
SPEED_SAMPLE_S = 0.60         # 秒：测速按 W 的时长
SPEED_SAMPLE_MIN_M = 6.0      # m：测速位移低于此值说明没飞起来，判无效
SPEED_OK_MIN, SPEED_OK_MAX = 8.0, 130.0   # 合理速度区间，超出视为脏数据
SPEED_CAL_TTL = 900.0         # 秒：测速有效期，过期自动重测（换坐骑）
SPEED_CAL_SAFE_M = 120.0      # m：离红线不足此距离不测速（测速本身就要飞一步）
H_TRUE_TRY_M = 10.0           # m：h_true 采样目标位移，按速度换算按键时长
BOUND_SEG_M = 6.0             # m：沿边滑行分段采样步长（按速度换算时长）
ESC_PROBE_M = 48.0            # m：自救后短推 W 的试探位移（原 ESC_PROBE=1.4s @34m/s 折算）
BOUND_RETREAT_M = 60.0        # m：凸角/夹缝朝内陆退出的位移（原 2.0s @34m/s 折算）

# ==================== 边界策略（v15，2026-12-06 老板口径）====================
# 原则：边界只认游戏自带红线（小地图 / M 大地图都能看到的那条红线），
#       **不需要 APbetterMap 坐标、不需要 region outline 佐证**；
#       目标不是"贴边扫满"，而是"人物别在边界空飞"，
#       所以距边界 100m+ 就提前绕行，红线只作近距离确认与兜底。
# v14 及以前的问题：用 outline 否决红线（MM_RED_EDGE / MM_VETO_MAX），
# 而 outline 是探索区域多边形、不是真实可飞边界（量化 9/9 区不合格），
# 结果红线明明贴脸也被判"红点误检"放过，人物一路顶到边界。

# outline 只用于航线规划（build_scan / ray_reach），不参与判界
BOUND_MARGIN = 60.0          # m：航线/落脚点与 outline 保持的安全距离（规划用）
BOUND_STOP = 12.0            # m：红线不可见时的 outline 兜底阈值
# v26：区域扫描"重挂线"口径。偏线 <= SCAN_REJOIN_M 视为在段上；偏线在
# (SCAN_REJOIN_M, SCAN_REJOIN_MAX_M] 之间 → 先垂直靠回规划线再续飞（不再直接跳过）；
# 超过 SCAN_REJOIN_MAX_M 才真跳过（多半是传送兜底把人甩到很远的地方）。
SCAN_REJOIN_M = 120.0        # m
SCAN_REJOIN_MAX_M = 700.0    # m
# v26（2026-12-07 15:18 实测）：advance 只负责"推"，不负责"转"。起步航向与 deg 偏差超过本值时，
#   先原地转正再推进。实测反例：靠回规划线时目标 0°、角色实际朝 225°，整段朝旧航向飞出去，
#   距离照样算"到位"，现场表现是偏线从 327m 涨到 703m 然后整段跳过、越靠越远。
TURN_PRE_ALIGN_DEG = 35.0    # °
BOUND_CHECK = 0.5            # 秒：边界守卫检查周期
REGION_CODE = None           # None=按坐标自动判定；如 "xysg"

# 小地图红线守卫（v15：红线自足）
MM_ENABLE = True             # 是否启用红线守卫
MM_CHECK = 0.6               # 秒：红线检查周期
# ---- F160（2026-12-09 老板「红线判定有时候挺久，次数是次数，最拖的最久」）----
MM_CACHE_SEC = 0.25          # s：mm_probe 结果短缓存时长（同一帧不再被重复整圈扫描）
MM_SLOW_SEC = 0.80           # s：单次红线判定超它就记一条慢日志（直接量化"最拖的那次"）
HD_OFF_RESEC = 20.0          # s：_hd_off（停用 heading 扇区剔除）自愈时间，原 60s 太长

# ---- F160：Shift 加速（老板 2026-12-09「shift 是加速，5 秒左右 CD」）----
SPRINT_ENABLE = True         # 是否启用 Shift 加速
SPRINT_CD = 5.5              # s：自身冷却（游戏 CD≈5s，留 0.5s 余量；CD 内不重按）
SPRINT_HOLD = 0.35           # s：单次按住时长（短促一次，不做常按）
SPRINT_MIN_M = 120.0         # m：只在这条航段计划长度 >= 此值时才用（短航段/绕行不用）

# ---- F160：定位丢失主动恢复（老板 2026-12-09「这东西能改善吗」）----
LOSE_WAIT = 2.0              # s：每次静等时长（原写死 3.0）
LOSE_QUIET_N = 1             # ★F337：前几次只静等（旧 2 次×2s=4s 白等，改 1 次）
LOSE_STIR_AT = 6.0           # ★F337：s（旧 12s）丢定位累计超它立刻扰动，别让匹配器空转到 100s+
LOSE_UI_AT = 30.0            # s：再超 → 切人刷新 UI 强刷
LOSE_ESC_AT = 55.0           # s：再超 → 地形脱困
LOSE_STIR_WALK = 0.25        # s：扰动时短脉冲前进时长
LOSE_STIR_PITCH = 90         # px：扰动时左右各转多少视角
LOSE_STIR_YAW = 240          # ★F337 px：扰动时水平转视角幅度（锁视角只锁垂直，水平可用）
LOSE_STIR_DIRS = ("W", "S", "A", "D")   # ★F337：扰动方向轮换，W 顶墙没位移就换 S/A/D
LOSE_STIR_TRIES = 2          # ★F337：每次扰动最多试几个方向
LOSE_RESET_SEC = 150.0       # s：这么久没再丢定位就当新一轮
MM_SCALE = 0.78                 # m/px：小地图像素换算米（2026-12-06 实机标定；可由 boundary_calib.json 覆盖）
MM_USE_HEADING = True           # 判界时把最近一次朝向传给 Guard：按扇区剔本机箭头 + 内圈收到 12px
BOUND_DETOUR_M = 55.0           # m：距红线小于此值 → 提前绕行（WARN，主动作区；≈小地图可视上限 60m）
BOUND_HARD_M = 15.0             # m：距红线小于此值 → 必须退避（HARD，硬停）
BOUND_APPROACH_DEG = 75.0    # °：航向与"朝边界方向"夹角小于此值才算"朝边界飞"
MM_BACK = 30.0               # m：收手后先退避的距离，避免贴边打转
MM_HIT_CONFIRM = 1           # 连续几帧确认才认（Guard 内部用 CONFIRM_N）

# ★ MAP 红线边界判据（v18 起，v25 换真值）：官方边界 game_boundary.json → 1024 距离场，
#   全域无盲区、无视野限制。
#   小地图只有 ~53m 有效视距且会给假红线（菜单/加载帧），MAP 判据用来"提前绕行"；
#   小地图保留做贴身确认。两者冲突时以 MAP 为准（见 _bound_decide）。
#   v25（2026-12-07 老板口径）：真值从"老板手绘外环"换成 AP v1.7.9 官方边界，
#   红线不可见时（小地图 UNSEEN）的兜底判界也从区块 outline 改成这个距离场。
MAP_ENABLE = True
MAP_WARN_M = 110.0           # m：距 MAP 红线小于此值 → 提前绕行（老板口径"100m+ 就该绕开"）
MAP_HARD_M = 45.0            # m：距 MAP 红线小于此值、或已飞出红线圈 → 必须收手
MAP_FALSE_MM_M = 200.0       # m：小地图报近界但 MAP 距红线仍大于此值 → 判小地图假报，不掐航线
MAP_APPROACH_DEG = 70.0      # °：航向与"朝最近红线方向"夹角小于此值才算朝边界飞（与 BOUND_APPROACH_DEG 同档，宁可多绕）
MAP_WARN_MAX_LOOP = 5        # 次：同一处连续"提前绕行"超过此数就不再掐航线（防原地反复掉头）
MAP_AWAY_MAX = 8             # 次：贴界/环外时"航向朝内陆"最多放行几次离界检查（防原地兜圈）

# ★ v23（2026-12-06 老板口径）："就是要进不了边界，但是你飞行不能停"。
#   旧链路：WARN(提前绕行) → key_up + 本段放弃 + 上层掉头，于是航段只推进 4~40m，
#   现场观感就是"贴着边一直停"。现在 WARN 只负责"不让你进边界"，不再负责"让你停下"：
#   飞行途中把航向改到边界切线（平行边界、离开边界），W 不松、本段不结束，绕完接着飞。
WARN_KEEP_FLY = True         # WARN 时不收手，改道沿切线继续飞
WARN_TURN_MAX = 999          # ★ v24：不再按次数停飞（旧值 3 次就 key_up，落地即"在预警带里不能动"）
WARN_TURN_COOL = 1.2         # 秒：两次空中改道的最小间隔（防止同一处反复掉头原地转圈）
# ★ v24（2026-12-07 老板口径，重要）：红线距离是**预警距离**不是禁飞区。
#   100m→60m 只是"越来越危险"，不是"这个范围内不能动"。所以：
#   ① WARN 带内永不 key_up、永不结束本段，只改航向；
#   ② HARD 也只强制切向离界，不停止推进；
#   ③ 距红线为负且绝对值超过 MAP_OUTFAR_M 时，说明该处红线图没画到（手绘虚数），
#      判据直接作废（降级 UNSEEN），不许拿来判"贴界→传送"，否则落地就站住不动。
MAP_OUTFAR_M = 200.0         # m：负距离超过此值 → 判定红线图不覆盖该处，判据作废
MAP_HARD_TURN_COOL = 1.0     # 秒：HARD 强制切向的最小间隔
BOUND_BLOCK_ALT_DEG = 75.0    # °：某方向被记为"飞不出去"时，偏转这么多继续飞（不再原地空转）
WARN_SLIDE_M = 80.0          # m：上层收到"提前绕行"后沿切线至少再推进的距离（保证不停）
# ★★ F298（2026-12-16 老板 A 方案）：「贴界/撞界时先反向直退几十米，再保留切线绕行」
#   现状问题（fly_sweep_20261216_083414.log 实测）：HARD 只做 ±90° 切线，人贴着红线时
#   切线方向本身也在红线带里，于是"切向 → 还是贴界 → 再切向"，一个角落耗掉几十秒；
#   撞界收手点退避 MM_BACK 之后又是 180° 原地掉头，把已经选好的绕行方向整段作废。
#   现在：贴界先朝内陆（safe_deg）直退到距界 BOUND_BACK_M，退够再交给切线沿边绕行；
#   不给"一直往内陆飞"，也不给"原地掉头"。
BOUND_BACK_ON = True         # 贴界先反向直退（总开关；关掉即回到纯切线行为）
BOUND_BACK_M = 40.0          # m：直退目标——距界比开始直退时再远出这么多就转切线
BOUND_BACK_MAX_S = 4.0       # s：单次直退最长持续时间，超时即转切线（防僵持）
BOUND_BACK_COOL = 6.0        # s：两次直退的最小间隔（防在边界上来回抖）
# ★ F302（2026-12-16 老板「卡在凸点无限绕圈」）：F298 的"沿边滑行成功"判据用错了位移。
#   旧版拿 real（含 turn_to 期间按 W 飞出的飘移）判成功，日志里"推进 0m（合计 82m）"也判
#   ✔ 已离开贴边 → 上层换目标 → 回头又贴同一条边，变成"贴界→假成功→再贴界"的闭环。
#   现在只认 step（本次推进位移）；同一处反复撞界另外记账，走"凸点长退"逃脱。
BOUND_SLIDE_STEP_ONLY = True    # True=沿边滑行只认本次推进 step，不认含转向飘移的合计
# ★ F306（2026-12-16 16:43 真机 fls 扫荡取证）：F302 让 step 当判据后暴露"p1 脏"——
#   沿边-切线1 日志出现「推进 4065m（合计 80m），方向偏离内陆 7° → 已离开贴边处」。
#   4065m 是 AP 暂盲/重锁时 p1 被写成别处坐标，step 拿两个不同域的坐标相减得出的假推进；
#   这一条假推进直接把"滑不动"判成"已脱困"，凸点处继续绕圈。这里给 step 加合理性闸门：
#   本次推进不可能超过「含转向总位移 + 转向飘移上限」，也不可能超过目标位移的若干倍。
BOUND_SLIDE_DRIFT_M = 120.0     # m：转向期间允许的坐标飘移上限（step 超出 real 这么多即判 p1 脏）
BOUND_SLIDE_STEP_CAP = 4.0      # 倍：本次推进不得超过目标位移的 4 倍，否则判 p1 脏
BOUND_PIN_ON = True             # 凸点滞留（同一处反复撞界）长退逃脱总开关
BOUND_PIN_WIN = 240.0           # s：凸点判定时间窗
BOUND_PIN_R = 200.0             # m：撞界落点聚在同一点（半径）内才算滞留
BOUND_PIN_N = 4                 # 次：时间窗内同一处撞界达到这么多次 → 判凸点死循环
BOUND_PIN_M = 250.0             # m：这些落点彼此跨度上限（防止把"沿边正常绕行"当成滞留）
BOUND_PIN_ESCAPE_M = 150.0      # m：凸点逃脱朝内陆长退的位移
BOUND_PIN_MAX = 1               # 凸点长退最多试几次，再不行交回卡死/传送评估
# 旧参数仅保留 CLI 兼容名（v15 不参与判界）
MM_NEAR_PX = 14.0
BOUND_OUT_MAX = 260.0        # m：红线不可见时，跑出 outline 超过此距离才收手

# 高度控制（v3：只抬不降）
# 实测：当前巡航高度不会触发 BOSS，一旦下压就会进 BOSS 圈被锁死在战斗里。
# 因此默认 ALT_HOLD=True：巡航只做轻抬维持高度，绝不主动下降。
ALT_HOLD = True              # True=保持高度（只轻抬）；False=旧策略（周期性压 Ctrl）
ALT_INTERVAL = 7.0           # 秒：高度维持轻抬周期
ALT_LIFT = 0.20              # 秒：单次轻抬时长（只补偿自然下沉，不拉高太多）
ALT_FLOOR_GUARD = 3          # 连续低速若干窗口且自救全部无效 → 判定疑似战斗圈，强爬升后停机
ALT_TRIM_EVERY = 3            # 每抬升 N 次补 1 次轻降：抵消"只抬不降"导致的高度持续上漂
ALT_TRIM = 0.13               # 秒：单次轻降时长

# ---- 死角脱困（解决"卡在地图角落原地抖动、推进 0m"的低效根因）----
DEAD_R = 140.0                # m：死区半径，靠近即绕开
DEAD_STUCK = 2                # 连续 N 段推进不足 DEAD_MIN_DIST 即判定死角
DEAD_MIN_DIST = 45.0          # m：单段推进小于此值视为"没动"
DEAD_ESCAPE = 520.0           # m：判死角后朝地图中心逃逸距离
MAP_CENTER = (4096.0, 4096.0) # 8192×8192 地图中心
DANGER_R = 280.0              # m：BOSS 危险圈半径，接近先拉升再穿（★F262：判据前必须 _cv() 换画布）
DANGER_LIFT = 0.9             # 秒：疑似 BOSS 圈前强抬升时长

# ---- F168（2026-12-09 老板）：金色世界 BOSS 区域绕行 ----
# 实测问题：日志只有"红线绕行"，贴地飞过金色 BOSS（幻域兽类世界 BOSS）直接进战斗。
# 根因：避让数据里从来没有 BOSS 区域表，一个硬编码危险点撑场面，且 BOSS 点表按错区域加载。
# 现在：跑图前载入 marks/boss_<区域>.json（由 boss_zones.py 从内置 POI 生成），
#   金色圈 → 水平切向绕行 + 圈内禁降 + 提前抬升；红色圈 → 只禁降 + 抬升（绕行仍交给红线逻辑）。
GOLD_AVOID = True             # True=航线要切进金色 BOSS 圈时自动改向绕行
GOLD_PAD = 60.0               # m：绕行目标半径 = 金圈半径 + 该余量
GOLD_LIFT_AHEAD = 180.0       # m：距金圈这么近就先抬升并把高度锁到穿圈之后（★F262 前误当画布用）
GOLD_LIFT_SEC = 1.10          # 秒：金圈前强抬升时长
GOLD_LIFT_COOL = 8.0          # 秒：金圈前强抬升的最小间隔（F260 起真正生效）
GOLD_NO_DESC_PAD = 30.0       # ★F388-B（2026-12-23 老板 B 项）：m，120 → 30
#   老板口径：「BOSS 圈就一点点大，不应该出了圈还无法下降」。120m 缓冲把航路大半划成禁降区，
#   是"压降被拦 44 次"的主因之一（33 次发生在巨刺凶鸟附近）。收到 30m（≈圈半径 77m 的 0.39 倍），
#   只保留"贴圈边落地会被拉进战斗"的真实危险带。
# F191-D（老板 D 项，2026-12-09）：红色首领圈也要"绕"，不能只禁降。
# 原口径"红圈绕行交给红线逻辑"是错的——红线是地图边界，跟 BOSS 圈无关，
# 结果就是贴着红圈边直接穿过去、贴地进战斗。现在红圈与金圈同用切线几何，金色优先。
RED_AVOID = True              # True=航线要切进红色首领圈时自动改向绕行
RED_PAD = 40.0                # m：红圈绕行余量（圈半径 200m，余量给小些免得长航段变锯齿）

# ---- F239（2026-12-11 老板）：禁飞区 / 绕飞区域（不可飞地形）----
# 实测问题：新芽山谷(xysg)地图中心是一团蓝色漩涡，这块**不能飞**。
#   2026-12-11 08:22-08:30 一键扫荡从 (4008,4906) 飞进来后，全程
#   「低空受阻 0.0 m/s → 抬升脱障 → 停滞 → 自救 → 再受阻」，卡点
#   (4244,4614)d=539 / (4154,4662)d=569 / (4156,4684)d=591 全挤在中心，40 秒没走出去，
#   最后只能 F10 急停。根因：链路里只有两类区域判据——
#     ① 官方红线距离场（map_bound）：那是**地图边界**；
#     ② BOSS 圈（boss_guard）：那是**进战斗**的区域。
#   没有任何「这块地形本身飞不过去」的概念，于是航段照旧往中心派、扫图格照旧排队，
#   每轮都在中心空转。死区账（dead_<区域>.json）也不管用：它按 140m 单点半径算，
#   一个 700m 的大区域要靠逐点撞出来，且 center_escape 还会主动朝中心逃。
# 现在：marks/nofly_<区域>.json 存禁飞圈（xysg 中心蓝色漩涡，圈心/半径以数据文件为准，
#   2026-12-11 v2 按老板截图重新标定为 (3851,4071) r=585，别在这里写死数字），四道闸：
#   ① 航段要切进圈 → 切向绕飞改向（偏转上限 NOFLY_TURN_MAX，比 BOSS 更狠，且优先于 BOSS 判据）；
#   ② 已在圈内 → 立即抬升并朝最近圈外脱出（**不朝地图中心逃**，中心正是禁飞区）；
#   ③ 圈内禁降（no_descend 加一条）；
#   ④ 扫图选格（fill_sweep.pick_targets / gap_sweep.unswept_cells）圈内格不派单。
NOFLY_ENABLE = True           # True=启用禁飞区绕飞（数据在 marks/nofly_<区域>.json）
NOFLY_PAD = 40.0              # m：绕飞目标半径 = 禁飞半径 + 该余量（F259 起按 m/px 换成画布单位）

# ★ F259（老板 2026-12-13）：米 ⇄ 画布单位换算。
#   nofly_zone.py / boss_guard.py / sweep_log.py 里的坐标与半径全是**画布单位**（0..8192），
#   而上面这些常量是按米写的。旧代码直接把米数值当画布单位加/传，导致：
#     · NOFLY_PAD 40 米 = 实际 10m 安全余量（偏小 4 倍）；
#     · 绕飞提前量 leg 缩水到 1/4，贴脸才拐，只能 100° 硬掰 → 沿圈边界打转；
#     · 日志把 r=585 画布单位印成「585m」，看着像 700m 大圈，实际约 150m。
#   m/px 取 mapcore 内核同一套标定（AP 底图标定，别在这里写第二份数字）。
_M_PER_PX_CACHE = {}


def _m_per_px(region=None):
    """当前区域 m/画布单位（画布边长 8192）。取不到内核标定时退回 xysg 实测值。"""
    k = str(region or REC_KEY or "xysg")
    if k in _M_PER_PX_CACHE:
        return _M_PER_PX_CACHE[k]
    v = 0.256348
    try:
        from mapcore.bsm.render import METERS_PER_PIXEL
        v = float(METERS_PER_PIXEL.get(k) or v)
    except Exception:
        try:
            v = float(_mh.MAP_METERS.get(k) or v)
        except Exception:
            pass
    if not (0.01 < v < 10.0):
        v = 0.256348
    _M_PER_PX_CACHE[k] = v
    return v


M_PER_PX = 0.256348           # 只作默认值/兜底；运行时请用 _m_per_px()（按区域取）


def _cv(m, region=None):
    """★F262（2026-12-13 老板「进到 BOSS 区为什么没判定」）：米 → 画布单位。

    历史缺陷：BOSS 链路上的 GOLD_LIFT_AHEAD(180m) / GOLD_NO_DESC_PAD(120m) /
    DANGER_R(280m) 三个常量注释写的是"米"，但代码直接拿去和 `hypot(画布坐标差) - 画布半径`
    比 —— 等于把米当画布用，判据范围只有设计意图的 m/px ≈ 0.2563 倍：
      · 金圈抬升提前量 180m → 实际只有 180 画布 ≈ 46m
      · 金圈禁降缓冲带 120m → 实际只有 120 画布 ≈ 31m（F388-B 已改为 30m 口径）
      · 红圈危险半径 280m → 实际只有 280 画布 ≈ 72m
    F259 的禁飞区用的是 `_nofly_pad_px()`（正确换算），BOSS 这条链一直是裸数字，
    所以真机上"贴着圈边飞过去"既不判也不禁降、也不打日志。统一从这里换算。
    """
    try:
        return float(m) / _m_per_px(region)
    except Exception:
        return float(m) / M_PER_PX


def _nofly_pad_px(pad_m=None):
    """把"米"的安全余量换成 nofly_zone 需要的画布单位。"""
    try:
        return float(NOFLY_PAD if pad_m is None else pad_m) / _m_per_px()
    except Exception:
        return 0.0
NOFLY_TURN_MAX = 100.0        # °：单段最大偏转（禁飞是硬不可飞，允许比 BOSS 拐得狠）
NOFLY_OUT_M = 260.0           # m：已在圈内时朝圈外脱出的飞行距离
NOFLY_LOG_COOL = 6.0          # 秒：同一禁飞圈同一动作的日志最小间隔（防刷屏）
_NF_LOG_T = {}                # 禁飞区日志节流表：key=动作|圈名 → 上次时刻

# ---- F191-D 影子学习台（BOSS 避障）----
# 铁律：影子只写日志、永不改飞行。这里记录"固定规则实际给的角度"与"候选策略会给的角度"，
# 供后续用样本统计决定要不要转正；开关走 temp/shadow_switch.json 的 boss 键。
BOSS_SHADOW = True            # True=开影子记录（不影响任何飞行决策）
BOSS_SHADOW_SEC = 8.0         # 秒：同一 BOSS 圈的最短记录间隔（避免每段都刷同一圈）
BOSS_SHADOW_PAD_MUL = 2.0     # 影子候选：提前量放大倍数（更早绕，拐角更缓）
_BS_SHADOW_T = {}             # 影子节流表（key=kind|BOSS 名 → 上次记录时刻）

# ---- 传送点分区 / 传送后防落 ----
BOSS_ZONE_R = 300.0           # m：M 地图 BOSS 点半径，区内禁止任何主动下降（免费战斗就是这么触发的）
TP_CLIMB_ROUNDS = 4           # 传送后强爬升轮数（BOSS 点）
TP_CLIMB_ROUNDS_NORMAL = 1    # 传送后强爬升轮数（星脉/简易节点，F324：2 → 1，真机「传送后按空格太多、快到最高点」）
TP_BACK_SEC = 2.0             # 传送后后退秒数，先把人从 BOSS 脚下带开
TP_BACK_SEC_NORMAL = 0.7
NODES_JSON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "marks", "nodes_xysg.json")
EXPLORED_PNG = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "mapcore", "data", "explored", "xysg.png")   # ★ 内置内核内，不读外部 AP 目录
AXIS_PREF = None              # 主轴方位（None=沿用当前朝向；90=南北向长航段，撞边少、效率高）
LOW_INTERVAL = 2.6           # 秒：每隔多久轻压一次 Ctrl（仅 ALT_HOLD=False 生效）
LOW_HOLD = 0.16              # 秒：单次压低时长
LIFT_HOLD = 1.10             # 秒：遇阻抬升单次时长
LIFT_ROUNDS = 3              # 抬升连击次数
LIFT_COOLDOWN = 3.5          # 秒：升空后暂停压低的时长

# 卡住自救
ESC_TRAVEL = 15.0            # m：自救动作后位移达到此值即算脱困
ESC_MAX_TRY = 3              # 同一位置连续自救轮数上限，超过判定卡死

# v16 卡死复核（老板 2026-12-06）：原地多久没动才按 M 看大地图，以及"算在边界"的门槛。
# 20s/3m 是避开正常低速盘旋与贴地减速；45m 与 outline 的 BOUND_STOP 口径一致。
STALL_SEC = 20.0             # 连续停滞秒数
STALL_MOVE = 3.0             # 这段时间内累计位移小于此值才算卡死
BIGMAP_EDGE_M = 35.0         # 按 M 后 AP 距界小于此值 = 在边界（夹在绕行 55m 与硬退避 15m 之间）
STALL_TP_COOL = 90.0         # 两次紧急传送最小间隔：边界传送落点常离界不远，冷却太短会传送-撞界-传送空转
                             # 2026-12-06：180s 太长，一次传送后 3 分钟内再撞界都变成"传送未成功"直接放弃本点，
                             # 现改 90s（一次正常绕行 + 一次自救的时间量级），仍在防空转。
BOUND_RETRY_MAX = 2          # 连续第几次撞界才进入"是不是真卡死"的评估（老板口径：撞界先绕路，只有卡住才传送）
                             # 2026-12-06：原 4 次意味着前 3 次撞界一律交上层换道，而 tp_ring 层一撞界就放弃本点，
                             # 于是 Flyer 的绕行自救根本轮不到；改 2，让第一次换道后立刻走"移动=绕行/原地=自救"判定。
BOUND_RETRY_WINDOW = 120.0   # 撞界计数时效：两次撞界间隔超过此秒数就重新计数，避免长距离扫图累计误判
BOUND_SAME_M = 70.0          # 连续撞界的几个落点彼此相距小于此值 = 原地死磕（才允许考虑传送）；大于此值说明在沿边绕行
BOUND_RESCUE_M = 55.0        # 撞界自救的绕行距离（米），与 BOUND_DETOUR_M 口径一致
BOUND_RESCUE_OK = 25.0       # 自救绕出这么多米就算"离开贴边"，不传送
BOUND_RESCUE_MIN = 8.0       # 只有"确实挪动过"才允许用红线状态判脱困；0~7m 一律算没动
BOUND_ESCAPE_TOTAL_MAX = 30.0  # 秒：撞界自救 4 方向轮询的总时长上限，超时交回上层走传送判定
BOUND_RESCUE_DIR_TOL = 45.0    # °：自救位移方向与"朝红线方向"夹角小于此值 → 判沿边滑行，不算脱困
BOUND_RESCUE_SLIDE_MAX = 40.0  # m：自救单方向最多滑行这么远仍贴边 → 换下一个方向
# ★ v19（2026-12-06 老板口径"不要顶着边界、要绕着走"）：撞界先沿边滑行，别只是收手换目标。
#   旧行为：撞界 → key_up 收手 → 上层换目标 → 回头又朝同一条边界飞（原地反复）。
#   新行为：撞界 → 判朝内陆方向 → 转切线 → 推一段 → 位移够就记"已绕开、继续巡航"。
BOUND_SLIDE_COOL = 8.0         # 秒：两次沿边滑行的最小间隔，防止每次撞界都大动干戈拖慢扫图
BOUND_SLIDE_MIN = 5.0          # m：滑行位移超过此值才算"动起来了"，否则判凸角改走回退
BOUND_SLIDE_M = 25.0           # m：单次沿边滑行的目标距离
BOUND_BLOCK_COOL = 30.0        # 秒：方向封禁的时效。旧版永久封禁 → 出了那个角落也还被挡着
BOUND_TURN_TOL = 12.0          # °：按实测航向转向的容差
BOUND_SLIDE_OFF_MAX = 100.0    # °：滑行实测方向偏离"朝内陆"超过此值＝在朝边界外侧飞，该切线弃用
                               #    （2026-12-06 首次试飞：切线191°实际飞出154°，偏离内陆127°，等于往外顶）
BOUND_BLIND_SLIDE_MAX = 4      # v27：连续第几次"定位暂盲导致滑不动"才允许当卡死处理（此前一律不计撞界）
                               #    2026-12-10 15:38 真机：小地图可见但模板匹配出不了坐标，2 次撞界就顶满计数
                               #    → 传送回同一落点 → 再撞，3 分钟空转。盲区不该被当成"撞死在凸角上"。
TERRAIN_BIG = 2              # 地形脱困爬山大轮数（每轮环视8方向）
TERRAIN_OK_OPEN = 45.0       # 开阔度阈值，超过视为已离开洞内
SLOW_TRIGGER = 3             # 连续低速窗口数，触发地形脱困
LOSE_TRIGGER = 8             # 连续定位丢失次数，触发地形脱困
TP_ESCAPE = True             # 地形/常规自救全无效时，是否用 M 地图传送脱困兜底

# ★ F350-B（2026-12-20 老板「脱困别老往最近那个门钻，往没扫的空洞那边传」）：
#   脱困选门不能只看「离我最近」。12-20 14:34~15:04 那轮 xysg 就是证据：
#   雾叶密林·星脉节点 100% → 传送 → 18 秒后仍判「区域滞留 151s」→ 再脱困 → 又选回同一片；
#   14:50 之后日志已经「未覆盖门 0 个」，候选只剩 BOSS/幻兽点，森彩灵蝶被反复选中。
#   规则：**三闸全过**才启用「空洞优先」，任一不过就维持原来的「最近门」。
#     ① 门覆盖：本图普通传送门辖区全被覆盖（复用 gate_coverage().done，不新造判据）
#     ② 覆盖率高位：整图覆盖率 ≥ ESCAPE_COV_HI（口径 = 助手状态栏那个 valid，红线内−禁飞）
#     ③ 有空洞：F287 的未扫大格还有（_hole_cells 非空）
#   三闸全过 → 用 _hole_nearest_cv() 挑「离未扫空洞最近、且不在当前辖区」的门当 prefer，
#   传进 do_teleport；prefer 失败照旧回退「由近到远」原顺序，budget 不变。
ESCAPE_HOLE = True           # 总开关（环境变量 FLY_ESCAPE_HOLE=0 关）
ESCAPE_COV_HI = 0.70         # 闸②：整图覆盖率高位。老板 2026-12-20 口径：85% 太大，
                             #   目测 70% 就已经开始大量重复（同门反复传送），故下调到 70%。
ESCAPE_LIVE_MAX_AGE = 120.0  # 秒：覆盖率快照 marks/cov_live.json 最长时效，过期则闸②不成立
TP_RETRY = 2                 # 地形脱困连续失败达到该次数后启用传送兜底
ESC_BACK = 1.20              # 秒：后退/S 单次时长
ESC_SIDE = 1.00              # 秒：左右迂回侧移时长
ESC_PROBE = 1.40             # 秒：自救后短推 W 试探时长
CENTER_ESC_OK = 60.0         # m：朝内陆逃逸挪出这么多就算脱困（原来按 120m 判，边界死角里正常绕行也会被判"逃不出"）

# 精灵蛋：飞过去 → T 下落 → F 捡起 → 打标记 → 继续扫图
# ★ v24（2026-12-07 老板口径）：捡蛋不是"暂时放弃"，是干扰飞行就关掉，默认关闭。
#   需要时再用 --egg 显式打开。
EGG_ENABLE = False
EGG_CHECK = 2.5              # 秒：飞行中多久扫一眼有没有蛋
EGG_LOST_MAX = 2             # 连续几次看不见蛋 → 认为已贴到跟前
EGG_NEAR_H = 150             # shell 图标高度 ≥ 此值(px) ≈ 1.7m 内才允许 T 下落（唯一到达判据）
EGG_PX_M = 252.0             # 实测标定：9m 时标记高约 28px（高度×距离≈252）
EGG_NEAR_Y = 0.66            # 蛋标记中心低于画面此比例也算到跟前
EGG_MAX_SEC = 75             # 秒：追一个蛋的时间上限
EGG_SCREEN_PX_DEG = 24.0     # 画面每度约多少像素（1600 宽 ≈ 65° 水平视野）
EGG_DESCEND_HOLD = 0.28      # 秒：T 下落按键时长
EGG_PICK_TIMES = 3           # F 连按次数
EGG_COOLDOWN = 12.0          # 秒：捡完蛋后这段时间不再触发追蛋
EGG_FAR_BURST = 0.12         # 秒：只看到远处"发现蛋"UI 时，每脚推多长（约 4m/脚）
EGG_FAR_MAX_SEC = 120        # 秒：追远处 UI 的时间上限（100m 外也够用）
EGG_ROUNDS = 3               # 捡蛋没成功时，最多再接近几轮
EGG_AIM_DEADBAND = 70        # px：横向偏差超此值只转视角、绝不按 W（防止边转边盲飞）
EGG_W_BUDGET = 5.0           # 秒：单个蛋累计按 W 的时间上限（≈170m），超了就停手

# 小地图蛋标记闭环（左上角小地图，北向上；实测 UI 随视角平移 0.26px/鼠标px）
EGG_UI_PX_PER_MOUSE = 0.23   # 实测：mouse_move 120px → 蛋 UI 屏幕 x 平移约 +31px；+300px → +69px
EGG_UI_CENTER_TOL = 55       # px：UI 距画面中线小于此值才算对准（可前进）
MM_CX, MM_CY, MM_R = 121, 102, 77   # 客户区 1600x900 下小地图圆心与半径
MM_EGG_M_PER_PX = 1.16       # m/px：实测 65m ≈ 56px（小地图蛋标记离圆心像素）
MM_EGG_NEAR_PX = 7.0         # px：蛋标记贴近圆心≈8m，配合 shell 图标判到达
MM_EGG_ARRIVE_PX = 4.0       # px：仅当日志提示"已到跟前"
EGG_FOCUS_CHECK = 8          # 每几个循环校验一次游戏是否为前台窗口
LOG_DIR = os.path.dirname(os.path.abspath(__file__))

# ★ F292（2026-12-16 老板口径）：3D UI 发现 → 半透明虚标；小地图读到标记 → 圈内候选全部合并成实标。
#   老板原话：「有小地图标记就把圈内的标记全部合并进去」「合并半径 100m」
#             「两个相邻精灵并成一个没问题，真人飞过去不管几个都是抓，重点是这地方有没有闪光精灵」
#             「100m 内才看得到闪光 UI，看到后跑到 150m 也还看得到，所以超出精确标记 100m 的按半透明标」
MM_FLASH_MERGE_M = 100.0     # m：小地图确认时的合并半径（与 embed_map.MERGE_RADIUS_M 同口径）
MM_FLASH_AUTO = [os.environ.get("FLY_MM_FLASH", "1") not in ("0", "false", "False", "off")]
MM_FLASH_EVERY = 1.5         # s：读小地图的最小间隔（避免每帧抓图抢定位节流）
MM_FLASH_DIR = os.path.join(LOG_DIR, "marks", "mm_flash")
MM_FLASH_AREA = (60, 1600)   # px²：小地图蓝环候选面积范围（比蛋标记宽；标记形态待真机标定）
MM_FLASH_SAVE = True         # 读到就存 ROI 证据，供后续标定判据
# ★ F386（2026-12-23 老板口径）：小地图闪光 UI 会误报，登记前必须过两道门禁：
#   ① 同帧大地图（3D 视口）也必须看到闪光 UI —— 只有小地图有紫块、3D 没有的，一律判误报；
#   ② 距离数值不得大于 65m —— 小地图换算上限 53.7m 天然满足，OCR 能读到时以 OCR 值为准；
#      数值读不稳（老板口径「如果数值确认困难，就算了」）时不否决，只靠门禁①兜底。
MM_FLASH_NEED_3D = os.environ.get("FLY_MM_FLASH_3D", "1") not in ("0", "false", "False", "off")
MM_FLASH_MAX_M = 65.0        # m：小地图闪光登记的距离上限（老板门槛）
# ★ F387 口径（老板 2026-12-23）：「在 1~65m 内，小地图位置可信」。
#   1~65m → 小地图复刻为实标（v=1/src=mm）；>65m → 不落实标，保持大地图链的虚标，
#   因为 >60m 后小地图闪光图标会卡在边角，拉远到 100/120m 也是同一个边角，位置会歪。
#   65m 只用于判「超没超」，不要求 OCR 读准 —— 见 digit_ocr.read_distance_far()。
MM_FLASH_OCR_GATE = os.environ.get("FLY_MM_FLASH_OCR", "1") not in ("0", "false", "False", "off")
MM_FLASH_3D_PAD = 4          # px：拿 detect 命中框读距离数字时左右外扩
# ★ F383（2026-12-23 老板口径）：小地图上的真实闪光标记＝紫色蝴蝶结，不是蓝色光环。
#   F339 已实证：H 134~144 / S 80~90 / V 200~250 / 面积仅 10~18px²（1600x900 帧）。
#   旧判据找「蓝色圆环 + 面积 60~1600」与真身完全错位，导致 sparkle_live.jsonl 里
#   v=1 恒为 0、src=mm 恒为 0 —— F292 的「小地图确认 → 实标」链路从未跑过。
#   老板口径原话：「距离小于 60m 就会在左上角小地图上显示，小地图上就是精确的真实标记
#   位置，小地图上有真实的闪光标记，就必然同步登记到 UI 助手的地图上，这样无需计算位置，
#   复刻就可以了。」→ 换算只用「玩家当帧世界坐标 + 小地图像素刻度」，不再依赖 OCR 距离。
#
# ★ F385（2026-12-23 老板口径 + 真机实测）：判据放宽 + 米刻度重标定 + 金色闪光加分。
#   老板口径原话：「所以「60m 内复刻」现在卡在最后一步：小地图上每种目标（闪光/奇波/蛋/宝箱）
#   图标都不一样，得分别建判据 —— 看我发给你的截图，这是你截的，小地图上也是这个图标的
#   缩小版本，只是会发金色闪光，你以前采集过、认定过。」
#   → 结论修正：小地图上是「同一个闪光 UI 图标的缩小版」，不按目标种类分别建判据，
#     一套判据通吃（F374 已证明闪光/奇波同源）。
#   真机实测（2026-12-23 14:24~14:25，1600x900 客户区，玩家在新芽山谷）：
#     小地图紫标记真身 H125~142 / S41~72 / V194~248，面积 45~85px²，bbox 11~12 × 13~14。
#     F383 的 (128,60,170) 三重卡死：H 下限 128 高于实测 125、S 下限 60 高于实测低端 41、
#     mask 只剩核心 14px² → 6 帧里漏 1 帧，且抓到的形态信息全丢（面积 14 而非 73）。
#   → 放宽为 H114~160 / S>=35 / V>=180，面积 4~400px²，bbox<=26px，长宽比<=3。
MM_SPARKLE_HSV_LO = (114, 35, 180)    # 紫标记下限（实测 H125~142/S41~72/V194~248 外扩）
MM_SPARKLE_HSV_HI = (160, 255, 255)   # 紫标记上限
MM_SPARKLE_AREA = (4, 400)            # px²：真机实测 45~85，外扩留余量，按帧宽平方缩放后套用
MM_SPARKLE_MIN_GAP_PX = 3.0           # 离圆心至少这么多 px（排除圆心处玩家自身标记）
MM_SPARKLE_NEAR_M = 60.0              # m：老板口径「小于 60m 才会出现在小地图上」，仅记账用
# ★ F385：小地图米刻度**实测定量**（老板口径「60m 内」的定量版）
#   同帧配对实测（闪光 UI 白字距离 vs 小地图紫标记离圆心像素，2026-12-23）：
#     第一批 (22m,31.07px)(21m,30.64px)(23m,32.82px)(25m,35.74px)(26m,38.70px)
#     第二批 11 组 (26,36.6)(24,35.0)(19,26.6)(22,31.7)(27,39.0)(26,38.3)
#               (25,34.7)(22,31.1)(21,30.5)(25,35.6)(22,30.7)
#   → 合并 16 点：**0.698 m/px**（单点范围 0.672~0.720，max 偏差 3%，线性极稳）。
#   交叉校验：R=77px × 0.698 = 53.7m，与老板口径「60m 内才上小地图」自洽。
#   旧 MM_EGG_M_PER_PX=1.16 会把 R 边缘算成 89m（与 60m 口径矛盾），把 23m 算成 38.5m（+67%），
#   复刻点必然系统性偏外 —— 这是「换算和落图没问题」之外的隐藏误差，F385 一并纠正。
#   蛋标记与闪光标记共用同一张小地图 → 同一刻度，故蛋链路换算也改用本常量。
MM_SPARKLE_M_PER_PX = 0.698   # m/px：小地图离圆心像素 → 世界米（16 点实测）
# ★ F385：金色闪光加分（老板口径「会发金色闪光」；实测紫标记下沿紧邻金点）
MM_SPARKLE_GOLD_HSV_LO = (13, 95, 150)    # 金色下限
MM_SPARKLE_GOLD_HSV_HI = (42, 255, 255)   # 金色上限
MM_SPARKLE_GOLD_NEAR_PX = 3.5             # 金点离紫块外接框 <= 该值 → gold=1（提升置信度，非必需）
VK = dict(W=0x57, A=0x41, S=0x53, D=0x44, SPACE=0x20, T=0x54, F=0x46,
          CTRL=0x11, LSHIFT=0xA0, ESC=0x1B, F9=0x78, F10=0x79,
          K1=0x31, K2=0x32, K3=0x33)          # K1/K2/K3 = 主键盘 1/2/3（切人刷新 UI）

u32 = ctypes.windll.user32
u32.SetProcessDPIAware()

# ==================== SendInput ====================
KEYEVENTF_SCANCODE, KEYEVENTF_RELEASE = 0x0008, 0x0002
MOUSEEVENTF_MOVE = 0x0001
ULONG_PTR = ctypes.c_ulonglong if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_ulong


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _U(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _U)]


# 让位开关：用户在用电脑（游戏不在前台）时置 True，所有输入直接丢弃，绝不干扰前台窗口
PAUSED = [False]

# ---- 输入前门禁（第二层：窗口锁定层的输入侧）----
# 全工程所有键鼠注入都走 _send()，所以门禁只插这一处即可覆盖全部调用点。
# 优先级：PAUSED（用户在用电脑）> 门禁。PAUSED 为真时 _send 直接丢弃，绝不去抢别人的窗口。
# 门禁流程：
#   1) 轻量快检：前台就是锁定窗口 → 放行（纯读，微秒级，无副作用）
#   2) 真失焦 → 交 wguard.require_foreground()：确认期 → 置前 → 打断熔断
#   3) wguard 不可用 / 没句柄 → 降级放行，只记一行日志，不阻断主流程
INPUT_GUARD = True            # True=输入前强制确认前台；False=退回旧行为（只靠 SendInput 自身拒绝）
INPUT_GUARD_LOG_EVERY = 30.0  # 秒：门禁失败日志的最小间隔，避免刷屏

_WG = {"coord": None, "hwnd": 0, "dead": False, "t_log": 0.0, "hook": False}


# ---- v52/F187 门禁让位：老板切到 Marvis 看进度 → 暂停注入、不判失败 ----
# 根因（2026-12-09 13:22 实测）：Marvis 抢前台 → wguard 把它当"置前被打断"→ 30 秒三次 → 一条龙停止。
# 老板口径：他切窗口是为了看任务完成没有，属正常操作，不能中止任务、也不该被抢回来。
# 做法：wguard 检测到前台是看护进程 → 松键 + 暂停注入 + 原地等；这里只负责两件事：
#   ① start：松键、PAUSED 置真（后续输入全丢弃）；② end：复位并【重锚时间判定】。
# 重锚是必须的：老板看 3 分钟回来，若照旧算，第一帧就是「原地停滞 180s（位移 0m）」→ 立刻紧急传送。
_RESUME_SEQ = [0]
_SEQ_SEEN = {"stall": 0, "dt": 0}
_WAIT_LOG = {"t": 0.0}


def _on_gate_pause(event, info):
    """wguard 等待口径回调：event="start" 开始让位；"end" 恢复。"""
    try:
        info = info or {}
        if event == "start":
            _on_pause()                       # 松键 + 停止注入（让位，不抢前台）
            log("   ⏸ 门禁让位：%s 在前台（老板看进度）→ 暂停注入，任务挂起等游戏回前台，不判失败"
                % (info.get("name") or "看护进程"))
        elif event == "end":
            secs = float(info.get("seconds") or 0.0)
            _RESUME_SEQ[0] += 1               # 让卡死/低速判定知道"中间空窗过"，把锚点重来
            _on_resume()
            log("   ▶ 门禁恢复：让位 %.1fs 结束（累计 %.0fs）→ 重锚时间判定，继续飞行"
                % (secs, float(info.get("total") or 0.0)))
    except Exception:
        pass


def gate_wait_state():
    """当前门禁等待状态（供日志/自检显示）。"""
    if wguard is None:
        return "wguard 不可用"
    try:
        return wguard.pause_state()
    except Exception:
        return "未知"


def _wg_coord():
    """惰性初始化 wguard 协调器；不可用返回 None（此时门禁降级为放行）。"""
    if wguard is None or _WG["dead"]:
        return None
    if _WG["coord"] is not None:
        return _WG["coord"]
    hwnd = 0
    wl = _wl()
    if wl is not None:
        hwnd = int(getattr(wl, "hwnd", 0) or 0)
    if not hwnd:
        hwnd = find_hwnd() or 0
    if not hwnd:
        _WG["dead"] = True
        log("   [门禁] 未找到游戏窗口，输入门禁降级为放行")
        return None
    try:
        _WG["coord"] = wguard.install(hwnd, log=log)
        _WG["hwnd"] = hwnd
        # v52/F187：把"让位等待"回调挂到 wguard（看护进程在前台时只等、不抢、不判失败）
        try:
            wguard.set_pause_hook(_on_gate_pause)
            _WG["hook"] = True
        except Exception:
            pass
        log("   [门禁] 已接管输入前确认：%s" % wguard.describe())
        if _WG["hook"]:
            log("   [门禁] 让位口径已启用：前台是看护进程(%s)时暂停注入等待，不判失败（上限 %s）"
                % ("/".join(getattr(wguard, "DEFAULT_WAIT_PROCS", ("marvis",))),
                   "不限时" if not getattr(wguard, "DEFAULT_WAIT_MAX", 0) else "%.0fs" % wguard.DEFAULT_WAIT_MAX))
        return _WG["coord"]
    except Exception as e:
        _WG["dead"] = True
        log("   [门禁] 初始化失败(%s)，输入门禁降级为放行" % e)
        return None


def _guard_input():
    """输入前门禁：确认游戏在前台，真失焦则抢回；抢不回抛 RuntimeError。"""
    if not INPUT_GUARD:
        return True
    coord = _wg_coord()
    if coord is None:
        return True
    try:
        if coord.focus.is_target_foreground:
            return True
    except Exception:
        pass
    try:
        wguard.require_foreground()
        return True
    except Exception as e:
        now = time.time()
        if now - _WG["t_log"] >= INPUT_GUARD_LOG_EVERY:
            _WG["t_log"] = now
            log("   [门禁] 输入前前台确认失败：%s" % e)
        raise RuntimeError("输入前门禁失败：游戏不在前台且无法置前（%s）" % e)


def input_guard_state():
    """门禁自检用：返回当前门禁状态摘要。"""
    if not INPUT_GUARD:
        return "关闭（INPUT_GUARD=False）"
    coord = _wg_coord()
    if coord is None:
        return "降级（wgrab/wguard 或窗口句柄不可用）"
    return "生效 | hwnd=0x%X | %s | 让位等待 %s" % (_WG["hwnd"], wguard.describe(), gate_wait_state())


def _send(*items):
    if PAUSED[0]:
        return
    # ★ F356→F357（2026-12-21 老板「原来能用，现在一键扫荡不可用」）：
    #   F356 曾在这里直接 raise，把"权限不确定"升级成"一按就停"——实测老板机器上
    #   助手/游戏同为 Medium 时 audit 也会给出 ok=False（UIPI 判定偏严），
    #   于是 12-20 还能用的路径被自己的护栏拦死。F357 降级为**警告不阻断**：
    #   按键照发（SendInput 本来就会把真实结果反映到速度上），只在首次提醒一次，
    #   不静默、也不抢先替老板做"不许飞"的决定。
    if _RIGHTS["checked"] and not _RIGHTS["ok"] and not _RIGHTS["warned"]:
        _RIGHTS["warned"] = True
        try:
            log("   ⚠ 输入权限自检：%s（F357 警告不阻断，继续发送按键；"
                "若游戏全程 0.0 m/s，请点「以管理员重启」）" % (_RIGHTS["desc"] or "级别不足"))
        except Exception:                                  # noqa: BLE001
            pass
    _guard_input()
    arr = (INPUT * len(items))(*items)
    n = u32.SendInput(len(items), arr, ctypes.sizeof(INPUT))
    if n != len(items):
        raise RuntimeError("SendInput 被拒绝：游戏可能不在前台，或需要管理员权限")


_held = set()


def key_down(vk):
    s = u32.MapVirtualKeyW(vk, 0)
    it = INPUT(type=1); it.ki = KEYBDINPUT(0, s, KEYEVENTF_SCANCODE, 0, 0)
    _send(it); _held.add(vk)
    if vk == VK["W"]:
        _w_dirty[0] = True


def key_up(vk):
    s = u32.MapVirtualKeyW(vk, 0)
    it = INPUT(type=1); it.ki = KEYBDINPUT(0, s, KEYEVENTF_SCANCODE | KEYEVENTF_RELEASE, 0, 0)
    _send(it); _held.discard(vk)


def tap(vk, hold=0.05):
    key_down(vk); time.sleep(hold); key_up(vk)


_w_dirty = [False]


def release_all():
    for vk in list(_held):
        try:
            key_up(vk)
        except Exception:
            pass
    _held.clear()
    # 游戏对单次 keyup 偶发不生效（W 会持续前进），补一次完整 down+up 清理
    if _w_dirty[0]:
        try:
            s = u32.MapVirtualKeyW(VK["W"], 0)
            for flags in (KEYEVENTF_SCANCODE, KEYEVENTF_SCANCODE | KEYEVENTF_RELEASE):
                it = INPUT(type=1)
                it.ki = KEYBDINPUT(0, s, flags, 0, 0)
                _send(it)
                time.sleep(0.03)
        except Exception:
            pass
        _w_dirty[0] = False


# ==================== F356：输入可达性自检（UIPI 静默丢弃护栏）====================
# 2026-12-21 老板：「一键扫荡无法开始 / 点开始起不来 / 起来即失败」。
# 复现定位报告（fly_sweep/output/UI无法运行_复现定位_20261221_v2.md）实测定性：
#   助手与 FlySweep 以 Medium 完整性级别跑，游戏 AzurPromilia 由 PCLauncher 以 High 跑，
#   Windows UIPI 会把 Medium→High 的 SendInput 按键**静默丢弃** —— SendInput 照样返回
#   "成功条数正常"，游戏里却 45 秒速度恒 0.0 m/s，日志一条报错都没有。
# 旧代码只在 SendInput 返回值不足时抛错，这条"静默丢弃"路径完全没兜住：
# 现场就成了"点了开始、进程起来了、画面不动、也不知道为什么"。
_RIGHTS = {"checked": False, "ok": True, "desc": "未自检", "target": None, "hwnd": 0,
           "warned": False}


def audit_input_rights(hwnd=None, stage="", hard=False):
    """起飞前只读比对"助手 vs 游戏"的完整性级别。

    返回 True=键能送进去 / False=被 UIPI 拦。
    hard 参数保留只为兼容旧调用点：**F357 起一律警告不阻断**，绝不 raise。
    老板 2026-12-21 口径：12-20 那版能一键扫荡，护栏不能替人决定"不许飞"。
    取证全部只读（不注入、不发键、不抢焦点），见 input_rights.py。
    """
    if input_rights is None:
        return True
    try:
        if hwnd is None:
            try:
                hwnd = find_hwnd()
            except Exception:                              # noqa: BLE001
                hwnd = None
        d = input_rights.audit(hwnd)
        _RIGHTS.update({"checked": bool(d.get("checked")), "ok": bool(d.get("ok")),
                        "desc": input_rights.describe(d), "target": d.get("target"),
                        "hwnd": d.get("hwnd") or 0})
        try:
            log("   %s%s" % ((stage + "：") if stage else "", _RIGHTS["desc"]))
        except Exception:                                  # noqa: BLE001
            pass
        if not d.get("ok"):
            try:
                log("   ⚠ 输入权限自检未通过：%s" % (d.get("reason") or "权限不足"))
                log("      → F357 口径：**警告不阻断**，本轮照常起飞（12-20 可用路径）。")
                log("      → 若真被 UIPI 拦（游戏由 PCLauncher 以 High 拉起），现场表现是"
                    "全程 0.0 m/s；那时点「以管理员重启」即可，不用改代码。")
            except Exception:                              # noqa: BLE001
                pass
            # F357：hard 不再 raise —— 这是恢复"一键扫荡可用"的关键点。
        return bool(d.get("ok"))
    except RuntimeError:
        raise
    except Exception as e:                                 # noqa: BLE001
        try:
            log("   [输入权限] 自检异常（按不拦处理）：%r" % (e,))
        except Exception:                                  # noqa: BLE001
            pass
        return True


# ---- 门禁中止判定：前台/输入类阻断属于可预期的外部事件，按"一条龙停止"处理而不是崩溃 ----
# ★ F357（2026-12-21）：把 "输入权限" 从这里**移除**。F356 曾把输入权限当"一条龙停止"，
#   结果自检一报级别不足，主链就按"可预期停止"收尾，现场看到的就是"点了开始、立刻停"。
#   现在输入权限只警告、不抛异常，无需再被认成停止信号。
_GATE_MARKS = ("门禁", "前台", "置前", "一条龙已停止", "占用游戏输入")


def is_gate_abort(e):
    """True 表示该异常应视为"停止"（记日志 + 释放按键 + 正常退出），False 表示真 bug 应继续抛。"""
    if isinstance(e, KeyboardInterrupt):
        return True
    if isinstance(e, LockLost):
        # 窗口锁定失效（未锁 / 窗口没了 / 客户区读不到 / 一直在动）：可预期的外部事件，
        # 按"一条龙停止"处理 —— 绝不允许带着失效的锁定继续点。
        return True
    if type(e).__name__ in ("ForegroundLostException", "InputUnavailableException",
                            "ObservationInvalidatedException"):
        return True
    msg = str(e)
    return any(k in msg for k in _GATE_MARKS)


def safe_release():
    """两条输入层的按键全部释放：本模块 SendInput 层 + wguard 层，任一层失败不影响另一层。"""
    try:
        release_all()
    except Exception:
        pass
    try:
        if wguard is not None:
            wguard.release_all()
    except Exception:
        pass


# ==================== v10：切人刷新 UI ====================
_ui_next = [0.0]
_ui_last_tap = [0.0]  # F289b：上一次真正按下 1/2/3 的时刻（跨轮也保证间隔 ≥ UI_REFRESH_CD）
_ui_log_n = [0]      # F289：常规轮次日志降噪计数


def refresh_ui(why="定期", cycles=None, force=False, keep_w=None, guard=None):
    """按 1→2→3 来回切人，强制游戏重绘 UI（游戏存在 UI 不刷新的 bug）。

    v13（用户要求）：**飞行中也按**。切人只换角色、不改位置，W 与 1/2/3 不冲突，
    所以默认不再 release_all()：W 一直按住，数字键按下/抬起不会打断推进。
    只有在需要"停稳再切"的场景（如传送后无定位、卡死重试）才传 keep_w=False。

    F289b（2026-12-15 老板）两条口径修正：
    ① 「每次 123 切人游戏有内置 CD，体感 1 秒左右，数值更小可能按了无效」→ 所有切人间隔
       （含轮内、含跨轮、含 force）一律 ≥ UI_REFRESH_CD，否则按了不切人、日志虚标。
    ② 「切人和飞行 W,S,A,D 是没冲突的，可以共同按下去」→ 确认成立：本函数只对数字键做
       down/up，从不触碰 W/A/S/D，W 的按住状态在切人全程保持不变（这一点 v13 就是这样，
       代码里不存在「方向与切人互斥」的逻辑）。

    guard：唯一作用是「已经贴到边界/飞出范围就提前收手」，把控制权尽快交回 advance 的
    边界守卫；它不是冲突判定，也不会因为切人而松掉方向键——两者本来就是并行按住的。
    返回 True 表示本次真的刷了（被节流或关闭则 False）。
    """
    if not UI_REFRESH:
        return False
    if not force and time.time() < _ui_next[0]:
        return False
    n = int(cycles or UI_REFRESH_CYCLES)
    keys = [VK[k] for k in UI_REFRESH_KEYS if k in VK]
    if not keys:
        return False
    if keep_w is None:
        keep_w = UI_REFRESH_KEEP_W
    w_held = VK["W"] in _held
    if not keep_w:
        try:
            release_all()
        except Exception:
            pass
        time.sleep(0.15)          # 停稳再切，切人键更容易被游戏接住
    else:
        # 飞行中切人：保持 W 按住；若 W 本来就松着（例如停下状态）也不要额外按下，
        # 由调用方自己决定是否续按，避免这里凭空让角色前冲。
        w_held = w_held and (VK["W"] in _held)
    t0 = time.time()
    broke = None
    # F289：只有「定期刷新」走随机长节奏；force 力刷（定位丢失/受阻/传送脱困）是救火路径，
    #       仍用 0.45s 紧凑间隔，避免把脱困时间拖长。
    _jit = bool(UI_REFRESH_JITTER) and (not force)
    _gaps = []
    # F289：本轮周期（秒）。锚点是「本轮第一下按键的时刻 t0」，不是「轮末」——
    #   否则实际节奏会变成 轮内耗时 + 整周期，实测 3 次/7.7s，直接违背「每 4 秒 3 次」。
    _period = (UI_REFRESH_PERIOD * random.uniform(1.0 - UI_REFRESH_PERIOD_JIT,
                                                  1.0 + UI_REFRESH_PERIOD_JIT)
               if _jit else UI_REFRESH_EVERY)

    def _wait(sec):
        """F289：把一次等待拆成 0.2s 小步 sleep，期间按 UI_REFRESH_GUARD_EVERY 回查 guard。

        F289b：这里只是「等待也要能被中断」，不是「防方向键冲突」——W/A/S/D 与 1/2/3
        是并行按住的，等待期间不存在按键矛盾。回查 guard 的唯一用途是贴界时提前收手。
        步进粒度保持 0.2s 是为了遇到异常/暂停能及时退出，guard 调用降到 0.6s 一次，
        避免一轮 13 次 read_pos 白耗定位线程。
        """
        _end = time.time() + sec
        _next_guard = time.time() + UI_REFRESH_GUARD_EVERY
        while True:
            _now = time.time()
            _left = _end - _now
            if _left <= 0:
                return False
            time.sleep(min(UI_REFRESH_STEP, _left))
            if guard is not None and time.time() >= _next_guard:
                _next_guard = time.time() + UI_REFRESH_GUARD_EVERY
                try:
                    if guard():
                        return True
                except Exception:
                    pass

    try:
        for i in range(n):
            # F289b：按 CD 兜底——距上一次按 1/2/3 不足 CD 就补足，保证这一下真的会切人
            _cd_left = (_ui_last_tap[0] + UI_REFRESH_CD) - time.time()
            if _cd_left > 0:
                time.sleep(_cd_left)
            # 数字键单键 tap，无 release_all，所以 W/A/S/D 的按住状态不受影响（可并行按住）
            tap(keys[i % len(keys)], hold=UI_REFRESH_HOLD)
            _ui_last_tap[0] = time.time()
            # 切人期间 W 仍按着、且与 1/2/3 不冲突；只是画面正被 UI 重绘（角色立绘/血条全换），
            # 视觉判据此刻不具判别力，喂进去只会把真实遮挡计时反复清零，故此处不喂帧。
            if _jit:
                # 轮内最后一下之后不再干等，剩下的时间统一在轮末补齐到周期
                if i < n - 1:
                    gap = max(UI_REFRESH_CD,
                              random.uniform(UI_REFRESH_PAUSE_MIN, UI_REFRESH_PAUSE_MAX))
                    _gaps.append(gap)
                    if _wait(gap):
                        broke = i + 1
                        break
            else:
                time.sleep(max(UI_REFRESH_CD, UI_REFRESH_PAUSE))
                if guard is not None and i < n - 1:
                    try:
                        if guard():
                            broke = i + 1
                            break
                    except Exception:
                        pass
        if broke is None:
            if _jit:
                # 补齐到本轮周期：这就是「每 4 秒（±25%）一轮 3 次」的节拍来源
                _left = (t0 + _period) - time.time()
                if _left > 0:
                    _wait(_left)
            elif UI_REFRESH_SETTLE > 0:
                time.sleep(UI_REFRESH_SETTLE)
    except Exception as e:
        log("   ⚠ 切人刷新 UI 失败：%s" % e)
    finally:
        # 兜底：切人过程中如果 W 掉了（游戏吞键/异常），续按回去
        if keep_w and w_held and VK["W"] not in _held:
            try:
                key_down(VK["W"])
            except Exception:
                pass
    # F289b：下一轮起点同时受两条约束——① 按 4s 周期节拍；② 距最后一次按键 ≥ UI_REFRESH_CD。
    #   只写 t0+period 会出现「周期抖到 3.0s 时，上一轮末下与下一轮首下只差 0.3s」→ 首下被
    #   游戏 CD 吞掉，等于白按一次。取 max 后周期最坏被拉到 ~3.5s，仍远快于旧的 20s。
    _ui_next[0] = max(t0 + _period, _ui_last_tap[0] + UI_REFRESH_CD)
    # F289：一轮 4s，若每轮都打日志会从「20s 一条」变成「4s 一条」把日志刷爆。
    #       常规轮次每 UI_REFRESH_LOG_N 轮打一条；力刷、贴界提前收手、异常始终打。
    _ui_log_n[0] += 1
    if force or broke or (_ui_log_n[0] % max(1, int(UI_REFRESH_LOG_N)) == 0):
        log("   ⟳ 切人刷新 UI（%s：%s 共%d次，间隔 %s，合计 %.1fs，下轮 %.1fs 后）%s%s"
            % (why, "→".join(UI_REFRESH_KEYS[:len(keys)]), n,
               ("%.2f~%.2fs 随机·CD%.2f" % (min(_gaps), max(_gaps), UI_REFRESH_CD))
               if _gaps else "—",
               time.time() - t0, max(0.0, _ui_next[0] - time.time()),
               "·W/A/S/D照常按住(与切人并行)" if keep_w else "·停稳后切",
               "·已贴边界提前收手(%d次)" % broke if broke else ""))
    return True



def _on_pause():
    """用户占用电脑：立刻释放按键并丢弃后续所有输入（让位，不抢焦点、不干扰对话）"""
    PAUSED[0] = True
    try:
        release_all()
    except Exception:
        pass


def _on_resume():
    PAUSED[0] = False


def mouse_move(dx, dy=0):
    """相对移动鼠标（同时支持俯仰）：dx>0 视角右转；dy<0 抬头（抬升）、dy>0 低头（下压）。"""
    dx, dy = int(round(dx)), int(round(dy))
    while dx or dy:
        sx = max(-240, min(240, dx))
        sy = max(-240, min(240, dy))
        it = INPUT(type=0); it.mi = MOUSEINPUT(sx, sy, 0, MOUSEEVENTF_MOVE, 0, 0)
        _send(it); dx -= sx; dy -= sy
        if dx or dy:
            time.sleep(0.010)


MOUSE_PITCH = True           # 是否允许用鼠标俯仰辅助控高（用户实测：鼠标上下也能改飞行高度）
# ★ F196（老板 2026-12-09 22:0x：「拦下俯仰 -55px 改为 0，这样不会下降，这次大量贴地面」）
#   口径变更：PITCH_PX 归零 = 所有「抬头/低头配合」调用点（_hold_mid 的 ±0.7、danger_lift、_lift_push、
#   转场前爬升、开局爬升）全部变成 pitch(0) 空操作，垂直视角一个像素都不挪。
#   保留：PITCH_DOWN_PX（天空救急 90px）—— 镜头被甩朝天时仍需单发拉回，否则 W 变成「向上飞」，
#   正是 F167 首测 42 次校正全败、每段只推 20~40m 就超时的失败模式。
PITCH_PX = 0                 # 像素：俯仰配合位移（F196 起归零＝不配合任何俯仰，高度只走 SPACE/CTRL）

# --- F167 锁视角（老板 2026-12-09 口径：别做麻烦的闭环，直接锁住）---
# 首测（04:06~04:12）实测：转场前爬升先抬头（pitch(-PITCH_PX)），镜头长期朝天 93~99%，
# 这时按 W 变成"向上飞"而不是"向前飞"，每段只推 20~40m 就被判超时，连续两段不足即 520m 逃逸。
# 老板口径：传送后游戏会把摄像机强制摆正到正前方，**就在这一刻把视角锁住**——
# 之后不再做任何垂直俯仰（不抬头、不低头、不做闭环校正），视角恒定水平，
# W 就永远是"平飞向前"，高度只由 SPACE/CTRL 控制。
# 唯一保留的动作是"天空救急"：镜头被外力（地形/过场/误触）甩到朝天时，单发一次大低头拉回来。
VIEW_LOCK = True             # True=锁视角：pitch() 除救急外一律拦截，垂直视角全程不动
PITCH_DOWN_PX = 90           # 像素：天空救急单次低头幅度（单发，不做连续闭环）
PITCH_LV_SKY = 0.88          # 天空占比≥此值判定"镜头被甩朝天"，触发救急低头
VIEW_LOCK_COOL = 6.0         # 秒：两次天空救急的最小间隔

# ============ F253（老板 2026-12-12）：任务前置传送归位 ============
# 老板口径：每次开始飞行 / 一键扫荡 / 扫图任务之前，都要先传送一次修正视角；
#   可用固定传送点，也可用最近传送点；进阶 = 传送到「未完成扫描区域」的传送点。
#
# 为什么必须在任务开始前：F167 锁视角的前提是「传送落地那一刻游戏把摄像机强制摆正」，
#   而 view_lock_rearm() 只重置计数、**不修视角**。开扫时视角若已经歪了，
#   锁视角等于把坏基准锁死。实测 2026-12-12 19:33 那轮就是：
#   开扫后天空占比 94~95% → 天空救急单发低头 90px 打不回 → 一路朝天飞
#   → 低速 2.1m/s @192m 停滞 → 贴地卡区域。
PRE_TP_ON = True             # True=任务开始前先传送一次（--no-pre-tp 可关）
PRE_TP_MODE = "unswept"         # nearest=最近传送点 / fixed=固定点 / unswept=未完成扫描区域传送点
                                # ★ F290-C（2026-12-15 老板「人只是在已扫地区绕圈」）：
                                #   默认值从 nearest 改成 unswept —— 一键扫荡（UI 不带
                                #   --pre-tp-mode）每次开扫都先回"最近的门"，人还没起飞就先
                                #   站回已经扫干净的老家，等于每轮白绕一次。unswept 口径下
                                #   _pick_unswept_gate() 会挑「离未扫空洞最近的门」（F290 内
                                #   接 F287 空洞距离），拿不到黄层/轨迹则自动退回最近门。
PRE_TP_FIXED = ""            # MODE=fixed 时的传送点名（空=退回账本里「最后站的那个门」）
PRE_TP_TRIES = 2             # 最多试几个门（与失锁兜底同口径：点中传送按钮即算传成功）
# ★F431（2026-12-24 老板「开头传送两次失败可以忍受。如果一直传送失败，传送逻辑就断开了」）：
#   旧行为：每次前置归位都独立地去试 2 个门，失败就「沿用当前视角继续」。传不成的根因
#   （缺 reg_sift.py → 判不出区域 / 权限不对 → 传送按钮点不到）不会自己变好，于是每一段
#   起手都白花 2 次传送尝试的时间（每次含判区 + 反查 + 等定位），一晚几十段就是几十次空转，
#   老板看到的现象正是「传送逻辑一直失败、像断了」。
#   新口径：连续失败容忍 2 次（开头两次失败照旧继续扫），第 PRE_TP_GIVEUP 次仍失败就
#   **本轮熔断**——不再尝试前置传送，全程沿用当前视角飞，并在日志里点名排查方向。
#   熔断是进程级的（一轮 fly_sweep 一个进程），下一次开扫重新计数。
PRE_TP_GIVEUP = 3            # 连续失败到第几次就本轮停用前置传送（2 次可忍受，第 3 次熔断）
_PRE_TP_FAILS = [0]          # 连续失败计数（成功一次即清零）
_PRE_TP_DISABLED = [False]   # 本轮是否已熔断
PRE_TP_SETTLE = 1.2          # 秒：传送落地后等场景稳定
PRE_TP_COV_GOAL = 0.0        # MODE=unswept 时：该辖区覆盖率已达此值就不选它（0=不设门槛）
PRE_TP_UNSWEPT_R = 400.0     # 米：unswept 模式统计「传送点周边已扫了多少」的半径

# ★ F261（2026-12-13 老板问题 3）：分区分段传送。
#   老板口径：「扫描完成一块区域的时候，启动传送，传送到下一块分区，这样能有效改进高度、卡住等问题。」
#   为什么有用（同一轮真机日志的因果链）：
#     一块区域内连续拉网越拉越远 → 离传送点越远，地形越复杂、遮挡越多 → 低空受阻抬升累积
#     （一次 +1.10s 空格 × 3 轮，且维持高飞 15s）→ 看不到地面禁飞区 → 在中心圈边界打转；
#     打转期间又反复触发 BOSS 抬升。主动分块传送等于每块都从「已知干净落点 + 地面高度」重新起手。
#   分区判据不新增数据源，直接复用 F253 的「传送点辖区已扫格占比」：
#     当前所在辖区覆盖率 ≥ BLOCK_TP_COV_GOAL，或本块已飞满 BLOCK_TP_LEGS 段
#     → 传送到覆盖率最低的另一块辖区，落地做完 after_tp_lift（抬升+视角基准）后继续拉网。
BLOCK_TP = True              # 总开关（--no-block-tp 可关，关掉即退回旧的一口气拉网）
BLOCK_TP_LEGS = 8            # 段：一块辖区最多飞这么多段就必须换块（防止一块里越拉越远）
BLOCK_TP_MIN_LEGS = 4        # 段：至少飞这么多段才允许按覆盖率提前换块（避免刚落地就走）
BLOCK_TP_COV_GOAL = 0.45     # 当前辖区已扫格占比达到此值 → 这块算扫完，换下一块
# ★ F283（2026-12-14 老板「缘岩山脉东北的区域似乎一直不去，在纠结最后 0.5%」）：
#   选块改成「辖区覆盖率最低优先」后，必须配一个停滞保护，否则会出现
#   「某个门辖区永远最低（地形贴红线，可飞部分根本扫不上）→ 永远被选中 → 永远扫不动」的空转。
#   规则：同一个门（同一张图内）连续到访 STALL_VISIT_MAX 次，辖区覆盖率累计涨幅仍 < STALL_GAIN_MIN
#        → 本段把它从候选池里剔掉，改去下一个低覆盖门；全部候选都停滞才放弃传送、原地拉网补缝。
# F286（2026-12-15 老板第 2 项）：这两个阈值以前形同虚设——账本 key 用 dict 拼，读不到历史，
#   所以"到访几次无增长"永远判不出来。key 修好后按更紧的口径收紧：
#   一次到访（=落地后至少飞满 BLOCK_TP_LEGS=8 段≈3.2km）没让辖区涨够 1% 就判停滞，不再去第二次。
#   倒过来的风险很小：门覆盖只是"还值不值得再传"的判断，不参与切图（切图仍按红线内 cov_goal）。
STALL_VISIT_MAX = 1          # 次：同一门连续到访多少次仍无增长 → 判停滞（F286：2 → 1）
STALL_GAIN_MIN = 0.010       # 占比：一次到访后辖区覆盖率至少要涨 1%，否则算没涨（F286：0.5% → 1%）
_HOOD_STALL = {}             # "region|门名" -> (到访次数, 上次到访时该辖区覆盖率)
BLOCK_TP_COOL = 90.0         # 秒：两次分区传送的最小间隔（防止连续传送空转）
# ★ 辖区半径用**画布单位**，不是米：_tp_runxy 已统一为 (lng, 8192-lat)，与 live_pos、
#   records/sweep_*.json 同域（0..8192 画布），xysg 的 m/px≈0.2563 → 1200 画布 ≈ 307m。
#   （F282 前此处写的是「取 lng/lat 同域」，错在 lat 与 y 差一次 y 轴翻折，详见下方 F282 常量段。）
#   ★F262：固定半径本身是错的——xysg 12 个门最近只隔 621 画布，1200 画布半径的辖区圆互相大
#   面积重叠，每个辖区的分母都掺进邻近区域，覆盖率永远上不去 → 换块判据形同虚设。
#   现在按「到最近邻门的距离一半」逐门算（_tp_hood_rmap），下面这个值只作兜底。
BLOCK_TP_HOOD_R = 1200.0     # 画布单位：兜底辖区半径（≈307m），仅门表异常时使用
BLOCK_TP_HOOD_MIN_CV = 350.0 # 画布：逐门辖区半径下限（≈90m），防止门挨得太近时辖区缩成点
BLOCK_TP_HOOD_MAX_CV = 1400.0 # 画布：逐门辖区半径上限（≈359m），防止边缘孤门辖区吞掉半张图

# ★★ F287（2026-12-15 老板第 2 项「82% 后开始重复扫描，还有两块空地没去」）：
#   实测口径（今日黄层 explore_live.json，红线内 99529 格 / 已扫 83500 格 = 83.90%）：
#     · 12 个简易节点「辖区圆内」已扫 98.91%（几乎榨干）；
#     · 「辖区圆外」只剩 75.10%（62775 格里 15630 格没扫）；
#   而 F283 的目标选择是「辖区覆盖率最低优先」，辖区扫满后覆盖率不再变化，
#   于是排序退化成按距离轮询近处几个门 —— 真机 09:16 起反复传送贡多洛镇/融冬飞瀑/
#   丰饶谷地（辖区都 26~32%，但辖区内已无未扫格），这就是"重复扫描"的机制。
#   剩余 7 个未扫 256m 大格全部落在辖区圆外，其中两大块：
#     东北角 (5760,1408)/(6016,1664) = 幻域兽·阿玛尔蒂亚一带 41% / 雷冠牦 43.9%
#     西南角 (1152,6528)/(1408,6528) = 花林幽境门西南·森境路方向
#   本组开关把目标选择从「辖区覆盖率最低」改成「离未扫空洞最近」，并把
#   tp_truth.boss_teleports 里可传送的 BOSS/幻兽点并入分区种子池（tp_goto F244 已支持
#   BOSS 面板点名传送，不需要新造传送链路）。回退：BLOCK_TP_HOLE_FIRST=False。
BLOCK_TP_HOLE_FIRST = True    # 空洞优先：目标门按「到最近未扫大格」距离升序（F287）
BLOCK_TP_HOLE_SEEDS_BOSS = True  # 分区种子池并入可传送 BOSS/幻兽点（F287）
BLOCK_TP_HOLE_CELL_M = 256.0  # 米：未扫空洞聚合格边长（与 gap_sweep.unswept_cells 默认一致）
BLOCK_TP_HOLE_THRESH = 0.15   # 占比：大格涂抹低于此值才算空洞（与 gap_sweep 默认一致）
BLOCK_TP_HOLE_MAX_CV = 1400.0 # 画布：门到最近空洞超过此距离 → 从这门起手不值当，剔除
BLOCK_TP_HOLE_TTL = 30.0      # 秒：空洞表缓存时长（黄层每 5s 落盘，别每段都重算）
# ★ F290（2026-12-15，老板「人在飞，只是在已经扫荡的地区绕圈圈」+「A B C 全做，杜绝重复造轮子」）：
#   A：mm_scan 航段级也吃「未扫空洞」，不再纯几何来回拉网。F287 的空洞优先原先**只在
#      block_teleport 分区传送里生效**，本图内拉网仍是"飞满 400 段"的几何路径 →
#      人就一直在已扫的黄层带里来回扫。判据**复用 _hole_cells()**（黄层涂抹聚合出的
#      256m 未扫大格，内建红线<45m/禁飞圈/轮廓外三道剔除），不新造掩码体系：
#      段中/段末到最近空洞都超 MM_HOLE_AHEAD_M → 判「本段落在扫过的带里」，
#      这一段不飞，直接把航向掰向最近空洞（有跳段配额，防来回抖）。
#      回退：MM_HOLE_ON=False 或命令行 --no-mm-hole。
MM_HOLE_ON = True             # 段级空洞优先总开关（F290-A）
MM_HOLE_AHEAD_M = 420.0       # 米：段中点/段末到最近未扫空洞都超过它 → 本段判"已扫区"
MM_HOLE_JUMP_MAX = 8          # 次：一次 mm_scan_run 最多跳几次已扫段（防抖）
MM_HOLE_MIN_CELLS = 1         # 个：空洞表少于这个数视为"无空洞"，不启用跳段
#   ★ F372（老板 2026-12-22 拍板「这个逻辑可以，修了」）：F290-A 只判"离最近空洞太近"
#      却**没有距离上限**——_hole_near_xy() 是**全图**取最近，于是本图已经扫干净、
#      只剩 600m 外别的区域的洞时，F290 照样把航向掰过去，表现为"明明这边没事了还在
#      往北飘/往边界方向飞"。本图内补漏是 F290 的职责，跨区换图是 F261 分区传送的职责，
#      两者不能互相越权：
#        最近空洞 ≤ MM_HOLE_MAX_M → 属于本区没扫完，照旧掰航向（F290-A 行为不变）
#        最近空洞 >  MM_HOLE_MAX_M → 本区已扫干净，**不掰航向**，老实拉网把剩下的
#                                    空白拉掉，换区交给分区传送
#      判据取「段中/段末两点里更近的那个」：只要有一点够得着就算本区的事。
#      实测尺度：fls 地图 2500m×2500m，空洞格真实边长 78.12m，600m≈7.7 格；
#      13 个传送门到最近保留空洞 149.1m(祭坛)~1073.8m(壬阳关)，600m 覆盖 11/13 门。
#      回退：MM_HOLE_MAX_M 调大（如 99999）即等价旧行为；命令行 --mm-hole-max。
MM_HOLE_MAX_M = 600.0         # 米：最近空洞超过它就判"本区已扫完"，不改航向（F372）

#   ★ F380（老板 2026-12-22「1.索引，测试，实机飞一次。是否能飞到」）：mm-scan 主链接净空走廊。
#      实跑取证 temp\F379_test_1607.log：花林幽境 16:09:52~16:12:23 距红线 6~7m，
#      沿边滑行两条切线都推不动（推进 2m/4m/0m）、撞界 6 次、凸点滞留 4 次，
#      最后 16:12:23 判"凸点死循环"被迫脱困传送；整轮 F379 走廊一次未触发。
#      根因不是走廊算错，是**接错路**：F379 接在 fill_sweep.fill_cell 的转场上，
#      而 mm-scan 走的是 mm_scan_run 的航段推进，两条执行路径互不相交。
#      这里把 corridor.plan 的航点队列接进航段循环：F290 把航向掰向空洞时顺手规划走廊，
#      段首消费队首航点、逐个接力飞过去，撞界即清空队列回退常规拉网。
#      回退：CORRIDOR_MM_ON=False（或把 _CORR_WPS 清空即等价旧行为）。
CORRIDOR_MM_ON = True         # 航段级净空走廊总开关（F380）
CORRIDOR_MM_ARRIVE_M = 45.0   # 米：距航点这么近即算到位，接下一个
CORRIDOR_MM_CLEAR_M = 80.0    # 米：走廊净空口径（与 corridor.CLEAR_M 同口径）
_CORR_WPS = []                # 走廊航点队列（本轮接力用，飞完/撞界即空）

# ==================== F381：落地直飞空洞 + 边界内缩（取代绕路） ====================
#   ★ 老板 2026-12-22 原话（否定 F380 绕路方案后给的方向）：
#     ①「你的方案绕的路太多了，直接点有吗？落地后发现孔洞的放位，直接往那里飞。」
#     ②「如果遇到边界干扰，这个区域的边界范围缩小掉，要边界生效，但是不能成为
#        干扰判定的 bug。」
#
#   A 落地直飞洞（_DIRECT_TGT）：
#     F380 实跑取证 temp\F380_test_1628.log：⤳(F290 掰航向)=0、✧(走廊)=0，原因在
#     F290 判据本身 —— 它要求「段中点 AND 段末到最近洞都 > 420m」才认"这段在已扫区"。
#     落地后最近的洞就在 154~371m，段中/段末总有近的一端 ≤ 420m，判据永远不成立，
#     于是既不掰向也不规划走廊，航段继续朝黄区飞（老板看到的"又朝黄色覆盖区飞"）。
#     这里不再走那套两段式判据：段首拿到最近真收益洞，只要 ≤ HOLE_DIRECT_M，
#     直接锁定它、本段航向直指洞心飞过去（直线，不走 corridor 多拐点）。
#     目标锁定后 F290/F380 本段让位（_direct_lock），避免二次改向把直飞方向掰掉。
#     清目标条件：进洞（≤HOLE_DIRECT_ARRIVE_M）/ 直飞超时 / 撞界累计 HOLE_DIRECT_MAX_HIT 次
#     / 该洞已被黄层抹掉（扫完了）。
#
#   B 边界内缩（HOLE_SHRINK_M）：
#     贴界的洞是"飞过去必撞界"的死目标（F227：8 格只成 3 格），F378 就是被这种洞
#     反复拽过去撞界。做法是把「参与选向/吸引飞行」的边界带宽从 gap_sweep 的 45m
#     内缩到 HOLE_SHRINK_M：距红线 < HOLE_SHRINK_M 的未扫大格不再进空洞表，
#     不再当目标、不再吸引直飞。
#     注意：红线拦截本身（BOUND_MARGIN/BOUND_STOP/HARD 判界、贴界收手、反向直退、
#     沿边滑行）一个参数都没动 —— 边界照样生效、照样拦住人，只是它不再靠"把洞口
#     放在贴界带里"去干扰选向判定，也就不会变成反复撞界/凸点滞留那种 bug。
#     回退：HOLE_SHRINK_ON=False 即恢复 45m 原口径；HOLE_DIRECT_ON=False 即恢复 F290 判据。
HOLE_DIRECT_ON = True          # 落地直飞洞总开关（F381-A）
HOLE_DIRECT_M = 700.0          # 米：段首最近真收益洞在此距离内 → 本段直飞洞心
HOLE_DIRECT_ARRIVE_M = 60.0    # 米：到这个距离算进了洞，清目标回常规拉网
HOLE_DIRECT_TTL = 180.0        # 秒：直飞目标最长有效时间，超时作废（防一条道走到黑）
HOLE_DIRECT_MAX_HIT = 2        # 次：直飞期间撞界累计到此数 → 放弃该洞
HOLE_SHRINK_ON = True          # 边界内缩总开关（F381-B）
HOLE_SHRINK_M = 90.0           # 米：距红线小于它的未扫格不参与选向（gap_sweep 原口径 45m）
_DIRECT_TGT = []               # [x, y, t0, hit] 直飞目标洞（画布坐标），空=无目标

#   B：换道受阻不再「立刻反向」，先抬升再同向重试；同一轮 0.0m/s 累计 2 次直接进高飞窗口。
#      治的是真机 11:11:39 那串：抬升2连 → 换道推进 65m 超时 → 改 266° 反向换道 →
#      反向正好又回到已扫带，来回横移把时间耗在原地。
MM_LANE_LIFT_SEC = 1.5        # 秒：换道受阻先抬升这么久再重试同方向（F290-B）
MM_LANE_RETRY = 1             # 次：同向重试次数，超过才允许反向换道
MM_LANE_STALL_HIGH = 2        # 次：连续 0.0m/s 达到此数 → 强制高飞窗口
MM_LANE_HIGH_SEC = 15.0       # 秒：强制高飞窗口时长

#   C：起手/前置归位默认挑「离未扫空洞最近的门」，不再默认 nearest 回老门。
PRE_TP_HOLE_FIRST = True      # True=_pick_unswept_gate 内改用空洞距离排序（F290-C）

# ==================== F375：门辖区「奇波刷新未覆盖面积」收益优先 ====================
#   ★ 老板 2026-12-22 原话：
#     「传送和逃脱传送后，都选择门覆盖区孔洞最大的区域。前提是计算加上刚才做的奇波刷新区，
#      减去每天的覆盖区。最后飞的是当天的，门覆盖区孔洞最大的奇波刷新未覆盖区域。」
#     还有一句必须记住：「橙色和黄色的覆盖区记得每天 4 点刷新掉」。
#
#   为什么换判据：F287/F290-C 只看「离未扫 256m 大格多远」，把「扫了也没产值」的空地
#   和「扫到就出货」的奇波刷新区当成一样值钱 —— 祭坛东侧那 19 格大洞之所以一直没人去，
#   就是因为它离所有门都不算最近，而近处那些"扫了也白扫"的洞反而一直被派。
#
#   新判据 GAIN（km²）= 该门辖区（366m 圆）内
#         + 奇波刷新区（奇波刷新点 R80 并集 ∩ 红线内可飞区）
#         − 当天覆盖区（今日黄层，04:00 日切，与界面黄层/橙黄覆盖区同源）
#      即「门覆盖区里奇波刷新未覆盖面积」。GAIN 越大越先飞，与"洞多深"无关。
#   实现：qiwo_zone.py（只读核算库，带 npz 缓存）；拿不到数据自动退回 F287/F290 旧口径。
#   回退：QIWO_ON=False 或环境变量 FLY_QIWO=0。
QIWO_ON = True                # 总开关（F375）
QIWO_R_M = 80.0               # 米：奇波刷新区半径（老板 2026-12-22 定稿口径 R80）
QIWO_HOOD_CV = 1200.0         # 画布：门辖区分母半径（与 BLOCK_TP_HOOD_R 同口径 ≈366m）
QIWO_MIN_KM2 = 0.0005         # km²：GAIN 低于此值视为"这门辖区没产值"，不进收益榜
QIWO_HOLE_MIN = 0.30          # 0~1：未扫大格内奇波刷新区占比下限，低于此值不派单（扫了不出货）
QIWO_TTL = 30.0               # 秒：收益表缓存（黄层每 5s 落盘，别每段重算）
# ★ F282（2026-12-14，老板「切图前提改成门覆盖判断，别把定位系统搞坏」）：
#   传送点坐标域修正 + 「门覆盖」判断（附加判断，**不是**切图条件）。
TP_CANVAS_SIDE = 8192.0      # 画布：AP 大地图边长（embed_map.SIZE 同为 8192），y 轴翻转基准
TP_XY_FLIP = True            # 开关：True = 运行期世界坐标取 (lng, 8192-lat)（正确口径）
                             #       环境变量 FLY_TP_FLIP=0 或改这里为 False 可回退旧口径对拍
#   「当前地图上的传送门是否全被扫图覆盖」—— 老板口径：这是**判断**，不是切图闸门。
#   用途只有两个：① 决定「还有没有值得再分区传送一次的门」（全被覆盖就别再传，就地拉网补缝）；
#   ② 报给界面/日志让人看得见「还剩哪几个门辖区是空的」。
#   摸不到的门（辖区被禁飞圈吃掉等）按 1.0 封顶，避免永远「未覆盖」把传送逻辑拖住。
GATE_COV_DONE = 0.60         # 门辖区已扫格占比 ≥ 此值 → 这个门算「已被扫图覆盖」
# ★F262：红圈接近判据（画布）。旧版是 `DANGER_R(280) + reach` 直接和画布差比，等效距圈边界
#   280 画布≈72m —— 这个距离是 F191 以来真机验证过的，保留数值、显式标注单位，不再混用 DANGER_R。
RED_NEAR_CV = 280.0          # 画布：距红圈边界这么近就判"接近首领 BOSS"并抬升（≈72m）
# ★F262：段长补偿上限（画布）。reach 原本 = 本段长一半（米），换算成画布后 400m 段 = 780 画布
#   （200m），直接叠加会把金圈判据推到距圈心 380m、红圈 272m —— 14 个红圈叠加后几乎全图都在
#   "接近 BOSS"，每段都抬 → 天空偏高 → 天空救急低头 → 反而变成俯冲。这里封顶 260 画布≈67m。
NEAR_REACH_MAX_CV = 260.0    # 画布：段长补偿封顶（≈67m）
# ★F263：危险区抬升的记账折扣。真机 2026-12-13 07:53 串出现「抬升欠账 9.9s / 12.0s 未还」，
#   后续每段起手都「跳过起手抬升（先把高度降回来）」→ 一路贴地飞，靠近 BOSS 圈没有高度缓冲，
#   表现就是俯冲钻进去。危险区抬升已有 8s 冷却限频，属安全必需，不该全额记成"追高欠账"。
BOSS_LIFT_DEBT_K = 0.35      # 危险区/BOSS 圈抬升只按 35% 记抬升欠账
DEBT_DECAY_RATE = 0.60       # 秒/秒：抬升欠账按经过时间自然衰减速率（不依赖压降动作）
_BLOCK_TP_T = 0.0            # 上次分区传送时刻
# ===== F190-C（2026-12-09 老板 C 项）：锁视角的"贴地俯视"分支 =====
# 老板原话：「角色往地面飞行，没有做锁定视角焦距吗？最开始是视野对准地面，但是之前我要求改变了这点」。
# 口径：F167 锁"水平视角"是给高空巡航定的；贴地低空段反而**需要**看地面——看不到近景地面时，
#      S 跑法的 sky/ground 双门限在瞎猜，避障也看不见落点。
# 安全边界（防重演 F169「低头 + CTRL 一路降到贴地」）：
#   ① 只在低空确认时启用：地形占比够高，或天空几乎没了；
#   ② 单次只下俯 45px（救急的一半），冷却 4s，每段累计 ≤3 次（约 25°，不会变成纯俯视）；
#   ③ **只动视角、不碰高度**：本函数不按任何 SPACE/CTRL，高度仍只由升降逻辑决定；
#   ④ 镜头被甩朝天（天空 ≥ PITCH_LV_SKY）时让位给 pitch_level 的救急低头，不抢。
VIEW_LOCK_GROUND = False     # 贴地俯视分支总开关（★ F196：2026-12-09 22:0x 关闭——这是 F167 之后唯一还在主动下压视角的支路，贴地时反复下俯等于把机头往地面按，正是「大量贴地面」的入口）
VIEW_LOCK_GND_TRIG = 0.20    # 地形占比≥此值判为贴地低空（实测贴地 12~24%，取 20% 下界）
VIEW_LOCK_GND_PX = 45        # 像素：单次下俯幅度
VIEW_LOCK_GND_COOL = 4.0     # 秒：两次贴地下俯的最小间隔
VIEW_LOCK_GND_MAXTIMES = 3   # 每段最多下俯次数（累计上限，防视角越压越低）

# --- F169 锁视角下的高度纪律（老板 2026-12-09 复测：视角没锁住、直接贴地）---
# 复测根因：锁了 pitch() 只挡住普通俯仰，但 sky_trim()/look_ground() 还在用 force=True 低头，
# 而 sparkle_watch 的 blue 是"上 60% 画面天空占比"——平飞时上半屏本来就几乎是天，
# 于是被判成"看不到地面"→ 反复低头压视角 → 视角朝下 → 再配合 CTRL 压降 → 直接贴地。
# 口径：锁视角后垂直视角一律不动（只有 pitch_level 的朝天救急例外），
#       高度只走 SPACE/CTRL；同时给压降加"贴地兜底"，不许把高度一路砸到地面。
LOCK_SKY_BLUE = 0.97         # 锁视角下判"真看不见地面"的天空占比（平飞时 blue 常 0.90+，不能再拿 0.72 当门槛）
LOCK_SKY_GROUND = 0.06       # 锁视角下同时要求全屏地面色极低才算纯天空
GROUND_HUG_MAX = 0.55        # 全屏地形色占比≥此值＝已经贴地/贴脸地形，禁止继续压降
GROUND_HUG_PAUSE = 20.0      # 秒：贴地兜底抬升后，暂停压降的时长

# --- F255 镜头朝地救急（老板 2026-12-12：又是视角焦距对准地面 → 贴地飞 → 卡在一块区域）---
# 缺口复盘：F167 锁视角只做"不再动垂直视角"，但**没有反向救急**——
#   · sky_trim() 只处理"画面纯天空（镜头朝天）"，锁视角下还只短降、不敢低头；
#   · look_ground() 是"低头压视角"，F169 起在锁视角下直接 return False；
#   · 于是"镜头朝下对准地面"这一侧完全没有救，歪了就一直歪着飞，越飞越贴地，
#     最后只能靠地形脱困/after_tp_lift 硬救，救不回来就是这次这种"卡在一区域"。
# 这一组给出对称的另一半：确认整屏都是地形色、上半屏几乎没有天空 → 强制抬头一次。
# 判据取值依据：flying_pose_guard 已把 ground ≥ 0.72 当"地形贴脸"用，这里取更严的 0.75，
# 且必须同时满足 blue ≤ 0.03（上半屏真的没天），避免把正常平飞/山谷窄视角误判。
GND_LOOK_GUARD = True        # True=镜头朝地自动抬头救急
GND_LOOK_TRIG = 0.75         # 全屏地形色占比≥此值＝镜头正对地面
GND_LOOK_BLUE = 0.03         # 且上半画面天空占比≤此值（平飞常 0.90+，朝天 0.94~0.95）
GND_LOOK_UP_PX = 120         # 像素：单次抬头幅度（pitch 负数=抬头）
GND_LOOK_COOL = 5.0          # 秒：两次抬头救急的最小间隔
GND_LOOK_MAXTIMES = 4        # 每段最多抬头次数（防来回摆；view_lock_rearm 时归零）

# --- 天空帧高度闭环 ---
# 闪光标识 UI 的有效触发距离约 150m，飞得过高/镜头朝天时既看不到提示，也会让画面检测全是误报。
# 判据来自 sparkle_watch.sky_state()：上半画面几乎全天空蓝 + 极平滑 + 全屏无地形色。
SKY_ALT_GUARD = True         # True=看到"纯天空"画面就主动低头+短降，把视角拉回地面
SKY_ALT_DESCEND = 0.45       # 秒：单次下降时长（短降，避免砸地）
SKY_ALT_PITCH = 90           # 像素：配套低头位移
SKY_ALT_COOLDOWN = 6.0       # 秒：两次天空纠正的最小间隔（限频，避免连续硬降）
SKY_ALT_DESC_TICKS = 12      # 连续天空最多继续补降的次数（每次约 SKY_ALT_DESCEND*KEEP 秒）
SKY_ALT_DESC_KEEP = 0.60     # 持续天空时的补降比例（相对首次降幅）

# ---- 近地巡航：无绝对高度可用，改成"降—呼吸抬"的节拍式保低空 ----
# 飞高了地上精灵就看不到（闪光 UI 约 150m 触发），而游戏不给真实高度，地物流速又噪声太大，
# 因此不做高度测量，按节拍短降把高度压在低空；但不能单向只降（F197：单向沉底会贴地被地形顶死），
# 每降若干次补一次呼吸轻抬，危险/停滞自救的抬升仍独立记账。
ALT_NEAR = True              # True=近地巡航接管控高（替代"只抬不降"）；False=旧策略
ALT_NEAR_EVERY = 6.0         # 秒：微降节拍（越小越快贴近地面）
ALT_NEAR_DESC = 0.15         # 秒：单次微降时长
ALT_NEAR_BOOT = 1.20         # 秒：每次扫图启动时先压一记大降，把可能已很高的高度拉下来
ALT_NEAR_DEEP = 4            # 每 N 次微降做一次深降（保底，防微降被空气/爬升抵消）
# F197（2026-12-09 老板：「近地巡航只降不抬处理了」）：取消单向压降，改成"降—呼吸抬"闭环。
#   旧口径每 ALT_NEAR_EVERY 秒只按 CTRL，只有贴地保护/盲降冷却偶尔抬一次，
#   真机日志落点是：高度一路下漂 → 贴地 → 地形顶住 → 停滞/逃逸超时，抬不回来。
#   现在每降 ALT_NEAR_BREATH 次补一次呼吸轻抬（不记抬升欠账，否则下一拍立刻被 CTRL 还回去），
#   连续呼吸抬升不超过 ALT_NEAR_LIFT_CAP 次，防一抬就飞高、地上精灵 UI 又看不见。
ALT_NEAR_BREATH = 3          # 每降 N 次补 1 次呼吸轻抬（0=关闭，退回旧"只降不抬"）
ALT_NEAR_LIFT = 0.20         # 秒：呼吸轻抬时长
ALT_NEAR_LIFT_CAP = 2        # 连续呼吸抬升次数上限（超过就清零，下一轮继续正常压降）
ALT_NEAR_DESC_DEEP = 0.30    # 秒：深降时长
ALT_NEAR_PITCH = 45          # 像素：微降时配套低头位移，保证视角朝下看地面
ALT_DEBT_GAIN = 1.6          # 抬升补偿倍率：1s 空格抬升 ≈ 用 1/1.6 s 的 CTRL 降回来（CTRL 降得更快）
ALT_DEBT_MAX = 4.0           # ★F392：抬升欠账上限 2.0 → 4.0（F388 砍太狠，压降配额跟着变小，抬过 4s 就记不住）
#   老板口径：「2 秒内必须还完，还不起就不再抬。就是把『越抬高、欠越多、越高』的死循环掐断。」
#   压到 2.0s 的依据：S 跑法单拍压降 1.20s × ALT_DEBT_GAIN 1.6 = 1.92s，
#   即欠到封顶 2.0s，一拍 S 压降基本一波还清，不会再滚成"永远还不完"。
#   ★配套（同批 F388-C）：账本与传送门绑定 —— 传送落地位置归位就在 after_tp_lift() 里化债清零，
#   不会出现"传过去还背着上一个门的账、新门起手就被压着不让抬"。
ALT_DEBT_EVERY = 3.0         # 秒：欠账未还清时改用这个更短的降幅节拍
ALT_DEBT_CAP = 0.60          # 秒：单次补偿降的时长上限（一次降太多会直接砸到地面卡地形）
# F205（2026-12-09 老板）：S 跑法的压降上限必须比 ALT_DEBT_CAP 松。
#   理由：S 跑法的抬升来自 起手 0.90s / BOSS 强抬 1.10s / 脱困抬升，都是"整段级"的大动作，
#   而旧口径单拍只补 0.60s，还完不了账 —— 净效果就是持续飞高。
S_DEBT_HOLD_MAX = 1.20       # 秒：S 跑法单拍压降上限（有抬升欠账时按 ALT_DEBT_GAIN 换算放宽到此）
S_SKY_FORCE = 0.70           # ★F392：天空占比 ≥ 此值判"已经飞太高"，压降给满 S_DEBT_HOLD_MAX（原 0.88）
# ---- ★F388-A（2026-12-23 老板 A 项）：天空天花板硬闸 ----
#   问题（20261223_103327 主日志）：天空 ≥85% 连续 ≥60s 出现 4 段（最长 257s），压降 57 次里
#   22 次持平或反升。根因是"压降"这条路上串了三道自家闸：BOSS 圈禁降、慢降额度欠账、
#   带内起伏概率，再加 BOSS 圈抬升反向抵消 → 越飞越高下不来。
#   老板口径：天空 ≥88% 就是已经飞到顶，此时无视慢降账 / 带内概率 / 冻结 / BOSS 圈禁降，
#   直接满按 CTRL 4.5s；同时暂停 BOSS 圈抬升；降到天空 78% 即停手，不许再往下（防贴圈落地）。
#   豁免（硬闸让位，照旧走原逻辑）：传送/进场保护期内、贴地（地形占比高）、禁飞区内、
#   洞内（洞内看不到天空，sky 天然到不了 0.88，等于天然豁免）。
A_CEIL_SKY = 0.72            # ★F392：天空占比 ≥ 此值 → 天花板硬闸（原 0.88，跟着高度带一起下压）
A_CEIL_HOLD = 4.5            # 秒：硬闸单拍满按 CTRL 的总时长
A_CEIL_SEG = 2.4             # 秒：分段时长（段间重读天空，防一口气砸过头）
A_CEIL_STOP = 0.60           # ★F392：天空占比 ≤ 此值 → 硬闸立刻停手（原 0.78，与 ALT_BAND_HI 对齐）
#   F392 依据：20:06~20:17 fls 段天空中位数 53%、≥88% 只占 27% 时间 —— 旧硬闸 0.88 只在
#   "极高"时才救场，绝大多数"半屏天空"的中高空完全不介入，老板看到的就是全程高空。
#   现在 0.72 就介入、降到 0.60 收手，和 S 跑法的 ALT_BAND_HI 0.60 是同一条线。
A_CEIL_GND_STOP = 0.72       # 地形占比 ≥ 此值（贴地/贴崖）→ 硬闸让位
A_CEIL_TP_GRACE = 6.0        # 秒：传送/进场落地后这段时间硬闸让位
A_CEIL_LOCK = 8.0            # 秒：硬闸后暂停 BOSS 圈抬升的保护窗（天空降到 A_CEIL_STOP 0.60 以下即解除）
ALT_VISIBLE_SEC = 45.0       # 秒：最近这么长时间内命中过闪光 UI ＝ 高度合适，停止压降、交回常规巡航
ALT_VISIBLE_COOL = 90.0      # 秒：连续降若干次仍没见到闪光（该区域本就没精灵）时暂停压降，避免贴地困死
ALT_BLIND_TICKS = 6          # 连续降这么多次仍无闪光命中 → 进入盲降冷却
ALT_STUCK_PAUSE = 15.0       # 秒：出现停滞/脱困后这么久内不再压降（贴地卡地形时继续降只会更糟）
ALT_COOL_LIFT = True         # True=进入盲降冷却时轻抬一次，把高度还给常规巡航，避免长期贴地
ALT_LOOKDOWN = True          # True=镜头对地闭环：画面里地面占比太低就低头，把大地拉回视野中心
ALT_GROUND_MIN = 0.12        # 画面地面占比低于此值＝镜头没对着大地（精灵看不到），触发低头
ALT_LOOK_PITCH = 90          # 像素：单次低头幅度
ALT_LOOK_EVERY = 8.0         # 秒：低头节流
ALT_LOOK_TRIES = 8           # 连续低头次数上限，防把头压到底失去前方视野
ALT_LOOK_DESC_MIN = 0.20     # 秒：地面明显不足时的最小单次下降
ALT_LOOK_DESC_MAX = 0.50     # 秒：地面几乎看不到（高空）时的最大单次下降
ALT_LOOK_STUCK_PAUSE = 10.0  # 秒：刚停滞/脱困后只低头不降高，避免贴地越卡越死
LOW_SPEED_LIFT = True        # True=低速但仍在动时，先短抬升恢复飞行（贴地摩擦失速的主治）
LOW_SPEED_LIFT_COOL = 8.0    # 秒：短抬升冷却，防止反复抬升把高度顶上去
LOW_SPEED_MIN = 1.0          # m/s：低于此值当作真卡死，直接走脱困

# ================= F363（2026-12-21 老板）=================
#   老板口径：把「磨 150 秒 + 四级脱障」压成「20 秒 + 一次抬升 + 必要时传送」，
#     同时保留「不会误传送」的保护措施（老板原话：可以）。
#   病根（只读诊断已确认）：全黑/低纹理时 collide_learn 视觉通道主动丢帧
#     （low_vis / no_info），_vis_hits 永远到不了 BLOCK_TP_N=3，视觉撞障传送分支
#     根本不进；实际只剩 F265 四级脱障（2/3/4/5 连抬升 + 15~38s 高飞窗口）
#     + AREA_TP_SEC=150s 区域滞留窗口在磨时间 → 老板实测「卡好几分钟」。
#   做法：只用 terrain_guard 既有的暗区判据（in_cave）+ 连续停滞 + 净位移小
#     三个条件同时成立才动手；第一次只抬头 + 抬升一次（不动传送），
#     再满一个窗口仍不脱才 tp_escape。三道保护保证不误传送：
#       ① 只在 advance() 已进入「低速受阻」支路时被调用（本来就是卡住状态）
#       ② 画面必须判 in_cave（全黑/洞内），白天正常避障受阻不会命中
#       ③ 净位移 ≥ DARK_GUARD_NET_M 视为已在飞，直接重置窗口
DARK_GUARD_ON = True         # False=整体关掉洞内快速脱困，回到旧的四级脱障+150s
DARK_GUARD_SEC = 22.0        # 秒：连续停滞满这个窗口才动手（老板要的"20 秒"档）
DARK_GUARD_NET_M = 30.0      # m：窗口内净位移小于此值才算"真困住"
DARK_GUARD_SAMPLE_GAP = 3.0  # 秒：暗区抓帧节流，避免高频截屏
DARK_GUARD_TP_COOL = 180.0   # 秒：洞内传送冷却，防"刚传走又传回去"的死循环

# ================= F325（2026-12-17 老板）=================
#   老板口径（原话）：
#     ① 「不是航段起手、不是 BOSS 圈，是正常停止飞行、判断位置、或者转动视角的时候，
#        被误判贴地，无根据的抬升」→ 这类误判抬升要消掉。
#     ② 「碰到障碍后逃脱升空，需要 5 秒甚至 8 秒缓慢下降代偿」→ 合法抬升要缓慢还账。
#   根因：advance 的卡住检测把墙钟 dt 当速度分母（spd = step/dt），而 refresh_ui 切人刷新、
#     s_run 判位置/转视角/升降长按期间水平位移天然掉下来，dt 却照常累加 → spd 假性偏低 →
#     slow_n++ → 走 LOW_SPEED_LIFT 短抬升。高度就是这样一拍一拍被"无根据"顶上去的。
IDLE_GUARD_ON = True         # True=主动停顿/主动控制窗口内不做失速判定（F325-A ①）
IDLE_GUARD_PAD = 0.60        # 秒：主动动作结束后仍保护的余量
IDLE_GUARD_MAX_SKIP = 3      # 连续跳过上限：超过就恢复判定，防真卡死被白名单掩盖
IDLE_GUARD_LOG_GAP = 6.0     # 秒：白名单日志节流
LOW_LIFT_NEED_GROUND = True  # True=低速抬升必须有"真的贴地"画面佐证才动手（F325-A ②）
LOW_LIFT_GND_MIN = 0.30      # 地形占比 ≥ 此值 → 认可"疑似贴地"
LOW_LIFT_SKY_MAX = 0.22      # 或天空占比 ≤ 此值 → 认可"疑似贴地"
# B 项：抬升欠账的"慢降代偿"通道 —— 只覆盖合法逃脱/卡死类抬升（press_lift 通道），
#   航段起手（takeoff）与 BOSS 圈强抬（danger_lift）只记总账、不进慢降队列（老板钦定口径）。
SLOW_DESC_ON = True          # True=开启 5~8s 缓慢下降代偿
SLOW_DESC_WIN_LO = 5.0       # 秒：记账后开窗时长下限
SLOW_DESC_WIN_HI = 8.0       # 秒：记账后开窗时长上限
SLOW_DESC_PER_LO = 0.20      # 秒：单拍 CTRL 时长下限
SLOW_DESC_PER_HI = 0.35      # 秒：单拍 CTRL 时长上限
SLOW_DESC_EVERY = 1.00       # 秒：两拍之间最小间隔（要的是缓，不是猛砸）
SLOW_DESC_STUCK_HOLD = 2.5   # 秒：卡死/脱困后这么久内不发慢降
SLOW_DESC_PAUSE_CAP = 45.0   # 秒：F326 窗口被挂起累计超过此值就放弃本窗口（防长期贴地永不关窗）
                             # 真机实证（20:04:09）：press_lift 会设 _stuck_t，而 ALT_STUCK_PAUSE=15s
                             # 比 5~8s 窗口还长 → 窗口全程被挂起，一拍 CTRL 都没发就到期关窗。

# ---- v9：低空受阻检测 → 自动抬高脱障 ----
# 贴地飞容易被岩石/山崖/树冠/建筑檐口卡住，表现为长时间 0~2 m/s 推不动。
# 顺序：先判定"是不是飞太低" → 抬升脱障（便宜） → 仍不动才走地形脱困（十几秒起步）。
LOW_BLOCK_LIFT = True        # True=推进受阻时先尝试抬升脱障再继续
BLOCK_LIFT_ROUNDS = 2        # 障碍抬升连击次数（先试便宜的，不直接上 LIFT_ROUNDS=3）
BLOCK_LIFT_COOL = 5.0        # 秒：两次障碍抬升最小间隔
BLOCK_LIFT_MAX = 4           # 单次推进内障碍抬升级数上限，超过则交给地形脱困
HIGH_WINDOW = 15.0           # 秒：抬升脱障后维持"高飞窗口"的时长
HIGH_LIFT = 0.45             # 秒：高飞窗口内单次抬升时长（常态 ALT_LIFT=0.20 只够补偿下沉）
CRUISE_LIFT = 1.20           # 秒：转入转场巡航时的主动爬升时长（离地跨障碍）
CRUISE_LIFT_COOL = 20.0      # 秒：主动爬升最小间隔，避免一路无限拔高

# ---- v22：起飞前原地升高 + 卡障优先传送（老板 2026-12-06 口径）----
# 老板原话：以前都是「传送门 → 原地升高 → 起飞」，所以不会贴着障碍磨。
# v21 低空模式把起飞前爬升整段跳过了（CRUISE_LIFT 只在非低空模式生效），贴地直接平飞，
# 一遇岩石/树冠/山崖就卡住。这里把"原地升高"做成每段航程的固定起手：
#   低空模式也要抬（精灵靠可见性判定，抬 1 秒仍在低空带内，不影响扫图）。
TAKEOFF_LIFT = True          # True=每段推进前先原地垂直升高再平飞
TAKEOFF_LIFT_SEC = 0.90      # 秒：低空模式起飞前原地升高时长
TAKEOFF_LIFT_SEC_HIGH = 1.20 # 秒：转场/高空模式起飞前升高时长
TAKEOFF_LIFT_COOL = 8.0
TAKEOFF_SOFT_COOL = 30.0     # v23：连续航段"软起手"的抬升间隔（避免每段都停下来原地升高）      # 秒：两次起飞升高最小间隔（同一段续飞不重复拔高）

# ★ v48（2026-12-08 老板底层动作契约）：起飞前姿态保证。
#   老板口径（底层判定标准，永久）：
#     走路态        · 空格×1=跳；空格×3=召唤坐骑起飞
#     陆行坐骑      · 空格×1=跳；空格×2=跳起来切换飞行坐骑起飞
#     飞行坐骑      · 空格×1=上升；空格×2=上升（继续升空）
#     坐骑不确定飞行/陆行 → 按 T 取消坐骑 → 复检走路 → 空格×3 起飞
#   旧问题：主扫图直接 takeoff()（长按空格），若当时是走路态，长按空格只是"跳"，
#   陆行坐骑也升不起来 → 现场表现就是"贴地飞、卡在房子/障碍前、推进 0m 超时"。
POSE_GUARD = True            # True=每次扫图起飞前先确保坐在能飞的坐骑上（pose_state.ensure_fly）
POSE_GUARD_TRIES = 3         # ensure_fly 最多几轮
POSE_GUARD_ABORT = True      # True=确认仍在走路/上不了坐骑就中止本轮（避免白跑一整轮贴地）
BLOCK_TP_N = 3               # 同一航段撞障达到此次数 → 不再磨地形，直接传送脱困
TP_LIFT_AFTER = 1            # 传送落地后额外强爬升轮数（叠加 tp_teleport 自带保高；F324：2 → 1）
# ★F264（2026-12-13 老板「能不能加一个在一定时间在某个区域缓慢运动就传送脱离的逻辑」）：
#   真机 08:00~08:04 形态：不是完全不动，而是**在一小块地方反复磨地形**（低空受阻抬升 1~4 次
#   循环、航段起手又撞回去），离红线还有 286m，于是 stall_guard 判"不在边界 → 不传送"，
#   永远绕不出来。这条只管"空间滞留"：净位移始终没超出半径 AREA_TP_R、持续 AREA_TP_SEC 秒、
#   且累计路程已证明它在动（真静止仍交给 stall_guard 的边界判定），就直接传送脱离。
AREA_TP = True               # True=启用区域滞留传送
AREA_TP_SEC = 150.0          # 秒：在同一小区域滞留超过这么久 → 传送脱离
AREA_TP_R = 90.0             # 米：区域半径（净位移始终小于它才算"困在同一区域"）
AREA_TP_PATH = 60.0          # 米：窗口内累计路程超过它才算"在缓慢运动"（低于它交给 stall_guard）
AREA_TP_COOL = 180.0         # 秒：两次区域滞留传送最小间隔，防传送-滞留-传送空转
# ★ F307（2026-12-16 老板问题 1「卡在凸点无限绕圈」）：
#   真机 temp/fls_f302c_162653.log 16:56:37~16:58:28 现场——在 (5230,574) 角落双界里
#   反复「强制切向 0°/315° → 切线 79°/259° 都推到界外 → 凸角回退 100m → 反向直退 86m」，
#   229 秒净位移只有 40m、累计路程 265m（**绕圈比 6.6**），最后才靠 F264 区域滞留传送脱困。
#   病根：F264 的窗口有「净位移一旦 >= AREA_TP_R 就重开窗」——凸点来回游走时净位移会
#   短暂冲到 90m 外再折回，窗口被反复重置，150s 的判据硬是拖到 229s 才成立。
#   改法：① 窗口重开条件收紧到"真飞出去"（净位移 >= AREA_TP_R × AREA_REOPEN_X）；
#         ② 新增「绕圈比」判据——路程 / 净位移 >= AREA_CIRC_RATIO 且已绕 AREA_CIRC_SEC 秒、
#            累计路程 >= AREA_CIRC_MIN_PATH → 判绕圈，比原时间判据更早传送脱离。
#   只影响"什么时候承认自己绕不出去"，不改 tp_escape / 落脚点选择 / 红线判据。
AREA_CIRC_ON = True          # 绕圈比判据总开关（关掉即回到 F264 纯时间判据）
AREA_REOPEN_X = 2.0          # 倍：净位移 >= AREA_TP_R × 本值才算"真飞出去了"，才重开窗口
AREA_CIRC_RATIO = 3.0        # 倍：累计路程 / 净位移 超过此值 = 在圈里打转，不是推进
AREA_CIRC_SEC = 90.0         # 秒：绕圈至少持续这么久才认（防短时抖动误判）
AREA_CIRC_MIN_PATH = 150.0   # 米：累计路程门槛（走得太少交给 stall_guard，不抢）

# ★F265（2026-12-13 老板「抬升脱障加个分级，依次 S 后退，递增升级高度」）：
#   现场（temp/f263_live_20261213_075848.log，08:00:41~08:04:19）：低空受阻「抬升脱障」共 17 次、
#   7 轮循环，每次都是同一套「2 连抬升 + 边升边进 1.4s」，顶的是同一处障碍面 → 净位移 0.0m，
#   最后靠 F264 区域滞留传送才脱出。同一套动作反复用，等于明知不行还继续用。
#   分级：级数 = 本航段第几次受阻（1..4），逐级 ① 先 S 后退拉开距离 ② 抬得更高 ③ 高飞窗口更长。
#   第 1 级保持原样（贴地失速大多一级就够，也最便宜）；往上级才付后退与高抬的代价。
BLOCK_ESC_LEVELS = 4                          # 分级级数（第 4 级仍无效就交地形脱困/传送）
BLOCK_ESC_BACK_M = (0.0, 22.0, 40.0, 65.0)    # 米：各级「先 S 后退」距离（第 1 级不退，直接轻抬）
BLOCK_ESC_ROUNDS = (2, 3, 4, 5)               # 抬升连击（递增升级高度；5 连×1.1s≈5.5s 已近欠账护栏）
BLOCK_ESC_PUSH_SEC = (1.4, 1.8, 2.2, 2.6)     # 秒：边升边进时长（逐级递增）
BLOCK_ESC_HIGH_WIN = (15.0, 22.0, 30.0, 38.0) # 秒：该级抬完维持高飞窗口
BLOCK_ESC_BACK_BOUND_M = 45.0                 # 米：距红线不足此值禁止 S 后退（后退可能把机头顶向红线）
BLOCK_ESC_DEBT_GUARD = 0.80                   # 抬升欠账 ≥ ALT_DEBT_MAX×此比例 → 本级少抬一次（F263 教训）

# ---- v10：切人刷新 UI（游戏有 UI 不刷新的 bug，按 1/2/3 来回切人让它重绘）----
# 实测症状：卡住/飞不动/定位读数假死，切一轮人（1→2→3）后 UI 与小地图数据恢复。
# 这里做成强制步骤：定期刷 + 受阻刷 + 定位丢失立刻刷。
UI_REFRESH = True            # True=启用切人刷新
UI_REFRESH_KEYS = ("K1", "K2", "K3")   # 切换顺序，来回循环
# F206（2026-12-09 老板，第三次提同一件事）：飞行前不许停着切人。
#   老参数 4 次 ×（0.08 按 + 1.00 停）+ 0.40 收尾 ≈ 4.7s，日志实测出现"合计 7.2s / 10.9s"
#   （转正/低速空窗被多拍累积），老板看到的就是"飞行前按上一轮、停止几秒"。
#   3 次 ×（0.08 + 0.45）+ 0.40 ≈ 2.0s，切人重绘 UI 的效果不变（重绘只需按到就算）。
#   ※ F289b 复核：0.45s 落在游戏切人 CD（≈1s）内，实际上只有首下生效，此处的 0.45 已被
#     UI_REFRESH_CD 取代，见下方 F289b 说明。
UI_REFRESH_CYCLES = 3        # 一轮按几次：1→2→3，最后回到原角色
UI_REFRESH_EVERY = 20.0      # 秒：定期刷新间隔（F289 起仅在 UI_REFRESH_JITTER=False 时生效）
# ★ F289b（2026-12-15 老板）：「每次 123 切人游戏有内置 CD，体感 1 秒左右，数值更小可能按了无效」。
#   所以所有切人间隔一律不得低于 UI_REFRESH_CD（同 F160 SPRINT_CD 的做法：实测值 + 5% 余量）。
#   F206 当年把 1.00→0.45 是为了压缩「停着切」的停顿，但 0.45s 落在 CD 内 → 第 2、3 下按了也
#   不切人，只有首下生效，日志「共 3 次」属于虚标。现按 CD 修回 1.05s，三下全部有效。
#   代价：force 力刷一轮 1.35s → 2.3s（脱困多等约 1s）；换掉的是两次无效按键。
UI_REFRESH_CD = 1.05         # 秒：游戏切人内置 CD（老板实测体感 1s，留 0.05s 余量；低于它按了无效）
UI_REFRESH_PAUSE = 1.05      # 秒：force 力刷时每按一个键的停留（= CD，保证 3 下全部生效）
UI_REFRESH_HOLD = 0.08       # 秒：按键按住时长（0.06 偶发被游戏吞掉，切人没反应）
UI_REFRESH_SETTLE = 0.40     # 秒：整轮切完后等画面稳定
UI_REFRESH_KEEP_W = True     # v13：True=切人期间不松开 W，飞行中直接按 1/2/3（用户明确要求）

# ---- F289（2026-12-15 老板）：切人节奏加密到「每 4 秒 3 次 + 时间随机」 ----
#   老板原话：「游戏里是有 123 切换人的操作，我希望这个操作频繁些，按每 4 秒 3 次的频率切换，
#   时间随机些，这样能更快刷新 UI」。旧口径是 20s 刷一轮 3 连击（0.45s 间隔），
#   即 3 次/20s；新口径 3 次/4s，频率提 5 倍。
#   ★ 只改「多久按一次 + 每次隔多久」，按键序列（1→2→3 循环）、按住时长、
#     飞行中不松 W、边界 guard 中止这些既有行为一个没动。
# ★ force 力刷（定位丢失 / 受阻 / 传送脱困）原走 0.45s 紧凑节奏，F289b 起统一受 UI_REFRESH_CD
#   约束（0.45 < CD → 后两下白按），一轮代价 2.3s，不再为了「快」而打无效键。
UI_REFRESH_JITTER = True        # True=定期刷新用随机节奏（F289）；False=退回 UI_REFRESH_EVERY 固定间隔
UI_REFRESH_PERIOD = 4.0         # 秒：一轮 3 次切换的周期基准（每 4 秒 3 次）
UI_REFRESH_PERIOD_JIT = 0.25    # 周期随机幅度：实际 3.0~5.0s 之间随机
UI_REFRESH_PAUSE_MIN = 1.10     # 秒：轮内两次切换之间的随机下限（F289b：0.90→1.10，必须 > CD）
UI_REFRESH_PAUSE_MAX = 1.45     # 秒：轮内两次切换之间的随机上限（3 次 ≈ 4s 铺满）
UI_REFRESH_SETTLE_MIN = 0.10    # 秒：整轮结束后随机停顿下限
UI_REFRESH_SETTLE_MAX = 0.25    # 秒：整轮结束后随机停顿上限
UI_REFRESH_STEP = 0.20          # 秒：等待分段粒度（保持可中断，不一次 sleep 到底）
UI_REFRESH_GUARD_EVERY = 0.60   # 秒：等待期间多久回查一次 guard（F289b：不再每 0.2s 查，省 read_pos）
UI_REFRESH_LOG_N = 5            # 每 N 轮才打一次常规日志（4s 一轮，避免日志被刷爆）

# ---- v11：两套扫描模式（界面里分成两个功能入口）----
# low   低空扫描：沿用 v9/v10，贴地飞 + 镜头对地，地面精灵/闪光可见（默认）
# high  高空快速全图扫描：不主动压降、不低头、不追蛋，全程高飞只求覆盖效率
SWEEP_MODE = "low"
MODE_NAMES = {"low": "低空扫描", "high": "高空快速全图扫描"}
HIGH_BOOT_LIFT = 2.0         # 秒：高空模式开局补一记爬升，把高度拉离地面
HIGH_LEG_METERS = 700.0      # 高空模式默认单段长度（长航段少换道，覆盖更快）
HIGH_LANE_METERS = 260.0     # 高空模式默认换道距离
HIGH_LEGS = 12               # 高空模式默认航段数

ALT_FLOW_RECORD = False      # True=仅记录地物流速样本（不参与控高，噪声大）
ALT_FLOW_DT = 0.20           # 秒：两帧间隔
ALT_FLOW_TRIES = 3           # 每次采样连续做几次相关，取中位数抗噪
ALT_FLOW_HIST = 20           # 流速历史长度
ALT_FLOW_JSONL = "records/alt_flow.jsonl"   # 采样留档


MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_WHEEL = 0x0800

# F344（2026-12-19）：绝对坐标注入的屏幕安全边距（px）。见 _clamp_abs_pt。
MOUSE_SAFE_MARGIN = 8
CLIENT_SAFE_MARGIN = 8       # 客户区侧边距：拖拽起终点离客户区边缘至少 8px

# ★ F441（2026-12-25 老板「保证起点和终点都在客户区内留 8px……不要触发BUG，
#   也是要通用的修改，在其他PC也能用不出错」）：
#   F344 那层只把**屏幕**落点钳进主屏安全区，挡不住「客户区本身就在屏幕中间」的情况 ——
#   M 地图拖拽的终点是 `客户区坐标 + 位移/0.627`，位移一大就落到客户区外（另一台机器上
#   实测直接把光标甩出游戏窗口，地图还在拖）。这里在 mouse_drag 入口加一层**客户区守门**：
#   起终点先换算成客户区坐标、钳进「客户区内留 8px」，再换回屏幕坐标注入。
#   通用性靠三点：① win_lock 没锁 / 客户区读不到 / 换算抛错 —— 一律原样放行（只退化，不报错）；
#   ② 客户区尺寸按实时 GetClientRect（不假设 1600x900）；③ 客户区比 2*margin 还小时不钳。
CLIENT_DRAG_GUARD = True     # True=拖拽起终点强制留在客户区内（回滚：置 False 即回 F344 行为）


def mouse_wheel(notches, up=False, gap=0.035):
    """滚轮滚动 notches 格（每格 120）；up=True 上滚（M 地图上滚=放大），False 下滚=缩小。"""
    n = abs(int(notches))
    for _ in range(n):
        it = INPUT(type=0)
        it.mi = MOUSEINPUT(0, 0, 120 if up else -120, MOUSEEVENTF_WHEEL, 0, 0)
        _send(it)
        time.sleep(gap)


def _client_guard_pts(x1, y1, x2, y2, margin=None):
    """F441：把**屏幕坐标**的拖拽起终点通用地钳进「游戏客户区内留 margin px」。

    返回 (x1, y1, x2, y2)。任何一步拿不到位（win_lock 没锁、客户区读不到、换算抛错、
    客户区比 2*margin 还小）就原样返回 —— 这一层只做「退化放行」，绝不因为守门本身
    把拖拽搞挂。客户区尺寸取实时 GetClientRect，不写死 1600x900（别的机器/别的分辨率
    同样成立）。
    """
    m = CLIENT_SAFE_MARGIN if margin is None else int(margin)
    try:
        wl = _wl()
        if wl is None:
            return x1, y1, x2, y2
        rect = wl.client_rect()
        if not rect:
            return x1, y1, x2, y2
        _ox, _oy, cw, ch = rect
        if cw <= 2 * m or ch <= 2 * m:
            return x1, y1, x2, y2

        def _fix(sx, sy):
            try:
                cx, cy = wl.to_client(sx, sy)
            except Exception:
                return sx, sy
            cx = min(max(int(round(cx)), m), cw - m)
            cy = min(max(int(round(cy)), m), ch - m)
            try:
                fx, fy = wl.to_screen(cx, cy)
                return int(round(fx)), int(round(fy))
            except Exception:
                return sx, sy

        nx1, ny1 = _fix(x1, y1)
        nx2, ny2 = _fix(x2, y2)
        return nx1, ny1, nx2, ny2
    except Exception:
        return x1, y1, x2, y2


def mouse_drag(x1, y1, x2, y2, steps=16, hold=0.10, client_guard=None):
    """绝对坐标左键拖动（M 地图拖动浏览）。

    F344：起终点先过 _clamp_abs_pt。旧写法把 "客户区坐标 + 负原点" 得到的负屏幕坐标直接
    喂给 _abs_xy，归一化后是负值/回绕值，光标会被甩到屏幕左上角一带 —— 而急停判据认的就是
    左上角，于是脚本自己拖动就把自己判死了（2026-12-19 06:31 那次）。

    F441：再过一层 _client_guard_pts（起终点都留在游戏客户区内留 8px）。F344 只钳屏幕，
    另一台机器上「拖拽终点落到客户区外」照样发生；钳客户区才是根上的约束。
    client_guard=None 用全局开关 CLIENT_DRAG_GUARD；个别需要出客户区拖拽的场景可传 False。
    """
    if (CLIENT_DRAG_GUARD if client_guard is None else bool(client_guard)):
        x1, y1, x2, y2 = _client_guard_pts(x1, y1, x2, y2)
    x1, y1 = _clamp_abs_pt(x1, y1)
    x2, y2 = _clamp_abs_pt(x2, y2)
    ax1, ay1 = _abs_xy(x1, y1)
    it = INPUT(type=0); it.mi = MOUSEINPUT(ax1, ay1, 0, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE, 0, 0)
    _send(it); time.sleep(hold)
    it = INPUT(type=0); it.mi = MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTDOWN, 0, 0)
    _send(it); time.sleep(hold)
    steps = max(2, int(steps))
    for i in range(1, steps + 1):
        x = x1 + (x2 - x1) * i / steps
        y = y1 + (y2 - y1) * i / steps
        ax, ay = _abs_xy(x, y)
        it = INPUT(type=0); it.mi = MOUSEINPUT(ax, ay, 0, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE, 0, 0)
        _send(it)
        time.sleep(0.02)
    time.sleep(hold)
    it = INPUT(type=0); it.mi = MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTUP, 0, 0)
    _send(it)
    time.sleep(0.15)


def _abs_xy(x, y):
    sw, sh = u32.GetSystemMetrics(0), u32.GetSystemMetrics(1)
    ax = int(x * 65535 / max(1, sw - 1))
    ay = int(y * 65535 / max(1, sh - 1))
    return ax, ay


def _clamp_abs_pt(x, y, margin=None):
    """F344：把绝对坐标注入的落点钳进屏幕安全区（距屏幕四边 >= margin px）。

    为什么必须钳：SendInput 的 MOUSEEVENTF_ABSOLUTE 走 0..65535 归一化空间，
    负值/越界值会被系统回绕或截断，实测能把光标甩到屏幕 (0,0) 一带；而急停判据
    `p.x <= 2 and p.y <= 2` 恰恰认的就是左上角，于是「拖拽/定位自己把光标顶到左上角」
    被当成人手急停，直接 os._exit(3) 杀掉整条扫图（2026-12-19 06:31 就是这么死的）。
    钳边从根上不给这个误判机会：光标永远进不了距边 8px 的禁区。
    """
    m = MOUSE_SAFE_MARGIN if margin is None else int(margin)
    try:
        sw, sh = u32.GetSystemMetrics(0), u32.GetSystemMetrics(1)
    except Exception:
        return int(round(x)), int(round(y))
    if sw <= 2 * m or sh <= 2 * m:
        return int(round(x)), int(round(y))
    cx = min(max(int(round(x)), m), sw - 1 - m)
    cy = min(max(int(round(y)), m), sh - 1 - m)
    return cx, cy


def _clamp_client_pt(x, y, margin=None):
    """F344：把客户区坐标钳进「客户区内留 margin 边距」的矩形。读不到客户区时原样返回。"""
    m = CLIENT_SAFE_MARGIN if margin is None else int(margin)
    wl = _wl()
    rect = wl.client_rect() if wl is not None else None
    if not rect:
        return int(round(x)), int(round(y))
    _ox, _oy, cw, ch = rect
    if cw <= 2 * m or ch <= 2 * m:
        return int(round(x)), int(round(y))
    cx = min(max(int(round(x)), m), cw - m)
    cy = min(max(int(round(y)), m), ch - m)
    return cx, cy


def cursor_pos():
    """当前鼠标屏幕坐标。"""
    class _PT(ctypes.Structure):
        _fields_ = [("x", wt.LONG), ("y", wt.LONG)]
    p = _PT()
    u32.GetCursorPos(ctypes.byref(p))
    return int(p.x), int(p.y)


def cursor_to(x, y):
    """只把鼠标移到绝对坐标（不点击）。F344：落点先钳进屏幕安全区。

    滚轮放大/缩小前都靠它把光标压到地图中心（zoom_work → tp_ring6.cursor_center）；
    窗口左边出屏时 rect[0] 为负，这里不钳就会把负坐标灌进归一化空间。
    """
    x, y = _clamp_abs_pt(x, y)
    ax, ay = _abs_xy(x, y)
    it = INPUT(type=0); it.mi = MOUSEINPUT(ax, ay, 0, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE, 0, 0)
    _send(it)
    time.sleep(0.12)


def mouse_click(x, y, hold=0.08, keep=False):
    """绝对坐标左键点击（_shot 抓全屏，其图像坐标即屏幕坐标）。
    keep=False 时点完把鼠标移回原位，避免误触左上角急停。"""
    ox, oy = cursor_pos()
    x, y = _clamp_abs_pt(x, y)          # F344：点击落点同样不许进屏幕死角
    ax, ay = _abs_xy(x, y)
    it = INPUT(type=0); it.mi = MOUSEINPUT(ax, ay, 0, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE, 0, 0)
    _send(it)
    time.sleep(0.15)
    it = INPUT(type=0); it.mi = MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTDOWN, 0, 0)
    _send(it)
    time.sleep(hold)
    it = INPUT(type=0); it.mi = MOUSEINPUT(0, 0, 0, MOUSEEVENTF_LEFTUP, 0, 0)
    _send(it)
    time.sleep(0.12)
    if not keep:
        ox, oy = _clamp_abs_pt(ox, oy)  # F344：恢复原位也要钳，别把光标还原到死角
        bx, by = _abs_xy(ox, oy)
        it = INPUT(type=0); it.mi = MOUSEINPUT(bx, by, 0, MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE, 0, 0)
        _send(it)


# ==================== 窗口锁定下的坐标换算 ====================
# 蔚蓝助手/一条龙的做法：句柄锁一次，客户区每次实时换算，截图只抓客户区。
# 这样窗口被拖到别处、改分辨率、DPI 变化都不会让点击落偏。
LAST_SHOT = None             # 最近一次截图的坐标系快照：{"mode": "screen"/"client", "rect": (x,y,w,h)}
_last_move_check = 0.0


def _wl():
    """取窗口锁定对象；未启用/未安装返回 None（此时全部退回旧的屏幕坐标行为）。"""
    if win_lock is None or not WIN_LOCK:
        return None
    return win_lock.get()


def lock_window(hwnd=None, verbose=True):
    """锁定游戏窗口（句柄锁一次，后续客户区坐标都按它实时换算）。返回 hwnd 或 None。"""
    wl = _wl()
    if wl is None:
        return None
    if not hwnd:
        hwnd = find_hwnd()
    if not hwnd:
        if verbose:
            log("   未找到游戏窗口，窗口锁定跳过（坐标退回全屏体系）")
        return None
    try:
        win_lock.set_logger(log)
    except Exception:
        pass
    # ★★ F286（2026-12-15 老板第 4 项「金色 BOSS 领地到底检测到没有、有没有记录」）：
    #   `boss_escape.set_logger()` 此前**从来没被调用过**（全项目只有 win_lock 注入过日志），
    #   所以 F284 的 P0/P1 判定日志全部走 print 打到 stdout，**一个字都没进运行日志**。
    #   直接后果：老板问"进过金色 BOSS 领地有没有记录"，日志里当然查不到 —— 不是没检测，
    #   是检测结果没被记录下来。这里补上注入，让 P0/P1/近阈值诊断都写进主日志。
    try:
        if boss_escape is not None:
            boss_escape.set_logger(log)
    except Exception:
        pass
    return wl.lock(hwnd, verbose=verbose)


def win_check(force=False):
    """客户区原点漂移检查（拖窗口/改分辨率时自动重标定并记日志）。"""
    global _last_move_check
    wl = _wl()
    if wl is None:
        return None
    now = time.time()
    if not force and now - _last_move_check < WIN_LOCK_CHECK:
        return (0, 0)
    _last_move_check = now
    try:
        return wl.check_move()
    except Exception:
        return None


def cursor_to_client(cx, cy):
    """把鼠标移到客户区坐标处（不点击）。"""
    wl = _wl()
    if wl is None:
        raise RuntimeError("win_lock 未启用，客户区坐标不可用")
    sx, sy = wl.to_screen(cx, cy)
    cursor_to(sx, sy)
    return sx, sy


def mouse_click_client(cx, cy, hold=0.08, keep=False, tries=3, gap=0.15):
    """按客户区坐标点击：窗口拖到哪都换算到当前屏幕位置再点。
    换算前后客户区若在动（拖动中），先等它停稳重试；仍漂移则抛 LockLost(moving_during_click)
    放弃这一下 —— 宁可漏点一次，也绝不把点击送到错的屏幕位置。"""
    wl = _wl()
    if wl is None:
        raise RuntimeError("win_lock 未启用，客户区坐标不可用")
    last = None
    for i in range(max(1, tries)):
        try:
            sx, sy, _rect = wl.to_screen_stable(cx, cy)
            mouse_click(sx, sy, hold=hold, keep=keep)
            return sx, sy
        except LockLost as e:
            if getattr(e, "reason", "") != "moving_during_click":
                raise
            last = e
            if i + 1 < tries:
                log("   窗口正在移动，本次点击作废并等它停稳 (%d/%d)" % (i + 1, tries))
                time.sleep(gap)
    raise last


def mouse_drag_client(x1, y1, x2, y2, steps=16, hold=0.10):
    """按客户区坐标拖动（M 地图拖拽浏览）。"""
    wl = _wl()
    if wl is None:
        raise RuntimeError("win_lock 未启用，客户区坐标不可用")
    # F344：落点钳制在客户区内并留 8px 边距（老板口径）。钳客户区而不是钳屏幕，
    #   因为窗口可能贴边甚至有一部分在屏幕外，只钳屏幕挡不住"客户区边缘 = 屏幕 0,0"。
    x1, y1 = _clamp_client_pt(x1, y1)
    x2, y2 = _clamp_client_pt(x2, y2)
    sx1, sy1, _r1 = wl.to_screen_stable(x1, y1)
    sx2, sy2 = wl.to_screen(x2, y2)
    mouse_drag(sx1, sy1, sx2, sy2, steps=steps, hold=hold)


class CoordSuspect(Exception):
    """坐标系可疑（越界/跨帧尺寸不符/契约缺失）。抛出即禁止点击。"""
    pass


_SPACE_WARNED = [False]


def shot_to_screen(x, y, space=None):
    """把"截图图上量到的坐标"换算成屏幕坐标。

    space="client"：客户区坐标 -> 屏幕坐标，实时读 GetClientRect，不做任何硬编码补偿。
    space="screen"：本来就是屏幕坐标，原样返回。
    space=None  ：兼容旧调用，按 LAST_SHOT.mode 推断（会在日志里提示一次，逐步淘汰）。
    """
    wl = _wl()
    if space == "client":
        if wl is None:
            raise CoordSuspect("space=client 但 win_lock 不可用")
        rect = wl.client_rect()
        if not rect:
            raise CoordSuspect("space=client 但读不到客户区矩形")
        return int(round(x + rect[0])), int(round(y + rect[1]))
    if space == "screen":
        return int(round(x)), int(round(y))
    if not _SPACE_WARNED[0]:
        _SPACE_WARNED[0] = True
        log("   [坐标契约] 有调用方未声明 space，暂按 LAST_SHOT.mode 推断（待迁移）")
    ref = LAST_SHOT or {}
    if ref.get("mode") == "client" and wl is not None:
        return wl.to_screen(x, y)
    corg0 = ref.get("corg")
    if wl is not None and corg0:
        rect = wl.client_rect()
        if rect:
            dx, dy = rect[0] - corg0[0], rect[1] - corg0[1]
            if dx or dy:
                log("   截图后窗口位移 (%+d,%+d)px，坐标已同步修正" % (dx, dy))
                return int(round(x + dx)), int(round(y + dy))
    return int(round(x)), int(round(y))


def click_shot(x, y, hold=0.08, keep=False, space=None, frame_wh=None, tol=2):
    """点击"截图图上量到的坐标"。

    坐标契约：space 声明该坐标属于哪套（新代码必须显式传 "client"）。
    越界 / frame_wh 与实际客户区不符 -> 抛 CoordSuspect，一个像素都不点。
    """
    x, y = float(x), float(y)
    if space == "client" or frame_wh:
        wl = _wl()
        rect = wl.client_rect() if wl is not None else None
        if not rect:
            raise CoordSuspect("无法读取客户区矩形，拒绝点击")
        _, _, cw, ch = rect
        if frame_wh and (abs(int(frame_wh[0]) - cw) > tol or abs(int(frame_wh[1]) - ch) > tol):
            raise CoordSuspect("坐标来自 %s 帧，当前客户区 %dx%d，跨帧不可点"
                               % (tuple(frame_wh), cw, ch))
        if not (0 <= x < cw and 0 <= y < ch):
            raise CoordSuspect("点击点 (%.0f,%.0f) 越出客户区 %dx%d" % (x, y, cw, ch))
    sx, sy = shot_to_screen(x, y, space)
    mouse_click(sx, sy, hold=hold, keep=keep)
    return sx, sy


def shot_client(path):
    """抓客户区存图（图上坐标即客户区坐标），配合 mouse_click_client/click_shot 使用。"""
    return _shot(path, client=True)



# ==================== 窗口 ====================
def find_hwnd(title=GAME_TITLE):
    out = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def cb(h, l):
        if u32.IsWindowVisible(h):
            n = u32.GetWindowTextLengthW(h)
            if n:
                b = ctypes.create_unicode_buffer(n + 1)
                u32.GetWindowTextW(h, b, n + 1)
                if b.value == title:
                    out.append(h)
        return True

    u32.EnumWindows(cb, 0)
    return out[0] if out else None


VK_MENU, KEYEVENTF_KEYUP = 0x12, 0x0002


def activate(hwnd, timeout=4.0):
    if u32.GetForegroundWindow() == hwnd:
        return True
    if u32.IsIconic(hwnd):
        u32.ShowWindowAsync(hwnd, 9); time.sleep(0.4)
    end = time.time() + timeout
    while time.time() < end:
        u32.keybd_event(VK_MENU, 0, 0, 0)
        u32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
        u32.SetForegroundWindow(hwnd); u32.BringWindowToTop(hwnd)
        time.sleep(0.12)
        if u32.GetForegroundWindow() == hwnd:
            return True
    return u32.GetForegroundWindow() == hwnd


# F344（2026-12-19 老板：「只加确认仍是治标；drag_content 里加落点钳边才是根治」）：
#   鼠标左上角急停改为**持续 _PANIC_CORNER_HOLD 秒**才算命中。旧实现 50ms 一碰到就退，
#   于是任何一次把光标顶到 (0,0) 的注入（绝对坐标回绕 / 拖拽贴边）都被误判成人手急停。
#   F10 保持零延迟：救命键不能等。
_PANIC_CORNER_HOLD = 0.4     # s：鼠标左上角必须持续这么久才算急停
_CORNER_SINCE = [0.0]        # 本轮"进入左上角"的起始时刻；0=当前不在左上角


def panic():
    if u32.GetAsyncKeyState(VK["F10"]) & 0x8000:
        _CORNER_SINCE[0] = 0.0
        return "F10"
    p = wt.POINT(); u32.GetCursorPos(ctypes.byref(p))
    if p.x <= 2 and p.y <= 2:
        now = time.time()
        if not _CORNER_SINCE[0]:
            _CORNER_SINCE[0] = now
            return None
        held = now - _CORNER_SINCE[0]
        if held >= _PANIC_CORNER_HOLD:
            return "鼠标左上角(持续%.2fs)" % held
        return None
    _CORNER_SINCE[0] = 0.0
    return None


# ==================== F194/F199：单实例互斥 + F10 急停守护（2026-12-09 老板）====================
# F194 为什么要互斥：同一条命令被重复执行（界面拉起 + 命令行手起 / 看护复活）就会有两个
#   fly_sweep.py 同时跑，两边都在按 W/A/D/SPACE/CTRL、都在发鼠标俯仰，实测三组双进程
#   20:58(88868+107676)、21:01(111268+96356)、21:08(81748+92088)，速度/航向全失真、数据作废。
#   lab/app.py 的 CreateMutexW("Local\\APbetterMap.single") 只管它自己，管不到本文件。
MUTEX_NAME = "Local\\fly_sweep.single"
_PANIC_WATCH = True      # F199：True=起守护线程常驻轮询 F10 / 鼠标左上角
_PANIC_TICK = 0.05       # s：守护线程轮询间隔（50ms，与人手反应同量级）
_LOCK_HANDLE = [None]


def _lock_path():
    try:
        return os.path.join(LOG_DIR, "temp", "launcher.lock")
    except Exception:
        return None


def _write_lock_pid(pid):
    p = _lock_path()
    if not p:
        return
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(str(pid))
    except Exception:
        pass


def _read_lock_pid():
    p = _lock_path()
    try:
        with open(p, encoding="utf-8") as f:
            return (f.read() or "").strip() or "未知"
    except Exception:
        return "未知"


# ==================== F345：拒启记账（父 PID + 当天主日志）2026-12-19 老板 ====================
# 为什么要：2026-12-19 当天 fly_sweep_20261219_*.log 共 598 个，其中 537 个只有一行
#   「已锁定窗口」就结束 —— 因为 log() 是惰性建文件（第一行 log 才 open 新文件），进程先
#   log 一行、再撞 F194 互斥，print 出来的拒启横幅根本进不了那个文件。结果是：谁拉起的、
#   什么时候拉起的、拉起了几次，一条线索都没留下。
#   老板口径（2026-12-19）：「拒启信息写进当天主日志，别再一天爆几百个单行日志；顺手记父
#   进程 PID，把偷偷拉起 fly_sweep 的那个 bat/脚本/看门狗揪出来。」
DAILY_LOG_PREFIX = "fly_sweep_主日志_"


def _daily_main_log_path():
    """当天固定名主日志：LOG_DIR/fly_sweep_主日志_YYYYMMDD.log —— 一天最多一个文件。"""
    try:
        return os.path.join(LOG_DIR, "%s%s.log" % (DAILY_LOG_PREFIX, time.strftime("%Y%m%d")))
    except Exception:
        return None


def daily_log(msg):
    """往当天主日志追加一行（带时间与 PID）。写失败只吞掉，绝不影响主流程。"""
    p = _daily_main_log_path()
    if not p:
        return
    try:
        with open(p, "a", encoding="utf-8") as f:
            f.write("[%s][pid=%d] %s\n" % (time.strftime("%H:%M:%S"), os.getpid(), msg))
    except Exception:
        pass


class _PROCESSENTRY32(ctypes.Structure):
    _fields_ = [("dwSize", ctypes.c_ulong),
                ("cntUsage", ctypes.c_ulong),
                ("th32ProcessID", ctypes.c_ulong),
                ("th32DefaultHeapID", ctypes.c_void_p),
                ("th32ModuleID", ctypes.c_ulong),
                ("cntThreads", ctypes.c_ulong),
                ("th32ParentProcessID", ctypes.c_ulong),
                ("pcPriClassBase", ctypes.c_long),
                ("dwFlags", ctypes.c_ulong),
                ("szExeFile", ctypes.c_wchar * 260)]


def _proc_ppid(pid):
    """PID → 父 PID（toolhelp 快照，不依赖 psutil）。取不到返回 0，绝不抛异常。"""
    try:
        pid = int(pid)
    except Exception:
        return 0
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = ctypes.c_void_p
    k32.CreateToolhelp32Snapshot.argtypes = [ctypes.c_ulong, ctypes.c_ulong]
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    h = k32.CreateToolhelp32Snapshot(0x2, 0)          # TH32CS_SNAPPROCESS
    if not h or h == ctypes.c_void_p(-1).value:
        return 0
    try:
        pe = _PROCESSENTRY32()
        pe.dwSize = ctypes.sizeof(_PROCESSENTRY32)
        if not k32.Process32FirstW(h, ctypes.byref(pe)):
            return 0
        while True:
            if int(pe.th32ProcessID) == pid:
                return int(pe.th32ParentProcessID)
            if not k32.Process32NextW(h, ctypes.byref(pe)):
                return 0
    except Exception:
        return 0
    finally:
        try:
            k32.CloseHandle(ctypes.c_void_p(h))
        except Exception:
            pass


def _proc_image(pid):
    """PID → 可执行名（如 python.exe / pythonw.exe）。取不到返回 "?"。"""
    try:
        pid = int(pid)
    except Exception:
        return "?"
    if pid <= 0:
        return "?"
    h = 0
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        k32.QueryFullProcessImageNameW.restype = ctypes.c_int
        k32.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, ctypes.c_ulong,
                                                   ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_ulong)]
        h = k32.OpenProcess(0x1000, False, pid)      # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return "?"
        buf = ctypes.create_unicode_buffer(1024)
        size = ctypes.c_ulong(1024)
        if k32.QueryFullProcessImageNameW(ctypes.c_void_p(h), 0, buf, ctypes.byref(size)):
            return (buf.value or "").rsplit("\\", 1)[-1] or "?"
        return "?"
    except Exception:
        return "?"
    finally:
        if h:
            try:
                ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(h))
            except Exception:
                pass


def _parent_chain(depth=3):
    """「父 ← 祖父 ← 曾祖」可读串，形如 `cmd.exe(1234) ← python.exe(5678)`。

    这是 F345 的核心取证：拒启时把拉起方一路记到主日志，才查得清那 537 次一闪而过的启动
    到底来自 bat、看门狗、UI，还是别的脚本。
    """
    parts = []
    pid = os.getpid()
    for _ in range(max(1, depth)):
        ppid = _proc_ppid(pid)
        if not ppid:
            break
        parts.append("%s(%d)" % (_proc_image(ppid), ppid))
        if ppid <= 4:                                 # 到 System / 根就停
            break
        pid = ppid
    return " ← ".join(parts) if parts else "未知"


def single_instance_guard():
    """F194：命名互斥。True=本进程独占（顺手把 PID 写进 temp/launcher.lock）；False=已有实例在跑。

    用命名互斥而不是锁文件：进程被强杀/崩溃时系统自动释放内核对象，不会留下幽灵锁；
    launcher.lock 只当"给人看的 PID 便签"，不参与判定。
    """
    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.restype = ctypes.c_void_p
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        h = k32.CreateMutexW(None, 1, MUTEX_NAME)
        err = ctypes.get_last_error()
    except Exception as _e:
        print("[warn] 单实例互斥不可用（%s），按旧行为继续" % _e)
        return True
    if not h:
        print("[warn] CreateMutexW 失败（err=%s），按旧行为继续" % err)
        return True
    if err == 183:                       # ERROR_ALREADY_EXISTS
        # F345：拒启一律记账（当天主日志），把「谁拉起了我」写清楚 —— 不再只 print 到一闪
        # 而过的控制台，也不再新建独立的 fly_sweep_HHMMSS.log 单行文件。
        _holder = _read_lock_pid()
        _chain = _parent_chain()
        _argv = " ".join(sys.argv)
        print("=" * 68)
        print("[拒绝启动] 已经有一个 fly_sweep.py 在跑（持锁 %s）" % _holder)
        print("  本进程 PID %d，拉起者链：%s" % (os.getpid(), _chain))
        print("  两个进程会同时按 W/A/D/SPACE/CTRL 抢输入，速度/航向全失真，跑出来的数据作废。")
        print("  要么等它跑完，要么先在任务管理器结束它；确需强开请加 --force-multi。")
        print("=" * 68)
        daily_log("拒启 | 持锁=%s | 本进程=%d | 拉起者=%s | 命令行=%s"
                  % (_holder, os.getpid(), _chain, _argv))
        return False
    _LOCK_HANDLE[0] = h
    _write_lock_pid(os.getpid())
    # F345：持锁成功也记一行，主日志才有「谁开的这一轮」这个起点，后续拒启行才对照得上。
    try:
        daily_log("持锁 | 本进程=%d | 拉起者=%s | 命令行=%s"
                  % (os.getpid(), _parent_chain(), " ".join(sys.argv)))
    except Exception:
        pass
    import atexit
    atexit.register(release_single_instance)
    return True


def release_single_instance():
    """退出时删 launcher.lock 并显式放掉命名互斥（进程死亡系统也会放，这里只是清痕迹）。"""
    try:
        p = _lock_path()
        if p and os.path.exists(p):
            os.remove(p)
    except Exception:
        pass
    try:
        h = _LOCK_HANDLE[0]
        if h:
            ctypes.WinDLL("kernel32").CloseHandle(ctypes.c_void_p(h))
            _LOCK_HANDLE[0] = None
    except Exception:
        pass


_PANIC_THR = None        # F236：守护线程句柄，供 start_panic_watch 做幂等判定


def start_panic_watch():
    """F199：F10 救命键——独立守护线程 50ms 轮询，命中立刻松键 + 写日志 + 退进程。

    旧实现的 panic() 只挂在约 13 个巡检点上，卡在慢动作/长 sleep/视觉定位阻塞时
    F10 可能十几秒才响应；老板口径「F10 当救命用，随时停止，不然 UI 会和我抢屏幕」。

    F236（2026-12-10 老板「F10 强制关闭没用，脚本还在运转」）：
      ① 幂等——gap_sweep / tp_ring / tp_ring6 / tp_ring_live 等独立入口都会调用本函数，
         若这里不判重，同一进程被调两次就会起两个守护线程（双份轮询、双份松键、双份日志）。
      ② os._exit(3) 跳过 atexit 与 finally，退出前需自己清掉单实例互斥与 launcher.lock。
    """
    global _PANIC_THR
    if not _PANIC_WATCH or u32 is None:
        return _PANIC_THR
    if _PANIC_THR is not None and _PANIC_THR.is_alive():
        return _PANIC_THR            # 已在守护，直接复用，绝不起第二个
    import threading

    def _loop():
        while True:
            try:
                why = panic()
            except Exception:
                why = None
            if why:
                try:
                    release_all()
                except Exception:
                    pass
                try:
                    log("■ 急停命中（%s，守护线程）→ 已松全部按键，进程退出" % why)
                except Exception:
                    print("[急停] %s：已松键退出" % why)
                try:
                    _touch_run_region(force=True, stopped=True)
                except Exception:
                    pass
                # F236：os._exit 跳过 atexit/finally，单实例互斥句柄与 launcher.lock 得自己清，
                #   否则急停后 launcher.lock 残留旧 PID，下次启动的"已在运行"提示会误导排查。
                try:
                    release_single_instance()
                except Exception:
                    pass
                # ★ F351-D1（2026-12-20 老板「fls 锁存要能解锁」）：急停是"这段到此为止"最明确的
                #   信号，但 os._exit 跳过一切 finally，子进程侧根本跑不到解锁逻辑 →
                #   temp/zone_lock.json 会把上一张图的硬锁（rank=4，TTL 900s）留给下一轮，
                #   期间定位只认那张图。12-20 15:05 急停后就是这个现场（锁还写 xysg，人已在 fls）。
                #   所以在这里、在退出前，主动失效锁存。放在 release 之后，确保清理不被锁失败拖住。
                # ★ F354（2026-12-20 老板「C：急停/解锁文案别误导」）：旧文案是「■ 已失效城邦
                #   锁存（zone_lock）：…」，配上 describe 读不出来的 invalidated 现场会打成
                #   「无锁存文件」，读起来像「本来就没锁」。改成明确的动作句：锁已失效 = 我们主动解开。
                try:
                    import zone_lock as _ZL
                    _ZL.invalidate("panic_exit")
                    log("■ 锁已失效，主动解锁（zone_lock·panic_exit）：%s" % _ZL.describe())
                except Exception:
                    pass
                os._exit(3)              # 3 = 急停；界面见非 0 立即收队，不再往下扫
            time.sleep(_PANIC_TICK)

    t = threading.Thread(target=_loop, name="panic-watch", daemon=True)
    t.start()
    _PANIC_THR = t
    return t


# ==================== 坐标 ====================
_token = None


def _cur_region():
    """当前大地图代号（模块级 REGION_CODE 在后段 main 里才可能被 --region 改写）。"""
    try:
        return REGION_CODE or "xysg"
    except Exception:
        return "xysg"


_TP_ZONE_CACHE = {"ts": 0.0, "keys": set()}


def _tp_zone_keys():
    """marks/tp_truth.json 里有底图的区域码（只有这些能被 tp_goto / do_teleport 认出）。"""
    now = time.time()
    if _TP_ZONE_CACHE["keys"] and now - _TP_ZONE_CACHE["ts"] < 60:
        return _TP_ZONE_CACHE["keys"]
    keys = set()
    try:
        tt = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                         "marks", "tp_truth.json"), encoding="utf-8"))
        keys = set((tt.get("maps") or {}).keys())
    except Exception:
        keys = set()
    _TP_ZONE_CACHE.update({"ts": now, "keys": keys})
    return keys


def _live_region(default="fls"):
    """当前真机所在区域码 —— 只给「必须按区域挑底图」的调用点用（F223）。

    2026-12-10 真机事故：Pilot.tp_escape 把 zone 写成常量 "fls"，而当时补扫区域是
    xysg → 配准拿弗利斯底图去匹配新芽山谷小地图，temp\\sift_fls_tpname_* 全是
    inliers=0，紧急传送脱困永远失败，扫图卡在地图边界死循环。

    取法（优先级由高到低，老板口径）：
      ① locate_source.last_local_ok() 的 pos["region"]（视觉定位自己认出来的真值）；
      ② 本模块 _cur_region()（--region 指定的 REGION_CODE）；
      ③ default（"fls"，保持历史行为）。
    返回 (zone, 来源说明)，来源只用于打日志查账。
    """
    known = _tp_zone_keys()
    # ★ F285（2026-12-15）：任务区已明确且视觉报的图与之冲突 → 不跟随视觉。
    #   事故：fls 一键扫荡中视觉定位偶发把 fls 坐标判成 xysg（两图坐标系完全重叠），
    #   脱困取到 zone=xysg → tp_teleport 走 _ensure_zone("xysg") 真的跨区切到
    #   第一张图并传送（日志「[跨区] 已进 xysg 区域图并保持打开」），角色被扔回
    #   第一张地图，fls 扫图再也推进不了（覆盖率卡 62~66%）。
    #   任务区未知（REGION_CODE 空）时保持原视觉优先，不影响 F223 事故场景。
    _task = ""
    try:
        _task = str(REGION_CODE or "").strip()
    except Exception:
        _task = ""
    try:
        import locate_source as _LS
        _lp = _LS.last_local_ok()[0]
        _reg = str((_lp or {}).get("region") or "").strip()
        if _reg and (not known or _reg in known):
            if (not _task) or _reg == _task:
                return _reg, "locate_source.last_local_ok"
            try:
                log("   ⚠ [跨图告警] 视觉定位报 %s，但本任务在 %s → 脱困/传送按任务区走"
                    % (_reg, _task))
            except Exception:
                pass
    except Exception:
        pass
    try:
        _reg = str((_task or _cur_region()) or "").strip()
        if _reg and (not known or _reg in known):
            return _reg, ("REGION_CODE" if _task else "_cur_region")
    except Exception:
        pass
    return default, "默认兜底"


def local_state():
    """内置状态源（★ 2026-12-08 替代 8765 的 /api/state，老板铁律 REQUIREMENTS 〇I）。

    返回字段与旧 AP 接口一致，历史调用点无需改动：
        x, y, heading, fix, state, t, region, map_ready, source
    坐标取助手自有视觉定位的**最近一次解**（locate_source.last_local_ok），不主动跑 SIFT、
    不发任何 HTTP、不依赖 APbetterMap 进程是否在跑。
    """
    d = {"x": None, "y": None, "heading": None, "fix": False,
         "state": "本地视觉定位未出解", "t": time.time(),
         "region": _cur_region(), "map_ready": True, "source": "local"}
    try:
        import locate_source as _LS
        lp, age = _LS.last_local_ok()
        if lp and lp.get("x") is not None and lp.get("y") is not None:
            d.update({"x": lp.get("x"), "y": lp.get("y"),
                      "heading": lp.get("heading"), "fix": True,
                      "state": "本地视觉定位（%.0fs 前）" % float(age or 0.0),
                      "t": time.time() - float(age or 0.0)})
            # F223：视觉定位自己认得区域就跟着它走（--region 与真机不一致时不至于两套口径）
            _lpreg = str(lp.get("region") or "").strip()
            if _lpreg:
                d["region"] = _lpreg
        else:
            try:
                d["state"] = "本地视觉定位未出解（%s）" % (_LS.status_text(),)
            except Exception:
                pass
    except Exception as _e:
        d["state"] = "本地定位链路不可用（%r）" % (_e,)
    _note_state(d)
    return d


def ap_state():
    """★ 历史函数名保留（全脚本几十处调用），实现已内置化。

    2026-12-08 老板铁律：**禁止访问 http://127.0.0.1:8765/api/state**，禁止为了取坐标
    去开 APbetterMap。这里直接返回内置本地状态，调用点行为不变但不再有任何外部依赖。
    """
    return local_state()


def _sweep_day_probe(region=None):
    """F286（2026-12-15 老板第 1 项）：扫图日只读探针，返回 dict 真实日界读数。

    ★ 为什么改：启动日志「扫图日自检」与真机日界对不上，12-15 04:14 启动时报
      ``内置 day=2026-12-14 今日已扫 0.0%``，可同时刻 marks/explore_live.json 已是 day=2026-12-15、
      黄层有 1972 格。两个口径都错在同一个地方——读的是"内置内核存档"，不是"真机日界"：
        ① day 取 mapcore/data/user.json 的 sweep.day：那是 AP 内核存档里的旧值
           （同日 user.json 的 explore_day 更是 2026-12-08，早已过期），
           而真实日界与 embed_map.DAY_CUT_HOUR=4 一致，由助手自己的 explore_live.json 维护。
        ② 今日已扫取 data/explored/<region>.png 全画布均值：分母含红线外海面与不可达区，
           真机 1972 格黄层在这里读成 0.0%，读数没有意义。
    修法：
      · day 用真实日界 ``now-4h`` 的日期（与 embed_map._game_day 同口径，不 import 以免循环依赖）；
      · 今日已扫改读助手自己的黄层 marks/explore_live.json，**只在其中 day 与真实日界一致时才计**，
        格数按位图 popcount 实算，占比以整张画布格数（262144 = 512×512）为分母；
      · 内置内核 day 原样带出，并标注是否过期（只作对照，不参与任何判定）。
    返回 dict：real_day / live_day / live_cells / live_frac / live_age / core_day / core_stale
    """
    import json as _json
    import base64 as _b64
    import zlib as _zlib
    import datetime as _dt
    region = region or _cur_region()
    # ---- ① 真实日界：与 embed_map.DAY_CUT_HOUR 一致的 04:00 分界 ----
    try:
        today = (_dt.datetime.now() - _dt.timedelta(hours=4)).strftime("%Y-%m-%d")
    except Exception:
        today = None
    out = {"real_day": today, "live_day": None, "live_cells": None, "live_frac": None,
           "live_age": None, "core_day": None, "core_stale": None}
    # ---- ② 今日黄层：助手自己的 explore_live.json（日界与格数都在这里） ----
    try:
        lp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "marks", "explore_live.json")
        with open(lp, "r", encoding="utf-8") as f:
            lv = _json.load(f)
        out["live_day"] = lv.get("day")
        out["live_age"] = lv.get("t")
        enc = ((lv.get("regions") or {}).get(region))
        if enc:
            raw = _zlib.decompress(_b64.b64decode(enc))
            total = len(raw) * 8
            n = 0
            for _b in raw:
                n += bin(_b).count("1") if _b else 0
            out["live_cells"] = n
            out["live_frac"] = (float(n) / float(total)) if total else None
    except Exception:
        pass
    # ---- ③ 内置内核存档 day 只作对照 ----
    try:
        with open(os.path.join(_mh.MAP_DATA, "user.json"), "r", encoding="utf-8") as f:
            data = _json.load(f)
        out["core_day"] = (data.get("sweep") or {}).get("day")
    except Exception:
        out["core_day"] = None
    if today and out["core_day"]:
        try:
            _d0 = _dt.datetime.strptime(str(out["core_day"])[:10], "%Y-%m-%d")
            _d1 = _dt.datetime.strptime(today, "%Y-%m-%d")
            out["core_stale"] = int((_d1 - _d0).days)
        except Exception:
            out["core_stale"] = None
    return out


# ==================== AP 视觉状态（v20：修"开图就判 MAP 丢"的误判） ====================
# 老板 2026-12-06 口径：APbetterMap 一直在跑，127.0.0.1:8765 一直通，没有"丢了/连不上"这回事。
#   开 M 图、读图、进菜单时小地图被盖住，AP 必然报"小地图不可见/搜索中"(fix=False)，
#   但它的 x/y 仍是最后一次真值、t 是那一刻的时间戳。旧代码把 fix=False 一律当"拿不到坐标"，
#   上层再翻译成"MAP 丢了"——纯误判。这里把它分成三种状态，别再无脑喊丢。
VISION_LIVE, VISION_BLIND, VISION_LOST = "LIVE", "BLIND", "LOST"
VISION_STALE_S = 12.0     # 最后真值超过这个年龄，才允许怀疑"真丢"（原 6.0：AP 宽搜一轮常 5~15s，6s 就把有效信息判成 LOST）
VISION_WAIT_S = 6.0       # 判盲后等小地图回来的兜底上限（2026-12-08：9.0 → 6.0；正常路径已由界面判定快退在 1~2s 内解决，此值只兜认不出界面的情况）

VISION = {"mode": VISION_LIVE, "why": "", "age": 0.0, "x": None, "y": None, "state": None}


def _note_state(d):
    """把一次 /api/state 归类成 LIVE / BLIND / LOST，写进 VISION。"""
    now = time.time()
    t = d.get("t")
    age = 0.0 if not isinstance(t, (int, float)) else max(0.0, now - float(t))
    x, y = d.get("x"), d.get("y")
    st = d.get("state")
    if d.get("fix") and x is not None and y is not None:
        mode, why = VISION_LIVE, "已定位"
    elif x is not None and y is not None and d.get("map_ready", True) and age <= VISION_STALE_S:
        mode = VISION_BLIND
        why = "小地图被遮（%s），坐标是 %.1fs 前的真值" % (st or "无状态", age)
    else:
        mode = VISION_LOST
        why = "真丢坐标（map_ready=%s，最后状态 %s，年龄 %.1fs）" % (d.get("map_ready"), st, age)
    VISION.update({"mode": mode, "why": why, "age": age, "x": x, "y": y, "state": st})
    return mode


def ap_vision(refresh=True):
    """返回 (mode, why)。LIVE=正常 / BLIND=暂盲（坐标仍有最后真值）/ LOST=真丢。

    ★ 2026-12-08 内置化：数据源就是助手自有定位（local_state），没有任何外部接口可"不通"。
    """
    if refresh:
        try:
            ap_state()        # 内置状态源（已无 HTTP，恒不抛网络异常）
        except Exception as e:
            if _local_pos() is not None:
                return VISION["mode"], VISION["why"]
            VISION.update({"mode": VISION_LOST,
                           "why": "本地定位链路异常且未出坐标（%r）" % (e,)})
    return VISION["mode"], VISION["why"]


def vision_wait(seconds=VISION_WAIT_S, what="小地图", fix_ui=False):
    """暂盲时等小地图回来；fix_ui=True 时先认界面、对症退一层，正常 1~2s 内恢复。

    2026-12-08 老板口径：小地图消失的绝大多数原因就是「进了 ESC 界面」或「大地图开着」，
    这时候纯等待没有意义 —— 界面不退出，小地图永远不会自己回来，只能空耗到上限。
    所以快路径是「认界面 → 对症退出 → 短复查」，而不是「盲等 N 秒再认为失败」。

      bigmap  → 按 M 关图（ESC 会弹菜单，越退越远）
      menu    → 按 ESC 回世界
      panel   → 按 ESC 收一层
      world   → 不动，只是渲染没跟上，短等即可
      unknown → 不按键（禁止盲连按 ESC，见 aa_ui 注释）

    返回 True=已恢复 LIVE / False=仍不是 LIVE。
    """
    t0 = time.time()
    if fix_ui:
        try:
            import aa_ui as _aa
            pr = _aa.probe(tag="vw")
            scene = pr.get("scene") or "unknown"
            log("   暂盲先认界面：%s" % _aa.brief(pr))
            if scene == "bigmap":
                log("   在大地图 → 按 M 关图")
                _aa._press(_aa.VK_M, 0.5)
            elif scene == "menu":
                log("   在主页面 → 按 ESC 回世界")
                _aa._press(_aa.ESC, 0.5)
            elif scene == "panel":
                log("   在覆盖面板 → 按 ESC 收一层")
                _aa._press(_aa.ESC, 0.5)
            elif scene == "world":
                log("   已在世界界面，只等渲染跟上")
            else:
                log("   认不出界面 → 不按键，保守等待")
        except Exception as e:
            log("   [vision_wait] 界面判定不可用：%r → 回退纯等待" % e)
        # 短复查窗口：一次对症退出后，小地图通常 1s 内就回来，不必吃满上限
        while time.time() - t0 < 2.2:
            time.sleep(0.3)
            mode, _why = ap_vision()
            if mode == VISION_LIVE:
                log("   小地图已恢复（%.1fs）" % (time.time() - t0))
                return True
        remain = max(0.0, float(seconds) - (time.time() - t0))
        log("   界面已处理但小地图仍未回 → 继续等，剩余最多 %.1fs" % remain)
    else:
        remain = float(seconds)
        log("   AP 暂盲（%s）→ 等%s回来，最多 %.1fs" % (VISION["why"], what, remain))
    end = time.time() + remain
    while time.time() < end:
        time.sleep(0.35)
        mode, _why = ap_vision()
        if mode == VISION_LIVE:
            log("   AP 恢复：已定位")
            return True
    log("   AP 仍暂盲：%s（不是 MAP 丢，也不是连不上）" % VISION["why"])
    return False


class Pos:
    __slots__ = ("x", "y", "h", "stale", "age", "state")

    def __init__(self, x, y, h=0.0, stale=False, age=0.0, state=None):
        self.x, self.y, self.h = x, y, h
        self.stale, self.age, self.state = bool(stale), float(age), state

    def fresh(self, max_age=1.0):
        """实时坐标才算 fresh；暂盲继承来的旧值不算，别拿它当"现在的位置"。"""
        return (not self.stale) and self.age <= float(max_age)

    def dist(self, o):
        return math.hypot(self.x - o.x, self.y - o.y)

    def __repr__(self):
        return "(%.0f,%.0f h=%.0f)" % (self.x, self.y, self.h)


_LAST_HEADING = [None]           # 最近一次 AP 读到的朝向（deg）。小地图判界需要它剔除本机箭头、收窄内圈

# ==================== 定位源（2026-12-08：接助手自有定位，不再硬绑 8765）====================
# 老板口径：AP 的定位能力已经收进助手（locate_source.py）。8765 只是「AP 正好在跑」时的首选源，
#   不是取坐标的必需品——助手自己有小地图 SIFT + 朝向的本地链路（locate_source / heading_local）。
#   旧代码 read_pos 只读 8765，AP 不在就打印「APbetterMap 未定位，退出」，
#   把「没开 AP」错报成「没法定位」，导致 UI 点了开始也不起飞。本次按此修掉。
# ★ 2026-12-08 内置化（老板铁律）：助手只有一条定位路——内置小地图视觉（locate_source）。
#   已删除 _AP_DOWN / _AP_DOWN_TTL 这套"撞 8765 失败后退避"的旧状态机：没有外部接口可撞了。
LOCAL_SRC = [None]               # 最近一次坐标来源（恒为 local / 空）


# ★ F340（2026-12-19 老板）：「大地图开着 → 定位暂停，脚本不按 M、不 Esc、不扰动、
#   不脱困、不传送，只空转等」。
#   定位源头已经硬门（locate_source.read_local 抓帧后先判大地图，开着就返回 None、
#   不写 live_pos）。这里负责让所有上层消费者认出「这是主动暂停，不是定位丢失」——
#   否则老的失锁自愈会把大地图当成「洞内/界面残留」，主动 to_world 关图、转视角、
#   推方向键，甚至脱困传送，正好是老板明令禁止的那几个动作。
def _bigmap_pause():
    """大地图开着 → 返回拒因文本（调用方必须静默跳过，不许当失锁）；否则 None。"""
    try:
        import locate_source as _LS
        _fn = getattr(_LS, "bigmap_reason", None)
        return _fn() if _fn is not None else None
    except Exception:
        return None


def _local_pos():
    """助手自有定位（locate_source.get_pos：AP 优先 → 本地小地图视觉兜底）。

    返回 Pos（实时、stale=False）或 None。本地刚出过坐标但被节流时，退回 60s 内的最近真值
    并标 stale=True —— 调用方用 pos.fresh() 区分，不会拿旧值当现在的位置。
    """
    try:
        import locate_source as LS
    except Exception as e:
        log("   [定位] 本地链路不可用：%r" % (e,))
        return None
    d, via_stale = None, False
    # 直接走本地纯视觉（read_local）：AP 的优先级由 read_pos 主循环负责，
    # 这里再探一次 8765 只会白等 1.5s 超时。
    _fn = None
    try:
        _fn = getattr(LS, "read_local", None)
        d = _fn() if _fn is not None else LS.get_pos(allow_local=True)
    except Exception as e:
        log("   [定位] 本地链路异常：%r" % (e,))
    if not d:
        # ★ F340（2026-12-19 老板）：大地图开着 → 定位是被**主动暂停**的，不是丢失。
        #   直接返回 None，不打「本地视觉未出坐标」，更不能退 2s/60s 旧值 ——
        #   退旧值等于拿大地图污染前的坐标继续飞，人不动脚本以为在动。
        _bwhy = _bigmap_pause()
        if _bwhy:
            return None
        # ★ 2026-12-08：read_local 自带 1.5s 节流门（LOCAL_MIN_INTERVAL），同一进程里
        #   只要别处刚调过一次（闪光采样、失锁兜底、ap_vision…），这里就会被直接拒成 None。
        #   实测后果：拉网主循环成片打印"定位丢失，暂停重试"，整轮扫图空转。
        #   主循环是权威取位方，所以这里用 force 抢一次，别把"被节流"当成"定位失败"。
        try:
            if _fn is not None:
                d = _fn(force=True)
        except Exception as e:
            log("   [定位] 本地链路 force 取位异常：%r" % (e,))
    if not d:
        lp, age = None, None
        try:
            lp, age = LS.last_local_ok()
        except Exception:
            pass
        if lp and age is not None and age <= 2.0:
            # 2s 内刚算过（SIFT 单次约 2~2.6s）：直接复用作实时值，别让节流把高频取位打成 None
            d = lp
        elif lp and age is not None and age <= 60.0:
            d, via_stale = lp, True
        else:
            try:
                log("   [定位] 本地视觉未出坐标（%s）" % (LS.status_text(),))
            except Exception:
                pass
    if not d or d.get("x") is None or d.get("y") is None:
        return None
    _hd = d.get("heading")
    if _hd is None:
        _hd = _LAST_HEADING[0] if _LAST_HEADING[0] is not None else 0.0
    else:
        _LAST_HEADING[0] = float(_hd)
    LOCAL_SRC[0] = d.get("source") or "local"
    VISION.update({"mode": VISION_LIVE,
                   "why": "本地视觉定位（%s%s）" % (d.get("map_name") or "-",
                                                  "，旧值 %.0fs" % age if via_stale else ""),
                   "age": 0.0, "x": float(d["x"]), "y": float(d["y"]), "state": None})
    return Pos(float(d["x"]), float(d["y"]), float(_hd), stale=via_stale,
               age=0.0 if not via_stale else float(age), state=None)


# ---------------- F160：定位丢失主动恢复（老板 2026-12-09「这东西能改善吗」） ----------------
_LOSE = {"t0": 0.0, "n": 0}


def _lose_stir(p):
    """定位丢失时主动制造画面变化（★F337 老板 2026-12-18「就小浮动动一动」）。

    为什么：内置模板匹配（日志里的 `Tracker=搜索中 / 内置模板匹配未出坐标`）在**画面完全
    静止**时会一直搜不到；老板日志 01:17:34→01:19:31 就是这么空转 117s、锚龄 65s→122s。

    ★F337 纠正两个历史病灶（这就是"定位丢失改了很多次仍没真解决"的代码级根因）：
      ① 旧版靠 `p.pitch(±90)` 换帧 —— F167 锁视角（2026-12-09）之后 `pitch()` 非 force
         直接 return，扰动里"转视角"这半边一直是空转的，实际只剩一个 W 短推。
         → 改用 `mouse_move()` 做**水平转视角**（锁视角只管垂直，水平方向不受限）。
      ② 旧版只推 W。贴界/顶墙/洞里推 W 位移≈0，画面照样静止，等于没扰动。
         → 按 W→S→A→D 轮换方向；贴界（HARD）只用 S 后退，不往红线外顶。
    刻意不碰 pitch、不调 turn_to、不改 bound_stops，避免污染航向学习与贴界计数。
    """
    hard = False
    try:
        hard = (p.mm_state()[0] == "HARD")
    except Exception:
        pass
    # ① 水平转视角换帧：左右各一次（转回来，视角基准与原来一致）
    # ★不能转回原位（同上）：正反各转一次＝读完还是那张静止画面。单向净旋转 + 奇偶交替。
    _yaw = int(LOSE_STIR_YAW if (_LOSE["n"] % 2) else -LOSE_STIR_YAW)
    try:
        mouse_move(_yaw)
        time.sleep(0.15)
    except Exception:
        pass
    # ② 方向键短脉冲：方向轮换，不往同一面墙连续顶
    dirs = ("S",) if hard else LOSE_STIR_DIRS
    _i0 = _LOSE["n"] % len(LOSE_STIR_DIRS)
    _acts = []
    for _k in range(LOSE_STIR_TRIES):
        d = dirs[(_i0 + _k) % len(dirs)]
        try:
            p._hold(VK[d], LOSE_STIR_WALK)
            _acts.append(d)
        except Exception:
            continue
        try:
            if read_pos(timeout=1.0) is not None:
                break
        except Exception:
            pass
    log("   ↻ 定位丢失扰动：水平转视角 %+dpx｜按键 %s｜%s"
        % (_yaw, "+".join(_acts) or "-", "贴界只后退" if hard else "W/S/A/D 轮换"))


def _lose_done(el, tag=""):
    if _LOSE["n"] > 1:
        log("   ✔ 定位恢复（丢 %.1fs / 重试 %d 次%s）"
            % (el, _LOSE["n"], (" / " + tag) if tag else ""))
    _LOSE.update(t0=0.0, n=0)


def lose_recover(p, tag=""):
    """定位丢失的一次恢复尝试（F160）。返回位置对象；仍没定位就返回 None（调用方 continue）。

    分级（越往后动作越重，宁可折腾也不让整轮停在原地反复打印同一句）：
      ① 第 1~2 次：静等 LOSE_WAIT，给模板匹配一次机会，不折腾角色；
      ② 累计 > LOSE_STIR_AT：主动扰动画面（短脉冲 + 转视角），破"画面静止 → 搜不到"死锁；
      ③ 累计 > LOSE_UI_AT：切人刷新 UI（refresh_ui force），强制世界/小地图重出；
      ④ 累计 > LOSE_ESC_AT：地形脱困（terrain_escape），再不行才轮到传送兜底。
    """
    now = time.time()
    if _LOSE["t0"] <= 0.0 or (now - _LOSE["t0"]) > LOSE_RESET_SEC:
        _LOSE.update(t0=now, n=0)
    _LOSE["n"] += 1
    el = now - _LOSE["t0"]

    pos = read_pos(timeout=2.0)
    if pos is not None:
        _lose_done(el, tag)
        return pos

    if _LOSE["n"] <= LOSE_QUIET_N and el < LOSE_STIR_AT:
        log("   定位丢失，暂停重试（第%d次 / 累计 %.0fs：先静等 %.1fs）"
            % (_LOSE["n"], el, LOSE_WAIT))
        time.sleep(LOSE_WAIT)
    elif el < LOSE_UI_AT:
        log("   ↻ 定位丢失 %.0fs → 主动扰动画面（水平转视角 %dpx + %s 短推 %.2fs，方向轮换）"
            % (el, LOSE_STIR_YAW, "/".join(LOSE_STIR_DIRS), LOSE_STIR_WALK))
        _lose_stir(p)
        time.sleep(1.2)
    elif el < LOSE_ESC_AT:
        log("   ↻ 定位丢失 %.0fs → 切人刷新 UI 强刷" % el)
        try:
            refresh_ui("定位丢失", force=True)
        except Exception as e:
            log("   （刷新异常，继续等定位：%s）" % e)
        time.sleep(1.0)
    else:
        log("   ↻ 定位丢失 %.0fs → 地形脱困" % el)
        try:
            p.terrain_escape("定位丢失超时")
        except Exception as e:
            log("   （脱困异常：%s）" % e)

    pos = read_pos(timeout=2.5)
    if pos is not None:
        _lose_done(el, tag)
    return pos


def read_pos(timeout=3.0, allow_stale=False):
    """读坐标 —— 只有一条路：助手自有视觉定位（★ 2026-12-08 内置化，不再问 8765）。

    老板铁律（REQUIREMENTS 〇I）：地图与定位都已集成在助手本体，禁止为了取坐标去
    探测/启动 APbetterMap，也禁止访问 127.0.0.1:8765。历史版本这里是"先撞 AP 接口、
    失败再落本地"，那条分支已整段删除。

    allow_stale=True 时允许返回带 stale 标记的旧解，调用方必须用 pos.fresh() 区分。
    """
    end = time.time() + timeout
    while time.time() < end:
        lp = _local_pos()
        if lp is not None:
            return lp if (not lp.stale or allow_stale) else None
        time.sleep(0.13)
    return None


def pos_soft(timeout=2.0, wait=None, allow_stale_use=True, tag="取位"):
    """抗失锁取位：先读实时；读不到就认界面、对症退出，再读。

    返回 Pos 或 None。可能带 stale=True（暂盲旧值），调用方负责判 pos.fresh() 再决定
    "能不能用它判到达/判撞墙"。这是"断开后人物行动"的统一入口：
      1) read_pos 实时（LIVE）
      2) 暂盲（BLIND）→ vision_wait(fix_ui=True)：先认是大地图还是 ESC 界面，对症退一层
      3) 仍盲 → 返回 stale 值让上层减速/停推，别整格判失败
      4) 真丢（LOST）→ 只再等一轮，绝不在这里乱按键

    2026-12-08 口径变更：早期注释担心"老板自己开着大地图时被擅自关掉"，所以这里禁止动界面，
    结果是小地图不回就干等满 9s。老板否定这个做法：需要小地图的时候本来就该把它退出来，
    自动化运行期间不存在"老板正开着大地图"的并发场景，所以这里改为主动认界面 + 对症退出
    （bigmap→M / menu、panel→ESC / unknown→不动），正常 1~2s 完成。
    """
    w = VISION_WAIT_S if wait is None else float(wait)
    pos = read_pos(timeout=timeout, allow_stale=allow_stale_use)
    if pos is not None and pos.fresh(2.0):
        return pos
    mode, why = ap_vision()
    if mode == VISION_BLIND:
        vision_wait(w, what="%s的小地图" % tag, fix_ui=True)
        p2 = read_pos(timeout=timeout, allow_stale=allow_stale_use)
        return p2 if p2 is not None else pos
    if pos is not None:
        return pos
    log("   %s：AP 真丢（%s）→ 再等一轮，不动界面" % (tag, why))
    vision_wait(max(3.0, w * 0.5), what="重新定位")
    return read_pos(timeout=timeout, allow_stale=allow_stale_use)


_nodes_cache = None


def tp_nodes():
    """读 node_plan.py 生成的传送点/区块清单，返回节点列表（含 BOSS 点）。"""
    global _nodes_cache
    if _nodes_cache is None:
        try:
            d = json.load(open(NODES_JSON, encoding="utf-8"))
            _nodes_cache = d.get("nodes") or []
        except Exception:
            _nodes_cache = []
    return _nodes_cache


def boss_points():
    """区域 BOSS 圈清单（金色世界 BOSS／红色首领），来自 marks/boss_<区域>.json。

    F168：以前只返回 nodes_<区域>.json 里 type==boss 的那几个点，而那份清单是"能传送的
    节点"，FLS 区 12 个 BOSS 只落了 4 个、金色世界 BOSS 更是漏掉（阿玛尔蒂亚在、柯瑞夏不在），
    所以贴地飞过金色 BOSS 区域毫无反应。现在改用 POI 直出的完整 BOSS 表，文件缺失才退回旧逻辑。
    """
    if boss_guard is not None:
        try:
            zs = boss_guard.zones(REC_KEY)
            if zs:
                return zs
        except Exception:
            pass
    return [n for n in tp_nodes() if n.get("type") == "boss"]


def _pt_xy(pt):
    """统一取 (x, y)：兼容 Pos 对象与 (x, y) 元组/列表。"""
    if pt is None:
        return None
    try:
        return float(pt.x), float(pt.y)
    except Exception:
        try:
            return float(pt[0]), float(pt[1])
        except Exception:
            return None


def in_boss_zone(pt, r=None, kind=None):
    """是否在 BOSS 圈内（区内任何主动下降都可能"免费触发战斗"）。

    F168：半径改为按清单逐点取值（金色 300m／红色 200m），kind 可只判某类。
    """
    xy = _pt_xy(pt)
    if xy is None:
        return False
    px, py = xy
    for n in boss_points():
        if kind and (n.get("kind") or "red") != kind:
            continue
        _r = float(n.get("r") or r or BOSS_ZONE_R)
        if r:
            _r = max(_r, float(r))
        if math.hypot(n["x"] - px, n["y"] - py) <= _r:
            return True
    return False


def in_gold_zone(pt, pad=0.0):
    """是否在金色世界 BOSS 圈（+pad **米**余量）内。金圈＝贴地必被卷入战斗的区域。

    ★F262：pad 是米，必须 _cv() 换成画布再和画布半径相加（旧版直接加裸数字，120m 变 31m）。
    """
    xy = _pt_xy(pt)
    if xy is None:
        return False
    px, py = xy
    _pad = _cv(pad) if pad else 0.0
    for n in boss_points():
        if (n.get("kind") or "") != "gold":
            continue
        if math.hypot(n["x"] - px, n["y"] - py) <= float(n.get("r") or BOSS_ZONE_R) + _pad:
            return True
    return False


def gold_ahead(pt, ahead=GOLD_LIFT_AHEAD):
    """距最近金色 BOSS 圈不足 ahead **米** → 返回该圈（该抬升、禁降）。★F262：ahead 按米换算。"""
    xy = _pt_xy(pt)
    if xy is None:
        return None
    px, py = xy
    best, bd = None, _cv(ahead)
    for n in boss_points():
        if (n.get("kind") or "") != "gold":
            continue
        d = math.hypot(n["x"] - px, n["y"] - py) - float(n.get("r") or BOSS_ZONE_R)
        if d <= bd:
            best, bd = n, d
    return best


def no_descend(pt):
    """任何主动下降（CTRL）前的统一闸门（F168 + F239）。

    四档覆盖：
      ① 禁飞区（F239，不可飞地形如 xysg 中心漩涡）内 → 禁降（掉进去就出不来）；
      ② 任一 BOSS 圈内（金 300画布≈77m／红 200画布≈51m）→ 禁降；
      ③ 金色 BOSS 圈外 GOLD_NO_DESC_PAD（F388-B 起 30m，原 120m）内 → 禁降（贴圈边落地一样会被拉进战斗）；
      ④ 其余放行。
    ★F262：③ 的 pad 已按米换算（旧版 120m 实际只当 31m 用，圈边压降压根拦不住）。
    ★F388-B（2026-12-23 老板 B 项）：120m → 30m。老板质疑「BOSS 圈就一点点大，出了圈
    还不让降」；实测 44 次压降被拦里 33 次发生在巨刺凶鸟附近、且多压在圈边外那一大圈上，
    缓冲带收到 30m 后圈外可压降，贴圈禁降的红线不动。
    """
    if in_nofly_zone(pt):
        return True
    if in_boss_zone(pt):
        return True
    if in_gold_zone(pt, pad=GOLD_NO_DESC_PAD):
        return True
    # ★F262：飞行中实时判定到"正在 BOSS 圈里"也一律禁降（段起判据之外的第二道闸）
    try:
        _xy = _pt_xy(pt)
        if _xy is not None and boss_in_zone_now(_xy[0], _xy[1]):
            return True
    except Exception:
        pass
    return False


def gold_turn_advice(pt, axis, leg):
    """航线要切进金色 BOSS 圈时给出的改向建议：(turn_deg, zone)。"""
    if not GOLD_AVOID or boss_guard is None:
        return 0.0, None
    xy = _pt_xy(pt)
    if xy is None:
        return 0.0, None
    try:
        return boss_guard.gold_turn(xy[0], xy[1], axis, leg, region=REC_KEY, pad=GOLD_PAD)
    except Exception:
        return 0.0, None


def red_turn_advice(pt, axis, leg):
    """F191-D：航线要切进红色首领圈时给出的改向建议：(turn_deg, zone)。

    与金色同一套切线几何，余量更小、允许拐得更急。**调用方必须保证金色优先**：
    两个角度直接相加会把航向拧成锯齿，反而在圈边来回蹭。
    """
    if not RED_AVOID or boss_guard is None:
        return 0.0, None
    xy = _pt_xy(pt)
    if xy is None:
        return 0.0, None
    try:
        return boss_guard.red_turn(xy[0], xy[1], axis, leg, region=REC_KEY, pad=RED_PAD)
    except Exception:
        return 0.0, None


def _nf_throttle(key, msg, cool=None):
    """F239：禁飞区日志节流（同一圈同一动作 cool 秒内只打一条）。"""
    now = time.time()
    k = str(key)
    if now - _NF_LOG_T.get(k, 0.0) < float(NOFLY_LOG_COOL if cool is None else cool):
        return False
    _NF_LOG_T[k] = now
    log(msg)
    return True


def in_nofly_zone(pt, pad=0.0):
    """F239：点是否落在禁飞区（不可飞地形，如 xysg 中心蓝色漩涡）内。

    ★ F259 单位修正：nofly_zone 的圈半径/坐标全是**画布单位**（0..8192），pad 按米传入，
      这里统一换算成画布单位再比较。旧代码直接把"米"加在画布单位半径上
      （NOFLY_PAD=40 米实际只加了 40 画布单位 ≈ 10m），安全余量一直偏小 4 倍。
    """
    if not NOFLY_ENABLE or nofly_zone is None:
        return False
    try:
        return nofly_zone.hit(pt, region=REC_KEY, pad=_nofly_pad_px(pad)) is not None
    except Exception:
        return False


def nofly_turn_advice(pt, axis, leg):
    """F239：航线要切进禁飞区时给出的改向建议：(turn_deg, zone)。

    与 gold_turn_advice / red_turn_advice 同签名，便于在主循环同一位置裁决。

    ★ F259 单位修正（老板 2026-12-13「为什么一直往中心打转」）：
      nofly_zone.turn() 内部全程用画布单位（点、圈半径、航段长度 leg 必须同单位）。
      旧代码把"米"的 leg 原样传进去 —— leg_m=400 米被当成 400 画布单位（≈102m），
      提前量缩水到 1/4，等发现要撞圈已经贴脸，只能靠 NOFLY_TURN_MAX=100° 硬掰。
      实测日志里 -88° / -100° 的偏转就是这种"贴脸才拐"的产物，再叠加 axis 写回段基准
      → 沿圈边界反复切向。这里把 leg 按 m/px 换成画布单位，提前量恢复真实值。
    """
    if not NOFLY_ENABLE or nofly_zone is None:
        return 0.0, None
    xy = _pt_xy(pt)
    if xy is None:
        return 0.0, None
    try:
        _leg_px = float(leg or 0.0) / M_PER_PX
        _td, _tt, _tz = nofly_zone.turn(xy[0], xy[1], axis, _leg_px, region=REC_KEY,
                                        pad=_nofly_pad_px(NOFLY_PAD), turn_max=NOFLY_TURN_MAX)
        if _tz is None or _td is None:
            return 0.0, None
        return _tt, _tz
    except Exception:
        return 0.0, None


def nofly_escape(p, cur, why="禁飞区"):
    """F239：已经在禁飞圈内 → 抬升 + 朝最近圈外脱出，返回 (方位, 实飞距离)。

    与 center_escape 的关键差别：
      · **不朝地图中心逃**——中心本身就是禁飞区，越逃越深（这正是 08:22-08:30 卡死的放大原因）；
      · 不写死区账——禁飞区是"整块不可飞"，写进 dead_<区域>.json 会让后续航段把它当普通
        可绕死角处理（140m 点半径远小于 700m 区域），反而更乱。
    """
    deg, z = None, None
    try:
        deg, z = nofly_zone.escape_deg(cur, region=REC_KEY, pad=0.0)
    except Exception:
        deg, z = None, None
    if deg is None:
        # 压圆心/取不到方位：退而求其次，反着当前朝向走
        deg = (float(getattr(cur, "h", 0.0) or 0.0) + 180.0) % 360.0
    _d = math.hypot(cur.x - z["x"], cur.y - z["y"]) if z else 0.0
    _mpp = _m_per_px()
    _nf_throttle("escape|%s" % ((z or {}).get("name") or "?"),
                 "   🚫 进入禁飞区（%s，圈心 (%.0f,%.0f) 半径 %.0fm，当前距圈心 %.0fm）"
                 "→ %s：抬升后朝圈外 %.0f° 脱出 %.0fm"
                 % ((z or {}).get("name") or "未知", (z or {}).get("x") or 0.0,
                    (z or {}).get("y") or 0.0,
                    nofly_zone.r_m(z, REC_KEY) if (z and nofly_zone) else 0.0,
                    _d * _mpp,
                    why, deg, NOFLY_OUT_M))
    p.press_lift(3)
    time.sleep(0.4)
    p.align(deg, tol=14, rounds=3)
    c2 = read_pos() or cur
    # ★ F259：NOFLY_OUT_M 是米，tgt 必须换成画布单位（旧代码把 260 米当 260 画布 ≈ 67m，
    #   而中心圈半径约 150m —— 从圈里"脱出"却飞不出圈，于是下一轮又判在圈内，反复抖）。
    _out_px = float(NOFLY_OUT_M) / _mpp
    tgt = Pos(c2.x + _out_px * math.cos(math.radians(deg)),
              c2.y - _out_px * math.sin(math.radians(deg)))
    ok, d, w = p.advance(NOFLY_OUT_M, tgt, deg=deg)
    log("   禁飞区脱出 %.0fm %s" % (d, w))
    return deg, d


def nearest_tp_node(pt, kinds=None, radius=1e9):
    """最近的可传送节点（kinds 可限定 star_node/teleport/boss）。"""
    if pt is None:
        return None, 1e9
    best, bd = None, 1e9
    for n in tp_nodes():
        if kinds and n.get("type") not in kinds:
            continue
        d = math.hypot(n["x"] - pt.x, n["y"] - pt.y)
        if d < bd:
            best, bd = n, d
    if bd > radius:
        return None, bd
    return best, bd


def bearing(a, b):
    return math.degrees(math.atan2(-(b.y - a.y), b.x - a.x))


def wrap(t, c):
    return (t - c + 540.0) % 360.0 - 180.0


def bound_hits_path():
    """边界命中记录文件（v13）：撞过的边界点落盘，下次开跑就知道哪边飞不出去。"""
    try:
        return os.path.join(LOG_DIR, "boundary_hits.json")
    except Exception:
        return None


# ==================== 日志 ====================
_fp = None

# ---- F188（2026-12-09 老板 A 项）：把"正在扫哪个区"广播给助手界面 ----
#   为什么需要：界面判图只认视觉坐标，山谷里小地图出不了坐标时界面就一直停在旧图。
#   而飞行任务本身是按 --region 组织的，REC_KEY 就是真值 —— 界面拿它兜底切图最可靠。
#   注意：本文件只写"区域"给界面切图用，**不参与任何坐标判定**；飞行逻辑不受影响。
_RUN_REGION_T = [0.0]
# ★ F347（2026-12-20）：本进程的"任务区是否已确立"标志。
#   病灶（12-20 08:30:22 实证）：temp/run_region.json 被写成 {"region":"xysg"}，
#   而主扫描进程的命令行是 --region fls、日志里 F333 也确认"人在 fls、任务区一致"。
#   run_region.json 是**单文件多写者**：任何 import 了本模块的进程（gap_sweep /
#   界面跟随 / 秒退的旁观进程）只要触发过一次 log()，就会用**模块初值 REC_KEY="xysg"**
#   覆盖掉主进程广播的 fls。界面 F285「锁图」拿 run_region 当任务真值，
#   被污染后防跨图误跳失效 → 画布直接跳到 xysg，老板看到的就是"任务被刷成 xysg"。
#   修法：只有本进程真正确立过任务区（解析过 --region 或 F333 收口）才允许广播；
#   否则从 argv 里取 --region 真值顶上；都取不到就**不写**，绝不拿初值冒充。
_REGION_READY = [False]


def _touch_run_region(force=False, stopped=False):
    """写/刷新 temp/run_region.json（30s 一次，异常一律吞掉，绝不影响挂机）。

    ★ F347：广播前必须确认真值，见 `_REGION_READY` 注释。
    """
    now = time.time()
    if not force and now - _RUN_REGION_T[0] < 30.0:
        return
    _val = REC_KEY
    if not _REGION_READY[0]:
        _arg = ""
        try:
            _av = list(getattr(sys, "argv", []) or [])
            if "--region" in _av:
                _i = _av.index("--region")
                if _i + 1 < len(_av):
                    _arg = str(_av[_i + 1]).strip()
        except Exception:
            _arg = ""
        if _arg in ("xysg", "fls", "xll"):
            _val = _arg
        else:
            # 本进程没确立任务区、命令行也没有 --region：这是旁观/导入进程，
            # 它手里的 REC_KEY 只是模块初值，写出去就是脏数据 → 直接不写。
            _RUN_REGION_T[0] = now
            return
    _RUN_REGION_T[0] = now
    try:
        _td = os.path.join(LOG_DIR, "temp")
        if not os.path.isdir(_td):
            os.makedirs(_td, exist_ok=True)
        with open(os.path.join(_td, "run_region.json"), "w", encoding="utf-8") as _f:
            json.dump({"region": _val, "ts": now, "pid": os.getpid(),
                       "stopped": bool(stopped),
                       "t": time.strftime("%Y-%m-%d %H:%M:%S")}, _f, ensure_ascii=False)
    except Exception:
        pass


def log(msg):
    global _fp
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    if _fp is None:
        _fp = open(os.path.join(LOG_DIR, "fly_sweep_%s.log" % time.strftime("%Y%m%d_%H%M%S")),
                   "a", encoding="utf-8")
    _fp.write(line + "\n"); _fp.flush()
    try:
        _touch_run_region()
    except Exception:
        pass


# ---- 判界日志节流（老板口径：日志要简短，判界不许每 0.5s 刷一条）----
_DLOGS = {}     # key -> [上次打印时刻, 期间被折叠的次数]


def _dlog(key, msg, gap=2.0):
    """同 key 在 gap 秒内只打首条，期间重复折叠成 "×N" 附在下次打出的行尾。

    返回 True=本次真打出来了，False=被折叠。
    """
    t = time.time()
    st = _DLOGS.get(key) or [0.0, 0]
    if st[0] and t - st[0] < gap:
        st[1] += 1
        _DLOGS[key] = st
        return False
    if st[1]:
        msg = "%s ×%d" % (msg, st[1] + 1)      # ×N 含本次
    _DLOGS[key] = [t, 0]
    log(msg)
    return True


# ==================== 手动标记（F9） ====================
MARK_DIR = os.path.join(LOG_DIR, "marks")
MARKS_JSONL = os.path.join(LOG_DIR, "marks.jsonl")
_mark_prev = 0.0


SHOT_JPG_QUALITY = 85        # 标记截图 JPG 质量（清晰度够看，体积约为 BMP 的 1/10）


def _save_shot(raw, w, h, x, y, mode, path):
    """把 BGRX 原始缓冲存成 jpg/bmp，并记录 LAST_SHOT（供 shot_to_screen 换算）。"""
    global LAST_SHOT
    LAST_SHOT = {"mode": mode, "rect": (x, y, w, h), "path": path, "t": time.time()}
    if mode == "client":
        LAST_SHOT["corg"] = (x, y)
    else:
        wl0 = _wl()
        r0 = wl0.client_rect() if wl0 is not None else None
        LAST_SHOT["corg"] = (r0[0], r0[1]) if r0 else None
    if path.lower().endswith((".jpg", ".jpeg")):
        try:
            from PIL import Image
            Image.frombuffer("RGB", (w, h), raw, "raw", "BGRX", 0, 1).save(
                path, "JPEG", quality=SHOT_JPG_QUALITY, optimize=True)
            return path
        except Exception as e:
            log("   JPG 保存失败(%s)，退回 BMP" % e)
            path = path.rsplit(".", 1)[0] + ".bmp"
    import struct
    if not isinstance(raw, (bytes, bytearray, memoryview)):   # ndarray -> bytes（BMP 分支专用）
        raw = raw.tobytes()
    nbytes = len(raw)
    hdr = struct.pack("<2sIHHI", b"BM", 14 + 40 + nbytes, 0, 0, 54)
    info = struct.pack("<IiiHHIIiiII", 40, w, -h, 1, 32, 0, nbytes, 0, 0, 0, 0)
    with open(path, "wb") as f:
        f.write(hdr + info + raw)
    return path


# ---- 全屏截图的 wgrab 通道（第二层：窗口锁定层的抓屏侧）----
# 目的：把「全屏截图」的取帧来源从屏幕 DC BitBlt 换成 wgrab（PrintWindow 优先），
#       游戏被别的窗口盖住时也能取到游戏画面，不再把遮挡窗口当游戏画面分析。
# 做法：抓客户区帧后按客户区原点贴回虚拟全屏尺寸画布 —— 输出尺寸/坐标语义与旧全屏图完全一致，
#       下游所有按屏幕坐标裁剪的地方（MAP_BOX、pan_lib.region_of 等）一行都不用改。
SHOT_SCREEN_WGRAB = True      # True=全屏截图优先走 wgrab 合成；False=只用旧 BitBlt
SHOT_SCREEN_LOG_EVERY = 20.0  # 秒：合成失败日志的最小间隔

_SS = {"t_log": 0.0, "ok": 0, "fail": 0, "bb": 0}


_SS_CANVAS = {"key": None, "buf": None}     # 全屏画布复用（1920x1200x4 = 9.2MB，不必每帧重建）


def _compose_fullscreen(raw, cw, ch, W, H, dx, dy, sx, sy, copy_w, copy_h):
    """把客户区 BGRX 帧贴到 W x H 的 BGRX 画布的 (dx,dy)，返回整幅画布。

    画布只申请一次并持续复用：客户区外区域始终为 0（游戏画面永远不会写那里），
    所以无需每帧清零 —— 省掉每帧 9.2MB 的分配+清零。
    返回 ndarray（不是 bytes），_save_shot 直接按 buffer 协议消费，省掉一次 9.2MB 拷贝。
    """
    try:
        import numpy as np
        if _SS_CANVAS["key"] != (W, H) or _SS_CANVAS["buf"] is None:
            _SS_CANVAS["buf"] = np.zeros((H, W, 4), np.uint8)
            _SS_CANVAS["key"] = (W, H)
        out = _SS_CANVAS["buf"]
        src = np.frombuffer(raw, np.uint8, count=cw * ch * 4).reshape(ch, cw, 4)
        out[dy:dy + copy_h, dx:dx + copy_w] = src[sy:sy + copy_h, sx:sx + copy_w]
        return out
    except Exception:                     # 没有 numpy 时逐行拼接（每行一次 memcpy，够快）
        stride_src, stride_dst = cw * 4, W * 4
        out = bytearray(stride_dst * H)
        for row in range(copy_h):
            o = (dy + row) * stride_dst + dx * 4
            s = (sy + row) * stride_src + sx * 4
            out[o:o + copy_w * 4] = raw[s:s + copy_w * 4]
        return bytes(out)


def _screen_frame_wgrab(W, H, X0, Y0):
    """用 wgrab 抓客户区并贴回虚拟全屏画布，返回 (BGRX raw, w, h) 或 None（None=交回 BitBlt）。"""
    if wgrab is None or not SHOT_SCREEN_WGRAB:
        return None
    wl = _wl()
    hwnd = int(getattr(wl, "hwnd", 0) or 0) if wl is not None else 0
    if not hwnd:
        hwnd = find_hwnd() or 0
    if not hwnd:
        return None
    rect = wl.client_rect() if wl is not None else None
    if not rect:                          # 没有客户区原点就贴不准，交给 BitBlt
        return None
    raw, cw, ch, meta = wgrab.capture_raw(hwnd)
    if raw is None or cw <= 0 or ch <= 0:
        _SS["fail"] += 1
        now = time.time()
        if now - _SS["t_log"] >= SHOT_SCREEN_LOG_EVERY:
            _SS["t_log"] = now
            log("   [抓屏] wgrab 取帧失败(%s)，本次退回 BitBlt" % meta.get("reason"))
        return None
    cx, cy = int(rect[0]) - X0, int(rect[1]) - Y0      # 客户区在画布上的落点
    sx, sy = max(0, -cx), max(0, -cy)                  # 客户区超出画布左边/上边时裁掉
    dx, dy = max(0, cx), max(0, cy)
    copy_w = min(cw - sx, W - dx)
    copy_h = min(ch - sy, H - dy)
    if copy_w <= 0 or copy_h <= 0:
        return None
    if sx == 0 and sy == 0 and copy_w == cw and copy_h == ch and (dx, dy) == (0, 0) \
            and cw == W and ch == H:
        return raw, W, H                  # 客户区正好铺满整屏，无需搬运
    _SS["ok"] += 1
    return _compose_fullscreen(raw, cw, ch, W, H, dx, dy, sx, sy, copy_w, copy_h), W, H


def shot_stats():
    """抓屏/门禁状态摘要（自检与运行日志用）。"""
    s = "抓屏: 全屏wgrab成功%d 失败%d 退回BitBlt%d" % (_SS["ok"], _SS["fail"], _SS["bb"])
    if wgrab is not None:
        try:
            s += " | wgrab%s" % (wgrab.stats(),)
        except Exception:
            pass
    return s + " | 门禁: " + input_guard_state()


# ---- 视觉碰撞通道取帧 ----
# 目的：给 collide_learn 的 skew 判据供帧。只抓游戏客户区（wgrab，遮挡下也能取），
#       取不到就返回 None 让判据跳过本帧 —— 绝不降级全屏，避免把桌面/别家窗口当游戏画面。
VIS_COLLIDE_ON = True          # 视觉碰撞总开关（False = 不抓帧，pump 退化为纯 sleep）

# ---- F174 影子：撞界决策建议只记录不执行（2026-12-09 老板「影子，建议先做」）----
BP_SHADOW_ON = True            # 影子总开关（False = 完全不调 bound_policy，零开销）
# F177（2026-12-09）：开关交给 shadow.py 的 temp/shadow_switch.json，切线不改代码、不重发版本。
# 读不到/出错一律保持上面的默认 True（大版本前切影子靠开关文件，不靠改这行）。
try:
    import shadow as _shadow
    BP_SHADOW_ON = _shadow.is_on("bound", default=True)   # 开关文件没建过 → 保持原来的 True
except Exception:
    pass
BP_SHADOW_SEC = 20.0           # 秒：同「状态|距离档|航向档」节流间隔，防日志暴涨
_BP_SHADOW_T = {}              # 节流计时表（运行期内存，不落盘）
VIS_LIFT_MAX = 2               # 单次推进内"视觉撞障→先抬升"的次数上限，超过交给脱困链路
_VIS_PUMP = False              # 由 run() 在 init 成功后置 True：判据就绪才真正接管等待
_VIS_HWND = 0                  # 由 run() 登记游戏窗口：refresh_ui 等无 hwnd 参数的场合复用
_VIS_POS = None                # 最近一次推进位置 (x, y)：refresh_ui 这类旁路喂帧时沿用
_VS = {"ok": 0, "fail": 0, "hit": 0}


def _vis_frame(hwnd=0):
    """视觉碰撞取帧：wgrab 抓客户区 → BGR ndarray（BGRX 去掉 X，零拷贝）；失败返回 None。"""
    hwnd = int(hwnd or _VIS_HWND or 0)
    if wgrab is None or not hwnd:
        return None
    try:
        import numpy as np
        raw, cw, ch, meta = wgrab.capture_raw(int(hwnd))
        if raw is None or cw <= 0 or ch <= 0:
            _VS["fail"] += 1
            return None
        _VS["ok"] += 1
        return np.frombuffer(raw, np.uint8, count=cw * ch * 4).reshape(ch, cw, 4)[:, :, :3]
    except Exception:
        _VS["fail"] += 1
        return None


def set_vis_pos(x, y):
    """登记最近一次推进位置：refresh_ui 这类旁路喂帧时沿用，避免这些帧没有 pos 依据。"""
    global _VIS_POS
    try:
        _VIS_POS = (float(x), float(y))
    except Exception:
        _VIS_POS = None


def vis_stats():
    """视觉碰撞通道运行态摘要（运行日志/自检用）。"""
    if collide_learn is None:
        return "视觉碰撞: 模块不可用"
    s = "视觉碰撞取帧: 成功%d 失败%d 撞障%d" % (_VS["ok"], _VS["fail"], _VS["hit"])
    try:
        return s + " | " + str(collide_learn.visual_stats())
    except Exception:
        return s


def _shot(path, client=False):
    """抓图存图：client=False 抓全屏（图像坐标=屏幕坐标）；client=True 只抓游戏客户区
    （图像坐标=客户区坐标，配合 mouse_click_client / click_shot，窗口拖哪都不偏）。
    每次都会记录坐标系快照 LAST_SHOT，供 shot_to_screen 换算。
    扩展名 .jpg 时用 PIL 压成 JPG，否则手写 BMP。返回实际保存的路径，失败返回 None。"""
    global LAST_SHOT
    try:
        u, g = ctypes.windll.user32, ctypes.windll.gdi32
        mode = "screen"
        hwnd_c = 0
        if client:
            wl = _wl()
            if wl is None:
                raise LockLost("never_locked", 0, GAME_TITLE,
                               "WIN_LOCK 关闭或 win_lock 缺失，客户区抓图不可用")
            hwnd_c = int(wl.require())          # 未锁 / 锁失效 → 抛 LockLost，绝不退回全屏
            rect = wl.client_rect()
            if not rect:
                raise LockLost("client_unreadable", hwnd_c, GAME_TITLE)
            x, y, w, h = rect
            mode = "client"
            raw, w, h = wl.grab_client_buf()
            if not raw:
                log("   截图失败：客户区取帧失败（已重试，未降级全屏）")
                return None
            return _save_shot(raw, w, h, x, y, mode, path)
        if not client:
            x, y = u.GetSystemMetrics(76), u.GetSystemMetrics(77)
            w, h = u.GetSystemMetrics(78), u.GetSystemMetrics(79)
        if w <= 0 or h <= 0:
            log("   截图失败：抓图区域为空 (%dx%d)" % (w, h))
            return None
        if not client:                    # 全屏图优先走 wgrab：遮挡下也能取到游戏画面
            got = _screen_frame_wgrab(w, h, x, y)
            if got is not None:
                return _save_shot(got[0], got[1], got[2], x, y, "screen", path)
            _SS["bb"] += 1                # 拿不到就退回旧 BitBlt（保持可用性）
        hdc = u.GetDC(0)
        mdc = g.CreateCompatibleDC(hdc)
        bmp = g.CreateCompatibleBitmap(hdc, w, h)
        g.SelectObject(mdc, bmp)
        g.BitBlt(mdc, 0, 0, w, h, hdc, x, y, 0x00CC0020)

        class BMI(ctypes.Structure):
            _fields_ = [("biSize", ctypes.c_uint32), ("biWidth", ctypes.c_int32),
                        ("biHeight", ctypes.c_int32), ("biPlanes", ctypes.c_uint16),
                        ("biBitCount", ctypes.c_uint16), ("biCompression", ctypes.c_uint32),
                        ("biSizeImage", ctypes.c_uint32), ("biXPPM", ctypes.c_int32),
                        ("biYPPM", ctypes.c_int32), ("biClrUsed", ctypes.c_uint32),
                        ("biClrImportant", ctypes.c_uint32)]
        bi = BMI(); bi.biSize = ctypes.sizeof(BMI)
        bi.biWidth, bi.biHeight = w, -h
        bi.biPlanes, bi.biBitCount, bi.biCompression = 1, 32, 0
        stride = w * 4
        buf = ctypes.create_string_buffer(stride * h)
        g.GetDIBits(mdc, bmp, 0, h, buf, ctypes.byref(bi), 0)
        g.DeleteObject(bmp); g.DeleteDC(mdc); u.ReleaseDC(0, hdc)
        LAST_SHOT = {"mode": mode, "rect": (x, y, w, h), "path": path, "t": time.time()}
        # 记录"截图那一刻"的客户区原点：全屏图上量到的坐标按原点位移补偿
        if mode == "client":
            LAST_SHOT["corg"] = (x, y)
        else:
            wl0 = _wl()
            r0 = wl0.client_rect() if wl0 is not None else None
            LAST_SHOT["corg"] = (r0[0], r0[1]) if r0 else None
        if path.lower().endswith((".jpg", ".jpeg")):
            try:
                from PIL import Image
                Image.frombuffer("RGB", (w, h), buf.raw, "raw", "BGRX", 0, 1).save(
                    path, "JPEG", quality=SHOT_JPG_QUALITY, optimize=True)
                return path
            except Exception as e:
                log("   JPG 保存失败(%s)，退回 BMP" % e)
                path = path.rsplit(".", 1)[0] + ".bmp"
        import struct
        hdr = struct.pack("<2sIHHI", b"BM", 14 + 40 + len(buf), 0, 0, 54)
        info = struct.pack("<IiiHHIIiiII", 40, w, -h, 1, 32, 0, len(buf), 0, 0, 0, 0)
        with open(path, "wb") as f:
            f.write(hdr + info + buf.raw)
        return path
    except LockLost:
        raise                             # 锁定失效必须上抛，由上层停机/重锁，禁止静默返回 None
    except Exception as e:
        log("   截图失败：%s" % e)
        return None


def mark_now(why="手动F9", kind="flash", force=False):
    """把当前坐标写进 marks.jsonl 并存一张截图。返回记录或 None。
    kind: flash=闪光异彩精灵（F9），egg=精灵蛋（自动捡蛋时打的测试标记）。"""
    global _mark_prev
    now = time.time()
    if not force and now - _mark_prev < 1.0:      # F9 按住不重复刷
        return None
    _mark_prev = now
    pos = read_pos(timeout=1.0)
    os.makedirs(MARK_DIR, exist_ok=True)
    ts = time.strftime("%Y%m%d_%H%M%S")
    shot = os.path.join(MARK_DIR, "mark_%s%s.jpg" % (kind + "_", ts))
    # F444：打点图统一客户区 1600×900；客户区抓不到（未锁窗）才退回全屏，取证图不能丢。
    try:
        saved = _shot(shot, client=True)
    except Exception as _e:
        log("   F444 客户区抓图不可用（%s）→ 退回全屏抓图" % _e)
        saved = _shot(shot)
    got = bool(saved)
    if saved:
        shot = saved
    rec = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "kind": kind, "why": why,
           "x": round(pos.x, 1) if pos else None,
           "y": round(pos.y, 1) if pos else None,
           "heading": round(pos.h, 1) if pos else None,
           "shot": saved}
    with open(MARKS_JSONL, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    try:
        ctypes.windll.kernel32.Beep(1400, 150)
    except Exception:
        pass
    if pos:
        log("★ 已标记 #%d  (%0.0f, %0.0f) 航向%0.0f°  截图:%s"
            % (sum(1 for _ in open(MARKS_JSONL, encoding="utf-8")), pos.x, pos.y, pos.h,
               os.path.basename(shot) if got else "无"))
    else:
        log("★ 已标记（坐标暂不可读，仅截图）截图:%s" % (os.path.basename(shot) if got else "无"))
    return rec


def check_mark():
    # F236 注释（只加注释，不改名、不改调用点）：本函数唯一职责是检查 F9「打点」键，
    #   与 F10 急停/任何"停止标志"完全无关。调用点 fill_sweep.py:276、tp_ring.py:272
    #   每轮调它一次，极易被误读成"这里已经有停止检查"——历史上多次"以为修好了其实没修"
    #   就栽在这个命名上（外部审计断点 B2）。真正的停止只有 start_panic_watch 守护线程。
    if u32.GetAsyncKeyState(VK["F9"]) & 0x8000:
        mark_now()
        return True
    return False


# ==================== 飞行 ====================
class Pilot:
    def __init__(self, hwnd, region=None):
        self.hwnd = hwnd
        self.region = region
        self.poly = region["outline"] if region else None
        self.gain = TURN_GAIN
        self.lift_until = 0.0
        self.low_next = 0.0
        self.lift_count = 0
        self.bound_stops = 0
        self.mm_stops = 0
        self._warn_logged = 0.0      # v15：红线近界但非朝边界飞时的日志节流
        self.bound_hits = []         # v13：本进程撞到的边界点 [(x, y, 方位, 说明)]
        self.esc_ok = 0
        self.esc_fail = 0
        self.mm_last = None
        # v15：红线避界状态机（红线自足，不需要 AP / outline）
        self.bnd = (minimap_bound.Guard(detour_m=BOUND_DETOUR_M, hard_m=BOUND_HARD_M,
                                       m_per_px=MM_SCALE)
                    if (MM_ENABLE and minimap_bound) else None)
        self.egg_cool = 0.0          # 捡完蛋的冷却截止时间
        self.egg_count = 0           # 已捡蛋数量
        # 扫图记录（方案A）：断点续扫靠它，换向前先看这块扫没扫过
        self.rec = sweep_log.Recorder(REC_KEY, SWEEP_GRID) if (SWEEP_REC and sweep_log) else None
        # 窗口守护：游戏窗口没了 / 长时间不在前台 → 抛 StopSweep 走原有停止流程
        self.guard = (win_guard.Guard(hwnd, WIN_GUARD_GRACE,
                                   on_pause=_on_pause, on_resume=_on_resume)
                      if (WIN_GUARD and win_guard) else None)
        # 窗口锁定：句柄锁一次，客户区坐标/截图都按它实时换算（蔚蓝助手同框架）
        self.wl = _wl()
        if self.wl is not None:
            lock_window(hwnd, verbose=True)

    # ---- MAP 红线边界（v18：比小地图更好的判据，2026-12-06）----
    def mb_lazy(self):
        """惰性载入 MAP 红线距离场。不可用返回 None（自动降级回小地图判据）。"""
        if getattr(self, "_mb_tried", False):
            return getattr(self, "mb", None)
        self._mb_tried = True
        self.mb = None
        if MAP_ENABLE and map_bound is not None:
            try:
                # ★ v25：按所在大地图取对应红线距离场（xysg/fls 各一套），
                #   拿错图 = 全段判界失真。
                _reg = getattr(self, "region", None) or REGION_CODE
                self.mb = map_bound.get(_reg)
                if self.mb is not None:
                    log("   🗺 MAP红线判据就绪：%s 场／绕行 %.0fm / 硬停 %.0fm"
                        % (getattr(self.mb, "region", "?"), MAP_WARN_M, MAP_HARD_M))
            except Exception as e:
                self.mb = None
                log("   ⚠ MAP 红线判据载入失败（降级回小地图）：%s" % e)
        if self.mb is None:
            log("   （无 MAP 红线判据，仅用小地图判界）")
        return self.mb

    def mb_probe(self, pt):
        """当前位置的 MAP 红线状态 dict，或 None（无判据 / 无坐标 / 出画布）。"""
        mb = self.mb_lazy()
        if mb is None or pt is None:
            return None
        try:
            return mb.probe(pt.x, pt.y)
        except Exception:
            return None

    def mb_state(self, pt):
        """返回 (state, dist_m, why, safe_deg)。state ∈ FREE/WARN/HARD/UNSEEN。"""
        r = self.mb_probe(pt)
        if not r:
            return "UNSEEN", None, None, None
        _st, _d = r["state"], r.get("dist_m")
        # ★ v24（老板口径）：红线距离是预警量，不是禁飞判据。已远在红线圈外
        #   （负距离超过 MAP_OUTFAR_M）说明该片区域红线根本没画到 —— 手绘红线是"虚数"，
        #   拿去当"贴界"就会落地即判 HARD → 站着不动 / 反复传送。这里直接作废判据。
        if _st == "HARD" and _d is not None:
            try:
                if float(_d) < -MAP_OUTFAR_M:
                    if not getattr(self, "_outfar_logged", 0.0) or \
                            time.time() - getattr(self, "_outfar_logged", 0.0) > 10.0:
                        self._outfar_logged = time.time()
                        log("   （距红线 %+.0fm 已远超圈外 %.0fm → 判红线图不覆盖此处，"
                            "MAP 判据作废，不按贴界处理）" % (float(_d), MAP_OUTFAR_M))
                    return "UNSEEN", _d, (r.get("why") or "") + "（圈外过远，红线图不覆盖）", None
            except Exception:
                pass
        return _st, _d, r["why"], r["safe_deg"]

    def bound_decide(self, cur, deg):
        """MAP + 小地图联合判界（v18 核心，老板口径：MAP 比小地图更可信）。

        返回 (verdict, why)，verdict ∈ FREE / WARN_AWAY / HARD_STOP / None
          None = MAP 无判据（无距离场/无坐标/出画布）→ 交回旧的小地图判据，行为不变。
          HARD_STOP = 已飞出红线圈或距红线 < MAP_HARD_M，必须收手；
          WARN_AWAY = 距红线 < MAP_WARN_M 且确实朝那条红线飞，提前改道；
          FREE      = 距离够，或虽近但不朝边界飞（平行/背向）→ 正常巡航。
        """
        st, d, why, _safe = self.mb_state(cur)
        if st == "UNSEEN":
            return None, why
        if st == "HARD":
            return "HARD_STOP", why
        mb = getattr(self, "mb", None)
        if st == "WARN":
            ap = None
            try:
                ap = mb.approach(cur.x, cur.y, deg, MAP_APPROACH_DEG) if mb is not None else None
            except Exception:
                ap = None
            if ap is True:
                return "WARN_AWAY", why
            if ap is None and deg is None:
                # 方向判不出就保守绕行：MAP 距离已经很小，别拿手绘误差去赌
                return "WARN_AWAY", why + "（方向未知，保守绕行）"
            return "FREE", why + "（非朝界，继续巡航）"
        return "FREE", why

    # ============ F174 影子：撞界决策建议（只记录、不执行、不改飞行）============
    @staticmethod
    def _bp_bucket(dm):
        """距离档（阈值与 bound_policy 同源）：贴界 / 近界 / 远离 / 未知。"""
        if dm is None:
            return "未知"
        try:
            _d = float(dm)
        except Exception:
            return "未知"
        _h = float(getattr(_bp, "HARD_M", 15.0)) if _bp is not None else 15.0
        _t = float(getattr(_bp, "DETOUR_M", 55.0)) if _bp is not None else 55.0
        if _d < _h:
            return "贴界"
        if _d < _t:
            return "近界"
        return "远离"

    @staticmethod
    def _bp_facing(ang):
        """航向档：朝界 / 背向 / 未知（0=正对边界）。"""
        if ang is None:
            return "未知"
        _a = float(getattr(_bp, "APPROACH_DEG", 75.0)) if _bp is not None else 75.0
        try:
            return "朝界" if abs(float(ang)) <= _a else "背向"
        except Exception:
            return "未知"

    def bp_shadow(self, cur, deg, st, dm, safe, pick):
        """F174：调 bound_policy.advise() 记建议进 bound_shadow.jsonl，跟老逻辑并排比对。

        老板 2026-12-09 11:2x：「影子（建议先做）」。硬约束（改这里之前先读一遍）：
          · 本函数只读状态 + 追加写日志，**不许改任何返回值、不许发键鼠指令**；
          · 老逻辑照跑（warn_avoid_deg 仍返回 cands[0]），影子只并排记"按策略会怎么走"；
          · 何时能接管，看 bound_shadow.jsonl 的分歧率 + 分歧对错，至少攒 2~3 晚真机。
        """
        if _bp is None or not BP_SHADOW_ON:
            return
        try:
            ang = None
            if deg is not None and safe is not None:
                try:
                    ang = 180.0 - abs(wrap(float(deg) % 360.0, float(safe) % 360.0))
                except Exception:
                    ang = None
            _bkt, _fc = self._bp_bucket(dm), self._bp_facing(ang)
            # 同状态档节流，避免日志暴涨（撞界本来就低频，20s 足够看清）
            _key = "%s|%s|%s" % (st, _bkt, _fc)
            _now = time.time()
            if _now - float(_BP_SHADOW_T.get(_key, 0.0)) < BP_SHADOW_SEC:
                return
            _BP_SHADOW_T[_key] = _now
            # 撞界历史：hits=原地连续撞界次数（bound_policy 语义），same=最近两次落点距离
            # ★ 注意别用 len(bound_hits)：那是本进程累计总数，只增不清，会被策略当成"死磕 N 次"
            _hits, _same = 0, 999.0
            try:
                _bh = list(getattr(self, "bound_hits", None) or [])
                _same_m = float(getattr(_bp, "SAME_M", 70.0))
                if _bh:
                    _hits = 1
                    if len(_bh) >= 2:
                        try:
                            _same = float(math.hypot(_bh[-1][0] - _bh[-2][0], _bh[-1][1] - _bh[-2][1]))
                        except Exception:
                            _same = 999.0
                        # 从末尾往前数：连续落在同一小区域内才算"原地死磕"
                        for _i in range(len(_bh) - 1, 0, -1):
                            try:
                                _dd = float(math.hypot(_bh[_i][0] - _bh[_i - 1][0],
                                                       _bh[_i][1] - _bh[_i - 1][1]))
                            except Exception:
                                break
                            if _dd < _same_m:
                                _hits += 1
                            else:
                                break
            except Exception:
                pass
            _spd = None
            try:
                _sf = getattr(self, "speed", None)
                if callable(_sf):
                    _spd = _sf()
            except Exception:
                _spd = None
            _adv = _bp.advise(dm, ang, _spd, _hits, _same, safe is not None)
            # 老逻辑这一档实际会怎么做：定位无效→回退；拿到朝内陆方向→沿边滑行
            _old = "回退" if safe is None else "沿边滑行"
            _act = str(_adv.get("act") or "?")
            _diff = (_act != _old)
            _row = {
                "t": time.strftime("%Y-%m-%d %H:%M:%S"),
                "st": st, "d": (round(float(dm), 1) if dm is not None else None),
                "ang": (round(float(ang), 1) if ang is not None else None),
                "bkt": _bkt, "fc": _fc, "hits": _hits, "same": round(_same, 1),
                "fix": bool(safe is not None), "old": _old,
                "bp": _act, "turn": _adv.get("turn"), "conf": _adv.get("conf"),
                "src": _adv.get("src"), "diff": _diff, "why": _adv.get("why"),
            }
            with open(os.path.join(LOG_DIR, "bound_shadow.jsonl"), "a", encoding="utf-8") as _f:
                _f.write(json.dumps(_row, ensure_ascii=False) + "\n")
            log("      🧪 影子F174：%s|%s → 策略=%s(%s,conf=%s) 老=%s %s"
                % (_bkt, _fc, _act, _row["src"], _row["conf"], _old,
                   ("【分歧】" if _diff else "一致")))
        except KeyboardInterrupt:
            raise
        except Exception as _e:
            try:
                log("      [影子F174异常] %s" % _e)
            except Exception:
                pass

    def boss_shadow(self, cur, axis, leg, kind, deg, zone):
        """F191-D：BOSS 绕行影子记录（只落盘，永不改飞行）。

        老板 D 项要求「BOSS 避障接入影子学习台」。硬约束跟 F174 的 bp_shadow 一模一样：
          · 只读状态 + 追加写 shadow_boss.jsonl，**不许改 axis、不许发键鼠指令**；
          · 实际动作 = 当前固定规则给的 (kind, deg)，老逻辑照跑；
          · 影子候选 = 把安全余量放大 BOSS_SHADOW_PAD_MUL 倍后同一几何会给的角度，
            用来回答「提前一点绕是不是更省航程、更少被打断」；
          · 何时转正看 shadow_boss.jsonl 的分歧率 + 事后有没有真的进圈，别凭感觉改。
        """
        if not BOSS_SHADOW or boss_guard is None:
            return
        try:
            xy = _pt_xy(cur)
            if xy is None or axis is None:
                return
            _key = "%s|%s" % (kind or "?", (zone or {}).get("name") or "-")
            _now = time.time()
            if _now - float(_BS_SHADOW_T.get(_key, 0.0)) < BOSS_SHADOW_SEC:
                return
            _BS_SHADOW_T[_key] = _now
            # 影子候选：同侧、同方向，只是更早拐（余量放大），绝不反方向绕
            _sdeg = None
            try:
                if kind == "gold":
                    _sdeg, _sz = boss_guard.gold_turn(xy[0], xy[1], axis, leg, region=REC_KEY,
                                                      pad=GOLD_PAD * BOSS_SHADOW_PAD_MUL)
                else:
                    _sdeg, _sz = boss_guard.red_turn(xy[0], xy[1], axis, leg, region=REC_KEY,
                                                     pad=RED_PAD * BOSS_SHADOW_PAD_MUL)
            except Exception:
                _sdeg = None
            _act = round(float(deg or 0.0), 1)
            _pro = (round(float(_sdeg), 1) if _sdeg is not None else None)
            _diff = (_pro is not None and abs(_pro - _act) >= 1.0)
            _row = {
                "t": time.strftime("%Y-%m-%d %H:%M:%S"),
                "key": "boss", "kind": kind, "zone": _key,
                "x": round(xy[0], 1), "y": round(xy[1], 1),
                "axis": round(float(axis), 1), "leg": (round(float(leg), 1) if leg else None),
                "r": (zone or {}).get("r"),
                "actual": _act, "proposal": _pro, "diff": _diff,
                "pad": (GOLD_PAD if kind == "gold" else RED_PAD),
                "pad_pro": (GOLD_PAD if kind == "gold" else RED_PAD) * BOSS_SHADOW_PAD_MUL,
            }
            import json as _json
            with open(os.path.join(LOG_DIR, "shadow_boss.jsonl"), "a", encoding="utf-8") as _f:
                _f.write(_json.dumps(_row, ensure_ascii=False) + "\n")
            log("      🧪 影子F191：%s %s → 实际拐 %s° / 提前绕 %s° %s"
                % (("金色" if kind == "gold" else "红色"), _key, _act,
                   ("?" if _pro is None else _pro), ("【分歧】" if _diff else "一致")))
        except KeyboardInterrupt:
            raise
        except Exception as _e:
            try:
                log("      [影子F191异常] %s" % _e)
            except Exception:
                pass

    def warn_avoid_deg(self, cur, deg=None):
        """v23：WARN 时"边绕边飞"的绕行航向（不停飞）。

        取"朝内陆"方向的两条切线（±90°），选离当前航向更近的（少改向），
        于是绕行是"平行边界往前推"，而不是原地掉头。拿不到朝内陆方向时返回 None。
        """
        _safe = None
        _st, _dm = "UNSEEN", None          # F174：影子要用，异常分支也得有值
        try:
            _st, _dm, _mwhy, _safe = self.mb_state(cur)
        except KeyboardInterrupt:
            raise
        except Exception:
            _safe = None
        if _safe is None:
            try:
                _safe = center_escape_dir(cur)
            except Exception:
                _safe = None
        if _safe is None:
            self.bp_shadow(cur, deg, _st, _dm, None, None)   # F174 影子（定位无效档）
            return None
        try:
            _safe = float(_safe) % 360.0
        except Exception:
            return None
        cands = [(_safe + 90.0) % 360.0, (_safe - 90.0) % 360.0]
        if deg is not None:
            try:
                cands.sort(key=lambda d: abs(wrap(d, float(deg) % 360.0)))
            except Exception:
                pass
        # F174 影子：只记建议，cands[0] 仍是老逻辑结果，一个字节都不改
        self.bp_shadow(cur, deg, _st, _dm, _safe, cands[0])
        return cands[0], _safe


    def bound_back_hold(self, dist):
        """★ F298：贴界"反向直退"窗口的维持与收尾。

        返回 (航向, 阶段)：
          (float, "hold") 正在直退 —— 调用方把航向钉在这个朝内陆方向上，别改切线；
          (None,  "done") 本次直退刚结束 —— 调用方这一拍就走切线绕行（不要又"继续往回退"，
                          否则会一路飘向地图中心，永远不贴边绕）；
          (None,  "")     没有直退窗口 —— 调用方按老逻辑判定。

        距离用判界给出的"距红线距离"（正数=还在线内），涨满 BOUND_BACK_M 即视为退够；
        拿不到距离时退化为 BOUND_BACK_MAX_S 计时兜底。
        """
        if not BOUND_BACK_ON or not getattr(self, "_bb_on", False):
            return None, ""
        now = time.time()
        _t0 = float(getattr(self, "_bb_t0", 0.0) or 0.0)
        _el = now - _t0
        try:
            _d = float(dist) if dist is not None else None
        except Exception:
            _d = None
        _d0 = float(getattr(self, "_bb_d0", 0.0) or 0.0)
        _done_m = (_d is not None and (_d - _d0) >= BOUND_BACK_M)
        if _done_m or _el >= BOUND_BACK_MAX_S:
            self._bb_on = False
            self._bb_last = now
            log("   ↩ 反向直退%s（距界 %s→%s，%.1fs）→ 转边界切线绕行"
                % ("到位" if _done_m else "到时限",
                   "%.0fm" % _d0,
                   "%.0fm" % _d if _d is not None else "未知", _el))
            return None, "done"
        return float(self._bb_deg) % 360.0, "hold"


    def bound_back_start(self, safe, dist):
        """★ F298：开一次"反向直退"窗口。safe = 朝内陆方向（mb_state 的 safe_deg）。

        返回 (航向, 说明)；不可开窗（关闭开关 / 冷却中 / 无朝内陆方向）返回 (None, "")。
        """
        if not BOUND_BACK_ON or safe is None:
            return None, ""
        now = time.time()
        if now - float(getattr(self, "_bb_last", 0.0) or 0.0) < BOUND_BACK_COOL:
            return None, ""
        try:
            _deg = float(safe) % 360.0
        except Exception:
            return None, ""
        try:
            _d = float(dist) if dist is not None else None
        except Exception:
            _d = None
        self._bb_on = True
        self._bb_t0 = now
        self._bb_deg = _deg
        self._bb_d0 = _d if _d is not None else 0.0
        return _deg, "（距界 %s，退 %.0fm 后转切线）" % (
            "%.0fm" % _d if _d is not None else "未知", BOUND_BACK_M)


    def mm_probe(self, force=False, max_age=None):
        """读一次小地图红线（走 Guard 状态机），返回 measure 结果 dict + state/raw/why。

        ★ F160（2026-12-09 老板「红线判定有时候挺久，次数是次数，最拖的最久」）：
          原来每调一次就重新抓帧 + 整圈扫描；一个航段里 reach() 预判、起飞前预判、
          飞行中姿态守卫会连着调好几次，同一帧被扫好几遍，日志里就表现成"红线判定挺久"。
          这里加 MM_CACHE_SEC 短缓存：max_age 内直接复用上次结果；单次耗时超 MM_SLOW_SEC
          记一条慢日志，下次看日志能直接指出"最拖的是哪一次"。
        """
        if not MM_ENABLE or minimap_bound is None:
            return None
        if max_age is None:
            max_age = MM_CACHE_SEC
        _t0 = time.time()
        if not force and max_age > 0:
            _last = getattr(self, "mm_last", None)
            _tlast = float(getattr(self, "_mm_t", 0.0) or 0.0)
            if _last is not None and (_t0 - _tlast) <= max_age:
                self.mm_hit = getattr(self, "mm_hit", 0) + 1
                return _last
        win_check()                     # 拖窗口/改分辨率 → 客户区重标定（只记日志，不打断）
        if self.bnd is None:
            self.bnd = minimap_bound.Guard(detour_m=BOUND_DETOUR_M, hard_m=BOUND_HARD_M,
                                           m_per_px=MM_SCALE)
        # v18 补：_hd_off 不许永久关死。60s 后重新试一次带 heading 的判定，
        #   否则一旦触发就一直走整圈硬切（22px），12~22px 近距红线会持续误判。
        if getattr(self, "_hd_off", False):
            _now_hd = time.time()
            if _now_hd - float(getattr(self, "_hd_off_t", 0.0) or 0.0) >= HD_OFF_RESEC:
                self._hd_off = False
                self._hd_off_t = _now_hd
                log("   ↻ 重新启用 heading 扇区剔除（_hd_off %0.0fs 自愈）" % HD_OFF_RESEC)
        _h = None if (not MM_USE_HEADING or getattr(self, "_hd_off", False)) else _LAST_HEADING[0]
        try:
            # ★ 传 heading：不传时 Guard 只能整圈按 22px 硬切，且扇区剔不掉本机箭头，
            #   12~22px 的近距红线会被误剔除/误判，导致"没朝边界却判贴界"。传了用 12px 内圈 + 剔除箭头。
            info = self.bnd.step(self.hwnd, scale=MM_SCALE, heading=_h)
        except TypeError:
            try:
                info = self.bnd.step(self.hwnd, scale=MM_SCALE)
            except Exception:
                return None
        except Exception:
            return None
        # 自愈：传了 heading 却连续多帧完全看不见红线，可能是朝向语义对不上，
        # 退回"不传 heading"的老路径，避免因剔错扇区而整片看不见边界。
        # ★ F160：抓屏失败 / 形状坏 / 小地图被菜单或大地图遮住时也是 UNSEEN，但那是
        #   "看不见小地图"，不是"看不见红线"，不能拿它去关 heading 扇区剔除（否则一被遮就
        #   降级成整圈 22px 硬切，红线判定变慢又变误判，这是老板说"红线判定挺久"的一只手）。
        _unseen_ok = bool(info) and (info.get("state") == "UNSEEN") \
            and str(info.get("status") or "OK") in ("OK", "NO_EDGE")
        if _h is not None and _unseen_ok:
            self._hd_unseen = getattr(self, "_hd_unseen", 0) + 1
            if self._hd_unseen >= 5:
                self._hd_off = True
                self._hd_off_t = time.time()
                self._hd_unseen = 0
                log("   ⚠ 连续 %d 帧看不见红线，停用 heading 扇区剔除，改回整圈判定" % 5)
        else:
            self._hd_unseen = 0
        self.mm_last = info
        self._mm_t = time.time()
        _dt = self._mm_t - _t0
        if _dt >= MM_SLOW_SEC:
            _w = str(((info or {}).get("why") or ""))[:40]
            log("   ⌛ 红线判定 %.2fs（%s / %s）" % (_dt, (info or {}).get("state"), _w))
        return info

    def sprint_try(self, meters=0.0):
        """★ F160（老板 2026-12-09「shift 是加速，5 秒左右 CD，你判定下加不加」）：
        只在**长直线航段**（计划 >= SPRINT_MIN_M）且红线不贴界时按一次短促 Shift，
        自身 SPRINT_CD 冷却内不重按。

        为什么不做常按：CD 约 5s，按住只会占按键、干扰 A/D 转向；短航段/绕行/贴界用加速
        只会把人甩出红线。收益只在长直线上。
        """
        if not SPRINT_ENABLE:
            return False
        now = time.time()
        if now - float(getattr(self, "_spr_t", 0.0) or 0.0) < SPRINT_CD:
            return False
        try:
            if float(meters or 0.0) < SPRINT_MIN_M:
                return False
        except Exception:
            return False
        try:
            st = self.mm_state()[0]
        except Exception:
            st = None
        if st == "HARD":
            log("   ⇧ 跳过加速（贴界）")
            return False
        try:
            self._hold(VK["LSHIFT"], SPRINT_HOLD)
        except Exception as e:
            log("   ⇧ 加速按键失败：%s" % e)
            return False
        self._spr_t = now
        log("   ⇧ Shift 加速 %.2fs（航段 %.0fm / CD %.1fs 内不重按）" % (SPRINT_HOLD, meters, SPRINT_CD))
        return True

    def mm_state(self):
        """返回 (state, dist_m, 说明)。state ∈ FREE/WARN/HARD/UNSEEN。"""
        info = self.mm_probe()
        if not info:
            return "UNSEEN", None, None
        return info.get("state", "UNSEEN"), info.get("dist_m"), info.get("why")

    def mm_near(self):
        """兼容旧调用：只有 HARD 才算"近边界"。

        ★ v24：旧版把 WARN 也算近界，遗留调用点会照着它去收手/绕行，
           等于把预警带当禁飞区，一并收紧。
        """
        st, d, why = self.mm_state()
        if st == "HARD":
            return True, why
        return False, None

    def mm_approach(self, deg):
        """当前航向 deg 是否朝着红线那条边界飞。
        返回 True=朝边界、False=不朝、None=判不出方向（不再把"判不出"当成"朝边界"）。"""
        info = self.mm_last or {}
        to = info.get("to_deg")
        if to is None or deg is None:
            return None
        try:
            return abs(wrap(float(deg) % 360.0, to)) <= BOUND_APPROACH_DEG
        except Exception:
            return None

    # ---- 地图边界 ----
    def edge_dist(self, pt):
        if not self.poly:
            return 1e9
        return region_map.dist_to_edge((pt.x, pt.y), self.poly)

    def bound_dist_any(self, pt):
        """v25：距边界的米数——官方红线距离场优先，拿不到才退回区块 outline。

        老板 2026-12-07 口径：判界真值 = AP v1.7.9 官方 game_boundary.json
        （已烤成 maps/map_bound_1024.npz 距离场），全域闭合、无视野限制、有符号。

        原来的兜底用的是 self.poly，即 AP region-exploration-data.js 里的小区块
        划分线（fls 组 4 块，15~74 点）。实测 181 个顶点对官方红线：
        中位偏差 321.8m、90% 顶点差 >100m、仅 1% 落在 30m 内——
        拿它按 12~30m 判"贴边"，等于把区块分界线当城墙，红线不可见时必然假报。

        返回 (dist_m, src)：dist_m 负数 = 已在界外；src ∈ "map"/"outline"；
        两者都不可用返回 (None, None)。
        """
        if pt is None:
            return None, None
        try:
            r = self.mb_probe(pt)
            if r and r.get("dist_m") is not None:
                return float(r["dist_m"]), "map"
        except Exception:
            pass
        try:
            if self.poly:
                return float(self.edge_dist(pt)), "outline"
        except Exception:
            pass
        return None, None

    def reach(self, pt, deg, limit=1e9):
        """沿 deg 方向还能直飞多远。

        v15：红线自足——朝边界方向飞时，用"红线量到的距界 - 硬退避余量"封顶，
        于是航线长度天然停在距界 BOUND_HARD_M 之外，先绕开再说；
        outline 只在这条射线方向上还有更近墙时才补充（不需要 AP 也能算）。
        """
        r = float(limit)
        if self.poly:
            try:
                r = min(r, region_map.ray_reach((pt.x, pt.y), deg, self.poly) - BOUND_MARGIN)
            except Exception:
                pass
        if MM_ENABLE and minimap_bound is not None and deg is not None:
            try:
                info = self.mm_probe() or {}
                d, to = info.get("dist_m"), info.get("to_deg")
                if d is not None and to is not None \
                        and abs(wrap(float(deg) % 360.0, to)) <= BOUND_APPROACH_DEG:
                    r = min(r, d - BOUND_HARD_M)
            except Exception:
                pass
        # v18：MAP 红线封顶。不看航向——距红线不足时任何向前推进都可能撞上，
        #   而 MAP 距离全域有效、不受小地图视距(53m)和假红线影响，所以这里直接兜住航线长度。
        #   ★ F215（老板 2026-12-10 真机）：F210 只降权了 _at_boundary/advance，这一刀漏了。
        #     旧写法把「距红线 - MAP_HARD_M」的负值夹成 0，人一旦落在红线 45m 内，任何方向
        #     都返回 0m → 主循环「航段前方不足 → 反向 → 区域内已无可用航程」直接结束，
        #     飞手连起飞的机会都没有，F210 的降权分支永远走不到（真机 061328/061404/061518 三连证）。
        #     而且这里自带死锁：静止时 _last_spd=0，bound_visual_veto 判不出降权 → 永远 0m。
        #     改法（顺序）：①背离边界侧放行——飞离边界不会加深违规，且先用它把速度拉起来；
        #                   ②有速度且视觉无遮挡 → 红线降权，正常给航程；
        #                   ③朝界且无降权证据 → 维持原红线封顶（真墙优先）。
        try:
            _mr = self.mb_probe(pt)
            if _mr and _mr.get("dist_m") is not None:
                _md0 = float(_mr["dist_m"])
                try:
                    _hint_ok = (collide_learn is not None
                                and collide_learn.visual_hint() == "none")
                except Exception:
                    _hint_ok = False
                _sd = _mr.get("safe_deg")
                _away = (_sd is not None and deg is not None
                         and abs(wrap(float(deg) % 360.0, float(_sd))) <= BOUND_AWAY_DEG)
                if _away:
                    pass  # 背离边界：不封顶，按 outline / limit 走
                elif self.bound_visual_veto(None, "reach"):
                    pass  # 视觉通道无遮挡且在飞：红线降权为预警，不掐航段
                elif (_md0 - MAP_HARD_M) < BOUND_MIN_LEG and _hint_ok:
                    # F217（老板 2026-12-10 真机）：距界已不足一个起步航段（HARD 外 45~85m 带）时，
                    #   旧写法 reach 只给 <25m，主循环判"前方不足→反向→区域内已无可用航程"直接结束，
                    #   人和飞机原地不动，永远拿不到降权证据。视觉通道无遮挡 → 给最小起步航段，
                    #   飞起来后由 bound_visual_veto 按真实速度接管是降权续飞还是收手。
                    r = min(limit, max(r, BOUND_MIN_LEG))
                elif _md0 <= 0.0:
                    # 已经在红线圈外且无降权证据：不再给航线，先让 HARD_STOP 收回环内
                    r = 0.0
                else:
                    r = min(r, _md0 - MAP_HARD_M)
        except Exception:
            pass
        return max(0.0, r)

    def near_edge(self, pt, margin=BOUND_STOP):
        return self.edge_dist(pt) < margin

    def _bound_dist(self, pt):
        """距界米数。v18：MAP 红线优先（全域无盲区、不受视野/UI 帧影响），
        退而用区域 outline。拿不到返回 None，绝不猜。"""
        try:
            _r = self.mb_probe(pt)
            if _r and _r.get("dist_m") is not None:
                return abs(float(_r["dist_m"]))
        except Exception:
            pass
        try:
            if not self.poly:
                return None
            return float(self.edge_dist(pt))
        except Exception:
            return None

    def stall_guard(self, cur, gone=0.0, force=False):
        """原地卡死 → 按 M 看是不是卡在边界 → 是就紧急传送脱出。返回 True=已处理。

        老板口径（2026-12-06）：卡住后按 M 判断大地图位置是否在边界，紧急传送脱出。
        独立于 stuck_n：下面 _at_boundary 分支会在 stuck_n 累加之前就 return "到边界"，
        于是 stuck_n 永远涨不到 ESC_MAX_TRY+1，tp_escape 永远轮不到——历史上
        "传送从不触发"就是这么来的。这里用"时间 + 位移"自己计时，不看 stuck_n。

        force=True 用于「连续撞界」路径：那种情况已经确认贴着边界，不必再等 20s，
        但传送冷却仍然生效，避免传送-撞界-传送空转。
        """
        now = time.time()
        # ★ v52/F187：刚结束"给看护进程让位"的等待 → 重锚停滞计时。
        #   否则老板看几分钟回来，waited 早就 >STALL_SEC、moved=0，立刻走紧急传送。
        _seq = _RESUME_SEQ[0]
        if _SEQ_SEEN["stall"] != _seq:
            _SEQ_SEEN["stall"] = _seq
            self._stall_ref, self._stall_t0 = cur, now
            if not force:
                return False
        ref = getattr(self, "_stall_ref", None)
        t0 = float(getattr(self, "_stall_t0", 0.0) or 0.0)
        if ref is None or not t0:
            self._stall_ref, self._stall_t0 = cur, now
            if not force:
                return False
        moved = ref.dist(cur) if ref is not None else 0.0
        if not force:
            if moved >= STALL_MOVE:
                self._stall_ref, self._stall_t0 = cur, now
                return False
            waited = now - t0
            if waited < STALL_SEC:
                return False
        else:
            waited = now - t0 if t0 else 0.0
        if now < getattr(self, "_stall_tp_next", 0.0):
            log("   ⏳ 紧急传送冷却中（还剩 %.0fs）→ 本次不传送，交给上层继续绕行"
                % (getattr(self, "_stall_tp_next", 0.0) - now))
            return False
        self._stall_tp_next = now + STALL_TP_COOL
        self._stall_ref, self._stall_t0 = None, 0.0
        # 按 M 之前先松 W：带着 W 按 M，截图时角色还在往前飘，判出来的位置不是卡住的那个位置
        try:
            key_up(VK["W"])
            time.sleep(0.25)
        except Exception:
            pass
        log("   ⏱ 原地停滞 %.0fs（累计位移 %.1fm）→ 复核是不是卡在边界"
            % (max(0.0, waited), moved))
        # ★ 老板口径（2026-12-06 再次确认）：判界只认小地图红线，红线判不出才开 M 图；
        #   AP 距界（outline 距离）不作判界依据——它给的是区域轮廓距离，不是游戏红线，
        #   以前这里一旦给出"在边界"，卡住就直接传送了，属于误判来源之一。
        d = None
        at = None
        if at is None:
            # ★ 老板 2026-12-06：这里原来每次都硬开 M 图复核（2.2s 等图 + 0.9s 等关），
            #   紧接着传送又要开一次图，等于白开一次，"打开 M 地图卡很久"就是这个。
            #   能靠小地图红线/outline 判出来就不开图，判不出来才开。
            _st, _sd, _sw = "UNSEEN", None, ""
            try:
                _st, _sd, _sw = self.mm_state()
            except Exception:
                _st = "UNSEEN"
            # ★ v18：MAP 红线优先。距离场全域有效、不吃视野，卡住归因先看它，
            #   这样"卡在边界"和"卡在别的东西上"能分清楚，避免误判贴界就传送。
            _mbk2, _mbd3, _mbw3, _mbsafe3 = self.mb_state(cur)
            if _mbk2 != "UNSEEN":
                _mbd3a = abs(_mbd3 or 0.0)
                at = (_mbk2 == "HARD") or (_mbd3a < max(MAP_HARD_M, BOUND_STOP * 2.0))
                log("   MAP 红线判界：%s（距红线 %+.0fm）→ %s"
                    % (_mbk2, (_mbd3 or 0.0), "在边界" if at else "不在边界，不开 M 图"))
            _mb_far2 = (_mbk2 == "FREE" and abs(_mbd3 or 0.0) > MAP_FALSE_MM_M)
            if _st in ("WARN", "HARD"):
                if _mb_far2:
                    log("   小地图报 %s，但 MAP 距红线 %.0fm → 判小地图假报，不按边界处理"
                        % (_st, abs(_mbd3 or 0.0)))
                else:
                    at = True
                    log("   小地图红线 %s（%s）→ 在边界" % (_st, _sw or ""))
            elif _st == "OK":
                if _mbk2 == "HARD":
                    # MAP 是静态几何距离场，小地图看得见不等于没贴线（红线可能刚好在视野边缘外）
                    log("   小地图 OK，但 MAP 已判红线贴界/出界 → 以 MAP 为准，按在边界处理")
                    at = True
                else:
                    at = False
                    log("   小地图红线 OK（距界 %.0fm）→ 不在边界，不开 M 图" % (_sd or 0.0))
            else:
                # v25（2026-12-07）：红线不可见时的兜底，真值同样换成官方红线距离场。
                #   原来这里按区块 outline 24m 判，而 outline 与官方红线中位差 321.8m，
                #   会把"离真边界还 300m"的位置判成贴界 → 触发紧急传送。
                #   只认贴身（abs），界外远距不在此判。
                _bd2, _bsrc2 = self.bound_dist_any(cur)
                if _bd2 is not None:
                    _lim2 = MAP_HARD_M if _bsrc2 == "map" else max(BOUND_STOP * 2.0, 24.0)
                    at = abs(_bd2) < _lim2
                    log("   红线不可见 → 按%s距界 %.0fm 判：%s"
                        % ("官方红线" if _bsrc2 == "map" else "outline", _bd2,
                           "在边界" if at else "不在边界"))
                else:
                    at = None
            if at is None:
                log("   小地图与 outline 都判不出 → 开 M 图复核一次")
                at = self._bigmap_verify(cur)
        if at:
            key_up(VK["W"])
            log("   ⚠ 确认卡在边界（距界 %s）→ 紧急传送脱出，不再原地死磕"
                % (("%.0fm" % d) if d is not None else "未知"))
            try:
                if self.tp_escape("卡在边界，绕不出来"):
                    self._stall_ref, self._stall_t0 = None, 0.0
                    self.after_tp_lift("卡在边界")   # v22：落地先升高再飞，别从边界地面重新贴地起飞
                    return True
            except Exception as e:
                log("   紧急传送异常：%s" % e)
            return False
        log("   不在边界，是地形卡住 → 交给地形脱困，不传送")
        return False

    def area_lag_guard(self, cur, gone=0.0):
        """F264（老板 2026-12-13）：区域滞留传送脱离。

        与 stall_guard 的分工（老板要求：一定时间在某个区域缓慢运动也要传送脱离）：
          - stall_guard 只处理"完全不动"（STALL_SEC 内位移 < STALL_MOVE），而且**只有判出
            在红线边界才传送**；离红线远的地形卡墙它一律放行（"交给地形脱困，不传送"）。
          - 真机 08:00~08:04 就是后者：一直在动，但只在一小块地方反复磨地形、抬升脱障
            1~4 次循环往复，08:03:29 判界 FREE 距红线 286m → 不传送 → 到 08:04:25 被 F10 急停。
        本函数只看"空间滞留"：净位移始终没超出 AREA_TP_R 半径、滞留超过 AREA_TP_SEC 秒、
        且累计路程超过 AREA_TP_PATH（证明它在缓慢移动而不是完全静止）→ 直接传送脱离。
        传送沿用既有 tp_escape（就近/账本选门 + 落地升高 + 视角重立），不新造点击路径。
        返回 True = 本次已传送处理。
        """
        if not AREA_TP:
            return False
        try:
            now = time.time()
            ref = getattr(self, "_area_ref", None)
            pt = getattr(self, "_area_pt", None)
            if ref is None or pt is None:
                self._area_ref, self._area_pt = cur, cur
                self._area_t0, self._area_path = now, 0.0
                return False
            try:
                self._area_path = float(getattr(self, "_area_path", 0.0) or 0.0) + pt.dist(cur)
            except Exception:
                pass
            self._area_pt = cur
            _r = _cv(AREA_TP_R)
            _net = ref.dist(cur)
            _path_early = float(getattr(self, "_area_path", 0.0) or 0.0)
            _t_early = now - float(getattr(self, "_area_t0", now) or now)
            # ★ F307-B：绕圈比判据（先于原时间判据，能更早认清"绕不出去"）
            if AREA_CIRC_ON and now >= getattr(self, "_area_tp_next", 0.0):
                try:
                    _mpx0 = _m_per_px()
                    _pm = _path_early * _mpx0
                    _nm = _net * _mpx0
                    _ratio = (_pm / max(_nm, 1.0)) if _nm >= 1.0 else 1e9
                    if (_t_early >= _cv(AREA_CIRC_SEC) and
                            _pm >= _cv(AREA_CIRC_MIN_PATH) and
                            _ratio >= _cv(AREA_CIRC_RATIO)):
                        self._area_tp_next = now + AREA_TP_COOL
                        self._area_ref, self._area_pt = cur, cur
                        self._area_t0, self._area_path = now, 0.0
                        log("   🧭 绕圈判定 %.0fs：累计路程 %.0fm / 净位移 %.0fm = %.1f 倍"
                            "（>= %.1f 倍即判在原地绕圈）→ 传送脱离，不再本地死磕"
                            % (_t_early, _pm, _nm, _ratio, _cv(AREA_CIRC_RATIO)))
                        try:
                            key_up(VK["W"])
                            time.sleep(0.15)
                        except Exception:
                            pass
                        try:
                            if self.tp_escape("绕圈 %.0fs（路程/净位移 %.1f 倍）"
                                              % (_t_early, _ratio)):
                                self.after_tp_lift("绕圈滞留")
                                return True
                            log("   绕圈传送未成功（无可传送点）→ 稍后重试")
                        except Exception as e:
                            log("   绕圈传送异常：%s" % e)
                        return False
                except Exception as e:
                    log("   绕圈判定异常（本拍跳过）：%s" % e)
            if _net >= _r * (AREA_REOPEN_X if AREA_CIRC_ON else 1.0):
                # 已经真飞出这个区域 → 重新开窗（正常推进，不算滞留）
                self._area_ref, self._area_pt = cur, cur
                self._area_t0, self._area_path = now, 0.0
                return False
            _t = now - float(getattr(self, "_area_t0", now) or now)
            if _t < AREA_TP_SEC:
                return False
            _path = float(getattr(self, "_area_path", 0.0) or 0.0)
            if _path < _cv(AREA_TP_PATH):
                # 几乎没动 → 真静止，交给 stall_guard（它还要判边界），这里不抢
                self._area_t0 = now
                return False
            if now < getattr(self, "_area_tp_next", 0.0):
                log("   ⏳ 区域滞留传送冷却中（还剩 %.0fs）→ 继续本地脱困"
                    % (getattr(self, "_area_tp_next", 0.0) - now))
                self._area_t0 = now
                return False
            _mpx = _m_per_px()
            _net_m, _path_m = _net * _mpx, _path * _mpx
            self._area_tp_next = now + AREA_TP_COOL
            self._area_ref, self._area_pt = cur, cur
            self._area_t0, self._area_path = now, 0.0
            log("   🧭 区域滞留 %.0fs：一直在 %.0fm 半径内打转（净位移 %.0fm，累计路程 %.0fm）"
                "→ 传送脱离，不再本地死磕" % (_t, AREA_TP_R, _net_m, _path_m))
            try:
                key_up(VK["W"])
                time.sleep(0.15)
            except Exception:
                pass
            try:
                if self.tp_escape("区域滞留 %.0fs 未离开 %.0fm 范围" % (_t, AREA_TP_R)):
                    self.after_tp_lift("区域滞留")
                    return True
                log("   区域滞留传送未成功（无可传送点）→ 稍后重试")
            except Exception as e:
                log("   区域滞留传送异常：%s" % e)
            return False
        except Exception as e:
            log("   区域滞留检测异常（本拍跳过）：%s" % e)
            return False

    def _bigmap_verify(self, cur=None):
        """开一次 M 图复核玩家是否在地图边界（只在红线/outline 都判不出时才调用）。
        M 图上的传送点候选也顺手留给传送用，避免传送时再扫一遍。返回 True/False。"""
        try:
            import bigmap_check as bm
            shot = os.path.join(os.path.dirname(os.path.abspath(__file__)), "temp",
                                "stall_bigmap_%s.jpg" % time.strftime("%H%M%S"))
            info = bm.snap(self.hwnd, wait=1.6, save=shot)
            log("   " + bm.describe(info))
        except Exception as e:
            log("   大地图复核失败：%s" % e)
            return False
        if isinstance(info, dict) and info.get("closed") is False:
            # ★ 2026-12-06：大地图关不掉时必须立刻停手。图在屏幕上还继续飞/传送，
            #   按键全打在地图上，接着就是"人物不动 + AP 定位丢失"，外面却看不出原因。
            log("   ✖ 大地图关不掉（%s）→ 停手释放按键，不再带着地图飞行" % (info.get("why") or ""))
            try:
                key_up(VK["W"])
                safe_release()
            except Exception:
                pass
            raise SystemExit(3)
        if not isinstance(info, dict) or not info.get("ok"):
            return False
        # ★ 大地图已确认开着但没认出玩家标记时，不能当成"不在边界"：
        #   卡住+图开着，说明状态本来就异常，按"在边界"处理更安全（会走传送）。
        if not info.get("bigmap"):
            log("   没认成大地图（%s）→ 按在边界处理" % (info.get("why") or ""))
            return True
        _r = info.get("ratio")
        if _r is not None and _r > 0.15:
            log("   大地图红紫雾 %.1f%% → 判定在边界" % (_r * 100.0))
            return True
        _d = None
        try:
            _d = self._bound_dist(cur) if cur is not None else None
        except Exception:
            _d = None
        if _d is not None:
            log("   大地图复核：距界 %.0fm（v18：MAP 红线优先，次选 outline）→ %s"
                % (_d, "在边界" if _d <= BIGMAP_EDGE_M else "不在边界"))
            return _d <= BIGMAP_EDGE_M
        # 拿不到 AP 距界：玩家标记本身不给出米数，按"在边界"处理（老板口径：卡住尤其撞界卡死后传送）
        log("   大地图复核：无距界数据 → 按在边界处理")
        return True

    def bound_gate(self, cur, gone=0.0, deg=None, why=""):
        """v16：所有"边界收手 return"的统一闸门（老板 2026-12-06）。

        原来边界守卫里有 6 条 `return True, gone, "地图边界…"`，全部在卡住
        检测之前直接返回，结果是：
          撞界 → 交上层换目标 → 回头又朝同一条边界飞 → 再撞，
        也就是老板说的"转头脱离后回头又撞"，而且 tp_escape 永远轮不到。
        这里把"连续撞界次数"集中记账：前 BOUND_RETRY_MAX-1 次照旧交上层
        换目标；到第 BOUND_RETRY_MAX 次起不再换目标，按 M 复核位置，
        确认在边界就紧急传送脱出，并清零计数。
        """
        self.bound_stops = getattr(self, "bound_stops", 0) + 1
        if getattr(self, "_rescue_lock", False):
            return None                       # 自救动作期间的撞界不再走传送判定，防递归
        # ★ F302-D（2026-12-16）：F298 的反向直退窗口原来只在 HARD_STOP 分支里结算，
        #   航段中没进 HARD_STOP 时窗口会一直挂着——实测出现过"反向直退到时限
        #   （距界 35m→22m，205.0s）"，等于 3 分多钟的航向被这个旧窗口钉着。
        #   这里让窗口按时效老化：每次撞界检查一次，超过上限立刻关闭。
        try:
            if getattr(self, "_bb_on", False):
                _bb_age = time.time() - float(getattr(self, "_bb_t0", 0.0) or 0.0)
                if _bb_age >= BOUND_BACK_MAX_S:
                    self._bb_on = False
                    log("   ↩ 反向直退窗口超时（%.1fs 未结算，上限 %.0fs）→ 关闭，改走切线绕行"
                        % (_bb_age, BOUND_BACK_MAX_S))
        except Exception:
            pass
        # "连续"要有时效：隔了很久再撞一次，属于正常绕行，不能跟上一轮的
        # 撞界次数叠加，否则一场长距离扫图累计到 2 就被当成死循环乱传送。
        _bt = getattr(self, "_bound_t", 0.0)
        if _bt and time.time() - _bt > BOUND_RETRY_WINDOW:
            self.bound_stops = 1
            self._blind_slide_n = 0        # v27：撞界计数重开时，盲区计数一起归零
            self._pin_n = 0                # F302：隔了很久才再撞界 → 凸点长退额度重开
        self._bound_t = time.time()
        try:
            self.bound_note(cur, deg, why)
        except Exception:
            pass
        # ★ F302-C（2026-12-16 老板「卡在凸点无限绕圈」）：同一处反复撞界就走"凸点长退"。
        #   旧版每次沿边滑行"成功"都清 bound_stops，凸点处永远到不了卡死评估，
        #   实测 14:36-14:42 在同一带连撞 6 次、每次只净推 7~18m 也一直绕下去。
        try:
            if BOUND_PIN_ON and self._pin_check(cur):
                _pin_r = self._pin_escape(cur, deg)
                if _pin_r:
                    return _pin_r
        except KeyboardInterrupt:
            raise
        except Exception as _e:
            log("   （凸点滞留判定异常，按原逻辑处理：%s）" % _e)
        # 记下每个撞界落点：判断"是在沿边绕行"还是"原地死磕"的唯一依据
        _pts = getattr(self, "_bound_pts", None)
        if not isinstance(_pts, list):
            _pts = []
        if _bt and len(_pts) and _bt > getattr(self, "_bound_pts_t", 0.0) + BOUND_RETRY_WINDOW:
            _pts = []
        try:
            _pts.append((time.time(), float(cur.x), float(cur.y)))
            self._bound_pts_t = time.time()
        except Exception:
            pass
        _pts = _pts[-8:]
        self._bound_pts = _pts
        _span = 0.0
        try:
            if len(_pts) >= 2:
                _span = math.hypot(_pts[-1][1] - _pts[0][1], _pts[-1][2] - _pts[0][2])
        except Exception:
            _span = 0.0
        # ★ v19：贴边别停手——先沿边界切线滑走，滑动了就继续巡航（不算卡住、不传送）。
        #   旧版这里直接 return None 交上层换目标，结果"换目标→回头→再撞同一条边界"。
        if time.time() - getattr(self, "_slide_t", 0.0) > BOUND_SLIDE_COOL:
            self._slide_t = time.time()
            _mv = 0.0
            self._slide_blind = False     # v27：本轮没滑（冷却中）时别拿上一轮的盲标记误判
            try:
                _mv = self.bound_slide(cur, deg)
            except KeyboardInterrupt:
                raise
            except Exception as e:
                log("   沿边滑行异常：%s" % e)
                _mv = 0.0
            if _mv >= BOUND_SLIDE_MIN:
                log("   ✔ 沿边滑行 %.0fm 已离开贴边处 → 继续绕行（不传送）" % _mv)
                self.bound_stops = 0
                self._bound_pts = []
                self._blind_slide_n = 0
                return "地图边界(沿边滑行%.0fm，继续绕行)" % _mv
            # v27（2026-12-10）：滑不动先分清是"撞在凸角/夹缝"还是"根本取不到坐标"。
            #   后者（小地图可见但定位没出解）不该计入撞界，否则 2 次就顶满 BOUND_RETRY_MAX
            #   → 自救 → 传送到同一落点 → 再撞，3 分钟原地空转。盲区先等定位恢复。
            if getattr(self, "_slide_blind", False):
                self._slide_blind = False
                _bn = getattr(self, "_blind_slide_n", 0) + 1
                self._blind_slide_n = _bn
                if _bn <= BOUND_BLIND_SLIDE_MAX:
                    log("   ⚠ 沿边滑行未成立：定位暂盲（取不到可信坐标）第%d次 → 本次不计撞界，先等定位"
                        % _bn)
                    return "地图边界(定位暂盲第%d次，滑行不计撞界)" % _bn
                log("   ⚠ 定位暂盲已连续 %d 次（上限 %d）→ 不再等，按卡死/传送评估"
                    % (_bn, BOUND_BLIND_SLIDE_MAX))
            log("   ⚠ 沿边滑行只挪了 %.0fm → 进入卡死评估" % _mv)
        if self.bound_stops < BOUND_RETRY_MAX:
            return None
        # ★ 老板口径（2026-12-06）：撞界要绕路，不要碰边；只有真卡住才传送。
        #   还在移动 = 正常沿边绕行，绝不传送。
        if _span > BOUND_SAME_M:
            log("   ⛔ 连续第%d次撞界，但已经沿边界绕行 %.0fm → 继续换道绕，不传送"
                % (self.bound_stops, _span))
            self.bound_stops = 0
            self._bound_pts = []
            return "地图边界(连续撞界但仍在移动 %.0fm，继续绕行)" % _span
        # 原地死磕：先试自救绕行，救不动才算"卡住"，这时才允许传送
        log("   ⛔ 连续第%d次撞界且原地只挪了 %.0fm → 先自救绕行（不传送）"
            % (self.bound_stops, _span))
        key_up(VK["W"])
        _ok, _mv = False, 0.0
        try:
            _ok, _mv = self.bound_self_rescue(cur)
        except KeyboardInterrupt:
            raise
        except Exception as e:
            log("   自救异常：%s" % e)
        if _ok:
            log("   ✔ 自救绕出 %.0fm，已离开贴边 → 不传送" % _mv)
            self.bound_stops = 0
            self._bound_pts = []
            return "地图边界(撞界自救绕出%.0fm)" % _mv
        log("   ⚠ 自救绕行无效（最好也才 %.0fm）→ 确认卡在边界，按 M 复核后紧急传送" % _mv)
        key_up(VK["W"])
        try:
            hit = self.stall_guard(cur, gone, force=True)
        except Exception as e:
            log("   紧急传送异常：%s" % e)
            hit = False
        if hit:
            _n = self.bound_stops
            self.bound_stops = 0
            self._bound_pts = []
            self._block_n = 0
            return "连续撞界原地卡死→按M复核边界后紧急传送脱出(第%d次)" % _n
        return "地图边界(连续第%d次撞界，传送冷却中→继续绕行)" % self.bound_stops

    # ★ F302（2026-12-16）：凸点滞留判定 + 长退逃脱。老板原话"卡在凸点无限绕圈"。
    def _pin_check(self, cur):
        """同一处反复撞界吗？返回 True 表示判凸点死循环。"""
        if cur is None:
            return False
        now = time.time()
        _pp = getattr(self, "_pin_pts", None)
        if not isinstance(_pp, list):
            _pp = []
        _pp = [t for t in _pp if now - t[0] <= BOUND_PIN_WIN]
        _pp.append((now, float(cur.x), float(cur.y)))
        self._pin_pts = _pp[-12:]
        try:
            _cl = [(x, y) for (t, x, y) in self._pin_pts
                   if math.hypot(x - cur.x, y - cur.y) <= BOUND_PIN_R]
        except Exception:
            return False
        if len(_cl) < BOUND_PIN_N:
            return False
        _xs = [p[0] for p in _cl]
        _ys = [p[1] for p in _cl]
        _span = math.hypot(max(_xs) - min(_xs), max(_ys) - min(_ys))
        if _span > BOUND_PIN_M:
            return False
        log("   ⚠ 凸点滞留：%.0fs 内同一处（落点跨度仅 %.0fm）撞界 %d 次 → 判凸点死循环"
            % (BOUND_PIN_WIN, _span, len(_cl)))
        return True

    def _pin_escape(self, cur, deg=None):
        """凸点逃脱：朝地图中心/内陆方向长退一段，绕开尖端后再交上层重规划。

        返回字符串＝已脱困（上层继续绕行，不传送）；返回 None＝没脱困，交回原逻辑。
        """
        _n = int(getattr(self, "_pin_n", 0)) + 1
        self._pin_n = _n
        self._pin_pts = []
        if _n > BOUND_PIN_MAX:
            log("   ⚠ 凸点长退已试 %d 次仍未脱困 → 交卡死/传送评估" % (_n - 1))
            return None
        _dir = None
        try:
            _st, _dm, _mwhy, _safe = self.mb_state(cur)
            _dir = _safe
        except KeyboardInterrupt:
            raise
        except Exception:
            _dir = None
        if _dir is None:
            try:
                _dir = center_escape_dir(cur)
            except Exception:
                _dir = None
        if _dir is None:
            log("   ⚠ 凸点长退：拿不到朝内陆方向 → 交回原逻辑")
            return None
        p0 = read_pos(timeout=1.2) or cur
        try:
            self.turn_to(float(_dir))
        except KeyboardInterrupt:
            raise
        except Exception:
            pass
        p1 = read_pos(timeout=1.0) or p0
        _sec = self.hold_for(BOUND_PIN_ESCAPE_M)
        log("   🏃 凸点长退：朝内陆 %.0f°，目标 %.0fm（约 %.1fs）" % (float(_dir), BOUND_PIN_ESCAPE_M, _sec))
        try:
            key_down(VK["W"])
            _t0 = time.time()
            _v = max(self.speed(), 1.0)
            _seg = max(0.15, min(0.40, BOUND_SEG_M / _v))
            while time.time() - _t0 < _sec + 1.0:
                time.sleep(_seg)
                if safe_release():          # 急停优先
                    break
            key_up(VK["W"])
        finally:
            release_all()
        time.sleep(0.35)
        nxt = read_pos(timeout=1.5)
        if nxt is None:
            log("   ⚠ 凸点长退：取不到坐标，无法判定")
            return "地图边界(凸点长退，定位暂盲)"
        _mv = math.hypot(nxt.x - p1.x, nxt.y - p1.y)
        self.bound_stops = 0
        self._bound_pts = []
        self._blind_slide_n = 0
        log("   ✔ 凸点长退 %.0fm（朝内陆 %.0f°）→ 交给上层重规划" % (_mv, float(_dir)))
        return "地图边界(凸点长退%.0fm，继续绕行)" % _mv

    def bound_self_rescue(self, cur, m=BOUND_RESCUE_M):
        """撞界但不传送的自救：抬升松地，朝"远离红线/朝内陆"方向绕出去。

        返回 (是否已离开贴边, 最大位移)。自救期间关闭 bound_gate 的传送判定，
        避免"自救动作本身又撞界 → 层层递归 → 又传送"。
        """
        if getattr(self, "_rescue_lock", False):
            return False, 0.0
        self._rescue_lock = True
        # 大肥鱼 2026-12-06：ignore_bound 不能无限放行，否则等于把"这个方向飞不出去"
        #   的结论全部作废，又朝已证实的边界硬飞。每个方向只放行第一次，第二次仍走短路。
        if not hasattr(self, "_rescue_ig"):
            self._rescue_ig = {}
        # 大肥鱼 2026-12-06 复核：_rescue_ig 跨调用累积会让第二轮自救全部走
        #   bound_blocked 短路（实测第二轮等于没跑）。每轮自救开始必须清零。
        self._rescue_ig = {}
        _rescue_t0 = time.time()
        best, dirs = 0.0, []
        try:
            # ★ v18（2026-12-06）：MAP 红线梯度方向优先。距离场梯度"朝环内更深处"，
            #   是全局几何给出的最可信脱困方向——小地图经常看不见红线（>53m 或 UNSEEN），
            #   取不到方向时旧逻辑只能兜底朝地图中心，容易又撞回另一段墙。
            try:
                _ms, _mdm, _mwhy, _msafe = self.mb_state(cur)
                if _msafe is not None:
                    dirs.append(float(_msafe) % 360.0)
                    log("   自救：MAP 红线给出朝内陆 %.0f°（距红线 %.0fm）"
                        % (_msafe, abs(_mdm or 0.0)))
            except Exception:
                pass
            to = None
            try:
                # ★ 这里原来写的是 mm_state() 的第 2 个返回值当方向用——那是"距界米数"，
                #   不是方向角。取错字段会让自救朝一个随机角度飞，等于白救。改从探测结果取 to_deg。
                _info = self.mm_probe()
                if _info and _info.get("to_deg") is not None:
                    to = float(_info["to_deg"])
            except Exception:
                to = None
            if to is not None:
                dirs.append((to + 180.0) % 360.0)     # 背向红线
            try:
                cd, _cd = center_escape_dir(cur)
                if cd is not None:
                    dirs.append(float(cd) % 360.0)    # 朝内陆
            except Exception:
                pass
            if not dirs:
                # 兜底（2026-12-06）：红线被判成地形(TERRAIN)、区域轮廓又取不到时，
                # 原逻辑 dirs 为空 → 一个方向都没试就 return (False, 0.0)，
                # 上层只看到"自救无效"，现场表现就是撞界后人物原地不动。
                # 这里退化为"朝地图中心方向"，至少保证有一次真实位移。
                try:
                    _cyx = 4096.0
                    _bd = math.degrees(math.atan2(-(_cyx - cur.y), _cyx - cur.x)) % 360.0
                    dirs.append(_bd)
                    log("   自救：红线/区域轮廓都取不到方向 → 朝地图中心 %.0f° 兜底" % _bd)
                except Exception:
                    pass
            for d in list(dirs):
                dirs.append((d + 90.0) % 360.0)
                dirs.append((d + 270.0) % 360.0)
            seen = []
            for d in dirs:
                if any(abs(((d - s + 180.0) % 360.0) - 180.0) < 25.0 for s in seen):
                    continue
                seen.append(d)
                if len(seen) > 4:
                    break
            for d in seen:
                _p = panic()
                if _p:
                    raise KeyboardInterrupt("急停：" + _p)
                # 大肥鱼 2026-12-06：4 方向轮询必须有总时长上限。贴边速度掉到 1.1m/s 时
                #   光靠 advance 的 deadline 会在"慢速贴边爬"里磨很久，期间既不脱困也不传送，
                #   现场表现仍是"撞到边境线不动"。超时就认命交回上层走传送判定。
                if time.time() - _rescue_t0 > BOUND_ESCAPE_TOTAL_MAX:
                    log("   自救：已耗时 %.0fs 仍无脱困方向 → 停手交回上层（传送判定）"
                        % (time.time() - _rescue_t0))
                    return False, best
                try:
                    self.press_lift(2)      # 贴边处地形多，抬 1 轮不够；抬 2 轮把高度拉开再走
                except Exception:
                    pass
                base = read_pos() or cur
                tgt = Pos(base.x + m * math.cos(math.radians(d)),
                          base.y - m * math.sin(math.radians(d)))
                # 2026-12-06：绕行必须带 ignore_bound=True。否则这个方向只要有历史撞界记录，
                #   advance 会直接短路返回 0m，四个方向全"实际 0m"，人就一直停在边界。
                # low=False：贴边界一圈常是山崖/石堆，低空只能挪 6~12m 就撞障收手，
                #   脱困要按转场处理先高飞，等离开贴边再回低空。
                # ignore_bound 每方向只放行一次（见上面 _rescue_ig 说明）。
                _igk = int(round(d)) % 360
                _igc = int(self._rescue_ig.get(_igk, 0))
                self._rescue_ig[_igk] = _igc + 1
                _ok, d_d, _w2 = self.advance(m, tgt, deg=d, low=False, ignore_bound=(_igc < 1))
                # 位移要按 read_pos 前后差算：advance 的 d_d 是朝目标方向的投影，
                #   贴边滑移时投影可能是 0，但人其实挪开了，按 d_d 判会误报"自救无效"。
                _after = read_pos() or base
                real = base.dist(_after) if base and _after else float(d_d or 0.0)
                best = max(best, float(real or 0.0))
                log("   自救：朝 %.0f° 绕 %.0fm（报告 %.0fm / 实测 %.0fm）"
                    % (d, m, float(d_d or 0.0), float(real or 0.0)))
                _off, _bd, _mv_deg = True, 999.0, None
                try:
                    _st2, _bd2, _w2s = self.mm_state()
                    # 大肥鱼 2026-12-06 复核（第二轮）：WARN 不能算"已离开"。
                    #   WARN 是"距界 15~55m"，人还在预警带里；把 WARN 当脱困会产生新的假成功
                    #   （贴边滑 8m → 判脱困 → 清零计数 → 又朝同方向飞 → 沿红线爬行永不传送）。
                    # v18：mm_state 从不返回 "OK"（只有 FREE/WARN/HARD/UNSEEN），原 `_off = (_st2=="OK")`
                    #   是死分支 → 永远算没脱困。改按 MAP 红线为准，MAP 判不出才用小地图 FREE。
                    _off = (_st2 == "FREE")
                    _bd = float(_bd2 or 0.0)
                    _pp2 = _after if _after is not None else base
                    if _pp2 is not None:
                        _mk2, _md2v, _mw2, _msf2 = self.mb_state(_pp2)
                        if _mk2 == "FREE":
                            _off = abs(float(_md2v or 0.0)) > MAP_WARN_M
                            _bd = abs(float(_md2v or 0.0))
                        elif _mk2 in ("WARN", "HARD"):
                            _off = False
                            _bd = abs(float(_md2v or 0.0))
                except Exception:
                    _st2 = None
                # 方向判据：位移方向 vs 朝红线方向。夹角 < 45° 说明是往红线里顶或贴着切线滑，
                #   位移再大也不算脱困（老板口径：贴边滑不算脱离，只有真卡住才传送，但也别假装成功）。
                if base is not None and _after is not None and to is not None:
                    try:
                        _mv_deg = bearing(base, _after)
                        _dd = abs(((float(_mv_deg) - float(to) + 180.0) % 360.0) - 180.0)
                        if _dd < BOUND_RESCUE_DIR_TOL:
                            _off = False
                            log("   自救：位移方向 %.0f° 与红线方向 %.0f° 仅差 %.0f° → 判沿边滑行，不算脱困"
                                % (float(_mv_deg), float(to), _dd))
                    except Exception:
                        _mv_deg = None
                # 单方向滑行上限：挪了很远但红线还在 WARN/HARD，就是沿红线滑，继续换方向。
                _slide = (float(real or 0.0) >= BOUND_RESCUE_SLIDE_MAX and _st2 in ("WARN", "HARD"))
                # 2026-12-06：光看位移不够。贴着边界飞时方向会被地形吃掉，人可能只是
                #   沿边滑了 54m，红线照样在 15m 以内——现场看还是"卡在边境线"。
                #   要位移够 且 红线真的离开，才算脱困；否则继续换下一个方向。
                # 大肥鱼 2026-12-06 复核：判据取"或"，不要"且"。
                #   贴边合法绕行时位移够 30m 但红线仍在，那是沿边滑行，老板口径不算撞死；
                #   反过来红线已离开也不必再纠缠位移。用"且"会在沿边合法绕行时反复空转。
                if float(real or 0.0) >= BOUND_RESCUE_OK or \
                        (_off and float(real or 0.0) >= BOUND_RESCUE_MIN):
                    log("   自救：判定脱困（本次位移 %.0fm，红线%s）"
                        % (float(real or 0.0), "已离开" if _off else "仍贴 %.0fm" % _bd))
                    return True, best
                log("   自救：挪了 %.0fm 但仍贴边（红线距界 %.0fm）→ 继续换方向" % (best, _bd))
            return False, best
        finally:
            self._rescue_lock = False

    def bound_visual_veto(self, spd=None, tag=""):
        """F210：红线判据降权——把"红线贴界"交给学习碰撞框架复核一次。

        只在三条同时成立时否决红线（返回 True）：
          1) 视觉遮挡通道没报遮挡（visual_hint 为 none，且通道状态不在撞障态）；
          2) 本轮视觉撞障累计次数没有增长（近期没真撞过东西）；
          3) 实测速度 ≥ BOUND_VIS_VETO_SPD（人还在飞，不是被墙死死顶住）。
        否决后红线降级为预警：只记录 + 朝内陆改道，不收手、不传送。
        视觉通道一旦报遮挡/近期真撞过 → 一律维持原红线判据（真墙优先）。
        """
        if not BOUND_VIS_VETO or collide_learn is None:
            return False
        try:
            if collide_learn.visual_hint() != "none":
                return False
            _st = (collide_learn.visual_stats() or {}).get("state")
            if _st and str(_st).lower() in ("hit", "blocked", "stuck", "collide", "slip"):
                return False
        except Exception:
            return False
        _v = spd
        if _v is None:
            # F216：优先用 advance 推进循环每拍独立量的真实速度（3.5s 内有效），
            #   _last_spd 只作兜底——它由姿态看门狗顺带写，真机上常年 0，会把降权判死。
            _sv = getattr(self, "_spd_now", None)
            if isinstance(_sv, tuple) and _sv and (time.time() - _sv[0]) <= 3.5:
                _v = _sv[1]
            else:
                _v = getattr(self, "_last_spd", 0.0) or 0.0
        if float(_v) < BOUND_VIS_VETO_SPD:
            # F266：低速样本不给否决权，但要留痕——否则现场只看到"红线判贴界"却没降权，
            #   分不清是视觉通道报了遮挡、还是速度不够。
            _dlog("bnd_vis_veto_low",
                  "   红线判贴界、学习碰撞无证据，但实测仅 %.1f m/s（< %.1f 门槛）→ 不降权，维持红线判据"
                  % (float(_v), BOUND_VIS_VETO_SPD), gap=4.0)
            return False
        if getattr(self, "_vis_hits", 0) > getattr(self, "_bvv_vis_ref", 0):
            return False
        self._bvv_vis_ref = getattr(self, "_vis_hits", 0)
        self._bvv_n = getattr(self, "_bvv_n", 0) + 1
        # F252：_dlog 是模块级节流日志函数，不是 Pilot 方法，禁止写 self._dlog
        _dlog("bnd_vis_veto",
                   "   红线判贴界但学习碰撞无证据（视觉通道无遮挡、实测 %.1f m/s 在飞）"
                   "→ 红线降权为预警，改道继续飞，不收手不传送（第 %d 次）"
                   % (float(_v), self._bvv_n),
                   gap=4.0)
        return True

    def _at_boundary(self, pt):
        """v15：当前点是否已进入"该绕行"的红线范围。

        口径与主守卫完全一致（同一个 Guard、同一个 state），不再出现
        "advance 说贴边、_at_boundary 说没贴"的双标。outline 只在
        红线看不见（UNSEEN）时做兜底，且永不否决红线。
        """
        try:
            st, _d, _why = self.mm_state()
        except Exception:
            st = "UNSEEN"
        # ★ v24（2026-12-07 老板口径）：WARN 是预警带不是边界。旧版 WARN 也返回 True，
        #   于是"预警范围内速度一慢"就被判成贴界 → 中止切人 / 触发紧急传送，
        #   现场就是"在红线范围内不能动、卡住、反复传送"。这里只认真 HARD。
        if st == "HARD":
            # F210：先过学习碰撞通道。视觉一路无遮挡 + 实测还在飞 → 红线降权，不判贴界。
            # F216：速度传 None，让函数内部优先取 advance 量的 _spd_now（_last_spd 常年 0）。
            if self.bound_visual_veto(None, "at_boundary"):
                return False
            return True
        if st == "UNSEEN":
            # v25：红线看不见时用官方红线距离场兜底判界（全域可用、有符号），
            #   不再拿区块划分线 outline 按 24m 判贴边（那个基准与真实边界差 300m+）。
            #   这里只认"贴身"：用 abs()，界外远距不在此判「卡在边界」，保留原有行为，
            #   免得一出远界就触发传送脱出。
            _bd, _bsrc = self.bound_dist_any(pt)
            if _bd is not None:
                _lim = MAP_HARD_M if _bsrc == "map" else max(BOUND_STOP * 2.0, 24.0)
                return abs(_bd) < _lim
            return False
        return False

    def ui_guard(self, pt=None):
        """v13：飞行中切人的安全闸。

        切人时 W 不松、角色仍在飞，一次刷新要 5 秒；这期间 advance 的边界守卫是阻塞的。
        所以每按完一个数字键回来看一眼：已贴边界 → 立刻中止剩余切换，让主循环马上进入
        边界处理，避免"切人这 5 秒把角色顶到墙/边界上"。
        """
        try:
            c = read_pos(timeout=0.8)
        except Exception:
            c = None
        if c is None:
            return False
        try:
            if self._at_boundary(c):
                return True
        except Exception:
            pass
        try:
            st, _d, _w = self.mm_state()
            if st == "UNSEEN":
                # v25：同 _at_boundary，红线不可见时兜底真值改用官方红线距离场，
                #   只认贴身（abs），界外远距不在此判。
                _bd, _bsrc = self.bound_dist_any(c)
                if _bd is not None and abs(_bd) < (MAP_HARD_M if _bsrc == "map"
                                                   else BOUND_STOP * 2.5):
                    return True
        except Exception:
            pass
        return False

    # ---- v13：边界命中记录（撞到就是撞到，写盘供上层避让与人工核对）----
    def bound_note(self, cur, deg, why=""):
        """记一次"到边界"：内存 + 落盘 boundary_hits.json，并写一条日志。"""
        try:
            item = {"x": round(getattr(cur, "x", 0.0), 1),
                    "y": round(getattr(cur, "y", 0.0), 1),
                    "h": round(getattr(cur, "h", 0.0), 1),
                    "deg": None if deg is None else round(float(deg), 1),
                    "why": why or "",
                    "_ts": time.time(),      # v19：方向封禁的时效判据（见 bound_blocked）
                    "t": time.strftime("%Y-%m-%d %H:%M:%S")}
            self.bound_hits.append(item)
            log("   ⛔ 到达地图边界 @ (%.0f,%.0f) %s（本进程第 %d 次，累计 %d 次）→ 收手不硬飞"
                % (item["x"], item["y"], item["why"], self.bound_stops, len(self.bound_hits)))
            path = bound_hits_path()
            old = []
            if path and os.path.exists(path):
                try:
                    with open(path, "r", encoding="utf-8") as f:
                        old = json.load(f).get("hits", [])
                except Exception:
                    old = []
            old.append(item)
            if path:
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
                    json.dump({"updated": item["t"], "hits": old[-400:]}, f,
                              ensure_ascii=False, indent=1)
        except Exception as e:
            log("   （边界记录写入失败：%s）" % e)

    def bound_blocked(self, pt, deg=None, tol=90.0, span=60.0):
        """当前点朝 deg 方向是否已被记过的边界挡住（撞过一次就别再往那个方向硬飞）。

        v19：加时效——命中记录超过 BOUND_BLOCK_COOL 秒就不再拦路。
        旧版是永久封禁：在某个凸角撞过一次，飞出去绕一圈回来，同一片空域仍被判"挡住"，
        表现为"到处都被挡、怎么转都不走"，也是原地卡死的帮凶。
        """
        if deg is None:
            return False
        _now = time.time()
        for it in self.bound_hits[-200:]:
            _ts = it.get("_ts")
            if _ts is not None:
                try:
                    if _now - float(_ts) > BOUND_BLOCK_COOL:
                        continue
                except Exception:
                    pass
            d = math.hypot(it["x"] - pt.x, it["y"] - pt.y)
            if d > tol:
                continue
            if it.get("deg") is None:
                return True
            if abs(wrap(deg, it["deg"])) < span:
                return True
        return False

    def focus(self):
        if not activate(self.hwnd, 4.0):
            raise RuntimeError("游戏切不到前台，已停止（不向非游戏窗口发键）")
        # 锁定句柄失效（UI 重启/窗口重建）→ 按标题重锁，客户区坐标继续有效
        if self.wl is not None:
            h = self.wl.ensure(verbose=True)
            if h:
                self.hwnd = h

    # ---- 高度 ----
    def press_low(self):
        """主动下降。默认策略下禁止使用：低空会掉进 BOSS 圈触发战斗。"""
        if ALT_HOLD:
            return
        if no_descend(read_pos(0.6)):              # F168：金色 BOSS 区域连旧策略也不许压
            return
        try:
            key_down(VK["CTRL"]); time.sleep(LOW_HOLD); key_up(VK["CTRL"])
        finally:
            release_all()

    def pitch(self, px, wt=0.02, force=False):
        """鼠标俯仰微调视角：px<0 抬头（爬升更前倾），px>0 低头（压低）。
        用户实测：鼠标上下移动能改变飞行方向与高度，比纯按键更细腻。

        F167 锁视角（老板 2026-12-09 口径）：传送落地后游戏会把摄像机强制摆正到正前方，
        从那一刻起**视角就是基准**，不再让任何业务逻辑去动垂直方向。
        除 force=True 的天空救急外，本函数直接拦截、一个像素都不挪：
        转场前抬头、脱困抬头、控高配合俯仰这些历史调用点全部失效（这正是首测镜头朝天的根因）。
        """
        if not int(px):
            return                    # F196：PITCH_PX=0 时所有俯仰配合点都走这里，不发鼠标事件、不刷拦截日志
        if VIEW_LOCK and not force:
            n = getattr(self, "_pl_block", 0) + 1
            self._pl_block = n
            if n <= 5:
                log("   🔒 锁视角：拦下俯仰 %+dpx（视角保持水平，高度只用 SPACE/CTRL）" % px)
            return
        if not MOUSE_PITCH:
            return
        try:
            mouse_move(0, px)
            time.sleep(wt)
        except Exception:
            pass

    def view_lock_rearm(self, tag=""):
        """F167：视角基准重设。传送落地/起飞前游戏会把摄像机强制摆正，
        此刻清掉救急冷却与拦截计数，把"水平视角"重新记为基准。"""
        self._pl_next = 0.0
        self._pl_block = 0
        # F190-C：新段/新起飞的视角基准 —— 贴地俯视次数与冷却一并归零，
        # 否则上一段压下去的 3 次额度会带到下一段，越飞越低头。
        self._pv_n = 0
        self._pv_next = 0.0
        # F255：镜头朝地救急的次数与冷却一起归零 —— 新段/新传送落地后视角刚被游戏摆正，
        # 上一段攒的抬头额度不能带过来（否则新段一开局就可能多发一次不必要的抬头）。
        self._gl_n = 0
        self._gl_next = 0.0
        if VIEW_LOCK:
            log("   🔒 视角已锁定（%s）：摄像机已摆正到正前方，后续垂直视角不再改动"
                % (tag or "重设基准"))
        return VIEW_LOCK

    def sky_trim(self):
        """天空帧纠正：画面里看不到地面（纯天空/高空视角）→ 低头 + 短降，把视角拉回大地。
        返回 True 表示本次已做纠正（调用方应跳过本次巡航抬升）。"""
        if not SKY_ALT_GUARD or sparkle_watch is None:
            return False
        now = time.time()
        if now < getattr(self, "_sky_next", 0.0):
            return False
        try:
            st = sparkle_watch.sky_state()
        except Exception:
            return False
        _blue = float(st.get("blue", 0.0) or 0.0)
        _gnd = float(st.get("ground", 1.0) or 0.0)
        _is_sky = bool(st.get("sky"))
        if VIEW_LOCK:
            # F169：锁视角下判据必须收紧。blue 是"上 60% 画面天空占比"，平飞时本来就 0.90+，
            # 沿用旧 sky 判据会把正常平飞误判成"看不到地面"，于是反复短降 → 贴地。
            _is_sky = (_blue >= LOCK_SKY_BLUE and _gnd <= LOCK_SKY_GROUND)
        if not _is_sky:
            self._sky_tick = 0                # 回到能看到地面，下次再入天空可重新短降
            return False
        self._sky_tick = getattr(self, "_sky_tick", 0) + 1
        self._sky_next = now + SKY_ALT_COOLDOWN
        if no_descend(read_pos(0.6)):
            self._sky_next = now + SKY_ALT_COOLDOWN * 3
            return False                      # BOSS 圈内不下降，只等飞过去
        if VIEW_LOCK:
            # F169：锁视角＝垂直视角不动。这里只做短降，绝不再 force 低头——
            # 复测就是这条路径把视角压下去，压低后 CTRL 又一路降，最后贴地飞行。
            log("   高度纠正：纯天空（blue=%.2f ground=%.2f）→ 只短降不低头（锁视角）" % (_blue, _gnd))
        else:
            self.pitch(SKY_ALT_PITCH, force=True)  # 低头压视角，让地面回到画面中（F167：属天空救急，放行）
        desc = 0.0
        if now >= float(getattr(self, "_high_until", 0.0) or 0.0):
            # v9：高飞窗口内只低头，不再降高（刚抬起来又要降，等于白抬）
            if self._sky_tick == 1:
                desc = SKY_ALT_DESCEND            # 刚转入天空：低头 + 短降
            elif self._sky_tick <= SKY_ALT_DESC_TICKS:
                # 持续还是天空＝确实太高，继续小步降（受冷却节流，不会硬砸地面）
                desc = SKY_ALT_DESCEND * SKY_ALT_DESC_KEEP
        if desc > 0:
            try:
                key_down(VK["CTRL"]); time.sleep(desc); key_up(VK["CTRL"])
            finally:
                release_all()
        try:
            log("   高度纠正：画面无地面（blue=%.2f lowgrad=%.2f ground=%.2f）→ 低头%s"
                % (st.get("blue", 0), st.get("lowgrad", 0), st.get("ground", 0),
                   ("+降 %.2fs（第 %d 次）" % (desc, self._sky_tick)) if desc else ""))
        except Exception:
            pass
        return True

    def look_ground(self, st=None):
        """镜头对地闭环：画面里地面占比太低＝镜头正对天空/远景，地上的闪光精灵根本不会进画面。
        这种情况未必是高度太高（很多时候高度不高、只是视角抬起来了），所以先压镜头、暂不降高度。
        返回 True 表示本次已在调镜头。"""
        if not ALT_LOOKDOWN or sparkle_watch is None:
            return False
        if VIEW_LOCK:
            # F169：锁视角＝垂直视角一律不动。这条"看不见地面就低头+降高"的闭环
            # 是复测里视角被压低、最终贴地的直接路径，锁视角下整条停用。
            return False
        now = time.time()
        if now < getattr(self, "_look_next", 0.0):
            return False
        if st is None:
            try:
                st = sparkle_watch.sky_state()
            except Exception:
                return False
        gnd = float(st.get("ground", 1.0) or 0.0)
        if gnd >= ALT_GROUND_MIN:
            self._look_tick = 0                   # 地面已回到画面，计数归零
            return False
        tick = getattr(self, "_look_tick", 0)
        if ALT_LOOK_TRIES > 0 and tick >= ALT_LOOK_TRIES:
            self._look_next = now + ALT_LOOK_EVERY * 3
            log("   高度纠正：镜头已压到俯视极限（地面仅 %d%%），暂停继续低头" % int(gnd * 100))
            return False
        if no_descend(read_pos(0.6)):
            return False
        self._look_tick = tick + 1
        self._look_next = now + ALT_LOOK_EVERY
        self.pitch(ALT_LOOK_PITCH)                # 低头：把大地拉回画面中心
        # 地面占比越低＝高度越高；光压镜头到极限也就那点地面，必须同时把高度降下来
        desc = 0.0
        st_dt = now - float(getattr(self, "_stuck_t", 0.0) or 0.0)
        if now >= float(getattr(self, "_high_until", 0.0) or 0.0) \
                and (ALT_LOOK_STUCK_PAUSE <= 0 or st_dt >= ALT_LOOK_STUCK_PAUSE):
            miss = 1.0 - (gnd / ALT_GROUND_MIN if ALT_GROUND_MIN > 0 else 0.0)
            miss = min(1.0, max(0.0, miss))
            desc = ALT_LOOK_DESC_MIN + (ALT_LOOK_DESC_MAX - ALT_LOOK_DESC_MIN) * miss
            try:
                key_down(VK["CTRL"]); time.sleep(desc); key_up(VK["CTRL"])
            finally:
                release_all()
        try:
            log("   高度纠正：镜头未对准大地（地面 %d%%、天空蓝 %d%%）→ 低头 %dpx%s（第 %d 次）"
                % (int(gnd * 100), int(float(st.get("blue", 0) or 0) * 100), ALT_LOOK_PITCH,
                   ("+降 %.2fs" % desc) if desc > 0 else "（刚脱困，暂不降高）", self._look_tick))
        except Exception:
            pass
        return True

    # ---- 近地巡航：地物流速闭环（无绝对高度时的等效控高） ----
    _FLOW_ROI = (0.22, 0.40, 0.78, 0.80)   # 采样区（去掉左上小地图、底部 HUD、左右边缘）

    def _flow_shift(self, a, b):
        """两帧地物平均位移（px）。前飞速度基本恒定时，位移 ∝ 1/高度。"""
        import cv2, numpy as np
        h, w = a.shape[:2]
        x0, y0, x1, y1 = (int(w * self._FLOW_ROI[0]), int(h * self._FLOW_ROI[1]),
                          int(w * self._FLOW_ROI[2]), int(h * self._FLOW_ROI[3]))
        ra = cv2.cvtColor(a[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
        rb = cv2.cvtColor(b[y0:y1, x0:x1], cv2.COLOR_BGR2GRAY)
        ra = cv2.resize(ra, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA).astype(np.float32)
        rb = cv2.resize(rb, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA).astype(np.float32)
        win = np.outer(np.hanning(ra.shape[0]), np.hanning(ra.shape[1])).astype(np.float32)
        (dx, dy), resp = cv2.phaseCorrelate(ra * win, rb * win)
        return math.hypot(dx, dy) * 2.0, float(resp)      # 折回原分辨率像素

    def flow_probe(self):
        """飞行中连续抓 ALT_FLOW_TRIES+1 帧做相位相关，取中位数作为地物流速样本。
        流速越小＝飞得越高。返回样本值，失败返回 None。"""
        if sparkle_watch is None:
            return None
        frames = []
        try:
            for _ in range(ALT_FLOW_TRIES + 1):
                img = sparkle_watch.grab(self.hwnd)
                if img is None:
                    return None
                frames.append(img)
                time.sleep(ALT_FLOW_DT)
        except Exception:
            return None
        ds, rs = [], []
        try:
            for a, b in zip(frames[:-1], frames[1:]):
                d, r = self._flow_shift(a, b)
                ds.append(d); rs.append(r)
        except Exception:
            return None
        if not ds:
            return None
        ds.sort()
        d = ds[len(ds) // 2]
        resp = max(rs)
        hist = self.__dict__.setdefault("_flow_hist", [])
        hist.append(d)
        del hist[:-ALT_FLOW_HIST]
        try:
            st = sparkle_watch.sky_state(frames[-1])
        except Exception:
            st = {}
        try:
            import cv2, numpy as np
            low = cv2.cvtColor(frames[-1][int(frames[-1].shape[0] * 0.45):], cv2.COLOR_BGR2GRAY)
            sharp = float(cv2.Laplacian(low, cv2.CV_32F).var())
        except Exception:
            sharp = 0.0
        peak = self._flow_peak()
        rec = dict(t=round(time.time(), 1), d=round(d, 2), peak=None if peak is None else round(peak, 2),
                   n=len(hist), resp=round(resp, 3),
                   tick=getattr(self, "_near_tick", 0),
                   debt=round(getattr(self, "_lift_debt", 0.0), 2),
                   blue=round(st.get("blue", 0), 3), ground=round(st.get("ground", 0), 3),
                   lowgrad=round(st.get("lowgrad", 0), 3), sky=bool(st.get("sky")),
                   sharp=round(sharp, 1))
        try:
            p = os.path.join(LOG_DIR, ALT_FLOW_JSONL)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except Exception:
            pass
        try:
            log("   ⇅ 地物流速 %.1fpx（峰值 %s，样本 %d，%s，累计降 %.1fs）"
                % (d, "-" if peak is None else "%.1f" % peak, len(hist),
                   rec["state"], rec["desc_total"]))
        except Exception:
            pass
        return d

    def _flow_peak(self):
        """历史流速的鲁棒峰值（=历史上飞到最低时的流速）。排除当前样本，样本多时舍掉最高点抗尖峰。"""
        hist = getattr(self, "_flow_hist", None)
        if not hist or len(hist) < 4:
            return None
        s = sorted(hist[:-1])
        if not s:
            return None
        return s[-2] if len(s) >= 6 else s[-1]

    def alt_near_trim(self):
        """近地巡航（以"精灵可见"为闭环的控高）：
        游戏拿不到真实高度，所以不测高度，而用唯一真实的信号——闪光精灵 UI 能不能命中——
        来判断当前高度是否合适：
        1) 最近 ALT_VISIBLE_SEC 内命中过闪光 UI  → 高度已经够低，立刻停止压降、清零欠账，
           并把高度交回常规巡航（返回 False），避免一路下砸贴地卡地形导致走不动；
        2) 长时间没命中且画面还是天空        → 走 sky_trim 的低头+短降；
        3) 长时间没命中但画面有地面          → 按节拍轻降（启动先压一记 ALT_NEAR_BOOT），
           连续降 ALT_BLIND_TICKS 次仍无命中就认为该区域本来没精灵，暂停压降 ALT_VISIBLE_COOL 秒；
        4) 危险圈/卡死自救的抬升会记账成欠账，后续节拍里用 CTRL 补降还回去（单次 ≤ ALT_DEBT_CAP）。
        返回 True 表示高度已由本模块接管，调用方跳过原巡航抬升。"""
        if not ALT_NEAR or sparkle_watch is None:
            return False
        now = time.time()
        seen_dt = now - float(getattr(self, "_sparkle_t", 0.0) or 0.0)
        if seen_dt < ALT_VISIBLE_SEC:
            # 精灵 UI 可见＝高度合格，不再往下砸；清欠账，交回常规巡航保持机动能力
            self._lift_debt = 0.0
            self._near_blind = 0
            self._near_tick = 0                   # F197：高度已合格，压降/呼吸抬升相位一起复位
            self._near_lift_n = 0
            return False
        if now < float(getattr(self, "_near_blind_until", 0.0) or 0.0):
            return False                          # 盲降冷却中：这段区域没精灵，交给常规巡航
        if now < float(getattr(self, "_high_until", 0.0) or 0.0):
            # v9：高飞窗口内不压降（刚被低空障碍顶住，得先飞起来），清欠账防窗口结束猛降
            self._lift_debt = 0.0
            return False
        st_dt = now - float(getattr(self, "_stuck_t", 0.0) or 0.0)
        if ALT_STUCK_PAUSE > 0 and st_dt < ALT_STUCK_PAUSE:
            # 刚发生过停滞/脱困：多半是压得太低被地形顶住，此时继续降只会更死死卡住
            self._near_blind = 0
            return False
        try:
            st = sparkle_watch.sky_state()
        except Exception:
            st = {}
        if st.get("sky"):
            self.sky_trim()                       # 纯天空＝已看不到地面，走低头+短降
            return True
        if ALT_LOOKDOWN and not VIEW_LOCK and float(st.get("ground", 1.0) or 0.0) < ALT_GROUND_MIN:
            # 镜头没对准大地：先把视角压下去（精灵看不到多数是朝向问题，不是高度问题）
            if self.look_ground(st):
                return True
            if getattr(self, "_look_tick", 0) < ALT_LOOK_TRIES:
                return True                       # 低头节流中，本轮不动高度
            # 已压到俯视极限仍看不到地面 → 继续按节拍压降
        debt = getattr(self, "_lift_debt", 0.0)
        every = ALT_DEBT_EVERY if debt > 0.05 else ALT_NEAR_EVERY
        if now < getattr(self, "_near_next", 0.0):
            return True
        self._near_next = now + every
        if no_descend(read_pos(0.6)):
            return True                           # BOSS 圈内不降，避免贴地触发战斗
        # F169 贴地兜底：全屏地形色占比高＝已经贴地/贴着山体，再按 CTRL 就是"贴地飞行"。
        # 复测里贴地撞上金色 BOSS 打了一场，所以这里直接反弹一次并暂停压降。
        if GROUND_HUG_MAX > 0 and float(st.get("ground", 0.0) or 0.0) >= GROUND_HUG_MAX:
            self._near_next = now + ALT_NEAR_EVERY
            self._near_blind_until = now + GROUND_HUG_PAUSE
            self._lift_debt = 0.0
            try:
                log("   🛬 贴地保护：地形占比 %.0f%%（已贴地）→ 抬升一次并暂停压降 %.0fs"
                    % (float(st.get("ground", 0.0) or 0.0) * 100, GROUND_HUG_PAUSE))
                self.press_lift(rounds=1)
            except Exception:
                pass
            return True
        # 扫图启动：先压一记大降，防止带着"上一次的高空"继续扫（精灵看不到的主因）
        if not getattr(self, "_near_boot", False):
            self._near_boot = True
            if ALT_NEAR_BOOT > 0:
                self.pitch(ALT_NEAR_PITCH)
                try:
                    key_down(VK["CTRL"]); time.sleep(ALT_NEAR_BOOT); key_up(VK["CTRL"])
                finally:
                    release_all()
                self._near_next = time.time() + ALT_NEAR_EVERY
                log("   高度纠正：启动压降 %.2fs，先把高度拉回低空（保证地上精灵可见）" % ALT_NEAR_BOOT)
                return True
        tick = getattr(self, "_near_tick", 0) + 1
        self._near_tick = tick
        self._near_blind = getattr(self, "_near_blind", 0) + 1
        if ALT_BLIND_TICKS > 0 and self._near_blind >= ALT_BLIND_TICKS:
            self._near_blind = 0
            self._near_blind_until = now + ALT_VISIBLE_COOL
            log("   高度纠正：连续 %d 次下降仍无闪光命中，判定本区域无精灵，暂停压降 %.0fs（避免贴地卡死）"
                % (ALT_BLIND_TICKS, ALT_VISIBLE_COOL))
            if ALT_COOL_LIFT:
                try:
                    self.press_lift(rounds=1)     # 冷却期轻抬一次，别把贴地状态带进下一段航程
                    self._lift_debt = 0.0         # 这次抬升是主动恢复机动性，不算欠账
                    log("   高度纠正：盲降冷却轻抬一次，恢复巡航高度与机动性")
                except Exception:
                    pass
            return False
        # F197：压降不再是单向的 —— 每降 ALT_NEAR_BREATH 次补一次呼吸轻抬。
        # 不记抬升欠账（记了会让下一拍立刻用 CTRL 还回去，等于白抬）；
        # 连续抬升受 ALT_NEAR_LIFT_CAP 限制，抬完继续正常压降，形成上下呼吸而不是一路沉底。
        if ALT_NEAR_BREATH > 0 and tick % ALT_NEAR_BREATH == 0:
            if getattr(self, "_near_lift_n", 0) < ALT_NEAR_LIFT_CAP:
                self._near_lift_n = getattr(self, "_near_lift_n", 0) + 1
                self._near_blind = 0          # 先排除"只是压太低"，别急着判本区域无精灵
                try:
                    key_down(VK["SPACE"]); time.sleep(ALT_NEAR_LIFT); key_up(VK["SPACE"])
                finally:
                    release_all()
                log("   高度纠正：近地巡航呼吸抬升 %.2fs（第 %d 次，已压降 %d 次，回收高度防单向沉底）"
                    % (ALT_NEAR_LIFT, self._near_lift_n, tick))
                return True
            self._near_lift_n = 0             # 呼吸抬升配额用完：清零，下一轮重新从压降开始
        deep = ALT_NEAR_DEEP > 0 and tick % ALT_NEAR_DEEP == 0
        sec = ALT_NEAR_DESC_DEEP if deep else ALT_NEAR_DESC
        if debt > 0.05:                           # 有抬升欠账：追加补偿降，把刚才抬上去的高度还回来
            sec = max(sec, min(ALT_DEBT_CAP, debt / ALT_DEBT_GAIN))
            self._lift_debt = max(0.0, debt - sec * ALT_DEBT_GAIN)
        self.pitch(ALT_NEAR_PITCH)
        try:
            key_down(VK["CTRL"]); time.sleep(sec); key_up(VK["CTRL"])
        finally:
            release_all()
        log("   高度纠正：近地巡航第 %d 次%s降 %.2fs（无闪光 %.0fs、天空蓝 %.0f%%、地形色 %.0f%%、抬升欠账 %.1fs）"
            % (tick, "深" if deep else "微", sec, seen_dt,
               (st.get("blue", 0) or 0) * 100, (st.get("ground", 0) or 0) * 100,
               getattr(self, "_lift_debt", 0.0)))
        return True

    def hold_alt(self):
        """巡航高度维持：优先交给近地巡航闭环（ALT_NEAR），否则走旧的"轻抬+按比例轻降"。
        若当前画面看不到地面，改为先低头+短降（避免飞太高导致闪光提示不触发）。
        分级高度：转场(_low_mode=False)走高空中继、跨障碍优先；补扫(_low_mode=True)追低空。"""
        # F200（2026-12-09 老板）：「勾选了就全部按 S 跑法飞，停了就按老方法飞，别分低空/转场」。
        #   原先是 `and _low_mode`，只有低空扫图段让位，转场段仍跑旧的 _hold_mid 中空维持，
        #   于是同一轮里两种纵向策略交替、还要人脑区分哪段走哪套。现在 S_RUN_ENABLE 是唯一开关：
        #   勾了 → 全程（扫图段 + 转场段）纵向归 s_run_tick() 指挥，本函数整体让位；
        #   没勾 → 全程走旧策略（近地巡航 + 中空维持），一行都不变。
        if S_RUN_ENABLE and s_run is not None:
            # F171（2026-12-09，真机复飞证据）：S 跑法接管低空扫图段的纵向后，旧的
            # 近地巡航/中空维持必须整体让位，否则两套状态机同时踩 CTRL/SPACE：
            #   10:19:18「高度纠正：启动压降 1.20s」← 旧 ALT_NEAR_BOOT
            #   10:19:17「S 压降 天空 78%」           ← S 跑法 DOWN
            #   10:20:55「高度纠正：近地巡航第 1 次微降 0.60s」← 旧节拍
            # 旧策略是"只降不抬"求贴着地皮，S 跑法是"天空高就降、贴脸就抬"的闭环，
            # 同拍相抵的结果就是压降被重复执行、补升被旧策略抵消。纵向只留一个指挥。
            return
        if not getattr(self, "_low_mode", True):
            self._hold_mid()
            return
        if time.time() < getattr(self, "_high_until", 0.0):
            # v9：高飞窗口内优先补高（刚被低空障碍卡过），暂不做贴地控高，窗口结束再恢复
            self._hold_mid()
            return
        if self.alt_near_trim():
            return
        if self.ground_rescue():                  # F255：镜头对准地面 → 单发抬头（最优先于其他视角动作）
            return
        if self.look_ground():                    # 镜头对地：地面不在画面里就先压视角兜住
            return
        if self.sky_trim():
            return
        self._hold_mid()

    def _hold_mid(self):
        """中空维持：只补偿自然下沉，按比例回吐抬升欠账，不主动追低。
        v9：若刚被障碍卡过（_high_until 高飞窗口内），单次抬升放大到 HIGH_LIFT 且不做轻降，
        先把高度真正拉开地面，再恢复常态维持。"""
        if not ALT_HOLD:
            self.press_low()
            return
        self._alt_tick = getattr(self, "_alt_tick", 0) + 1
        high = time.time() < getattr(self, "_high_until", 0.0)
        try:
            trim = (self._alt_tick % max(1, ALT_TRIM_EVERY) == 0)
            if high:
                trim = False                       # 高飞窗口内只抬不降
            if trim and no_descend(read_pos(0.6)):
                trim = False                       # BOSS 点圈内只抬不降，避免贴地触发免费战斗
            if not trim:
                up = HIGH_LIFT if high else ALT_LIFT
                self.pitch(-int(PITCH_PX * 0.7))      # 抬头配合轻抬
                key_down(VK["SPACE"]); time.sleep(up); key_up(VK["SPACE"])
                self._lift_debt_add(up * (0.4 if high else 1.0))   # 高飞窗口抬的量只部分记账，避免窗口结束猛降
            else:
                self.pitch(int(PITCH_PX * 0.7))       # 低头配合轻降
                key_down(VK["CTRL"]); time.sleep(ALT_TRIM); key_up(VK["CTRL"])
        finally:
            release_all()

    def _lift_debt_add(self, sec, slow=False):
        """抬升记账：记录本次抬了多少秒，后面用 CTRL 补偿下降还回去，避免高度只涨不降。

        F325：`slow=True` 表示这次抬升属于**合法逃脱/卡死自救**（press_lift 通道，含低空受阻
        分级脱障、低速短抬、传送落地强爬升）。这类抬升除了记进总账 `_lift_debt`，还要记进
        慢降代偿队列 `_slow_need` 并开一个 5~8s 的窗口，由 slow_descend_tick() 在窗口内
        一小步一小步按 CTRL 还回去（老板口径：逃脱升空要 5~8 秒慢慢降，不要猛砸）。

        航段起手（takeoff）与 BOSS 圈强抬（danger_lift）**只记总账、不进慢降队列** ——
        老板明确把这两类排除在"无根据突升"之外，不能跟着一起慢降。
        """
        _sec = max(0.0, float(sec or 0.0))
        if _sec <= 0.0:
            return
        self._lift_debt = min(ALT_DEBT_MAX, getattr(self, "_lift_debt", 0.0) + _sec)
        if not slow or not SLOW_DESC_ON:
            return
        try:
            _now = time.time()
            self._slow_need = min(ALT_DEBT_MAX,
                                  float(getattr(self, "_slow_need", 0.0) or 0.0) + _sec)
            # 窗口：顺延到 max(现有窗口, 现在 + 冷却 + rand(5,8))，不重置已有剩余额度
            # 起点要加上 LIFT_COOLDOWN：抬升后有 3.5s 反手禁降期，若窗口从"现在"起算，
            # 5~8s 里先被冷却吃掉 3.5s，真正能降的只剩 1.5~4.5s，额度根本还不完。
            _lead = max(float(LIFT_HOLD), float(LIFT_COOLDOWN))
            _end = max(float(getattr(self, "_slow_win_end", 0.0) or 0.0),
                       _now + _lead + random.uniform(SLOW_DESC_WIN_LO, SLOW_DESC_WIN_HI))
            self._slow_win_end = _end
            self._slow_fired = 0          # 本窗口内真正发出过的 CTRL 拍数
            self._slow_renewed = False    # 窗口是否已经因"全程被挂起"顺延过一次
            self._slow_pause_acc = 0.0    # F326：本窗口累计挂起时长（跨窗口不累计）
            self._slow_tick_last = 0.0    # F326：本窗口停表基准（重置，避免跨窗口补时长）
            _dlog("slowd_add", "   ↓ 抬升入慢降队列 %.2fs（额度 %.2fs，窗口到 %.1fs 后）"
                  % (_sec, self._slow_need, max(0.0, _end - _now)), gap=3.0)
        except Exception:
            pass

    def _slow_credit(self, sec, why=""):
        """F326：任何通道真发出去的 CTRL 降，都按实际时长核销慢降欠账（三账互通）。

        老板 2026-12-17：「三套互不通信的机制分管」——旧版只有 slow_descend_tick() 会扣
        `_slow_need`，于是 S 跑法自己压降 3.49s、脱障后补降、深度压降都不会还这笔账，
        账面欠 3.30s 一直挂着，窗口一到期就「余 3.30s 未还清，关窗」。
        改成记账口唯一、核销口统一：谁真按了 CTRL，谁就调这里销账。

        返回本次核销掉的秒数（CTRL 原始秒数口径的反向折算）。
        """
        _sec = max(0.0, float(sec or 0.0))
        if _sec <= 0.0:
            return 0.0
        try:
            _cut = _sec * ALT_DEBT_GAIN
            _old = float(getattr(self, "_slow_need", 0.0) or 0.0)
            if _old <= 0.0:
                return 0.0
            _new = max(0.0, _old - _cut)
            self._slow_need = _new
            self._lift_debt = max(0.0, float(getattr(self, "_lift_debt", 0.0) or 0.0) - _cut)
            if _new <= 0.05:
                self._slow_win_end = 0.0
                self._slow_force_after = 0.0
                self._slow_pause_acc = 0.0
            _dlog("slowd_credit", "   ↓ 慢降账已由%s核销 %.2fs（余 %.2fs）"
                  % (why or "其他通道", _old - _new, _new), gap=3.0)
            return _old - _new
        except Exception:
            return 0.0

    def _slow_pause(self, dt, why=""):
        """F326：本拍被挂起时给慢降窗口"停表"，不让高飞/S 跑法白吃掉窗口。

        老板 2026-12-17：「脱障高飞的窗口是 15s，而慢降窗口只有 5~8s，窗口在高飞期间
        就过期了」。旧版挂起期间窗口照走钟，抬完 15s 高飞回来窗口早没了。
        改成挂起时长从窗口里补回去（_slow_win_end 同步顺延），窗口只累积"能发的时间"；
        同时用 SLOW_DESC_PAUSE_CAP 兜住"长期贴地/长期禁降"的极端情况，防止永不关窗。
        """
        try:
            _dt = max(0.0, float(dt or 0.0))
            _end = float(getattr(self, "_slow_win_end", 0.0) or 0.0)
            if _end <= 0.0 or _dt <= 0.0:
                return
            self._slow_pause_acc = float(getattr(self, "_slow_pause_acc", 0.0) or 0.0) + _dt
            self._slow_win_end = _end + _dt
            if self._slow_pause_acc > SLOW_DESC_PAUSE_CAP:
                # 挂起太久（长期贴地 / 长期禁降）：放弃本窗口，不把代偿变成永久挂账
                self._slow_need = 0.0
                self._slow_win_end = 0.0
                self._slow_force_after = 0.0
                _dlog("slowd_give", "   ↓ 慢降窗口挂起超 %.0fs（%s）→ 放弃本窗口"
                      % (SLOW_DESC_PAUSE_CAP, why or "挂起"), gap=5.0)
        except Exception:
            pass

    def _mark_idle(self, used=0.0, pad=0.0):
        """F325-A：登记"主动停顿 / 主动控制"耗时。

        `used` 会从下一个速度分母（dt）里扣掉，`pad` 让失速判定在接下来这段里闭嘴 ——
        判位置、转视角、切人刷 UI、按升降键这些动作期间水平速度必然掉，不是失速。
        """
        if not IDLE_GUARD_ON:
            return
        try:
            _u = max(0.0, float(used or 0.0))
            if _u > 0.0:
                self._idle_used = float(getattr(self, "_idle_used", 0.0) or 0.0) + _u
            _p = max(0.0, float(pad or 0.0))
            if _p > 0.0:
                _end = time.time() + _p
                if _end > float(getattr(self, "_idle_ok_until", 0.0) or 0.0):
                    self._idle_ok_until = _end
        except Exception:
            pass

    def _low_lift_grounded(self):
        """F325-A②：低速抬升之前，必须有"真的贴地"的画面佐证。

        老板怕的是「判断位置/转视角时被误判贴地，无根据的抬升」。旧版只要速度掉到阈值
        就直接 press_lift，完全没有画面证据。这里要求地形占比 ≥ LOW_LIFT_GND_MIN，
        或天空占比 ≤ LOW_LIFT_SKY_MAX 才认可"疑似贴地"。
        读取只用 sky_state 缓存，不新增抓帧通道；读不到画面就按旧行为放行（不因读数失败堵死自救）。
        """
        if not LOW_LIFT_NEED_GROUND:
            return True
        try:
            sk = sparkle_watch.sky_state() if sparkle_watch is not None else {}
        except Exception:
            return True
        try:
            g = float((sk or {}).get("ground") or 0.0)
            b = float((sk or {}).get("blue") or 0.0)
        except Exception:
            return True
        if g >= LOW_LIFT_GND_MIN or b <= LOW_LIFT_SKY_MAX:
            return True
        _dlog("low_lift_nogrnd",
              "   ↑ 低速但画面无贴地证据（地形 %.0f%% / 天空 %.0f%%）→ 本拍不抬升（F325）"
              % (g * 100.0, b * 100.0), gap=6.0)
        return False

    def slow_descend_tick(self, cur=None):
        """F325-B：抬升欠账的慢降代偿 —— 逃脱/卡死抬升之后，用 5~8 秒缓慢按 CTRL 还回去。

        老板口径：「碰到障碍后逃脱升空，需要 5 秒甚至 8 秒缓慢下降代偿」。
        旧账本只有"一次性压降"（ALT_DEBT_CAP=0.60s 单拍），抬 3 下 1.5s 就要 3 拍密集 CTRL，
        体感是猛砸，还容易一下砸到地面。改成开窗 + 小步：
          记账时开窗 rand(5,8)s；窗口内每 SLOW_DESC_EVERY 秒发一拍 CTRL，时长 rand(0.20,0.35)s；
          额度按 ALT_DEBT_GAIN 折算扣减；窗口跑完仍有余额就关窗（不无限压降）。
        挂起（本拍不动手、额度保留）：贴地、BOSS 圈禁降、刚停滞/刚抬升、S 跑法本拍已发升降、
        让位/暂停窗口。返回 True 表示本拍真的发了 CTRL。
        """
        if not SLOW_DESC_ON:
            return False
        now = time.time()
        _need = float(getattr(self, "_slow_need", 0.0) or 0.0)
        if _need <= 0.05:
            return False
        _end = float(getattr(self, "_slow_win_end", 0.0) or 0.0)
        # ★F326：本拍间隔（窗口停表用）。断档（暂停/中断）不补，防止一次性把窗口拉很长。
        _dtick = now - float(getattr(self, "_slow_tick_last", 0.0) or 0.0)
        if _dtick <= 0.0 or _dtick > 2.0:
            _dtick = 0.0
        self._slow_tick_last = now
        # ★F326：脱障高飞结束后强制补一拍 —— 高飞 15s 期间 S 跑法一直占着键，
        #   _sr_vert_t 被反复刷新，慢降一拍都发不出去（真机 20:11:29 实证：余 3.30s 关窗）。
        #   高飞一结束就强制执行，不再受「不和 S 跑法抢键 / 刚脱困」这两条挂起约束。
        _force = (float(getattr(self, "_slow_force_after", 0.0) or 0.0) > 0.0
                  and now >= float(getattr(self, "_slow_force_after", 0.0) or 0.0)
                  and now >= float(getattr(self, "_high_until", 0.0) or 0.0))
        # ---- 挂起条件（F326：挂起时窗口停表，额度保留）----
        _hold = ""
        if now < float(getattr(self, "_slow_next", 0.0) or 0.0):
            _hold = "节流间隔"
        elif not _force and now - float(getattr(self, "_stuck_t", 0.0) or 0.0) < SLOW_DESC_STUCK_HOLD:
            _hold = "刚停滞/刚脱困"                # 先恢复机动性，别往下砸
        elif not _force and now < float(getattr(self, "lift_until", 0.0) or 0.0):
            _hold = "抬升冷却"                     # 刚抬升过，冷却期内不反手降
        elif not _force and now - float(getattr(self, "_sr_vert_t", 0.0) or 0.0) < 1.2:
            _hold = "S跑法本拍占键"                # 不和 S 跑法抢键（高飞期就是它一直占）
        elif not _force and now < float(getattr(self, "_high_until", 0.0) or 0.0):
            _hold = "脱障高飞窗口"                 # 高飞期间不反手降，窗口停表，飞完强制补（_slow_force_after）
        # 注意：这里用 SLOW_DESC_STUCK_HOLD(2.5s) 而不是 ALT_STUCK_PAUSE(15s)。
        #   press_lift 的抬升本身就带 _stuck_t，拿 15s 会把整个 5~8s 代偿窗口吃掉。
        # 注意：这里**不**用 _idle_ok_until 挂起 —— S 跑法会把该窗口顺延到 _vh + pad，
        #   用它挂起会把代偿窗口吃掉大半。刷 UI 期间发一拍 CTRL 无害（W 全程保持）。
        if not _hold and cur is not None:
            try:
                if no_descend(cur):
                    _hold = "BOSS圈/禁飞圈禁降"
            except Exception:
                pass
        # 贴地保护：画面明确贴脸就本拍不降（额度保留，等飞起来再还）
        try:
            sk = sparkle_watch.sky_state() if sparkle_watch is not None else {}
            _g = float((sk or {}).get("ground") or 0.0)
        except Exception:
            _g = 0.0
        _gnd_high = 0.72
        try:
            if s_run is not None:
                _gnd_high = float(getattr(s_run, "GND_HIGH", 0.72))
        except Exception:
            _gnd_high = 0.72
        if not _hold and _g >= _gnd_high:
            _hold = "贴地保护"
        if _hold:
            self._slow_pause(_dtick, _hold)
            return False
        # ---- 到期判定（F326：放在挂起之后。挂起已停表，走到这里才是真「能发却没发」）----
        _end = float(getattr(self, "_slow_win_end", 0.0) or 0.0)
        if now > _end:
            # F325 补丁（真机 20:04:09 实证）：`press_lift()` 会设 `_stuck_t=now`，而
            # ALT_STUCK_PAUSE=15s，比 5~8s 窗口还长 —— 于是窗口全程被「刚脱困」挂起，
            # 一拍 CTRL 都没发，到期直接关窗，代偿等于没发生（日志：余 1.10s 未还清，关窗）。
            # 补法：窗口内若一拍都没发出去，顺延一次窗口（只顺延一次，不无限拖）。
            if int(getattr(self, "_slow_fired", 0) or 0) <= 0 \
                    and not bool(getattr(self, "_slow_renewed", False)):
                self._slow_renewed = True
                self._slow_win_end = now + SLOW_DESC_WIN_LO
                _dlog("slowd_renew", "   ↓ 慢降窗口全程被挂起，顺延 %.1fs 再还（额度 %.2fs）"
                      % (SLOW_DESC_WIN_LO, _need), gap=5.0)
                return False
            # 窗口跑完还有余额：关窗，不把「代偿」变成长期压降（否则又会砸地）
            self._slow_need = 0.0
            self._slow_force_after = 0.0
            _dlog("slowd_end", "   ↓ 慢降窗口到期（余 %.2fs 未还清，关窗）" % _need, gap=5.0)
            return False
        # ---- 发一拍小步 CTRL ----
        _per = random.uniform(SLOW_DESC_PER_LO, SLOW_DESC_PER_HI)
        _per = min(_per, _need / max(ALT_DEBT_GAIN, 0.01))
        if _per < 0.08:
            _per = min(SLOW_DESC_PER_LO, _need / max(ALT_DEBT_GAIN, 0.01))
        if _per <= 0.0:
            return False
        self._slow_next = now + SLOW_DESC_EVERY
        try:
            key_down(VK["CTRL"])
            time.sleep(_per)
            key_up(VK["CTRL"])
        except Exception as _e:
            _dlog("slowd_err", "   （慢降代偿异常：%s）" % _e, gap=8.0)
            return False
        finally:
            key_down(VK["W"])                  # W 全程按住：降高的同时不许停飞
        # ★F326：强制补降只补这一拍（_force 仅用于把"高飞期一口没吃"的缺口补出来），
        #   补完立刻撤销标记，后面回到常规挂起判定，避免和 S 跑法压降叠加砸地。
        if _force:
            self._slow_force_after = 0.0
            _dlog("slowd_force", "   ↓ 脱障高飞结束 → 强制补偿降高 %.2fs（额度 %.2fs）"
                  % (_per, max(0.0, _need - _per * ALT_DEBT_GAIN)), gap=3.0)
        _cut = _per * ALT_DEBT_GAIN
        self._slow_need = max(0.0, _need - _cut)
        self._lift_debt = max(0.0, float(getattr(self, "_lift_debt", 0.0) or 0.0) - _cut)
        self._slow_fired = int(getattr(self, "_slow_fired", 0) or 0) + 1
        log("   ↓ 慢降代偿 %.2fs（剩余额度 %.2fs / 窗口剩 %.1fs）"
            % (_per, self._slow_need, max(0.0, _end - time.time())))
        return True

    def _debt_tick(self):
        """F263：抬升欠账自然衰减（每拍调用一次）。

        真机证据（2026-12-13 07:53 / 08:01 串）：欠账长期顶格 `12.0s 未还`，
        每段起手全部「跳过起手抬升（先把高度降回来）」→ 一路贴地飞 → 低空受阻卡障。
        原因：还账只发生在"压降"动作里，而压降一直被禁降闸门（BOSS 圈 / 中心禁飞圈 /
        高飞窗口）拦下，于是欠账**只进不出**、永久顶格。
        这里加一条不依赖压降动作的兜底：按经过时间自然衰减，让欠账迟早回落到门槛以下。

        F325：慢降代偿窗口期内**不衰减** —— 窗口里的账要靠真按 CTRL 还，
        否则会被"自然衰减"白送掉，等于代偿没发生。
        """
        try:
            now = time.time()
            _last = float(getattr(self, "_debt_tick_t", 0.0) or 0.0)
            self._debt_tick_t = now
            if _last <= 0.0:
                return
            _dt = now - _last
            if _dt <= 0.0 or _dt > 5.0:      # 断档（暂停/中断）不补账，防一次性清空
                return
            if SLOW_DESC_ON and float(getattr(self, "_slow_need", 0.0) or 0.0) > 0.05 \
                    and now < float(getattr(self, "_slow_win_end", 0.0) or 0.0):
                return                        # F325：慢降窗口内交给慢降通道真降
            _d = float(getattr(self, "_lift_debt", 0.0) or 0.0)
            if _d <= 0.0:
                return
            self._lift_debt = max(0.0, _d - _dt * DEBT_DECAY_RATE)
        except Exception:
            pass

    def danger_lift(self, sec=None, tag="", debt_k=1.0):
        """疑似 BOSS 圈前强抬升：飞高穿过，不主动下降（抬升量记账，过后补降）。

        ★F263（老板 2026-12-13「这次就是俯冲冲入 BOSS 区域了」真机取证）：
          危险区抬升是**安全必需**，而且已被 boss_lift_allow 冷却限制频率（8s 一次）。
          旧版全额记抬升欠账，真机 07:53 串出现「抬升欠账 9.9s / 12.0s 未还」，
          于是后续航段起手全部「跳过起手抬升（先把高度降回来）」→ 一路贴地飞，
          靠近 BOSS 圈时没有高度缓冲，表现就是俯冲钻进 BOSS 区。
          debt_k 给危险区抬升打折记账（BOSS_LIFT_DEBT_K），既不让高度只涨不降，
          也不把安全抬升当成"追高"往死里罚。
        """
        sec = float(sec if sec is not None else DANGER_LIFT)
        # ★F388-A：天花板硬闸期间（天空仍 ≥ A_CEIL_STOP）暂停危险区强抬，
        #   否则刚压下去的高度立刻被 1.10s 空格顶回来，硬闸等于白做。
        try:
            if time.time() < float(getattr(self, "_ceil_lock_t", 0.0) or 0.0) \
                    and self._read_sky_now() >= A_CEIL_STOP:
                log("   ⇢ 天花板硬闸期间：跳过危险区强抬 %.2fs（先把高度降下来，%s）" % (sec, tag or "-"))
                return
        except Exception:
            pass
        self.pitch(-PITCH_PX)
        try:
            key_down(VK["SPACE"]); time.sleep(sec); key_up(VK["SPACE"])
        finally:
            release_all()
        self._lift_debt_add(sec * max(0.0, float(debt_k)))
        self.lift_until = time.time() + LIFT_COOLDOWN
        self.low_next = self.lift_until
        self.lift_count += 1

    # ---- F158（2026-12-09 老板）：S 跑法 / 飞行中姿态守卫 / 视角水平校正 ----
    def s_run_reset(self, leg_m=0.0):
        """每段航程开始前重置 S 跑法状态（换道、换向后 S 相位要重算）。"""
        self._leg_m = float(leg_m or 0.0)
        self._sr = None
        self._sr_t = 0.0
        self._sr_log_t = 0.0

    def pitch_level(self, sk=None, every=None, px=None):
        """天空救急（F167 锁视角版）。

        老板口径：视角不该靠"每 2s 挪 28px"的闭环去追，那追不回来（首测 42 次校正全败）。
        锁视角后正常情况视角恒定水平，本函数只剩一个安全阀：
        画面天空占比 ≥ PITCH_LV_SKY（镜头被地形/过场/误触甩到朝天）→ **单发**大低头 90px，
        冷却 VIEW_LOCK_COOL 秒；不再做"地形压地→抬头"的反向校正（锁视角下不该往地上压）。
        返回 True 表示本次做了救急动作。
        """
        now = time.time()
        if now < getattr(self, "_pl_next", 0.0):
            return False
        if not isinstance(sk, dict) or not sk:
            try:
                sk = sparkle_watch.sky_state() if sparkle_watch is not None else {}
            except Exception:
                return False
        try:
            g = float(sk.get("ground") or 0.0)
            b = float(sk.get("blue") or 0.0)
        except Exception:
            return False
        # F324（老板 2026-12-17 口径「镜头要平的、别向下」）：
        #   平飞巡航时 blue 本来就 0.90~0.95，旧门槛 PITCH_LV_SKY=0.88 在锁视角下恒真 →
        #   每 VIEW_LOCK_COOL 秒低头 90px 一次（真机日志 18:30~18:48 低头 10 次 / 抬头 2 次），
        #   镜头被一路压向地面：画面里 W 的前进方向变成斜向下，实机看着就是「俯冲地面」，
        #   同时地形占比被抬高 → s_run 的地形闸禁降 → 只抬不降、越飞越高。
        #   锁视角下改用与 sky_trim 一致的真朝天门槛（blue>=LOCK_SKY_BLUE 且 ground<=LOCK_SKY_GROUND），
        #   幅度也只留一半，避免单发过头又变成俯视。
        if VIEW_LOCK:
            if b < LOCK_SKY_BLUE or g > LOCK_SKY_GROUND:
                return False
        elif b < PITCH_LV_SKY or g > 0.20:
            return False
        if px:
            step = abs(int(px))
        else:
            step = max(20, PITCH_DOWN_PX // 2) if VIEW_LOCK else PITCH_DOWN_PX
        self.pitch(step, force=True)          # 救急：唯一允许绕过锁视角的垂直动作
        self._pl_next = now + VIEW_LOCK_COOL
        log("   🖱 天空救急：镜头朝天 %.0f%% → 单发低头 %dpx（锁视角，不做闭环）" % (b * 100, step))
        return True

    def pitch_ground_view(self, sk=None):
        """F190-C（老板 C 项）：锁视角的贴地俯视分支。

        F167 锁"水平视角"是为高空巡航定的；贴地低空段画面里没有近景地面，
        sky/ground 双门限判不准，S 跑法也看不清落点。这里在**确认低空**时单发小幅下俯：
        只动视角、不按任何高度键，带冷却与次数上限——不复刻 F169 的"低头 + CTRL 一路降到贴地"。
        """
        if not (VIEW_LOCK and VIEW_LOCK_GROUND):
            return False
        now = time.time()
        if now < getattr(self, "_pv_next", 0.0):
            return False
        if getattr(self, "_pv_n", 0) >= VIEW_LOCK_GND_MAXTIMES:
            return False
        if not isinstance(sk, dict) or not sk:
            try:
                sk = sparkle_watch.sky_state() if sparkle_watch is not None else {}
            except Exception:
                return False
        try:
            g = float(sk.get("ground") or 0.0)
            b = float(sk.get("blue") or 0.0)
            lg = float(sk.get("lowgrad") or 0.0)
        except Exception:
            return False
        if b >= PITCH_LV_SKY:
            return False          # 镜头已被甩朝天：那是 pitch_level 的救急活，不抢
        # 低空确认：地形已经进画面，或天空低到几乎没有
        if not (g >= VIEW_LOCK_GND_TRIG or b <= 0.20):
            return False
        if lg >= 0.62:
            return False          # 画面太平滑（洞内/水面/云海），下俯没判别价值
        try:
            if no_descend(read_pos(0.6)):
                return False      # BOSS 圈内不动视角，免得干扰绕行判据
        except Exception:
            pass
        self.pitch(abs(int(VIEW_LOCK_GND_PX)), force=True)
        self._pv_next = now + VIEW_LOCK_GND_COOL
        self._pv_n = getattr(self, "_pv_n", 0) + 1
        log("   🖱 贴地俯视：地形 %.0f%% / 天空 %.0f%% → 下俯 %dpx（第 %d/%d 次，只动视角不压高度）"
            % (g * 100, b * 100, VIEW_LOCK_GND_PX, self._pv_n, VIEW_LOCK_GND_MAXTIMES))
        return True

    def ground_rescue(self, sk=None):
        """F255（老板 2026-12-12）：镜头对准地面 → 单发抬头救急。

        现场原话：「这次又是视角焦距对准地面，导致贴地飞行，卡在一块区域了。」
        历史缺口的另一半在这里补：F167 锁视角保证"不再主动动垂直视角"，
        但镜头一旦被甩到朝下（撞障、救急、脱困、切场景都可能），没有任何机制把它掰回来——
        sky_trim 只管朝天那一侧，look_ground 本身就是低头且在锁视角下禁用。
        于是"朝地"状态下飞行：看不到前方地形 → 一路贴地 → 卡区域。

        本函数只做一件事：整屏地形色 ≥ GND_LOOK_TRIG 且上半屏天空 ≤ GND_LOOK_BLUE 时，
        强制抬头一次（force=True，与天空救急同级、同样限频限次），不做闭环、不碰高度按键，
        高度仍由升空/兜底逻辑指挥（纵向只留一个指挥，避免与 _hold_mid 打架）。
        真正把视角掰回"正式游戏设置"的仍是 F253 的任务前置传送；本函数是飞行途中的兜底。
        """
        if not GND_LOOK_GUARD:
            return False
        if sparkle_watch is None:
            return False
        now = time.time()
        if now < getattr(self, "_gl_next", 0.0):
            return False
        if getattr(self, "_gl_n", 0) >= GND_LOOK_MAXTIMES:
            return False
        if not isinstance(sk, dict) or not sk:
            try:
                sk = sparkle_watch.sky_state()
            except Exception:
                return False
        try:
            g = float(sk.get("ground") or 0.0)
            b = float(sk.get("blue") or 0.0)
        except Exception:
            return False
        if b > GND_LOOK_BLUE:
            return False                  # 上半屏还有天空 → 视角没对地，不抢动作
        if g < GND_LOOK_TRIG:
            return False                  # 地形色没铺满 → 正常平飞，不抬头
        try:
            if no_descend(read_pos(0.6)):
                return False              # BOSS 圈内不动视角，免干扰绕行判据
        except Exception:
            pass
        self.pitch(-abs(int(GND_LOOK_UP_PX)), force=True)
        self._gl_next = now + GND_LOOK_COOL
        self._gl_n = getattr(self, "_gl_n", 0) + 1
        log("   🖱 镜头朝地救急：地形 %.0f%% / 天空 %.0f%% → 单发抬头 %dpx（第 %d/%d 次）"
            % (g * 100, b * 100, GND_LOOK_UP_PX, self._gl_n, GND_LOOK_MAXTIMES))
        return True

    def flying_pose_guard(self, cur=None):
        """飞行中姿态守卫（老板问题 2）：起飞前 POSE_GUARD 只管起点，管不到整条航段。

        实测现象：两栖坐骑按 Ctrl 落地 → 变成陆地坐骑；再取消坐骑 → 变成走路，
        此时还按原航向推 W，等于贴地跑步。判定两条（任一命中就恢复飞行）：
          A. 姿态视觉判为 walking（pose_state：右下角圆形技能槽 3~4 个 = 走路）；
          B. 骑乘态但地形长期贴脸（ground ≥ 0.72 连续 3 拍），说明坐的是陆地坐骑/已贴地。
        恢复动作直接交给 pose_state.ensure_fly（内部按 v48 契约：走路空格×3、
        陆行坐骑空格×2 切飞行、不确定按 T 取消再来），失败也只在日志里说明，不中止航段。
        """
        if not POSE_WATCH:
            return False
        now = time.time()
        if now - getattr(self, "_pw_t", 0.0) < POSE_WATCH_EVERY:
            return False
        self._pw_t = now
        if sparkle_watch is None:
            return False
        try:
            sk = sparkle_watch.sky_state()
            ground = float(sk.get("ground") or 0.0)
        except Exception:
            ground = 0.0
        # 贴地计数：只在"骑乘态但地形贴脸"时累加
        if ground >= 0.72:
            self._pw_ground = getattr(self, "_pw_ground", 0) + 1
        else:
            self._pw_ground = 0
        pose = ""
        try:
            # 连判两帧：pose_state 内部去抖（DEBOUNCE_FRAMES 帧才切态），单帧常出 unknown
            for _k in range(2):
                pose = sparkle_watch.pose_now(max_age=0.0) or ""
                if pose in ("walk", "ride_land"):
                    break
                if _k == 0:
                    time.sleep(0.08)
        except Exception:
            pose = ""
        pose = (pose or "").lower()
        # F211：先量这一拍的真实位移速度，作为"不可能在走路"的硬否决证据
        _spd_pw = 0.0
        _now2 = time.time()
        if cur is not None:
            _pv = getattr(self, "_pw_seen", None)
            if _pv is not None:
                _dt = max(1e-3, _now2 - _pv[0])
                _dm = math.hypot(float(cur.x) - _pv[1], float(cur.y) - _pv[2])
                if _dt <= POSE_VETO_DT:
                    _spd_pw = _dm / _dt
            self._pw_seen = (_now2, float(cur.x), float(cur.y))
            self._last_spd = _spd_pw
        bad, why = False, ""
        if pose == "walk":
            bad, why = True, "姿态=走路（坐骑掉了/被取消）"
        elif pose == "ride_land":
            bad, why = True, "姿态=陆地坐骑（两栖着地/按 Ctrl 落地）"
        if not bad and getattr(self, "_pw_ground", 0) >= 3:
            bad, why = True, "地形 %.0f%% 长期贴脸（疑似陆地坐骑/已贴地）" % (ground * 100)
        if bad and _spd_pw >= POSE_VETO_SPD:
            # 视觉说走路/陆地坐骑、实测却在高速位移 → 视觉误判（数槽被 UI/特效干扰）
            _vn = getattr(self, "_pw_veto_n", 0) + 1
            self._pw_veto_n = _vn
            self._pw_bad = 0
            self._pw_ground = 0
            if _vn <= 3 or _vn % 20 == 0:
                log("   （姿态误判作废：视觉判「%s」但实测 %.1f m/s ≥ %.0f m/s，"
                    "人不可能在走路 → 不恢复飞行，累计 %d 次）"
                    % (why, _spd_pw, POSE_VETO_SPD, _vn))
            return False
        if not bad:
            self._pw_bad = 0
            return False
        self._pw_bad = getattr(self, "_pw_bad", 0) + 1
        if self._pw_bad < POSE_WATCH_TRIGGER:
            return False
        self._pw_bad = 0
        self._pw_ground = 0
        log("   🛠 飞行中姿态异常（%s）→ 连续空格×3 恢复飞行" % why)
        try:
            import pose_state as _PS
        except Exception as _e:
            log("   （pose_state 不可用，恢复飞行跳过：%s）" % _e)
            return False
        _pfail = getattr(self, "_pw_fail", 0)
        try:
            key_up(VK["W"])
            # ★ F273（2026-12-13 老板）：ensure_fly 返回的是 dict(steps/ok/key_ok/tries)，
            #   旧代码 `ok = _PS.ensure_fly(...)` 把非空 dict 当 True → 每次都打印"恢复飞行成功"。
            #   21:36 那轮实测：日志先打「ensure_fly 结束：未坐上能飞的坐骑（2 轮）」，
            #   紧接着又打「🛠 恢复飞行成功」——真实是没召唤出坐骑，人一直贴地走，
            #   后面所有推进都 0 m/s，脱障/地形脱困/边界绕行全打在空气上，直到老板 F10。
            _ens = _PS.ensure_fly(max_try=2, log=log)
            if isinstance(_ens, dict):
                ok = bool(_ens.get("ok"))
                _kok = _ens.get("key_ok")
            else:
                ok = bool(_ens)
                _kok = None
            if ok:
                log("   🛠 恢复飞行成功")
                _pfail = 0
            else:
                _pfail += 1
                log("   🛠 恢复飞行未确认（key_ok=%s，第%d次）→ 下一拍重试" % (_kok, _pfail))
        except Exception as _e:
            log("   （恢复飞行动作异常：%s）" % _e)
            _pfail += 1
        finally:
            key_down(VK["W"])          # 主循环 W 必须保持按住，别把推进一起停掉
        self._pw_fail = _pfail
        if _pfail >= POSE_RECOVER_MAX_FAIL:
            # 失败必须停：召唤不出坐骑时继续飞＝贴地 0 m/s 原地打转，交给传送脱困或中止本轮
            self._pw_fail = 0
            log("   ✖ 连续 %d 次召唤不出飞行坐骑（姿态仍是走路）→ 贴地飞只会 0 m/s 打转，"
                "不再硬飞，转传送脱困" % POSE_RECOVER_MAX_FAIL)
            return "lost"
        return True

    def _read_sky_now(self):
        """★F388-A：读当前天空占比（走 sparkle_watch 缓存，不新开抓帧通道）。"""
        try:
            if sparkle_watch is not None:
                _sk = sparkle_watch.sky_state() or {}
                _v = float(_sk.get("blue") or 0.0)
                self._last_sky = _v
                return _v
        except Exception:
            pass
        return float(getattr(self, "_last_sky", 0.0) or 0.0)

    def _ceil_hard_gate(self, sky, sk=None):
        """★F388-A：天空天花板硬闸判定 → (是否硬闸, 让位原因)。

        老板口径（2026-12-23）：天空 ≥88% 无视慢降账 / 带内概率 / 冻结 / BOSS 圈禁降，满按 CTRL；
        但下列四种情况硬闸让位（照旧走原逻辑，不许把豁免情况也硬降下去）：
          ① 传送 / 进场落地 A_CEIL_TP_GRACE 秒内（高度与视角刚复位，别急着砸）；
          ② 贴地（地形占比 ≥ A_CEIL_GND_STOP）；
          ③ 禁飞区内（掉进去出不来）；
          ④ 洞内（看不到天空，sky 天然到不了 0.88，属天然豁免）。
        """
        if sky < A_CEIL_SKY:
            return False, ""
        if time.time() < float(getattr(self, "_tp_grace_t", 0.0) or 0.0):
            return False, "｜硬闸让位：传送/进场保护期内"
        try:
            _g = float((sk or {}).get("ground") or 0.0)
        except Exception:
            _g = 0.0
        if _g >= A_CEIL_GND_STOP:
            return False, "｜硬闸让位：地形占比 %.0f%%（贴地）" % (_g * 100.0)
        try:
            _p = read_pos(0.6)
            if _p is not None and in_nofly_zone(_p):
                return False, "｜硬闸让位：禁飞区内"
        except Exception:
            pass
        return True, ""

    def s_run_tick(self, cur, gone):
        """S 跑法主拍（老板问题 4）：横移按已飞米数切相位、升降按画面指标双门限。

        只在 S_RUN_ENABLE 时生效；不启用时本函数立刻返回，直线跑法零影响。
        升降与横移不同拍（同拍高度优先），避免 A/D 与空格互相吞键。
        """
        if not S_RUN_ENABLE or s_run is None or cur is None:
            return
        # F200（2026-12-09 老板）：去掉 `_low_mode` 门——勾了 S 跑法就全程（含转场段）按 S 飞。
        #   原先转场段在这里直接 return，纵向回落到 _hold_mid 中空维持，等于勾了也只勾一半。
        now = time.time()
        if now - getattr(self, "_sr_t", 0.0) < s_run.TICK:
            return
        self._sr_t = now
        st = getattr(self, "_sr", None)
        if st is None:
            st = self._sr = s_run.Runner(S_RUN_MODE, log=log)
            # v51：把实测坐骑速度传给相位规划（半波长下限 = v*(横移+冷却)），
            # 否则 40 m/s 下 30m 半波只够 0.8s，一个横移脉冲都塞不下，S 会被削成直线。
            try:
                _v = float(self.speed())
            except Exception:
                _v = 0.0
            st.begin_leg(0.0, getattr(self, "_leg_m", 0.0) or 0.0, _v)   # heading 仅预留，相位按已飞米数
        sk = {}
        try:
            if sparkle_watch is not None:
                sk = sparkle_watch.sky_state()
        except Exception:
            sk = {}
        act = st.tick(gone,
                      float(sk.get("blue") or 0.0),
                      float(sk.get("ground") or 0.0),
                      float(sk.get("lowgrad") or 0.0))
        if act.get("vert"):
            # s_run 返回的 vert 就是键名（SPACE=补升 / CTRL=压降）
            _vn = act["vert"]
            # F189（B 项 v52）：纵向起伏也在 BOSS 圈内受禁降闸门约束，
            # 否则"波浪"会直接往金圈/红圈里扎——绕行规则优先于曲线好看。
            _hard = False
            if _vn == "CTRL":
                # ★F388-A（2026-12-23 老板 A 项）：天空天花板硬闸优先于一切旧闸门。
                #   测到 ≥88% 就是飞到顶了，这时候再让"BOSS 圈禁降 / 慢降欠账 / 带内概率 / 冻结"
                #   拦着不许降，就是日志里那 4 段 60~257s 卡在 85%+ 下不来的直接原因。
                _sky0 = float(sk.get("blue") or 0.0) if isinstance(sk, dict) else 0.0
                _hard, _hwhy = self._ceil_hard_gate(_sky0, sk)
                if _hard:
                    log("   ⛔ 天花板硬闸：天空 %.0f%% ≥ %.0f%% → 无视旧闸门满按 CTRL %.1fs"
                        "（降到 %.0f%% 即停），并暂停 BOSS 圈抬升"
                        % (_sky0 * 100.0, A_CEIL_SKY * 100.0, A_CEIL_HOLD, A_CEIL_STOP * 100.0))
                else:
                    try:
                        if no_descend(read_pos(0.6)):
                            log("   〰 S 压降被 BOSS 圈禁降拦下（%s）%s"
                                % (act.get("why") or "", _hwhy))
                            _vn = None
                    except Exception:
                        pass
            if _vn:
                vkk = VK[_vn]
                # v52：起伏脉冲比门限三态的升降短，时长由 s_run 逐拍给出
                _vh = float(act.get("vert_hold") or s_run.VERT_HOLD)
                # F205（2026-12-09 老板，真机日志实证）：S 跑法升降不对称 —— 抬得多、降不回来。
                #   抬升侧：段起手 0.90s / 盲飞起手 0.90s / BOSS 强抬 1.10s / 脱困抬升，全是整段级大动作；
                #   压降侧：只有 0.50s 单拍，还要被 BOSS 圈禁降、压降无效冻结、VERT_MAX_SAME=3、VERT_COOL 拦。
                #   更关键的是：S_RUN_ENABLE 时 hold_alt() 整体让位，旧口径里"回吐抬升欠账"的消费者
                #   （alt_near_trim / _hold_mid）一起停摆 → _lift_debt 只进不出，抬多少都不还。
                #   真机表现：23:52~23:55 天空连续 88~94%、天空救急反复单发低头（不改高度）、最后砸地失速卡住。
                #   修法：把债务消费搬进 S 跑法的压降拍，抬多少就还多少，天空超高直接给满。
                if _vn == "CTRL":
                    if _hard:
                        # 硬闸：不看账、不看概率、不看冻结，直接给满 A_CEIL_HOLD，
                        # 并开一个 A_CEIL_LOCK 保护窗，期间 BOSS 圈抬升不得反向抵消。
                        _vh = A_CEIL_HOLD
                        self._ceil_lock_t = time.time() + A_CEIL_LOCK
                        self._lift_debt = 0.0      # 硬闸是"已经在顶上"的复位动作，不再追旧账
                    else:
                        _debt = float(getattr(self, "_lift_debt", 0.0) or 0.0)
                        _sky = float(sk.get("blue") or 0.0) if isinstance(sk, dict) else 0.0
                        if _sky >= S_SKY_FORCE:
                            _vh = max(_vh, S_DEBT_HOLD_MAX)
                        if _debt > 0.15 and ALT_DEBT_GAIN > 0:
                            _vh = max(_vh, min(S_DEBT_HOLD_MAX, _debt / ALT_DEBT_GAIN))
                            self._lift_debt = max(0.0, _debt - _vh * ALT_DEBT_GAIN)
                try:
                    if _hard and _vn == "CTRL":
                        # 分段按：段间重读天空，到 78% 立刻停手（老板口径：降到 78% 即停，不许再往下）
                        _left = _vh
                        while _left > 0.01:
                            _seg = min(A_CEIL_SEG, _left)
                            key_down(vkk); time.sleep(_seg); key_up(vkk)
                            _left -= _seg
                            if _left > 0.01:
                                time.sleep(0.20)
                                _sky2 = self._read_sky_now()
                                if _sky2 <= A_CEIL_STOP:
                                    log("   ⛔ 天花板硬闸：已降到天空 %.0f%%（≤%.0f%%）→ 立即停手，"
                                        "剩余 %.1fs 不再按" % (_sky2 * 100.0, A_CEIL_STOP * 100.0, _left))
                                    break
                    else:
                        key_down(vkk)
                        time.sleep(_vh)
                        key_up(vkk)
                except Exception as _e:
                    log("   （S 跑法升降异常：%s）" % _e)
                finally:
                    key_down(VK["W"])
                # F325-A：按升降键这一段水平速度必然掉（机头朝上/朝下），不是失速。
                #   登记成"主动控制窗口"，让卡住检测在这段时间里闭嘴，避免"抬降 → 判低速 → 再抬"的死循环。
                self._sr_vert_t = time.time()
                self._mark_idle(0.0, _vh + IDLE_GUARD_PAD)
                log("   〰 S %s %.2fs %s" % ("补升" if _vn == "SPACE" else "压降", _vh,
                                             act.get("why") or ""))
                # ★F326（三账互通）：S 跑法自己发的压降也是真 CTRL，按实际时长核销慢降欠账。
                #   旧版只有 slow_descend_tick() 会扣 `_slow_need`，于是 20:04:09 S 压降 3.49s
                #   把高度真降下来了，账面却仍欠 1.10s → 窗口到期「余 1.10s 未还清，关窗」。
                if _vn != "SPACE":
                    self._slow_credit(_vh, "S跑法压降")
        elif act.get("lat"):
            vkk = VK[act["lat"]]
            try:
                key_down(vkk)
                time.sleep(float(act.get("lat_hold") or s_run.LAT_HOLD))
                key_up(vkk)
            except Exception as _e:
                log("   （S 跑法横移异常：%s）" % _e)
            finally:
                # v50：横移由 0.28s 加长到 1.2s，长按期间必须保证 W 仍按下，否则变成原地横移不前进
                key_down(VK["W"])
            # F325-A：横移长按期间前进速度也会掉，同样登记为主动控制窗口
            self._mark_idle(0.0, float(act.get("lat_hold") or s_run.LAT_HOLD) + IDLE_GUARD_PAD)
            log("   〰 S 横移 %s（%s）" % (act["lat"], act.get("why") or ""))
        if now - getattr(self, "_sr_log_t", 0.0) >= 20.0:
            self._sr_log_t = now
            log("   " + st.snapshot(gone))
        if S_RUN_PITCH_LEVEL:
            self.pitch_level(sk)
        # F190-C（老板 C 项）：低空段的贴地俯视。放在天空救急之后：
        # 朝天优先救急，正常低空才小幅下俯看落点。
        self.pitch_ground_view(sk)

    def press_lift(self, rounds=LIFT_ROUNDS):
        """原地按空格抬升（抬头 + 空格 rounds 下）。

        v48 老板底层动作契约（2026-12-08，永久）：**飞行坐骑态按 1 下=上升，按 2 下=上升（持续升空）**；
        走路态按 1 下只是跳、按 3 下才是召唤；陆行坐骑按 2 下是"跳起来切飞行坐骑起飞"。
        所以抬升只在**已确认在飞行坐骑上**时才有效——没坐上飞行坐骑时按空格等于原地跳，
        这也是"有升空指令却仍旧贴地"的根因，起飞前必须先走 pose_state.ensure_fly（见 POSE_GUARD）。
        """
        self.pitch(-PITCH_PX)
        for _ in range(rounds):
            try:
                key_down(VK["SPACE"]); time.sleep(LIFT_HOLD); key_up(VK["SPACE"])
            finally:
                release_all()
            # F325：press_lift 是"合法逃脱/卡死自救"的公共通道（低空受阻分级脱障、低速短抬、
            #   传送落地强爬升都走这里）→ 记总账的同时进慢降队列，之后 5~8s 缓慢 CTRL 还回去。
            self._lift_debt_add(LIFT_HOLD, slow=True)
            time.sleep(0.30)
        self.lift_until = time.time() + LIFT_COOLDOWN
        self.low_next = self.lift_until
        self.lift_count += 1

    # ---- 卡住自救 ----
    def takeoff(self, why="起飞", force=False, soft=False):
        """v22：原地垂直升高再平飞。

        老板口径：以前的操作是「站到传送点 → 原地升高 → 起飞」，全程离地，
        所以不会出现贴着岩石/树冠磨的情况。这里把"原地升高"做成每段航程的固定起手。
        force=True 时跳过节流（传送落地、脱困成功后必须立刻拔高）。
        """
        if not TAKEOFF_LIFT:
            return False
        now = time.time()
        if not force and now < getattr(self, "_takeoff_next", 0.0):
            return False
        # ★ v23（老板口径“飞行不能停”）：软起手。
        #   连续顺畅航段每段都停下来原地升高 0.9s，现场就是一顿一顿。
        #   软起手只在距上次抬升超过 TAKEOFF_SOFT_COOL 时才真抬；
        #   传送落地 / 卡障脱困走 force=True，不受此限制。
        if soft and not force and now < getattr(self, "_takeoff_soft_next", 0.0):
            return False
        # F205（2026-12-09 老板）：已经在还不上账的高度上，就别再拔高。
        #   软起手是每段一次的 0.90s 净抬升，日志里 23:50~23:55 出现 7 次（航段起手/盲飞起手），
        #   而压降单拍只有 0.50s —— 抬升频率压过压降，就是"持续飞高"的直接来源。
        #   只在确有欠账（>1.2s，即已经抬上去还没还）时跳过；force=True（传送落地/脱困）不受影响。
        if soft and not force:
            try:
                _d = float(getattr(self, "_lift_debt", 0.0) or 0.0)
                if _d > 1.2:
                    log("   ⤒ 跳过起手抬升（抬升欠账 %.1fs 未还，先把高度降回来，%s）" % (_d, why))
                    self._takeoff_soft_next = now + 8.0
                    return False
            except Exception:
                pass
        sec = TAKEOFF_LIFT_SEC if (S_RUN_ENABLE or getattr(self, "_low_mode", True)) \
            else TAKEOFF_LIFT_SEC_HIGH
        self._takeoff_next = now + TAKEOFF_LIFT_COOL
        self._takeoff_soft_next = now + TAKEOFF_SOFT_COOL
        try:
            self.pitch(-PITCH_PX)
            self._hold(VK["SPACE"], sec)
            self._lift_debt_add(sec)
            self.lift_count += 1
            self.lift_until = time.time() + LIFT_COOLDOWN
            self.low_next = self.lift_until
            log("   ⤒ 原地升高起飞 %.2fs（%s，离地再平飞）" % (sec, why))
        except Exception as e:
            log("   起飞升高异常（不影响后续平飞）：%s" % e)
            return False
        return True

    def after_tp_lift(self, why=""):
        """v22：传送落地后的固定动作 —— 强爬升 + 原地升高 + 判据复位，然后再飞。

        传送会换场景：视觉基线、遮挡窗口、静止计时、低空受阻/撞障计数全部作废，
        不重置会把"传送黑屏"当深度遮挡、把"新场景光照"按旧基线判遮挡。
        """
        log("   落地处置：强爬升 %d 轮 → 原地升高 → 判据复位（%s）" % (TP_LIFT_AFTER, why or "传送脱困"))
        try:
            self.press_lift(rounds=TP_LIFT_AFTER)
        except Exception as e:
            log("   落地强爬升异常：%s" % e)
        self.takeoff("传送后", force=True)
        self._block_n = 0
        self._vis_hits = 0
        self._stuck_t = time.time()
        self._high_until = time.time() + HIGH_WINDOW
        try:
            collide_learn.reset_visual()
        except Exception:
            pass
        try:
            self.tp_count += 1
        except Exception:
            pass
        # v22：传送落地后游戏常留一层面板（区域信息/星脉面板）盖住小地图，
        # 不先收掉就会"落地即失明"，上层把面板当成定位丢失再传一次 → 传送死循环。
        self.clear_ui_block(why or "传送落地")
        # ★ F167（老板 2026-12-09）：传送后摄像机会被游戏强制摆正到正前方 ——
        #   就在这一刻把视角记为基准并锁住，之后全程不再动垂直视角。
        self.view_lock_rearm("传送落地后")
        # ★ F375（2026-12-22 老板「传送后 / 逃脱传送后，都选择门覆盖区孔洞最大的区域」）：
        #   落地记账一行，说明这一轮之后选门只认「当天 · 门辖区 · 奇波刷新未覆盖面积最大」。
        #   纯日志，不读屏幕、不算矩阵，不动任何时序（落地该抬升该复位的一步没少）。
        if _qiwo_on():
            log("   🚩 F375 口径：传送落地后选门只认「当天奇波刷新未覆盖面积最大」的门辖区"
                "（GAIN = 辖区∩R80刷新区∩今日未覆盖，覆盖区 04:00 日切）")
        # ★F388-C2（2026-12-23 老板）：抬升记账与传送门绑定 —— 传送落地位置已归位，
        #   这一路（含上面 press_lift 落地强爬升）的抬升欠账与新场景无关，一律化债清零。
        #   老板原话：「还不起就不再抬，这是有问题的，每次传送位置会归位，所以，记账要和传送门绑定，
        #   传送了就化债了。」不清的话账本从上一个门背过来，新门起手就被"欠账 > 1.2s 跳过起手抬升"压住。
        try:
            _d0 = float(getattr(self, "_lift_debt", 0.0) or 0.0)
            _s0 = float(getattr(self, "_slow_need", 0.0) or 0.0)
            self._lift_debt = 0.0
            self._slow_need = 0.0
            self._slow_win_end = 0.0
            self._ceil_lock_t = 0.0
            self._tp_grace_t = time.time() + A_CEIL_TP_GRACE
            if _d0 > 0.05 or _s0 > 0.05:
                log("   🧾 传送化债：抬升欠账 %.2fs ／ 慢降额度 %.2fs → 清零"
                    "（位置已归位，新门起手不再背旧门的账）" % (_d0, _s0))
        except Exception as _e:
            log("   传送化债异常（不影响落地）：%s" % _e)

    def clear_ui_block(self, why="", rounds=2):
        """v22：落地被面板遮住小地图时，逐层收掉，直到重新读到定位。

        v22 边界试飞实测：传送成功、落点已读到，但随后 read_pos 连 10s 返回 None，
        画面是「商城/委托/星临图鉴」面板 —— 面板占位时小地图不可见，属可恢复遮挡，
        不能算 MAP 丢，也不能再触发一次传送。

        v24（2026-12-07）：原来这里是"每轮盲按一次 ESC"。世界界面没有面板可收时，
        ESC 直接把人推进主页面/主页大厅，小地图 HUD 一并消失 → 上层判 LOST → 试飞中止。
        现在每按一次前先用 aa_ui 认画面（搬 AzurAssistant 的模板/ROI/阈值）：
        主页面→ESC 回世界、大地图→M、面板→ESC 收一层、世界→立刻收手，再读定位。
        """
        try:
            cur = read_pos(timeout=1.2) or read_pos(timeout=1.2, allow_stale=True)
        except Exception:
            cur = None
        if cur is not None:
            return
        for i in range(rounds):
            try:
                self.focus()
            except Exception:
                pass
            log("   ⤺ 落地读不到定位（疑似被面板盖住）→ 先认界面再收一层 %d/%d" % (i + 1, rounds))
            act = "none"
            try:
                import aa_ui
                act = aa_ui.escape_layer("fs_ui_%d" % i, log=log)
            except Exception as e:
                log("   ⚠ aa_ui 不可用（%s）→ 退回按一次 ESC" % e)
                try:
                    key_down(VK["ESC"])
                    time.sleep(0.12)
                    key_up(VK["ESC"])
                    act = "esc"
                except Exception:
                    release_all()
                    break
            if act == "none":
                log("   ✔ 画面已在世界，不再按 ESC")
            time.sleep(1.2)
            try:
                cur = read_pos(timeout=1.5) or read_pos(timeout=1.5, allow_stale=True)
            except Exception:
                cur = None
            if cur is not None:
                log("   ✔ 面板收掉，定位恢复 %r" % (cur,))
                return
        log("   ✖ 收层 %d 次后仍无定位（%s）→ 交上层按暂盲等" % (rounds, why or "传送落地"))

    def _lift_push(self, sec=1.9):
        """边升边进：抬头 + 同时按住 空格/W，专治卡山崖、卡岩石顶部。"""
        self.pitch(-PITCH_PX)
        try:
            key_down(VK["SPACE"])
            key_down(VK["W"])
            time.sleep(0.8)
            key_up(VK["SPACE"])
            if sec > 0.8:
                time.sleep(sec - 0.8)
            key_up(VK["W"])
        finally:
            release_all()
        # F325：卡山崖/卡岩石顶的地形脱困属于"合法逃脱升空" → 进 5~8s 慢降代偿队列
        self._lift_debt_add(min(sec, 0.8) + max(0.0, sec - 0.8) * 0.5, slow=True)
        self.lift_until = time.time() + LIFT_COOLDOWN
        self.low_next = self.lift_until
        self.lift_count += 1
        time.sleep(0.25)

    def _hold(self, vk, sec):
        """短按某个键，压住后必释放全部，避免脏键。"""
        try:
            key_down(vk)
            time.sleep(sec)
            key_up(vk)
        finally:
            release_all()
        time.sleep(0.20)

    def _probe(self, base):
        """短推 W 试探：相对卡住点是否真的飞出去。"""
        try:
            key_down(VK["W"])
            # v21：试探按位移不按时长——慢坐骑 1.4s 只飞十几米，会被误判"没脱困"
            time.sleep(self.hold_for(ESC_PROBE_M))
            key_up(VK["W"])
        finally:
            release_all()
        time.sleep(0.25)
        cur = read_pos(timeout=1.5)
        if cur is None:
            return False, 0.0
        d = base.dist(cur)
        return d >= ESC_TRAVEL, d

    # ---- 地形感知脱困（不依赖 AP 坐标，用画面开阔度/天空占比爬山）----
    def _tg(self):
        import terrain_guard as tg
        return tg

    # ---- F363（2026-12-21 老板）：洞内全黑快速脱困 ----------------
    def _dark_metrics(self, gap=None):
        """带节流的暗区采样。返回 (in_cave, metrics)，抓帧失败一律判"非暗区"。"""
        gap = DARK_GUARD_SAMPLE_GAP if gap is None else float(gap)
        now = time.time()
        if now - float(getattr(self, "_dark_sample_t", 0.0) or 0.0) < gap:
            return bool(getattr(self, "_dark_last", False)), getattr(self, "_dark_m", None)
        self._dark_sample_t = now
        _m, _r = None, False
        try:
            _tgmod = self._tg()
            _img = _tgmod.grab("dark")
            if _img is not None:
                _m = _tgmod.metrics(_img)
                _r = bool(_tgmod.in_cave(_m))
        except Exception as e:
            log("   ⚠ 暗区采样异常（按非暗区处理）：%s" % e)
        self._dark_last, self._dark_m = _r, _m
        return _r, _m

    def _dark_reset(self, cur=None, keep_lift=False):
        self._dark_t0 = time.time()
        self._dark_ref = cur
        if not keep_lift:
            self._dark_lifted = False

    def dark_escape_guard(self, cur, spd=0.0, gone=0.0):
        """洞内全黑快速脱困：22s 停滞 + 一次抬升 + 必要时传送。

        返回 (act, text)：
          act = None  没动手 / 交回原链路
          act = "lift" 已抬头+抬升一次（调用方重置计速后继续飞）
          act = "tp"   已传送脱困（调用方直接返回）
        保护：只有"已受阻 + 画面 in_cave + 停滞满窗口 + 净位移小"同时成立才动手。
        """
        if not DARK_GUARD_ON:
            return None, ""
        now = time.time()
        if not getattr(self, "_dark_started", False):
            self._dark_started = True
            self._dark_t0 = now
            self._dark_ref = cur
        # 洞内常常读不到坐标：cur=None 也要让窗口继续走（人确实卡住了），
        # 等迟到的坐标再补位移基准；绝不能因为取不到 cur 就把窗口无限重置。
        if getattr(self, "_dark_ref", None) is None and cur is not None:
            self._dark_ref = cur
        _t = now - float(getattr(self, "_dark_t0", now) or now)
        # 中间长时间没进受阻支路（人一直在正常飞）→ 视为新窗口，别拿旧时间戳一卡就动手
        if _t > max(DARK_GUARD_SEC * 4.0, 60.0):
            self._dark_reset(cur)
            return None, ""
        if _t < DARK_GUARD_SEC:
            return None, ""                       # 没到窗口：零成本，连帧都不抓
        if now < float(getattr(self, "_dark_next", 0.0) or 0.0):
            return None, ""                       # 传送冷却中，交回原链路
        _cave, _m = self._dark_metrics()
        if not _cave:
            self._dark_reset(cur)
            return None, ""
        _net = 0.0                                # 窗口内净位移（米）
        try:
            if cur is not None and self._dark_ref is not None:
                _net = float(cur.dist(self._dark_ref)) * float(_m_per_px())
        except Exception:
            _net = 0.0
        if _net >= DARK_GUARD_NET_M:
            self._dark_reset(cur)                 # 人在飞，不算困住
            return None, ""
        _info = ""
        try:
            if _m:
                _info = "亮度%.0f/暗45 %.0f%%/天空%.0f%%" % (
                    float(_m.get("vmean", 0.0)), float(_m.get("dark45", 0.0)),
                    float(_m.get("sky_top", 0.0)))
        except Exception:
            _info = ""
        # 第一步：只抬头 + 抬升一次，不碰传送
        if not getattr(self, "_dark_lifted", False):
            self._dark_lifted = True
            self._dark_t0 = now
            self._dark_ref = cur
            log("   ▣ 暗区停滞 %.0fs 未脱出（%s，净位移 %.0fm）→ 抬头抬升一次"
                % (_t, _info, _net))
            try:
                self._tg().look_up(2)
            except Exception:
                pass
            try:
                self.press_lift(rounds=LIFT_ROUNDS + 2)
            except Exception as e:
                log("   ⚠ 暗区抬升失败：%s" % e)
            return "lift", "暗区抬升"
        # 第二步：抬升后仍满一个窗口不脱 → 传送兜底
        self._dark_next = now + DARK_GUARD_TP_COOL
        self._dark_reset(cur)
        log("   ▣ 暗区 %.0fs 抬升后仍不脱（%s，净位移 %.0fm）→ 传送脱困"
            % (_t, _info, _net))
        try:
            key_up(VK["W"])
            time.sleep(0.15)
        except Exception:
            pass
        try:
            if self.tp_escape("洞内全黑 %.0fs 未脱出" % _t):
                self.after_tp_lift("暗区全黑")
                return "tp", "暗区传送脱困"
            log("   ✖ 暗区传送脱困未成功，交回原链路继续自救")
        except Exception as e:
            log("   ⚠ 暗区传送异常：%s" % e)
        return None, ""

    def tp_escape(self, why=""):
        """最后兜底：打开 M 地图找可传送点（星脉节点/BOSS 点）并传送。返回是否成功。"""
        if not TP_ESCAPE:
            return False
        try:
            import tp_teleport
        except Exception as e:
            log("   传送脱困不可用：%s" % e)
            return False
        release_all()
        # 以前不管从哪条路径来都打同一句"地形/常规自救均无效"，从撞界路径触发时读起来就像
        # "一开局就传送"；现在把触发原因写清楚。
        log("   ⚠ 已经绕不出来（%s）→ 才启用 M 地图传送脱困" % (why or "卡在原地"))
        ok = False
        try:
            _c = read_pos(timeout=1.2)
            _near = (_c.x, _c.y) if (_c is not None and _c.x is not None) else None
        except Exception:
            _near = None
        try:
            # 带当前坐标进去：do_teleport v19 会先按真值名册直传——最近的普通传送点优先、
            # BOSS 兜底、金色强敌排除；名册全失败才退回模板扫描。
            # max_try=3：够覆盖"最近 3 个普通点"，又不至于一个个试到天荒地老（老板反馈"卡很久"）
            # F223（2026-12-10）：zone 以前写死 "fls"，在 xysg 补扫时配准拿错底图、
            #   temp\sift_fls_tpname_* 全 inliers=0 → 脱困永远失败、扫图卡边界死循环。
            #   改为动态取当前区域，并打日志留账。
            _zone, _zsrc = _live_region()
            log("   传送脱困区域：%s（来源 %s）" % (_zone, _zsrc))
            # ★ F350-B（2026-12-20）：选门派单。三闸（门覆盖全 + 整图覆盖率 ≥ ESCAPE_COV_HI
            #   + 还有未扫空洞）都过时，改传「离未扫空洞最近、且不是我现在站的这个门」，
            #   不再一律传"离我最近的门"——那正是 14:34~15:04 反复回到同一块的原因。
            #   闸门不过 / 算不出 prefer → _pf 为 None，行为与旧版完全一致（由近到远）。
            _pf = None
            try:
                _pf = _escape_prefer(_zone, _near, dry_log=log)
            except Exception as e:
                log("   F350-B 选门失败（不影响脱困）：%s" % e)
                _pf = None
            _dry = int(os.environ.get("FLY_ESCAPE_DRY", "0") or 0)
            if _dry:
                log("   F350-B DRY：不点传送，只报选门结果 prefer=%r（FLY_ESCAPE_DRY=%d）"
                    % (_pf, _dry))
                return False
            ok = tp_teleport.do_teleport(max_try=3, near=_near, zone=_zone, by_name=True,
                                         prefer=_pf)
        except Exception as e:
            log("   传送脱困异常：%s" % e)
        log("   %s 传送脱困%s" % ("✔" if ok else "✖", "成功，位置已重置" if ok else "失败（地图上无可传送点）"))
        return ok

    def terrain_escape(self, tag="", big=TERRAIN_BIG, sec=1.4):
        """环视 8 方向各短推，选“画面最开阔/天空最多”的方向推进。
        专治山洞/岩壁内乱飞乱窜、AP 定位失效等场景。返回 (成功, 说明)。"""
        try:
            tg = self._tg()
        except Exception as e:
            log("   地形模块不可用：%s" % e)
            return False, "无地形模块"
        log("   地形脱困开始 %s（开阔度爬山 %d 轮）" % (tag, big))
        for it in range(big):
            p = panic()
            if p:
                raise KeyboardInterrupt("急停：" + p)
            res = []
            for k in range(8):
                p = panic()
                if p:
                    raise KeyboardInterrupt("急停：" + p)
                tg.turn(45)
                time.sleep(0.28)
                self._hold(VK["W"], sec)
                m = tg.metrics(tg.grab("te_%d_%d" % (it, k)))
                if m:
                    res.append((m["open_score"] + m["sky_top"] * 0.6, k, m))
            if not res:
                return False, "无画面"
            res.sort(key=lambda r: -r[0])
            sc, k, mk = res[0]
            log("   最开阔 %3d° 评分%.1f（开阔%.1f 天空%.0f%% 亮度%.0f）"
                % ((k + 1) * 45 % 360, sc, mk["open_score"], mk["sky_top"], mk["vmean"]))
            tg.turn(((k + 1) * 45) % 360 - (7 * 45) % 360)
            time.sleep(0.3)
            for _ in range(3):
                p = panic()
                if p:
                    raise KeyboardInterrupt("急停：" + p)
                self._hold(VK["W"], self.hold_for(BOUND_RETREAT_M))
            m2 = tg.metrics(tg.grab("te_%d_go" % it))
            if m2:
                log("   推进后 开阔%.1f 天空%.0f%% 亮度%.0f"
                    % (m2["open_score"], m2["sky_top"], m2["vmean"]))
                if m2["open_score"] > TERRAIN_OK_OPEN and m2["sky_top"] > 15:
                    return True, "画面开阔"
            cur = read_pos(timeout=1.2)
            if cur is not None:
                ok, d = self._probe(cur)
                if ok:
                    return True, "位移 %.0fm" % d
        return False, "未见开阔"

    def escape(self, tag=""):
        """卡住自救：依次尝试 上升 → 下降 → 后退 → 左迂回 → 右迂回。
        每个动作后短推 W 验证位移，≥ESC_TRAVEL 视为脱困，返回 (True, 策略名, 位移)。"""
        base = read_pos(timeout=1.5)
        if base is None:
            return False, "定位丢失", 0.0
        log("   自救开始 %s @(%r)，依次尝试边升边进/上升/再爬升/后退/左右迂回/下降再进" % (tag, base))
        plan = (
            ("边升边进", lambda: self._lift_push(1.9)),
            ("上升", lambda: self.press_lift(rounds=LIFT_ROUNDS + 1)),
            ("再爬升", lambda: self.press_lift(rounds=LIFT_ROUNDS + 2)),
            ("后退再进", lambda: self._hold(VK["S"], ESC_BACK)),
            ("左迂回", lambda: self._hold(VK["A"], ESC_SIDE)),
            ("右迂回", lambda: self._hold(VK["D"], ESC_SIDE)),
            ("下降再进", lambda: (self._hold(VK["CTRL"], 1.1),
                                self._hold(VK["W"], self.hold_for(40.0)))),
        )
        for name, act in plan:
            p = panic()
            if p:
                raise KeyboardInterrupt("急停：" + p)
            try:
                act()
            except KeyboardInterrupt:
                raise
            except Exception as e:
                log("   自救-%s 动作异常：%s" % (name, e))
                continue
            ok, d = self._probe(base)
            log("   自救-%s：试探位移 %.1fm %s" % (name, d, "→ 脱困" if ok else "→ 未脱困"))
            if ok:
                self.esc_ok += 1
                return True, name, d
        self.esc_fail += 1
        return False, "全部自救无效", 0.0

    # ---- v21 坐骑速度实测 / 按距离反算时长（2026-12-06 老板：不同坐骑速度不一样）----
    def speed(self):
        """当前坐骑速度 m/s：实测有效期内用实测，否则兜底 34。"""
        v = getattr(self, "_v_ms", None)
        if v and time.time() - getattr(self, "_v_t", 0.0) < SPEED_CAL_TTL:
            return float(v)
        return float(SPEED_FALLBACK)

    def hold_for(self, meters):
        """按目标位移反算按键时长：快坐骑不会被一口气甩出去，慢坐骑也够飞到位。"""
        v = max(self.speed(), 1.0)
        return max(0.12, min(2.60, float(meters) / v))

    def block_escape_staged(self, spd=0.0, gone=0.0, tag=""):
        """F265：低空受阻「分级脱障」——逐级 S 后退 + 递增抬升高度。

        老板口径（2026-12-13）：「抬升脱障加个分级，依次 S 后退，递增升级高度」。
        级数来自 `_block_n`（本航段第几次受阻，`mm_scan_run` 每段重置）：
          1 级 → 轻抬 2 连 + 边升边进 1.4s（原行为，贴地失速一级就够）
          2 级 → S 后退 22m → 抬 3 连 → 边升边进 1.8s
          3 级 → S 后退 40m → 抬 4 连 → 边升边进 2.2s
          4 级 → S 后退 65m → 抬 5 连 → 边升边进 2.6s（仍无效交地形脱困/传送）
        两道护栏：
          ① 距红线 < BLOCK_ESC_BACK_BOUND_M 时不后退（后退方向可能正朝红线），只抬升；
          ② 抬升欠账 ≥ 顶格×BLOCK_ESC_DEBT_GUARD 时本级少抬一次
             （F263 教训：欠账顶格会让后续航段全部「跳过起手抬升」→ 越飞越贴地）。
        返回 (级数, 说明文本)，供调用方写日志。
        """
        lv = int(getattr(self, "_block_n", 1) or 1)
        lv = max(1, min(lv, BLOCK_ESC_LEVELS))
        i = lv - 1
        back_m = float(BLOCK_ESC_BACK_M[i] or 0.0)
        rounds = int(BLOCK_ESC_ROUNDS[i])
        push = float(BLOCK_ESC_PUSH_SEC[i])
        win = float(BLOCK_ESC_HIGH_WIN[i])
        notes = []
        # ① 抬升欠账护栏（F263：欠账顶格 → 起手永远跳过抬升 → 贴地）
        dbt = float(getattr(self, "_lift_debt", 0.0) or 0.0)
        if rounds > 2 and dbt >= ALT_DEBT_MAX * BLOCK_ESC_DEBT_GUARD:
            rounds -= 1
            notes.append("欠账%.1fs偏高→少抬1下" % dbt)
        # ② 主循环此刻按着 W，W+S 互抵等于没退：先松 W 再退
        try:
            key_up(VK["W"])
        except Exception:
            pass
        if back_m > 0.0:
            bd = None
            try:
                pt = read_pos(timeout=1.2) or read_pos(timeout=1.2, allow_stale=True)
                if pt is not None:
                    bd, _bsrc = self.bound_dist_any(pt)
            except Exception:
                bd = None
            if bd is not None and bd < BLOCK_ESC_BACK_BOUND_M:
                notes.append("距红线%.0fm→只抬不退" % bd)
            else:
                sec = self.hold_for(back_m)
                try:
                    self._hold(VK["S"], sec)
                    notes.append("S后退%.0fm/%.1fs" % (back_m, sec))
                except Exception as _e:
                    notes.append("S后退异常(%s)" % _e)
                time.sleep(0.15)
        # ③ 抬更高 + 边升边进（先离开障碍面再前进）
        try:
            self.press_lift(rounds=rounds)
            self._lift_push(sec=push)
        except Exception:
            pass
        self._high_until = time.time() + win
        self._block_next = time.time() + BLOCK_LIFT_COOL
        self._stuck_t = time.time()
        # ★F326（三账互通）：脱障高飞结束点登记给慢降通道 —— 高飞这 win 秒内慢降被挂起
        #   且窗口停表，飞完立刻强制补一拍，不再出现「高飞 15s 盖住 5~8s 窗口 → 一拍没发」。
        self._slow_force_after = self._high_until
        return lv, "L%d/%d %s → 抬升%d连+边升边进%.1fs（高飞%.0fs）" % (
            lv, BLOCK_ESC_LEVELS, "，".join(notes) if notes else "轻抬",
            rounds, push, win)

    def cal_speed(self, force=False):
        """实测坐骑飞行速度（m/s），失败返回 False（调用方继续用兜底值）。

        老板 2026-12-06：飞行有速度判定，不同坐骑速度不一样。原来所有推进时长都按
        34m/s 写死，换坐骑就失配：快坐骑同样 hold 飞得远（贴边采样直接撞线），
        慢坐骑推不动（被误判卡住）。这里用 AP 位移 / 实测时长算真速。

        安全保护（都是实测踩出来的）：
        - AP 不在 LIVE 不测（暂盲期间位移是假的）；
        - 离红线不足 SPEED_CAL_SAFE_M 不测——测速本身就要真飞一步，贴边测等于自杀；
        - 位移过小或速度不在合理区间的结果直接丢弃，宁可退回兜底值也不写脏。
        """
        if not force and getattr(self, "_v_ms", None) \
                and time.time() - getattr(self, "_v_t", 0.0) < SPEED_CAL_TTL:
            return True
        if ap_vision(refresh=True)[0] != VISION_LIVE:
            log("   测速跳过：AP 当前不是 LIVE（%s）" % VISION["why"])
            return False
        p0 = read_pos(timeout=1.2)
        if p0 is None:
            return False
        try:
            _st, _dm = self.mb_state(p0)[:2]
        except Exception:
            _st, _dm = None, None
        if _st in ("HARD", "WARN") and _dm is not None and abs(_dm) < SPEED_CAL_SAFE_M:
            log("   测速跳过：离红线 %.0fm < %.0fm，不在边界带里试飞" % (abs(_dm), SPEED_CAL_SAFE_M))
            return False
        t0 = time.time()
        try:
            self._hold(VK["W"], SPEED_SAMPLE_S)
        finally:
            release_all()
        dt = max(time.time() - t0, 0.05)
        time.sleep(0.15)
        p1 = read_pos(timeout=1.2)
        if p1 is None:
            return False
        d = p0.dist(p1)
        v = d / dt
        if d < SPEED_SAMPLE_MIN_M or not (SPEED_OK_MIN <= v <= SPEED_OK_MAX):
            log("   测速无效：%.1fm / %.2fs = %.1f m/s（门槛 %.0fm，区间 %.0f~%.0f）→ 兜底 %.0f"
                % (d, dt, v, SPEED_SAMPLE_MIN_M, SPEED_OK_MIN, SPEED_OK_MAX, SPEED_FALLBACK))
            return False
        self._v_ms, self._v_t = v, time.time()
        log("   ✔ 坐骑速度实测 %.1f m/s（%.1fm / %.2fs）→ 推进时长、采样步长、卡住阈值全按此换算"
            % (v, d, dt))
        return True

    # ---- v19 真实航向 / 闭环转向（AP heading 不可用）----
    def h_true(self, hold=None, tries=3, min_m=2.5):
        """用真实位移反推当前航向（度，与 bearing()/advance 的 deg 同域）。

        老板 2026-12-06 实测：静止时 AP heading 恒为 None；飞行时恒为 296.1°，
        而真实位移反推是 146~162°，平均差约 140°。也就是说 align() 一直在按假值转，
        转完还是朝边界飞——这就是"撞界后原地不动"的根因。这里改成飞一小步看位移。

        v21：hold 不再写死 0.7s，按 H_TRUE_TRY_M 目标位移反算——采样步长恒定，
        快坐骑不会一按就冲出 40m 把自己顶到红线上。
        """
        if hold is None:
            hold = self.hold_for(H_TRUE_TRY_M)
        self._blind = False               # v20：区分"AP 暂盲测不出" vs "真被顶住没位移"
        blind_n = 0
        for _ in range(tries):
            p0 = read_pos(timeout=1.2)
            if p0 is None:
                # v27（2026-12-10 15:4x 真机）：旧版只在 VISION 非 LIVE 时才算盲，但故障形态
                #   恰恰是"小地图看得见、模板匹配没出坐标"（score 0.72 / margin 0.05 未过门槛），
                #   mode 仍是 LIVE → blind_n 不增 → _blind 恒 False → bound_slide 把"测不出航向"
                #   误判成凸角/双红线夹缝 → 2 次撞界顶满 BOUND_RETRY_MAX → 传回同一落点 → 再撞。
                #   read_pos 返回 None 本身已说明取不到可信坐标，一律计盲。
                blind_n += 1
                continue
            try:
                self._hold(VK["W"], hold)
            finally:
                release_all()
            time.sleep(0.2)
            p1 = read_pos(timeout=1.2)
            if p1 is None:
                blind_n += 1              # v27：同上——取不到可信坐标即判盲，不再依赖 VISION mode
                continue
            if p0.dist(p1) < min_m:
                continue                      # 没挪动（被边界/地形顶住）→ 方位不可信，重来
            deg = bearing(p0, p1)
            self._h_true = deg
            return deg
        if blind_n:
            self._blind = True
            log("   AP 暂盲 %d 次（%s）→ 航向测不出；这是小地图被遮，不是 MAP 丢、不是连不上"
                % (blind_n, VISION["why"]))
        return None

    def turn_to(self, target, tol=BOUND_TURN_TOL, rounds=5):
        """按实测航向闭环转到 target 方向，返回 (是否到位, 实测航向)。

        鼠标左右与角度变化的符号不写死：每轮复测，误差变大就翻符号，
        这样换设备/换分辨率也不会越转越偏（自适应退化到 align 的旧行为）。
        """
        if target is None:
            return False, getattr(self, "_h_true", None)
        # v20：开图/读图/进菜单时小地图被盖住，每轮都测不出航向 → 会被误判成"撞墙转不动"。
        #   先等一眼（不是 MAP 丢），别把暂盲当失败写进日志和后续决策。
        if ap_vision(refresh=False)[0] != VISION_LIVE:
            vision_wait(1.5, "航向采样")
        sign = float(getattr(self, "_turn_sign", 1.0))
        last = None
        h = None
        _h_before = None      # v26 增益自学习：上一轮转前航向
        _px_last = 0          # v26 增益自学习：上一轮鼠标位移
        for _ in range(rounds):
            # 采样时长按 H_TRUE_TRY_M 反算（v21）：0.5s 采样时首飞实测航向报 -180°、
            # 真实位移却是 154°（差 26°），短采样吃到滑翔/惯性分量；但写死 0.7s 换个快
            # 坐骑就冲出 40m+，贴边采样直接撞线。所以固定"位移"而不是固定"秒数"。
            h = self.h_true(min_m=4.0)
            if h is None:
                return False, None
            err = wrap(target, h)
            if abs(err) <= tol:
                self._turn_sign = sign
                return True, h
            if last is not None and abs(err) > abs(last) + 3.0:
                sign = -sign
                self._turn_sign = sign
            # v26（2026-12-07 15:22 实测）：固定 6.0px/° 换算是错的 —— 实测 336px 只转出约 10°，
            #   多轮也就转 30°，于是"偏 56° 只纠正到 27° 就报未到位"，后面的推进全程都是歪的。
            #   现在按自己学到的 gain 换算，并用"上一轮转前航向 → 这一轮实测航向"回归增益。
            if _h_before is not None and abs(_px_last) >= 60:
                _delta = abs(wrap(h, _h_before))
                if 2.0 <= _delta <= 90.0:
                    _g = _delta / abs(_px_last)
                    if 0.005 <= _g <= 1.5:
                        _sign_g = 1.0 if self.gain >= 0 else -1.0
                        self.gain = _sign_g * (0.7 * abs(self.gain) + 0.3 * _g)
            last = err
            _mag = max(180.0, min(1400.0, abs(err) / max(abs(self.gain), 1e-6) * 0.85))
            px = int(_mag) * sign * (1 if err > 0 else -1)
            _h_before, _px_last = h, px
            try:
                mouse_move(int(px))
                time.sleep(0.24)
                key_down(VK["W"])
                time.sleep(0.3)
                key_up(VK["W"])
            finally:
                release_all()
            time.sleep(0.4)
        h = self.h_true(min_m=4.0) or h
        if h is None:
            return False, None
        return abs(wrap(target, h)) <= tol * 2.0, h

    def bound_slide(self, cur, deg=None, meters=BOUND_SLIDE_M, need=BOUND_SLIDE_MIN, _retry=0):
        """沿边界切线滑行，而不是停手等传送。返回实际挪动的米数。

        做法：先拿到"朝内陆"方向（MAP 红线安全方向优先），取它的两条切线 ±90°，
        选离当前航向更近的那条（少改向 = 少绕路），转过去推一段；两条切线都推不动
        说明这是凸角/双红线夹缝，改为朝内陆直接退出去。
        """
        base = cur if cur is not None else read_pos(timeout=1.5)
        if base is None:
            return 0.0
        self._slide_blind = False         # v27：每次滑行先清标记，只有"取不到坐标"才置位
        _safe = None
        try:
            _st, _dm, _mwhy, _safe = self.mb_state(base)
        except KeyboardInterrupt:
            raise
        except Exception:
            _safe = None
        if _safe is None:
            try:
                _safe = center_escape_dir(base)
            except Exception:
                _safe = None
        if _safe is None:
            log("   沿边滑行：拿不到朝内陆方向 → 先不滑")
            return 0.0
        _ref = deg if deg is not None else getattr(self, "_h_true", None)
        blind_n = 0                      # v20：其中几条"未到位"其实是 AP 暂盲，不是撞墙
        dirty_n = 0                      # F306：其中几条位移是 p1 脏算出来的假推进，不作数
        cands = [(float(_safe) + 90.0) % 360.0, (float(_safe) - 90.0) % 360.0]
        if _ref is not None:
            cands.sort(key=lambda d: abs(wrap(d, float(_ref))))
        log("   沿边滑行：朝内陆 %.0f°，试切线 %.0f° / %.0f°（当前航向 %s，目标 %.0fm）"
            % (float(_safe), cands[0], cands[1],
               "未知" if _ref is None else "%.0f°" % float(_ref), meters))
        for k, d in enumerate(cands):
            ok, h = self.turn_to(d)
            log("   沿边-切线%d(%.0f°)：转向 %s（实测航向 %s）"
                % (k + 1, d, "到位" if ok else "未到位",
                   "无" if h is None else "%.0f°" % h))
            if (not ok) and h is None and getattr(self, "_blind", False):
                blind_n += 1
            # ★ 推进基准取"转向之后"的坐标：首飞实测，turn_to 期间按 W 已飞出一大段，
            #   把那段算进滑行位移会误判成"滑行成功"，也看不出真实推进方向。
            p1 = read_pos(timeout=1.2) or base
            # 推进分段：按 BOUND_SEG_M 位移量一次，够了就松 W。旧版一口气按 1.2~2s，
            #   首飞一次冲出 162m，方向还朝着边界外侧，等于拿边界撞着玩。
            #   v21：秒数不能写死——推进时长和分段都按实测坐骑速度反算，快慢坐骑都落在同一距离上。
            _v = self.speed()
            # 目标位移 ×1.3 换算成秒（留 30% 余量，靠下面的分段采样提前松 W）
            sec = max(0.30, min(2.5, meters * 1.3 / max(_v, 1.0)))
            seg = max(0.12, min(0.40, BOUND_SEG_M / _v))
            q = None
            try:
                key_down(VK["W"])
                t0 = time.time()
                while time.time() - t0 < sec:
                    time.sleep(seg)
                    q = read_pos(timeout=0.8) or q
                    if q is not None and math.hypot(q.x - p1.x, q.y - p1.y) >= meters * 1.3:
                        break
                key_up(VK["W"])
            finally:
                release_all()
            time.sleep(0.3)
            nxt = read_pos(timeout=1.5) or q
            if nxt is None:
                continue
            real = math.hypot(nxt.x - base.x, nxt.y - base.y)          # 含转向的总位移
            step = math.hypot(nxt.x - p1.x, nxt.y - p1.y)              # 本次推进位移
            # ★ F306：p1 脏（AP 暂盲/重锁把基准写成别处坐标）会让 step 变成几百上千米的假推进，
            #   一次就把"滑不动"判成"已脱困"。超出合理范围一律不采信。
            if step > real + BOUND_SLIDE_DRIFT_M or step > meters * BOUND_SLIDE_STEP_CAP:
                log("   沿边-切线%d：本次推进 %.0fm 与合计 %.0fm / 目标 %.0fm 不符（疑 p1 脏·定位重锁）"
                    % (k + 1, step, real, meters))
                log("   沿边-切线%d：这条切线的位移不作数（既不判脱困，也不判撞死）→ 换下一条" % (k + 1))
                dirty_n += 1
                continue
            _mv = bearing(p1, nxt) if step > 1.0 else None
            _inward = None if _mv is None else abs(wrap(float(_safe), _mv))
            log("   沿边-切线%d：推进 %.0fm（合计 %.0fm）%s"
                % (k + 1, step, real,
                   "" if _inward is None else ("，方向偏离内陆 %.0f°" % _inward)))
            if _inward is not None and _inward > BOUND_SLIDE_OFF_MAX:
                log("   沿边-切线%d：实际在朝边界外侧飞（偏差 %.0f° > %.0f°）→ 这条切线作废"
                    % (k + 1, _inward, BOUND_SLIDE_OFF_MAX))
                continue
            # ★ F302：是否"离开贴边"必须看本次推进 step。旧版看 real（含转向飘移）→
            #   "推进 0m（合计 82m）"也判成功，滑行回来立刻又贴同一条边，凸点处无限绕圈。
            _okm = step if BOUND_SLIDE_STEP_ONLY else real
            if _okm >= need and step > 0.5:
                if BOUND_SLIDE_STEP_ONLY and real > _okm + BOUND_SLIDE_MIN:
                    log("   （本次推进 %.0fm / 含转向合计 %.0fm：按推进计，转向飘移不算脱困）"
                        % (step, real))
                self._slide_ok = getattr(self, "_slide_ok", 0) + 1
                return _okm
        if dirty_n:
            # ★ F306：所有试过的切线位移都被判脏 → 这一拍既拿不到真推进、也证明不了撞死。
            #   按"取不到可信坐标"处理：置暂盲标记让上层等定位，绝不当成凸角死点去硬退。
            log("   沿边滑行：%d 条切线的位移被判脏（定位重锁）→ 本次滑行作废，等定位重来" % dirty_n)
            self._slide_blind = True
            return 0.0
        if blind_n:
            log("   沿边滑行：%d 条切线的“未到位”是 AP 暂盲造成的（%s）→ 不是撞在红线/凸角上"
                % (blind_n, VISION["why"]))
            if _retry < 1 and vision_wait(2.0, "沿边判定"):
                log("   AP 回来了 → 沿边滑行重试一次")
                return self.bound_slide(cur, deg, meters, need, _retry=1)
            log("   AP 没回来 → 这次滑行作废（不算滑成功，也不算撞墙）")
            self._slide_blind = True      # v27：本次"滑不动"是定位暂盲，不是撞死在凸角上
            return 0.0
        # 两条切线都推不动：凸角/双红线夹缝 → 朝内陆直接退出来
        log("   沿边滑行两条切线都推不动 → 判凸角/双红线夹缝，朝内陆 %.0f° 退出去" % float(_safe))
        # ★ F302-B（2026-12-16 老板「卡在凸点无限绕圈」）：凸角回退加"升温"。
        #   实测 14:37:55 / 14:38:31 两拍都是"两条切线推不动 → 凸角回退 2m / 86m"，
        #   退了跟没退一样，下一拍回到原地继续撞。这里第一次退不动就立刻加长退，
        #   一次调用内升级，不靠跨拍状态（跨拍状态会被 bound_stops 清零打断）。
        _step = 0.0
        _nxt = None
        for _round, _m in enumerate((BOUND_RETREAT_M, BOUND_PIN_ESCAPE_M), 1):
            self.turn_to(float(_safe))
            p2 = read_pos(timeout=1.2) or base     # ★ F302：回退位移从"转向之后"起算
            try:
                key_down(VK["W"])
                time.sleep(self.hold_for(_m))      # v21：贴边退出按位移换算，快坐骑不超冲
                key_up(VK["W"])
            finally:
                release_all()
            time.sleep(0.3)
            _p = read_pos(timeout=1.5) or _nxt
            if _p is None:
                self._slide_blind = True   # v27：连退都退不出，同样是取不到坐标，不是撞死
                return 0.0
            _step = math.hypot(_p.x - p2.x, _p.y - p2.y)
            _nxt = _p
            # ★ F306：回退位移同样会被脏 p2 放大成千百米的假推进，进而误判"已经退出去了"。
            if _step > _m * BOUND_SLIDE_STEP_CAP:
                log("   凸角回退第%d档：推进 %.0fm 与目标 %.0fm 量级不符（疑 p2 脏·定位重锁）→ 本次回退作废"
                    % (_round, _step, _m))
                self._slide_blind = True
                return 0.0
            log("   凸角回退第%d档（目标 %.0fm）：推进 %.0fm" % (_round, _m, _step))
            if _step >= BOUND_RESCUE_MIN:
                break
            if _round == 1:
                log("   凸角回退只挪了 %.0fm → 判凸角死点，加长到 %.0fm 朝内陆再退一次"
                    % (_step, BOUND_PIN_ESCAPE_M))
                self._slide_dead = True
                try:
                    _st2, _dm2, _mwhy2, _safe2 = self.mb_state(_nxt)
                    if _safe2 is not None:
                        _safe = _safe2
                except KeyboardInterrupt:
                    raise
                except Exception:
                    pass
        real = math.hypot(_nxt.x - base.x, _nxt.y - base.y)
        log("   凸角回退：推进 %.0fm（合计 %.0fm）" % (_step, real))
        if _step < BOUND_RESCUE_MIN:
            log("   凸角回退两档都推不动（最好 %.0fm）→ 交卡死/传送评估" % _step)
        return _step

    # ---- 对齐 ----
    def align(self, target, tol=ALIGN_TOL, rounds=5):
        """原地欠冲对齐。heading 仅在移动时刷新，故每轮修正后短推一小步取新值。"""
        cur = read_pos()
        if cur is None:
            return False, 0.0
        for _ in range(rounds):
            err = wrap(target, cur.h)
            if abs(err) <= tol:
                return True, abs(err)
            px = max(-1400, min(1400, err / self.gain * 0.8))
            mouse_move(px)
            time.sleep(0.28)
            try:
                key_down(VK["W"]); time.sleep(0.38); key_up(VK["W"])
            finally:
                release_all()
            time.sleep(0.32)
            nxt = read_pos()
            if nxt is None:
                return False, 999.0
            moved = wrap(nxt.h, cur.h)
            if abs(px) >= 100 and abs(moved) >= 3:
                g = moved / px
                if 0.03 <= abs(g) <= 2:
                    self.gain = 0.7 * self.gain + 0.3 * abs(g) * (1 if g > 0 else -1)
            cur = nxt
        return abs(wrap(target, cur.h)) <= tol * 1.8, abs(wrap(target, cur.h))

    # ---- 精灵蛋 ----
    def egg_scan(self):
        """截一张客户区，返回找到的蛋（Egg）或 None。"""
        if not (EGG_ENABLE and egg_hunt and minimap_bound):
            return None
        try:
            img = minimap_bound.grab_client(self.hwnd)
        except Exception as e:
            log("   截图失败(蛋)：%s" % e)
            return None
        if img is None:
            return None
        try:
            return egg_hunt.find(img)
        except Exception as e:
            log("   蛋识别异常：%s" % e)
            return None

    def egg_search(self, turns=12):
        """原地慢慢转一圈找蛋标记（视野内没有时用）。每步约 30°，12 步覆盖全圈。"""
        log("   视野内没看到蛋，原地转一圈搜索")
        for k in range(turns):
            pr = panic()
            if pr:
                raise KeyboardInterrupt("急停：" + pr)
            mouse_move(400)
            time.sleep(0.42)
            e = self.egg_scan()
            if e:
                log("   转到第 %d 步发现 %s" % (k + 1, e.desc()))
                return e
        return None

    def _mm_egg(self, img):
        """读左上角小地图上的蛋标记：返回 (方位角°, 距圆心px, 面积) 或 None。
        方位角以北为 0、顺时针为正（北向上）。用于判断远近与是否已在跟前。"""
        if img is None:
            return None
        try:
            import numpy as _np
            import cv2 as _cv2
            R = MM_R
            x0, y0 = MM_CX - R, MM_CY - R
            roi = img[y0:MM_CY + R, x0:MM_CX + R]
            if roi is None or roi.shape[0] < 2 * R or roi.shape[1] < 2 * R:
                return None
            hsv = _cv2.cvtColor(roi, _cv2.COLOR_BGR2HSV)
            # 蛋标记＝小地图上带蓝色光晕的圆球（实测 area≈390、中心在圆心东北 55px 处）
            mask = _cv2.inRange(hsv, _np.array([82, 90, 120]), _np.array([140, 255, 255]))
            mask = _cv2.morphologyEx(mask, _cv2.MORPH_CLOSE, _np.ones((3, 3), _np.uint8))
            n, lab, stats, cents = _cv2.connectedComponentsWithStats(mask, 8)
            best = None
            for i in range(1, n):
                a = int(stats[i, _cv2.CC_STAT_AREA])
                w_ = int(stats[i, _cv2.CC_STAT_WIDTH])
                h_ = int(stats[i, _cv2.CC_STAT_HEIGHT])
                if not (120 <= a <= 1200) or w_ > 50 or h_ > 50:
                    continue
                cx, cy = cents[i]
                d = float(_np.hypot(cx - R, cy - R))
                if d > 74:
                    continue
                ang = (90 - (math.degrees(math.atan2(-(cy - R), cx - R)) + 360) % 360) % 360
                if best is None or a > best[2]:
                    best = (round(ang, 1), round(d, 1), a)
            return best
        except Exception:
            return None

    def _mm_flash(self, img, cur):
        """★ F292 / F383：小地图上读闪光标记 → [{"wx","wy","az","d_px","area","dist_m"}]。

        ★ F383（2026-12-23 老板口径）改写判据与语义：
          「距离小于 60m 就会在左上角小地图上显示，小地图上就是精确的真实标记位置，
            小地图上有真实的闪光标记，就必然同步登记到 UI 助手的地图上，
            这样就无需计算位置，复刻就可以了。」
        因此：
          ① 判据换成 F339 已实证的**紫色蝴蝶结**（H134~144/S80~90/V200~250、面积 10~18px²），
             旧的「蓝色光环 + 面积 60~1600」判据与真身错位，已废；
          ② 换算只用「玩家当帧世界坐标 + 小地像素 1.16 m/px」，这就是复刻，不再依赖 OCR
             距离数字，也不再靠屏幕偏角估算；不需要等 OCR 上线；
          ③ 一个都没读到时返回空列表（不再返回 None），调用方逐个登记。
        每读到一次仍把 ROI 存 PNG 到 `marks/mm_flash/<日期>/` 作为判据标定证据。
        """
        if img is None:
            return []
        try:
            import numpy as _np
            import cv2 as _cv2
            H, W = int(img.shape[0]), int(img.shape[1])
            if W < 200 or H < 200:
                return []
            mc = int(MM_CX * (W / 1600.0))
            mr = int(MM_CY * (H / 900.0))
            R = int(MM_R * min(W / 1600.0, H / 900.0))
            if R < 20:
                return []
            roi = img[mr - R:mr + R, mc - R:mc + R]
            if roi is None or roi.shape[0] < 2 * R - 1 or roi.shape[1] < 2 * R - 1:
                return []
            hsv = _cv2.cvtColor(roi, _cv2.COLOR_BGR2HSV)
            # ★ F385：主判据＝「闪光 UI 图标的缩小版」紫块（老板口径：小地图上就是同一个图标
            #   缩小版 + 发金色闪光，闪光/奇波/蛋/宝箱同一套，不分别建判据）
            mask = _cv2.inRange(hsv, _np.array(list(MM_SPARKLE_HSV_LO)),
                                _np.array(list(MM_SPARKLE_HSV_HI)))
            # ★ F385：金色闪光加分通道（不作必需条件，只抬置信度）
            gold = _cv2.inRange(hsv, _np.array(list(MM_SPARKLE_GOLD_HSV_LO)),
                                _np.array(list(MM_SPARKLE_GOLD_HSV_HI)))
            # 目标实测 45~85px²，绝不能用 3x3 close（会把小目标抹掉或与邻近紫点粘连）
            mask = _cv2.morphologyEx(mask, _cv2.MORPH_CLOSE, _np.ones((2, 2), _np.uint8))
            n, lab, stats, cents = _cv2.connectedComponentsWithStats(mask, 8)
            sc = (float(W) / 1600.0) ** 2          # 面积随帧宽平方缩放
            a_lo, a_hi = MM_SPARKLE_AREA[0] * sc, MM_SPARKLE_AREA[1] * sc
            found = []
            for i in range(1, n):
                a = int(stats[i, _cv2.CC_STAT_AREA])
                w_ = int(stats[i, _cv2.CC_STAT_WIDTH])
                h_ = int(stats[i, _cv2.CC_STAT_HEIGHT])
                if not (a_lo <= a <= a_hi) or w_ > 26 or h_ > 26:
                    continue
                if w_ < 2 or h_ < 2 or w_ > h_ * 3.0 or h_ > w_ * 3.0:
                    continue
                dx, dy = cents[i]
                d = float(_np.hypot(dx - R, dy - R))
                if d > R * 0.96 or d < MM_SPARKLE_MIN_GAP_PX:
                    continue
                # ★ F385：金色光晕判定（紫块外接框外扩 NEAR 像素内的金像素数）
                gx0 = max(0, int(stats[i, _cv2.CC_STAT_LEFT]) - 3)
                gy0 = max(0, int(stats[i, _cv2.CC_STAT_TOP]) - 3)
                gx1 = min(gold.shape[1], int(stats[i, _cv2.CC_STAT_LEFT] + w_) + 3)
                gy1 = min(gold.shape[0], int(stats[i, _cv2.CC_STAT_TOP] + h_) + 3)
                gn = int(gold[gy0:gy1, gx0:gx1].sum() // 255) if gx1 > gx0 and gy1 > gy0 else 0
                is_gold = 1 if gn >= 4 else 0
                ang = (90 - (math.degrees(math.atan2(-(dy - R), dx - R)) + 360) % 360) % 360
                found.append((round(ang, 1), round(d, 1), a, is_gold, w_, h_))
            if not found:
                return []
            # ★ F385：邻近候选合并。实测同一个标记的「紫色渐变 + 金色光晕」会裂成 2~3 个
            #   连通块（如 f6 出现 70.9°/38.3px 与 75.8°/43.1px 两簇，质心仅相距 5px），
            #   不合并会在小地图读到 1 个目标时重复登记。阈值 8px（帧 1600 宽）。
            _cand = []
            for _ang, _d, _a, _g, _bw, _bh in found:
                _cand.append([_ang, _d, _a, _g, _bw, _bh,
                              R + math.sin(math.radians(_ang)) * _d,
                              R - math.cos(math.radians(_ang)) * _d])
            _merged = []
            for _c in _cand:
                _hit = None
                for _m in _merged:
                    if math.hypot(_m[6] - _c[6], _m[7] - _c[7]) < 8.0:
                        _hit = _m
                        break
                if _hit is None:
                    _merged.append(_c)
                elif _c[2] > _hit[2]:          # 保留面积大的（形态更完整）
                    _merged[_merged.index(_hit)] = _c
            found = [(m[0], m[1], m[2], m[3], m[4], m[5]) for m in _merged]
            # 多个标记同时存在时：先金后近（会发金色的才是真闪光，其次近的马上就到）
            found.sort(key=lambda t: (-t[3], t[1]))
            # ★ F385：米刻度改用实测 0.692 m/px（旧 1.16 会把 23m 算成 38.5m，偏外 67%）
            m_per_px = MM_SPARKLE_M_PER_PX * (1600.0 / float(W))
            try:
                import embed_map as _em
                k = float(_em.M_PER_UNIT)
            except Exception:
                k = 0.30518
            out = []
            for ang, d_px, area, is_gold, bw, bh in found:
                dist_m = d_px * m_per_px
                # ★ 老板口径「复刻」：小地图像素刻度 × 玩家当帧世界坐标 = 精确真实位置，
                #   不再用 OCR 距离数字反推，也不用屏幕偏角估算。
                wx = float(cur.x) + math.sin(math.radians(ang)) * dist_m / k
                wy = float(cur.y) - math.cos(math.radians(ang)) * dist_m / k
                out.append({"wx": wx, "wy": wy, "az": ang, "d_px": d_px,
                            "area": area, "dist_m": round(dist_m, 1),
                            "gold": is_gold, "bw": bw, "bh": bh})
            if MM_FLASH_SAVE:
                try:
                    dd = os.path.join(MM_FLASH_DIR, time.strftime("%Y%m%d"))
                    os.makedirs(dd, exist_ok=True)
                    fn = "%s_%d_%d_n%d_d%.0f.png" % (
                        time.strftime("%H%M%S"), cur.x, cur.y, len(out),
                        out[0]["dist_m"])
                    # ★ F383 修正：原 `_cv2.imwrite` 在中文路径（J:\GAL\蓝色星原助手\...）
                    #   下会静默失败，导致 mm_flash 证据从来没落过盘；改 imencode+tofile。
                    _ok, _buf = _cv2.imencode(".png", roi)
                    if _ok:
                        _buf.tofile(os.path.join(dd, fn))
                except Exception:
                    pass
            return out
        except Exception:
            return None

    def _mm_flash_merge(self, cur):
        """★ F292 / F383：读小地图紫蝴蝶结 → 把 100m 内候选合并成实标；
        圈内一条候选都没有时，直接用读到的精确位置**新增**一条 v=1 实标。

        ★ F383（老板口径）：「小地图上有真实的闪光标记，就必然同步登记到 UI 助手的地图上」。
          旧版只在 `merge_live_candidates` 合并到已有候选时才落账，圈内没候选就什么都不写，
          等于小地图看到了真标记却不登记。现在补上无候选时的直落账分支。
        """
        try:
            if not MM_FLASH_AUTO[0]:
                return 0
        except Exception:
            return 0
        now = time.time()
        try:
            if now - float(getattr(self, "_mmf_t", 0.0) or 0.0) < MM_FLASH_EVERY:
                return 0
            self._mmf_t = now
        except Exception:
            pass
        try:
            img = sparkle_watch.grab(self.hwnd)
        except Exception:
            return 0
        hits = self._mm_flash(img, cur)
        if not hits:
            return 0
        # ★ F386（老板口径 2026-12-23）：小地图闪光 UI 会误报，登记前必须同时满足两道门禁。
        #   门禁②-a：小地图换算距离不得超过 65m（换算上限 53.7m，天然满足，仍留硬上界保护）。
        try:
            _hits2 = [ev for ev in hits if float(ev.get("dist_m") or 0.0) <= MM_FLASH_MAX_M]
            if len(_hits2) != len(hits):
                log("   🔵 小地图闪光被否（F386 门禁②）：换算距离 %.1fm > %.0fm"
                    % (float(hits[0].get("dist_m") or 0.0), MM_FLASH_MAX_M))
            hits = _hits2
        except Exception:
            pass
        if not hits:
            return 0
        #   门禁①：同帧大地图（3D 视口）也必须看到闪光 UI，否则小地图那块紫点判误报。
        d3 = []
        if MM_FLASH_NEED_3D:
            try:
                d3 = sparkle_watch.detect(img)
            except Exception:
                d3 = []
            if not d3:
                log("   🔵 小地图闪光被否（F386 门禁①）：同帧大地图未见闪光 UI，判小地图误报")
                return 0
        #   门禁②-b：大地图距离数字 OCR。老板 F387 口径（2026-12-23）：
        #   「在 1~65m 内，小地图位置可信」—— >65m 时小地图图标会卡在边角、位置会歪，
        #   所以读到 >65m 就**不落实标**（这条虚标本来就由同帧大地图链按 v=0/src=ui3d 落好了，
        #   位置=玩家坐标+az+conf_m，见 sparkle_watch），不是丢点；
        #   读不到/数值确认困难一律不否决，只靠门禁①兜底。
        #   F387：读数改用 read_distance_far（严/松双掩码取远）—— 只为判「是否超 65」，
        #   不追求精确；远距严掩码会把 81m 读成 51m（会歪标），取远即拦住。
        if MM_FLASH_OCR_GATE and d3:
            try:
                import digit_ocr as _do
                _ms = []
                _both = []
                if _do.tpl_ready():
                    for _d in d3[:2]:
                        _cx, _cy, _w, _h = int(_d[0]), int(_d[1]), int(_d[2]), int(_d[3])
                        _r = _do.read_distance_far(img, (_cx - _w // 2 - MM_FLASH_3D_PAD,
                                                         _cy - _h // 2,
                                                         _w + MM_FLASH_3D_PAD * 2, _h))
                        if _r.get("ok"):
                            _ms.append(int(_r["m"]))
                            _both.append(_r.get("both") or [int(_r["m"])])
                if _ms and min(_ms) > MM_FLASH_MAX_M:
                    log("   🔵 小地图闪光不落实标（F387 门禁②）：大地图 OCR 距离 %dm > %.0fm，"
                        "保持虚标（双掩码读数 %s）"
                        % (min(_ms), MM_FLASH_MAX_M, _both[:2]))
                    return 0
                if _ms:
                    log("   🔵 F387 门禁通过：大地图有闪光 UI + OCR 距离 %dm（1~%.0fm 可信，双掩码 %s）"
                        % (min(_ms), MM_FLASH_MAX_M, _both[:2]))
            except Exception:
                pass
        try:
            reg = ""
            try:
                reg = _live_region("")[0] or ""
            except Exception:
                reg = ""
            import embed_map as _em2
            total = 0
            for ev in hits:
                wx, wy = ev["wx"], ev["wy"]
                res = _em2.merge_live_candidates(wx, wy, reg, MM_FLASH_MERGE_M)
                if res.get("merged"):
                    total += int(res["merged"])
                    log("   🔵 小地图紫蝴蝶结（方位 %.0f° 距 %.0fm）→ %.0fm 内合并 %d 条为精确标 @ (%.0f, %.0f)"
                        % (ev["az"], ev["dist_m"], res.get("radius_m", MM_FLASH_MERGE_M),
                           res["merged"], wx, wy))
                    continue
                if res.get("cand"):
                    log("   🔵 小地图紫蝴蝶结（方位 %.0f° 距 %.0fm），周边 %.0fm 内 %d 条已是精确标，无需重复登记"
                        % (ev["az"], ev["dist_m"], MM_FLASH_MERGE_M, res["cand"]))
                    continue
                # 圈内无候选 → 小地图读到的就是精确真实位置，直接登记实标（v=1 / src=mm）
                try:
                    ok = _em2.live_append(wx, wy, region=reg, tag="mm", v=1, src="mm",
                                          conf_m=round(float(ev["dist_m"]) * 0.10 + 2.0, 1),
                                          obs_x=float(cur.x), obs_y=float(cur.y),
                                          az=float(ev["az"]))
                except Exception:
                    ok = False
                if ok:
                    total += 1
                    log("   🔵 小地图紫蝴蝶结（方位 %.0f° 距 %.0fm）圈内无候选 → 直接登记实标 @ (%.0f, %.0f)"
                        % (ev["az"], ev["dist_m"], wx, wy))
            return total
        except Exception:
            return 0

    def _egg_aim(self, e, Wp, prog=1.0):
        """转视角把蛋 UI 推到画面中线。比例用实测 0.26px/px：旧版按 24px/度的视角假设，
        与实际差一个量级，每步只转几像素，永远对不准。"""
        dx = e.cx - Wp * 0.5
        px = -(dx / EGG_UI_PX_PER_MOUSE)
        px = int(max(-600, min(600, px)) * prog)
        if abs(px) < 8:
            return 0
        mouse_move(px)
        return px

    def _egg_calib(self, e0, Wp):
        """标定 UI 运动语义：分步朝目标转，累计看 cx 是否真的平移。
        旧版只转 1 次 ~18px(≈4°) 就判"不动"，位移 5px 也在正常抖动/量化范围内，
        结果把能追的投影型误判成锚点型直接停手。现在固定步长多步转、用位移量判定。"""
        dx0 = abs(e0.cx - Wp * 0.5)
        if dx0 < 50:
            log("   [标定] UI 已靠近中线(|dx|%.0f)，跳过转向标定" % dx0)
            return True
        base = self._egg_aim(e0, Wp, prog=1.0)
        if base == 0:
            log("   [标定] 无需转向，跳过标定")
            return True
        sgn = 1 if base > 0 else -1
        step_px = 90 * sgn
        tot = 0
        cx_prev = e0.cx
        for k in range(1, 4):
            pr = panic()
            if pr:
                raise KeyboardInterrupt("急停：" + pr)
            mouse_move(step_px)
            tot += step_px
            time.sleep(0.34)
            e1 = self.egg_scan()
            if e1 is None:
                log("   [标定] 转%+dpx 后 UI 移出视野 → 判定投影型（UI 确实随视角移动）" % tot)
                return True
            if e1.kind != e0.kind or (e1.arrow is None) != (e0.arrow is None):
                log("   [标定] 转%+dpx 后目标形态变化（%s→%s），按投影型继续" % (tot, e0.kind, e1.kind))
                return True
            dx1 = abs(e1.cx - Wp * 0.5)
            shift = e1.cx - e0.cx
            if abs(shift) >= 25 or dx1 <= dx0 - 15:
                if dx1 <= dx0 - 15:
                    log("   [标定] 转%+dpx 后 |dx| %.0f→%.0f 下降 → 投影型，方向正确" % (tot, dx0, dx1))
                else:
                    log("   [标定] 转%+dpx 后 cx 移 %+dpx 但 |dx| %.0f→%.0f 上升 → 方向反了，符号取反"
                        % (tot, int(shift), dx0, dx1))
                    self.gain = -self.gain
                return True
            cx_prev = e1.cx
        log("   [标定] 连续转%+dpx 后 cx 仅移 %+dpx → 固定锚点型（不随视角移动）"
            % (tot, int(cx_prev - e0.cx)))
        return False

    def egg_go(self, e=None):
        """视觉闭环接近蛋。三条硬规则：
          ① 没对准就只转视角，绝不按 W（旧版每帧都 W，曾盲飞 20m、越追越远）；
          ② 只有壳的近处图标够大才算到达，唯一判据：shell 高度 >= EGG_NEAR_H 且横向偏差小；
          ③ UI 一丢失立刻原地转一圈找回，找不回就停手，不猜、不硬飞、不按 T。
        UI 运动语义先在第一步用 _egg_calib 现场标定，标不出来就停手，不赌方向。
        """
        if e is None:
            e = self.egg_scan()
        if e is None:
            e = self.egg_search(turns=8)
        if e is None:
            log("   视野内没有蛋 UI，放弃本次追蛋")
            return False
        far = (e.kind == "pin")
        limit = EGG_FAR_MAX_SEC if far else EGG_MAX_SEC
        log("   锁定%s，开始接近（%s）" % (e.desc(), "远距·跟UI" if far else "近距离飞"))
        t0 = time.time()
        n = 0
        relook = 0
        w_used = 0.0
        calib_done = False
        close_ok = 0
        last_mm = None
        try:
            while time.time() - t0 < limit:
                pr = panic()
                if pr:
                    raise KeyboardInterrupt("急停：" + pr)
                check_mark()
                try:
                    img = minimap_bound.grab_client(self.hwnd)
                except Exception:
                    img = None
                cur = egg_hunt.find(img) if img is not None else None
                Wp = img.shape[1] if img is not None else 1600
                if cur is None:
                    if relook >= 2:
                        log("   蛋 UI 反复丢失（已转圈找回 %d 次）→ 停手，不判定到达、不按 T" % relook)
                        return False
                    relook += 1
                    log("   蛋 UI 不见了 → 原地转一圈找回（%d/2）" % relook)
                    cur = self.egg_search(turns=8)
                    if cur is None:
                        log("   转一圈仍找不到蛋 UI → 停手，不判定到达、不按 T")
                        return False
                    log("   重新锁定 %s" % cur.desc())
                e = cur
                n += 1
                dx = e.cx - Wp * 0.5
                ar = (" 绿箭头%.0f°/尖%.0f°" % (e.arrow["ang"], e.arrow["tip"])) if e.arrow else ""
                # ---- 前台校验：按键必须打进游戏窗口，否则 W 根本不动 ----
                if n % EGG_FOCUS_CHECK == 1:
                    self.hwnd = find_hwnd() or self.hwnd
                    if u32.GetForegroundWindow() != self.hwnd:
                        log("   游戏窗口不在前台（按键会被别的窗口吃掉）→ 重新切前台")
                        if not activate(self.hwnd, 1.5):
                            log("   切不到前台 → 停手，不按 W、不按 T")
                            return False
                # ---- 到达判据 A：小地图蛋标记已贴到圆心 ----
                mm = self._mm_egg(img)
                if mm is None:
                    mm = last_mm          # 偶发漏检时沿用上一帧，避免距离校验断档
                else:
                    last_mm = mm
                if mm:
                    mm_txt = " 小地图%.1fpx≈%.0fm(北%.0f°)" % (
                        mm[1], mm[1] * MM_EGG_M_PER_PX, mm[0])
                    if mm[1] <= MM_EGG_ARRIVE_PX:
                        log("   小地图蛋标记已贴圆心(%.1fpx≈%.1fm) → 判定到跟前"
                            % (mm[1], mm[1] * MM_EGG_M_PER_PX))
                        return True
                    if e.kind == "shell" and mm[1] <= MM_EGG_NEAR_PX:
                        log("   小地图 %.1fpx≈%.1fm + 近处蛋壳图标，已到跟前"
                            % (mm[1], mm[1] * MM_EGG_M_PER_PX))
                        return True
                else:
                    mm_txt = " 小地图未识别到蛋标记"
                # ---- 到达判据 B：近处蛋壳图标够大 ----
                if e.kind == "shell":
                    dist_m = EGG_PX_M / max(1.0, float(e.h))
                    if e.h >= EGG_NEAR_H and abs(dx) <= 140:
                        log("   已到跟前（蛋壳图标高 %dpx ≈ %.1fm，横向偏 %+dpx）"
                            % (e.h, dist_m, int(dx)))
                        return True
                else:
                    dist_m = 0.0
                # ---- UI 运动语义实测已确认：世界投影型（转视角会平移），不再现场乱转标定 ----
                if not calib_done:
                    calib_done = True
                    log("   UI 语义=世界投影型（实测 +300px 鼠标 → 图标 x+69px），按画面中线对齐")
                    continue
                # ---- 没对准：只转视角，不前进 ----
                if abs(dx) > EGG_UI_CENTER_TOL:
                    px = self._egg_aim(e, Wp)
                    log("   对准 #%d (%d,%d) 偏%+dpx%s%s → 转 %+dpx（不前进）"
                        % (n, e.cx, e.cy, int(dx), ar, mm_txt, px))
                    time.sleep(0.12)
                    continue
                # ---- 已对准：小步推进 ----
                if far:
                    step = EGG_FAR_BURST
                else:
                    step = max(0.05, min(0.28, dist_m / max(self.speed(), 1.0) * 0.30))
                if w_used + step > EGG_W_BUDGET:
                    log("   累计前进已达 %.1fs 上限仍未贴近 → 停手，避免继续飞远" % EGG_W_BUDGET)
                    return False
                log("   推进 #%d 偏%+dpx 推 %.2fs（累计 %.1fs）%s"
                    % (n, int(dx), step, w_used + step, mm_txt))
                key_down(VK["W"])
                time.sleep(step)
                key_up(VK["W"])
                w_used += step
                time.sleep(0.20)
                # ---- 距离反馈：推完看小地图距离是否真的在变小 ----
                img2 = None
                try:
                    img2 = minimap_bound.grab_client(self.hwnd)
                except Exception:
                    pass
                mm2 = self._mm_egg(img2)
                if mm and mm2:
                    if mm2[1] <= mm[1] - 1.0:
                        close_ok = 0
                    else:
                        close_ok += 1
                        log("     距离没变小（%.1f→%.1fpx）%d/3%s"
                            % (mm[1], mm2[1], close_ok, ar))
                        if close_ok >= 3:
                            log("   连续 3 脚推完距离不降 → W 无效或方向反了，停手（不按 T）")
                            return False
            log("   追蛋超时（%.0fs，%d 步）→ 不判定到达" % (limit, n))
            return False
        finally:
            release_all()

    def egg_pick(self, why="自动捡蛋"):
        """到蛋前后：T 下落 → F 捡起 → 打标记 → T 重新起跳升空。
        返回 True=已捡到（或标记已消失），False=标记仍在（说明还没到位）。"""
        log("   T 下落")
        self._hold(VK["T"], EGG_DESCEND_HOLD)
        time.sleep(1.60)
        for i in range(EGG_PICK_TIMES):
            log("   F 捡取 %d/%d" % (i + 1, EGG_PICK_TIMES))
            self._hold(VK["F"], 0.12)
            time.sleep(0.55)
        # 捡取校验：标记还在就再补几脚 F（界面提示可能延迟消失）
        picked = True
        for k in range(3):
            rest = self.egg_scan()
            if rest is None:
                log("   蛋标记已消失，判定捡取成功")
                break
            picked = False
            log("   蛋标记仍在（%s 高%dpx），补按 F %d/3" % (rest.kind, rest.h, k + 1))
            self._hold(VK["F"], 0.12)
            time.sleep(0.70)
        if picked:
            rec = mark_now(why="发现精灵蛋(已捡)", kind="egg", force=True)
            if rec:
                log("   已打蛋标记：kind=egg x=%s y=%s 截图=%s"
                    % (rec.get("x"), rec.get("y"), rec.get("shot")))
            self.egg_count += 1
        else:
            log("   这一轮没捡到（标记仍在），稍后重新接近")
        log("   T 重新上坐骑并升空")
        self._hold(VK["T"], EGG_DESCEND_HOLD)
        time.sleep(1.20)
        self.press_lift(rounds=2)
        self.egg_cool = time.time() + EGG_COOLDOWN
        return picked

    def egg_fetch(self, why="自动捡蛋"):
        """接近 + 捡取。只做一轮：没接近就不按 T/F，避免在几十米外反复空捡、越捡越远。"""
        if not self.egg_go():
            log("   没能确认到蛋跟前（UI 未在画面下半消失），本轮不按 T 下落、不按 F 捡取")
            return False
        return self.egg_pick(why=why)


    def advance(self, meters, target_xy=None, deg=None, low=None, ignore_bound=False):
        if low is None:
            low = (SWEEP_MODE != "high")    # v11：没显式指定就跟随扫描模式，高空模式全程高飞
        self._low_mode = bool(low)          # False=转场高飞  True=低空扫图（精灵可见）
        self.s_run_reset(meters)            # F158：每段重置 S 跑法相位（换道后 S 要重算）
        # ★ F160：长直线航段起手按一次 Shift 加速（老板 2026-12-09「shift 是加速，5s CD」）
        try:
            self.sprint_try(meters)
        except Exception as _e:
            log("   ⇧ 加速判定异常（不影响推进）：%s" % _e)
        start = read_pos()
        if start is None:
            # ★ v25（2026-12-07 老板口径）：AP 失锁不是停飞的理由。
            #   旧逻辑在这里直接 return 0m 结束本段——现场表现就是"不能动、也不升空"。
            #   现在：先升空，再按预估时长盲飞推进；途中一旦恢复坐标立刻接回正常判界。
            log("   ⚠ 起飞前无 AP 坐标（失锁/暂盲）→ 不空转，先升空盲飞，途中等定位恢复")
            if TAKEOFF_LIFT:
                try:
                    self.takeoff("盲飞起手", soft=True)
                except KeyboardInterrupt:
                    raise
                except Exception as _e:
                    log("   （升空异常，仍继续盲飞：%s）" % _e)
            _bd = time.time() + meters / max(self.speed() * 0.55, 0.1) + 8
            _bt = time.time()
            _bf = False
            try:
                key_down(VK["W"])
                _bf = True
                while time.time() < _bd:
                    p = panic()
                    if p:
                        raise KeyboardInterrupt("急停：" + p)
                    time.sleep(0.30)
                    cur = read_pos(timeout=1.0)
                    if cur is not None:
                        key_up(VK["W"])
                        _bf = False
                        log("   ✔ 盲飞 %.1fs 后定位恢复 @ (%.0f, %.0f)，接回正常推进"
                            % (time.time() - _bt, cur.x, cur.y))
                        start = cur
                        break
                if start is None:
                    key_up(VK["W"])
                    _bf = False
                    _est = max(meters * 0.6, 0.0)
                    log("   ⇢ 盲飞推进结束（%.1fs，估算位移 %.0fm，AP 仍未定位）"
                        % (time.time() - _bt, _est))
                    return True, _est, "盲飞推进(AP失锁)"
            except KeyboardInterrupt:
                if _bf:
                    key_up(VK["W"])
                raise
            except Exception as _e:
                if _bf:
                    key_up(VK["W"])
                log("   ⚠ 盲飞异常：%s" % _e)
                return False, 0.0, "盲飞异常"
        # v21：速度未知/过期先测一次（贴边自动跳过）。测完重读起点，
        #   免得把测速那一步的位移算进本航段，把 gone 记多。
        if getattr(self, "_v_ms", None) is None or \
                time.time() - getattr(self, "_v_t", 0.0) >= SPEED_CAL_TTL:
            if self.cal_speed():
                start = read_pos() or start
        # v21：超时预算按实测速度算，慢坐骑不会一开始就被判超时，快坐骑也不会空等
        deadline = time.time() + meters / (self.speed() * 0.55) + 12
        ref = target_xy if target_xy else self._axis_target(start, meters)
        self._block_n = 0                       # 每次推进重置低空受阻计数
        self._vis_hits = 0                      # 每次推进重置视觉撞障计数
        self._ig_hard = 0                       # 脱困航段里"已经贴边但仍放行继续飞"的次数
        self._ig_hard_mb = 0                    # v18：同上，但计 MAP 红线判据的放行次数
        # v22：起飞前先原地升高（低空/高空都做），把地面障碍物甩到身下再平飞。
        #   老板口径：以前"原地升高再起飞"所以不卡；v21 低空模式漏了这一步。
        # ★ v24（2026-12-07 老板口径"不会升空"）：抬升必须排在"方向被记过"短路之前。
        #   旧顺序是先判 bound_blocked 直接 return 0m —— 连 takeoff 都没执行，
        #   现场表现就是"完全不动、也不升空"。现在先升空，再决定航向。
        if TAKEOFF_LIFT:
            if self.takeoff("航段起手", soft=True):
                start = read_pos() or start
        # v13：这个方向刚撞过边界（且还在附近）→ 别再往那边硬飞，先换向
        # 2026-12-06：脱困自救时不能走这条短路——绕行本来就是"被记过的方向也要试一下"，
        #   短路会让 advance 直接返回 0m，上层只看到"自救无效"，人停在边界不动。
        # ★ v24：也不再 return 0m（那等于本段作废、原地不动），改为偏转航向后照常飞。
        if deg is not None and not ignore_bound and self.bound_blocked(start, deg):
            _alt = (float(deg) + BOUND_BLOCK_ALT_DEG) % 360.0
            log("   ↺ 方向 %.0f° 已被记录为「飞不出去」→ 偏转 %.0f°（%s）继续飞，不空转"
                % (float(deg), BOUND_BLOCK_ALT_DEG, "%.0f°" % _alt))
            try:
                self.turn_to(_alt)
            except KeyboardInterrupt:
                raise
            except Exception as _e:
                log("   （偏转异常，仍按原方向尝试：%s）" % _e)
            deg = _alt
            self._fly_deg = _alt
        # ★ v26（2026-12-07 15:18 实测）：进主循环前先把航向转正。
        #   实测两次都撞到这件事：调用方给了 deg 却没先转，角色保持旧航向一路推出去，
        #   距离按位移算照样"到位"，方向却差 145°~225°。
        #   靠回规划线 / 传送兜底后重挂线 / 脱困续飞 都走这条路径，所以放在 advance 里兜底。
        if deg is not None and not ignore_bound and TURN_PRE_ALIGN_DEG > 0:
            try:
                _h0 = self.h_true(min_m=4.0)
            except KeyboardInterrupt:
                raise
            except Exception:
                _h0 = None
            if _h0 is not None and abs(wrap(float(deg), _h0)) > TURN_PRE_ALIGN_DEG:
                log("   ↻ 起步航向 %.0f° 与目标 %.0f° 相差 %.0f° → 先转正再推"
                    % (_h0, float(deg), abs(wrap(float(deg), _h0))))
                try:
                    _ok, _h1 = self.turn_to(float(deg), rounds=4)
                    log("   ↻ 转正%s（实测航向 %s）"
                        % ("到位" if _ok else "未到位",
                           "未知" if _h1 is None else "%.0f°" % _h1))
                except KeyboardInterrupt:
                    raise
                except Exception as _e:
                    log("   （转正异常，按当前航向尝试推进：%s）" % _e)
        # v22：把实测速度注入视觉判据，让静止/遮挡门限跟随坐骑速度
        try:
            collide_learn.set_speed(self.speed())
        except Exception:
            pass
        # v9：转场巡航先主动爬升一段，把高度拉开地面再平飞（贴地飞才容易被岩石/山崖卡死）
        # F200（2026-12-09 老板）：勾了 S 跑法就不再额外爬升——转场段的纵向已全程交给 s_run_tick，
        #   这里再补一脚 SPACE 就是两套状态机同拍相抵（F171 的老问题在新口径下的翻版）。
        if (not S_RUN_ENABLE) and (not getattr(self, "_low_mode", True)) and CRUISE_LIFT > 0 \
                and time.time() >= getattr(self, "_cruise_next", 0.0):
            self._cruise_next = time.time() + CRUISE_LIFT_COOL
            try:
                self.pitch(-PITCH_PX)
                self._hold(VK["SPACE"], CRUISE_LIFT)
                self._lift_debt_add(CRUISE_LIFT)
                log("   ⤒ 转场前爬升 %.1fs（离地跨障碍，避免贴地被卡）" % CRUISE_LIFT)
            except Exception:
                pass
        # F206（2026-12-09 老板，第三次提）：段起手这一次切人删除。
        #   老写法在这里 refresh_ui(keep_w=True) 是在 key_down(W) **之前**跑 —— 此时 W 根本没按下，
        #   keep_w 保了个寂寞，等于原地站着切 2~5s，老板看到的就是"飞行前按上一轮、停几秒"。
        #   现在整段推进中（W 已按住、真在飞）由下面的"飞行中定期"负责，这里只把节拍顺延。
        if UI_REFRESH and time.time() >= _ui_next[0]:
            _ui_next[0] = time.time() + 1.5
            log("   ⟳ 切人刷新顺延到飞行中（段起手不站着切人）")
        try:
            key_down(VK["W"])
            last, last_t = start, time.time()
            ck_pt, ck_t = start, time.time()
            bchk_t = time.time()
            echk_t = time.time()
            stuck_n = 0
            slow_n = 0
            lose_n = 0
            gone = 0.0
            warn_n = 0                       # v23：本段内已空中改道次数（WARN 不停飞用）
            warn_t = 0.0                     # v23：上次空中改道时间
            while time.time() < deadline:
                p = panic()
                if p:
                    raise KeyboardInterrupt("急停：" + p)
                check_mark()
                # 视觉碰撞通道：本段等待时间交给视觉泵高频抓帧喂判据（pump 内部即 sleep 的替代），
                # 坐标照旧 0.30s 低频率读，两者互不牵连。判据未就绪时退化为原来的纯 sleep。
                _vev = []
                if _VIS_PUMP:
                    set_vis_pos(last.x, last.y)
                    try:
                        _vev = collide_learn.pump(
                            0.30, pos=(last.x, last.y),
                            grab_fn=lambda: _vis_frame(self.hwnd),
                            moving=True,
                            heading=float(getattr(last, "h", 0.0) or 0.0),
                            score=float(getattr(last, "score", 1.0) or 1.0),
                            fix=True)
                    except Exception as _e:
                        log("   [视觉] 泵异常（本段跳过）：%s" % _e)
                        _vev = []
                        time.sleep(0.05)
                else:
                    time.sleep(0.30)
                cur = read_pos(timeout=1.2)
                # ★ F216（老板 2026-12-10 真机）：F210 降权要的"实测速度"原来只有 F211 姿态看门狗
                #   顺手写 _last_spd（受 POSE_WATCH_EVERY 节流、首拍恒 0、还要 pose 链路通），
                #   真机上几乎永远是 0 → bound_visual_veto 的 >= 8 m/s 判据永远不成立 →
                #   红线降权在真机一次都没生效过（061930 日志贴边 43m 仍收手即证）。
                #   这里在推进主循环每拍独立量真实位移速度，存 (时间戳, m/s) 供降权判据取用。
                # ★F284（老板 2026-12-14）：「完成 BOSS 避战、脱战相关优先级判定」。
                #   补齐 F168/F170（事前绕行抬升）与 F264（滞留脱困）之间缺的那一段：
                #     ① P0 顶部 BOSS 血条 → 已经在战斗里，飞不动也绕不开 → 直接传送逃离；
                #     ② P1「已进入 XX 的领地」白字警告 → 还没开打，先原地抬升脱离，
                #        持续 BOSS_WARN_LIFT_SEC（默认 8s）仍未脱离才升级成传送。
                #   判据与执行都在 boss_escape.py，本处只负责"接进主循环 + 让出航段"。
                #   ★只判不看键盘：真按下按键全部走 pilot 既有门禁（focus/tp_escape/press_lift）。
                if boss_escape is not None:
                    try:
                        _bx = boss_escape.tick(self, cur, grab=lambda: _vis_frame(self.hwnd))
                        if _bx == "escape":
                            return True, gone, "BOSS 战斗/领地脱战传送"
                    except KeyboardInterrupt:
                        raise
                    except Exception as _e:
                        log("   ⚠ F284 脱战判定异常（本拍跳过）：%s" % _e)
                if cur is not None:
                    _snow = time.time()
                    _spv = getattr(self, "_spd_seen", None)
                    if _spv is not None:
                        _sdt = _snow - _spv[0]
                        if 0.2 <= _sdt <= 3.5:
                            self._spd_now = (_snow,
                                             math.hypot(float(cur.x) - _spv[1],
                                                        float(cur.y) - _spv[2]) / _sdt)
                    self._spd_seen = (_snow, float(cur.x), float(cur.y))
                    # ★F262（2026-12-13 老板「进到 BOSS 区为什么没判定」）：
                    #   段起只判一次是历史缺陷，进圈多发生在段中。这里每拍（0.5s 节流）实测判定，
                    #   进圈/出圈都记账，进圈按冷却抬升一次并立刻恢复 W。不改航向、不动死区逻辑。
                    try:
                        boss_watch_inflight(self, cur)
                        self._debt_tick()          # F263：抬升欠账自然衰减（每拍一次）
                    except KeyboardInterrupt:
                        raise
                    except Exception as _e:
                        log("   ⚠ 圈内实时判定异常（本拍跳过）：%s" % _e)
                    # ★F264（老板 2026-12-13）：区域滞留 → 传送脱离。
                    #   老板原话：「能增加一个在一定时间在某个区域缓慢运动，就传送脱离的逻辑吗」。
                    #   真机 08:00~08:04 就是"在动但只在一小块地方磨"，stall_guard 因判出不在
                    #   红线边界而放行，最后一动不动磨到急停。这条补上"缓慢打转也要撤"。
                    try:
                        if self.area_lag_guard(cur):
                            return True, gone, "区域滞留传送脱困"
                    except KeyboardInterrupt:
                        raise
                    except Exception as _e:
                        log("   ⚠ 区域滞留判定异常（本拍跳过）：%s" % _e)
                # 视觉判据报撞障：立刻收 W。它不依赖 AP 位移塌缩，比坐标法早一个周期发现，
                # 但只在这里"动手"，判据本身不碰键盘（判据与执行分离）。
                if _vev:
                    key_up(VK["W"])
                    self._stuck_t = time.time()
                    self._vis_hits = getattr(self, "_vis_hits", 0) + 1
                    _VS["hit"] += 1
                    _vx, _vy = (cur.x, cur.y) if cur is not None else (last.x, last.y)
                    log("   🧱 视觉判据撞障 @ (%.0f, %.0f)（本推进第%d次，提示 %s）"
                        % (_vx, _vy, self._vis_hits, collide_learn.visual_hint()))
                    if self._vis_hits <= VIS_LIFT_MAX:
                        # 便宜的试法：抬升 + 边升边进，先不打断航段
                        try:
                            self.press_lift(rounds=BLOCK_LIFT_ROUNDS)
                            self._lift_push(sec=1.4)
                        except Exception:
                            pass
                        slow_n = 0
                        last, last_t = (cur if cur is not None else last), time.time()
                        key_down(VK["W"])
                        continue
                    # v22（老板口径）：抬升无效就不再磨地形，直接传送 → 落地原地升高 → 再飞。
                    #   旧链路是"地形脱困 8 方向十几秒 + 常规自救 7 步"，人一直贴在障碍上磨。
                    if self._vis_hits >= BLOCK_TP_N and TP_ESCAPE:
                        log("   🚪 本推进第%d次撞障且抬升无效 → 传送脱困（不再磨地形）" % self._vis_hits)
                        if self.tp_escape("障碍反复卡住"):
                            self.after_tp_lift("视觉撞障")
                            return True, gone, "传送脱困(撞障)"
                        log("   ✖ 传送不可用，退回地形脱困 + 常规自救")
                    # 传送失败（或次数未到）：交给地形脱困 + 常规自救（复用坐标法那条链路）
                    tok, tname = self.terrain_escape(tag="视觉撞障")
                    if tok:
                        log("   ✔ 地形脱困成功（%s），继续推进" % tname)
                    else:
                        ok, esc_name, esc_d = self.escape(tag="视觉撞障")
                        log("   %s 常规自救（%s，位移 %.0fm）"
                            % ("✔" if ok else "✖", esc_name, esc_d))
                    self._vis_hits = 0
                    slow_n = 0
                    last, last_t = (cur if cur is not None else last), time.time()
                    key_down(VK["W"])
                    continue
                if cur is None:
                    # ★ F340（2026-12-19 老板）：大地图开着 → 定位是主动暂停，不是失锁。
                    #   老板原话：「大地图开着 → 定位暂停，脚本不按 M、不 Esc、不扰动、
                    #   不脱困、不传送，只空转等」。
                    #   所以这里必须在 lose_n 之前返回：不计失锁、不每 4 次 to_world
                    #   收敛（那就是按 Esc 关图）、不到 LOSE_TRIGGER 去地形脱困 / 传送。
                    #   只把按住的 W 松开（防止关图后角色突然冲出去），空转等老板关图。
                    _bwhy = _bigmap_pause()
                    if _bwhy:
                        try:
                            key_up(VK["W"])
                        except Exception:
                            pass
                        time.sleep(0.5)
                        last_t = time.time()
                        continue
                    lose_n += 1
                    # v26（2026-12-07）：失锁先"认画面"，别急着当洞内。
                    #   实测：大地图/菜单/面板残留在前台时小地图天然不可见，AP 必然读不到坐标，
                    #   旧逻辑直接进地形脱困 → 爬山 → 传送兜底，人就被甩到几公里外，整轮扫描报废。
                    #   这里每 4 次失锁先做一次界面收敛；收敛成功就重新定位，不进脱困。
                    if lose_n % 4 == 0:
                        # 2026-12-07 16:10：aa_ui 只在部分函数里局部 import，这里漏了 →
                        #   实机日志刷 "失锁收敛异常：name 'aa_ui' is not defined"，
                        #   界面残留（大地图卡开）就一直收不回来，最后只能整轮停扫。
                        #   改成调用前局部导入，导入失败按无此能力降级，不影响主循环。
                        try:
                            import aa_ui as _aa
                        except Exception as _e:
                            _aa = None
                            log("   ↺ 失锁收敛不可用（aa_ui 导入失败：%s）" % _e)
                        try:
                            _ok, _sc = (False, None)
                            if _aa is not None:
                                _r = _aa.to_world(tag="失锁收敛", tries=2, log=None)
                                _ok, _sc = _r[0], (_r[1] if len(_r) > 1 else None)
                            if _ok:
                                log("   ↺ 失锁中检测到界面残留（%s）→ 已收敛回世界" % _sc)
                                lose_n = 0
                                key_down(VK["W"])
                                continue
                        except Exception as _e:
                            log("   ↺ 失锁收敛异常：%s" % _e)
                    if lose_n >= LOSE_TRIGGER:
                        lose_n = 0
                        key_up(VK["W"])
                        log("   ⚠ 连续 %d 次定位丢失（疑似洞内/无特征地形），地形脱困" % LOSE_TRIGGER)
                        refresh_ui("定位丢失", force=True)   # 先排除"UI 没刷新导致的假丢失"
                        tok, tname = self.terrain_escape(tag="定位丢失")
                        log("   地形脱困%s（%s）" % ("成功" if tok else "未成功", tname))
                        if tok:
                            self.tp_n = 0
                        else:
                            self.tp_n = getattr(self, "tp_n", 0) + 1
                            if self.tp_n >= TP_RETRY and self.tp_escape("定位反复丢失"):
                                self.tp_n = 0
                                self.after_tp_lift("定位反复丢失")   # v22：落地升高再飞
                                return True, gone, "传送脱困"
                        last_t = time.time()
                        slow_n = 0
                    key_down(VK["W"])
                    continue
                lose_n = 0
                gone = start.dist(cur)
                _LP[0] = (cur.x, cur.y, getattr(cur, "h", 0.0))
                # 窗口守护：游戏 UI 关了 / 长时间被挡在后面 → 立刻停，不再盲飞
                if self.guard:
                    self.guard.check(log)
                # v13：飞行途中定期切人刷新（keep_w=True：W 保持按住，1/2/3 与 W 互不冲突）
                if UI_REFRESH and time.time() >= _ui_next[0]:
                    # F325-A①：切人刷新 UI 是典型"主动停顿"——期间游戏不怎么前进。
                    #   实测耗时刻进 _idle_used（从速度分母里扣掉）并给一小段保护窗口，
                    #   否则刷完 UI 紧接着的一拍就会因为 spd 假性偏低而误判贴地、错误抬升。
                    _ui_t0 = time.time()
                    refresh_ui("飞行中定期", keep_w=True, guard=self.ui_guard)
                    self._mark_idle(time.time() - _ui_t0, IDLE_GUARD_PAD)
                # 扫图记录：边走边落盘所在网格（飞过的地方面积会累积）
                if self.rec:
                    self.rec.mark(cur.x, cur.y)
                # F158：飞行中姿态守卫（走路/陆地坐骑/贴地 → 连续空格×3 恢复飞行）
                # ★ F273：返回 "lost" = 连续召唤不出飞行坐骑（贴地 0m/s）→ 传送脱困，传不了就中止。
                if self.flying_pose_guard(cur) == "lost":
                    if TP_ESCAPE and self.tp_escape("坐骑召唤不出（姿态失锁）"):
                        self.after_tp_lift("姿态失锁")
                        return True, gone, "传送脱困(姿态失锁)"
                    log("   ✖ 传送也不可用 → 召唤不出飞行坐骑无法自愈，停止本轮"
                        "（不再 0 m/s 贴地硬飞打转）")
                    return False, gone, "姿态失锁：召唤不出飞行坐骑"
                # F158：S 跑法（段内横移 + 相对高度保持 + 视角水平校正）
                _sr_t0 = time.time()
                self.s_run_tick(cur, gone)
                # F325-A①：s_run_tick 里读帧判位置、按升降/横移键，全是"主动停顿"，
                #   实测耗时记进 _idle_used，让下一拍的速度分母把这部分扣掉。
                self._mark_idle(time.time() - _sr_t0, 0.0)
                # F325-B：抬升欠账慢降代偿（合法逃脱/卡死抬升后，5~8s 窗口内一小步一小步 CTRL 还回去）
                if SLOW_DESC_ON:
                    try:
                        self.slow_descend_tick(cur)
                    except Exception as _e:
                        _dlog("slowd_exc", "   （慢降代偿异常：%s）" % _e, gap=10.0)
                if SPARKLE_WATCH and sparkle_watch is not None:
                    it = sparkle_watch.tick((cur.x, cur.y, getattr(cur, "h", 0.0)))
                    if it:
                        self._sparkle_t = time.time()   # 控高闭环依据：命中＝当前高度精灵可见
                        self._near_blind = 0            # 见到精灵，盲降计数归零
                        log("   ✨ 闪光标识已记录 @ (%.0f, %.0f)（累计 %d 处）"
                            % (it["x"], it["y"], sparkle_watch.count()))
                        # ★ F292：3D 发现之后立刻读一眼小地图；读到闪光标记就把 100m 内
                        #   候选全部合并成一个精确标（老板口径：圈内全并，几个都并）。
                        try:
                            self._mm_flash_merge(cur)
                        except Exception:
                            pass
                # 周期大地图留档（按 M 截一张，标出当前位置）
                if MAP_SHOT_EVERY > 0 and sparkle_watch is not None \
                        and time.time() - getattr(self, "map_t", 0) >= MAP_SHOT_EVERY:
                    self.map_t = time.time()
                    key_up(VK["W"])
                    mp = sparkle_watch.map_shot({"x": cur.x, "y": cur.y, "heading": cur.h},
                                                resume_w=True)
                    if mp:
                        log("   🗺 大地图已截图 @ (%.0f, %.0f)" % (cur.x, cur.y))
                if gone >= meters - ARRIVE_EPS:
                    return True, gone, "到位"
                # 精灵蛋守卫：飞行途中周期性看一眼，发现就停下交给上层去捡
                if EGG_ENABLE and egg_hunt and time.time() - echk_t >= EGG_CHECK \
                        and time.time() >= self.egg_cool:
                    echk_t = time.time()
                    eg = self.egg_scan()
                    if eg:
                        key_up(VK["W"])
                        release_all()
                        log("   ⭕ 途中发现%s，暂停推进去捡蛋" % eg.desc())
                        return True, gone, "精灵蛋(%s)" % eg.desc()
                # 地图边界守卫：贴边立即收手，不硬顶边界（无用飞行的根源）
                # v13：红线优先。红线是游戏自带的真实边界，区域 outline 只做辅助，
                #       且否决次数封顶——过去连续 30+ 次红线命中被当误检忽略，直接顶到边界飞。
                if time.time() - bchk_t >= BOUND_CHECK:
                    bchk_t = time.time()
                    # v15：红线自足。小地图红线就是游戏真实边界，不再用 outline 否决它，
                    # 也不需要 AP 坐标/大地图；outline 只在"线看不见"时做兜底。
                    # 老板口径：不要贴边扫满，距边界 100m+ 就该绕开——所以 WARN 就收手。
                    _st, _dm, _why = self.mm_state()
                    if _st != "HARD":
                        self._par_hard_n = 0        # v23：离开 HARD 后重置沿切线放行计数
                    # ★★ v18（2026-12-06 老板口径）：MAP 红线是一版比小地图更好判定边界的图，
                    #   已经作为一级判据接入这里。
                    #   为什么 MAP 优：手绘外环 → 1024 距离场，任意位置任意时刻都给连续距离
                    #   （0~1000m）；小地图只有 ~53m 视距、还会被菜单/加载帧骗出假红线。
                    #   分工：MAP 负责"提前绕行"（远处就改道），小地图负责"贴身确认"。
                    #   冲突处理：MAP 说还远(> MAP_FALSE_MM_M) 而小地图喊近界 → 判小地图假报，不掐航线。
                    _mst, _md, _mwhy, _msafe = self.mb_state(cur)
                    _mv, _mvy = "UNSEEN", None
                    if MAP_ENABLE and _mst != "UNSEEN":
                        try:
                            _mv, _mvy = self.bound_decide(cur, deg)
                        except Exception as _e:
                            _mv, _mvy = "UNSEEN", "MAP判据异常:%s" % _e
                    if _mv != "HARD_STOP":
                        self._mb_away_n = 0
                    if _mv == "HARD_STOP":
                        # ★ v24（2026-12-07 老板口径）：HARD 也只是"该离界了"，不是"该站住"。
                        #   旧逻辑到次数上限就 key_up + 结束本段，上层重算目标若还在界边 →
                        #   又 HARD → 又停，现场就是"在红线附近完全不能动、也不升空"。
                        #   现在永不收手、永不结束本段：只把航向切到离界切线，W 不松继续飞。
                        if ignore_bound and self._ig_hard_mb < 2:
                            self._ig_hard_mb += 1
                            log("   ⚠ MAP红线贴界但本次是脱困航段 → 继续飞（放行 %d/2，%s）"
                                % (self._ig_hard_mb, _mvy or "MAP红线"))
                        else:
                            _away = False
                            try:
                                if _msafe is not None and deg is not None:
                                    _ang = abs(wrap(float(deg), float(_msafe)))
                                    _away = (_ang <= MAP_APPROACH_DEG) or \
                                        (WARN_KEEP_FLY and abs(_ang - 90.0) <= 25.0)
                            except Exception:
                                _away = False
                            # ★ F298（2026-12-16 老板 A 方案）：贴界先反向直退，退够再切线绕行。
                            #   _bbk = 直退中应保持的航向；_bbm=="done" = 刚退够，本拍必须走切线。
                            _bbk, _bbm = None, ""
                            try:
                                _bbk, _bbm = self.bound_back_hold(_md)
                                if _bbk is None and _bbm != "done" and not _away:
                                    _bbk, _bbw = self.bound_back_start(_msafe, _md)
                                    if _bbk is not None:
                                        _bbm = "hold"
                                        log("   ↩ MAP红线贴界（%s）→ 先反向直退 %.0f°%s"
                                            % (_mvy or "MAP红线", _bbk, _bbw))
                            except KeyboardInterrupt:
                                raise
                            except Exception as _e:
                                _bbk, _bbm = None, ""
                                log("   （反向直退判定异常，按原切线处理：%s）" % _e)
                            if _bbm == "done":
                                _away = False       # 退够了：这一拍不许再"往回退"，交给切线
                            if _bbk is not None:
                                _away = True        # 直退中：算"往回退"，不重复切切线
                            if _away:
                                self._mb_away_n = int(getattr(self, "_mb_away_n", 0)) + 1
                                _dlog("mb_away",
                                      "   ↙ MAP红线判界但航向朝内陆 → 继续往回退（%s）"
                                      % (_mvy or "MAP红线",), gap=3.0)
                                # 直退窗口内把航向钉住（刚开窗/被打断时 deg 可能还是朝界的）
                                if _bbk is not None and \
                                        time.time() - getattr(self, "_mb_hard_t", 0.0) >= MAP_HARD_TURN_COOL:
                                    _curd = None if deg is None else float(deg) % 360.0
                                    if _curd is None or abs(wrap(_curd, _bbk)) > 12.0:
                                        self._mb_hard_t = time.time()
                                        try:
                                            self.turn_to(_bbk)
                                            deg = _bbk
                                            self._fly_deg = _bbk
                                            bchk_t = time.time() + MAP_HARD_TURN_COOL
                                            log("   ↩ 反向直退航向钉在 %.0f°（朝内陆）" % _bbk)
                                        except KeyboardInterrupt:
                                            raise
                                        except Exception as _e:
                                            log("   （直退转向异常，保持航向继续推进：%s）" % _e)
                            else:
                                # 航向朝界或判不出 → 强制空中切向离界，仍然不停飞
                                _nd3, _sf3 = None, _msafe
                                if _sf3 is None:
                                    try:
                                        _sf3 = center_escape_dir(cur)
                                    except Exception:
                                        _sf3 = None
                                if _sf3 is not None:
                                    _cands = [(float(_sf3) + 90.0) % 360.0,
                                              (float(_sf3) - 90.0) % 360.0]
                                    if deg is not None:
                                        try:
                                            _cands.sort(key=lambda d: abs(wrap(d, float(deg))))
                                        except Exception:
                                            pass
                                    _nd3 = _cands[0]
                                elif deg is not None:
                                    _nd3 = (float(deg) + 180.0) % 360.0
                                if _nd3 is not None and \
                                        time.time() - getattr(self, "_mb_hard_t", 0.0) >= MAP_HARD_TURN_COOL:
                                    self._mb_hard_t = time.time()
                                    try:
                                        self.turn_to(_nd3)
                                        deg = _nd3
                                        self._fly_deg = _nd3
                                        bchk_t = time.time() + MAP_HARD_TURN_COOL
                                    except KeyboardInterrupt:
                                        raise
                                    except Exception as _e:
                                        log("   （强制切向异常，保持航向继续推进：%s）" % _e)
                                    log("   ↪ MAP红线贴界（%s）→ 强制切向 %.0f° 离界，继续飞不停手"
                                        % (_mvy or "MAP红线", _nd3))
                                else:
                                    _dlog("mb_hard_keep",
                                          "   ↪ MAP红线贴界（%s）→ 保持航向继续飞（不停止）"
                                          % (_mvy or "MAP红线"), gap=5.0)
                                key_down(VK["W"])
                    elif _mv == "WARN_AWAY" and not ignore_bound:
                        # 提前绕行是"主动避边"，不计撞界（以前和小地图 WARN 混在一个计数里，
                        #   两次预警就把连续撞界计数顶满 → 直接传送）。
                        # 防死循环：绕行后上层会重算目标，若目标本身贴着边界，会又朝边界飞、
                        #   又 WARN，在原地点反复掉头永远推不动。同一处连续绕太多次就放行，
                        #   让 HARD 与卡死检测去兜底，而不是卡在 WARN 门口。
                        _wn = int(getattr(self, "_mb_warn_n", 0))
                        _wp = getattr(self, "_mb_warn_pt", None)
                        _moved = False
                        try:
                            if _wp is not None and cur is not None and cur.dist(_wp) > 60.0:
                                _moved = True                  # 已换地方，重新计数
                        except Exception:
                            _moved = True
                        if _moved and _wn:
                            if _wn > 1:
                                log("   ↩ 离开该处红线段：共绕行 ×%d" % _wn)
                            _wn = 0
                            self._mb_warn_full = False
                        _wn += 1
                        self._mb_warn_n, self._mb_warn_pt = _wn, cur
                        if _wn > MAP_WARN_MAX_LOOP:
                            # 只提示一次，且计数不清零（清零会让下一 tick 又从"第 1 次"开始刷屏）
                            if not getattr(self, "_mb_warn_full", False):
                                self._mb_warn_full = True
                                log("   （此处 MAP 红线已绕 %d 次 → 交给 HARD/卡死兜底）" % MAP_WARN_MAX_LOOP)
                        else:
                            # ★ v23（老板口径）：MAP 预警也不能把飞行停下。
                            #   旧逻辑这里 key_up + return，上层再再次改道，
                            #   于是每段只推进几米。现在先在飞行中改道到切线，接着飞。
                            _nd2, _safe2 = None, None
                            if WARN_KEEP_FLY and warn_n < WARN_TURN_MAX \
                                    and time.time() - warn_t >= WARN_TURN_COOL:
                                try:
                                    _res2 = self.warn_avoid_deg(cur, deg)
                                except KeyboardInterrupt:
                                    raise
                                except Exception:
                                    _res2 = None
                                if _res2:
                                    _nd2, _safe2 = _res2
                            if _nd2 is not None:
                                warn_n += 1
                                warn_t = time.time()
                                log("   ↪ MAP红线预警（%s）→ 空中改道 %.0f°（朝内陆 %.0f° 的切线）继续飞，不停手"
                                    % (_mvy, _nd2, _safe2))
                                try:
                                    self.turn_to(_nd2)
                                except KeyboardInterrupt:
                                    raise
                                except Exception as _e:
                                    log("   （改道转向异常，保持航向继续推进：%s）" % _e)
                                deg = _nd2
                                self._fly_deg = _nd2
                                key_down(VK["W"])
                                bchk_t = time.time() + WARN_TURN_COOL
                                continue
                            # ★ v24：改道冷却中/拿不到切线方向也不许停手。
                            #   退化为"直接朝内陆方向压一下机头"，W 保持，本段继续。
                            _sf4 = _msafe
                            if _sf4 is None:
                                try:
                                    _sf4 = center_escape_dir(cur)
                                except Exception:
                                    _sf4 = None
                            if _sf4 is not None and time.time() - warn_t >= WARN_TURN_COOL:
                                _sf4 = float(_sf4) % 360.0
                                warn_t = time.time()
                                try:
                                    self.turn_to(_sf4)
                                    deg = _sf4
                                    self._fly_deg = _sf4
                                    bchk_t = time.time() + WARN_TURN_COOL
                                except KeyboardInterrupt:
                                    raise
                                except Exception as _e:
                                    log("   （朝内陆转向异常，保持航向继续推进：%s）" % _e)
                                log("   ↪ MAP红线预警（%s）→ 改道不可用，直接压向朝内陆 %.0f° 继续飞"
                                    % (_mvy, _sf4))
                            else:
                                _dlog("mb_warn_keep",
                                      "   ↪ MAP红线预警（%s）→ 保持航向继续飞，不停手"
                                      % (_mvy,), gap=2.0)
                            key_down(VK["W"])
                    elif _mv == "FREE" and _st in ("HARD", "WARN"):
                        # 小地图喊近界，MAP 说还远 → 假报否决（菜单/加载/全屏地图帧、水面反光）
                        _mdabs = abs(_md) if _md is not None else 0.0
                        if _mdabs > MAP_FALSE_MM_M:
                            if not getattr(self, "_mb_false_t", 0.0) or \
                                    time.time() - self._mb_false_t > 5.0:
                                self._mb_false_t = time.time()
                                log("   （小地图报%s，但 MAP 距红线 %.0fm → 判小地图假报，不掐航线）"
                                    % (_st, _mdabs))
                            _st = "FREE"
                            _why = "MAP否决小地图假报"
                    if _st == "HARD" and ignore_bound and self._ig_hard < 2:
                        # ★ 2026-12-06 现场实测（老板："撞到边境线然后不动"）：
                        #   贴边时 advance 在第一个 BOUND_CHECK 就 key_up 收手，不管本次航向
                        #   是不是背向红线——自救四方向实测只有 0/2/2/4m，全被这一刀掐掉。
                        #   脱困航段（ignore_bound）允许贴着边界再飞一小会儿，最多放行 2 次检查，
                        #   超了仍按原逻辑收手，避免变成"顶着边界硬飞"。
                        self._ig_hard += 1
                        log("   ⚠ 贴边但本次是脱困航段 → 继续飞（放行 %d/2，%s）"
                            % (self._ig_hard, _why or "红线贴界"))
                    elif _st == "HARD":
                        # ★ v24（2026-12-07 老板口径）：小地图 HARD 也只负责"不让你进边界"，
                        #   不负责"让你停下"。旧逻辑贴界就 key_up + 结束本段，上层重算目标还在
                        #   界边 → 又 HARD → 又停，现场就是"在预警/贴界范围内不能动、也不升空"。
                        #   现在：朝界就强制切向离界，W 不松、本段不结束。
                        _ap_h = self.mm_approach(deg)
                        # ★ F298（2026-12-16 老板 A 方案）：贴界先反向直退，退够再切切线绕行。
                        _bbk5, _bbm5 = None, ""
                        try:
                            _bbk5, _bbm5 = self.bound_back_hold(_dm)
                        except KeyboardInterrupt:
                            raise
                        except Exception:
                            _bbk5, _bbm5 = None, ""
                        if WARN_KEEP_FLY and _ap_h is False and _bbk5 is None and _bbm5 != "done":
                            _dlog("mm_par_keep",
                                  "   ⚠ 贴红线但航向是沿边切线（非朝界）→ 继续飞",
                                  gap=4.0)
                        else:
                            _nd5 = None
                            try:
                                _res5 = self.warn_avoid_deg(cur, deg)
                            except KeyboardInterrupt:
                                raise
                            except Exception:
                                _res5 = None
                            if _res5:
                                _nd5 = _res5[0]
                            # ★ F298：直退中保持朝内陆航向；刚退够 → 一律走切线，不再往回退。
                            if _bbk5 is not None:
                                _nd5 = _bbk5
                            elif _bbm5 == "done":
                                if _res5:
                                    log("   ↩ 反向直退已到位 → 改走边界切线 %.0f°（继续沿边绕飞）"
                                        % _res5[0])
                            elif _res5 is not None:
                                _bbk5, _bbw5 = self.bound_back_start(_res5[1], _dm)
                                if _bbk5 is not None:
                                    _nd5 = _bbk5
                                    log("   ↩ 红线贴界（%s）→ 先反向直退 %.0f°%s"
                                        % (_why or "红线贴界", _bbk5, _bbw5))
                            if _nd5 is not None and \
                                    time.time() - getattr(self, "_mm_hard_t", 0.0) >= MAP_HARD_TURN_COOL:
                                self._mm_hard_t = time.time()
                                try:
                                    self.turn_to(_nd5)
                                    deg = _nd5
                                    self._fly_deg = _nd5
                                    bchk_t = time.time() + MAP_HARD_TURN_COOL
                                except KeyboardInterrupt:
                                    raise
                                except Exception as _e:
                                    log("   （贴界切向异常，保持航向继续推进：%s）" % _e)
                                log("   ↪ 红线贴界（%s）→ 强制切向 %.0f° 离界，继续飞不停手"
                                    % (_why or "红线贴界", _nd5))
                            else:
                                _dlog("mm_hard_keep",
                                      "   ↪ 红线贴界（%s）→ 保持航向继续飞（不停止）"
                                      % (_why or "红线贴界",), gap=4.0)
                            key_down(VK["W"])
                    if _st == "WARN" and ignore_bound:
                        # 脱困航段：近边界也不掐航线（自救方向可能天然近边平行），
                        #   交给上面的 HARD 与卡死检测兜底。
                        pass
                    elif _st == "WARN":
                        # 只有"明确朝边界飞"才处理；平行/背向边界不掐航线（那是正常巡航）
                        _ap = self.mm_approach(deg)
                        if _ap is True:
                            # ★ v23（老板 2026-12-06 口径）：进不了边界可以，但飞行不能停。
                            #   旧逻辑这里 key_up + return，上层再掉头，一段只推进几米，
                            #   现场观感就是贴着边界"一直停"。现在：未到改道上限时，
                            #   在飞行途中把航向改到边界切线（平行边界、朝内陆一侧），
                            #   W 不松、本段不结束，边绕边飞；实在绕不动才收手交回上层。
                            _nd, _safe_d = None, None
                            # ★ v24：不再按次数卡改道（次数用完就 key_up 是"预警带里不能动"的根源）
                            if WARN_KEEP_FLY and time.time() - warn_t >= WARN_TURN_COOL:
                                try:
                                    _res = self.warn_avoid_deg(cur, deg)
                                except KeyboardInterrupt:
                                    raise
                                except Exception:
                                    _res = None
                                if _res:
                                    _nd, _safe_d = _res
                            if _nd is not None:
                                warn_n += 1
                                warn_t = time.time()
                                log("   ↪ 红线预警（%s）→ 空中改道 %.0f°（朝内陆 %.0f° 的切线）继续飞，不停手"
                                    % (_why, _nd, _safe_d))
                                try:
                                    self.turn_to(_nd)
                                except KeyboardInterrupt:
                                    raise
                                except Exception as _e:
                                    log("   （改道转向异常，保持航向继续推进：%s）" % _e)
                                deg = _nd
                                self._fly_deg = _nd
                                key_down(VK["W"])
                                # 改道后延后判定，给转向留出时间，避免同一帧又判"朝边界"
                                bchk_t = time.time() + WARN_TURN_COOL
                                continue
                            # ★ v24：改道冷却中/拿不到切线也不许停手 —— 退化为"直接压向朝内陆"，
                            #   W 保持、本段继续。红线只是预警，不是禁飞区。
                            _sf6 = None
                            try:
                                _st6, _dm6, _mw6, _sf6 = self.mb_state(cur)
                            except KeyboardInterrupt:
                                raise
                            except Exception:
                                _sf6 = None
                            if _sf6 is None:
                                try:
                                    _sf6 = center_escape_dir(cur)
                                except Exception:
                                    _sf6 = None
                            if _sf6 is not None and time.time() - warn_t >= WARN_TURN_COOL:
                                _sf6 = float(_sf6) % 360.0
                                warn_t = time.time()
                                try:
                                    self.turn_to(_sf6)
                                    deg = _sf6
                                    self._fly_deg = _sf6
                                    bchk_t = time.time() + WARN_TURN_COOL
                                except KeyboardInterrupt:
                                    raise
                                except Exception as _e:
                                    log("   （压向内陆转向异常，保持航向继续推进：%s）" % _e)
                                log("   ↪ 红线预警（%s）→ 改道不可用，直接压向朝内陆 %.0f° 继续飞"
                                    % (_why, _sf6))
                            else:
                                _dlog("mm_warn_keep",
                                      "   ↪ 红线预警（%s）→ 保持航向继续飞，不停手" % (_why,),
                                      gap=2.0)
                            key_down(VK["W"])
                        if _ap is None:
                            # 方向判不出：不掐航线（靠贴界的 HARD 兜底），只留一条提示
                            if not getattr(self, "_warn_logged", 0) or \
                                    time.time() - self._warn_logged > 5.0:
                                self._warn_logged = time.time()
                                log("   （红线近界但方向判不出，继续巡航：%s）" % (_why,))
                        elif not getattr(self, "_warn_logged", 0) or \
                                time.time() - self._warn_logged > 5.0:
                            self._warn_logged = time.time()
                            log("   （红线近界但本次不是朝边界飞，继续巡航：%s）" % (_why,))
                    # ② 红线看不见（被遮挡/超出视距）时才兜底，不参与否决。
                    #   v25（2026-12-07）：兜底真值从区块 outline 换成官方红线距离场，
                    #   有符号、全域、与 MAP 判据同源；只有距离场拿不到才退回 outline。
                    if _st == "UNSEEN":
                        _bd, _bsrc = self.bound_dist_any(cur)
                        if _bd is not None:
                            _ismap = (_bsrc == "map")
                            _tag = "红线" if _ismap else "outline"
                            _lim = MAP_HARD_M if _ismap else BOUND_STOP
                            if _bd < 0:
                                # 已在界外：无论远近都不再向外飞。按实际米数报，
                                #   别把"界外 100m"写成"贴边"。
                                key_up(VK["W"])
                                _g = self.bound_gate(cur, gone, deg,
                                                     "%s界外%.0fm" % (_tag, abs(_bd)))
                                if _g:
                                    return True, gone, _g
                                return True, gone, "已飞出%s %.0fm（不再向外飞）" % (_tag, abs(_bd))
                            if _bd < _lim:
                                key_up(VK["W"])
                                _g = self.bound_gate(cur, gone, deg,
                                                     "%s贴边%.0fm" % (_tag, _bd))
                                if _g:
                                    return True, gone, _g
                                return True, gone, "已到边界(距%s %.0fm，小地图看不到)" % (_tag, _bd)
                        if self.poly and _bsrc == "outline" and deg is not None:
                            left = region_map.ray_reach((cur.x, cur.y), deg, self.poly)
                            if left < 12.0:
                                key_up(VK["W"])
                                _g = self.bound_gate(cur, gone, deg, "outline前方%.0fm" % left)
                                if _g:
                                    return True, gone, _g
                                return True, gone, "边界在前方%.0fm" % left
                # 卡住检测：最近 1.2s 自身位移过小即判定（不依赖累计距离）
                dt = time.time() - last_t
                if _SEQ_SEEN["dt"] != _RESUME_SEQ[0]:
                    # ★ v52/F187：刚结束"给看护进程让位"的等待 → 重锚时间，
                    #   否则老板看 3 分钟回来，这一帧 dt=180s、step=0 → spd=0 → 立刻判卡死+紧急传送。
                    _SEQ_SEEN["dt"] = _RESUME_SEQ[0]
                    last_t = time.time()
                    dt = 0.0
                if dt >= 1.2:
                    step = last.dist(cur)
                    # F325-A①（老板 2026-12-17）：先扣掉"主动停顿"耗时再算速度。
                    #   判位置/转视角/切人刷 UI 期间 W 虽然按着，游戏却不怎么前进，
                    #   墙钟 dt 照常累加 → spd 假性偏低 → 误判贴地失速 → 无根据抬升。
                    if IDLE_GUARD_ON:
                        _idle_used = float(getattr(self, "_idle_used", 0.0) or 0.0)
                        if _idle_used > 0.0:
                            self._idle_used = 0.0
                            dt = max(0.0, dt - _idle_used)
                    spd = step / max(dt, 0.8)
                    # F325-A①：主动控制窗口内（刚按过升降/横移、刚刷过 UI、刚判过位置）
                    #   低速一律不算失速：不累 slow_n、不进下面的抬升/脱困分支。
                    #   但连续跳过次数封顶 IDLE_GUARD_MAX_SKIP，防"真卡死"被白名单掩盖。
                    _idle_skip = False
                    if IDLE_GUARD_ON and time.time() < float(getattr(self, "_idle_ok_until", 0.0) or 0.0):
                        if getattr(self, "_idle_skip_n", 0) < IDLE_GUARD_MAX_SKIP:
                            self._idle_skip_n = getattr(self, "_idle_skip_n", 0) + 1
                            _idle_skip = True
                            _dlog("idle_guard",
                                  "   （主动控制/判位置窗口：实测 %.1f m/s → 不算失速，不抬升 [%d/%d]）"
                                  % (spd, self._idle_skip_n, IDLE_GUARD_MAX_SKIP),
                                  gap=IDLE_GUARD_LOG_GAP)
                    if not _idle_skip:
                        self._idle_skip_n = 0
                    # v21：慢/卡阈值跟随实测速度，慢坐骑巡航速度低于 17m/s 时不再一直判"慢"
                    if spd < self.speed() * 0.5 and not _idle_skip:
                        slow_n += 1
                    else:
                        slow_n = 0
                    if (not _idle_skip) and \
                            (spd < max(STUCK_SPEED * 0.7, self.speed() * 0.10) or slow_n >= SLOW_TRIGGER):
                        # 贴边受阻不是"卡住"，是到边界了：直接收手，不浪费抬升
                        _bst, _bd, _bw = self.mm_state()
                        # ★ v18：先用 MAP 判据把"真贴界"和"空旷地形卡住"分开。
                        #   MAP 说离红线还很远（> MAP_WARN_M 且环内）→ 这次卡住不是边界造成的，
                        #   不能被"近界"这一刀收手，否则空旷处一卡就误判贴界、永远走不到地形脱困。
                        _mbk, _mbd2, _mbw2, _mbsafe2 = self.mb_state(cur)
                        _mb_far = (_mbk == "FREE" and abs(_mbd2 or 0.0) > MAP_WARN_M)
                        # F210：红线判贴界前先让学习碰撞通道复核一次（视觉无遮挡 + 还在飞 → 降权）
                        _bnd_veto = self.bound_visual_veto(spd, "advance")
                        # 2026-12-06：脱困航段（ignore_bound）在 WARN 近界处不该再按"到边界"收手，
                        #   否则自救刚放行就被卡死检测这一刀掐回来（实测 advance 仍是 0m）。
                        # ★ v24（2026-12-07 老板口径）：WARN 是"越近越危险"的预警带，不是禁飞区。
                        #   慢速/卡顿发生在预警带内 → 只记录，不许收手；只有真 HARD（贴死红线）
                        #   才按到边界处理，且 MAP 判据必须仍然有效（圈外过远已在 mb_state 降级）。
                        if _bst == "WARN":
                            _dlog("slow_warn",
                                  "   （速度偏低但只在红线预警带内 → 继续飞，不收手）",
                                  gap=3.0)
                        elif _bst == "HARD" and not ignore_bound and not _mb_far \
                                and not _bnd_veto:
                            key_up(VK["W"])
                            self.mm_stops += 1
                            _g = self.bound_gate(cur, gone, deg, _bw or "红线贴界受阻")
                            if _g:
                                return True, gone, _g
                            return True, gone, "红线贴界受阻(%.0fm)" % (_bd or 0.0)
                        # v25（2026-12-07）：这一刀原来只认区块 outline（BOUND_STOP*2.5=30m），
                        #   而 outline 与官方红线中位差 321.8m，等于一直在用区块线判城墙。
                        #   改为官方红线距离场优先：<MAP_HARD_M 才算真贴界受阻；
                        #   距离场拿不到时才退回 outline 的旧阈值。
                        _bd3, _bsrc3 = self.bound_dist_any(cur)
                        if _bd3 is not None and not _mb_far and _bst != "WARN" \
                                and not _bnd_veto \
                                and _bd3 < (MAP_HARD_M if _bsrc3 == "map"
                                            else BOUND_STOP * 2.5):
                            key_up(VK["W"])
                            _g = self.bound_gate(cur, gone, deg,
                                                 "贴界受阻(距界%.0fm)" % _bd3)
                            if _g:
                                return True, gone, _g
                            return True, gone, "贴界受阻(距界%.0fm)" % _bd3
                        if stuck_n > ESC_MAX_TRY:
                            key_up(VK["W"])
                            log("   ✖ 常规自救 %d 轮均无效，尝试地图传送脱困" % ESC_MAX_TRY)
                            if self.tp_escape("反复卡住，自救无效"):
                                self.after_tp_lift("反复卡住")   # v22：落地升高再飞
                                return True, gone, "传送脱困"
                            log("   ✖ 传送脱困未成功，判定卡死（建议手动接管）")
                            log("   兜底：强爬升脱离低空，防止被 BOSS 战斗圈锁死")
                            try:
                                self.press_lift(rounds=LIFT_ROUNDS + 3)
                            except Exception:
                                pass
                            return False, gone, "卡死无法脱困"
                        # 还能动但很慢：多半是贴地摩擦失速，先短抬一次恢复飞行，
                        # 比地形脱困（十几秒）便宜得多；抬完速度仍上不去才走脱困
                        if LOW_SPEED_LIFT and spd >= LOW_SPEED_MIN and \
                                time.time() >= getattr(self, "_lslift_next", 0.0):
                            # F325-A②（老板 2026-12-17）：抬升前必须有"真的贴地"的画面佐证。
                            #   旧版只要速度掉到阈值就无条件 press_lift，判位置/转视角时同样会中招，
                            #   结果就是「无根据的抬升」。没有地形/天空证据时只记日志、不抬、不进冷却。
                            if not self._low_lift_grounded():
                                _dlog("low_lift_skip",
                                      "   ↑ 低速 %.1f m/s 但无贴地证据 → 本拍不抬升（F325）" % spd,
                                      gap=6.0)
                                last, last_t = read_pos() or cur, time.time()
                            else:
                                self._lslift_next = time.time() + LOW_SPEED_LIFT_COOL

                                try:
                                    self.press_lift(rounds=1)
                                except Exception:
                                    pass
                                self._stuck_t = time.time()
                                log("   ↑ 低速 %.1f m/s（疑似贴地失速）→ 短抬升恢复飞行" % spd)
                                slow_n = 0
                                last, last_t = read_pos() or cur, time.time()
                                key_down(VK["W"])
                                continue
                        # v10：卡住先刷一轮 UI（很多"飞不动"其实是 UI 卡住，不是地形）
                        _ui_t1 = time.time()
                        refresh_ui("受阻 %.1fm/s" % spd, keep_w=True, guard=self.ui_guard)
                        # F325-A①：刷 UI 耗时不计入下一次速度分母，且刷完别马上又判一次失速
                        self._mark_idle(time.time() - _ui_t1, IDLE_GUARD_PAD)
                        # v16（老板 2026-12-06）：卡死 → 按 M 复核边界 → 紧急传送。
                        # 必须放在 _at_boundary 之前：下面两条边界分支一旦 return，
                        # stuck_n 就不再累加，tp_escape 永远轮不到。
                        if self.stall_guard(cur, gone):
                            return True, gone, "卡死脱出(按M复核边界后传送)"
                        # v13：如果"飞不动"其实是顶在地图边界上，就别抬升、别脱困、别乱飞了，
                        #       直接收手返回"到边界"，交给上层换目标（用户明确：撞的是边界）
                        # v16（老板 2026-12-06）：换目标只对"第一次"有效。连续撞界还继续换个目标，
                        #       就变成"脱离→换目标→又朝同一条边界飞回去"的死循环，这正是老板
                        #       说的"转头脱离后回头又撞"。所以从第 BOUND_RETRY_MAX 次起不再
                        #       只是换目标，改成按 M 复核 + 紧急传送脱出。
                        _at_b = self._at_boundary(cur)
                        if _at_b:
                            key_up(VK["W"])
                            _g = self.bound_gate(cur, gone, deg, "受阻贴边界 %.1fm/s" % spd)
                            if _g:
                                return True, gone, _g
                            return True, gone, "地图边界(受阻 %.1fm/s 且贴合边界)" % spd
                        # ★F363（2026-12-21 老板）：洞内全黑快速脱困必须排在 F265 四级脱障之前，
                        #   否则会先被 L1~L4（抬升 2/3/4/5 连 + 15~38s 高飞窗口）吃掉几十秒。
                        #   全黑时视觉撞障通道主动丢帧、BLOCK_TP_N 永远够不到，只能自己判。
                        if DARK_GUARD_ON:
                            try:
                                _dk_act, _dk_txt = self.dark_escape_guard(cur, spd=spd, gone=gone)
                            except Exception as _e:
                                log("   ⚠ 暗区守卫异常（本拍跳过）：%s" % _e)
                                _dk_act, _dk_txt = None, ""
                            if _dk_act == "lift":
                                slow_n = 0
                                last, last_t = read_pos() or cur, time.time()
                                key_down(VK["W"])
                                continue
                            if _dk_act == "tp":
                                return True, gone, _dk_txt
                        # v9：低空受阻——长时间飞不动时，先判"是不是飞太低"，抬升脱障
                        # 比地形脱困（十几秒、还要绕路）便宜得多，抬完仍卡才交给脱困
                        if LOW_BLOCK_LIFT and (slow_n >= 2 or spd < LOW_SPEED_MIN) \
                                and getattr(self, "_block_n", 0) < BLOCK_LIFT_MAX \
                                and time.time() >= getattr(self, "_block_next", 0.0):
                            self._block_n = getattr(self, "_block_n", 0) + 1
                            self._block_next = time.time() + BLOCK_LIFT_COOL
                            self._high_until = time.time() + HIGH_WINDOW   # 抬高一段时间再谈降
                            self._stuck_t = time.time()
                            # ★F265 分级脱障：同一航段第 N 次受阻就升到第 N 级
                            #   （先 S 后退拉开距离 → 抬得更高 → 高飞窗口更长），
                            #   不再四级都用同一套「轻抬 2 连」硬顶同一处障碍面。
                            _esc_txt = "L%d 轻抬%d连" % (self._block_n, BLOCK_LIFT_ROUNDS)
                            try:
                                _lv, _esc_txt = self.block_escape_staged(spd=spd, gone=gone)
                            except Exception as _e:
                                log("   ⚠ 分级脱障异常（退回原地轻抬）：%s" % _e)
                                try:
                                    self.press_lift(rounds=BLOCK_LIFT_ROUNDS)
                                except Exception:
                                    pass
                            _btag = "低空受阻" if getattr(self, "_low_mode", True) else "转场受阻"
                            log("   ↑ %s %.1f m/s @%.0fm（疑似被障碍卡住）→ 分级脱障 %s（第%d/%d次）"
                                % (_btag, spd, gone, _esc_txt, self._block_n, BLOCK_LIFT_MAX))
                            slow_n = 0
                            last, last_t = read_pos() or cur, time.time()
                            key_down(VK["W"])
                            continue
                        stuck_n += 1
                        key_up(VK["W"])
                        self._stuck_t = time.time()   # 供近地控高使用：停滞后暂停压降，先恢复机动性
                        log("   ⚠ 停滞 %.1f m/s @%.0fm（连续低速%d），第%d/%d轮自救"
                            % (spd, gone, slow_n, stuck_n, ESC_MAX_TRY))
                        # ① 先用地形感知脱困：山洞/岩壁/暗处里乱飞乱窜的主治
                        tok, tname = self.terrain_escape(tag="第%d轮" % stuck_n)
                        if tok:
                            log("   ✔ 地形脱困成功（%s），继续推进" % tname)
                            slow_n = 0
                            last, last_t = read_pos() or cur, time.time()
                            key_down(VK["W"])
                            continue
                        log("   地形脱困未成功（%s），改用常规自救" % tname)
                        # ② 常规自救：上升/下降/后退/左右迂回
                        ok, esc_name, esc_d = self.escape(tag="第%d轮" % stuck_n)
                        if ok:
                            log("   ✔ 脱困成功（%s，位移 %.0fm），继续推进" % (esc_name, esc_d))
                            slow_n = 0
                        last, last_t = read_pos() or cur, time.time()
                        key_down(VK["W"])
                        continue
                    stuck_n = 0
                    last, last_t = cur, time.time()
                # 地物流速采样：默认关闭（噪声大、不参与控高），仅标定时打开留档
                if ALT_FLOW_RECORD and ALT_NEAR and time.time() >= getattr(self, "_flow_next", 0.0):
                    self._flow_next = time.time() + ALT_NEAR_EVERY
                    self.flow_probe()
                # 巡航高度维持（ALT_NEAR=True 时走"降—呼吸抬"的近地巡航）
                if time.time() >= self.low_next:
                    if ALT_NEAR:
                        self.low_next = time.time() + ALT_NEAR_EVERY
                    else:
                        self.low_next = time.time() + (ALT_INTERVAL if ALT_HOLD else LOW_INTERVAL)
                    key_up(VK["W"])
                    try:
                        self.hold_alt()
                    finally:
                        key_down(VK["W"])
                        # 控高期间本来就松开了 W，位移归零属正常，不能算停滞
                        _p = read_pos()
                        if _p is not None:
                            last = _p
                        last_t = time.time()
                        slow_n = 0
                # 航向修正：按实际轨迹方位，低频小增益，避免振荡
                if time.time() - ck_t >= 1.2 and ck_pt.dist(cur) >= 12:
                    trav = bearing(ck_pt, cur)
                    tgt = bearing(cur, ref)
                    err = wrap(tgt, trav)
                    if abs(err) > 8:
                        # v26（2026-12-07 15:21 实测）：这里原来用 err/self.gain 定符号，
                        #   与 turn_to 自学到的 _turn_sign 可能相反（turn_to 会在"越转越偏"时翻符号），
                        #   两者打架的表现就是：turn_to 报"到位"，一推 W 又被纠回旧航向、越飘越偏。
                        #   现在纠偏统一跟 _turn_sign 走，和 turn_to 同号。
                        _sg = 1.0 if float(getattr(self, "_turn_sign", 1.0)) >= 0 else -1.0
                        _px = max(-600.0, min(600.0, abs(err) / max(abs(self.gain), 1e-6) * 0.40))
                        _px = int(_px * _sg * (1 if err > 0 else -1))
                        mouse_move(_px)
                        _n = getattr(self, "_corr_n", 0) + 1
                        self._corr_n = _n
                        if _n <= 8:
                            log("     航向纠偏 %+dpx（实际 %.0f° 目标 %.0f° 差 %.0f°）"
                                % (_px, trav, tgt, err))
                        ck_pt, ck_t = cur, time.time()
                    elif abs(wrap(tgt, cur.h)) > 25:
                        _sg2 = 1.0 if float(getattr(self, "_turn_sign", 1.0)) >= 0 else -1.0
                        _e2 = wrap(tgt, cur.h)
                        _px2 = max(-600.0, min(600.0, abs(_e2) / max(abs(self.gain), 1e-6) * 0.30))
                        mouse_move(int(_px2 * _sg2 * (1 if _e2 > 0 else -1)))
                        ck_pt, ck_t = cur, time.time()
            fin = read_pos()
            return False, (start.dist(fin) if fin else 0.0), "超时"
        finally:
            release_all()

    _axis = None

    def _axis_target(self, start, meters):
        if Pilot._axis is None:
            return start
        return Pos(start.x + meters * math.cos(math.radians(Pilot._axis)),
                   start.y - meters * math.sin(math.radians(Pilot._axis)))


_DEAD = []      # [(x, y)] 死区中心，运行时学习 + 落盘


def dead_path():
    if sweep_log is None:
        return None
    return os.path.join(sweep_log.data_dir(), "dead_%s.json" % REC_KEY)


def dead_load():
    global _DEAD
    _DEAD = []
    fp = dead_path()
    if not fp or not os.path.exists(fp):
        return
    try:
        with open(fp, "r", encoding="utf-8") as f:
            _DEAD = [(float(a), float(b)) for a, b in json.load(f)]
    except Exception:
        _DEAD = []
    if _DEAD:
        log("   已载入 %d 个历史死区（自动绕开）" % len(_DEAD))


def dead_add(x, y):
    fp = dead_path()
    for (dx, dy) in _DEAD:
        if math.hypot(dx - x, dy - y) < DEAD_R:
            return False
    _DEAD.append((float(x), float(y)))
    if fp:
        try:
            with open(fp, "w", encoding="utf-8") as f:
                json.dump(_DEAD, f)
        except Exception:
            pass
    return True


def dead_hit(x, y, extra=0.0):
    for (dx, dy) in _DEAD:
        if math.hypot(dx - x, dy - y) < DEAD_R + extra:
            return True
    return False


_DANGER = []    # [(x, y)] BOSS 危险圈中心（旧格式，保留 danger_<key>.json 覆盖能力）
_GOLD = []      # [(x, y, r, name)] 金色世界 BOSS
_RED = []       # [(x, y, r, name)] 红色首领


def danger_path():
    if sweep_log is None:
        return None
    return os.path.join(sweep_log.data_dir(), "danger_%s.json" % REC_KEY)


def danger_load():
    """载入 BOSS 区域判据（F168）。

    两套数据合流：
      ① 区域 BOSS 表（marks/boss_<key>.json，POI 直出）→ 金/红分开，各有半径；
      ② 旧事故点（默认 1 个 + 可被 records/danger_<key>.json 覆盖）→ 保留，纯兜底。
    """
    global _DANGER, _GOLD, _RED
    _DANGER = [(3464.0, 5152.0)]
    fp = danger_path()
    if fp and os.path.exists(fp):
        try:
            with open(fp, "r", encoding="utf-8") as f:
                _DANGER = [(float(a), float(b)) for a, b in json.load(f)]
        except Exception:
            pass
    _GOLD, _RED = [], []
    if boss_guard is not None:
        try:
            for z in boss_guard.zones(REC_KEY):
                rec = (float(z["x"]), float(z["y"]), float(z.get("r") or BOSS_ZONE_R),
                       z.get("name") or "?")
                (_GOLD if (z.get("kind") or "") == "gold" else _RED).append(rec)
        except Exception:
            _GOLD, _RED = [], []
    if _GOLD or _RED:
        # ★ F260（2026-12-13 老板纠错）：文案不再写「金色 BOSS」。
        #   老板 F247 口径：判 BOSS 身份只认图标形态与面板圈色；gold/red 是内部等级名。
        #   xysg 的巨刺凶鸟 family=="boss"→本地 gold 档，但它面板是**紫红圈**，不是金色。
        #   圈半径 r 是画布单位（× m/px ≈ 0.2563 才是米），旧日志当 300m 打印属单位错标。
        _mpx = _m_per_px()
        _gpx = (_GOLD[0][2] if _GOLD else 300.0)
        _rpx = (_RED[0][2] if _RED else 200.0)
        log("   🗺 BOSS 区域判据就绪：%s 场｜主线圈（紫红色）%d 个（半径 %.0f画布≈%.0fm：切圈改向绕行"
            " + 圈外 %.0f画布≈%.0fm 起禁降 + 穿圈前抬升 %.2fs）"
            "／首领圈（红色）%d 个（半径 %.0f画布≈%.0fm：圈内禁降 + 抬升 + 切线绕行）"
            % (REC_KEY, len(_GOLD), _gpx, _gpx * _mpx,
               GOLD_LIFT_AHEAD, GOLD_LIFT_AHEAD * _mpx, GOLD_LIFT_SEC,
               len(_RED), _rpx, _rpx * _mpx))
        for (gx, gy, gr, gn) in _GOLD:
            log("      👑 主线 BOSS（紫红圈）：%s @ (%.0f, %.0f) 半径 %.0f画布≈%.0fm"
                % (gn, gx, gy, gr, gr * _mpx))
    else:
        log("   ⚠ BOSS 区域表缺失（marks/boss_%s.json），退回旧硬编码危险点 %d 个 —— "
            "此时贴地经过主线圈不会被识别，请先跑 boss_zones.py" % (REC_KEY, len(_DANGER)))

    # ★ F239（老板 2026-12-11）：禁飞区（不可飞地形）就绪报告 —— 出问题第一时间能在日志头看出来
    if NOFLY_ENABLE and nofly_zone is not None:
        try:
            _nz = nofly_zone.zones(REC_KEY, reload=True)
            if _nz:
                log("   🚫 禁飞区就绪：%s 共 %d 个（航段切圈 → 改向绕飞，偏转上限 %.0f°；"
                    "已在圈内 → 朝圈外脱出 %.0fm；圈内全程禁降）"
                    % (REC_KEY, len(_nz), NOFLY_TURN_MAX, NOFLY_OUT_M))
                for _z in _nz:
                    # F259：r 是画布单位，必须换算成米再打印（旧日志把 585 画布印成 585m）
                    _zz = float(_z.get("r") or 0.0)
                    log("      🌀 %s @ (%.0f, %.0f) 半径 %.0f画布≈%.0fm ｜依据：%s"
                        % (_z.get("name") or "禁飞区", _z.get("x") or 0.0, _z.get("y") or 0.0,
                           _zz, _zz * _m_per_px(), str(_z.get("src") or "")[:70]))
            else:
                log("   ⚠ 禁飞区表为空（marks/nofly_%s.json 不存在或解析失败）—— 中心漩涡不会被绕开" % REC_KEY)
        except Exception as _e:
            log("   ⚠ 禁飞区载入异常：%s" % _e)


def danger_near(x, y, leg_m=0.0):
    """起点/段末是否落在 BOSS 危险圈内。返回 (kind, name, x, y, dist) 或 None。

    金色优先（贴地＝必被卷入战斗），其次红色，最后才是旧的硬编码事故点。
    dist 一律是**画布单位**（距圈边界，负数=在圈内），打印时 ×m/px 才是米。

    ★F262（2026-12-13 老板「进到 BOSS 区为什么没判定」）：
      旧版 `d < GOLD_LIFT_AHEAD + reach` 里 d 是画布、GOLD_LIFT_AHEAD(180m)/DANGER_R(280m)
      是米，两者直接相加 → 提前量缩到 1/4。现在统一 _cv() 换算成画布。
    """
    _k = 1.0 / _m_per_px()
    reach = min(min(leg_m, 800.0) * 0.5 * _k, NEAR_REACH_MAX_CV)
    best = None
    for (gx, gy, gr, gn) in _GOLD:
        d = math.hypot(x - gx, y - gy) - gr
        if d < _cv(GOLD_LIFT_AHEAD) + reach:
            if best is None or d < best[4]:
                best = ("gold", gn, gx, gy, d)
    if best is not None:
        return best
    for (rx, ry, rr, rn) in _RED:
        d = math.hypot(x - rx, y - ry) - rr
        # ★F262：红圈坚持用「距圈边界 280 画布≈72m」，**不**按 DANGER_R=280m 放大。
        #   理由：xysg 有 14 个红圈、半径 51m，若按 280m 提前量算，14 个圆几乎糊满整张图
        #   （14×π×280² ≈ 全图面积 3 倍），每段都会"接近首领 BOSS"→ 连续抬升 → 天空偏高
        #   → 天空救急低头 → 就是老板看到的「俯冲冲进 BOSS 区」。金圈只有 1 个，才用真实 180m。
        if d < RED_NEAR_CV + reach:
            if best is None or d < best[4]:
                best = ("red", rn, rx, ry, d)
    if best is not None:
        return best
    for (dx, dy) in _DANGER:
        d = math.hypot(x - dx, y - dy)
        if d < RED_NEAR_CV + reach:
            return ("legacy", "旧事故点", dx, dy, d)
    return None


# ---- ★F262（2026-12-13 老板）：飞行途中实时 BOSS 圈判定 ----
# 历史缺陷：danger_near() 全文件唯一调用点在「段起」（mm_scan_run 选向后、advance 之前），
#   也就是说判定只在**每段开头**做一次，段内 400m 全程不判、不打日志、不禁降。
#   实际进圈发生在段中 → 日志里永远看不到"进入 BOSS 圈"，老板看到的就是"进到 BOSS 区没判定"。
#   现在：advance 主循环每拍（0.5s 节流）用当前实测坐标判一次，进圈/出圈都记账打日志，
#   进圈时按 boss_lift_allow 冷却抬升一次（不在主循环里连抬），并置 _BOSS_IN_STATE 供禁降闸门参考。
_BOSS_IN_STATE = {"name": None, "kind": None, "t": 0.0, "in_t": 0.0, "n": 0}


def boss_in_zone_now(x, y):
    """实时判：当前点是否在**圈内**（d<=0，无提前量）。返回 (kind, name, 距圈心画布, 半径画布) 或 None。"""
    best = None
    for (gx, gy, gr, gn) in _GOLD:
        dd = math.hypot(x - gx, y - gy)
        if dd <= gr and (best is None or dd - gr < best[2] - best[3]):
            best = ("gold", gn, dd, gr)
    for (rx, ry, rr, rn) in _RED:
        dd = math.hypot(x - rx, y - ry)
        if dd <= rr and (best is None or dd - rr < best[2] - best[3]):
            best = ("red", rn, dd, rr)
    return best


def boss_watch_inflight(p, cur, cool_sec=0.5):
    """★F262：飞行途中（advance 主循环每拍）实时 BOSS 圈判定。

    只做三件事：① 进圈/出圈记账打日志；② 进圈时按冷却抬升一次（并立刻恢复 W 键推进）；
    ③ 把"当前在哪个圈"写进 _BOSS_IN_STATE 供排查。不做任何改向（改向仍归段起红线/禁飞逻辑）。
    """
    now = time.time()
    if now - _BOSS_IN_STATE.get("t", 0.0) < cool_sec:
        return
    _BOSS_IN_STATE["t"] = now
    if cur is None:
        return
    try:
        px, py = float(cur.x), float(cur.y)
    except Exception:
        return
    hit = boss_in_zone_now(px, py)
    prev = _BOSS_IN_STATE.get("name")
    if hit is None:
        if prev:
            log("   🧭 已离开 %s BOSS 区（圈内累计 %.1fs）"
                % (prev, max(0.0, now - _BOSS_IN_STATE.get("in_t", now))))
            _BOSS_IN_STATE.update({"name": None, "kind": None, "in_t": 0.0})
        return
    kind, name, dd, rr = hit
    _mpx = _m_per_px()
    if name != prev:
        _BOSS_IN_STATE.update({"name": name, "kind": kind, "in_t": now})
        _BOSS_IN_STATE["n"] = int(_BOSS_IN_STATE.get("n") or 0) + 1
        log("   🅱 进入%s BOSS 区：%s @ (%.0f, %.0f)｜距圈心 %.0f画布≈%.0fm／圈半径 %.0f画布≈%.0fm"
            % ("主线（紫红）" if kind == "gold" else "首领（红）",
               name, px, py, dd, dd * _mpx, rr, rr * _mpx))
        # ★F388-A（2026-12-23 老板 A 项）：天花板硬闸期间暂停 BOSS 圈抬升。
        #   旧行为：刚进圈就抬 1.10s，恰好把 S 跑法刚压下去的高度又顶回来 → "抬升抵消压降"。
        #   硬闸后 A_CEIL_LOCK 秒内（且天空仍 ≥ A_CEIL_STOP）只维持禁降，不再反向抬升。
        try:
            _ceil_sky = p._read_sky_now()
        except Exception:
            _ceil_sky = float(getattr(p, "_last_sky", 0.0) or 0.0)
        if time.time() < float(getattr(p, "_ceil_lock_t", 0.0) or 0.0) and _ceil_sky >= A_CEIL_STOP:
            log("   ⇢ 天花板硬闸期间：暂停圈内抬升（天空仍 %.0f%% ≥ %.0f%%，先把高度降下来）"
                % (_ceil_sky * 100.0, A_CEIL_STOP * 100.0))
            _BOSS_IN_STATE["log_t"] = now
            return
        _ok, _since = boss_lift_allow("in:" + str(name), cool=GOLD_LIFT_COOL)
        if _ok:
            try:
                _sec = GOLD_LIFT_SEC if kind == "gold" else DANGER_LIFT
                p.pitch(-PITCH_PX)
                key_down(VK["SPACE"])
                time.sleep(_sec)
                key_up(VK["SPACE"])
                p._lift_debt_add(_sec * BOSS_LIFT_DEBT_K)   # F263：圈内抬升打折记账
                key_down(VK["W"])            # 段内抬升后必须立刻恢复推进，否则本段停飞
                log("   ⇧ 圈内实时抬升 %.2fs（%s）→ 高度拉起，继续推进" % (_sec, name))
            except KeyboardInterrupt:
                raise
            except Exception as _e:
                log("   ⚠ 圈内实时抬升异常（不影响推进）：%s" % _e)
                try:
                    key_down(VK["W"])
                except Exception:
                    pass
        else:
            log("   ⇢ 圈内再抬升冷却中（%.1fs < %.0fs）→ 只维持禁降，不重复抬升"
                % (_since, GOLD_LIFT_COOL))
    else:
        # 同一圈内：每 3s 打一次"仍在圈内"痕迹，便于事后核时间线
        if now - float(_BOSS_IN_STATE.get("log_t") or 0.0) >= 3.0:
            _BOSS_IN_STATE["log_t"] = now
            log("   🅱 仍在 %s BOSS 圈内（距圈心 %.0f画布≈%.0fm／半径 %.0f画布≈%.0fm，已 %.1fs）"
                % (name, dd, dd * _mpx, rr, rr * _mpx, now - _BOSS_IN_STATE.get("in_t", now)))



# ★ F260（2026-12-13 老板问题 2）：BOSS 强抬升冷却。
#   历史 bug：GOLD_LIFT_COOL=8.0 这个常量从 2026-12-09 起就定义了，但**全文件没有任何引用**
#   （死常量）→ danger_near() 的判据是「距圈 < 抬升提前量 + 半个航段」，这个范围随航段长度膨胀，
#   于是一段一段地飞、每段起点都还在范围里，就每段都抬升一次：真机日志里巨刺凶鸟 8 分钟抬了 7 次。
#   这与「低空受阻抬升 4 次」叠加，再碰上 S 跑法 HOLD 冻结时纵向闭环不动作（只抬不降），
#   结果就是越飞越高 → 看不到地面禁飞区/地形 → 更容易撞障 → 又抬升，形成高度正反馈。
_BOSS_LIFT_T = {}


def boss_lift_allow(name, cool=None):
    """同一 BOSS 圈在 cool 秒内只允许强抬升一次。返回 (allowed, 距上次秒数)。

    仅做时间记账，不按任何键；cool<=0 视为不设冷却（退回旧行为）。
    """
    try:
        cool = float(GOLD_LIFT_COOL if cool is None else cool)
    except Exception:
        cool = 8.0
    if cool <= 0:
        return True, 0.0
    now = time.time()
    last = _BOSS_LIFT_T.get(str(name))
    if last is not None:
        since = now - last
        if since < cool:
            return False, since
    _BOSS_LIFT_T[str(name)] = now
    return True, (0.0 if last is None else now - last)


def explored_pct():
    """读扫图助手的探索图，返回已探索像素占比（与助手同源口径）。"""
    try:
        import cv2, numpy as np
        im = cv2.imdecode(np.fromfile(EXPLORED_PNG, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
        if im is None:
            return None
        g = im if im.ndim == 2 else im[..., 0]
        return 100.0 * float((g > 0).mean())
    except Exception:
        return None


def center_escape_dir(cur):
    """只算"朝地图中心（内陆）"的方位角，不按键、不飞。撞界自救用它选方向。

    F239：地图中心可能本身就在禁飞区里（xysg 中心蓝色漩涡），此时"朝中心"是往火坑里跳，
    先按禁飞圈切向修正；若人已在圈内，直接给背离圈心的方位。
    """
    cx, cy = MAP_CENTER
    d = math.hypot(cx - cur.x, cy - cur.y)
    deg = math.degrees(math.atan2(-(cy - cur.y), cx - cur.x)) % 360.0
    if d < 200:
        deg = (deg + 90.0) % 360.0
    if NOFLY_ENABLE and nofly_zone is not None:
        try:
            _ed, _ez = nofly_zone.escape_deg(cur, region=REC_KEY, pad=0.0)
            if _ed is not None:
                return _ed, d          # 已在禁飞圈内 → 背离圈心（不朝中心）
            _td, _tt, _tz = nofly_zone.turn(cur.x, cur.y, deg, DEAD_ESCAPE,
                                            region=REC_KEY, pad=NOFLY_PAD,
                                            turn_max=NOFLY_TURN_MAX)
            if _tz is not None and _td is not None:
                deg = _td               # 朝中心的路被禁飞区挡住 → 走切线外侧
        except Exception:
            pass
    return deg, d


def center_escape(p, cur, why="死角"):
    """朝地图中心方向长距离逃逸，脱离边界死角后重排航段。
    先强抬升再飞：低空贴着岩壁/树丛时按 W 只会原地抖动（推进 4~6m），抬升即可脱困。"""
    cx, cy = MAP_CENTER
    deg = math.degrees(math.atan2(-(cy - cur.y), cx - cur.x)) % 360.0
    if math.hypot(cx - cur.x, cy - cur.y) < 200:
        deg = (deg + 90.0) % 360.0
    # ★ F239（老板 2026-12-11）：逃逸方向必须避开禁飞区。
    #   原来一律朝地图中心逃，可 xysg 的中心就是那片蓝色漩涡（不可飞）→ 越逃越深，
    #   08:22-08:30 就是这样在中心反复「抬升→前进 0m→自救」的。
    if NOFLY_ENABLE and nofly_zone is not None:
        try:
            _ed, _ez = nofly_zone.escape_deg(cur, region=REC_KEY, pad=0.0)
            if _ed is not None:
                log("   🚫 中心逃逸方向 %.0f° 在禁飞区内（%s）→ 改为背离圈心 %.0f°"
                    % (deg, (_ez or {}).get("name") or "禁飞区", _ed))
                deg = _ed
            else:
                _td, _tt, _tz = nofly_zone.turn(cur.x, cur.y, deg, DEAD_ESCAPE,
                                                region=REC_KEY, pad=NOFLY_PAD,
                                                turn_max=NOFLY_TURN_MAX)
                if _tz is not None and _td is not None:
                    log("   🚫 中心逃逸方向 %.0f° 会切进禁飞区（%s）→ 改 %.0f°"
                        % (deg, (_tz or {}).get("name") or "禁飞区", _td))
                    deg = _td
        except Exception:
            pass
    log("   ⚠ 判%s（%r）→ 抬升脱地形后朝地图中心 %.0f° 逃逸 %.0fm" % (why, cur, deg, DEAD_ESCAPE))
    dead_add(cur.x, cur.y)
    p.press_lift(3)
    time.sleep(0.4)
    p.align(deg, tol=14, rounds=3)
    c2 = read_pos() or cur
    tgt = Pos(c2.x + DEAD_ESCAPE * math.cos(math.radians(deg)),
              c2.y - DEAD_ESCAPE * math.sin(math.radians(deg)))
    ok, d, w = p.advance(DEAD_ESCAPE, tgt, deg=deg)
    log("   逃逸 %.0fm %s" % (d, w))
    if d >= CENTER_ESC_OK:
        return deg, d
    # 仍被卡住：换向 + 再抬升
    for k, off in enumerate((120.0, 240.0)):
        deg2 = (deg + off) % 360.0
        log("   逃逸受阻，换向 %.0f° 再试（第 %d 次）" % (deg2, k + 1))
        p.press_lift(2)
        time.sleep(0.3)
        p.align(deg2, tol=14, rounds=3)
        c3 = read_pos() or c2
        tgt = Pos(c3.x + DEAD_ESCAPE * math.cos(math.radians(deg2)),
                  c3.y - DEAD_ESCAPE * math.sin(math.radians(deg2)))
        _, d2, w2 = p.advance(DEAD_ESCAPE, tgt, deg=deg2)
        log("   逃逸 %.0fm %s" % (d2, w2))
        if d2 >= CENTER_ESC_OK:
            return deg2, d2
    # ★ 老板 2026-12-06：撞界/死角先绕路，只有真卡住才传送。
    #   这里原来"三个方向都逃不出就立刻传送"，等于把"绕不动"直接升级成传送；
    #   现在只如实报告，由主循环的卡住判定（stall_guard：位移<3m 持续 20s）统一决定传不传。
    log("   ✖ 三个方向都没能挪出 %.0fm → 原地绕不出来，交给卡住判定统一处理（此处不传送）"
        % CENTER_ESC_OK)
    return deg, 0.0


def _sweep_nofly_veto():
    """F259：给选向层的"不可扫点"判定回调（禁飞圈内 = 不该往那飞）。

    老板 2026-12-13：地图中心这块不该参与覆盖率，也不该在"扫描未完成区域"时被挑成方向。
    选向层（sweep_log.best_heading）原来只看"扫没扫过"，于是中心方向永远显示"空白 93%"，
    紧接着被禁飞绕飞改向 —— 两套判据互相掰，沿圈边界反复切向。
    这里把禁飞圈做成 veto 注入，选向层自己在打分阶段就不给中心方向分。
    """
    if not NOFLY_ENABLE or nofly_zone is None:
        return None

    def _veto(x, y):
        try:
            return nofly_zone.hit((x, y), region=REC_KEY,
                                  pad=_nofly_pad_px(NOFLY_PAD)) is not None
        except Exception:
            return False

    return _veto


def _sweep_pick_axis(p, cur, axis):
    """按扫图记录挑下一段方向：当前方向前方已扫过，就改朝空白最多的方向（避免重复扫）"""
    rec = getattr(p, "rec", None)
    if not rec:
        return axis
    try:
        deg, bb, cb = rec.best_heading(cur.x, cur.y, axis, SWEEP_LOOKAHEAD,
                                       veto=_sweep_nofly_veto())
    except Exception:
        return axis
    if cb >= SWEEP_REPICK or bb <= cb + SWEEP_REPICK_GAIN:
        return axis
    log("   ↻ 前方已扫（空白 %.0f%%），改朝 %.0f°（空白 %.0f%%）推进"
        % (cb * 100, deg % 360, min(bb, 1.0) * 100))
    return deg


def _sweep_pick_lane(p, cur, lane):
    """换道方向二选一：优先往还没扫过的一侧"""
    rec = getattr(p, "rec", None)
    if not (SWEEP_LANE_PICK and rec):
        return lane
    try:
        nd, nb = rec.best_lane(cur.x, cur.y, lane, veto=_sweep_nofly_veto())
    except Exception:
        return lane
    if abs(wrap(nd, lane)) > 1.0:
        log("   ↻ 换道改往 %.0f°（该侧空白 %.0f%%）" % (nd % 360, nb * 100))
    return nd


def _sweep_cells(grp):
    """F253：读扫荡轨迹网格 records/sweep_<区域>.json → (grid 米/格, 已扫格集合)。

    结构：{"grid": 40.0, "cells": {"列,行": 时间戳}}，格号 = floor(world / grid)。
    纯本地文件，不依赖任何外部服务，符合老板「内置定位不依赖 AP」的铁律。
    """
    try:
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         "records", "sweep_%s.json" % grp)
        with open(p, encoding="utf-8") as f:
            d = json.load(f)
        g = float(d.get("grid") or 40.0)
        cells = set()
        for k in (d.get("cells") or {}):
            try:
                c, r = str(k).split(",")
                cells.add((int(c), int(r)))
            except Exception:
                continue
        return g, cells
    except Exception:
        return None, set()


# ★ F293（2026-12-16）：覆盖率分子改「黄层口径」缓存。
#   数据源与老板在地图上看到的黄层同一份：marks/explore_live.json → embed_map.live_cells()
#   返回 uint8 512×512，覆盖 8192 画布米 → 每格 16 米。黄层在扫图过程中会持续增长，
#   所以加 3 秒 TTL，既避免每门每帧重算，又能跟上扫图进度。
_LIVE_MASK_CACHE = {}
_LIVE_MASK_TTL = 3.0
_HOOD_LIVE_LOGGED = set()


def _live_mask(grp):
    """F293：取本区「今日黄层」掩膜 → (bool 数组, 每格米数)；拿不到返回 (None, 0.0)。

    ★ 为什么不再用 records/sweep_<区域>.json 的足迹格做分子（老板 2026-12-16 口径）：
      那份是「本轮 40m 足迹」，跨日不清零、跨轮不累积，跟界面上那块黄层不是一回事。
      实测帝那图姆·简易节点：足迹口径 27.5%，黄层口径 100.0%（1963/1963 格），
      结果该门被长期判成最空、反复传送回来原地打转。
    """
    key = str(grp)
    now = time.time()
    c = _LIVE_MASK_CACHE.get(key)
    if c and (now - c[0]) < _LIVE_MASK_TTL:
        return c[1], c[2]
    mask, g_live = None, 0.0
    try:
        import numpy as _np            # noqa: F401  （embed_map 依赖，缺了就整条降级）
        import embed_map as _em
        # F336：只读方必须按文件换版重载，否则整轮拿着启动那刻的黄层当判据
        cv = _em.live_cells(grp, reload=True)
        if cv is not None and getattr(cv, "shape", None):
            mask = cv > 0
            try:
                g_live = float(_em.SIZE) / float(cv.shape[0])
            except Exception:
                g_live = 16.0
    except Exception:
        mask, g_live = None, 0.0
    _LIVE_MASK_CACHE[key] = (now, mask, g_live)
    return mask, g_live


def _tp_xy_flip_on():
    """F282：是否启用 y 轴翻转（正确口径）。环境变量 FLY_TP_FLIP=0 可临时回退对拍。"""
    if not TP_XY_FLIP:
        return False
    try:
        v = str(os.environ.get("FLY_TP_FLIP", "")).strip().lower()
        if v in ("0", "false", "no", "off"):
            return False
    except Exception:
        pass
    return True


def _tp_runxy(t, side=None):
    """F253：取传送点的**运行期世界坐标**（与 live_pos / 扫荡网格同域）。

    ★ 2026-12-12 用真实数据实测校准的结果，别再踩：
      tp_truth.json 每个传送点带三套坐标，域各不相同：
        lng/lat → APbetterMap 世界域，量级几千；和 live_pos.x / records/sweep_*.json
                  的格号（floor(lng/40)）同域 —— xysg 12/12、fls 8/12 都能在扫荡轨迹里查到扫迹；
        px      → 地图像素，量级一两千，另一回事；
        world   → 相对米制域，量级几百、含负数，**与运行期坐标不同域**：
                  拿它去查扫荡格，12/12 个点全落在 0 扫迹上，会永远挑错门（本次已实测）。
      所以优先 lng/lat，只在老数据缺 lng/lat 时才退回 world 兜底。

    ★ F282（2026-12-14，老板「切图前提改成门覆盖判断，别把定位系统搞坏」）：
      **y 轴必须翻转**。运行期世界坐标唯一口径是  x = lng，y = 8192 − lat。
      项目内另外三条链早就按这个写，只有本函数漏了：
        gap_sweep.py::teleports()  「世界坐标唯一口径：世界 x = lng，世界 y = 8192 - lat」
        tour_route.py:355          tps.append((name, lng, 8192.0 - lat, "teleport"))
        embed_map.py:695           「坐标口径与星彩点完全相同（8192 画布，y = 8192 - lat）」
      tp_truth.json 自己的 map_to_px 也是 py = (8192 - lat) * k（狼嚎平原
      lng=3166.317/lat=1916.074 → px=[1583.16, 3137.96]，k=0.5，3137.96=(8192-1916.074)*0.5）。
      真机落地取证（fly_sweep_20261214_073102.log，实际落地 vs 本口径）：
        幽湾白陵 (3858,1038) vs (3866,1065)｜狼嚎平原 (3194,6312) vs (3166,6276)
        沐风小径 (4408,5212) vs (4456,5230)｜唤雷遗迹 (4536,1882) vs (4533,1915)
        残迹深涧 (3992,6262) vs (3979,6230)｜帝那图姆 (2462,2484) vs (2455,2437)
      差 17~55 画布（定位落点噪声级）；旧口径 (lng,lat) 差 2000~6000 画布。
      镜像的实际后果（老板 10:26 现象）：xysg 右下 缘岩山地/风障山坞/倚风林地 三个门的辖区
      被算到约 550 画布外的空处（> 辖区半径 ~310），覆盖率判反 → 反复把人送去错位点，
      UI 覆盖率卡 70% 不涨、也不切图。
      回退：TP_XY_FLIP=False 或环境变量 FLY_TP_FLIP=0 回到旧口径（只留对拍用）。
      ★ 本函数只影响「传送点在画布上的位置解释」，**不碰定位链**（live_pos / 视觉定位 /
        wgrab / F280 停滞哨兵一行未改）。
    """
    side = float(side or TP_CANVAS_SIDE)
    flip = _tp_xy_flip_on()
    for a, b in (("lng", "lat"), ("x", "y")):
        try:
            va, vb = t.get(a), t.get(b)
            if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
                x, y = float(va), float(vb)
                if flip:
                    y = side - y
                return x, y
        except Exception:
            continue
    w = t.get("world")
    if w and len(w) >= 2:
        try:
            # world 是相对米制域（含负数），与画布不同域，不做翻转，原样兜底
            return float(w[0]), float(w[1])
        except Exception:
            pass
    return None



def _pick_unswept_gate(grp, xy=None):
    """F253 进阶：选「未完成扫描区域」的传送点 = 周边已扫格占比最低者优先。

    老板问题：「扫描未完成区域就传送到未完成区域的传送点，这有点复杂，你能不能完成？」
    能，数据是现成的：records/sweep_<区域>.json 记的就是本轮扫过的世界格，
    tp_truth.json 每个传送点带 lng/lat（同域，取法见 _tp_runxy）→ 直接能算「这个门周边扫了多少」。
    实测 xysg 排序：沐风小径 0.3% / 灰石遗迹 3.8% / 倚风林地 6.6% / 残迹深涧 7.6% / … / 狼嚎平原 11.7%，
    会真的挑最空的门，不是常量。
    拿不到轨迹记录就返回 None，上层自动退回「最近传送点」，不会卡死。

    ★ F259（2026-12-13，老板问题 1）：统计改走 _hood_covs()，与分区传送同源，
      并且**禁飞圈内的格不再计入分母** —— 中心蓝漩涡那一片永远扫不到，旧口径把它算作
      「未扫」，于是靠近中心的门（残迹深涧/沐风小径一带）永远被判成“最空”、永远被选中，
      每轮都往中心送一次，正好撞进绕飞圈。剔除后选门才会真的往空地走。
    """
    covs = _hood_covs(grp)
    if not covs:
        log("   前置归位：无扫荡轨迹（records/sweep_%s.json）→ 退回最近传送点" % grp)
        return None
    try:
        log("   前置归位：%d 个传送点周边 %.0fm 覆盖率（已剔除禁飞圈内格），最低 3 个 = %s"
            % (len(covs), PRE_TP_UNSWEPT_R,
               " / ".join("%s %.1f%%" % (n, c * 100) for c, n, _x, _y in covs[:3])))
    except Exception:
        pass
    # ★ F326（老板 2026-12-17「明明有选最少地区的逻辑却没生效」）：
    #   旧版候选池只有 _hood_covs(grp) 的 12 个简易/星脉节点，真机 fls 起手三个候选
    #   覆盖率都 88%+ 全部超目标 → 选谁都等于没选；而 F287 分区传送池里的
    #   幻域兽·阿玛尔蒂亚辖区覆盖率只有 1.83%，压根不在候选里，两套口径各算各的。
    #   补法：候选池并入「可传送 BOSS/幻兽点」(_boss_cands，与 F287 同一个 _tp_seed_pool)，
    #   归位与分区传送从此同一口径；gate_coverage() 的「门 N/12」状态栏口径不变
    #   （BOSS 点不进门覆盖统计，不污染 N/12）。
    _boss_c = []
    try:
        _boss_c = _boss_cands(grp)
    except Exception as _e:
        log("   前置归位：BOSS/幻兽候选不可用（%s）" % _e)
    _all_cands = list(covs) + list(_boss_c)
    if _boss_c:
        try:
            log("   前置归位：候选池并入 %d 个可传送 BOSS/幻兽点，其中最空 = %s %.1f%%"
                "（%d 门 + %d BOSS = %d 候选）"
                % (len(_boss_c), _boss_c[0][1], _boss_c[0][0] * 100,
                   len(covs), len(_boss_c), len(_all_cands)))
        except Exception:
            pass
    # ★ F290-C（2026-12-15 老板「人在飞，只是在已经扫荡的地区绕圈圈」C 项）：
    #   选门判据从「周边已扫占比最低」升级为「离未扫空洞最近」——与 F287 分区传送**同源**，
    #   直接复用 _hole_cells() + _hole_nearest_cv()，不另造一套掩码。
    #   理由：占比口径看的是"这个门周围的圆里扫了多少"，一个大辖区扫了 40% 仍可能
    #   有大片空地在 800m 外，人落地后还得先空跑过去；空洞口径直接问"离最近的
    #   真·未扫格多远"，起手就落在空地边。超过 BLOCK_TP_HOLE_MAX_CV 的门整条剔除
    #   （跟分区传送的处置一致）；空洞表不可用/全被剔除时退回下面的占比口径，不会卡死。
    # ★ F375（2026-12-22 老板「传送和逃脱传送后，都选择门覆盖区孔洞最大的区域。
    #   前提是计算加上刚才做的奇波刷新区，减去每天的覆盖区。最后飞的是当天的，
    #   门覆盖区孔洞最大的奇波刷新未覆盖区域。」）：
    #   起手选门的第一判据从「离未扫空洞最近」再上一级——先用 GAIN
    #   （辖区 ∩ 奇波刷新区R80 ∩ 当天未覆盖）降序，取最大者直接起手。
    #   理由：空洞距离只认"空"，不认"值不值"；祭坛东侧 19 格大洞离所有门都远，
    #   而近处的空地带（扫了也不出货）却总被派单，就是旧判据的结果。
    #   拿不到收益表（qiwo_zone/点位/黄层异常）一律退回下面的 F290-C 空洞口径，不卡死。
    if _qiwo_on():
        _rows, _why = _qiwo_rank(grp, _all_cands)
        if _rows:
            _nm, _gn, _dn, _cv = _rows[0]
            log("   前置归位：F375 收益优先 → 选 %s（辖区奇波刷新未覆盖 %.3f km²，"
                "辖区当天已扫 %.1f%%，候选 %d 门；%s）"
                % (_nm, _gn, _cv, len(_rows), _why))
            return _nm
        log("   前置归位：F375 收益表不可用（%s）→ 退回空洞距离口径" % _why)
    if PRE_TP_HOLE_FIRST and BLOCK_TP_HOLE_FIRST:
        _holes = []
        try:
            _holes = _hole_cells(grp)
        except Exception as _e:
            log("   前置归位：空洞表不可用（%s）→ 退回辖区覆盖率口径" % _e)
        if _holes and len(_holes) >= MM_HOLE_MIN_CELLS:
            _cand = [t for t in _all_cands
                     if not (PRE_TP_COV_GOAL > 0 and t[0] >= PRE_TP_COV_GOAL)]
            _hd = _hole_nearest_cv(_cand, _holes)
            _ok = sorted((d, n) for n, d in _hd.items() if d <= BLOCK_TP_HOLE_MAX_CV)
            if _ok:
                _dd, _dn = _ok[0]
                log("   前置归位：空洞优先 → 选 %s（离最近未扫空洞 %.0f 画布，"
                    "候选 %d 门，超 %.0f 画布已剔除）"
                    % (_dn, _dd, len(_ok), BLOCK_TP_HOLE_MAX_CV))
                return _dn
            log("   前置归位：%d 候选到最近空洞都超 %.0f 画布 → 退回辖区覆盖率口径"
                % (len(_all_cands), BLOCK_TP_HOLE_MAX_CV))
    # 退路口径（F326）：先在「覆盖未达标」的候选里挑最低（含 BOSS/幻兽点），
    # 全都达标才退到「全体最低」。旧版只遍历 covs 且 PRE_TP_COV_GOAL 默认 0，
    # 等于永远落到「全体最低」→ 12 门都 88%+ 时选谁都一样。
    _goal = float(PRE_TP_COV_GOAL or 0.0)
    _below = [t for t in _all_cands if _goal > 0 and t[0] < _goal]
    _wp = _below if _below else _all_cands
    best, best_cov = None, None
    for (cov, name, _x, _y) in _wp:
        if best_cov is None or cov < best_cov:
            best, best_cov = name, cov
    if best:
        log("   前置归位：未扫区域判定 → 选 %s（周边已扫 %.1f%%；%s，候选 %d 个）"
            % (best, (best_cov or 0) * 100,
               "未达目标" if _below else "全部已达标→仍取最低", len(_wp)))
    return best


# ★★ F343（2026-12-19 老板「1.索引，先把这部分改掉，把人物老是空飞，飞向已经扫荡完成的区域
#   问题解决掉。，。」）：
#   根因（真机取证 marks/gate_cover_*.json / boss_cover_*.json，2026-12-19）：
#     辖区覆盖率的分母是「整圆 − 禁飞圈」，把**红线外那 60% 永远飞不到的格**也算进了分母 ——
#     与 F281 早已给界面用的「红线内」口径根本不是一套。于是贴红线的辖区被永久钉在低位：
#       fls  贡多洛镇 52.73%／瀑布湖 53.84%（判"未覆盖"，永远在候选池）
#            BOSS 幻域兽·阿玛尔蒂亚 0.0%／雷冠牦 6.50%
#       xysg 风障山坞 4.68%／缘岩山地 5.47%
#     这些门/BOSS 点每一轮都同时满足「覆盖率最低」（F283）＋「离未扫空洞最近」（F287）两条判据
#     → 反复被选中 → 传送过去落地一看，那片**能飞的早扫完了**，人就在红线边上来回空飞。
#   改法：分母改用官方红线距离场裁切（与 F281 界面口径、gap_sweep F227 补扫口径同一份
#     maps/map_bound_<区域>_1024.npz / embed_map.bound_cells），只统计红线内格。
#   配套：红线内有效格数不足的辖区（整片凸出到红线外、物理不可飞）判「无可飞面积」= 视作已覆盖
#     并**从候选池剔除**；否则它的 0% 会永远排第一（雷冠牦 6.50% 就是靠这条赖在池里空飞）。
#   回退开关：环境变量 FLY_HOOD_BOUND=0 → 整条退回 F259 整圆口径（一个字节不影响老行为）。
_HOOD_BOUND = True
try:
    _v_bound = str(os.environ.get("FLY_HOOD_BOUND", "")).strip().lower()
    if _v_bound in ("0", "false", "no", "off"):
        _HOOD_BOUND = False
except Exception:
    pass
_HOOD_BOUND_MIN_M = 0.0      # 米：红线余量（0=红线内即算可飞；贴硬停带另由 F227 的 45m 管）
_HOOD_BOUND_CACHE = {}       # 区域 -> (参数键, bool 掩膜)：红线距离场是静态数据，进程内缓存即可
_HOOD_BOUND_LOGGED = set()   # 区域：口径日志只打一次，不刷屏
_HOOD_NOPLANE = set()        # "区域|门名"：红线内可飞格数不足 → 无可飞面积
_HOOD_NOPLANE_LOGGED = set()  # 已播报过的「无可飞面积」辖区


def _hood_covs(grp, r_m=None, exclude_nofly=True, tps=None):
    """F259：统计每个传送点「辖区」（半径 r_m 的圆）内已扫格占比。

    返回 [(cov, name, x, y)]，按 cov 升序；缺轨迹/缺传送点为 []。
    ★ 默认剔除禁飞圈内的格：那些格永远扫不到，留作分母会让该辖区覆盖率永远上不去
      （既会把这块永远判成“最空”而反复传送回来，也永远达不到 BLOCK_TP_COV_GOAL）。
    坐标域（F282 更正）：坐标一律走 `_tp_runxy(t)`，它已统一为画布口径 `(lng, 8192-lat)`，
    与 records/sweep_*.json 的格号、禁飞圈画布坐标同域，故可直接做距离比较。
    ⚠ F282 之前这里写的是「lng/lat 与 sweep 格号同域」——错的：`lat` 与 `y` 差一次 y 轴翻折，
    导致每门辖区判在镜像假位置，已扫完的门被判成 0%，是「原地来回传送、不切图」的机器层原因。
    ★ F287：tps 可外部传入（默认仍走 _tp_truth）。分区传送会把「可传送 BOSS/幻兽点」
      并进种子池后传进来，别的调用方（_pick_unswept_gate / 前置归位）行为不变。
    """
    tps = ([t for t in tps if t.get("name") and _tp_runxy(t)] if tps is not None
           else [t for t in _tp_truth(grp) if t.get("name") and _tp_runxy(t)])
    if not tps:
        return []
    g, cells = _sweep_cells(grp)
    # ★ F293（2026-12-16，老板口径）：分子优先取「今日黄层」——与地盘图上那块黄层同一份数据。
    #   黄层可用时按它原生 16m 格统计；拿不到（跨日未落盘/首次运行）才退回旧的 40m 足迹格。
    _mask, _g_live = _live_mask(grp)
    _use_live = (_mask is not None) and (_g_live > 0)
    if _use_live:
        if str(grp) not in _HOOD_LIVE_LOGGED:
            _HOOD_LIVE_LOGGED.add(str(grp))
            log("   覆盖率口径：%s 黄层（%.0f 米/格，与地图黄层同源）" % (grp, _g_live))
    elif not cells or not g:
        return []
    nz = []
    if exclude_nofly and NOFLY_ENABLE and nofly_zone is not None:
        try:
            nz = [(float(z.get("x") or 0.0), float(z.get("y") or 0.0), float(z.get("r") or 0.0))
                  for z in (nofly_zone.zones(grp) or []) if float(z.get("r") or 0.0) > 0]
        except Exception:
            nz = []
    # ★★ F343：红线内掩膜（与 F281 界面覆盖率、gap_sweep F227 补扫同一份官方距离场）。
    #   只在「今日黄层」路径上生效：黄层原生 512×512、每格 16 画布单位，与 bound_cells 的
    #   side/cell 参数严格对齐（实测 fls keep=99670/262144=38.0%，与 F281 登记值一字不差）。
    #   旧 40m 足迹格路径保持原口径（那是跨日不清零的兜底数据，本身不参与红线判定）。
    _keep, _kside = None, 0
    if _use_live and _HOOD_BOUND:
        try:
            import numpy as _np343
            import embed_map as _em343
            _kside = int(_mask.shape[0])
            _ckey = (_kside, float(_g_live), float(_HOOD_BOUND_MIN_M))
            _cc = _HOOD_BOUND_CACHE.get(str(grp))
            if _cc and _cc[0] == _ckey:
                _keep = _cc[1]
            else:
                _kb = _em343.bound_cells(grp, _kside, cell=float(_g_live),
                                         min_m=float(_HOOD_BOUND_MIN_M))
                _keep = (_np343.asarray(_kb) != 0) if _kb is not None else None
                if _keep is not None and int(_keep.shape[0]) != _kside:
                    _keep = None
                _HOOD_BOUND_CACHE[str(grp)] = (_ckey, _keep)
            if str(grp) not in _HOOD_BOUND_LOGGED:
                _HOOD_BOUND_LOGGED.add(str(grp))
                if _keep is None:
                    log("   ⚠ F343 红线分母不可用（%s 拿不到官方红线距离场）→ 退回 F259 整圆口径" % grp)
                else:
                    _nr = int(_np343.count_nonzero(_keep))
                    log("   🚩 F343 覆盖率分母改「红线内」：%s 只统计 %d/%d 格（%.1f%%），"
                        "红线外不可飞格不再进分母"
                        % (grp, _nr, _kside * _kside, 100.0 * _nr / max(1, _kside * _kside)))
        except Exception as _e343:
            _keep = None
            if str(grp) not in _HOOD_BOUND_LOGGED:
                _HOOD_BOUND_LOGGED.add(str(grp))
                log("   ⚠ F343 红线分母异常（%s）→ 退回 F259 整圆口径" % _e343)
    out = []
    # ★F343：本轮该区域的「无可飞面积」判定结果，循环结束后用它整体刷新
    #   _HOOD_NOPLANE —— 只增不减会把辖区永久封在候选池外（黄层后来补上了也不会解封）。
    _np_now = set()
    for t in tps:
        axy = _tp_runxy(t)
        if not axy:
            continue
        gg = _g_live if _use_live else g     # F293：黄层走 16m 原生格，旧口径走 40m 足迹格
        # ★F262：辖区半径既可以是单一数字（米），也可以是 {门名: 米} 的逐门半径表
        try:
            _rm1 = r_m.get(t.get("name")) if isinstance(r_m, dict) else r_m
            rr = max(1, int(round(float(_rm1 or PRE_TP_UNSWEPT_R) / gg)))
        except Exception:
            rr = 10
        try:
            cx = int(math.floor(float(axy[0]) / gg))
            cy = int(math.floor(float(axy[1]) / gg))
        except Exception:
            continue
        tot = done = 0
        _lim_y = (_mask.shape[0] if _use_live else 0)
        _lim_x = (_mask.shape[1] if _use_live else 0)
        for dx in range(-rr, rr + 1):
            for dy in range(-rr, rr + 1):
                if dx * dx + dy * dy > rr * rr:
                    continue
                gx, gy = cx + dx, cy + dy
                if nz:
                    wx, wy = gx * gg + gg * 0.5, gy * gg + gg * 0.5
                    _skip = False
                    for (nx, ny, nr) in nz:
                        if (wx - nx) ** 2 + (wy - ny) ** 2 <= nr * nr:
                            _skip = True
                            break
                    if _skip:
                        continue
                # ★F343：红线外的格**不进分母**（物理飞不到，挂着就是永久欠账，
                #   也正是这些门覆盖率被钉死、反复被选中空飞的机制原因）。
                if _keep is not None:
                    if not (0 <= gy < _kside and 0 <= gx < _kside):
                        continue
                    if not bool(_keep[gy, gx]):
                        continue
                tot += 1
                if _use_live:
                    # 越界一律算未扫（黄层只覆盖 8192×8192 画布）
                    if 0 <= gy < _lim_y and 0 <= gx < _lim_x and bool(_mask[gy, gx]):
                        done += 1
                elif (gx, gy) in cells:
                    done += 1
        if _keep is not None:
            # ★F343：红线内可飞格太少（整片凸出到红线外／贴界物理不可飞）→ 判「无可飞面积」：
            #   覆盖率记 1.0（视作已达覆盖），并登记进 _HOOD_NOPLANE，候选池据此剔除。
            #   不这么做的话它的 0.0% 会永远排第一 —— 雷冠牦 6.50%、幻域兽·阿玛尔蒂亚 0.0%
            #   正是这种辖区，人每次都被送过去，落地一看能飞的都没有，就是"空飞"。
            _need = max(4, int(round(0.03 * math.pi * rr * rr)))
            if tot <= _need:
                _npnow_key = "%s|%s" % (str(grp), t.get("name"))
                _np_now.add(_npnow_key)
                _HOOD_NOPLANE.add(_npnow_key)
                cov = 1.0
            else:
                cov = float(done) / tot
        else:
            cov = (float(done) / tot) if tot else 0.0
        out.append((cov, t.get("name"), float(axy[0]), float(axy[1])))
    out.sort(key=lambda a: a[0])
    # ★F343：用本轮判定整体刷新该区域的 _HOOD_NOPLANE —— 红线内格数已恢复正常的辖区要解封，
    #   否则一次误判就永久退出候选池（黄层后来补上了也不认）。降级（_keep is None）时不动，
    #   保守起见不拿「没判过」当「已解封」。
    if _keep is not None:
        try:
            _np_stale = [k for k in _HOOD_NOPLANE
                         if k.startswith(str(grp) + "|") and k not in _np_now]
            if _np_stale:
                _HOOD_NOPLANE.difference_update(_np_stale)
                _HOOD_NOPLANE_LOGGED.difference_update(_np_stale)
                log("   ♻ F343 无可飞面积封禁解除（红线内格数已恢复，重新纳入候选）：%s"
                    % "、".join(k.split("|", 1)[1] for k in sorted(_np_stale)))
        except Exception:
            pass
    # F343：本轮新判出的「无可飞面积」辖区播报一次（每个区域只报一遍，不刷屏）
    try:
        _np_new = [k for k in _HOOD_NOPLANE
                   if k.startswith(str(grp) + "|") and k not in _HOOD_NOPLANE_LOGGED]
        if _np_new:
            _HOOD_NOPLANE_LOGGED.update(_np_new)
            log("   🚩 F343 无可飞面积辖区（红线内格数不足 → 视作已覆盖、已退出候选池）：%s"
                % "、".join(k.split("|", 1)[1] for k in sorted(_np_new)))
    except Exception:
        pass
    return out


def _tp_hood_rmap(grp, tps=None):
    """每个传送门辖区的半径表 {门名: 画布单位}：取「该门到最近邻门距离的一半」。

    ★F262（2026-12-13 老板「以传送门为分区节点，扫完一个区域用传送门去下一个」）：
      旧版所有门共用固定 BLOCK_TP_HOOD_R=1200 画布(≈307m)。xysg 12 个门最近两门只隔 621 画布
      (≈159m)，1200 画布半径的辖区圆互相大面积重叠 → 每个辖区的分母都掺进邻近区域的地、
      覆盖率永远上不去 45% → "一块扫完再换块"从来不会触发（真机 07:19:43 虽另有 bug，
      但就算修好，固定半径也判不出"这块扫完了"）。
      按最近邻半距切 Voronoi 才是"以传送门为分区节点"的正确口径：相邻辖区刚好不重叠、无空洞。
    半径单位与 _hood_covs 的 r_m 一致（画布），最终除以格边长 g=40 换算成格数。
    """
    _src = tps if tps is not None else _tp_truth(grp)
    tps = []
    try:
        for t in _src:
            xy = _tp_runxy(t)
            if t.get("name") and xy:
                tps.append((str(t.get("name")), float(xy[0]), float(xy[1])))
    except Exception:
        return {}
    if not tps:
        return {}
    mp = {}
    for i, (n, x, y) in enumerate(tps):
        dmin = None
        for j, (n2, x2, y2) in enumerate(tps):
            if i == j:
                continue
            d = math.hypot(x - x2, y - y2)
            if dmin is None or d < dmin:
                dmin = d
        r = (dmin * 0.5) if dmin else BLOCK_TP_HOOD_R
        mp[n] = max(BLOCK_TP_HOOD_MIN_CV, min(BLOCK_TP_HOOD_MAX_CV, float(r)))
    return mp


def _tp_seed_pool(grp):
    """F287：分区传送的候选种子池 = 12 个简易/星脉节点 + 可传送 BOSS·幻兽点。

    老板 2026-12-15 第 2 项：fls 剩余未扫的两大块（东北角阿玛尔蒂亚一带、西南角花林幽境
    西南侧）离最近简易节点分别 572~1297 画布，而离 BOSS 点只 572/710 画布。
    旧目标池只有 _tp_truth 的 teleports（12 个简易节点），东北角永远选不到。
    tp_goto.goto() 自 F244 起已支持 boss_teleports 的「面板点名通道」（panel_btn=传送、
    status=ok），所以直接并入即可，不新造传送链路。
    关掉 BLOCK_TP_HOLE_SEEDS_BOSS 即退回「只有简易节点」的旧池。
    """
    base = [t for t in _tp_truth(grp) if t.get("name")]
    if not BLOCK_TP_HOLE_SEEDS_BOSS:
        return base
    extra = []
    try:
        tt = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                         "marks", "tp_truth.json"), encoding="utf-8"))
        bs = ((tt.get("maps", {}) or {}).get(grp, {}) or {}).get("boss_teleports", []) or []
    except Exception:
        bs = []
    have = set(str(t.get("name")) for t in base)
    for b in bs:
        nm = b.get("name")
        if not nm or str(nm) in have:
            continue
        # 只收「能传送」的：status 缺省按 ok；panel_btn 若明确写"追踪"则跳过（追不了）
        if (b.get("status") or "ok") != "ok":
            continue
        if (b.get("panel_btn") or "传送") not in ("传送", "tp", "teleport"):
            continue
        if not _tp_runxy(b):
            continue
        _b = dict(b)
        _b["_seed_boss"] = True
        extra.append(_b)
    return base + extra


def _boss_cands(grp):
    """F287：把「可传送 BOSS/幻兽点」也算成候选块，结构跟 _hood_covs 一样 (cov,name,x,y)。

    ★ 为什么不直接塞进 _hood_covs 主池：gate_coverage() 的门覆盖口径是老板定的
      「当前地图上 12 个传送门覆盖几个」，写进 marks/gate_cover_<区域>.json 给状态栏显示
      「门 N/12」。把 BOSS 掺进去会变成 N/16，口径就被弄脏了。所以 BOSS 只作**候选**，
      不参与门覆盖统计，各自独立评估。
    辖区半径取「BOSS 点之间的最近邻半距」，clamp 到 [350,1400] 画布（≈90~359m）。
    """
    if not BLOCK_TP_HOLE_SEEDS_BOSS:
        return []
    seeds = [t for t in _tp_seed_pool(grp) if t.get("_seed_boss")]
    if not seeds:
        return []
    try:
        _r = _tp_hood_rmap(grp, tps=seeds)
        return [(float(c), str(n), float(x), float(y))
                for (c, n, x, y) in _hood_covs(grp, r_m=(_r or BLOCK_TP_HOOD_R), tps=seeds)]
    except Exception:
        return []


_HOLE_CACHE = {}

# ==================== F375：门辖区「奇波刷新未覆盖面积」收益表 ====================
_QIWO_CACHE = {}          # grp -> (ts, gains dict, 说明串)


def _qiwo_on():
    """F375 总开关：常量 QIWO_ON + 环境变量 FLY_QIWO=0 双控。"""
    if not QIWO_ON:
        return False
    try:
        return str(os.environ.get("FLY_QIWO", "1")).strip() not in ("0", "false", "False", "no")
    except Exception:
        return True


def _qiwo_gains(grp, cands, force=False):
    """F375：给候选门算「辖区 · 奇波刷新区 · 当天未覆盖」收益 → (dict, 说明串)。

    老板口径（2026-12-22）：
        GAIN = 门辖区(366m)内 · 奇波刷新区(R80) · 当天未覆盖面积，单位 km²
        即「加上奇波刷新区、减去每天的覆盖区」，最后飞的就是这块面积最大的门。
        "每天的覆盖区"= 今日黄层，04:00 日切清空（橙色有效覆盖区 / 黄色无效覆盖区同步清零），
        口径由 embed_map.live_cells() 负责，本函数不自己读时间戳。

    cands : [(name, x, y), ...] 或 _hood_covs 的 (cov, name, x, y) 四元组，均可。
    返回  : (dict {name: dict(gain,zone,hood,cov,cov_pct,dens,...)}, 说明串)
            不可用时 (None, 原因)，调用方退回 F287/F290 空洞距离口径，不抛异常。
    缓存  : QIWO_TTL 秒（黄层每 5s 落盘，避免每段重算）。
    """
    if not _qiwo_on():
        return None, "QIWO_ON=False（F375 已关闭）"
    key = str(grp)
    if not force:
        c = _QIWO_CACHE.get(key)
        if c and (time.time() - c[0]) <= QIWO_TTL:
            return c[1], c[2]
    try:
        import qiwo_zone as _qz
    except Exception as _e:
        return None, "qiwo_zone 不可用（%s）" % _e
    gates, seen = [], set()
    for t in (cands or []):
        try:
            if len(t) >= 4:
                nm, x, y = str(t[1]), float(t[2]), float(t[3])
            else:
                nm, x, y = str(t[0]), float(t[1]), float(t[2])
        except Exception:
            continue
        if nm in seen:
            continue
        seen.add(nm)
        gates.append((nm, x, y))
    if not gates:
        return None, "无候选门"
    try:
        gains, why = _qz.hood_gain(grp, gates, None, r_m=QIWO_R_M, hood_cv=QIWO_HOOD_CV)
    except Exception as _e:
        return None, "qiwo_zone 核算异常（%s）" % _e
    if not gains:
        return None, why or "收益表为空"
    _QIWO_CACHE[key] = (time.time(), gains, why)
    return gains, why


def _qiwo_rank(grp, cands, skip=None, min_km2=None, force=False, dry_log=None):
    """F375：候选门按 GAIN 降序排名 → (rows, 说明串)。

    rows = [(name, gain_km2, dens, cov_pct), ...]，已剔除 GAIN < min_km2 的门。
    skip : 当前所站门名（逃脱传送时不能原地打转）。
    """
    _mn = QIWO_MIN_KM2 if min_km2 is None else float(min_km2)
    gains, why = _qiwo_gains(grp, cands, force=force)
    if not gains:
        return [], why
    try:
        import qiwo_zone as _qz
        rows = _qz.rank(gates=[], gains=gains, skip=skip, min_km2=_mn)
    except Exception as _e:
        return [], "排名异常（%s）" % _e
    if dry_log:
        try:
            dry_log("   F375 收益榜（辖区 · 奇波刷新区R%.0fm · 当天未覆盖，%s）"
                    % (QIWO_R_M, why))
            for nm, gn, dn, cv in rows[:5]:
                dry_log("      %-22s GAIN %.3f km²  辖区已扫 %.1f%%  密度 %.3f"
                        % (nm, gn, cv, dn))
        except Exception:
            pass
    return rows, why


def _hole_cells(grp, force=False):
    """F287：本区「今日黄层」里尚未扫到的 256m 大格 [(wx, wy, fill, 区块名)]。

    数据源与老板看到的地图黄层同一份（marks/explore_live.json → embed_map.live_cells），
    聚合直接复用 gap_sweep.unswept_cells —— 它已内建三道剔除：
      · 官方红线距离场 < 45m 的格（飞过去必撞界，F227 实测 8 格只成 3 格）；
      · 禁飞区圈内/跨圈格（F239，xysg 中心蓝漩涡）；
      · AP 区域轮廓（outline）外的格。
    所以这里拿到的就是"真能飞、真没扫"的缺口，不会再派到红线外白飞。
    拿不到黄层（跨日未落盘/首次运行）返回 []，上层自动退回旧评分，不会卡死。
    """
    if not force:
        _c = _HOLE_CACHE.get(str(grp))
        if _c and (time.time() - _c[0]) < BLOCK_TP_HOLE_TTL:
            return _c[1]
    cells = []
    try:
        import numpy as _np
        import embed_map as _em
        import gap_sweep as _gs
        cv = _em.live_cells(grp, reload=True)   # F336：按文件换版重载
        if cv is not None:
            painted = _np.zeros(cv.shape, dtype=bool)
            painted[cv > 0] = True
            cells = _gs.unswept_cells(painted, grp, cell_m=BLOCK_TP_HOLE_CELL_M,
                                      thresh=BLOCK_TP_HOLE_THRESH) or []
            # ★ F375（2026-12-22 老板「最后飞的是当天的，门覆盖区孔洞最大的
            #   奇波刷新未覆盖区域」）：在空洞出口按「奇波刷新区占比」再过一遍，
            #   占比 < QIWO_HOLE_MIN 的格子（红线上没几个奇波点 = 扫了也不出货）
            #   直接剔掉，不再当作派单目标。数据不可用则原样放行，行为等同 F287。
            if cells and _qiwo_on():
                try:
                    import qiwo_zone as _qz
                    _cg = max(1, int(round(float(BLOCK_TP_HOLE_CELL_M) / float(_gs.CELL))))
                    _pur = _qz.hole_purity(grp, cells, cell_cv=_cg * float(_gs.CELL))
                    if _pur is not None and len(_pur) == len(cells):
                        _keep = [c for c, p in zip(cells, _pur)
                                 if float(p) >= float(QIWO_HOLE_MIN)]
                        _drop = len(cells) - len(_keep)
                        if _drop:
                            log("   🚩 F375 空洞产值过滤：%d 个未扫大格中，%d 个奇波刷新"
                                "占比 <%.0f%%（扫了不出货）→ 剔除，剩 %d 个真收益洞"
                                % (len(cells), _drop, QIWO_HOLE_MIN * 100.0, len(_keep)))
                        cells = _keep
                except Exception as _e2:
                    log("   ⚠ F375 空洞产值过滤异常（%s）→ 空洞表原样放行" % _e2)
            # ★ F381-B（老板 2026-12-22「如果遇到边界干扰，这个区域的边界范围缩小掉，
            #   要边界生效，但是不能成为干扰判定的 bug」）：边界内缩。
            #   未扫大格的原口径只剔「距红线 <45m」，45~HOLE_SHRINK_M 这一圈贴界格照样
            #   进空洞表，成了"飞过去必撞界"的吸引目标（F378 贴界 6 次、凸点滞留 1 次、
            #   传送脱困 4 次都是被这种贴界洞拽出来的）。这里把**参与选向/吸引直飞的
            #   边界带宽**内缩到 HOLE_SHRINK_M；红线拦截参数（BOUND_MARGIN/BOUND_STOP/
            #   HARD 判界、贴界收手、反向直退、沿边滑行）一个都没动 → 边界照样生效。
            if cells and HOLE_SHRINK_ON:
                try:
                    import map_bound as _mb
                    _B = _mb.get(grp)
                    if _B is not None:
                        _keep2 = []
                        for _c in cells:
                            _dd = _B.dist_at(float(_c[0]), float(_c[1]))
                            if _dd is None or float(_dd) >= HOLE_SHRINK_M:
                                _keep2.append(_c)
                        _drop2 = len(cells) - len(_keep2)
                        if _drop2 > 0:
                            log("   🧱 F381 边界内缩：%d 个未扫大格距红线 <%.0fm（判定内缩带）"
                                "→ 不再参与选向，剩 %d 个洞"
                                % (_drop2, HOLE_SHRINK_M, len(_keep2)))
                        cells = _keep2
                except Exception as _e4:
                    log("   ⚠ F381 边界内缩异常（%s）→ 空洞表原样放行" % _e4)
    except Exception as _e:
        log("   ⚠ F287 空洞表不可用（%s）→ 目标选择退回「辖区覆盖率最低」旧口径" % _e)
        cells = []
    _HOLE_CACHE[str(grp)] = (time.time(), cells)
    return cells


def _hole_nearest_cv(covs, holes):
    """F287：给每个候选点算「到最近未扫大格的画布距离」。

    返回 {名字: 距离}；holes 为空时返回 {}（调用方据此走旧口径）。
    """
    if not holes or not covs:
        return {}
    out = {}
    for _c, _n, _x, _y in covs:
        try:
            out[str(_n)] = min(math.hypot(float(_x) - hx, float(_y) - hy)
                               for hx, hy, _f, _rn in holes)
        except Exception:
            continue
    return out


def _hole_near_xy(x, y, holes):
    """F290-A：点 (x,y) 到「最近未扫大格」的距离与该格坐标 → (d, hx, hy)。

    与 _hole_nearest_cv 同口径（画布域直接比欧氏距离），只是入参从"门"换成
    "任意一点"，给 mm_scan 航段判定用。空洞表为空/全部解析失败返回 (None, None, None)，
    上层据此跳过判定（不因缺数据停扫）。
    """
    best = None
    for hx, hy, _f, _rn in (holes or []):
        try:
            d = math.hypot(float(x) - float(hx), float(y) - float(hy))
        except Exception:
            continue
        if best is None or d < best[0]:
            best = (d, float(hx), float(hy))
    return best if best else (None, None, None)


# ==================== F350-B：脱困选门加权 + 硬闸 ====================
#   老板 2026-12-20：「闸②整图覆盖率 ≥85% 太大了，目测 70% 就开始大量重复」。
#   所以闸②的取值与口径都必须和老板眼睛看到的那个数**完全同源**：
#   看的不是本地 EXplored PNG 的裸占比（explored_pct，含大片海水，永远够不到 70%），
#   而是助手界面状态栏那句「覆盖 X% 红线内」—— embed_map.fraction_detail() 的 valid
#   （黄层 ∩ 有效区 / 有效区，红线外与中心禁飞圈都已从分母摘掉，F281/F343）。
#   直接在本进程里构造 MapSource 会白加载一套底图（内存 + 首帧秒级），所以改成
#   由界面线程（每帧本来就在算这个数）落一份快照到 marks/cov_live.json，这边只读文件。
def _cov_live_pct(grp=None, max_age=None):
    """读界面落盘的当帧覆盖率快照 → (pct 0~100 或 None, 说明)。

    口径与助手状态栏「覆盖 X% 红线内」完全一致（fraction_detail().valid）。
    文件缺失/过期/区域不符一律返回 (None, 原因)：闸②据此判不成立，**不猜、不用旧值**。
    """
    _ma = float(ESCAPE_LIVE_MAX_AGE if max_age is None else max_age)
    _p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "marks", "cov_live.json")
    try:
        with open(_p, encoding="utf-8") as _f:
            _d = json.load(_f)
    except Exception as e:
        return None, "快照读不到（%s）" % (e.__class__.__name__)
    if not isinstance(_d, dict):
        return None, "快照格式不对"
    _rg = str(_d.get("region") or "").strip()
    if grp and _rg and _rg != str(grp):
        return None, "快照是 %s 的（要 %s）" % (_rg, grp)
    _ts = float(_d.get("ts") or 0.0)
    _age = time.time() - _ts if _ts else 1e9
    if _age > _ma:
        return None, "快照过期 %.0fs（上限 %.0fs）" % (_age, _ma)
    try:
        _v = _d.get("valid")
        _v = float(_v) if _v is not None else None
    except Exception:
        _v = None
    if _v is None:
        return None, "快照里没有 valid"
    if _v > 1.5:                      # 兼容界面写 0~100 的写法
        _v = _v / 100.0
    return _v * 100.0, "valid=%.1f%% age=%.0fs src=%s" % (_v * 100.0, _age, _d.get("src") or "-")


def _escape_prefer(grp, near, holes=None, rmap=None, covs=None, dry_log=None):
    """F350-B：脱困时该往哪个门传 —— 三闸全过才给「离未扫空洞最近的门」，否则 None。

    返回门中文名（str）或 None。None 的做法与旧版**完全一样**：按离当前坐标由近到远。
    闸① 门覆盖全（gate_coverage().done）；闸② 整图覆盖率 ≥ ESCAPE_COV_HI；
    闸③ 还有未扫空洞（_hole_cells 非空）。任一闸不过 → 返回 None 并说明原因。
    """
    _log = dry_log or (lambda *_a, **_k: None)
    try:
        if not bool(ESCAPE_HOLE):
            return None
        if str(os.environ.get("FLY_ESCAPE_HOLE", "1")).strip().lower() in (
                "0", "false", "off", "no"):
            return None
        # 闸③：空洞（F287 同源，绝不另写一套判据）
        if holes is None:
            try:
                holes = _hole_cells(grp)
            except Exception as e:
                _log("   F350-B 闸③：空洞表算不出（%s）→ 维持最近门" % e)
                return None
        if not holes:
            _log("   F350-B 闸③ 不过：本图没有未扫大格 → 维持最近门")
            return None
        # 闸②：整图覆盖率高位（与界面同源快照）
        _pct, _wh = _cov_live_pct(grp)
        if _pct is None:
            _log("   F350-B 闸② 不过：%s → 维持最近门" % _wh)
            return None
        if _pct < float(ESCAPE_COV_HI) * 100.0:
            _log("   F350-B 闸② 不过：整图覆盖 %.1f%% < %.0f%% → 维持最近门"
                 % (_pct, ESCAPE_COV_HI * 100.0))
            return None
        # 闸①：门覆盖全
        try:
            _gc = gate_coverage(grp, rmap=rmap, covs=covs, write=False)
        except Exception as e:
            _log("   F350-B 闸①：门覆盖算不出（%s）→ 维持最近门" % e)
            return None
        if not bool((_gc or {}).get("done")):
            _log("   F350-B 闸① 不过：门还有 %d 个辖区没覆盖 → 维持最近门"
                 % len((_gc or {}).get("missing") or []))
            return None
        # 三闸全过：挑离空洞最近的普通门。
        #   门名与坐标一律取真值名册（_tp_truth + _tp_runxy，F282 画布口径），与门覆盖分母同源；
        #   并排除「我此刻站着的那个门」—— 落点就在门附近，它必然是离我最近的那个，
        #   不排掉就会出现「刚扫完这块 → 又传回这块」的原地打转（12-20 14:34 现场）。
        _cur_xy = None
        try:
            if near is not None:
                _cur_xy = (float(near[0]), float(near[1]))
        except Exception:
            _cur_xy = None
        _list = []
        try:
            for _t in (_tp_truth(grp) or []):
                _xy = _tp_runxy(_t)
                if _t.get("name") and _xy:
                    _list.append((str(_t.get("name")), float(_xy[0]), float(_xy[1])))
        except Exception:
            _list = []
        if not _list:
            _log("   F350-B：真值名册里拿不到普通门坐标 → 维持最近门")
            return None
        _skip = None
        if _cur_xy:
            try:
                _skip = min(_list, key=lambda c: math.hypot(c[1] - _cur_xy[0],
                                                           c[2] - _cur_xy[1]))[0]
            except Exception:
                _skip = None
        _cands = [c for c in _list if _skip is None or c[0] != _skip]
        _src = "已剔除当前所站门「%s」" % _skip if _skip else "无当前坐标，全量门"
        if not _cands:
            _cands, _src = _list, "只有当前所站门可用，退回全量"
        # ★ F375（2026-12-22 老板「逃脱传送后…都选择门覆盖区孔洞最大的区域」）：
        #   三闸已过 → 先按 GAIN（辖区 ∩ 奇波刷新区R80 ∩ 当天未覆盖面积）降序，
        #   挑最大的那块直接传，不再按"离空洞最近"（空洞距离不辨产值，
        #   近处"扫了也不出货"的空地会被一直派单，祭坛东侧大洞永远轮不到）。
        #   GAIN 全为 0 / 收益表不可用 → 下面「离未扫空洞最近」原样兜底，行为等同 F350-B。
        if _qiwo_on():
            _rows, _why = _qiwo_rank(grp, _cands, skip=_skip)
            if _rows:
                _qnm, _qgn, _qdn, _qcv = _rows[0]
                _qgx = _qgy = 0.0
                for _c in _list:
                    if _c[0] == _qnm:
                        _qgx, _qgy = _c[1], _c[2]
                        break
                _self_q = ""
                if _cur_xy:
                    _self_q = "，离我 %.0fm" % math.hypot(_qgx - _cur_xy[0],
                                                          _qgy - _cur_xy[1])
                _log("   F375 三闸全过（门覆盖 %d/%d、整图覆盖 %.1f%% ≥ %.0f%%、未扫大格 %d）"
                     "→ 脱困选门「%s」：辖区奇波刷新未覆盖 %.3f km²（辖区当天已扫 %.1f%%，"
                     "候选 %d 门）%s（%s；%s）"
                     % (int((_gc or {}).get("covered") or 0),
                        int((_gc or {}).get("total") or 0),
                        _pct, ESCAPE_COV_HI * 100.0, len(holes),
                        _qnm, _qgn, _qcv, len(_rows), _self_q, _src, _why))
                return _qnm
            _log("   F375 收益表不可用（%s）→ 退回「离未扫空洞最近」口径" % _why)
        _best = None
        for _gnm, _gx, _gy in _cands:
            _d, _hx, _hy = _hole_near_xy(_gx, _gy, holes)
            if _d is None:
                continue
            if _best is None or _d < _best[0]:
                _best = (_d, _gnm, _gx, _gy, _hx, _hy)
        if _best is None:
            _log("   F350-B：门到空洞的距离算不出 → 维持最近门")
            return None
        _dd, _gnm, _gx, _gy, _hx, _hy = _best
        _self_d = ""
        if _cur_xy:
            _self_d = "，离我 %.0fm" % (math.hypot(_gx - _cur_xy[0], _gy - _cur_xy[1]))
        _log("   F350-B 三闸全过（门覆盖 %d/%d、整图覆盖 %.1f%% ≥ %.0f%%、未扫大格 %d）"
             "→ 脱困选门「%s」：离未扫空洞 %.0fm（空洞 %.0f,%.0f）%s（%s）"
             % (int((_gc or {}).get("covered") or 0), int((_gc or {}).get("total") or 0),
                _pct, ESCAPE_COV_HI * 100.0, len(holes),
                _gnm, _dd, _hx or 0.0, _hy or 0.0, _self_d, _src))
        return _gnm
    except Exception as e:
        _log("   F350-B 异常：%s → 维持最近门" % e)
        return None


def gate_coverage(grp, rmap=None, covs=None, done=None, write=True):
    """F282：判断「当前地图上的传送门是否全被扫图覆盖」。

    ★ 老板口径（2026-12-14 原话）：
      「切图前提改成『当天传送过本图所有传送点 + 每门附近扫一圈』，这不是切图条件，
        而是附加判断；当天传送过本图所有传送点这个要求是为了扫图覆盖率，每门附近扫一圈
        则不是硬性条件 —— 在自然一键扫图下，必然会传送完所有的传送点，并且在传送门附近
        扫一圈。所以都不是切图的条件，而是判断；甚至简单点：当前地图上的传送门是否全被
        扫图覆盖？」
      所以本函数**只回答一个问题**，绝不参与切图判定：
        这张图的传送门，还有几个辖区是空的？
      切图仍然只由界面的 cov_goal（红线内覆盖率）判，本函数一个字节都不写进闸门。

    它的真实用途只有两个：
      ① 决定「还值不值得再分区传送一次」。全部门辖区都被覆盖 → 再传也是重复劳动
         （真机 10:26 就是在狼嚎平原 / 帝那图姆之间来回传、覆盖率卡 70% 不涨），
         此时直接不传、原地拉网补缝。
      ② 把「门覆盖 N/M、未覆盖哪几个」写进日志和 marks/gate_cover_<区域>.json，
         界面状态栏读它显示成「门 9/12」，让人一眼看出「还有成片区域没去过」。

    口径与 block_teleport 完全同源：同一份 _tp_hood_rmap 逐门辖区半径 + 同一份 _hood_covs
    （已剔禁飞圈、已按 F282 正确的 (lng, 8192-lat) 取门位置）。

    参数：
      rmap  逐门辖区半径表 {门名: 画布}，不传就现算（_tp_hood_rmap）
      covs  现成的 _hood_covs 结果，不传就现算（省一次统计）
      done  覆盖阈值，默认 GATE_COV_DONE
      write 是否落盘 marks/gate_cover_<区域>.json

    返回 dict：
      {"region","total","covered","missing":[[name,cov]...],"detail":[[name,cov]...],"done":阈值}
      取不到门表 / 没有扫荡轨迹时 total=0（调用方按「判不了」处理，绝不影响既有逻辑）。
    """
    _done = float(GATE_COV_DONE if done is None else done)
    out = {"region": str(grp or ""), "total": 0, "covered": 0,
           "missing": [], "detail": [], "done": _done,
           "ts": time.time(), "flip": bool(_tp_xy_flip_on())}
    try:
        if covs is None:
            _rmap = rmap if rmap is not None else _tp_hood_rmap(grp)
            covs = _hood_covs(grp, r_m=(_rmap or BLOCK_TP_HOOD_R))
    except Exception:
        covs = []
    if not covs:
        return out
    detail, missing = [], []
    for (_c, _n, _x, _y) in covs:
        detail.append([str(_n), round(float(_c), 4)])
        if float(_c) < _done:
            missing.append([str(_n), round(float(_c), 4)])
    missing.sort(key=lambda a: a[1])
    out["total"] = len(detail)
    out["covered"] = len(detail) - len(missing)
    out["missing"] = missing
    out["detail"] = detail
    if write:
        _gate_cover_write(out)
    return out


_GATE_COVER_WRITE_T = {}


def _gate_cover_write(doc, min_gap=60.0):
    """F282：把 gate_coverage 结果落盘给界面状态栏（marks/gate_cover_<区域>.json）。

    只写观测数据，不参与任何判定；同一区域 60s 内不重复写（段间调用很密）。
    """
    try:
        _rg = str(doc.get("region") or "")
        if not _rg:
            return
        _now = time.time()
        if _now - float(_GATE_COVER_WRITE_T.get(_rg) or 0.0) < min_gap:
            return
        _GATE_COVER_WRITE_T[_rg] = _now
        _d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "marks")
        if not os.path.isdir(_d):
            os.makedirs(_d)
        _p = os.path.join(_d, "gate_cover_%s.json" % _rg)
        _tmp = _p + ".tmp"
        with open(_tmp, "w", encoding="utf-8") as _f:
            json.dump(doc, _f, ensure_ascii=False, indent=1)
        os.replace(_tmp, _p)
    except Exception:
        pass


def boss_coverage(grp, done=None, write=True):
    """F334：BOSS/幻兽「可传送点」辖区覆盖体检（只读，只报数，不参与任何判定）。

    ★ 老板口径（2026-12-18）：
      「门覆盖是体检单，之前就有的算法之前怎么运行就怎么运行，没出错就不改」
      「BOSS/幻兽点单列，别混进『门 N/12』」
    所以本函数**不碰 gate_coverage() 一个字节**：分母仍是 12 个传送门，阈值仍是同一个
    GATE_COV_DONE，落盘仍是 marks/gate_cover_<区域>.json。BOSS/幻兽点另开一份体检单
    marks/boss_cover_<区域>.json，界面单列成「BOSS 2/4」，两边互不污染。

    口径与 _boss_cands() 完全同源（同一份 _tp_hood_rmap 逐点辖区半径 + 同一份 _hood_covs，
    已剔禁飞圈），并且只在 BLOCK_TP_HOLE_SEEDS_BOSS 打开时才有候选——与 F287 分区传送
    用的候选池是同一批点，不会出现「选门去得到、体检单里没有」的两套账。

    参数：
      done  覆盖阈值，默认 GATE_COV_DONE（不另立阈值）
      write 是否落盘 marks/boss_cover_<区域>.json

    返回 dict：
      {"region","kind":"boss","total","covered","missing":[[name,cov]...],
       "detail":[[name,cov]...],"done":阈值,"ts":时间戳}
      没有可传送 BOSS/幻兽点、或没有扫荡轨迹时 total=0，调用方按「判不了/不显示」处理。
    """
    _done = float(GATE_COV_DONE if done is None else done)
    out = {"region": str(grp or ""), "kind": "boss", "total": 0, "covered": 0,
           "missing": [], "detail": [], "done": _done, "ts": time.time()}
    try:
        covs = _boss_cands(grp)
    except Exception:
        covs = []
    if not covs:
        return out
    detail, missing = [], []
    for (_c, _n, _x, _y) in covs:
        detail.append([str(_n), round(float(_c), 4)])
        if float(_c) < _done:
            missing.append([str(_n), round(float(_c), 4)])
    missing.sort(key=lambda a: a[1])
    out["total"] = len(detail)
    out["covered"] = len(detail) - len(missing)
    out["missing"] = missing
    out["detail"] = detail
    if write:
        _boss_cover_write(out)
    return out


_BOSS_COVER_WRITE_T = {}


def _boss_cover_write(doc, min_gap=60.0):
    """F334：把 boss_coverage 结果落盘给界面状态栏（marks/boss_cover_<区域>.json）。

    与 _gate_cover_write 同结构、同 60s 节流，唯一区别是文件名与 kind 字段 ——
    **不写进 gate_cover_<区域>.json**，否则「门 N/12」那份会被 BOSS 数污染。
    """
    try:
        _rg = str(doc.get("region") or "")
        if not _rg:
            return
        _now = time.time()
        if _now - float(_BOSS_COVER_WRITE_T.get(_rg) or 0.0) < min_gap:
            return
        _BOSS_COVER_WRITE_T[_rg] = _now
        _d = os.path.join(os.path.dirname(os.path.abspath(__file__)), "marks")
        if not os.path.isdir(_d):
            os.makedirs(_d)
        _p = os.path.join(_d, "boss_cover_%s.json" % _rg)
        _tmp = _p + ".tmp"
        with open(_tmp, "w", encoding="utf-8") as _f:
            json.dump(doc, _f, ensure_ascii=False, indent=1)
        os.replace(_tmp, _p)
    except Exception:
        pass


def _boss_cover_line(doc):
    """F334：把 boss_coverage 结果拼成一行给日志（与 _gate_cover_line 同风格、独立文案）。"""
    try:
        _tot = int(doc.get("total") or 0)
        if not _tot:
            return "BOSS/幻兽点覆盖判断：无可传送点或判不出（不影响任何流程）"
        _cov = int(doc.get("covered") or 0)
        _s = "BOSS/幻兽点覆盖判断：%d/%d 个可传送点辖区已被扫图覆盖（≥%.0f%%）" % (
            _cov, _tot, float(doc.get("done") or 0.0) * 100.0)
        _miss = doc.get("missing") or []
        if not _miss:
            return _s + "｜全部覆盖"
        _s += "｜未覆盖：" + "、".join("%s %.1f%%" % (n, float(c) * 100.0) for n, c in _miss[:5])
        if len(_miss) > 5:
            _s += " 等 %d 个" % len(_miss)
        return _s
    except Exception:
        return "BOSS/幻兽点覆盖判断：判不出（不影响任何流程）"


def _gate_cover_line(doc):
    """F282：把 gate_coverage 结果拼成一行给日志/界面（附加判断，不阻断任何流程）。"""
    try:
        if not doc or not doc.get("total"):
            return "门覆盖：判不出（缺门表或本场无扫荡轨迹）"
        _miss = doc.get("missing") or []
        _s = "门覆盖判断：%d/%d 个传送门辖区已被扫图覆盖（≥%.0f%%）" % (
            int(doc.get("covered") or 0), int(doc.get("total") or 0),
            float(doc.get("done") or 0.0) * 100.0)
        if _miss:
            _s += "｜未覆盖：" + "、".join("%s %.1f%%" % (n, c * 100.0) for n, c in _miss[:5])
            if len(_miss) > 5:
                _s += " 等 %d 个" % len(_miss)
        else:
            _s += "｜全部覆盖"
        return _s
    except Exception:
        return "门覆盖：判不出"


def block_teleport(p, cur, seg_in_block, why="分区完成"):
    """F261（老板问题 3）：一块分区扫完 → 主动传送到下一块分区。返回 (是否传了, 建议航向)。

    只在 mm_scan_run 的段间调用，不自行按键飞；落地处置沿用 F253 的 _tp_relocate_scan +
    前置传送同一套 after_tp_lift / 视角基准，保证传送后不是“贴地起手”。
    """
    global _BLOCK_TP_T
    if not BLOCK_TP:
        return False, None
    if cur is None:
        try:
            cur = read_pos()
        except Exception:
            cur = None
    if cur is None:
        return False, None
    now = time.time()
    if _BLOCK_TP_T and (now - _BLOCK_TP_T) < BLOCK_TP_COOL:
        return False, None
    # ★F262 修复①：_reloc_region() 返回的是 **dict**（可带 "group"），旧版直接把 dict 当区域组
    #   喂给 _hood_covs → _tp_truth(dict) 取不到门表 → 返回空 → 真机 07:19:43 那句
    #   「可用传送点不足 2 个（或本场无扫荡轨迹）」。必须先取 group，并把 tc-xxx 组码反查成 xysg。
    _rg = _reloc_region()
    if not _rg:
        return False, None
    _grp = (_rg.get("group") if isinstance(_rg, dict) else _rg) or None
    if _grp and str(_grp).startswith("tc-"):
        try:
            import region_map as _rm
            for _k, _v in (_rm.REGION_GROUPS or {}).items():
                if _v == _grp:
                    _grp = _k
                    break
        except Exception:
            pass
    if not _grp:
        return False, None
    # ★★ F286（2026-12-15 老板第 2 项「40% 后融冬湖那片开始重复扫图，第一张图修好了第二张还有」）：
    #   到访/停滞账本的 key 以前写成 `"%s|%s" % (_rg, 门名)`，而 `_rg` 是 **dict**
    #   （_reloc_region() 返回带 group/坐标的动态字典），str(dict) 每次内容都不同 →
    #     · 读：`_HOOD_STALL.get(key)` 永远取不到上一次记录 → 停滞保护形同不存在；
    #     · 写：每次都是新 key → 日志"到访登记：XX 第 1 次"永远显示第 1 次（04:21/04:29/04:53
    #       三次进丰饶谷地全是"第 1 次"，真机日志可查）。
    #   于是"辖区覆盖率最低优先"（F283）就变成死循环：丰饶谷地这类小辖区覆盖率永远最低
    #   （半径仅 ≈90m，扫不到就是 3.5%），于是每次段数用尽都被它选中，反复传送到同一片 ——
    #   这就是第二张图 40% 之后"在同一片来回重复扫"的根因。key 统一改用稳定组名。
    _stall_rg = str(_grp)
    # ★F262 修复②：辖区半径逐门算（最近邻半距），不再全门共用 1200 画布
    _rmap = _tp_hood_rmap(_grp)
    covs = _hood_covs(_grp, r_m=(_rmap or BLOCK_TP_HOOD_R))
    # ★★ F287：本区还剩哪些「真能飞、真没扫」的 256m 空洞（今日黄层 live_cells + gap_sweep 口径，
    #   已剔红线 45m 内 / 禁飞圈 / 轮廓外）。取不到就退回旧评分，不影响老逻辑。
    _holes = _hole_cells(_grp) if BLOCK_TP_HOLE_FIRST else []
    if len(covs) < 2:
        log("   🚩 分区传送：可用传送点不足 2 个（%s 门表 %d 个／有扫荡轨迹 %s）→ 不传送，继续原地拉网"
            % (_grp, len(_rmap or {}), bool(_sweep_cells(_grp)[1])))
        return False, None
    # 当前在哪个辖区
    # ★F355（2026-12-20 老板「A（零风险，只加日志）：block_teleport 打印时带上本块名 + 距该门距离
    #   + 占辖区半径比例，一眼分清是几何最近还是真在辖区里；人物快速移动的，一下子就过界了」）：
    #   这里**只多记一个 cur_d（最近邻距离）供日志用**，选块/换块判据一行不动。
    cur_name, cur_cov, cur_d = None, None, None
    try:
        dmin = None
        for (_c, _n, _x, _y) in covs:
            _d = math.hypot(cur.x - _x, cur.y - _y)
            if dmin is None or _d < dmin:
                dmin, cur_name = _d, _n
        cur_d = dmin
        for (_c, _n, _x, _y) in covs:
            if _n == cur_name:
                cur_cov = _c
                break
    except Exception:
        cur_name, cur_cov, cur_d = None, None, None
    # 换块判据
    _done_cov = (cur_cov is not None and cur_cov >= BLOCK_TP_COV_GOAL and seg_in_block >= BLOCK_TP_MIN_LEGS)
    _done_legs = seg_in_block >= BLOCK_TP_LEGS
    if not (_done_cov or _done_legs):
        return False, None
    # ★★ F282（2026-12-14 老板「门覆盖是判断，不是切图条件；别把定位系统搞坏」）：
    #   「当前地图上的传送门是否全被扫图覆盖」——这里是它唯一的用法：决定还值不值得再传。
    #   旧版 `_pool = _under or _cand` 的兜底是重复传送的元凶：当所有辖区都 ≥ BLOCK_TP_COV_GOAL
    #   时 _under 为空，兜底就退成「最近的那个辖区」——哪怕它早就扫完了。真机 10:26 日志
    #   「下一块 帝那图姆·简易节点（已扫41.7%）」之后又反复回到 狼嚎平原，就是这个兜底造成的
    #   空转；而覆盖率卡在 70% 不涨的真正原因是门坐标 y 未翻转（见 _tp_runxy 的 F282 注释），
    #   人每次都被送到镜像错位点。
    _gc = gate_coverage(_grp, rmap=_rmap, covs=covs)
    _gc_line = _gate_cover_line(_gc)
    log("   🚩 " + _gc_line)
    # ★ F334（2026-12-18 老板「门覆盖不动，BOSS/幻兽点单列」）：
    #   门覆盖结果原样用（_miss_names 照旧只来自 12 个传送门），这里另出一份只读体检单，
    #   落盘 marks/boss_cover_<区域>.json 供状态栏显示「BOSS 2/4」。
    #   它**不进 _miss_names、不进 _pool、不影响本函数任何返回**，纯粹报数。
    try:
        log("   🚩 " + _boss_cover_line(boss_coverage(_grp)))
    except Exception:
        pass
    _miss_names = [str(n) for n, _c in (_gc.get("missing") or [])]
    # ★F287：全门覆盖也不再无条件早退 —— 门辖区的「圆内」只是局部口径。
    #   实测 83.9% 时 12 门辖区圆内已扫 98.91%（全门覆盖判定成立），但圆外 62775 格里
    #   还有 15630 格（75.1%）没扫，两大块分别在东北角/西南角。旧逻辑在这里直接
    #   "不传送、原地拉网补缝"，人就在原地磨那点边角，空洞永远去不到。
    #   现在改为：门全覆盖但黄层还有空洞 → 继续往下走（候选会带上 BOSS 点）。
    if _gc.get("total") and not _miss_names and not _holes:
        log("   🚩 %s → 全部门辖区都已被扫图覆盖 → 没有值得再去的门，不传送，原地拉网补缝"
            "（门覆盖只是判断，不影响切图；切图仍按红线内覆盖率 cov_goal）" % why)
        return False, None
    # 目标：只去「辖区还没被覆盖」的门。
    #   ★ F282：不再用「最近辖区」兜底 —— 已覆盖的门去了也是白飞；
    #     去掉了 BLOCK_TP_COV_GOAL(0.45) 这层旧筛选，统一用门覆盖阈值 GATE_COV_DONE，
    #     保证「目标门」与「门覆盖判断」是同一套口径，不会出现「判它已覆盖还要去」。
    # ★F343：红线内无可飞面积的辖区直接剔除 —— 它们覆盖率为 1.0，本就进不了 _miss_names，
    #   但 BOSS 候选是「独立评估、不受 _miss_names 限制」并入的，必须在并入处也挡住，
    #   否则幻域兽·阿玛尔蒂亚 / 雷冠牦 这类整片不可飞的辖国会一路走到候选池里继续引人空飞。
    def _np_ok(_n):
        try:
            return ("%s|%s" % (_stall_rg, _n)) not in _HOOD_NOPLANE
        except Exception:
            return True
    _pool = [c for c in covs
             if c[1] != cur_name and str(c[1]) in _miss_names and _np_ok(str(c[1]))]
    # ★F287：并进「可传送 BOSS/幻兽点」候选（独立评估，不受门覆盖 _miss_names 限制）。
    #   东北角幻域兽·阿玛尔蒂亚/雷冠牦、西南角一带离最近简易节点 570~1300 画布，
    #   只靠 12 个简易节点永远选不到那片。
    # ★F353（2026-12-20 老板「A：满覆盖率辖区不再被 BOSS/幻兽候选选回去」）：
    #   病根：BOSS/幻兽点是「独立评估、不受 _miss_names（门覆盖）限制」并入的，旧版并入处只挡了
    #   「无飞面积」(_np_ok)，覆盖率完全不看 → 森彩灵蝶 88.3%、门 12/12、点 5/5 全满，
    #   仍被 F287「离未扫空洞最近」选回来，人又飞回已经扫满的辖区空飞。
    #   修法：并入处补一道与门候选同源的覆盖闸，覆盖率 ≥ GATE_COV_DONE 就不再当候选。
    #   兜底：全区都满时由下面 F343 的两级放开保底，不会出现「一个候选都没有 → 原地磨」。
    _boss_skip = 0
    try:
        for _bc in _boss_cands(_grp):
            if str(_bc[1]) == str(cur_name):
                continue
            if not _np_ok(str(_bc[1])):
                continue
            if float(_bc[0] or 0.0) >= GATE_COV_DONE:
                _boss_skip += 1
                continue
            if all(str(_bc[1]) != str(_x[1]) for _x in _pool):
                _pool.append(_bc)
        if _boss_skip:
            log("   🚩 F353 BOSS/幻兽候选剔除 %d 个已扫满辖区（覆盖 ≥ %.0f%%）→ 不再当下一块"
                % (_boss_skip, 100 * GATE_COV_DONE))
    except Exception:
        pass
    # ★F343：改了分母之后会出现「全部门都判已覆盖（_miss_names 空）但黄层确实还有空洞」——
    #   此时候选池只剩 BOSS 点，若 BOSS 点也被判无可飞面积，池子会空掉，人就「不传送、原地磨」，
    #   等于把空飞换成不飞。所以这里补一条：仍有空洞 → 放开到全部可用辖区按空洞距离挑。
    if not _pool and _holes:
        # ★F353（2026-12-20 老板「A：满覆盖率辖区不再被选回去」）：F343 的兜底是「门覆盖判满但
        #   黄层还有空洞 → 候选不设门限」，旧版直接放开全部辖区，等于把刚被闸掉的满辖区又放回来，
        #   F353 的覆盖闸就白做了。这里分两级：先只放「还没扫满」的辖区；连一个未满的都没有
        #   （全区都扫满）才真放开全部 —— 既保住「还有空洞就一定得飞」，也不白跑满辖区。
        _cool = [c for c in covs
                 if str(c[1]) != str(cur_name) and _np_ok(str(c[1]))
                 and float(c[0] or 0.0) < GATE_COV_DONE]
        _pool = _cool or [c for c in covs if str(c[1]) != str(cur_name) and _np_ok(str(c[1]))]
        if _pool:
            log("   🚩 F343 门覆盖已满但黄层仍有 %d 个未扫大格 → 候选不设门限，"
                "按「离未扫空洞最近」挑（%d 个可选辖区｜其中未扫满 %d 个）"
                % (len(_holes), len(_pool), len(_cool)))
    if not _pool:
        return False, None

    try:
        # ★ F283（老板 2026-12-14「缘岩山脉东北的区域似乎一直不去，在纠结最后 0.5%」）：
        #   选块优先级 = **辖区覆盖率最低优先**，距离只作次要键。
        #   `_hood_covs()` 本来就按覆盖率升序返回，旧版这里又按「距当前最近」重排，
        #   等于把升序结果整个丢掉 —— 真机表现就是「只去离自己最近的那几个门」，
        #   xysg 东北/远端低覆盖辖区（缘岩山地东北 4518 格未扫）永远轮不到，
        #   只能在近处反复磨最后几个百分点，磨到只能靠 F10 停。
        _pool = sorted(_pool, key=lambda c: (round(float(c[0] or 0.0), 4),
                                             math.hypot(cur.x - c[2], cur.y - c[3])))
    except Exception:
        pass
    # ★ F375（2026-12-22 老板「传送和逃脱传送后，都选择门覆盖区孔洞最大的区域…
    #   最后飞的是当天的，门覆盖区孔洞最大的奇波刷新未覆盖区域」）：
    #   分区传送的候选池也改吃收益口径：按 GAIN（辖区 ∩ 奇波刷新区R80 ∩ 当天未覆盖面积）
    #   降序，GAIN≈0 的辖区（扫了也没产值）垫到最后，只在"所有门都没收益"时才轮到它们。
    #   收益榜生效时置 _qiwo_sorted=True，让下面 F287 的空洞距离重排让位（见该段分支）。
    _qiwo_sorted = False
    _qiwo_gain = {}
    try:
        if _qiwo_on():
            _qrows, _qwhy = _qiwo_rank(_grp, _pool)
            if _qrows:
                _qord = {}
                for _i, (_n, _g, _d, _c) in enumerate(_qrows):
                    _qord[str(_n)] = _i
                    _qiwo_gain[str(_n)] = float(_g)
                _in = [c for c in _pool if str(c[1]) in _qord]
                _out = [c for c in _pool if str(c[1]) not in _qord]
                if _in:
                    _in.sort(key=lambda c: _qord[str(c[1])])
                    _pool = _in + _out
                    _qiwo_sorted = True
                    log("   🚩 F375 收益优先：候选按「辖区·奇波刷新区R%.0fm·当天未覆盖面积」降序"
                        " ｜%s"
                        % (QIWO_R_M, "；".join("%s %.3f km²" % (_n, _g)
                                              for _n, _g, _d, _c in _qrows[:4])))
                    if _out:
                        log("      收益≈0（辖区刷新区已扫净/无产值）的 %d 个辖区垫后：%s"
                            % (len(_out), "、".join(str(c[1]) for c in _out[:4])))
            else:
                log("   F375 收益表不可用（%s）→ 沿用 F283/F287 旧口径" % _qwhy)
    except Exception as _e:
        log("   ⚠ F375 收益优先排序异常（%s）→ 沿用 F283/F287 旧口径" % _e)
    # ★★ F287（老板 2026-12-15 第 2 项「82% 后开始重复扫描，还有两块空地没去」）：
    #   F283 的「辖区覆盖率最低优先」在覆盖率高位就失效了：12 门辖区圆内已扫 98.91%，
    #   覆盖率不再变化 → 排序退化成按距离轮询近处几个门（真机 09:16~09:24 反复传送到
    #   贡多洛镇/融冬飞瀑/丰饶谷地，它们辖区里根本没有未扫格），这就是"重复扫描"。
    #   改成：以「该点到最近未扫空洞的画布距离」为主键，辖区覆盖率只作次键。
    #   顺带把「离最近空洞 > BLOCK_TP_HOLE_MAX_CV」的候选整条剔除 —— 从那种门起手，
    #   光飞到空洞就要 300m 以上，中途贴界/被地形拦住，白跑一趟。
    _hole_d = {}
    try:
        if _holes:
            _hole_d = _hole_nearest_cv(_pool, _holes)
            if _qiwo_sorted:
                # ★ F375：收益榜已定序 → 不再按「离空洞距离」重排，也**不剔除离洞超远的门**。
                #   旧口径剔的正是祭坛东侧那类"离所有门都 >1400 画布、但满片奇波刷新区没扫"的
                #   大洞，老板要的「门覆盖区孔洞最大的奇波刷新未覆盖区域」就是它。
                #   空洞距离这里只留着给下面的停滞豁免（_top_hole）和就近判定（F286）用。
                log("   🚩 F375 收益优先已定序 → 跳过 F287 空洞重排 + 超远剔除"
                    "（保留远门的奇波刷新收益块，未扫大格 %d 个仅供停滞豁免参考）"
                    % len(_holes))
            else:
                _far = set(n for n, d in _hole_d.items() if d > BLOCK_TP_HOLE_MAX_CV)
                _near_pool = [c for c in _pool if str(c[1]) not in _far]
                if _hole_d:
                    log("   🚩 F287 空洞表：今日黄层剩 %d 个未扫大格（最近 %s）｜候选 %d 个，"
                        "剔除离洞 >%.0f画布≈%.0fm 的 %d 个"
                        % (len(_holes), "、".join("%s %.0f画布" % (str(n)[:8], d)
                                                  for n, d in sorted(_hole_d.items(),
                                                                     key=lambda a: a[1])[:3]),
                           len(_pool), BLOCK_TP_HOLE_MAX_CV, BLOCK_TP_HOLE_MAX_CV * _m_per_px(),
                           len(_far)))
                if _near_pool:
                    _pool = sorted(_near_pool, key=lambda c: (_hole_d.get(str(c[1]), 1e9),
                                                              round(float(c[0] or 0.0), 4)))
                elif _hole_d:
                    _pool = sorted(_pool, key=lambda c: _hole_d.get(str(c[1]), 1e9))
    except Exception as _e:
        log("   ⚠ F287 空洞优先排序异常（%s）→ 沿用辖区覆盖率最低口径" % _e)
    # ★ F283 停滞保护：辖区覆盖率永远最低 ≠ 值得一直去。地形贴红线的辖区可飞部分扫不上，
    #   覆盖率会永远钉在低值；到访 STALL_VISIT_MAX 次都没涨 STALL_GAIN_MIN 就跳过它。
    try:
        _now = {str(c[1]): float(c[0] or 0.0) for c in covs}
        # ★F287：BOSS 候选不在 covs 里，单独补进覆盖率表（否则停滞账本永远按 0% 比）
        for _c in _pool:
            _now.setdefault(str(_c[1]), float(_c[0] or 0.0))
    except Exception:
        _now = {}
    # ★F287：离未扫空洞最近的 2 个候选豁免"停滞跳过" —— 辖区覆盖率口径只看得到辖区圆内，
    #   圆外的空洞（东北角/西南角）永远不会让辖区覆盖率涨，于是这类门必然被判停滞永久拉黑，
    #   这正是"两块空地一直没去"的机制原因。豁免后它们仍会被选中。
    _top_hole = set()
    try:
        if _hole_d:
            for _t in sorted(_pool, key=lambda c: _hole_d.get(str(c[1]), 1e9))[:2]:
                _top_hole.add(str(_t[1]))
    except Exception:
        _top_hole = set()
    # ★ F375：收益榜前 3 名同样豁免「停滞跳过 / 就近跳过」。
    #   它们未必离得远（收益大≠远），若被 F286 判成"没换片"跳过，等于把最值钱的那片让回去，
    #   F375 就白改了。这里只借 F287 已有的豁免通道，不新增判据。
    try:
        if _qiwo_sorted and _qiwo_gain:
            for _n, _g in sorted(_qiwo_gain.items(), key=lambda a: -a[1])[:3]:
                _top_hole.add(str(_n))
            log("   🚩 F375 收益榜前 3 豁免停滞/就近跳过：%s"
                % "、".join(str(_n) for _n, _g in
                           sorted(_qiwo_gain.items(), key=lambda a: -a[1])[:3]))
    except Exception:
        pass
    try:
        _alive = []
        for _c in _pool:
            # F286：key 用稳定组名（旧版用 dict，永远读不到 → 停滞保护等于没有）
            _rec = _HOOD_STALL.get("%s|%s" % (_stall_rg, _c[1]))
            if (_rec and int(_rec[0]) >= STALL_VISIT_MAX
                    and abs(float(_now.get(str(_c[1]), 0.0)) - float(_rec[1] or 0.0)) < STALL_GAIN_MIN):
                if str(_c[1]) in _top_hole:
                    log("   🚩 停滞辖区 %s 仍保留：它是离未扫空洞最近的 2 个之一（洞 %.0f画布≈%.0fm）"
                        "—— 辖区覆盖率口径看不到圆外空洞，F287 起不再按它拉黑"
                        % (_c[1], _hole_d.get(str(_c[1]), 0.0),
                           _hole_d.get(str(_c[1]), 0.0) * _m_per_px()))
                else:
                    log("   🚩 跳过停滞辖区 %s（已到访 %d 次，覆盖率仍停在 %.1f%% 没涨）→ 换下一个低覆盖门"
                        % (_c[1], int(_rec[0]), 100 * float(_rec[1] or 0.0)))
                    continue
            # F286：跟当前位置太近的门等于"没换片"，只会把人在同一片里来回搬 → 直接跳过。
            #   （40% 后融冬湖/丰饶谷地/护林员之家几门相距仅数百米，旧逻辑会挨个轮一遍）
            try:
                _dh = math.hypot(cur.x - _c[2], cur.y - _c[3])
                # F286：跳过半径必须跟随「该门辖区半径」缩放，不能拿全局固定值切。
                #   fls 门距差异极大（丰饶谷地↔护林员之家仅约 704 画布，最近邻半距半径 352），
                #   若用固定 0.6×BLOCK_TP_HOOD_R(720 画布) 会把这类近距门全部误判成"没换片"，
                #   最后落到"全都判就近 → 不传送"，低覆盖门永远轮不到。
                _rh = None
                try:
                    _rm_ = _rmap or {}
                    _rh = _rm_.get(str(_c[1])) or _rm_.get(_c[1])
                except Exception:
                    _rh = None
                _skip_r = (min(BLOCK_TP_HOOD_R * 0.6, float(_rh) * 0.9)
                           if _rh else BLOCK_TP_HOOD_R * 0.6)
                if _dh < _skip_r:
                    if str(_c[1]) in _top_hole:
                        log("   🚩 就近候选 %s 仍保留（距 %.0f画布，但它离未扫空洞最近 %.0f画布）"
                            % (_c[1], _dh, _hole_d.get(str(_c[1]), 0.0)))
                    else:
                        log("   🚩 跳过就近门 %s（距当前位置 %.0f画布≈%.0fm，已在本辖区 %.0f画布内，去了等于没换片）"
                            % (_c[1], _dh, _dh * _m_per_px(), _skip_r))
                        continue
            except Exception:
                pass
            _alive.append(_c)
        if not _alive:
            # ★F287：全判停滞/就近也不许原地磨 —— 今日黄层还有空洞就强制去最近的那个。
            if BLOCK_TP_HOLE_FIRST and _pool and _hole_d:
                _pool = sorted(_pool, key=lambda c: _hole_d.get(str(c[1]), 1e9))[:1]
                log("   🚩 未覆盖门全判停滞/就近，但今日黄层仍有 %d 个未扫大格 → 强制去离空洞最近的 %s"
                    "（洞 %.0f画布≈%.0fm，辖区已扫 %.1f%%）"
                    % (len(_holes), _pool[0][1], _hole_d.get(str(_pool[0][1]), 0.0),
                       _hole_d.get(str(_pool[0][1]), 0.0) * _m_per_px(),
                       100 * float(_pool[0][0] or 0.0)))
            else:
                log("   🚩 未覆盖门的辖区全都判停滞/就近（到访 %d 次无增长）→ 不传送，原地拉网补缝"
                    "（切图仍按红线内覆盖率 cov_goal）" % STALL_VISIT_MAX)
                return False, None
        else:
            _pool = _alive
    except Exception:
        pass
    target = (_pool[0][1], _pool[0][0])
    _hr = (_rmap or {}).get(target[0]) or BLOCK_TP_HOOD_R
    # ★F355：本块名 + 距该门距离 + 占辖区半径比例（只加日志，不动任何判据）
    #   为什么加：18:09:36 起手落地森彩灵蝶、18:14:10 却报「本块 迹影崖谷·星脉节点 已扫 100.0%
    #   已飞 4 段」——cur_name 是纯几何最近邻（上面的 dmin），不校验半径也不读落地门，
    #   人物飞行 4 段（段3 起 (3452,2292)、段4 起 (3756,1646)）后离迹影崖谷(≈3783,2144)
    #   只有 362/499 画布，于是归属名跳过去；不是二次传送，也不是 F352 的计划门/落地门打架。
    #   这里把「距该门多远」「占该门辖区半径几成」打出来，占比 > 100% 直接标「已出辖区·纯几何最近」，
    #   读日志一眼分清是几何最近还是人真在那个辖区圆里，不必再反算坐标。
    _cd, _chr = None, None
    try:
        _cd = None if cur_d is None else float(cur_d)
    except Exception:
        _cd = None
    try:
        _chr = float((_rmap or {}).get(cur_name) or 0.0) or None
    except Exception:
        _chr = None
    if _cd is None or _chr is None:
        _blk_probe = ("距该门：%s；辖区半径：%s"
                      % ("未知" if _cd is None else "%.0f画布≈%.0fm" % (_cd, _cd * _m_per_px()),
                         "未知" if _chr is None else "%.0f画布≈%.0fm" % (_chr, _chr * _m_per_px())))
    else:
        _cratio = _cd / max(1.0, _chr)
        _blk_probe = ("距该门 %.0f画布≈%.0fm，占辖区半径 %.0f%%%s"
                      % (_cd, _cd * _m_per_px(), 100.0 * _cratio,
                         "（已出辖区·纯几何最近）" if _cratio > 1.0 else "（在辖区半径内）"))
    log("   🚩 %s → 分区分段传送：本块 %s〔%s〕已扫 %.1f%%、已飞 %d 段（%s）"
        "｜下一块 %s（已扫 %.1f%%，辖区 %.0f画布≈%.0fm，未覆盖门 %d 个）"
        % (why, cur_name or "未知", _blk_probe, (cur_cov or 0.0) * 100, seg_in_block,
           ("辖区扫够" if _done_cov else "段数用尽"), target[0], target[1] * 100,
           _hr, _hr * _m_per_px(), len(_miss_names)))
    # ★F352（2026-12-20 老板）：本函数后面要判「_TP_LAND 是不是这一次传送写的」，
    #   先记传送起点时刻；t < 本时刻说明 _TP_LAND 是上一轮残留，不能拿来当本轮落地门名。
    _land_t0 = time.time()
    try:
        ok = _tp_relocate_scan(_rg, log_=log, prefer=target[0], xy=(cur.x, cur.y))
    except Exception as _e:
        log("   ⚠ 分区传送失败（%s）→ 继续原地拉网" % _e)
        # ★F443：失败出口收口。异常路径最脏（可能停在任意一层），必须按界面收口后再继续：
        #   大地图→按 M、菜单→ESC、世界→不按键、判不出→只打日志不按键。
        _tp_fail_settle("分区传送异常", log)
        return False, None
    if not ok:
        log("   ⚠ 分区传送未成功 → 继续原地拉网（不硬传、不连点）")
        # ★F443：失败出口收口。不收口就直接「继续原地拉网」，落图/落面板时
        #   后续拉网按键全打在地图上（表现：一直传送却不飞、人彻底不动）。这里只认界面。
        _tp_fail_settle("分区传送未成功", log)
        return False, None
    _BLOCK_TP_T = time.time()
    # ★ F283：登记这次到访（只统计「传送到该门」的次数与到访瞬间的辖区覆盖率）。
    #   下次同一门若覆盖率涨幅 < STALL_GAIN_MIN 就累计次数，够 STALL_VISIT_MAX 就判停滞跳过；
    #   只要涨够了就重置成 1（说明这趟没白去）。
    # ★F338 冲突点：P0-b 之后"按钮点了就算传成功"，但落地坐标可能还没出来。
    #   到访登记比的是"到访瞬间的辖区覆盖率"，此刻人还没确认落地/辖区未知，
    #   照常登记会把覆盖率差值算成 0 → 该门被误判"去了也白去（停滞）"而永久跳过。
    #   所以没有落地坐标时只更新防连环传送的时间戳，不做到访登记。
    # ★★F352（2026-12-20 老板「明明落地在幽湾白陵 (3858,1038)，17:19:10/17:19:14 的日志却全记成
    #   森彩灵蝶」）：本函数以前一直拿 target[0]（**计划门**）当落地名打印、记账。可是
    #   _tp_relocate_scan 内部有「门没点到就换下一个门」的兜底，真机这次计划是 森彩灵蝶，
    #   实际点到的是 幽湾白陵·简易节点，17:19:08 日志自己也写了「落地 幽湾白陵·简易节点
    #   (3858,1038 h=360)」，紧接着 17:19:10「到访登记：森彩灵蝶」、17:19:14「分区传送完成：
    #   落地于 森彩灵蝶」全错成计划门。
    #   名实不符不只是日志脏：F283 停滞账本 key 也挂在计划门上 → 真落地门永远不被记账，
    #   计划门反而平白累计「到访 N 次没涨覆盖率」→ 几轮后被永久判停滞跳过。
    #   现在统一取 _TP_LAND["gate"]（_tp_relocate_scan 真正点到的那道门），且必须是本轮
    #   更新（t >= _land_t0）才采信；取不到才退回计划门名。
    _land_name = str((_TP_LAND or {}).get("gate") or "")
    if float((_TP_LAND or {}).get("t") or 0.0) < float(_land_t0):
        _land_name = ""
    _land_name = _land_name or str(target[0])
    if _land_name != str(target[0]):
        log("   🚩 实际落地门 = %s（计划 %s）→ 到访/停滞账本按实际落地记账（F352）"
            % (_land_name, target[0]))
    _tp_has_pos = (_TP_LAND or {}).get("pos") is not None
    if not _tp_has_pos:
        log("   ⚠ 分区传送已点到（P0-b）但落地坐标未取到 → 本次不登记到访（避免停滞误判）")
    try:
        if not _tp_has_pos:
            raise _NoVisit
        # F286：key 必须用稳定组名（旧版 `_rg` 是 dict，每次 str 都不同 →
        #   写进去的是新 key、读出来永远空，"第 1 次"永不递增、停滞保护永不触发）
        # ★F352：账本 key / 覆盖率都按**真实落地门**，不按计划门
        _k = "%s|%s" % (_stall_rg, _land_name)
        if _land_name not in (_now or {}):
            # 真实落点辖区覆盖率取不到（不在本轮 covs/BOSS 表里）→ 不登记，
            # 免得按 0% 写进去把人误判成「去了没涨」的停滞门
            log("   ⚠ 实际落地门 %s 不在本轮辖区表 → 本次不登记到访（F352）" % _land_name)
            raise _NoVisit
        _rec = _HOOD_STALL.get(_k) or (0, None)
        _cc = float((_now or {}).get(_land_name, 0.0))
        if _rec[1] is None or abs(_cc - float(_rec[1])) >= STALL_GAIN_MIN:
            _HOOD_STALL[_k] = (1, _cc)
        else:
            _HOOD_STALL[_k] = (int(_rec[0]) + 1, _cc)
        log("   🚩 到访登记：%s 第 %d 次（到访时辖区 %.1f%%，上次 %.1f%%）"
            % (_land_name, int(_HOOD_STALL[_k][0]), 100 * _cc,
               100 * float(_rec[1]) if _rec[1] is not None else -1.0))
    except _NoVisit:
        pass
    except Exception:
        pass
    try:
        time.sleep(PRE_TP_SETTLE)
    except Exception:
        pass
    # 落地处置：抬升 + 视角基准重立（F253 起手传送同一套）
    try:
        p.after_tp_lift("分区传送")
    except Exception:
        pass
    try:
        view_lock_rearm("分区传送")
    except Exception:
        pass
    # 传送后地面高度归零，BOSS 抬升冷却也重算（新位置距离不同，不该被旧冷却挡住）
    try:
        _BOSS_LIFT_T.clear()
    except Exception:
        pass
    _nx = float(AXIS_PREF or 0.0) % 360.0
    log("   🚩 分区传送完成：落地于 %s，高度/视角已重立，起始航向 %.0f°"
        % (_land_name, _nx))
    if _land_name != str(target[0]):
        log("   ⚠ 计划门 %s 与实际落地门 %s 不一致（兜底换门）→ 后续按实际落地门 %s 记账（F352）"
            % (target[0], _land_name, _land_name))
    return True, _nx


def pre_task_reorient(p, why="开扫起手"):
    """F253（老板 2026-12-12）：任务开始前先传送一次，把视角基准重新建立在「游戏强制摆正」之后。

    老板口径：每次开始飞行 / 一键扫荡 / 扫图任务前都要先传送一次修正视角。
    返回 True=已传送并做完落地处置；False=没传（开关关 / 无区域组 / 传送失败）。
    两种情况都不阻断主流程 —— 传不成就沿用当前视角继续飞，比直接退出好。
    """
    if not PRE_TP_ON:
        log("   ⏭ 前置传送归位：关（沿用当前视角）")
        return False
    # ★F431：本轮已熔断 → 不再每次起手都空转 2 次传送尝试，直接沿用当前视角。
    if _PRE_TP_DISABLED[0]:
        log("   ⏭ 前置传送归位（%s）：本轮已熔断（连续 %d 次失败）→ 沿用当前视角，不再尝试传送"
            % (why or "任务起手", _PRE_TP_FAILS[0]))
        return False
    rg = _reloc_region()
    grp = (rg or {}).get("group")
    if not grp:
        log("   ⏭ 前置传送归位：无区域组信息 → 跳过（%s）" % (why or ""))
        return False
    cur = read_pos()
    xy = (cur.x, cur.y) if cur is not None else None
    prefer = None
    if PRE_TP_MODE == "fixed" and PRE_TP_FIXED:
        prefer = PRE_TP_FIXED
    elif PRE_TP_MODE == "unswept":
        prefer = _pick_unswept_gate(grp, xy)
    if not prefer:
        _gc = _gate_ledger() or {}
        if str(_gc.get("zone") or "") == str(grp):
            prefer = _gc.get("node")
    log("   ⇄ 前置传送归位（%s）：模式 %s｜区域 %s｜%s"
        % (why or "任务起手", PRE_TP_MODE, grp,
           ("点名 %s" % prefer) if prefer else ("按当前坐标就近" if xy else "无坐标，按门表顺序")))
    # 传送要点「传送」按钮，先确保游戏窗口在前台且客户区已标定（点击坐标才对得上）。
    try:
        p.focus()
    except Exception as _e:
        log("   前置归位：聚焦窗口失败（继续尝试传送）：%s" % _e)
    try:
        ok = _tp_relocate_scan(rg, log_=log, prefer=prefer, xy=xy)
    except Exception as e:
        log("   ⚠ 前置传送归位异常（不阻断）：%s" % e)
        ok = False
    if not ok:
        # ★F431：失败要记账。开头 2 次失败照旧「沿用当前视角继续」，但连续到
        #   PRE_TP_GIVEUP 次仍失败就本轮熔断 —— 传不成的根因（缺 reg_sift.py 判不出区、
        #   权限不同级点不到传送按钮）不会自己好，一直重试只是每段白花时间。
        _PRE_TP_FAILS[0] += 1
        log("   ⚠ 前置传送归位未完成 → 沿用当前视角继续（不阻断任务）｜连续失败 %d/%d"
            % (_PRE_TP_FAILS[0], PRE_TP_GIVEUP))
        if _PRE_TP_FAILS[0] >= PRE_TP_GIVEUP:
            _PRE_TP_DISABLED[0] = True
            log("   ⛔ 前置传送连续 %d 次失败（%s）→ 本轮停用前置传送，全程沿用当前视角继续扫\n"
                "      先查这两条：① fly_sweep\\reg_sift.py 是否随包发布（缺它判区必失败，"
                "日志会出现 inliers=0 / 跨区前置失败 unknown）；"
                "② 助手与游戏是否同级权限（UIPI 会静默吞掉传送点击）"
                % (_PRE_TP_FAILS[0], why or "任务起手"))
        return False
    _PRE_TP_FAILS[0] = 0        # ★F431：传成功一次即清零，熔断只针对「连续」失败
    time.sleep(PRE_TP_SETTLE)
    # 传送落地后场景全换：强爬升 + 起飞 + 判据复位 + 把「刚被游戏摆正的视角」记为基准。
    # after_tp_lift 内部已经调过 view_lock_rearm，这里只在它异常时补一次。
    try:
        p.after_tp_lift("前置归位")
    except Exception as e:
        log("   前置归位落地处置异常（继续跑）：%s" % e)
        try:
            p.view_lock_rearm("前置归位后")
        except Exception:
            pass
    return True


# ★ F442（2026-12-25 老板「fls 才 71% 定时扫描就结束了，但我设置的是 76%，只有 sysg 到 76%」）：
#   拉网段配额不能被「读不到位置」的空转吃掉。旧写法 `for i in range(legs)` 里失锁分支只
#   `continue`，而 i 由 for 自己 +1 —— 一段都没飞，配额却记了一整段。真机 fls 05:41→09:24
#   主扫长期失锁 2 小时，336 次空转把 400 段配额吃光，日志只写「红线拉网结束：完成 64 段」
#   就收队 → 上层按 71.6% < 76% 判未达标、再去补扫（补扫同样起不来）→ 老板看到的就是
#   「没到 76% 就结束」。现在空转不计配额（legs 补 1），并给连续失锁设熔断，收队日志写明。
MM_LOST_ABORT = 12          # 连续读不到位置达此次数 → 提前收队（本图算没扫完）
MM_LOST_MAX_SKIP = 240      # 单次 run 里失锁空转的补偿总上限（防 insane 长跑）


_TEMP_CLEANED = [False]


def _temp_clean_once(cmd_days=None):
    """F444（2026-12-25 老板）：开扫前清理 temp 旧截图，同一进程只跑一次。

    老板口径：「图片量太大了，运行1年还得了，这种数据保留一天就够」——
    源码版保留 3 天（留数据测试），公开版 1 天。只清 temp（含子目录）里的
    png/jpg，marks（闪光命中证据）、records、logs、output 一律不动。
    """
    if _TEMP_CLEANED[0]:
        return
    days = TEMP_CLEAN_DAYS if cmd_days is None else float(cmd_days)
    if days <= 0 or temp_clean is None:
        _TEMP_CLEANED[0] = True
        return
    _TEMP_CLEANED[0] = True
    try:
        temp_clean.clean(days=days, apply=True, log=log)
    except Exception as _e:
        log("   （旧截图清理异常，跳过：%s）" % _e)


def mm_scan_run(p, legs, leg_m, lane_m, p0=None):
    """红线约束拉网扫图：不依赖外部 outline，靠小地图红线判断"到边了"。
    每段：沿 axis 直飞，红线贴边或满段即收；然后侧移 lane 换道，反向再飞。"""
    # ★ F333：拉网前再确认一次任务区 == 所在图（run() 里已收口，这里防外部直接调用）。
    try:
        _align_task_region("拉网扫图起手")
    except Exception as _e:
        log("   ⚠ F333 任务区收口异常（忽略）：%s" % _e)
    # F444：旧截图清理走统一入口（同一进程只跑一次，mm-scan / 一键扫荡都覆盖）。
    _temp_clean_once()
    if S_RUN_ENABLE:
        log("   〰 S 跑法已启用（%s）｜飞行中姿态守卫 %s｜视角校正 %s"
            % ("全覆盖型" if S_RUN_MODE == "cover" else "省时型",
               "开" if POSE_WATCH else "关", "开" if S_RUN_PITCH_LEVEL else "关"))
    log("   🔒 视角锁定：%s（传送落地后摄像机强制摆正，此后不动垂直视角；高度只用 SPACE/CTRL）"
        % ("开" if VIEW_LOCK else "关"))
    # ★ F253（老板 2026-12-12）：开扫起手先传送一次修视角，再锁视角。
    #   旧版这里只有 view_lock_rearm()——它只重置计数、不修视角，视角已经被甩歪时
    #   等于把坏基准锁死（实测天空 94~95% → 单发低头 90px 打不回 → 贴地失速卡区域）。
    _tp_t0 = float((_TP_LAND or {}).get("t") or 0.0)   # ★F338：起手前时间戳，判"本次起手是否真的传过"
    _pre_tp_ok = pre_task_reorient(p, "开扫起手")
    p.view_lock_rearm("开扫起手" if _pre_tp_ok else "开扫起手（未传送，沿用当前视角）")
    # ★ F253 配套：前置传送真的传走了，调用方塞进来的 p0 就是旧地点的坐标，必须作废重取，
    #   否则红线拉网的起点会按"人还在老家"规划，第一段起手就朝错误方向飞（这次一并堵掉）。
    # ★ F338/P1（老板 2026-12-18）：起点必须用**传送落地坐标**，禁止沿用传送前旧坐标。
    #   "这次起手到底传没传"不看裸返回值：传送成功但落地读不到坐标时
    #   _tp_relocate_scan 现在也返回 True（P0-b）且 _TP_LAND["pos"]=None —— 一律作废旧起点。
    _tpd = _TP_LAND or {}
    _tp_recent = float(_tpd.get("t") or 0.0) > _tp_t0
    if _pre_tp_ok or _tp_recent:
        p0 = _tpd.get("pos")
        if p0 is not None:
            log("   起点用传送落地坐标 %r（F338：不再沿用传送前旧坐标）" % (p0,))
        else:
            log("   前置传送已点成功但落地坐标未取到 → 作废传送前旧起点，先扰动等定位（F338/P1）")
    # ★ 2026-12-08：起点定位原来是单次 read_pos()，拿不到就整轮放弃。
    #   AP 8765 不在跑时（正常工况）这一句会让扫图刚起来就打印"未定位，退出"。
    #   现在：run() 已确认过的坐标先兜底（期间没发过按键，人物没动），再尽力刷新一次。
    if p0 is None:
        p0 = read_pos()
    else:
        for _k in range(2):
            _cur = read_pos()
            if _cur is not None:
                p0 = _cur
                break
            time.sleep(0.8)
        else:
            log("   起点沿用开扫前已确认的坐标 %r（本次刷新未出坐标）" % (p0,))
    if p0 is None:
        for _k in range(4):
            try:
                _h = find_hwnd()
                if _h:
                    activate(_h, 2.0)
            except Exception:
                pass
            p0 = pos_soft(timeout=2.5, tag="起步取位")
            if p0 is not None:
                break
        if p0 is None:
            # ★F337：传送落地后画面静止，光靠 pos_soft 反复取位是等不出来的 —— 先扰动换帧
            for _k in range(6):
                _sd = _tp_stir("起步等定位")
                p0 = read_pos()
                if p0 is not None:
                    log("   起步扰动 %d 次（%s）后出坐标 %r" % (_k + 1, _sd, p0))
                    break
                time.sleep(0.5)
            # ★ 2026-12-08：与 run() 同一口径 —— 起点无坐标先传送兜底，不要直接退出。
            _rg = _reloc_region()
            # 2026-12-08 老板口径：按传送门回传 —— 起点没坐标时用「我最后站的那个门」，
            #   没有账本就当作没点名（交给 _gate_order 就近/打散）。
            _gc = _gate_ledger() or {}
            _gp = _gc.get("node") if _rg and str(_gc.get("zone") or "") == str(
                (_rg or {}).get("group") or "") else None
            log("   起点取不到坐标 → 传送兜底复位（区域 %s%s）"
                % ((_rg or {}).get("group") or "?",
                   ("，回传传送门 %s" % _gp) if _gp else ""))
            if _tp_relocate_scan(_rg, log_=log, prefer=_gp):
                # ★F338/P1：先取传送落地坐标；没有就扰动换帧再读（不再沿用旧坐标）
                p0 = (_TP_LAND or {}).get("pos")
                if p0 is None:
                    p0 = _wait_pos_stir(60.0, "起点等定位")
        if p0 is None:
            log("定位不可用：助手本地视觉未出坐标 → 退出（内置定位，不依赖外部 map）")
            return 2
    log("起点定位确认：%r（来源 %s%s）" % (p0, LOCAL_SRC[0] or "?",
                                          "，旧值" if getattr(p0, "stale", False) else ""))
    log("红线拉网扫图：起点 %r，单段上限 %.0fm，换道 %.0fm，共 %d 段（模式：%s）"
        % (p0, leg_m, lane_m, legs, MODE_NAMES.get(SWEEP_MODE, SWEEP_MODE)))
    # 后台高频采样闪光轨迹：主循环每轮 >1s，单靠主循环喂帧轨迹只剩 2~3 个点
    if SPARKLE_WATCH and sparkle_watch is not None:
        try:
            _LP[0] = (p0.x, p0.y, getattr(p0, "h", 0.0))
            try:
                # ★ F274（2026-12-13 老板「每一张图的 UI 只能标注在该地图上」）：
                #   旧版写死 REC_KEY（--region 命令行常量）。一旦用 --region fls 启动却站在
                #   新芽山谷（或反过来），整批样本与闪光记录都被记成错的图，画布再按坐标
                #   反查就整批搬到另一张图上 —— 这是「第二图 UI 标到第一图」的源头之一。
                #   现在视觉定位真值优先（locate_source.last_local_ok().region），
                #   --region 只做兜底，来源写日志可查账。
                _swreg, _swsrc = _live_region(REC_KEY)
                sparkle_watch.set_region(_swreg)
                log("   闪光采样归属地图 = %s（来源：%s）" % (_swreg, _swsrc))
                # ★ F274：后台采样期间每 1s 用视觉定位真值复核一次归属，
                #   避免整轮都挂在启动时的 --region 上。
                try:
                    sparkle_watch.set_region_getter(lambda: _live_region("")[0])
                except Exception:
                    pass
            except Exception as _e:
                log("   闪光采样归属地图设置失败（按原值 %s 继续）：%s" % (REC_KEY, _e))
            sparkle_watch.start_background(lambda: _LP[0])
            log("   闪光轨迹采样：后台 %.1fs/帧" % sparkle_watch.HZ_SEC)
        except Exception as _e:
            log("   闪光轨迹后台采样启动失败：%s" % _e)
    if p.rec:
        log("   " + p.rec.summary() + "（%s）" % p.rec.path)
    if p.guard:
        log("   窗口守护：游戏 UI 关闭即停；失焦 %.0fs 拉不回也停" % WIN_GUARD_GRACE)
    if p.wl is not None:
        log("   窗口锁定：%s（拖动/改分辨率自动重标定，点击按客户区换算）" % p.wl.info())
    else:
        log("   窗口锁定：未启用（%s），退回全屏坐标系" % ("win_lock 模块缺失" if win_lock is None else "WIN_LOCK=False"))
    # ★ v48（2026-12-08 老板底层动作契约）：起飞前姿态保证 —— 先坐上能飞的坐骑再谈升空。
    #   以前主扫图直接 takeoff()（长按空格）：走路态长按空格只等于"跳"，陆行坐骑也升不起来，
    #   现场表现就是"贴地飞 / 人物卡在房子障碍前 / 推进 0m 超时"（18:40 那轮的成因之一）。
    if POSE_GUARD:
        try:
            import pose_state as _PS
            # ★ v57 修：pose_state.detect(img) 是**必填帧参数**，旧代码写成 detect()，
            #   真机上一进这段就抛 TypeError（19:10:37 那轮日志：「姿态保证异常（不中止，按原流程起飞）：
            #   detect() missing 1 required positional argument: 'img'」）→ 姿态保证整段被跳过，
            #   等于白加了。这里显式抓帧再判，抓不到帧就按 unknown 记，交给 ensure_fly 自己复检。
            _img1 = _PS._grab()
            _pv = _PS.detect(_img1) if _img1 is not None else {"kind": _PS.UNKNOWN, "mounted": None, "slots": -1}
            # ★ v57 修：detect() 返回的是 dict(kind/mounted/slots)，cn() 只收 kind 字符串。
            #   上一版直接 cn(_pv) 传入 dict → TypeError「unhashable type: 'dict'」→ 整段姿态保证被
            #   except 吞掉（19:18:59 那轮日志），等于没加。这里统一先取 kind。
            _pk = _pv.get("kind")
            log("   起飞前姿态检定：%s（空格口径：走路×3 召唤 / 陆行坐骑×2 切飞行 / 飞行坐骑×2 上升）"
                % _PS.cn(_pk))
            _ens = _PS.ensure_fly(max_try=POSE_GUARD_TRIES, log=log)
            _img2 = _PS._grab()
            _pv2 = _PS.detect(_img2) if _img2 is not None else {"kind": _PS.UNKNOWN, "mounted": None, "slots": -1}
            _pk2 = _pv2.get("kind")
            log("   姿态保证：%s（槽位 %s）→ %s（槽位 %s）（%d 轮，key_ok=%s）"
                % (_PS.cn(_pk), _pv.get("slots"), _PS.cn(_pk2), _pv2.get("slots"),
                   _ens.get("tries") or 0, _ens.get("key_ok")))
            for _st in (_ens.get("steps") or [])[-6:]:
                log("     · %s" % (_st,))
            if not _ens.get("ok"):
                log("   ⚠ 没能确认坐上飞行坐骑（当前 %s，槽位 %s，key_ok=%s）"
                    % (_PS.cn(_pk2), _pv2.get("slots"), _ens.get("key_ok")))
                # 视觉明确判"没骑乘"或 key_ok 判"按空格不升空"→ 继续飞只会贴地跑，直接中止本轮
                if POSE_GUARD_ABORT and (_pk2 == _PS.WALK or _ens.get("key_ok") is False):
                    log("   ✖ 未能确认飞行坐骑（%s）→ 中止本轮扫图（继续飞只会贴地跑、撞房子）" % _PS.cn(_pk2))
                    return 3
        except Exception as _e:
            log("   姿态保证异常（不中止，按原流程起飞）：%s" % _e)
    if ALT_NEAR:
        log("   高度策略：近地巡航（降—呼吸抬：每 %.1fs 微降 %.2fs，每 %d 次补一次深降 %.2fs；"
            "每降 %d 次补一次呼吸轻抬 %.2fs（≤%d 次），高度能回收不单向沉底；"
            "地面占比<%.0f%% 就低头 %dpx 把大地拉回画面，纯天空才低头+短降 %.2fs）"
            "——高度不漂高、镜头始终对着大地，地上精灵 UI 才看得到"
            % (ALT_NEAR_EVERY, ALT_NEAR_DESC, ALT_NEAR_DEEP, ALT_NEAR_DESC_DEEP,
               ALT_NEAR_BREATH, ALT_NEAR_LIFT, ALT_NEAR_LIFT_CAP,
               ALT_GROUND_MIN * 100, ALT_LOOK_PITCH, SKY_ALT_DESCEND))
    elif ALT_HOLD:
        log("   高度策略：中空维持（抬 %d 次补 1 次轻降 %.2fs，防上漂）；遇疑似 BOSS 圈强抬 %.2fs"
            % (ALT_TRIM_EVERY, ALT_TRIM, DANGER_LIFT))
    else:
        log("   高度策略：低空巡航（每 %.1fs 压 %.2fs）——易进 BOSS 圈，仅调试用" % (LOW_INTERVAL, LOW_HOLD))
    dead_load()
    danger_load()
    # v11：高空模式开局先把高度拉开，避免沿用上一轮贴地高度
    if SWEEP_MODE == "high" and HIGH_BOOT_LIFT > 0:
        try:
            p.pitch(-PITCH_PX)
            p._hold(VK["SPACE"], HIGH_BOOT_LIFT)
            log("   高空模式：开局爬升 %.1fs 离地" % HIGH_BOOT_LIFT)
        except Exception as _e:
            log("   高空模式开局爬升失败：%s" % _e)
    _p0 = explored_pct()
    log("   扫图助手探索率基线：%s" % ("%.2f%%" % _p0 if _p0 is not None else "读取失败"))
    try:
        log("   当前 " + (minimap_bound.report(p.mm_probe(), MM_SCALE) if minimap_bound else "红线模块不可用"))
    except Exception:
        pass
    axis = p0.h if AXIS_PREF is None else float(AXIS_PREF) % 360.0
    # ★ F259（老板 2026-12-13「一直沿中心禁飞圈边界打转」）：
    #   _base_axis = 选向层给出的**段基准**，只由"该往哪扫"决定；
    #   axis = 本轮实际飞行航向，禁飞/BOSS 绕飞可以改它，但**不能写回基准**。
    #   旧代码把绕飞后的 axis 直接当下一轮 best_heading 的输入，于是
    #   "选向挑中心(空白93%) → 绕飞硬掰 26° → 26° 成为下一轮基准 → 又被掰回 286°"
    #   无限循环（05:27:39 / 05:28:21 实测）。分开之后选向层每轮都从同一个基准算空白，
    #   不会再被绕飞角度带着走。
    _base_axis = axis
    lane = axis + 90.0
    done, hit, stuck, skip_n = 0, 0, 0, 0
    _seg_in_block = 0            # F261：本块分区已飞段数（分区传送判据）
    _f290_jump = 0               # F290-A：本次 run 已跳过的"已扫段"次数（配额防抖）
    _f290_stall = 0              # F290-B：换道连续 0.0m/s 次数（达 MM_LANE_STALL_HIGH 强制高飞）
    _f290_hole_t = 0.0           # F290-A：空洞表异常日志节流时间戳
    _f290_far_t = 0.0            # F372：最近空洞超 MM_HOLE_MAX_M 的日志节流时间戳
    _f381_err_t = 0.0            # F381：直飞判定异常日志节流时间戳
    _lost_skip = 0               # F442：失锁空转次数（不计入段配额）
    _lost_streak = 0             # F442：连续失锁次数（达 MM_LOST_ABORT 熔断）
    _early_lost = False          # F442：是否因失锁提前收队（收队日志要如实写）
    try:
        i = -1
        while True:
            i += 1
            if i >= legs:
                break
            check_mark()
            if p.guard:
                p.guard.check(log)
            cur = read_pos()
            if cur is None:
                # ★ F160（老板 2026-12-09）：旧写法是「打印一句 + sleep(3) + continue」，
                #   全程不动画面 → 模板匹配越等越搜不到（日志锚龄 65→122s）。改成主动恢复。
                cur = lose_recover(p, "主循环")
                if cur is None:
                    # ★ F442：空转不计配额（legs 补 1），连续失锁熔断并如实标注提前收队。
                    _lost_skip += 1
                    _lost_streak += 1
                    if (_lost_streak >= MM_LOST_ABORT) or (_lost_skip >= MM_LOST_MAX_SKIP):
                        _early_lost = True
                        log("⚠ 失锁空转 %d 次（连续 %d 次）读不到位置 → 提前收队："
                            "本图没扫完，交由闸门按覆盖率判补扫（F442）"
                            % (_lost_skip, _lost_streak))
                        break
                    legs += 1
                    continue
            _lost_streak = 0
            # ★ F239（老板 2026-12-11）：人已经在禁飞区里（中心蓝色漩涡）→ 先脱出去再谈扫图。
            #   优先级最高：禁飞区里按任何航向飞都是 0.0m/s 原地抖，先离开才有意义。
            if NOFLY_ENABLE and in_nofly_zone(cur, pad=0.0):
                _nfdeg, _nfd = nofly_escape(p, cur, "已在禁飞区内")
                cur = read_pos() or cur
                axis = float(_nfdeg) % 360.0
                _base_axis = axis                      # F259：脱出属于位置重定，基准同步重置
                lane, stuck = (axis + 90.0) % 360.0, 0
                log("   禁飞区脱出结束：实飞 %.0fm，位置 (%.0f,%.0f)" % (_nfd, cur.x, cur.y))
            # 站在已知死区里 → 先脱出去再扫，别在角落原地打转
            if dead_hit(cur.x, cur.y):
                deg, _ = center_escape(p, cur, "已进入死区")
                cur = read_pos() or cur
                axis = float(AXIS_PREF) % 360.0 if AXIS_PREF is not None else deg
                _base_axis = axis                      # F259：同上
                lane, stuck = (axis + 90.0) % 360.0, 0
            naxis = _sweep_pick_axis(p, cur, _base_axis)
            if abs(wrap(naxis, _base_axis)) > 1.0:  # 改向时换道方向同步转 90°，保持拉网平行
                lane = (naxis + 90.0) % 360.0
            axis = naxis
            _base_axis = naxis                     # F259：基准只跟选向层，不跟绕飞
            # ★ F381-A（老板 2026-12-22「落地后发现孔洞的放位，直接往那里飞」）：
            #   段首（含传送/脱困落地后新开的段）第一件事就是定洞：最近真收益洞
            #   ≤ HOLE_DIRECT_M 就锁定它，本段航向直指洞心直飞过去。
            #   为什么不复用 F290：它要求「段中点 AND 段末到最近洞都 > 420m」才认
            #   这段在已扫区，而落地时最近的洞就在 154~371m，该判据永远不成立
            #   （F380 实跑 ⤳=0、✧=0 就是这么来的）。这里直接把判定改成"有洞就飞"。
            #   锁定期间 F290/F380 本段让位（_direct_lock），防二次改向把直飞掰掉。
            _direct_lock = False
            if HOLE_DIRECT_ON:
                try:
                    _dh = _hole_cells(REC_KEY) or []
                    _mpxD = _m_per_px() or 0.0
                    if _dh and _mpxD > 0:
                        if _DIRECT_TGT:
                            _tx, _ty, _t0, _thit = _DIRECT_TGT
                            _td = math.hypot(_tx - cur.x, _ty - cur.y) * _mpxD
                            _dwhy = None
                            if _td <= HOLE_DIRECT_ARRIVE_M:
                                _dwhy = "已到洞心 %.0fm" % _td
                            elif time.time() - _t0 > HOLE_DIRECT_TTL:
                                _dwhy = "直飞 %.0fs 超时" % (time.time() - _t0)
                            elif _thit >= HOLE_DIRECT_MAX_HIT:
                                _dwhy = "直飞撞界累计 %d 次" % _thit
                            elif not any(abs(_tx - float(_h[0])) < 1.0
                                         and abs(_ty - float(_h[1])) < 1.0 for _h in _dh):
                                _dwhy = "该洞已不在空洞表（扫完了）"
                            if _dwhy:
                                log("   ⇢ F381 直飞结束：%s → 回常规拉网" % _dwhy)
                                _DIRECT_TGT[:] = []
                        if not _DIRECT_TGT:
                            _dD, _hxD, _hyD = _hole_near_xy(cur.x, cur.y, _dh)
                            if _dD is not None and _dD * _mpxD <= HOLE_DIRECT_M:
                                _DIRECT_TGT[:] = [float(_hxD), float(_hyD), time.time(), 0]
                                log("   ⇢ F381 落地直飞空洞 (%.0f,%.0f) %.0fm → 本段直接飞过去"
                                    "（不规划走廊、不绕路）" % (_hxD, _hyD, _dD * _mpxD))
                        if _DIRECT_TGT:
                            _tx, _ty = _DIRECT_TGT[0], _DIRECT_TGT[1]
                            _naxD = math.degrees(math.atan2(-(_ty - cur.y),
                                                           _tx - cur.x)) % 360.0
                            _tdD = math.hypot(_tx - cur.x, _ty - cur.y) * _mpxD
                            if abs(wrap(_naxD, axis)) > 1.0:
                                log("   ⇢ F381 直飞改向 %.0f° → %.0f°（洞心 (%.0f,%.0f) %.0fm）"
                                    % (axis % 360.0, _naxD, _tx, _ty, _tdD))
                            axis = _naxD
                            _base_axis = _naxD
                            lane = (_naxD + 90.0) % 360.0
                            _direct_lock = True
                            if _CORR_WPS:
                                log("   ✧ F381 直飞优先 → 清空 %d 个走廊航点（不绕路）"
                                    % len(_CORR_WPS))
                                _CORR_WPS[:] = []
                except Exception as _eD:
                    _direct_lock = False
                    if time.time() - _f381_err_t > 30.0:
                        _f381_err_t = time.time()
                        log("   ⚠ F381 直飞判定异常（本段按常规拉网）：%s" % _eD)
            # ★ F380：走廊航点优先——队列非空时本段飞队首航点，飞完再回常规拉网。
            #   走廊来自 F290 掰向空洞时顺手规划的 corridor.plan（沿红线距离场 80m 净空），
            #   只为解决"方向对但直线穿红线带、飞过去必撞界收手"这一件事。
            if CORRIDOR_MM_ON and _CORR_WPS and not _direct_lock:   # F381：直飞不绕路
                try:
                    while _CORR_WPS and math.hypot(cur.x - _CORR_WPS[0][0],
                                                   cur.y - _CORR_WPS[0][1]) <= CORRIDOR_MM_ARRIVE_M:
                        _CORR_WPS.pop(0)
                        log("   ✧ F380 走廊航点到位（剩 %d 个）" % len(_CORR_WPS))
                    if _CORR_WPS:
                        _wp = _CORR_WPS[0]
                        _wpd = math.hypot(_wp[0] - cur.x, _wp[1] - cur.y)
                        _nax4 = math.degrees(math.atan2(-(_wp[1] - cur.y),
                                                       _wp[0] - cur.x)) % 360.0
                        log("   ✧ F380 走廊航段 → 航点 (%.0f,%.0f) 距 %.0fm 改向 %.0f°（剩 %d 个）"
                            % (_wp[0], _wp[1], _wpd, _nax4, len(_CORR_WPS)))
                        axis = _nax4
                        _base_axis = _nax4
                        lane = (_nax4 + 90.0) % 360.0
                    else:
                        log("   ✧ F380 走廊走完 → 回到常规拉网")
                        _CORR_WPS[:] = []
                except Exception as _e:
                    log("   ⚠ F380 走廊消费异常（回退常规拉网）：%s" % _e)
                    _CORR_WPS[:] = []
            # ★ F290-A（2026-12-15 老板「人在飞，只是在已经扫荡的地区绕圈圈」A 项）：
            #   段级空洞优先。旧链路是**纯几何**拉网（固定 400m 段 + 150m 换道），选向层
            #   best_heading 只看 300m 内 sweep_log 的 40m 稀疏轨迹格——那只记"飞过的点"，
            #   不代表这 150m 宽的带扫过，所以人在刚扫干净的地带里一样会被判"前方空白高"，
            #   整段整段重复飞。F287 的空洞优先只管分区传送，本图内完全不生效。
            #   这里用同一张空洞表（黄层 256m 未扫大格，内建红线<45m/禁飞圈/轮廓外剔除）
            #   判"这一段值不值得飞"：段中点与段末到最近空洞都超阈值 → 本段落在已扫带 →
            #   把航向直接掰向最近空洞（段照飞，不空转、不耗段），配额防抖；拿不到空洞表
            #   就整段跳过判定，退回原来的几何拉网，不会卡死。
            if MM_HOLE_ON and not _direct_lock:   # F381：直飞锁定期本段不让 F290 再改向
                _holes = []
                try:
                    _holes = _hole_cells(REC_KEY)
                except Exception as _e:
                    if time.time() - _f290_hole_t > 30.0:
                        _f290_hole_t = time.time()
                        log("   ⚠ F290 空洞表不可用（%s）→ 本段按几何拉网" % _e)
                if _holes and len(_holes) >= MM_HOLE_MIN_CELLS \
                        and _f290_jump < MM_HOLE_JUMP_MAX:
                    _mpx = _m_per_px() or 0.0
                    if _mpx > 0:
                        _lim = MM_HOLE_AHEAD_M / _mpx          # 米 → 画布
                        _lim_far = MM_HOLE_MAX_M / _mpx        # F372：米 → 画布（远靶上限）
                        _u = leg_m / _mpx                      # 本段画布长度
                        _cx, _cy = (math.cos(math.radians(axis)),
                                    -math.sin(math.radians(axis)))
                        _d_mid, _hx, _hy = _hole_near_xy(cur.x + _cx * _u * 0.5,
                                                         cur.y + _cy * _u * 0.5, _holes)
                        _d_end, _hx2, _hy2 = _hole_near_xy(cur.x + _cx * _u,
                                                           cur.y + _cy * _u, _holes)
                        if _d_mid is not None and _d_end is not None \
                                and _d_mid > _lim and _d_end > _lim:
                            # ★ F372：两点里更近的那个 ≤ 上限才算"本区没扫完"。
                            #   超过上限 = 本图这边已经干净了，剩下的洞是别的区域的活，
                            #   改航向只会把人往北/往边界方向飘，且白白耗掉跳段配额。
                            _d_near = min(_d_mid, _d_end)
                            _d_near_m = _d_near * _mpx
                            if _d_near > _lim_far:
                                if time.time() - _f290_far_t > 15.0:
                                    _f290_far_t = time.time()
                                    log("   ⊘ F372 最近空洞 %.0f m > 上限 %.0f m"
                                        " → 本区已扫完，不掰航向（老实拉网，换区交给分区传送；"
                                        "跳段 %d/%d 未耗）"
                                        % (_d_near_m, MM_HOLE_MAX_M,
                                           _f290_jump, MM_HOLE_JUMP_MAX))
                            else:
                                _f290_jump += 1
                                _nax3 = math.degrees(math.atan2(-(_hy - cur.y),
                                                               _hx - cur.x)) % 360.0
                                log("   ⤳ F290 本段落在已扫区（段中/段末距最近空洞 %.0f/%.0f m"
                                    " > %.0f m，近者 %.0f m ≤ 上限 %.0f m）→ 航段 %d/%d 改飞最近空洞 %.0f°（跳段 %d/%d）"
                                    % (_d_mid * _mpx, _d_end * _mpx, MM_HOLE_AHEAD_M,
                                       _d_near_m, MM_HOLE_MAX_M,
                                       i + 1, legs, _nax3, _f290_jump, MM_HOLE_JUMP_MAX))
                                axis = _nax3
                                _base_axis = _nax3
                                lane = (_nax3 + 90.0) % 360.0
                                # ★ F380：F290 只把航向掰向空洞，直线若穿红线警戒带仍会撞界收手。
                                #   这里顺手规划净空走廊，下一段起按航点接力飞过去。
                                try:
                                    _CORR_WPS[:] = []
                                    if CORRIDOR_MM_ON:
                                        import corridor as _CR
                                        _cp = _CR.plan((cur.x, cur.y), (_hx, _hy),
                                                       region=_cur_region(),
                                                       clear_m=CORRIDOR_MM_CLEAR_M)
                                        if _cp.get("ok") and not _cp.get("direct") \
                                                and _cp.get("waypoints"):
                                            _CORR_WPS[:] = [tuple(w) for w in _cp["waypoints"]]
                                            log("   ✧ F380 空洞 (%.0f,%.0f) 直线净空 %.0fm < %.0fm"
                                                " → 走廊 %d 航点（%.0fm / 直线 %.0fm）"
                                                % (_hx, _hy, _cp.get("min_clear", 0.0),
                                                   CORRIDOR_MM_CLEAR_M, len(_CORR_WPS),
                                                   _cp.get("len_m", 0.0),
                                                   _cp.get("straight_m", 0.0)))
                                        else:
                                            log("   ✧ F380 走廊不可用（%s）→ 本段按直线飞"
                                                % (_cp.get("why", "?"),))
                                except Exception as _e:
                                    log("   ⚠ F380 走廊规划异常（按直线飞）：%s" % _e)
                                    _CORR_WPS[:] = []
            # ★ F239（老板 2026-12-11）：禁飞区绕飞，判据优先级最高。
            #   理由：禁飞区是"这块地形根本飞不过去"，跟"会进战斗"的 BOSS 圈不是一回事；
            #   若让 BOSS 角度先改一轮再看禁飞区，会出现"绕过 BOSS 却正好切进漩涡"的组合，
            #   所以这里先定案，定案后本轮不再叠加金/红圈角度。
            _nf_lock = False
            if NOFLY_ENABLE:
                _nt, _nz = nofly_turn_advice(cur, axis, leg_m)
                if _nz is not None and abs(_nt) >= 3.0:
                    _nax2 = (axis + _nt) % 360.0
                    _nf_lock = True
                    _nf_throttle("turn|%s" % (_nz.get("name") or "?"),
                                 "   🚫 禁飞区绕飞：%s 挡在航线上（圈心 (%.0f,%.0f) 半径 %.0fm）"
                                 "→ 航向 %.0f° 改 %.0f°（%+.0f°）走切线外侧"
                                 % (_nz.get("name") or "禁飞区", _nz.get("x") or 0.0,
                                    _nz.get("y") or 0.0,
                                    nofly_zone.r_m(_nz, REC_KEY) if nofly_zone else 0.0,
                                    axis % 360.0, _nax2, _nt))
                    axis = _nax2
                    lane = (axis + 90.0) % 360.0
            # ★ F168（老板 2026-12-09）：金色世界 BOSS 绕行。
            #   以前只有红线会改向，金色 BOSS 区域完全不在避让范围内 → 贴地飞过就进战斗。
            _gax0 = None       # F191-D：本轮金色是否已改过轴（改过就不再叠加红圈角度）
            if GOLD_AVOID and not _nf_lock:
                _gt, _gz = gold_turn_advice(cur, axis, leg_m)
                if _gz is not None and abs(_gt) >= 3.0:
                    _gax0 = axis
                    _ax2 = (axis + _gt) % 360.0
                    log("   👑 金色 BOSS 绕行：%s 挡在航线上（圈心 (%.0f,%.0f) 半径 %.0fm）→ 航向 %.0f° 改 %.0f°（%+.0f°）走切线外侧"
                        % (_gz.get("name"), _gz["x"], _gz["y"], _gz.get("r", 0) or 0,
                           axis % 360.0, _ax2, _gt))
                    # F191-D：金色绕行的实际决策进影子台（只记日志，不改 axis）
                    p.boss_shadow(cur, _gax0, leg_m, "gold", _gt, _gz)
                    axis = _ax2
                    lane = (axis + 90.0) % 360.0
            # ★ F191-D（老板 2026-12-09 D 项）：红色首领圈也要绕，不能只禁降。
            #   原来这里只有金色会改向，"红圈绕行交给红线逻辑"是误判——红线是地图边界，
            #   跟 BOSS 圈无关，实际就是贴着红圈边穿过去、贴地进战斗。
            #   金色优先：上面金圈已经改过轴就不再叠加红圈角度，否则航向会被拧成锯齿。
            if RED_AVOID and _gax0 is None and not _nf_lock:
                _rt, _rz = red_turn_advice(cur, axis, leg_m)
                if _rz is not None and abs(_rt) >= 3.0:
                    _rax0 = axis
                    _rax2 = (axis + _rt) % 360.0
                    log("   🟥 红色首领绕行：%s 挡在航线上（圈心 (%.0f,%.0f) 半径 %.0fm）→ 航向 %.0f° 改 %.0f°（%+.0f°）走切线外侧"
                        % (_rz.get("name"), _rz["x"], _rz["y"], _rz.get("r", 0) or 0,
                           axis % 360.0, _rax2, _rt))
                    axis = _rax2
                    lane = (axis + 90.0) % 360.0
                    p.boss_shadow(cur, _rax0, leg_m, "red", _rt, _rz)
                elif _rz is not None:
                    # 圈在航线上但切线角度很小（几乎正对圆心，纠偏很小）：也记一笔交影子台
                    p.boss_shadow(cur, axis, leg_m, "red", _rt, _rz)
            sx, sy = cur.x, cur.y
            if abs(wrap(axis, cur.h)) > 15:
                p.align(axis, tol=10, rounds=3)
                cur = read_pos() or cur
            dn = danger_near(cur.x, cur.y, leg_m)
            if dn is not None:
                _dk, _dname, _dx, _dy, _dd = dn
                _mpx = _m_per_px()
                if _dk == "gold":
                    # F260：主线圈（面板紫红）抬升一次就够，GOLD_LIFT_COOL 秒内不重复抬升。
                    _ok_lift, _since = boss_lift_allow(_dname)
                    if _ok_lift:
                        p.danger_lift(sec=GOLD_LIFT_SEC, tag="主线BOSS", debt_k=BOSS_LIFT_DEBT_K)
                        # ★F263（老板 2026-12-13「进到 BOSS 区了为什么没有判定」真机取证后续）：
                        #   段起这条是**提前量判据**（GOLD_LIFT_AHEAD 180m + 段长补偿），
                        #   距圈几百画布也算命中，文案写"进入…圈"会被当成本段真的进圈，
                        #   与段中实时判定的「🅱 进入 BOSS 区」混淆。改为"本段接近/未进圈"，
                        #   并把 GOLD_NO_DESC_PAD 从裸米数改为换算后的画布值（旧文案把 120m
                        #   当 120 画布打，真值 468 画布≈120m）。
                        _pad_cv = _cv(GOLD_NO_DESC_PAD)
                        log("   👑 本段接近主线 BOSS 圈（紫红·%s，距圈 %.0f画布≈%.0fm，尚未进圈）→ "
                            "提前抬升 %.2fs 高空通过；圈内与圈外 %.0f画布≈%.0fm 内全程禁降"
                            "（同类再抬升冷却 %.0fs；真进圈另有 🅱 实时判定）"
                            % (_dname, _dd, _dd * _mpx, GOLD_LIFT_SEC,
                               _pad_cv, _pad_cv * _mpx, GOLD_LIFT_COOL))
                    else:
                        log("   👑 主线 BOSS 圈（紫红·%s，距圈 %.0f画布≈%.0fm）→ 上次抬升才过 %.1fs"
                            "（冷却 %.0fs），本轮不重复抬升，仅维持禁降"
                            % (_dname, _dd, _dd * _mpx, _since, GOLD_LIFT_COOL))
                else:
                    # F260：首领圈同样加冷却——旧逻辑每段都抬 0.9s，14 个首领圈叠加起来
                    # 就是「一路往上飘」，这是高度过高的第二大来源。
                    _ok_lift, _since = boss_lift_allow("red:" + str(_dname))
                    if _ok_lift:
                        p.danger_lift(debt_k=BOSS_LIFT_DEBT_K)
                        log("   ⚠ 本段接近首领 BOSS 圈（红·%s，距圈 %.0f画布≈%.0fm），已抬升 %.2fs 高空穿越"
                            % (_dname, _dd, _dd * _mpx, DANGER_LIFT))
                    else:
                        log("   ⚠ 首领 BOSS 圈（红·%s，距圈 %.0f画布≈%.0fm）→ 冷却中（%.1fs），维持禁降不重复抬升"
                            % (_dname, _dd, _dd * _mpx, _since))
            # v15：航线长度先用红线距离封顶（不用 AP/outline 也能算），
            # 这样航线本身就不会伸进边界，省掉"飞到边上再掉头"的空飞。
            _seg = p.reach(cur, axis, leg_m)
            tgt = Pos(cur.x + _seg * math.cos(math.radians(axis)),
                      cur.y - _seg * math.sin(math.radians(axis)))
            # v15 起飞前预判：红线已经说明这个方向是边界（含 100m+ 预警带）。
            # ★ v23（老板口径“进不了边界可以，但飞行不能停”）：
            #   原来这里直接“不发飞”，是停飞的头号来源；
            #   现在先把航向改到边界切线（平行边界、朝内陆一侧），按切线重算航线后仍然飞；
            #   只有连切线都拿不到时，才退回旧行为（本段不发飞、下段再飞）。
            _pst, _pdm, _pwhy = p.mm_state()
            _nav, _nsafe = None, None
            if _pst in ("WARN", "HARD") and p.mm_approach(axis) and WARN_KEEP_FLY:
                try:
                    _res = p.warn_avoid_deg(cur, axis)
                except Exception:
                    _res = None
                if _res:
                    _nav, _nsafe = _res
            if _nav is not None:
                log("航段 %d/%d 方位 %.0f° → 红线约 %.0fm（%s）→ 起飞前改道 %.0f°（朝内陆 %.0f° 的切线），照飞不停手"
                    % (i + 1, legs, axis % 360, _pdm or 0.0, _pst, _nav, _nsafe))
                axis = float(_nav) % 360.0
                lane = (axis + 90.0) % 360.0
                skip_n = 0
                try:
                    if abs(wrap(axis, cur.h)) > 15:
                        p.align(axis, tol=10, rounds=2)
                        cur = read_pos() or cur
                except Exception:
                    pass
                _seg = p.reach(cur, axis, leg_m)
                tgt = Pos(cur.x + _seg * math.cos(math.radians(axis)),
                          cur.y - _seg * math.sin(math.radians(axis)))
                ok, dist, why = p.advance(max(_seg, 0.0), tgt, deg=axis)
            elif _pst in ("WARN", "HARD") and p.mm_approach(axis) and skip_n < 3:
                skip_n += 1
                ok, dist, why = False, 0.0, "提前绕行(红线近界 %s)" % (_pwhy,)
                log("航段 %d/%d 方位 %.0f° → 红线已在约 %.0fm，判不出切线方向，本段改道不发飞"
                    % (i + 1, legs, axis % 360, _pdm or 0.0))
            else:
                skip_n = 0
                log("航段 %d/%d 方位 %.0f° 计划 %.0fm（红线封顶后 %.0fm）"
                    % (i + 1, legs, axis % 360, leg_m, _seg))
                ok, dist, why = p.advance(max(_seg, 0.0), tgt, deg=axis)
            if "精灵蛋" in why:
                if p.egg_go():
                    p.egg_fetch()
                    log("   ✔ 捡蛋流程结束，累计 %d 个蛋" % p.egg_count)
                else:
                    log("   ✖ 追蛋失败，跳过继续扫图")
                cur = read_pos()
                if cur is not None:
                    if abs(wrap(axis, cur.h)) > 15:
                        p.align(axis, tol=10, rounds=2)
                        cur = read_pos() or cur
                    rest = max(15.0, leg_m - dist)
                    rt = Pos(cur.x + rest * math.cos(math.radians(axis)),
                             cur.y - rest * math.sin(math.radians(axis)))
                    log("   续飞本段剩余 %.0fm" % rest)
                    _, d2, w2 = p.advance(rest, rt, deg=axis)
                    log("   续飞 %.0fm %s" % (d2, w2))
                    dist += d2
                why = "精灵蛋已处理"
            if "传送脱困" in why:
                # ★ F348（老板 2026-12-20「传送落地 → 当前这段直接作废，不再按原方向续飞
                #   → 新开一段，在落点重新执行『段首选向 + F290 空洞优先』两步」）：
                #   旧 v22（F67「传送后按新落点续飞」）做的是「读落点 → align 旧轴 →
                #   按 leg_m-dist 续飞」，全程不重选向、不重跑 F290，等于把传送前选好的
                #   方向硬带到新落点。11:02:36 实测：落点 (4286,4174) 后仍沿 53° 续飞 400m，
                #   而最近空洞在 264°/441m，于是又飞回已扫区（贡多洛镇重复扫）。
                #   现在改成：本段就地作废，段基准重置为落地朝向、清 F290 配额与跳过计数，
                #   continue 交给下一段段首重跑 _sweep_pick_axis() + F290 段级空洞优先。
                #   ★ 零新阈值、零新函数：重选向直接用既有空洞判据（MM_HOLE_AHEAD_M 等）。
                cur = read_pos() or read_pos(timeout=3.0, allow_stale=True)
                if cur is None:
                    log("   ⇢ 已传送脱困，但落点暂盲（v20 三态），等 2s 再读")
                    time.sleep(2.0)
                    cur = read_pos()
                _land_axis = getattr(cur, "h", None)
                if _land_axis is None:
                    _land_axis = _base_axis
                log("   ⇢ 传送脱困落点 %r → 航段 %d/%d 作废（已飞 %.0fm），"
                    "开新段在落点重选向（基准 %.0f°）"
                    % (cur, i + 1, legs, dist, float(_land_axis) % 360.0))
                axis = float(_land_axis) % 360.0
                _base_axis = axis
                lane = (axis + 90.0) % 360.0
                _f290_jump = 0          # F290-A 配额清零：落点允许重新跳一次已扫段
                skip_n = 0
                stuck = 0
                if _CORR_WPS:            # ★ F380：落点已换，旧走廊作废
                    log("   ✧ F380 传送落点已换 → 清空 %d 个走廊航点" % len(_CORR_WPS))
                    _CORR_WPS[:] = []
                # ★ F381-A：落点已换 = 重新"落地"，旧直飞目标作废，下一段段首按新落点
                #   重新"落地直飞最近空洞"（老板口径：落地后发现孔洞的位置直接往那飞）。
                if _DIRECT_TGT:
                    log("   ⇢ F381 传送落点已换 → 清空直飞目标 (%.0f,%.0f)，落点重选洞"
                        % (_DIRECT_TGT[0], _DIRECT_TGT[1]))
                    _DIRECT_TGT[:] = []
                continue
            if "卡死" in why:
                log("   ✖ 航段 %d 自救无效，跳过本段并翻转换道方向" % (i + 1))
                lane += 180.0
                axis += 180.0
                continue
            # v13：撞界统一处理——红线/outline/已记录/受阻贴边都算"到边界"，
            #      一律收手 + 背向退避 + 本段放弃，不再沿同方向继续硬顶。
            _bnd = ("红线" in why) or ("边界" in why)
            if _bnd:
                hit += 1
                # ★ F381-A：直飞途中撞界 → 记在目标帐上，累计 HOLE_DIRECT_MAX_HIT 次就
                #   放弃这个洞（说明它压在贴界带里，硬顶只会变成贴界→直退→再贴界的空转）。
                if _DIRECT_TGT:
                    _DIRECT_TGT[3] = int(_DIRECT_TGT[3]) + 1
                    log("   ⇢ F381 直飞撞界 %d/%d（%s）→ 记在目标洞 (%.0f,%.0f) 帐上"
                        % (_DIRECT_TGT[3], HOLE_DIRECT_MAX_HIT, why,
                           _DIRECT_TGT[0], _DIRECT_TGT[1]))
                # ★ F380：走廊航点照样撞界 = 这条走廊不成立（洞在贴界口袋里），
                #   立刻清空队列回退常规拉网，不许拿走廊反复顶红线。
                if _CORR_WPS:
                    log("   ✧ F380 走廊航点撞界（%s）→ 清空 %d 个航点，回退常规拉网"
                        % (why, len(_CORR_WPS)))
                    _CORR_WPS[:] = []
                # ★ v23（老板口径“进不了边界可以，但飞行不能停”）：
                #   “提前绕行”不再走“退避 + 掉头 + 本段作废”，那是每段只推进几米的根本原因。
                #   现在沿边界切线继续推进（bound_slide），把本段跑完再交给下一段；
                #   只有切线也推不动（凸角/夹缝）时才退避掉头。
                _slid = 0.0
                if "提前绕行" in why and WARN_KEEP_FLY:
                    log("   ↪ 红线预警（本段推进 %.0fm）→ 不退回、不掉头，沿边界切线继续飞（目标 %.0fm）"
                        % (dist, WARN_SLIDE_M))
                    cur = read_pos() or cur
                    if cur is not None:
                        try:
                            _slid = p.bound_slide(cur, axis, meters=WARN_SLIDE_M, need=BOUND_SLIDE_MIN)
                        except KeyboardInterrupt:
                            raise
                        except Exception as _e:
                            log("   沿边续飞异常：%s" % _e)
                            _slid = 0.0
                    dist += _slid
                if _slid < BOUND_SLIDE_MIN:
                    if "提前绕行" in why:
                        log("   ⚠ 红线预警处沿边绕不动（%.0fm）→ 判凸角/夹缝，反向直退后改走边界切线" % _slid)
                    else:
                        log("   ⛔ 到达地图边界，本段推进 %.0fm 后收手（不硬顶，改向继续）" % dist)
                    p.press_lift(1)              # 轻抬一下脱离贴边的地形摩擦
                    cur = read_pos()
                    if cur is not None:
                        bt = Pos(cur.x + MM_BACK * math.cos(math.radians(axis + 180)),
                                 cur.y - MM_BACK * math.sin(math.radians(axis + 180)))
                        _, bd, bwhy = p.advance(MM_BACK, bt, deg=axis + 180)
                        log("   反向直退 %.0fm %s" % (bd, bwhy))
                    # ★ F298（2026-12-16 老板 A 方案）：直退之后不再 180° 原地掉头 —— 掉头等于把
                    #   已经选好的绕行方向整段作废，下一段又要重新贴界、再退一次，现场就是角落空转。
                    #   改成：退出来后沿"朝内陆方向"的切线绕行；只有连朝内陆方向都拿不到（红线不可
                    #   见 / 无 MAP 距离场）时，才退回老逻辑掉头。HARD/WARN 主线语义不动。
                    _rbk = None
                    try:
                        _c3 = read_pos() or cur
                        if _c3 is not None:
                            _r3 = p.warn_avoid_deg(_c3, axis)
                            if _r3:
                                _rbk = float(_r3[0]) % 360.0
                    except KeyboardInterrupt:
                        raise
                    except Exception as _e:
                        _rbk = None
                        log("   （切线方向判定异常，按老逻辑掉头：%s）" % _e)
                    if _rbk is not None:
                        axis = _rbk
                        lane = (axis + 90.0) % 360.0
                        log("   ↩ 反向直退后改走边界切线 → 下一段飞 %.0f°（不原地掉头）" % axis)
                    else:
                        axis = (axis + 180.0) % 360.0
                        log("   ↺ 拿不到朝内陆方向 → 仍按老逻辑掉头 → 下一段飞 %.0f°" % axis)
                else:
                    try:
                        _c2 = read_pos()
                        if _c2 is not None and getattr(_c2, "h", None) is not None:
                            axis = float(_c2.h) % 360.0
                            lane = (axis + 90.0) % 360.0
                    except Exception:
                        pass
                    log("   ✔ 沿边绕飞 %.0fm（本段累计 %.0fm）→ 航向 %.0f° 继续，不停手"
                        % (_slid, dist, axis))
            else:
                log("   推进 %.0fm %s" % (dist, why))
            # 连续短推进 → 判死角：记入死区并朝地图中心跳出，避免整段时间耗在角落
            if _bnd:
                stuck = 0                    # 撞界是明确的"到边界"，不是死角，别误判
            elif dist < DEAD_MIN_DIST:
                stuck += 1
            else:
                stuck = 0
            if stuck >= DEAD_STUCK:
                cur = read_pos()
                if cur is not None:
                    deg, _ = center_escape(p, cur, "连续 %d 段推进不足" % stuck)
                    axis = float(AXIS_PREF) % 360.0 if AXIS_PREF is not None else deg
                lane, stuck = (axis + 90.0) % 360.0, 0
            if (i + 1) % 3 == 0:
                _pc = explored_pct()
                if _pc is not None:
                    log("   【进度】扫图助手探索率 %.2f%%（第 %d 段）" % (_pc, i + 1))
            done = i + 1
            if p.rec:
                p.rec.seg({"seg": i + 1, "axis": round(axis % 360, 1),
                           "from": [round(sx), round(sy)],
                           "dist": round(dist, 1), "why": why})
                p.rec.flush()
            if i == legs - 1:
                break
            # ★ F261（2026-12-13 老板问题 3）：一块分区扫完就传送到下一块分区，再继续拉网。
            #   位置必须在「本段已记账(rec.seg)、本段已 dec、还没进下一段选向」之间：
            #   此时换块不会污染段记录，下一轮选向从新落点重新算。
            #   传送成功后必须 continue —— 否则会接着执行下面的「换道 90° + axis+=180」，
            #   那是"在原地继续拉网"的动作，传完之后没有意义还会把新航向拧歪。
            _seg_in_block += 1
            if BLOCK_TP and _seg_in_block >= BLOCK_TP_MIN_LEGS:
                try:
                    _did_tp, _nax = block_teleport(p, cur, _seg_in_block)
                except KeyboardInterrupt:
                    raise
                except Exception as _e:
                    log("   ⚠ 分区传送异常（继续原地扫）：%s" % _e)
                    _did_tp, _nax = False, None
                if _did_tp:
                    _seg_in_block = 0
                    _c4 = read_pos()
                    if _c4 is not None:
                        cur = _c4
                    axis = float(_nax) % 360.0
                    _base_axis = axis
                    lane, hit, stuck, skip_n = (axis + 90.0) % 360.0, 0, 0, 0
                    continue
            cur = read_pos()
            if cur is None:
                # ★ F442：换道前读位失败同样是空转，不吃段配额。
                time.sleep(2)
                legs += 1
                _lost_skip += 1
                continue
            lane = _sweep_pick_lane(p, cur, lane)
            lt = Pos(cur.x + lane_m * math.cos(math.radians(lane)),
                     cur.y - lane_m * math.sin(math.radians(lane)))
            log("   换道 %.0f° %.0fm" % (lane % 360, lane_m))
            _, ld, lwhy = p.advance(lane_m, lt, deg=lane)
            log("   换道推进 %.0fm %s" % (ld, lwhy))
            ld2 = None
            # ★ F290-B（2026-12-15 老板「人在飞，只是在已经扫荡的地区绕圈圈」B 项）：
            #   换道受阻不再"立刻反向"。真机 11:11:39 那串是：低空受阻 0.0m/s → 分级脱障
            #   抬升2连 → 「换道推进 65m 超时」→ 立刻「改 266° 反向换道」→ 反向那一趟正好
            #   又落回已扫带，于是整轮就在窄带里左右横移、覆盖率不动。
            #   改成：先抬升 MM_LANE_LIFT_SEC 秒（脱离贴地/擦地摩擦）再**同向**重试最多
            #   MM_LANE_RETRY 次；重试过得去就算这次换道成功；同向确实撞死才反向。
            #   另外反向仍 0m/s 连续 MM_LANE_STALL_HIGH 次 → 直接开高飞窗口脱困，
            #   别在原地继续拿 150m 距离反复试同一处障碍面。
            if ld < lane_m * 0.5:            # 这一侧受阻：先抬升再同向重试
                _retry = 0
                while _retry < MM_LANE_RETRY and ld < lane_m * 0.5:
                    _retry += 1
                    try:
                        p.danger_lift(sec=MM_LANE_LIFT_SEC, tag="换道受阻")
                    except Exception:
                        try:
                            p.press_lift(rounds=2)
                        except Exception:
                            pass
                    cur = read_pos() or cur
                    lt = Pos(cur.x + lane_m * math.cos(math.radians(lane)),
                             cur.y - lane_m * math.sin(math.radians(lane)))
                    log("   换道受阻 → 抬升 %.1fs 后同向重试 %.0f°（第%d/%d次）"
                        % (MM_LANE_LIFT_SEC, lane % 360, _retry, MM_LANE_RETRY))
                    _, _ldr, lwhy = p.advance(lane_m, lt, deg=lane)
                    log("   换道推进 %.0fm %s" % (_ldr, lwhy))
                    if _ldr >= lane_m * 0.5:
                        ld = _ldr
                        break
            if ld < lane_m * 0.5:            # 同向真过不去，才改往反侧换道
                lane += 180.0
                cur = read_pos() or cur
                lt = Pos(cur.x + lane_m * math.cos(math.radians(lane)),
                         cur.y - lane_m * math.sin(math.radians(lane)))
                log("   换道受阻，改 %.0f° 反向换道" % (lane % 360))
                _, ld2, lwhy = p.advance(lane_m, lt, deg=lane)
                log("   换道推进 %.0fm %s" % (ld2, lwhy))
                if (ld2 or 0.0) < 1.0:
                    _f290_stall += 1
                else:
                    _f290_stall = 0
                if _f290_stall >= MM_LANE_STALL_HIGH:
                    _f290_stall = 0
                    try:
                        p._high_until = time.time() + MM_LANE_HIGH_SEC
                        log("   ⬆ F290 换道连续 %d 次 0m/s → 强制高飞 %.0fs 脱困后再拉网"
                            % (MM_LANE_STALL_HIGH, MM_LANE_HIGH_SEC))
                    except Exception:
                        pass
            axis += 180.0
            # 角落困境：前方与两侧全部贴边界时，按红线方位掉头朝内陆，避免原地打转
            if ld < lane_m * 0.5 and ld2 is not None and ld2 < lane_m * 0.5:
                cur = read_pos() or cur
                deg, _ = center_escape(p, cur, "前方与两侧均已贴边界")
                axis = float(AXIS_PREF) % 360.0 if AXIS_PREF is not None else deg
                lane = (axis + 90.0) % 360.0
    except KeyboardInterrupt as e:
        log("停止：%s" % e)
    except Exception as _e:
        if not is_gate_abort(_e):
            raise
        log("⛔ 门禁中止（一条龙已停止）：%s" % _e)
    finally:
        safe_release()
    log("红线拉网结束：完成 %d 段（其中 %d 段撞红线），抬升 %d 次，自救成功 %d 次/失败 %d 次，边界收手 %d 次，捡蛋 %d 个"
        % (done, hit, p.lift_count, p.esc_ok, p.esc_fail, p.bound_stops, p.egg_count))
    # ★F442：段配额与失锁空转分开记账，避免「完成 64 段」被误读成「计划段全飞完」。
    if _lost_skip:
        log("   失锁空转 %d 次（不计入段配额）｜本段计划 %d 段%s"
            % (_lost_skip, legs, "｜⚠ 因连续失锁提前收队，本图未扫完" if _early_lost else ""))
    if p.rec:
        log("   " + p.rec.summary())
    return done


def egg_detect(rounds=6):
    """只识别不动人：连续截屏若干次，打印是否看到精灵蛋标记（安全测试用）。"""
    log("=== 精灵蛋 只看不动 识别测试 ===")
    if egg_hunt is None:
        log("egg_hunt 模块不可用，无法识别精灵蛋"); return
    hwnd = find_hwnd()
    if not hwnd:
        log("找不到游戏窗口 %s，退出" % GAME_TITLE); return
    ok = 0
    for i in range(rounds):
        try:
            img = minimap_bound.grab_client(hwnd)
        except Exception as e:
            log("第 %d 次截图失败：%s" % (i + 1, e)); return
        if img is None:
            log("第 %d 次抓屏失败（游戏窗口不可见/最小化），跳过本次" % (i + 1)); continue
        t0 = time.time()
        e = egg_hunt.find(img)
        ms = (time.time() - t0) * 1000
        if e:
            ok += 1
            if e.kind == "pin":
                log("第 %d 次：识别到 %s（远处UI尺寸固定，距离见画面文字）（%.0fms）"
                    % (i + 1, e.desc(), ms))
            else:
                log("第 %d 次：识别到 %s，估算距离约 %.1fm（%.0fms）"
                    % (i + 1, e.desc(), EGG_PX_M / max(1.0, float(e.h)), ms))
        else:
            log("第 %d 次：没看到蛋标记（%.0fms）" % (i + 1, ms))
        time.sleep(0.4)
    log("识别测试结束：%d/%d 次看到蛋（本模式不发任何按键，人物不会动）" % (ok, rounds))


def egg_probe(steps=8, deg=45.0):
    """远处"发现蛋"UI 标定探测：原地小步转一圈，只记录、不捡蛋、不飞走。
    目的：一次性确认两件事
      ① UI 图标在屏幕上会不会随转向平移（世界投影型）还是几乎钉死（固定锚点型）；
      ② UI 上那个绿箭头在转向时怎么变（是否才是真正的方向提示）。
    跑完把日志发出来，就能确定"该按图标居中"还是"该按绿箭头转向"。
    """
    log("=== 远处发现蛋 UI 标定探测（原地转一圈：%d 步 × %.0f°，不飞走）===" % (steps, deg))
    if egg_hunt is None or minimap_bound is None:
        log("egg_hunt/minimap_bound 不可用，无法探测"); return
    hwnd = find_hwnd()
    if not hwnd:
        log("找不到游戏窗口 %s，退出" % GAME_TITLE); return
    if not activate(hwnd, 4.0):
        log("游戏切不到前台，退出（不向非游戏窗口发键）"); return
    try:
        img = minimap_bound.grab_client(hwnd)
    except Exception as e:
        log("截图失败：%s" % e); return
    if img is None:
        log("截图失败：抓不到游戏画面（窗口最小化或句柄失效），退出"); return
    Hp, Wp = img.shape[0], img.shape[1]
    px_deg = max(8.0, Wp / 65.0)          # 65° 水平视野，按客户区宽度自适应
    step_px = int(round(deg * px_deg))
    log("客户区 %dx%d，每步 mouse_move %+dpx（≈%.0f°）" % (Wp, Hp, step_px, deg))
    out_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "probe")
    try:
        os.makedirs(out_dir, exist_ok=True)
    except Exception:
        pass
    rows = []
    try:
        for k in range(steps):
            pr = panic()
            if pr:
                raise KeyboardInterrupt("急停：" + pr)
            e = None
            try:
                e = egg_hunt.find(minimap_bound.grab_client(hwnd))
            except Exception as ex:
                log("   第 %d 步截图/识别异常：%s" % (k + 1, ex))
            if e is None:
                rows.append((k + 1, k * deg, None))
                log("   步%-2d 转%3.0f°  没看到 UI" % (k + 1, k * deg))
            else:
                dx = e.cx - Wp * 0.5
                dy = e.cy - Hp * 0.5
                rows.append((k + 1, k * deg, e))
                ar = e.arrow or {}
                log("   步%-2d 转%3.0f°  %s (%d,%d) 偏中心(%+.0f,%+.0f) 尺寸%dx%d"
                    " 绿箭头ang=%.0f° tip=%.0f° px=%d"
                    % (k + 1, k * deg, "UI" if e.kind == "pin" else "蛋壳",
                       e.cx, e.cy, dx, dy, e.w, e.h,
                       ar.get("ang", float("nan")), ar.get("tip", float("nan")), ar.get("n", 0)))
                try:
                    from PIL import Image
                    x0 = max(0, e.cx - e.w // 2 - 10); y0 = max(0, e.cy - e.h // 2 - 10)
                    x1 = min(Wp, e.cx + e.w // 2 + 10); y1 = min(Hp, e.cy + e.h // 2 + 10)
                    Image.fromarray(img[:, :, :]).crop((x0, y0, x1, y1)).resize(
                        ((x1 - x0) * 4, (y1 - y0) * 4)).save(
                        os.path.join(out_dir, "step%02d.png" % (k + 1)))
                except Exception:
                    pass
            pr = panic()
            if pr:
                raise KeyboardInterrupt("急停：" + pr)
            mouse_move(step_px)
            time.sleep(0.85)
    except KeyboardInterrupt as ex:
        log("探测停止：%s" % ex)
    except Exception as _e:
        if not is_gate_abort(_e):
            raise
        log("⛔ 门禁中止（一条龙已停止）：%s" % _e)
    finally:
        safe_release()
        # 转回原朝向
        try:
            mouse_move(int(-step_px * steps))
            time.sleep(0.5)
        except Exception:
            pass
    # ---- 自动结论 ----
    hits = [r for r in rows if r[2] is not None]
    if len(hits) < 2:
        log("探测结论：一圈里看到 UI %d 次，样本不足（UI 可能只在特定朝向可见）" % len(hits))
        return
    cxs = [r[2].cx for r in hits]
    angs = [r[2].arrow["ang"] for r in hits if r[2].arrow]
    cx_span = max(cxs) - min(cxs)
    ang_span = (max(angs) - min(angs)) if angs else 0.0
    log("探测结论：看到 UI %d/%d 步；图标 x 极差 %dpx（%.0f%%画面宽）；绿箭头方位极差 %.0f°"
        % (len(hits), steps, cx_span, 100.0 * cx_span / max(1, Wp), ang_span))
    if cx_span >= 0.15 * Wp:
        log("  → UI 图标随转向在屏幕上平移，属【世界投影型】：可以按图标居中追")
    elif ang_span >= 45:
        log("  → 图标位置几乎不动、绿箭头在转，属【固定锚点型】：必须按绿箭头转向追")
    else:
        log("  → 图标和箭头都没明显变化：UI 可能不是方向指示，或步长/间隔需要调整")
    log("探测截图目录：%s" % out_dir)


def egg_test():
    """精灵蛋识别 / 捡取 / 标记的单次测试（只跑一遍，不扫图）。"""
    log("=== 精灵蛋 识别+捡取+标记 测试 ===")
    if egg_hunt is None:
        log("egg_hunt 模块不可用，无法识别精灵蛋"); return
    if read_pos() is None:
        log("助手本地视觉未定位（不影响识别，但标记会缺坐标）")
    hwnd = find_hwnd()
    if not hwnd:
        log("找不到游戏窗口 %s，退出" % GAME_TITLE); return
    p = Pilot(hwnd, None)
    p.focus()
    log("按键计划：飞到蛋上 → T 下落 → F×%d 捡起 → 自动打标记 → T 再上坐骑升空"
        % EGG_PICK_TIMES)
    log("急停：F10 或 鼠标甩到左上角")
    e = p.egg_scan()
    if e is None:
        e = p.egg_search()
    if e is None:
        log("屏幕上没识别到精灵蛋标记（可能已走远/不在视野），本次不动作")
        return
    log("识别成功 → %s" % e.desc())
    try:
        if p.egg_go(e):
            if p.egg_pick():
                log("测试结束：本进程捡蛋 %d 个；标记文件 %s" % (p.egg_count, MARKS_JSONL))
            else:
                log("测试结束：已到跟前但没捡起（标记仍在），标记文件 %s" % MARKS_JSONL)
        else:
            log("测试结束：没能确认到蛋跟前，未按 T 下落、未按 F 捡取（不发多余按键，避免越追越远）")
    except KeyboardInterrupt as ex:
        log("停止：%s" % ex)
    except Exception as _e:
        if not is_gate_abort(_e):
            raise
        log("⛔ 门禁中止（一条龙已停止）：%s" % _e)
    finally:
        safe_release()


def _plan(p0, region, legs, leg_m, lane_m):
    """只做地图内航线规划预览，不向游戏发任何按键。"""
    poly = region["outline"]
    cur = p0
    axis = p0.h
    lane = axis + 90.0
    log("【规划预览·不动人物】起点 %r 距边界 %.0fm" % (p0, region_map.dist_to_edge((p0.x, p0.y), poly)))
    total, n = 0.0, 0
    for i in range(legs):
        seg = max(0.0, min(leg_m, region_map.ray_reach((cur.x, cur.y), axis, poly) - BOUND_MARGIN))
        if seg < 25:
            axis += 180.0
            seg = max(0.0, min(leg_m, region_map.ray_reach((cur.x, cur.y), axis, poly) - BOUND_MARGIN))
            log("  航段%d 前方不足，改向 %.0f°" % (i + 1, axis % 360))
        if seg < 25:
            log("  航段%d 区域内已无可用航程，停止规划" % (i + 1)); break
        cur = Pos(cur.x + seg * math.cos(math.radians(axis)),
                  cur.y - seg * math.sin(math.radians(axis)))
        total += seg; n += 1
        log("  航段 %d/%d 方位 %3.0f° 长 %.0fm → %r 距界 %.0fm"
            % (i + 1, legs, axis % 360, seg, cur, region_map.dist_to_edge((cur.x, cur.y), poly)))
        if i == legs - 1:
            break
        lseg = max(0.0, min(lane_m, region_map.ray_reach((cur.x, cur.y), lane, poly) - BOUND_MARGIN))
        if lseg < 15:
            lane += 180.0
            lseg = max(0.0, min(lane_m, region_map.ray_reach((cur.x, cur.y), lane, poly) - BOUND_MARGIN))
        if lseg < 15:
            log("  换道空间不足，停止规划"); break
        cur = Pos(cur.x + lseg * math.cos(math.radians(lane)),
                  cur.y - lseg * math.sin(math.radians(lane)))
        total += lseg
        log("     换道 %3.0f°  %.0fm → %r" % (lane % 360, lseg, cur))
        axis += 180.0
    log("规划 %d 段，总里程 %.0fm，全程限制在【%s】边界内（安全边距 %.0fm）"
        % (n, total, region["name"], BOUND_MARGIN))


def _scan_plan(p0, region, lane_m=LANE_METERS, radius=None, max_km=None):
    """按区域轮廓生成覆盖扫描段，只保留起点附近、且完全在区域内的航段。"""
    poly = region["outline"]
    segs, deg = region_map.build_scan(poly, lane=lane_m, margin=BOUND_MARGIN)
    segs.sort(key=lambda s: math.hypot((s[0] + s[2]) / 2 - p0.x, (s[1] + s[3]) / 2 - p0.y))
    out, total = [], 0.0
    budget = (max_km * 1000.0) if max_km else None
    for (x1, y1, x2, y2) in segs:
        if radius and radius > 0:
            dx, dy = x2 - x1, y2 - y1
            L = math.hypot(dx, dy)
            if L < 20:
                continue
            ux, uy = dx / L, dy / L
            fx, fy = x1 - p0.x, y1 - p0.y
            b = fx * ux + fy * uy
            c = fx * fx + fy * fy - radius * radius
            disc = b * b - c
            if disc <= 0:
                continue
            sq = math.sqrt(disc)
            s0, s1 = max(0.0, -b - sq), min(L, -b + sq)
            if s1 - s0 < 30:
                continue
            x1, y1 = x1 + ux * s0, y1 + uy * s0
            x2, y2 = x1 + ux * (s1 - s0), y1 + uy * (s1 - s0)
        L = math.hypot(x2 - x1, y2 - y1)
        if budget is not None and total + L > budget:
            break
        # 二次校验：两端点必须在区域内且留足边距
        if not (region_map.point_in_poly((x1, y1), poly) and region_map.point_in_poly((x2, y2), poly)):
            continue
        if min(region_map.dist_to_edge((x1, y1), poly), region_map.dist_to_edge((x2, y2), poly)) < BOUND_MARGIN * 0.5:
            continue
        out.append((x1, y1, x2, y2))
        total += L
    return out, deg, total


def scan_run(p, p0, region, lane_m, radius, max_km, legs=None, dry_run=False):
    segs, deg, total = _scan_plan(p0, region, lane_m, radius, max_km)
    log("扫描规划：主方向 %.0f°  航段 %d 条  总里程 %.0fm%s"
        % (deg, len(segs), total, ("  半径限制 %.0fm" % radius) if radius else ""))
    if legs:
        segs = segs[:legs]
    if dry_run:
        for i, (x1, y1, x2, y2) in enumerate(segs[:40]):
            log("  %2d 段 (%.0f,%.0f)→(%.0f,%.0f) %.0fm 距界%.0fm"
                % (i + 1, x1, y1, x2, y2, math.hypot(x2 - x1, y2 - y1),
                   min(region_map.dist_to_edge((x1, y1), region["outline"]),
                       region_map.dist_to_edge((x2, y2), region["outline"]))))
        if len(segs) > 40:
            log("  ... 其余 %d 段略" % (len(segs) - 40))
        return
    done = 0
    skip = 0
    misses = 0
    tp_reloc = 0                 # 失锁兜底传送次数（2026-12-07 16:32 新增）
    for i, (x1, y1, x2, y2) in enumerate(segs):
        cur = read_pos()
        if cur is None:
            # ★ 2026-12-06 修：这里原来只有 time.sleep(2) + continue，一句日志都不打。
            #   大地图没收起来（或 AP 定位没恢复）时 read_pos 全程返回 None，脚本就把
            #   剩下的航段全部"跳过"，然后干净利落地打印"扫描结束"，边界收手 0 次。
            #   老板看到的现象就是：人物前进一点 → 彻底不动 → 没有任何报错。
            misses += 1
            try:
                _st = local_state().get("state")
            except Exception:
                _st = "?"
            log("  ⚠ %d/%d 段 读不到定位（本地=%s）第 %d 次" % (i + 1, len(segs), _st, misses))
            if misses == 1:
                _recover_lost_pos()
            if misses == 2:
                log("  ↺ 第 2 次仍读不到 → 再来一轮认画面收敛")
                _recover_lost_pos()
            cur = read_pos()
            if cur is None:
                # v26：关图/收敛后小地图要几秒才被 AP 重新锁上，别立刻判死
                for _w in range(6):
                    time.sleep(1.0)
                    cur = read_pos()
                    if cur is not None:
                        log("  ✓ 收敛 %.0fs 后重新定位 (%.0f, %.0f)" % (_w + 1.0, cur.x, cur.y))
                        break
            if cur is None:
                if misses >= 3:
                    # 2026-12-07 16:32：原来这里直接 break 停掉整轮扫描。
                    # 实测 fls 洞内失锁后 AP 永远"小地图不可见"，一晚只跑 1~3 段就收工。
                    # 改成先传送兜底把人拉回能定位的地方，再从下一段继续；兜底 4 次仍不行才停。
                    if tp_reloc < 4:
                        tp_reloc += 1
                        # 2026-12-08 老板口径：扫图按传送门划分区域，哪段出问题就回传到
                        #   管这一段的那扇门。本段起点 (x1,y1) 是规划坐标，与 tp_truth 的
                        #   world 同域，直接就近选门；账本里的门若在本区则优先。
                        _gc = _gate_ledger() or {}
                        _gp = _gc.get("node") if str(_gc.get("zone") or "") == str(
                            (region or {}).get("group") or "") else None
                        log("  ↻ 连续 %d 次读不到定位 → 传送兜底复位（第 %d/4 次），本段跳过"
                            "（事发段起点 (%.0f,%.0f)%s）"
                            % (misses, tp_reloc, x1, y1, ("，回传传送门 %s" % _gp) if _gp else ""))
                        skip += 1
                        if _tp_relocate_scan(region, prefer=_gp, xy=(x1, y1)):
                            if (_TP_LAND or {}).get("pos") is not None:
                                misses = 0
                                continue
                            # ★F338/P0-b：按钮点了就算传送成功，但落地还没重锁。
                            #   不能再当"兜底失败"往下走（会立刻再判失锁、再触发兜底）。
                            log("  ↻ 传送已点到（P0-b 判成功）但落地还没出坐标 → 就地扰动等定位（最多 60s）")
                            if _wait_pos_stir(60.0, "兜底后等定位") is not None:
                                misses = 0
                                continue
                            log("  ✖ 传送后 60s 仍无坐标（人已在该传送门附近）→ 停止扫描")
                            break
                        log("  ↻ 传送兜底未恢复定位，继续尝试下一步")
                    log("  ✖ 连续 %d 次读不到定位（存活兜底已用 %d 次）→ 停止扫描" % (misses, tp_reloc))
                    break
                time.sleep(1.5)
                continue
        misses = 0
        a, b = Pos(x1, y1), Pos(x2, y2)
        L = a.dist(b)
        deg = bearing(a, b)
        ux = (x2 - x1) / L
        uy = (y2 - y1) / L
        # v26：本段内允许"重挂线"最多 3 次。
        #   旧口径一遇到偏线 >120m 或传送脱困把人甩走，就直接 skip 掉本段，
        #   于是"扫了一段 → 被传送兜底 → 剩下全跳过 → 打印扫描结束"，
        #   整轮覆盖等于白跑。现在改成：偏线在可纠正范围内就先垂直靠回规划线，
        #   推进途中被传送兜底则按新落点重挂线续飞，只有偏得太远才真跳过。
        _state = "skip"      # skip / done / partial
        for _try in range(4):
            cur = read_pos()
            if cur is None:
                misses += 1
                log("  %d 段 重挂线时读不到定位（第 %d 次）" % (i + 1, misses))
                if misses >= 3:
                    break
                time.sleep(1.5)
                continue
            misses = 0
            # 不飞到段起点，而是从当前点沿段方向走到"终点垂足"：形成与规划线平行的实际航段
            dot = (x2 - cur.x) * ux + (y2 - cur.y) * uy
            off = abs((cur.x - x1) * uy - (cur.y - y1) * ux)   # 当前点偏离规划线的垂距
            if dot <= 15:
                skip += 1
                log("  %d 段 已在终点之后（%.0fm），跳过" % (i + 1, -dot))
                _state = "skip"
                break
            if off > SCAN_REJOIN_M:
                if off > SCAN_REJOIN_MAX_M:
                    # 2026-12-07 16:55：偏线一超 700m，旧逻辑整段跳过 —— fls 实测一轮下来
                    # 8 段能连着跳过 7 段，等于整轮白飞。改成斜穿直飞本段终点，
                    # 走廊扫不到整段，至少把终点一带扫到，不再空转。
                    _d = math.hypot(x2 - cur.x, y2 - cur.y)
                    _dz = bearing(cur, Pos(x2, y2))
                    log("  %d 段 偏线 %.0fm 超阈值(>%.0fm) → 改为斜穿直飞终点 (%.0f,%.0f) %.0fm"
                        % (i + 1, off, SCAN_REJOIN_MAX_M, x2, y2, _d))
                    if abs(wrap(_dz, cur.h)) > 20:
                        _, _r2 = p.align(_dz, tol=15, rounds=4)
                        log("     对齐 %.0f° 残余 %.0f°" % (_dz % 360, _r2))
                    _, mv, why = p.advance(_d, Pos(x2, y2), deg=_dz)
                    log("     推进 %.0fm %s" % (mv, why))
                    done = i + 1
                    _state = "done"
                    break
                t = max(0.0, min(1.0, ((cur.x - x1) * ux + (cur.y - y1) * uy) / L))
                foot = Pos(x1 + ux * L * t, y1 + uy * L * t)
                log("  %d 段 偏线 %.0fm → 先垂直靠回规划线 (%.0f,%.0f)" % (i + 1, off, foot.x, foot.y))
                p.advance(min(off + 40.0, 500.0), foot, deg=bearing(cur, foot))
                # v26：靠回后复核偏线，涨了就说明没靠上去，下一次循环会按新位置重算
                _c2 = read_pos()
                if _c2 is not None:
                    _off2 = abs((_c2.x - x1) * uy - (_c2.y - y1) * ux)
                    log("     靠回后偏线 %.0fm（原 %.0fm）%s"
                        % (_off2, off, "→ 收敛" if _off2 < off else "→ 没收敛"))
                continue
            tgt = Pos(cur.x + ux * dot, cur.y + uy * dot)
            if abs(wrap(deg, cur.h)) > 20:
                _, resid = p.align(deg, tol=15, rounds=4)
                log("  %d 段 对齐 %.0f° 残余 %.0f°" % (i + 1, deg % 360, resid))
            log("  %d/%d 段 方位 %.0f° 沿段 %.0fm（偏线 %.0fm）→ (%.0f,%.0f)"
                % (i + 1, len(segs), deg % 360, dot, off, tgt.x, tgt.y))
            _, mv, why = p.advance(dot, tgt, deg=deg)
            log("     推进 %.0fm %s" % (mv, why))
            done = i + 1
            if ("传送脱困" in why or "地形脱困" in why) and mv < dot * 0.7:
                log("  %d 段 推进被打断（%.0f/%.0fm）→ 按新落点重挂线续飞" % (i + 1, mv, dot))
                _state = "partial"
                continue
            _state = "done"
            break
    log("扫描结束：完成 %d 段，跳过 %d 段，抬升 %d 次，边界收手 %d 次，失锁兜底传送 %d 次"
        % (done, skip, p.lift_count, p.bound_stops, tp_reloc))


def _recover_lost_pos():
    """read_pos 读不到时的自查自救：拉回前台 + 确认大地图已关。

    最常见原因就是 M 大地图没收起来（AP 只能报"小地图不可见/搜索中"），
    其次才是游戏还在加载。这里按 M 前会先看小地图是否已可见，不会把图又开开。
    2026-12-07 16:32：先认画面再决定要不要关图。实测失锁时画面本来就是 3D 世界
      （aa_ui 判 world 0.90+），旧逻辑照样调 tp_map.close_map，verify 判不过就刷
      "大地图关图失败，地图仍在屏幕上"，误导排查方向；这里改成界面已是 world 就直接返回。
    """
    hwnd = None
    try:
        hwnd = find_hwnd()
        if hwnd:
            activate(hwnd, 3.0)
    except Exception as e:
        log("   自救：激活窗口异常 %s" % e)
    if not hwnd:
        log("   自救：找不到游戏窗口，跳过关图")
        return False
    try:
        import aa_ui as _aa
        _pr = _aa.probe(tag="自救认画面", log=None)
        _sc = (_pr or {}).get("scene")
        _mp = (_pr or {}).get("map")
        if _sc == "world" and not _mp:
            log("   自救：界面已是 3D 世界（无地图残留）→ 不按 M，改由上层等 AP 重锁")
            return True
        if _sc in ("bigmap",) or _mp:
            log("   自救：认画面为 %s/%s（疑地图残留）→ 按 M 关图" % (_sc, _mp))
    except Exception as e:
        log("   自救：认画面失败 %s（继续按 M 关图）" % e)
    try:
        import tp_map
        ok = tp_map.close_map(hwnd, wait=1.0, verify=True, tries=3)
        log("   自救：大地图关图%s" % ("成功，小地图已恢复" if ok else "失败，地图仍在屏幕上"))
        return ok
    except Exception as e:
        log("   自救：关图异常 %s" % e)
        return False


def _gate_ledger():
    """读「人现在站在哪个传送门」账本（marks/hg_pos.json）。

    2026-12-08 老板口径：扫图是按传送门划分区域的 —— 哪个门出问题就回传哪个门。
    账本由 homegate.save_pos() 在每次传送落地后写：zone/node/world/src/stale/ts。
    注：这里的 world 与运行期坐标同域，tp_truth 的 coord_calibration 已给出闭式
    映射 map(lng,lat) = scale * world(x,z) + offset，所以 world 可以直接拿来算距离。
    """
    try:
        d = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                        "marks", "hg_pos.json"), encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(d, dict) or not d.get("node"):
        return None
    return d


def _tp_truth(grp):
    """本区传送点真值表（name + world），读不到就返回空表。"""
    try:
        tt = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                         "marks", "tp_truth.json"), encoding="utf-8"))
        return (tt.get("maps", {}).get(grp, {}) or {}).get("teleports", []) or []
    except Exception:
        return []


def _gate_order(grp, prefer=None, xy=None):
    """排「先试哪个传送门」：出问题的那个门排第一，其余按离事发点的距离由近到远。

    2026-12-08 修：旧版把本区传送点 random.shuffle 打散，实测会在 A 门附近失锁却
    把角色送去 B 门（几百米外），落地等于白跑一段。现在 prefer（出问题的门）优先，
    没有 prefer 但有事发坐标 xy 就按 world 距离升序；两者都没有才退回打散。
    """
    tps = _tp_truth(grp)
    names = [t.get("name") for t in tps if t.get("name")]
    if not names:
        return []
    dist = {}
    if xy is not None:
        try:
            x, y = float(xy[0]), float(xy[1])
            for t in tps:
                nm, w = t.get("name"), t.get("world")
                if not nm or not w or len(w) < 2:
                    continue
                dist[nm] = math.hypot(float(w[0]) - x, float(w[1]) - y)
        except Exception:
            dist = {}
    head = [prefer] if prefer in names else []
    rest = [n for n in names if n != prefer]
    if dist:
        rest.sort(key=lambda n: dist.get(n, 1e18))
    else:
        try:
            import random
            random.shuffle(rest)
        except Exception:
            pass
    return head + rest


def _gate_world(grp, name):
    """该传送门的 world 坐标，落点记账要用。"""
    for t in _tp_truth(grp):
        if t.get("name") == name and t.get("world") and len(t["world"]) >= 2:
            return [float(t["world"][0]), float(t["world"][1])]
    return None


def _live_doc(max_age=180.0):
    """直读 temp/live_pos.json 的原始字段（F333）。

    不走 locate_source.read_live()：那个函数会先过「坐标分阈值」，分数低就整份当没有，
    连游戏自报的 map_name 一起丢掉。这里只卡时效，好让「人在哪张图」拿到当帧文字证据。
    """
    try:
        _p = os.path.join(LOG_DIR, "temp", "live_pos.json")
        with open(_p, encoding="utf-8") as _f:
            _d = json.load(_f)
        if not isinstance(_d, dict):
            return {}
        try:
            _ts = float(_d.get("ts") or 0.0)
            if _ts and (time.time() - _ts) > float(max_age):
                return {}
        except Exception:
            pass
        return _d
    except Exception:
        return {}


def _obs_region():
    """人此刻到底在哪张图 —— 只取「当帧硬证据」，判不出就返回 None（F333）。

    优先级与助手界面 _player_region / zone_lock 口径一致：
      ① live_pos.map_name —— 游戏自己报的城镇名（弗利斯城邦 / 新芽山谷），当帧最硬；
      ② temp/zone_lock.json —— 底图配准或点中带城邦号的门 ID 确认过的锁存（自带 TTL）；
      ③ live_pos.region 字段 / locate_source 最近解 —— 只作弱旁证。
    返回 (区域码 | None, 依据说明)。
    """
    live = _live_doc()
    _nm = str(live.get("map_name") or "")
    if "新芽" in _nm:
        return "xysg", "map_name=%s" % _nm
    if "弗利斯" in _nm:
        return "fls", "map_name=%s" % _nm
    try:
        import zone_lock as _ZL
        _z = _ZL.zone()
        if _z in ("xysg", "fls"):
            return _z, "zone_lock"
    except Exception:
        pass
    _r = str(live.get("region") or "").strip()
    if _r in ("xysg", "fls"):
        return _r, "live.region"
    try:
        import locate_source as _LS
        _p = _LS.last_local_ok()[0]
        _r2 = str((_p or {}).get("region") or "").strip()
        if _r2 in ("xysg", "fls"):
            return _r2, "locate.region"
    except Exception:
        pass
    return None, "判不出"


def _run_region_broadcast():
    """F333 补口：读回 temp/run_region.json 里当前的「任务区广播」值（读不到返回 None）。"""
    try:
        with open(os.path.join(LOG_DIR, "temp", "run_region.json"), "r",
                  encoding="utf-8") as _f:
            _d = json.load(_f)
        _r = str(_d.get("region") or "").strip()
        return _r or None
    except Exception:
        return None


def _align_task_region(why="起手"):
    """F333（2026-12-18 老板）：任务区必须等于「人实际所在的图」。

    事故链（F332）：人在弗利斯，UI/命令行却传了 --region xysg → 前置传送归位按 xysg
    找门，两图坐标空间重叠 49.2%，门点不到 → unknown 被当成功放行 → 全程空转。
    老板口径：「在哪个地区，任务区就是哪个地区」。

    做法：拿当帧硬证据（map_name > zone_lock > region）给 REGION_CODE/REC_KEY/
    NODES_JSON/EXPLORED_PNG 一次性收口，并刷新 run_region.json（别再用旧任务区
    广播去误导界面）。判不出（家园区/无证据）→ 一律不动，任务区保持 --region
    即 UI 所选图（老板：「家园就先保持默认，飞往 UI 上选择的地图」）。

    返回 (任务区, 是否被改写, 依据)。幂等，可多处调用。
    """
    global REGION_CODE, REC_KEY, NODES_JSON, EXPLORED_PNG
    _cur = str(REGION_CODE or "").strip()
    _reg, _src = _obs_region()
    if not _reg:
        log("   🧭 F333 任务区锁定（%s）：判不出人在哪张图 → 任务区保持 %s"
            % (why, _cur or "自动判定"))
        return _cur, False, _src
    if _cur == _reg:
        # F333 补口（2026-12-18 09:40 真机实测发现）：REGION_CODE 一致 ≠ 账本一致。
        # ① gap_sweep 这类独立进程只改 REGION_CODE、不改 REC_KEY，广播就会写错图；
        # ② 上一轮留下的 run_region.json 可能是旧图（实测 09:24 一轮人在 fls、广播仍
        #   是 xysg），界面读 hint 会被带偏。这里只做「对齐」，REGION_CODE 一个字不动。
        _fixed = False
        if str(REC_KEY or "").strip() != _reg:
            REC_KEY = _reg
            _fixed = True
        if _reg in ("xysg", "fls"):
            _nodes = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "marks", "nodes_%s.json" % _reg)
            _expl = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "mapcore", "data", "explored", "%s.png" % _reg)
            if NODES_JSON != _nodes:
                NODES_JSON = _nodes
                _fixed = True
            if EXPLORED_PNG != _expl:
                EXPLORED_PNG = _expl
                _fixed = True
        _bc = _run_region_broadcast()
        if _fixed or _bc != _reg:
            try:
                _touch_run_region(force=True)   # 把陈旧广播改成真实图
            except Exception:
                pass
        log("   🧭 F333 任务区锁定（%s）：人在 %s（%s），任务区一致%s"
            % (why, _reg, _src,
               "（账本/广播已对齐）" if (_fixed or _bc != _reg) else "，不改"))
        return _cur, _fixed, _src
    log("   🧭 F333 任务区收口（%s）：命令行/UI 给的是 %s，但人在 %s（%s）→ 任务区改为 %s"
        % (why, _cur or "未指定", _reg, _src, _reg))
    REGION_CODE = _reg
    REC_KEY = _reg
    if _reg in ("xysg", "fls"):
        NODES_JSON = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "marks", "nodes_%s.json" % _reg)
        EXPLORED_PNG = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                    "mapcore", "data", "explored", "%s.png" % _reg)
    try:
        import sparkle_watch as _swr
        _swr.set_region(_reg)
    except Exception:
        pass
    try:
        _touch_run_region(force=True)      # 任务区广播立刻改成真实图，别再喂旧值给界面
    except Exception:
        pass
    return _reg, True, _src


def _reloc_region():
    """起点取不到坐标时用：不依赖当前坐标猜出传送兜底要的区域组。

    优先级：--region 指定 > 内置本地状态里的区域码 > 传送门账本里的 zone > None。
    返回 dict（可带 "group"），直接喂给 _tp_relocate_scan。
    """
    code = REGION_CODE
    if not code:
        try:
            code = ap_state().get("region")
        except Exception:
            code = None
    if not code:
        # 2026-12-08：起点完全没坐标时 --region 和本地状态都可能为空，旧版这里直接
        # 返回 None → 兜底拿不到区域组 → 整轮退出（就是"刚开扫就退"那种）。现在用
        # 「我最后站的那个传送门」所属区兜底。
        _g = _gate_ledger()
        if _g:
            code = _g.get("zone")
    if not code:
        return None
    try:
        import region_map as _rm
        r = _rm.find_region_by_name(code)
        if r:
            return r
    except Exception:
        pass
    return {"group": code}


# ---------------- F338：传送成功口径 + 传送落地坐标（老板 2026-12-18 P0-b / P1） ----------------
# 老板口径：**点到传送按钮就是传送成功**。落地读不到坐标只代表小地图还没重锁，不等于没传出去。
# 旧版把"落地读不到定位"当失败（return False），上层于是作废前置归位、沿用传送前旧坐标开扫：
# 12-18 那轮人已经在「执言者祭坛·简易节点 (1506,242)」，程序却按老位置 (3516,4630) 铺 400 段。
_TP_LAND = {"pos": None, "gate": None, "grp": None, "t": 0.0, "sent": False}


class _NoVisit(Exception):
    """F338：传送到访登记专用的"本轮不登记"跳过信号（不打印、不外抛）。"""
TP_RETRY_COOL = 90.0     # s：刚点过传送按钮但还没出坐标 → 冷却期内不重复传送（防连环传送）
TP_STIR_YAW = 240        # px：落地等定位时的水平转视角幅度（锁视角只锁垂直，水平自由）
TP_STIR_WALK = 0.20      # s：扰动时方向键短脉冲时长
TP_STIR_DIRS = ("W", "S", "A", "D")
_TP_STIR = {"n": 0}


def _tp_stir(tag=""):
    """传送落地后「等定位」期间的轻扰动（F337）。

    为什么要有：落地后画面常是静止加载帧 / 低特征区，内置模板匹配会一直搜不到坐标；
    旧版这段只有 `time.sleep(2.0)` × 20 的纯等，等满 40s 就判"没定位"（12-18 现场）。
    动作刻意做得很轻：水平左右转视角各一次（锁视角不拦水平）+ 一个方向键短脉冲，
    方向 W/S/A/D 轮换，避免一直推 W 顶在墙/红线上白推。
    不依赖 Pilot 实例（传送链路里没有可靠 p），也不碰俯仰、不改 bound_stops。
    """
    # ★ F340（2026-12-19 老板）：大地图开着 → 一律不扰动。
    #   大地图里鼠标移动会拖着地图视图平移、方向键也可能被地图吃掉，画面动了人没动，
    #   扰动在这里只会制造假变化（正是"拖拽污染"的源头之一）。直接返回 None。
    if _bigmap_pause():
        return None
    _TP_STIR["n"] += 1
    n = _TP_STIR["n"]
    # ★注意：**不能转回原位**。正反各转一次虽然中途画面变了，但读完立刻回到原样，
    #   模板匹配面对的仍是那张静止图，等于白扰动。改成单向净旋转、奇偶轮交替方向，
    #   保证每次扰动结束时画面角度都与上次不同（后续 align/advance 会把航向拉回来）。
    yaw = int(TP_STIR_YAW if (n % 2) else -TP_STIR_YAW)
    try:
        mouse_move(yaw)
        time.sleep(0.15)
    except Exception:
        pass
    d = TP_STIR_DIRS[(n - 1) % len(TP_STIR_DIRS)]
    try:
        key_down(VK[d])
        time.sleep(TP_STIR_WALK)
        key_up(VK[d])
    except Exception:
        pass
    finally:
        try:
            release_all()
        except Exception:
            pass
    time.sleep(0.2)
    return d


def _wait_pos_stir(max_s=60.0, tag="等定位", step=3.0):
    """F338 配套：传送按钮已点（=传送成功）但小地图还没重锁时，用它等坐标。

    只做两件事：短睡 + 周期性轻扰动换帧。**不再纯等** —— 落地静止画面下
    内置模板匹配会一直搜不到（12-18 现场 40s 空等），必须靠扰动制造新帧。
    读到坐标会同时写进 _TP_LAND["pos"]（上层起点直接可用）。
    """
    t0 = time.time()
    k = 0
    while time.time() - t0 < float(max_s):
        time.sleep(float(step))
        c = read_pos()
        if c is not None:
            try:
                _TP_LAND["pos"] = c
            except Exception:
                pass
            return c
        if k % 2 == 0:
            _tp_stir(tag)
        k += 1
    return None



def _tp_fail_settle(tag="tpfail", log_=None):
    """★F443：传送失败出口的界面收口（唯一实现见 tp_goto.settle_after_fail）。

    口径（与 tp_goto.goto 成功分支同一套，不许另写一份）：
      scene=bigmap → tp_map.close_map（按 M 关图，自带「图还开着吗」前置复核，已关则零按键）
      scene=menu   → aa_ui.to_world（ESC 回世界）
      scene=world  → 一个键都不按
      判不出/None/异常 → 只打一行日志，一个键都不按
    取帧走 aa_ui（client=True 客户区帧），不复用 map_open_now / 全屏帧。
    绝不「失败就无条件按 M」：M 是开关，盲按会把刚回到的世界推进地图。
    """
    lg = log_ or log
    try:
        import tp_goto as _tg
        return _tg.settle_after_fail(tag, log=lg)
    except Exception as e:
        lg("   [收口] %s 失败收口异常（不按键）：%s" % (tag, e))
        return None


def _tp_relocate_scan(region, log_=None, prefer=None, xy=None):
    """失锁兜底续扫：回传到「出问题的那个传送门」，把角色拉回能定位的区域。

    2026-12-07 16:32：实测 fls 扫到洞内/无特征地形时必然"小地图不可见"，
    地形脱困（爬山）也救不回来，旧逻辑连续 3 次读不到就整轮停扫 —— 一晚只跑 1~3 段。

    2026-12-08（老板口径）：扫图按传送门划分，**哪个门出问题就回传哪个门**，不再
    在本区传送点里随机打散。prefer = 出问题的门名；xy = 事发坐标（段起点或最后
    已知位置），用来在没点名时按 world 距离就近选门。
    """
    lg = log_ or log
    grp = (region or {}).get("group")
    if grp and str(grp).startswith("tc-"):
        # region["group"] 是 AP 的 tc-xxx 组码（fls=tc-101000 / xysg=tc-100000），
        # tp_truth.json 的键是 fls/xysg，这里反查一次。
        try:
            import region_map as _rm
            for _k, _v in (_rm.REGION_GROUPS or {}).items():
                if _v == grp:
                    grp = _k
                    break
        except Exception as e:
            lg("   传送兜底：组码反查失败 %s" % e)
    if not grp:
        lg("   传送兜底：无区域组信息，跳过")
        return False
    names = _gate_order(grp, prefer=prefer, xy=xy)
    if not names:
        lg("   传送兜底：%s 无传送点记录" % grp)
        return False
    # ★F287：prefer 点名「可传送 BOSS/幻兽点」时，_gate_order 只在 12 个简易节点里找，
    #   会静默丢掉这个点名（head=[]），于是 BOSS 传送永远执行不到。这里把它插到队首，
    #   tp_goto.goto 自 F244 起能走「面板点名」通道传送 BOSS；失败时循环自然退回普通门兜底。
    if prefer and prefer not in names:
        try:
            if any(str(prefer) == str(t.get("name")) for t in _tp_seed_pool(grp)):
                names = [str(prefer)] + list(names)
                lg("   传送兜底：点名目标 %s 是 BOSS/幻兽点（不在简易节点表）→ 插到队首" % prefer)
        except Exception:
            pass
    if prefer and prefer in names:
        lg("   传送兜底：事发传送门 = %s（优先回传该门）" % prefer)
    elif xy is not None:
        lg("   传送兜底：未点名 → 按事发点 %r 就近排序，首选 %s" % ((xy[0], xy[1]), names[0]))
    # ★ 2026-12-08 老板口径：**点到传送按钮就是传送成功**。
    #   旧写法 `if not r: continue` 把"落地读不到坐标"当成"没传成"，于是连传 4 个门
    #   都不飞 —— 这就是"传送好多次、不起飞"的直接原因。现在改成：
    #     · 拿了 TP_SENT 哨兵（按钮已点）→ 只等定位恢复，绝不换门；
    #     · 只有连传送按钮都没点到，才算该门失败，允许再换 1 个门（总共最多 2 个 = 重传 1 次）。
    # ★F338：P0-b 改判成功后，上层可能在"没坐标"状态下再次进来 → 会变成连环传送。
    #   这里加冷却：上次点按钮不久且仍未出坐标，就不重传，改为原地扰动等定位。
    if _TP_LAND["t"] and (time.time() - float(_TP_LAND["t"])) < TP_RETRY_COOL \
            and _TP_LAND["pos"] is None:
        lg("   传送兜底：%.0fs 前刚点过传送按钮、至今仍未出坐标 → 不重传门，就地扰动等定位（最多再等 24s）"
           % (time.time() - float(_TP_LAND["t"])))
        _c = _wait_pos_stir(24.0, "冷却期扰动", 2.0)
        if _c is not None:
            lg("   传送兜底：冷却期扰动后恢复定位 (%.0f, %.0f)" % (_c.x, _c.y))
            return True
        # ★F443：失败出口收口 —— 冷却期扰动失败后上层会「继续原地拉网」，
        #   若人还停在大地图/菜单上，后面每个按键都打在图/面板上。先认界面再收口。
        _tp_fail_settle("兜底冷却失败", lg)
        return False
    _gate_tried = 0
    # ★F328（2026-12-18）：跨区前置 —— 复用的就是 tp_teleport.do_teleport 里那套
    #   _ensure_zone（反查画面在哪个城邦 → 不在目标区就 homegate.to_zone 切过去）。
    #   旧代码从这里直接 tp_goto.goto() 短路进 mapsafe.ensure_map，一旦 --region 与
    #   角色实际所在城邦不一致（12-18 那轮：人留在 fls，命令行却是 --region xysg），
    #   ensure_map 永远配不上 → F273 自愈按 M → 外层重开又按 M，UI 上地图反复切换，
    #   传送按钮一次都点不到。这就是「以前多次在这个地方能传出去、现在传不出去」的分水岭：
    #   老路走的是 do_teleport（含跨区前置），后加的「前置传送归位」走的是这条直连小路（不含）。
    try:
        import mapsafe as _msf
        _msf.clear_zone_mismatch()      # 判区要从干净状态开始，别被上一轮熔断挡住
    except Exception:
        pass
    try:
        import tp_teleport as _tpt
        _zok, _zhow = _tpt._ensure_zone(grp)
        if not _zok:
            lg("   传送兜底：跨区前置失败（%s）→ 不盲点传送，交上层" % _zhow)
            # ★F443：失败出口收口。跨区前置（_ensure_zone）内部会开图反查画面在哪个城邦，
            #   失败时人极可能停在大地图/菜单上 → 交上层前先按界面收干净。
            _tp_fail_settle("兜底跨区前置失败", lg)
            return False
        if _zhow in ("same", "switched"):
            lg("   传送兜底：跨区前置通过（%s）→ 按点名传送" % _zhow)
            try:
                import mapsafe as _msf2
                _msf2.clear_zone_mismatch()     # 已在目标区，撤掉区域不符熔断
            except Exception:
                pass
    except Exception as e:
        lg("   传送兜底：跨区前置异常（继续原流程）：%s" % e)
    for nm in names[:2]:
        _gate_tried += 1
        try:
            lg("   传送兜底：尝试 → %s" % nm)
            import tp_goto
            # ★F443：log=None 让这条链路整段静默（goto 的每一次配准/锚点/收口都看不到），
            #   真机上根本没法判断"是没点到按钮还是配准不过"。恢复成 lg，接回外层日志。
            r = tp_goto.goto(grp, nm, tries=2, tag="失锁兜底", log=lg)
        except Exception as e:
            lg("   传送兜底：%s 异常 %s" % (nm, e))
            r = None
        if not r:
            lg("   传送兜底：%s 没传成（传送按钮都没点到）" % nm)
            if _gate_tried >= 2:
                lg("   传送兜底：已重传 1 次，停止换门")
                # ★F443：失败出口收口。此分支是**直接退出函数**（不再换门，所以不存在
                #   "第二个门 ensure_map 重复开图"的问题），退出前按界面收干净再交上层。
                #   幂等：tp_goto.goto 内部失败出口已收过一次，这里再认一次界面，
                #   是世界就一个键都不按（多花一次识图，不会多按一个键）。
                _tp_fail_settle("兜底换门用尽", lg)
                return False
            continue
        if getattr(r, "sent", False):
            lg("   传送兜底：%s 已点传送按钮（落地坐标还没恢复）→ 只等定位，不换门" % nm)
        else:
            lg("   传送兜底：落地 %s %r → 等重锁" % (nm, r))
        # ★F338/P0-b：goto 只要返回了对象，就等于"传送按钮已经点到"= 传送成功。
        #   这里把落地坐标（可能有、也可能还没有）记到模块级 _TP_LAND，交给上层当起点；
        #   sent=True 表示按钮点了但坐标还在恢复中。
        _LAND = None
        try:
            _lp = getattr(r, "pos", None)
            if _lp is not None:
                _LAND = _lp
        except Exception:
            _LAND = None
        _TP_LAND.update({"pos": _LAND, "gate": nm, "grp": grp,
                         "t": time.time(), "sent": bool(getattr(r, "sent", False))})
        # 落地即记账：下次失锁直接按这个门回传，不用再猜（homegate 账本是纯本地，
        # 不涉及外部 map 进程/端口，符合〇I 铁律）。
        try:
            _w = _gate_world(grp, nm)
            if _w:
                import homegate as _hg
                _hg.save_pos(grp, nm, _w, src="reloc")
                lg("   传送兜底：账本已更新 → %s（%s）" % (nm, grp))
        except Exception as e:
            lg("   传送兜底：记账失败 %s" % e)
        # 等待定位恢复：40s（旧 20s 对落地加载/多层面板太短，等不到就换门更糟）
        # ★F337（2026-12-18 老板「定位丢失就小浮动动一动」）：这里不能纯等 —— 落地后
        #   画面是静止加载帧 + 低特征，模板匹配越等越搜不到，等满 40s 只能判"没定位"。
        #   现在每隔几次读插一次极轻扰动（水平转视角 + 方向键轮换短脉冲）换帧。
        _stirs = 0
        for k in range(20):
            time.sleep(2.0)
            c = read_pos()
            if c is not None:
                _TP_LAND["pos"] = c        # ★F338/P1：把落地坐标带出去，上层拿它当起点
                lg("   传送兜底：恢复定位 (%.0f, %.0f)（等 %ds，扰动 %d 次）"
                   % (c.x, c.y, 2 * (k + 1), _stirs))
                return True
            if k in (1, 3, 5, 8, 11, 14, 17):
                _stirs += 1
                _sd = _tp_stir(nm)
                lg("   传送兜底：等定位 %.0fs 未出 → 主动扰动第 %d 次（%s 短推 %.2fs + 水平转视角 %dpx）"
                   % (2 * (k + 1), _stirs, _sd, TP_STIR_WALK, TP_STIR_YAW))
        # ★F338/P0-b（老板 2026-12-18 口径：**点到传送按钮就是传送成功**）：
        #   落地读不到坐标只说明"小地图还没重锁"，不代表没传出去，更不能反过来让上层
        #   沿用传送前的旧坐标开扫（12-18 那轮就是这样错位重复扫的）。
        lg("   传送兜底：%s 落地 %.0fs 仍读不到定位（传送本身已成功，不换门重传）→ 按 P0-b 判传送成功"
           % (nm, 40))
        return True
    # ★F443：函数尾失败出口收口 —— 所有门都没点到按钮，退出前按界面收干净；
    #   不收口就走，上层「继续原地拉网」的按键会全打在大地图/菜单上。
    _tp_fail_settle("兜底函数尾", lg)
    return False


def run(legs=LEGS, leg_m=LEG_METERS, lane_m=LANE_METERS, dry_run=False,
        scan=False, radius=None, max_km=None, mm_scan=False):
    # ★ F444（2026-12-25 老板「图片量太大了」）：不管从哪个入口起扫，先清一次旧截图。
    _temp_clean_once()
    # ★ F356→F357（2026-12-21 老板「一键扫荡无法开始 / 起来即失败 / 原来能用现在不能用」）：
    #   起手做一次只读权限自检，但**只警告、不返回 4、不弹拦截**，直接进入 12-20 的可用路径。
    #   dry_run 只算路不动键，本来也照跑。
    if not dry_run:
        try:
            audit_input_rights(stage="fly_sweep 起手")
        except Exception as _e:
            log("   ⚠ 输入权限自检异常（忽略，继续飞）：%s" % _e)
    # ★ F333（2026-12-18 老板「在哪个地区这个选项就跳到哪个地图」）：开扫第一件事
    #   把任务区收口到人实际所在的图。--region 是 UI 传下来的，定位/锁存一旦与它
    #   冲突就必须以人为准，否则下面的前置传送归位会按错误的图找门（F332 事故）。
    try:
        _align_task_region("fly_sweep 起手")
    except Exception as _e:
        log("   ⚠ F333 任务区收口异常（忽略，按 --region 继续）：%s" % _e)
    if boss_escape is not None:                 # F284：传送逃离次数上限按"一轮扫图"重算
        try:
            boss_escape.reset("新一轮扫图开始")
        except Exception as _e:
            log("   ⚠ F284 判定复位异常（忽略）：%s" % _e)
    p0 = read_pos()
    if mm_scan and not dry_run:
        # 双击 bat 后控制台会抢前台，小地图不可见就读不到坐标：先把游戏拉回前台再读
        hwnd0 = find_hwnd()
        for k in range(6):
            if p0 is not None and (p0.fresh(3.0) or k >= 3):
                break
            if hwnd0:
                activate(hwnd0, 4.0)
            time.sleep(0.8)
            p0 = read_pos()
            if p0 is None:
                log("   定位未就绪，等游戏回前台 / 小地图可见（第 %d 次）" % (k + 1))
    if p0 is None:
        # ★ 2026-12-08 老板口径：起点取不到坐标不该整轮退出。
        #   扫描中途连续失锁早有「传送到已知传送点复位」兜底（_tp_relocate_scan），
        #   但起点这条路径当时没挂上，所以实测表现为"刚开扫就退出"。
        #   现在起点走同一套：传送落地 → 重读定位 → 继续开扫。
        #   注：无坐标时算不出"最近"传送点（本区传送点表只有地图投影坐标，与运行期
        #   世界坐标不同域），只能按本区传送点表逐点尝试。
        _rg = _reloc_region()
        _gc = _gate_ledger() or {}
        _gp = _gc.get("node") if str(_gc.get("zone") or "") == str(
            (_rg or {}).get("group") or "") else None
        log("起点取不到坐标 → 传送兜底复位（区域 %s%s）"
            % ((_rg or {}).get("group") or "?",
               ("，回传传送门 %s" % _gp) if _gp else ""))
        if _tp_relocate_scan(_rg, log_=log, prefer=_gp):
            # ★F338/P1：优先用传送落地坐标；没有就先扰动换帧再取，绝不再沿用旧值
            p0 = (_TP_LAND or {}).get("pos") or p0
            if p0 is None:
                p0 = _wait_pos_stir(60.0, "起点等定位")
        if p0 is None:
            log("定位不可用：助手本地视觉未出坐标 → 退出（内置定位，不依赖外部 map）"); return 2
    log("起点定位：%r（来源 %s%s）" % (p0, LOCAL_SRC[0] or "?",
                                    "，旧值" if p0.stale else ""))
    if not dry_run:
        # ★ v26（2026-12-07）：扫图记录门禁已去掉，改为只读自检。
        #   依据：APbetterMap v1.7.9 前端明文「每天 04:00（北京时间）清空」，实测 /api/sweep 的
        #   day 与 user.json 的 explore_day 随扫图日自动翻篇，catches 按 day 过滤、覆盖掩码按
        #   explore_day 重置；data/explored/<区域>.png 只是导出快照（12-07 02:16 旧快照有效像素
        #   13.28%，而运行时 /api/explore 只有 6.11%，二者不一致 → 渲染不读 png）。
        #   旧门禁（停 AP -> 删 png -> 起 AP -> 清 strokes）在 v1.7.9 上既失效，又会造成丢定位/
        #   掉前台，故整段移除；此处只读状态、不碰进程、不删任何文件，失败也不中止开扫。
        try:
            # F223：这里原先把区域写死 "fls"，在 xysg 跑出来的「今日已扫 %」是弗利斯的数，
            #   只影响这行自检日志的读数；改成按当前区域取，日志才和真机对得上。
            # F286（2026-12-15 老板第 1 项）：这一行旧口径是"内置内核 day + png 全画布均值"，
            #   04:14 启动时打出「day=2026-12-14 今日已扫 0.0%」，可真机早已过 04:00 日界、
            #   黄层有 1972 格 —— 读数与真实日界不符。现改为"真实日界 + 助手黄层格数"，
            #   内置内核 day 只作对照并标注过期天数。
            _sd = _sweep_day_probe(_cur_region())
            _live_ok = (_sd.get("live_day") == _sd.get("real_day"))
            if _live_ok:
                _cells = _sd.get("live_cells") or 0
                _frac = _sd.get("live_frac")
                _live_desc = "黄层 %d 格 / %s" % (
                    _cells, ("%.2f%%" % (100.0 * _frac)) if _frac is not None else "占比?")
            else:
                _live_desc = "黄层日 %s 与本日不一致，今日已扫按 0 计" % (_sd.get("live_day") or "?")
            if (_sd.get("core_stale") or 0) > 0:
                _core_desc = "已过期 %d 天，仅存档参考，不参与判定" % _sd["core_stale"]
            else:
                _core_desc = "同日，仅存档参考"
            log("扫图日自检：真实日界 day=%s（04:00 分界）｜今日已扫 %s｜内置内核 day=%s（%s）"
                % (_sd.get("real_day") or "?", _live_desc,
                   _sd.get("core_day") or "?", _core_desc))
        except Exception as _e:
            log("扫图日自检：读取失败 %r（不影响开扫）" % (_e,))
    # ★ v18：启动就把 MAP 红线判据状态打出来（老板要"智能扫图不撞墙"，判据必须可见可核）
    try:
        _reg0 = REGION_CODE
        if not _reg0:
            try:
                _reg0 = ap_state().get("region")
            except Exception:
                _reg0 = None
        _mb0 = map_bound.get(_reg0) if (MAP_ENABLE and map_bound is not None) else None
        if _mb0 is not None:
            log("MAP红线判界：%s 场／绕行 %.0fm / 硬停 %.0fm / 小地图假报否决 %.0fm"
                % (getattr(_mb0, "region", "?"), MAP_WARN_M, MAP_HARD_M, MAP_FALSE_MM_M))
        else:
            log("MAP红线判界：不可用 → 仅用小地图判界")
    except Exception as _e:
        log("MAP红线判界：不可用（%s）→ 仅用小地图判界" % _e)
    if mm_scan:
        if dry_run:
            log("红线拉网（预览）：起点 %r 单段 %.0fm 换道 %.0fm 段数 %d" % (p0, leg_m, lane_m, legs))
            return
        hwnd = find_hwnd()
        if not hwnd:
            log("找不到游戏窗口，退出"); return
        p = Pilot(hwnd, None)
        p.focus()
        log("小地图红线守卫：%s 提前绕行 %.0fm / 硬退避 %.0fm（scale %.2f m/px，红线自足不依赖 map）"
            % ("开" if (MM_ENABLE and minimap_bound) else "关",
               BOUND_DETOUR_M, BOUND_HARD_M, MM_SCALE))
        mm_scan_run(p, legs, leg_m, lane_m, p0=p0)
        return
    code = REGION_CODE
    region = None
    if code:
        # v13：支持用中文区域名锁区域，口述名自动归一（"缘岩山脉"→数据里只有"缘岩山地"）
        region = region_map.find_region_by_name(code)
        if region is not None:
            log("按区域名锁定：%s（口述名「%s」→ 数据名「%s」）"
                % (region["name"], code, region_map.normalize_name(code)))
    if region is None:
        if not code:
            try:
                code = ap_state().get("region")
            except Exception:
                code = None
        region = region_map.find_region(p0.x, p0.y, code)
    if region is None:
        log("无法判定所在区域（地图数据缺失），退出"); return
    poly = region["outline"]
    log("区域判定：%s（%s）轮廓 %d 点；当前 %r 距边界 %.0fm"
        % (region["name"], region["group"], len(poly), p0, region_map.dist_to_edge((p0.x, p0.y), poly)))
    if dry_run:
        if scan:
            scan_run(None, p0, region, lane_m, radius, max_km, legs=legs, dry_run=True)
        else:
            _plan(p0, region, legs, leg_m, lane_m)
        return
    hwnd = find_hwnd()
    if not hwnd:
        log("找不到游戏窗口，退出"); return

    p = Pilot(hwnd, region)
    p.focus()
    # 视觉碰撞通道：进程内初始化一次。初始化失败就退回纯 sleep 的旧行为，不阻断飞行。
    global _VIS_PUMP, _VIS_HWND
    if collide_learn is not None and VIS_COLLIDE_ON:
        try:
            collide_learn.init_collide_learn(log_fn=log)
            _VIS_HWND = int(hwnd)
            _VIS_PUMP = True
            log("[视觉碰撞] 通道就绪：推进等待里按 9fps 抓客户区喂 skew 判据"
                "（撞障先抬升 %d 次，再走地形脱困/常规自救）" % VIS_LIFT_MAX)
        except Exception as _e:
            _VIS_PUMP = False
            log("[视觉碰撞] 初始化失败，退回纯坐标判据：%s" % _e)
    if scan:
        try:
            scan_run(p, p0, region, lane_m, radius, max_km, legs=legs)
        except KeyboardInterrupt as e:
            log("停止：%s" % e)
        except Exception as _e:
            if not is_gate_abort(_e):
                raise
            log("⛔ 门禁中止（一条龙已停止）：%s" % _e)
        finally:
            safe_release()
        return
    log("起点 %r  gain=%.4f  段长上限=%.0fm 间距=%.0fm 段数=%d" % (p0, p.gain, leg_m, lane_m, legs))
    if ALT_NEAR:
        log("高度策略：近地巡航+镜头对地（降—呼吸抬，每降 %d 次补 %.2fs 轻抬）——每 %.1fs 微降 %.2fs；地面<%.0f%% 直接低头"
            % (ALT_NEAR_BREATH, ALT_NEAR_LIFT, ALT_NEAR_EVERY, ALT_NEAR_DESC, ALT_GROUND_MIN * 100))
    elif ALT_HOLD:
        log("高度策略：保持高度（只抬不降）——每 %.1fs 轻抬 %.2fs，禁止主动下降" % (ALT_INTERVAL, ALT_LIFT))
    else:
        log("低空巡航：每 %.1fs 压 %.2fs；遇阻空格抬升 %d×%.2fs" % (LOW_INTERVAL, LOW_HOLD, LIFT_ROUNDS, LIFT_HOLD))
    log("扫描模式：%s（全图拉网=高空；老板点名三点低空请走 tp_ring.py，两者不要混用）"
        % MODE_NAMES.get(SWEEP_MODE, SWEEP_MODE))
    log("边界策略 v15：红线自足（不需要 AP/outline 佐证），距界 %.0fm 即提前绕行、%.0fm 硬退避；"
        "不追求贴边扫满，outline 仅航线规划用（安全边距 %.0fm）"
        % (BOUND_DETOUR_M, BOUND_HARD_M, BOUND_MARGIN))
    log("小地图红线守卫：%s（scale %.2f m/px）"
        % ("开" if (MM_ENABLE and minimap_bound) else "关", MM_SCALE))
    if MM_ENABLE and minimap_bound:
        try:
            log("   当前 " + minimap_bound.report(minimap_bound.measure(hwnd=p.hwnd, scale=MM_SCALE), MM_SCALE))
        except Exception as e:
            log("   红线探针异常：%s" % e)


    # ★ F253（老板 2026-12-12）：每次开始飞行前也先传送一次修正视角。
    #   与扫图同口径 —— 视角基准只能由「游戏在传送落地瞬间强制摆正」提供，
    #   F167 的锁视角只是"此后不再动垂直视角"，它不负责把已经歪掉的视角掰回来。
    pre_task_reorient(p, "飞行起手")

    # ★ F218（老板 2026-12-10 真机）：主 main 里 axis 硬写 p0.h，--axis 参数只被旧函数用，
    #   传了也不生效 → 定向冲界验证全部落空（062332 传 101 实际按 h=50 飞）。
    axis = p0.h if AXIS_PREF is None else float(AXIS_PREF) % 360.0
    Pilot._axis = axis
    lane = axis + 90.0
    done = 0
    try:
        for i in range(legs):
            check_mark()
            cur = read_pos()
            if cur is None:
                # ★ F160（老板 2026-12-09）：旧写法是「打印一句 + sleep(3) + continue」，
                #   全程不动画面 → 模板匹配越等越搜不到（日志锚龄 65→122s）。改成主动恢复。
                cur = lose_recover(p, "主循环")
                if cur is None:
                    continue
            seg = max(0.0, min(leg_m, p.reach(cur, axis, leg_m)))
            if seg < 25:
                axis += 180.0; Pilot._axis = axis
                seg = max(0.0, min(leg_m, p.reach(cur, axis, leg_m)))
                log("航段 %d 前方不足，反向 %.0f°，可用 %.0fm" % (i + 1, axis % 360, seg))
            if seg < 25:
                log("区域内已无可用航程，结束"); break
            tgt = Pos(cur.x + seg * math.cos(math.radians(axis)),
                      cur.y - seg * math.sin(math.radians(axis)))
            log("航段 %d/%d 方位 %.0f° 计划 %.0fm → %r" % (i + 1, legs, axis % 360, seg, tgt))
            if i == 0 and abs(wrap(axis, cur.h)) > 25:
                _, resid = p.align(axis, tol=20, rounds=3)
                log("   初始对齐 残余 %.1f°" % resid)
            got, dist, why = p.advance(seg, tgt, deg=axis)
            log("   推进 %.0fm %s" % (dist, why))
            # v22：传送脱困后落点已变，按新落点重算本段并续飞（落地升高已由 after_tp_lift 完成）
            if "传送脱困" in why:
                _c2 = read_pos() or read_pos(timeout=3.0, allow_stale=True)
                if _c2 is not None:
                    if abs(wrap(axis, _c2.h)) > 20:
                        p.align(axis, tol=15, rounds=3)
                        _c2 = read_pos() or _c2
                    _r2 = max(20.0, seg)
                    _t2 = Pos(_c2.x + _r2 * math.cos(math.radians(axis)),
                              _c2.y - _r2 * math.sin(math.radians(axis)))
                    log("   ⇢ 传送脱困落点 %r，按新位置续飞 %.0fm" % (_c2, _r2))
                    _, _d2, _w2 = p.advance(_r2, _t2, deg=axis)
                    log("   续飞 %.0fm %s" % (_d2, _w2))
                    dist += _d2
            # v13：撞界（红线/outline/已记录）就是到边界了，轻抬 + 背向退避，本段放弃，
            #      由下面正常的 axis += 180 掉头；不再沿同方向继续顶。
            if ("红线" in why) or ("边界" in why):
                log("   ⛔ 到达地图边界（%s），本段 %.0fm 后收手，掉头" % (why, dist))
                p.press_lift(1)
                _c = read_pos()
                if _c is not None:
                    _bt = Pos(_c.x + MM_BACK * math.cos(math.radians(axis + 180)),
                              _c.y - MM_BACK * math.sin(math.radians(axis + 180)))
                    _, _bd, _bw = p.advance(MM_BACK, _bt, deg=axis + 180)
                    log("   退避 %.0fm %s" % (_bd, _bw))
            done = i + 1
            if i == legs - 1:
                break
            # 换道（同样受边界约束）
            cur = read_pos()
            if cur is None:
                time.sleep(2); continue
            lseg = max(0.0, min(lane_m, p.reach(cur, lane, lane_m)))
            if lseg < 15:
                lane += 180.0
                lseg = max(0.0, min(lane_m, p.reach(cur, lane, lane_m)))
            if lseg < 15:
                log("   换道空间不足（贴边），结束"); break
            lt = Pos(cur.x + lseg * math.cos(math.radians(lane)),
                     cur.y - lseg * math.sin(math.radians(lane)))
            log("   换道 %.0f° 计划 %.0fm → %r" % (lane % 360, lseg, lt))
            _, ld, lwhy = p.advance(lseg, lt, deg=lane)
            log("   换道推进 %.0fm %s" % (ld, lwhy))
            axis += 180.0
            Pilot._axis = axis
    except KeyboardInterrupt as e:
        log("停止：%s" % e)
    except Exception as _e:
        if not is_gate_abort(_e):
            raise
        log("⛔ 门禁中止（一条龙已停止）：%s" % _e)
    finally:
        safe_release()
    log("结束：完成 %d 段，抬升 %d 次，边界收手 %d 次（其中红线守卫 %d 次）"
        % (done, p.lift_count, p.bound_stops, p.mm_stops))
    log("本次视觉碰撞：%s" % vis_stats())
    # ★ F286（老板第 4 项）：把 F284 脱战判定的全轮账本打到日志收尾，判断题不再靠猜。
    #   重点看 best_score：接近 0.78 = 看见过领地字；长期 0.2 以下 = 全程没进过领地视野。
    try:
        if boss_escape is not None:
            _bs = boss_escape.stats()
            log("本次 BOSS 脱战判定（F284）：判定 %d 拍｜领地命中 %d 拍/最高分 %.3f @%s"
                "｜血条命中 %d 拍/最长 %dpx｜近阈值 %d 拍"
                "｜抬升 %d 次、传送逃离 %d 次（成功 %d）"
                % (int(_bs.get("hits") or 0), int(_bs.get("warn_hit") or 0),
                   float(_bs.get("best_score") or 0.0),
                   (time.strftime("%H:%M:%S", time.localtime(_bs["best_t"]))
                    if (_bs.get("best_t") or 0) > 0 else "无"),
                   int(_bs.get("hp_hit") or 0), int(_bs.get("best_hp_len") or 0),
                   int(_bs.get("near_n") or 0),
                   int(_bs.get("lift_n") or 0), int(_bs.get("escape_n") or 0),
                   int(_bs.get("escape_ok") or 0)))
    except Exception as _e:
        log("本次 BOSS 脱战判定小结读取失败：%s" % _e)


def _parse():
    global REGION_CODE, BOUND_MARGIN, MM_ENABLE, MM_NEAR_PX, MM_SCALE, EGG_ENABLE
    global BOUND_DETOUR_M, BOUND_HARD_M
    global MAP_ENABLE, MAP_WARN_M, MAP_HARD_M, MAP_FALSE_MM_M
    global REC_KEY, SWEEP_REC, SWEEP_GRID, WIN_GUARD, WIN_GUARD_GRACE
    global AXIS_PREF, SWEEP_MODE, ALT_NEAR, ALT_LOOKDOWN, SKY_ALT_GUARD
    global NODES_JSON, EXPLORED_PNG
    global S_RUN_ENABLE, S_RUN_MODE, S_RUN_PITCH_LEVEL, POSE_WATCH, TEMP_CLEAN_DAYS
    global PRE_TP_ON, PRE_TP_MODE, PRE_TP_FIXED, PRE_TP_COV_GOAL
    global BLOCK_TP, BLOCK_TP_LEGS, BLOCK_TP_MIN_LEGS, BLOCK_TP_COV_GOAL, BLOCK_TP_COOL
    # ★ F372 补漏：F290-A 的三个开关（--no-mm-hole / --mm-hole-ahead / --mm-hole-max）
    #   原缺这一行 global，赋值只落在 _parse() 的局部变量上 → 命令行改不动模块级常量，
    #   开关一直是"打印了却没生效"。此处补齐，三个开关自此才真正可用。
    global MM_HOLE_ON, MM_HOLE_AHEAD_M, MM_HOLE_MAX_M
    global HOLE_DIRECT_ON, HOLE_DIRECT_M, HOLE_SHRINK_ON, HOLE_SHRINK_M   # F381
    legs, leg_m, lane_m = LEGS, LEG_METERS, LANE_METERS
    mm_scan = False
    dry = False
    scan = False
    radius = None
    max_km = None
    mode = SWEEP_MODE
    leg_set = lane_set = legs_set = False
    args = sys.argv[1:]
    for i, a in enumerate(args):
        if a == "--legs" and i + 1 < len(args):
            legs = int(args[i + 1])
            legs_set = True
        elif a == "--leg" and i + 1 < len(args):
            leg_m = float(args[i + 1])
            leg_set = True
        elif a == "--lane" and i + 1 < len(args):
            lane_m = float(args[i + 1])
            lane_set = True
        elif a == "--mode" and i + 1 < len(args):
            m = args[i + 1].strip().lower()
            if m in ("low", "high"):
                mode = m
        elif a == "--axis" and i + 1 < len(args):
            AXIS_PREF = float(args[i + 1])
        elif a == "--region" and i + 1 < len(args):
            # ★ 2026-12-09 修：REC_KEY 会原样写进 temp/run_region.json，供助手界面
            #   F188 区域兜底切图用，而界面只认 xysg/fls/xll。历史上有人用
            #   --region badzone 跑过，坏值一直留在 run_region.json 里 → 界面拿不到
            #   任何区域线索，只能干等"图未确认"。这里加白名单，别再广播脏数据。
            _rg = str(args[i + 1]).strip()
            if _rg in ("xysg", "fls", "xll"):
                REGION_CODE = _rg
                REC_KEY = _rg
                _REGION_READY[0] = True    # ★ F347：任务区已确立，此后允许广播 run_region
                try:                                   # ★ F272-B：样本 region 跟随参数
                    import sparkle_watch as _swr
                    _swr.set_region(_rg)
                except Exception:
                    pass
            else:
                print("[参数] --region %s 不是合法大地图代号（xysg/fls/xll），已忽略，"
                      "继续用 %s" % (_rg, REC_KEY))
            # 大地图代号（xysg=第一张 / fls=第二张）时，节点册与覆盖图同步切换，
            # 避免第二张图的数据写进第一张图的记录与覆盖。
            if REGION_CODE in ("xysg", "fls"):
                NODES_JSON = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                          "marks", "nodes_%s.json" % REGION_CODE)
                EXPLORED_PNG = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                            "mapcore", "data", "explored", "%s.png" % REGION_CODE)
        elif a == "--margin" and i + 1 < len(args):
            BOUND_MARGIN = float(args[i + 1])
        elif a == "--mm-near" and i + 1 < len(args):
            MM_NEAR_PX = float(args[i + 1])          # 兼容旧参数；v15 不再用它判界
        elif a == "--detour" and i + 1 < len(args):
            BOUND_DETOUR_M = float(args[i + 1])
        elif a == "--hard" and i + 1 < len(args):
            BOUND_HARD_M = float(args[i + 1])
        elif a == "--mm-scale" and i + 1 < len(args):
            MM_SCALE = float(args[i + 1])
        elif a == "--no-mm":
            MM_ENABLE = False
        elif a == "--no-map":
            MAP_ENABLE = False
        elif a == "--no-egg":
            EGG_ENABLE = False
        elif a == "--egg":
            EGG_ENABLE = True
        elif a == "--radius" and i + 1 < len(args):
            radius = float(args[i + 1])
        elif a == "--max-km" and i + 1 < len(args):
            max_km = float(args[i + 1])
        elif a in ("--dry-run", "--dry"):
            dry = True
        elif a == "--scan":
            scan = True
        elif a in ("--mm-scan", "--red-scan"):
            mm_scan = True
            scan = True
        elif a.isdigit() and legs == LEGS:
            legs = int(a)
        elif a == "--rec-grid" and i + 1 < len(args):
            SWEEP_GRID = float(args[i + 1])
        elif a == "--no-rec":
            SWEEP_REC = False
        elif a == "--no-guard":
            WIN_GUARD = False
        elif a == "--guard-grace" and i + 1 < len(args):
            WIN_GUARD_GRACE = float(args[i + 1])
        elif a == "--reset-rec":
            if sweep_log:
                for fn in os.listdir(sweep_log.data_dir()):
                    if fn.startswith("sweep_%s." % REC_KEY) or fn.startswith("segments_%s." % REC_KEY):
                        try:
                            os.remove(os.path.join(sweep_log.data_dir(), fn))
                        except Exception:
                            pass
                print("[扫图记录] 已清空区域 %s 的扫图记录，将从零开始" % REC_KEY)
        elif a == "--no-pre-tp":
            # F253：关掉任务前置传送归位（沿用当前视角，回到旧行为）
            PRE_TP_ON = False
        elif a == "--pre-tp-mode" and i + 1 < len(args):
            # F253：nearest=最近传送点 / fixed=固定点 / unswept=未完成扫描区域传送点
            PRE_TP_MODE = (args[i + 1] or "nearest").strip().lower()
            i += 1
        elif a == "--pre-tp-fixed" and i + 1 < len(args):
            PRE_TP_FIXED = (args[i + 1] or "").strip()
            i += 1
        elif a in ("--s-run", "--srun"):
            # F158：S 跑法曲线起伏飞行（界面「S 跑法」勾选最终落到这里）
            S_RUN_ENABLE = True
        elif a == "--s-run-mode" and i + 1 < len(args):
            S_RUN_MODE = (args[i + 1] or "cover").strip().lower()
            S_RUN_ENABLE = True
        elif a == "--no-s-run":
            S_RUN_ENABLE = False
        elif a == "--no-mm-hole":
            # F290-A：关掉 mm_scan 段级空洞优先（回到纯几何拉网，对拍用）
            MM_HOLE_ON = False
            print("[F290] 段级空洞优先已关闭（MM_HOLE_ON=False）")
        elif a == "--mm-hole-ahead" and i + 1 < len(args):
            # F290-A：本段"已扫区"判定的米阈值（段中/段末都要超过它才算）
            MM_HOLE_AHEAD_M = float(args[i + 1])
            i += 1
        elif a == "--mm-hole-max" and i + 1 < len(args):
            # F372：最近空洞距离上限（米）。超过就判"本区已扫完"，不掰航向。
            #   调大（如 99999）等价回到 F290-A 旧行为，用于对拍/回退。
            MM_HOLE_MAX_M = float(args[i + 1])
            i += 1
        elif a == "--no-hole-direct":
            # F381-A：关掉"落地直飞洞"，回到 F290「段中+段末都超 420m 才掰向」旧判据
            HOLE_DIRECT_ON = False
            print("[F381] 落地直飞空洞已关闭（HOLE_DIRECT_ON=False）")
        elif a == "--hole-direct-m" and i + 1 < len(args):
            # F381-A：段首最近洞在这个米数内 → 本段直飞洞心
            HOLE_DIRECT_M = float(args[i + 1])
            i += 1
        elif a == "--no-hole-shrink":
            # F381-B：关掉边界内缩，恢复 gap_sweep 的 45m 原口径
            HOLE_SHRINK_ON = False
            print("[F381] 边界内缩已关闭（HOLE_SHRINK_ON=False，回到 45m 口径）")
        elif a == "--hole-shrink-m" and i + 1 < len(args):
            # F381-B：参与选向的边界带宽（米）。0 = 只剔 gap_sweep 原 45m
            HOLE_SHRINK_M = float(args[i + 1])
            i += 1
        elif a == "--no-block-tp":
            # F261：关掉分区分段传送，退回旧的一口气拉网（现场比对用）
            BLOCK_TP = False
        elif a == "--no-pose-watch":
            POSE_WATCH = False
        elif a == "--no-pitch-level":
            S_RUN_PITCH_LEVEL = False
        elif a == "--temp-clean" and i + 1 < len(args):
            # F159：开扫前清理 temp 里超过 N 天的旧截图（显式给天数＝老板授权真删）
            TEMP_CLEAN_DAYS = float(args[i + 1])
    # ---- v11：应用扫描模式（界面两个入口最终落到这里）----
    if mode == "high":
        SWEEP_MODE = "high"
        ALT_NEAR = False        # 不再主动压降：只求覆盖，越贴地越慢越容易被卡
        ALT_LOOKDOWN = False    # 不低头：快速扫描不需要把镜头拉回地面
        SKY_ALT_GUARD = False   # 空中也不再短降，避免一边飞一边掉高度
        EGG_ENABLE = False      # 高空模式不追蛋
        if not leg_set:
            leg_m = HIGH_LEG_METERS
        if not lane_set:
            lane_m = HIGH_LANE_METERS
        if not legs_set:
            legs = HIGH_LEGS
    else:
        SWEEP_MODE = "low"
    return legs, leg_m, lane_m, dry, scan, radius, max_km, mm_scan


if __name__ == "__main__":
    # ── 软件面板开关覆盖（fly_ui.py 写的 panel_config.json）────────────────────
    # 只覆盖本文件已定义的大写开关常量，且类型必须与原值一致（bool 仍是 bool），
    # 未登记的键一律忽略，避免面板把内部变量改坏。放在 __main__ 最前面，
    # 是为了让 --egg-detect 等诊断分支也吃同一套面板开关。
    def _apply_panel_cfg():
        _import_re = __import__("re")
        _p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "panel_config.json")
        if not os.path.exists(_p):
            return
        try:
            _cfg = json.load(open(_p, encoding="utf-8"))
        except Exception as _e:
            print("[warn] panel_config.json 读取失败，忽略面板开关: %s" % _e)
            return
        _n = 0
        for _k, _v in _cfg.items():
            if not _import_re.match(r"^[A-Z][A-Z0-9_]{2,}$", str(_k)):
                continue
            _cur = globals().get(_k, None)
            if not isinstance(_cur, (bool, int, float)) or isinstance(_v, (dict, list, str)):
                continue
            try:
                globals()[_k] = type(_cur)(_v)     # bool 保 bool，int 保 int
                _n += 1
            except Exception:
                pass
        print("[panel] 已套用面板开关 %d 项（来源 panel_config.json）" % _n)
    _apply_panel_cfg()
    # ── F194（2026-12-09 老板 第一项）：单实例互斥 ─────────────────────────────
    #   排在所有诊断分支之前：--egg-detect 之类同样会抢键鼠，双进程一样废。
    #   --force-multi 是显式逃生口，只给调试用。
    if "--force-multi" not in sys.argv[1:]:
        if not single_instance_guard():
            sys.exit(2)
    # ── F199（2026-12-09 老板 第二项）：F10 救命键守护线程 ────────────────────
    start_panic_watch()
    if "--egg-detect" in sys.argv[1:]:
        egg_detect()
        sys.exit(0)
    if "--egg-test" in sys.argv[1:]:
        egg_test()
        sys.exit(0)
    if "--egg-probe" in sys.argv[1:]:
        egg_probe()
        sys.exit(0)
    l, lm, ln, dry, scan, radius, max_km, mm_scan = _parse()
    # F188：开扫先把区域广播出去，收工写 stopped（界面据此决定兜底切哪张图）
    _touch_run_region(force=True)
    _t_notify = time.time()
    try:
        _rc = run(l, lm, ln, dry_run=dry, scan=scan, radius=radius, max_km=max_km, mm_scan=mm_scan)
    finally:
        _touch_run_region(force=True, stopped=True)
        # ── F219（2026-12-10 老板）：任务跑完必须弹窗，不能默默结束 ─────────────
        #   老板会切到 Marvis 看进度，回来时终端早滚完了；没有可见完成信号 = 等于没跑完。
        #   两通道一起上：右下角常驻 toast（不夺前台）+ 独立进程置顶确认框（不阻塞退出）。
        try:
            import tasknotify
            _mins = max(0.0, (time.time() - _t_notify) / 60.0)
            try:
                _rg = _cur_region() or "?"
            except Exception:
                _rg = "?"
            tasknotify.done(
                "扫图任务%s" % ("完成" if not _rc else "结束（退出码 %s）" % _rc),
                "区域 %s｜用时 %.1f 分钟｜退出码 %s" % (_rg, _mins, _rc),
                sub="详细过程看 fly_sweep_*.log；台账 output\任务日志_*.md",
                warn=bool(_rc))
        except Exception as _e:
            print("[warn] F219 完成提醒发送失败（不影响任务结果）: %s" % _e, flush=True)
    sys.exit(_rc or 0)
