# 竞价龙头判据重写：form_tag 形态三分类（2026-11-20 晚用户裁决）

## 裁决链

1. **触发**：603030 全筑股份当日跌停开盘收盘，用户质疑「掉池=风险剔除为何还跟踪」→ 初裁「掉池全链不跟踪」→ 后经 600156/603324 两日对照实证推翻（掉池不跟=未经验证结论，**不实施**），掉池字段仅披露不作判据。
2. **002771 真视通样板**：竞价涨停 → 打开回落 → 委买不撤反增 + 竞价额 5 倍爆量 → 撮合 +1.04% → 回封涨停收盘。用户确认「承接型才是真正的竞价龙头」。
3. **参数裁决**（用户三点）：①打开=09:25 撮合价低于涨停价；②承接阈值按建议值（委买撤幅 ≤10%、竞价额末段加速 ≥2 倍）；③撮合涨幅 >-2%。
4. **旧判据退役**：中热板档 × jj_ratio 档位 × posture 姿态 × 板块均值门全部退役，form_tag 接入为选股单源。

## form_tag 判据（单源 `auction_strength.form_tag`）

| 标签 | 条件 | 语义 |
|---|---|---|
| `lock` | 竞价曾涨停（maxBidPct ≥ lim×0.99）+ 撮合=涨停价（pct0925 ≥ lim×0.99）+ 全窗撤幅≤50% + 封单厚度≥LOCK_THIN_RATIO(0.02)（2026-11-21 形态全集） | 锁死确认信号，可能买不进（603324 型） |
| `absorb` | 曾涨停 + 撮合价低于涨停价 + 委买撤幅 ≤10% + 竞价额末段加速 ≥2 倍 + 撮合涨幅 >-2% | **承接型买入主标**（002771 型） |
| `flee` | 曾涨停 + 打开但承接条件不满足 | 撤退型排除候选（600156-11-20/603030 型） |
| `None` | 未涨停 / 撮合终值缺（硬闸门 process 口径）/ 时间线缺 / ST 探测盲区 | 不可判，不硬判 |

**ST 过滤**（2026-11-21 用户裁决）：roster 出榜层剔除 names 含 ST 股（5cm 涨跌幅下形态语义失真），stFilteredN 计数披露；当日 8 只剔除。

**lock 撤单塔方守卫**（2026-11-21 用户裁决，阈值锚=002420 毅昌科技 11-20 天地板反例）：

- 002420 竞价 tick 实录：09:15:03 委买 4088万 → **09:15:14 瞬挂 5.95 亿涨停排单** → 09:15-09:20 阴撤至 5.56 亿 → **09:20:00 可撤单期最后一刻瞬撤 5.25 亿（-94.5%）** → 残余 3300 万单把撮合价顶在 9.97% 伪装锁死 → 开盘无承接天地板下杀。竞价额 09:20 后加速 792→3348 万（amtAccel=2.8，与真承接同形）。
- 守卫：lock 分支加全窗撤幅>50% → flee（002420 撤 94.4% 剔除；603324 真封单撤 20.2% 保持 lock）；dd 缺（时间线缺）不硬剔维持 lock。
- 当日验证重算：flee 55→56，002420 出榜，入选 2 只（002771 absorb / 603324 lock）。

**委买撤幅窗口**：竞价期打开事件（`_open_event`：曾涨停之后首次跌破涨停幅）时刻的委买额 → 末帧；竞价期未打开（撮合瞬间打开）→ 全窗峰值。09:15-09:20 可撤单期排单虚高（002771 峰值 5.8 亿撤至 09:20 后 3700 万）不进窗口。

**roster 出榜**：absorb 优先于 lock；类内 absorb 按撮合涨幅降序（浅回落者承接强）、lock 按末帧委买额降序（封单大者强）；每板前三退役（max_per_board 参数兼容保留忽略）；软上限 TRIAL_STRENGTH_MAX_PER_DAY 保留。硬闸门 process 口径（终值未到）下 form_tag 全 None → 0 候选 + `reason=form_undecidable_no_terminal`（判据需要终值，fail-visible 不伪装）。

