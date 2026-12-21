# 板块主数据预登记：统一「板块名」与「板块成员」（建设 → 清洗 → 回填/影子 → 证据重算 → 消费链切换）

> 立项 2026-12-19。本文是板块主数据合同的唯一来源：数据模型、成员定源规则、解析器语义、质检门禁、
> 适配层开关、阶段与门。**本计划不改任何判据、阈值、刻度**；它只替换「板块名 → 成员」这一层原料。
> 主对话同日的预登记草案已并入本文（其错配口径对照基线见附录 C），以本文为准。
> 状态以 §1 为准：未标「已落地」的内容均为拟新增合同，不得当作已上线事实引用。

## 0. 用户裁决（2026-12-19）

1. **暂停竞价节点 a2 与板块节点双轴**，以板块主数据为主线推进；v1 发布后重算证据，再决定两条轴、a2
   是否成立与刻度。
2. **成员主源现在定规则**（§3.1），不按证据事后挑口径；冲突板块的候选成员读数只进影子报告作诊断。
3. **一名一实体**（§3.2）；评审方式 = 评审表 + 命令行导入；范围 = 连消费链切换一起做。
4. **既有裁决不重问**（§3.5）。
5. 执行方为侧会话；主对话已停。
6. **产业树重名节点只取一个**（§3.2）：补拉后两个「存储芯片」节点同为当日批次时取成分最全的一个；
   主数据里一个名字只对应一个节点，不并存两个节点。
7. **消费整改五原则**（§10.1，方案已批准）：七套板块名在底层 Mongo 源头统一；合并并删除冗余数据集；
   API 读数归口一致；单元测试钉死「非必要不增加数据集」；前端页面按需消费展示层字段。
8. **消费整改方案批准**（§10）：§10.9 六个裁决点全部按「建议」列执行。

## 1. 状态

| 阶段 | 内容 | 状态 |
|---|---|---|
| P0 | 冻结与保全：对照表与产业树归档、基线指标、本文 | 已落地（2026-12-19） |
| P1 | 规则纯函数层、存储、来源适配、解析器、CLI、测试；集合允许清单与扫描测试；读数统一纯函数 | **已完成（2026-12-19）**：只读核心链与治理链（store/proposals/review/builder/resolver/qa/publish/scheduler + CLI）落地，全部 fake 测试 243 例通过；全程只读预演收敛（规模门过，解析率与时效留待裁决）；门检查 = 已确认导入与提案 dry-run 两次输出逐字一致；文档登记 api-cli / mongodb-migration-plan / architecture 完成；调度器未挂 main.py（P3） |
| P2 | 清洗评审（四张评审表）→ 导入（含三张表人工行与全部种子词表并入）→ publish v1 → 门 G1 | **已完成（2026-12-19，v1.1 已发布）**：已确认导入 417 实体 + 提案 391 条；四张评审表裁决由用户委托执行（hierarchy 90 同意 / 1 否决 + 定成员与规模确认 + Micro LED 退役；synonyms 242 同意 / 135 否决 / 5 改为；conflicts/buckets 只读备查），全部落 `sector_master_audit`。用户复核追加两条裁决（operator=user）：人工智能并入 AI应用；黄金/白银并入 贵金属（成员=黄金∪白银∪贵金属 标签并集）。**v1.2（2026-12-19）**：算力与 AI硬件同级——算力撤全部粗桶父边（AI硬件/国企人工智能/大模型/谷歌）并记入 `rejectedParents` 防再导入重挂（`_attach_under` 增加 rejectedParents 守卫）；AI影视、国企人工智能并入 AI应用（均为其子集，实体退役、别名改指）。**v1.3（2026-12-19）**：国企人工智能/大模型/谷歌三个名字不作粗桶（用户裁决）——大模型、谷歌转回概念型（type=concept、policy=kpl_theme、丢弃吸收来的节点引用，成员分别取 KPL 题材 51/33 只）并记 `coarseDenied=true`；防回退三守卫：`import_confirmed` 第二步不再转换 coarseDenied 实体、propose 对非粗桶根跳过投票挂接、评审批准拒绝向概念实体挂接。终态：479 active 实体、当日快照 464 个成员实体；七门全过（解析率 0/1748、时效 0、规模 0 越界——AI硬件 582 / 机器人 523 经规模确认放行）。裁决要点：失效节点 0004/0030 移除、Micro LED 实体退役、Micro LED→AI硬件 投票行否决（防失效节点混入）、机器人=12 投票子节点并集、6 条粗桶并集提案（华为/字节/汽车/特斯拉/石油化工/芯片）新建 |
| P3 | 回填 2026-11-17 起快照、影子对比、证据重算 → 门 G2/G3 | **进行中（2026-12-19）**：回填完成（11-17→12-18 共 24 个交易日，零失败，staticBasis 静态基准口径）；影子对比 `sector_master shadow`（12-17 / 12-18，结果落 `data/backups/sector_master/shadow-*.json`）——试盘池逐码 legacy board vs master 主归属：**含子板一致率 96.7% / 96.6%（≥95%，G2 门槛水平）**，严格同名一致率 68.9% / 76.0%（差值主要是 master 主归属取更细的节点实体，51/30 行属同分支子板，已单列 subBoard 不算分歧）；真分歧 4-5 行/日（AI硬件←液冷散热/硅/腾讯/海峡两岸/商业航天/半导体、半导体←存储、机器人←大消费）为 master 人工粗桶定义与 legacy 自动投票根的真实口径差，P4 dry-run 逐条复核；双空行 68/76 中 58 行 master 多归属（题材概念）有覆盖。**证据重算已完成（2026-12-19）**：
`backend/operations/sector_master_reevidence.py`（只读，镜像经 sources 适配层；JSON 落
`data/backups/sector_master/reevidence-2026-12-19.json`，报告 `docs/hotlist-jev/sector-master-reevidence-2026-12-19.md`）
对 11-17→12-18 全窗口做受控对照（只换成员源，其余原料逐键相同）：**竞价节点判据** 1296 板块-日，真判据翻转仅 9 次
（0.7%，None→auction_strong ×7 / 反向 ×2，净方向=master 成员覆盖更全使强承接更易命中，无系统性反转）+ 可考性差
113 次（旧根名 master 未解析→不可判）；**跟风轴** 645 龙头-日，0↔≥1 同带 67.6%，翻转双向不对称（zero→ge1 ×111 vs
反向 ×59）= 分布右移而非方向反转，「≥1 只」阈值是否重校准属 G3 裁决点；收盘链封板家数对照因 legacy 池为
space_mode+3日池语义重建受限（校验率 22-58%），仅供参考不进 G3。**G3 已裁决（2026-12-19，用户）**：① 竞价节点判据接受（强承接净 +5 为成员覆盖改善，
无语义漂移）；② **跟风轴改占池比例（方案 C）**——`sector_follow_count` 增发
`follow_pool`（同板除龙头外可数成员数：撮合涨幅与限制一半均可数）与 `follow_ratio`，
判档阈值单源 `SECTOR_FOLLOW_RATIO_TH = 0.2`（代码注释可调）；`reanchor_level` /
`struct_anchor` 接 `sector_follow_ratio` 入参，比例在判按 `ratio < 0.2` 判「无有效跟风」
（高位区 L5 降 L4），比例缺席回落绝对家数口径（`follow_n==0`，历史兼容位，诊断工具
新旧语义对照用）；可数池为空由「counted 真 0」收紧为「missing」（占池比例不可判，
不伪装 0 只）；叙事行增「占可数池 N%」披露，AMMO 戳换代 `2026-12-19a`；生产链
`auction_leader_label` 传参接通，8000 重启后生效。③ 收盘链封板家数对照重建受限，
P4 适配层切换时以生产链同源重算为准。**调度器已挂载 `backend/main.py`（2026-12-19）**：随应用启动/停止，
健康读口增 `sectorMaster` 键；KPL 盘中补跑晚于当日快照时自动重建一次（见 §8），8000 重启后生效。**P3 完成** |
| P4 | 统一读数层、API 归口、前端二次推导后移、写入口四元组（开关后） | **已完成（2026-12-19，开关默认 legacy）**：设置项 `QUANT_BOARD_SECTOR_MASTER_MODE`（§10.4）+ 单源开关 `sector_master/mode.py`；原语分支六处（root_alias_map / root_index(_meta) / board_index / board_attribution / static_members / 事件桶词表）+ 收盘链 master 成员源（`sector_master/readers.py`：行集仍由打标分组名选定、实体全成员计读数、prev 统计按实体 sectorId 关联、晋级链全成员口径）+ 复盘链（apply_boards_master：board=主归属标准名 + boards 多归属）+ 竞价龙头打标链（板籍名归一、同板池=实体成员、档级 membershipBasis/masterVersion/sectorId 四元组）+ 节点档四元组（membershipBasis/masterVersion/unresolvedNames + 行级 sectorId/masterBasis）；API 归口 additive（/jiuyan-action sectorId+isEventBucket、/sector-nodes sectorId、/auction-trial boardsAll+sectorId、/auction-leaders 与 /theme-leaders sectorId、relayStructure.sectors[].isEventBucket）；前端四处后移（kpl-trial 弃客户端查表与事件桶词表消费 isEventBucket/boardsAll、lianban 跨 API 关联换 sectorId 键+模糊匹配退役单键化、leaders-tl isEventBucket 字段优先、reviews 单源 board）+ 防回潮守卫测试。**dry-run 回放 12-17/12-18 完成（只读、写捕获库零落盘）**：23 行差异逐条可解释（memberUniverse×22 / leaderRechoose×11 / nodeFlip×9 / nameOnly×8 / prevNodeFlip×6），封板家数同源重算对照 15 行（G3 裁决③，方向无系统性反转），行集进出与跨代 prevNode 缺口如实披露（报告 `sector-master-dryrun-2026-12-19.md`）；镜像读法经 sources 适配层守卫通过。**未含（受保护文件延后）**：auction_sector_nodes.py 委托与题材龙头打标档接线（主会话收尾后随 P5）、接力链 sectorId 档内重构（P5 随档重建）。全量 pytest 零新增失败（legacy 原样全绿）。**评审修复（独立评审 P4，2026-12-19）**：P0 prev 统计口径（prevTotal/prevStill/prevZhabanN 改按当日成员 ∩ 昨日封板/触板集合，修复前断板分母误用昨日全成员致 brokenN 虚大）并重放 dry-run 更正报告解读；P1 晋级链同实体去重、aggStatic 传当日快照日、解析器快照缓存嵌 db 强引用；其余过程性注释措辞/测试恒真断言/打标档读口归一 sources 等评审意见同批清理。**P5 前置批次（主会话收尾后）**：竞价节点链装配层 master 分支——`load_auction_board_inputs` 成员宇宙换快照全成员（一股多实体各计一次）、行集与 T-1 档行按 sectorId/别名归一到标准名、昨日封板池按实体归属分板、当日档缺回落 ≤date 最新档并在档级 meta 披露（`meta.masterStale`/`meta.membershipSnapshotDate`，`meta.boardMeta.stale` 同真）、≤date 全无快照整档降级（`meta.masterUnavailable`，注册表读失败同走此降级）；结算档行级 `sectorId` 为冻结行键集之外的新增键（既有行键逐键不变）+ 档级 `masterVersion`；纯计算层零改动。扫描链（名字全集/提案）的 `board_index` 一律 `allow_lazy=False`（只读不触发懒构建）。题材龙头打标档写入口挂载随该文件主会话提交后落地（读口已有按别名解析的 sectorId 兜底，不阻塞切换） |
| P5 | 同轴切换与观察 | **代码接线完成（2026-12-19），生产已切 master**（`quant-board/.env.local` 自 2026-12-19 21:49 起为 `QUANT_BOARD_SECTOR_MASTER_MODE=master`，:8002/:8000/:8008/:8001 于 2026-12-20 08:42 重启生效；代码默认值仍为 legacy，回退 = 改 `.env.local` + 重启）。已落地：① 接力链主装配 master 视图——三日板块按关联键归并（`_boards_view_master`：别名分组并实体、按 code 去重），板块行 `name`=实体标准名 + `sectorId`/`masterBasis`/`isEventBucket`，存活/晋级计数与存活名单按关联键归并，`top3Streak`/`mainline.sustain` 走视图，`mainline` 带 `sectorId`；泛板块排除用实体域 `isEventBucket` 替代 `_PSEUDO_BOARDS` 名单（未解析名不作泛板块）；`theme_evidence_lines`/`theme_ladder_lines` 同改走视图；接力档档级 `membershipBasis`/`masterVersion`/`unresolvedNames`（三日分组未解析名）。② 题材周期状态机跨日续态键改 `link_key`（已落库文档 `sectorId` 优先、旧档按别名表解析、退归一名），每日文档加 `sectorId`（`board` 仍存来源原值），`/theme-leaders` join additive 透出 `cycleSectorId`；`market_cycle` 为市场级单状态机、无按板块跨日键，不改。③ 观察工具 `backend/operations/sector_master_observe.py`（只读、零写库、快照 `allow_lazy=False`）：六路档逐日挂载披露 + 事实信号（不设阈值）、起点自动侦测（侦测不到且无 `--since` 非零退出不落产物）、`--json` 落 `data/backups/sector_master/`，已接 `sector_master observe` CLI 子命令。**评审修复（独立评审 P5，2026-12-20）**：P0 题材周期档事件证据键错配（`evidence.events` 误按续态键取数恒空）改按原始名取数；P1 同日同实体多来源名各自步进、windows/terminated/rounds 同键互相覆盖 → 当日 universe 按续态键归并、每实体×轨每日单步，组内各来源名各出一份同状态文档（`sourceNames`/`evidence.sourceNodes` 披露），节点取值冲突记不可判（`node=None` 不择一；触发场景=重放切换前日子/名字漂移，非稳态常态）；P1 接力链行级 `top3Streak` 回看窗不足被截断（视图只含三日轴、`_sector_top3_streaks` 回看 9 日）→ master 视图日期集并入回看窗；14 个 legacy 断言测试显式钉 `master_mode=False`（缺省已随 `.env.local` 切 master，不钉随环境红绿不一）；复核补钉其余 31 处同类遗漏（竞品节点装配/龙一归属/池外晋级/区间高度/两路复盘/行业映射/竞价龙头标签/证据重算），collection_access 访问面期望按 legacy/master 双模式各钉一版（master 分支粗桶名改读主数据快照），全量 pytest 环境无关全绿；试盘页展示归属收口（用户裁决：每股一行一板块，读口 additive `boardDisplay`=韭研分组名>链顶实体 `resolver.top_membership`，多归属只进筛选与悬停披露，legacy 逐字不变；粗桶覆盖 95% 门槛实测不达——legacy 72.1%/master 上卷 49.1%，改按单一展示名口径落地）；复盘链主归属缺席链顶兜底（用户报上涨/下跌复盘大量未分板块：1515 只股归属全为题材概念型，§3.7 产业树择序不产生主归属——legacy 同样未分非 master 回归；`apply_boards_master` 主归属缺席时回落 `top_membership`，`boardSource='sector_master_top'` 留痕，全市场链顶兜底新增 1515 只、零归属股两环境同样未分）；竞价节点档行集收口（12-21 盘中首次 master 结算即暴露：336 行 vs legacy 54，机器人家族 11 行——boardBridge 多归属不再派生行，行集=T-1 档实体 ∪ 试盘行 boardDisplay，成员宇宙/分板计数不变，当日档删除重结算后 86 行、机器人 1 行）；文档与生产事实同步（已切 master）。P2：续跑档 sectorId 指向退役/未知实体按名重解析取在役实体；接力链注册表读失败入 degraded 并落档级 `masterRegistryError`；题材周期档注册表读失败不阻断落档、续态键退名字等值并随档带 `masterRegistryError`；周期档对账键 master 分支改按实体键（重放/补跑切换前 legacy 打标档时分组名≠标准名不再被当「台账未覆盖」静默跳过）；观察工具「旧基准」信号只按自动侦测起点产出；themeCycle 段增 `aliasMergedDocs`；归并视图无 code 股行不再丢弃。legacy 模式全部路径行为逐字不变（master 逻辑一律在 `master_mode()` 判定后）。**观察期自首个 master 收盘节点档起算 5 个交易日（`sector_master observe` 逐日披露），期满做回退决策** |
| P6 | 清源：并入校验 → 归档 → 删代码 → 逐个 drop 冗余集合 | 未开始 |
| P7 | 常态治理与守卫 | 未开始 |

