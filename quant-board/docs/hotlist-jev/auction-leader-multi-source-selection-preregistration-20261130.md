# 竞价龙头多源选股预登记（手动 / 直播 / 机会 / 明天，2026-11-30；2026-12-03 扩展四源 + MBL 门禁；2026-12-08 扩展五源）

> 后注（2026-12-23）：本文板籍条款（T−1 涨停分组优先）已被
> [auction-leader-primary-hint-board-preregistration-20261223.md](auction-leader-primary-hint-board-preregistration-20261223.md)
> 覆盖（主来源线索锚优先），其余条款不变。

> 用户裁决（2026-11-30）：「删除目前现有的硬编码过滤条件，用户纯手工选股进入竞价龙头打标链（徽章：手动），恢复 KPL 直播推送的龙头作为第二源（徽章：直播），增加【盘前机会早知道】订阅的第三源（徽章：机会），共三源，保留增加新源的入口（可能会有第 4/5/6 源），多源共存，应对复杂多变的市场行情变化。」
>
> 用户裁决（2026-12-03）：第 4 源 = KPL 热点话题「明天炒什么」（徽章「明」）；直播/机会/明天三 auto 源入选股须「进入过」当日 MBL 竞价池才投喂（手动源豁免）——源合同与门禁裁决矩阵见 [auction-leader-tomorrow-topic-mbl-gate-preregistration-20261203.md](auction-leader-tomorrow-topic-mbl-gate-preregistration-20261203.md)，本文保留三源原合同。
>
> 用户裁决（2026-12-08）：第 5 源 = 韭研涨停分组内未标身位（num 空）的封板股（徽章「首」，排除
> 当日炸板未回封），同明天源受试盘池门禁——源合同、与 KPL 涨停池首板的核对、规模回放与
> 前一交易日解析修复见
> [auction-leader-first-board-source-preregistration-20261208.md](auction-leader-first-board-source-preregistration-20261208.md)。

## 1. 背景与动机

- 原「竞价试盘强度第三源」资格链（ST→在池门→板块均值→中热额档→jj 地板→帧指纹四条→peakRatio 升序每板前三）全部硬编码在 `backend/analysis/hotlist/auction_strength.py`；项目自身的判据对照实验（auction-criteria-comparison-preregistration-20261121 §9）显示继续调规则收益为负（五组判据隔夜 -0.99%~−0.69%，未过 +2pp 裁决线），门链维持成本高于收益。
- 门链只允许「每板前三出榜」，复杂行情（全域强势/冰点/题材切换日）下人群结构性失真；用户需要直接控制「谁进打标链」。
- 直播源（09:15「竞价看龙头」推送）在 2026-11-28 裁决中退出选股仅存披露；本次作为第二源恢复。

## 2. 三源合同

| 源 id | 徽章 | kind | 人群宇宙 | 线索（boardHint） | 单写者 |
| --- | --- | --- | --- | --- | --- |
| `manual_pick` | 手动 | manual | picks 日档 × 当日试盘行 | 试盘行 bk_name | pick/unpick 路由 |
| `auction_push` | 直播 | auto | `kpl_live_daily.auctionPush` stocks（09:15-09:25 窗推送并集） | 推送解析板块概念 | 直播归档（label run 晨间补拉 1 次 HTTP/日） |
| `preopen_opportunity` | 机会 | auto | 消费窗 [T−1 15:00, 当日 09:26) 内【盘前机会早知道】文章正文锚点股 | 正文题材锚点名 | kpl_article 采集槽 |

- **注册表**：`backend/operations/auction_selection_sources.py`。`SelectionSource(id, badge, kind, collect)` + `register()`；登记序 = 主来源优先级。第 4/5/6 源 = 新增 provider + 一条 register，注册表之外零改动。
- **资格门**：三源均**无入选过滤**（唯一资格=manual 须在当日试盘列表，行情载荷可组装）；ST 不剔（叙事涨跌幅限制行自带 ST 5% 档披露缺位，代码段判不出 ST 身份）。
- **并集**：`collect_population()` 按 code 合并；同股多源命中 `selectionSources` 按登记序排列（主来源在首），逐源 `hints`/`sources`（载荷）分键保留。

## 3. 主来源与锚

- 主来源 `primary_source(selectionSources)`：登记源（手动＞直播＞机会）＞历史档源（试盘强度＞韭研龙序）＞缺省推送（vA1 旧档语义）。用户裁决：**基础率锚按主来源分别算**——个股档锚=同主来源已结算档（`auction_seal_base_rate(db, before, bucket=主来源)`），板块档锚=合并全人群锚。
- 手动与机会起步无同源已结算样本 → 锚行缺席（沿用「无锚则封板题置信度 ≤0.6」承接），积累后自动出现。

## 4. 时序与运行锁

