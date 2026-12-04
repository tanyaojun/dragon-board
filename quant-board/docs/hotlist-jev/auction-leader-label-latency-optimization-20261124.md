# 竞价龙头打标链延迟优化（2026-11-24 用户裁决）

## 1. 病案（生产时间线解剖）

用户诉求：09:26 竞价试盘冻结选出龙头 → 09:35 前端才可见，耗时过长。

**11-24**（run_state `attempts=2`）：

| 段 | 时刻 | 耗时 | 根因 |
|---|---|---|---|
| 槽启动→冻结 | 09:25:57→09:27:31 | ~94s | 选股相（roster HTTP+MBL join 40s+派生），既有预算 |
| 板块 jev 8 发 | 09:27:44→09:28:06 | 35s | 串行 |
| run1 个股相崩溃 | ~09:28 | — | 异常退出（证据被 run_state 单槽覆写，无法归因） |
| run2 重启前置 | 09:31:08→09:34:00 | ~3min | 新子进程重取 basis/tencent/MBL join 40s 等 |
| 个股 jev 14 发 | 09:34:01→09:34:15 | 14s | 串行 |

**11-23**（更糟，整日损失）：jev 通道故障日每 doc 重试 5 次（睡 2+5+15+30=52s）≈**78s/doc 串行**，6 板块拖到 09:35:07 过窗上界 → `abandoned_window` 整日弃标、**龙头 0 档**（jev_client.JEV_RETRY_DELAYS 退避 × 串行 22 doc 最坏 ~28min）。

## 2. 裁决与实施（四项）

1. **派发硬截止（用户裁决：09:30:00 后不开火打标，必须赶在连续竞价开始前完成派发）**：
   `run(dispatch_deadline_hm)` 每 doc 开火前检查（仅当日 live 生效；越线 doc 不开火，
   `skippedDeadline` 披露、不计 degraded——未打标≠降级，不烧 token）。调度侧
   `schedule.py _AUCTION_LEADER_DISPATCH_DEADLINE="09:30:00"` 经
   `--dispatch-deadline` 传入。重跑路径（codes/force，不经调度传参）不受限。
   **已拆除（2026-11-30 用户裁决，见 §8）**。
2. **板块→个股流水线有界并发派发**：单池全局并发帽（`_label_pipeline`），
   `AUCTION_LEADER_LABEL_CONCURRENCY` 默认 12（上限 16）——jev 按调用计费
   无客户端频控，并发不增 token 只压墙钟；上限依据 typesafe 官方限流
   （组织级 100k tok/s + 80 req/s，docs.typesafe.ai/models §Rate limits；
   单发 ≈6k tok ≈1.4s，并发 16 峰值 ≈70k tok/s ≈11 req/s，不触发 429）。
   判答依赖序以板为粒度保留：板块档先派，涉入个股等该板判答回填后注入
   再派发，板块档不涉入个股（无板块档/未归属）即时派发不等板块相。
3. **单 doc 异常隔离**：`_label_pipeline` 逐 doc try/except，traceback 留痕继续
   （该 doc degraded，run 不弃）——防 11-24 式 run1 一崩全 run 弃、run2 重启烧 6min。
4. **run_state attempt 历史留痕**：`_label_state_mark_result` 逐次追加
   `attemptHistory`（读改写 $set，非原子但单写者=调度槽串行；dict 结果整包入档——
   两链 result 均 KB 级小 dict 且每日 ≤4 条，量有界）——失败证据不再被下一次
   attempt 的 lastResult 单槽覆写；**该函数被 theme_leader_label 链共用，theme 链
   失败 attempt 同步获留痕**（review P2-6 登记）。另 `run_auction_leader_label_once`
   返回值透传 `timings` 分段耗时（roster/sector_label/leader_label/total）供审计面归因。

## 3. 预期效果

- 健康日：09:27:31 冻结 → 板块+个股并发派发 ~20-30s → **~09:28 前端可见**（relay
  竞价龙头子视图冻结相 3s 轮询逐档渐进渲染）。
