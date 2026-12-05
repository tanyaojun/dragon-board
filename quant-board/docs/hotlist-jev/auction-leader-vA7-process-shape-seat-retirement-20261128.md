# 竞价龙头链 vA7：过程形态换代 + 身位题退役 + 封板判据修复（2026-11-28 预登记）

> 状态：预登记即实施（同轮落地，除标注「次轮」项）。
> 裁决：用户 2026-11-28「按 jev 的倾向改问过程形态，目标是提升置信度和封板概率」「确认身位题删除」「题材链同步」「四题改动一次换代」。
> 触发：中嘉博创（000889）2026-11-27 案例审计 + 85 份已结算 live 档条件封板率统计 + 两轮文档梳理（102 日判据回测 + vA1-vA6 评估链盘点）。

## 1. 证据基线（本轮实测，只进本节与评估层，禁进题面）

85 份已结算 live 龙头档（2026-11-13~11-27，`hotlist_jev_auction_leader_labels`）：

- **封板题校准良好**：high_ge65 7/10=70.0%、mid_45_65 20/35=57.1%、low_25_45 11/33=33.3%、verylow_lt25 0/5=0%——四档实际落点全部在档内；Brier 0.2139 优于恒报人群基率 44.7%（≈0.247）。**档位准、置信低（中位 0.42）**；置信低归因=证据缺位（身位题必引证据在场率：同板对比 0/85、热度排名 0/48）。
- **结算形态题条件封板率**：hard_oneword 13/18=72.2% vs no_cancel_settle 24/50=48.0%——24pp 分裂，与 Wzs 时代 60 日回测（78%/43%，vA3 60d eval §3）方向一致；cancel_* 合计 n=9（在池门将其挡出选股人群，时点三档退化）。一字/非一字轴=全场最强单变量，保留；时点轴退役。
- **身位题无区分度**：core 51.7%（n=29）/ contested 47.1%（n=17）/ relay 31.6%（n=19）/ insufficient 45.0%（n=20）；core 与 contested 差 4.6pp；其判据必引证据（梯队/同板对比/热度排名）在结算人群 0 在场。→ 退役。
- **硬度题方向反直觉**：soft_meme 11/15=73.3% > sector_story 13/29=44.8% > hard_fact 12/33=36.4%——「催化硬→升档」在 live 数据上是反的（soft_meme 多为纯资金情绪股）。封板题判据删除催化升档确证条款；硬度题保留作披露（其自身判据=可证实性，不受方向影响）。
- Wzs 时代群体梯度（评估层参考，60 日窗）：首加额有无 32.8%/17.3%；撤减姿态反直觉且消融无增量（criteria-comparison §12.2）；竞昨比无任何已测梯度。

## 2. 题集变更（vA6 → vA7，跨代不可比）

个股级四题 → 四题（身位题退役，过程形态题+偏离依据题进场）：
`auction_leader_seal_today`（改）、`leader_catalyst_hardness`（改，共享源不动）、
`auction_process_shape`（新，替换 trial_settlement_pattern）、`seal_deviation_basis`（新）。

- **A1 身位题退役**：`auction_seat_durability` 整题删除。同板对比事实改由 AMMO「同板试盘对比」行（C3）承载（程序直算，红线 1）；route 对历史档字段照常透出（读不得删）。
  → 前端同步（2026-11-28 用户裁决）：竞价龙头页「身位」列与「身位」筛选拆除（`leaders-al.js`，表 14→13 列），历史档字段仍由读口透传仅供审计。
- **A2 过程形态题**（替换 trial_settlement_pattern，新键 `auction_process_shape`）：
  档位=一字封板型 / 稳强型 / 冲高回落型 / 弱开型 / insufficient。判据轴：
  ① 撮合涨幅相对当日涨跌幅限制（≥95% 顶近 / ≥一半 / 以下 / 负）——限制值由 AMMO「当日涨跌幅限制」行供给（C2）；
  ② 首帧涨幅（竞价过程事实行）→ 撮合涨幅的回落幅度（≥3 个百分点=冲高回落，回落轴为探索性描述，先观察分布再校准，题面不嵌率值）；
  ③ 委买额轨迹（首开→首加→最大→最终，试盘行）只作档内合读。
  主锚语义纪律：撮合涨幅=09:25 匹配冻结值（试盘行「撮合涨幅」，AMMO 改名 C2）；首帧=观测首帧。
