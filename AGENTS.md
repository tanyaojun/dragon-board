# Dragon Board AI 协作指南

> 本文件是项目总规则，优先级最高。
> skills 使用指南见根目录 `SKILLS.md`，skill 正文见 `skills/<name>/SKILL.md`。

## 0. 开始任务前必做

1. 已读本文件与 `SKILLS.md`；读完前不回复、不动手。
2. 用 `rg` 定位文件、调用链和测试；先读代码与文档再下结论，不凭历史印象改业务逻辑。
3. QuantBoard 任务至少先看 `quant-board/docs/README.md` 与 `quant-board/docs/AI_COLLABORATION.md`、`quant-board/docs/kpl-socket/README.md`。
4. 判定本次改动归属：根前端 / proxy-server / python-bridge / TdxL2Helper / quant-board。
5. 判定是否触碰红线：RankTrend golden、快照默认值、回测口径、存储/同步/API 合同、L2 能力边界。
6. 选定最小验证命令（见 §4），先给出简短计划：问题、原因、改法、影响文件、验证方式。

## 1. 基本纪律

- 中文沟通，结论先行：问题、原因、改法、影响面。
- 每次改动小范围、可验证、可回退，不做无关重构。
- 未提交/未跟踪文件默认属于用户或协作者：不覆盖、不回滚、不格式化。
- 禁止 `git reset --hard`、`git checkout -- <path>` 等回滚命令（用户明确要求除外）。
- 禁止批量删除：不得使用 `del /s`、`rd /s`、`rmdir /s`、`Remove-Item -Recurse`、`rm -rf`；删除只能一次一个明确路径。
- 不自动执行 `git push`、建/合 PR、删分支、改远端，除非用户明确要求。
- 提交前 `git status --short` 与 `git diff` 必须人工读过，只 `git add <明确文件路径>`，不混入无关重构与本地产物。
- 不提交 `dist/ .tmp/ node_modules/ coverage/ playwright-report/ test-results/ *.tsbuildinfo *.exe` 及数据库/大体积产物。
- **临时产物硬规则**：AI 产生的临时文件/脚本/输出（验证脚本、调试快照、json/csv 中间产物、截图等）一律放仓库根 `tmp/`（gitignore，不进 git），**用完即删**；禁止散落在根目录、子仓库或任何源码目录旁。提交前 `git status --short` 若出现本轮产生的临时文件残留，属违规，必须当场删；确需保留的临时脚本应转正为正式测试/脚本或文档，不走 tmp。

## 1.1 工程硬红线

