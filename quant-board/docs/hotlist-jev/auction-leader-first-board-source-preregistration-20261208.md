# 竞价龙头第 5 源「涨停首板」（韭研口径）预登记（2026-12-08）

> 用户裁决（2026-12-08）：「增加第五源，韭研涨停"首板"分组，徽章"首"，同"明天炒什么源"
> 须在试盘池才能进入竞价龙头打标。」
>
> 二次裁决（同日，数据核对后）：人群取 `jiuyan_action` 涨停分组内 `num` 为空的股
> （方案 A），并**排除当日炸板未回封的股**。
>
> 合同上位：[多源选股预登记 2026-11-30](auction-leader-multi-source-selection-preregistration-20261130.md)
> （注册表/主来源/冻结/读口通则）、[第 4 源 + 试盘池门禁预登记 2026-12-03]
> (auction-leader-tomorrow-topic-mbl-gate-preregistration-20261203.md) §9（门禁口径）。
> 本文只定第 5 源增量合同。

## 1. 源真身（库读裁定，零 HTTP）

- 语料 = `jiuyan_action {T−1}:final`（韭研收盘定格的涨停题材分组名单，单写者 =
  韭研采集器，189 档全量核查）：`fields[] = {name, count, stocks[]}`。分组名 175 个
  全为题材名或泛板块（公告/其他/新股/ST板块），**没有名为「首板」的分组**——首板
  身份在成员 `num`（「N天M板」）上：**韭研首板不标 num**（项目既有口径，
  `jev_label_jiuyan.jiuyan_streak_map` 规则「num=None → 首板，streak=1」）。
- 韭研 final 是**盘中曾触板名单**（封板 + 炸板，`jiuyan_board_info` 合同），`num`
  为空的股里混有当日炸板股 → 必须过触板二分才是「涨停首板」。
- 零新增采集：人群为纯库读；回封复核走 TDX 日线（本地 vipdoc 优先，有进程内缓存；
  本机无该股日线文件时按既有回退走线上行情，与涨停复盘页同款路径，非本源新增）。
  近 8 日回放实测零线上调用（本地末棒均到最新交易日）。`jiuyan_action final` 整档 87~138KB。

## 2. 与 KPL 涨停池「首板」分组的核对（结论：不一致）

KPL 涨停页（2103 pidType=1 → `kpl_daban_pool` 日档 `items[].state=="首板"`）与韭研
`num` 空不是同一批股（近 10 个交易日，纯库读）：

| 差异 | 成因 | 10 日合计 |
| --- | --- | --- |
| 韭研 `num` 空含当日炸板股 | 韭研 final 是触板名单，炸板股同样不标 num | 144 只 |
| KPL「首板」含断板反包首板 | KPL 首板 = 当日首个涨停（昨日未涨停）；韭研给反包股标「N天M板」 | 30 只 |
| 韭研名单覆盖不全 | 韭研分组名单是精选的；普涨日 11-27 KPL 首板 sealed 327 只 vs 韭研 `num` 空 75 只 | 259 只（252 只在 11-27 一天） |

Jaccard（韭研 `num` 空·剔新股 vs KPL 首板 sealed）= 0.23~0.87；剔除 THS 炸板池后，
韭研口径几乎是 KPL 首板 sealed 的子集（每日独有 ≤1 只）。两边炸板判定本身也有分歧
（12-03 KPL broken 35 只里仅 3 只在 THS 炸板池）。

## 3. 源合同

