# 竞价龙头第 4 源「明天炒什么」+ MBL 池门禁预登记（2026-12-03）

> 用户裁决（2026-12-03）：①竞价龙头打标链增加第 4 个选股源——KPL App「明天炒什么」
> 热点话题体系（徽章「明」），登记序第 4（主来源优先级 手动＞直播＞机会＞明天）；
> ②直播/机会/明天三 auto 源入选股必须「进入过」当日 MBL 竞价池（窗内全帧 ∪ 09:26
> 撮合后冻结档）才投喂 jev（烧 token 的口子必须过池门），可中途掉池，**手动源豁免**；
> ③MBL 数据不可得（序列档与冻结档均无记录）→ 受门禁源不投喂、结构化披露、交调度
> 重试自愈。

## 1. 源真身与协议合同（红线 9：反编译源码定案，探针预算见 §7）

「明天炒什么」首页卡片与列表页 = KPL 热点话题体系（`newindex/topic/`）：

- 列表页 `HotTalkListActivity`（通用话题列表页，页签标题服务端下发）；
  端点 `applhb.longhuvip.com c=Topic&a=InfoList`（`ox0.d1`，`Index`=日组偏移、`st=10`）
  → `[{Day, List:[TopicBean{ID, Title, Time, HotVal, IsVote}]}]`。
- **事件列表与详情项目已在采**：`kpl_theme_fetch/collect/store`（preopen 08:45 /
  preopen2 09:05 等四槽）→ 集合 `kpl_topic_events`；第 4 源**零新增事件采集链**。
- 缺口=事件关联个股。详情页个股页签端点：要点 `c=Topic&a=InfoJiYao&ID=`（`ox0.M4`）、
  相关股票 `c=Topic&a=InfoZSStockHot&ID=`（`ox0.O4`）；`TopicDetailBean` 的
  `JiYaoID`/`ZSCode` 非空时 App 才出对应页签（HotTalkDetailActivity initObserver §3）。
  沿用 `_TOPIC_BASE` GET 族（与 InfoList/InfoGet 同族）；StockID 取末 6 位，
  末 6 位非数字（指数/水印）剔除。
- **P2 探针实测（2026-12-03 二轮，3 发=预算内，样本归档
  `kpl-topic-theme-probe-20261203.json`）**：新题材事件（2592 比特币→后量子密码）
  `InfoGet` 带 **ZSCode=801113 / ThemeID=219 / JiYaoID=[]**（App 详情页「相关个股」
  =ZSCode、「题材库」=ThemeID 页签）；公告类事件两者为空。`Topic/InfoZS&ID=ZSCode`
  返回空 List（端点废弃）。ThemeID=219（量子科技）→ 本地 `theme_stock_mappings`
  47 行（08:30 每日刷新，先于 09:25 run 槽），其中 stockTags「抗量子密码」子集 5 只
  与 App 题材库页签展示一致。
- **由此个股锚定案为三级**：①题材映射锚（ThemeID→theme_stock_mappings，App
  「题材库」同口径，行级 stockTags 披露子题材；ZSCode 无本地名称字典，落库留作
  未来锚不猜）；②结构化要点 summary；③正文行首名匹配（§3）。
- 一轮探针样本（公告类事件）JiYaoID/ZSCode/InfoJiYao 全空、个股名只在正文文本
  行首——两类事件结构化差异为 P2 确认，非参数/代际问题。

## 2. 事件日归属（库读裁定，2026-12-03，零 HTTP）

`kpl_topic_events.day` = **报纸期号**（非发布日、非目标交易日二选一的简单语义）：
期 T 收录 `[T ~15:00, T+1 09:26)` 发布的事件（实测：day=2026-12-02 组含
12-02 16:38/18:37 晚间事件 + 12-03 06:51 清晨事件；day=2026-12-03 组首事件
12-03 晚间）。因此：

- **交易日 T 盘前消费 `day ∈ [前一交易日, T]`**（周一自动覆盖周末三期）；
- `day == T` 的事件仅 `eventTime < 09:26` 的防御项（期 T 盘前常态为空；
  时刻不可判的 day==T 事件跳过，`ambiguousSkippedN` 披露，不猜）；
- 实现为纯函数 `events_for_trading_day(events, date, prev_day)`
  （`auction_selection_sources.py`）。

## 3. 第 4 源合同