切换前所有消费方仍走 legacy 路径，行为与现状逐字一致。

## 2. 问题与基线

**问题**：板块名有多套，名字被当主键；成员由各链各自推导。昨日封板家数（n1）与今日竞价涨停家数（n0a）
不在同一批成员上计算，「零承接 / 有承接」不可比。继续在链内加查找兜底只会把错配固化进判档规则。

**基线**（2026-12-19 只读实测；口径见附录 A，`python -m backend.operations.sector_master baseline` 可复现）：

| 指标 | 值 |
|---|---|
| 名字体系（2026-12-01 起） | 收盘节点档 51 / 竞价龙头打标档 96 / 韭研产业树 164 / KPL 题材 252 / 打标链题材档 38 / 粗桶主名 57 / 涨停打标分组（近 60 档）85；KPL 板块标签（打板页 `plate`，11-16 起）478 个原始词 |
| 七套名字并集 | 463 个；其中 72 个在现行机制下全不命中（事件桶 4 个）。按体系：收盘档 13、竞价龙头打标档 27、KPL 题材 42、打标链题材档 10、涨停打标分组 15 |
| 三张对照表 | `sector_industry_mapping` 87 行（exact 30 / contains 26 / multi-union 3 / manual 28），**最新更新 2026-10-25，已停更**；`theme_industry_mapping` 315 行（72 / 81 / 8 / manual 154），最新 2026-12-17；`jiuyan_industry_root_mapping` 135 行（auto_vote 114 / manual 21），最新 2026-12-18 |
| 别名 | `jiuyan_root_alias` 集合**不存在**，全库无写入方；代码内 `ROOT_ALIAS_SEED` 46 条 |
| 事件桶 | `VOTE_EXCLUDE` 13 词；`theme_dict_governance`：familyLinks 18、excludeThemeNames 3、crossCutBoards 21、aliasPairs 0 |
| 个股归属级联（2026-12-18 试盘池 222 行） | ①产业树粗桶 144 / ②名称桥 14 / ③近 60 日打标分组 25 / ④无归属 39 |
| 收盘档 51 个板块名的成员口径 | ≥2 种非空成员定义 21 个；最大 Jaccard <0.5 判冲突 12 个；无任何成员来源 19 个（含 3 个事件桶） |
| 产业树原料 | 165 节点、164 个名字；**三个批次并存**：138 @2026-12-16、24 @2026-12-02、3 @2026-10-25；**重名节点「存储芯片」**：`0057`（85 只，批次 10-25）与 `0075`（22 只，批次 12-16），`board_index` 按 `_id` 升序取首个 → 生效的是陈旧的 85 只清单；另有 7 个一级节点只在 AI 树、无成分档；`board_index` 的 meta 只报最大批次。AI 树全树同名同层共 8 组：一级「存储芯片」1 组，二级 7 组（无成分档，主数据不引用） |
| KPL 题材成分 | `theme_stock_mappings` 14224 行更新时间**全停在 2026-12-16**，12-17、12-18 两个交易日未刷新（08:30 调度器无补跑，进程在 08:30 后启动当天即不刷） |
| `board_index` | nodes 165 / codes 3438 / rootMapped 135 |

典型冲突（粗桶 A / 映射表并集 B / KPL 同名题材 C 的成员数）：大消费 308 vs 14、半导体 223 vs 58、
机器人 318 vs 374、电池产业链 147 vs 229、医疗医药 273 vs 194、AI应用 12 vs 39、端侧AI 5 vs 21、
商业航天 113 / 79 / 353、AI硬件 372 / 395 / 378。全表见附录 B。

## 3. 已定决策

1. **成员主源现在定**：产业型以韭研产业树节点成分为准；题材概念型以 KPL 题材成分为准，无成分时用涨停
   原因标签共现成分（弱成员、低置信）；事件/风格桶显式排除、不参与板块效应逻辑；粗桶是**显式子节点清单**，
   成员为子节点并集，只作展示聚合。不按证据事后挑口径：那样等于在约 150 个板块日上择优，重算不再是干净检验。
2. **一名一实体**：一个归一后的名字在任何体系里只指向一个实体。同名成员差异分两类处理：
   - 产业树节点与 KPL 同名题材之间的差异，由第 1 条规则直接裁定——实体 = 产业树节点，KPL 名是其别名，
     KPL 成分不参与成员。**不逐个裁决**；评审表②只读备查，可覆写为「成员改取 KPL 题材成分」。
   - 必须裁决的冲突（评审表②，裁决前该名字保持未解析）：两份及以上已确认定义对同一粗桶给出互不包含的
     子节点清单；已确认别名的目标名没有任何实体。
   - **产业树重名节点只取一个**（不进评审）：同名节点按 批次最新 → 成分最全 → 节点 code 升序 择一进主数据，
     落选节点不建实体、不进任何实体的 `nodeCodes`，记入被选实体 `membership.droppedNodeCodes` 备查。择一在
     导入时定下；之后上游刷新不自动切换，落选节点批次更新或成分更多时进 `conflict` 提案。
3. **板块日口径**：板块日 T 的全部读数（n1、n0a、晋级数、跟风数）用同一份成员快照——T 日 08:50 快照
   （竞价前可得）；历史重放无当日档时取 `_id ≤ T` 的最新一档，不取未来。
4. **评审方式**：评审表（Markdown）+ 命令行导入。
5. **既有裁决不重问**：三张表的 manual 行（28 + 154 + 21 = 203 条）、`ROOT_ALIAS_SEED` 46 条、
   `theme_dict_governance.familyLinks` 18 对、事件桶停用词（`VOTE_EXCLUDE` / `EXCLUDE_WORDS`）作为已确认导入。
