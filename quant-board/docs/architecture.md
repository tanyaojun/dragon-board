# QuantBoard 架构设计

## 架构目标

首期架构只服务一个核心闭环：

`dragon-board 快照数据 -> QuantBoard 数据集 -> Python rankTrend -> 回测 -> 独立优化模块 -> API/CLI/前端报告`

这里的 Python RankTrend 是生产 golden 事实标准；TypeScript 仅作为导出与跨语言验收基线。QuantBoard 是仓库内唯一回测平台，Dragon Board 根项目只提供实时看板和快照数据。

V12 目标新增一条与 RankTrend 并列的 ThemeTrend 研究链：

`dragon-board 快照题材/股票行 + MongoDB 题材基础映射 -> Python ThemeTrend -> 题材趋势/共振回测 -> 独立优化模块 -> API/CLI/前端报告`

该链路是新增平台化合同和首批落地方向，不表示所有实现已经完成。MongoDB 模式下 ThemeTrend 新研究结果保存在 MongoDB 研究集合，不进入 Supabase；题材基础映射集合只承载静态映射，不承载回测、优化、题材因子运行态或研究结果。Dragon Board 根项目不新增回测平台。

## 模块分层

```text
backend/
  data/                 # 数据库、快照导入、质量门禁、数据查询
  snapshot_collector/   # 后端快照采集器（独立进程，正式生产链路），含 models/slots/providers/builder/quality_gate/state/repository_port/service/service_factory/gateway/instance_lock
  ranktrend/            # Python 版 rankTrend 分析链
    engine.py           # golden 引擎：config/档位函数/_build_signal（含 assemble_observation 组装下沉）
    volume_price.py     # 量价评分/四象协同/四维合并档位（_synergy_tier）+ assemble_observation
    tier_monotonicity.py# 档位单调性统计（回测方案 §5.1：分层收益/Spearman/硬约束判定，纯函数）
  core/
    strategy/           # 策略接口和 rankTrend 候选策略
    engine/             # 回测事件循环、撮合、绩效统计
    portfolio/          # 现金、持仓、交易成本、风控
  optimization/         # 独立参数优化模块：搜索方法、目标函数、任务状态、实验记录
  api/                  # FastAPI 路由（含 `/api/snapshot-collector/*` 路由）
  cli/                  # 命令行入口（含 `snapshot-collector-*` 命令）
  collector_main.py     # 独立采集进程入口（默认端口 8001）
  reports/              # 报告导出辅助
```

当前仓库已有 `backend/main.py`、`backend/settings.py`、`backend/data/database.py`、`backend/data/models.py`，后续实现应在这些骨架上增量补齐。

### 后端快照采集器

`backend/snapshot_collector/` 是 QuantBoard 后端的正式快照采集模块，由**独立进程** `backend/collector_main:app`（默认端口 8001）承载，经 DragonBoardLauncher 作为核心启动项管理；8000 Quant API 进程不再启动采集调度器。它从 proxy-server 和 python-bridge 实时拉取热榜与行情数据，独立完成快照组装、规范化和质量检查，不再依赖 Dragon Board 浏览器页面是否打开。Dragon Board 前端已默认关闭自动正式快照写入，只保留手动诊断入口。

模块结构：

```text
backend/snapshot_collector/
  models.py           # SnapshotSlot, MarketDataContext, QualityResult, CollectorRunRequest/Result, SourceHealth
  slots.py            # SLOT_TIMES, generate_slots(), is_slot_eligible()
  trading_calendar.py # is_trading_day(), trading_date_from_ts()
  providers.py        # StartupBundleStockProvider, ProxyMergedHotlistProvider, ProxyHotlistProvider, ProxyQuoteProvider, BridgeQuoteProvider, ProxyLimitUpProvider, ThemeMappingProvider
  builder.py          # build_ingest_payload()
  quality_gate.py     # evaluate_quality()
  gateway.py          # Http/InProcess 双数据网关（进程内直连 market_proxy，去掉 8000 自环）
  instance_lock.py    # Redis 单实例锁（值含持有者 PID，残留锁自动清理）
  state.py            # record_run(), get_status()
  repository_port.py  # SnapshotRepository Protocol
  service.py          # SnapshotCollectorService (run_once, backfill_slots, audit 等)
  service_factory.py  # create_snapshot_collector_repository()
  scheduler.py        # SnapshotCollectorScheduler 后台 asyncio 轮询 runner
```

配置与运行：

- 启停控制：通过 `QUANT_BOARD_SNAPSHOT_COLLECTOR_ENABLED` 控制。生产环境设为 `1`，由独立进程 `collector_main`（8001）启动调度器；8000 API 进程不再采集。
- 启动入口：`.\.venv\Scripts\python.exe -m uvicorn backend.collector_main:app --host 127.0.0.1 --port 8001 --no-access-log`（DragonBoardLauncher 核心启动项，阶段顺序：基础设施 → 数据源 → Quant API → 采集服务）。
- 写目标：通过 `QUANT_BOARD_SNAPSHOT_COLLECTOR_DATASET_ID` 指定（生产环境设为 `dragonboard_live`）。写入 live 数据集需同时设置 `QUANT_BOARD_SNAPSHOT_COLLECTOR_ALLOW_LIVE_DATASET=1`，其它任意 dataset 仍被 quality gate 和 CLI 预检拒绝，防止误写。
- 质量语义（fail-visible）：**只有全部数据源都无任何原始记录时才拒写**（写入 `snapshot_collector_runs` 状态 `blocked`）。空热榜但存在 sector/指数等部分数据时，保存并打 `empty_hotlist_with_partial_data` 标记；`normalize_snapshot_ingest` 不再因空热榜整批抛错。
- 自动调度器：`SnapshotCollectorScheduler` 在 `collector_main` lifespan 中管理，next-slot 精确定时（`QUANT_BOARD_SNAPSHOT_COLLECTOR_POLL_MS` 已废弃）。非 MongoDB 模式或 `ENABLED=0` 时自动禁用。
- 缺失自检（fail-visible，2026-09-11）：每次定时器唤醒后先执行 `_record_missed_slots_now`——对"已过 grace 且未入库"的当日槽位写 `blocked` run 记录（`blockingIssues=["slot_missed_grace_window"]`）并置 `last_error`（/api/health 转 degraded），再触发到点采集。机器睡眠/事件循环冻结跨过槽位时，缺失必须以 run 记录暴露，不允许静默标记完成（同槽位只记录一次）。
- 缺槽自动补采（catch-up）：`collector_main` 后台任务每 15 分钟检查当日缺失槽位并补采。采集窗口内（09:00-16:00）补全部缺失槽；收盘后（16:00 至次日 09:00）行情已定格，仅补 15:00 及之后的收盘类槽位（half_hour 15:00 / daily 15:30），盘中槽不自动回填（用收盘价伪造盘中数据会失真，交人工决策）。补采仅在 completed/deduped 后登记 `attempted`，失败槽位下一轮重试（blocked 已由 service 写 run 记录保持可见）。
- 单实例协调：`collector_main` 与 8000 启动时竞争 Redis 锁（`snapshot-collector:instance-lock:<dataset>`，TTL 120s + 60s 心跳续期，值为 `v2:<token>:<pid>:<进程创建时间>`）；持有者进程已死（退出码非 STILL_ACTIVE）或 PID 被复用（创建时间对不上）时残留锁原子清理重抢，避免强杀后等满 TTL 与双进程双采（2026-10-19 复盘）。
- 采集时长预算（fail-visible，2026-10-19 复盘）：调度器看门狗是 `collect_timeout_seconds(240s) × 组内类型数`（同刻五+十五+三十分钟三类型组 = 720s），且 `_collect_sem` 串行——单个慢源会把后续槽位一起拖成 `slot missed`（当日 6 次超时/5 次漏槽均源于此）。根因是 `server_market_evidence` 内部 `akshare.stock_zh_index_spot_sina()`（同步 requests 抓取，**自身无超时**）在盘外/限流时阻塞 130~299s（同批 run 的 sourceHealth：该源 298.9s，其余全部源合计 <10s）。现 provider 按合约封顶：THS 每试 / indices 各分预算（下限 1s），indices 取"provider 剩余预算"；`MarketOverviewService.get_overview` 超时后返回 last-good 并标 `stale=true`（无 last-good 才抛错），并在 `timeout_backoff_s` 内不再重打上游；抓取走专用单线程执行器（挂死期间新请求排队并被取消，兼作断路器，不堆积挂死线程、不占用共享默认执行器）。部分失败不丢可用部分：THS 超时仍保留 indices，反向依然。
- 指数源：**本地行情桥（TDX）为权威源**，akshare 降为显式回退（2026-10-19，用户指令「akshare 被风控限流，先把指数改成行情桥」）。桥新增 `GET /api/quotes/index-snapshot?codes=sh000001,sz399001,...`：指数与股票共用 TDX 五档行情接口，但**必须保留市场前缀**（`000001` 既是上证指数(sh) 也是平安银行(sz)，股票口 `/api/quotes/snapshot` 会丢前缀，指数走那条会拿错标的）。量化侧 `backend/market_proxy/index_bridge_source.py` 把桥返回映射成原 akshare 口径 items（code/name/price/change/changePct/prevClose/open/high/low/volume/amount），因此 `build_server_indices` 与帧键位（`sh`/`hs300`/`zz500`/`zz1000`/`totalAmount`）**零改动**。源选择 `QUANT_BOARD_INDEX_SOURCE`（默认 `bridge`，可选 `akshare`、`bridge_then_akshare`，拼错会显式告警并保留默认）；桥的指数名称由量化侧静态补齐（TDX 五档行情不返回指数名）。
- 指数 last-good 与可见性（2026-10-19 复盘，用户指出 10s 缓存后重审）：新鲜缓存 `market:overview:v1` TTL 仍为 10s（**happy path 永不降级用旧值**，8000 `/api/market/overview` 不会把旧数据当新鲜），另有 `market:overview:last-good:v1`（TTL 300s）**只在取数超时/报错时**启用（跨重启也可用，因为落在 Redis）；用时带 `stale=true` + `errorCode` + `staleSeconds`，采集链把它升到帧级：`indices_stale[:<age>s]`（用了兜底值）或 `indices_missing:upstream_timeout|upstream_error`（完全取不到）进 `qualityFlags`，并同步写进 run doc 的 `sourceHealth[].details`。任何源返回空 items **一律抛错**，不得当成功写缓存（否则会用空列表覆盖 last-good 兜底库）。
- 单实例协调降级可见性（2026-10-19 复盘）：Redis 不可达时 `RedisInstanceLock.acquire()` 仍 fail-open（可用性优先，采集不能因为协调层挂了就起不来），但**留痕 + 防双采复查**：`acquire()` 失败会在锁对象上记 `degraded_reason`；`collector_main` 拿到这种降级锁后会再查 8001 是否已被别的实例服务（`_degraded_lock_peer_running`），已被服务则本次直接退出（绝不双采），否则以单实例继续并把 `lockBackend=degraded` 暴露到 `/api/health`（契约转 degraded/alert/不可重启，launcher 只告警不重启）。
- 交易日历：bridge → 本地缓存（`quant-board/data/trading_calendar_cache.json`）→ 工作日启发式三级降级，桥挂只降级不停采。
- 股票池：默认由 `ProxyMergedHotlistProvider` 直连 market_proxy 热榜服务实时合并八平台构成（`autonomous` 模式，见下条）；`bundle_first` 回退模式下 startup bundle 为主池、merged 仅 fallback。单平台 `ProxyHotlistProvider` 只保留为诊断工具。
- 采集池来源（2026-09-20）：默认 `autonomous`——每槽直连 market_proxy 热榜服务实时合并八平台全量（`ProxyMergedHotlistProvider` 主池），行级 `poolSource` provenance（autonomous / bundle_fallback）；bundle 降级为只供 `snapshotContext`，自治池全挂时 bundle 行兜底（快路径 + 顺序安全网混合式，下游行情/题材/涨停按兜底池正常补齐）。回退开关 `QUANT_BOARD_SNAPSHOT_COLLECTOR_POOL_SOURCE_MODE=bundle_first`（bundle 为主池的旧行为）。设计与实测验收见 `docs/superpowers/specs/2026-09-19-snapshot-pool-autonomous-source-design.md`。

数据源覆盖：

- **行情**：同时使用 `TencentBasicQuoteProvider`（腾讯 f2/f3/f6/f5/f8/f9/f10/f20/f21/f23，含 pe/pb/总市值/流通市值）和 `BridgeQuoteProvider`（python-bridge 实时价格、盘口、高低价和昨收）。量比由 Python golden `compute_volume_ratios` 补齐；涨跌停价按交易所规则从昨收派生（ST 5%、创业板/科创板 20%、北交所 30%、其余 10%）。bridge 当前为 L1 + 标准五档，不描述为官方客户端级 L2。
- **盘口**：`depth10`、`bid1Price/bid1Volume`、`ask1Price/ask1Volume` 由 `BridgeQuoteProvider` 提供。
- **题材**：MongoDB 全市场映射由共享 `ThemeHeatService` 聚合；`ThemeMappingProvider` 逐股写入 `themes/mainTheme/sectorLabel`。少数股票可能因题材基础库未覆盖而缺失，属于映射库质量缺口。
- **涨停池**：`ProxyLimitUpProvider` 接入 THS pools，写入 `limitUpPool/reason/firstZtTime/lastZtTime/boardHeight` 等事件字段。该字段只应出现在涨停池相关股票上，不能按全量股票 100% 覆盖审计。
- **市场情绪 / 轮动摘要**：依赖既有研究链路或后续专项，不应伪造成空字段通过。

API 路由：

- `GET /api/snapshot-collector/status`：采集器运行状态
- `POST /api/snapshot-collector/run-once`：单次采集运行
- `POST /api/snapshot-collector/backfill-slots`：按日期区间回填槽位
- `GET /api/snapshot-collector/runs`：历史运行记录
- `POST /api/snapshot-collector/audit`：快照覆盖率审计
- `POST /api/snapshot-collector/compare`：两数据集快照对比（shadow vs live），同时报告仅单侧存在和两侧共同缺失的预期槽位
- `GET /api/snapshot-collector/scheduler/status`：调度器运行状态

CLI 命令：

- `snapshot-collector-status`：打印采集器运行状态
- `snapshot-collector-run-once`：执行单次采集并输出 JSON 结果
- `snapshot-collector-backfill`：按日期区间批量采集
- `snapshot-collector-audit`：审计覆盖率并输出结构化 JSON
- `snapshot-collector-compare`：对比两个数据集的快照覆盖率和字段完整性
- `snapshot-collector-scheduler-status`：打印调度器运行状态

响应信封格式：所有 `/api/snapshot-collector/*` 接口使用统一的 `{"ok": true/false, "status": "...", "data": {...}}` 信封。这与现有 API 的混合格式不同，仅用于采集器实验路由。

python-bridge 采集接口（Phase 2）：

为支持后端独立采集（不依赖浏览器 WebSocket 订阅），`python-bridge` 新增以下 HTTP 接口：

- `POST /api/quotes/subscriptions` — 设置后端采集订阅池，body `{"codes": ["000001", "600000"]}`，立即 fetch 行情并缓存
- `GET /api/quotes/snapshot` — 不带 `codes` 参数时回退到订阅池缓存，返回 `{"pooled": true, "poolRefreshedAt": ...}` 标记；带 `?codes=...` 时保持 Phase 1 按需抓取行为

BridgeQuoteProvider（`backend/snapshot_collector/providers.py`）已适配：
- `set_pool(codes)` — 注册采样池到 bridge
- `collect(use_pool=True)` — 使用池缓存抓取，含 `poolStalenessMs`（默认 30s）陈旧检测

StartupBundleStockProvider — 当前默认股票池来源：

`StartupBundleStockProvider` 调用 proxy-server 的启动缓存接口读取 live 前端最近写入的完整 merged stocks：

- `GET /api/cache/startup-bundle?key=default:YYYY-MM-DD` — 返回 `schemaVersion=1` 的 startup bundle，包含 `platformData` 和完整 `stocks`
- collector 使用 run request 的 `tradingDate` 构造 key，因此按目标交易日对齐 live 缓存
- `collect_market_context` 在 startup bundle 成功时直接以其 `stocks` 作为 `MarketDataContext.stocks`，并跳过热榜 fallback
- startup bundle 缺失、过期或结构无效时，`SourceHealth(source=startup_bundle, ok=false)` 会进入审计；collector 随后运行 `ProxyMergedHotlistProvider`，从 `eastmoney/ths/kpl/tdx/xueqiu/cls/tgb/dzh` 八个平台取数、按代码 union、生成各平台 rank 字段和 `avgRank/compRank/rank`
- 只有 startup bundle 失败且 `ProxyMergedHotlistProvider` 未成功产出股票池时，新 shadow 写入才会被 `startup_bundle_missing` 阻断

该设计优先复用 live 已完成的八平台合并、综合排名、题材/涨停扩展和 RankTrend 增强结果；当 live 页面或主工作区近期未刷新 startup bundle 时，后端只复制股票池覆盖所需的最小合并合同（八平台 union 和排名字段），不复制前端完整热度/题材/涨停增强算法。

ProxyQuoteProvider — 当前默认 quote 数据源（过渡方案）：

`service.py` 的 `_create_providers` 当前同时挂载 `ProxyQuoteProvider` 和 `BridgeQuoteProvider`。`ProxyQuoteProvider` 保留为东财 quote/资金字段补充；`BridgeQuoteProvider` 是实时价格、五档盘口、高低价和昨收的主要来源。

`ProxyQuoteProvider` 直接调用 proxy-server 的 EastMoney HTTP 端点获取实时行情和资金流数据：

- `GET /api/quotes/eastmoney?codes=...` — proxy-server 的 EastMoney 行情端点，返回 f12(代码)、f2(价格)、f3(涨跌幅)、f5(成交额)、f6(成交量)、f8(换手率)、f9(市盈率)、f20(总市值) 以及 f62/f66/f69/f184(资金流) 字段
- `ProxyQuoteProvider.collect(codes)` — 接收代码列表，返回 `{quotes, depth: [], money_flow, market_meta}` 结构，与 `BridgeQuoteProvider` 兼容，可在 `collect_market_context` 中互换路由
- 当 proxy-server 返回 `ok=false` 或 `degraded=true` 的降级信封时，`ProxyQuoteProvider` 会把本次 quote 源标记为 `SourceHealth(ok=false)`，不把 HTTP 200 的降级响应当成健康行情。
- `collect_market_context` 将 `ProxyQuoteProvider` 返回的 `money_flow` 写入 `MarketDataContext.money_flow`，由 builder 的 `_enrich_stock_rows_from_quotes()` 同步填充到 stock rows 的 `moneyFlow`（结构化 dict）、`pe` 和 `totalMarketValue` 字段

仍需注意的能力边界：

- `ProxyQuoteProvider` 自身的 `depth` 仍为空；盘口来自 `BridgeQuoteProvider`。
- 当前 bridge 盘口是已验证的五档边界，不是真 L2 十档。`depth10` 字段名沿用前端合同，但正常情况下可能只有五档。
- `amplitude` 由 bridge 的 `high/low/preClose` 派生；历史 live/shadow 快照中该字段可能仍为空，因为旧前端快照 builder 没有落该字段。

生产口径的预期终态：

1. `BridgeQuoteProvider` 作为实时 quote/depth 源，通过 python-bridge 获取 TDX 实时行情和五档盘口。
2. `ProxyQuoteProvider` 作为东财 quote/资金补充和 bridge 异常时的辅助来源。
3. `depth` 字段在 bridge 正常运行时非空，审计应按实际采集日期报告覆盖率。
4. 后续如需真 L2 十档或逐笔，必须走隔离探针或 QMT/券商 L2 来源，不得把当前五档能力升级描述。

**进入 live cutover 前，仍需用新 shadow 落库数据证明字段覆盖和质量门禁稳定，而不是用历史缺字段快照推断当前代码能力。**

## 数据流

1. 导入阶段
   - 输入：MongoDB 主库中的正式快照事实集合，历史 SQLite/JSON/IndexedDB 导出只作为迁移来源。
   - 输出：`datasets`、`snapshot_records`、`snapshot_frames`、`snapshot_stock_rows`；sector rows 自 2026-11-19 起内嵌在帧文档 `sectorRows`（独立集合已 drop）。
   - 写入策略：Dragon Board 正式快照通过 `POST /api/snapshots/ingest` 落 MongoDB；`sourceType=mongodb_snapshots` 只建立研究视图/筛选口径，不再复制快照事实行。SQLite/Supabase 旧写入和 failover 链路在 Mongo 模式下禁用。

2. 分析阶段
   - 输入：按 `dataset_id + snapshot_type + date range` 查询的标准快照序列。
   - 输出：Python rankTrend 结果，结构对齐 golden case。
   - 热榜情绪：槽位级写入 MongoDB `hotlist_sentiment`（collector 每槽落帧后同源计算；另保留日终 EOD 终值，`slotTime="EOD"` 哨兵），唯一索引 `datasetId + snapshotType + tradingDate + slotTime`；RankTrend 策略层经 as-of 时点查询消费（当日 ≤slot 最新槽位 → 前日 EOD stale 回退 → missing，消 lookahead），替代全市场 `market_regime()` 作为候选分层情绪输入。
   - V12 目标：ThemeTrend 读取标准快照中的题材/板块行、股票行和 MongoDB 题材基础映射，输出题材强度、扩散、持续性、拥挤、风险和质量报告。ThemeTrend 与 RankTrend 并列，不替代 RankTrend golden 链。

3. 策略阶段
   - 输入：每个快照、每只股票的 rankTrend 结果和行情字段。
   - 输出：候选标的、入场/离场意图、解释原因。

4. 回测阶段
   - 输入：策略信号、价格、交易配置、随机种子。
   - 输出：权益曲线、交易列表、绩效指标、诊断信息。

5. 优化阶段
   - 输入：参数搜索空间、目标函数、训练/验证区间。
   - 处理：由 `backend/optimization/**` 独立编排搜索方法和任务状态；`runner.py` 只保留入口，`search_space.py`、`samplers.py`、`trial.py`、`objective.py`、`validation.py`、`walk_forward.py`、`stability.py` 等模块分别承担核心计算职责，并调用回测引擎执行 trial。
   - 输出：候选参数排名、样本内/样本外表现、`running/completed/failed` 状态和实验记录。

6. 展示阶段
   - 输入：MongoDB 研究集合中的 `backtest_runs`、`optimization_runs`、报告数据。
   - 输出：API、CLI、前端图表。

## 当前 MongoDB 主库、备份与旧链路边界

本节只描述当前架构边界。MongoDB 全量切换、备份恢复、禁用旧入口和验收清单统一维护在 [mongodb-migration-plan.md](mongodb-migration-plan.md)。下方保留的 SQLite/Supabase/Parquet 内容是迁移前历史方案，用于理解迁移来源和审计资产，不再代表当前生产运行主链。

当前数据库模式是 MongoDB 运行主库，R2/S3 保存 MongoDB dump/manifest 异地备份：

```text
QuantBoard API/CLI -> MongoDB primary -> MongoDB mongodump backup -> R2/S3 object backup
Dragon Board theme mapping -> QuantBoard API -> MongoDB theme collections
SQLite/Supabase/Parquet legacy paths -> migration source or disabled endpoints in Mongo mode
```

规则：

- MongoDB 是正式快照、研究结果、题材基础映射和股票基础库的运行事实源。
- Dragon Board 前端仍只能通过 QuantBoard 后端 API 访问正式数据，不直连 MongoDB。
- `POST /api/snapshots/ingest` 与后台采集进程 `snapshot_collector`（8001 直写 MongoDB）是正式快照进入 MongoDB 的**两条写入路径**，二者共用同一数据层方法 `save_snapshot_ingest`（MongoDB 与 SQLite 两个实现）：2026-07 起日常生产写入由 collector 承担，ingest 保留给手工/离线导入与前端诊断（前端 `snapshot.sweep` 默认关闭）。**写入后的快照缓存失效由数据层 after-save 钩子统一触发**（`backend/data/repositories/snapshot_post_save.py` + `backend/services/snapshot_post_save_hooks.py`），不得在各路径各写一份。**analyze 产物落库（`snapshot_analysis`）是写路径自身的同步步骤**（2026-09-15 重构）：采集主链在 `snapshot_collector/service.py` `_run_post_persist_chain` 内按 落帧 → analyze → 槽位情绪（displayStatus join）→ 当日 EOD 顺序同步执行（线程池，不阻塞事件循环）；ingest 路由由 BackgroundTasks 同步执行。此前的"数据层钩子 + 后台 worker 异步提交"路径（2026-09-10）在落帧与 analyze 之间留时序空窗，已退役删除——任何把 analyze 重新挪出写路径的改动都会复现 displayStatus join 恒 miss 的回归。
- `GET /api/snapshots/frames`、`GET /api/snapshots/records`、`GET /api/snapshots/stock-rows`、`GET /api/snapshots/sector-rows` 和 `GET /api/snapshots/counts` 从 MongoDB 读取，响应字段保持既有 camelCase API 合同。
- `GET /api/ranktrend/rank-series?rank_basis=attention` 必须携带非空 `codes`，且仅允许 MongoDB 主库；非 MongoDB 环境返回 `503`。读取时在限窗前过滤无效 `avgRankNum`，再按每帧有效 `avgRankNum ASC, code ASC` 重建关注度排名，不改写快照事实字段，也不回退到 `rank` 或 `compRank`。
- `POST /api/ranktrend/analyze` 帧级输出 `themeContext` 与 `themeMomentumContext`、每股输出 `analysis.themeMomentum`（只读投影，第4轨数据源）：题材动量 v2 由 `backend/analysis/theme/momentum.py` + `daily_series.py` 纯函数基于帧内嵌 `sectorRows`（`entityType=hot_theme`，2026-11-19 起独立集合已 drop）按交易日聚合成日线序列计算（RPS 5/10/20 / 距年内高点 / 多窗口动量 / 整体性 / 资金量能 / 拥挤惩罚）；`resonance` 回归纯个股六因子，不再含 `theme` 子对象（D2 解耦，2026-08-06）。`projection="ranktrend"` 读口同时携带 `hotThemes` 与股票 `themes/mainTheme/themeRole/themeContribution/leadStatus`。题材动量独立为 `GET /api/theme-momentum/summary`，不新增 MongoDB 集合。
- RankTrend 批量读按 `code` 分区在 MongoDB 端截取窗口，前端先发布 RankTrend/Jump/resonance，再异步同步 Fusion、候选日志和执行投影。Redis 响应通过 `cache.hit` 与统一耗时日志观测；API ingest 和后台 snapshot collector 的成功事实写入都会递增 dataset cache generation，阻止慢读回写已失效响应。
- `GET /api/themes/mapping`、`GET /api/themes/stocks/{theme_id}`、`GET /api/themes/stocks/by-code/{code}` 和 `GET /api/themes/counts` 从 MongoDB 题材集合读取。
- `POST /api/hotlist-sentiment/ingest`、历史回填脚本和 MongoDB 模式 `after-market-once` 共同写入 `hotlist_sentiment`；MongoDB 不可用时结构化失败，策略回测只能显式中性回退并保留原因。
- 正式主库的历史残缺修复通过 `backfill-empty-mongodb-snapshots` 统一处理，允许补空快照、补 `snapshot_record`、修 frame 计数、补缺失的正式收盘槽位（`quarter_hour=15:15`、`half_hour=15:00`、`daily=15:30`；`half_hour` 自 2026-09-11 起止于 15:00，不再有 15:30 槽），以及补运行库缺失索引；补槽位优先同粒度最近 donor，必要时允许显式跨粒度 donor；修复动作必须写 `migration_audit(opType=mongodb_snapshot_repair)`。
- 旧 SQLite/Supabase/Parquet 同步、归档、清理和历史 JSON 导入入口在 Mongo 模式下返回 410 或 CLI 拒绝执行；不得静默触碰旧主链。
- MongoDB 不可用时正式接口必须结构化失败，不回退到 Supabase、SQLite、Parquet 或 IndexedDB 并伪装成功。

## 迁移前本地热库、Parquet 归档与对象备份

当前数据库模式是本地三库、Parquet 冷归档、DuckDB 只读查询和对象存储备份：

```text
QuantBoard API/CLI -> SQLite snapshot hot primary -> Parquet snapshot archive -> DuckDB read fallback -> R2/S3 object backup
QuantBoard API/CLI -> SQLite research hot DB -> Parquet research archive -> DuckDB read fallback
Dragon Board theme mapping -> SQLite themeDATA primary
Supabase keeps only the recent dragonboard_live disaster-recovery window
```

规则：

- `quant_board_snapshots.db` 是默认快照热库，负责正式快照即时写入、近期低延迟读取、frame/record 元数据和 `archive_manifests`。
- `quant_board_research.db` 是本地研究热库，负责回测、优化、Golden、报告索引和近期回测归一化结果明细。
- `themeDATA.db` 是题材静态映射主库，负责题材基础表、题材-股票关系、股票-题材反查、标签和原因。它不进入回测/优化事实链，也不承载题材因子运行态。
- V12 ThemeTrend 研究结果只写入 `quant_board_research.db` 或后续 research Parquet 归档，不进入 `themeDATA.db`、Supabase、`sync_outbox` 或快照事实库。
- `data/archive/**` 保存 Parquet 冷归档，默认使用 zstd 压缩。
- DuckDB 只在后端读取 Parquet，不提供任意 SQL API，也不暴露给 Vue 前端。
- R2/S3 兼容对象存储保存 Parquet 和 manifest 的异地备份。
- 旧 `quant_board.db` 只作为 legacy source 保留，用于 `migrate-legacy-db` 拆分迁移；它不再是默认主库。
- Supabase 不暴露给 Vue 前端，只由后端使用 `SUPABASE_URL` 和 `SUPABASE_SECRET_KEY` 访问；它只保留 `dragonboard_live` 最近 10 个交易日灾备窗口，不是大体积历史主线。
- 正常快照写入先提交 SQLite 快照库，再把同一份快照事实镜像到 Supabase。
- 快照库写入成功后会登记轻量 `sync_outbox`，即使 Supabase 当次不可用，也能通过 `push-backup` 按事实表实时组包补偿；outbox 只覆盖快照事实和数据集 bundle。
- SQLite 初始化或查询失败时，读路径会回退到 Supabase 备份记录。
- 迁移前 SQLite 不可用但 Supabase 可写时，快照 ingest 曾可切到 Supabase 并返回 `status=backup_only`；MongoDB 模式下该 failover 已禁用。
- `POST /api/sync/push-backup` 默认只把已有 SQLite 最近保留窗口内的数据主动推送到 Supabase；全历史推送必须显式使用 `full_history=true` 或 CLI `--full-history`。
- `POST /api/sync/prune-backup` 用于按最近 10 个交易日裁剪 Supabase 云端备份库，只删除云端 `snapshot_*` 和对应 `sync_outbox`，不删除本地 SQLite 或 Parquet。
- `POST /api/sync/push-outbox` 和后台自动同步只消费到期 outbox，不做全量历史扫描。
- `POST /api/sync/smoke-backup` 用于真实 Supabase REST 写读删联调，只写入并清理云端 `sync_outbox` 临时探针。
- `POST /api/snapshots/ingest` 是 Dragon Board 正式快照进入 QuantBoard 后端的主入口。
- `GET /api/snapshots/frames` 是 Dragon Board 正式分析读取 MongoDB 快照聚合帧的主入口。
- `GET /api/snapshots/records`、`GET /api/snapshots/records/{snapshot_id}`、`GET /api/snapshots/stock-rows`、`GET /api/snapshots/sector-rows` 是 Dragon Board `DataLayer` 零散正式读口的 MongoDB 承接层。
- `frames`、`records`、`stock-rows`、`sector-rows` 列表读口可通过 Redis read-through cache 加速；Redis 只缓存响应，MongoDB 仍是事实源。
- `GET /api/snapshots/counts` 用于 MongoDB 快照事实集合行数核对。
- `POST /api/datasets/import` 的日常主入口从 MongoDB 正式快照事实集合生成可复现研究视图，不复制快照事实行。
- `POST /api/migrations/snapshots/import-json` 是历史 IndexedDB/JSON/结构化导出的可重复迁移入口。
- `POST /api/migrations/themes/import-json` 是历史 `ThemeDataDB/theme_mapping` JSON 的可重复迁移入口。
- `GET /api/themes/mapping`、`GET /api/themes/stocks/{theme_id}`、`GET /api/themes/stocks/by-code/{code}` 和 `GET /api/themes/counts` 是 Dragon Board 题材基础数据的 MongoDB 正式读口。
- 同键重复同步必须幂等；同键不同 payload/hash 必须标记冲突，不允许静默覆盖。

Supabase 备份库必须使用快照事实库同构 schema，不再使用旧 `snapshots.payload` 兼容方案。云端 schema 由 [../backend/data/supabase_schema.sql](../backend/data/supabase_schema.sql) 维护，只包含 `datasets`、`snapshot_*` 和 `sync_outbox`。健康检查会逐表检查这些快照备份表是否可读；缺表时不得继续把备份链路视为可用。

回测、优化和 Golden 不再作为 Supabase Free 版备份目标。MongoDB 模式下 `backtest_runs`、`backtest_trades`、`backtest_equity_curve`、`backtest_signals`、质量报告和摘要进入 MongoDB 研究集合；旧 research SQLite 只作为迁移前历史来源。

### archive_manifests

保存 Parquet 归档索引。每条记录对应一个快照分区或一个回测 run，包含 `archive_id`、`scope`、`dataset_id`、`snapshot_type`、`trading_date`、`run_id`、`local_path`、`object_key`、`status`、行数、文件 hash、字节数和错误信息。恢复、DuckDB 查询和 R2 上传都以该表为入口。

Dragon Board 前端 `DataLayer` 对外字段不随迁移删改。正式快照写入通过 `POST /api/snapshots/ingest` 落 MongoDB；后端按 `dataset_id + snapshot_id` 和 `idempotencyKey` 做逻辑幂等，重复槽位不会覆盖既有事实行。正式读取走 QuantBoard MongoDB API，返回仍是 `SnapshotRecord`、`SnapshotFrameBundle`、`SnapshotStockRow`、`SnapshotSectorRow` 的现有 camelCase 字段。IndexedDB 快照缓存默认关闭，只保留历史迁移源和显式缓存用途；`five_minute` 浏览器本地入口不再保留。

Dragon Board 题材基础映射由 `ThemeDataService` 通过 `GET /api/themes/mapping` 读取 MongoDB 题材集合。旧 `themeDATA.db` 和浏览器 `ThemeDataDB/theme_mapping` 只保留为离线历史迁移源，不作为排障缓存或运行时 fallback；本地静态 JSON 和 `/api/themes/batch` 也不再补齐题材基础事实。新增或更新题材映射不得写回浏览器 IndexedDB。

如果后续调整 Supabase 表字段、索引、恢复策略或 payload JSON 字段，必须同批更新 [database-migration-plan.md](database-migration-plan.md)、[api-cli.md](api-cli.md) 和 SQL schema 文件。

## 关键数据库表

### datasets

记录一个可复现实验数据集：

- `id`：数据集 ID，例如 `ds_20260430_half_hour_import01`
- `source_type`：日常为 `sqlite_snapshots`；`json_bundle`、`browser_bridge`、`leveldb` 只作为迁移兼容来源
- `schema_fingerprint`：导入结构指纹
- `snapshot_count`、`frame_count`、`stock_row_count`
- `start_date`、`end_date`
- `snapshot_types_json`

### snapshot_records

保留快照元信息和采集质量字段，不再保存完整 payload。正式分析应优先读 frame/row 表。

### snapshot_frames

一条标准快照一行，保存市场摘要和统计上下文。

后端采集器生成的 frame 在 `metadata.rankProvenance` 保存排名公式溯源：`formulaVersion=weighted_platform_percentile_v1`、八平台实际榜单总行数 `platformTotals`、平台权重 `platformWeights`、平台名次字段映射 `rankFields` 和缺榜默认名次 `defaultRank=999`。该元数据用于解释当时的排名输入，不可用当前榜单容量替代历史值。

MongoDB 模式下 `snapshot_frames` 还承担 formal snapshot 修复对账基线：

- `stockRowCount/sectorRowCount` 必须与对应子集合真实行数一致。
- 历史修复产生的 donor 信息写入 `metadata.backfill`。
- 跨粒度补槽位会把 `captureMode` 标记为 `synthesized`，并把 `source` 标记为 `cross_type_backfill`。

### snapshot_stock_rows

一条快照内的一只股票一行，是 rankTrend、回测、前端列表的主要事实表。
涨停池增强字段随股票行保存，包括 `reason`、`firstZtTime`、`lastZtTime`、`boardHeight`、`highDays`、`fengdan` 等；MongoDB 模式保持 camelCase 字段，SQLite/Supabase 历史同构表使用对应 snake_case 列。

排名事实字段随股票行保存：`rank`、`compRank`、`platforms`、`avgRank`、`avgRankNum`，以及八个平台原始名次 `emRank/thsRank/kplRank/tdxRank/xqRank/clsRank/tgbRank/dzhRank`。排名字段或公式溯源缺失时采集器仍保存事实，并分别写入 `qualityFlags=rank_fields_missing` 或 `rank_provenance_missing`，不得以质量门禁阻断整槽。

RankTrend 信号列随股票行保存：`directionSignal/Confidence`、`accelerationSignal/Confidence`、`crossSignal/Confidence`（零轴穿越）、`finalSignal/Confidence`、`jumpDirection`（跃迁方向）、`jumpConfidence`（跃迁度）、`macdCross`（MACD 金叉死叉）、`resonanceIntensity`（共振强度，由上述信号加权派生）。

### snapshot_sector_rows（已 drop，2026-11-19）

> 2026-11-19 起本集合退役：sector rows 内嵌进 `snapshot_frames.sectorRows`，
> 本节保留为历史结构说明。


一条快照内的板块、题材、主线实体一行。首期可先导入，策略使用可后置。

后端题材轮动引擎（`backend/analysis/theme_rotation/`，`algorithmVersion=theme_rotation_v2`）
在采集落库时（`snapshot_collector.service._persist_one` → `ThemeRotationService.enrich_bundle`）
为 `entityType=hot_theme` 行追加轮动字段：

- `rotationState`：`mainline/inflow/outflow/cooling/emerging/neutral`
- `lifecycle`：`ice/emerging/expanding/climax/cooling/neutral`
- `rotationScore`：五组因子加权综合分（0-100，可用因子 <3 时为缺失）
- `heatTrend/flowTrend/breadthTrend/crowdingTrend`：跨槽位趋势
- `rankChange`、`mainlineConcentrationRank`
- `reasons`：结构化原因数组
- `factorBreakdown`：`{strength, flow, breadth, crowding, lifecycle}` 子分
- `qualityFlags`：字段缺失/历史不足时显式标记（`rotation_history_insufficient` 等）

引擎只依赖帧内嵌 sector rows/`snapshot_stock_rows` 跨槽位历史（MongoDB），
历史或字段不足时输出 `null + reasons[] + qualityFlags`，绝不阻断快照入库（fail-visible）。
同时每个 frame 顶层写入 `rotationSummary`（**camelCase** 合同）：
`marketPhase/rotationSpeed/mainlineConcentration/maxBoardHeight/mainLines/inflowThemes/
outflowThemes/suggestion/computedAt/algorithmVersion/evidence`，供前端、回测与
`theme_trend/theme_support/theme_momentum` 同源读取。

题材热度双字段（2026-09-03 heatLevel 迁移）：hot_theme 行 `heatScore` 为 KPL 人气绝对值
（`theme-market-v2` 口径），`heatLevel` 为 0-100 rank 百分位相对分（写侧 tri-state：数值 /
显式 `null` / 缺 key；历史字符串档位标签不再写入）。行级口径标记为 `metadata.factorVersion`。
所有消费端（momentum/rotation/backtest/派生投影/前端）统一走共享模块
`backend/analysis/theme/heat_level.py` 的 `resolve_heat_level` 解释热度（存在直接用、缺失按
`heatScore` + factorVersion 口径回退），不得用 `>100` 启发式或直接读裸字段。

### golden_ranktrend_cases

MongoDB 模式下保存在 `golden_ranktrend_cases` 集合，保存跨语言验收输入和期望输出。Python 生产输出作为事实标准，TS 导出样本仅用于兼容性回归。

### backtest_runs

MongoDB 模式下保存在 `backtest_runs` 集合，保存单次回测请求和完整结果载荷。`request` 使用结构化子文档；完整回测结果优先写入可逆 gzip/base64 文本字段 `resultCompressed`，读取层透明还原为 `result_json`。如果压缩后仍超过安全阈值，则 `backtest_runs` 只保存 `resultChunked=true` 和分块数量，实际压缩文本按顺序写入 `backtest_result_chunks`，读取时透明拼接。旧数据中的 `result` 子文档只作为兼容读取字段。交易、权益曲线、信号和质量报告仍以独立集合为主。必须记录：

- `dataset_id`
- `strategy_name`
- `strategy_version`
- `snapshot_type`
- `config_hash`
- `random_seed`
- `date_start`
- `date_end`
- `finished_at`
- `error_reason`
- `request`
- `resultCompressed`
- `resultChunked`
- `resultChunkCount`

### backtest_result_chunks

MongoDB 模式下保存在 `backtest_result_chunks` 集合，保存压缩后仍过大的 `backtest_runs.resultCompressed` 分块。每行包含 `backtestRunId`、`sequence` 和 `payload`，并通过 `(backtestRunId, sequence)` 唯一索引保证顺序与幂等。该集合只服务兼容完整结果追溯；页面明细仍优先读取归一化的交易、权益、信号和质量集合。

常规报告导出与页面展示不再以 `backtest_runs.resultCompressed` 或 `backtest_result_chunks` 作为首选明细源。默认路径应直接迭代 `backtest_trades`、`backtest_equity_curve`、`backtest_signals` 和 `backtest_quality_reports`，并在需要落盘时输出 `jsonl-bundle` 或流式 `json.gz`。兼容完整结果追溯时才回退到 `resultCompressed/resultChunked`。

### backtest_trades

MongoDB 模式下保存在 `backtest_trades` 集合，保存单次回测的成交和持仓生命周期明细。它是回测报告交易列表的主数据源，不进入 Supabase、`sync_outbox`、push/pull 或 failover 链路。导出热路径按 `backtestRunId + sequence` 升序迭代读取。

### backtest_equity_curve

MongoDB 模式下保存在 `backtest_equity_curve` 集合，保存单次回测权益曲线，按时间升序供图表读取。它不进入 Supabase。导出热路径按 `backtestRunId + sequence` 升序迭代读取。

### backtest_signals

MongoDB 模式下保存在 `backtest_signals` 集合，保存 RankTrend 信号诊断、候选分层和市场状态。信号诊断不能当作真实成交列表使用，交易列表必须读取 `backtest_trades`。大报告导出默认按 `backtestRunId + sequence` 升序流式读取，不再先聚合成单个超大 Python dict。

### backtest_quality_reports

MongoDB 模式下保存在 `backtest_quality_reports` 集合，保存样本覆盖率、质量门禁和研究等级。质量报告必须显式表达 `passed`、`severity` 和结构化原因，不能用空对象表示通过。

### hotlist_sentiment

MongoDB 模式下保存在 `hotlist_sentiment` 集合，保存热榜情绪研究输入。唯一业务键是 `datasetId + snapshotType + tradingDate + slotTime`（2026-09-06 起四键；文档 `_id` 为 `{dataset}:{type}:{date}` + EOD 无后缀/槽位 `:{slot}` 后缀），默认 `snapshotType=half_hour`。槽位文档 `slotTime` 为 "HH:MM"，日终终值为 `slotTime="EOD"` 哨兵行。字段包括 `stage`、`riskLevel`、`confidence`、`metrics`、`turnover`、`signals` 和 `warnings`。历史回填（`backfill(mode="slots")`）、collector 每槽挂载和日终调度都必须复用同一字段合同，不得用临时简化口径生成参与回测的 `stage/riskLevel`。

2026-09-15 修复口径：所有 EOD 写口（盘后 `after-market-once`、历史回填 `run_for_date`/`run_for_date_slots`、读口 lazy compute `_compute_and_persist`）统一执行 golden displayStatus join（`snapshot_analysis` → 行级 `displayStatusStage` 等标记）并注入 `frame.limitSummary` 全市场证据——此前盘后任务用无 join 的旧口径每日覆盖 EOD 文档，导致 `statusSourceCounts=displayStatus 0`、面板「全池状态结构」六格全 0。EOD 市场证据取帧口径：最新帧 `limitSummary` 无有效内容时回退当日最近有效槽位（收盘后涨停/炸板池数据不再变化），回退来源写入 `warnings`（fail-visible）；displayStatus join 仍锚定最新帧。修复工具：`python -m backend.cli hotlist-sentiment-recompute --trading-date <date> --apply`（自动备份旧文档到 `hotlist_sentiment_recompute_backup`）。

2026-09-15 盘中重构（同日，根因级）：采集主链 `_run_post_persist_chain` 每槽同步执行 analyze → 槽位情绪 → 当日 EOD 刷新（见写入路径一节）——槽位文档与 EOD 随每帧落库即为 golden 口径，不再依赖读口 lazy compute 补算。读口 `ensure_series` 对最新交易日保留兜底刷新：EOD 锚定帧落后于最新帧且最新帧 analyze 已就绪时重算（防采集链异常导致盘中显示滞留旧帧）；analyze 未就绪时保留旧文档不降级。

2026-09-25 根治（limitSummary/indices 脱离浏览器）：`frame.limitSummary` 与 `frame.indices` 此前取自前端写入 proxy 的 startup-bundle（`snapshotContext.marketData`，Redis TTL 300s），浏览器断供的槽位帧相应字段为空（2026-09-24 的 11:00/11:30/14:00/15:00 四帧，运行记录 `startup bundle missing`）——limitSummary 空触发情绪文档「全市场证据回退自 14:30 槽位」诊断，indices 空导致题材轮动引擎 `_market_change` 输入缺失。根治：采集 provider 列表新增 `ServerMarketEvidenceProvider`（`snapshot_collector/providers.py`），进程内直连 `market_proxy.limitup`（THS 涨停池/炸板池）构建同形 limitSummary（continuousBoards 连板分桶 + zhaban 炸板/封板率 + thsPools 透传，`source: "server-limitup"`），并经 `market_proxy.indices`（MarketOverviewService，akshare-sina）构建 indices（sh/hs300/zz500/zz1000 涨跌，键位对齐原浏览器）；经 `MarketFactBundle.limit_summary/indices` 传入派生层，`build_ingest_payload` 中服务端产物**优先**于浏览器 bundle 原料（后者仅作服务端失败时的回退）。zhaban/failedCount 等计数在 `poolCounts` 缺失（历史日期查询）时按池内 items 派生，禁止把「取不到」伪装成 0。帧级 `moneyFlow`/`sentiment` 为遗留键（无下游消费方 / market_regime 仅对照），不从服务端重建。单元测试：`tests/test_server_limit_summary.py`。
2026-09-16 P2 增补：`jump.events[].direction` 合同为 `'surge' | 'collapse' | 'hold'` 三值——`'hold'` 是 `_confirm_jump`（2026-08-19 P0-1）对未获价格/量能确认的跳动的同步降级态（events 与外层 direction 口径一致），**不是**枚举缺失；消费方遇到 `'hold'` 必须按未知方向中性渲染，不得猜测涨跌正负号。RankTrendPanel「最近排名跳动」小节消费 `jump.events` 明细，风险条透出 `risk.overheat/divergence` 两轴（score+signal）。
2026-09-16 P3 增补：观察详情弹层（`RankTrendObservationPanel`）新增「因子全景」track（`ObservationTrack` 扩型 `'factors'`，窗口 1 帧），消费 `observation` 深层子字段（priceMomentum / atrMeanReversion / amountRatio / priceRankDivergence，单轴缺数据显示「缺数据」行，不隐藏轴的存在）与 `meta.marketPercentiles`（市场 P50/P70/P85 参考表，缺失整块隐藏）。打开面板时若 DataLayer 该股尚无完整 analyze 产物，先补一次单股 remote analyze（与 RankTrendPanel 同路径），失败不阻断面板加载。

2026-09-16 增补：`hotlist_sentiment` 文档 `metrics.transitionCounts` 承载阶段迁移分布——displayStatus join 同步注入 `cycle.transition`（行级 `cycleTransition`），纯函数 `build_transition_counts` 只统计 golden join 行并按次数降序；fallback 行不计入，避免旧口径混入迁移分布。前端 Dragon Breath「日内情绪轨迹」消费（迁移预警条），RankTrendPanel 经 `loadSnapshotAnalysis`（`snapshot_analysis` 历史回放，2026-09-16 首次接入前端）消费「昨日同时点对比」。

### trade_journal

MongoDB 模式下保存在 `trade_journal` 集合，承载候选池、交易池和真实历史交易日志三类语义：

- `tradeType=thesis`：候选池 thesis 记录，是交易池二次筛选的来源。
- `tradeType=trading_pool`：交易池 V2 持久化记录，通过顶层 `candidateEntryId` 指向来源 thesis，并在 `signalsSnapshot.tradingPool` 保存当前状态、决策、原因、信号快照和 `lastRecomputedAt`。
- `tradeType=entry/exit`：真实历史交易日志，只表示实际买卖。

交易池记录不得反向改写候选池 lifecycle，也不得创建真实 `entry` 交易记录；`已介入` 只是交易池工作台确认态。

### optimization_runs

MongoDB 模式下保存在 `optimization_runs` 集合，保存一次优化实验及候选参数列表。优化不是覆盖默认参数的动作，而是产生可验证候选；任何优化结果都不得自动写回策略、API、CLI 或前端默认参数。

必须记录：

- `dataset_id`
- `strategy_name`
- `strategy_version`
- `snapshot_type`
- `config_hash`
- `random_seed`
- `method`
- `status`：`running`、`completed` 或 `failed`
- `request_json`
- `result_json`

### ThemeTrend 研究结果

V12 Phase 1 已落地 ThemeTrend 专用研究归一化表，写入 `quant_board_research.db`：

- `theme_factor_frames`：单帧题材因子快照，记录每个快照时刻的题材强度、动量、扩散、资金、龙头、联动、拥挤、持续性、轮动状态、生命周期和质量标记。
- `theme_stock_exposures`：单帧股票-题材暴露快照，记录每只股票在特定题材中的角色、得分、暴露权重、贡献度和风险惩罚。
- `theme_signals`：单帧题材信号，记录每个题材的策略信号（mainline/expansion/ignition/risk/reduce/watch）、风险类型和生命周期。
- `theme_quality_reports`：数据集级质量报告，记录门禁结果（passed/severity/researchGrade）、问题清单、警告清单和统计信息。

以上表均保留完整溯源链：`dataset_id`、`snapshot_id`、`snapshot_type`、`trading_date`、`slot_time`、`strategy_version`、`config_hash`、`random_seed`。

`theme_factor_frames` factor 文档自 2026-09-03 起携带 `heatLevel`（0-100 rank 百分位相对分，缺失 `null`）与 `heatFactorVersion`（热度口径标记）；热度解释统一走 `backend/analysis/theme/heat_level.py` 共享模块（`resolve_heat_level`），trend/momentum/rotation/backtest 消费点均已接入。实施记录见 `docs/theme-rotation/2026-09-03-heatlevel-persistence-migration-implementation.md`。

V12 后续 Phase 中，ThemeTrend 和 Theme Confluence 回测/优化仍复用现有 `backtest_runs`、`backtest_trades`、`backtest_equity_curve`、`backtest_signals`、`backtest_quality_reports` 和 `optimization_runs`。通过 `strategy_name=theme_trend_candidate` 或 `strategy_name=theme_confluence_candidate` 区分研究链。

首批不为 ThemeTrend 建 Supabase 同步链；所有 ThemeTrend 研究表归属 `quant_board_research.db` local-only 链路，不写入 `sync_outbox`。

### research SQLite 清理边界

历史回测清理只作用于 `quant_board_research.db`。前端“删除本次回测”、`DELETE /api/backtests/{run_id}` 和 CLI `delete-backtest` 会按固定顺序显式删除 `backtest_trades`、`backtest_equity_curve`、`backtest_signals`、`backtest_quality_reports`，最后删除 `backtest_runs`，不依赖 SQLite 外键级联。

批量清理通过 `research-cleanup-preview` / `research-cleanup` 或 CLI `cleanup-research` 执行，默认只清理 30 天以前的 completed 回测，并按 `dataset_id + strategy_name + strategy_version + snapshot_type + config_hash + random_seed` 分组至少保留最近 10 条。该能力不会删除 `quant_board_snapshots.db` 的正式快照事实，不会写入 `sync_outbox`，也不会同步到 Supabase。

在线 API 删除后只允许执行 `PRAGMA wal_checkpoint(TRUNCATE)`；真正收缩 SQLite 文件的 `VACUUM` 只能由 CLI 显式传入 `--vacuum` 执行，避免前端操作长时间锁库。

### sync_outbox

保存主库写入成功但 Supabase 镜像尚未确认的补偿同步任务。它只服务 SQLite 主库 + Supabase 备份库并行策略，不改变业务主链；详细语义以 [database-migration-plan.md](database-migration-plan.md) 为准。

当前支持的 `op_type`：

- `dataset_bundle`
- `snapshot_ingest`

状态语义：

- `pending`：SQLite 已成功写入，尚未确认 Supabase 镜像。
- `retry`：Supabase 镜像失败，等待 `next_retry_at` 后由 `push-backup` 重试。
- `done`：Supabase 已确认。
- `failed`：达到重试上限，需要人工检查 `last_error`。

后台自动同步：

- 默认关闭，需要设置 `QUANT_BOARD_AUTO_SYNC_ENABLED=true`。
- 启动后只调用 outbox 推送口径，不自动执行全量 `push-backup`。
- 设计目的只是补偿 Supabase 短暂不可用后的待同步业务对象，不承担历史大批量迁移。

## 配置来源

建议配置分三层：

1. 项目默认值：代码里的保守默认，例如 `snapshot_type=half_hour`。
2. YAML 配置：`config/*.yaml`，用于本地实验。
3. 请求参数：API/CLI 显式传入，优先级最高。

所有最终执行配置都要写入 `request_json`，并用稳定 JSON 计算 `config_hash`。

数据库相关环境变量：

| 变量 | 说明 |
| --- | --- |
| `QUANT_BOARD_SNAPSHOT_DATABASE_URL` | SQLite 快照事实库连接串，默认是 `quant-board/data/warehouse/quant_board_snapshots.db` |
| `QUANT_BOARD_RESEARCH_DATABASE_URL` | SQLite 研究库连接串，默认是 `quant-board/data/warehouse/quant_board_research.db` |
| `QUANT_BOARD_THEME_DATABASE_URL` | SQLite 题材映射主库连接串，默认是 `quant-board/data/warehouse/themeDATA.db` |
| `QUANT_BOARD_DATABASE_URL` | 旧兼容变量；如果指向 legacy `quant_board.db` 会被忽略，应改用上面两个双库变量 |
| `SUPABASE_URL` | Supabase 项目 URL |
| `SUPABASE_SECRET_KEY` | 后端专用密钥，禁止放入 `VITE_` 前端变量 |
| `QUANT_BOARD_ENABLE_SUPABASE_BACKUP` | 是否启用 Supabase 备份镜像，默认按 Supabase 配置自动启用 |
| `QUANT_BOARD_ENABLE_BACKUP_READ_FALLBACK` | 是否启用备份读回退，默认跟随备份镜像 |
| `QUANT_BOARD_BACKUP_TIMEOUT_SECONDS` | Supabase 请求超时时间 |
| `QUANT_BOARD_AUTO_SYNC_ENABLED` | 是否自动推送到期 outbox，默认关闭 |
| `QUANT_BOARD_AUTO_SYNC_INTERVAL_SECONDS` | 自动同步间隔，默认 60 秒 |
| `QUANT_BOARD_AUTO_SYNC_INITIAL_DELAY_SECONDS` | API 启动后首次同步延迟，默认 10 秒 |
| `QUANT_BOARD_AUTO_SYNC_BATCH_SIZE` | 单轮自动同步批量，默认 50 |
| `QUANT_BOARD_SNAPSHOT_COLLECTOR_ENABLED` | 是否启用后端快照采集器，默认 `false` |
| `QUANT_BOARD_SNAPSHOT_COLLECTOR_DATASET_ID` | 采集器写入目标数据集 ID，默认 `dragonboard_backend_shadow` |
| `QUANT_BOARD_SNAPSHOT_COLLECTOR_TYPES` | 采集器覆盖的快照类型，逗号分隔，默认 `half_hour,daily` |
| `QUANT_BOARD_SNAPSHOT_COLLECTOR_POLL_MS` | 采集轮询间隔（毫秒），默认 1000 |
| `QUANT_BOARD_SNAPSHOT_COLLECTOR_CLOSE_GRACE_MINUTES` | 收盘后宽限采集分钟数，默认 5 |
| `QUANT_BOARD_SNAPSHOT_COLLECTOR_PROXY_BASE_URL` | proxy-server 基础 URL，默认 `http://127.0.0.1:3000` |
| `QUANT_BOARD_SNAPSHOT_COLLECTOR_BRIDGE_BASE_URL` | python-bridge 基础 URL，默认 `http://127.0.0.1:8765` |
| `QUANT_BOARD_SNAPSHOT_COLLECTOR_PROVIDER_TIMEOUT_MS` | 数据源请求超时（毫秒），默认 30000；覆盖 `proxy-server` EastMoney quote fallback 的慢请求窗口 |
| `QUANT_BOARD_SNAPSHOT_COLLECTOR_POOL_SOURCE_MODE` | 采集池来源模式，默认 `autonomous`（每槽直连 market_proxy 实时合并八平台热榜为主池，bundle 只供 snapshotContext），可选 `bundle_first`（bundle 为主池的旧行为）；改后重启采集进程生效 |
| `QUANT_BOARD_THEME_HEAT_BATCH_SIZE` | 腾讯题材基础行情批大小，默认 50 |
| `QUANT_BOARD_THEME_HEAT_MAX_CONCURRENCY` | 腾讯批次最大并发，默认 3 |
| `QUANT_BOARD_ANALYZE_MAX_CONCURRENCY` | `/api/ranktrend/analyze` 全局 golden 计算并发上限，默认 2；per-key 单飞在此基础上保证同 key 只算一次 |
| `QUANT_BOARD_THEME_HEAT_CACHE_TTL_SECONDS` | 全市场题材热度缓存秒数，默认 300 |
| `QUANT_BOARD_THEME_HEAT_FAILED_BATCH_RETRIES` | 失败批次重试次数，默认 1 |
| `QUANT_BOARD_THEME_HEAT_QUOTE_COLLECTION_TIMEOUT_MS` | 腾讯全市场行情整次采集预算，默认 90000 毫秒；超时后剩余批次记为失败并进入覆盖率门禁 |
| `QUANT_BOARD_THEME_HEAT_FUND_COLLECTION_TIMEOUT_MS` | 东财资金整次采集预算，默认 30000 毫秒；超时后资金字段按 null 降级 |
| `QUANT_BOARD_THEME_KPL_HOTNESS_REFRESH_SECONDS` | KPL 题材个股人气后台刷新周期（下限 60 秒），默认 600；热度口径见 `theme-rotation/2026-09-02-kpl-hotness-formula-migration.md`。缓存线程由 `get_theme_heat_service()` 工厂创建时即启动（幂等，mongodb 模式），lifespan 启动/停止做对称双保险 |
| `QUANT_BOARD_SNAPSHOT_COLLECTOR_ALLOW_LIVE_DATASET` | 是否允许写入 live 数据集，默认 `false` |

存储和同步配置的语义变更属于 API/运维合同变更，必须同批更新 [database-migration-plan.md](database-migration-plan.md)、[api-cli.md](api-cli.md) 和 [AI_COLLABORATION.md](AI_COLLABORATION.md)。

## 策略边界

首期策略名建议固定为：

```text
rank_trend_candidate
```

V12 拟新增策略名：

```text
theme_trend_candidate
theme_confluence_candidate
```

策略只消费 Python rankTrend 输出，不直接依赖 dragon-board UI、前端事件或浏览器全局对象。

ThemeTrend 策略消费 Python ThemeTrend 输出和标准快照事实；共振策略以 RankTrend 候选为主，ThemeTrend 只辅助候选排序、置信度、拥挤风险降级和解释，不得绕过 RankTrend 独立制造买入信号。

`src/services/strategyBacktest` 的历史职责归并到 Python 后端：

- 快照回放与样本质量：`backend.data.repository`、`backend.data.quality_gate`
- RankTrend 回放：`backend.analysis.ranktrend.engine.RankTrendPythonEngine`
- 后验分布与 forward validation：`backend.core.backtest.OutcomeEvaluator`
- 交易模拟与撮合：`backend.core.backtest.TradeSimulator`
- 回测编排：`backend.core.backtest.BacktestEngine`
- 参数优化：`backend.optimization` 独立模块调用回测引擎执行 trial，并负责搜索方法、目标函数和实验记录

策略输出不等于交易指令。它应至少包含：

- 候选分层：`A_MAIN`、`B_IGNITION`、`C_CROWDED`、`D_EXIT_RISK`、`N_NEUTRAL`
- 建议动作：`focus`、`watch`、`hold`、`avoid`、`exit_watch`
- 风险解释
- 样本质量

交易执行由回测引擎根据入场/离场规则统一处理。

## 快照类型原则

默认：

```text
snapshot_type = half_hour
```

支持：

- `half_hour`：首期默认和主要验收口径。
- 上海盘后固定价格交易延长到 `15:30`：`quarter_hour` 单日 19 槽（新增 `15:15`）、`hourly` 仍为单日 5 槽、`daily` 的唯一终值槽从 `15:00` 调整为 `15:30`。`half_hour` 曾为 11 槽（含 `15:30`），**2026-09-11 起收敛为 10 槽（止于 `15:00` 收盘定格）**：15:30 收盘定格值只由 `daily` 采集，避免与 daily 终值重复。四类槽位均由同一调度、审计和回填合同生成。
- 交易日只由 python-bridge 的 `mootdx` 上交所日历确认；前端与 QuantBoard 均通过 `GET /api/calendar` 使用该结果。日历不可用时必须报告未知/暂停，禁止用周末或工作日推测。交易时段统一以 `15:30` 为盘后固定价格交易结束，`15:31` 后才视为当日收盘完成。
- `quarter_hour`：显式选择的可选研究口径。
- `hourly`、`daily`：可导入和诊断，首期不作为主回测默认。

禁止：

- 在 API、CLI、前端里把 `quarter_hour` 写成默认。
- 在 API、CLI、前端里绕过 QuantBoard 后端另做根项目回测入口。

## 可复现性

同一组输入应能得到同一结果：

- 相同 `dataset_id`
- 相同 `snapshot_type`
- 相同日期区间
- 相同策略版本
- 相同参数
- 相同 `random_seed`

若结果不同，要优先检查排序稳定性、浮点舍入、缺失字段默认值、随机数来源和数据导入顺序。

## 错误处理

所有核心服务返回结构化错误：

```json
{
  "ok": false,
  "error": {
    "code": "QUALITY_GATE_FAILED",
    "message": "样本不足",
    "details": {
      "required_sample_count": 30,
      "actual_sample_count": 12
    }
  }
}
```

不要用空数组、空报告或 `0` 指标假装成功。

## 首期非目标

- 不接实盘交易。
- 不做自动下单。
- 不把优化结果自动写回 dragon-board、QuantBoard、API、CLI 或前端表单默认参数。
- 不在 Dragon Board 根项目重建回测模块。
- 不为了前端演示绕过 golden 校验和质量门禁。

## THSBigOrder 本地历史归档

双源归档统一位于 `quant-board/data/big-order`。proxy-server 的 Longhu archiver 写入 `longhu/<sessionDate>/<stockCode>.money0.json.gz`，其采集清单同根写入 `longhu/collect-list/`；`backend.services.market.ths_main_monitor_service.ThsMainMonitorService` 在 THS 上游成功刷新后写入 `ths/<sessionDate>/<stockCode>.json.gz`。

`backend.services.big_order_archive_service.BigOrderArchiveService` 是独立的只读文件适配层，供桌面端历史会话查看使用。它精确读取上述 Longhu 或 THS gzip 文件，验证归档中的 `sessionDate`、`stockCode`、`source` 和数据结构，再由 `/api/big-order/history` 返回原始归档。

该链路不写 MongoDB，不参与快照事实、RankTrend、回测或优化，也不扫描或回退其他交易日期。缺档和损坏必须结构化失败，避免把其他交易日的大单叠加到所选分钟线。

---

## 阶段多帧确认字段合同（2026-09-24）

`hotlist_sentiment` 文档新增三个字段：`rawStage`（本帧截面事实，`resolve_stage` 输出，唯一权威真值）、
`stage`（确认投影——当日「严格早于当前槽」的截面序列 + 本帧一次，重放 `stage_confirm.confirm_stage`
滞回；候选阶段连续 `confirmSlots` 槽复现才切换，默认 2）、`stageConfirmState`
（`pending` / `pendingStage` / `pendingSince` / `confirmSlots` / `historyStatus`，枚举
complete / empty / legacy_fallback / unavailable）。`summary`/`riskLevel`/`confidence`/
`signals`/`warnings` 仍是本帧截面证据，不按确认阶段二次计算。

关键语义：EOD 与其锚定槽同帧只计一次（结果一致）；历史重算按当前槽因果截断，未来槽不得污染；
旧文档以 `rawStage ?? stage` 兼容读取（`legacy_fallback` 计数进 `diagnostics`）；
EOD 双形态排除（日级 `_id` 与 `slotTime="EOD"`）；独立轨道降级（`stageShares` 缺失不影响
阶段序列，反之亦然）。

读写与回退：四个生产写口（lazy compute、`compute_and_upsert_for_slot`、`run_for_date`、
`run_for_date_slots`）与 `/api/hotlist-sentiment/ingest` 共用同一投影；ingest 未提供确认字段时
不伪造（`exclude_none`）。series/slots 响应合同变化已升 Redis 缓存版本 `v2`（共享常量
`_HOTLIST_SENTIMENT_CACHE_VERSION`）。回退：`HOTLIST_STAGE_CONFIRM_SLOTS=1` 逐槽等价
（`stage == rawStage`），非法配置回裁决默认 2 并落诊断；不删除任何历史字段或文档。

## 路线 B 连续情绪评分（2026-09-30）

EOD 档位主定义已从布尔级联切换为**连续评分驱动**（设计 `docs/superpowers/specs/2026-09-30-emotion-score-design.md`（仓库根路径，下同）
v3 + 审计 `2026-09-30-emotion-score-audit.md` + 校准 `2026-09-30-emotion-score-calibration.md`；迁移与典型日对照
`docs/hotlist-jev/emotion-score-migration-report.md`）：

- **判档来源**：`emotion_score.compute_emotion_score`（8 维等权连续分 0-100，jev 聚合口径 1068 槽实测校准，
  缺维跳过权重归一化）→ `map_stage`（≥75 高潮 / 60-75 发酵 / 40-60 启动 / <40 按当日斜率分退潮·冰点；
  高潮压制条款已删除）→ 分数域确认（复用 `stage_confirm.confirm_stage` 滞回，confirmSlots 语义不变）。
- **字段合同**：`rawStage`=本帧映射档位（含斜率；证据全缺时 null——方案 B 不伪造档位）；`stage`=确认投影；
  新增 `emotionScore` 子文档（score/dims/skippedDims/computedAt/slope/version，可分解审计；其中
  `stageCandidate` 与 rawStage 同值）与 `legacyCascadeStage`（旧级联截面对照面，`resolve_stage` 函数保留不删）。
- **斜率**：`_collect_intraday_state.scorePoints` 因果收集当日早槽 `emotionScore.score`，slope=上一有效槽差；
  prev 缺失（首槽不标）落 `emotion_slope_unavailable:prev_score_missing` 诊断；score 全缺落
  `emotion_score_unavailable:slot=<槽位>` 诊断且确认序列跳过该槽（含 historyStatus=unavailable
  分支，禁字符串 "None"）。
- **evidence 取数降级**：写口的 analysis_by_code/昨日同期总额读取失败降级为空 +
  `emotion_evidence_load_failed:*` 诊断，不阻断写库（部分来源失败仍落档，fail-visible）。
- **写口与缓存**：四个写口 evidence parts（yesterday_rows 复用 previous_day_stocks；analysis_by_code 与昨日同期
  总额复用 jev 服务层取数）共用同一投影；series/slots 缓存版本 `v3`；ingest 白名单含
  `emotionScore`/`legacyCascadeStage`（禁止静默丢弃）。
- **历史与回退**：113 交易日 1182 文档已全量重算（新口径，幂等脚本 `backend/operations/emotion_score_recompute.py`）；
  回退 = 调用点切回级联 + 历史 stage 从 `legacyCascadeStage` 重算恢复。策略层消费不变（`risk.py stage_adjust`
  仍读五档枚举），regime 影响量化见 `docs/hotlist-jev/emotion-score-regime-diff-report.md`（EOD 层 meanDiff +2.44，
  68% 天数受影响）。校准重校准触发条款见设计 v3 §9。

## jev 热榜情绪观察轨道（2026-10-08）

独立观察轨道（方向重置版设计见 `docs/hotlist-jev/hotlist-jev-emotion-observe-design.md`）：
Cloudflare `typesafe/jev` 从**纯原始市场证据**（帧 limitSummary/indices + 行 pctChange/zlje/rank/reason +
displayStatus 生命周期 + 昨日承接，**零规则五档输出**）回答两问——`frame_stage`（仅当前帧五档判定）与
`sequence_stage`（当日已落库连续帧序列判定，half_hour 10 槽）；附温度/拥挤描述性 score；daily 15:30
快照落库后固定日级总体（`day_stage`/`day_pattern` 七类/日级分数）。零预测问（questionsRaw 落库可审计）。

落库 `hotlist_jev_sentiment`（`_id={dataset}:half_hour:{date}:{slot}` / `...:eod`，kind slot/eod，
status ok/degraded/no_data 三态）。采集链第 4 步挂接（`_run_post_persist_chain`，gate
`JEV_SENTIMENT_ENABLED` 默认关，失败只记 warning 绝不阻断采集）；手动 `POST /api/hotlist-jev/evaluate`
不受 gate 限制；读口 `GET /api/hotlist-jev/series`（v1 无缓存）；回放 runner
`backend/operations/jev_sentiment_replay.py --days 3`（origin=replay，token 走 `JEV_CF_TOKEN` 不入仓）。
前端 HotlistEmotionPanel 顶部并列 jev 判定 + 逐槽区块 + 日级总体（只读展示不进信号）。
与规则轨道是**并列观察者**（无预设权威，裁决=用户盘中论证），已登记单一事实源双源表。

## 板块主数据治理链（2026-12-19）

单一事实源：板块名与成员以主数据四集合（`sector_master` / `sector_master_alias` / `sector_master_snapshot` /
`sector_master_audit`）为准，合同见 `docs/hotlist-jev/sector-master-data-preregistration-20261219.md`。
分层：规则纯函数 `backend/analysis/theme/sector_master_rules.py`（成员定源、归一、重名择一、时效）；
来源适配 `backend/services/theme/sector_master/sources.py`（只读镜像，业务链不得直读镜像集合，由
`backend/data/collections.py` 允许清单扫描钉住）；治理服务 `backend/services/theme/sector_master/`
（store / proposals / review / builder / resolver / qa / publish / scheduler）；CLI `backend/operations/sector_master.py`。
读口统一走 `resolver`（只认 active 别名，不做运行时模糊兜底）；读数原语单源
`backend/analysis/hotlist/sector_readings.py`。消费链切换（P4–P5）按合同 §10 执行，切换前旧链照旧。