- 通道故障日：并发下重试周期并行化（22 doc/4 worker ≈5-6min 最坏），且 09:30:00
  硬截止兜底不再拖过连续竞价开始；越线 doc 宁缺披露（承接=手动 codes 晚补跑：retry_after 5min+窗上界 09:35 使调度层
  重试实际不可达，且 ok 恒 True 终态不再重试——review P2-4 登记，非本轮引入）。
- 单 doc 崩溃不再弃整日；失败 attempt 留痕可归因。

## 3.1 硬截止口径注（review P2-3）

截止=**开火时刻**；最后开火 wave 的完成可溢出至 09:30+（通道故障日最坏 ~78s，
退避周期决定，无可靠单调用时延上界），派发完成≠截止时刻——晚完成只延迟前端
可见秒级，无错口径数据（叙事/竞价数据在派发前已冻结）。

## 4. 测试

- label：并发池（默认并发>1/env=1 串行）、硬截止全挡外（pool+run 级零调用+
  skippedDeadline+不计 degraded）、单 doc 异常隔离 traceback 留痕。
- scheduler：硬截止常量合同（=09:30:00 且 < 窗上界 09:35 程序化断言）、
  attemptHistory 逐次追加不被覆写（lastOk 槽语义不变；abandoned 终态也留痕）。
- review 后补：并发上限截断（env=100→8）、backfill+deadline 不受限（历史日补跑
  不碰墙钟截止）。
- 全部零真实 jev / 零网络（红线 7，全 monkeypatch/假库）。

## 5. 复盘补丁：run1 崩溃证据链缺口（2026-11-24 追认）

run1 直接异常原因不可考——证据被三层吞掉：①子进程 stderr 尾部只进 run_state
lastResult，被 run2 成功覆写（attemptHistory 当时不存在）；②调度层失败分支无
任何日志落点；③collector 未配 logging，app 层 INFO 全丢，launcher 聚合日志
09:25–09:34 零痕迹（连 run2 成功结果行都没有）。唯一确定的旁证：崩溃窗口
09:28:06–09:31 个股相（叙事注入/派发前段），是通道失败护栏之外的非预期异常。

补丁（本轮提交）：①schedule.py 两链（auction/theme）失败分支（超时/非零退出/
解析失败）`logger.error` 留痕 stderr 尾部——launcher 日志事后归因不查库；
②collector_main lifespan `basicConfig(INFO)`（uvicorn 不加 root handler，安全
生效）——app 层观测不再盲；③attemptHistory（本轮主改动）永久留痕不再覆写。
四条新测试断言双落点（error.message + caplog）。

## 6. 11-25 晨间实测病案：个股相 9 doc 全灭（真凶待捕获）

现象：09:25:43 槽 run ok=true，但 okCount=7（全板块）、degraded=9、**9 只个股 doc
零落库**，前端竞价龙头空。attemptHistory/timings 已留痕（新代码生效）。

归因进度（红线 9：不盲猜）：
- 离线复现（真实 DB 只读 + 假 dispatch/parse）：9/9 通过 → 异常在**真实
  dispatch/parse/gate 路径**，非 build/注入/写库骨架。
- 手动重跑（真实 jev，冻结语料同日恢复，预登记包络内）：**9/9 ok**，前端读口
  `/api/hotlist-jev/auction-leaders` 已恢复 9 只 → 晨间失败为 transient 或
  时点相关，非确定性代码 bug。
- **真凶 traceback 不可考**：单 doc 异常隔离把崩溃转成 (False,0)+traceback.print_exc
  → 子进程 stderr；run exit 0 时调度层原丢弃 stderr → 证据湮灭。
- 候选假设（未验证，禁据此改方案）：parse_jev_response 对非 dict 答案值
  `a.get("type")` 可抛 AttributeError（上游瞬时畸形响应）；leader_label_s=3.29
  与真实调用时延吻合（调用发生后才抛）。

本轮根治（证据链，非方案重设计）：
1. `_label_pool` 收集异常身份 `errors={code: "ExcType: msg"}` → run 结果
   `docErrors` → schedule 透传 → **attemptHistory 永久落库**（不依赖 stderr）。