6. **机器建议只作提案**：现有引擎（`suggest_for` 的 exact/contains/multi-union、`build_root_votes` 的成分重叠
   投票）从「运行时查找」降级为「离线提案器」，产出 pending 提案，由评审表裁决。P6 清源后三张对照表删除，
   提案器输入域 = 名字全集 ∪ 主数据实体名（产业树与 KPL 名录经主数据来源适配读取）。
7. **主归属择序 v1 沿用现行规则**：个股主归属 = 包含该股的最早产业树节点（节点 `_id` 升序）所属实体；不为
   「按关联强度择优」另立规则（会改变大量个股归属，留待主数据稳定后另议）。
8. **冻结**：即日起不在任何链内新增名称兜底或成员兜底。

## 4. 数据模型（治理层新集合，落 `dragon_board_quant`）

### 4.1 `sector_master`（实体）

```
_id: "sm-NNNN"（创建时顺序分配，改名不变；"_release" 保留给发布文档）
name: 标准名
type: industry | coarse | concept | event | style
status: active | pending | retired
parents: [sectorId]      children: [sectorId]        # coarse 的 children 即显式子节点清单
membership: {policy, nodeCodes[], droppedNodeCodes[], themeIds[], tagNames[], windowDays, confidence, reviewed, decidedBy, decidedAt}
sourceNames: {jiuyan[], kplTheme[], actionGroup[]}
createdAt / updatedAt / decidedBy / decidedAt
```

- `policy`：`tree_node`（单节点成分）/ `children_union`（子节点并集）/ `kpl_theme`（题材成分）/
  `tag_cooccurrence`（标签共现，低置信）/ `none`（事件/风格桶）。
- 产业树节点以 **code**（`jiuyan_industry_stocks._id`）引用，不以名字引用。一个归一名只对应一个节点：同名
  节点（存储芯片 `0057`/`0075`）按 §3.2 择一；落选节点不提供成分，引用它的实体记入快照
  `qa.duplicateNodeRefs` 并拦发布。
- 粗桶名同时是产业树节点名时（如「半导体」），只建**一个** coarse 实体，`nodeCodes` 含自身节点。
- `_release` 文档：`{version, publishedAt, gates}`。发布 = §9 门禁全过后的版本戳；解析器只认 `status=active`
  的实体与别名，无发布文档时快照 `version=draft`。

### 4.2 `sector_master_alias`（名称注册，同时是待审队列）

```
_id: 归一后的名字
name / rawNames[] / sectorId / sourceSystems[] / occurrences{体系: 次数} / firstSeen / lastSeen
matchType / confidence
state: active | pending | rejected | retired
proposal: {kind, suggestion, options, evidence}      # pending 时必填
decidedBy / decidedAt / note
```

- 归一化规则（单一实现 `sector_master_rules.normalize_name`）：去首尾空白 → 全角括号转半角 → 去尾部计数括号
  「半导体(3)」→ 去 `概念板块/概念/板块` 后缀。不做大小写折叠、不做运行时模糊匹配。
- `_id` 不带来源体系：同一名字跨体系只有一条别名记录，`sourceSystems[]` 与 `occurrences` 记录哪些体系在用、
  用了多少次。这是 n1 与 n0a 可比的充分条件，也是门禁「一名多实体冲突 = 0」的落点。
- `proposal.kind`：`synonym`（同义归并）/ `new_entity`（未收录名建实体）/ `conflict`（必须裁决的冲突）/
  `bucket`（事件/风格桶）/ `hierarchy`（父子与粗桶子节点）/ `membership`（已确认别名目标无实体的粗桶定成员）/
  `composite`（复合名）。产业树重名节点按 §3.2 择一，落选者变优时记 `conflict`；择一结果在评审表②只读备查。
- 待审队列 = `state=pending` 的别名与 `status=pending` 的实体，不另建队列表。

### 4.3 `sector_master_snapshot`（按日成员快照）

```
_id: 交易日   version   builtAt   builtBy: scheduler | lazy | backfill | manual
basis: {treeBatch, treeBatches{code: batchDate}, kplRefreshedAt, tagWindow, backfill, staticBasis}
sectors: {sectorId: {codes[], n, policy, confidence, basisDate}}
primary: {code6: 主归属名}          # 构建时按 §3.7 择序算好，适配层直接取用
unresolvedNames: [{name, sourceSystems[]}]
qa: {...}   digest
```

历史日一经写入不改写；显式 `build --date D --force` 才重算并写审计。`staticBasis=true` 表示该日成员取自
最新态而非当日态（回填日、懒构建日）。按日而非按变更留版：读取是一次主键查找，历史档不需要回填 `validTo`，
且每日快照自带当日质检。

### 4.4 `sector_master_audit`

每次导入/发布/重算/单条裁决写一条：`{at, action, target, before, after, batch, operator}`。

## 5. 来源与成员定源（只读适配，不改名不复制）

| 实体类型 | 成员来源 | 现状与缺口 |
|---|---|---|
| industry | `jiuyan_industry_stocks` 节点 `stocks`；层级取 `jiuyan_ai_industry` 的 `level/parentCode/path` | 周批、三批次并存（§2）；快照逐节点记 `batchDate` |
| coarse | `nodeCodes` 并集（显式清单） | 取代自动投票的隐式结果 |
| concept | `themes` + `theme_stock_mappings`（每日 08:30 刷新）；无成分时用 `kpl_daban_pool` 的 `plate/zt_reason` 标签与 `jiuyan_action` 分组近 60 日共现 | 每日最新态、无历史；刷新调度已带补跑（§13） |
| event / style | 无成员 | 5 套停用词（`VOTE_EXCLUDE` / `EXCLUDE_WORDS` / `EXCLUDE_BOARDS` / `excludeThemeNames` / `NOT_A_THEME`）并入 + 评审 |

只提供名字、不提供成员的来源（名字全集要覆盖）：`kpl_daban_pool` 的 `plate` / `zt_reason` / `quotas` 标签、
`kpl_morning_bidding_raw` 的 `plate` 标签与试盘行 `bk_name`、`jiuyan_action` 分组名、各档 `board` 字段。

主数据从第一天起按日留快照，补上韭研树与 KPL 成分「只留最新态」的缺口。三张既有对照表、治理文档与代码内种子
是已确认项的导入源，自动行降为提案；全部并入后删除（§10.8）。

## 6. 解析器（单一实现 `resolver.py`）

- `resolve_sector(name) -> {sectorId, name, type} | None`：只认 `active` 别名；未解析如实返回 `None`，
  调用方把名字记入快照 `unresolvedNames`。**不做运行时模糊兜底。**
- `members_of(sectorId, date) -> {codes, n, policy, confidence, basisDate} | None`
- `members_of_name(name, date)`：解析后取成员。
- `snapshot_for(date)`：取 `_id ≤ date` 的最新快照；date 为当日交易日且无档时懒构建（`builtBy=lazy`）；
  更早的日期无档则返回不可考。
- `profile(code, date)`：个股的多归属清单（产业型 + 题材概念型）。
- 300 秒进程缓存；`reset_sector_master_cache()` 供测试与导入后清缓存。

## 7. 提案与评审

- `propose`：扫描名字全集（近 20 个交易日七个体系的名字 ∪ 产业树节点 ∪ KPL 题材），生成 pending 提案，幂等。
  KPL 板块标签（`plate` / `bk_name`）只作提案来源，不进解析率分母：master 模式下个股的题材归属直接取
  KPL 题材成分，不再经 `bk_name` 桥。归一后与某个 active 实体同名的名字属正交等价，自动落 active 别名。
- 已确认导入 `import-confirmed`：§3.5 的 203 + 46 + 18 + 事件桶，落为 `active`，`decidedBy=legacy-confirmed`。
  按固定顺序处理，结果与输入顺序无关：
  1. **来源原生实体**：产业树节点 → industry（每个归一名一个实体，`nodeCodes` 只含 §3.2 择一的节点，落选节点
     记入 `droppedNodeCodes`）；KPL 题材名不与树节点同名 → concept；事件桶停用词 → event。
  2. **粗桶的已确认定义**（两类取并集，都是人工定过的）：`jiuyan_industry_root_mapping` manual 行（节点 →
     粗桶，自指行跳过）与多目标人工映射行（`sector_industry_mapping` 14 条、`theme_industry_mapping` 26 条）。
     粗桶名尚无实体则建 coarse；已是 industry 实体则转为 coarse；`nodeCodes` = 各来源子节点 ∪ 自身节点
     （名字本身是产业树节点时）。两类清单互不包含时实体置 `pending` 并列冲突提案（建议取并集），
     裁决前该名未解析；目前没有这种情形（人工对照行的子节点都是映射行的子集）。
  3. **已确认别名**：单目标人工映射行、`ROOT_ALIAS_SEED`。目标名无实体 → 建 `pending` 的 coarse 实体 +
     `membership` 提案，别名本身仍为已确认。**目标名自身是已确认粗桶时按层级处理不并名**：目标已是其子节点
     则与定义一致；否则把本粗桶挂到目标粗桶之下（已确认行直接生效），目标粗桶无实体则新建。粗桶名的成员来源
     保留自身定义，防止「粗桶被单目标行并进自己的子节点」（AI硬件→算力概念 实测会发生这种环）。
  4. **并入**：别名的源名本身是实体名、目标是另一实体时，源实体并入目标（`status=retired`、`mergedInto`，
     `nodeCodes`/`themeIds` 转入目标）。目标名已按另一条同义行并入他实体时沿 `mergedInto` 取最终存活实体；
     源已是目标的子粗桶（父并入子）时不并入；并入后目标按成员来源重算定源（有节点→并集/tree_node，
     仅题材→kpl_theme，不出零成员实体），目标原「成员待定」提案作废。产业树节点的名字被已确认别名指向粗桶
     （如 家电→大消费、康宁概念→AI硬件）即走此规则，与现行 `board_index` 的归一结果一致。
  5. **父子边**：`theme_dict_governance.familyLinks`，两端实体都已 retire 的跳过并报告。
- 其余名字由 `propose` 生成 pending 提案：
  - 旧对照表的自动行（exact / contains / multi-union / auto_vote）一律降为提案，不直接生效。
  - 复合名（顿号、斜杠连接的两个题材，如「并购重组、汽车类」）不建实体，列为提案（建议忽略或拆分），
    解析返回未解析。
  - 同名产业树节点与 KPL 题材按 §3.2 直接落别名，差异读数记在别名 `evidence.crossSource` 上。
