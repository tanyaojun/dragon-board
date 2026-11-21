# 竞价开盘涨幅占位零值事故归因与修复（2026-11-20）

> 状态：**已实施（P0+P1+P2 落地；P3 午盘执行后随单主链裁决整链退役，见 §10）**。
> 触发：11-20 早盘竞价试盘页「开盘涨幅」列 177/183 行为 0（用户报告「依然全部为0」）。
> 关联：`auction-trial-density-storage-fix-plan-20261119.md`（密度/存储，已生效非本次根因）、
> `auction-trial-residuals-solution-plan-20261119.md`（Type=7 终值权威裁决②）、
> `auction-leader-label-scheduler-fix-plan-20261119.md`（调度器 A/B/C，工作正常）、
> `auction-leader-trial-strength-source-preregistration-20261115.md` §13（强度输入裁决）。

## 0. 结论先行（根因三层，均库内实证）

**昨日密度/存储修复已生效**：11-20 窗内 tick 226（vs 11-19 仅 16），首 tick 09:15:03，
`bid_series_fail=0`。本次零值在**开盘涨幅供数链**，与密度无关：

1. **早盘无终值权威（设计缺口）**：`kpl_auction_matched`（Type=7）原仅 16:10 盘后一发
   → 早盘无档（11-19 档为 21:13 手工探针仅 1 行）→ derive 开盘涨幅独依赖 TDX 应急链。
   读口实证：`open0925N=0, open0925TdxN=183`。
2. **TDX 应急链取到占位开盘价并冻结（主因）**：
   - TDX 盘中当日棒 **09:30 连续竞价开始前 open=昨收占位**（603324 落库 25.19==prevClose，
     盘后重取 27.71=真开盘 +10%；000062 落库 19.77==昨收，重取 18.58）。
   - **`_BARS_CACHE` 无 TTL**（设计假设「历史日线不随时间变化」对当日棒不成立）：
     prev_pct 轮 09:15 起（open 未激活）已缓存早期宇宙个股日线含当日占位棒；
     09:25 后 open 轮 `use_cache=True` 命中「成功后零重拉」→ 永远读到占位价。
   - **「只填缺失不覆盖」**→ pct=0 当日冻结，后续轮/盘后回补均不自愈。
   - 数据指纹：177/209 只 pct=0 且 price==prevClose 精确相等；**177 只零值股全部首现
     09:15:03–09:25:01**（早期宇宙=被缓存）；**32 只正确值股全部首现 09:24:42–09:33:59**
     （晚期宇宙 09:30 后首取=真开盘）；`attempts_n=385=176×2+33×1`；全部取数 09:31:55
     完成（昨日拖到 10:48 → 昨日仅 44/342 零）。09:25–09:30 间 1 只新鲜取数同样占位
     → 占位是服务端行为，非仅缓存问题。
3. **下游放大（第三源选龙整源缺席 + 冻结）**：新调度器首跑 09:25:20（run_state 实证
   attempts=1 lastOk=true，A/B/C 正常）× jj_percent 11-19 切开盘涨幅语义 × TDX 占位 0
   → roster 公共门「jj_percent 均值>0」全板失败 → **trialN=0**（昨日旧链观测值过门，
   选出 002042/002272）→ 仅 push 源 4 只，C 冻结锁死全天。

## 1. 用户裁决（2026-11-20）

① Type=7 **增挂 09:26 早盘槽**（预算 ≤2 发/日不变）；② 第三源强度输入**改回**窗内
竞价观测涨幅；③ 今日 177 行占位零值**显式修复**。

## 2. P0：TDX 应急兜底修复（主因）

- `trial_quote_supplement.py`：**open 取数门 09:25→09:30**。09:30 前占位与真实平开
  不可区分→整段不取（缺席优于伪 0，§3.1），不做「open==prevClose 判占位」启发式；
  09:30 后首写即真值，「只填缺失不覆盖」保留不动（不再有害）。
- `tdx_daily_bars.py`：`fetch_daily_bars` 增 **`refresh_today`** 参数——当日 open 轮
  穿透缓存强制重取并更新缓存；prev-only 轮与历史日不穿透（历史棒定格，零重拉预算
  保留）。预算：最坏 +1×宇宙/日，仍在 KPL_PREV_PCT_DAILY_CAP(1200) 2×宇宙登记内。
- 展示口径不变（`tdx_bar_open` 应急标签/tooltip 业务语义已就位）；09:26–09:30 非池股
  开盘涨幅缺席披露（Type=7 早盘槽覆盖池股）。

## 3. P1：撮合终值早盘槽（09:26）+ Type=7 幻影退役、真源 App 源码定案

