# KPL socket 限流/防抖/时段门控穷举复盘（2026-11-19 晚，代码级复核）

> 触发：用户「复盘 kpl-socket 订阅有哪些限流/防抖/交易时段门控，需全面与 KPL App
> 对齐，不得自设接收门禁」。
> 方法：通读现行代码（collector 2813 行 / serve 315 行 / archiver 1677 行 /
> auction_bidding_direct / relay 消费端）+ README §3.4–§3.11 / 11-17 对齐审计交叉。
> 本文是**现状审计**，未改代码；与 `pc-app-riskcontrol-alignment-audit.md`（11-17
> 定案前快照）的关系：本文以 11-18/11-19 拆除后的代码为准，逐项给现行状态。

## 0. 结论先行

- **接收层（收流→落库）零门禁**：§3.9 六项拆除（竞价窗门控/≥5s 节流/402 防抖/
  8 帧每 tick/`_sock_dead` 静默门禁/loop_send_grace）与 §3.10 二轮（auth_phase_delay/
  detail cap/quote_face_cap）逐行复核**无残留**。2013/2203/detail 四通道/2112/
  3004/3101/pid8 竞价序列全部推送即落库（`_persist_corpus`），无窗、无节流、无防抖。
- **未发现新的自设接收门禁**。仍在生效的机制分四类：A App 同款 / B 红线 10 正当
  风控 / C 用户裁决保留的非 App 项（已披露）/ D 存储与消费层守卫（不拒收）。
- 「全面对齐」推到底还剩 **3 个裁决点**（帧间停顿 / 读超时模型 / pid8 语义窗）
  + **2 个张力披露**（2203/2013 面关 vs 红线 8 语料密度；staged 证伪遗物去留）。

## 1. A 类：App 同款（源码依据，保持）

| 机制 | 代码位置 | App 依据 |
|---|---|---|
| 无周期保活 `ka_mode=none`（默认） | collector 读循环保活块 | App 全部 proto 无心跳消息；每连接仅认证一次（README §3.5/§3.7） |
| 重连退避梯 {0,1,2,4,8,15,30}s±20%；服务端拒 +3s、未 auth 且断连>3 → +60s；>10min 衰减；eof_clean 零退避秒重连 | `_run_loop`（~L1651-1702） | `ReconnectManager` 忠实移植（§15）。PC 适配已披露：归零判据=健康会话 >=60s（App=auth-success）；eof_clean 不计 fail |
| pid8 3s 重请求 lane（`KPL_PID8_REFRESH` 默认 1） | `_drain_pid8_refresh`（L697） | `BaseTimerTaskFragment.bg(i,3000L)` + `BiddingZTQuotaFragment` 定时回调 → 2103 0x40 重发（README §3.11 源码链） |
| 402 退订即发、整队按 ≤20 id/帧分块一次发完（防抖已拆） | `_drain_unsub`（L2470+） | App onPause 即发 402；20 id=单帧协议上限，非自设 |
| 220 ResubNt 按 topic 选择性重发（注册表） | `_handle_resub_nt` + `kpl_sub_registry` | qn0.j 同款 |
| seq 递增 ≥32767→1 | `next_seq` | t31.c 同款 |
| 3101 plain 0x30 单发（不订阅/不注册/不退订）；3004/2112 0x40 订阅 | setup 6f + `_drain_send` plain 分支 | ux0.e((byte)3)/(byte)4；MainIndexQuotationInfoPresenter L359（§3.7） |
| 3001/3006 ≤200 id 分块 | `_chunks` | 服务端单请求 ~241 上限（1106），协议约束非自设 |
| 离屏回落默认面（浏览器 ws 全断 → 3 id 默认面） | serve ws finally + `reset_subscriptions_to_default`（`KPL_SUB_IDLE_RESET` 默认开） | qn0.f() 断连清 d/e 同款（11-18 用户裁决） |
| 2103 非竞价池每池 1 页；pid8 保 7 页 | setup 6d | App 每屏一帧（P1 裁决）；pid8 7 页=用户裁决页深预算（竞价 universe 依赖页深） |
| setup 内联爆发（`KPL_SETUP_INLINE_SUBS=1` 生产） | `_flush_pending_inline` | qn0.z() 连接后一次性全发 b 队列（零分波）；帧间停顿见 C1 |
| 261 反作弊作答/失败断连不发假答案 | `_answer_anti_cheat` | qn0.g 口径（5s 退避地板属 B 类 PC 故障态） |