- 四张评审表（`sheet --kind …`，渲染到仓库根 `tmp/sector_master/`），表内**分节**并按权重排序，编号分配后
  同一数据两次渲染稳定；导入时核对编号对应的对象列与当前数据一致（不一致=评审表过期，拒绝该行提示重渲）：
  1. `synonyms`：同义归并与未收录名归实体；第一节=进解析率的名字（收盘节点/龙头打标/打标分组在用，
     未解析会拦发布，须裁决），第二节=不进解析率的（仅打标链题材与竞价板块标签）。证据与成员定源同原料同窗：
     各体系出现次数、标签共现成员数（涨停池标签∪打标分组，60 档）、竞价板块标签单列不混算、样本成员在已建
     快照实体里的落点 Top3；新建类建议按样本成员数给出（低于规模下限注明须确认规模，无成员注明不能新建）。
  2. `conflicts`：必须裁决的冲突（§3.2 第二类）+ 同名树/KPL 差异的只读备查清单（可覆写为「改为KPL成分」）
     + 产业树重名节点择一的只读备查行；
  3. `buckets`：事件/风格桶清单（含 `crossCutBoards` 的横切题材、复合名）+ 已导入事件/风格桶的只读备查行；
  4. `hierarchy`：第一节=挂到粗桶（自动投票行逐节点裁决，按粗桶聚集）；第二节=粗桶定成员（自动投票给出的
     子节点名单**不整体生效**，同意 = 已同意归入本粗桶的子节点并集，全部否决则退役）；第三节=来源时效不过的
     被引用节点（最新快照 `qa.staleTreeNodes`，批次落后与无成分档同表，逐实体逐节点一行）；第四节=规模越界。
- `import --file <评审表>`：解析「裁决」列——`同意` / `否决` / `改为 <实体名或ID>` / `退役` / 留空（仍 pending）；
  `--accept-blank` 把留空按「同意建议」处理（需在导入命令上显式给出）。每次导入写审计与批次号。
- 「同意」防呆：新建类提案无标签共现成员时拒绝（防落零成员实体）；标签共现定源在样本窗口无成员时拒绝；
  自动投票型定源在无已同意子节点时拒绝。
- 来源时效节点行的四种落点：`同意` = 从成员来源移除该节点（移除后无成员来源的实体转 pending，不出空成员实体，
  并挂成员定源行：成员取标签共现或退役）；`改为KPL成分` = 移除该节点且成员改取同名 KPL 题材（无同名题材时拒绝）；
  `否决` = 保留并登记（行内标「已否决移除」，来源时效门继续不过）；`退役` = 实体退役，指向它的 active 别名转
  rejected（已裁决忽略）。成员定源行同样支持 `退役`。
- 评审顺序：裁决导入改变实体与别名后，须 `build --force` 重建当日快照再 `qa` / `publish`——规模与时效两门读已存
  快照，可复现门以当前数据重算摘要比对，未重建时发布被拦并给出 `digest_mismatch`。

## 8. 快照、回填与调度

- 交易日 **08:50** 构建（排在 KPL 成分 08:30 刷新之后）：当日快照 + 提案增量 + 质检。调度器挂
  `backend/main.py` lifespan，照 `ThemeMappingRefreshScheduler` 范式，但**必须带补跑**：进程在 08:50 之后
  启动且当日为交易日、当日无档时立即补建一次。交易日用 `trading_calendar.is_trading_day_cached`
  （不抛异常版：桥 → 本地缓存 → 工作日启发）；交易日轴取 `jiuyan_action` final 档日期。
- 构建前先等当日 KPL 成分刷新完成（每 30 秒查 `theme_metadata.lastCompleteAt`，08:50 起最长 40 分钟），避免与
  KPL 补跑并发时取到前一日的题材成分；超时照常构建并记录。质检门未过与等待超时都进调度器 `lastError`。
  **KPL 晚到后的一次性重建**：当日快照已建但其 `basis.kplRefreshedAt` 早于当日、且 KPL 当日刷新在其后才完成的，重建一次当日快照（`force` 替换旧档、写 `rebuild_snapshot` 审计、清解析器缓存）并复检门禁；当日至多重建一次（成败都不再重试），待定期间每 5 分钟轮询，15:00 后不再重建，非交易日不重建。重建时间与结果进调度器状态 `lastRebuildAt` / `lastResult.kplRebuild`。
- `backfill --from 2026-11-17`：韭研树与 KPL 成分无历史，回填日用最新态作静态基准（`staticBasis=true`），
  标签窗口按日档还原；证据重算报告同口径披露。

## 9. 质检与门禁（`publish` 不过门不发版）

| 门 | 判据 | 当前状态 |
|---|---|---|
| 解析率 | 近 20 个交易日七个体系名字全集，按出现次数加权的未解析占比 ≤2%；已裁决忽略（rejected）单列不计入；未解析名单全量列出 | 待 P2 |
| 一名多实体冲突 | 同一归一名字对应 ≥2 个非 rejected 别名 = 0；同一归一名下 ≥2 个非 retired 实体 = 0 | 待 P2 |
| 同名节点择一 | 被实体引用的产业树节点都是其归一名下的被选节点（快照 `qa.duplicateNodeRefs` 为空） | 待 P2 |
| 成员规模 | industry / coarse / concept 实体成员数在 [5, 500]；越界须有评审结论 | 待 P2 |
| 跨来源成员差异 | §3.2 第二类冲突（已确认定义互不包含、已确认别名目标无实体）未裁决数 = 0；第一类按规则视为已决，差异读数全量列出 | 待 P2 |
| 来源时效 | 每个被引用产业树节点的 `batchDate` 距快照日 ≤7 个交易日；被引用节点在产业树里已不存在 = 时效不可考，同样拦门；KPL 题材成分刷新距快照日 ≤1 个交易日 | **补拉中**：产业树补拉进行中；KPL 成分已刷新至 12-19 |
| 快照可复现 | 同输入重建的 `digest` 与已存快照一致 | — |

来源时效门当前会拦住发布，产业树补拉是上游采集的真实调用（用户已授权，补拉中，§13）。门不设豁免开关；
要豁免须改本文并留审计。

## 10. 消费整改方案（源头统一 · 合并删冗 · 读数归口 · 测试钉死 · 前端按需）

> 状态：**已批准（2026-12-19）**，取代原「薄适配层 + 消费方零改动」方案。三路只读侦察（原语与分析层、
> 运维 / API / 叙事 / 归档层、前端 / 页面 / 测试 / 文档层）的结论已并入本节，消费点明细见附录 D。

### 10.0 侦察结论（为什么要重做本节）

- 规模：板块原语约 60 个生产调用点、读数语义矩阵三路合计 50 余行、5 个归档写入口、18 条 API 读口、
  7 个叙事构建器、前端约 25 个消费点、钉住现有板块行为的测试 34 个文件。
- 七套名字之外，成员还有**七套各自推导的口径**：打标分组封板成员（收盘节点链 count / prevCount / promN /
  countSeries）、近 10 日封板池并集（aggN10、sector-pulse）、产业树一股一板（`board_index`，竞价节点链
  n0a / promA）、映射表并集（`static_members`，aggStatic）、KPL 题材成分（竞价龙头 KPL 兜底）、选股人群按板名
  分组（两套打标档的板块成员）、涨停原因标签共现。
- 名字处理各自为政：11 处本地归一实现、5 套事件桶停用词表、3 张对照表 + 1 份治理文档 + 9 组代码内种子词表。
  读口归一只做了 `/sector-nodes` 选中日、`/sector-pulse`、`/jiuyan-action` 三处；`/theme-leaders`、
  `/limitup-labels` 原值输出，`/sector-nodes` 的 `series` 行未归一。
- 前端 4 处自建板块逻辑：试盘页别名查表与事件桶过滤、三路成员客户端拼装；连板页自造模糊名字匹配查「今封」；
  题材龙头页硬编码事件桶。六路 API 之间靠板块名**精确等值**关联，任何一路单独归一，页面即静默显示「--」。
- 原 §10 只覆盖 `board_index` / `board_attribution` / `static_members` / 别名四个原语，漏掉：收盘节点链全部读数、
  竞价龙头板籍四级序（KPL 兜底）、aggN10 判档原料、`/sector-name-check` 读口、`diagnose_auction_anchor_reestimate`、
  前端消费点。原文「`resolve_board_members` 三级查找」在工作区不存在该符号；「事件桶 3 处调用点」实为 4 处。

### 10.1 整改原则（用户裁决 2026-12-19）

1. 七套板块名在**底层 Mongo 数据源头上统一**：板块身份 = `sector_master` 实体，名字经 `sector_master_alias` 解析，
   成员 = `sector_master_snapshot` 按日快照；其余集合只分三类——上游镜像（只读原料）、下游派生档（新写入带实体
   ID）、待删除的冗余对照。
2. **合并并删除冗余数据集**：三张对照表、治理文档与代码内种子并入主数据后删除；删除前先归档，逐个集合显式 drop。
3. **API 读数归口一致**：每条 API 的每个板块字段只从主数据一个口取数；所有板块名字段输出标准名。
4. **单元测试钉死「非必要不增加数据集」**：全库集合允许清单 + 扫描测试，清单外的集合访问即测试失败。
5. **前端页面消费展示层字段，按需调用**：页面不做板块名归一、成员拼装或模糊匹配，归一结果由后端给出。

### 10.2 源头统一：集合分类处置

| 类别 | 集合 / 常量 | 处置 |
|---|---|---|
| 主数据（唯一事实源） | `sector_master`、`sector_master_alias`、`sector_master_snapshot`、`sector_master_audit` | 新建；与待删的 4 个集合相抵，净增 0 |
| 上游镜像（只读原料） | `jiuyan_ai_industry`、`jiuyan_industry_stocks`、`jiuyan_action`、`kpl_daban_pool`、`kpl_morning_bidding_raw`、`themes`、`theme_stock_mappings` | 保留。只允许各自采集写方与 `sector_master/sources.py` 访问，业务链不得直读（§10.7 守卫） |
| 冗余对照（并入后删除） | `sector_industry_mapping`（87 行）、`theme_industry_mapping`（315）、`jiuyan_industry_root_mapping`（135）、`theme_dict_governance`（1 文档）；`jiuyan_root_alias` 不存在，永不建 | §7 `import-confirmed` 并入；P6 清源（§10.8） |
| 代码内种子（并入后删常量） | `ROOT_ALIAS_SEED`（46）、`VOTE_EXCLUDE`（13）、`EXCLUDE_WORDS`（8）、`EXCLUDE_BOARDS`（7）、`EXCLUDE_THEME_NAMES`（3）、`FAMILY_LINKS`（18）、`CROSS_CUT_BOARDS`（21）、`NOT_A_THEME`（5）、relay 页 `PSEUDO_BOARDS`（3） | 别名类 → `sector_master_alias`；停用词类 → event / style 实体（原始变体全量入别名）；父子类 → 实体 `parents`。消费点全部改读 `resolve_sector` / `event_bucket_names` |
| 语料匹配桥（登记保留） | `theme_event_digest.ALIASES`（30+）、`_STRENGTH_BOARD_ALIASES`、`GENERIC_NODE_NAMES` / `GENERIC_ANCHORS`、KPL plate_id 体系 | 名字 → 语料关键词 / 板块排行的匹配，不判板块身份；不入主数据、不删除 |
| 下游派生档（保留，写入口归一） | 收盘节点档、竞价节点档、两套打标档、选股人群冻结档、`hotlist_jev_theme_cycle`、`hotlist_jev_leader_wzs`、`hotlist_jev_market_cycle`、relay 档 | 不删；新写入按 §10.3；跨档关联键换成实体 ID |

### 10.3 写入口归一（历史档不改写）