| 项 | 合同 |
| --- | --- |
| id / 徽章 / kind | `zt_first_board` / 「首」 / auto（登记序第 5；主来源优先级 手动＞直播＞机会＞明天＞首板） |
| 人群宇宙 | 前一交易日 `jiuyan_action {T−1}:final` 分组内 `num` 为空（韭研首板口径）且封板的股 |
| 剔除（计数披露，不入人群） | ①「新股」分组（上市初期无涨跌幅限制，非涨停板）→ `newStockSkippedN`；②当日炸板未回封（THS 15:00 炸板池命中且 TDX 日线未证实尾盘回封，`zhaban`）→ `zhabanExcludedN`；③`num` 空但前一日封板（韭研漏标连板，`boardUnmarked`）→ `unmarkedExcludedN` |
| 保留 | 炸板池命中但收盘回封（`zhabanResealed`）→ 入人群并标 `resealed`（`resealedKeptN`） |
| 二分实现 | 单一事实源 `jev_label_jiuyan.jiuyan_board_info(db, T−1)`（与涨停复盘读口同口径） |
| T−1 判定 | `ctx.prev_dates` 尾 → 快照交易日历 `trading_dates_before`（周一取周五）→ 历日 T−1；落库 `prevDay` |
| boardHint | 首现分组名（同股多分组取首现，与板籍 T−1 涨停分组同口径；回放净增行板籍 100% `jiuyan_action_t1`） |
| payload | `{board, boards[], time(HH:MM:SS), price, fieldCount, resealed?}`；空列不出键 |
| 行序 | 涨停时间 `time` 升序（缺失垫后），再按代码 |
| 门禁 | `mbl_gated=True`（试盘池门禁，同明天源；未入试盘池不投喂、不进列表）；手动源豁免 |
| 缺席态 | `no_prev_jiuyan_final` / `prev_jiuyan_final_empty` / `ths_zhaban_pool_missing`（二分不可用，**整源不投喂**）/ `no_first_board` / `board_info_missing`（名单与二分读全部不一致）/ `first_board_all_zhaban` / `first_board_all_excluded` / `no_rows_for_codes` / `read_failed:*` / `collect_failed:*` |
| 降级披露（人群不变） | 漏标连板检查不可用 → `unmarkedCheck`：`prev_day_unresolved`（前一交易日不可解析）/ `prev_jiuyan_final_missing`（前一日韭研名单缺席）/ `prev_ths_pool_missing`（前一日炸板池缺席），该检查按既有「宁漏不误」不剔；名单与二分读不一致 → `infoMissingN`（部分不可判照入可判部分）；档级降级（个股缺 action_info → num 落空，与真首板不可区分）→ `degradedN` 计数；本地日线末棒早于 T−1 且有股因炸板被剔 → `resealCheck=local_bars_stale`（回封复核不可用，维持炸板判定） |
| 条数上限 | 无（人群由试盘池门禁约束；规模见 §6） |
| ST / 北交所 | 不剔（多源合同「ST 不剔」同款） |

## 4. 叙事与落库（AMMO 版本与题集 hash 不动）

- **不新增叙事行**：涨停事实已由既有「昨日封板质量行」「涨停原因行」「梯队行」按
  code 从同一 T−1 池档覆盖。自动生效两处：「入选来源：…、首」（`badge_map` 单源）、
  「竞价封板基础率（首入选）：…」（主来源分桶锚；起步无同源已结算样本 → 锚行缺席，
  封板题置信度 ≤0.6 规则承接，积累后自动出现）。
- 板籍：首板源为主来源时首现分组名作线索进 `resolve_leader_board`（T−1 涨停分组
  命中，`boardMapping.hintSource=zt_first_board`）。
- 龙头档：`selectionSources` / `primarySource` / `sourcePayload.zt_first_board`；冻结档
  `selection.sources.zt_first_board`、`sourceStates.zt_first_board`；门禁剔除明细在
  `selection.trialGate.excluded`（逐股可审计，不进列表）。

## 5. 前端

- 竞价龙头页：`AL_SOURCE_CN.zt_first_board = '首'`、`AL_SOURCE_BADGE = 'b-orange'`
  （新增专属色类；本页红=未封、绿=封板，不复用以免语义串扰）；「来源」列表头图例
  tooltip 与试盘页同一份五源图例；「来源」筛选选项随行 `selectionSources` 动态生成，
  无需登记（首板源实跑出行后自动出现「首」）。
- 竞价试盘页：来源芯片配色查表 `'首': 'b-orange'`；列头/筛选 tooltip 同一份图例
  （手动/直播/机会/明天/首板；原图例缺「明」一并补齐）。

## 6. 规模回放（库读，零 jev；门禁后人群）

