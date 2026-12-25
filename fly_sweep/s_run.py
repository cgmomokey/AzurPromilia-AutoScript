# -*- coding: utf-8 -*-
"""s_run —— S 跑法（准 S 曲线飞行）+ 相对高度保持。

F158（2026-12-09 老板要求）：直线跑法换成曲线跑法，XY 长距离仍直、短距离成 S；
Z 轴（空格升 / Ctrl 降）做成起伏，靠数学曲线在"相对高度锁定"的空间里保持高度，
既规避贴身小型障碍，也让 100m 半径的闪光探测在每个 100m 内至少被覆盖一次。

设计口径（大肥鱼 S 跑法方案 temp/s_pao_大肥鱼方案.md + 本机实测校正）：
  * 没有 Z 轴 / 速度传感器，所以不是真闭环 S 曲线，而是"距离触发的开环短脉冲 + 画面指标双门限"。
  * 横向：A/D 短脉冲，按已飞米数切相位（与速度无关，慢速也照跑）；
    每半波长 lam_eff 换一次方向，摆幅 A 由脉冲长度近似控制。
  * 纵向：用 sky(上半天空占比) / ground(地形占比) 双门限做 ASCEND / HOLD / DESCEND 三态，
    进入本段前 3s 采基线，之后用滑动中位数缓慢跟；lowgrad 过高（全是平滑面，指标不可信）时冻结。
  * 覆盖不等式：纵向采样间距 (v*Tick)/2 ≤ 100m 常规速度恒成立；
    横向 v_y*Tick ≤ 200m，即 A*v/lam ≤ 250 —— 两套推荐参数都远低于上限。

本模块纯计算，不碰键盘、不抓帧、不读文件；按键由 fly_sweep.Pilot.s_run_tick 执行。
默认关闭：只有 UI 勾选「S 跑法」（fly_sweep.py --s-run）才会被调用，关闭时原直线逻辑零影响。
"""

import random
import statistics
import time