下游派生档的**新写入**统一存四元组：`board`（来源原值，备查）、`boardStd`（主数据标准名；解析失败为空并把名字记入
当档 `unresolvedNames`，不猜）、`sectorId`（实体 ID，跨档关联与聚合的唯一键）、`boardSystem`（来源体系枚举）。
档级加 `membershipBasis`（`label_group` | `sector_master`）与 `masterVersion`。

- 跨档关联（节点档 T-1 档、`board_count_history`、`theme_cycle` 的板块 × 阶段键、竞价档 n1）从「名字精确匹配」改为
  按 `sectorId` 关联——改名将不再造成「收盘链计 0、竞价链不可考」的分歧。
- 历史档不改写：读旧档时按当前别名表解析；解析失败的名字照常出行并标 `unresolved`。
- 上游镜像保持原值采集，归一只发生在其下游写入口。
- 落点注记（2026-12-19 P4 实现）：master 模式新写入的行级 `board` 直接存标准名
  （未解析=原名），来源原值进 `rawBoard`——不单设 `boardStd` 键。读侧「按当前别名表
  解析」对历史档（board=原值）与新档（board=标准名）同一规则成立；跨档关联与聚合的
  唯一键仍是行级 `sectorId`。已落四元组的档：收盘节点档、竞价龙头打标档/选股人群冻结档
  （打标档 `membershipBasis=label_group`：板块档成员是选股人群按板块分组，不是板块成分）；
  竞价节点档与题材龙头打标档随受保护文件批次（P5 前置）落地。
- 家数序列实现口径（P4 注记）：master 模式 `countSeries`/n1/n2 经统一行源取数，序列键=实体
  标准名（别名漂移不断列；实体改名才断列，实体改名属治理决策伴随别名迁移）；跨档按
  `sectorId` 取序列的档内重构随 P5 档重建执行。`/sector-nodes` 的 `series` 行不输出板块
  名字段（折叠为 nodeDist/wzsBoards，wzsBoards 已走同一归一表），故 series 无需单独挂
  sectorId。

### 10.4 读数语义统一表（单一实现，全链共用）

记号：`M(S,d)` = 实体 S 在 d 日快照的成员；`Sealed(d)` = 当日封板集合（韭研名单 × THS 触板二分，沿用现行
`sealed_and_info`，来源不变）；`Touched(d)` = 当日触板未封集合；`AuctionUp(d)` = 当日 9:25 竞价涨停集合；
`Pool10(d)` = d 及之前最近 10 个池可得日。板块日 T 的全部读数用同一份 `M(S,T)`（§3.3）。

**成员宇宙（§10.9-①，已裁决）**：读数的成员 = `M(S,T)` 全成员；一只股票属于多个实体时在各实体各计一次，粗桶计数
含其子实体成员。单值 `board` 字段（个股的「所属板块」）= 主归属（§3.7），只用于展示与筛选，不用于计数。

| 读数 | 统一定义 | 现行口径（切换前） | 消费链 |
|---|---|---|---|
| 今封家数 count | `\|M(S,T) ∩ Sealed(T)\|` | 打标分组成员 ∩ 封板 | 收盘节点档、题材龙头链、复盘 |
| 昨封家数 n1、前日 n2 | `\|M(S,T) ∩ Sealed(T-1)\|`、`\|M(S,T) ∩ Sealed(T-2)\|` | 收盘链打标口径（改名计 0）；竞价链取 T-1 档（改名不可考） | 收盘节点档、竞价节点档 |
| 竞价涨停家数 n0a | `\|M(S,T) ∩ AuctionUp(T)\|` | `board_index` 一股一板成员 | 竞价节点档 |
| 炸板家数 zhabanN / prevZhabanN | `\|M(S,T) ∩ Touched(T)\|`、`\|M(S,T) ∩ Touched(T-1)\|` | 打标分组内触板未封 | 收盘节点档、题材龙头链 |
| 晋级数 promN / promGe2 | `M(S,T) ∩ Sealed(T-1) ∩ Sealed(T)` 的家数 / 其中真连板 ≥2 的家数；昨日不在韭研名单池的数量只作披露 | 昨日池首板块归属，池外晋级按今日池合并 | 收盘节点档 |
| 竞价晋级 promA / 首板 firstA | `\|M(S,T) ∩ Sealed(T-1) ∩ AuctionUp(T)\|`、`\|M(S,T) ∩ AuctionUp(T) − Sealed(T-1)\|` | 昨日封板池按 `board_index` 归属 | 竞价节点档 |
| 梯型 ladderShape、龙一 | `M(S,T) ∩ Sealed(T)` 按连板高度分布；龙一在该集合内按现行择序选取 | 打标分组内排序 | 收盘节点档、题材龙头链 |
| 家数序列 countSeries | 节点档按 `sectorId` 取近 21 个交易日的 count，缺档留缺口不插值 | 按分组名逐日精确匹配，改名断列 | 收盘节点档（分位锚） |
| 活跃成员聚合 aggN10 | 成员 = `M(S,T) ∩ ⋃ Sealed(d)`（d ∈ Pool10(T)）；读数 = T 日横截面涨幅均值 / 红盘率 / 成交额 / 量比 | 近 10 日打标分组成员并集 | 收盘节点档（资金先手分支原料） |
| 全成分聚合 aggStatic | 成员 = `M(S,T)`；读数同上 | `static_members` 映射并集 | 收盘节点档 |
| 盘中红盘 / 量能（sector-pulse） | 成员同 aggN10；读数 = 当日盘中帧 | 昨日封窗 N10 成员并集 | 连板行情页 |
| 跟风数 followN、板块宽度 | 同板块池 = 龙头主归属实体的 `M(S,T)`；跟风 = 池内竞价涨幅不低于龙头一半的只数（阈值不变）；多归属实体的跟风分列披露 | `membership_boards` 四源并集，一股多板重复计入 | 竞价龙头打标链 |
| 个股板块（多归属）boards | `profile(code, T)`：包含该股的全部实体标准名，主归属在首位 | board + 名称桥 + 近 60 日分组 + 当日分组并集 | 试盘读口、竞价打标链 |
| 当日打标分组 labelGroups | 当日打标分组名解析后的标准名列表（未解析保留原名） | 原名，`VOTE_EXCLUDE` 过滤 | 试盘读口、打标链 |
| 事件桶判定 | 实体 `type ∈ {event, style}`（`event_bucket_names`） | 5 套词表并存 | 全链 |
| 板块领涨 / 龙一台账 / 梯队表 | 在 `M(S,T) ∩ Sealed(T)` 上按现行规则排序 | 打标分组内排序 | 涨停复盘、relay、市场周期 |
| 行集（哪些板块出行） | 收盘节点链：今 / 昨 / 前三日打标分组名解析出的实体 ∪ 未解析原名（标 unresolved）；竞价节点链：T-1 节点档实体 ∪ 当日试盘行展示归属（boardDisplay 单值：韭研分组名＞链顶实体，缺席回落主归属；多归属不派生行，成员仍在宇宙内按实体分板计数，rowsetSources 结构化披露） | 分组名原值 | 收盘 / 竞价节点档 |

不在成员切换面（只归一名字，读数定义不变）：两套打标档的板块档成员是**选股人群**按板块分组，不是板块成分；
KPL 题材体系内的热度 / 轮动 / 主材读数只有一套名字；语料匹配链（名字 → 产业树催化正文 / KPL 新闻事件）。

落位：统一读数的纯函数放 `backend/analysis/hotlist/sector_readings.py`（输入 = 成员集与行情集合，零 I/O）；取成员
一律经 `resolver.members_of` / `profile` / `primary_index` / `event_bucket_names`。链内不得再自建成员推导。
设置项 `SECTOR_MASTER_MODE=legacy|master`（默认 `legacy`）控制整条读数层；回退 = 改环境变量 + 重启。

### 10.5 API 读数归口

所有板块名字段输出标准名，来源原值只进 `rawName` / `rawBoard` 类字段。六路名字同轴由构造保证：全部出自同一解析器。

| API | 板块字段 | 归口 |
|---|---|---|
| `/jiuyan-action` | `fields[].name`、`count`、`stocks` | `name` = 标准名（`rawName` 留痕）；新增 `sectorId`、`isEventBucket`；`count` / `stocks` 仍是打标分组的原值（打标事实，不作板块读数展示） |
| `/sector-nodes` | `rows[].board`、`count`、`prevCount`、`promN`、`aggN10`、`aggStatic`、`aggExtraRows`、`series` | 全部按 §10.4；`series` 行一并归一；新增 `sectorId` |
| `/sector-pulse`、`/watchlist` | `board` 及读数 | 按 §10.4 盘中行；`board` = 标准名 |
| `/auction-trial` | `rows[].board` / `boardBridge` / `boardHist` / `labelGroups`、`rootMeta`、`boardDisplay` | `board` = 主归属、`boardBridge` = 其余实体、`boardHist` = 空、`labelGroups` = 归一名；`boardDisplay` = 展示归属单源（韭研打标分组名优先，无分组时取所属实体中快照成员数最多者即链顶，不要求粗桶；事件/风格桶不参与，均无 = None）；新增 `boardsAll[]`；`rootMeta.aliasMap` 在前端停止查表后移除，`eventBuckets` 保留 |
| `/auction-sector-nodes` | `rows[].board`、`n1`、`n0a`、`promA`、`firstA`、`cont` | 按 §10.4；新增 `sectorId` |
| `/auction-leaders`、`/theme-leaders` | `leaders[].board`、`boardSource`、`boardMapping` | `board` = 标准名，新增 `sectorId`；板籍来源与 `boardMapping` 保留作线索披露；人群成员不变 |
| `/limitup-labels`、`/rise-review`、`/dieban-review` | `stocks[].board` / `boardName` / `boards` / `boardDragons` | `board` = 主归属标准名，主归属缺席（归属全为题材概念型，产业树择序不覆盖）时回落链顶实体（`sector_master_top` 留痕）；`boards` = 多归属；`boardName \|\| board` 双源兜底退役 |
| `/relay-index`、`/theme-cycle`、`/market-cycle` | 板块梯队、接力链、锚 | 板块 = 主归属实体；接力链按 `sectorId` 关联 |
| `boardMeta`（试盘）、`jiuyanBoard` meta（复盘） | meta | 形状不变：`nodes` = 快照实体数，`reason` = 不可考原因 |
| `/sector-name-check` + 连板页「板块对比」页签 | 旧匹配引擎的诊断读口 | **退役**（P6）：由评审表与 `qa` 取代，钉旧配对结论的测试一并退役 |
| `/api/concepts/map`、`/api/themes/*` | KPL 题材镜像读口 | 保留直读（来源展示，非板块读数），不归口 |

### 10.6 前端按需调用

