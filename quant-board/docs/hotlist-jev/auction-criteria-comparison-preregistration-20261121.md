# 竞价龙头判据对照实验预登记（2026-11-21，阶段 A 日档级）

> 后注（2026-12-23）：本文 §22.2 第三源板籍口径（T−1 涨停分组优先）已被
> [auction-leader-primary-hint-board-preregistration-20261223.md](auction-leader-primary-hint-board-preregistration-20261223.md)
> 覆盖（主来源线索锚优先），其余条款不变。

> 触发：11-19 八只 T+1 负超额（-7.82%，胜率 2/8）→ 用户裁决全面重审判据
> 体系（「KPL 服务端 MBL 池本意是排除风险，我们在订阅宇宙重复造轮」）。
> 本实验回答：**池内选股，金额派（板块竞价额相对强度）vs 形态近似派
> （撤幅守卫+浅回落排序）vs 朴素金额派，谁的历史 outcome 更强？**
> 用户授权「按你的建议实施」（2026-11-21）。

## 1. 原料与预算（红线 10 登记）

| 原料 | 来源 | 外呼预算 |
|---|---|---|
| 试盘日档 102 交易日（06-12→11-17，9648 行） | `data/backups/auction_trial_raw_retire_20261118/` bson.gz 退役归档（红线 1：对照数据文件归档不进业务库；红线 4：drop 前导出） | **零**（纯文件读） |
| T+1 outcome 日线 | TDX `fetch_daily_bars(code, offset=120)`（只读，缓存共享） | ~2500 股×1 发（去重后），TDX 公共行情节点池，只读免审批，量级登记 |
| KPL/WzsLinker | 不触 | **零** |

阶段 B（tick 级 GetStockBid 裁剪回填）待本报告的争议股/锚点候选确定后
另行预算裁决（每股每日 1 发，合同见 auction-trial-source-survey §7）。

## 2. 宇宙与资格

- 宇宙=试盘页日档行（竞价曾涨停价委托股，~95 行/日）——竞价龙头候选天然宇宙。
- **在池资格=end_time≥'09:25:00'**（MBL 在池终值门禁的日档重建；掉池股
  end_time<09:25 排除——与生产门禁 open0925Src==mbl_terminal 语义对齐：
  掉池股大多无 App 终值收录）。
- 四组共用同一在池宇宙（公平对照）；ST 不做特判（日档无 names，局限声明）。

## 3. 四组判据（T 日 09:25 信息集，无未来函数）

| 组 | 判据 | 排序/截断 |
|---|---|---|
| ① amount_sector（金额派·板块共振） | 在池行按 bk_name 聚合 Σjj_amount → 板块降序 top3 → 板块内 jj_ratio=jj_amount/板块均值 | 每板块 jj_ratio 降序 top2，总 ≤6 |
| ② form_approx（形态近似派） | 在池行全窗撤幅=(max_amount−last_amount)/max_amount ≤50% 且 jj_percent>−2 | jj_percent 降序 top6（浅回落承接强近似） |
| ③ amount_naive（朴素金额派） | 在池行 | jj_amount 绝对值降序 top6 |
| ④ pool_equal（在池等权 beta） | 在池全体 | 等权 |

**局限声明**：②无 amtAccel（日档无时序，acceleration 门不可重建）——比
生产形态派弱；阶段 B tick 回填后补验。①板块名用 KPL 原词剥 (N) 后缀
（不归一韭研桥——历史桥不可回溯，局限声明）。

## 4. Outcome 口径（双口径同落，买入锚裁决 2026-11-21）

- 主口径：T 日 open 锚 → T+1 close（竞价选出当日开盘买入，次日收盘卖）
- 副口径：T close → T+1 close（隔夜+次日）
- 辅：T 日日内 open→close（选出当日强度）
- TDX 缺棒 → 该股跳过 + missingN 计数（fail-visible 不伪装）；T+1 非交易日
  （最后一日 11-17 的 T+1=11-18 有档）按日线实际相邻棒。

## 5. 报告格式与裁决纪律

- 每组：n/均值/中位/胜率/最大单日亏损/超额（vs ④ beta）
- 分月桶 + 环境桶（当日掉池率 ≥50% vs <50%）——环境门假设检验
- 头尾案例各 5（code/date/组/收益）供人工复核
- **裁决纪律**：本报告是判据变更提案的必要附件；样本 102 日但单源单宇宙，
  组间差异 <2pp 视为无区分度（不裁决）；判据冻结期至本报告+阶段 B 完成。
- 产物：stdout 报告 + JSON 归档 `data/backups/auction_criteria_comparison/`
  （不进业务库，红线 1）。

## 6. 实施文件

- `backend/operations/diagnose_auction_criteria_comparison.py`（只读诊断，
  纯函数可测；--days N 限量/--out 路径）
- `tests/operations/test_auction_criteria_comparison.py`（mock TDX，零真外呼）
## 7. 阶段 A 结果登记（2026-11-21 实跑，102 交易日 06-12→11-17）

产物：`data/backups/auction_criteria_comparison/comparison_stage_a_final.json`
（days 逐日明细+report；TDX 缺棒跳过 4，fail-visible）。

### 7.1 全在池口径（表面结果，含不可买股）

| 组 | n | 均值% | 超额% | 股胜率 |
|---|---|---|---|---|
| amount_sector | 389 | -0.21 | **-1.44** | 0.52 |
| form_approx | 437 | +1.27 | +0.11 | 0.59 |
| amount_naive | 533 | +0.63 | -0.60 | 0.54 |
| pool_equal(beta) | 729 | +1.25 | 0 | 0.56 |

### 7.2 可交易分层（开盘封涨停不可买剔除，open_pct 口径——真 alpha）

**结构性事实：在池 729 股中 708（97%）开盘即涨停不可买；102 日仅 21 只
可交易股（0.2 只/日）。** 表面 beta +1.25% 完全由不可买一字板撑起。

| 组 | 可交易n | 锚收益%(T开→T+1收) | 超额% | **隔夜%(T收→T+1收)** | 隔夜胜率 | 日内%(T开→T收) |
|---|---|---|---|---|---|---|
| amount_sector | 13 | -4.22 | -0.00 | **-0.52** | 0.38 | -3.77 |
| form_approx | 6 | -1.81 | -0.00 | **+2.17** | 0.50 | -4.03 |
| amount_naive | 17 | -0.96 | **+0.53** | **+2.14** | 0.53 | -3.13 |
| pool_equal | 21 | -1.88 | 0 | **+0.99** | 0.48 | -2.91 |

### 7.3 裁决级结论

1. **用户洞察「MBL 池=服务端风控」成立但需深化**：池确实排除了风险，
   但池内强势股 97% 是一字板（买不到）；可买到的在池股（开板/未板）
   T 开盘买入期望为负（-1.88%）。**「竞价龙头 T 日开盘买」策略在可交易
   宇宙负期望——问题不在选股判据，在买入锚与目标宇宙。**
2. **旧板块金额判据被证伪**：amount_sector 两口径皆最差（锚 -4.22 /
   隔夜 -0.52），102 日数据不支持「之前的板块竞价额形态更好」。
3. **买入锚反转（本实验最重要发现）**：可交易股 T 日日内 -2.91%（开盘
   即高点，竞价抢筹→日内抛压），**T 收盘买隔夜 +0.99%（beta）/ +2.1%
   （form/naive 组）**。正期望锚=T 日收盘确认买入→T+1 收盘卖，与
   open_check 盘初观测面「盘中确认」设计天然对齐。
4. 形态/朴素金额组隔夜口径正超额（+2.1% vs beta +0.99%）——选股判据
   在正确锚下有增量；但可交易 n=6/17 小样本，**低于裁决线，只登记不裁决**。
5. 环境桶反直觉：掉池率高日（churn 大=分歧大）beta +1.94% > 低掉池日
   +0.56%——「高掉池=坏环境」假设不成立；form_approx 是唯一双桶皆正
   组（+1.32/+1.22，稳健）。掉池率中位数 0.93（试盘宇宙恒高掉池）。

### 7.4 局限与阶段 B 提案

- 可交易样本极小（21 只/102 日）：试盘页宇宙=竞价曾涨停股，天然一字板
  主导；**阶段 B 应扩宇宙**——MBL 全池（含竞价未涨停股，HisHomeDingPan
  MorningBiddingList 历史可回填）+ GetStockBid tick 重建 amtAccel，
  检验「竞价强势但未涨停」宇宙（jj_percent 3-7% 甜区假设）的隔夜期望。
- ST 未特判（日档无 names）；20cm 一字判定按代码前缀（精确）；
  交易成本/滑点未计（隔夜 +0.99% 扣双边成本后边际收窄，裁决时须计）。
