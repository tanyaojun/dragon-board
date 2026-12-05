# 竞价龙头链盘前催化第 3 源：KPL 文章栏目【盘前机会早知道】预登记（2026-11-30）

> 状态：**已获用户需求实施**（2026-11-30 会话；同轮落地采集/存储/调度/消费/文档全链）。
> 性质：**纯语料供给扩充**，题面 hash（`QUESTION_SET_HASH_AUCTION_LEADER` = vA7
> `6a02fc6fcf53`）全程不动；AMMO 戳换代 `2026-11-28b` → `2026-11-30a`。
> 一切自动化测试 mock jev / 零网络（AGENTS §1.2-7）；真实 HTTP 仅限本文登记的探针。

## 0. 背景与用户需求

- 用户需求（2026-11-30，附 KPL App 截图）：定位 KPL App 推荐页【盘前机会早知道】栏目
  的订阅入口，增加采集订阅，作为竞价龙头打标链语料文本。
- 红线 9 纪律：先读破译源码，探针只验证源码假设（本轮 4 发，全部命中，无盲猜探针）。

## 1. 入口定位（反编译源码 + 探针实锤）

**该栏目不是 socket 订阅，也不在原生文章中心**：

1. 全反编译树（c2_src/main_src/jadx_out_signsvc 等）字面量搜「早知道」零命中（栏名是
   服务端下发数据）；项目代码/文档此前从未接过该内容源。
2. 原生文章中心（`c2_src .../newindex/article/**`，`ox0.s5().L` →
   `ForumsMsgJX/GetTagList`）探针第 1 发证伪：仅 8 页签（全部/早报/复盘/研报/策略/
   精品/资料/收藏），无本栏目。
3. 截图页真身 =【发现】页「文章」页（`main_src .../discovery/ui/fragment/
   RecommendArticleFragment.java`）：页签 = 服务端下发的**栏目**（`ArticleColumnsEntity`，
   `Tag` 字段渲染 NEW/HOT 角标——截图红 HOT 即 `Tag=2`），由
   `AllColumnsPresenterImpl.P → ox0.s5().G` 拉取。
4. 栏目列表端点（`ox0.G` → `j00.D1("ForumsMsgColumn", "GetList", "Index", st)`）探针
   第 2 发命中：10 栏目与截图逐一对应；**【盘前机会早知道】= ColumnID 11**。
5. 栏目文章列表端点（`ox0.d0` → `j00.H`：`ForumsMsgColumn/GetInfo` + `ColumnID/st/
   Index/PreIndex`）探针第 3 发命中：15 条与截图同序；列表项仅 Title + ~50 字
   ZhaiYao 摘要（截断导语）。
6. 正文端点（H5 页 `apppage.longhuvip.com/w21/community/PContent2.html` 的
   `PContent2.js ReqContent()`：`ForumsMsgJX/GetInfo` + `MsgID/Tag=1`）探针第 4 发
   命中：`Msg.Content` 返回全文 HTML；本栏目已订阅态（`CSub=1`、`BtnStr.Open=1`）
   全文可读。

探针预算与证据：4 发（间隔由 `_post_form` 全局 ≥2s 保障），样本归档
`data/backups/kpl-article-{,column-,detail-}probe-20261130.json`（gitignored）。

## 2. 协议合同（单一事实源 = 本节）

- 域名 `https://apparticle.longhuvip.com/w1/api/index.php`（`ApiConfig.API_ARTICLE`，
  `le0.n()` 默认值）；凭据/五件套走 `KPL_APP_BASE_PARAMS` 公共出口（禁另拷）；
  公共参数按 2026-11-30 探针组合（apiv=w48 / VerSion=6.3.20.2 / PhoneOSNew=1 / Red=0）。
- `c=ForumsMsgColumn&a=GetList&Index=0&st=15` → `{List:[{ID,Name,Orders,Focus,...}],
  Vote, errcode}`；栏目发现**按栏目名精确匹配**（`find_target_column`），不硬编码 ID
  （服务端栏目集可增删）。
- `c=ForumsMsgColumn&a=GetInfo&ColumnID=11&st=15&Index=0&PreIndex=0` →
  `{Base(栏目卡), EvnArt, List:[{ID,Title,ZhaiYao,CreateTime,MsgType,Stock,...}]}`。