| 页面 | 现状（客户端二次推导） | 整改 |
|---|---|---|
| 竞价试盘页 `kpl-trial.js` | `atCanonical` 查 `aliasMap`；`atIsEventBucket` 过滤事件桶；`atBoardModel` 用 board ∪ boardBridge ∪ boardHist 拼成员 | 消费 `/jiuyan-action` 的标准名与 `isEventBucket`、试盘行的 `boardsAll[]`；master 下左列表每股一行一板块（展示名 = `boardDisplay`：韭研分组名 > 链顶实体），多归属不再展开成行；筛选下拉/检索与展示归属同口径（实体全集 334 名下拉 16 页不可用，2026-12-21 用户裁决收口；韭研分组名全保留，链顶实体兑底组 cnt≥5 才进下拉，被滤股仍在「全部」与左列表可见），`boardsAll[]` 只供悬停披露实体多归属；三段客户端逻辑删除 |
| 连板行情页 `lianban.js` | `lbNormName` / `lbNameKeys` 自造模糊匹配查「今封」；五处按名字等值跨 API 关联 | 左表家数与「今封」改读 `/sector-nodes` 行（按 `sectorId`），打标分组名单作明细；关联键换成 `sectorId`；模糊匹配删除并加防回潮守卫 |
| 题材龙头页 `leaders-tl.js` | `PSEUDO_BOARDS` 硬编码事件桶 | 消费 `relayStructure.sectors[].isEventBucket`（字段优先）；本地词表仅作字段缺席回落（legacy 读路不产出该字段），随下一版未消费字段裁剪退役 |
| 涨停 / 上涨 / 下跌复盘 `reviews.js` | `boardName \|\| board` 双源兜底 | 只读归一后的 `board` |
| 全部页面 | 六路名字精确等值关联 | 改按 `sectorId` 关联；页面静态守卫：源码不得出现集合名与归一函数 |

- 读口保持按页面的薄投影，不引入通用 `fields` 参数；只增字段不改名不删字段，页面切换完成后的下一版再裁剪未消费
  字段（`rootMeta.mappedNodes` / `collection`、`priceFetchedAtMs`、`priceSource`、`quoteSupplementError`、`queue_stale`，
  裁剪前逐一复核）。
- 展示文案同步（红线 5）：「未分板块」「板块库未收录」「已映射 X/Y 板块」等六处提示改为「主数据未解析」语义。

### 10.7 单元测试钉死「非必要不增加数据集」

1. **全库集合允许清单**：`backend/data/collections.py` 登记代码中出现的全部集合名并标注类别（板块镜像 / 板块派生 /
   待删对照 / 其他）。扫描测试对 `backend/**/*.py` 做语法树级检查：凡以字面量下标或 `get_collection` 访问的集合名
   必须在清单内，新增集合必须先改清单——清单差异就是「必要性」的评审点。板块镜像集合另限定可访问文件
   （采集写方 + `sector_master/sources.py`）。
2. **主数据链访问面**：假库记录被访问的集合键，断言构建 / 解析 / 导入只触达允许清单内的集合。
3. **读口形状契约**：六路读口的板块字段键集与类型各冻结一份期望；六路名字同轴测试（同一假名字宇宙下六路输出的
   标准名集合逐字一致）。
4. **读数定义**：§10.4 每行至少一条「输入成员与行情集合 → 期望读数」与一条「原料缺失 → 期望不可考（不伪 0）」；
   同一夹具在 legacy 与 master 两条路径各跑一遍，差异即影子对比的测试化版本。
5. **退役守卫**：P6 之后，退役清单里的集合、常量、模块被 import 即失败；待删集合与库中集合名的交集为空。
6. **页面守卫**：relay / kpl 页面源码不得出现集合名、归一函数名与清单外的 `/api/hotlist-jev/*` 路径。

### 10.8 合并与删除（P6 清源）

前置门：三张表的人工行（203 条）、别名种子（46 条）、停用词（5 套）、父子边（18 对）在主数据 100% 复现（并入
校验查询逐条比对）；全链已在 master 模式稳定运行满观察期。

| 步骤 | 对象 | 动作 |
|---|---|---|
| 1 归档 | 三张对照表、`theme_dict_governance` | `mongoexport` 到 `data/backups/sector_master/retired-<日期>/` |
| 2 停写停读 | 调度里的桥重建步（`industry_alias --rebuild`、`--rebuild-root`）与对应 CLI 子命令 | 从调度与 CLI 移除 |
| 3 删代码 | `operations/sector_industry_map.py`、`services/theme/industry_alias.py` 映射段、`services/jev/jiuyan_industry_root.py` 对照层、`jiuyan_board` 桥内部、`dict_governance.py` 种子、`operations/sector_name_check.py` 与其路由、`hotlist_jev_routes._root_alias` | 删除（调用点已全部改读主数据）；`sector_master/sources.py` 的粗桶名体系改读快照 `primary` 值域 |
| 4 删集合 | `sector_industry_mapping`、`theme_industry_mapping`、`jiuyan_industry_root_mapping`、`theme_dict_governance` | 逐个显式 drop，不批量 |
| 5 删测试 | 钉住旧引擎的测试：`test_jiuyan_industry_root.py` 种子断言、`test_sector_industry_map.py`、`test_sector_name_check.py`、`test_active_theme.py` 治理段 | 随实现删除，对应能力由 §10.7 的测试接替 |

collector（:8001）的治理注入（`theme_dict_governance` → mainTheme 家族扩展）改从主数据实体 `parents` 取，排在最后
一批，需要你重启 :8001。涉及受保护文件（`operations/schedule.py`、`operations/theme_leader_label.py`、
`snapshot_collector/scheduler.py`）的步骤，排在主会话收尾、你提交之后执行。

### 10.9 裁决点（2026-12-19 已裁决：全部按「建议」列执行）

| # | 问题 | 建议（已采纳） | 不采纳时的后果 |
|---|---|---|---|
| ① | 计数类读数的成员宇宙 | 全成员：一股属多个实体时各计一次，粗桶含子实体（§10.4） | 若按主归属单值计数：主归属是粗桶级名字，产业子实体（如「存储芯片」）的成员全部计入其粗桶，子实体读数恒为 0，需另立「产业实体级主归属」规则 |
| ② | 收盘节点链成员切换 | count / n1 / promN / countSeries / aggN10 全部按主数据成员计算；行集仍由打标分组名选定 | 若保留打标分组成员：n1 与 n0a 的错配以新形态保留，本次整改的核心目标落空 |
| ③ | 运行时模糊兜底 | `_bridge_lookup` 的 `suggest_for` 实时建议与 multi-union 多命中一并退役，未解析名进提案 | 保留则与 §6「不做运行时模糊兜底」冲突，模糊命中无法审计 |
| ④ | 事件桶 | 5 套停用词并成 event / style 实体，`NOT_A_THEME` 纳入 | 题材龙头链的行政桶门与主数据词表继续两套 |
| ⑤ | `/sector-name-check` 与「板块对比」页签 | 退役，由评审表与 `qa` 取代 | 旧匹配引擎与主数据别名两套真相并存 |
| ⑥ | KPL 题材分析链（热度 / 轮动 / 主材 / `/api/concepts/map`） | 不在切换面；只把分析层的本地归一（7 处）换成唯一实现，逐名比对零差异后才切 | 整条 RankTrend / 周期链进入切换面，范围与风险数倍增加 |

## 11. 影子对比与证据重算（只读）

- `shadow --date D`：对试盘池、龙头档、收盘节点档逐码/逐板块比较 legacy 与 master 的归属与成员数，按标准名
  等价计一致率；对照结果落 `data/backups/sector_master/`（对照数据不进业务库）。
- 差值列按可计算范围落地：
  - shadow（逐码归属面）：legacy 未归属→master 已归属行数（模糊兜底退役后的修复数）与反向行数
    （`diffSummary`）、同分支子板单列（subBoard 不计分歧）、板块名成员规模差（行级 nDiff 与
    scaleDiffRows 计数）；六路名字同轴核对无同行原料（影子取数面仅试盘池/收盘节点档/竞价龙头档
    三路），报告中显式记不可考，切换后由读口同轴测试接替。
  - reevidence（逐板块读数面）：n0a「一股一板 vs 全成员」（竞价链 memberN/n0a 变）、n1「打标口径 vs
    主数据口径」（封板链 prevCount 变）、count 成员差（封板链 count 变）、跟风池变化（跟风轴
    0↔≥1 翻转）；aggN10 成员差未产出（收盘链 aggN10 聚合不在重算原料面），随消费链切换统一读数层
    后由同轴测试覆盖。
- `sector_master_reevidence.py`：在主数据快照上重算证据并与 legacy 对照，出报告文档。落地状态：
  ①现行跟风轴（0 只 vs ≥1 只）✓；②零承接 / 龙一续板两读数（龙头档封板率与炸板率：已结算档 ×
  vA11 高位区 L4+L5，master 与 legacy 双口径分桶并列，桶名对齐附录 C 基线表）✓；③竞价节点判据表
  （板块日收盘节点组，classify_auction_board_day 逐字重判）✓；④冲突板块的各候选成员口径（粗桶 /
  映射并集 / KPL 同名题材）各算一遍 n1/n0a/承接分类作诊断，**不用于挑选主源** ✓；⑤收盘链封板
  家数对照因 legacy 池语义重建受限，仅供参考，生产链同源重算随消费链切换另行出具。
- G3 判据沿用既有证据门的形式（方向成立 + 组间差 ≥15pp + 逐日同向 ≥2/3），具体阈值在重算报告出具时
  由用户确认，不事后调阈；过门才进「双轴进锚档」与 a2 的刻度重估，不过门则两条轴与 a2 不上线。

## 12. 阶段与门

| 阶段 | 交付 | 门 |
|---|---|---|
| P0 | 归档 + 基线 + 本文 | 已完成 |
| P1 | `sector_master_rules.py`、`services/theme/sector_master/*`、CLI、全 fake 测试；集合允许清单与扫描测试（先钉现状）；读数统一纯函数与测试 | 解析结果可复现；扫描测试对现状全绿 |
| P2 | 四张评审表 → 用户裁决 → 导入（含三张表人工行与全部种子词表并入）→ publish v1 | G1：§9 全过；并入校验：已确认项在主数据 100% 复现 |
| P3 | 回填快照、影子对比、证据重算报告 | G2：主归属名一致率 ≥95% 且差异逐条可解释；G3：§11 |
| P4 | 统一读数层接入各链（开关后）；API 归口；前端二次推导后移；写入口四元组；dry-run 回放 12-17/12-18 | 叙事 diff 逐条可解释；同轴测试与读口形状契约测试绿；legacy 下既有测试原样全绿 |
| P5 | 同轴切换：六路读口与各链同一批次开启 master（需 G3）→ 观察 5 个交易日做回退决策 | 无回退；切换后 21 个交易日内家数序列跨两种成员基准，档级披露 |
| P6 | 清源（§10.8）：并入校验 → 归档 → 删代码 → 逐个 drop | 全量 pytest 对基线零新增失败；待删集合不在库中 |
| P7 | 常态治理：每日增量提案、允许清单与退役守卫常态生效 | — |

代码落位：纯函数（归一化、提案打分、主归属、质检）放 `backend/analysis/theme/sector_master_rules.py`；
存储、来源适配、解析器、构建、评审放 `backend/services/theme/sector_master/`；CLI 放
`backend/operations/sector_master.py`；证据重算放 `backend/operations/sector_master_reevidence.py`；统一读数
纯函数放 `backend/analysis/hotlist/sector_readings.py`；集合允许清单放 `backend/data/collections.py`。
P1–P3 期间任何业务链不得 import 这些模块。