## 2. B 类：红线 10 正当风控（连接/订阅面/轮询型源，非接收门禁）

1. **交易时段门控**（`_in_trading_session` L1578 + `_run_loop` 入口）：
   周一至五 09:00–11:30 / 13:00–15:35（Asia/Shanghai，不依赖宿主机时区）；
   非时段不建连，`idle_offhours` 每 60s 复查、到点自动恢复发 `trading_session_start`；
   `KPL_ENFORCE_TRADING_HOURS=0` 可关（需重启）。
   **App 无时间闸**（门控=前后台生命周期，11-17 审计 §3 源码实证）——本项是
   headless 守护进程对「前台≈盘中」的模拟，**用户裁决保留**（11-11 设立防夜间
   ~1500 次/日空转重连打标；11-17 裁决 09:15→09:00 保竞价首帧基线）。
   已知边界（披露）：节假日不识别（空转重连，需手动 stop）；15:35 后 socket 断，
   盘后 LHB 推送不收——LHB 主链 HTTP 无时段门控（README §13.1 实证），不受影响。
2. signsvc / anticheat 失败 5s 退避地板（PC 专属故障态，App 无此失败模式）。
3. 402 会话级帧预算 `_UNSUB_MAX_FRAMES=20`（review m6，红线 10 预算；余量下一
   会话重建自愈）。App 无此帽——属裁决保留的预算，非接收门禁。
4. 单实例纪律（残留实例互踢，运维红线）。
5. **HTTP 轮询型源客户端自律（红线 10：轮询型才有限流，合法）**：
   `_post_form` 全局 ≥2s 单发锁；gene/notice 每轮限量 6 只懒取；MBL 帧采集窗
   09:15–09:26、≤15 帧/日（`auction_bidding_direct` L161）；regulatory 17:00 槽
   5 发/日、预算帽 10（发弹前预留门控）；各读口 TTL 缓存（30s/300s 等）。
   这些是 HTTP 请求侧预算，不作用于 socket 接收。

## 3. C 类：非 App、用户裁决保留（已披露；「全面对齐」的剩余裁决点）

- **C1 帧间拟人停顿（仅存的发送侧非 App pacing）**：
  setup 602 前 0.6+U(0,0.3)s（L1844）、2301 前 0.8+U(0,0.4)s（L1855）、
  3001/3006 每 chunk 0.3+U(0,0.15)s（L1911/L1934）；drain/inline/detail 帧间
  `drain_pause` 默认 (0.1,0.05)（L346），生产 `KPL_DRAIN_PAUSE_MS=100`。
  App `SocketWriterThread` take→write→flush **零 sleep 零节流**（11-17 审计 §2）。
  §3.7 裁决保留（「动机证伪但结果无害且已验证」）。
  **裁决点 A**：若口径=彻底 App 对齐，此项应拆（auth_phase_delay 已先例全拆）；
  拆前须新裁决 + 实弹观测死因分布，不盲拆。
- **C2 pid8 重请求语义窗 [09:15,09:30)**（`_auction_window_active` L683）：
  App 语义=「页可见且静止」即 3s 重请求，**不限时刻**；本窗是 headless 等价近似
  （plan B 2026-11-19 已披露裁决）。09:30 后竞价页冻结态、上游无新数据，近似
  合理但严格非同款。**裁决点 C**：可放宽为「会话在位即重请求」或维持现状。
  窗外 pid8 仅每会话 setup 初始 burst（~39s TTL 轮转密度）——现状披露。