## derive 新增原料字段（`auction_trial_derive`，纯库读零外呼）

- `maxBidPct`：竞价期最高涨幅（曾涨停判据）
- `amtAccel`/`amtTail`：竞价额末段加速比/末段增量（09:19→09:22 vs 09:22→末帧，3 分钟对 3 分钟；head≤0 不伪装倍数）
- `openTs`/`openZlAmount`：打开事件时刻与该时刻委买额
- 历史限制：11-19 前 `bidding_amount` 字段未启用 → amtAccel=None 不可判（fail-visible）
- 2026-11-21 形态全集新增原料（zlMaxDrawdown/zlTailGain/pctTailDelta）见下「骗炮形态全集」节

## 两日对照实证（判据区分度）

| 股票 | 日期 | 形态 | tag | 结局 |
|---|---|---|---|---|
| 002771 真视通 | 11-20 | 打开+委买不撤+额 3.8 倍 | **absorb** | 回封涨停 ✓ |
| 603324 盛剑科技 | 11-20 | 锁死封单 2.29 亿 | lock | 涨停（买不进） |
| 600156 华升 | 11-20 | 委买撤 79%、竞价额 0 | **flee** | 跌停 ✗ |
| 603030 全筑 | 11-20 | 委买 2.37 亿瞬消无承接 | None（竞价未及涨停幅 9.83） | 跌停 ✗ |
| 600156 华升 | 11-19 | 委买单边加单掉池 | None（掉池股终值缺，历史回放限制） | 回封涨停 |
| 603324 盛剑 | 11-19 | 掉池低开 -0.79% | None（同上） | 回封涨停 |

**掉池分析结论**（推翻「掉池=诱多剔除」叙事）：掉池本质=KPL 服务端对「竞价涨停守不住」的确认，非方向信号。11-19（发酵日）掉池 2/2 回封涨停，11-20（退潮日）掉池 0/79 涨停开盘——掉池的当日判别力取决于情绪周期。**情绪周期判定交 jev**（用户裁决），结构化判据只出形态标签。

## 当日生产验证（2026-11-20，terminal 口径）

```
selectedN=5 | absorb=1 lock=5 flee=55 None=122
002771 真视通  [absorb] rank1 撮合+1.04% 打开=09:24:05 加速 3.8 板=算力
603324 盛剑科技 [lock]  rank2 撮合涨停 板=半导体
002420 毅昌科技 [lock]  rank3 撮合+9.97% 加速 2.8 板=机器人
000838 *ST发展 [lock]  rank4（ST 补正 lim=5 生效）
300147 *ST香雪 [lock]  rank5
```

## 退役清单（红线 1/2：删除即退役，回退靠 git）

- `auction_strength`：tier_jj/jj_ratio/posture/board_amt/board_tier/BOARD_TIERS/TRIAL_TIERS/板块均值门 + auction_board_strength_line 叙事行
- 载荷：boardAmt/btier/jjRatio/jjtier/posture → formTag/rank/pct0925/openTs/amtAccel/boardTrialN
- 叙事：`竞价强度入选：jj_ratio…` → `竞价承接型入选：撮合 +X%，{时刻} 打开，竞价额末段 X 倍，板内排名 N` / `竞价锁死型入选：撮合涨停，板内排名 N`
- relay 徽章：「竞价强度」→「竞价形态」（tooltip formTag/撮合/打开时刻/加速比）

## 测试

- strength 36 个（form_tag 四分支/dd 双窗口/roster 形态选股/ST 补正/退役参数兼容
  + 2026-11-21 形态全集：thin 守卫/锯齿阴跌对倒披露不硬判/guardHits/marketRegime
  + limit_pct 委托公共函数直测）