## 13. 对进行中工作的影响

- **T2b（a2 升代）暂停**：成品归档为暂停补丁（仓库根 `tmp/a2_parked/`，v1 重算证据后处置）。其中
  `tmp/a2_parked/evidence/board_node_evidence_notes.md` 为 a2 证据调研归档：§4/§5 证据表为 legacy 粗桶口径
  基线（正式口径以 §11 受控对照为准，重算报告分桶沿用其 §5 桶名），§7 三级成员查找与 §8 裁决 1/2/4 由
  本合同 §0/§3 取代，§1/§2/§3/§6 仍有效。装配拆层 + 撮合后行情源已入库
  （`leader_board_readings` 未接入打标链），生产零行为变化。
- **周一 12-21**：按已提交 vA11（`e14edc7f`）+ a1 竞价节点跑；不带板块节点双轴、不上 a2 标签。
- **暂缓**：双轴进锚档、刻度重估、节点轴标与筛选、旧档跟风读口现算、配套文档与校准。
- **跟风筛选「无数据」**：不在错配口径上补算显示，随消费链切换一并解决。
- **上游缺口（发布 v1 前需处理，均为真实上游调用，用户已授权）**：
  1. 产业树 27 个节点批次落后、7 个一级节点无成分档——补拉 `jiuyan_theme_collect --stock-tree`（补拉中）。
     重名节点「存储芯片」不进评审，由 §3.2 择一规则落定：两节点同为当日批次时取成分多者；
  2. KPL 题材成分 12-17、12-18 未刷新——已手动刷新至 12-19；`ThemeMappingRefreshScheduler` 已加
     补跑（交易日 08:30 之后启动、含盘中，当日未完成即补），重启 :8000 后生效。
- **P5 续作（2026-12-19）**：接力链主装配/题材周期状态机/观察工具三块消费接线按 §1 P5 行清单完成
  （legacy 逐字不变，master 逻辑在 `master_mode()` 判定后）；竞价节点档装配层 master 分支与题材龙头
  打标档接线随受保护文件批次落地，`sector_master observe` 就绪，观察期自首个 master 收盘节点档起算、
  由该命令逐日披露。生产已切 master（2026-12-20 08:42 起生效）。**评审修复（2026-12-20）**：周期档
  同实体多来源名归并单步（节点冲突不可判、`sourceNames`/`sourceNodes` 披露）与事件证据键修复、
  接力链 top3Streak 回看窗补全、续跑退役实体按名重解析、周期档对账改实体键、接力链注册表读失败
  入 degraded，详见 §1 P5 行。

## 14. 硬约束

- 上游镜像集合只读不改写；三张对照表、治理文档与代码内种子并入主数据后删除（§10.8），删除前先归档、
  逐个集合显式 drop。不改任何判据、阈值、刻度；封板集合与竞价涨停判定的来源不变。
- 历史档不改写；下游派生档新写入按 §10.3 存标准名与实体 ID。
- 机密不入库；pytest 只入 `dragon_board_test`；测试禁真实 jev 与真实外呼。
- 评审表等临时产物只进仓库根 `tmp/`，导入生效后逐个删；对照数据只落 `data/backups/`。
- 归档只用 `mongodump/mongoexport`。本计划的归档：`data/backups/sector_master/pre-master-20261219/`
  （5 个集合：87 / 315 / 135 / 165 / 1119 文档；`jiuyan_root_alias` 集合不存在，无档可导）。

## 15. 风险与披露

- 回填日的产业成员是「最新态静态基准」，历史证据重算精度受限；真实按日口径从 v1 发布次日起累积，靠前向验证兜底。
- 题材概念型的弱成员（标签共现）置信低，证据重算时单列，不与产业型混算。
- 上游刷新不完整会直接反映为主数据的成员陈旧（§9 来源时效门）。
- 同名节点只取一个：落选节点若在上游持续维护而选中节点停更，成员面会偏窄；由来源时效门与重名提案暴露，
  不自动切换。上游镜像与 AI 树里两个节点照旧保留（只读来源不改写），主数据只引用被选的一个。
- KPL 板块成分（2501）只在内存、不落库，本计划不建 plate 级归档。
- 旧路径退役前存在 legacy/master 双态，属临时迁移态，有开关与明确退役步骤。
- 成员宇宙改为全成员后，粗桶级读数会大于现行打标分组口径（分组是编辑挑选的子集），G3 检验判据在新口径上
  是否仍成立。
- 前端不再是零改动：四处客户端板块逻辑后移、跨 API 关联键换成实体 ID，与后端同批发布。

## 16. 不在本次范围

- a2 判据与龙头锚轴的上线、刻度与校准（待 G3 后另立计划）。
- 工作台「板块主数据」页面。
- 主归属按关联强度择优。
- 主归属按关联强度择优；封板集合来源（韭研名单 × THS 二分）与竞价涨停判定的更换。
- KPL plate_id 体系（打板页、`kpl_page`、`/sector-ranking` 等读口）；根项目的东财概念异动链与 THS 题材热度链。
- KPL 题材分析链的热度 / 轮动 / 主材读数（§10.9-⑥）；语料匹配桥（名字 → 催化正文 / 新闻事件的关键词匹配）；
  分析层内部的题材名模糊匹配。

## 附录 A　基线口径与名字体系

名字集合窗口统一为 2026-12-01 起至最新交易日（当前 2026-12-18）：

| 体系 | 承载集合 / 字段 | 取数 |
|---|---|---|
| 收盘节点档 | `hotlist_jev_sector_nodes` | `rows[].board` ∪ `aggExtraRows[].board` |
| 竞价龙头打标档 | `hotlist_jev_auction_leader_labels` | `docKind=sector` 的 `board` |
| 韭研产业树 | `jiuyan_industry_stocks` | 有成分的节点 `name` |
| KPL 题材 | `themes` | `name` |
| 打标链题材档 | `hotlist_jev_theme_leader_labels` | `docKind=sector` 的 `board` |
| 粗桶主名 | `jiuyan_board.board_index` | 值域 |
| 涨停打标分组 | `jiuyan_action` | 最近 60 档 `fields[].name`，去 `VOTE_EXCLUDE` |
| KPL 板块标签（仅名字） | `kpl_morning_bidding_raw`、试盘行 `bk_name` | `rows.*.plate` 顿号拆分 |

冲突板块的三个成员口径：A = 粗桶（`board_index` 中归属该名的个股）；B = `sector_industry_map.static_members`
（映射表指向的产业节点并集）；C = KPL 同名题材成分（`theme_stock_mappings`）。

消费点明细见附录 D。

## 附录 B　收盘档板块名成员口径（2026-12-19）

| 板块名 | A 粗桶 | B 映射并集 | C KPL 同名 | 非空定义数 | 最大 Jaccard |
|---|---|---|---|---|---|
| 大消费 | 308 | 14 | 0 | 2 | 0.04 |
| 量子科技 | 46 | 0 | 82 | 2 | 0.19 |
| 半导体 | 223 | 58 | 0 | 2 | 0.22 |
| 端侧AI | 5 | 21 | 0 | 2 | 0.24 |
| 工业母机 | 0 | 18 | 36 | 2 | 0.32 |
| 合成生物 | 21 | 0 | 48 | 2 | 0.33 |
| AI应用 | 12 | 39 | 0 | 2 | 0.00 |
| AI硬件 | 372 | 395 | 378 | 3 | 0.37 |
| 电力 | 100 | 64 | 221 | 3 | 0.37 |
| 化工 | 51 | 53 | 0 | 2 | 0.44 |
| 脑机接口 | 0 | 64 | 57 | 2 | 0.46 |
| 商业航天 | 113 | 79 | 353 | 3 | 0.47 |
| 机器人 | 318 | 374 | 0 | 2 | 0.51 |
| 军工 | 16 | 16 | 177 | 3 | 0.60 |
| 医疗医药 | 273 | 194 | 0 | 2 | 0.63 |
| 电池产业链 | 147 | 229 | 0 | 2 | 0.64 |
| 算力 | 123 | 101 | 0 | 2 | 0.65 |
| 物理AI | 31 | 30 | 0 | 2 | 0.69 |
| 可控核聚变 | 30 | 43 | 78 | 3 | 0.70 |
| 地产 | 92 | 105 | 0 | 2 | 0.88 |
| 大农业 | 71 | 71 | 0 | 2 | 1.00 |

只有一种成员来源的：AI散热（B 113）、PCB（B 106）、光通信（B 32）、固态电池（B 120）、新型烟草（B 45）、
烟草（B 45）、核聚变（B 43）、网络安全（A 25）、旅游（C 43）、电子烟（C 27）、稀土永磁（C 59）。

无任何成员来源的 19 个：AI影视/传媒、AI教育、DeepSeek、JEPA、MLCC、光刻机（胶）、华为、国产算力、海南、
热电、燃气、电网设备、自动驾驶、虚拟数字人、黄金，以及事件桶 公告、其他、新股。其中 家电→大消费、
核聚变→可控核聚变、自动驾驶→无人驾驶、国产算力→算力 已由 `ROOT_ALIAS_SEED` 归并（归并后名字本身不再有成员），
其余为三张表停更或从未收录的名字。

## 附录 C　错配口径对照基线（作废，仅供 v1 重算对照）

口径缺陷：成员 = 韭研产业树一级粗桶（`jiuyan_board.board_index`），昨日封板与今日竞价涨停的成员来源不一致；
行情 = 池内撮合行优先、全市场快照回落，14 个交易日仅 4 日为撮合后口径，其余为 9:20~9:24 虚拟匹配价。

板块日（有 T-1 档且昨日封板 ≥1 的 151 个板块日，结局 = 当日收盘节点组；基准落弱势 74.8%、落强势 19.9%）：

| 竞价态 | n | 落弱势 | 落强势 |
|---|---|---|---|
| 零承接 | 55 | 83.6% | 12.7% |
| 有承接·晋级 ≥1 或龙一续板 | 30 | 60.0% | 36.7% |
| 有涨停但无晋级 | 13 | 61.5% | 23.1% |
| 强承接 | 2 | 50.0% | 0% |
| 不可考 | 51 | 78.4% | 17.6% |

龙头档（已结算 vA10 档，vA11 高位区 L4 + L5）：

| 板块节点读数 | n | 封板率 | 炸板率 | 逐日同向 |
|---|---|---|---|---|
| 昨日有封板·今日板块竞价 0 涨停 | 26 | 46.2% | 50.0% | 6/7 |
| 部分承接 | 29 | 69.0% | 20.7% | 同向 |
| 昨日板块龙一今日竞价涨停 | 22 | 81.8% | 22.7% | 6/7 |
| 龙一未涨停 | 56 | 53.6% | 39.3% | 同向 |

锚轴模拟（留一日 Brier）：现行 vA11 0.1057（L5 84.2% / L4 48.2% / 低 7.5%）；零承接 L5 → L4 0.1047；
零承接封顶 + 龙一续板上调 0.1016（L5 85.7% n28 / L4 43.2% n74）。