| 项 | 合同 |
| --- | --- |
| id / 徽章 / kind | `tomorrow_topic` / 「明」 / auto（登记序第 4） |
| 人群宇宙 | 消费窗事件的三级个股锚并集（纯库读零外呼；语料由 kpl 采集槽落库）：①题材映射锚——事件 `themeID` → `theme_stock_mappings`（08:30 每日刷新，App「题材库」同口径）；②`summary[].stocks`（InfoJiYao 结构化锚）；③正文行首名匹配 `extract_topic_text_stocks`（韭研股名字典 longest-prefix；同名多码的名字剔除并 `ambiguousNamesN` 披露） |
| 去重 | 多要点/多事件同 code **首见保留**（发布序：day 升序、同日按 eventId 序） |
| boardHint | 题材名（题材锚①，themes.name）/ 要点题材名 `TName`（锚②）；文本锚无题材名 → None（板籍走 kpl_text 标题+说明） |
| payload | `{title(事件标题), ctimeHHMM(事件发布时刻), note(关联理由/要点标题/命中行文本), tName, eventId, anchorSrc(theme_mapping/summary/content_line), themeId?, tags?}` |
| 缺席态 | `no_topic_events` / `summary_missing`（事件在场要点未拉）/ `no_topic_stocks` / `read_failed:*` |
| 条数上限 | 无（人群由 MBL 门禁约束；dry-run 披露 `eventN → stockAnchorN → rowN`） |

`SelectionSource` 增 `mbl_gated: bool = False` 字段：直播/机会/明天显式 `True`，
手动 `False`；`gated_source_ids()` 统一供门禁读取（不硬编码源 id）。未来新源默认
`False`，开启需用户裁决（每加一道门控须依据或裁决）。

`source_chips()` 改为遍历注册表 auto 源通用 collect（删对机会源的逐源硬调），
恢复「注册表外零改动」。

## 4. MBL 池门禁

- **池定义**：`kpl_mbl_series` 窗内全帧 `tabs` 并集（09:15–09:26 每轮一帧）∪
  `kpl_morning_bidding_raw` 09:26 撮合后冻结档（5 页签并集）。「进入过」= 任一
  帧或冻结档出现即算；中途掉池不豁免。冻结档 rows 在场但 tabs 缺失时以页签标签
  `"raw"` 记（成员事实不丢）。
- **池态** `load_mbl_pool(db, date)`：`ok`（双源）/ `series_only` / `frozen_only`
  （含「终值档在场但池空」= 证实当日无池成员，非不可判）/ `unverifiable`（两档
  均无记录）；读失败逐源 `reasons` 留痕不抛。
- **判据** `apply_mbl_gate(rows, pool)`：池内 → 保留，行写 `mblTabs`；池外且
  `selectionSources` 全为受门禁源 → 剔除进 `excluded`（不投喂）；池外但含手动源
  → 降为仅手动（`droppedSources` 披露、primarySource 收敛）；池 unverifiable →
  受门禁源天然全数进 excluded，meta.state 透出供 runner 决定重试。
- **run() 重排**（`auction_leader_label.py`）：选择段位置不变 → 冻结**后移至门禁
  之后**（冻结档 = 门禁后人群快照，被剔者不入档）→ MBL join（40s 预算）之后新增
  **有界加等 `_MBL_GATE_WAIT_S = 25s`**（join 预算到期时冻结线程常态未落库——
  线程 09:26:00 才起采；加等至终值帧入池，投喂起点约后移 ~10s；到期仍无 → 仅
  序列帧门禁 `series_only` 披露）→ 门禁 → 冻结 → 三字段投影 → 叙事 → jev。
- **skip 语义**：受门禁源全被剔（含池不可得）→ `skippedReason="mbl_unverifiable"`
  （池不可得，重试可能自愈）或 `"mbl_gate_excluded_all"`（池核实但全剔，终态）；
  两种均不冻结、零 jev。有 picks → 仅手动人群照跑。
- **冻结命中全日跑不重判**（冻结档=门禁后快照）；冻结外 codes 扩展行现算过当日
  池门禁（被剔者只披露不投喂）；手动补投豁免。历史日无 MBL 档 → rerun 路由
  （守卫=冻结∪picks）天然拒绝；`force` 全日重建同样过门。
- dry_run 同样过门禁（纯库读），供盘前预览被剔名单。

## 5. 采集（扩展 kpl 采集器，单写者不变）

- `kpl_theme_fetch.py`：`fetch_topic_summary` + `parse_topic_summary`（§1 合同）。
- `kpl_theme_store.py`：`save_topic_events` 增 `summary`（要点 items）与
  `summaryFetched`；只补缺失、空载荷不覆盖已有 summary（同详情惯例）。