- derive 39 个（absorb/flee 原料帧/_open_event 封板后首破/_amt_accel_unit
  + 锯齿/阴跌/对倒原料单测与缺帧 None）
- label 55 个（第三源 formTag 断言/叙事行/每板前三退役 + 空 rows 冻结往返）
- open_check 17 个（三帧 confirmed/破位/地板/失败退避/预算≤3 发/窗外/幂等/读侧
  + QPS 节奏门控/读失败上抛/open_missing 有效帧口径）
- scheduler 槽位合同 + schedule 包装 2 个；route openCheck join + marketRegime 透传
  + 读失败留痕 + 零龙头日温度计 3 个；服务层腾讯快照 buy1/force 直测 3 个
- route/relay/hygiene 同轮适配；全量 **5418 passed**（2026-11-21 评审修复后复核）
- 测试墙钟护栏修复（同轮）：test_bid_supplement_tencent_in_window /
  test_run_wires_trial_in_window / _trial_strength_setup / 并行相 env 补
  `_sleep_until_terminal_gate` no-op——原夹具窗内用例未 mock 闸门睡眠，
  凌晨（00:00–09:25:40 CST）跑全量会睡到闸门挂起（既有缺陷，非本轮引入）。

## 骗炮形态全集（2026-11-21 用户裁决）

### 裁决链

1. 守卫命中一律降为 flee（裁决 1）；假一字换手先披露不硬判（裁决 2）；
   盘初观测面用腾讯批量 3 发轮询，复用 trial_quote_supplement 基建闸门槽模式，
   预算登记（裁决 3）。
2. 阶段 0 阈值锚定只读统计（11-20 全量 183 试盘行 + kpl_bidding_series tick，
   零改动）：**无区分度项降级披露不硬定阈值**（红线 9 禁盲猜）——锯齿/阴跌/对倒
   三项均触发降级条款（证据见下），最终硬守卫仅新增封单厚度一项。

### 形态总表（实施后）

| 形态 | 机理 | 判据/守卫 | 归类 |
|---|---|---|---|
| 排单虚高瞬撤（天地板，002420） | 巨量排单 09:20 瞬撤伪装锁死 | 端点撤幅>50%→flee（2026-11-21 已上线） | flee |
| 打开不承接（600156） | 打开后委买塌/额不加速 | dd>10% 或 amtAccel<2→flee（已上线） | flee |
| 深低开诱多 | 拉高后大幅回落开盘 | pct0925≤-2→flee（已上线） | flee |
| 封单薄伪锁死（假一字厚度） | 残余薄单把撮合顶在涨停价 | **硬守卫**：last_amount/circulated_value < 0.02→flee（原料缺不硬判） | flee |
| 撤了再挂锯齿 | 端点撤幅小但峰值→谷底大回撤 | **披露不硬判**：zlMaxDrawdown 透传（无区分度，见下） | lock 保持 |
| 打开后末段阴跌（伪承接） | 打开后 pct 持续阴跌非回升 | **披露不硬判**：pctTailDelta 透传（正例锚反例，见下） | absorb 保持 |
| 对倒制造竞价额 | 额独涨委买不增 | **披露不硬判**：washRatio/zlTailGain 透传（真承接群重叠，见下） | absorb 保持 |
| 假一字换手分歧 | lock 但竞价换手高=封单背后有卖压 | 披露：lock 行 jjTurnover/thinRatio 透传 + lockTurnoverStats（裁决 2） | lock 保持 |
| 09:25-09:30 撤单盲区 | 开盘前一刻撤单生效 | 盘初 60s 观测面（auction_open_check，确认层只披露） | 确认层 |
| 情绪周期退潮 | 同形态退潮日结局不同 | 日级 marketRegime 聚合（退潮温度计，判定仍交 jev） | 温度计 |

### 阶段 0 分布快照与阈值推导（11-20，n=183 试盘行）

