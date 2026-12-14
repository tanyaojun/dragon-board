# 竞价龙头投喂一字板闸预登记（2026-12-08）

> 用户裁决（2026-12-08）：「在 09:26:00 冻结进入试盘池门禁前，增加一条门禁：当【竞价涨幅】
> 等于【开盘涨幅】，也就是集合竞价结束后一字板，没有买入机会，不进入 jev 投喂打标链。
> 竞价涨幅/开盘涨幅限制的判定要公告函数，不能写成硬编码。」
>
> 上位合同：[试盘池门禁预登记 2026-12-03](auction-leader-tomorrow-topic-mbl-gate-preregistration-20261203.md)
> （门禁次序与冻结语义）、[多源选股预登记 2026-11-30](auction-leader-multi-source-selection-preregistration-20261130.md)。

## 1. 判定（公告函数，单一收口）

- 公告函数 `auction_trial_gate.is_auction_open_lock(jj_pct, open_pct)`：竞价涨幅
  （`pct0915`，09:15 集合竞价撮合）== 开盘涨幅（`pct0925`，09:25 撮合终值）→ 一字板。
  容差为命名常量 `OPEN_LOCK_EQUAL_TOL = 1e-6`：仅吸收浮点表示差（0.01 元最小变动价位
  折算的涨幅步长对任意正常股价 ≥ ~6.7e-6，容差内相等 = 09:15→09:25 撮合价未移动）。
  任一涨幅缺席/非数值 → False（不可判不剔）。**调用点禁止内联硬编码阈值。**
- 闸函数 `auction_trial_gate.apply_open_lock_gate(rows, trial_rows) → (kept, excluded, meta)`，
  与试盘池门禁同构（纯库读零外呼）。
- 两列与龙头页/试盘页「竞价涨幅」「开盘涨幅」列同字段同源；`pct0925` 经
  `terminal_match_view` 单一收口——非终值来源行置 None → 不可判保留。

## 2. 生效面与顺序

| 路径 | 行为 |
| --- | --- |
| fresh（首跑，冻结前） | 人群装配后、试盘池门禁与冻结**之前**执行——被剔者不入冻结档（裁决原文）；全部被剔 → `skippedReason=open_lock_excluded_all` 终态（零调用、不冻结；确定性终态，重试不改变结果） |
| 冻结命中日 | 冻结人群不重判（冻结档=本闸生效后建立的门禁后快照） |
| codes 扩展行 | 同闸，披露嵌套 `openLockGate.extended` |
| frozen 收尾补投行 | 同闸，披露嵌套 `openLockGate.supplement` |
| dry_run | 同样执行并披露（预估人群=真实人群） |

- **全人群适用，手动源豁免**（2026-12-08 二次裁决）：含手动源的行不受本闸约束
  （用户自主提名单不受行情形态闸约束），`manualExemptN` 计数披露。
- **豁免按行操作化**（与试盘池门禁同构）：fresh 全日跑中「被勾选且命中 auto 源」的股
  以 auto 行入人群（selectionSources 不带手动）→ 受闸；同一股经 pick 路由 codes 路径
  或冻结收尾补投重新入列时带手动源 → 豁免。如需股级豁免（picks 命中并入行
  selectionSources，跨闸通用改动）另行裁决。

## 3. 披露（fail-visible）

`selection.openLockGate = {scope, state, excludedN, excluded[{code, name, jjPct, openPct}],
unjudgedN, manualExemptN, keptN}`，随冻结档落库（审计可见）；`state ∈ ok / trial_rows_absent`。

- 涨幅缺席（含非终值来源被置 None）或试盘行整档缺席 → 不可判保留 + `unjudgedN` 计数，
  不伪装相等、不误剔。
- 逐股 excluded 随行保留原始涨幅对，可复核。
- 全剔日（`open_lock_excluded_all`）无冻结档：逐股披露仅存 run 返回/stdout，调度包装层
  不透传 `selection`（与 `trialGate` 同构缺口）；常态全剔日未见（回放 §6）。

## 4. 失败模式表

| 失败 | 行为 |
| --- | --- |
| 试盘派生行整档缺席 | `state=trial_rows_absent`，全数保留不剔 |
| 个股涨幅缺席（含非终值来源） | `unjudgedN` 计数，保留 |
| 全人群一字板 | `open_lock_excluded_all`，零调用零冻结 |
| 试盘派生失败 | 既有派生失败留痕，闸全保留 |

## 5. 测试

- 单元（`tests/operations/test_auction_trial_gate.py`）：判定函数相等/容差内相等/一个
  tick 价差/缺席/非数值/NaN；闸函数剔除逐股披露、不可判保留、试盘行整档缺席。
- runner（`tests/operations/test_auction_leader_label.py`）：冻结前剔除（不入冻结档与
  档库、逐股披露、涨幅缺席股照常投喂）、全剔终态、扩展行嵌套披露。
- 夹具：`_series_doc`/`_srow` 支持 `pct0915` 首帧覆盖（缺省=撮合终值，即一字板形态；
  需非一字板形态的既有用例已显式给值，与撮合终值差 2.5pp < 3pp，形态分支不变）。

## 6. 规模回放（生产库只读，2026-12-08）

- 试盘行宇宙：318~449 行/日中一字板 2~4 只（12-01~12-08），涨幅缺席 0。
- 实际投喂人群（冻结档）：近 5 个冻结日仅 2026-12-03 命中 1 只（003007，10.0==10.0），
  其余日 0——常态影响 ≤1 行/日。

## 7. 不做

- 不在前端新增展示（被闸股不进列表/档库，明细在冻结档 `selection.openLockGate`）；
  不改试盘池门禁口径与判定、不动 `terminal_match_view` 收口。
