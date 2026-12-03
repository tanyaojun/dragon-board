# 竞价语料可读性检查登记（2026-12-03，AMMO 2026-12-03a）

> 性质：纯语料层修正（行内公式 + 精度统一），题面 hash 不动（vA8 引用字样全保留）。
> 缘起：用户裁决「竞昨比 JEV 可能看不懂，要改成计算公式；其他每个数据都仔细检查」。

## 一、本轮修正

1. **竞昨比行内公式**：`竞昨比 7.35%` → `竞昨比 7.35%（竞价成交量÷昨日全日成交量）`。
   派生口径已钉死（`kpl_ranking_service.derive_bid_ratio_prev_vol`）＝竞价成交量(手)/
   昨日成交量(手)×100，竞价量(手)=竞价成交额/(竞价价×100)、竞价价=昨收×(1+竞价涨幅/100)，
   与 relay 页 `kplDabanEnrichBidRatio` 逐字同口径（2026-10-28 用户裁决）；题面 vA8
   定义同字样，行内补公式后模型合读不依赖题面记忆。
2. **精度统一**（同物理量跨行/同行内精度一致，消「+10.02 vs +10.018」双精度矛盾锚）：
   - 同板试盘对比行：撮合涨幅/板均值 `{+g}` → `{+.2f}`（+10.018%→+10.02%、+4.6859%→+4.69%）；
   - 竞价行：竞价换手 `{g}` → `{.2f}`（0.5929%→0.59%），与竞价涨幅/竞昨比 2 位一致。

## 二、逐字段检查结论（未动项与理由）

| 字段 | 结论 |
|---|---|
| 首开/首加/最大/最终 | App 原名直读（MorningBiddingList 委买额观测序列）；行内语义解释**待窗内与 App 同屏核对**后可加——现纪律「只出原名不解释」是防伪造语义（勘察 §4 待办），非遗漏 |
| 委买额峰值 vs 最大 vs 涨停委买额 | 同物理量（zt_buy_amount 族）三个时点：窗内观测峰值（试盘行/过程事实行互证）与 09:25 匹配时点（竞价行）。三行时间锚齐（窗头/（HH:MM:SS）/行头 09:25），模型可自行定位；未加同源提示（避免开发注释进叙事，红线 8） |
| 撮合涨幅（09:24:52 时点） | vA7 正名语义：MBL 撮合冻结快照；<09:25 标时点、≥09:25 标「竞价全程匹配」，与竞价行「竞价涨幅 +10.02%（09:25 匹配价）」是两个机制时点，快照数值一致性为事实 |
| 板内第 5/21 排位 | 降序（1=最高，payload 层测试钉死）；行内未标方向——常识可推且板均值在场可交叉（第 5/21 高于均值 4.69% 自洽）。加「（降序）」待用户裁决 |
| 同板竞价对比「额」 | peers 段缩写沿用（段落前文已有「竞价成交额」全称锚） |
| 试盘行 0=缺席 vs 竞价行真 0=事实 | 两行口径不同是 review finding-8 有意设计，非缺陷 |

## 三、验证

- 测试断言同步：竞价换手 3 处（0%/0.6132%→2 位）、AMMO 戳 2026-12-03a；
  全量 `tests/hotlist tests/operations` 2552 passed + 6 skipped（1 处并发偶发重跑过）。
- 落库旧档 frozen 不重建；下次跑批（含 rebuild 路径）用新文案。

## 四、竞价行补「实际流通」段（2026-12-03b，同日第二轮）

- 用户裁决：竞价行加实际流通。零供给改动——`real_float`（2103 quotas 列 15，
  元）已随 `kpl_daban_pool.bid_items` 竞价日档流到渲染层，仅 `auction_bid_line`
  加段：段位=涨停委买额后，`实际流通 56.27亿`（603583 12-03 实弹）。
