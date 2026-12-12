# 直播源 12-11 全日缺席复盘与三项修复（2026-12-12）

> 12-11 早盘竞价龙头打标：直播源整源缺席（`auction_push_missing`），09:15
> 「竞价看龙头」播报（西安饮食/会稽山/诚邦股份/东信和平/荣联科技/二六三）实际
> 存在但未被归档。同日首板源 collect 层正常（17 只 num 空 → 15 只炸板未回封
> 经 TDX 逐只复核成立 → 剩 2 只，门禁后 1 只「东晶电子」入打标），非链路故障。
> 用户裁决（2026-12-12）：按 fail-visible 补洞 → httpx+总时长兜底 → 盘中自愈
> 顺序修复。

## 1. 根因链（库内实据）

| 环节 | 12-11 实况 | 对照（12-07~12-10） |
| --- | --- | --- |
| 晨跑 roster 耗时 `run_state.timings.roster_s` | **47.03s** | 2.14~2.28s（快档日 0.19~0.43s） |
| `kpl_live_daily.auctionPush` 投影 | 缺失 | 前四日均在（12-10 archivedAt=09:25:53） |
| items 归档 fetchedAt | 17:30:27（晚间标注链补） | — |

- 晨跑 09:25:35 子进程 → `roster_for` → `archive_morning_live` →
  `get_live_commentary(st=100)`（KPL ZhiBoContent）挂起 47s 后失败（无重试、
  首发不吃 2s 间隔等待），投影未落库 → 直播源全天缺席。
- **47s 归因**：urlopen `timeout=15` 只约束 TCP connect 与单次 read，任一阶段
  失败 ≤16s；47s 只能发生在 timeout 管不到的 DNS 解析（getaddrinfo，Windows
  多网卡排队可达 30~60s）等阶段。精确异常名未留痕（见 §2 断点）。
- 旁证：当日 08:30/08:51/10:18 三次 market quotes 120s 超时（同族网络挂起）；
  09:29:07 同主域 GET 200、17:30 ZhiBoContent 正常取回 58 条 → 瞬时故障自愈；
  12-10 同秒同接口 2.19s 成功 → 排除上游持续性限流（红线 10：轮询型源网络层
  瞬时故障，非频控惩罚）。

## 2. fail-visible 断点（修复对象）

1. `schedule.run_auction_leader_label_once` 子进程 `capture_output=True`：stderr
   仅在 returncode≠0 或含 Traceback 时上浮，fetch 失败 warning 与「直播源缺席」
   print 全部被吞，launcher 日志零痕；
2. `run()` 返回 result 无 roster 级失败信息（只有 provider 级
   `sourceStates.auction_push.reason=auction_push_missing`，与「归档缺失」不可分）；
3. 直播源缺席无当日自愈路径：晨跑 attempts=1 终态，投影缺口持续到 17:30
   （晚间标注链按合同只 merge items、不写投影）。

## 3. 三项修复（2026-12-12）

| # | 修复 | 落点 |
| --- | --- | --- |
| 1 | run 级 `rosterMeta`（source/reason/pushState，含补归档失败异常名）随 result 透传 run_state；个股档 `auctionPushState` 增 `pushState`；调度层成功路径透传 `stderrTail`（stderr 尾 400 字） | `auction_leader_label.py`、`operations/schedule.py` |
| 2 | `_post_form` urllib→httpx（trust_env=False，connect 5s / read 10s 分段收紧，全 KPL POST 家族共享，异常语义逐字兼容）；`archive_morning_live` 增 `fetch_deadline_s`（默认 12s）线程兜底覆盖 DNS 等无超时阶段，超时 reason=`fetch_failed: fetch_deadline_12s_exceeded` | `kpl_ranking_service.py`、`kpl_live_archive.py` |
| 3 | 盘中补归档重试槽 `run_auction_push_retry_once`：窗 [09:30,09:40)（st=100 窗内仍含 09:15 播报），投影在场零 HTTP 短路，当日幂等靠日档 `auctionPushRetryAt`（成败均不二试）；scheduler 独立 30s tick 循环 + status `auctionPushRetry`；开关 `AUCTION_PUSH_RETRY_ENABLED`（默认开） | `operations/schedule.py`、`snapshot_collector/scheduler.py` |

**频控预算变更（用户裁决 2026-12-11）**：直播取数 HTTP 由 1 次/日 → **2 次/日
上限**（晨跑 1 + 盘中重试 ≤1）。`kpl_live_archive` 头注同步。

自愈受益面：重试成功后试盘页来源芯片/叙事推送行/pick 补投链路当日恢复；
已定型打标档（晨跑人群冻结）不变，不回改。

