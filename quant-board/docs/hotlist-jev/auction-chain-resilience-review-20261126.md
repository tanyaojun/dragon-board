# 竞价龙头采集打标链韧性复盘（2026-11-26 实盘断链事故）

> 定位：断点注册表 + 防线清单 + 运维手册。事故根因、修复与护栏均随 commits
> `cd4c553e` / `d75b96bd` / 本文档；冻结门护栏随 `auction_trial_derive.py`（见 §4 待办）。

## 1. 链条地图（采集 → 派生 → 打标 → 观测）

| 环节 | 进程 | 时间点 | 落库 | 断链形态 |
| --- | --- | --- | --- | --- |
| socket 竞价 tick 分笔 | 8002 | 09:15~09:26 推送流 | `kpl_bidding_series`（tick 文档，date+ts） | 推送断流/进程重启丢窗 |
| MBL 多页签帧档 | 8000 归档刷新器 | 窗 09:15~09:26，≤15 帧/日 | `kpl_mbl_series`（frames+tabs+tabCounts） | `frame_failed:{err}` 留痕于 scheduler 日志 |
| 打标链竞价直采 | 8001 label 槽 | 09:25:20（90s×3 重试） | `kpl_morning_bidding_raw` | attemptHistory 留痕 |
| 撮合终值 gate | 8001 | 09:25:35 一次性槽（重启补跑幂等） | `kpl_auction_matched`（rows+supplement_rows） | 档缺=派生全 None |
| 试盘派生+冻结缓存 | 读口（8000）/派生单源 | 09:25:30 地板+静默软门+09:28 硬门 | `kpl_auction_trial_frozen` | **缓存投毒**（输入未闭合时固化） |
| 龙头打标冻结 | 8001 | label 槽成功 attempt | `hotlist_jev_auction_leader_selections` | frozenAt 缺席 |
| 盘初观测三槽 | 8001 独立循环 | 09:30:05/35/09:31:05（sleep 30s） | `hotlist_jev_auction_open_check`（:meta slots） | 非 ok 槽/fetchError |
| 读口/前端 | 8000→8008 | 轮询 | — | 冻结档投毒 → 全列 `--` |

派生依赖闭合序：**gate 档（09:25:35+调度 tick）必须早于冻结门首读**；label 首试
（09:25:20）早于 gate 落档属设计内——硬闸门 process 口径 + 90s 重试自愈。

## 2. 事故时间线（2026-11-26）

| 时刻 | 事件 |
| --- | --- |
| 前夜 | `cd4c553e` 引入 tabCounts（整型键）；验证只跑 fetch 通路，未打真实 Mongo 落库路径；测试假库无 BSON 键位校验 → 缺陷入库 |
| 09:15~09:25 | 每帧采集崩 `InvalidDocument: key was 0`；帧档 0、raw 档缺（scheduler `frame_failed` 留痕但无人观察） |
| 09:25:20 | label 首试（崩盘期）失败 |
| 09:23 | 人工 CLI 补采一帧（124 行，首个带 tabs 帧） |
| 09:24~25 | 人工重启 8000/8001（新代码，8002 不动防 tick 断流） |
| 09:25:30+ | 冻结门首读：matched 档未落 → **全 None 派生结果被冻结缓存固化** |
| 09:26:32/33 | gate 槽补跑落档（222+257 补源）；归档自采帧 222 |
| 09:27:43 | label 重试成功冻结（retry 设计自愈实证） |
| 09:30~09:31 | 盘初三槽 3×ok 9/9 |
| 09:44 前后 | 用户发现前端开盘涨幅全 `--`、页签勾选禁用（实际数据在库，缓存投毒不可达） |
| 修复 | str 键 + 假库 BSON 断言（`d75b96bd`）；删冻结档重建 → 413/413 pct0925（终值 156+腾讯 257）；冻结门加输入闭合护栏 |

## 3. 断点注册表（根因 → 防线 → 状态）

| # | 断点 | 防线 | 状态 |
| --- | --- | --- | --- |
| B1 | 库写非串键 → 整档崩（pymongo 拒写） | 写库 dict 键一律串；测试假库递归 BSON 键位断言（pymongo 同行为） | **已提交** `d75b96bd` |
| B2 | 冻结缓存在终值档缺席时固化全 None（不可自愈的读口投毒） | `_freeze_due` 加 matched 在场门：缺档不冻结、保持实时派生、档落后自动冻结 | 修复完成**未提交**（§4） |
| B3 | 持久化结构变更未跑真实写路径验证（流程断点） | 运维手册 §5-R1：写库结构变更必须真实 Mongo 冒烟（tmp 脚本，用完即删） | 已入手册 |
| B4 | 代码变更后进程代码陈旧（无 --reload），旧进程继续跑崩盘代码 | 运维手册 §5-R2：改动持久化链→立即重启 8000/8001；窗口纪律见 R3 | 已入手册 |
| B5 | 帧采集失败仅日志留痕、无人观察（发现滞后 40min） | **早盘自检脚本** `backend/operations/auction_morning_selfcheck.py`：7 环一分钟内结构化报断点 | 已提交 |
| B6 | 页签粒度部分失败被整体 ok 掩盖（自愈失效） | union `partial` 标记 + 两处 persist 认定 | 已提交 `cd4c553e` |
| B7 | gate/label 槽撞重启 | done-set 重启清零 + run 幂等 + label 90s×3 退避（今日 09:27:43 自愈实证） | 设计既有 ✓ |
| B8 | 读口异常被裸 except 吞成合法缺席 | `mblTabsError` 结构化留痕（对齐 quote_err 先例） | 已提交 `cd4c553e` |

## 4. 待办

- **B2 护栏提交**：`auction_trial_derive.py` 当前含协作者在途 WIP（formTag 退役），
  按「提交不夹带」纪律护栏暂留工作树（已在运行进程生效）；其 WIP 落地后随同提交。
- 观测面增强（可选）：自检脚本接 8001 定时（09:26:30 一次性槽）+ 结果入当日档，
  由人跑命令升级为系统自跑；属调度变更，待用户裁决后实施。

## 5. 运维手册

**R1 持久化结构变更纪律**：凡改写库文档结构（新增/改名字段、键位形态），提交前
必须在真实库跑一次写路径冒烟（`tmp/` 脚本，验证后即删），假库测试不构成充分验证。

**R2 重启纪律**：改 `kpl_daban_archiver` / `auction_bidding_direct` / 派生与读口链
后重启 8000（归档+读口）与 8001（调度）；改 socket 协议层才涉及 8002。

**R3 交易窗纪律**：09:15~09:31 禁重启 8002（tick 断流不可回补）；8000/8001 窗内
重启会推迟 gate/冻结时序，非故障不重启。

**R4 早盘自检**（09:26:30 后执行，≤1 分钟）：

```powershell
cd D:\dragon-board\quant-board
.\.venv\Scripts\python.exe -X utf8 -m backend.operations.auction_morning_selfcheck
```

七环全绿=链条闭合；任一 ✗ 按该行 detail 定位（帧档→scheduler `frame_failed`；
终值档→gate 槽；trial poisoned→删 `kpl_auction_trial_frozen:{date}` 重建）。

## 6. 2026-11-26 链条终态（修复后实测）

tick 339 条无空洞；MBL 帧 09:23 手动补 + 09:26:33 自采（tabs 全）；raw 222 ok；
终值 222+补源 257；试盘冻结 413/413 pct0925；打标 s0925 @09:27:43 pushN=9；
三槽 3×ok n_ok=9。自检脚本当日实跑全绿。