- `kpl_theme_collect.py`：步骤 ② 后增「事件要点补拉」——对象=列表窗内
  `day ∈ [T−1, T]` 且 `summaryFetched≠true` 的事件，`SUMMARY_CAP_PER_RUN = 6`，
  计入 `kpl_api_calls`（source `topic_summary`），`planned_max = 3 + 8 + 6 = 17 ≤
  日预算 40`；预算紧张日要点随详情同跳；失败进 `detailFailures` 不翻红。
- 调度零改动（preopen 08:45 / preopen2 09:05 两槽天然覆盖 09:26 前消费窗）。

## 6. 叙事、读口与前端（AMMO `2026-12-04a`；题集 vA8/hash 不动）

- 叙事行 `明天炒什么：《标题》（HH:MM）【题材】；说明：…`（复用机会行渲染、
  head 覆写；分段缺席规则同；纯数据事实，无热度/排名/判据指引——红线 8）。
  （AMMO `2026-12-05d` 起原文段标签改「原文要点：」，见 vA10 预登记 §2。）
- 板块归属行口径桥增「明天炒什么题材」轨（与归属板名异名才出）；
  `kpl_text` 并入明天源事件标题+要点说明；龙头档增 `topicBoard`、`mblTabs`。
- `GET /auction-leaders`：被剔股不出行（**2026-12-04 用户裁决：不打标不进列表**，
  覆盖 2026-12-03 初版「excluded 行入表」方案）；仅 `nodeFilter.excludedRows` 计数
  披露，逐股明细保留在冻结档 `selection.mblGate.excluded`（审计可见，fail-visible
  落在数据层非 UI 行）。
- 前端：`leaders-al.js` 徽章 `tomorrow_topic: '明'`（`b-teal` 色类）；被剔股不入表
  、无「未入池」徽章；`kpl-trial.js` 来源芯片配色改查表（手动/直播/机会/明）；
  relay CSS 增 `.b-teal`。

## 7. 探针预算与实测（红线 9/10）

- 预登记预算：`Topic/InfoJiYao` ≤2 发；**实际 13 发**（3 事件 GET + 1 kaipanla POST
  errcode=1020 + 1 applhb w48 POST + 8 事件批量 GET + 2 InfoZSStockHot POST），全部
  `errcode=0` 且 `List=[]`——超预算已披露，结论方向一致（非参数名问题：App 源码
  参数同为 `ID`；非代际问题：w48/w38 同空）。
- **结论（推翻计划假设②）**：当前「明天炒什么」事件体系（近期 8 个事件跨 6 日）
  `JiYaoID/ZSCode/InfoJiYao/InfoZSStockHot` 全空——个股名只存在于正文文本
  （行首「个股名：要点」格式）。App 源码依据：个股页签仅 `ZSCode/JiYaoID` 非空时
  出现（结构化路径，客户端 `searchNameForId(ZSCode)`）。
- 由此锚源合同修订为三级（§3）；题材锚/文本行首名匹配的召回/误报由 MBL 门禁与
  `anchorSrc/note/tags` 结构化披露托底，若后续实测误报不可接受，收紧规则
  （题材锚仅 stockTags 匹配事件关键词、文本锚仅冒号行）或回退仅结构化锚需用户裁决。
- 探针样本归档 `data/backups/kpl-topic-jiyao-probe-20261203.json`（gitignored）。
- **P2 补充探针（2026-12-03 二轮，≤3 发）**：用户指认第二类事件（新题材，如
  「比特币大跌→量子密码」）在 App 详情页有「相关个股+题材库」页签（
  HotTalkDetailActivity  itemType 2000/4000：ZSCode→相关个股、ThemeID→题材库
  `Theme/InfoGet`）。一轮探针证伪样本全为公告类事件，未覆盖新题材事件——P2 验证：
  ①InfoList 取 12-03 晚间新事件 ID；②InfoGet 该事件核 ZSCode/ThemeID/JiYaoID；
  ③若有 ZSCode → `Topic/InfoZS&ID=ZSCode`（ox0.N4，TopicStock 列表）。结论回写本节。
- **P3 补充探针（2026-12-03 三轮，≤2 发）**：用户指认 App「抗量子密码」题材库
  页签 13 组去重约 63 只，与本地 theme_stock_mappings themeId=219 共 47 行不符；
  App 源码（HotTalkDetailActivity L1066/L1382）证实题材库页签 =
  `Theme/InfoGet&ID=<ThemeID>` + `setChildrenId(themeClassID=4764)`。P3 验证：
  `Theme/InfoGet&ID=219` 全响应结构（是否有 Children/分支表，StockList/Table
  计数与分组名）与截图 13 组逐组比对，确定子类过滤口径。结论回写本节。