- `c=ForumsMsgJX&a=GetInfo&MsgID=<ID>&Tag=1` → `{Msg:{Content(HTML 全文),...}, CurTime,
  LikeMsg}`；付费墙由 `BtnStr.Pay/Open` 承载（本栏目 Open=1 全文可读；若上游改为付费
  控制则 BtnStr 如实落库、contentText 缺席=缺席，不伪装）。
- 发布节奏（11-30 实测样本）：早刊 07:31、晚刊 20:30、午后补充 16-18 点；落在
  [T−1 15:00, 09:26) 晨间窗内约 1-2 条/日。
- **写副作用接口不调用**：App 同页面的 `AddReadCount`、`ArtXT/ReaderCount`、
  `AddVote`、`AddShare`、`ForumsMsgColumn/AddFocusUser` 一律不发（只读 GetList/
  GetInfo；`MarkHasRead` 是客户端本地行为无网络请求）。

## 3. 实现（镜像 ths_flash 三件套先例）

- 协议层 `backend/operations/kpl_article_fetch.py`：fetch 三端点（`{ok, payload|error}`
  信封 + errcode 校验）+ parse（纯函数）+ `strip_html` + `find_target_column` +
  `_pytest_guard`（红线 7 硬护栏，同 kpl_stock_gene 先例）。
- 存储层 `backend/operations/kpl_article_store.py`：集合 `kpl_article`
  （`_id={ctimeDate}:{msgId}`，首见不覆盖、正文不可变）+ 计数 `kpl_article_calls` +
  覆盖档 `kpl_article_meta`；**消费窗口单一事实源 = `ths_flash_store.flash_window_epochs`**
  （re-export `article_window_epochs`，不另算）。
- 编排 `backend/operations/kpl_article_collect.py`：短路（meta ok 零 HTTP）→ 预算
  `KPL_ARTICLE_DAILY_CALL_BUDGET` 默认 8（每次 HTTP 前准入，列表 2 + 正文 3 × 上限）→
  栏目发现 → 栏目文章列表 → 窗内未入库条目逐篇正文（在库去重 + 单次尝试上限 3，
  单篇失败不连带）→ 幂等落库 → meta 覆盖档；总时限 240s 自行收尾落 meta（<
  子进程超时 300s，ths_flash 2026-11-21 事故同款防线）；单发硬帽 45s；失败 60s 退避
  重试一次（有限次）；`--dry-run` 完全只读；CLI stdout 复用共享标记。
- 调度：`_THEME_CORPUS_ATTEMPTS` 增两槽 `article1/2`（08:50 / 09:10，早刊 07:31
  发布首槽即覆盖）；collector 名 `kpl_article`；开关 `KPL_ARTICLE_COLLECT_ENABLED`
  默认开（=0 关闭）；`run_theme_corpus_collect_once` 分派 + 超时 300s；
  `sched._kpl_article_last` status 观测（status() 键 `kplArticle`）。

## 4. 消费（题材证据块第 4 可选节）

- `build_theme_evidence_block` 增 `include_article: bool=False`（镜像 include_flash）：
  True 时读同窗条目（[T−1 15:00, 09:26) 半开区间，CreateTime 显式在档 → 窗口过滤即
  防前视，无 morning 侧的 late 判定），正文锚优先 + 标题兑底匹配（`match_article_items`，
  同快讯口径），≤3 条 × 260 字，节名「盘前机会早知道（开盘啦）」；每条摘录取**锚所在段**
  （待判龙头股名段优先、板块关键词/命中共享锚段次之、正文无锚取开头；个股档传
  `leader_name`），不取文章开头——正文锚命中的条目开头常属其他题材节；超限时完整锚必在
  窗内、尾部删节以「…」披露（AMMO `2026-12-05c` 起）；返回
  `articleState`（ok/no_hit/missing/disabled）/`articleDate`/`articleHits`；缺席=
  整行零字；粗分桶（NOT_A_THEME）不参与；**不参与 evidenceMissing 三层门**（题面
  hash 冻结，补充供给非判据层变更）。
- 竞价两 builder（个股 `_label_one` / 板块 sector）传 `include_article=True`；
  corpusState 增 `articleState/articleDate`；证据读口
  `/api/hotlist-jev/auction-leaders` 旧档重建路径同传；`diagnose_theme_ammo_hits` 增
  `--include-article` 回放口径对齐；relay 页无 morning/flash 专门徽章（corpusState
  随原始 JSON 展示），前端零改动同口径对齐。

## 5. 失败模式（fail-visible 矩阵）