- 晨跑 09:25:20 槽（scheduler 不变）：注册表并集 → 板籍（ABM 单源，T−1 涨停分组优先、miss 回退主来源线索概念）→ 立即冻结（`selection={sources:{id:n}, sourceStates, unionN}`）→ 板块档 → 个股档。
- **冻结档只含 auto 源人群**（单写者=label run）；手动名单独立单写者（pick 路由），收尾以 picks−auto 差集补投（`selection.manualPicks` 披露；冻结命中重试全日跑同款承接，pick 路由 pending 自愈闭环），auto 全缺席日 picks 仍独立成人群。picks∩auto 的 manual 来源不并入已打标档（主来源=auto 源，手动意图由 picks 档与来源芯片披露）。
- 手动即时打标：09:25:40 前 / token 缺失 / 晨跑忙（`run_busy`）→ 只写 picks 返回 pending；09:25:40 后锁空闲 → `confirm_budget` 即时打标（codes 限定）。09:25:40 终值闸门随「选股与强度解耦」退役（无口径可判）；MBL 冻结地板 09:26:00 保留（审计源时序不变）。
- **跨进程互斥**：`RedisInstanceLock("auction-leader-label", ttl=960)`，晨跑/pick 即时打标/rerun 共用一把；Redis 不可用 fail-open。
- 冻结外 code 重跑（codes 请求含冻结外）：注册表按 codes 现算补入（`selection.extendedCodes` 披露，不写冻结档）。

## 5. 叙事与落库（AMMO `2026-11-30b`；题集 vA7/hash `6a02fc6fcf53` 不动）

- 删「竞价强度入选」行；新增「入选来源：手动/直播/机会…」行（主来源在首）。
- 新增「盘前机会早知道：《标题》（HH:MM）【题材锚】；说明：…」行（分段缺席）。
  （AMMO `2026-12-05d` 起原文段标签改「原文要点：」，见 vA10 预登记 §2。）
- 锚行带来源徽章：「竞价封板基础率（直播入选）：…」；板块档仍「竞价封板基础率：…」。
- 板块归属行口径桥增「机会概念」轨。
- 保留「同板试盘对比」行：排位载荷单源=`_trial_peer_payloads`（无资格门，板归属=board_attribution 多归属；pct0925/jj_amount 独立降序序位；旧冻结档 trialStrength 快照原样）。
- 龙头档新增 `primarySource`、`sourcePayload`（逐源载荷）、`opportunityBoard`；`corpusState.sourceStates`（逐源注册表状态）取代 `trialStrengthState`。

## 6. 读口与前端

- `GET /auction-leaders`：行源 = labels ∪ 冻结人群档（缺档行 labelMissing）∪ picks（`status=pending`）；`sourceMeta` = 注册表徽章/排序；删 trial_strength_roster 规则补行。
- `POST /auction-leaders/pick {date, codes[]}`、`POST /auction-leaders/unpick`、`GET /auction-leaders/picks?date=`（名单+来源芯片）。
- rerun 窗外守卫：冻结人群 ∪ picks。
- 前端：竞价试盘个股表行首勾选列 + 「已选 N 只 · 加入竞价龙头打标链」按钮 + 来源芯片列（冻结列 0-2）；竞价龙头页增「来源」列（15 列）与「来源」筛选，pending 行显「待打标」徽章。

## 7. 删除清单（红线 1：新源上线即删旧源）

- `backend/analysis/hotlist/auction_strength.py` 整模块 + `tests/hotlist/test_auction_strength.py`（`mbl_in_pool` 在 `diagnose_auction_criteria_comparison.py` 内联保留——回测对照脚本本地实现）。
- `auction_trial_derive.py` 的 `_peak_frame_features` 与行键 `peakFrame`（原始 tick/首末帧观测不动；冻结派生档 schema 不升版——旧档缓存含 peakFrame 键不消费即无害）。
- `auction_leader_label.py`：`source_bucket`、`SOURCE_*` 门链注释、09:25:40 硬闸门三函数；`pilot_eval.py` 改 `primary_source` + `baseRateAnchors`。
- `auction_open_check._candidates` 回退：冻结档缺档 → 当日龙头档 ∪ picks（原 roster 重算删除）。
- 历史 `selectionSources`（含 `auction_trial_strength`）仅锚桶/徽章/口径桥读取，**不清历史档**。

## 8. 验收口径

- 单测：三源并集/优先级/冻结档只含 auto/手动补投（fresh 与冻结命中两分支）/扩展 codes/run_busy/锚分桶/GET picks（test_auction_leader_label.py、test_auction_selection_sources.py、test_auction_opportunity.py、test_auction_leader_route.py、test_relay_page_auction_leaders.py 全绿）；全量零回归。
- 实弹（下一交易日晨跑）：三源并集人群、机会行/来源行/锚行逐字检查、picks 补投（含 pending 自愈）、盘初观测面候选=冻结人群∪picks（手动股入观测面）。

## 9. 不做

- 不做逐次勾选即调接口（勾选本地暂存、按钮批量提交：新增走 /pick、取消走 /unpick 差集剔除）；不做剔除自动源开关；不做任意代码入链（唯一资格=试盘宇宙）；不删诊断脚本；不改 kpl_bidding_series 采集面；不做按源置信度加权。
