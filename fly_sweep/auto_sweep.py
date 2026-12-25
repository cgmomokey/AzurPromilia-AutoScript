# -*- coding: utf-8 -*-
"""F389（2026-12-23 老板）：定时自动开游戏 → 扫图 → 扫完关游戏。

老板原话：
  「由于扫图太耗时间了，我希望增加一个到点自动打开游戏扫图，扫图完毕自动关闭的功能。
    可以自动输入定时一键扫描的时间，这样，比如我设置在半夜 4：30，只要我电脑没关，
    UI 打开的，UI 助手就能自动启动游戏，扫图，关闭游戏。」
  「定时扫图，默认时间是可以手动输入的，玩家可以设置 0~24 小时。」
  「首次上线自动匹配，可以。」（= 登录界面用模板匹配点「开始旅程」进游戏）
  「能关就关，不能关也没事，主要是关闭游戏。」

设计边界（项目红线）：
  · 只点「模板匹配 >= 阈值」的按钮，绝不盲点；每次点击都重新抓帧匹配，禁连点。
  · 点击只在登录/开场界面（扫图子进程还没起来）发生；扫图期间本模块不碰键鼠。
  · 坐标契约：客户区帧坐标 + 客户区左上角屏幕坐标换算，点前校验窗口前台与点落在客户区内。
  · 失败不静默：每一步写 temp/auto_sweep.log，UI 侧再弹窗汇报。

被谁用：助手界面.pyw（F389 面板 + _auto_tick 定时器）。本模块只做“业务动作”，
不创建窗口、不弹 messagebox —— 弹窗归 UI 主线程。
"""
import os
import sys
import json
import time
import ctypes
import subprocess
import threading
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
CFG_PATH = os.path.join(HERE, "temp", "auto_sweep.json")
LOG_PATH = os.path.join(HERE, "temp", "auto_sweep.log")
TPL_START = os.path.join(HERE, "templates", "btn_start_journey.png")
# 本机实拍模板（2026-12-23 从 1600x900 真实登录页裁出，100x26）。
# 旧 AzurAssistant 模板是 1920x1080 口径的 128x32，在当前版本登录页动态背景上
# 实际只有 0.75 分，够不到 0.80 阈值；本机模板跨帧稳定 0.84，两张一起取最高分。
TPL_START_LOCAL = os.path.join(HERE, "templates", "btn_start_journey_local.png")
# 登录页旁证：左下角年龄分级图标（静态、不随动画变，实测稳定 0.88）。
# 它的作用是「证明当前还在登录页」——按钮分数不够时绝不放行去扫图。
TPL_AGE = os.path.join(HERE, "templates", "age_rating.png")

GAME_TITLE = "AzurPromilia"
GAME_EXE = "AzurPromilia.exe"
# ★F459：③ 档（标题包含匹配）里被进程校验挡掉的窗口，同一 hwnd 只记一次日志，
#   免得定时链每拍都刷同一条「跳过浏览器窗口」。
_F459_SKIP = set()
# ★ F441（2026-12-25 老板「启动游戏这个做成通用的，不管谁电脑，第一次都搜索寻找客户端」）：
#   原来这里是唯一一条硬编码的 settings.json 路径（开发机专用）。换台机器
#   永远读不到 → launcher_path() 返回空 → 定时准备游戏直接判「启动失败」并结束（隔壁机
#   2026-12-25 02:18 那次就是这么停的）。现在把它降级成「候选之一」，真正的路径由
#   launcher_path() 走通用搜索（配置/缓存/环境变量/进程反查/注册表/磁盘搜索）。
AZ_ASSIST_SETTINGS = os.environ.get("AA_SETTINGS") or r"C:\AzurAssistant\settings.json"   # 兼容旧名：候选之一
AZ_ASSIST_DIRS = (                                          # AzurAssistant 安装目录候选
    r"C:\AzurAssistant",
    os.path.join(os.path.expanduser("~"), "AzurAssistant"),
    os.path.join(os.environ.get("LOCALAPPDATA") or "", "AzurAssistant"),
    os.path.join(os.environ.get("APPDATA") or "", "AzurAssistant"),
)
LAUNCHER_NAMES = ("launcher.exe", "AzurPromiliaLauncher.exe", "azurpromilia_launcher.exe")
LAUNCHER_DIR_HINTS = ("azurpromilia", "蓝色星原", "蓝源", "bilibili")
LAUNCHER_CACHE = os.path.join(HERE, "temp", "launcher_path.json")
LAUNCHER_CACHE_TTL = 7 * 24 * 3600.0   # 缓存 7 天；文件不在了会立刻重搜
LAUNCHER_SEARCH_BUDGET = 12.0          # 磁盘搜索软超时（秒）：超时就用已找到的最好结果
LAUNCHER_SEARCH_DEPTH = 4              # 从盘根往下最多找几层目录

# 模板来自 AzurAssistant\assets\start-journey\start-button.png（128x32，文字「开始旅程」）。
# 两边游戏画面缩放不一定一致，故多尺度匹配；阈值取 0.80（同项目 btn_teleport 用法）。
MATCH_THR = 0.80
# ★F397：「开始旅程」宽松阈值 —— 只在「左下年龄分级图标旁证成立 + 比例位置窗命中」
#   双证据都在时启用（见 click_start_journey）。实测 04:00 那晚卡在 0.767/0.784/0.797，
#   差 0.003~0.033 够不到 0.80，一直不放行；但同一帧年龄图标稳定 0.880、位置也在登录页
#   按钮窗内 —— 那是同一个按钮的边缘帧，不是盲点。有这两重旁证时按 0.74 放行，日志明写。
MATCH_THR_LOOSE = 0.74
MATCH_SCALES = tuple(round(0.60 + 0.05 * i, 2) for i in range(17))   # 0.60 ~ 1.40
CLICK_TRIES = 3           # 最多点 3 次（每次必须重新匹配到才点，禁连点）
CLICK_GAP = 8.0           # 两次尝试之间至少 8s，给加载留时间
BOOT_WAIT = 180.0         # 等 AzurPromilia 窗口出现上限（秒）
# ★F449：BOOT_WAIT 用完后**游戏进程还活着**，就再加时等一轮（只加一次）。
#   隔壁机 2026-12-25 17:29 那回是「进程起来了、窗口一直认不到」，180s 到点就判死；
#   进程还在说明不是崩溃，多给 120s 比直接失败划算。日志会明写是加时那一轮。
BOOT_WAIT_EXTRA = 120.0
# ★F450（2026-12-25 老板「失败不终局，可以加上这个」）：BOOT_WAIT + BOOT_WAIT_EXTRA
#   用完、但游戏进程还在 → 不再判死，进入「守望窗口」：每 5s 认一次，进程消失才收手，
#   过程中窗口一出现就照常往下点开始旅程 / 点月卡层。
#   隔壁机那回的证据：17:23 与 17:26 两轮都是「进程起来、180s 认不到窗口 → 强杀重启」，
#   而 17:29 手动一键扫荡 3 秒就锁到 hwnd=788966 —— 窗口是有的，只是比 300s 更晚。
#   默认守 30 分钟（配置项 watch_max 可改），超时仍不出现才按原口径判失败。
WATCH_MAX = 1800.0
LOGIN_SETTLE = 8.0        # 窗口出来后再等一下，等登录界面渲染完
START_WAIT = 150.0        # 等「开始旅程」页出现总上限（含资源加载黑屏段）
LOAD_DARK_MEAN = 12.0     # 帧均值低于此 = 还在加载（黑屏），此状态绝不放行
UNKNOWN_LIMIT = 3         # 连续 N 次「非黑屏但没按钮」才判定已在游戏内
AGE_THR = 0.80            # 左下年龄分级图标阈值（登录页旁证）
# 「开始旅程」按钮在客户区的位置窗口（比例）。实测 1600x900 下按钮中心
# (800,737) = (0.500W, 0.819H)；AzurAssistant 参考 1920x1080 的 StartClick(960,885)
# 按同比例换算是同一点，说明这是定值 UI 布局，用比例窗口卡住可防误匹配。
START_POS_X = (0.40, 0.60)
START_POS_Y = (0.74, 0.88)
AGE_POS_X = (0.00, 0.22)   # 年龄分级图标在左下角
AGE_POS_Y = (0.82, 1.00)

# --- 启动器「启动游戏」按钮：走 CDP 点击（2026-12-23 实测定案）---------------
# 官方启动器是 Electron 外壳，页面里按钮是 <div class="LaunchGameBtn_*">「启动游戏」；
# 游戏本体直启会被拦（弹「请使用启动器启动游戏」），启动器命令行也没有拉起游戏的参数
# （单实例 socket 只做 showMainWin，argv 只有 source= 埋点）。所以在启动器启动时加
# --remote-debugging-port，用 CDP 派发鼠标事件点按钮：不移动物理鼠标、不抢键鼠、
# 与窗口尺寸/缩放无关，比截图模板稳。
DEBUG_PORT = 19222        # 启动器调试端口（仅本机回环；启动器退出即随进程消失）
CDP_WAIT = 60.0           # 等启动器页面可用上限（秒）
LAUNCH_CLICK_WAIT = 90.0  # 点完「启动游戏」等游戏进程出现上限（秒）
LAUNCHER_IMGS = ("launcher.exe",)

# --- 第三级：3D 世界就绪前，点画面跳过月卡/公告层（F394，2026-12-23 老板口径）----
# 老板原话：「进入游戏时，每天凌晨 4 点后，会有个月卡画面，也需要点击任意画面才能
# 正常进入 3D 界面」「开始游戏界面点击后是不是进入加载界面？在正确识别 3D 世界界面
# 之前，鼠标任意点击画面就行」「没用月卡界面的截图素材，能做吗，就点一下」。
# 因此这里**不做月卡模板匹配**（没素材、每月还会换图），只做「3D 世界界面」识别；
# 没识别到 3D 世界之前，就定期在画面中心点一下。点击前提依然是：窗口在前台 + 画面
# 不是加载黑屏（黑屏点了也没用），点击前每次重新抓帧判断，绝不连点。
# 3D 世界判据：左上小地图圆环（口径同 fly_sweep.py::MM_CX/MM_CY/MM_R，客户区
# 1600x900 下圆心 (121,102)、半径 77）。2D 登录页/加载页/月卡画面都没有这个圆环，
# 用它判断「真的站在 3D 世界里了」比任何新素材都稳。
MM_CX, MM_CY, MM_R = 121, 102, 77     # 小地图圆心/半径（1600x900 客户区口径）
MM_RING_HIT = 0.85        # 圆环命中角占比阈值（正样本实测 0.958，负样本 ≤0.42）
MM_RING_CONS = 15.0       # 环带径向梯度对比阈值（正样本实测 21.8）
ANYCLICK_GAP = 5.0        # 两次「跳过点击」之间至少隔 5s
ANYCLICK_TRIES = 15       # 最多点 15 次（防呆：真出问题也不会无限点下去）
WORLD_WAIT = 180.0        # 等「3D 世界就绪」总上限（秒）

# ★F471（2026-12-26 老板「AzurAssistant 的代码能认啊，小地图认不出，加这个，反正都有，
#   调用，源码，公开版本都加」）：3D 世界判据补强——直接调用 AzurAssistant 的 world 判据
#   （world-esc 半透明 Esc 标记 + world-menu / world-chat-hud 等 HUD 模板），不再只靠
#   小地图圆环的径向对比。本机同一帧实拍两组指标对比：
#     · 圆环：命中 88.9% / 对比 23.4；但定时那一刻对比在 13.5~15.0 之间抖，旧判据
#       （对比 ≥15）不放行 → 2026-12-26 01:52 定时那一轮画面已是 3D 却判"没进世界"，整轮放弃；
#     · AA ：world-esc 0.951 / world-menu 0.934 / world-chat-hud 0.975（阈值 0.72/0.80/0.85），
#       大地图帧上三项只有 0.241/0.261/0.208，区分度远大于"对比"这一个标量。
#   接入方式：复用 fly_sweep/aa_ui.py（F73 起就按 AA 原始 ROI/阈值/Channel 走
#   TM_CCOEFF_NORMED，等比 letterbox 归一到 1920x1080），只探这 4 个 world 模板，
#   不跑全量 128 项，单帧毫秒级。
#   ★二次确认：AA 判据成立时**仍要求小地图圆环粗命中**（ratio >= AA_MM_MIN_RATIO），
#   防"哪天 AA 模板在登录页/加载页误报"就带着 2D 层去扫图（登录页/加载页圆环命中 0%）。
#   旧圆环判据（MM_RING_HIT + MM_RING_CONS）原样保留、独立放行：新判据只做补强，不改旧口径。
AA_WORLD_WANT = ("world-esc", "world-menu", "world-hud", "world-chat-hud")
AA_WORLD_ESC_MIN = 0.72   # world-esc 阈值（AA 原值）
AA_WORLD_MIN_HITS = 1     # 除 esc 外，world HUD 模板至少命中几个（按各模板自带 thr）
AA_MM_MIN_RATIO = 0.60    # AA 成立时要求的小地图圆环粗命中下限（正样本实测 0.889~0.903）

# ★F398（2026-12-24 老板）：「窗口还原，最多 3 轮，次数多点」「加个更新识别，就是这个界面
#   下方有进度条」「如果启动失败，检测到游戏在运行，那 10 分钟后关闭游戏窗口重启，这十分钟
#   是等待更新的时间，重启最多尝试 2 轮」「当天进入游戏成功，重启判定就不生效」「F10 停止
#   对定时启动无效，加上去」。
FG_TRIES = 6              # 窗口前置轮数（F397 是 3 轮，实测凌晨前台锁常常 3 轮不够）
FG_ROUND_SLEEP = 0.35     # 每轮之间的等待（总计约 2s，仍属「只前置窗口」的量级）
UPDATE_WAIT = 600.0       # 识别到「界面下方进度条」= 正在更新/下载：最多等这么久（10 分钟）
UPDATE_ROI = (0.06, 0.78, 0.94, 1.00)   # 进度条带：客户区下方一整条（含背景进度槽）
PB_BRIGHT = 150           # 进度条亮像素阈值（灰度）
PB_MIN_RUN = 0.10         # 亮段最短占 ROI 宽度比例（再短就是文字/图标，不是进度条）
PB_MAX_ROWS = 14          # 候选亮行数上限（超了说明是大面积亮块/白屏，不是细条进度条）
PB_STREAK = 2             # 连续这么多帧都识别到才算「在更新」（防单帧噪声误判）
PB_CONTRAST = 12.0        # 亮条与周边的灰度对比下限（纯白块/白屏靠这条挡掉）

# ★F401（2026-12-24 老板「1.索引，你直接进入游戏截图，不要自己算」，上一轮原话「正好是
#   进游戏的更新界面，你认一下，下次定时开启游戏，看到这个就点确定，把代码加入」）：
#   进游戏时的「需要更新 xxx M 的游戏资源」确认弹窗必须自己点「确定」，否则根本进不去。
#   旧链路只认 F398 的「界面下方进度条」，而这个弹窗出现时**下方还没有进度条**——本机真机帧
#   实测（1600x900，wgrab 直接抓客户区）：帧均值 98.24（远高于 LOAD_DARK_MEAN 12，不走黑屏
#   分支）、_progress_bar=False、_match_start=0.601、_world_ready=False，于是
#   click_start_journey 只会计 3 次「非黑但没按钮」就 return True「按已在游戏内处理」，
#   带着更新弹窗去扫图，整轮必废。故补这条识别 + 点击。
#   模板取自老板真机更新弹窗实拍帧，按 RapidOCR 定到的「确定」文字框 (1110,548,36x22)
#   外扩上下文裁成 47x32 灰度图（templates\upd_confirm.png）。
#   实测区分度：整帧自匹配 1.0000 @ (1130,558)；排除自身邻域后次高仅 0.5961；隔壁「退出」
#   模板对「确定」区域 -0.7432 —— 不会被当成「退出」误点，也不会把「退出」当「确定」。
TPL_UPD_CONFIRM = os.path.join(HERE, "templates", "upd_confirm.png")
UPD_THR = 0.85                   # 命中阈值（自匹配 1.0000 / 次高 0.5961，0.85 留足余量）
UPD_ROI = (0.40, 0.40, 1.00, 0.90)   # 搜索框：弹窗中下部（避开标题「提示」和正文）
UPD_POS_X = (0.60, 0.82)         # 「确定」位置窗（实测中心 cx=0.7049~0.7059）
UPD_POS_Y = (0.53, 0.72)         # 实测中心 cy=0.6200
UPD_CLICK_MAX = 2                # 最多点 2 次「确定」（点完还挂着就转去等，绝不连点）
UPD_GAP = 3.0                    # 两次「确定」之间至少隔 3s

# ★F402（老板 2026-12-24：「你直接点确定，然后会有更新界面，截图认识一下，下次定时启动
#   如果遇到更新就能识别」）：真机实测点完「确定」后 +2.5s / +5.0s 抓到更新界面 ——
#   画面是一张 3D 场景图，左下固定写「更新中」@(314,841,49x21)，下方 y=819~823 有一条
#   随进度右移的亮滑块；同一批帧里「开始旅程」只有 0.607~0.627、「在下方找进度条」也
#   不命中（亮段 113~126px，够不着旧口径要求的 10% 宽）—— 旧逻辑会在 UNKNOWN_LIMIT(3)
#   次后把它当「已在游戏内」放行，带着更新界面去扫图。所以更新界面必须单独认。
#   模板取自真机帧裁的原图（65x37 灰度），实测自匹配 1.0000 / 次帧 0.9627，
#   负样本（确认弹窗、登录页 3 帧、暗背景 5 帧、抹掉「更新中」、全黑、噪声）最高 0.60。
TPL_UPD_PANEL = os.path.join(HERE, "templates", "upd_doing.png")
UPD_PANEL_THR = 0.82             # 正样本 0.9627~1.0000，负样本 ≤0.6025，0.82 两侧都留余量
UPD_PANEL_SCALES = (0.90, 0.95, 1.00, 1.05, 1.10)   # 客户区固定 1600x900，小范围兜分辨率漂移
UPD_PANEL_ROI = (0.10, 0.86, 0.60, 0.99)            # 「更新中」所在的左下带
UPD_PANEL_POS_X = (0.14, 0.30)   # 实测中心 cx=338/1600=0.2113
UPD_PANEL_POS_Y = (0.92, 0.97)   # 实测中心 cy=851/900=0.9456
UPD_PANEL_STREAK = 2             # 连续 2 帧都认到才采信（单帧噪声不算）
UPD_APPEAR_WAIT = 30.0           # 点过「确定」后等更新界面出现，这段时间一律不点任何按钮
UPD_BAR_ROI = (0.15, 0.900, 0.80, 0.925)            # 进度滑块那几行（实测 y≈810~832）
UPD_BAR_BRIGHT = 170             # 滑块亮块阈值（实测亮块均值 170+，背景 60~77）
UPD_BAR_MIN_RUN = 0.04           # 亮段至少占 ROI 宽的 4%（实测 113~126px / 1040px）
UPD_BAR_X0 = 0.168               # 滑块中心 = 0% 的归一化 x（39.93%/91.01% 两帧线性拟合）
UPD_BAR_X1 = 0.766               # 滑块中心 = 100%
# ★F403（2026-12-24 老板：「我们之前无法确定更新，所以有 2 次十分钟的死板重启，修正这个。
#   现在能识别更新了，重启条件就改成无法识别、扫图失败，重启」）：
#   F398 时代认不出更新界面，只能「启动失败 → 死等 10 分钟赌它在更新 → 关游戏重启，最多 2 轮」。
#   F402 已经能在进游戏链路里认出「更新中」界面并原地等到更新下完，所以那 10 分钟盲等整段删掉：
#     认得出更新界面  → 不关游戏、不重启，原地等它下完（最多 RESCUE_WAIT）
#     认不出任何界面  → 等满 RESCUE_CONFIRM 秒仍认不出 → 关游戏重启（这才是那 2 轮该用的地方）
#     现场其实已就绪  → 直接放行，一次都不重启
RESCUE_WAIT = 600.0       # 认得出「更新中」时的等待基数（旧 F403 是「等满就放弃」，见 F404）
RESCUE_CONFIRM = 20.0     # 启动失败后的「现场确认」时长：这段时间连抓几帧判认不认得出界面
RESCUE_CONFIRM_GAP = 4.0  # 现场确认期间抓帧间隔（秒）
RESCUE_TRIES = 2          # 只对「认不出界面」生效的关游戏重启上限（老板口径不变：最多 2 轮）
RESCUE_REGRAB = 1         # 更新下完后允许重跑进游戏链的次数（完了还进不去就交给下一轮）
RESCUE_AFTER_CLOSE = 8.0  # 关掉游戏后等这么久再重新拉起（给进程退出/文件解锁留时间）

