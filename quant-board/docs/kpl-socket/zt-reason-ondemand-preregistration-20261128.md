# 2203 涨停原因单股按需订阅恢复（2026-11-28 预登记 + 已实施）

> 状态：已实施（代码 + 全 mock 测试），生产上线 2026-11-28。
> 裁决：用户 2026-11-28「2203 订阅必须恢复，但注意之前因为某种问题和其他订阅有冲突而停止，需找出根因修复」「A2 App 同款单股按需」「直接上线，不需要分步开火」。
> 消费方：jev 竞价龙头链（涨停原因行/热度排名行/风险画像行）与题材龙头链；11-18 起 `kpl_daban_pool.reason_items` 断供（`no_reason_corpus`），两链对应语料行整行缺席。

## 1. 停用根因复核（红线 9：先读文档与源码，不盲探针）

- 停用依据：README §3.6（2026-11-17）「rst_10054 = 服务端对并发订阅总量超预算连接的处置」，P2 裁决摘除池级 2203/2013（`.env.local KPL_ZT_REASON_SUBS=0`）。
- 该定案已被 **§3.7（2026-11-18 实弹消融）部分证伪**：杀会话真凶 = ① 3001 轮转保活跑步机、② 3101 错用 0x40 通道，两者已修复且验收「死因全 eof_clean、零 rst 零 1002」；§3.6 的阈值模型与分波/漏斗机制解释作废，但「订阅总量卫生仍正确且必要」保留。
- 池级 2203 自 11-17 停用后**在修复后的链路上从未复测**——「2203 与其他订阅冲突」没有修复后的证据。
- 唯一有源码依据的差异（本轮逐行核对 `.tmp_review/main_src`）：App 的 2203 只在详情屏对**当前查看的一只股**发一帧（`StockQuotationInfoPresenter` `@y51{2203,…}` → `mn0.g = Hq.HQReq{stockId}` → `e((byte)4)` pkg=0x40），`onPause` → `r()/t()` 对每 cmd 发 402 退订；**无批量订阅调用点**。旧实现的「每会话瞬间对涨停池全体发订阅（~85-170 帧）」在 App 里没有对应分支——这才是恢复时需要消除的订阅面形态，而非发送节奏。

## 2. 恢复方案（A2：单股按需取数，App 详情屏生命周期同款）

订阅面合同（采集层唯一权威）：

- **待取队列**：涨停池（2103 pid=1）**当日日期页**成员入队；页日期早于当日（上一交易日成员）不入队，`stale_page_skips` 计数。已到流、在订、已排队、本轮连续超时 3 次的不重复入队。
- **在订上限** `KPL_ZT_REASON_INFLIGHT`（默认 2）：同一时刻至多 2 只股在订——依据 = README §3.6 App 画像「per-stock 详情屏另加 1-2 帧」。无发送节流（红线 10：约束在订阅面）。
- **单股生命周期**：订阅（帧形态不变：0x40 + ext 唯一 hint + `Hq.HQReq{stockId}`）→ 快照到流（推送即落库合同不变）→ subId 入 402 退订队（`KPL_UNSUB_ENABLED=1` 生产已启用）→ 队首补位。到流股当日不重订（跨会话持久，会话重建只清在订/已订）。
- **退订生效前提**：`KPL_SUB_UNIQUE_ID=1`（per-stock 唯一 hint，服务端按 id 精准退单股）+ `KPL_UNSUB_ENABLED=1`。二者任一关闭退订即降级：唯一关 → 注册表条目共享 cmd subId，M3 共享护栏让 `unsub_candidates` 空转，402 全程不落地、服务端在订面回积至全池（残留代价=服务器周期重推，读口按需取用）；unsub 关 → 在订面帽=在订上限（每会话最多 2 帧）。生产当前两开关均为 1（261 anti_cheat 修复后唯一 hint 路径 r5 探针实弹验证 402 removed=1）。
- **超时**：在订超过 `KPL_ZT_REASON_TIMEOUT_S`（默认 8s）未到流 → 回队尾、计数 `timeouts`；连续 3 次超时本轮停发（`skip`），待重扫。
- **重扫**：每 `KPL_ZT_REASON_RESWEEP_S`（默认 1800s）清空已到流集合并重扫涨停池，捕捉盘中 rank/原因文字变化。
- **背压**：402 退订队瞬态积压时不发新订阅（在订面不扩张，正常只滞 1 tick）；402 会话帧预算（`_UNSUB_MAX_FRAMES=64`，§3.14 (d) 红线 10 预登记）耗尽即清队放行——本会话放弃剩余退订（在订面残留随会话重建归零），订阅面恢复供给；丢弃量 `unsub_budget_exhausted_n`/`unsub_budget_dropped_n` 计数 + `sub_unsub_budget_exhausted` 事件留痕。退订关闭时在订无法释放，每会话最多发在订上限帧。
- **发送路径**：读循环维护 tick 的 `_drain_zt_reason_subs` 单一路径（setup 内联不再携带 zt lane——在订上限必须在唯一发送点维持）。
- 观测：`/api/kpl/status` 新增 `zt_reason_face`（inflight/queued/done_n/sent/arrived/timeouts/stalls/resweeps/stale_page_skips/sweep_age_s）；死因沿用 `death_cause_counts`。

与旧行为的帧数对比：旧 = 每会话瞬间 ~85-170 帧 + 无退订；新 = 全日 ≈ 池成员数 × (1 + 超时重试) + 重扫轮数 × 成员数，任意时刻在订 ≤ 2。

## 3. 落地与验收

- 代码：`kpl_collector_service.py`（队列/在订/超时/重扫/背压 + 推送到流钩子 + pid=1 页日期门 + status 观测）、`serve_kpl_socket.py`（env 接线）；`_flush_pending_inline` 撤除 zt_reason 分支（死代码删除，回退靠 git）。
- 测试（全 mock，红线 7）：`backend/services/__tests__/test_kpl_zt_reason_ondemand.py` 14 用例（在订上限/无到流不扩张/到流退订补位/超时回队/重复超时停发/跨会话不重订/会话断在到流前回队/重扫/退订背压/预算耗尽清队放行/退订关断面帽/旧日页不入队/发送失败回队 fail-fast/开关关零动作）；旧「整队一次发完」「批量失败计数」两用例合同随本裁决作废删除。
- 回退：`KPL_ZT_REASON_SUBS=0` 重启（语义不变）；代码回退靠 git。
- 实弹验收判据（上线后首个交易日观测）：① `death_cause_counts` 无 rst/errresp 升级（与停用前基线比）；② 收盘 `reason_items` 覆盖涨停池成员（`load_reason_corpus` 条数 vs 池成员数，缺 member 逐只看 timeouts/skip）；③ `zt_reason_face.arrived`/`sent` 比例与 `timeouts` 分布。

## 4. 阻断项披露（与本案无关但影响同链采集）

2026-11-28 观测：`:8002` 死因 `anti_cheat`×31（`last_session_s≈1.2s`）——服务端下发 261 反作弊挑战，而 `codec=pc`（kpl_pcemu）只实现 WBE/ENC/DEC、无 `exec`，作答链必然 `exec_unavailable` → 断连（`anti_cheat_rounds=0`）。adb/signsvc 通道才有 `EXEC` 实现。该问题不修复，周一开盘任何 socket 采集（含 2203）都会以 ~1.2s 会话循环失败。修复路径二选一：① kpl_pcemu 补 `execEncryptedHex`（JNI 槽位逆向，保住无模拟器架构）；② 切 `KPL_CODEC=adb` + signsvc/模拟器在线（兑底路径）。