- **C3 detail 块发 + 块尾停顿**（`_drain_detail_subs` block_pause）：服务端
  「静默期 flush」合同（11-11 探针矩阵定案，README §3.4）；detail 生产默认关
  （`KPL_STOCK_DETAIL_SUBS=0`），启用时生效。
- **C4 读超时模型偏差**：`sock.settimeout(2)` + timeout→continue（L1755/读循环），
  连接静默时挂住等待；**App SocketReaderThread 20s 无任何帧即自断重连**
  （README §3.5）。偏差不拒收（更宽松），但服务端静默不断连时我们空窗挂死、
  App 会重建恢复。**裁决点 B**：建议按 App 补「20s 静默自断重连」（非门禁，
  是活性对齐）。
- **C5 staged 分波旋钮**（`KPL_SUB_STAGED` 默认 0、生产 0）：阈值窗模型已证伪
  （§3.7），代码保留作实验旋钮；启用才会门控订阅时序。**张力披露②**：按红线 2
  「旧代随淘汰删除」可评估删除，与 §3.7「旋钮保留」裁决一并定去留。
- 211 批信封 `KPL_SUB_BATCH=direct`（探针裁决不启用，白名单+熔断护栏在位）——
  属「不启用可选增强」，非门控。

## 4. D 类：存储/消费层守卫（不拒收、不伪装）

1. **空帧抑制**（2103 页缓存 / 2112 / 3004，dispatch 内）：空帧不覆盖非空展示
   缓存（仅刷 ts + `last_empty_seen`），事件仍 fail-visible 广播；空帧本身无
   数据 → 零丢失。2112 `total=0` 是服务端语义清空，正常覆盖（例外已处理）。
2. **新鲜度护栏**（archiver `freshness_error_with_context` / `skipped_stale`）：
   交易日只收当日、非交易日只收最近交易日，stale 结构化 skip——11-09 错档事故
   裁决，防跨日污染；原始帧仍经 WS 事件透出，非静默丢弃。
3. **bid_series 全量落库**（`archive_bidding_series`）：逐 tick `insert_one` +
   日 meta `$inc`，无读改写/无 $slice/无上限/无窗/无节流（11-19 存储重构）；
   `SERIES_WINDOW` 仅元数据，[09:15,09:27) 语义窗过滤在消费层
   `derive_trial_rows_from_series`（early/lateTicksFiltered 计数留痕）。
4. WS 广播队列溢出 → 移除该订阅者 + 降级事件（fail-visible）；落库不受影响，
   非数据拒绝。
5. 前端读侧 pacing（relay 页）：WS daban_stocks 1.5s 节流触发、4s 轮询、
   排行/身位/head 30s/45s/60s 节流、行业补引导 30s 节流封顶 3 次后结构化透出
   「上游未推」——展示层刷新节奏，不作用于采集/落库。

## 5. 订阅面现状（订什么/订多少=服务端面预算，红线 10②）

- 生产 `.env.local`：`KPL_ZT_REASON_SUBS=0` / `KPL_THEME_SUBS=0`（P2 裁决
  11-17：App 从不整池 per-stock 订阅，仅详情屏单股）→ **2203/2013 推送当前零到流**。
  zt_reason 语料走 HTTP 补录路径（rt/hist），theme 走 `theme_stock_mappings`
  日级映射兜底（corpus_source 可审计）。
  **张力披露①**：这是订阅面裁决、非接收门禁（收到即落库链路完好，开关一开即恢复）；
  但与红线 8 推送型语料的密度预期存在张力——恢复盘中密度需重新裁决面
  （App 同款=详情屏按需单股订阅，而非整池）。
- `KPL_STOCK_DETAIL_SUBS=0`（四通道默认关，开火路径）；detail cap 已全删，
  启用即全量入队。
- `KPL_DABAN_LIST_PAGES=7` 仅 pid8；其余池 1 页（P1）。
- `KPL_LHB_REALTIME_COUNT=120`（用户裁决放宽，App count=1）。
- quote_face_cap / detail cap：**已删除**（11-18 二轮裁决，超限永不采集=数据拒绝）。
- 3006 竞价 lane 已退役（11-19，单主链=pid8 series）。