# ★F404（2026-12-24 老板：「等满 600 秒仍未下完 → 本轮放弃，不重启，然后干嘛？600 秒过去后，
#   怎么办？有可能更新太长，假设更新了 800 秒」）：
#   F403 把「认得出更新就原地等」写成了「死等 600s，到点就放弃本轮」——这等于把旧的 10 分钟
#   死板等待从「重启前」挪到了「放弃前」，800 秒的大更新照样被砍断，白等一轮。老板口径
#   「更新中不重启、重启只给认不出的现场」必须保留，但「到点」不能再按墙钟算，要按**进度有没有
#   在动**算：
#     · 进度在推进（滑块右移 / 画面在变）→ 一直等下去，等到达硬顶为止；
#     · 进度连续 UPD_STALL_SEC 秒一动不动 → 这才叫「下载卡死」，按「认不出现场」同类处理 → 关游戏
#       重启（断点续传由客户端自己接，比干等一小时更实在）；
#     · 总时长超过 UPD_HARD_MAX（60 分钟）才「本轮放弃」，交给下一轮定时或老板人工。
UPD_STALL_SEC = 180.0     # 进度连续这么多秒没推进 → 判「下载卡死」→ 允许关游戏重启
UPD_HARD_MAX = 3600.0     # 单次更新等待的硬顶（60 分钟），到顶才放弃本轮
UPD_MOVE_PCT = 0.3        # 估算进度比「基线」至少涨这么多（百分点）才算「在推进」
UPD_MOVE_PIX = 2.0        # 取不到滑块时，看画面灰度变化：平均差超过这个值算「画面在动」
UPD_TOP_PCT = 97.0        # 进度顶到 97% 以上多半进「校验/安装」，进度条本来就不动
UPD_TOP_STALL_MUL = 3.0   # 到顶部后停滞阈值放宽倍数（180s → 540s 才判卡死）
ENTER_FLAG = os.path.join(HERE, "temp", "auto_enter_ok.json")   # 「当天已成功进过游戏」台账
STOP_FLAG = os.path.join(HERE, "temp", "auto_stop.flag")        # F10 停止标志（跨 reload 兜底）

# 点哪里：客户区相对坐标（0~1）。
# ★F397（2026-12-24 老板实测 08:18：「月卡画面后有个界面，你点击到了月卡送的东西，
#   点到了正中心的蓝色水滴，但实际需要点击到下面的空白处」）：原口径取中心
#   (0.50,0.50)，而「获得」奖励弹层的内容卡纵向实测占 0.297~0.681、横向 0.378~0.662，
#   客户区中心正好压在上面那颗蓝色水滴（月卡赠送道具）上 —— 15 次点击全打在同一个
#   道具图标上，弹层永远关不掉，3D 世界就绪一路 FAIL。
#   正确落点 = 弹层自己提示的「点击下方空白处关闭」。实测该界面 0.70 以下整片是暗
#   遮罩（亮像素为 0），登录页「开始旅程」按钮实体在 0.804~0.833，故 0.75 这一线
#   两头都不碰，取它当主落点。
#   多落点轮换：同一点连续点无效时换到左右空白，避免像 08:18 那样把 15 次全打在
#   同一个死点上；三个落点都只落在空白/遮罩上，绝不落在按钮或奖励图标上。
ANYCLICK_POS = (0.50, 0.75)          # 主落点：弹层下方空白（兼容旧引用）
ANYCLICK_SAFE = (                    # 轮换落点，全部为空白/遮罩区
    (0.50, 0.75),                    # 正下方空白（老板口径）
    (0.28, 0.80),                    # 左下空白
    (0.72, 0.80),                    # 右下空白
)

# ★F395（2026-12-23 老板「能找到月卡模板就加上，能识别还是要识别的，虽然结果都是
#   点击后月卡模板自动关闭」）：月卡/订阅弹层的两处静态文字模板，取自外部脚本
#   J:\GAL\AzurAssistant\assets\start-journey\，已复制到本项目 assets\（不引用外部路径，
#   免得哪天外面目录被删就跟不上）。
#   monthly-label.png = 「累计订阅剩余」（158x25）
#   monthly-prompt.png = 「点击任意处领取今日订阅配送」（230x23）
TPL_MONTHLY = (os.path.join(HERE, "assets", "monthly-label.png"),
               os.path.join(HERE, "assets", "monthly-prompt.png"))
MONTHLY_THR = 0.78        # 命中阈值。AzurAssistant 原口径 0.85，这里下调：实测同一段
                          # 文字缩到 720p 是 0.847~0.898，叠半透明+噪声还有 0.846，而
                          # 「纯 3D 世界帧 / 黑屏 / 纯灰」三类负样本全是 0.000 —— 0.78
                          # 是给真机压缩和背景透出留的余量；就算误判，也只是日志写
                          # 「月卡层」，动作仍是点一下，不多点也不会停。
# 两行文字在 1920x1080 参考里的 Search 框：label(795,920,330,70)、prompt(795,975,330,65)
# → 合并成 x 795~1125 / y 920~1040。手机端 UI 布局与 PC 版不一定同位置，所以按客户区
# 等比换算后再**向外扩**到「下半屏中间带」，给布局差异留余量；同时靠阈值防误判。
MONTHLY_ROI = (0.18, 0.66, 0.82, 0.99)
# 专用尺度表：MATCH_SCALES 步长 0.05 太粗，安卓 720p 的画面是 1920 参考的 2/3=0.6667，
# 落在 0.65/0.70 之间分数会掉到 0.70（实测），正好卡在阈值下。这里步长 0.015，
# 0.60~1.20 共 41 档，ROI 不大，单帧约 0.2s，只在启动阶段跑，不影响主链。
MONTHLY_SCALES = [round(0.60 + 0.015 * i, 4) for i in range(0, 41)]

DEFAULT_CFG = {
    "on": False,
    "time": "04:30",
    "close_game": True,        # 扫完关游戏（老板：主要是关闭游戏）
    "close_launcher": True,    # 顺手关启动器（能关就关，关不掉不算失败）
    "click_start": True,       # 首次上线模板匹配点「开始旅程」
    "click_any": True,         # ★F394/F397：3D 世界就绪前点弹层下方空白（跳过月卡/公告/奖励层）
    "monthly_detect": True,    # ★F395：先用月卡模板认一下，认得出来就按月卡处理（点击关闭）
    "monthly_thr": MONTHLY_THR,  # ★F395：月卡模板命中阈值，调低了更容易认、也更容易误认
    "debug_port": DEBUG_PORT,  # 启动器调试端口（CDP 点「启动游戏」用）
    "last_fire": "",           # "YYYY-MM-DD HH:MM"，同日同分钟只触发一次
    # ★F437（2026-12-25 老板「当天成功一次后就无法二次定时启动测试」）：触发时连这套
    #   设置的指纹一起记下来。「今天跑过」只拦「设置没动过」；时间/开关改过就当没跑过。
    "last_key": "",
    # ★F398：窗口前置轮数 / 更新识别 / 失败救场（都可手改 temp\auto_sweep.json）
    "fg_tries": FG_TRIES,          # 窗口前置最多几轮（老板：次数多点）
    "update_detect": True,         # 识别「界面下方进度条」= 正在更新/下载
    "update_wait": UPDATE_WAIT,    # 识别到更新后最多等多久（10 分钟）
    # ★F403：救场语义从「盲等 10 分钟再重启」改成「先看现场」：
    #   认得出更新界面 → 原地等更新下完（rescue_wait 是等待上限），不重启；
    #   认不出界面（黑屏/卡死/不属于任何已知态）→ 现场确认 rescue_confirm 秒后关游戏重启，
    #   最多 rescue_tries 轮。rescue_wait 字段保留是为了老配置不报错，含义已变。
    "rescue_on": True,             # 启动失败且游戏在跑 → 看现场（更新就等、认不出才重启）
    "rescue_wait": RESCUE_WAIT,    # 认得出「更新中」时原地等更新下完的等待基数（见 F404）
    "rescue_tries": RESCUE_TRIES,  # 「认不出界面」时的关游戏重启上限（2 轮）
    "rescue_confirm": RESCUE_CONFIRM,  # ★F403：失败后现场确认多久（认不出才重启）
    # ★F404：等更新不再按墙钟一刀切（800s 的大更新照样等到底），改成「看进度」：
    #   进度在推进 → 一直等；进度停滞 upd_stall 秒 → 判下载卡死，允许关游戏重启；
    #   总时长到 upd_hard_max 才放弃本轮。
    "upd_stall": UPD_STALL_SEC,    # 进度连续多少秒没推进算「下载卡死」（默认 180s）
    "upd_hard_max": UPD_HARD_MAX,  # 单次更新等待硬顶（默认 3600s），到顶才放弃本轮
}


# ---------------------------------------------------------------- 日志 / 配置
def log(msg, logf=None):
    line = "[%s] %s" % (time.strftime("%H:%M:%S"), msg)
    try:
        d = os.path.dirname(LOG_PATH)
        if d and not os.path.isdir(d):
            os.makedirs(d)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass
    if logf:
        try:
            logf("[定时] " + msg)
        except Exception:
            pass
    return line


def load_cfg():
    cfg = dict(DEFAULT_CFG)
    changed = False
    try:
        if os.path.exists(CFG_PATH):
            with open(CFG_PATH, encoding="utf-8") as f:
                cfg.update(json.loads(f.read() or "{}"))
        else:
            # 首次运行落一份默认配置，方便老板直接改文件（不能让面板「以为没配置」）
            save_cfg(cfg)
    except Exception as e:
        log("读配置失败，用默认值：%r" % (e,))
    # ★F395：手改配置文件也可能写进坏时刻（比如 "25:00"、""、"7点"）。读盘时统一定正
    # 一次：非法就回落默认值并立刻写回盘 —— 否则坏值一直挂着，定时器永远不响，界面上
    # 还看不出原因。合法但写法不统一（8:05）也归一成 08:05。
    try:
        hm = parse_hhmm(cfg.get("time"))
        if hm is None:
            bad = cfg.get("time")
            cfg["time"] = DEFAULT_CFG["time"]
            log("[定时] 配置里的时间「%s」不合法（只认 HH:MM，0:00~23:59），回落默认 %s"
                % (bad, cfg["time"]))
            changed = True
        elif fmt_hhmm(hm) != str(cfg.get("time")):
            cfg["time"] = fmt_hhmm(hm)
            changed = True
    except Exception:
        pass
    if changed:
        save_cfg(cfg)
    return cfg


def save_cfg(cfg):
    d = dict(DEFAULT_CFG)
    d.update(cfg or {})
    try:
        p = CFG_PATH + ".tmp"
        with open(p, "w", encoding="utf-8") as f:
            f.write(json.dumps(d, ensure_ascii=False, indent=2))
        try:
            os.replace(p, CFG_PATH)
        except Exception:
            os.remove(CFG_PATH) if os.path.exists(CFG_PATH) else None
            os.rename(p, CFG_PATH)
    except Exception as e:
        log("写配置失败：%r" % (e,))
        return False
    return True


# ------------------------------------------------- F398：F10 停止 / 可打断等待 / 当天台账
# ★F398（老板 2026-12-24）：「F10 停止对定时启动无效，加上去，F10 也能停止定时启动」。
#   病根：定时链跑在 UI 的 daemon 线程里调 prepare_game()，而 F10 在 UI 侧只绑了 Tk
#   <F10> 事件 —— 定时启动时游戏在前台，UI 没有焦点，Tk 收不到键；就算收到了，stop()
#   也只杀 self.proc（这时是 None），prepare_game 里没有任何一处看停止位，于是照样
#   点、照样等满 180s。修法：模块级停止 Event + 停止标志文件双通道，各轮循环里每拍
#   检查；UI 侧再补一个 GetAsyncKeyState 轮询线程（只读键态，不抢键鼠、不注入事件）。
_STOP_EV = threading.Event()
_RUN_T0 = 0.0            # 本轮定时链开始时刻（用于忽略上一轮残留的停止标志文件）


def begin_run(logf=None):
    """一轮定时链开始：清停止位、清残留停止标志，记下起始时刻。"""
    global _RUN_T0
    _STOP_EV.clear()
    _RUN_T0 = time.time()
    try:
        if os.path.exists(STOP_FLAG):
            os.remove(STOP_FLAG)
            log("已清掉上一轮残留的停止标志文件", logf)
    except Exception:
        pass
    return _RUN_T0


