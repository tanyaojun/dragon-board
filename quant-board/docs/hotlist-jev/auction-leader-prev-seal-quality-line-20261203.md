# 竞价龙头链「昨日封板质量行」接线登记（2026-12-03）

> 性质：纯语料补行，题面 hash 不动（沿题材链 2026-11-08c 先例）；零新采集。
> 缘起：12-03 盘中四通道（2010/2014/2030/2202）排查发现，个股详情 socket 通道
> 对盘前投喂无可用增量（详见 kpl-socket/README §3.17），而投喂昨日结构行只有
> 高度/首封时点，缺封板质量承接证据——该证据在 T−1 池档已在库。

## 一、接线内容

`build_auction_leader_narrative` 新增 `seal_quality_line` 参数（默认 None 不出行），
插入位置固定在「昨日结构」行后、「板块梯队」行前：

```
昨日（T−1）结构：连板 1 板，昨日封板（首封 10:01）
昨日封板质量（21:13）：待判龙头 捷昌驱动：封单 1.12亿=实际流通 2.2%；
峰值封单 1.80亿（现为峰值 62%）；首板 10:01；实际换手 7.9%；主力净额 +0.86亿=成交额 +22.1%
```

- 单一事实源 = T−1 池档 `fetch_pool_quality(db, prev_date)`（ops 层早已取回的
  `pool_prev["items"][code]`，此前只取 ztTime），与题材链封板质量行（v16）
  同源同口径——`theme_leader_ammo.seal_quality_line` 增加 `head_label` 参数
  复用（默认「封板质量」不变，竞价链接线传「昨日封板质量」）。
- 行头时点 = T−1 该股最后采集帧（HH:MM）；晚于 14:57 不带「非收盘帧」标注。
- 口径纪律全部继承：封单单位元假设带校验（越界只透出「单位待校验」不出派生比）、
  峰值回落直读、缺位项逐项缺席不补 0、`pool_state=broken` 显式标注「最后封住帧
  其后炸板未回封」、全员无量价整行缺席。

## 二、缺席语义（fail-visible）

- T−1 池档降级（no_archive/load_error/pool_empty）或该股不在池（断板候选）→
  整行缺席，不占位、不伪装；`corpusState.prevSealRendered` 布尔留痕。
- 昨日炸板未回封股：结构行出「昨日未封板」（`_sealed_prev_cross` broken 分支），
  质量行出「〔最后封住 HH:MM，其后炸板未回封〕+ 最后封住帧量价」，两行合读一致。

## 三、题面关系（未换代，后续可裁决）

- 封板题 instructions ③ 现把「昨日结构事实」列背景佐证，质量行随其同地位；
  模型可自由引用作偏离依据（`seal_deviation_basis` 现有 auction_evidence/
  process_evidence 选项不含封板质量——引用时落 other，或换代新增选项）。
- 沿 theme 链路径：先纯语料补行观察消费质量，后续若换代把「昨日封板质量」写成
  显式判据引用源（同 v16 做法），hash 变更旧答跨代不可比，须预登记。
- 锚行口径提醒：质量行的封单/换手/主力净额是 **T−1 收盘口径**，判「当日封板
  概率」属昨日承接证据，非当日实时承接（当日实时承接仍以竞价六件套为准）。

## 四、验证

- 单测：`tests/hotlist/test_theme_leader_ammo.py`（head_label 默认不变 + 改名）；
  `tests/operations/test_auction_leader_label.py`（渲染/缺席/行序/corpusState）。
- 实弹：603583 T−1（2026-12-02）池档端到端渲染通过（上文示例即真实值）。
- 全量 `tests/operations tests/hotlist` 2553 passed + 6 skipped 零回归。