- **P3 探针实测（1 发=预算内，样本归档 `kpl-theme-infoget-219-probe-20261203.json`）**：
  `Theme/InfoGet&ID=219` 无 Children/分支表，单份全表 = StockList 62 只 + Table 13 组
  （抗量子密码 14 / 量子计算机 8 / 应用 9 / 参股 11 / 网络建设集成商 4 / 保密网络运营 4 /
  量子密钥分发设备 4 / 软件平台 2 / 芯片 3 / 光子源 2 / 单光子探测器 2 / 量子随机发生器 2 /
  其他 17），逐组与 App 页签截图一致；childrenId=4764 为客户端高亮过滤、不改变数据面。
  题材库页签展示的就是主题材全表（去重 62 只），题材锚取全表口径与 App 一致。
  抗量子密码子题材=14 只（StockList.Tag 恰 14）。
- **47 vs 62 核对结论**：本地 08:30 快照 47 行为上游当时数据；表格 UpdateTime=当日
  17:15（盘后上游扩表 +15 只 PQC 关联股），落库路径 delete_many+全量插入无丢行机制。
  已按单题材补采（1 发，复用 _fetch_theme_detail/_extract_mappings/
  replace_theme_mappings）使本地跟上 62 行；后续以每日 08:30 自动刷新为准
  （刷新先于 09:25 run 槽，时序合同不变）。
- Day 语义裁定 = 零 HTTP 库读（§2）。
- 实弹：下一交易日晨跑 `--dry-run` 预览被剔名单 → `--confirm-budget` 逐字核对
  `selection.mblGate`、明天行/来源行/锚行、被剔行清单可见、手动豁免成立。

## 9. 二次裁决（2026-12-04）：门禁口径从 MBL 竞价池改为试盘池

12-03 初版上线首日实弹发现：量子科技题材映射锚带出的大盘蓝筹（联通/移动/电信等）
每天必在 MBL 竞价列表（全市场竞价行情列表，12-04 共 483 只）有行情，全部过门被打标，
但它们不在试盘池（竞价试盘订阅宇宙派生，12-04 冻结档 417 只）内、无试盘观测载荷。
用户裁决：**不打标不进列表的同一逻辑收票到池口径——受门禁源入选股须「进入过当日
试盘池」才投喂**，覆盖 12-03 初版 MBL 池定义。合同变更：

- 池定义 = `kpl_auction_trial_frozen` 试盘冻结档派生行 ∪ 序列在库观测派生行
  （`derive_trial_rows_from_series` 纯库读，冻结档未落库时覆盖 09:25 run 时点）；
- 门禁前置 MBL 加等（`_MBL_GATE_WAIT_S`）随口径取消：试盘池不依赖 MBL 撮合后
  终值帧落库；
- 披露键 `selection.mblGate` → `selection.trialGate`；skip 语义
  `trial_gate_unverifiable` / `trial_gate_excluded_all`；
- 被剔股不进列表（同日裁决，见 §5/§6）；手动源豁免、fail-closed 重试自愈不变；
- 实测：12-04 明天源打标面 41→29（12 只蓝筹题材锚股退出）。

模块 `auction_mbl_gate.py` → `auction_trial_gate.py`（git mv）。

## 8. 失败模式表（fail-visible 全覆盖）

| 失败 | 行为 |
| --- | --- |
| 事件要点未拉（summaryMissing） | 明天源缺席披露 `summary_missing`，其余源照跑 |
| InfoJiYao 单发失败 | `detailFailures` 留痕，不翻红，下轮补拉 |
| 池态 derived_only（冻结档未落库） | 门禁按序列在库观测派生行判（§9），state 披露 |
| 池 unverifiable | 受门禁源不投喂、`trial_gate_unverifiable` skip、重试自愈；手动豁免 |
| 池核实但全剔（冻结档空证实无成员） | `trial_gate_excluded_all` 终态，不重试 |
| 读失败（冻结档/序列派生） | `reasons` 逐源留痕，可用源照用 |
| 门禁实现异常 | 折叠进 collect/runner 结构化态，不静默放行（测试锁定） |

> 注：门禁相关行以 §9 二次裁决（试盘池口径）为准；初版 `mbl_unverifiable`/
> `series_only` 术语已退役。