2. schedule.py 两链：子进程 stderr 含 `Traceback` 即 logger.error 上浮（无论
   exit code）→ launcher 日志可见。
3. 新增 3 测试：pool errors 身份、run docErrors 落结果、exit 0 stderr 堆栈上浮。

遗留待裁决（未实施）：晨间全灭后 ok=True 终态→调度不重试→整日需手动恢复。
09:30 硬截止下 5min 重试落在窗外无效；若加「失败 doc 快速重试（~90s，仍在
09:30 前）」需改 ok 语义（零 ok 龙头=run 失败）+重试节奏，属调度门控变更，
按红线须用户裁决。

## 7. 真凶锁定（2026-11-25，机制实证 + token 会计定位）

**真凶：`parse_jev_response` 对上游畸形 answers 抛 AttributeError。**

证据闭环（非猜测，红线 9）：
- **token 会计**：晨间 7 板块 usage 合计=25288=run tokensUsed，个股贡献 **0** →
  异常在 `_label_one` 提取 usage 之前（usage 在 parse 之后才返回）。
- **时延**：leader_label_s=3.29 与真实网络调用吻合 → dispatch 发生过，非派发前崩溃。
- **零落库**：9 个股档 MISSING（非 degraded）→ 异常在写库前；parse ok=False 会写
  degraded 档，故是 parse **抛异常**而非降级返回。
- **机制复现**：parse_jev_response 对 answers=list / dict 值=str/None/list 实测
  RAISE AttributeError（`answers.items()` / `a.get("type")`）；正常 dict ok。
- **transient**：手动重跑（同题集同通道）9/9 ok → 上游晨间瞬时返回畸形 answers，
  板块批次正常、个股批次畸形；非确定性代码 bug。

链路：上游畸形 → parse AttributeError → 单 doc 隔离吞成 (False,0) → 零落库零 token
→ okCount=7 全板块 degraded=9 → 前端空。旧 ok=True 终态不重试 → 整日手动恢复。

修复（补齐 parse 层既有 fail-visible 合同，非方案重设计）：
1. `jev_client.parse_jev_response`：answers 非 dict / dict 值非 dict → degraded
   `malformed_answers`（不抛异常），原始 answers 随 responseRaw 落档可审计；
   缺题仍 partial_answers（既有语义）。
2. `_label_one`（auction）/ theme_leader_label 同合同：raw_answers 非 dict 归 {}
   供下游 .get 提取，原始值原样存 modelAnswers（不丢真实输出）。
3. 配合本轮 ok=False 语义 + 90s 快速重试：畸形→degraded 档落库（前端可见降级态）
   + ok=False 交重试自动恢复，不再零落库整日手动。
4. 测试：parse 守卫 4 用例（list/非 dict 值/正常回归/缺题）+ run 级畸形端到端
   （degraded 档落库 responseRaw 留档 + ok=False）。

注：晨间个股原始响应已湮灭（degraded 档才存 responseRaw，旧版崩溃零写入），
具体畸形形态不可考；修复后同类畸形必落 responseRaw，下次可直接验形态。

## 8. 2026-11-30 二轮：晨间连日失败四根因收口（生产库实况驱动）

近几日实况（`hotlist_jev_label_run_state` + labels 集合）：11-23 整日 abandoned
（一轮已修）；11-25 个股相 9 doc 全灭（§7 已修，午间人工恢复）；**11-27 全部
24 doc（8 板块+16 个股）被派发硬截止跳过（tokens=0、run 标 ok=true→终态不再
重试）→ 全日零档，09:41 人工 CLI 抢救**；11-30 roster 只出 2 只（中热额档硬门
误挡主线板，同日用户裁决拆除、随 auction_strength 在途改动落地）且盘后重跑
被窗硬限制拒绝。

四根因与修复（全部生产证据，非猜测）：

1. **零派发 → ok=true → 持久层终态不再重试**（§6「遗留待裁决」项，本日用户
   裁决落定）：`run_auction_leader_label_once` 以 `leaderOkCount>0` 判 ok——
   选股缺席/硬截止全跳/全降级日交 90s×3 窗内重试自愈；lastResult 原样透传。