def request_stop(reason="F10"):
    """请求停止本轮定时链（UI 的 F10 轮询 / 停止按钮调用）。"""
    _STOP_EV.set()
    try:
        d = os.path.dirname(STOP_FLAG)
        if d and not os.path.isdir(d):
            os.makedirs(d)
        with open(STOP_FLAG, "w", encoding="utf-8") as f:
            f.write("%s %s pid=%s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), reason, os.getpid()))
    except Exception:
        pass
    log("收到停止请求（%s）：本轮定时链立即收手，不再点、不再等" % reason)
    return True


def clear_stop(logf=None):
    _STOP_EV.clear()
    try:
        if os.path.exists(STOP_FLAG):
            os.remove(STOP_FLAG)
    except Exception:
        pass
    log("停止位已清（下一轮可以正常运行）", logf)
    return True


def stop_requested():
    """是否已被叫停：内存 Event 优先，其次看停止标志文件（跨 reload / 跨进程兜底）。"""
    if _STOP_EV.is_set():
        return True
    try:
        if os.path.isfile(STOP_FLAG):
            mt = os.path.getmtime(STOP_FLAG)
            if not _RUN_T0 or mt >= (_RUN_T0 - 1.0):
                return True
    except Exception:
        pass
    return False


def _sleep(sec, step=2.0, logf=None):
    """可被 F10 打断的分段睡眠。返回 False = 期间被叫停。"""
    t0 = time.time()
    while True:
        if stop_requested():
            return False
        left = sec - (time.time() - t0)
        if left <= 0:
            return True
        time.sleep(max(0.05, min(step, left)))


# ------------------------------------------- F398：当天已成功进入游戏台账（救场判定用）
# ★F398（老板）：「当天进入游戏成功，重启判定就不生效，这是最后救场的」。
#   救场是最后手段（等 10 分钟 + 关游戏重启），只救「今天还没进去过」的情况；
#   今天已经成功进过一次游戏（定时成功 / 手动试运行成功），再失败就只报错不折腾。
def mark_entered(logf=None, note=""):
    try:
        d = {"date": time.strftime("%Y-%m-%d"),
             "at": time.strftime("%Y-%m-%d %H:%M:%S"),
             "note": note}
        d2 = os.path.dirname(ENTER_FLAG)
        if d2 and not os.path.isdir(d2):
            os.makedirs(d2)
        with open(ENTER_FLAG, "w", encoding="utf-8") as f:
            f.write(json.dumps(d, ensure_ascii=False, indent=2))
        log("当天台账：已记录「%s 进入游戏成功」（%s）" % (d["date"], d["at"]), logf)
        return True
    except Exception as e:
        log("写当天台账失败（不影响流程）：%r" % (e,), logf)
        return False


def entered_today():
    """今天是否已经成功进入过游戏（真进了 3D 世界才算）。"""
    try:
        with open(ENTER_FLAG, encoding="utf-8") as f:
            d = json.loads(f.read() or "{}")
        return str(d.get("date") or "") == time.strftime("%Y-%m-%d")
    except Exception:
        return False


def reset_entered(why="", logf=None):
    """★F438（2026-12-25 老板）：「改代码让『刷新定时/修改设置』时一并清掉它，
    这样调整时间，就能重复测试，不调整时间，就完好」。

    病根：F437 让「改设置/刷新定时」当天能再触发，但 F398 的「当天已成功进过游戏」
    台账是另一道独立闸门 —— 00:55 那次成功进了 3D 世界后，auto_enter_ok.json 记下
    今天的日期，之后 01:22 / 01:33 / 01:34 三次重测全被挡在
    「今天是已经成功进过游戏的，重启救场按口径不生效」这一句上，连启动器都没拉起来
    就直接结束。也就是说：改了时间能再触发，但触发后**救不了场**，重测等于白测。

    修法：只在「显式重测动作」（界面改了定时设置 / 点了「刷新定时」）里把这个台账
    作废，让今天的重启救场重新可用；设置不动就一次都不碰，白天点大按钮仍然不能
    连扫 —— 老板要的「不调整时间就完好」原封不动。

    实现选择：**改写文件把 date 置空**，不直接删文件 —— 文件留着能看出「这天被刷新
    过、什么时候刷的」，出问题时好查；entered_today() 只看 date 是否等于今天，置空
    即失效，不影响任何其它逻辑。
    """
    try:
        if not os.path.isfile(ENTER_FLAG):
            return True
        today = time.strftime("%Y-%m-%d")
        old = ""
        try:
            with open(ENTER_FLAG, encoding="utf-8") as f:
                old = str(json.loads(f.read() or "{}").get("date") or "")
        except Exception:
            pass
        if old != today:
            return True          # 盘上本来就不是今天的，没必要动
        d = {"date": "",
             "at": "",
             "cleared_at": time.strftime("%Y-%m-%d %H:%M:%S"),
             "note": "定时重测：已作废当天进入台账（%s）" % (why or "手动刷新")}
        d2 = os.path.dirname(ENTER_FLAG)
        if d2 and not os.path.isdir(d2):
            os.makedirs(d2)
        with open(ENTER_FLAG, "w", encoding="utf-8") as f:
            f.write(json.dumps(d, ensure_ascii=False, indent=2))
        log("当天进入台账已作废（%s）：今天的「重启救场」重新可用" % (why or "手动刷新"), logf)
        return True
    except Exception as e:
        log("作废当天进入台账失败（不影响定时触发，救场仍按原口径不生效）：%r" % (e,), logf)
        return False


# ---------------------------------------------------------------- 时间口径
def parse_hhmm(s):
    """★F395（2026-12-23 老板「定时有问题，可以任意输入数字，这不好，数值限定在
    24 小时内，格式错了就不行」）：只认「H:MM / HH:MM」（冒号必须有，分钟必须两位，
    允许全角冒号）。小时 0~23、分钟 0~59；纯数字（5 / 0430 / 999）、缺冒号、多冒号、
    超范围（24:00 / 25:00 / 12:60）一律返回 None。

    和 F390 老口径的区别：以前 4 / 0430 这种简写会被猜成 04:00 / 04:30，等于「随便
    敲几个数字都能存」，现在一律不猜；24:00 也不再折成 00:00（24 点不是合法时刻，
    折过去会和次日零点混在一起）。非法值不保存、不触发。
    """
    if s is None:
        return None
    t = str(s).strip().replace("：", ":")
    if not t or t.count(":") != 1:
        return None
    a, _, b = t.partition(":")
    if not a.isdigit() or not b.isdigit():
        return None
    if len(a) > 2 or len(b) != 2:
        return None
    h, m = int(a), int(b)
    if not (0 <= h <= 23 and 0 <= m <= 59):
        return None
    return h, m


def fmt_hhmm(hm):
    return "%02d:%02d" % hm


def fire_key(cfg):
    """★F437：一套定时设置的指纹（触发时间 + 会改变这轮行为的开关）。

    只干一件事：判断「盘上现在这份设置，今天是不是已经按它跑过了」。老板 2026-12-25
    的原话是「当天成功一次后就无法二次定时启动测试了，需要加个条件，在当天修改时间后
    能重新触发」，所以判据从「今天这一分钟跑过就拦」改成「今天已按**同一份设置**跑过
    才拦」：改了时间或改了开关，视同没跑过。
    """
    if not cfg:
        return ""
    hm = parse_hhmm(cfg.get("time"))
    head = fmt_hhmm(hm) if hm else str(cfg.get("time") or "")
    flags = []
    for k in ("on", "click_start", "click_any", "close_game", "close_launcher"):
        flags.append("%s=%d" % (k, 1 if cfg.get(k) else 0))
    return "%s|%s" % (head, ",".join(flags))


def fired_today_same_setup(cfg, now=None):
    """★F437：今天是否已经按「当前这份设置」跑过。

    True  = 今天跑过、设置没变 → 不再重复触发（防白天连点）；
    False = 没跑过 / 当天改过时间 / 当天改过开关 → 允许触发（当天可重测）。
    判定三要素：last_fire 日期是今天、其 HH:MM 等于当前设定时间、last_key 指纹一致。
    """
    if not cfg:
        return False
    last = str(cfg.get("last_fire") or "").strip()
    if not last:
        return False
    now = now or time.localtime()
    if not last.startswith(time.strftime("%Y-%m-%d", now)):
        return False
    hm = parse_hhmm(cfg.get("time"))
    if hm is None:
        return True
    try:
        last_hm = last.split(" ")[1][:5]
    except Exception:
        return True
    if last_hm != fmt_hhmm(hm):
        # 当天触发过，但触发时的时间不是现在这个 → 改过时间，允许当天再触发一次
        return False
    key = str(cfg.get("last_key") or "").strip()
    if not key:
        # F437 之前写的 last_fire 没有指纹：只能按「时间一致」认成已跑过
        return True
    return key == fire_key(cfg)


def due(cfg, now=None):
    """到点、且今天还没按当前这份设置触发过 → True。"""
    if not cfg or not cfg.get("on"):
        return False
    hm = parse_hhmm(cfg.get("time"))
    if hm is None:
        return False
    now = now or time.localtime()
    if (now.tm_hour, now.tm_min) != hm:
        return False
    if fired_today_same_setup(cfg, now):
        return False
    return True


def mark_fired(cfg, now=None):
    now = now or time.localtime()
    cfg["last_fire"] = time.strftime("%Y-%m-%d %H:%M", now)
    cfg["last_key"] = fire_key(cfg)      # ★F437：连指纹一起记
    save_cfg(cfg)
    return cfg["last_fire"]


def reset_fire(cfg, why=""):
    """★F437：刷掉「今天已跑过」的记录，让当天能再触发一次。

    调用时机：老板在界面上改了触发时间/开关（_auto_save 里自动调），或点了
    「刷新定时」按钮。只清 last_fire / last_key，其它设置一概不动；改完立刻落盘
    —— 界面与定时链各读各的盘，不落盘两边口径就会不一致。

    ★F438（2026-12-25 老板）：这里同时作废「当天已进入游戏」台账。F437 只解决了
    「能不能再触发」，但触发之后 F398 会用当天台账把重启救场拦掉，老板实测重测三次
    全部被挡（01:22/01:33/01:34）。两件事本来就是同一个动作「重新测一轮」，必须
    一起刷新；设置不动时本函数根本不会被调用，所以「不调整时间就完好」不受影响。
    """
    if not cfg:
        return False
    cfg["last_fire"] = ""
    cfg["last_key"] = ""
    ok = save_cfg(cfg)
    reset_entered(why, logf=None)
    log("[定时] 已刷新触发记录（%s），当天可再次触发；当天进入台账同步作废，救场可用"
        % (why or "手动刷新"))
    return ok


def next_fire_desc(cfg, now=None):
    """给 UI 显示「下次触发：今天/明天 HH:MM」。"""
    hm = parse_hhmm(cfg.get("time")) if cfg else None
    if hm is None:
        return "时间未设置（只认 HH:MM，0:00~23:59）"
    now = now or time.localtime()
    today = now.tm_hour * 60 + now.tm_min
    tgt = hm[0] * 60 + hm[1]
    done = fired_today_same_setup(cfg, now)
    if done and tgt == today:
        return "今天 %s 已跑过 · 改时间或点「刷新定时」可当天重测" % fmt_hhmm(hm)
    if tgt > today:
        return "下次触发：今天 %s" % fmt_hhmm(hm)
    if tgt == today and not done:
        return "下次触发：今天 %s（即将执行）" % fmt_hhmm(hm)
    return "下次触发：明天 %s" % fmt_hhmm(hm)


# ---------------------------------------------------------------- 进程 / 窗口
def _ps_iter():
    try:
        import psutil
        return psutil.process_iter(["pid", "name", "exe"])
    except Exception:
        return None


def game_running():
    it = _ps_iter()
    if it is not None:
        try:
            for p in it:
                try:
                    if (p.info.get("name") or "").lower() == GAME_EXE.lower():
                        return True
                except Exception:
                    continue
            return False
        except Exception:
            pass
    try:
        out = subprocess.check_output(["tasklist", "/FI", "IMAGENAME eq " + GAME_EXE],
                                      stderr=subprocess.DEVNULL)
        return GAME_EXE.lower().encode() in out.lower()
    except Exception:
        return False


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


def _iter_top_windows():
    """★F451（2026-12-25 老板：「本机也过不了，打开就卡在点击进入游戏界面」）：
    不用 EnumWindows 枚举顶层窗口，改用 GetTopWindow + GetWindow(GW_HWNDNEXT)
    沿 Z 序链表遍历。原因是实测复现出来的，不是猜：

      `助手界面.pyw` 的 F441 窗口尺寸量测段为了防「64 位句柄按 C int 传被截断」，
      执行了 `u.EnumWindows.argtypes = [type(cb), wt.LPARAM]`。而 `ctypes.windll.user32`
      是**进程级单例**：这套 argtypes 一设就全进程生效。本模块 find_game_hwnd 再用
      `WINFUNCTYPE(c_bool, c_void_p, c_void_p)` 造回调去调，类型对不上，直接抛

          ArgumentError: argument 1: TypeError:
          expected WinFunctionType instance instead of WinFunctionType

      而原代码 `except Exception: exact, loose = [], []` 把它静默吞成「没窗口」。
      现场完全吻合：游戏进程在、可见窗口也在（标题精确 AzurPromilia），日志却从 0s
      一路「等待游戏窗口…176s」，然后误判启动失败、杀进程重启。同一份代码在干净
      python 里跑毫无问题 —— 只有助手 EXE 进程里坏，因为只有那边先把 argtypes 设脏了。

    链表遍历是纯句柄 API，没有回调、不依赖任何 argtypes，从根上绕开这个坑。
    """
    u = ctypes.windll.user32
    GW_HWNDNEXT = 2
    # ★F451：显式声明 argtypes/restype —— F441 加这套本就是为了防 64 位下句柄按 C int
    #   传被截断（别的机器句柄值大时会静默认不到窗口）。这里只用全局唯一的 c_void_p
    #   （等价 HWND），与助手界面设的那套同型，谁覆盖谁都不冲突；真正会冲突的只有
    #   EnumWindows 的回调类型，而本模块已经不走那条路了。
    try:
        u.GetTopWindow.argtypes = [ctypes.c_void_p]
        u.GetTopWindow.restype = ctypes.c_void_p
        u.GetWindow.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        u.GetWindow.restype = ctypes.c_void_p
    except Exception:
        pass
    try:
        h = u.GetTopWindow(0)
    except Exception:
        return
    n = 0
    while h:
        n += 1
        if n > 8000:          # 防御：链表异常自环时别死循环
            break
        yield h
        try:
            h = u.GetWindow(h, GW_HWNDNEXT)
        except Exception:
            break


def _game_pids():
    """★F449：AzurPromilia.exe 的全部 PID（psutil 优先，退 tasklist）。"""
    pids = []
    it = _ps_iter()
    if it is not None:
        try:
            for p in it:
                try:
                    if (p.info.get("name") or "").lower() == GAME_EXE.lower():
                        _pid = int(p.info.get("pid") or 0)
                        if _pid:
                            pids.append(_pid)
                except Exception:
                    continue
        except Exception:
            pass
    if not pids:
        try:
            out = subprocess.check_output(["tasklist", "/FI", "IMAGENAME eq " + GAME_EXE],
                                          stderr=subprocess.DEVNULL)
            for line in out.decode("mbcs", "ignore").splitlines():
                cols = line.split()
                if len(cols) >= 2 and cols[0].lower() == GAME_EXE.lower():
                    try:
                        pids.append(int(cols[1]))
                    except Exception:
                        pass
        except Exception:
            pass
    return pids


def _win_probe(pids=None):
    """★F449：枚举顶层窗口明细。传 pids 时**不看可见性、不看标题**，只看归属进程；
    不传时只收可见窗口（用于打现场）。返回 dict 列表，字段见 append。
    """
    u = ctypes.windll.user32
    want = set(int(x) for x in (pids or []) if x)
    res = []

    # ★F451：改走 _iter_top_windows()（原因见该函数注释：助手界面 F441 段把
    #   user32.EnumWindows.argtypes 设成它自己的回调类型，本模块的回调一律被
    #   ArgumentError 拒掉，再被 except 静默吞成「没窗口」）。
    for h in _iter_top_windows():
        try:
            _pid = ctypes.c_ulong(0)
            u.GetWindowThreadProcessId(h, ctypes.byref(_pid))
            if want and _pid.value not in want:
                continue
            if not want and not u.IsWindowVisible(h):
                continue
            n = u.GetWindowTextLengthW(h)
            n = n if n > 0 else 0
            b = ctypes.create_unicode_buffer(n + 2)
            u.GetWindowTextW(h, b, n + 1)
            cls = ctypes.create_unicode_buffer(256)
            try:
                u.GetClassNameW(h, cls, 256)
            except Exception:
                pass
            r = _RECT()
            try:
                u.GetWindowRect(h, ctypes.byref(r))
                w, hh = r.right - r.left, r.bottom - r.top
            except Exception:
                w, hh = 0, 0
            res.append({"hwnd": int(h), "pid": int(_pid.value),
                        "title": b.value, "cls": cls.value,
                        "visible": bool(u.IsWindowVisible(h)),
                        "w": w, "h": hh})
        except Exception:
            continue
    return res


def _pick_game_hwnd():
    """★F449：按游戏进程反查主窗口（完全不看标题、不看可见性）。"""
    pids = _game_pids()
    if not pids:
        return None
    cands = [w for w in _win_probe(pids) if w["w"] >= 400 and w["h"] >= 300]
    if not cands:
        return None
    cands.sort(key=lambda w: (w["visible"], w["w"] * w["h"]), reverse=True)
    best = cands[0]
    try:
        log("F449 兜底命中：hwnd=%s pid=%s 标题=%r 类名=%s 尺寸=%dx%d 可见=%s"
            % (best["hwnd"], best["pid"], best["title"], best["cls"],
               best["w"], best["h"], best["visible"]))
    except Exception:
        pass
    return best["hwnd"]


def find_game_hwnd():
    """按标题找游戏主窗口（与 fly_sweep.find_hwnd 同口径，不 import fly_sweep 免得拉起互斥）。

    ★ F441：原来要求 `标题 == "AzurPromilia"` 严格相等。别的机器/别的版本标题常带后缀
      （「AzurPromilia 1.0.2.3」「AzurPromilia(1)」之类），严格相等就永远找不到窗口，
      表现为「游戏明明开着，却判没起来、又去拉启动器」。改成三级匹配：
      ① 完全相等 → ② 去空白后相等 → ③ 包含 AzurPromilia（不分大小写）。
      仍然要求窗口可见且有标题，且都是「标题里带游戏名」的窗口，不会误抓别家窗口。
    """
    u = ctypes.windll.user32
    target = GAME_TITLE.lower()
    exact, loose = [], []
    # ★F459（2026-12-26 老板「不对劲，还是不行，之前上传 github 版本的时候还可以的。
    #   现在卡在拉起游戏这里了」）：③ 档「标题包含 AzurPromilia」是 F441 为兼容
    #   「标题带版本后缀」加的，但它把**浏览器里打开的 GitHub 仓库页**也算了进来 ——
    #   仓库名就叫 AzurPromilia-AutoScript，Edge 标签标题是
    #   「cgmomokey/AzurPromilia-AutoScript: 蓝色星原：旅谣（Azur Promilia）自动扫图…」，
    #   实测命中 hwnd=788590 / 类名 Chrome_WidgetWin_1 / msedge.exe。后果：prepare_game
    #   判「游戏已在运行，沿用现有窗口」→ 抓的是网页画面（均值 229~247、小地图圆环命中
    #   23.6%）→ 匹配不到「开始旅程」→ 一路点下方空白，游戏本体根本没被拉起，
    #   界面一直停在「正在拉起游戏…」。这也解释了「上传 github 之前能跑」：那时
    #   浏览器窗口标题里还没有 AzurPromilia 这个词。
    #   改法：③ 档追加宿主进程校验，必须真的是 AzurPromilia.exe 名下的窗口；
    #   ①② 两档是标题精确相等，浏览器不可能命中，保持原样不动。
    try:
        _gpids = set(int(x) for x in _game_pids())
    except Exception:
        _gpids = set()

    # ★F451：改走 _iter_top_windows()（原因见该函数注释）。原来这里 EnumWindows
    #   被助手界面设脏的 argtypes 拒掉、异常又被 `except` 吞掉，表现就是「窗口明明
    #   在、却永远认不到」，正是本轮「打开就卡在点击进入游戏界面」的根因。
    for h in _iter_top_windows():
        try:
            if not u.IsWindowVisible(h):
                continue
            n = u.GetWindowTextLengthW(h)
            if not n or n <= 0:
                continue
            b = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(h, b, n + 1)
            t = b.value
            if t == GAME_TITLE:
                exact.append(int(h))
            elif t.strip().lower() == target:
                exact.append(int(h))
            elif target in t.lower():
                # ★F459：标题像不算数，宿主进程必须是 AzurPromilia.exe（见函数上方注释）
                try:
                    _wp = ctypes.c_ulong(0)
                    u.GetWindowThreadProcessId(int(h), ctypes.byref(_wp))
                    if _wp.value and int(_wp.value) in _gpids:
                        loose.append(int(h))
                    elif int(h) not in _F459_SKIP:
                        _F459_SKIP.add(int(h))
                        log("F459 跳过「标题像游戏、但不是游戏进程」的窗口：hwnd=%s pid=%s "
                            "标题=%r（当前游戏进程数=%d）"
                            % (int(h), _wp.value, t[:90], len(_gpids)))
                except Exception:
                    pass
        except Exception:
            continue
    if exact:
        return exact[0]
    if loose:
        return loose[0]
    # ★F449（2026-12-25 老板：「定时启动能开游戏但点不进游戏，直接改公开版我复制过去测」）：
    #   隔壁机 17:29:21 定时链还停在「等待游戏窗口…176s」，7 秒后同一台机器手动扫荡
    #   就锁到了 AzurPromilia(hwnd=788966, 1600x900)。标题三级匹配、可见性、权限都排过，
    #   剩下的可能是「这窗口按标题看不见」—— 于是补一条**不看标题、不看可见性**的兜底：
    #   按 AzurPromilia.exe 的 PID 反查它名下所有顶层窗口，面积最大的那个当主窗口。
    #   命中就写日志（hwnd/标题/类名/尺寸/可见性），下回日志能直接看出卡在哪一档。
    return _pick_game_hwnd()


def _foreground(hwnd, tries=None, logf=None):
    """把游戏窗口拉到前台（SendInput 是屏幕坐标，必须在最前且没被遮挡）。

    ★F397（2026-12-24 老板实测 04:00：「因为判断游戏在更新，就不点了，不继续尝试，
      直接放弃了」）：原实现只 SetForegroundWindow 一次，失败就直接返回 False。而
      Windows 的前台锁（前台进程不是本进程、凌晨锁屏/屏保、别的程序刚抢过焦点）会让
      SetForegroundWindow 被静默拒绝 —— 调用方于是每一拍都落到「匹配到按钮但窗口不在
      前台，跳过点击」：实测 04:02~04:04 连跳 20 多次，150s 耗尽判失败，表现就像
      「它判断进不去就不试了」。
      这里按绕前台锁的标准姿势加固：AttachThreadInput 连到当前前台线程再
      SetForegroundWindow，配 BringWindowToTop + TOPMOST/NOTOPMOST 抖动（只改 z 序、
      带 SWP_NOACTIVATE）、ShowWindow 还原。
      **只前置窗口，不发任何键盘/鼠标事件（红线不变）。**

    ★F398（2026-12-24 老板「窗口还原，最多 3 轮…… 次数多点」）：轮数由 3 提到
      FG_TRIES(6)，且最后一轮补一手「最小化→还原」（Windows 对还原动作会给前台化机会，
      同样不发任何键鼠事件），措辞落日志，方便下回看真因。
    """
    if not tries:
        try:
            tries = int((load_cfg() or {}).get("fg_tries") or FG_TRIES)
        except Exception:
            tries = FG_TRIES
    u = ctypes.windll.user32
    k = ctypes.windll.kernel32
    HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
    SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0010
    _flags = SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
    try:
        for _i in range(max(1, tries)):
            if u.IsIconic(hwnd):
                u.ShowWindow(hwnd, 9)          # SW_RESTORE
                time.sleep(0.4)
            u.ShowWindow(hwnd, 5)              # SW_SHOW
            if u.GetForegroundWindow() == hwnd:
                return True
            fg = u.GetForegroundWindow()
            t_fg = u.GetWindowThreadProcessId(fg, None) if fg else 0
            t_self = k.GetCurrentThreadId()
            attached = False
            try:
                if fg and t_fg and t_fg != t_self:
                    u.AttachThreadInput(t_self, t_fg, True)
                    attached = True
                u.BringWindowToTop(hwnd)
                u.SetForegroundWindow(hwnd)
            finally:
                if attached:
                    u.AttachThreadInput(t_self, t_fg, False)
            if u.GetForegroundWindow() == hwnd:
                return True
            u.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, _flags)
            u.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, _flags)
            u.SetForegroundWindow(hwnd)
            time.sleep(0.45)
            if u.GetForegroundWindow() == hwnd:
                return True
            # ★F398：最后一轮补「最小化 → 还原」（只动窗口状态，不发键鼠）
            if _i >= max(1, tries) - 1:
                u.ShowWindow(hwnd, 6)          # SW_MINIMIZE
                time.sleep(0.35)
                u.ShowWindow(hwnd, 9)          # SW_RESTORE
                u.SetForegroundWindow(hwnd)
                time.sleep(0.4)
                if u.GetForegroundWindow() == hwnd:
                    log("窗口前置第 %d/%d 轮：最小化→还原后拿到了前台" % (_i + 1, tries), logf)
                    return True
        log("窗口前置 %d 轮全部失败（前台锁/锁屏/别家窗口占焦点），本轮不点" % tries, logf)
        return u.GetForegroundWindow() == hwnd
    except Exception:
        return False


def _launcher_from_text(s):
    """从注册表值/命令行这种"可能带参数、可能带引号"的字符串里抠出启动器 exe。"""
    s = (s or "").strip()
    if not s:
        return ""
    # ★ F441-b（2026-12-25 实测踩坑）：不能「没引号就按第一个空格切」—— 真实安装路径
    #   就是 B:\AzurPromilia bilibili\1.0.2.3\launcher.exe，路径本身带空格，按空格切会
    #   得到 B:\AzurPromilia（不存在）→ 判定失败 → 明明配置里有路径也报「找不到启动器」。
    #   现在：有引号按引号切；没引号先试整串，再把每个空格位置当作「后面是参数」切一次，
    #   谁先命中真实文件就算谁。
    cands = []
    if s.startswith('"'):
        cands.append(s[1:].split('"', 1)[0])
    else:
        cands.append(s)
        for i, ch in enumerate(s):
            if ch == " " and i > 0:
                cands.append(s[:i])
    names_low = tuple(n.lower() for n in LAUNCHER_NAMES)
    for raw in cands:
        p = os.path.expandvars((raw or "").strip())
        if not p:
            continue
        if os.path.isfile(p):
            base = os.path.basename(p).lower()
            if base in names_low:
                return p
            if base == GAME_EXE.lower():
                # 指到游戏本体也能用：同一目录下找启动器
                hit = _launcher_near(p)
                if hit:
                    return hit
                continue
            # 只认「名字以 launcher.exe 结尾」或「名字里带 azurpromilia」的，别把 uninstall
            # / 更新器之类误当启动器拉起来（真拉错了会白等 180s 等窗口）。
            if base.endswith("launcher.exe") or "azurpromilia" in base:
                return p
            continue
        if os.path.isdir(p):
            for n in LAUNCHER_NAMES:
                f = os.path.join(p, n)
                if os.path.isfile(f):
                    return f
    return ""


def _launcher_near(exe_path):
    """从某个 exe（游戏本体/启动器）所在目录向上 4 层找 launcher.exe。

    绝大多数安装布局是「启动器和游戏本体同目录或父子目录」，这一招不用扫盘就能命中。
    """
    try:
        d = os.path.dirname(os.path.abspath(exe_path))
    except Exception:
        return ""
    for _ in range(5):
        for n in LAUNCHER_NAMES:
            f = os.path.join(d, n)
            if os.path.isfile(f):
                return f
        nd = os.path.dirname(d)
        if not nd or nd == d:
            break
        d = nd
    return ""


def _proc_exe(names, logf=None):
    """按映像名找正在运行的进程，返回它的 exe 全路径（拿不到返回空）。"""
    low = tuple(n.lower() for n in names)
    it = _ps_iter()
    if it is not None:
        try:
            for p in it:
                try:
                    if (p.info.get("name") or "").lower() in low:
                        ex = p.info.get("exe") or ""
                        if ex and os.path.isfile(ex):
                            return ex
                except Exception:
                    continue
        except Exception:
            pass
    return ""