- 买入锚修订（T open→T close）属裁决级变更，**待用户裁决**； outcome
  回填链（hotlist_jev_auction_outcome）应双锚同落（既有裁决双口径精神）。

## 8. 阶段 B1 预登记：MBL 全池历史回填 + 甜区宇宙对照（2026-11-21 用户裁决「1/2 请实施」）

### 8.1 合同（App 源码 + 探针 1 发定案）

- `ui0.java:82 b()`：历史=`HisHomeDingPan/MorningBiddingList` + Date 参数
  （PidType/Type/Order/Index/st 全携带）；探针 apphis `Date=2026-11-13`
  errcode=0 day 回显正确，**info=统一数组位 17 列**（与实时 MBL MITM 合同
  同族，parse_mbl_rows 单源解析，未破译列保 colN 不猜）。
- 历史档=撮合后全池终值（掉池股不在内——天然在池宇宙，无 end_time 列）；
  含竞价未涨停股（试盘页归档没有的增量宇宙）。
- 证据归档：data/backups/probe/wz_tick_probe_20261121/mbl_his_1113_probe.json。

### 8.2 预算（红线 10）

- 窗口=试盘归档 102 交易日（06-12→11-17，假期冒充档已清）；每股每日 1 发
  分页 st=100（全池 ~130-340 行 → 2-4 页/日），合计 ≤408 发；QPS≤1
  （_post_form 全局锁 ≥2s 间隔），单发无重试循环；空列表=限频瞬时态披露
  跳过（fail-visible），已有归档文件跳过（幂等断点续跑）。
- 落盘=**文件归档** data/backups/auction_criteria_comparison/mbl_pool_history/
  {date}.json（红线 1：研究对照数据不进业务库；生产单主链=socket 派生不变）。

### 8.3 甜区对照设计（B1 报告）

宇宙=MBL 全池历史终值；五组：sweet_3_7（bidding_pct∈[3,7] 竞价强势未涨停，
bidding_amount 降序 top6）/ sweet_wide（[2,8] top6）/ mbl_amount（全池
bidding_amount top6）/ non_limit_equal（全部未涨停在池股等权——关键宇宙）/
mbl_equal（全池等权 beta）。口径=隔夜主（T 收买→T+1 收）+ open 锚副 +
日内；可交易过滤=开盘价口径（is_tradeable 复用阶段 A）。Outcome=TDX 只读。
裁决线沿用 §5（组间差 <2pp 不裁决；n 披露）。

### 8.4 B2（tick 裁剪回填）待 B1 候选确定后另行预算裁决。

## 9. 阶段 B1 结果登记（2026-11-21 实跑，102 交易日，MBL 全池 9871 可交易股）

产物：`data/backups/auction_criteria_comparison/sweet_spot_b1_2026-06-12_2026-11-17.json`
回填：101 ok + 1 skip 零失败（~612 发，2s 间隔，20 分钟）；TDX 缺棒 11。

### 9.1 隔夜主口径（T 收买→T+1 收，可交易分层）

| 组 | 可交易n | 隔夜tr% | 超额tr% | 隔夜胜率 | 锚tr% | 日内tr% |
|---|---|---|---|---|---|---|
| sweet_3_7 | 599 | -0.72 | -0.03 | 0.42 | -1.34 | -0.64 |
| sweet_wide | 609 | -0.76 | -0.06 | 0.39 | -1.59 | -0.86 |
| mbl_amount | 551 | -0.99 | -0.30 | 0.42 | -1.21 | -0.20 |
| non_limit_equal | 9871 | **-0.69** | 0 | 0.42 | -1.00 | -0.32 |
| mbl_equal | 9873 | -0.69 | 0 | 0.42 | -1.00 | -0.32 |

### 9.2 裁决级结论（大样本，统计稳健）

1. **甜区假设证伪**：bidding_pct 3-7% 甜区隔夜 -0.72%，超额 -0.03pp≈0，
   与全池 beta 无区分——「竞价强势未涨停」不是 alpha 宇宙。
2. **阶段 A「隔夜锚反转」是小样本噪声**：A 的可交易层 +0.99%（n=21）
   在 B1 大样本（n=9871）反转为 -0.69%。**双锚皆负，买入锚修订不改变
   负期望本质**——outcome 双锚同落保留为披露口径（非策略推荐）。
3. **MBL 池可交易股全持有期负期望**：开盘买 -1.00% / 收盘买 -0.69% /
   日内 -0.32%，胜率全 42%。正收益完全来自不可买一字板（A 已证 97%）。
   分月仅 6 月（+0.83）/8 月（+0.31）牛市月正——隔夜收益纯 beta 无 alpha。
4. **体系定位重判（待用户裁决）**：「竞价龙头=竞价日买入持有信号」在
   102 日×9871 股大样本下统计不成立。竞价强势=短期情绪峰值，次日均值
   回归（A 股打板生态：次日溢价属于封死一字板，属于开板/未板强势股的是
   回归）。体系价值应重定位为：
   - **情绪温度计**（marketRegime）：池结构（涨停数/掉池率/纯排单占比/
     甜区宽度）=市场情绪测量，指导仓位与方向，不直接选股；
   - **盘中确认观测池**：竞价龙头=观察名单，出手依据转移到盘中强度确认
     （open_check 方向正确，但确认判据需按盘中动量重新研究，非隔夜持有）；
   - **风控/卖出侧**：形态守卫（塌方/纯排单/锯齿）=持仓风险预警。
   form_tag 从「买入选股」转「披露/情绪/风控」层（判据冻结期语义延续）。
5. 局限：历史接口 ~105 行帽截断尾段弱股（缺失股竞价额 max 289 万 <<
   中位 1605 万，beta 实际或更差，结论方向加强）；交易成本未计（负期望
   扣成本更负）；TDX 相邻棒口径（停牌跳过 11 披露）。

### 9.3 B2（tick 裁剪回填）优先级重判

原目的=甜区 amtAccel 增量验证——甜区已证伪，B2 降级为情绪温度计/盘中
确认判据研究的原料储备（GetStockBid 合同已定案随时可启动），不再阻塞
体系裁决。预算待新目的明确后另登记。

## 10. 板块开盘涨幅均值门实施 + 历史验证（2026-11-21 用户裁决）

裁决原文：「环境门控不需要太复杂，在 MBL 池后再加一个『板块开盘涨幅均值
>0』就 OK；如果还要更严就带上板块成交金额，不过阈值要回测或者拿历史数据
分析后才能定判据。」（截图=relay 工作台竞价试盘页板块表，国产算力 +1.40%
红框；列语义=板块成员 09:25 开盘涨幅平均，缺值不计入——逐值核对吻合）。

### 10.1 生产实施（auction_strength roster，MBL 门后）

- 单源聚合：mapped 行按 board（单归属）聚合 terminal_pct(pct0925) 均值，
  缺值不计入；`state.boardOpenMean` 全量透出 + trialStrength 逐行透传。
- 门：均值 not None 且 >0；缺≠负（不伪装），挡外+`boardGateFilteredN` 计数。
- 测试 3 新（弱板挡/缺值不计入/恰 0 边界），strength 46 passed。
- **两日重算**：11-19 八只全过零介入；**11-20 三只全挡**（002579 PCB -0.20 /
  002771 算力 -3.43 / 603324 半导体 -1.34）。

### 10.2 归属口径分歧（待用户裁决）

前端板块列=**多归属**（打标分组+产业树+桥+兑底，一股计多板）：002771→
国产算力 +1.40（用户红框）；后端 roster=**单归属**（韭研产业树）：002771→
算力 -3.43。**当前实施=单归属口径，与用户截图视觉口径分歧**——11-20
002771 被挡因口径而非门本身。多归属 any>0 版需 roster 引入打标分组/桥
原料（读口耦合），待裁决后实施。历史验证仅单归属可行（历史无多归属原料）。

### 10.3 历史验证（102 日，MBL 全池单归属，diagnose_board_gate_history.py）

| 组 | 可交易n | 隔夜tr% | 胜率 | gated n | gated 隔夜% | gated 胜率 |
|---|---|---|---|---|---|---|
| mbl_equal | 9873 | -0.69 | 0.42 | 5632 | **-0.53** | 0.44 |
| mbl_amount | 551 | -0.99 | 0.42 | 303 | **-0.76** | 0.43 |
| sweet_3_7 | 599 | -0.72 | 0.42 | 590 | -0.75 | 0.42 |

门方向有效（挡 43% 弱板块样本，隔夜 +0.16pp/胜率 +2pp；金额组 +0.23pp）
但**不能转正负期望**（-0.53% 仍负）——与 B1 一致：门是 beta 过滤非 alpha。
甜区组门无改善（-0.03pp）。

