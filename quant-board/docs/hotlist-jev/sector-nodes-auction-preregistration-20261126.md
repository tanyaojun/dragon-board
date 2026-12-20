# sector-nodes auction（竞价冻结板块节点）预登记 · 2026-11-26

> **换代指针（2026-12-19）**：判据已升代 a2（主数据成员口径代际），见 `sector-nodes-auction-v2-preregistration-20261219.md`
> （档同 a1，断零须可证、冻结窗内撮合后行情、不可判收窄、行级落承接读数）。本文件判据表与 §五 已知边界
> 仅描述 a1 代际；a2 仅在主数据 master 模式出标，legacy 模式仍按本文件执行；回看历史冻结档以档内 `version` 字段区分口径。

> 用户裁决 2026-11-26（方案 B）。判据改动=新代际+预登记纪律；改门=用户批准。
> 定位：集合竞价撮合后（9:26:35 快照落库 / 9:27:00 冻结）的**板块-日竞价节点**，
> 供竞价试盘页【节点】列当日实时化；**不替代收盘定档 sector_nodes v5 单主链**
> （16:20 盘后链照旧，两口径分集合分用途，不构成双主链）。

## 一、产品口径

| 项 | 口径 |
|---|---|
| 展示位 | 竞价试盘页板块列表【节点】列：当日有竞价节点（非 unknown）→ 竞价节点；否则回落现行 T-1 收盘节点 |
| 冻结窗口 | **9:27:00**（上海时区）；9:26:35 全市场竞价快照落库（采集进程 8001，输入闭合）；冻结产物落库幂等覆盖 |
| 历史日 | `date < 今日`：若有竞价档（本代际上线后）直取；无快照原料 → 全行 unknown + 原因（fail-visible，不伪 0）；页面回看默认仍以收盘定档为准 |
| 版本契约 | `AUCTION_NODE_VERSION = "a1"`；升代需新预登记 |

## 二、单源与数据链

| 输入 | 单源 | 说明 |
|---|---|---|
| 竞价涨幅（试盘池内） | `kpl_auction_matched`（MBL 撮合后冻结快照，App 源码定案权威） | rows{code:{pct,price,amount}} |
| 竞价涨幅（全市场补源） | `market_quotes_auction`（9:26:35 全市场快照落库，采集进程从共享 Redis 行情快照抄写，读侧零外呼） | rows{code:{price,pct,amount}}；池内股 matched 优先、快照兜底 |
| 涨停判定线 | `core/limit_rules.limit_threshold_pct`（9.8/19.8/29.8，tolerance 0.2pp 单源） | **禁止硬编码**；`theme_leader_baseline` 跌停硬编码（-9.9/-19.9）同轮修复委托 limit_rules |
| prev_node / n1 / prev_first / 龙一 | T-1 `hotlist_jev_sector_nodes` rows（v5） | rows 不在档的板块 n1 走 `board_count_history` 尾值 |
| 昨日封板池（晋级/首板分母） | `_promotion_stats`（relay_structure 同款二分封板集合） | base∩prev_pool 按板块归属 |
| 板块成员宇宙 | `jiuyan_board.board_index`（产业树一级单点归属，粗桶主名） | n0a/first_a 计数宇宙；与 v5 rows.count（day_leader_rows cands）存在已知成员宇宙边界，预登记披露 |
| 行集 | T-1 rows 板块 ∪ 当日试盘归属行集（board_attribution 四路） | 用户裁决 3 |

## 三、判据表（方案 B：竞价先手子集，语义诚实）

枚举（从高到低，命中即定档；node=None=不贴标回落收盘定档）：

```
auction_wzs    竞价先手
auction_ice    竞价冰点（盘中未定）
auction_strong 竞价强承接
unknown        不可判（原料缺，绝不伪 0）
```

记号：`n0a`=板块竞价涨停家数（宇宙=board_index）；`n1`=T-1 封板家数；
`prom_a`=昨日封板池今日竞价涨停数；`first_a`=今日竞价涨停且昨未封板数；
`leader_sealed`=T-1 龙一今日竞价涨停（True/False/None 不可考）。

1. **auction_wzs 竞价先手**：prev_node∈{转弱,退潮} 且 n1 不可考不判、n0a≥n1
   且 prom_a≥1 且（leader_sealed=True 或 prev_first≥1 且
   first_a≥max(2×prev_first, 3)）——v5 判据 1 输入竞价化，逐字同构。
2. **auction_ice 竞价冰点（盘中未定）**：prev_node∈{主升,发酵} 且 n0a=0 且
   leader_sealed=False。必须带「盘中未定」水印（开盘后才见分晓，不冒充收盘冰点）；
   leader_sealed 不可考 → 不判（unknown）。
3. **auction_strong 竞价强承接**：n1 不可考不判；n0a≥max(n1, 2)。prom_a 只披露不判。
4. **unknown 不可判**：n0a 不可考（快照/行情缺）或所涉判据原料缺；notes 原样透出原因。
5. 其余 → node=None（不贴标，前端回落 T-1 收盘节点）。

顺序：wzs → ice → strong → none。防通胀：昨日非弱势不贴先手（延续强归承接档）、
昨日非强势不贴冰点——延续 v5「转折强才是真强」哲学。

## 四、fail-visible

- 快照档缺 / 成员行情缺 / T-1 档缺：涉判据不命中并注记，绝不拿 0 冒充冰点；
  冰点判据硬门：板块成员行情非全可考（pctMiss>0）时 n0a=0 不可证伪，按不可考走；
  龙一竞价状态不可考（昨日强势且竞价 0 家）→ unknown（§三.2）；
- 「不可判」与「整档原料缺」两态不混用：unknown 仅限 ok 档内个别板块真不可判；
  整档原料缺（快照缺/宇宙缺，degraded）→ 整档不产竞价标（node=None，
  notes 保留原因），前端整列回落 T-1 收盘定档并在状态栏披露；
- 落库门：ok 固化；当日 degraded 不固化（快照窗口未关死，到位后重算，防污染）；
  历史日 degraded 固化（原料终态，避免每读重算）；
- 竞价快照迟采（>9:35 补采，至 9:40 止——此后现价已偏离竞价口径，不采）：
  `late` 标记落档，节点照算（快照 ts 披露）；超窗不落则该日池外成员 unknown；
- 冻结产物幂等覆盖（确定性输出）；补录/重算=删除对应文档后下次读自动重建；
- pct 缺失计数、matched/快照两源各自命中数进 meta 披露。

## 五、已知边界（披露，不改）

1. n0a/first_a 计数宇宙=board_index 单点归属；v5 rows.count 宇宙=day_leader_rows
   cands（产业树成分+池外昨日封板）——跨宇宙比较 n0a≥n1 存在成员差，边界如实在
   meta 披露（boardIndexUniverseN / prevRowCount）。
2. 9:26:35 快照价=腾讯源撮合价；matched 在池股以 KPL 竞价终值优先。
3. 竞价成交额仅作观察位披露，不进判据（方案 B 无资金锚分支）。
4. 快照时点缺陷：`market_quotes_auction` 落库时点虽在 9:26:35 之后，但源头行情缓存 300 秒刷新一次，多数日快照为
   9:20~9:24 虚拟匹配价（14 个交易日中 4 日为撮合后口径），a1 的板块竞价涨停家数因此偏低、断零不可证——a2 起冻结窗内
   改用撮合后行情并对断零设门（见 a2 预登记）。