1. **单一事实源**：同一数据/判定/配置任意时刻只有一个权威来源（§3.3「存储单主链」的通则）。并行双轨/双表只能是临时迁移态，新源上线即删旧源（数据 drop + 代码删除，回退靠 git）；对照数据落 `data/backups/` 文件归档，不进业务库。
2. **git 是代码版本管理唯一工具**：历史与回退只靠 git；禁止版本化文件名（`*_v2.py`、`*_bak.*`、`*_old*` 等）、注释留档、文件副本。改录用 `git mv`，旧代随淘汰删除，不做库内备份集合、不建平行目录。
3. **机密/凭据永不入数据库**：静态凭据只进 `.env.local`/环境变量；动态短时令牌用 Redis 带 TTL 缓存 + 失效显式删除；集合内不得持久化 token/secret/cookie/password。
4. **MongoDB 备份/恢复只走 `D:\APP_SOFT\MongoDB\tools\bin mongodump/mongoexport`**（产物落 `data/backups/`，gitignore）：禁止在业务库建 backup/对照/试点残留集合；drop 前先导出归档，drop 用单集合显式操作。
5. **研究结论与前端展示同步**：研究文档（`docs/**`）结论变更、推翻或加注的同一轮内，必须同步更新消费该结论的前端展示、投影层与测试断言；「文档已改、展示仍旧」或「展示新写、文档未裁决」都算漂移违规。
6. **模型偏差先查原料与题目**：jev 等模型返回与预期偏差时，归因顺序固定：①原料/语料供给（锚点、证据弹药是否在窗、是否贫料环境）→ ②题目设计（判据是否引用叙事没有的证据、锚定法是否一致）→ ③协议与解析层（返回字段是否被解析丢弃、类型是否残缺）→ 最后才是方案重设计；禁止单凭结果直接调整方案。
7. **测试禁调 jev 真实模型**：pytest/vitest/playwright 等一切自动化测试禁止触发真实 jev 调用（`call_jev`/typesafe 渠道/消费 `JEV_CF_TOKEN`），测试数据一律 mock/fixture/归档回放（现状即全 monkeypatch，保持）；工具的参数验证与回归验证同样不得以真调用代替测试，真实调用只走预登记+预算确认的开火路径。
8. **jev 语料叙事纪律**：
   - **叙事只放数据事实，禁开发注释**：投喂 jev 的语料叙事行（`theme_leader_ammo`/`theme_event_digest` 等产出）禁止口径说明、校准声明（如「程序直读·供校准参考·不作判据」）、采集/统计窗口注（如「统计窗口上游未标注」「采集帧」「未落库」原因注）、判据指引（如「不代表无催化」「≠无上榜」「非方向信号」「不自算不反推」）——此类内容只进代码注释、结构化落库字段（`window_note`/`poolMissing`/`evidenceMissing` 等）与 docs；开发注释会随叙事重建反复堆积，浪费 token 且干扰判定。
   - **缺数据/无信息量整行不投喂**（对 §3.1 在叙事层的裁剪）：后端取不到数据、或行内容无判读信息量时，该行/该股段**整行缺席，不留一个字**（不出「不可考」占位、不出空头）；缺席状态只进结构化落库字段供审计与前端展示，fail-visible 纪律在落库载荷层仍然成立。
   - **例外（验证后的缺席是事实，保留一行）**：「当日全市场无上榜个股」「相关个股 0 只上榜」「今日未封板（无当日封单）」「当日无「X」相关播报」「题材语料未采集。」等。
   - **信息量门槛**：公告计数行仅在公告或研报 ≥1 时出行（全 0 或仅新闻计数不投喂）；题材热度行仅在存在题材条目时出行；基因行仅在六字段任一在场时出行；封板质量行仅在任一量价可读或当日未封板/曾炸板时出行；龙虎榜行在取数失败/榜单未生成时不出。
   - **推送型语料收到即落库（2026-11-10）**：2013 题材热度 / 2203 涨停原因推送解析成功后由 collector（:8002）在采集线程内**立即写 kpl_daban_pool 日档**。
9. **协议问题先读破译源码，禁止盲猜+探针循环**：遇到协议/链路异常（被杀连、字段错、推送异常），第一动作是读 `.tmp_review` 反编译源码找 App 原始用法（帧构造 pkg/ext/flags/req 体）；探针只用于验证源码假设，不用于盲搜根因。无源码依据禁止下「阈值/超预算」类结论，禁止用统计拟合代替机制解释。
10. **外部数据源频控红线（socket/HTTP）**：
    - **轮询型源（HTTP API/行情轮询）才有客户端频率限流**：接入前写预算（QPS 上限、日请求数上限）；禁止无指数退避的重试循环；禁止客户端高频轮询替代订阅/推送（3s 级轮询风暴已致东财封本机 IP，akshare 永久作废，无法恢复）。
    - **会话型源（socket/服务端推送）无客户端频率限流一说**（KPL socket 从未限流；既判杀连真凶=协议非法帧——3101 错通道/3001 重订阅跑步机致 ErrResp 1002/rst，归红线 9，非频率）。其约束=①协议正确（红线 9，帧形态须 App 源码依据）②订阅面预算（订什么/订多少，面帽）③重连退避上限（连续短命会话/失败升级退避，防重连螺旋）④fail-visible 观测（连接计数/退避秒数/时段门控/帧数）。App 自身零节流连发与 3s 定时重请求即服务端接受该节奏的源码证据，不得以「频率风控」猜测给推送/请求 lane 加默认 off 门控（§3.1：每加一道门控须 App 源码依据或用户裁决）。
    - **「开火/预登记+预算确认」仅针对 jev 真实模型调用（烧 token，红线 7）**；socket 订阅采集不烧 token，无开火一说。
    - **修 bug 不得只治症状**：「服务端频繁拒绝」先抓帧定位协议层根因（如 KPL daban 帧漏传 pkg=0x40 致 ErrResp 1002 杀连），禁止靠降频/重试掩盖非法请求（非法帧发一次就多一次拒收记录）。