- `scheduler.py`：`_AUCTION_MATCHED_MORNING_AT=09:26`（撮合 09:25:00 完成后；实时端点，
  App 盯盘页早盘即用，残留文档源码依据）；16:10 保留**缺档/partial 档自愈**
  （`refresh_partial=True`：partial/truncated 档重采覆写；完好档跳过零外呼）。
- `schedule.py run_auction_matched_once(refresh_partial=…)`：缺档判定改 find_one
  partial/truncated 检查；早盘槽不动既有档（重启补跑安全=doc 存在性幂等）。
- 预算登记：≤2 发/日（≤MAX_PAGES 页），`_post_form` 全局 ≥2s 锁不变
  （`auction_bidding_direct.py` 头注同轮更新）。
- day 匹配守卫不变（实时端点防错档，review B1）。
- **首采实证推翻（2026-11-20 诊断探针，红线 9）**：Type=7 当前参数形态
  （DaBanList&HomeDingPan&Type=7&PidType=8）返回**水印占位行**（37 列全
  "kaipanla.com"，errcode=0/day=当日）——11-14 survey 探针本就 list 空，
  「Type=7=撮合终值」从未被真实数据验证，11-19 wiring 属未验证假设（违反
  「探针冻结列映射再 wiring」预登记纪律）。
- **真源 App 源码定案（2026-11-20 第二轮，用户指令「先从破译源码找答案」）**：
  KPL 竞价页=`MorningBiddingFragment`→`MorningBiddingModel`（默认 **g="0"(PidType)
  /h=4(Type)/i=1(Order)/d=20(st)**）→`ui0.b`→`j00.D1("HomeDingPan",
  "MorningBiddingList", PidType/Type/Order/Index/st)`；历史=`HisHomeDingPan`+Date。
  列映射=**APK assets/MorningBiddingDynamicQuota**（[5]竞价涨幅/[8]竞价成交额/
  [7]竞价换手/[12]实际流通/[16]状态）+`ui0.d`（indexDatas=原始行数组）——与
  2026-11-16 MITM 冻结的 MBL 17 列合同**完全吻合**。即：终值权威源=本采集器
  已在用的 **MorningBiddingList**（Type=4 PidType=0 Order=1），09:25 撮合后
  col5/8/7 冻结为撮合终值；col2 价/col3 实时涨幅仅 09:30 前=开盘价/开盘涨幅。
  「盯盘 Type=7」纯属幻影（BiddingZTlQuotaPresenter 是另一页「竞价涨停额度」，
  其 k=18/m=8 默认亦非 7；survey 的 Type=7 归因无源码依据）。
- **终值语义本地实证（零新增外呼）**：今日 raw 冻结快照 fetchedAt=09:26:20，
  与 TDX 09:30 后真开盘涨幅重叠 32 股**逐值吻合（±0.02pp 零偏差）**；
  603324 price=27.71/pct=10、000062 price=18.58/pct=-6.02 均与 TDX 真值一致。
- **供给形态（单主链零新增外呼优先）**：①**投影**——labeling 链每日 ~09:26 已落
  `kpl_morning_bidding_raw` 冻结快照，fetchedAt≥09:25 即纯库投影为终值档
  （`project_matched_from_mbl_raw`；<09:30 快照 price 在场，≥09:30 price 缺席披露）；
  ②**直采兜底**——raw 缺档/撮合前快照/day 不符时直请 MorningBiddingList
  （≤2 发/日预算不变）。source=`kpl_mbl_postmatch_terminal`，mode/snapshotAt/
  priceValid 落档披露。derive/relay 源标签 `dingpan_postmatch`→`mbl_terminal`
  （「MBL撮合终值」）同轮同步。
- **掉池股早退值=App 同屏口径（口径裁决，待用户追认）**：App 自身竞价页对掉池股
  亦显示早退值（全面对齐不超 App）；原残留 3「Wzs 19.25M 差异」=Wzs 另源，不在
  对齐范围。002652 类早退锚（早退 9.77% vs 真开盘 0.00%）作为口径披露保留，
  不再作「不得用 MBL」的依据（该裁决前提=存在更优 Type=7 源，已被证伪）。
- **行键守卫（同轮落地）**：非 6 位数字码行一律拒收→
  `parse_error:no_valid_code_rows`（样本留痕）零写入；既有两档水印垃圾
  （11-19/11-20，键="la.com"）mongoexport 归档
  `data/backups/kpl_auction_matched_watermark_garbage_20261120.json` 后单集合
  显式 drop（红线 4；derive 未受污染——垃圾键不匹配任何真实 code）。
