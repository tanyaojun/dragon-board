# 板块主数据 P4 dry-run 回放报告（2026-12-19，评审修复后重放）

## 方法（只读）

`sector_master dryrun --dates 2026-12-17,2026-12-18`：legacy 侧直接读真实收盘档
（生产事实，不重跑 legacy 链）；master 侧在**写捕获库**上执行生产 `settle_day`
（成员源=主数据快照，选序与结构判定复用既有单源），任何写入落内存、真实库零写入
（capture.collectionsWritten 仅捕获库集合）。逐板块 diff 分类：`nameOnly`（同实体
名字归一）/ `memberUniverse`（全成员 vs 打标分组成员口径差）/ `leaderRechoose`
（成员集变化重选龙一）/ `nodeFlip` / `prevNodeFlip`（判据输入变化）/ `unresolved`
（分组名未解析）；行集进出单列 legacyOnly / masterOnly。
结果 JSON：`data/backups/sector_master/dryrun-2026-12-17-2026-12-18.json`。

独立评审修正后重放：昨日统计（prevTotal/prevStill/prevZhabanN）按
|当日成员 ∩ 昨日封板/触板集合| 口径重算（初版误用昨日全成员致断板数虚大到
数百量级，已修）；本报告数字为修正后重放结果。

竞拍/题材龙头叙事链的 dry-run 不包含 jev 模型调用（红线 7：测试与回放禁真实调用）；
叙事 diff 的原料=节点档行级 diff（本报告），确定性轨道全覆盖。

## 汇总

| 日期 | 匹配行 | 有差异 | legacyOnly | masterOnly | 未解析名 | 封板家数变化 |
|---|---|---|---|---|---|---|
| 2026-12-17 | 12 | 11 | 4（公告、其他、国产算力、电池产业链） | 0 | 0 | 7 行 |
| 2026-12-18 | 12 | 12 | 4（公告、其他、电力、算力） | 0 | 2 名（AI教育、热电） | 8 行 |

差异标签分布（两日合计）：memberUniverse ×21、leaderRechoose ×11、nodeFlip ×9、
nameOnly ×8、prevNodeFlip ×6。未解析名进档级 `unresolvedNames` 披露，其行按分组
原成员出行（masterBasis=false）。

## 封板家数同源重算对照（G3 裁决③）

收盘链 count = |M(S,T) ∩ Sealed(T)|，master 侧与竞价链同源（快照全成员 × 同一封板
二分），legacy 侧=打标分组成员口径。逐行（legacy → master）：

- 12-17：JEPA→物理AI 2→3、半导体 3→2、大消费 3→4、机器人 12→5、核聚变→可控核聚变
  4→1、端侧AI 5→4、网络安全 6→3；
- 12-18：AI应用 2→0、半导体 8→5、国产算力→算力 0→1、大消费 7→10、机器人 4→2、
  核聚变→可控核聚变 2→1、端侧AI 2→1、网络安全 2→0。

方向解读：粗桶级实体（大消费、机器人、半导体）两边都为真，差值=成员宇宙差的全成员
方向（裁决①）；粗桶行读数大于分组行是预期形态，无系统性反转。断板数（brokenN，
=|当日成员 ∩ 昨日封板| − 其中今日仍封）修正后两边同为个位/十位量级
（如 机器人 8→5 / 10→5、半导体 1→0 / 3→1、大消费 3→4），可互比。

## 行集进出（可解释）

- `公告` / `其他`：解析为 event 实体（无成员定义）→ master 行集不含事件桶行（与
  「行集=分组名解析出的实体」一致）；打标事实仍在 `/jiuyan-action` 原值输出。
- `国产算力`（12-17/12-18）、`电池产业链`（12-17）、`电力`（12-18）：分组名解析到
  实体（算力/电池产业链/电力）后实体当日无封板成员 → 该实体不出行（legacy 分组
  成员口径下出行）；12-18 的 `算力` 行由 `国产算力` 组匹配到同一实体（id 匹配）。
- 未解析名（AI教育、热电）：行按分组原成员出行、masterBasis=false、档级
  unresolvedNames 披露，进提案队列。

## 跨代缺口（如实披露）

master 行的 `prevNode`/`prev2Count` 在历史边界不可考：前日档为 legacy 时代建成
（板块键=legacy 名），master 行按标准名/sectorId 取不到 → 如实 None（prevNodeFlip
标签），不冒充。切换后（P5）节点档按 master 口径重建，跨档 sectorId 关联成链后
该缺口只存在于切换日一次。

## P4 门核对

1. **叙事 diff 逐条可解释** ✓：两日 23 行差异全部带分类标签与字段级 diff（JSON 逐行）。
2. **同轴测试与读口形状契约测试绿** ✓：`test_sector_master_mode_adaptors.py` 20 例
  （含六路同轴契约、space_mode 近池候选、晋级同实体去重）+ 页面防回潮守卫 4 例 +
  dryrun 单测 3 例。
3. **legacy 下既有测试原样全绿** ✓：全量 pytest 对比 P3 基线零新增失败。

## 不在本次范围

- 竞价节点链（`auction_sector_nodes.py`）与题材龙头打标档（`theme_leader_label.py`）
  的 master 接线与四元组：受保护文件，等主会话收尾、提交后随 P5 批次执行。
- 接力链（relay-index/theme-cycle/market-cycle）按 sectorId 关联的档内重构：P5 切换
  时随档重建执行；P4 已完成读口 sectorId additive 与上游档（节点档/打标档）名字同轴。
