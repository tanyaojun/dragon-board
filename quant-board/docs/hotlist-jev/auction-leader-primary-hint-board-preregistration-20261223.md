# 竞价龙头板籍语义统一：主来源线索锚优先（2026-12-23）

> 用户裁决（2026-12-23）：「【板块】语义需要统一：以英洛华（000795）主来源徽章『机』为准，板块应该是『无人机』（盘前机会早知道正文题材锚），不是 jiuyan 打标链涨停分组『其他』。」

覆盖 [auction-leader-multi-source-selection-preregistration-20261130.md](auction-leader-multi-source-selection-preregistration-20261130.md) 的板籍条款（「ABM 单源，T−1 涨停分组优先、miss 回退主来源线索概念」）及其引用的 [auction-criteria-comparison-preregistration-20261121.md](auction-criteria-comparison-preregistration-20261121.md) §22.2 第三源板籍口径；两文其余条款不变，本条以本文为准。

## 1. 背景与动机

多源选股（手动/直播/机会/明/首/连）后，板籍仍按 2026-11-13 裁决取 T−1 韭研涨停分组名，主来源线索（题材锚）只作桥接与回退。病案：英洛华 000795 主来源=机会文章题材锚「无人机」，板籍却落韭研分组「其他」（垃圾抽屉组名）——板块列、板块分布、板块档、板块节点与个股叙事的板块证据全部按「其他」组织，题材语义丢失。

2026-11-13 裁决的前提（唯一线索源=KPL 推送概念，推送名与证据层错位）已随多源扩展失效：机/明源的线索名是 KPL 题材名，与题材事件/新闻/日历/产业树证据层天然对齐；板内解析（韭研分组名精确匹配）异名缺席由题面三层证据门如实降置信（root 回退 trial 板名已有同型先例，不烘值）。

## 2. 板籍优先级（现行合同）

`ABM.resolve_leader_board`（`backend/analysis/hotlist/auction_board_map.py`）：

1. **主来源线索板块（题材锚）在场直取**：线索名与 T−1 涨停分组名归一相等 → 同一板块，`boardSource=jiuyan_action_t1`、`pickedBy=t1_group`（证据层同口径）；异名 → `boardSource=primary_hint`、`pickedBy=primary_hint`（板块名=线索锚名）。
2. **线索缺位 → T−1 涨停分组**（单组直取 `t1_group`；多组按分组成员数降序、组名升序 `group_size`）。
3. **无线索且不在分组 → KPL 题材库兜底**（`boardSource=kpl_theme`，四级序不变）；题材库不可用/无映射 → 归属为空 + `kplState` 留痕；kpl 未给 → 归属为空 + `push_concept` 留痕。

随裁决退役：推送概念桥（`_push_bridge`，归一包含/别名关键词桥接分组名）与 `pickedBy=push_bridge`（历史冻结档存量值不回写，`_ABM_CALIBER_PICKED_BY` 保留该值供历史档 peers 同口径审计）。

## 3. 影响面

- **板块列 / 板块分布 / 板块筛选 / 板块节点 / 板块档**：分组键由 T−1 分组名改为主来源题材锚（历史档不重建，读口原样透传旧板名）。
- **板块档数量**：同分组多股按各自题材锚拆分建板块档（每日板块判答调用量上升；原「其他」等垃圾组名拆解为真实题材名）。
- **个股叙事板块归属行**：归属板名=线索锚；异名轨桥（推送概念/试盘板块/机会概念/明天题材/产业树）自动按异名才出（机会锚同名时不再重复出现）。
- **板内解析层（L2）**：线索锚名≠分组名时缺席，题面证据门如实降置信/insufficient。
- **同板块跟风 / 同板试盘对比**：不随本次变更（跟风=韭研板块多归属并集；对比载荷=board_attribution 试盘板归属，单源独立）。
- **手动源**：线索=试盘板块 `bk_name`；首/连板源：线索=T−1 首现分组名（与分组同名互认，链路语义不变）。

## 4. 验证

- `tests/hotlist/test_auction_board_map.py`：primary_hint 直取（异名）、同名互认、线索缺位分组定板、T−1 final 缺席 fail-visible、KPL 兜底优先序（线索在场不进兜底）。
- `tests/operations/test_auction_leader_label.py`：同名互认端到端（板块档/叙事/留痕）、T−1 缺席线索直取 + 板块档照建、题材库兜底（线索空）不回归。
- 全量 `pytest`：除存量失败 `tests/platform/test_collection_allowlist.py`（`sector_master_reevidence.py` × `kpl_daban_pool` allowlist 未同步，与本裁决无关，stash 验证 HEAD 上即失败）外全绿。
- 真实浏览器验收：relay 页竞价龙头 2026-12-23 英洛华行板块=无人机（新跑生效；历史档不回写）。
