> **【已作废 2026-11-21】** 本方案（form_tag 三分类选股判据）经用户裁决退役：
> form_tag 不再参与选股（保留披露/风控/温度计原料职能）。生产判据换旧方案门链
> （中热额档 [2e8,5e8) + mid50_95 相对甜区 + 每板 jj_ratio 前三），回测证据与
> 实施登记见 `auction-criteria-comparison-preregistration-20261121.md` §12/§14。
> 本文保留为历史档案，不再更新。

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
absorb 分支零确认伪正例。（2026-11-21 五样本分析注：002579 的 flee 实为
打开窗 dd 10.53% 边界 + amtAccel head=0 双盲区误杀真承接（回封 +10.02%），
见「五样本 tick 分析登记」规律三；wash 降级结论不受影响——其证据为 11-19
五只真承接比值重叠，与 002579 独立；单例不改判据，红线 9。）**11-19 回归实证：五只真承接股（000158 常山北明 4.18 /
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
  日级档独立落库需用户裁决（后续项 6，已实施：hotlist_jev_market_regime 日档，
  推送缺席日独立派生落库）。
- trialStrength 载荷增量：全入选行 zlMaxDrawdown/pctTailDelta/lastAmount；
  lock 行 jjTurnover/thinRatio；absorb 行 washRatio/zlTailGain（缺=None）。
  排序/软上限不变（absorb 按 pct0925、lock 按末帧委买额）。

### 盘初 60s 确认观测面（backend/operations/auction_open_check.py）

- **触发**：collector（8001）run_jiuyan_loop 三槽 09:30:05 / 09:30:35 / 09:31:05
  （60s tick 粒度，同闸门槽模式）；窗门 [09:30,09:32) 窗外零外呼（重启补跑不
  伪造帧，错过槽=缺席披露）；同槽幂等不重发。观测面块置于龙头打标块之前
  （评审 P2-4：降低 jev 打标耗时/重试阻塞观测窗概率；残余风险已由串行解耦
  关闭——三槽挪独立 asyncio 循环，见后续项 5 实施记录）。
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

1. absorb 存活率回灌 marketRegime（需历史积累）→ **日档 outcome 块已预置
   （2026-11-21 用户裁决，后续项 6 实施）**：hotlist_jev_market_regime 日档
   outcome 块由盘后回填任务（auction_outcome，双口径 absorbSurvival/t1 溢价
   分位）增量更新，历史积累后回灌路径已通。
2. 锯齿/阴跌/对倒硬判阈值再议（样本积累后；阴跌可议打开后窗口/末帧vs后低变体）
   → **真伪例分布对照材料已产出（2026-11-21 批次 3）**：
   auction-disclosure-diagnosis-20261120.md（outcome join 真例 5/伪例 27 分位数
   对照；样本不足项自动标「待积累」不硬定阈值，红线 9）。
3. open_check CONF_DROP/CONF_FLOOR 观测校准（首版初值只披露不选股）→
   **校准表已预置（2026-11-21 批次 3）**：同诊断文档含 open_check 结论 ×
   sealedT 结局校准矩阵；生产观测档待首个交易日盘初槽运行后积累。
4. 【已实施 2026-11-21 用户裁决批次 4】relay 页 openCheck 徽章/marketRegime
   温度计 UI：行内徽章 confirmed 绿/unconfirmed 红/absent 灰（tooltip 三帧明细
   价/买一额 + 结论原因，缺档不渲染）；退潮温度计条读日档
   hotlist_jev_market_regime（曾涨停/lock 占比/纯排单占比/撤幅P75/换手中位/
   守卫/lockMdd/absorb 存活率），absent/pending 档如实披露；API 经
   auction-leaders nodeFilter.marketRegimeDaily 透传（读失败留痕不阻断）；
   纯展示层不改判据/选股；playwright-cli 真实浏览器验收留证（徽章三态+
   温度计实渲染截图）。
5. 【已实施 2026-11-21 用户裁决，串行解耦】观测窗与 jev 打标串行耦合残余风险
   （评审 P2-4）：三槽 09:30:05/09:30:35/09:31:05 从 run_jiuyan_loop 串行块挪至
   collector startup create_task 独立 asyncio 定时循环
   （run_auction_open_check_loop，同进程同 DB，单写者不变）；窗门
   [09:30,09:32)/同槽幂等/预算 ≤3 发/lastCallAt 节奏门控原样保留（单源
   run_open_check_once，tick 层只做槽位决策 _auction_open_check_tick 可测）；
   打标阻塞不再波及观测窗。开关仅 AUCTION_OPEN_CHECK_ENABLED（不再继承
   JIUYAN_ENABLED 门）。