- 早盘槽保留（常态投影零外呼；直采兜底 day 守卫+行键守卫双护栏）。
  探针预算披露：今日共 4 发（10:51 day_mismatch / 10:54 水印档 / 诊断探针 /
  11:05 重启验证），超登记 ≤2 两发，原因=补完残留 3B 预登记探针（列映射冻结
  从未竟）+行键守卫生产验证，登记于此；明日起回归 ≤2 发/日。

## 4. P2：第三源强度输入改回窗内竞价观测涨幅

- `auction_strength.py`：roster 强度输入（公共均值门 + tier_jj + jj_ratio）=
  `bid_observed=fnum(percent)`（derive 行末帧观测涨幅；掉池股=掉池前观测，过程量
  口径披露）；`tier_jj(r, jp=…)` 显式传参（缺省读 jj_percent 保历史合同，显式 None
  不回退）；state 披露 `meanGate="board_bid_observed_mean>0"` +
  `strengthInput="percent_observed_last_frame"`。
- jj_amount 仍走 trio 投影竞价成交额（语义未变）；jj_percent 开盘涨幅展示链不动；
  run()/读口共用单实现自动同口径；调度槽/窗上界/C 冻结均不动。
- 预登记 §13 同轮增补（门禁本义=survey 观测口径，恢复而非新判据）。

## 5. P3：今日占位零值显式修复（已退役——2026-11-20 单主链裁决，见 §10）

- `scripts/backfill_auction_price_tdx.py` 增 **`--repair-placeholder`**：仅覆写
  pct==0.0 且 price==prev_pct 档昨收的行；修复源=`fetch_daily_bars(use_cache=False)`
  网络重取（本地 lday 盘后可能未下载今日棒，11-20 实证缺）；src=tdx_bar 与 live 同源；
  band 校验镜像 live；重取前收与 prev_pct 档交叉核对（不符=除权嫌疑跳过披露）；
  审计落 `open_pct_state.repair`。**当日 15:00 前禁跑同规**（live archiver 盘中仍会
  为新宇宙股写 open_pct 整 map，$set 竞态真实存在）。
- 执行命令（15:00 后）：
  `.\.venv\Scripts\python.exe -m scripts.backfill_auction_price_tdx --repair-placeholder 2026-11-20`
- **今日展示修复=投影+P3 双路**：重启后 09:26 槽补跑从 raw（09:26:20）零外呼
  投影今日终值档（89 股；试盘页 183 行中 63 行命中）→ derive 即显真值
  （603324 +10.0@27.71、000062 −6.02@18.58、002771 +1.04、000678 +0.84 ✓）；
  非覆盖 120 行（含 leader 603030）占位 0 待 15:00 后 P3 修复。明日早盘
  09:26–09:30 非覆盖股开盘涨幅缺席披露，09:30 后 TDX 兜底真值。

## 6. 测试（零真实 jev/零网络，全 monkeypatch/假库）

- supplement：09:30 门三时点（09:00/09:26/09:31）+ refresh_today 传递（当日 open 轮
  True / prev-only 轮 False / 历史日 False）。
- tdx_daily_bars：refresh_today 穿透占位棒缓存并更新（假 TdxHq_API）。
- roster：开盘占位 0 不死锁第三源 / 观测缺即使开盘在场也排除 / tier_jj 显式 jp 三态 /
  meanGate 新标签；leader_label/route 夹具补真实 tick pct 列。
- matched：partial 档早盘槽零外呼 / 16:10 refresh_partial 重采覆写 / truncated 同规 /
  完好档零外呼；09:26 槽常量合同。
- backfill repair：仅覆写占位行 / 真平开重取确认仍 0 / 非零不动 / 无 prev 参照跳过 /
  前收不符与 band 越界宁缺勿错。
- 域套件 202 passed；全量 pytest 见 §8 实施记录。

## 7. 残留登记

1. **今日 leader 人群已冻结**（仅 push 4 只，trialN=0）：不 force 重跑（已烧 35k token，
   重跑属开火路径需预登记+预算确认）；P2 明日起生效。
2. **MBL 覆盖面与早退口径（Type=7 已定案退役，见 §3）**：终值档覆盖=竞价榜
   宇宙（今日 89/209），非覆盖股 09:26–09:30 缺席、09:30 后 TDX 兜底；掉池股
   早退值=App 同屏口径（待用户追认）；历史日 matched 回填可走 HisHomeDingPan
   MorningBiddingList&Date（源码依据 ui0.b，未实施，另立预登记）。
3. **TDX 当日棒 09:30 更新时点**为多日实证规则（11-19/11-20），非协议源码定案；
   若后续实证 09:30 后仍占位（节点差异），refresh_today+band 校验仍兜底，另立归因。