2. **重跑窗硬限制拆除（2026-11-30 用户裁决，替代 11-28 盘后重跑拆除）**：
   叙事/人群/板籍/强度一律晨间冻结原件复用（`is_morning_original` 判
   当日 09:40 前落档或 corpusFrozen；降级档叙事同为晨间真值一并冻结），
   窗外仅限冻结人群内 code，人群外 code 结构化拒绝
   （`code_not_in_frozen_selection`，防终值数据重排人群——11-27 000158 案），
   竞价窗内仍可补标；盘后重建档与全新盘后补档 origin 降 backfill 不入 live 锚。
3. **单股重跑板块档单成员覆写（数据破坏，11-27 归档实锤：国产算力/半导体
   segmentN=1 多次覆写）**：codes 重跑不再重建 ok 板块档（判答注入读既有档，
   预算 2 调用→1 调用）；仅缺档/降级板块以 `by_board`=人群全成员重建一次；
   by_board 输入自 rows（codes 过滤后）改 population_rows（过滤前全量）。
4. **关键路径压缩**（晨间子进程冷启动实测：market_facts_line≈62s[20 日历史
   分位逐日重算] + 腾讯补源恒 ≈30s[urllib 走系统代理 Clash，实测代理 13.5s
   vs 直连 6.7s，窗内撞 15s×2 超时] + lhb≈6s 串行 → 派发相位被推到
   09:28:30-09:31 贴线即跳全日）：
   - `kpl_ranking_service` HTTP 层改无代理 opener（项目 httpx trust_env=False
     同款纪律，`_http_get_text`/`_post_form` 两处）；
   - `market_facts_line` 增跨进程记忆档 `jev_market_facts_cache`（_FACTS_CACHE
     的 Mongo 镜像，同 stamp 键字节级同输出；17:30 题材链先算则晨间直读；
     读写失败回退重算）；
   - 龙虎榜事实（T−1 外呼）并入 `_prev_context_bundle` 线程并行，退出 join 后
     主线程串行段。

二层实测追加（同日 cProfile 定案）：market_facts 记忆档命中后 bundle 仍 90s+，
真凶两处——① `jev_label_jiuyan._div_event_list` 走 akshare 百度除权日程（上游
404 死链 + AGENTS 红线 10 akshare 永久作废），52 个历史日期各试一次 ≈55s/进程，
整链拆除、除权参考价因子回退原口径（恢复须新日程源用户裁决；`_adj_prev_series`
恒空表=既有「无事件/取数失败回退原口径」语义）；② `tdx_daily_bars` 每股从池头
重探节点（池头死节点每股白付 5s+10s 超时税）→ 健康节点粘滞（`_LAST_GOOD_HOST`
优先复用）。bundle 实测 100s+ → **32.1s**（market_facts 0s + day_leader_rows
25.8s + lhb 6.2s 并行段）。

5. **09:30 派发硬截止门拆除（2026-11-30 用户裁决）**：修复后正常日投影
   ~09:26-09:27 全部完成（bundle 32.1s 实测、端到端 dry-run prev_ctx 35.9s），
   但 TDX 节点健康/roster 规模/tick 相位无法保证 100%——按裁决改「宁产不弃」：
   deadline 机制整链删除（`--dispatch-deadline`/`skippedDeadline`），越线档以
   `computedAt` 自然披露（fail-visible 审计面不丢）；数据面无现价污染
   （腾讯补源仅 09:25-09:30 窗内、MBL 09:26:00 冻结地板）。调度窗上界
   09:35→09:45：给无内截止的重试链让路，仍保留午间重启补跑防线（D2）。

6. **MBL 冻结下界 09:26:20→09:26:00（2026-11-30 用户裁决）**：旧下界取实测冻结
   边界帧（series 09:26:20 帧与 raw 逐值相等），但撮合后逐股公布的实测完成上界
   更早——2026-11-19 `kpl_auction_matched` 净额最晚股 09:25:50 到齐（额/换手
   ~09:25:13 起分批；09:25:30 早冻结已被同日数据证伪）。新下界=上界+10s 余量，
   审计线程现采提前 20s，且与 join 预算终点（槽 09:25:20+40s=09:26:00）对齐；
   更早帧仍盘前虚拟态（09:24:51 帧 75 行 vs 冻结 89 行），下界前不归档盘前态。
   合同测试钉两侧：上界 ≤ 地板 ≤ 上界+10s。