- 口径：当日实时实际流通（随竞价档刷新，非 T−1 冻结值），换手/成交额的分母锚。
- 缺席纪律：缺位/非正 → 段缺席不占位；**单独在场不触发行**（行门槛仍=六件套
  任一可读，防「只有市值」怪档出行）。
- 题面 vA8 无「实际流通」引用，hash 不动；AMMO 戳 2026-12-03b。

## 五、重跑语料冻结真因与历史档重建（同日第三轮）

- **用户盘后 rerun 看不到新文案的真因**：单只重跑语料冻结（auction_leader_label
  1467，2026-11-14b 裁决 / 11-30 扩展）——codes+force 重跑对晨间原件
  （corpusFrozen 或 ≤09:40 落档）复用 narrative/bidLine，防盘后终值 look-ahead。
  重跑永远重判答案、语料不重拼；代码更新只能经晨间跑批或 rebuild 入口生效。
- **历史档外科重建**：`rebuild_auction_bid_lines(2026-12-03, authorize_frozen_bypass
  =True)` 正式入口零 jev 落库：28 replaced + 28 removed，603583 竞价行新文案
  （竞昨比公式/换手 2 位/实际流通 56.27亿）已入库。
- **暴露 rebuild 入口缺陷并修复**：腾讯补源股（bidSource=tencent_auction，榜外
  股）数值只在 runner 内存不落库，盘后重建宇宙（日档+trio）看不到 →
  ①603080 行被误删（new=None→删行）②其他行 peers 段补源股只出名无值。修复：
  rebuild 删行分支加守卫——new=None 且 bidSource=tencent_auction → 保留原行
  （preserved_supplement_n，fail-visible 不丢晨间已取得事实）；测试补用例。
- **603080 行部分恢复**：竞价涨幅 +2.01%/成交额 498.0万取自 603583 晨间原件
  备份（data/backups/auction_leader_label_overwrites/2026-12-03.jsonl）peers；
  净额/换手/竞昨比/涨停委买额/实际流通盘后不可重采逐项缺席；bidLineRestored
  Partial=true + rebuildReason 留痕。
- **遗留待办修复（同日）**：①runner 组装时把腾讯补源 item 数值落库
  `corpusState.bidSupplementItem`（仅 bidSource=tencent_auction 时，原始 item
  无 ratio）；②rebuild 恢复链：重建宇宙注入各 doc 的 bidSupplementItem（日档
  +trio 看不到的榜外股可全量重建，主股行+peers 同源）；③peers 桶内序统一为
  晨间人群序（冻结档 rows 序，缺席退回 find 序）。测试：runner 落库断言 +
  rebuild 恢复链/冻结序用例；603080 真实档手工补落 bidSupplementItem
  （来源=晨间备份 peers）后 rebuild 幂等自洽且补齐同板对比段。
  603080 rebuildReason 已补完整留痕链。

## 六、列表三列 "-" 取证与 rerun 顶层 auctionPct 冻结（同日第四轮）

- 用户 21:20 页面重跑 603080 后列表三列变 "-"。覆写备份逐字段对比：
  **连板/开盘涨幅两列原本就是 "-"**（晨间原件 streak/pct0915/pct0925/openPct
  全 null：603080 无 MBL tick、当日未封板）；**真正变的只有竞价涨幅列**
  auctionPct 2.01→null。
- 根因：rerun 冻结复用分支只保留 narrative/corpusState/bidLine/bidLineState，
  doc 顶层 auctionPct 由 build_one 现算（bid_item.bidding_pct）——盘后窗外无
  腾讯补源 → None 覆写晨间 2.01。既有缺口，任何补源股盘后重跑都会触发。
- 修复：冻结复用分支配套保留晨间顶层 auctionPct（auctionBidPct）；测试
  test_frozen_rerun_keeps_morning_auction_pct；603080 现档 auctionPct 已按
  覆写备份实证值恢复 2.01（修复后 rerun 自洽保留）。全量 2555 passed。
