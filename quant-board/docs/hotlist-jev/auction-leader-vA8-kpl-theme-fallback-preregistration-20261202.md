# 竞价龙头 vA8 预登记：KPL 题材库兜底板块归属 + 证据门收窄（2026-12-02）

> 触发：用户 2026-12-02 追问当日竞价龙头 14 份「证据不足」。零模型调用归因
> （只读 Mongo，见 `auction-leader-insufficient-evidence-attribution-20261202.md`）：
> 9 份根因是板块归属为空（机会文章无题材锚 + 不在昨日涨停分组），非韭研产业库缺口；
> 题材证据门又把四题全部强制不足（模型原判 low_25_45 被覆盖）。
> 用户裁决（2026-12-02，四问四答）：①板块归属用 KPL 题材库定主板块；②证据门只强制
> 催化硬度题；③封板题删除「三层缺失门」条款；④12-02 及以前历史档不重判。

## 1. 变更清单

| # | 变更 | 位置 |
| --- | --- | --- |
| 1 | 板块归属新增 KPL 题材库兜底（`boardSource=kpl_theme`） | `analysis/hotlist/auction_board_map.py`（`build_kpl_context`/`resolve_kpl_primary`/`resolve_leader_board` 扩展）、`services/kpl_daban_archiver.py`（`load_theme_library` 读口）、`operations/auction_leader_label.py`（接线） |
| 2 | 证据门收窄：个股档只强制 `leader_catalyst_hardness` | `operations/auction_leader_label.py::_label_one`（`apply_evidence_gate` 函数本身不改，题材链 v17 零变化） |
| 3 | 封板题④改写 + 题集升 vA8（hash 自动更新，跨代不可比） | `analysis/hotlist/auction_leader_ammo.py` |
| 4 | 归属缺失独立原因 `board_unresolved` + 空名占位行撤出 | `analysis/hotlist/theme_event_digest.py`、`GATE_REASON_LABELS` |
| 5 | 叙事新增「题材库归属」行（仅 KPL 兜底归属股） | `auction_leader_ammo.py::auction_theme_library_line` |
| 6 | 读口/前端：`boardSource`/`boardMapping` 透出；KPL 徽章；证据门标签历史档显示层映射 | `api/hotlist_jev_auction_routes.py`、`relay_page/static/js/leaders-al.js`、`leaders-tl.js` |

## 2. KPL 兜底触发条件与数据源

- 触发序（不变部分维持 2026-11-13/11-30 裁决）：T−1 涨停分组（`jiuyan_action_t1`）
  → 来源线索概念（`push_concept`）→ **仅当两者皆空**走 KPL 兜底 → 仍无则归属为空。
- 「来源线索皆空」口径＝主来源（selectionSources 首选）线索为空，与既有链板籍解析
  口径一致；同股其他来源线索不参与板籍（仅随 `boardMapping` 口径桥留存：
  `pushBoard`/`opportunityBoard`），机会文章文本经四级序第②级（`kpl_text`）参与。
- 数据源 = KPL 题材库 Mongo 集合 `theme_stock_mappings`（13985 条、4372 只、每日
  00:30 刷新）× `themes`（252 题材）；读口 `load_theme_library` 纯库读零外呼，
  集合空/读失败返回 `ok=False` 带原因（fail-visible，不阻断人群）。
- 已知语义边界：映射 `stockHot` 为个股级热度（每股各题材同值），排不出主题材 →
  由 §3 四级序承担；题材库无该股映射 → 归属缺失（12-02 实测 1/9：城发环境）。

## 3. 主题材四级序（确定性，`normalize_name` 归一比较，无语义别名）

逐级取首个命中，同池按映射成员数升序、名称升序：

| 级 | 规则 | `kplPickedBy` |
| --- | --- | --- |
| ① | 同日 KPL 主板块标签（试盘行 `bk_name` 首段）∈该股映射题材 | `kpl_same_day_label` |
| ② | 题材名出现在机会文章标题+说明文本 | `kpl_text_hit` |
| ③ | 题材名（归一相等）=昨日涨停分组名 或 近 3 日题材新闻标签 | `kpl_active` |
| ④ | 其余候选 | `kpl_smallest` |

命中后 `pickedBy=kpl_theme_fallback`；`boardMapping` 增 `kplThemes`（全部映射题材）、
`kplPickedBy`、`kplState`、`kplUpdatedAt`、`kplNewsOk`；未解析出（读口不可用/无映射）
→ `pickedBy=kpl_unresolved` + `kplState` 留痕。兜底结果随当日冻结人群档一起冻结
（单写者=label run 不变）。新板块名照常建板块档、参与同板对比；板块级两题门控不变。

## 4. 题面 vA8（封板题④改写）

- ④缺失门：旧「三层证据（产业树/题材事件·新闻/板内解析）同时缺失判 insufficient」
  → 新「竞价行、竞价试盘行、竞价过程事实行全部缺席判 insufficient；题材证据缺席
  不是 insufficient 的理由，不得用结构特征硬填空档」。
- `criteria.insufficient` 同步改为竞价三类证据行全部缺席；其余题面、题数、档位枚举
  零变动。题材证据在封板题中仅保留③背景披露位。
- 程序门与题面同口径：个股档 `keys=("leader_catalyst_hardness",)`；板块档仍门
  `theme_speculation_depth`/`theme_continuation`（题面未动，门不动）。

## 5. 版本与历史档

- `QUESTION_SET_VERSION_AUCTION_LEADER` vA7 → **vA8**（hash 随 `_questions_hash` 更新）；
  `AMMO_VERSION_AUCTION_LEADER` → **2026-12-02a**。跨代不可比；12-02 及以前历史档
  不重判不改写，按旧代际如实保留；基础率锚人群仍跨代合并（现状）。
- 生效：下一交易日 09:26 晨跑起；生效前需重启 :8000（调度与读口加载新代码）。

## 6. 验收

- 测试全 mock（红线 7）：四级序/兜底优先级/读口失败留痕（ABM 单测 + archiver 读口）；
  runner 层兜底人群 + 叙事行 + 冻结档；门控收窄 forcedKeys；digest 空名
  `board_unresolved` + 占位行撤出；hygiene 黑名单；relay 静态接线；题材链既有全绿。
- 12-02 dry-run 回放（零调用零写入）：8 只有映射股全部得到板块且 `kplPickedBy`
  留痕、叙事含题材库归属行；城发环境归属为空、原因 `board_unresolved`、无空名占位行。
- 浏览器验收（playwright-cli，主代理单线程，:8008 竞价龙头页）：旧 9 份显示
  「板块归属缺失」、旧档数值无变化、无控制台错误。

## 7. 后续换代指针

- vA9（2026-12-05，撮合涨幅单主链 + 过程形态题接消费面 + 偏离依据题换续板基础题）：
  `auction-leader-vA9-shape-wiring-carry-base-preregistration-20261205.md`。