4. 历史日（11-18 及以前）open_pct 缺席/零值不追溯（当日披露口径不变）。

## 8. 实施记录（2026-11-20）

- 代码：P0（supplement 门+refresh_today / tdx_daily_bars 参数）、P1（scheduler 09:26
  槽 + schedule refresh_partial + direct 预算注）、P2（auction_strength 强度输入）、
  P3（backfill --repair-placeholder）。
- 测试：新增/改写见 §6 + 水印拒收例；域套件 202+25 passed；全量 pytest：
  5355 passed / 6 skipped，仅 1 例环境敏感用例（test_jiuyan_industry_stocks
  weekly_guard：写真实 logs/stocktree-当日.log 靠 mtime 判互斥，全量序内被
  在跑 :8001/测试序触碰致漂移；单跑通过，未触碰函数，与本改无关；首轮另 3 例
  同类单跑均过）。
- 文档：本文 + 预登记 §13 + 残留文档 wiring 条 supersede（红线 5 同轮）。
- 重启：:8000/:8001 盘中三次重启（10:4x 首载 P0/P1/P2 → 10:5x :8001 载日历
  滞后修正 → 11:05 双进程载行键守卫终版）；:8002 不动（推送链零改动）。
  09:26 槽补跑实证链：首跑目标错选 11-18（交易日历止于昨日）→当日直入候选
  修正后二跑命中今日→水印档暴露→行键守卫+归档 drop→终版重启三跑
  `parse_error:no_valid_code_rows` 零写入（status 结构化披露✓，集合不存在✓）。
  :8000 读口 /auction-trial 正常（今日 pct0925 仍占位 0，待 15:00 后 P3 修复）。
- P3 数据修复：11:56 午盘休市段经用户裁决放行执行（--lunch-break 旗标），
  177/177 占位行修复成功（writeOk=true）；**12:08 随单主链裁决（§10）整链退役**，
  修复值连同 open_pct 字段归档后 $unset（今日展示改由 MBL 投影 63 行真值 +
  120 行缺席披露）。
- 提交：main 单提交（18 文件，仅本轮明确路径；协作者 kpl_collector_service 等 3 文件不混入；hash 见 git log，避免自引用漂移）。

## 9. 第二轮实施记录（2026-11-20 午间，Type=7 真源定案）

- 用户指令：「type=7源，先从KPL APP 破译源码中找答案」→ 源码证据链定案（§3）：
  真源=MorningBiddingList（竞价页默认 PidType=0 Type=4 Order=1 st=20），
  列映射=assets/MorningBiddingDynamicQuota+ui0.d，与既有 MBL 17 列 MITM 合同吻合；
  Type=7/DaBanList 幻影退役。**零新增外呼**（终值语义用今日既有 raw+TDX 真值
  32/32 对拍实证；未发任何验证探针——源码+既有数据已足）。
- 代码：`auction_bidding_direct.py`（fetch 参数/行键 info、投影函数、price 时点门、
  source/mode/snapshotAt/priceValid 落档、collect 投影优先）；`auction_trial_derive.py`
  （mbl_terminal 标签+头注）；`relay_page/index.html`（SRC 映射/状态行/注释）；
  `schedule.py`/`scheduler.py`/`auction_window_check.py`（④对拍改开盘涨幅/价判据）/
  `auction_leader_ammo.py`/`kpl_daban_archiver.py`/`backfill_auction_price_tdx.py` 措辞同步。
- 测试：matched 族改写（MBL 参数/info 键/投影零外呼/撮合前拒投影/≥09:30 price 缺席/
  day 不符兜底/水印守卫留存）+ derive/relay 标签更名；域套件 230 passed；
  全量 pytest：5357 passed / 6 skipped（仅 weekly_guard 环境敏感例，单跑过，同 §8）。
- 重启与生产验证：11:40 双进程重启（:8002 不动）；09:26 槽补跑=**零外呼投影**
  （mode=mbl_raw_projection，n_rows=89，priceValid=true，snapshotAt=09:26:20）；
  读口 /auction-trial：open0925N=63/TdxN=120/MissingN=0，mbl_terminal 63 行真值
  （603324/000062/002771/000678 逐值核对✓）；非覆盖 120 行待 P3。
- 提交：main 单提交（hash 见 git log）。

## 10. 单主链裁决（2026-11-20 午间，用户：「单一数据源，只用真源 MorningBiddingList，其他兜底替代源请删除」）