## 6. 裁决点汇总（2026-11-19 晚用户已裁决，落地见 §8）

| # | 项 | 现状 | 彻底 App 对齐动作 | 裁决 |
|---|---|---|---|---|
| A | 帧间拟人停顿（C1） | 0.1–0.8s 各点，裁决保留 | 全拆=SocketWriterThread 零节流同款 | ✅ 做（已落地） |
| B | 读超时（C4） | 2s recv continue，静默挂住 | 补 App 20s 无帧自断重连 | ✅ 做（已落地） |
| C | pid8 窗（C2） | [09:15,09:30) 近似 | 放宽为会话在位即 3s 重请求 | ✅ 做（已落地） |
| — | 2203/2013 面（§5） | P2 裁决关 | 如需语料密度：App 同款按需单股面重新裁决 | 全关观测期，不断流即删代码 |
| — | staged 遗物（C5） | 默认关旋钮 | 红线 2 评估删除 | 全关观测期，不断流即删代码 |

## 7. 验证口径

- 本轮为静态代码审计（rg + 逐段通读），未开探针、未动生产（红线 9：无源码依据
  不下阈值结论；本文所有 App 行为均引已定案源码行号，不新增猜测）。
- 现状守卫测试在位：`TestTradingHoursGate` / `TestAppRetryBackoff` /
  `TestDetailBlockSend20261111` / drain 整队发送与 plain 透传守卫 /
  `test_setup_drain_fifo_and_zt_interleave` 等（全 mock，红线 7）。
- 若裁决点 A/B 落地：改码同轮更新守卫测试 + README §3.7/§3.10 注记 + 本文 supersede。

## 8. 裁决落地（2026-11-19 晚，用户「A/B/C 都做；两个张力模型全关观测」）

- **A 已落地**：`human_delay`/`drain_pause`/`_human_pause` 机制整体删除（setup
  602/2301/3001/3006 各点 + drain/inline/detail 块尾全部停顿）；serve
  `KPL_DRAIN_PAUSE_MS` 旋钮退役，.env.local 行同轮删除；probe 脚本同步去参。
  detail 块发语义不变（块后静默由读循环 recv 自然形成，flush 合同不受影响）。
  守卫 `TestZeroPacing20261119`：drain/inline 双架构参数化 + 预置池成员使
  2203/2013/detail 三 lane 非空 + pid8 lane 直调，五 lane 全覆盖零 time.sleep
  （独立 review M1 修复后覆盖面与宣称一致）。
- **B 已落地**：读循环 `last_rx_ts` 跟踪（任何帧重置），静默 ≥20s 抛
  socket.timeout 结束会话走既有重连链（死因=timeout 走 App 退避梯）；常量
  `_APP_READ_SILENCE_TIMEOUT_S=20.0`。守卫 `TestReadSilence20261119`：无重置
  tick20 自断（阈值边界）+ tick10 插帧重置→tick30 + fail-visible + close。
  触发精度：2s recv 网格下实际 20–22s（≤1 网格偏差，披露）。
- **C 已落地**：`_drain_pid8_refresh` 窗门控拆除，会话在位即 3s 重请求；
  `_auction_window_active` 降级为 status 纯观测（window_active）。帧数观测
  更新≈33k 帧/日（非门控）；注册表淘汰压力披露更新（evicted_n，pid8 即发即
  ack 无 402 需求，220 全量 fallback 兜底）。守卫 test_window_observation_only。
- **两个张力项：全关观测期（零代码变更）**。staged（KPL_SUB_STAGED=0）与
  2203/2013 池级面（两开关=0）维持全关；用户定性「想得太多了」——观测一段
  时间，订阅不断流即删代码（staged 波次机制 + 池级 per-stock 订阅链，届时
  另起一轮红线 2 删除）。观测判据：death_cause_counts 无 rst/errresp 升级、
  推送持续流转、evicted_n/silence timeout 计数披露。