11. **注释文本只描述业务语义**：代码注释（含 HTML/CSS 注释与用户可见文案）只写业务事实——数据合同、单位/刻度换算、字段/位映射、阈值语义、守卫条件等，且必须精简。禁止一切非业务语义进入注释：开发史（日期/版本号/任务号/修复记录）、过程元话语（用户裁决/评审/探针/根因叙事/fail-visible 等术语）、测试/审计/文档引用。此类内容只进 `docs/**` 或 git 历史；结论变更同轮删改旧注释，不堆积加注。

## 2. 项目结构

| 目录             | 职责                                                                                                                                                                          |
| ---------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `src/`           | 根 Vue3 + TS + Vite 龙头看板（dev :5173），业务集中在 `src/services/**`                                                                                                       |
| `skills/`        | 仅 AI 协作流程与 skill 文档，不放业务源码、运行配置、测试夹具、产物                                                                                                           |
| `proxy-server/`  | 本地 HTTP 代理（:3000）：前缀转发到 8000 + Windows 服务类路由（TDX/大单/语音/通知等）                                                                                         |
| `python-bridge/` | mootdx + WebSocket 行情桥（`ws://127.0.0.1:8765/ws/quotes`）                                                                                                                  |
| `tools/`         | Windows helper 集群：`DragonBoardLauncher`（服务启动管理器）、`TdxL2Helper`（x86 .NET 通达信 DLL / L2 探针）、`THSBigOrder`、`VoiceWorker`、`YiDongJingLing`（各带 `.Tests`） |
| `quant-board/`   | Python 量化主链：RankTrend golden、数据导入、回测、优化、报告 + KPL socket 采集与 hotlist-jev 研究链                                                                          |
| `docs/`          | 根项目专题文档（`theme-module/`、`ranktrend/`、`candidate-pool/` 等）；QuantBoard 细节在 `quant-board/docs/`                                                                  |
| `e2e/`           | Playwright 端到端测试                                                                                                                                                         |

- 指数/行情/热榜/涨停池/情绪/大单/事件接口在 `quant-board/backend/market_proxy/**`（外部源适配 + httpx 直连；源频控纪律见红线 10），proxy 仅按前缀转发到 8000。
- 新 skill 文档只放 `skills/<name>/SKILL.md`（references/templates/scripts 随子目录），不散落到根目录、`docs/`、`src/`、`quant-board/` 或本机 `.codex/skills`；外部 skill 引入前先整理进 `skills/`。
- 实施计划、阶段进度、审计与复盘不是 skill，放 `docs/<topic>/`（题材用 `docs/theme-module/`）；根目录不留 `task_plan*.md`、`findings.md`、`progress.md`。

### 2.1 `quant-board/` 边界

