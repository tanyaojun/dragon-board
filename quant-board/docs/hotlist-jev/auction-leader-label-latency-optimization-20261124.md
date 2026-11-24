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