**裁决**：开盘涨幅/竞价终值（jj_percent/pct0925/p0925）唯一权威=MBL 撮合后冻结快照
（kpl_auction_matched ← MorningBiddingList）；TDX open_pct 应急兜底链**整链删除**
（红线 1：新源上线即删旧源，数据 drop + 代码删除，回退靠 git）。

**裁决依据（2026-11-20 补充认知修正：TDX 补源属时间窗证伪，非新增损失）**：
TDX 当日日线棒的 open 需开盘后才成形（refresh_today 也刷不出未生成的字段），
可用时刻天然晚于 09:26 龙头选出截止线；它在实时决策窗内实际产出的是占位零值
（今日午盘 repair 177 行即是「有值但值假」——比缺席更坏，§3.1 缺席优于伪 0）。
历史回补也不该用二手口径（应与实时终值同源 MorningBiddingList）。**被删的源在
决策窗内本就不可用，非覆盖股缺席不是新增损失**。标注：TDX open 最早可用时刻为
**结构性推断，未实测**（09:30 连续竞价开始后成形；结论不依赖精确秒数——只要
晚于 09:26 截止线即证伪其实时资格）。

**代码删除/改写**：
- `trial_quote_supplement.collect_prev_day_pct` → **prev-only**（open 取数门/顺带取数/
  bandSuspect/openNoBar/refresh_today 全删；prev_pct 昨涨幅非开盘替代源，保留）。
- `tdx_daily_bars.fetch_daily_bars` 删 `refresh_today` 参数（open 链删除后无消费者）。
- `scripts/backfill_auction_price_tdx.py` + `test_backfill_auction_price_tdx.py` +
  `test_tdx_daily_bars_refresh.py` 删除（单路径显式 rm）。
- `auction_trial_derive`：open_bar/ob 回退分支删除；jj_amount/jj_turnover 旧链
  legacy_fallback（MBL冻结→bid冻结→序列末帧）双轨删除（投影无该股=缺位 None）；
  frozen 构造删除；bid_frozen 瘦身仅 plate join；open0925TdxN 计数器删除；
  price 半缺位防制保留（pct 缺=整行缺席）。
- relay 页头状态行 `MBL撮合终值 X/缺 Y`（/TDX 段删除）；archiver/schedule/scheduler/
  migrate 注释同步。
- **保留边界（非替代源）**：trio 投影层（auction_bidding_facts，11-19 裁决单一投影层；
  socket pid8 与 HTTP MBL 双通道**逐值同源**，非替代源）；pct0915/首加/峰值/末帧/
  start/end=pid8 试盘过程观测列（试盘页本体数据）；prev_pct 昨涨幅（独立列）。
  trio 内腾讯补源（sup_live_only）是否清退另待裁决。→ **已裁决清退
  （2026-11-21，红线 1/2）**：apply_trio 内 tencent_auction 特权分支整路径删除，
  投影值权威、缺席优于替代源（与本章 open_pct TDX 应急链退役同判例）。

**数据退役（红线 4）**：mongoexport --fields _id,open_pct,open_pct_state 归档
`data/backups/kpl_bidding_series_open_pct_tdx_retired_20261120.json`（5020 records，
带值档 11-19 n=342 / 11-20 n=209 含午盘 repair 177）→ $unset 两档。
**竞态实录**：首次 $unset（12:08）后旧 :8000 进程（11:40 版代码）12:11 轮重建
open_pct n=90 → 新代码重启后二次 $unset，45s 观察零重建 ✓。

**测试**：supplement open 族 5 例删除 + 单主链回归（真 open 棒也不写 open_pct）；
derive 4 例改单主链语义（缺席/残留字段不消费/半缺位/唯一权威）；label/route 夹具
open_pct 种子 → _seed_matched（kpl_auction_matched）；relay 断言 TdxN 退出。
域套件 201 passed；全量 5345 passed / 6 skipped / 2 failed——**2 失败属协作者在途
§3.14(d) 订阅面重构**（test_relay_page_window/kpl_hy 断言旧 kplSyncStockSubscription
行为，relay HTML 含其未提交改动，非本轮触碰区）。

**生产验证（12:13 重启后）**：/auction-trial open0925N=63 / MissingN=120 / TdxN 键
不存在；src 分布 {mbl_terminal:63, None:120}；603324 +10.0@27.71 ✓、000062 −6.02@18.58 ✓、
603030（非覆盖）=None 缺席 ✓；open_pct 字段零残留。

**代价披露（用户裁决接受）**：非 MBL 覆盖股（今日 120/183，含 leader 603030）开盘涨幅
**缺席**（不再有任何替代源）；MBL 覆盖=竞价榜宇宙（~89 只/日）。历史日 matched 回填
可走 HisHomeDingPan MorningBiddingList&Date（源码依据 ui0.b，另立预登记未实施）。