### 10.4 板块成交额阈值分析（裁决原料，不定阈值）

日级板块 Σbidding_amount 三分位桶 × 成员隔夜：low **-0.40%**/mid -0.85%/
high -0.79%，胜率 0.425/0.415/0.419——**低成交额桶反而最好，单调性不成立，
胜率几乎持平**：板块成交额在隔夜口径无稳定区分度。**数据不支持「更严版
带成交额阈值」**（均值差由尾部驱动，非稳定信号）；建议不加，待更多口径
（日内/盘中确认）研究后再议。产物 board_gate_2026-06-12_2026-11-17.json。

## 11. 裁决 B 实施：多归属任一板块均值>0（2026-11-21）

用户裁决：「B 任一板块涨幅均值大于0即可」。

### 11.1 归属单源沉底（红线 1）

- `jiuyan_board.board_attribution(db, rows, date)` 新单源：①产业树粗桶
  board ②名称桥 boardBridge ③60 日打标链兑底 boardHist ④**当日涨停打标
  分组 labelGroups**（jiuyan_store action doc fields，事件桶 VOTE_EXCLUDE
  排除，final 优先 midday 回落）；`membership_boards` 并集去重（一股计多板）。
- 读口 get_auction_trial 原 inline join 退役改消费同函数（rows 新增
  labelGroups 透传）；前端板块表多归属叠加口径与后端门径集合合一。
- roster 门改多归属：聚合宇宙=全试盘行按 membership 展开（缺值不计入），
  门=任一归属板均值>0；trialStrength.boardOpenMean=最强背书板均值。

### 11.2 两日重算（口径与用户截图逐值对齐）

- **11-20：002771 过**（国产算力 +1.3965 ≈ 截图 +1.40 ✓），002579/603324
  挡（boardGateFilteredN=2）；>0 板块=AI应用 2.03/国产算力 1.40/大农业
  1.35/医疗医药 0.03。
- 11-19：八只全过零介入。
- 测试：多归属 any>0 背书过/全弱挡 2 新 + 读口 labelGroups 透传 1 新；
  strength 48 + route 42 + 影响面 126 passed。

### 11.3 「有板块门禁，三重体系还有价值吗」——数据回答

- **买入侧第三重（form 选股门）增量不成立**：可交易宇宙 form 仅 6 股/5 日
  （102 日），板门前后配对超额 0.0pp——无统计力且 B1 大样本已证宇宙无
  alpha。**买入门可简化为双重（MBL 在池+板块均值>0）**，form 不再承担
  买入期望保证，保留池内排序与披露职能。
- **三层重定位（温度计/观测池/风控）仍有价值，且板门是其组件而非替代**：
  ① 温度计层：板门=板块级环境测量（已实施），marketRegime 掉池率/纯排单
  =市场级互补（11-20 纯排单 41% 信号板门给不了）；② 观测池层：板门滤
  环境不给时机——B1 证竞价日买入持有负期望，出手须盘中确认（open_check
  独立价值）；③ 风控卖出侧：form 守卫识别持仓假强（002420 塌方型），
  板门是入场环境滤网管不了持仓状态监控。
- 结论：三重体系价值锚从「选股 alpha」移「环境测量+时机确认+风控」，
  板门落地后体系更简（买入门双重化）而非更冗余。待用户确认定位收尾。

## 12. 旧竞价金额方案完整回测 + 消融（2026-11-21 用户裁决「再回测验证之前的竞价金额方案」）

合同源=git ad957d26^（form_tag 重写前 production 完整旧判据，研究层复活
纯函数不进生产）：中热板额档 [2e8,5e8) ∧ 板块 jp 均值>0 ∧ tier_jj=mid50_95
（**相对甜区=涨停幅 50-95%**，denom=preseal?pre_percent:limit）∧ posture=
decrease（撤减，strict）∧ 每板 jj_ratio 前三。jp=jj_percent（terminal 口径）。
**旧判据本就有板块均值门与相对甜区**——阶段 A/B1 的简化版/绝对 3-7% 猜测
甜区均未复现完整合同，此前「金额派被证伪」结论仅对简化版成立，更正。

### 12.1 完整回测（102 日，隔夜主口径，可交易分层）

| 组 | 可交易n | 有效日 | 隔夜tr% | 胜率 | 锚tr% |
|---|---|---|---|---|---|
| legacy_strict | 131 | 63 | **+0.49** | 0.50 | -0.92 |
| legacy_medium | 202 | 73 | **+0.50** | 0.51 | -1.27 |
| legacy_loose | 350 | 86 | +0.38 | 0.47 | -0.38 |
| pool_equal(beta) | 21 | 19 | +0.99 | 0.48 | -1.88 |

分月 strict：7月+1.48 / 8月+1.01 / 9月+0.59 / 11月+0.90 / 10月-1.26 /
6月无样本——**六月中四月正、样本 n=131 远大于 form 的 6 股**。锚口径仍负
（-0.92%）→ **隔夜锚（T 收盘确认买）在足样本下反转成立**（阶段 A n=21
的 +0.99% 曾被视为噪声，现 n=131 方向一致确认）。
超额 tr 负值（-1.41）=配对基线失真（beta 可交易仅 21 股/19 日，6/11 月
极端值驱动），**不作裁决依据**；裁决看绝对期望+胜率+分月稳定性。

### 12.2 消融（alpha 源定位）

| 变体 | 门组合 | n | 隔夜tr% | 增量判读 |
|---|---|---|---|---|
| abl_full | 全四门 | 131 | +0.49 | 基线 |
| abl_no_posture | 去撤减 | 202 | +0.50 | 撤减**无增量** |
| abl_no_mid50 | 去相对甜区 | 332 | +0.10 | mid50_95 **+0.39pp 次源** |
| abl_no_boardtier | 去中热额档 | 505 | **-0.12** | 中热档 **+0.61pp 主源（去之转负）** |
| abl_no_meangate | 去均值门 | 133 | +0.54 | 均值门无增量（环境层裁决保留） |
| abl_stock_only | 仅个股两门 | 508 | -0.08 | 个股门单独无效 |
| abl_board_only | 仅板两门 | 350 | +0.38 | 板门基底 |

**alpha=中热板块额档 [2e8,5e8)（主）+ 相对甜区 mid50_95（次）**；板块热度
适中=资金关注未共识峰值（过热≥10亿=共识峰值次日回归，冷=无资金）；
甜区=强而未锁（top95≈一字不可买/回归，low=弱）。撤减/均值门无增量。
§10.4 三分位分析（全池板块额分位桶）无区分度与本节不矛盾：旧判据用
**绝对额档**而非分位桶，且叠加甜区门——口径不同结论不同，以本节消融为准。

### 12.3 裁决级提案（待用户确认）

1. **旧方案复活为生产选股门**（隔夜锚）：双重门（MBL 在池+板块均值>0）
   之上加 **中热额档+mid50_95**（撤减门可弃，无增量）；每板 jj_ratio 前三
   排序保留。form_tag 退出买入 gate（§11.3 已登记）。
2. **买入锚=T 日收盘确认**（隔夜持有→T+1 收盘卖），outcome 双锚已落。
3. 板块成交额「更严版」阈值现在有回测依据：**中热档 [2e8,5e8)**（用户
   「阈值要回测后定」条件满足）。
4. 局限：board=bk_name 单归属（历史无多归属原料）；10 月负月提示环境门
   （marketRegime 市场级）仍需叠加；交易成本未计（+0.49% 扣双边成本后
   边际薄，仓位/频率须保守）。

## 13. 用户独门绝技回测：(竞价成交额/高峰额)*100 每日 top5（2026-11-21）

截图定义（用户提供 App 字段说明）：高峰额=9:15-9:25 最大一笔撮合成交额；
竞价成交额=9:25 结束撮合成交额；ratio=峰→终撮合保留率。

### 13.1 列位定案失败（红线 9 证据链）

- MBL 17 列候选 col9/col13/col14 并行回测（口径验证=胜率本身）。
- **col9=高峰额假设被数据证伪**：peak≥终值应恒成立，实测 col9≥bidding_amount
  仅 597/10692=5.6%。
- GetStockBid 撮合时间线对拍（002579@11-20）：bid 量=累计撮合量，单帧
  Δvol×px×100 重建 peak=1235万/tail=2099万/末帧=1171万，与 col9=615万/
  col13=965万/col14=2636万 均不吻合（bid 止于 09:24 缺终撮合帧亦披露）。
- App 源码：ui0.java 解析仅存 raw 数组入 indexDatas；MorningBiddingFilterAdapter
  无列赋值（显示层在动态配额配置），**高峰额列位源码未定案**。