6. 【已实施 2026-11-21 用户裁决，日级终值档】推送源缺席日 marketRegime 缺席：
   新集合 hotlist_jev_market_regime（_id=date，单源
   operations/auction_market_regime）为温度计**终值权威**。写路径 A：label run
   正常路径复用 tstate 聚合块（单源提取 compute_market_regime，selection 冻结
   档与日档禁第二套）；推送缺席早退日独立派生落库（derive+roster 纯库读零外呼）
   ——推送源缺席不再连带温度计缺席；终值未覆盖（matched 缺席/过程口径）→
   pending_terminal 披露档不落伪 0；序列缺席 → absent 档照落。写路径 B：
   outcome 块盘后回填增量更新（见项 1）。双份语义 docs 明示：selection 冻结档内
   marketRegime=盘中时点快照，日档=终值，两份写入时点不同非双源；读口/UI/jev
   消费日档。
7. 【已实施→裁决升级 2026-11-21】amtAccel 盲区锚点 002579：诊断脚本
   backend/operations/diagnose_auction_disclosure_variants.py（只读纯库读）输出
   两变体全场分布+锚点对照；derive 新增 _pct_low_after_open 原料（打开后 pct
   最低点，末帧回抽 rebound=末帧 tick pct−本值）。**同日用户裁决升级为硬判
   兜底**（002579 一进二证据链：11-19 首板昨涨幅 10.04% → 11-20 竞价深 V
   尾段爆量压价 → 回封涨停 +10.02%）：absorb 兜底 dd≤ABSORB_DD_RESCUE(11)
   + pctRebound>RESCUE_REBOUND_MIN(0.5pp) + amtTail≥RESCUE_AMT_TAIL_MIN(2e7)
   + 撮合>-2%；derive 行级 pctRebound 原料。两日重算零误伤：11-20 仅 002579
   新增（兜底 absorb rank1，撮合 2.55）；11-19 七只真承接全走主门不变。
8. 【已实施 2026-11-21】纯排单指纹聚合原料：derive 新增 amtAllZero 行字段
   （竞价额时间线全 0=True/有成交=False/历史日未启用=None 不硬判）+ state
   amtAllZeroN 计数 + marketRegime pureOrderN/pureOrderShare（曾涨停且全 0
   占曾涨停比）。
9. 【已实施 2026-11-21】pctGap 披露字段：derive 新增 pctLastTick（末帧 tick
   pct）与 pctGap（pctLastTick−pct0925，撮合缺 → None 不伪装）；掉池股末帧
   撑价假象量化（11-20 实测 600770 11.5pp/600520 9.97/002077 6.6/603931 5.4）。
   两变体全为披露层，不进 form_tag 硬判。

### 遗留清退与结局回填实施记录（2026-11-21 用户裁决批次 1/3/4/5）

**遗留清退（批次 1）**：
- 603030 旧判据 leader 档：hotlist_jev_auction_leader_labels `2026-11-20:603030`
  （旧判据时代产物，form_tag=None 跌停档）mongoexport 归档 data/backups 后
  单文档显式删除（红线 4），11-20 剩 8 档；
- trio sup_live_only 特权分支整路径退役（红线 1/2）：apply_trio 删
  source=tencent_auction 实测值优先分支——投影值权威（09:25:40 闸门后 MBL 全
  市场冻结=终值权威），腾讯注入项与普通项同语义，无投影 fact → 原样保留；
  与 11-20 open_pct TDX 应急链退役同判例（缺席优于替代源）；两份计划文档
  待裁项登记关闭（zero-trio §232 / open-pct §227）。

**结局回填双口径（批次 3，`operations/auction_outcome.py`）**：

- 候选人群（上限 30/日，三轨去重）：①selection 冻结档 absorb/lock
  （src=selection:<tag>，出榜主人群）；②roster 重算轨（src=roster:<tag>，
  当前 form_tag 判据口径重算，旧判据时代历史日冻结档 formTag=None → 本轨补齐，
  11-20 实补 002771/603324/000838）；③披露轨（src=disclosure:pctTailDelta，
  打开过股，真伪例对照人群）；