def _launcher_from_registry(logf=None):
    """从卸载表里找 AzurPromilia 的安装目录（通用：别的机器装到哪就认到哪）。"""
    try:
        import winreg
    except Exception:
        return ""
    roots = ((winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
             (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Uninstall"),
             (winreg.HKEY_LOCAL_MACHINE,
              r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"))
    for hive, path in roots:
        try:
            k = winreg.OpenKey(hive, path)
        except Exception:
            continue
        try:
            n = winreg.QueryInfoKey(k)[0]
        except Exception:
            n = 0
        for i in range(min(n, 512)):
            try:
                sub = winreg.EnumKey(k, i)
            except OSError:
                break
            except Exception:
                continue
            try:
                sk = winreg.OpenKey(k, sub)
            except Exception:
                continue
            try:
                try:
                    dn = str(winreg.QueryValueEx(sk, "DisplayName")[0] or "")
                except Exception:
                    dn = ""
                low = dn.lower()
                if not ("azurpromilia" in low or "蓝色星原" in dn or "蓝源" in dn):
                    continue
                for vn in ("InstallLocation", "DisplayIcon", "UninstallString"):
                    try:
                        v = str(winreg.QueryValueEx(sk, vn)[0] or "")
                    except Exception:
                        continue
                    p = _launcher_from_text(v)
                    if p:
                        log("启动器搜索：注册表命中 %s → %s" % (dn or vn, p), logf)
                        return p
            except Exception:
                continue
            finally:
                try:
                    winreg.CloseKey(sk)
                except Exception:
                    pass
        try:
            winreg.CloseKey(k)
        except Exception:
            pass
    return ""


def _drives():
    """本机所有存在的盘符根（不用 GetLogicalDrives 假设，直接试路径）。

    ★ F441-b：原来写 "CDEFGHIJ..."，漏了 A/B —— 游戏正好装在 B:\AzurPromilia bilibili，
    扫盘永远扫不到。改成完整 A-Z。
    """
    out = []
    for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        root = c + ":\\"
        try:
            if os.path.isdir(root):
                out.append(root)
        except Exception:
            continue
    return out


def _skip_dir(name):
    low = name.lower()
    return low in ("$recycle.bin", "system volume information", "windows",
                   "node_modules", ".git", "temp", "tmp", "cache",
                   "windowsapps", "recovery") or low.startswith("$")


def _launcher_under(d, names_low, depth=1):
    """在目录 d（含底下 depth 层子目录）里找启动器 exe，找不到返回 ""。"""
    try:
        for e in os.scandir(d):
            try:
                if e.is_file() and e.name.lower() in names_low:
                    return e.path
            except Exception:
                continue
    except Exception:
        return ""
    if depth <= 0:
        return ""
    try:
        for e in os.scandir(d):
            try:
                if not e.is_dir() or _skip_dir(e.name):
                    continue
            except Exception:
                continue
            hit = _launcher_under(e.path, names_low, depth - 1)
            if hit:
                return hit
    except Exception:
        pass
    return ""


def _search_disk(logf=None, budget=None):
    """最后兜底：浅层扫盘找启动器 launcher.exe。

    只在前面几步全落空时才跑（首次运行/换机器）。软超时 + 深度上限 + 跳过系统目录，
    找不到就算了 —— 绝不因为扫盘把定时任务卡死。

    ★ F441-b：分两轮，避免把预算全耗在 C 盘。
      第一轮（秒级）：每个盘只看根下 1~2 层「目录名像游戏目录」的，命中即返回；
                     绝大多数安装布局（X:\\AzurPromilia bilibili\\1.0.2.3\\launcher.exe）
                     都在这一轮就命中。
      第二轮（兜底）：原 BFS 全盘浅扫（深度上限内），目录名随便叫也能找到。
    """
    budget = LAUNCHER_SEARCH_BUDGET if budget is None else float(budget)
    t0 = time.time()
    names_low = tuple(n.lower() for n in LAUNCHER_NAMES)
    drives = _drives()

    # ---- 第一轮：盘根 1~2 层，按目录名提示筛 ----
    for root in drives:
        if time.time() - t0 > budget * 0.5:
            break
        try:
            l1 = [e.path for e in os.scandir(root)
                  if e.is_dir() and not _skip_dir(e.name)]
        except Exception:
            continue
        for d1 in l1:
            if any(h in d1.lower() for h in LAUNCHER_DIR_HINTS):
                hit = _launcher_under(d1, names_low, depth=2)
                if hit:
                    log("启动器搜索：磁盘命中 → %s" % hit, logf)
                    return hit
        for d1 in l1:
            if time.time() - t0 > budget * 0.5:
                break
            try:
                l2 = [e.path for e in os.scandir(d1)
                      if e.is_dir() and not _skip_dir(e.name)]
            except Exception:
                continue
            for d2 in l2:
                if any(h in d2.lower() for h in LAUNCHER_DIR_HINTS):
                    hit = _launcher_under(d2, names_low, depth=2)
                    if hit:
                        log("启动器搜索：磁盘命中 → %s" % hit, logf)
                        return hit

    # ---- 第二轮：BFS 兜底（预算剩余）----
    hits = []
    for root in drives:
        if time.time() - t0 > budget:
            break
        queue = [(root, 0)]
        while queue:
            if time.time() - t0 > budget:
                break
            d, depth = queue.pop(0)
            try:
                entries = list(os.scandir(d))
            except Exception:
                continue
            # 同层先看有没有 launcher.exe 且目录名像游戏目录
            try:
                for e in entries:
                    if not e.is_file():
                        continue
                    if e.name.lower() in names_low:
                        p = e.path
                        lowdir = (os.path.dirname(p) or "").lower()
                        if any(h in lowdir for h in LAUNCHER_DIR_HINTS):
                            hits.append(p)
                            log("启动器搜索：磁盘命中 → %s" % p, logf)
                            return p
            except Exception:
                pass
            if depth >= LAUNCHER_SEARCH_DEPTH:
                continue
            try:
                for e in entries:
                    try:
                        if e.is_dir() and not _skip_dir(e.name):
                            queue.append((e.path, depth + 1))
                    except Exception:
                        continue
            except Exception:
                continue
    if hits:
        return hits[0]
    return ""


def _load_launcher_cache():
    try:
        with open(LAUNCHER_CACHE, encoding="utf-8") as f:
            js = json.loads(f.read() or "{}")
        p = (js.get("path") or "").strip()
        ts = float(js.get("ts") or 0)
        if p and os.path.isfile(p) and (time.time() - ts) < LAUNCHER_CACHE_TTL:
            return p
    except Exception:
        pass
    return ""


def _save_launcher_cache(p, by=""):
    try:
        d = os.path.dirname(LAUNCHER_CACHE)
        if d and not os.path.isdir(d):
            os.makedirs(d)
        with open(LAUNCHER_CACHE, "w", encoding="utf-8") as f:
            f.write(json.dumps({"path": p, "ts": time.time(), "by": by,
                                "saved_at": time.strftime("%Y-%m-%d %H:%M:%S")},
                               ensure_ascii=False))
    except Exception:
        pass


def launcher_path(logf=None, refresh=False):
    """启动器路径 —— 通用搜索版（F441）。

    老板口径：「不管谁电脑，第一次都搜索寻找客户端」。查找顺序（快 → 慢，命中即返回）：
      ① UI 配置里的 launcher（用户手填的永远最优先）
      ② 上次搜索结果缓存 temp/launcher_path.json（7 天有效，文件不在了自动重搜）
      ③ 环境变量 AZURPROMILIA_LAUNCHER / AA_LAUNCHER
      ④ AzurAssistant settings.json（多个安装位置候选）的
         GameExecutablePath / GamePath / LauncherPath
      ⑤ 正在跑的 launcher.exe / AzurPromilia.exe 进程反查 exe，再向上找同目录启动器
      ⑥ 注册表卸载表的 InstallLocation / DisplayIcon / UninstallString
      ⑦ 浅层扫盘（预算 12s，目录名含 azurpromilia 的 launcher.exe）
    全落空返回 ""，由调用方报「找不到启动器」并落日志（这次会带上已试过的位置）。
    """
    tried = []
    cfg = {}
    try:
        cfg = load_cfg() or {}
    except Exception:
        cfg = {}
    p = (cfg.get("launcher") or "").strip()
    if p and os.path.isfile(p):
        return p
    if p:
        tried.append("配置里的 launcher 不存在(%s)" % p)

    if not refresh:
        p = _load_launcher_cache()
        if p:
            return p

    for key in ("AZURPROMILIA_LAUNCHER", "AA_LAUNCHER", "AZUR_PROMILIA_LAUNCHER"):
        v = (os.environ.get(key) or "").strip()
        if v:
            hit = _launcher_from_text(v) or (v if os.path.isfile(v) else "")
            if hit:
                _save_launcher_cache(hit, "env:" + key)
                log("启动器搜索：环境变量 %s 命中 → %s" % (key, hit), logf)
                return hit
        tried.append("环境变量 %s 未设" % key)

    cand_dirs = [AZ_ASSIST_SETTINGS] + \
        [os.path.join(d, "settings.json") for d in AZ_ASSIST_DIRS if d]
    for sp in cand_dirs:
        if not sp or not os.path.isfile(sp):
            continue
        try:
            with open(sp, encoding="utf-8-sig") as f:
                js = json.loads(f.read() or "{}")
        except Exception:
            continue
        for k in ("GameExecutablePath", "GamePath", "LauncherPath", "LauncherExecutablePath"):
            v = (js.get(k) or "").strip()
            if not v:
                continue
            hit = _launcher_from_text(v)
            if hit:
                _save_launcher_cache(hit, "assist:" + sp)
                log("启动器搜索：AzurAssistant 配置 %s.%s 命中 → %s" % (sp, k, hit), logf)
                return hit
        tried.append("AzurAssistant 配置无有效路径(%s)" % sp)

    for imgnames, label in ((LAUNCHER_NAMES, "launcher 进程"), (("AzurPromilia.exe",), "游戏进程")):
        ex = _proc_exe(imgnames, logf)
        if ex:
            hit = ex if label == "launcher 进程" else _launcher_near(ex)
            if hit and os.path.isfile(hit):
                _save_launcher_cache(hit, "proc:" + label)
                log("启动器搜索：%s 反查命中 → %s" % (label, hit), logf)
                return hit
    tried.append("launcher/AzurPromilia 进程都没在跑")

    hit = _launcher_from_registry(logf)
    if hit:
        _save_launcher_cache(hit, "registry")
        return hit
    tried.append("注册表卸载表无 AzurPromilia 记录")

    hit = _search_disk(logf)
    if hit:
        _save_launcher_cache(hit, "disk")
        return hit
    tried.append("扫盘 %.0fs 内未找到 launcher.exe" % LAUNCHER_SEARCH_BUDGET)

    log("启动器搜索全部落空：%s" % "；".join(tried), logf)
    return ""


def launcher_running():
    """启动器（launcher.exe）是否在跑 —— 决定要不要抢在它前面带调试端口启动。"""
    it = _ps_iter()
    if it is not None:
        try:
            for p in it:
                try:
                    if (p.info.get("name") or "").lower() in LAUNCHER_IMGS:
                        return True
                except Exception:
                    continue
        except Exception:
            pass
    try:
        out = subprocess.check_output(["tasklist", "/FI", "IMAGENAME eq launcher.exe"],
                                      stderr=subprocess.DEVNULL)
        return b"launcher.exe" in out.lower()
    except Exception:
        return False


def launch_game(logf=None, port=None):
    """拉起官方启动器；带 --remote-debugging-port，后面靠 CDP 点「启动游戏」。

    F441：路径改成通用搜索（launcher_path(logf)），并把「怎么搜的、试过哪些位置」写进日志 ——
    换机器第一次跑就能从 temp/auto_sweep.log 直接看到搜到了什么。
    """
    exe = launcher_path(logf)
    if not exe:
        return False, ("找不到启动器路径（已搜：UI 配置 / 缓存 / 环境变量 / AzurAssistant 配置 / "
                       "运行中进程 / 注册表 / 扫盘）—— 可在界面定时面板手填启动器路径")
    if not port:
        port = int(load_cfg().get("debug_port") or DEBUG_PORT)
    args = [exe, "--remote-debugging-port=%d" % port]
    try:
        DETACHED = 0x00000008
        subprocess.Popen(args, cwd=os.path.dirname(exe),
                         creationflags=DETACHED, close_fds=True)
        log("已拉起启动器：%s --remote-debugging-port=%d" % (exe, port), logf)
        return True, exe
    except Exception as e:
        log("拉起启动器失败：%r" % (e,), logf)
        return False, "拉起启动器失败：%s" % e


def wait_game_window(timeout=BOOT_WAIT, logf=None):
    t0 = time.time()
    last = 0
    while time.time() - t0 < timeout:
        # ★F449：等窗口期间认 F10（原来这里不看急停，按了 F10 还要干等满 180s）
        try:
            if stop_requested():
                log("等游戏窗口中被 F10 叫停（已等 %.0fs）" % (time.time() - t0), logf)
                return None
        except Exception:
            pass
        h = find_game_hwnd()
        if h:
            log("游戏窗口已就绪（%.0fs，hwnd=%s）" % (time.time() - t0, h), logf)
            return h
        if time.time() - last > 15:
            last = time.time()
            el = int(time.time() - t0)
            log("等待游戏窗口…%ds" % el, logf)
            # ★F449：每 15s 一并打现场（进程数 / 可见窗口 / 游戏进程名下窗口），
            #   下一回出事直接看日志定位，不用再猜「是没窗口还是没认出来」。
            try:
                pids = _game_pids()
                vis = _win_probe()
                log("  └ 游戏进程 %d 个（pid=%s）；当前可见顶层窗口 %d 个：%s"
                    % (len(pids), ",".join(str(x) for x in pids) or "-", len(vis),
                       " | ".join("%r %dx%d" % (w["title"] or w["cls"], w["w"], w["h"])
                                  for w in vis[:8]) or "-"), logf)
                if pids:
                    mine = _win_probe(pids)
                    log("  └ 游戏进程名下窗口 %d 个：%s"
                        % (len(mine),
                           " | ".join("%r 类名=%s %dx%d 可见=%s"
                                      % (w["title"], w["cls"], w["w"], w["h"], w["visible"])
                                      for w in mine[:8]) or "-"), logf)
            except Exception as e:
                log("  └ 现场取证失败：%r" % (e,), logf)
        time.sleep(2.0)
    return None


def watch_game_window(sec=None, logf=None, every=5.0):
    """★F450：守望窗口 —— 进程还在就一直等，不把「还没出窗口」当失败。

    和 wait_game_window() 的差别只有两点，其余（认 F10、认不到窗口就打点）一致：
      · 判定收手的时机从「等满 timeout」换成「游戏进程消失」——进程在就说明还有戏，
        隔壁机落后版本的客户端点启动后会先走更新/校验，主窗口几分钟才出；
      · 每 30s 打一行现场（进程数 / pid），出事能直接从日志看出是「没窗口」还是「进程没了」。

    返回 hwnd；返回 None 只表示「进程已退出 / F10 / 守满 sec」，**不代表窗口不存在**，
    调用方拿到 None 后仍按原口径判失败即可。
    """
    if sec is None:
        sec = WATCH_MAX
    t0 = time.time()
    last = 0.0
    while time.time() - t0 < sec:
        try:
            if stop_requested():
                log("守望窗口被 F10 叫停（已守 %.0fs）" % (time.time() - t0), logf)
                return None
        except Exception:
            pass
        h = find_game_hwnd()
        if h:
            log("守望期间游戏窗口已就绪（%.0fs，hwnd=%s）" % (time.time() - t0, h), logf)
            return h
        if not game_running():
            log("守望中 %s 进程已退出（守了 %.0fs）→ 停止守望"
                % (GAME_EXE, time.time() - t0), logf)
            return None
        if time.time() - last > 30:
            last = time.time()
            try:
                pids = _game_pids()
                vis = _win_probe()
                log("守望窗口中…%ds（%s 进程 %d 个 pid=%s；可见顶层窗口 %d 个）"
                    % (int(time.time() - t0), GAME_EXE, len(pids),
                       ",".join(str(x) for x in pids) or "-", len(vis)), logf)
            except Exception:
                log("守望窗口中…%ds" % int(time.time() - t0), logf)
        time.sleep(every)
    log("守望满 %.0f 分钟窗口仍未出现（进程还在）→ 交回上层的失败判据"
        % (sec / 60.0), logf)
    return None


# ---------------------------------------------------------------- CDP 点「启动游戏」
# 为什么不用截图：启动器窗口 1280x772 会随分辨率/缩放变，模板还要自己切；而按钮在
# DOM 里是带固定 class 的节点，CDP 直接读它的 getBoundingClientRect 再派发鼠标事件，
# 坐标天然准确，且 Input.dispatchMouseEvent 走渲染进程事件链、不移动物理光标。
class _WS(object):
    """极简 WebSocket 客户端（只满足 CDP：文本帧 + 小报文，够用且不引三方库）。"""

    def __init__(self, url, timeout=15):
        import socket
        import base64
        import os as _os
        assert url.startswith("ws://")
        rest = url[5:]
        hostport, _, path = rest.partition("/")
        host, _, port = hostport.partition(":")
        self.sock = socket.create_connection((host, int(port or 80)), timeout=timeout)
        key = base64.b64encode(_os.urandom(16)).decode()
        req = ("GET /%s HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\n"
               "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\n"
               "Sec-WebSocket-Version: 13\r\n\r\n" % (path, hostport, key))
        self.sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise IOError("WS 握手失败")
            buf += chunk
        if b"101" not in buf.split(b"\r\n")[0]:
            raise IOError("WS 握手非 101")

    def send_text(self, text):
        import os as _os
        import struct
        payload = text.encode("utf-8")
        head = bytearray([0x81])
        n = len(payload)
        if n < 126:
            head.append(0x80 | n)
        elif n < 65536:
            head.append(0x80 | 126)
            head += struct.pack(">H", n)
        else:
            head.append(0x80 | 127)
            head += struct.pack(">Q", n)
        mask = _os.urandom(4)
        head += mask
        self.sock.sendall(bytes(head) + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def recv_text(self):
        import struct

        def readn(k):
            b = b""
            while len(b) < k:
                c = self.sock.recv(k - len(b))
                if not c:
                    raise IOError("WS 已断开")
                b += c
            return b

        b1, b2 = readn(2)
        op = b1 & 0x0F
        masked = b2 & 0x80
        ln = b2 & 0x7F
        if ln == 126:
            ln = struct.unpack(">H", readn(2))[0]
        elif ln == 127:
            ln = struct.unpack(">Q", readn(8))[0]
        mk = readn(4) if masked else None
        payload = readn(ln) if ln else b""
        if mk:
            payload = bytes(b ^ mk[i % 4] for i, b in enumerate(payload))
        if op == 0x9:          # ping -> 继续读
            return self.recv_text()
        return payload.decode("utf-8", "ignore")

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


def _cdp_pages(port):
    """读 /json/list，返回 page 类 target（连不上返回 None）。"""
    import http.client
    try:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=2.5)
        c.request("GET", "/json/list")
        r = c.getresponse()
        body = r.read().decode("utf-8", "ignore")
        c.close()
        return [t for t in json.loads(body or "[]") if t.get("type") == "page"]
    except Exception:
        return None


def _cdp_eval(ws, expr, mid=1, timeout=15.0):
    ws.send_text(json.dumps({"id": mid, "method": "Runtime.evaluate",
                             "params": {"expression": expr, "returnByValue": True,
                                        "awaitPromise": True}}))
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            obj = json.loads(ws.recv_text())
        except Exception:
            return None
        if obj.get("id") == mid:
            return obj.get("result", {}).get("result", {}).get("value")
    return None


# 找「启动游戏」按钮：优先固定 class，兜底按文字找面积最小的可见节点。
# 只认文字含「启动游戏」的节点，杜绝误点（项目红线：不盲点）。
_JS_FIND_LAUNCH_BTN = r"""
(() => {
  const ok = (t) => t && /启动游戏/.test(t);
  const pick = (el) => {
    const r = el.getBoundingClientRect();
    if (r.width < 20 || r.height < 10) return null;
    return {x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2),
            w: Math.round(r.width), h: Math.round(r.height),
            text: (el.textContent || '').trim().slice(0, 12)};
  };
  for (const s of ['div[class*="LaunchGameBtn_launchGameBtn_container_full"]',
                   'div[class*="LaunchGameBtn_launchGameBtn_container"]']) {
    for (const el of document.querySelectorAll(s)) {
      const r = pick(el);
      if (r && ok(r.text)) return r;
    }
  }
  let best = null;
  for (const el of document.querySelectorAll('button,div,span,a')) {
    const t = (el.textContent || '').trim();
    if (!ok(t) || t.length > 12) continue;
    const r = pick(el);
    if (!r) continue;
    if (!best || r.w * r.h < best.w * best.h) best = r;
  }
  return best;
})()
"""


def click_launcher_start(logf=None, port=None):
    """在启动器页面点「启动游戏」。返回 (ok, msg)。

    CDP 不可用（比如启动器是老板手动开的、没带调试端口）时如实返回失败，
    由 prepare_game 决定要不要重启启动器，绝不偷偷用鼠标乱点。
    """
    cfg = load_cfg()
    port = int(port or cfg.get("debug_port") or DEBUG_PORT)
    t0 = time.time()
    pages = None
    while time.time() - t0 < CDP_WAIT:
        pages = _cdp_pages(port)
        if pages:
            break
        time.sleep(1.5)
    if not pages:
        log("CDP 连不上 127.0.0.1:%d（启动器没带调试端口）" % port, logf)
        return False, "CDP 连不上 127.0.0.1:%d（启动器没带调试端口）" % port

    url = pages[0].get("webSocketDebuggerUrl")
    log("启动器页面已就绪：%s" % (pages[0].get("title") or pages[0].get("url") or "")[:60], logf)
    ws = None
    try:
        ws = _WS(url)
        pos = None
        t1 = time.time()
        while time.time() - t1 < 30.0:       # 首屏可能还在渲染，给 30s
            pos = _cdp_eval(ws, _JS_FIND_LAUNCH_BTN, 1, timeout=8.0)
            if pos:
                break
            time.sleep(1.5)
        if not pos:
            log("启动器页面里没找到「启动游戏」按钮（可能页面未加载完）", logf)
            return False, "启动器页面里没找到「启动游戏」按钮"

        x, y = int(pos["x"]), int(pos["y"])
        log("定位「启动游戏」按钮 %r 中心=(%d,%d) 尺寸=%dx%d"
            % (pos.get("text"), x, y, pos.get("w", 0), pos.get("h", 0)), logf)
        for i, ev in enumerate([
            {"type": "mouseMoved", "x": x, "y": y, "button": "none", "buttons": 0},
            {"type": "mousePressed", "x": x, "y": y, "button": "left", "buttons": 1,
             "clickCount": 1},
            {"type": "mouseReleased", "x": x, "y": y, "button": "left", "buttons": 0,
             "clickCount": 1},
        ]):
            ws.send_text(json.dumps({"id": 100 + i, "method": "Input.dispatchMouseEvent",
                                     "params": ev}))
            t2 = time.time()
            while time.time() - t2 < 6.0:
                try:
                    if json.loads(ws.recv_text()).get("id") == 100 + i:
                        break
                except Exception:
                    break
            time.sleep(0.12)
        log("已派发点击「启动游戏」", logf)
    except Exception as e:
        log("CDP 点击异常：%r" % (e,), logf)
        return False, "CDP 点击异常：%s" % e
    finally:
        if ws is not None:
            ws.close()

    t3 = time.time()
    while time.time() - t3 < LAUNCH_CLICK_WAIT:
        if game_running():
            log("游戏进程已起来（%.0fs）" % (time.time() - t3), logf)
            return True, "已点「启动游戏」，游戏进程已起"
        time.sleep(2.0)
    return False, "点了「启动游戏」但 %.0fs 内没等到游戏进程" % LAUNCH_CLICK_WAIT


def close_launcher_proc(logf=None, wait=6.0):
    """关启动器进程：先温和 WM_CLOSE，不成再 taskkill /F（关不掉不算失败）。

    名字带 _proc 是为了不与 close_game(close_launcher=...) 的参数同名。
    """
    if not launcher_running():
        return True, "启动器本来就没开"
    u = ctypes.windll.user32
    wins = []

    # ★F451：同上，改走 _iter_top_windows()，别再用会被 argtypes 拒掉的 EnumWindows。
    for h in _iter_top_windows():
        try:
            if not u.IsWindowVisible(h):
                continue
            n = u.GetWindowTextLengthW(h)
            if not n or n <= 0:
                continue
            b = ctypes.create_unicode_buffer(n + 1)
            u.GetWindowTextW(h, b, n + 1)
            if "蓝色星原" in b.value:
                wins.append(int(h))
        except Exception:
            continue

    try:
        for h in wins:
            u.PostMessageW(h, 0x0010, 0, 0)      # WM_CLOSE
    except Exception:
        pass
    t0 = time.time()
    while time.time() - t0 < wait:
        if not launcher_running():
            log("启动器已关闭（温和 WM_CLOSE）", logf)
            return True, "启动器已关闭"
        time.sleep(1.0)
    try:
        subprocess.call(["taskkill", "/F", "/IM", "launcher.exe"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        log("启动器已用 taskkill 关闭", logf)
        return True, "启动器已关闭（taskkill）"
    except Exception as e:
        log("关启动器失败（不算失败）：%r" % (e,), logf)
        return False, "关启动器失败（不算失败）：%s" % e


# ---------------------------------------------------------------- 模板匹配 / 点击
def _rd(p):
    import cv2
    import numpy as np
    return cv2.imdecode(np.fromfile(p, dtype=np.uint8), cv2.IMREAD_COLOR)


def _grab_client():
    """抓游戏客户区：返回 (bgr, (cw,ch), (sx,sy)) ；失败返回 (None,None,None)。

    wgrab 是 FlySweep 的统一取帧通道（跨进程命名互斥 / 帧总线），UI 进程复用它
    不会和扫图主链抢 PrintWindow。
    """
    if HERE not in sys.path:
        sys.path.insert(0, HERE)
    import wgrab
    h = find_game_hwnd()
    if not h:
        return None, None, None
    arr, meta = wgrab.capture(h)
    if arr is None:
        return None, None, None
    cw, ch = wgrab.client_size(h)
    wr = wgrab.window_rect(h)
    off = wgrab.client_offset(h)
    if not cw or not ch or wr is None or off is None:
        return None, None, None
    return arr, (cw, ch), (wr[0] + off[0], wr[1] + off[1])


def _match_multi(frame, tpl_paths, scales=MATCH_SCALES):
    """对多张模板做多尺度匹配，取全局最高。返回 (score, cx, cy, tpl_name)。

    模板口径不同（1920 参考的旧图 / 本机 1600x900 实拍）时，多模板一起比、
    谁高分用谁，避免单模板版本漂移后一路 MISS。
    """
    import cv2
    tpls = []
    for p in tpl_paths:
        if not os.path.isfile(p):
            continue
        t = _rd(p)
        if t is not None:
            tpls.append((os.path.basename(p), t))
    if not tpls:
        return 0.0, 0, 0, ""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
    best = (0.0, 0, 0, "")
    for name, tpl0 in tpls:
        for s in scales:
            w = max(8, int(round(tpl0.shape[1] * s)))
            h = max(8, int(round(tpl0.shape[0] * s)))
            if w >= gray.shape[1] or h >= gray.shape[0]:
                continue
            t = cv2.resize(tpl0, (w, h), interpolation=cv2.INTER_AREA)
            tg = cv2.cvtColor(t, cv2.COLOR_BGR2GRAY) if t.ndim == 3 else t
            res = cv2.matchTemplate(gray, tg, cv2.TM_CCOEFF_NORMED)
            _mn, mx, _ml, mloc = cv2.minMaxLoc(res)
            if mx > best[0]:
                best = (float(mx), mloc[0] + w // 2, mloc[1] + h // 2, name)
    return best


def _match_start(frame):
    """多尺度匹配「开始旅程」按钮（旧 1920 模板 + 本机实拍模板取最高）。

    返回 (score, cx, cy) —— cx/cy 是客户区坐标。
    """
    s, x, y, _n = _match_multi(frame, (TPL_START, TPL_START_LOCAL))
    return s, x, y


def _match_age(frame):
    """登录页旁证：左下角年龄分级图标（静态图，不随登录页动画变）。

    返回 (score, cx, cy) —— cx/cy 是客户区坐标。
    """
    s, x, y, _n = _match_multi(frame, (TPL_AGE,))
    return s, x, y


def _match_monthly(frame):
    """★F395：月卡/订阅弹层判定 —— 在 ROI 内多尺度匹配两处静态文字模板。

    「能识别还是要识别的」：老板要的是认得出月卡就按月卡记一笔（日志里说得清是
    「月卡层」还是「别的 2D 层」），但动作不变 —— 月卡页本来就是「点击任意处关闭」，
    所以认出来也是点一下把它关掉，不需要额外点击次数或第二条链路。

    返回 (score, cx, cy, tpl_name)；cx/cy 是**全帧客户区坐标**（已把 ROI 偏移加回）。
    阈值不在函数里卡，交给 _monthly_hit 判，日志里能直接看到分数。
    """
    try:
        if frame is None or getattr(frame, "ndim", 0) < 2:
            return 0.0, 0, 0, ""
        H, W = frame.shape[:2]
        x0 = max(0, int(round(MONTHLY_ROI[0] * W)))
        y0 = max(0, int(round(MONTHLY_ROI[1] * H)))
        x1 = min(W, int(round(MONTHLY_ROI[2] * W)))
        y1 = min(H, int(round(MONTHLY_ROI[3] * H)))
        if (x1 - x0) < 16 or (y1 - y0) < 12:
            return 0.0, 0, 0, ""
        s, cx, cy, name = _match_multi(frame[y0:y1, x0:x1], TPL_MONTHLY, MONTHLY_SCALES)
        if s <= 0.0:
            return 0.0, 0, 0, ""
        return s, x0 + cx, y0 + cy, name
    except Exception:
        return 0.0, 0, 0, ""


def _monthly_hit(frame, thr=MONTHLY_THR):
    """月卡层是否成立。返回 (hit, score, tpl_name, cx, cy)；分数不够 hit=False。"""
    s, cx, cy, name = _match_monthly(frame)
    return (s > 0.0 and s >= thr), s, name, cx, cy


def _match_update_confirm(frame):
    """★F401：更新确认弹窗的「确定」按钮。返回 (score, cx, cy)；cx/cy 是全帧客户区坐标。

    只在 UPD_ROI 里找（弹窗中下部），多尺度匹配（MATCH_SCALES）兜住分辨率漂移。
    分数不在函数里卡，交给 _upd_confirm_hit 连位置窗一起判，日志里能直接看到分数。
    """
    try:
        if frame is None or getattr(frame, "ndim", 0) < 2:
            return 0.0, 0, 0
        if not os.path.isfile(TPL_UPD_CONFIRM):
            return 0.0, 0, 0
        H, W = frame.shape[:2]
        x0 = max(0, int(round(UPD_ROI[0] * W)))
        y0 = max(0, int(round(UPD_ROI[1] * H)))
        x1 = min(W, int(round(UPD_ROI[2] * W)))
        y1 = min(H, int(round(UPD_ROI[3] * H)))
        if (x1 - x0) < 16 or (y1 - y0) < 12:
            return 0.0, 0, 0
        s, cx, cy, _name = _match_multi(frame[y0:y1, x0:x1], (TPL_UPD_CONFIRM,), MATCH_SCALES)
        if s <= 0.0:
            return 0.0, 0, 0
        return s, x0 + cx, y0 + cy
    except Exception:
        return 0.0, 0, 0


def _upd_confirm_hit(frame, thr=UPD_THR):
    """更新确认弹窗是否成立：分数够 + 位置落在「确定」按钮窗内。

    返回 (hit, score, cx, cy)。位置窗是必需的——截图里弹窗正上方还有「提示」二字和
    正文，光看分数不够稳，位置对不上就不点（宁可等，也不盲点）。
    """
    s, cx, cy = _match_update_confirm(frame)
    if s <= 0.0:
        return False, 0.0, 0, 0
    H, W = frame.shape[:2]
    return (s >= thr and _in_win(cx, cy, W, H, UPD_POS_X, UPD_POS_Y)), s, cx, cy


def _match_update_panel(frame):
    """★F402：更新界面左下固定的「更新中」文字。返回 (score, cx, cy)，cx/cy 是全帧坐标。

    老板 2026-12-24 口径是「截图认识一下更新界面」——这里认的就是真机帧里那块固定文字，
    它不像百分比数字会跟着进度跑，位置实测稳定在 (338,851)，适合做模板。
    """
    try:
        if frame is None or getattr(frame, "ndim", 0) < 2:
            return 0.0, 0, 0
        if not os.path.isfile(TPL_UPD_PANEL):
            return 0.0, 0, 0
        H, W = frame.shape[:2]
        x0 = max(0, int(round(UPD_PANEL_ROI[0] * W)))
        y0 = max(0, int(round(UPD_PANEL_ROI[1] * H)))
        x1 = min(W, int(round(UPD_PANEL_ROI[2] * W)))
        y1 = min(H, int(round(UPD_PANEL_ROI[3] * H)))
        if (x1 - x0) < 32 or (y1 - y0) < 24:
            return 0.0, 0, 0
        s, cx, cy, _name = _match_multi(frame[y0:y1, x0:x1], (TPL_UPD_PANEL,),
                                       UPD_PANEL_SCALES)
        if s <= 0.0:
            return 0.0, 0, 0
        return s, x0 + cx, y0 + cy
    except Exception:
        return 0.0, 0, 0


def _update_panel_hit(frame, thr=UPD_PANEL_THR):
    """更新界面「更新中」是否成立：分数够 + 位置落在左下文字窗内（双判防误认）。"""
    s, cx, cy = _match_update_panel(frame)
    if s <= 0.0:
        return False, 0.0, 0, 0
    H, W = frame.shape[:2]
    return (s >= thr and _in_win(cx, cy, W, H, UPD_PANEL_POS_X, UPD_PANEL_POS_Y)), s, cx, cy


def _update_bar_pos(frame):
    """★F402：找更新界面下方那条随进度移动的亮滑块，返回 (ok, cx_ratio, note)。

    cx_ratio 是滑块中心的归一化 x，按 UPD_BAR_X0/X1 换算成「估算进度」。只用于日志说清
    现在下到哪儿了，不作为「在不在更新」的判据（判据是上面那块「更新中」文字）。
    """
    try:
        import cv2
        import numpy as np
    except Exception:
        return False, 0.0, "缺 cv2/numpy"
    try:
        if frame is None or getattr(frame, "ndim", 0) < 2:
            return False, 0.0, "空帧"
        H, W = frame.shape[:2]
        x0 = max(0, int(round(UPD_BAR_ROI[0] * W)))
        y0 = max(0, int(round(UPD_BAR_ROI[1] * H)))
        x1 = min(W, int(round(UPD_BAR_ROI[2] * W)))
        y1 = min(H, int(round(UPD_BAR_ROI[3] * H)))
        if (x1 - x0) < 64 or (y1 - y0) < 3:
            return False, 0.0, "进度条 ROI 太小"
        roi = frame[y0:y1, x0:x1]
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY) if roi.ndim == 3 else roi
        mask = (gray >= UPD_BAR_BRIGHT).astype(np.uint8)
        min_run = max(12, int(round(UPD_BAR_MIN_RUN * (x1 - x0))))
        best = None                     # (run, start_x, end_x)
        for y in range(mask.shape[0]):
            row = mask[y]
            if int(row.sum()) < min_run:
                continue
            edge = np.flatnonzero(np.diff(np.concatenate(([0], row, [0]))))
            starts, ends = edge[0::2], edge[1::2]
            if not len(starts):
                continue
            i = int(np.argmax(ends - starts))
            run = int(ends[i] - starts[i])
            if run < min_run:
                continue
            if best is None or run > best[0]:
                best = (run, int(starts[i]), int(ends[i]))
        if best is None:
            return False, 0.0, "下方没找到进度亮条"
        center = x0 + (best[1] + best[2]) / 2.0
        return True, center / float(W), "亮段 %dpx 中心 x=%.3f" % (best[0], center / float(W))
    except Exception as e:
        return False, 0.0, "进度条读取异常：%s" % e


def _update_progress(frame):
    """★F404：这一帧是不是「正在下更新」，同时把估算进度单独拿出来。

    返回 (hit, pct, note)：
      · hit=False → 不是更新界面（note 带「更新中」分数给日志看）；
      · pct=None  → 是更新界面，但滑块没定位到（进度未知，等待方只靠画面变化判活动）；
      · pct=0~100 → 估算进度（滑块中心按 UPD_BAR_X0/X1 线性换算）。
    只读帧、不点，判据仍是「更新中」文字模板，滑块只用于判断「还在不在动」。
    """
    hit, sc, _cx, _cy = _update_panel_hit(frame)
    if not hit:
        return False, None, "未识别到更新界面（「更新中」%.3f）" % sc
    ok, bx, bnote = _update_bar_pos(frame)
    if not ok:
        return True, None, "更新界面（「更新中」%.3f，进度滑块没定位到：%s）" % (sc, bnote)
    pct = (bx - UPD_BAR_X0) / float(UPD_BAR_X1 - UPD_BAR_X0) * 100.0
    pct = max(0.0, min(100.0, pct))
    return True, pct, "更新界面（「更新中」%.3f，%s，估算进度约 %.0f%%）" % (sc, bnote, pct)


def _update_screen(frame):
    """★F402：这一帧是不是「正在下更新」。返回 (hit, note)，note 带估算进度给日志看。"""
    hit, _pct, note = _update_progress(frame)
    return hit, note


def _update_watch(st, frame, update_on, update_wait, last_note, logf, stage="login",
                  stall=None, hard=None):
    """★F402：更新界面判定 + 等待（进游戏的两个循环共用同一套口径）。

    st 是调用方的状态 dict：{"streak":0, "bonus":0.0, "t0":0.0, "gone":False,
    "appear_t0":0.0}。返回 (action, note, last_note)：
      · "none"    —— 这一帧不是更新界面，调用方照旧往下走；
      · "wait"    —— 在更新中 / 刚点过「确定」等界面出来，调用方 _sleep 后 continue；
      · "timeout" —— 更新等太久了（★F404：进度停滞 stall 秒，或总时长超硬顶 hard），
                     调用方 return False, note。

    ★ 更新期间绝不点任何按钮：这是一张下载进度界面，没有可点的地方，旧逻辑去点「开始
      旅程」或画面空白只会把点击打在下载画面上，还有可能招来别的弹层。
    ★ 「更新结束」也在这里判：更新界面消失那一帧顺手看一眼旁边（登录页看「开始旅程」，
      3D 世界看小地图圆环），日志直接说清是「回到登录页 = 更新结束」还是「还没回来」。
    ★F404：不再「等满 update_wait 就 timeout」——update_wait 只当等待基数出现在日志里；
      真正的判据是进度在不在动（进度滑块相对基线涨够 UPD_MOVE_PCT，或取不到滑块时画面
      指纹在变）：在动就一直等，连续 stall 秒不动才 timeout，总时长超 hard 才 timeout。
    """
    if not update_on:
        return "none", "", last_note
    hit, pct, note = _update_progress(frame)
    if hit:
        st["streak"] = int(st.get("streak") or 0) + 1
    else:
        if (st.get("streak") or 0) and not st.get("gone"):
            st["gone"] = True
            end_note = "更新界面已消失（%s）" % note
            if stage == "world":
                try:
                    w_ok, w_note = _world_ready(frame)
                except Exception as e:
                    w_ok, w_note = False, "3D 判定异常：%s" % e
                end_note += ("，更新结束：已进 3D 世界（%s）" % w_note if w_ok
                             else "，还没识别到 3D 世界，继续等")
            else:
                try:
                    s_sc, _sx, _sy = _match_start(frame)
                except Exception:
                    s_sc = 0.0
                end_note += ("，更新结束：已回到登录页（开始旅程 %.3f）" % s_sc
                             if s_sc >= MATCH_THR_LOOSE
                             else "，开始旅程 %.3f 未命中，继续等登录页" % s_sc)
            log(end_note, logf)
        st["streak"] = 0
    if (st.get("streak") or 0) >= UPD_PANEL_STREAK:
        now = time.time()
        if st.get("gone") or not st.get("bonus"):
            # 第一次认出更新界面，或上一轮更新结束后又冒出来一次（二次更新）→ 重开窗口
            st["bonus"] = update_wait
            st["t0"] = now
            st["act"] = now
            st["base_pct"] = pct
            st["sig"] = _frame_sig(frame)
            st["gone"] = False
            st["appear_t0"] = 0.0
            log("识别到更新界面（%s）：正在下更新/资源，更新期间不点任何按钮；"
                "★F404 进度在动就一直等（停滞 %ds 才算卡死，硬顶 %ds）"
                % (note, int(stall or UPD_STALL_SEC), int(hard or UPD_HARD_MAX)), logf)
            return "wait", note, now
        # ★F404 判活：进度相对基线在涨 / 画面指纹在变 → 续期
        base = st.get("base_pct")
        if pct is not None:
            if base is None or float(pct) + 5.0 < float(base):
                # 换包/重置：进度回到基线以下很多，重新取基线
                st["base_pct"] = pct
                st["act"] = now
            elif float(pct) >= float(base) + UPD_MOVE_PCT:
                st["base_pct"] = pct
                st["act"] = now
        else:
            sig = _frame_sig(frame)
            prev = st.get("sig")
            moved = True
            if prev is not None and sig is not None and getattr(sig, "shape", None) == getattr(prev, "shape", None):
                try:
                    import numpy as _np
                    moved = float(_np.abs(sig.astype(_np.int16) - prev.astype(_np.int16)).mean()) >= UPD_MOVE_PIX
                except Exception:
                    moved = True
            if moved:
                st["act"] = now
            st["sig"] = sig
        stall_use = float(stall or UPD_STALL_SEC)
        base_now = st.get("base_pct")
        if base_now is not None and float(base_now) >= UPD_TOP_PCT:
            stall_use *= UPD_TOP_STALL_MUL      # 顶部多半在「校验/安装」，进度条本来就不动
        idle = now - float(st.get("act") or now)
        elapse = now - float(st.get("t0") or now)
        if idle > stall_use:
            return "timeout", ("更新进度停滞 %.0fs（%s，已等 %.0fs），不放行主链"
                               % (idle, note, elapse)), last_note
        if elapse > float(hard or UPD_HARD_MAX):
            return "timeout", ("更新已等 %.0fs（硬顶 %.0fs）仍在（%s），不放行主链"
                               % (elapse, float(hard or UPD_HARD_MAX), note)), last_note
        if now - last_note > 20:
            log("更新中（%s，已等 %ds / 停滞判死 %ds / 硬顶 %ds）"
                % (note, int(elapse), int(stall_use), int(hard or UPD_HARD_MAX)), logf)
            last_note = now
        return "wait", note, last_note
    if hit:
        # 只认到第一帧（还没连够 UPD_PANEL_STREAK）：画面已经确认是更新页，同样一下都不点，
        # 等下一帧连上再开等待窗口。宁可多等一帧，也不把点击打在下载画面上。
        return "wait", note, last_note
    ap = float(st.get("appear_t0") or 0.0)
    if ap and (time.time() - ap) < UPD_APPEAR_WAIT:
        # 刚点过「确定」：界面正在切换到更新页，这段一律不点（旧逻辑会去点开始旅程/空白）
        if time.time() - last_note > 10:
            log("点过「确定」，等更新界面出来（已等 %.0fs / 最多 %.0fs）"
                % (time.time() - ap, UPD_APPEAR_WAIT), logf)
            last_note = time.time()
        return "wait", note, last_note
    return "none", note, last_note


def _in_win(cx, cy, cw, ch, xr, yr):
    """判断客户区坐标是否落在比例窗口内（防误匹配到画面别处的相似纹理）。"""
    if not cw or not ch:
        return False
    return (xr[0] * cw <= cx <= xr[1] * cw) and (yr[0] * ch <= cy <= yr[1] * ch)


def _mouse_click(sx, sy):
    u = ctypes.windll.user32
    u.SetCursorPos(int(sx), int(sy))
    time.sleep(0.06)
    u.mouse_event(0x0002, 0, 0, 0, 0)      # LEFTDOWN
    time.sleep(0.08)
    u.mouse_event(0x0004, 0, 0, 0, 0)      # LEFTUP


def click_start_journey(logf=None, tries=CLICK_TRIES, wait=START_WAIT):
    """首次上线进游戏：只在匹配到「开始旅程」时点，每次点前必须重新匹配。

    2026-12-23 老板纠正：「游戏进入开始页面，需要点击才能进入」。启动器点完
    「启动游戏」后，游戏会停在登录/开始页面（角色立绘 + 底部「开始旅程」），必须再点
    一次才真进游戏。实测定案：
      · 旧 AzurAssistant 模板（1920 口径 128x32）在当前版本登录页只有 0.75 分，
        够不到 0.80，会一路 MISS 然后被误判成「已在游戏内」——已补本机实拍模板
        `btn_start_journey_local.png`（100x26，跨帧稳定 0.84），两张取最高。
      · 按钮位置是定值 UI：1600x900 下 (800,737)，与 AzurAssistant 参考分辨率
        1920x1080 的 StartClick(960,885) 按比例换算是同一点，故再加比例位置窗口，
        只有分数和位置同时成立才点。
      · 左下角年龄分级图标（静态 0.88）作为「仍在登录页」旁证：它还在就绝不按
        「已在游戏内」放行，避免带着登录页去扫图。

    2026-12-23 补坑：点完启动器后游戏先是长时间黑屏加载，旧逻辑「匹配不到就当已在
    游戏内」会把黑屏放行给扫图主链。现在黑屏 = 加载中，继续等；只有「画面不黑且连续
    UNKNOWN_LIMIT 次都找不到按钮」才判定已在游戏内；等满 START_WAIT 仍黑屏则判失败，
    绝不带着黑屏去扫图。

    返回 (ok, msg)。ok=True 表示「已进入游戏」或「登录界面已不在」。
    """
    try:
        import cv2  # noqa: F401
    except Exception as e:
        return False, "缺 cv2，无法做模板匹配：%s" % e
    if not (os.path.isfile(TPL_START) or os.path.isfile(TPL_START_LOCAL)):
        return False, "缺模板 templates\\btn_start_journey.png / btn_start_journey_local.png"

    clicks = 0
    unknown = 0
    fg_skip = 0              # ★F397：因窗口置不到前台而跳过点击的次数（用于失败消息说真话）
    # ★F398：更新识别（界面下方进度条）+ F10 可打断
    pb_streak = 0
    pb_bonus = 0.0
    pb_t0 = 0.0
    pb_gone_logged = False
    upd_clicks = 0           # ★F401：更新确认弹窗「确定」已经点了几次（最多 UPD_CLICK_MAX）
    # ★F402：更新界面（「更新中」+ 下方进度滑块）等待状态
    upd_st = {"streak": 0, "bonus": 0.0, "t0": 0.0, "gone": False, "appear_t0": 0.0}
    try:
        _scfg = load_cfg()
        update_on = bool(_scfg.get("update_detect", True))
        update_wait = float(_scfg.get("update_wait") or UPDATE_WAIT)
    except Exception:
        update_on = True
        update_wait = UPDATE_WAIT
    t0 = time.time()
    last_note = 0.0
    while time.time() - t0 < (wait + pb_bonus + float(upd_st.get("bonus") or 0.0)):
        # ★F398：F10 按下立刻收手
        if stop_requested():
            return False, "被 F10 叫停（「开始旅程」已点 %d 次）" % clicks
        h = find_game_hwnd()
        if not h:
            return False, "游戏窗口不见了"
        frame, size, org = _grab_client()
        if frame is None:
            time.sleep(3.0)
            continue
        # ★F401：更新确认弹窗优先，放在「开始旅程」匹配和黑屏判断**之前**。
        # 老板 2026-12-24：「正好是进游戏的更新界面，看到这个就点确定」。这一帧的实测数据
        # 决定了它必须最先判：均值 98（远高于黑屏线 12）、下方还没进度条、开始旅程 0.60
        # 不命中 —— 交给旧逻辑只会被当成「已在游戏内」放行，带着弹窗去扫图。
        if update_on:
            u_hit, u_sc, u_x, u_y = _upd_confirm_hit(frame)
            if u_hit:
                if upd_clicks >= UPD_CLICK_MAX:
                    if time.time() - last_note > 15:
                        last_note = time.time()
                        log("更新确认弹窗仍在（确定得分 %.3f）但已点满 %d 次：不再连点，仅继续等"
                            % (u_sc, upd_clicks), logf)
                    _sleep(4.0, logf=logf)
                    continue
                if not _foreground(h, logf=logf):
                    fg_skip += 1
                    log("识别到更新弹窗「确定」但窗口不在前台，跳过点击（绝不盲点）", logf)
                    _sleep(3.0, logf=logf)
                    continue
                # 点前必须重抓重判（和「开始旅程」同一口径：绝不用旧帧的坐标点下去）
                frame2, size2, org2 = _grab_client()
                if frame2 is None:
                    time.sleep(2.0)
                    continue
                u_hit2, u_sc2, u_x2, u_y2 = _upd_confirm_hit(frame2)
                if not u_hit2:
                    continue
                cw2, ch2 = size2
                if not (0 <= u_x2 < cw2 and 0 <= u_y2 < ch2):
                    return False, "更新弹窗「确定」匹配点越出客户区，拒绝点击"
                upd_clicks += 1
                sx, sy = org2[0] + int(u_x2), org2[1] + int(u_y2)
                _mouse_click(sx, sy)
                # ★F402：点完「确定」后界面会切到更新页，这 30s 内不点任何按钮
                upd_st["appear_t0"] = time.time()
                log("★识别到更新确认弹窗（需更新游戏资源），第 %d 次点击「确定」屏幕坐标 (%d,%d)，"
                    "得分 %.3f，等 %.0fs 复核" % (upd_clicks, sx, sy, u_sc2, UPD_GAP), logf)
                _sleep(UPD_GAP, logf=logf)
                continue

        # ★F402：点过「确定」之后的更新界面（「更新中」+ 下方进度滑块）在这里拦。
        # 真机帧实测：均值 100~117（不是黑屏），「开始旅程」0.607~0.627（不命中），下方
        # 亮段只有 113~126px 达不到 F398 进度条口径 —— 不拦就会在 UNKNOWN_LIMIT(3) 次后
        # 把它当「已在游戏内」放行。更新期间只等、不点，等完接着往下判断。
        u_act, u_note, last_note = _update_watch(upd_st, frame, update_on, update_wait,
                                                 last_note, logf, stage="login")
        if u_act == "timeout":
            return False, u_note
        if u_act == "wait":
            _sleep(3.0, logf=logf)
            continue

        try:
            mean = float(frame.mean())
        except Exception:
            mean = 255.0
        score, cx, cy = _match_start(frame)
        cw, ch = size
        pos_ok = _in_win(cx, cy, cw, ch, START_POS_X, START_POS_Y)
        age_sc, ax, ay = _match_age(frame)
        age_ok = (age_sc >= AGE_THR) and _in_win(ax, ay, cw, ch, AGE_POS_X, AGE_POS_Y)

        if score >= MATCH_THR and pos_ok:
            thr_use = MATCH_THR
        elif age_ok and pos_ok and score >= MATCH_THR_LOOSE:
            # ★F397：阈值边缘帧（实测 0.767/0.784/0.797）—— 分数差一点点，但年龄图标
            # 旁证说明确实还停在登录页，位置也落在按钮窗内，按宽松阈值放行，日志明写。
            thr_use = MATCH_THR_LOOSE
            log("「开始旅程」得分 %.3f 未达 %.2f，但年龄图标 %.3f 旁证仍在登录页 + 位置窗命中"
                " → 按宽松阈值 %.2f 放行" % (score, MATCH_THR, age_sc, MATCH_THR_LOOSE), logf)
        else:
            thr_use = None
        if thr_use:
            if clicks >= tries:
                return False, "「开始旅程」已点 %d 次仍未进入游戏" % tries
            if not _foreground(h, logf=logf):
                fg_skip += 1
                log("匹配到按钮但窗口不在前台，跳过点击（绝不盲点）", logf)
                time.sleep(3.0)
                continue
            frame, size, org = _grab_client()
            if frame is None:
                time.sleep(3.0)
                continue
            score, cx, cy = _match_start(frame)
            cw, ch = size
            if score < thr_use or not _in_win(cx, cy, cw, ch, START_POS_X, START_POS_Y):
                continue
            _foreground(h, logf=logf)
            if not (0 <= cx < cw and 0 <= cy < ch):
                return False, "匹配点越出客户区，拒绝点击"
            clicks += 1
            _mouse_click(org[0] + cx, org[1] + cy)
            log("第 %d 次点击「开始旅程」屏幕坐标 (%d,%d)，得分 %.3f，等 %.0fs 复核"
                % (clicks, org[0] + cx, org[1] + cy, score, CLICK_GAP), logf)
            _sleep(CLICK_GAP, logf=logf)
            continue

        if mean < LOAD_DARK_MEAN:
            unknown = 0
            # ★F398（老板「加个更新识别，就是这个界面下方有进度条」）：黑屏 + 下方进度条
            # = 正在下更新包，不是「卡在加载」。这种时候只能等，等完自然会出登录页。
            if update_on:
                pb_hit, pb_note = _progress_bar(frame)
                pb_streak = pb_streak + 1 if pb_hit else 0
                if pb_streak >= PB_STREAK:
                    if not pb_bonus:
                        pb_bonus = update_wait
                        pb_t0 = time.time()
                        log("识别到更新界面（%s）：疑似在下更新/资源，最多等 %ds"
                            % (pb_note, int(update_wait)), logf)
                    elif time.time() - pb_t0 > update_wait:
                        return False, ("更新界面等了 %.0fs 仍在（%s），不放行主链"
                                       % (time.time() - pb_t0, pb_note))
                    elif time.time() - last_note > 20:
                        last_note = time.time()
                        log("更新中（%s，已等 %ds / 上限 %ds）"
                            % (pb_note, int(time.time() - pb_t0), int(update_wait)), logf)
                    time.sleep(2.0)
                    continue
                elif pb_streak == 0 and pb_bonus and not pb_gone_logged:
                    pb_gone_logged = True
                    log("下方进度条已消失（%s），更新应该结束了，继续等登录页"
                        % pb_note, logf)
            if time.time() - last_note > 15:
                last_note = time.time()
                log("游戏加载中（帧均值 %.1f，已等 %ds），继续等登录页"
                    % (mean, int(time.time() - t0)), logf)
            _sleep(4.0, logf=logf)
            continue

        if age_ok:
            # 左下年龄分级图标还在 = 仍停在登录页，这时无论按钮分数够不够都不许
            # 按「已在游戏内」放行（旧逻辑会带着登录页去扫图）。
            unknown = 0
            if time.time() - last_note > 15:
                last_note = time.time()
                log("仍在登录页（年龄图标 %.3f）：按钮得分 %.3f 未达阈值 %.2f，"
                    "继续等不放行" % (age_sc, score, MATCH_THR), logf)
            _sleep(4.0, logf=logf)
            continue

        unknown += 1
        log("画面非黑（均值 %.1f）但没匹配到「开始旅程」（得分 %.3f，年龄图标 %.3f），"
            "第 %d/%d 次确认" % (mean, score, age_sc, unknown, UNKNOWN_LIMIT), logf)
        if unknown >= UNKNOWN_LIMIT:
            return True, "连续 %d 次未见「开始旅程」按钮，按已在游戏内处理" % UNKNOWN_LIMIT
        _sleep(5.0, logf=logf)

    if clicks:
        return False, "点了 %d 次「开始旅程」，%.0fs 内仍未进入游戏" % (clicks, wait)
    if fg_skip:
        # ★F397：旧消息一律写「游戏可能卡在加载」，而 04:00 的真实原因是窗口置不到前台，
        # 老板看到只会以为游戏在更新。这里按实际卡点报，不再含糊。
        return False, ("%.0fs 内没点上「开始旅程」：其中 %d 次匹配到了按钮但窗口置不到前台"
                       "（前台锁/锁屏/被别的窗口占焦点），其余为按键分数未达标"
                       % (wait, fg_skip))
    return False, "%.0fs 内没等到「开始旅程」页（游戏可能卡在加载）" % wait


# ---------------------------------------------------------------- 3D 世界就绪 / 跳过月卡层
def _progress_bar(frame):
    """★F398：识别「界面下方有进度条」= 游戏正在更新 / 下载资源。

    老板原话（2026-12-24）：「加个更新识别，就是这个界面下方有进度条」。
    只认**细长横向亮条**，刻意不认文字块、不认白屏（误判代价是「白等 10 分钟」）：
      1) 取客户区下方一条带 UPDATE_ROI，转灰度；
      2) 二值化 gray >= PB_BRIGHT；
      3) 逐行找「最长连续亮段」run，run >= max(24, PB_MIN_RUN*宽) 记候选行；
      4) 候选行数 1..PB_MAX_ROWS —— 细条；大面积亮块/白屏行数会直接爆表；
      5) 候选行亮段占宽 <= 97%（整行全亮 = 白屏 / 白底，不是进度条）；
      6) 该行亮像素均值与上下 ±6 行最暗行均值之差 >= PB_CONTRAST（有暗背景衬托）。
    返回 (hit, note)，note 是给日志看的人话（带关键指标，便于真机复盘）。
    """
    try:
        import cv2
        import numpy as np
    except Exception as e:
        return False, "缺 cv2/numpy：%s" % e
    try:
        h, w = frame.shape[:2]
        x0, y0 = int(w * UPDATE_ROI[0]), int(h * UPDATE_ROI[1])
        x1, y1 = int(w * UPDATE_ROI[2]), int(h * UPDATE_ROI[3])
        if x1 - x0 < 40 or y1 - y0 < 6:
            return False, "ROI 太小（%dx%d）" % (x1 - x0, y1 - y0)
        roi = frame[y0:y1, x0:x1]
        g = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY) if roi.ndim == 3 else roi
        mask = (g >= PB_BRIGHT).astype(np.uint8)
        W = int(mask.shape[1])
        min_run = max(24, int(W * PB_MIN_RUN))
        rows = []
        for y in range(mask.shape[0]):
            row = mask[y]
            if int(row.sum()) < min_run:
                continue
            edge = np.flatnonzero(np.diff(np.concatenate(([0], row, [0]))))
            if len(edge) < 2:
                continue
            starts, ends = edge[0::2], edge[1::2]
            run = int((ends - starts).max()) if len(starts) else 0
            if run >= min_run:
                rows.append((y, run, run / float(W)))
        if not rows:
            return False, "下方没有横向亮条"
        if len(rows) > PB_MAX_ROWS:
            return False, "下方亮行 %d 行 > %d（是亮块/白屏，不认作进度条）" % (len(rows), PB_MAX_ROWS)
        rows = [r for r in rows if r[2] <= 0.97]
        if not rows:
            return False, "亮条占满整宽（白屏/白底），不认作进度条"
        y_best, run_best, ratio_best = max(rows, key=lambda r: r[1])
        ya, yb = max(0, y_best - 6), min(g.shape[0], y_best + 7)
        band = g[ya:yb].astype(np.float32)
        sel = mask[y_best] > 0
        line_mean = float(g[y_best][sel].mean()) if int(sel.sum()) else 0.0
        back = float(min(band.mean(axis=1)))
        cons = line_mean - back
        if cons < PB_CONTRAST:
            return False, "亮条与周边对比 %.1f < %.0f，不认作进度条" % (cons, PB_CONTRAST)
        return True, ("下方进度条：第 %d 行亮段 %dpx（占宽 %.0f%%），对比 %.1f，候选行 %d"
                      % (y_best, run_best, ratio_best * 100.0, cons, len(rows)))
    except Exception as e:
        return False, "进度条识别异常：%r" % (e,)


def _mm_ring(frame):
    """左上小地图圆环检测：径向梯度投票。

    返回 (命中角度占比, 环带平均对比)。3D 世界界面必有圆形小地图；登录页、加载页、
    月卡画面都没有，所以用「圆环在不在」判断有没有真的进 3D 世界。
    口径同 fly_sweep.py::MM_CX/MM_CY/MM_R，客户区缩放自动换算（1600x900 之外也能用）。
    """
    import cv2
    import numpy as np
    if frame is None:
        return 0.0, 0.0
    h, w = frame.shape[:2]
    sx, sy = w / 1600.0, h / 900.0
    cx, cy, r = MM_CX * sx, MM_CY * sy, MM_R * min(sx, sy)
    pad = 14
    x0, y0 = int(cx - r - pad), int(cy - r - pad)
    x1, y1 = int(cx + r + pad), int(cy + r + pad)
    if x0 < 0 or y0 < 0 or x1 > w or y1 > h:
        return 0.0, 0.0
    roi = frame[y0:y1, x0:x1]
    g = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY) if roi.ndim == 3 else roi
    g = cv2.GaussianBlur(g, (3, 3), 0)
    rcx, rcy = cx - x0, cy - y0
    n_ang = 72
    hit = 0
    cons = []
    for i in range(n_ang):
        th = 2 * np.pi * i / n_ang
        prof = []
        for rr in np.arange(r - 12, r + 9, 1.0):
            px = int(round(rcx + rr * np.cos(th)))
            py = int(round(rcy + rr * np.sin(th)))
            if px < 1 or py < 1 or px >= g.shape[1] - 1 or py >= g.shape[0] - 1:
                prof.append(0.0)
                continue
            prof.append(float(g[py, px]))
        grad = np.abs(np.diff(np.array(prof, dtype=np.float32)))
        best = float(grad.max())
        if best >= 8.0:
            hit += 1
            cons.append(best)
    return hit / float(n_ang), (float(np.mean(cons)) if cons else 0.0)


def _aa_world(frame):
    """★F471：调用 AzurAssistant 的 world 判据认「是不是站在 3D 世界里」。

    只探 AA_WORLD_WANT 这 4 个模板（world-esc + 3 个 HUD），跑的是 aa_ui.py 里
    「AA 原始 ROI/阈值/Channel + 等比 letterbox 归一到 1920x1080 + TM_CCOEFF_NORMED」
    那套口径（F73 起就在用），不是新造的判据。
    返回 (ok, note)：ok=True/False 表示 AA 判据成立与否；aa_ui 不可用、资产缺失、
    取不到模板等任何异常一律返回 (None, note)，由 _world_ready() 落回旧圆环判据——
    新判据出错绝不能把定时链卡死。
    """
    if frame is None:
        return None, "无帧"
    try:
        if HERE not in sys.path:
            sys.path.insert(0, HERE)
        import aa_ui
        tg = aa_ui.tags()
        if not tg:
            return None, "AA 资产缺失（%s）" % getattr(aa_ui, "AA_ASSETS", "?")
        pr = aa_ui.probe(img=frame, tag="f471", want=AA_WORLD_WANT)
        sc = pr.get("scores") or {}
        esc = float(sc.get("world-esc") or 0.0)
        hits = []
        for n in AA_WORLD_WANT:
            if n == "world-esc":
                continue
            v = float(sc.get(n) or 0.0)
            thr = float((tg.get(n) or {}).get("thr") or 0.85)
            if v >= thr:
                hits.append("%s=%.2f" % (n, v))
        ok = (esc >= AA_WORLD_ESC_MIN) and (len(hits) >= AA_WORLD_MIN_HITS)
        return ok, "AA %s esc=%.3f 命中[%s]" % (pr.get("scene"), esc, ",".join(hits) or "无")
    except Exception as e:
        return None, "AA 判据异常：%r" % (e,)


def _world_ready(frame):
    """是否已经站在 3D 世界里。

    返回 (ready, note)。note 里带两套实测指标，方便日志取证。

    判据（★F471 起）：
      ① 旧判据（保留、独立放行）：小地图圆环命中 ≥ MM_RING_HIT 且环带对比 ≥ MM_RING_CONS；
      ② 补强判据：AzurAssistant 世界判据成立（world-esc ≥0.72 且至少一个 HUD 模板过各自
         thr）**并且**小地图圆环粗命中 ≥ AA_MM_MIN_RATIO —— 圆环做二次确认，防 AA 模板
         在登录页/加载页误报后带着 2D 层去扫图。
    """
    try:
        mean = float(frame.mean())
    except Exception:
        return False, "取不到帧均值"
    if mean < LOAD_DARK_MEAN:
        return False, "加载黑屏（均值 %.1f）" % mean
    ratio, cons = _mm_ring(frame)
    ring_ok = (ratio >= MM_RING_HIT) and (cons >= MM_RING_CONS)
    aa_ok, aa_note = _aa_world(frame)
    note = "小地图圆环命中 %.1f%% / 对比 %.1f；%s" % (ratio * 100.0, cons, aa_note)
    if ring_ok:
        return True, note
    if aa_ok and ratio >= AA_MM_MIN_RATIO:
        return True, note + "（AA 世界判据放行）"
    return False, note


def click_any_until_world(logf=None, wait=WORLD_WAIT, tries=ANYCLICK_TRIES):
    """★F394：3D 世界就绪前，点画面中心跳过月卡/公告层。

    老板 2026-12-23 口径：「在正确识别 3D 世界界面之前，鼠标任意点击画面就行」。
    循环逻辑（每一轮都重新抓帧，不缓存判断、不连点）：
      · 黑屏（加载中）→ 不点，只等（点了也没用）；
      · 已识别到 3D 世界（小地图圆环成立）→ 立即停手放行；
      · 其它（登录页/加载完的 2D 层/月卡画面/奖励弹层）→ 窗口在前台才点一次
        **弹层下方空白**（★F397：不再点画面中心，中心会压到「获得」弹层的道具图标），
        然后隔 ANYCLICK_GAP 秒重新抓帧判断。
    ★F395（2026-12-23 老板「能找到月卡模板就加上，能识别还是要识别的」）：在上面这步
    之前先跑一次月卡模板匹配，认得出来就在日志里明确写「月卡/订阅弹层」并记一次数，
    认不出来就照旧写「未进 3D 世界」。动作完全相同（都是点下方空白关掉这一层），因为
    月卡页本身就是「点击任意处关闭」——识别只为了说清楚现在到底卡在哪一层，不多点也不乱点。
    超过 tries 次或 wait 秒仍没识别到 3D 世界 → 返回 False，绝不带着 2D 层去扫图。

    返回 (ok, msg)。ok=True 表示已确认站在 3D 世界里。
    """
    try:
        import cv2  # noqa: F401
    except Exception as e:
        return True, "缺 cv2，跳过 3D 就绪确认（不阻断主链）：%s" % e

    clicks = 0
    monthly_seen = 0                       # ★F395：认到月卡层的次数（只用于日志/回报）
    monthly_note_last = ""
    pb_streak = 0                          # ★F398：连续识别到「下方进度条」的帧数
    pb_bonus = 0.0                         # ★F398：更新识别后的额外等待额度
    pb_t0 = 0.0
    pb_gone_logged = False                 # 「进度条消失」只记一次，避免刷屏
    upd_clicks = 0                         # ★F401：更新确认弹窗「确定」已点次数
    # ★F402：更新界面（「更新中」+ 下方进度滑块）等待状态
    upd_st = {"streak": 0, "bonus": 0.0, "t0": 0.0, "gone": False, "appear_t0": 0.0}
    try:
        _acfg = load_cfg()
        monthly_on = bool(_acfg.get("monthly_detect", True))
        monthly_thr = float(_acfg.get("monthly_thr") or MONTHLY_THR)
        update_on = bool(_acfg.get("update_detect", True))
        update_wait = float(_acfg.get("update_wait") or UPDATE_WAIT)
    except Exception:
        monthly_on = True
        monthly_thr = MONTHLY_THR
        update_on = True
        update_wait = UPDATE_WAIT
    t0 = time.time()
    last_note = 0.0
    last_click = 0.0
    while time.time() - t0 < (wait + pb_bonus + float(upd_st.get("bonus") or 0.0)):
        # ★F398：F10 一旦按下，这里立刻收手（不再点、不再等满 180s）
        if stop_requested():
            return False, "被 F10 叫停（已点画面 %d 次，未完成 3D 就绪确认）" % clicks
        h = find_game_hwnd()
        if not h:
            return False, "游戏窗口不见了"
        frame, size, org = _grab_client()
        if frame is None:
            time.sleep(2.0)
            continue
        # ★F401：更新确认弹窗要在 3D 世界判断之前先点掉。不点的话下面「没识别到 3D 就点
        # 下方空白」的点击全打在弹窗遮罩上（弹窗要的是按钮，不是空白），ANYCLICK_TRIES
        # 15 次点满直接 FAIL —— 照样进不去游戏。
        if update_on:
            u_hit, u_sc, u_x, u_y = _upd_confirm_hit(frame)
            if u_hit:
                if upd_clicks >= UPD_CLICK_MAX:
                    if time.time() - last_note > 15:
                        last_note = time.time()
                        log("更新确认弹窗仍在（确定得分 %.3f）但已点满 %d 次：不再连点，仅继续等"
                            % (u_sc, upd_clicks), logf)
                    _sleep(4.0, logf=logf)
                    continue
                if not _foreground(h, logf=logf):
                    if time.time() - last_note > 15:
                        last_note = time.time()
                        log("识别到更新弹窗「确定」但窗口不在前台，跳过点击（绝不盲点）", logf)
                    time.sleep(2.0)
                    continue
                frame2, size2, org2 = _grab_client()
                if frame2 is None:
                    time.sleep(2.0)
                    continue
                u_hit2, u_sc2, u_x2, u_y2 = _upd_confirm_hit(frame2)
                if not u_hit2:
                    continue
                cw2, ch2 = size2
                if not (0 <= u_x2 < cw2 and 0 <= u_y2 < ch2):
                    return False, "更新弹窗「确定」匹配点越出客户区，拒绝点击"
                upd_clicks += 1
                _sx, _sy = org2[0] + int(u_x2), org2[1] + int(u_y2)
                _mouse_click(_sx, _sy)
                # ★F402：点完「确定」后界面会切到更新页，这 30s 内不点任何按钮
                upd_st["appear_t0"] = time.time()
                log("★识别到更新确认弹窗（需更新游戏资源），第 %d 次点击「确定」屏幕坐标 (%d,%d)，"
                    "得分 %.3f，等 %.0fs 复核" % (upd_clicks, _sx, _sy, u_sc2, UPD_GAP), logf)
                _sleep(UPD_GAP, logf=logf)
                continue

        # ★F402：更新界面（「更新中」+ 下方进度滑块）在 3D 判断之前先拦。更新期间只等
        # 不点；消失那一帧会顺手看小地图圆环，日志直接说清「更新结束、已进 3D」还是
        # 「还没回来」。旧口径要靠下方进度条，实测更新帧亮段只有 113~126px，认不出来。
        u_act, u_note, last_note = _update_watch(upd_st, frame, update_on, update_wait,
                                                 last_note, logf, stage="world")
        if u_act == "timeout":
            return False, u_note
        if u_act == "wait":
            _sleep(3.0, logf=logf)
            continue

        ready, note = _world_ready(frame)
        if ready:
            _tail = ("，其间识别到月卡/订阅弹层 %d 次（每次都是点击关闭）" % monthly_seen
                     if monthly_seen else "")
            if clicks:
                log("已识别到 3D 世界界面（%s，点过 %d 次画面%s），放行主链"
                    % (note, clicks, _tail), logf)
            else:
                log("已识别到 3D 世界界面（%s%s），无需点击" % (note, _tail), logf)
            return True, "3D 世界已就绪（%s%s）" % (note, _tail)

        # ★F398（老板「加个更新识别，就是这个界面下方有进度条」）：更新界面点它没用，
        # 只能等。连续 PB_STREAK 帧都认到才采信（单帧噪声不算），等待额度翻倍放宽。
        if update_on:
            pb_hit, pb_note = _progress_bar(frame)
            pb_streak = pb_streak + 1 if pb_hit else 0
            if pb_streak >= PB_STREAK:
                if not pb_bonus:
                    pb_bonus = update_wait
                    pb_t0 = time.time()
                    log("识别到更新界面（%s）：疑似在下更新/资源，先不点，最多等 %ds"
                        % (pb_note, int(update_wait)), logf)
                elif time.time() - pb_t0 > update_wait:
                    return False, ("更新界面等了 %.0fs 仍在（%s），不放行主链"
                                   % (time.time() - pb_t0, pb_note))
                elif time.time() - last_note > 20:
                    last_note = time.time()
                    log("更新中（%s，已等 %ds / 上限 %ds），更新完再点"
                        % (pb_note, int(time.time() - pb_t0), int(update_wait)), logf)
                time.sleep(2.0)
                continue
            elif pb_streak == 0 and pb_bonus and not pb_gone_logged:
                pb_gone_logged = True
                log("下方进度条已消失（%s），更新应该结束了，继续推进" % pb_note, logf)

        # ★F395：先看一眼是不是月卡层（认得出就按月卡记账，动作仍是点一下关掉）。
        # 这里只做判定给日志用，不累加计数 —— 真正的计数放在「点下去」那一刻，
        # 免得同一层被抓两帧就记成两遍月卡。
        m_hit, m_s, m_name, m_x, m_y = (False, 0.0, "", 0, 0)
        if monthly_on:
            m_hit, m_s, m_name, m_x, m_y = _monthly_hit(frame, monthly_thr)
        try:
            mean = float(frame.mean())
        except Exception:
            mean = 255.0
        if mean < LOAD_DARK_MEAN:
            if time.time() - last_note > 15:
                last_note = time.time()
                log("加载黑屏中（均值 %.1f，已等 %ds），等画面出来再点"
                    % (mean, int(time.time() - t0)), logf)
            _sleep(3.0, logf=logf)
            continue
        if clicks >= tries:
            return False, "点了 %d 次画面仍未进 3D 世界（%s）" % (tries, note)
        if time.time() - last_click < ANYCLICK_GAP:
            time.sleep(1.0)
            continue
        if not _foreground(h, logf=logf):
            if time.time() - last_note > 15:
                last_note = time.time()
                log("窗口不在前台，跳过「点画面」（绝不抢键鼠）", logf)
            time.sleep(2.0)
            continue
        frame, size, org = _grab_client()
        if frame is None:
            time.sleep(2.0)
            continue
        ready, note = _world_ready(frame)
        if ready:
            _tail = ("，其间识别到月卡/订阅弹层 %d 次（每次都是点击关闭）" % monthly_seen
                     if monthly_seen else "")
            return True, "3D 世界已就绪（%s%s）" % (note, _tail)
        # 点之前再认一次（这一帧就是要动手的那一帧），认得出来才记「月卡 1 次」
        m2_hit, m2_s, m2_name, m2_x, m2_y = (False, 0.0, "", 0, 0)
        if monthly_on:
            m2_hit, m2_s, m2_name, m2_x, m2_y = _monthly_hit(frame, monthly_thr)
            if m2_hit:
                monthly_seen += 1
                monthly_note_last = "%s 命中 %.1f%%" % (m2_name, m2_s * 100.0)
        cw, ch = size
        # ★F397：落点按已点次数轮换（第 1 次 = 正下方空白），不再死点画面中心。
        _rel = ANYCLICK_SAFE[clicks % len(ANYCLICK_SAFE)]
        cx = int(cw * _rel[0])
        cy = int(ch * _rel[1])
        clicks += 1
        _mouse_click(org[0] + cx, org[1] + cy)
        last_click = time.time()
        if m2_hit:
            log("识别到月卡/订阅弹层（%s @%d,%d），第 %d/%d 次点击下方空白 (%d,%d) 关闭"
                % (monthly_note_last, org[0] + m2_x, org[1] + m2_y,
                   clicks, tries, org[0] + cx, org[1] + cy), logf)
        else:
            log("未进 3D 世界（%s），第 %d/%d 次点击下方空白 (%d,%d) 关闭弹层"
                % (note, clicks, tries, org[0] + cx, org[1] + cy), logf)
        _sleep(ANYCLICK_GAP, logf=logf)

    return False, "%.0fs 内没识别到 3D 世界界面（共点画面 %d 次%s），不放行主链" % (
        wait, clicks,
        "，其中月卡层 %d 次" % monthly_seen if monthly_seen else "")


# ---------------------------------------------------------------- 关游戏
POLITE_CLOSE_WAIT = 3.0       # ★F391：WM_CLOSE 只给这么久，没退立刻强杀（别等弹框）


def _polite_close(hwnd, wait=POLITE_CLOSE_WAIT):
    """先发 WM_CLOSE 让游戏自己退（比强杀体面），返回是否已退出。"""
    u = ctypes.windll.user32
    try:
        u.PostMessageW(int(hwnd), 0x0010, 0, 0)      # WM_CLOSE
    except Exception:
        return False
    t0 = time.time()
    while time.time() - t0 < wait:
        if not game_running():
            return True
        time.sleep(0.3)
    return False


def _taskkill_tree(exe, logf=None):
    """taskkill /F /T 强杀整棵进程树。返回 True=命令执行成功（退出码 0）。

    ★F391：Unity 游戏的「确认退出」框、Electron 启动器的退出确认框，都会让
    WM_CLOSE / terminate() 停在弹框上等人点确定。强杀进程树不会再产生任何弹框。
    """
    try:
        r = subprocess.call(["taskkill", "/F", "/T", "/IM", exe],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return r == 0
    except Exception as e:
        log("taskkill %s 失败：%r" % (exe, e), logf)
        return False


def _kill_pid_tree(pid, logf=None):
    """按 PID 强杀进程树（比按镜像名更精准，不会误杀同名的别家启动器）。"""
    try:
        r = subprocess.call(["taskkill", "/F", "/T", "/PID", str(int(pid))],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return r == 0
    except Exception as e:
        log("taskkill /PID %s 失败：%r" % (pid, e), logf)
        return False


def close_game(close_launcher=True, logf=None, wait=12.0,
               polite_wait=POLITE_CLOSE_WAIT):
    """扫完关游戏：WM_CLOSE 短等 → 没退立刻强杀进程树 → 校验。

    ★F391（2026-12-23 老板）：「自动关闭游戏会弹出框框，需要手动点确定才能关闭」。
    病根有两个，都在「等」上：
      ① 游戏收到 WM_CLOSE 会先弹出自己的「确认退出」框，进程没退，旧逻辑要等满 6s
         才兜底强杀，这 6s 里就是老板看到的一直挂着的弹框；
      ② 启动器（Electron）用 p.terminate() 只关渲染进程，同样会留下退出确认框。
    修法：WM_CLOSE 只给 polite_wait(3s) 的机会（退了算体面），没退就直接
    taskkill /F /T 强杀进程树；启动器同样走 taskkill /F /T /PID（按 exe 路径
    精确定位，避免误杀别家 launcher.exe）。全程不点任何按钮、不抢键鼠。
    """
    killed = []
    how = []
    h0 = find_game_hwnd()
    polite = bool(h0) and _polite_close(h0, wait=polite_wait)
    if polite:
        log("游戏已响应关闭请求（WM_CLOSE）自行退出", logf)
        how.append("优雅关闭")
    elif game_running():
        log("WM_CLOSE 后 %.0fs 仍未退出（多半是游戏的「确认退出」框挂着）→ 改强杀进程树"
            % polite_wait, logf)
    else:
        how.append("游戏本来就没在跑")

    # 强杀游戏（按镜像名整棵树；进程还没退干净时这条才有实际动作）
    if game_running() and not polite:
        if _taskkill_tree(GAME_EXE, logf):
            how.append("强杀 %s(/T)" % GAME_EXE)
        else:
            for p in (_ps_iter() or []):
                try:
                    if (p.info.get("name") or "").lower() == GAME_EXE.lower():
                        p.kill()
                        how.append("kill %s(%s)" % (p.info.get("name"), p.info.get("pid")))
                except Exception:
                    continue

    # 关启动器：按 exe 路径精确定位后强杀进程树（关不掉不算失败）
    if close_launcher:
        for p in (_ps_iter() or []):
            try:
                nm = (p.info.get("name") or "").lower()
                exe = p.info.get("exe") or ""
                pid = p.info.get("pid")
                if nm == "launcher.exe" and "azurpromilia" in exe.lower():
                    if _kill_pid_tree(pid, logf):
                        how.append("强杀 launcher(%s)" % pid)
                    else:
                        p.terminate()
                        how.append("terminate launcher(%s)" % pid)
            except Exception:
                continue
        if launcher_running():
            _taskkill_tree("launcher.exe", logf)

    if not how:
        how.append("无动作（进程本来就不在）")
    log("关闭游戏：%s" % "、".join(how), logf)

    t0 = time.time()
    while time.time() - t0 < wait and game_running():
        time.sleep(0.5)
    ok = not game_running()
    if ok:
        log("已确认游戏进程退出", logf)
        if close_launcher and launcher_running():
            log("启动器仍在跑（按口径不算失败）", logf)
        return True, "已关闭游戏（%s）" % "、".join(how)
    log("强杀后仍在跑，可能权限不足或有守护进程", logf)
    return False, "强杀后游戏仍在运行（进程可能受保护）"


# ---------------------------------------------------------------- 主流程
def _prepare_once(cfg, logf=None):
    """单次「确保游戏在前台登录界面」尝试（F398 把原 prepare_game 主体原样搬进来）。

    返回 (ok, msg)。ok=True 表示可以开扫了。
    """
    log("=== 定时扫图：准备游戏 ===", logf)
    h = find_game_hwnd()
    if not h:
        if not game_running():
            # 启动器若被老板手动开着（没调试端口），CDP 点不了按钮：
            # 先试直连，连不上就温和关掉再带端口重启（老板：能关就关）。
            if launcher_running():
                if _cdp_pages(int(cfg.get("debug_port") or DEBUG_PORT)):
                    log("沿用已在运行的启动器（带调试端口）", logf)
                else:
                    log("启动器在运行但没调试端口，温和关闭后带端口重启", logf)
                    close_launcher_proc(logf)
                    time.sleep(2.0)
            if not launcher_running():
                ok, info = launch_game(logf)
                if not ok:
                    return False, info
            ok2, msg2 = click_launcher_start(logf)
            log("点「启动游戏」结果：%s / %s" % ("OK" if ok2 else "FAIL", msg2), logf)
            if not ok2:
                return False, msg2
        h = wait_game_window(BOOT_WAIT, logf)
        if not h and game_running():
            # ★F449：超点时游戏进程还在 → 不是崩溃，加时再等一轮（只加一次）
            log("窗口 %.0fs 内没认到，但 %s 进程还在：加时 %.0fs 再等一轮"
                % (BOOT_WAIT, GAME_EXE, BOOT_WAIT_EXTRA), logf)
            h = wait_game_window(BOOT_WAIT_EXTRA, logf)
        if not h and game_running():
            # ★F450（2026-12-25 老板「失败不终局，可以加上这个」）：
            # 加时那一轮也没认到、但游戏进程还在 → 不判死、不强杀，转「守望窗口」：
            # 每 5s 认一次，进程消失才收手，窗口一出现就照常往下点开始旅程 + 点月卡层。
            # 隔壁机 17:23 / 17:26 两轮就是死在这一步（强杀把正在走的更新打断，永远进不去）。
            try:
                _wmax = float(cfg.get("watch_max") or WATCH_MAX)
            except Exception:
                _wmax = WATCH_MAX
            log("加时 %.0fs 后仍未认到窗口，但 %s 进程还在 → 转守望模式"
                "（最多 %.0f 分钟；进程在就一直等，不判失败、不强杀进程）"
                % (BOOT_WAIT_EXTRA, GAME_EXE, _wmax / 60.0), logf)
            h = watch_game_window(_wmax, logf)
        if not h:
            return False, ("启动游戏超时（%.0fs + 加时 %.0fs + 守望 %.0f 分钟内没等到 %s 窗口）"
                           % (BOOT_WAIT, BOOT_WAIT_EXTRA, WATCH_MAX / 60.0, GAME_TITLE))
        time.sleep(LOGIN_SETTLE)
    else:
        log("游戏已在运行，沿用现有窗口", logf)
        time.sleep(2.0)

    if cfg.get("click_start", True):
        ok, msg = click_start_journey(logf)
        log("进游戏结果：%s / %s" % ("OK" if ok else "FAIL", msg), logf)
        if not ok:
            return False, msg
    else:
        log("按配置跳过「开始旅程」点击", logf)

    # ★F394：点完「开始旅程」之后还要过一层 2D 界面 —— 每天凌晨 4 点后的月卡画面、
    # 公告/弹窗都盖在 3D 世界前面，不点就永远进不去（有些账户没有月卡，所以不能
    # 按「一定有几张」硬编码次数）。这里统一成一句：**没识别到 3D 世界就点一下画面**。
    # 识别依据 = 左上小地图圆环存在（3D 世界独有，不依赖月卡素材）。
    if cfg.get("click_any", True):
        ok3, msg3 = click_any_until_world(logf)
        log("3D 世界就绪：%s / %s" % ("OK" if ok3 else "FAIL", msg3), logf)
        if not ok3:
            return False, msg3
    else:
        log("按配置跳过「3D 就绪前点画面」", logf)

    time.sleep(2.0)          # 进场加载，再交给扫图主链
    return True, "游戏已就绪"


def _rescue_probe(sec=None, logf=None):
    """★F403：启动失败后的「现场确认」——先看清现场，再决定要不要重启。

    老逻辑（F398）因为认不出更新界面，只能启动失败就死等 10 分钟赌它在更新，然后关游戏
    重启。F402 已经能认「更新中」界面了，所以这里改成连抓几帧直接判：

      ("ready",  note) —— 已经是登录页「开始旅程」或 3D 世界：启动链只是慢了一拍，直接放行，
                          一次都不重启；
      ("update", note) —— 认出「更新中」界面（连 UPD_PANEL_STREAK 帧）：正在下更新/资源，
                          不关游戏、不重启，交给 _wait_update_done() 原地等它下完；
      ("unknown",note) —— 等满 sec 秒仍认不出任何已知界面（黑屏/卡死/怪界面）：**这才是该重启的**；
      ("waiting",note) —— ★F450：一帧都没抓到、但游戏进程还在（窗口还没出来）：不重启、
                          不强杀，交给 watch_game_window() 继续守望；
      ("stop",   note) —— F10 叫停，什么都不做。

    只读画面、只抓帧，不点、不抢键鼠。
    """
    if sec is None:
        sec = RESCUE_CONFIRM
    t0 = time.time()
    streak = 0
    note = "还没抓到画面"
    while True:
        if stop_requested():
            return "stop", "现场确认被 F10 叫停（已 %.0fs，%s）" % (time.time() - t0, note)
        frame = None
        try:
            frame, _size, _org = _grab_client()
        except Exception as e:
            note = "抓帧异常：%s" % e
        if frame is not None:
            hit, une = _update_screen(frame)
            if hit:
                streak += 1
                note = une
                if streak >= UPD_PANEL_STREAK:
                    return "update", une
            else:
                streak = 0
                w_ok, w_note = False, ""
                try:
                    w_ok, w_note = _world_ready(frame)
                except Exception as e:
                    w_note = "3D 判定异常：%s" % e
                if w_ok:
                    return "ready", "已进 3D 世界（%s）" % w_note
                try:
                    s_sc, _sx, _sy = _match_start(frame)
                except Exception:
                    s_sc = 0.0
                if s_sc >= MATCH_THR_LOOSE:
                    return "ready", "登录页「开始旅程」已就绪（%.3f）" % s_sc
                note = "%s；开始旅程 %.3f；3D 未识别" % (une, s_sc)
        if time.time() - t0 >= sec:
            # ★F450（老板「失败不终局」）：「一帧都没抓到」≠ 界面卡死。
            # 窗口还没出来时 _grab_client() 必然抓不到帧，旧逻辑会直接判 unknown 去关游戏重启，
            # 把隔壁机正在走的更新/加载打断，于是永远进不去。进程还在就返回 waiting，
            # 交给上层守望窗口，不重启、不强杀。
            if note == "还没抓到画面" and game_running():
                return "waiting", ("等满 %.0fs 一帧都没抓到，但 %s 进程还在（窗口未出）"
                                   % (sec, GAME_EXE))
            return "unknown", note
        if not _sleep(min(RESCUE_CONFIRM_GAP,
                          max(0.5, sec - (time.time() - t0))), logf=logf):
            return "stop", "现场确认被 F10 叫停：%s" % note


def _frame_sig(frame):
    """★F404：抓一帧的「画面指纹」——每 8 像素取一点的灰度图，用来判画面在不在动。

    只用于「进度滑块取不到时」兜底判断更新是不是还活着（下载中百分比数字会跳），
    降采样是为了便宜：真机帧 1600x900 → 200x113，单帧 diff 开销可以忽略。
    """
    try:
        import cv2
        import numpy as np
    except Exception:
        return None
    try:
        if frame is None or getattr(frame, "ndim", 0) < 2:
            return None
        small = frame[::8, ::8]
        if small.ndim == 3:
            small = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        return small.astype(np.int16)
    except Exception:
        return None


def _wait_update_done(sec=None, logf=None, every=60.0, stall=None, hard=None):
    """★F403 认出「更新中」后原地等更新下完；★F404 改成「按进度续期」，不再死等墙钟。

    老板 2026-12-24 原话：「等满 600 秒仍未下完 → 本轮放弃，不重启，然后干嘛？600 秒过去后，
    怎么办？有可能更新太长，假设更新了 800 秒」——所以「到点」的判据从墙钟改成**进度有没有在动**：
      · 进度在推进（滑块右移，或滑块取不到时画面还在变）→ 一直等，等到达硬顶为止；
      · 连续 stall 秒一动不动 → 判「下载卡死」，返回 "stalled"，由调用方按「认不出界面」同类
        处理（关游戏重启，客户端自己续传），比干等一小时更实在；
      · 总时长到 hard 才返回 "timeout"（本轮放弃）。

    返回（四态字符串，★F404 起不再是 True/False）：
      "done"    —— 更新界面已消失（下完了），调用方重跑一次进游戏链；
      "stalled" —— 进度连续 stall 秒没推进，判卡死，调用方可关游戏重启；
      "timeout" —— 等满硬顶 hard 仍在更新，本轮放弃；
      "stop"    —— F10 叫停。
    """
    if sec is None:
        sec = RESCUE_WAIT
    if stall is None:
        stall = UPD_STALL_SEC
    if hard is None:
        hard = UPD_HARD_MAX
    try:
        stall = max(30.0, float(stall))
    except Exception:
        stall = UPD_STALL_SEC
    try:
        hard = max(float(sec), float(hard))
    except Exception:
        hard = max(float(sec or RESCUE_WAIT), UPD_HARD_MAX)
    t0 = time.time()
    t_act = t0                 # 最后一次「进度/画面在动」的时刻
    last = 0.0                 # 上次打日志的时刻
    base_pct = None            # 进度基线：只有相对基线涨够 UPD_MOVE_PCT 才算「在动」
    last_pct = None            # 上一帧读到的进度（只用来发现「进度条被重置」）
    prev_sig = None            # 上次画面指纹
    calm = 0                   # 连续「认不出更新界面」的帧数
    pct_note = "进度未知"
    while True:
        if stop_requested():
            log("等更新被 F10 叫停（已等 %ds）" % int(time.time() - t0), logf)
            return "stop"
        hit, pct, note = True, None, "抓不到客户区帧"
        sig = None
        try:
            frame, _size, _org = _grab_client()
            if frame is not None:
                hit, pct, note = _update_progress(frame)
                if hit:
                    sig = _frame_sig(frame)
        except Exception as e:
            note = "抓帧异常：%s" % e
        now = time.time()
        if hit:
            calm = 0
            moved = False
            if pct is not None:
                # 进度滑块可用：只信滑块（位置是量化的，不受「更新中」动画干扰）。
                # ★注意用「累积基线」而不是「和上一帧比」——慢速下载每帧只涨 0.05%，
                #   跟上一帧比会永远达不到阈值，被误判成卡死（离线打桩用例 4 抓出来的）。
                pct_note = "约 %.1f%%" % pct
                if base_pct is None:
                    base_pct = pct
                    moved = True                      # 第一次读到进度，算活着
                elif pct >= base_pct + UPD_MOVE_PCT:
                    base_pct = pct
                    moved = True
                elif last_pct is not None and pct < last_pct - 5.0:
                    base_pct = pct                    # 进度条被重置（二次更新）也算在动
                    moved = True
                last_pct = pct
            else:
                # 滑块没定位到：只能退回看画面指纹有没有变化（下载中的百分比数字会跳）。
                # 这一段只可能「多判活」不会「多判死」：画面在动就不判卡死，画面完全静止才交给
                # 停滞阈值；指纹都算不出来时按活处理，宁可多等也不误重启。
                if sig is None or prev_sig is None:
                    moved = True
                else:
                    try:
                        import numpy as np
                        if float(np.mean(np.abs(sig - prev_sig))) >= UPD_MOVE_PIX:
                            moved = True
                    except Exception:
                        moved = True
                if sig is not None:
                    prev_sig = sig
            if moved:
                t_act = now
        else:
            prev_sig = None
            calm += 1
            if calm >= UPD_PANEL_STREAK:
                log("更新界面已消失（%s，已等 %ds）→ 更新下完"
                    % (note, int(now - t0)), logf)
                return "done"
            t_act = now            # 正在切界面的那一两帧不算「卡死」
        idle = now - t_act
        spent = now - t0
        # 进度已经顶到 97% 以上时，多半进的是「下载完 → 校验/安装」阶段，进度条本来就不动，
        # 这时候停滞阈值放宽 UPD_TOP_STALL_MUL 倍，免得把正常安装判成卡死重启。
        stall_use = stall
        try:
            if base_pct is not None and base_pct >= UPD_TOP_PCT:
                stall_use = stall * UPD_TOP_STALL_MUL
        except Exception:
            stall_use = stall
        if idle >= stall_use:
            log("等更新：进度已 %.0fs 没推进（%s，%s，已等 %ds）→ 判为下载卡死，按「认不出界面」处理"
                % (idle, pct_note, note, int(spent)), logf)
            return "stalled"
        if spent > hard:
            log("等更新到了硬顶：%ds（上限 %ds）仍在更新（%s，%s）→ 本轮放弃"
                % (int(spent), int(hard), pct_note, note), logf)
            return "timeout"
        if now - last >= every:
            last = now
            log("救场等更新中（%s，%s，已等 %ds / 停滞 %.0fs，停 %.0fs 才判卡死）"
                % (note, pct_note, int(spent), idle, stall_use), logf)
        if not _sleep(3.0, logf=logf):
            log("等更新被 F10 叫停（已等 %ds）" % int(time.time() - t0), logf)
            return "stop"


# ---------------------------------------------------------------- F430：模板完备性预检
# ★F430（2026-12-24 老板）：「定时启动后，游戏启动，结果直接触发重启了」。
#   现场（公开版 fly_sweep\temp\auto_sweep.log）：进游戏返回「缺模板 templates\btn_start_journey.png
#   / btn_start_journey_local.png」→ 救场按 F403「认不出界面」判定 → 关游戏重启，2 轮用满。
#   根因：公开版打包清单（F427）只拷了 mapcore / data / maps / assets，漏了 templates\ 整个目录。
#   口径：模板缺失 = **安装包不完整**，不是「游戏界面认不出」；关游戏重启一万次也不会变好。
#   所以这里 fail-fast：缺进游戏必需模板就直接报错返回，一次都不重启。
TPL_REQUIRED = (
    ("btn_start_journey.png / btn_start_journey_local.png", (TPL_START, TPL_START_LOCAL), True),
    ("age_rating.png", (TPL_AGE,), False),
    ("upd_confirm.png", (TPL_UPD_CONFIRM,), False),
    ("upd_doing.png", (TPL_UPD_PANEL,), False),
)


def tpl_precheck(logf=None):
    """进游戏前检查 templates\\ 是否齐全。

    返回 (ok, msg)。ok=False 只由「进游戏必需模板缺失」触发（开始旅程按钮两张都缺）；
    其余（年龄分级旁证 / 更新识别）缺了只记警告，不拦流程。
    """
    hard = []
    soft = []
    for name, paths, required in TPL_REQUIRED:
        if any(os.path.isfile(p) for p in paths):
            continue
        (hard if required else soft).append(name)
    if soft:
        log("[warn] 模板不全（不拦进游戏，但对应识别会降级）：%s" % "、".join(soft), logf)
    if hard:
        msg = ("安装包不完整：缺模板 templates\\%s（templates 目录应随包发布；"
               "缺它无法识别登录页「开始旅程」，重启游戏也修不了）" % "、".join(hard))
        log("[错误] " + msg, logf)
        return False, msg
    return True, "模板齐全"


def prepare_game(logf=None):
    """定时链路第一步：确保游戏在前台登录界面（含 ★F398 救场 / ★F403 改判据）。

    ★F403（2026-12-24 老板）：「我们之前无法确定更新，所以有 2 次十分钟的死板重启，修正这个。
      现在能识别更新了，重启条件就改成无法识别、扫图失败，重启。」

    F398 的老语义（已废）：启动失败 → 死等 10 分钟赌它在更新 → 关游戏重启，最多 2 轮。
    那段盲等的唯一理由是当时认不出更新界面。F402 能认「更新中」以后，盲等 10 分钟纯属白耗，
    现在改成先看现场：

      ① 第一次尝试失败后，**只有游戏进程还在跑**才有救场意义（进程都没了，重启也是从头
         拉起，交给下一轮定时/人工更稳）；
      ② 现场确认（_rescue_probe，默认 20s）：
           · 认得出「更新中」界面 → **不关游戏、不重启**，原地等更新下完（_wait_update_done），
             下完后不关游戏直接重跑一次进游戏链；
           · 认出已是登录页/3D 世界 → 说明只是慢了一拍，直接放行，一次都不重启；
           · 认不出任何界面 → **这才是关游戏重启的条件**（黑屏/卡死/怪界面）；
      ③ 关游戏口径同 F391：WM_CLOSE 3s 不到位直接强杀进程树，不点弹框、不抢键鼠，
         等 RESCUE_AFTER_CLOSE 秒再完整重跑一次启动链；
      ④ ★F404（老板：「600 秒过去后怎么办？有可能更新了 800 秒」）：等更新**不再按墙钟放弃**，
         改成按进度判活 —— 进度在推进就一直等；进度停滞 upd_stall(180s) 不动才算「下载卡死」，
         那时才按「认不出」同类处理去关游戏重启（客户端自己续传）；只有总时长到硬顶
         upd_hard_max(3600s) 才放弃本轮。update_wait / rescue_wait 的老字段仍然读，作为等待基数；
      ⑤ 「认不出界面」的重启最多 rescue_tries(2) 轮；更新下完后的重跑最多 RESCUE_REGRAB(1) 次；
         更新中（进度在动）永远不重启（重启只会把下载打断重来）；
      ⑥ 「当天已成功进入过游戏」→ 救场整体不生效（记在 temp\auto_enter_ok.json）；
      ⑦ 全程每拍看 stop_requested()，F10 一按立刻收手。

    返回 (ok, msg)。ok=True 表示可以开扫了。
    """
    cfg = load_cfg()
    begin_run(logf)
    # ★F430：安装包完整性先过一遍 —— 缺模板直接报错退出，不进救场、不重启游戏
    _tok, _tmsg = tpl_precheck(logf)
    if not _tok:
        return False, _tmsg + "（按 F430 口径不做重启救场）"
    ok, msg = _prepare_once(cfg, logf)
    if ok:
        mark_entered(logf, "定时启动一次成功")
        return True, msg
    if stop_requested():
        return False, "已被 F10 叫停：%s" % msg

    # ---------------------------------------------------------------- 救场（F398 → F403 改判据）
    try:
        rescue_on = bool(cfg.get("rescue_on", True))
        rescue_wait = float(cfg.get("rescue_wait") or RESCUE_WAIT)
        rescue_tries = int(cfg.get("rescue_tries") or RESCUE_TRIES)
        rescue_confirm = float(cfg.get("rescue_confirm") or RESCUE_CONFIRM)
        # ★F404：等更新按「进度在不在动」判，不再按墙钟一刀切
        upd_stall = float(cfg.get("upd_stall") or UPD_STALL_SEC)
        upd_hard = float(cfg.get("upd_hard_max") or UPD_HARD_MAX)
    except Exception:
        rescue_on, rescue_wait, rescue_tries = True, RESCUE_WAIT, RESCUE_TRIES
        rescue_confirm = RESCUE_CONFIRM
        upd_stall, upd_hard = UPD_STALL_SEC, UPD_HARD_MAX
    if not rescue_on:
        return False, msg + "（救场按配置关闭）"
    if entered_today():
        log("今天是已经成功进过游戏的，按老板口径「重启救场不生效」，不再关游戏折腾", logf)
        return False, msg + "（今天已成功进过一次游戏，重启救场按口径不生效）"

    last_msg = msg
    rounds = max(1, rescue_tries)
    restarts = 0      # 已按「认不出界面」关游戏重启的次数（受 rescue_tries 限制）
    regrabs = 0       # 更新下完后重跑进游戏链的次数（受 RESCUE_REGRAB 限制）
    while True:
        if stop_requested():
            return False, "已被 F10 叫停（救场未开始）：%s" % last_msg
        if not game_running():
            log("启动失败但游戏进程已不在，没有可重启的现场，结束（交给下一轮定时或人工）", logf)
            return False, last_msg + "（游戏进程已退出，无可重启现场）"
        log("=== 启动失败救场：先看现场（认得出更新就原地等、不重启；认不出才关游戏重启，"
            "已重启 %d/%d 次）===" % (restarts, rounds), logf)
        act, note = _rescue_probe(rescue_confirm, logf)
        if act == "stop":
            return False, "救场现场确认被 F10 叫停：%s" % last_msg
        if act == "ready":
            log("救场现场确认：%s → 其实已经就绪，直接放行，不重启" % note, logf)
            mark_entered(logf, "救场现场确认时游戏已就绪（未重启）")
            return True, "（救场现场确认已就绪，未重启）%s" % note
        if act == "waiting":
            # ★F450（老板「失败不终局」）：认不出界面只是「窗口还没出来」，进程还在就继续守，
            # 不关游戏、不重启、不打断更新。窗口一出现立刻重跑一次进游戏链。
            try:
                _wmax = float(cfg.get("watch_max") or WATCH_MAX)
            except Exception:
                _wmax = WATCH_MAX
            log("救场现场确认：%s → 不重启、不强杀，转守望窗口（最多 %.0f 分钟）"
                % (note, _wmax / 60.0), logf)
            hw = watch_game_window(_wmax, logf)
            if hw:
                log("守望期间游戏窗口出现（hwnd=%s）→ 立刻重跑一次进游戏链" % hw, logf)
                ok2, msg2 = _prepare_once(cfg, logf)
                last_msg = msg2
                if ok2:
                    mark_entered(logf, "守望到窗口后进游戏成功")
                    log("守望到窗口后进入游戏成功", logf)
                    return True, "（守望到窗口后进入）%s" % msg2
                log("守望到窗口后仍未进入：%s（下一轮重新看现场）" % msg2, logf)
                continue
            log("守望 %.0f 分钟内窗口始终没出现（或进程已退出）→ 按原口径继续判"
                % (_wmax / 60.0), logf)
            last_msg = last_msg + "（已守望 %.0f 分钟，窗口仍未出现）" % (_wmax / 60.0)
            act = "unknown"
        if act == "update":
            log("救场现场确认：认得出更新界面（%s）→ 不关游戏、不重启，原地等更新下完"
                "（★F404：进度在动就一直等，停滞 %.0fs 才算卡死，硬顶 %.0f 分钟）"
                % (note, upd_stall, upd_hard / 60.0), logf)
            if regrabs >= RESCUE_REGRAB:
                log("已经等过一整轮更新并重跑过 %d 次仍在更新，本轮放弃（不重启，避免打断下载）"
                    % RESCUE_REGRAB, logf)
                return False, ("游戏仍在更新（%s），已等到更新下完并重跑 %d 次仍未进入，本轮放弃不重启"
                               % (note, RESCUE_REGRAB))
            res = _wait_update_done(rescue_wait, logf, stall=upd_stall, hard=upd_hard)
            if res == "done":
                regrabs += 1
                log("更新下完了，不关游戏，直接重跑一次进游戏链（第 %d/%d 次）"
                    % (regrabs, RESCUE_REGRAB), logf)
                ok2, msg2 = _prepare_once(cfg, logf)
                last_msg = msg2
                if ok2:
                    mark_entered(logf, "更新下完后重跑进游戏成功")
                    log("更新下完后重跑进入游戏成功", logf)
                    return True, "（更新下完后重跑进入）%s" % msg2
                log("更新下完后重跑仍未进入：%s（下一轮重新看现场）" % msg2, logf)
                continue
            if res == "stop":
                return False, "等更新被 F10 叫停：%s" % last_msg
            if res == "timeout":
                # ★F404：真正到硬顶（默认 60 分钟）才放弃；中途「600 秒到点」不再放弃。
                log("更新等满硬顶 %.0f 分钟还没下完 → 认得出是更新就不重启（重启会打断下载），本轮放弃"
                    % (upd_hard / 60.0), logf)
                return False, ("游戏仍在更新（%s），已等满 %.0f 分钟硬顶；"
                               "按口径「更新中不重启」放弃本轮"
                               % (note, upd_hard / 60.0))
            # res == "stalled"：进度长时间不动 = 下载卡死，不是「在正常下」，按「认不出界面」同类处理
            log("更新进度停了 %.0fs 没推进（%s）→ 判为下载卡死，按「认不出」同类处理："
                "关游戏重启（客户端自己续传），不是「更新中重启」" % (upd_stall, note), logf)
            note = "更新进度停滞 %.0fs（原现场：%s）" % (upd_stall, note)
        # 走到这里只剩 act=="unknown"（等满现场确认仍认不出任何已知界面）→ 这才是该重启的场合；
        # ★F404：更新进度停滞（stalled）也走这里，因为那已经不是「在正常下载」了。
        if restarts >= rounds:
            log("认不出界面的重启已用满 %d 轮，不再重启" % rounds, logf)
            break
        restarts += 1
        log("救场第 %d/%d 次重启：现场认不出（%s）→ 关闭游戏窗口重启"
            "（WM_CLOSE 3s → 强杀进程树，不点弹框）" % (restarts, rounds, note), logf)
        cok, cmsg = close_game(close_launcher=False, logf=logf)
        log("救场第 %d/%d 次重启关游戏：%s / %s"
            % (restarts, rounds, "OK" if cok else "FAIL", cmsg), logf)
        if not _sleep(RESCUE_AFTER_CLOSE, logf=logf):
            return False, "救场关游戏后被 F10 叫停：%s" % last_msg
        ok2, msg2 = _prepare_once(cfg, logf)
        last_msg = msg2
        if ok2:
            mark_entered(logf, "救场第 %d 次重启后进入游戏" % restarts)
            log("救场第 %d/%d 次重启后进入游戏成功" % (restarts, rounds), logf)
            return True, "（救场第 %d 次重启后进入）%s" % (restarts, msg2)
        log("救场第 %d/%d 次重启后仍未进入：%s" % (restarts, rounds, msg2), logf)
        if stop_requested():
            return False, "已被 F10 叫停（救场第 %d 次重启失败后）：%s" % (restarts, msg2)
    return False, ("启动失败，救场 %d 次重启均未进入游戏（最后错误：%s）" % (rounds, last_msg))


def selftest():
    cfg = load_cfg()
    print("配置：", json.dumps(cfg, ensure_ascii=False))
    print("模板：", TPL_START, os.path.isfile(TPL_START))
    print("启动器：", launcher_path() or "（未找到）")
    print("调试端口：", cfg.get("debug_port") or DEBUG_PORT,
          " 启动器在跑：", launcher_running(),
          " CDP 页面数：", len(_cdp_pages(int(cfg.get("debug_port") or DEBUG_PORT)) or []))
    print("游戏进程在跑：", game_running())
    print("游戏窗口：", find_game_hwnd())
    print("月卡模板：", [(os.path.basename(p), os.path.isfile(p)) for p in TPL_MONTHLY],
          " 阈值：", cfg.get("monthly_thr", MONTHLY_THR),
          " 尺度：", len(MONTHLY_SCALES),
          " 检测开关：", cfg.get("monthly_detect"))
    # ★F398：前置轮数 / 更新识别 / 救场 / 当天台账 / 停止位
    print("窗口前置轮数：", cfg.get("fg_tries", FG_TRIES),
          " 更新识别：", cfg.get("update_detect", True),
          " 更新最长等：", cfg.get("update_wait", UPDATE_WAIT),
          "s 进度条 ROI：", UPDATE_ROI)
    print("启动失败救场（F403：看现场，不再盲等10分钟）：", cfg.get("rescue_on", True),
          " 现场确认：", cfg.get("rescue_confirm", RESCUE_CONFIRM), "s",
          " 认出更新后等更新基数：", cfg.get("rescue_wait", RESCUE_WAIT),
          "s 认不出界面才重启，上限：", cfg.get("rescue_tries", RESCUE_TRIES), "轮",
          " 当天已成功进游戏：", entered_today(), "（", ENTER_FLAG, "）")
    print("★F404 等更新按进度续期：停滞判卡死 ", cfg.get("upd_stall", UPD_STALL_SEC),
          "s，硬顶 ", cfg.get("upd_hard_max", UPD_HARD_MAX), "s（",
          round(float(cfg.get("upd_hard_max", UPD_HARD_MAX)) / 60.0, 1), " 分钟）")
    print("停止位：", "已请求停止" if stop_requested() else "无",
          " 停止标志文件：", os.path.isfile(STOP_FLAG))
    print("下次：", next_fire_desc(cfg))
    print("时间解析（只认 HH:MM，0:00~23:59；其余一律 None）：")
    for s in ("4:30", "04:30", "8:05", "4：30", "23:59", "0:00",
              "0430", "4", "24:00", "25:00", "12:60", "1:2", "-1:00", "abc", ""):
        print("  parse %-8r -> %s" % (s, parse_hhmm(s)))


if __name__ == "__main__":
    try:
        selftest()
    except Exception:
        traceback.print_exc()