- 疑点：App 高峰额/尾盘额列可能非 MBL 接口返回（实时 tick 计算列），或
  col8 语义=窗口累计而非终帧（待用户口径确认）。

### 13.2 三候选回测结果（102 日，top5，隔夜主口径）

| 组 | 可交易n | 隔夜tr% | 胜率tr | 胜率全 | 锚tr% |
|---|---|---|---|---|---|
| peak_col9 | 510 | -1.10 | 0.38 | 0.38 | -0.98 |
| peak_col13 | 458 | -0.60 | 0.39 | 0.41 | -0.53 |
| peak_col14 | 281 | -1.03 | 0.41 | 0.54 | -3.17 |
| pool_equal | 9873 | -0.69 | 0.42 | 0.43 | -1.00 |

**三候选均未复现用户预期高胜率**（胜率全≤beta；col14 胜率全 0.54 但隔夜全
+1.43 vs tr -1.03=正收益又属不可买一字板）。分月无稳定正月。
结论：列位/口径未定案前不下「绝技证伪」结论（红线 9：禁盲猜归因）；
待用户确认高峰额数据来源与胜率口径（买卖点/宇宙）后重跑。

## 14. 生产判据重写实施（2026-11-21 用户裁决：form_tag 选股退役，换旧方案门链）

### 14.1 新门链（auction_strength.trial_strength_roster 单源重写）

资格链逐级 fail-visible：① ST 过滤（stFilteredN）→ ② MBL 在池门
（open0925Src==mbl_terminal，mblGateFilteredN）→ ③ 板块均值门（多归属
any>0，boardGateFilteredN）→ ④ **中热额档**（板块 Σjj_amount∈[2e8,5e8)
多归属 any，hotTierFilteredN；常量 MID_HOT_LO/HI）→ ⑤ **mid50_95 相对
甜区**（jj_tier_ratio 单源：jp=terminal_pct，denom=preseal?pre_percent:limit，
jjTierFilteredN）→ ⑥ 每板前三（主板单归属 jjRatio 降序，perBoardCappedN，
ROSTER_MAX_PER_BOARD=3）→ 全局 jjRatio 降序 rank。max_total 软上限保留。

- **form_tag 选股退役**：absorb/lock/flee 不再参与选股；打标照算保留
  披露（formTags/guardHits/marketRegime/lockTurnoverStats 不动，derive
  层零改动，风控/温度计职能不受影响）。002579 兜底同理转披露。
- 板块额聚合口径修正：terminal 口径下用过滤前全行（full_rows，旧合同
  board_amt=全板试盘股求和，缺终值行也占板额）。
- trialStrength 透传新增 jjRatio/jjtier/boardAmt/btier；boardOpenMean
  多归属最强背书保留。
- reason 语义：process 口径全缺终值 → jj_undecidable_no_terminal。
- 测试：strength 48（夹具适配新门：默认 pct0925=6.0/jj_amount=1e8/mbl 在池；
  form 选股断言改披露断言+新门链断言）+ route 42（每板前三复活断言）全过；
  扩面 1738 passed。
- **两日重算（生产库）**：11-20 空榜（st8/mbl89/board50/hot2/jj2 逐级挡，
  算力板额出中热档）；11-19 仅 002197 证通电子（absorb 67.1%，算力板额
  4.19e8 中热）——符合 §12 strict 日均 ~2 股/38% 天空榜分布，选股显著收紧。
- `auction-form-tag-selection-20261120.md` 头部已标作废（保留为历史档案）。

## 15. 中热额档下沿放宽 2e8→1e8（2026-11-21 用户裁决）

### 15.1 实施

- 生产常量 MID_HOT_LO 2e8→1e8（MID_HOT_NAME「中热 1-5亿」）；strength 90
  相关测试全过（夹具不越档无需改）。
- **动机勘误（重要）**：用户动机=「002771 真视通 11-20 能选出」——实测
  002771 被挡**不是板额**：算力板 Σ=2.67e8 在原 2e8 版已过档（多归属），
  挡它的是 **mid50_95 甜区门**（pct0925=1.04 → ratio 10.4% → low_lt50；
  MBL raw 与 matched 双源核实 +1.04% 真实，昨 3 连板高标浅开）。
  放宽后两日重算榜面不变（11-20 空榜/11-19 002197）。
- legacy_amount 脚本加 --mid-lo 对照参数。

### 15.2 回测对照（102 日，--mid-lo 1e8 vs 2e8）

| 组 | 2e8 n / 隔夜% / 胜率 | 1e8 n / 隔夜% / 胜率 |
|---|---|---|
| strict | 131 / +0.49 / 0.50 | 213 / **+0.46** / 0.50 |
| medium | 202 / +0.50 / 0.51 | 351 / +0.42 / 0.50 |
| loose | 350 / +0.38 / 0.47 | 766 / +0.27 / 0.47 |

放宽下沿期望基本无损（strict -0.03pp、胜率不变）、样本 +62%——**1-5 亿
档有回测证据支撑，实施成立**。归档 legacy_amount_midlo1e8.json。

### 15.3 002771 待裁决（甜区门）

002771 型=昨 3 连板高标竞价浅开（+1.04%），mid50_95 甜区（涨停幅 50-95%）
语义不覆盖。选项：A 甜区门保留（002771 型不入选，+0.46 证据完整）；
B 甜区放宽/去除（abl_no_mid50 +0.10，掉 0.39pp 不转负，样本 332——高标
浅开群是否正贡献需单独分组验证，当前数据无「高标浅开」子样本证据）；
C 高标例外门（preseal 连板股浅开另列）——无回测证据，需先做分组对照。
默认 A（现状），待用户裁决。

## 16. 排序键换 peakRatio（2026-11-21 用户裁决②，口径 A 定案）

### 16.1 定案内容

- **口径 A 对拍确认**：峰值额=竞价窗内委买金额最高观测值（含 09:15 涨停
  挂单段，帧级 zt_buy_amount 全窗 max=derive 层 max_amount 单源）；
  002771 真视通 11-20 App 显示 5.81 亿与帧峰值对拍吻合。
- **mid50_95 甜区门退役**（开盘涨幅率不再作门禁/排序键）；jjtier/jjRatio
  降级为披露字段照算照落。
- **排序替代**：peakRatio=(jj_amount/max_amount)×100 降序，板内 top3
  （ROSTER_MAX_PER_BOARD=3 不变）→ 全局降序 rank。峰值缺/≤0 →
  peakRatioUndecidableN 计数挡外（fail-visible）。
- 门链终态：ST → MBL 在池 → 板块均值门（多归属 any>0）→ 中热额档
  [1e8,5e8) → 每板 peakRatio top3 → 全局降序。form/涨幅完全不出资格链。
- 002771 兜底机制随之失去意义（无兜底特权，与普通候选同池排序）。

### 16.2 无回测披露（红线：判据变更须附证据）

102 日峰值额历史原料不存在（MBL raw 快照 5 天、帧序列 4 天、TDX bid 帧
无委买字段）——**阈值无回测**（本裁决=排序替代无阈值，风险面=人群换轨）。
原料自 2026-11-21 起逐日积累（max_amount 落 trial rows），20 个交易日后
做首次分组回测（peakRatio 分位 × 隔夜收益对照甜区门时代人群）。

### 16.3 两日重算（生产库）

- **11-20**：000656 金科股份（AI应用 173.3）、**002771 真视通**（算力
  19.6，用户目标股 ✓ rank2）——2 只。
- **11-19**：10 只全高 ratio（300209 行云 1613 / 301396 宏景 1068 /
  000034 神州数码 907…），formTag 全 None/flee——**人群换轨已发生**：
  peakRatio 降序选出的是「委买峰值薄+成交大」的活跃股（低分位=封板史股
  002771 19.6 反而在尾部），与甜区门时代的 absorb 强承接股（002197）
  几乎零交集。是否需要峰值额地板（如 ≥3000 万）滤委买薄股，待样本积累
  后用数据裁决，暂不拍脑袋加门。
- 测试：strength 48 + route 42 + 扩面 1809 passed（断言全面适配
  peakRatio 排序：tie→code 序；lock/flee/none 不再挡，垫底走板内 cap）。

## 17. peakRatio 升序裁决③（2026-11-21 用户裁决，T+1 日线锚定）

### 17.1 动机（用户判据锚，TDX 日线核实）

- 002197 证通电子 11-19 甜区门 rank1（67.1）→ T+1 开 -10% 收 5.74 **大亏
  骗炮**；002420 毅昌科技 11-20 天地板 -18%。二者=「委买峰值大、成交占比
  低」的大挂单型。