- 算法 → `analysis/`（ranktrend、theme、hotlist）；服务 → `services/`（theme、market、jev、kpl\_\* 采集/归档）；路由 → `api/`；三者分离。
- 禁止新代码散落 `backend/` 根目录，禁止新增巨型 `services.py`。
- 回测、优化、参数搜索、交易模拟、报告只在 `quant-board/**`，不回流根 `src/services/**`。
- `docs/**` 是 QuantBoard 细节唯一文档区；`data/**` 下数据库/warehouse/reports 属本地状态，遵守 `.gitignore`。
- `.venv/`、`.pytest_cache/` 不是源码目录，不写入目录树、不提交。
- 完整分层以 `quant-board/docs/README.md` 的 backend 子目录表为准：`core/`（回测引擎/交易规则）、`data/`（schema/仓库）、`optimization/`（参数搜索）、`market_proxy/`（外部源适配）、`snapshot_collector/`（采集调度）、`snapshot_derivation/`（帧级派生投影）、`operations/`（回填/诊断/运维脚本）。
- 独立进程入口 `collector_main.py`、`serve_kpl_socket.py`（+ `kpl_page/`）、`serve_relay_page.py`（+ `relay_page/`）是已入库先例（入口 + 静态页目录），不再迁移。

### 2.2 服务进程与端口

| 端口        | 进程              | 入口与职责                                                                                                                                            |
| ----------- | ----------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| 8000        | QuantBoard 主后端 | `backend.main:app`：业务 API/回测/jev 研究链，不启动采集 scheduler                                                                                    |
| 8001        | 快照采集          | `backend.collector_main:app`：正式快照唯一生产者（直写 MongoDB），Redis 实例锁防双采集，market-proxy 刷新器进程内运行                                 |
| 8002        | KPL socket 采集   | `backend.serve_kpl_socket:app`：`/kpl` 面板 + WS `/ws/kpl-quotes` + status/start/stop；单实例纪律与协议合同见 `quant-board/docs/kpl-socket/README.md` |
| 8008        | JEV 叙事工作台    | `backend.serve_relay_page:app`：静态页 + 透传 8000 API（不经 3000）                                                                                   |
| 3000        | proxy-server      | 前缀转发 + Windows 服务类路由                                                                                                                         |
| 8765        | python-bridge     | mootdx 行情 WS                                                                                                                                        |
| 5173 / 5174 | 前端 dev          | 根看板 / QuantBoard 前端（预览 4174）                                                                                                                 |
| 32145       | 本地语音          | 辅助服务，按需启动                                                                                                                                    |

- 启动编排用 `tools/DragonBoardLauncher`（用户入口=其根目录 exe，不进 bin/obj 找）：自动拉起 8001 与 MongoDB/Redis，其余按上次启用集恢复；8081 Mongo Express / 8082 Redis Commander 仅在打开管理页时启动。
- KPL 凭据 `KPL_USER_ID/KPL_TOKEN` 只从环境变量注入（红线 3）；推送型语料收到即落库（红线 8）。

## 3. 业务硬约束

### 3.1 数据链路禁止硬门禁

- 任何采集、清洗、写库、同步、迁移、缓存、读取、查询、回放、分析、界面观察链路，设计前必须先读 `skills/fail-visible-data-pipelines/SKILL.md`。
- 唯一允许不写入的情形：本轮所有数据源均不可用，没有任何原始记录。其余情况（字段缺失、部分来源失败、非标代码、时间乱序、覆盖率不足）一律保存并打质量标记。
- **推送型源禁客户端限流拒收**：socket/服务端推送型数据源的客户端职责是全量接收落库；限流/防抖/节流是轮询型源的客户端自律，套到推送链上=拒收数据（KPL 竞价 tick 稀疏致派生量失真、不可挽回损失教训）。频控约束在服务端订阅面（订什么/订多少），不在客户端接收速率（另见红线 10）。每加一道门控须有 App 源码依据或用户裁决。
- 质量检查的职责是暴露、聚合、上报、展示；不得把问题静默转成"没有数据""全零结果"或不可恢复丢失。
- 读取/查询/回放/展示同样不得设硬门禁：只要有可用数据，就必须展示原始数据、可计算部分、缺失位置和结构化原因；分析结论可停产或标记不可靠，但不得连带阻断数据链路。
- 禁止用 `0`、空结果、单帧或其他体系评分伪装缺失。
- 测试必须证明：部分异常仍写入、仍可读取、仍可展示；仅全源无数据时才返回采集失败。

### 3.2 Dragon Board 主项目