## 11. 任务 A/B/C（2026-11-20 午后用户指令：测量/查证先行 → 分层出榜）

**硬约束**：竞价龙头必须 09:26 前选出。HisHomeDingPan MorningBiddingList&Date
仅用于补历史 matched 档，不在实时决策路径。

### 11.1 任务 A 测量：MBL 终值可用延迟（零新增外呼，既有库数据）

- 口径披露：matched 行内 end_time 恒 None（17 列无时点列）→ 延迟统计基于
  snapshotAt/fetchedAt（快照时点），非行内时点。
- raw 冻结快照 fetchedAt 相对 09:25:00 延迟（n=4 日）：11-17 **+235s**（09:28:55）/
  11-18 **+193s** / 11-19 **+197s** / 11-20 **+80s**（09:26:20）→ P50≈195s、
  P95≈235s，**全部晚于 09:25:40**（主因=调度：MBL 审计线程睡到冻结下界
  09:26:20 + 旧槽串行耗时，非服务端延迟）。
- archiver 09:25 段轮询间隔：名义 60s/轮（collect_mbl_frame_series 随轮一帧，
  窗 09:15–09:26、≤15 帧/日）；今日实测帧间隔 63–75s（11 帧）。
- **决定性实证**：kpl_mbl_series 今日 **09:25:34 帧 pct/amount 89/89 逐值吻合
  09:26:20 冻结档**（终值在 +34s 已全量可用）；09:24:29 帧仍盘前虚拟态
  （pct 10/62、amount 0/62）→ 服务端终值可用 ∈ (09:25:00, 09:25:34]。
- 结论：P95>09:25:40 触发用户预授权调度改动；但既有 60s 轮询已供撮合后帧，
  **无需加密轮询风暴**——新增 **09:25:35 闸门槽**（auction_matched_gate）：
  ①撮合后帧投影（常态零外呼）→②无帧直采兜底 ≤1 发（同参数无新源）。
  09:26 早盘槽 upgrade_gate=True 用 raw 冻结下界档零外呼升级覆写（净额更完整）。

### 11.2 任务 B 查证：覆盖率天花板（源码 + 数据，不盲探）

- 取数形态：fetch_morning_bidding_list st=100/页 × MAX_PAGES=5（容量 500）；
  今日 89 行单页 <100 = **末页即全量**，非截断。App 源码 ui0.b 默认 st=20 分页
  Index 递进（页大小客户端选择，榜单成员服务端定）。
- n_rows 逐日 89/93/111/114 变动 → 无固定条数上限；**63/183 = 服务端榜单成员制
  天花板，非取数没取全**。
- 603030 轨迹：11-18/11-19 raw 在场（9.79/9.86），11-17/11-20 缺席；今日帧轨迹
  09:15:10–09:19:59 在场 → **09:21:12 起掉池**，撮合帧（09:25:34）未重新收录。
  002652 反向：撮合前各帧缺席 → 撮合帧在场（早退值 -3.18，App 同屏口径）——
  撮合时服务端重排成员，掉池≠必然无终值，**终值候选只看 matched 快照有无该行**。
- 入选规则=服务端榜单逻辑（客户端源码不可见，如实披露）；ui0.b/j00.D1 无
  「超集参数」证据（Order 只改排序、PidType/Filter 为筛选芯片）→ **同源放宽
  取全不可行，不盲探**（红线 9）；非覆盖 leader（603030 类）由过程口径榜承接。

### 11.3 任务 C 实施：分层出榜（收敛只在排序/出榜层）

- 采集/存储宇宙保持 pid8 全覆盖（183），不动；掉池股保留（end_time/早退值/
  峰值衰减/首加→掉池时长本身是信号）。
- `trial_strength_roster(caliber=…)` 双模式单一实现（run/读口共用）：
  **terminal**=宇宙 MBL 覆盖子集（pct0925 在场），强度输入 pct0925 终值，
  均值门 board_terminal_pct_mean>0；**process**=宇宙全试盘行，输入 percent
  末帧观测（pid8 过程量），独立命名「试盘强度」，严禁混入终值列；
  trialStrength.caliber 逐行披露；process 态 terminalAbsentN 披露缺席不排除。
- **09:25:40 硬闸门**（label run）：窗内首跑睡到闸门再判口径（derive
  open0925N>0=终值到）；到→terminal；未到→process+selection.terminalGate
  显式「终值未到，X 只缺席」，不回退替代源。MBL 审计 join 预算受闸门时刻
  钳制（选择段≤09:25:40，审计线程独立归档 parallel_pending 语义不变）。