| 情形 | 行为 |
|---|---|
| 栏目列表失败 / errcode≠0 | meta failed + degraded，下一尝试槽拾取；链照常 |
| 栏目缺失（上游改名/下架） | `column_not_found` + observed 名单结构化留痕，meta failed |
| 单篇正文失败 | itemErrors 计数，其余条目照常落库；窗内未覆盖 → meta failed（下一槽在库去重只补缺） |
| 预算耗尽 | meta failed + budget_exhausted（覆盖状态可观察），零 HTTP |
| 上游改付费墙 | BtnStr 如实落库；contentText 缺席=缺席（不伪装全文） |
| 采集失败 | **绝不阻塞 09:26 打标**（articleState 披露，叙事零字） |
| 单只重跑 | corpusFrozen 复用晨间原件（既有防线不变） |

## 6. 测试（全 mock，零网络零 jev）

`tests/operations/test_kpl_article_collect.py`（24 用例：解析/窗口同源/幂等/预算准入/
短路/开关/单篇失败降级/第二槽补缺/栏目缺失/errcode 结构化/dry-run 只读/CLI 标记）；
`tests/hotlist/test_theme_event_digest.py` 增 8 用例（默认关零变化/正文锚渲染/标题兑底/
no_hit·missing/09:26 截止/粗分桶/匹配确定性）；槽位测试换代（11 槽）；
`test_jev_version_stamps.py` AMMO 戳换代。真实 HTTP 仅限 §1 已完成的 4 发探针。

## 7a. 双子代理复审修复记录（2026-11-30 同轮，code-review NEEDS FIXES + 审计 OK with notes）

| # | 级别 | 处置 |
|---|---|---|
| 1 | P1 | `_kpl_article_last` 只写不读且未初始化 → `__init__` 初始化 + status() 增 `kplArticle` 键 |
| 2 | P2 | collect_once 无外层意外异常兜底（meta 永缺风险）→ 镜像 ths_flash：步骤 1-3 包 try/except → 落 meta failed |
| 3 | P2 | 详情 Msg 缺 CreateTime 时落库被静默跳过仍计覆盖（伪装成功）→ 身份字段以列表行为准回填（列表行已过窗口校验） |
| 4 | P2 | 预算/时限中断被计成 itemErrors（语义混淆）→ `detail_stopped:{reason}` 中断语义，不计条目失败 |
| 5 | P2 | schedule.py 超时注释算术错（270s 低估）→ 更正为名义最坏 5×90≈450s、由 240s 总时限兜底 |
| 6 | P2 | find_target_column Orders 字符串序（两位数错排）→ 数值序 |
| 7 | P2 | articleCoverage 透传缺失（对照 flashCoverage 不对称）→ digest 读 meta 透传 {state,listed,itemErrors,fetchedAt}，corpusState 两 builder 增键 |
| 8 | P2 | 测试镜像补齐：预算中途准入/退避重试成功/单发硬帽超时/恰 09:26 边界/CreateTime 回填/接线源码锁/guard 回归（collect 15→24 例）；digest 增 contentText 缺失标题兑底；hygiene 增文章节渲染/缺席两条 |
| 9 | P2 | 槽位测试 docstring「九槽」→11 槽；RETRY_MAX 死常量删除 |
| 10 | 披露 | 预登记 §3「列表 2+正文 3」算式口径更正：最坏尝试名义 2+2+3×2=10 发，预算 8 由每次 HTTP 前准入硬帽（行为不变）；首见不覆盖=上游更正不自动刷新（与 ths_flash 同款设计，更正须人工删档重采） |

审计通过项（不再复述）：三方文档无漂移、红线 7/8/9/10 合规、窗口单一事实源、题面 hash 冻结。

## 8. 验证命令

```powershell
cd quant-board
.\.venv\Scripts\python.exe -m pytest tests/operations/test_kpl_article_collect.py `
  tests/hotlist/test_theme_event_digest.py tests/snapshot_collector/test_theme_corpus_slots.py `
  tests/hotlist/test_jev_version_stamps.py tests/operations/test_ths_flash_collect.py `
  tests/operations/test_jiuyan_morning_collect.py tests/operations/test_auction_leader_label.py `
  tests/api/test_auction_leader_route.py tests/hotlist/test_narrative_hygiene.py
# 再跑全量 pytest（HEAD 既有失败基线见 auction-preopen-catalyst-preregistration §7）。
```