# ---- 段内相位与脉冲 ----
TICK = 0.40           # 秒：评估拍长（fly_sweep 主循环每拍 0.30s，取 0.40 节流）
# v51（2026-12-09 修正 v50 的口径错误）：
#   v50 把老板手动离散换道的长按（A 1.5s / D 1.2s）直接搬到了 S 跑法的"航向脉冲"上，这是两件事：
#     · 手动长按 1.2s = 从一个灯带横穿到另一条（一次搬运 30m 级）
#     · S 跑法的 A/D = 让机头斜一点，斜着飞完一个半波，脉冲要短、节拍要密
#   长按用在 S 上的实测后果（10:18 真机）：一次横移占用 1.20+1.10=2.30s，而 32m 半波只需 0.87s，
#   一个横移脉冲都塞不下 → 260m 段计划 8 个半波只发出 3 次，S 退化成"每 90m 甩一下"。
#   改成短脉冲 + 短冷却后，40 m/s 下最短半波约 46m，横向斜率 32/46 ≈ 35°，肉眼是清楚的 S。
LAT_HOLD = 0.60       # 秒：A/D 单次按住时长（v51 由 1.20 缩到 0.60，航向脉冲口径）
LAT_HOLD_FAST = 0.50  # 秒：省时型脉冲
LAT_COOL = 0.40       # 秒：两次横向脉冲最小间隔（v51 由 1.10 缩到 0.40，保证半波内塞得下）
LAT_PHASE_START = 0.10  # 相位起点后，飞过该比例*半波才允许发脉冲（避免相位边界抖动）
# F286（2026-12-15 老板 B 项）：升降/起伏幅度约 3 倍。
#   旧值 VERT_HOLD=0.50 / WAVE_HOLD=0.22 实测压降打不下来：日志连续出现「S 压降 0.50s 天空 94%」
#   「S 压降 1.20s 天空 90+%」，天空 90%+ 时 0.5s 的 Ctrl 只掉几度，等于没降 → 一路高空飞过，
#   飞过也扫不到闪光。按老板要求把纵向动作时长整体放大 3 倍：0.50→1.50、0.22→0.66。
VERT_HOLD = 1.50      # 秒：空格/Ctrl 单拍按住时长（F286：0.50 → 1.50，×3）
VERT_COOL = 1.40      # 秒：换向冷却（F286：1.00 → 1.40，长按之后要留回摆的时间）
VERT_MAX_SAME = 5     # 同方向连续脉冲上限（F286：3 → 5，×3 后单次幅度大，次数相应放宽）
# --- F317（2026-12-17 老板口径）升降一致性：纵向改「相位节拍」驱动，画面指标降级为安全闸 ---
#   旧病：纵向方向由画面指标决定 —— 高速飞行时 blue>=SKY_HIGH(0.62) 几乎恒成立，于是每拍都想压降；
#   UP 要等 ground>=0.72 或 blue<=0.35，空域里几乎永不成立。F316 真机实测 升 15 次 / 降 65 次
#   （另有 21 次被 BOSS 圈禁降拦下），58 次 Ctrl 按满 1.50s 天空仍 65%→95% 反弹 = 压降基本无效。
#   现改为：节拍固定周期交替发脉冲（升-降-升-降），时长统一 VERT_HOLD，升:降 天然 1:1；
#   画面指标只保留否决权（贴地必抬、天空太低/地形过高禁降、压降无进展静默、画面平滑冻结）。
VERT_BEAT_ON = True   # 相位节拍开关（False = 回到旧「画面指标驱动」路径，用于对照回滚）
VERT_BEAT_SEC = 3.00  # 秒：一次纵向脉冲起点到下一次的周期（1.50s 按住 + 1.50s 间隔）
# --- F322（2026-12-17 真机现象回修）S 跑法「只会飞、降不下来」---
#   现象：S 跑法全程一直飞高，下降全靠人工按 Ctrl；17:39 真机日志 S补升=4 / S压降=0 /
#         安全闸改抬=1（另外两次"节拍抬"同样是 DOWN 被判据改抬）。
#   根因两条，都在 F317 的安全闸里：
#     ① 否决①「天空 <= WAVE_BLUE_LO(0.15) 禁降→改抬」在巡航视角下恒真。
#        s_run_tick 每拍都调 pitch_ground_view() 把镜头压向地面，天空自然被挤出画面
#        （真机 9%/11%/13%/17%），拿"天空少"当"快贴地"的证据，判据方向反了 ——
#        于是"计划降"每一拍都被改成抬，压降通道等于被永久关闭。
#     ② 否决①还会喂"压降无进展"冻结：天空本来就在 10% 附近，下降带来的 blue 变化
#        小于 HYST*0.5=0.02，被判无进展 → down_freeze 4 秒，再加一层锁。
#   修法（不放开砸地风险，贴地判据只认地形占比）：
#     A. 删掉"天空低禁降"这条；gf>=WAVE_GND_MAX 禁降、gf>=GND_HIGH 强制抬保持不变。
#     B. 净高度配额：段内抬升次数比压降次数多 BEAT_UP_NET_MAX 次 → 下一拍强制降，
#        不再出现"整段只抬不降"。
#     C. 真高空（天空>=BEAT_HIGH_DESCEND）时压降不受"无进展冻结"限制，先把高度带下来。
BEAT_UP_NET_MAX = 1        # 段内抬升最多比压降多几次，超出即强制补降
BEAT_HIGH_DESCEND = 0.55   # ★F392：确认在高空的判据 0.62→0.55，压降无视"无进展冻结"（原 0.62）
#   D. 贴地保护改「相对基线」：真机实测贴地/低空地形占比只有 12%~24%，旧绝对闸
#      WAVE_GND_MAX=0.55 在真机上几乎永不触发，等于没有地面保护。现改为
#      「地形 >= max(GND_DESCEND_MIN, 基线中位数 + GND_DESCEND_MARGIN)」即禁降，
#      巡航(5%~18%)绝不触发，压降压狠了(>=30%)才拦。
GND_DESCEND_MIN = 0.30     # 禁降的绝对下限（低于此的地形占比一律允许降）
GND_DESCEND_MARGIN = 0.10  # 相对当前高度基线的增量
# ★F324（老板 2026-12-17 口径「S 跑法只修空格和 CTRL 的升降平衡，通过直白的按键修正高度」）：
#   真机 18:30~18:48 阶段统计 S补升=17 / S压降=8，实际观感仍是「一路飞高、快到最高点」，
#   而老板手按 CTRL 完全能降。根因不在按键本身，是判定链把压降通道吃掉了：
#     · 镜头被天空救急低头压向地面 → 地形占比虚高 → 地形闸(30%)禁降；
#     · 净高度配额只做「补降一次」，随即又被地形闸改抬；
#     · 压降无进展 4s 静默把 CTRL 变成 SPACE。
#   现改为「高度带闭环」：只拿天空占比当高度尺，太高按 CTRL、太低按 SPACE、带内不动。
# ★F392（2026-12-23 老板「全程高空飞行，降不下来」）：
#   旧带是 0.45~0.80 —— 意味着"半个画面是天空（50~60%）"也被判成"高度正好"，只在带内做
#   小幅起伏，系统根本不去压降。老板肉眼看到的就是「一直在天上飞」。真机日志证据：
#   20:06~20:17 那段 fls，天空占比中位数 53%，88% 以上只有 27% 的时间，也就是绝大多数
#   时间都落在"带内正常"区间里 → 高度带本身定得太高才是根因，不是 F388 的硬闸失效。
#   修法：整条高度带下压一档，巡航目标改成天空 30%~60%（约 1/3~3/5 画面是天空）。
#   安全垫仍在：地形 ≥ GND_HIGH(0.72) 无条件抬、gnd_ok 闸、A_CEIL_GND_STOP 让位都在。
ALT_BAND_HI = 0.60         # ★F392：天空占比 ≥ 此值 → 判太高，按 CTRL 降（原 0.80）
ALT_BAND_LO = 0.30         # ★F392：天空占比 ≤ 此值 → 判太低，按 SPACE 抬（原 0.45）
ALT_BAND_KEEP = None       # 带内（LO~HI）：高度正好，本拍不动
# ★F325（老板 2026-12-17 口径「现在这个起伏的三倍区间，参数随机些，高度轴正负平衡就好」）：
#   旧版单拍时长写死 VERT_HOLD=1.50、周期写死 VERT_BEAT_SEC=3.00，真机观感是"机械匀速小幅"，
#   起伏幅度不够。现改为：按住时长在三倍区间 1.50~4.50s 内随机、换向间隔也随机；
#   并做高度轴正负平衡 —— 抬升累计秒数与下降累计秒数之差超过容差就强制反向，
#   避免随机化之后整体偏向"越飞越高"或"一路往下掉"。带内（高度正好）也允许成对小幅起伏。
VERT_HOLD_LO = 1.50        # 秒：单拍按住时长下限（= 旧 VERT_HOLD，三倍区间起点）
VERT_HOLD_HI = 4.50        # 秒：单拍按住时长上限（1.50×3，三倍区间终点）
BEAT_GAP_LO = 1.40         # 秒：两拍之间最小间隔下限（随机，旧值固定 VERT_COOL=1.40）
BEAT_GAP_HI = 2.60         # 秒：两拍之间最小间隔上限（随机）
BAL_TOL = 0.08             # 正负平衡：抬/降累计秒数相差超过 8% 即强制反向（仿真 15% 会漂 7s/航段）
BAL_ABS = 0.90             # 正负平衡：至少相差这么多秒才强制反向（小样本别来回横跳）
BAL_MIN_N = 2              # 正负平衡：累计不足这么多拍时不做平衡干预
INBAND_WAVE = True         # 高度带内也起伏（成对上下），否则真机只在越界时才动、观感是"平的"
INBAND_P = 0.55            # 带内每拍愿意起伏的概率（配合随机间隔，平均 2~6s 一次）
INBAND_K = 1.00            # 带内起伏时长系数（1.00 = 与越界修正同一三倍区间，起伏才看得出来）
INBAND_UP_MAX = 0.50       # ★F392：带内抬升上限再压一档 0.68 → 0.50（贴住新的 ALT_BAND_HI 0.60）
#   老板口径原话：「带内抬升上限 0.76→0.68，好的，做了。」带内起伏的顶部离 ALT_BAND_HI(0.80)
#   原来只差 0.04，一起伏就顶到"太高"门限，抬升量与压降量互相抵消；压到 0.68 留出 0.12 余量，
#   带内波浪只在"确实不高"的区间里做，不再把高度一路往上叠。
#   F392 把带下压到 0.60 后同步压到 0.50：留 0.10 余量，带内只在"真的低"的时候才抬。
INBAND_DOWN_MIN = 0.36     # ★F392：带内下降下限 0.50 → 0.36（务必 > ALT_BAND_LO 0.30，留 0.06 余量防抖）
SETTLE_M = 25.0       # 米：段首/段末各留这么多米不摆（转正、换道留余量）
SETTLE_SEC = 0.50     # 秒：段末回正后等一拍
# v51（2026-12-09）：横向节拍按实测坐骑速度自适应（10:18 真机复飞实测的硬缺陷）
#   现象：260m 段计划 8 个半波（半波 32m），实际只发出 3 次横移。
#   算账：一次横移占用 LAT_HOLD 1.20s + LAT_COOL 1.10s = 2.30s；
#         飞完一个 32m 半波只需 32/36.6 ≈ 0.87s → 每 2.6 个半波才发得出一拍，另 1.6 个半波永久空转，
#         S 曲线被削成"每 90m 甩一次"，肉眼与覆盖都不成立。
#   修法：半波长不得短于 v*(lat_hold+LAT_COOL)*LAT_CYCLE_PAD，即"每个半波留够一次完整横移的时间"。
#        坐骑 36~41 m/s 时半波自动放大到 ~100m，摆幅 16m 不变，A/D 严格逐半波交替。
LAT_CYCLE_PAD = 1.15  # 半波长相对"一次横移占用时间"的余量系数
SPEED_HINT = 34.0     # m/s：拿不到实测速度时的兜底（与 fly_sweep.SPEED_HINT 同口径）
MIN_SWING_M = 40.0    # 米：可用摆动区不足这个长度就不摆（短段/红线封顶段直接退化成直线）