- **冻结前移**：save_frozen_selection 自 jev 标注后移至选择段立即执行
  （先于叙事；硬约束 09:26 前选出；force/load_failed/dry_run/codes 不覆写语义不变）。
- relay：逐行 tooltip 口径披露 + 筛选栏 alCaliberChip（终值口径/过程口径·
  终值未到 X 只缺席）；读口 roster 与打标链同口径判定（纯库读无闸门睡眠）。
- 预算登记（红线 10）：闸门槽常态零外呼，缺帧直采 ≤1 发/日；早盘槽升级零外呼
  （raw 缺档直采 ≤1）；全日直采合计 ≤2 发（既有登记不变）；无新请求参数。
- 测试：strength 口径 5 例 + direct 闸门投影 6 例 + label 闸门/冻结前移 4 例 +
  scheduler 闸门常量合同 + relay 口径披露 + route selection 透传；
  全量 pytest **5365 passed / 6 skipped / 0 failed**。
- 生产验证（12:55 重启链）：闸门槽补跑=帧投影零外呼（mode=mbl_series_gate_projection，
  89 行）→ 早盘槽 upgrade_gate 零外呼升级 raw 冻结档（snapshotAt=09:26:20）✓；
  /auction-trial 63 真值/120 缺席不变（603324 +10.0@27.71 ✓）；/auction-leaders
  selection 透传（今日冻结档为改动前产物 caliber=None → chip 不渲染 fail-visible ✓；
  明日首跑冻结将带 caliber 且 frozenAt≤09:25:4x）。今日 leader 不 force 重跑（冻结
  人群不动，明日全链生效）。
- 提交：main 单提交（hash 见 git log）。

## 12. 腾讯补源（2026-11-20 午后用户裁决：09:26 前补开盘撮合价/涨幅）

**裁决**：MBL 主源不变（§10 单主链），新增腾讯补源=MBL 榜外股开盘撮合价/涨幅，
09:26 前生效——终值口径榜覆盖扩到「MBL 榜 ∪ 腾讯快照」并集（603030 类掉池股
由此补齐：MBL 成员制不回收 + pid8 掉池断流双盲区，读数榜对拍实证真值存在）。

**红线 9 语义依据（非盲探）**：`get_auction_snapshot_tencent`（kpl_ranking_service，
2026-11-13 实测台账预登记 §5）：09:25–09:30 窗口内 qt.gtimg.cn field3 现价=竞价
撮合价（=开盘撮合成交价）、field32=涨跌%、field37=竞价成交额、field38=换手%。
旁证：本日 603030 全筑股份今开 2.11/昨收 2.34 → -9.83%（腾讯行情人工对拍）与
读数榜 jj_percent 逐值吻合。**窗口门 [09:25,09:30) 硬制**：窗外（16:10 自愈/
夜间补跑）零外呼——盘后现价=连续竞价价≠开盘撮合价，语义合同仅窗内成立。

**实现**：
- `supplement_matched_from_tencent`（auction_bidding_direct）：缺口=试盘宇宙
  （序列∪MBL raw）− MBL covered；批量 100 码/请求；缺价股缺席不猜（missing 留痕）；
  行合同与 matched 同形 {pct,price,amount,turnover,end_time=None}。
- 落库：kpl_auction_matched 增 `supplement_rows`/`supplement_state`/
  `supplementUpdatedAt`（MBL rows 主源不动）；**保留语义**：no_items/out_of_window
  不覆写既有补源行（早盘档不被 16:10 自愈清掉），supplement=None 整字段不动。
- derive：pct0925/jj_percent/jj_amount/jj_turnover 补源分支，
  `open0925Src="tencent_open"` 逐股披露 + state.`open0925SupN`；**主源优先**
  （同股 MBL 在场补源不消费）。半缺位防制不变。
- 槽位：仅 09:25:35 闸门槽 + 09:26 早盘 upgrade 槽启用（supplement_enabled=True）；
  16:10 自愈不启用。
- relay：KPL_BID_TRIO_SRC 增 tencent_open；页头「撮合终值 X（腾讯补 N）/缺 Y」；
  终值口径 tooltip「MBL撮合终值+腾讯补源」。
- 测试：补源函数 5 例（ok/窗口门/无缺口/分批/落库保留）+ 端到端 1 例 +
  derive 2 例（补源消费/主源优先）+ relay 披露；全量 **5374 passed / 0 failed**。