**封单厚度（硬守卫 LOCK_THIN_RATIO=0.02）**：曾涨停 57 行
last_amount/circulated_value 分布 min=0.00003 / P25=0.00043 / median=0.00153 /
P75=0.00296 / max=0.16109。锚点对：002420 残余 3348 万/流通 21.16 亿=**1.58%**
（伪锁死，天地板）vs 603324 封单 2.29 亿/流通 14.22 亿=**16.1%**（真锁死）。
两日全部真 lock 行厚度≥2.55%（11-20：000838 ST 3.32% / 603324 16.1%；
11-19：000889 7.64% / 000838 ST 2.55% / 002420 8.41%）——0.02 居伪锚之上、
真 lock 之下，两日非 ST 零误伤。当日命中 2 只均 ST（300147 *ST香雪 0.13% /
002323 *ST雅博 0.35%，出榜层本就剔除）；11-19 命中 1 只 ST（002872 ST天圣 0.60%）。

**锯齿 zlMaxDrawdown（降级披露）**：全市场 183 行分布 P50=0 / P75=0 /
P90=79.24 / P95=93.60 / max=98.00。lock 行 mdd：603324=43.2 / 000838=45.3；
002420=95.7（已被端点撤幅守卫剔除，非独立信号）。**目标形态「端点撤幅小+峰谷
大回撤」唯一在场实例=11-19 000889 真 lock（mdd=71.94，当日涨停池成员）**——
判据在目标人群无区分度（真锁死也大幅撤了再挂），硬定阈值=盲猜 → 降级披露，
lockMddMax 入 marketRegime 供积累。

**末段阴跌 pctTailDelta（降级披露）**：打开过 13 行（09:23→末帧首尾差）
min=-8.97 / P25=-2.87 / median=0 / max=3.39。**正例锚 002771=-8.97 为全场最负**
（打开 09:24:05 晚于窗起点 09:23，首尾差被打开落差主导非阴跌；open→end 变体
-8.83 同样无区分）→ 降级披露，待积累（后续可议打开后窗口/末帧vs后低变体）。

**对倒 washRatio（降级披露）**：打开过+额加速 13 行比值分布 P50=6.65 /
P75=12.84 / P90=30.61 / max=48.56；正例锚 002771=2.58（额 7211 万/委买增
2791 万）。高比值群（002579=48.6 / 000711=22.9 等）均已由既有判据 flee，
absorb 分支零确认伪正例。**11-19 回归实证：五只真承接股（000158 常山北明 4.18 /
002212 天融信 8.09 / 000815 美利云 6.0 / 301391 卡莱特 4.2 / 002683 广东宏大
4.21，均当日涨停池成员=回封）比值与正例锚重叠**——初拟 WASH=4.0 硬闸会误杀
发酵日全部真承接（11-19 absorb 7→2）→ 降级披露（红线 6 归因：题目设计无区分度，
非方案重设计）。

### derive 新原料（auction_trial_derive，纯库读零外呼）

- `zlMaxDrawdown`：委买时间线全窗 peak→trough 最大回撤 %（含可撤单期，锯齿
  语义全窗；空/峰值≤0→None）
- `zlTailGain`：09:22→末帧委买增量（≤0 保留原值；末帧≤09:22/锚帧缺→None）
- `pctTailDelta`：pct 时间线 09:23→末帧首尾变化（百分点；09:23 后无帧→None）
- state 计数：zlTimelineN / zlTailGainN / pctTailN（11-20：183/104/118）
- 历史日：11-19 前 bidding_amount 未启用 → amtAccel/amtTail=None（washRatio
  不可算）；zt_buy_amount/bidding_pct 在场日新字段可算（披露层，不影响选股）

### roster state / trialStrength 新字段

- `guardHits`={thin: n}（硬守卫命中计数，fail-visible）；
  `guardsDisclosureOnly`=[saw, slope, wash]（降级登记，非静默退役）