- 验证（独立 review 修复后实跑）：KPL 专项 187 passed；services/__tests__+tests/api 646 passed；
  tests/hotlist+tests/operations 2302 passed, 6 skipped（全 mock；首跑单例
  test_series_index_ensured_on_write 为 xdist 进程序缓存顺序 flake，单跑/重跑
  全绿，本轮未触 archiver，非本轮引入）。README 同轮同步：§3.5 读超时注、
  §3.7 去留清单、§3.10 C2/C3、§3.11 窗/帧数注 + 新增 §3.12 落地记录。
- 待实弹（重启 :8002 后）：setup_s 预期再降、死因 eof_clean 主导、pid8 全天
  frames_sent 线性增长；若出现杀连升级按红线 9 先读源码不盲猜。

### 8.1 独立 reviewer 审查与修复（2026-11-19 晚，fresh-context 只读子代理）

审查裁决：无 blocker；核心行为 A/B/C 正确完整、App 源码交叉验证三项实锤
（SocketReaderThread:28 20s / SocketWriterThread:38-46 零节流 / LoopThread:62-73
timeout→state12 非 server-reject）、红线全过、两张力项零误伤。发现与修复：

- **M1（major）零 sleep 守卫只覆盖 setup 相位**（drain/inline/detail 未走到，
  与「全会话路径」宣称不符）→ 已扩守卫：drain/inline 双架构参数化 +
  _TickSocket 读循环 3 tick 走 drain + 预置 pid=1 池成员使 2203/2013/detail
  队列非空 + 帧 cmd 集断言覆盖面 + pid8 lane 直调用例。
- **m1（minor）README §3.9 拆除表漏同步**（仍写「帧间拟人停顿保留」）→ 已改
  零节流 + §3.12 指引。
- **m2（minor）三处陈旧注释**（collector pid8 构造注/读循环注、serve pid8 注
  仍写窗门控/2100 帧旧预算）→ 已同步裁决 C 口径（全天≈33k、window_active 纯观测）。
- **n1** 静默测试补无重置用例（tick20）与重置用例（tick30）拆分，harness 共用；
  **n2** detail 块排序历史注补旧 pacing 数学标注；**n3** §3.12 补 20–22s 触发
  精度与盘前轮转固有语义披露；**n4** 批量去参遗留 6 处独行 `)` 外观修复。
- 修复后验证数字以实跑为准（见 §8 验证行更新）。

## 9. 2026-11-20 早盘事故：根因与修复（§3.13 同轮）

用户报障：板块行情 socket 无数据 + `no_pool_date` ×479 + `no_daban_list_snapshot`
（pid 1/2/6）。独立归因（非 subagent，主代理读码+实弹观测）：

- **排除 B**：status 单会话零死因、pushes 在流；20s 静默未触发。
- **排除客户端拒收**：dispatch 2103 无条件存；no_pool_date 是落库层日期源缺位
  （pid=1 快照无→fc/rt 结构化拒），收流层零门禁不变。
- **R1**：A 零节流后 setup 一次性 2103 帧同瞬 burst，上游部分不回包；pid8 靠 C
  的 3s 重请求幸存。中途 H2（共享 subId 槽覆盖）曾被 pid8 页级 ts 分布「证伪」
  ——**二轮 ack 层实弹修正：该证伪误判**（20 pending 无 ack + 仅末 chunk 幸存）；
  H2 对列表型订阅成立，统一机制=订阅槽 subId 键 + 同槽互覆 + 2103 初始 push
  延迟 ~40-50s。假设-证伪-修正链全登记，红线 9 合规。
- **R2**：ka_mode=none（11-18）后动态订阅面无发送路径，交付靠 setup 竞态；
  30s WS 观测 718 面仅 3 id 在推实锤。