- RankTrend 默认快照类型取 `DEFAULT_RANK_TREND_SNAPSHOT_TYPE`（当前 `half_hour`）；默认参数取 `DEFAULT_RANK_TREND_RUNTIME_CONFIG`，不复制旧文档过期值。
- `DataLayer.ts` 职责保持极窄：不得新增回类型/接口、默认参数、HTTP 调用、IndexedDB/MongoDB/Supabase 读写、快照导入导出、读模型拼装、回测/优化、业务算法、UI 配置。
- 快照能力一律走 `src/services/snapshot/**` 公开 API，不经 `DataLayer.ts` 中转。
- 快照、策略信号、QuantBoard 桥接必须显式处理空数据、NaN、时间乱序、低样本量、缺字段、类型回退。
- 面板层只调公开服务 API，不绕过数据层、不访问私有成员。
- 自动化测试放被测模块邻近 `__tests__/*.test.ts`，通过 `pnpm test` 运行。
- 不保留 `*-bak.ts`、`*0310.ts` 等历史备份文件，历史对照用 Git。
- 根项目不承载回测平台职责。

### 3.3 QuantBoard 子项目

- RankTrend golden 以 `quant-board/backend/analysis/ranktrend/engine.py` 为生产事实标准；TS 只消费 `POST /api/ranktrend/analyze` 与 frames API，不保留本地 golden 链。
- 默认 `snapshot_type=half_hour`；`quarter_hour` 只能由用户显式选择。
- 回测、优化、API、CLI、前端展示必须保留 `dataset_id`、`snapshot_type`、`strategy_version`、`config_hash`、`random_seed`。
- **存储单主链 MongoDB**（`dragon_board_quant`，R2 对象备份）：`storage_backend` 默认 `mongodb`。**生产/测试硬边界：回测与生产写库只入 `dragon_board_quant`；pytest 数据只入 `dragon_board_test` + Redis 强制 pytest 前缀**（护栏：conftest 三断言、`get_mongodb_database` pytest 护栏、生产入口 startup fail-fast）。测试库为「空结构+基础参照集合」，用 `quant-board/scripts/clone_mongo_test_db.py` 重建。规则以 `quant-board/docs/mongodb-migration-plan.md` 为准，`database-migration-plan.md` 降级为历史档案。
- 正式快照生产写入由 `snapshot_collector`（8001）直写 MongoDB；`POST /api/snapshots/ingest` 仅作手工/离线导入与前端诊断。两条路径共用 `save_snapshot_ingest`，**写入后处理（缓存失效、analyze 落库）必须由该数据层共享 after-save 钩子触发，不得各写一份**。
- 正式快照读口：`GET /api/snapshots/frames|records|stock-rows|sector-rows`；IndexedDB 只作历史迁移源与显式缓存，不新增浏览器端校验/补齐 API。

## 4. 常用命令

```powershell
# 根前端
pnpm dev                                # :5173
pnpm test
pnpm test:ranktrend
pnpm typecheck:ranktrend
pnpm exec vue-tsc --noEmit -p tsconfig.app.json --pretty false

# proxy-server / python-bridge
cd proxy-server; npm run start          # :3000
python python-bridge/main.py            # ws :8765

# QuantBoard
cd quant-board
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m backend.cli list-datasets
cd frontend; npm run build              # dev :5174 / preview :4174

# QuantBoard 采集/独立页面（quant-board 目录下；日常由 DragonBoardLauncher 编排）
.\.venv\Scripts\python.exe -m uvicorn backend.collector_main:app --host 127.0.0.1 --port 8001
.\.venv\Scripts\python.exe -m uvicorn backend.serve_kpl_socket:app --host 127.0.0.1 --port 8002
.\.venv\Scripts\python.exe -m uvicorn backend.serve_relay_page:app --host 127.0.0.1 --port 8008

# 服务启动管理器（Windows，用户入口）
tools\DragonBoardLauncher\DragonBoardLauncher.exe
```