- 数据源：TDX 日线 fetch_daily_bars（offset=15 拿 T−1/T/T+1 三根 K）；
  **频控预算（红线 10）**：每股 1 发零重试循环；外呼配额按调用日
  （quota:{run_day} 弹前门控，日 ≤30 发，lookback 跨目标日共享）；目标日已 ok
  档不重取；absent/partial 档每 EOD 槽允许一次重取（自愈补 t1/补棒，有界）；
- **口径（买入锚=T 日 open）**：`sealedT` = T 收盘 ≥ limit_up_price(code,
  T−1 收盘)×0.99（涨停委托 backend/core/limit_rules 单一权威源，禁硬编码；
  0.99 容差同 form_tag）；`t1OpenPct` = T+1 open/T open − 1；`t1ClosePct` =
  T+1 close/T open − 1；
- 落库：hotlist_jev_auction_outcome（_id={date}:{code} 观测档 + _id={date}:meta
  预算档 + quota:{run_day} 配额档，src 全披露）；T 缺 K 线/停牌 → sealedT=None
  + absent（不伪装）；T+1 棒未出 → partial_t1_pending（次日照 lookback=3 自愈）；
  重跑聚合从库读全量档（不清空既有 outcome 事实，fail-visible）；
- 触发：15:30 EOD 槽挂 collector scheduler（`_AUCTION_OUTCOME_EOD_AT`，早于
  16:10 龙头 settle）+ CLI `python -m backend.operations.auction_outcome`；
  开关 AUCTION_OUTCOME_ENABLED（默认开）；测试全 mock TDX 零真实网络（红线 7）；
- 写路径 B：回填完成 → marketRegime 日档 outcome 块增量更新（absorbSurvival/
  t1 溢价分位，从库读全量档聚合）；**11-19 实测**：absorb 6 只存活率 16.7%、
  t1 开盘/收盘溢价中位 −4.16%/−5.98%（发酵日次日承接溢价为负=校准材料）。

**历史回填立项（批次 4 项 9）与 top95 提案（批次 5 项 10）**：登记于
`auction-matched-history-backfill-preregistration-20261121.md`（HisHomeDingPan
接口预登记 + 日 20 发预算 + 近 5 日试点一致性验证后才扩围）与
`auction-top95-strongopen-slot-semantics-proposal-20261121.md`（调研提案提请
裁决，不含实施；术语歧义显式列出）。

### 五样本 tick 分析登记（2026-11-21，600770/603931/002579/002077/600520）

11-20 竞价窗逐帧只读分析（kpl_bidding_series，窗口 [09:15,09:27)），五股
均被现行判据 flee 排除（600770/603931/600520 全窗 dd>50%；002077 深低开
pct0925=-2.48≤-2；002579 打开窗 dd=10.53%>10%——后者为误杀，见规律三），
结局四骗炮一真承接：

| 股票 | 委买形态（tick 实录） | 竞价额 | 末帧tick→撮合 | 收盘 | 定性 |
|---|---|---|---|---|---|
| 600770 综艺 | 爬坡式：1682 万起步 3 分钟匀速爬至 4.18 亿（09:18:12 峰）→ 100 秒撤至 1469 万（-96.5%），09:19:51 提前撤完（赶在 09:20 可撤窗关闭前） | 全程 0 | 10.02→-1.46（gap 11.5pp） | -8.56% | 纯排单诱多·爬坡提前撤 |
| 603931 格林达 | 顶格匀速阴撤：首帧 2.44 亿→匀撤→1100 万稳住（09:20:03 谷 1053 万）→缓升 1590 万，09:23:12 掉池 | 全程 0 | 10.02→+4.63（gap 5.4pp） | -1.27% | 顶格匀撤·撮合崩 5.4pp |
| 002579 中京 | 深 V 三段：1.65 亿（09:15:14 峰）→崩至 603 万（09:17:26，pct 阴跌 3.70%）→回抽企稳 6.4-6.8%（09:18-09:19）→尾段委买 800 万微增；打开 09:16:20 | 1235万→4700万 爆量（09:24:42-09:25:05 末 23 秒） | 1.07→+2.55（在池 gap=0；1.07 为 09:24:42 打开后最低，末 5 秒大单顶回） | **+10.02% 回封** | 尾段压价吸筹·真承接 |
| 002077 大港 | 顶格 1.42 亿（首秒）→阴撤至 2385 万（09:16:23）→打开 09:18:30→阴跌 4.13% | 952→2251万 尾段萎缩→0 | 4.13→-2.48（gap 6.6pp） | -3.39% | 顶格阴撤·尾段弃守 |
| 600520 三佳 | 首帧顶格秒撤：09:15:08 首帧 1.05 亿、09:15:14 即峰→匀撤 3 分钟→847 万掉池（09:18:09） | 全程 0 | 10.02→+0.05（gap 9.97pp） | -7.13% | 秒撤纯排单 |

