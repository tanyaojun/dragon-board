# 腾讯补源实时通道预登记（2026-11-26 用户裁决）

> 需求：09:15–09:26 竞价窗内 MBL 榜外/掉池股开盘涨幅与竞价成交额前端实时显示；
> 09:25:35 gate 冻结一次落库不变。落库结构与消费优先级见
> `auction_bidding_direct.collect_tencent_supplement_live` /
> `auction_trial_derive`（pct 链与 jj 链各一兜底分支）。

## 1. 通道设计

| 项 | 合同 |
| --- | --- |
| 采集 | 8000 `DabanPoolArchiver._tencent_live_loop` 独立 asyncio 任务，3s/轮（主归档循环 60s 粒度不满足实时）；采集器 `collect_tencent_supplement_live` |
| 窗门 | [09:15, 09:26) CST（对齐 MBL 窗）；窗外零外呼（含夜间/盘后补跑） |
| 宇宙 | 试盘宇宙（序列∪MBL raw）− MBL 帧并集成员（终值将归 MBL 主源，不重复轮询） |
| 落库 | `kpl_tencent_supplement_live` 单文档/日 latest 快照，rows 合并更新（单轮缺席股保留上次值 ≤3s 陈旧，不留 tick 史）；`pollN/snapshotAt/failStreak/nextPollAt/unparsed_n` 观测字段 |
| 行合同 | `{pct, price, amount, turnover, end_time=None}`（field3/32/37/38；与终值合同行同形） |
| 开关 | env `KPL_TENCENT_LIVE_ENABLED=0` 停任务（频控熔断，默认开） |

## 2. 频控预算（红线 10）

- 3s/轮 × 11min ≈ **220 轮/日**；宇宙 ≤~400 码、100 码/批 → **≤4 发/轮**；
- **日预算 ≤~900 发**（现状 gate/早盘两槽 ≤8 发/日的 110×）；
- 连续失败指数退避 10s→20s→30s 封顶（`nextPollAt` 落档，退避期零外呼）；
- 源=qt.gtimg.cn 行情批量读（与 App/行情软件同量级节奏），批拆失败单批隔离不重试风暴。

## 3. 语义边界（红线 9）

- [09:25, 09:30) field3/32/37/38 竞价撮合语义 = 2026-11-13 实测台账（预登记 §5），gate 终值沿用；
- **[09:15, 09:25) field3/32 = 虚拟撮合价、field37/38 = 虚拟竞价累计额/换手**（行情
  软件同屏口径；与 App 竞价页展示一致；板块金额聚合依赖额字段实时在场）；
- 快照仅在窗内采集落档（`snapshotAt` 时戳留痕）；历史日读口消费时其值=该日
  09:26 前最后快照，与终值差值=9:25:00 撮合前漂移，`tencent_live` src 逐股披露可辨。

## 4. 消费优先级（单主链不变）

- 开盘涨幅：`mbl_terminal` > `tencent_open`（gate 终值补源）> `tencent_live`（实时兜底）；
- 额/换手：`mbl_terminal` > `tencent_open` > trio 投影（额或换手在场才消费，
  全 None 不占位）> `tencent_live`；板块金额聚合因此不缺行；
- live 行永不被终值消费方读到为终值：gate 档落库后终值双源在场即胜出；
  两处兜底只在双源缺位时生效，`open0925Src/jjAmountSrc="tencent_live"` 结构化披露；
- 窗内过程口径（gate 终值档落库前，`kpl_auction_matched` 当日档缺位）：在池股
  开盘涨幅=序列末帧竞价涨幅（`open0925Src/jjSource="series_last"`，随流刷新，
  前端带 `*` 标记）；gate 档落库后本口径退役，双源缺席股保持 None 缺席披露；
- 终值/过程口径判据=`open0925TerminalN`（mbl_terminal+tencent_open 计数，
  tencent_live/series_last 不计），label/routes/open_check 三处消费点同源；
  窗内实时快照仅在撮合价更新后入档（采集器 pct 缺席不猜，unparsed 退避）。

## 5. 部署与验证

- 改动文件：`backend/operations/auction_bidding_direct.py`（采集器）、
  `backend/services/kpl_daban_archiver.py`（独立 3s 循环 + status.tencentLive）、
  `backend/operations/auction_trial_derive.py`（两处兜底分支）、
  `tests/operations/test_auction_tencent_live.py`；
- 测试：采集器窗门/宇宙减去/合并更新/退避封顶/BSON 串键 + 派生三级优先级/额兜底
  （5 用例，全假库零外呼）；
- 重启纪律（复盘 R2）：生效需重启 8000；竞价窗（09:15–09:31）内禁重启，建议
  盘后部署、次日早盘经自检脚本 + status.tencentLive 观测。