- peakRatio 升序=大单挂板型优先（002771 11-20 19.6 rank1），高 ratio
  （委买薄活跃股行云 1613）垫底淘汰。用户裁决③：降序改**升序 top3**。

### 17.2 实施

- 板内/全局排序键反转为 `(peakRatio, code)` 升序；tie→code 序不变。
- 测试 8 处排序断言反转适配；strength 48+route 42+扩面 1809 passed。
- 两日重算：11-20 002771 真视通 rank1（19.6）✓ + 金科股份 rank2（173.3）；
  11-19 rank1-6 全 flee/lock 大挂单型（002771 11-19 rank1 ratio 0.62 →
  T+1 +8.9% 真旗；但 002420 11-19 rank3 lock ratio 5.89 → T+1 -18% 骗炮
  同在榜——升序人群=大挂单型，真旗/骗炮混合，单 ratio 分不开，form 塌方
  守卫事后披露）。

### 17.3 首次分组回测待办（20 交易日后）

升序 vs 降序人群 × 隔夜收益；大挂单型内部骗炮识别（form 塌方守卫阈值/
峰值额地板）；002771 型（19.6 中低段）vs 002420 型（5.9 极低段）分位切分。

## 18. 真旗/骗炮帧形态对照与峰值额过程特征族（2026-11-21 用户裁决：必须分开）

### 18.1 帧形态对照（kpl_mbl_series 逐帧，样本=争议股全集）

| 样本 | 结局 | 首帧委买占比 | 单帧最大撤 | 尾段成交增量 | 末委/成交比 | 撤后回升 |
|---|---|---|---|---|---|---|
| 002771-11-19 | 真旗 +8.9% | 100% | 30% | (封死) | 67（强积压） | 8% |
| 002771-11-20 | 真旗 | 100% | 80% | 高（尾段抢筹） | 0.61（打开吃穿） | 89% |
| 002420-11-19 | 骗炮 -18% | **1%（后建板）** | 12% | 中 | 14 | — |
| 002420-11-20 | 天地板 | 100% | **96%（瞬崖）** | 低 | **1.00（挂吃平衡=虚）** | 32% |
| 002197-11-19 | 骗炮 -10% | 100% | 75% | 中 | 0.88 | 76% |
| 603324 | lock 对照 | 100% | 25% | — | 10.4（真封单） | 40% |

候选区分特征（f1 后建板 / f2 瞬崖 / f3 尾段抢筹 / f4 挂吃平衡 / f5 回升）；
**挂吃平衡 1.0=挂多少吃多少承接虚**（002420-11-20）vs 积压型（603324 10.4/
002771-11-19 67）与打开吃穿型（002771-11-20 0.61）语义分三域。

### 18.2 4 日全样本探索性分组（282 股/159 有 T+1，升序人群 <50 段 37 例）

- 升序人群 T+1 开盘均值 **-1.73%**（中位 -1.85）；ratio∈[20,50) 最差
  -3.08%——升序不是免费午餐，端点 [0,10) 相对最好。
- f4 末委/成交比三分位：高段 [7.2~67] med **-0.79%** 最好、低段 [0.2~1.0]
  -2.53% 最差——「积压/封死 vs 挂吃平衡」分域信号方向成立。
- f1 中分位 [84~100] med -7.44% 最差的反直觉信号（小样本噪声级，仅记录）。
- **结论：样本不支持立阈值**（红线 9），特征族落库积累，20 日后分组回测。

### 18.3 实施

- derive 层 `_peak_frame_features` 单源：f1/f2/f3/f4/f5 全 fail-visible
  None，注入每行 `peakFrame` 字段（纯原料，不加门不改排序）；测试 2 处
  （特征计算+行注入）。
- label 测试夹具适配 peakFrame 无关：_srow/_series_doc 峰值窄带差异化
  （上限保撤幅 ≤10% 不破 absorb 原料）；扩面 2604 passed。

## 19. 冰点样本两日全量验证（11-19/11-20 峰值额 top40，T+1/当日双锚）

### 19.1 用户洞察

连板情绪冰点期两日样本足以分辨真旗/骗炮（情绪回暖期反而混同）——
f4 三域模型在两日 40 例上的验证结果（11-19 组锚=T+1（11-20），11-20 组
锚=当日收盘，用户口径=T 收盘确认买入）。

### 19.2 验证矩阵（硬结论）

| 规则 | 两日样本 | 结局 | 结论 |
|---|---|---|---|
| **f4∈[0.9,1.1] 挂吃平衡 → 骗** | 002184/002197/002420/002077 | 4/4 全负（-3.4~-18） | **✓✓✓ 最硬** |
| **排单组（jj=0）→ 弱** | 13 例 | 11 负 2 正（600410+3.7/603324+10）；11-20 当日 6/6 全负 | ✓ 强负面 |
| **吃穿 f4<0.7 需配成交额 ≥0.3 亿** | 002771 1.14 亿→+10、002579 0.47→+10 真；002165 0.20→-3.0、002418 0.18→-10 假 | 5/6（000711 0.39→+0.8 弱正） | ✓ 主信号+额分界 |
| **深低开出榜（末 pct<-2）+吃穿 → 出货剔** | 002242/300308/300750 | 3/3 负 | ✓（002148 反核 +8.2 误剔，特殊域） |
| **f2≥95 瞬崖 / f1<10 后建板 → 剔** | 002420 两日 | 天地板/盘中炸 | ✓ |
| **普积压带 [2.5,25] 一刀切 → 不可行** | 603324 10.39→+10、000838 14.30→+10 vs 002575 12.18→-10、000889→-1.4、300099→-5.5 | 带内 2 真 4 假 | ✗ 待二次分 |

### 19.3 遗留问题

- 普积压带内部分离：603324/000838（末 pct 10.00 全程封死+当日涨停）vs
  002575（9.96 封死但 T+1 -10）指纹接近结局相反——f3（603324 100%）/
  末帧委买绝对额（603324 2.29 亿 vs 002575 2.50 亿同量级）均不彻底。
- 排单组 2 正例（600410/603324-11-19）待题材/位置维度。
- f4 三域边界（0.9/2.5/25/60）为 40 例拟合值，非机制推导——样本继续
  积累校准，禁当普适常数。

### 19.4 归档

- `data/backups/auction_criteria_comparison/peak_top20_2026-11-19.json`（T+1 齐全）
- `peak_top20_2026-11-20_t1.json`（当日收盘齐+T+1 待 11-24）
- `peak_frame_features_4d.json`（4 日全样本 282 股特征族）

## 20. 帧指纹硬剔层实施（2026-11-21 用户裁决：①排单组硬剔 ②普积压带不剔、只剔平衡带）

### 20.1 门链终态

ST → MBL 在池 → 板块均值门（多归属 any>0）→ 中热额档 [1e8,5e8) →
**帧指纹硬剔层**（peakFrame 单源，peakFrame 缺全跳不剔 fail-visible）：
① jj≤0 排单组 ② f4∈[0.9,1.1] 挂吃平衡 ③ f2≥95 瞬崖 ④ f1<10 后建板
⑤ 末 pct<-2 且 f4<0.7 深低开出货 ⑥ f4<0.7 且 jj<0.3 亿假吃穿 →
peakRatio 升序每板 top3 → 全局升序。计数 state.frameGateHits 明细 +
frameGateFilteredN。

### 20.2 两日重算

- **11-20**：002771 真视通 rank1（19.6，当日 +10 涨停）+ 金科股份 rank2
  （吃穿 f4 0.34/jj 0.42 亿≥0.3 ✓ 当日 +10）——frameGate=None（002420/
  002077 平衡股早被前置门挡，硬剔层零介入）。**榜面与当日收盘结局完全
  对齐**。
- **11-19**：frameGate 剔 15（ship4/thin_chi10/cliff1）——000707/002843/
  002165 型假吃穿+出货全出；榜 7 只：002771 rank1（T+1 +10.01 ✓）、
  002575/000889/002685 普积压骗炮在榜（裁决②代价，T+1 -10/-1.4/-3.5）、
  000158/301391/002916 高 ratio 尾部。
- 生产 peakFrame 与 mbl_series 分析源对拍一致（002420 f4 1.00/002771
  0.61/002579 0.22/002242 0.41）——验证结论可平移到生产源。
- label 夹具 09:22 帧 zt 保底 75%（jj_amount=8e7 时旧公式归零撤会误触
  cliff 剔——非真实协议形态）；扩面 2605 passed。

### 20.5 补充裁决（2026-11-21 review 后）：盘初观测面去 form 过滤