- **A3 封板题修订**：
  ① 锚对齐规则保留；偏离义务改结构化——新增 `seal_deviation_basis` 小题（同调用判答零额外调用）：选项 anchor_aligned / auction_evidence（竞价承接与同板试盘对比）/ process_evidence（过程形态异动）/ catalyst_evidence（当日新催化）/ other；模型偏离锚档而 basis=anchor_aligned → 落库 `sealDeviationMismatch=true`（审计披露，不覆盖模型档位）。
  ② 量化证据：竞昨比定义改正=竞价成交量/昨日成交量×100（与 `derive_bid_ratio_prev_vol` 代码口径一致，2026-10-28 裁决）；可点名证据补「同板试盘对比行」「竞价试盘行首开/首加额」。
  ③ ④：删「（程序强制覆盖，原答另存备查）」「『身位』两题…交叉引用」与催化升档确证；催化/硬度改背景披露条款（点名 §1 反直觉方向，措辞只写业务语义）。
- **A4 硬度题**：竞价链 instructions 拼接串中重复的「⑤」改「⑥」（`.replace` 收窄串同步，共享题源 QUESTIONS_THEME_LEADER 不动，题材链 hash 零变化）。
- 代际：`QUESTION_SET_VERSION_AUCTION_LEADER="vA7"`，hash 随题面重算；历史档评估按代际分层（vA6 及以前不与新代混算）。

## 3. AMMO 变更（2026-11-19a → 2026-11-28a）

- **C1 同板试盘对比行**（新）：`trial_strength_roster` 对入选股计算板内撮合涨幅排名/竞价成交额排名（全板有终值/有额试盘股全集，单一事实源在 roster），trialStrength 载荷增 `pctRank/pctBoardN/amtRank/amtBoardN`；AMMO 新行 `同板试盘对比（试盘板块「算力」12 只）：撮合涨幅 6.14% 板内第 3/12、竞价成交额 3099.8万 板内第 5/12；板均值 +3.07%`。冻结人群档（2026-11-28 前）无新字段 → 行整行缺席（fail-visible）。行名显式标「试盘板块」root 板名，与板块归属（ABM 名）分轨自明。
- **C2 竞价行微修**：试盘行「试盘涨幅」改「撮合涨幅」（该值自 2026-11-18c 起源=MBL 撮合冻结，旧名失真）；新增「当日涨跌幅限制」行（`price_limit_pct`：30/68 开头 20%、4/8 开头（北交所）30%、其余 10%；程序直算）；竞价行与过程事实行金额格式统一（≥1 亿=X.XX亿，否则=X.X万，消「652 万→0.07亿」式误导）。
- **C3 语料行接线**：同板对比行、涨跌幅限制行入 `build_auction_leader_narrative` 固定序位（对比行随「竞价强度入选」后，限制行随「竞价试盘」前）。

## 4. 读口投影（B4）

- `_label_one` 落库 `sectorJudgmentSnapshot`（板块判定行注入时同源快照：深度/延续 choice+confidence），读口 `themeSpeculationDepth/themeContinuation` 优先读快照，旧档回退现行板块档 join；新增投影 `auctionProcessShape`/`sealDeviationBasis`/`sealDeviationMismatch`。前端零改动（读口值即真值）。

## 5. 次轮实施（本预登记同批立项）

- **B1 题材证据块去噪（题材链同步）**：泛词锚补「国产」；题材事件只放行标题级命中；题材热度序列截止 T-1 且按交易日取点；「当日题材事件」标题改「近三日题材事件」；关联股零涨幅只出名；板内解析摘录剔 60 天前带日期公告；板块级催化原文只出 45 天内条目（全陈旧保最新一条）。随题材链 AMMO 换代（hash 联动另记）。
  → 已于 2026-11-28 实施完毕，预登记见 `theme-evidence-denoise-B1-20261128.md`（题材链 AMMO 2026-11-28a，题面 v19 hash 不变）。

## 6. 验收

- 测试全 mock（红线 7）：roster 排名、新叙事行、vA7 题面冻结、_label_one 字段、读口投影、投影旧档回退。
- `--dry-run` 重放 2026-11-27 000889：逐行核对新叙事（零 jev 调用）。
- 全量 `tests/hotlist + tests/operations + tests/api + backend/services/__tests__` 绿。

## 7. 后续换代指针

- vA8（2026-12-02，证据门收窄 + KPL 题材库兑底板块归属）：`auction-leader-vA8-kpl-theme-fallback-preregistration-20261202.md`；归因见 `auction-leader-insufficient-evidence-attribution-20261202.md`。
- vA9（2026-12-05，撮合涨幅单主链 + 过程形态题接消费面 + 偏离依据题换续板基础题）：
  `auction-leader-vA9-shape-wiring-carry-base-preregistration-20261205.md`。本文件 §2 A2 的过程形态题
  据此删死档 `oneword_seal` 并改三档互斥；§2 A3 的偏离依据小题 `seal_deviation_basis` 整题退场
  （锚行缺席 45%、锚在场时模型从不选 `anchor_aligned`，见 vA9 §1.1）。
