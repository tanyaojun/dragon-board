# relay v12 预登记：12-01 实档核对校准（2026-12-01）

> 状态：**已实施，待开火观察**（12-01 重判一次，历史档不回填）。
> 触发：2026-12-01 实跑档（index 34 / divergence / weakening / losing / pending / space_compress）语料×7 题逐题溯源，
> 用户裁决「全部修复」（阈值取推荐档：跨带 ≥±20pct；losing 三触发换 scale-free 分位）。
> 前代：relay-v11-match-fix-preregistration-20261117.md。
> 纪律：AGENTS §1.2-6（归因顺序 原料→题目→协议→重设计）、§1.2-8（叙事卫生）、§1.2-7（测试零真 jev）。

## 一、审计发现与裁决

| 编号 | 层 | 发现（12-01 实档证据） | 裁决修法 |
|---|---|---|---|
| R1 | 原料（bug） | 全筑股份同篇矛盾：三日晋级链「今日停牌跳过」vs 龙头更替行「旧龙头今日断板」（jev_verify 0.94）。根因 `run_relay_index_day` 的 `relay_structure()` 在 `bars_need_upto(date)` 上下文**外**先行计算：停牌股本地无当日棒，`_bar_verdict` 对日期超出末棒返 unknown，`day_status_of` 池权威分支兜底 broken；叙事在上下文内补线上尾棒（停牌伪棒 amount≈0）才判 suspended。v11 §七已记录同款机制（天普 605255），当时只核叙事路径漏此调用点 | `with bars_need_upto(date): struct = relay_structure(...)`；落库 `relayStructure.succession.prevStatus` 同步修正 |
| Q1 | 题目 | relay_momentum weakening/reversing 强→弱重叠：边际对比 59.2→10.0（−49.2pct）、断板中位 +5.73→−0.69 变号，按主锚为跨带逆转，模型却 weakening 0.93 / reversing 0.07。reversing 双向定义且「水平带」无定义；weakening「尚未全面崩塌」在断板中位仅 −0.69% 时亦成立 | reversing 收窄为可验跨带条件（边际对比 ≥±20pct 或断板中位变号）；weakening/accelerating 明示「未达跨带逆转条件」；instructions 加消歧序「跨带逆转条件命中时取 reversing」 |
| Q2 | 题目+供给 | money_effect losing 0.97 唯一强触发「大面家数 P90」：断板中位 −0.69% 在 P60、大面占比 11%（<30%）。大面**家数**随断板池规模放大（昨 234 涨停→今 208 断板，日常断板池 <50），大涨停日次日系统性偏 losing；「隔日溢价转负」对 −0.15%（P45）过敏 | losing 三触发换 scale-free 分位：大面占断板比 ≥P80 / 隔日溢价 ≤P20 / 晋级率 ≤P20（strong 已含「晋级顺畅」，losing 补对称项）；供给 `_money_hist_series` 增 `big_share`，钱效分位行「大面 P」→「大面占比 P」，并增「晋级率 P*」直供（同款勿心算口径，评审 #3 补） |
| Q3 | 题目 | turn_quality pending 0.45 / false 0.35 摇摆：false 档判据「高位仍崩塌/大面…亏钱效应未止」所需大面/断板中位**不在**【市场情绪周期】段（jev_verify 0.95），instructions 却限定「只引用该段已给证据」 | instructions 改「判据以该段为主（高位宽容/空间突破/龙一命运），亏钱侧引【晋级与断板】行」；题干「状态机已判是否处 wzs/突破窗口」→「周期态为弱转强修复或当日有空间突破事件」（消 relay wzs 节点与 market_cycle 态同名异物之歧） |

## 二、不动项（审计判定合理）

- **relay_index 34**：按分位刻度多维落点（晋级 <P20 / 炸板 >P80 / 断板中位 P60 / 溢价 P45 / 反包 P5），78.3→34 与数据匹配。
- **relay_phase divergence 0.92**：collapse 三条件均不满足（高位断板 0 / 断板中位 P60 / 大面占比 11% / 反复开板 49%<50%）。
- **ladder_health fracture 0.49**：二板 120→10 腰斩（fracture）且 三板+/二板 1.3≥1（inverted）同时命中，消歧序已给，低置信反映真实结构歧义。
- **涨停 64（THS ztCount）vs 封板 72（韭研二分）**：v11 §七既判观察，两口径各自内部自洽，维持。
- **周期段「弱转强修复 2 日」**：market_cycle 状态机态（11-30 highTolerance 进入，Q3=A 无事件自持），非 bug。

## 三、代际与不变量

- `QUESTION_SET_VERSION_RELAY` v11→**v12**（三题判据措辞变动按代际纪律升代）。
- **题数 7、档位枚举、SCORE_ANCHORS_10 零变动**；wzs 阈值（40/50/Δ10）/ 分带 / market_cycle 判据零改动。
- 其余四题（relay_index / relay_phase / ladder_health / risk_ahead）判据 v11 原样零触碰。
- **wzs 定格代际副作用（如实登记）**：`_settled_stamps` 只采信 gen=当前代，库内 140 份定格节点 gen 分布 NONE 111 / v7.1 16 / v9 3 / v11 10——当前 v11 下已 130 份被忽略走现算（v9/v10/v11 三次升代均未 --reset，先例一致）。升 v12 后 v11 那 10 份亦转现算；其 relayIndex 未重判，现算结果与定格值一致（除「重跑重评」日）。本轮**不跑 --reset**（§6.4 全量复跑→重研究→重定档为独立立项）。
- 历史 v11 档不回填不回改；跨代对比须注记代际。

## 四、影响文件