预期：正常日派发相位 ~09:26（原 ~09:28:30+）；异常日宁产不弃 + 90s×3 窗内
自愈替代整日零档+人工抢救；盘后单股重跑随时可用且零 look-ahead。
遗留登记：除权参考价因子（P1-1）现恒原口径，恢复须先接入新日程源；adj 参数面
（ammo/shell 8 调用点）保留空表语义不扩 diff，整链退役另轮裁决。

## 9. 2026-12-04 三轮：选股→打标完成 09:29:35 的四段解剖（生产库实测）

**病案（12-04，`hotlist_jev_label_run_state` attemptHistory.timings + labels/selections 档时间戳）**

| 段 | 时刻 | 耗时 | 根因（逐段实测验证，非推测） |
|---|---|---|---|
| 槽 09:25:20 → 子进程起跑 | 09:26:13 | 53s | `run_jiuyan_loop` 固定 `sleep(60)`：槽时点的 20s 秒偏移被整分钟轮询吞掉（12-02 晚 47s、12-03 晚 14s，逐日随 tick 相位漂移） |
| 取数相 `prev_ctx_wait_s` | 51s | 51s | `_prev_context_bundle` 内 `day_leader_rows(space_mode)` → TDX 日线**逐股串行**建连（223 次外呼 × ~0.14s ≈ 25–48s，逐日随节点健康波动）+ 龙虎榜 4 发 ~6s 同线程串行 |
| 竞昨比原料 `basis_wait_s` | 89s | **89s** | `_fetch_tencent_prev_bar` 每请求 `httpx.get` 新建连接：单发 4–7s（握手成本），60 只 / 并发 8 ≈ 89s；12-03 为 47s |
| 叙事构建（冻结 09:28:51 → 板块首发 09:29:09） | 18s | 18s | `_bidding_series_line_for` **每股**重读全量竞价序列档并重算逐股事实（60 次），逐档串行组装 |
| 板块相 / 个股相派发（并发 4，15+60 发） | 5.6s + 21s | 27s | 既有合同（§2），不动 |

合计 `total_s=186.5` + 槽迟到 53s = 09:29:35 完成，用户仅剩 ~25s。

**修复（四项，全部不改题集/叙事/频控预算：外呼请求数与并发上限不变）**

1. **调度循环按槽时点对齐**（`scheduler.jiuyan_loop_sleep_s`）：睡眠目标 =
   最近的分钟边界或当日未到的秒级槽时点（09:25:20 / 09:25:35），+0.5s 余量，
   上限 60s / 下限 1s；分钟粒度槽行为不变。
2. **竞昨比原料长连接**（`kpl_ranking_service`）：进程级 `httpx.Client`
   （trust_env=False，同款 UA/Referer）连接池复用——实测单发 4–7s → 0.04s；
   连接级失败（ConnectError/RemoteProtocolError/CloseError）换新客户端重试一次，
   **超时不重试**（单请求耗时上界 10s 不变）；请求总数、`_BASIS_CONCURRENCY=8`、
   12h 按日缓存、失败 10 分钟不重试全部不变（vA2 预登记 §6 预算台账零变更）。
3. **TDX 日线批量预热并发**（`tdx_daily_bars.prefetch_daily_bars`）：
   `fetch_gains10` / `covering_day_change_fetcher` 首档（15 根）未命中缓存的 code
   经 4 线程并发预热（每股独立连接），结果/负缓存语义与逐股串行逐值相同；
   覆盖式升档、健康节点粘滞不变。消费方（题材龙头 17:30 链、market/theme cycle、
   kpl_lead）同步受益。龙虎榜事实改独立线程，与 T−1 库读并行。
