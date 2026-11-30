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
2. **两相有界并发派发**：板块相/个股相各自经 `_label_pool`（单源）并发，
   `AUCTION_LEADER_LABEL_CONCURRENCY` 默认 4（上限 8）——jev 按调用计费无客户端
   频控，并发不增 token 只压墙钟；健康日 22 发 ≈1min→≈20s。板块判答注入个股
   叙事的依赖序保留（板块相完成→个股相注入再派发）。
3. **单 doc 异常隔离**：`_label_pool` 逐 doc try/except，traceback 留痕继续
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
