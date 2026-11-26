# 竞价披露字段校准诊断（2026-11-20，只读不改判据）

> **【已作废 2026-11-26】** 形态披露字段（zlMaxDrawdown/pctTailDelta/openTs/amtAccel 等）
> 与结局回填诊断链经用户裁决整体退役，诊断脚本与 outcome 档消费已删除。
> 现行选龙合同见 `backend/analysis/hotlist/auction_strength.py` 头注。本文保留为历史档案。

- 试盘宇宙 n=183；deriveState=ok
- 结局分组：sealedT=True（回封真例）=5 / False（伪例）=27 / absent=0 / 无 outcome 档=151

## 披露字段真伪例分布对照

### 锯齿 zlMaxDrawdown（全窗回撤 %）

- 真例（回封）：n=5 min=0.29 P25=5.45 P50=43.20 P75=45.29 max=93.65
- 伪例（未回封）：n=27 min=0.00 P25=0.00 P50=0.00 P75=8.46 max=94.62

### 阴跌 pctTailDelta（打开后末段 pct 变化 pp）

- 真例（回封）：n=5 min=-8.97 P25=0.00 P50=0.00 P75=4.40 max=5.91
- 伪例（未回封）：n=27 min=-3.97 P25=0.00 P50=0.00 P75=0.00 max=5.27

### 对倒 washRatio（竞价额/委买增量）

- 真例（回封）：n=5 min=0.97 P25=1.06 P50=1.08 P75=2.58 max=4.40
- 伪例（未回封）：n=7 min=2.01 P25=4.82 P50=10.62 P75=17.93 max=31.44

### lock 行竞价换手 %（假一字分歧观察）

- 真例（回封）：n=5 min=0.23 P25=0.62 P50=0.79 P75=1.55 max=4.59
- 伪例（未回封）：n=27 min=0.00 P25=0.03 P50=0.12 P75=0.55 max=2.64

### 封单厚度 thinRatio（last_amount/circulated_value）

- 真例（回封）：n=5 min=0.00 P25=0.00 P50=0.03 P75=0.03 max=0.16
- 伪例（未回封）：n=27 min=0.00 P25=0.00 P50=0.00 P75=0.00 max=0.01

## open_check 结论 × 结局校准（CONF_DROP/CONF_FLOOR 观测材料）

| conclusion | sealedT=True | sealedT=False | sealedT=absent | 无 outcome 档 |
|---|---|---|---|---|

> 校准判读待样本积累（首版初值只披露不选股，后续项 3）。