review F3 发现 open_check 盘初确认候选仍按 formTag∈(absorb,lock) 过滤（旧
语义残留）。用户确认：form_tag 判据退役=观测面过滤也退役。实施：open_check
候选=全部出榜行（formTag 仅随行披露不筛）；flee/None 出榜行入观测面。
观测 ≠ 判据——盘初 floor 确认层照旧（floor 判据与 form 无关）。

## 21. 退潮温度计整体退役（2026-11-21 用户裁决：板块竞价总额守门已承担环境层）

裁决理由：中热额档（板块 Σjj_amount 守门）已承担环境守门职能，marketRegime
日级聚合块（everSealedN/lockShare/dd 分位/纯排单占比）与日级终值档
（hotlist_jev_market_regime 集合）冗余。

实施（整体退役）：
- strength：compute_market_regime 函数 + state["marketRegime"] 注入删；
  行级披露保留（formTags/guardHits/lockTurnoverStats/frameGateHits）。
- auction_market_regime.py 整模块删（write_daily_market_regime/
  set_outcome_block 唯一消费方=label/outcome，git 管历史）。
- label：日档写路径 A 两处（推送缺席独立派生/正常路径派生）+ selection
  冻结档携带删。
- outcome：写路径 B 日档 outcome 块（absorbSurvival/t1 分位聚合）删；
  观测档 hotlist_jev_auction_outcome（sealedT/t1 双口径原始事实）保留。
- routes：nodeFilter.marketRegimeDaily/marketRegimeError 透传删。
- 测试：test_auction_market_regime.py 删；strength 3 个/route 2 个 marketRegime
  测试删；outcome 日档断言删（观测档断言保留）；label 零龙头日往返改。
- ranktrend 的 market_regime（技术面环境打分）与本温度计无关，不受影响。
扩面 2588 passed。

## 22. 001266 反例三修（2026-11-24 用户裁决「全是BUG，请修复」）

### 22.1 病案（生产库 2026-11-24 落库证据）

001266 宏英智能入竞价龙头榜（第三源 rank6）且板块误挂 AI影视：

- `kpl_auction_trial_frozen`：end_time=**09:23:48**（09:20:53 进榜、撮合前掉池），
  jj_amount=**1,257,836（125.8万）**，max/last_amount=92.4万，peakFrame.f4=**0.855**。
- `kpl_morning_bidding_raw`（09:26:24 冻结，273 行）**仍收录该股**且 pct=3.63=真实
  撮合值 → open0925Src=mbl_terminal → 旧 MBL 门放行。
- T−1（11-23）`jiuyan_action:final` 涨停分组「物理AI」含 001266；但第三源行
  board 走 root 映射链：bk_name「AI应用、算力」→ 桥 ['AI应用','算力概念'] →
  `jiuyan_industry_root_mapping` AI应用→AI影视（auto_vote 73.4%）→ 误挂。

### 22.2 裁决与实施（三处）

1. **MBL 在池门收紧**：门②加合取 `end_time≥09:25:00`（单源
   `auction_strength.mbl_in_pool`，diagnose 脚本同消费）。掉池但 App 同屏收录股
   挡外 + `poolGateFilteredN` 计数。**推翻 7e5a5b96「掉池收录保留资格」口径**——
   §2 回测宇宙（end_time≥09:25）与 relay atPoolOnly 过滤本就如此，生产门对齐，
   回测/生产宇宙分裂消除。001266 型（掉池+收录+真实终值）是 §2「掉池股大多无
   App 终值收录」假设的反例，假设作废。
2. **金额地板硬门**：`jj_amount≥3e7`（`JJ_AMOUNT_FLOOR`，§16.3 留白裁决落地）。
   缺额挡外 + `amountFloorMissingN`（fail-visible 不烘 0）；`amountFloorHits`
   细分 zero（排单组）/thin（薄单）保留原①⑥语义披露。原帧指纹①jj≤0/⑥f4<0.7
   假吃穿被地板完全包含 → 随退役删除（红线 1/2），帧指纹层剩四条（平衡/瞬崖/
   后建板/出货）。001266 的 f4=0.855∈[0.7,0.9) 盲带不再漏过。
3. **第三源板块同口径**：label trial_new 行并集时同过 `ABM.resolve_leader_board`
   （T−1 涨停分组优先，2026-11-13 裁决「涨停分组名=证据层单一口径」覆盖第三源；
   miss 回退 root 映射板）。boardMapping 增 rootBoard/rootCandidates/t1Final/
   t1Date 留痕；boardSource 仍 `jiuyan_root_trial`（源桶口径不变）。

### 22.3 门链终态（§22 后）

ST → MBL 在池（mbl_terminal **且 end_time≥09:25**）→ 板块均值门（any>0）→
中热额档 [1e8,5e8) → **金额地板 jj≥3e7** → 帧指纹四条 → peakRatio 升序每板
前三 → 全局升序。state.selection 串同步；trialStrength 载荷增 endTime 逐行披露。

### 22.4 验证

- strength 测试：_crow 默认 end_time=09:25:00；掉池保留旧断言反转为挡外
  （poolGateFilteredN）；新增缺 end_time 挡外/地板三档+边界 3e7/001266 盲带
  缩微反例；帧指纹断言改四条+地板细分。
- label 测试：新增 T−1 分组优先/分组 miss 回退两断言用例；旧
  pickedBy=trial_root_strength 断言改 t1_final_missing+rootBoard 留痕。
- 11-24 生产库重算（纯库读零外呼）：001266 出榜（pool+floor 双挡）；
  poolGateFilteredN=31、amountFloorHits={thin:19}、frameGateHits={balanced:2}。
  旧冻结榜 6 只（002008/001266/603228/002655/001229/002913）→ 新榜 6 只
  （002913/603228/002008/002086/002242/000792）：001266 掉池+薄单双挡、
  002655（jj 1990万）/001229（jj 500万）地板挡，软上限 6 空位由
  002086/002242/000792 递补（peakRatio 升序）。板块 T−1 分组对拍：
  002913 算力→AI硬件、002086 海洋经济→大农业、002242 家电→大消费
  （t1_group）；603228/002008 分组 miss 回退 root 板（与推送源榜面一致）。
  11-24 旧冻结档保留作历史审计（不覆写），新口径自下一生产 run 生效。
- review 后续项（P2 登记，不改码）：relay atMblInPool 用 `=== '09:25:00'`
  等值判定，roster mbl_in_pool 用 `>=`；_capped_end 封顶下两者等价，若未来
  出现 >09:25:00 合法串（如夹具 09:25:05）两谓词分叉——relay 收口时对齐。
- 测试：影响面 13 文件 352 passed；全量 5502 passed / 12 failed——12 个
  失败经 HEAD worktree 对拍完全复现=既有漂移（relay 其他子视图静态守卫
  11 个 + kpl_series_compaction 1 个），与本轮无关；其中竞价龙头子视图
  5 个守卫 drift（a435f0e1 tooltip 语义化未同轮）本轮已同步修复。
- review（subagent reviewer，2026-11-24）：无 P0；P1 头注残留「掉池股保留」
  旧合同已改写（002652 口径作废）；P2 mbl_in_pool 增 HH:MM:SS 规范串守卫、
  _crow docstring 数字校正（3e8→1e8）、relay 等值分叉登记。

## 23. 题材深度/延续性 trial 龙头恒「-」根因修复（2026-11-25 用户裁决「彻底解决」）

### 23.1 病案（生产库 + 前端截图实证）

relay 竞价龙头表「题材深度/延续性」两列对**竞价形态（第三源 trial）龙头恒「-」**：
11-24 大族激光 002008（3D打印）/宏英智能 001266（AI影视）、11-25 创源股份 300703
（AI应用）皆空；推送源龙头（浙文影业/中京电子等）有值。长期存在，非随机。

### 23.2 根因（§3 与 §22 设计漂移，数据实证非猜测）

- 读口两列 = **按 board 名精确 join 板块 doc** 的 theme_speculation_depth/
  theme_continuation（`hotlist_jev_auction_routes._row_of`，leader doc 自身恒 None）。
- **§3（2026-11-15）**：trial=root 口径，「仅产 leader doc 不新增 sector doc，
  sector_missing 恒态，即使板名巧合也不注入」——root 与 ABM 口径隔离，「-」是预登记行为。
- **§22（2026-11-24 裁决③）**：trial_new 改过 `ABM.resolve_leader_board`，T−1 涨停
  分组优先 → trial 板**统一到 ABM 口径**（创源股份 board=AI应用 pickedBy=t1_group）。