# ===== v52（2026-12-09 老板 B 项）=====
# v51 真机表现有两条硬缺陷，都在"计划与实际不符"上：
#   ① 摆幅写死 16m，而半波被速度自适应放大到 40m+ → 斜率只有 16/40 ≈ 22°（实测更小），
#      肉眼是近直线。更关键的是：**真横移量由 A/D 按住时长（偏转角）决定**，只改规划摆幅
#      而不动脉冲，等于纸面上改了、天上没变。
#   ② 纵向只走门限三态（偏低→补升），常态是单边补升 → 呈阶梯爬升，不是波。
# 修法：摆幅跟半波一起解算（A = SLOPE_TARGET*lam），脉冲时长按 A 同比例伸缩；
#      门限三态没动手时按相位补一次**短**脉冲做起伏，且只在"中空区"（有天空也有地形）启用，
#      压降波浪要求地形指标可信、地面不高过基线，否则一顿 CTRL 就是往下砸。
SLOPE_TARGET = 0.58   # 横向目标斜率 tanθ ≈ 30°（v51 实测等效只有 0.2~0.3）
A_MIN_SWING = 18.0    # 米：最小摆幅，再小看不出 S
A_MAX_SWING = 36.0    # 米：最大摆幅。34 m/s 下 1.2s 脉冲侧移约 35m，再大物理上做不到
LAT_HOLD_MIN = 0.45   # 秒：脉冲时长下限（再短偏转角不够）
LAT_HOLD_MAX = 1.20   # 秒：脉冲时长上限（再长退回"离散搬道"，一个半波塞不下）
WAVE = True           # 纵向起伏：门限三态之外按相位补短脉冲，形成上下波
# F286（2026-12-15 老板 B 项）：起伏幅度同样 ×3（0.22 → 0.66）。
#   旧 0.22s 在高空几乎看不出高度变化，视觉和覆盖都等于没起伏。
WAVE_HOLD = 0.66      # 秒：起伏脉冲按住时长（F286：0.22 → 0.66，×3）
WAVE_COOL = 1.60      # 秒：起伏脉冲最小间隔（F286：0.90 → 1.60，长按要留回摆时间）
WAVE_BLUE_LO = 0.15   # 天空低于此不再起伏（容易贴地）
# F286：旧 0.62 把"高空"整段排除在起伏之外，而高空恰恰是最需要往下带高度的地方；
#   提到 0.85 让高空的波谷（轻降）通道也能工作，与门限三态压降叠加往下带。
WAVE_BLUE_HI = 0.85   # 天空高于此交给门限三态压降，不叠第二条下降通道
WAVE_GND_MAX = 0.55   # 地形占比高于此只允许波峰（抬），不许波谷（降）