- `backend/operations/jev_relay_index.py`：R1（`relay_structure` 拆壳自带 `bars_need_upto` 上下文，公开入口防漏包）；Q2 供给（`_money_hist_series` 增 `big_share`，`relay_flow_line` 分位行换占比 + 增「晋级率 P*」）。
- `backend/analysis/hotlist/jev_relay_ammo.py`：v12 戳 + momentum/money/turn 三题措辞。
- `backend/operations/market_cycle.py`：R3——`settle_day` 拆壳声明 `bars_need_upto(date)`（`_settle_day_inner` 零逻辑变动），锚命运停牌/复牌判定与本地棒覆盖期同口径。
- 测试：`test_jev_relay_index.py`（R1 回归：壳内 suspended + 绕壳对照 broken；run 入口经壳 spy；`big_share` 同式 1 例（含 pct 缺失断板股计分母，4/6=67 区分覆盖分母）；版本/分位文案锁同步）、`test_jev_version_stamps.py`（v12 + 三题措辞锁 + 其余四题原样锁）、`test_market_cycle.py`（R3 回归：上下文缺失即复现 E4 反包误判）。
- 本文档。

## 五、验收门

1. 12-01 dry-run 重建：更替行「旧龙头今日停牌跳过」、钱效分位行「大面占比 P40」、全文 diff 其余逐字一致（已验：4461 字符，三处差异均预期）。
2. 定向 188 passed（relay_index / version_stamps / narrative_hygiene / weak_to_strong）+ market_cycle / auction_leaders / kpl_trial_tabs（存量）全绿；全量 hotlist+api+operations 无回归。
3. 叙事卫生黑名单零命中；测试全 mock 零真 jev。
4. 12-01 重判开火（--force，relay_preflight 先行）：预期 momentum→reversing（−49.2pct 跨带 + 中位变号）、money→losing 经「晋级率 ≤P20」、turn_quality 可引亏钱侧证据；相位/梯队预期不变。实测：momentum weakening 0.93→reversing 0.85、index 34→32.8，其余档位不变。
5. 挂链观察数日：momentum 跨带阈值 20pct 是否合理；losing 三分位触发的取档稳定性。

## 六、独立评审处置登记（fresh-context 只读评审，结论「需修复后提交」→ 全部处置）

| 编号 | 层级 | 发现 | 处置 |
|---|---|---|---|
| #1 | P1 | ammo v12 注释含日期/裁决/文档引用（§1.2-11） | 压缩为纯业务语义（判据变更内容+供给+不变量）；历史代注释不扩围清理 |
| #2 | P1 | market_cycle settle_day docstring 根因叙事过长 | 精简为守卫条件语义（停牌锚兜底 broken → E4 反包误判/E3 漏判） |
| #3 | P1 | money losing「晋级率 ≤P20」无直供分位（须跨段自比） | 钱效分位行增「晋级率 P*」（rate+promo 同源直供）；hist_short 测试改锁「分位不可算占位、无伪数值」 |
| #4 | P1 | turn_quality not_in_window 残留「状态机未判 wzs/突破」（叙事无此词）；instructions 沿用「状态机」黑名单词 | not_in_window 改「当前周期态非弱转强修复且当日无空间突破事件」；instructions 改「【市场情绪周期】已判当前周期态…」；risk_ahead 判据 v11 原样不扩围 |
| #5 | P1 | 预登记影响文件漏 R3 两文件；relay_page 存量修复混线 | §四/§五已补；relay_page 存量修复拆独立 commit（auction_leaders 本轮收口，kpl_trial_tabs 归协作者同轮收口——其筛选区重构进行中） |
| #6 | P2 | big_share 测试全覆盖夹具区分不了「全断板/覆盖」分母 | 加缺 D-2 棒断板股（pct 缺不入覆盖、仍计分母）：4/6=67 ≠ 误用覆盖分母 80 |
| #7 | P2 | relay_structure 公开函数易漏包；sector_nodes.settle_day（:420-445）同机制未包 | relay_structure 拆壳自带上下文（run 调用点还原单行，spy 锁公开入口）；**sector_nodes 外围登记**：`_leader_day_states` 已包、`settle_day` 两处未包，另案跟进（不混本轮） |
| #8 | P2 | atSetView 未显式断言 atBottomBar 绑定 | 补 `$('atBottomBar') in atSetView` 断言 |

**代际说明**：#4 属判据文本同日对齐（12-01 档 questionsRaw 为 v12 初版题面，两行微调语义等价——同 v11 §七 M5/A2 修复保持 v11 先例），**保持 v12** 不升代、不再重判。

## 六、风险与回退

- 20pct 阈值为建议值（近 10 日晋级率日变动 −9/+3/+40/−34/+5/−2/+5/+30/−49，20 可分出 11-23/11-24/11-30/12-01 四次真逆转），未做历史分布门控，挂链观察后可调（升 v13）。
- 大面占比分位序列与家数分位同源同算（`_money_hist_series` 每次按库现算，非落库字段），升代首日即有完整 20 日窗口；样本不足日不入序列（不补 0）。
- R3（已修复，2026-12-01 同日）：`market_cycle.settle_day` 原未包 `bars_need_upto`——停牌锚本地无当日棒判 unknown→broken。精确机制：E3 两档均需 pct 数值、停牌 pct=None 不会虚发；实际误判出口=①E4 反包型虚发（昨日停牌被误判 broken + 今日复牌回封 → highTolerance rebound）②复牌实棒缺失令 E3 漏判。修法=settle_day 拆壳声明补尾上下文（relay build_relay_narrative 同款），锚命运判定与本地棒覆盖期内同规；回归测试锁定（同棒源上下文缺失即复现误判）。
- 回退靠 git；历史档 questionSetVersion 天然分代。