| 日期 | T−1 韭研 `num` 空 | 剔新股 | 剔炸板未回封 | 剔漏标连板 | 首板源人群 | 试盘池内 | 四源实跑打标行 | 五源门禁后人群 | 净增（仅首板源） |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2026-12-08 | 48 | 0 | 11 | 0 | 37 | 27 | 25 | 47 | +22 |
| 2026-12-07 | 40 | 0 | 19 | 0 | 21 | 12 | 72 | 79 | +7 |
| 2026-12-04 | 82 | 1 | 14 | 0 | 67 | 48 | 60 | 84 | +33 |
| 2026-12-02 | 72 | 0 | 27 | 0 | 45 | 35 | 44 | 59 | +33 |
| 2026-11-30（前一日普涨） | 75 | 0 | 2 | 0 | 73 | 64 | — | 91 | +59 |

- 常态日个股档净增 +7~33；前一日普涨日净增 +59。净增行板籍 100% 非空（全
  `jiuyan_action_t1`，板块名 = T−1 涨停分组名，与证据层同口径）。首板股在韭研 final
  内恒属单一分组（5 日回放 186 行全部单分组），线索即该组不压默认规则。
- 表注：「净增」= 同日回放中含/不含首板源的门禁后人群之差；「四源实跑打标行」为当日
  实际打标数（含手动与补投），与人群列口径不同，不可相减。
- 性能：picks 读口窗内 3s 轮询逐源重算芯片，首板源实测热调用约 30–35ms/次（本地
  vipdoc 命中时零外呼；回放 5 日全命中），与既有明天源同量级，未加缓存。
- **开火前必须 `--dry-run` 看人群规模**；是否加条数上限属新门控，须用户裁决，本预登记不加。

## 7. 顺带修复：前一交易日解析（`_prev_day_for_window`）

库算路径原从 `theme_leader_baseline` 导入 `trading_dates_before`，该模块并不导出该名
（快照交易日历实现在 `jev_label_jiuyan`）——ImportError 被兜底吞掉，实际一直退回历日 T−1（周一取周日）。
影响：首板源周一必缺席（周日无韭研 final）；明天源周一消费窗起点错成周日（与第 4 源
预登记 §2「周一覆盖周末三期」不符）。修：导入路径改 `jev_label_jiuyan`（全项目单一
来源）。测试锁定三条路径（ctx → 交易日历 → 历日）与周一两源行为。**行为变化**：
明天源周一起消费周五晚间事件（恢复合同本意），周一人群可能增多。

## 8. 验收口径

- 单测（`tests/operations/test_auction_selection_sources.py`、`test_auction_trial_gate.py`、
  `tests/hotlist/test_relay_page_auction_leaders.py`、`tests/hotlist/test_jev_board_info.py`、
  `tests/operations/test_auction_leader_label.py`；触板二分的库读与 TDX 复核全部打桩，
  `jiuyan_action` 替身按点路径投影裁剪）：五源注册序/徽章/门禁集；首板源封板首板判定、
  副新股/炸板未回封/漏标连板（漏标连板优先于回封保留）、回封保留、payload 空列不出键、
  行序、九种缺席态与多因并存时的 reason 优先级、读失败与二分失败留痕、codes 限定、
  漏标检查三态与回封复核末棒滞后披露、档级降级计数、runner 透传交易日历、周一取前一交易日；
  并集登记序与芯片；门禁剔除/手动降级；前端徽章/色类/两页同文图例、承接列缺值 Node 行为
  用例。全量零回归。
- 实弹（下一交易日）：`--dry-run` 核对 `sourceStates.zt_first_board`
  （prevDay/firstBoardN/zhabanExcludedN/resealedKeptN/unmarkedExcludedN/unmarkedCheck/
  resealCheck/degradedN）与 `selection.trialGate.excluded` → `--confirm-budget` 后逐字核对
  「入选来源」行徽章、锚行缺席或「（首入选）」分桶、冻结档 `selection.sources.zt_first_board`、
  龙头页「来源」列与试盘页芯片「首」。

## 9. 失败模式表（fail-visible）