# ---- 高度双门限（画面占比，0~1）----
# F286（2026-12-15 老板 B 项）：旧 0.72 意味着"天空占 7 成以上才开始压降"，而实测长期是 90%+，
#   等到 72% 才动手已经飞过高空段；提前到 0.62 让压降更早介入，配合 ×3 的按压力度真正把高度带下来。
SKY_HIGH = 0.62       # 上半天空占比高于此 → 视野全空，偏高（F286：0.72 → 0.62）
SKY_MID = 0.35        # 天空低于此且地形已出现 → 偏低（抬升是安全动作，放宽一档）
SKY_LOW = 0.10        # 天空低于此且地形高 → 偏低
GND_HIGH = 0.72       # 地形占比高于此 → 贴脸地面，偏低（强制抬）
GND_LOW = 0.12        # v50：不再用于压降，改作"抬升判据的地形存在阈值"（贴地实测 12~24%，取 12% 兜住）
# v50（2026-12-09）地形指标可信度：sparkle_watch.frame_metrics 的 ground 只统计绿/棕/土色(H18~95)。
# 空域、云海、水面、雪地、石地画面里没有这些色 → ground 恒为 0。旧逻辑 `ground <= GND_LOW → DOWN`
# 因此恒成立，每拍下压，实测 08:43 十段中 6 段基线地形 0%、压降 27 : 补升 5，是"贴地"的直接原因。
GND_TRUST_MAX = 0.08  # 本段历史最大地形占比低于此 → 地形指标不可信（实测贴地低空为 12~24%，空域为 0%）
BLUE_DOWN_MIN = 0.40  # 保留常量：ground 已不再单独充当压降依据，供后续扩展用
# F286（2026-12-15 老板 B 项）：长期高空不降的**真正根因**就在这两条——旧判据只用"地形占比有没有变多"
#   来判断压降有没有进展，可纯空域/云海/水面画面里 terrain 恒为 0，无论降多深都判"无进展"→
#   压 3 拍就冻结 8 秒，冻结期只允许强制抬 → 于是"压一下、冻八秒、再抬"，全程吊在高空。
#   修法：① 进展判据改为「地形变多 或 天空变少」二者任一（下降高度时天空占比必然减少）；
#         ② 失败阈值放宽到 5 次、冻结缩短到 4 秒，避免一次误判就长时间锁死纵向。
DOWN_NOPROG = 5       # 连续压降这么多拍仍无进展 → 认定压降无效（F286：3 → 5）
DOWN_FREEZE_SEC = 4.0 # 压降无效后纵向静默时长（秒），期间只允许强制抬（F286：8.0 → 4.0）
LOWGRAD_FREEZE = 0.62 # 上半极平滑占比高于此 → 指标不可信，冻结状态机
BASE_WARMUP = 3.0     # 秒：进段后先采样这么久建立基线
BASE_HIST = 15        # 基线历史长度（滑动中位数）
BASE_UPDATE = 6.0     # 秒：基线更新间隔
HYST = 0.04           # 迟滞带：基线 ± 该值内视为 HOLD

# ---- 两套推荐参数（大肥鱼方案）----
MODES = {
    # 省时型：小摆幅、长半波，适合长航段快速铺图
    "fast":  dict(A=10.0, lam=50.0, v=20.0, lat_hold=LAT_HOLD_FAST),
    # 全覆盖型：大摆幅、短半波，适合闪光/精灵密集区或狭窄地带
    # v51：半波设计值 36m（旧 30）。真正决定 S 是否看得见的是"半波塞得下一次横移"，
    #      由 plan() 按实测速度兜底放大，这里只给设计下限。
    "cover": dict(A=16.0, lam=36.0, v=20.0, lat_hold=LAT_HOLD),
}
DEFAULT_MODE = "cover"