- **修复**：daban_refresh 泛化全页签（App 订阅即可见 3s 重试）+ 面变更事件驱动
  3001/3006 入队续发（App 页开即订）+ 注册表同 topic 合并 + setup 基线签名 +
  **二轮 per-topic 稳定唯一 subId hint**（§12/U6 机制泛化，独立槽共存）。
  不加门禁、不恢复停顿、不新增旋钮。
- **flake 根除**：`_SERIES_INDEXED_DBS` id(db) set 键 GC 后 id 复用假命中 →
  id→db 强引用 dict（生产单例 1 条目）；连续两轮全绿。
- **验证**：KPL 专项 196 / services+api 648 / hotlist+operations 2318+6 skipped
  （全 mock）；重启 :8002 后实弹判据见 README §3.13。
- **三轮（同日）：唯一 hint 回退**。二轮 restart 触发连续 261 反作弊挑战
  （README 记载 261 从未下发→唯一 hint 为触发源）；pc codec 无 EXEC 作答能力
  （§11.10 在 signsvc/adb 轨）、adb 无设备在线→死循环。回退列表型 hint=cmd
  （唯一 hint 仅 per-stock 保留）后死循环止、fc/rt/pid 池恢复、板块部分恢复
  （34/710，pending 19 无 ack）。多 chunk 全量交付四选项待用户裁决（README §3.13）。
  终跑：KPL 193 / services+api 647 / hotlist+operations 2316+6 skipped 全绿。
- **四轮（同日午间）：裁决 (a) 落地**。group chunk 每 tick 续发一帧（setup 内联
  仅首 chunk、余 chunk 入队）；2s recv 网格自然间距=App 页开事件间距，零人工
  sleep（裁决 A 不变）。实弹：1519 id 面 16 帧 16 tick 排空、60s 全量 1519/1519
  在推（三轮同面仅 34）、pending_group=0、sessions=1、261=0。setup 2103 burst
  部分无 ack 由 3s 重请求兕底（不另加间距）。守卫：每 tick 一帧全量排空/
  setup 余 chunk 入队/3006 分块合同改续发口径。终跑：KPL 195 / 全量 2969+6
  skipped 全绿。(b)(c)(d) 选项关闭。
- **五轮（同日午间）：用户再裁决 (d) 架构主线 + (a) 残余节奏 → README §3.14**。
  前端可见页面（视口行+成分股显示页+连板清单）事件驱动重订；宇宙降级元数据
  （表体基线 HTTP+推送覆盖，修鸡生蛋）。机制实弹：start/count 不限推送；
  402 单 id 逐帧（App mn0.j）整族退订 ack 正常但 3001 组推送不缩 → 组面
  union 疑连接级（残留待裁决：会话重建/接受有界 union/deeper 逆向）。
  预算披露 402 帧 20→64、单帧 20→1 id。守卫+node 守卫改 (d) 口径；浏览器
  e2e 留证（滚动换面/hy 881/成分股 20/面替换）。终跑：KPL 226 / 全量 2961+6
  skipped 全绿。
- **六轮（同日午后）：裁决 (i)+(iii)**。第 0 步探针→假设修正链：union 非连接级
  而是 **per-id TTL 级（60-90s）**（decay 探针实锤）；(i) 护栏阈值重建落地
  （union>k×face k=3 或 rate>300/min；冷却 90s；单飞；复用重连路径；死因
  rebuild 不爬梯；union 会话级）；(iii) 源码：App 402 subId=cmd 忠实、无
  clear/替换帧形态、服务端 402 对组推无效（开放逆向题，(i) 可退兕底）。
  实弹：强制 k=1 rebuild_n=2 冷却生效、decay leak 20→0。代价披露：重建空窗
  setup 1-6s（HTTP 基线兕底）、废弃 id 滞后 ≤TTL、稳态 churn ≤1/90s 自止。
  终跑：KPL 231 / 全量 2983+6 skipped 全绿。
- **披露**：今日早盘 fc/rt/2103 非 pid8 语料缺口不可恢复；旧 chunk 槽泄漏至会话
  重建（402 列表型 diff 仍关，既有裁决）。