| 失败 | 行为 |
| --- | --- |
| T−1 韭研 final 缺席（采集器未跑/历史日） | 首板源缺席 `no_prev_jiuyan_final`，其余源照跑 |
| final 在场但名单为空 | `prev_jiuyan_final_empty` |
| T−1 THS 炸板池缺席（15:00 帧） | 二分不可用 → `ths_zhaban_pool_missing`，**整源不投喂**（炸板混在 `num` 空里不可判），名单事实照常披露，重试自愈 |
| 首板全部炸板未回封 | `first_board_all_zhaban`（终态） |
| 部分首板炸板未回封 / 漏标连板 | 其余照入，`zhabanExcludedN` / `unmarkedExcludedN` 披露 |
| 炸板池命中但收盘回封 | 保留，`resealed` 标记 + `resealedKeptN` |
| 前一日炸板池/韭研名单缺席，或前一交易日不可解析 | 漏标连板检查不可用，`unmarkedCheck` 分别 `prev_ths_pool_missing` / `prev_jiuyan_final_missing` / `prev_day_unresolved`（不剔） |
| TDX 日线不可得（回封复核 unknown） | 维持炸板判定（宁剔除不误入），不出现在人群中；本地日线末棒早于 T−1 时 `resealCheck=local_bars_stale` 披露 |
| 档级降级（个股缺 action_info，num 落空） | 与真首板不可区分，由炸板二分决定去留；`degradedN` 计数披露 |
| 名单与二分读不一致（final 被重采覆写） | 该股不可判不入人群，`infoMissingN` 披露；全部不可判 → 缺席 `board_info_missing` |
| 读失败 / 二分异常 | `read_failed:<异常名>` / `collect_failed:<异常名>` + detail，不阻断其余源 |
| 快照交易日历不可用 | 退回历日 T−1；周一→周日无档 → 披露缺席，不猜 |
| 试盘池不可得 | 受门禁源整批剔除、`trial_gate_unverifiable` skip 重试自愈（门禁既有语义） |

## 10. 不做与合同扩展

- 触板二分合同仅加一个披露键：`jiuyan_board_info` meta 增 `prevJiuyanFinalFound`
  （前一日韭研 final 在场旗标；仅 meta，不改任何判定）。
- 不做首板源专属叙事行/口径桥轨（如需另走预登记）；不做条数上限、封单额/涨停时间
  门槛；不做 ST/北交所剔除；不做芯片结果缓存（实测 30–35ms/次，不构成轮询压力）；
  不改韭研采集面、触板二分判定与门禁实现（`gated_source_ids()` 统一读取，零硬编码源
  id）；不用 KPL 涨停池作人群源。

## 11. 口径增补：「1天1板」身位标注（2026-12-12）

上游口径漂移实证：韭研首板常态不标 num（本预登记 §1 判据），**2026-12-10 final
单日把 39 只封板首板标了「1天1板」**（与 KPL 涨停池首板 sealed 39 只全量吻合；
12-11 final 起恢复不标）。当日首板源人群误缩至 2 只（实入打标 1 只，另一只被试盘
池门禁剔），§2「与 KPL 口径核对」差异表新增此成因。

修复（判据语义防御，不依赖「首板不标 num」假设）：人群宇宙 = num 空 **或
「1天1板」（days==1 且 boards==1）**，同走触板二分/剔新股/炸板/回封/漏标连板流程；
「N天1板」（N≥2，反包）维持不入（§2 既有口径）；真连板链（jiuyan_streak_map）与
梯队桶（boards≤1→one）对「1天1板」本就输出 streak=1/one，零改动零影响。
新增披露计数 `oneBoardMarkedN`（身位标注首板，随 sourceStates 落库）。

12-11 重放（库读）：firstBoardN 17→56（num 空 17 + 1天1板 39），zhabanExcludedN 15
（全部来自原 num 空），resealedKeptN 24，首板人群 2→**41**（与 KPL 首板 sealed 39
只吻合 + 尾盘回封/北交所 2 只）。2026-12-11 打标档已按晨跑人群冻结合同定型不回改；
如需当日补投由用户走 pick/codes 路径裁决。测试：
`test_collect_first_board_one_board_marked_is_first_board`（入人群/炸板剔/回封保留/
numMarkedN 只计 days≠1）。