- **漂移**：§22 统一了口径，但两处旧逻辑没跟改——①注入循环对**所有** trial 一刀切
  跳过（`!= BOARD_SOURCE_TRIAL`），sectorJudgmentState 恒 sector_missing；②板块 doc
  只从推送源 by_board 建，trial-only ABM 板（AI应用 当天无推送股）不建板块档。
  → ABM 口径 trial 龙头既被一刀切排除注入、所在板又无板块档 → 两列恒「-」。
  宏英智能 §22 后 T−1 分组=物理AI（11-24 有物理AI板块档）本可 join，也被一刀切挡掉。

### 23.3 修复（与 §22 单一口径一致，彻底填值非徽章）

新增 `_is_abm_trial(r)`（boardSource=trial 且 pickedBy∈{t1_group,push_bridge,
group_size}）单源判定口径：
1. **分组**：ABM 口径 trial 进 by_board（板块覆盖+ABM peers）；root 回退 trial 仍
   by_board_trial（隔离）。
2. **板块覆盖**：todo_boards 纳入 ABM 口径 trial 板 → trial-only ABM 板建板块档。
3. **注入/sectorJudgmentState**：不再一刀切排除 trial——ABM 口径 trial 同推送源注入
   （有板块档即 injected）；root 回退 trial 仍 sector_missing。
4. build_one sector_judgment/board_codes 同口径分流。
5. **注入循环状态重判与冻结解耦**：原循环把叙事注入+状态重判都关在 `not corpusFrozen`
   内，冻结档（codes+force 重跑复用晨间叙事）状态恒留晨间陈旧 sector_missing；且 leader
   循环设状态时 sector_answers 尚未回填本轮新板块档。改为：root 回退 trial 排除后，
   板块判定行幂等注入（`_inject_auction_sector_judgment` 先剔陈旧行）冻结档亦刷新
   （冻结保护原始语料行，板块判定是 T−1 题材结构派生判答行非未来信息；trial-only
   ABM 板晨间无板块档致冻结叙事缺该行，重跑补入），sectorJudgmentState 随当前板块档
   在场与否重判（injected/sector_missing），chars/estimatedTokens 同步。

效果：创源股份（AI应用 t1_group）获 AI应用 板块档 → 题材深度/延续性填值；宏英智能
（物理AI t1_group）join 物理AI 板块档；root 回退 trial 保持 sector_missing（口径隔离
理由仍成立）。预算：trial-only ABM 板 +1 板块调用/日（同板已有推送档零增量）。

### 23.4 验证

- 新增 `test_trial_abm_caliber_gets_sector_judgment`：t1_group trial-only 板建板块档
  + injected + 叙事含板块判定行；root 回退 trial 同板有推送档仍 sector_missing 且不
  入板块档成员（口径隔离）。既有 root 回退用例（trial_root_strength/t1_final_missing）
  不受影响。
- 新增 `test_frozen_rerun_abm_trial_backfills_sector_judgment`：晨间缺陷冻结档（缺板块
  判定行+sector_missing）codes+force 重跑→板块档重建+冻结叙事幂等补入板块判定行+
  状态重判 injected（corpusFrozen=True 保语料）。
- §3 预登记同步修订（红线 5）；前端值经既有读口 join 流通（无需改渲染）。
- 影响面 operations 921 passed（trial_derive schema 既有漂移除外）。

## 24. 晨间全量链零写入真凶：formTags None 键致 BSON 拒写（2026-11-25）

### 24.1 病案与误判纠正

晨间竞价龙头链「天天故障」、CLI 单股补跑从不故障。此前误判为 jev 上游间歇故障
（TLS 重置）+ parse 崩溃——**错**。真凶与 jev 无关：jev 调用成功（板块档 ok），龙头档
**写库瞬间被 BSON 拒绝**，9 龙头零写入→前端竞价龙头空＝「链不通」。

### 24.2 根因（数据+源码双证）

- 全量 force 重跑复现：`docErrors` 9 股全为 `bson.errors.InvalidDocument: documents
  must have only string keys, key was None`；`leader_label_s≈4`（写库速败非模型耗时）。
- 零 jev mock + 拦截 `replace_one` 递归扫描定位唯一 None 键：
  `corpusState.trialStrengthState.formTags.<None>=172`。
- 源头 `auction_strength.py`：`state["formTags"]={k:_ft.get(k,0) for k in
  ("absorb","lock","flee",None)}`——**显式以 None 为键**计未定形态行。BSON 文档键须
  字符串，None 键致整份龙头档 `replace_one` 拒写。
- **晨间/CLI 分叉**：晨间全量走新鲜派生→trialStrengthState 含 formTags（None 键）→
  写库失败；CLI `--codes --force` 复用冻结选择→trialStrengthState=`selection_frozen`
  （无 formTags）→写库成功。故「只有 CLI 补跑不出故障」。
- 旧测试全绿因 FakeDb 不做 BSON 编码，None 键漏网。

### 24.3 修复（彻查退役死代码，红线 1/2：删除即退役）

初版仅把 None 键改字符串 untagged 是治标补丁；彻查后确认 **formTags 聚合零生产
消费**（仅测试断言），属退役死代码，**整体删除**而非续命：

- 删 `state["formTags"]` 聚合计数 + Counter；逐股 `formTag`（前端承接型/锁死型徽章）
  与 `evaluatedTags`（auction_outcome 结局校准）真有人用，保留。
- **温度计同批退役清理**（§21 marketRegime 已退）：`guardHits` 聚合计数、
  `lockTurnoverStats`、`guardsDisclosureOnly` 三字段全仓库零生产消费（前端「守卫」
  chip 读的是已退役 marketRegime.base.guardHitsTotal，另一字段），同批删除；
  逐股 `form_guard_hits`/`_guardHits` 披露有测试消费保留。`_quantile` 经查被
  auction_disclosure_diagnosis 跨模块导入消费，**保留**（彻查跨模块消费防误删）。
- 新增 `test_roster_state_bson_encodable_no_none_key`：断言 formTags 已删 + 真实
  `bson.encode(state)` 守卫（None 键即抛 InvalidDocument，补 FakeDb 不做 BSON 编码漏网）。
- 试盘冻结 schema 断言改引 `M._FROZEN_SCHEMA`（随常量不漂移）。
- 前端同批清理（用户裁决）：leaders-al.js 删 `alRenderRegime` 函数与 alRefresh 调用，
  index.html 删 `alRegimeRow` 元素（读已退役 nodeFilter.marketRegimeDaily 的恒空死 UI）。
  真实浏览器验收：竞价龙头表 20 行正常渲染、温度计行消失、板块分布/题材深度延续性
  正常；relay 静态守卫 24 passed；console 仅环境性 ws refused（非回归）。

### 24.4 验证

- 零 jev mock 全量：leaderOk=9/9 degraded=0 docErrors={}。
- **真实 jev 全量重跑**：ok=true leaderOkCount=9/9 degraded=0 docErrors=null，17 档全 ok；
  DB trialStrengthState 无 formTags/guardHits/lockTurnoverStats/guardsDisclosureOnly。
- operations + auction_strength + auction_leader_route 904 passed；诊断脚本导入 OK。

## 25. 盘初确认链独立真凶：候选 ts["formTag"] KeyError（2026-11-25）

### 25.1 病案

晨间 09:30+ 盘初确认三槽全失败 `candidates_read_failed:KeyError`（scheduler 日志）。
**独立于 §24 formTags 写库 bug**——是另一条链（open_check）的另一个真凶。

### 25.2 根因（实证）

`auction_open_check._candidates` 构造候选：`"formTag": ts["formTag"]` 直接键访问。
候选=冻结 selection 全出榜行（push∪trial）；**推送源行无 trialStrength.formTag**
（form_tag 仅 trial 股有）→ KeyError。11-25 冻结选择 9 行=1 trial（有 formTag）+
8 push（无）→ `_candidates` 招 KeyError，盘初确认链零候选全断。

### 25.3 修复 + 同类 systematic 扫描

- `ts["formTag"]` → `ts.get("formTag")`（formTag 仅披露不筛，push 股 None 是
  fail-visible 正确态，不伪装）。
- **同类隐患系统扫描**（回答「还有多少真凶」）：竞价链所有对 trialStrength/formTag
  的直接 `[]` 访问逐一核查——auction_leader_label:1156 `tr["trialStrength"]["boardTrialN"]`
  与读口 284/292 `tr["trialStrength"]` 均在 **trial-only 路径**（tr 必为 trial roster
  行，trialStrength 恒在，安全）；唯一混合 push+trial 的直接访问 bug 即本条。

### 25.4 验证

- `_candidates(db,"2026-11-25")` 修复后返回 9 候选（push formTag=None），不再 KeyError。
- 新增 `test_push_candidate_without_formtag_no_keyerror`：冻结档混 trial+push（无
  trialStrength）→ run_open_check_once ok candidates_n=2，push 观测档 formTag=None。