4. **叙事构建去重 + 有界并发**（`auction_leader_label`）：当日竞价序列档一轮内
   只读一次（`load_series_facts`），逐股 `corpusState.seriesState` 缺席态逐值保留
   （no_series_archive / stock_absent / series_read_failed:*）；板块档/个股档组装
   （纯库读 + 文本拼装，零网络零模型）经 `_build_pool` 4 线程，产物同序、单档异常
   原样上抛。派发两相依赖序与并发 4 不变。

**实测（12-04 盘中 dry-run，零 jev 零写入）**

| 指标 | 修前 | 修后 |
|---|---|---|
| `prev_ctx_wait_s` | 51–77s | **9.2s** |
| `day_leader_rows` 冷启动 | 25–48s | 9.9s（223 次外呼同数） |
| 竞昨比原料 60 只 | 47–89s | ≈4–5s（10 只 3.6–4.0s，8 路首连握手为主） |
| 叙事构建 60 档 | ~18s | ≈5.5s |
| 槽迟到 | 14–53s | ≤1s |

**投影时间线（正常日，第四轮终态）**：09:25:20 起跑 → 取数相 ~09:25:42
→ 构建 ~5s → 流水线派发（并发 12）≈10s → **≈09:26:0x–09:26:20 完成**（原 09:29:35）。
无任何门禁/join 等待：试盘池门禁无等待（冻结档∪序列观测现读现判）；MBL 审计直采
已移出 run（采集器 09:26 槽归档）；叙事三字段在 raw 档落库前用序列过程值
（open0925Src 来源留痕，盘后 rebuild/重跑读归档权威值）；试盘冻结档落库
（实测 09:27:18–09:29:43）与 run 无依赖。

**测试**（全部零真实 jev / 零网络）：`jiuyan_loop_sleep_s` 秒偏移槽/分钟边界/
上下限合同；竞昨比客户端复用 + 连接级失败重建 + 超时不重试（原两用例的
`httpx.get` 打桩改打在客户端缝，消除一处真外呼缺口）；TDX 预热并发有界/结果同值/
负缓存不重拉/单股失败不连带；`load_series_facts` 一轮一次（run 级）+ 逐股缺席态；
`_build_pool` 同序/有界/异常上抛；`_prev_context_bundle` 龙虎榜线程取回/失败降级/
无 T−1 不外呼（原用例含 1 次真实龙虎榜外呼，一并改假件）。

**遗留①②已实施（同日第二轮，用户裁决）**：派发并发 4→12（上限 16，依据
typesafe 官方限流组织级 100k tok/s + 80 req/s，docs.typesafe.ai/models §Rate
limits；实测单发 ≈6k tok ≈1.4s，并发 12 峰值 ≈50k tok/s ≈9 req/s）+
板块→个股流水线化（`_label_pipeline` 单池全局并发帽：板块档先派、涉入个股
等该板判答回填后注入再派发、无板块档个股即时派发；判答依赖序以板为粒度
保留）。个股相 21s→≈7s、板块相省去单独等待 ≈5s。
**遗留③已实施（同日第四轮，用户裁决：取消 MBL 审计 join 预算）**：run 内 MBL
审计线程整体移除（不等待不采集，`_RUN_BUDGET_S`/地板睡眠/`_mbl_audit_worker`
淘汰，timings 无 `mbl_wait_s`）；归档单写者改采集器 09:26:00 审计槽
（`schedule.run_auction_bidding_audit_once`：当日撮合后快照在场零外呼跳过，
失败 09:26–09:30 窗内逐分钟重试 ≤4 次同原重试预算）。代价与披露：叙事三字段
在 raw 档落库前用序列过程值（`open0925Src` 来源留痕），盘后 rebuild/重跑/自检
读归档权威值；matched 早盘槽投影缺 raw 时直采兑底不变。
背景：门禁本已无等待（12-04 二次裁决：池=试盘冻结档∪序列在库观测，纯库读
现读现判，实测 frozen_at 09:27:18–09:29:43 落库但 run 早已完成，非关键路径）；
本轮取消的 join 服务的是三字段权威投影（run 内等待与质量权衡的翻转裁决）。