## 4. 独立评审与修复（2026-12-12，subagent reviewer）

评审结论：需修后合入（1 blocker + 1 major + 2 minor + 2 nit），全部当轮修复：

| 发现 | 修复 |
| --- | --- |
| [blocker] 节流测试 mock 点仍挂 urllib.urlopen，_post_form 换 httpx 后全量 pytest 静默真连 KPL（红线 7；且 httpx 传输绕过 conftest 既有护栏体系） | 测试改 MockTransport 注入；conftest 新增 `_forbid_real_kpl_http_calls` autouse 护栏（拦 longhuvip.com，放行 MockTransport；TestClient/AsyncClient 不受影响） |
| [major] 「2 次/日」注释与最坏行为不符：零档重试链（90s×3）每次 attempt 的 roster_for 都会补归档 → 最坏 3+1=4 次/日 | roster_for 发 HTTP 前写日档 `auctionPushFetchAt`（成败均计），后续 run/重试链看到 marker 不再发（`pushState=fetch_already_attempted`）→ 晨跑侧 1 发硬上界 + 盘中重试槽 ≤1 发 = **2 次/日硬上界**，注释三处同步为准确口径 |
| [minor] deadline 泄漏线程「随传输层超时自然退出」表述不准确（DNS 阶段不受 httpx 超时控制） | 注释改为「随传输层超时或 OS 解析器超时退出；病理 DNS 挂起下线程生命期无硬上界（残余风险观察项，≤2 线程/日）」 |
| [minor] status `auctionPushRetry` 键无测试断言 | 补 status() 直调测试（__new__ + trading_date None 最小环境） |
| [nit] tick 测试 `_run` 泄漏事件循环；docstring「逐字兼容」措辞过强 | `_run` 改 asyncio.run；措辞改「主路径（2xx/4xx/5xx/重定向跟随）逐字兼容，重定向耗尽等边缘码有差异（调用方不依赖）」 |

评审确认正确部分：rosterMeta/stderrTail 透传链、httpx 主路径兼容、fetch_deadline
兑底、重试槽幂等与门控、测试隔离（零真实 Mongo/jev/KPL）。

## 5. 测试

- `backend/services/__tests__/test_kpl_ranking_service.py`：`_post_form` httpx
  语义 5 例（成功/HTTP≥400/unreachable 包装异常名/非 JSON 包装/客户端单例与
  超时配置）；节流纪律测试同步换 MockTransport（评审 blocker 修复）；
- conftest 新增 `_forbid_real_kpl_http_calls` autouse 护栏（评审 blocker：堵
  httpx 传输绕过 urllib 护栏体系的盲区）；
- `tests/services/test_kpl_live_archive.py`：deadline 超时/宽裕正常/关闭 3 例；
- `tests/operations/test_auction_push_retry.py`：重试槽 10 例（窗内归档+留痕、
  投影在场短路、retryAt 幂等、窗外、非当日、非交易日、开关、missing、failed
  且失败不二试、DB 异常结构化）+ scheduler tick 3 例（窗内一次/窗外零调/
  disabled 记 done）+ roster_for fetch marker 3 例（一次写入后同日零 HTTP、
  投影在场不写 marker、dry-run 不写 marker）+ status 暴露 1 例；
- `tests/operations/test_auction_leader_schedule_parse.py`：stderrTail 透传
  （含 rosterMeta）/空 stderr → None 2 例；
- `tests/operations/test_auction_label_scheduler_state.py`：start/stop 补第四
  task 接线断言。

全量 pytest 5822 passed（首轮修复后）；评审修复后再全量回归零失败，且全量
pytest 不再发起任何真实 KPL HTTP（节流测试改 MockTransport + conftest 护栏）。

## 6. 实弹验收（下一交易日）

- 核对 `run_state.timings.roster_s` 是否回归 ~2s 档（httpx 分段超时与连接池
  行为实弹验证）；
- 若晨间直播失败：确认 `rosterMeta.pushState`（含 fetch_already_attempted）
  落 run_state，09:30-09:40 重试槽 status `auctionPushRetry` 与日档
  `auctionPushRetryAt` 接力。

## 7. 遗留与不做

- 不做直播源打标档回改（人群冻结合同）；17:30 不补写投影（投影=晨间单点语义
  不变，重试槽已覆盖当日窗口）；
- 不做 DNS 预解析/缓存（httpx 侧 connect 段超时 + 12s 总兜底已封顶挂起时长）；
- 首板源无改动（12-11 行为全部符合 2026-12-08 预登记合同）。
