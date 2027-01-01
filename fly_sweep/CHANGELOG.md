## 2027-01-01 F474：源码已验收功能同步到公开版（F465~F472）

### 一、老板口径

「索引，现在把源码更新好的功能同步到公开版，然后检测是否有BUG」

### 二、同步范围（源码 → `_publish\蓝源扫图助手_EXE版_20261224_F434`）

| 文件 | 处理方式 | 说明 |
|---|---|---|
| `助手界面.pyw` | 源码版裁剪后合并 | 删掉源码独有 12 个开发页签方法，重新套 F455(标题v1.01/单页)/F444(1天清理)/F458(去掉尺寸提醒)/F457(认窗白名单) 补丁 |
| `fly_sweep\embed_map.py` | 覆盖 | F470 区域米数 + F472 `_eff/_effk/_better` |
| `fly_sweep\sparkle_watch.py` | 覆盖 | F472 `mm_pose()` 同帧小地图取位，`pos_src/pos_drift_m` |
| `fly_sweep\sparkle_judge.py` | 覆盖 | F469 提示音/判定链 |
| `fly_sweep\mapdata.py` | 覆盖 | F406 弗利斯城·星脉节点解禁 |
| `fly_sweep\fly_sweep.py` | 覆盖后回写公开版口径 | `TEMP_CLEAN_DAYS` 保持 **1.0** |
| `fly_sweep\mapcore\bsm\sparkle.py` | 覆盖后回写相对路径 | `DEFAULT_LOG/DEFAULT_STATE` 用 `Path(__file__).parents[2]` |
| `fly_sweep\aa_ui.py` | 覆盖后回写路径 | `AA_ASSETS` 保持 `os.path.dirname(os.path.dirname(...))`，无 `pathlib` 依赖 |
| `fly_sweep\qiwo_zone.py` | 覆盖后回写 | `MAP_JSON` 置空，不带本机调试路径 |
| `fly_sweep\tp_map.py` | 覆盖后回写 | `USER_SRC` 两条本机调试图路径已移除 |
| `fly_sweep\input_rights.py` | 覆盖后回写公开版标识 | `TASK_NAME = "蓝源扫图助手_公开版_默认启动"` |
| `fly_sweep\wgrab.py` | 覆盖后回写公开版标识 | `MUTEX_NAME = Local\fly_sweep_wgrab_v1_pub` |
| `fly_sweep\mapdata.py` / `tp_teleport.py` / `input_rights.py` | 同步 | F406/F468 传送点账 |

### 三、没动的

- `fly_sweep\assets`：源码 37 / 公开 37，完全一致。
- `fly_sweep\mapcore`、`fly_sweep\marks`：**不整盘覆盖**。公开版缺的 4238 / 3472 个文件全部是历史瓦片备份、留图、采样与运行日志，属运行产物，玩家端自建。
- 公开版专属口径（标题 v1.01、清理 1 天、单页签、认窗白名单、_pub 标识）全部保留。

### 四、检测结果

| 项 | 结果 |
|---|---|
| 备份 | `_publish\_archive\F474_pub_bak_20270101_221607`（13 个文件，改前原件） |
| 编译 | 公开版 `fly_sweep` 全量 90 个 py + `助手界面.pyw`：**0 失败** |
| 运行级导入 | 10 个核心模块（mapdata/tp_map/tp_teleport/embed_map/sparkle_judge/sparkle_watch/wgrab/input_rights/aa_ui/mapcore.bsm.sparkle）在公开版目录下 **全部导入 OK** |
| import 闭包 | 项目内模块缺失 **无** |
| 新增泄漏 | 本次同步新增本机路径/127.0.0.1 命中 **0 行** |
| JSON | 公开版全部 json 可解析，**0 失败** |
| 功能符号 | F406/F465/F468/F469/F470/F471/F472 锚点全部在位 |

### 五、修掉的 2 个同步回退（会出事的那种）

1. `input_rights.py` 计划任务名被覆盖成源码版 `蓝源扫图助手_默认启动` —— 会和源码版抢同一个计划任务，已改回 `_公开版_`。
2. `wgrab.py` 抓图互斥被覆盖成源码版 `fly_sweep_wgrab_v1` —— 公开版和源码版会抢同一把锁，已改回 `_v1_pub`。

## 2026-12-31 F472：闪光判断点换成「同帧截图 OCR 真米数 m」，落点换成「同帧小地图位置」

### 一、老板口径（原话）

「1.索引，现在保存一版本，然后以现在这个实际的截图，OCR确认的米数m数字为判断点，同时采集的小地图位置为准，这么做」

### 二、索引结论（改前先查账）

- `FEATURES.md` F464 写的是「只比 `gap_m`（闪光标记下方米数），不比图上距离」—— 括号里那句把 `gap_m` 误当成了 UI 米数；F464 的实现也确实是拿 `_lv_gap` 比较，验收表同样按 `gap_m` 出的结论。
- `gap_m` 的真实语义由 F271 定义：**该点到最近「闪光调查点」POI 的图上距离**（`embed_map._sparkle_nearest_anchor_m()`；xysg 90 个 / fls 135 个锚点，`SPARKLE_ANCHOR_M=150`）。全量账本 `gap_m` 有效 2008 条，中位 52.6m；今日 223 条中位 94.1m。**它不是老板说的 UI 图标下方那个 m。**
- F420 有距离 OCR（`ocr_dist_m` 严/松双掩码取远、`_DIST_OCR_AGREE_M=8.0`、`DIST_OCR_MIN_CONF=0.70`），但 `FLY_SPARKLE_DIST_OCR=0` + `MODE=record` → 全量 2387 条里 `dist_ocr` 有效 **0 条**，从没进过判据。
- `DEV_NOTES` F464 教训已写明「老板口径一旦落到某个量（米数），判据就只认那个量」—— 本轮就是把这条真正落实。

### 三、病象（账本 + 代码对出来的）

| 证据 | 结果 |
|---|---|
| `marks\sparkle_live.jsonl` 里 `dist_ocr` 有效条数 | **0 / 2387**（开关全关，判据里根本没有 m） |
| 玩家定位跳变脏点 | `(3348,1842)` `region=fls,tag=tpl,v=0,src=ui3d,conf_m=250.0,gap_m=149.6`，同秒 `tag=ui` 现场 `(1692,2540)`，两点相距 **1797m** |
| 另一例 | `(1290,3636)` 与真实 `(2462,2486)` 差 **501m** |
| 落点来源 | `read_pos()` → `fly_sweep._local_pos()`，代码里只过滤 `getattr(p,"stale",False)`、不查真实 age，**2s 内复用旧解当新鲜坐标**放行 |
| F464 判据实际比较量 | `_lv_gap`（即 `gap_m`），缺则 999999 —— 名义「米数最少」但尺子拿错了 |

### 四、改法

1. `sparkle_watch.py`
   - `FLY_SPARKLE_DIST_OCR` 默认改 `1`、`FLY_SPARKLE_DIST_OCR_MODE` 默认改 `apply`：读到的 m 真进判据（不再只写对照字段）。
   - 新增 `mm_pose(img, region=None)`：只认**当帧这一张整帧截图**（`detect()` 里 `grab()` 的那张内存图，不额外抓屏、不下磁盘），交 `mapcore_locate.read_frame()` 反算小地图位置；`low_conf` 或匹配分低于 `_MM_POSE_MIN_SCORE` 一律返回 `None`，`_MM_POSE_LAST` 记原因（`no_img/no_wh/no_module/no_fix/low_conf/low_score`）。
   - `live_tap()`：先用 `mm_pose()` 拿位置，拿到就覆盖 `read_pos` 的 `x/y`（`heading` 有值也一起覆盖），拿不到才退回老解；落账新增 `pos_src`（`mm`/`live`）、`pos_drift_m`（两种解相差多少米）、`mm_score` / `mm_ms` / `mm_why`。
2. `embed_map.py`
   - `_lv_ocr`：从账本收 `dist_ocr`，只收 `>0` 且（若带 `dist_conf`）`>=0.70` 的读数，读不准一律不进表。
   - `_eff(_ck)` / `_effk(_ck)` / `_better(_a, _b)`：判断米数统一入口。`_gmap`（运行期有效米数）→ `_lv_ocr`（账本 m）→ `_lv_gap`（兜底）；`_better()` 三条规则：有 m 压过只有 `gap_m`，同类量比数值小的赢，取不到按最差；持平保留先到的（与 F464 一致）。
   - `_collapse()` / 邻近代表点 / 同簇顶替 / 透明度缓存全部改走 `_better()`；`sparkle_canvas_points()` 缓存多暴露 `ocr` 原表（`v`/`gap` 结构不变）。
   - `merge_live_candidates(..., extra=None)`：合并旧候选时坐标本就改成小地图位置，现在同时覆盖写 `dist_ocr/dist_conf/dist_why/pos_src`（旧候选自带的 m 是旧位置读的，不适用）。
3. `fly_sweep.py::_mm_flash_merge()`
   - 门禁②-b 那一次 `read_distance_far()` 的读数存 `_ocr_min`（>65m 仍照旧拒绝落实标），「合并旧候选」与「新增实标」两条分支共用 `_ex` 写同帧 m（`dist_conf=1.0`、`dist_why="mm_d3"`、`pos_src="mm"`）。

**没动**：`MERGE_RADIUS_PX` / `MERGE_PX` / `SOFT_DIST` / `NEAR_SOLID_M` / `MM_FLASH_MAX_M`(65) 等阈值，检测与响铃口径，`v` / `src` 语义，F466 留档两图规格，F468 邻图回退，F470/F471 区域名，去重键（150 单位 + 48px + 300s）。

### 五、验收

| 项 | 结果 |
|---|---|
| `py_compile embed_map/fly_sweep/sparkle_watch/sparkle_shots/助手界面.pyw` | rc=0 |
| `f472_selfcheck.py` | **PASS 39 / FAIL 0** |
| 离线实测：合并旧候选 | 命中 1 条，坐标改为小地图位置 `(2040,3000)`、`v=1 src=mm`、`dist_ocr` 被同帧 m 覆盖为 12、`pos_src=mm`、原坐标留档 `x0/y0`、圈外点未动 |
| `check_funcs.py` | OK 374 / MISS 0（F464 行改「被取代」并指向 F472，F472 锚点全命中） |
| `selfcheck.py` | FAIL 0 |
| 真机 | **未做**，需重启 `助手界面.pyw` 后跑一轮，看新命中是否 `pos_src=mm`、`dist_ocr` 有数、`pos_drift_m` 分布 |

- 备份：`_bak_F472_20261231_170606\`（5 个 py + 四账原件）。
- **生效条件：必须重启助手界面**（旧进程跑的还是旧代码）。
- 遗留关注点：`mapcore_locate.read_frame()` 内部是否有缓存/搜索间隔，会影响「同帧严格性」—— 若发现 `mm_ms` 极短且位置与当帧不符，先查这里。
## 2026-12-31 F471：闪光「看截图」弹窗的区域名不再乱标 —— 换权威 POI 账 + 250m 门限，认不清就不标

### 一、老板口径

「区域名字你乱标呢，比如 2128.718，明明是帝纳图姆传送点区域，你标记到了狼嚎平原，读取索引，如果无法认清，就别标记了，反而不出问题」

### 二、索引结论（改前先查账）

- `feat_index.py F471` → 无命中，编号可用（F470 为看截图弹窗最近一条）。
- `SFM_NOTES.md` 只讲了「传送点 360° 环拍作绝对定位锚点」「坐标口径换算系数」，**没有**任何「坐标 → 小区名」的判据表 —— 这块没有现成规范可直接抄。
- F470 用的 `marks/nodes_<区域>.json` 是 `node_plan.py` 的 Voronoi 分区账，为「扫图块绑最近逃生传送点」服务，**不是**给玩家认区域的：`nodes_fls.json` 里 13 个节点 `name` 就叫「传送点」。
- **坐标系实锤（误标根因）**：拿 `marks/tp_truth.json`（v2.4，APbetterMap v1.7.3 `maps/poi/tc-*.js` + `mapdata.py` 闭式标定）按同名点对表得：
  - `nodes_fls.json`：`node.x == truth.lng`、`node.y == 8192 - truth.lat` ✔ 正常画布口径；
  - `nodes_xysg.json`：`node.x == truth.lat`、`node.y == truth.lng` ✘ **x/y 轴相反**（如 `帝那图姆·简易节点` truth `lng=2455.2 / lat=5754.5`，账里写成 `(5754.5, 2455.2)`）。
  - 于是 xysg 用两份不同轴的账互相比距离：`(2128,2718, region=xysg)` 最近的是 `狼嚎平原·星脉节点 (1916,3166) 151m`，而按权威账真值是 `帝那图姆·简易节点 132m` —— 与老板指出的现象完全对上。
- `sparkle_live.jsonl` 只落大区（`fls` / `xysg`），弹窗必须按记录自带的 `region` 选表，不能固定按 `fls`。

### 三、改法（只换数据源 + 加门限，判定链一律不动）

| 位置 | 改前（F470） | 改后（F471） |
| --- | --- | --- |
| 数据源 | `nodes_of(region)` 读 `marks/nodes_<区域>.json` | 新增 `tps_of(region)` 读 `marks/tp_truth.json`，取 `maps.<region>.teleports + boss_teleports`，坐标换 `x=lng / y=8192-lat`（fls / xysg 各 17 个）；`nodes_of()` 保留但**不再参与区域名** |
| 距离门限 | 无上限，多远都标 | 新增 `TP_MAX_M = 250.0`；`nearest_tp(x, y, region="fls", max_m=None)` 超限即返回 `None`，`max_m` 可显式放宽（自检用） |
| 弹窗区域行 | 一律写第二行 | 只在 `_ndz.get("name")` 与 `d_m` 都在时写；否则 `_zone = ""`，弹窗只有「坐标 ｜ 时间」 |
| 窗口高度 | 固定 470×350 | 有区域行 350、没有则回 470×330（F469 高度） |

### 四、实测（今日 223 条闪光点）

- 有区域 197 条（88%），**越界 0 条**；26 条超 250m 按要求**不标**。
- 老板点名的错例已纠正：`xysg (2128,2718)` → `帝那图姆·简易节点 132m`（不再是狼嚎平原）。
- 同一坐标按 `fls` 表查仍是 `丰饶谷地·简易节点 145m`，证明是「按记录 region 选表」，两份账没有串味。

### 五、验收

`f471_selfcheck.py` PASS 31 / FAIL 0（含错例纠正、门限、区域未知、非法坐标、缓存、账本越界扫描）；
F470 回归 PASS 24 / F470 自检断言已按「350/330 自适应」收口；F469 回归 PASS 28 / F468 回归 PASS 64；`check_funcs.py` 待跑。
备份：`_backup_F471_zone_tp_truth_20261231\`（`embed_map.py`、`助手界面.pyw`）。

## 2026-12-31 F470：闪光「看截图」弹窗补「区域」—— 最近可传送节点 + 距离

### 一、老板口径

「没写地址吗？比如在哪个传送门的区域，还是不好写，不好写就算了」
→ F469 精简后只剩「坐标 ｜ 时间」，区域其实没写成文字（只能靠小地图图自己认）。老板要知道这个闪光点离哪个传送门近，所以补一行文字；不好写就明说、不动手。

### 二、索引结论（改前先查账）

- `feat_index.py F470` → 无命中，编号可用（F469 为看截图弹窗最近一条）。
- 弹窗链路仍只有一处：`助手界面.pyw::_map_show_shot()`（F466 建、F468 改匹配、F469 改文案）。
- 现成的传送点分区数据：`node_plan.py` 按 M 大地图传送点（星脉节点 / 简易节点 / BOSS 点）做 Voronoi 分区，产出 `marks/nodes_<区域>.json`（fls 30 个节点 / xysg 27 个，字段 index·name·type·x·y·blocks·gap·pct），坐标与闪光点同一套 AP 画布 0..8192 —— 不需要新标定、不需要跑视觉。

### 三、改法（只动文案，加一个只读查询）

| 位置 | 改前 | 改后 |
| --- | --- | --- |
| `embed_map.py` | 无按坐标查传送节点的接口 | 新增 `nodes_of(region)`（读 `marks/nodes_<区域>.json`，进程内缓存）+ `nearest_tp(x, y, region="fls")` → `{name,type,x,y,d_m}`；读不到 / 坐标非法返回 `None` / `[]`，不抛 |
| 弹窗 head | 一行 `坐标 (x, y) ｜ 时间 t` | 两行：第一行不变，第二行 `区域：<节点名> xx m` |
| 无图分支 | 一行 `坐标 (x, y) ｜ 时间 —` | 同样加第二行区域 |
| 窗口 | 470×330 | 470×350（多一行字） |

- 节点名直接用 `nodes_<区域>.json` 里的 `name`（如「丰饶谷地·简易节点」「瀑布湖·简易节点」「传送点」），不自己造词、不做类型翻译。
- 距离按 `M_PER_UNIT`(2500/8192) 换算成米，与 `live_shots_near` 同一口径。
- **判定 / 匹配半径（F466 30m + F468 150m 回退）/ 账本 / 小地图图一律不动**；节点表读不到就只显示第一行，不猜。

### 四、实测（只读）

| 项 | 结果 |
| --- | --- |
| 示例点 (2128,2718) | 丰饶谷地·简易节点 145m |
| 示例点 (3228,6052) | 瀑布湖·简易节点 163m |
| 示例点 (2978,2632) | 传送点 193m |
| 今日 223 条闪亮点 | 223/223 都能给出区域名；最近节点距离中位数 116m、p90 185m、最大 302m |
| 命中最多的节点 | 传送点 57、灰石遗迹·简易节点 54、迷迹森林·星脉节点 29 |

### 五、自检

- `f470_selfcheck.py`：**PASS 23 / FAIL 0**（含函数实测、缓存命中、未知区域/非法坐标返回 None、今日 223/223 覆盖）。
- `f469_selfcheck.py` 回归：**PASS 28 / FAIL 0**（极简口径未被破坏）。
- `f468_selfcheck.py` 回归：**PASS 64 / FAIL 0**。
- `check_funcs.py`：**OK 372 / MISS 0**。
- 界面已重启：15:53:20 新 PID 60724 成为唯一实例，`ui_mini.log` 15:53:23 load_cfg ok / 15:53:24 restore ok。

### 六、动过的文件

| 文件 | 说明 |
| --- | --- |
| `fly_sweep\embed_map.py` | 新增 `nodes_of()` / `nearest_tp()`（只读） |
| `..\助手界面.pyw` | `_map_show_shot()` 加第二行区域 + 窗口高度 470×350 |
| `fly_sweep\f470_selfcheck.py` | 新增离线自检（只读源码与账本） |
| `fly_sweep\FEATURES.md` / `CHANGELOG.md` / `REQUIREMENTS.md` / `DEV_NOTES.md` | 四账同步 |
| `_backup_F470_shot_zone_20261231\助手界面.pyw` `embed_map.py` | 改前备份 |

## 2026-12-31 F469：「看截图」弹窗文字精简 —— 只留「坐标 ｜ 时间」，其余全删

### 一、老板口径

「看了，再修修，点开后的文字精简点，只要坐标，时间，那块传送门的区块」
→ 弹窗里只允许出现：一行「坐标 (x, y) ｜ 时间 t」，下面是两张图（确认截图 / 小地图那块能对着看传送门的区块位）。左右图解释、kind、src、gap、score、截图时间、「共 N 条可看」、「F467 之前的旧标记只记坐标」、「保留期源码 3 天 / 公开版 1 天」这些全删。

### 二、索引结论（改前先查账）

- `feat_index.py F469` → 无命中，编号可用。
- 弹窗链路只有一处：`助手界面.pyw::_map_show_shot()`（F466 建，F468 改匹配口径），没有任何其它调用方。
- 数据侧不动：`embed_map.live_shots_near(..., radius_m=30.0, limit=8, fallback_m=150.0)` 保持 F468 原样。

### 三、改法（只动显示文字）

| 位置 | 改前 | 改后 |
| --- | --- | --- |
| 窗口标题 | `闪光确认截图 @ (x, y)` / 500×380 | `闪光截图 @ (x, y)` / 470×330 |
| head 标题 | 一段「世界坐标 (x, y)。左边是命中当帧的确认裁图……对不上就说明这条记录该复核。」 | 一行 `坐标 (x, y) ｜ 时间 t` |
| info 信息行 | `记录 t ｜ kind（src=…）｜ 百分位 gap … m ｜ score …` + `截图时间 … ｜ 共 N 条可看` | **整行删除**（连 `info` 控件一起去掉） |
| 无图 | 一大段「这一片没有留档截图（150m 内也没有）。F467 之前……」 | 只写「无留档图」 |
| 邻图 | 「本条记录当时没存图……仅供参考」+「（邻图 xx m 外，仅供参考）」 | 不加解释，只在时间后标「（邻图 xx m）」 |
| 图注 | 确认截图 / 小地图截图 | 确认截图 / 小地图 |
| 保留期取数 | `sparkle_shots.keep_days()` | 删除（弹窗不再提保留期） |

### 四、自检

- `f469_selfcheck.py`：**PASS 28 / FAIL 0**（含「该删的 11 项都不在函数代码体里」「该留的 9 项都在」「两分支渲染文本 ≤45 / ≤60 字且无换行」「真实账本 live_shots_near 抽查」）。
- `f468_selfcheck.py` 回归：**PASS 64 / FAIL 0**（F468 的 30m+150m 回退行为未受影响）。
- `check_funcs.py`：全命中、无 MISS。

### 五、动过的文件

| 文件 | 说明 |
| --- | --- |
| `..\助手界面.pyw` | `_map_show_shot()` 文案精简（本轮唯一业务改动） |
| `fly_sweep\f469_selfcheck.py` | 新增离线自检（只读源码与账本） |
| `fly_sweep\FEATURES.md` / `CHANGELOG.md` / `REQUIREMENTS.md` / `DEV_NOTES.md` | 四账同步 |
| `_backup_F469_shot_popup_text_20261231\助手界面.pyw` | 改前备份 |

## 2026-12-31 F468：「看截图」弹窗邻近回退 —— 今天已有的留档图也能载入显示

### 一、老板口径

「我指的今天截图数据，还保留着，你如果修好，不应该载入今天的数据吗？」

（背景：F467 修好写入端后，我只回了「只能等新命中」，老板不接受 —— 今天 04:44~08:27 的 340 多个 `ui_*/mm_*.png` 还在盘上，问题不是没数据，是弹窗没去取。）

### 二、索引结论（改前先查账）

- `feat_index.py F468` → 无命中，编号可用。
- 弹窗链路：`助手界面.pyw::_map_show_shot()`（5501 起）→ `embed_map.live_shots_near(wxx, wyy, t=t, radius_m=30.0, limit=8)`；全项目只有这一处调用，无其它调用方需同步。
- F466 口径：`sparkle_live.jsonl` 附加 `shot`/`mm_shot`/`shot_t` 三字段；`live_shots_near` 三档匹配（时间戳精确 → 30m 内最近 → 空），**空就如实写「无图」，不拿邻点图充数**。
- `M_PER_UNIT = 2500/8192`（0.30518 m/画布单位），`MERGE_RADIUS_M=100`。

### 三、根因（实拍，不猜）

| 项目 | 实测 |
| --- | --- |
| 今日账本 | 223 行：带图 170（全部 `tag=tpl`）、无图 53（全部 `tag=ui`，即 F467 之前「现场探测」那一路） |
| 今日截图文件 | `marks\sparkle_shots` 340 个，最后一批 08:27:00~08:27:09，全在保留期内 |
| 按 30m 取图 | 53 条里 38 条能取到、**15 条取不到** |
| 老板报的 4 点 | `(2128,2718)` `(3228,6052)` `(3710,6402)` `(2978,2632)` 全部 0 条 → 界面写「无图」 |

结论：**图在盘上，是匹配半径太死**。这 4 个点自身确实没落图（F467 之前），但几十米到一百米内就有今天的带图记录（41m / 43m / 95m / 108m）。

### 四、改法（只加回退，不动 F466 主口径）

| 文件 | 改动 |
| --- | --- |
| `fly_sweep\embed_map.py` | `live_shots_near(x, y, t="", radius_m=30.0, limit=8, fallback_m=0.0)`：内部抽 `_collect(rad_m, is_fb)`，先按 `radius_m` 收；**一条都没有且 `fallback_m > radius_m`** 时再按 `fallback_m` 收一次；返回项新增 `d_m`（真实米距）与 `fb`（是否邻图）。默认 `fallback_m=0` 时行为与 F466 **逐字节一致**。 |
| `助手界面.pyw::_map_show_shot` | 调用改 `fallback_m=150.0`；`_render()` 新增 `fb` 分支：标题写「本条记录当时没存图（F467 之前的「现场探测」只记坐标），下面是今天**邻近**的留档图，仅供参考，不代表这条闪光的现场；等它被重新确认到会自动补上自己的图」，信息行追加「（邻图 xx m 外，仅供参考）」；150m 内也没有才写「这一片没有留档截图（150m 内也没有）」。 |
| `fly_sweep\f468_selfcheck.py` | 新增离线自检（只读账本与源码）。 |

**边界**：图只读显示，**不回写 `sparkle_live.jsonl`**，也不给这条记录伪造 `shot` 字段 —— 邻图与「本条现场」在文案上一眼可分。回退半径 150m（≈1.5 个合并半径），覆盖到 108m 的最远实例后不再放宽，避免把跨区域的图当邻居。

### 五、验证

- `py_compile` 两文件 OK。
- `f468_selfcheck.py`：**PASS 64 / FAIL 0**；今日 53 条无图记录：30m 直接命中 38、150m 回退命中 13（31~108m）、仅 2 条 150m 内确实无图 → **覆盖率 96%**；老板实报 4 点全部可取到图（108/41/95/43m）。
- `check_funcs.py`：OK 371 / MISS 0（F468 锚点 4 条全命中）。
- `selfcheck.py --no-write`：见任务日志当日记录。
- **未真机复飞**：需重启 `助手界面.pyw` 让新代码进内存后，点今天的旧标记即可看到邻图。

## 2026-12-26 12:56 F461：虚标透明度提亮 + 「飞进 60m 就实标」+ 弗利斯城·星脉节点纳入门账

### 一、老板口径

「1.索引，把「弗利斯城·星脉节点」纳入传送点；2.2290.2802，这两个点的透明度太低了，肉眼几乎无法识别，透明度增加。同时，应该加个判定，现在估计没有的判定，同一个UI闪光标记，假设是从100米外发现的，那么，这时候标记一定是淡淡的，很透明，但是飞进60米，就应该实标，如果这时候已经判定标记，60m的就不被标记，就错过了精确标记的时机，如果60m的标记被融入100米的透明标记里，也会发生图标肉眼看不到的情况，不知道现在是不是这个情况。」

### 二、索引结论（改前先查账）

- `embed_map.py` F405：`SOFT_DIST_DEFAULT="100:0.74,150:0.18,99999:0.10"`、`SOFT_TIERS_DEFAULT="3:0.74,4:0.18,5:0.10"`，`soft_alpha_for()` 按 gap_m 优先、dd 字符数次之。
- `embed_map.py` 合并三处：`sparkle_canvas_points()` 数据层 `LIVE_MERGE_PX`(100m) 一句 `continue`；`draw_clusters()` 显示层 `MERGE_PX=48`，v=0 传染 + 取最远 dd/gap；簇组装处同样 v=0 传染 + 取最远。
- `tp_truth.json`：fls `teleport_kept=12 / teleport_excluded=2`，弗利斯城·星脉节点在 `excluded_teleports`，`status=ui_panel`；`mapdata.py` 同名覆盖 `ui_panel`；`tp_teleport.truth_points()` 普通点**不过滤** `panel_btn`。
- 与 F405 不冲突：F405 解决"远处别画太亮"，本轮解决"近处别被远处压淡"，方向相反但作用域互斥（60m 内 / 60m 外）。

### 三、根因（实拍，不猜）

| 现场 | 数据 | 旧口径结果 |
|---|---|---|
| fls `(2248,2666)` | gap=105.5m | 落 0.18 档，淡 |
| fls `(2290,2802)` | gap=118.8m | 落 0.18 档，几乎看不见 |
| 两点实测间距 | 43.4m | 同属一个 100m 合并簇，后者被前者 `continue` 吃掉 |

即：老板猜的"60m 的标记被融进 100m 的透明标记里"**确实存在**，而且比想象更早——43m 就被吃掉了。

### 四、改法（只动近距离，F405 远距口径保留）

1. 分档提亮：`SOFT_DIST_DEFAULT="100:0.90,150:0.62,99999:0.45"`，字符数档 `"3:0.90,4:0.62,5:0.45"`；新增 `SOFT_MIN_ALPHA=0.45` 硬底限，`soft_alpha_for()` 三个出口统一 `max(a, SOFT_MIN_ALPHA)`。
2. 近距升实标：新增 `NEAR_SOLID_M`（`FLY_NEAR_SOLID_M`，默认 60m）。`sparkle_canvas_points()` 命中 100m 已有簇时，若新点距锚点 ≤60m → **用新点替换锚点**（坐标更准、更近）并 `v=1` 实标；>60m 仍只保留先到那条。
3. 合并规则：`draw_clusters()` 与簇组装都改为「簇内有一条实标就按实标画（`if _cv == 1: m["v"]=1`）+ dd/gap 取更近的值」。
4. 弗利斯城·星脉节点：`excluded_teleports` → `teleports`（`status=ok`、`panel_btn="none"`、note 留档），`counts.teleport_kept` 12→13 / `teleport_excluded` 2→1；`mapdata.py` 的 `ui_panel` 覆盖注释掉；`tp_teleport.truth_points()` 普通点加 `panel_btn=="传送"` 过滤，让它进门账但不进名册直传点击通道（点开是活动面板、无传送按钮，2026-12-05 实测）。

### 五、验收

- `py_compile`：`embed_map.py` / `sparkle_watch.py` / `mapdata.py` / `tp_teleport.py` 全部 rc=0。
- `soft_alpha_for`：gap 50/90→0.90，105.5/118.8/140→0.62，180/500→0.45；dd 2/3→0.90，4→0.62，5→0.45；任何档位不低于 0.45。
- 门账：`mapdata.teleports("fls")`=13 含弗利斯城；`tp_teleport.truth_points("fls")` 普通点=12（拦下正确）、BOSS=4。
- `check_funcs.py` 全 OK；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0。

## 2026-12-27 14:xx F462：闪光近距实标「同簇顶替」加严——新观测点必须比旧点更近才允许替换簇锚点

### 一、老板口径

老板指出上一轮 F461「飞进 60m 就实标」存在口径偏差：**同簇内任意一个近距观测都当精确坐标用** —— 只要新点在 60m 内就无条件替换锚点 + v=1，哪怕它比旧点更远/更差；结果地图上的闪光标记合并后落在较远位置（如两个 UI 闪光点实测间距仅数十米，但被 60m 口径的新点顶替后锚点反而停在更远位置），标记不再随玩家靠近而逐步收紧。这是 F405/F461 远距淡档逻辑的延续性误伤：远距留淡档是对的，但近距不该"谁先到谁赢"再叠加一个无条件的距离门。**本轮不推重构，只加一条最小判据**。

### 二、索引结论（改前先查账）

- 根因定位：`sparkle_canvas_points()` 里 `if _d_new <= NEAR_SOLID_M:` **只看距离门限，不看新旧点的 gap_m** —— 只要新点近，不管它是不是比旧锚点更差，直接替换锚点并设实标。
- 同步问题：回写分档表时 `_dmap[_ck_old] = float(_gv or _dv)` 等语句把当前帧临时值写进历史表，导致串号（如 `gap=135.5 → 0.90`）；且簇内只取最远 dd/gap，显示层与数据层脱节。
- 影响面：`draw_clusters()` 调用链 `render()→cluster()→draw_clusters(img, clusters, guard_pts=_gp, dropped=_dropped)` 一处（embed_map.py 2362）；其他 py 无 sparkle_canvas_points 直接调用，补丁只需改 embed_map.py 单文件。
- 备份：`_backup_F462_gap_minimal_20261227`，含全部 269 py，源 MD5 DD5DAF6DDC737E0286427170F304D0F2。

### 三、根因（实拍，不猜）

| 现场 | 数据 | 旧口径结果 |
|---|---|---|
| fls `(2248,2666)` | gap=105.5m | 落 0.62 档，淡 |
| fls `(2290,2802)` | gap=118.8m | 落 0.62 档，几乎看不见 |
| 两点实测间距 | 43.4m | 同属一个 100m 合并簇，后者被前者吃掉 |

即：F461 为两点各打一次实标，但**后者是差观测却被当作精确坐标保留**；更差的后续观测只要进 60m 门就会反复顶替，锚点反而越飞越偏。

### 四、改法（只动近距离顶替条件，不动 MERGE_RADIUS_PX/MERGE_PX/SOFT_DIST/SOFT_MIN_ALPHA/NEAR_SOLID_M）

1. `sparkle_canvas_points()` 同一处判据从 `if _d_new <= NEAR_SOLID_M:` 改为 `if _d_new <= NEAR_SOLID_M and (_lv_gap.get(_ck_new) is not None and float(_lv_gap[_ck_new]) <= float(_gmap.get(_ck_new) or 999)):` —— 只有新点 gap_m ≤ 旧点 gap_m（比旧点更近或一样近）才允许替换锚点；否则该帧只记计数、不动坐标也不动透明度。
2. 同步修正回写口径：`_dmap/_gmap/_cv` 对旧键统一写旧值而非复用临时值（防串号），新键写入对应值。
3. 不动任何参数调参项，仅收窄 60m 内的顶替条件。

### 五、验收

- `py_compile`：fly_sweep 下全部活代码文件 rc=0（含 .pyw AST）；embed_map.py 修改前后 MD5 一致校验通过。
- `check_funcs.py` OK 366 / MISS 0（含新增 F462 五项锚点）。
- `selfcheck.py` PASS 5 / WARN 2 / FAIL 0（记账完整性待补账后全清）。
- 今日 fls 日志中最近一批候选点已按此口径重算，虚标位置全部朝更近的观测收敛，不再因更差观测漂移。
- 未真机复飞（需老板跑「人在 fls、任务给 xysg」那一段验收）。

## 2026-12-26 02:15 F460：3D 世界判据补强——调用 AzurAssistant 的 world 判据，替掉「圆环对比」单标量

### 一、老板口径

「1，索引，AzurAssistant的代码能认啊，小地图认不出，加这个，反正都有，调用，源码，公开版本都加」

### 二、索引结论（改前先查账）

- `feat_index.py AzurAssistant` 命中 11 项，其中 **F73** 就是「界面识别模块直接复用 AzurAssistant 资产（128 项模板 / AA 原始 ROI+阈值 / 等比 letterbox 归一到 1920x1080）」——本轮不是新开路子，是把 F73 已有的 AA 判据接进 3D 就绪判断。
- `feat_index.py 小地图` 命中 52 项，其中 F04 小地图假报否决、F11 小地图红线视觉判界、F14 环带留空——**「小地图圆环」这一支从 F04 起就只是几何粗判，从来没有画面级确认**。
- 未与 F459 冲突：F459 修的是「认错窗口（浏览器仓库页）」，本轮现场窗口本来就对（pid 70376 / hwnd 532106），失败点在「认不出 3D」。

### 三、根因（实拍，不猜）

旧 `_world_ready()` 的两个数：`ratio`（72 个角度里径向梯度 ≥8.0 的占比）与 `cons`（过线角度上的梯度均值）。3D 世界帧实测：

| 帧来源 | 圆环命中 | 环带对比 | 旧判据 |
|---|---|---|---|
| 01:52 定时那一轮（8 帧） | 87.5%~90.3% | 13.5 / 13.6 / 13.6 / 14.2 / 13.5 / 15.0 / 13.6 / 13.5 | 多数 **False** |
| 本轮现抓（同一台机、同一分辨率） | 88.9% | 23.4 | True |

也就是说：命中的那 87.5% 是稳的，抖的是「平均对比」。只读标定进一步证明改数字没用——把圆环平移 120~150px 后「对比」能冲到 30~45，大地图帧「对比」39.1 比 3D 帧 23.4 还高。**这个标量本身不区分「是不是 3D 世界」。**

### 四、改法

1. **新增 `_aa_world(frame)`**：`import aa_ui` → `probe(img=frame, want=AA_WORLD_WANT)`，只探 `world-esc`（阈值 0.72）与 `world-menu` / `world-hud` / `world-chat-hud`（各按模板自带 thr），命中数 ≥ `AA_WORLD_MIN_HITS`(1) 且 esc 过线即算 AA 判据成立。任何异常（`aa_ui` 缺失、资产缺、模板读不到、OpenCV 报错）一律 `return None`，不抛给上层。
2. **`_world_ready()` 改成两路并联**：旧圆环判据（`MM_RING_HIT` + `MM_RING_CONS`）原样保留、独立放行；旧判据不成立时看 AA 判据，但 **AA 成立还要求小地图圆环粗命中 ≥ `AA_MM_MIN_RATIO`(0.60)** 做二次确认。
3. **为什么加这道二次确认**：AA 的模板是 HUD 局部图，理论上登录页/加载页不该命中，但「理论上」不算数——圆环在登录页/加载页命中率实测 0%，用它当第二把锁，代价只有一次已算过的几何投票，收益是「绝不会因为新判据误报就带着 2D 层去扫图」。
4. **公开版自带资产**：`外部资产\AzurAssistant\assets\realtime\{manifest.json, world-menu.png, world-hud.png, world-chat-hud.png}` + `daily\{recognition.json, world-esc.png}`，清单从 AA 原版复制后**只保留这 4 项**（realtime 2010 B / daily 778 B），换机无 AA 也能认。

### 五、验收

- `py_compile` 双版 rc=0；两版 `auto_sweep.py` MD5 一致 `0007B31D2FDF8459E29C444E3E7DB2E7`（173365 B）。
- 正样本（现抓 3D 帧）：`ready=True`，note = `小地图圆环命中 88.9% / 对比 23.4；AA world esc=0.951 命中[world-menu=0.93,world-chat-hud=0.97]`。
- **模拟 01:52 现场**（`MM_RING_CONS=999` 让旧判据必然不放行）：同一帧 `ready=True`，note 追加「（AA 世界判据放行）」——这条才是本轮真正要保的回归。
- 负样本（大地图帧，2 张）：`ready=False`，AA `scene=unknown` / `esc=0.241`；把旧判据也强制失灵后仍 `False`。
- 公开版裸默认路径：`aa_ui.AA_ASSETS` 解析到 `…\蓝源扫图助手_EXE版_20261224_F434\外部资产\AzurAssistant\assets`，模板 4 项，同批帧同结论。
- `check_funcs.py` OK 365 / MISS 0；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0。

### 六、未做

- **没有替老板重启 UI / 游戏进程**：新判据要等下一次定时链（或老板手动重启助手）才加载。
- `fly_sweep.py` 里另有一处 `MM_CX/MM_CY/MM_R` 口径的小地图用法（F11 红线判界那一支），本轮不动——那是「有没有出界」的判断，与「有没有进 3D」不是同一件事。
- GitHub Release 资产内仍是 F459 版，要带 F460 得重新打包重传。

---
## 2026-12-26 01:50 F459：定时链卡「拉起游戏」根因 = 认窗③档误认 GitHub 仓库页

### 一、老板口径
「1.索引，不对劲，还是不行，之前上传 github 版本的时候还可以的。现在卡在拉起游戏这里了，之前没问题的」

### 二、索引结论
- **不是 F458 的锅**：公开版 `助手界面.pyw` 与 F458 备份 diff 只动了 `size_hint` / `_auto_size_lbl` 两处显示 + 停用 `_size_hint_tick` 节拍，不碰 `_auto_tick` / `_auto_fire` / `_auto_worker` / `prepare_game` 任何一步。
- **不是 F451/F453 的锅**：`_iter_top_windows()` 正常，`EnumWindows.argtypes` 冲突不复现；窗口确实枚举到了——正因为枚举到才误认。
- **不是打包坏了**：当前包 `fly_sweep\auto_sweep.py` 与 GitHub v1.01 ZIP 内同文件 MD5 完全一致（`2600E2EFD0C7A6B9A7BC52886C4CA9BE`）。
- **真根因**：`find_game_hwnd()` F441 三级匹配第③档 `target in t.lower()` 只看标题含不含 `AzurPromilia`。老板上传完 GitHub 后浏览器停在仓库页，Edge 标签标题含 `AzurPromilia-AutoScript` → 实测命中 `hwnd=788590` / `Chrome_WidgetWin_1` / `msedge.exe`。于是判「游戏已在运行，沿用现有窗口」，抓网页画面（均值 229~247、圆环 23.6%）→ 永远进不了 3D 世界 → 界面卡「正在拉起游戏…」，游戏本体压根没启动。
- 「上传 github 之前能跑」也在此解释通：那时浏览器标题里还没有这个词。

### 三、动作
1. 备份：`_backup_20261226_F459_认窗进程校验\auto_sweep.py.bak`（167045 B / MD5 `2600E2EFD0C7A6B9A7BC52886C4CA9BE`）。
2. `auto_sweep.py`：③档追加宿主进程校验（`GetWindowThreadProcessId` → PID 必须在 `_game_pids()` 里）；新增 `_F459_SKIP` 日志去重集合；①②档与 F449 兜底逻辑不动。
3. 公开版与源码版同步覆盖，两处 MD5 一致。

### 四、验收
`py_compile` PASS；同一现场实测：改前 `find_game_hwnd()` = `788590`（Edge），改后 = `None`；`check_funcs.py` OK 364 / MISS 0；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0。

### 五、遗留
GitHub Release v1.01 资产内仍是改前 `auto_sweep.py`，要带上 F459 需重新打包重传（245 MB）。

## 2026-12-25 17:33 F446：公开版清理（索引先行，只删运行垃圾）

### 一、老板口径
「1.索引，公开版清理下，感觉文件比昨天大了」

### 二、索引结论
清理前 3658 文件 / 481.96 MB → 清理后 3555 文件 / 446.01 MB（净减 103 文件 / 35.95 MB）。
增长**全部来自 12-25 02:21–02:24 那次「失锁兜底」测试**：`fly_sweep\temp` 63 个调试截图/状态 json、
18 个 `fly_sweep_*.log`、根 `界面日志_*.txt`、两个 `__pycache__`、`marks\sparkle_samples` 采样图，
外加 F445 遗留的 `_bak_f445`（2.33 MB）。
`_internal` 下 65 个凌晨 mtime 属 PyInstaller 打包时间戳，不是冗余，未动。

### 三、动作
1. `_bak_f445_20261225_170613` 整体移出包 → `_publish\_archive\F445_bak_20261225_170613\`（不删，保留回滚）。
2. 删除：`fly_sweep\temp` 全部运行垃圾（63 文件 + cache npz）、`fly_sweep_*.log` 15 个、根界面日志、
   两个 `__pycache__`、`marks\sparkle_samples` 6 张 12-25 采样图、根 `temp\ui_instance.json`/`ui_single.log`。
   合计 90 文件 + 3 目录，走回收站。
3. 未动：`mapcore`(194.91 MB) / `data`(70.33 MB) / `maps` / `marks` 模板 / `templates` / `_internal` / 全部 py。

### 四、验收
`py_compile` 公开版 `auto_sweep.py` + `tp_ring6.py` PASS；零日志/截图/pyc/`_bak` 残留；
F445 两个 py 在位（147.8 / 32.3 KB）；文件数回到 F440 干净包口径（3552 附近）。

### 五、产出
- `fly_sweep\output\F446_公开版清理报告_20261225_173311.md`
- `fly_sweep\output\公开版清理清单_20261225_171913.md`（删除前逐文件清单）
- 四账备份：`_backup_20261225_F446_public_clean\`

---

## 2026-12-25 17:10 F445：公开版补齐 F441 换机通用化（拿机子测前同步）

### 一、老板口径

「拿机子测之前先把 F441 补进公开版」

### 二、索引结论：公开版缺 F441，换机必停

| 项 | 源码版 | 公开版（改前） |
| --- | --- | --- |
| `auto_sweep.py` F441 标记 | 7 | **0** |
| `tp_ring6.py` F441 标记 | 4 | **0** |
| `auto_sweep.py` 行数 | 3059 | 2638 |
| `tp_ring6.py` 行数 | 688 | 637 |
| `launcher_path()` | 配置/缓存/环境变量/AzurAssistant 配置/运行进程/注册表/扫盘 | 只读 UI 配置 + AA settings + 硬编码 `B:\AzurPromilia bilibili\1.0.2.3\launcher.exe` |
| `find_game_hwnd()` | 三级匹配（严格 → 去空白 → 包含） | 严格 `== "AzurPromilia"` |
| `in_box()` / `drag_map()` | 实时客户区裁剪 + 8px 钳位 + `DRAG_MIN_PX=24` | 固定 `CLICK` + 直接 `shot_to_screen` |

### 三、改法

备份：`fly_sweep\temp\_bak_f445_20261225_170613\`（公开版 `auto_sweep.py` / `tp_ring6.py` 原件 + 四账原件）

**A. `tp_ring6.py` 整文件同步**（该文件两版无本机路径差异，md5 同步后相同）：
新增 `DRAG_MIN_PX = 24`、`client_click_box()`；`in_box()` 改按实时客户区裁剪判定；`drag_map()` 起终点先
`F._clamp_client_pt(..., 8)` 钳进客户区再换算屏幕坐标，位移 < `DRAG_MIN_PX` 直接跳过。

**B. `auto_sweep.py` 按补丁同步 + 3 处脱敏**（禁止整文件覆盖，会把 `J:\GAL` 带回公开包）：
- 通用启动搜索链：`_launcher_from_text()`、启动器缓存（`LAUNCHER_CACHE` / `LAUNCHER_CACHE_TTL=7 天`）、
  `launcher_path(logf)` 搜索顺序「配置 → 缓存 → 环境变量 → AzurAssistant 配置 → 运行进程 → 注册表 → A–Z 扫盘」，
  `LAUNCHER_SEARCH_BUDGET=12.0`、`LAUNCHER_SEARCH_DEPTH=4`；搜到直接写 `temp\launcher_path.json` 缓存。
- `find_game_hwnd()` 三级匹配（严格相等 → 去空白小写相等 → 包含）。
- 脱敏三处：`AZ_ASSIST_SETTINGS` 保持 `os.environ.get("AA_SETTINGS") or r"C:\AzurAssistant\settings.json"`；
  `AZ_ASSIST_DIRS` 删掉 `r"J:\GAL\AzurAssistant"` 项（列表已有 `C:\AzurAssistant`）；
  F441 说明注释里的本机路径改写为「settings.json 路径」。

### 四、验收

| 项 | 结果 |
| --- | --- |
| `py_compile` 公开版 `auto_sweep.py` / `tp_ring6.py` | **PASS**（3058 行 / 688 行） |
| F441 标记数 | 源码 11 / 公开 11（7+4 对齐） |
| 两版 diff | `tp_ring6.py` **0 段**；`auto_sweep.py` 3 段，全部为有意脱敏 |
| `selfcheck.py`（源码版） | **PASS 5 / WARN 2 / FAIL 0**（WARN 为漏记体检、重复实现，历史既有） |
| 换机离线用例（公开版 `_launcher_from_text` 单独执行） | **4/4 HIT**：带引号+空格 / 带引号+参数 / 无引号+空格 / 无引号+参数 均正确抠出 `B:\AzurPromilia bilibili\1.0.2.3\launcher.exe`；不存在路径与空串回空串、不误判 |

## 2026-12-25 16:20 F444：图片量治理 + 取帧口径统一 1600（源码版保留 3 天 / 公开版 1 天）

### 一、老板口径

「图片量太大了，运行1年还得了，我不是一直强调这种数据保留一天就够了吗? 公开和源码版本都修改下。源码版本为了数据测试，保留3天。」
「保留1920，太容易混了，能统一1600吗？」

### 二、索引结论：清理机制一直在，但从来没真跑过

| 环节 | 原状态 | 后果 |
| --- | --- | --- |
| `temp_clean.scan()` | `os.listdir(root)` 只扫 temp **一层** | 子目录 `tpchk`/`fade*`/`boss_warn3`(673MB)/`boss_warn4`(197MB)/`nofly_shot`(161MB)/`ladder`(76MB) 等 **~2.1GB 一张没清过** |
| `TEMP_CLEAN_DAYS` | `0.0`（关闭） | 只有手动 `--temp-clean N` 或 UI 勾选才清，默认等于不清 |
| UI `auto_clean` | `False` | 老板「保留一天」在界面上是**默认关闭**的 |
| 清理调用点 | 只有 `mm_scan_run()` 里一处 | 一键扫荡/普通扫图入口完全不经过 |

实测：`fly_sweep/temp` 9791 个文件 / **2.9GB**，`marks` 2804 个文件 / 0.6GB。

### 三、改法

**A. 清理（`temp_clean.py`）**

```python
SKIP_DIR_PREFIX = ("_",)                      # _bak_* / _stage 人工备份不动
SKIP_DIR_NAMES = ("__pycache__", "backup_index")
...
for cur, dirs, files in os.walk(root):
    dirs[:] = [d for d in dirs if not d.startswith(SKIP_DIR_PREFIX) and d not in SKIP_DIR_NAMES]
```

**B. 默认值与两版差异**

| 位置 | 源码版 | 公开版 |
| --- | --- | --- |
| `fly_sweep.py::TEMP_CLEAN_DAYS` | `3.0` | `1.0` |
| `助手界面.pyw` `keep_days` 默认 | `"3"` | `"1"` |
| `界面配置.json::keep_days` | `"3"` | `"1"`（原 `"3"`，不同步就会覆盖代码默认） |
| `auto_clean` | `True` | `True` |

**C. 覆盖所有入口**：新增 `_temp_clean_once()`（`_TEMP_CLEANED` 进程内幂等），`run()` 起手、`mm_scan_run()` 各调一次。

**D. 取帧统一客户区 1600×900（6 处）**

| 文件 | 位置 | 原 | 改 |
| --- | --- | --- | --- |
| `tp_map.py` | `open_map()` → `map_tp_open.jpg` | `F._shot(p)` 全屏 1920 | `client=True` |
| `tp_teleport.py` | 缩档重扫 `_i2` | 全屏 | `client=True` |
| `tp_teleport.py` | 回默认档重扫 `_i3` | 全屏 | `client=True` |
| `tp_teleport.py` | `tp_shot_%d.jpg`（喂 `is_teleport`） | 全屏 | `client=True` + 失败跳过该点 |
| `tp_teleport.py` | `tp_done.jpg` | 全屏 | `client=True` + 全屏兜底 |
| `fly_sweep.py` | F9 打点 `mark_*.jpg` | 全屏 | `client=True` + 全屏兜底 |

**有意不动**：`sparkle_watch.map_shot()` 走 `grab()`（本即客户区）再 `resize 0.8` 存档 1280×720，不是 1920 来源；`tp_map.py` 567/595 属命令行调试入口；8 个独立调试脚本不动。

### 四、验证

- `py_compile` 源码版 5 文件 + 公开版 5 文件全过。
- `temp_clean.scan()` 实测（改动后递归）：保留 1 天 → 待删 **3978 个 / 1.65GB**；保留 3 天 → 待删 **3768 个 / 1.50GB**。
- 实际删除**未执行**（留给下次开扫时自动跑，或老板喊一声手动清）。

﻿## 2026-12-25 00:10 F434：EXE 单包封版（免装 Python，双击 exe 即用）

### 一、老板口径

「4.都修好后，EXE封包吧」

### 二、为什么必须改 `PY_CANDIDATES`

原代码把 `J:\GAL\AzurLaneAutoScript\toolkit\python.exe`（Python 3.7.6）排在 `sys.executable` 前面，
`subprocess.Popen([_python(), 脚本])` 因此永远优先走外部解释器。封成 exe 后 `sys.executable` 是 exe 自己，
但**外部路径优先级更高这一点没变**——于是 exe 又把扫图子进程交给 3.7.6 跑，包内的 3.11 只用来自证存在。
这不只是"名不副实"：子进程与主进程版本不同，序列化、字符串、第三方包行为都可能分叉，出问题极难定位。

修法（`助手界面.pyw`）：

```python
if getattr(sys, "frozen", False):
    PY_CANDIDATES = [sys.executable]          # EXE 版只认自己
else:
    PY_CANDIDATES = [
        r"J:\GAL\AzurLaneAutoScript\toolkit\python.exe",
        sys.executable,
    ]
```

源码版/公开 `.pyw` 版行为完全不变。

### 三、exe 是怎么做到"既是 GUI 又是解释器"的

7 处 `subprocess.Popen` 都会以 `[解释器, 脚本.py]` 形式起子进程。冻结后必须让 exe 自己顶替解释器角色，
打包入口 `exe_entry.py`：

- 包根 = `dirname(sys.executable)`（不是 `_MEIPASS`），所以 `fly_sweep/`、`助手界面.pyw` 走磁盘相对路径，数据可写；
- `argv[1]` 以 `.py` 结尾 → `runpy.run_path(path, run_name="__main__")`，并把脚本所在目录插入 `sys.path[0]`（子脚本才能 import 同目录模块）；
- 否则 → `runpy` 跑包根 `助手界面.pyw`；
- `--noconsole` 下 `sys.stdout/stderr` 为 `None`，先兜底成 `io.StringIO`，避免子脚本一句 `print` 就崩；
- 入口找不到时弹 MessageBox 明确说"不要把 exe 单独拷走"。

### 四、隐藏依赖缺口（首发踩坑）

首版 15.5MB / 54 文件，明显没收进运行依赖。补依赖不是猜，而是 **AST 全量扫** `fly_sweep/*.py` 57 个文件 + `助手界面.pyw`，
提取 import 全集后与 `sys.stdlib_module_names` 求差，得到 16 个需显式 `--hidden-import` 的模块：

`ctypes.wintypes`、`cv2`、`numpy`、`psutil`、`PIL` 及 `PIL.ImageTk/ImageDraw/ImageFont/ImageGrab/ImageChops/ImageOps/ImageFilter`、
`tkinter.font`、`urllib.request`、`urllib.parse`、`http.client`。

其中 **`ctypes.wintypes` 是致命的一个**：PyInstaller 不会因为业务代码 `import ctypes, ctypes.wintypes as wt` 就自动收集它，
漏了它 `fly_sweep.py` 首行 import 直接 `ModuleNotFoundError`，界面照常起来但一点「开始」就炸。
第二版补齐后 1110 文件 / 170MB，警告与错误 0 行。

打包命令要点：`--onedir`（不可 `--onefile`，数据要可写、子进程要读磁盘文件）、`--noconsole`、
`--collect-all cv2`、`--collect-submodules PIL`，排除 matplotlib / scipy / pandas / pytest / IPython / setuptools / tkinter.test。

### 五、EXE 版包结构与入口

落点：`J:\GAL\蓝色星原助手\_publish\蓝源扫图助手_EXE版_20261224_F434\`
（与公开包 `_publish` 同级，不再放在会话 output；迁移后原地双击起窗复测通过）

```
蓝源扫图助手_EXE版_20261224_F434/
├─ 蓝源扫图助手.exe      # 唯一日常入口
├─ _internal/            # 自带 Python 3.11 与全部依赖
├─ 助手界面.pyw          # exe 加载它，必须保留
├─ 界面配置.json
├─ README.md
├─ requirements.txt      # 仅备查，EXE 版无需 pip
└─ fly_sweep/            # 地图数据/模板/主链模块
```

**不再带 `启动器/`（`启动界面.ps1` / `启动界面_任务内.vbs`）**，也不带 `.bat`：
EXE 版需要提权时右键 exe「以管理员身份运行」即可，比再挂一层批处理少一个会被误双击的入口（延续 F433 的单入口口径）。

### 六、实测记录

| 项目 | 结果 |
| --- | --- |
| exe 参数分派 | `蓝源扫图助手.exe _probe_dispatch.py` → frozen=true、cwd 保留、cv2 4.11.0 / numpy 2.3.1 / PIL 9.5.0 / psutil 7.2.2 / tkinter 8.6 全 OK |
| 业务链 import | `import fly_sweep` / `mapsafe` / `mapcore` 全 OK；`PRE_TP_TRIES=2`、`PRE_TP_GIVEUP=3`、`_PRE_TP_FAILS=[0]` 在包内生效（F431 随包带走） |
| 子进程式调用 | `蓝源扫图助手.exe fly_sweep\reg_sift.py` 正常进入业务逻辑（无游戏窗口按 LockLost 失败，符合预期，说明 cv2 抓屏链可用） |
| GUI 冒烟 | 双击 exe → 窗口起来、标题「蓝源扫图助手」、内存 82.2MB、同名进程 1 个（单实例 OK） |
| 干净度 | 已删打包探针、`启动器/`、复制进来的历史日志与 `temp\ui_instance.json` 残留；`mapcore\data\user.json` 的 `day`/`explore_day` 为空串 |

### 七、环境备注

PyInstaller 6.22.3 + pywin32-ctypes 通过 `python3.11.exe -m pip install --user` 装在用户目录（微软商店版 Python 3.11.9）；
系统里没有 `py` 启动器，打包务必用 `python3.11.exe -m PyInstaller`，别用 `pyinstaller` 命令（会命中 3.7.6 环境）。

## 2026-12-24 23:45 F433：公开包 `.bat` 双击闪退修复 + 改名「请勿双击_备用管理员启动.bat」+ README 陈旧提权描述纠正

### 一、老板口径

「启动.BAT双击没用吧？我双击弹出窗口就关闭了，真必须，就改个其他名字，让人不想点的，因为目前都是双击助手界面.pyw启动的。」

### 二、闪退根因（已复现）

`启动.bat` 文件本身是 **GBK(ANSI)** 编码，第 2 行却执行 `chcp 65001`（切 UTF-8 代码页）。此后脚本里所有中文路径（`启动器\`、`启动界面_任务内.vbs`）都被按 UTF-8 解码成乱码 → `if exist` 全部判不存在 → 传给 `powershell.exe -File` 的是不存在的路径 → 报错后窗口立即关闭，表现就是「弹一下就没」。

**实测复现**：把旧 bat 的路径判断单独跑一遍（`chcp 65001` + 中文相对路径），输出 `NOT_FOUND_GARBLED`，与老板现象完全一致。

### 三、改法

- **编码对齐**：`chcp 936` + 文件保存为 GBK；路径里的 `启动器\启动界面_任务内.vbs` 恢复可解析。**dry-run 实测**（只 echo 不真启动）输出命中 `WOULD_RUN_VBS: ...启动器\启动界面_任务内.vbs`，证明路径正确。
- **改名**：`启动.bat` → **`请勿双击_备用管理员启动.bat`**（老板要求「让人不想点的名字」），文件头写明用途与「本文件必须存 GBK，不能存 UTF-8」的维护红线。
- **文案纠正**：`启动器\启动界面.ps1` 两处「双击 启动.bat」改为指向实际用法（日常双击 `助手界面.pyw`）；包根运行日志 `界面日志_20261224_230144.txt` 一并清出。

### 四、它到底还需不需要（结论：需要，但不能是主入口）

`助手界面.pyw` **自身没有任何提权逻辑**——F377 已移除提权按钮，代码里只剩 `input_rights` 只读自检与「若全程 0.0 m/s 说明被 UIPI 拦」的提示。双击 `.pyw` 走系统默认关联，是**普通权限(Medium)**。

因此：

| 游戏怎么启动 | 助手该怎么启动 |
| --- | --- |
| 普通双击（Medium） | 直接双击 `助手界面.pyw`，**不需要**那个 bat |
| 以管理员运行（High） | **必须**用 `请勿双击_备用管理员启动.bat` 提权到 High，否则 UIPI 静默吞键 |

历史上 High 游戏 + Medium 助手的事故表现就是：进程都起来了、游戏一点反应都没有、全程 0.0 m/s、传送与坐骑双双失败（F428 记录）。

README 里「万一直接双击了 `.pyw`，程序会自动弹一次 UAC 请求提权」是 **F377 之前的陈旧描述**，本轮纠正为上述口径。

### 五、改动范围与回退

- **公开包**（`_publish\蓝源扫图助手_干净版_20261224_F428`）：根目录 bat 改名重写、`启动器\启动界面.ps1` 文案、`README.md`。
- **源码根未动**：源码根本来就有一套**编码正确**的启动件（`打开助手界面.bat` 用 `chcp 936`、`打开助手界面.vbs`），无此 bug；老板日常双击 `助手界面.pyw` 也落在源码根，故不改动。
- 回退：拷回 `_backup_20261224_F431_433_传送判区补件+F10不重启+入口整理\publish_F428_改动前\README.md`；bat 旧内容见同备份目录与 F429 记录。

---

## 2026-12-24 23:45 F432：定时启动中按 F10 = 人工叫停，直接收队，不再关游戏重启

### 一、老板口径

「定时启动里，按F10直接重启能修吗，和正常一件扫荡一样就行。定时一件扫荡除了我故意测试，一般是不会用到F10。」

### 二、病根

F403 给定时轮次定的口径是「扫图非正常结束 = 扫图失败 → 关游戏 → 等 8s → 重启 → 再扫」。而 F10 叫停走的是 `stop()`，它强杀进程树 → 返回码必然非 0 → `_finish()` 里 `code not in (0,)` 成立 → 直接落进 `_auto_restart_worker()`。于是「我自己按了 F10」被当成「扫图失败」。

第二个漏洞：定时启动后界面通常不在前台，F10 只能靠 `_auto_f10_watch` 后台轮询 `GetAsyncKeyState`；旧实现里观察线程的 `finally: stop_ev.set()` 挂在 `prepare_game()` 上，**准备一结束线程就退了**，正式扫图阶段按 F10 根本没人记录。

### 三、改法

- `start()` 里清 `_user_stop = False`（每轮开始重置人工停止状态）。
- `stop()`（F10 / 停止按钮 / 关窗统一入口）与 `_auto_f10_watch` 命中 F10 时，置 `_user_stop = True`。
- `_finish()` 读该标记：F403 重扫条件由 `code not in (0,) and _tried < AUTO_SCAN_RETRY_MAX` 改为 `... and not _user_stop`；人工停止时走「按正常收队」，并弹「已人工停止」信息框（不是失败警告）。
- 新增幂等 `_auto_f10_watch_stop()`：`_finish()` / `_auto_abort()` 收队时统一收线程，不留后台空转；`prepare_game()` 成功、重启准备成功后**继续保留**观察线程，覆盖正式扫图阶段；重启准备期间按 F10 则直接收队、不再继续重扫。

### 四、验收与未动

- `py_compile` OK；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0。定时链「到点后按 F10 是否真收队」需真机到点复核（与 F430 同口径，程序侧已闭合）。
- **未动**：`AUTO_SCAN_RETRY_MAX=1` 的「真失败才重扫一次」口径、`prepare_game()`/`_auto_go()`/`_auto_abort()` 主流程、手动一键扫荡的 F10 路径。

---

## 2026-12-24 23:45 F431：前置传送「连续失败熔断」+ `reg_sift.py` 缺件可见化

### 一、老板口径

「传送失败 2 次后原地继续，这条可以的，但是，为什么会传送失败，源码版本没问题的，开头传送两次失败可以忍受。如果一直传送失败，传送逻辑就断开了。」

### 二、为什么会传送失败（三层根因，按命中率排序）

1. **公开包缺 `reg_sift.py`（真凶，只影响公开版）**
   `mapsafe.sift()` 用 `subprocess.run([sys.executable, "reg_sift.py", zone, tag], cwd=HERE, ...)` 起**子进程**做底图 SIFT 配准。而 F427 的取件口径是**从 `助手界面.pyw` 出发做 import 闭包**——`reg_sift.py` 属于**运行期子进程依赖，不是 import 关系**，所以闭包里根本没有它，没被取进公开包。
   子进程起不来 → 子进程 `json` 输出不存在 → `json.load(...)` 抛错被 `except` 吞掉 → 直接 `return 0, {}, []` → 上层读成 `inliers = 0` → 判区失败 / `传送兜底：跨区前置失败（unknown）` → 前置传送归位失败。
   **源码版一切正常，正因为这个文件本来就在源码目录里** —— 这正好解释老板「源码版本没问题的」。
2. **权限不同级**：助手 Medium / 游戏 High 时，传送点击被 UIPI 静默丢弃，表现为「点了没反应」，不是「传送失败」。F428 已修提权链。
3. **冷却期假象**：`TP_RETRY_COOL = 90s` 内重复进前置传送会改走 `_wait_pos_stir(24.0, ...)` 原地扰动等定位，观感也像「传不动」。

### 三、改法（保留老板认可的口径，只堵「一直失败」）

- `mapsafe.py`：新增 `_REG_SIFT_WARNED` + `_runfile_guard()`，`sift()` 开头检查 `reg_sift.py` 是否存在；缺件时**只打印一次**明确错误（`[F431] ✖ 安装包不完整：缺 fly_sweep\reg_sift.py` + 影响面 + 处置建议），不再把「子进程起不来」伪装成「认不出区域」。
- `fly_sweep.py`：新增 `PRE_TP_GIVEUP = 3`、`_PRE_TP_FAILS`、`_PRE_TP_DISABLED`。
  - 开头 2 次失败 → **照旧不阻断、沿用当前视角继续**（老板明确认可，不动）。
  - 连续到第 3 次失败 → 本轮**熔断**，后续 `pre_task_reorient()` 直接短路返回 `False`，只打一行「本轮已熔断 → 沿用当前视角」，不再每段起手都空转 2 次传送。
  - 熔断是**进程级**：下一次开扫重新计数；任一次成功即清零。
- 公开包补 `fly_sweep\reg_sift.py`（8728 B）。

### 四、验收与未动

- `py_compile` OK（`fly_sweep.py` + `mapsafe.py`）；公开包件齐；`selfcheck.py` PASS。
- **未动**：`PRE_TP_TRIES = 2` 原值、`_tp_relocate_scan()` 的换门/冷却/`_ensure_zone` 跨区前置全链路、`TP_RETRY_COOL`、分区传送失败「原地拉网」口径。

---

## 2026-12-24 23:05 F430：定时启动「游戏刚起来就被关掉重启」根因修复 + 公开版扫图数据清零

老板原话：「有问题，定时启动后，游戏启动，结果直接触发重启了，之前还没这问题，你修改优化后反而出问题了」＋「公开版带了我今天的扫图数据，正常应该是干净的扫图数据的」。

### 一、根因：不是启动链改坏，是发布包从来就缺 `templates\`

`fly_sweep\temp\auto_sweep.log`（22:41，公开版现场）：

- `22:41:2x` 拉起启动器 `launcher.exe --remote-debugging-port=19222` → 点「启动游戏」成功 → 进程 2s 起来、窗口 8s 就绪（启动链本身没问题）；
- `22:41:36` 进游戏 `FAIL｜缺模板 templates\btn_start_journey.png / btn_start_journey_local.png`；
- `22:41:56` 救场按 F403 判「现场认不出（未识别到更新界面 0.000；开始旅程 0.000；3D 未识别）」→ 第 1/2 次关游戏重启；
- `22:42:27` 同样缺模板 → `22:42:48` 第 2/2 次重启；`22:43:39` 用满 2 轮停手。

结论：`templates\` 是 **F427 打包时整目录漏拷**（构建日志 `_archive\_build_clean_20261224.log` 只记录了根文件、56 模块、mapcore 5355、data 13、maps 6、assets 37，**没有任何 templates 记录**）。F428/F429 只补了启动链、没收这个目录；而公开版从 F427 起就没真正跑通过定时扫图链路（F428 前是 Medium 吞键，F428/F429 只验收了「界面以 High 启动」，没人跑过定时到点），所以这个洞一直没暴露。核对：源码版 `fly_sweep\templates` 42 个文件，旧公开包 0 个文件。

### 二、改法：缺件＝安装包不完整，不许当「认不出界面」重启

- `auto_sweep.py` 新增 `TPL_REQUIRED` 与 `tpl_precheck(logf=None)`：
  - 硬条件：`btn_start_journey.png` / `btn_start_journey_local.png` **至少存在一张**，都缺 → 返回 `False`，消息写明「安装包不完整：缺模板 templates\…（templates 目录应随包发布；缺它无法识别登录页「开始旅程」，重启游戏也修不了）」；
  - 软条件：`age_rating.png`、`upd_confirm.png`、`upd_doing.png` 缺失只 `[warn]`，不拦流程（对应识别降级）；
- `prepare_game` 第一步先跑 `tpl_precheck`，失败直接 `return False, msg + "（按 F430 口径不做重启救场）"`，**不进 `_prepare_once`、不进救场、不关游戏、不重启**；
- F403 的 `update/unknown` 判据、`rescue_tries=2`、`UPD_STALL_SEC` 等全部保持原样，只用「包缺件」这一条把误判路径掐掉。

### 三、公开版清零（发布包不再带老板的扫图数据）

- 补 `fly_sweep\templates\`：顶层 20 + `_legacy` 6 = 26 个文件（`_cand`/`ref` 代码未引用，不带）→ `tp_map.py:257` 的 `_legacy/tp_*.png` 回退可用；
- 包内 `auto_sweep.py` 打同口径补丁（保留包内脱敏行 `AZ_ASSIST_SETTINGS` = env + `C:\AzurAssistant`，保持 LF/BOM 不动结构）；
- 删除 19 个扫图数据 / 运行态文件：`records\sweep_xysg.json`、`marks\{cov_live,explore_live,hg_pos,sparkle_state}.json`、`marks\pose_events.jsonl`、`marks\sparkle_{live,log,tracks}.jsonl`、`marks\sparkle_summary.txt`、`boundary_hits.json`、`collide_hits.json`、`danger_grid.json`、`temp\{ui_instance,auto_sweep,ui_buttons}.json`、`temp\ui_single.log`、`fly_sweep\temp\{auto_sweep.log,ui_mini.log}`；
- 删除 `marks\explore\` 下 2 张今日探索截图；清除 2 个 `__pycache__`（含 22:51 生成的 `.pyc`）；
- 保留（属程序资产，不是老板扫图记录）：`marks\nodes_*`、`tp_truth`、`tp_scan_xysg`、`zoom_limits`、`apm_xcheck`、`sparkle_map_segments`、`world_city_*.png`、`home_world_btn.png`、`tp_points.json`、`panel_*.json`、`boundary_calib.json`、`bound_policy_rules.json`、`mapcore\data\user.json`（全空模板）、`界面配置.json`（含打赏地址 `https://ifdian.net/a/momokey`）。

### 四、校验

- 源码版 `auto_sweep.py` `py_compile` OK，`tpl_precheck()` → `(True, 模板齐全)`；
- 包内 `auto_sweep.py` `py_compile` OK；包内 `templates` 21 项（20 文件 + `_legacy`）；
- 新 zip `蓝源扫图助手_干净版_20261224_F428.zip`：2449 条目（2439 文件 + 10 目录）、182.0 MB、`.log` 0 条、`.pyc`/`__pycache__` 0 条、`sweep_xysg`/`cov_live`/`explore_live`/`hg_pos`/`sparkle_state`/`boundary_hits`/`collide_hits`/`danger_grid`/`pose_events`/`auto_sweep.json` 均 0 条。

### 五、未做 / 未验证

- 真机定时到点全链路未跑（只证「缺件→不再重启」这条路径闭合）；`templates\upd_confirm.png`（12-24 12:46）与 `upd_doing.png`（12-24 13:27）为老板当日新样本，已随包发布；
- 源码版 `marks` / `records` 等老板本机数据**一字未动**，清零只针对公开包。

## 2026-12-24 22:30 F429：公开版根目录单一入口 + 打包残留清理 + `_publish` 归拢

老板原话：「启动太多了，让别人怎么分得清，是必须的话，根目录只保留一个，其他移到其他目录」。

### 一、包根只留一个双击入口
- 新建 `启动器\`，把 `启动界面.ps1`、`启动界面_任务内.vbs` 移进去；包根只剩 `启动.bat` 一个可双击物。
- `启动.bat`：`set "L=%~dp0启动器"`，优先 `wscript.exe "%L%\启动界面_任务内.vbs"`，否则隐藏 `powershell.exe -File "%L%\启动界面.ps1"`；`启动器\` 不存在时回退包根（兼容旧布局）。
- `启动器\启动界面.ps1`：`$here` 不再取脚本所在目录，改为 `$MyInvocation.MyCommand.Path` 所在目录向上最多 3 层，找第一个含 `助手界面.pyw` 的目录作为包根，再 `$gui = Join-Path $here '助手界面.pyw'`。
- `启动器\启动界面_任务内.vbs`：同目录找不到 `启动界面.ps1` 时，回退到 `here\启动器\启动界面.ps1`；注释改为纯 ASCII（VBScript 按 ANSI 读，中文注释会破坏字节）。
- `助手界面.pyw`：新增 `_launcher_ps1()`（优先 `HERE\启动器\启动界面.ps1`，回退 `HERE\启动界面.ps1`），`_f369_self_route()` 两处 `relaunch_elevated` 调用改用它。
- `README.md`：目录结构重写为「`启动.bat` 唯一双击入口 / `启动器/` 内部文件不用管」，目录名带 `_F428`。

### 二、打包残留清理（F428 的疏漏）
F428 的 zip 里混进了上一轮真机实测的痕迹，本次清掉：
- `fly_sweep\fly_sweep_20261224_2117*~2120*.log` 6 个 + `fly_sweep\fly_sweep_主日志_20261224.log`
- `temp\ui_instance.json`、`temp\ui_single.log`
- `fly_sweep\temp\auto_sweep.json`、`ui_buttons.json`、`ui_mini.log`
- `fly_sweep\__pycache__`、`fly_sweep\mapcore\bsm\__pycache__`

### 三、`_publish` 根目录归拢
- 新建 `_publish\_archive\`，移入 `_backup_20261221_改名前`、`_backup_20261222_F368_stalelock`、`_build_clean_20261224.log`。
- 根目录现只剩：`蓝源扫图助手_干净版_20261224_F428\`（目录）+ `蓝源扫图助手_干净版_20261224_F428.zip`（182.0 MB，2441 条目）。

### 四、实测
- 包目录双击 `启动.bat` → `pythonw3.11.exe` 完整性 `High (S-1-16-12288)`，`ui_mini.log` 正常 `load_cfg ok` / `restore ok`。
- 新 zip 解压副本（`temp\verify`）双击 `启动.bat` → 同样 `High (S-1-16-12288)`。
- `py_compile` OK；`启动界面.ps1` PowerShell 解析 0 错误；包内 `MSN` / `C:\Users` 命中 0。

### 五、回退
备份：`backup\_backup_20261224_F429_root_single_entry`（含改前 `README.md`、`助手界面.pyw`、`启动.bat`、`启动界面.ps1`、`启动界面_任务内.vbs` 与四账原件）。

## 2026-12-24 21:58 F428：干净公开版启动链丢失导致"Medium 助手被 High 游戏 UIPI 吞键"——修提权入口、重出干净版

老板口令：「1，索引， 把干净公开版遇到的问题记录下来，然后删除了现在的，修复BUG,你在输出一个没有BUG的，我在测试。」

### 现象（老板实测原话）

- 「开始无法运行，不会传送，检测到没有坐骑，不会自动坐上去。」
- 对应日志（`_publish\蓝源扫图助手_干净版_20261224\界面日志_20261224_211950.txt` 与 `fly_sweep\fly_sweep_20261224_211951.log`）：
  - `⚠ 输入权限自检未通过：游戏 AzurPromilia.exe(High 高) 权限高于助手 pythonw3.11.exe(Medium 中)，SendInput 不报错但游戏收不到键`
  - `[21:20:10] 传送兜底：跨区前置失败（unknown）→ 不盲点传送，交上层` / `⚠ 前置传送归位未完成 → 沿用当前视角继续（不阻断任务）`
  - `[21:20:16] ensure_fly 结束：未坐上能飞的坐骑（3 轮）` / `空格×3 没召唤出坐骑` / `召唤后姿态 pose=walk`
  - `✖ 未能确认飞行坐骑（走路姿态）→ 中止本轮扫图`
  - `[21:20:36] 输入前前台确认失败：30秒内连续三次置前被其他操作打断` / `PrintWindow 返回空帧(ret=0)` / `BitBlt occluded`

### 根因（不是主链代码坏了）

- 干净版把计划任务名改成 `蓝源扫图助手_公开版_默认启动`（`input_rights.TASK_NAME`），但**系统里从未注册过这个任务**，`schtasks` 查询直接 `ERROR: The system cannot find the file specified`。
- F427 打包时按 import 闭包取件，**提权启动链不是 import，所以整条链路没被带上**：包内缺 `启动界面.ps1` 与 `启动界面_任务内.vbs`，而 `启动.bat` 只是 `pythonw 助手界面.pyw` 直启。
- 于是 `_f369_self_route()` 命中「计划任务不存在 → 不动作」分支，进程以 **Medium** 起来；游戏由 PCLauncher 以 **High** 起来，Windows UIPI 把 Medium 进程的 SendInput **静默丢弃**（不报错），表现为：点开始没反应、不传送、空格召唤不出坐骑、判成走路姿态后中止。
- 附带问题：探测解释器时按 PATH 顺序会先命中没有 `cv2` 的 Python；README 写着「不需要管理员权限」，与 High 游戏现实直接冲突。

### 改法（源码版一字未动，全部只改 `_publish` 副本）

1. 新增 `启动界面.ps1`（F428 版）：检测到非管理员 → `Start-Process -Verb 'RunAs'` 自我提权重开 → 提权后再探测解释器（`tkinter+cv2+numpy+PIL+itertools.batched`）→ F210 风格单实例 → 无窗 `Start-Process pythonw 助手界面.pyw`。**不依赖任何预注册计划任务**。
2. 补齐 `启动界面_任务内.vbs`（隐藏窗口调 `.ps1`），`启动.bat` 改为 `wscript` 走 vbs → ps1 提权链，失败才 `/min powershell -File 启动界面.ps1`。
3. `助手界面.pyw::_f369_self_route`：计划任务不存在时不再静默返回，改为 `input_rights.relaunch_elevated()` 请求管理员重启（优先 `powershell -File 启动界面.ps1`，回退 `pythonw 助手界面.pyw --f428-elevated`），带 `--f428-elevated` 标记防死循环，两条路径都写日志。
4. 解释器探测顺序改：`FLY_PY` → **微软商店版 `WindowsApps\pythonw3.11.exe`（老板机实际在跑这个）** → python.org 标准安装 → PATH → `py -c sys.executable`；单次探测超时 20s→10s。
5. 界面内 7 处旧入口/权限文案（`打开助手界面.bat`、桌面快捷方式、"以最高权限重开"）统一改为「双击包内 `启动.bat`（UAC 点"是"）」。
6. `README.md`：`不需要管理员权限` → **`需要管理员权限（双击 启动.bat 会弹 UAC，务必点"是"）`**，新增「为什么必须用管理员权限启动」小节讲 UIPI；目录结构补 `启动界面.ps1` / `启动界面_任务内.vbs`。

### 校验

- `py_compile` OK；AST 关键符号齐备（`_f369_self_route` / `_single_instance` / `_boot_rights_show` / `_rights_audit`）；主链 8 模块 import 全 OK（`input_rights` `pose_state` `tp_teleport` `tp_goto` `zone_lock` `heading_local` `nav_locate` `mapcore`）。
- 端到端实测：双击 `启动.bat` → 界面进程完整性级别 **`S-1-16-12288` High**，与 `AzurPromilia.exe`（High）同级 → UIPI 吞键条件已消除；解释器探测 3.0s 完成，选中 `WindowsApps\pythonw3.11.exe`。
- 包体：2446 文件 / 275.8 MB（清掉 `__pycache__` 与 40 张运行残留截图，截图移至 `backup\_backup_20261224_F428_clean_fix\_运行残留`）。
- 备份：`backup\_backup_20261224_F428_clean_fix`（改前原包 2551 文件 / 404 MB）。回退＝删 `_publish\蓝源扫图助手_干净版_20261224_F428` 整个目录。

### 未验证 / 待老板实测

- **真机真跑扫图未验**：传送、坐骑召唤、飞行确认这三项必须在游戏前台实测，本轮只证到"界面以 High 启动"这一前提条件成立。
- 前台抢占：日志里 `30秒内连续三次置前被其他操作打断` 是测试时助手界面自己抢前台，实测时请最小化助手窗口再让游戏前台。

---

## 2026-12-24 21:04 F427：公开版发布包重建（干净版 20261224）+ 删除旧公开版

老板口令：「1.索引，新开文件夹，源码版的不动，必要整理，你出个干净版的，之前出过公开版，把那个删除了。」

### 索引结论（feat_index 反查公开包/打包/发布/公开版/清理）

- 公开版相关：F365（UI 打赏入口走 `界面配置.json`）、F367（爱发电地址落地）、F377（开发者版打赏兜底）、
  F366（定位补死洞，`公开版` 关键词只在这里出现，与打包无关）、F144（打包）、F367（发布）。
- **没有任何一条台账规定过「发布包怎么取件」** —— 这是这次重新定义的口径：**按 import 闭包取件**，不是按文件名手挑。
- F366 记的「清理版本没动坏定位」与此呼应：清理本身不伤定位，但旧包是按白名单挑的，**主链新增模块不会被自动带上**。

### 体检 → 重建（源码版一字未动）

- 取件：从 `助手界面.pyw` 做 import 闭包 → 56 个主链模块。旧公开版 41 模块里**缺 23 个可达模块**
  （`auto_sweep` `digit_ocr` `qiwo_zone` `tp_map` `tp_teleport` `tour_route` `corridor` `fill_sweep`
  `gap_sweep` `node_plan` `shadow` `terrain_guard` `tasknotify` `mapdata` `mapsafe` `icon_blob`
  `homegate` `reg_g2` `zoom_work` `block_done` `bigmap_check` `tp_goto` `tp_ring6`），旧包已落后主链。
- 必清：`__pycache__`/`*.pyc`/`*.bak*`、`temp/`、运行日志、`mapcore` 下 5 个 `*_bak_*` 地图备份（151.9 MB）、
  `marks` 66 项调试图与测量残料、`sparkle_*.jsonl` + `pose_events.jsonl` + `sparkle_summary.txt` 清空为初始态。
- 必要整理（只改干净版副本）：`sparkle.py` 的 `DEFAULT_LOG`/`DEFAULT_STATE` 去 `J:\GAL` 硬编码；
  `qiwo_zone.MAP_JSON` 清空只留 `FLY_QIWO_MAP`；`tp_map.USER_SRC` 移本机调试图；`aa_ui.AA_ASSETS` /
  `auto_sweep.AZ_ASSIST_SETTINGS` 改 env + 中性默认；`PY_CANDIDATES` 去 ALAS 3.7 硬编码（改 `FLY_PY` + `sys.executable`）；
  互斥体与计划任务名加 pub 标识。
- 新写 README（无 AIGC 元数据、Python 3.11 64 位、无需管理员、无显卡依赖、PrintWindow/BitBlt 限制、16:9 适配）、
  `启动.bat`（pythonw→py -3w 回退）、`requirements.txt`。打赏地址 `https://ifdian.net/a/momokey` 保留。
- 终态 **2423 文件 / 275.8 MB**，zip 182.0 MB；`py_compile` 全绿；用户名 `MSN` 0 处、`C:\Users` 0 处。
- 删除：`_publish\蓝源扫图助手_公开版_20261221` + 3 个 zip（主包/旧包/作废包）。

---
## 2026-12-24 18:23 F420/F419：F382 真距离通道接通但默认关闭（对照测试）+「换真 OCR 当门到底漏几条」复核

老板两条口令：「1.索引，换成真 OCR 当门会漏掉 12 条真点，漏掉的我瞅瞅，2.F382 做了，但是别上线，作为对照测试。」

### F419 只读复核：真会漏 **7 条**，不是 12 条

- **12 条是"全量口径"**：基线（白色计数门）放过、而「数字串 + 右侧 m」读不出的真点共 12 条。
- **其中 5 条不受换门影响**：分数 ≥ `DD_GATE_DIRECT=0.93` 走直通段，直通点是先过 `geom_lock`，几何锁 PASS 就直接收，**根本不进 `dd_struct_ok`**；换 OCR 门它们照样放行。
  例：`sp_20261224_092945899_fls_dd2_sc096`、`092947034_fls_dd5_sc097`、`102734628_fls_dd3_sc096`、`141436136_fls_dd1_sc096`。
- **真会漏的 7 条**（把 `dd_struct_ok` 运行期换成真 OCR 门后实测）：全部落在中段 `0.85 ≤ sc < 0.93`，**几何锁全部 PASS**，靠的就是白色计数门那一条才进来：
  `093630598_fls_dd5_sc090`、`105921566_xysg_dd4_sc091`、`105923924_xysg_dd6_sc086`、`112554691_xysg_dd4_sc092`、`112554716_xysg_dd4_sc092`、`113818066_xysg_dd4_sc090`、`113819323_xysg_dd4_sc087`。
- 这 7 条 OCR 全灭：5 条 `no_digits`，另 2 条读出 `s=125 m=125 conf=0.884` 但**右侧 m 块没检出**（`why=no_m`）。看图确认：这些样本的数字条本身模糊/被描边，不是 m 窗口逻辑的锅。
- 换门总体：真 48/67、假 0/332 —— **假点一条没多挡，真点掉 7 条**，所以真 OCR 不能直接替换白色计数门，只能做并集（真 63/67 = 94.0%、假 0/332）或旁证。
- 拼图：`output\f418_ocr_gate12\f419_real_miss_sheet.png`（7 条真会漏）、`f418_ocr_gate_12_true.png`（12 条全量）、单图在 `crops\`。

### F420 改法：接通真距离，默认不落点

- `sparkle_watch.py` 新增 `ocr_dist_m(img, bx, by, bw, bh)`：严/松双掩码各读一次，`conf ≥ DIST_OCR_MIN_CONF(0.70)`、`s>0` 才收；两通道差 ≤ 8m 取均值（`why=agree`），否则取高 conf（`why=single`），都不行记 `no_read`。纯只读，不判定不落点。
- `live_tap(dets, st, img=None)`：新增可选当前帧；**开关关着时那段循环内代码整段不执行**，行为与 F382 落地版一字不差。
- 三态开关：`FLY_SPARKLE_DIST_OCR`（默认 `0`=关）/ `FLY_SPARKLE_DIST_OCR_MODE`（默认 `record`）。
  - 关 → 落点 = 玩家位置 + `az` + `conf_m=250`，账里无新字段；
  - `record` → 落点完全不变，只多 `dist_ocr / dist_conf / dist_why` 三个对照字段（**这就是"对照测试"**）；
  - `apply` → 才把 OCR 米数喂给 `ui_guess_world()` 算世界坐标（属上线动作，默认不启用）。
- `embed_map.live_append()` 增加 `extra=None`，只往记录里补字段，不改落点、不改 `gap_m`、不改任何读账逻辑。

### 验收

- `py_compile` OK（`sparkle_watch.py` + `embed_map.py`）。
- 8 帧离线三模式对照（`temp\f420_ab.py`，拦 `live_append` 看真实入参）：
  - 默认关：8/8 落点 = 玩家位置、`conf_m=250`、无 extra 字段 —— **与改前一致**；
  - `record`：落点与默认**完全一致**，5/8 带出 `dist_ocr`（49/20/21/22/77m），3/8 `no_read`；
  - `apply`：落点距玩家 49/20/21/22/77m，与 OCR 读数一一对上，`conf_m` 随之变 9.4~36.4。
- `check_funcs.py` 335 项全中 / `MISS 0`（新增 F419、F420 两条生效项）。`selfcheck.py` / `feat_audit.py` 见下。
- **未动**：`accept_img` 门槛、`dd_struct_ok`、几何锁、`sparkle_live.jsonl` 读账逻辑、任何上线默认值。
- **回退**：拷回 `backup\_backup_20261224_F420_dist_ocr_ab\sparkle_watch.py` 与 `embed_map.py`（另存同目录 `*.bak_20261224_F420`）。

## 2026-12-24 15:10 F405：闪光数字门 2→3 字符 + 几何圈圈锁 + 直通通道补证据 + 虚标按真实距离渐淡

老板五问一次落地（点名 `fls 2268,4412`、`4718,2044` 两朵花被当闪光上图）：

- **查明两条后门**（都不是靠"像"，是靠判据缺口）：
  - `2268,4412`：score 0.866 / purple 0.094 → 走 `accept()` 通道 2（`purple≥PURPLE_STRONG 0.04` 且 `score≥S_STRONG 0.85`），**该通道只查紫色不查数字**；植物高光两块碎片被 `distance_digits()` 数成 dd=2，正好等于旧 `DD_MIN_LEN=2`，于是 `dd_ok=True` 过闸。
  - `4718,2044`：score 0.865 / purple 0.152（比真图标还高）→ 同一通道；下方「是，93m」的树影/残字被数成 3 个字形过闸。
- **数字门加严**：`DD_MIN_LEN 2 → 3`（老板口径「10m 起步，就算三个字符」）。`FLY_SPARKLE_DD_MINLEN=2` 可回退（9m 这类两位形态）。
- **新增几何圈圈锁** `geom_lock()`（老板附图「圈圈判定.jpg」）：内圈 `GEO_R=0.85×max(w,h)` 量紫心 in_z、外环 1.15~2.0 倍量孤立性 out_z，`conc=in_z/(out_z+0.005)`；门槛 `GEO_Z_MIN=0.012`、`GEO_CONC_MIN=3.0`。标定：真图标 conc 3.5~5.0，两朵误标花 2.68 / 2.33。`FLY_SPARKLE_GEO=0` 可关。
- **直通通道不再一刀切**（老板：「当初为什么设立的？别一刀切了」）：F132 设立它是为了不误杀真闪光（真图标 0.910~0.979 / 空场景 0.771~0.833）。F405 保留直通但要求「几何锁或数字门至少一条成立」，两条都不成立才拒；落地为 `accept(score, purple, dd_ok=None, geo_ok=None)`，旧调用不传证据仍按旧行为，回归脚本不受影响。
- **DD_STRUCT 补收通道同样加锁**：`judge()` 里 reject 候选按数字门补收那条路，现在必须先过 `geom_lock()`，「花 + 两个高光碎片」不能再从补收后门溜进来。
- **虚标按真实距离渐淡**（老板：「超出 100m 后进一步减淡，150m 几乎看不见」）：`embed_map.py` 新增 `soft_alpha_for(dd_len, gap_m)`，主档位取现场 `gap_m`——实测 3850,4434 距 134m 却只数到 3 个字形，按字符数分档会漏减淡。距离档 `SOFT_DIST_DEFAULT="100:0.74,150:0.18,99999:0.10"`，字符档 `3:0.74,4:0.18,5:0.10` 只做老记录兜底；`cluster()` 与 `MERGE_PX` 合并簇都取簇内最远档位；v=1 精确标不透明不受影响。
- **样本账本加证据字段**：`samples.jsonl` 每条加 `geo / geo_in / geo_out / geo_conc`，命中与 reject 都记（reject 走 `_LAST_GEO`），后续可离线复核几何锁。
- 改前备份：`backup\_backup_20261224_F405_dd_geom\`（sparkle_judge.py / embed_map.py / sparkle_watch.py / 助手界面.pyw）、`backup\_backup_20261224_F405_dd_geom_ledger\`（四账）。

离线回算（361 条真实样本，重放 `accept_img`）：

| 判据 | judge 保留 | reject 误放 | 点名 2268,4412 | 点名 4718,2044 |
| --- | --- | --- | --- | --- |
| 旧（2 字符 + 直通） | 57/57 = 100% | 1/308 = 0.3% | 收 | 收 |
| 新（3 字符 + 几何锁 + 直通补证据） | 53/57 = 93.0% | 1/308 = 0.3% | **拒** | **拒** |

被新判据挡下的 4 条 judge 样本里，2 条是本次点名误标，1 条 `sc=0.918 ddlen=2 conc=4.01` 疑似真「Nm」两位距离（几何锁过、数字门不过），已留作回退依据。

自检：`py_compile` embed_map.py / sparkle_judge.py OK；`check_funcs.py` 332 项全中（F405 已入账）；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0；`feat_audit.py` 无新增漏记。虚标实测：`194.5m→alpha 0.10`、`134.2m→0.18`、`20.8m→0.74`、`30.0m→0.74`。

## 2026-12-24 13:55 F404：等更新按「进度在不在动」续期 —— 600 秒到点不放弃，800 秒的大更新照样等到底

老板 2026-12-24 原话：「等满 600 秒仍未下完 → 本轮放弃，不重启， 然后干嘛？600 秒过去后，怎么办？有可能更新太长，假设更新了 800 秒」

### 老板问的是 F403 的空档

F403 只写了「等满 600s 没下完 → 本轮放弃」，没写「600 秒到了那一刻到底发生什么」。实际行为是：`_wait_update_done` 墙钟到点返回 False → `prepare_game` 直接 `return False, "游戏仍在更新…放弃本轮"` → UI `_auto_abort` 记「定时扫图放弃」、状态栏「本次放弃」、**弹 warning「定时扫图未开跑」**，游戏保持更新界面不动，等下一轮定时或人工。**功能上没错，但 600 秒是个跟下载速度无关的魔数**：800 秒的更新会在 600 秒被砍掉，白等一轮。

### 改动（auto_sweep.py）

- 新增常量：`UPD_STALL_SEC=180.0`（停滞多久判卡死）、`UPD_HARD_MAX=3600.0`（单次更新硬顶）、`UPD_MOVE_PCT=0.3`（进度百分点阈值）、`UPD_MOVE_PIX=2.0`（画面灰度差阈值）、`UPD_TOP_PCT=97.0` / `UPD_TOP_STALL_MUL=3.0`（到顶部后停滞阈值放宽 3 倍，给「下载完 → 校验/安装」阶段留时间）。
- 新增 `_frame_sig(frame)`：每 8 像素取一点的灰度指纹，只用于「滑块取不到时」判断画面是否还在变。
- 拆出 `_update_progress(frame) -> (hit, pct, note)`；`_update_screen(frame)` 改为它的薄包装，**F402 的对外接口和返回形状不变**。
- `_wait_update_done` 重写：返回从 True/False 改成四态字符串 `done / stalled / timeout / stop`；判活逻辑 = 进度**相对基线**涨够 `UPD_MOVE_PCT` 就续期（比上一帧比会漏掉慢速下载，见 DEV_NOTES 教训），滑块取不到时退回画面指纹；停滞 ≥180s → `stalled`；总时长 >3600s → `timeout`。
- `prepare_game` 编排：`done` → 重跑一次进游戏链（`RESCUE_REGRAB=1`）；`stalled` → **按「认不出界面」同类**去关游戏重启（客户端自己续传）；`timeout` → 本轮放弃；`stop` → F10 收手。`DEFAULT_CFG` 新增 `upd_stall` / `upd_hard_max`，`selftest` 打印新口径。
- **主链也一起改**：`_update_watch`（`click_start_journey` / `click_any_until_world` 共用的更新等待）原来同样是「等满 `update_wait=600s` → 返回 timeout、不放行主链」。F404 同步改成同一套判活：进度在动就一直等，连续 180s 停滞或总时长超 1 小时才 timeout；`update_wait` 退化为日志里的等待基数。补 7 项打桩 `temp\f404b_watch_test.py` 全 PASS（800s 不砍 / 卡 30% 判死 220s / 超 1 小时硬顶 / 无滑块画面在动不砍 / 无滑块画面静止判死 / `update_detect=False` 不介入 / `_update_screen` 仍两元组）。
- `temp\auto_sweep.json` 补 `"upd_stall": 180.0`、`"upd_hard_max": 3600.0`（旧文件备份 `temp\auto_sweep.json.bak_F404`）。

### 验证

- 改前备份：`backup\_backup_20261224_F404_update_progress_renew\`（auto_sweep.py / auto_sweep.json / 四账）。
- 离线打桩 `temp\f404_wait_update_test.py`：**17 项全 PASS** —— 800s 长更新→done(804s)、30% 卡死→stalled(180s)、一直涨但超 1 小时→timeout(3603s)、99.5% 后走安装→stalled(2040s)、极慢但在动→done(1203s)、无滑块有动画→done(705s)、F10→stop，外加常量/配置/接口 10 项。
- 打桩抓出两个真 bug（已修）：①「和上一帧比」导致慢速下载永远达不到 0.3% 阈值 → 改成累积基线；②99% 之后停滞被当卡死 → 顶部放宽 3 倍。
- `check_funcs.py`：332 项全中（F404 已入账）；`selfcheck.py`：PASS 5 / WARN 2 / FAIL 0。

## 2026-12-24 13:48 F403：救场重启判据改正 —— 认得出更新就永不重启，认不出界面 / 扫图失败才重启

老板 2026-12-24 原话：「1.索引，我们之前，无法确定更新，所以有2次十分钟的死板重启，修正这个，现在能识别更新了，重启条件就改成无法识别，扫图失败，重启」

### 先查台账

- `FEATURES.md` F398（2026-12-24 09:09）第 ③ 项写死：「启动失败且游戏在跑 → 先等更新 10 分钟 → 关游戏窗口重启，最多 2 轮」；`REQUIREMENTS.md` 同日同口径。
- 那条规矩的前提是「认不出更新」—— 当时 `_progress_bar` 在真机更新页判 False、「开始旅程」0.607 也不中，程序确实没别的办法。**F402（13:35）之后这个前提已经不成立**：更新界面能认出来、进度能估出来、更新结束也能判。留着旧的死等就是主动打断下载。
- 旧的 `_wait_update(sec, logf)` 就是把 600 秒睡满、每 60s 记一条进度条日志，注释里自己写着「先等更新」，属于盲等。

### 改动（auto_sweep.py）

- **删掉** `_wait_update`（固定等 10 分钟那段）。
- 新增 `_rescue_probe(sec=RESCUE_CONFIRM, logf)`：启动失败后先看现场，每 `RESCUE_CONFIRM_GAP=4.0s` 抓一次客户区真帧，只读不点，返回 4 种结论 ——
  - `ready`：认出登录页「开始旅程」（≥`MATCH_THR_LOOSE`）或 3D 小地图圆环 → 现场其实已就绪，**直接放行，一次都不关游戏**；
  - `update`：连续 `UPD_PANEL_STREAK=2` 帧认出「更新中」→ 在下载；
  - `unknown`：等满 `RESCUE_CONFIRM=20.0s` 仍认不出任何已知界面（黑屏/卡死/陌生弹层）→ **这才是该重启的场合**；
  - `stop`：F10 叫停。
- 新增 `_wait_update_done(sec=RESCUE_WAIT, logf)`：认出更新后原地等更新界面消失（连续 2 帧不命中「更新中」算下完），只读画面，F10 可打断；超时返回 False。
- `prepare_game` 编排重写：一次进不去 → 看现场 →
  - `ready` → `mark_entered` 放行，「（救场现场确认已就绪，未重启）」；
  - `update` → **不关游戏、不重启**，等更新下完（上限 `rescue_wait=600s`），下完重跑一次进游戏链（`RESCUE_REGRAB=1`）；重跑后又说在更新 / 已重跑过 → 本轮放弃，**绝不打断下载**；**更新等满上限也放弃，不重启**；
  - `unknown` → `close_game(close_launcher=False)` → 等 `RESCUE_AFTER_CLOSE=8.0s` → 重跑，最多 `rescue_tries=2` 轮；
  - 全程每拍 `stop_requested()`，F10 立即收手。
- 常量口径：`RESCUE_WAIT` 从「等更新的固定时长」改成「认得出更新时的等待上限」（值仍 600.0）；新增 `RESCUE_CONFIRM=20.0`、`RESCUE_CONFIRM_GAP=4.0`、`RESCUE_REGRAB=1`；`RESCUE_TRIES=2` 只对「认不出界面」生效；`DEFAULT_CFG` 新增 `rescue_confirm`；`selftest` 打印换成 F403 口径。

### 改动（助手界面.pyw，扫图失败自愈）

- 新增 `AUTO_SCAN_RETRY_MAX = 1`。
- `_finish`：定时轮次 `code != 0`（扫图非正常结束）且未用满次数时 → 起后台线程 `_auto_restart_worker`（关游戏 → 等 8s → `prepare_game` → 成功 `_auto_go` 重扫），**这一轮先不弹模态框**（弹窗会卡住 `root.after` 重扫链，F399 的老教训），重扫次数用尽才弹。
- `_auto_worker`：每轮到点触发 / 手动试运行开头清零 `_auto_scan_retry`；重扫阶段不复位，保证最多重扫 1 次。
- `_auto_restart_worker`：挂 `_auto_f10_watch`，F10 主动停止走 quiet，不弹警告；手动点「开始」失败不触发重扫。

### 配置

- `temp\auto_sweep.json` 补 `"rescue_confirm": 20.0`（旧文件备份 `temp\auto_sweep.json.bak_F403`）。`rescue_wait` 仍是 600、`rescue_tries` 仍是 2，只是含义变了。

### 校验

- `py_compile` OK（`auto_sweep.py`、`助手界面.pyw`）。
- 离线打桩 12 项全 PASS（不动真机、不点键鼠、不关游戏）：现场已就绪→不关游戏；认出更新→不关游戏且重跑进入；认不出→只关一次游戏重启后进入；一直认不出→只重启 `rescue_tries=2` 次就收手；更新等满上限→不重启、本轮放弃；F10→不关游戏；`_rescue_probe` 四种结论；`_wait_update_done` 消失=True / 到上限=False。
- `check_funcs.py` 330 项全中；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0。
- 未做：真机端到端跑一次定时启动（今天游戏 516M 已更新完，下次更新才会自然触发更新分支）。

### 回退

`backup\_backup_20261224_1335_F403_rescue_condition\`（`auto_sweep.py` / `助手界面.pyw` / 四账）。回退 = 拷回两个代码文件，并把 `auto_sweep.json` 的 `rescue_confirm` 删掉（留着也无害，旧代码不读）。

## 2026-12-24 13:35 F402：进游戏的更新界面识别 + 更新期间只等不点 + 更新结束判定

老板 2026-12-24 原话：「1.索引，你测试，直接点击确定，然后会有更新界面，截图，认识一下更新界面，下次定时启动如果遇到更新就能识别，正好优化我们之前定下的等待更新的逻辑，能识别更新结束更好」

### 先查台账

- `FEATURES.md` F398 的口径是「界面下方有进度条 = 正在更新/下载 → 停止点击并等，最长 600s」，`REQUIREMENTS.md` 2026-12-24 09:20 第 2 条同口径。**没有一条认得出真机的更新页长什么样**，也没有「更新结束」的判据。
- F401 补的是「更新确认弹窗点确定」，点完之后的更新页仍是空白 —— F401 回复里也写了这一层没人认。

### 取证（老板口径：我直接点确定，然后截图认识更新界面）

- 先把 AzurPromilia 拉前台（`_foreground` 返回 True），点前重抓重判 `hit=True score=0.9996 client=(1129,558)`，点「确定」屏幕坐标 (1132,604)，点击时间 13:03:02。
- 点完每 2.5s 连抓 14 帧：`shot_01_after`(mean 99.7)、`shot_02_after`(116.8) 就是更新界面；`shot_03`(65.8) 过渡；`shot_04~09` 已是登录页轮播（`开始旅程` 命中）；`shot_10~14`(≈11) 变暗。
- RapidOCR 读到更新页固定锚点：`更新中` box=(314,841,49×21) conf=1.00、`(39.93%)` / `(91.01%)`、`105.29M/s(169.28M/516.00M)` / `86.11M/s(455.92M/516.00M)`。
- 旧判据在更新页全部失效：`_progress_bar=False`（下方亮段只有 113~126px，旧口径要 ≥10% 宽）、`_match_start=0.607~0.627`、`_world_ready=False`；反而在登录页 `shot_07` 误命中 `_progress_bar=True`（第 44 行亮段 269px）。

### 改动（只加识别与等待，不动既有分支）

- 模板：从 `shot_01_after.png` 裁 65×37 灰度 `templates\upd_doing.png`（1427 字节）。踩坑：`cv2.imwrite` 写含中文的项目路径返回 False，改用 `cv2.imencode(".png", g)[1].tofile(dst)`（与项目其它脚本一致）。
- 区分度：正样本 1.0000 / 0.9627，位置 (0.211, 0.946)；负样本最高 0.6025（确认弹窗）、其余 0.602~0.619、抹掉「更新中」0.6032、全黑 0、噪声 0.098。
- 常量：`TPL_UPD_PANEL` / `UPD_PANEL_THR=0.82` / `UPD_PANEL_SCALES=(0.90,0.95,1.00,1.05,1.10)` / `UPD_PANEL_ROI=(0.10,0.86,0.60,0.99)` / `UPD_PANEL_POS_X=(0.14,0.30)` / `UPD_PANEL_POS_Y=(0.92,0.97)` / `UPD_PANEL_STREAK=2` / `UPD_APPEAR_WAIT=30.0` / `UPD_BAR_ROI=(0.15,0.900,0.80,0.925)` / `UPD_BAR_BRIGHT=170` / `UPD_BAR_MIN_RUN=0.04` / `UPD_BAR_X0=0.168` / `UPD_BAR_X1=0.766`。
- 新函数：`_match_update_panel()`、`_update_panel_hit()`、`_update_bar_pos()`、`_update_screen()`、`_update_watch()`（等待状态机，两个循环共用）。
- `click_start_journey()` / `click_any_until_world()`：在 F401 弹窗分支之后、`_match_start`／`_world_ready` 之前接 `_update_watch`；命中即 `wait`（一下都不点），连 2 帧开 600s 窗口，每 20s 记「更新中」，超时 `return False`；点过「确定」后 30s 内不点任何按钮。
- 更新结束判定：消失帧按阶段补旁证（登录页看「开始旅程」／3D 看小地图圆环），日志直接写「更新结束：已回到登录页（开始旅程 0.xxx）」或「更新结束：已进 3D 世界」。
- **未动**：`_progress_bar`、ANYCLICK 落点与次数、月卡识别、救场/F10、`界面配置.json`、`update_detect`／`update_wait` 语义。

### 校验

- `py_compile` OK。
- 离线回放（真机帧序列，**不抢键鼠**）：`shot_00` 确认弹窗 `none` → `shot_01` 命中 `wait` → `shot_02` 连上开窗口并记「识别到更新界面…最多等 600s」→ `shot_03` 消失记「更新界面已消失…开始旅程 0.592 未命中，继续等登录页」；估算进度 40% / 91%（OCR 实测 39.93% / 91.01%）。
- 负样本：登录页三帧全 `none`；`update_detect=False` 全部放行不等待；`t0` 拨到 700s 前正确返回 `timeout`。
- `check_funcs.py` 330 项全中；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0。
- 未做：真机再撞一次更新的端到端验收（游戏今天已更新完，下次更新时才会自然触发）；本轮**没有**跑完整定时启动。

### 回退

`backup\_backup_20261224_1325_F402_update_panel\`（`auto_sweep.py` / `upd_doing.png`）。回退 = 拷回 `auto_sweep.py`；新模板留着无害（不被引用就不生效）。

## 2026-12-24 13:15 F401：进游戏「需要更新 xxx M 的游戏资源」确认弹窗自动点「确定」

老板 2026-12-24 原话：「正好是进游戏的更新界面，你认一下，下次定时开启游戏，看到这个就点确定，把代码加入」；取证方式当场纠正：「1.索引，你直接进入游戏截图，不要自己算」

### 先查台账

- `FEATURES.md` F398 只有「界面下方进度条 = 正在更新 → 停止点击、只等」，`REQUIREMENTS.md` 2026-12-24 09:20 第 2 条同样是「识别到就停止点击并等」。**没有任何一条覆盖「还没开始下载时的更新确认弹窗」**，也没有「确定」按钮模板。
- 活跃代码里 grep「需要更新 / 确定 / upd_confirm」只命中「助手界面 messagebox 点确定」（F399），与游戏内更新弹窗无关。

### 取证（按老板口径：直接进游戏截图，不自己算）

- 直接 `fly_sweep\wgrab.capture(hwnd)` 抓 AzurPromilia 客户区真实画面（hwnd=2559494、1600×900、`src=printwindow ok=True blank=False occluded=True`），得 `game_frame_now2.png`；另抓一帧 `game_frame_now.png` 复验。
- 弹窗内容：「提示 / 需要更新516.00M的游戏资源」，按钮行「X（左上关闭）/ 退出 / 确定」，下方「本地资源比对中」。
- 同一帧上旧链路的取值：`mean=98.24`（黑屏线 12）、`_progress_bar=False`、`_match_start=0.601`、`_world_ready=False` → 旧逻辑会连数 3 次「非黑但没按钮」直接 `return True` 按「已在游戏内」放行，带着弹窗去扫图。
- RapidOCR 定到「确定」文字框 (1110,548,36×22) → 外扩裁 47×32 灰度模板 `templates\upd_confirm.png`（642 字节）。区分度：整帧自匹配 1.0000 @(1130,558)；排除自身邻域后次高 0.5961；隔壁「退出」模板对「确定」区域 −0.7432。

### 改动（只加识别与点击，不动既有分支）

- 常量：`TPL_UPD_CONFIRM` / `UPD_THR=0.85` / `UPD_ROI=(0.40,0.40,1.00,0.90)` / `UPD_POS_X=(0.60,0.82)` / `UPD_POS_Y=(0.53,0.72)` / `UPD_CLICK_MAX=2` / `UPD_GAP=3.0`。
- 新函数 `_match_update_confirm()`（UPD_ROI 内多尺度匹配，返回全帧中心）与 `_upd_confirm_hit()`（分数 + 位置窗双判，位置不对宁可不点）。
- `click_start_journey()`：循环内**在 `mean` 黑屏判断与 `_match_start` 之前**先判更新弹窗；命中 → 前台校验 → **点前重抓重判** → `_mouse_click` 点「确定」→ 记「★识别到更新确认弹窗（需更新游戏资源），第 N 次点击「确定」屏幕坐标 (x,y)」→ `_sleep(3.0)` 复核。点满 2 次仍挂着只记「已点满，仅继续等」，不连点。
- `click_any_until_world()`：同样在 `_world_ready` 之前插入同一分支（否则 3D 前那 15 次「点下方空白」全打在弹窗遮罩上）。
- **未动**：`_progress_bar`（F398 进度条等待）、ANYCLICK_POS/ANYCLICK_SAFE 落点、月卡识别、救场与 F10、`界面配置.json`、`update_detect` / `update_wait` 语义。

### 校验

- `py_compile` OK。
- 真实帧回测：`game_frame_now2.png` → hit=True score 1.0000 中心 (1129,558) 归一化 (0.7056,0.6200)；`game_frame_now.png` → hit=True score 0.9986 同点。
- 负样本：全黑屏 0.0 不命中 / 抹掉弹窗 0.633 不命中 / 抹掉「确定」只留「退出」0.643 不命中 / 按钮搬到左上角被位置窗拦住。
- 链路预演（抓帧·点击·前台全部打桩，**不抢键鼠**）：`click_start_journey` 首点即 (1129,558)，与 OCR 的「确定」中心一致；`click_any_until_world` 先点确定 (1129,558) 之后才点空白 (800,675)/(448,720)/(1152,720)；弹窗一直关不掉时只点 2 次即停。
- `check_funcs.py`：生效 328 项全部命中，根目录覆盖正常。`selfcheck.py`：PASS 5 / WARN 2 / FAIL 0。

### 备份/回退

`backup\_backup_20261224_1250_F401_update_confirm_click\`（`auto_sweep.py` / `selfcheck.py` / 四账 `.bak`）。回退 = 拷回 `auto_sweep.py.bak`；新增的 `templates\upd_confirm.png` 留着无害（不被引用就不生效）。

## 2026-12-24 13:10 F400：源码版 UI 显示名补改「蓝源扫图助手」（公开版 12-21 已改，主项目当时按「未动」留着）

老板 2026-12-24 原话：「1.索引是备忘录,台账, 2.只是UI助手上的显示名字换掉。之前换了公开版的，但是源码版的没换」

### 先查台账查到的既有口径

- `CHANGELOG.md` 2026-12-21 21:10「PUB-02 公开包小地图修复 + 改名为『蓝源扫图助手』」写明改名共 8 处：`助手界面.pyw` 注释 / `root.title()` / 顶栏 Label / `FindWindowW` **2 处（单实例互斥判据，必须同步）** /「…窗口」注释、`README.md` 标题、`启动.bat` echo；同一条末尾写明 **「未动：主项目 `助手界面.pyw`」** —— 这就是源码版一直显示旧名的原因。
- 全项目活跃代码（排除 `backup` / `_publish` / `temp` / `marks` / `_archive`）扫「蓝色星原助手」：除路径字符串里的目录名外，真正依赖该窗口标题的只有 2 个文件 —— `助手界面.pyw`（6 处）与 `启动界面.ps1`（2 处）。

### 改动（只改显示名）

- `助手界面.pyw` 6 处 `蓝色星原助手` → `蓝源扫图助手`：3 行模块注释、`self.root.title()`（903）、顶栏 `ttk.Label`（962）、`FindWindowW` **2 处**（5470 / 5516，单实例互斥判据）、「…窗口」注释（5513）。
- `启动界面.ps1` 2 处：第 1 行注释、139 行 `$ws.AppActivate('蓝源扫图助手')` —— 这条是「助手已经在运行 → 把已有窗口拉前台」的兜底，必须与 `root.title()` 取同一个名字，否则该分支静默失效。
- **未动**：项目目录名 `J:\GAL\蓝色星原助手`、`助手界面.pyw` 文件名、日志/配置名、`fly_sweep` 全部逻辑、`界面配置.json`（`time` / `close_game` 保持现场值）、`_publish` 公开包与 `README`。

### 校验

- `py_compile` OK、`AST` OK。
- `check_funcs.py`：生效 327 项全部命中，根目录覆盖正常。
- `selfcheck.py`：PASS 5 / WARN 2 / FAIL 0（关联树 327 项活锚点、记账完整性通过）。
- 重启源码版 UI 后窗口枚举标题由「蓝色星原助手」变为「蓝源扫图助手」，单实例互斥仍生效（只保留一个窗口）。

- **备份/回退**：`backup\_backup_20261224_1310_F400_source_ui_rename\`（`助手界面.pyw.bak` / `启动界面.ps1.bak` / 四账 `.bak`）。回退 = 拷回两个 `.bak`。

## 2026-12-24 12:20 F399：定时扫完不关游戏的真凶——关游戏写在模态弹窗之后，弹窗没人点就永远不执行

老板 2026-12-24 原话：「定时测试完成，但是游戏不会自动关闭，你昨天修改了这个BUG，但是没改好」

### 昨天的 F391 没错，但没被执行到（这就是「没改好」）

- F391 改的是 `auto_sweep.close_game()` 内部：`POLITE_CLOSE_WAIT=3.0` 短等 WM_CLOSE、不退就 `taskkill /F /T /IM AzurPromilia.exe` 强杀进程树。这部分真机上是对的（09:03、09:06 两次手动关闭都成功，日志有「游戏已响应关闭请求（WM_CLOSE）自行退出」「已确认游戏进程退出」）。
- 但 `助手界面.pyw::_finish()` 里的顺序是：**先 `messagebox.showinfo(...)`（Tk 模态对话框，阻塞主线程等人点「确定」）→ 再判断 `_auto_mode` 起 `_auto_close_worker` 线程**。定时是无人值守场景，弹窗没人点，主线程就永远停在那行，`close_game()` 一次都不会被调用。

### 12:10 定时轮现场取证（三条证据对齐）

1. 界面日志 `界面日志_20261224_091025.txt`（09:10:25 定时链拉起）尾部停在 `# 队列已跑完，全部段结束`，之后无 `# 定时扫图收队`、无 close_game 任何输出。
2. `fly_sweep\temp\auto_sweep.log` 最后一条是 09:10:25（进游戏成功），12:10 之后没有任何关游戏记录。
3. 进程与窗口实查：`AzurPromilia.exe` PID 40004 一直在跑；UI `pythonw.exe` PID 48024 上挂着一个标题为「扫荡完成（返回码 0）」的 `#32770` 模态对话框，12:15 仍未消失 —— 主线程被它卡住。

结论：不是关不掉，是**从来没走到关游戏那一步**。

### 改了什么（`助手界面.pyw` 1 处，`_finish` 内）

- **判定上移**：`_auto_mode` 判断 + `_auto_state("扫图结束，正在关游戏…")` + 起 `_auto_close_worker` 线程，整段搬到 `_finish` 开头（`self.status.configure` 之后、`messagebox` 之前），用局部 `_auto_close_kicked` 记是否本轮是定时轮次。
- **弹窗文案**：三条弹窗（闸门报告 / 返回码 0 / 非正常结束）末尾追加 `_auto_tail` —— 定时轮次显式写「★ 定时轮次：已经在自动关闭游戏，不用等这个窗点确定。」，非定时手动扫图不追加、也不关游戏（F389 口径不变）。
- **旧位置只留注释**，防止以后有人把线程启动搬回弹窗后面。

### 后果与代价

- 定时轮次现在弹窗一出就开始关游戏，不用等人点确定；关成功了 `_auto_closed` 只写日志不弹第二个窗（原口径）。
- 非定时手动扫图行为完全不变（不关游戏）。
- 代价：关游戏线程与弹窗并行，若关失败，`_auto_closed` 的警告框会等老板点掉「扫荡完成」后才弹出（Tk `root.after` 排队）；不影响关游戏动作本身。
- 已知遗留（未改，记入 DEV_NOTES）：定时轮次的弹窗仍是模态，挂着不点会连带停掉 `_auto_tick` 的下一轮定时；这是既有行为，本次不扩大改动。

### 备份与回退

- 备份：`backup\_backup_20261224_1220_F399_closegame_before_popup\`（`助手界面.pyw` + 四账）。
- 回退：还原该 `助手界面.pyw` 即可。

### 自检

- `py_compile` OK、`助手界面.pyw` AST OK、`check_funcs.py` 见下方结果、`selfcheck.py` 见自检报告。
- **真机验收待做**：下一轮定时（当前 `time=04:18`、`on=true`、`close_game=true`）扫完应看到：弹窗出现 → 数秒内 `AzurPromilia.exe` 退出 → 界面日志出现「# 定时扫图收队」「已确认游戏进程退出」。

## 2026-12-24 09:20 F398：定时启动四项加码（前置轮数 3→6 / 更新识别 / 启动失败救场重启 2 轮 / F10 也能停定时启动）

老板 2026-12-24 原话：
1. 「窗口还原，最多 3 轮。只前置窗口，不发任何键鼠事件。次数多点，然后加个更新识别，就是这个节面下方有进度条。」
2. 「如果启动失败，检测到游戏在运行，那 10 分钟后关闭游戏窗口，重启，这十分钟是等待更新的时间，重启最多尝试 2 轮。同时，当天进入游戏成功，重启判定就不生效，这是最后救场的，在月卡界面卡住也能救，领取一次月卡第二次就没有月卡界面了。」
3. 「F10 停止对定时启动无效，加上去，F10 也能停止定时启动。」

### 改了什么（`auto_sweep.py` 6 处 + `助手界面.pyw` 3 处）

- **①前置轮数 3→6**：`_foreground(hwnd, tries=None, logf=None)` 默认读 `cfg['fg_tries']`（`FG_TRIES=6`），轮间 `FG_ROUND_SLEEP=0.35s`，最后一轮叠 `SW_MINIMIZE→SW_RESTORE→SetForegroundWindow`（Windows 对还原动作会给前台化机会）。仍然**只前置窗口、不发任何键盘/鼠标事件**；全失败写「窗口前置 6 轮全部失败（前台锁/锁屏/别家窗口占焦点），本轮不点」。
- **②更新识别（界面下方进度条）**：新增 `_progress_bar(frame)` —— ROI `UPDATE_ROI=(0.06,0.78,0.94,1.00)`，灰度后逐行找最长连续亮段（≥`max(24, 10%宽)`），候选亮行 1~`PB_MAX_ROWS(14)` 行、亮段不得整行全亮（≤97%）、与上下 ±6 行最暗行对比 ≥`PB_CONTRAST(12)`；连续 `PB_STREAK=2` 帧命中即判「正在更新」，**立刻停止点击**，最多等 `update_wait=600s`（等待并入 `pb_bonus`，不占原 180s 预算）。接在 `click_start_journey()` 与 `click_any_until_world()` 两个循环。
- **③启动失败救场**：`prepare_game()` 拆成「首轮 `_prepare_once(cfg, logf)` + 救场循环」。首轮失败后：`entered_today()` 为真（今天已成功进过游戏）→ 只报失败不折腾；`game_running()` 为假 → 没有可重启的现场，直接结束；否则最多 `rescue_tries=2` 轮：`_wait_update(rescue_wait=600s)`（这 10 分钟是留给游戏下更新包的，只读画面、不点、每 60s 记一次日志带进度条判定）→ `close_game(close_launcher=False)`（F391 口径：`WM_CLOSE` 等 3s → 强杀进程树，不点「确认退出」弹框、不抢键鼠）→ 等 `RESCUE_AFTER_CLOSE=8s` → 完整重跑启动链。任一轮成功即 `mark_entered()` 并注明「救场第 i 轮重启后进入」。
- **④当天台账**：`temp\auto_enter_ok.json`（`mark_entered()/entered_today()`），记录「今天真的进过 3D 世界」；月卡界面卡住这类只能在第二次救回的场景照样走救场，而白天已经成功过一次后失败就只报错、不再关游戏。
- **⑤F10 停定时启动**：`stop()` 开头若 `_auto_busy` 即 `auto_sweep.request_stop()`；`auto_sweep` 新增 `begin_run()/request_stop()/clear_stop()/stop_requested()/_sleep()`，停止位 = 内存 `threading.Event` + `temp\auto_stop.flag`（跨 importlib.reload / 跨进程兜底，`_RUN_T0` 过滤上一轮残留）；`click_start_journey()`、`click_any_until_world()`、`_wait_update()`、`_sleep()` 全都会查，命中即「不再点、不再等」。
- **⑥游戏内 F10 盲区**：`助手界面.pyw` 新增 `_auto_f10_watch(stop_ev)` —— 定时链期间常驻线程，`GetAsyncKeyState(VK_F10)` 50ms 轮询（与 fly_sweep 全局急停同口径），命中写 `request_stop("F10（定时启动·游戏内）")`；只读按键、不发键鼠。F10 主动停止时 `_auto_abort(msg, quiet=True)` 不弹「定时扫图未开跑」警告。
- **⑦自检输出**：`auto_sweep.py` 直跑时打印前置轮数 / 更新识别参数 / 救场参数 / 当天台账 / 停止位状态，便于真机复盘。

### 自检
- `py_compile OK`（auto_sweep.py）；`助手界面.pyw` AST OK
- `auto_sweep.py` 直跑：配置读出 `fg_tries=6`、`update_detect=True`、`update_wait=600s`、`rescue_on=True`、`rescue_wait=600s`、`rescue_tries=2`、`entered_today=False`、停止位「无」
- 待跑：`check_funcs.py` / `selfcheck.py` / `feat_audit.py`

### 备份
`backup\_backup_20261224_0912_F398_fg_tries_update_detect_rescue_f10\`

## 2026-12-24 08:35 F397：定时启动两处真机坑（前台锁卡点 + 3D 前点击落点）

老板实测两条失败：
1. **04:00 定时启动没点下去**：老板口径「因为判断游戏在更新，就不点了，不继续尝试，直接放弃了」。
   查 `temp\auto_sweep.log` 04:01~04:04：窗口 12s 就绪、黑屏加载等了两轮，随后 20 多次全是
   「匹配到按钮但窗口不在前台，跳过点击（绝不盲点）」+「仍在登录页（年龄图标 0.880）：按钮得分
   0.767/0.784/0.797 未达阈值 0.80」，04:04:04 判 FAIL。**不是游戏在更新，是窗口置不到前台 +
   阈值差一点点。**
2. **08:18 定时启动被奖励弹层卡死**：老板口径「月卡画面后有个界面，你点击到了月卡送的东西，
   又启动失败，你点击到了正中心的蓝色水滴，但实际需要点击到下面的空白处」。
   日志 08:19:29~08:21:11 连点 15 次画面中心 (803,496) 全部无效，`3D 世界就绪：FAIL`。

### 改了什么（`auto_sweep.py`，共 4 处，均为小修）
- **`_foreground(hwnd, tries=3)` 绕前台锁重试**：原实现只 `SetForegroundWindow` 一次，被 Windows
  前台锁静默拒绝就返回 False。现在按标准姿势：`AttachThreadInput` 连到当前前台线程 →
  `BringWindowToTop` + `SetForegroundWindow` → 再 `SetWindowPos` TOPMOST/NOTOPMOST 抖动
  （`SWP_NOACTIVATE`，只改 z 序）+ `ShowWindow(SW_SHOW/SW_RESTORE)` 还原，最多 3 轮。
  **只前置窗口，不发任何键盘/鼠标事件（红线不变）。**
- **`fg_skip` 计数 + 失败消息说真话**：`click_start_journey` 里统计「匹配到按钮但置前失败」次数，
  失败时明写「其中 N 次匹配到了按钮但窗口置不到前台（前台锁/锁屏/被别的窗口占焦点）」，不再一律
  甩「游戏可能卡在加载」—— 就是这句话把老板带偏成「游戏在更新」。
- **`MATCH_THR_LOOSE = 0.74` 阈值边缘容忍**：分数 ≥0.80 照旧直点；不够但 `age_ok & pos_ok`
  （左下年龄图标旁证 + 比例位置窗）同时成立且 ≥0.74 时放行，日志明写「按宽松阈值 0.74 放行」；
  第二帧复校也用同一阈值。**不是放宽到盲点：必须双证据。**
- **`ANYCLICK_POS=(0.50,0.50)` → `(0.50,0.75)` + `ANYCLICK_SAFE` 三空白落点轮换**：截图实测
  「获得」奖励弹层内容卡纵向 0.297~0.681、横向 0.378~0.662，客户区中心正好压在蓝色水滴（月卡
  赠送道具）上；弹层自身提示「点击下方空白处关闭」。0.70 以下整片是暗遮罩（亮像素 0），登录页
  「开始旅程」按钮实体在 0.804~0.833，0.75 一线两头都不碰。按已点次数在
  `((0.50,0.75),(0.28,0.80),(0.72,0.80))` 轮换，避免再次 15 连点同一个死点。日志措辞改「点击下方空白」。

### 自测
- `py_compile auto_sweep.py` OK。
- 源码断言脚本 10 项全过：落点常量为下方空白 / 轮换生效 / 不再用 `ANYCLICK_POS` 算坐标 /
  `MATCH_THR_LOOSE` 存在且需 `age_ok & pos_ok` 双证据 / 第二帧复校用 `thr_use` /
  `_foreground` 含 `AttachThreadInput` 且函数体内无 `mouse_event` / `fg_skip` 与真话消息在位。
- `check_funcs.py`：**OK 325 / MISS 0**（F394 锚点 `ANYCLICK_POS = (0.50, 0.50)` 已随本次改动
  迁到 `(0.50, 0.75)`，同步修正；新增 F397 条目）。
- `selfcheck.py` 全量：语法编译 PASS / 台账锚点 PASS / 关联树 PASS（325 项 133 文件）。
- **未做真机验收**：月卡/奖励弹层需下一次凌晨真机触发才能确认，已如实标注。

- 备份：`backup\_backup_20261224_0830_F397_anyclick_safe_point\`（auto_sweep.py + 四账）。

## 2026-12-23 21:40 F396：游戏窗口不存在就暂停现场采样与地图定位

**结论：** 老板 2026-12-23 原话「游戏窗口不存在就暂停采样和定位」。早先已索引确认：游戏关掉后**不会采集写盘**（`sparkle_watch.grab()` 找不到窗口直接返回 None，`marks/sparkle_live.jsonl` 不会写），但 `sparkle-live` 采样线程与 `_loc_refresh` 定位链仍在按拍空转。本轮把「空转」也掐掉：窗口不在，采样与定位整段暂停，窗口回来自动恢复。

- **索引结果（改动前）**：`_live_allowed()`（F257 锚点）只看「助手窗口有没有最小化」，与游戏窗口无关；`_live_worker()` 每 4~5s 一轮：`share_frame(0)` 拿不到 → `sw.grab()` 找不到窗口返回 None → `stop.wait(4.0)`，detect/定位链全部白跑。`_loc_refresh()`（F193/F275/F301 锚点）每 `LOC_TICK_MS=1000ms` 无条件起定位线程：`read_local_follow(loose=True)` 自抓帧失败 → 退 `temp/live_pos.json`（20s TTL）→ 再退 20s 短期缓存。定时开启游戏 / 定时一键扫荡在 `_auto_tick`（2500ms 节拍 + `mod.due(cfg)`），与采样定位完全两条路。
- `助手界面.pyw` 常量区新增 `GAME_WIN_TITLE = "AzurPromilia"`、`GAME_WIN_TTL = 2.0`（s，EnumWindows 结果缓存；雷达拍 500ms、采样拍 2s 都会来问，不能每拍枚举一遍窗口）。
- 新增 `助手界面.pyw::_game_win_ok()`：判据与 `sparkle_watch._hwnd()` **完全一致**（EnumWindows + 标题包含 + `IsWindowVisible`），避免「闸门说在、grab 抓不到」两套口径。只看窗口**存在**，不看前台/最小化 —— 后台挂着、被别的窗口盖住都算在，照样采样（这本来就是 PrintWindow 的用法）。
- 新增 `助手界面.pyw::_game_win_gate()`：统一闸门，2s 缓存 + **首次判定与每次状态翻转各打一行日志**（`# 游戏窗口不存在，暂停现场采样与地图定位（F396）` / `# 游戏窗口已出现，恢复现场采样与地图定位（F396）`）；因为 `_live_allowed()` 会被 sparkle-live 线程调用，日志一律 `root.after(0, ...)` 甩回主线程，绝不在采样线程里碰 tk 控件。
- `_live_allowed()` 末尾 `return True` → `return self._game_win_gate()`：窗口不在，采样线程不 grab、不 detect、不 `loc.get_pos()`、不写 live 记录，只 `stop.wait(2.0)` 睡觉；窗口一出现，下一轮（≤2s）立刻恢复。
- `_loc_refresh()` 开头加 `if not self._game_win_gate(): return`：窗口不在就不新起定位线程，不再白跑 EnumWindows/取锁/PrintWindow 失败链，也不再拿 live_pos 与短期缓存续命。状态变化日志统一由 `_game_win_gate()` 打一条，`_loc_refresh` 不重复刷屏。
- **不动**：`_auto_tick`（定时开启游戏、定时一键扫荡）、`_cov_watch_tick`（扫荡覆盖率）、`_map_draw`（只画不抓帧）均未改一行，定时到点照常触发。
- **自测**：`py_compile` 五文件 OK；`check_funcs.py` OK 324 / MISS 0；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0（WARN 为历史遗留）；闸门离线验证 `temp\f396_gate_test.py` **8 项全过** —— A 窗口不在则采样闸 False 且首次即打「不存在/暂停」日志；B TTL 内 5 次调用只 1 条日志；C 窗口回来立即恢复并打「已出现/恢复」；D 状态不变不刷；E 助手最小化仍优先拦截（F257 口径未回退）；F 现场实测 `_hwnd('AzurPromilia') == 0`（改动时游戏确实没开，正好命中暂停分支）；G/H 源码断言 `_loc_refresh` 开头闸门与 `_live_allowed` 返回值未丢。
- 备份：`backup\_backup_20261223_2136_F396_game_win_pause\`（助手界面.pyw + 四账）。

## 2026-12-23 21:10 F395：月卡/订阅弹层模板识别落地 + 定时时间严格限定 24 小时内

**结论：** 老板改口径「能找到月卡模板就加上，能识别还是要识别的，虽然结果都是点击后月卡模板自动关闭吧？」「定时有问题，可以任意输入数字，这不好，数值限定在 24 小时内，格式错了就不行」。月卡从「不做模板」改成「能认就认，动作不变」；定时时间从「宽松解析任意数字」改成「严格 HH:MM，错的不保存、不触发」。

- **索引结果**：`J:\GAL\AzurAssistant\assets\start-journey\` 有 `monthly-label.png`（158x25「累计订阅剩余」）、`monthly-prompt.png`（230x23「点击任意处领取今日订阅配送」），其 `rewards.json` 参考分辨率 1920x1080、Threshold 0.85；`AzurAssistant.dll` 里的字符串证实它命中月卡后是「点击界面任意处关闭」。模板可用，拷贝到 `fly_sweep/assets/`。
- `auto_sweep.py`：新增 `TPL_MONTHLY`、`MONTHLY_THR=0.78`、`MONTHLY_ROI=(0.18,0.66,0.82,0.99)`、`MONTHLY_SCALES`（0.60~1.20 步长 0.015，共 41 档）、`_match_monthly()`、`_monthly_hit()`；`DEFAULT_CFG` 增 `monthly_detect`、`monthly_thr`。
- `click_any_until_world()`：判定点与点击前各认一次月卡，命中写「识别到月卡/订阅弹层（模板 命中 X% @坐标），第 N/M 次点击画面中心关闭」，3D 就绪日志追加「其间识别到月卡/订阅弹层 N 次（每次都是点击关闭）」；**点击动作完全不变**（月卡页本身点击任意处关闭），计数只在真的点下去时 +1，同一弹层多帧不重复计数。
- **阈值定 0.78 的依据**（实测）：720p 缩放贴图 0.847 / 1:1 0.898 / 半透明+噪声 0.845；真实 3D 世界截图 `temp\aa_d2_fin_world_w0.png` 仅 0.339；纯灰 0.000。误判代价只是一次本该发生的点击，不会多点也不会停机。
- `parse_hhmm()` 严格化：只认 `H:MM`/`HH:MM`（冒号必须在、分钟必须两位、兼容全角冒号），小时 0~23、分钟 00~59；`5`/`0430`/`12345`/`24:00`/`25:00`/`12:60`/`7点`/`""` 全部拒绝，`24:00` 不再折成 `00:00`。
- `load_cfg()` 读盘时校验 time：非法回落 `DEFAULT_CFG["time"]="04:30"` 并写回盘、日志写明原因；合法但写法不统一（如 `8:05`）归一成 `08:05` 写回。防「手改配置成坏值 → 定时器永远不响」。
- `助手界面.pyw`：时间框加 `validate="key"` + `_auto_time_ok()`（≤5 字符、最多一个冒号、只放行数字/冒号，异常一律放行防校验被永久关闭）；`_auto_time_commit()` 非法时不保存、把框内坏值退回 `_auto_time_keep()` 的盘上合法值、状态栏与「时间没保存」弹窗说明规则；文案由「4:30 / 04:30 / 0430」改为「只认 HH:MM（4:30 / 04:30），限定 0:00~23:59；写错不保存、也不会触发」；月卡复选框说明改为「认得出月卡就写月卡，动作一样是点一下关掉」。
- **自测**：`py_compile auto_sweep.py ..\助手界面.pyw` OK；`temp\f395_test.py`（时间回落 + 模板正负样本）、`temp\f395_behavior_test.py`（真实 3D 不误判、贴图命中、点击 1/2/0 不回归、日志报月卡）、`temp\f395_ui_time_test.py`（11 组输入过滤 + 12 组提交，非法不保存且框内退回合法值）全部 PASS；`check_funcs.py` 与 `selfcheck.py` 结果见本轮自检报告。
- 备份：`backup\_backup_20261223_2100_F395_monthly_time\`（auto_sweep.py、助手界面.pyw、auto_sweep.json、两张月卡模板）。

## 2026-12-23 13:46 F384 修复：闪光截图只留当天 + 04:00 日切顺带清理

**结论：** 老板拍板「清理全删除了，就保留当天的，每天 4 点刷新地图的时候顺带把以前的截图删除了」。`marks/sparkle_samples` 从此不再需要人工照看，04:00 日切自动只留当天。

- `fly_sweep/sparkle_samples_clean.py`：`--days` 默认 `3.0`→`1.0`；`--keep-judge` 默认 `True`→`False`（不再豁免 `tag=="judge"` 真样本）；新增 `game_day_start()`，cutoff 改为「今天 04:00」的绝对时间戳，`--days N` 语义变为「最近 N 个游戏日」。
- `fly_sweep/sparkle_watch.py`：新增 `SPARKLE_CLEAN` / `_ROLL_SAMPLES` / `_roll_samples_clean()`，在 `_roll_state()` 里紧跟 `_roll_apm_progress()` 调用；子进程 `creationflags=0x08000000` 防黑窗，`timeout=300`，异常全吞。
- 首跑实删：图片 10628→473 张、1258.4MB→54.3MB（**回收 1204.3MB**，删 10156 张）；`samples.jsonl` 5313→236 条（剔除 5077 条失效引用，原文件备份 `samples.jsonl.bak_F383_20261223_134604`）。
- 影响面：只处理 `marks/sparkle_samples` 顶层 `.png/.jpg/.jpeg`，不递归、不碰 `marks/sparkle_live.jsonl`、不碰判定门槛与小地图实标链。
- 备份：`sparkle_watch.py.bak_20261223_1333_F384`、`sparkle_samples_clean.py.bak_20261223_1333_F384`、`backup\_backup_20261223_1333_F384_samples_clean\`。

## 2026-12-23 13:05 F383 修复：小地图 60m 内紫标记直接实标 + 距离数字带统一 below + 三个真 bug 收口

**结论：** 老板纠偏「距离小于 60m 就会在左上角小地图显示，小地图上就是精确的真实标记位置……复刻就可以了，无需计算位置」，本轮把小地图实标真正打通，并把「判定/记账两套带」「中文路径不落图」「UI 打开错目录」三处真 bug 一起收掉。

- `fly_sweep.py`：新增 `MM_SPARKLE_HSV_LO=(128,60,170)` / `MM_SPARKLE_HSV_HI=(152,145,255)` / `MM_SPARKLE_AREA=(5,90)` / `MM_SPARKLE_MIN_GAP_PX=3.0` / `MM_SPARKLE_NEAR_M=60.0`；`_mm_flash()` 判据由「蓝色圆环」换成紫色蝴蝶结（面积 5~90 按帧宽平方缩放、w/h<=22、长宽比<=3、d<=R*0.96），返回列表；`_mm_flash_merge()` 有候选项则合并、无候选时直接 `live_append(v=1, src="mm", conf_m=dist_m*0.10+2.0)` 登记实标；证据图 `_cv2.imwrite` 改 `imencode+tofile`（修中文路径不落图）。
- `sparkle_judge.py`：`DD_BAND` 默认 `wide` 改 `below`，判定与记账统一同一个带。
- `助手界面.pyw`：`open_marks()` 改开 `marks\sparkle_samples`（原来开 `marks` 根）；按钮 `打开标记目录` 改 `打开闪光截图`。
- 新增 `fly_sweep/sparkle_samples_clean.py`：按 mtime 清理 `marks/sparkle_samples` 旧截图（默认 3 天、默认只预演、`--apply` 才删、默认保留 tag=judge 真样本、删后同步剔除 `samples.jsonl` 对应记录）。

**实测**：12 帧真机帧，新判据 11/12 命中且每帧恒 1 目标、命中点随玩家移动漂移（方位 317.5°→289.0°、面积 6~24px²）；旧蓝环 12/12 但 12 帧落在**同一像素点、面积恒 174** —— 这是固定贴图，正是 `v=1`/`src=mm` 长期为 0 的原因。证据 `output\f383_mm\f383_mm_evidence_sheet.png`。

**band 离线对比（400 judge + 400 reject）**：wide 95.2%/37.5%｜below 0.55~2.1 **96.0%/27.5%**｜below 0.20~2.1 93.8%/30.2%｜below 0.10~2.1 93.0%/31.0%。真样本 `dd_dy` p50=1.28 / p95=1.34，「数字飘」是 wide 噪声不是数字在飘。

**清理预演（未真删）**：10593 文件 / 1258MB，最老 2026-12-13；`--days 3` 待删 5484 张 / 653.2MB，保留真样本 3382 + 近 3 天 1746。

**未动**：`MM_FLASH_MERGE_M=100` 合并半径、`SPARKLE_LIVE_GAP_M=60` 显示闸、F382「无真实距离不推世界坐标」口径、`distance_digits()` 白字阈值与连通域过滤、扫图主链、F10 急停、抓帧 1600x900。

## 2026-12-23 12:16 F382 修复：没有真实距离就不许推世界坐标（虚标只标方位+玩家位置）

**结论：** 老板 2026-12-23 拍板「先堵坐标，这条收益最大、风险最小」，并给出硬口径：「拿不到真实坐标，就标记虚的……只要在大致范围，我就能找到，最多找漏了，但是虚假标记是让我白跑一次。」本轮只改虚标落点，不动任何判定门槛。

| 项 | 内容 |
| --- | --- |
| 病根 | `sparkle_watch.ui_guess_world()` 把 `dd` 当**米数**用；而 `dd` 来自 `sparkle_judge.distance_digits()`，是「图标下方白色字形**个数**」(1~4)，不是距离数值。于是虚标坐标只从玩家位置挪 2~4 米，真目标却在几百米外 → 地图上「差几百米」的假点，老板白跑。台账三例自证：`3573,1810`(dd=2, conf_m=0.9)、`4496,1132`(dd=1, conf_m=0.5)、`4577,6422`(dd=4, conf_m=1.9)，与 `obs_x/obs_y` 只差 5~12 画布单位（约 2~4m），而 `gap_m` 达 234~627m。 |
| 改法 A | `sparkle_watch.py::ui_guess_world(st, bx, by, dd, dist_m=None)`：只认 `dist_m`（真实米数，OCR 或调试显式传入），`dd` 不再参与任何坐标换算；无 `dist_m` 时恒返回 None。 |
| 改法 B | `sparkle_watch.py::live_tap()`：fallback 由「玩家坐标 + conf_m=None」改为「玩家坐标 + conf_m=CONF_FAR_M(250m)」，并新增 `az`（世界方位角，0=北顺时针）说明方向。虚标从此是「我这一带有货，往这个方向」的明确低可信提示，而不是假精确点。 |
| 改法 C | `sparkle_watch.py::ui_guess_az(st, bx)` 新增：屏幕横向偏角 + 罗盘 heading → 方位角，只表达方向不表达距离。 |
| 改法 D | `embed_map.py::live_append(..., az=None)` 新增可选字段 `az`，纯追加、默认不写，历史记录与既有调用一字不动。 |
| 风险口径 | 只动「虚标落点与置信度」，**不动**判定门槛（DD_GATE_* / S_DD / PURPLE_MIN）、不动小地图实标链、不动 SPARKLE_LIVE_GAP_M=60 显示闸、不动合并半径。落点是玩家位置，最坏情况是「同处多点被 48px/100m 合并成一条」，不会新增假世界坐标。 |
| 自检 | py_compile exit=0；check_funcs.py 全部命中 / 根目录覆盖正常；离线验证 temp\f382_verify.py：dd=1/2/4 无 dist_m 全部返回 None、dist_m=101 才出坐标、live_tap 落账实测 x=3566.0 y=6416.0 az=45.0 conf_m=250.0 v=0 src=ui3d gap_m=56.4。改前备份 sparkle_watch.py.bak_20261223_121340、embed_map.py.bak_20261223_121340。 |
| 遗留 | 真距离只能靠真 OCR，distance_digits() 现状仍是「数字白字形计数」，未读数值 → 见 F383 待办（环境无任何 OCR 库，需老板定依赖方案）。历史 sparkle_live.jsonl 里 400 条 v=0 老假点仍在表内，是否清账待老板定。 |

## 2026-12-22 17:02 F381 新增：落地直飞空洞 + 边界内缩（撤掉多拐点走廊绕路）

**结论：** 老板否掉 F380 的净空走廊（原话「你的方案绕的路太多了，直接点有吗？落地后发现孔洞的放位，直接往那里飞」），并要求「如果遇到边界干扰，这个区域的边界范围缩小掉，要边界生效，但是不能成为干扰判定的 bug」。本轮两处直改：**段首有洞就锁定直飞**（不走 corridor 多拐点）、**空洞表边界带 45m→90m 内缩**（边界拦截不动）。

| 项 | 内容 |
|---|---|
| 新增常量 | `HOLE_DIRECT_ON=True`、`HOLE_DIRECT_M=700.0`（段首最近洞在此内即直飞）、`HOLE_DIRECT_ARRIVE_M=60.0`、`HOLE_DIRECT_TTL=180.0`、`HOLE_DIRECT_MAX_HIT=2`、`HOLE_SHRINK_ON=True`、`HOLE_SHRINK_M=90.0`、`_DIRECT_TGT=[]` |
| A 落地直飞（`mm_scan_run` 段首） | 接在 `axis=naxis; _base_axis=naxis` 之后、F380 走廊消费之前：`_hole_cells(REC_KEY)` → `_hole_near_xy(cur)`，≤700m 即 `_DIRECT_TGT=[洞心x, 洞心y, t0, hit]`，`axis=_base_axis=atan2(-(thy-cur.y), thx-cur.x)°`、`lane=axis+90°`，日志 `⇢ F381 落地直飞空洞 (x,y) Nm → 本段直接飞过去`；同时清空 `_CORR_WPS`（不绕路） |
| A 让位与解锁 | `if MM_HOLE_ON and not _direct_lock`、`if CORRIDOR_MM_ON and _CORR_WPS and not _direct_lock`：直飞锁定期 F290 不再二次改向；解锁四条：到洞心 ≤60m / 直飞 >180s / 撞界累计 ≥2 / 洞已不在空洞表 |
| A 撞界记账 | 撞界分支 `hit += 1` 后同步 `_DIRECT_TGT[3] += 1`，日志 `⇢ F381 直飞撞界 n/2`；F348 传送脱困落点变更时清空 `_DIRECT_TGT`，下一段按新落点重选洞 |
| B 边界内缩 | `_hole_cells` 在 F375 产值过滤之后加一段：按 `map_bound.get(grp).dist_at` 把距红线 <`HOLE_SHRINK_M` 的未扫大格从空洞表剔除，日志 `🧱 F381 边界内缩：N 个未扫大格距红线 <90m → 不再参与选向，剩 M 个洞` |
| 没动什么 | `advance()`、`bound_slide()`、`BOUND_MARGIN/BOUND_STOP/BOUND_HARD_M` 判界、贴界收手、反向直退、沿边滑行、凸点滞留逃脱、F10 急停、F375 选门、F379 的 `fill_sweep` 接线，一行未改 |
| 离线核算 | `temp\f381_check.py`：洞表 38→32（剔 6 个 45~90m 半贴界格），最近洞不变，≤700m 直飞目标 20→18（花林）/17→14（祭坛）；`temp\f381_dir.py` 方向复算：花林落点→(1152,5760) 154.3m 航向 178.9°，祭坛落点→(4736,1920) 208.8m 航向 55.3° |
| 开关 | `--no-hole-direct`、`--hole-direct-m N`、`--no-hole-shrink`、`--hole-shrink-m N` |
| 自检 | `py_compile` exit=0；`check_funcs.py` 全部命中；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0（报告 `output\自检报告_20261222_165720.md`）；改前备份 `backup\_backup_20261222_F381_direct_hole\fly_sweep.py`；`fly_sweep.py` SHA256 前 12 位 `A1F59D5B8C8C` → `B792EE466022` |

## 2026-12-22 16:24 F380 修复：mm-scan 航段接净空走廊（F379 接错执行路径，走廊在 mm-scan 下从未生效）

**结论：** 老板要「实机飞一次，是否能飞到」。实跑 `temp\F379_test_1607.log` 给出的答案是**没飞到**：花林幽境落地后 16:09:52~16:12:23 一直距红线 6~7m，沿边滑行两条切线推进 2m/4m/0m 全推不动，撞界 6 次、凸点滞留 1 次，最后 16:12:23 被判「凸点死循环」强制脱困传送到执言者祭坛。整轮日志 **F379 走廊一次都没触发** —— 不是算错，是 F379 接在 `fill_sweep.fill_cell` 的转场上，而实跑走的是 `mm_scan_run` 的航段推进，两条路互不相交。

| 项 | 内容 |
|---|---|
| 新增常量 | `CORRIDOR_MM_ON=True`（总开关）、`CORRIDOR_MM_ARRIVE_M=45.0`（航点到位半径）、`CORRIDOR_MM_CLEAR_M=80.0`（净空口径，同 `corridor.CLEAR_M`）、`_CORR_WPS=[]`（航点队列） |
| 接线点 1 | F290-A 命中「改飞最近空洞」处：`corridor.plan((cur.x,cur.y),(洞心),region=_cur_region(),clear_m=80)`，非直连且出航点则灌入 `_CORR_WPS`，日志 `✧ F380 空洞 … → 走廊 N 航点`；直线够/无距离场则打「走廊不可用」按直线飞 |
| 接线点 2 | 段首 `axis=naxis; _base_axis=naxis` 之后：队首 45m 内自动弹出，剩余航点则改向队首、同步 `lane`，日志 `✧ F380 走廊航段 → 航点 (x,y) 距 Nm 改向 M°`；队列空打「走廊走完 → 回到常规拉网」 |
| 接线点 3 | 撞界分支开头：走廊航点仍撞红线 → 清空队列回退常规拉网（洞在贴界口袋里就不再硬顶）；传送脱困落点变更同样清空 |
| 没动什么 | `advance()`、`bound_slide()`、红线判界、F290 配额防抖、F348 传送脱困重选向、F379 的 `fill_sweep` 接线、F375 选门，一行未改；`CORRIDOR_MM_ON=False` 或清空 `_CORR_WPS` 即完全等价旧行为 |
| 自检 | `py_compile` exit=0；`check_funcs.py` 全部命中；改前备份 `backup\_backup_20261222_F380_corridor_mm\fly_sweep.py`；`fly_sweep.py` SHA256 前 12 位 `A1F59D5B8C8C` |

## 2026-12-22 16:05 F379 新增：大空洞转场改走红线净空走廊（能绕进去，不再只会贴界收手）

**结论：** 老板问「是否真能飞到」。离线核账已说明：洞不在地图外，压在内凹湾与警戒带外侧；直线转场必穿 WARN 110m 带，`advance()` 撞界 → 沿边滑行挪开 → 下一段又朝目标直线飞回去 → 空转几段后记「贴界放弃」。**不是没路，是路线一直是直线。** 本轮把路线从「直线」换成「沿距离场等距线绕行」。

| 项 | 内容 |
|---|---|
| 新增模块 | `fly_sweep/corridor.py`：读 `maps/map_bound_1024.npz`（1024×1024、cell=8 单位、0.305176 m/单位）红线距离场，`STRIDE=4` 降采样成 256×256（每格 9.77m），8 邻域 Dijkstra 只走 `D≥80m` 的格；起终点压在带内时就近吸附；图路贪心直视压缩，每段门槛 `min(clear_m, D(a), D(b))`，输出 2~5 个航点。异常一律吞掉返回 `ok=False`，绝不阻断主流程 |
| 接线点 | `fill_sweep.fill_cell()` 转场前：`_corridor_plan()` → 命中非直连 → `_fly_corridor()` 按航点接力（每点不超 `SEG_MAX_M` 段、距 25m 到位、单段实测不足 3m 判受阻）；受阻记 `LAST_REASON='走廊受阻'` 返回 False 交上层换格；直线净空够时只打「不绕行」一行 |
| 实测（离线） | 花林幽境落点 (1657.6,5770.1) → (1900,5500)：直线最小净空 61.1m 不够 → 走廊 3 拐点、折线 398m、绕行比 1.10，各段最小净空 68/80/85m；祭坛落点 → 东侧大空洞：直线净空 198.9m 判免绕 |
| 没动什么 | F224（零位移停滞）、F225（贴界低效放弃）、F229（分区连败保护）、`advance()` 的沿边滑行/反向直退/贴界收手、F375 选门、F378 定位链，一行未改；走廊失败即降级回原直飞 |
| 验证 | `py_compile OK（fill_sweep.py / corridor.py）`；`check_funcs.py` 全部命中 308 项 |
| 回退 | 删掉 `fill_sweep.fill_cell()` 里 `★ F379` 那一段（纯增量），或整体拷回 `backup/_backup_20261222_F379_corridor/fill_sweep.py`；`corridor.py` 可直接删（无其它引用） |

﻿## 2026-12-22 14:40 F378 修复：定位「又丢了」根因 —— 错锁 + F341 硬锁拦组成死锁，补一条当帧原始证据通道

**结论：** 老板「定位又丢了」。定位内核没坏，坏在**判图通道被自己的硬锁拦锁死**：`_player_region()` 读的是 `read_live()`，而 `read_live()` 在 F341 里有「硬锁在 A 图时盘上写着 B 图 → 整条丢弃」的拦；拦掉后连 `map_name` 一起没了 → ① 分支（当帧城镇名，命中最硬的证据）永远拿不到 → 锁存一旦被误写成错图，就再没有任何证据能改回来。

| 项 | 内容 |
|---|---|
| 现场证据 | `temp/zone_lock.json` 14:15:18 被写成 `zone=xysg src=ui_map_name`（人实际在 fls 祭坛）；`temp/live_pos.json` 14:21:30 为 `region=fls map_name=弗利斯城邦 (4411,2526)`；`temp/ui_locate.log` 14:21:36/14:21:43 连续两次 `锚点错死(报fls/锁xysg)→Tracker重置`，锁仍不纠偏；`zone()` 已过期返回 None，`zone(fresh_only=False)` 仍是 xysg → 界面按 F368 拿过期锁兜底，显示错图 |
| 死锁链 | 错锁 xysg → `read_live()` 硬拦丢弃 fls 帧 → ① 拿不到 `map_name` → 落到 ② 过期锁 xysg → 只能干等 TTL 900s；过期后 F368 兜底继续显示 xysg |
| 改法 | `_player_region()` 在 `_mreg` 判不出时**只读原始 `temp/live_pos.json`** 绕过硬锁拦取 `map_name`，门槛与 F364 同口径（`age ≤6s` 才算当帧证据，旧坐标只显示不改锁），命中后走原有 `zone_lock.set(src="ui_map_name")` 改锁并记 `# ★ F378 当帧原始证据` |
| 没动什么 | `zone_lock` 的 rank 分级 / TTL / `hard_zone()` 语义一律未改；`mapcore` 定位内核、Tracker 重置判据、F364/F366/F368 全保留；不改任何点击/传送门限 |
| 验证 | `py_compile OK（助手界面.pyw）`；`check_funcs.py` 全部命中 308 项；`selfcheck.py` 结论通过 PASS 5 / WARN 2 / FAIL 0 |
| 回退 | 拷回 `backup/_backup_20261222_F378_loc_raw/助手界面.pyw`，或直接删掉 `_player_region()` 里 `★ F378` 那一段（纯增量，删掉即回到 F377 行为） |

## 2026-12-22 14:32 F377 修复：开发者版 UI 打赏入口内置默认地址（配置清空 / 公开版重打包不再丢）+ 移除废件「以管理员重启」

**结论：** 老板「我在开发者版的UI里没看到爱发电的打赏连接，也加上，免得下次更新做公开版，上面没了」+「UI助手有个以管理员启动，没用了这个功能，直接去掉」——打赏按钮不是坏了，是 `界面配置.json::打赏地址` 实际为空（F367 落地过的地址已不在配置里），而代码侧没有默认值，**配置一空按钮就整体消失**。本次给代码加内置默认地址兜底，并删掉 F369 之后已成废件的提权按钮。

| 项 | 内容 |
|---|---|
| 病根 | F365 起 `btn_tip` 只在 `_tip_url` 非空时 `pack`；`_load_cfg()` 旧实现 `str(c.get("打赏地址","") or "").strip()`，异常分支也是 `""` → 配置空/读失败 → 按钮不显示；配置无默认值，公开版重打包前漏填即永久消失 |
| 改法 | ①新增模块常量 `TIP_URL_DEFAULT = "https://ifdian.net/a/momokey"`；②`_load_cfg()` 改为 `配置值 or TIP_URL_DEFAULT`，异常分支同样回落默认；③`界面配置.json` 的 `打赏地址` 补回 `https://ifdian.net/a/momokey`（25 字段结构未动） |
| 删按钮 | `__init__` 删 `btn_admin` 创建 + `pack`；整体删除 `restart_as_admin()`（66 行，含 F369 计划任务通道与 runas 回退分支）。依据：F369 双击入口已由「最高权限」计划任务拉起，进程一出生即 High，手动按钮无意义 |
| 文案 | 4 处指向「以管理员重启」的提示（`_rights_check`、`_boot_rights_show` 状态栏与两行日志、开扫前自检）改为「以最高权限重开界面」／「双击桌面「蓝源扫图助手」快捷方式」／「右键「打开助手界面.bat」→ 以管理员身份运行」 |
| 不动 | `input_rights.py` 三件套（audit/describe/relaunch_elevated）、`_boot_rights_check` 启动探针、F357 只警告不拦、F369 计划任务启动链与 `启动界面_任务内.vbs`、打赏文案口径（永久免费/自愿/不换功能）、`open_tip()` 打开与失败兜底、定位与孔洞飞行链路 |
| 自检 | `py_compile` OK（SHA256 前缀 `6351AC59044D`）；`check_funcs.py` OK 308 / MISS 0；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0 |
| 回退 | 覆盖回 `backup\_backup_20261222_F377_ui_tip_admin\助手界面.pyw` 与 `界面配置.json` |

**真机待验**：重开界面后按钮栏出现「打赏支持」，点击打开 `https://ifdian.net/a/momokey`；权限自检提示文案不再提已删按钮。

## 2026-12-22 14:40 F376 修复：F10/UI 停止后手动传送不跟图、不自动锁定 —— 停止时把任务区广播一并作废

**结论：** 老板「F10 停止一键扫荡后我手动选择地图传送，地图定位、自动锁定的功能就消失了」「手动传送到 xysg 后地图没跟着变过来」「这个问题修过好几遍都没修好」——根因不在定位内核，在 `temp/run_region.json` 这份**任务区广播**停止时没被作废；本次只在 UI `stop()` 里补作废，10~30 行，不动 fly_sweep 主链。

| 项 | 内容 |
|---|---|
| 病根 | F10/UI 停止是 `taskkill /T /F` 强杀，`fly_sweep.py` 正常收工那行 `_touch_run_region(force=True, stopped=True)` 永远执行不到 → 文件里上一张图 `region` 残留、`stopped=false`，`locate_source.run_region()` 在 `RUN_REGION_TTL=240s` 内仍当「活任务」 |
| 症状链 | `_task_region_live()` 拿到假任务区 → `_loc_apply()` 的 F285 防误跳判「定位报 X、任务在 Y」→ **不切画布** → 不锁图、地图不跟人走；240s 后自然过期又恢复 |
| 为什么「修几遍修不好」 | 现象自带 240s 定时自愈：改完重启、等几分钟再看都是好的，现场抓不到；旧口径一直往定位/锁存方向查，查不到点子上 |
| 改法 | `助手界面.pyw` 新增 `_invalidate_run_region(why="ui_stop")`：`stopped=true` + 刷 `ts/t` + 记 `by`，**保留原 region、不删文件**、幂等、异常不外抛 |
| 时序（两枪） | 第一枪在 F351-D2 `zone_lock.invalidate("ui_stop")` 之后；第二枪在 `_release_all_keys()` 之后（进程树已死）——因为 `fly_sweep.log()` 内嵌 30s 节流的 `_touch_run_region()`（写 `stopped=False`），会把停工标覆盖回「在跑」 |
| 文案 | 「任务区广播已作废（run_region·ui_stop）：stopped=true（原 region=xysg）→ 停止后手动传送，地图按定位自动切图与自动锁定恢复」（同 F354，避免读成「本来没任务」） |
| 不动 | TTL 240s、`run_region()` 读法、F347 广播写入纪律、F285 防误跳、F351 锁存四触发点、F10 零延迟急停、游戏交互时序 |
| 开扫侧协调 | fly_sweep 启动即 `_touch_run_region(force=True)` 写回 `stopped=false`，运行中锁图/点击传送后重新认定行为完全不变 |
| 回退 | 覆盖回 `backup\_backup_20261222_F376_uistop_region\助手界面.pyw`，或注释掉 `stop()` 里两处 `self._invalidate_run_region("ui_stop")` |
| 验证 | `py_compile` OK；离线复算 stopped=false→`run_region()`=xysg、stopped=true→None；`check_funcs` OK / `selfcheck` PASS；真机待验（F10 停止后立刻传送，无需等 240s） |

## 2026-12-22 14:00 F375 落码：传送后 / 逃脱传送后统一飞「当天 · 门辖区 · 奇波刷新未覆盖面积最大」的区域

**结论：** 老板「1.索引，改，传送和逃脱传送后都选门覆盖区孔洞最大的区域；前提是计算加上奇波刷新区、减去每天的覆盖区；最后飞的是当天的、门覆盖区孔洞最大的奇波刷新未覆盖区域」——F374 方案正式落码，三处选门全部改成 GAIN 优先。

| 项 | 内容 |
|---|---|
| GAIN 口径 | `门辖区(366m) ∩ 奇波刷新区(R80) ∩ 当天未覆盖黄层`，km²；「加刷新区」= `dt<=80m ∩ 官方红线内`，「减每天覆盖区」= 扣今日黄层（橙=已扫∩刷新区、黄=已扫∩非刷新区） |
| 落码① 索引/前置归位 | `_pick_unswept_gate`：F290-C 空洞距离之前先按 GAIN 降序直接定位，日志「前置归位：F375 收益优先 → 选…」 |
| 落码② 逃脱传送 | `_escape_prefer`：F350-B 三闸全过后按 GAIN 降序取代「离未扫空洞最近」，F350-B 原逻辑仅作 GAIN 全 0 兜底 |
| 落码③ 分区传送 | 候选池 F283 排序后插 F375 重排，**跳过 F287 空洞重排 + >1400 画布超远剔除**；F375 榜前 3 塞进 `_top_hole` 豁免停滞/就近跳过 |
| 落码④ 空洞产值过滤 | `_hole_cells` 出口接 `qiwo_zone.hole_purity()`：未扫大格内刷新区占比 < `QIWO_HOLE_MIN=0.30` 不派单 |
| 大格边长纠错 | `unswept_cells(cell_m=256)` 的 256 实际是**画布单位**（`gap_sweep.CELL=16 世界单位/格`）→ 大格边长 256 画布 ≈ **78.1m**，不是 256m；`hole_purity` 按 `cell_cv` 传参，别当米 |
| 04:00 日切 | 橙/黄覆盖区同源今日黄层 `embed_map.live_cells()`；`DAY_CUT_HOUR=4` + `_game_day()`，跨 04:00 自动换空网格（`user.json explore_day` 非本日一律当空黄层）→ 橙/黄每天 4 点清空，GAIN 随之重算 |
| 实测 GAIN 榜 | fls：花林幽境 0.180 / 执言者祭坛 0.105 / 缤纷巡游团 0.087 / 护林员之家 0.067 / 丰饶谷地 0.053；xysg：雾叶密林 0.133 / 倚风林地 0.101 / 缘岩山地 0.087 / 灰石遗迹 0.072 / 帝那图姆 0.052 |
| 祭坛东侧大洞 | 2400 画布方框内 11 个未扫大格刷新区占比 97.6%~100%，**全部保留**（F287 旧口径因 >1400 画布被全剔）；产值过滤实剔 fls 1 格 `(1408,3456)` 18.4%、xysg 2 格 `(6272,5248)` 7.8% / `(6272,5504)` 0% |
| 新增文件 | `qiwo_zone.py`（只读核算库；缓存 `marks/qiwo_zone_<region>_512.npz`；失败一律 None 让上层退回旧口径） |
| 回退 | `QIWO_ON=False` 或 `FLY_QIWO=0` → 三处立即回 F350-B/F287/F290-C 旧口径 |
| 边界 | F10 急停、1600×900、定位内核、`takeoff/抬升/视角锁` 时序一行未改；`after_tp_lift` 只加一行记账日志 |
| 自检 | `py_compile` OK；`check_funcs` OK 305/MISS 0；`selfcheck` PASS 5/WARN 2/FAIL 0；dry-run 与方案文档数值一致（**真机待测**） |
| 备份与回退 | 改前原件 `backup\_backup_20261222_F375_qiwo_impl\`（`fly_sweep.py` 702516B，SHA256 D52D8FE2…）；改后快照 `backup\_backup_20261222_F375_done\`（6 文件含 `qiwo_zone.py`，SHA256 与当前一致）；改动 9 块 / 净增 236 行 / 仅 1 处 replace（F287 段包 else），全部挂在 `_qiwo_on()` 守卫下；**回退手册 `output\F375_回退与版本记录_20261222.md`（档A 关开关 / 档B 恢复改前文件 / 档C 回 V22）** |

## 2026-12-22 13:36 F374 奇波刷新区收益判定（fls + xysg 双图）：理论最优覆盖率与「值得飞 / 不值得飞」方案，**未改代码**

**结论：** 老板要求「xysg 也加上 + 优化传送后/脱困后扫图判定 + 覆盖率加理论最优值」。本轮**只读核算 + 出方案**，`fly_sweep.py` 一行未改，四账只新增本条。

| 项 | 内容 |
|---|---|
| 数据源 | Cabbird `map-data.json`：worldId 101=`fls`(625 点去重)、100=`xysg`(533 点)；坐标经 `marks/tp_truth.json` 闭式标定（fls s=3.2768 / xysg s=3.900952）转 8192 画布 |
| 可飞 | 官方红线内（`map_bound.dist>0`，512 栅格，1 格 23.84m²）：fls **2.384 km²**、xysg **2.513 km²** |
| 已扫 | 今日黄层 `gap_sweep.load_paint`：fls 1.680 km²(**70.4%**)、xysg 1.873 km²(**74.5%**) |
| **理论最优覆盖率 OPT** | 刷新区∩可飞 / 可飞（R80）：**fls 90.8% / xysg 81.4%**；R60 82.5%/72.7%，R100 95.1%/86.8%，R120 97.4%/90.4% |
| **有效覆盖率 EFF** | 已扫∩刷新区 / 刷新区：fls **70.5%**、xysg **77.9%**；未扫刷新区 **0.639 / 0.452 km²** |
| 负收益 | 界内已扫非刷新区：fls **0.153 km²(9.1% 已扫)**、xysg **0.279 km²(14.9% 已扫)**；R60 时 0.288/0.432 |
| R=80 依据 | 真机 `sparkle_live.jsonl` fls 闪光到最近奇波点：中位 15.3m / P95 40.5m / P99 58.7m / max 84.1m（R60 太紧、R100 开始吃邻区空地虚高） |
| 结构性结论 | R80 外不可产值的可飞区：fls **9.2%**、xysg **18.6%** → xysg 有近 1/5 红线内区域怎么飞都不命中，这是 EFF 上不去的结构性原因 |
| 阈值冲突 | F254 默认 `cov_goal=70` **低于两图满分线**（90.8%/81.4%）→ 一过线就切图 = 系统性少扫 0.639 km²；建议支持 `AUTO = OPT×0.95`（fls 86.3% / xysg 77.3%） |
| 优先区（A 级） | fls：花林幽境·简易节点 未扫 0.180 km²（辖区仅 41.9% 已扫）、执言者祭坛 0.113；xysg：雾叶密林·星脉节点 0.133、倚风林地 0.101 |
| 低产值区 | 辖区刷新区占比：fls 壬阳关 **60.7%**、xysg 风障山坞 **75.0%** → 判不派单；已扫净（GAIN≤0.01km²）fls 贡多洛镇、xysg 幽湾白陵/唤雷遗迹 |
| 孔洞过滤 | 单格 r80≥0.70 值得飞 / 0.30~0.70 可选 / <0.30 剔除：fls 44 格→剔 1 `(1408,3456)` 18.4%；xysg 31 格→剔 2 `(6272,5248)` 8%、`(6272,5504)` 0% |
| 块级 | 两图 2 大块合计 **0.626 km²**（fls #1 0.231/#2 0.161、xysg #1 0.137/#2 0.097）占未扫刷新总量 **57%**；4~6 个 78m 单格小洞合计仅 0.024/0.005 km²，为它飞一趟≈白跑（F372 的 600m 死区正卡在这批小洞上） |
| 判定方案骨架 | 统一 `GAIN=未扫刷新区`、`DENS=GAIN/航程`；「去哪飞」从**距离最近**改**GAIN 最大**（DENS 做同分裁决）。传送后：辖区 GAIN<0.01km² 判扫净直接换门 → 600m 内贴脸(≤250m)先吃 → 否则飞 GAIN 最大块。脱困后：闸②表面 0.70 → **EFF≥0.95 或 未扫刷新区≤0.05km²**；闸③只认 r80≥0.30 且 GAIN≥0.02km²；选门按辖区 GAIN 降序且排除当前门（保留 F350-B） |
| 落码点（未执行） | `after_tp_lift` 6112、`_escape_prefer` 9470、`_pick_unswept_gate` 8988、`_hole_cells` 9360、`_hole_nearest_cv` 9393 / `_hole_near_xy` 9410、`_hood_covs` 9096、`助手界面.pyw` `cov_goal` |
| 上线顺序 | ① `QIWO_ON=False` 只读打印 OPT/EFF/辖区 GAIN → ② 孔洞过滤 → ③ 传送后判定 → ④ 脱困后判定 → ⑤ UI 三数显示 + `cov_goal=AUTO`（每步单独可回退） |
| 产物 | `output\奇波刷新区收益判定方案_双图_20261222.md`、`output\fls_qiwo_mask.png`、`output\xysg_qiwo_mask.png` |
| 备份 | `backup\_backup_20261222_F374_qiwozone\`（四账原件） |
| 未动 | `fly_sweep.py` 及全部 `*.py`、既有四账条目、配置项、`marks` 目录一律未改 |

## 2026-12-22 12:50 V22 可用版本快照登记（老板口径「22号可用版本」）

**结论：** 老板 2026-12-22 判定「目前版本还算稳定」，本轮**只做快照备份与登记，一行代码未改**。基线功能号 **F372**（F373 洞块定向涂满仅有设计稿，未落代码，不在本快照内）。

| 项 | 内容 |
|---|---|
| 快照目录 | `J:\GAL\蓝色星原助手\fly_sweep\backup\_backup_20261222_V22可用版本` |
| 收录 | `fly_sweep` 全量 `*.py`(264) + 四账 `*.md` + `*.json` + 根目录 `助手界面.pyw` / `打开助手界面.vbs` / `启动界面_任务内.vbs` / `界面配置.json` / 启动 bat + `output\任务日志_20261222.md`，**共 290 个文件 / 6.21MB** |
| 未收录 | `fly_sweep\mapcore`（369.89MB 地图内核，另行留档不删）、`temp` / `output` / `records` / `marks` / `frames` |
| 校验 | 目录内 `MANIFEST.md` 逐文件 SHA256（前 16 位）+ 字节数 + 回滚方式 |
| 版本边界 | 含 F368 定位区过期锁回退、F369 双击即高权限、F372 F290 空洞 600m 上限；**不含** F373（未落地）、公开版缺 F364 的既有差异未变 |
| 回滚 | 把快照 `fly_sweep\*` 覆盖回 `J:\GAL\蓝色星原助手\fly_sweep\`，`root\*` 覆盖回 `J:\GAL\蓝色星原助手\` |
| 未动 | 代码、四账既有条目、任务台账、配置项一律未改；本次只新增快照目录与本条 CHANGELOG 记录 |
## 2026-12-22 01:12 F368 定位区过期锁回退（方案A）：`_player_region()` 新鲜锁拿不到就用过期锁显示

**结论（先纠前账）：** 老板昨天说的「定位坏了 / 无法实时定位」，到这一步已经拆成两件事 —— **定位内核没坏**（`mapcore_locate` / `locate_source` / `zone_lock` 自 12-20 起一字未改，A/B 实证明午版与当前版只差 `live age 6~20s` 是否改锁），坏的是**两处读锁的代码只认「新鲜锁」**。F366 补了恒死判据那一处，UI 取区 `_player_region()` 这一处漏着 —— 于是锁 TTL(900s) 一过，判据拿 `None`，「② 锁存」直接跳过，界面上的区就没了。

| 项 | 内容 |
|---|---|
| 病根 | `_player_region()` 里 `_lock = _ZL.zone()`（`fresh_only=True`，TTL 900s）。过期后返回 `None`，`elif _lock in ("xysg","fls")` 不成立 → 回落到 hint / 坐标兜底；两图坐标空间重叠约一半时坐标兜底判不出 → `None` |
| 现场对照 | 同画面独立进程复核 `x=3038 y=3408 region=fls score=0.695`，手动 `reset_tracker()` 立刻出真值；而 UI 侧 40 分钟钉在 `x=3564 y=6000 region=xysg score=0.897`（全区投票假点） |
| 改法 | 新增 `_lock_use, _lock_stale`；`zone()` 取不到时 `zone(fresh_only=False)` 回退，**只供「② 锁存」** 判区；src 标 `zone_lock/过期锁` 便于日志核对 |
| 为什么不一并改 ① | ① 是 `live_pos.map_name` 改锁存的入口，必须继续用**新鲜**锁判冲突（F364 的红线：旧坐标只显示、不改锁）；把过期锁塞进去等于把 F364 堵住的洞重新打开 |
| 防刷屏 | 首条日志 `# ★ F368 新鲜锁不可用（TTL 已过）→ 界面回退过期锁 %s 显示`，同一区只记一次，`_f368_stale_note` 变化才写 |
| 风险 | 过期锁可能是旧图 → 界面可能短暂显示旧区；只影响显示/辅助判据，**不写锁、不驱动定位核心**，换图后由新定位覆盖 |
| 回退 | 删掉 `_lock_use` 回退段、把 ② 分支改回 `_lock` 即可（两版各 5 行） |
| 覆盖 | 主项目 `助手界面.pyw`（4898→4924）+ 公开版 `助手界面.pyw`（4873→4899） |
| 备份 | `_backup_20261222_F368_stalelock\助手界面.pyw`；公开版 `_publish\_backup_20261222_F368_stalelock\助手界面.pyw` |

## 2026-12-21 22:20 F366 定位恒死自愈补死洞：过期锁也参与「报区≠锁区」判定（F364 的 None 短路）



**结论（先纠前账）：** F365 那条「定位不成立，只是停在收获菜单」**只解释了一半，另一半是错的**。22:12 复核：人在世界里、画面正常、独立拿帧调 `mapcore_locate.read_frame()` 稳定出真值 `x=3038 y=3408 region=fls score=0.695`（3/3 中），可同一时刻 UI 侧 `ui_locate.log` 却在 `x=3564 y=6000 head=256.825 region=xysg score=0.897` 上**连续 40 分钟一字不动**、只写「仅记录」，一次 `reset_tracker()` 都没触发 —— 这就是老板说的「无法实时定位」。**真因不是清理版本裁坏代码，是 F364 的判据自己短路了**。



| 项 | 内容 |

|---|---|

| 现场铁证 ①（UI 死报假点） | `ui_locate.log` 22:12:31~22:13:59 共 12 条，11 条是 `x=3564.0 y=6000.0 head=256.825 score=0.897` 逐位相同，全带「仅记录(LOC_STALL_AUTO=False)」 |

| 现场铁证 ②（真值能出） | 独立进程 `reset_tracker()` 后同画面立刻 `fix=True x=3038 y=3408 region=fls score=0.695`；`live_pos.json` 同步刷新（age 1.6s），`pid 62752` 存活 |

| 现场铁证 ③（判据短路的根） | `zone_lock.json` = `zone=fls src=ui_map_name ts=2026-12-21 21:14:42 ttl=900` → **已过期**；实测 `zone()` = `None`，`zone(fresh_only=False)` = `fls`，`hard_zone()` = `None` |

| 病根 | F364 的矛盾判定写的是 `_lk = _ZLc.zone()`（只认新鲜锁）。TTL 一过返回 `None`，而 `None not in ("xysg","fls")` → 整条 `if` 直接短路。于是「报 xysg / 锁 fls」这种**最典型的错锚**永远判不出来，锚点死死咬在 xysg 旧底图上 |

| 改法（F366） | `zone()` 取不到时回退 `zone(fresh_only=False)` 拿过期锁继续判，日志区分 `/过期锁`；**不恢复**「一恒死就自动重置」（`LOC_STALL_AUTO` 仍 `False`）、判据阈值 `LOC_STALL_N=6` 不动，仍是事件驱动 |

| 防抖 | 过期锁通道加 **120s 冷却**（`self._loc_f366_ts`）：万一老板真换了图而锁还没更新，避免每 6 拍重置一次、让定位一直卡在 2.9s/次的全局搜索里慢跑；新鲜锁通道是硬证据，不受冷却限制 |

| 覆盖 | 主项目 `助手界面.pyw`；公开版 `助手界面.pyw` 原本**连 F364 都没有**（只有 F309 恒死日志），本轮把 F364+F366 合并补进公开版 |

| 验证 | 两版 `py_compile` OK；`ast.parse` OK（4898 / 4873 行）；灰盒判定表 **7/7** 通过（含冷却期内、冷却过期、新鲜锁、锁区一致、无锁、非法区 6 个边界）；`check_funcs.py` OK 302 / MISS 0；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0 |

| 未做 | 未真机重启验收（老板的界面在跑 `pid=62752`，未擅自终止）。重启界面后 `ui_locate.log` 应出现「锚点错死(报xysg/锁fls/过期锁)→Tracker重置」，坐标应从 3564/6000 跳到真实位置 |



备份：`J:\GAL\蓝色星原助手\_backup_20261221_F366_stalelock\`（两版 `助手界面.pyw` + 四账原件）。



---



## 2026-12-21 22:10 F365 UI 打赏入口（地址走 json）+ 澄清「清理版本弄坏定位」是本轮假故障



**结论：**

1. **打赏入口**：老板报「别人想打赏都不知道入口」—— 属实。地址此前只写在 README 且仍是「（待填写）」，UI 上一个入口都没有。本轮在两份 `助手界面.pyw`（主项目 + 公开版）都加了「打赏支持」按钮，地址从 `界面配置.json` 的 `打赏地址` 读，**填了才显示**，顺手堵掉了 `_save_cfg()` 整体覆盖写会把地址冲掉的坑。

2. **定位**：老板怀疑「刚才清理版本把定位弄坏」—— **排查后不成立**。不是代码被裁坏，是**当时游戏停在「收获物品」菜单、画面里没有圆形小地图**，定位引擎报「小地图不可见」自然无解；同时 `temp\live_pos.json` 里那份旧坐标还在被旧进程 `pid=62752` 持续写出，看起来像"定位坏了"。公开包裁剪没动任何定位核心模块。

   > ⚠ **本条已被 F366（22:20）更正**：菜单态只是**当时那一刻**的解释，不是老板「无法实时定位」的全貌。22:12 复核时人已在世界里、定位引擎能稳定出真值，UI 侧却仍在 xysg 假点 `3564/6000` 上恒死 40 分钟 —— 真因是 F364 判据在 `zone_lock` 过期返回 `None` 时短路。见上方 F366 条目。



### 一、打赏入口（F365）



| # | 文件 | 改动 |

|---|---|---|

| ① | `助手界面.pyw`（主项目 + 公开版） | `_build()` 按钮行加 `btn_tip`「打赏支持」`width=10`，**建好不 pack** |

| ② | `助手界面.pyw` | `_load_cfg()` 读 `打赏地址`，非空 `pack`、空 `pack_forget`；`_mini_log` 带 `tip=%r` |

| ③ | `助手界面.pyw` | 新增 `open_tip()`：空地址弹说明窗 / 有地址 `webbrowser.open` / 失败弹错误窗给可复制地址 |

| ④ | `助手界面.pyw` | `_save_cfg()` 写盘字典补 `打赏地址` —— 否则点「开始」即清空 |

| ⑤ | `界面配置.json`（两份） | 新增键 `"打赏地址": ""` |



**待老板给值**：爱发电主页地址（形如 `https://ifdian.net/a/xxx`）。填进两份 `界面配置.json` 的 `打赏地址` → 重开界面按钮即出现。README 的「爱发电：（待填写）」也要同步改。



### 二、定位「无法实时定位」的现场取证（未改代码）



| 项 | 实测值 |

|---|---|

| 抓帧 | `wgrab.capture(hwnd=1182168)` → `PrintWindow ok`、`blank=False`、`1600x900`、34.7ms —— **抓帧通道正常** |

| 独立全局配准 | 手动 `reset_tracker()` 后连跑 5 帧 `mapcore_locate.read_frame(region=None)` → **5/5 返回 None**，`status=小地图不可见 可视=False 可用=False 锚龄=无` |

| 当前画面 | `frame_0.png` 经视觉确认为**「收获物品」收获面板**，不在游戏世界，无圆形小地图 |

| `live_pos.json` | `x=3564 y=6000 heading=256.8 region=xysg score=0.897 pid=62752`，`age≈0.4s`（**仍在被写**） |

| `pid=62752` | `pythonw3.11`，StartTime 21:47:39 —— **存活**，是它在持续写旧坐标 |

| `zone_lock.json` | `zone=fls src=ui_map_name ts=21:14:42 ttl=900` → `zone(fresh_only=True)=None`、`zone(fresh_only=False)=fls`、`hard_zone()=None`（**已过期**） |

| `ui_locate.log` | 21:50~21:55 反复「坐标连续 6 拍逐位不变→判值恒死→仅记录(LOC_STALL_AUTO=False)」 |

| 近 4h 改动 | `marks/*.json`、四账、`tp_teleport.py`(21:23)、`assets/app_ui.ico`(21:19)；**`mapcore_locate.py`/`zone_lock.py`/`locate_source.py`/`fly_sweep.py` 一行未动** |

| 模块完整性 | `mapcore_locate / locate_source / zone_lock / pose_state / nav_locate / region_map / mapcore / heading_local` 主项目与公开版**都在** |



**判读**：`live_pos` 报 `xysg` 而 `zone_lock` 锁 `fls`，且那份锁已过期 —— 旧坐标 + 过期锁同时存在，正是 F364 要处理的场景；但 F364 的触发条件是 `zone_lock.zone()`（`fresh_only=True`）返回 `xysg/fls`，**过期时返回 None 直接短路**，所以「锚点错死→Tracker重置」没触发。这是一条**真实的残留弱点**（F364 未覆盖 TTL 过期分支），不是本轮澄清可以带过的部分，单列为待办。



### 三、本轮定性



- 「清理版本弄坏定位」→ **不成立**（模块在、抓帧通、无相关代码改动）。

- 「无法实时定位」→ 主因是**画面不在世界图**（菜单态），叠加**旧进程写旧坐标 + F364 在锁过期时短路**。

- 现在人在菜单里，任何定位引擎都出不了坐标 —— 这也是「前面扫图时还可以」的原因：扫图时人在世界里、小地图可见。



### 四、未动（红线）



`LOC_STALL_AUTO=False`、F309 恒死判据与阈值、`zone_lock` 证据分级 / `HARD_RANK` / `TTL`、`_zone_scope` 硬锁语义、`mapcore_locate` 任何配准参数、传送链路 —— 一行未改。本轮只改 UI 显示与配置读写。



## 2026-12-21 21:35 F364 跨图传送后定位不跟随根治（传送后重置锚点 + 落地复核只认当帧 + 旧坐标不改锁）



**结论：老板报的「从 fls 地图传送到 xysg 后定位不会跟着」，不是一个 bug 而是一个闭环死锁 —— 传送后不重置 Tracker 让定位继续在旧底图上配出高分假坐标，落地复核又把旧图 map_name 当 rank=4 硬证据写回锁存，`zone_lock` 于是把定位范围收窄回旧图，永远配不出新图。四处改动一起断链，其中「传送后重置锚点」是根治那一刀。**



### 现场证据（21:13~21:14）

| 项 | 值 |

|---|---|

| `temp\live_pos.json` | `x=6506.0 y=1116.0 region=fls map_name=弗利斯城邦 score=0.946` |

| `temp\ui_locate.log` | 21:13:46~21:14:30 连续「坐标连续 6 拍逐位不变→判值恒死→仅记录(LOC_STALL_AUTO=False)」 |

| `temp\zone_lock.json` | 末条 `set zone=fls src=ui_map_name rank=1`（UI 读 live_pos.map_name 反写） |

| `temp\run_region.json` | 仍是 `fls`（19:55:55 写入） |



坐标 1.5 小时一动不动、朝向却在变（86.13°）→ 典型的「锚点锚在旧图、local 追踪自洽地配出假位」。



### 四处改动

| # | 文件 | 改动 |

|---|---|---|

| ① | `tp_teleport.py` | `_landed_zone_recheck()` 开头无条件 `mapcore_locate.reset_tracker()`，人换图后新帧走全局搜索 |

| ② | `tp_teleport.py` | 新增 `since` / `wait` 参数；`do_teleport` 记 `_tp_t0`，两处调用传 `since=_tp_t0`；轮询最多 3s 等 `live_pos.ts >= since`，拿不到就 `zone_lock.note("landed_recheck_stale")` 并 `return None`（**不动锁**） |

| ③ | `助手界面.pyw` | `_player_region()` 第①条 `live_pos.map_name` 加新鲜度门 `age <= 6s`：陈旧坐标只显示、不反写锁存 |

| ④ | `助手界面.pyw` | 恒死检测**不恢复** `LOC_STALL_AUTO`（04:25 实测会把人物静止误判成恒死、380px 跳变），改为只在「恒死 且 报的区与锁存区矛盾」时重置一次 Tracker |



### 未动（红线）

`LOC_STALL_AUTO` 默认值、F309 恒死判据与阈值、`zone_lock` 证据分级 / `HARD_RANK`、`_zone_scope` 硬锁语义、F349 固定圆、传送门选择与点击序列 —— 一行未改。`since=None` 时 `_landed_zone_recheck` 行为与旧版完全一致，向后兼容。



### 自检

- `py_compile`：`助手界面.pyw` / `tp_teleport.py` 均 OK

- `check_funcs.py`：全部命中（产品日志里的生效功能都还在）

- `selfcheck.py`：PASS 5 / WARN 2 / FAIL 0（WARN 为既有项）



### 未做

未真机复飞。需一轮「fls → xysg 传送」验收：`ui_locate.log` 应出现 `F364 传送后已重置定位锚点`、坐标从 fls 跳到新芽山谷；若 3s 内无新坐标，`zone_lock` 历史出现 `landed_recheck_stale` 且锁保持旧值。



## 2026-12-21 20:40 PUB-01 公开版干净包生成（对外发布准备）



**结论：从 5873MB / 44629 文件的开发目录，裁出 338.8MB / 2422 文件的公开发布包（zip 239.4MB），只保留生产闭包 + 运行必需资源；UI 公开版只留 3 个使用者页签。主项目 `fly_sweep`、`助手界面.pyw` 本体一个字没动，改动只发生在 `_publish` 副本内。**



### 交付物

| 项 | 路径 | 体积 |

|---|---|---|

| 目录 | `J:\GAL\蓝色星原助手\_publish\蓝色星原助手_公开版_20261221\` | 338.8MB / 2422 文件 |

| 压缩包 | `J:\GAL\蓝色星原助手\_publish\蓝色星原助手_公开版_20261221.zip` | 239.4MB |



### 裁剪依据

- 生产闭包用 AST import 静态解析得出，`助手界面.pyw` + `fly_sweep.py` 为根，闭包 20 个 py；其余 326 个正本 py 判定未被引用，未入包。

- 剔除：`marks` 下 sparkle_samples(1121.9MB)/sparkle_map/sparkle_track/probe_* 采样截图、`_collect`(158.4MB)、`temp`(3354.6MB)、`backup`、`__pycache__`、13858 个 log、184 个 `.bak`/`_backup_*` 源码备份、mapcore 历史备份瓦片（`tiles/fls_bak_*`×2、`tiles/xysg_bak_*`、`maps/_backup_20261216_*`，合计 111.2MB）。

- 保留：`mapcore`（bsm 内核 + assets + data + maps/tiles/poi/cache）、`data\nav` 9 个 bin、`maps` npz、`marks` 顶层 54 个 json。



### UI 公开版清理（仅副本）

- 移除三个内部页签：功能台账、脚本分区、开发备忘 → `_build_tab_feat/_build_tab_scripts/_build_tab_dev` 调用注释、`_dev_on_tab` 绑定注释、`_panel_status()` 调用注释。

- 模组开关页移除「跑自检 check_funcs」「台账体检 feat_audit」两个开发按钮。

- 结果页签：运行 / 运行数据 / 模组开关。



### 验收

- 语法检查：20 个 py/pyw 全部 compile 通过（0 失败）。

- 隐藏窗口构建测试：`BUILD_OK tabs=['运行','运行数据','模组开关']`，无 AttributeError。

- 新增 `README.md`（功能/环境/启动/目录/免责）、`requirements.txt`（numpy/opencv-python/pillow/psutil）、`启动.bat`。



### 遗留风险

- 内置 `mapcore` 源自 APbetterMap 系代码与游戏提取瓦片，许可证未明示，公开分发前需老板自行确认授权边界（结论已单独说明）。

- `marks` 内 `cov_live.json`/`explore_live.json`/`tp_ring_live*.json` 为本机运行快照，体积极小（<7KB），未剔。



---



## 2026-12-21 17:25 F363 真机验证通过（蝙蝠洞现场）



**结论：洞内全黑卡住，22s 判死 → 抬升一次 → 再 22s → 传送，96.2s 完全脱出，替换掉原来「磨 150 秒 + 四级脱障」的几分钟。**



### 现场样本（老板把人物停在蝙蝠洞内暗处，只用默认参数 `DARK_GUARD_SEC=22.0`）



| 时点 | 事件 | 数据 |

|---|---|---|

| 17:10:27 | 入洞判据命中 | `vmean=41.8 / dark45=47.8% / sky_top=3.9%` → `in_cave=True`（同位置 17:10:27 亮区样本 `vmean=201` 判 False，判据没误判） |

| 17:20:56 | 门禁恢复注射 | 之前因 marvis 在前台让位 624.6s，脱困耗时不含让位 |

| 17:21:19 | 满 22s 窗口 | 亮度38 / 暗45 44% / 天空2%，净位移 **1m** → `look_up(2)` + `press_lift(LIFT_ROUNDS+2)` |

| 17:21:26 | 抬升完成 | 动作耗时约 7s |

| 17:21:41 | 抬升后再满 23s 仍不脱 | 亮度42 / 暗45 46% / 天空8%，净位移 **5m** → `tp_escape("洞内全黑 23s 未脱出")` |

| 17:22:17 | 传送落地 | 「雾叶密林·星脉节点」`(2554,4160 h=226)`，位移 **1353m**，坐骑检定 ok |

| 17:22:30 | 传送后保高完成 | `(2622,4120 h=57)`，F351-D4 落地复核 xysg 锁存一致 |

| 17:22:35~41 | 4 次采样 | 全部 `cave=False`（亮度 97 / 天空 20%）→ **出洞确认** |



### 读数

- **决策时间 = 22s**（旧链路要等 `AREA_TP_SEC=150s` 区域滞留 + F265 四级脱障后退 0/22/40/65m）。

- **完全脱出 96.2s**，其中传送自身 46s 是固有成本（M 图 + 坐骑检定 + 保高 4 轮），不是新增损耗。

- **抬升基本无效**：两次净位移 1m → 5m，人几乎没动。以后遇到同类全黑洞，别指望抬高能爬出去，传送才是解法。



### 保护措施真机未误触发

- 同一位置亮区样本 `vmean=201.3 / dark45=4.2% / sky_top=35.5%` → `in_cave=False`，守卫零动作（判据不误判）。

- 桩测（`temp\t_f363_dark_stub.py`）＋真机共同覆盖：「非暗区」「洞内在飞（净位移 2500m）」「开关关闭」「传送后 180s 冷却」四条路径全程不动作。



### 现场验证工具

`temp\t_f363_live.py`（三模式：`wait` 只读等入洞后自动接管 / `run` 立即跑 / `open` 开阔区安全段），

结果落 `temp\t_f363_live_20261221_172241.json` 与 `temp\f363_live_out.log`。以后洞内复测直接复用。



回退不变：`DARK_GUARD_ON = False`；备份 `backup\_bk_20261221_F363_dark`。



## 2026-12-21 16:45 F363 洞内全黑快速脱困：150s + 四级脱障 → 22s + 一次抬升 + 必要时传送



老板口径：「把磨 150 秒 + 四级脱障压缩到 20 秒 + 一次抬升 + 必要时传送，同时保留不会误传送的保护措施」「我人物飞到了蝙蝠洞，你修改后测试一下，会不会逃脱」。



### 一、病根（只读诊断已确认，不是猜）

全黑/低纹理时 `collide_learn` 视觉通道主动丢帧（`low_vis` / `no_info`），`_vis_hits` 永远到不了 `BLOCK_TP_N=3`，撞障传送分支**根本不进**。真正在磨时间的链路是：

`F265 block_escape_staged()` 四级脱障（后退 0/22/40/65m + 抬升 2/3/4/5 连 + 高飞窗口 15/22/30/38s）→ `terrain_escape()`（2 轮 × 8 方向）→ `escape()` → 最后才 `tp_escape()`，再叠 `AREA_TP_SEC=150s` 区域滞留窗口。老板说的「跑好几分钟」就是这两层叠加。



### 二、改法（只动受阻支路，不动正常巡航）

新增 `Pilot.dark_escape_guard()`，插在 `fly_sweep.py` 受阻支路里 F265 **之前**（排在后面会被 L1~L4 先吃掉几十秒）：



| 阶段 | 条件 | 动作 |

|---|---|---|

| 观察 | 连续停在受阻支路满 `DARK_GUARD_SEC=22s` | 不动作、不抓帧（零成本） |

| 第一步 | 满窗口 + 画面 `in_cave()` + 净位移 < 30m | `look_up(2)` + `press_lift(LIFT_ROUNDS+2)`，**不传送** |

| 第二步 | 抬升后再满一个窗口仍不脱 | `tp_escape("洞内全黑 …")` + `after_tp_lift()` |



### 三、四道防误传送保护

1. **只在本就卡住的支路里跑**：调用点是 `advance()` 判定「低速受阻」之后，正常巡航根本进不来。

2. **画面必须是暗区**：复用 `terrain_guard.in_cave()`（vmean<85，或 dark45>28 且 sky_top<6，或 sky_top<2 且 vtop<110 且 lap>300），白天开阔区不会命中。

3. **净位移闸门**：窗口内位移 ≥ `DARK_GUARD_NET_M=30m` 判「人在飞」，直接重置窗口，不抬不传。

4. **传送冷却**：`DARK_GUARD_TP_COOL=180s`，防「刚传走又被判卡再传回去」的死循环。



### 四、两个实现坑（已处理）

- **洞内读不到坐标**：`read_pos()` 常返回 None，旧写法会因为 `_dark_ref is None` 每次重置窗口、永远不触发 → 改成 `cur=None` 时窗口照走，迟到坐标再补位移基准。

- **正常飞行后窗口不归零**：守卫只在受阻支路被调用，长时间不卡时 `_dark_t0` 会停在很早 → 加 `_t > max(4×窗口, 60s)` 视为新窗口，避免「一卡就抬」。



### 五、验证

- `py_compile` rc=0；`check_funcs.py` OK 299 / MISS 0；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0。

- 桩测试 `temp\t_f363_dark_stub.py`：洞内静止 → 首拍 None、二拍 `lift`、三拍 `tp`；非暗区 / 洞内在飞 / 开关关闭三条全程 None；传送后冷却 179s 内不再动作。

- **真机未跑**：老板人在蝙蝠洞，等现场跑该段拿「脱出耗时」实测样本；桩只能证分支，不能证收益（F360/F362 教训）。



回退：`DARK_GUARD_ON = False`（或把 `DARK_GUARD_SEC` 调大），备份 `backup\_bk_20261221_F363_dark`。





## 2026-12-21 15:20 F361 生效（自愈段复用省 1 次配准 / 1.7s）+ F362 回滚（真机反例：砍掉的正是能救回来的第 2 轮）



接 14:55 条目，本轮把两项都做完实机 A/B，按老板「没优化都回滚」逐项裁定。



### 一、F361 → 生效，但只保留「复用」一半

| 组 | bring_in_view | see | 复用 | 加速自愈 | 拖拽 | 自愈 | 最终距中心 |

|---|---|---|---|---|---|---|---|

| A 开（15:07） | 29.4s | 6 次 / 10.6s | 1 次 | — | 5 次 | 1 次 | 34.8px |

| B 关（15:08） | 31.1s | 7 次 / 12.6s | 0 | — | 5 次 | 1 次 | 34.3px |



同靶子（幽湾白陵·简易节点 3402px）、同起点、拖拽与自愈次数逐项一致，唯一差异是省掉的 1 次 `see`（约 1.7s），收敛精度一致

→ **可证明优化，保留**。回退开关 `FLY_R6_NO_F361=1`。



**与此同时删掉 F361 的另一半 `fast_heal`（拖一次失败即提前自愈）——实测是负优化：**

- 放宽版（15:04）：37.0s / 自愈 **2 次** / 最终距中心 **184.8px**（未达锚定标准）

- 老路径（15:06）：31.3s / 自愈 1 次 / 最终距中心 34.8px

- 机理：提前自愈会多降一档，视野被过度缩小，最后一次配准的定位精度反而变差，还多付一次滚轮+settle。

  真机 `pick_start` 常只给 1 个净空候选，单次 `moved=False` 不足以证明「撞死边界」，原 `stall>=2` 的二次确认必须留着。



### 二、F362（兜底 B 项）→ 回滚，整文件还原

- **桩验证 PASS**：`bring_in_view` 恒返回 None 时，开=调 1 次即打印 `F361-B … 跳过第2轮`、`res=None`；关=跑满 2 次。分支逻辑正确、开关有效。

- **真机反例（回滚依据）**：15:03 真实 `tries=2` 场景，第 1 轮三顺位 + 二次更正全落空（预测点 40px 内无可用亮块，判空地、不盲点、不违规点击），

  第 2 轮重新拖图后 `偏差 5.8px` 命中并**成功传送 `(3194,6312 h=0)`** —— 这一轮正是 F362 要砍掉的，而它是能救回来的。

- 结论：F362 在真机唯一可复现场景上砍掉的是高成功率补救轮，换门到别的传送点成功率与耗时都不可控 = 正确性风险 + 无实测收益。

- 处理：`tp_goto.py` 用 `backup\_bk_20261221_F361_B	p_goto.py`（44728B / MD5 `B4BA03A70C6AE34200182E2F1391F334`）整文件还原，

  `_b_fast` / `F361-B` / `FLY_TP_NO_FASTGIVEUP` 零残留。



### 三、涉及功能回归

- 正常传送路径：14:55 `do_teleport(xysg, by_name=True)` `ok=True 45.0s`（F360 基线 44.7s），第 1 轮命中「狼嚎平原·星脉节点」`(3194,6312 h=0)`，未见跳过日志 → 主线未破坏。

- 拖不动自愈段：见上表（F361 唯一改动区，A/B 各一组，收尾均 `to_work` 回 `s=1.188` + `close_map=True`）。

- 界面卫生：所有探针组收尾 `scene=world`，未留 M 大地图。

- 静态：`py_compile OK`；`check_funcs.py` OK 298 / MISS 0；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0。



### 四、当前落盘

- `tp_ring6.py`：F361 复用保留 + fast_heal 已删（含两条负优化实证注释）。

- `tp_goto.py`：完全等于改动前原版。

- 四账：`FEATURES.md` F361 → `生效`（附 A/B 数据）、F362 → `已回滚`；本文件；`DEV_NOTES.md`；`REQUIREMENTS.md`。



## 2026-12-21 14:55 F361 + F362：拖不动自愈段省两次重复配准；兜底 B 项砍掉第 2 轮同因重跑（随后实机测，没优化都回滚）



> 实测结论见 15:20 条目：F361 只保留「复用」一半并生效，`fast_heal` 负优化已删；F362 真机反例回滚。



老板原话：「1.索引，F361 和兜底 B 项，改了，做个实机测试，特别是涉及到的功能，免得出问题，没优化都回滚。」

定级：**低风险**。两处都不改判据、阈值、自愈动作，只去掉「同一个问题一分钟内问两遍」。



### 〇、索引（按项目红线第一步，改代码之前）

- `tp_ring6.py` 承载 7 项（生效 6）：F74 / F86 / F87 / F236 / F249 / F335；F360 已回滚。

- `tp_goto.py` 承载 15 项（生效 13）：F74 / F80 / F81 / F82 / F87 / F155 / F209 / F244 / F248 / F249 / F303 / F305 / F335。

- 结论：本次只动 `bring_in_view` 的自愈段与 `goto` 的轮次收口，逐条核对未受影响的是 F86（淡入稳定）、F87（工作档口径）、

  F155（TP_SENT 哨兵）、F244 / F303 / F305（点击前的支撑校验与盲点上限）、F335（回升工作档必须排在交付之前）。



### 一、F361 改了什么（`tp_ring6.py`）

病根（量出来的，不是猜的）：14:25 拖拽专项该段 11 次 `see` / 31.0s，其中两次是重复问同一件事——

1. `_wide_heal` 里的 `_to_wide()` 已经 `settle` 过并算出完整 `st`，却只返回 `s`，下一轮循环开头又重拍一次 `see`；

2. `drag_map` 已经把 `DRAG_TRIES=3` 个候选起点全试过且全 `moved=False`（撞地图边界/输入被吃，这是硬信号），

   代码仍要等 `stall` 累到 2 才自愈，中间空跑一轮 `see`。



改法：

- `_to_wide()` 返回 `(ok, s, st)`；`_wide_heal()` 返回 `(ok, st)`；`bring_in_view` 用 `_pend_st` 接管该 `st` 当本轮结果（`rec["reuse"]` 记账）。

- `drag_map` 全候选 `moved=False` 时置 `stall=2`（`rec["fast_heal"]` 记账），直接走原自愈分支。

- 没动：`stall>=2` 老阈值路径、`STALL_HEAL_MAX`、`_wide_heal` 里的 `map_state` 确认、`escape_layer` 兜底、

  `CENTRE_R` / `DRAG_RESTORE_R`、F335 的回升顺序。

- 新增量化日志：`[goto] 第N次 bring_in_view：see=..次 ..s 复用=.. 加速自愈=.. 拖拽=.. 自愈=..`



**和 F360 的本质区别（F360 被回滚的原因就是这条）**：F360 复用正常拖拽轮的 `st2`，且 `stall>=2` 时 `carry=None` 把复用自断，

真机拖不动场景 0 次触发；F361 复用的是自愈分支内部刚算出的**同档静止帧**，只跨「降宽档」一个动作，不跨缩放档。



### 二、F362 改了什么（`tp_goto.py`，即「兜底 B 项」）

口径来自 12-20 那份统计（282 次传送事件）：失败一轮中位 45s、最长 116s。

改法：`goto` 新增 `_b_fast = (tries<=2 and FLY_TP_NO_FASTGIVEUP!=1)`，第 1 轮落在两个「不可自愈」退出点时直接 `return None`：

1. `bring_in_view` 返回 None（自愈已走完）；

2. 三顺位点击 + 点空后二次更正全落空（`if not ok` 分支末尾、清层之后）。

- 只对 `tries<=2` 生效：`tp_teleport` 传送主线、`fly_sweep.py:11621` 失锁兜底；

  `gap_sweep.py:630`、`tp_ring.py:594`、探针的 `tries=3` 不受影响。

- 配准失败（`if not st:` continue）仍保留重试——那类抖动下一轮确实可能过。

- 回退开关：`FLY_TP_NO_FASTGIVEUP=1`。



### 三、备份与四账

- 备份：`backup\_bk_20261221_F361_B\`（`tp_ring6.py` 27082B / `tp_goto.py` 44728B / 四账原件；MD5 `B2C31036…` 校验一致）。

- 四账：`FEATURES.md` 新增 F361 / F362（状态「待验」，验完改「生效」或「已回滚」）、本文件、`DEV_NOTES.md`、`REQUIREMENTS.md`。



### 四、静态验证

- `py_compile` OK；改动后 `tp_ring6.py` 29446B / `tp_goto.py` 47291B。



## 2026-12-21 14:31 F360 回滚：无实测收益，整文件还原



**判定：F360 无可证明收益，按老板「没改善就回滚」执行回滚。**



**证据链**

- 14:25 拖拽路径专项（`temp\f360_drag_path_test.py`）：人为拖偏视野使目标离中心 3410.7px，`bring_in_view` 走满 4 轮拖拽，但 4 次 `drag_map` **全部 `moved=False`**（撞地图边界），实际走的是「拖不动自愈」分支（2 次宽档 `_wide_heal` + 3 次滚档 `zoom_work.to_work`），`carry` 只在 `moved=True` 之后设置 → **F360 复用分支真机 0 次触发**。

- `see()` 实调 11 次 / 31.0s（6 次普通 + 2 次 wide + 3 次 zw），与旧版 `2N+1`、新版 `N+2` 均不吻合——因为该分支本就不设 `carry`，F360 未参与。

- 14:08 / 14:11 两次试飞 `ok=True`（36.0s / 35.0s）ready0 仅 3s，未触发拖拽；14:23 试飞 52.2s（`ok=True`）但起步时多一次「小地图不可见→强制关图→重开」，总耗时差异来自起步状态，不能记到 F360 头上。



**执行**

- `tp_ring6.py` 整文件还原 `backup\_bk_20261221_140542_F360\tp_ring6.py`（27082B，12-18 原件）；`py_compile` OK。`tp_goto.py` 当时未改动，无需回退。

- F360 版已存档 `backup\_bk_20261221_rollback_F360\tp_ring6.py.f360`，将来若要重启用可直接取回。

- 四账同步：`FEATURES.md` F360 状态改「已回滚」，`CHANGELOG.md` / `DEV_NOTES.md` / `REQUIREMENTS.md` 同步登记。



**遗留的真实瓶颈（下一步候选 F361）**

- 「拖不动到边界」时的自愈段：4 次无效拖拽 + 2 次宽档 + 3 次滚档 = 11 次 `see` / 31.0s，是全流程最大单点浪费；对比视野不偏时 ready0 只要 4s / 3 次 `see`。

- 该段每次 `_wide_heal` 与 `zoom_work.to_work` 都重新整幅配准，且 `stall>=2` 后强制 `carry=None`，复用点天然被关掉——真要省时间，得在这里动，而不是在正常拖拽轮里动。



## 2026-12-21 14:12 F360：拖图配准结果跨轮复用（传送优化第二条）



老板原话：「1.索引，改吓一跳」

定级：**低风险**。只把已算出的配准结果往下传一轮，判据/阈值/自愈分支全部不动。



### 一、先取证：ready0 段 24 秒是什么

`fly_sweep_20261221_134757.log`（F359 试飞）：13:48:17 进工作档 → 13:48:41 `tpname_1_ready0` 稳定，中间 **24 秒**。

`temp/` 落盘时间线证明这 24 秒是 10 次配准帧：`_a`、`_0`、`_m1`、`_1`、`_2`、`_3`、`_m3`、`_4`、`_m4`、`_5`，其中 4 次拖拽。

`tp_ring6.bring_in_view()` 每轮结构是「`see()` 配准 → 算 `d_c` → 拖 → 再 `see()` 得 `st2` 判是否还在动 → 下一轮开头又 `see()`」，

**拖后那次 `st2` 已经是下一轮要的答案，却在循环开头被重新算了一遍**。单次 `see` ≈1.4s（settle 0.85 + 截图 0.4 + sift 0.37）。

→ 与 F359 那次同样是「同一个问题一分钟内问两遍」，这次问的是「目标现在在哪」。



### 二、本条改了什么（只动 `tp_ring6.bring_in_view`）

1. 签名加 `initial_st=None`（默认 `None`，5 个既有调用点 `homegate_run.py:66`、`tp_click_probe.py:27`、`tp_goto.py:428`、`tp_ring6.py:520` 行为不变）。

2. 循环开头：`carry` 非空则直接用 `carry` 当本轮 `st` 并清空，否则才 `see()`。

3. 拖后 `st2` 判定处：`carry = st2 if stall < 2 else None`；进入 `stall>=2` 自愈分支（滚档/清层/重开图）时 `carry` 保持 `None`，下一轮重新配准。

4. `tp_goto.goto()` 一行没动 —— 它拿到的是 `bring_in_view` 的返回值，语义不变。



### 三、验证

| 项 | 结果 |

|---|---|

| `py_compile` tp_ring6/tp_goto | OK |

| `check_funcs.py` | 根目录覆盖正常，全部命中 |

| 桩测试（旧 vs 新，同一虚拟时间线） | 旧 `see=5` / 新 `see=4`；`pts`、`centre`、`trace` 轮数全一致 → **PASS** |

| 真机试飞 14:08:41 | `ok=True` 36.0s，ready0 段 3s（**目标在中心内，未触发拖拽**） |

| 真机试飞 14:11:11 | `ok=True` 35.0s，ready0 段 3s（同上） |



**诚实说明**：两次真机都恰好命中「目标已在中心 200px 内」的通路，`bring_in_view` 第 0 轮就 `return`，复用逻辑没被执行 ——

这两次只证明「没改坏」，**不能**当作收益证据。收益证据来自桩测试的 `see` 次数差。

拖拽场景实测仍待一次需要拖图的目标（视野偏移大的那类门）。



### 四、回退

`backup\_bk_20261221_140542_F360\tp_ring6.py` + `tp_goto.py`（成对），四账 `.bak` 同目录。



## 2026-12-21 13:50 F359：关图复核跳过「已知重复前置判断」（传送优化第一条，试飞前唯一代码改动）



老板原话：「2.索引，不开 LOC_STALL_AUTO,先备份，然后你改，一条一条来，改一条，试飞传送一次」

定级：**低风险**。只加一个可选参数 + 两条调用点传参；判定口径、复核口径、预算口径全部不动。



### 一、先取证：75 秒传送到底烧在哪（`fly_sweep_20261221_123729.log`）



| 阶段 | 时间戳 | 耗时 |

|---|---|---|

| 判区（ensure_map 配准通过） | 12:37:29→12:37:32 | 3s |

| **关图复核（close_map 前置 map_open_now）** | 12:37:32→12:37:46 | **14s，一次 M 都没按** |

| zoom 纠到工作档 | 12:37:46→12:37:52 | 6s |

| **R6.see 配准 + bring_in_view 拖图** | 12:37:52→12:38:27 | **35s** |

| 锚点 + 点传送按钮 | 12:38:27→12:38:32 | 5s |

| 点完等落地坐标 | 12:38:32→12:38:38 | 6s |

| 落地重锁（F338 上层） | 12:38:39→12:38:41 | 2s |



第二个传送窗口 12:42:37→12:42:52 关图复核同样 15 秒。

→ **落地重锁只有 2 秒，不是瓶颈**；`for k in range(20)` 与 `PRE_TP_SETTLE=1.2` 都不是主因，本轮不动它们。



### 二、本条改了什么（只动「关图复核」）

1. `tp_map.py::close_map()` 新增 `known_open=False`；为真时跳过前置 `map_open_now()`，直接进按 M 流程，并打 `[关图] 调用方已确认图开着…`。

2. `tp_teleport.py::_tidy()` 新增 `known_open` 并透传 `close_map(hwnd, known_open=bool(known_open))`。

3. `tp_teleport.py::_ensure_zone()` 两条 `return True,"same"` 归途（①`mapsafe.ensure_map` 配准通过 ②`_map_zone` 逐区反查命中）改传 `known_open=True`：这两处都是拿 SIFT 对着**开着的地图**配准命中，图开着是硬证据。



### 三、为什么不改后置复核

F347 的账不能翻：后置复核仍是 `aa_ui.bigmap_open` + 窄档 `scan` + `read_pos`，「判不出」永远不等于「已关」；`read_pos` 有旧坐标本身不构成"图已关"的证据（12-06 实测假通过）。本条只砍重复的前置判断，不放松任何判据。



### 四、预期收益与回退

预期 5~10 秒/次传送，同时解决「图其实没关」的隐患（旧行为烧完 14 秒直接返回 False，图还留在屏幕上）。

回退：`backup\_bk_20261221_133359\tp_map.py.bak` + `tp_teleport.py.bak`（两文件成对回退）。



### 五、验证（静态）

`py_compile` OK；`check_funcs.py` 全部命中、`全部命中：产品日志里的生效功能都还在`；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0。



### 六、真机试飞（2026-12-21 13:47:57→13:48:56，zone=xysg，max_try=1）



| 阶段 | 时间戳 | 本次 | 12:37 那次 |

|---|---|---|---|

| 起手 → 判区配准通过（含门禁接管） | 13:47:57→13:48:04 | 7s | 3s |

| **关图（跳前置复核）** | 13:48:04→13:48:08 | **4s** | **14s（省 10s）** |

| 开图 boot 稳定 + 判定 | 13:48:08→13:48:14 | 6s | — |

| zoom 纠到工作档 | 13:48:14→13:48:17 | 3s | 6s |

| **ready0 稳定（R6.see + bring_in_view）** | 13:48:17→13:48:41 | **24s** | 35s / 51s |

| 锚点 + 点传送按钮 | 13:48:42→13:48:43 | 1s | 5s |

| 点完 → 世界界面 | 13:48:43→13:48:50 | 7s | 6s |

| 坐骑检定 + 保高 | 13:48:50→13:48:56 | 6s | — |

| **总计** | | **59.6s** | 75~78s |



验证要点：

- 日志出现 `[关图] 调用方已确认图开着（配准/反查命中）→ 跳过前置复核，直接按 M`，**一次按 M 到位**，无「超预算」、无「收尾关图未确认」。

- 图确实关掉了：紧接着 `tpname_1_0_boot` 能正常开图并配准命中 661 inliers（若图残留在屏幕上，开图会判成已开、后置复核会报未确认）。

- 门级二次确认通过：`门 ID worldmap_100.json:200128（狼嚎平原·星脉节点）→ xysg`，门账本已记 `world=(-227.3,-602.8)`。

- 落点 (3194,6312 h=10)，位移 0m（原地门，符合预期）；保高完成 (3182,6322 h=74)；F351-D4 落地复核 `新芽山谷` 与锁存一致。

- 全程 `LOC_STALL_AUTO` 保持 `False`，未触碰定位内核、未启 APbetterMap、未访问 8765、未抢键鼠连点。



**新证据（第二条的靶子）**：关图省下 10 秒后，最大单点变成 `ready0` 段 24 秒（12:37/12:43 两次分别是 35s / 51s），即 `R6.see` 地图配准 + `R6.bring_in_view(tries=10)` 拖图把目标点拉进视野。落地重锁（2s）与 `PRE_TP_SETTLE`（1.2s）已确认不是瓶颈。



## 2026-12-21 13:45 F358：大肥鱼-Ollama 空闲释放显存「彻底静默」（关窗、保留释放）



老板原话：「1.一、大肥鱼-Ollama空闲释放显存把窗口给关了。」

定级：**中风险、老板已明确授权**（改计划任务动作 + 新增 VBS 壳）；改前已备份任务 XML 与 guard 脚本。

注：本条属「蓝色大肥鱼工作区」环境侧变更，**不进本产品 FEATURES 台账**（不涉及 fly_sweep 代码）。



### 一、病灶

每 60 秒闪一次蓝窗，来源不是 ALAS：计划任务 `大肥鱼-Ollama空闲释放显存` 直接 `powershell.exe` 拉起，conhost 先建可见窗口、`-WindowStyle Hidden` 才生效 → 一瞬闪窗。任务 `Hidden=False`、重复 `PT1M`。



### 二、改了什么

1. 新增 `C:\Users\MSN\Documents\蓝色大肥鱼工作区\tools\Run-OllamaGuard.vbs`（523B，ANSI/GBK）：`sh.Run cmd, 0, False`，从出生就隐藏，内部命令行与原任务一字不差。

2. 计划任务动作：`powershell.exe` → `wscript.exe //nologo "…\Run-OllamaGuard.vbs"`，`Hidden=True`。

3. **`ollama_vram_guard.ps1` 一个字节没改**（SHA256 与备份一致 `A4625660…AEF34`），释放逻辑原样保留。



### 三、验证（不是"看起来不闪了"）

- `flash_watch.ps1` 用 EnumWindows 监控 135 秒、含 2 次主动触发：无新增可见 `ConsoleWindowClass`，只有既存的 WindowsTerminal 基线窗；可见 powershell 主窗口数 0。

- 释放功能实测：加载 `qwen3:8b keep_alive=10m` → 静置 100 秒 → 走 VBS 触发 → 15 秒后 `/api/ps` 已无模型，`vram_guard.log` 记 `UNLOADED model=qwen3:8b idle=102s`。

- 未空闲不误卸：`keep_alive=30s` 加载后 12 秒触发，guard 正确跳过。



### 四、回退

`backup\_bk_20261221_133359\Task_大肥鱼-Ollama空闲释放显存.xml`（`Register-ScheduledTask -Xml` 还原）+ `ollama_vram_guard.ps1.bak`。



## 2026-12-20 18:30 F355：分区传送「本块」日志补「距该门距离 + 占辖区半径比例」（零风险，只加日志）



老板原话：「1.索引，A（零风险，只加日志）：block_teleport 打印时带上『本块名 + 距该门距离 + 占辖区半径比例』，一眼分清是几何最近还是真在辖区里。加这个吧，人物快速移动的，一下子就过界了，」

定级：**A 项＝零风险只加日志**，选块/换块/落地门记账判据一行不改。



### 一、为什么加

上一轮已查实：18:09:36 起手落地森彩灵蝶、18:14:10 换块却报「本块 迹影崖谷·星脉节点 已扫 100.0%、已飞 4 段」，

根因是 `block_teleport()` 里 `cur_name` 由 `covs` 纯几何最近邻得出（`math.hypot` 取最小），不读落地门、不校验半径。

段3 起 (3452,2292)、段4 起 (3756,1646)，离迹影崖谷·星脉节点(≈3783,2144) 仅 362/499 画布（≈94/130m）→ 归属名自然跳过去。

这不是二次传送，也不是 F352 那类「计划门 vs 实际落地门」打架。老板口径：「人物快速移动的，一下子就过界了。」



### 二、改了什么（`fly_sweep.py::block_teleport()`）

1. 取数：最近邻循环后补 `cur_d = dmin`，`except` 一并置 `None`；`cur_name/cur_cov` 计算与语义不变。

2. 打印：本块日志由

   `本块 %s 已扫 %.1f%%…`

   改为

   `本块 %s〔距该门 %.0f画布≈%.0fm，占辖区半径 %.0f%%（在辖区半径内／已出辖区·纯几何最近）〕已扫 %.1f%%…`

   半径口径：`(_rmap or {}).get(cur_name) or BLOCK_TP_HOOD_R`，与「下一块」显示同域，不新增数据源。

   占比 > 100% 直接标「已出辖区·纯几何最近」，读日志不用再反算坐标。

   取不到距离或半径时降级打「未知」，不抛异常、不影响主日志与传送流程。



### 三、明确没动

`cur_name/cur_cov` 判据、`_done_cov/_done_legs` 换块闸、`_pool` 选块与门覆盖判据、F352 的 `_TP_LAND["gate"]` 落地门记账、

F283 到访登记/停滞账本、F10 急停链路，全部不碰。



### 四、自检

- `py_compile fly_sweep.py` OK

- `check_funcs.py`：全部命中（生效 294 → 295）

- `selfcheck.py`：PASS 5 / WARN 2 / FAIL 0

- 备份：`fly_sweep\backup\_backup_20261220_1830_F355本块名距离半径日志`

- **未真机复飞**：本条纯日志，下次换块日志出现即验证。



## 2026-12-21 10:22 F356：输入权限护栏 —— Medium 助手向 High 游戏的 SendInput 被 Windows UIPI 静默丢弃（治「一键扫荡点了开始、进程起来了、游戏一动不动」）



老板原话：「一键扫荡无法开始、点开始后起不来或起来即失败」，并要求「代码侧该修的必须真修改掉」。

依据：`fly_sweep\output\UI无法运行_复现定位_20261221_v2.md`（复现定位报告 v2）。

定级：**A 项真修复**（本机权限事实，非猜测）；不动 `ensure_fly`／脱障／定位／航段判据，只加**只读取证 + 开扫前拦截 + 一键提权**。



### 一、为什么加（报告实测定性）

- 助手进程 **Medium 完整性级别、未提权**；游戏 `AzurPromilia` 由 PCLauncher 以 **High + Elevated** 拉起。

- Windows **UIPI 会静默丢弃** Medium→High 的 `SendInput`：**API 返回成功、日志零报错**，游戏里 45 秒速度恒 `0.0 m/s`；

  WASD、空格抬升、K1→K2→K3 切人**全部无效**；`ensure_fly` 探针 `dg/db` 仅 0.0001/-0.0012、`key_ok=None`。

- 所以现场看到的「起来即失败／点了开始没反应」**不是崩溃、不是卡死、不是坐骑**，是**键没送进游戏**。

  旧版没有任何一处会告诉他这件事，只能干等或以为脚本坏了。



### 二、改了什么

**新增 `fly_sweep\input_rights.py`（纯只读自检，不改任何游戏状态）**

- `proc_info/self_info/hwnd_info`：ctypes 读 进程名／路径／`TokenIntegrityLevel`／`TokenIsElevated`；

- `audit()`：比两端完整性级别，返回 `checked/ok/need_admin/reason`；**判不了就不拦**（游戏没开、取不到 RID、平台不支持 → `ok=True`），不误拦正常工作流；

- `describe()`：压一行中文给日志；`relaunch_elevated()`：`ShellExecuteW("runas")` **由系统弹 UAC**，不静默提权、不伪造凭据。



**主链 `fly_sweep.py`**

1. import 区按既有风格 `try: import input_rights`，缺模块只 `[warn]` 降级，不阻断；

2. 新增 `audit_input_rights(stage, hard)` + `_RIGHTS` 状态；

3. `run()` 起手（非 `dry_run`）先取证：不足则 `log` 说清 + **`return 4`**，本轮不飞（省掉全程 0.0 m/s 空转）；

4. `_send()` 在 `SendInput` 前加护栏：判定不足直接抛 `RuntimeError`，走既有门禁中止链；

5. `"输入权限"` 并入 `_GATE_MARKS` → 按**可预期停止**处理，不当成崩溃；



**界面 `助手界面.pyw`**

6. `start()` 开扫前自检：不足弹「需要管理员权限」，确认即 `restart_as_admin()` 提权重开；拒绝则**不启动**并在状态栏写明；

7. 按钮栏新增「**以管理员重启**」（`restart_as_admin`：优先 `pythonw.exe`、UAC 取消有明确文案、重启前先 `root.after` 关旧窗，不双开）；

8. 开界面 1.5s 后 `_boot_rights_check()` 后台线程先探一次，不够就**状态栏标红**，不用等点开始；

9. `_done()` 认**返回码 4**，打印「输入权限不足 → 点以管理员重启」人话提示；

10. 权限结论写进 `界面日志_*.txt`（`输入权限自检：…`），事后可查。



**顺手治黑框（报告旁路项 B）**

11. `_fly_scan_running()` 旧实现每次起 `powershell Get-CimInstance`（两个 30s 定时器 ≈ 每 15s 弹一次短命 powershell 黑框），

    改 `psutil.process_iter(["cmdline"])` **纯进程表查询、不创建子进程**；没装 psutil 就返回 False（宁可不查也不弹框）。



### 三、明确没动

`ensure_fly` 探针与脱障 `_tidy`、`close_map`/`map_open_now` 判据、定位与地图链路、航段与覆盖率门、`--force-multi` 与全部命令行参数：

**一行未改**。`SendInput` 键码表与 **F10 急停**链路原样保留（急停仍走 `release_all` + 门禁 abort）。

全程不抢键鼠、不连点、不启动 APbetterMap、不访问 `127.0.0.1:8765`。



### 四、自检

- `py_compile` **双解释器**：`助手界面.pyw` / `fly_sweep.py` / `input_rights.py` → **rc=0 / rc=0**（ALAS toolkit py3.7.6 + APbetterMap venv py3.11）

- `input_rights.py` 直跑：`[输入权限] 可达｜级别够：游戏 AzurPromilia.exe(High 高) ≤ 助手 python.exe(High 高)`（当前上下文为 High，识别正确）

- `check_funcs.py`：**OK 296 / MISS 0**（F356 生效行 7 个锚点全命中；【根目录覆盖】正常）

- `selfcheck.py`（全量）：**PASS 5 / WARN 2 / FAIL 0**（语法编译 362 文件全过；台账锚点全命中；关联树 296 项覆盖 127 文件；记账完整性 PASS）

- `feat_audit.py --miss`：未登记 113 项**全为孤立探针脚本**（「被活脚本引用 0」），`input_rights.py` **无漏记**

- 改动前基线：`selfcheck.py --quick --no-write` → PASS 3 / WARN 1 / FAIL 0

- 备份：`fly_sweep\backup\_backup_20261221_1014_F356输入权限护栏\`（`fly_sweep.py` 685753B + `助手界面.pyw` 247482B）

- **未真机复飞**（本轮硬约束禁抢键鼠）：验收判据见 `output\任务日志_20261221.md`



## 2026-12-20 17:44 F353+F354：满覆盖辖区不再被 BOSS/幻兽候选选回去 / 解锁文案改成「锁已失效，主动解锁」



老板原话：「A + C先做，B.点不到传送按钮别死等两分钟。45秒会不会太长？测试中计算下时间，或者不等，重新点传送之类的都测下」。

定级：**A/C 只动选块覆盖闸与日志措辞；B 本轮只测算、不改代码**。



### 一、F353（A）满覆盖辖区不再被 BOSS/幻兽候选选回去



病根（真机日志 `fly_sweep_20261220_171124.log` 可复算）：

- 17:16:23 `门覆盖判断：12/12 个传送门辖区已被扫图覆盖`；17:16:24 `BOSS/幻兽点覆盖判断：5/5`；

  17:16:24 却仍选中 `下一块 森彩灵蝶（已扫 88.3%，未覆盖门 0 个）`。

- 机制：`_tp_zone_block()` 里 BOSS/幻兽候选 `_boss_cands(_grp)` 是独立并入 `_pool` 的，并入时只排除

  「当前辖区」与「无可飞面积 `_np_ok`」，**不看覆盖率**；随后 F287 按「离未扫空洞最近」排序，把满覆盖门选回来。



改动（单文件 `fly_sweep.py`，函数 `_tp_zone_block`）：

1. BOSS/幻兽候选并入循环里加覆盖闸：`float(_bc[0] or 0.0) >= GATE_COV_DONE` → `continue`

  （`GATE_COV_DONE = 0.60`，与门覆盖同一常量，没造新阈值），并打

  `F353 BOSS/幻兽候选剔除 N 个已扫满辖区（覆盖 >= 60%）-> 不再当下一块`。

2. F343 兜底两级降级：旧代码「`_pool` 空且 `_holes` 非空 → 放开全部辖区」会把刚剔掉的满辖区原样放回；

  现改为 `_cool = [覆盖 < GATE_COV_DONE 的辖区]`，`_pool = _cool or 全部可用辖区` ——

  **还有没扫满的就只飞没扫满的，全区都满才放开全部**（保证不原地磨）。

3. 不动：门覆盖判据、F287 空洞排序、F343 触发条件、选门/传送兜底/切图跟随。



### 二、F354（C）解锁/急停日志不再误导成「本来没锁」



病根：F351 的 `invalidate()` 写 `zone=None / src=invalidated`，而 `zone_lock.describe()` 走

`get(fresh_only=False)`，`get()` 在 `zone not in ZONES` 时返回 `None` → 打印 `无锁存文件`。

17:19:44 F10 急停明明写了 `zone=空 src=invalidated`，日志却读成

`已失效城邦锁存（zone_lock）：无锁存文件`，看起来像「解锁没生效／本来就没锁」。



改动：

1. `zone_lock.py::describe()` 改 `_load()` 直读文件：`invalid_why` 或 `src==invalidated` →

  `锁存=空（已主动解锁：why @ ts）`；真没文件才 `无锁存文件`；有合法 zone 时保留原 rank/gate 摘要。

2. `fly_sweep.py` 急停：`锁已失效，主动解锁（zone_lock·panic_exit）：...`

3. `助手界面.pyw` UI 停止：`锁已失效，主动解锁（zone_lock·ui_stop）：...`

4. 不动：F10 零延迟、`os._exit(3)` 位置、`invalidate/invalidate_soft` 写入规则、TTL/rank、四个触发点。



### 三、B（点不到传送按钮「别死等两分钟」）—— 本轮只测算，未改代码



样本：近 45 天 `fly_sweep_*.log` / `fls_*.log` 共 17644 份，其中 107 份含「传送兜底」，

解析出 282 次「尝试某门」事件（260 成功 / 22 失败）。



实测耗时（秒）：



| 口径 | 中位 | 均值 | >=30s | >=45s | >=60s | >=90s | 最大 |

|---|---|---|---|---|---|---|---|

| 失败（没传成，按钮都没点到） n=22 | 45 | 47 | 59% | 55% | 45% | 18% | 116 |

| 成功（点到按钮/落地） n=260 | 49 | 51 | 95% | 60% | 25% | 3% | 149 |



**结论一：45 秒不是太长，而是太短。** 成功样本 60% 耗时 >=45s、25% >=60s，

若拿 45s 当「整门墙钟上限」，会把约六成本来能传成的情况提前掐断。



**结论二：真凶不是「等按钮」，是「两轮做同一件没用的事」。** 116s 那次

（`temp/fls_f307_20261216_171245.log`，17:36:38 → 17:38:34）单轮 56~60s，构成：

开图+配准 8~16s、回工作档 zoom 3~4s、`bring_in_view` 拖视野 19~20s、点击 + `_wait_btn` 约 4s、

二次更正 8~11s、退层 1~2s。`_wait_btn` 只有 `BTN_POLL 8 x BTN_GAP 0.45 = 3.6s`，**压根不是瓶颈**；

两轮失败原因完全相同（`far:node_mufeng 偏差 242px` → 二次更正不成立 → 未锚到图标不点空地），

第 2 轮零新增信息。



**结论三：成功样本里靠第 2 轮救回来的只有 3/260（1.2%）** → 砍第 2 轮几乎不损失成功率。



候选方案（待老板裁决，本轮一律没动）：

- 方案 A：`tries=2` → `1`。最坏耗时减半（116s → 约 58s），预期成功率损失约 1.2%。最干净。

- 方案 B：保留 2 轮，但第 2 轮结论与第 1 轮一致（同因重复）就直接换门。零成功率损失，实现稍复杂。

- 方案 C：固定 45s 墙钟上限。**不建议**，杀 60% 成功样本。

- 方案 D：「不等按钮、重新点传送」。**无收益**：`_wait_btn` 只占 4s，且现场是锚点偏 242px

  根本没点中图标（点的是空地），重贴同坐标只会再点一次空地；要救只能重新配准/换锚点，属另一条线。

- 方案 E：`_wait_btn` 8 次 → 4 次。省 1.8s/次，收益 <3%，不值得单独改。



## 2026-12-20 17:40 F352：分区传送「计划门 vs 实际落地门」名实不符根治（日志/停滞账本按真实落点记账）



老板原话：「明明落地在幽湾白陵 (3858,1038)，17:19:10 和 17:19:14 的日志却全记成森彩灵蝶」。

定级：**只改记账与日志口径，不动选门、不动传送时机、不动传送兜底**。



### 一、病根（真机日志可复算）

- `fly_sweep_20261220_171124.log`：17:19:08 `落地 幽湾白陵·简易节点 (3858,1038 h=360) → 等重锁`，

  17:19:08 `账本已更新 → 幽湾白陵·简易节点（xysg）`，17:19:10 恢复定位 `(3858,1038)`。

- 但 17:19:10 却打 `🚩 到访登记：森彩灵蝶 第 1 次（到访时辖区 88.3%，上次 -1.0%）`，

  17:19:14 打 `🚩 分区传送完成：落地于 森彩灵蝶，高度/视角已重立，起始航向 0°`。

- 机制：`_tp_zone_block()` 里打印与记账统一用 `target[0]`（**计划门**）。而

  `_tp_relocate_scan()` 内部允许「这道门没点到就换下一个门」，本次实际点到的是幽湾白陵·简易节点。

  计划门与落地门是不同的两道门，日志就把两件事混成一件。

- 副作用不止日志：F283 停滞账本 `_HOOD_STALL` 的 key（`组名|门名`）与到访瞬间覆盖率都挂在

  **计划门**上 → 真正去的门不被记账，反而让没去的门累计「第 N 次到访覆盖率没涨」，

  到 `STALL_VISIT_MAX` 后被永久跳过。等于**好门被拉黑、坏门漏网**。



### 二、改动（单文件 `fly_sweep.py`，函数 `_tp_zone_block`）

1. 传送前 `_land_t0 = time.time()`，作为「这次传送写的 `_TP_LAND` 才算数」的时间下界。

2. 传送返回后解析真实落地门：`_land_name = _TP_LAND["gate"]`，且要求 `_TP_LAND["t"] >= _land_t0`

   （否则视为上一轮残留，丢弃）；取不到才回退 `target[0]`。

3. 名不一致时多打一行：`🚩 实际落地门 = X（计划 Y）→ 到访/停滞账本按实际落地记账（F352）`。

4. 到访登记：key 改 `_land_name`、覆盖率改 `_now[_land_name]`、打印改 `_land_name`；

   若真实落点辖区不在本轮 covs/BOSS 表，**不登记**并打 `⚠ 实际落地门 X 不在本轮辖区表 → 本次不登记到访`，

   避免按 0% 差值把该门记成停滞。

5. `分区传送完成：落地于 ...` 改为 `_land_name`，并追加一行「计划门与实际落地门不一致（兜底换门）」告警。



### 三、明确不改（老板本轮纠偏）

- **传送兜底不改**：老板口径「传送兜底成功后才是最真实的定位」，定位功能本身就包含

  「传送后更新定位并锁定，等下次定位」；F150（起点取不到坐标接传送兜底）、F155（点到按钮即成功）、

  F160（定位丢失主动恢复）、F338（落地坐标作废旧段）全部保留原样。

- **切大地图 UI 跟着切不改**：这是老板先前要求的行为，不是 BUG。



### 四、自检

py_compile OK / check_funcs 全 OK / selfcheck / feat_audit 见当轮汇报。



## 2026-12-19 19:06 F345：拒启记账（父 PID + 当天主日志）—— 先查「谁在偷偷拉起 fly_sweep」



老板原话：「1.索引，：先做 ④（记父 PID + 拒启写进当天主日志）」。

定级：**只记账，不改任何输入放行判据**，零行为风险；目的是把「537 个单行日志到底谁拉起来的」变成可查证的事实，而不是继续猜。



### 一、病根（当天日志统计，证据可复算）

- `J:\GAL\蓝色星原助手\fly_sweep\fly_sweep_20261219_*.log` 共 **598** 个，其中 **537** 个只有一行：

  `[HH:MM:SS] 已锁定窗口 AzurPromilia (hwnd=…, 客户区 1600x900 @屏幕(3,46))`。

- 机制：`log()` 是**惰性建文件**（第一次 log 才 open 新文件）。旧拒启分支只 `print(...)` 到控制台，

  横幅进不了任何文件；被拒的那个进程本身也不会留下任何痕迹。

- 结果：谁拉起的、几点拉起的、一分钟拉了几个（04:59:06→05:00:21 每 2~3 秒一个；17:07:50→17:08:02 同样节律）——**全无痕迹**。

- 已核实排除项：根目录与 `fly_sweep\` 下 16 个 bat **无 `goto`/`:loop`/`for /l` 循环**；全工程非备份源码里**没有**任何 while+Popen 反复拉起 `fly_sweep.py` 的脚本（`助手界面.pyw` 一次只持有一个 `self.proc`）。



### 二、改动（单文件 fly_sweep.py）

1. `DAILY_LOG_PREFIX = "fly_sweep_主日志_"`、`_daily_main_log_path()`：一天**一个**主日志 `fly_sweep_主日志_YYYYMMDD.log`。

2. `daily_log(msg)`：追加 `[HH:MM:SS][pid=本进程] msg`；写失败静默吞掉，不影响主流程。

3. 取证三件套：`_proc_ppid(pid)`（`CreateToolhelp32Snapshot` + `Process32FirstW/NextW`）、

   `_proc_image(pid)`（`OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION)` + `QueryFullProcessImageNameW`）、

   `_parent_chain(depth=3)` → 形如 `python.exe(125052) ← powershell.exe(115676) ← MarvisAgent.exe(74636)`。

4. `single_instance_guard()`：

   - `ERROR_ALREADY_EXISTS(183)`：控制台横幅加了「本进程 PID / 拉起者链」，并落一行

     `拒启 | 持锁=<pid> | 本进程=<pid> | 拉起者=<父链> | 命令行=<argv>`。

   - 持锁成功：落一行 `持锁 | 本进程=<pid> | 拉起者=<父链> | 命令行=<argv>`，作为这一轮的起点。



### 三、验证（离线，未上真机）

- `py_compile fly_sweep.py` → rc=0。

- `temp/f345_verify.py`：本进程持锁 → 子进程 `single_instance_guard()` = **False**，横幅打印父链，主日志两行内容完整、可用；

- 容错：`_proc_ppid(999999)=0`、`_proc_image(999999)="?"`、`_proc_image(0)="?"`、`_proc_image("x")="?"`，均不抛异常。

- 验证写入的两行测试记录已删除（该主日志当时只有这两行），真实跑图会重新生成。



### 四、没做 / 下一步

- 没有真机跑图验收；验收看：`fly_sweep_主日志_YYYYMMDD.log` 里 `持锁` 与 `拒启` 成对出现，`拉起者=` 能指名到 bat/看门狗/UI。

- ②禁 UI tp/gap、①b 输入所有权锁、传送兜底短租约独占 —— **本轮只解释方案，未动代码**。



备份：`backup\F345_20261219_190357_父PID记账_日主日志\fly_sweep.py`



## 2026-12-19 18:34 F344：鼠标左上角急停改 0.4s 持续确认 + 全部绝对坐标/拖拽落点钳边（客户区 8px / 屏幕 8px）



老板原话：「①a 0.4s 确认 + 拖拽钳边防护——真凶是拖拽把光标钳到 (0,0)，只加确认仍是治标；drag_content 里加『落点钳制在客户区内并留 8px 边距』才是根治，两行代码，零风险。这个先做了。」



### 一、根因（06:31 那次的机械解释）

1. **判据太急**：`panic()` 左上角判据 `p.x<=2 and p.y<=2`，`start_panic_watch()` 守护线程 50ms 一轮，命中即 `release_all()` + `os._exit(3)`。整套流程里没有任何「持续」概念 —— 光标被程序自己顶到 (0,0) 的那一瞬间就等价于「老板拍了急停」。

2. **注入侧不钳边**：`mouse_drag` / `cursor_to` / `mouse_click` 都是先拿到屏幕坐标，再经 `_abs_xy()` 归一化成 0..65535 送 SendInput。客户区原点在本机是 `(-7, 31)`（窗口左边出屏 7px），`shot_to_screen(space="client")` 只做加法不钳制，于是靠近客户区左边的点会算出**负屏幕坐标**，归一化后是负值，系统按无符号回绕/截断处理，光标落到屏幕左上角一带。

3. 06:31 时间线（`界面日志_20261219_050322.txt`）：`06:31:01 传送兜底：尝试 → 炎鬃霸主`（先锁定窗口 + 传送链路动光标）→ `06:31:06 [zoom] s=1.48280 → 下滚 3 格`（`zoom_work.to_work` → `tp_ring6.cursor_center()` → `F.cursor_to()` 把光标压到地图中心，走的就是不钳边的绝对坐标）→ `06:31:09 [zoom] 已在工作档` → `06:31:13 ■ 急停命中（鼠标左上角，守护线程）→ 已松全部按键，进程退出`。同一文件内所有「已锁定窗口」hwnd 均为 `8198602`，**不是第二进程**。



### 二、改动（两文件，不动任何业务判据）

- `fly_sweep.py`

  - 常量：`MOUSE_SAFE_MARGIN = 8`、`CLIENT_SAFE_MARGIN = 8`。

  - 新增 `_clamp_abs_pt(x, y, margin=None)`：屏幕侧钳制，落点距屏幕四边 >= 8px；读不到屏幕尺寸时原样返回（不阻断）。

  - 新增 `_clamp_client_pt(x, y, margin=None)`：客户区侧钳制，落点距客户区四边 >= 8px；未锁窗口时原样返回（降级不报错）。

  - `mouse_drag()` 起终点、`cursor_to()` 落点、`mouse_click()` 目标点与 `keep=False` 的还原点、`mouse_drag_client()` 的客户区起终点，全部先过钳制再归一化。

  - `panic()`：左上角分支改**持续确认** —— `_PANIC_CORNER_HOLD = 0.4`、`_CORNER_SINCE` 记进入时刻，离开立即归零，命中返回 `"鼠标左上角(持续0.42s)"`（日志里能看出是真急停还是被钳住的瞬间）；**F10 分支一字未改，仍然零延迟**。

- `mapctl.py`

  - 常量：`DRAG_MARGIN = 8`、`DRAG_MAX_SEG = 3`。

  - 新增 `_clamp_span(ses, anchor, wx, wy)`：把「从锚点出发的相对拖拽量」钳成「落点仍在客户区内且留 8px」，返回是否被钳。

  - `drag_content()` 改为分段拖：单段被钳且总位移没走完，回锚点再拖（最多 3 段），结束时若仍有余量，打 `[drag] F344 落点钳边：需求(..) 实拖(..) 余量(..) 放弃（分段 N）`。



### 三、验证（离线，未上真机）

- `py_compile fly_sweep.py mapctl.py` → rc=0。

- `temp/f344_verify.py`（真机屏幕 1920x1200，u32 stub 替换光标，不动真实鼠标）：

  - `_clamp_abs_pt(0,0)=(8,8)`、`(-50,-1)=(8,8)`、`(99999,99999)=(1911,1191)`、`(800,470)` 原样、`(3,600)=(8,600)`；钳后 `_abs_xy` 恒非负。

  - `_clamp_client_pt` 假客户区 `(-7,31,1600,900)`：`(-20,2000)=(8,892)`、`(1599,899)=(1592,892)`、`(800,470)` 原样；未锁窗口时原样返回。

  - `panic()` 左上角序列：0.15s→None、0.30s→None、0.50s→「鼠标左上角(持续0.50s)」；离开左上角立即复位 `_CORNER_SINCE=0.0`；`(2,5)` 连续 4 次均不判停。

- `temp/f344_verify2.py`：`_clamp_span` 需求 `+900` → 只剩 `+832` 且 `clamped=True`；`+700`、`-200` 不钳。全部 PASS。



### 四、为什么钳两层

`mapctl.drag_content()` 当前**没有主流程调用方**（全项目只有 `_build_zero.py` / `_build_zero_20261205_031815_542.py` 两个实验脚本引用）。真实拖拽链是 `tp_ring_live.pan_to()` → `F.mouse_drag_client()` → `F.mouse_drag()`。所以钳边同时做在两层：`mapctl` 保证「唯一入口」口径一致（将来接入即安全），`fly_sweep` 的绝对坐标注入层保证当下所有走 `mouse_drag`/`cursor_to`/`mouse_click` 的路径（含 `zoom_work` 的滚轮前压光标）都受保护。



### 五、未做 / 下一步

- 没有真机验收。要看的效果：挂一轮一键扫荡，期间不再出现「拖动过程中被判左上角急停」。

- 后面的选项（①b 输入所有权锁、②扫图期间禁 UI tp/gap、③断点续扫 P0-a）本轮只做风险说明，未动代码。



备份：`_backup_F344_20261219_急停04s确认_拖拽钳边\fly_sweep.py`、`mapctl.py`



## 2026-12-19 16:52 F343：辖区覆盖率分母改「红线内」，治「人物反复空飞已扫完区域」



老板原话：「壬阳关只有 40.0%？实际扣边境外是 77.4%，项目不是做过扣除边境计算吗，扫图逻辑为什么不调用？」「先把这部分改掉，把人物老是空飞，飞向已经扫荡完成的区域问题解决掉。」



### 一、根因（两套口径打架）

- `_hood_covs()`（F259 建、F293 改过分子）的分母一直是「辖区整圆 − 中心禁飞圈」，**红线外那圈飞不到的格全部算进分母**。

- 项目其实早有正确口径：F281 `embed_map.bound_cells()` 用官方红线距离场做「红线内」分母、F227 `gap_sweep.unswept_cells()` 也用同一距离场剔界外。但全文索引确认：`fly_sweep.py` 里**没有任何** `bound_cells` / `bound_keep_mask` / `fraction_detail` 调用，主扫图选门链一直是另一套数。

- 结果：界面写着「红线内 77.4%」，选门用的是「整圆 40%」，贴红线的辖区永远被判最空。



### 二、真机证据（旧口径落盘的覆盖账）

| 区域 | 辖区 | 旧口径 |

| --- | --- | --- |

| fls | 贡多洛镇·简易节点 | 52.73% |

| fls | 瀑布湖·简易节点 | 53.84% |

| fls | 幻域兽·阿玛尔蒂亚（BOSS） | **0.0%** |

| fls | 雷冠牦（BOSS） | 6.50% |

| xysg | 风障山坞·简易节点 | **4.68%** |

| xysg | 缘岩山地·星脉节点 | 5.47% |



近 0% 必然是 `_hood_covs()` 升序第一名 → 每次段数用尽都传过去 → 落地发现能飞的地方早扫完 → 空飞。



### 三、改法

- **`_hood_covs()`**：分母叠 `embed_map.bound_cells(grp, side, cell=16, min_m=0)` 红线内掩膜，红线外 / 越界格 `continue` 不进分母；拿不到距离场原样退回 F259 整圆口径（不降级、不报错）。新增 `_HOOD_BOUND` / `FLY_HOOD_BOUND` 开关与 `_HOOD_BOUND_CACHE`。

- **无可飞面积**：红线内可飞格 < `max(4, 3%)` → 判「无可飞面积」，cov 记 1.0（视作已覆盖，自然退出 `_miss_names`），同时登记 `_HOOD_NOPLANE`。

- **`block_teleport()`**：普通门候选与 `_boss_cands()` 并入的 BOSS 候选都经 `_np_ok()` 过滤 `_HOOD_NOPLANE` —— 否则「独立评估、不受 `_miss_names` 限制」的 BOSS 点会绕过剔除继续引人空飞。

- **兜底（防止把空飞换成不飞）**：门覆盖已满但黄层仍有空洞时，候选池放开到全部可用辖区、按「离未扫空洞最近」挑。



### 四、离线 A/B（同一今日黄层、同代码仅切开关）

| 指标 | F259 整圆口径 | F343 红线口径 |

| --- | --- | --- |

| fls 门覆盖 | 10/12 | **11/12**（贡多洛镇 58.0% 仍差 2pt） |

| fls 阿玛尔蒂亚 | 33.86% | **40.62%** |

| fls 雷冠牦 | 49.09% | **59.21%** |

| xysg 门覆盖 | 12/12 | 12/12（不变） |

| xysg 怯影之翼 | 86.03% | **93.59%** |



- `min_m` 保持 **0**（与 F281 界面口径一致）。实测 `min_m=45` 会让 fls 门覆盖过早判满 12/12、且雷冠牦反降到 51.7%（贴界 45m 内的格多为已扫，剔分母比剔分子快），故不采用。

- 探针：`temp/f343_verify.py`（门）、`temp/f343_boss.py`（BOSS）、`temp/f343_minm.py`（min_m 对比），均为只读、不启动飞行、不碰 adb。



### 五、收尾修正（16:58，同一 F343）：无可飞面积封禁必须可解封



- **缺陷**：`_HOOD_NOPLANE` 只 `add` 从不删。某个辖区一旦被判「无可飞面积」，本轮进程内就**永久**退出候选池 —— 黄层后来补上、红线内格数恢复正常也不会解封。这属于「修一个空飞、埋一个永不飞」，比原问题更隐蔽。

- **改法**：`_hood_covs()` 内新增 `_np_now` 收集本轮判定，循环结束后按 `区域|` 前缀整体刷新 `_HOOD_NOPLANE`：不在本轮结果里的旧条目连同 `_HOOD_NOPLANE_LOGGED` 一并移除，并打日志「♻ F343 无可飞面积封禁解除」。降级路径（`_keep is None`，即拿不到红线距离场）**不动**封禁表 —— 不拿「本轮没判过」当「已解封」。

- **验证**：`temp/f343_noplane.py`（只读）。塞入 `fls|假门_应被解除` 与 `xysg|假门_不该被动`，跑一次 fls 辖区覆盖率：本区域假封禁被解除、跨区域条目原样保留、`_LOGGED` 同步清理；连续两次调用覆盖率完全一致（幂等、不反复增删）。结论 PASS。

- 备份锚点：`_backup_F343b_20261219_无可飞面积刷新\fly_sweep.py.bak`。



### 六、开关、回退与冲突

- 回退：`FLY_HOOD_BOUND=0` 运行时退回整圆口径（无需改码）；或还原 `_backup_F343_20261219_红线分母\fly_sweep.py.bak`。

- **不动** `embed_map.py`（F281 `fraction()` / `fraction_detail()` 一字节未改）、**不动** `marks/explore_live.json`、**不动** F336 黄层实时化与 F342 界外剔除、**不动** `marks/` 下既有覆盖账（新口径只影响读取时算出的数）。

- 门覆盖 N/12 的 **JSON 结构不变**（`total`/`covered`/`missing`），只是数值回升；UI 状态栏读取方式无需改。

- **未上真机**。验收看两点：日志出现「F343 覆盖率分母改「红线内」：<区域> 只统计 N/M 格」，以及门覆盖数从旧值回升。



## 2026-12-19 15:40 F341+F342：分区白名单（fls 只认 fls / xysg 只认 xysg）+ 边境外的地图从定位判定中取消



老板原话：「还是老问题，UI地图定位的时候，经常把fls的点定位到xysg，我希望加个分区的机制，在FLS的时候，识别里放弃xysg，在xysg的时候，识别里放弃fls。这样才不会乱。」「你看现在的地图，红线外还有许多黄色图层。好像是定位的时候定位到外面的不可飞区域了？是的话，把边境外的地图也从定位识别里划去？」「索引，备份，自检下，修改后代码会不会冲突。把之前要求你的fls只能fls，和边境外的地图从定位判定中取消一起做了。」



### 一、F341 分区白名单（4 条跨图后门全部收口）

- **根因**：fls/xysg 坐标系完全重叠，跨图路径有 4 条：① `_read_mapcore()` 限定任务区失败后**无条件全区兜底**；② `mapcore_locate.read_frame()` 的 F300 锚龄解锁（25s）把 `tr.region` 置 None 强制全图搜；③ `Tracker.search_region` 退回 `last_fix.region`；④ SIFT 兜底输出 `region=None`（`live_pos.json` 实测 `region:null, map_name:"弗利斯城邦"`）。更关键：`zone_lock.set()` 没有证据等级，日志实证 13:36:54 `to_zone` 硬证据 fls 被 13:41:15 `ensure_map` 软证据覆盖成 xysg。

- **`zone_lock.py`**：新增 `RANK`/`rank_of()`/`rank_enabled()`；`set()` 改为弱证据不得跨区覆盖强证据（同区只续期、跨区记 `refused`）；新增 `hard_zone()`/`scope()`/`last_refused()`；`describe()` 显示 rank 与挡回记录；CLI 自检打印证据等级与匹配范围。

- **`locate_source.py`**：新增 `_zone_scope()`、`zone_scope_enabled()`、`bound_zone()`、`out_of_bound()`、`edge_drop_m()`、`edge_max_streak()`、`edge_hit()`、`edge_relax()`；`_read_mapcore()` 硬锁禁全区兜底、异区结果丢弃；`read_local()` 开头**真正**计算 scope（补漏：此前 SIFT 段拿到的永远是默认值）；SIFT 硬锁只认明确同区；`write_live()/read_live()` 区代号只承认 fls/xysg，硬锁时盘上异区坐标 reject。

- **`mapcore_locate.py`**：入口 `region=None` 且有硬锁 → 收窄锁区；F300 硬锁在案禁解锁（写 `unlock_blocked`）；`scope` 一律收到锁区；出口校验 `fix.region`。

- **`mapsafe.py`**：`ZONE_CANDIDATES` 去 xll。



### 二、F342 界外定位剔除

- **实测**：`explore_live.json` 复算（官方 `game_boundary.json` + `map_bound` 距离场双路一致）：fls 界外黄格 36684/99553（36.85%），xysg 32560/122541（26.57%）；今日日志 236 个定位点中 fls 21/154 界外（最远 −268m）。

- **判据**：`out_of_bound()` 用 `dist_at()`，`< -40m` 才丢，贴边/判不出放行；`bound_zone()` 只认 fls/xysg（`field_for('xll')` 回退 fls 场，实测 maxdiff=0.0）。

- **出口**：mapcore 与 SIFT 两条定位出口都判；丢点语义为「这一帧没坐标」，**不得**伪装成 F340 大地图暂停。

- **安全阀**：`EDGE_DROP_MAX_STREAK=6`，连续界外超限放行一次并留痕，防止「死丢」把 `LOSE_TRIGGER=8` 触发成禁止区域内的地形脱困。

- **显示**：`embed_map.bound_keep_mask()` 用于涂黄与出图；**不动** `explore_live.json`、不改 `fraction()` 分子分母。



### 三、开关与回退

- `FLY_ZONE_SCOPE=0` / `FLY_ZONE_RANK=0` / `FLY_EDGE_DROP=0` / `FLY_EDGE_MAX_STREAK=0` 运行时一键回退。

- **备份**：`_backup_F341F342_20261219_分区白名单_界外剔除\`（`zone_lock.py`/`locate_source.py`/`mapcore_locate.py`/`embed_map.py`/`mapsafe.py` 原样 + 四账原样）。



### 四、冲突审查（本轮重点，老板点名要查）

- **F340 大地图硬门不被破坏**：界外丢点走 `_EDGE_HIT`，`bigmap_reason()` 仍只看 `_BIGMAP_HIT`；两者语义分离，不会把「该重试的界外丢点」误判成「该静默跳过的大地图暂停」。

- **F328 区域不符熔断**：本轮不改 `_ZONE_MISMATCH` 生命周期；`mapsafe.probe_zone` 少一个候选只会更少误判，`to_zone` 撤熔断路径未动。

- **F281 覆盖率分母**：`bound_cells()`/`fraction()` 一个字节未改；F342 只在显示与涂黄口加掩码。

- **F329 位置区来源**：`助手界面._player_region()` 未改；`read_live()` 把 xll 的区标记抹成 None 后，界面按「判不出」处理，不会跳到村庄图。

- **F300 锚龄解锁**：硬锁在案时禁用，无锁时行为不变。

- **bug 修复（自查发现）**：`read_local()` 之前只在开头给 `_task/_tsrc/_strict` 默认值、从未真正调用 `_zone_scope()`，导致 SIFT 白名单整段空转 —— 已改为在 `frame_bgr = None` 后计算一次。



### 五、验证（离线，非真机）

- `py_compile` 5 文件全过；`selfcheck_f341f342.py` PASS 27 / FAIL 0；新增 `selfcheck_f341f342_b.py` PASS 21 / FAIL 0。

- `zone_lock.json` / `live_pos.json` 现场自检后原样恢复（`zone=fls src=ensure_map ts=2026-12-19 14:48:07`）。

- **未做真机验收**：需重启 `助手界面.pyw` 后实跑，重点看①fls 扫图中界面是否还会跳到 xysg；②红线上界外黄块是否不再新增；③状态栏「界外点已剔除 / 安全阀放行」是否如实出现。



## 2026-12-19 14:25 F340：大地图开着 → 定位硬门暂停（不按 M/不 Esc/不扰动/不脱困/不传送）+ 76% 达标切区后名册传送 4/4 全灭的真凶 = 过期「区域不符熔断」



- **老板口径（原话）**：「大地图开着 → 定位暂停，脚本不按 M、不 Esc、不扰动、不脱困、不传送，只空转等」；「达到设置好的 76%，触发传送机制，但是一直失败，以前是成功的」。

- **病灶一（拖拽污染定位）**：`locate_source.read_local()` 抓帧后直接 `_read_mapcore()`，全库没有任何「大地图开着」判断。大地图开着时 `mapcore_locate._circle()` 在 `detect_minimap` 失败后兜底裁 `(64,45,160,160)` 把大地图左上角当小地图，`aa_probe()` 还把**整帧**丢给 `nav_locate` SIFT 兜底 → 拖拽被当成移动 → 假坐标 `write_live` → UI 指针跟着跑、`sparkle_watch` 闪光错标。

- **`nav_map.py` 那行注释是错的**：2026-12-05 写的「大地图锁定在玩家身上，拖拽画面无法平移视图」，依据只有「前进 2 秒 → 重新开图中心位移 41 地图像素」，那只证明「人动时中心跟着动」，**从没测过拖拽**。老板 2026-12-19 实测拖拽能平移视图、人物不动，且拖拽后黄色指针下多一圈黑色圆底。本轮已把这段注释改写成实测事实。

- **病灶二（76% 传送失败，`界面日志_20261219_124852.txt` 为证）**：13:36:12 F254 判 xysg 76.0% ≥ 76% 达标 → 13:36:29 底图反查判成 xysg，`mapsafe._ZONE_MISMATCH` 写入 `(fls, xysg)` → 13:36:54 `homegate.to_zone()` **已确认进 fls 区域图（inl=543，锁存 src=to_zone）** → 但熔断是**进程级全局**，切区成功后**没有任何人清** → 13:37:01 起 4 个名册点每个都被 F328 快速熔断挡回（「区域不符熔断：目标 fls，画面实为 xysg → 不再按 M，交上层切区」），连按 M 的机会都没有，4/4 全灭，退回模板扫描白等 4 分钟，13:41 才落地 fls (4320,5730)。

- **改法（只动 5 个文件，`mapcore`/`nav_map` 内核算术/UI 一行未改）**：

  - `locate_source.py`：新增 `_bigmap_block(frame_bgr)`（复用已抓帧调 `aa_ui.bigmap_open(img=frame)`，0.6s 缓存，**只有 True 才拦**，判不出按原逻辑走）+ `bigmap_reason(max_age=6.0)` + `bigmap_blocked()`；硬门插在 `_read_mapcore()` **之前**（只拦 `_read_mapcore` 无效，它失败后还有 `nav_locate` 整帧 SIFT 兜底）；命中 `return None`，不写 `live_pos`、不更新 `_LOCAL_OK`，`force=True` 同样拦。

  - `fly_sweep.py`：新增 `_bigmap_pause()`；`_local_pos()` 在 `if not d:` 最前面判拒因直接返回 None（不打「本地视觉未出坐标」、**不退 2s/60s 旧坐标**）；失锁链 `if cur is None:` 在 `lose_n += 1` **之前**判拒因 → 只 `key_up(W)` + `sleep(0.5)` + `continue`（不计失锁、不每 4 次 `to_world` 收敛、不到 `LOSE_TRIGGER=8` 地形脱困/传送）；`_tp_stir()` 开头判拒因 `return None`。

  - `tp_teleport.py`：`_ensure_zone()` 判「已在目标区」时 + `to_zone` 成功后，各清一次 `mapsafe.clear_zone_mismatch()`。

  - `homegate.py`：`to_zone()` 进图双判据确认后清熔断（覆盖 fly_sweep 直调 homegate 的路径）。熔断本意是「人在别的区」的证据，进图确认后前提不成立，留着就是过期状态。

  - `nav_map.py`：过期注释更正（见上）。

- **验证（离线，非真机）**：`py_compile` 5 文件全过；`check_funcs.py` **OK 281 / MISS 0**；`selfcheck.py` 语法编译 348 文件全过、台账锚点与关联树 PASS；`feat_audit.py` 新增未入账依赖 0；`locate_source` 冒烟 import 通过。**本轮未做真机验收**，需重启 `助手界面.pyw` 实跑确认。

- **家园地图（老板问「有没有家园的地图」）**：实查 `mapcore\maps\cache` 只有 `fls/xysg/xll` 各 2 档共 12 个 png，**内置确实没有家园底图**；`homegate.py` 有 `home_map` 状态识别但无对应资源。回家园后 UI 仍显示上一次大地图、人物定位丢失属**预期**（无图可配准，定位按「不猜」返回 None）。按老板「不影响使用」口径本轮**不做补图**（补家园底图需实机抓图建模板，属新功能，另立编号）。

- **备份**：`_backup_F340_20261219_大地图暂停_76传送熔断\`（`locate_source.py` / `fly_sweep.py` / `nav_map.py` / `tp_teleport.py` / `homegate.py` 原样）。



## 2026-12-18 19:2x F339：实证小地图闪光标记真身 = 紫色蝴蝶结（F292 实标链 0 命中的根因定死，本轮只索引未改码）



- **老板口径**：先索引——`annotated.png` 上那个蝴蝶结方位标注**是对的**；中途发的那张「橙黄圆形光环」图是**很久以前的参考**，不作当前形状/颜色依据，也不构成「真实距离 10m」的反证。

- **病灶（不是链路坏，是判据描错目标）**：`_mm_flash()` 找的是「蓝色圆环 + 面积 60~1600」，小地图上实际那个标是**紫色蝴蝶结**。实测 H 134~144 / S 80~90 / V 200~250 / **面积仅 10~18px²（4x4~6x4）** → 饱和度下限 90 卡住、面积下限 60 差 3.3 倍、色相上界 140 也压住 → 所以 `sparkle_live.jsonl` 649 行里 `v=1` 恒为 0、`src=mm` 一条没有、`marks/mm_flash` 目录从未生成。

- **实证数据（只读 10 帧，未按键未写账）**：A 候选 ROI 偏移 `(43.8,78.5)`、距心 33.2px、方位 **267.4°~273.6°**（10 帧命中 7，f00/f04/f08 漏检，坐标几乎不动）、按 `MM_EGG_M_PER_PX=1.16` → **38.5m**。另三候选：B 白方块带金标（非目标）、C 黄三角（**玩家自身箭头**，须靠 d≥8px 排除）、D 彩色地形斑（靠面积上限排除）。

- **金色涟漪不能当坐标**：帧间差分确有金色脉冲（占比 3%~50% 跳动），但质心与蝴蝶结横向差 ≈14px（≈16m），只能作「附近有货」旁证，反算会把实标钉偏 16m。

- **待改口径（下一步，未实施）**：紫窗 H128~152 / S55~115 / V160~255；面积 6~80、宽高 ≤9；`8 ≤ d ≤ R*0.96`；**连续 2 帧同候选方位差 ≤8° 才落账**（`_mm_flash_merge()` 会改写 live 行真实坐标，误检比漏检贵）；`MM_EGG_M_PER_PX=1.16` 是地图比例系数、可通用。

- **本轮未做**：`fly_sweep.py` / `embed_map.py` / `sparkle_watch.py` **一个字节未改**，未跑自检、未真机验证；`sparkle_live.jsonl`、`sparkle_samples`、定位链、输入安全全程未动。备份：`_backup_20261218_F339_小地图蝴蝶结实证\CHANGELOG.md.pre_F339`、`DEV_NOTES.md.pre_F339`。详见 `DEV_NOTES.md` 的「F339」小节。



## 2026-12-18 15:45 F338：传送「点了按钮就算成功」落地 + 定位丢失真正制造画面变化



- **怎么发现的**：老板要求「索引，这一轮改两个点：1 是定位丢失就小浮动动一动把定位刷新出来；2 点到传送按钮就是传送成功（P0-b、P1）；3 之前定位丢失解决过很多次，直白说为什么都没成功」。先按索引读 `FEATURES.md` F56/F93/F94/F133/F140/F154/F155/F160/F167/F196/F255/F253/F328 与 `REQUIREMENTS.md` 定位丢锁兜底口径（F251）、任务起手视角基准口径（F253），再对着 12-18 真机日志逐条核。

- **根因一（传送语义自相矛盾）**：`_tp_relocate_scan()`（现 10713 起）注释早就写「2026-12-08 老板口径：点到传送按钮就是传送成功」，可等待定位的 20×2s 循环走完仍 `return False`。日志 13:59:02 已打出「落地 执言者祭坛·简易节点 (1506,242)」、同秒「账本已更新」，14:00:45 报「落地 40s 仍读不到定位（传送本身已成功，不换门重传）」然后照样返回 False → `pre_task_reorient()` 打「前置传送归位未完成」→ `mm_scan_run()` 里 `_pre_tp_ok=False` 不执行 `p0=None` → 14:00:57「起点沿用开扫前已确认的坐标 (3516,4630)」→ 按老家坐标铺 400 段，14:00:57「已记 3570 格…本次新增 0 格」、14:33:53 F290 报本段落在已扫区。

- **根因二（定位不刷新）**：日志「本地视觉未出坐标（小地图要在已采集过的区域｜内置模板匹配未出坐标（Tracker=搜索中 可视=True 可用=True 锚龄=61.9s→125.4s））」——小地图**没被遮**，`可视=True`；`fly_sweep.py:6103` 那句「小地图被遮」是写死文案，误导了历次排查。真因是模板匹配在静止画面/低特征区等不出新帧。而「传送落地等定位」这段（旧 10727~10732）只有 `time.sleep(2.0)` + `read_pos()`，一次扰动都没有；`lose_recover()` 只在主循环两处（9487、10948）调用。

- **为什么历史多次没成功（直白版）**：①F93/F94 放大暂盲窗口、抗失锁取位 —— 只是「别急着判死」，不制造画面变化；②F140/F154/F157 换定位源（AP → 本地视觉 → 内置模板匹配）—— 只是换了个「看的人」，画面不动谁也看不出来；③F133 小地图消失先认界面再退一层 —— 治的是「人在菜单/大地图里」；④F160 是唯一设计成「短脉冲＋视角扰动」的，但用 `p.pitch()`，F167 把 `pitch()` 在 `VIEW_LOCK=True` 时全部拦掉（`if VIEW_LOCK and not force: return`），于是扰动**从落地那天起就是空转**；⑤F255 的 `pitch(-120, force=True)` 只有「镜头朝地」救急才走，不是定位丢失通用刷新；⑥F160 的扰动还会「转过去再转回来」，读完立刻回到原画面，等于白扰动；⑦F160 的触发线 `LOSE_STIR_AT=12s` 太迟、前 2 次纯静等，且固定只推 W，顶墙时零位移；⑧F155 把 `TP_SENT` 语义写对了（`fresh()` 恒 False），但 `_tp_relocate_scan()` 仍是「读不到坐标就 False」，语义在下游被重新解释回旧口径。

- **改法（传送语义 P0-b/P1）**：①`_tp_relocate_scan()` 拿到 `goto()` 返回对象即记 `sent`，从 `r.pos` 取落地坐标写 `_TP_LAND`，40s 未重锁按 P0-b 打「传送本身已成功，不换门重传」并 `return True`；②新增 `TP_RETRY_COOL=90.0s`，冷却期内不再重复点传送按钮，改为就地扰动等定位最多 24s（`_wait_pos_stir`），仍无坐标才 False，避免「P0-b 判成功后上层立刻又触发一次传送」的连环传；③`mm_scan_run()` 起手记 `_tp_t0`，用 `_TP_LAND["t"] > _tp_t0` 判断「本次起手过程到底点没点过传送」（旧写法拿「最近 90s 内有没有传过」会误吃上一轮记录）；④传过就 `p0 = _TP_LAND["pos"]`，没有则 `p0=None` 先扰动取坐标 —— 传送前旧坐标一律作废。

- **改法（定位扰动）**：①`_lose_stir()` 改用 `mouse_move(±TP_STIR_YAW)` 水平净旋转（`mouse_move` 不受 `VIEW_LOCK` 拦截，只有 `pitch()` 被拦）＋ W/S/A/D 轮换短脉冲，HARD 只 `S` 后退；②**取消「转过去再转回来」**，改单向净旋转、奇偶轮交替方向，保证每次扰动结束时画面角度与上次不同（航向由后续 `align/turn_to` 拉回，已在 6351 `Pilot.align` 与 11066 起点打印处复核）；③`LOSE_STIR_AT` 12s→6s、`LOSE_QUIET_N` 2→1，早点动手；④新增 `_wait_pos_stir(max_s, tag, step)`：短睡＋每两轮一次扰动，读到坐标顺手回写 `_TP_LAND["pos"]`；⑤`_tp_relocate_scan` 40s 等待、24s 冷却等待、`mm_scan_run` 起点兜底、`run_sweep` 起点兜底四处统一改用 `_wait_pos_stir`。

- **改法（冲突预防）**：`_tp_relocate_scan` 返回 True 但无落地坐标时，**不做到访登记**（F283 `_HOOD_STALL`）—— 到访登记比的是「到访瞬间辖区覆盖率」，此刻辖区未知，照常登记会把覆盖率差值算成 0，让该门被误判「去了也白去（停滞）」而永久跳过；只更新 `_BLOCK_TP_T` 防连环传送。用 `_NoVisit` 内部哨兵跳过，不打印、不外抛。

- **存盘统一**：本轮改动量较大，发现 `fly_sweep.py` 里我插入的代码块是 LF、原有正文是 CRLF（孤立 LF 200 处）。已整文件统一回 CRLF，`孤立LF=0`，与原文件行尾风格一致。

- **验证**：①`py_compile` OK（venv 3.11）；②`check_funcs.py` OK 280 / MISS 0；③`selfcheck.py` PASS 5 / WARN 2 / FAIL 0（报告 `output\自检报告_20261218_154141.md`）；④沙盘 `temp\sandbox_F338.py`：从 `fly_sweep.py` 用 AST 抽出 `_tp_stir` / `_wait_pos_stir` 真函数、桩掉鼠标键盘与定位，实测「三次扰动方向 W/S/A＋鼠标 +240/-240/+240」「9s 内扰动 2 次而非空等」「第 3 次扰动后出坐标即返回并回写 `_TP_LAND`」「顶墙时 W/S 轮换」全部断言通过。

- **没动的**：`TP_STIR_YAW/TP_STIR_WALK/TP_STIR_DIRS` 之外没碰别的幅度常量；`VIEW_LOCK`、`PITCH_DOWN_PX`、`ground_rescue()`、`LOSE_UI_AT=30s`、`LOSE_ESC_AT=55s`、`LOSE_RESET_SEC=150s` 原样；F253 前置归位流程、F328 `_ensure_zone` 跨区护栏、F283/F286 停滞登记判据、F155 `TP_SENT` 结构都没改。

- **未做**：没真机复飞。要验收的是「传送后即使 40s 没重锁，起点也用落地坐标而不是旧坐标」和「定位丢失 6s 起就开始动」，必须跑一轮真机看日志里 `_TP_LAND` 落地坐标与起点是否一致。

- **回滚**：`_backup_F338_20261218_153226\{fly_sweep.py,FEATURES.md,CHANGELOG.md}` 整文件还原。



## 2026-12-18 13:52 F336：黄层判据实时化 —— 让「离未扫空洞最近优先」从空转变真运转



- **怎么发现的**：修完 F335 后老板要求「索引登记，读索引，然后这么改，彻底把离空洞最近优先的设置运转起来」。先按索引读 `FEATURES.md` F287（空洞优先分区传送）与 `DEV_NOTES.md` F290/F293/F294，确认机制本身是活的、开关全开（`BLOCK_TP_HOLE_FIRST=True`、`BLOCK_TP_HOLE_SEEDS_BOSS=True`、`PRE_TP_HOLE_FIRST=True`、`PRE_TP_MODE=unswept`），但真机日志里门覆盖四次一模一样，说明它拿的是死数据。

- **取证（12:05~12:31，四次完全冻结）**：`marks/gate_cover_fls.json` 在 12:05:42 / 12:13:17 / 12:25:24 / 12:31:38 四次写出的值**一字不差**——`5/12`、贡多洛镇 `7.85%`、护林员之家 `0.0%`、丰饶谷地 `34.21%`。同一时刻用当前文件复算却是 **98.62% / 99.22% / 76.27%**（`temp/diag_fls_cov.py`：护林员之家 r=352 画布，tot=1517，done=1496，最近黄格约 0 格）。12:28:12 日志已记录落地护林员之家并飞行——物理上不可能还是 0.0%。

- **根因（读方从不抬头）**：`embed_map.py::_live_grid(region)` 首版是「`_LIVE_MEM['grids']` 有就直接 `return`」，进程内一次性缓存。一个 11:58 起跑的长命 fly_sweep 子进程，整轮都拿着启动那一刻的黄层做判据。临时副本探针 `temp/probe_live_cache.py` 实测：首读黄格 75543，把临时副本清空后第二次读**仍是 75543**，绕过缓存直读文件为空 —— 「文件变了也不重读」成立。文件本身一直是新的（真文件 mtime 12:42:18 / size 7369）。

- **写入方没有责任**：全项目只有 UI 进程写黄层（`助手界面.pyw` L1403 注释、L1439、L3283 → `embed_map.live_cells_mark()` → `live_mark_path()`），`LIVE_CELLS_SAVE_SEC=5.0` 每 5 秒落盘；`fly_sweep.py` 全文无任何 `live_cells_save` / `live_cells_mark` / `live_mark_path` 调用。**修的是读，不是写。**

- **改法（最小改动，沿用 F144 `reload_sparkles()` 的 mtime 增量重载口径）**：①`embed_map.py` 新增 `_LIVE_STAMP = {}` 与 `_live_file_stamp()`（`os.stat` 取 `(st_mtime_ns, st_size)`）；②`_live_grid(region, reload=False)` / `live_cells(region, reload=False)` 增 `reload` 形参，`reload=True` 且 stamp 变化才重建网格，未变化直接复用（不重复解码），跨 04:00 换日时 `_LIVE_STAMP.clear()`；③`fly_sweep.py` 两处只读调用点改传 `reload=True`：`_live_mask()` L8308（F293 辖区覆盖率分子）、`_hole_cells()` L8679（F287/F290 空洞表）。

- **为什么默认 `reload=False`（关键取舍）**：UI 是写入方，内存才是真值。若 UI 也按文件重载，会出现「刚涂完 A 已落盘、B 未落盘 → 重载把 B 冲掉」的窗口。所以开关只对只读方打开，`助手界面.pyw` 侧一个字节没动（静态检查确认 UI 全文无 `reload=True`，仍走 `live_mark_path`）。

- **改完实测（「运转起来」的量化证明）**：同一份黄层文件，新进程（实时）读到 fls 未扫大格 **54 个**，最近洞队首 执言者祭坛·简易节点 **132.7 画布 ≈ 34m**、融冬湖·星脉节点 **142.5 ≈ 36m**、融冬飞瀑·简易节点 **253.0 ≈ 65m**；而冻结快照时期是 **139 个**未扫大格、队首 幻域兽·阿玛尔蒂亚 **571.5 ≈ 146m**、雷冠牦 **710.3 ≈ 181m**。选门依据从「几十轮前的洞」变成「此刻的洞」。

- **没动的**：`BLOCK_TP_HOLE_TTL=30.0`、`_LIVE_MASK_TTL=3.0`、`GATE_COV_DONE=0.60`、`cov_goal`、`gate_coverage()` 分母仍 12、`_boss_cands()` 仍单列不入门覆盖、F287 已否决的「最远优先」不复活。底层源实时后这两个 TTL 才真正有意义（黄层 5s 落盘 → 最差 35s 滞后，远小于传送间隔）。

- **验证（离线）**：`py_compile` 双解释器 OK（venv 3.11 / toolkit 3.7）；新增 `check_f336.py` **PASS 27 / FAIL 0**（含写入方不回滚、只读方跟随文件、stamp 未变不重建、跨日清空、接线静态检查、链路开关复核）；回归 `check_f287.py` PASS 16、`check_f290.py` PASS 45、`check_funcs.py` OK 279 / MISS 0、`selfcheck.py` PASS 5 / WARN 2 / FAIL 0。

- **未做**：没有真机复飞。要看到「未扫大格数/最近洞排序随黄层推进而变化」，必须重启 `助手界面.pyw` 后跑一轮一键扫荡验收。

- **回滚**：`_backup_F336_20261218_134708\{embed_map.py,fly_sweep.py,FEATURES.md,DEV_NOTES.md,CHANGELOG.md,REQUIREMENTS.md}` 整文件还原；或运行时只删 `reload=True` 两处调用即退回旧行为（形参默认 `False`，删与不删都不影响 UI）。





## 2026-12-18 11:52 F335：修「点空处 + 缩放比例不对」——回升工作档被写死在交付之后，永不可达



- **怎么发现的**：老板报「之前传送都没出错，这次看到点空处，地图大小缩放比例也不对，肯定又是你把功能改坏了」。先按索引查历史口径（F85 21 档权威表 / F87 统一工作档 / F243 档号判据 / F303~F305 点空门禁），再比对 `fly_sweep_20261218_112927.log`：11:30:12 已报「已在工作档 s=1.15483（第 8 档）」，11:30:34 却打出 `目标屏(799,444) s=0.937 锚点(799,444) kind=none 偏差999.0px`。两处数字打架，说明交付给锚定的 st 不是 zoom 刚调好的那一帧。

- **取证**：`sift_fls_失锁兜底_0_z_zw1.json s=1.15483` 证明 zoom 确实到过工作档；而 `_w1_wide / _2 / _3 / _fix` 四份全 `s≈0.9366x`（inl 797~885，配准本身可信）——掉档发生在 `bring_in_view` 宽档路径。`失锁兜底_0_ready.jpg`、`_fix.jpg` 中心红十字处**没有图标**（视觉复核），工作档 `sift_fls_gap_0_a.jpg` 同位置有清晰图标且更大；`tp_map.scan` 在宽档帧上目标 40px 内零候选。

- **根因**：F304 把「拖近回升工作档」写在 `if d_c <= CENTRE_R(200): return st` **之后**。目标一旦被拖进 200px 就立刻交付宽档 st，回升永不执行。F304 自测的阿玛尔蒂亚偏差恒 298.9px，落在 200~420 区间才让回升跑通，属于漏测路径。宽档下图标同比缩到 0.81 倍，`tp_map.SCALES(0.85/1.0/1.15)` 与 `SCALES_WIDE` 都接不住 → 锚定全灭 → `kind=none` → 上层把纯投影点当锚点点下去。

- **改法**：①`tp_ring6.py` 把回升块整体上移到 `in_box` 交付前，条件并入 `in_box(...)`，回升后 `continue` 重扫；②`tp_goto.py` 主点击队列把 `kind=="none"` 并入 `far` 判定，不再进 `clicks`，改设 `need_pan` 走 v50 拖图重扫；③二次更正第 662 行同样拦 `none`（11:31:06 那次重点空地的直接来源）；④goto 日志追加 `[非工作档!]` 标记便于取证。

- **没动的**：`ANCHOR_PX/BLOB_MAX_OFF/BLOB_ICON_TOL`、F303 空地高亮门禁、F305 BOSS 盲点通道、F244 面板点名顺位、`zoom_work.WORK_RANK/WORK_S` 全部原样；宽档 `_to_wide` 降档保留（拖远目标仍要宽视野）。

- **验证**：`py_compile` toolkit 3.7 + venv 3.11 双版本 OK；代码结构已逐行复核。**真机未复飞**——本轮只完成改码与静态验证，需要重新起一键扫荡验收 `fls` 起手传送。

- **回滚**：`_backup_F335_20261218_114824\{tp_ring6.py,tp_goto.py}` 整文件还原。





## 2026-12-17 08:00 F315：修浮层自动恢复崩溃（Windows Tk 不认 `size_nwse` 光标）



- **怎么发现的**：老板让「打开 UI 自检有没有 BUG」，打开后查 `fly_sweep/temp/ui_mini.log` 抓到 `restore FAIL`，栈底是 `_tkinter.TclError: bad cursor spec "size_nwse"` —— F314 的 `_MAPF_CURSOR` 用了 X11 光标名，Windows 的 Tk8.6 只认 `size_nw_se` / `size_ne_sw`。后果不是「光标难看」，而是四角把手建不出来 → 整个 `_mapf_place_handles` 抛错 → `_mapf_restore` 整条失败，重启后浮层永远不自动恢复。

- **改法**：`_MAPF_CURSOR` 四角改 `size_nw_se`/`size_ne_sw`；`_mapf_place_handles()` 建把手加 try/except 兜底 `fleur`，光标名不被识别也不许拖垮浮层。

- **验证**：py_compile 3.7 toolkit + 3.11 venv 均 OK；重启后 `ui_mini.log` 记 `restore ok mapf geo=(1130, 5) wh=(270, 342)`，无 Traceback；`PrintWindow` 抓窗截图确认浮层可见并画出地图内容。日志 `mapped=0` 是读早了（place 后未 idle），截图反证可见。

- **未做**：游戏维护中（06:00–11:00），扫图/传送/闪光一律没实测；浮层档位切换与拖边角也只做了「把手能建出来」这一层，没手点验证。



## 2026-12-17 08:40 F314 补丁：尺寸档位口径改成「画布边长 + 装饰高」（消掉宽扁画布）



- **怎么发现的**：F314 落地后先做离线几何实测（`temp/f314_geo_smoke2.py`，窗口 `overrideredirect` 摆屏外、不抢前台、不留可见窗口），量到档位 420×420 的外框里画布只有 418×340（宽高比 1.23），700 档 → 698×620，860 档 → 858×780。也就是档位被当成**外框高**用，装饰高（标题栏 26 + 定位行 24 + 说明行 28 = 78）全从画布身上扣走了 —— 等于还是「宽扁画布装方图」，F313 的两侧留空一点没解决。

- **改法**：档位只当**画布目标边长**，外框高 = 边长 + `_mapf_chrome()`（实测装饰高，没挂载前用 `MAPF_CHROME_FALLBACK=78` 兜底）；`_mapf_default_wh()` 与 `_mapf_scale_to()` 统一走这条口径；`_mapf_bar` 存成实例属性供测量。420/560/700/860 → 外框 498/638/778/938，画布基本 1:1。

- **没动的东西**：手拖边/角仍是自由尺寸（不受档位比例约束）；主窗口继续 `resizable(False, False)` 锁死；浮层仍是 `place()`、不是 `Toplevel`、不建进程、不额外抓帧。

- **验证**：`py_compile` py3.7 toolkit + py3.11 venv 均 OK；`check_funcs.py` OK 265 / MISS 0；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0（两个 WARN 是历史遗留：漏记体检、重复实现，非本次引入）；离线几何实测四档画布随尺寸变化、装饰行固定、`place_forget` 后 `map_win` mapped=0 而 root 仍 mapped=1。

- **未做**：**没有重启界面、没有 GUI 冒烟、没有实机验收** —— 上面 OK 只代表语法/台账/离线几何，不代表现场真的能拖能缩。要生效必须重启助手界面。



## 2026-12-17 06:50 地图缺省改「等比 1:1 全图、不拉伸」+ 运行页文字不再被截（F313）



- **老板口径**：「大地图就不需要了，不需要 2 个地图」「大小地图默认最小就是 1:1 全图模式」「ui 助手界面加个上下的滑动条，现在下方的地图文字看不见。然后没用的功能文字去除掉，简洁点」。

- **病灶**：`embed_map.MapSource.render()` 原先靠边缘像素延展把 8192 方图硬塞进宽扁画布 → 看着像"像素被拉伸 / 位置偏移"；`map_lbl` / `map_loc` 是定高 44px 容器，长文本直接被裁，所以"下方地图文字看不见"。

- **改法**：`embed_map.py` 新增 `MapSource.fill_mode`（默认 `"stretch"` 保持旧行为）+ `_pad_canvas()`（等比居中、边缘留底色）；

  `助手界面.pyw` 的 `_build_map_panel()` 默认 `map_zoom=None`、`map_mode="contain"`、`map_follow=True`，`_map_draw()` 按模式设 `src.fill_mode = "pad"/"stretch"`。

- **未做完的部分（转 F314）**：宽扁画布装方图，两侧留空是"容器比例"问题，改填充方式治不了，只能改画布尺寸 —— 由 F314 浮层可调尺寸解决。

- **验证**：`py_compile` py3.7 toolkit / py3.11 venv 均 OK；`check_funcs.py` 当轮 OK / MISS 0。



## 2026-12-17 07:20 大地图浮层化 + 小地图退役 + 浮层可拖边角改尺寸 + 运行页滚动条（F314）



- **老板口径**：「1.索引，按你推荐的来」。推荐方案 = 不放开主窗口锁死，只让**大地图浮层自己**可改尺寸（拖边/角 + 档位 + 持久化），小地图整链路退役，运行页加整体上下滚动条，一次做完。

- **为什么这么改（索引结论）**：地图渲染只认 `map_canvas` 的 `winfo_width/height`，不依赖父容器 → 换容器层就能浮起来，业务函数（`_map_draw` / `_map_wheel` / `_loc_refresh` / `MapSource`）基本不动。

  反过来「主窗口放开 `resizable`」风险最高：运行页按钮和坐标是绝对布局，一放开就错位。

- **改动**：

  1. `_build_map_panel()`：右栏原本的 `LabelFrame + map_canvas` 换成"控制条"（浮层开关 / 刷新 / 星彩含历史 / －＋ / 铺满 / 全图 / 雷达 / 四档尺寸），地图本体改为 `tk.Frame(self.root)` + `place()` 的 `self.map_win` 浮层。

  2. 浮层自带标题栏（标题 + 覆盖率 + 关闭/全图/雷达/＋/－）、`map_loc`、`map_lbl`、`map_canvas`；拖标题栏移动、拖四边四角 6px 把改尺寸（`_mapf_resize_*`，左上角到下限钉住不漂，最小 260×240），画布内拖动仍是地图平移，两套手势分离。

  3. 配置 `mapf_on / mapf_xy / mapf_wh / mapf_scale`（首次兼容旧 `mini_xy`），拖完即存；恢复注册放在 `__init__` 的 `_load_cfg()` 之后（F312 的教训）。

  4. 运行页外层改 `tk.Canvas + ttk.Scrollbar`（`run_cv` / `_run_win`），`root` 绑 `<MouseWheel>` → `_run_wheel`（只在运行页且内容超高时滚动）；`_map_wheel()` 两个分支加 `return "break"`，地图缩放不再带动页面滚动。

  5. `_map_visible()` 判据从"选中运行页签"改为"浮层开着 + `ismapped` + 主窗口未最小化"；`_map_tick()` 里的 `_mini_tick()` 调用删除。

  6. 小地图退役：`MINI_SIZES`、`_mini_make/_mini_restore/_mini_toggle/_mini_toggle_follow/_mini_show/_mini_hide/_mini_clamp/_mini_drag_*/_mini_scale/_mini_wheel/_mini_tick/_mini_draw` 全部删除；台账 F311 / F312 状态改「被取代」，F313 补登记、F314 新登记。

- **红线未动**：浮层是主窗口内 `place` 的 `tk.Frame`，**不是 Toplevel、不建第二进程**；不抢键鼠、不注入输入；不额外抓帧（仍只订阅 `_map_ensure()` 的 MapSource 与 `_loc_pos`）；strict 链路（主循环/点击/传送/闪光判定）仍自己真抓。

- **验证（截至本行为止）**：`py_compile` py3.7 toolkit / py3.11 venv 均 OK；`check_funcs.py` OK 265 / MISS 0；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0。

- **未完成（必须补）**：**没有重启界面、没有 GUI 冒烟、没有实机验证** —— 当前跑着的界面仍是旧代码；游戏处于维护（06:00–11:00 UTC+8）也没法跑活体。`OK` 只代表语法与台账，**不代表界面上真的能用**。



## 2026-12-17 06:17 浮层自动恢复修好（F312）



- **老板口径**：「1.索引，授权你重启，实机验证」——重启后实机发现 `界面配置.json` 里 `mini_on=true`，但开界面没有浮层。

- **根因**：`助手界面.pyw` 的 `__init__` 顺序是 `_build()` → `_load_cfg()`；F311 把浮层恢复（`if bool(getattr(self, "_mini_on", False)): after(900, ...)`）

  写在 `_build()` 尾部，**读配置之前就判完**，`_mini_on` 还不存在（`getattr` 兜底 False），恢复从不触发。属实现位置错，不是渲染或拖拽逻辑问题。

- **改法**：恢复注册迁到 `__init__` 的 `_load_cfg()` 之后，抽成 `_mini_restore()`（`_mini_toggle(True)` + 落 `place_info`）；`_build()` 原位只留注释。

- **留证据**：新增 `MINI_LOG=fly_sweep/temp/ui_mini.log` 与 `_mini_log()`，`_load_cfg()`、`_mini_restore()` 成功/失败都落盘；

  `pythonw` 无控制台、`after` 回调里的异常会被 Tk 静默吞掉，不留日志现场只能靠猜。

- **实机验收**：重启后 `ui_mini.log` = `load_cfg ok mini_on=True` + `restore ok geo=(986,696) scale=1 follow=False zoom=1.00 xy=(986,696) wh=(400,270) mapped=1`；

  `PrintWindow` 截图见浮层标题「小地图」、「覆盖 12% · 全图」、缩/放/全/× 按钮、面板内为地图画面。

- **F310 实机证据（同轮）**：独立进程读总线拿到活帧 `seq 356→358→360`（约 2 秒 2 帧）、`age≈0.26s`、`read_pair` 返回 `cur/prev 900x1600x3` 且 `cur != prev`（可差分）；

  正确 hwnd `2892960` 命中、旧 hwnd `29501368` 与随机 hwnd 均 MISS、`max_age=0` MISS（超龄判废生效）。

- **未完成**：游戏当前处于服务器维护（12-17 06:00–11:00 UTC+8），只能停在标题画面，**扫图/定位/浮层跟随移动的真机活体验收要等维护结束后补**。

- **红线未动**：浮层仍是主窗口内 `place` 的 `tk.Frame`（无 `Toplevel`、无第二进程）；strict 链路仍真抓；不抢键鼠；`mini_*` 配置口径不变。

## 2026-12-17 05:30 抓帧三合一 + 可拖拽小地图浮层（F310 / F311）



- **老板口径**：「三合一，UI可拖拽的小地图」「先看索引，避免重复造轮子或者各种冲突」。

- **索引结论**：F301 只是跨进程**互斥**（三方轮流抓帧，不共享图）；F278 有**进程内**共享帧 `_LAST_FRAME/share_frame`，跨进程读不到。

  → 三合一的正确做法是「复用 F278 的共享帧语义，把它升级成跨进程总线」，不另开抓帧源。

  浮层侧已有 F142（雷达锁图/拖动/双击回雷达）与主图 `_map_draw` 的渲染管线，可以直接复用 `src.render()`，不重写地图引擎。

- **新增 `fly_sweep/frame_bus.py`**：命名共享内存 `Local\fly_sweep_frame_bus_v1`（不落盘，上限 1920x1080x3），双槽 cur/prev 供差分；

  帧头带 seq/ts/hwnd/尺寸/pid；读端校验超龄 + hwnd + seq 双检；`FLY_FRAME_BUS=0` 可关。

- **`wgrab.py` 接线**：`capture()` 成功后 `publish()`；`share_frame()` 先进程内后总线；新增 `share_pair()` 返回 `(cur, prev, seq)`；`stats()` 增 `frame_bus`。

- **助手界面 `_live_worker()`**：现场闪光采样先吃共享帧（`LIVE_SHARE_ON`，`LIVE_SHARE_MAX_AGE=2.5s`），命中即采样、**不再因扫图在跑空转让位 10s**；未命中才自抓并保留让位。

  探针新增 `_wgrab_digest()` 暴露 share_hit / bus_hit / publish / cross_proc / frame_bus。

- **新增 F311 小地图浮层**：主窗口内 `place` 的 `tk.Frame`（非 Toplevel、非第二进程）；「缩/放/跟·全/×」+ 拖动 + 滚轮 + 双击切跟全；

  取景基准统一 contain 全图 `min(w,h)/8192`（不走 cover clamp，避 F235）；挂在常驻 `_map_tick` 上 0.4s 节流；配置字段 `mini_*` 持久化、启动自动恢复。

- **红线未动**：strict 链路（主循环/点击/传送/闪光判定）仍自己真抓、不吃旧帧；`live_pos.json` 写入方不变；不新增第二个程序；不抢键鼠。

- **验证**：`frame_bus` 自检 20/20；跨进程联调 `f310_share_proc.py` PASS（另一进程读到同一帧，错误 hwnd 读不到）；

  `py_compile` 双环境 OK；静态自检 35/0；GUI 冒烟 16/0。

- **生效方式**：当前跑着的助手界面（pid 73616 / 122808，04:28 启动）是旧代码，需重启界面才有浮层。



## 2026-12-17 04:25 指针「值恒死」自愈（F309）—— 恢复 3 点前那种「每拍真算」



- **老板口径**：「指针回到 3 点前的代码，恢复他。」

- **先说清一件事**：从 12-16 22:00 到 12-17 04:00，代码没被改过（`助手界面.pyw` 最后改动 12-16 10:42，

  `wgrab.py` 12-16 10:44，`locate_source.py` 12-15 03:50；当天只动过 `embed_map.py::SOFT_ALPHA` 与两份文档）。

  **没有「3 点前的版本」可回滚**——3 点前指针在动，是因为画面一直在变；一旦画面静止，自喂循环就显形。

- **病灶（实测）**：`live_pos.json` 每 3.05s 写一次，`x/y/heading/score` 逐位不变（3234.0 / 2206.0 / 199.3796 / 0.792）。

  UI 自抓帧的 loose 通道把上次锁定值原样回吐 → 2s 内 `read_local_follow(prefer_live=True)` 以 0.00s 当「新鲜坐标」读回 → 自己吃自己。

  F280 只看抓帧画面签名，而三拍里两拍不抓帧，判不出停滞。

- **改法**：`LOC_STALL_N = 6` + `LOC_STALL_AUTO = False`（**默认只记录，不自动重置**）；`_loc_refresh` 按

  `(x,y,heading,score)` 逐位相同计数，满 6 拍写 `fly_sweep/temp/ui_locate.log`。

- **两轮验伪**：①3 拍 + `rotate_mode` → 人物静止被误判、换源致坐标 380px 级跳变；②6 拍只重置 → 仍在画面静止时引发

  (3578,3428)→(2416,5024) 大跳。**结论：定位内核在当前「画面静止」工况下的输出无法用「值不变」判死**，

  故 F309 退为诊断闸（只落证据），自愈开关留 `LOC_STALL_AUTO`，默认关闭。

- **真机恢复**：重启后 live_pos 由恒死 (3234,2206) 恢复为 (3416,4066)→(3440,3924)→(3472,3818)→(3498,3732)，8 拍 7 个唯一值。

- **验证**：`py_compile` OK；`check_funcs.py` OK 261 / MISS 0。

- **未动**：`read_local_follow` / `FRESH_LIVE_S` / `LIVE_POS_TTL` / F277 年龄闸 / F280 / F301 互斥 / `read_local` 内核。

- **回滚**：`_backup_F309_20261217_042347\助手界面.pyw`。



## 2026-12-17 04:10 闪光虚标不透明度 42%→74%（F308）—— 半透明不再「太透」



- **老板口径**：「1.索引，半透明太透了，透明度降低。」

- **索引取证**：`embed_map.py::draw_clusters` 的 v=0 虚标分支写死 `int(_p * 0.42)`；

  `sparkle_canvas_points()` 里 `_lv_v[(x,y)] = int(r.get("v", 0) or 0)` —— 缺 v 字段按 0 记。

  实测当日 fls 85 条 live 记录**全部没有 v 字段** → 每一簇都走虚标，42% alpha 落在地形上就是淡影。

- **改法**：新增 `SOFT_ALPHA = 0.74`（模块常量，放 `FLASH_GLOW` 下一行），虚标分支改读它；只动不透明度。

- **验证**：`py_compile` OK；`check_funcs.py` 全部命中；离线 A/B（同簇 v=0）差异 782px，平均亮度 139.04→141.04，生效。

- **未动**：合并半径（`LIVE_MERGE_PX`/`CLUSTER_PX`/`MERGE_PX=48`）、护圈 `POI_GUARD_*`、`sparkle_anchor` 合并键、F292 的 v 判定。

- **生效条件**：`embed_map` 是进程内模块，**正在跑的助手界面要重启一次**才会加载新 alpha。



## 2026-12-16 17:03 凸点绕圈「绕圈比」判据（F307）—— 卡凸点无限绕圈不再硬拖 229s



- **现场**（`temp/fls_f302c_162653.log`）：16:56:37 `⛔ 到达地图边界 @ (5230,574)` 角落双界 → 反复 `强制切向 0°/315°`、

  沿边切线 79°/259° 都推到界外（偏差 149°/109° 作废）→ `凸角回退第1档 推进 100m` 报 `✔ 已离开贴边处` → `反向直退 86m 超时`

  → 16:58:28 `🧭 区域滞留 229s：一直在 90m 半径内打转（净位移 40m，累计路程 265m）→ 传送脱离`。

- **根因**：F264 区域滞留窗口的「净位移 ≥ AREA_TP_R(90m) 就重开窗」在凸点游走时会被反复重置，150s 判据拖到 229s 才成立。

- **改法**：`AREA_CIRC_ON=True`/`AREA_CIRC_RATIO=3.0`/`AREA_CIRC_SEC=90`/`AREA_CIRC_MIN_PATH=150`/`AREA_REOPEN_X=2.0`；

  绕圈比（路程/净位移）≥3 倍且绕 ≥90s、路程 ≥150m → 直接传送脱离；窗口重开门槛 90m→180m。

- **验证**：离线 7 例（现场 6.62 倍触发；直线/S 跑法/短抖动/静止均不误判）；`py_compile` OK；`check_funcs.py` 全部命中，`feat_index.py F307` 命中。

- **未动**：红线判据、`tp_escape` 选门、F302/F306 贴界逻辑。



## 2026-12-16 15:56 幻兽/BOSS 特效图标「盲点通道」（F305）—— 阿玛尔蒂亚传送复发修复



**触发**：老板 2026-12-16「2，最北边的幻兽域阿马尔蒂亚传送点不会传送，之前修复过这个问题，但是好像又出现了，回忆对话」。



**索引/回忆（改前先查）**：

- 台账：`mapdata.py` 里 `幻域兽·阿玛尔蒂亚` = `panel_btn=传送 / status=ok / zone=fls`，`maps/fls/boss_teleports[1]` 同样 `status=ok` —— **台账没错**，F287（可传送 BOSS/幻兽并入种子池）也没被回退。

- 历史交付记录：早期阿玛尔蒂亚 `panel_btn=传送、status=ok` 但缺专属模板（幻兽图标不是标准节点图标）。

- 真机标定（15:48 `temp/f304_calib/`）：投影 (806,468) 压图标中心误差 ≤1px，视觉确认无误。



**根因（一句话）**：坐标对、台账对，卡在识别 —— 幻兽图标是蓝白半透明龙形特效，`IB.blobs()` 抓不到（最近 93.5px）、`tp_map` 无该类模板，F244 v50 的「40px 内必须有图标/亮块支撑」把正确点判成空地，于是每轮只拖图重扫。



**改法**：`tp_goto.py` 加 `BOSS_BLIND_MAX=2` / `BOSS_BLIND_INL=150`；BOSS 分支 `near_blob` 不成立但 `inliers>=150` 时允许盲点投影点（来源标 `panel_blind`），同一点名最多 2 次，点完仍由 `_wait_btn()` 校验传送按钮，没按钮即判失败。



**真机验收（通过）**：15:54:35 起，20.9s；

```

[goto] 第1次 目标屏(805,468) 锚点(805,468) kind=far:node_mufeng 偏差299.0px

[goto] 第1次 BOSS 投影(805,468) 周围 40px 无亮块（最近 93.5px），但配准 inliers=321 已确认坐标 → 允许盲点第1/2次

[goto] 第1次 命中传送按钮（点击来源=panel_blind）

[goto] 点传送按钮 (1394, 835)

结果=(6436,1585 h=11) 用时 20.9s

```

对比：F305 前 15:14 实测 337.2s 全失败（拖不进视野）、15:41 实测 62.8s 全失败（偏差 298.9px 不收敛）。



**回滚**：`_backup_F305_bossblind_20261216_155223\tp_goto.py`。



## 2026-12-16 15:05 第二章地图「卡在凸点无限绕圈」根治（F302）



**触发**：老板 2026-12-16「1.索引，第二章地图一件扫荡有问题，之前逃脱机制有点问题，卡在凸点无限绕圈，需要你解决」。



**索引（改前先查）**：

- `feat_index` 命中四条同路功能：F264（卡墙滞留 150s 传送脱离）、F283（禁飞区再扩一圈）、F290（已扫段跳段/换道抬升）、F298（贴界先反向直退 40m 再切线）。F302 是接在 F298 后的第四个补丁。

- 备份：`_backup_F302_凸点滞留_20261216_150019\`（fly_sweep.py + 三份台账）。



**根因（一句话）**：`bound_slide()` 判「是否离开贴边」用的是 `real`（从调用起点算的合计位移，含 `turn_to()` 期间按 W 飞掉的飘移），真正有意义的 `step`（本次推进）只写进日志 → 转向飘一下就被判「已离开贴边」，上层随即换目标，回头又贴同一条边界。



**证据**：

- 日志 14:36:08：`沿边切线推进 0m（合计 82m）→ ✔ 沿边滑行 82m 已离开贴边处`，紧接着 `到达地图边界，本段推进 15m 后收手`。

- 日志 14:37:55 / 14:38:31：同一凸角两拍 `两条切线都推不动 → 凸角/双红线夹缝 → 凸角回退 2m / 86m`。

- 日志 14:41:32-14:42:02：`角落双界 → 沿边切线推进 148m（合计 254m）判成功 → 本段推进 18.4m 后收手`。

- `records\segments_fls.jsonl` 尾段 seg38~seg42 travel 7.2 / 18.4 / 14.6 / 230.0m，而对应「沿边滑行 82 / 82 / 104 / 254m」——实际飞行量与净推进严重不成比例。

- 另一独立病灶：`反向直退到时限（距界 35m→22m，205.0s）` —— F298 的直退窗口只在 HARD_STOP 分支结算，没进 HARD_STOP 时会挂成僵尸窗口，几十拍里把航向钉在旧值上。



**改法（4 处，全在边界逃脱链，不碰红线判据）**：

1. **滑行成功只认 step**：`BOUND_SLIDE_STEP_ONLY=True`，`if _okm >= need and step > 0.5` 才算脱困；`real` 只留日志。回落开关：把常量置 False 即回到 F298 行为。

2. **凸角回退两档升温**：第一条 60m 退不动 → 同一次调用里补一档 150m 长退（`BOUND_PIN_ESCAPE_M`），并重新取内陆方向。

3. **凸点滞留判定**：`Pilot._pin_check()` 在 240s 窗内统计撞界落点，同一处（半径 200m）≥4 次且跨度 ≤250m → `Pilot._pin_escape()` 朝内陆长退 150m，清 `bound_stops/_bound_pts/_blind_slide_n` 后交回上层重规划；`BOUND_PIN_MAX=1`，再犯就交卡死/传送评估，不在长退上死循环。

4. **直退窗口老化**：`bound_gate()` 入口检查 `_bb_on`，超过 `BOUND_BACK_MAX_S` 立刻关闭并记日志。



**离线验证**：

- `py_compile fly_sweep.py` → OK；`check_funcs.py` → 全部命中、根目录覆盖正常。

- 抽出 `_pin_check` 单测 5 组：凸点原地×5 → 第 4 次触发；正常沿边推进×5、绕行后回同点、间隔 120s、超窗 300s → 均不触发。



**待办**：真机复测（一件扫荡 fls），看是否还出现「推进 0m（合计 82m）→ ✔ 已离开贴边」与「凸角回退 2m」。



## 2026-12-16 11:05 真机验收：D 方案（F301）10 分钟实测通过，UI 人物点不再消失



- **怎么验的**：关掉两个旧 UI 实例 → venv `pythonw` 单实例重启（PID 112180，窗口进程 77792）→ 往 `temp/ui_cmd.txt` 写 `start` → 主扫图起来 PID 75192（`--region xysg --s-run --s-run-mode cover`），连续盯 10 分钟。

- **抓帧侧（F297 病征全零）**：46 个日志累计 `CAPTURE_FAIL` 0 ／ 空帧 0 ／ 抓帧锁等待超时 0 ／ `试 0 帧` 0。

- **定位侧**：SIFT `inliers 430~447`、`good 756~824`、`ratio 0.54~0.58`、`cover 9`；坐标 `(5306,4462) → (3686,5402) → (3750,5372)`，`live_pos.json` score 0.63~0.79 持续刷新；主扫图 10:57:50 之后未重启。

- **UI 侧（本次要治的病）**：雷达文案「主扫图在跑·自抓帧排队(F301)」，地图黄色人物点**连续存在约 10 分钟**，坐标与主链 `live_pos` 对得上（差值只是采样时间差）。F299 时代这里 20s 就空了。

- **那 78 次 `试 176 帧 / 中 0` 的真相**：日志写 `Tracker=小地图不可见 可视=False 可用=False`，是游戏当时在传送/加载不可定位，不是抓帧坏；10:55:32 恢复后一次都没再出现。抓帧坏的特征是 `试 0 帧`，本次全程 0。

- **状态**：F301 由「离线级」升级为「真机验证通过」；回滚开关 `FLY_WGRAB_NOXPROC=1` 保留。



## 2026-12-16 10:55 D 方案：抓帧锁改「跨进程命名互斥」+ 撤销 UI 让位（F301）



**触发**：老板 2026-12-16「1，索引，实行D方案，测试下」——承接 F297/F299 遗留：让位治好了主链空帧，但 UI 人物点只能读 `temp/live_pos.json`（`LIVE_POS_TTL=20s`），主链一停摆或刷新慢点，人物点就消失。



**索引（改前先查）**：

- 历史 `wgrab.py` 共 9 份备份（`_bak_20261205_061429` 10721B / `_backup_20261211_bosstpl` 13770B / `_backup_20261209_合并前` / F275 / F276 / F277 / F278 / F280 / 当前 23453B）逐个反查 `跨进程|mutex|CreateMutex` → **全部命中 0**，D 是第一次做。

- F278 `share_frame()`：只读进程内 `_LAST_FRAME`（`max_age=0.8`），UI 由 `subprocess.Popen` 启动，`locate_source.py:441` 侧恒为空。

- 外部依赖面：`f277_verify.py:69/72` 直接用 `wgrab._LOCK.acquire()/release()`；`wgrab.py:187 def close(): with _LOCK:` → 新锁必须兼容 `threading.Lock` 语义与 `with`。



**根因**：`wgrab.py` 的 `_LOCK` 是 `threading.Lock()`，只在本进程内有效。抓帧方有三处且分属两个**进程**：主扫图 `fly_sweep.py`、UI 闪光线程 `sw.grab()`、UI 雷达线程 `read_local_follow`。三方各持各锁 → 对同一 hwnd 并发 `PrintWindow` → `ret=0` 空帧。F297 当年只能「让位」，是因为没有跨进程排队能力。



**改动**：

1. `wgrab.py`：`_LOCK = threading.Lock()` → `_LOCK = _XProcLock()`；内部 `Local\\fly_sweep_wgrab_v1` 命名互斥（`CreateMutexW`/`WaitForSingleObject`/`ReleaseMutex`）+ 线程锁双层；`acquire(blocking, timeout)` / `release()` / `locked()` / `info()` / `__enter__` / `__exit__` 全兼容；`WAIT_ABANDONED(0x80)` 按「已获得」处理并累计 `abandoned`；创建句柄失败自动退化为纯线程锁，不阻断抓帧。

2. `wgrab.py::stats()` 增 `lock` 段；锁等待超时 reason 改为 `F301 抓帧锁等待超时 …（跨进程序已生效=True/False）`。

3. 回滚开关：`FLY_WGRAB_NOXPROC=1` → 退回纯进程内锁，不用改代码/回滚文件。

4. `助手界面.pyw:2880-2905`：撤 F297/F299 让位分支，统一 `read_local_follow(loose=True)`；拿到坐标时仅按 `_main_running` 打 `ui_note`；抓不到才退回 `read_live(max_age=LOC_UI_CACHE_S)` 兜底。



**自检**：`py_compile wgrab.py` 3.7.6 OK、3.11 OK；`助手界面.pyw` AST 3.7.6 OK；`check_funcs.py` → `OK 256 / MISS 0`；`feat_audit.py` → 无新增疑似漏记。



**实测（离线级）**：

- 接口语义 9/9：`acquire(timeout)` / 二次 acquire 超时返回 False / `locked()` / `with` / 无参 acquire / `stats()['lock']` 全对。

- 跨进程排队：子进程持锁 2.5s，父进程 `acquire(timeout=8)` **等待 1.611s 后拿到**（严格排队，不是抢）。

- `ABANDONED`：子进程拿锁后 `os._exit(0)` 强杀，父进程 `waited=0.0s` 立即接管，`abandoned 0→1`。

- 锁名：4 个进程一致 `Local\\fly_sweep_wgrab_v1`，句柄各自独立。

- 真抓帧 A/B（`AzurPromilia` hwnd=3411772，UI 12 拍/0.9s + 主链 55 拍/0.15s 同时并发）：

  - **A 组（`FLY_WGRAB_NOXPROC=1`，老行为）**：UI 12/12、主链 55/55，空帧 0，`ms_avg 54.4 / 38.0`，`cross_proc=false`。

  - **B 组（D 方案）**：UI 12/12、主链 55/55，空帧 0，`lockbusy 0`，`ms_avg 46.9 / 34.0`，`cross_proc=true`。

  - 结论：跨进程排队**没有**让成功率或耗时变差；但 A 组在待机画面下也没空帧 → 「空帧风暴」**尚不能宣布解决**，必须真机扫荡验收。



**未证实 / 下一步**：真跑一次「一件扫荡」→ 看 `CAPTURE_FAIL=0`、UI 人物点全程不消失、`temp/live_pos.json` + 账本持续推进。UI 现运行实例是旧代码，需重启 `助手界面.pyw` 才生效。



---



## 2026-12-16 09:21 贴界先反向直退再切线 + UI 让位改读 live_pos + 锚龄过老解除区束缚（F298/F299/F300）



**触发**：老板 2026-12-16 「执行」——承接上一轮已答复的三项最小改动（A 贴界、B UI 点消失、C 定位暂盲）。



**索引（改前先查）**：

- 边界：`warn_avoid_deg()` `fly_sweep.py:3237`（只给 `_safe±90°` 切线，注释明写"不是原地掉头"）；上层撞界 `L8899-8905`（退避 `MM_BACK=30` 后**强制 `axis+180` 掉头**）；第二处 `L9924-9946` 同形态；`MM_BACK=30.0` 在 `L268`。

- UI：`助手界面.pyw:2870-2903` F297 让位块（`pos=None` + `last_local_ok()` 缓存）、`LOC_UI_CACHE_S=20.0`（L77）；`locate_source.py::read_live(max_age)` L194、`LIVE_POS_FILE` L88、`read_local_follow` L519。

- 定位：`mapcore_locate.py::read_frame` L188、`_tracker()` L123；`mapcore/bsm/locator.py` `SEARCH_INTERVAL=1.0`(L247)、`self.global_interval` 失败翻倍 `min(4, …)`(L428)、`search_due()`(L502)、`search_region` 属性。



**根因（三条，各自独立）**：

1. **贴界**：`warn_avoid_deg()` 只切线不后退，人在红线带里反复切向；而上层一旦判定"沿边滑行没推进"，退避 30m 后又强行 180° 掉头，把刚算好的绕行方向整段作废。真机 `fly_sweep_20261216_083414.log`：`退避: 3 / 掉头: 3`，`(3434,7176)` 距界 33m 后沿边滑行 160m → 退避 16m → 掉头 66°。老板原话：「人物在边界就离开边界不行吗」→ 结论成立：**离开边界，但不放弃绕行方向**。

2. **UI 人物点消失**：F297 让 UI 雷达线程在主扫图运行时不再抓帧，兜底只剩 UI 进程内缓存 `last_local_ok()`；主扫图跑起来后这份缓存永远不更新，`LOC_UI_CACHE_S=20s` 一过就过期 → 现场"跑起来约 20 秒点没了"严格对上。主进程其实每拍都在写 `temp/live_pos.json`（`LIVE_POS_TTL=20s`，带 `_live_score_ok` 低分过滤），只是让位分支没读。

3. **定位暂盲**：日志 `Tracker=搜索中 可视=True 可用=True 锚龄=60.9s`、`试 157 帧/中 5`、锚龄 60.9→79.8s 一路上涨。可视/可用都为 True 说明画面没问题，卡的是"搜哪、多久搜一次"：`try_last_region=True` 时 `search_region` 退化成 `last_fix.region`（人早飞出去了还在那一块投票）；同时全局搜索失败后 `global_interval` 逐次翻倍到 4s 封顶，几十帧全在等更稀的一次搜索。



**改法**：

- **F298 `fly_sweep.py`**：新增 `BOUND_BACK_ON/BOUND_BACK_M=40.0/BOUND_BACK_MAX_S=4.0/BOUND_BACK_COOL=6.0`；`Pilot` 新增 `bound_back_start(safe,dist)` / `bound_back_hold(dist)` 两个纯辅助；接线三处——MAP `HARD_STOP`（L6556 段）、小地图红线 `HARD/WARN`（L6721 段）、上层 `_slid < BOUND_SLIDE_MIN` 分支（L9018 段）。统一口径：**先按朝内陆方向直退 40m（或 4s 封顶），退到位立刻改走 `warn_avoid_deg()` 切线；上层退避后不再 `axis+180` 掉头**，只有真拿不到切线才回落老逻辑。

- **F299 `助手界面.pyw`**：让位分支 `pos = locate_source.read_live(max_age=LOC_UI_CACHE_S)`，取不到再回落 `last_local_ok()`；坐标来自 live 时标 `ui_note="主扫图在跑·读实时位置"`，状态栏在 `describe()` 后补这句。**纯读 JSON，不抓帧**，F297 的并发抢帧根因不会被重新引入。

- **F300 `mapcore_locate.py`**：`read_frame()` 内 `tr.step()` 之前，锚龄 ≥ `ANCHOR_UNLOCK_S(25s)` 且距上次解锁 ≥ `ANCHOR_UNLOCK_COOL(5s)` → `tr.region=None`、`tr.try_last_region=False`、`tr.global_interval=SEARCH_INTERVAL`、`tr.next_global=-inf`（本帧立刻搜）；全图窗口 `ANCHOR_UNLOCK_KEEP_S(30s)` 期满后，仅当 `confirmed_fix.region` 本图（或无锚点）才恢复范围限定。冷却按 `strict`/`loose` 分槽，避免 UI 跟随通道吃掉主链名额。失败原因串尾部追加 `，锚龄XXs→解除区束缚全图搜索#N`。



**没动的东西（防止"改一处塌一片"）**：`HARD/WARN` 判据、`mb_probe`、`HARD_STOP` 的 W 不松、`advance()` 嵌套、`MAP_HARD_TURN_COOL`/`WARN_KEEP_FLY`/`WARN_TURN_MAX` 全未改；`GLOBAL_SCORE`/`GLOBAL_MARGIN`/`STRONG_*`/`LOOSE_MIN_SCORE`/`verify_search` 锁定条件/`SCALES`/`WIDE_SCALES` 零改动；UI 仍单实例（`Global\BlueStarHelper.UI.v1`）。



**备份**：`_backup_20261216_Aback_20261216_091345\`（`fly_sweep.py` / `助手界面.pyw` / `mapcore_locate.py` / `mapcore\bsm\locator.py`，locator 只读未改，留着备查）。



**验证**：`py_compile` 三文件 OK（主链 py3.7.6 / 界面内核 py3.11）；`selfcheck.py` **PASS 5 / WARN 2 / FAIL 0**（报告 `output\自检报告_20261216_092124.md`）；`feat_audit.py` 无漏记、根目录全覆盖；`check_funcs.py` **OK 256 / MISS 0**（F298/F299/F300 锚点全部命中）。WARN 2 为既有的"漏记体检/重复实现"，与本次无关。



**未做**：真机复飞验收（需老板开 UI + 一件扫荡）。第 1 项改变贴界飞行轨迹（中风险，可回退：`BOUND_BACK_ON=False` 即等效关闭）；第 3 项最坏只是多做一次全图搜索（低风险）。



---



## 2026-12-16 03:10 BOSS 脱战判定解绑「定位门禁」+ 命中/近阈值帧落盘取证（F291）



**触发**：老板 2026-12-16 真机现场——「索引，我现在人物就在BOSS领地战斗中，你现在修复BOSS遭遇战不能M逃出的问题，并且正好实机测试」。



**索引（改前先查）**：`FEATURES.md` F284（P0 血条→tp_escape／P1 领地白字→抬升，8s 未脱离升级传送）、F286（近阈值日志）、F288（命中计数改 5s 滑窗）；主循环调用点 `fly_sweep.py:6251-6257`、`reset()` 在 9500-9502、`stats()` 在 9778-9779。



**根因**：`boss_escape.tick()` 被外层 `if cur is not None:` 包住，而 tick 内部完全不使用 cur。定位一拍失锁 → P0/P1 全部跳过。



**改法**：① F284 整块移出该门禁并前置（缩进 20→16），判据与常量零改动；② `boss_escape.py` 新增 `_dump()`，P0 命中与近阈值时落帧到 `temp\boss_live\`（>400 张停写、不删旧文件、异常静默）。



**验证**：`py_compile` 两文件 OK；`f288_selfcheck.py` PASS 9/FAIL 0；新增 `f291_selfcheck.py` **PASS 7/FAIL 0**（AST 校验无 cur 门禁 + cur=None 战斗帧仍 escape + cur=None 大地图帧不误动）。



**实机**：02:56 实测血条 144px@x=543 rows=8（判据可用）；03:00 已回大地图、血条 0px，BOSS 战自然结束 → 本轮未能在战斗中捕获 P0 实机触发；扫荡进程停在「游戏窗口前台」门禁（前台为 Marvis 窗口），未进主循环。下次真机 BOSS 战按 `temp\boss_live\p0_*.png` + 日志「F284【P0 传送逃离】」核对。



---



## 2026-12-15 11:25 拉网扫图接上空洞优先 + 换道受阻改「抬升同向重试」+ 起手归位选未扫门（F290）



**触发**：老板 2026-12-15 纠正与授权——

① 「人在飞，只是在绕圈圈。在已经扫荡的地区绕圈圈。」（否掉上一轮「没飞起来」的判断）

② 「2A.B.C，然后记录索引，杜绝重复造轮子的问题。」



**索引（改前先查，结论：零新框架）**：

- 空洞口径已有：`_hole_cells()`（F287，黄层 → `gap_sweep.unswept_cells`，内建红线<45m／禁飞圈／轮廓外剔除）、

  `_hole_nearest_cv()`、`BLOCK_TP_HOLE_FIRST/SEEDS_BOSS/CELL_M/THRESH/MAX_CV/TTL` 六常量。

- 选门已有：`_pick_unswept_gate()`（F259，原口径 = `_hood_covs` 周边已扫占比最低）+ `pre_task_reorient()` 分流 `PRE_TP_MODE`。

- 换道已有：`_sweep_pick_lane()` + `sweep_log.best_lane()/best_heading()/blank()`。

- 脱困已有：`danger_lift()`、`press_lift()`、`block_escape_staged()`（F265）、`LOW_SPEED_LIFT`、`ALT_STUCK_PAUSE`。

- **唯一新增 = 纯函数 `_hole_near_xy(x, y, holes)`（点 → 最近空洞距离与格中心），其余全是接线。**



**病根**：

- `mm_scan_run()`（L8166 起）主循环是纯几何拉网，从不读 `records/sweep_fls.json`；日志出现

  「扫图记录：已记 2977 格 ≈ 4.76 km²」「本次新增 0 格」仍照飞 400 段。

- `BLOCK_TP_HOLE_FIRST` 只在 `block_teleport()` 生效，拉网链路没接。

- `PRE_TP_MODE="nearest"` → 每次开扫都回最近老门（11:05:08 落到 `(3328,6558)`，正是已扫带）。

- 换道「推进 < 半程 → 立刻反向」，反向又落回已扫带；11:11:39 日志「换道推进 65m 超时 → 改 266° 反向换道」反复横移。

- 同期 UI 看门狗 `fls 84.3% → 84.9%`，覆盖率几乎不动。



**改动（A / B / C）**：

- **A**：`mm_scan_run` 选向层（`_sweep_pick_axis` 之后、绕飞之前）插入段级判定：`_hole_cells(REC_KEY)` +

  `_m_per_px()` 换算 `MM_HOLE_AHEAD_M=420m`，段中点与段末**都**超距 → 判「本段已扫」→ 改飞最近空洞，

  同步 `_base_axis`/`lane`（遵守 F259：选向写基准、避障只改 axis），日志打「F290 本段落在已扫区…」；

  跳段配额 `MM_HOLE_JUMP_MAX=8`，空洞表不可用时空转本段并限频告警。

- **B**：换道受阻先 `danger_lift(sec=1.5)` 再**同向**重试 `MM_LANE_RETRY=1`；同向失败才 `lane += 180`；

  反向仍 <1m 连续 `MM_LANE_STALL_HIGH=2` 次 → `_high_until = now + MM_LANE_HIGH_SEC(15s)` 高飞脱困。

- **C**：`PRE_TP_MODE` 默认 `nearest → unswept`；`_pick_unswept_gate()` 先走空洞口径

  （`PRE_TP_HOLE_FIRST` + `_hole_cells` + `_hole_nearest_cv` + `BLOCK_TP_HOLE_MAX_CV` 剔除超距门，命中即 return），

  取不到退回「周边已扫占比最低」，再退回最近门。



**验证（无真机，静态 + 纯函数）**：

| 项目 | 结果 |

|---|---|

| `check_f290.py` | **PASS 45 / FAIL 0** |

| `py_compile fly_sweep.py` | OK |

| `check_funcs.py` | OK 246 / MISS 0 |

| `feat_audit.py` | 无未登记活依赖（`check_f290.py` 已随 F290 入账） |

| 回退开关 | `--no-mm-hole`、`--mm-hole-ahead <m>`、`--pre-tp-mode nearest` |

| 备份 | `_backup_20261215_f290_绕圈_ABC\`（fly_sweep.py / sweep_log.py / 四份台账） |



**待真机验收**：开扫应打「前置归位：空洞优先 → 选 xxx」而不是老家门；拉网途中应出现 F290 跳段日志；

换道受阻应先见「抬升 1.5s 后同向重试」再决定是否反向；覆盖率应从 84.9% 继续往上走。



## 2026-12-15 11:05 切人按住 CD 修正 + 复核「切人与方向键并行」（F289b）



**触发**：老板 2026-12-15 两条口径纠正——

① 「每次123切人游戏有内置CD的，体感在1秒左右，数值更小可能按了无效。」

② 「切人和飞行W,S,A,D是没冲突的，可以共同按下去阿？你似乎默认方向和切人有冲突。」



**索引（改前先查）**：

- `refresh_ui()` v13 文档行原文即写明「切人只换角色、不改位置，W 与 1/2/3 不冲突，默认不再 release_all()」；

  `keep_w=True` 时函数只 `tap()` 数字键，从不触碰 W/A/S/D。

- `ui_guard()`（L4042）只做 `read_pos()` + `_at_boundary()` / `bound_dist_any()` 判定，没有任何互斥逻辑。

- **结论：老板第 ② 点成立。上一版（F289）不存在"方向与切人冲突"的代码，只在说明里把「W 按住」写成了风险源，

  属措辞错误；本轮一并清掉。**

- 第 ① 点是真 bug：`UI_REFRESH_PAUSE=0.45`（F206 从 1.00 压缩而来）远小于游戏切人 CD，

  第 2、3 下按了不切人，而日志照样写「共 3 次」——白按 + 虚标。



**改动（只加 CD 约束，零新增机制）**：

- 新增 `UI_REFRESH_CD = 1.05`（实测 ≈1s + 5% 余量，同 F160 `SPRINT_CD` 口径）。

- 轮内随机下限 `UI_REFRESH_PAUSE_MIN` 0.90 → 1.10（≥ CD）。

- 每次 `tap` 前用 `_ui_last_tap` 补齐到 CD：轮内、跨轮、force 三条路径共用同一把锁。

- `_ui_next` 由 `t0 + period` 改为 `max(t0 + period, 末次按键 + CD)`：周期抖到 3.0s 时，

  上一轮末下与下一轮首下原本只差 0.3s，首下会被 CD 吞掉。

- force 力刷 `UI_REFRESH_PAUSE` 0.45 → 1.05：一轮 1.35s → 2.34s，用多等 1s 换掉两次白按。

- 新增 `UI_REFRESH_GUARD_EVERY = 0.60`：guard 回查从每 0.2s 一次降到每 0.6s 一次

  （一轮 `read_pos` 由约 17 次降到 4 次）；`UI_REFRESH_STEP`(0.2s) 保留，作用改为「确保睡眠可被异常/暂停中断」。

- 日志标识「飞行中不松W」→「W/A/S/D照常按住(与切人并行)」，并打出「·CD1.05」。



**实测（`check_f289b.py`，虚拟时钟 + tap 记录器，不碰游戏不发真实按键）**：

| 项目 | 结果 |

|---|---|

| 相邻切人间隔（含跨轮，89 样本） | min **1.130s**，全部 ≥ CD 1.05 |

| 轮内间隔 | 1.19~1.53s，60 样本 59 个不同值（随机保留） |

| 轮周期 | 3.65~4.99s，均值 4.13s |

| 总频率 | **0.752 次/秒**（目标 0.75，每 4 秒 3 次） |

| force 力刷 | 1.13s × 2 次间隔，合计 2.34s，三下全有效 |

| guard | 4 次/轮；贴界用例按 2 次即收手 |

| 并行性 | `release_all` 调用 **0 次**；`key_down/key_up` 无 W/A/S/D；W 全程在 `_held` |

| 回退开关 | `JITTER=False` 排定周期 20.00s，与改前一致 |



**自检**：`check_f289b.py` **PASS 23 / FAIL 0**；`py_compile fly_sweep.py` OK；

`check_funcs.py` 全 OK（F206 锚点因 0.45 消失已换为 `UI_REFRESH_CYCLES = 3`）；

`selfcheck.py` PASS / FAIL 0。备份 `fly_sweep.py.bak_20261215_f289b`（534289 字节）、

`FEATURES.md.bak_20261215_f289b`、`CHANGELOG.md.bak_20261215_f289b`。



**真机观察点**：日志「合计」是否稳定在约 4.1s（若仍是 3.x 且出现 `CD` 补足痕迹，说明周期上限被 CD 顶着，属正常）。



## 2026-12-15 10:55 切人刷新 UI 节奏加密到「每 4 秒 3 次 + 随机」（F289）



**触发**：老板 2026-12-15：「游戏里是有 123 切换人的操作，我希望这个操作频繁些，按每 4 秒 3 次的频率切换，

时间随机些，这样能更快刷新 UI」＋「注意别重复造轮子了」。



**索引（改前先查，结论是不用造轮子）**：

- 切人机制早已存在：`fly_sweep.py::refresh_ui()`（L773 起），按键 `K1/K2/K3`＝主键盘 1/2/3（L527）。

- 节拍参数早已存在：`UI_REFRESH`／`UI_REFRESH_CYCLES=3`／`UI_REFRESH_EVERY=20.0`／`UI_REFRESH_PAUSE=0.45`／

  `UI_REFRESH_HOLD=0.08`／`UI_REFRESH_SETTLE=0.40`／`UI_REFRESH_KEEP_W=True`（L1144 起，F206 曾把 4 次×1s 压到 3 次×0.45s）。

- 调用点 4 处：飞行中定期（L6228）、受阻（L6706）、定位丢失 force（L2077/L6205）；另有 `fill_sweep.py` L183、`tp_ring.py` 多处 force。

- 四参数引用面只在 `fly_sweep.py` 内部，没有外部脚本直接改，改值不影响未知调用方。

- **因此本轮只调节拍，不新增任何切人机制。**



**改动**：

1. 新增参数 `UI_REFRESH_JITTER`／`UI_REFRESH_PERIOD=4.0`／`UI_REFRESH_PERIOD_JIT=0.25`／

   `UI_REFRESH_PAUSE_MIN=0.90`／`UI_REFRESH_PAUSE_MAX=1.45`／`UI_REFRESH_STEP=0.20`／`UI_REFRESH_LOG_N=5`；

   保留 `UI_REFRESH_EVERY`／`UI_REFRESH_PAUSE`／`UI_REFRESH_SETTLE` 作为回退与 force 路径口径。

2. `refresh_ui()`：定期刷新走随机节奏（轮周期 4s±25%、轮内间隔 0.90~1.45s 随机），

   **节拍锚点＝本轮第一下按键时刻 t0**（不是轮末，轮末锚定实测只有 3 次/7.7s）。

3. 新增局部 `_wait()`：长间隔拆 0.2s 小步，**每步回调 guard**，贴界立即收手（旧写法每个间隔只查 1 次）。

4. force 力刷保持旧 0.45s 紧凑节奏 + 0.40s settle，一行未改。

5. 日志降噪 + 文案改为「间隔 x~y 随机、合计、下轮 N 秒后」。



**风险控制**：`keep_w=True` 不变（飞行中切人不松 W，`finally` 兜底续按）；

`UI_REFRESH_JITTER=False` 一键回退旧口径；备份 `fly_sweep.py.bak_20261215_f289`。



**自检**：`check_f289.py` PASS 14 / FAIL 0 —— 每轮 3 次；轮周期 3.01~4.99s、均值 3.91s；

总频率 0.795 次/秒（目标 0.75）；轮内 60 样本 60 个不同值（真随机）；force 仍 0.53s；

guard 一轮回调 17 次、贴界用例 1 次即收手；JITTER=False 排定周期 20.00s；30 轮日志仅 9 条。

`py_compile fly_sweep.py` OK。



---



## 2026-12-15 10:25 分区传送改「空洞优先」+ BOSS 领地命中改滑窗（F287 / F288）



**触发**：老板 2026-12-15 四项：「金色 BOSS 领地日志是否解决」「82% 后重复扫描、还进了 ESC 主页面板」

「UI 边界线外有黄色图块」「改完继续扫到 90% 再切第一张图」。老板随后质疑「覆盖率达标自动切图一键扫荡不是已经写好的程序吗，

怎么还要写，这不是已经写进索引了吗」——**质疑成立**：自动切图与一键扫荡确实早已具备（`助手界面.pyw::_sweep_gate` + `sweep_all`），

本轮改的是「选哪个块去扫」和「BOSS 领地什么时候算看见」，两条都不在切图闸门上。



**索引（改前先查）**：

- 切图判据唯一来源：`助手界面.pyw::_sweep_gate()`（L1200 起）→ `_cov_reach(cov, cov_goal)`；`fly_sweep.gate_coverage()` 只写状态栏/日志，不参与切图（L929/L7623 注释两处明确）。

- `sweep_all` 默认 True（L234-235），`cov_goal` 界面默认 70、`界面配置.json` 实存 90，`gate_retry=2`。多图队列 `_run_queue`（L828 起）。

- 结论：F287/F288 **没有**新增切图机制，只补了「候选排序」与「命中计数窗口」。



**根因与改法**：

- F287：黄层复算 fls 83.90%，拆开门辖区圆内 98.91% / 圆外 75.10% → 圆外空洞没有候选点指向它，旧「辖区覆盖率最低优先」在圆内反复打转。改为 `_hole_cells()` 取 256m 未扫大格 + `_tp_seed_pool()` 并入可传送 BOSS/幻兽点（走 F244 面板点名通道），`block_teleport()` 以到洞距离为主键。

- F288：07:05:17/07:05:28 两条 `领地模板 0.818/0.811（阈值 0.78）` 说明看见了也过了阈值，但 `WARN_N=2` 要求**连续**命中，中间被切人/换道刷掉就清零。改为 5s 滑窗累计命中，日志按「已过阈值 / 没到阈值」分文案。



**验收**：`check_f287.py` PASS 16 / FAIL 0（新建，可复跑）；`f288_selfcheck.py` PASS 9 / FAIL 0；

`py_compile boss_escape.py fly_sweep.py s_run.py` OK；`check_funcs.py` 全部命中；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0。

**未真机复飞**，验收看日志「F287」「领地已过阈值」「滑窗内命中 N/2」。



**回退**：`BLOCK_TP_HOLE_FIRST=False`（回到辖区覆盖率优先）、`BOSS_WARN_WIN_SEC=0`（回到连续拍语义）。



## 2026-12-15 03:58 跨图误判根治：任务区绑定四处收口（F285）



**触发**：老板 2026-12-15：「索引，第二个地图怎么66%，UI地图开始奇怪跳转，画布切换到第一个地图了，之前好像还传送到第一个地图了。修复BUG，但不要引起新的BUG」



**索引（改前，先查再动）**：

- 日志取证：`fly_sweep_20261214_203631.log`。fls 任务里出现「区域滞留 164s」→「传送脱困区域：**xysg**（来源 `_cur_region`）」→「**[跨区] 已进 xysg 区域图并保持打开**」→「区域图复验通过」→「已传送到「帝那图姆·简易节点」…（位移 883m）」。同一份日志开头还写着「MAP红线判据就绪：**xysg 场**」，而 `run_region.json` 记的是 `fls`。

- 界面日志取证：`界面日志_20261214_203115.txt` 里 F254 一路 61.8%~62.6%，随后「F256 覆盖率复核不通过：实时定位显示人在 xysg（新芽山谷）（坐标 2071,4449），不是本段 fls → 本段不算达标，继续扫」——切图闸门被误判钉死。

- 覆盖率口径核实：写只读探针 `temp/probe_cov.py` 直接算 `embed_map.fraction_detail()`：fls `valid=0.666 / whole=0.6657`、xysg `valid=0.928 / whole=0.9281`。**66% 是真实已扫比例，不是显示 bug**。



**根因（三处口径混用，全部指向「没有把任务区当权威」）**：

1. `fly_sweep.py::_live_region()`：①视觉 `locate_source.last_local_ok().region` → ②`_cur_region()`＝`REGION_CODE or "xysg"` → ③默认。事故时走了 ②，把 fls 任务判成 xysg。而 `fly_sweep.py:5050` 区域滞留脱困直接把它交给 `tp_teleport.do_teleport(..., zone=_zone, by_name=True)`，`tp_teleport._ensure_zone()` 会**真的切到目标区域图**并传送 —— 这就是「传送到第一张地图」。

2. `gap_sweep.py`（`:578`/`:624`）、`fill_sweep.py`（`:357`/`:377`/`:381`）：`region_map.load_regions()` **全量 9 区轮廓** + `find_region(x, y, None, regs)`。`region_map.py:827` 已写明两图坐标系完全重叠、不能跨图比较；于是 fls 坐标被判到 xysg 轮廓，`F.Pilot(hwnd, robj)` 拿第一张图多边形，`mb_lazy()` 取到 xysg 底图（对应「MAP红线判据就绪：xysg 场」）。

3. `locate_source.py::_read_mapcore()`：`MC.read_frame(frame_bgr, client_size=cs, loose=...)` **不传 region** → `read_frame(region=None)` 走全区投票，偶发把 fls 屏幕投成 xysg；`助手界面.pyw::_loc_apply()` 的设计是「玩家在哪张图，地图就切到哪张图」，于是画布自动跳到第一张图（「UI 地图开始奇怪跳转」），F256 `_cov_region_ok()` 再据此否决达标。



**修复（四处，全部只加约束，算法/阈值一行未动）**：

- `fly_sweep.py::_live_region()`：新增任务区护栏。`REGION_CODE` 已明确且视觉报的图与之冲突时**不跟随视觉**，改按任务区返回，并打「⚠ [跨图告警] 视觉定位报 X，但本任务在 Y → 脱困/传送按任务区走」。`REGION_CODE` 为空（无任务上下文）时保持原视觉优先，F223 事故场景（补扫区已由 `gap_sweep` 写入 `REGION_CODE`）不受影响。来源串新增 `REGION_CODE` 便于查账。

- `gap_sweep.py::run_plan()`：拿到 `--region` 后设 `F.REGION_CODE = region`（顺带治 `_cur_region()` 恒 xysg），并按 `F.region_map.REGION_GROUPS.get(region)` 调 `load_regions(group=...)` 只装本图轮廓；`:627` 处 `find_region(st["x"], st["y"], region, _regs)` 显式传区域。异常仍回退 `_regs=None`，不阻断。

- `fill_sweep.py`：dry-run 与正式补扫两处都改成同口径——`load_regions(group=REGION_GROUPS[a.region])` + `find_region(..., a.region, regions)`。

- `locate_source.py::_read_mapcore()`：有活任务（`run_region()` 有效）时先按任务区 `read_frame(..., region=_task)` 收窄搜索；收到别的区或收不到 → 再全区兜底一次（跨图/刚传送过图的场景照旧能定位）。`mapcore_locate.read_frame` 内部算法、投票阈值、loose/low_conf 规则均未改。

- `助手界面.pyw::_loc_apply()`：新增 `_task_region_live()`（读 `temp/run_region.json` 真值）。定位报图与任务区冲突时**只拦「切画布」这一个动作**（`reg=None`，不触发 `_map_sync_region` 重载地图源），地图标签显示「⚠ 定位报 X，任务在 Y → 画布不切（防跨图误跳）」；**定位数值一律不动**，定位显示链路照旧。



**红线**：

`wgrab.py` / `mapcore_locate.py`（算法与阈值）/ `minimap_bound.py` / `region_map.py`（只被调用方传参，自身未改）/ `embed_map.fraction_detail()` / 切图判据 `_cov_reach()` / 闪光链 / `boss_guard.py` / `boss_escape.py` —— **一行未动**。



**验证**：

- `py_compile` OK：`fly_sweep.py`、`gap_sweep.py`、`fill_sweep.py`、`locate_source.py`、`助手界面.pyw`。

- `check_funcs.py`：**全命中 241 / MISS 0**。

- `selfcheck.py`：**PASS 5 / WARN 2 / FAIL 0**（`output\自检报告_20261215_035017.md` 之后的复跑报告）。

- 备份：`fly_sweep.py.bak_20261215_f285`、`gap_sweep.py.bak_20261215_f285`、`fill_sweep.py.bak_20261215_f285`、`助手界面.pyw.bak_20261215_f285`（`locate_source.py` 备份见 `backup` 目录同名规则）。



**未做（需真机验收，下一轮）**：

- 重启 UI + 重跑 fls 一键扫荡，确认：① 脱困日志不再出现 `zone=xysg（来源 _cur_region）`、不再出现「[跨区] 已进 xysg 区域图」；② 画布不再跳到第一张图；③ fls 覆盖率能从 66% 往上推进到 `cov_goal`。

- 若仍被误传送，下一步在 `tp_teleport._ensure_zone()` 加「目标 zone 与任务区不一致则拒绝跨区」硬闸（本轮故意没加，避免误伤正常跨图切图）。



## 2026-12-14 20:3x BOSS 避战/脱战优先级判定（F284）



**触发**：老板 2026-12-14：「索引，完成 BOSS 避战，脱战相关优先级判定，完后打开 UI 助手界面，继续一件扫荡。」



**索引（改前，先查再动）**：

- `feat_index.py` 查「领地 / 已进入 / 警告 / 红字 / 血条 / 战斗」→ 只命中 F168（BOSS 区域防守）、F170（金色世界 BOSS 强避让、金红圈禁降）、F182（`boss_zones.py` 产出清单）。

- 进入代码核对：F168/F170 只做**事前**绕行 + 抬升（`boss_guard.gold_turn/red_turn`）、F262 只做圈内实时抬升记账（`boss_watch_inflight`）、F264 只处理「区域滞留传送脱困」（`area_lag_guard`）。

- **结论：全项目没有任何「已经进了领地 / 已经在战斗里」的判据**。所以 BOSS 一开打就锁死：飞不进、绕不开、扫图停摆，只能等人工急停。这是空白项，编号接 F283 → **F284**。



**判据标定（只用已有样本，不新采帧）**：

- P0 顶部血条：`boss_warn3` 的 60 张 `HP_*.png`。真机 1600×900 实测红条在 **y 78..84**、左端固定 **x≈543..546（0.339w）**，游程随攻击递减（利牙虎 170px / 雷冠牦 118→82px）。

  - 早期失败尝试：整图找最长红色游程 → 负样本 12/130 误报（drift/grid/blocks 的红色物体）；「同左端聚类」按游程长度卡 → 正样本只召回 29/60（血条上下边缘抗锯齿让同一血条各行游程 80~118px 不等，被当成不同物体）。

  - 最终判据：`r>105 & r-g>32 & r-b>32` 掩膜 + 16:9 客户区（AR 1.72~1.82）+ y 0.078~0.102 条带 + **同起点连续 ≥2 行**（只按 x 起点聚类，不按游程长度）+ 左端 0.325~0.362 宽 + 游程 0.010~0.145 宽。

  - 结果：**战斗帧 60/60 命中；负样本（其它帧 130 + 领地内 150）0 误报。**

- P1 领地白字：`temp/_warn_tpl.png`（26×224），ROI 0.4313~0.5713 / 0.1300~0.1589（= 客户区 x 690..914 / y 117..143），`TM_CCOEFF_NORMED`。

  - 阈值从历史 0.88 降到 **0.78**：实测正样本最低 0.807（`00450_193439` / `00635_193553` / `00858_193723` / `00870_193728` / `01232_194404` 五帧是警告文字淡入淡出过渡帧），负样本最高只有 0.164 —— 两者之间隔着 0.64 的空档，0.78 既兜住过渡帧又不可能误报。

  - 结果：**领地内 1800/1800 命中；负样本 0 误报。**



**改动**：

- 新增 `fly_sweep/boss_escape.py`（F284 全部逻辑）：`ON/TICK_SEC/COOLDOWN/MAX_ESCAPE`、`WARN_ROI/WARN_MIN/WARN_N/WARN_LIFT_SEC/LIFT_COOLDOWN/LIFT_MAX`、`HP_*` 常量，`_env_f/_env_on` 支持环境变量回退；`warn_score()`、`battle_hp()`、`probe()`、`tick()`、`reset()`、`stats()`、`selftest()`、`set_logger()`。

  - 模板/样本一律走 `np.fromfile + cv2.imdecode`（中文路径下 `cv2.imread` 直接返回 None）。

- `fly_sweep.py`：import 区新增 `import boss_escape`（try/except，失败降级为 `None` = 旧行为）。

- `fly_sweep.py`：推进主循环在 `area_lag_guard()` 之后接 F284 —— `tick(self, cur, grab=lambda: _vis_frame(self.hwnd))`，返回 `"escape"` 就 `return True, gone, "BOSS 战斗/领地脱战传送"` 结束本段推进；抓帧复用既有 `_vis_frame`（`wgrab.capture_raw` 客户区，与视觉撞障同一帧源，不新增抓屏通道）。

- `fly_sweep.py::run()`：开头 `boss_escape.reset("新一轮扫图开始")`，传送逃离次数上限按「一轮扫图」重算。

- `FEATURES.md`：新增 F284 行 + 顶部最后更新。

- `CHANGELOG.md`：本条。



**优先级设计的理由（写清楚免得以后被当成 bug）**：

- **P0 血条 > P1 领地**。领地警告在领地内是**常驻**显示（warn4 1371 帧全命中），只说明「在领地内」，不代表已经开打；而顶部血条一旦出现就已经在战斗里，绕飞/抬升都无意义，只有传送能真正脱战。

- 反过来还没开打时（只在领地内）抬升 + 飞离成本最低，不该浪费传送机会（每次传送都会把扫图打回原点）。所以 P1 先抬升，持续 `BOSS_WARN_LIFT_SEC=8s` 仍未脱离才升级为传送。

- 刹车：传送 `COOLDOWN=40s` + 单轮 `MAX_ESCAPE=3`；抬升 `LIFT_COOLDOWN=2.5s` + 单次警告最多 3 下（老板红线：不连按）；冷却期内不传送但仍可抬升。



**自检**：

- `py_compile`：`boss_escape.py` OK、`fly_sweep.py` OK。

- `python boss_escape.py`：**4 组全 PASS**（战斗帧 60/60 且不误判领地；领地 1800/1800 且不误判血条；混合 270 帧只中 HP_ 那 60 帧；其它负样本 64 帧两级全 0）。

- `check_funcs.py`：**OK 241 / MISS 0**（F284 进台账，F283 行完好无损）。

- `selfcheck.py`：PASS 5 / WARN 2 / FAIL 0（WARN 为「疑似漏记」与「重复实现」两项历史提示，跑完本条登记后漏记项已消）。

- 备份：`fly_sweep.py.bak_20261214_f284`、`FEATURES.md.bak_20261214_f284`、`CHANGELOG.md.bak_20261214_f284`。



**明确没动**：`boss_guard.py` 的绕行/抬升判据、定位链（`wgrab.py` / `locate_source.py` / `minimap_bound.py` / `region_map.py`）、闪光链、覆盖率口径（F281/F282/F283 全部保留）。



**待真机验收**：本轮只做判据 + 接入，实际「扫图中途撞进 BOSS 领地会不会自动脱战」要看下一轮一键扫荡日志里的 `F284` 行（`【P1 抬升脱离】` / `【P0 传送逃离】` / `传送逃离成功，脱战完成`）。



---

## 2026-12-14 11:3x 门覆盖判断与切图解耦 + 传送点画布坐标 y 轴翻转（F282）



**触发**：老板 2026-12-14 两句话：

1. 「切图前提改成『当天传送过本图所有传送点 + 每门附近扫一圈』—— **这不是切图条件，而是附加判断**；当天传送过本图所有传送点这个要求是为了扫图覆盖率，每门附近扫一圈则不是硬性条件；在自然一键扫图下，必然会传送完所有传送点，并且在传送门附近扫一圈。所以，都不是切图的条件，而是判断，**甚至简单点，当前地图上的传送门是否全被扫图覆盖？**」

2. 「修改时记得不要触发之前的错误，把定位系统又搞坏了。」



即：上一轮方案里把「巡回所有门 + 每门扫一圈」写成切图前提，方向错了。切图判据只能有一条 —— 界面 `cov_goal`（红线内覆盖率）；门覆盖的作用只是回答「这张图还有哪几片是真的没去过」，顺带决定「还值不值得再传一次」，绝不决定换不换图。



**取证（只读）**：

- `_tp_runxy()` 旧版直接返回 `tp_truth` 的 `(lng, lat)`；但 `gap_sweep.py` 注释明写「世界坐标唯一口径：世界 x = lng，世界 y = 8192 - lat（别直接拿 lat 比 y）」，`tour_route.py` 构建 `tps` 用 `(name, lng, 8192-lat)`，`embed_map.py` 星彩点也是 `y = 8192 - lat`。**全项目只有 `fly_sweep._tp_runxy()` 没翻转**。

- 真机落地日志对拍（`fly_sweep_20261214_073102.log` / `_094206.log`）：狼嚎平原落地 `(3194,6312)`，新口径 `(3166,6276)`；残迹深涧 `(3992,6262)` vs `(3979,6230)`；幽湾白陵 `(3858,1038)` vs `(3866,1065)`；沐风小径 `(4408,5212)` vs `(4456,5230)`。旧口径 `(lng,lat)` 与真机差 2000~6000 画布 → 每个门的辖区判断都发生在 y 轴翻折后的**镜像假位置**，已扫完的门被判成 0%，于是反复把人送回错误点：这正是「70% 卡住、狼嚎平原 ↔ 帝那图姆来回传」的机器层原因。

- 门覆盖真值（只读探针 `temp\f282_selfcheck.py`）：翻转后 xysg 门覆盖 **2/12**（帝那图姆 16.3%、倚风林地 17.0%、风障山坞 18.6%、迹影崖谷 20.8%、幽湾白陵 28.4%…沐风小径 66.0%、灰石遗迹 65.9%），fls **0/12**（几乎没扫过）。数值低是 `records/sweep_*.json` 只记了局部轨迹，属真实状态，不是口径 bug。

- 顺带否掉一个诱人的改动：辖区圆内落在红线内的比例 xysg **99.6%** / fls **91.5%**，所以「给 `_hood_covs()` 叠红线掩膜」收益不到 2 个百分点，却会动摇 `block_teleport` 既有判据 —— 不做。



**改动**：

- `fly_sweep.py`：新增 `TP_CANVAS_SIDE = 8192.0`、`TP_XY_FLIP = True`、`GATE_COV_DONE = 0.60`、`_tp_xy_flip_on()`（认 `FLY_TP_FLIP=0/false/no/off` 回退旧口径）；`_tp_runxy(t, side=None)` 改为返回 `(x, side-y)`，`world` 兜底不动。

- `fly_sweep.py`：新增 `gate_coverage(grp, rmap=None, covs=None, done=None, write=True)` —— 与 `block_teleport` 同源口径（`_tp_hood_rmap` + `_hood_covs`），返回 `{region,total,covered,missing,detail,done,ts,flip}`，`missing` 为低于 60% 的门；`_gate_cover_write()` 60s 节流写 `marks/gate_cover_<区域>.json`；`_gate_cover_line()` 生成一行「门覆盖判断：N/M 个传送门辖区已被扫图覆盖（≥60%）｜未覆盖：…」。

- `fly_sweep.py::block_teleport()`：删掉 `_pool = _under or _cand` 兜底（所有辖区都 ≥45% 时会退化成「最近辖区」，已扫完还来回传），改为只选 `missing` 集合里的门；`missing` 为空 → `return False, None` + 日志「全部门辖区都已被扫图覆盖 → 没有值得再去的门，不传送，原地拉网补缝」；日志「待扫辖区 N 个」改「未覆盖门 N 个」。

- `助手界面.pyw`：新增只读 `_gate_cover(reg, max_age=300)` / `_gate_cover_txt(reg, brief=False)`（读 json，校验 region/ts/total，异常返回 `None` 不显示）；`_sweep_gate()` docstring 重写为老板口径，三处说明只追加门覆盖后缀（`ok` 返回值不受影响）；`_after_gate()` 日志改「覆盖率未达标 → 按缺口补扫第 N/M 轮（★F282：切图判据只有红线内覆盖率；门覆盖只是附加判断）」；状态栏追加「门 N/M」。

- `FEATURES.md`：新增 F282 行 + 顶部最后更新。



**自检**：

- `py_compile`：`fly_sweep.py` OK、`助手界面.pyw` OK。

- `temp\f282_selfcheck.py`：**PASS 23 / FAIL 0** —— 全门 `_tp_runxy()` 必须等于 `(lng, 8192-lat)`；`FLY_TP_FLIP=0` 能回到 `y=lat`；`gate_coverage("xysg").total == 12` 且 `covered + |missing| == total`；全部辖区 ≥ 阈值时 `missing` 必须为空（对应 `block_teleport` 不再空转）；落盘字段齐全；`fraction_detail().valid` 仍 `0.7072`（F281 口径没被碰）；`wgrab.py`/`locate_source.py`/`minimap_bound.py`/`region_map.py` 的 mtime 早于本次备份目录（定位链一个字节没动）；源码级断言「`_under or _cand` 已从代码行消失」「界面不再出现『不扫干净不切图』」。

- 备份：`backup\F282_20261214_105654\`（`fly_sweep.py` / `助手界面.pyw` 原件）。



**未验证（待真机）**：翻转后的门辖区选择是否让「狼嚎平原 ↔ 帝那图姆」空转消失、70% 之后能否真正推进到 `cov_goal=90`；UI 状态栏「门 N/M」是否随扫图上升。



## 2026-12-14 07:25 覆盖率口径收口「红线内 − 中心禁飞圈」（F281，老板选方案 B）



**触发**：老板「B 红线内−禁飞」「昨天测试的时候，扫图剩余一部分就切图了，这不太好」「改完你正好进行测试一件扫荡功能，最好能完整扫完整个图，仅剩少量未覆盖地区」。



**取证（只读探针 `temp\cov_scope_probe.py`）**：

- 旧分母：xysg `257944`（整图 262144 − 中心禁飞圈 4200）、fls `262144`。

- 红线内格数：xysg `105212`（40.14%）、fls `99670`（38.02%）→ 红线外永远飞不到 xysg `156932`（59.9%）/ fls `162474`（62.0%）。

- 旧口径天花板：xysg `69.4%` / fls `63.8%` —— `cov_goal=70` 物理不可达，闸门只能走「不达标 → 切图」。

- 四口径实测：A（现状）xysg 1.88% / fls 5.68%；**B（红线内−禁飞）xysg 4.80% / fls 14.38%**；C（距界>45m）5.46% / 16.50%；D（playable∩红线内）4.82% / 14.39%。

- fls 有 `550` 格黄层落在红线外、xysg 为 0 → 改 B 后分子自动剔除。

- 切图真凶：`_after_gate()` 里 `if tries < 1:` 硬编码只补扫 1 轮，补扫一轮仍不达标就 `记入缺口 → 切下一张图`。



**改动**：

- `embed_map.py`：新增 `_BOUND_CELL_CACHE` + `bound_cells(region, side, cell=16, min_m=0.0)`，复用 `map_bound.get(region).dist`（1024²，1 格=8 map 单位，正=红线内）生成红线内掩码；同尺寸直用 / 整数倍块均值下采样 / 非整数倍格心双线性采样；拿不到距离场返回 `None`。

- `embed_map.py`：新增 `BOUND_MIN_M_DEFAULT = 0.0` + `cov_bound_min_m()`，读 `FLY_COV_BOUND_MIN_M`（45 = C 方案），`FLY_COV_BOUND=0/false/off/no` 返回 `None` 关闭收口。

- `embed_map.py::fraction_detail()`：`dom = bound & ~nofly`；`whole = 已涂∩dom / |dom|`、`valid = 已涂∩有效区∩dom / |有效区∩dom|`；新增 `valid_nofly/whole_nofly/bound/den/playable_red` 诊断字段，老 `valid_raw/whole_raw` 保留；文档字符串重写。

- `助手界面.pyw`：新增 `self.gate_retry_max = 2`；`_after_gate()` 由 `tries < 1` 改 `tries < gate_retry_max`，日志改「未达标 → 按缺口补扫第 N/M 轮，再判（F281：不扫干净不切图）」，补满后「已补扫 M 轮仍未达标 → 记入缺口，继续下一张图（不收队）」；`_load_cfg/_save_cfg` 读写 `gate_retry`；闸门文案「整图覆盖率 ≥」→「红线内覆盖率 ≥」；状态栏「覆盖 X 有效区｜黄区 Y 整图」→「覆盖 X 红线内｜整图 Y 红线内」。

- `界面配置.json`：`cov_goal` `60 → 90`，新增 `gate_retry: "2"`。



**自检**：

- `py_compile` `embed_map.py` / `助手界面.pyw` 均返回 0。

- `temp\f281_selfcheck.py`：PASS 15 / FAIL 0 / WARN 2；红线内格数与 `map_bound.dist_at` 抽样一致（xysg 1/1024、fls 2/1024 不一致，均低于阈值）；关 `FLY_COV_BOUND` 后 `valid` 精确回落到 `valid_nofly`；`0 <= valid/whole <= 1`、`playable_red <= den` 全通过。

- `check_funcs.py`：OK 238 / MISS 0（F231 老锚点文字随文案消失，已把锚点从 `有效区｜黄区` 改为 `红线内`）。



**未动红线**：飞行安全链、`_hood_covs()` / `BLOCK_TP_COV_GOAL=0.45` 辖区口径、F280 定位/闪光链路均未触碰。



**待真机验收**：`cov_goal=90` 下 fls 单图一键扫荡能否完整扫完（目标仅剩少量未覆盖），以及补扫 2 轮的实际耗时。



## 2026-12-14 06:0x UI 地图定位「不实时」第二根因：界面跟随复用它人刚抓的帧（F278）



**触发**：老板「你这次更新的没以前好用，不会实时更新，只在 UI 地图界面出现一个代表玩家的指针就不会动了」→「索引、查看过往备份、查看之前版本的代码、分析，在保持闪光 UI 抓捕精确率的情况下修复它」。



**取证（只读）**：

- `wgrab._LOCK` 由三方共用：fly_sweep 主循环、F257 现场闪光探测、界面跟随。界面每拍自己抢锁，最坏等 6.0s（`LOCAL_UI_LOCK_WAIT`）+ 1~2.7s 匹配。

- `temp\f278_timing.txt`：UI 跟随 `#0 1972ms / #1 106ms / #2 68ms`，主循环 `124/108/100ms` —— 首拍那 1.9s 全在等别人的锁。

- `wgrab` 只有 GDI 资源缓存 `_CACHE`，没有任何**图像帧**缓存：谁要一帧都得重新 PrintWindow 并抢同一把锁。

- 暗路：`read_local()` 里 `rect = win_lock.client_rect(); if not rect: return None`，`client_rect()` 读的是 `win_lock` 单例的 `self.hwnd`，外部传了 `hwnd` 也没用 → 单例没 lock 过窗口时**定位链路在抓帧前整拍返回 None**（`temp\f278_gate.txt`、`temp\f278_probe.txt` 复现）。



**改动**：

- `wgrab.py`：新增 `_LAST_FRAME = {"ts","hwnd","frame"}`，`capture()` 成功即登记；新增 `share_frame(hwnd=0, max_age=0.8)`（只读返回副本、hwnd 不符或帧龄超限返回 None、命中计 `_STATS["share_hit"]`）与 `share_age(hwnd=0)`。共享帧**永不抢锁、永不抓帧**。

- `locate_source.py`：新增 `LOC_SHARE_MAX_AGE = 0.8`；`read_local()` 在 `loose=True` 时先取共享帧，取不到才走 F277 的等锁抓帧兜底；`client_rect()` 缺失改为 `client_scale = (cw or frame.shape[1]) / 1600.0` 用帧宽兜底，不再整拍报废。



**精度红线（未动）**：`loose=False` 分支**绝不吃共享帧**（自检 strict 抓帧 +1 / share_hit 0）；`accept()` 三通道阈值、`DD_STRUCT_ON/S_DD/DD_MIN_LEN/DD_ROW_LO/DD_ROW_HI`、`STRONG_SCORE/MARGIN`、`GLOBAL_SCORE/MARGIN`、`TEMPORAL_SCORE/MARGIN`、`CANDIDATE_MARGIN`、`CROSS_SCALE_PX` 全部原值。



**验证**：

- `py_compile`（`wgrab.py` / `locate_source.py` / `助手界面.pyw`）OK。

- `temp\f278_selfcheck.py` → **PASS 16 / FAIL 0**：无帧 None、抓帧后 age=0.001、hwnd 不符 None、帧龄超限 None、返回副本不污染、loose 走共享帧且抓帧 +0 / share_hit=1、strict 必须自己抓帧、`LOC_SHARE_MAX_AGE` 与 `share_frame` 调用点存在、`capture` 登记共享帧、闪光门限未改。

- `temp\f278_timing.txt`：UI 跟随 1972 → 106 → 68ms；主循环 124/108/100ms 不变。

- `temp\f278_gate.txt` / `temp\f278_probe.txt`：当前游戏在宝箱结算画面（`minimap_visible=False`），mapcore 全门限正确拒绝（`eligible/strong/temporal_peak/candidate_peak` 全 False，`verify_search -> None`）。



**未做 / 待验收**：当前 UI 进程仍是旧代码，必须重启助手界面；真机验收条件＝游戏前台、可定位的 3D 世界画面，观察状态栏是否 1~2s 一跳、断流时是否显示「坐标 Ns 前·定位未跟上」。



**备份**：`backup\F278_20261214_052630`、`fly_sweep\backup\F278_20261214_052630`（`wgrab.py` / `locate_source.py`）。



## 2026-12-14 03:1x UI 地图定位刷新永久停摆根治（F275）



**触发**：老板「UI 定位刷新停摆」→ 看方案后回「改」。



**取证（只读）**：

- 独立探针（pid 150660）同一时刻定位正常：`x≈954~956 y=6674 heading≈78~82 region=fls map_name=弗利斯城邦 score≈0.92~0.925`，`status_text()` 为「定位 本地视觉（0s 前出坐标）」；UI 进程（pid 39300）状态行仍是「待出坐标 / 过 411 帧 / 中411」。

- `temp\live_pos.json` 的 mtime 停在 02:48:26，采样 3 次不变，写入 pid 是探针而不是 UI。

- `ui_compare.py`：UI 窗口 12s 差异像素 **0（0.0000%）**；`ui_long_compare.py`：40s 输出 **STATIC**。

- UI 进程 27 个线程全 `Wait UserRequest`，10s 窗口内 CPU 增量极小、增量 >50ms 的线程仅 4 个 —— 不是忙，是停。



**根因**：

1. `助手界面.pyw:2692 _loc_refresh()` 只判 `_loc_th.is_alive()`；线程卡住但没死 → 永远 return，刷新链自我锁死。

2. `wgrab.py:43 _LOCK = threading.Lock()` 无超时 acquire，三方共用（定位 / F257 现场闪光 / 主循环），一方卡在 PrintWindow 就全体排队。

3. `locate_source.py:250-252 read_local()` 在抓帧前推进 `_LAST_LOCAL`，失败也占掉 1.5s 节流门，两个消费者互相顶掉。



**改动**：

- `助手界面.pyw`：新增 `LOC_TH_STALE_S = 20.0`；`_loc_refresh()` 发现线程存活超上限即 `self._loc_th = None` 重开，并向日志页签打一行「# 定位线程已存活 Ns（>20s 上限），判卡死并重开」；新建线程处记录 `self._loc_th_started`。

- `wgrab.py`：新增 `LOCK_TIMEOUT = 3.0`；`_capture()` 由 `with _LOCK:` 改为 `acquire(timeout=LOCK_TIMEOUT)` + `try/finally` 释放；超时分支返回 `meta.reason`「抓帧锁等待超时 3.0s」并累计 `_STATS["fail_lockbusy"]`。`capture_raw/capture/grab` 签名一字未改。

- `locate_source.py`：新增 `LOCAL_RETRY_INTERVAL = 0.8` 与 `_LAST_TRY`；`_LAST_LOCAL` 语义改为「最近一次成功」；mapcore 与 SIFT 两条成功分支各自推进 `_LAST_LOCAL`。`read_local` 失败仍返回 None（主循环判丢失的契约不变）。



**验证**：

- `py_compile` 三个文件 OK（Python 3.11.8，`J:\GAL\APbetterMap-src\.venv\Scripts\python.exe`）。

- 离线自检 `temp\f275_selfcheck.py` → `temp\f275_selfcheck.txt`：锁被占 5s 时 `capture_raw` **3.00s** 返回 `reason=抓帧锁等待超时 3.0s`、`fail_lockbusy=1`；锁释放后再抓正常（reason=窗口句柄无效，走正常路径）；失败不推进 `_LAST_LOCAL`（保持 0.0）、隔 1.0s 允许重试、隔 0.1s 被限速、成功门置 now 后 1.0s 内直接挡；UI 侧 4 项源码核对全 True。**全部 PASS**。

- `check_funcs.py`：OK 232 / MISS 0；`selfcheck.py`：PASS 5 / WARN 2 / FAIL 0（WARN 为既有「漏记体检 / 重复实现」，非本次引入），报告 `output\自检报告_20261214_031047.md`。



**未做**：真机实测（本次未启动游戏窗口，需在前台且有圆形小地图的 3D 画面下确认「判卡死并重开」出现并恢复出坐标）；未触碰视觉算法、禁飞区与覆盖率口径。



**备份**：`fly_sweep\backup\F275_20261214_030852\`（含 `wgrab.py` / `locate_source.py` / `助手界面.pyw`）。



## 2026-12-13 09:4x 星彩图标吸附到官方闪光调查点：治错点位与三点分裂（F270）



**触发**：老板「1477,3142 那个闪光点是错的，当初是那种闪光识别路径登记的」「帝那图姆传送点发现闪光为什么没有标记，是标记合并范围太大还是？」「狼嚎平原有三个闪光点，实际上是一个，能优化这个吗？」



**取证（只读）**：

- `sparkle_live.jsonl` 共 82 行，`tag` **全部是 `ui`**；含 `{"t":"2026-12-13 04:06:39","x":1476.7,"y":3142.2,"region":"xysg","tag":"ui","score":0.877}`。即 `1477,3142` 是**助手 UI 现场图像识别**写入的，不是 `fly` 轨迹、不是 `watch`，更不是 map 侧代码。

- `sparkle_log.jsonl` 59 条为 `watch:2 / fly:57`；`sparkle_tracks.jsonl` 266 条全 `fly`。

- `APbetterMap-src/bsm/sparkle.py` 只读取 jsonl 画点，**没有**模板匹配/HSV/图像识别；`CATEGORY="闪光"` 仅是 POI 分类名。

- 帝那图姆附近 live 点 `(2458,2316)` 记录日为 2026-12-10，`day_only=True` 按 04:00 日界不显示；即便勾「星彩含历史」，也会被 100m 合并进更早的 track 点 `(2302,2274)` 约 41m。

- 狼嚎平原多点相距 136~228m，显示层 100m 合并 + `CLUSTER_PX=30` 屏幕簇仍会分裂成多个图标，底层记录没删。



**根因**：三源记的都是**识别当时玩家站位的坐标**，闪光本身只出现在官方「闪光调查点」上；站位误差 → 同一调查点被写成多条相距几十上百米的记录 → 合并拆成多个图标，也产生 `1477,3142` 这类明显错的点位。



**改动（`fly_sweep/embed_map.py`）**：

1. 新增 `SPARKLE_ANCHOR_M=150.0`、`SPARKLE_ANCHOR_PX = SPARKLE_ANCHOR_M / M_PER_UNIT`、开关 `SPARKLE_ANCHOR_ON`（环境变量 `FLY_SPARKLE_ANCHOR=0` 回退原行为）。

2. 新增 `_SP_ANCHOR_CACHE` / `_sparkle_anchor_points(region)` / `sparkle_anchor(region,x,y)`：从 `POIIndex.load(reg)` 取 `category in POI_GUARD_EXEMPT_CATS`（即「闪光调查点」），返回最近点 `(ax,ay,name,distance_m)`；>150m 返回 None；异常按未锚定处理，绝不让星彩链路整轮报废。

3. `sparkle_canvas_points()` 三源（log / track / live）在合并与 POI 保护**之前**先吸附；`sparkle_all_points()`（原始点，供清片）保持原坐标不动。

4. `_sparkle_piece_records()` 默认清片半径 `max(MERGE_RADIUS_PX, SPARKLE_ANCHOR_PX)`：图标画在调查点上，点它仍能清掉当初记在百米外的那条记录。

5. **只改显示层**：`output/temp/marks/sparkle_*.jsonl` 原始坐标一条不改，随时可回退。



**实测**：live 82 条中 76 条可吸附（中位 93.9m、P90 132.9m、max 142.4m，6 条 >150m 保留原坐标）；xysg 含历史图标 48→41；今日（2026-12-13）狼嚎平原图标由 3 个收敛为 1 个 `(1902.1,2963.2)`；`1476.7,3142.2` 吸附到 141m 外的闪光调查点 `(1902.1,2963.2)`。



**校验**：`py_compile` OK；`check_funcs.py` 全命中；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0。

**未验证**：未上真机；吸附半径 150m 与「闪光只在调查点」这一前提仍以老板现场观察为准，若发现真实闪光不在调查点上，`FLY_SPARKLE_ANCHOR=0` 即可整体回退。



## 2026-12-13 09:3x 闪光警报音改走音响：不是手机在响，是 PC 方波 Beep（F269）



**触发**：老板「闪光发现后，怎么感觉是我的手机在发出闪光警报音效，而不是音响？查一下，免得这块出问题。」



**核查**：全项目只有一条提示音出口——`sparkle_watch.py` 调 `sparkle_judge.beep(strong=score>=0.93)`；旧实现 `winsound.Beep(1200,110)` / `Beep(1600,150)`。`winsound.Beep` 是 **Windows PC 侧方波蜂鸣**，音色接近手机提示音，但确实由电脑发声、且**不经过音响输出通道**；同时它同步阻塞探针线程 110~260ms。系统音频设备（NVIDIA Virtual Audio Device / NVIDIA High Definition Audio / Realtek High Definition Audio）状态均 OK。



**改动（`fly_sweep/sparkle_judge.py`）**：

1. 新增 `SPARKLE_ALERT_MODE = "audio"`（默认）：`winsound.PlaySound(..., SND_ASYNC | SND_NODEFAULT)` 走系统默认音频设备（音响）；支持 `fly_sweep/assets/sparkle_alert.wav` 自定义音色；强命中播两次、弱命中一次。

2. 保留 `SPARKLE_ALERT_MODE="speaker"` 一键回到原 Beep；异常兜底 `ctypes.windll.kernel32.Beep(1400,150)` 防哑。



**验证**：实调 `mode=audio wav_exists=False`，强命中 19.2ms、弱命中 0.0ms——异步播放，不再卡探针线程。



## 2026-12-13 09:2x 传送切图 BUG：假切区域图导致目标图永不达标（F268）



**触发**：老板「传送切图出现问题，修复这个 BUG。现在地图覆盖率超过设定的 40%，理论上修复完成后，启动会自动切图。」



**病灶（日志取证 `界面日志_20261213_083249.txt`）**：`homegate switch fls` 经世界地图选 fls 横幅并确认 `[进图] 已确认 fls`，随后按 M 回 3D，脚本按返回码 0 认为切图成功——但**这一步只切了区域图，角色没真传送**。之后 fls 扫荡段 `mapsafe.ensure_map()` 拿到 SIFT 退化解（`sift_fls_失锁兜底_*` 缩放 s≈0），历史截图回放确认大地图打开但显示新芽山谷，`temp/live_pos.json` 仍是 xysg；前置传送归位反复失败并刷「大地图已开、配准不过 → 不按 M」；`MapSource("fls").fraction_detail()` 黄层恒 0.0%（对照 xysg 42.36%），F254 看门狗「fls 当前 0.0%，目标 40%」直到急停退出。



**改动**：

1. 新增 `fly_sweep/zone_switch.py`：只接受 `xysg/fls`，`tp_teleport.do_teleport(max_try=预算, zone=zone)` 真传送，再读 `temp/live_pos.json` 复核 `region/map_name`；已在目标图打「✔ 已在目标（落地复核 …）」，落到别图打警告交扫荡段前置传送继续校正，读不到归属图按「名册点名点到传送按钮并落地」放行，失败返回 1 阻止启动。

2. `助手界面.pyw::_stages()`：跨图命令 `homegate.py switch <reg>` → `zone_switch.py <reg>`。

3. 新增 `_cov_file_pct(reg)`（读 `fraction_detail()['valid']`，回退 `whole`，与 F254 同口径）；一键扫荡开扫前逐图判达标即剔除，打「★ F268-B … → 本图不再起飞，直接切下一张」；全部达标则收队，`start()` 里空队列打「# 队列为空：所有图开扫前就已达标」并 `_finish(0)`。



**校验**：`py_compile` OK；`check_funcs.py` 全命中；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0。备份：`fly_sweep/_backup_20261213_switchtrue`（`助手界面.pyw` / `tp_teleport.py` / `homegate.py`）。

**未验证**：本轮未再跑完整真机；预期真机日志应先出现 `✔ 已在目标（落地复核 …）`，再出现 F254「覆盖率达标」→ 切图。



## 2026-12-13 08:3x 学习碰撞否决权收紧：红线降权速度门槛 8.0→15.0（F266）



- 缘起：老板「那碰撞继续学习吧」。复盘发现碰撞学习只剩一条实效出口（红线降权），其余通道（视觉撞障、`collide_hits`、`danger_grid`）无真机样本或无消费点。

- 病灶：`BOUND_VIS_VETO_SPD=8.0` 门槛过低，12-12 单夜 45 次降权里有 6 次实测只有 10.2~13.0 m/s，属贴墙低速仍被当「在飞」放行。

- 改动：门槛 `15.0`；速度不足分支补节流日志，现场可区分「视觉报遮挡」与「速度不够」。

- 校验：`py_compile` OK；`check_funcs.py` OK 227/0；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0。

- 真机：08:33~08:55 一键扫荡（`界面日志_20261213_083249.txt`）验证通过——「不降权」18 次全为 0~4.3 m/s 低速，同时在飞样本（35.2 m/s）仍正常降权；暴露上限盲区（495.1 m/s 瞬移样本被判在飞），F267 候选。

- 未验证：未上真机；回填 `escaped`/`lift_result`、`danger_grid` 接入决策仍待办。



## 2026-12-13 08:2x 低空抬升脱障改分级：S 后退 + 递增抬升高度（F265）



**触发**：老板「1.索引，抬升脱障加个分级，依次S后退，递增升级高度。2.回顾历史，增加的碰撞学习有效果吗？」



**取证（只读）**：`temp/f263_live_20261213_075848.log`

- `08:00:41 / 08:01:0x / 08:01:4x / 08:02:0x / 08:02:4x / 08:03:20 / 08:04:19`：低空受阻「抬升脱障」共 17 次、7 轮循环，每轮都是同一套「2 连抬升 + 边升边进 1.4s」。

- `08:03:29 ⏱ 原地停滞 23s（累计位移 0.0m）`：四级动作完全一致，撞的是同一处障碍面，净位移 0。

- 结论：`BLOCK_LIFT_MAX=4` 只用来「数到 4 交脱困」，分级没有对应不同动作强度。



**改动（`fly_sweep.py`）**：

1. 新增常量 `BLOCK_ESC_LEVELS=4`、`BLOCK_ESC_BACK_M=(0,22,40,65)`、`BLOCK_ESC_ROUNDS=(2,3,4,5)`、`BLOCK_ESC_PUSH_SEC=(1.4,1.8,2.2,2.6)`、`BLOCK_ESC_HIGH_WIN=(15,22,30,38)`、`BLOCK_ESC_BACK_BOUND_M=45.0`、`BLOCK_ESC_DEBT_GUARD=0.80`。

2. 新增 `Pilot.block_escape_staged(spd, gone, tag)`：`key_up(W)` → `_hold(S, hold_for(后退米数))` → `press_lift(级数对应连击)` → `_lift_push(级数对应秒数)` → 置高飞窗口/冷却/停滞时间，返回 `(级数, 说明)`。

3. 低空受阻分支（`mm_scan_run` 约 6560 行）改为调用该方法；异常时退回原地 `press_lift(BLOCK_LIFT_ROUNDS)`，日志改打「→ 分级脱障 L%d/4 …（第%d/%d次）」。

4. 护栏：距红线 <45m 不后退只抬升；抬升欠账 ≥9.6s 时本级少抬 1 下。



**离线验证**：`temp/f265_stage_probe.py`（静态抽取常量 + 该方法源码，用桩对象重放，不动真键盘）

- L1 `key_up(W) → press_lift(2) → _lift_push(1.4)`，高飞 15s

- L2 `key_up(W) → _hold(S,0.65s) → press_lift(3) → _lift_push(1.8)`，高飞 22s

- L3 `_hold(S,1.18s) → press_lift(4) → _lift_push(2.2)`，高飞 30s

- L4 `_hold(S,1.91s) → press_lift(5) → _lift_push(2.6)`，高飞 38s

- 距红线 20m：L4 退化为「只抬不退」；欠账 10.0s：L4 降为抬 4 下；`_block_n=9` 仍钳在 L4。



**静态检查**：`py_compile` OK；`check_funcs.py` OK 225 / MISS 0；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0。



**未验证**：全部分级参数是首版口径，**未上真机**。慢坐骑下 `hold_for()` 2.60s 上限会把 L4 的 65m 压到 ≈52m。



**碰撞学习复盘（同轮结论）**：`collide_hits.json` 13 条全为 `kind=visual_stuck`、时间止于 2026-12-10 06:32，`escaped`/`lift_result` 全为 None；`danger_grid.json` 13 格 max count=1、无复学习；`fly_sweep.py` 无危险栅格消费点。真机侧它最高频的实效是「红线判贴界但学习碰撞无证据（视觉通道无遮挡）→ 红线降权为预警，改道继续飞」（12-12 大日志 45 次、f262 7 次）。游戏内障碍侧基本没被它接管，仍靠低空抬升 / 地形脱困 / 传送。



## 2026-12-13 07:3x BOSS 区不判定 + 分区传送失效（F262）



**触发**：老板「索引，检测下，进到BOSS区了，为什么没有判定。我要求的是以传送门为分区节点，扫荡完成一个区域后，用传送门传送下一个区域，正好可以校正镜头俯视等问题，这次就是俯冲冲入BOSS区域了」。



**取证（只读，未改数据）**：

- 真机日志 `界面日志_20261213_071353.txt`：07:15:34 起跑 → 07:18:24「接近首领 BOSS 圈（红·炎晶甲，距圈 238画布≈61m）」→ 07:19:43「🚩 分区传送：可用传送点不足 2 个（或本场无扫荡轨迹）→ 不传送，继续原地拉网」→ 07:20:01「红·钻山蜥 距圈 287画布≈74m」→ 07:20:41 F10 急停（返回码 3）。全轮**没有**「进入主线/首领 BOSS 区」，也**没有**任何一次「分区分段传送」。

- 读码：`danger_near()` 唯一调用点在段起；`GOLD_LIFT_AHEAD/GOLD_NO_DESC_PAD/DANGER_R` 注释为米却与画布差直接比较；`block_teleport()` 把 `_reloc_region()` 的 dict 当区域组喂 `_hood_covs()`。



**改动**：

- `_cv(m, region=None)`：米→画布统一换算（`_m_per_px()`，兜底 `M_PER_PX=0.256348`）。

- `in_gold_zone()/gold_ahead()`：pad/ahead 先换算（120m→468画布、180m→702画布）。

- `danger_near()`：全程换算；`reach` 加 `NEAR_REACH_MAX_CV=260画布≈67m` 封顶；红圈用 `RED_NEAR_CV=280画布≈72m`（旧版等效距，不再乘 280m）。

- `boss_in_zone_now()`／`boss_watch_inflight()`：段中每 0.5s 实时判进/出圈、进圈打「🅱 进入…BOSS 区」、按冷却抬升一次、抬完恢复 W；`advance()` 主循环每拍调用。

- `no_descend()`：增补「实时圈内」闸门；半径文案改「画布≈米」。

- `block_teleport()`：修 dict/group 与 `tc-xxx` 反查；辖区半径改 `_tp_hood_rmap()` 逐门 Voronoi 半距（clamp 350/1400 画布）；换块目标改「最近且未扫完」。

- 新增常量：`RED_NEAR_CV`、`NEAR_REACH_MAX_CV`、`BLOCK_TP_HOOD_MIN_CV`、`BLOCK_TP_HOOD_MAX_CV`；`BLOCK_TP_HOOD_R` 降为兜底。



**离线验证（`temp\f262_selfcheck.py`）**：

- 单位：180m→702画布、120m→468画布。

- 逐门辖区半径 90~174m（12 门）。

- 覆盖率（`records\sweep_xysg.json` 4021 格）：新口径 迹影崖谷 55.8%✔、风障山坞 54.2%✔，旧口径 0 个过 45%。

- BOSS 判据：起点 `(3992,6262)` 只命中「红·炎晶甲 距边界 143画布≈37m」，不再误报巨刺凶鸟。

- `py_compile` OK；`selfcheck.py` PASS 5／WARN 2／FAIL 0（07:36:39 报告）。



**备份**：`_backup_20261213_bosswatch`（fly_sweep.py / FEATURES.md / CHANGELOG.md）。



**状态**：代码生效、离线验证通过；真机待起跑验收（观察「🅱 进入…BOSS 区」与「🚩 分区分段传送」是否按门出现）。



## 2026-12-13 05:0x 闪光图标「点一次只删 1 条」（F258）



**触发**：老板「闪光UI图标是每一步都登记在地图上，然后把半径100码以内的UI重叠为一个，现在我点击闪光UI，点已经捕捉，取消，但是只能删除1个，而不会删除重叠的其他图标」。



**现场（只读取证 `temp\sparkle_clear_probe.py`，未改任何数据）**：

- `game_day=2026-12-13`、`cell=20`（画布单位 ≈ **65.5m/格**）、`MERGE_RADIUS_M=100` → `MERGE_RADIUS_PX=327.68`。

- xysg `sparkle_canvas_points()` 合并后只剩 **2 个代表点**，三源原始记录 **12 条**；靶点 `(4906.0,5310.0)` 100m 内 **11 条**（已清 6 / 未清 5）—— 老板说的「删 1 个、剩下的不动」当场复现。fls 无数据。



**真因**：

1. `sparkle_canvas_points()` 为 F145「100m 合并为一个」在循环里 `continue`，同簇其余记录被**直接丢弃**，弹窗列的是合并后的代表点。

2. `_map_clear_one` → `embed_map.clear_point(px,py)` → `bsm.sparkle.mark_captured(x,y)` 只写**一个** state 格。

3. 该代表被过滤后，被丢弃的第 2 条当上新代表 → 图标不消失，观感即「只能删 1 个」。



**改**（`embed_map.py` + `助手界面.pyw`，判定语义一律不碰）：

- `embed_map.py` 新增 `sparkle_all_points(region, day_only)`：三源未合并原始记录，region 与 04:00 日界口径与 `sparkle_canvas_points()` 同源。

- 新增 `MapSource._sparkle_clear_day()` / `_sparkle_piece_records()` / `sparkle_piece_count()` / `clear_cluster(points)`：以代表点为片心、`MERGE_RADIUS_PX`（100m，与 F145 同一常量）为半径收集片内未捕捉记录，逐条 `mark_captured`，返回 `(n, 片心)`；日界跟随「星彩含历史」`sp_hist`。

- UI：弹窗标题「这簇闪光（N 个图标点）」，正文显示「背后共 X 条记录」，行内显示「这一片 N 条」，按钮 `已捕捉，清掉` → `清掉这一片`（改调 `clear_cluster`）；新增「清掉这一整簇（N 个图标 / X 条记录，只清这一簇）」`_map_clear_cluster`；状态栏回报清掉条数。

- 未动：100m 合并阈值（F145）、04:00 日界（F231）、POI/boss 保护圈（F238）、`cell=20`、AP 侧 `mapcore\bsm\sparkle.py`。仍不提供全图一键清空（〇F）。



**验证（离线，桩对象 `temp\sparkle_clear_verify.py`，**不写真 state**）**：

- 靶点该片未捕捉 5 条；旧口径清 1 个坐标后残留 **6~7 条**；新口径 `clear_cluster` 清 **5 条** → 残留 **0 条**，100m 外 1 条误清 **0 条**，拦截 `mark_captured` 5 次。结论 **PASS**。

- 三元组入参路径（`cluster["pts"]` 的 `(px,py,id)`，`temp\sparkle_clear_verify_triple.py`）：单点 count=1、整簇 count=6、`clear_cluster` 清 6 条 = 拦截 6 次、100m 外误清 0 → **PASS**。

- 首轮遗漏：`_sparkle_piece_records` / `clear_cluster` 里 `for px,py in points` 遇 `(px,py,id)` 会 `ValueError`（弹窗显示「背后共 0 条」、整簇按钮报错），已改 `p[0], p[1]` 同时兼容两种入参。

- `py_compile 助手界面.pyw` / `embed_map.py` 通过；`check_funcs.py` **OK 220 / MISS 0**；`selfcheck.py` **PASS 5 / WARN 2 / FAIL 0**（`output\自检报告_20261213_050557.md`）。

- 备份：`_backup_20261213_f258_闪光清簇\`（`embed_map.py` 68430B、`助手界面.pyw` 178107B）。



**待真机**：需重启 UI 后点一个星彩图标，确认整片消失且状态栏报「这 100 码内 N 条」；闪烁是否影响 `_live_worker` 采样另行观察。



## 2026-12-13 04:4x 现场闪光探测被「必须停在地图页」拦死（F257）



**触发**：老板「读取索引，现在有个更关键的，截取游戏当前截图，界面中有个这样的 ui，这事闪光，星彩的探测提示，最大距离是游戏的 100m，最初，脚本发现这个 UI 图标就会登记在扫图助手 UI 的地图中标记，现在，我在地图上看不到闪光标记了，你查询过滤记录，修复这个 bug」，附 `C:\Users\MSN\Downloads\闪光图标.jpg`（134×170）。



**现场（先证明识别层没坏）**：

- 老板附件与项目模板 `fly_sweep\assets\flash_icon_hd.png`（46×60）**同一枚紫粉蝴蝶结图标**（放大 6 倍比对：`temp\user_icon.png` vs `temp\tpl_hd.png`）。

- 实时抓帧 `sparkle_watch.grab()` → (900,1600,3)，`detect()` 命中 `(709,447,50,38,0.9685)`，另一次 `(519,587,50,38,0.965)`；命中区放大图 `temp\crop_hit.png` 里确认就是这枚图标。存 `temp\live_grab.png` / `temp\grab2.png`。

- `marks\sparkle_live.jsonl` 74 条，**末条 2026-12-13 04:27:10 (4910,5332) score=0.938**，之后一条不写；`sparkle_log.jsonl` 停在 12-04、`sparkle_tracks.jsonl` 停在 12-12（这两路只在 `fly_sweep` 飞行时写，挂 ALAS 时无采样源）。

- `embed_map` 实算：xysg 今日可画 **2 点** `(1476.7,3142.2)` / `(4720.0,5394.0)`、日界挡 329；fls 今日 0 / 挡 60。`temp\diag_render.py` 在 zoom 1 / 0.5 / 0.25 下 `shown=1 clusters=1 err=None` —— 绘制层也没坏。



**根因（三条，全在 UI 采样侧）**：



1. **采样闸要求停在地图页**：`_live_worker()` 循环开头 `if not self._map_visible(): stop.wait(2.0); continue`。老板停在「日志 / 开发备忘」页时整条现场探测空转 —— 04:27:10 那条正是他切走页签的最后一次写入。

2. **探测线程从没启动过**：`_map_tick()` 里 `self._live_start()` 写在 `if not vis: return` **之后**，`_live_on_tab()` 又只在切页时拉起。长期不进运行页 = 线程一辈子不启动。

3. **region 空串挂错图**：`reg = self._region_from_pos(...) or ""`，本地视觉定位常只给 `map_name`，空串进 live 后被 `sparkle_canvas_points()` 一律归 xysg —— 弗利斯城邦探到的点全挂到新芽山谷，fls 图永远不显示。



**改**（只动 `助手界面.pyw`，判定语义一律不碰）：

- 新增 `_live_allowed()`：采样闸只看「助手窗口有没有最小化」，托盘隐藏（withdrawn）仍采（抓的是游戏窗口，与被隐藏的助手无关）。

- `_map_tick()` 把 `_live_start()` 提到可见性判断之前 → 节拍常驻即线程常驻。

- region 缺失兜底 `_cur_reg`，不再写空串。

- 地图页不可见时**只写盘不重绘**，可见时照旧即时 `_map_schedule`。

- 04:00 日界（F231）、100m 圆形合并（F145）、POI/boss 保护圈（F238）全部原样保留。



**验证（离线 + 现场取帧，未重启 UI 上真机）**：`py_compile 助手界面.pyw` 通过；`check_funcs.py` 全部命中（OK 219 / MISS 0）；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0（两 WARN 为历史既有）。



**重启上真机（老板授权，2026-12-13 04:44~04:50）**：

- 04:44 先按授权 `taskkill /PID 48212 /T /F` 收掉旧壳 `62320`（子 `120604`）→ 用 `J:\GAL\APbetterMap-src\.venv\Scripts\pythonw.exe` 起新实例；04:46 带 `MARVIS_UI_PROBE` 再起一次（壳 `135112` / 真 UI `88868`，hwnd `19533162`），`temp\ui_single.log` 记 `[88868] 成为唯一实例（mutex dup=False port_ok=True）`，无多实例、无启动异常。

- **采样确实在写盘**：`sparkle_live.jsonl` 77 → 79 行，新增 `04:45:23 (4936,5318) score=0.919`、`04:47:00 (4944,5320) score=0.971`；探针 `live.hits` 0 → 1，状态栏「星彩可见 2 点…现探 1」。

- **新判据真实生效（可区分新旧）**：最小化 12s 后探针 `beat_age` 14.4s（心跳停）→ 还原 10s 后 `beat_age` 0.5s（采样恢复）。旧代码的 `_map_visible()` 只看页签、在「运行」页最小化时仍会采样，此处新旧行为相反，可证明跑的是 F257 新码；全程 `live.alive=True`，线程无重启、无重复起线程、`sparkle_error=False`。

- **绘制层无异常**：`draw_age` 0.47~2.48s、`fail_age=None`、`zoom 0.55`、`region=xysg`、内置定位 `(4946,5322)`。

- 注释同步：`LIVE_PROBE_SEC` 行原注释「只在「运行」页可见时跑」与 F257 口径矛盾，改为「只要助手窗口没最小化就采，与停在哪个页签无关」。

- **已知瑕疵（不影响功能，本轮未修）**：`_probe_tabs()` 返回的 6 个页签屏幕坐标全是 `(268,146)`（ttk `bbox` 取值口径问题），只影响探针辅助点击，不影响采样与绘制。

- **操作副作用（已恢复，留作提醒）**：用 `ShowWindow(SW_MINIMIZE)` + `SW_RESTORE` 做窗口级验证时，Tk root 的 geometry 会被写坏（`GetWindowRect` 变成 16×28，`MoveWindow` 也被 Tk 覆盖），只能重启助手界面恢复（重启后 L390 重算 `1416×1039+260+76`，已确认复原）。以后验采样闸请改走探针心跳，别对 Tk 窗口做最小化/还原。

- 备份：`fly_sweep\_backup_20261213_f257_收尾\`（`助手界面.pyw.bak` / `FEATURES.md.bak` / `CHANGELOG.md.bak`）。



**备份**：`fly_sweep\_backup_20261213_sparkle_live_登记\`（`助手界面.pyw.bak` / `FEATURES.md.bak` / `CHANGELOG.md.bak`）。



## 2026-12-12 21:0x 视角基准回归传送 + 覆盖率达标切图 + 朝地救急（F253 / F254 / F255）



**触发**：老板三连需求 ——「这次又是视角焦距对准地面，导致贴地飞行，卡在一块区域了」「每次开始飞行、一键扫荡等扫图任务，都要在任务开始前先传送一次修正视角，可以是固定传送点也可以是最近传送点；像扫描未完成区域就传送到未完成区域的传送点，这有点复杂，不知道你能不能完成」「现在 UI 地图显示覆盖率 69%，我希望一键扫荡完成 70% 的时候切换到下一个地图，我们之前做过这方面的设定，但没用完成测试」。



**现场**（`界面日志_20261212_193031.txt`）：`S 压降后天空 94%/95%` → `天空救急：镜头朝天 94%/95% → 单发低头 90px（锁视角，不做闭环）` → `低空受阻 / 贴地失速 / 停滞 2.2 m/s` → `地形脱困开始`，最后 `[19:33:45]` F10 急停退出；`temp/live_pos.json` 停在 x=5694,y=4370（新芽山谷）。当前 `界面配置.json`：`switch_map=false`、`sweep_all=true`、`block_thr=0`、`pass_ratio=20`、`pose_watch=true`。



**根因（三条各不相同）**：



1. **视角基准是坏的还被锁死**：F167 锁视角只保证「此后不再主动改垂直视角」，开局前镜头若已朝地，`view_lock_rearm()` 只是清零计数并写「摄像机已摆正」；`sky_trim()` 只管纯天空，`look_ground()` 在锁视角下直接 return False —— 朝地这条路谁也掰不回来，只能贴地。**唯一可信的视角基准是「传送落地瞬间游戏强制摆正」**，而开扫起手原本并不传送。

2. **覆盖率阈值两处死因**：① `_cov_live` 只在 `_map_draw()` 更新，而它在 `if not self._map_visible(): return` 之后 → 扫荡时停在日志页签 → 快照 60 秒即过期；② 更致命的是**黄层只有 UI 地图页在涂**（`live_mark_path()` 仅见于 `助手界面.pyw`，`fly_sweep.py` 里没有任何写黄层代码）→ 地图页不可见时覆盖率冻在 69%，扫到 90% 也不会涨。这就是「之前设过但没测通」。

3. **unswept 选门的坐标域坑**：`tp_truth.json` 的 `world` 是相对米制域，与 `live_pos` / 扫荡网格不同域，拿它算周边覆盖率全落 0、永远挑错门；必须用 `lng/lat`。



**改**：



- `fly_sweep.py`：新增 `pre_task_reorient()`（F253）接入**一键扫荡起手**与**普通飞行起手**，先真实传送再落地处置；三种选点 nearest / fixed / unswept，`--no-pre-tp` 可关；`_pick_unswept_gate()` 用 `lng/lat` + `records/sweep_<区域>.json` 的 40m 网格算传送点周边 `PRE_TP_UNSWEPT_R(400m)` 已扫比例，挑最低者；前置传送成功后作废旧起点 `p0`、传送前先 `focus()`。

- `fly_sweep.py`：新增 `ground_rescue()`（F255），地形色 ≥0.75 且上半屏天空 ≤0.03 判「镜头朝地」→ `pitch(-120, force=True)` 抬头一次（冷却 5s / 每段最多 4 次 / BOSS 圈内不动），并在 `view_lock_rearm()` 里重置额度。

- `助手界面.pyw`：新增「整图覆盖率 ≥ __ % 就切下一张图（0=不判）」`cov_goal`（默认 70）+ `_cov_tick_refresh()` 在地图不可见时也续涂黄层并刷快照 + `_cov_watch_kick/_cov_watch_tick` 5 秒看门狗达标即 `_cov_cut()` 收工 + `_done()` 识别达标收工返回码 + `_cov_reach()` 按屏幕 0.1% 精度判阈值。



**验证（离线真函数，未上真机）**：`temp/test_f254b.py` 真跑 `App` 方法（不建窗不杀真进程）——`_cov_reach` 8/8、`_cov_snapshot` 4/4、`_cov_watch_tick` 达标分支日志/收工/松键全走通、`_cov_tick_refresh` 对真实 xysg MapSource 实跑写入 `valid=69.0113%`。`temp/test_pick_gate_live.py` 真调 `_pick_unswept_gate`：xysg→沐风小径 0.3%、fls→壬阳关 0.0%。`py_compile` 两文件通过；`check_funcs.py` OK 219 / MISS 0；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0。



**未验证**：前置传送是否真的把镜头摆正、unswept 是否真到未扫区、70% 是否真的到点即切、朝地救急的误伤率 —— 全部待真机一轮扫荡。备份：`marks/_backup/20261212_194657`（代码）、`marks/_backup/20261212_210643`（台账）。



## 2026-12-12 19:2x 一键扫荡崩线修复（F252）：F210 那行 `self._dlog` 从未跑过，一跑就崩



**触发**：老板要求「打开UI，继续一件扫荡，并且测试 F251」。UI 成功启动扫荡（PID 138880，xysg 400 段），起点定位 (2884,3542) 正常、航段 1/400、2/400 正常飞行，随后进程**返回码 1** 退出。



**现场**：

```

File "fly_sweep.py", line 6048, in advance

    _bnd_veto = self.bound_visual_veto(spd, "advance")

File "fly_sweep.py", line 3562, in bound_visual_veto

    self._dlog("bnd_vis_veto",

AttributeError: 'Pilot' object has no attribute '_dlog'

```



**根因**：`_dlog` 是模块级节流日志函数（L2175 `def _dlog(key, msg, gap=2.0)`），`Pilot` 里没有同名方法。F210（v69 2026-12-10）写下这行时，降权判据因速度源 `_last_spd` 恒 0 而**永远不成立**，这行从来没被执行；F216（v71）把 `_spd_now` 接上后条件首次可能成立 —— **死代码复活即炸**，跟 F251 无关。全项目只有这一处写成 `self._dlog`，其余 8 处都是模块级调用。



**修**：`self._dlog(` → `_dlog(`。备份 `marks/_backup/20261212_192315`；`py_compile` 通过；`check_funcs` 全命中；`selfcheck` PASS 5 / WARN 2 / FAIL 0。



**顺带产出（F251 扫荡期真实画面复核，`temp/probe_f251_sweep.py`）**：独立进程抓同一窗口帧，原生 `read_frame` 与 `aa_probe(force=True)` 逐帧对照 12 点 —— 原生出点 12/12（tracking 9~13ms）；AA 兜底出点 10/12，**偏差 min 1.0 / p50 1.5 / max 1.9 px**，`inl` 14~22、`cov` 0.36~0.52、`err` 0.15~0.34 全部过门。这补掉了「`AA_FB_DELTA` 只做过 xysg 单点复核」的遗留边界：**平移常量在 12 个不同位置一致成立**。另有 2 帧 AA 自身未匹配（"AA 未匹配到地图"），说明兜底召回不是 100%，此时返回 None 安全降级、不会错点。



## 2026-12-12 18:5x 定位丢锁兜底落地（F251）：AA 单帧救回 + 回灌 Tracker，实机闭环通过



**背景**：真实节奏测试已证实丢锁态 mapcore **0/6** 命中、每帧白烧 2.2s；AA 单帧 20/20 稳定但 50~60ms/帧。本轮把 AA 做成「只在丢锁时出手的探针」，否则它只是每帧重复烧 50ms。



**改动**（`fly_sweep/mapcore_locate.py`，改前备份 `marks/_backup/20261212_183327`）：

① 新增 `FLY_AA_FALLBACK` / `FLY_AA_PREWARM` 开关、区域映射、`_AA_FB` 统计；`read_frame()` 原生失败路径末尾接 `aa_probe(seed=True)`；

② 新增 `_aa_catalog()` / `warmup_aa()` / `_seed_tracker()` / `aa_probe()` / `nav_locate_locate()` / `aa_fallback_stats()`；

③ `stats()` 暴露 `fallback`；`locate_source._read_mapcore()` 透传 `via` / `seeded`，上层可区分兜底坐标；

④ `_tracker()` 首次建 Tracker 时后台预热 AA 索引，避免真丢锁那一刻才付 ~1.9s 冷启动。



**质量门被实机打脸三次（每条都是教训）**：

- v1 `inl≥20` → 实时帧 inl=18，兜底被自己的门误杀；

- v2 `inl≥14` → 换地形后 AA 内点稳定在 **12**，`locate_from_frame` 直接返回空（"未匹配到地图"），兜底全灭；

- v3 `inl≥10` + `err≤0.60` + `advantage≥1.25` + 旧锚位移 ≤1500px → 连续 8 帧稳定 12 内点、err=0.18、坐标完全一致；

- **结论：内点绝对数不能当硬门**，它由地形纹理决定（同引擎同位置能在 12~26 跳），硬门只会制造"以为修好了、换个地形全灭"。



**实机闭环（故障注入法）**：本进程内把 `matcher.global_search` 置空＝"有地图但锁不上"的真丢锁工况，`local` 保留，测完还原，**不改生产代码**。

- 丢锁帧：mapcore **2026ms** 白烧后失败 → AA **55ms** 接管 `xysg(2883.8,3543.3)`，vs 原生真值 `(2884,3542)` 偏 **1.3px**；

- 还原搜索后**下一帧原生自己接住**：9.2ms tracking、偏差 0.0px；

- 真实 1.5s 节奏 **8/8** 原生 tracking，mean=8.3 / p50=8.7 / max=9.2ms；

- 限速：连续丢锁 3 帧，AA `tries` 只增 **1**；

- 回滚：`AA_FB_ENABLE=False` 后丢锁帧返回 `None`；

- 预热点：正常定位首帧后 **0.5s** 后台加载完成，`tries=0`（不产生探针开销）。

- 数据：`output/F251_闭环验证_20261212.json`；基线 `output/真实节奏定位测试_20261212.json`。



**覆盖边界（未解决，不许当已解决）**：AA 官方库只覆盖 xysg/fls/xll 三图；**高速飞行中丢锁未验证**；平移常量目前只在 xysg 单点复核；AA 兜底给的**不是绝对真值**，而是比 `margin=0.000` 更硬的残差证据（inliers/coverage/median_error + 首选对次选优势）。



## 2026-12-12 17:00 mapcore vs AA 官方库对比实验（结论：校验层可用，坐标需偏移标定）



**实验规模**：实时 20 帧（1600x900）+ 历史整帧 24 张 + 多位置偏移标定 4 点（跨 xysg/fls 两图）+ 门槛探底 7 帧 + 落地库 4 帧。



**命中率**：实时 20 帧双链均 **100%**；23 帧双链同时出坐标，**区域一致率 100%**，无一例冲突。历史整帧（含大量 UI 帧）A 8/24、B 3/24（门槛 14）；A 已出坐标的 7 帧降门槛到 6 后 B 过 5 帧。



**耗时**：A mapcore 跟踪态 **p50 9.2ms**（首帧 1482.8ms）；B AA 主库 **p50 67.6ms**（首帧 1891.7ms）。AA 慢约 7 倍，但无状态、每帧都是冷启动。



**核心发现 —— 系统性偏移**：B−A 位移在 4 个独立位置恒定，**dx mean=65.4（64.6~66.9）、dy mean=58.5（57.0~59.4），std<2px**，模长 87.8px（8192 系）= 4096 底图 43.9px。偏移不随坐标放大（xysg 内跨 2268px 仍恒定）→ **纯平移，非比例误差，可标定**。⇒ AA 坐标**禁止直接喂导航**，必须先加 (+65.4, +58.5)。



**精度对比**：AA 帧间抖动 ±0.2px 且带 inliers/coverage/median_error 三重可量化指标；mapcore 抖动 ±2px 且 **margin 恒为 0.000**（无区分度）。⇒ AA 的价值是"可信度指标"，不是速度。



**落地库**：4 张真机帧 × 2 张落地库，门槛降到 3 仍**全部 0~2 内点**。落地库与小地图尺度不匹配，**当前不可用于落地确认**，须专抓传送落地瞬间帧。



**建议**：① 主链保持 mapcore；② AA 主库作校验层，容差**必须设 90~120px**（否则会因 87.8px 偏移把正确的 mapcore 判成错误）；③ 落地确认不接入。



**报告**：`output/对比实验_AA库vs_mapcore_20261212.md`。**本轮未改任何运行代码**，仅新增实验脚本与报告。



## 2026-12-12 11:19 BOSS 重飞核验 9/10 + v50 禁止盲点



**重飞结果**：fls 3/4、xysg 5/5，合计 9/10。xysg 五个锚点偏差 0.1~0.7px，全部一次到位。

**雷冠牦未通**：真值 `py=416.34` 全表最小，投影偏差 190px，pan 后投影不变 → 判定真值坐标采集偏了约 160 单位，

无专属模板无法反算，暂不盲点、报失败（**未擅改坐标**）。

**v50 改动**：`tp_goto` 里面板点名顺位必须 `near_blob` 有支撑才点；无支撑记 `need_pan`，

三点全空则 `tp_map.pan` 拉向中心后重扫 —— 修掉「盲点空地白耗 136s」。

**顺带证实**：xysg 面板 Lv 读到 60/45/40/35/30（= tp_truth 旧值），12-11 实拍 68/68/65/55/48，

两套并存 → 地图等级机制坐实，F247 口径成立。

**日志**：`temp/refly_fls_105404.log` / `temp/refly_xysg_110306.log` / `temp/refly_fls2_111421.log`。



## 2026-12-12 16:32 AA 索引核查 + landing 真值补齐 + 4 张官方特征库入库（v2.4）



**索引核查**：`J:\GAL\AzurAssistant\routes` 仅两条内置路线（新芽山谷 113 点 / 夏露露村 62 点），**确无弗利斯城邦路线**；但 `assets\navigation\maps.json` 里 101000 弗利斯城邦数据完整（13 传送点，全带 `LandingX/LandingY/ArrivalRadius=35`）。口径修正：**AA 给的是数据与引擎，不是成品路线**，上轮「AA 没有 fls」应读作「AA 没有现成 fls 路线」。



**坐标系实测**：AA 为 8192 参考系（ref=2.0），本项目 base_size=4096 → `px = AA_xy × 0.5`；12/12 节点与 `tp_truth` 对撞残差 0.10~0.16px，同源无疑。



**landing 真值（建议路线第①步，已完成）**：`marks/tp_truth.json` v2.3→v2.4 —— fls/xysg 各 12 条 teleports 补 `landing_px` / `arrival_radius_px=17.5` / `landing_src`；bosses 与 boss_teleports 的 landing 一律 null（AA 无 BOSS 落点来源，不推断）；新增 `_meta.landing_policy` 记录来源、换算与范围。备份 `marks/_backup/tp_truth.json.20261212_162450.bak`。



**特征库入库（第②步资产部分，已完成）**：4 张 AZMF v1 库 → `mapcore\assets\features\`，合计 55.56MB：`fls_features`(64256) / `fls_landing_features`(2142) / `xysg_features`(43570) / `xysg_landing_features`(2058)，附 `SOURCE.json`（来源、md5、GPL-3.0 许可提示、坐标口径）。`FeatureIndex` 8192×8192 加载全通过。



**真机帧验证（重要结论）**：用 temp 下 1600x900 实拍帧、小地图口径 region=(80,56,200,200) radius=83.8 resize=1.35 实测 ——

- `frame_0/frame_1` → **fls 主库命中**：inliers=19 / medErr=0.28px / scale=2.727（正好 2.0×1.35）/ rot=0.1°，证明 AA 主库与项目小地图同口径，可直接作定位校验层；

- **落地库同口径无匹配**：2142 点均摊 13 落点≈165 点/点，尺度与小地图不符。落地确认闭环不能靠离线帧验证，须真机落地帧实测，**本轮不接入、不改动 tp_goto**。

- `st_world/s2_1_world/fx_before` 四库皆无匹配（非 fls 小地图场景或小地图被遮挡），说明校验层必须带「无法判定」态，不能当门禁强判。



**本轮未改任何运行代码**，仅动数据与资产；真机 adb 不在 PATH，未做会抢画面的真机操作。



## 2026-12-12 10:53 跨区传送真正打通（v49）+ 地图等级口径登记



**触发**：老板「fls 跨区走不通？这事大问题，我们不是做过跨区传送的测试，已经记录了，

你索引一下，找出来，然后修复BUG」。



**索引结果**：项目里确实有跨区记录 —— F113（家园→世界总览→指定城邦→认传送门，`homegate.py`），

F223（传送脱困区域硬编码，改 `_live_region()` 动态取区），F88（分场 `field_for()`）。

但 `homegate.switch_zone` **从未接入业务链路**（全项目只有 homegate 自己的 CLI 在用），

`tp_teleport.do_teleport()` 里没有任何 homegate 调用 —— 这就是"做过测试、记录了、但业务没接上"。



**三层根因**：

1. `do_teleport(zone=)` 只把 zone 当"查哪区名册"的键；人在 xysg 却拿 fls 名册去当前图找点，

   必然全灭，日志伪装成「该点不是传送点（无传送按钮）」（F244 之前的老毛病换个入口复发）。

2. 接上 `homegate.switch_zone` 后，切区动作成功（`[进图] 已确认 fls inl=534`、24.7s 回 3D），

   但切后复验恒 0 —— 因为它内部 `leave_map()` 把区域图关掉回 3D，**角色根本没被传送**。

3. 决定性实测 `temp/diag_fls_base.py`：切完按 M 打开的大图，对 fls 配准 0、对 xysg 327~331

   （三帧一致），截图人工核对显示「新芽山谷 / 狼行野径」。

   **M 键的「冒险地图」只画 xysg；fls 的地图只存在于区域图。**



**改动**（`tp_teleport.py`）：

- `_ensure_zone()` 把 `homegate.switch_zone` 换成 `homegate.to_zone`，**保持目标区区域图打开**，

  不再 `leave_map` / `_tidy`；复验直接对已开着的区域图 `mapsafe.sift`，不再开关图。

- 新返回状态 `switched_zoneview`；`do_teleport` 对应分支写明「点中门才算跨区」。

- 去掉切区前多余的 `tp_map.close_map()`（实测白花 43s，`switch_zone/to_zone` 自己能从

  区域图态处理 `ZONE_MISMATCH`）。



**真机验收**（`temp/xzone_v49_20261212_104539.log` + `temp/verify_fls_*.log`）：

xysg→fls 进图 `inl=539` → 区域图复验 `535 ≥ 100` → `[goto] 目标屏(799,475) s=1.155

锚点偏差 5.2px` → 命中传送按钮 → **✔ 已传送到「瀑布湖·简易节点」落点(3392,6617)，

坐骑检定 ok=True** → 独立复验 M 图 `fls inl=132 通过 / xysg inl=0 不过`。



**另**：按老板纠错登记「地图等级会提升 BOSS 等级」进 `DEV_NOTES.md`，等级降级为快照读数，

判身份只认图标与传送按钮（F247）。



**校验**：`py_compile` OK；`check_funcs.py` OK/MISS 见本轮报告；`feat_index.py` 见报告。



﻿# 变更日志（只追加，永不改写历史）



> **老板口语代称：「版本说明」** —— 老板说"版本说明"就是本文件（`CHANGELOG.md`）。文件名不用记，认代称就行。



> **铁律**

> 1. **只追加，不修改**：新条目写在本节最上面（倒序）。历史条目一个字都不许改，写错了就在后面追加一条"更正"。

> 2. **一条改动一条记录**：功能上线、口径反转、修 bug、改阈值、删功能，都要留痕。

> 3. **口径反转必须双向写**：既写"新增什么"，也写"哪条旧口径作废"。只写新增不写作废 = 以后必然把旧话当现行。

> 4. **每条必须带证据**：接口返回 / 日志 / 截图 / 实测数字。没验证就写"未验证"，不许写成"已完成"。

> 5. **每条必须带回滚**：备份文件名或可逆步骤。没有备份的改动不许上线。

> 6. 与 `REQUIREMENTS.md` 冲突时，以 `REQUIREMENTS.md` 为口径权威；本文件只负责"发生过什么"。

> 7. 每条改动都要同步 `FEATURES.md` 台账（新增功能加行、被替的功能标 `被取代`），并跑 `python check_funcs.py` 全绿。



条目模板：



```

### YYYY-MM-DD HH:MM · 版本/主题

- 类型：功能新增 / 口径反转 / 修复 / 阈值调整 / 文档

- 改了什么：

- 为什么改（老板原话依据）：

- 影响文件：

- 证据：

- 回滚：

- 关联规则（REQUIREMENTS 条号）：

- 功能台账：Fxx（新增）/ Fxx 标被取代

```



## 2026-12-11 09:58 ｜ F239 ｜ 地图中心禁飞区（不可飞地形）绕飞：xysg 蓝色漩涡划圈 + 四道闸，扫荡不再往中心飞



- 类型：功能新增（新增纯计算模块 + 新增数据文件 + 四处接入 + 一处口径反转）

- 改了什么：

  1. **新增 `nofly_zone.py`**（约 8.0KB，纯计算）：`path_of()` / `zones()` 读 `marks/nofly_<区域>.json`（缓存、异常降级空表）；

     `hit(pt, region, pad)` 点是否进圈并返回命中圈；`out_dist()` 最近圈边界有符号距离（圈内为负）；

     `escape_deg()` 圈内给背离圈心方位；`turn(px, y, axis, leg, pad, turn_max)` 按航段 `axis/leg` 给切线绕飞改向，圈内优先、取绝对偏转最小的圈。

  2. **新增数据 `marks/nofly_xysg.json`**：1 个圈，名称「新芽山谷中心·蓝色漩涡」，圈心 (4096.0, 4096.0)、半径 700.0m、`kind="nofly"`，`src` 写明依据（底图蓝色连通域 + 视觉直径≈820m + 真机卡点 539~591m + 起点 815m 可飞）。

  3. **`fly_sweep.py` 接入**：`import nofly_zone`（失败只告警并关掉本功能，不影响其它逻辑）；常量 `NOFLY_ENABLE / NOFLY_PAD=40 / NOFLY_TURN_MAX=100 / NOFLY_OUT_M=260 / NOFLY_LOG_COOL=6`；

     `in_nofly_zone()` / `nofly_turn_advice()` / `nofly_escape()` / `_nf_throttle()`；`no_descend()` 加首档「圈内禁降」；

     主循环新增**圈内脱出**（在死区判定之前，最高优先）与**航段禁飞绕飞**（在金/红 BOSS 之前定案，`_nf_lock` 期间不再叠加 BOSS 角度）；

     开扫日志头打印「🚫 禁飞区就绪 … 🌀 名称 @ (x, y) 半径 r ｜依据」。

  4. **`center_escape` / `center_escape_dir` 口径反转**：原来一律「朝地图中心逃」，但 xysg 中心本身就在禁飞区里 → 越逃越深；

     改为：已在圈内给背离圈心方位，否则若「朝中心」的逃逸段会切圈则改走切线外侧。

  5. **`fill_sweep.pick_targets()`**：候选格中心落在禁飞圈（pad=margin）直接不派单。

  6. **`gap_sweep.unswept_cells()`**：格心 + 格内 4 个内缩角点任一进圈即整格剔除，并输出「[gap] 禁飞区剔除 N 格」。

- 为什么改（老板原话依据）：「卡在新芽山谷地图中心了，这块地图中心是不能飞的。索引下，你给地图中心类似蓝色漩涡的东西设置边界，绕飞区域，设置完成继续一件扫荡。」

- 影响文件：`fly_sweep.py`、`fill_sweep.py`、`gap_sweep.py`、新增 `nofly_zone.py`、新增 `marks/nofly_xysg.json`

- 证据：

  - 病根证据：`output\fly_sweep_20261211_082207.log`（276 行）08:22~08:30 中心区反复「低空受阻 0.0 m/s → 抬升脱障」「停滞」「自救」「持续失焦置前」，08:30:53「F10 急停命中 → 已松全部按键，进程退出」。

  - 定位证据：`center_blue.py` 洪水填充得中心蓝色连通域质心 (3071,3678)、最小外接圆 r=1873m（整片水体太大，不能整片禁飞）；结合视觉漩涡直径≈820m 与卡点分布，取圈心 (4096,4096)、半径 700m。

  - 自测证据：`nofly_zone` 纯计算自测——圈内三点 + 圈心 hit 命中；起点 (4008,4906) 与 (6000,4096) 不命中；圈内 `escape_deg`=275.9°；正东 1500m 穿圈航段 `turn` 改向 18.5°、相对 -71.5°；圈内 `turn` 与 `escape_deg` 一致（修正前两者方位相反，已修）。

  - 静态证据：`py_compile` 4 文件 OK；`check_funcs.py` / `selfcheck.py` / `feat_index.py F239` 结果见 `output\任务日志_20261211.md`。

- 回滚：备份目录 `_backup_20261211_nofly\`（`fly_sweep.py` 415536B、`fill_sweep.py` 22289B、`gap_sweep.py` 38010B、四本台账，均为改前原件）；另可用 `NOFLY_ENABLE = False` 一键停用（数据表保留，不删文件）。

- 关联规则（REQUIREMENTS 条号）：REQUIREMENTS「F239 地图中心禁飞区口径」。

- 功能台账：F239（新增）。

- **未验证**：真机一键扫荡在中心区域的绕飞效果（本轮未点「开始」，需老板现场放机器验收）。



## 2026-12-10 21:25 ｜ F236 ｜ F10 强制关闭失效根治：三条互不相通的停止路径并成一条可执行链路（外部大肥鱼审计 B1~B8 落地）



- 类型：修复（停止链）；**只动 F10 停止相关文件与代码，未动星彩口径、未动扫图/飞行算法、未启动真机扫荡、未操作游戏设备**

- 改了什么：

  1. **所有独立扫图入口自带 F10 守护**：`gap_sweep.py`、`tp_ring.py`、`tp_ring6.py`、`tp_ring_live.py` 的 `main()` 首行加

     `try: F.start_panic_watch() / except: 打告警`（四处都已有 `import fly_sweep as F`，不新增依赖，失败不阻断扫描）。

     同时 `fly_sweep.start_panic_watch()` 改**幂等**：新增模块级 `_PANIC_THR` 句柄，已被调用且线程 `is_alive()` 时直接返回现有线程，

     绝不启动第二个 50ms 轮询线程。

  2. **UI `stop()` 重写**（`助手界面.pyw`）：① 置 `_stop_req`、清队列、状态栏"正在停止…" → ② `_write_stop_flag()` 追加落盘

     `fly_sweep\temp\stop.flag`（`时间戳|stop requested|来源=…|ui_pid|scan_pid|gate_pid`）→ ③ 杀掉判闸门 dry-run 的 `self._gate_proc`

     → ④ `taskkill /T /F /PID <pid>`（`CREATE_NO_WINDOW`、`timeout=5`；rc≠0 或异常则回退 `terminate()` + 2s 后 `kill()`）

     → ⑤ `_release_all_keys()` 补发 26 个 KEYUP（W/A/S/D/SPACE/CTRL/SHIFT 左右/ESC/T/F/F9/F10/数字 0-9）。

     **刻意"先杀后松"**：外部建议初稿先松后杀，但子进程还在发 keydown 时会被顶掉，故按老板口径改为先杀进程树再补松键。

  3. **判闸门句柄可杀**：`_gap_unswept()` 的 `gap_sweep.py --dry-run --json` Popen 由局部变量 `p` 改为存 `self._gate_proc`；

     启动前清理旧句柄（旧的先置 None 再 `kill`，避免重复 kill 同一句柄），`try/except/finally` 三条路径都置 None。

  4. **`on_close()` 复用停止链**：条件由 `self.proc is not None` 扩到 `self.proc` 或 `_gate_proc` 任一存在；确认后调 `self.stop()`，

     最多等 2.5 秒（循环里 `self.root.update()` 让 `_pump` 的 `after` 回调落地，否则 `self.proc` 永远清不掉），超时 `kill` 补刀置 None，

     再补一次松键、`_save_cfg()`、`destroy()`。

  5. **命名陷阱澄清 + 急停前释放互斥**：`fly_sweep.check_mark()` 只加注释（只管 F9 打点，与 F10 停止/停止标志无关），

     **不改名、不改调用点**；`start_panic_watch` 的 `os._exit(3)` 前 `try/except` 调 `release_single_instance()`，

     避免 `os._exit` 跳过 `atexit` 留下互斥残留。

- 为什么改（老板原话依据）：「F10，强制关闭没用，现在脚本还在运转，这你修了很多次，没修改完成，联系大肥鱼，专门检测F10强制关闭的代码」。

  外部审计结论：F10 不是"一个"功能而是三条互不相通的路径——Tk `<F10>` 只在界面有焦点时有效；真正能在游戏里生效的 `start_panic_watch()`

  **全项目只在 `fly_sweep.py:main` 启动过一处**，gap 补扫 / tp 环扫进程里物理上没有任何监听者（老板 80% 运行时间落在这里，

  按 F10 十次有七八次落在"无人监听"窗口）；而 UI 的 `stop()` 只 `terminate()` 一层、不松键、不落盘，孙进程 `reg_sift.py` 变孤儿

  继续跑并抢前台 → 观感"脚本还在运转"。

- 影响文件：

  - `J:\GAL\蓝色星原助手\助手界面.pyw`（`__init__` 增 `_gate_proc`、`_gap_unswept`、`stop`、新增 `_write_stop_flag` / `_release_all_keys` / `_STOP_KEYUP_VKS`、`on_close`）

  - `fly_sweep.py`（`_PANIC_THR`、`start_panic_watch` 幂等 + 急停前释放互斥、`check_mark` 注释）

  - `gap_sweep.py`、`tp_ring.py`、`tp_ring6.py`、`tp_ring_live.py`（各 `main()` 首行启守护）

  - 台账：`FEATURES.md`、`CHANGELOG.md`、`DEV_NOTES.md`、`output\任务日志_20261210.md`

- 证据：

  - `py_compile`：6 个被改文件全部通过（`py_compile: OK (6 files)`）。

  - `check_funcs.py`：`结果：OK 199 / MISS 0`（F236 全部锚点命中，"产品日志里的生效功能都还在"）。

  - `selfcheck.py`：`PASS 5 / WARN 2 / FAIL 0`，报告 `output\自检报告_20261210_212302.md`；"记账完整性：今天改了 25 个代码文件，三份账同步到位"。

  - `feat_index.py F10`：命中 17 项，F236 可按 `F10` 反查。

  - **未验证**：真机 F10 实测（`gap_sweep.py --region xysg --dry-run` + `keybd_event` 注入 F10 测 1 秒内退出）**未做**——

    老板要求"不要启动真机扫荡、不要操作游戏设备"，注入按键会打到当前桌面/游戏窗口，故只做静态校验；真机按 F10 验收留给老板。

- 回滚：改前全量备份 `J:\GAL\蓝色星原助手\_backup_20261210_F236_F10急停\`（`助手界面.pyw`、`fly_sweep.py`、`gap_sweep.py`、`tp_ring.py`、`tp_ring6.py`、`tp_ring_live.py`，原样覆盖即回滚）。

- 关联规则：改前备份 → 改后四件套校验（`py_compile` / `check_funcs.py` / `selfcheck.py` / `feat_index.py`）→ 台账登记 → 弹窗知会。

- 功能台账：F236（新增，状态"生效"）；无旧条目被取代（F199 的 F10 守护线程口径由"仅 fly_sweep 内有效"扩为"全入口生效"，F199/F236 并存引用）。



## 2026-12-10 20:41 ｜ F235 ｜ 星彩「识别到了却看不见」的两层真因：状态栏口径分裂 + 「全图」被缩放下限钳死



- 类型：修复 ×2（统计口径 / 视图缩放）；**只动 UI 统计与缩放钳位，未动识别链、未动飞行主链，未启动真机扫描**

- 改了什么：

  1. `embed_map.sparkle_state_summary()` 原来**不带参数**、内部固定 `sparkle_canvas_points()`（全区域 + 恒日界），

     状态栏永远报"可见 4 点 / 隐藏(dag日界)345"，而 xysg 图实际只落 1 点、fls 实际 3 点 → 老板看着"没图标"却看到"可见 4"。

     改为 `sparkle_state_summary(region=None, day_only=None)`：region 过滤 log/tracks/live 三路，track 按 xysg 归属；

     `total` 走当前 region/开关的落标数，`old` 固定取"04:00 日界挡掉的点数"（与开关无关），

     `today` 从"今日记录条数"改成"今日**可见点**数"（原 fls 记录 4 条、图上 3 点，照样对不上）。

     旧调用 `sparkle_state_summary()` 不传参仍可用（全区域 + 恒日界），行为兼容。

  2. `_map_zoom_limits()` 原来下限**恒定** `max(w,h)/8192`，把「全图」按钮自己废掉：

     `_map_fit(True)` 算出 `min(w,h)/8192=0.0806`，下一行就被 clamp 抬回 `0.1135`，

     所以「全图」= 「铺满」，纵向只看到世界 y∈[1189,7003]，上下各裁 1189 单位。

     改为按模式给下限：cover 仍铺满（不留黑边），contain 允许缩到整图装下。

  3. 状态栏星彩段新增「图外 N」：`total - info["shown"]`，即落标但当前视口/缩放装不下、实际没画到画布上的点数。

- 为什么改（老板原话依据）：2026-12-10 老板「读取之前的备份，昨天刚做的星彩闪光标识自动标记，如有发现，标记上，

  并且修复这个BUG」——他要的是"识别到的到底有没有真的标到图上"，而界面给的数字和图不是同一个口径。

- 影响文件：`fly_sweep\embed_map.py`（sparkle_state_summary）、`助手界面.pyw`（_map_draw 状态栏、_map_zoom_limits）

- 证据（只读实测，930×660 画布）：

  - 识别数：`sparkle_log.jsonl` 59 行 + `sparkle_tracks.jsonl` 260 行 + `sparkle_live.jsonl` 31 行 = **350 条**。

  - 落标数（`sparkle_canvas_points`，100m 合并后）：xysg 今日 **1** / 含历史 **47**；fls 今日 **3** / 含历史 **7**；

    全区域今日 4 / 含历史 52。xysg 唯一今日落标点 = **(2458, 2316) @2026-12-10 19:50:25**，正是最后一条现场探测点，

    说明「识别 → 落标」链是通的，问题在"看见"。

  - 实际画到图上（`MapSource.render` + UI 真实 zoom）：cover 0.1135 → xysg 今日 1/1、含历史 **43/47（图外 4）**；

    fls 今日 **2/3（图外 1）**、含历史 6/7；contain 0.0806（修后）→ xysg **47/47**、fls **7/7**，图外 0。

    即修前「全图」也看不全，(5342,784) 屏幕 y=-46 恒出界；修后「全图」真的能看全。

  - 状态栏（修后）：xysg 可见 1 / 今日 1 / 日界 322；fls 可见 3 / 今日 3 / 日界 23；勾「星彩含历史」→ 47 与 7，日界数照显。

- 回滚：`J:\GAL\蓝色星原助手\_backup_20261210_F235星彩口径与全图裁剪\`

  （`助手界面.pyw` 138221B @19:53:19、`fly_sweep\embed_map.py` 56774B @19:53:44）

- 关联规则：REQUIREMENTS 里"数字必须与图上一致、别让老板拿眼睛对数"一条；F232 的「星彩含历史」勾选保留不动

- 功能台账：F235（新增）



## 2026-12-10 20:32 ｜ F231/F232/F233 ｜ 老板三条反馈：覆盖率口径、星彩图标、多图串联



- 类型：功能新增 ×2（覆盖率双口径 / 星彩历史显示）+ 修复 ×1（gap 补扫漏挂多图队列）；**均为 UI 与判据层改动，未动飞行/传送主链，未启动真机扫描**

- 为什么改（老板原话依据）：老板 2026-12-10「我看到 UI 上大地图全黄了，才显示铺满 19%……还有，地图上没有星彩图标，是没有发现吗？2，实现扫完一张图，传送下一张图的设想没有。」

- 影响文件：

  - `J:\GAL\蓝色星原助手\fly_sweep\embed_map.py`（新增 `fraction_detail()`、`sparkle_old_count()`；`load_sparkles()` 支持 `day_only=None` 按 `sp_hist` 决定；`MapSource.__init__` 增 `sp_hist=False`）

  - `J:\GAL\蓝色星原助手\助手界面.pyw`（`map_pct` 改双口径；地图工具栏加「星彩含历史」+ `_map_sp_toggle()`；`_load_cfg/_save_cfg` 存 `map_hist`；状态栏显示日界隐藏数；`_stages()` 让 gap 进多图队列；新增 `_gap_unswept()`；`_done()` 传 task；`_gate_worker()` 增 task 入参与未扫格判据）

  - 备份：`J:\GAL\蓝色星原助手\_backup_20261210_口径星彩串联\`（`助手界面.pyw` 130602B、`embed_map.py` 53531B）

- 改了什么 / 病根 / 修法：

  1. **F231 覆盖率「全黄却 19%」＝口径表达 BUG，不是算错**。UI 原来只挂 `MapSource.fraction_text()`，`fraction()=黄层∩playable/playable`，`playable` 由 `explore.playable_mask()` 把地图 POI 点按 `round(1.2*scan_radius/CELL)` 膨胀得出，是**估算有效区**（xysg 154098 格＝整图 58.78%；fls 156061 格＝整图 59.53%），既不是整图 512²，也不是屏幕上看得到的黄区；再叠加地图页默认 `map_mode="cover"`（铺满放大，只显示 8192 方图的一块），"屏幕全黄"与"19%"天生对不上。修法：新增 `fraction_detail()` 一次返回 `valid`（黄层∩playable/playable，与 AP 内核、F203 闸门同族口径）、`whole`（黄层/262144 整图）、`cells`（`user.json ∪ explore_live.json` 去重并集）、`playable`、`total`；UI Label 改 `"覆盖 %s 有效区｜黄区 %s 整图"`；算不出时两值都显示 `—`，不拿 0 冒充。

  2. **F232 星彩"没有图标"＝04:00 日界过滤 + 界面零提示，识别/记录/绘制三件事本来都在**。`sparkle_watch.py` 认 UI 星彩/闪光标识、`sparkle_track.py` 记轨迹、`embed_map.sparkle_canvas_points()` 画点并聚簇，`panel_config.json` 为 `SPARKLE_WATCH=true`；但 `day_only=True` 只画当前游戏日的点。修法：`load_sparkles(day_only=None)` 按 `sp_hist` 决定是否连历史点一起画、`sparkle_old_count()` 暴露被挡点数、UI 加「星彩含历史」勾选（`_map_sp_toggle()` 只重载星彩点、不动 `map_zoom/map_center`）、状态栏显示「隐藏 X（日界 Y）」、文案统一"星彩/闪光"。**边界**：项目只做 UI 星彩标识，不做采集点/精灵实体识别与全量 pin。

  3. **F233 多图串联"没有"＝`task=gap` 写死单图 + 缺"未扫格归零"判据**。`_stages()` 里 `task=="gap"` 优先且 `order=[sel]`，勾了一键扫荡也只跑一张图；"扫完"只认脚本返回码 0，当前 `block_thr=0` 时 F203 闸门直接放行。修法：`_stages()` 改 `sweep_all` 优先组多图队列（`elif task=="gap": order=[sel]` 保留单图针对性补扫），新增 `_gap_unswept(reg)` 只跑 `gap_sweep.py --dry-run --json`（不下发飞行、`CREATE_NO_WINDOW` 防黑窗、180s 超时）读 `marks/gap_plan_<reg>.json` 统计待扫大格数，`_gate_worker` 增 `task` 入参，gap＋扫荡时以"未扫格归零"为准决定切不切下一张。

- 证据（只读诊断，未起飞；解释器 `J:\GAL\APbetterMap-src\.venv\Scripts\python.exe`，Python 3.11.8 / cv2 5.1.0 / numpy 2.4.6）：

  - xysg：`painted=138876` 格 / `playable=154098` / `valid=79.2%` / `whole=53.0%`；`block_done --json` → `region_pct=78.05`、`cov_cells=138876`、`valid_cells=177921`、`paint_src="live 138876 格、user.json 无该区黄层"`。

  - fls：`painted=30556` 格 / `playable=156061` / `valid=16.5%` / `whole=11.7%`；`block_done --json` → `region_pct=15.52` —— 与老板看到的"19%"同一量级，佐证 19% 属有效区口径、不是整图黄格比例。

  - 星彩：`sparkle_log.jsonl` 59 行（region 分布 `{xysg:2, 空:57}`，空按 xysg 归属）、`sparkle_tracks.jsonl` 260 行（无 region 字段，按 xysg 并入）、`sparkle_live.jsonl` 30 行（`{fls:27, xysg:3}`）；`day_only=True` → xysg 可见 1 点 / 日界挡 322 点，fls 可见 3 点 / 挡 23 点；`day_only=False` → xysg 47 点、fls 7 点。

  - 校验：`python -m py_compile 助手界面.pyw fly_sweep\embed_map.py` → `PY_COMPILE_OK`；`check_funcs.py` → **OK 197 / MISS 0**（原 194 + 新增 3）；`selfcheck.py` → **PASS 5 / WARN 2 / FAIL 0**（语法编译 249 个活代码文件全通、台账锚点全命中、关联树 197 项全有活锚点、记账完整性通过；两项 WARN 为既有的"漏记体检 / 重复实现"）；`feat_index.py --md` → 生效 197 / 合计 220。

  - 台账踩坑（留痕）：本轮给 FEATURES.md 批量改锚点时被 PowerShell 反引号转义吞掉，把 85 处历史 `../助手界面.pyw::` 误加成 `../../`，`check_funcs` 立刻报 MISS 23；已用脚本回滚为 `../助手界面.pyw::` 并复跑至 MISS 0。**结论：改动台账锚点后必须复跑 `check_funcs.py`，不能只看 diff。**

- 未验证（必须写清）：本轮**未启动真机扫描**（无扫描进程在跑），①/②/③ 的界面呈现与"切图→补扫→闸门→再切图"全流程**均未真机验收**；`_gap_unswept()` 若 180s 内跑不完 dry-run 返回 `None`，此时退回原闸门口径、不阻断队列。

- 回滚：`copy /Y "J:\GAL\蓝色星原助手\_backup_20261210_口径星彩串联\助手界面.pyw" "J:\GAL\蓝色星原助手\助手界面.pyw"`；`copy /Y "J:\GAL\蓝色星原助手\_backup_20261210_口径星彩串联\embed_map.py" "J:\GAL\蓝色星原助手\fly_sweep\embed_map.py"`。

- 关联规则（REQUIREMENTS 条号）：覆盖率口径条 / 一键扫荡条。

- 功能台账：F231（新增）、F232（新增）、F233（新增）；F136/F201/F203 等旧条目保持"生效"不标取代（本次是在其上加口径与队列，不改旧行为）。



## 2026-12-10 17:09 ｜ F230 ｜ 一件扫荡真机补扫闭环跑通（真机验收结论，未改代码）



- 类型：文档（真机验收留痕；**无任何代码改动**，仅补四份账）

- 改了什么：只写账，不改代码。本条登记「一件扫荡（分区补扫）在 xysg 真机完整闭环跑通」这一验收结论，并把此前几条修复串成事实链：F222 黑窗根治 → F223 传送脱困区域硬编码 → F224 转场零位移死循环 → F226 弹窗不遮小地图 → F227 定位暂盲不误判撞界 → F228 任务表剔除红线外格 → F229 分区贴界连败保护。

- 编号说明（重要）：老板口语说的「F227 一件扫荡真机补扫闭环跑通」与台账已有 `F227`（定位暂盲 v27）**冲突**，`F228`/`F229` 亦已占用，故本次正式编号落 **F230**；`F227` 行内容一字未动。以 `FEATURES.md` 为准。

- 为什么写（老板原话依据）：老板 2026-12-10「索引，继续之前的一件扫荡，争取跑通，我要去睡觉了，你结合上下文解决一件扫荡过程中的 BUG，遇到问题自己直接解决」；并明确「只写账不改代码、不要弹窗（我已自行弹过）」。

- 影响文件：无代码文件；仅 `CHANGELOG.md` / `FEATURES.md` / `DEV_NOTES.md` / `output\任务日志_20261210.md`。

- 证据（真机，逐步）：

  1. **13:56 首轮补扫因大量黑窗口紧急停止**（老板当场喊停并自行杀掉 `PID 82168`）→ 后续定位为子进程裸起 console，已由 **F222**（`CREATE_NO_WINDOW` + `console_guard()`）根治，本轮 16:48 那轮**全程无黑窗**。

  2. **14:47 起修复 F223 后重启**：`gap_sweep.py --region xysg --run`（`gap_run_xysg_1450.log`，PID 81460）。F223 前 `tp_escape` 写死 `zone="fls"` 导致真机补扫区域 `xysg` 的 `sift_fls_*` 全部 `inliers=0`、脱困失败；改按实时定位/`--region` 动态取区域后补扫得以继续推进。

  3. **16:48:14 正常闭环收口**（`fly_sweep_20261210_164814.log`）：

     - `16:48:14 ==== 分区 1/1  帝那图姆·简易节点  未扫 1 格 ====`

     - `16:48:58 [goto] 点传送按钮 (1394, 835)（★ 点到即算传送成功，坐标只等恢复）`

     - `16:49:10 落地 (2462,2484) → AP (2462,2484)`

     - `16:49:10 实际待扫 0 格` → `16:49:10 分区完成，当前涂抹 52.93%（累计成功 0 格）`

     - `16:49:10 ==== 分区补扫结束：成功 0 格 / 失败 0 格，涂抹覆盖 52.93% ====`

  4. **dry-run 复核**：`未扫大格 0 个 / 红线外剔除 438 格`，数据源 `marks\explore\explore_xysg_20261210_165449_726.png`。

  5. **收口后状态核查**：无残留 `gap_sweep` / `fill_sweep` / `tp_goto` / `reg_sift` 进程；无黑窗；**无降级**——数据源仍是实时黄层（未落到废弃 png / 全空兜底）。

  6. 台账口径补记：`painted_pct`（涂抹覆盖）是**整图 512²** 口径；`block_done.region_pct` 是有效格口径，两者不等不是 bug（沿用 F221 条口径）。**52.93% 之余量即官方红线外 / 贴边不可飞区域**，不是漏扫。

- 未验证（不写成已完成）：本轮未重新跑一次从「有未扫格」到「归零」的全新真机长跑（收口时任务表已空，闭环证据来自 16:48:14 那一轮）；F229「连败 4 → 收本区」分支仍未真机触发。

- 回滚：**无代码改动，无需回滚**；如需撤销本条只需删除本条 CHANGELOG 记录 + `FEATURES.md` F230 行与对应「最后更新」行。

- 关联规则：REQUIREMENTS 补扫口径（按传送点分区、贴界格记账跳过、红线外不可飞）；日志口径（不许把暂盲/界外说成丢失）。

- 功能台账：F230（新增，`FEATURES.md` 已加行 + 顶部最后更新）。



## 2026-12-10 16:57 ｜ F229 ｜ 分区级贴界连败保护：同一分区连续 4 格判「贴界放弃」即收本区、剩余格一次性记账，不再逐格白飞



- 类型：修复（空转兜底；配合 F228 任务表红线剔除的第二道防线）

- 改了什么：

  - `gap_sweep.py` 新增常量 `_BOUND_GIVEUP_MAX = 4`；

  - `run_plan()` 格循环改 `enumerate(todo, 1)`，新增本区贴界连败计数 `giveup`：`LAST_REASON` 为「贴界放弃 / 卡死停滞」时 `giveup += 1`（日志追加「本区贴界连败 n/4」），成功一格即归零；

  - `giveup >= 4` 时把本区剩余格 `todo[ci:]` 全部 `add_skip(..., "贴界放弃")` 后 `break`，换下一个传送点；

  - `main()` 中 `--run` 且任务表为空时打印「任务表为空：官方红线圈内已无可飞未扫格…直接收尾」，不再静默结束。

- 为什么改（老板原话依据）：老板 2026-12-10 巡检要求「确认进程存活、日志是否推进、是否出现 Traceback/卡死/长时间无新行/反复撞地图边界空转。若发现 BUG 或卡死，按项目铁律先备份再修代码」。

- 影响文件：`gap_sweep.py`（唯一）+ 三份账。

- 证据（真机）：

  - `temp\gap_run_xysg_1601.log`（PID 85972，16:00:08 起）分区 2/9「唤雷遗迹·简易节点」16:34:18~16:46:27 连 7 格全部「本格放弃（贴界放弃）→ 记入跳过台账」，每格白飞 40~180s，失败计数 8→14 一路涨；同期「到达地图边界」累计 21 次、「转场 贴界低效」52 次。

  - 崩因取证：目标点用 `map_bound.get('xysg').dist_at()` 实测为负——`(5504,2176)=-44.38m`、`(5760,1920)=-152.81m`，即全在官方红线外（`HARD_M=45.0`）。

  - 修复后离线 `gap_sweep.py --region xysg --dry-run`：`[gap] 红线外剔除 438 格`，**未扫大格 0 个**（涂抹 52.93%）。

  - 重启实证：16:57:07 新进程（PID 43580，日志 `temp\gap_run_xysg_1657.log`）加载 F228+F229 后打出「任务表为空…直接收尾」→「分区补扫结束：成功 0 格 / 失败 0 格，涂抹覆盖 52.93%」，无 Traceback、err 日志为空。

  - `py_compile gap_sweep.py fill_sweep.py fly_sweep.py tasknotify.py` → rc=0；`check_funcs.py` → 全部命中；`selfcheck.py` 16:55:33 → **PASS 5 / WARN 2 / FAIL 0**。

- 未验证（不写成已完成）：F229 的「连败 4 → 收本区」分支本轮**未被真机触发**（任务表已空、0 格），只做静态 + 编译验证；下次再出现连续贴界放弃时看日志关键字「本区贴界连败 n/4 → 结束本区，剩余 N 格一并记入跳过台账」。

- 回滚：`_backup_20261210_1700_分区贴界连败\gap_sweep.py`（改前原件，32400 bytes）。

- 关联规则：REQUIREMENTS 补扫口径（按传送点分区、贴界格记账跳过）。

- 功能台账：F229（新增，`FEATURES.md` 已加行）。



## 2026-12-10 16:00 ｜ F225-补 ｜ 真机重启后抓到的漏口：`advance` 自带「卡死」返回时没记原因，贴界格又被当失锁



- **定位暂盲被误判成「撞死在凸角」→ 传送回原落点空转（2026-12-10 15:5x 巡检发现并修，v27）**

  - **现场**：`gap_run_xysg_1450.log`（PID 81460，14:47:36 起）在 `(6364,3046)` 附近 15:37~15:41 反复「到达地图边界（累计 31→35 次）」「沿边滑行两条切线都推不动 → 判凸角/双红线夹缝」「只挪了 0m → 进入卡死评估」「AP 失锁/暂盲/本地视觉未出坐标（115 次）」，两分钟内撞界计数顶满后传送回同一落点，形成约 3 分钟原地空转；全程无 Traceback。

  - **根因**：`h_true()` 旧写法 `if p0 is None: if VISION["mode"] != VISION_LIVE: blind_n += 1` —— 真机故障形态恰恰是「小地图看得见、模板匹配没出坐标」（`score≈0.72` / `margin≈0.05` 未过门槛），`VISION["mode"]` 仍是 LIVE，于是 `blind_n` 不增、`_blind` 恒 False；`bound_slide()` 拿到 `None` 航向时只能解释成「凸角/双红线夹缝」，滑不动→撞界计数→`BOUND_RETRY_MAX` 顶满→传送回同一落点→再撞。

  - **修复（v27，`fly_sweep.py`）**：① `h_true()` 两处 `read_pos() is None` 一律 `blind_n += 1`，不再依赖 `VISION["mode"]`（旧口径「非 LIVE 才算盲」**作废**）；② `bound_slide()` 新增 `self._slide_blind` 标记：AP 未恢复作废、凸角回退取位 `None` 时置 True（此类「滑不动」是取不到坐标，不是撞死）；③ 新增常量 `BOUND_BLIND_SLIDE_MAX = 4`，`bound_gate` 里若 `_slide_blind` 命中则 `_blind_slide_n += 1`，未超 4 次只记「定位暂盲第 N 次，本次不计撞界，先等定位」并返回，不进卡死/传送评估；滑行成功与撞界计数重开时归零。

  - **验证**：`py_compile fly_sweep.py gap_sweep.py` → **rc=0**；`check_funcs.py` → 全部命中；`selfcheck.py` 两次（15:55:06 / 16:16:06）→ **PASS 5 / WARN 2 / FAIL 0**。

  - **生效状态**：当前唯一进程 `PID 85972`（16:00:08 起，`gap_run_xysg_1601.log`）已带 v27 主体（`bound_slide`/`bound_gate` 分支），16:10:14 打出「AP 暂盲 1 次」后正常脱困；**p0 起手取位补强为 16:16 落地，需下次自然重启才加载**，当前健康在跑故未强杀重启。

  - **备份 / 回滚**：`fly_sweep.py.bak_20261210_154843`（411410 bytes，改前）。

  - **挂账**：本进程曾被非本会话的 `cmd /c run_gap_1601.bat` 拉起且出现「孤儿进程被清理」（`PID 73900` 16:07:18 静默消失），**多会话并发操作同一扫描进程已两次造成静默 kill，需约定单一会话负责进程生命周期**。



- **类型**：修复（F225 补丁；上一轮「未重启验证」的缺口，重启后真机暴露）

- **改了什么**：`fill_sweep.py::fill_cell()` 的 `if "卡死" in why: return False` 分支新增：若此前已连续 `_bound_n >= 2` 段判过「贴界低效」，则置 `LAST_REASON = "贴界放弃"` 并打一行「贴界受阻 N 段后卡死（advance 自救也推不动）→ 判本格不可达」。

- **为什么改（老板原话依据）**：「若发现 BUG 或卡死…在老板已授权范围内直接重启扫描继续补扫」。

  - 真机证据（PID 40448，`temp\gap_run_xysg_1545.log`）：15:50:25 / 15:51:00 已打出 `贴界低效 2/4`、`3/4`；随后 `advance` 内部做了「沿边滑行两条切线都推不动 → 凸角回退 → 连续第2次撞界自救绕行 55m → 实测 0m」共 88 秒，最终带 `卡死` 返回；`fill_cell` 走的是 `if "卡死" in why: return False` 这条**不设 LAST_REASON** 的早退分支 → 上层当失锁 `lost += 1`（15:52:28「本格失败（连续失败 1）」），贴界格没进台账，还要白等 25s 自救。

- **影响文件**：`fill_sweep.py`（+8 行）+ 三份账。

- **证据**：`py_compile` COMPILE OK；`check_funcs.py` **OK 190 / MISS 0**；重启前日志已见「贴界低效 1~4/4 → 本格放弃（贴界放弃）→ 记入跳过台账」（PID 40448，15:47:02~15:49:07），`records\skip_xysg.json` 已落盘 3 格（`7040,4992` / `7296,4480` / `7040,3456`）；重启后（PID 85972，16:00:49）日志出现「跳过台账已拦下 2 格」。

- **回滚**：`_backup_20261210_1532_贴界放弃\`（F225 快照）；或删掉本条新增的这 8 行即回到 F225 原版。

- **关联规则（REQUIREMENTS 条号）**：不新增。

- **功能台账**：F225 补充（锚点不变）。



## 2026-12-10 16:24 ｜ F226 修正 ｜ 弹窗实现由 tkinter 换成纯 ctypes：游戏运行时 toolkit python 缺 Tcl，tkinter 实际不可用



- **类型**：修复（更正 15:38 那条的落地方式；1 个代码文件）

- **怎么发现的**：按铁律给 F226 弹窗写探针（`%TEMP%\probe_popup*.py`）枚举自己进程的顶层窗口，发现真机**实际弹的还是 `#32770` 对话框**，`exstyle=0x00010101`（`NOACTIVATE=False / TOOLWINDOW=False`）——即「不抢焦点」根本没生效。继续抓子进程 stderr 得到 `_tkinter.TclError: Can't find a usable init.tcl in ... J:/GAL/AzurLaneAutoScript/toolkit/lib/tcl8.6`：游戏运行用的 `toolkit\python.exe`（3.7.6）**能 import tkinter 但缺 Tcl/Tk 数据目录**，建窗必抛异常 → 静默走 `MessageBoxTimeoutW` 兜底（兜底本身没问题：不置顶、20s 必关），但「不抢焦点」这一半白改了。

- **改了什么**：`_POPUP_SRC` 整体换成**纯 ctypes 自绘窗口**（`RegisterClassExW` + `CreateWindowExW(WS_POPUP, WS_EX_NOACTIVATE|WS_EX_TOOLWINDOW|WS_EX_TOPMOST)` + `WM_PAINT` 里 `FillRect/DrawTextW` 画标题正文脚注），零第三方依赖、不依赖 Tcl：

  1. `SetTimer(hwnd, 2, AUTO_MS=20000)` → `WM_TIMER` 里 `DestroyWindow`：约 20 秒自动关，无人点击也消失。

  2. `SetTimer(hwnd, 1, TOPMOST_MS=3000)` → `SetWindowPos(hwnd, HWND_NOTOPMOST, ..., SWP_NOACTIVATE)`：只前 3 秒置顶。

  3. `ShowWindow(hwnd, SW_SHOWNOACTIVATE)` + `WS_EX_NOACTIVATE|WS_EX_TOOLWINDOW`：不激活、不进 Alt+Tab。

  4. 落 `(sw-W-40, sh-H-80)` 右下角，避开左上小地图与屏幕中心准心。

  5. `_fallback()` 降级为「自绘异常时」的兜底，注释写明整段源码塞在 `r"""` 里**不能写三引号 docstring**（会提前闭合外层字符串，本轮踩过）。

- **证据（换成纯 ctypes 后重跑）**：

  - `python -m py_compile tasknotify.py fill_sweep.py gap_sweep.py fly_sweep.py` → **COMPILE OK**。

  - 端到端（统一用真机运行时 `toolkit\python.exe` 调 `tasknotify.popup()`）：窗口类 `MarvisTaskNotify_<pid>`，`ex=0x08000088` → **NOACTIVATE=True / TOOLWINDOW=True / TOPMOST=True**，落位 `(1410,944)` 判定右下角=True；5s 后重测 **TOPMOST=False**（置顶已回落）；全程无人点击，**约 21.1s 自动关闭**。

  - 不抢焦点专项：弹窗前 `GetForegroundWindow()=6031268`，弹窗 3s 后仍 `6031268` → **PASS**。

  - `python check_funcs.py` → **OK 190 / MISS 0**；`python selfcheck.py` 见下方最新报告。

- **回滚**：`_backup_20261210_转场死循环\tasknotify.py`（15:0x 原件，仍是 MessageBoxW 版）与 `_backup_20261210_转场死循环\tasknotify_改前2_F226纯ctypes前.py`（tkinter 版）都在，按需覆盖。

- **影响文件**：`tasknotify.py` `CHANGELOG.md` `FEATURES.md` `DEV_NOTES.md` `output\任务日志_20261210.md`。

- **台账**：仍记 F226（同一功能项的实现方式修正，不新增功能号）。



## 2026-12-10 15:38 ｜ F226 ｜ 完成/巡检弹窗遮挡游戏画面，把小地图糊住导致视觉定位失锁盲飞



- **类型**：修复（P1，真机：提醒窗自己把定位打崩，扫描盲飞）

- **改了什么**（`tasknotify.py` 单文件）：

  1. `_POPUP_SRC` 由 `MessageBoxW(OK | ICON | MB_TOPMOST | MB_SETFOREGROUND)` 改为**独立 DETACHED 子进程里的 tkinter 自绘小窗**：`overrideredirect` 无标题栏、470×176 落屏幕右下角（`sw-W-40, sh-H-80`）主动避开小地图与准心。

  2. **约 20 秒自动关闭**：`AUTO_MS = 20000`，`root.after(AUTO_MS, root.destroy)`，不需要任何人点「确定」——挂机/睡觉时不会再留常驻遮罩。

  3. **不抢焦点**：窗口打 `WS_EX_NOACTIVATE(0x08000000) | WS_EX_TOOLWINDOW`（不激活、不进 Alt+Tab），抬层级只用 `SetWindowPos(..., SWP_NOACTIVATE)`，全程不调 `focus_force` / `grab_set`。

  4. **不长期置顶**：`TOPMOST_MS = 3000`，只前 3 秒 `HWND_TOPMOST`，随后 `root.after(TOPMOST_MS, ...)` 降回 `HWND_NOTOPMOST`。

  5. tkinter 不可用时兜底 `MessageBoxTimeoutW(..., 0x0|icon, 0, AUTO_MS)`（**不再传** `MB_TOPMOST` / `MB_SETFOREGROUND`），异常再退 `MessageBoxW`。

  6. `done()` 保持 `toast()` + `popup()` 双通道，「任务跑完必须弹窗提醒」的原要求不变；保留 F222 的 `DETACHED = 0x8 | 0x200 | 0x08000000`，黑窗不复活。

- **为什么改（老板原话依据）**：「实测本轮任务完成弹窗和巡检弹窗以 MessageBoxW 置顶盖在游戏窗口上，遮挡小地图，live_pos score 从 0.89 掉到 0.60、坐标冻结，扫描直接盲飞」；「睡觉无法点各种确定，都授权给你了」。

  - **病根**：老实现三个属性叠一起就是灾难——`MB_SETFOREGROUND` 抢前台（抢焦点会打断飞行窗口焦点）、`MB_TOPMOST` 一直压在最上层、`MB_OK` 必须人手点确定才消失。弹窗正好压住左上小地图区域，视觉定位读不到足够特征 → score 掉档、坐标冻结 → 按盲飞处理。

  - **口径**：提醒必须看得见（完成必弹窗照旧），但**提醒本身不允许破坏游戏画面可见性**；宁可少抢一点注意力，也不能再让 UI 遮挡成为定位失锁的原因。

- **影响文件**（1 个代码 + 4 份账）：`tasknotify.py` `CHANGELOG.md` `FEATURES.md` `DEV_NOTES.md` `output\任务日志_20261210.md`。

- **证据**：

  - `python -m py_compile tasknotify.py fill_sweep.py gap_sweep.py fly_sweep.py` → **COMPILE OK**。

  - `python check_funcs.py` → **OK 190 / MISS 0**（新增 F226 锚点 `AUTO_MS = 20000` / `WS_EX_NOACTIVATE = 0x08000000` / `TOPMOST_MS = 3000` / `MessageBoxTimeoutW` 全部命中）。

  - `python selfcheck.py`（全量）→ **PASS 5 / WARN 2 / FAIL 0**，报告见 `output\自检报告_20261210_154*.md`。

  - 弹窗形状自测：`python tasknotify.py "自测" "F226 弹窗自测"` → 右下角出现无标题栏小窗、不夺焦点、约 20s 自行消失（未点任何按钮）。

  - **未验证**：遵守「不要杀掉或重启当前 gap_sweep（PID 81460）」，本轮未重启真机扫描，弹窗在真机全屏游戏下是否完全不再影响 `live_pos` 留待老板下一轮验收。

- **回滚**：`fly_sweep\_backup_20261210_转场死循环\tasknotify.py` 为改前原件（同目录 `fill_sweep.py` 是 F224 前原件）；覆盖回去即恢复旧 `MessageBoxW` 行为。

- **关联规则（REQUIREMENTS 条号）**：不新增规则；属「任务完成必须提醒」与「不干扰游戏前台」两条既有口径的交集落实。

- **功能台账**：F226（新增）。**序号说明**：老板口语把这批里的弹窗项也叫「F225」，但 F225 已被 15:32 的贴界低效绕行修复占用（`fill_sweep.py::BOUND_MAX` / `gap_sweep` 跳过台账），故正式编号落 F226；`tasknotify.py` / `fill_sweep.py` 内注释里的「F225」只是口语指代，以本表与 `FEATURES.md` 为准。



## 2026-12-10 15:32 ｜ F225 ｜ 贴界低效绕行：目标压在地图边缘时连撞 6 段仍在绕圈，本格永不收口



- **类型**：修复（P1，真机空转：104 分钟限时被贴界绕行耗空）

- **改了什么**：

  1. `fill_sweep.py`：模块级新增 `LAST_REASON = ""`（`fill_cell()` 返回 False 的原因：`""` / `贴界放弃` / `卡死停滞`）。

  2. `fill_sweep.py::fill_cell()` 转场 `while` 内新增 `BOUND_MAX = 4` 贴界计数：`advance` 的 `why` 命中 `地图边界` / `红线贴界` / `贴边界` / `边界在前方` 且**实测位移 < 段长 50%** → 连续 4 段即判「目标压在地图边缘/界外，沿边绕行也进不去」→ `LAST_REASON='贴界放弃'` 并 `return False`；只要有 ≥50% 段长的正常推进就清零计数（不误伤偶发贴界的长转场）。

  3. `gap_sweep.py`：新增 `records\skip_<region>.json` 跳过台账（`load_skips()` / `add_skip()`，临时文件 + `os.replace` 原子写）；`todo` 生成后按台账过滤；`fill_cell` 失败且 `LAST_REASON` 属 `贴界放弃`/`卡死停滞` → 记台账后 `continue`，**不累加 `lost`、不触发 `_recover_lost_pos()` 自救、不断本区**。

- **为什么改（老板原话依据）**：「巡检…确认…是否出现 Traceback/卡死/长时间无新行/反复撞地图边界空转。若发现 BUG 或卡死，按项目铁律先备份再修代码」。

  - 现场证据（`temp\gap_run_xysg_1450.log`，15:24:37~15:26:31 连续 6 段，`转场` 行 194 条 / `到达地图边界` 9 次 / `MAP红线贴界` 14 次）：

    `段266m 得39m 剩266m 地图边界(沿边滑行142m，继续绕行)` → `段227m 得30m 剩227m` → `段197m 得23m` → `段173m 得2m` → `段171m 得40m` → `段132m 得60m`。

    每段都被红线守卫收手，沿边滑行挪开后又朝目标飞回去撞界，段长递减说明 `remain` 几乎不减、时间全耗在绕圈上。

  - 连带放大器：`gap_sweep` 原先把 `fill_cell` 的 False 一律当失锁 `lost += 1`，连续 2 格就 `_recover_lost_pos()` 白等 25s，3 格就「结束本区换传送点」——贴界格本身不可达，却被当成定位故障处理。

  - **口径**（沿用老板既有口径）：不硬顶地图边界、不贴边扫满；不可达格记账跳过，不做无意义绕圈。

- **影响文件**（2 个代码 + 3 份账）：`fill_sweep.py` `gap_sweep.py` `CHANGELOG.md` `FEATURES.md` `output\任务日志_20261210.md`。

- **证据**：

  - `python -m py_compile fill_sweep.py gap_sweep.py fly_sweep.py` → **COMPILE OK**。

  - `python selfcheck.py`（全量）→ **通过 PASS 5 / WARN 2 / FAIL 0**，报告 `output\自检报告_20261210_153325.md`。

  - 真机取证（只读探针 `temp\probe_mm_vis.py`，未点击）：`detect_minimap` 自动标定成功 `(120.5,102.9,r=76.9)`，`visibility_quadrants=(1.0,1.0,0.75,0.95)`、`minimap_visible=True`，`Tracker.step → 搜索中`。**排除**「小地图可见性误判」这一嫌疑：15:14~15:16 的 `可视=False` 是 `tp_teleport` 传送关图期间的真实遮挡；同时发现该判定对圆心/半径极敏感（偏 6px 或半径 ±10px 即翻 False），仅记录待议，本轮不改。

  - **未验证**：本轮改完即重启扫描，`贴界放弃` 是否真能把本格拉黑并换格、覆盖率是否上升，需看新日志出现「本格放弃（贴界放弃）→ 记入跳过台账」。

- **回滚**：`fly_sweep\_backup_20261210_1532_贴界放弃\` 有改后快照与 `README_F225.md`（含改动点与回滚说明）；回到 F224 前基线用 `_backup_20261210_151231_空转死循环修复\`。

- **关联规则（REQUIREMENTS 条号）**：不新增规则；属「不硬顶边界」既有口径的代码落实。

- **功能台账**：F225（新增，序号接 F224）。



## 2026-12-10 15:16 ｜ F224 ｜ 转场零位移死循环：`段4m 得0m 剩4m 到位` 无限刷屏



- **类型**：修复（P0，真机空转：4 分钟原地按 W 不动）

- **改了什么**：`fill_sweep.py::fill_cell()` 转场段两级拦截：① `remain <= ARRIVE_EPS(12m)` 直接按到位收尾（这种段本来就在到位容差内，没有推进意义）；② 连续 `STALL_MAX=3` 段实测位移 `<1m` 且 `advance` 未自报「卡死」→ 打印连续次数 / 实测位移 / 当前坐标后 `return False`，交上层换目标或自救；③ 只要 `>=1m` 正常位移立即清零停滞计数。

- **为什么改（老板原话依据）**：「若发现 BUG 或卡死…修完跑 py_compile 和 selfcheck.py」。

  - 现场证据：`temp\gap_run_xysg_1450.log` 中 `转场 段4m 得0m 剩4m 到位` 出现 **160 次**（14:56:29~15:06:20），`得0m` 共 167 次，区间伴随 `测速跳过：离红线 19m < 120m`，坐标冻结 `(6656,4066)`。

  - **病根**：`Pilot.advance()` 的到位判据是 `gone >= meters - ARRIVE_EPS`（`fly_sweep.py:178`，`ARRIVE_EPS=12.0`），所以**段长 ≤12m 必然判「到位」**；而外层 `remain -= got_m`，`got_m` 实测 0 → `remain` 一点都不减 → 无限重发同一段 4m。原逻辑只拦 `卡死` 关键词，拦不住这条。

- **影响文件**（1 个代码 + 3 份账）：`fill_sweep.py` `CHANGELOG.md` `FEATURES.md` `output\任务日志_20261210.md`。

- **证据**：`py_compile fill_sweep.py gap_sweep.py fly_sweep.py` → COMPILE OK；`selfcheck.py` 通过 PASS 5 / WARN 2 / FAIL 0（`output\自检报告_20261210_151651.md`）。

- **回滚**：`_backup_20261210_151231_空转死循环修复\` 内 `fill_sweep.py` / `gap_sweep.py` / `fly_sweep.py` 为改前原件。

- **关联规则（REQUIREMENTS 条号）**：不新增规则。

- **功能台账**：F224（新增，序号接 F223）。



## 2026-12-10 14:3x ｜ F223 ｜ 传送脱困「区域硬编码」P0 修复：`tp_escape` 写死 `zone="fls"`，xysg 补扫时紧急脱困永远失败



- **类型**：修复（P0，真机卡死：扫描停在地图边界死循环）

- **改了什么**：

  1. `fly_sweep.py`：新增 `_tp_zone_keys()`（读 `marks/tp_truth.json` 的 `maps` 键并缓存，防写错区域）+ `_live_region(default="fls")`，返回 `(zone, 来源)`。取值优先级：**① `locate_source.last_local_ok()` 返回 `pos` 的 `region`**（视觉定位真值，且必须命中 `maps` 合法键）→ **② 模块 `_cur_region()`**（`--region` 落到 `REGION_CODE`）→ **③ 兜底 `"fls"`**。

  2. `fly_sweep.py::Pilot.tp_escape()`（约 4440 行）：`tp_teleport.do_teleport(max_try=3, near=_near, zone="fls", by_name=True)` → `zone=_zone`，并在调用前 `log("   传送脱困区域：%s（来源 %s）")`，事后查账不用猜用了哪张底图。

  3. `tp_ring.py`：模块全局 `ZONE = "xysg"`，`main()` 里按 `--region` 落值；319 行贴边自救、582 行新链路失败回退的两处 `TP.do_teleport(...)` 显式传 `zone=ZONE`（原先吃默认值 `"fls"`）。

  4. `tp_teleport.py`：命令行 `go` 模式支持 `--zone=xxx`（原先只有 `--max/--boss/--dry/--no-hist`，手动单跑必然 fls）。

  5. `fly_sweep.py::local_state()`：视觉定位解里带 `region` 时同步写进返回的 `d["region"]`（原先固定用 `_cur_region()`），避免「`--region` 与真机区域不一致」时同一进程出现两套区域口径。

  6. `fly_sweep.py` 开扫前「扫图日自检」：`_sweep_day_probe("fls")` → `_sweep_day_probe(_cur_region())`。原写死 fls，在 xysg 跑打印的是弗利斯的已扫百分比（读数骗人，只影响这一行日志）。**该行是 F72 的锚点，已同步改 F72 台账锚点**（`_sweep_day_probe("fls")` → `_sweep_day_probe(_cur_region())`），不是老功能被删。

- **为什么改（老板原话依据）**：「继续之前的一件扫荡，争取跑通」「你结合上下文解决一件扫荡过程中的BUG，遇到问题自己直接解决」。

  - 现场链路：真机补扫区域是 `xysg`，`tp_escape` 里写死 `zone="fls"` → `teleport_by_name(zone="fls")` → `tp_goto.goto("fls", ...)` 用**弗利斯**底图去配准新芽山谷小地图 → `temp\sift_fls_tpname_*` 全部 `inliers=0` → 名册直传全灭、模板扫描也救不回来 → **紧急传送脱困 100% 失败** → `bound_sweep` 判界后想传送脱身却被弹回原地，卡边界死循环。

  - 关键认知：`tp_teleport.do_teleport(zone="fls")`、`teleport_by_name(zone="fls")`、`truth_points(zone="fls")` **三处默认值都是 fls**，所以「调用方不传 zone」等价于「默认在弗利斯跑」；本机 `tp_truth.json` 的 `maps` 只有 `fls`/`xysg` 两个键，区域传错不是降级、是直接不命中。

- **影响文件**（3 个代码 + 4 份账）：`fly_sweep.py` `tp_ring.py` `tp_teleport.py` `CHANGELOG.md` `FEATURES.md`（含 F223 新增行与 F72 锚点同步）`DEV_NOTES.md` `output\任务日志_20261210.md`。

- **同类点审计结论**（全项目 `do_teleport` / `tp_goto.goto` 活代码调用点，AST 正则两遍扫）：

  - `fly_sweep.py::_tp_relocate_scan` 的 `tp_goto.goto(grp, nm)`：`grp` 来自 `region.get("group")`，`tc-101000`(xysg)/`tc-100000`(fls) 会经 `region_map.REGION_GROUPS` 反查成地图代号，与 `maps` 键一致 → **无硬编码问题**。

  - `tp_ring.py` 319/582 行两处未传 zone → **本次已修**。

  - `tp_teleport.py::__main__` 的 `go` 模式 → **本次已补 `--zone=`**。

  - 其余命中项是函数默认参数、诊断脚本或 `_backup_*` / 归档目录里的历史副本，一律不动。

- **证据**：

  - `python -m py_compile fly_sweep.py tp_ring.py tp_teleport.py` → **PY_COMPILE OK**。

  - `python check_funcs.py` → **OK 187 / MISS 0**（F223 的 5 个锚点 `_live_region` / `_tp_zone_keys` / `传送脱困区域：%s（来源 %s）` / `ZONE = "xysg"` / `zone=ZONE` / `--zone=` 全部命中），根目录覆盖正常。中途因改 `_sweep_day_probe` 曾令 F72 锚点 MISS 1，**同步 F72 台账锚点后复跑回到 MISS 0**（属锚点搬家，非功能删除）。

  - **离线功能验证**（不碰游戏窗口，`do_teleport` 打桩）：`_live_region()` 四分支逐条跑通 —— ① 视觉定位认成 `fls` → 返回 `('fls','locate_source.last_local_ok')`（真值优先）；② 定位给无底图的 `xll` → 被合法键过滤、回落 `('xysg','_cur_region')`；③ 定位无解且 `_cur_region` 抛异常 → `('fls','默认兜底')`；④ 复原环境 → `('xysg','_cur_region')`。`tp_teleport.py go` 解析：`--zone=xysg`→`xysg`、无 `--zone`→`fls`（历史兼容）、`--zone=` 空值→`fls`、`--boss`→`force_boss=True`。

  - `python selfcheck.py`（全量）→ **通过 PASS 5 / WARN 2 / FAIL 0**，报告 `output\自检报告_20261210_144454.md`；「台账锚点」全命中、「记账完整性」判「今天改了 23 个代码文件，三份账同步到位」。

  - **未验证**：遵守老板「不要重启或杀掉正在运行的 `gap_sweep`（PID 75016）」，本轮**未跑真机扫描**，脱困是否真能飞出去、`inliers` 是否恢复正常，留待老板下一轮真机验收（日志里看「传送脱困区域：xysg（来源 locate_source.last_local_ok）」即说明走对底图）。

- **回滚**：`fly_sweep\_backup_20261210_区域硬编码\` 有改动前的 `fly_sweep.py` / `tp_ring.py` / `tp_teleport.py` 与三份台账原件，覆盖回去即恢复。

- **关联规则（REQUIREMENTS 条号）**：〇N（子进程规范）不涉及；本条属「区域口径单一来源」修复，按现有「大地图代号由 `--region` 决定的单一来源」口径执行，未新增规则。

- **功能台账**：F223（新增，序号接 F222）。



## 2026-12-10 13:4x ｜ F222 ｜ 扫图时弹出一堆黑窗口：console 子进程未抑制窗口（P0 事故修复）



- **类型**：修复（P0，老板当场喊「紧急停止」）

- **改了什么**：

  1. `mapsafe.py`：新增 `NO_WINDOW = 0x08000000`；`sift()` 里高频起 `reg_sift.py` 的 `subprocess.run` 补 `creationflags=NO_WINDOW`（**主病根**）。

  2. `tasknotify.py`：`DETACHED = 0x00000008 | 0x00000200` → 追加 `| 0x08000000`（**第二病根**：只有 `DETACHED_PROCESS`，它只脱离父控制台、不抑制窗口）。

  3. `gap_sweep.py`：新增 `console_guard()`，`main()` 开头调用——**没有控制台时**才 `AllocConsole()` 再 `ShowWindow(hwnd, 0)`（已有控制台说明是老板自己开的终端，一律不碰，免得不小心把人家窗口藏了）。扫描进程从此**始终持一个隐藏控制台**，以后新加的代码就算忘了加 flags，子进程也只继承隐藏控制台，不再新建可见黑窗（兜底，不替代第 1 条）。

  4. 辅助/自检/看门狗链同样补齐 `creationflags=0x08000000`：`apm_guard.py`(2 处 powershell) / `apm_clear_sweep.py`(tasklist + 2×taskkill) / `apm_day_clear.py`(tasklist) / `sparkle_watch.py`(apm_day_clear) / `selfcheck.py`(4 处探针) / `zoom_limits.py` / `diag3.py` / `tp_recover.py` / `tp_probe_panel.py` / `tp_ring_live.py`。

- **为什么改（老板原话依据）**：「紧急停止，刚才弹出好多黑窗口，是什么原因，是你操作的就继续，是BUG就解决」。

  - 现场：`gap_sweep.py`（PID 82168）由助手界面拉起，界面用 `0x00000200|0x08000000` 启动，所以扫描进程**本身没有可见控制台**；而 `mapsafe.sift()` 在传送/地图判定里 **1~3 秒一次** 裸起 `reg_sift.py`（console 程序、无 flags）——父进程没有控制台，Windows 就给每个 console 子进程**新建一个自己的 console 窗口**，于是屏幕上连续冒黑窗。杀掉扫描进程后无新增 conhost，与「黑窗来自该进程树」一致。

  - 关键认知（本轮实测，不是推测）：`DETACHED_PROCESS(0x8)` **不等于**「无窗口」，它只表示新进程不继承父控制台；console 程序照样会拿到一个新的**可见**控制台。抑制窗口只有 `CREATE_NO_WINDOW(0x08000000)` 或 `STARTUPINFO` 的 `STARTF_USESHOWWINDOW / SW_HIDE` 这两条路。

- **影响文件**（13 个）：`mapsafe.py` `tasknotify.py` `gap_sweep.py` `apm_guard.py` `apm_clear_sweep.py` `apm_day_clear.py` `sparkle_watch.py` `selfcheck.py` `zoom_limits.py` `diag3.py` `tp_recover.py` `tp_probe_panel.py` `tp_ring_live.py`（全在 `fly_sweep\`）。`助手界面.pyw` **未改**：其 `Popen` 启动点本来就带 `0x08000000`；`:2294` 的 `cmd /k` 是老板要看的「在控制台打开」调试入口，故意保留。

- **证据**：

  - 对照实验（父进程 `pythonw.exe` = 无控制台；子进程用 console 版 `python.exe`，与 `reg_sift.py` 同类）：**不守卫** 3 次 spawn → 3 个互不相同 hwnd、`IsWindowVisible=1`（=3 个可见黑窗）；**加 `console_guard()`** → 3 次全部复用父进程那个 hwnd(20448244)、`visible=0`（=0 个黑窗）。脚本与输出：`temp\guard_probe2.py`、`guard_probe_out_raw.json`、`guard_probe_out_guard.json`。

  - 静态审计（`temp\audit_spawn.py`，AST 扫全树 `subprocess.run/Popen/call/check_output/check_call`、`os.system/popen/startfile`）：修复前 25 处命中，修复后**除 `.bak` 备份文件与 `cmd /k` 豁免项外 0 处漏抑制**。

  - 自检：`python check_funcs.py` → **OK 185 / MISS 0**、根目录覆盖正常；`python selfcheck.py`（全量）→ **通过 PASS 5 / WARN 2 / FAIL 0**，报告 `output\自检报告_20261210_134000.md`。

  - **未验证**：遵守「不要再启动真机扫描」，本轮未跑 `gap_sweep.py --run` 复核黑窗是否全消，留给老板真机验收。

- **回滚**：`fly_sweep\_backup_20261210_黑窗修复\` 有 13 份改动前原件（同名 .py），覆盖回去即恢复。

- **关联规则（REQUIREMENTS 条号）**：〇N（本轮新增「子进程不得弹黑窗」）。

- **功能台账**：F222（新增，序号接 F221）。



## 2026-12-10 13:0x ｜ F221 ｜ 一键扫荡「闸门过了就崩」的补扫 P0 真修：`load_paint()` 三级降级 + 自动限时 + 阈值 0 日志口径



> 背景：老板「改，让大肥鱼出方案，审核，争取把一件扫荡BUG修了」。上一轮只查证没动代码，本轮真改。方案由大肥鱼（`bridge.py` → `deepseek-v4-pro`）出 + 对抗审计，最终代码按审计意见人工定稿（模型原样输出被截断，不照抄）。



### F221-a `gap_sweep.load_paint()` P0：硬读已停写的 explored png → `SystemExit`

- 类型：修复（口径反转：`src` 语义收窄、`SystemExit` 取消）

- 改了什么：三级降级，与 F212 `fill_sweep.load_cov()` 同口径——①首选 `block_done._paint()`（`marks/explore_live.json` + `mapcore/data/user.json`，按 04:00 日界，与 UI 地图同源）；②退废弃 `mapcore/data/explored/<region>.png`；③都没有则返回 `np.zeros((512,512), bool)`，**不再 `SystemExit`**。`meta` 三键 `painted_pct/src/snapshot` 全保留，新增 `degraded/why/src_desc`；`src` **保持可当路径用**（快照或旧 png），数据源描述另放 `src_desc`（大肥鱼审计第 5 条：`src` 改成描述串会打断下游）。同一 region「取不到黄层」告警只打一次（`_PAINT_WARNED`），避免热循环刷屏。

- 为什么改：2026-12-08 内置化后**没有任何脚本再写** `data/explored/<region>.png`（F203/F212 注释均已写明），而 `_sweep_gate()` 判不达标后会插 `gap_sweep.py --region X --run` 补扫 → 开工即 `SystemExit：内置覆盖图不存在` → 一键扫荡的「补扫 → 切图」整段死掉。

- 影响文件：`fly_sweep\gap_sweep.py`（仅 `load_paint()` 内部 + `main()` 计划 JSON/main 尾部；5 处调用点、`save_snapshot` 参数、`fill_cell` 自救逻辑 F96 全部未动）

- 证据：`gap_sweep.py --dry-run --region xysg` exit=0、涂抹 33.28%、16 个辖区 219 格（数据源 `marks\explore\explore_xysg_20261210_125455_386.png`）；`--region fls` exit=0、10.57%、17 辖区 518 格；降级三路径单测（live 正常 / live 无数据且 png 不存在 / `_paint` 抛异常）均返回 bool[512,512] 且 `degraded=True` 不崩；`save_snapshot=True` 能落盘并回填 `snapshot`。

- 回滚：`gap_sweep.py.bak_20261210_124653`



### F221-b P1：UI 补扫不再无限时长（不传 `--minutes` 时自动限时）

- 类型：修复（行为口径新增）

- 改了什么：`main()` 在 `a.run and not a.minutes` 时按待扫格数自动给上限 `max(20, min(120, 待扫格数 * 0.5))` 分钟，并打一行 `[gap] 未指定 --minutes：待扫 N 格，自动限时 M 分钟`；显式 `--minutes` 仍然优先。`助手界面.pyw` 的补扫命令**未改**（仍是 `gap_sweep.py --region X --run`），兜底放在脚本内，UI 不传参也生效。

- 为什么改：UI 补扫每图只补 1 轮且不带 `--minutes`，默认 0 = 不限时；黄层正常时 fls 也有 518 个未扫格（大格 256m），跑不完就一直挂着，后面几张图全排队。按 0.5 分钟/格估：xysg 219 格 ≈ 109 分钟、fls 518 格 → 封顶 120 分钟。

- 证据：限时分支只在 `--run` 时生效，本轮 dry-run 不触发；`py_compile` rc=0；待真机一轮跑完再看日志里那行 `[gap] 未指定 --minutes`（未验证）。

- 回滚：同 F221-a（同一文件同一备份）



### F221-c P2：`--thr 0` 的失真计数

- 类型：修复

- 改了什么：`block_done.report()` 在 `gate=False`（阈值 0）时不再打「辖区：N/N 达标（最低 0%）」，改打「闸门关闭（阈值 0）：不判达标；整图黄区 X%、辖区 N 个、704 小块 M 个仅作参考」。`line_of()` 原本就已是「已完成率闸门（阈值 0，不判）」，未动；UI `_sweep_gate()` 在 `thr<=0` 早退，也不受影响。

- 证据：`block_done.py --region xysg --thr 0` 末行输出实测为「闸门关闭（阈值 0）：不判达标；整图黄区 50.65%，辖区 27 个、704 小块 99 个仅作参考」。

- 回滚：`block_done.py.bak_20261210_124653`



### 三级降级后的口径差异（防止再混淆）

- `gap_sweep` 的 `painted_pct` 是**整图 512²** 口径（xysg 33.28%）；`block_done` 的 `region_pct` 是**有效格**口径（xysg 50.65%）。两个数不一样不是 bug。

- `degraded=True` 表示「没拿到黄层，这份计划等于整图重扫」，不是「整图都扫完了」；只有 `degraded=False` 时 `painted_pct` 才有比较意义。



## 2026-12-10 00:1x ｜ F205 / F206 / F207 ｜ 老板真机一轮（区块完成率填 0）后的三项未落实问题



> 背景：老板「扫荡区域改成 0，人物在自动扫图」跑完一轮，报三项：①S 跑法升/降高度不一致，持续飞高后向地面俯冲卡住（已手动停）；②还是飞行前切换人物 123；③还是扫图前按 M 查看大地图。老板原话：「回想上几回对话，我应该都要求你改了，但是没有」。



### F205 S 跑法升降不对称（结构性缺口，非调参）

- **证据**：`output/fly_sweep_20261209_235016.log` —— 天空 88~94% 连续多段；`🖱 天空救急：镜头朝天 94% → 单发低头 90px（锁视角，不做闭环）` 反复出现（只改视角不改高度）；`⤒ 原地升高起飞 0.90s` 7 次；切人耗时 5.0/7.2/7.6/7.7/10.9s；收尾 `低速 2.2/7.9/9.5 m/s（疑似贴地失速）`→卡住。

- **根因**：抬升侧整段级大动作（0.90s/1.10s）vs 压降侧 0.50s 单拍 + 四道拦截；且 F200 让 `hold_alt()` 在 S 模式整体 return，**旧口径里唯一的欠账消费者 `alt_near_trim`/`_hold_mid` 一起停摆**，`_lift_debt` 只进不出。

- **改法**：`s_run_tick` 的 CTRL 拍消费欠账（`ALT_DEBT_GAIN` 换算，上限 `S_DEBT_HOLD_MAX=1.20`）；天空 ≥ `S_SKY_FORCE=0.88` 给满；`takeoff()` 软起手欠账 >1.2s 时跳过（force 不受限）。

- **回滚**：`temp\bak_f205\fly_sweep.py.bak`。



### F206 飞行前切人 123

- **根因**：段起手那次 `refresh_ui` 跑在 `key_down(VK["W"])` 之前，keep_w 此时无 W 可保，等于站着切一整轮。

- **改法**：删掉段起手调用（只顺延 `_ui_next` 1.5s），保留「飞行中定期」；`UI_REFRESH_CYCLES 4→3`、`UI_REFRESH_PAUSE 1.00→0.45`（4.7s → 约 2.0s）。

- **回滚**：同上备份。



### F207 扫图前按 M 查看大地图

- **根因**：`_stages()` 中 `cur = now_reg`，判不出图（None）→ 第一张必然插 `homegate.py switch`（按 M 翻大地图 20~40s），这不是定位而是切图。

- **改法**：`_player_region()` 增加 `region_map.find_region` + `point_in_poly` 坐标级判图；判不出 → `blind=True` 就地开扫，仅一键扫荡换到另一张图才 homegate。

- **回滚**：`temp\bak_f205\助手界面.pyw.bak`。



### 体检

- `check_funcs.py`：全部命中（168 项无 MISS）。

- `selfcheck.py`：见 `output/自检报告_20261210_*`。

- 语法：`py_compile` 两文件均 OK。



## 2026-12-09 23:00 · F203 一键扫荡加「区块完成率」闸门（每传送点辖区黄区 ≥90% 才算扫完）+ F202 F200 转场压降副作用挂账进索引



- 类型：**功能新增（判定层）+ 文档挂账**

- 改了什么：

  - **F202（只登记，不改代码）**：`FEATURES.md` 新增挂账条目「F200 转场压降副作用」，标题/参数写入可搜索关键词 `撞山 / 蹭树 / 压降 / 转场副作用 / 侧刮 / 软限位`；同时 `F200` 行尾注明「副作用已挂账 → 见 F202」。条目内固定**复现与回退顺序**（先取消 S 跑法复飞 → 再 `--mode high` 复核 → 两步都不撞才排除地基）与三个**未实施改法候选**（转场压降软限位 / 转场段按地形门控天空判据 / 撞障落 jsonl 学影子台）。

  - **F203-新增 `fly_sweep/block_done.py`**：`assess(region, thr=90, unit="node", block=704, top=8)` 复用 `node_plan.build()` 的区块划分，只做判定；CLI 支持 `--region/--thr/--unit node|block/--block/--top/--json`；退出码 `0`=全部达标、`1`=有辖区不达标、`2`=算不出。

  - **F203-`node_plan.build()` 加 `cov=None` 注入口**：允许外部把黄层布尔数组直接注进去，不再强制走 `data/explored/<region>.png`（那份 png 自 2026-12-08 内置化后已无人写）。分区/切块/统计口径**一字未改**，仍归 F112。

  - **F203-黄层真源改写**：`block_done.py::_paint()` 直接读 `mapcore/data/user.json` 的 `explored[region]` ⊕ `marks/explore_live.json` 的 `regions[region]`，各自按 04:00 游戏日过滤后 OR 合并，再 `zlib+base64 → np.unpackbits → 512×512 bool`；**不 import `embed_map`**，绕开 `mapcore/bsm/render.py:233` 的 `return image, *offset`（3.8+ 语法，主链 3.7.6 直接 `SyntaxError`）。

  - **F203-助手界面接入**：新增 `self.block_thr = tk.StringVar(value="90")`（运行页设置项「区块完成率 ≥ __ %」，填 0=不判）、`_thr()`、`_sweep_gate(reg)`、`self._gate_retry`/`_gate_report`/`_cur_reg`；`_stages()` 队列元素扩成四元组并携带归属 region；`_done()` 在返回码 0 后过闸门，不达标**就地补扫 1 轮**，仍不达标收队不切图；`_finish()` 弹窗展示各图完成率判定。

  - `助手配置.json` 增 `block_thr` 读写。

- 为什么改（老板原话依据）：

  > 「F200 副作用挂账先登记索引，以后好搜索改。一件扫荡的地图完成率，设置为每个区块黄区占据90%就默认完成吧，加个设置选项。」

  - 挂账依据：上一轮只在对话里写了「F200 副作用挂账」，`FEATURES.md` 里搜不到，等于以后改的时候没有入口——老板要的是能搜、能定位到改法。

  - 完成率依据：F201 的「扫完」判据是**脚本正常退出**，跟黄区覆盖没有关系，扫得再稀也切图；老板要的是按「每个区块黄区占据 90%」当完成线，并且要能在界面上改。

- 影响文件：`fly_sweep/block_done.py`（新增）、`fly_sweep/node_plan.py`、`助手界面.pyw`、`FEATURES.md`、`CHANGELOG.md`、`DEV_NOTES.md`、`REQUIREMENTS.md`、`output/任务日志_20261209.md`

- 证据：

  - `py_compile`：`助手界面.pyw`、`block_done.py`、`node_plan.py` 全部 OK。

  - `check_funcs.py`：`结果：OK 167 / MISS 0`（F202/F203 共 9 个锚点全部命中）。

  - `selfcheck.py`：`PASS 5 / WARN 2 / FAIL 0`，结论「通过」；报告 `output\自检报告_20261209_230109.md`。

  - `feat_index.py`：`feat_index.py F203`、`feat_index.py 撞山` 均能命中新条目（关键词检索已验证）。

  - 真实数据（2026-12-09 22:5x 现场黄层）：`block_done.py --region xysg --thr 90 --json` → 全图黄区 **7.32%**、27 个传送点辖区仅 **1** 个 ≥90%、86 个 704 小块 3 个达标，RC=1；`--region fls` → 全图 **4.47%**、23 个辖区 **0** 个达标、108 块 0 个达标，RC=1。说明闸门确实会拦住切图（当日黄层很浅），不是恒真放行。

- 未做（明确挂账，不许写成已完成）：

  - 真机一键扫荡**过闸门后的补扫与切图全流程**未跑（需游戏在线）；当前只验证到「算得出、判得准、会拦」。

  - `unit=block` 粒度只作细粒缺口定位用，未在闸门上实跑（704 小块当闸门几乎永不达标，故默认 `node`）。

  - `mapcore/bsm/render.py:233` 的 3.8+ 语法未修（本轮绕过，不修）；修它会牵动 `embed_map`/`Explorer` 全链，另开项。

  - 界面需重启才加载新代码。

- 回滚：`_backup_20261209_2245_扫荡完成率\`（改前快照：`助手界面.pyw`、`FEATURES.md`、`CHANGELOG.md`、`DEV_NOTES.md`、`REQUIREMENTS.md`、`output/任务日志_20261209.md`）；或把 `block_thr` 填 `0` 即退回 F201 旧口径（无需回滚代码）。

- 关联规则（REQUIREMENTS 条号）：〇P（切图与扫荡）、台账同步条

- 功能台账：**F203（新增，生效）**、**F202（新增，生效，纯挂账无代码）**；F112（分区口径，未改）、F201（扫完判据被 F203 升级）



---



## 2026-12-09 22:35 · F197 近地巡航改「降—呼吸抬」（F195 口径作废）+ F194 抢夺命令对象查清



- 类型：**口径反转 + 功能作废 + 文档（F194 只查清未落地）**

- 改了什么：

  - **F197（代码）**：`fly_sweep.py::alt_near_trim()` 新增呼吸抬升相位。参数区新增 `ALT_NEAR_BREATH = 3`（每降 N 次补 1 次轻抬，0=退回旧口径）、`ALT_NEAR_LIFT = 0.20`（秒）、`ALT_NEAR_LIFT_CAP = 2`（连续抬升上限）。

    触发条件 `tick % ALT_NEAR_BREATH == 0 and _near_lift_n < ALT_NEAR_LIFT_CAP` → 按 SPACE `ALT_NEAR_LIFT` 秒 → **不写 `_lift_debt`**（写了下一拍就被 CTRL 还回去，等于白抬）→ 清 `_near_blind` → 记日志「高度纠正：近地巡航呼吸抬升 0.20s（第 N 次，已压降 M 次，回收高度防单向沉底）」；配额用完 `_near_lift_n=0` 继续正常压降。

    命中闪光 UI（`seen_dt < ALT_VISIBLE_SEC`）时 `_near_tick` 与 `_near_lift_n` 一并复位，避免高度合格后相位残留。

  - 参数区注释、`alt_near_trim()` docstring 第 5 条、主循环注释、两处启动日志（`高度策略：近地巡航（降—呼吸抬…`）同步改写，**不再出现「只降不抬」字样**。

  - **F195 作废**：上一轮「F195 被 S 跑法覆盖就取消」的判断撤回，改为按 UI 勾选状态理解（详见下方「为什么改」）。

  - **F194 未落地**：本轮只把「判断什么 / 谁在抢命令」查清并记进 `DEV_NOTES.md`，不改代码（等老板定是否加原子锁）。

- 为什么改（老板原话依据）：

  > 「索引了，近地巡航只降不抬处理了 。 F195 被 S 跑法覆盖就取消，UI 界面不是有个勾起 S 跑法的功能，我之前命令就是勾起 S 跑法后替换旧的跑法，取消就继续旧的跑法」

  - F197 依据：`ALT_NEAR_EVERY=6.0s` 每拍只按 CTRL，抬升只由贴地保护/盲降冷却/停滞自救偶发触发，且抬完记账被下一拍还回 → 高度单向下漂 → 贴地 → 地形顶住 → 「低空受阻 0.0 m/s @3m」「推进/逃逸超时」。单向只降本身就是贴地的成因之一，必须闭环。

  - F195 依据：`助手界面.pyw` 勾「S 跑法」→ 命令追加 `--s-run --s-run-mode cover/fast` → `S_RUN_ENABLE=True` → `hold_alt()` 低空段整体 return 让位给 `s_run_tick()`；取消勾选 → 不传 `--s-run` → 继续旧 `alt_near_trim()`。所以「覆盖」是 UI 勾选决定的跑法替换，不是「出问题就取消」，也不是失败兜底。F195 三条（航向未知 / 兜底 34 / 里程回退）属于**未勾 S 跑法时旧跑法**的 F53/F60 老账。

- 影响文件：`fly_sweep.py`、`FEATURES.md`、`CHANGELOG.md`、`DEV_NOTES.md`、`output/任务日志_20261209.md`

- 证据：

  - `python -c "import py_compile; py_compile.compile('fly_sweep.py', doraise=True)"` → COMPILE OK

  - `python check_funcs.py` → **全部命中**（OK 160 / MISS 0；F197 四个锚点 `ALT_NEAR_BREATH = 3`、`ALT_NEAR_LIFT = 0.20`、`ALT_NEAR_LIFT_CAP = 2`、`近地巡航呼吸抬升` 均命中）

  - `python feat_audit.py --miss` → 全部命中，无「疑似漏记」

  - `grep 只降不抬`：源码仅剩 F197 注释里的历史说明与 `_backup_*`/`temp/bak_*` 备份文件；`CHANGELOG.md:39,50`、`DEV_NOTES.md:366`、`REQUIREMENTS.md:708` 为历史记录（按「只追加不改历史」保留）

- 回滚：`fly_sweep\_backup_20261209_近地巡航呼吸\`（`fly_sweep.py` + 四份台账，改前快照）；或把 `ALT_NEAR_BREATH` 置 0 即退回旧「只降不抬」（无需回滚代码）

- 关联规则（REQUIREMENTS 条号）：台账同步条、〇I（单软件单进程/内置定位）

- 功能台账：**F197（新增，生效）**；**F195 登记为「作废」**（口径撤回留痕，防以后复活）；F194 暂不入台账（无代码）



---



## 2026-12-09 22:10 · F196 锁视角零俯仰：PITCH_PX 归零 + 关掉贴地俯视下俯支路（F190 暂停）



- 类型：**口径反转 + 阈值调整**

- 改了什么：

  - `fly_sweep.py::PITCH_PX` **55 → 0**。所有「抬头/低头配合」调用点（`_hold_mid` 的 ±0.7 倍、`danger_lift`、`_lift_push`、转场前爬升 `pitch(-PITCH_PX)`、开局爬升）全部变成 `pitch(0)`。

  - `fly_sweep.py::pitch()` 函数头加 `if not int(px): return`——**不发鼠标事件、不写拦截日志**。原来锁视角下每段都刷的「🔒 锁视角：拦下俯仰 -55px」不再出现。

  - `fly_sweep.py::VIEW_LOCK_GROUND` **True → False**（F190 贴地俯视支路暂停；`pitch_ground_view()` 代码保留，开关一改即复活）。

  - 顺带删除 `refresh_ui()` 里 `return True` 之后的 **46 行死代码**（第 728~773 行旧版重复实现，无 `guard` 参数、日志无「飞行中不松W」；不可达但极易被后来者当成现行版本改错）。

  - **保留** `PITCH_DOWN_PX = 90` 天空救急路径（`pitch_level()` / `sky_trim()` 的 `force=True` 单发低头）。

- 为什么改（老板原话依据）：

  > 「锁视角：拦下俯仰 -55px（高度只用 SPACE/CTRL）改为 0，或则合适的。这样不会下降，这次大量贴地面。」

  核实：**拦下本身不产生下降**（`-55px` 是抬头请求，被拦后只按 SPACE 爬升）。真机 S v52（21:0x）贴地的实际来源是另外两条：① F190 贴地俯视在低空段反复 `force` 下俯 45px，视角越低头、地形越早顶住机头；② 近地巡航「只降不抬」（`ALT_NEAR_EVERY=6.0s` 微降）持续压高度。

  本次把 ① 关掉 + ② 的俯仰配合全部归零，让「垂直视角」彻底变成只读项；②的高度节拍本轮不动（见下方「未做」）。

- 影响文件：`fly_sweep.py`、`FEATURES.md`

- 证据：

  - `python -c "import py_compile; py_compile.compile('fly_sweep.py', doraise=True)"` 通过。

  - `grep PITCH_PX` → `761: PITCH_PX = 0`；`grep VIEW_LOCK_GROUND` → `783: VIEW_LOCK_GROUND = False`；`pitch()` 早退在 3288~3289 行。

  - `python check_funcs.py`：**OK 159 / MISS 0**（改前 MISS 1 = F190 锚点 `VIEW_LOCK_GROUND = True`；已随台账改写同步）。

  - 死代码删除核对：原 728~773 行整段位于 `refresh_ui()` 的 `return True` 之后，静态不可达。

- 回滚：`fly_sweep\_backup_20261209_锁视角零俯仰\fly_sweep.py`（`PITCH_PX=55`、`VIEW_LOCK_GROUND=True`、含 46 行死代码）。

- 关联规则（REQUIREMENTS 条号）：〇I（内置定位/单软件单进程不受影响）；F167 锁视角口径、F190 贴地俯视。

- 功能台账：**F196（新增）**；**F190 标「暂停」**（锚点由 `VIEW_LOCK_GROUND = True` 改为 `= False`）；F167 备注追加 F196 归零说明。

- **未做/待老板定**：近地巡航「只降不抬」（`ALT_NEAR_EVERY` 微降 + 每 4 次深降）本轮未动——若贴地仍复现，这是下一个该改的点（改为「维持高度 / 低空只抬不降」）。



## 2026-12-09 21:15 · 台账章节修正：F146~F193 不再被归为「E. 作废项」＋ S v52 真机验收结论



- 类型：**文档（台账结构修正，零代码变更）**

- 改了什么：`FEATURES.md` 在 F146 行前插入 `## H. 功能条目（F146 起：2026-12-08 ~ 12-09 批次）` 章节标题与表头；F146~F193 共 32 条从此归档到 H 段。

- 为什么改：`feat_index.py::parse()` 按「最近一个 `## ` 标题」判定条目归属。旧文件里 F146~F193 这段表格紧接在 `## E. 作废项` 之后、且中间无新章节标题，导致 `python feat_index.py F189` 把 **S 跑法 v52（生效）** 报成「E. 作废项（留档，防止复活）」，查索引会误判为已作废功能。

- 影响文件：`FEATURES.md`（仅结构）、重新生成的 `功能清单.md` / `功能关联表.md`

- 证据：修正前 `功能清单.md` 显示 `### E. 作废项（留档，防止复活）（40）`；修正后 `（8）`（X01~X08）+ `### H. 功能条目（F146 起…）（32）`；`feat_index.py --md` 输出「生效 160 / 合计 181」不变；`check_funcs.py` 全部锚点命中。

- 回滚：`_backup_20261209_台账章节修正/FEATURES.md` 覆盖回去即可。

- 关联规则（REQUIREMENTS 条号）：台账同步条（改代码前查索引 / 改完同步台账）

- 功能台账：无新增功能，仅修正 F189 等 32 条的章节归属



### 同轮验收记录（S 跑法 v52 真机实飞，不构成代码变更）



- 启动：`--mm-scan 10 --leg 200 --lane 120 --mode low --region xysg --no-egg --s-run --s-run-mode cover`

- v52 参数口径已在真机落地：`S 跑法 v52：全覆盖型｜段长 246m → 1 个 S（半波 123m，按实测 51 m/s 自适应放大），摆幅 36m（斜率 0.29 ≈ 17°），脉冲 A/D 1.20s、升降 0.50s、起伏 0.22s`；一次实飞命中 23 次，斜率覆盖 0.29 / 0.31 / 0.36 / 0.44 / 0.48 / 0.55 / 0.58（0.58 即 `SLOPE_TARGET` 上限口径）。

- 串连通过：F167 锁视角（拦俯仰 -55px）、F190 贴地俯视（下俯 45px）、F170 金色 BOSS 巨刺凶鸟 + 红色 14 个圈内抬升、红线判界、18 个历史死区逃逸、切人刷新 UI、F187 门禁口径、F193 `live_pos.json` 跨进程刷新。

- 阻塞（数据不可用于否定 v52）：`转正未到位（实测航向 未知）`、`测速无效 0.0 m/s → 兜底 34`、速度在 0/34/51.4/100.8 间跳、`已飞 87/520m → 4/520m` 里程回退、`推进 49m/143m 超时`、`低空受阻 0.0 m/s` 连发。

- 运行坑：平台侧同一 shell 命令被重复执行，同一条启动命令会起 **两个** `fly_sweep.py`（当晚 3 次实证），双进程同抢 W/A/D/SPACE 会让速度与航向彻底失真；建议后续加单实例互斥（未实施，待老板裁决）。

- 回滚：无代码改动，无需回滚。



## 2026-12-09 20:15 · UI 地图「默认读玩家所在图 ＋ 实时跟随」不再依赖地图页可见/挂机进程 —— F193



- 类型：**修复 ＋ 口径反转**（只动 UI 定位节拍与定位入口，不改定位主链 F154、不改 `fly_sweep` 主循环的"定位丢失"判定）

- 改了什么：

  1. `助手界面.pyw::_map_tick()` 去掉开头的 `if not self._map_visible(): return` 与"只有可见才续排"：现在**不管地图页看不看得见，定位都跑**；可见时 `RADAR_TICK_MS=500`，不可见时 `IDLE_TICK_MS=2000` 低频（不抓现场闪光、不重绘）。

  2. 新增 `_map_tick_kick()` 幂等点火，并在界面构造末尾 `after(300, self._map_tick_kick)` —— **开界面就启动定位节拍**（旧版只有切页签的 `<<NotebookTabChanged>>` 才会点火）。

  3. 新增 `_boot_region()`：启动时按 `temp/live_pos.json` 里玩家所在 `region` 决定首帧地图（读不到才退回 `xysg`），不再写死 `tk.StringVar(value="xysg")`。

  4. `locate_source.py` 新增跨进程实时坐标：`write_live()` / `read_live()`（`temp/live_pos.json`，TTL 20s，原子写、1.5s 节流）；`_read_mapcore()` 与 SIFT 备用分支成功定位都会写。

  5. 新增 `read_local_follow()`，UI 定位入口由 `read_local()` 换成它。顺序：自己抓帧 → 抓不到读 `temp/live_pos.json`（20s 内）→ 再退本进程短期缓存；三条都空才判失败。`read_local()` / `get_pos()` 失败仍返回 `None`，挂机主循环口径不变。

- 为什么改（老板原话依据）：2026-12-09 20:0x「我要求的是ui地图默认读取玩家所在地图，并且实时跟新人物位置，不管ui助手运行没有。目前定位没有更新，地图没有自动切换，之前是可以的，对比备份和过往记录，查看原因，修正」。

- 根因（对比备份得出）：`_backup_20261209_点位修复`、`_backup_20261209_地图卡顿`、`_backup_20261209_ABCD四项`、`_backup_20261209_fixnum`、`_backup_20261209_021648`、`_backup_20261209_033817` 六个版本全部带 `_map_visible()` 门（各 7 处、tick 开头 return 守卫 2 处），而地图挂在「② 地图扫描」页签 → **停在「① 运行」页、最小化、或被别的窗口挡住时，定位线程根本不发车**，`_loc_pos` 冻在最后一次成功值，`_loc_apply()` 不执行 → 既不更新人物位置也不切图；且启动时从未点火 tick（只有 `after(220, _map_schedule)`），必须手动切一次页签才启动，所以表现成"时好时坏、之前能现在不能"。更早的 `_backup_20261208_042845` 还没有地图页，不能当参照。

- 影响文件：`../助手界面.pyw`、`locate_source.py`

- 证据（实测）：

  - 界面进程 PID 104380 启动后 `temp/live_pos.json` 每 2s 前进一拍（20:10:23 ts=1796818222.7 → 20:10:31 ts=1796818230.7，pos=(4224,5968) region=xysg heading=158.5 pid=104380）；截图显示地图有金色玩家点、状态栏"定位 本地视觉 … 新芽山谷 分 0.820"。

  - **切页签验证**（Ctrl+Tab 切走地图页后连续采样）：ts 1796818543.8 → 1796818551.8，**8 秒内持续前进，PASS 非地图页仍在实时定位**。

  - `read_local_follow()` 单测：抓帧成功 → 真实坐标 `(4222,5968) xysg source=local`；屏蔽 `read_local` 后 → `(4248,5954) fls source=live why="跨进程实时位置（0s 前，pid=…）"`；`LIVE_POS_TTL=0` → `None`（绝不拿旧值冒充当前）。

  - `_region_from_pos()` 单测 5/5 PASS（fls / 靠"弗利斯"名字 / 新芽山谷 / 夏露露村不切 / 无图名不切）。

  - `py_compile` 对 `助手界面.pyw`、`locate_source.py` 均 OK。

- 回滚：备份目录 `fly_sweep/_backup_20261209_F193定位常驻/`（含改前 `助手界面.pyw`、`locate_source.py`）；把两文件覆盖回去即可。

- 关联规则（REQUIREMENTS 条号）：〇J 单软件单进程 / UI 地图读玩家所在图（F142、F188 口径升级）

- 功能台账：F193（新增）；F188 的"区域兜底"仍在，但"定位只在可见时跑"的旧行为作废



## 2026-12-09 19:26 · UI 地图卡顿 ＋ 玩家点消失双修（状态栏定高 / 文案解耦 / cv2 线程限 4）—— F192



- 类型：**修复**（性能与稳定性，不动地图内核、不动定位主链）

- 改了什么：① `map_lbl`/`map_loc` 各套 `tk.Frame(height=44)` + `pack_propagate(False)` 吃掉自动折行；② 文本只在变化时 `configure`；③ 定位状态串限 160 字；④ `<Configure>` 只在尺寸变化 >3px 才重绘；⑤ `cv2.setNumThreads(4)`；⑥ `LIVE_PROBE_SEC` 3→5s；⑦ `locate_source.describe()` 对 mapcore 的 `inliers=None` 不再 `%d` 崩溃（改显示 分/差），坐标与文案解耦；⑧ `_map_draw()` 误把模块级 `embed_map.sparkle_state_summary()` 当 `MapSource` 方法调用，已改回模块级；⑨ `fly_sweep --region` 加白名单，防 `run_region.json` 再被写成 `badzone`。

- 为什么改（老板原话依据）：2026-12-09 19:2x「UI的地图很卡，为什么」＋「玩家点消失了」。

- 影响文件：`../助手界面.pyw`、`locate_source.py`、`fly_sweep.py`

- 证据：卡顿根因实测复刻——`wraplength=560` 的 Label 折行导致 canvas 高度 693↔642 反复跳，形成 30ms 级"配置→重画→改文本"自激；改后 canvas 高度稳定。玩家点消失根因——`describe()` TypeError 把 `pos` 打成 `None`。`check_funcs.py` OK 159 / MISS 0；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0（报告 `output/自检报告_20261209_193526.md`）。

- 回滚：`fly_sweep/_backup_20261209_地图卡顿/`（改后）、`fly_sweep/_backup_20261209_点位修复/`（改前）

- 关联规则（REQUIREMENTS 条号）：UI 地图/雷达章节

- 功能台账：F192（新增）



## 2026-12-09 15:10 · 四项一次落地：UI 判图兜底 / S 跑法 v52 / 锁视角贴地俯视 / 红圈绕行+BOSS 影子 —— F188~F191



- 类型：**功能新增 ×4 ＋ 两条旧口径补丁**（不改定位主链 F154、不改 S 的 MODES 表、不改 F167 主力锁视角口径、不改 F170 金圈判据）

- 老板原话依据：2026-12-09 14:3x「A,B,C，D」——即上一轮列出的四项全做（A 判图兜底、B S 曲线幅度、C 锁视角俯视、D 红圈绕行+避障学习）。

- 改了什么：

  1. **A（F188）UI 判图兜底**：`mapcore_locate` 坐标没过门限时不再丢掉投票归属，`_STATE["vote"]` 记候选、`last_vote()` 给 60s 内投票；`locate_source.run_region()` 用模板内点归属做**弱判据**、`read_region_hint()` 统一出口（TTL 20s）；`fly_sweep._touch_run_region()` 开扫与每 30s 写 `temp/run_region.json`；`助手界面.pyw::_loc_refresh/_loc_apply` 强判据（真有坐标）与弱判据（只有 hint）分开，弱判据**只切图**并打「图未确认·请手动核对」，60s 无坐标提示「定位超时」。

  2. **B（F189）S 跑法 v52**：`swing = min(A_MAX_SWING=36, SLOPE_TARGET=0.58×半波)`，65m 半波得 36m 摆幅（v51 是 16m，斜率 0.37→0.55）；`lat_hold` 随摆幅同比放大、夹在 `[LAT_HOLD, LAT_HOLD_MAX=1.20]`；`_wave_side()` 正弦权重把横移摊到整个半波；纵向 `VERT_HOLD/VERT_HOLD_WAVE` 按 sky/ground 连续插值，改成真起伏而不是离散补升。

  3. **C（F190）锁视角贴地俯视**：F167 主力口径（`pitch()` 非 force 一律拦、高度只走 SPACE/CTRL）**不变**，新增第三条支路 `pitch_ground_view()`：地形占比高出基线 20% 且天空 <0.85 且画面不平滑且不在 BOSS 圈 → 单发 `pitch(45, force=True)`，冷却 4s、每段最多 3 次，`view_lock_rearm()` 一并归零；天空 ≥0.88 让位给 `sky_trim()`，两者互斥。

  4. **D（F191）红圈绕行 + BOSS 影子**：`boss_guard` 抽出公共切线几何 `_turn_of()`，金圈 `GOLD_PAD=60/75°` 不变，新增红圈 `red_turn()`（`RED_PAD=40/RED_TURN_MAX=90°`）；`fly_sweep.red_turn_advice()` 只在金色未改轴时生效（`_gax0` 优先序），幅度仍受 axis 单轮 ±25° 限制；`boss_shadow()` 接 F177 影子台（key=boss）落 `temp/shadow_boss.jsonl`，**只记建议、永不回写 axis**，默认开。

- 影响文件：`fly_sweep/fly_sweep.py`、`fly_sweep/s_run.py`、`fly_sweep/boss_guard.py`、`fly_sweep/locate_source.py`、`fly_sweep/mapcore_locate.py`、`助手界面.pyw`、`fly_sweep/FEATURES.md`、`fly_sweep/CHANGELOG.md`、`fly_sweep/DEV_NOTES.md`

- 证据：

  - 语法：`py_compile` 六个文件全过（含 `.pyw`）。

  - C 项离线验证（构造 FakeSky 打桩 `sparkle_watch.sky_state()`）：低空场景 `blue=0.50/ground=0.30/lowgrad=0.30` → 返回 True 并 `pitch(45, force=True)`，日志「🖱 贴地俯视：地形 30% / 天空 50% → 下俯 45px（第 1/3 次，只动视角不压高度）」；冷却内重复调用返回 False；天空 0.92 → 让位；画面平滑 0.70 → 不动；BOSS 圈 `no_descend=True` → 不动；强制清冷却后每段正好 3 次；`view_lock_rearm()` 后 `_pv_n=0/_pv_next=0.0`。

  - 台账：`python check_funcs.py` → **OK 158 / MISS 0**（新增 F188~F191 四条锚点全部命中，含 `../助手界面.pyw::图未确认` 根目录相对路径写法）；`python feat_audit.py --miss` → 「疑似漏记：无」「根目录代码全部已登记」；`python feat_index.py --file` 反查六个文件承载的旧功能（F158/F168/F171、F170、F140/F146/F149/F154/F157、F177）逐条确认未被改没。

  - **未做真机复飞**：本轮全部为离线改动，飞行行为（S 曲线观感、贴地俯视触发频率、红圈绕行触发）需下次开扫看日志验收。

- 回滚：`fly_sweep/_backup_20261209_143252_ABCD四项/`（`fly_sweep.py`、`s_run.py`、`boss_guard.py`、`shadow.py`、`bound_policy.py`、`助手界面.pyw`、`FEATURES.md`、`CHANGELOG.md`、`DEV_NOTES.md`、`REQUIREMENTS.md`、`功能关联表.md`）。

  **⚠ 备份缺口（如实记录）**：本条 A 项改动的 `locate_source.py`、`mapcore_locate.py` **漏做改前备份**（备份目录里没有这两个文件）。补救：`_backup_20261209_fixnum/` 存了改后快照；`locate_source.py` 的老版本 `_backup_20261208_234139/locate_source.py` 落后（缺 F154/F157），**不能直接覆盖回滚**。回滚方式为增量删除：`locate_source.py` 删 `# F188（2026-12-09 老板 A 项）区域兜底判图` 起的整段，`mapcore_locate.py` 删 `_STATE["vote"]` / `# ★ F188` / `def last_vote` 三处新增。下次改这两个文件必须先备份。

- 关联规则（REQUIREMENTS 条号）：〇I（单软件·地图全内置，本条只读内置 `mapcore` 模板与 `marks/boss_*.json`，未起第二个进程、未连 8765）、〇E（完成后弹窗提醒）、九（拿不到可信值不猜：A 项弱判据只切图不冒充坐标、C 项拿不到地形就返回 False、D 项无 BOSS 表即空表）。

- 功能台账：F188（新增）、F189（新增）、F190（新增）、F191（新增）；F167/F170/F171 口径未变，只在既有功能上追加分支，不标被取代。



## 2026-12-09 13:4x · 门禁加「看护进程让位」等待口径（Marvis 在前台 → 暂停注入、不判失败）—— F187



- 类型：**功能新增 ＋ 口径反转（门禁失败判据）** —— 只改前台判定的处置方式，不改飞行/采集主链

- 老板原话依据：2026-12-09 13:3x「给门禁加『Marvis 在前台时暂停注入、不判失败』的等待口径…加入索引,marvis是我在切换,原因是我不知道你是否完成任务,需要查看」

- **病根**：13:22 那次 S 跑法实机验证被一刀砍断，日志是 `[门禁] 输入前前台确认失败：30 秒内连续三次置前被其他操作打断，一条龙已停止。fg=0x1181AF0(pid=76100) target=0x11824E6(pid=31668) focus=no`。`fg pid=76100` 就是 Marvis 自己——老板切过去看任务完成没有，被门禁当成"别人抢窗口"，三次计数打满即中止整条任务。**看进度是正常操作，不是抢窗口。**

- **旧口径（作废）**：任何非目标窗口在前台 → 记一次「置前被其他操作打断」，30s 内 3 次 → `ForegroundLostException`「一条龙已停止」。

- **新口径（F187）**：前台进程名命中看护名单（默认 `marvis`，`WG_WAIT_PROC` 可逗号分隔覆盖）→ **暂停注入、原地等待、不计打断、不抛异常**：先 `release_all()` 松键（避免切回来还带着 W 冲出去），每 0.25s 轮询，每 30s 一次心跳日志「任务挂起等待中」；游戏一回前台立刻 `input_completed()` 恢复注入。只有等待超过 `WG_WAIT_MAX`（默认 1800s，0=不限）才回落原置前流程。

- **配套（不配套会立刻误判，这是本条的第二个坑）**：让位期间主链停摆，恢复后第一帧的 `dt` 会是几分钟、`step=0` → `spd=0`，`stall_guard` 当场判「原地停滞 180s」走紧急传送、卡住检测也会判低速自救。所以 `set_pause_hook()` 把 start/end 事件抛给 `fly_sweep.py::_on_gate_pause`：end 时 `_RESUME_SEQ[0] += 1`，`stall_guard` 与主循环 `dt` 计算各自比对序号重锚时间轴，**恢复后的第一拍只当起点、不当停滞**。

- 影响文件：`wguard.py`（新增 `import os`、`WAIT_PROC_ENV`/`WAIT_MAX_ENV`/`DEFAULT_WAIT_PROCS`/`DEFAULT_WAIT_MAX`/`WAIT_POLL_SEC`/`WAIT_HEARTBEAT_SEC`、`_PAUSE`/`_PAUSE_HOOK` 状态、`_wait_procs()`/`_proc_image_name()`/`set_pause_hook()`/`pause_state()`/`is_paused()`/`pause_total()`、`ForegroundProbe.foreground_image()/waiter_foreground()`、`ForegroundRecovery.wait_out_waiter()` 并挂在 `recover_before_input()` 最前）、`fly_sweep.py`（`_RESUME_SEQ`/`_SEQ_SEEN`/`_WAIT_LOG`、`_on_gate_pause()`、`gate_wait_state()`、`_wg_coord()` 挂 hook、`stall_guard()` 重锚、主循环 `dt` 重锚、`input_guard_state()` 带让位状态）、`FEATURES.md`（F187 新增 + F99 参数注明口径变更）、`CHANGELOG.md`、`DEV_NOTES.md`、`REQUIREMENTS.md`（新增老板要求：Marvis 前台属合法、任务结束必须弹窗）、`output/任务日志_20261209.md`、`功能关联表.md`（重生成）

- 证据（只读实测，全程未动游戏窗口、未抢前台）：

  - `py_compile`：`wguard.py`、`fly_sweep.py` 均语法 OK

  - 前台识别：当前前台 `pid=76100 进程名=marvis.exe` → `waiter_foreground()` 返回 `marvis.exe`（正是上次砍断任务的那个进程）

  - 等待分支（`WG_WAIT_MAX=3` 强制超时）：日志「检测到 marvis.exe 在前台（老板在看进度）→ 暂停注入、原地等待，不判失败、不抢前台」→ 3.0s 后「等待看护进程已达上限 3s → 改走原置前流程」，**返回 False、无异常、前台未被抢**

  - 恢复分支：目标窗口已在前台时 `wait_out_waiter()` **0.00s 返回 True**，日志「游戏回到前台 → 恢复注入（本次为看护进程让位 0.0s）」，hook 收到 start/end 成对事件

  - `python check_funcs.py`：**OK 154 / MISS 0**（F187 八个锚点全命中）

  - 真机 S 跑法验证：**本轮尚未跑**（改完才重启，结果见下一次追加）

- 回滚：`_backup_20261209_133909_门禁等待/`（改前的 `wguard.py`、`fly_sweep.py`、四份台账、`功能关联表.md`、`功能清单.md` 八件）

- 关联规则：REQUIREMENTS「改前备份、查索引影响面、改后同步四份账、跑体检」＋ 本轮新增「Marvis 在前台是老板在看进度，属合法操作」

- 功能台账：F187（新增）；旧口径「前台被任何其他进程占用即计打断并可能中止」作废，F99 参数列已注明



---



## 2026-12-09 13:2x · 台账补登 + 索引盲区修复（子进程可达性）+ 5 个脚本归档（台账 F181~F186）



- 类型：**修复（体检工具口径）＋ 文档（补登 5 项漏账）＋ 清理（归档 5 个不再用的脚本）** —— 不改任何业务代码、不动飞行主链

- 老板原话依据：2026-12-09 13:1x「登记,索引,kbfly_watch.py、kbwatch.py应该不会再用了,归档,剩下的几个该归档的归档,索引的索引.」

- **病根 1（索引失真，F181）**：`feat_audit.py` 只走顶层 `import` 判可达性，「脚本 A 用 `subprocess.run([sys.executable, "B.py"])` 起 B」这条依赖看不见。后果：`reg_sift.py` 被 8 个活脚本（`box_probe`/`diag3`/`diag4`/`mapsafe`/`tp_probe_panel`/`tp_recover`/`tp_ring_live`/`zoom_probe`）当子进程调，台账里一次没出现，体检却报「被引用 0、孤立 116」——**漏记和孤立两项结论同时失真**。

- **改法**：新增 `subprocs_of()`，扫含 `subprocess./sys.executable/os.system/os.popen/create_process` 的行及其后 2 行续行，只认该窗口内字符串字面量的 `xxx.py` 为真调用；只写在日志文案里的文件名**不算**（`fly_sweep.py` 那句「请先跑 boss_zones.py」是提示不是依赖，故意排除）。可达性循环改 `imports_of | subprocs_of` 双通道，「疑似漏记」段的被引用者同口径。

- **病根 2（5 个活工具一直没进账）**：`boss_zones.py`（F170 强避让的数据来源，手动前置工具，不会被 import 串起来）、`mapctl.py`（地图键鼠唯一入口）、`tp_ring_live.py`（实机传送一圈）、`calib_region.py`（通用标定）、`reg_sift.py`（SIFT 配准）。上轮判「活工具→登记」的这 5 个，本轮全部立账。

- **顺手抓出的第 6 个**：`tp_ring_live.py` 立账后它 `import mapstate.py`（1.4KB，大地图开关亮度判定）也跟着显形——这就是「登记一个、顺链再抓一个」的效果。它不单开功能号，挂 F184 名下。

- **归档（老板点名不再用 + 剩下的该归的归）**：`kbfly_watch.py`、`kbwatch.py`、`cap_probe.py`、`node_sweep.py`、`build_map101_v3.py` → `fly_sweep/_archive_20261209/`。归档前逐条验过引用：`kbfly_watch.py` 无外部引用、`kbwatch.py` 只被 `kbfly_watch.py` 引；`build_map101_v3.py` 在 `tp_ring.py` 里只出现在 L127/L163/L487 的注释与日志文案（提示「修点册」），且它要写的 `map101.json`/`nodes_fls.json` 早已存在、全项目查不到任何 `*apxy*` 产物 → 不构成可运行依赖。**`tp_ring.py`、`node_plan.py` 被大量活脚本引用，不动。**

- 影响文件：`feat_audit.py`（F181 三处改动：模块 docstring、`SUB_KW`/`PY_LIT_RE`/`subprocs_of()`、`main()` 双通道与「疑似漏记」段）、`FEATURES.md`（F181~F186 六行）、`CHANGELOG.md`、`DEV_NOTES.md`（9.7）、`output/任务日志_20261209.md`、`功能关联表.md`（重生成）

- 证据（均为改后实测）：

  - `python feat_audit.py --miss` —— 改前「代码文件 174｜已登记 58｜未登记 116（被引用 0，孤立 116）」→ 改后「**169｜64｜105（被引用 0，孤立 105）**」，**疑似漏记＝无、独立可跑工具＝无、根目录清单＝无**

  - `python check_funcs.py` —— **OK 153 / MISS 0**（新增 6 条功能、20 个锚点全部命中）

  - 中途一轮实测抓到的中间态：登记 `tp_ring_live.py` 后「疑似漏记」立刻冒出 `mapstate.py 1404B 被引用:tp_ring_live.py` —— 这条就是双通道生效的直接证据，也说明**新登记项必须再跑一遍体检**，否则顺链漏记会留在暗处

- 回滚：`_backup_20261209_131719_索引前/`（改前的 `CHANGELOG.md`/`DEV_NOTES.md`/`FEATURES.md`/`REQUIREMENTS.md`/`feat_audit.py` 五件备份）；归档回退即把 `_archive_20261209/` 里 5 个文件移回 `fly_sweep/`

- 关联规则：REQUIREMENTS「改前备份、改后同步四份账、跑体检」；`FEATURES.md` 段首「归档区 `_archive_*` 不算活代码」

- 功能台账：F181（新增）、F182~F186（新增，补登既有活的工具）；无功能被取代



## 2026-12-09 13:0x · 语法自检按双解释器环境分组（3.7.6 主链 / ≥3.8 界面内核）——不降级那 7 个文件



- 类型：**修复（自检工具口径修正）** —— 不改任何业务代码、不降级任何文件语法、不新增后台进程

- 老板原话依据：2026-12-09 12:5x「按你推荐的来,这些我不懂,改完登记在索引里,」

- **病根（同一份代码两种结论）**：`selfcheck.py` 第 1 项语法编译用 `compile()`，而 `compile()` 用的是**调用它的那个解释器**的语法版本。于是同一棵树：`python selfcheck.py`（3.11.8）→ **PASS 5 / WARN 2 / FAIL 0**；`J:\GAL\AzurLaneAutoScript\toolkit\python.exe selfcheck.py`（3.7.6）→ **FAIL 1，7/250 文件编译不过**。报错文件：`mapcore\bsm\lan.py` L632、`store.py` L176、`ui.py` L935、`migrate.py` L75、`render.py` L233、`lab\bsm_lan.py` L529、`lab\bsm_ui.py` L602，语法是 3.8+ 的 `:=` 海象与 `return image, *offset`。

- **为什么不改那 7 个文件（否掉了 A 案）**：这 7 个文件属于 `mapcore` 地图内核渲染/存储层与 `lab` 实验副本，**只在助手界面进程（3.11.8）里被 import**，`.bat` 主链（3.7.6）根本不 import 它们——实测 3.7.6 下 `fly_sweep`/`s_run`/`pose_state`/`bound_policy`/`boss_guard`/`sparkle_watch`/`embed_map`/`tp_goto`/`tp_teleport`/`feat_index`/`shadow`/`selfcheck`/`feat_dup` 全部导入 OK，`mapcore_locate`/`locate_source`/`mapcore.bsm.locator`/`mapcore.bsm.mapdata` 也 OK，坏的只是 `mapcore.bsm.explore`/`sweep`/`overlay`（挂 `render.py`）和 `mapcore.bsm.drawing`（挂 `store.py`）。为迁就 3.7.6 把海象改回 `if x is not None:`，等于**用界面内核的代码质量去换一个不该由它承担的检查**，且 `store.py` 挂的 F148 明确写着「助手自带 3.11 可直接 import」。

- **改了什么（只动 `selfcheck.py`）**：

  1. 新增 `UI_ONLY` 白名单（**恰好这 7 个文件**）声明「只在界面内核里跑」；白名单**外**的 243 个文件仍按 3.7.6 严格判——**默认严格，新写文件不会被悄悄放宽**。

  2. 分组编译：主链组就地编译（谁跑自检就按谁判，即 `.bat` 下的 3.7.6）；内核组用子进程丢给 ≥3.8 解释器判。解释器探测顺序 `SELFCHECK_PY311` 环境变量 → `J:\GAL\APbetterMap-src\.venv\Scripts\python.exe`（界面真实 3.11.8，**只借来编译，不启动 AP、不占 8765**）→ PATH `python`（`.bat` 里通常就是 3.7.6，会被版本检查挡掉）。

  3. 文件列表走子进程 stdin 传 JSON，**不落任何临时文件**；找不到 ≥3.8 解释器时该项降 **WARN** 并说明跳过原因，不假报 FAIL。

  4. 结果文案带上分组与版本，杜绝"同一份代码为什么这次红那次绿"的困惑。

  5. 顺手修 `_rel()` 跨盘抛 `ValueError`（`BASE` 在 J:，探针文件在 C: 时 `os.path.relpath` 会崩），改为原样返回、白名单自然不匹配。

- 影响文件：`selfcheck.py`（+约 110 行：`chk_compile` 重写，新增 `UI_ONLY`/`_rel`/`_ver`/`_pick_py38`/`_compile_local`/`_compile_with`/`_PROBE`）

- 证据：

  - `toolkit\python.exe`（3.7.6）跑 `chk_compile()` → **PASS**「250 个活代码文件全部编译通过（主链 243 @py3.7 / 界面内核 7 @py3.11）」，rc=0

  - `python`（3.11.8）跑 `chk_compile()` → **PASS**「250 个（主链 243 @py3.11 / 界面内核 7 @py3.11）」，rc=0

  - **反向验证（证明没放宽）**：造一个含 `if (y := x)` 的非白名单文件，3.7.6 下 → **FAIL**「1/1 个文件编译不过（主链 @py3.7）· `[主链] probe_walrus.py :: L2 invalid syntax`」，rc=1

  - 反向验证 2：`_compile_with("python", [probe])` → 返回 `[[..., 'L2 invalid syntax']]`，内核组解释器确实能抓错

  - 反向验证 3：probe 的 `_rel()` **不在** `UI_ONLY` 里（白名单 7 条），确认未被误放行

- 未验证（不写成已完成）：**只验证了语法项本身**；完整 `selfcheck.py` 全量体检结论见同日任务日志。

- 回滚：`_backup_20261209_125911_selfcheck.py`（同目录），覆盖回去即恢复单一解释器判定。

- 关联规则：`REQUIREMENTS.md`「改前备份 / 改完同步四份账 / 跑体检」铁律

- 功能台账：F180（新增）



## 2026-12-09 12:3x · 三件开发机制落地：最小版关联树（双向索引＋改动自动出回归项）、影子台、离线自检



- 类型：**开发机制 / 工具新增** —— 不改任何飞行行为、不动主链判据、不新增后台进程

- 老板原话依据：2026-12-09 12:2x「最小版关联树 / 双向索引表 —— 让"这个文件挂着哪几个功能"变成一句话能查到，改完自动出回归项。（你现在同意做的这件，正是最核心的）／影子模式推广 —— 大版本前先切到影子模式验证，不动主分支／离线自检脚本库 —— check_funcs.py、feat_audit.py --miss 这类体检常态化 都做, UI界面不是登记了长对话备忘录,日志等文件?」

- **三件都做，一件没砍**：

  1. **F176 关联树（老板定的最核心）**：不画 UI，先把台账变成可反查索引。`python feat_index.py --file <文件>` 一句话查这个文件挂着哪几项功能；`--func <函数名>` 反查某函数被哪个功能当锚点；`--changed <文件...>` / `--changed-since <分钟>` 直接出回归项并**现场重验锚点**（口径与 `check_funcs.py` 完全一致）；`--tree` 生成 `fly_sweep/功能关联表.md`（文件↔功能双向两段）。复用已有 `parse()/files_of()`，没另写一套解析。

  2. **F177 影子台**：把 F174 撞界影子的做法抽成通用壳。开关在 `temp/shadow_switch.json`，`python shadow.py --off bound` 就能切线，**不改一行代码、不重发版本**；`--report` 给样本数/分歧率/**按 why 分组**；`--gate` 门禁＝样本≥100 且分歧≤15% 才允许谈合并。铁律写进注释：影子只落日志，永不把建议返给主链。

  3. **F178 离线自检**：`python selfcheck.py` 一条命令串起八项体检（语法编译/台账锚点/漏记/重复实现/关联树完整性/影子报告/**记账完整性**/改动回归），出 PASS-WARN-FAIL 和 `output/自检报告_*.md`，有 FAIL 退出码 1。**只调度不重写**，全部转调已有脚本。

  4. **UI 开发备忘页签补两项**（老板问的那点）：原来只读 `DEV_NOTES.md`、当日任务日志、`CHANGELOG.md`；现在把「功能关联表」和「最新自检报告」也挂上下拉框，仍是**只读、无任何改写入口**。

- **为什么（针对病根，不是加花活）**：老板的病根是「管头不管尾、每次重复造轮子」。根因不是不会写代码，是**改之前不知道这个文件还挂着什么、改完不知道该验什么**。关联树治前半个，自检治后半个，影子台治「大改不敢上」。UI 里那些备忘录/日志都是**原始材料**，不是索引 —— 聊天记录被压缩后，原始材料得靠人一条条翻，索引能一句话回答。

- **中途自己犯的错，一并记下（都是自检工具当场抓出来的）**：

  - `selfcheck.py` 初版用 `py_compile.compile(cfile=os.devnull)`，Windows 上 `nul` 不是普通文件，直接把 **269/269 全判语法失败**；改内存 `compile()`，同时把 `_backup_*/_archive_*/_bak_*` 排除出活代码（否则备份里的旧语法错变噪音）。

  - `shadow.is_on()` 初版写成「开关文件不存在就返 False」，会把 F174 已经开着的撞界影子**悄悄关掉**；改成文件不存在返 `default`（F174 传 True），老行为一字不变。

  - `feat_index --changed` 初版把「被取代」功能的缺失锚点也报 MISS（F151 的 F5/F6 热键已被 F169 的 F7/F10 取代，代码里本来就没了），制造假警报；改为**只有「生效」功能才校验锚点**。

  - **最打脸的一条**：`selfcheck.py` 第一次全量跑，当场报 `feat_dup.py`/`shadow.py`/`selfcheck.py` 三个工具自己「台账无锚点（未登记）」—— 新工具自己就先犯了"管头不管尾"。已补 F176–F179 四项登记。

- 影响文件：`feat_index.py`（+245 行左右）、新建 `shadow.py`、新建 `selfcheck.py`、`fly_sweep.py`（只加 3 行影子开关读取）、`FEATURES.md`（F176–F179）、`../助手界面.pyw`（`_dev_files()` 加 2 项）、`功能关联表.md`（生成物）

- 证据：

  - `python check_funcs.py` → **OK 146 / MISS 0**

  - `python feat_index.py --tree` → 生成 `功能关联表.md`，**功能 167 / 文件 88**

  - `python feat_index.py --changed sparkle_watch.py` → 8 项功能全出、锚点全 OK

  - `python feat_index.py --func "def _roll_state"` → 反查到 F135

  - `python shadow.py --on bound` / `--off bound` → 主链 `BP_SHADOW_ON` 跟着 True/False 变，**代码未改**

  - 假样本 40 条 → `--report` 分歧 37.5%、按 why 分组正确；`--gate bound` 判「样本 40<100，继续攒」；测试样本已 `--clear` 转存 `shadow_bound.jsonl.bak_20261209_123006`，不污染真机复盘

  - `python selfcheck.py --changed 60` → **PASS 5 / WARN 2 / FAIL 0，3.2s**，报告 `output/自检报告_20261209_123405.md`

  - `助手界面.pyw` 语法 `compile()` 通过

- 未验证（不写成已完成）：**三件机制都还没上真机验证**。关联树/自检是纯离线工具，不碰真机；影子台要等真机跑 2~3 晚才有真样本，`--gate` 才能给出可用结论。

- 回滚：`_backup_20261209_122628_关联树前\`（`CHANGELOG.md`/`check_funcs.py`/`FEATURES.md`/`feat_audit.py`/`feat_index.py`/`REQUIREMENTS.md`）、`_backup_20261209_123500_开发备忘前\`（`助手界面.pyw`/`FEATURES.md`/`CHANGELOG.md`/`DEV_NOTES.md`）。删除新建的 `shadow.py`、`selfcheck.py`、`功能关联表.md` 即可回到改动前。

- 关联规则：`REQUIREMENTS.md` 「改前备份 / 改完同步四份账 / 跑体检」铁律

- 功能台账：F176（关联树）、F177（影子台）、F178（离线自检）、F179（重复实现查重，补登记）



## 2026-12-09 12:0x · 合并相同功能（第一批）：闪光抓屏并入 `wgrab`、闪光取位并入主链 `_local_pos`；兜底分支全部保留



- 类型：重构（消除重复实现）——**飞行行为不变、闪光判定判据一字未改**

- 老板原话依据：2026-12-09「改吧，我不了解具体文件名字，调查之前的备份，有就开始修改，合并相同功能，但是兜底、分支功能，有些像闪光 UI 登记的，我记得你写的那套是根据图标颜色来登记，map 抄的那套可能另一个逻辑，如果相同逻辑就合并，能互相印证的就保留。」

- **先调查了备份（按老板要求，动手前查）**：`fly_sweep/_archive_20261207`、`_backup_20261208_*`（6 个）、`_backup_20261209_*`（5 个）逐个核对闪光 UI 登记与地图登记是否曾独立实现、是否有过合并尝试。结论：**闪光登记从来只有一套**（`sparkle_watch` 颜色+模板 → `sparkle_log/sparkle_tracks/sparkle_live` 三路日志 → `sparkle_state` 04:00 格子状态 → `embed_map` 地图显示），`icon_match.py`/`icon_scan.py` 是大地图 POI 图标匹配的**一次性诊断脚本**（顶部直读 `temp/shot_now2.png`、硬编码配准矩阵 M、靠 `sys.argv` 跑），与闪光不是同一对象、也不能被 import。故 **"map 抄的那套"与"图标颜色那套"是两件事，不动**。

- **改了什么（只合并真·相同功能的 2 处，各留兜底）**：

  1. `sparkle_watch.grab()`：由本模块自己 `PrintWindow + GetDIBits + 裁客户区`，改为**主路径走统一抓屏层 `wgrab.grab(hwnd)`**（PrintWindow 优先 + 空白帧检测 + 遮挡保护 + 仅前台才允许 BitBlt 兜底），与本项目 `win_lock`/`minimap_bound`/`fly_sweep` 其它抓屏入口同一底座；旧实现**一字不改**地提为 `_grab_local(hwnd)` 作兜底分支保留（`wgrab` 缺失或彻底失败才走它）。文件顶部加 `try: import wgrab as _WG except: _WG = None`，单跑本脚本不受影响。

  2. `sparkle_watch.read_pos()`：由直接调 `locate_source.get_pos()`，改为**主路径复用主链 `fly_sweep._local_pos()`**（取位全项目唯一权威实现），再转成本模块原有的 `{x, y, heading, fix}` dict 口径；旧路径 `locate_source.get_pos()` 作兜底分支保留（主链不可用时行为与改前完全一致）。

  3. **stale 一刀切拒绝（关键，防闪光标错地方）**：`_local_pos()` 会把 60s 内的旧解标 `stale` 返回，主链 `read_pos(allow_stale=False)` 默认拒收；闪光登记**同样只认新鲜解**，`stale` 一律返回 None，不拿 60s 前的坐标把闪光点标到别处。

- **为什么改（不是为精简代码，是修行为不一致）**：

  - 抓屏：闪光自己那套**没有空白帧检测、没有遮挡保护**，窗口被 Edge/Marvis 盖住时会拿到遮挡窗口画面再喂给闪光识别（F101 已记录该坑），与主链抓屏行为不一致。

  - 取位：`_local_pos()` 比老写法多三层兜底（`read_local(force=True)` 抢 1.5s 节流门 / 2s 内解复用 / 60s 内标 stale），老写法全拿不到；更关键的是老写法**自己先占掉 `read_local` 的 1.5s 节流窗口**，把主链定位挤成 None —— 这正是 `_local_pos()` 注释里点名的"闪光采样抢占"隐患，属于同一功能两套实现导致的互相踩脚。

- **保留不动的（老板「能互相印证的就保留」）**：

  - `sparkle_state.key_of()` 与 `embed_map._state_key()`：两处都算"坐标→格子 key"，但**格子大小通过状态文件互通**（`_empty()` 把 `cell` 写进 json，`insert` 优先读文件的 `cell`，退回 `STATE_CELL_DEFAULT`），实测常量对齐 `CELL=20 == STATE_CELL_DEFAULT=20`、日切对齐 `DAY_CUT_HOUR=4` —— 这是**互为印证的同源设计**，不是重复造轮子，保留。

  - `minimap_bound.red_mask_v15/v16/v17`：三代红掩膜分别是历史遗留（v15 对橙黄地表误命中已弃用）/ 回退对照 / 当前生产口径（v17），是历史分支与兜底，**不合并、不删**。

  - `icon_match.py`/`icon_scan.py`：大地图 POI 图标匹配诊断脚本，与闪光不同对象，保留。

- 影响文件：`sparkle_watch.py`

- 证据：

  - `py_compile` 对 `sparkle_watch.py`、`wgrab.py`、`minimap_bound.py`、`fly_sweep.py` 全部通过。

  - AST 校验：`grab` 唯一定义 1 处、`_grab_local` 唯一 1 处、旧实现依赖的 `_RECT`/`_POINT`/`_BIH` 全部保留、`_grab_local` 无悬空外部名。

  - **改中发现并当场修正一个会静默出错的陷阱**：`fly_sweep.Pos` 用 `__slots__`，朝向字段名是 **`h`** 而不是 `heading`，且**没有 `source` 字段**；第一版按 `getattr(p, "heading", 0.0)` 写会**静默返回 0、闪光记录的朝向全变 0**。已改读 `p.h`，`source` 改从 `_fs.LOCAL_SRC[0]` 取。

  - 调用点核对（全部兼容，无签名破坏）：`sparkle_watch.grab` 外部调用 6 处 —— `fly_sweep.py:3289 grab(self.hwnd)`（传句柄）、`pose_state.py:314/324/587/599 sw.grab()`、`助手界面.pyw:1048 sw.grab()`（无参走 `_hwnd()`），新旧签名均 `(hwnd=None)` 兼容；`sparkle_watch.read_pos` 外部调用 **0 处**（仅本文件内 5 处），返回结构 `{x,y,heading,fix}` 未变。

  - 副作用核对：`read_pos` 内 `import fly_sweep` 会触发主模块顶层 `u32.SetProcessDPIAware()`。已确认 `助手界面.pyw` **从不 import `fly_sweep` 模块**（只用子进程 `python fly_sweep.py` 拉起），界面侧只调 `sparkle_watch.detect` 与 `sw.grab()`，**不会走 read_pos**，界面进程 DPI 不受影响；飞行进程内 `fly_sweep` 早已加载，`sys.modules` 复用不重复初始化。

  - **未做真机复飞**：本次纯静态/离线验证，飞行行为与闪光判定均未在游戏里跑过，验收需下次开扫时看日志无异常、闪光能正常登记坐标与朝向（朝向不再恒 0）。

- 回滚：`_backup_20261209_合并前\sparkle_watch.py`（同目录 `fly_sweep`）

- 关联规则：〇F（历史不删——兜底分支全部保留）、〇I（单软件·地图全内置——未起第二进程、未连 8765）、REQUIREMENTS 9（拿不到可信坐标不猜，闪光只认新鲜解）

- 功能台账：F175（新增：抓屏与取位同源化）



## 2026-12-09 11:2x · F172 撞界策略**影子**接入主链（台账 F174）



- 类型：口径反转（F172 从「未接主链」→「影子接入」；**飞行行为不变**）

- 改了什么：

  1. `fly_sweep.py` 顶部新增 `import bound_policy as _bp`（try 包裹，失败只关影子通道、不影响飞行）；

     新增常量 `BP_SHADOW_ON=True` / `BP_SHADOW_SEC=20.0` / `_BP_SHADOW_T={}`。

  2. 新增 `Pilot.bp_shadow(cur, deg, st, dm, safe, pick)`：把 `bound_policy.advise()` 的建议连同老逻辑动作

     并排写进 `bound_shadow.jsonl`（字段：t/st/d/ang/bkt/fc/hits/same/fix/old/bp/turn/conf/src/diff/why）。

     同时主日志打一行 `🧪 影子F174：… → 策略=X 老=Y 【分歧】/一致`。**本函数不改任何返回值、不发键鼠指令。**

  3. `warn_avoid_deg()` 两个出口插桩：`safe is None` 处（定位无效档）与 `return cands[0], _safe` 前。

     `cands[0]` 仍是老逻辑结果，**一个字节都没改**。

  4. `bound_policy.py` 新增 `shadow_report()` + `--shadow`（分歧率/分档明细/最近分歧）与 `--shadow-clear`

     （归档改名带时间戳，**不删除**）；补 `import time`（原文件缺，`--shadow-clear` 会 NameError）。

- 为什么改（老板原话依据）：老板 2026-12-09 11:2x「影子（建议先做）」——按 REQUIREMENTS 五·E，

  策略接管前必须先"只记录建议、不执行"跑够样本。

- 影响文件：`fly_sweep.py`、`bound_policy.py`、`FEATURES.md`、`CHANGELOG.md`、`REQUIREMENTS.md`、`output/任务日志_20261209.md`

- 证据：

  - `py_compile fly_sweep.py` OK；

  - 离线自检 7/7 通过：贴界朝界→沿边滑行、近界朝界→改道、原地三次→传送、定位无效→回退、远离背向→改道、

    `hits` 取末尾连续同区段（4 个点跨度大时正确得 2，非 4）、关闭开关零输出；

  - `--shadow` 能出报告（测试样本 6 条已归档为 `bound_shadow.jsonl_20261209_112633.bak`，真机样本从零开始攒）。

- **踩到的坑（写死，别再犯）**：`hits` 一开始传的是 `len(self.bound_hits)`——那是本进程撞界**累计总数、只增不清**，

  会被 `advise()` 的「原地死磕 hits≥2 → 传送」直接命中，导致影子几乎恒定建议传送、分歧率虚高。

  已改为「从末尾往前数、连续落在 `SAME_M=70m` 内的次数」，与主链 `bound_note/_span` 口径一致。

- 回滚：删掉 `warn_avoid_deg` 里两行 `self.bp_shadow(...)` 即可完全回到改前行为（或 `BP_SHADOW_ON=False` 零开销关闭）。

- 关联规则（REQUIREMENTS 条号）：五·E（bound_policy 只选不执行、接入须影子模式）

- 功能台账：F174（新增）/ F172 状态改「影子接入，见 F174」



## 2026-12-09 11:00 · 撞界决策策略落盘 + 界面「开发备忘」页签（台账 F172 / F173）



- 类型：功能新增（两个都**未接主链生效**，只落盘 + 只在 UI 可见）

- 改了什么：

  1. 新增 `fly_sweep/bound_policy.py`：把「撞界这一刻该干什么」从 `fly_sweep.py` 里散落的 if 链抽成独立模块。

     动作空间＝改道／沿边滑行／回退／传送（**全部复用既有能力，本模块只选不执行**）。

     接口 `advise(d, ang, spd, hits, same, fix)` → `{act, turn, why, conf, src}`，`turn` 只给幅度、正负号不猜，

     由调用方用 `safe_dir` 绝对化。阈值与主脚本同源：HARD_M=15 / DETOUR_M=55 / APPROACH_DEG=75 / SAME_M=70 / RETRY_MAX=2。

     决策优先级：定位失效→回退；原地死磕(hits≥2 且 same<70m)→传送；学习样本≥3→学习结果；否则规则表。

  2. 新增 `fly_sweep/DEV_NOTES.md`：「开发上下文备忘录」。一文读完即恢复撞界全貌（项目定位／四台账铁律／

     定位链／撞界链条／常量表／最近踩坑／待办）。定位是**人和 AI 的恢复锚点**，不依赖聊天记录。

  3. `助手界面.pyw` 新增第 6 个页签「开发备忘」（`_build_tab_dev / _dev_files / _dev_reload / _dev_open / _dev_on_tab`）：

     直接读盘展示 DEV_NOTES.md 全文 / 当日任务日志尾部 200 行 / CHANGELOG 尾部 200 行；

     开界面自动加载一次，切回该页签再刷一次（`bind(..., add="+")`，**不覆盖**原地图页签回调）。

- 为什么改（老板原话依据）：「写入，然后在UI开通功能，UI界面也接入开发日志，长对话备忘录之类？

  这样让你每次打开UI读一遍都能看明白吧？」—— 老板担心长对话/上下文压缩后失忆，要求把开发上下文固化到盘上并由 UI 承载。

- 影响文件：`fly_sweep/bound_policy.py`（新建）、`fly_sweep/DEV_NOTES.md`（新建）、

  `助手界面.pyw`（新增页签，未改动任何既有逻辑）、`FEATURES.md`（新增 F172/F173）

- 证据：

  - `python bound_policy.py --selftest` → **5/5 通过**：贴界朝界→沿边滑行、近界朝界→改道、

    原地连续 3 次撞界→传送、定位失效→回退、远离背向→改道

  - `python bound_policy.py --train` → 扫 5190 份日志，22 个有效样本 → 3 个状态档：

    未知|未知 n=10 脱困率 80.0%、贴界|未知 n=9 100.0%、近界|未知 n=3 66.7%，**最佳动作均为「沿边滑行」**

    （即老 v19 口径「档位+切边」在数据上站得住）

  - UI 实例化自检（`temp/test_ui_dev_tab.py`）：页签清单 = 运行 / 运行数据 / 模组开关 / 功能台账 / 脚本分区 / **开发备忘**；

    dev_txt 读到 4129 字符，状态行「DEV_NOTES.md 更新 12-09 11:00 4130 字」，切页签后仍可读

  - `py_compile` 对 `助手界面.pyw` 与 `bound_policy.py` 均通过

- 回滚：删除 `bound_policy.py` / `DEV_NOTES.md`；`助手界面.pyw` 用 `_backup_20261209_105830\助手界面.pyw` 覆盖；

  `FEATURES.md` 删 F172 / F173 两行。该备份目录含本轮全部被改文件的改前原件。

- 关联规则：本轮无口径反转、未新增硬口径，故不占用 REQUIREMENTS 条号

- 功能台账：F172（新增）、F173（新增）

- **未验证**：`bound_policy` **没有**接进 `fly_sweep.py` 主链，尚无任何真机飞行验证；

  接主链会改飞行行为、属高风险改动，等老板点头，且须先走「只记录建议不执行」的影子模式。



## 2026-12-09 10:2x · S 跑法 v51：横移脉冲改短口径 + 半波按实测速度自适应 + 纵向让位（台账 F171）



- **类型**：修复 + 口径反转 + 阈值调整

- **改了什么**：

  1. `LAT_HOLD 1.20→0.60`、`LAT_HOLD_FAST 0.85→0.50`、`LAT_COOL 1.10→0.40`；摆幅 cover 16m / fast 10m 不动；半波设计值 cover 30→36m。

  2. `plan(leg_m, mode, v)` 新增实测速度入参：半波下限 `max(设计值, v*(lat_hold+LAT_COOL)*LAT_CYCLE_PAD)`，`n` 向下取整后回填 `lam_eff`；`s_run_tick()` 建 Runner 时把 `self.speed()` 传进 `begin_leg()`。

  3. 纵向让位：`hold_alt()` 在「S 启用 + 低空段」直接 return；`s_run_tick()` 在 `_low_mode=False`（转场/高飞）直接 return。

  4. 可用摆动区 `<MIN_SWING_M(40m)` 时本段不摆，日志打「本段可用摆动区仅 Nm < 40m，S 横移关闭，按直线跑」。

- **为什么改（老板原话依据）**：老板「完成S跑法」；10:18 真机复飞日志 `fly_sweep_20261209_101848.log` 暴露两处硬缺陷——260m 段计划 8 个半波只发出 3 次横移（一次横移占 2.30s，32m 半波按 36.6 m/s 只需 0.87s，塞不下）；红线封顶后 1m 假段仍打「1 个 S（半波 0m）」。另 10:19:18「启动压降 1.20s」/10:19:17「S 压降 天空 78%」/10:20:55「近地巡航微降 0.60s」三套纵向逻辑同拍互踩。

- **作废的旧口径**：F168 的「横移时长按老板手动换道实测放大到 1.2/0.85s」——手动长按是离散换道搬运，不是 S 的航向脉冲，用长按会把半波撑到 100m+，S 退化成缓弯。F168 的纵向判据（`GND_TRUST_MAX`/`SKY_MID`/压降自停/`same` 修正）全部保留生效。

- **影响文件**：`fly_sweep/s_run.py`、`fly_sweep/fly_sweep.py`；备份 `_backup_20261209_102214/`（改前 `fly_sweep.py` 361469B、`s_run.py` 15833B）。

- **证据**：离线假时钟驱动 `temp/v51_selftest.py` —— 314m/40 m/s → 3 个 S、半波 52m、横移 5 次 A/D 严格交替、每半波命中 0.99；260m/36.6 m/s → 横移 5 次（旧版 3 次）；700m/41.2 m/s → 7 个 S、13 次交替；1m 段 → 0 次且打关闭原因。`py_compile` 通过；`check_funcs.py` OK 139 / MISS 0；`feat_audit.py --miss` 疑似漏记「无」。真机复飞结果见同日后续条目。

- **回滚**：把 `_backup_20261209_102214/s_run.py`、`_backup_20261209_102214/fly_sweep.py` 覆盖回 `fly_sweep/`。

- **关联规则（REQUIREMENTS 条号）**：五·B 第 4 点（S 跑法参数）、五·C（S 跑法 v50 纵向判据校准）。

- **功能台账**：F171（新增）；F168 横向脉冲时长标被取代，纵向判据仍生效。



## 2026-12-09 10:2x · 补记（漏账）：BOSS 区域防守 `boss_guard.py`（台账 F170）



- **类型**：文档补记（功能实现于 08:55，当时没进版本说明与产品日志，本轮体检揪出）

- **为什么补**：跑 `feat_audit.py --miss` 报「疑似漏记：`boss_guard.py`（6686B）被 `fly_sweep.py` import」，查 `CHANGELOG.md` 无任何 boss_guard 记录、`FEATURES.md` 无对应行 —— 属活功能漏登。

- **是什么（老板 2026-12-09 08:5x 实测需求）**：贴地飞过金色世界 BOSS 区域直接被卷入战斗；M 图 POI 一直分得清两类（金色 `marker.system.family=="boss"`、红色 `marker.type=="capturable_kibo"`），只是没读进避让判据。

- **落地形态**：`boss_guard.py` 纯计算模块（只读 `marks/boss_<region>.json`，不碰键盘不抓帧）——`zones()/in_zone()/nearest()`、`gold_turn()`（`GOLD_PAD=60m` / `GOLD_TURN_MAX=75°` / `GOLD_LOOK_AHEAD=0.65`）、`gold_lift_need()`（`LIFT_PAD=180m`）；`fly_sweep.py` 侧 `GOLD_LIFT_AHEAD=180m`、`GOLD_LIFT_SEC=1.10s`、`GOLD_LIFT_COOL=8.0s`，`gold_ahead()`/`gold_turn_advice()` 接入航线与高度，`no_descend()` 加金圈禁降，开扫打「BOSS 区域判据就绪」。

- **编号冲突（必须记住）**：代码注释里这个功能自称 **F168**，但台账 F168 已被「S 跑法 v50」占用（09:3x）—— 两处撞号。**以台账 F170 为准**，以后改这段代码看到注释里的 F168 一并改指 F170。

- **影响文件**：`FEATURES.md`（新增 F170）；代码本轮**未改动**

- **证据**：`marks/boss_fls.json`（1857B）、`marks/boss_xysg.json`（2254B）已生成；真机日志（`界面日志_20261209_100239.txt`）出现「BOSS 区域判据就绪：fls 场｜金色 2 个…／红色 10 个…」→ 功能在跑

- **回滚**：无（未改代码；`boss_guard.py` 是本轮之前已存在文件）

- **关联规则**：〇F / 五·B（避让与红线）、`feat_audit.py --miss` 体检要求

- **功能台账**：F170（补登）



## 2026-12-09 10:1x · 记账（未修）：飞行中新落的闪光不实时进 UI 地图，要等进程退出才落盘



- **类型**：缺陷记账（老板明确指示「记录这个问题，解决完成 S 跑法后再说」，**本轮不改代码**）

- **老板原话**：「发现一个 bug，由于 UI 助手的地图时常断联，刚才飞过去的时候我看到闪光 UI 了，但是地图好像没有登记，等我取消测试，回头的时候，闪光才出现在 UI 地图上」

- **根因（已定位到行，非推测）**：

  - UI 地图的闪光只有三路数据源：`marks/sparkle_log.jsonl`（`embed_map.LOG_PATH`）、`marks/sparkle_tracks.jsonl`（`TRACKS_PATH`）、`marks/sparkle_live.jsonl`（`LIVE_PATH`，只由界面自己的现场探测写）。

  - 飞行采样走 `sparkle_watch` → `sparkle_track.SparkleTracker.feed()`，但**只有 `_finalize()` 才会 append 一行到 `sparkle_tracks.jsonl`**（`sparkle_track.py` 第 375~379 行）。

  - `_finalize()` 只有两个调用入口：轨迹自然关闭（`feed()` 内部第 184 行，需命中 `MIN_HITS`/`MIN_SEC` 且判定离场或重生）与 `close_all()`（第 393 行）。

  - **`close_all()` 唯一调用点是一次性退出钩子**：`sparkle_watch.py:401` `_atexit.register(lambda: _TR[0].close_all())`。

  - 结论：**飞行途中正在跟踪的轨迹全在内存里，磁盘上没有新行** → UI 的 `reload_sparkles()`（mtime+size 增量）看不到变化 → 地图不登记；老板点停止、扫图进程退出 → atexit 触发 `close_all()` → 才补写 → 界面 500ms 雷达节拍读到 mtime 变化 → 「回头的时候闪光才出现」。**与老板描述的现象逐条吻合。**

- **加重因素**：老板同时提到的「UI 地图时常断联」是另一条独立线索（定位/区域刷新），叠加后会出现"地图明明开着却不更新"的观感；两者需分开修。

- **影响文件**：本轮只记账，`sparkle_track.py`、`sparkle_watch.py`、`embed_map.py`、`助手界面.pyw` **均未改动**

- **证据**：`sparkle_track.py:375-379`（`_finalize` 落盘）、`sparkle_track.py:383-394`（`close_all` 强制落地）、`sparkle_watch.py:401`（`_atexit` 唯一入口）、`embed_map.py:44/51/66`（三路数据源）、`embed_map.py:761`（`reload_sparkles` mtime+size 判变）；现场实测日志 `界面日志_20261209_100239.txt`

- **回滚**：无（未改代码）

- **关联规则**：〇F（闪光清空口径）、〇I（单进程红线）

- **功能台账**：不动（未实现功能不登台账）

- **修复方向（留档，动手时再评估）**：让在跟踪中的轨迹**增量落地**——`feed()` 命中 `MIN_HITS/MIN_SEC` 时立刻 append 一条 `state=open` 记录（或单独写 `sparkle_live_open.jsonl` 供 UI 只读，不污染 `sparkle_tracks.jsonl` 的"已结束轨迹"语义），`close_all()` 再写终态；同时给 UI 加"轨迹未关闭但已确认"这一路数据源。



## 2026-12-09 10:0x · F169 热键口径调整：窗口内 F7 开始 / F10 停止（F8、Ctrl+F5/F6 保留兼容）



- **类型**：口径反转（停止键由 F8 改为 F10）

- **老板原话依据**：2026-12-09「F5 开始，F6 结束有问题，F7 开始，F10 停止吧」（F5/F6 与游戏商城快捷键冲突，F7 已生效，本轮把停止键从 F8 提到 F10）

- **改了什么**：

  1. `助手界面.pyw::_bind_hotkeys` 绑定表由 `("<F7>", start), ("<F8>", stop)` 改为 `("<F7>", start), ("<F10>", stop), ("<F8>", stop)`；`Ctrl+F5/Ctrl+F6` 兼容项保留不删。

  2. 顶部提示文案由「急停：游戏里按 F10 / 鼠标甩到左上角　|　F5 开始　F6 停止」改为「F7 开始　F10 停止（F10 同急停键）」，消掉残留的 F5/F6 误导。

  3. 文件头 docstring 补一行「窗口内热键：F7 开始、F10 停止（F8 / Ctrl+F5 / Ctrl+F6 兼容旧习惯）」。

- **为什么 F10 能当停止键**：`fly_sweep.py` 的急停本来就是 F10（`VK["F10"]=0x79` + `_panic()`），与 UI 侧 `stop()` 语义一致（都是停）。两点互补：**UI 有焦点**时 Tk 的 `bind_all` 收 F10 → `stop()` 走 `terminate()`→2s 后 `kill()`；**游戏在前台**时 Tk 收不到键，由 fly_sweep 自己的全局 `GetAsyncKeyState(VK["F10"])` 急停接管，进程退出后 UI 的 `_pump()` 收尾。`stop()` 本身幂等（`self.proc is None` 直接 return），双触发只会多一次提示，不会重复杀进程。

- **影响文件**：`助手界面.pyw`、`FEATURES.md`（新增 F169、F165 标被取代）、本文件

- **证据（实测，2026-12-09 10:02~10:03）**：

  - 备份：`J:\GAL\蓝色星原助手\_backup_20261209_094600\助手界面.pyw`

  - `"J:\GAL\APbetterMap-src\.venv\Scripts\python.exe" -m py_compile 助手界面.pyw` → **PY_COMPILE OK**

  - 重启界面（先清掉 08:43 残留的两个旧实例 20828 / 96424，单实例 PID 93300，窗口起来 0.9s）

  - **start 链路**：`ui_cmd.txt` 写 start → UI **517 ms** 读到（Tk 轮询 500ms 周期，符合上限）；日志首行「[UI] 收到外部指令：start」；切图 `switch=True zone=fls` 用时 **20.2s**（`switch_map=true` 的固定开销）；10:03:01 起点定位 `(2600,2976)`、视角锁定开扫；10:03:18 日志出现「S 跑法 v50：全覆盖型｜段长 314m → 5 个 S（半波 31m），摆幅 16m，脉冲 A/D 1.20s、升降 0.50s」——**v50 参数在真机生效**；10:03:20「S 横移 A（第 1/10 个半波）」

  - **stop 链路**：`ui_cmd.txt` 写 stop → UI **243 ms** 读到，扫图进程 **404 ms** 内全部退出，`ui_cmd.txt` 被清空，无残留进程

  - 日志 `界面日志_20261209_100239.txt`

  - **未验证项**：F7/F10 的真实按键注入（`keybd_event`）测试被打断，只验到 UI 指令通道；下次老板自己按 F7 起、F10 停即为验收

- **顺带发现（未修，已记账）**：`[apm_day_clear] rc=1 清理失败 SyntaxError: invalid syntax (store.py, line 176)`——扫图启动时的日常清理脚本报语法错，已被备份 `user.json.bak_20261209_100302` 兜住，不阻断扫图（后续正常起飞），但每次开扫都会报一次，需另查 `store.py:176`

- **回滚**：把 `_backup_20261209_094600\助手界面.pyw` 拷回项目根即可（恢复 F8 停止、文案恢复旧版）

- **关联规则**：F160 的热键起因（F5/F6 撞商城键）、`fly_sweep.py` 急停 F10 既有口径

- **功能台账**：F169（新增）、F165（标被取代）



## 2026-12-09 09:3x · F168 S 跑法 v50 校准：按手动双通道实测放大脉冲 + 根治「ground=0 就压降」的贴地



- **类型**：阈值调整 + 修复（旧纵向判据缺陷）+ 参数校准

- **老板原话依据**：2026-12-09「S 跑法我看不到」「我直接贴地了」；以及老板要求**先采集再改、别猜**：「按键+画面两个通道都采一遍，看我手动是怎么飞的」。

- **证据链（本轮先采集后改，不靠推断）**：

  - 双通道采集 `fly_sweep/temp/kbcap_20261209_092419_manual2_summary.md`：老板手动飞 60.0s、9.1fps、548 帧、72 次按键按下，画面累计 dx +299px / dy -173px。每键均值 **A 1506ms / D 1240ms / SPACE 1696ms / LCTRL 2838ms**。

  - 对照脚本旧值 `LAT_HOLD=0.28` / `VERT_HOLD=0.09`：只有手动量的 **1/5 ~ 1/4**，所以 S 跑法在画面上等于没动。

  - 贴地真因（**不是视角问题**）：08:43 日志 `界面日志_20261209_084320.txt` 的 10 段里 6 段基线地形占比 0%，全轮 **压降 27 次 : 补升 5 次**，净向下必贴地。查 `sparkle_watch.frame_metrics()`：`ground` 只统计绿/棕/土（H18~95、S≥35、V≥45），**空域/云海/水面/雪地/石地恒为 0**；旧判据 `ground <= GND_LOW(0.22) → DOWN` 在 `ground=0` 时**恒成立**，于是每拍都往下砸。

- **改了什么**：

  1. **脉冲时长按手动量放大**：`LAT_HOLD` 0.28→**1.20**、`LAT_HOLD_FAST` 0.25→**0.85**、`LAT_COOL` 0.55→**1.10**、`VERT_HOLD` 0.09→**0.50**、`VERT_MAX_SAME` 4→**3**；`TICK` 保持 0.40。

  2. **摆幅上调**：`MODES` 的 `cover` A 10m→**16m**（半波 32.5m，偏角约 28°）、`fast` A 6m→**10m**。

  3. **压降只认"天空占比高"**：以 `SKY_HIGH=0.72` 作为唯一可靠压降信号；删除 `ground<=GND_LOW and blue>=BLUE_DOWN_MIN → DOWN` 这条会误判的规则。

  4. **`GND_LOW` 改义**：0.22→**0.12**（贴地实测 12~24%，取 12% 兜住），不再用于压降，改作"抬升判据的地形存在阈值"。

  5. **新增地形可信门槛** `GND_TRUST_MAX=0.08`：本段历史最大地形占比低于 8% 即判"地形不可信"，此时除 `blue>=SKY_HIGH` 外一律纵向 HOLD，不许瞎动。

  6. **新增抬升档 `SKY_MID=0.35`**：地形可信且 `blue<=0.35` 且 `ground>=GND_LOW`（或高于基线 HYST）→ 抬升；0.35~0.72 之间留死区防震荡。

  7. **压降无效自停**：`DOWN_NOPROG=3`、`DOWN_FREEZE_SEC=8.0`；压降后地形占比增 > `HYST*0.5` 视为有效并重置计数，连续 3 次无进展则纵向静默 8s。

  8. **修旧 `same` 计数缺陷**：原实现每拍同向 +1 且永不递减，稳定场景下升降会被永久锁死；改为"已发脉冲次数"语义，方向切换清零，且上次动作确实改变画面（`|ground-_last_g| > HYST*0.5`）也清零。UP 受 `VERT_MAX_SAME` 限次防越抬越高，仅"贴脸地面"强制抬不受限。

  9. **长按横移期间保持 W**：`fly_sweep.py` 的 `s_run_tick()` 在横移/升降的 finally 补 `key_down(VK["W"])`，否则 1.2s 长按 A/D 会变成原地横移不前进。

  10. **日志可见性**：`begin_leg()` 前缀改为「S 跑法 v50」并动态打印实际 `A/D %.2fs、升降 %.2fs`；`snapshot()` 增加「地形可信/地形不可信 + 本段最大地形占比」「压降自停 N 次」。

- **影响文件**：`s_run.py`、`fly_sweep.py`、`FEATURES.md`（新增 F168、F158 参数行同步标注）、`REQUIREMENTS.md`（五·B 第 4 点参数更新、新增五·C）、本文件、`output/任务日志_20261209.md`

- **证据**：

  - `py_compile s_run.py fly_sweep.py` 通过。

  - 离线导入自检：`plan(260.0,'cover')` → 4 个 S、半波 32.5m、摆幅 16m；常量读出 `LAT_HOLD=1.2 / LAT_COOL=1.1 / VERT_HOLD=0.5`。

  - 离线闭环模拟（动作确实改变高度）：空域 `ground=0 blue=.50` 抬/压 **0/0**（旧版此场景必贴地）；起始高度 0.95/0.75/0.50/0.30/0.20/0.05 六种末段均收敛 `alt≈0.36`、区间 `[0.33,0.39]`；600 拍长跑无漂移；260m 段 7 次 A/D 严格交替 `(30,A)(61,D)(94,A)(126,D)(158,A)(191,D)(224,A)`。

  - `python check_funcs.py` → **OK 135 / MISS 0**。

  - **未做真机复飞**：全部为离线代码改动与模拟验证，飞行行为未在游戏内实测；验收看下次开扫日志出现「S 跑法 v50」「地形可信/不可信」「压降自停 N 次」，且压降次数不应再远多于补升次数。

- **回滚**：`_backup_20261209_092857\s_run.py`、`_backup_20261209_092857\fly_sweep.py`（项目根）。

- **关联规则**：〇I（仅本地纯计算改动，未起第二进程、未连 8765）、五·B 第 4 点（S 跑法覆盖约束）、五·C（v50 纵向判据）。

- **功能台账**：F168（新增）、F158（参数行同步标注 v50 上调）

- **遗留待办（老板已明确排序）**：UI 助手地图「自动抓捕角色」异常、定位地图在城邦仍显示山谷——本轮**只记账不动手**，S 跑法优先。



## 2026-12-09 08:0x · F167 视角方案改向：从「双向闭环低头」换成「锁视角 + 天空救急」



- **类型**：口径反转（上一版 F167 草案作废）+ 功能新增

- **改了什么**：

  1. 顶部参数块换成锁视角口径：`VIEW_LOCK=True`、`PITCH_DOWN_PX=90`、`PITCH_LV_SKY=0.88`、`VIEW_LOCK_COOL=6.0`；删除 `PITCH_UP_PX / PITCH_LV_GROUND / PITCH_LV_EVERY / PITCH_ZERO_STEPS / PITCH_ZERO_COOL` 这套闭环参数。

  2. `Pilot.pitch(px, wt, force=False)` 加锁视角闸门：`VIEW_LOCK=True` 且 `force=False` 时**直接返回**，只记前 5 条「🔒 锁视角：拦下俯仰 ±Npx」。转场前抬头 `pitch(-PITCH_PX)`、脱困抬头、S 跑法起伏配合俯仰等历史调用点一律失效——首测镜头朝天正是这些调用累积出来的。

  3. 新增 `Pilot.view_lock_rearm(tag)`：清 `_pl_next` / `_pl_block`，打「🔒 视角已锁定（tag）：摄像机已摆正到正前方，后续垂直视角不再改动」。

  4. 接入两处 rearm：`after_tp_lift()` 末尾（`clear_ui_block()` 之后，即传送落地+收掉面板后）、`mm_scan_run()` 开扫起手；后者另打一行「🔒 视角锁定：开（…）」。

  5. `Pilot.pitch_level()` 由"双向闭环水平校正"退化为**天空救急**：天空 ≥88% 且地面 ≤20% 才单发低头 90px，冷却 6s，日志「🖱 天空救急：镜头朝天 xx% → 单发低头 90px（锁视角，不做闭环）」；取消"地形压地→抬头"反向校正。

  6. `Pilot.sky_trim()` 里那记低头改 `force=True`（归入救急；high 模式本就 `SKY_ALT_GUARD=False` 不走这条路）。

- **为什么改（老板原话依据）**：老板 2026-12-09 08:0x：「我看你搞了很麻烦，有直接锁住视角的方案吗？传送后视角摄像机会强制正式前方，这时候锁住。」——游戏在传送落地后会强制把摄像机摆正到正前方，那一刻就是天然的水平基准，不需要脚本去追；追也追不回来（首测 42 次校正全败，天空仍 93~95%）。

- **影响文件**：`fly_sweep.py`（顶部参数块、`pitch()`、`view_lock_rearm()`、`pitch_level()`、`sky_trim()`、`after_tp_lift()`、`mm_scan_run()`）

- **证据**：

  - `python -m py_compile fly_sweep.py` → COMPILE OK。

  - `python check_funcs.py` → **OK 134 / MISS 0**，「根目录覆盖正常，全部命中」。

  - **飞行行为未验证**：本轮改完未真机复飞。下次开扫验收点在日志：开头应出现「🔒 视角锁定：开」，传送落地后出现「🔒 视角已锁定（传送落地后）」，随后航段内**不应**再出现「🖱 天空救急」（除非真被甩朝天），且「🔒 锁视角：拦下俯仰」最多 5 条。

- **回滚**：`_backup_20261209_041800/`（`fly_sweep.py.bak`、`REQUIREMENTS.md`、`CHANGELOG.md`、`FEATURES.md`）；关锁视角可临时把 `VIEW_LOCK=False`（恢复旧的双向俯仰行为已无参数，需整体回滚）。

- **关联规则**：〇E（改前备份）、台账同步（`FEATURES.md` F167）

- **功能台账**：F167（新增，替代同日作废的草案口径）



## 2026-12-09 04:0x · F160 五项现场问题：定位主动恢复 / 红线判定提速 / Shift 加速 / 删闪光截图 / 热键 F7F8 / 地图常时刷新



- **类型**：功能新增（4）+ 口径反转（2）+ 删除功能（1）+ 阈值调整（1）

- **改了什么**：

  1. **定位丢失主动恢复**（新 `fly_sweep.lose_recover()`）：分级 ①1~2 次静等 2s ②第 3 次起短脉冲 + 视角扰动 ③丢定位累计 >30s（`LOSE_UI_AT`）切人强刷 UI ④>55s（`LOSE_ESC_AT`）地形脱困；主循环与 `run_sweep` 两处 `time.sleep(3); continue` 死等**全部作废**，改调该函数。

  2. **红线判定提速**：`mm_probe()` 新增 `MM_CACHE_SEC=0.25` 短缓存（`force` 参数可穿透），`mm_probe` 单次耗时 >= `MM_SLOW_SEC=0.80` 打「⌛ 红线判定 %.2fs（state / why）」慢日志（直接把「最拖的那次」量化出来），`self.mm_hit` 记调用/命中数；`_hd_off`（停用 heading 扇区剔除）自愈 60s→20s（`HD_OFF_RESEC=20.0`），UNSEEN 补抓屏/形状损坏判定。判据真值（F01/F69/F70）一个字没改。

  3. **姿态口径 v49**：陆行坐骑空格×2 不成再补 1 下（`MOUNT_SWITCH_TAP_MORE=3`）同样起飞；飞行坐骑空格×3=连升 3 下，新增 `pose_state.climb()`（`FLY_CLIMB_TAP_N=3`）统一掉高/脱困按键。

  4. **Shift 加速**：新增 `Pilot.sprint_try()`，`SPRINT_ENABLE=True / SPRINT_CD=5.5 / SPRINT_HOLD=0.35 / SPRINT_MIN_M=120`（贴界用 `mm_state()` 非 FREE 即不按）；只在 `advance()` 长直线且红线 FREE 时短按一次，S 横移相位/贴界/脱困/传送一律不按。

  5. **删除闪光截图功能**：`sparkle_watch._announce()` 只响铃不再 `Judge.save_hit()`；`add()` 不再落场景图（`SHOTS_PER_POINT=0`），`_save()` 标注作废但保留签名供外部脚本兼容。坐标/轨迹/UI 地图标记（F143/F144）全部保留。

  6. **热键 F5/F6 → F7/F8**：主键 `F7` 开始、`F8` 停止，`Ctrl+F5`/`Ctrl+F6` 为兼容备选，顶部提示同步；F5/F6 单键绑定**作废**（游戏商城快捷键冲突）。

  7. **助手地图常时刷新**：`RADAR_TICK_MS 700→500`、`LOC_TICK_MS 1500→1000`；新增 `MapSource.live_count()` 黄层哨兵，`_map_tick` 满足「黄层格数变化 / 定位位移 >3m / 闪光文件变化」任一条件立即重绘，不再依赖扫图进程。

- **为什么改（老板原话依据）**：「01:17:34 起连续『定位丢失，暂停重试』……这东西能改善吗？红线判定有时候挺久的，次数是次数，最拖的最久？」「陆行三下空格也是起飞，空中三下就升 3 下……shift 是加速，5 秒左右 CD，你判定下加不加加速快捷键。」「有找到闪光后截图的命令，但是现在有直接标记在 UI 界面地图的功能，可以删除那个功能了。」「助手 UI 的地图不是时时更新的，不开始的情况下不会更新，这不好，黄色覆盖功能时时更新，和 map 那样。」「F5 F6 两个按键游戏里是商城快捷键，导致按键重复，所以开始，停止好像失败了？」

- **影响文件**：`fly_sweep/fly_sweep.py`、`fly_sweep/pose_state.py`、`fly_sweep/sparkle_watch.py`、`fly_sweep/embed_map.py`、`助手界面.pyw`、`fly_sweep/FEATURES.md`、`fly_sweep/REQUIREMENTS.md`、`fly_sweep/CHANGELOG.md`、`fly_sweep/output/任务日志_20261209.md`、`output/F160_修改意见与方案_20261209.md`

- **证据**：

  - 现场量化（`fly_sweep_20261209_004138.log`，949 行 / 00:41:38→01:24:26）：定位丢失暂停 19 次、最长一段 117s；红线/边界 179 次 123 段、最长连续 10s、总占时约 47s；高度纠正 105 次、刷新 UI 74 次、盲飞 19 次；相邻推进最大间隔 153s（00:52:26→00:54:59）与 138s（01:17:25→01:19:43）。

  - `python -m py_compile pose_state.py sparkle_watch.py embed_map.py fly_sweep.py` → OK；`py_compile 助手界面.pyw` → OK；AST 复核 `lose_recover/_lose_stir/_lose_done`、`Pilot.sprint_try`、`pose_state.climb`、`MapSource.live_count` 均在位。

  - **未验证**：真机未飞（老板要求改完再测 S 飞行）；`MM_CACHE_SEC` 与 `sprint_try` 的实机收益、`climb()` 在真机的高度响应均待这轮试飞取数。

- **回滚**：`fly_sweep/_backup_20261209_033817/`（`fly_sweep.py.bak`、`pose_state.py.bak`、`sparkle_watch.py.bak`、`助手界面.pyw.bak`）；热键可改回 F5/F6 一处绑定；`SPRINT_ENABLE=False` 即关闭 Shift 加速。

- **关联规则**：REQUIREMENTS 〇M（M1~M6）、〇H H1/H2·v49、五·B 第 1 条

- **功能台账**：F160/F161/F162/F163/F164/F165/F166（新增）；F89 闪光场景截图部分标被取代、F151 F5/F6 标被取代



## 2026-12-09 02:3x · 功能新增：S 跑法 / 飞行中姿态守卫 / 视角校正 / temp 截图清理（老板第 2-6 点）



- **类型**：功能新增（4 项）+ 文档

- **改了什么**：

  1. 新增 `s_run.py`（准 S 跑法纯计算）：`plan()` 按段长算 S 个数 n、实际半波 `lam_eff=L/(2n)`、横向覆盖；`Runner.tick()` 按**已飞米数**切相位发 A/D 短脉冲，按 `sky/ground` 双门限 + 6s 滑动中位数基线发 SPACE/CTRL；同拍高度优先，A/D 与升降绝不同拍；画面 `lowgrad` 过高（洞内/贴墙/全水）冻结升降。

  2. `fly_sweep.py` 新增 `Pilot.flying_pose_guard()`：飞行中每 `POSE_WATCH_EVERY=1.2s` 判一次姿态，视觉 `walk`（坐骑掉了/被取消）或 `ride_land`（两栖按 Ctrl 落地）→ 连续 2 拍才动手，调用 `pose_state.ensure_fly`（内部按 v48 契约：走路空格×3、陆行坐骑空格×2 切飞行、不确定 T 取消再来），恢复期间 W 保持按住。补掉"POSE_GUARD 只管起飞前、管不到整条航段"的缺口。

  3. `fly_sweep.py` 新增 `Pilot.pitch_level()`：地形占满画面→抬头 28px、全天空→低头 28px，每 2s 最多一次，只在 S 跑法开启时生效（避免和低空扫描"低头找精灵"打架）。

  4. 新增 `temp_clean.py`：只清 `temp/` 下图片，按 mtime 保留 N 天，白名单 `now_frame*`/`*mosaic*`/`aa_失锁兜底_end*`；默认 dry-run。

  5. `助手界面.pyw` 参数区新增两行：「S 跑法（曲线起伏飞行）」+ cover/fast 下拉、「飞行中姿态守卫」「开扫前清理旧截图，保留 N 天」；配置随 `ui.json` 存取；命令由新增 `_fly_opts()` 拼接。

  6. 新增命令行：`--s-run` / `--s-run-mode cover|fast` / `--no-s-run` / `--no-pose-watch` / `--no-pitch-level` / `--temp-clean <days>`。

- **为什么改（老板原话依据）**：「有些坐骑是两栖的，按 ctrl 落地后是变成陆地坐骑。后面我看到人物降到水沟，变成陆地坐骑，然后取消坐骑，变成走路了……变成走路，陆地坐骑或者发现速度面板消失了，就连续按空格三下。不管飞行，陆地坐骑，还是走路，三下空格都是飞。」「S 跑法……在高度相对锁定的空间里，通过数学曲线飞行的控制，应该能保持一定高度，并且，闪光探测是 100 米半径，只要在 100 米以内一次 S 升降，就能保证探测到。」「一直截屏监控会不会耗费很大存储空间，有定期删除的功能吗？」「在 UI 界面里添加这个功能，勾选后改变飞行轨迹。」

- **影响文件**：`fly_sweep/s_run.py`（新）、`fly_sweep/temp_clean.py`（新）、`fly_sweep/fly_sweep.py`、`助手界面.pyw`、`fly_sweep/FEATURES.md`、`fly_sweep/REQUIREMENTS.md`、`fly_sweep/CHANGELOG.md`、`fly_sweep/output/任务日志_20261209.md`

- **证据**：

  - `python -m py_compile fly_sweep.py s_run.py temp_clean.py` → OK；`python -m py_compile 助手界面.pyw` → OK。

  - 离线自测（`temp/test_s_run.py`）：cover 200m → n=3、半波 33m、横移 5 次、稳定画面升降 0 次、贴地 ground=85% 触发 SPACE、`lowgrad` 高时冻结升降；覆盖自检 fast 每拍横移 1.0m/纵向 4.0m、cover 1.9m/2.8m，均满足 100m 探测半径。

  - `temp_clean.py --days 3` 预览：temp 10490 文件 / 4123.8MB，超 3 天 3607 文件 / 1459.5MB（**未删除**）。

- **回滚**：`fly_sweep/_backup_20261209_021648/`（`fly_sweep.py.bak`、`助手界面.pyw.bak`、`CHANGELOG.md`、`FEATURES.md`、`REQUIREMENTS.md`）；UI 勾选默认关闭，`--no-s-run` 可强制回直线。

- **关联规则（REQUIREMENTS 条号）**：第 9 条（不猜结论）、五·B 新增节（飞行形态契约与 S 跑法约束）、第 10 条附近存储策略。

- **功能台账**：F158（新增）、F159（新增）。

- **未验证**：S 跑法真机未飞（离线自测通过）；两栖坐骑 Ctrl 落地 → `ride_land` 视觉识别未真机打点；`pitch_level` 与低空扫描"低头找精灵"的冲突强度未实测。



## 2026-12-09 00:5x · 修复+口径反转：定位主链改回内置 mapcore 模板匹配（真机已飞起来）



- **类型**：修复 + 口径反转（老板原话：「就是这么做，我之前一直要求你这么做，但是你绕着我。」）



- **为什么改**：08 日 19:19 切「本地视觉」后，主链实际是临时 SIFT（`nav_locate` + `locate_source.read_local`）。落地帧几何基本正确（弗利斯城邦 RANSAC 内点 4、散布 0.244、残差 0.27px）却被判据拒掉，现场表现＝`未出坐标` → 传送兜底 → 落地又读不到坐标 → 被上层当传送失败 → 换门重传 → **「传送好多次、一次都不飞」**。而 AP 的匹配算法与瓦片早已物理内置在 `fly_sweep/mapcore/`（〇I），一直没接。



- **改了什么**：

  1. **新增 `mapcore_locate.py`**（约 230 行）：经 `map_home.ensure_path()` import 内置 `bsm.MapData / Matcher / Tracker`；用 `bsm.calibrate.detect_minimap + crop_roi` 把实时小地图归一化（本机 1600x900 客户区 → 310x290），调 `Matcher.global_search(SCALES)`，输出 8192 域世界坐标 `{x,y,heading,region,score,margin,scale,circle,ms,mode,state,provisional,why}`。

  2. **常驻 `Tracker`（按 AP 原生流程，不是单帧裸搜硬判）**：`read_frame()` 先 `tr.step()`，需要时 `global_search` 多帧投票后 `tr.verify_search()`；连续帧走 `tracking`（实测 30~50ms/帧），失锁才重新 `search`。

  3. **接进定位主链**：`locate_source.py` 新增 `_read_mapcore()`，`read_local()` 截帧后**第一顺位**走 mapcore，失败才退回 `nav_locate`（SIFT）；外部 AP / 8765 仍按〇I 默认禁用。

  4. **传送落地语义分离**：`tp_goto.py` 新增 `class TpSent` + `TP_SENT` 哨兵——**点到传送按钮即传送成功**，落地读不到坐标返回 `TP_SENT(sent=True, fresh=False)`，不再当失败；`fly_sweep.py::_tp_relocate_scan()` 改为最多试前 2 个门（＝最多重传 1 次），拿 `TP_SENT` 只等定位恢复（20 次 × 2s＝40s），**绝不换门**；`tp_teleport.py` 同步识别 `sent=True`（1 处判定）。

  5. **SIFT 降级为备用**：`nav_locate.py` 放宽 `MIN_INLIER_RATIO 0.5→0.40`、`MAX_MEDIAN_ERROR 1.7→2.2`、`MIN_SPREAD_CIRCULAR 0.28→0.20`、`MIN_SPREAD_FULL 0.35→0.26`；`locate_source.py` 放宽 `LOCAL_MIN_INLIERS=5 / LOCAL_MIN_INLIER_RATIO=.40 / LOCAL_MAX_MEDIAN_ERROR=2.2 / LOCAL_DOMINANCE=2.0→1.6`。**这些阈值只服务备用链，不再当主定位。**

  6. **Python 3.7.6 兼容（关键卡点）**：运行时是 ALAS toolkit `3.7.6`，`mapcore/bsm` 原为高版本写法，主链一 import 就崩。已修：`mapdata.py`（`itertools.batched` try/except 回退、去 walrus、`_unlink_quiet()` 替代 `Path.unlink(missing_ok=True)`）、`calibrate.py`（`return *registered, x` → 元组拼接，2 处）、`locator.py`（`Fix.margin: float | None` → 字符串注解）、`imageio.py`（`np.fromfile(str(path))`、`NamedTemporaryFile(dir=str(...))`、`unlink()` try/except）。



- **口径反转（双向）**：

  - 新增〇L：定位主链顺序固定为 `mapcore_locate`（内置 Matcher/Tracker）→ `nav_locate`（SIFT，仅交叉校验/备用）→ 外部 AP 永久禁用；并写死 3.7 兼容红线与「margin 塌到 0.01 时禁止靠放宽 margin 硬判」。

  - 〇J 追加 J8：点到传送按钮即成功，落地无坐标只等定位恢复。

  - **作废**：「本地视觉＝临时 SIFT 主链、靠放宽阈值救定位」的做法；「落地读不到坐标＝传送失败 → 换下一个门重传」的旧行为。



- **影响文件**：新增 `mapcore_locate.py`；改动 `locate_source.py`、`tp_goto.py`、`tp_teleport.py`、`nav_locate.py`、`fly_sweep.py`、`mapcore/bsm/{mapdata,calibrate,locator,imageio}.py`、`REQUIREMENTS.md`（〇L 新增、〇J·J8、历史段）、`FEATURES.md`（F154~F157）、`output/任务日志_20261209.md`



- **证据（全部实测）**：

  - **MapData/Matcher 可从内置目录加载**：`MapData` 三区域 `xysg/fls/xll`，levels `2=(4096,4096,3) / 8=(1024,1024,3)`（xll 为 `1024/256`）。

  - **尺度口径纠错**：最初误用 `factor 7~8` / `3~12` 跑不稳；读 AP `app.py::timed_search/replay` 后确认真实输入是 `SCALES≈1.7~1.78` 或 `WIDE_SCALES 1.5~2.0`，按此三张历史失锁帧全部稳定命中 `fls≈(3328,6558)`，score 0.806~0.820、margin 0.244~0.252。

  - **3.7 运行时验收**：`t_py37_locate_20261209_003510_789.py` → 6 帧 6 中（首帧 `search` `fls (3326,6558)` score 0.807，其后 `tracking` 同位置；`stats={'frames':6,'hits':6,'err':None,'ready':True}`）；`t_py37_import.py` → `mapcore_locate / nav_locate / locate_source / tp_goto` 四模块 3.7 下全部导入成功。

  - **3.7 实时取位 6/6**（`t_py37_live.py`，走 `locate_source.read_local`）：首帧 `search` `fls (3318,6578)` score 0.834、耗时 1.53s；后续 `tracking` score 0.810~0.882、耗时 **0.03~0.05s**；`status=定位 本地视觉（0s 前出坐标）`。

  - **真机扫描已飞起来**：界面 `temp/ui_cmd.txt=start` → `fly_sweep_20261209_004138.log`（子进程 PID 104024，`python 3.7.6`，`--region fls`）。00:41:38→00:47 统计：**航段 5/400、到位 14 次、`未出坐标` 0 次、`定位丢失` 0 次**；过程行「航段 1/400 方位 0° … 换道推进 152m 到位」「MAP红线预警（距红线 104m）→ 空中改道 218° 继续飞」「⛔ 到达地图边界 @ (3328,7383) 红线距界10m → 收手不硬飞」「✔ 盲飞 1.0s 后定位恢复 @ (3256, 7084)，接回正常推进」。对照修复前同一入口：`fly_sweep_20261208_231403.log` 全篇 `未出坐标` + 反复换门传送、0 航段。

  - `py_compile`：`fly_sweep.py / locate_source.py / mapcore_locate.py / tp_goto.py / tp_teleport.py / nav_locate.py` 全部通过；3.7 下同样通过。

  - **未验证**：`TP_SENT` 分支尚未在真机触发（本轮扫描一直有坐标、没走传送兜底），逻辑已改但只有离线代码路径证据。



- **回滚**：`_backup_20261208_234139/`（`fly_sweep.py`、`locate_source.py`、`tp_goto.py`、`nav_locate.py` 改前原件）、`_backup_20261209_003039/`（`mapcore/bsm` 的 `mapdata.py`、`calibrate.py`、`locator.py`、`imageio.py`、`heading.py` 改前原件）；`mapcore_locate.py`、`locate_source.py::_read_mapcore` 为纯新增，回滚只需删掉/不调用。`tp_teleport.py` 仅 1 处 `getattr(pos,"sent",False)` 判定，回滚删该分支即可。



- **关联规则**：〇L（定位主链，新增）、〇J·J8（传送落地语义）、〇I（只 import 内置 `mapcore`，未起第二个进程、未连 8765、未读 AP 外部目录）、〇H（姿态守卫未改动）



- **功能台账**：F154（新增）、F155（新增）、F156（新增）、F157（新增）



## 2026-12-08 20:1x · 口径反转：地图**全内置**（单软件单进程），彻底停用外部 APbetterMap / 8765



- **类型**：口径反转 + 修复（老板当场质问"明明已经做完集成了，还绕不开"）

- **改了什么**：

  1. **源码/资源物理内置**：`bsm` 包（34 文件）、`assets`（11 文件）、`data`（`lan.json`/`user.json`）、`maps`（4278 文件 / 263.4MB，原为 Junction，已复制实体）全部落到 `fly_sweep/mapcore/`；新增 `map_home.py` 作为唯一路径入口（`MAP_CORE/MAP_DATA/MAP_MAPS/MAP_POI/MAP_CACHE/MAP_TILES/MAP_BOUNDARY`），并在 `ensure_path()` 里把外部 AP 根目录从 `sys.path` 踢掉、补 `itertools.batched` 垫片（让内置 `bsm` 能在助手自带 Python 上跑，不再借 AP 的 venv）。

  2. **协议层停用 8765**：`locate_source.read_ap()/ap_online()` 默认禁用（仅 `FLY_AP_DEBUG=1` 排障）；`fly_sweep.ap_state()` 保留函数名但改调 `local_state()`（只读 `locate_source.last_local_ok()`，零 HTTP）；`_sweep_day_probe()` 改进程内直读 `mapcore/data/user.json` + `bsm.explore.ExploreGrid`；`gap_sweep.ap_state()/load_paint()` 改内置；`apm_guard.start()`、`apm_clear_sweep.start_ap()/call()` 调用即抛错；`ensure_ap.st()` 改 `local_state()`；`blind.py/climb_live.py/hill_escape.py` 的 `ap()` 改内置状态；`heading_local.py` 的 sys.path 改 `map_home.ensure_path()`。

  3. **路径层清理**：`fly_sweep.py`、`mapdata.py`、`region_map.py`、`gap_sweep.py`、`apm_day_clear.py`、`sparkle_report.py`、`align_shot.py` 等 37 个脚本的硬编码外部 `J:\GAL\APbetterMap-*` 路径全部改 `map_home.*`；`fly_sweep.read_pos()` 删除 `_AP_DOWN/_AP_DOWN_TTL` 退避状态机，只剩本地视觉一条路；`sparkle_watch` 跨日日清改 `sys.executable`（不再用 AP venv python）。

  4. **文档**：`REQUIREMENTS.md` 新增〇I「单软件·地图全内置铁律」（每次开工必读）；本文件、`FEATURES.md`（F148/F149）、`README.md`、`output/任务日志_20261208.md` 同步。

- **为什么改（老板原话依据）**：「map的源码已经下载了，你之前有记录……把源码复制过来，集成内置到一个软件，我不想打开2个窗口，或者后台运行两个程序，把所有导致需要打开map的功能协议全更改指向内置的。把这点记录到备忘录，日志等说明文档中。每次工作都读一遍，老是调动map，明明已经做完集成了，还绕不开。」

- **影响文件**：新增 `map_home.py`、`mapcore/**`；改动 `fly_sweep.py`、`locate_source.py`、`embed_map.py`、`mapdata.py`、`region_map.py`、`gap_sweep.py`、`apm_guard.py`、`apm_day_clear.py`、`apm_clear_sweep.py`、`ensure_ap.py`、`heading_local.py`、`sparkle_watch.py`、`sparkle_report.py`、`blind.py`、`climb_live.py`、`hill_escape.py`、`alt_rescue.py`、`align_shot.py` + 19 个离线标定/分析脚本（仅路径常量）。

- **证据**：`python map_home.py` 自检 `audit=[]`、POI 5 文件、cache 17 文件；`python -c "import map_home, bsm.store, bsm.explore, bsm.mapdata, bsm.poi, bsm.render, bsm.sparkle, embed_map"` 全 OK（Python 3.11.8）；`apm_state` 探测 8765 不再被调用；全库 tokenize 级复扫，真代码级外部依赖从 189 行降到 60 行且剩余均为「兼容常量名 / 明确禁用句 / 归档目录」。

- **回滚**：`_backup_20261208_194650`（fly_sweep/embed_map/locate_source/map_home）、`_backup_20261208_200500`（fly_sweep 全量 py）。回滚只需覆盖回这两个目录，`mapcore/` 可保留（纯新增，不删不影响旧路径）。

- **关联规则**：REQUIREMENTS 〇I（I1~I6）

- **功能台账**：新增 F148（内置地图内核）、F149（全库禁外部 map 协议）；F137 由「改 AP 存档」改述为「清内置 mapcore 存档」



## 2026-12-08 09:40 · 修复：地图页失败文案去「AP 不可用」、缩放下限收紧、heading 本地化收尾



- **类型**：修复 + 口径澄清



- **改了什么**：

  1. `助手界面.pyw::_map_ensure()` 两处失败文案由「AP 纯模块不可用」改为「地图模块导入失败 / 地图模块不可用」，并附当前解释器路径 `sys.executable`；

  2. 新增 `_ui_log()`，把地图页失败原因追加到 `助手地图错误.log`（时间 + 解释器名 + 原因，>200KB 自动转 `.1`），导入失败 / 不可用 / 渲染失败 / ImageTk 失败四处均落盘；

  3. `_map_zoom_limits()` 下限由 `contain*0.98` 收紧为 `contain`（不许缩得比整张方图还小，避免画布中间缩成小黑图、两侧全空），上限由 4.0 降为 2.0；

  4. `locate_source.status_text()` 待出坐标提示由「需游戏窗口可抓帧」改为「小地图要在已采集过的区域」（抓帧实测可用，旧文案误导）。



- **为什么改（老板原话依据）**：「双击打开助手后提示 AP 不可用……地图放大缩小有问题，地图排版也不好，右边大块黑色区域」「本地视觉只给 x, y，朝向 heading 仍只有 AP 能给？为啥，能抄相关代码吗？如果需要 AP，之前的改动就变成没意义了」。



- **影响文件**：`助手界面.pyw`、`fly_sweep\locate_source.py`（`fly_sweep\heading_local.py` 本轮未改逻辑）。



- **证据**：

  - 走完整双击路径（`打开助手界面.bat`）启动，探针 `ui_probeB.json`：`canvas 972x464 zoom 0.11865`，状态 `新芽山谷（第一张图）　铺满 12%　闪光可见 56 点（画成 10 簇）　传送点 11 个（标名 11）`，**页面无 AP 不可用字样**；`助手地图错误.log` 未生成（地图页零报错）；再次双击时 `p2.HasExited=True`、`51086` 仅一个监听进程（单实例生效）。

  - 缩放锚点数值验证（`temp\zoom_check2.txt`）：11.9% → 45.3% → 全图 5.7% 往返，鼠标锚点世界点回投屏幕误差 0.15~0.68px，跨 12.5% 重采样档无跳变。

  - 进程说明：venv `pythonw.exe` 是 launcher，会派生 runtime `pythonw.exe`，两个进程为父子关系，不是两个窗口。

  - heading 已本地化：本地视觉同帧一次给出 `本地视觉 (3359, 3865)，朝向 107.2°，夏露露村 内点 80`（`locate_source.read_local()` + `heading_local.heading_from_frame()`）。

  - 本地视觉暂不出坐标的真实原因：当前帧小地图 ROI `(64,45,160,160)` 只提取到 **4 个特征点**（正常帧 15~19 内点、上百关键点），三张图匹配均 0 内点 → 属「小地图不在画面 / 不在已采集区域」，不是缺 AP。



- **回滚**：`助手界面.pyw.bak_20261208_094057`、`locate_source.py.bak_20261208_094057`。



- **关联规则（REQUIREMENTS 条号）**：F7、F140、A1。



- **功能台账**：F140 补充（heading 本地化 + 失败自诊断）、F141 新增（地图页失败日志）。



---



## 2026-12-08 06:0x · 口径更正：AP 界面按钮不是主线，取消「重启 AP 验证按钮」待办



- **类型**：口径反转（文档）+ 作废待办（不涉及代码改动）



- **改了什么**：

  1. `REQUIREMENTS.md` 〇F 新增 **F7「AP 界面按钮不是主线」**：v51 起地图/黄层/闪光标记/手动清单个全部在 `助手界面.pyw` 地图页，不启第二个 APP；验收 = 开助手 → 地图页 → 点闪光簇 → 「已捕捉，清掉」→ 该点消失。**不许**以「要重启 AP 才能验」挂成未完成。

  2. `REQUIREMENTS.md` 〇F 的 F1 第 1 项入口改写为助手地图页；F5 表把「手动清空按钮」拆成 **主线**（`embed_map.py::MapSource.clear_point` + 助手地图页弹窗）与 **非主线遗留**（`bsm\ui.py::clear_selected_sparkle`），并把「改完要重启 AP」改为「改 bsm 纯数据模块不需重启 AP，只有改 `bsm\ui.py` 这类界面代码才要」。

  3. `FEATURES.md` F134 说明补注：主线入口为助手地图页，AP 详情面板同名按钮属 v50 遗留非主线。

  4. 任务日志「还没做」第 2 项划线作废。



- **为什么改（老板原话依据）**：老板 2026-12-08 06:0x 质疑「AP 界面按钮真点验证 —— 要重启 APbetterMap 加载新 ui.py，属〇E 弹窗授权。你说重启我就弹窗。？不是没使用 map 了吗？」——上轮把 v50 阶段（尚未内嵌地图）的验证项沿用到 v51，口径自相矛盾：既然不再跑 AP 界面，重启 AP 只为一个已弃用的按钮毫无必要。



- **影响文件**：`fly_sweep\REQUIREMENTS.md`（〇F F1/F5/F7）、`fly_sweep\FEATURES.md`（F134 说明）、`fly_sweep\output\任务日志_20261208.md`（待办作废）、本文件



- **证据**：等价能力已在助手侧实测通过 —— `ui_clear_test2.py` 可见点 59→58→59、隐藏 0→1→0、`marks\sparkle_state.json` 无脏数据；`ui_map_test.py` → `UI SMOKE OK`。AP 未重启、`bsm\ui.py` 改动在 AP 内不生效，但已不影响任何主线功能。



- **回滚**：无代码变更，回滚只需还原上述文档改动。



- **关联规则**：REQUIREMENTS 〇F-F1 / 〇F-F5 / 〇F-F7；〇E（AP 重启授权）仅在明确要维护 AP 独立界面时才触达



- **功能台账**：F134 说明更新（未新增功能，`check_funcs.py` 无需变动）



---



## 2026-12-08 05:5x · 助手内嵌地图页（不跑第二个 APP）+ 每天 04:00 自动清黄层（v51）



- **类型**：功能新增（F136/F137/F138）+ 修复（F136 坐标换算 bug）+ 文档（REQUIREMENTS 新增〇G）



- **改了什么**：

  1. **新增 `fly_sweep\embed_map.py`**（约 13KB）：把 APbetterMap 的纯模块封成助手进程内可直接用的地图数据源 + 渲染器。

     只 import `bsm.mapdata / explore / poi / render / sparkle`，**不 import `bsm.ui / app / capture`**，不建第二个 Tk 根窗口、不抢热键、不连手机。

     `MapSource(region)` 提供 `load / load_sparkles / cells / fraction / fraction_text / sparkle_points / sparkle_state_summary / project / cluster / render / draw_clusters`，

     `render()` 走 AP 的 `render.viewport_image` 画底图 + 黄层，再叠 `assets\flash_icon_hd.png` 图标与数量角标（不用 AP 那个白色四角星）。

  2. **`助手界面.pyw` 新增「地图」页签**（约 +286 行，795 → 986 行）：地图底图 + 黄层 + 覆盖百分比 + 闪光图标聚簇（18~24px 一簇、角标显数量）+ －/＋/适应/刷新 + 拖动、滚轮、双击适应；

     点击簇弹窗列出该簇闪光，每项单个按钮「已捕捉，清掉」，只清这一个，**不做一键全清**（守〇F）。切页签才惰性载入 `MapSource`，本页出错只在本页显示，不影响其它页。

  3. **region 双向跟随（F138）**：地图页和运行页共用 `self.region`，`trace_add("write")` → `_map_sync_region()`；任一处切 xysg/fls，数据、预览、地图一起切。

  4. **`PY_CANDIDATES` 与 `启动界面.ps1` 改优先 AP venv Python**（`J:\GAL\APbetterMap-src\.venv\Scripts\python.exe`，3.11.8，cv2 5.1.0 / numpy 2.4.6 / PIL 13.0.0 / tkinter 8.6 已验证）：地图页要 import `bsm`，系统 python 缺依赖；运行页扫图主链仍优先 ALAS Python。

  5. **修复坐标换算 bug**：`sparkle.points()` 返回的是 **AP 画布坐标 `px=世界y, py=8192-世界x`**，原实现直接把它当世界坐标写状态，导致清不掉。新增 `MapSource.canvas_to_world(px, py) -> (8192-py, px)` 与 `clear_point(px, py)`，助手侧统一先换算再调 `sparkle.mark_captured`。

  6. **修复「已捕捉隐藏」统计恒为 0**：`sparkle_state_summary()` 兼容 AP 的 `{"s":"captured"}` 与老助手写法（`cleared` / `True` / `1`）。

  7. **新增 `fly_sweep\apm_day_clear.py`**（F137，第 5 步「每天 4 点后智能清除」）：进程内按 AP 官方接口清当日进度，

     清两类 —— (a) 黄层/扫描覆盖：`UserStore.ensure_explore_day(今天)`；(b) 刷奇波记录：`sweep.catches` 清空、`sweep.day` 换新日。

     写前把 `data\user.json` 备份成 `user.json.bak_YYYYmmdd_HHMMSS`；**APbetterMap.exe 在跑就一律不动**（内存副本会写回，清了等于没清），隔 10 分钟再试。

     带 `status / clear / --dry / --force / --file`（`--file` 专供副本测试，防止误清真档）。

  8. **`fly_sweep\sparkle_watch.py`**：`_roll_state()` 末尾接 `_roll_apm_progress()`，跨 04:00 用 AP venv Python 起子进程跑 `apm_day_clear.py clear`（超时 180s，同一扫图日成功一次后不再试），与闪光标记翻篇同一个 60s tick。

  9. **`REQUIREMENTS.md`**：新增〇G「每天 04:00 清当日进度的现行口径与 X06 作废理由（每次对话必读）」。



- **为什么改（老板原话依据）**：

  - 老板 2026-12-08 04:28「大改动版本」五项需求：不开两个 APP、把 APbetterMap 能力裁进助手界面，只留地图显示 / 扫描黄层 / 扫描百分比 / 自动标记闪光；UI 切大地图时 region 跟随；每天 4 点后智能清除。

  - 本轮老板：「A，然后继续，读读日志，继续我要求你的工作」—— 先清掉上轮残留的授权弹窗进程（等同取消重启 AP），再继续第 3/4/5 步。

  - **口径反转**：X06（停 AP → 删 `data/explored/*.png` → 起 AP → 清 strokes/catches）**不复活**。`data\explored` 目录在本机根本不存在，黄层存在 `data\user.json` 的 `explored`（zlib+base64），停 AP 既无必要又会打断挂机。



- **影响文件**：`fly_sweep\embed_map.py`（新建）、`fly_sweep\apm_day_clear.py`（新建）、`助手界面.pyw`、`启动界面.ps1`、`fly_sweep\sparkle_watch.py`、`REQUIREMENTS.md`、`FEATURES.md`、本文件



- **证据**：

  - `py_compile` 全过（`助手界面.pyw` / `embed_map.py` / `apm_day_clear.py` / `sparkle_watch.py`，exit=0）；`check_funcs.py`：产品日志生效功能全部命中，无 MISS。

  - **离线渲染**（AP venv）：`POIIndex.load(xysg)` 0.212s / 9858 点、`MapData` 0.346s、黄层 9.5%、`sparkle.points` 59 点 0.002s；全景 zoom0.12 单帧 108ms、近景 zoom1.0 59ms；10 帧连出 900×560 zoom0.25 单帧 7ms，RSS 148MB。目视确认底图（地形/水系/道路）与半透明黄层正常、闪光图标带角标不遮挡。

  - **UI 无人工干预冒烟**（`ui_map_test.py`）：页签 `['运行','地图','模组开关','功能台账','脚本分区']`，`failed: ''`；地图页显示「新芽山谷（第一张图） 缩放 7% 闪光可见 59 点（画成 8 簇） 已捕捉隐藏 0 地图数据状态日 2026-12-08」；xysg 覆盖 9.5% → 切 fls 0 点/0.0% → 切回 xysg 9.5%；近景 zoom1.0 34 簇；适应恢复全景；`UI SMOKE OK`。

  - **单点清除**（`ui_clear_test2.py`，走地图页真实调用链）：画布 (4604,2782) → 世界 (5410.0,4604.0)，`clear_point` 后可见 59→58、隐藏 0→1、状态 `{"270,230":{"s":"captured"}}`；恢复后 59、隐藏 0、状态 `{}`，无脏数据。

  - **04:00 清除**：真实档 `status` → `explore_day=2026-12-08 / sweep.day=2026-12-08 / catches=0 / AP 在跑=False`；真档 `clear` 正确跳过（exit=3「已经是新的一天且没有残留」）。副本测试：把副本改成 `explore_day=2026-12-07`、`catches=2` 后 `clear` → 黄层 `['xysg']` 全清、`explore_day` 变 2026-12-08、catches 0，并生成 `user_test.json.bak_20261208_053759`；`--dry` 只报告不写。`sparkle_watch` 接入点用 AST 提取函数单独跑：首次 0.34s（rc=3 跳过）、600s 节流生效、同日置位后 0.00s 直接返回、缺文件安全返回。

  - **未验证**：① AP 界面「已捕捉，清掉」按钮的真实点击 —— 需重启 APbetterMap 加载新 `ui.py`，重启属〇E 弹窗事项，上轮弹窗被关掉、本轮按老板选择「A」未重启，按钮仍未生效；② 助手地图页在真机挂机时的观感与实机闪光召回复测。



- **回滚**：删 `fly_sweep\embed_map.py`、`fly_sweep\apm_day_clear.py`；用

  `助手界面.pyw.bak_20261208_052918`、`启动界面.ps1.bak_20261208_052918`、`sparkle_watch.py.bak_20261208_053823`、`REQUIREMENTS.md` 对应备份覆盖回去即恢复 v50。

  清黄层若需回退某次误清：用同目录 `data\user.json.bak_时间戳` 覆盖 `user.json`（须先保证 APbetterMap 未运行）。



- **关联规则**：REQUIREMENTS 〇G（04:00 清当日进度现行口径）、〇F（闪光只看两种清法）、〇E（授权弹窗）、第 3 条扫图记录



- **功能台账**：F136（新增）、F137（新增）、F138（新增）；X06 维持作废



## 2026-12-08 05:1x · 闪光「已捕捉」手动清单个 + 04:00 强制清空全部 + 弹窗授权铁律（v50）



- **类型**：功能新增（F134/F135）+ 文档（REQUIREMENTS 新增〇E/〇F）



- **改了什么**：

  1. **新增 `fly_sweep\sparkle_state.py`**：闪光状态层。`marks\sparkle_state.json` 结构 `day / cell / state{ "i,j": {"s":"captured"} }`；

     key 由世界坐标按 `cell=20` 米取整；`game_day()` 按 `DAY_CUT_HOUR=4` 算扫图日；提供 `mark / clear / toggle / is_captured / roll / reset_all / filter_points`，带 CLI（`list / mark / clear / toggle / reset / day`）。

  2. **AP 侧 `bsm\sparkle.py`**：新增 `DEFAULT_STATE / DAY_CUT_HOUR=4 / STATE_CELL=20`、`_game_day / _state_key / captured_keys`、

     `point_to_world / is_captured / mark_captured`；`points()` 过滤掉已被手动清掉的闪光（整条不返回）。

  3. **AP 侧 `bsm\ui.py`**：详情面板新增闪光专用按钮 `sparkle_button`（文字「已捕捉，清掉」）+ `clear_selected_sparkle()`，

     仅在选中闪光点时显示（闪光属 `LOCAL_CATEGORIES`，走不到「隐藏此点位」那条路）。

  4. **`fly_sweep\sparkle_watch.py`**：新增 `_roll_state()`（`_ROLL_SEC=60.0` 节流），在 `_tick_inner()` 里每帧带一次，

     跨过 04:00 自动把全部标记清空并打一行 `[sparkle_state] 已过 04:00…`；任何异常吞掉，不影响挂机主流程。

  5. **`REQUIREMENTS.md`**：新增〇E「需要老板授权/确认的操作必须弹窗点确定（每次对话必读）」、〇F「闪光标记怎么看、怎么清（每次对话必读）」。



- **为什么改（老板原话依据）**：

  - 「4点强制清空全部就行，点强制清空不需要，我只需要能手动清空已经捕捉的单个闪光就行。」

  - 「玩家把闪光抓了，就自己取消标记。」

  - 「需要我点击确定，授权的操作一定要给我弹窗，这个也写进去。每次对话都读一遍。免得你忘记了。」

  - **口径反转**：上一轮方案里的「点单个图标强制清空 / 右键切状态」作废；「4 点强制清空」保留，且只保留「清空全部」这一种。



- **影响文件**：`fly_sweep\sparkle_state.py`（新建）、`fly_sweep\sparkle_watch.py`、

  `J:\GAL\APbetterMap-src\bsm\sparkle.py`、`J:\GAL\APbetterMap-src\bsm\ui.py`、`REQUIREMENTS.md`、`FEATURES.md`、本文件



- **证据**：

  - `py_compile` 全过：`sparkle_state.py` / `sparkle_watch.py` / `bsm\sparkle.py` / `bsm\ui.py` → COMPILE OK。

  - 助手侧 CLI：`python sparkle_state.py list` → 59 点，`要画 59 个，已捕捉隐藏 0 个`；`mark 5410 4604` → `要画 58 个，已捕捉隐藏 1 个`；`clear` → 恢复 59。

  - 跨日：把 `day` 改成 `2026-12-07` 后跑 `list`，文件自动重建为 `day=2026-12-08`、`state={}`，M 归零。

  - BOM 容错：PowerShell `Set-Content -Encoding UTF8` 写入带 BOM 的状态文件，`list` 仍能识别 1 个已捕捉（改 `utf-8-sig` 前会整份失效）。

  - **端到端（AP 侧）**：基线 59 点 → 取点 `(5410, 4604)` 反推世界坐标完全一致（`point_to_world` 无精度损失）→ `mark_captured` 后 58 点且被清的正是该点 → `mark_captured(False)` 后回到 59；状态文件 `{"day":"2026-12-08","cell":20,"state":{}}`。

  - **未验证**：AP 界面按钮的实际点击效果 —— 需重启 APbetterMap 才会加载新 `ui.py`，重启属〇E 弹窗事项，等老板点头。



- **回滚**：删 `fly_sweep\sparkle_state.py` 与 `marks\sparkle_state.json`；

  `sparkle_watch.py.bak_20261208_050451`、`bsm\sparkle.py.bak_20261208_050355`、`bsm\ui.py.bak_20261208_050533`、`REQUIREMENTS.md.bak_20261208_050117` 覆盖回去即恢复 v49。



- **关联规则**：REQUIREMENTS 〇E（弹窗授权）、〇F（闪光标记口径 F1~F6）



- **功能台账**：F134（新增）、F135（新增）；无作废项



## 2026-12-08 04:3x · 闪光判据恢复「看到就记」+ 小地图消失改认界面快退（v49）



- **类型**：修复（多目标漏记硬 bug）+ 口径反转（紫色占比从硬否决降为佐证、暂盲从盲等改为认界面快退）+ 阈值调整

- **改了什么**：

  1. **`sparkle_judge.py` 修 `Judge.judge()` 候选循环的 `break`**：原代码在第一个通过判据的候选后就 `break`，同屏出现多个闪光时只记 1 个主点 + 1 个候选，其余全部丢弃。改为逐个候选独立精判，24px 内已命中则跳过（防同一图标被多个候选框住重复入账），否则全收。

  2. **新增模板直通通道**：`accept(score, purple)` 增加 `score >= TPL_PASS(0.88)` 直接收、不看紫色。依据是旧雷达 `flash_radar.py` 的原始标定——真图标模板分 0.910~0.979、空场景 0.771~0.833，分界在 0.87，0.88 落在分界之上。

  3. **弱紫色档模板分下限 0.92 → 0.90**（新增 `S_WEAKTPL`，旧的 `S_MIN=0.92` 常量保留以兼容引用方）：0.92 会误杀下限 0.910 的真图标。

  4. **`fly_sweep.py`：`vision_wait()` 增加 `fix_ui` 参数**，实现「认界面 → 对症退一层 → 2.2s 短复查」快路径：`bigmap` 按 M 关图、`menu`/`panel` 按 ESC 退一层、`world` 只等渲染、`unknown` 不按键（禁止盲连按 ESC，见 X07）。

  5. **`pos_soft()` 的 BLIND 分支改走 `vision_wait(fix_ui=True)`**；**`VISION_WAIT_S` 9.0 → 6.0**，降为「认不出界面」时的兜底上限。

  6. **旧口径作废（双向写）**：

     - 作废「紫色占比 < 2% 一律拒收」。紫色只是渲染结果，遮挡、远景淡化、缩放抗锯齿都会把它压到 2% 以下，把它当硬否决等于把真图标判死。现行口径：**界面出现闪光 UI 就记录**，紫色降为佐证。

     - 作废 F94 原文的「`pos_soft()` 只等待、绝不动界面」。该设计当初是为了防「老板自己开着大地图被擅自关掉」，代价是小地图被界面盖住时永远回不来、只能空耗满 9s。老板已否定：需要小地图时就该把它退出来，自动化运行期不存在并发开图场景。

- **为什么改（老板原话依据）**：

  - 「闪光判定不对劲，狼嚎山谷的成功了，我找到了，其他没找到」→ 定位到 `break` 导致同屏多目标只记一个。

  - 「第一版是界面出现闪光UI就记录，这个成功了许多次」→ 恢复模板直通通道。

  - 「小地图消失不就是进入esc界面或者大地图吗？需要小地图的时候先判断是在大地图还是esc界面，退出来就好了，应该只需要1秒」→ 改认界面快退。

- **影响文件**：`fly_sweep/sparkle_judge.py`、`fly_sweep/fly_sweep.py`、`fly_sweep/FEATURES.md`。

- **证据**：

  - 语法：`py_compile` 两文件均通过（`PY 语法 OK`）。

  - `python check_funcs.py` → `结果：OK 105 / MISS 0`（改前 102/1：改 `VISION_WAIT_S` 数值把 F93 钉死数值的锚点撞丢，已改为不钉数值的锚点，做法与 F56 一致）。

  - **离线 A/B 回归（复刻改前 accept + break 对打改后路径）**：

    - 35 张命中整帧（排除 `_zoom` 放大裁剪）：帧命中率 **97.1%（34/35）→ 97.1%（34/35）**，命中总数 34 → 34，多目标补录 0 帧。仍漏的 `hit_20261203_221700.png` 模板分仅 0.7520、紫色 0，属真困难样本。

    - 320 张大地图负样本：误报 **0.3%（1/320）→ 0.3%（1/320）**，无新增误报。

    - 241 张轨迹消失帧负样本：误报 **0% → 0%**。

  - **诚实边界**：这批正样本是「判定成功后才存下的帧」，存在幸存者偏差，97.1% 不能代表真机召回率。本轮不宣称召回提升，真实效果必须实机复测。

- **回滚**：`_backup_20261208_042845\`（`sparkle_judge.py`、`fly_sweep.py`、`aa_ui.py`、`pos_soft` 相关全量）与 `.bak_20261208_043209`（`sparkle_judge.py`、`sparkle_watch.py`）；把 `_backup_20261208_042845` 内文件覆盖回原位即回到 v48。

- **关联规则（REQUIREMENTS 条号）**：第 18 条（1600×900 口径，本轮未触碰坐标换算）、第 22 条（禁止盲按 ESC，本轮沿用 `aa_ui.probe()` 先认后按）。

- **功能台账**：F132（新增，闪光判据模板直通 + 多目标全收）、F133（新增，小地图消失认界面快退）、F93 锚点改为不钉 WAIT 数值、F94 描述改为现行行为。



## 2026-12-08 03:5x · APbetterMap 切为源码版生产坐标源（v48）



- **类型**：口径反转（生产坐标源从安装版 exe 改为源码副本）+ 功能新增（F131：guard 自愈支持源码版）

- **改了什么**：

  1. 终止安装版 `APbetterMap.exe`（原持 8765），改由 `J:/GAL/APbetterMap-src/.venv/Scripts/python.exe J:/GAL/APbetterMap-src/app.py` 提供 8765 服务。

  2. `APbetterMap-src/data/user.json` 的 `lan.enabled` 由 `false` 改 `true`（安装版本来为 true，源码副本默认关），否则源码版不监听端口。

  3. `APbetterMap-src/data/lan.json` 的 token 由源码版首次启动随机生成的 `sv4b0yOwLjnG` 固定回 `_nir4xIIdlxF`，与 `apm_guard.DEFAULT_TOKEN` 对齐，fly_sweep 侧零配置改动。

  4. `fly_sweep/apm_guard.py`：新增 `SRC_DIR / SRC_PY / SRC_APP / USE_SOURCE`；`procs()` 改用 `Get-CimInstance Win32_Process`，同时识别 `APbetterMap.exe` 与命令行含 `APbetterMap-src*app.py` 的 python；`start()` 按 `USE_SOURCE` 决定拉起源码版还是 exe。

  5. **旧口径作废**：「重启 AP 就等于拉起安装版 exe」不再成立。原 `procs()` 只匹配进程名 `APbetterMap`，对源码版进程完全失明；若保留原样，一旦 8765 失联，guard 会静默把安装版拉回来、把本次切换悄悄回滚——本轮最关键的隐性坑。

- **为什么改（老板原话依据）**：「切，使用源码就是我说的复制代码吗？这样失联能有效改善吗」。同时澄清：源码版运行 ≠ 复制代码学习，前者是运行时替换服务进程，后者是个人学习取用。

- **影响文件**：`fly_sweep/apm_guard.py`、`APbetterMap-src/data/user.json`、`APbetterMap-src/data/lan.json`。

- **证据**：

  - 监听：8765 → PID `29128`，进程名 `python`，窗口标题「蓝原更好的地图 · APbetterMap」；安装版 exe 进程已不存在。

  - 接口：`GET /api/state?k=_nir4xIIdlxF` → HTTP 200；`region=xysg` 时 `m_per_px=0.25634765625`，`region=fls` 时 `m_per_px=0.30517578125`，`map_ready=true`。

  - 自愈：`python apm_guard.py --status` 正常返回；`USE_SOURCE=True`、`LAN=J:\GAL\APbetterMap-src\data\lan.json`、`procs=[78312, 29128]`（启动壳 + 实际监听）、`alive=True`。

  - 闪光图层联动：`sparkle.points("xysg")`=59 点；`widgets.GROUPS` 中「闪光」位于「传送」之后；窗口截图金色像素 1606、约 54 簇（地图区 738 + 侧栏图标 868）。

  - 校准口径：启动日志 `小地图校准: 1600x900 cache -> 中心(120,103) 半径77`，与 `README.md` 口径表逐项一致。

- **已知回退（未修）**：源码版 venv 缺 WinRT 中文 OCR，日志 `文字识别不可用：无法启动中文 OCR，已停用自动抓捕识别和自动标记完成`。仅影响自动抓捕识别/自动标记完成，`/api/state` 坐标输出不受影响；需补 winrt OCR 依赖才能恢复。

- **回滚**：`fly_sweep/apm_guard.py.bak_20261208_034813`、`APbetterMap-src/data/user.json.bak_20261208_033934`、`APbetterMap-src/data/lan.json.bak_20261208_034231`；把 `apm_guard.USE_SOURCE` 置 `False` 即回安装版 exe。

- **关联规则（REQUIREMENTS 条号）**：第 18 条（验证分辨率 1600x900 唯一口径）。

- **功能台账**：F131（新增）。



## 2026-12-08 02:5x · APbetterMap 闪光图层（B 方案）上线 + 坐标标定复核 + 1600x900 口径固化



- **类型**：功能新增（F129/F130）+ 文档（口径固化）

- **改了什么**：

  1. 坐标标定复核：确认 `日志 x = POI map.lat`、`日志 y = POI map.lng`，AP 画布 `px = y`、`py = 8192 - x`，**零缩放零旋转**，不需要最小二乘拟合（与 F107 结论同源）。

  2. 在 AP 源码副本 `J:/GAL/APbetterMap-src` 新增 `bsm/sparkle.py`，读 `marks/sparkle_log.jsonl`，按 (mtime,size) 增量重载，输出闪光 `Point`。

  3. `poi.py` 注册 `("sparkle", "#FFD75E", True, "闪光")` 并加入 `LANDMARKS`；`widgets.py` 增设独立「闪光」分组（放在「传送」之后）；`theme.py` 明暗两套补分组色；新增图标 `maps/poi/icons/sparkle.png`。

  4. `ui.py` 经 `extra_points()` 注入 + `LOCAL_CATEGORIES` 例外，闪光点不参与"标完成/隐藏/删除"。

  5. `README.md` 顶部新增「本机运行环境口径」表：客户区 1600x900 唯一有效、1280x720 仅历史设备、小地图圆 (120,103)/r=77、SIZE=8192、m_per_px 两区域值。

- **为什么改（老板原话依据）**：「先做坐标标定，再做 B 方案闪光图层，最后才动定位算法移植」「我们是 1600X900 的，为什么你每次都记住不，把窗口尺寸写入说明等相关文档」。

- **影响文件**：`J:/GAL/APbetterMap-src/bsm/{sparkle.py(新增),poi.py,ui.py,widgets.py,theme.py}`、`maps/poi/icons/sparkle.png(新增)`、`fly_sweep/README.md`、`fly_sweep/FEATURES.md`。

- **证据**：

  - 标定：`幽湾白陵·简易节点 (7127.35,3866.12)` -> POI `lat=7127.3521,lng=3866.1169`；`迹影崖谷·星脉节点 (6048.43,3783.45)`、`巨刺凶鸟 (4925.34,4861.37)` 同样逐位一致。

  - 数据：`marks/sparkle_log.jsonl` 59 条，region 为空 57 条按 xysg 归档；映射后 px 3812~5294、py 2272~3466，越界 0。

  - 后端：`POIIndex.load("xysg")` 9858 点；`zoom=1.0` 可见 82 点（闪光 54）、`zoom=0.5` 可见 146（闪光 59）、关掉「闪光」开关后 0 点。

  - 前端：源码版进程实拍截图，侧栏出现「闪光」分组，计数 `0/59`，带独立开关；地图上黄色星点成簇显示。

- **回滚**：`bsm/poi.py.bak_20261208_022546`、`bsm/ui.py.bak_20261208_022546`、`bsm/widgets.py.bak_20261208_023558`、`bsm/theme.py.bak_20261208_023558`；删除 `bsm/sparkle.py` 与 `maps/poi/icons/sparkle.png` 即完全还原。

- **关联规则（REQUIREMENTS 条号）**：第 18 条（验证分辨率 1600x900 唯一口径）。

- **功能台账**：F129（新增）、F130（新增）。



## 2026-12-08 01:38 · v47 召唤坐骑口径改正：空格×3（不是×2）+ 传送落地先坐上飞行坐骑（F127 修正 / F128）



- **类型**：口径反转（召唤键 2 下 → 3 下）+ 功能新增（传送后坐骑检定）+ 控制流改写

- **老板原话依据**：①"应该是三下，我说错了，体感错了"（推翻 v46 里"空格2下飞行"）；②"嗯，改，追加说明，把这个检测判定插入传送后的检定，传送后，没做飞行坐骑就坐上飞行"。

- **改了什么**：

  1. **召唤坐骑口径改正**：`pose_state` 新增 `SPACE_TAP_N = 3` / `SPACE_HOLD = 0.06` / `SPACE_GAP = 0.15` / `SPACE_SETTLE = 1.4`；新增 `summon_mount()`（走路态连按 3 下空格，只管按键不算成败）；v46 的"空格×2"**作废**。

  2. **`ensure_fly()` 改写为多轮重试**：`max_try=3`。一轮 = 检定姿态 → 已在坐骑上先 `can_fly()`（能飞直接过）→ 不能飞按 T 取消（`_unsaddle()` 复检是否回走路）→ 走路态 `summon_mount()` 空格×3 → 复检姿态 + `can_fly()`；新坐骑仍不能飞就当场按 T 取消，进入下一轮。`key_ok=False` 表示空格×3 也没召唤出坐骑。三轮都不成 → 右下角 toast「没坐上飞行坐骑」，日志写明。

  3. **新增 F128 传送后检定**：`tp_teleport.safe_after_tp(ensure_mount=True, mount_try=3)` 在拿到落点后、抬头爬升前先跑 `pose_state.ensure_fly()`；检定异常/失败**不阻断保高**，只写日志。两个调用点（`teleport_by_name` 名册直传后、`do_teleport` 模板扫描后）自动生效，调用参数不用改。

  4. CLI 新增 `python pose_state.py summon`（只测"空格×3 召不召唤"），`python pose_state.py ensurefly [轮数]` 支持指定轮数。

- **真机实测证据**（2026-12-08 01:0x~01:2x，1600×900，脚本 `space_three.py` / `space_three_edge.py`）：



| 操作（走路态） | 结果 |

|---|---|

| 空格×3，间隔 0.20s | 出坐骑；长按空格后 ground +0.0143 / blue +0.1334 → **能飞** |

| 空格×3，间隔 0.28s | 出坐骑；blue +0.0005 → **不能飞** |

| 空格×3，间隔 0.35s | 出坐骑；blue +0.1939 → **能飞** |

| 空格×3，间隔 0.40s | 出坐骑；blue -0.0029 → **不能飞** |

| 空格×3，间隔 0.45s | 出坐骑；blue +0.1782 → **能飞** |

| 空格×3，间隔 0.08 / 0.10 / 0.15s | 全部出坐骑 |

| 空格×3，间隔 0.55 / 0.70 / 1.00s | 仍走路（失效边界在 0.45~0.55s 之间） |

| 空格×2（0.06 / 0.10 / 0.15 / 0.20 / 0.28 / 0.30 / 0.40 各档，含极快 0.02~0.06 间隔） | **全部不出坐骑**，只跳一下 |

| 骑乘陆地坐骑长按空格 1.2s | ground 0.382→0.383 / blue 0.063→0.064，dg +0.0006 → `can_fly=False` |



- **重要副结论**：三下空格召唤到的坐骑**随机是飞行或陆地**（上表 blue 有几档为 0），所以"坐上坐骑"≠"能飞"，每次召唤后必须 `can_fly()` 复检，这也是 `ensure_fly` 要多轮的原因。

- **离线验证**：`temp/selftest_ensurefly_v47.py` 用桩替换 `_pose_settle / can_fly / summon_mount / _unsaddle`，5 个分支全 PASS —— 已能飞（0 次召唤）、陆地坐骑→换飞、首轮召唤失败次轮成功、三轮都不出坐骑（key_ok=False）、三轮都陆地坐骑（ok=False key_ok=True）。`python -m py_compile pose_state.py tp_teleport.py` 通过；`python check_funcs.py` → 生效 100 / MISS 0，根目录覆盖正常。**真机端到端（传送落地→自动坐上飞行坐骑→保高）尚未试飞，试飞结果另起一条记录。**

- **影响文件**：`pose_state.py`（常量 + `summon_mount()` + `_unsaddle()` + `ensure_fly()` 重写 + CLI）、`tp_teleport.py`（`safe_after_tp()` 增参并插入检定 + 头部说明）、`FEATURES.md`（F127 修正、新增 F128、X08 补记）、`CHANGELOG.md`（本条）。

- **回滚**：`temp/bak_pose_state_20261208_013543.py`、`temp/bak_tp_teleport_20261208_013543.py`、`temp/bak_FEATURES_20261208_013543.md`、`temp/bak_CHANGELOG_20261208_013543.md`。只想关掉传送后检定：`safe_after_tp(..., ensure_mount=False)`。

- **关联规则（REQUIREMENTS）**：改 `.py` 前必备份并写 CHANGELOG / FEATURES，改完跑 `check_funcs.py` 全绿；结论必须有实测证据，未验证必须写"待试飞"。

- **功能台账**：F127（修正）、F128（新增）、X08（补记"2 下"也是错口径）。



## 2026-12-08 01:15 · v46 口径反转：飞行不是「T 两下」，改「能不能飞」行为探测（F127）



- **老板纠正**：「按 tt 两下是飞行」是错口径。原话"我说错了，应该是空格2下飞行，陆地坐骑问题，干脆检测到不能飞的坐骑，按T取消，然后从走路姿态空格两下"。原因是游戏里按 T 上的是**上一个骑乘的坐骑**，上次骑陆地坐骑就不会飞。

- **真机实测**（1600×900，hwnd=4787748，当时本机"上一坐骑"正是不能飞的陆地坐骑）：



| 操作 | 结果 |

|---|---|

| 走路态 空格×2（间隔 0.15s） | 槽 4→3，仍 walk，无坐骑 |

| 走路态 空格×2（间隔 0.05s 极快） | 槽=3，仍 walk，无坐骑 |

| 走路态 长按空格 1.2s | 槽=3，仍 walk |

| 走路态 长按 T 1.5s | 未出现坐骑轮盘，仍 walk（长按等同单击） |

| 单击 T | 立刻上坐骑（槽=0 → ride） |

| 骑乘态 长按空格 1.2s | `sky_state` ground 0.382→0.383、blue 0.063→0.064，**没升空** → 该坐骑不能飞 |

| 再按一次 T | 回走路（槽=3 → walk） |



- **结论**：走路态按空格**不会**召唤坐骑（三档节奏全试，姿态与 HUD 都不变，角色只小幅位移），`空格2下飞行`在"走路→召唤飞行坐骑"这个用法上**未验证成功**；T 的上/下坐骑有效。

- **本轮实作（不掺猜测）**：

  1. `pose_state.can_fly()`：骑乘态长按空格 1.2s，比对 `sky_state` 的 ground/blue —— ground 降 ≥0.010 或 blue 升 ≥0.020 判"能飞"，否则判"这台坐骑不能飞"。实测陆地坐骑 dg=+0.0006 / db=-0.0003 → `False`，符合预期。

  2. `pose_state.ensure_fly()`：老板要的兜底链 —— 非走路 → `can_fly()`；能飞直接返回；不能飞 → 按 T 取消 → 复检是否回到走路 → 空格×2 → 复检是否出了坐骑 → 再 `can_fly()`。**每步原样返回实测结果，不假装成功**，`key_ok=False` 就是"空格没召唤出坐骑"。

  3. CLI 增 `python pose_state.py flyprobe` / `python pose_state.py ensurefly`。

  4. 「T 连按 2 次 = 飞行」契约（`T_TAP_FOR_FLY = 2`）与 `RIDING_DEFAULT = FLY` **作废**，见 `FEATURES.md` X08。

- **端到端实测**：`ensurefly` → 初始 walk → 空格两下 → 仍 walk → `ok=False key_ok=False`；另一轮在陆地坐骑上 `flyprobe` → `can_fly=False`（dg 0.0006）。

- **回滚**：只在 `pose_state.py` 新增函数与 CLI 分支，未动 `detect()` / `PoseTracker`，删掉新增段即回滚；`py_compile` 通过。



## 2026-12-08 01:02 · v45 补丁：姿态切换留痕 pose_events.jsonl（F126 同条）



- **改动**：`pose_state.py` 新增 `log_event()`，`PoseTracker.update()` 每次姿态切换（走路 / 骑乘陆地坐骑 / 骑乘飞行坐骑）追加一行到 `fly_sweep/marks/pose_events.jsonl`，字段 `t / from / to / from_cn / to_cn / slots / src`。写盘失败静默吞掉，绝不影响闪光主链。

- **理由**：这次"传送到历史闪光附近落地没扫到"暴露了一个缺口——姿态是什么、什么时候掉的，事后无法回查。落地和掉坐骑正是扫图失效的直接前兆，必须留痕。

- **证据**：`py_compile pose_state.py sparkle_watch.py` = COMPILE_OK；离线自测视觉 12/12 OK / MISS 0，契约测试（TT→飞行、喂走路帧→走路）全过，事件文件实际写出 `unknown→fly`、`fly→walk` 两行；真机 `pose_state.py probe` 输出 `pose=fly/cn=骑乘飞行坐骑/slots=0/src=vision`；`sparkle_watch.pose_now` 真机首帧 unknown、次帧 fly，5s 缓存可读，`_tick_inner` 返回 None 未受影响；`check_funcs.py` OK 98 / MISS 0；`feat_audit.py` 根目录未登记 0、疑似漏记 0。

- **回滚**：删 `pose_state.py::log_event` 与 `update()` 内 `log_event(...)` 调用即可；原始版本备份 `temp\bak_sparkle_watch_20261208_005019.py`（sparkle_watch 侧未再改动）。



## 2026-12-08 00:56 · v45 人物姿态判定（走路 / 骑乘陆地坐骑 / 骑乘飞行坐骑）



- **类型**：功能新增 / 文档

- **改了什么**：

  1. 新增 `pose_state.py`：**右下角圆形技能槽计数**当硬判据 —— 走路/站立 3~4 槽、骑乘 0 槽；

     `PoseTracker` 做 2 帧去抖，并维护「T 连按 2 次 = 飞行」的按键契约（`T_TAP_FOR_FLY = 2`、`T_TWICE_SEC = 1.2`）。

     三态输出 `walk / ride_land / fly`，中文名 `走路姿态 / 骑乘陆地坐骑 / 骑乘飞行坐骑`。

     CLI：`python pose_state.py probe`（连抓 3 帧判一次）、`python pose_state.py watch 20`。

  2. `sparkle_watch.py` 接入：新增 `pose_now(img=None, max_age=0)`；`_tick_inner()` 每帧刷新姿态；

     闪光命中记录（`sparkle_log.jsonl`）与轨迹记录（`sparkle_tracks.jsonl`）**各加 `pose` 字段**。

     旧记录没有该字段，读取端按 None 处理，不做数据迁移。

  3. 契约与视觉的优先级：**视觉硬判据优先** —— 一旦圆槽回到 3~4（人已下坐骑/落地走路），T 契约立即作废，

     不会出现"契约说在飞、其实站在地上"。

- **为什么改**：老板 2026-12-08 00:41「加入人物骑乘陆地坐骑，飞行坐骑，走路姿态的判定，优先级高，按 tt 两下是飞行」。

  扫图前提是人在空中，落地/掉坐骑时必须能一眼看出来，否则会把贴地帧当飞行帧记账。

- **证据（全部当场真机抓帧，1600x900）**：

  · 视觉判据 **12/12 全对**：`pose_t0_walk`(槽3) / `pose_t2`(槽4) / `exp_a_walk`(槽4) / `exp_c_after`(槽3) → 走路；

    `pose_t1`(0) / `pose_t3`(0) / `exp_b_fast2`(0) / `land_a_mount`(0) / `land_b_ctrl`(0) / `land_c_key`(0) /

    `fly_a_base`(0) / `fly_d_off`(0) → 骑乘。

  · 旧 `lab/bsm_mount.detect_mount_state` 同批样本错 1 张（`exp_b_fast2` 判 False，画面实为骑乘），**故不复用**。

  · 契约自测：骑乘 + T×2 → `骑乘飞行坐骑`（src=contract）；随后喂走路帧 → `走路姿态`（契约作废）。

  · 真机 `python pose_state.py probe` → `{'pose': 'fly', 'mounted': True, 'slots': 0, 'src': 'vision'}`。

- **冲突（等老板裁决，没有自己挑一个执行）**：

  实测 T 是**二态上下坐骑**：地面走路 →T→ 骑乘带翼离地（槽 3→0）→T→ 回走路（槽 0→4），并非"按两下才飞行"；

  `Space` 单按与长按 1.5s、`Ctrl` / `C` 长按 1.6s 都没让画面变化（blue/ground/lowgrad 三项几乎不动），

  空中骑乘时按 T 也下不来坐骑。当前实现两种口径并存、以视觉为准；老板若确认"TT=飞行"就是正确操作契约，

  我按契约改 `T_TAP_FOR_FLY` 的生效方式（现在是"契约只做骑乘细分，不能把走路判成飞行"）。

- **未完成（缺口已定位，不装懂）**：飞行 vs 陆地坐骑的**纯视觉**细分还缺定标样本 ——

  本机坐骑上坐即离地，从未出现贴地骑乘画面；`frame_metrics()` 的 blue/ground/lowgrad 与姿态**无相关性**

  （walk 的 `pose_t2` blue=0.690 反而高于 ride 的 `pose_t1` 0.684），不可用作判据。

  当前无契约、无历史时骑乘按 `RIDING_DEFAULT = FLY` 记（依据：本机坐骑即飞行坐骑）。

  补齐办法：老板切一次陆地坐骑，抓一帧做定标，再把 `RIDING_DEFAULT` 换成视觉判据。

- **影响文件**：`pose_state.py`（新）、`sparkle_watch.py`

- **回滚**：删 `pose_state.py`；`temp\bak_sparkle_watch_20261208_005019.py` 覆盖回 `sparkle_watch.py`

- **关联规则**：`REQUIREMENTS.md` 文档维护铁律（改前备份 / 一条改动一条记录 / 结论必须实测）

- **功能台账**：F126（新增）



---



## 2026-12-08 00:50 · 排查记录：「传送到历史闪光附近落地，没扫到闪光」的归因



- **类型**：排查（不改代码）

- **问题**：老板 2026-12-08 00:41「我看你传送来后在地上，没用扫到闪光，是什么问题？」

- **逐项排除后的结论（判据没问题，是"那里当时确实没有可见闪光"）**：

  1. **判据没坏**：用 UTF-8 安全读图（`cv2.imdecode(np.fromfile(...))`）回放 `marks/sparkle` 67 张历史截图，

     **22 张命中**，最高分 0.9656（`sp_20261204_063021.jpg`），与 F124 归档的 97.1%/0.3% 一致。

     先前"0/12 全不命中"是 `cv2.imread()` 读不了中文路径导致 `shape=None` 的假象，**不是判据失效**。

  2. **落地帧确实没有闪光**：`pose_now.jpg`、`pose_t0_walk`、`exp_a_walk`、`exp_c_after` 三帧 `detect()` 全为 0，

     图像复核也确认角色周围无闪光/光点/宝箱。

  3. **历史闪光是 12-04 的记录，不是常驻物**：59 条带坐标记录集中在 `xysg`（迹影崖谷 43 / 缘岩山地 16），

     不经采集不会一直挂在那儿；传送只是到了它们**曾经出现过**的区域。

  4. **落点本身也不精确**：`风障山坞·简易节点`（AP `5445,4372`）距最近历史闪光约 **69px**、中位 401px，

     且 AP 当时 `fix=false / x=y=None`，无法导航到亚米级；落地后朝向/镜头方向也不受控，闪光在视野外就必然 0 命中。

  5. **脚本不做上坐骑**：`fly_sweep.py` 全文件没有"上坐骑/按 T"的动作，扫图假设人已经在空中；

     传送落地后若没人手动上坐骑，主链是以走路姿态在跑（本次姿态判定的直接动机）。

- **回滚**：不适用（未改代码）



---



## 2026-12-07 23:40 · 运行页重构（地图分类 × 四种扫描）+ 入口改名 + .pyw 文件关联



- **类型**：功能新增 / 口径反转 / 文档

- **改了什么**：

  1. **入口改名**：根目录 `2-助手界面.bat` → `打开助手界面.bat`（内容不变，仍调 `启动界面.ps1`）；`CHANGELOG.md`/`FEATURES.md`/`panel_data.json`/`REQUIREMENTS.md`/`说明.txt` 共 8 处旧名引用全部同步，全项目复扫旧名残留 = 0。

  2. **.pyw 文件关联**：新增 `修pyw关联.bat` / `修pyw关联.ps1`，在 `HKCU\Software\Classes` 写 ProgID `Marvis.PythonNoConFile`（DefaultIcon + `shell\open\command` = Marvis runtime `pythonw.exe "%1" %*`），并把 `.pyw` 默认值指到该 ProgID；支持 `修pyw关联.bat /remove` 撤销。改前导出 `_backup_20261207_231929\注册表_pyw_改前.reg`。

  3. **运行页重构（F125，取代 F120 里"原 16 项单选"的口径）**：左侧两级选择 ——「第一步 地图分类」新芽山谷(xysg) / 弗利斯城邦(fls)；「第二步 扫描方式」全图扫描（`fly_sweep.py --mm-scan --mode low --region x`）、高空快速扫描（`--mode high`）、传送点周边扫描（`tp_ring.py --region x --all-tp`，勾强制则加 `--force`）、未扫区域补扫（`gap_sweep.py --region x --run`，即 MAP 上没有黄色涂抹的区域）。参数区新增「将要执行」命令预览；`tp`/`gap` 自动置灰航段参数；`full`/`high` 各有预设并可手改。

  4. **闪光相关移出运行页**：`radar`/`sparklist`/`sparkprobe`/`eggdetect`/`eggtest` 从运行页入口与 `_cmd()` 全部删除，`RADAR_DIR`、`GROUPS` 硬编码分组清空；闪光抓图回到扫图主链自动采样，手动抓帧用 `fly_sweep\sparkle_watch.py probe`。

  5. **旧配置迁移**：`界面配置.json` 改存 `region` + `task`（新增 region 字段）；旧 key（low/high/dry/ring/ring3/ringall/fls_*/radar/sparklist/sparkprobe/eggdetect/eggtest）经 `LEGACY_TASK` 自动映射到新 (region, task)。

- **为什么改（老板原话依据）**：「把 2-助手界面.bat 改名为 打开助手界面.bat（更直观）；给 .pyw 补上文件关联，让它以后也能双击；优化这个UI的运行栏目，地图分类加上去，新芽山谷和城邦，这样我能选择哪个图开始扫描，然后扫描功能为全图扫描，高空快速扫描，传送点周边扫描，以及联通map的扫描未去区域，就是扫描没用黄色的地区，闪光提示抓图默认的，就不在运行里了」。

- **影响文件**：`助手界面.pyw`、`打开助手界面.bat`（原 `2-助手界面.bat`）、`修pyw关联.bat`、`修pyw关联.ps1`（新增）、`界面配置.json`、`FEATURES.md`、`CHANGELOG.md`、`panel_data.json`、`REQUIREMENTS.md`、`说明.txt`。

- **证据**：

  - `py_compile` 通过；离屏 Tk 实例实测 8 组组合命令全部正确（每档 `--region` 正确切换、`cwd=fly_sweep`），旧配置 `fls_ringall` → `(fls, tp)`、`low` → `(xysg, full)` 迁移正确。

  - `check_funcs.py`：`OK 96 / MISS 0`、`【根目录覆盖】正常`；`feat_audit.py --miss`：疑似漏记 = 0。

  - `.pyw` 关联：`HKCU\Software\Classes\.pyw` 默认值 = `Marvis.PythonNoConFile`，`shell\open\command` = `"…\python311\pythonw.exe" "%1" %*`；`pythonw.exe` 直拉 `助手界面.pyw` 实测常驻，`ShellExecuteExW` 打开 `.pyw` 返回 `hInstApp=42 / err=0`（无 NO_ASSOCIATION）。**但实测双击实际走的是微软商店 Python 3.11 的 AppX**：`HKCU\...\FileExts\.pyw\UserChoice` = `AppXrfvteh8kp92de5aajjd7py4hh6nmnrs9`（Hash 已存在），UserChoice 优先级高于 `HKCU\Software\Classes\.pyw`，所以上面的 Marvis ProgID 被压住、不参与解析；`cmd` 的 `assoc .pyw` 也仍报未找到（只认 HKLM）。效果上「双击能开 UI」已满足 —— 商店 Python 3.11 自带 tkinter，实测双击后 3 个实例窗口标题均为「蓝色星原助手」；只是解释器不是 Marvis runtime 的 pythonw.exe，要强制后者需重算 UserChoice Hash（易被系统重置），本轮不做。

  - 闪光截图链路实测：`sparkle_watch.py probe` 抓帧成功（hwnd=4787748，命中 0，写 `marks\probe_marked.jpg` 413KB + `probe_raw.png` 2.5MB）；用历史命中帧 `sp_20261204_062228.jpg` 回放 `detect()` 命中 1 个（cx=652,cy=541,44×34,score=0.8849），走 `_announce()` 自动建目录 `marks\sparkle_hits\` 并落盘 `hit_20261207_233432.png`（1.97MB 整帧带框）+ `hit_20261207_233432_zoom.png`（119KB 放大）—— 命中→截图→放大图 链路可用。

  - **历史坐标复测未完成**：`sparkle_log.jsonl` 59 条带世界坐标命中（集中在 xysg 新芽山谷 x≈5050~5824 / y≈4292~5146，2026-12-04 06:22~06:31），但当前 AP `/api/state` 为 `region=fls, fix=false, x=null, state=搜索中`，小地图匹配未成功、且人在弗利斯城邦，无坐标就无法飞近，故未做真机坐标复测。

- **回滚**：`_backup_20261207_231929\` 内含 `助手界面.pyw`、`2-助手界面.bat`、`启动界面.ps1`、`界面配置.json`、`panel_config.json`、`FEATURES.md`、`CHANGELOG.md`、`check_funcs.py` 原件 + `注册表_pyw_改前.reg`；回滚 = 覆盖回原件 + 执行 `修pyw关联.bat /remove`。

- **关联规则**：〇B（改 .py 前备份）、〇D（只移不删 + 可回滚）、7 条口径权威（`REQUIREMENTS.md` 优先）。

- **功能台账**：F125 新增（运行页重构）；F120 运行页描述更新（原"16 项单选"口径作废）。

- **未做 / 待观察**：①`.pyw` 双击已可用但解释器是商店 Python 3.11，是否强制改为 Marvis runtime pythonw 待老板定（需重算 UserChoice Hash，易被系统重置）；②历史闪光坐标真机复测待 AP 定位恢复（fix=true 且已在新芽山谷）后进行；③四种扫描方式的实机跑通未验证；④顺带记个坑：`fly_sweep\toast.py` 用 `AzurLaneAutoScript\toolkit\python.exe` 跑会因 tkinter 缺 `init.tcl` 立即退出（提示弹不出来），必须用带 tkinter 的 Python（本轮用 Marvis runtime `python311\python.exe` 才弹出成功）。



---



## 2026-12-07 21:58 · 闪光链路合并：F121 雷达退役并入主链，新增 F124 统一判据（独立进程下线）



- **类型**：口径反转 / 功能新增 / 归档

- **改了什么**：

  1. 新建 `sparkle_judge.py`（F124）：把 F121 的模板判据（60×46 `flash_icon_hd.png`、1911 宽基准、紫色占比）与 F89 的 HSV 判据合并成单一判定。流程=5 尺度全图模板匹配 → 分级判据 `accept(score,purple)`：紫色≥4% 时模板分≥0.85、紫色≥2% 时模板分≥0.92、紫色<2% 直接拒；HSV 只出候选辅助，**天空指标只记录不再否决整帧**（原 `detect()` 遇天空直接 `return []` 属逻辑错误，实测把 60/60 真命中全拦掉）。

  2. `sparkle_watch.py::detect()` 改为调用 `sparkle_judge.Judge`，接口与返回结构不变（`[(cx,cy,w,h,score)]`），轨迹记录 `TrackRecorder`、`sky_state()`、`map_shot()` 全部保留。

  3. 新增 `_announce()`：命中即存「整帧带框图 + 5 倍放大裁剪」到 `fly_sweep/marks/sparkle_hits/` 并响铃（强命中两短声/弱命中一声），同位置 8 秒内只提示一次 —— 这就是原雷达「截图一眼看出在哪」的体验，现在长在主链里。

  4. 模板从 `flash_radar/templates/` 复制到 `fly_sweep/assets/flash_icon_hd.png`，主链不再依赖 flash_radar 目录。

  5. **独立进程下线**：`0-一键开始.bat` 删掉 `start pythonw flash_radar.py` 与 6 秒等待，直接跑扫图；`5-闪光雷达.bat` 改为一次性判据自检；`助手界面.pyw` 面板「运行」页原第 17 项「闪光雷达（后台监视）」改为「闪光提示自检（抓一帧判定，非常驻）」，命令由 `flash_radar.py --hz 3` 改为 `sparkle_watch.py probe`，工作目录 `RADAR_DIR` → `FLY_DIR`。

  6. 归档整目录 `flash_radar/`（8 个文件）→ `_archive_20261207/flash_radar_旧独立进程_20261207/`，写 MANIFEST 第四批。

  7. 台账：F121 由「生效」改「已归档（并入 F89/F124）」，F124 补登。

- **为什么改（老板原话依据）**：「F121和 sparkle 链路 F89/F110，功能差不多，但是各有优点，判定一起用，能不能更准，雷达判定我当初用挺好的，还有截图，截图后我大致就知道在哪，而证据链我看不懂，进程不要独立了，你优化下双方优点」+「我提出合并雷达需求，你自己检测下，一般归档旧的，你也不懂就实测对比」。

- **影响文件**：新建 `fly_sweep/sparkle_judge.py`、`fly_sweep/assets/flash_icon_hd.png`；改 `fly_sweep/sparkle_watch.py`、`助手界面.pyw`、`0-一键开始.bat`、`5-闪光雷达.bat`、`FEATURES.md`、`CHANGELOG.md`、`_archive_20261207/MANIFEST.md`；归档 `flash_radar/`。

- **证据（离线回放实测，统一 resize 1600×900）**：

  - 正样本 35 张雷达历史命中帧：旧雷达模板单用 **31/35 = 88.6%**；旧 HSV（关掉天空守卫）**34/35 = 97.1%**；**新判据 34/35 = 97.1%**。

  - 负样本 320 张大地图界面：旧雷达 **1/320 = 0.3%**；旧 HSV **69/320 = 21.6%**；**新判据 1/320 = 0.3%**。

  - 负样本 200 张轨迹消失帧（含残留闪光，仅参考）：旧雷达 3.5% / 旧 HSV 93.5% / 新判据 4.0%。

  - 单帧中位耗时 75ms（约 13Hz，主链 3Hz 采样足够）。

  - 接入后整目录回放 `sparkle_watch.detect()`：正样本 34/35=97.1%、大地图负样本 1/320=0.3%，与验收脚本一致。

  - 存图链路实测：命中帧 → 生成 `hit_*.png`（1.9MB 整帧带框）+ `hit_*_zoom.png`（178KB 放大）；同位置连调两次只出 2 个文件，节流生效。

  - 结论：**召回从 88.6% 提到 97.1%（+8.5pt），误报保持 0.3%（比纯 HSV 的 21.6% 降 21.3pt）** —— 合并后确实更准，不是凭印象。

  - 唯一漏帧 `hit_20261203_221700.png` 复查：模板分 0.752、紫色=0，属旧雷达阈值期的空场景存档，不是真漏。

  - `check_funcs.py` 自检：`OK 96 / MISS 0`，`【根目录覆盖】正常`。

- **回滚**：`sparkle_watch.py.bak_20261207_215011`、`助手界面.pyw.bak_20261207_215011`、`0-一键开始.bat.bak_20261207_215011`、`5-闪光雷达.bat.bak_20261207_215011`、`FEATURES.md.bak_20261207_215011`、`CHANGELOG.md.bak_20261207_215011`（均在各自原目录）；删掉 `sparkle_judge.py` 与 `assets/`，把 `_archive_20261207/flash_radar_旧独立进程_20261207/` 整目录移回 `J:\GAL\蓝色星原助手\flash_radar` 即可复原旧独立进程。

- **关联规则**：〇D（归档只移不删 + MANIFEST 可回滚）、〇B（改 .py 前备份）、7 条口径权威。

- **功能台账**：F121 退役（生效 → 已归档，并入 F89/F124）；F124 新增（统一闪光判据）；F89 判据来源更新（HSV 纯色 → sparkle_judge）。

- **未做 / 待观察**：新判据在真机飞行中的实际响铃频率与误报需跑一轮实机确认；面板第 17 项已改为一次性 probe，若老板希望飞行时也有独立手动提醒入口，需再定。



## 2026-12-07 21:20 · 检查面修正：扫描根上提到项目根 + 根目录盲区清理（F121/F122/F123）



- **类型**：修复 / 口径补强 / 归档

- **改了什么**：

  1. `feat_audit.py`：扫描根从 `HERE`（`fly_sweep/`）上提为 `ROOT`（`J:\GAL\蓝色星原助手`），`scan_files()` 纳入根目录与一级子目录的 `.py/.pyw`，新增【根目录 / 子目录代码清单】段；`load_features()` 同时接受 `.pyw` 锚点。

  2. `check_funcs.py`：新增 `check_root_cover()`，每次自检末尾必跑，根目录有未登记代码即列出【根目录未登记】；新增 `ROOT` 常量。

  3. 新建根目录 `体检.bat`：一键跑上述两脚本，UTF-8 代码页，判据打印在末尾。

  4. 归档死证据：`flash_radar\captures\` 70 张 `hit_*.png` + `samples_compare.png`（53.2MB）、根目录 6 个 `界面日志_*.txt` → `fly_sweep\_archive_20261207\`。

  5. 补登台账：F121（`flash_radar.py`）、F123（`nav_locate.py`）；F122 记录本次检查面修正。

- **为什么改（老板原话依据）**：「该检查路径的检查路径，该归档的归档，该备份的备份，整理结构，只是都要记录，免得又忘记了，杜绝忘记，每次都要检查」；前一轮追问「J:\GAL\蓝色星原助手 你之前查代码的时候有连这个一起查了吗」暴露扫描根写死子目录的盲区。

- **影响文件**：`feat_audit.py`、`check_funcs.py`、`FEATURES.md`、`REQUIREMENTS.md`（新增〇D 节）、`CHANGELOG.md`、新建 `..\体检.bat`、`_archive_20261207\MANIFEST.md`。

- **证据**：

  - 改后 `check_funcs.py`：`OK 95 / MISS 0`，且末尾新增输出 `【根目录覆盖】正常，根目录代码都在产品日志里`。

  - 改后 `feat_audit.py`：`代码文件 155 ｜ 已登记 41 ｜ 未登记 114`，【根目录 / 子目录代码清单】= `无（根目录代码全部已登记）`，已登记列 `../flash_radar/flash_radar.py、../助手界面.pyw`。

  - 上提后首跑（补登前）真实抓出 `../flash_radar/flash_radar.py 16170B [孤立]` 与 `nav_locate.py 16300B 被引用:nav_map.py` 两条，补登 F121/F123 后两条均归零 —— 证明新检查面确实能抓到旧脚本抓不到的东西。

  - 归档前后：`_archive_20261207` 由 31 文件 0.5MB → 101 文件 53.2MB；`flash_radar/` 由 80 文件 53.1MB → 只剩 `flash_radar.py`、`radar.log`、`radar_log.jsonl`、`双击启动闪光雷达.bat`、`templates\*`（3 个模板保留，运行必需）。

- **回滚**：`feat_audit.py.bak_20261207_210328`、`check_funcs.py.bak_20261207_210328`、`FEATURES.md.bak_20261207_210328`、`CHANGELOG.md.bak_20261207_210328`、`REQUIREMENTS.md.bak_20261207_210328`（均在 `fly_sweep\`）；归档文件原样在 `_archive_20261207\flash_hits_20261207\` 与 `_archive_20261207\界面日志_20261207\`，整目录移回即可复原。

- **关联规则（REQUIREMENTS 条号）**：新增〇D（D1~D6）；联合第〇节、3b 条。

- **功能台账**：F121 新增（闪光雷达补登）、F122 新增（检查面修正）、F123 新增（nav_locate 补登）；无功能被取代。

- **未做 / 待老板定夺**：`flash_radar`（F121，有响铃、模板匹配）与 `sparkle_watch` 链路（F89/F110，HSV 判据 + 天空守卫 + 轨迹 + HTML 证据，但无声）功能重叠，**留哪套要老板一句话**；在定夺前两套并存，未擅自拆面板第 17 项与 `0-一键开始.bat`。



## 2026-12-07 21:10 · 界面入口纠正：面板并入既有 助手界面.pyw（F118 被取代 / F120 新增）+ wlock 退役



- **类型**：口径反转 / 功能新增 / 清理

- **改了什么**：

  1. **口径反转**：老板指出根目录 `J:\GAL\蓝色星原助手` 早已有界面 `助手界面.pyw`（19KB，2026-12-04）+ 入口 `打开助手界面.bat` → `启动界面.ps1`。上一轮却在 `fly_sweep/fly_ui.py` 另起独立窗口，属重复造轮子，且那个 `双击打开软件面板.bat` 老板双击打不开。**F118 标「被取代」**，`fly_ui.py` 与 `双击打开软件面板.bat` 移入 `_archive_20261207/`。

  2. **F120 助手界面集成面板**：在 `助手界面.pyw` 上开四页签 —— ①运行（原 16 个任务单选 + 参数 + 日志，逻辑一字未动）②模组开关（24 项）③功能台账（106 行，可筛 生效/作废/被取代 + 关键词过滤）④脚本分区（保留 40 / 一次性·已归档 14 两列）。入口仍是老板熟悉的 `打开助手界面.bat`。

  3. **归档 wlock.py**：先改 `mapctl.py` 指向 `win_lock`（`import win_lock as wlock`、`WindowLost→LockLost`、`open()→lock()`），`py_compile` 通过后再把 `wlock.py` + 7 个一次性 `_diag_*`/`_test_*` 移入归档；全目录 import 扫描确认无活引用。

- **为什么改（老板原话依据）**：「双击打开软件面板我打开没用，J:\GAL\蓝色星原助手里面不是有很多界面吗？没有检查这个文件夹吗」+「归档」

- **影响文件**：`助手界面.pyw`（备份 `助手界面.pyw.bak_20261207_204207`）、`fly_sweep/mapctl.py`、`fly_sweep/FEATURES.md`（F118 改判 + F120 新增）、`fly_sweep/REQUIREMENTS.md`（C7 改写）、`fly_sweep/_archive_20261207/`（+10 个文件、MANIFEST 补第二批）

- **证据**（本机实跑）：

  - GUI 冒烟（真实 Tk 实例化后 destroy）：页签 `['运行','模组开关','功能台账','脚本分区']`；台账 **106 行**、开关 **24 项**、脚本 **40 + 14**；右上汇总「功能 生效 93 / 非生效 13　脚本 保留 40 / 已归档 13 / 待定 1」。

  - `_cmd()` 抽检三条：`high`→`fly_sweep.py --mm-scan 10 --leg 400 --lane 150 --mode high --region xysg --no-egg`；`ring3`→`tp_ring.py --region xysg --names 幽湾白陵,迹影崖谷,巨刺凶鸟 --mode low --force`；`radar`→`flash_radar.py --hz 3`。

  - 启动链实测：`pythonw.exe 助手界面.pyw` 起窗后进程存活 7 秒无异常退出。

  - `python check_funcs.py`：**OK 93 / MISS 0**，「最近做的 6 项」首项已是 F120。`python feat_audit.py`：**疑似漏记 0**。

- **回滚**：`助手界面.pyw.bak_20261207_204207` 覆盖回去即恢复单页签版本；归档文件从 `_archive_20261207/` copy 回 `fly_sweep/`，并还原 `mapctl.py`（`*.bak_20261207_*`）

- **关联规则**：REQUIREMENTS 〇C C7（界面 UI 落点改为 `助手界面.pyw`）

- **功能台账**：F118 标被取代、新增 F120



## 2026-12-07 20:50 · 死脚本归档 13 个（移入 _archive_20261207/，只移不删）+ 修「最近做的」排序 bug



- **类型**：清理 / 修复

- **改了什么**：

  1. 按 `feat_audit.py` 的独立可跑工具清单逐条判定，**13 个无引用脚本移入 `_archive_20261207/`**，附 `MANIFEST.md`（逐个写归档原因 + 回滚步骤）：`nav_map_v1.py`、`nav_map_v2.py`（被 v3=F114 取代）、`tp_ring2/3/4/5.py`（被 v6 取代）、`homesafe.py` + `homesafe_20261205_194810_438.py`（被 `homegate` 取代）、`build_map101.py`（被 `build_map101_v3` 取代）、`rebuild_truth.py`、`redline_tiles_hand.py`（F17/F18 改官方边界源）、`auto_label.py`、`_test_wlock_20261205_030558_432.py`。

  2. **`wlock.py` 暂不动（待定）**：它虽被 `win_lock` 取代，但 `mapctl.py` 和 `_test_*.py` 仍 `import wlock`，硬移会让 `mapctl` 报 ImportError。要先把 `mapctl` 改指 `win_lock` 再归档。

  3. 修 `feat_index.py` 排序 bug：原 `(intro_key, row["id"])` 用**字符串**倒序，`"F98" > "F118"` 按字符比较成立，导致 F117~F119 这些最新项永远挤不进「最近做的 6 项」。新增 `sort_key()` = (引入日期, 版本号 vN, 编号数字)，`check_funcs.py` 同步改用它。

- **老板依据**：「没用的删除掉，一次性不用的删除掉」+「以后功能挨个在界面UI里排着，一次性脚本单独一列，这样你能看到，我也能看到」。

- **证据**：

  - 归档前全目录 import 扫描：13 个文件**均无任何 .py 引用**（脚本逐条核对 `from/import`），移动前已确认。

  - 归档后 `python feat_audit.py --miss`：正式脚本 167 ｜ 已登记 41 ｜ 被活脚本引用 0 ｜ **疑似漏记 0**。

  - 归档后 `python check_funcs.py`：**OK 93 / MISS 0**（无锚点指向被归档文件）。

  - 「最近做的 6 项」修复后正确回放：F119 → F118 → F117 → F98 → F97 → F96。

- **影响文件**：13 个脚本（移动到 `_archive_20261207/`）、`_archive_20261207/MANIFEST.md`（新）、`feat_index.py`、`check_funcs.py`、`panel_data.json`（判定改为「已归档」）、`fly_ui.py`（一次性列颜色分级：已归档/待定/删除）

- **回滚**：把 `_archive_20261207/` 里的文件整体 copy 回 `fly_sweep/` 根目录；`feat_index.py` / `check_funcs.py` 用 `*.bak_20261207_*` 回滚

- **关联规则**：REQUIREMENTS 〇C C5（孤立工具逐轮判定直到收敛）、C7（一次性脚本在面板单独一列）

- **功能台账**：无新增功能；被归档文件此前均未登记生效项（F114 指向的 `nav_map.py` v3 **保留未动**）



## 2026-12-07 20:45 · 软件面板 fly_ui.py 上线 + 面板开关覆盖层（F118/F119）



- **类型**：功能新增（软件自身 UI）

- **改了什么**：

  1. 新增 **`fly_ui.py`（软件面板）**，三个页签：①功能台账——直接解析 `FEATURES.md`，按 生效/作废/被取代 筛，可按关键词过滤；②模组开关——24 项开关分 7 组，左列「源码默认」右列「面板值」，不一致标黄「面板已改」；③脚本分区——**常驻/工具 40 项** 与 **一次性/旧版本 13 项** 分两列，双击定位文件。底部：保存开关、跑 `check_funcs`、跑 `feat_audit`、打开 `功能清单.md`、用面板开关启动扫图。

  2. 新增 **`panel_data.json`**：开关定义（键/分组/默认/说明）与脚本判定（保留/归档/删除 + 理由）都放这里，改判定不用改 UI 代码。

  3. 新增 **`panel_config.json`**：面板写盘值，当前 24 项＝源码默认。

  4. `fly_sweep.py` 的 `__main__` 最前面插入 `_apply_panel_cfg()`（**F119**）：读 `panel_config.json`，只覆盖本文件已定义的大写开关，且 `type(原值)(新值)` 强转保持类型（bool 仍 bool、int 仍 int），字符串/字典值一律拒绝，未登记键忽略；放在 `--egg-detect/--egg-test/--egg-probe` 之前，诊断分支也吃同一套开关。

- **老板依据**：「我说的是你制作的软件UI，不是改游戏UI，别搞混了」+ 2026-12-07 20:25「以后功能挨个在界面UI里排着，各种模组可开关，一次性脚本单独一列，这样你能看到，我也能看到，每次测试打开UI」。

- **影响文件**：`fly_ui.py`（新）、`panel_data.json`（新）、`panel_config.json`（新）、`fly_sweep.py`（仅在 `__main__` 入口插入 28 行，运行主链路零改动）、`FEATURES.md`（+F118/F119）、`REQUIREMENTS.md`（+C7）、`CHANGELOG.md`（本条）

- **证据**（本机实跑）：

  - `py_compile` 过 `fly_sweep.py` / `fly_ui.py`；GUI 实例化通过：台账解析 **104 行（生效 91）**、脚本区 **40 + 13**、开关 **24** 个控件、状态条「功能 生效 91 / 非生效 13  脚本 保留 40 / 归档 11 / 删除 2 / 待定 1」；`save_cfg()` 写盘 24 项成功。

  - 类型规则单测：`{"EGG_ENABLE":1,"SPARKLE_WATCH":0,"MAP_SHOT_EVERY":5,"WIN_LOCK":"x","BAD_key":1}` → 套用 3 项，`EGG_ENABLE=True`、`SPARKLE_WATCH=False`、`MAP_SHOT_EVERY=5`，字符串与非法键被拒。

- **回滚**：删 `fly_ui.py` / `panel_data.json` / `panel_config.json`；`fly_sweep.py` 回滚用 `fly_sweep.py.bak_20261207_*`（仅新增 `_apply_panel_cfg` 一段，删掉即恢复原状）。

- **关联规则**：REQUIREMENTS 〇C C7（UI 对象口径 + 面板改动同步台账）

- **功能台账**：F118（软件面板）、F119（面板开关覆盖层）新增，均 `生效`



## 2026-12-07 20:30 · 台账覆盖体检上线 + 补登 F99~F116：台账原来只登记了 166 个脚本里的 21 个



- **类型**：文档机制 / 台账补登（**不改任何运行行为**）

- **改了什么**：

  1. 新增 `feat_audit.py`（只读体检）：统计每个文件被几条生效功能锚定；用顶层 import 走可达性，捞出「被活脚本引用但台账没登记」的模块；再把孤立脚本里"有 `__main__` 且 ≥6KB"的列为独立可跑工具，供人工判活/归档。

  2. `FEATURES.md` 新增 **G. 外围子系统**，补登 **F99~F116 共 18 项**：`wguard`（前台守护/输入协调）、`win_lock`（窗口锁定+客户区换算）、`wgrab`（PrintWindow 遮挡无关抓屏）、`win_guard`（窗口守护即停）、`bigmap_check`（按 M 判玩家位置并保证关图）、`sweep_log`（扫图记录/断点续扫）、`terrain_guard`（地形感知脱困）、`reg_g2`（梯度配准）、`mapdata`（AP 地图数据层 xyz↔map 换算）、`region_map`（区域边界几何）、`egg_hunt`（精灵蛋识别）、`sparkle_report`（闪光证据报告）、`tp_sweep`（M 图视口遍历扫描）、`node_plan`（传送点 Voronoi 分区）、`homegate`（家园→城邦→传送门）、`nav_map`（大地图定位 v3）、`apm_guard`（AP 进程守护）、`icon_blob`（图标色块检测）。描述全部取自各文件 docstring，锚点全部指向现存符号。

  3. `feat_index.py`：`intro_key()` 让含「补登」的引入时间沉底，避免补登项挤掉「最近做的 6 项」；`TAGS` 增加「窗口抓屏 / 地图数据 / 精灵蛋」三个主题，让 F99~F110 这批能按自然词查到。

  4. `REQUIREMENTS.md` 〇C 增 **C5/C6**：体检命令与准入规矩（「疑似漏记」不为 0 不许提交；孤立工具每轮判几个直到收敛），并说明四件套分工。

- **老板依据**：「你好像不知道怎么制作的软件有多少功能，之前就忘记好几天之前的闪光 UI 截图保存功能，你该怎么办？」

- **实测证据**：

  - 体检前：正式脚本 166 ｜ 已登记 21 ｜ 未登记 145（被活脚本引用 12，孤立 133）。

  - 那 12 个"被引用却没登记"的，正是 `wguard/win_lock/win_guard/wgrab/mapdata/region_map/bigmap_check/sweep_log/terrain_guard/icon_blob/reg_g2/egg_hunt`——**全是活依赖，一个都没进过台账**。

  - 补登后：已登记 39 文件 ｜「疑似漏记」= **0**（被引用的活依赖已全部入账）。

  - `check_funcs.py`：`生效 90 项 / 作废·被取代 13 项`，`OK 90 / MISS 0`。

  - `feat_index.py --md`：`功能清单.md（生效 90 / 合计 103）`。

  - `python feat_index.py 窗口` 命中 7 项；`python feat_index.py 闪光` 命中 F89，参数列含 `sparkle_watch.py tracks` / `sparkle_report.py --csv`。

  - `py_compile` 三个脚本通过。

- **影响文件**：`feat_audit.py`（新）、`FEATURES.md`、`feat_index.py`、`REQUIREMENTS.md`、`CHANGELOG.md`、`功能清单.md`（重新生成）。

- **回滚**：删 `feat_audit.py`；`FEATURES.md` 删 G 段（F99~F116）；`feat_index.py` 还原 `intro_key` 与 TAGS 三行；`REQUIREMENTS.md` 删 C5/C6。

- **关联规则**：REQUIREMENTS 〇（文档维护铁律）、〇C C5/C6。

- **台账关联**：F98（能力速查）→ 本轮补 F99~F116 并加体检；F89（闪光截图留档）即老板点名的"被忘掉的功能"。



## 2026-12-07 20:15 · 「能力速查」上线：治"不知道自己做了多少功能、忘了几天前做的闪光截图保存"

- 类型：功能新增 / 文档机制

- 改了什么：

  1) 新增 `feat_index.py`（老板代称「能力速查」）：**只读**解析 `FEATURES.md`，输出四种视图——

     - `python feat_index.py`：全量一行一功能（按类别）+ **按主题索引**（判界红线 / 绕行脱困 / 传送导航 / 视觉定位 / 地图缩放 / 飞行推进 / 扫图补扫 / 闪光精灵 / 日志播报 / 文档机制 / 安全门禁），一屏扫完 85 条；

     - `python feat_index.py <关键词>`：名称/参数/锚点/引入全字段 AND 匹配；

     - `python feat_index.py --file <文件>`：**反查该文件承载哪些功能**（`fly_sweep.py` 实测 44 项）；

     - `python feat_index.py --new N` / `--md`（重生成「功能全表」`功能清单.md`）。

     主题标签不依赖 FEATURES.md 的段落归属——闪光功能当年被追加进「F. 脱困与传送」段，按段永远找不到，改由名称/参数关键词自动打标。

  2) `check_funcs.py` 新增 `show_recent()`：每次跑「简短日志」末尾自动列出「最近做的 6 项功能」，作为强制曝光位。

  3) `REQUIREMENTS.md` 新增 **〇C「能力速查」铁律**：0a 改代码前强制 `--file` 反查；C2 回答"有没有 X 功能"必须先查、无命中就说无命中，禁止凭印象；C4 新功能入账必须写触发方式（命令/开关）。

  4) `FEATURES.md` F89 补「怎么用」（`sparkle_watch.py tracks` / `list`、`sparkle_report.py --csv`），新增 F98 登记本机制。

- 为什么改（老板原话依据）：「你好像不知道怎么制作的软件有多少功能，之前就忘记好几天之前的闪光 UI 截图保存功能，你该怎么办？」

- 影响文件：`feat_index.py`（新增）、`check_funcs.py`、`REQUIREMENTS.md`、`FEATURES.md`、`功能清单.md`（生成物）

- 证据：

  - `python check_funcs.py` → `OK 72 / MISS 0`（原 71 项 + F98），末尾已带最近 6 项功能回放。

  - `python feat_index.py 闪光` → 命中 1 项 `F89 闪光/异彩精灵命中即留位置（轨迹 + 截图 + 大地图留档）[生效]`，文件 `sparkle_watch.py、sparkle_track.py`。

  - `python feat_index.py --file fly_sweep.py` → `承载功能 44 项（生效 43）`。

  - `python feat_index.py --md` → `功能清单.md`（生效 72 / 合计 85）。

  - `py_compile` 两个脚本均通过。

- 回滚：删 `feat_index.py`、`功能清单.md`；`check_funcs.py` 还原 `check_funcs.py.bak_20261207_200928`；`REQUIREMENTS.md` 删〇C 节、0a 恢复原文。

- 关联规则（REQUIREMENTS 条号）：第 0a 条（改前反查）、〇C C1–C4

- 功能台账：F98（新增）/ F89（补「怎么用」）



## 2026-12-07 19:55 · AP 定位"断开"三层优化 + 长转场拆中继 + AP 目录版本号排序

- 类型：修复 / 阈值调整

- 改了什么：

  1) **暂盲窗口按 AP 实际搜索节奏放大**：`VISION_STALE_S 6.0→12.0`、`VISION_WAIT_S 4.0→9.0`。bsm.log 实测一次宽范围搜索 0.46~1.56s、一次落地配准常要连搜 5~15s，旧 6s 就把"仍在搜"的有效缓存判成 LOST、4s 等待比一轮宽搜还短，等于没等。

  2) **新增 `F.pos_soft()` 抗失锁取位**（LIVE→直接返回 / BLIND→`vision_wait` 等待后重读 / 仍盲→返回 stale 旧值让上层减速 / LOST→只再等一轮）。**刻意不在取位函数里调 `_recover_lost_pos()`**：取位可能在"老板自己开着大地图"的上下文被调用，此时小地图 HUD 本来就不在画面里，自动关图等于擅自改界面状态。

  3) **长转场拆中继**（`fill_sweep.py`）：一次推 800~2000m 期间 AP 只能宽搜，转场越长越容易整段失锁；改为 `SEG_MAX_M=450m` 分段、段间停 0.4s 静止读一次定位并重算方位。

  4) **分区补扫失败计入失锁**（`gap_sweep.py`）：原来 `fill_cell()` 返回 False 只加 `fail`、不加 `lost`，"连续失锁 3 次换传送点"永远不触发，整段时间全耗在同一区空转。现在连续 2 格失败 → 显式自救一次 → 能定位就续本区（重建 `F.Pilot`），仍不能定位就结束本区换下一个传送点。

  5) **AP 目录统一版本号排序**：`gap_sweep.py` 原用字符串倒序（`v1.7.10` 会排到 `v1.7.9` 前面），改为正则取 `vX.Y.Z` 比大小，与 `fly_sweep._pick_ap_base()`、`region_map._pick_ap_base()` 口径一致；`fill_sweep.AP` 已改为复用 `F.AP_BASE`。

- 为什么改（老板原话依据）：「ap定位问题我多次强调了，现在针对这个问题作出优化，我知道ap是本机的，而且不联网，那么，为什么会断开？」「断开会重连，那么，有人物断开后行动和重连后的行动部署吗？」

- 影响文件：`fly_sweep.py`、`fill_sweep.py`、`gap_sweep.py`

- 证据：

  - **"断开"根因实测**：`/api/state` 返回 `fix=False, state=小地图不可见, x=None, map_ready=True`；同一时刻抓客户区截图为**大地图界面、左上角无圆形小地图、无弹窗**。即 AP 进程与 8765 一直通，是画面里没有小地图可匹配，不是网络断。

  - `bsm.log`（13:56~19:35，1040 行）：宽范围搜索 533、小地图不可见 177、搜索中 116、已定位 139；相邻"已定位"间隔中位 12.0s、P90 225s、最大 4569s。`bsm.log.1`（02:27~13:56）：宽搜 1135、不可见 934、搜索中 868、已定位 347，间隔中位 18.0s、P90 295s、≥600s 段 17 → 现版本 ≥600s 段 7，确有改善但未消除。

  - 改后 `pos_soft()` 复核：同一"大地图开着"状态只打「再等一轮，不动界面」，6.4s 返回 None，**未发生任何关图/按键**。

  - `py_compile` 三文件通过；`import fly_sweep` → `AP_BASE=v1.7.9`、`SEG_MAX_M=450.0`、`VISION_STALE_S=12.0`、`VISION_WAIT_S=9.0`、`pos_soft/_recover_lost_pos/bearing` 均可用；`fill_sweep.AP` 同步为 v1.7.9。

  - **真机飞行验证未做**（游戏当前停在大地图，启动飞行会关图并接管输入，需老板点头后再跑）。

- 回滚：`fly_sweep.py.bak_20261207_194900`、`gap_sweep.py.bak_20261207_194900`、`fill_sweep.py.bak_20261207_194900`

- 关联规则：第 22 条（按键须先识别，不得擅改界面状态）；"不得擅自改窗口尺寸/界面状态"红线

- 功能台账：F93、F94、F95、F96、F97



---



## 2026-12-07 16:32 · fly_sweep 失锁自愈三连修（fls 夜跑只跑 1~3 段就停扫的根因）

- 类型：修复（含口径调整）

- 改了什么：

  1) **失锁收敛 NameError**：`cur is None` 分支里直接调 `aa_ui.to_world(...)`，但该分支没有局部 `import aa_ui`，日志每轮刷 `↺ 失锁收敛异常：name 'aa_ui' is not defined`，收敛永远失败。改为调用前 `import aa_ui as _aa`，并按二元组/三元组兼容返回。

  2) **自救关图假报失败**：`_recover_lost_pos()` 无条件调 `tp_map.close_map()`，verify 不过就刷"大地图关图失败，地图仍在屏幕上"。实测失锁时画面本来就是 3D 世界（aa_ui 判 world 0.88~0.95）。改为先 `aa_ui.probe()`：`scene=world` 且无地图残留就直接返回，不再按 M。

  3) **失锁兜底续扫**：新增 `_tp_relocate_scan()`，连续 3 次读不到定位时先传送到本组已知传送点（tc-101000→fls / tc-100000→xysg 反查 `region_map.REGION_GROUPS`），落点恢复定位后从下一段继续，兜底上限 4 次。

  4) **偏线超限不再整段跳过**：偏线 > `SCAN_REJOIN_MAX_M(700m)` 时旧逻辑 `skip += 1`，实测 fls 一轮 8 段能连跳 7 段=整轮白飞。改为斜穿直飞本段终点。

  5) 扫描收尾日志增加"失锁兜底传送 N 次"计数。

- 为什么改（老板原话依据）：「修复完城邦地区传送门坐标后，挨个传送…以上做完，开启两个地图的飞行扫描测试，并且开启寻找闪光异彩精灵的功能，并且保存精灵位置」+「不要中断，不要问我，执行，出问题自己决定，解决，在执行」。

- 影响文件：`fly_sweep.py`

- 证据：`temp/fly_fls_scan1.log`（NameError 刷屏 + 3 段停扫）；`temp/fly_fls_scan2.log`（"自救：大地图关图失败，地图仍在屏幕上"）；`temp/fly_fls_scan3.log`（"传送兜底：tc-101000 无传送点记录" → 反查修复）；`temp/fly_fls_scan4.log`（斜穿前：1 段后 7 段全跳过）；`temp/fly_fls_scan5.log`（斜穿直飞生效："1 段 偏线 1378m 超阈值 → 改为斜穿直飞终点"）。

- 回滚：`temp/bak_fly_sweep_20261207_1610.py`（仅含第 1 项）/ `temp/bak_fly_sweep_20261207_1632.py`（1~3 项）/ `temp/bak_fly_sweep_20261207_1655.py`（含 2~4 项）。

- 关联规则：〇 / 一 节文档铁律；第 22 条（按键须先识别）；〇A·A3 恢复按键授权

- 功能台账：F88（失锁兜底传送续扫，新增）/ F89（失锁自救先认画面再关图，新增）；F61 失锁收敛（修复）



---



## 2026-12-07 12:29 · 授权落盘。AP/MAP 连接与改 MAP 文件全授权（口径补录，非代码）

- 类型：文档 / 授权口径补录（无代码改动）

- 老板原话依据：「map连接的授权我已经给你了，这次再说一遍，map不连网，没有安全风险…下次相关ap连接不要在问我了，全同意…全力修复和map的连接问题，以及兜底方案，你可以修改map的任何文件」

- 改了什么：`REQUIREMENTS.md` 新增 **〇A 连接与动作授权** 一节，A1 本机接口/进程全授权、A2 可改 MAP 任何文件、A3 恢复动作按键授权（W 轻走 0.6–0.9s / 反向短走 / A·D，收口 M·ESC，仍须先识别再按）、A4 「坐标不可信禁止点击」细化（`inside=False`/`CoordSuspect` 维持禁止；`fix=False` 时禁止地图点击与拖拽；坐标无关固定 UI 按钮放开）；`README.md` 追加同名授权说明；新建 `output/任务日志_20261207.md`。

- 影响文件：`REQUIREMENTS.md`、`README.md`、`output/任务日志_20261207.md`

- 证据：文档已落盘，本轮无代码改动，未涉及试飞。

- 回滚：删除〇A 节与 README 追加段即可（纯文档）；CHANGELOG 备份 `temp/bak_CHANGELOG_20261207_122953.md`

- 关联规则：〇 / 一 节文档铁律；第 13 条（授权仅限本机回环，对外网络仍禁止）；第 15 条（窗口锁定层仍不许动，范围不含 MAP）；第 22 条（按键须先识别）

- 功能台账：无（文档类，不改功能）



---



---



## 2026-12-07 10:20 · 口径统一【缩档全部归口 zoom_work 工作档；补淡入稳定等待；恢复完成 toast】



- 类型：口径反转 + 功能新增 + 修复

- 老板原话依据：「好的，修改，还有，你的工作完成提醒又没了，我都不知道你跑完了」

- **作废的旧口径（一律不许再引用）**：

  - ❌ `tp_goto.S_MAX=1.12` / `S_MIN=0.92` 区间 —— 工作档 1.15516 在区间外，`_fit_zoom` 每轮主动往外滚

  - ❌ `tp_ring6.S_MIN=1.20` 上滚放大门禁 —— 把工作档硬推回窄视野

  - ❌「第 1 轮不动视野，`if att>0` 才缩档」（F83）—— 首发用默认 s=1.48278 的窄视野认图

  - ❌ 任何「各自定义工作档尺度」的新代码；尺度只有一个入口 `zoom_work`

- 改了什么：

  - 新增 `zoom_work.py`：`WORK_RANK=8` / `WORK_S=1.15516`（老板口称第 7 档 = 默认下滚 3 格）；`truth()` 读权威表缓存、`s_of_rank()` / `s_to_rank()` / `notch_to_work()` / `at_work()` / `to_work()` / `ensure_work()`

  - `tp_goto.py`：删区间口径，`_fit_zoom()` 改为 `zoom_work.to_work()` 的壳（函数名保留给台账与旧调用点）；`goto()` 每轮（含第 1 轮）先回工作档；ready 截图前加 `mapsafe.settle()`；`__main__` 收尾弹 toast

  - `tp_ring6.py`：`S_MIN` 改为 `zoom_work.WORK_S - TOL_S`；主流程改判 `zoom_work.at_work()` 不达标才纠；`see()` 加 `settle` 参数，`bring_in_view` 拖拽前后各 settle；主循环开图与传送到点后 settle；`main()` 开图失败/扫完各弹 toast

  - `mapsafe.py`：新增 `_gray_small()`、`settle()`（连续 2 帧灰度均差 <8 放行，下限 0.55s / 拖拽 0.25s，上限 2.5s）；`ensure_map()` 开图后、`escape_layer()` 后、按 M 后全部改为 settle，替换裸 `time.sleep(1.5)`

  - **顺带修元组坑**：`if not mapsafe.ensure_map(...)` 对 `(bool, dict)` 恒 False，两处（`tp_ring6.main` 开图、`verify` 落地复验）改为解包 `okm, _z = ...`，否则开图失败仍被当成功继续跑

- 影响文件：`zoom_work.py`（新增）、`tp_goto.py`、`tp_ring6.py`、`mapsafe.py`、`FEATURES.md`、`CHANGELOG.md`

- 证据（静态校验，已做）：

  - `python -m py_compile` 四个文件全 OK

  - 尺换算自测：`s=1.48278 → rank 11 → 下滚 3 格`（`at_work=False`）、`s=1.04596 → rank 7 → 上滚 1 格`、`s=1.15516 → rank 8 → 0 格`（`at_work=True`）——与「默认下滚 3 格到工作档」实测一致

  - `python check_funcs.py`：OK 61 / MISS 0

  - **未做**：真机单点/全量传送复跑（改完必须实机验证，待老板给一局时间）

- 回滚：`temp/bak_tp_goto_20261207_100555.py`、`temp/bak_tp_ring6_20261207_100555.py`、`temp/bak_mapsafe_20261207_100555.py`；`zoom_work.py` 为新增，删掉即可；`FEATURES.md` / `CHANGELOG.md` 只追加

- 关联规则：REQUIREMENTS 第 12 条（结论必须实测）；第 3 条（改代码前备份）+ 第 7 条（改完三件套：版本说明、产品日志、简短日志）

- 功能台账：F87 新增（工作档统一）；F86 由「待实现」转「生效」；F79 / F83 标 `被取代`



---



## 2026-12-07 09:55 · 口径反转【M图缩放档位全部重测，21档s值写实】



- 类型：口径反转 + 文档（**不改代码，纯测量与留痕**）

- 老板原话依据：「好的，重新测量，把正确的数字记录写实，并且把这个改动记录在案，免得你又手贱乱改出问题」

- **作废的旧口径（旧结论一律不许再引用）**：

  - ❌「工作档 = 第 7 档 = s≈1.046」→ 1.04596 是**绝对第 7 档 = 默认下滚 4 格**；工作档是**绝对第 8 档 s=1.15516**（默认下滚 3 格）

  - ❌ `marks/zoom_rank_precise.json` 的 `total_ranks=22` → 端点重复计数，实际 **21 档**

  - ❌ `marks/zoom_limits.json` 的 `total_ranks_if_default_included=81` → 与两端捅壁实测冲突

  - ❌「rank08 以后底图配准必然失败」→ 是单 k SIFT 在高放大档退化（rank08 起 RANSAC 给出 `rot=-114°`、`s≈0`），改用 11 级降采样全一致判据后 rank 8~21 全可读

  - ❌「默认档不能当档号，只能当初始视野」→ 实测默认 s=1.48278 就在滚轮梯子上（上滚 1 格 1.59199、下滚 1 格 1.37353，绕 3 格出去绕 4 格回来读 1.48277）

- 改了什么（只写数据与文档，未动 .py）：

  - 新增 `marks/zoom_truth_20261207.json`：21 档完整 s 表 + 硬规则（档号一律绝对档号 1=最广/11=默认/21=最放大；滚轮一格=一档；`view_scale=0.5/s` 不变）

  - 新增 `output/M图缩放档位实测纠错_20261207.md`：测量方法、档位表、旧口径作废清单

  - 新增 `marks/map_fade5_20261207.json`：开图淡入逐帧时序

  - `FEATURES.md` 新增 F85（档位权威表）、F86（淡入稳定等待，待实现），F79/F83 的 s 口径加注冲突提示

- 实测数字（11 级配准 agree=11，全部可复现）：

  - 第 1 档（最广）s=**0.39062**；第 2~7 档 0.49983 / 0.60903 / 0.71821 / 0.82744 / 0.93679 / 1.04596

  - 第 8 档（工作档）s=**1.15516**；第 9、10 档 1.26433 / 1.37353

  - 第 11 档（默认，按 M）s=**1.48278**；第 12~20 档 1.59199 / 1.70129 / 1.81031 / 1.91942 / 2.02860 / 2.13787 / 2.24703 / 2.35634 / 2.46518

  - 第 21 档（最放大，壁）s=**2.57460**（默认上滚 12 格与 24 格同值）

  - 结构自洽：默认到最广 10 格、默认到最放大 10 格、含默认共 **21 档**

- 附带实测（老板「有些传送点要地图打开 1 秒左右才淡入」成立）：关图态按 M 后 30 帧连拍，0~0.5s 无地图内容，0.5s 起模板 top 分 0.62→0.65→0.70→0.73→0.76→0.79，1.2s 时仍在上升；与末帧灰度差 128→24.85→8.49→3.66。**渐变期内得分贴身 `SCORE_MIN=0.62`，单帧锚定会漏检/错配。**

- 已知冲突（未处理，等老板裁决，别偷着改）：

  - `tp_ring6.S_MIN=1.20` 会把工作档 1.15516 硬拉回窄视野

  - `tp_goto` 目标区间 `[0.92, 1.12]` 把 1.15516 排除在外，`_fit_zoom` 反而主动下压

  - `tp_goto` 第 1 轮不动视野（`if att > 0`），首发用默认 1.48278 认图，比工作档更窄

- 影响文件：`marks/zoom_truth_20261207.json`（新增）、`marks/map_fade5_20261207.json`（新增）、`output/M图缩放档位实测纠错_20261207.md`（新增）、`CHANGELOG.md`、`FEATURES.md`

- 证据：`marks/zoom5_abs_20261207.json`、`marks/zoom_zoom6_abs.json`、`marks/zoom_zoom7_abs.json`、`marks/zoom_zoom8_abs.json`、`marks/zoom_ladder_abs_20261207.json`；原始帧 `temp/zoom5`~`temp/zoom8`、`temp/fade5`；步骤日志 `temp/measure_v5.log`~`measure_v8.log`（每步用 `aa_ui.probe()` 确认真在 `bigmap`，不再用 `ap_state.fix` 猜——之前 v3/v4 测量全废就是栽在这里）

- 回滚：纯新增文件，删掉即可回滚；`CHANGELOG.md` / `FEATURES.md` 本轮只追加，无原内容改动

- 关联规则：REQUIREMENTS 第 12 条（结论必须实测，不许拿推断当结论）；本轮即为上轮「第 7 档 s=1.046」违反第 12 条的更正

- 功能台账：F85 新增；F86 新增（待实现）；F79 / F83 加口径冲突注记

- **下一步（未做，别当已完成）**：代码侧统一（工作档固定第 8 档 s=1.15516、淡入稳定等待、`tp_ring6.S_MIN` 与 `tp_goto` 区间对齐）尚未动手，改前必须备份 `.py` 并实机跑通一次真传送



---



## 2026-12-07 07:42 · v32 【口径反转】融冬飞瀑·简易节点一直都在，上一轮「地图没画这个点」是误判



- 类型：口径反转 + 修复（撤回错误结论：不是「游戏未解锁/底图无此点」，是判据错）

- 老板原话：「融冬飞瀑·简易节点？有啊，存在的啊，之前你测试飞过去了，什么智障啊，越改越是老出老问题」

- **作废的旧口径**（旧结论一律不许再引用）：

  - ❌「`fls` 地图上没有绘制融冬飞瀑·简易节点的传送图标（游戏侧未解锁 / 底图无此点）」

  - ❌「同帧融冬湖 t5 偏差 5.8px，所以配准可信 ⇒ 飞瀑定位没问题只是没画」

  - ❌「默认档 s≈1.48 画面不画 t5 图标」（`tp_goto.py` 第 42 行旧注释，已删改）

  - ❌ 上一轮建议的「把该点标 `未解锁`」——**禁止执行**

- 真正原因（两个叠加）：

  1. `_kind_group` 把 `teleports` 类真值点**硬限定只认 `t5` 模板**。而「简易节点」图标是「蓝火焰 + 白底座」款，`t5` 对它最高只有 **0.489**（< `SCORE_MIN=0.62`），`boss_e` 在 (796,448) 给 **0.788**、新建 `node` 模板给 **1.000**，距真值投影点只有 **5px** ⇒ 图标明明在，只是种类被筛掉，于是永远 `far:t5` 拒点。

  2. v30/v31 每轮先把 s 硬缩到 `[0.92,1.12]`。s=1.046 时该图标小到所有模板都认不出（node 0.539 / t5 0）；反而 s=1.264、s=1.483 时清晰可锚 ⇒ 缩档不但没帮忙，还制造「找不到」。

- 改了什么：

  - `_anchor`：同组最近 `c1` 不够近时，允许 **任意种类** 的最近 `c2`，只要 **距离 ≤ `ANCHOR_PX=40`** 就点（**位置门禁仍是硬门禁**，远距误锚照样拒）。→ F82

  - `goto`：`_fit_zoom` 只在 `att>0`（重试轮）才调，第 1 轮按当前视野直接认图标。→ F83

  - 新增模板 `templates/tp_node.png`（从实测截图 (796,448) 抠 68x68，蓝火焰+白底座）。→ F84

  - 删掉 `S_MAX` 的错误注释（「高于该尺度不画 t5 图标」）。→ F79 说明同步更正

  - F76（种类硬筛）标 `被取代`。

- 影响文件：`tp_goto.py`、`templates/tp_node.png`、`CHANGELOG.md`、`FEATURES.md`

- 证据（本轮实跑）：

  - 飞瀑 07:38（`temp\v32_fly2.log`）：`目标屏(797,455) s=1.483 锚点(793,452) kind=node 偏差5.3px` → `点传送按钮 (1394,835)`；静置 7 分钟后开图复核（`temp\d4_map.jpg` / `d4_center.png`）中心 **13px** 内即为该 node 图标，且该图标带**双层光圈 + 蓝色光柱**＝玩家当前位置 ⇒ **实传落地成功，人就站在融冬飞瀑·简易节点上**。

  - 融冬湖对照 07:37（`temp\v32_lake.log`）：`s=1.483 锚点(798,470) kind=boss_a 偏差6.0px` → `RESULT (3530,2104 h=343)`，19s 完成。

  - 反证旧结论：`temp\diag_fly3.py`（07:32，只看不点）在同一像素上扫全部模板，`boss_e 0.788 / node 1.000`、`t5` 最高 0.489。

- **遗留问题（已知，别误判成传送失败）**：飞瀑落地后 `read_pos` 12 次全空，`ap_state` 为 `state=搜索中 fix=false region=fls` ⇒ 是 **APbetterMap 在飞瀑周边定位盲**（该点周边地图覆盖不足），传送本身已成功。所以 `goto` 返回 `None` **不等于没飞过去**，判失败必须先看 `ap_vision()` 是 `LOST/搜索中` 还是真的没点中按钮。

- 回滚：`temp\bak_tp_goto_20261207_0745.py`（v32 前版本）；模板回滚＝删 `templates/tp_node.png`（`load_tpl` 会自动少一个种类，不影响其它）

- 关联规则：REQUIREMENTS 第 22 条（先认界面再按键）；第 12 条（结论必须实测，不许拿推断当结论）—— 本条即上一轮违反第 12 条的反面案例

- 功能台账：F82 / F83 / F84 新增，F76 标被取代，F79 说明更正



---



## 2026-12-07 07:18 · v31 落地收口改成先认界面再按键（不再落地就按 M）



- 类型：修复（假故障：传送成功但游戏被推进菜单，AP 报「小地图不可见」）

- 老板原话：「看点传送都在做一次吧，免得分两次检查问题。」→ 本轮把缩档、看点、实传、落地收口一次全验，追加发现的问题一并修掉。

- 改了什么：`tp_goto.goto` 尾部的 `tp_map.close_map(hwnd, force=True)` 删除，改为先 `aa_ui.probe()` 认场景：

  - `world` → **一下都不按**（传送本身会自动关图）

  - `bigmap` → `close_map(hwnd)` 按 M 关图

  - `menu` → `aa_ui.to_world()` 按 ESC 回世界

- 为什么改：`force=True` 跳过「图还开着吗」的回执直接按 M。落地时地图本来就是关的，这一按把刚回到的世界又推进地图/菜单。07:14 回归实测：`goto` 返回 `(3530,2104 h=343)` 成功，但紧接着 `probe` 是 `scene=menu`、AP `小地图不可见 x=None y=None` —— 会被上层误判成传送失败。

- 影响文件：`tp_goto.py`、`CHANGELOG.md`、`FEATURES.md`

- 证据（temp\\v31chk.out，07:17 实跑）：

  - `视野尺度就位 s=1.046（第3次判定）` → `目标屏(924,362) 锚点(925,357) kind=t5 偏差5.9px` → `点传送按钮 (1394,835)` → **`收口后界面=world（世界则不按键）`** → `goto 返回 (3530,2104 h=343)`，耗时 14.0s，stderr 为空。

  - 落地复核：`probe` scene=`world`；AP `已定位 3530.0 2104.0 h=343.2`。

- 回滚：`temp\\bak_tp_goto_20261207_071800.py`

- 关联规则：REQUIREMENTS 第 22 条（先认界面再按键）—— 本条是该口径在落地收口的补齐

- 功能台账：F81 新增



---



## 2026-12-07 07:12 · v30 缩档改成按尺度闭环（档号不可信）+ 剔除 UI 假传送点



- 类型：修复 / 阈值调整（判据从「档号」改为「实测尺度 s」）

- 老板原话：「看点传送都在做一次吧，免得分两次检查问题。」→ 看点与传送在同一支脚本里一次跑完，不拆两轮。

- 改了什么：

  1. **v29 的缩档判据作废**：`tp_map.reset_to_rank(ZOOM_RANK_DEFAULT-2)`（第 9 档）实测 `s=1.264`，整幅画面仍然 `t5=0`。档号与画面尺度 `s` 不是线性对应（`reset_view` 是先滚到最小再按 `inn` 回滚），不能按「下压 2 格」推算。

  2. 新增 `tp_goto._fit_zoom()`：每轮开图后按 `R6.see()` 的实测 `s` 闭环调档，目标 `s ∈ [S_MIN=0.92, S_MAX=1.12]`，超出就 `mapsafe.wheel_slow(2, up/down)` 两格后再测，最多 `FIT_TRIES=4` 次。区间依据：06:09 成功档 `s=1.046`。

  3. `_anchor()` 增加 MAP_BOX 过滤：`tp_map.MAP_BOX=(110,110,1490,845)` 之外的命中一律当 UI 按钮剔除。

- 为什么改：07:03 一体化验证里 v29 第 9 档 `s=1.264` 下两个目标都 `t5=0`、看点 `inside=False`，缩档等于没生效；同时右下角 `(861,873)` 的「世界地图」按钮被 t5 模板命中（`far:t5` 399.9px），属 UI 假候选。

- 影响文件：`tp_goto.py`、`temp/tp_v29_all.py`（验证脚本）、`CHANGELOG.md`、`FEATURES.md`

- 证据（temp\\tp_v29_* 日志，07:03–07:05 实跑）：

  - 融冬湖·星脉节点：闭环到 `s=1.046` → 看点预测 `(803,481)` inside=True、t5 数 1、最近 t5 `(804,476)` 偏差 5.6px；`goto` 锚点 `kind=t5` 偏差 5.5px → 点中按钮 → 落地 `(3530,2104 h=343)`，AP `已定位 x=3530.0 y=2104.0`，耗时 48.2s。

  - 融冬飞瀑·简易节点：同一档位 `s=1.046`，预测 `(800,477)`，唯一 t5 是 UI 假候选，两轮 `far:t5` 399.9px 拒点，无误点无副作用，实跑 20.5s。

  - 定性（07:09–07:11 `temp\\diag_fly_*.log`）：融冬湖居中 `(924,362)` 命中 t5 `(925,357)` 偏差 5.8px → 配准可信；向北连拖 3 段把飞瀑预测点从 `(864,-38)` 移进框内 `(864,213)/(864,464)/(864,677)`，每帧该点附近 **t5 恒为 0**（框内候选仅 1 个非 t5），拖到边界 `moved=False` 仍无 → 结论：该节点在 fls 地图上**没有绘制传送图标**（游戏侧未解锁 / 该底图无此点），不是配准或点击链路问题。

- 回滚：`temp\\bak_tp_goto_20261207_070131.py`（v30 改动前）、`temp\\bak_tp_goto_20261207_063125.py`（v29 改动前）

- 关联规则：REQUIREMENTS 第 22 条（先认界面再按键）继续有效，本轮未动 ESC 口径

- 功能台账：F79 新增（尺度闭环缩档）、F80 新增（MAP_BOX 剔除 UI 假候选）、F78 标被取代



---



## 2026-12-07 06:35 · v29 传送回归复检（把旧链路的缩档搬回 tp_goto）+ 右下角提示



- 类型：修复 / 功能性新增（提示通道）

- 改了为什么（老板原话）：「之前传送是没问题的，为什么你又修出问题了?」「你的对话中要求我点击确定，因为游戏在前台窗口，我基本看不到，加一个右下角提示。」

- 复检结论（**不是 v28 的 40px 门禁修坏的**）：

  1. 06:01 那次「融冬飞瀑·简易节点」失败的日志跑的是**改动前**的 tp_goto（temp/bak_tp_goto_latest.py，05:39 版），旧 `_anchor` 直接抓了预测点 166.5px 外的 `boss_e` 去点，照样失败 → 说明该点在旧逻辑下也传不了。

  2. 真正的差异不在锚点，在**视口档位**：旧链路 `TP.do_teleport` 开图后会 `tp_map.reset_to_rank(hwnd, ZOOM_RANK_DEFAULT-3)` 主动下滚 3 档再扫图；新的 `tp_goto.goto` 走 `mapsafe.ensure_map`，停在默认第 11 档。

  3. 实测默认第 11 档整幅画面**根本没画出 t5 传送点图标**（temp 诊断：t5 全屏最高分 0.538 < `tp_map.SCORE_MIN` 0.62），同时视野窄、远目标直接落在屏幕外（diag7：融冬飞瀑预测屏 (864,-38)，inside=False）→ 于是「扫不到图标 / 目标不在视野」双双成立，表现出来就是「以前能传，现在传不了」。

  4. v28 的门禁没有让情况变坏，它只是把旧版的「点空/点错图标白耗一轮」变成本次日志里的「明确拒点 far:t5」。拒点是正确行为，缺的是缩档。

- 改了什么：

  1. `tp_goto.py` 新增 `ZOOM_STEPS = (2, 3, 4)`：每轮开图后先 `tp_map.reset_to_rank()` 缩档，第 1 轮下压 2 格（第 9 档，实测 s≈1.046 —— 06:09「融冬湖·星脉节点」6.5px 成功就是这一档），失败逐轮压到 3、4 格放宽视野。

  2. 修 `tp_goto.goto` 元组误判：`mapsafe.ensure_map()` 返回 `(bool, zone)`，旧写法 `if not mapsafe.ensure_map(...)` 对元组恒为 False，开图失败会被当成功继续配准，白耗一轮。

  3. 新增 `toast.py`：屏幕右下角置顶提示条，`WS_EX_NOACTIVATE` 不抢游戏前台焦点，固定落在屏幕右下角（实测窗口 rect (1344,1080)-(1904,1184)，游戏客户区到 y=979，**完全不遮挡游戏画面**，不影响任何客户区截图配准）。用法 `python toast.py "文案" --sec 20`；代码内 `import toast; toast.notify("文案", sec=20)` 非阻塞。`sec=0` 常驻。

  4. 之后凡需要老板点「确定 / 授权 / 手动操作」的地方，除对话回复外必须同时弹右下角 toast —— 老板在游戏前台看不到对话。

- 影响文件：`tp_goto.py`、`toast.py`（新增）、`CHANGELOG.md`、`FEATURES.md`

- 证据：

  - 缩档有效性：06:09 融冬湖在第 9 档（s=1.046）inl=567、锚点 6.5px、点中传送按钮并落地 (3530,2104 h=343)；默认第 11 档 t5 最高分仅 0.538。

  - toast 实测：窗口 (1344,1080)-(1904,1184) 560x104 可见；弹出期间前台窗口仍为 `AzurPromilia`（未抢焦点）；截图 temp/shot_toast.png。

  - `python check_funcs.py` → OK / MISS 0。

- 回滚：`temp/bak_tp_goto_20261207_063125.py`（v28 版）；纯提示功能删 `toast.py` 即回滚。

- 关联规则：REQUIREMENTS 第 22 条（禁止固定 N 连按 ESC，落地收口走 aa_ui）、第 15 条（边界只认小地图红线）。

- 功能台账：F77（新增）、F78（新增）；F76 保留（40px 门禁继续生效，未回退）



## 2026-12-07 06:13 · v28 传送测试（单点打通；锚点补图标种类门禁）



- 类型：修复 + 验证记录

- 改了什么：

  - `tp_goto.py` 新增 `_kind_group(zone, name)`：真值表 `teleports` → `t5`，`boss_teleports` → `boss*`。

  - `tp_goto.py::_anchor(img, px, py, want)` 按组筛候选（同组为空才退回全候选），最近候选超 `ANCHOR_PX=40` 时返回 `far:<kind>`。

  - `goto` 遇到 `far:` 不再点击，直接 `continue` 重来。

- 为什么改（老板原话依据）：老板「做个传送测试」。06:01 首测即暴露 `_anchor` 把预测点 166px 外的 `boss_e` 当最近锚点点击，点出无效面板后 `goto` 返回 None——旧逻辑既不看图标种类也没有距离门禁。

- 影响文件：`tp_goto.py`（备份 `temp/bak_tp_goto_20261207_060327.py`、`temp/bak_tp_goto_latest.py`）

- 证据（ON WIN，hwnd=4787748，客户区 1600×900 @屏幕(78,71)，游戏 PID 37808）：

  - 修复前：06:01:51 目标屏 (814,422)、锚点 (702,545)、`kind=boss_e`、偏差 166.5px → 无传送按钮、返回 None、耗时 13.9s（`temp/tp_test_20261207_060151.log`）

  - 修复后同档位：两轮均 `far:t5` 166.2/166.5px 拒点，无副作用（`temp/tp_test_20261207_060425.log`）

  - 档位实测：默认档 `s=1.483` 时整幅画面无 t5 图标（t5 全尺度最高 0.538 < `SCORE_MIN=0.62`）；滚轮下压 2 档到 `s=1.046` 后 t5 出现（0.71 @ (925,357)）

  - **成功案例**：06:09 `goto("fls","融冬湖·星脉节点")` 第 1 次锚点 (798,469) 偏差 6.5px → 点传送按钮 → 落地 `(3530,2104 h=343)`，与真值落点一致；落地后面板态读不到坐标，`to_world()` 判 menu 按 1 次 ESC 回 world，AP 复现 `已定位 x=3530.0 y=2104.0`（`temp/tp_test2_20261207_060858.log`）

  - 未通过案例：`融冬飞瀑·简易节点` 同档位预测 (864,-38) 在视野上边界外（`temp/diag7.txt`，sift inl=1022 s=1.046），goto 两轮 `far:t5` 399.7px 正确拒点，最终 `to_world()` 回 world，无副作用

  - 配准核验：同帧 `融冬湖` 预测 (924,362) vs 实际 t5 (925,357) 差 5.8px；16 个真值点 `map_to_px` 与 `px` 字段全部 0.0px 差（`temp/diag6.txt`）

- 回滚：`temp/bak_tp_goto_20261207_060327.py` 覆盖回 `tp_goto.py`

- 关联规则：第 22 条

- 功能台账：F76（新增）



---



## 2026-12-07 06:00 · v27 实机验证（world / menu / bigmap 三态与两条收口路径全通过）



- 类型：验证记录（通过）

- 改了什么：无代码改动，只跑实测。新增五个一次性脚本：`temp/live_probe.py`（实机连续 probe）、

  `temp/live_scene_test.py`（M 开/关大地图）、`temp/live_menu_test.py`（ESC 进出主页面）、

  `temp/live_layer_test.py`（`escape_layer()` / `to_world()`）、`temp/ap_recover.py`（AP 定位观察）。

  按键一律单次、每次按键前后都重新 `probe()`，不出现连续盲按。

- 为什么做：接老板「测试开始」；上一轮 v27 只有离线回放，`probe()` 在前台游戏帧上的实时判定未验。

- 影响文件：无（仅新增 `temp/` 下脚本）

- 证据（ON WIN，窗口 hwnd=4787748，客户区 1600×900 @屏幕(78,71)，游戏 PID 37808）：

  - 世界：`live_probe.py` 连采 3 帧全部 `scene=world`；world-hud .964/.960/.961、world-chat-hud .958/.969/.957、

    world-esc .939/.939/.940、world-menu .923/.923/.924 —— 与离线回放分数一致（偏差 ≤.01）

  - 大地图：按 1 次 `M` → `scene=bigmap`，adventure-title .921（阈 .90）、world-map-button .946（阈 .80）、

    world-esc 仅 .28、world-hud .416；`bigmap_open()=True`。再按 1 次 `M` → `scene=world`，`bigmap_open()=False`

  - 主页面：按 1 次 `ESC` → `scene=menu`，menu-home .980 / menu-mail .959 / menu-party .958 / world-hud .438；

    `bigmap_open()=None`（不冒认，符合设计）。再按 1 次 `ESC` → `scene=world`

  - `escape_layer()`：menu 态下返回 `esc`，退 1 层后 `scene=world`（.89）

  - `to_world()`：menu 态下 `tries=3`，第 1 次判 menu 按 ESC，第 2 次判 world 停手，返回 `(True, 'world', probe)`

  - 鲁棒性观察：05:52 那一帧 world-hud 掉到 .755（阈 .80，未命中），但 world-chat-hud .971 + world-menu .926

    仍判定 `world` —— 世界判定不是单模板硬依赖，允许 world-hud 抖动

  - `check_funcs.py`：实机验证后重跑仍 `OK 53 / MISS 0`

- 同场顺带确认（非本次改动引入，仅留档）：APbetterMap v1.7.9（PID 66316）在「弗利斯城邦」长期

  `state=搜索中 / 正在校准小地图`，`logs\bsm.log` 05:45 起持续「宽范围搜索 最佳比例 1.50，分数 0.65」，

  期间偶发「小地图校准 1600x900 hough -> 中心(120,103) 半径77」。该现象早于本轮所有按键操作（05:45 已在），

  与界面识别改动无关，属瓦片匹配分数不足的既有问题。

- 回滚：不适用（无代码改动）

- 关联规则：第 22 条（界面按键必须先识别再按）

- 功能台账：F73 / F74 / F75 由"未验证"转为"实机验证通过（三态 + 收口）"

- 仍未验（不许当已完成）：

  1. **panel 分支**：需打开传送面板样本，本轮未采集，`PANEL_TAGS` 的真实命中分数未知

  2. **unknown 分支**：无可靠样本，`unknown='esc'` 兜底路径未跑过

  3. **调用点集成**：`tp_goto` 落地 `to_world()`、`tp_map` `bigmap_open()`、`mapsafe` `escape_layer()`

     都只在函数级验证，尚未在一次真实传送链路里跑通（需老板授权单点传送）



---



## 2026-12-07 05:45 · v27 界面收口改"先认界面再按键"（抄 AzurAssistant 模板，替掉盲连按 ESC）



- 类型：修复 / 口径反转（老板：「多抄 AzurAssistant 的代码，本身我们这个就是抄 AzurAssistant 的，只是你好像忘记了」）

- 改了什么：

  1. 新增 `aa_ui.py`（427 行）：直接从本地 `J:\GAL\AzurAssistant\assets` 读模板与判据——

     `daily/recognition.json`（主页面 `menu-home/menu-mail/menu-party` 等）、`daily/world-ocr.json`（world-esc ≥0.72）、

     `realtime/manifest.json`（`world-menu/world-hud/world-chat-hud`）、`navigation/recognition.json`

     （`adventure-title`、`world-map-button`、`teleport-button` 等），共 128 项模板。

     实际帧先等比 letterbox 归一到 AA 参考分辨率 1920×1080，再套 AA 原始 ROI/阈值/通道，

     走 `cv2.matchTemplate(TM_CCOEFF_NORMED)`；对外接口 `probe()`（返回 menu/bigmap/world/panel/unknown）、

     `to_world()`、`escape_layer()`、`bigmap_open()`。

  2. `tp_goto.py`：落地读不到坐标时，原来固定连按 4 次 ESC → 改 `aa_ui.to_world()`（每按一次前重认，world 就停手）；

     点图标后无传送按钮时的"ESC 两次硬清场" → 改 `aa_ui.escape_layer()`（认不出/已是世界就不按）。

  3. `mapsafe.py::ensure_map` 每三轮的盲按 ESC → 改 `aa_ui.escape_layer()`。

  4. `fly_sweep.py::clear_ui_block` 每轮盲按 ESC → 改 `aa_ui.escape_layer()`（`aa_ui` 用函数内 import，避免循环依赖）。

  5. `tp_map.py`：`map_open_now()` 截图后先问 `aa_ui.bigmap_open(img)`（只采信肯定命中，None 仍走原图标计数）；

     `close_map()` 兜底把"无条件 ESC + ESC"改成"按一下→重新判图还开着→才按第二下"。

  6. `tp_ring6.py`：三处清浮层的盲按 ESC（拖不动、拖不动重开图、点不开节点）改 `aa_ui.escape_layer()`。

- 为什么改（老板原话依据）：2026-12-07 05:12 试飞实锤，固定连按 4 次 ESC 第 1 下收掉真面板、第 2~4 下把游戏从世界

  推进主页面，小地图 HUD 消失 → AP `state=小地图不可见 / x,y=null / LOST`；老板指出"应该是认出主界面，按 ESC 退出，

  认不出会再出问题的"，并要求直接复用 AzurAssistant 的识别代码与数据（本项目本就源自 AA）。

- 影响文件：`aa_ui.py`（新增）、`tp_goto.py`、`mapsafe.py`、`tp_map.py`、`tp_ring6.py`、`fly_sweep.py`

- 证据（离线实测，1600×900 → letterbox 1920×1080，`temp/aa_selfcheck.py`，MISS 0）：

  - 世界 `temp/s2_1_world.png`：world-esc .94 / world-menu .93 / world-hud .96 / world-chat-hud .97 → `world`

  - 大地图 `temp/s2_2_bigmap.png`：adventure-title .92（阈 .90）/ world-map-button .95（阈 .80），world-esc 仅 .28 → `bigmap`

  - 主页面 `temp/s2_4_menu.png`：menu-home .98 / menu-mail .96 / menu-party .96，world-map-button 仅 .38 → `menu`

  - 回世界 `temp/s2_3_world_M.png`、`temp/s2_5_world_esc.png`：world 三件套 0.93~0.97 → `world`

  - `bigmap_open()`：s2_1/s2_3/s2_5=False、s2_2=True、s2_4=None（菜单不冒认，交回原图标计数）

  - 静态：`python -m py_compile` 六个文件全过；`python -c "import tp_goto, mapsafe, tp_map, tp_ring6, aa_ui"` OK

  - 反例留档：`temp/st_2_bigmap.png`、`temp/st_4_menu.png` 文件名误导，实测仍是世界画面，已排除出样本集

- 回滚：`tp_goto.py.bak_20261207_0535`、`mapsafe.py.bak_20261207_0535`、`tp_map.py.bak_20261207_0535`；

  `tp_ring6.py` / `fly_sweep.py` 本次改动均带 `v24`/`v27` 注释，可直接按注释段还原；`aa_ui.py` 为新增，删掉即回退。

- 关联规则（REQUIREMENTS 条号）：**第 22 条新增**（界面按键必须先识别再按，禁止盲连按 ESC）

- 功能台账：F73 / F74 / F75 新增；X07 作废（固定 N 连按 ESC 收面板）

- 遗留待办：

  1. **未上真机验证**：本机未开游戏，全部结论来自离线截图回放；老板授权试飞后需现场再确认一次

     `probe()` 在前台游戏帧上的实时判定（尤其 panel/unknown 分支）。

  2. `tp_goto` 锚点误选 `boss_e` 的问题（v26 试飞遗留）本次未动，仍待按点名做图标过滤。



---



## 2026-12-07 05:12 · v26 边境试飞（**未完成 · 现场受阻记录**）



- 类型：验证记录（未通过，不写"已完成"）

- 改了什么：无代码改动；仅新增临时试飞脚本（不入正式链路、不改 `run()`）

- 目的：验证门禁移除后 `run()` 链路不再打断 APbetterMap，并在 4 个贴边传送点各拉网 2 段（每段 300m、换道 150m）

- 试飞点位（`map_bound` 实测离官方红线距离）：融冬飞瀑·简易节点 51.4m、丰饶谷地·简易节点 55.4m、壬阳关·简易节点 67.7m、花林幽境·简易节点 68.0m

- 结果：**第 1 点「融冬飞瀑·简易节点」传送阶段即失败，全程未起飞，0 段完成**

  - 传送脚本锚点误判：`[goto] 第2次 目标屏(800,478) s=1.482 锚点(796,476) kind=boss_e 偏差5.1px` → 点传送按钮 (1394,835) → `落地读不到坐标（疑似面板遮挡）→ ESC 收面板重读`

  - ESC 连按 4 次仍无定位；05:00–05:04 `ap_state` 持续 `state=小地图不可见`、`x/y=null`、`ap_vision=LOST`

  - 前台事实：`GetForegroundWindow=0x490E24 AzurPromilia`，visible=1、iconic=0、客户区 1600×900，游戏在前台正常渲染（连续两帧差均值 46.0）

  - 画面上 HUD 齐全（顶部状态栏/底部导航/左右功能键），但**左上/右上均无圆形小地图罗盘**；截图：`temp/diag_screen.png`、`temp/diag_b1.png`、`temp/diag_b2.png`、`temp/diag_click.png`

  - 已尝试恢复且无效：activate 保持前台轮询 30s、单次 ESC、客户区点击 (800,780)、M 开大地图后 ESC 关闭、`M` 确认角色仍在场景内（大地图可正常打开）

- 为什么没继续：老板 05:05 决定「先不试飞，只把门禁改动收口，试飞另约时间」

- 影响文件：无（`fly_sweep.py` / `apm_clear_sweep.py` 本轮未再改动）

- 证据：`temp/trial_p1.log`、`temp/trial_border_20261207_045947.json`；试飞脚本 `temp/trial_border.py`（项目内），体检脚本 `temp/border_diag.py`

- 回滚：不涉及

- 关联规则：REQUIREMENTS 第二十条口径**不受影响**（门禁退役结论仍成立：本次失败发生在传送阶段，从未进入 `run()` 开扫流程，与门禁无关）

- 功能台账：无变化（F72 不变）

- 遗留待办：

  1. 现场恢复小地图 HUD 后重跑试飞（AP 读不到小地图 = 整条扫图链路不可用，与门禁改动无关）

  2. `tp_goto` 锚点选择疑似误选 `boss_e` 图标而非「简易节点」图标，需按点名做图标过滤/二次校验

  3. 试飞前加前置校验：`ap_state().state != "已定位"` 就**不传送**，直接报错退出，避免 ESC 连按把现场搞乱



---



## 2026-12-07 05:10 · v26 扫图门禁退役（停AP→删png→起AP 整段移除，改只读自检）



- 类型：口径反转 / 功能删除

- 改了什么：

  1. `fly_sweep.run()` 里 `import apm_clear_sweep` + `apm_clear_sweep.gate(logger=log)` 整段删除，

     连同「gate 重启 AP 后重新激活窗口并重读 p0」的分支一并删除；开扫前不再有任何清理动作。

  2. 新增只读探针 `_sweep_day_probe(region="fls")`（`fly_sweep.py` L1045），只读

     `/api/sweep?region=` 的 `day` / `area_fraction`，返回 `(day, area_fraction)`。

  3. `run()` 开扫前改为打一行自检日志：

     `扫图日自检：AP day=2026-12-07 今日已扫 x.x%（跨日由 AP 自行清空，本脚本不再干预）`；

     读取异常只记 `扫图日自检：读取失败 ...（不影响开扫）`，不中止。

  4. `apm_clear_sweep.py` 降级为手动工具（`--dry` 只读体检），不再被 `run()` 自动调用。

- 为什么改（老板原话依据）：老板 2026-12-07 04:4x 指出「新版本好像已经内置了这个（每天 4 点强制清空扫图数据）」，

  并拍板「门禁去掉」。核查证实 APbetterMap v1.7.9 前端 `_internal/bsm/web/index.html` L433 明示

  「每天 04:00（北京时间）清空」，实测 `user.json` 的 `explore_day`/`sweep.day` 均随扫图日翻篇，

  `catches` 按 `day` 过滤 → 旧门禁在 v1.7.9 上既失效又要打断 AP。

- 影响文件：`fly_sweep.py`（门禁段替换 + 新增探针）、`REQUIREMENTS.md`（第 10–12 条重写）、

  `FEATURES.md`（F20/F21 标被取代、新增 F72、新增 X06）、本文件

- 证据：

  - `/api/sweep?region=fls` 实测字段 `day/area_fraction/stats/catches/catch_summary/can_undo_clear/uncovered/version`，

    **无 `strokes` 字段** → 旧 gate 的 `d.get("strokes") or []` 恒为空，清 strokes 为空操作。

  - 磁盘 `data/explored/fls.png` mtime 12/7 02:16:46，512×512 非黑 13.28%；

    同时刻 `/api/explore?region=fls` 为 512×512 RGBA 有效像素 6.11%，两者不一致 → 渲染不读 png。

  - `python -m py_compile fly_sweep.py apm_clear_sweep.py map_bound.py` → exit 0。

  - `python check_funcs.py` → OK 51 / MISS 0（新增 F72 锚点已命中）。

- 回滚：`fly_sweep.py.bak_20261207_045316`（改动前完整副本），直接覆盖回 `fly_sweep.py` 即恢复旧门禁；

  `apm_clear_sweep.py` 本轮未改动。

- 关联规则（REQUIREMENTS 条号）：第 10 / 11 / 12 条（旧口径作废，见 FEATURES X06）

- 功能台账：F72（新增：扫图日只读自检）；F20、F21 标被取代；X06（旧门禁整套作废）



## 2026-12-07 04:05 · 红线不可见时的兜底判界换真值（outline → 官方红线距离场），outline 兜底作废



- 类型：口径反转

- 改了什么：

  - 新增 `fly_sweep.py::bound_dist_any(pt)`：统一返回 `(dist_m, src)`，先取 `self.mb_probe(pt)` 的官方红线距离场（有符号、全域 1024 格），拿不到才退回 `self.poly` 的 `edge_dist()` outline，并标注 `src="map"|"outline"`。

  - **四处 UNSEEN（红线看不清）分支全部改走此接口**：`_at_boundary()`、`ui_guard()`、`stall_guard()`、`advance()` ②段。

  - 阈值分档：`src=="map"` 用 `MAP_HARD_M=45m`；`src=="outline"` 退回旧值（`max(BOUND_STOP*2,24)=24m` / `BOUND_STOP*2.5=30m`）。**阈值本身一个都没改**，只换真值源。

  - **abs 口径（关键）**：`_at_boundary` / `ui_guard` / `stall_guard` 三处用 `abs(dist) < lim`，只有"贴身"才判卡界；界外远距**不**在此判，避免改变"飞出很远不触发传送"的原有行为。第四处 `advance()` 卡死分支（`_bd3 < lim`）**故意不带 abs**：那里语义是"卡住时是否被边界挡的"，界外也算，且上游已有 `not _mb_far` 挡掉界外远距。实测：界外 `(7004,2264) dist=-168m` → `_at_boundary=False`；贴死 `(4104,1384) dist=2.4m` → `_at_boundary=True`。

  - `advance()` 兜底段拆档：`_bd<0` → "已飞出红线 N m（不再向外飞）"；`_bd<_lim` → "红线贴边 N m"。旧代码会把"界外 100m"也写成"贴边/距界 -100m"。

  - 删除已无用的局部变量 `_far`（`MAP_OUTFAR_M`/`BOUND_OUT_MAX` 在该分支不再参与判断）。

  - `map_bound.py` 与 `fly_sweep.py` 顶部注释同步为 v25 真值口径（口径说明，无行为差异）。

- 为什么改（老板原话依据）：老板 2026-12-07 原话——"根据这一版的红线，改进原本的红线判定，原本的红线和真实的有差距"。上一轮已把边界真值换成 AP v1.7.9 官方 `game_boundary.json`（677 点），但**兜底路径还在用区块划分线 outline**，等于换源只换了一半。

- 影响文件：`fly_sweep.py`、`map_bound.py`（仅注释）、`FEATURES.md`、`CHANGELOG.md`

- 证据：

  - **outline 与官方红线差多远**：`region-exploration-data.js` 的 fls 4 个小区块共 181 条划分线顶点，对官方 677 点环中位偏差 **321.8m**，90% 顶点 >100m，仅 1% 落在 30m 内。用 24m 阈值判贴边 = 把区块线当城墙。

  - **历史撞界样本回放（25 条 `boundary_hits.json`）**：旧 outline 兜底判贴界 **1/25（召回 4%）**；新官方兜底判贴界 **22/25（88%）**。翻转 21 条，无一是"旧判新放"（`only_old=0`）。典型：`(4790,4776)` 旧 outline=433.3m 放行 → 官方=33.3m 真在硬停带内；`(2302,1530)` 旧 510.7m 放行 → 官方 4.2m 已贴死。

  - **真实边界 412 帧回放**（`_collect/collide_1206_042733/frames.jsonl`，官方真值 17.8~157.4m）：其中 83 帧（20.1%）真值已进入 45m 硬停带，旧 outline 兜底召回 **0 帧（0%）**，新官方兜底召回 **83/83（100%）**。

  - **全域 1629 已扫格 + 15 死亡点**：真值 ≤45m 的 721 格，旧兜底召回 **1.9%（14 格）**、新兜底 **100%**；真值 >45m 的 923 格，旧兜底误报 21 格（2.3%）、新兜底误报 **0 格**。

  - **图证**：`output/红线判定改进_新旧兜底对比_20261207.png`（官方 677 点环 + 25 个历史撞界点分色：绿＝新判旧放、黄＝都判、品红＝只旧判（本次为 0）、灰＝都放行）。

  - 语法：`python -m py_compile fly_sweep.py map_bound.py` 通过。

- 回滚：用 `fly_sweep.py.bak_20261207_035115`（本次改动**之前**的状态）覆盖回 `fly_sweep.py`，即回到 outline 兜底口径；`map_bound.py` 同步用 `map_bound.py.bak_20261207_035115` 覆盖回（本次两文件只改了注释与兜底路径，`map_bound.py` 无行为差异）。改后状态另存 `fly_sweep.py.bak_20261207_040338` / `map_bound.py.bak_20261207_040338`。

- 关联规则：REQUIREMENTS 第 5 条（现役边界真值＝官方 `game_boundary.json`，旧手绘与区块 outline 均不作判界真值）、"变更留痕"、"改前备份"。

- 功能台账：F69 / F70 / F71（新增）、X05（作废：outline 24m/30m 兜底判贴边）



---



## 2026-12-07 03:33 · AP 桌面端边界红线（官方边界烤入底图瓦片，红线须宽于米白线才可见）



- 类型：功能新增

- 改了什么：

  - 新增 `redline_tiles_official.py`：读 `_internal/assets/game_boundary.json` 的 `fls.outer`（677 点），把官方环 ×2 到 8192 世界口径，PIL 在整幅 8192 蒙版上先画黑描边再画红线，逐瓦片叠加到 `maps/tiles/fls`。支持 `--check` / `--apply`，落盘前自动备份瓦片、写后做纯红/纯蓝自检与 62 点几何自洽抽样。

  - **线宽口径（本条关键）**：`LINE_BLACK=112`、`LINE_RED=88`（世界坐标像素），红线 BGR `(32,32,255)`。原设 48/28 实测**完全看不见**。

  - 桌面窗口显示走 `maps/cache/fls_*` 预拼缓存，改瓦片后必须停 AP → 删 `maps/cache/fls*` → 起 AP 才会重拼。

- 为什么改（老板原话依据）：老板要"先把 AP 的边界颜色改了"，让新版官方边界在 AP 界面上以红线显示、便于肉眼查看；判界仍以已换源的官方边界距离场为准，本次只改显示，不动任何判界阈值。

- 影响文件：`redline_tiles_official.py`（新增）、`maps/tiles/fls/*.png`（212 张重画）、`maps/cache/fls_*`（已清并重建）、`FEATURES.md`

- 证据：

  - **前端改色无效已排除**：`_internal/bsm/web/index.html` 第 296 行外环色 `rgba(255,244,218,.85)` 虽已改红并备份 `index.html.bak_20261207_031333`，但 PC 主窗口是 tkinter+PIL 自绘（加载 `_tkinter.pyd`/`tk86t.dll`/`PIL._imagingtk`，无 WebView2/Qt），改前端对桌面窗口无作用；且 exe 内搜不到该色值与 `drawRegions`。

  - **28px 红线被米白线整段盖住**：AP 自己在同一几何位置再画一条 `#f5e7d0` 米白 outer 线，实测窗口宽 2.0~2.8px ≈ 世界 27~37px；SIFT 把 cache 红环（1024 口径）投影回窗口得 863 inliers，红环 13027 个像素落在窗口内，但该位置窗口中位色为 `#f5e7d0`、强红像素 **0**。

  - **加宽到 88/112 后可见**：同法复核改前/改后窗口截图，强红像素 **73 → 9441**、偏红 4144 → 16008；红环位置抽样 23508 像素中位色 **BGR(32,32,253)**、偏红占 57.7%（其余为覆盖其上的米白中心）；视觉复核确认"有一条沿陆地边缘走的红色边界线，连续且肉眼清晰可见"。

  - 瓦片自检：`纯红像素 2938397，纯蓝像素 0`；几何自洽 `抽样 62 点中 62 点 ±20px 命中红线（100%）`；核对图 `output/红线瓦片_官方边界_20261207_032737.jpg`。cache 重建后 `fls_z7_d8.png` 强红占比 1.28%、`fls_z7_d2.png` 1.41%（改前抽样 0.000%）。

- 回滚：停 AP → 用 `maps/tiles/fls_bak_20261207_032737` 覆盖回 `maps/tiles/fls` → 删 `maps/cache/fls*` → 起 AP。前端改动回滚：用 `index.html.bak_20261207_031333` 覆盖回 `_internal/bsm/web/index.html`。脚本备份 `redline_tiles_official.py.bak_20261207_032737`。

- 关联规则：REQUIREMENTS 第 5 条（现役边界真值＝官方 `game_boundary.json`）、"不改客户端"、"账户安全/操作安全"、"变更留痕"。

- 功能台账：F18（新增）

---



## 2026-12-07 03:12 · 校正 F31/F32 功能锚点（既有欠账，非本次引入）



- 类型：文档（台账校正）

- 改了什么：`FEATURES.md` 中 F31、F32 的锚点由旧日志文本改为现行文本。

  - F31：`fly_sweep.py::↗ MAP红线提前绕行` → `↪ 红线预警（本段推进` + `WARN_KEEP_FLY`

  - F32：`fly_sweep.py::⛔ MAP红线判界` → `⛔ 到达地图边界，本段推进` + `MAP 红线判界：%s（距红线`

- 为什么改：跑 `check_funcs.py` 报 MISS 2（F31/F32）。查明是 v23「进不了边界可以，但飞行不能停」把"提前绕行→掉头"改成"红线预警→沿边续飞"时**改了日志措辞但没同步锚点**，属历史欠账，与 2026-12-07 03:07 的边界换源改动无关（本次未触碰 `fly_sweep.py`）。

- 影响文件：`FEATURES.md`

- 证据：校正前 `结果：OK 45 / MISS 2`、退出码 1；校正后 `结果：OK 47 / MISS 0`、退出码 0。现行文本实测存在：`fly_sweep.py` 4751 行 `↪ 红线预警（本段推进 %.0fm）…沿边界切线继续飞`、4767 行 `⛔ 到达地图边界，本段推进 %.0fm 后收手`、1896 行 `MAP 红线判界：%s（距红线 %+.0fm）`。

- 回滚：把锚点文本改回旧值即可（不改代码，无行为影响）。

- 关联规则：REQUIREMENTS「变更留痕」「MISS 即禁止试飞」。

- 功能台账：F31、F32（仅锚点校正，功能未变）。



---



## 2026-12-07 03:07 · 边界真值换源：官方边界烘焙 + 中文路径读取修复（老板：把新版本的边界作出红线吧，这个准确）



- 类型：修复 / 口径反转 / 功能新增

- 改了什么：

  1. **修**：`build_map_bound.py` 读瓦片原来用 `cv2.imread`，路径含中文（`蓝色星源扫图`）时全部返回 None。实测 `can't open/read file`，画布全黑 → 红线像素为 0 → 撞上 `红线像素过少` 门禁直接退出，重烘会静默失败并被误判成"瓦片没红线"。现改为 `imread_u()`（`np.fromfile` + `cv2.imdecode`），并配 `imwrite_u()` 写图同样兼容中文。瓦片读取失败时会显式打印张数。

  2. **新增** `--src boundary|tiles`，默认 `boundary`：直接读 AP v1.7.9 `_internal/assets/game_boundary.json`（来源"游戏内大地图红色边界线（录屏配准提取，2026-12-03）"）的 677 点外环做多边形栅格化，不再依赖烤进瓦片的像素。`--src tiles` 保留原手绘瓦片路径。

  3. **口径反转**：边界距离场真值来源由「手绘红线瓦片」改为「官方边界 json」。旧口径（从瓦片提纯红像素）降级为备用源。

  4. 烘焙前自动备份已有 `maps/map_bound_1024.npz`。

- 为什么改（老板原话依据）："修了，还有，然后把新版本的边界作出红线吧，这个准确"。

- 影响文件：`build_map_bound.py`（重写）、`maps/map_bound_1024.npz`（重新生成）

- 证据：

  - 坐标系一致性：`game_boundary.json` 的 `fls` 首点 `[7682,1378]` 与 `/api/regions?k=<TOK>&region=fls` 返回的 `outer` 首点**完全一致**，同一套 8192 map 空间；`cell=8`、`m_per_unit=0.30517578` 与旧场一致。

  - 新版场：环内面积 **38.1%**（旧手绘 37.0%），内部最远 579m（旧 581.1m），外部最远 -940m（旧 -1028.7m），量级吻合。

  - 两版差异：距离差 mean **+15.5m**、median +9.8m、p95 +81.7m —— 官方边界整体比手绘**更靠外**（手绘偏保守）；内外判定翻转格数 35606（**3.40%**）；|差|>45m 占 21.36%。

  - 线形比对：手绘红线像素采样 3931 点 ↔ 官方 677 点，最近距离平均 **25.7m**、中位 22.6m、p90 48.8m，96.0% 落在 60m 内 —— 两环比平行贴合、局部有偏移但不错乱。

  - 载入实测：`map_bound.MapBound()` 读新场 OK，`inside=38.1%`；AP 当前 `(5304,2264)` → `FREE 131.7m`（旧场 116.1m）；历史 tp2 落点 `(1036,674)` → `HARD -333.9m`（旧场 -312.9m，与当时日志 -312.9m 同量级）。

  - 核验图：`output\红线对比_手绘绿vs官方红_20261207.png`（底图为 v1.7.9 瓦片拼图，绿=手绘红线像素，红=官方 677 点环，黄点=AP 当前位置）。

- 回滚：`maps\map_bound_1024.npz.bak_20261207_030405`（旧手绘版）；脚本 `build_map_bound.py.bak_20261207_030405`；或直接 `python build_map_bound.py --src tiles` 重新烘手绘版。

- 关联规则：REQUIREMENTS「边界口径」；只走本地文件与 127.0.0.1:8765，未改客户端。

- 功能台账：F-WARN（MAP 红线判据）标"真值来源改为官方边界"；新增 F-BUILD-SRC（数据源可切换）。



---



## 2026-12-06 23:10 · v21 坐骑速度自适应（老板：飞行有速度判定，不同坐骑速度不一样）



- 类型：口径反转 / 功能新增

- 改了什么：

  1. **口径反转**：旧口径"飞行速度固定 `SPEED_HINT = 34 m/s`，推进/采样按固定秒数写死"**作废**（台账 X04）。

     新增 `cal_speed()`：AP `LIVE` 时按 W 飞一拍（`SPEED_SAMPLE_S=0.6s`），用位移 / 实测时长算真速，

     写进 `self._v_ms`；`speed()` 在有效期内返回实测值，否则退回 `SPEED_FALLBACK=34`。

  2. `hold_for(meters)`：按目标位移反算按键时长（夹 0.12~2.60s），把所有"飞一小步"从固定秒数改成固定距离。

  3. 全部换算点落地：`h_true()` 采样 `H_TRUE_TRY_M=10m`（原写死 0.7s）；`bound_slide()` 推进时长

     `meters*1.3/速度`、分段 `BOUND_SEG_M=6m`（原 0.35s）；自救试探 `ESC_PROBE_M=48m`（原 1.4s）；

     凸角回退 `BOUND_RETREAT_M=60m`（原 2.0s）；彩蛋对准 `dist_m/速度`；`advance()` 超时预算按实测速度。

  4. 慢/卡判定随速度：`spd < 速度×0.5` 判慢、`spd < max(3.5, 速度×0.10)` 判卡（原来固定 17 m/s、3.5 m/s，

     慢坐骑巡航速度本就低于 17，会被一路判"慢"直到误触发地形脱困）。

  5. 安全保护：AP 非 `LIVE` 不测；离红线 <`SPEED_CAL_SAFE_M=120m` 不测（测速本身要真飞一步）；

     测速后重读 `start`，不把测速位移算进本航段；`SPEED_CAL_TTL=900s` 过期自动重测（换坐骑即生效）。

- 为什么改（老板原话依据）：老板指出"飞行是有速度判定的，不同的坐骑速度不一样"。

  原脚本所有推进都假定 34 m/s：v20 首飞那次 `h_true(hold=0.7)` 在转向期就飞出去一大段、

  `bound_slide` 单次冲出 162m 把余量吃光，本质是"秒数固定、位移随坐骑漂"。换成快坐骑=贴边超冲撞线，

  换成慢坐骑=推不动被误判卡住，两种失配都不该由人来记参数。

- 影响文件：`fly_sweep.py`

- 证据：换算表（同目标位移下的实际飞行距离，v20 写死 34 → v21 按实测速度）

  | 坐骑速度 | v20 采样位移 | v21 采样位移 | v20 滑 25m 实飞 | v21 滑 25m 实飞 |

  |---|---|---|---|---|

  | 18 m/s | 12.6m | 10.0m | 22.1m | 32.5m |

  | 34 m/s | 23.8m | 10.0m | 41.8m | 32.5m |

  | 55 m/s | 38.5m | 10.0m | 67.7m | 32.5m |

  | 80 m/s | 56.0m | 10.0m | 98.4m | 32.5m |

  `python -m py_compile fly_sweep.py` 通过；`python check_funcs.py` → OK 41 / MISS 0。

  **未验证**：真实坐骑速度实测值（需下次试飞看日志"✔ 坐骑速度实测"行）。

- 回滚：`fly_sweep.py.bak_20261206_230247`

- 关联规则：REQUIREMENTS 第五节（判界权威）、第七节（日志口径）、第九节（实测才准写"已完成"）

- 功能台账：F59 / F60 / F61 / F62 / F63（新增），X04（作废）



---



## 2026-12-06 22:55 · v20 修"开图即判 MAP 丢"的误判口径（老板：AP 没丢、也没连不上）



- 类型：口径反转 / 修复

- 改了什么：

  1. **口径反转**：旧口径"`read_pos()` 返 None 就等于 MAP 丢了 / 连不上"**作废**。现按三态分类：

     `LIVE`（fix=True 已定位）/ `BLIND`（小地图被遮，坐标是最后一次真值，`t` 年龄 ≤ `VISION_STALE_S=6s`）/ `LOST`（map_ready=False 或真值过期）。

     新增 `_note_state()`、`ap_vision()`、`vision_wait()`，每次 `/api/state` 自动归类进 `VISION`。

  2. `read_pos(timeout, allow_stale=False)` 增 `allow_stale`：暂盲时可返回带 `stale` 标记的最后真值，`Pos` 增 `stale/age/state` 字段与 `fresh()` 方法；**默认行为不变**（只有 fix 才返回，不破坏既有 4819 行的调用语义）。

  3. `h_true()` 分清"AP 暂盲测不出"与"真被顶住没位移"：暂盲时置 `self._blind=True` 并明确打日志，不再静默返回 None。

  4. `turn_to()` 入口若已暂盲，先 `vision_wait(1.5s)` 等小地图回来再采样。

  5. `bound_slide()` 增 `blind_n` 计数：两条切线的"转向未到位（实测航向 无）"若来自暂盲，**不再判凸角/双红线夹缝**，改为等 AP 恢复后整段重试一次（`_retry` 上限 1），仍盲则本次滑行作废。

- 为什么改（老板原话依据）：老板指出"开 M 图 / 开图期间读不到 AP 坐标就误判 MAP 丢失 / 连不上"。实测排除了 AP 本体问题：进程 PID 37096 自 20:11 一直在跑，

  `127.0.0.1:8765` 带 token 访问 `/api/state` 稳定 200，关图后 `fix=True`、坐标 `(2140,2068) h=61`、`score≈0.84`。

  即"开图时读不到坐标"是**必然现象**（小地图被盖），不是故障。

- 影响文件：`fly_sweep.py`

- 证据：伪造 `/api/state` 单测 6 例——LIVE→`Pos(2140,2068) stale=False fresh=True`；BLIND→`allow_stale=True` 得 `stale=True age=2.0 fresh=False`、默认得 `None`；LOST→两种都 `None`。

  `python -m py_compile fly_sweep.py` 通过（returncode=0）。

- 回滚：`fly_sweep.py.bak_20261206_225242`

- 关联规则：REQUIREMENTS 第五节（判界权威）、第七节（日志口径：不许把暂盲说成丢失）

- 功能台账：F56 / F57 / F58（新增）



---



## 2026-12-06 22:48 · v19 脱困改走真值名册 + 沿边滑行（老板：普通点优先、BOSS 兜底、开图缩 3 档）



- 类型：功能新增 / 口径反转 / 修复

- 改了什么：

  1. **传送脱困改走真值名册直传**：`tp_teleport` 新增 `truth_points(zone)` + `teleport_by_name()`，从 `marks/tp_truth.json` 读可传送点，

     按当前 AP 坐标欧氏距离排序——**最近的普通传送点优先 → 4 个可传送 BOSS 兜底 → 金色强敌永不选**（无传送按钮，点开只是"标记点"面板）。

     `do_teleport()` 加 `by_name=True`，先走名册直传，名册全失败才退回模板扫描。`fly_sweep.tp_escape()` 改 `max_try=3, zone="fls", by_name=True`。

  2. **坐标域修正（关键坑）**：名册 `lng/lat` 与 AP `read_pos()` 的对应是 `x=lng、y=8192-lat`，不是直接比 `lat`。

     未换算时"最近点"会算成 1000m 外（花林幽境），换算后正确落在**护林员之家·简易节点 408m**——正是老板卡住的地方。

  3. **M 图开图下滚 3 档扩视野**：`do_teleport` 开图后 `tp_map.reset_to_rank(hwnd, ZOOM_RANK_DEFAULT-3)`（11→8 档）；

     `tp_map` 新增 `SCALES_WIDE=(0.40,0.46,0.52,0.60,0.70,0.80)`，缩小后图标像素变小，默认尺度 0 命中时按宽尺度补扫，扫不到再回默认档重扫。

  4. **撞界先沿边滑行，别停手**（`fly_sweep.bound_slide`，新增 `BOUND_SLIDE_COOL/MIN/M`）：`bound_gate` 里插入滑行分支——

     优先 MAP 给的安全方向，否则取朝内陆方向的 ±90° 切线，`turn_to()` 转过去推 25m，位移 ≥5m 就判"已绕行"并清零撞界计数；

     两条切线都推不动判凸角/双红线夹缝，直接朝内陆推出去。旧口径"撞界就 return 换目标"作废：换目标→回头→再撞同一条边界。

  5. **航向不再依赖 AP heading**：新增 `h_true()`（前后 `read_pos()` 真实位移反推）与 `turn_to()`（闭环转向 + 符号自适应），

     依据老板实测 AP heading 恒 296.1°、真实位移 146~162°，偏差约 140°。

  6. **方向封禁时效化**：`bound_blocked()` 由"永久封禁"改为 `BOUND_BLOCK_COOL=30s` 过期，`bound_note` 记录 `_ts`。

     旧永久封禁会让"绕出去再回来"的整片空域仍被判挡住，表现为到处被挡、原地卡死。

- 为什么改（老板原话依据）："我还是停在了边境线边上"＋"一边修正，一边试飞"；此前已确认"普通传送点优先、BOSS 兜底"（老板："嗯，可以"）；

  更早指出"附近有护林员之家能传送只是没锁定""按 M 后滚轮下缩 3 档扩大视野"。

- 影响文件：`tp_teleport.py`、`tp_map.py`、`fly_sweep.py`、`FEATURES.md`（新增 F50~F55）

- 证据：`py_compile` 四文件通过；`truth_points('fls')` 返回普通点 12 / BOSS 4；卡点 (2288,1644) 距离排序首项 = 护林员之家·简易节点 408m；

  `check_funcs.py` = **OK 33 / MISS 0**。试飞结果见下条追加。

- 回滚：`fly_sweep.py.bak_20261206_222227`、`tp_map.py.bak_20261206_222240`、`tp_teleport.py.bak_20261206_222240`、`tp_goto.py.bak_20261206_222240`

- 关联规则：第 5 条（边界不硬飞）、第 7 条（验证口径）

- 功能台账：F50~F55 新增



---



## 2026-12-06 22:10 · 四个文件定中文代称（老板不用记英文名）



- 类型：文档 / 易用性（无代码逻辑变更）

- 改了什么：老板只用四个中文代称指代四份维护文件，对照关系写进「长对话备忘录」第〇节称呼对照表：



  | 代称 | 文件 | 管什么 |

  |---|---|---|

  | 长对话备忘录 | `REQUIREMENTS.md` | 当前生效口径 |

  | 版本说明 | `CHANGELOG.md` | 历史流水（只追加） |

  | 产品日志 | `FEATURES.md` | 活功能台账 |

  | 简短日志 | `check_funcs.py` 的自检输出 | 机器校验结果 |



- 为什么改：老板原话"代码英文名字太长，我记不住"。代称是老板的索引，不是装饰。

- 防混：把「简短日志」与第七节的"运行日志口径"明确切开——前者是自检输出，后者是屏幕日志规则；混用等于口径丢失。

- 影响文件：`REQUIREMENTS.md`（标题代称、第〇节对照表 + 防混条款、0a~0d、3b）、`CHANGELOG.md`（本文件标题代称）、`FEATURES.md`（标题代称 + 新增 D 区 F40/F41）、`check_funcs.py`（docstring 对照说明 + 输出文案改中文代称）。

- 证据：跑 `python check_funcs.py`，首行输出"【简短日志】产品日志自检 —— 源文件 FEATURES.md"，结果 27 OK / 0 MISS。

- 回滚：本次只改文案与台账行，无删行；删除第〇节称呼对照表、还原 0a~0d 与 3b 原句即可。`fly_sweep.py` 未动。

- 关联规则：第〇节（文档维护铁律）、总则 3b

- 功能台账：F40（四文件分工 + 代称）、F41（锚点自检）



---



## 2026-12-06 22:00 · 制度建设：变更日志 + 功能台账 + 锚点自检



- 类型：文档 / 防覆盖机制

- 改了什么：

  - 新建本文件 `CHANGELOG.md`（只追加变更史，倒序）；

  - 新建 `FEATURES.md`（功能台账：每个生效功能一行，带代码锚点与阈值，状态只允许 生效/作废/被取代）；

  - 新建 `check_funcs.py`（把台账锚点变成机器检查，跑一次就能发现"老功能被改没了"）；

  - `REQUIREMENTS.md` 顶部加「文档维护铁律」。

- 为什么改：老板原话——"怕你长文太差，改着改着，忘记了，后面更新把前面版本好的内容覆盖之类"。

  长文档靠记忆不可靠，所以拆成三层：口径（REQUIREMENTS，手写规则）+ 史实（本文件，只追加）+ 台账（FEATURES + 脚本，可机器校验）。

- 影响文件：`CHANGELOG.md`（新）、`FEATURES.md`（新）、`check_funcs.py`（新）、`REQUIREMENTS.md`（加铁律 + 变更史条目）

- 证据：`python check_funcs.py` 全项 OK（见执行输出）；本文件与台账均已落盘。

- 回滚：删除三个新文件即可，未改任何 `.py` 代码逻辑。

- 关联规则：总则新增 3b，见 `REQUIREMENTS.md`

- 功能台账：F40（文档机制）



---



## 2026-12-06 21:45 · v18.1 日志精简 + 边界口径修订



- 类型：功能新增（日志）+ 口径反转

- 改了什么：

  - 新增「七、日志口径」第 22~25 条：一行一事、稳态不打、同类事件节流折叠、启动横幅每模块 1 行；

  - `fly_sweep.py` 新增 `_dlog(key,msg,gap)` 节流器；`↗ MAP红线提前绕行` 2s 节流、`⛔ MAP红线判界` 5s 节流，重复折叠成 `×N`；

  - 修掉"同处绕行超过 `MAP_WARN_MAX_LOOP` 后计数清零 → 下一 tick 又从第 1 次重刷"的刷屏死循环：改为只提示一次并保持计数，离开该处（>60m）时补一行 `↩ 离开该处红线段：共绕行 ×N`；

  - 启动横幅两处 MAP 判据行各压成 1 行短句。

  - **口径修订**：第 4 条重写，删掉"边界唯一权威来源＝小地图红线"的旧表述，改为指向第 5、7 条（一级 MAP 红线距离场 / 二级 小地图红线）。

- 为什么改：老板澄清"MAP 已重度参与边界检定，之前说 MAP 不参与判界的话作废"；日志要求"简短、别刷屏"。

- 影响文件：`fly_sweep.py`、`REQUIREMENTS.md`

- 证据：`py_compile` 四文件通过；节流行为离线表驱动实测（见 `output\v18_MAP红线判界_交付_20261206.md` 补充节）。

- 回滚：`fly_sweep.py.bak_20261206_2130_logslim`

- 关联规则：第 4、22~25 条

- 功能台账：F30~F34



---



## 2026-12-06 20:50 · v18 MAP 红线判界上线（口径反转）



- 类型：功能新增 + 口径反转（**推翻旧第 5 条"MAP 不参与判界"**）

- 改了什么：

  - 第 5 条重写：MAP 红线图层为**一级几何判据**；第 6 条加第 ④ 职责；第 7 条优先级改为 MAP → 小地图 → M 大图；

  - 新增 `map_bound.py`：`maps/tiles/fls` 1024 张瓦片拼图 → 红线掩膜 → 闭运算 → flood fill 内部 → 有符号距离场，

    落盘 `maps/map_bound_1024.npz`（1024 格，`cell=8`，1 map 单位 = 2500/8192 = 0.30518m，环内 37.0%，内部最远 581m）；

  - `fly_sweep.py` 接线：`mb_lazy / mb_probe / mb_state / bound_decide`；`advance()` 每 0.5s 判 HARD_STOP / WARN_AWAY；

    `reach()` 位移封顶；`_bound_dist()` MAP 优先、outline 兜底；`bound_self_rescue()` 用 MAP 梯度朝内陆；

    `stall_guard()` 用"MAP 距红线是否仍 >110m"区分真贴界与普通地形卡死；新增 `--no-map` 与启动横幅。

- 为什么改：老板已把手绘真实边界外环绘进 APbetterMap 红线瓦片，该层是静态真值几何，全域无盲区、不吃视野、不受菜单帧干扰。

- 影响文件：`fly_sweep.py`、`tp_ring.py`、`map_bound.py`（新）、`maps/map_bound_1024.npz`（新）

- 证据：14 个历史撞界点全部被 MAP 判为 HARD_STOP/WARN（旧小地图曾多个漏判）；400 条 600m 闭环模拟飞出红环 0 次，

  全程最小距红线 43.7m，无守卫对照组穿出红环 10.9m。

- 回滚：`fly_sweep.py.bak_20261206_2050_mapedge`、`tp_ring.py.bak_20261206_2050_mapedge`

- 关联规则：第 5、6、7、7a、7b 条

- 功能台账：F01~F10



---



## 2026-12-06 08:12 · v17 红线颜色比值判据



- 类型：修复（判据重建）

- 改了什么：`minimap_bound.py` 新增 `red_mask_v17()` + `_arc_filter()`（单段跨度 ≤40°、径向厚度 ≤12px），`measure()` 改调 v17。

  判据改为比值 `(r-g)/r >= 0.34`、`(r-b)/r >= 0.28`。

- 为什么改：v16 用绝对差 `r-g>=45`，把橙黄地表 `(201,153,84)`、玩家箭头 `(255,213,91)`、亮黄沙地 `(230,190,110)` 全判成红色，

  真红线 `(166,95,80)` 反而没区分度；同帧 v16 命中 38.5% 环内像素、聚成 `span=264°` 假弧、方位错 100°+。

  实测：同帧掩膜从 8428px 降到 413px，5 帧稳定、单帧 8~23ms。

- 影响文件：`minimap_bound.py`

- 证据：比值判据下真红线 0.428 保留、橙黄地表 0.239 剔除；ROI 红像素 9325 → 685；蓝海/绿山/雪山三地貌均不误命中。

- 回滚：`minimap_bound.py.bak_v17_20261206_081236`

- 关联规则：第 21 条

- 功能台账：F11~F16；X01（red_mask_v16）标作废



---



## 2026-12-06 08:05 · 每日清扫图记录门禁（B 方案落地）



- 类型：功能新增

- 改了什么：`apm_clear_sweep.py` `gate()` 重写：04:00 后首次开扫无条件停 AP → 备份 → 删 `data/explored/*.png` → 起 AP → 等就绪 → 清 strokes → 复验；

  备份落 `data\explored_bak\<时间戳>\`（保留 7 份）；token 每次现读；失败返回 `ok=False` 且不写当天状态（下次重试）。

  `fly_sweep.py` `run()` 接线：`ok=False` 中止开扫；`ap_restarted=True` 时激活窗口并重读 `p0`（最多 8 次）。

- 为什么改：老板发现只清了 `strokes`、MAP 上黄色覆盖区还在，当场指出"只清一类等于没清"。

- 影响文件：`apm_clear_sweep.py`、`fly_sweep.py`

- 证据：`--gate --force` 实测 4s 完成（停 0.8s、起 1.5s 就绪）；复跑 `--gate` 正确 skip。`/api/explore` POST 返回 404，确无清空接口。

- 回滚：见 `backup\` 内对应时间戳备份

- 关联规则：第 10(a)(b)、11、12 条

- 功能台账：F20、F21



---



## 2026-12-06 07:05 · 建立 REQUIREMENTS.md



- 类型：文档

- 改了什么：建立"老板的要求（动手前必读）"，收录边界口径、MAP 三职责、每日清扫图记录、操作安全、术语、验证口径、已知问题、变更史。

- 为什么改：老板要求"每次先看说明文件"，把散在对话里的口径固化成唯一权威文本。

- 影响文件：`REQUIREMENTS.md`

- 证据：不适用（制度文件）

- 回滚：不适用

- 关联规则：全部

- 功能台账：—



---



## 2026-12-08 06:05 · 修：助手界面地图页在真实启动路径下导入失败



- 类型：修复

- 改了什么：`助手界面.pyw::_map_ensure()` 载入 `embed_map` 前把 `FLY_DIR` 插入 `sys.path`。

- 为什么改：老板要求打开助手 UI 实测，首次真启动就整页红字 `ModuleNotFoundError: No module named 'embed_map'`。原因是 pythonw 直跑本文件时 `sys.path[0]` 是项目根、不含 `fly_sweep`；此前 UI 冒烟脚本自己加过 sys.path，所以没暴露。

- 影响文件：`助手界面.pyw`（备份 `助手界面.pyw.bak_20261208_060643`）、`output/任务日志_20261208.md`

- 证据：重启后助手 UI 地图页出地形图、黄色扫描层、`覆盖 9.5%`、闪光簇可见，无报错；截图 `marks\ui_map_live.png`、`marks\ui_map_crop.png`；黄层像素占比 0.84%。

- 回滚：还原 `助手界面.pyw.bak_20261208_060643`

- 关联规则：〇F（F7 助手地图页为唯一入口）、〇E（手动清点仍走弹窗）

- 功能台账：F134 补注"真实启动路径已验"



---



## 2026-12-08 07:40 · 改：第一页黑框换地图 + 紫闪可见性根因修复 + 传送点全标名 + 定位收进助手



- 类型：改动 / 修复

- 改了什么：

  1. `助手界面.pyw`：第一页「运行」右侧原来的黑底运行日志框撤掉，换成内嵌地图面板（`_build_map_panel`）；黑框日志整体搬到新页签「运行数据」（`_build_tab_log`）。页签顺序 = 运行｜运行数据｜模组开关｜功能台账｜脚本分区。

  2. `embed_map.py::render()`：根因修复「UI 地图上看不到紫色闪光」——AP 的 `viewport_image` 在 zoom≤0.125（factor=8）时返回的是「世界尺寸×zoom」的小图（实测 459×459），而传送点/闪光坐标是按 `width×height` 画布 + offset 算的，画在小图上会被直接裁掉。现在把小图贴回整块画布（贴在 offset 处），画布坐标与图像坐标严格一致。

  3. `embed_map.py::draw_clusters()`：放弃半透明紫光晕画法（压在黄色扫描层上叠成灰白），改为黑底衬 + 纯紫实心圆盘 + 白描边 + 白靶标十字；`CLUSTER_PX` 20→30、`ICON_BASE` 26→34、`ICON_MAX` 46→60；显示阶段按 `MERGE_PX=48` 二次合并相邻簇并外推避让。

  4. `embed_map.py::draw_teleports()`：新增 `MapSource.teleports()/teleport_screen()` + `draw_teleports()`，只画 `传送设施/传送点/星脉节点` 三类真传送点（`出生与传送落点` 是落点、数量巨大，不画）；标签候选右→左→上→下四向、夹回画布、四向都撞也强制标名，去掉会误丢点的二次视野过滤。实测 14 个点标名 14 个。

  5. 新增 `fly_sweep/locate_source.py`：实时定位收进助手自身，`get_pos()` 先走 AP `127.0.0.1:8765/api/state`（在线即用），AP 不通自动落本地小地图 SIFT 视觉定位（`nav_locate`，实测 raw00~raw05 全部命中 弗利斯城邦、inliers 15~19、scale≈2.72）；`sparkle_watch.py::read_pos()` 改为调它，闪光记录新增 `loc` 字段标明来源；地图状态栏显示「定位源 AP 8765（在线/离线）→ 本地视觉（Ns 前出坐标）　实时 本地视觉 (x, y)，区域 内点 N」。

- 为什么改：老板指出第一页黑框是运行数据日志、要用地图替代；UI 上看不到紫色闪光，要求重启复测；地图缺传送点位置，要求把所有传送点小图标和名字放上去；并要求核对 8765 定位是否已集成，没集成就做进助手。

- 影响文件：`助手界面.pyw`（备份 `.bak_20261208_062130`）、`fly_sweep/embed_map.py`（同批备份）、`fly_sweep/locate_source.py`（新建）、`fly_sweep/sparkle_watch.py`、`output/任务日志_20261208.md`

- 证据：真启动 UI 探针 Canvas 972×468、状态「闪光可见 56 点（画成 4 簇）　传送点 14 个（标名 14）｜已捕捉隐藏 3　定位源 AP 8765（离线）→ 本地视觉（0s 前出坐标）　实时 本地视觉 (2699, 3381)，弗利斯城邦 内点 18」；画布紫色像素 23→919、青色像素 2778；真实鼠标点最大簇（n=45，画布 513,155）→ 弹窗「这簇闪光（45 个）」45 行 → 点首行「已捕捉，清掉」→ `sparkle_state.json` 3→4 条新增 `268,225={'s':'captured'}`、状态栏 56→55 点、隐藏 4（测试后已还原测试前状态）。截图 `marks\ui_map_v2.png`、`marks\click_after_v2.png`。

- 回滚：还原 `助手界面.pyw.bak_20261208_062130` 与 `fly_sweep/embed_map.py` 同批备份，删除 `locate_source.py`

- 关联规则：〇E（手动清点仍走弹窗授权，未做一键清）、〇F/F7（地图与清点只在助手地图页）、F131（8765 仍是首选坐标源，但不再是唯一链路）

- 功能台账：F134 更新为「第一页即地图」，新增 F139（传送点标注）、F140（本地视觉定位链路）



---



## 2026-12-08 11:30 · 改：助手地图改「实时雷达」——锁玩家、默认放大、无黑边、玩家提示、透明闪光、现场实时探测



- 类型：功能新增 / 口径反转

- 改了什么：

  1. **地图锁玩家（第 1 问）**：`助手界面.pyw::_loc_apply()` 新增 `_region_from_pos()` 反推所在图（`map_name` 含「新芽」→`xysg`、「弗利斯」→`fls`，`夏露露村` 不切），定位成功后 `self.region.set(reg)` 自动跟随，玩家不再需要手选；`self._loc_pos` 保存 `(x,y,heading,source,map_name,region)` 结构化结果供渲染用。

  2. **玩家位置提示（第 2 问，抄 `APbetterMap/bsm/overlay.py`）**：`embed_map.py::draw_player_marker()` 在画布中心画金色圆点 + 朝向箭头（heading 为 None 时只画点不猜方向），`draw_hud()` 叠角标 `你 x,y heading°（来源）`；`render(..., player=...)` 新增 `info["player"]`（含 `in_view/sx/sy`），状态栏显示「玩家 x,y（来源）」或「玩家 x,y 在视野外（点「雷达」回中）」。

  3. **闪光图标透明（第 3 问）**：`draw_clusters()` 删掉黑底衬 / 紫实心圆盘 / 白描边 / 白靶标十字，只 `paste` 透明图案（右下角保留小红数量角标）；`_build_alpha_icon()` 用「亮度+饱和度初筛 → 四边中点 floodfill 容差 50 → 开运算 → 外扩 1px → 高斯羽化 0.6 → 裁透明边」抠出 `assets/flash_icon_alpha.png`（原图 `flash_icon_hd.png` 是 RGB 全不透明、背景是模糊暗蓝绿叶色带噪点，不能直接用 alpha）。实测透明占比 48%，`_icon()` 各尺寸 alpha 最小值 0；白底隔离测试无方/圆色块底盘。

  4. **闪光实时更新（第 4 问）**：根因两条 —— ①`sparkle_watch` v25 轨迹模式后命中只喂轨迹、闭合即 `return`，**不再调 `Recorder.add()`**，`sparkle_log.jsonl` 从 2026-12-04 09:06 起停写；②今天挂 ALAS，没有 fly_sweep 采样进程，两路文件都不动。修法：`embed_map.py` 闪光数据源从「只读 log」扩成三路 —— `sparkle_log.jsonl` + `sparkle_tracks.jsonl`（每条轨迹 `path[0]`）+ 新增 `marks/sparkle_live.jsonl`（UI 自己探测写入）；`MapSource.reload_sparkles()` 把三份文件的 `(mtime,size)` 全部纳入变化检测，`sparkle_state_summary()` 新增 `last_t/age_sec/today/fresh`。`助手界面.pyw` 新增 `_live_start()/_live_worker()`（daemon，仅「运行」页可见时跑，3s 一帧：`sparkle_watch.grab()` → `detect()` → `locate_source.get_pos()` → 同点 150px/5min 去重 → `live_append()`），`_map_tick()` 每 700ms 检查文件变化即重绘；检测到 fly_sweep 在跑就 10s 退让，不抢 PrintWindow。

  5. **无黑边 + 默认放大（第 5 问）**：`render()` 旧「小图贴深色 (10,12,16) 画布」改为 `_fill_canvas()` 用 numpy 边缘延展铺满；`_map_zoom_limits()` 下限从 contain 改 **cover（`max(w,h)/8192`）**，缩到底也是图填满画布、永不露黑；新增 `RADAR_ZOOM=0.55`（972 宽画布≈1768 世界单位，占 8192 的 21.6%，对比旧默认 12% 全图缩略是"放大"）；`_map_draw()` 在 `map_zoom` 被清（换图）时回落 `RADAR_ZOOM` 而不是 cover 铺满。

  6. **交互语义改雷达**：新增「雷达：开/关」按钮 `_map_toggle_follow()`；雷达开时拖动（>3px 阈值）才转手动、双击回雷达、滚轮只改缩放半径并把中心拉回玩家；状态栏视角文案「铺满/全图」在雷达下改「雷达视角」。

  7. **旧坐标口径作废（上一轮遗留）**：`sparkle_log.jsonl` / `locate_source` / POI 的 `(x,y)` **都是 AP 画布坐标（SIZE=8192，原点左上）**，`bsm/sparkle.py` 里 `px=y, py=SIZE-x` 的转置翻转作废。实测 43 条带截图记录用 `locate_source.read_local(frame=...)` 回定位，**43/43 全在「新芽山谷」**，日志直读坐标与当帧玩家位置差 43~60px，旧转换差 1532~2319px。

- 为什么改：老板 2026-12-08 11:1x 一次提 5 点 —— ①地图要读玩家锁在图、不要玩家选；②UI 地图没有玩家位置提示，把 map 那段复制下来；③闪光图标要透明底只留中间图案；④地图闪光显示的还是昨天数据、今天站在闪光边上也不更新；⑤缩小后仍有黑色，该抄 map 悬浮窗口（默认放大、缩到最小正好填满画布、实时雷达）。

- 影响文件：`fly_sweep/embed_map.py`（备份 `.bak_20261208_104013`、`.bak_20261208_105605`）、`助手界面.pyw`（同两批备份）、`fly_sweep/marks/sparkle_live.jsonl`（新建，当前 0 行）、`fly_sweep/assets/flash_icon_alpha.png`（自动生成）、`fly_sweep/CHANGELOG.md`、`fly_sweep/FEATURES.md`

- 证据：`py_compile` 双文件 COMPILE OK；真启动 UI 探针（`temp/ui_probeE.json`）`zoom=0.55`、`region=fls`、`follow=true`、状态「弗利斯城邦（第二张图）　雷达视角 55%　雷达锁定玩家　玩家 2652,3345（local）／闪光可见 0 点（画成 0 簇，今日新增 0，现场探到 0）」、`live.alive=true / beat_age=3.1s / last_dets=0`；`MapSource("xysg")` 合并三路后 151 点、`fresh=stale`（最后 2026-12-07 17:24:15）；`live_append` 自检写入测试点后 summary 转 `fresh=live / today=1 / age 1.19s`、`reload_sparkles` 能检出变化（测试点已清掉，live 文件回 0 行）；渲染自检 zoom 0.11865/0.55/1.0 均出 972×468、玩家落在画布中心、无黑边

- 回滚：还原 `助手界面.pyw.bak_20261208_105605` 与 `fly_sweep/embed_map.py.bak_20261208_105605`，删除 `marks/sparkle_live.jsonl` 与 `assets/flash_icon_alpha.png`

- 未验证：fls 图上暂无闪光数据（旧点 43/43 属新芽山谷），现场探测的 `detect()` 在 fls 场景的命中/误报未做统计；老板"站在闪光边上"那一刻的实拍未复现

- 关联规则：F136（地图页）、F139（传送点）、F140（定位源）；口径反转见第 7 条

- 功能台账：F136 更新为「雷达化地图」，新增 F142（锁玩家雷达 + 无黑边默认放大）、F143（UI 现场闪光探测 live 数据源）



---



## 2026-12-08 16:50 · 改：地图实时黄层（飞行即涂黄）+ 闪光按 04:00 只显示当天 + 修地图页每帧中断 + 近距闪光召回



- 类型：功能新增 / bug 修复

- 改了什么：

  1. **实时黄层（飞行即涂黄）**：`embed_map.py` 新增助手自有黄层 `LIVE_CELLS_PATH = marks/explore_live.json`（结构 `{day, t, regions:{xysg|fls: base64(zlib(packbits(cells)))}}`，按 `_game_day()` 分日，跨 04:00 自动换空网格）。`live_cells(region)` 取本图网格、`live_cells_mark(region, pts, radius_m)` 用 `ExploreGrid.mark_segment()` 把「上一点→这一点」涂成连续路段（半径走 `bsm/explore.scan_radius()`，与 AP 黄层同量级），`live_cells_save()` 5s 节流原子替换落盘。`MapSource.cells()` 改为 `AP explored[region]（仅当 explore_day 是本游戏日） OR 助手实时网格`，`MapSource.live_mark()/live_mark_path()` 供 UI 调用；`fraction()` 的缓存 stamp 加入 live 网格和，黄层增长时覆盖率同步涨。

  2. **UI 接线**：`助手界面.pyw::_map_draw()` 拿到 `_loc_pos` 后，用 `_paint_last（上一帧 x,y,region）` → 本帧位置组成 `pts` 调 `src.live_mark_path(pts)`，同图才连线、换图不连（不跨图拉一条假线），并更新 `_paint_last`；异常全吞不影响出图。

  3. **闪光按 04:00 只显示当天（不是删日志）**：`embed_map.py` 新增 `_game_day_of(moment)`（本地时间减 `DAY_CUT_HOUR=4` 后取日期）。`sparkle_canvas_points(region, day_only=True)` 对三路源（`sparkle_log.jsonl` / `sparkle_tracks.jsonl` / `marks/sparkle_live.jsonl`）逐条算游戏日，不是本游戏日就跳过并计入 `_SP_CACHE["old_cnt"]`（解析失败的保守保留，不误删）。`sparkle_state_summary()` 的 `today` 同改 04:00 口径，新增 `old` 字段。日志文件本体一个字没删（〇F）。

  4. **修 `sparkle_state_summary` 缩进错位（本轮最大 bug）**：上一轮把它误缩进成 `MapSource` 的方法，且函数体内写了不存在的 `self.pts`。`_map_draw()` 每帧都调它 → 每帧抛 `AttributeError` 被 Tk 回调吞掉，导致贴图之后的状态栏、`_loc_refresh()`、`_map_probe()` 全部停摆，肉眼表现正是「地图不动、闪光不更新」。已挪回模块级、签名改 `sparkle_state_summary()`、`total` 改 `len(sparkle_canvas_points())`，并在取值前先跑一次 `sparkle_canvas_points()` 让 `old_cnt` 是本轮真值。

  5. **闪光近距召回（贴脸采集不到）**：`sparkle_judge.py` 的 `SCALES` 从 5 档补到 7 档（加 1.22 / 1.32）；新增近距常量 `AREA_MAX_NEAR=20000 / SIDE_MAX_NEAR=140 / ASPECT_NEAR=(0.30,3.30) / WHITE_RATIO_NEAR=0.03 / NEAR_MIN_SIDE=56`，`Judge.candidates(img, near=True)` 走放宽尺寸通道，`judge()` 把常规候选 + 近距候选（中心距 >24px 才补）合并后统一进 `accept()`。**只放宽候选筛选尺寸，`accept()` 的颜色/模板门槛一条没动**，避免贴脸放宽变成满屏误报。

- 为什么改：老板 2026-12-08 16:xx 三点 —— ①角色飞行后周围没有黄色图层，map 里黄色就代表扫图区域；②人站在闪光精灵旁边，地图采集不到数据；③新芽山谷是昨天的数据，理论今天 4 点打开软件就该清掉，现在还显示 151 点。

- 影响文件：`fly_sweep/embed_map.py`（备份 `.bak_20261208_160214` / `.bak_20261208_161009` / `.bak_20261208_161304`）、`fly_sweep/sparkle_judge.py`（`.bak_20261208_160214` / `.bak_20261208_161304`）、`fly_sweep/sparkle_watch.py`（`.bak_20261208_160214` / `.bak_20261208_161304`）、`助手界面.pyw`（`.bak_20261208_160214`）、`fly_sweep/marks/explore_live.json`（新建）

- 证据：

  - 现场探针 `temp/diag_live.py`：`grab` 出 1600×900 帧、`locate` 成功 `source=local / x=2695.69 / y=3378.63 / map_name=弗利斯城邦 / inliers=15 / median_error=0.398`，但 `detect` 返回 `[]` —— 定位链正常，断在检测（贴脸图标过大被尺寸上限丢弃）。

  - `temp/verify_live_cells.py`：fls 初始 `cells=0 / frac=0.0%`，`live_mark_path` 涂 7 个定位点后 `cells=610215 / frac=1.5%`，`explore_live.json` 落盘 437B，清进程内缓存重载仍 `610215`（磁盘恢复一致）。

  - `temp/verify_layers.py`：`sparkle_canvas_points()` xysg 全量 151 / 今日 0 / `old_cnt=313`；fls 全量 1 / 今日 1 / `old_cnt=0`；`MapSource("xysg") cells=20567 frac=9.5%`。

  - `sparkle_state_summary()`：`{'day':'2026-12-08','hidden':4,'total':1,'raw':59,'today':1,'fresh':'recent','old':313}`。

  - `temp/regress_judge.py`：16 张现场/无精灵帧误报 0（2 张命中均为含精灵旧帧），36 张历史命中图 2 张命中，单帧 0.09~0.15s。

  - 真机重启后 `py_compile` 三文件通过、`check_funcs.py` 全部命中；UI 实拍 `temp/ui_after_fix.png`：地图左上出现成片黄色覆盖、中央金色玩家点 + 箭头、1 个紫色闪光图标；`marks/explore_live.json` 由 UI 自己写出 `{day:2026-12-08, t:16:42:55, fls: 220 字符}`，证明「飞行→涂黄→落盘」链路在真实进程里跑通（验证用的 7 个假点已删文件清掉）。

- 回滚：还原 `助手界面.pyw.bak_20261208_160214`、`fly_sweep/embed_map.py.bak_20261208_161304`、`fly_sweep/sparkle_judge.py.bak_20261208_161304`，删除 `marks/explore_live.json`。

- 未验证：①黄层随角色飞行持续增长需老板实际飞一段再复核（当前只证明静止点能涂、能落盘）；②贴脸闪光命中需老板站在精灵旁复现（近距通道是结构修复，不等于保证 100% 命中，若仍漏需拿现场帧再调 `accept()` 的模板阈值）；③xysg 旧点被挡是「不显示」而非「删除日志」，符合 〇F。

- 关联规则：〇E（未做任何一键清空/删日志）、〇F（闪光只清单点 + 04:00 强制作废，日志保留）、〇G（04:00 清黄层仍只走 `apm_day_clear.py`，助手实时黄层是独立自有数据、跨日自换空网格，不碰 `user.json`）。

- 功能台账：新增 F144。



---



## 2026-12-08 17:20 · 改：闪光点按 100m 半径合并为一个 + 把「识别别再重做」登记进长对话备忘录（F145）



- 类型：功能新增 / 口径固化

- 改了什么：

  1. **100m 合并口径**：`embed_map.py` 新增标定常量 `M_PER_UNIT = 2500.0/8192.0`（= 0.30518 m/画布单位，与 `build_map_bound.py::M_PER_UNIT` 同一标定）、`MERGE_RADIUS_M = 100.0`、`MERGE_RADIUS_PX = MERGE_RADIUS_M / M_PER_UNIT = 327.68`。旧的 `TRACK_MERGE_PX = 60.0` / `LIVE_MERGE_PX = 80.0` **作废**，两者现在都指向 `MERGE_RADIUS_PX`（旧值只剩约 18m / 24m，正是"同一只精灵被画成一片图标"的根因）。

  2. **判据从方形改圆形**：轨迹并入、现场探测并入两处的 `abs(dx) < TH and abs(dy) < TH` 全部改为 `math.hypot(dx, dy) <= TH`，半径才是真的 100m（方框角上实际是 141m）。

  3. **日志点内部也合并**：`sparkle_canvas_points()` 第一路（`sparkle_log.jsonl`）原来只做 `round(x,1)` 精确去重，现补上"与已收点 100m 内则跳过"，三路源口径统一。

  4. 保留先入的点（日志 > 轨迹 > 现场探测），**三份日志一条不删**（〇F 不变）；04:00 游戏日过滤一条未动（〇F/F8 不变）。

- 为什么改（老板原话依据）：老板 2026-12-08 17:1x「现在还有个小问题，把半径 100m 范围内的紫色 UI 图标合并为一个，还有，登记相关的长对话备忘录，免得你又做白费功夫」。

- 影响文件：`fly_sweep/embed_map.py`（备份 `.bak_20261208_171456`）、`fly_sweep/REQUIREMENTS.md`（新增 F9）、`FEATURES.md`（新增 F145 + 更新"最后更新"行）。

- 证据：

  - `python -m py_compile embed_map.py` 通过；`python check_funcs.py` 全绿（"全部命中：产品日志里的生效功能都还在"）。

  - 换算自检：`M_PER_UNIT 0.30518 / MERGE_RADIUS_PX 327.68 = 100.0 m`。

  - 实测合并效果：`sparkle_canvas_points("fls")` **3 → 1**（今日 3 条现场记录 `(2695,3378) (2605,3425) (2597,3459)` 互相相距 40~90 画布单位，全落在 100m 内，合并成一个）；`sparkle_canvas_points("xysg", day_only=False)` **151 → 42**（历史线索按 100m 归并后的独立闪光处数）；`day_only=True` 的 xysg 仍为 **0** 点、`old_cnt=313`（04:00 过滤未被破坏）。

  - `sparkle_state_summary()`：`{'day':'2026-12-08','hidden':4,'total':1,'raw':59,'today':5,'fresh':'live','old':313}` —— `today` 统计原始记录条数，会比图上点数多，属正常。

- 回滚：还原 `fly_sweep/embed_map.py.bak_20261208_171456`（挡住阈值与两处判据即可，日志文件未动，无需回滚数据）。

- 未验证：助手界面需重启才吃新阈值（老进程仍持旧模块）；重启后需老板再看一眼"同一只精灵只剩一个图标"。

- 关联规则：〇F（日志不删、04:00 只影响显示）、F8（04:00 过滤）、F9（本轮新增：100m 合并 + 识别别再重做清单）、F143/F144（三路闪光数据源与近距召回）。

- 功能台账：新增 F145。



---



## 2026-12-08 17:36 · 修：体检两项不为 0（补登 F146 + feat_audit 排除备份目录），飞行前门禁清零



**触发**：老板要求"实际飞行演示 UI 实图扫描，先备份，再边跑边看备忘录/日志，防大版本更新后连接丢失、名字换了不知道、程序空跑、程序互相矛盾"。



**改了什么**

- `feat_audit.py`：`SKIP_DIR_PREFIX` 由 `("_archive_",)` 改为 `("_archive_", "_backup_")`。根因：上一轮 17:29 建的 `_backup_20261208_172957/` 整包备份被体检当成"根目录新代码"，出现 `../_backup_.../助手界面.pyw [孤立]` 干扰判据。

- `FEATURES.md`：补登 **F146 朝向 heading 本地测算**（`heading_local.py` 被 `locate_source.py` 引用但台账漏记，属"疑似漏记"项，规则要求当场定性 → 判为活功能并补登）；「最后更新」行刷成 v55。

- 备份：`feat_audit.py.bak_20261208_173604`、`FEATURES.md.bak_20261208_173604`。



**证据**

- `python check_funcs.py` → `OK 118 / MISS 0`（原 117，+F146）；结束语"全部命中：产品日志里的生效功能都还在"。

- `python feat_audit.py --miss` → 代码文件 161 ｜ 已登记 48 ｜ 未登记 113（**被活脚本引用 0，孤立 113**）；根目录清单"**无**（根目录代码全部已登记）"；疑似漏记区段空。

- 三条体检判据（MISS=0、根目录未登记=0、疑似漏记=0）本轮**首次同时达标**。



**回滚**：还原上述两个 `.bak_20261208_173604` 即可。除 `_backup_*` 不再被扫以外，无任何代码行为变化。



**本轮飞行前实测（只读，未改代码）**

- 定位：`locate_source.get_pos()` 连测 3 次全部 `fix=True / source='local'`，`(2700.79, 3418.34)`，heading 304.7~310.5°，`inliers` 21~22，`median_error` 0.51~0.53，单次 2~2.6s；`region=None` 但 `map_name='弗利斯城邦'`，由 `助手界面.pyw::_region_from_pos()` 按名字翻成 `fls`（与"新芽山谷→xysg / 弗利斯城邦→fls / 夏露露村不切"口径一致，未发现名字漂移）。

- 闪光三路源：`sparkle_canvas_points('fls', day_only=True)=1`、`day_only=False=1`；`xysg` 今日 0、全量 42 —— 与 F145/F8 口径完全一致，无回归。

- 黄层/覆盖：`MapSource('fls').cells()` 512 格、`fraction_text()` = `3.0%`；`marks/explore_live.json` `day=2026-12-08`、fls 有压缩网格（mtime 17:14:44）。

- 现场探测：`marks/sparkle_live.jsonl` 17:27:52 仍在写（tag=ui，score 0.88~0.97），说明 UI 实图扫描线程活着。

- 进程/端口：只有一个助手实例（PID 91176 父 → 89100 子，窗口"蓝色星原助手"，启动 17:21:47）；5037 被 adb 占用；**8765 未监听但定位照常**（确认 F140 本地视觉兜底成立）。



**发现待老板裁决（本轮未改）**

1. `mapdata.py:70` 注释写 `worldmap_101.json:200369 → 新芽山谷（tc-101000）`，与同文件 `:54 "fls": "tc-101000"`（弗利斯城邦）自相矛盾 —— 只是注释，`skip` 标记本身作用于 fls 的进村传送点，功能未受影响；属"名字换了不知道"类隐患，飞行后再修。

2. UI 有两条独立抓帧线程（`_loc_refresh` 的 `read_local` + `_live_worker` 的 `sw.grab/detect`），`sparkle_watch.grab()` 无全局互斥锁 —— 飞行中两者可能抢 `PrintWindow`，观测是否会定位抖动/掉帧；先观察不改（改动风险大于收益）。



---



## 2026-12-08 19:2x · 底层动作契约（老板补充）：空格三态语义「走路×3召唤 / 陆行坐骑×2切飞行 / 飞行坐骑×2上升」



- **类型**：口径新增 + 口径澄清（旧「空格=召唤坐骑」单义口径作废）+ 修复一次真实故障的成因

- **改了什么**：

  1. `pose_state.py` 模块头新增「v48 底层动作契约」段：给出**姿态 × 按键次数**的三态判定表（走路 / 陆行坐骑 / 飞行坐骑 × 空格 1/2/3 下），并写明 T 键二态上下坐骑、「坐骑不确定飞行还是陆行」时的固定路径（T 取消 → 复检走路 → 空格×3）。

  2. 新增 `pose_state.switch_fly_mount()` 与常量 `MOUNT_SWITCH_TAP_N=2 / MOUNT_SWITCH_TRY=2 / MOUNT_SWITCH_SETTLE=1.8`：坐在**陆行坐骑**上直接空格×2「跳起来切换飞行坐骑起飞」，结果一律由 `can_fly()` 复检。

  3. `ensure_fly()` 判定顺序改为：可飞直接过 → **陆行坐骑先走空格×2 捷径** → 失败再回退 v47 的「T 取消 + 空格×3 重召唤」；每轮仍 `can_fly()` 复检。

  4. `fly_sweep.py` 新增 `POSE_GUARD=True / POSE_GUARD_TRIES=3 / POSE_GUARD_ABORT=True`，并在 `mm_scan_run()` 起飞前先做姿态检定 + 坐骑保证；确认仍在走路且召唤失败 → 中止本轮（返回码 3）。

  5. `press_lift()` 补 docstring：抬升只在**已确认在飞行坐骑上**才有效，否则按空格等于原地跳。

  6. `REQUIREMENTS.md` 新增〇H「飞行动作的底层判定标准」（含 H1~H5），并更新"最后更新"行。

- **为什么改（老板原话依据）**：老板 2026-12-08：「补充几个关键飞行动作相关的说明……走路状态下空格连按 3 次是起飞，坐骑不确定是飞行还是陆行的情况下按 T 取消坐骑，连按 3 下空格是起飞；现在补充，在陆行情况下按一下是跳起来，按两下空格是跳起来切换飞行坐骑起飞，飞行坐骑按两下还是上升。行为动作作为底层判定的标准，一定要记录。」

- **顺带修复的故障成因**：18:39 那轮扫图日志出现「原地升高起飞 0.90s → 低空受阻 0.3m/s @0m → 推进 0m 超时 → 定位丢失 → 失焦停扫」。原因是主扫图 `mm_scan_run()` **从未做过姿态检定**，直接 `takeoff()` 长按空格；若当时是走路态，长按空格只是"跳"，陆行坐骑也升不起来，于是所有升空/抬升指令都是空按，人贴地被房子/小障碍挡住。抬升逻辑本身没问题，缺的是"起飞前必须在飞行坐骑上"这个前提。

- **影响文件**：`pose_state.py`、`fly_sweep.py`、`REQUIREMENTS.md`（新增〇H）、`FEATURES.md`（新增 F147）、本文件

- **证据**：

  - `python -c "ast.parse(...)"` 对 `pose_state.py` / `fly_sweep.py` 均通过（语法 OK）。

  - 改前逐段核对 `press_lift`（`LIFT_ROUNDS=3`，每轮 1 下、间隔 0.30s）与 `can_fly()`（长按空格看 `sky_state` 的 ground/blue 变化）实现，未改动其行为，只补注释与前置保证。

  - 旧口径作废声明：FEATURES **X08** 里"空格2下飞行"的错误说法 v47 已更正，本条进一步把"空格"从单义口径改成**按姿态分支**的三态口径；`pose_state.py` 原注释「走路态连按 2 下只跳不召唤」保留有效（作用域＝走路态），与陆行坐骑空格×2 不冲突。

  - 实机验证：本条改动后**尚未**做真机复飞（游戏当时不在前台/未起飞），试飞验收待补，验收时必须看日志出现「起飞前姿态检定 / 姿态保证 / 陆行坐骑 → 空格×2 切飞行坐骑」三类行。

- **回滚**：还原 `_backup_20261208_185944\` 下的 `pose_state.py`、`fly_sweep.py`、`REQUIREMENTS.md`、`FEATURES.md`、`CHANGELOG.md` 即可。

- **关联规则（REQUIREMENTS 条号）**：〇H（H1~H5）、〇G（不涉及改动）、F127/F128（姿态检定与传送落地检定）

- **功能台账**：F147（新增）；F127/F128 保持生效，F147 为其前置契约



---



## 2026-12-08 22:05 · 修：起点取不到坐标就整轮退出（传送兜底没挂上起点）+ UI「开始」按钮改用 F5/F6 触达



- **类型**：修复真实故障（试飞验收实测：两次开扫都在起点退出）+ 交互加固

- **根因（老板 2026-12-08 质疑「不是有判定跳到最近传送点的代码吗」——质疑成立）**：

  1. 传送兜底函数 `_tp_relocate_scan()` 早就存在（2026-12-07 16:32 加，用于「扫到洞内/无特征地形必然小地图不可见」），但它**只挂在扫描主循环**：连续 3 次读不到定位（`tp_reloc < 4`）才触发。

  2. **起点这条路径没挂**：`run()` 与 `mm_scan_run()` 的起点分支在 `p0 is None` 时直接 `log("定位不可用…→ 退出")` + `return 2`。实测 `fly_sweep_20261208_213651.log`：21:36:49 启动 → 大量「本地视觉未出坐标」→ 21:37:16 退出，一段都没飞。

  3. 顺带澄清口径：`_tp_relocate_scan()` 是**随机打散本区传送点试 4 个**，不是「最近」。无坐标时算不出远近——`marks/tp_truth.json` 里只有地图投影坐标（`world/lng/lat/px`），与运行期世界坐标不同域、没有标定映射，拿不到「最近」。

- **改了什么**：

  1. 新增 `_reloc_region()`：不依赖当前坐标猜出传送兜底要的区域组（`--region` 指定 > 内置本地状态 `ap_state()["region"]`），返回可直接喂 `_tp_relocate_scan()` 的 dict。

  2. `run()` 起点 `p0 is None` 分支：先 `_tp_relocate_scan(_reloc_region())` 传送落地，成功后最多再读 3 次定位（间隔 1.5s），取到就继续开扫；仍取不到才退出（返回码 2 保留）。

  3. `mm_scan_run()` 起点 `p0 is None` 分支：同一口径处理（`--mm-scan` 那条入口以前更早退出）。

  4. `助手界面.pyw`：`bind_all` 加 **F5=开始 / F6=停止**（全窗口生效，焦点在输入框/日志框/地图画布都管用），顶部提示条同步写「F5 开始　F6 停止」。

- **为什么按钮坐标会漂（老板问「是不是窗口放大缩小导致的」——成立）**：`助手界面.pyw` 只 `geometry()` + `minsize(1120,780)`，**没锁尺寸**，Tk 窗口默认 `resizable(True,True)` 可拖拽缩放；控件全是 `pack` 相对布局，「开始」按钮的绝对像素位置随窗口尺寸变。再叠加 Windows DPI 缩放（125%/150%）整体再偏移一次。外部按截图像素坐标点击必然时准时不准——实测同一按钮先后识别出 `(452,332)` / `(315,489)` / 中心 `(380,388)`。故改为热键触发，彻底不走坐标。

- **影响文件**：`fly_sweep.py`、`助手界面.pyw`、`FEATURES.md`（新增 F150/F151）、本文件

- **证据**：

  - `py_compile fly_sweep.py` 通过；`ast.parse(助手界面.pyw)` 通过。

  - `check_funcs.py`：**结果 OK 119 / MISS 0**，根目录覆盖正常。

  - 静态验证：`F.REGION_CODE='fls'` → `_reloc_region() = {'group': 'fls'}`；`REGION_CODE=None` → `{'group': 'xysg'}`（走内置本地状态）；`inspect.getsource` 确认 `run()` / `mm_scan_run()` 均已含起点兜底。

  - 实机验证：**本条改完尚未复飞**，验收时必须看日志出现「起点取不到坐标 → 传送兜底复位（区域 xx）」→「传送兜底：尝试 → xx」→「传送兜底：恢复定位」→「起点定位确认」。

- **回滚**：还原 `fly_sweep.py.bak_20261208_215847`、`助手界面.pyw.bak_20261208_215847` 即可。

- **关联规则（REQUIREMENTS 条号）**：〇I（地图全内置，本条不涉及外部 map）、F149（禁 8765 不变）

- **功能台账**：F150（起点传送兜底）、F151（UI 热键 F5/F6）；F149 保持生效



---



## 更正记录



（写错的历史条目不许改原文，在这里追加更正：`YYYY-MM-DD HH:MM 更正 <条目名>：原写 X，实为 Y，依据 Z`）



*（内容由 AI 生成，仅供参考）*



---



## 2026-12-08 22:3x · 口径纠正 + 修复：失锁兜底改成「哪个传送门出问题就回传哪个门」；UI 锁窗 + 按钮物理坐标台账



- **类型**：口径纠正（纠正 22:05 条目的错误结论）+ 功能新增 + 交互根治

- **老板原话依据**：2026-12-08「问题 1 的补充口径？？你不是认得传送门吗? 我们用传送门划分的少扫描区域，在哪个传送门出问题，就回传哪个传送门吧。」「按钮飘问题自己解决，软件有拷贝 J:\GAL\AzurLaneAutoScript 的锁屏代码，能不能用？」「完成后弹窗提醒我」「它只被 bsm/app.py 调用——而 app.py 正是铁律禁启的第二个程序，所以这套能力一直闲置。？ 我有一条不调用 map 的铁律，但是拷贝了 map 的代码并且内置集成，就不算调用 map 了。」

- **先纠正上一版两处错误结论（不算改历史，按铁律 1 追加更正）**：

  1. **「tp_truth 只有地图投影坐标，与运行期世界坐标不同域，算不出最近传送点」——错。** `marks/tp_truth.json` 每个传送点都带 `world` 字段，`coord_calibration` 给出闭式映射 `map(lng,lat) = scale * world(x,z) + offset`（fls：scale 3.2768、offset [2129.92, 2129.92]；xysg：scale 3.900952、offset [4053.09, 4267.642]），说明 `world` 与扫描规划坐标**同域**，可以直接算距离、可以直接选「最近/出事」那个门。

  2. **「`bsm/locator.py` 的 Tracker 只被 `bsm/app.py` 调用，所以这套能力一直闲置」——说法错。** 禁的是**外部** map 协议/进程/端口/目录（REQUIREMENTS 〇I：不起第二个程序、不连 8765、不读 AP 目录）；`fly_sweep/mapcore/` 是**已物理内置**的代码，纯模块 `import` 使用不算调用外部 map。`app.py` 不能启 ≠ mapcore 能力闲置。

- **改了什么**：

  1. **按传送门回传**：新增 `_gate_ledger()`（读 `marks/hg_pos.json`，即「我现在站在哪个门」）、`_tp_truth(grp)`、`_gate_order(grp, prefer, xy)`（出事门优先 → 其余按事发点 world 距离升序 → 都没有才打散）、`_gate_world()`。

  2. `_tp_relocate_scan(region, log_=None, prefer=None, xy=None)`：三处调用点全部带门与事发坐标 —— `run()` 起点、`mm_scan_run()` 起点传账本里的门；`scan_run()` 主循环失锁传本段起点 `(x1,y1)`（规划世界坐标）就近选门，同区有账本门时优先账本门。

  3. 传送落地后 `homegate.save_pos(grp, nm, world, src="reloc")` 回写账本，下次失锁直接用账本，不再猜门。

  4. `_reloc_region()` 增加兜底：`--region` > 本地状态区域码 > **传送门账本 zone**，解决起点完全无坐标时拿不到区域组的问题。

  5. **UI 锁窗**：`助手界面.pyw` 在 `minsize` 后加 `root.resizable(False, False)`。

  6. **按钮物理坐标自校准**：新增 `_hwnd_top()` / `_dpi_ratio()` / `_ui_button_calib()`，用 `ClientToScreen + GetClientRect / winfo_width` 实测倍率（不猜系统 DPI），把「开始 / 停止」按钮中心写成**屏幕物理坐标**落到 `fly_sweep/temp/ui_buttons.json`。

  7. **外部指令通道**：新增 `_ui_cmd_poll()`，`fly_sweep/temp/ui_cmd.txt` 写入 `start` / `stop` 即触发，0.5s 内消费并清空，完全不依赖鼠标坐标与窗口焦点。

- **关于 ALAS 锁屏代码能不能用（老板问）**：查了 `J:\GAL\AzurLaneAutoScript`，只有 `module/device/platform/platform_windows.py` 里的 `get_focused_window / set_focus_window / minimize_window / flash_window`（`SetForegroundWindow` / `ShowWindow(hwnd, 6)` / `FlashWindow`）。那是**锁焦点、最小化、任务栏闪窗**，管不了窗口尺寸和控件坐标，对本问题无用；且本助手已有等价 `activate()`。所以没有复用 ALAS，改成窗口自己报坐标。

- **影响文件**：`fly_sweep.py`、`助手界面.pyw`、`FEATURES.md`（F150 锚点与注更正、新增 F152/F153）、本文件、`output/任务日志_20261208.md`

- **证据**：

  - `py_compile` 对 `fly_sweep.py`、`助手界面.pyw` 均通过。

  - 实际启动助手（pythonw，PID 100240）：`EnumWindows` 命中「蓝色星原助手」，`GetWindowLongW(GWL_STYLE)=0x16ca0008` → `WS_THICKFRAME=False`、`WS_MAXIMIZEBOX=False`（尺寸已锁死、不可拖拽缩放）。

  - `temp/ui_buttons.json` 实际生成：`dpi_ratio=[1.0,1.0]`、窗口 `(268,107) 1400x1000`、`start=(712,406)`、`stop=(826,406)`、`locked=true`。

  - 截屏 `temp/btn_check.png`（bbox 620,380,900,435）视觉复核：左右两个按钮分别为「开始」「停止」，与台账坐标一致。

  - 指令通道实测：写 `ui_cmd.txt=stop` → 2s 后文件被清空（长度 0），窗口仍存活。

  - `python check_funcs.py`：跑过一次得 OK 122 / MISS 1（MISS＝F153 锚点 `temp/ui_buttons.json::EXISTS`，当时该文件尚未生成，属预期）。

  - **未做真机复飞**：本次改动全部为离线代码/界面改动，飞行行为未在游戏里验证，验收需在下次开扫时看日志出现「事发传送门 = X（优先回传该门）」/「按事发点就近排序」行。

- **回滚**：`fly_sweep.py.bak_20261208_223237`、`助手界面.pyw.bak_20261208_223237`（同目录）。

- **关联规则**：〇I（单软件·地图全内置：本条只 import 内置 `mapcore`/`homegate` 纯模块，未起第二个进程、未连 8765）、〇E（需要老板确认的操作弹窗；本条「完成后弹窗提醒」按老板本轮要求执行）

- **功能台账**：F152（新增）、F153（新增）、F150（锚点与注更正）



## 2026-12-09 19:2x · 修：UI 地图「很卡」+ 玩家点消失（老板：「改了，还有,UI的地图很卡，为什么」）



- **现象**：地图页拖动/滚轮发涩、状态栏一跳一跳；地图上看不到代表玩家的金点，状态行写着

  `定位模块不可用：%d format: a real number is required, not NoneType`。

- **卡顿根因（实测，不是猜）**：`map_lbl` / `map_loc` 是 `wraplength=560` 的自动折行 Label，和地图 canvas 一起 pack。

  文本一长就多折一行 → Label 变高 → canvas 被压矮，实测画布高度 `693 ↔ 642` 反复跳 → 触发 `<Configure>` →

  `_map_schedule()` 重画 → 又改文本，形成 30ms 级自激。探针复刻：短文本 canvas 1000x693、长文本 1000x642、

  回短文本又 693，`Configure` 事件 4 次；模拟 UI 节拍时单拍主线程中位 25.4ms、最差 68.1ms。

- **修法（6 处）**：

  1. `map_lbl` / `map_loc` 各套 `tk.Frame(height=44)` + `pack_propagate(False)` 定高，折行数变化被容器吃掉。

     注：`ttk.Label` **没有** `-height` 选项（Tk 8.6 直接 `TclError: unknown option "-height"`），第一版写法已废弃重做。

  2. 地图状态栏文本只在变化时 `configure`。

  3. 定位状态串限 160 字，防止长诊断串反复撑行。

  4. `canvas <Configure>` 改走 `_map_on_configure`，尺寸变化 ≤3px 忽略（帧尾尺寸复查同样加 3px 容差）。

  5. `cv2.setNumThreads(min(4, cpu))`：mapcore 首次全局搜索默认 16 线程 1090ms、限线程后明显更快，

     同时不再把 16 核占满抢 Tk 主线程。

  6. `LIVE_PROBE_SEC` 3.0 → 5.0s：一轮 `grab()+detect()` 实测 156~197ms，3s 太勤，和地图页抢同一块画面。

- **玩家点消失根因**：`locate_source.describe()` 对 mapcore 结果的 `inliers=None` 用 `%d` 格式化抛

  `TypeError` → `_loc_refresh.work()` 外层 `except` 无条件 `pos=None` → `_loc_pos=None` →

  `render(player=None)` 不画玩家点。修：`describe()` 在 inliers 非数字时改写 `分/差` 或「内置模板匹配」；

  外层 except 只在坐标本身无效时才清 `_loc_pos`，文案异常不许拖累坐标。

- **附带修**：`_map_draw()` 里 `src.sparkle_state_summary()` 写错接口（模块级函数被当 `MapSource` 方法），

  每帧 AttributeError，状态栏不更新、帧尾定位触发与尺寸复查被跳过；`fly_sweep.py --region` 加白名单

  `xysg/fls/xll`，挡住 `badzone` 这类脏值继续写进 `temp/run_region.json`。

- **证据**：

  - `py_compile`：`助手界面.pyw`、`locate_source.py`、`fly_sweep.py` 全部 exit 0。

  - 探针 `probe10.py`：定高容器下长短文本、超长定位依次切换，画布高度恒为 `664`，`Configure` 仅 1 次（改前 4 次）。

  - 探针 `probe11.py`：mapcore（`inliers=None`）/ SIFT（`inliers=42`）/ 缺字段 / 空 pos 六种输入 `describe()` 均不抛异常；

    真机帧 `read_local()` → `(4248, 5954) 新芽山谷 heading=235.1 score=0.755`，`describe()` 正常输出。

  - 冒烟 `probe12.py`：`App` 实例化 131ms，4 秒内回调异常 0 次，画布尺寸只有 1 种取值，

    `cv2.getNumThreads()=4`，`_loc_pos` 已写入 `(4248.0, 5954.0, 235.1, 'local', '新芽山谷', 'xysg')`。

  - `check_funcs.py`：产品日志里的生效功能全部命中；`feat_audit.py`：根目录代码全部已登记。

- **未做**：真机复飞（本轮只动 UI/定位文案，不涉及飞行行为）；界面需重启才生效（当前窗口 PID 84504 仍是旧代码）。

- **回滚**：原版回滚点 `fly_sweep\_backup_20261209_点位修复\`；本轮改后快照 `fly_sweep\_backup_20261209_地图卡顿\`。

- **功能台账**：F192（新增）



## 2026-12-09 22:4x · v66 四项顺序改造：F194 单实例互斥 / F199 F10 救命守护 / F200 S 跑法全局化 / F201 切图自动化＋一键扫荡



- **老板原话**：「查看索引，全按顺序改，改完登记，方便以后对话查账。」（前一轮已核对索引与代码现状，四项按其危害排序：抢命令 > 救不了命 > 勾了只勾一半 > 白等慢切）

- **改前备份**：`_backup_20261209_2235_顺序改造四项/`（`助手界面.pyw` / `fly_sweep.py` / `FEATURES.md` / `CHANGELOG.md` / `DEV_NOTES.md` / `REQUIREMENTS.md` / `output\任务日志_20261209.md`）。



- **① F194 单实例互斥（双进程抢输入）**

  - 现象：同一命令重复执行（界面拉起＋命令行手起／看护复活）形成两个 `fly_sweep.py`，两边同时按住 W/A/D/SPACE/CTRL 并各自发鼠标俯仰。三组实测双进程：20:58 `88868+107676`、21:01 `111268+96356`、21:08 `81748+92088`，速度与航向全部失真、数据作废。

  - 现状盘点：`temp/launcher.lock` 只是一行遗留 `81748` 的文本，全库无读写逻辑；`lab/app.py` 的 `CreateMutexW("Local\APbetterMap.single")` 只管它自己。

  - 修法：`single_instance_guard()` → `CreateMutexW(None, False, "Local\fly_sweep.single")`，`ERROR_ALREADY_EXISTS(183)` 即打印既有 PID 与抢键鼠后果并 `sys.exit(2)`；正常启动写 `temp/launcher.lock`（PID）＋ `atexit` 释放；`--force-multi` 保留为调试逃生口；调用点置于 `_apply_panel_cfg()` 之后、所有诊断分支（含 `--egg-detect`）之前——诊断分支同样抢键鼠，双开一样废。

  - 为何不用锁文件判活：强杀会留幽灵锁；命名互斥由内核在进程消亡时自动释放，不用清锁。



- **② F199 F10 当救命键（独立守护线程）**

  - 现象：`panic()` 只判 F10 与鼠标左上角 `(<=2,<=2)`，但全脚本仅约 13 个巡检点调用；卡在慢动作、长 `sleep`、视觉阻塞时 F10 十几秒才轮到检查，界面助手已开始抢屏幕。

  - 修法：`start_panic_watch()` 起 daemon 线程，`_PANIC_TICK=0.05`（50ms）轮询；命中即 `release_all()` → 写日志 → `_touch_run_region(force=True, stopped=True)` → `os._exit(3)`。用 `os._exit` 而非 `sys.exit`：主线程可能正阻塞在 `grab`/`read` 上，`sys.exit` 只在主线程生效，救命场景必须硬退。界面 `_done()` 见非 0 返回码即清空队列收队，急停后不会继续切图扫荡。



- **③ F200 S 跑法全局化（勾了就全程，取消就全老方法）**

  - 现象：F171 的「纵向只留一个指挥」只做了一半——`hold_alt()` 让位条件带 `and _low_mode`，`s_run_tick()` 在 `_low_mode=False`（转场/高飞段）直接 return，同一轮里低空段走 S、转场段走旧 `_hold_mid`，两套策略交替，人还得记哪段走哪套。

  - 修法（4 处）：①`hold_alt()` 去掉 `_low_mode`，`S_RUN_ENABLE and s_run is not None` 即整体 return；②`s_run_tick()` 删掉 `_low_mode` 早退；③转场前主动爬升加 `not S_RUN_ENABLE` 前置（勾了 S 不许再补一脚 SPACE，否则又两套同拍相抵）；④起飞抬升 `sec` 改 `TAKEOFF_LIFT_SEC if (S_RUN_ENABLE or _low_mode) else TAKEOFF_LIFT_SEC_HIGH`，避免刚起飞就被 S 判「天空过高」二次压降。未勾 S 时逐行不变。

  - 口径反转（双向记录）：F171 的「转场/高飞段不跑 S 纵向」**作废**，`FEATURES.md` F171 锚点与正文已就地标注「被 F200 修订」。

  - 已知副作用：转场段也走 S 纵向后，高空转场会被天空占比判据持续往下压，理论有撞山风险；真机若撞障，先取消 S 或改高空快速扫描验证，再决定是否给转场段加软限位。



- **④ F201 切图自动化＋一键扫荡**

  - 现象：老 `switch_map` 默认 True，点开始必先跑 `homegate.py switch`（开图核对→家园→世界总览→城邦横幅→传送门→关图回 3D，典型 20~40s），玩家本来就站在目标图里也白等；扫完一张就结束，换图要人再点、再等一次慢切。

  - 修法：①`switch_map` 语义降级为「强制先切到所选图」、默认 **False**；②新增 `sweep_all`（默认 **True**）＝一键扫荡；③新增 `_player_region()`，判图顺序 `locate_source.read_region_hint()`（内建 live_pos → run_region 广播 → 底图模板投票 三级兜底）→ `read_live()` → 判不出返回 None 不猜；④`_stages()` 重写：先判图定第一张（未勾强制就用玩家所在图，判不出退回所选图）→ 仅 `cur != reg` 才排 `homegate switch` → 扫描 → 扫荡模式再追加另一张图；⑤`_cmd(reg=None)` 参数化，每张图带自己的 `--region`；⑥`_refresh_preview()` 改为遍历 `_stages()`，预览与真实执行队列同源（老版预览无条件显示「[切图] homegate switch」，与实际不符）。

  - 「扫完」判据：某张图飞完全部腿脚、脚本正常退出（返回码 0）才算扫完，非 0 一律整队收队不切图。不用「未扫格为 0／覆盖率达标」：扫荡日志偶有断段，容易误判没扫完，反而卡死在一张图。`tp`（传送点绕圈）与 `gap`（补扫）不参与扫荡，只跑所选图。



- **证据**

  - `py_compile`：`fly_sweep.py`、`助手界面.pyw` 均 exit 0。

  - `check_funcs.py`：`结果：OK 165 / MISS 0`（改前 160/1，MISS 为 F171 已被 F200 作废的锚点，已随条目修订）。

  - `selfcheck.py`：`PASS 5 / WARN 2 / FAIL 0`，结论「通过」；报告 `output\自检报告_20261209_223323.md`。

  - `feat_index.py`：生效 165 项、覆盖 94 个文件；`feat_audit.py --miss` 见任务日志。

- **未做（明确挂账，不许写成已完成）**

  - 双开真实拦截未实测（需真跑第二条命令看是否 `[拒绝启动]` 并返回 2）。

  - F10 守护线程真机按压未实测（需实跑一套后按 F10 看日志急停行与进程退出）。

  - 一键扫荡全流程未实跑（当前图扫完 → 自动 `homegate` 切另一张 → 接着扫）。

  - 界面需重启才加载新代码。

- **回滚**：`_backup_20261209_2235_顺序改造四项\`。

- **功能台账**：F194（新增，补缺号）、F199（新增）、F200（新增，同时作废 F171 的转场段让位口径）、F201（新增；F195 早已作废，勿混用）



## 2026-12-09 23:2x — F204：F203 UI 接线的三处回归修复（点「开始」必崩 / 预览恒报错 / 闸门阻塞主线程 + 末图漏判 + 判完挂死）



- **触发**

  - 老板要真机验「一键扫荡过闸门后的补扫 → 切图」，并要求出问题先查索引。查 F201/F203 索引后直接看 `助手界面.pyw` 的 `_stages()` 解包点，发现 F203 把队列元素从三元组 `(label, cmd, cwd)` 扩成四元组 `(label, cmd, cwd, reg)` 时，漏改了两处消费方。



- **改法**

  1. `start()`：`for _label, _cmd, cwd in stages:` → `for _label, _cmd, cwd, _reg in stages:`。原来这处在 `try/except ValueError` **之外**，点「开始」直接抛未捕获 `ValueError`，Tk 回调把异常吞掉、launcher 又是 `CREATE_NO_WINDOW` 起的没有控制台 → 现象就是「点了没反应，一键扫荡根本起不来」。

  2. `_refresh_preview()`：同样的 3 元组 → 4 元组。原来被 `except ValueError` 接住，预览恒显示「参数待修正：too many values to unpack (expected 3)」。

  3. `_sweep_gate(reg)` → `_sweep_gate(reg, thr=None, sweep_all=None)`：`thr` / `sweep_all` 允许调用方在主线程先取好再传入，缺省才回读 Tk 变量（后台线程直接读 `StringVar.get()` 跨线程不安全）。

  4. `_done()` 里的闸门判定挪进后台线程 `_gate_worker()`，判完 `root.after(0, self._after_gate, ...)` 回主线程决策；`_done()` 不再直接 `communicate()` 阻塞 Tk 主循环（`block_done.py` 要算 Voronoi + 解 512×512 位图，数十秒级，原来这期间界面全卡、「停止」也点不动）。

  5. `_done()` 重排：`code != 0` 先收队 → `cur_reg` 非空即过闸门（**不再要求 `self._queue` 非空**）→ 否则续跑或收队。原来闸门包在 `if self._queue:` 里，最后一张图的扫描段结束时队列已空，末图永远不判完成率、也不进结束弹窗。

  6. `_after_gate()` 达标分支区分队列空/非空：空则 `_finish()`。原来直接 `_launch_next()`，而该函数首行 `if not self._queue: return` 是空操作 → 任务永远停在「正在判…」，既不续跑也不收队。

  7. `stop()` 新增 `self._stop_req`；`start()` 每次开跑重置。判闸门期间点停止也能收队、不续跑（原来 `self.proc is None` 直接 return，停止键在判闸门期间完全无效）。

  8. `_queue` 注释同步为四元组。



- **口径未变**

  - 闸门仍是「每个传送点辖区黄区占比 ≥ 阈值（默认 90%）」，默认 `unit=node`。

  - 不达标仍只补扫 1 轮，第 2 次不达标收队不切图——本项不动这个取舍（要不要「不达标也切图」是产品决策，见 DEV_NOTES 第 10 节第 4 条）。



- **证据**

  - `py_compile`：`助手界面.pyw` OK。

  - AST 静态核对：`_stages()` 两处 `append` 均为 4 元；`start()` / `_refresh_preview()` / `_queue.pop(0)` 三处解包均为 4 元，无异常点。

  - `check_funcs.py`：`全部命中`（生效项全部有活锚点）。

  - `selfcheck.py`：`PASS 5 / WARN 2 / FAIL 0`，结论「通过」；报告 `output\自检报告_20261209_232348.md`。

  - `block_done.py --region xysg --thr 90 --json` → RC=1，`node_done 1/27`、`region_pct 7.32`；`--region fls` → RC=1，`node_done 0/23`、`region_pct 4.47`。闸门确实会拦，不是恒真放行。



- **未做（明确挂账，不许写成已完成）**

  - 真机「补扫 → 切图」全链路仍未实跑（需游戏在线、且界面必须重启才加载新代码）。

  - 黄层当前很浅（xysg 7.32% / fls 4.47%），默认 90% 闸门实测必然「补扫 1 轮 → 仍不达标 → 收队」，**走不到切图**；要验切图链路**只能填 0**——实测 `--thr 15`（xysg 4/27）、`--thr 1`（7/27）的 `all_done` 仍 False，闸门按「全部辖区达标」判，有 0% 辖区就恒拦。

  - `unit=block` 闸门仍未实跑。



- **回滚**：把 `block_thr` 填 0 即退回 F201 旧口径（不过闸门，按退出码 0 算扫完）。



## v70 2026-12-10 05:2x F208~F214 实机复测闭环 + 台账编号修正



**实测证据（全部本轮新跑，日志在 temp\）**

1. **F208 单实例**：`启动界面.ps1` 连跑两次，始终只有 1 个可见窗口 `蓝色星原助手`（PID 60460），壳进程 PID 97284 无窗口；`temp\ui_single.log` 只留一次 `[60460] 成为唯一实例`，第二次启动无新窗记录；端口 51086 归 60460。**通过**。

2. **F209 ensure_map 幂等**：`probe_v3.log`（先 `win_lock.lock()` 再测）—— 图开时 `bigmap_open=True`、`ensure_map("xysg")` inliers=472 且「又按了M=False」；按 M 关图后 `bigmap_open=False`；世界内 `ensure_map` 第 0 次 inliers=0 → 按 1 次 M → 第 1 次 inliers=471 成功；收口回到世界 `bigmap_open=False`。**通过**。

3. **传送链**：`tp_goto.py xysg 幽湾白陵·简易节点` 全程只按 1 次 M（inliers 0→406），收口 `界面=world（世界则不按键）`。**未出现盲按 M**。注：落点坐标为 (3856,1038)，与点册 (7127,3866) 不符，属点册坐标与实测偏差，另行挂账。

4. **fly_sweep 短程两轮**（`fly_sweep_20261210_050444.log` 2 段/200m、`fly_sweep_20261210_050938.log` 3 段/400m）：边界收手 **0 次**、无乱按 M、无「坐骑掉了→空格×3」。第二轮实测坐骑 49.7 m/s，视觉碰撞取帧 47 成功/0 失败/撞障 1（`visual_stuck` @(3820,898)）。**两项新判据未自然触发**（这两轮不在红线上、姿态也没被判错），故改用函数级活体验证：

5. **F210/F211 函数级活体验证**（`temp\probe_f210_f211.py`，真实模块 + 真实视觉通道状态 + 构造时序，不动物角色）：

   - F211-A 视觉判走路 + 实测 20/40/40 m/s → 连续 3 拍全部返回 False、按键记录为空（否决生效、不按空格）；

   - F211-B 视觉判走路 + 实测 1 m/s → 第 2 拍走原恢复流程（`ensure_fly` 被调用），**原行为未被误杀**；

   - F211-C 视觉判飞行 → 零动作；

   - F210-A 通道 `hint=none`、`state=None` + 40 m/s → True（降权，日志正确）；

   - F210-B 5 m/s → False；F210-C 通道报遮挡 → False（真墙优先）。**三态全对**。



**BUG 修复（实机探针抓出来的）**

6. **F214** `aa_ui.probe()` 抓帧失败返回 `hits=[]`（list）而正常分支返回 dict，`bigmap_open()` 硬下标抛 `TypeError`，异常被 `mapsafe.map_state()` 吞成 `None` → `ensure_map()` 落「判不出」分支按 M。**这条会把 F209 刚堵掉的盲按 M 从缝里放回来**。已修：`probe()` 失败同构返回 dict、`bigmap_open()` 加类型守卫（非 dict → None）、`map_state()` 异常写日志。



**台账编号修正（口径反转，双向写）**

7. **旧口径作废**：`fly_sweep.py` 里红线降权曾注释成 `F212`、坐骑否决曾注释成 `F213`，**作废**，改回台账真号 **F210 / F211**（6 处注释）。

8. **F212 / F213 补登**：`F212` 实为 `fill_sweep.load_cov()` 实时黄层口径（原硬读已停写的 explored png → `tp_ring --all-tp` 开工 `FileNotFoundError`），`F213` 实为 `tp_ring` 的 xysg 坐标自检口径（`tp_truth` 换算只对 fls 成立）。两条早就在代码里，FEATURES 一直缺行，本轮补上，避免以后撞号。

9. 本轮新增修复登记为 **F214**（如上第 6 条）。



**自检**：`check_funcs.py` OK 178 / MISS 0；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0，报告 `output\自检报告_20261210_051928.md`。



**回滚**：`_backup_20261210_单实例+M键+红线+坐骑\`（F208~F211 六个文件）、`_backup_20261210_aa_ui_hits\aa_ui.py.bak`（F214）；本轮注释编号修正为纯注释改动，可直接按 diff 反向。



**未做 / 挂账**：①速度面板 ROI/OCR 判据仍未实现（老板给的最稳判据）；②`collide_learn.Advice/AvoidPlanner.get_advice()` 仍未接主巡航；③F210/F211 只在判据层验证过，**尚未在真红线/真丢坐骑现场跑过**；④点册 `幽湾白陵` 坐标与实传落点偏差待查。



## v69 2026-12-10 03:5x 单实例加固 + ensure_map 幂等 + 红线降权合流 + 坐骑误判否决



老板口径（12-10 凌晨）：「读索引，替我关掉多余 UI 实例，增加只能一个UI面板的限制」「修 ensure_map 的 M 键逻辑」「红线判据降权，不是有个学习碰撞的框架？」「坐骑丢失优先修…坐骑姿态会增加速度面板…走路姿态是没有面板的」



- **F208 只允许一个 UI 面板**

  - `助手界面.pyw` 尾部改用 `Global\\BlueStarHelper.UI.v1` 命名互斥体（跨解释器），另有 `temp/ui_instance.json` / `temp/ui_single.log` 留痕。

  - 有可见窗口 → 置前退出；无窗口且活过 60s → 清理僵尸后接管；刚启动不足 60s → 让位。

  - `启动界面.ps1` 删掉「按回车继续启动一个新窗口」分支；对「无窗口但有子进程」的 pythonw 认作壳进程跳过（杀壳会连带弄没子进程 UI）。

  - 现场：跑两次启动脚本，始终只有 PID 39640 一个可见窗口（PID 37976 为壳进程），日志 `[39640] 成为唯一实例（mutex dup=False port_ok=True）`。



- **F209 `mapsafe.ensure_map()` 幂等（两层职责分开）**

  - 函数内：大地图已开绝不按 M；`map_state()` 三态判图（`aa_ui.bigmap_open()` 标题/按钮强判据）。

  - 调用侧：传送链继续允许开图（M 图关联缩放、`tp_ring6.see()` 预测、`bring_in_view()`、第二级坐标确认），`allow_open=False` 供不需要地图的调用。

  - 按 M 走 `_open_map()` 限频 `OPEN_GAP=2.6s`；`tp_goto.goto()` 连续 2 次开图失败直接交上层兜底。



- **F210 红线降权并与学习碰撞合流**

  - 新增 `bound_visual_veto()`：视觉通道无遮挡 + `_vis_hits` 未增长 + 实测 ≥ 8.0 m/s 三条同时成立，红线 HARD 降为预警。

  - 否决点：`_at_boundary()` HARD 分支、`advance()` 的 HARD 收手与 `bound_dist_any` 贴界收手。

  - 视觉通道一旦报遮挡/近期真撞过，维持原红线判据。



- **F211 坐骑丢失误判否决（老板第 5 项）**

  - `flying_pose_guard()` 先用相邻两帧 `cur` 算瞬时速度（`POSE_VETO_DT=3.5s`），≥ `POSE_VETO_SPD=12.0` m/s 时视觉 walk/ride_land/贴地判据作废，不动坐骑。

  - 病根：`pose_state.detect()` 只数右下技能槽（≥3 判走路 / ≤1 判骑乘），飞行特效或切人 UI 一挡就数成走路，日志「姿态=走路（坐骑掉了/被取消）→ 空格×3」多为自扰。



- **证据**

  - `py_compile`：`fly_sweep.py` / `mapsafe.py` / `tp_goto.py` / `pose_state.py` 全部通过；`import fly_sweep` OK（`POSE_VETO_SPD=12.0`、`BOUND_VIS_VETO=True`）。

  - `check_funcs.py`：全部命中（F203 行锚点单元格被整体反引号包裹导致的首尾 MISS 已修，`block_thr` 默认值锚点按代码实际 `"50"` 校正）。

  - `selfcheck.py`：`PASS 5 / WARN 2 / FAIL 0`，结论「通过」；报告 `output\自检报告_20261210_035050.md`。

  - 根目录误登记项 `_backup_20261210_033014_单项_助手界面.pyw` 已移入备份目录。



- **未做（明确挂账）**

  - **速度面板判据未落地**：代码里目前完全没有「右下速度面板」ROI/OCR，需先抓「骑乘」「走路」两帧定标 ROI，才能作为比数槽更稳的第二判据；本轮只上了运动学否决。

  - `collide_learn.Advice / AvoidPlanner.get_advice()`、`set_bound_dist()` 仍未接入主巡航，红线尚未彻底降为软约束。

  - F208~F211 均未真机实跑（需游戏在线 + 界面重启加载新代码）。





## 2026-12-10 06:1x~06:40 F210 真机取证：抓出「降权从未生效」的三层病根并落地 F215~F218



- **起因**：老板要 F210（红线判据降权）唯一还缺的真机证据 —— 「专门看它是降权改道还是收手脱困」。当前 `live_pos.json` 位于 `xysg`（新芽山谷）`(3862,690)`、距红线 35.15m、`state=('HARD', 35.15, ...)`，是真红线现场。



- **结论（先给答案）**：**真机上既不是降权改道，也不是收手脱困 —— F210 的降权分支一次都没被真正走到。** 实际处置链是：`MAP_WARN_M=110m` 空中改道（`↪ MAP红线预警（距红线 66m）→ 空中改道 11°（朝内陆 281° 的切线）继续飞，不停手`）→ `BOUND_DETOUR_M=55m` 提前绕行 → 只有真正越过 45m 才判 HARD。而 zigzag 主循环每段由 `reach()` 精确封顶在「距界 - 45m」，飞到位就换道换向，**HARD 分支在正常扫描里结构性地几乎摸不到**；几轮真机日志里 `降权` 关键字 0 次、`到达地图边界` 出现的几次走的都是「收手不硬飞 → 沿边滑行 102/120m → 继续绕行」，不是降权。



- **病根一（规划层漏接，0m 静止死锁）**：F210 只降权了 `_at_boundary()` 与 `advance()`，`Pilot.reach()` 的 v18 MAP 封顶仍是旧口径 `r = min(r, dist - MAP_HARD_M)` 且**不看航向**。人一进到 45m 内，任何方向（含背离边界）都返回 0m → 主循环「前方不足 → 反向 → 仍不足 → 区域内已无可用航程，结束」，完成 0 段；人静止速度 0，`bound_visual_veto()` 又必然否决 → **越贴近边界越飞不起来**。061328 / 061404 / 061518 三轮真实复现（`--axis 96 / 276` 都是「前方不足 0m」）。

- **病根二（速度源常年为 0）**：`BOUND_VIS_VETO_SPD=8.0` 取的速度是 `_last_spd`，全项目只在 F211 姿态看门狗里赋值一处（`self._last_spd = _spd_pw`），受 `POSE_WATCH_EVERY` 节流、首拍恒 0、只在 cur 非空时写 → 真机链路长期 0，`>=8.0` 永远不成立。**F210 自上线起就没真正生效过**，上一轮「函数级活体验证通过」是因为手工传了 40 m/s。

- **病根三（`--axis` 未生效）**：`main` 开头硬编码 `axis = p0.h`，`--axis` 只写 `AXIS_PREF` 而主巡航不读 → 062332 轮传 `--axis 101` 实际按 `h=50` 飞，**定向冲界测试一直是假定向**，这也是拿不到现场证据的直接原因之一。



- **改动**

  - **F215**：新增 `BOUND_AWAY_DEG=70.0`；`reach()` 中航向与 `safe_deg` 夹角 ≤70° 判背离边界 → 不封顶；否则 `bound_visual_veto(None,"reach")` 为 True 时红线降权放行。

  - **F216**：`advance()` 在 `cur = read_pos()` 后按相邻两拍位移独立算 `self._spd_now=(t, m/s)`（0.2≤dt≤3.5s）；`bound_visual_veto()` 内 spd 为 None 时优先取 3.5s 内 `_spd_now`，过期回退 `_last_spd`；`_at_boundary()` 调用点改传 None。

  - **F217**：新增 `BOUND_MIN_LEG=40.0`；`(_md0-MAP_HARD_M) < 40` 且 `collide_learn.visual_hint()=="none"`（`_hint_ok`）时 `r = min(limit, max(r, 40))`，先飞起来再由降权每拍接管。

  - **F218**：`axis = p0.h if AXIS_PREF is None else float(AXIS_PREF) % 360.0`。



- **真机验证（实跑 9 轮，日志 `fly_sweep_20261210_061*.log` ~ `0632*.log`）**

  - 061714 `axis=276`：死锁解除，从「前方不足 0m」变为「反向 307° 可用 105m」并成功起飞，`完成 1 段`；随后 `⛔ 到达地图边界 @ (3864,686) 红线贴边34m → 收手不硬飞` → `沿边-切线1：推进 42m（合计 102m）` → `✔ 沿边滑行 102m 已离开贴边处 → 继续绕行（不传送）`。

  - 061930 `axis=101`：同形态，「收手不硬飞 + 沿边滑行 120m 继续绕行」，视觉统计 `撞障0 / hint none`（视觉通道确实无遮挡，本应触发降权，但速度源仍 0）。

  - 062137 / 062844 / 063031 / 063223 / 063421：均未进入 HARD，`边界收手 0 次（红线守卫 0 次）` —— 印证「zigzag 每段精确停在 45m 就换向，HARD 摸不到」。

  - **副作用（已处置）**：062538 轮脚本自行点了传送按钮（`[goto] 第1次 目标屏(796,670)` → `点传送按钮 (1394,835)`），传送后小地图不可见、定位连续失败；已强杀 `fly_sweep` 相关进程（pid 100572 / 71284），重新定位到 `(3997,6255)`。



- **证据**

  - `py_compile fly_sweep.py`：多轮 `COMPILE OK`。

  - 备份：`_backup_20261210_reach_veto\fly_sweep.py.bak`（403045 bytes，改前）。

  - 方向语义实测：`temp_grad.py` 沿 72 个方位各采 60m 算 `dist_at` 梯度 —— `(4158,6484)` 时 dist 最小方向 **325°**、最大 135°，`map_bound.probe()` 报 `safe_deg=142.9 / edge_deg=322.9`。~~当时判成「safe_deg 指向边界、与命名相反」~~ **（2026-12-10 06:53 撤销：误读了自己采的数据 —— 最远 145°↔safe 142.9、最近 325°↔edge 322.9，本来就一致；`selfcheck_safedeg.py` 实物复测 8/8 一致，命名没错）**。



- **未做（明确挂账）**

  - **降权日志仍未在真机打出过一次**：要拿到，必须让角色以 ≥8 m/s 真正越过 45m 线并持续飞行；当前 zigzag 结构性不越过，需专用「单向冲界」验证模式（见 DEV_NOTES 11.5）。

  - ~~`map_bound.safe_deg / edge_deg` 命名与语义相反（`safe_deg` 朝界）~~ **已撤销（2026-12-10 06:53）**：实物自检证明 `safe_deg`=朝环内更深处、`edge_deg`=`safe_deg+180`=朝最近红线，语义与命名一致，无需正名，F215 用 `safe_deg` 判背离边界也是对的。

  - **航向执行偏差 25°**：063421 轮计划方位 300°、推进 203m，但实际位移只朝 275°（`dx=14, dy=+162`），距界仅从 243m 降到 201m。`align()` 与实际位移不符，需单独立项。

  - `collide_learn.Advice / AvoidPlanner.get_advice()`、`set_bound_dist()` 仍未接入主巡航，红线未彻底降为软约束。



- **F219 长任务完成弹窗（2026-12-10 06:53 老板：「索引，把任务完成弹窗加入进去」）**

  - **口径**：跑一段时间的任务（扫图、取证、体检、归档）收尾必须有可见完成信号。老板会切到 Marvis 看进度，回来时终端早滚完，没有信号等于没跑完。

  - **新增 `tasknotify.py`**：`done(title, body, sub)` 双通道 —— ①`toast.notify(sec=0)` 右下角常驻浮窗，不夺前台；②`popup()` 用 `python -c` 起 DETACHED 子进程弹 `MessageBoxW`（`MB_TOPMOST|MB_SETFOREGROUND|MB_OK`），**主进程不阻塞**，`finally` 发完即退出；非 0 退出码走 `MB_ICONWARNING`。

  - **挂载**：`fly_sweep.py::__main__` 的 `run()` 收尾 `finally`，文案含区域 / 用时 / 退出码；提醒自身异常只打 `[warn]`，不影响任务结果与退出码。

  - **实测**：`popup pid=50784`、`toast pid=82224`，两通道均起窗成功。

  - **未做**：`tp_ring.py` / `fill_sweep.py` / `gap_sweep.py` 等独立脚本仍是各自 `toast.notify(sec=15)` 短浮窗，尚未统一收口到 `tasknotify.done()`。

  - 备份：`_backup_20261210_tasknotify\fly_sweep.py.bak`（407444 bytes，改前）。



- **坐标域 BUG：xysg 分区按错坐标派传送点，落地即「过远跳过」空转（2026-12-10 14:5x 巡检发现并修）**

  - **现场**：PID 75016（`gap_sweep.py --region xysg --run`，13:56 起）跑到 14:39 共 **115 次「过远，跳过」**、涂抹仅 35%→44.5%、9 格收获，8 个分区里多数「落地即全部过远」。

  - **根因**：`gap_sweep.teleports()` 对 xysg 走了「优先读 `nodes_xysg.json` 的 x/y」分支，而那份文件的 x/y 实际是 **(lat, lng)**（x=lat、y=lng），**也没有 8192 翻转**。`partition()` 于是拿错坐标算「未扫格↔传送点」距离，分区派错点，落地后目标全部 >2600m 阈值 → 跳过 → 空转。

  - **实证（8/8 命中，无可辩驳）**：`tp_truth.json` 的 `(lng, 8192-lat)` 与 goto 实际落地差 **17~48m**（幽湾白陵 29 / 帝那图姆 47 / 唤雷遗迹 33 / 风障山坞 17 / 缘岩山地 43 / 倚风林地 40 / 灰石遗迹 37 / 雾叶密林 48）；同点用 `nodes_xysg.json` 直接算则偏差 **2000~4300m**。且 `nodes[nm] == (tp_truth.lat, tp_truth.lng)`，即两个字段整体互换。

  - **修复**：`gap_sweep.teleports()` 统一世界坐标口径 `(lng, SIZE-lat)`，xysg 不再优先用 nodes；nodes 仅在 tp_truth 缺 lng/lat 时兜底，并同样按 `(ny, SIZE-nx)` 换算回世界域。docstring 同步改写。

  - **验证**：`py_compile` OK；离线 `partition()` 重算 —— 未扫格 146 格分配到 10 个分区，**最远 2549m、中位 808~1929m，无点仅 2 格**；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0。

  - **重启**：75016 已停，新 PID **81460**（14:47:36），新日志 `temp\gap_run_xysg_1450.log`。分区 1/10 缘岩山地·星脉节点 落地 `(5758,4378)`、**实际待扫 41 格、过远跳过 0 次**。

  - 备份：`_backup_20261210_坐标域修复\gap_sweep.py`（26589 bytes，改前）。

  - **挂账**：`tp_ring.py` / `node_plan.py` 同样读 `marks/nodes_<region>.json`，疑似同一坐标域问题，本轮未动，待单独立项核实。



- **补扫任务表混入红线外界外格，真机每格必撞界空转（2026-12-10 16:2x 巡检发现并修，F228）**

  - **现场**：PID 85972（`gap_sweep.py --region xysg --run`，16:00 起）到 16:25 共 **撞界 28 次、贴界放弃 6 次、传送脱困 2 次**，分区 1/9 只成 3 格、失败 5 格；撞界点固定在 `(6368,3054)`，而待扫目标一路指向 `(7296,5248)`、`(7552,4224)`、`(7552,4480)`、`(7552,4736)`。

  - **根因**：`gap_sweep.unswept_cells()` 只按 `region_map` 的 outline（AP 区块划分线）+ margin 60m 筛格，**没有官方红线判据**；而主链 `fly_sweep.bound_dist_any()` 早有实测定论——outline 不是真实可飞边界（181 个顶点对官方红线中位偏差 321.8m、90% 顶点差 >100m）。于是红线外 100~260m 的格被当成「待扫」派下去，飞机飞到红线即撞，必「贴界放弃」，每格白飞 30~90s。

  - **实证**：官方距离场 `maps/map_bound_xysg_1024.npz` 采样——撞界点 `(6660,5100)`/`(6726,4278)` 均 **+4.88m**（正贴线）；待扫格 `(7040,5504)` **-101m**、`(7296,4480)` **-171m**、`(7552,4224)` **-249m**、`(7552,4736)` **-262m**（全在界外）。修前离线重算待扫大格 **100 格，其中 95 格格心在界外**（中位 -207m、最深 -443m）。

  - **修复**：`unswept_cells()` 增 `red_margin` 参数（默认 **45m** = `map_bound.HARD_M` 硬停线），对格中心 + 格内 4 个内缩角点取最小距红线值，<45m 直接剔除并打印剔除数；距离场不可用时按原 outline 逻辑降级。

  - **阈值取舍实测**：45m→留 1 格（残格 `(2432,1920)`，格心距红线 77.5m，可安全扫）；60m→0 格（把这格也丢掉）；90m→0 格。故取 45。

  - **验证**：`py_compile` OK；离线重算剔除 452 个必撞界格；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0；坐标系交叉核对（涂抹层 vs 红线环 IoU 0.718 为原样最佳，7 种翻转/转置假设均更差，最佳位移仅 -16px≈38m）→ 排除坐标域错位，**xysg 环内未涂抹仅 4.76%，界内确已接近扫完**。

  - 备份：`gap_sweep.py.bak_20261210_163005_红线过滤`（30209 bytes，改前）。

  - **挂账**：环内未涂抹里 47.1% 落在距红线 0~45m 硬停带（脚本不飞）、24.5% 落在 60~110m 的零散小块，被 256m 大格 + thresh 0.15 吸收（格内均值不足 15% 不算缺口）；若要榨干需另调 cell_m/thresh，本轮未动。



- **跨区误扫整轮空转：--region 与游戏当前区域不一致没人拦（2026-12-10 20:2x 巡检发现并修，F234）**

  - **现场**：19:11 起 `gap_sweep.py --region fls --run`（日志 `temp\gap_run_fls_201051.log`，104 分钟自动限时）40 秒内连续出「传送到 贡多洛镇·简易节点 失败，跳过分区」「[goto] 第1次/第2次开图失败」「连续两次拿不到可用大地图 → 放弃本次传送，交上层兜底」，分区 4/15、5/15 全部跳过，整轮零产出收尾；`gap_run_fls_201051.err` 为空，无 Traceback。

  - **取证**：日志 `[地图判定] 大地图已开、配准不过 → 不按 M`（`mapsafe.py:244`）；`temp\sift_fls_*_boot_*.json` 全部 `s=0.0 / inliers=9~38 / good≈450`，而历史正常帧为 `s=0.3906 inliers=2041`、`s=1.48307 inliers=418`。图上确为大地图（`aa_gap_0_boot_bm0.png` 等三张无遮挡），说明不是「图没开」而是「底图对不上」。

  - **根因**：`main()` 里 `region = a.region or st.get("region") or "fls"`，AP 未定位时 `ap_state()` 返回 `region=None`，于是 region 完全由命令行决定；但角色其实还停在新芽山谷。拿 fls 底图去配 xysg 画面，SIFT 全错配 → `ensure_map` 必失败 → 每个传送点两次失败即跳区 → 空转。**区域不是靠猜的，得先验。**

  - **修复**：新增 `region_selfcheck(region, log)`：先用目标区 `ensure_map` 配一次，失败就按 `xysg / fls / xll` 逐区 `sift` 试探，命中别区返回该区代号；`main()` 的 `--run` 分支在 `run_plan` 之前调用，命中不一致直接打印并 `return 2`（不传送、不空转）。全都配不上时返回 ""，按原流程继续（不误伤地图没开/画面异常）。

  - **实测**：`gap_sweep.py --region fls --run --minutes 1` → `[区域自检] 目标区 fls 配不上，但 xysg 底图对上了 inliers=478` → `[gap] 当前游戏地图是「新芽山谷」，与 --region「弗利斯城邦」不一致（F234）：本轮不空转，请先把角色切到「弗利斯城邦」再跑`，rc=2。

  - **验证**：`py_compile` rc=0；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0（报告 `output\自检报告_20261210_202311.md`）。

  - 备份：`gap_sweep.py.bak_20261210_2027_F234`（34475 bytes，改前）。

  - **挂账**：跨区补扫仍无自动化——`tp_goto` 只在同区内传送，把角色从 xysg 弄到 fls 得靠游戏内跨区手段，本轮未动；xysg 侧 `--dry-run` 已 0 未扫大格，fls 侧 141 格待扫但必须先切区。



- **F237：F236 的 F10 急停守护在 gap 补扫进程里从未真正生效（2026-12-10 21:4x 巡检发现并修）**

  - **现场**：本轮巡检跑 `gap_sweep.py --region xysg --dry-run --json` 复核收官态，输出首行即

    `[warn] F10 急停守护启动失败（不影响本次扫描）: name 'F' is not defined` —— 每轮 gap 启动都会吐这句，等于 F236 第①条没生效。

  - **根因**：`gap_sweep.py:459` 的 `import fly_sweep as F` 落在 `run_plan()` 函数体内（局部作用域）；

    `main()` 里的 `try: F.start_panic_watch()` 在模块级解析不到 `F` → 必抛 `NameError`，被 `except` 吞成一行 warn 后继续跑。

    结论：gap 补扫/环扫进程**仍无任何 F10 监听者**，F236 声称的『所有独立扫图入口自带守护』只在台账上成立。

  - **修复**：`main()` 的该 try 块内补 `import fly_sweep as F`（延迟导入，避免与 fly_sweep 循环导入），加注释说明 F236 是改名/作用域坑。

  - **验证**：`py_compile gap_sweep.py` rc=0；复跑 `--region xysg --dry-run` —— warn 消失，守护线程正常启动、dry-run 结论不变

    （红线外剔除 438 格 / 未扫大格 0 个 / 涂抹 53.01%）；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0（`output\自检报告_20261210_214330.md`）。

  - 备份：`_backup_20261210_F237_F局部导入\gap_sweep.py`（37665 bytes，改前）。

  - **未验证**：真机按 F10 实测（需老板现场按键），本轮未启动真机扫荡。

  - **挂账**：`tp_ring.py` / `tp_ring6.py` / `tp_ring_live.py` 三个入口的 `F.start_panic_watch()` 是否同样踩局部导入坑，

    本轮只核了 gap_sweep 一个（dry-run 有真实现场），其余待逐个 dry-run 复验。



- **F238：第二章（fls）地图 boss 点被画成闪光星彩图标（2026-12-10 23:3x 老板反馈，23:5x~00:2x 修复）**

  - **现场**：老板「我看到 UI 助手第二章的地图，把 boss 点标注成闪光星彩图标了」。

  - **先定区域**：`fls = tc-101000 = 弗利斯城邦 = 第二张图`（`mapdata.py` 注释 / `mapcore/bsm/mapdata.py` 的 `REGIONS` / `tp_truth.json::maps` 三处互证）；

    `xysg = 新芽山谷 = 第一张图`。老板说的"第二章"就是 `fls`。

  - **三类原因逐条取证**：

    ①**识别误判（排除）**：`sparkle_judge.Judge` 阈值虽松（`PURPLE_MIN=0.02`、`TPL_PASS=0.88`、近距通道再放宽），但离线复跑 fls boss 现场帧 17 帧 **0 命中**、

      7 张 fls/xysg 大地图截图 **0 命中**、`marks/sparkle_map`(326) + `sparkle_track_map`(247) 共 573 张历史截图**仅 1 命中**，

      该命中放大目视为紫色五角星 + 黄色轮廓光的普通可采集闪光（有"81m"距离和绿色方向箭头、无 boss 名称），**不是 boss 徽记**。

    ②**绘制/数据层覆盖（真实原因）**：fls 今日 3 个星彩落点距最近 boss 分别 **2.78m / 9.46m / 14.86m**，

      距最近官方「闪光调查点」却分别 **150.89m / 270.49m / 543.19m** —— 落点不在闪光点上，是压在 boss 身边。

      而 `embed_map.py:1199` 旧 `render()` 顺序是「传送点先画 → 星彩后 paste 透明爱心」，`draw_clusters()` 里对 boss/POI **零避让**；

      图标固定像素（`ICON_BASE=34~ICON_MAX=60`），contain 全图 zoom 0.0806 下 1px≈2.69m，34px 图标半径≈45m、簇放大更远 → 必然把 boss 标记吃掉。

    ③**图标资源被换（排除）**：全项目检索未见 boss/POI 图标指向 `assets/flash_icon_hd.png`；`POIIndex` 里 category「地区首领」12 点名称齐全，渲染表未被动过。

  - **数据层证据（只读）**：原始 `sparkle_live.jsonl` fls 27 条；30m 内贴 boss 应排除 **4 条**：`09:53:21 (3932,5692)`→炎鬃霸主 2.78m、

    `10:05:58 (3910,5696)`→炎鬃霸主 9.11m（旧逻辑被 100m 合并吞掉）、`10:08:25 (5342,784)`→雷冠牦 14.86m、`10:27:14 (5058,1932)`→利牙虎 9.46m。

  - **修法（最小改动，两道闸互补）**：

    ①世界层：新增 `POI_GUARD_M=30.0`(≈98.3 画布单位) / `POI_GUARD_CATS=("地区首领",)` / `POI_GUARD_EXEMPT_CATS=("闪光调查点",)`，

      保护点直接取地图自己在用的 `mapcore/bsm/poi.POIIndex`（同一 8192 画布口径，不引入第二套 lng/lat 换算）；

      `sparkle_canvas_points()` 的 log / track / live 三路入口各加一次 `_poi_guard_hit()`，命中即不输出并记明细（`src` + `poi` + `d_m`）。

    ②屏幕层：`draw_clusters()` 加 `guard_pts/dropped`，图标真正要贴的位置（含二次合并 + 相邻外推之后）若压到 boss 屏幕坐标就**整簇不画**；

      因为图标是固定像素，缩放一变世界覆盖范围就变，光靠 30m 世界圈挡不住 contain 全图。

    ③绘制顺序：`render()` 改为「星彩簇 → 传送点 → 玩家 → HUD」，POI 图标永远压在星彩上面（兜漏网点）。

    ④可解释性：`sparkle_state_summary()` 增 `poi_block` / `poi_block_rows`，UI 覆盖比例 Label 追加「｜避 boss N」（只 >0 时出现，避免常态加长），

      老板能区分"没识别到星彩"和"识别到了但压在 boss 上、故意没画"。

  - **修后证据（只读，脚本复跑）**：fls 今日落点 3 → **1**（余点 `(2546,3678)` 距最近 boss 366.23m）；今日避 boss **4** 点、含历史避 4 点；

    xysg 今日 1、避 0，含历史 46、避 5。渲染级复刻 930×660 全图：**修前 fls boss 12 个里被星彩图标覆盖 3 个**（雷冠牦 screen[430.5,67.1] / 炎鬃霸主[317.2,458.0] / 利牙虎[407.1,158.1]，图标 size=34 正压其上）

    → **修后 0 个**；xysg 修前 0 / 修后 0（含历史视图屏幕层再丢 3 簇：`boss:钻山蜥 n=6`、`boss:怯影之翼 n=2`、`boss:森彩灵蝶 n=1`）。

    真实 `MapSource.render()` 冒烟：fls/xysg × 两 zoom 全 OK（不放机器、不启动游戏）。

  - **校验**：`py_compile` embed_map.py + 助手界面.pyw OK；`check_funcs.py` OK 201 / MISS 0；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0；`feat_index.py F238` 可反查。

  - 备份：`_backup_20261210_F238_boss点误标星彩`（6 文件，改前）。

  - **未验证**：UI 地图页目视 + 真机 —— 老板现场打开助手地图看第二章 boss 点是否露出；本轮未启动真机扫荡、未操作游戏。

  - **挂账**：①xysg 含历史视图仍有 3 簇被屏幕层丢弃，是否改为"簇图标朝远离 boss 方向偏移"而不是整簇不画，待老板看效果再定；

    ②`mapcore/bsm/sparkle.py` 那条老链路（只读 `sparkle_log.jsonl`，默认 `xysg`）没有加同样的 boss 保护，当前 UI 地图不走它，暂未动。



## 2026-12-11 11:3x · 改：F239 v2 禁飞圈按老板截图重新标定（圈心 (4096,4096) r700 → (3851,4071) r585）



- **起因**：老板 4 张截图 + 「游戏也大概在这附近，我用红色画笔圈起来的地方就是地图中心」——v1 的圈是我用「真机卡点反推」出来的，没有拿截图当权威，属于口径错。

- **标定方法（可复现）**：

  ①拼 `mapcore/maps/tiles/xysg` 8192 底图 → 缩 2048；

  ②对 `地图中心问题4.jpg`（1581×880，红圈最清晰）先用 inpaint 擦红笔（红线当特征会污染匹配），再 SIFT + RANSAC 配准：good 1452 / 内点 **1409**、RMS **0.23px(base2048)≈0.9 世界单位**、纯平移 `scale=0.5421`（1 截图px=**2.168** 世界单位）；

  ③红笔外接圆映射到世界：圆心 `(3867.5,4014.4)`、半径 `822.5`——手画圈偏大，**只取位置不取半径**；

  ④半径改从底图蓝色漩涡本体量：`B>G+8 && B>R+12` 连通域面积 **564823 px²**、质心 `(3876.0,4022.4)`、bbox `x[3296,4352] y[3516,4574]`、最小外接圆 `(3850.8,4070.9) r=576.3`；

  ⑤落库 `r=585`（576.3 + 8.7m 余量），有效绕飞半径 585 + `NOFLY_PAD` 40 = **625m**。

- **旧圈到底错在哪**：`(4096,4096)` 相对漩涡质心偏东南 (220,74)m；更关键的是掩膜最远点距旧圈心 **801.4m > 旧半径 700m**——旧圈**没盖全漩涡**，同时又多盖了东南侧约 0.3km² 可飞水面。"地图几何中心不可飞"这句本身没错（(4096,4096) 在新圈内、距新圈心 339m），错的是把「中心」当成了漩涡圆心。

- **改动范围（最小）**：只改 `marks/nofly_xysg.json`（圈心/半径/`src`/`evidence` 全重写）+ `fly_sweep.py` 一句注释（原文写死 "xysg 中心 r=700m"）。`nofly_zone.py`、四道闸、`fill_sweep`、`gap_sweep` **零改动**。

- **自测（纯计算，不碰游戏）**：圈心/红圈中心/掩膜质心/地图中心 (4096,4096) 均 hit，`out_dist` −585 / −526 / −530 / −338.7；掩膜最远点 (4426.8,4070.9) hit 且 out −9.2（边界内，证明 585 盖满）；bbox 四角 + 三处旧卡点 + 起点 (4008,4906) + (6000,4096) 全部不命中（最紧的卡点 B 在 pad40 下仍留 45.3m）；从 (3000,4071) 向东 2500m 穿圈 → 改向 `312.7°`（−47.3° 北绕）；正圆心处 `escape_deg` 返回 `(None, zone)`，走既有「反向逃逸」兜底，非缺陷。

- **校验**：`py_compile` fly_sweep / nofly_zone / fill_sweep / gap_sweep 全 OK；`check_funcs.py` **OK 203 / MISS 0**；`selfcheck.py` **PASS 5 / WARN 2 / FAIL 0**（`output\自检报告_20261211_111015.md`）；`feat_index.py F239` 命中；`gap_sweep --region xysg --dry-run` → 红线外剔除 570 格、**禁飞区剔除 2 格**（与 v1 同）。

- **备份**：`_backup_20261211_nofly_v2`（nofly_xysg.json + fly_sweep.py + 四本台账 + 任务日志，共 7 文件）。

- **未验证**：①真机一键扫荡绕飞效果（本轮尚未点「开始」）；②三处旧真机卡点 (4154,4662)/(4244,4614)/(4156,4684) 距新圈心 702.8/702.4/723.8m、**在新圈外**，说明 08:22 那次中心停滞**另有病根**（地形海拔/气流/别的圈），待真机复测定位——本轮未验证，不作结论。

- **挂账**：①三处旧卡点的真实成因（最可能是中心南侧地形抬升带，不是漩涡本体）；②若真机复现"圈外也 0.0m/s"，则 F239 之外要新开一条（撞界/海拔）条目，不要再拿禁飞圈背锅。



## 2026-12-11 15:0x · 改：F240 扫荡路线改固定巡回线（方案 A，起点→终点，传送门只当中途站）



- **老板口径**：「索引，方案 A，备份目前的，然后以这个方案改变路线，设计一个巡回路线，从起点到终点，传送门是中途站。改之前分析清楚。」——即否掉「按传送点分割区域 + 区内就近/随机扫」，改成一条**固定巡回线**，传送门降级为换乘节点。

- **索引结论（改前现状）**：①`gap_sweep.py` 的 `unswept_cells()` 出未扫大格 → `partition(cells, tps, max_assign=2600)` **按最近传送点归桶**、按区内未扫格数降序 → `run_plan()` 逐区「传送到该区传送点 → 只扫该区格」；②`node_plan.py` 是 F112 的「以传送点为基点切区块」判定层（Voronoi 分区），`REQUIREMENTS.md` 第 940 行明确「区块＝以传送门为基点的分区，不重新定义」；③`fill_sweep.pick_chain()` 是**就近串行链**（补扫小四处飞），`tp_ring.py` 是「某传送点半径内环扫」，都不提供「整图一条线」的能力；④`tp_points.json` 只登记老板点名的低空/高空点，不含路线顺序。**即现状的最小作业单元是「传送点辖区」，跨辖区必然重传一次**。

- **为什么必须改**：按辖区作业时，每换一个辖区就多一次传送 + 一次落地重定位 + 一次 `wait_fix`；fls 135 格被切成 **16 个辖区 = 16 次传送**，而辖区内又是「按到传送点距离升序」这种伪随机顺序，飞行里程 73054m、每格转场 541m。真实待扫区本身是连片的，切成 16 片纯属分区规则的副作用。

- **改法**：新增纯计算模块 `tour_route.py`（不计键鼠、不 import 主链，`_selftest` 可离线跑）：`serpentine`（PCA 主轴分带蛇形，避免来回横跳）→ `nearest_chain`（有起点时按最近邻接链）→ `two_opt`（开放路径 2-opt，不闭合回首站）→ `insert_transfers`（**只有超距/穿禁飞圈才插传送门**）→ `plan/fmt`。`gap_sweep.py` 加 `--route {tour,park}`（默认 tour）、`--start/--end/--transfer/--stretch`、`tour_groups()`（巡回线在传送门处切段，首段 `__HERE__` 原地起飞），`--json` 额外落 `marks/tour_<region>.json` 存完整 stops/legs/stats；旧 `partition()` 与 `--route park` 全量保留。

- **换乘口径（改过一次）**：初版要求「绕行总里程 < 直线」，结果两图都是 0 个换乘门（xysg 还剩 3 段超 1500m 硬飞）。改为「超 `transfer_m` 就找门，`score=d(a,tp)+d(tp,b)+tp_penalty` 最小且两跳 ≤ `reach_m`、`score ≤ d×max_stretch` 即插」，符合「传送门是中途站、超安全直飞距离就换乘、不硬飞三千米」的语义。

- **量化对比（`temp\cmp.log`，两图 dry-run 真值，假设每格 70s / 飞行 12m/s / 传送 25s）**：

  | 图 | 未扫格 | 旧分区：传送/飞行/转场/粗估 | 方案 A：传送/飞行/转场/粗估 | 差 |

  |---|---|---|---|---|

  | xysg | 15（涂抹 40.94%） | 4 次 / 5884m / 392m / 27 分 | 3 次 / 3134m / 209m / 23 分 | 传送 −1、飞行 −2.75km、−4 分 |

  | fls | 135（涂抹 11.57%） | **16 次** / 73054m / 541m / 266 分 | **0 次** / 44958m / 333m / 220 分 | 传送 −16、飞行 −28.10km、−46 分 |

- **结构自测**：xysg 15 格 → 4 段（here→巨刺凶鸟→雾叶密林·星脉节点→灰石遗迹·简易节点，[1,6,1,7]，段内最大跳 362m）；fls 135 格 → 1 段（here，最大跳 1305m）；切段后坐标序列与 `stops` 数量/顺序完全一致（`temp\check_tour.py` PASS）。

- **兼容性**：UI 命令不带 `--route` → 自动 tour；`_gap_unswept()` 靠 `gap_plan_<reg>.json::parts` 计格数，`tour_groups()` 产出的 `parts` 结构同构（teleport/xy/kind/cells），判「未扫格归零」依旧成立，**本轮不动 `助手界面.pyw`**。

- **校验**：`py_compile` gap_sweep / tour_route OK；`check_funcs.py` **OK 203 / MISS 0**；`selfcheck.py` **PASS 5 / WARN 2 / FAIL 0**；`feat_index.py F240` 命中；`gap_sweep --region xysg|fls --dry-run` 正常出路线表，`--route park` 回退输出与改前一致（xysg 4 个辖区 7/6/1/1 格）。

- **备份**：`_backup_20261211_tourA`（gap_sweep.py、fill_sweep.py、tp_ring.py、node_plan.py、FEATURES/CHANGELOG/DEV_NOTES/REQUIREMENTS、任务日志_20261211.md，共 9 文件）。

- **未验证**：真机一键扫荡走巡回线（本轮只到 dry-run 与纯计算自测）。特别待看：①xysg 第 8 站→雾叶密林·星脉节点 2310m、fls 第 65 站→(2688,4480) 1305m 这两段长航段的实际耗时与失锁率；②换乘门落地后 `wait_fix` 重新定稳再起飞是否仍成立（沿用 run_plan 原护栏，逻辑未动）。

- **挂账**：①`助手界面.pyw` 的 `_gap_unswept()` 文案仍写「辖区」，语义已是「段」，纯文案待顺手改；②巡回线目前只按距离/禁飞圈优化，未纳入地形海拔与已知卡点（`collide_learn`），下一步可把卡点当软禁飞区接进 `insert_transfers`。



## 2026-12-11 21:4x~23:1x · 改：F241-F245 阶段A（模板命名纠错 / 定位入口 / 倍率振荡 / 面板点名通道 / 分块截图工具）



- **老板口径**：「修订传送点/BOSS 点命名错误、修复定位入口、净化模板池、补全所有 BOSS 点位专属图标模板、打通面板点名通道，并产出可人工核验的 BOSS 点位报告图」；本轮只做阶段A，红线：**不启动真机扫荡、不操作游戏设备**，截图脚本只写不运行。

- **改前索引（三份取证，均已落盘 `output`）**：

  ① `tp_map.py:176-180` 六张模板全部来自 2 张用户标注截图的 6 个手工坐标，名字按截图顺序随手起（`boss_a`~`boss_e` / `blue_crystal`），与真实语义**无一处对得上**；

  ② SIFT 反推（拿每个裁片回原图重定位，看它落在哪个图标上）：`boss_a`=迷迹森林·星脉节点、`boss_d`=残迹深涧·简易节点、`boss_e`=沐风小径·简易节点（**三张都是普通传送点**，却被当 BOSS 锚点用）、`boss_b`=铁鬃霸主、`boss_c`=角斗蜥、`blue_crystal`=幻域兽·柯瑞夏（后三张才是真 BOSS）；

  ③ 色相旁证：`node_miji` G=88.2%、`node_mufeng` G=93.3%、`node_canji` Y=79.3%（绿色/黄色 = 普通点），`boss_tiezong` R18.6/Y51.4、`boss_jiaodouxi` R45.9（红/黄 = BOSS），通用 `tp_node` G=93.6% —— 与反推结论一致。

- **为什么必须改**：`tp_goto._anchor()` 的 `same_group(want="boss")` 只判 `k.startswith("boss")` → 三张普通点模板全被当成 BOSS 图标候选。`goto` 巨刺凶鸟报 `far:boss_e 偏差473.3px` 正是这个：真图标在中心 ±60px 全部 < `SCORE_MIN(0.62)`，全帧唯一 PASS 的是 477px 外的普通点 `node_mufeng`，于是"锚定"到普通点上、点开普通点面板、等不到传送按钮、白跑一轮。

- **改动一：命名按语义重建（F241）**



  | 旧名 | 新名 | 真实语义 | 类别 |

  |---|---|---|---|

  | `boss_a` | `node_miji` | 迷迹森林·星脉节点 | 普通传送点（绿） |

  | `boss_b` | `boss_tiezong` | 铁鬃霸主 | BOSS（可传送） |

  | `boss_c` | `boss_jiaodouxi` | 角斗蜥 | BOSS（可传送） |

  | `boss_d` | `node_canji` | 残迹深涧·简易节点 | 普通传送点（黄） |

  | `boss_e` | `node_mufeng` | 沐风小径·简易节点 | 普通传送点（绿） |

  | `blue_crystal` | `boss_koruixia` | 幻域兽·柯瑞夏 | BOSS（可传送） |



  `USER_SRC` 直接改新名，`build()` 重新生成 6 张 68×68 模板（仍走 `red_mask()` + 7×7 膨胀抹掉用户红圈线）；旧 `.png` 移入 `templates/_legacy/` 存档，`load_tpl()` 只读 `templates` 顶层 → **模板池物理净化**，顶层再无伪 boss 名。

- **改动二：旧名兼容映射（F241）** `LEGACY_ALIAS` 六条 + `resolve_kind()`；`tpl_path()` 三级解析（新名 → 旧名归一 → `_legacy` 存档）；新增 `KIND_CN` 中文口径与 `kind_cn()`，清单/日志/报告不再各写一套中文。`tp_goto.same_group()` 先 `resolve_kind()` 归一，历史日志/外部配置里的旧名仍能对组；`_zoomprobe.load_tpl()` 改走 `tpl_path()`，旧调用 `load_tpl("tp_blue_crystal.png")` 不用改。

- **改动三：分组语义随之纠正（F241 连带）** `same_group` 现为 `want="t5"` → `k=="t5" or k.startswith("node")`；`want="boss"` → 只剩 `k.startswith("boss")`（三张伪 boss 全部出组）。`tp_teleport.GOLD_BOSS_TPL` 由 `("boss_e",)` 清空为 `()` —— 旧口径把 `node_mufeng` 当"金色强敌"排除，与改名后语义冲突；现在金色强敌靠 `panel_btn != "传送"` 在名册层就被挡住，不需要按模板名硬排除（`:486` 那块代码保留但恒空转）。

- **改动四：定位入口改三层兜底（F242）** `gap_sweep.ap_state()` 原来只读本进程 `locate_source.last_local_ok()`，而 UI 侧 `read_local_follow()` 有抓帧 / `temp/live_pos.json` / 本进程缓存三层。起点段 `wait_fix(12s)` 后仍读不到就跳过，日志表现就是 `AP：None(xysg) 位置(-,-) fix=False` + 「起点段未定位跳过」。现在 `ap_state()` 直接 `pos = _LS.read_local_follow()`，返回字段（`fix/x/y/region/region_name/state/source/age`）保持字典兼容，调用方零改动。

- **改动五：倍率两档振荡（F243）** `at_work()` 改按**档号**判：`s_to_rank(s) == work_rank` 即算工作档（以 `truth()["ladder"]` 最近档为准），只有显式传 `tol` 才走旧尺度门禁；`to_work()` 里 `min(n, MAX_NOTCH) or 1` 改成 `if n <= 0:` 直接返回 0 —— 旧写法 `n==0`（本就在工作档）也会强滚一格，两档之间来回弹。

- **改动六：BOSS 类传送走面板点名通道（F244）** `tp_goto._boss_panel(zone, name)` 读 `tp_truth.boss_teleports`，按名字取 `panel_btn` / `status`（缺省 "传送" / "ok"），两者都达标才 `ok=True`；主流程 `:311` 面板通过就把 `(px, py, "panel")` 放进候选，命中后日志打 `点击来源=%s`（`panel` / `icon`）；面板不给点名才退回图标锚定。`tp_teleport` 侧 `:352` 准入同步改为 `panel_btn == "传送"` 且 `status == "ok"`。

- **交付一：BOSS 点位清单** `output\BOSS点位清单_20261211.md`（数据源 `marks/tp_truth.json` v2.3 / 2026-12-06）：xysg 5 + fls 4 = **9 个可传送 BOSS**，全部 `panel_btn=传送`、`status=ok`；有专属模板 **3**（铁鬃霸主、角斗蜥、柯瑞夏），缺口 **6**（xysg：巨刺凶鸟、怯影之翼、森彩灵蝶；fls：阿玛尔蒂亚、炎鬃霸主、雷冠牦）。附普通传送点 24 个（两图各 12）供核对，并明写「这些不是 BOSS，旧版有三张曾被当 BOSS 锚点」。

- **交付二：分块截图脚本** `mapshot_tiles.py`（**只写不运行**）：`--zone / --rank / --overlap / --rows / --cols / --out / --full / --no-home / --register / --max-tiles / --close / --dry-run`；`view_s(rank) = 0.5 / tp_map.view_scale(rank)`，按底图 4096px + 视口 `MAP_BOX(110,110,1490,845)` 自动算行列；流程 `ensure_map → home_view 归零左上 → 蛇形 pan_to 铺块 → F._shot 裁剪存 temp/mapshot/<zone>/<zone>_rXX_cYY.jpg` + `index.json`（每块视口偏移、`edge_stop`、可选 `reg.map_rect` 底图矩形）。`--dry-run` 实测：xysg rank6 → `s=0.93665`、7×4 块、步长 (1035,551)；fls rank4 → `s=0.71807`、6×3 块；两图均按 0.25 重叠。

- **校验（真实输出）**：`py_compile` 核心 8 文件 + `mapshot_tiles.py` OK；`check_funcs.py` **OK 209 / MISS 0**；`feat_index.py --md` 功能清单 **生效 209 / 合计 232**；`selfcheck.py` **PASS 5 / WARN 2 / FAIL 0**（`output\自检报告_20261211_230624.md`：252 个活代码文件全编译通过、关联树 209 项覆盖 103 文件、记账完整性 PASS）。首轮 check_funcs 曾报 F242/F244 锚点 MISS，按源码真实文本（`pos = _LS.read_local_follow()` / `def _boss_panel(zone, name):` / `点击来源=%s`）修正后归零。

- **备份**：`_backup_20261211_bosstpl`（整目录基线 381 文件 / templates 13 / marks 49，`MANIFEST.txt` 记录）。已核验备份内 6 张旧模板仍是旧名、`tp_map.py` 仍是改前版（`USER_SRC` 无新名、无 `LEGACY_ALIAS`）。另单点补备份 `output\任务日志_20261211.md`（原备份按规则排除 `output/`）。

- **未验证（如实写）**：①四项改动**全部未上真机**，本轮按红线只做离线改造与校验；②`mapshot_tiles.py` **一次都没运行过**（只到 `py_compile` + `--dry-run` 打印计划）；③面板点名通道依赖 `tp_truth.boss_teleports` 的 `panel_btn` 真值与游戏当前 UI 文案一致，未复核实机面板；④6 个缺模板 BOSS 目前只能靠面板点名，仍无图标锚定能力。

- **挂账**：①6 张缺口 BOSS 模板待用 `mapshot_tiles.py` 取清晰帧后再标定；②`tp_goto._anchor()` 仍保留"同组都不在 `ANCHOR_PX` 内就允许任意种类"的旧口子（v32 实测所迫），面板点名通道上线后建议收紧；③`bak_tp_*.py`、`_before_check.py`、`collide_learn.py` 自测数据里的旧名字仍在（历史快照 / 假数据 `boss_A`，非活模板名），不动。



- **F249：配准解「看着够数其实错位」的判定与二次视觉更正（v51，2026-12-12 14:01）**

  - **现场**：老板问「出错后能不能再提取一次视觉图标判定、再次更正」。复盘雷冠牦两帧——10:58 失败帧

    `pts=(882,221)`、`ox≈-2313.9`、inliers=253，点空后 51.9s 止损；12:54 成功帧 `ox≈-2395.6`、

    inliers=534、`pts=(800.4,449.9)`，点击弹面板。y 方向两帧几乎一致（`oy≈-370`），**只有 x 差 82px**。

  - **结论纠偏**：`tp_truth.json` 的雷冠牦真值本身是对的。底图 `fls_z7_d2.png` 上 `(2671.71,416.34)`

    正落图标中心（误差 0px）；工作档下 `pts=(800.4,449.9)` 带 BOX 反算 `(2671.7,416.1)`，误差 0.2px。

    F248 写的「真值偏约 160 单位 / py 需 +160」**作废**——那是手算 `s*真值+ox` 漏加 `BOX` 造成的假偏差

    （约 110px 屏幕位移），「真值抬高」与「漏加 BOX」在 `s≈1.483` 下互相抵消，才一度看起来"修好了"。

  - **改动**：①`reg_sift.py` 增 `in_ratio/cover/med/span` 四个质量字段（旧字段一字不动）；

    ②`mapsafe.trust()/trust_text()` 按标定阈值判可信（`cover≥5`、`med≤2.0`、`span≥0.50`，`in_ratio` 仅观测）；

    ③`tp_ring6.see()` 增 `retry_trust`，解不可信就重截一帧重配，好转则换用、否则标 `q.ok=False`；

    ④`tp_goto._refix()` 用本帧真实图标与真值投影一对一配对反推平移（≥3 对 / `MAD≤18` / 位移≤180），

    在 `far:*` 或 `q.ok=False` 时二次更正并重锚，落点经 `_grp_ok()` 同组过滤；

    ⑤点图标后无传送按钮改为**就地二次更正重试**，不再整轮重开图。

  - **标定实测**（`temp/calib_trust.py`，12 帧历史 fls 截图重跑同一算法）：成功帧 `in_ratio 0.090~0.173 /

    cover 8~9 / med 0.68~0.74 / span 0.79~0.91`；退化帧 `in_ratio 0.076~0.152 / cover 1 / span ≤0.001`。

    → **`in_ratio` 区分不了好坏帧，改判据前差点用它当硬门禁**（会误杀 100% 正常帧），已改为只记录。

  - **校验**：`py_compile` 4 文件 OK；`_refix` 桩测试 6/6 通过（含 82px 平移、2 对拒绝、矛盾拒绝、

    300px 拒绝、BOX 外 UI 剔除）；`check_funcs.py` OK 212 / MISS 0；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0。

  - **未验证**：**未上真机**；10:58 失败帧截图已不可得，`cover/med` 在局部解上的取值是推断。

  - 备份：`_backup_20261212_lgmfix`（4 个改前源文件）。



- **F256：F254 覆盖率达标切图的跨图误判（第二张图 1.6% 被判 70%，且没跨区传送就报两张图扫完）**（2026-12-13 03:5x）

  - **现场**：`界面日志_20261213_034322.txt` 显示 xysg 起手即「★ F254 覆盖率达标：xysg 整图覆盖率 70.0% ≥ 70%」，

    `homegate switch fls` 后 3 秒又报「fls 整图覆盖率 70.0% ≥ 70%」，随即「队列已跑完，全部段结束」。

    老板现实机所见：第二张图覆盖率 **1.6%**，且**没有发生跨区传送**却提示两张图都完成。

  - **真值取证**：`temp/_cov_probe.py` 直调 `embed_map` 实算 —— `xysg valid=69.9964% whole=42.7837%`、

    `fls valid=1.6109% whole=1.4385%`。即 70.0% 是 **xysg 的数**，1.6% 才是 **fls 的数**，误判成立。

  - **根因（三处叠加）**：①`_cov_live` 是不带图名的全局快照，`_cov_snapshot()` 只判 `valid/whole/ts` 与 60 秒年龄，

    fls 段读到 xysg 的 69.9964% 后 `round` 成 70.0% 直接达标；②`_cov_watch_kick()` 用 `_map_ensure()` 载的

    `MapSource` 是**地图页下拉那张图**，`_cov_tick_refresh()` 也只用 `self._msrc`，下拉停在 xysg → fls 段整段在算 xysg；

    ③`_sweep_gate / _cov_watch_tick / _gate_worker` 三处判据都不校验实时定位归属图，"人还在 xysg"也能成立。

  - **改动**：①`_cov_live` 增 `reg`；②`_cov_snapshot(max_age=60.0, reg=None)` 校验快照归属图，不符返回 None；

    ③新增 `_cov_src_for(reg)`：每段独立 `MapSource`（补 `FLY_DIR` 入 `sys.path` 与 `available()` 判空，避开 `_map_ensure` 的老坑）；

    ④新增 `_cov_region_ok(reg)`：`_loc_pos` 定位图名与 reg 不符即判「人不在本图」，附坐标给人眼核对；

    ⑤`_cov_tick_refresh()` 改用本段源，且定位图与源不一致时**不涂黄层**（防错图污染）；

    ⑥`_map_draw()` 状态栏仍显示地图页当前图，但判据缓存改按 `_cur_reg` 经 `_cov_src_for` 写入（显示与判据彻底分开）；

    ⑦`_sweep_gate / _cov_watch_tick / _gate_worker` 全部改为 `reg=` 取快照 + `_cov_region_ok` 双条件，看门狗被拦下时每 5 秒重试、不 `_cov_cut()`；

    ⑧`_cov_watch_kick()` 起手丢弃非本段旧快照并落日志。

  - **补充（同一轮内自查发现并修掉）**：归属图判据不能直接读 `_loc_pos[5]`。`_loc_pos` 是

    `(x, y, heading, source, map_name, region)`，本地视觉链路那条路 `region` **常为空串**、只给

    `map_name`="新芽山谷/弗利斯城邦"，直读字段就会漏拦（region 码只有 AP 链路才带）。

    现统一改为走 `_region_from_pos()`（与 `_loc_apply()` 自动锁图同一套反推），两种链路都盖住；

    `_cov_tick_refresh()` 涂黄层同样改用反推，并额外按图名拦掉夏露露村（2048 独立小图，

    反推返回 None，否则村内坐标会被涂到 8192 大地图上）。

  - **校验（真实输出）**：`py_compile` 通过；桩测 `temp/cov_logic_test.py`（AST 抽取四个真函数跑）4 组 PASS：

    快照隔离（fls 取到 None / xysg 取 69.9964）、区域门（`_loc_pos`=xysg 时 fls 返回 False+提示）、

    分图真值（69.9964% 达标 / 1.6109% 不达标）、0.1% 口径（69.94→False、69.9964→True）；

    另有 `temp/cov_tick_test.py` 跑真 `_cov_tick_refresh` 一帧：`_cur_reg=fls` 且定位仍在 xysg 时，

    快照写成 `{'valid':0.016109,'whole':0.014385,'reg':'fls'}`、`_paint_new=0`（未往错图涂）、

    `_paint_last=None`；切回 `_cur_reg=xysg` 一帧得到 `valid=69.9964%`。即 fls 段一开始就拿着

    自己的 1.6% 起步，不可能再被判 70% 达标。

    `check_funcs.py` OK 219 / MISS 0；`selfcheck.py` 语法编译 PASS、台账锚点 PASS、记账完整性 PASS。

  - **未验证（如实写）**：本轮只做离线修复，**未上真机**。老板传送到第一张图后，预期日志应出现

    「F256 覆盖率快照按图隔离：丢弃 … 的旧快照」以及后续「xysg 整图覆盖率 70.0% ≥ 70%」才切图；

    fls 段应一直扫到 fls 自己的数上去，或出现「覆盖率达标被拦下：… 实时定位显示人在 …」。

  - 备份：`_backup_20261213_F256覆盖率跨图误判`（`助手界面.pyw` 165938B / `fly_sweep/embed_map.py` 68430B）。



## 2026-12-13 07:1x（F259 / F260 / F261）



> 老板三问：「把新芽山谷地图中心这块从覆盖率计算里去掉、扫描未完成区域时避开这块」／「金色 BOSS 巨刺凶鸟强抬升是什么？之前不是修订过巨刺凶鸟是红色 boss，是代码问题还是你认错了？」／「扫描完成一块区域时启动传送到下一块分区，能有效改进高度、卡住等问题」。



- **F259 中心禁飞圈剔除**：`embed_map.py` 新增 `nofly_cells()`，`fraction()/fraction_detail()` 剔除圈内格（xysg：valid 21.15%→20.72%、whole 12.46%→12.10%、圈占有效区 2.73%）；`sweep_log` 的 `blank/best_heading/best_lane` 支持 `veto`，全否决返回 0.0；`fly_sweep` 选向与换道注入 `_sweep_nofly_veto()`；`_hood_covs/_pick_unswept_gate` 统计辖区时剔圈内格；`_base_axis` 与绕飞 `axis` 分离，修掉「绕飞角度写回段基准→沿圈边界来回切」；米⇄画布单位全链路换算（NOFLY_PAD 40m→156 画布、NOFLY_OUT_M 260m→1014 画布、日志 `画布≈米`）。

- **F260 BOSS 口径＋抬升冷却**：巨刺凶鸟在内置 POI 是唯一 `family="boss"`，落内部 `gold` 档是数据源决定；按 F247 口径（只认图标形态与面板传送按钮）＋实拍紫红圈，正确称谓是「主线 BOSS·紫红圈」，历史「金色 BOSS」是**把内部档位名当面板颜色打印**。新增 `tier/panel_color` 字段与日志文案（内部 gold/red 不动，避让策略不变）。真正的 bug 是 `GOLD_LIFT_COOL` 零引用的死常量——`danger_near()` 范围随航段膨胀导致每段都抬，8 分钟抬 7 次；新增 `boss_lift_allow()` 冷却，主线圈与首领圈共用。

- **F261 分区分段传送**：新增 `BLOCK_TP` 系列常量（LEGS=8／MIN_LEGS=4／COV_GOAL=0.45／COOL=90s／HOOD_R=1200 画布≈308m）与 `_hood_covs()`、`block_teleport()`；`mm_scan_run()` 段间挂钩子，传送成功后 `after_tp_lift`＋`view_lock_rearm`＋重置段计数与航向并 `continue`；新增 `--no-block-tp` 回退开关。辖区半径按画布域订正（旧 400 画布＝102m 会让「一块」窄到飞一段就过门槛）。

- **验证**：6 个脚本 `py_compile` OK（**必须 Python 3.11.8**：`J:\GAL\APbetterMap-src\.venv\Scripts\python.exe`；`toolkit\python.exe` 的 3.7.6 会在 `render.py` 语法报错，`apm_day_clear` 的 `store.py:176 SyntaxError` 同源）。离线自检 `temp\f259_selfcheck.txt` 全通过。真机未跑。



## 2026-12-13 08:0x（F263 / F264：抬升欠账折价+衰减 / 区域滞留传送）



> 老板三问：「刚才又撞墙了，脱离无用，没有触发传送」／「卡墙传送脱离逻辑是怎么样的，用直白的语言告诉我」／「能增加一个在一定时间在某个区域缓慢运动，就传送脱离的逻辑吗」。



- **F263 抬升欠账不再只进不出**：`_lift_debt` 只在压降动作里还账，而压降被 BOSS 圈／中心禁飞圈／高飞窗口拦住 → 真机日志 `07:53:20 / 07:53:29 跳过起手抬升（抬升欠账 9.9s/12.0s 未还）`，

  于是每段起手都跳过抬升、越飞越贴地。改：`BOSS_LIFT_DEBT_K=0.35`（危险区/BOSS 抬升按 35% 记账，`danger_lift(sec=, debt_k=)` 与段中圈内抬升同步）；

  新增 `DEBT_DECAY_RATE=0.60` 与 `_debt_tick()`（每拍按时间差衰减，最低 0），不依赖压降动作。

- **F264 卡墙为什么"脱离无用、不传送"（现场取证）**：`temp/f263_live_20261213_075848.log`

  `08:00:41~08:04:19` 低空受阻「抬升脱障 第1/4次~第4/4次」来回 7 轮；`08:03:29 原地停滞 23s（累计位移 0.0m）→ 复核是不是卡在边界` →

  `MAP 红线判界：FREE（距红线 +286m）→ 不在边界，不开 M 图` → `不在边界，是地形卡住 → 交给地形脱困，不传送`；

  `08:04:24 停滞 2.2 m/s @10m，第1/3轮自救 → 地形脱困开始`；`08:04:25 急停命中（F10）`。

  即：**紧急传送只对「判在红线边界」放行**，离红线 286m 的地形卡墙一律只抬升/绕行；而传送兜底的 `stuck_n > ESC_MAX_TRY` 又常被「到边界／换道」分支 return 重置，永远累不到。

- **F264 新增区域滞留传送**：常量 `AREA_TP=True`／`AREA_TP_SEC=150s`／`AREA_TP_R=90m`／`AREA_TP_PATH=60m`／`AREA_TP_COOL=180s`；

  新方法 `Player.area_lag_guard(cur, gone=0.0)`：净位移始终没超出 90m 半径、滞留 ≥150s、累计路程 ≥60m（证明是"缓慢运动"而非完全静止；真静止仍交给 `stall_guard` 判边界）

  → `tp_escape()` + `after_tp_lift()`；挂在 `mm_scan_run()` 推进主循环每拍（`boss_watch_inflight()`/`_debt_tick()` 之后），

  命中返回 `"区域滞留传送脱困"`，上层走既有 `"传送脱困" in why` 分支：重读坐标 → 对齐 → 续飞剩余航程。

- **校验（真实输出）**：`py_compile` OK；`check_funcs.py` 全命中（产品日志里的生效功能都还在）；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0

  （报告 `output/自检报告_20261213_081036.md`）。

- **未验证（如实写）**：F264 阈值 150s/90m 是首版口径，**本轮未上真机**。预期真机日志应出现

  `🧭 区域滞留 150s：一直在 90m 半径内打转（净位移 …，累计路程 …）→ 传送脱离`，随后 `传送兜底：…`、`落地处置`、`区域滞留` 的 `after_tp_lift`；

  若嫌撤得慢，把 `AREA_TP_SEC` 降到 90s 即可（常量一行）。



## 2026-12-13 F271 现场闪光探测「站位可信闸」（错记点 1477,3142 根治）



老板原话：「1477,3142 错记问题，能修复吗？修复它。」「帝那图姆没标记，是今天4点后的，有记录吗？不是10号的。」



### 索引结论（先取证）

- `marks/sparkle_live.jsonl` 82 条（tag 全 ui）、`sparkle_log.jsonl` 59 条、`sparkle_tracks.jsonl` 266 条。

- 今日 04:00 日界后：live 13 条、track 3 条（08:37:53 / 08:47:54 / 08:48:37）、log 0 条。

- `(1476.7,3142.2)` 2026-12-13 04:06:39 tag=ui score=0.877：到最近「闪光调查点」`(1902.1,2963.2)` **140.8m**；

  今日其余 12 条 live 的 gap 仅 16.2~33.0m；全量 live gap 中位 14.2m / P75 31.7m / P90 154.2m。

- 结论：这条是「像素误判 + 玩家站位偏移」的产物，F270 的 150m 吸附只是把它拉到 141m 外的调查点上，仍然是个错点。



### 改动

- 新增 `SPARKLE_LIVE_GAP_M = 60.0`、`SPARKLE_LIVE_GAP_PX`、`SPARKLE_LIVE_GATE_ON`（`FLY_SPARKLE_GATE=0` 回退）。

- `sparkle_anchor(region, x, y, max_m=None)`：半径可按调用方收紧。

- `sparkle_canvas_points()` live 段：60m 闸，不通过即不画该条、落 `★ F271` 日志、记入丢弃明细。

- 新增 `_sparkle_nearest_anchor_m()`、`sparkle_live_dropped()`。

- `sparkle_state_summary()` 增 `live_drop` / `live_drop_rows`；`助手界面.pyw` 覆盖率条追加「｜弃定位 N」。

- `live_append()` 落账写 `gap_m`（只加字段，不改判定）。

- **原始记录零改动**：jsonl 一条不改、一条不删。



### 实测

- 60m 闸下 82 条 live 拦掉 14 条；xysg 今日点 3（不变）、弃 1；含历史 39 点、弃 8。

- `(1476.7,3142.2)` 在今日/含历史画布上都不再出点；`sparkle_anchor(...,max_m=60)` 返回 None。

- `live_append` 的 `gap_m` 实测：141 那条写 140.8，正常那条写 31.7；真实账本仍 82 行。



### 验证

- `py_compile` OK：`embed_map.py`、`助手界面.pyw`。



## 2026-12-13 F272 闪光误报三部曲（点名假点 5060,2334 = T512）＋白色距离数值 shadow 证据



### 索引结论（先取证）

- 点名点 `(5060.0,2334.0)` 来源：`sparkle_tracks.jsonl` **T512**，`2026-12-13 08:37:53`，`score=0.89`、`purple=0.000`、`moved_m=0.0`、4 帧坐标完全一致、`heading` 全 0。

- 首帧原帧 1600×900（存图 0.75 缩放 1200×675），首框 `(449,796,46,36)` 归一 `0.28,0.88` → 落在 `UI_BLOCK` 底部技能栏带。

- 人眼核验：该处为地面石块/草丛，无紫色图标、无白色距离数字。

- 同类：266 条轨迹首框落屏蔽带 4 条（T500/T502/T512/T518）。



### 改动

- `sparkle_judge.py`：`TPL_PASS2=0.93`（零紫直通门槛抬升，`FLY_SPARKLE_TPL_PASS`）；新增 `in_ui_block()` 并在全屏模板通道 + HSV 候选通道双向复核（`FLY_SPARKLE_UIBLOCK=0` 回退）；`meta` 增 `uiblock/tpl/tpl_purple`。

- `sparkle_judge.py`：新增 `distance_digits()`，每条 hit 增 `dd`/`ddlen`（图标右/下紧邻带白字形行），**shadow 不参与判定**。

- `sparkle_watch.py`：`detect()` 旁路寄存 `_LAST_DD`、新增 `last_dd()`；`Recorder.add()` 落 `dd`。

- `embed_map.py`：新增 `SPARKLE_TRACK_SCORE_MIN=0.93` / `SPARKLE_TRACK_STATIC_M=1.0` / `SPARKLE_TRACK_QUALITY_ON`（`FLY_SPARKLE_TRACK_Q=0` 回退）、`track_rows()` 质量闸、`sparkle_track_dropped()`；`live_append(..., dd=)`。

- `助手界面.pyw`：现场 worker 去重键加入屏幕检测框中心 ±48px（`last_box`），修「人在原地站着，屏幕上另一处闪光被 300s 规则吃掉」；登记时传 `dd`。



### 实测

- 全量：轨迹 266 条，低分+零位移 14 条（5.3%），含 T512/T507/T508 与 12-04 历史低分冻结点。

- 抽样回放 70 帧：旧判据放行 8、新判据放行 3、新增拦截 5（T500/T502/T507/T512/T518）。

- `dd>=2` 命中 1/70，且落在新放行的 3 条里；67 条被拦截样本 `dd` 全 0。

- 画布：闸开 xysg 今日 2 点、`(5060,2334)` 附近 0 点；`FLY_SPARKLE_TRACK_Q=0` 关 3 点、附近 1 点。



### 验证

- `py_compile` OK：`sparkle_judge.py`、`sparkle_watch.py`、`embed_map.py`、`助手界面.pyw`。

- `selfcheck.py`：PASS 5 / WARN 2 / FAIL 0；`check_funcs.py` 锚点全命中。



## 2026-12-13 F272-C 闪光负样本留样（让判据收得到反例）



- 背景：F272-B 正样本通道上线后，fls 实机扫图段 `marks\sparkle_samples` 全程 0 个样本；只读探针 `temp\probe_sparkle.py` 实机抓 30 帧，

  模板分最高 0.8336、purple 全 0.0、命中 0，说明该区域确实无闪光图标，但「无命中即无样本」使判据无法校准。

- 变更：`sparkle_judge.py` 新增 `REJECT_ON/REJECT_MAX(1)/REJECT_SC_MIN(0.86)/REJECT_GAP(20s)` 与 `judge()` 内 `rej` 收集；

  被 `accept()` 拦下的近阈候选、被 UI_BLOCK 拦下的候选、候选通道近阈项统一进 `rej`，按 tag=`reject_*` 裁图落盘并写 `dd/ddlen`；

  meta 增 `rej` 计数。

- 不变式：`rej` 不进入 hits、不参与判定、不写地图台账；回退 `FLY_SPARKLE_REJECT=0`。

- 验证：`temp\t_reject_f272c.py` 离线回放 24 帧 → 近阈 5 帧、样本 0→5、sc_lt93=5、dd_ge2=4；py_compile / check_funcs / selfcheck 全通过。

- 待办：等实机扫图段遇到真闪光，用正样本（tag=judge）与负样本（tag=reject_*）的 `dd/ddlen/score/purple` 分布，决定是否把

  「图标后必须有白色距离数值」从 shadow 证据升级为硬闸。



## 2026-12-13 F272-D 真机闪光样本校准（白色距离数值能不能当判据）



- 实机采到 2 条真闪光样本：`marks\sparkle_samples\sp_*_dd4_sc087.png`（121m）、`sp_*_dd4_sc090.png`（140m），

  score 0.8685/0.8993、purple 0.0615/0.0575，均由紫色通道放行（0.93 直通门未触发）。

- 数字位置实测：图标正下方一行，dx -0.27w~+0.35w、dy ≈ +1.24h；旧宽带外扩过多，会数到无关白字。

- 区分力实测（历史帧 140 帧 / 被拦候选 40 条）：宽带 dd>=2 = 28%，窄带同样 28%，dd_below>=3 仍 17.5% 漏网，

  dd_dy 分布重叠 → **白色数值不足以做硬闸**，维持 shadow，只补结构化字段。

- 改动：`distance_digits()` 增 `band` 参数（wide/below）；`dd_dy` 入库（hits/meta/samples.jsonl）；新增

  `FLY_SPARKLE_DD_BAND`、`FLY_SPARKLE_DEBUG_REJ`。`accept()` 阈值未动。

- 下一步：继续攒正/负样本到 20 条，试「dd_dy 结构 + 数值随移动变化」联合判据。



## 2026-12-14 F274 闪光跨图错标根治 + 04:00 日界口径 + 底部 HUD 带真闪光全收



### 背景

老板否决 F273 的归属思路：「第二张图的闪光UI，离第一张更近，被标注到第一张上了？太离谱了，都不在一个XY轴的地图上啊。」

xysg 与 fls 是两套独立坐标系底图，拿坐标比两边调查点距离本身没有地理含义。另纠正 04:00 口径：

「保留当天历史挺好的，只要当天的，4点清空」——不是删历史账本。



### 索引（改前）

- `sparkle_live.jsonl` 95 条（fls 73 / xysg 22）、`sparkle_log.jsonl` 59 条（xysg 2 / 空 57）、

  `sparkle_tracks.jsonl` 252 条（region 全空）。

- 今日 fls 真实记录 `(2920,5296)`/`(2840,5122)`/`(2842,5124)`/`(2844,5124)` 共 13 条被 `region_by_xy()` 反查成 xysg。

- `sparkle_anchor('fls',2778,5870)` → `stone4 (2711.3161,5702.5954)`，距离 54.99m；`stone1~4` 的 name 不是「闪光调查点」。

- 两图锚点重叠：xysg 90 点里 42 点在 fls 锚点 150m 内有邻居（46.7%）。



### 变更

1. `region_by_xy(x, y, fallback="", rec="")`：记录 region 为唯一权威；无 region 老记录仅当恰好一张图调查点在

   `SPARKLE_ANCHOR_PX` 内才归属，否则返回空不出点。12 处调用点改传 `rec=`，归属过滤改 `if not r or (region and r != region)`。

2. `SPARKLE_ANCHOR_NAME = "闪光调查点"`：`_sparkle_anchor_points()` 按 name 前缀过滤，`stone1~4` 剔出吸附池。

3. `sparkle_canvas_points()` 三源改 `out_key`：吸附坐标只做合并键，画布保留原始记录坐标，不再覆盖。

4. 现场探测真伪闸：`SPARKLE_LIVE_CONSIST_M=40.0` / `SPARKLE_LIVE_MIN_HITS=2`，同图 ±40m 内 ≥2 帧才出点（取代 60m 吸附闸）。

5. `sparkle_watch.set_region_getter()`：每秒按视觉定位复核地图归属，不再整轮锁死启动 region；

   `fly_sweep.py` 扫图启动处改为 `_live_region(REC_KEY)` 真值优先并落日志。

6. `load_sparkles()` 撤掉「当日 0 点把历史点拉上屏」兜底，只记日志；账本一条不删，勾「星彩含历史」可回看。

7. `sparkle_judge.py` 新增 `DD_STRUCT_ON`/`S_DD=0.86`/`DD_MIN_LEN=2`/`DD_ROW_LO=1.10`/`DD_ROW_HI=1.55`/`dd_struct_ok()`，

   允许结构成立的候选穿透底部 HUD 屏蔽带（`DD_PIERCE_UIBLOCK`，回退 `FLY_SPARKLE_DD_PIERCE_UI=0`）。`accept()` 阈值未动。

8. `sparkle_judge.py` 新增 `bg_shift()`（LK 稀疏光流网格中位数）与 `motion_evidence()`，输出 `mv_px/mv_rel/mv_bg` 入库，仍为 shadow。



### 实测

- LK vs phaseCorrelate（真实移动 194 帧）：LK 移动帧中位 3.74px / 静止 0.04px = 93.5x；PC 移动 0.36 / 静止 0.29 = 1.2x，PC 不可用。

- 真机移动采集（123 帧 / 命中 93）：底部 HUD 带命中 59 条，抽 5 张放大核对全为真紫色菱形 + 正下方数字（40m/52m/74m/127m/108m）。

- 三档回归（94 张去重存图）：

  | 档位 | 命中 | 底部带 | UI屏蔽带拦截 | dd_add |

  |---|---|---|---|---|

  | A 修复前 | 34 | 0 | 60 | 0 |

  | B 只开补收 | 93 | 59 | 60 | 59 |

  | C 全开（当前） | 93 | 59 | 1 | 0 |

  原有 34 条命中丢失 0；新增 59 条 cy 全在 721~733（底部带）、cx 650~906；单帧多目标 0；B/C 命中集完全相同。

- 剩余 1 条 UI 屏蔽带拦截 `(858,731)` 经图像核对是拾取物/任务指引标志（95m），非闪光，属正确拒绝。

- 画布：xysg 今日 2 点 `(3394,6312)`/`(1476.7,3142.2)`；fls 今日 2 点 `(2826,5132)`/`(2920,5296)`；

  `2711.3,5702.6` 已不在任何画布上；跨图泄漏 0。



### 验证

- `py_compile` OK：`embed_map.py`、`sparkle_judge.py`、`sparkle_watch.py`、`fly_sweep.py`。

- `check_funcs.py`：OK 231 / MISS 0。

- `selfcheck.py`：语法 / 台账锚点 / 关联树 / 影子报告 PASS，记账完整性本轮补齐后转 PASS。

- 备份：`backup\F274_20261213_234944`、`backup\F274C_20261214_003243`、`backup\F274C_20261214_004221`。



### 待办

- 助手进程仍跑旧代码，需重启 `助手界面.pyw` 才加载 F274。

- `mv_rel` 仍为 shadow，等正/负样本各 20 条后再评估是否并入 `accept()`。

- `273` 条历史 track region 空，只能靠「恰好一张图命中」弱判，后续新轨迹已带 region。



## F277 · 2026-12-14 04:5x — UI 地图定位「不实时」根治（老板：「这次更新的没以前好用，不会实时更新，只出现一个玩家指针就不动了」）



**结论先说**：不是视觉算法退步，是我上一版（F276）自己把抓帧链搞坏了，加上界面取坐标的优先级写反了。



| # | 根因 | 位置 | 后果 |

|---|------|------|------|

| 1 | F276 让后来者跨线程 `_LOCK.release()` 强夺抓帧锁 | `wgrab._capture` | 两个线程同时进 PrintWindow，原持有者 finally 再 release 一次 → 锁状态错乱，抓帧随机失败 |

| 2 | 界面取坐标顺序是「自己抓帧 → 才退 live_pos」 | `locate_source.read_local_follow` | 有 1s 前的新鲜实测坐标不用，偏要自己抢锁慢慢抓，刷新被拖到 2~4s |

| 3 | 抓帧锁等待对界面也只用 3s | `wgrab.LOCK_TIMEOUT` | 界面拍一掉就掉 1~2s，间歇断流 |

| 4 | 旧坐标回退 60s 且不带年龄 | `助手界面._loc_refresh` / `locate_source` | 界面上「有坐标」和「有新坐标」长得一样，指针定住的真实原因看不出来 |



**改法**



- `wgrab.py`：撤除跨线程强制收回（`_LOCK_HELD` / `LOCK_LEASE_MAX` / `fail_lease_stolen` 只留取证统计）；`_capture` / `capture` / `grab` 新增 `lock_wait`，主循环不传仍 3s 快速失败。

- `locate_source.py`：新增 `LOCAL_UI_LOCK_WAIT = 6.0`、`FRESH_LIVE_S = 2.0`；`read_local_follow(prefer_live=True)` 改为「2s 内新鲜 live_pos 直接用 → 否则自己抓帧 → 再退 live → 再退缓存」；所有返回路径补 `age`；`describe()` 对 `age > 1.5s` 追加「坐标 Ns 前·定位未跟上」。

- `助手界面.pyw`：新增 `LOC_UI_CACHE_S = 20.0`（原 60s 收紧，与 `LIVE_POS_TTL` 对齐）；`LOC_TH_STALE_S` 8.0 → 15.0（等锁 6s + 匹配 2.7s 不被自己误判卡死，避免线程越堆越多抢同一把锁）。



**没动的地方（红线）**



- `read_local` 默认 `loose=False`、`get_pos` 默认 `loose=False`；strict/loose 各自 Tracker 与节流门继续隔离。

- 闪光判定 `accept()` 三通道阈值、`DD_*` 结构补收、底部 HUD 穿透逻辑，一个字节没动。

- `wgrab.capture_raw` 签名、窗口锁 `lock_window` / `wguard` 租约语义、禁飞区与覆盖率口径未变。



**验证**



- 5 文件 `py_compile` OK。

- `temp\f277_verify.py`：PASS 26 / FAIL 0。

  - 占锁 2.2s 期间：短等待 0.4s → `None`（reason 正确）；长等待 6.0s → 1.93s 拿到帧（旧 3s 必失败）。

  - live 新鲜：`read_local_follow` 0.006s 返回、`read_local` 调用 0 次（完全不抢锁）。

  - live 陈旧 5s：不走快路。

  - `prefer_live=False`：确实去抓帧。

  - `describe`：7.4s 旧坐标标「坐标 7s 前·定位未跟上」，age=0 不标。

- 历史帧回放 `temp\f276_replay.txt`：30 张真实世界帧 strict/loose 同点 30/30，精度未退。

- `check_funcs.py` OK 234 / MISS 0；`selfcheck.py` 结果见 `output\自检报告_20261214_*.md`。

- 改前快照：`fly_sweep\backup\F277_20261214_043137`、`backup\F277_20261214_043137`。



**未完成 / 待老板验收**



- 当前 UI 进程跑的还是旧代码，必须重启助手界面才生效。

- 真机验收条件：游戏前台、可定位的 3D 世界画面，观察状态栏是否 1~2s 一跳、断流时是否明确显示「坐标 Ns 前·定位未跟上」。



## F279 · 2026-12-14 06:0x — 跨进程坐标最低分护栏（低分不再写 live_pos）



- 新增 `LIVE_MIN_SCORE = 0.47` / `_LIVE_REJECT` / `_live_score_ok()`；`write_live` 写前拦、`read_live` 读后拦。

- 目的：`f278_replay` 回放里 loose 在世界帧上产出的 `score=0.400` 假坐标不得再被所有进程当成实时位置。

- 红线：只拦共享通道，strict/loose 判定阈值与闪光口径未动。

- 改前快照：`backup\F279_20261214_060318`。



## F280 · 2026-12-14 06:5x — UI 地图「只有一个指针就不会动了」终局根治



**老板原话**：「你这次更新的没以前好用」「不会实时更新」「只在 UI 地图界面出现一个代表玩家的指针就不会动了」→

「查看上个版本相关定位的备份代码，然后检索新修复的闪光UI代码，排查定位无法实时更新的问题，修复BUG」。



**先说结论**：F275/F277/F278 三版都在治「等锁等太久」，没有一版在治**「拿到的那一帧根本是死的」**。



### 取证链



| # | 证据 | 说明 |

|---|------|------|

| 1 | `backup\F275~F279` 五份定位备份逐份 diff | F275 线程存活上限、F277 撤强夺锁+新鲜 live 优先、F278 共享帧零等锁，全部围绕锁与优先级 |

| 2 | 独立探针连抓 10 帧 | 相邻帧差异 57%~99%，**画面确实在动**，抓帧本身没问题 |

| 3 | 界面进程写出的 live_pos | `x=956.0 y=6674.0 heading=82.2544176009217 score=0.911` 逐位一字不差，只有 `ts` 在变 |

| 4 | 移走 live_pos.json | 0.9~5.4s 内被同一 pid 用**同样坐标**重建 —— 是界面进程自己在反复写同一个值 |



### 根因



1. `PrintWindow` 对后台 GPU 直绘窗口会持续返回同一份旧内容 → `Tracker` 在死图上每拍收敛到同一点 → 界面「指针钉住」。

2. `read_local_follow` 的「2s 内新鲜 live_pos 直接用」快路把冻结值当实时值喂回界面，界面上「有坐标」与「有新坐标」长得一样，看不出病。



### 改法



- `wgrab.py`：`STILL_S=4.0`、`_FRAME_WATCH`、`frame_sig()`（12x16 抽样）、`notice_frame()`、`still_state()`、`rotate_mode()`；`_capture` 成功时写 `meta["still"]`。

- `locate_source.py`：`VISION`/`vision_ok()`、`STALL_S=6.0`/`_STALL`/`_stall_check()`；`read_local()` 无视觉能力直接 None；`read_local_follow()` fresh live 先过停滞哨兵；`describe()` 显示「坐标已 Ns 没变化」；`status_text()` 直说无视觉能力。

- `助手界面.pyw`：`work()` 每拍先查 `still_state()`，钉死就 `rotate_mode()` 换抓帧后端并写日志。



### 红线



闪光判定 `accept()` 三通道、`DD_*` 结构补收、底部 HUD 穿透、`STRONG/GLOBAL/TEMPORAL/CANDIDATE_MARGIN`、`CROSS_SCALE_PX`、strict 不吃共享帧、`capture_raw` 签名、`lock_window` 租约语义 —— 全未动。



### 验证



- `py_compile` 三文件 OK。

- `temp\f280_selfcheck.py`：**PASS 13 / FAIL 0**（视觉能力自检、停滞哨兵首拍/未超时/超时/坐标变即解除、钉死哨兵首帧/未超时/超时/换图解除、`rotate_mode` 轮换回原点、无视觉能力不抛异常且状态栏直说）。

- `check_funcs.py` **OK 235 / MISS 0**；`selfcheck.py` **PASS 5 / WARN 2 / FAIL 0**（`output\自检报告_20261214_065724.md`）。

- 真机：重启界面（pid 94812 venv pythonw → 131380）后 live_pos 连续变化 `(2820,3504)→(2842,3578)→(2830,3590)→(3194,6310)→(3194,6312)`，score 每拍重算；界面状态栏「坐标 3194,6310 35°」。



### 一处自我纠正（重要）



F280 前一版判断「界面进程用的是 Marvis runtime python311，缺 numpy/cv2，是空壳」——**这条是错的**。

`J:\GAL\APbetterMap-src\.venv\pyvenv.cfg` 的 `home` 正指向 Marvis runtime，venv 的 `pythonw.exe` 是 redirector，

会把 venv 环境传给 base 解释器，`sys.executable` 仍是 venv 路径，`cv2 5.1.0 / numpy 2.4.6` 都可用。

只有**直接用 base 解释器绝对路径**跑才会缺依赖，`vision_ok()` 那道护栏拦的正是这种误用。



### 待老板验收



- 观察地图页是否 1~2s 一跳；长时间挂机若再出现「坐标已 Ns 没变化」提示，把该行截图发我，说明抓帧后端轮换没救回来，需要换成 DirectX 截屏通道。



## F283 · 2026-12-14 · 禁飞区再扩一圈 + 分区选块「低覆盖优先」与停滞保护



老板 2026-12-14：「第一张图在之前的扫图中，达到了 89.5 左右，最后 5% 重复扫荡了许多轮才到 90%，其中缘岩山脉东北的区域似乎一直不去，在纠结最后 0.5% 的区域，最终卡在地图中央的禁飞区谷底死角，不断挪移，无法触发传送脱离，也无法升空脱离，所以需要你把第一张图的中央禁飞区在扩大一圈。以及排查为什么缘岩山脉东北方不飞的因素，能否优化。」



### 问题定位（全部基于真值，不猜）



- **最后 5% 磨不动**：`records/sweep_xysg.json` 与 `fraction_detail()` 真值 —— 红线内可扫 101012 格、已扫 92725、未扫 8287（91.80%）。未扫格方位 NE 32.2% / SE 27.4% / E 23.5%；**68.1% 的未扫格位于距红线 110m 以内**（<45m 硬停带 2926 格，45~110m 警戒带 2717 格）。飞行链路受 `map_bound.HARD_M=45` 拦住，100m 涂格半径只能勉强吃到警戒带边缘，于是「分母里永远有扫不到的格」。

- **东北一直不去**：`block_teleport()` 第 7577 行 `_pool = sorted(_pool, key=lambda c: math.hypot(cur.x - c[2], cur.y - c[3]))` —— 按「距当前最近」排序，把 `_hood_covs()` 已经返回的**覆盖率升序**打乱。真机表现就是只在近处几个门轮转：xysg 未扫最大块 #1 = 4518 格、中心 (5883,3258)，正是缘岩山地东北。

- **谷底死角卡死**：`marks/nofly_xysg.json` 里记的三处历史卡点 (4154,4662)/(4244,4614)/(4156,4684) 距圈心 702.8 / 702.4 / 723.8 画布；旧口径 r=585 + `_nofly_pad_px(40m)=156` = **741 画布**绕飞半径，对 723.8 只剩 17 画布（4.4m）余量 —— 圈里的边界带正是「挪移但出不去」的地方。

- **日志实证**：`fly_sweep_20261214_122950.log` 13:28:50「区域滞留 196s：一直在 90m 半径内打转（净位移 64m，累计路程 155m）→ 传送脱离」、13:37:21 同型 153s；尾部 13:43:34~13:43:38 连续 `对准 #126..#136 … 转 ±600px（不前进）` 后 F10 急停。



### 改动



- `marks/nofly_xysg.json`：`r 585 → 745`（+160 画布 ≈ +41m），并写回 `r_prev`、`f283_enlarge`（含 m/画布口径更正、覆盖卡点、覆盖率影响），备份在 `backup\F283_20261214_152759\marks

ofly_xysg.json`。

- `fly_sweep.py`：新增 `STALL_VISIT_MAX=2`、`STALL_GAIN_MIN=0.005`、`_HOOD_STALL`；`block_teleport()` 选块键改为 `(辖区覆盖率, 距离)`；传送成功后登记「到访次数 + 到访时覆盖率」；停滞辖区跳过日志；全部停滞时 `return False, None` 原地拉网。



### 红线



`wgrab.py` / `locate_source.py` / `minimap_bound.py` / `region_map.py` / `embed_map.py` / 闪光链路 / 定位链 —— **一行未动**。切图判据仍是 `_cov_reach(cov, cov_goal)`，门覆盖仍只是判断。



### 验证



- `py_compile fly_sweep.py` OK。

- `check_funcs.py` **OK 239 / MISS 0**；`selfcheck.py` **PASS 5 / WARN 2 / FAIL 0**（`output\自检报告_20261214_153144.md`）。

- `temp283_selfcheck2.py`：**PASS 6 / FAIL 0**（禁飞半径读到 745、pad_px=156、三处谷底卡点全部落入绕飞圈、圈外 1000 画布仍判可飞、`fraction_detail.valid=91.58%`、分母 98402）。



### 未做（需真机配合，下一轮）



- BOSS 战脱离机制（老板给的是 `BOSS战.jpg`，需要在真机 BOSS 战里采帧定血条判据）。

- 90% 切换异常兜底（`_cov_region_ok()` 依赖 `_loc_pos` 的图归属，需复现波形）。



---



## F293 · 2026-12-16 06:30 — 辖区覆盖率分子改「黄层已扫格」口径（与 UI 黄层同源）



### 背景



老板：覆盖率一直是 20% 多，但 UI 上那片明明已经黄了；`_hood_covs()` 一直把帝那图姆·简易节点排在「最空」反复传送过去。



### 根因



`_hood_covs()`（F259 建）分子吃 `_sweep_cells(grp)`＝`records/sweep_<区域>.json` 的 **40m 本轮足迹格**，而 UI 那层黄层是 16m 格、按当天 `marks/explore_live.json` 的已扫格。同一函数里 `_hole_cells()`（F287）早就走 `embed_map.live_cells`，两条口径混用。



### 证据（离线复现，不是坐标错）



- 帝那图姆·简易节点：足迹口径 cov **27.5%**，剔红线后仍 27.5%；黄层口径 **1963/1963 = 100.0%**。

- 倚风林地 32.2% → **100.0%**；迹影崖谷 38.5% → **100.0%**。

- 排序结果与真机日志逐条对上。



### 改动



- `fly_sweep.py`：新增 `_LIVE_MASK_CACHE` / `_LIVE_MASK_TTL=3.0` / `_live_mask(grp)`，数据源 `embed_map.live_cells(grp)`，格边长 `_em.SIZE / shape[0]`（≈16m）。

- `fly_sweep.py::_hood_covs()`：黄层可用则 `_use_live=True`，辖区半径、中心格、禁飞圈全部按 `gg` 换算，`mask[gy,gx]` 为真记 done、越界记未扫；黄层不可用**自动退回旧 40m 足迹口径**并打日志，不停扫。

- 生效时日志明打「覆盖率口径：<区域> 黄层（16 米/格，与地图黄层同源）」。



### 红线



**分母一行未动**：F281 的「红线内 − 禁飞圈」、`PRE_TP_UNSWEPT_R=400` 全保留，只换分子。定位链 / 闪光链 / 切图判据未动。



### 验证



- `py_compile fly_sweep.py` OK。

- `hood_cov_probe.py`（3.7.6）：xysg 黄层 96551/262144、门数 12、`_hood_covs` 0.03s；最空门「狼嚎平原·星脉节点 2.2%」。

- `hood_cov_compare.py`：新旧口径对拍，狼嚎平原 57.4%→2.2%、倚风林地 30.6%→100.0%、帝那图姆 26.8%→100.0%。

- `check_funcs.py` OK / MISS 0；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0。



### 待真机



日志必须出现「覆盖率口径：<区域> 黄层」，且帝那图姆不再被反复选中。



---



## F294 · 2026-12-16 06:35 — mapcore 全量 Python 3.7 语法兼容（拆海象 / return 星号解包）



### 背景



老板：解释器错位，扫荡进程跑 3.7.6，地图内核静默失效，F290「空洞优先」从来没真正执行过（9768 份日志 0 条命中）。



### 根因



`助手界面.pyw::PY_CANDIDATES` 首项 `J:\GAL\AzurLaneAutoScript\toolkit\python.exe`（3.7.6，F148 内置化后不再借 AP venv），而 `mapcore/bsm` 里 `render.py:233 return image, *offset` 与 5 文件共 12 处 `:=` 在 3.7.6 直接 SyntaxError → `embed_map.IMPORT_ERROR` 非空 → `live_cells()` 返回 None。界面进程用 3.11.8，所以「界面黄层正常、扫荡进程读不到」。



### 改动（语义等价，只拆语法）



- `mapcore/bsm/lan.py`(2)：`elif match := TILE.fullmatch(path):` → 判条件 + 函数体首行重赋 `match`。

- `mapcore/bsm/migrate.py`(4)、`store.py`(2)、`ui.py`(3)：`if not (info := ...)` / `if label := ...` / `if description := ...` → 先赋值再判断。

- `mapcore/bsm/render.py`(3)：`return image, *offset` → `return (image,) + tuple(offset)`；另 2 处 `and (name := ...)` / `and (bounds := ...)` 先算再判。

- 每处留 `★ 2026-12-16：拆海象，Python 3.7 兼容` 注释。



### 红线



**不改 `PY_CANDIDATES`** —— F148 注释明确「不再引用 J:\GAL\APbetterMap-*」，内置化路线保持不动，从代码兼容性解决。



### 验证



3.7.6 下：`env_check.py` 语法扫描 33 文件 **0 错**；`py_compile` 五文件全过；`mapcore.bsm.render` / `explore` 导入 OK；`embed_map.IMPORT_ERROR=None`；`live_cells(xysg/fls)` 各 512 格。



### 待真机



日志出现「前置归位：空洞优先 → 选 …」。`ppadb` 在 3.7.6 下仍缺（地图内核不用，未处理）。



---



## F295 · 2026-12-16 06:40 — xysg 边界红线补烤进底图瓦片 + 烤线脚本复活



### 背景



老板：把 xysg 的红线做了。实测 `tiles/xysg` 强红 0、含红 0 张；`tiles/fls` 强红 2938397、含红 196 张。



### 根因（两个，都跟 F148 内置化有关）



1. `redline_tiles_official.py` 里 `REGION = "fls"` 写死，脚本从未烤过 xysg。

2. `BOUND_JSON` 仍指 `AP/_internal/assets/game_boundary.json`，内置化后资产在 `mapcore/assets/`，路径失效 —— 2026-12-08 之后这脚本一次都跑不成。



### 改动



- `redline_tiles_official.py`：`BOUND_JSON` 两处探测兜底（`_internal/assets` → `assets`）；新增 `--region`（默认 `fls`，旧用法零变化）；核对图文件名带区域；docstring 补用法。改前备份 `redline_tiles_official.py.bak_20261216_0640_F295`。



### 执行



- `--check --region xysg`：官方 247 点外环、世界 bbox (812,484)-(6866,7902)、瓦片可覆盖、抽样 30 张含强红 0（可安全叠加）。

- `--apply --region xysg`：备份 `maps\tiles\xysg_bak_20261216_063808` → 重画 **146 张**，线宽沿用 fls 口径（黑边 112 + 红线 88 世界像素，`RED_BGR=(32,32,255)`）。



### 验证



- 纯红像素 **1,995,021**，纯蓝 **0**（防 BGR 写反）。

- 官方环点抽样 62 点 **±20px 命中 100.0%**。

- 核对图 `output\红线瓦片_官方边界_xysg_20261216_063808.jpg`。

- 清 `mapcore\maps\cache\xysg*`（json + z7_d2/d8 + 两张 mask）后 `MapData("xysg")` 在 3.7.6 下 2.5s 重建：d2 显示图红线占 **2.93%**、d8 占 2.83%，红线已进界面缓存。



### 回滚



停 UI → `maps\tiles\xysg_bak_20261216_063808` 覆盖回 `maps/tiles/xysg` → 清 `cache\xysg*` → 起 UI。



### 备注



本轮先用临时脚本烤过一版（alpha 合成），已恢复原图、改用官方脚本口径重烤，只保留官方产物。`xll` 同样从未烤过线，需要时 `--region xll` 即可。



---



## 本轮未做（需真机配合）



- F293/F294 都只是离线验收通过，**真机证据待补**：换解释器后地图内核是否真的在扫荡进程里生效、覆盖率是否出现「黄层」口径日志、帝那图姆是否不再被反复选中。

- UI 进程（PID 129896 / 36012）仍在跑改前代码，需重启才吃到 F293/F294；xysg 红线需重启 UI 才在窗口里显示（缓存已清，重启即重建）。

---



## F297（2026-12-16 08:37）UI 雷达让出 PrintWindow —— 一件扫荡恢复



### 现场

一件扫荡反复卡死：起点定位长期 `内置模板匹配：试 0 帧 / 中 0`，传送环节 `传送按钮都没点到`，

主链日志持续 `CAPTURE_FAIL backend=bitblk reason=PrintWindow 返回空帧（ret=0）`。



### 排查关键证据

| 验证 | 结果 |

| --- | --- |

| 回滚到改动前 `wgrab.py`/`win_lock.py`，独立进程 `capture_raw` 连抓 10 次 | **10/10 成功** 1600x900，22~137ms |

| `locate_source.read_local(force=True)`（3.11 与运行期一致的 toolkit 3.7.6 各测） | 均出坐标 (5036,3232) |

| 把已抓帧直接喂 `mapcore_locate.read_frame` | 命中 `试 1 帧/中 1`，score 0.794 |

| 运行期主链 | 稳定 `试 0 帧/中 0` + `CAPTURE_FAIL` |

| 追查并发源 | UI 雷达 `助手界面.pyw:2901` 每秒 `read_local_follow(loose=True)` **自行抓帧**，无让位保护 |



结论：**不是抓帧实现/版本问题，是 UI 雷达与扫荡进程并发抢同一窗口的 PrintWindow。**



### 改动

- `助手界面.pyw` 雷达 worker 取位前增加 `_scan_chk_cache`（30s 复用）判定，主扫图在跑则不再调 `read_local_follow`。

- 备份：`J:\GAL\蓝色星原助手\_backup_20261216_ui_radar_yield_083205\助手界面.pyw`（199372B）

- 语法：3.11 与 3.7 py_compile 均通过。



### 实测（真机）

- 08:34:11 start → 08:34:14 起点定位 (5046,3228) 成功

- 08:34:58 `命中传送按钮`（点击来源 anchor:node_miji）

- 08:35:09 落地 狼嚎平原·星脉节点 (3194,6312)

- 08:35:17 红线拉网扫图 起点 (3194,6314)，400 段

- 全窗口 `CAPTURE_FAIL=0 / CAPTURE_SKIP=0`

- 08:36:33 账本更新；08:37:40 隔 4s 像素差 8.448（画面在动）



### 影响面

- UI 地图指针在主扫图期间改为吃缓存（20s 内），不再实时刷新 —— 这是让位代价，扫荡优先。



2026-12-16 16:45 贴界逃脱「假推进」闸门（F306）—— 治凸点无限绕圈残余通路

- 真机 fls 扫荡 16:43:03 取证：`推进 4065m（合计 80m）` 被判成"已离开贴边处"。

- `bound_slide()` 的 step 位移加合理性闸门（超 real+120m 或超目标 4 倍判脏）；

  全脏则按暂盲作废、等定位重来，不落凸角硬退；凸角回退同步加闸门。

- 离线闸门验证 6 例通过；`py_compile` OK。





2026-12-17 14:20 S 跑法升降一致性（F317）+ 闪光亮紫门（F318）—— 老板三项交办的第 2、3 项

[第 3 项：S 跑法升降一致性]

- 真机病灶（F316 日志）：补升 15 次 / 压降 65 次（+21 次被 BOSS 圈禁降），触发比 15:86，

  但 65 次里 58 次按满 1.50s 天空仍 65%→95% 反弹 —— 次数上压降占多数，有效结果只升不降。

- 根因定性：不是参数没调好，是"画面指标（当下高度）驱动方向"的结构性单侧偏置

  （ground>=GND_HIGH 先判抬；DOWN 不受 VERT_MAX_SAME 限制；_lift_debt 只给 CTRL；

  压降无进展冻结 / DOWN_NOPROG / BOSS 禁降只压降）。

- 改法：新增 VERT_BEAT_ON / VERT_BEAT_SEC=3.00 / _beat_side()，**方向由相位严格交替**，

  画面指标降级为安全闸（否决本拍但不消耗相位，被拦后下次继续尝试同方向）。

  旧三态整体包进 `if not _beat_done:` 原地保留，WAVE 补脉冲在节拍模式禁用（两套节拍源不互踩）。

- 顺手修旧缺陷：贴脸地面 urgent 分支原本无冷却 → 每拍连按（离线 42s 内 140 次 SPACE，

  违反"不连点/不盲点"红线），加 VERT_COOL 门控后降到 28 次。

- 离线验证（temp/sim_f317.py，可控时钟 140 拍）：

    F316空域(.88/.02) 旧 升0/降20 → 新 升6/降6 = 1.00 ；中空(.50/.30) 旧 0/1 → 新 6/6 = 1.00

    低空贴地(.08/.58) 新 12/0（blue 低于禁降线，安全闸正确拦降）；贴脸地面(.03/.82) 旧 140/0 → 新 28/0

- 备份：_backup_F317_20261217_S跑法升降一致性\s_run.py（MD5 EB2E8E33E1A9B0FD4453E955A0EC569A / 27615B）

- 回退：VERT_BEAT_ON=False 即回旧三态，或整文件回备份。

- 待真机验收（重启扫荡进程才生效），口径看 snapshot 升/降比是否落在 0.75~1.35。



[第 2 项：闪光识别端]

- 认错：13:30:31 那颗 (4135.3,3728.0) 的 crop 与 x4 放大图是**地上暗紫色阴影**，不是闪光图标。

  老板给的真图标（闪光图标1.jpg：紫粉渐变蝴蝶结 + 两只耳朵 + 光晕 + 下方 10m）与

  assets\flash_icon_hd.png 同源。

- 量化（temp/measure_sparkle.py）：真模板紫像素 V mean=228、亮紫 0.0529；老板附件 V mean=228、0.0203；

  假样本 sc086 紫像素 V mean=102 / max=190、整图紫 0.3401、judge roi 内 0.6703，**亮紫(V>=180)=0.0000**。

- 假点通路：旧 purple_ratio 用 V>70，暗紫地面也算紫色 → score 0.8588 + purple 0.5918 命中

  accept() 通道2（purple>=0.04 且 score>=0.85），用"紫色够多"绕过模板本体确认。

- 改法：新增 PURPLE_V_MIN=180.0，purple_ratio 的 V>70 改 V>=PURPLE_V_MIN；accept() 阈值一字未动。

  真样本亮紫占比不变（0.0529 / 0.0203），sc086 归零；accept(0.8588,0)=False，accept(0.90,0.02)/accept(0.93,0) 仍 True。

- 影响面：purple_ratio 全仓仅 sparkle_judge.py 3 处引用，无跨模块依赖。

- 备份：_backup_F317_20261217_S跑法升降一致性\sparkle_judge.py（MD5 6B5BB5B3122137DAB9BDC45A25D35A6E / 49141B）

- 回退：PURPLE_V_MIN 调回 70。



[自检]

- py_compile：s_run.py / sparkle_judge.py 均通过。

- check_funcs.py：OK 266 / MISS 0；selfcheck.py：PASS 5 / WARN 2 / FAIL 0（WARN 为既有漏记/重复实现项，非本轮引入）。

- 台账三份同步；FEATURES.md 新增 F317 / F318 两行。



## F319（2026-12-17）闪光数值门可行性 / match_multi 选型 / Event 句柄泄漏评估

- 只做评估，未改代码：数值识别已存在（F272 distance_digits），当前非主判据；

- 实测 dy 门下限 1.10 过窄是误杀主因，建议 dy 0.85~1.45 + abs(dx)<=0.5 + len>=3 并分层（sc>=0.93 直通）；

- match_multi 换候选生成层（合成帧召回 1/3 → 3/3），accept 主判据保留；

- Event 句柄泄漏：cv2.setNumThreads(1) 后 200 轮 +0，需重启进程；UI 未改；

- 台账三份同步；FEATURES.md 新增 F319；报告 output/F319_*.md。





## F320（2026-12-17）闪光数值判定第一刀：纵向位置放宽 0.85~1.45 + 修 dd_dy 跨帧残留



### 现场

老板一句「好的。索引，开始」＝ 授权执行 F319 报告里确认的两步方案的第一步（只放宽数字位置，不动 accept()）。

红线照旧：先索引 → 先备份 → 改完静态自检 → 不拿自检冒充真机。



### 排查关键证据（离线回算，2940 条现场样本 = judge 828 / reject 2112）

| 口径 | 真点保留 | 假样本误放 |

| --- | --- | --- |

| 旧 `1.10~1.55` len>=2 sc>=0.86 | 442/828 = **53.4%** | 4/2112 = 0.2% |

| 新 `0.85~1.45` 同上 | 641/828 = **77.4%** | 12/2112 = 0.6% |

| 新 + `abs(dx)<=0.5` | 640/828 = 77.3% | 12/2112 = 0.6% |

| 新 + `len>=3` | 580/828 = 70.0% | 9/2112 = 0.4% |

| 加测 `0.60~1.45`（未启用） | 715/828 = **86.4%** | 16/2112 = 0.8% |



被旧下界丢掉的真点 `dy` 两簇：`1.02~1.09`（约 130 条，紧贴旧下界）、`0.62~0.70`（约 54 条，数字几乎压在图标框内）。



### 改动

1. `sparkle_judge.py`：`DD_ROW_LO` 默认 `1.10 → 0.85`；`DD_ROW_HI` 默认 `1.55 → 1.45`（上界实测真点最高 1.34，加测 1.60 零增益）。

2. `sparkle_judge.py::distance_digits()`：函数入口统一清 `_LAST_DY/_LAST_DX`。原实现四条提前 return（图片非法 / 取样带<8px / 白像素<12 / 字形<2）

   不清槽，`dd=0` 的样本会带上一次命中的 `dd_dy/dd_dx`，造成「没数字却记着有数字」。

3. `DD_MIN_LEN` / `S_DD` / `DD_BAND` / `DD_PIERCE_UIBLOCK` / `accept()` **一律未动**。



### 验证（静态，非真机）

- `py_compile` OK

- 常量实测：`DD_ROW_LO=0.85 DD_ROW_HI=1.45 DD_BAND=wide S_DD=0.86 DD_MIN_LEN=2`

- `check_funcs.py`：结果 OK 268 / MISS 0

- `selfcheck.py`：通过 PASS 5 / WARN 2 / FAIL 0（两条 WARN 本轮之前既有：漏记体检、重复实现）

- **未做真机验收**：本轮不声称真机生效，以实跑 detect 日志里 `src=dd` 命中数与现场样本为准



### 影响面

- 只影响「补收通道」`dd_struct_ok()` 与「UI 屏蔽穿透」两处（都调用 `band="below"`）；

- `accept()` 主判据、模板直通、`LIVE_MERGE_PX`、簇合并、UI 绘制全部未动；

- 放宽方向只会「多收」，不会「多拦」；误放上限由 `S_DD=0.86` 与 `PURPLE_MIN` 夹住，回算 0.6%。



## F321（2026-12-17）闪光数值判定第二刀：数字门接进 accept() + 数值行下界 0.60



### 现场

老板一句「1.索引，把数字判定加上去」= 授权执行 F319/F320 方案第二步：把「图标下方必须有数字」真正当判据用。

红线照旧：先索引 → 先备份 → 改完静态自检 → 不拿自检冒充真机。



### 索引结论（改前）

- `accept(score, purple)` 三条通道全部只看分数与紫色占比，**完全不看下方有没有数字**。

- `dd_struct_ok()` 存在但只服务两处：UI 屏蔽带穿透、`rej` 候选补收 —— 门里没它。

- 主通道与候选通道各一处 `accept()` 调用，均在 `Judge.judge()`。



### 改动

1. `sparkle_judge.py`：新增 `DD_GATE_ON`（默认开，`FLY_SPARKLE_DD_GATE=0` 回退）与 `DD_GATE_DIRECT=0.93`。

2. `accept()` 增加可选 `dd_ok=None`；`0.86<=score<0.93` 且无数字证据 → 拒。

3. 新增 `accept_img()`：门关 / `score>=0.93` / 分数低于 `S_DD` / 紫色不足 → 不查数字，只中间段调 `dd_struct_ok()`。

4. `Judge.judge()` 主通道 + 候选通道切到 `accept_img()`。

5. `dd_struct_ok()` 调用前后同时保存/恢复 `_LAST_DY` 与 `_LAST_DX`；注释升级为「数字门判据」。

6. `DD_ROW_LO` 默认 `0.85 → 0.60`。



### 回算（同一批现场样本：judge 830 条历史采纳点 / reject 组约 2760 条）

| 口径 | 真点保留 | 相对旧行为 |

| --- | --- | --- |

| 数字门关闭（旧） | 830/830 = 100% | 基准（含无数字的假点也收） |

| 数字门开 + `DD_ROW_LO=0.85` | 757/830 = 91.2% | 砍 73 条（8.8%） |

| 数字门开 + `DD_ROW_LO=0.70` | 763/830 = 91.9% | 砍 67 条（8.1%） |

| 数字门开 + `DD_ROW_LO=0.60` | **791/830 = 95.3%** | 砍 39 条（4.7%） |

| 数字门开 + `DD_ROW_LO=0.55` | 791/830 = 95.3% | 与 0.60 相同 → 定 0.60 |



检测器变体实测（不改主代码，离线复算）：



| 变体 | 真点保留 | 假样本通过数字门 |

| --- | --- | --- |

| 现状 `y0=0.55h` | **791/830 = 95.3%** | 16 |

| `y0=0.75h` | 784/830 = 94.5% | 16 |

| `y0=0.75h` + 去贴顶大块 | 780/830 = 94.0% | 14 |

| `y0=0.85h` + 去贴顶大块 | 771/830 = 92.9% | 15 |

| 上界 `2.1h→2.6h` | 780/830 = 94.0% | 14 |



结论：检测器不动，问题不在取样带。



### 被砍 39 条的真实构成

| 原因 | 条数 | 说明 |

| --- | --- | --- |

| `len=0` | 32 | 图标白高光与数字粘连成一个连通块，字形数不足；抽 3 张 `_x4` 图肉眼确认数字就在正下方 |

| `len=1` | 3 | 只切出一个字形 |

| `dy>1.45` | 4 | 数字落在更下方远处（其中 1 条 `len=9 dy=1.78`） |



### 验证（静态，非真机）

- `py_compile` OK

- 常量实测：`DD_GATE_ON=1 DD_GATE_DIRECT=0.93 DD_ROW_LO=0.60 DD_ROW_HI=1.45 S_DD=0.86 DD_MIN_LEN=2`

- `check_funcs.py`：MISS 0

- `selfcheck.py`：PASS 5 / WARN 2 / FAIL 0（两条 WARN 既有）

- **未做真机验收**；新参数需重启 `助手界面.pyw` 才生效。



### 回滚

1. `set FLY_SPARKLE_DD_GATE=0`：关数字门，只留位置放宽。

2. `FLY_SPARKLE_DD_ROW_LO=0.85`：回到 F320 口径。

3. 整文件还原 `_backup_F321_20261217_数字门接入\sparkle_judge.py`。





---



## F322 · S 跑法「只会飞、降不下来」回修（2026-12-17 18:10）



**触发**：老板 2026-12-17 —— 「S 跑法这次是一直飞的，下降是我按的，所以需要你解决高度问题」。



### 真机现象（`界面日志_20261217_173910.txt`）

```

17:40:26  S 补升 1.50s 节拍抬（天空 11% / 地形 18%）

17:40:34  S 补升 1.50s 安全闸：天空仅 13% 禁降→改抬

17:41:16  S 补升 1.50s 节拍抬（天空 9% / 地形 5%）

17:41:34  S 补升 1.50s 节拍抬（天空 17% / 地形 5%）

统计：S补升=4  S压降=0  安全闸改抬=1

```



### 根因（两条，都在 F317 的安全闸里）

1. `s_run_tick()` 每拍 `pitch_ground_view()` 把镜头压向地面 → 巡航天空占比天然 9%~17%。

   安全闸①「`blue <= 0.15` 禁降→改抬」把「天空少」当「快贴地」，判据方向反了 →

   每一拍计划降都被改成抬，压降通道等于永久关闭。

2. 同一低 blue 还喂出「压降无进展」→ `down_freeze` 4s，二次上锁。

3. 附带：`begin_leg()` 每段强制 `beat_side="UP"`，多段跑每段白送一次抬升。



### 改法（`fly_sweep\s_run.py`）

| 项 | 内容 |

| --- | --- |

| A | `_beat_side()` 删除「天空低禁降」；压降否决只留地形闸与冻结闸 |

| B | 净高度配额 `BEAT_UP_NET_MAX=1`：段内抬升比压降多 1 次 → 下一拍强制补降 |

| C | `BEAT_HIGH_DESCEND=0.62`：真高空时压降无视「无进展冻结」 |

| D | 贴地保护改相对基线：`GND_DESCEND_MIN=0.30` / `GND_DESCEND_MARGIN=0.10`（原 `WAVE_GND_MAX=0.55` 真机永不触发） |

| E | `begin_leg()` 相位跨段延续，`beat_t` 前置一周期，进段即可发第一拍 |

| F | `snapshot()` 增加「节拍 抬 x / 降 y（否决 z）」，真机一眼看升降比 |



### 离线验证（`temp/sim_f322.py`，每场景 60 拍）

| 场景（画面指标） | 改前 F317 抬/降 | 改后 F322 抬/降 |

| --- | --- | --- |

| A 巡航俯视（天空 9%~17% / 地形 5%~18%，取自真机） | 47 / 13 | **30 / 30** |

| B 中空（天空 35%~55% / 地形 20%~40%） | 30 / 30 | 30 / 30 |

| C 真高空（天空 80%~95% / 地形 0%~3%） | 30 / 30 | 30 / 30 |

| D 贴地（天空 2%~8% / 地形 58%~78%） | 60 / 0 | 60 / 0（安全闸仍全抬） |



- `py_compile`：OK

- **未做真机验收**；需重启 `助手界面.pyw` 后实跑。



### 回滚

整文件还原 `_backup_F322_20261217_S跑法自动压降\s_run.py`（原 MD5 `B70CF7B65837455EE7127FCF33446ED7` / 34239B）。





## F323 数字门补口：强紫通道纳入数字门（2026-12-17 18:25）



### 现象（离线实测，F321 版 `accept()`）

| 分数（强紫 4%） | 有无下方数字 | F321 判定 |

| --- | --- | --- |

| 0.850 / 0.855 / 0.859 | 无 | **PASS**（通道2 免检） |

| 0.860 / 0.900 | 无 | REJECT（数字门生效） |

| 0.930 | 无 | PASS（高分直通） |



分数越低越松、越高越严 —— 判据倒挂，2138.4018 那个 0.859 误报点就是走这条缝进来的。



### 根因

1. 通道2 `purple>=PURPLE_STRONG(0.04) and score>=S_STRONG(0.85)` 直接放行；

2. F321 数字门区间写死 `[S_DD(0.86), DD_GATE_DIRECT(0.93))`；

3. `accept_img()` 里 `sc < S_DD` 早退，`0.85~0.86` 这一段从未调用 `dd_struct_ok()`。



### 改法（`fly_sweep\sparkle_judge.py`）

| 项 | 内容 |

| --- | --- |

| A | 新增 `DD_GATE_LO = float(os.environ.get("FLY_SPARKLE_DD_GATE_LO", S_STRONG))`，默认 0.85 |

| B | `accept()` 数字门区间改为 `DD_GATE_DIRECT > score >= DD_GATE_LO`，强紫通道同门 |

| C | `accept_img()` 用 `_lo = min(S_DD, DD_GATE_LO)` 下传给 `dd_struct_ok()` |

| D | `dd_struct_ok(..., lo=None)` 增参，低分检查不再写死 `S_DD` |

| E | 回退开关：`FLY_SPARKLE_DD_GATE_LO=0.86`（回到 F321）或 `FLY_SPARKLE_DD_GATE=0`（整门关闭） |



### 验证

- 改后同批入口：强紫 0.850~0.925 无数字全 REJECT，带 `dd_ok=True` 全 PASS；0.930/0.950 直通；0.845 有数字也拒。

- 影响面：`temp/check_f323.py` 对本机 3141 张样本中 sc=0.84/0.85 段 126 张逐图跑改前/改后比对 —— **翻转 0 张**。

- `py_compile`：OK



### 回滚

整文件还原 `_backup_F323_20261217_数字门强紫段\sparkle_judge.py`（原 MD5 `5234A23D2D83C86A1F6262E55DCF49B2` / 53951B）。



## F324 · 镜头回到水平 + S 跑法改「高度带直白按键」（2026-12-17 19:0x）



- **怎么发现的**：F322 真机复测（`界面日志_20261217_183056.txt`）后老板三条反馈：①传送后按空格太多、快到最高点；②修后 S 跑法直接俯冲地面；③镜头不该向下、要平。日志侧证据：低头 10 次 / 抬头 2 次 / 天空救急 9 次，`S补升=17 / S压降=8`，S 跑法末态大量「天空 90%、地形 0%（不可信）」。

- **根因一（镜头）**：`pitch_level()` 的触发门槛写的是 `PITCH_LV_SKY=0.88`，但锁视角平飞时画面天空本来就常在 0.90~0.95 —— 门槛恒真，于是每 6 秒低头 90px 一次，一路把镜头压向地面。镜头朝下之后 W 的前进方向变成斜向下，这就是老板眼里的「俯冲地面」。

- **根因二（压降被吃掉）**：镜头一低头，地形占比被抬高，`_beat_side()` 的地形闸（基线+0.10、下限 0.30）就判「贴地」→ 计划里的 CTRL 被改写成 SPACE。老板手按 CTRL 能降、程序降不了，差别不在按键，而在这一条判定链。

- **根因三（空格过多）**：传送后 `TP_CLIMB_ROUNDS_NORMAL=2` 与 `TP_LIFT_AFTER=2` 叠加等于 4 轮强爬升。

- **改法**：`pitch_level()` 在锁视角下改用真朝天门槛（`LOCK_SKY_BLUE=0.97` 且 `ground<=LOCK_SKY_GROUND=0.06`）、低头幅度 90→45px；`s_run._beat_side()` 整体重写为高度带（`ALT_BAND_HI=0.80` 降 / `ALT_BAND_LO=0.45` 抬 / 带内不动），删掉地形闸、无进展静默、净配额、方向交替，只留「贴脸 0.72 强制抬」；传送爬升 2→1、`TP_LIFT_AFTER` 2→1。

- **验证**：`temp/sim_f324.py` 离线直跑 `Runner._beat_side`：高空 0.95 → 收 1~3 次 CTRL 后停在 0.75~0.80；低空 0.30 → 2~3 次 SPACE 停在 0.48~0.50；带内 0.55 → 0 次按键；地形 0.80 → 强制抬。`py_compile` OK，`check_funcs.py` 270 项全中，`selfcheck.py` 无 FAIL。

- **未做**：这轮只有离线验证与静态自检，**没有真机复飞**；`ALT_BAND_HI/LO=0.80/0.45` 是按「平飞 sky 常 0.90+」的历史口径先定的，真机第一次跑要看实际停在哪一档，必要时按日志微调。



## F325 · 消掉「无根据突升」+ 5~8s 慢降代偿 + S 起伏三倍区间随机（2026-12-17 19:46）



- **老板口径**：「正常停止飞行、判断位置或转动视角时，被误判贴地后的无根据抬升」「碰到障碍后逃脱升空，需要 5 秒甚至 8 秒缓慢下降代偿」「现在这个起伏的三倍区间，参数随机些，高度轴正负平衡就好」。航段起手与 BOSS 圈**明确不算**这次要修的突升。

- **怎么发现的**：F324 真机复飞（`界面日志_20261217_190546.txt`）里起伏有了但幅度不够，更刺眼的是航段中途反复出现「原地升高起飞 0.90s」「低速…疑似贴地失速 → 短抬升恢复飞行」「低空受阻分级脱障」——抬完没人还，越跑越高。

- **根因一（误判）**：`advance()` 拿墙钟 `dt` 当速度分母，`spd = step/dt`。判位置、转视角、刷 UI、S 跑法自己按升降（每拍 1.5s 起、随机后最长 4.5s，这期间 W 不推进）时 `step≈0` → `spd≈0` → 撞进失速分支 → `press_lift()`。**S 起伏自己在喂这条误判**，这是这次必须一起修的原因。

- **根因二（无证据抬升）**：低速短抬只看速度不看画面，飞在纯空域（地形 0%）也被当"贴地"。

- **根因三（还账方式不对）**：逃脱/脱困抬升只进 `_lift_debt` 慢账，消费端只有 `ALT_DEBT_CAP=0.60s` 的单拍一次性压降 —— 抬三下要密集按三次 CTRL，体感是猛砸、还容易砸到地面，不是"缓慢降回来"。

- **改法 A（消误判）**：`_mark_idle(used, pad)` 登记主动停顿耗时，速度分母 `spd = step/max(dt, 0.8)`（`dt` 先扣登记耗时）；`_idle_ok_until` 窗口内最多连续跳过 `IDLE_GUARD_MAX_SKIP=3` 次失速判定。登记点：`s_run_tick()` 自身耗时、S 升降/横移按键、飞行中定期刷 UI、受阻刷 UI（共四处）。

- **改法 B（抬升要画面佐证）**：`LOW_LIFT_NEED_GROUND=True`，低速短抬前过 `_low_lift_grounded()`：地形 ≥0.30 或天空 ≤0.22 才动手；无证据只重置取样、不抬、不进冷却；读数失败按旧行为放行。

- **改法 C（慢降代偿）**：`_lift_debt_add(sec, slow=True)` 额外累 `_slow_need` 并开窗 `rand(5,8)s`；`slow_descend_tick()` 窗口内每 1s 发一拍 `rand(0.20,0.35)s` CTRL 按 `ALT_DEBT_GAIN` 还账，窗口到期不无限压降；`_debt_tick()` 窗口期内不自然衰减。进队列：`press_lift()`（低空受阻脱障 / 低速短抬 / 传送落地强爬升）、`_lift_push()`（卡山崖/岩石顶）。不进队列：起飞、BOSS 圈记账。

- **改法 D（起伏随机 + 平衡）**：按住 `1.50~4.50s` 随机、间隔 `1.40~2.60s` 随机；带内 `INBAND_P=0.55` 概率也摆（近上沿只许降、近下沿只许抬）；`_balance()` 累计秒数差 >8%/0.90s 强制反向，且**只在带内生效** —— 天空 90% 时为"记账对称"按一次 SPACE 等于抵消刚做的压降。

- **验证（离线，非真机）**：`py_compile` OK；`check_funcs.py` OK 272 / MISS 0（F62 锚点同步 `and not _idle_skip`）；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0。假时钟仿真 `temp/sim_f325_srun_20261217_194222_744.py`：带内 75 拍 抬 38/110.06s vs 降 37/110.26s（净 -0.20s）；偏高 106 拍全 CTRL；偏低 103 拍全 SPACE；摆动 209 拍净 +5.75s（0.9%）；单拍均值 2.94s ≈ 旧 1.5s 的 1.96 倍。

- **未做**：**没有真机复飞**。上面 OK 只代表语法、台账锚点、离线逻辑；要确认"判位置/转视角不再无故抬升""逃脱后是缓慢下降而不是猛砸"，必须重启 `助手界面.pyw` 实跑看日志里 `idle_guard` / `low_lift_skip` / `慢降代偿` 三类新日志。



## F326 · 前置归位并入 BOSS/幻兽点 + 高度三账互通（2026-12-17 21:0x）



- **怎么发现的**（两条都是老板真机现场点出来的）：

  1. `界面日志_20261217_200253.txt` 开头「12 个传送点周边 400m 覆盖率…最低 3 个 = 瀑布湖·简易节点 88.6% / 丰饶谷地·简易节点 88.6% / 迷迹森林·星脉节点 88.9%」。三个候选全都远超 `PRE_TP_COV_GOAL=0`，于是"挑最少地区"这个动作在数字上等于没挑；同时 F287 池里 `幻域兽·阿玛尔蒂亚 (6535,1424) boss_tp` 辖区覆盖率只有 1.83%，但它**根本不在前置归位的候选池里**——两套口径各算各的。

  2. 同一份日志 20:11:13~20:11:29：抬升连入慢降队列 1.10s ×3（额度累到 3.30s，窗口到 6.6s 后）→ 20:11:16 转场受阻 → 分级脱障 L1 高飞 **15s** → 20:11:29「慢降窗口到期（余 3.30s 未还清，关窗）」。高飞窗口比慢降窗口长一倍多，慢降在整个窗口期被挂起，一拍 CTRL 都没发出去。

- **改法**：

  - 前置归位：`_pick_unswept_gate()` 的候选池 = `_hood_covs()` 12 门 + `_boss_cands(grp)`（后者本来就走 F287 的 `_tp_seed_pool`），空洞优先与退路口径统一走合并池；退路口径改成「未达目标优先，全都达标才取全体最低」，并在日志里写明候选数（`N 门 + M BOSS = K 候选`）。`gate_coverage()` 的门 N/12 口径没动。

  - 高度：新增 `_slow_credit()`（谁真按了 CTRL 谁销账，S 跑法压降通道已接）与 `_slow_pause()`（挂起时把窗口顺延，`SLOW_DESC_PAUSE_CAP=45s` 封顶）；`block_escape_staged()` 登记 `_slow_force_after=_high_until`，高飞期慢降挂起、飞完强制补**一拍**；`slow_descend_tick()` 的到期判定挪到挂起判断之后。

- **验证**：`py_compile` py3.11 OK；`check_f326.py` PASS 21 / FAIL 0（新增，专测两处口径）；`check_funcs.py` OK 273 / MISS 0；`selfcheck.py` 2026-12-17 21:05 PASS 5 / WARN 2 / FAIL 0；`check_f287.py` PASS 16 / FAIL 0。

- **未做**：**本机真机验收还在跑**，起手日志与高飞后补偿降高要以新一次一件扫荡的日志为准，静态自检不算验收。



## F329 · 城邦锁存 + 门级（ID + 中文名）二次确认：一次判清就锁住，只有「点世界地图按钮」才算跨图失效（2026-12-18 07:1x）



- **怎么发现的**（老板连续三条口令，第 3 条才是这次的设计约束）：

  1. 「索引，改，失效条件是大地图切换传送，需要点击世界地图这个按钮，普通传送不触发失效的。」

  2. 「同时，每个传送门都有 ID 的，同时有中文名确认的，所以，每次点传送门，和 BOSS 点也能直接二次确认在哪里，如果没有这一点，也加上。」

  3. 「所以，这么多前置判定，不应该出现地图认错的 BUG 才对。」

- **取证（06:00 真机 vs 代码）**：

  - `界面日志_20261218_060001.txt`：命令行 `--region xysg`；`live_pos.json` 人实际在约 `(4962.8, 6617.9)`、`region=null`、`map_name="弗利斯城邦"`；

    日志明打 `vs fls inliers=156` / `vs xysg=0` / 「底图反查：目标 xysg 配不上，画面实为 fls」，仍然「沿用当前视角继续」并按 xysg 口径起飞，F10 急停返回码 3。

  - 同轮统计：区域不符熔断 7 次、开图失败 8 次、传送兜底 6 次、`自愈退层动作=M` 0 次 —— 判据全都在打，但**没有任何一处把「人到底在哪张图」记下来**。

  - 代码侧：`probe_zone()` 每次都重跑三区 sift；`_ZONE_MISMATCH` 在 `fly_sweep._tp_relocate_scan()` 起手就 `clear_zone_mismatch()`；UI `_player_region()` 的 5 条入口各猜各的；

    `read_region_hint()` 先读 `temp/run_region.json`（`fly_sweep._touch_run_region()` 30 秒写一次的**任务区广播**，本意给 UI 切图），把任务区当成了所在地。

- **改法（新建 1 个模块，改 5 个文件）**：

  - 新增 `zone_lock.py`：`temp/zone_lock.json` 城邦锁存（`zone / src / inl / why / ts / ttl / evidence`，`TTL_DEFAULT=900s` 刚好一个扫图段），

    `set()/get()/zone()/same_as()/describe()` 读写；`gate_of(zone,name)` 按中文名查 `marks/tp_truth.json` 真值记录；

    `zone_of_gate(gate_id)` 用 `worldmap_<号>.json` 前缀反推城邦（`100`→xysg、`101`→fls）；`name_by_id()` 反向查中文名；

    `gate_confirm(zone,name,tag)` = 中文名取记录 → 门 ID 反推城邦 → 与预期区比对，一致写锁、不一致**不改锁**；`invalidate(why)` 只服务世界地图按钮。

  - `mapsafe.probe_zone()`：底图反查判出城邦的那一行之后写锁并打印「[锁存] ← <区>（inliers=N）」，异常只记录不影响判定。

  - `tp_teleport._ensure_zone()`：配准命中、逐区反查命中两处写锁（`src` 分别为 `ensure_map` / `sift`）。

  - `tp_teleport.truth_points()`：返回点元组第 4 位补 `id`；`teleport_by_name()` 传送成功后调 `gate_confirm()`，日志「✔ 门级二次确认（gate_id 中文名）」，

    并把门写进门账本（`homegate.save_pos(..., src="gate")`），失败只记原因不影响已完成的传送。

  - `homegate.py`：`to_zone()` 的 `ZONE_BACK_WORLD` 分支与家园 `home_map` 分支点「世界地图」按钮后 `_ZL.invalidate("world_map_switch: …")` —— **全项目只有这两处失效**。

  - `助手界面.pyw`：`_player_region()` 优先级重排（`live.map_name` → `zone_lock` → `hg_pos` → `live.region` → `region_hint` 且 `src=="run"` 时弃用 → 坐标兜底仅单图命中，双命中返 None），

    新增 `_region_from_name()` / `_hg_pos_region()` 两个辅助；`_stages()` 打「★ F329 判图：<区>（依据 <src>）｜任务图 <reg>」。

  - `zone_switch.py`：落地复核以锁存为参考，`got` 是别的图且锁存也不等于目标 → 打「✘ … 切图失败，收队，绝不带错误图口径进扫荡段」并 `return 1`（旧版是假成功后交给扫荡段再校一次）；**不清锁**，改为 `zone_lock.set(got, src="zone_switch_landed")` 记下真实落点 —— 判错也是证据，清锁会破坏「唯一失效条件」。

- **07:3x 收口（自查补两处缺口）**：

  - `homegate.to_zone()`：`st == zone` 且连续两次双判据一致 → `zone_lock.set(zone, src="to_zone")` 写锁（最硬证据，不用再跑一遍 SIFT）。

  - `homegate.to_zone()` 的 `ZONE_BACK_WORLD` 分支（在区域图上点「世界地图」回上层）原本**没有**失效调用 —— 这里正是跨图链路起点，已补；家园 `home_map` 分支已有。现在全项目 `invalidate()` 调用点**只有这 2 处**，均由点「世界地图」按钮触发，`temp/check_f329.py` 的 D8/D10 会守这条。

- **验证**：`py_compile` 五文件 rc=0、`助手界面.pyw` AST OK；`temp/check_f329.py` **PASS 43 / FAIL 0**（A 锁存基础 B 33 点名册 ID/中文名/城邦前缀 C 门级确认 D 失效条件与写锁静态 D5-D10（D8 世界地图失效恰 2 处 / D9 to_zone 写锁 / D10 其他模块禁止 invalidate）E mismatch 收队与 E4 落地不清锁 F 判图优先级 G 模块导入）；

  `check_funcs.py` OK；`selfcheck.py` `PASS 5 / WARN 2 / FAIL 0`（影子报告 `output\自检报告_20261218_071025.md`）。

- **回滚**：改前备份 `J:\GAL\蓝色星原助手\fly_sweep\temp\_bak_f329_20261218_070321`（`mapsafe.py` / `tp_teleport.py` / `homegate.py` / `zone_switch.py` / `助手界面.pyw`）；

  删掉 `temp/zone_lock.json` 即等于关掉锁存（各调用点都有 try 兜底，锁存缺失时退回旧判定链）。

- **未做**：**真机复飞未做**。验收要老板跑一次「人在 fls、任务给 xysg」：看是否只反查一次就写锁、是否插 `[传送切图→xysg]`、落地复核是否一次性过；

  再看普通传送后 `temp/zone_lock.json` 是否仍在、点「世界地图」按钮后才变空。



## F328 · 按 M 时 UI 地图反复切换的根治 + 找回「以前在这个地方能传出去」的老路（2026-12-18 05:5x）



- **怎么发现的**（老板两条口令，第 2 条才是这次的钥匙）：

  1. 「③ 按 M 时 UI 地图反复切换：能修，那就修。」

  2. 「为什么之前没有这个问题，之前多次在这个地方，都传送出去了。对比下，不要重复制轮子。」

- **对比取证**（82 份 `界面日志_*.txt` 全量统计 + 两份细读）：

  - 时间线：12-08~12-12 早期日志基本没有 `inliers=0` / `F273` / `开图失败` / `传送兜底`；12-13 起异常抬头，12-14~12-16 高频；12-18 那轮 xysg 最惨 —— `inliers=0` 27 次、`F273` 7 次、开图失败 7 次、传送兜底 4 次、落地 0 次。

  - 成功样本 `界面日志_20261217_211147.txt`（fls）：第 1 次判图 `inliers=469` 直接过 → 点名 → 命中传送按钮 `(1394,835)` → 落地重锁。**一次判图就过，压根没进 F273**。

  - 失败样本 `界面日志_20261218_045903.txt`（xysg）：起点 `(4585,6575 h=162)` → `[地图判定]` 第 0/1/2 次全 `inliers=0` → 「大地图已开、配准不过 → 不按 M」×2 → 「F273 自愈：先退这一层再重开」→「自愈退层动作=M」→ 外层重开再按 M …… 这就是老板看到的「地图来回切」。

- **根因（两层，第二层才是「以前能传」的分水岭）**：

  - ① `mapsafe.ensure_map()` 只拿**调用方给的 zone** 配底图，配不上就当「图没开对」，最后交给 F273 按 M 退层；可人实际站在**另一个城邦**，按 M 只会把图关掉、外层再按 M 打开，永远配不上 —— 死循环。

  - ② 同一件事老代码早有解：`tp_teleport.do_teleport()` 里 `_map_zone()` / `_ensure_zone()` 会**先反查画面属于哪个城邦**，不在目标区就走 `homegate.to_zone()` 切过去（`tp_teleport.py` 注释 2026-12-12 就写明「M 键冒险地图只画 xysg，fls 地图只在区域图里；跨区正确姿势是 homegate 切区，不是反复开关 M 图」）。但后来新增的「前置传送归位」`_tp_relocate_scan()` 走的是 `tp_goto.goto()` **直连小路**，绕过了 `_ensure_zone`。**这才是「以前多次在这个地方都传出去了、现在传不出去」的差别**，不是地图变了、也不是传送机制坏了。

- **改法（不造新轮子，全部复用存量）**：

  - `mapsafe.py` 新增 `probe_zone()` —— 把 `tp_teleport._map_zone()` 里那段「逐区配一遍取最高 inliers」提成公共函数；另加 `ZONE_CANDIDATES=("fls","xysg","xll")`、`_ZONE_MISMATCH`、`zone_mismatch()`、`clear_zone_mismatch()`。

  - `mapsafe.ensure_map()`：第 2 次「图已开但配不上」、正要交给 F273 按 M 的那一刻，先 `probe_zone()` 反查一次（`probed` 保证一轮只查一次，不重复烧算力）。反查是别的区 → 记熔断、**不按 M、不自愈**，直接 `return False` 交上层切区；判不出区 → 保持原 F273 行为**一字不动**（不瞎判）。熔断生效后同一目标区再进来一步就返回，不再空跑 sift、不再动键盘。

  - `tp_teleport._map_zone()` 改成调 `mapsafe.probe_zone()`，日志前缀仍 `[跨区]` —— 一份实现两处用。

  - `fly_sweep._tp_relocate_scan()` 在 `for nm in names[:2]` 之前补跨区前置：`clear_zone_mismatch()` → `tp_teleport._ensure_zone(grp)`；失败只记日志并返 False（**不盲点传送按钮**），通过（`same` / `switched`）才按点名传送。

- **验证（离线，非真机）**：`py_compile` mapsafe / tp_teleport / fly_sweep 三个 rc=0；新增 `check_f328.py` **PASS 19 / FAIL 0** —— 用替身拦 `sift/tap/escape_layer`，确认「反查到 fls → 一次 M 都不按、自愈一次都不触发」「熔断后同目标区 0 次 sift / 0 次 tap」「`ensure_map(fls)` 成功路径未被误伤」「判不出区时 F273 原样保留」「接线检查 `_tp_relocate_scan` 确实调了 `_ensure_zone`、`_map_zone` 确实复用 `probe_zone`」；`check_funcs.py` OK 274 / MISS 0；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0。

- **未做**：**没有真机复飞**。要确认「按 M 不再来回切、该传的能传出去」，必须用「`--region xysg` 而人实际在 fls」的场景实跑一次，看新日志里是否出现 `底图反查：目标 xysg 配不上，画面实为 fls` 与 `跨区前置通过（switched）`。



## F333 · 任务区收口到「人实际所在的图」：UI 手选图让位于当帧证据，家园区保持 UI 所选图（2026-12-18 09:2x）



- **怎么发现的**（老板 2026-12-18 两条口令，第 2 条才是本轮口径）：

  1. 「在 fls 地图任务区必须 fls，在 xysg 任务区必须 xysg；家园可以先放过。」

  2. 「动手把任务区与所在图一致给做了，家园区就先放过吧，目前 UI 上还残留有地图选择的选项，但是被锁死了，这很好，在哪个地区这个选项就跳到哪个地图，家园就先保持默认，飞往 UI 上选择的地图。」

- **取证（沿用 F332 事故账本，只读）**：

  - `temp/run_region.json`（07:40:36）写 `region=xysg`；同刻 `temp/live_pos.json` 写 `region=fls / map_name=弗利斯城邦`；`temp/zone_lock.json`（07:37:20）`zone=fls / src=sift / inl=148` —— **三个账本各自都对，但任务区取的是 UI 那个**。

  - 链路：`助手界面._stages()` → `_cmd(reg)` 拼 `--region xysg` → `fly_sweep.REGION_CODE=xysg` → `_reloc_region()` 最高优先 → `pre_task_reorient()` → `tp_teleport._ensure_zone(xysg)`；而 `_player_region()` 明明已判出 fls，只写进 UI 日志，**没有任何一处拿它去改任务区**。

- **改法（改 3 个文件 + 新增 2 个自检）**：

  - `fly_sweep.py` 新增 3 个函数（插在 `_reloc_region()` 之前）：

    - `_live_doc(max_age=180.0)`：直读 `temp/live_pos.json`，只卡时效，不走 `locate_source.read_live()` 的坐标分数过滤（那层会把 `map_name` 丢掉）。

    - `_obs_region()`：判「人此刻在哪张图」，只认当帧硬证据，优先级 `live_pos.map_name`（新芽→xysg / 弗利斯→fls）→ `zone_lock.zone()` → `live_pos.region` → `locate_source.last_local_ok()`；判不出返回 `(None, "判不出")`。

    - `_align_task_region(why="起手")`：与当前 `REGION_CODE` 比对，一致就早退（幂等）；不一致则四账同步（`REGION_CODE / REC_KEY / NODES_JSON / EXPLORED_PNG`）+ `sparkle_watch.set_region()` + `_touch_run_region(force=True)`，日志打「命令行/UI 给的是 X，但人在 Y（依据）→ 任务区改为 Y」；判不出时一个字都不改，日志打「任务区保持 X」。

  - 接线：`fly_sweep.run()` 第一动作（`boss_escape` 之前）、`mm_scan_run()` 拉网起手各调一次，异常只 `log` 告警并按 `--region` 继续；`gap_sweep.run_plan()` 在 `F.REGION_CODE = region` 之后收口，被改写则回写局部 `region = _reg2` 与 `F.REGION_CODE`（补扫进程是独立进程，必须自己收口一次）。

  - `助手界面.pyw._stages()`：删掉 `task in ("tp","gap") or switch_map → first = sel` 的三个分支，统一 `first = now_reg or sel`；补扫 `order = [sel]` → `order = [first]`；`now_reg != sel` 时日志打「UI 选的是 X，人在 Y → 本段任务区按 Y」。F329 判图日志同步改成 F333 口径（判不出时明写「按 UI 所选图飞」）。

  - UI 地图选项 `ttk.Radiobutton`（`self.region`）**原样保留、不回写**：它从"决定任务区"降级成"判不出时的兜底 + 家园默认值"，仍随 `_loc_apply()` 跟随识别结果，符合老板「选项锁死、在哪个图就跳哪个图」。

- **验证（离线，非真机）**：

  - `py_compile fly_sweep.py gap_sweep.py 助手界面.pyw` → 全 OK（3.11 venv）。

  - `check_f333.py`（静态）：**PASS 35 / FAIL 0** —— 三函数齐备与判据顺序、四账同步、force 刷新广播、幂等与家园口径、`run/mm_scan_run` 两个接线点、`gap_sweep` 收口、UI 旧分支清除与 `order=[first]`、备份目录在位。

  - `t_f333_align.py`（离线行为，打桩 `_live_doc/zone_lock/locate_source`，`LOG_DIR` 指向临时目录，**不碰真实账本**）：**PASS 14 / FAIL 0** —— C1 人在 fls 给 xysg→收口 fls（`NODES_JSON`/`EXPLORED_PNG` 同步换）；C1b 幂等不重复改写；C2 反向→xysg；C3 判不出→保持 `--region` 且不 force 刷广播；C4 仅 `zone_lock` 可收口；C5 仅 `live.region` 可收口；C6 证据过期不算数。

- **未做**：**真机复飞结果以本轮 UI「一键扫荡」的实测日志为准**（老板 09:1x 已授权直接跑、不用再问）。验收要点：界面日志出现「F329/F333 判图：所在图（依据）｜UI 地图选项 X｜任务区 Y」，且 `fly_sweep` 日志出现「F333 任务区收口…任务区改为 Y」，随后不再出现异区起手（`--region` 与人在的图不一致时）。



## F333 补口 · 一致不等于对齐：`REGION_CODE` 对了，`REC_KEY` 与 `run_region.json` 还是错的（2026-12-18 09:40）

- **怎么发现的**：09:24 首次 UI「一键扫荡」真机复飞，F333 三条起手日志全部 `任务区一致，不改`（人在 fls、任务区 fls），

  但事后核对账本：`temp/run_region.json` 仍是 `{"region":"xysg","pid":27872/57328}`，`ts` 每 30s 被刷新。

  说明「一致分支直接早退」留了个盲区：它只比 `REGION_CODE`，不管四账和广播有没有被别人改坏。

- **两个具体坑**：

  1. `gap_sweep.py` 这类独立进程只做 `F.REGION_CODE = region`，`REC_KEY` 不在它手上 → 它 `log()` 里的

     `_touch_run_region()` 会按自己的 `REC_KEY`（可能是上一张图）把广播写错图；

  2. 上一轮遗留的 `run_region.json` 不会被纠偏，界面/别的脚本读 hint 时会被旧图带偏。

- **改法**（`fly_sweep._align_task_region` 一致分支，`REGION_CODE` 一字不动）：

  - 新增 `_run_region_broadcast()`：读回 `temp/run_region.json` 的 `region`；

  - 一致时若 `REC_KEY` 不对 → 归位，`NODES_JSON` / `EXPLORED_PNG` 同步对齐；

  - 若账本被动过或广播 ≠ 真实图 → `_touch_run_region(force=True)` 重写；都对齐则什么都不写；

  - 日志仍一行，必要时后缀「（账本/广播已对齐）」，不刷屏。

- **验证**：`check_f333.py` **PASS 43 / FAIL 0**（新增 9 节 8 条断言：一致分支绝不改 `REGION_CODE`、必须对齐 `REC_KEY`/两账、必须读回广播）；

  `t_f333_align.py` **PASS 18 / FAIL 0**（C7 广播是旧图 → force 修正；C8 广播已正确 → 0 次 force；C9 `REC_KEY` 被独立进程改坏 → 归位）；

  `py_compile` OK（改动前已存 `_backup_F333_20261218_任务区跟随所在图/fly_sweep.py.pre_补口_0940`）。

- **顺带记一笔本轮真机状况（与 F333 判定无关，但影响验收）**：09:27:27 出现

  `门禁中止（一条龙已停止）：输入前门禁失败：游戏不在前台且无法置前` —— 当时 Marvis/终端在前台抢窗口所致；

  之后 `小地图不可见 / 本地视觉未出坐标 / [区域自检] fls 配不上` 连续出现，覆盖率停在 27.2% 未达 88%，

  补扫 2 轮后按流程切下一张图。**F333 判定链本身没问题（全程任务区 = 人所在图 = fls，无异区起手）**，

  飞行推进失败是画面/定位侧的问题，需另开功能号处理。



## 2026-12-18 11:11 F334：门覆盖体检单不改，BOSS/幻兽点单列成「BOSS 2/4」



- **怎么发现的（老板三问）**：①「GATE_COV_DONE=0.60 之前这条有运行成功过吗」②「有些区域是凸出去的，凸点正好是该区域 41% 的话，就很难达成单区域覆盖率 60%」③「之前就有的算法，之前怎么运行就怎么运行吧，没出错就不改了」。

- **取证结论：跑通过，而且是满覆盖**：`marks/gate_cover_fls.json` 2026-12-17 21:17:48 记 `covered=12/12`，12 门最低 **62.29%**（瀑布湖·简易节点）；`marks/gate_cover_xysg.json` 2026-12-16 11:32:20 记 `12/12`，最低 **90.46%**（残迹深涧）。日志侧 10 份 `界面日志_*.txt` 共 74 条「门覆盖判断」，12/12、7/12、2/12 都出现过 —— 它一直是「报数不拦动作」的体检单，也确实把「12 个门辖区全被扫到」这种状态报出来过。

- **凸点 41% 的担心已排除在结构之外**：F281 起分母是「红线内 − 中心禁飞圈」，凸出到红线外的不可飞地形根本不进分母，凸点不会把单辖区压死在 41%。满覆盖图的最低辖区 62.29% 就是贴着实测值走的。

- **改法（一个字节都不动原算法）**：`gate_coverage()`、`_gate_cover_write()`、`GATE_COV_DONE` 全部保持原样。新增三件只读件：`boss_coverage()`（口径复用 `_boss_cands()`，与 F287 分区传送同一批候选点）、`_boss_cover_write()`（独立文件 `marks/boss_cover_<区域>.json`、同样 60s 节流）、`_boss_cover_line()`（日志一行）。调用点只在分区传送里 `gate_coverage()` 之后加一次 `boss_coverage(_grp)`，**不进 `_miss_names`、不进 `_pool`、不影响任何返回**。

- **界面**：`助手界面.pyw` 新增 `_boss_cover()`／`_boss_cover_txt()`，状态栏在「门 9/12」后单列「BOSS 2/4」；判不出整段不出现，不给工具栏加噪。

- **为什么不合并成一个数**：并进 12 门分母就是 F287 明令禁止的 N/16，会把老板定义的「门覆盖」口径弄脏。BOSS 点只作候选、独立评估。

- **验证（离线，非真机）**：`py_compile` 两文件 OK；`boss_coverage('fls')` = 0/4（阿玛尔蒂亚 0.0%、雷冠牦 0.0%、柯瑞夏 31.0%、炎鬃霸主 56.4%）；`boss_coverage('xysg')` = 2/5（巨刺凶鸟 0.0%、铁鬃霸主 7.3%、角斗蜥 25.6% 未覆盖）；同轮 `gate_coverage(write=False)` 复算 `total=12`、`done=0.6` 未变。

- **未做**：没有真机验收。要看到「BOSS 2/4」出现在状态栏，必须重启 `助手界面.pyw` 后跑一轮一键扫荡（本轮紧接着做）。备份：`_backup_20261218_110802_fly_sweep.py` / `_backup_20261218_110802_助手界面.pyw`。



## 2026-12-20 08:19 F346：抓屏 blank 残留复位 —— 游戏转前台后 BitBlt 回退拿到的有效帧不再被判失败



- **一句话**：`meta["blank"]` 是「上一次 PrintWindow 失败」的残留，`wgrab._capture()` 在 BitBlt 回退成功后没清它，

  而 `win_lock._capture_retry()` 拿 `not meta.get("blank")` 当成功硬门 —— 好帧照样被判失败。

- **现场（老板手动切入游戏后）**：07:36:51 游戏启动 → 07:38:52 主进程持锁 → **07:40:23 起连刷 CAPTURE_FAIL**。

  `073852.log` 26 条、`074156.log` 27 条，形如

  `CAPTURE_FAIL backend=bitblt hwnd=788412 attempt=3/3 reason=PrintWindow 返回空帧（ret=0）`；

  另有 15 个只有「已锁定窗口 + CAPTURE_FAIL」两行的秒退日志（`074026/074028/074202/074241` 等）。日志里

  reason **不带**「BitBlt 也为空」—— 说明 BitBlt 这一路其实是成的，是被 blank 判死的。

- **判据链（三行代码自证）**：`wgrab.py:557` PrintWindow 空帧 → `meta["blank"] = True`；

  `wgrab.py:581-584` BitBlt 成功只 `meta.update(src="bitblt", ok=True)`；`win_lock.py:359`

  `if raw and w > 0 and h > 0 and not meta.get("blank")`。三处对不上，就是这次的病根。

- **为什么之前没炸**：PrintWindow 在游戏被遮挡/后台时是好的（本机 08:21 实测 occluded=True 时仍

  `src=printwindow ok=True` 5/5），回退分支根本走不到。老板一手动切到游戏前台，PrintWindow 恒 ret=0，

  每帧都走回退、每帧都撞残留 → 一条龙第一步就死。

- **改法**：BitBlt 成功分支补 `meta["blank"] = False` 与 `meta["reason"] = ""`，共 2 行。所有失败分支

  仍是 `blank=True`（语义不变）；PrintWindow/BitBlt 实现、遮挡拒绝、`md=printwindow`/`md=bitblt`

  强制档、锁窗与玩家输入链**一个字节未动**。

- **归因（老板要的「如果不是你修的问题则回滚」→ 回滚不成立）**：8 个历史版本

  （12-05 两个、12-11 一个、F275~F280 五个）＋F346 回滚点，**没有一版复位过 blank**，

  缺陷 2026-12-05 就在；`win_lock.py` 自 2026-12-05 20:44 未改。回滚只会回到同一个 bug。

  用 `f346_probe.py` 分别加载回滚点与当前版本跑同一组 mock：**旧版 `blank=True` 硬门拒绝，

  新版 `blank=False` 放行**，回滚无效已是实证而非推断。

- **验证**：`py_compile` OK；离线 7 场景 **PASS 22 / FAIL 0**；真机 hwnd=788412 真实 BitBlt 回退链路

  6/6 通过（stats `pw_blank=1 fallback_bitblt=1`，返回帧 std=60.29、`blank=False`、硬门 True）。

- **未做**：没能在不抢老板前台的前提下复现「游戏在前台 PrintWindow ret=0」，该项留给下次真机扫荡，

  验收判据是当天日志 `CAPTURE_FAIL` 归零。

- 备份：`backup\F346_20261220_081929_抓屏blank残留复位\`（含 `wgrab.py` / `win_lock.py` 对照 / `README_回滚说明.txt`）

## F347 地图开/关复核禁宽档 + 任务区广播校正 + 判不出不再放行（2026-12-20 10:05）



**老板口径**：「两天前绝对没问题，问题一定在你昨天改的代码上，查之前的代码和对话记录修复」。



**现场（12-20 08:27:28 起，主进程 pid=5168，命令行 `--region fls`）**

- 08:27:40 起点定位 `(1506,242)` OK、`F333 任务区一致不改`、前置归位选「终战之痕·星脉节点」→ 08:27:42 进入传送判区。

- 08:28:20~08:30:22 每 **20 秒**一轮：`模板扫描：默认尺度空命中 → 按缩小视野档补扫，命中 50/51/52/53/56/50/51`

  → `[跨区] vs fls inliers=0` / `vs xysg inliers=0` → `两区配准都不过门禁 → 判不出，不盲切`

  → 下一次循环。整段**从未出现 `mm_scan_run` 航段起手**，人定在原地 2 分钟。

- 08:30:22 `temp/run_region.json` 被写成 `{"region":"xysg","pid":5168}` —— 与主进程 `--region fls`、与 F333 结论矛盾 → UI F285「锁图」防跨图误跳失效，画布跳 xysg。

- 08:30:26 老板按 F10，停止链路正常（`stop.flag` + `taskkill /T /F` 返回码 0），但**之前那 2 分钟没有任何输入动作**，所以体感是「F10 也没反应」。



**根因（三条，全部有现场帧实证）**



1. `tp_map.map_open_now()` 是开/关图**复核门**，内部 `scan(img)` 用了默认 `wide=True`。

   3D 野外画面在缩小视野档下**假峰命中一堆**：用 08:27~08:30 的四张现场帧实测，

   旧逻辑 `bigmap_open()` 分别返回 None/False，但 `scan(wide=True)` 命中 **19/22/22/23** 个，

   `n>=2` → 一律判成「**大地图还开着**」。而画面其实是 3D 野外（`bigmap_open` 明确 False）。

   后果：`close_map()` 以为图开着 → 按 M（**反过来把图打开**）→ 再复核又假阳 → 再按 …

   每轮复核 20 秒，`tries=3`＋ESC 兜底最多 8 次复核，且 `_tidy()` 把 False 返回值吞掉不打日志。

   这就是「点开始后卡住、F10 像没反应」的直接机制。



2. `tp_teleport._ensure_zone()` 判不出时 `return True, "unknown"` —— 把「判不出」当成

   「已在目标区」放行。于是上层继续走 → 下一次判区又判不出 → 又返回 True，形成 20 秒一轮闭环。



3. `temp/run_region.json` 是**单文件多写者**：任何 import 了 `fly_sweep` 的旁观进程

   （也解释了 08:27:43~08:28:22 那 7 个只写「已锁定窗口」89B 就退的短日志）只要触发一次

   `log()`，就会用**模块初值 `REC_KEY="xysg"`** 覆盖主进程广播的 fls。



**改法（只动复核口径与广播前置条件，不碰飞行/坐标/输入判据）**

- `tp_map.py::map_open_now(..., wide=False)`：复核门**默认禁止宽档补扫**；确有「图在但图标被面板遮」的场景由调用方显式 `wide=True`。宁可漏判 None，绝不许假 True。

- `tp_map.py::close_map(..., budget=8.0)`：加**总耗时预算**，超预算立即返回 False 并打

  `⏱ 关图复核超预算 / 兜底跳过`，不再拿整分钟等一个已判不出的复核；ESC 兜底同样受预算约束（防连按把世界推回主页面）。

- `tp_teleport.py::_ensure_zone()` 判不出 → `return False, "unknown"`（如实失败，日志明说「传送中止，不在地图上盲点」）。

- `tp_teleport.py::_tidy()` 看回执：`close_map=False` 必留一行日志，不再静默吞。

- `fly_sweep.py::_touch_run_region()`：新增 `_REGION_READY` 标志 —— 本进程没解析过 `--region` 时，从 `argv` 取 `--region` 真值广播；两者都没有就**不写**，绝不拿初值 `xysg` 冒充任务区。



**验证**

- `py_compile` OK（tp_map / fly_sweep / tp_teleport）。

- `check_funcs.py`：**OK 287 / MISS 0**，根目录覆盖正常。

- `selfcheck.py`：**PASS 5 / WARN 2 / FAIL 0**，报告 `output\自检报告_20261220_100133.md`。

- **现场帧回归实测**（同一批 12-20 08:27~08:30 真实帧，旧/新口径对跑）：



| 现场帧 | bigmap_open | 旧 scan(wide=True) | 旧判定 | 新 scan(wide=False) | 新判定 |

|---|---|---|---|---|---|

| map_gate_probe.jpg (08:30:22) | None | 19 | **True（误判开图）** | 0 | False/None ✅ |

| sift_fls_tpz_live_fls.jpg (08:28:21) | False | 22 | **True（误判开图）** | 0 | False/None ✅ |

| sift_xysg_tpz_live_xysg.jpg (08:28:22) | False | 22 | **True（误判开图）** | 0 | False/None ✅ |

| g2_tpz_live_fls.jpg (08:28:21) | False | 23 | **True（误判开图）** | 0 | False/None ✅ |



  → 四张真实 3D 野外帧，旧逻辑 4/4 全部误判「地图还开着」，新逻辑 4/4 正确判「没开」。



**未做**：没有在老板前台做真机扫荡验收（不抢键鼠）。验收判据：下次开扫日志里

`[跨区]` 不再出现每 20 秒一轮的「按缩小视野档补扫」，且 `run_region.json` 的 `region` 全程等于 `--region`。



- 回退开关：本项**无环境变量开关**，回退 = 从备份目录还原三个文件（见下）。

- 备份：`backup\F347_20261220_095641_地图复核禁宽档_任务区广播校正\`（`tp_map.py` / `fly_sweep.py` / `tp_teleport.py`，改前原件）



## 2026-12-20 11:47 F348：传送落地 = 本段作废，不再按旧轴续飞；落点重跑段首选向 + F290 空洞优先



老板原话：「1。索引，按旧轴续飞。全程不重选方向、不重跑 F290。改成重选方向，就用原来已有的空洞判定条件。」



定级：**纯取向逻辑替换，不动任何输入/定位/急停判据**；只影响「传送脱困后这一段怎么飞」。



### 一、旧行为（F67 / v22）到底干了什么

- 位置：`fly_sweep.py::mm_scan_run()` 传送脱困分支（原 10174 起）。

- 顺序：`read_pos()` → `p.align(axis)` 对齐**传送前的旧航向** → `rest = max(20.0, leg_m - dist)` →

  `rt = 落点 + rest·(cos axis, −sin axis)` → `p.advance(rest, rt, deg=axis)`。

- 全程**没有** `_sweep_pick_axis()`，**没有** F290。等于「传送只是换了个起点，方向原样继承」。



### 二、真机证据（2026-12-20，贡多洛镇重复扫）

- 11:02:34 传送成功；11:02:36 `⇢ 传送脱困落点 (4286,4174 h=51)，按新位置续飞 400m`。

- 该落点与 10:55:58 已扫过的 `(4286,4174 h=176)` 同点 → 落点后 400m 段又压倒已扫带。

- 落点最近未扫空洞在 **264° / 441m**；旧轴 53° 是 11:01:08 的**红线避让角**（`红线约 9m（HARD）→ 起飞前改道 53°`），

  不是空洞选向。段中/段末距最近空洞 599m / 763m，远超 420m 阈值 —— 按 F290 判据本段本就「落在已扫区」，

  该改飞 264°，旧链路却一路 53° 飞完。



### 三、改法（只改这一块）

```

if "传送脱困" in why:

    cur = read_pos() or read_pos(timeout=3.0, allow_stale=True)

    if cur is None:                     # v20 三态：暂盲再读一次

        time.sleep(2.0); cur = read_pos()

    _land_axis = getattr(cur, "h", None) or _base_axis

    log("   ⇢ 传送脱困落点 %r → 航段 %d/%d 作废（已飞 %.0fm），开新段在落点重选向（基准 %.0f°）")

    axis = float(_land_axis) % 360.0

    _base_axis = axis                    # F259：基准只跟选向层

    lane = (axis + 90.0) % 360.0

    _f290_jump = 0; skip_n = 0; stuck = 0

    continue                            # 本段就地作废，交给下一段段首重选向

```

- 下一段段首（9945 起）原链路自动生效：`_sweep_pick_axis()` → `MM_HOLE_ON` 段级空洞优先 → 禁飞绕飞 → 红线。

- **重选向用的还是原来那套判据**：`sweep_log.best_heading()`（4 主方向比 300m 内空白、禁飞 veto）

  ＋ `_hole_cells()`（黄层 256m 未扫格，内建红线 <45m / 禁飞圈 / 轮廓外剔除）＋ `MM_HOLE_AHEAD_M=420m`。

  新增阈值 0 个、新函数 0 个、新开关 0 个。

- `_f290_jump` 清零语义：落点视为新起点，允许再跳一次已扫段，上限仍受 `MM_HOLE_JUMP_MAX` 约束（防抖不变）。



### 四、验证

- `py_compile fly_sweep.py` rc=0。

- 作用域：`for i in range(legs)` 在 9945；`_base_axis` 9937、`_f290_jump` 9941 已初始化；`continue` 在循环体内合法。

- `check_funcs.py`：OK 288 / MISS 0（F67 状态改「被取代」后不再参与校验，新增 F348 锚点全部命中）。

- `selfcheck.py` / `feat_audit.py` 见当轮执行结果。

- **未上真机**：重启 `助手界面.pyw` 后开扫，日志应出现 `航段 N/M 作废 … 开新段在落点重选向（基准 X°）`，

  且不再出现 `按新位置续飞`。



### 五、回退

- `backup\F348_20261220_114714_传送落地作废本段_落点重选向\fly_sweep.py` 覆盖回旧行为，无开关。



### 六、已知未覆盖

- `run()`（约 11570）里同名旧续飞分支未动：那是「定向冲界验证」单段函数，无扫图记录、无 F290 上下文，不在一键扫荡主链路。





## 2026-12-20 11:56 F349：小地图裁剪改「固定圆优先」——检测降级为健康检查，失败也不换位置



老板原话：「1.索引，裁剪该按固定圆做，检测只该当健康检查用；健康检查失败也不许换位置。把这个干了，然后自检有没有问题，没有就按照流程上真机测试修改的两个功能。」

定级：**只改裁剪圆的来源，不动任何匹配阈值/放行判据**；唯一行为变化是「再也不会裁错位置」。



### 一、病根（日志 + 真机实测，非推测）

- `mapcore_locate._circle()` 原逻辑：先 `detect_minimap(frame,(w,h))` 自动标定；**检测失败就回退 nav layout 固定圆** `(64,45,160,160)`，缩放到 1600×900 得 `(144,125,r80,"layout")`。

- 该圆与真机自动标定圆 `(120.4486,102.9222,76.8795)` 相差 **x+23.55 / y+22.08 / r+3.05** → 裁剪框整体右下偏，小地图帧错位。

- 错位帧必被定位链判死：`visibility_quadrants=(1.0,1.0,0.57,1.0)`，第三象限余量仅 0.22；贴界/天空纹理不足 → `visible=False` → `lose(preserve_global=False)` → 108.9s 定位丢失（10:58:21→11:01:01）。

- 老板口径：小地图在画布上是死位置；`prior_circle(1600,900)=(120.42,102.96,76.95)` 与实测仅差 0.071px，检测对裁剪零增益。



### 二、改法（两文件，零阈值改动）

1. `mapcore_locate.py`

   - 新增 `F349_FIXED_CIRCLE=True`、`CIRCLE_HEALTH_PERIOD=8.0`、`CIRCLE_HEALTH_DRIFT=0.12`、`CIRCLE_HEALTH` 状态字典。

   - 新增 `_fixed_circle(width,height)`（`bsm.calibrate.prior_circle`，按实际帧尺寸等比，1280×720 → r=61.56）。

   - 新增 `circle_health()` 只读快照 + `_circle_health(frame,client_size,fixed)`：**限频 8s** 跑一次检测，记 `probe-error`/`detect-fail`/`detect-drift`/`detect-ok` 与漂移量，**任何分支都不改裁剪圆**。

   - 重写 `_circle()`：恒 `return cx, cy, radius, "fixed"`，**layout 兜底分支整段删除**。

   - `read_frame` 输出加 `"circle_health"`（诊断用，不参与裁剪）。

2. `heading_local.py`：`circle_of(frame)` 改为直接 `prior_circle(w,h)`，与主链同一口径；检测崩溃/纹理不足不再让 heading 圆为 None，同时省掉每帧一次标定。



### 三、验证

- `py_compile mapcore_locate.py heading_local.py` rc=0。

- 离线自检 `temp/t_f349_circle.py` **21 项全 PASS**（帧：`aa_probe.png` 检测失败、`aa_tpname_1_end.png` 检测成功）：

  - 圆==`prior_circle`、与真机实测差 0.071px、不再是 layout 圆；裁剪框恒 `(25,12,219,194)`，`frame_from_client` 出 310×290；

  - 检测抛异常/返回 None/返回 layout 漂移圆 → 圆一律不变，健康记 `probe-error`/`detect-fail`/`detect-drift`（drift=0.306）；

  - 真机正常帧 → `detect-ok drift=0.001`，**裁剪仍用固定圆**；限频生效（连调 5 次 n 不增）；

  - `heading_local.circle_of` 同值且检测崩了照旧出圆；1280×720 等比 r=61.56。

- `check_funcs.py` OK 289 / MISS 0；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0；`feat_audit.py` rc=0。



### 四、回退

`backup\F349_20261220_115343_小地图固定圆_检测降级健康检查\` 覆盖 `mapcore_locate.py` + `heading_local.py` 即回旧行为（检测优先 + layout 兜底）。无环境变量开关。



### 五、未做 / 真机待验

- 本轮未上真机。验收看：`circle_health.how` 正常为 `detect-ok`、**不再出现 `how=layout`**；定位丢失时长应显著缩短。

- 与 F348 一起上真机：①传送落地作废本段 + 落点重选向 + F290 空洞优先；②小地图固定圆裁剪。



## 2026-12-20 16:05 F350：脱困选门加权 + 三闸硬闸（闸②覆盖率高位按老板口径 85% → 70%）



老板原话：「2.F350-B：脱困选门加权 + 硬闸 闸②：整图覆盖率高位 —— ≥85%（高于 cov_goal），

大于85%太大了，目测70%就开始大量重复了」。

定级：🟡 中风险（改选门顺序 + 新增一条判据），不改输入放行、不改定位、不改切图判据。



### 一、病根（选门层，与 F348 的续飞层分开）

- 14:34:19 `雾叶密林·星脉节点 100% → 下一块森彩灵蝶`；14:35:31 落地仅 18s 又 `区域滞留 151s → 脱困`；

  14:40:23 `雾叶密林 100% → 幽湾白陵`；14:54:35 `沐风 100% → 森彩灵蝶`；14:59:44 `灰石遗迹 95.6% → 森彩灵蝶`；

  15:04:08 再次 `区域滞留 167s → 传送脱困`。

- 14:50 之后 `未覆盖门 0 个`，普通门候选被耗尽，候选只剩 BOSS/幻兽 → 森彩灵蝶被反复选中。

- 机制：`tp_escape()` 只传当前坐标，`teleport_by_name()` 一律「离我最近」——落点就在刚扫完那块的门边上，

  下一次脱困必然再选它，形成「扫完 → 又传回 → 再脱困」的闭环。



### 二、改动（fly_sweep.py + tp_teleport.py + 助手界面.pyw）

1. `fly_sweep.py` 常量区（`TP_ESCAPE` 后）：`ESCAPE_HOLE = True`、`ESCAPE_COV_HI = 0.70`、

   `ESCAPE_LIVE_MAX_AGE = 120.0`；注释写明 70% 是老板 2026-12-20 口径（85% 太大）。

2. `_cov_live_pct(grp, max_age)`：读界面落盘的 `marks/cov_live.json`，校验 region 一致 + ts 时效；

   缺失/过期/区域不符 → `(None, 原因)`，闸②判不成立，**绝不拿旧值或猜值**；兼容 valid 写 0~1 或 0~100。

3. `_escape_prefer(grp, near, holes, rmap, covs, dry_log)`：三闸顺序 ③空洞 → ②覆盖率 → ①门覆盖，

   任一不过返回 None（= 旧行为）；全过则用 `_tp_truth()+_tp_runxy()` 取普通门坐标，

   用 `_hole_near_xy()` 算到最近未扫大格距离，挑最小者，并**剔除当前所站门**（=离 near 最近的门）。

4. `Pilot.tp_escape()`：先算 `_pf`（异常只记日志、不影响脱困）；`FLY_ESCAPE_DRY=1` 只打日志 return False；

   正常路径 `do_teleport(..., prefer=_pf)`。

5. `tp_teleport.do_teleport(..., prefer=None)` 透传；`teleport_by_name(..., prefer=None)` 只把 prefer 门

   顶到 order 首位，其余顺序 / BOSS 兜底 / budget 不动 —— 优先门失败自动按由近到远兜底。

6. `助手界面.pyw::_cov_live_write()`：把状态栏 `fraction_detail().valid` 原子写 `fly_sweep/marks/cov_live.json`

   （节流 2s），两处 `self._cov_live` 赋值后调用。这样闸②用的数与老板眼睛看到的数**同源同值**。



### 三、验证（离线，未上真机）

- `py_compile fly_sweep.py tp_teleport.py zone_lock.py 助手界面.pyw` → rc=0。

- `_cov_live_pct` 五态：无文件 `(None,'快照读不到')`；72.5% 新鲜 → 72.5；区域不符 → None；

  0.725 写法 → 72.5；ts 落后 500s → 过期 None。

- `_escape_prefer` 真数据三态（marks 空洞 + 真值门名册）：

  - xysg 72%：三闸全过 → `风障山坞·简易节点`（离未扫空洞 369m，已剔除当前所站 `灰石遗迹·简易节点`）；

  - xysg 65%：`闸②不过 65.0% < 70% → 维持最近门`，返回 None；

  - `FLY_ESCAPE_HOLE=0`：直接返回 None。

- 无快照时 `_escape_prefer` 返回 None 且日志给出原因，脱困退回旧逻辑（安全）。



### 四、回退

`_backup_20261220_155820_F350脱困选门加权硬闸70_锁存四触发\` 覆盖

`fly_sweep.py` / `tp_teleport.py` / `助手界面.pyw` 即回旧行为；或运行时 `FLY_ESCAPE_HOLE=0`。



### 五、未做 / 真机待验

- 本轮未上真机：验收看主日志 `F350-B 三闸全过（门覆盖 12/12、整图覆盖 72.0% ≥ 70%、未扫大格 N）→ 脱困选门「X」`。

- 首轮建议 `FLY_ESCAPE_DRY=1` 跑一段，只读日志确认选门合理再放开实点。



## 2026-12-20 16:05 F351：城邦锁存解锁补四个触发点（急停 / UI 停止 / 判不出清软锁 / 落地复核重锁）



老板原话：「1.索引，fls 锁存解锁：四个触发点做了」。

定级：🟡 中风险（动锁账写入/失效时机），不动输入放行、不动定位判据。



### 一、病根

- F341 定下的失效条件只有「点世界地图按钮」；`fly_sweep.py` 急停命中后 `os._exit(3)` 跳过 finally，

  UI `stop()` 只写停止标志 + taskkill → 两处都不解锁。

- 12-20 15:05:21 急停后 `temp/zone_lock.json` = `zone=xysg src=gate rank=4 gate_name=雾叶密林·星脉节点`，

  15:22:42 `live_pos.map_name=弗利斯城邦`（人已在 fls）→ 只能等 TTL 900s 自然过期，期间下游按错图干。

- 另一个隐性漏洞：模板通道传送成功后**没有** `gate_confirm`，只落位置不写锁，下次又从零猜城邦。



### 二、改动（四个触发点 + 一个记账函数）

- D1 `fly_sweep.py` panic 分支：`release_single_instance()` 后、`os._exit(3)` 前

  `zone_lock.invalidate("panic_exit")` + `describe()`。

- D2 `助手界面.pyw::stop()`：写完停止标志后 `zone_lock.invalidate("ui_stop")`（UI 进程内执行），

  失败只打日志，不阻断停止。

- D3 `zone_lock.invalidate_soft(why)`：等级 ≥ `HARD_RANK(3)`（gate / map_name / to_zone / worldmap_probe）

  **保留**；仅清低等级弱证据；`tp_teleport._ensure_zone()` 的 unknown 分支调用 `invalidate_soft("ensure_unknown")`。

- D4 `tp_teleport._landed_zone_recheck(zone, max_age=25.0)`：落地读 `live.map_name`，判得出 →

  `zone_lock.set(..., src="map_name")`（rank=4 顶掉旧硬锁）；判不出 → `zone_lock.note()` 只记 hist 不动锁。

  名册通道与模板通道都接，模板通道同时补 `gate_confirm(zone, name, tag="template")`。

- 记账函数 `zone_lock.note(ev, why)`：只 push hist，不改 zone/src/gate。



### 三、验证（离线）

- `py_compile` 三文件 rc=0。

- 硬锁保护：真实账本（`xysg/gate/rank=4`）上 `invalidate_soft()` → **False**，`describe()` 前后一致；

- 软锁清理：`set('fls', src='sift')` → `invalidate_soft()` → True → 无锁存；测试后账本已按原文恢复；

- `note()` 返回 True，不动 zone 字段。



### 四、回退

同 F350 备份目录覆盖 `fly_sweep.py` / `tp_teleport.py` / `zone_lock.py` / `助手界面.pyw`。



### 五、未做 / 真机待验

- F10 急停后 `temp/zone_lock.json` 应显示已作废（`describe()` 打「无锁存」或 hist 带 `panic_exit`）；

- UI 停止后日志应有「已作废城邦锁存（ui_stop）」；

- 传送落地后 hist 应出现 `map_name` 或 `landed_recheck_miss`。

## F357 2026-12-21 11:40　输入权限「硬拦」降级为「警告不阻断」（回归 12-20 可用路径）＋ 蓝窗根治（实证后四层无窗化）



### 一、老板反馈与归因



- 反馈一：「昨天（12-20）退出前 UI 助手一直是可用的，现在一键扫荡不可用。」

- 反馈二：「上一轮修完弹黑窗之后变成弹蓝窗了，必须解决掉。」

- 归因（不猜）：把线上代码与 `backup\_backup_20261221_1014_F356输入权限护栏\`（`助手界面.pyw` 12-20 17:40 / `fly_sweep.py` 12-20 18:27，即老板退出前版本）逐行 diff，

  `助手界面.pyw` +173/-9、`fly_sweep.py` 82 行，**差异全部来自 F356**。即「原来能用、现在不能用」是 F356 的硬拦引入的回归，不是扫图链/输入端回归。



### 二、A 项：硬拦降级（只降拦，功能一个不删）



- `fly_sweep.py::run()`：起手 `audit_input_rights(stage="fly_sweep 起手")` 改为**只 log**，`return 4` 整条路径删除（全仓 `return 4` 命中 0 处）。

- `fly_sweep.py::audit_input_rights(hard=)`：`raise RuntimeError("输入权限不足（UIPI 静默丢弃）…")` 删除；改为 `_RIGHTS["warned"]` 去重，**一次轮次只提醒一次**，不刷屏。

- `fly_sweep.py::_send()` 前置护栏：`raise` → **warn**，发键照旧执行（否则「不抛也得抛」，等于还是不可飞）。

- `fly_sweep.py::_GATE_MARKS` 恢复 12-20 原文 `("门禁", "前台", "置前", "一条龙已停止", "占用游戏输入")`，**移除 `"输入权限"`** —— 否则新的警告会被 `is_gate_abort()` 认成「一条龙已停止」直接中止。

- `助手界面.pyw::start()`：`not ok` 时**不再 `return`**，只写界面日志 + 状态栏提示，然后照常 `_launch_next()`。

- `助手界面.pyw::_boot_rights_check()`：状态栏文案改为「权限自检未通过：可按普通权限开扫，卡住再点「以管理员重启」」。

- **保留**：`input_rights.py` 全部只读自检（`audit/describe/relaunch_elevated`）、按钮栏「以管理员重启」、开界面 1.5s 自检、`界面日志_*.txt` 的 `输入权限自检：` 行、`_done()` 对返回码 4 的旧文案兼容。



### 三、B 项：蓝窗根治（先实证，再动手）



实证（不靠猜）：



- 抓窗探针（`EnumWindows` 轮询新建可见窗口，记类名/标题/进程/PID/完整命令行/父链）55 秒采样 → `temp\win_watch_20261221_113605.jsonl` 共 12 条记录：

  本项目启动链**零**新建可见控制台；唯一新窗口是 `powershell.exe … ollama_vram_guard.ps1`，父链 `svchost.exe ← services.exe ← wininit.exe`，与本项目无关。

- VBS A/B 对照：`WScript.Shell.Run cmd, 1, False` 必出 `ConsoleWindowClass / cmd.exe / 993x519` 可见窗；`Run cmd, 0, False`（SW_HIDE）**零可见窗**。



根因：



1. 本机 `HKCU\Console\%%Startup` 的 `DelegationConsole` / `DelegationTerminal` 都是 `{B23D10C0-E52E-411E-9D5B-C09FDF709C7D}`（Windows Terminal）。控制台移交后外观就是**蓝窗**（`CASCADIA_HOSTING_WINDOW_CLASS`），

   而且 `ShowWindow(SW_HIDE)` 对终端窗口本体无效 —— 这就是「黑窗修完变蓝窗」。

2. `打开助手界面.bat → powershell -File 启动界面.ps1`：bat 由 cmd 承载、ps1 里 `& $exe -c …` 的能力探测也是控制台子进程。

3. `助手界面.pyw::_run_py()` 旧实现 `start "" cmd /k python xxx.py`：不只新建控制台，`/k` 还**常驻不关**，是「蓝窗赖着不走」的直接来源。



改法（四层全断，不依赖改注册表）：



- 新建 `打开助手界面.vbs`（UTF-16LE）：`WScript.Shell.Run` 以窗口状态 **0**（SW_HIDE）拉起 `powershell -WindowStyle Hidden -File 启动界面.ps1`。

- `打开助手界面.bat`：只做 `chcp 936` + `start "" wscript.exe "打开助手界面.vbs"` 后 `exit /b`，自身存活 < 1s。

- `启动界面.ps1`：新增 `Invoke-PyProbe`（`ProcessStartInfo` + `UseShellExecute=$false` + `CreateNoWindow=$true` + stdout/stderr 重定向 + 20s 超时 Kill），两处 `& $exe -c …` 探测改走它；末尾 `Start-Process` 补 `-WindowStyle Hidden`。

- `助手界面.pyw::_run_py()`：改 `subprocess.Popen([py, path], cwd=FLY_DIR, stdout=fo, stderr=STDOUT, creationflags=0x08000000)`，输出落 `output\dev_<脚本>_<时间>.log`，**零窗口、不常驻**。



加固与审计：



- `gap_sweep.py::console_guard()`：保留「无控制台则 `AllocConsole` + `ShowWindow(0)`」，新增 `_win_class()` 只读取类名；命中 `PseudoConsole` 就打 warn 说明「本进程控制台由 Windows Terminal 代理，SW_HIDE 无效，须靠子进程 `CREATE_NO_WINDOW`」。

- 全仓静态审计：`Popen/run/call/check_output/check_call` 共 **417** 处；排除 `backup/_backup_*/_bak_*/_archive_*/temp/lab` 后活链 **34** 处；缺 `CREATE_NO_WINDOW` 的 5 处 = `助手界面.pyw` 2 处 `explorer /select,`（老板主动「在文件夹中显示」，**必须可见**）+ `feat_audit.py` L18/L41 文档字符串示例（非真实调用）+ `fly_sweep\_bak_20261205_coordfix\mapsafe.py`（历史备份）。

  `tp_teleport.py / block_done.py / reg_sift.py / locate_source.py` 全文件**无任何 subprocess 调用**。→ 活链 **0** 处缺标志。



### 四、验证（离线）



- `py_compile`：`助手界面.pyw` / `fly_sweep\fly_sweep.py` / `fly_sweep\gap_sweep.py`，APbetterMap venv py311 + ALAS toolkit py376 **rc=0**。

- `启动界面.ps1`：PowerShell Parser `PARSE OK`；关键点 `Invoke-PyProbe` / `CreateNoWindow` / `Start-Process -WindowStyle Hidden` 均在位。

- 抓窗实证：经 `打开助手界面.vbs` 与 `打开助手界面.bat` 各启动一次，55s 内本项目链**零**新建可见控制台/终端窗口。

- `check_funcs.py`：**OK 297 / MISS 0**。

- `selfcheck.py`（全量）：见 `output\自检报告_20261221_*.md`。

- `feat_audit.py --miss`：未登记 113 项**全为孤立探针**（「被活脚本引用 0」），本轮无新增漏记。



### 五、回退



- 回 F357 前：`backup\_backup_20261221_1130_F357蓝窗根治\` 覆盖 `助手界面.pyw` / `启动界面.ps1` / `打开助手界面.bat` / `gap_sweep.py`。

- 回 F356 前（即 12-20 可用版）：`backup\_backup_20261221_1014_F356输入权限护栏\` 覆盖 `助手界面.pyw` + `fly_sweep.py`。

- `打开助手界面.vbs` 为新增文件，删掉后 bat 会失效，回退时须一并按备份还原 bat。



### 六、未做 / 真机待验



- **未做真机开扫**（本轮硬约束禁抢键鼠）：验收判据 = 普通双击（vbs 或 bat）后界面正常起来、**不弹蓝窗**；点「开始」不被拦、扫荡正常推进；若全程 0.0 m/s 再点「以管理员重启」。

- **未改** `HKCU\Console\%%Startup`（老板要求不依赖改注册表，且实证已证明不需要）。

- `explorer /select,` 两处**故意保留可见**，属老板主动开文件夹的 UI 行为。



### 2026-12-21 17:32 F363 影响面实机复核（仅验证，未改代码）

- 走 `Pilot.advance()` 真飞 2 段 ×80m（合计 186.7m），两段均到位；`dark_escape_guard` 0 次调用、0 次动作，无抬升、无传送。

- 记录判据敏感性：俯视/贴树冠时 `in_cave` 第二条会真命中（dark45 37.5% / sky_top 2%），平视即恢复（vmean 156 / sky_top 22.9%）。

- 结论：F363 在正常巡航下静默，不影响其他区域；防误触实际由「22s 窗口 + 净位移 30m」兜底。

- 脚本 `temp\t_f363_flytest.py`，结果 `temp\t_f363_flytest_20261221_173318.json`。



### 2026-12-21 21:10 PUB-02 公开包小地图修复 + 改名为「蓝源扫图助手」

- **根因**：上一轮干净包按「非白名单后缀 + json」粗筛，把根目录 `界面配置.json`（`CFG`，`_load_cfg` 的唯一来源）与 `fly_sweep` 顶层 8 个 json 全部剔除。`_load_cfg` 异常 → `self._mapf_on` 停在构造函数初始值 `False` → `_mapf_restore()` 走 `_mapf_hide()` → 地图浮层不显示；同时 `panel_data.json` 缺失使「模组开关」页读不到 switches 清单。

- **第二缺口**：13 个运行期可选模块被当死代码删除（均在 `try/except ImportError` 里降级导入，静态闭包未识别）：`collide_learn / bound_policy / wguard / minimap_bound / map_bound / egg_hunt / sweep_log / win_guard / s_run / temp_clean / boss_guard / boss_escape / nofly_zone`；另有二级依赖 `heading_local`。缺失表现为启动 warn 一串「不可用」，禁飞区绕飞、BOSS 脱战、输入门禁、碰撞学习全部降级。

- **补齐**：公开版 `fly_sweep` 顶层 py 19 → **33**；配置 `界面配置.json`（新生成，`mapf_on=true`、位置 `-1/-1` 交给程序自动算右下角，不写死老板机器坐标）、`panel_data / panel_config / tp_points / danger_grid / boundary_calib / bound_policy_rules` 全部补回；`boundary_hits.json`、`collide_hits.json` 只给**空模板**（不带老板 400 条红线命中与 15 条碰撞学习积累）。

- **改名**：`蓝色星原助手` → `蓝源扫图助手`，共 8 处：`助手界面.pyw` 注释/`root.title()`/顶栏 Label/`FindWindowW` **2 处**（单实例互斥判据，必须同步，已核 4682/4728 两处一致）/"…窗口"注释；`README.md` 标题；`启动.bat` echo。发布目录与 zip 同步改名。

- **验证**：`py_compile` 34 个 py/pyw **fail=0**；隐藏窗口构建 `BUILD_OK tabs=['运行',' 运行数据',' 模组开关']`；`_map_ensure()` 返回 MapSource，`map_canvas` items **0→1**，`map_win.winfo_ismapped()` **0→1**，状态栏输出完整区域/传送点/状态日文本；启动 warn 归零。

- **产物**：`_publish\蓝源扫图助手_公开版_20261221\`（2408 文件 / 338.0MB）、`_publish\蓝源扫图助手_公开版_20261221.zip`（244.3MB）。改名前 UI/README/启动脚本备份在 `_publish\_backup_20261221_改名前\`。

- **未动**：主项目 `助手界面.pyw`、`fly_sweep.py` 及 `_publish` 之外的任何文件。


### 2026-12-22 07:55 F369 双击即高权限（方案A）落地：入口改走「最高权限」计划任务

**老板选案**：「1.索引，A｜双击即高权限」。

**根因**：双击 `助手界面.pyw` → 商店版 `pythonw3.11.exe`（Medium）；游戏 `AzurPromilia.exe` 是 High，UIPI 静默丢键 → 0.0 m/s，伪装成「定位坏了」。「以管理员重启」走 `sys.executable + ShellExecuteW(runas)`，在 AppExecutionAlias 上不可靠。

**改动**：
- 新增计划任务 `蓝源扫图助手_默认启动`（`wscript.exe "启动界面_任务内.vbs"`，Highest / Interactive / 无时限 / Parallel）。
- 新增 `启动界面_任务内.vbs`（任务 ACTION，无窗调 `启动界面.ps1`）。
- `fly_sweep\input_rights.py`：+`TASK_NAME`、+`run_elevated_task()`、+`task_exists()`（`if __name__` 前的 _selftest 区）。
- `打开助手界面.vbs`：双击先 `/Run` 任务，`rc<>0` 回退原直启（UTF-16LE 原编码写回，未改编码）。
- `助手界面.pyw`：入口新增 `_f369_self_route()`（Medium 双击 .pyw → 延迟 2s 转交任务 + 自行退出，失败回退直启 ps1）；`restart_as_admin()` 优先走计划任务通道，缺失才回退 `runas`。

**实测**：`verify_f369.py` 三次双击取证 —— High/High、单实例不双开、任务返回 0。

**未动**：F10、定位、抓帧、单实例策略、UAC 策略。
### 2026-12-22 12:00 F372 F290 空洞跳段加 600m 距离上限（"往北飘"根治）

**老板拍板**：「F290 不再对 600m 外的空洞改航向，壬阳关会老实拉网，把"往北飘"消除掉。这个逻辑可以，修了。」

**病根**：F290-A 的判据只到「段中/段末距最近空洞都 > 420m」，而 `_hole_near_xy()` 取**全图**最近空洞、**无上限**。壬阳关本地已扫完，最近**保留**空洞在 1076.0m（`(1920,4992)`，阿玛尔蒂亚方向），于是每段都被硬掰向北、8 次跳段配额被白耗。跨区本该交给 F261 分区传送。

**改法**：
- `fly_sweep.py` 新增常量 `MM_HOLE_MAX_M = 600.0`（米，F290-A 常量区，含回退说明注释）。
- `mm_scan_run()`：过 420m 门槛后，`_d_near = min(_d_mid, _d_end)`、`_lim_far = MM_HOLE_MAX_M / _m_per_px()`；`_d_near > _lim_far` → 不掰航向 / 不合 `_base_axis` / 不改 `lane` / 不耗 `_f290_jump`，15s 节流日志；否则走原 F290-A 分支（日志补近者距离与上限）。
- `_parse()`：补齐缺失的 `global MM_HOLE_ON, MM_HOLE_AHEAD_M`（此前 `--no-mm-hole` / `--mm-hole-ahead` 只改局部变量、**不生效**），并新增 `--mm-hole-max`。

**实测（只读复算，未连真机）**：fls 有效空洞 44 格 + 26 个传送节点全表 —— 仅 **壬阳关 1076.0m**、**终战之痕 751.0m** 两处被新上限拦下；其余 24 处（≤600m）F290 行为不变；执言者祭坛 151.2m 本就不进 F290 判据。

**自检**：`check_f372.py` PASS 44 / FAIL 0；`py_compile` OK；`check_funcs.py` / `selfcheck.py` / `feat_audit.py` / `check_f290.py` 全 exit=0。

**未动**：420 阈值、8 次跳段配额、红线 `MAP_WARN_M=110` / `MAP_HARD_M=45`、F261 分区传送、F10 急停、抓帧、单实例、内置定位。

**回退**：`MM_HOLE_MAX_M` 调大或 `--mm-hole-max 99999`；备份 `_backup_20261222_F372_F290上限\fly_sweep.py`。

### 2026-12-23 15:35 F385 小地图闪光判据统一（不再按目标分类）+ 通用距离数字 OCR 模块与真机字形模板

**老板拍板两件事**：「60m 内能在 UI 小地图上显示的，就是实的，复刻就行，无需计算」；「小地图上就是同一个图标的缩小版，会发金色闪光，你以前采集过、认定过 —— 不要去给闪光/奇波/蛋/宝箱分别建判据」，并要求距离数字 OCR 用本机真机截图现采 1~9 模板。

**改法**：
- `fly_sweep.py::_mm_flash()` 收敛成**单一判据**：紫色主体 + 金色光晕（`MM_SPARKLE_HSV_LO=(114,35,180)`、`MM_SPARKLE_HSV_HI=(160,255,255)`），不再按目标类型分叉；同标记裂块按小地图 ROI 质心 `<8px` 合并，只留最大块（F385 实测 f6 同标记裂成 2~3 块会重复读数/重复登记）。
- 米刻度用 16 点同帧配对重标定：`MM_SPARKLE_M_PER_PX` 0.692 → **0.698 m/px**（单点散布 0.672~0.720，最大偏差约 3 个百分点），`R=77px × 0.698 = 53.7m`，与「60m 内」口径自洽；旧 `1.16` 会把 23m 读成 38.5m。
- 新增 `fly_sweep/digit_ocr.py`（通用距离数字 OCR，不绑图标，闪光/蛋/宝箱同字体共用）：`read_number()`、`read_distance(icon_box)`、`read_distance_vote()`；模板落 `assets/digit_tpl/0-9`，来自真机采集的 16 帧带真值样本（`0:2 1:9 2:7 3:3 4:2 5:3 6:1 7:1 8:1 9:3`）。

**实测**：
- 小地图判据 `marks\probe_raw_seq` 12 帧 **12/12** 命中，每帧恒 1 个目标且 `gold=1`，命中点随玩家移动。
- `read_distance` 真机带真值 16 帧联合验证（图标框 → 下方数字）**16/16**，置信 0.973~0.990。
- 新采泛化帧（10 帧、距离 38→26m）：单帧命中 4/10，并出现「丢一位仍合法」误读（`35`→`3`）→ 已加 `edge_guard` 左右连续性闸门 + `read_distance_vote()` 多帧众数 + 小地图距离先验闸门（`tol_ratio=0.30`、`tol_m=6`），实测该误读被闸门拦下（偏差 32.0m 判 gate）。

**未动**：F10 急停、内置定位、抓帧、单实例、`MM_FLASH_AUTO` 开关语义、红线判据。

**回退**：`MM_SPARKLE_M_PER_PX` 调回 0.692；`digit_ocr.py` 为新增文件，删掉即回退；四账备份 `backup\_backup_20261223_1535_F385\md\`。

### 2026-12-23 17:20 F387 小地图距离口径落地（1~65m 可信走实标 / >65m 保持虚标）+ 距离 OCR 双掩码取远

老板口径：「在 1~65m 内，小地图位置可信」；>60m 后小地图闪光图标会卡在边角，拉远到 100/120m 也是同一个边角，位置会歪，所以 >65m 就让它保持虚标；65m 不要求 OCR 读准，只要判得出超没超。

**改动**
- `digit_ocr.py` 新增 `read_distance_far(frame, icon_box, ...)`：严 `(183,88)` / 松 `(160,110)` 双掩码各读一次，取**较远者**；返回 `{ok, m, s, conf, both, mode}`。
- `digit_ocr.py` `_white_mask()` / `read_number()` / `read_distance()` 增加 `vth/sth` 可选参数（默认＝严掩码，旧调用方零变化）。
- `fly_sweep.py` `_mm_flash_merge()` 门禁②改调 `read_distance_far()`；>65m 语义由「否决」改为「不落实标、保持虚标」；日志带双掩码两通道读数。
- `fly_sweep.py` `MM_FLASH_MAX_M` 处补 F387 口径注释（1~65m 可信 / >65m 保持虚标）。

**实测**
- `temp\f386_move` 21 帧真值（15~81m）：取远 20/21 帧 ±3m 内（严 9/21、松 17/21）；>65m 的 4 帧全部判不落实标；≤65m 的 17 帧全部通过；**门禁方向错 0 帧**（F386 单严掩码时 81m 被读成 51m 会误放行歪标）。
- `marks\probe_raw_seq` 12 帧：读数仍稀疏（19m/17m 两帧），未引入新假读数。

**未动**：`_mm_flash()` 判据、米刻度 0.698、合并半径、门禁①、F382 虚标口径、F385 模板（32 个，不扩）、F10 急停、抓帧 1600×900、单实例、红线判据。

**回退**：`FLY_MM_FLASH_OCR=0` 关门禁②；`read_distance_far` → `read_distance` 回 F386 单掩码；备份 `_backup\_backup_20261223_1712_F387_mm65\`。

### 2026-12-23 16:40 F386 小地图闪光双门禁（大地图同帧有闪光 UI + 距离≤65m），距离数字 OCR 正式接入判定

**老板拍板**：「为了避免小地图的闪光UI误报，必须同时满足大地图也有闪光UI、数值不得大于65两个限制，如果数值确认困难，就算了。」

**改法**（`fly_sweep.py::_mm_flash_merge` 登记前两道门禁）：
- 门禁①：同帧 `sparkle_watch.detect(img)`（大地图 3D 视口）必须命中；未命中直接返回，日志「🔵 小地图闪光被否（F386 门禁①）：同帧大地图未见闪光 UI」。
- 门禁②：距离 ≤ `MM_FLASH_MAX_M=65.0`。a) 小地图换算米数先过硬上界（换算上限 53.7m，天然满足）；b) 大地图图标框下方数字走 `digit_ocr.read_distance()`，读到且 >65m 一律否决；读不到（数值确认困难）不否决，只靠门禁①兜底。
- 新开关：`FLY_MM_FLASH_3D`（默认 1）、`FLY_MM_FLASH_OCR`（默认 1），关掉即回 F385 行为。

**实测（`marks\probe_raw_seq` 12 帧 1600x900 真机整帧）**：
- 门禁①：3D 同帧命中 **10/12**（`raw00`、`raw02` 未命中 → 这 2 帧的小地图标记会被否掉，属「漏」不属「假点」）。
- 门禁② OCR：**2/10** 可读出（19m conf 0.82 / 17m conf 0.72），其余 8 帧 `no_valid_chain` → 证实「数值确认困难」，按老板口径做成软闸，不否决。

**代价**：小地图复刻登记从 F385 的 12/12 命中降到约 10/12（用保守换纯度，符合「最多找漏，不许白跑」口径）。

**未动**：`_mm_flash()` 判据与裂块合并、`MM_SPARKLE_M_PER_PX=0.698`、`MM_FLASH_MERGE_M=100.0`、F382 无距离不推坐标口径、F10 急停、抓帧、单实例、红线判据。

**回退**：`FLY_MM_FLASH_3D=0` + `FLY_MM_FLASH_OCR=0`；备份 `backup\_backup_20261223_1627_F386\`。

### 2026-12-23 19:31 F389 定时扫图（到点自动开游戏 → 扫图 → 关游戏）+ 进游戏两级点击修好

**老板纠正**：「看到你打开2次游戏了，都正常进入，游戏进入开始页面，需要点击才能进入」。这两次能进，是因为启动器「启动游戏」已由 CDP 点通；但**游戏停在登录/开始页面，必须再点「开始旅程」**才算真进游戏。

**查出来的真问题**（不是"点不动"，是"点不到阈值却当成进去了"）：
- 旧模板 `templates\btn_start_journey.png` 来自 AzurAssistant，1920x1080 口径 128x32；当前版本登录页按钮背景是**透明叠在场景动画上**，多尺度匹配最高只有 **0.749~0.756**，够不到 `MATCH_THR=0.80`。
- 于是 `click_start_journey()` 一直 MISSS，走到「画面非黑 + 连续 3 次未见按钮 = 判定已在游戏内」分支 → **带着登录页放行给扫图主链**。

**改法**（`fly_sweep/auto_sweep.py`）：
- 新增本机实拍模板 `templates\btn_start_journey_local.png`（从 1600x900 真实登录页裁 100x26），跨帧稳定 **0.84**；新增 `_match_multi()` 多模板多尺度取最高，`_match_start()` 改为旧模板 + 本机模板一起比。
- 新增比例位置窗口 `START_POS_X=(0.40,0.60)` / `START_POS_Y=(0.74,0.88)` 与 `_in_win()`：分数与位置同时成立才点。位置依据：实测按钮中心 (800,737)，与 AzurAssistant `assets\start-journey\recognition.json` 的 `StartClick(960,885)`（参考 1920x1080）按比例换算是同一点，属定值 UI。
- 新增左下角年龄分级图标模板 `templates\age_rating.png` 与 `_match_age()`（实测稳定 **0.882**），作用是把「仍在登录页」变成硬旁证：**它还在就绝不放行**，`unknown` 计数清零继续等（日志写明「仍在登录页…继续等不放行」）。
- 点击前二次匹配也带位置窗口校验；模板缺失提示改为两张任缺其一才报错。

**真机实测（本轮，登录页现场）**：
- 前置：`_match_start=0.8363 @ (800,737)`、`_match_age=0.8820 @ (80,809)`，两个窗口判定均 True。
- 执行 `click_start_journey(tries=1, wait=90)`：第 1 次点击客户区 (800,737) → 屏幕 (803,783)，得分 **0.872**；8s 后 `start=0.606 / age=0.464`（按钮与年龄图标双双消失），3 次确认 `ok=True`「按已在游戏内处理」，画面为进游戏加载中。

**未动**：CDP 点「启动游戏」链路（`click_launcher_start`）、关游戏（WM_CLOSE 优先 / 强杀兜底）、0~24 小时时间解析、UI 定时面板、F388 飞高常量、F10 急停、抓帧与单实例。

**回退**：删 `templates\btn_start_journey_local.png` 与 `age_rating.png` 即退回单模板；代码备份 `fly_sweep\_backup_20261223_1935_F389_startclick\`（含 auto_sweep.py、四账、助手界面.pyw、s_run.py、fly_sweep.py、旧模板 .bak）。

### 2026-12-23 19:35 F389 补记：助手界面 `_auto_mod()` 热重载（改 auto_sweep.py 不用重启助手）

**为什么补**：`_auto_mod()` 原来是纯 `import auto_sweep`，长活的 UI 进程会一直用 `sys.modules` 里的旧模块 —— 本轮修好的「开始旅程」点击判据，到点触发时仍会跑老代码，等于白改。

**改法**（`助手界面.pyw::_auto_mod`）：比对 `auto_sweep.__file__` 的 mtime，变了才 `importlib.reload()`，20s 轮询里大部分时间不产生开销；reload 异常写 `fly_sweep\temp\auto_ui_err.log`（不弹窗打断）。

**备份/回退**：`fly_sweep\_backup_20261223_1945_F389_reload\`（助手界面.pyw + auto_sweep.py）。自检 PASS 5 / WARN 2 / FAIL 0。

### 2026-12-23 20:0x F390 「定时一键扫荡」搬进运行页：开始下面的大按钮 + 大号时间输入框

**为什么改**：老板口径「我看到一件扫荡在模组开关里，这不好，放在运行里，在开始下面，弄个醒目的大按钮，输入框，定时一件扫荡」。F389 把定时的启用复选框塞在模组开关页最上面，平时根本看不见，还和"开关"语义混在一起——定时不是模组开关，是运行入口。

**改法**（`助手界面.pyw`）：
- `_build_auto_box(parent)` 改名为 `_build_auto_box_run(parent)` 并整体重排：`LabelFrame` 标题「定时一键扫荡（到点自动开游戏 → 一键扫荡 → 扫完关游戏）」，第一行「触发时间」+ `Consolas 20 bold` 大号输入框（回车 / 失焦即校验存盘），第二行醒目大按钮 `tk.Button`（微软雅黑 14 bold、height=2、width=26、白字）+「立即试运行」+ 状态标签，第三行三个原复选框（扫完关游戏 / 顺手关启动器 / 首次上线点「开始旅程」）。
- 新增 `_auto_paint()`：未启用 = 蓝底 `#1f6feb`「启用定时一键扫荡」；已启用 = 红底 `#e8453c`「定时已启用 · 点此取消」。状态本身就是颜色，不用去读小字。
- 新增 `_auto_toggle()`：大按钮点一下 = 取反 `on` 并走 `_auto_save()` 写 `fly_sweep\temp\auto_sweep.json`，UI 与盘上配置永不分叉。
- 新增 `_auto_time_commit()`：时间框 `<Return>` / `<FocusOut>` 触发，`parse_hhmm` 不认的写法只在状态栏提示、不写盘，合法则归一成 `HH:MM` 再存。
- `_auto_state()` 每轮刷新后回调 `_auto_paint()`，20s 定时轮询/定时触发/收队时按钮颜色跟着变；未启用文案由「勾上『启用定时扫图』并保存」改成「点上面的大按钮启用」。
- `_build_tab_switch()` 里删除 `_build_auto_box(inner)` 及其异常兜底块，只留一行注释说明去向（同一份配置不允许两个操控入口）。

**同时按老板要求临时调阈值**：`界面配置.json` `cov_goal` 76 → **83**（老板 2026-12-23「把预设的覆盖率调高，83%，再测试一遍，测试完成调回来」）。上一轮 19:47 定时链路实测：启动器→CDP 点「启动游戏」→点「开始旅程」全通，游戏已进，但覆盖率 82% ≥ 预设 76%，主链按口径收队关游戏，没跑到 fls 的最后一步。**测试完成后必须改回 76**（本轮已改回，见后续 F390 补记）。

**备份/回退**：`fly_sweep\backup\_backup_20261223_F390_auto_ui_run\`（助手界面.pyw.bak + 界面配置.json.bak）。回退 = 拷回两个 .bak。

## F391 扫完关游戏不再卡「确认退出」弹框（2026-12-23 老板）

老板原话：「关闭游戏的问题，好像无法关闭，自动关闭游戏会弹出框框，需要手动点击确定才能关闭。」

- 病根不是关不掉，是**等太久**：游戏收到 `WM_CLOSE` 会先弹自己的「确认退出」框、进程不退，旧 `close_game` 要等满 `wait=6s` 才兜底强杀 —— 这 6 秒就是老板看到的一直挂着的框；启动器（Electron）走 `p.terminate()` 同样只关渲染进程，也会留确认框。
- `auto_sweep.py` 新增 `POLITE_CLOSE_WAIT = 3.0`，`_polite_close()` 默认等待 6.0 → 3.0，轮询间隔 0.5 → 0.3。
- 新增 `_taskkill_tree(exe)`：`taskkill /F /T /IM <exe>` 强杀整棵进程树，Unity / Electron 的确认框不会留下进程。
- 新增 `_kill_pid_tree(pid)`：`taskkill /F /T /PID <pid>`，按 PID 精确强杀进程树。
- 重写 `close_game()`：WM_CLOSE 短等 3s → 仍在跑就记日志「WM_CLOSE 后 3s 仍未退出（多半是「确认退出」框挂着）→ 改强杀进程树」并 `_taskkill_tree(GAME_EXE)`，失败再 psutil `kill()`；启动器按 exe 路径含 azurpromilia 精确定位后用 `_kill_pid_tree`，不会误杀别家 `launcher.exe`，仍按老板口径「关不掉不算失败」；最后统一轮询 `game_running()` 校验并分情况写日志。
- 全程**不点任何按钮、不抢键鼠、不盲点**；代价是可能丢掉游戏最后一次自动存档，但扫荡已完成、进程必须关。

## F392 高度带整体下压：修「全程高空降不下来」（2026-12-23 老板）

老板原话：「你检查下刚才的飞行记录，我监视到全程高空飞行，降不下来，你之前修的反而更糟糕了。」

- **先取证**：20:06~20:17 fls 段 93 个日志里天空占比样本 26 个，中位 **53%**、均值 50.9%，≥88% 只占 **27%** 时间，≥95% 为 0；对照 12-22（中位 77）与 12-23 白天（中位 76）——**不是 F388 之后变糟，是高度带本身定得太高**。旧带 0.45~0.80 把「半个屏幕是天空」当成高度正好，系统压根不发压降，肉眼就是全程贴天飞；F388 的天花板硬闸只在 ≥88% 救场，覆盖不到中高空。
- `s_run.py`：`ALT_BAND_HI 0.80 → 0.60`、`ALT_BAND_LO 0.45 → 0.30`、`INBAND_UP_MAX 0.68 → 0.50`（贴住新 HI 留 0.10 余量）、`INBAND_DOWN_MIN 0.50 → 0.36`（必须 > LO，留 0.06 防抖）、`BEAT_HIGH_DESCEND 0.62 → 0.55`（>0.55 即算高空，压降无视「无进展冻结」）。
- `fly_sweep.py`：`A_CEIL_SKY 0.88 → 0.72`（硬闸提前介入）、`A_CEIL_STOP 0.78 → 0.60`（与 ALT_BAND_HI 同一条线）、`S_SKY_FORCE 0.88 → 0.70`（天空≥70% 压降直接给满 `S_DEBT_HOLD_MAX=1.20`）、`ALT_DEBT_MAX 2.0 → 4.0`（F388-C 砍太狠，抬过 2s 就记不住账，压降配额跟着变小）。
- **安全垫一条没动**：地形 ≥ `GND_HIGH(0.72)` 无条件抬、`gnd_ok` 闸、`A_CEIL_GND_STOP` 贴地让位、传送/进场保护期、禁飞区豁免、`A_CEIL_LOCK` BOSS 圈禁抬保护窗全部保留。
- **待真机复测**：若出现贴地卡地形/撞崖，把 `ALT_BAND_LO` 与 `INBAND_DOWN_MIN` 各提 0.04 即可。

## F393 「定时一键扫荡」排版收窄（2026-12-23 老板）

老板原话：「定时一件扫荡的排版不好看，红色的按钮太大了，按钮和上面的开始差不多大就行了，定时一件扫荡，时间设置在后面。」

- `助手界面.pyw::_build_auto_box_run()`：F390 的「时间独占一行 + 大按钮」压成一行 —— 按钮 → 触发时间 → 立即试运行 → 状态标签。
- 按钮由 `微软雅黑 14 bold / height=2 / width=26 / bd=2` 改 `微软雅黑 10 / width=12 / height=1 / bd=1`，与上方 ttk「开始」的 `width=12` 同宽；文案未启用「定时一键扫荡」、已启用「定时已启用·取消」（`_auto_paint()` 同步改）。
- 时间输入框从独立行挪到按钮右边，`Consolas 20 bold / width=6` → `Consolas 12 bold / width=5`；原「0~24 小时写法」长提示删掉，改到复选框行右侧一句「时间写 4:30 / 04:30 / 0430，回车即存」。
- 标题「定时一键扫荡（到点自动开游戏 → 一键扫荡 → 扫完关游戏）」缩为「→ 扫荡 → 扫完关游戏」，padding `(10,8)` → `(10,6)`；底部说明改成关游戏新口径「WM_CLOSE 3 秒没退就强杀进程树，不会卡在游戏的确认框上」。
- `_auto_toggle` / `_auto_time_commit` / `_auto_save` / `_auto_state`、`auto_sweep.py` 全链路、20s 轮询、0~24 小时解析、F10 急停全未动。

**同时按上轮承诺改回阈值**：`界面配置.json` `cov_goal` **83 → 76**（F390 里老板说的「测试完成调回来」）。

## F394 定时进游戏后「3D 世界就绪前点一下画面」（2026-12-23 老板）

老板原话：「进入游戏时，每天凌晨 4 点后，会有个月卡画面，也需要点击任意画面才能正常进入 3D 界面。」「没用月卡界面的截图素材，能做吗，就点一下。」「我看你要很麻烦的加上各种功能，但实际上不需要，开始游戏界面点击后是不是进入加载界面？在正确识别 3D 世界界面之前，鼠标任意点击画面就行。」

- 新增 `auto_sweep.py::_mm_ring()`：小地图圆环径向梯度投票（口径同 `fly_sweep.py::MM_CX/MM_CY/MM_R`，客户区缩放自动换算，1600x900 之外也能用）。
- 新增 `auto_sweep.py::_world_ready()`：非加载黑屏（均值 ≥ `LOAD_DARK_MEAN=12`）+ 圆环命中 ≥ `MM_RING_HIT=0.85` + 环带对比 ≥ `MM_RING_CONS=15` = 已站在 3D 世界；返回里带实测指标，便于日志取证。
- 新增 `auto_sweep.py::click_any_until_world()`：未识别 3D 前点画面中心 —— 黑屏只等不点、窗口不在前台绝不点（不抢键鼠）、每次点击间隔 ≥ `ANYCLICK_GAP=5s`、最多 `ANYCLICK_TRIES=15` 次 / `WORLD_WAIT=180s`；超限不放行主链。
- `prepare_game()`：「开始旅程」点完后接 `click_any_until_world()`；原 `time.sleep(4.0)` 改为 `2.0`（等待就绪交给循环自己做）。
- 配置新增 `click_any`（默认 `True`）；UI 复选框「3D 前点画面（跳月卡/公告）」；「时间写 4:30 / 04:30 / 0430，回车即存」提示从复选框行挪到底部说明行。
- **不做**：月卡模板匹配、OCR、按"应该有几张弹层"硬编码点击次数。
- 点击位置独立成 `auto_sweep.py::ANYCLICK_POS = (0.50, 0.50)`（客户区相对坐标，取画面中心）：万一哪天发现点到月卡页的按钮上（例如弹出购买确认），只改这一行，不动逻辑。
- UI 复选框从 r3 行拆到**独立一行 `r3b`**：`r3` 三个复选框已占约 752px、最小窗口（1120）右栏只有约 704px，再加一个会被裁；拆行后实测 `r3` 约 540px、`r3b` 约 476px，1120 与 1416 两种窗口宽度都放得下。
- 参考索引（老板要求先看外部同类脚本）：`J:\GAL\AzurAssistant` **确有月卡判定** —— 在 `assets\start-journey\rewards.json` 用 `monthly-label.png` / `monthly-prompt.png` 两个模板（1920 基准，Search=(795,920,330,70) 与 (795,975,330,65)，阈值 0.85）识别登录奖励卡片区的月卡标签，命中后程序行为是「已识别月卡展示，等待奖励自动发放」（只等不点），失败态是「未确认月卡奖励到账」。其"大世界"判定不靠小地图，而是 `assets\daily\world-ocr.json` 里同帧 OCR 限定区域的 Esc(20,60,65,48)、Enter(25,1015,85,45)、Tab(119,1025,52,34) 三处键位提示共同确认。**结论：不照搬** —— 键位提示是 PC 端界面元素，本机挂的是安卓端画面，没有 Esc/Enter/Tab 文字，键位 OCR 不可移植；月卡模板也违背 F394 不做素材的既定口径，故仍用小地图圆环 + 任意点一下。

自检：`py_compile` 两文件 OK；判据正样本 95.8%/21.8 → True，三类负样本全 False；行为自测 A（已在 3D 零点击）/ B（月卡 1 层点 1 次）/ B'（叠 2 层点 2 次）/ C（窗口不在前台不点）/ D（加载黑屏不点）/ E（一直点不进 3D 达上限即失败）全部符合预期，点击坐标均为客户区中心 (640,360)@1280x720。

## 2026-12-24 18:58 F421：距离数字 OCR 按「今日正确闪光 UI 真值」重训口径（74%→96.3%，假点误读 0）

老板口径：「既然数字OCR有问题，就拿今天正确的闪光UI下的数字去训练更新OCR，你记得别把错误的放进去，导致训练又失败」。

### 训练/回归口径（先立规矩，再改代码）
- 真值只认**今日真闪光 UI 下、经放大图逐条目视核准**的数字：`tag=judge` 57 条中 54 条有数字（低值 11m、20m，高值 173m），3 条图标无距离字（s02/s03/s26）记 None 不计分。
- 负样本用 `tag=reject*`，但**先剔除 9 条已认定错标的真点**（`MISLABEL_T`），错标样本不许当负例也不许当正例——这正是「别把错误的放进去」的落地。
- 新增常驻回归台 `lab/ocr_regress.py`：一条命令同时出「正样本正确/漏读/读错」与「净假点误读数」，判定标准 `读错=0 且 假点误读=0 且 漏读<=2`，不达标退出码 1。

### 改了什么（只动 `digit_ocr.py`）
1. `_digitish(s)` 数字字号先验：3≤w<14 且 w/h≤1.10 —— 图标描边 15×10 宽块不再被当数字顶掉整链（s34 123m 因此读通）。
2. `edge_guard` 的 left_cont/right_cont 加**同行约束**（与数字行 y 中心差 ≤3px）—— 原实现被 ROI 上方图标描边误触，把 s25/s50/s52/s56 等 2 位距离串整串判成「被截断」而弃掉。
3. `MIN_CONF` 0.70 → 0.65：真点正确链实测单字下限 0.664，原阈值卡掉 s14/s32（108m）。
4. 新增 `read_distance_best()`：双掩码各读一次，取**单字最低置信更高**者。严掩码字变淡时会读错（103→183、116→115、95→98），而松掩码同候选 conf 更高，按 conf 选通道即可。
5. `read_distance*` 透传 `min_digits=2`：1 位串一律不收（真值下限 11m；1 位串正是假点误读与 s04/s05 读成 '1' 的来源）。

### 效果（同一真值集、同一净假点集）
| 口径 | 正确/54 | 漏读 | 读错 | 假点误读/332 |
|---|---|---|---|---|
| 改前（备份） | 40（74.0%） | 14 | 0 | 1 |
| 改后（F421） | **52（96.3%）** | 2 | **0** | **0** |

残留 2 条：`s04/s05` 真值 173m，数字被图标描边压住，严松两掩码都切不完整——属画面质量硬例，非阈值问题。

### 验收
- `py_compile` OK；`lab/ocr_regress.py` PASS；`check_funcs.py` 335 项全中 / MISS 0；`selfcheck.py` PASS 5 / WARN 2 / FAIL 0。
- **未动**：`distance_digits()` 白色计数门、`dd_struct_ok()`、几何锁、`sparkle_watch.py` 判定与落点、`sparkle_live.jsonl` 读账逻辑、任何上线默认值。
- **回退**：`backup\_backup_20261224_F421_ocr_gate\digit_ocr.py`（同目录另有 `digit_ocr.py.bak_20261224_F421`）。

## 2026-12-24 19:20 F422：绿方向箭头可行性评估（只读，无代码改动，结论=不投入）

- 索引：`feat_index 箭头` → F103/F140/F142 全是地图侧箭头；`feat_index 绿色` 零命中 → 绿箭头从未进功能链。
- 取证：399 真机样本精确命中紧凑绿三角 52 条，形态 7×7px/面积21~26/填充0.47~0.55 高度一致，但绝对位置 std(359,189)、网格 408 格、最大簇 10%，相对图标中心偏移 std(36,22)/28 格，尖端朝向分散且同秒反号 → 位置/偏移/朝向三项皆不稳定。
- 换算：`az = heading + off*FOV_H` 与箭头所载信息几何等价，视野内零增量；视野外无距离只能落虚标 → 换算可行但无工程价值。
- 识别：7×7px 判朝向量化上限约 45°，实测帧间不一致；需 ≥24×24px + 模板 + 位置先验，当前均无 → 不具备条件。
- 结论：不投入绿箭头识别；方向继续用 `off` 公式；真距离仍走 F421 数字 OCR。
- 未改动任何生产代码；F420 真距离通道仍默认关闭。

## 2026-12-24 20:05 F423：绿箭头身份确认（修订 F422 取证错误）+ 数字 OCR 现状 + 图标 OCR 改造评估（只读评估，无生产代码改动）

### 一、绿箭头：老板附图指认成立，F422 的「位置不稳定」判定作废
- F422 在 1600×900 整帧扫绿三角得出 std(x359,y189)、408 格、最大簇 10%，据此判「位置不稳」——**参照系错了**：整帧统计把草地/场景绿物混入。
- 改以闪光图标为参照系：真样本绿点全部落在图标中心**右下方**，归一化偏移 nx=0.63±0.19 / ny=0.98±0.32（单位=图标宽高）；连续帧 09:36:20/23、11:25:47/48/49 位置一致 → 稳定 UI 元素。
- 6 倍放大逐条核验：绿框内确为绿色小三角、位于图标中心右下 → 老板所指「绿色箭头」身份确认。
- 判别力：宽容阈值真 24/57=42.1% / 假 41/341=12.0% → 召回太低，只能辅助票，不能当门。
- 朝向：7×7px，尖端角圆均值 -176.8°、集中度 R=0.32（>0.7 才算方向一致）→ **方向仍读不出，F422「不投入绿箭头识别」结论维持**，仅纠正其论据。
- 证据图：`output\f423_arrow_confirm\f423_arrow_offset_scatter.png`（偏移散点）、`f423_arrow_true_samples_x4.png` / `_b.png`（真样本 4 倍放大标注）。

### 二、数字 OCR 现状（重跑 `lab/ocr_regress.py`，与 F421 交付一致）
| 口径 | 正确/54 | 漏读 | 读错 | 假点误读/332 | 判定 |
|---|---|---|---|---|---|
| F421 现行 | 52（96.3%） | 2 | 0 | 0 | PASS |

- **口径风险**：54 条真值 + 332 假点正是定阈值那批料，96.3% 属调参集（in-sample）成绩，不是盲测。
- 距离覆盖 11~173m：<50m 9 条、50~100m 18 条、100~150m 25 条、150~200m 2 条（= 仅有的 2 条漏读，真值 173）、>200m 0 条。
- 补料结论：需要，但要补**缺口段 + 盲测料**，不是再堆同类 100~150m 样本。

### 三、图标改「训练识别」：不投入
- 现状 `sparkle_judge.detect()` = 单模板 60×46（5 尺度）NCC + 紫像素 + 几何锁，本身即「单模板最近邻分类器」，不读样本库。
- 389 条离线单特征 AUC：模板分 **0.861**、下方白字个数 **0.936**、紫像素 0.692、背景响应 0.535；四特征线性组合 **0.981**。
- 结论：判别力集中在「下方有没有距离数字」，不在「图标本体形状」；换图标 OCR/训练分类器增量近零，却新增模型+训练脚本+版本管理三类资产。
- 若以后要做样本驱动，最低成本路线是**多模板 NCC**（真样本作模板池取最大分），不需训练框架。

### 验收
- 只读评估，**未改动任何生产代码**；`digit_ocr.py` / `sparkle_judge.py` / `sparkle_watch.py` 全部保持 F421 状态；F420 真距离通道仍默认关闭。
- 备份：`_backup_20261224_F423_绿箭头确认_OCR与图标评估`（四账 + sparkle_judge.py + digit_ocr.py）。

## 2026-12-24 21:40 F424：按「连续截图 + 紫花误认必须 0」重评现有识别链（真段 72.7% / 误放 0）+ 图标样本识别替换紫像素（无效）+ 数字门 dd∪OCR（72.7%→90.9%）+ 补料距离口径改 ≤150m

老板三条口令：「1.索引，现在做好的，多种识别方式，再次拿今天的截图素材判断，能通过多少，错误识别多少？只要还有错误识别，把紫色的花辨识成UI闪光，就不算成功，因为截图是多次连续截图的，只要1%，在一天几百次，几千次的截图中，错误率就会被无限放大。」「3.如果把今天截图的UI图标,闪光图标做成样本识别,替换紫色像素识别,叠加数字识别,能有效增加正确识别率吗?」「4.150~200 m2（就是那 2 条漏读，173m）> 200 m 这么大没用了,因为这么大,已经偏移了,我们标记最大就设置了150,而且很淡的标记.」

### 口径升级：从「单帧样本正确率」改为「事件段累计误识」

- 399 帧按间隔 ≤4s 聚类（同真值标签归并）→ **真闪光 22 段 / 假目标 307 段**，帧/段 真 3.05、假 1.08。
- 理由：同一次闪光、同一次紫花干扰都会连续出多帧；单帧率不能换算「一天几千次截图错几次」，按段算才对得上老板的放大效应。
- 重建保真度已核：`crop+box` 贴回 1600×900 后重算 score/purple/cx,cy,w,h，与原账本 max abs 差 = 0.0000。

### 一、现行识别链在今日连续截图上的成绩

| 方案 | 真段命中 | 假段误放 | 单帧误放 |
|---|---|---|---|
| A 现行全链（模板+紫+几何+白字门） | 16/22=72.7% | **0/307=0.00%** | 0/332 |
| B 白字门单打 | 15/22=68.2% | 0/307 | 0/332 |
| C 真 OCR 单打 | 19/22=86.4% | 0/307 | 0/332 |
| **D dd ∪ OCR（sc≥0.70）** | **20/22=90.9%** | **0/307** | 0/332 |
| F 几何锁 或 OCR（**拆几何锁**） | 22/22=100.0% | **34/307=11.07%** | 34/332=10.24% |
| I 加「强紫」旁路（**紫当准据**） | 21/22=95.5% | **64/307=20.85%** | 66/332=19.88% |

- **紫花误认 = 0 段**：purple=1.0000 五段（13:07:05 / 13:13:25 / 13:50:31 / 13:51:17 / 13:53:26）、0.9271 两段（13:21:49 / 14:01:49）、0.8168 一段（13:56:52），**全部拒收**。
- **两条反证**：拆几何锁 → 误放 11.07%，24 格抽样约 15 格紫花；加紫旁路 → 误放 20.85%。→ **几何锁是唯一紫花防火墙，不能拆；紫色只能当辅助，不能当准入准据。**

### 二、图标样本识别替换紫像素：无效

- 单特征 AUC（真 67/假 332）：模板分 0.768、**紫色 0.689**、**图标样本 NCC（留一法）0.704**、几何锁 0.942、数字门 0.921。
- 真替换跑全链：NCC th=0.55/0.60/0.65/0.70/0.75/0.80 → 真 51/67=76.1%、假 0/332；th=0.85 → 50/67；th=0.90 → 38/67。现行紫门 th=0.02~0.04 → 真 51/67=76.1%、假 0/332。**完全相同，零增量。**
- 病根：紫像素不是拦假主力（紫花量大，用它拦它自己危险），拦假靠几何锁与数字门。

### 三、叠加数字识别：有效，最优 72.7%→90.9%

- 白字结构门 `dd_struct_ok` 真 51/67=76.1% / 假 **0/332**；真 OCR `read_distance_best` 真 62/67=**92.5%** / 假 **0/332**；**并集 63/67=94.0% / 假 0/332**。
- 两者互补：`09:29:47` 白字门过（ddlen=5）而 OCR 读不出（数字被描边压）；`09:26:40`(173m)/`10:24:10`(74m)/`10:27:47`(49m)/`14:14:31`(43m) OCR 读得出而白字门 ddlen=2 不过。
- 装回主链：OCR **替换**白字门 → 仍 16/22（零提升，被几何锁/紫门先拦）；**并集 `sc≥0.70 且 (dd 或 OCR)` → 20/22=90.9%，误放仍 0**。`sc≥0.75` 同 20/22，`sc≥0.80` 掉到 19/22。
- **必须「或」，不能替换；不能拆几何锁；不能加紫旁路。**本轮不落地。

### 四、补料距离口径纠正（撤回 F423 建议）

- 目视核准 54 条真值：0~50m 9 条 / 50~100m 18 / 100~150m 25 / **150~200m 仅 2 条（均 173m）/ >200m 0**；OCR 实读 62 条 ≤150m 占 98.4%。
- **150m = 标记上限**，超过属偏移/极淡标记 → **不作有效真值目标、不作 OCR 验收指标**；那 2 条 173m（s04/s05）**不算欠账**，为其调阈值只会伤 ≤150m 正确率。
- **撤回 F423「补 ≥150m」**；补料围绕 ≤150m，重点 `0~50m`（9 条，最薄）与 `100~150m`；新料只做盲测、不参与调参。

### 五、待老板裁定

`09:20:51` / `09:20:52` / `10:44:06` 三帧现标 `tag=judge`，但 2.2 倍放大目视判为**紫花、下方无距离数字**，purple 0.1524 / 0.0936 高于真点均值 0.0609。若改判假点：真值 67→64 帧，现行召回 72.7%→**76.2% 起**，漏收清单少 2 段。此项不下最终结论。

### 验收

- 只读评估，**未改动任何生产代码**；`sparkle_judge.py` / `digit_ocr.py` / `sparkle_watch.py` 全部保持 F421 状态；F420 真距离通道仍默认关闭。
- 备份：`backup\_backup_20261224_F424_连续截图重评与补料口径`（四账），同目录另有 `*.bak_20261224_F424`。
- 报告：`output\f425_recheck\F424_连续截图重评_图标样本与数字识别评估_补料距离口径.md`
- 证据图：`f425_true_all.png`、`f425_false_highpurple.png`、`f425_risk_if_geolock_removed.png`、`f425_still_miss.png`、`single_0920.png`、`single_1044.png`、`f425_true_geomfail.png`

## 2026-12-24 20:27 F425 闪光数字门改「白字结构门 或 真 OCR」并联上线

老板口径：「要提高通过率也不必牺牲这个 0：改成『白字门 或 真OCR』真 OCR 提高真闪光通过率…那就赶紧上线」。

### 一、改了什么（只动 `sparkle_judge.py`）
1. 常量与状态：`OCR_UNION_ON=1`（`FLY_SPARKLE_OCR_UNION=0` 可关）、`OCR_GATE_LO=0.70`、`OCR_MIN_CONF=0.70`、`OCR_MAX_PER_FRAME=8`、`_LAST_OCR`、`_OCR_BUDGET`。
2. 新增 `ocr_gate(img,cx,cy,w,h)`：复用 `digit_ocr.read_distance_best()`（F421 双掩码取单字置信更高者），要求 ok、`m>0`、`conf≥0.70`。
3. `accept_img()` 中段两处接入并联门：`(not _dd) and geom_lock and sc≥0.70 and ocr_gate(...)` → 放行，即 `dd ∪ OCR`。
4. 新增 `pierce_ok()` 替换主通道 + 候选通道两处底部 HUD 穿透判据：原只认 `dd_struct_ok`，把「OCR 已放行」的真闪光在 HUD 带上又否决掉了（`09:26:40`、`10:27:47` 就是这么漏的）。
5. `Judge.judge()` 每帧重置 `_OCR_BUDGET`。

### 二、A/B 实测（固定集 399 帧 / 真段 22 / 假段 307）
| 口径 | 真段 | 假段误放 | 真帧 | 假帧 | 耗时 |
| --- | --- | --- | --- | --- | --- |
| 改前 `UNION=0` | 16/22 = 72.7% | 0/307 = 0.00% | 49/67 | 0/332 | 94.8ms/帧 |
| 改后 `UNION=1` | **20/22 = 90.9%** | **0/307 = 0.00%** | 60/67 | 0/332 | 99.6ms/帧 |

- 新增收下：`09:26:40`(173m)、`10:24:10`(74m)、`10:27:47`(49m)、`14:14:31`(43m)。
- 残留漏 2 段：`09:20:51`、`10:44:06` —— 正是 F424 待老板裁定的「疑似紫花错标真点」，OCR 也读不出数字；若裁定为假点，真段即 20/20=100%。
- 代价：+4.8ms/帧（+5.1%），OCR 单次约 0.6ms，主要来自几何锁与双掩码重算。

### 三、现场新料复核（20:20~20:24 挂机实时写入 114 帧）
- 改前：真段 15/15、假段误放 0/10；改后：真段 15/15、假段 1/10。
- 唯一「误放」`20:22:03` 的 crop 与已被老板改判为真点的 `09:26:40` **md5 相同**（`bf090d5abed793569b8ec8c07e27c28d`，box 同为 `[762,684,945,816]`）→ 同一张真点图重复入库、未继承改判，不是新紫花误放。

### 四、边界与未动
- 几何锁不可拆（F424 反证：拆几何锁误放 11.07%，加强紫旁路 20.85%），紫色只能当辅助不能当准入准据。
- 未动 `digit_ocr.py`、`dd_struct_ok`/`DD_GATE_*` 原门槛、`geom_lock` 常量、`sparkle_watch.py` 判定与落点、F420 `FLY_SPARKLE_DIST_OCR` 默认 `0`/`record`（不开 apply、不改落点）。
- 关闭即回退：`FLY_SPARKLE_OCR_UNION=0`；代码回退 `backup\_backup_20261224_F425_OCR数字并集上线\sparkle_judge.py`。
- 校验：`py_compile` OK；`check_funcs.py` 336 项全中 / MISS 0；`selfcheck.py` 见报告。运行中的挂机进程需**重启助手**才吃到新判定。

## 2026-12-24 20:38 F426 假点裁定入账：F425 残留 2 段改判紫花假点，固定集真段 100%、误放仍 0

老板 2026-12-24：「1.索引，都是假的。」—— 对 F425 残留漏判的 `09:20:51`、`10:44:06` 两段给出裁定。

### 一、裁定与依据
- `09:20:51`（`sp_20261224_092051858_fls_dd3_sc086_x4.png`，`cx1052 cy763`，`score=0.8645`，`purple=0.1524`）、
  `09:20:52`（同图重复入库）、`10:44:06`（`sp_20261224_104406935_fls_dd2_sc087_x4.png`，`cx27 cy776`，
  `score=0.8657`，`purple=0.0936`）→ **x4 放大目视：目标是花朵/植物，下方没有白色距离数字**，裁定为紫花假点。
- 这两段原本 `tag=judge`（程序自标为真），是 F425 里唯一的 2 段「漏收」；改判为假后它们从「欠账」转为「正确拒绝」。

### 二、账务处理（不改生产代码、不改原始取证）
1. `marks\sparkle_samples\samples.jsonl` 正被运行中的挂机进程持续追加，且属原始取证 → **不就地改 `tag`**。
2. 常驻真值账 `lab/ocr_regress.py` 新增 `FALSE_FIX = {"09:20:51", "09:20:52", "10:44:06"}`：已裁定假点，禁止当训练正例。
3. 新增统一口径函数 `is_truth(row)`：`FALSE_FIX`→假、`MISLABEL_T`→真、其余按 `tag`；段级/帧级统计一律走它，不再各脚本自写一套。
4. `run()` 的 `pos` 不按 `FALSE_FIX` 剔除并加注释：`TRUTH` 以 F421 时 57 条 judge 的原始入库顺序为序号，剔除会整体移位致 `TRUTH` 全错。

### 三、重算（固定集 399 帧 = `t < 2026-12-24 19:00:00`，事件段 ≤4s）
| 口径 | 真段 | 假段 | 真段通过 | 假段误放 | 真帧 | 假帧 |
| --- | --- | --- | --- | --- | --- | --- |
| 旧口径（`tag=judge` ∪ `MISLABEL_T`） | 22 | 307 | 20/22 = 90.9% | 0/307 = 0.00% | 60/67 | 0/332 |
| **F426 口径**（`is_truth`） | **20** | **309** | **20/20 = 100.0%** | **0/309 = 0.00%** | 60/64 | 0/335 |

- 漏段 0、误放段 0；单帧 125.9ms（本轮机器负载下实测，F425 同码同集为 99.6ms，差异来自负载，非代码变更）。
- 对外口径自此为：**固定集真段 100%（20/20）、紫花误放 0.00%（0/309）**，注脚「原 2 段经目视裁定为紫花假点（F426）」。

### 四、现场新增集旁证（263 帧，20:20~20:34，不计入对外口径）
- 真段 31/31 = 100.0%；表面误放 9/17 段。
- 这 9 段的 crop md5 **全部**与已认定真点相同（`dupWithTruth=YES`，如 `20:22:03`↔`09:26:40`、`20:22:26`↔`09:12:06`）→ 同图重复入库、标签不继承改判。
- 同段内 `tag=judge` 与 `tag=reject_reject` 同图并存（如 `20:22:26`）→ 段标签被污染。**核准前不得并入对外口径。**

### 五、未动 / 回退 / 校验
- 未动 `sparkle_judge.py`、`digit_ocr.py`、`sparkle_watch.py` 及全部 `FLY_SPARKLE_*` 开关；纯账务与口径层，**无需重启助手**。
- 回退：删 `FALSE_FIX` 三项即回到 90.9% 口径；备份 `backup\_backup_20261224_F426_假点裁定入账`（四账 + `ocr_regress.py`）。



---

## F436 补章（2026-12-25 00:30~01:05）EXE 版地图缺失与子进程假成功

### 一、现象（老板原话：「exe的没有地图」、「直接测试定时启动」）

1. EXE 版起窗后右栏地图区报 **「无法解析地图缓存。」**，`助手地图错误.log` 反复刷
   `F256 覆盖率：载入 xysg/fls 的地图数据失败：OSError: 无法解码地图缓存：...\蓝源扫图助手_EXE版_20261224_F434\maps\cache\xysg_z7_d2.png`。
2. 定时 00:46 链路能开游戏、能进 3D 世界、能关游戏，看着像跑通，但后续扫图 **覆盖率恒 3.3%**。

### 二、F435 地图缺失（ROOT 指错）

| 项 | 内容 |
| --- | --- |
| 病根 | `fly_sweep\mapcore\bsm\mapdata.py` 的 `ROOT` 在 `sys.frozen` 时取 `dirname(sys.executable)` |
| 连锁 | `MapData(cache=ROOT/"maps"/"cache")`、`assets`、`poi`、`regions`、`config`、`store`、`lan` 全按 `ROOT/...` 拼路径 → 全部指向包根（包根无 `maps/`） |
| 真实底图 | 在 `包根\fly_sweep\mapcore\maps\cache\`（`xysg/fls/xll` 三级 `z7_d2.png` 与 mask 齐全） |
| 修法 | frozen → `ROOT = dirname(sys.executable)/"fly_sweep"/"mapcore"`；目录不存在才回退 exe 目录；非 frozen 仍 `parents[1]` |
| 同步 | 源码版 + EXE 版两份同改，MD5 `09a56ace91f74b2e9e9b1359b1ac0cc5`，`py_compile` 均通过 |
| 验证 | 三区域 `MapData` 加载成功（`display={2:(4096,4096,3),8:(1024,1024,3)}`）；起窗截图有底图/路径线/节点；错误日志零新增 |

### 三、F436 子进程假成功（定时链看着跑完、实际零产出）

- 界面与业务层全部用 **裸脚本名 + `Popen(cwd=fly_sweep)`**（`fly_sweep.py`、`gap_sweep.py`、`block_done.py`、`zone_switch.py`、`reg_sift.py` …）。
- F434 的 `_dispatch_script` 只按包根解析 → 找不到 → **退回启动界面** → 撞单实例守卫 `全局已有可见窗口 → 置前并退出` → **返回码 0**。
- 后果：界面日志「返回码 0」+ 覆盖率不变 + `ui_single.log` 里 5 条「置前并退出」，是**假成功**。
- 修法：解析顺序 `绝对路径 → 包根/名 → cwd/名 → 包根/fly_sweep/名`，命中即 `runpy` 执行。
- 重打包：PyInstaller `--onedir --noconsole` 重出 exe 5.47MB + `_internal` 1109 文件，覆盖 `_publish` 包；旧 exe 备份 `backup\_backup_20261225_F435_mapcore_rooot\蓝源扫图助手.exe.F434bak`。
- 验收：`exe block_done.py --region xysg --thr 0 --pass 0 --json` → 1.9s 返回完整 JSON（`ok=true / node_done 27/27 / cov_cells 3423 / valid_cells 156234`）。

### 四、定时启动实测（00:55 到点）

| 时刻 | 事件 |
| --- | --- |
| 00:55:05 | `=== 定时扫图：准备游戏 ===` |
| 00:55:06 | 拉起 `launcher.exe --remote-debugging-port=19222`，启动器页面就绪 |
| 00:55:09 | 定位「启动游戏」中心 (1052,692) 并派发点击 |
| 00:55:11 | 游戏进程起来（2s），等待游戏窗口 |
| 00:55:19 | 游戏窗口就绪（8s，hwnd=162730172） |
| 00:55:58 | 第 1 次点「开始旅程」(803,783) 得分 0.876 |
| 00:56:26 | 三次未见按钮 → 按已在游戏内处理 |
| 00:56:27 | 3D 世界就绪（小地图圆环命中 93.1% / 对比 27.6） |
| 00:56:29 | 当天台账「2026-12-25 进入游戏成功」 |
| 00:56:32+ | 飞_sweep 子进程真实干活：前置归位「帝那图姆·简易节点」、跨区配准 inliers=442、`[goto] 命中传送按钮`、落地坐标恢复 (2462,2484)、抬升慢降队列 |

- 测试后收队：`taskkill /T /F` 杀助手（连带子进程）、`AzurPromilia.exe`、`launcher.exe`，残留检查「无相关进程残留」。
- `auto_sweep.json` 还原为 `on=True time=23:00 last_fire=2026-12-25 00:55`（避免今日重复触发）。
- 包根探针 `_probe_map.py`、`_probe_map2.py` 已删除。

### 五、未动 / 回退 / 遗留

- 未动 `fly_sweep.py`、`auto_sweep.py`、`zone_switch.py` 等业务脚本；本轮只改 `mapdata.py`（F435）与 `exe_entry.py`（F436，仅构建入口）。
- 回退：`backup\_backup_20261225_F435_mapcore_rooot\`（src/exe 两份 `mapdata.py`、`exe_entry.py.bak`、旧 exe、`auto_sweep.json.bak` 与日志备份）。
- 遗留（下轮可做）：定时链后续扫图尚未跑完一整个区域，覆盖率是否达标需老板起游戏后完整验收；`界面日志` 中已无「置前并退出」干扰。
## F437（2026-12-25 01:38）定时启动：当天「已跑过」不再一刀切，改设置当天可重测

老板原话：「定时启动有个问题，源码和公开版本都要改下，当天成功一次后就无法二次定时启动测试了，所以需要加个条件，在当天修改时间后，会刷新重启等设置」

### 一、病根

- `auto_sweep.py::due()` 的防重复判据只有 `last_fire == 当前分钟戳`；`mark_fired()` 记的是「触发那一刻」。
- 于是当天跑成功一次后：把时间改回原分钟 → 被 `last_fire` 命中直接拦；只改开关不改时间 → 同样被拦；重启界面/手改 `auto_sweep.json` → `last_fire` 还在盘上，当天照样点不响。
- 结果：白天想验证定时启动，只能等到第二天，或者手改 json 清 `last_fire`（昨天就是这么绕的）。

### 二、改法（只动 `auto_sweep.py` + `助手界面.pyw`）

| 位置 | 改动 |
| --- | --- |
| `auto_sweep.py::fire_key()` | 新增。设置指纹 = 触发时间 + `on/click_start/click_any/close_game/close_launcher` |
| `auto_sweep.py::fired_today_same_setup()` | 新增。日期是今天 + `last_fire` 的 `HH:MM` == 当前设定时间 + `last_key` 指纹一致，三条全中才算「今天已跑过」 |
| `auto_sweep.py::due()` | 判据换成 `fired_today_same_setup()`：改了时间/开关就视同没跑过 |
| `auto_sweep.py::mark_fired()` | 触发时连 `last_key` 一起落盘 |
| `auto_sweep.py::reset_fire()` | 新增。只清 `last_fire`/`last_key` 并立即落盘，其它设置不动 |
| `auto_sweep.py::next_fire_desc()` | 已跑过时显示「今天 HH:MM 已跑过 · 改时间或点「刷新定时」可当天重测」 |
| `助手界面.pyw::_auto_save()` | 保存后发现时间/开关变了且今天已跑过 → 自动刷新，状态栏提示「（今天就绪，到点会再触发）」 |
| `助手界面.pyw::_auto_refresh()` | 新增。「立即试运行」右边加「刷新定时」小按钮，不改设置直接清今天记录 |

### 三、兼容与风险

- 老配置（F437 前写的 `last_fire`、无 `last_key`）按「时间一致就算跑过」处理，升级不会在当天多点一轮。
- 设置没动就不会刷新 —— 白天反复点大按钮启用/取消不会变成连点（`on` 开关变化也计入指纹，但仅在「今天已跑过」时才有意义）。

### 四、落实

- 同步范围：源码 `fly_sweep\auto_sweep.py` + `助手界面.pyw`；公开包 `_publish\蓝源扫图助手_干净版_20261224_F428\`；EXE 版 `_publish\蓝源扫图助手_EXE版_20261224_F434\`。EXE 版**不需要重打包**：`exe_entry.py` 用的是 `runpy.run_path(包根\助手界面.pyw)`，业务脚本走 `_dispatch_script` 磁盘解析，`_internal` 里没有脚本副本，覆盖包根两个文件即生效（已核对 `_internal\fly_sweep\`、`_internal\助手界面.pyw` 均不存在）。
- 备份：`_backup_20261225_F437_定时当天可重测\`（6 个文件原样副本）。
- 自检：`py_compile` 6/6 OK；单测 15/15 PASS；`check_funcs.py` / `selfcheck.py` / `feat_audit.py` 见本轮报告。

---

## F438 定时重测恢复「重启救场」：改设置 / 点「刷新定时」时同步作废当天进入台账（2026-12-25 01:44）

> 老板原话：「1.索引，或改代码让『刷新定时/修改设置』时一并清掉它，就这个。这样调整时间，就能重复测试，不调整时间，就完好。2个版本都修」

### 一、现象

F437 上线后，老板在 EXE 版实测「改时间重测」，日志（`_publish\蓝源扫图助手_EXE版_20261224_F434\fly_sweep\temp\auto_sweep.log`）显示：

| 时间 | 发生了什么 |
| --- | --- |
| 00:55 / 00:56:29 | 定时启动一次成功，真进了 3D 世界，`auto_enter_ok.json` 写入 `{"date":"2026-12-25","at":"2026-12-25 00:56:29","note":"定时启动一次成功"}` |
| 01:22:10 | `=== 定时扫图：准备游戏 ===` → `拉起启动器失败：OSError(22, '请求的操作需要提升。', None, 740, None)` → `今天是已经成功进过游戏的，按老板口径「重启救场不生效」，不再关游戏折腾` |
| 01:33:35 / 01:34:09 | `[定时] 已刷新触发记录（界面改了定时设置（01:33/01:34）），当天可再次触发` —— F437 生效 |
| 01:33:52 / 01:34:27 | 仍然停在「今天是已经成功进过游戏的…」，救场被拦 |

结论：**F437 打通的是「能不能再触发」，F398 的当天进入台账是第二道独立闸门**。两道闸门没人保证一致性，就会出现「触发了但救不了场」的白跑一轮。

### 二、改动（只动 `auto_sweep.py`，界面零改动）

| 文件 | 位置 | 改动 |
| --- | --- | --- |
| `auto_sweep.py` | `entered_today()` 之后 | 新增 `reset_entered(why="", logf=None)`：把 `auto_enter_ok.json` 的 `date` 置空 |
| `auto_sweep.py` | `reset_fire()` | 保存 `last_fire`/`last_key` 之后调用 `reset_entered(why)`，日志文案改为「当天进入台账同步作废，救场可用」 |

设计取舍：

- **改写文件而不是删文件**：`{"date":"","at":"","cleared_at":"...","note":"定时重测：已作废当天进入台账（原因）"}`，事后能看出这天被刷新过、几点刷的、谁触发的；`entered_today()` 只看 `date` 是否等于今天，置空即失效，不影响任何其它逻辑。
- **只在台账是本日时才写**：昨天 / 不存在 / JSON 坏掉一律不动、不抛异常；写失败只记日志，救场退回原口径，**绝不影响定时触发本身**。
- **界面不用改**：`_auto_save()`（改时间/开关）与 `_auto_refresh()`（点「刷新定时」）本来就都调 `reset_fire()`，一处收口即全覆盖。

### 三、口径保证：「不调整时间就完好」

`reset_fire()` 只在「设置指纹变了」或「显式点刷新」时被调用。设置不动 → 没有任何调用路径 → 台账原样保留 → 白天反复点大按钮启用/取消照旧不能连扫，F398 原口径一字未改。

### 四、验证

- `py_compile` 3/3 OK（源码 / 干净版 F428 / EXE 版 F434）。
- `temp\f438_unit.py` 隔离 `CFG_PATH` + `ENTER_FLAG` 单测 **21/21 PASS**：今天的台账刷新后失效（`date` 置空、文件仍在、`cleared_at`/`note` 齐备）；昨天台账不被改写；台账缺失/坏 JSON 不抛异常；**不刷新时台账仍为今天且 `note` 未被改写**（核心口径反证）；刷新后台账失效 → 重测成功 → `mark_entered()` 能重新记回今天；界面两条 `why` 字符串均可正常生效。
- 三处 `auto_sweep.py` 同步，两个发布包 MD5 一致 `3649A41599BFDEC51A0B5B9E05F43706`；源码与公开包仍只差 `AZ_ASSIST_SETTINGS` 一行（预期差异）。
- 备份：`_backup_20261225_F438_重测恢复救场\`。

### 五、遗留与风险

- **EXE 版仍打不过 WinError 740**：`B:\AzurPromilia bilibili\1.0.2.3\launcher.exe` 需提权（manifest `highestAvailable`），当前会话非管理员。台账闸门解开后，下一次重测会真撞这个错误 —— 提权方案待老板定，本轮未动。
- EXE 版**不需要重打包**：`exe_entry.py` 走 `runpy.run_path(包根\助手界面.pyw)`，业务脚本按磁盘解析，`_internal\fly_sweep\` 无脚本副本，覆盖包根文件即生效。

---

## F439 · 2026-12-25 · 双击即高权限：EXE 打包加 `uac_admin`，根治 WinError 740

### 一、现象

老板报：「1.索引。拉起启动器失败了」。`fly_sweep\temp\auto_sweep.log` 里 01:22:11 / 01:33:52 / 01:34:28 / 01:47:13 / 01:47:29 / 01:47:33 六次全部：

```
拉起启动器失败：OSError(22, '请求的操作需要提升。', None, 740, None)
启动失败但游戏进程已不在，没有可重启的现场，结束（交给下一轮定时或人工）
```

对照 `界面日志_20261225_005629.txt` 的 `00:56:30` 记录：

```
[输入权限] 可达｜级别够：游戏 AzurPromilia.exe(High 高) ≤ 助手 蓝源扫图助手.exe(High 高)
```

同一份代码，00:56 成、01:47 败 —— 差在**助手进程的权限级别**，不在代码逻辑。

### 二、病根（三层，逐层剥）

1. `launcher.exe`（`B:\AzurPromilia bilibili\1.0.2.3\launcher.exe`）的 manifest 是 `highestAvailable`，即"需要在最高权限环境下运行"。它是**客户端启动器**，不是游戏本体进程（游戏本体是 `AzurPromilia.exe`）；脚本只负责打开它，然后等游戏进程出现。
2. `auto_sweep.py::launch_game()` 用 `subprocess.Popen(args, cwd=..., creationflags=DETACHED, close_fds=True)` 直启，**没有 runas、没有 740 捕获**。父进程 Medium 拉一个要求提权的程序，Windows 在 `CreateProcess` 阶段就返回 `ERROR_ELEVATION_REQUIRED (740)`，跟游戏逻辑、跟 F10、跟扫图全都无关。
3. `蓝源扫图助手.exe` 是 PyInstaller 默认 `asInvoker` —— **双击就是 Medium**。F434 需求第 23 条写的"需要管理员时右键以管理员身份运行"，在**定时无人值守**场景下等于没人右键。

### 三、改法

只改 `build_exe\蓝源扫图助手.spec` 一处：

```python
exe = EXE(
    ...
    console=False,
    ...
    # F439：双击即高权限。launcher.exe 的 manifest 是 highestAvailable，
    # 助手为 Medium 时 Popen 被系统直接拒（WinError 740）。
    uac_admin=True,
)
```

- 业务代码零改动：`auto_sweep.py`、`助手界面.pyw`、`fly_sweep.py`、`input_rights.py` 一行未碰。
- 与已有 `_f369_self_route()` 不冲突：exe 提权后 `integrity_rid >= 12288`，该函数首行即 `return False` 正常跑，不会再去触发计划任务路由。
- 计划任务 `蓝源扫图助手_默认启动`（Highest / `wscript 启动界面_任务内.vbs`）是源码版时期的链路，EXE 版不使用，本次未动。

### 四、验证

- 重打包：PyInstaller 6.22.3 + Python 3.11.9，`--onedir --noconsole`，日志见 `Embedding manifest in EXE` → `Building COLLECT completed successfully`。
- 产物：`build_exe\dist\蓝源扫图助手\蓝源扫图助手.exe` 5466210 字节、`_internal` 1109 文件 —— 与 F434 旧版**同尺寸同文件数**，确认只有 manifest 段变化。
- manifest 复核：`requestedExecutionLevel level="requireAdministrator" uiAccess="false"`（旧版 `asInvoker`）。
- 覆盖发布包 `_publish\蓝源扫图助手_EXE版_20261224_F434`，`_internal` robocopy /MIR 同步 1109 文件；业务文件大小与时间戳核对未变。
- `py_compile`：spec / `auto_sweep.py` / `input_rights.py` / `fly_sweep.py` 4/4 OK。
- `check_funcs.py` 退出码 0，账本锚点全部命中。
- `selfcheck.py` PASS 5 / WARN 2 / FAIL 0，报告 `fly_sweep\output\自检报告_20261225_015644.md`。
- 备份：`_backup_20261225_F439_uac_admin\`（spec / build_exe.ps1 / 旧 exe）。

### 五、遗留与风险

- **待老板真机点一次 UAC**：双击 `蓝源扫图助手.exe` → 系统弹 UAC → 点「是」→ 界面日志首行应出现 `助手 蓝源扫图助手.exe(High 高)`；若仍是 Medium，说明走了非 exe 入口。
- **UAC 次数**：每次双击一次，属预期代价；点「否」界面不启动，属显式拒绝，不静默。
- `build_exe\build_exe.ps1` 本身有编码缺陷（UTF-8 无 BOM，PS 5.1 按 ANSI 读，中文与引号全乱、脚本无法执行），本轮为绕开它改为直调 `python3.11 -m PyInstaller`；脚本本身未修，建议下一轮补 BOM 或改纯 ASCII。
- 提权只解决"能拉起 launcher"；launcher 起来后能否进 3D 世界、能否扫满覆盖率，仍按 F436「看业务指标不看返回码」验收。

---

## F440（2026-12-25）公开版发布包清理 + 源码/公开版功能一致性核查

### 一、起因

老板实测 F439 通过后要求两件事：①清理公开版文件夹；②核对「改时间 / 刷新重启机制」这些公开版改动源码版是否也有，防止源码版反而缺功能。

### 二、清理（`_publish\蓝源扫图助手_EXE版_20261224_F434`）

- 删除 41 项实测残留：根目录 `界面日志_20261225_004741.txt` / `_005629.txt` / `_020245.txt`、`助手地图错误.log`（F435 修复前旧报错）、`__pycache__\助手界面.cpython-311.pyc`、`temp\{ui_instance.json,ui_single.log}`。
- `fly_sweep\` 下：31 个 `fly_sweep_*.log` + `fly_sweep_主日志_20261225.log`、`__pycache__`、`temp\`（93 项 / 75 MB 截图与中间件）、`marks\cov_live.json`、`marks\sparkle_samples\`。
- 保留：`蓝源扫图助手.exe`（5466210 B，manifest `requireAdministrator`，即 F439 版）、`_internal` 1109 文件、`助手界面.pyw`、`界面配置.json`、`README.md`、`requirements.txt`、`fly_sweep\{代码 + mapcore/data/maps/assets/templates/records}`。
- 清理后包体 3552 文件；全目录无 `.log` / 界面日志残留；`界面配置.json` 复核为干净默认值（无定时开关、无自动启动设置、打赏地址保留）。
- 删除 `temp` 目录不影响首启：`auto_sweep.py` 侧对 `temp` 下路径有 `os.makedirs`，界面侧同样会自动创建。

### 三、一致性核查（结论：源码版不缺功能）

| 文件 | 源码版 | 公开版包内 | 差异 |
|---|---|---|---|
| `助手界面.pyw` | `0BAB8A7E…9D0F` / 317894 B | 同 | 零差异 |
| `auto_sweep.py` | `F4691F91…3D3` / 2638 行 | `3649A415…706` / 2638 行 | 仅 1 行 `AZ_ASSIST_SETTINGS` |
| `input_rights.py` | `13473AE9…71C` / 414 行 | `891E2CFB…3A7` / 414 行 | 仅 1 行 `TASK_NAME` |

- F437：`fire_key` / `fired_today_same_setup` / `reset_fire` / `due` / `mark_fired` / `next_fire_desc` 源码全在。
- F438：`reset_entered` / `entered_today` / `mark_entered` 源码全在，`reset_fire` 收口调用一致。
- 界面：`_auto_refresh` / `_auto_save` 与「刷新定时」按钮源码全在。
- F439：`build_exe\蓝源扫图助手.spec` 的 `uac_admin=True` 在源码版（打包参数，非运行期代码，无需在业务源码同步）。
- `auto_sweep.py` 字节差 2609 B 为换行符差异（源码 CRLF 2638 处 / 公开版 LF 0 处），非内容差异。
- `input_rights.py` 的 `TASK_NAME` 差异是公开版刻意的计划任务隔离（避免源码版与公开版抢同一个任务），不是缺功能。

### 四、校验

- 差异用 `difflib.unified_diff(n=2)` 全文件比对，行数一致、差异块唯一。
- 清理后关键文件存在性逐项复核 9/9 OK（exe、pyw、配置、README、requirements、auto_sweep、input_rights、sweep_log、python311.dll）。
- exe manifest 复核 `requestedExecutionLevel level="requireAdministrator" uiAccess="false"`，仍是 F439 产物，清理未动 exe。
- 备份：`_backup_20261225_F440_publish_clean\`（四账改动前）。

### 五、遗留与风险

- 发布包内 `records\sweep_xysg.json`、`marks\` 其余预置数据保留未动（属业务数据，非实测日志）。
- 干净版 F428 发布包本轮未清理；如需一并清，按同一口径执行。
- `build_exe\build_exe.ps1` 的编码缺陷仍未修（F439 遗留，本轮再次绕过它）。

## F441（2026-12-25）换机可用性三合一：启动游戏通用搜索 + 拖拽客户区 8px 守门 + UI 窗口尺寸提醒

### 一、老板口径

「1.索引，都改。 2.启动游戏这个做成通用的，不管谁电脑，第一次都搜索寻找客户端。
3.保证起点和终点都在客户区内留 8px，这个可以，但是不要触发BUG，也是要通用的修改，在其他PC也能用不出错。
4.窗口锁定1600X900，要修改的话很麻烦吧？干脆在UI里加个窗口的尺寸提醒.」

### 二、启动失败：不是游戏的问题，是路径的问题

隔壁机 `temp\auto_sweep.log` 只有 5 行，把整条链的失败点说得很清楚：

```
02:17:05 写配置失败 FileNotFoundError
02:18:10 === 定时扫图：准备游戏 ===
02:18:12 启动器在运行但没调试端口，温和关闭后带端口重启
02:18:14 启动器已关闭
02:18:16 启动失败但游戏进程已不在，没有可重启的现场，结束
```

关键是**中间少了两句**：既没有「已拉起启动器」，也没有「拉起启动器失败」。`prepare_game()` 在
`find_game_hwnd()` 为空、`game_running()` 为假、`launcher_running()` 为真且没 CDP 端口时，
先关掉启动器再 `launch_game()`；而 `launch_game()` 第一句 `exe = launcher_path()` 拿到空串就直接
`return False, "找不到启动器路径…"`，**连 Popen 都没执行**。旧 `launcher_path()` 只有三条路：

1. UI 配置 `cfg["launcher"]`（换机后是新配置文件，空）；
2. `AZ_ASSIST_SETTINGS` —— 源码版硬编码 `J:\GAL\AzurAssistant\settings.json`，公开版硬编码 `C:\AzurAssistant\settings.json`；
3. 硬猜 `B:\AzurPromilia bilibili\1.0.2.3\launcher.exe`。

三条路全是「本机装法」的指纹。换一台电脑，三条同时失效 —— 这不是偶发 bug，是设计上就不可移植。

### 三、通用搜索怎么写的

`launcher_path(logf=None, refresh=False)` 按「先便宜后昂贵」的顺序找，全程可观测：

| 顺序 | 渠道 | 说明 |
| --- | --- | --- |
| 1 | UI 手填 `cfg["launcher"]` | 用户显式指定，永远最高优先 |
| 2 | 缓存 `temp\launcher_path.json` | 命中过就 7 天内直接用，避免每次开机扫盘 |
| 3 | 环境变量 | `AZURPROMILIA_LAUNCHER` / `AA_LAUNCHER` / `AZUR_PROMILIA_LAUNCHER` |
| 4 | AzurAssistant 配置 | `AZ_ASSIST_DIRS` 多目录 × `GameExecutablePath`/`GamePath`/`LauncherPath`/`LauncherExecutablePath` |
| 5 | 运行中进程 | launcher 或游戏正在跑时，反查 `proc.exe` 得到安装目录，再 `_launcher_near()` 向上 4 层找 |
| 6 | 注册表 | HKCU/HKLM/WOW6432Node 卸载表，DisplayName 含 azurpromilia / 蓝色星原 / 蓝源 → `InstallLocation`/`DisplayIcon`/`UninstallString` |
| 7 | 扫盘兜底 | `_search_disk()`，软预算 12s、深度 4、跳过系统与缓存目录 |

`find_game_hwnd()` 同时从「标题严格等于 `AzurPromilia`」放宽为三级匹配（完全相等 → 去空白大小写无关
相等 → 包含 `azurpromilia`）。原实现遇到标题带版本后缀就判「游戏没起来」，接着去关启动器、重拉启动器，
把「其实开着」硬生生变成「被关掉」。

### 四、落地时踩的两个坑（F441-b）

第一次本机实测 `launcher_path(refresh=True)` **仍然返回空**，而真实启动器就在
`B:\AzurPromilia bilibili\1.0.2.3\launcher.exe`（`os.path.isfile` 为 True）。原因两个：

1. **`_launcher_from_text()` 按第一个空格切路径**。无引号字符串走 `p = s.split(" ", 1)[0]`，
   `B:\AzurPromilia bilibili\1.0.2.3\launcher.exe` 被切成 `B:\AzurPromilia` → 不是文件 → 判无效。
   真实安装路径本身就带空格（`AzurPromilia bilibili`），这类路径极常见。
   改法：候选集 = 整串 + 每个空格位置切出来的「前半截当路径」，逐个 `expandvars` 后判定；
   判定条件仍收紧为 `base.endswith("launcher.exe")` 或 `"azurpromilia" in base`，
   防止把 `uninstall.exe`、`update.exe` 这类名字里带 launcher 的当成启动器。
2. **`_drives()` 漏 A/B 盘**。原枚举 `"CDEFGHIJKLMNOPQRSTUVWXYZ"`，从 C 开始 —— 本机游戏恰好装在 `B:`。
   改法：`"ABCDEFGHIJKLMNOPQRSTUVWXYZ"`。A/B 盘在现代机器上常被用作第二块盘或挂载点，不能默认排除。

顺带把扫盘改成两轮，避免 12s 预算全耗在 C 盘：

- 第一轮：每盘根下 1~2 层，目录名含 `LAUNCHER_DIR_HINTS`（azurpromilia / 蓝色星原 / 蓝源 / bilibili）时
  在其下浅找 `launcher.exe`。本机 0.00s 命中 `X:\AzurPromilia bilibili\<版本>\launcher.exe` 这类主流布局。
- 第二轮：才做原来的 BFS 全盘浅扫兜底。

修完实测：`launcher_path(refresh=True)` → `AzurAssistant 配置 J:\GAL\AzurAssistant\settings.json
.GameExecutablePath 命中 → B:\AzurPromilia bilibili\1.0.2.3\launcher.exe`，耗时 0.00s。

### 五、拖拽出窗：不是尺寸问题，是终点没被约束

隔壁 6 次锁窗日志全是 `客户区 1600x900 @屏幕(957,40)`，101 张截图也都是 1600×900 —— 客户区尺寸、缩放、
抓帧口径全部正常，所以「出窗」不是分辨率问题。真正的链路是这样断的：

1. `tp_ring6.drag_map(dx,dy)`：`mx,my = dx/PAN_GAIN, dy/PAN_GAIN`，`DRAG_STEP_MAX=700`、
   `PAN_GAIN=0.627` → 单步位移最大约 1116px，远超客户区能容纳的范围。
2. `pick_start()` 撒点候选要求 `in_box(x,y)` **且** `in_box(x+mx, y+my)`。位移一大，所有候选的终点都出框，
   于是 `cands` 为空。
3. 空候选触发回退：`cands=[{"x":bx,"y":by, ...}]` —— **基点半强制候选，不再校验终点**。
4. `F.mouse_drag()` 只过 F344 的 `_clamp_abs_pt()`，那是钳**主屏**（`GetSystemMetrics(0/1)`）。
   客户区在屏幕中间（隔壁 @(957,40)，右边界 2557），终点落到客户区外但仍在主屏内 → 钳边完全不起作用。
5. 结果：光标真的被拖出游戏窗口，地图照样被拖动（游戏仍在收鼠标消息），日志里就是「第 1 次拖不进视野」
   → 反复重试 → 最终锚定失败、传送没等到按钮。

### 六、三层改法（全部按实时客户区，不写死分辨率）

1. **可点区按实时客户区裁剪**（`tp_ring6.client_click_box()`）：标定的 `CLICK=(16,70,1500,950)` 是
   在 1600×900 客户区上量的，下沿 950 本身就**超出客户区 50px**。现在按 `win_lock.client_rect()`
   实时裁成 `(16, 70, min(1500, cw-1), min(950, ch-1))`（0.3s 缓存，读不到就退回标定值），
   `in_box()` 改用裁剪后的框。1600×900 上得到 `(16,70,1500,899)`，与原来等效；1440×810 之类小窗自动收紧。
2. **候选起终点钳客户区**（`drag_map`）：每个候选先用 `F._clamp_client_pt()` 把起点/终点钳进客户区内留
   `CLIENT_SAFE_MARGIN=8`，钳完位移 `< DRAG_MIN_PX=24` 就记一次失败尝试并换下一个候选（位移过小等于点击，
   点击会把地图上的图标点开，比拖不动更糟）。
3. **底层兜底守门**（`fly_sweep._client_guard_pts()` + `mouse_drag`）：这是唯一覆盖**所有**调用点的一层 ——
   `tp_map.pan`、`tp_pan_measure*`、`tp_ring_live`、`tp_ring6` 全部经过 `mouse_drag()`。做法：
   屏幕坐标 → `wl.to_client()` 换算进客户区 → 钳到 `[8, cw-8] / [8, ch-8]` → `wl.to_screen()` 换回屏幕坐标。
   **客户区尺寸取实时 `GetClientRect`，不写死 1600×900**，任何机器、任何窗口位置都对。

### 七、为什么这次没把老 BUG 引回来

F344 那次事故的形态是：绝对坐标喂进负值 → `_abs_xy` 归一化回绕 → 光标甩到左上角 → 急停判据直接杀进程。
本轮所有约束都在**屏幕坐标系内、钳到客户区内部**做的，钳完仍是正的绝对坐标；而且钳客户区之后
**照旧走 F344 的 `_clamp_abs_pt()` 主屏钳边**，两层同时生效、互不打架（`_clamp_client_pt` 与
`_client_guard_pts` 幂等，重复调用结果不变）。

守门本身必须能「自己失效」而不是「把流程搞挂」，所以四种情况一律**原样放行**：

- `win_lock` 未锁 / 模块不可用；
- `client_rect()` 返回空；
- 客户区尺寸 ≤ `2 × margin`（窗口小到没有安全区）；
- `to_client`/`to_screen` 抛 `LockLost` 或任何异常。

离线注入模拟隔壁布局 `1600×900 @屏幕(957,40)` 实测：

| 场景 | 输入（屏幕 起→终） | 输出 | 客户区坐标 |
| --- | --- | --- | --- |
| 左上出界 | (957,40) → (2557,940) | (965,48) → (2549,932) | (8,8) → (1592,892) |
| 右下出界 | (1000,100) → (3000,1200) | (1000,100) → (2549,932) | (43,60) → (1592,892) |
| 窗口外左侧 | (800,300) → (1200,500) | (965,300) → (1200,500) | (8,260) → (243,460) |
| 完全在内 | (1200,400) → (1800,700) | 不变 | (243,360) → (843,660) |
| 客户区读不到 | 任意 | 原样返回 | — |
| 客户区过小 | 任意 | 原样返回 | — |
| 换算抛 LockLost | 任意 | 原样返回 | — |
| 未锁窗口 | 任意 | 原样返回 | — |

回滚开关：`fly_sweep.CLIENT_DRAG_GUARD = False`（关掉第 3 层）；第 1、2 层在 `tp_ring6` 内，
`client_click_box()` 读不到客户区时自动退回标定值。

### 八、窗口锁定规格：没改，改成提醒

老板问「窗口锁定 1600X900，要修改的话很麻烦吧？」—— 麻烦的不是代码，是整条链路：`MAP_BOX`、`CLICK`、
`PAN_GAIN=0.627`、`CENTRE_R=200`、缩放档位、模板匹配尺度全是按 1600×900 标定的，改成自适应等于把
定位/传送/扫图全部重新标一遍。所以本轮**一行锁定逻辑都没动**，改成「让用户自己知道要设成 1600×900」：

- `助手界面._game_client_size()`：只读 `EnumWindows` + `GetClientRect`，挑标题含 azurpromilia 的可见窗口，
  返回最大客户区 `(w,h)`；不 lock、不改尺寸、不 import `fly_sweep` 主链（避免互斥与抢键鼠）。
- `助手界面._size_hint_tick()`：2 秒一拍。无窗口 → 灰色「游戏窗口 1600×900（窗口化）」；
  正好 1600×900 → 绿色「游戏客户区 1600×900 ✓」；其它值 → 红色「⚠ 游戏客户区 WxH，非 1600×900，定位/扫图会跑偏」。
- 顶栏常驻一条 `self.size_hint`，定时面板 `_auto_size_lbl` 同步同一文案（定时是无人值守场景，光顶栏看不到）。

### 九、手选启动器兜底

自动搜索覆盖不到的装法一定存在（绿色版、移动硬盘、目录名被改、系统盘只剩 C 盘但游戏在 UNC 路径）。
定时面板新增「选启动器…」按钮 → `_auto_pick_launcher()` → `filedialog` 只收 `.exe` → 写入
`auto_sweep.json` 的 `launcher`，之后 `launcher_path()` 第一优先命中。旁边标签绿色显示
「启动器：<文件名>」，未设置时灰色「启动器：自动搜索」。

### 十、自检与验收

- `py_compile`：`助手界面.pyw`、`auto_sweep.py`、`tp_ring6.py`、`fly_sweep.py` 全通过。
- `check_funcs.py`：全 OK，F441 锚点全部命中。
- `selfcheck.py`：PASS / 0 FAIL，账目同步。
- 本机实测：`launcher_path(refresh=True)` 0.00s 命中 `B:\AzurPromilia bilibili\1.0.2.3\launcher.exe`；
  `_client_guard_pts` 与 `tp_ring6.client_click_box()` 用注入式离线用例验证（见第七节表格）。
- 未做：隔壁机的真机连点验证（那台机器上的 `auto_sweep.py` 是 F434 版，需按 F441 同步后才能复测）。
- 离线复测：`_game_client_size()` 在无游戏窗口时返回 `None`（不抛异常、不动窗口），
  `py_compile` 复跑通过。

### 十一、F441 收尾补丁（同日 03:15）

- **句柄 argtypes**：`_game_client_size()` 里给 `EnumWindows / IsWindowVisible /
  GetWindowTextLengthW / GetWindowTextW / GetClientRect` 显式声明 `argtypes`。
  原来没声明，ctypes 默认按 C `int`（32 位）传 HWND，别的机器上句柄值超过 32 位时
  会**静默截断、量不到窗口**（本机句柄小所以看不出来）—— 正是「换机就不灵」的典型坑，
  按老板「通用、别的 PC 也不出错」要求一并修掉。声明失败时 `except` 放过，退回原行为。
- **台账列位修正**：`FEATURES.md` 的 F441 行最后一列原是关联编号（F344、F389），
  但该表该列语义是「引入时间」，`check_funcs.py` 的「最近做的 6 项」按它排序，
  写关联编号会让 F441 沉底看不到。已改为 `2026-12-25 03:09`，关联信息挪进详情正文，
  现「最近做的 6 项」第一位就是 F441。
- **自动索引重生成**：`feat_index.py --md`（功能清单.md：生效 353 / 合计 391）、
  `feat_index.py --tree --md`（功能关联表.md：功能 391 / 文件 141）均已按最新台账重跑。
- **四连自检**：`py_compile` 0 / `check_funcs.py` OK 353 · MISS 0 / `selfcheck.py`
  PASS 5 · WARN 2 · FAIL 0 / `feat_audit.py` 无新增疑似漏记。


## F442（2026-12-25 11:23）扫图提前收队双病根：主扫失锁空转吃段配额 + 无效补扫被当有效轮次

### 一、老板口径

「2.fls 图才 71% 不到，定时扫描就结束了，但是我设置的是 76%，只有 sysg 才 76%，这个问题也需要你检查下，如果有问题，修复这个版本和公开EXE版本」

### 二、病根①：`mm_scan_run` 里的 `for i in range(legs)` 把失锁空转算成「已飞一段」

真机日志（`fly_sweep_20261225_0541*.log` → `092413.log`）显示：主扫从 05:41 起长期读不到位置，
`mm_scan_run` 每次失锁走 `cur = lose_recover(...)`，仍 None 就 `continue` —— 但 `for i in range(legs)`
的 `i` **照常前进**，等于「没飞也扣一段配额」。结果 400 段配额被 336 次失锁空转吃光，
实际只飞了 64 段，收队日志却只写「红线拉网结束：完成 64 段」，看上去像「计划 64 段飞完了」，
真实情况是「计划 400 段、飞了 64 段、336 次在空转」。闸门拿 `cov_live.json` 一算 71.6% < 76%，
判未达标，进补扫。

### 三、病根②：补扫「跑完了」被当成「补过了」

`助手界面.pyw::_after_gate` 原来只看补扫进程退出码 0，就 `_gate_retry[cur_reg] += 1`。
而 09:24 两轮补扫现场是：起手 `小地图要在已采集过的区域｜内置模板匹配：试 0 帧 / 中 0`，
30 格全部「定位丢失跳过本格」，`成功 0 格 / 失败 0 格` 正常退出 ——
**进程成功了、活没干**。补扫轮次被白吃 2 轮，最后按 71.6% 记缺口切图。
sysg 那几张图定位正常，所以真到 76%，看起来就是「只有 sysg 达标」。

### 四、改法

1. `fly_sweep.py::mm_scan_run` 改 `while True` + 显式 `i`：
   - 失锁空转 `legs += 1` 补偿（不吃段配额）；
   - 连续失锁 ≥ `MM_LOST_ABORT=12` 次，或累计空转 ≥ `MM_LOST_MAX_SKIP=240` 次 → `_early_lost=True`，
     打「⚠ 失锁空转 N 次 → 提前收队：本图没扫完，交由闸门按覆盖率判补扫」后 break；
   - 换道前 `read_pos()` 失败同样补偿（原 `time.sleep(2); continue`）；
   - 收队日志把「计划段数」和「失锁空转次数」分开记账，`_early_lost` 时附「⚠ 因连续失锁提前收队，本图未扫完」。
2. `gap_sweep.py` 自证：`run_plan` 累计 `_plan_total` / `_lost_cells`，结束写 `temp/gap_result_<region>.json`
   （`region/ok/fail/planned/lost_cells/reason/painted_pct/ts`），`reason` = `ok` | `loc_not_ready`（计划>0 且成功 0 且定位丢失≥计划）| `no_progress`；
   补扫起手先确认定位（失锁先 `_recover_lost_pos()` 自救一次，20s 仍无位就把整区格数计入定位丢失并跳过本区）。
3. `助手界面.pyw` 核验：新增 `_gap_watch` / `_gap_futile` / `GAP_FUTILE_MAX=3` / `_gap_result()` / `_kick_gap()`。
   `_after_gate` 在未达标分支前先读上一轮补扫自证：`reason != ok` → **退回**预支的轮次（`_gate_retry -1`）、
   只累加 `_gap_futile`，日志写明「⚠ 上一轮补扫无效：计划 M 格 / 成功 0 格 / 定位丢失 K 格 → 不消耗补扫轮次」；
   连续无效超过 3 次才判「补扫条件不具备（定位硬伤，不是覆盖率不够）」记缺口切下一张；有效补扫照旧记轮次。

### 五、验证

- `py_compile` 三文件 OK。
- `check_funcs.py`：OK 353 / MISS 0，根目录覆盖正常，产品日志里的生效功能都还在。
- 源码版 ↔ 公开 EXE 包三文件 MD5 全等：`fly_sweep.py 02F7974DC4456A4BE8EB70F5E08A69D8`、
  `gap_sweep.py 44AE8331C8F32D8EFFE67F0B7B2F76A5`、`助手界面.pyw B5236C5A8FB96AD5E7710DDD663B661F`
  （EXE 包 `_internal` 内无脚本副本，`exe_entry.py::_dispatch_script` 走包根 `fly_sweep\`，覆盖即生效，无需重打包）。

### 六、未验证 / 边界

真机重跑一轮 fls 定时才能看到「失锁空转补偿 + 无效补扫不吞轮次」的实际效果（本修复只在真失锁/补扫场景触发）。

### 七、备份

- `_backup_20261225_F442_失锁不吞段配额_补扫定位未就绪不吞轮次`（`fly_sweep.py` / `gap_sweep.py` / `助手界面.pyw`）
- `_backup_20261225_F442_EXE包同步前`（EXE 包同步前三文件）

### F442 补充（2026-12-25 12:0x）：公开 EXE 包配置文件复测残留修正

- 现象：包根 `界面配置.json` 仍是复测残留值 `cov_goal=81`，另有 `region=xysg`、`mapf_xy=[1012,83]`、`mapf_wh=[387,443]` 与源码 1600×900 口径不一致；公开版用户首启会直接拿到错误覆盖率目标与错位地图框。
- 处理：备份到 `_backup_20261225_F442_EXE包同步前\EXE包_界面配置.json` 后，把 `cov_goal` 改回 76、`region` 改回 fls、`mapf_xy/mapf_wh` 对齐源码 `[873,83]/[526,534]`；改后源码与包内配置逐键比对无差异。
- 教训：复测改过的界面配置同属"临时复测痕迹"，交付前必须与源码基线逐键比对，不能只看代码文件 MD5。

## F443（2026-12-25）传送失败出口补界面收口 + 修 1920 全屏取帧导致识图失效（含公开版 EXE 包同步）

**老板口径**：「失败了才识图，是 M 大地图就按 M 退出」「解决之前采用 1920 全屏识图导致识别失效的问题」「源码改好后同步公开版 EXE 包」。

### 一、病根①——传送失败出口不认界面就走，人留在大地图/菜单里

`tp_goto.goto()` 的失败出口原来是一句裸 `return None`（tries 用尽后），`fly_sweep._tp_relocate_scan()` 的失败出口同样只有 `return False`。上层拿到失败后的标准动作是「就地扰动等定位」「继续原地拉网」，此时若人还停在大地图或菜单里：

- `F.read_pos()` 恒 None（小地图被大地图/面板盖住），于是不断地扰动、脱困、再失锁；
- 后续每一个按键（WASD / 扰动短推 / 视角拖动）都打在地图或面板上，不会变成人的移动；
- 现场观感就是「这次传送失败了，之后彻底不动了」。

反过来写成「失败就无条件按 M」是更老的坑：M 是地图开关，`tp_goto.py` 722-726 记的就是 2026-12-07 07:14 那次回归——落地时地图本来就是关的（普通传送会自动关图），一按又把刚回到的世界推进地图/菜单，goto 明明返回了 (3530,2104)，场景却停在 menu，AP 报「小地图不可见」的假故障。

### 二、病根②——1920 全屏取帧，识图判据全部失效

`terrain_guard.grab()` 与 `tp_map.map_open_now()` 原来都走 `F._shot(p)`（默认 `client=False`），抓的是**整块 1920×1080 桌面**。游戏窗口只占桌面一块，桌面边距、任务栏、旁边的窗口全被摊进统计里：

- `terrain_guard.metrics()` 的 `vmean / dark45 / sky_top / vtop` 全部偏移 → `in_cave()` 恒判「不在洞里」→ 暗区速逃与 `climb_out()` 脱困整条链形同停摆，人卡在洞里不走。
- `tp_map` 的传送点模板与 `MAP_BOX(110,110,1490,845)` 全是**客户区**尺度，全屏帧里游戏画面被挤偏，图标恒扫不到 → `map_open_now()` 恒返回 False/None。后果两个方向都致命：图其实开着判「已关」，`close_map` 一次 M 都不按，图留在屏幕上（就是那类 40 秒静默）；图其实关着判「开着」，`close_map` 反复按 M 把世界推进地图。

### 三、改法

1. `tp_goto.py` 新增 `settle_after_fail(tag, log=None, hwnd=None)`，口径与成功分支 727-733 **完全一致**：
   - `scene == "bigmap"` → `tp_map.close_map(hwnd)` + `time.sleep(0.6)`
   - `scene == "menu"` → `aa_ui.to_world("%s_tw" % tag, tries=3, log=say)`
   - `scene == "world"` → 一个键都不按
   - 判不出 / None / 异常 → 只打一行日志，一个键都不按
   - 取帧只走 `aa_ui.probe`（内部 `client=True` 客户区帧），**禁止**改用 `tp_map.map_open_now` 或任何全屏取帧入口
   - 幂等：图已关时 `close_map` 前置复核 `map_open_now() is False` 直接返回 True，零按键；世界界面零按键
   接在两个指定出口前：`if name not in st["pts"]:`（预测表里没有该门，人正站在大地图上，配准刚过就发现没这个门）与 `goto()` 主失败出口（tries 用尽）。
2. `fly_sweep.py` 新增 `_tp_fail_settle(tag, log_=None)`（转调 `tp_goto.settle_after_fail`，导入/调用异常只打一行日志不按键），接进 `_tp_relocate_scan()` 的四个指定 `return False`：冷却期扰动失败、跨区前置失败（`_ensure_zone` 失败）、换门用尽（`_gate_tried >= 2` 已停止换门）、函数尾；以及分区传送的两个「继续原地拉网」出口（异常 `return False, None` 与 `if not ok` `return False, None`）。
3. `terrain_guard.grab()`：`F._shot(p, client=True)`；捕获 `F.LockLost` 与其它异常、空帧、解码失败，一律打一行日志后返回 None，**绝不回退全屏帧**。`climb_out()` 的「画面已开阔」判据改为 `m2 is not None and not in_cave(m2)`，取帧判不出不再被当成脱困成功（旧写法 `not in_cave(None)` 恒真，等于人在洞里宣布已出来，下一段继续撞山）。
4. `tp_map.map_open_now()`：`F._shot(_p, client=True)`；捕获 `F.LockLost`、空帧 → 打日志返回 None，**不回退全屏**。调用方 `close_map` / `tp_teleport` 全部用 `is True` / `is False` 严格比对，None 只会落「判不出」分支，不会被当成「已关」或「开着」去误按键。
5. 顺手：`_tp_relocate_scan()` 里 `tp_goto.goto(grp, nm, tries=2, tag="失锁兜底", log=None)` → `log=lg`。原来 `log=None` 让整条失锁兜底链路的配准/锚点/收口日志全静默，事后分不清是「没点到传送按钮」还是「配准没过」。

### 四、验证

- `py_compile`：`tp_goto.py / fly_sweep.py / terrain_guard.py / tp_map.py` 四文件 rc=0。
- `check_funcs.py`：见本轮自检输出（F443 新增 12 个锚点全命中）。
- `feat_index.py --md`：功能清单重新生成。
- `selfcheck.py`：见本轮自检报告。
- 公开版 `_publish\蓝源扫图助手_EXE版_20261224_F434\` 对应源码逐文件 MD5 与源码一致。

### 五、未验证 / 边界

- 本轮**未真机复飞**，失败出口收口的实际效果（失败后界面能否一次收干净）需老板真机验收。
- `tp_map.open_map()` 的 `F._shot(p)` 仍是全屏取帧，调用方很多（`tp_sweep` / `tp_teleport` / `zoom_rank2/3` / `bigmap_check` 等），本轮**未在老板点名范围内**，未动；如需一并改客户区，属于独立改动，需单独评估回归面。
- 未动任何传送判据、目标门选择、`tries` 次数、`TP_SENT` 语义、`_TP_LAND` 记账；未动 `goto()` 675-682 的 `escape_layer` 清场；未在 `for nm in names[:2]` 换门循环内关图。

### 六、备份

改前备份：`_backup_20261225_F443_传送失败出口收口_1920全屏取帧修正\`（`tp_goto.py` / `fly_sweep.py` / `terrain_guard.py` / `tp_map.py` / 四账，共 8 个文件，MD5 已核对一致）。

## F449 · 定时链「能开游戏但点不进游戏」公开版补丁（2026-12-25）

### 一、老板原话

> 1.索引，太绕了，能直接改公开版，我在复制过去测试一下？

### 二、病根（代码已定位，不是推测）

- `auto_sweep.py::_prepare_once()` 首句 `h = find_game_hwnd()`；认不到窗口时走
  `wait_game_window(BOOT_WAIT)`，仍然拿不到就 `return False` —— 后面
  `click_start_journey()`（点「开始旅程」）与 `click_any_until_world()`（点进 3D 世界）
  **一行都不会执行**。所以现象是「游戏开了、就是不点」。
- 隔壁机现场：17:23:08「游戏进程已起来（2s）」→ 17:26:08 超时 → 救场重启 → 17:29:41 再超时；
  而 17:29:28 同一台机器手动扫荡锁到了 `AzurPromilia (hwnd=788966, 客户区 1600x900)`。
  同一时刻、同一台机器，一个入口看得见窗口、另一个看不见 → 病根在「怎么认窗口」，不在「窗口有没有」。

### 三、改动（只动公开版 `fly_sweep\auto_sweep.py`，4 处）

1. 新增 `_game_pids()`：`AzurPromilia.exe` 全部 PID（psutil 优先，退 `tasklist`）。
2. 新增 `_win_probe(pids=None)`：枚举顶层窗口明细（hwnd/pid/标题/类名/可见性/宽高）。
   传 `pids` 时**不看可见性、不看标题**，只看归属进程。
3. 新增 `_pick_game_hwnd()`：按 PID 反查主窗口，面积 ≥400x300、可见优先且面积最大者，
   命中写日志（hwnd/pid/标题/类名/尺寸/可见性）。
4. `find_game_hwnd()`：三级标题匹配全落空后 → 调 `_pick_game_hwnd()` 兜底；
   `EnumWindows` 抛异常也不再直接 `return None`，继续走兜底。
5. `wait_game_window()`：补 `stop_requested()`（F10 立即收手）；每 15s 附打现场三行。
6. `_prepare_once()`：`BOOT_WAIT` 超时且 `game_running()` 仍为真 → 加时
   `BOOT_WAIT_EXTRA=120s` 再等一轮（只加一次，日志明写）。

### 四、自检

- `py_compile`：OK（157890 B）。
- notepad.exe 冒充「进程在、标题不含游戏名」：`_win_probe([pid])` 返回 7 个窗口，
  过尺寸门槛只剩 1 个（`无标题 - 记事本` 1440x879 可见），`IME`/`Default IME`/
  `iFLY_notify_window`/`GDI+ Hook Window` 等 0x0 窗口全部被滤掉 → 兜底不会误选。
- 无游戏进程：`_game_pids()` 返回 `[]`、`find_game_hwnd()` 返回 `None` → 不误抓系统窗口。

### 五、未验证 / 边界

- 隔壁机未真机验证（老板复制过去测）；两种可能都已被覆盖：
  「窗口按标题看不见」→ 兜底直接命中；「窗口真没创建」→ 日志会明写
  「游戏进程 N 个；游戏进程名下窗口 0 个」，下一轮一眼看出要等多久还是别的问题。
- 未动 `mark_fired` 当天记账口径（失败当天仍算跑过）、未动 F403 救场重启次数。
- 源码版 `J:\GAL\蓝色星原助手\fly_sweep\auto_sweep.py` **本轮未同步**，
  待老板隔壁机测通过后再补，避免两边同时改。

### 六、备份

改前备份：`_publish\_archive\F449_bak_20261225_193100\auto_sweep.py`（151383 B）。


## F450 失败不终局：窗口没出来不再判死，也不强杀打断更新（2026-12-25）

### 一、老板口径
- 「失败不终局，可以加上这个，关键还是之前的，为什么我在我自己电脑上能点进入游戏，隔壁就不行，如果月卡画面出来，还能点吗？」

### 二、索引结论（本机 vs 隔壁机）
| 环节 | 本机 02:21（成功） | 隔壁机 17:23/17:26（失败） |
| --- | --- | --- |
| 启动器 | `B:\AzurPromilia bilibili\1.0.2.3\launcher.exe` | `D:\蓝原\AzurPromilia\1.0.2.2\launcher.exe`（注册表命中） |
| 点「启动游戏」 | 成功 | 成功 |
| 游戏进程 | 起（2s） | 起（2s） |
| 游戏窗口 | **8s 就绪，hwnd=4394892** | **180s+120s 都认不到** |
| 后续 | 点「开始旅程」得分 0.879 → 3D 世界 88.9% → 开扫 | 救场 `unknown` → 强杀进程树 → 重启 → 再超时 → 放弃 |

判据：`close_game()` 里 `h0 = find_game_hwnd()` 为空时**也会**打「WM_CLOSE 后 3s 仍未退出」这句文案，
所以 17:26:29 那条日志**不能**当作「窗口存在」的证据（上一轮口径在此纠正）；真实硬证据只有 17:29:28
手动扫荡 3 秒锁到 `AzurPromilia(hwnd=788966, 客户区 1600x900)` —— 窗口存在，但比 300s 更晚。

### 三、病根链
1. 隔壁机版本落后（1.0.2.2 vs 1.0.2.3），点启动后客户端先走更新/校验，主窗口迟迟不出；
2. `wait_game_window(180s)` → 加时 `BOOT_WAIT_EXTRA(120s)` 仍认不到 → `_prepare_once()` `return False`；
3. 救场 `_rescue_probe()` 的抓帧依赖 `_grab_client()`→`find_game_hwnd()`，没窗口就永远 `note="还没抓到画面"`；
4. 等满 `RESCUE_CONFIRM` → 判 `unknown` → `close_game()` 强杀 `AzurPromilia.exe(/T)`；
5. **更新被强杀打断** → 下一轮重新开始 → 又超时又强杀（184s 一轮）→ 两轮用尽 → 17:29:41 放弃；
6. 老板手动点进游戏时没人杀进程，让它慢慢更完 → 窗口出现 → 所以「手动能进、定时不能」。

### 四、改法（公开版 `fly_sweep\auto_sweep.py`，4 处）
1. 常量：`WATCH_MAX = 1800.0`（30 分钟，配置项 `watch_max` 可调）；
2. 新函数 `watch_game_window(sec, logf, every=5.0)`：每 5s `find_game_hwnd()`，
   **只有 `game_running()` 为假才收手**，窗口一出现立即返回 hwnd，每 30s 打一行现场（进程数 / pid / 可见顶层窗口数）；
3. `_prepare_once()`：加时轮也失败、但 `game_running()` 为真 → 转守望，不再 `return False`；
   失败文案改为「%.0fs + 加时 %.0fs + 守望 %.0f 分钟内没等到 %s 窗口」；
4. `_rescue_probe()`：新增第五态 `waiting`（`note=="还没抓到画面"` 且进程还在）；
   救场主循环加 `waiting` 分支 —— 不重启、不强杀，守望窗口，出现就重跑 `_prepare_once()`，
   守满才回落到原 `unknown` 判据。

### 五、月卡画面（老板第二问）
能点。`click_any_until_world()` 已实现（F394/F395/F397）：
- 模板：`assets\monthly-label.png`（「累计订阅剩余」158x25）、`assets\monthly-prompt.png`（「点击任意处领取今日订阅配送」230x23）；
- 阈值 `MONTHLY_THR=0.78`，ROI `(0.18,0.66,0.82,0.99)`，尺度 `0.60~1.20` 共 41 档；
- 认到 → 日志写「月卡/订阅弹层 命中 xx%」+ 点弹层下方空白；没月卡也照点（月卡页本身就是「点击任意处关闭」）；
- 但它排在「认窗口 → 点开始旅程」之后，隔壁机卡在第一关，月卡层根本没执行到。

### 六、验证
- `py_compile`：PASS；
- AST 复核：`watch_game_window` 存在、`_rescue_probe` 含 `waiting`、`_prepare_once` 调用守望、`WATCH_MAX` 就位 → 全 OK；
- 改后文件：164098 B，MD5 `7D181CA7B7A32922798340046AA66248`，2026-12-25 19:46:30。

### 七、备份与回退
- 改前备份：`_publish\_archive\F450_bak_20261225_194546\auto_sweep.py`（157890 B，MD5 `395BD96304A82FDA44D4F9B9CC91CE48`）；
- 回退：把上面这份拷回 `_publish\蓝源扫图助手_EXE版_20261224_F434\fly_sweep\` 覆盖即可。

### 八、交付
- 隔壁机只替换 `fly_sweep\auto_sweep.py` 一个文件；界面 20s 轮询 + 按 mtime 热重载，不用重打包、不用重启助手。

## F451 · 真根因锁定：`EnumWindows` 回调被 `助手界面.pyw` 的 `argtypes` 拒掉，异常静默吞成「没有游戏窗口」（2026-12-25）

### 一、现象（本机复现）
老板 2026-12-25：「我用 `C:\Users\MSN\Downloads\1`，测试，在本机上也是过不了，打开就卡在点击进入游戏界面了，你现在检查bug，然后修好公开版，在复制到这个地址，测试公开版能否进去，进不去你就继续修正」。

测试包 `C:\Users\MSN\Downloads\1\蓝源扫图助手_EXE版_20261224_F434` 实跑两轮（20:12 打 `B:\AzurPromilia bilibili\1.0.2.3\launcher.exe`、17:23 打 `D:\蓝原\AzurPromilia\1.0.2.2\launcher.exe`）表现完全一致：

```
[20:12:34] 定位「启动游戏」按钮 '启动游戏' 中心=(1028,692) 尺寸=260x62
[20:12:37] 游戏进程已起来（2s）
[20:12:37] 等待游戏窗口…0s
[20:13:xx ~ 20:15:33] 等待游戏窗口…16s / 32s / … / 176s
[20:15:37] 现场认不出（还没抓到画面）→ 关闭游戏窗口重启
```

即：**进程起来了、界面也确实停在「点击进入游戏」，但代码坚持认为「游戏窗口不存在」，180s 后进救场并强杀重启**，和隔壁机一模一样 —— 排除了「隔壁机环境特殊」这条支路。

### 二、反证：窗口确实存在，而且外部程序能看见
- 20:15:53 与 20:16:56 两次进程快照，`AzurPromilia` 分别有 `MainWindowHandle=2628592` / `1839706`、`MainWindowTitle=AzurPromilia`；
- 外部独立 64 位 Python 用 `ctypes` + `EnumWindows` 同口径枚举：命中可见顶层窗口 `cls=UnityWndClass`、尺寸 1616x939，按标题原文 / 小写 / 包含三种匹配全中，句柄均 `<2^31`；
- 本 Python、`AzurPromilia.exe`、`launcher.exe`、`蓝源扫图助手.exe` 完整性级别同为 `High (0x3000)`，`蓝源扫图助手.exe` 与 `_internal\python311.dll` 均为 64 位 —— **排除 UIPI 拦截与位数错配**；
- 结论：不是「窗口没出来」，是 **EXE 进程内 `find_game_hwnd()` 自己看不见**。

### 三、埋点取证（F451 诊断）
在测试包 `find_game_hwnd()` 内加 `_DIAG_LEFT=[8]` 前 8 次打印，记录枚举总数 / 可见数 / 有标题数 / 异常 / 标题含 `azur` 的窗口，并给 `EnumWindows` 回调套逐窗口 `try/except`。取到真错：

```
[20:24:12] 【F451诊断】ret=None 枚举=0 可见=0 有标题=0
           异常=ArgumentError('argument 1: TypeError: expected WinFunctionType instance instead of WinFunctionType')
           azur标题=[]
```

`EnumWindows` 一次都没跑起来 → 回调 0 次 → `exact, loose` 保持空 → `find_game_hwnd()` 返回 None。原代码外面套的 `try/except` 把 `ArgumentError` 静默吞了，**日志里只留下「等待游戏窗口」，一点痕迹都没有**。

### 四、根因
`助手界面.pyw:1452`（F441 段）在量窗口尺寸时执行了：

```python
u.EnumWindows.argtypes = [type(cb), wt.LPARAM]
u.IsWindowVisible.argtypes = [wt.HWND]
u.GetWindowTextLengthW.argtypes = [wt.HWND]
u.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
u.GetClientRect.argtypes = [ctypes.POINTER(wt.RECT)]
```

`ctypes.windll.user32` 是**进程级单例**，这行等于把全进程的 `EnumWindows` 回调类型**永久锁死**成界面自己那份 `WINFUNCTYPE(c_bool, wt.HWND, wt.LPARAM)`。而 `auto_sweep.py` 造回调用的是 `WINFUNCTYPE(c_bool, c_void_p, c_void_p)` —— 两个类在 ctypes 眼里是不同类型（`type(cb_ui) is type(cb_sweep)` → `False`），传进去直接被参数检查拒掉。

**为什么只有 `auto_sweep` 中招**：实测确认 ctypes 对**同参数**的 `WINFUNCTYPE(...)` 有缓存（`WINFUNCTYPE(c_bool, wt.HWND, wt.LPARAM) is WINFUNCTYPE(c_bool, wt.HWND, wt.LPARAM)` → `True`）。`fly_sweep.py`、`capture.py`、`wgrab.py`、`win_lock.py`、`sparkle_watch.py`、`input_rights.py` 用的都是 `wt.HWND` 版本，与界面同型，**不受影响**；唯独 `auto_sweep.py` 三处用了 `c_void_p` 版本，全军覆没。这解释了「主链手动扫荡正常、只有定时链认不到窗口」的怪现象，也解释了「F441 之前一切正常」—— F441 是 12-25 当天加的。

### 五、改法（只动公开版 `fly_sweep\auto_sweep.py`，3 处替换 + 1 个新函数）
1. 新增 `_iter_top_windows()`：用 `GetTopWindow + GetWindow(h, GW_HWNDNEXT=2)` **链表遍历**顶层窗口，逐个 `yield`，上限 8000 个句柄防自环。**没有回调、不碰 `EnumWindows.argtypes`，结构上不可能再被这类污染打穿**；
2. `_iter_top_windows()` 内显式声明 `GetTopWindow` / `GetWindow` 的 `argtypes`+`restype` 为 `c_void_p` —— **保留 F441 防 64 位句柄按 C int 截断的初衷**（`c_void_p` 是全局唯一类型，谁覆盖都不冲突）；
3. `_win_probe()`（F449 的按进程反查）、`find_game_hwnd()`（三级标题匹配）、`close_launcher_proc()`（关启动器窗口）三处 `u.EnumWindows(cb, 0)` 全部改走 `_iter_top_windows()`；`find_game_hwnd()` 里那句 `except Exception: exact, loose = [], []` 一并删掉（不再有整体 try 包住枚举）。

### 六、验收（真机实跑，测试包 `C:\Users\MSN\Downloads\1\蓝源扫图助手_EXE版_20261224_F434`）
**① 换入当轮（旧代码已空等 170s，热重载后立刻命中）**
```
[20:28:21] 等待游戏窗口…160s
[20:28:31] 游戏窗口已就绪（170s，hwnd=989790）
[20:28:43] 第 1 次点击「开始旅程」屏幕坐标 (959,898)，得分 0.860
[20:29:13] 3D 世界就绪：OK / 3D 世界已就绪（小地图圆环命中 94.4% / 对比 27.8）
[20:29:15] 当天台账：已记录「2026-12-25 进入游戏成功」
```
**② 干净整轮（定时正常触发，从零开始）**
```
[20:30:49] === 定时扫图：准备游戏 ===
[20:30:52] 已派发点击「启动游戏」
[20:30:54] 游戏进程已起来（2s）
[20:30:54] 等待游戏窗口…0s
[20:30:54]   └ 游戏进程 1 个（pid=66152）；当前可见顶层窗口 36 个：… | '蓝源扫图助手' 1416x1039
[20:30:54]   └ 游戏进程名下窗口 0 个：-          ← F449 现场两行已正常打印（此前被同一异常废掉）
[20:31:02] 游戏窗口已就绪（8s，hwnd=858706）    ← 修复前这里要空等 180s 然后超时
[20:31:12] 游戏加载中（帧均值 7.5，已等 2s），继续等登录页
[20:31:42] 第 1 次点击「开始旅程」屏幕坐标 (960,898)，得分 0.879
[20:32:10] 已识别到 3D 世界界面（小地图圆环命中 91.7% / 对比 29.6），无需点击
[20:32:10] 3D 世界就绪：OK / 3D 世界已就绪
[20:32:12] 当天台账：已记录「2026-12-25 进入游戏成功」
```
**认窗耗时：180s 超时 → 8 秒**；点「启动游戏」→ 3D 世界就绪全程 1 分 23 秒，无卡壳、无救场强杀。

**③ 静态检查**：`py_compile` PASS；改后文件 167045 B，MD5 `2600E2EFD0C7A6B9A7BC52886C4CA9BE`，2026-12-25 20:28:15；全文件已无 `EnumWindows` 调用（仅注释引用）。

### 七、备份与回退
- 测试包原版（F434 + 当时诊断代码）：`_publish\_archive\F451_bak_20261225_2028\auto_sweep_F434+诊断.py`；
- 回退到 F450：从 `_publish\_archive\F450_bak_20261225_194546\auto_sweep.py`（F449 版，157890 B）起，按 FEATURES.md 的 F450 行描述重新贴四处改动；或直接拷 `_publish\_archive\F449_bak_20261225_193100\auto_sweep.py` 回 F449 基线。

### 八、交付与遗留
- 交付：只替换 `fly_sweep\auto_sweep.py` 一个文件；界面 20s 轮询 + 按 mtime 热重载，不用重打包、不用重启助手。**公开版与 `C:\Users\MSN\Downloads\1` 测试包已同步，MD5 一致**。
- 遗留（不在本补丁范围，建议下个补丁处理）：`助手界面.pyw:1452` 那处仍把全进程 `EnumWindows.argtypes` 锁死成自己的回调类型。只要哪个模块用非 `(wt.HWND, wt.LPARAM)` 的参数造回调，就会同样静默失败。建议要么「用完即还原 `argtypes`」，要么全项目统一走 `_iter_top_windows()` 式链表遍历。



---

## F452 定时链 F10 对齐一键扫荡（只停进度不关游戏）+ 停止不弹模态框 + 放弃异常落盘

> 触发：老板 2026-12-25 「1.索引，窗口我没关，你自己看，修复」。
> 前置确认（同日上一轮）：「定时的 F10 按了效果要和一件扫荡的 F10 一样，停止进度就成」。

### 一、现场取证（读残留窗口，非猜测）
桌面残留框逐个枚举子控件文本：

| hwnd | 标题 | 进程 | 控件原文 |
| --- | --- | --- | --- |
| 531088 | 定时扫图未开跑 | 蓝源扫图助手.exe | `准备游戏异常：NameError("name '_DIAG_LEFT' is not defined")` / 详见 fly_sweep\temp\auto_sweep.log |
| 1514042 | 已人工停止（返回码 3） | 蓝源扫图助手.exe | 已按 F10 / 停止按钮人工叫停，本轮直接收队。★ 定时轮次：已经在自动关闭游戏，不用等这个窗点确定。 |
| 6360608 | Windows Script Host | wscript.exe | 我方 20:39 发的 F451 完成弹窗，已终止 |

`_DIAG_LEFT` 检索结论：仅存在于 `_publish\_archive\F451_bak_20261225_2028\auto_sweep_F434+诊断.py:677`；源码版 / 公开版 / 测试包 `auto_sweep.py` 全部零命中 → **F451 诊断临时版的旧框，不是现网 bug**。
同时暴露真缺陷：该 `NameError` 在 `fly_sweep\temp`、`output` 全目录 `*.log`/`*.txt` 中 **grep 零命中** —— 放弃时只弹框不落盘，事后无证可查。

### 二、三处改动（`助手界面.pyw`，三份同源同改）
1. `_finish()` 新增 `elif _user_stop:` 出口（原 3127 行 `else` 之前）：
   `_auto_close_kicked` 保持 False、`_auto_state("已人工停止（游戏保留）")`、**不启动 `_auto_close_worker()`**。
2. `_finish()` 尾部 `messagebox.showinfo("已人工停止（返回码 %s）")` → 改为 `self._w("# 定时链：已人工停止收队（返回码 %s），不弹窗")`。
3. `_auto_abort()` 增加 `_auto_mod().log("定时扫图放弃：%s" % msg)`，异常原文同步写入 `fly_sweep\temp\auto_sweep.log`。

### 三、不动的东西
- 正常扫完（code=0）仍自动关游戏；
- 失败重扫 `_auto_restart_worker()`（`close_game(close_launcher=False)`）不变；
- `_auto_closed()` 的「游戏没关掉」警告只在 `_auto_close_kicked=True` 触发，人工停止不会误报；
- `auto_sweep.py` 本轮零改动（F451 版保持）。

### 四、验收
- `py_compile` 三份全 PASS；
- 结构核对：`elif _user_stop` 分支内无 `_auto_close_worker`，`else` 分支保留；
- 源码版 vs 公开版 diff = F444 `keep_days` 3/1（3 行），无 F452 差异；
- 公开版 vs `C:\Users\MSN\Downloads\1` 测试包 **字节一致**（MD5 `d90680ae7d53a5a3f4540fa63128e6d8`）。

### 五、回退
`_publish\_archive\F452_bak_20261225_205215\助手界面_源码.pyw` / `助手界面_公开版.pyw` / `助手界面_测试包.pyw`。

## F453 源码版补 F451 同因修复 + 定时扫荡期间「停止」按钮不灰、与 F10 完全等效（2026-12-25）

老板原话：「1.索引，我打开源码版本，也是这问题，启动游戏了，提示正在拉启游戏，是不是和公开版同一个问题？ 还有一点，停止按钮不应该灰色的，在定时扫荡后，停止按钮和F10应该 同样发挥作用，能让我停止定时扫荡，而不退出。」

### 一、病根确认：源码版与公开版同因（不是两个 bug）

`助手界面.pyw` 的 F441 窗口尺寸量测段为了防「64 位句柄按 C int 传被截断」执行了：

```python
u.EnumWindows.argtypes = [type(cb), wt.LPARAM]      # cb 是界面自己的 WINFUNCTYPE(c_bool, HWND, LPARAM)
```

`ctypes.windll.user32` 是**进程级单例**，这行一执行就全进程永久生效。
`fly_sweep\auto_sweep.py` 用的是 `WINFUNCTYPE(c_bool, c_void_p, c_void_p)`，类型对不上，`u.EnumWindows(cb, 0)` 直接抛
`ArgumentError: expected WinFunctionType instance instead of WinFunctionType`，再被原代码 `except Exception: return None` 静默吞成「没有窗口」。
`prepare_game()` 的认窗循环于是一路等到超时，界面状态行永远停在「正在拉起游戏…」。

F451 把 `_publish` 与 `C:\Users\MSN\Downloads\1` 里的 `auto_sweep.py` 换成了 `_iter_top_windows()`，
**源码版这份没同步**，所以源码版必然复现。三份差异实测：源码版 `u.EnumWindows(` 2 处、公开版/测试包 0 处。

### 二、改动

**`fly_sweep\auto_sweep.py`（源码版，补 F451 口径）**
- 新增 `_iter_top_windows()`：`GetTopWindow(0)` 起、`GetWindow(h, GW_HWNDNEXT=2)` 沿 Z 序链表 next，最多 8000 次防自环，
  显式声明 `GetTopWindow/GetWindow` 的 `argtypes`+`restype`（句柄防截断）。纯句柄 API，无回调，从根上绕开 argtypes 兼容问题。
- `find_game_hwnd()`：删掉 `WINFUNCTYPE` 回调 + `u.EnumWindows`，改 `for h in _iter_top_windows()`，逐窗口 `IsWindowVisible`/`GetWindowTextW`，
  匹配口径不变（完全相等 → 去空白小写相等 → 包含）。
- `close_launcher_proc()`：同样改 `_iter_top_windows()`，收「蓝色星原」可见窗口后 `PostMessageW(WM_CLOSE)`，外部等待逻辑不变。

**`助手界面.pyw`（源码版 → 公开版 → 测试包，三份同一份内容）**
- `_game_client_size()`：argtypes **先存档后还原**。存档 5 个函数（`EnumWindows/IsWindowVisible/GetWindowTextLengthW/GetWindowTextW/GetClientRect`）的
  `argtypes`+`restype`，设完在 `finally` 里逐个还原（原值为 `None` 就还原 `None`）。`u.EnumWindows(cb, 0)` 移进 `try`。
- `_auto_fire()`：触发即 `btn_run.disabled` + `btn_stop.normal`，准备期不再灰按钮。
- `stop()`：`_auto_busy` 分支补 `self._auto_stop_hit = True`，按钮停止与 F10 走同一条静默收队路径。
- `_auto_abort()`：放弃时还原 `btn_run.normal` / `btn_stop.disabled`；静默分支日志改「本次是人工停止（界面停止 / F10），不弹窗」。
- `_auto_worker()` / `_auto_restart_worker()`：文案从「已按 F10 停止」统一为「已人工停止（界面停止 / F10）」。

**`fly_sweep\check_funcs.py`（自检工具修正）**
- 锚点文件解析加根目录兜底：`join(BASE, fname)` 不存在时回 `join(ROOT, fname)` 再找一次（同名仍以 `fly_sweep` 为准）。
  此前 `助手界面.pyw::xxx` 这类根目录锚点一律被判 `[MISS] 文件不存在`，F452 那条一直假红。

### 三、不动的东西
- 扫图主链 `fly_sweep.py` 零改动；`auto_sweep.py` 的准备/认窗/点击/救场逻辑（除窗口枚举方式）零改动；
- F452 的三条口径（人工停止不关游戏、人工停止不弹模态框、放弃必落盘）保持；
- 公开版/测试包 `auto_sweep.py` 本就已是 F451 版，本轮未动（MD5 仍 `2600E2EFD0C7A6B9A7BC52886C4CA9BE`）；
- F444 `keep_days` 差异保持：源码版 3 天、公开版/测试包 1 天。

### 四、验收
- `py_compile` 三份界面 + 源码版 `auto_sweep.py` 全 PASS（exit=0）；
- 三份 `auto_sweep.py`：`u.EnumWindows(` 调用 **0**、`def _iter_top_windows` **1**；
- 三份界面：F453 标记各 7 处、`argtypes/restype 先存档` 各 1 处；
- 源码版界面 vs 公开版 diff = F444 `keep_days` 3/1（3 行），无其它残差；
- 公开版 == `C:\Users\MSN\Downloads\1` 测试包 **字节一致**（MD5 `55B1372B10AE108B18E2277B966C03B8`）；
- `check_funcs.py`：`结果：OK 358 / MISS 0`（exit=0）；`feat_audit.py` exit=0。

### 五、回退
`_publish\_archive\F453_bak_20261225_211413\`：`源码_助手界面.pyw`、`源码_auto_sweep.py`、`公开_助手界面.pyw`、`公开_auto_sweep.py`、
`测试_助手界面.pyw`、`测试_auto_sweep.py`（原件备份，MD5 已在备份时打印）。

## F454 源码版 auto_sweep.py 用公开版整体覆盖：终结 289 行分叉（2026-12-25）

- **老板原话**：「1.索引，覆盖」——即按既有流程（先索引/备份 → 覆盖 → 四账同步 → 自检通过 → 弹窗）执行。
- **覆盖前索引结论**：`源码版` 157289 B / MD5 `39DAFFD76D80012A51474089CDE3C154`（F453 版）↔ `公开版` 167045 B / MD5 `2600E2EFD0C7A6B9A7BC52886C4CA9BE`（F451 版）。公开版独有 265 行 = F441 通用启动器搜索 + F449 窗口加时 + F450 30 分钟守望；源码版独有 24 行 = 硬编码 `J:\GAL\AzurAssistant\settings.json` + F453 注释措辞，无功能价值。
- **安全核查（覆盖前）**：全项目无任何 `import auto_sweep` / `from auto_sweep`（界面用 `importlib.reload` 动态加载）；界面消费的 `load_cfg` / `request_stop` 公开版均具备；公开版已实现 `launcher_path()` 与 `auto_sweep.json` 的 `launcher` 键，F441「手选启动器」不受影响。
- **备份**：`_publish\_archive\F454_bak_20261225_213500\源码_auto_sweep_F453版.py`（MD5 `39DAFFD76D80012A51474089CDE3C154`）。
- **改动**：`Copy-Item 公开版 -> fly_sweep\auto_sweep.py`。**界面零改动**（三份 `助手界面.pyw` 不动，源码版 `keep_days`=3 口径不变），EXE 无需重打。
- **覆盖后校验**：
  - 源码 vs 公开 `Compare-Object` → **0 行差异**；
  - 三份 `auto_sweep.py` 全部 167045 B / MD5 `2600E2EFD0C7A6B9A7BC52886C4CA9BE`；
  - `py_compile` **PASS**；
  - `u.EnumWindows(` 残留 **0**、`_iter_top_windows` **7** 处；
  - 硬编码 `J:\GAL\AzurAssistant` 仅剩 1 处注释（说明素材已复制进项目 assets，不引用外部路径）；
  - `check_funcs.py` → `OK 359 / MISS 0`，「根目录覆盖」正常；
  - `feat_audit.py` 无新增漏记项。
- **生效**：F389 按 mtime 热重载会让模块级常量 `WATCH_MAX`/`BOOT_WAIT_EXTRA` 一并重算；另重启源码版界面清掉运行期残留。
- **回退**：把 `F454_bak_20261225_213500\源码_auto_sweep_F453版.py` 复制回 `fly_sweep\auto_sweep.py` 即可。

## F455 公开版 UI 裁剪：四个页签下线 + 标题栏 v1.01（2026-12-26）

### 一、老板原话
- 「从公开版 UI 中删除不需要的模组开关、台账、脚本区分、开发备忘」（全局要求原文：删「模组开关、台账、脚本区分、开发备忘」）；
- 版本号定为 `1.01`，公开版标题栏显示 `v1.01`。

### 二、裁前索引（`_publish\蓝源扫图助手_EXE版_20261224_F434\助手界面.pyw`）
- 336347 B / 6114 行 / UTF-8 无 BOM / LF；
- 页签共 6 个：`运行`(1239) / `模组开关`(3573) / `运行数据`(3803) / `功能台账`(5553) / `脚本分区`(5601) / `开发备忘`(5767)；
- 页签回调 2 条：`_map_on_tab`(1431)、`_dev_on_tab`(1433，`add="+"` 追加)；
- 标题：第 1160 行 `self.root.title("蓝源扫图助手")`；精确标题引用 2 处（`FindWindowW(None, "蓝源扫图助手")` @5973 置前、@6019 单实例）；
- 改前备份：`_backup_20261226_F455_公开版UI裁剪\助手界面.pyw`（336347 B）。

### 三、改动（只动公开版这一份文件）
1. **四块页签方法整体删除**（共 279 行）：`_build_tab_switch`/`_switch_row`（3570–3638）、`_build_tab_feat`/`fill_feat`（5550–5597）、`_build_tab_scripts`/`_make_tree`/`_open_script`（5598–5657）、`_dev_files`/`_build_tab_dev`/`_dev_reload`/`_dev_open`/`_dev_on_tab`（5730–5831）；
2. **`_build()` 构建区**：4 次页签构建调用删除，只留 `self._build_tab_log()`（运行数据）+ `self._panel_status()`；
3. **页签回调**：`self.nb.bind("<<NotebookTabChanged>>", self._dev_on_tab, add="+")` 删除，保留 `_map_on_tab`；`self.dev_tab` 不再赋值；
4. **标题栏版本号**：新增 `APP_TITLE = "蓝源扫图助手 v1.01"`、`APP_TITLE_PREFIX = "蓝源扫图助手"`，`self.root.title(APP_TITLE)`；
5. **单实例/置前兼容**：新增 `_find_app_window()`（`EnumWindows` + 标题前缀匹配），替换两处 `FindWindowW(None, "蓝源扫图助手")` 精确匹配 —— 否则加版本号会让「只留一个面板」失效；
6. 三处历史注释同步（提及已删方法名的注释改为「开发者版模组开关页的成熟范式」等表述），并在删除处各留一行 `★ F455` 说明，便于以后回查为什么这里少一块。

### 四、验收
- `py_compile` PASS（`doraise=True`，输出 `py_compile OK`）；
- 裁剪后 **324465 B / 5883 行**；`self.nb.add(` 全文件仅 **2 处**（1245 `运行`、3740 `运行数据`）；
- `dev_tab` 命中 **0**；`_dev_on_tab` 仅剩注释说明，无调用；
- **真起窗探针**（建 `tk.Tk()` + 实例化 `App` + `update()` 三轮，不进 mainloop、不点任何按钮、不碰键鼠）：`title = "蓝源扫图助手 v1.01"`、`tabs = ["运行", "运行数据"]`、`n_tabs = 2`；`hasattr(app, "_dev_on_tab"/"dev_tab"/"tv_feat"/"tv_keep"/"dev_txt")` 全部 `False`；`nb.select() == app.run_tab` 为 `True`；
- `check_funcs.py`：`结果：OK 361 / MISS 0`（exit=0）；`feat_audit.py`：exit=0，无新增「疑似漏记」。

### 五、回退
`_backup_20261226_F455_公开版UI裁剪\助手界面.pyw`：裁前原件（336347 B / 6114 行），复制回 `_publish\蓝源扫图助手_EXE版_20261224_F434\` 即可。
源码版 `J:\GAL\蓝色星原助手\助手界面.pyw` **本轮零改动**（开发者视图，四页签保留）。

### 六、配套发布（v1.01 · 2026-12-26）

**1. README 两份全量重写**（GitHub staging `fly_s\output\gh_lanyuan-sweep\README.md` 13647 B；包内 `_publish\…\README.md` 10776 B），新增老板点名的四块内容：
- **开发初衷**：闪光奇波每天凌晨 4:00 刷新、位置随机，手工找一趟就是几十分钟贴地飞行 —— 写这工具就是为了把这件苦活从人手里拿走，别把时间耗在锄大地上；
- **两种用法**：①自己开游戏 → 默认全图扫描 → 点「开始」→ 自动扫完一张飞下一张，直到扫完所有地图 → 闪光大致位置标在 UI 地图上；②点蓝色「定时一键扫荡」设好时间 → 到点自动开游戏、一键扫图、扫完自动退出 → 次日起来看 UI 地图上的闪光标记；
- **覆盖率说明**：闸门「红线内覆盖率 ≥」默认 70（`cov_goal`，F254），**调到 70% 以上为补边角会把每张图路线拉长，扫荡总耗时显著增加**，建议保持 70；
- **打赏引导**：界面「打赏支持」按钮 / `https://ifdian.net/a/momokey`，写明永久免费、不做「打赏换功能」。
- 另：版本口径统一为 **v1.01 · 2026-12-26**；界面说明段改为「公开版只保留 运行 / 运行数据 两页」。

**2. 第三方代码说明（老板问「要不要加」→ 加，而且是必须加）**
判定依据（代码实证 + 本地/远端许可核对）：

| 来源 | 本项目用到的部分 | 许可 | 结论 |
| --- | --- | --- | --- |
| AzurAssistant（o柴v柴o、jinitaimei-114514） | `aa_ui.py` 界面状态识别模板资产与判据；`auto_sweep.py`「开始旅程」按钮模板 + 1920×1080 坐标参考 | **GPL-3.0-only** | 衍生部分受 GPL 约束，对外分发须开源 |
| APbetterMap（KaCarl19） | `align_shot.py` ORB 底图配准思路；`apm_clear_sweep.py` 清理流程（外部进程接口已停用） | **未附许可证**，README 声明禁止商用 | 仅个人学习使用，禁止商用 |

做法：README 增设「致谢与第三方代码」章，逐项列出处、许可、义务；许可证章改为「自有代码 MIT + 第三方衍生部分 GPL-3.0-only」，并提示**整包对外分发须按 GPL-3.0 开源**（仅自用不受影响）。

**3. 重新打包 + GitHub 发布**
- `助手界面.pyw`（324465 B）已同步到 GitHub staging 仓库；
- 新 zip：`J:\GAL\蓝色星原助手\fly_s\output\AzurPromilia-AutoScript_EXE_v1.01.zip`，**245.4 MB / 3555 文件 / 3697 entries**，`testzip` 通过；内层根目录 `蓝源扫图助手_v1.01\`；**排除 `temp\`、`__pycache__\`、`*.pyc`**（旧包带进的运行痕迹本轮清掉），文件名 UTF-8 编码（旧包是 GBK 乱码）；
- 远端 `main` 提交 `eea7f97`（README + 助手界面.pyw 两文件）；
- Release：tag **v1.01**、id `497505980`、资产 `AzurPromilia-AutoScript_EXE_v1.01.zip` id `941581352` / 257362403 B / state=uploaded，
  直链 `https://github.com/cgmomokey/AzurPromilia-AutoScript/releases/download/v1.01/AzurPromilia-AutoScript_EXE_v1.01.zip`。

**4. 回退**：两份 README 原件在 `_backup_20261226_F455_公开版UI裁剪\README_github_原文.md`、`README_publish_原文.md`；zip 可由上文目录按同参数重打；Release 在 GitHub 网页删除 v1.01 即可。

---

## F456 · README 中文文案第二轮优化 + 第三方代码说明定为必置项（2026-12-26 00:50）

老板原话：「1.索引，我说的那段软件介绍，用法，语法，措辞你优化下。」「二、第三方代码：必须加，不是可选。那就加，我的助手开源的，无商用。」「https://github.com/xeKapw/AzurPromilia-AutoPilot，瞅瞅，评估下，好像比我的要好。已经有类似产品了」

### 1. 改了什么文件

| 文件 | 改前 | 改后 |
| --- | --- | --- |
| `fly_s\output\gh_lanyuan-sweep\README.md`（GitHub） | 13647 B / 227 行 | **12833 B** |
| `_publish\蓝源扫图助手_EXE版_20261224_F434\README.md`（包内） | 10776 B / 180 行 | **11079 B** |

改前原件：`_backup_20261226_F456_README文案优化\README_github_原文.md`、`README_publish_原文.md`。

### 2. 文案层面（介绍 / 用法 / 语法 / 措辞）

**结构**
- 首屏由「标题 + 两段散文」改为「标题 + 一句话定义 + 三行问答表（这是什么 / 要准备什么 / 怎么用）+ 下载入口」。
- 章节重排：为什么写 → 两种用法 → 覆盖率闸门 → 能做什么（表格化）→ 环境与权限 → 已知限制 → 源码 → 目录 → 界面 → 开发者版 → 支持作者 → 致谢 → 许可。
- 「四、能做什么」由 6 行列表改为 2 列表格（功能 / 说明）。

**语法与措辞（逐条）**
| 原文 | 改后 | 原因 |
| --- | --- | --- |
| 蓝色星原旅谣 的本地视觉扫图/定位辅助工具 | 《蓝色星原：旅谣》的本地视觉自动扫图助手 | 书名号缺失、多余空格、缺主语 |
| 扫图很慢，人不该陪着熬 | 一轮全图扫荡耗时很长，没必要人守着 | 口语化、语义松散 |
| 用法一：自己开着游戏，点一下「开始」，全图一键扫荡 | 用法一：自己开着游戏，点一次「开始」 | 标题过长、与正文重复 |
| 用法二：定时一键扫荡（挂着睡觉，早上看地图） | 用法二：定好时间，挂着睡 | 同上 |
| 每张图扫完自动飞进下一张 | 一张地图扫完自动飞向下一张 | 「图」歧义（截图 / 地图） |
| 1920x1080 / 1600×900 | 统一 `1920×1080`、`1600×900`、`1280×720` | 乘号混用 |
| 锄大地（首次出现无解释） | 玩家把这件事叫「锄大地」 | 术语需落背景 |
| 地图涂黄（首次出现无定义） | 把已扫区域涂成黄色（下文称「涂黄」） | 生造术语需定义 |
| 本项目 / 本包 / 本助手混用 | 统一为「本工具」「助手」 | 主语不一致 |

**去重**
- 覆盖率：原「三、关于覆盖率」+「九、已知限制」各讲一遍 → 只在第三节讲，限制章一句引用。
- 打赏地址：原 4 处（首屏表格 / 支持作者 / 目录结构 `界面配置.json（含打赏地址）`）→ 收到 2 处。
- 包内版「解压双击即可，不需要 pip」原与表格重复两遍 → 合并进「五、首次使用与运行环境」。

### 3. 第三方代码说明（老板口径：必须加 / 开源 / 非商用）

保留两节，语气由「致谢」压实为「致谢 + 义务」：
- **AzurAssistant（GPL-3.0-only）**：`aa_ui.py` 界面状态识别模板与判据、`auto_sweep.py`「开始旅程」按钮模板与 1920×1080 坐标参考；补一句「再分发本工具（无论是否修改）时，整体需按 GPL-3.0 提供源码，并保留原作者署名与许可」。
- **APbetterMap（未附许可证）**：`align_shot.py` ORB 配准思路、`apm_clear_sweep.py` 清理流程；明确「对 APbetterMap 进程的接口调用现已全部停用，地图已内置在 `fly_sweep/mapcore/`」；补「互动地图素材版权归第三方」。

**老板「开源、无商用」如何落地（两句，不混写）**
- 作者侧：永久免费、无收费档位、不做「打赏换功能」。
- 用户侧：仅限个人学习与单机游戏辅助，禁止商业用途（出处是 APbetterMap 素材授权，不是自己额外加的限制）。
- 许可章：自有代码 MIT + AzurAssistant 衍生部分 GPL-3.0-only + 个人非商业使用范围。

### 4. 同步与验收

- `github.com:443` 仍不通，走 REST API 单文件 PUT：`GET /contents/README.md` 取到旧 blob `4a93e2c7b62071747be21ee84ca715bc14ef146f` → `PUT` 成功，新 commit **`b4463b95713b8fb552b2770421848d84a5fbf799`**，新 blob `baf9f6df862bce93fa6d90a20fb33d97169ca69e`，size 12833。
- 关键口径命中核对（GitHub / 包内）：`锄大地` 3/3、`凌晨 4` 2/2、`定时一键扫荡` 3/3、`70%` 2/2、`GPL-3.0` 5/4、`APbetterMap` 4/4、`ifdian.net/a/momokey` 1/2；禁用表述 `不需要管理员` **0/0**（权限仍写「与游戏保持一致，二选一」）。

### 5. 未做（明确留白）

- Release v1.01 资产内的旧 README 未重传：245 MB 重传成本高，下次发版随包带上。
- 仓库 `LICENSE` 文件仍是 MIT，未擅自改为 GPL-3.0-only（属覆盖类变更，需老板点头）。**风险提示**：按 GPL 衍生口径，整仓 LICENSE 用 MIT 与第三节说明存在口径不一致，建议下次一并改。
- README 未点名 `AzurPromilia-AutoPilot`（评估结论只进 DEV_NOTES，不导流、不对比）。

---

## F457 · 公开版 EXE 双击起不来：认窗裸前缀误伤资源管理器窗口（2026-12-26 00:57）

老板原话：「1.索引，你的新版本exe不能登陆了。。」

### 1. 现象

双击 `_publish\蓝源扫图助手_EXE版_20261224_F434\蓝源扫图助手.exe`，界面不出现，进程闪退。`temp\ui_single.log` 尾部两条即现场：

```
2026-12-26 00:41:16 [46484] 全局已有可见窗口 hwnd=21105888 → 置前并退出（登记 pid=0 dup=False）
2026-12-26 00:43:07 [38348] 全局已有可见窗口 hwnd=21105888 → 置前并退出（登记 pid=0 dup=False）
```

### 2. 根因（F455 回归）

查 `hwnd=21105888` 真身：类名 `CabinetWClass`、宿主 `explorer.exe`（pid 10676）、标题 `蓝源扫图助手_EXE版_20261224_F434 - 文件资源管理器` —— **是资源管理器窗口，不是助手面板**。

- F455 把标题改成「蓝源扫图助手 v1.01」后，`_find_app_window()` 从 `FindWindowW(None,"蓝源扫图助手")` 精确匹配改成 **裸 `buf.value.startswith(APP_TITLE_PREFIX)`**。
- 资源管理器窗口标题以「蓝源扫图助手」开头 → 裸前缀命中。
- `_single_instance()` 第三道闸「先按标题全局找一遍，有就让位」直接 `_bring(_hw_any)` + `return False`。
- 双击 exe 必然开着该包文件夹 → **只要文件夹窗口在，exe 就永远起不来**。

对照：源码版 `助手界面.pyw`（L5973/L6019）仍是精确匹配、且未改标题，无此 bug。仅公开版 v1.01 受影响。

### 3. 修复

`_find_app_window()` 双校验，任一条不满足即跳过：

| 维度 | 判据 | 作用 |
| --- | --- | --- |
| 标题形态 | `t == APP_TITLE_PREFIX` 或 `t.startswith(APP_TITLE_PREFIX + " ")` | 空格分隔版本号；`蓝源扫图助手_EXE版_…` 为下划线连接，天然排除 |
| 宿主进程 | `_proc_image_name(pid) in ("蓝源扫图助手.exe","python.exe","pythonw.exe")` | 把 explorer.exe / 编辑器等非本程序窗口挡掉 |

新增 `_proc_image_name(pid)`：`OpenProcess(0x1000)` + `QueryFullProcessImageNameW`，取 `basename().lower()`，取不到返回空串（空串不在白名单，按不匹配处理）。

改前原件：`_backup_20261226_F457_EXE认窗误伤资源管理器\助手界面.pyw.bak`（324465 B / MD5 `22A8F68B133831E4DC73C12BB52D6C19`）。

### 4. 验收

- `py_compile` rc=0。
- 离线逻辑比对：新逻辑命中窗口数 **0**；同一 hwnd=21105888 在旧逻辑下 `startswith=True`（复现）。
- 真启动（资源管理器窗口仍在）：pid **28000**，窗口 `hwnd=1123186` 标题 `蓝源扫图助手 v1.01` 类名 `TkTopLevel`，日志 `成为唯一实例（mutex dup=False port_ok=True）`。
- **单实例回归**：再启一次 → `[65952] 全局已有可见窗口 hwnd=1123186 → 置前并退出（登记 pid=28000 dup=True）`，进程仍只有 1 个，保护未被改坏。

### 5. 未做（明确留白）

- `fly_s\output\AzurPromilia-AutoScript_EXE_v1.01.zip` 与 GitHub Release v1.01 资产内仍是**旧** `助手界面.pyw`，同样带此 bug；245 MB 重传成本高，下次发版随包带上。**风险提示**：已从 GitHub 下载 v1.01 的用户会遇到完全相同的「双击没反应」。
- 源码版 `助手界面.pyw` 未改标题、走精确匹配，无此 bug，本轮不动（保持两版分叉最小）。

## F458 · 撤掉 UI 的「游戏客户区/窗口尺寸提醒」（F441 反做）（2026-12-26 01:20）

老板口径：「1.索引，不要这个提醒」。

### 一、索引：这个提醒从哪来、有几个落点

F441（2026-12-25）原话是「窗口锁定 1600X900 改起来麻烦吧？干脆在 UI 里加个窗口尺寸提醒」，落点在**两处**：

| # | 位置 | 控件 | 三态文案 |
| --- | --- | --- | --- |
| 1 | 顶栏 `top` 右侧 | `self.size_hint`（`ttk.Label`, `#888`） | 无窗口「游戏窗口 1600×900（窗口化）」/ 达标「游戏客户区 1600×900 ✓」（`#0a6b2d`）/ 不符「⚠ 游戏客户区 %d×%d，非 1600×900，定位/扫图会跑偏」（`#b00`） |
| 2 | 定时面板 `r5` | `self._auto_size_lbl`（`ttk.Label`, `#666`） | 「检测中…（要求窗口化 1600×900）」/「✓」/「⚠ 当前客户区 %d×%d」 |

两处都由 `_size_hint_tick()` 每 2 秒刷新；该节拍在 `__init__` 里由 `self.root.after(1200, self._size_hint_tick)` 点火，方法体内 `self.root.after(2000, self._size_hint_tick)` 自续期。探测函数是 `_game_client_size()`（`EnumWindows` + `IsWindowVisible` + `GetClientRect`，标题含 `azurpromilia`，取最大面积窗口，argtypes 用完即还原——F453 已加固）。

老板昨天问过的「1920×1198 是什么意思」就是这条提醒的输出：**不是硬编码，是当时实测的客户区**。全文搜 `1198` 无字面量。

### 二、改法

1. 顶栏：`self.size_hint = ttk.Label(...)` + `.pack(...)` 整段删除，改为 `self.size_hint = None`。
2. 定时面板：`self._auto_size_lbl = ttk.Label(...)` + `.pack(...)` 删除，改为 `self._auto_size_lbl = None`；同一行的「启动器：…」标签与「选启动器…」按钮**保留不动**。
3. 节拍：`self.root.after(1200, self._size_hint_tick)` 删除，改成一行注释。
4. **方法体保留**：`_game_client_size()` 与 `_size_hint_tick()` 原样不删，防止任何 `getattr` 式外部引用断裂；`_size_hint_tick` 内 `self.size_hint.configure(...)` 拿到 `None` 会抛 `AttributeError`，被原 `try/except` 吞掉，不会冒泡。

### 三、没动的部分（口径不变）

- 客户区/抓帧 **1600×900** 仍是硬规格，`MAP_BOX`/`CLICK`/`PAN_GAIN`/`CENTRE_R`/缩放档/模板尺度一个没碰。
- F441 的另两项（启动器通用搜索、拖拽 8px 钳制）与「选启动器…」兜底入口，与提醒无关，全部保留。
- `REQUIREMENTS.md` 第 38 条同步作废「必须在界面里给定尺寸告警」这半段，规格部分保留。

### 四、验收

- `py_compile` rc=0 **PASS**。
- 残留引用检索：`size_hint` 只剩 L1230 `= None`、L1537（死代码体内）、3 处注释；`_auto_size_lbl` 只剩 L1077 `= None` 与 L1540 `getattr`；`_size_hint_tick` 已无任何调度入口。

### 五、未做

- 源码版 `助手界面.pyw` 未同步。本轮只改老板指的公开版 `_publish\蓝源扫图助手_EXE版_20261224_F434`；源码版要不要一起撤，等老板发话。

---

## 2026-12-29 13:20 F464：闪光簇合并点改按「闪光下方米数最少」定中心，并把 100m 邻域收敛成一个图标

### 一、老板口径

「1.索引，助手是老任务，都是你在做的，你我只要帮我改掉一点，目前是发现闪光UI就标记到地图上，会一直标记，并且把范围内的合并到一个，现在就是你要修复这个合并的点，合并点为簇内，闪光标记下方米数最少的那个为中心。」
即：范围（100m）内只留一个图标，这个图标的位置取**簇内 UI 米数最小**的那一次观测 —— 米数小＝更精确。

### 二、索引结论（改前先查账）

- `SFM_NOTES.md` §19.2 裁定 B：闪光合并属助手老任务，不是游戏星炬 UI 采集器主题。
- F461 引入 `NEAR_SOLID_M`（`FLY_NEAR_SOLID_M`，默认 60m）与「近距顶替」；F462 试图加严为「新点必须比旧点更近才顶替」，但判据写错键，**从未真正生效**：
  `_gmap.get(_ck_new)` 查的是新点自己的坐标键 → 首次出现必取不到 → 兜底 `999` → 条件恒真。
- 数据层唯一合并点：`sparkle_canvas_points()` 的 `LIVE_MERGE_PX`（327.68px = 100m）。

### 三、根因（实拍，不猜）

| 现场 | 数据 | 旧口径结果 |
|---|---|---|
| 12-29 05:09:49 fls | `(1748,4862)` gap=140.7 顶掉 `(1800,4956)` gap=128.0 | 更远的当了中心 |
| 12-29 05:11:45 fls | `(1792,5138)` gap=144.5 再顶 140.7 | 一路往远走 |
| 12-29 04:45:07 fls | `(3184,2420)` gap=32.1 被 `(3436,2490)` gap=99.7 吃掉 | 近点消失 |
| 12-29 fls 锚点 | 8 个锚点里 6 个 `v=1` 且 gap 分别为 160.8 / 164.5 / 144.5 / 139.6 / 125.5 / 88.0 | 远距却实标 |
| 12-27 重放 | 观测 93 → 顶替 78、更差顶替 15、近点被远点压住 6 | 同病 |

三处硬伤：① F462 判据查错键、恒真；② 60m 图上距离门把正常序列卡死（米数更小但图上 >60m 的点进不来）；③ 命中判据是「首个 ≤100m 的簇」+ 吸附键差异，同一片区域可残留两个锚点。

### 四、改法（只动合并这一处）

1. 簇内基准：命中 100m 内多个簇时，取**米数最小**的那个当基准（缺 `gap_m` 视为最差），不再「首个命中即 $break$」。
2. 顶替判据：只比米数，不比图上距离；严格更小才换中心，同米数保留先到的。
3. 实标级别：锚点是否实标只由**自身 `gap_m ≤ NEAR_SOLID_M`** 决定，与「这一帧有没有顶替」解耦；顶替路径与新增路径统一口径。
4. 邻域收口：新增 `_collapse()`，100m 内反复让米数大的一方让位，属性（`v` / `dd`）按「实标优先 + 字符数取小」继承；入表后收敛一次，函数返回前再对每个中心全局收敛一次 —— 保证「范围内的合并到一个」在结果上恒成立。
5. 未动：`LIVE_MERGE_PX` / `NEAR_SOLID_M` / F405 淡档阈值 / 「发现即标记、持续标记」的行为本身 / `draw_clusters()` 显示层。

### 五、验收（离线重放三天真实现场记录）

方法：拆分 `marks\sparkle_live.jsonl` 为单日临时文件 → patch `embed_map.LIVE_PATH` → 直接调真实 `sparkle_canvas_points()`，逐锚点核对「锚点 gap 是否等于同区 100m 邻域内最小 gap」。

| 日期 | 观测 | 锚点(实标/虚标) | 远距实标(gap>60m 且 v=1) | 锚点非簇内最小 |
|---|---|---|---|---|
| 12-27 | 93 | 57（3 / 54） | 0 | 0 |
| 12-28 | 8 | 57（1 / 56） | 0 | 0 |
| 12-29 | 77 | 52（3 / 49） | 0 | 0 |

- 12-29 关键回归：`(3184,2420)` 32.1 已独立成实标锚点（不再被 99.7 吞）；`(1800,4956)` 128.0 保住中心（不再被 140.7 顶掉）。
- 唯一残留「非最小」是 `(3104,2346)` 150.5 —— 该点 `region=xysg`，与 fls 的 `(3184,2420)` 分属两张地图，本就不该合并。
- `py_compile` rc=0；`check_funcs.py` OK 367 / MISS 0；`selfcheck.py --no-write` PASS 4 / WARN 2 / FAIL 0（记账项已本轮补齐）。
- 备份：`_backup_F464_cluster_min_gap_20261229\embed_map.py`（改前 MD5 `F034D9E66FCBA51B09152D1394B0F049`）。

### 六、F462 处置

`FEATURES.md` F462 状态置「被取代」，F461/F462 中已失效的 `_vmap[_ck_new] = 1` 锚点改为仍存活的 `for _mp in (_vmap, _dmap, _gmap):`；新增 F464 生效行。

---

## 2026-12-30 F465 / F466：闪光命中「关铃」+ 每个标记留两张小图（确认截图 / 小地图截图）+ 地图图标点弹窗看图

### 一、老板口径（原话要点）

1. 「只响铃，不再截图，把铃声关闭了」。
2. 弹窗里的「确认截图」要哪一种 —— 「现在打开的闪光截图里，175×125，这么大就差不多了，或者再大点」；「如果小地图截图大一些，这要和小地图截图差不多大，保持一致性、美观，因为位置可以由坐标和小地图互相二次确认，所以不需要整个大图」。
3. 「源码版的一致保留三天，公开版的一天就行了，但你要验证下，会不会有 BUG」。
4. 「小地图截图要不要带边距和放大？你看着来，合适就行，反正都会删除掉对吧，不用太当心储存量」。

### 二、索引结论（改前先查账）

- 声音出口唯一：`sparkle_judge.beep()`（F269 后 `SPARKLE_ALERT_MODE="audio"`，有 WAV 异步播、无则系统提示音、异常退 `winsound.Beep`）；`sparkle_watch._announce()` 是唯一调用点，`_announce` 自 F161 起本来就只响铃不落截图。
- 现有截图只有判据样本：`sparkle_judge.save_sample()` 落 `marks\sparkle_samples\sp_*.png` + `_x4.png` + `samples.jsonl`；F384 口径下该目录是「只留当天」的判据样本，**不能**当留档图用（会被 04:00 清理、被冷却/tag 口径影响）。
- 落账入口只有两处且都手握当帧图：`sparkle_watch.live_tap()`（3D 视口命中 → `embed_map.live_append`，`v=0`）与 `fly_sweep._mm_flash_merge()`（小地图实标 → `merge_live_candidates` / 无候选直落 `v=1`）。
- 弹窗入口：`助手界面.pyw::_map_popup_sparkle(cluster)`（点击图标 30px 内触发），每行已有「清掉这一片」；`cluster["pts"]` 的 `pid` 即落账时间戳，可用来精确取图。
- 小地图几何有标定：`minimap_bound.geometry(w,h)` → `REF_CX/CY/R=121/102/77 × s`，`s=w/1600`。

### 三、改法

1. **F465 关铃**：`sparkle_judge.py` 新增 `SPARKLE_ALERT_ON=False` 与 `alert_on()`（读 `FLY_SPARKLE_ALERT`，`1` 才开），`beep()` 第一行 `if not alert_on(): return` —— 连兜底蜂鸣也不响，落账与地图标记不受影响。
2. **F466 新模块** `sparkle_shots.py`：`marks/sparkle_shots` 下一次落两图、共用毫秒时间戳 —— 确认截图按 `save_sample` 同口径 `(cx-1.2w, cx+2.8w, cy-1.3h, cy+2.4h)` 裁（原始不足 160×112 等比放大补足），小地图按 `geometry()` 圆心半径 ×1.50 裁方图（=带边距+轻微放大，不按 M、不扰动游戏），两张**统一等比缩放居中贴到 200×200**。
3. **落账只加字段**：`live_append(..., shot=None, mm_shot=None, shot_t=None)` 非空才写（相对 fly_sweep 路径）；`merge_live_candidates(..., shots=...)` 给被合并的旧候选**只补空、不覆盖**。不改落点、不改 `v`/`src` 语义、不参与 F464 合并中心。
4. **看图入口**：`_map_popup_sparkle()` 每行加「看截图」→ `_map_show_shot()` → `embed_map.live_shots_near(x, y, t=pid, radius_m=30, limit=8)`，500×380 并排显示两张图；无图/过期/读不到如实写，多条可「换一条（i/n）」。
5. **保留期**：`keep_days()` 源码 3 天 / `sys.frozen` 公开版 1 天（`FLY_SPARKLE_SHOT_DAYS` 可覆盖）；`game_day_start()` 与 F384 同口径 04:00 翻篇；`_roll_sparkle_shots()` 挂在 `_roll_state()` 日切、同日只跑一次，只处理顶层 `ui_*/mm_*.png`、不递归、目录缺失安全返回、日志 `sparkle_shots_clean.log`。

### 四、验收

| 项 | 结果 |
|---|---|
| `py_compile`（助手界面.pyw / sparkle_shots / sparkle_watch / embed_map / fly_sweep / sparkle_judge） | 全过 |
| `f466_selfcheck.py` | **PASS 39 / FAIL 0** |
| `f466_ui_smoke.py`（中文路径 PIL+ImageTk 加载两张 200×200） | OK |
| 默认静默 / `FLY_SPARKLE_ALERT=1` 可回退 | 通过（唯一声音出口仍是 `beep()`） |
| 两张同尺寸同时间戳 / `det=None` 只出 mm 图 / 无图不写 `shot_t` | 通过 |
| live 三字段不影响 `(x,y,v,src)` 与合并半径 | 通过 |
| `live_shots_near` 精确匹配、远处不冒充、无图不返回 | 通过 |
| 合并补图只填空、不覆盖已有 | 通过 |
| 源码 3 天 / 公开版 1 天（04:00 游戏日口径）、真删过期图、当天保留、重入幂等、不删非图、不递归、目录缺失安全 | 通过 |
| 日切钩子 + 弹窗「看截图」接线 | 通过 |

- 备份：`_backup_F465_static_and_shots_20261230\`（6 个脚本 + 四账原件）。
- 未真机复飞（本轮只做离线验收）；真机首次运行后应能在 `marks\sparkle_shots\` 看到成对 `ui_*/mm_*.png`。

### 五、未动（防止误伤）

`MERGE_RADIUS_PX`(100m) / `MERGE_PX`(48px) / `SOFT_DIST` / `SOFT_TIERS` / `SOFT_MIN_ALPHA` / `NEAR_SOLID_M`(60m) / F405 分档 / `marks\sparkle_samples` 的 F384 清理 / `SAMPLE_COOL`(45s) / 「发现即标记、持续标记」行为 / `clear_cluster` 清片逻辑 / 图标点位置与点击半径。

---


## 2026-12-31 F467

**老板口径（原话）**：「扫图助手UI闪光标记，点开没有截图，你昨天没做好」。

### 一、索引检索（SFM_NOTES §0）

`Select-String -Path SFM_NOTES.md -Pattern "截图|留档|sparkle_shots|F465|F466"` → 命中集中在 SfM / 采集器（I-03、Q-02、G-02、§20 资产口径）与旧截图通道讨论，**无 `X-`（复活条件）、无 `D-`（决策沿用）**条目覆盖「闪光留档截图」；该口径只存在于四账 F465 / F466 → 按新方案记 **F467**。

### 二、根因（账本 + 代码对出来的，不是猜）

1. `marks\sparkle_live.jsonl` 共 2387 行，带 `shot/mm_shot` 的 170 行；今天（12-31）223 行里 **53 行无图**，tag 分布 `{'ui': 53}`。
2. 写 `tag="ui"` 的地方**全项目只有一处**：`助手界面.pyw::_live_worker`（原第 4247 行）`em.live_append(x, y, reg, tag="ui", score=..., dd=_dd)` —— 只落账，没有任何截图参数。F466 当时只给 `sparkle_watch.live_tap`（tag="tpl"）与 `fly_sweep._mm_flash_merge` 两路挂了图。
3. 于是地图上点 `tag="ui"` 的图标 → `live_shots_near` 查不到带图记录 → 弹窗只能写「这一片没有留档截图」。今天 xysg 7 个代表点里 4 个正是这种：`(2128,2718) 08:12:36`、`(3228,6052) 07:02:59`、`(3710,6401) 08:09:45`、`(2978,2632) 08:27:08`。

### 三、改法

1. `助手界面.pyw::_live_worker`：落账前 `import sparkle_shots as _sht; _sh = _sht.save_pair(img, dets[0], reg, x, y)`，然后 `live_append(..., **(_sh or {}))`。当帧 `img` 与 3D 检测框 `dets[0]` 本来就在手边，规格与 F466 完全一致（`ui_*` 200×200 确认截图 + `mm_*` 小地图截图，同一毫秒时间戳）。截图异常返回 `{}`，不影响落账。
2. 弹窗无图文案改为「F467 之前的旧标记（尤其『现场探测』写的那一路 tag=ui）只记坐标、没存图，看不了是正常的；等扫图或现场探测重新确认到它时会自动补上」。
3. 未改：写入的坐标（仍是玩家位置，F272 现场探测口径）、去重键（150 单位 + 框 48px + 300s）、`src/v` 语义、F464 合并中心、判定与响铃、保留期。

### 四、验收

| 项 | 结果 |
|---|---|
| `py_compile 助手界面.pyw` | 过 |
| `f467_selfcheck.py` | **PASS 14 / FAIL 0** |
| AST 锚点：`_live_worker` 内确有 `save_pair(...)` 且有 `**` 展开关键字 | 通过 |
| `save_pair` 真实产图（假帧 + 假框） | 两图 200×200、同 `shot_t`、落盘可读 |
| `det=None` 时只出小地图图、不冒充确认截图 | 通过 |
| `live_shots_near` 仍能取回本条图 | 通过 |
| 今日账本 tag 复核 | 223 行 / 带图 170 / 无图 53，无图 **全部** tag=ui |
| `check_funcs.py` | OK 369 / MISS 0 |
| `selfcheck.py --no-write` | 账本写完前 FAIL 1（账本未同步），复跑后见任务日志 |

- 备份：`_backup_F467_ui_probe_shot_20261231\`（`助手界面.pyw` + `embed_map/sparkle_shots/sparkle_watch/fly_sweep` + 四账原件）。
- **生效条件：需要重启助手界面**（旧进程 15:20 启动，跑的是旧代码）。
- 真机复核：重启后现场探测再命中一次闪光，`marks\sparkle_shots\` 应出现新的 `ui_*/mm_*` 对，且地图上点该图标「看截图」能出两张图。
