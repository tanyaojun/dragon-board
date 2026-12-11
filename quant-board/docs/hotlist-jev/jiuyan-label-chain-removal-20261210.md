# jiuyan→jev 投喂打标链拆除（2026-12-10 用户裁决）

## 裁决

jiuyan 链以后**只下载涨停数据**（`jiuyan_action` final 落库 + mark.dat 打标同步 +
17:00 预检补齐），**不再投喂 jev、不再做个股驱动打标**。

## 拆除范围（同轮实施）

| 拆除项 | 位置 |
| --- | --- |
| 盘后链 `jiuyanLabel` advisory 步（子进程 `jev_label_jiuyan --start/--end` 当日全量个股投喂） | `backend/operations/schedule.py`（`_run_jiuyan_label_step` 删除，steps/results 去键） |
| 单股复跑 API `POST /api/hotlist-jev/limitup-labels/rerun`（真实 jev ≈2K tokens/次） | `backend/api/hotlist_jev_limitup_routes.py` |
| 涨停复盘页日志详情卡【重跑】按钮及 `labRerun` | `backend/relay_page/static/js/shared-ui.js`、`leaders-tl.js` |
| 对应测试 | `tests/platform/test_operations_schedule.py`（5 个用例删除 + 步序断言更新）、`tests/api/test_limitup_label_rerun.py`（整文件删除） |

## 保留面

- **采集链全保留**：`jiuyan_collect/fetch/auth/store/mark_sync/morning/theme` +
  盘后链预检 `run_jiuyan_preflight`（预检语义从「打标前完整性保障」收敛为「下载完整性保障」，
  探针对账与幂等重采行为不变）。
- **历史读口与存档**：`hotlist_jev_driver_labels` 历史档不删；`GET /limitup-labels` 读口、
  `phase_stock_matrix`、`sentinel_divergence`、`theme_leader_ammo` 等消费方不动——新交易日
  无新档，读口按既有 degraded 语义展示（fail-visible）。
- **runner 模块保留为手动/回填 CLI**：`backend/operations/jev_label_jiuyan.py` 仍在 6 个
  历史回填脚本（backfill_leader_wzs / backfill_theme_cycle / backfill_pulse_frames /
  jev_relay_band_diagnostic / sector_agg_replay / sector_agg_churn_audit）的引用面上，
  不在任何调度/API 上，不跑不烧 token。
- **`phaseBand` 步不动**：日级相位哨兵（1 call/日，Q5 盘面档位题），哨兵/分带链消费，
  非个股打标；是否随投喂停摆另议。

## 生效语义

2026-12-10 收盘后起，盘后链不再产出新的个股驱动打标档；当日 jiuyan 名单下载与
mark.dat 同步不受影响。

## 追加裁决（同日）：midday 午盘采集拆除（2026-12-10 用户裁决）

12:05 午盘采集槽同步拆除，只保留 15:35 final 收盘后采集：

- `backend/snapshot_collector/scheduler.py` `_JIUYAN_ATTEMPTS` 去除 `(12:05, midday)`，
  只保留 `(15:35, final)`；17:00 预检补齐语义不变；
- **数据集已 drop**：`jiuyan_action` 46 条 `updateKind=midday` 历史档已先
  mongoexport 归档至 `data/backups/jiuyan_action_midday_20261210.json`（红线 4）
  后显式删除；集合内仅剩 `final` 档；
- 读口侧历史 midday 允许兜底 fallback（`allow_midday_fallback` 等历史档兜底路径）保留不动，
  数据集已空、不再产出新档；
- 手动/回填 CLI（`jiuyan_backfill --kind midday`、`cli.py --slot both`）保留为历史工具。
- ⚠ **生效前提（运维硬项）**：代码改动落盘后须重启 8001 采集器进程（经
  `tools\DragonBoardLauncher` 或 §4 命令），须在**下一交易日 12:05 前**完成——否则旧进程
  内存中的旧 `_JIUYAN_ATTEMPTS` 会在 12:05 向已 drop 的数据集重新写入 midday 档。