- open_check 18 passed；operations+auction_strength+auction_leader_route 905 passed。

### 25.5 晨间两条断链 accounting

晨间观测到的两条断链均已根因定位+修复+实证：①打标链 formTags None 键 BSON 拒写
（§24，真实全量 9/9 ok）；②盘初确认链候选 formTag KeyError（§25，9 候选恢复）。
同类 bug 已系统扫描，非逐条挤牙膏。

## 26. 三链全面复盘审计（2026-11-25，用户要求一字不漏）

审计范围：竞价龙头打标链 / 竞价试盘采集链 / 盘前投喂确认链，入口→采集→派生→
打标→写库→读口→确认逐段读穿。按已咬过我们的 bug 类排查（BSON 非法键 / 可选字段
直接[] / fail-visible 硬门禁 / 写读 schema 漂移 / 时序窗口 / 退役死代码 / 并发幂等）。

### 26.1 新发现第 3 个问题：盘前确认第 3 槽时序裕度不足（已修）

窗 [09:30,09:32)，第 3 槽 09:31:05 距窗尾仅 55s；独立循环原 60s tick，最坏延迟≈60s，
tick 相位不利时第 3 槽 09:32:0x 才处理→out_of_window 漏观测（相位依赖、非确定）。
修：循环 sleep 60→30s（＜55s 裕度，最坏相位 09:31:35 处理仍在窗）。
回归 `test_third_slot_tick_margin_within_window`：09:31:35 处理 ok；09:32:05（旧 60s
最坏）out_of_window。

### 26.2 逐段审计结论（验证安全，无 bug）

- **试盘采集链**：derive_trial_rows_from_series 全 .get/_f + 结构化 state（series_read_failed/
  no_series_archive/no_ztbuy_visible/plateSourceError 等），行键均 code 字符串；tick 时效窗
  [09:15,09:27) 防御 + early/lateTicksFiltered 留痕；_freeze_due（历史首读/当日 09:25:30 地板+
  静默 15s+09:28 硬兜底）/_save_frozen_trial（replace 幂等 + provenance）/load_trial_rows
  （schema 校验 + 缓存读写失败透明降级）均 fail-visible。trio 投影 fact["bidding_amount"]
  直接访问由 _fact_skeleton 合同恒含四键保证（安全）。
- **打标链**：strength _classify 全 fnum/.get（原料缺 None 不硬判）；trial_strength_roster
  ts_payload/out 行键均字符串（formTags None 键已删）；_label_one doc 键均字符串
  （modelAnswers 源自 JSON 恒字符串键，非 Python None 键）；save_frozen_selection
  fail-visible；子进程调度 stderr Traceback 上浮/超时/结果解析均 fail-visible；读口
  _row_of 全 .get。
- **盘前确认链**：独立 task + 槽幂等 + 按日重置；run_open_check_once 窗门/预算/节奏/
  候选读失败均结构化透出；_judge 有效帧过滤后才会取 price/open（安全）。

### 26.3 本轮三链问题总账（3 个，均已修+实证）

| # | 链 | 真凶 | 修复 | 实证 |
|---|---|---|---|---|
| 1 | 打标 | formTags None 键 BSON 拒写 | 删退役死代码 | 真实全量 9/9 ok |
| 2 | 盘前确认 | 候选 ts[formTag] KeyError | .get | 9 候选恢复+回归 |
| 3 | 盘前确认 | 第 3 槽 60s tick＞55s 裕度 | sleep 30s | 裕度回归 |

广域 1505 passed（operations+auction_strength+auction_leader_route+snapshot_collector）。

## 27. 兜底方案：jev 不可用时试盘选股仍显示个股数据（2026-11-25，用户裁决）

### 27.1 目标与现状审计

目标：jev 模型不可用/网络间歇故障时，**优先保证试盘竞价选出龙头并在竞价龙头页
显示个股数据**（判答可缺席）。现状审计：
- 选股+冻结在 jev 派发**之前**（save_frozen_selection 早于 confirm-budget 门），纯库读
  零 jev——选股本身早已与 jev 解耦。
- 读口 get_auction_leaders 行源=labels∪推送 roster∪trial roster；龙头档缺席时 trial
  roster 回退出 labelMissing 行带完整 trialStrength（`test_get_trial_roster_labelmissing`
  锁定合同）。

### 27.2 唯一缺口：前端过滤

`leaders-al.js alRows()` 原 `filter(r => !r.labelMissing)` 把**所有**缺档行滤掉→jev 挂
时读口回退的试盘选股行全被前端丢弃→页面空白。

### 27.3 修复（前端最小兜底）

- `alRows()` 改 `!r.labelMissing || r.trialStrength`：带 trialStrength 的试盘选股缺档行
  入表；推送源缺档行（无 trialStrength，非试盘选股）仍不进表。
- 竞价涨幅列兜底：auctionPct 缺时取 trialStrength.pct0925（09:25 撮合终值涨幅，同语义）。
- 「未打标」琥珀徽章（行级）+「⚠ 模型不可用·N 只仅试盘数据」chip（工具条），明示
  判答缺席原因；封板/催化/身位/深度/延续列 fail-visible 显「-」不伪装。

### 27.4 验证

- 真实浏览器（8008）注入合成 labelMissing trial 行：渲染「600999 兜底测试股 测试板块
  [竞价形态][未打标] +9.98% -------- 待结算」——个股数据可见、判答缺席明示、pct 兜底生效。
- relay 静态守卫 24 passed；node --check 语法 OK。截图留证。
- 后端兜底合同既有测试锁定（读口 trial roster labelMissing 回退），本轮零后端改动。

## 28. 板块覆盖解除 root 口径隔离：题材深度/延续性全页塌空修复（2026-11-30，用户裁决）

### 28.1 病案

11-30 竞价龙头表题材深度/延续性两列全空：001339 智微智能（物理AI）、300223 君正
股份（3D打印）均 `sectorJudgmentState=sector_missing`，当日 0 板块档。

### 28.2 根因（库证）

- §3/§23 预登记 root 口径隔离：root 回退 trial（pickedBy=push_fallback/
  t1_final_missing/旧 trial_root_strength）仅产 leader doc、不建板块档、不注入 →
  两列恒「-」（预登记行为，非代码回归）。
- 两股 11-27 均封板，但 11-27 韭研 final 分组（7 组 100 股）不含两股、亦无
  「物理AI」「3D打印」组名 → ABM candidates 空 → push_fallback（t1Final=true 留痕）。
- 2026-11-28 推送源退役出选股后龙头全为 trial 单源，root 回退占比成常态
  （11-26:4 只、11-27:4 只、11-30:2/2）→ 隔离所依赖的推送源兜底覆盖消失，全页
  两列实际失效。

### 28.3 修复（解除隔离，覆盖不分口径）

- 板块覆盖不分口径：`by_board_all` 按板名人群全成员建档，ABM 口径与 root 同板名
  共享同一板块档；peers 同口径隔离保留（`by_board`/`by_board_trial` 不变，
  root trial 互为 peers 不混比）。
- 注入/状态统一：龙头 `sector_judgment`/`sectorJudgmentState`/`sectorJudgmentSnapshot`
  不再按口径分流，随板块档在场与否重判（injected/sector_missing）；注入循环
  一刀切跳过删除。
- `todo_boards`/`_rerun_boards` 全口径：codes 重跑自愈语义一致（ok 档不重建不
  覆写，缺档/降级以全成员重建，成员资格不随单股缩水）。
- 证据层语义：root 板名非 T−1 涨停分组名时板块档「板内解析」层缺席（板内解析按
  涨停分组名解析），产业树/题材事件·新闻层在场即按题设「部分缺位降置信」判档，
  三层全缺才 insufficient（不烘值）。
- 预算：+1 板块调用/root 板/日（同板名与 ABM 板重合零增量；11-30 案 +2）。

### 28.4 验证

- `test_trial_all_calibers_get_sector_judgment`（更名自
  `test_trial_abm_caliber_gets_sector_judgment`）：ABM+root 双口径建档注入断言；
  新增 `test_codes_rerun_selfheals_missing_root_sector_doc`；root 回退既有用例
  （t1_final_missing/trial 单源首跑/codes 重跑）断言反转；行政桶剔除仍不建板块档
  （既有用例覆盖）；未归属板仍由建档守卫排除（代码守卫，无专项用例）。
- tests/operations/test_auction_leader_label.py 76 passed。
- 11-30 生产回填（用户确认 4 次 jev 调用）：物理AI/3D打印板块档新建 + 两龙头
  冻结语料重判注入，两列有值。