def plan(leg_m, mode=DEFAULT_MODE, v=None):
    """按航段长度算 S 个数与有效半波长（n 最少 1，段短就退化成一个大 S）。

    v51：半波长下限由**实测坐骑速度**反推，保证"每个半波正好塞得下一次横移"：
      lam >= v * (lat_hold + LAT_COOL) * LAT_CYCLE_PAD
    拿不到速度就用 MODES 里的估计值，再不行用 SPEED_HINT（34 m/s）。
    """
    p = dict(MODES.get(mode) or MODES[DEFAULT_MODE])
    leg_m = max(1.0, float(leg_m or 0.0) or 1.0)
    try:
        vv = float(v or 0.0)
    except Exception:
        vv = 0.0
    if vv <= 0:
        vv = float(p.get("v") or SPEED_HINT) or SPEED_HINT
    cycle = float(p["lat_hold"]) + LAT_COOL          # 秒：一次横移占用的最短时间
    lam_phys = vv * cycle * LAT_CYCLE_PAD            # 米：该速度下能塞下一次横移的最短半波
    lam_design = float(p["lam"])
    lam = max(lam_design, lam_phys)
    # ---- v52：摆幅 A 与脉冲时长 hold 一起解算 ----
    # 三个量互相咬：lam 下限由 hold 决定，A 由 lam 决定，hold 又要跟着 A 走（真横移量 ∝ 按住时长）。
    # 直接代数解会有正反馈（A↑→hold↑→lam↑→A↑），这里迭代 2 轮后夹紧，收敛且不会发散。
    hold = float(p["lat_hold"])
    a_sw = float(p["A"])
    for _ in range(2):
        a_sw = min(A_MAX_SWING, max(A_MIN_SWING, SLOPE_TARGET * lam))
        # 真横移量近似正比于按住时长 → 摆幅变了多少倍，脉冲就变多少倍
        hold = min(LAT_HOLD_MAX,
                   max(LAT_HOLD_MIN, float(p["lat_hold"]) * (a_sw / max(1e-6, float(p["A"])))))
        lam = max(lam_design, vv * (hold + LAT_COOL) * LAT_CYCLE_PAD)
    n = max(1, int(leg_m // (2.0 * lam)))            # 向下取整：宁可少一个大 S，也不发半拍
    lam_eff = leg_m / (2.0 * n) if n else lam
    # v52b：上面解出的 A 是按"规划半波"算的，但段长一取整，实际半波变成 lam_eff（可能比规划长）；
    # 只用规划半波算 A，长段落地后 A 偏小、看上去还是缓坡。这里按实际半波再修一次 A，
    # 再让脉冲时长跟 A 同比例走（hold 有上下限夹着，不会反向把 lam 顶飞）。
    a_sw = min(A_MAX_SWING, max(A_MIN_SWING, SLOPE_TARGET * lam_eff))
    hold = min(LAT_HOLD_MAX,
               max(LAT_HOLD_MIN, float(p["lat_hold"]) * (a_sw / max(1e-6, float(p["A"])))))
    p.update(leg_m=leg_m, n=n, lam_eff=lam_eff, mode=mode, v=vv,
             cycle=float(hold) + LAT_COOL, lat_hold=hold,
             A=a_sw, A_base=float(p["A"]),
             slope=(a_sw / max(1e-6, lam_eff)), wave=bool(WAVE),
             lam_lat=lam, lam_auto=(lam > lam_design + 1e-6))
    # 覆盖自检（每拍 TICK 走 v_y*TICK 米）
    p["cov_y"] = (p["A"] * 2.0 * p["v"] / max(1e-6, lam_eff)) * TICK / 2.0
    return p


class Runner(object):
    """单航段的 S 跑法状态机。begin_leg → 每拍 tick → end_leg。"""

    def __init__(self, mode=DEFAULT_MODE, log=None):
        self.mode = mode if mode in MODES else DEFAULT_MODE
        # 日志回调：默认静默（s_run 允许在没有 log 的离线场景跑）
        self._log = log if callable(log) else (lambda m: None)
        self.p = plan(0.0, self.mode)
        self.t0 = 0.0
        self.base = []
        self.base_t = 0.0
        self.base_v = None
        self.state = "HOLD"
        self.same = 0
        self.vert_t = 0.0
        self.last_lat = None
        self.last_lat_t = 0.0
        self.lat_idx = -1
        self.lat_n = 0
        self.vert_n = 0
        self.skip = ""      # 最近一次不动手的原因（日志用）
        self.frozen = False
        self._last_log = 0.0
        # v50：纵向判据健康度（防"地形占比恒 0 → 无脑压降 → 贴地"）
        self.gnd_max = 0.0        # 本段历史最大地形占比
        self.down_n = 0           # 连续压降拍数
        self.down_g0 = None       # 本轮压降起点的地形占比（判有无进展）
        self.down_b0 = None       # F286：本轮压降起点的天空占比（地形不可信时的备用进展判据）
        self.down_freeze_t = 0.0  # 压降无效后的纵向静默到期时刻
        self.down_block = 0       # 因压降无效被拦下的次数（日志用）
        self._last_g = None       # 上一次动作时的地形占比（判动作是否有效）
        self.wave_n = 0           # v52：纵向起伏脉冲次数
        self.wave_side = None     # v52：上一次起伏方向（强制上下交替才成波）
        # F317：相位节拍状态（升降一致性）
        self.beat_side = "UP"     # 下一个计划方向（严格交替，被安全闸否决时按规则翻转）
        self.beat_t = 0.0         # 上一次纵向脉冲起点时刻
        self.beat_n = 0           # 节拍发出次数（日志用）
        self.beat_block = 0       # 被安全闸否决/改向次数（日志用）
        # F322：段内真实升降发拍计数（净高度配额用，跨段不清零）
        self.beat_up = 0
        self.beat_down = 0
        # F325：升降累计"按住秒数"（正负平衡用；随机时长后按秒数算才准）
        self.beat_up_s = 0.0
        self.beat_down_s = 0.0
        self.beat_gap = BEAT_GAP_LO
        self.beat_hold = VERT_HOLD_LO

    # ---------- 段生命周期 ----------
    def begin_leg(self, heading=0.0, leg_m=0.0, v=None):
        self.p = plan(leg_m, self.mode, v)
        self.t0 = time.time()
        self.base = []
        self.base_t = self.t0
        self.base_v = None
        self.state = "HOLD"
        self.same = 0
        self.vert_t = 0.0
        self.lat_idx = -1
        self.lat_n = 0
        self.vert_n = 0
        self.skip = ""
        self.frozen = False
        self.gnd_max = 0.0
        self.down_n = 0
        self.down_g0 = None
        self.down_b0 = None
        self.down_freeze_t = 0.0
        self.down_block = 0
        self._last_g = None
        self.wave_n = 0
        self.wave_side = None
        # F317：段首不砸地；F322：相位跨段延续 —— 不再每段强制回到「先抬」
        #   旧逻辑每段 beat_side="UP"，一跑多段就等于每段白送一次抬升，叠加安全闸禁降，
        #   净效果是高度随段数单调爬升。现改为沿用上一段末尾的计划方向（首次进段才初始化）。
        if not getattr(self, "beat_side", None):
            self.beat_side = "UP"
        self.beat_t = self.t0 - VERT_BEAT_SEC      # 进段立即可发第一拍，不必再等一个周期
        self.beat_n = 0
        self.beat_block = 0
        # F322：升降计数按段重置，配额只约束本段，避免历史净额把后续段永久压向 DOWN
        self.beat_up = 0
        self.beat_down = 0
        # F325：抬/降累计秒数跨段不清零（正负平衡是全局口径，段内清零会每段重新偏一边）
        self.beat_up_s = float(getattr(self, "beat_up_s", 0.0) or 0.0)
        self.beat_down_s = float(getattr(self, "beat_down_s", 0.0) or 0.0)
        h = self._log
        if h:
            h("   〰 S 跑法 v53：%s｜段长 %.0fm → %d 个 S（半波 %.0fm%s），摆幅 %.0fm（斜率 %.2f ≈ %.0f°），"
              "脉冲 A/D %.2fs、升降 %.2f~%.2fs 随机（正负平衡）、起伏 %.2fs%s"
              % ("全覆盖型" if self.mode == "cover" else "省时型",
                 self.p["leg_m"], self.p["n"], self.p["lam_eff"],
                 ("，按实测 %.0f m/s 自适应放大" % self.p["v"]) if self.p.get("lam_auto") else "",
                 self.p["A"], self.p.get("slope") or 0.0,
                 (self.p.get("slope") or 0.0) * 57.2958,
                 self.p["lat_hold"], VERT_HOLD_LO, VERT_HOLD_HI, WAVE_HOLD,
                 "" if WAVE else "（起伏关）"))
            if self.p["leg_m"] - 2.0 * SETTLE_M < MIN_SWING_M:
                h("   （本段可用摆动区仅 %.0fm < %.0fm，S 横移关闭，按直线跑）"
                  % (max(0.0, self.p["leg_m"] - 2.0 * SETTLE_M), MIN_SWING_M))
        return self.p

    def end_leg(self):
        self.state = "HOLD"
        self.same = 0
        if self.lat_n or self.vert_n:
            h = self._log
            if h:
                h("   〰 S 跑法本段小结：横移 %d 次、升降 %d 次" % (self.lat_n, self.vert_n))

    # ---------- 每拍 ----------
    # ---------- F325：随机起伏 + 正负平衡（老板 2026-12-17 口径）----------
    def _rnd_hold(self, k=1.0):
        """单拍按住时长：在三倍区间 [VERT_HOLD_LO, VERT_HOLD_HI] 内随机。"""
        try:
            h = random.uniform(VERT_HOLD_LO, VERT_HOLD_HI)
        except Exception:
            h = VERT_HOLD
        return max(0.20, float(h) * float(k))

    def _rnd_gap(self):
        """两拍之间的最小间隔：同样随机，避免节奏机械感。"""
        try:
            return random.uniform(BEAT_GAP_LO, BEAT_GAP_HI)
        except Exception:
            return VERT_BEAT_SEC

    def _balance(self, side):
        """正负平衡：抬/降累计秒数之差超过容差就强制反向，保证高度轴上下对称。

        随机时长之后，光靠"方向交替"不再能保证净高度守恒（一次抬 4.5s、一次降 1.5s
        就是净爬升）。这里按累计秒数记账，谁亏空就补谁。
        返回 (最终方向, 平衡调整说明)。
        """
        up = float(getattr(self, "beat_up_s", 0.0) or 0.0)
        down = float(getattr(self, "beat_down_s", 0.0) or 0.0)
        if (up + down) < VERT_HOLD_LO:
            return side, ""
        tol = max(BAL_ABS, BAL_TOL * max(up, down))
        if side == "DOWN" and (down - up) > tol:
            return "UP", "正负平衡：降 %.1fs 已多于抬 %.1fs %.1fs → 改抬" % (down, up, down - up)
        if side == "UP" and (up - down) > tol:
            return "DOWN", "正负平衡：抬 %.1fs 已多于降 %.1fs %.1fs → 改降" % (up, down, up - down)
        return side, ""

    def _fire(self, now, side, why, hold, urgent=False):
        """发一拍升降：记账（次数 + 累计秒数）、重掷下一次间隔，返回四元组给 tick。"""
        self.beat_t = now
        self.beat_gap = self._rnd_gap()
        self.beat_hold = float(hold)
        self.beat_side = "UP" if side == "DOWN" else "DOWN"
        self.beat_n += 1
        if side == "UP":
            self.beat_up += 1
            self.beat_up_s = float(getattr(self, "beat_up_s", 0.0) or 0.0) + float(hold)
        else:
            self.beat_down += 1
            self.beat_down_s = float(getattr(self, "beat_down_s", 0.0) or 0.0) + float(hold)
        return side, why, urgent, float(hold)

    def _inband_side(self, now, bf, gf, gnd_ok):
        """F325：高度带内也做起伏（成对上下），否则真机只在越界时才动、观感是一条平线。"""
        if not INBAND_WAVE or random.random() > INBAND_P:
            self.skip = "高度带内（天空 %.0f%%）保持" % (bf * 100)
            return None, "", False, None
        side = self.beat_side or "UP"
        # 不许把高度带顶穿：快到上沿只许降、快到下沿只许抬
        if side == "UP" and bf >= INBAND_UP_MAX:
            side = "DOWN"
        if side == "DOWN" and bf <= INBAND_DOWN_MIN:
            side = "UP"
        # 下降通道的安全闸：地形不可信 / 地形占比已偏多 → 这一拍只起伏向上
        if side == "DOWN" and (not gnd_ok or gf >= GND_DESCEND_MIN):
            side = "UP"
        side, _bal = self._balance(side)
        why = ("带内起伏%s（天空 %.0f%% / 地形 %.0f%%）"
               % ("抬" if side == "UP" else "降", bf * 100, gf * 100))
        if _bal:
            why = why + "｜" + _bal
        return self._fire(now, side, why, self._rnd_hold(INBAND_K))

    def _beat_side(self, now, blue, ground, gnd_ok):
        """F324：直白按键控高（老板 2026-12-17 口径）。

        老板口径：S 跑法「只修正的是空格和 CTRL，上升和下降的平衡，通过直白的按键修正高度」，
        并强调「别靠调镜头，我实机按 CTRL 完全能下降」。所以这里不再做方向严格交替、
        不再做净高度配额，只拿画面天空占比当高度尺：

          天空 >= ALT_BAND_HI(0.80) -> 太高 -> CTRL
          天空 <= ALT_BAND_LO(0.45) -> 太低 -> SPACE
          带内                     -> 高度正好 -> 本拍不动

        安全闸只留一条硬的：地形 >= GND_HIGH 贴脸 -> 无条件抬（仍受 VERT_COOL 约束，不连点）。
        旧版把「地形闸 / 压降无效静默 / 净配额」叠在一起，真机上下发成了只抬不降，
        这正是老板反馈的「只会飞不会降」。返回 (want, why, urgent)，want=None 表示本拍不动。
        """
        gf, bf = float(ground), float(blue)
        # 安全闸：贴脸地面 —— 无条件改抬，但仍受 VERT_COOL 最小间隔约束（不连点/不盲点）
        if gf >= GND_HIGH:
            if now - self.beat_t < VERT_COOL:
                return None, "", False, None
            return self._fire(now, "UP",
                              "安全闸：地形 %.0f%% 贴脸，强制抬" % (gf * 100),
                              self._rnd_hold(), urgent=True)

        if not VERT_BEAT_ON:
            return None, "", False, None
        # F325：间隔改为随机（旧版固定 VERT_BEAT_SEC=3.00，节奏机械）
        if now - self.beat_t < float(getattr(self, "beat_gap", VERT_BEAT_SEC) or VERT_BEAT_SEC):
            return None, "", False, None

        if bf >= ALT_BAND_HI:
            side = "DOWN"
            why = "高度偏高（天空 %.0f%%）→ CTRL 降" % (bf * 100)
        elif bf <= ALT_BAND_LO:
            side = "UP"
            why = "高度偏低（天空 %.0f%% / 地形 %.0f%%）→ SPACE 抬" % (bf * 100, gf * 100)
        else:
            # F325：带内不再一律"保持"，改为成对的小幅起伏（老板：起伏幅度要更大、要真的上下摆）
            return self._inband_side(now, bf, gf, gnd_ok)

        # F325：越界修正 = 高度带的硬需求，不在这里做正负平衡。
        # 站在天空 90% 还为了"记账对称"按一次 SPACE，等于抵消刚刚的压降修正；
        # 正负平衡只在"带内"无绝对高度依据时起作用（见 _inband_side），专门防带内漂移。
        return self._fire(now, side, why, self._rnd_hold())

    def _wave_side(self, blue, ground, bv, gnd_ok):
        """v52：起伏方向判定（UP/DOWN/None）。所有安全边界都收在这里——宁可不摆，也不砸地。

        口径：只在"中空区"（画面里既有天空也有地形）做起伏，因为此时 sky/ground 两个指标
        同时有判别力；纯空域（ground≈0）交给门限三态压降，贴脸地面交给强制抬升，都不掺和。
        压降额外要求：地形指标可信（本段见过地形色）、地面没高过基线、且可视地形未过阈值。
        """
        # 用实例属性做名字会遮住方法，这里改用模块级常量名，避免 self.wave_side 冲突
        if not (WAVE_BLUE_LO <= float(blue) <= WAVE_BLUE_HI):
            return None
        if float(ground) >= GND_HIGH:
            return None
        mid = (WAVE_BLUE_LO + WAVE_BLUE_HI) * 0.5
        if float(blue) >= mid:
            # 天空偏多 → 波谷（轻降）
            if gnd_ok and 0.05 <= float(ground) <= float(bv) + HYST \
                    and float(ground) < WAVE_GND_MAX:
                return "DOWN"
            return None
        # 天空偏少 → 波峰（轻抬）
        if float(ground) < WAVE_GND_MAX or float(blue) < WAVE_BLUE_LO + 0.05:
            return "UP"
        return None

    def tick(self, gone, blue=0.0, ground=0.0, lowgrad=0.0):
        """gone=本段已飞米数。返回 dict(lat=..., vert=..., why=...)，值为 None 表示本拍不动手。"""
        now = time.time()
        self.skip = ""
        out = dict(lat=None, vert=None, why="", state=self.state,
                   lat_hold=self.p["lat_hold"], vert_hold=None)

        # 冻结判定：画面太平滑，sky/ground 不可信（洞内、贴墙、全水）
        self.frozen = (lowgrad > LOWGRAD_FREEZE)
        if self.frozen:
            self.skip = "画面平滑/指标不可信，冻结升降"

        # ---- 基线采集 ----
        if self.base_v is None or now - self.base_t >= BASE_UPDATE:
            self.base.append(float(ground))
            if len(self.base) > BASE_HIST:
                self.base.pop(0)
            if (now - self.t0) >= BASE_WARMUP or len(self.base) >= BASE_HIST:
                try:
                    self.base_v = float(statistics.median(self.base))
                except Exception:
                    self.base_v = float(ground)
            self.base_t = now

        # ---- 纵向三态（v50：地形指标先验可信度 + 压降无进展自停）----
        if not self.frozen:
            bv = self.base_v if self.base_v is not None else float(ground)
            self.gnd_max = max(self.gnd_max, float(ground))
            # gnd_ok：本段是否见过"可信的地形色"。空域/云海/水面全程 ground≈0，此时 ground 无判别力
            gnd_ok = (self.gnd_max >= GND_TRUST_MAX)
            want = None
            why = ""
            _beat_done = False
            if VERT_BEAT_ON:
                # F317：节拍驱动升降（方向交替），画面指标只在这里做安全闸
                # F325：返回里多一个 hold —— 单拍按住时长在三倍区间内随机
                want, why, urgent, _hold = self._beat_side(now, blue, ground, gnd_ok)
                _beat_done = True
                if want is None:
                    self.state = "HOLD"
                    self.same = 0
                else:
                    self.vert_t = now
                    self.vert_n += 1
                    self.same = 0
                    self.state = want
                    out["vert"] = "SPACE" if want == "UP" else "CTRL"
                    out["vert_hold"] = _hold
                    out["why"] = why
                    if want == "DOWN":
                        # 压降进展检测（无进展 → 静默，避免一路砸地）
                        if self.down_g0 is None:
                            self.down_g0, self.down_b0, self.down_n = float(ground), float(blue), 1
                        elif (abs(float(ground) - self.down_g0) > HYST * 0.5
                              or (self.down_b0 is not None
                                  and abs(self.down_b0 - float(blue)) > HYST * 0.5)):
                            self.down_g0, self.down_b0, self.down_n = float(ground), float(blue), 1
                        else:
                            self.down_n += 1
                            if self.down_n >= DOWN_NOPROG:
                                self.down_freeze_t = now + DOWN_FREEZE_SEC
                                self.down_block += 1
                                self.down_g0, self.down_n = None, 0
                    else:
                        self.down_n, self.down_g0, self.down_b0 = 0, None, None
            if not _beat_done:
                if ground >= GND_HIGH:
                    # 贴脸地面：必须抬，不受任何自停限制
                    want, why = "UP", "地形占比 %.0f%%（贴脸地面）" % (ground * 100)
                elif blue >= SKY_HIGH:
                    # v50：压降只认"天空占比高"这一条可靠信号
                    want, why = "DOWN", "天空 %.0f%%（偏高）" % (blue * 100)
                elif gnd_ok and blue <= SKY_MID and ground >= GND_LOW:
                    want, why = "UP", "天空仅 %.0f%% / 地形 %.0f%%（偏低）" % (blue * 100, ground * 100)
                elif gnd_ok and blue <= SKY_MID and ground > bv + HYST:
                    want, why = "UP", "地形 %.0f%% > 基线 %.0f%%（偏低）" % (ground * 100, bv * 100)
                elif not gnd_ok and blue < SKY_HIGH:
                    self.skip = "地形指标不可信（本段最大 %.0f%%），纵向保持" % (self.gnd_max * 100)
                urgent = (want == "UP" and ground >= GND_HIGH)
                # ---- v50 压降无进展自停 ----
                if want == "DOWN":
                    if now < self.down_freeze_t:
                        self.down_block += 1
                        self.skip = "压降无效自停中（剩 %.0fs）" % (self.down_freeze_t - now)
                        want = None
                    elif self.down_g0 is None:
                        self.down_g0, self.down_b0, self.down_n = float(ground), float(blue), 0
                    elif (float(ground) - self.down_g0) > HYST * 0.5:
                        # 压降有效（地形变多 = 确实在降低），重置计数继续压，直到接近地面
                        self.down_g0, self.down_b0, self.down_n = float(ground), float(blue), 0
                    elif self.down_b0 is not None and (self.down_b0 - float(blue)) > HYST * 0.5:
                        # F286：地形色没变多、但天空占比明显变少 → 同样证明高度在下降。
                        # 纯空域/云海/水面画面里 terrain 恒为 0，旧逻辑在这里必然误判"无进展"。
                        self.down_g0, self.down_b0, self.down_n = float(ground), float(blue), 0
                    elif self.down_n >= DOWN_NOPROG:
                        # 压了 DOWN_NOPROG 次，地形占比没变多 → 压降对这个场景无效，别再往下砸
                        self.down_freeze_t = now + DOWN_FREEZE_SEC
                        self.down_block += 1
                        self.skip = ("压降 %d 次无进展（地形 %.0f%%→%.0f%%），纵向静默 %.0fs"
                                     % (self.down_n, self.down_g0 * 100,
                                        float(ground) * 100, DOWN_FREEZE_SEC))
                        self.down_g0, self.down_n = None, 0
                        want = None
                if want is None:
                    self.state = "HOLD"
                    self.same = 0
                else:
                    # v50 修正旧缺陷：same 原为"每拍同向 +1"，一旦超限就再也不减，稳定场景下永久锁死升降。
                    # 改为"已发脉冲次数"，只在真正按键后 +1；UP/DOWN 都限次，仅"贴脸地面"强制抬不受限，
                    # 否则低频贴地巡航会一路抬不停（越抬越高）。
                    if want != self.state:
                        self.state, self.same = want, 0
                    # v50：上一次动作若确实改变了画面（地形占比明显变化），说明方向有效 → 重置同向计数，
                    # 避免"抬/压 3 次后卡住不动"。仅在画面没反应时才受 VERT_MAX_SAME 限制。
                    if self._last_g is not None and abs(float(ground) - self._last_g) > HYST * 0.5:
                        self.same = 0
                    self._last_g = float(ground)
                    ok = urgent or (now - self.vert_t >= VERT_COOL
                                    and (want == "DOWN" or self.same < VERT_MAX_SAME))
                    if ok:
                        self.vert_t = now
                        self.vert_n += 1
                        self.same += 1
                        out["vert"] = "SPACE" if want == "UP" else "CTRL"
                        out["why"] = why
                        if want == "DOWN":
                            self.down_n += 1
                        else:
                            self.down_n, self.down_g0, self.down_b0 = 0, None, None
                    else:
                        self.skip = "升降冷却/同向超限（%s）" % why

                # ---- v52 纵向起伏（B 项）：让高度成"波"而不是"台阶" ----
                # 只在门限三态本拍没动作时补；且必须上下交替（wave_side 记录上次方向）。
                # 安全边界全在 _wave_side 里：中空区才启用、没有可信地形锚点不许降。
                if WAVE and not VERT_BEAT_ON and out["vert"] is None:
                    _w = self._wave_side(blue, ground, bv, gnd_ok)
                    if _w and _w != self.wave_side and now - self.vert_t >= WAVE_COOL:
                        self.vert_t = now
                        self.vert_n += 1
                        self.wave_n += 1
                        self.wave_side = _w
                        self.state = _w
                        self.same = 0
                        out["vert"] = "SPACE" if _w == "UP" else "CTRL"
                        out["vert_hold"] = WAVE_HOLD
                        out["why"] = (out["why"] + "｜" if out["why"] else "") + \
                                     "起伏%s（天空 %.0f%% / 地形 %.0f%%）" % (
                                         "抬" if _w == "UP" else "降", blue * 100, ground * 100)

        # ---- 横向 S（距离触发，速度无关）----
        leg = self.p["leg_m"]
        lam = self.p["lam_eff"]
        usable = max(0.0, leg - 2.0 * SETTLE_M)
        if usable < MIN_SWING_M:
            # v51：红线封顶/极短段（如封顶后只剩 1m）不再假装跑 S，避免"半波 0m"的假日志
            self.skip = self.skip or ("可用摆动区 %.0fm < %.0fm，本段不摆" % (usable, MIN_SWING_M))
        elif gone < SETTLE_M or gone > leg - SETTLE_M:
            self.skip = self.skip or ("段首/段末 %.0fm 内不摆" % SETTLE_M)
        else:
            idx = int((gone - SETTLE_M) / max(1.0, lam))
            phase = (gone - SETTLE_M) - idx * max(1.0, lam)
            if phase < LAT_PHASE_START * lam:
                self.skip = self.skip or "相位起点，等稳定"
            else:
                # 每半波只发一次脉冲
                if idx != self.lat_idx and now - self.last_lat_t >= LAT_COOL:
                    side = "A" if (idx % 2 == 0) else "D"
                    if out["vert"] is not None:
                        self.skip = "同拍高度优先，横移下一拍"
                    else:
                        self.lat_idx = idx
                        self.last_lat = side
                        self.last_lat_t = now
                        self.lat_n += 1
                        out["lat"] = side
                        out["why"] = (out["why"] + "｜" if out["why"] else "") + \
                                     "第 %d/%d 个半波 → %s" % (idx + 1, 2 * self.p["n"], side)
        out["skip"] = self.skip
        return out

    # ---------- 日志摘要 ----------
    def snapshot(self, gone=0.0):
        return ("S 跑法｜%s｜已飞 %.0f/%.0fm，半波 %.0fm（摆幅 %.0fm，斜率 %.2f），基线地形 %.0f%%"
                "（%s，本段最大 %.0f%%），横移 %d、升降 %d（起伏 %d），状态 %s%s%s｜节拍 抬 %d/%.1fs 降 %d/%.1fs（否决 %d，上次 %.2fs）"
                % ("全覆盖型" if self.mode == "cover" else "省时型",
                   gone, self.p["leg_m"], self.p["lam_eff"], self.p["A"], self.p.get("slope") or 0.0,
                   (self.base_v or 0.0) * 100,
                   "地形可信" if self.gnd_max >= GND_TRUST_MAX else "地形不可信",
                   self.gnd_max * 100,
                   self.lat_n, self.vert_n, self.wave_n, self.state,
                   "（冻结）" if self.frozen else "",
                   ("（压降自停 %d 次）" % self.down_block) if self.down_block else "",
                   self.beat_up, float(getattr(self, "beat_up_s", 0.0) or 0.0),
                   self.beat_down, float(getattr(self, "beat_down_s", 0.0) or 0.0),
                   self.beat_block, float(getattr(self, "beat_hold", 0.0) or 0.0)))