## 附录 D　消费点清单（2026-12-19 只读侦察，工作区现状）

行号为侦察当日工作区，实现以代码为准；本清单用于核对整改覆盖面。路径省略 `backend/` 前缀。

### D.1 原语调用点（生产代码）

| 原语 | 调用点 |
|---|---|
| `board_index` | `services/jev/jev_rise_review.py:275`、`services/jev/jev_dieban_review.py:506`、`services/jev/jiuyan_board.py:265`（board_attribution 内）、`operations/auction_sector_nodes.py:136`、`api/hotlist_jev_auction_routes.py:841` |
| `board_attribution` | `operations/auction_leader_label.py:207`、`operations/auction_sector_nodes.py:159`、`operations/diagnose_auction_anchor_reestimate.py:737`、`api/hotlist_jev_auction_routes.py:844` |
| `apply_boards` | `services/jev/jev_rise_review.py:276`、`services/jev/jev_dieban_review.py:507` |
| `membership_boards` | `operations/auction_leader_label.py:222,239`、`operations/diagnose_auction_anchor_reestimate.py:152`；下游 `analysis/hotlist/auction_leader_ammo.py:944,990` |
| `root_alias_map` | `services/jev/jiuyan_board.py:85,261`、`operations/auction_sector_nodes.py:144-150`、`api/hotlist_jev_auction_routes.py:836`、`api/hotlist_jev_routes.py:370`（`_root_alias` → `:403` `/sector-nodes`、`:558` `/sector-pulse`、`:872` `/jiuyan-action`） |
| `root_index` / `root_index_meta` | `services/jev/jiuyan_board.py:84,260`、`api/hotlist_jev_auction_routes.py:835` |
| `static_members` | `operations/sector_nodes.py:257,263`（aggStatic） |
| `suggest_for`（industry_alias） | `services/jev/jiuyan_board.py:211`（名称桥的实时建议） |
| `VOTE_EXCLUDE` | `services/jev/jiuyan_board.py:223,293`、`api/hotlist_jev_auction_routes.py:765,875` |
| `load_governance` | `services/theme/industry_alias.py:141,155,176`、`snapshot_collector/service.py:359-366,492` → `snapshot_derivation/projection.py:591`、`snapshot_derivation/active_theme.py:65` |
| `jiuyan_action` 直读（打标分组读数链） | `operations/jev_label_jiuyan.py:471-543`（`jiuyan_board_info`）、`operations/jev_relay_index.py:78,262,627`、`operations/theme_leader_baseline.py:105,116,363`（`day_leader_rows`、`board_count_history`）、`analysis/hotlist/rewrap_pool.py:41-134`、`analysis/hotlist/leader_wzs.py:116-204`、`analysis/hotlist/auction_board_map.py:38`、`services/jev/jiuyan_board.py:182,294`、`analysis/hotlist/theme_event_digest.py:604` |
| `jiuyan_industry_stocks` 直读 | `services/jev/jiuyan_board.py:55,177`、`operations/sector_industry_map.py:54,151`、`services/theme/industry_alias.py:64`、`services/jev/jiuyan_industry_root.py:152`、`analysis/hotlist/theme_event_digest.py:285-291` |
| KPL 题材成分读口 | `services/kpl_daban_archiver.py:803`（`load_theme_library` → `operations/auction_leader_label.py:1444`、`analysis/hotlist/auction_board_map.py:88-119`）、`data/repositories/mongo_theme_repository.py:57,91,138`（→ `snapshot_collector/providers.py:1673`、`services/theme/heat_service.py:86,448`）、`market_proxy/concepts.py:85`、`operations/auction_selection_sources.py:553-583` |
| 本地归一实现（11 处） | `analysis/theme/sector_master_rules.normalize_name`（唯一实现）、`services/theme/dict_governance.normalize_name`、`services/theme/industry_alias._normalize`、`services/jev/jiuyan_board._norm_bk`、`analysis/hotlist/theme_event_digest.normalize_name`、`analysis/theme/momentum._normalize_theme_name`、`analysis/theme/support_index._normalize_theme_name`、`analysis/theme/rotation/engine._normalize_theme_label`、`analysis/theme/mainline_assignment._normalize_theme_label`、`snapshot_derivation/projection._normalize_theme_label`、`snapshot_derivation/active_theme._norm` |

### D.2 归档写入口与名字段现状

| 归档 | 写入点 | 名字来源 | 是否存标准名 / 实体 ID |
|---|---|---|---|
| 收盘节点档 `hotlist_jev_sector_nodes` | `operations/sector_nodes.py:401-519`（16:20 盘后链，无补跑） | 打标分组名原值 | 否 |
| 竞价节点档 `hotlist_jev_auction_sector_nodes` | `operations/auction_sector_nodes.py:344`（读口触发懒结算，无调度、无补跑） | T-1 节点档原值 ∪ 试盘归属名（写前经别名归一，原词不留痕） | 否；同档两套名并存 |
| 竞价龙头打标档 `hotlist_jev_auction_leader_labels` | `operations/auction_leader_label.py:975`（09:26 槽） | 板籍四级序：T-1 打标分组 → 推送概念 → KPL 题材 → 试盘桥 | 否（有 `boardSources`） |
| 题材龙头打标档 `hotlist_jev_theme_leader_labels` | `operations/theme_leader_label.py:1510`（17:30 槽） | 节点档 rows.board 原值 | 否 |
| 选股人群冻结档 `hotlist_jev_auction_leader_selections` | `operations/auction_leader_label.py:1482-1529` | 板籍原值 | 否 |
| 其他派生档 | `operations/theme_cycle.py`、`operations/leader_wzs.py`、`operations/market_cycle.py`、`operations/jev_relay_index.py`（盘后链） | 打标分组名原值 | 否 |

### D.3 API 读口与叙事构建器

API 读口 18 条，板块字段与归口见 §10.5：`/auction-trial`、`/jiuyan-action`、`/sector-nodes`、`/auction-sector-nodes`、
`/sector-pulse`、`/watchlist`、`/sector-name-check`、`/auction-leaders`、`/theme-leaders`、`/theme-cycle`、
`/relay-index`、`/limitup-labels`、`/rise-review`、`/dieban-review`、`/market-cycle`、`/api/concepts/map`、
`/api/themes/*`、`/api/theme-*`。

| 构建器 | 位置 | 用到的板块字段 / 读数 |
|---|---|---|
| `build_sector_narrative`（题材链板块档） | `operations/theme_leader_label.py:1384-1457` | 结构行（家数、龙一、梯型、炸板面）、强度行、序列行、播报行、涨停原因行、龙虎榜行、证据块 |
| `build_leader_narrative`（题材链个股档） | `operations/theme_leader_label.py:1273-1381` | 同上 + 板块判定行、竞价行、基因 / 热度 / 公告 / 人气行 |
| `build_auction_sector_narrative`（竞价链板块档） | `operations/auction_leader_label.py:871-947` | 板块结构行、竞价行、基础率锚行、推送行 |
| `build_auction_leader_narrative`（竞价链个股档） | `operations/auction_leader_label.py:625-869` | 板块归属行、试盘对比行（同板排位 / 跟风 / 宽度）、承接行、板块判定行 |
| `build_theme_evidence_block`（证据块） | `analysis/hotlist/theme_event_digest.py:929-1000` | 产业树节点正文、KPL 事件 / 新闻 / 日历（语料匹配桥，不在切换面） |
| relay 叙事 | `operations/jev_relay_index.py` | 题材梯队表、板块接力链、炸板面 |
| 周期 / 弱转强 / 题材周期 | `operations/market_cycle.py`、`operations/leader_wzs.py`、`operations/theme_cycle.py` | 板块龙一锚、事件池、状态机 |

### D.4 前端消费点

`backend/relay_page/static/js/` 下六个视图：`kpl-trial.js`（竞价试盘）、`lianban.js`（连板行情）、`cycle-nodes.js`
（板块节点）、`leaders-al.js`（竞价龙头）、`leaders-tl.js`（题材龙头）、`reviews.js`（涨停 / 上涨 / 下跌复盘）。
QuantBoard 前端只消费行数统计；根项目经 `/api/concepts/map` 与 `/api/themes/*` 两条独立链，不消费板块字段；
`kpl_page` 与打板页为 plate_id 体系；proxy-server 纯前缀转发。

### D.5 钉住现有板块行为的测试

直接钉住被切换函数或种子常量：`backend/services/__tests__/` 下 `test_jiuyan_industry_root.py`（直接断言
`ROOT_ALIAS_SEED`）、`test_jiuyan_board_index_alias.py`、`test_auction_sector_nodes.py`、`test_sector_nodes_auction.py`；
`tests/hotlist/` 下 `test_sector_industry_map.py`、`test_sector_name_check.py`（真实数据钉配对结论）、
`test_auction_board_map.py`、`test_leader_single_board_attribution.py`、`test_jev_rise_review.py`、
`test_jev_dieban_review.py`、`test_jev_board_info.py`、`test_jev_rewrap_pool.py`、`test_jev_sector_nodes_api.py`、
`test_sector_nodes.py`、`test_sector_nodes_ledger.py`、`test_sector_nodes_leader_state.py`、`test_sector_prom_outofpool.py`、
`test_sector_agg_attach.py`、`test_sector_pulse.py`、`test_sector_pulse_vol.py`、`test_sector_watchlist.py`、
`test_auction_absorb_metrics.py`；`tests/operations/` 下 `test_auction_board_node_loader.py`、
`test_auction_anchor_reestimate.py`、`test_auction_leader_label.py`；`tests/api/test_auction_leader_route.py`；
页面静态守卫 `tests/hotlist/test_relay_page_*.py`（约 10 个，经 `tests/hotlist/_relay_source.py` 聚合源文本断言）。
尚无直接测试、须先钉再切的读数：`board_attribution` 四级级联本体、`membership_boards` 顺序、n1 兜底链、
`_bridge_lookup` 三级桥序、`board_count_history` 精确同名语义。

### D.6 切换同轮须同步的文档

`docs/hotlist-jev/` 下：`auction-criteria-comparison-preregistration-20261121.md`、`auction-trial-source-survey-20261114.md`、
`theme-governance-p1p4-implementation-20261025.md`、`sector-nodes-v3-fullcomponent-preregistration.md`、
`sector-nodes-v4f-namecheck-display-preregistration.md`、`sector-nodes-auction-preregistration-20261126.md`、
`sector-nodes-v1-preregistration.md`、`auction-leader-vA8-kpl-theme-fallback-preregistration-20261202.md`、
`auction-leader-multi-source-selection-preregistration-20261130.md`、
`auction-leader-vA11-absorb-sector-reanchor-preregistration-20261218.md`、
`auction-leader-trial-strength-source-preregistration-20261115.md`、`jev-dieban-review-design.md`、
`jev-relay-sector-leader-preregistration.md`。其中与主数据口径直接冲突、须改写的四处：四级归属级联定义、
「节点 `_id` 升序首个收录」规则（即重名节点缺陷本身）、「板块名逐日精确匹配」纪律、「首个板块 = final 出现序」。