**规律一（撤单节奏三型，守卫全覆盖零漏杀）**：002420 瞬挂边界撤 / 600770
爬坡提前撤 / 603931·600520·002077 顶格匀撤三型，全窗峰→端点撤幅全在
92-96.5%（实测 600770 96.48 / 603931 93.60 / 600520 91.96 / 002420 95.73 /
002077 95.36），四骗炮零漏杀。**口径注（复核）**：「>50% 守卫通吃」在全窗
峰→端点口径成立；002077 竞价期打开（09:18:30）后按打开窗口径 dd=27.1%
（≤50%），实际击杀守卫=深低开（pct0925=-2.48≤-2）——零漏杀结论不变，
击杀归因逐股如实登记。

**规律二（纯排单指纹，候选项 8）**：600770/603931/600520 竞价额全程 0——
曾涨停 + 竞价额 0 + 委买巨量 = 排单表演，tick pct 钉死 10.02 是残余排单撑出
的假参考价，掉池后撮合直接崩。现行靠 dd 间接覆盖；「曾涨停 + 竞价额 0 +
委买巨量」占比可作 marketRegime 退潮温度计聚合原料（纯排单占比）。

**规律三（002579 实锤 absorb 判据双盲区，候选项 7）**：002579 与 002771
同族（打开回落承接、回封涨停；002771 outcomeSealedToday=True 已核实），
但被 flee 误杀：

- 盲区 A（撤幅窗口规则）：全窗峰谷回落 96.3% 被「09:15-09:20 可撤期虚高不进
  窗口」规则豁免（该规则为保护 002771 而设）；打开（09:16:20）后端点
  dd=10.53%（实测 openZlAmount=1136 万→末帧 1016 万，dd=10.5286%）刚超
  10% 阈值 0.53pp → flee。
- 盲区 B（amtAccel 结构性失效）：爆量在 09:24:42-09:25:05（末 23 秒），
  09:19→09:22 head=0 → amtAccel=None → 判据 2 不可判——「head≤0 不伪装倍数」
  的 fail-visible 设计在「前段零成交、尾段爆发」吸筹形态上变漏判。
- 对照 002077（同为打开后企稳假象，尾段竞价额萎缩→深低开骗炮）：区分器=
  **竞价额尾段方向**（002579 amtTail=3764 万爆量 vs 002077 amtTail=0）。
- pctTailDelta=+1.48 被 09:24-09:25 撮合回抽污染（5 秒内 1.07→2.55 被大单
  顶回）——「打开后窗口/末帧 vs 后低变体」实锤：002579 打开后 pct 最低 1.07
  →末帧 2.55 回升，002077 最低=末帧 4.13 无回升。
- 处置（单例不改判据，红线 9）：登记为 amtAccel 盲区锚点，进诊断脚本观察
  「amtTail 绝对量」（amtAccel=None 但 amtTail 显著时视为爆量成立？）与
  「打开后 pct 最低→末帧回抽」两变体，样本积累后裁决。

**规律四（pctGap 披露候选，候选项 9）**：掉池股末帧 tick pct 与撮合 pct
落差（实测 600770 11.48pp / 600520 9.97 / 002077 6.61 / 603931 5.39；002579
在池 gap=0）=「末帧撑价假象」量化，捕捉「委买没撤、撮合已崩」的卖压吃穿
形态，与 dd 独立；作披露字段候选，与 end_time 掉池披露互补。