- `lockTurnoverStats`={n, median, max}（lock 行竞价换手，假一字分歧观察）
- `marketRegime`（退潮温度计，纯库行统计零外呼；everSealedN/lockShare/lockMddMax
  全行口径，dd/jjTurnover 分位 mapped 行口径）：everSealedN（曾涨停行数）/
  lockShare（lock/曾涨停）/ ddMedian/ddP75（mapped 行端点撤幅分位）/
  guardHitsTotal / jjTurnoverMedian（mapped 行竞价换手中位）/ lockMddMax（lock 行
  全窗回撤最大，锯齿积累锚）。随 selection 冻结档携带（label run 写入
  selection["marketRegime"]，读口 selection_out 自然透传）+ corpusState.
  trialStrengthState 完整 tstate；jev 喂养走既有结构化落库载荷（不进叙事行，红线 8）。
  空宇宙 absent 无 marketRegime；无 mapped 行分位 None 不伪装 0。
  **零龙头日也冻结**（评审 2026-11-21 P2-3）：空 rows+marketRegime 落冻结档，
  读口空行也透传（退潮温度计恰在退潮日不缺席）；限制：推送源缺席日
  （auction_push_missing 早退，第三源不单独触发既有裁决）温度计缺席，
  日级档独立落库需用户裁决（后续项 6）。
- trialStrength 载荷增量：全入选行 zlMaxDrawdown/pctTailDelta/lastAmount；
  lock 行 jjTurnover/thinRatio；absorb 行 washRatio/zlTailGain（缺=None）。
  排序/软上限不变（absorb 按 pct0925、lock 按末帧委买额）。

### 盘初 60s 确认观测面（backend/operations/auction_open_check.py）

- **触发**：collector（8001）run_jiuyan_loop 三槽 09:30:05 / 09:30:35 / 09:31:05
  （60s tick 粒度，同闸门槽模式）；窗门 [09:30,09:32) 窗外零外呼（重启补跑不
  伪造帧，错过槽=缺席披露）；同槽幂等不重发。观测面块置于龙头打标块之前
  （评审 P2-4：降低 jev 打标耗时/重试阻塞观测窗概率；残余风险见后续项 5）。
- **数据源**（裁决 3）：腾讯批量 qt.gtimg（get_auction_snapshot_tencent 增量
  buy1_price/buy1_vol 透传 + force 绕 TTL）；候选=冻结 selection roster 的
  absorb/lock 股（≤10，冻结缺档回退 roster 纯库读重算）。
- **频控预算登记（红线 10 轮询型源）**：QPS≤1（每槽 1 批；名义槽间隔 30s，
  跨 tick ≈60s；60s tick 同 tick 补跑连发 2–3 槽时由 lastCallAt（meta 持久化，
  重启仍生效）节奏门控保请求起始间隔 ≥1s，有界 sleep ≤1s 是节奏不是重试循环，
  评审 P1 修复）；日发数上限 3（requests_n 落 meta 弹前门控）；槽内无重试循环，
  失败下一槽自愈；连续 2 槽全失败→第 3 槽退避跳；计数 kpl_api_calls
  calls.tencent_open_check（失败请求同样计数）；测试全 mock 禁真调用（红线 7）。
- **观测字段**：现价 price / 买一量 buy1_vol（手，委买代理）/ 开盘价 open_price；
  买一额=buy1_vol×100×buy1_price（元，与竞价末帧委买额同语义可比）。
  有效帧=price+open 双在场（ok_n 与 _judge 同口径，评审 N10）；price 在场/open 缺
  → 帧 absent+open_missing（原始帧仍落库披露）。
- **确认判据（首版初值，披露层待观测积累）**：CONF_DROP=0.02（60s 内现价不破
  开盘价×0.98）+ CONF_FLOOR=0.5（买一额≥竞价末帧委买额×50%）；全有效帧满足→
  confirmed；任一帧违反→unconfirmed；零有效帧/取数失败→absent；floor 全不可判→
  absent+floor_undecidable（不伪装）。锚定 002771 型承接 / 002420 型崩塌。