- **EOD 模式（同日用户指令：当日盘后补跑+重跑龙头）**：窗外 allow_eod=True 改用
  今开(field5)/昨收(field4) 现算 pct（两字段全天有效=开盘撮合价语义不漂移，
  603030 人工对拍实证）；field32 盘后=实时涨跌≠开盘涨幅不消费；amount/turnover
  盘后=全天累计≠竞价语义一律 None 不伪装；state.mode="eod_open_field5" 落
  supplement_state 审计。
- **EOD 额/换手=腾讯逐笔首页（2026-11-20 晚二次裁决：竞价成交额/换手也要补，
  池兜底取值不对改腾讯源）**：kpl_ranking_service.get_auction_ticks_page0
  （skill §1.4 实测：09:25 那笔=开盘集合竞价撮合结果、额单位元、首页按时间升序
  只取 page 0）；换手=竞价额/(流通市值亿×1e8)×100（MBL 同语义，603030 11-17
  26669214/2499813743=1.07 实证）；快照 item 增 float_mktcap_yi=_f(44)
  （skill 踩坑提醒二：44=流通市值 45=总市值勿反）。实证：002420 page0 首笔
  09:25:00 amount=33482756=pid8 09:25:05 冻结值/MBL 分毫不差；603030 首笔
  09:25:01 amount=32519320 @2.11。derive 补源股额/换手改**腾讯源独占**
  （open0925Src=tencent_open 时不再回退 trio 投影/池兜底——兜底值不对，
  逐笔缺→None 缺席披露）。
- 生产验证（逐笔版）：EOD 补源 **120/120 额+换手全量零缺席**（603030：额
  32519320/换手 1.17%，读口 jjAmountSrc/jjTurnoverSrc=tencent_open；
  002420/000678 走 MBL 主源不变），603030→-9.83 与人工对拍逐值吻合，
  读口 open0925N=183（MBL 63+腾讯补 120）/Missing=0；龙头 force 重跑 ok（4 龙头
  +3 板块 7 docs 全 ok，35160 tokens）：selection.caliber=**terminal**、
  terminalGate={terminal_arrived, coveredN:183, absentN:0}；终值口径榜
  terminalUniverseN=183/ExcludedN=0 但 selectedN=0——半导体/机器人两热板终值
  均值门过滤（补源 120 只多为低开/跌开，板内终值均值≤0；试盘虚高开盘低走=
  诱多形态被拦，过程口径与终值口径的实质分歧点）；labels 行 pct0925 读口暂未
  join（trial-only 行才有，现状设计）。提交：main 单提交。

## 13. 用户裁决（2026-11-20 晚）：KPL 直播推送龙头不排除行政桶

- **裁决**：推送通道龙头 board 命中公告/新股/其他/ST 等行政桶时**保留入标**
  （板块 doc 照常建、jev 照常判定）；第三源 trial 行政桶剔除不变。
- 背景：当日重跑暴露推送股 002242 九阳股份（家电→root 其他）被行政桶剔除
  （labelMissing=True）——推送是 KPL 编辑人工选择的龙头，行政桶归属不该截断。
- 实现：auction_leader_label 删除双源行行政桶剔除块（旧评审 P2-1 by_code 同步
  剔除随排除一并作废——推送股全保留后 overlap 判定天然不被排除干扰）。
- 测试：P2-1 例改写为 push_admin_bucket_retained（推送行政桶股保留入标、
  overlap 不重复、板块 doc 其他 segment=[603135]）；第三源剔除例不变。
  全量 5374 passed / 0 failed。
- 生产：002242 单股重跑（--codes --force，2 docs ok，9235 tokens）→ 五只推送
  龙头全齐（002242 choice=verylow_lt25，labelMissing=False）。

## 14. 用户裁决（2026-11-20 晚）：试盘结束=竞价结束语义（_capped_end）

- **现象**：trial 面板「试盘结束」大量显示 09:26:57（102/183 同值）。
- **归因**：该列原=观测末帧 ts（头注「观测首/末帧 ts，披露」）；MBL 主源 17 列
  无时点列（end_time 恒 None）→ 全走末帧回退；采集窗 [09:15,09:27) + pid8 3s
  重请求，在池股被观测至窗尾 → 末帧=窗尾 09:26:57（同值无信息量）。
- **裁决/实现**：竞价结束=撮合股 **09:25:00**（末帧≥09:25:00 → 显示撮合时刻，
  窗尾观测不计）；掉池/撤单股（末帧<09:25）保留末帧作**掉池时刻披露**
  （603030 09:20:52 锚）。`_capped_end`（auction_trial_derive）+ 头注同步。
- **生产**：分布 09:25:00×104（撮合，含 301348 09:25:05 撮合后早退）+ 掉池
  时刻×79（603030 09:20:52 等）；测试 derive 新例 2 断言；全量 5377 passed。