**数据复核（2026-11-21 只读，kpl_bidding_series + load_trial_rows）**：五股
派生字段与 tick 实录逐项吻合——002579 dd=10.5286 / amtAccel=None / amtTail=
3764.46 万 / pctTailDelta=+1.47905 / pct 谷 1.0682（09:24:42）→末帧 2.54725；
002077 amtTail=0 / pct 谷=末帧 4.12882（无回升）；纯排单三股竞价额全帧 0、
pct 钉死 10.01-10.02。收盘价（-8.56/-1.27/-3.39/-7.13/+10.02%）来自用户逐帧
分析（五股非当日 leader，无 outcome 落库档；002771 回封有 leader outcome 档）。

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

### 掉池机理 App 源码定案 + MBL 在池终值门禁（2026-11-21 用户裁决）

**掉池机理调研（红线 9 流程：先读破译源码，再实测证伪假说）**

App 破译源码定案（`.tmp_review/main_src/sources`，jadx Java）：

- `MorningBiddingFragment.mh()` L1260：`this.f0.addAll(bd0Var.b())` —— App
  竞价页列表**累积添加、从不清除**（唯一 `clear()` 在 L1551 `sh()`，仅日期
  切换）。**掉池股在 App 屏幕上永远保持最后一次快照行**——「掉池股早退值
  =App 同屏口径」的机制出处（源码行号级）。
- Model→Fragment→Adapter 全链无 remove/diff/过滤逻辑；条目 bean（`gk`
  extends StockBean）无「掉池/移出」状态字段——**服务端不下发掉池标记，
  掉池=服务端 MorningBiddingList 返回 rows 中该股消失**，客户端只能靠下次
  轮询感知。
- App 用 **3s HTTP 轮询**（`handPollTask` → `HomeDingPan/MorningBiddingList`，
  Type/PidType/Order/Index 参数化；非 socket）。Type 多口径 tab（4/5/6/10 ×
  PidType 0/1），带 9:15/9:25 时段空数据提示分支——竞价池按时段分口径。

服务端判据黑盒（统计证伪两个直觉假说，11-20 掉池 79 只）：

- 委买额阈值假说 ❌：79/79 掉池股末帧委买 <3000 万（最高 1820 万），但
  **在池股 104 只末帧委买 min=29 万、中位 103 万**——双端矛盾。
- 撮合跌出涨停幅假说 ❌：46 只掉池时 pct 已跌出，但 **33 只 pct 仍钉涨停幅**
  （600770 10.02/603931 10.02/600156 10.0）；反向 **002579 预撮合跌到 1.07%
  却在池至 09:25:05**——双向反例。
- 09:20 批量重算假说 ❌：掉池时刻分布 09:18-19 峰 37 只、09:15-16 早掉 21、
  09:23-24 晚掉 14、09:20 仅 3——非单时点。

**结论：掉池=服务端竞价池成员变更（多因素黑盒：撮合参考价+委托簿+时段
口径重算），阈值在服务端，「判据不可知」是源码级定案的事实。可靠观测定义
=服务端竞价推送面在撮合前停推该股（tick 断流，end_time<09:25）。**

**MBL 在池终值门禁（用户裁决：服务端竞价池本身即风控筛选，在池订阅股
选竞价龙头）**：

- 判据：`open0925Src == "mbl_terminal"`（服务端跟踪至撮合并冻结收录）才可
  入选，ST 过滤同层实施；腾讯补源股（tencent_open）=MBL 榜外二手资格+
  二手终值、src 缺位股一并挡外。
- 掉池解耦：掉池但被 App 同屏收录（mbl_terminal）保留资格——与「掉池仅
  披露」裁决不冲突（排除的是二手终值来源，不是掉池身份）。
- `mblGateFilteredN` 计数（仅对形态合格集统计：挡了几个真合格股）+
  trialStrength 载荷逐行 `open0925Src` 透传（fail-visible）。
- 两日真库重算零回归：11-20 入选 002579/002771/603324、11-19 八只不变；
  `mblGateFilteredN` 两日均未出现——形态合格集本就全部 mbl_terminal
  （KPL 竞价池=第一道资格筛选，形态判据=第二道），门禁防未来补源股
  碰巧合格误入。
- 影响：两日曾涨停 57 行中补源 45 只，形态合格 4 行全部 mbl_terminal。
- 测试：`test_form_tag_mbl_gate_blocks_tencent_and_missing_src` /
  `test_form_tag_mbl_gate_keeps_dropped_mbl_row` /
  `test_form_tag_mbl_gate_no_count_when_all_in_pool`（夹具 `_crow` 默认
  mbl_terminal，与生产分布一致）。