- **落库**：hotlist_jev_auction_open_check（_id={date}:{code} 观测档 docKind=
  observation + _id={date}:meta 预算/槽态档）；单写者=collector 槽。
- **回灌**：leaders 读口 join openCheck（纯库读，缺档不渲染；读失败向上抛由
  读口 except 留痕 openCheckError，评审 P2-2：不静默转成「没有数据」）；
  **不改写 formTag/选股结果**（确认结论属买入确认层，首版只落库披露）；
  relay 页数据透传（API 增量字段，首版不做 UI）。

### 当日重算验证（2026-11-21 凌晨，纯库读）

- **11-20**：selectedN=2 零回归（002771 absorb rank1 / 603324 lock rank2，
  002420 已 flee）；formTags lock 4→2 / flee 56→58（thin 命中 300147/002323
  均 ST，出榜层本就剔除，非误伤）；guardHits={thin:2}；marketRegime：
  everSealedN=61 / lockShare=3.28% / ddP75=1.34 / jjTurnoverMedian=0.056 /
  lockMddMax=45.29。
- **11-19**：与改前 HEAD 代码 A/B 对照入选完全一致（6 只 absorb：301391/
  002197/000158/002212/002683/000815）；thin 命中 1 只 ST（002872）；
  lockMddMax=71.94（000889 锯齿反例披露在案）。

### 后续项（登记待积累，不在本轮）

1. absorb 存活率回灌 marketRegime（需历史积累）。
2. 锯齿/阴跌/对倒硬判阈值再议（样本积累后；阴跌可议打开后窗口/末帧vs后低变体）。
3. open_check CONF_DROP/CONF_FLOOR 观测校准（首版初值只披露不选股）。
4. relay 页 openCheck 徽章/marketRegime 温度计 UI（可选，首版数据透传）。
5. 观测窗与 jev 打标串行耦合残余风险（评审 P2-4）：打标首跑+重试极端耗时
   （~09:34）仍可挡第 3 槽→当日部分帧缺席（fail-visible 留痕）；彻底解耦需
   独立 asyncio 任务/定时器（改 scheduler 结构，待裁决）。
6. 推送源缺席日（auction_push_missing 早退）marketRegime 不落冻结档——日级档
   独立落库或第三源单独触发需用户裁决（既有「第三源不单独触发」裁决不动）。

### 评审修复登记（2026-11-21 reviewer 子代理，OK with notes 无 P0）

- P1 QPS 声明与实现不符 → lastCallAt 节奏门控（有界 sleep ≤1s）+ 头注/docs 同步。
- P2-2 read_open_check 内吞读错误 → 去掉内层 try/except，routes 留痕 openCheckError。
- P2-3 零龙头日冻结合同 → 空 rows 也冻结（防御性，codes=None 路径推送股恒在）；
  推送缺席日限制明示（后续项 6）。
- P2-4 串行耦合 → 观测面块前置 + 残余风险登记（后续项 5）。
- P2-5 服务层直测 → tests/services/test_kpl_auction_snapshot_tencent.py（buy1
  解析/缺字段不伪装/force 绕 TTL 仍写缓存）。
- N6 伞称措辞（全行/mapped 口径）；N7 开关单源委托；N8 limit_pct 委托缝直测；
  N10 ok_n 与有效帧口径对齐。N9（逐日 find 改 $in）不修：集合极小（≤11 档/日）
  且与既有逐日 trial-roster 读模式同规。
- 用户点名：涨跌停阈值禁硬编码——limit_pct 委托 backend/core/limit_rules.limit_ratio
  （公共权威源，与前端 StockUtils 同口径；ST 5% 探测仍走竞价链 row_basis/st_name_fix）。
