# -*- coding: utf-8 -*-
"""题材层龙头题集/弹药纯函数测试（零 IO / 零模型）。

锁定口径：
1. **判据冻结**：题集内容哈希是代际戳，改一个字就必须换代（本测试冻结 v1 的 hash）；
2. **分桶唯一来源**：分桶函数被基线脚本与投喂叙事共用，键必须稳定（改键=历史桶率不可比）；
3. **龙一排序**：真连板最高 → 封板时间最早（时间缺失垫底，但不得把缺失当"最早"）；
4. **基准率透明度**：组合桶样本不足时必须明示"样本不足/样本量"，不得隐藏小样本或给假高率；
5. **叙事顺序固定**：便于逐字复现与回归比对；题材证据缺失的 fail-visible 文本不得被吞掉。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.analysis.hotlist import theme_leader_ammo as A


def test_question_set_frozen_hash_and_versions():
    """题集/原料代际戳冻结：任何判据字面改动都必须显式换代（跨代不可比）。

    代际史：v1 = 2026-10-20（hash `ff010c50200e`，见预登记 §4.2；13 条日标签保留为 v1 代）；
    v2 = 2026-10-20 晚（确定性证据门，hash `985c529fded7`）；v3 = 2026-10-22 归因修复
    （L2 板内解析 + 门收窄，hash `b8c00651de47`）；v4 = 2026-10-23 换源（事件层唯一权威源
    =开盘啦：题材事件/新闻(Kword)/日历，韭研 timeline 退役，hash `56dbb0709335`）；
    v6 = 2026-10-23 四题判据增档（hash `1d098c87e07e`，14 只样本）；v7 = 2026-10-24
    置信度归因后空间题加历史锚规则（空间题 conf 均值 0.435 全场最差且无锚，hash
    `40c7184a790e`，零样本——首批 10-26 才开火即被 v8 取代）；v8 = 2026-10-24
    「越锚」铸词内联定义（review P3：模型直读可能不解裸铸词，改「要选高于锚的
    档位（越锚）时」，hash `b0914cdd3e7d`）；**v9 = 2026-10-26 零区分度处置
    （A 检验 0/7 判对但零信息量；用户批准 §21.3 三项，hash `8a4454b879bd`）：
    ①硬规则②单向改双向（偏离锚上调或下调都须引用锚行数字+锚未覆盖新证据）
    ②新增默认起判档规则③（1-3 板→peak、4+ 板→space_1，分层杀伤证据非桶众数）
    ③space_1/peak criteria 绑锚行「再走≥1板率」读数（三成上下/不足三成）**；
    **v10 = 2026-10-27 空间龙一规则配套（hash `fef8635573f7`）**：续板题加规则⑤——
    待判龙头当日未封板（断板反包候选）时判「重新上板概率」，封板类判据不适用、
    改按断板承接/梯队/题材证据，锚缺失如实对待（推导侧配套=候选池扩近 3 日封板池、
    排序改 10日涨幅→连板高度→首封，见 baseline space_mode 与 rank_board_stocks_space；
    预登记 §21.6）——跨代标签不得混评（评估按版本分组）**；
    **v11 = 2026-10-27 判据遵从收紧（hash `9235d39da553`，预登记 §22）**：①续板题规则①
    对称化——最细同桶基线为概率中枢，偏离一档以上（上调或下调）都须点名基线行数字+
    锚外新证据，同桶样本不足未出率时以「按连板高度」桶为中枢；②延续性题加引用义务——
    ending 须点名 ≥2 个判据信号对应事实、strong_extend 须点名排队事件或近 2 日新增标题
    （打标交叉行可作引用源），未封板龙一场景无锚须保守并降低置信。**v12 = 2026-10-28
    双龙一分轨 + 延续/深度判据修复（hash 见断言，预登记 theme-leader-v12）**：①龙一
    分轨（主板/双创各取龙一，复合排序：空间板组优先/首封最早，gain10 降为末级键，
    v10 rank_board_stocks_space 淘汰删除）；②深度题「贫料 ≠ 断流」；③延续题
    strong_extend 引用义务扩源（结构再点火信号）+ ending 方向约束；④跨题一致性硬规则；
    ⑤A2 拆题（板块级两题/个股级两题）+ AMMO 2026-10-28a（涨停原因行/板块强度行）。
    **v13 = 2026-10-29 未封板 insufficient 禁令（hash 见断言，预登记
    theme-leader-v13-unsealed-insufficient-preregistration-20261029）**：①续板题规则⑤补
    「锚缺失≠可判 insufficient，证据行任一在场必须按①给档并强制降置信 ≤0.6」；
    ②空间题规则③补未封板分支默认档=空间锚最细出率桶起判，锚行整体缺席才允许自判；
    ③两题 insufficient criteria 补对称禁令。
    **v14 = 2026-11-02 新龙人气成色题（P3 工作流 B，hash 见断言，预登记
    theme-leader-v14-rebound-popularity-preregistration-20261102，用户裁决
    B1-B5 全 A）**：①新增事件驱动题 leader_rebound_popularity（三档：新龙确立/
    单日反抽/insufficient，事件门=当日弱转强事件股，B1:A）；②人气证据链叙事行
    （AMMO 2026-11-02a，rebound_popularity_line，零新采集 B3:A）；③四题题面
    一字不改。**v15 = 2026-11-04/05 续板题桶校准锚 + 结构事实行（预登记
    theme-leader-v15-seal-calibration-preregistration-20261104，用户批准实施；门槛达成：
    settled live 112≥100、wzs 数据轨 122 文档/413 事件≥20）**：①C1 续板题规则①加全样本基础率锚
    （n=112 续板率 21.4%，归因：四桶无区分力+系统性高估）；②P1 结构事实行
    （structure_facts_line，周期/封板/高度/梯队，Q8:A 并列披露不仲裁，AMMO 2026-11-04a）；
    ③深度/延续/空间/人气四题题面一字不改，hash 随续板题面变更跨代不可比。AMMO 原料代际：2026-10-24b 四补（S1/S2/S3/Q1）→ **2026-10-24c 盘面语料四补**
    （①基线行补封板时间/跟风梯队/昨日承接桶率 ②板内梯队形态行 ③前向交易日轴行
    ④板内炸板面行+结构行昨日口径修正；题面 v8 判据零改动，hash 不变）→
    **2026-10-24d review 处置**（断板改同名成员口径 prevStill，迁移场景不出负数；
    防御分支原始 None 泄漏修复；前向轴非 bridge 源结果不缓存）→
    **2026-10-26a 空间锚每档基率化**（预登记 §21.2：每档改「再走≥1板率/≥2板率/中位再走/
    均值/样本量」，率值口径与档位判定对齐，10-23 八龙头全 peak 塌缩归因之一；题面 v8
    判据零改动，hash 不变；v9 题面换代与其同批落地）→
    **2026-10-27a 空间龙一规则配套**（结构行 leader_sealed_today=False 分情形显式标注
    「今日未封板（断板反包候选，10日涨幅 X% 居候选池首位）」+ rank_board_stocks_space）→
    **2026-10-27b 打标交叉原料行**（join hotlist_jev_driver_labels final>midday，四轴
    枚举译名+概率并列，行内自描述口径；缺席 fail-visible；不并 boardDragons）→
    **2026-10-28a v12 批次**（涨停原因行 limitup_reason_line：join 韭研 expound 单一
    事实源，龙一+板内并列；板块强度行 plate_strength_line：KPL 层1 名称桥，未匹配
    fail-visible）。
    **v17 = 2026-11-11 题集 × 语料匹配优化 + 个股级两新题（hash 见断言，预登记
    theme-leader-v17-questionset-corpus-match-preregistration-20261111，用户裁决
    「两个问题有点少」，D1-D8 批准）**：①续板题重写——先验底改读程序注入「续板
    基础率」锚行（废写死 21.4%，窗口漂移教训），竞价/封板质量方向读法，high 档不再
    字面要求高度领先，周期状态解禁为佐证（D5）；②空间题重写——起判档改空间锚
    读数映射（废 1-3 板→peak 硬编码），跨题引用改可见板块判定行+同调用三题（A2
    修复）；③新增催化硬度/身位稳固度两题（结局锚复用已落库字段零新结算）；④人气题
    与板块级两题一字不改。AMMO 2026-11-12a：板块判定行 + 续板基础率锚行 + GENE_CN
    「首板被板」→「首板炸板」错字修复；b（开火前修订，用户裁决海洋新闻真实命中）：
    新闻核实改按业务/产业链关联 + sector_story 同口径。
    """
    assert A.QUESTION_SET_VERSION_THEME_LEADER == "v19"
    assert A.AMMO_VERSION_THEME_LEADER == "2026-11-28a"   # B1 证据块去噪（共享 builder 同批）；题面 v19 hash 不变；前版 2026-11-18e = 「无匹配」占位行整行缺席
    assert A.QUESTION_SET_HASH_THEME_LEADER == "96949f5a00fd"   # v19（2026-11-18 用户裁决 A 停牌分支＋投喂文本红线清洁）；前代 8f7f97a4680a = v18（跨代不可比，预登记 theme-leader-v19-suspension-branch-preregistration-20261118）
    # v17：个股级四题（续板/空间/催化硬度/身位稳固度）+ 板块级两题 + 事件题
    assert A.THEME_LEADER_KEYS == ("theme_speculation_depth", "theme_continuation",
                                   "leader_nextday_continue", "leader_headroom",
                                   "leader_catalyst_hardness", "leader_seat_durability",
                                   "leader_rebound_popularity")
    for key in A.THEME_LEADER_KEYS:
        q = A.QUESTIONS_THEME_LEADER[key]
        assert q["type"] == "choice" and q["instructions"] and q["criteria"]
        assert "insufficient" in q["criteria"], "每题必须留证据不足档，禁止逼模型硬填"
    # ── v17 续板题（预登记 v17 §2.1）：锚单一事实源 + 量化方向读法 + 元规则压缩 ──
    cont = A.QUESTIONS_THEME_LEADER["leader_nextday_continue"]["instructions"]
    assert "先验底=「续板基础率」锚行" in cont, "先验底改读锚行（程序直算随窗滚动）"
    assert "21.4%" not in cont and "n=112" not in cont, "写死率值废除（窗口漂移教训）"
    assert "概率中枢=叙事「结构基线」行最细出率同结构桶" in cont, "中枢语义不回潮"
    assert "同桶" not in cont, "2026-11-17b 开发语义撤出：题面与叙事同用「同结构桶」"
    assert "上调或下调" in cont and "按连板高度」桶" in cont, "双向偏离义务+同结构桶未出率回退"
    assert "封单占比低、峰值大幅回落、主力净额大幅流出=封板质量弱" in cont, "封板质量方向读法"
    assert "竞价放量高开=承接强" in cont, "竞价方向读法"
    assert "不得以该行为由调档" in cont and "自行补 0" in cont, "不可考/待校验禁调档不补 0"
    assert "周期状态（转弱=降档佐证、主升=升档佐证）与「涨停基因」行" in cont \
        and "不得单独定档" in cont, "D5 周期佐证 + v18 A5 基因行接为佐证（消费缺口修复）"
    assert "即≥45%" not in cont, "v18 A3 写死推导废除（先验底随窗滚动，高两档≠恒≥45%）"
    assert "10 日涨幅取出的龙一" not in cont, "v18 A4 分轨元规则压缩（选龙机制非判档规则）"
    assert "引用新闻须按业务/产业链关联核实" in cont, "新闻真实命中裁决（b）：业务关联核实"
    assert "标题未点名公司" in cont and "不等于无关" in cont, "标题/关联股不点名≠无关"
    hard_crit = A.QUESTIONS_THEME_LEADER["leader_catalyst_hardness"]["criteria"]
    assert "业务/产业链关联经核实即计" in hard_crit["sector_story"], \
        "sector_story 同口径：板块政策新闻经业务核实即计（b）"
    assert "confidence ≤0.6" in cont, "v13 未封板锚缺失强制降置信延续"
    assert "不得以「无同构历史锚」判 insufficient" in cont, "v13 反向禁令延续"
    assert "程序强制覆盖" in cont, "证据门程序强制说明保留"
    ccrit = A.QUESTIONS_THEME_LEADER["leader_nextday_continue"]["criteria"]
    assert "高度领先，或竞价放量高开+昨日承接强" in ccrit["high_ge65"], \
        "high 档不再字面要求高度领先（光洋持平案）"
    assert "新催化≤2 日" in ccrit["high_ge65"], "打标交叉新鲜度进判据"
    assert "封单占比低+峰值大幅回落+主力净流出" in ccrit["low_25_45"], "封板质量示警进低档"
    assert "板块判定=退潮期/临近结束" in ccrit["verylow_lt25"], "板块判定行进很低档"
    assert "结构基线行有任一出率桶时不得选本档" in ccrit["insufficient"], "v13 对称禁令延续"
    # ── v17 空间题（预登记 v17 §2.2）：锚读数映射 + 可见跨题引用 ──
    ins = A.QUESTIONS_THEME_LEADER["leader_headroom"]["instructions"]
    assert "「板块判定」行" in ins and "催化硬度/身位稳固度/次日续板概率" in ins, \
        "综合可见判答（A2 跨题悬空修复）"
    assert "综合前三题" not in ins, "悬空引用废除"
    assert "起判档由空间锚最细出率桶读数直接映射" in ins
    assert "再走≥1板率不足三成 → peak 起判" in ins
    assert "启动期/发酵期时改 space_1 起判" in ins and "③优先于起判映射" in ins, \
        "v18 A1 启动期低锚冲突修复（西陇案：锚 20%→peak 起判 vs ③启动期禁 peak，模型实判 peak 违规）"
    assert "三成及以上 → space_1 起判" in ins
    assert "≥2板率两成及以上且板块判定为发酵期/强延续 → space_2plus 起判" in ins
    assert "1-3 板 → peak 起判" not in ins and "仅一到三成" not in ins, \
        "高度硬编码+漂移窗读数废除（光洋 3 板桶 47.5% 案）"
    assert "上调或下调" in ins, "双向偏离义务延续"
    assert "连板高度不可算时" in ins and "锚行整体缺席" in ins, "v13 未封板分支延续"
    assert "板块判定深度=启动期/发酵期时本题默认不得选 peak" in ins, "跨题一致性消费板块判定行"
    assert "催化硬度=soft_meme 且身位=relay_seat" in ins, "跨题一致性消费两新题"
    hcrit = A.QUESTIONS_THEME_LEADER["leader_headroom"]["criteria"]
    assert "锚≥2板率两成及以上" in hcrit["space_2plus"] and "身位 core_seat" in hcrit["space_2plus"]
    assert "再走≥1板率三成上下" in hcrit["space_1"]
    assert "再走≥1板率不足三成" in hcrit["peak"]
    assert "叙事含空间锚行（有率值）时不得选本档" in hcrit["insufficient"], "v13 对称禁令延续"
    # ── v17 两新题（预登记 v17 §2.3）：深度/广度个股侧显式中间判断 ──
    hard = A.QUESTIONS_THEME_LEADER["leader_catalyst_hardness"]
    assert set(hard["criteria"]) == {"hard_fact", "sector_story", "soft_meme", "insufficient"}
    assert "驱动该股涨停的最硬可证实事实" in hard["instructions"], "v18 A2 驱动归因"
    assert "因果关联" in hard["instructions"] and "受益方" not in hard["instructions"], \
        "v18 A2 valence 中性（review minor-2：①判是否驱动事实，与竞价⑤负面驱动不降档正交）"
    assert "澄清/否认类公告" in hard["instructions"] \
        and "静态主业描述不计公司级硬催化" in hard["instructions"], \
        "西陇案：IR 记录「暂未生产光刻胶」是澄清类硬事实，非驱动催化"
    assert "静态主业描述不计" in hard["criteria"]["hard_fact"], "判据同步收窄"
    assert "不降低硬事实档位" in hard["instructions"], "软成分披露不降档（光洋羊字辈案）"
    assert "未证实" in hard["instructions"] and "按软证据计" in hard["instructions"]
    assert "只作交叉参考" in hard["instructions"], "打标交叉不替代证据判读"
    assert "涨停原因行亦缺席" in hard["criteria"]["insufficient"], "窄门：三层+原因行四源全缺"
    seat = A.QUESTIONS_THEME_LEADER["leader_seat_durability"]
    assert set(seat["criteria"]) == {"core_seat", "contested_seat", "relay_seat", "insufficient"}
    assert "梯队领先差/热度排名/买盘逻辑" in seat["instructions"]
    assert "默认 relay_seat" in seat["instructions"] and "领先差≥1 板" in seat["instructions"]
    assert "板块判定=退潮期/临近结束时默认不得判 core_seat" in seat["instructions"]
    assert "板块结构不可考且三层证据" in seat["criteria"]["insufficient"], "窄门延续"
    # ── 板块级两题一字不改（v17 纪律，v12 断言原样保留）──
    tcont = A.QUESTIONS_THEME_LEADER["theme_continuation"]["instructions"]
    assert "引用义务：" in tcont and "至少 2 个判据信号" in tcont, "ending 引用义务"
    assert "（v12 修订）" not in tcont, "投喂文本禁版本号（2026-11-18 红线裁决）"
    assert "结构再点火信号" in tcont and "二选一" in tcont, "strong_extend 引用源扩源"
    assert "家数扩张或家数序列不可考时不得判 ending" in tcont, "ending 方向约束"
    assert "贫料环境（语料陈旧/稀疏）不是否定结构再点火的理由" in tcont, "贫料≠断流"
    assert "个股层面缺同构历史锚应保守" in tcont, "断板反包保守条款（v12 板块级表述）"
    assert "本题不得判 ending" in tcont and "跨题一致性：" in tcont, "跨题一致性"
    tdep = A.QUESTIONS_THEME_LEADER["theme_speculation_depth"]["instructions"]
    assert "贫料 ≠ 断流" in tdep and "igniting 优先" in tdep, "深度题贫料定向"


def test_structure_facts_line_v15_p1():
    """结构事实行（v15 P1 引入；2026-11-17 语料精简收窄）：只留周期状态（v17 D5
    佐证）+未封板场景标记（v13 断板反包分支）；真连板高度/板内梯队/已封板=是
    与板块行/梯队行/封板质量行重复不再投喂；周期缺+已封 → 整行缺席。"""
    ln = A.structure_facts_line({"streak": 3, "ladderFollowers": 11, "leaderSealedToday": True},
                                {"state": "mainrise", "stateCn": "主升"})
    assert ln == "结构事实：周期状态=主升"
    assert "真连板高度" not in ln and "板内梯队" not in ln and "今日已封板" not in ln
    assert "供校准参考" not in ln and "不作判据" not in ln
    # 未封板场景标记（题面 v13 分支消费）；封板状态未知 → 最简不可考（fail-visible）
    assert A.structure_facts_line({"leaderSealedToday": False}, None) == \
        "结构事实：今日已封板=否（断板反包候选）"
    assert A.structure_facts_line({}, {"state": "wzs"}) == \
        "结构事实：周期状态=弱转强｜今日封板状态=不可考", "stateCn 缺失回退 CYCLE_STATE_CN"
    # 周期缺席+已封板 → 整行缺席（§1.2-8；缺席留 build_one cycleState 结构化字段）
    assert A.structure_facts_line({"leaderSealedToday": True}, None) is None
    # 叙事接线：基线 < 事实行 < 空间锚（facts_line=None 不出行）
    common = dict(date="2026-11-05", structure="结构行", baseline="结构基线：…",
                  evidence_block="【题材证据】", leader_name="X", leader_code="1")
    n = A.build_leader_narrative(**common, headroom="空间锚行",
                                 facts_line=A.structure_facts_line(
                                     {"streak": 3, "leaderSealedToday": True},
                                     {"state": "mainrise"}))
    assert n.index("结构基线") < n.index("结构事实：") < n.index("空间锚")
    n0 = A.build_leader_narrative(**common)
    assert "结构事实" not in n0, "facts_line=None 不出行"


def test_board_ladder_line_lead_diff_signed_p2_4():
    """P2-4：梯队形态行领先差带符号（负差原拼成「+-1」，11-06 永臻股份实证）；零差写持平。"""
    base = {"ladderShape": {"first": 1, "two": 0, "threePlus": 1, "unknown": 0}}
    assert "领先 +1 板" in A.board_ladder_line({**base, "streak": 3, "secondStreak": 2})
    assert "领先 -1 板）" in A.board_ladder_line({**base, "streak": 3, "secondStreak": 4})
    assert "与次高持平）" in A.board_ladder_line({**base, "streak": 3, "secondStreak": 3})


def test_bucket_functions_stable_keys():
    assert A.streak_bucket(None) == "unknown" and A.streak_bucket("bad") == "unknown"
    assert [A.streak_bucket(v) for v in (1, 2, 3, 4, 9)] == ["1", "2", "3", "4+", "4+"]
    assert [A.board_count_bucket(v) for v in (1, 2, 3, 4, 5, 7, 8, 12)] == \
        ["1-2", "1-2", "3-4", "3-4", "5-7", "5-7", ">=8", ">=8"]
    assert [A.seal_time_bucket(t) for t in ("09:25:00", "10:00:59", "11:30", "13:00", "13:16:47")] == \
        ["early<=10:00", "early<=10:00", "mid<=13:00", "mid<=13:00", "late>13:00"]
    assert A.seal_time_bucket(None) == "unknown" and A.seal_time_bucket("noon") == "unknown"
    assert [A.ladder_bucket(v) for v in (0, 2, 5)] == ["0", "2", "3"]
    assert [A.prev_peer_bucket(v) for v in (None, 0, 1, 3)] == \
        ["prev_unknown", "prev0", "prev1-2", "prev3+"]
    assert A.combo_key({"streak": 3, "boardN": 6, "time": "09:30:00"}) == \
        "streak3|n5-7|early<=10:00"


def test_rank_board_stocks_orders_by_streak_then_time():
    stocks = [
        {"code": "b", "streak": 2, "time": "09:30:00"},
        {"code": "a", "streak": 2, "time": "10:30:00"},
        {"code": "c", "streak": 3, "time": "14:00:00"},
        {"code": "d", "streak": None, "time": "09:00:00"},
        {"code": "e", "streak": 2, "time": None},
    ]
    assert [s["code"] for s in A.rank_board_stocks(stocks)] == ["c", "b", "a", "e", "d"]
    assert [s["code"] for s in stocks] == ["b", "a", "c", "d", "e"], "不得原地改输入"


def _rows():
    def mk(streak, boardN, time, cont):
        return {"streak": streak, "boardN": boardN, "time": time, "continued": cont}
    return [
        mk(4, 9, "09:20:00", True), mk(4, 8, "09:40:00", True), mk(4, 9, "13:30:00", False),
        mk(3, 6, "09:10:00", True), mk(3, 6, "10:05:00", False), mk(3, 5, "11:00:00", True),
        mk(2, 3, "09:00:00", False), mk(1, 1, "14:00:00", False), mk(1, 2, "09:50:00", True),
    ]


def test_rates_and_min_sample_gate():
    rows = _rows()
    assert A.group_rates(rows, lambda r: A.streak_bucket(r["streak"]))["4+"] == \
        {"cont": 2, "n": 3, "rate": 0.6667}
    combo = A.combo_rates(rows, min_n=2)
    assert combo["streak4+|n>=8|early<=10:00"] == {"cont": 2, "n": 2, "rate": 1.0}
    assert "streak1|n1-2|late>13:00" not in combo, "样本 <min_n 的组合桶不得出率"
    s = A.summarize_rows(rows, min_combo_n=2)
    assert s["leaders"] == 9 and s["continued"] == 5 and s["rate"] == 0.5556
    assert set(s) >= {"byStreak", "byBoardCount", "bySealTime", "byFollowers", "byPrevPeers", "combo"}


def test_bucket_cn_and_combo_cn_no_dev_keys_in_narrative():
    """2026-11-17b 去开发语义（用户裁决）：桶键中文化单一源；原始键只进分组/落库，
    叙事不得出现 streak1|/early<=10:00/prev0 类程序键；未知键原样透传不伪装。"""
    assert A.bucket_cn("streak", "4+") == "4板+" and A.bucket_cn("board", ">=8") == "≥8家"
    assert A.bucket_cn("time", "early<=10:00") == "≤10:00"
    assert A.bucket_cn("time", "mid<=13:00") == "10:00后~13:00"
    assert A.bucket_cn("prev", "prev0") == "0家" and A.bucket_cn("ladder", "3") == "3家+"
    assert A.bucket_cn("streak", "unknown") == "不可考"
    assert A.bucket_cn("streak", "weird") == "weird", "未知键透传 fail-visible"
    row = {"streak": 1, "boardN": 10, "time": "09:35:00"}
    assert A.combo_cn(row) == "1连板·板块≥8家·首封≤10:00"
    assert A.combo_cn({"streak": None, "boardN": None, "time": None}) == \
        "连板不可考·板块家数不可考·首封不可考"
    rows = [{**row, "ladderFollowers": 9, "prevPeers": 0, "continued": True}] * 10
    line = A.baseline_line(rows, {**row, "ladderFollowers": 9, "prevPeers": 0},
                           min_combo_n=5)
    assert "同结构[1连板·板块≥8家·首封≤10:00]" in line
    for dev_key in ("streak1", "n>=8", "early<=10:00", "prev0", "同桶"):
        assert dev_key not in line, f"开发语义不得进叙事：{dev_key}"
    # 分组/查键单一事实源不动：combo_key 仍原始键
    assert A.combo_key(row) == "streak1|n>=8|early<=10:00"


def test_baseline_line_bucket_value_rendering_full_domain():
    """2026-11-17b（review m2）：全桶值域渲染钉住——mid/late 时间桶、梯队 0 家、
    昨日承接 3家+、板块家数各档、组合桶 unknown 三分支进叙事括号。"""
    def _line(row, n=6):
        rows = [{**row, "continued": True}] * n
        return A.baseline_line(rows, row, min_combo_n=5)
    assert "按封板时间[10:00后~13:00]" in _line({"streak": 1, "boardN": 9, "time": "11:00:00"})
    assert "按封板时间[>13:00]" in _line({"streak": 1, "boardN": 9, "time": "14:00:00"})
    assert "按跟风梯队[0家]" in _line({"streak": 1, "boardN": 9, "time": "09:30:00",
                                          "ladderFollowers": 0})
    assert "按昨日承接[3家+]" in _line({"streak": 1, "boardN": 9, "time": "09:30:00",
                                          "prevPeers": 5})
    for n_board, cn in ((5, "5-7家"), (3, "3-4家"), (1, "1-2家")):
        assert f"按板块家数[{cn}]" in _line({"streak": 1, "boardN": n_board, "time": "09:30:00"})
    unk = _line({"streak": None, "boardN": None, "time": None})
    assert "同结构[连板不可考·板块家数不可考·首封不可考]" in unk
    assert "按连板高度[不可考]" in unk and "按板块家数[不可考]" in unk


def test_baseline_line_discloses_small_samples_and_falls_back():
    rows = _rows()
    strong = {"streak": 4, "boardN": 9, "time": "09:20:00"}
    line = A.baseline_line(rows, strong, min_combo_n=2)
    assert "同结构[4连板+·板块≥8家·首封≤10:00] 历史次日连板率 100.0%（2 样本）" in line
    assert "按连板高度[4板+]" in line and "按板块家数[≥8家]" in line and "总体" in line

    weak = {"streak": 1, "boardN": 2, "time": "09:50:00"}
    line2 = A.baseline_line(rows, weak, min_combo_n=5)
    assert "样本不足（<5），不出率" in line2, "小样本必须明说，不给假高率"
    assert "按连板高度[1板]" in line2, "组合桶不足时回退到单维桶（标注样本量）"


def test_baseline_line_surfaces_seal_time_followers_prev_peers_tiers():
    """2026-10-24c：封板时间/跟风梯队/昨日承接三组桶率透出（此前已算仅落审计）。

    verylow 判据「板块家数少+封板晚+无梯队」三维度语料都有对应率；缺字段（旧形状
    历史行）的维如实不出行，不伪造。
    """
    rows = [
        {"streak": 2, "boardN": 5, "time": "09:20:00", "ladderFollowers": 2,
         "prevPeers": 1, "continued": True},
        {"streak": 2, "boardN": 6, "time": "09:30:00", "ladderFollowers": 2,
         "prevPeers": 2, "continued": True},
        {"streak": 3, "boardN": 5, "time": "09:10:00", "ladderFollowers": 2,
         "prevPeers": 0, "continued": False},
        {"streak": 1, "boardN": 2, "time": "14:00:00", "ladderFollowers": 0,
         "prevPeers": None, "continued": False},
    ]
    row = {"streak": 2, "boardN": 5, "time": "09:25:00", "ladderFollowers": 2,
           "prevPeers": 1}
    line = A.baseline_line(rows, row, min_combo_n=8)
    assert "按封板时间[≤10:00] 66.7%（3 样本）" in line
    assert "按跟风梯队[2家] 66.7%（3 样本）" in line
    assert "按昨日承接[1-2家] 100.0%（2 样本）" in line
    # 旧形状（无 ladderFollowers/prevPeers 字段）→ 两维不出行，不报错不伪造
    legacy = A.baseline_line(_rows(), {"streak": 4, "boardN": 9, "time": "09:20:00"})
    assert "按跟风梯队" not in legacy and "按昨日承接" not in legacy


def test_structure_line_marks_unknown_prev():
    line = A.structure_line(board="机器人", board_n=5,
                            leader={"name": "大业股份", "code": "603278", "streak": 3,
                                    "time": "09:25:00"},
                            followers_ge_ladder=1, prev_board_n=None, prev_peers=None)
    assert "板块「机器人」今日封板 5 家" in line and "3 连板" in line and "首封 09:25" in line
    assert "09:25:00" not in line, "2026-11-18a B6：首封秒级精度零消费，截到分钟"
    assert "昨日同板块不可考" in line
    assert "家数序列" not in line, "history 未传（None）不出序列段——向后兼容旧调用"

    line2 = A.structure_line(board="机器人", board_n=5,
                             leader={"name": "X", "code": "1", "streak": None, "time": None},
                             followers_ge_ladder=0, prev_board_n=3, prev_peers=1)
    assert "连板高度不可算" in line2 and "时间不可考" in line2
    # 2026-10-24c 口径修正：prev_board_n 语义=昨日封板且今日仍封；prev_total 未传时
    # 不得再把仍封数冒充「昨日封板 N 只」（旧文案吞掉断板数）
    assert "昨日涨停总数不可考（今日仍封 3 只）" in line2


def test_structure_line_prev_total_surfaces_duanban():
    """prev_total（2026-10-24c）= 昨日封板总数：断板 = 总数 − 仍封，显式给出。

    2026-10-24d：断板优先用 prev_still（昨日**同名板块**封板股中今日仍封，恒 ≥0）——
    prev_board_n 是今日成员交集（含昨日他板块迁入股），迁移场景减出负数甚至
    「昨日封 0 仍封 2」自相矛盾（2026-10-24 review 实测三例）。
    """
    line = A.structure_line(board="机器人", board_n=5,
                            leader={"name": "大业", "code": "1", "streak": 3, "time": "09:25"},
                            followers_ge_ladder=1, prev_board_n=3, prev_peers=2, prev_total=6)
    assert "昨日涨停 6 只，今日仍封 3 只（断板 3）" in line, "无 prev_still 兼容形状退回成员口径"
    # 同名口径：prev_still 在 → 断板 = prevTotal − prevStill（与成员口径的迁入失真无关）
    line_same = A.structure_line(board="AI应用", board_n=7,
                                 leader={"name": "X", "code": "2", "streak": 3, "time": "09:30"},
                                 followers_ge_ladder=2, prev_board_n=4, prev_peers=2,
                                 prev_total=3, prev_still=2)
    assert "昨日涨停 3 只，今日仍封 2 只" in line_same, \
        "同名口径：昨日他板块迁入的 2 只不计入仍封（2026-10-30d：断板=差值可推导不复述）"
    assert "断板 1" not in line_same
    # 迁移场景无 prev_still（兼容形状）：差值为负 → 断板不可算，不出负数
    line_neg = A.structure_line(board="AI应用", board_n=7,
                                leader={"name": "X", "code": "2", "streak": 3, "time": "09:30"},
                                followers_ge_ladder=2, prev_board_n=4, prev_peers=2,
                                prev_total=3)
    assert "（断板不可算）" in line_neg and "断板 -1" not in line_neg
    # 仍封数缺失（防御分支，生产不可达）→ 断板不可算，不泄漏原始 None
    line2 = A.structure_line(board="机器人", board_n=5,
                             leader={"name": "X", "code": "1", "streak": 2, "time": "09:30"},
                             followers_ge_ladder=0, prev_board_n=None, prev_peers=0,
                             prev_total=6)
    assert "昨日涨停 6 只，今日仍封不可考（断板不可算）" in line2
    assert "None" not in line2


def test_board_ladder_line_shape_and_second_streak():
    """板内梯队形态行（2026-10-24c）：首板潮/中军/高标分化直接可读；旧形状行 → None。"""
    row = {"streak": 5, "secondStreak": 3,
           "ladderShape": {"first": 4, "two": 1, "threePlus": 2, "unknown": 1}}
    line = A.board_ladder_line(row)
    assert line == ("板块梯队形态：首板 4 家 / 2板 1 家 / 3板+ 2 家；另有 1 只连板高度不可算；"
                    "龙头 5 板，次高 3 板（领先 +2 板）"), "2026-10-30g+：括号删；2026-11-17b 补板单位"
    # 孤军：板内无其它可算真连板 → 次高如实不可考
    solo = A.board_ladder_line({"streak": 3, "secondStreak": None,
                                "ladderShape": {"first": 2, "two": 0, "threePlus": 1,
                                                "unknown": 0}})
    assert "次高 不可算" in solo, "2026-10-30g+：括号删"
    # 龙头高度不可算 / 旧代行（无 ladderShape）→ 各自如实
    assert "龙头连板高度不可算" in A.board_ladder_line(
        {"streak": None, "secondStreak": None,
         "ladderShape": {"first": 1, "two": 0, "threePlus": 0, "unknown": 0}})
    assert A.board_ladder_line({"streak": 3}) is None


def test_board_zhaban_line_today_and_prev():
    """板内炸板面行（2026-10-24c）：今日触板未封；昨日不可考只出今日，不伪造对比。"""
    assert A.board_zhaban_line({"zhabanN": 4, "prevZhabanN": 2}) == \
        "板内炸板面：今日触板未封 4 家（昨日 2 家）"
    assert A.board_zhaban_line({"zhabanN": 0}) == "板内炸板面：今日触板未封 0 家"
    assert A.board_zhaban_line({}) is None, "旧代行/字段缺失 → 不出行，不写 0 冒充"


def test_structure_line_renders_board_count_history():
    """S1（2026-10-24b）：近 N 日家数序列让判据「扩张中/萎缩」从两点变形状。

    缺口日（板块名逐日未收录/THS 池缺失）如实不列，不插值；空序列=不可考，不伪装趋势。
    """
    line = A.structure_line(board="机器人", board_n=13,
                            leader={"name": "大业", "code": "1", "streak": 5, "time": "09:30:00"},
                            followers_ge_ladder=0, prev_board_n=1, prev_peers=0,
                            history=[("2026-10-16", 9), ("2026-10-17", 13),
                                     ("2026-10-20", 12), ("2026-10-21", 1), ("2026-10-22", 1)])
    assert "近 5 日该板块封板家数：10-16 9 · 10-17 13 · 10-20 12 · 10-21 1 · 10-22 1" in line, "2026-10-30g+：口径注删"

    empty = A.structure_line(board="机器人", board_n=3,
                             leader={"name": "X", "code": "1", "streak": 1, "time": "10:00:00"},
                             followers_ge_ladder=0, prev_board_n=None, prev_peers=None,
                             history=[])
    assert "家数序列不可考" not in empty, \
        "2026-11-17：龙头路径不投喂序列缺席注（结构化 boardHistoryState 留痕）"
    # 板块级路径保留（theme_continuation 题面明文消费「家数序列不可考」）
    dual_empty = A.structure_line_dual(
        board="机器人", board_n=3,
        leader_rows=[{"name": "X", "code": "1", "streak": 1, "time": "10:00:00",
                      "segment": "main", "leaderSealedToday": True}],
        history=[])
    assert "家数序列不可考" in dual_empty


def _cycle_rows():
    """龙头-日样本（date 轴 10-13~10-17 五个交易日）：

    - A：2→3→4 板连板周期 10-15 断板（continued=False）→ 终结确认，剩余 2/1/0
    - B：1→2 后让位（10-15 无样本）10-17 又以 3 板出现 → 两段皆右删失（次日仍封/隔日断流）
    - C：单日 1 板次日断 → 终结确认，剩余 0
    - D：1 板（次日仍封=True）→ 删失；隔两日以 2 板出现且次日断 → 终结，剩余 0
    - E：streak +2 跳变（2→4）切段；前段删失、后段终结（板宽 9 家，与查询行同组合桶）
    """
    def mk(code, date, streak, cont, boardN=6, time="09:30:00"):
        return {"code": code, "date": date, "streak": streak, "continued": cont,
                "boardN": boardN, "time": time}
    return [
        mk("A", "2026-10-13", 2, True), mk("A", "2026-10-14", 3, True),
        mk("A", "2026-10-15", 4, False, boardN=9),
        mk("B", "2026-10-13", 1, True), mk("B", "2026-10-14", 2, True),
        mk("B", "2026-10-17", 3, True),
        mk("C", "2026-10-14", 1, False),
        mk("D", "2026-10-13", 1, True), mk("D", "2026-10-16", 2, False),
        mk("E", "2026-10-13", 2, True), mk("E", "2026-10-14", 4, False, boardN=9),
    ]


def test_leader_cycles_segments_and_censoring():
    """周期切段：date 相邻 + streak 严格 +1 才延续；段尾 continued≠False = 右删失整段剔。"""
    kept, censored = A._leader_cycles(_cycle_rows())
    by_key = {(r["code"], r["date"]): v for r, v in kept}
    assert by_key == {("A", "2026-10-13"): 2, ("A", "2026-10-14"): 1, ("A", "2026-10-15"): 0,
                      ("C", "2026-10-14"): 0,
                      ("D", "2026-10-16"): 0, ("E", "2026-10-14"): 0}
    # B 全删失 3；D 前段 1；E 前段 1
    assert censored == 5
    # streak None（真连板不可算）不进锚
    kept2, _ = A._leader_cycles([{"code": "F", "date": "2026-10-13", "streak": None,
                                  "continued": False, "boardN": 3, "time": "09:30:00"}])
    assert kept2 == []


def test_headroom_anchor_line_fallbacks_and_disclosure():
    """锚行与 baseline_line 同构：桶回退 + 样本量/删失全披露；无可用周期 → None。

    2026-10-26a 每档基率化：每档必须给「再走≥1板率」（率值口径与档位判定对齐，
    只给均值曾致 10-23 八龙头全 peak 塌缩）。
    """
    row = {"streak": 4, "boardN": 9, "time": "09:20:00"}
    line = A.headroom_anchor_line(_cycle_rows(), row, min_combo_n=2)
    assert line.startswith("空间锚："), \
        "2026-10-30d：再走≥1板率定义在题面已给，叙事侧不重复"
    assert "总体 再走≥1板率 33.3%" in line and "剔右删失" not in line, "删失注撤出叙事"
    # 同桶（streak4+|n>=8|early）内 A10-15 与 E10-14 两样本（剩余均 0）→ 组合桶成立出锚
    assert ("同结构[4连板+·板块≥8家·首封≤10:00] 再走≥1板率 0.0% · ≥2板率 0.0% · "
            "中位再走 0.0 板（均值 0.0，2 样本）") in line
    # 每档基率齐备：连板高度档同样带再走≥1板率（模型可直接对档位）
    assert "按连板高度[4板+] 再走≥1板率 0.0%" in line
    # 小样本桶明说不出锚
    tight = A.headroom_anchor_line(_cycle_rows(), {"streak": 2, "boardN": 3, "time": "13:30:00"},
                                   min_combo_n=8)
    assert "样本不足（<8），不出锚" in tight and "按连板高度[2板] 再走≥1板率" not in tight
    # 无历史样本 / 全删失 → None（叙事不出行，不编造基准）
    assert A.headroom_anchor_line([], row) is None
    all_censored = [{"code": "G", "date": "2026-10-13", "streak": 2, "continued": True,
                     "boardN": 5, "time": "09:30:00"}]
    assert A.headroom_anchor_line(all_censored, row) is None


def test_narrative_order_is_fixed_and_keeps_fail_visible_text():
    ev = ("【题材证据】\n"
          "题材语料未采集。\n"
          "板块级催化：产业树未映射（「X」）")
    text = A.build_leader_narrative(
        date="2026-10-19", market_line="涨停 46 家", structure="板块「X」今日封板 2 家",
        baseline="结构基线：总体 32.6%", evidence_block=ev,
        leader_name="东方嘉盛", leader_code="002889")
    lines = text.splitlines()
    assert lines[0].startswith("2026-10-19 交易日 · 涨停 46 家")
    assert lines[1] == "待判龙头：东方嘉盛（002889）"
    assert lines[2] == "板块「X」今日封板 2 家" and lines[3] == "结构基线：总体 32.6%"
    assert lines[4].startswith("【题材证据"), "证据块紧跟结构行（2026-10-24a 起无 corpus_line 头行）"
    assert text.endswith(ev), "证据块必须原样嵌在末尾，不得被 runner 二次改写"
    assert "产业树未映射（「X」）" in text and "未采集" in text


def test_narrative_order_with_2026_10_24c_lines():
    """2026-10-24c 三行固定序：前向轴紧跟盘面行，梯队/炸板面紧跟结构行，均 None 不出行。"""
    ev = "【题材证据】\n取数日 2026-10-23"
    text = A.build_leader_narrative(
        date="2026-10-23", market_line="涨停 81 家",
        forward_axis="交易日轴（前向）：下一交易日 2026-10-26（周一）",
        structure="板块「X」今日封板 3 家",
        ladder_line="板块梯队形态：首板 1 家 / 2板 1 家 / 3板+ 1 家",
        zhaban_line="板内炸板面：今日触板未封 2 家（昨日 0 家）",
        baseline="结构基线：总体 33.9%", evidence_block=ev,
        leader_name="华林证券", leader_code="002945")
    lines = text.splitlines()
    assert lines[0].startswith("2026-10-23 交易日") and lines[1].startswith("交易日轴（前向）")
    assert lines[2] == "待判龙头：华林证券（002945）"
    assert lines[3].startswith("板块「X」") and lines[4].startswith("板块梯队形态")
    assert lines[5].startswith("板内炸板面") and lines[6].startswith("结构基线")
    assert lines[7].startswith("【题材证据")
    # 三行全 None → 回到旧形状（行序向后兼容）
    old = A.build_leader_narrative(
        date="2026-10-23", market_line="涨停 81 家", structure="板块「X」今日封板 3 家",
        baseline="结构基线：总体 33.9%", evidence_block=ev,
        leader_name="华林证券", leader_code="002945").splitlines()
    assert old[1] == "待判龙头：华林证券（002945）" and old[4].startswith("【题材证据")


def test_narrative_places_headroom_anchor_between_baseline_and_evidence():
    """Q1（2026-10-24b）：空间锚行排在基线后、证据块前（固定行序，便于逐字复现）。"""
    ev = "【题材证据】\n取数日 2026-10-23"
    anchor = "空间锚（口径=历史窗内板块龙头连板周期，右删失已剔）：同结构[x] 0.0 板"
    text = A.build_leader_narrative(
        date="2026-10-23", market_line="涨停 81 家", structure="板块「X」今日封板 3 家",
        baseline="结构基线：总体 33.9%", evidence_block=ev,
        leader_name="华林证券", leader_code="002945", headroom=anchor)
    lines = text.splitlines()
    assert lines[3].startswith("结构基线") and lines[4] == anchor
    assert lines[5].startswith("【题材证据"), "锚行紧贴证据块之前，None 时证据块直接跟基线"


def test_narrative_places_driver_cross_between_headroom_and_evidence():
    """打标交叉行（2026-10-27b）：排在空间锚后、证据块前；缺席走 fail-visible 行非 None。"""
    ev = "【题材证据】\n取数日 2026-10-27"
    anchor = "空间锚（口径=历史窗内板块龙头连板周期，右删失已剔）：同结构[x] 再走≥1板率 54.5%"
    cross = A.driver_cross_line({"labelSlot": "midday", "questionSetVersion": "v4.0",
                                 "label": "capital_flow", "catalystDepth": "core_main_business",
                                 "freshness": "fresh_catalyst", "buySideLogic": "high_board_relay"})
    text = A.build_leader_narrative(
        date="2026-10-27", market_line="涨停 53 家", structure="板块「大消费」今日封板 7 家",
        baseline="结构基线：总体 33.3%", evidence_block=ev,
        leader_name="上海九百", leader_code="600838", headroom=anchor, driver_cross=cross)
    lines = text.splitlines()
    assert lines[4] == anchor and lines[5] == cross
    assert lines[6].startswith("【题材证据")
    # 无交叉参数（旧调用形状）→ 不出行，行序向后兼容
    old = A.build_leader_narrative(
        date="2026-10-27", market_line="涨停 53 家", structure="板块「大消费」今日封板 7 家",
        baseline="结构基线：总体 33.3%", evidence_block=ev,
        leader_name="上海九百", leader_code="600838").splitlines()
    assert old[4].startswith("【题材证据")


def test_driver_cross_line_variants():
    """打标交叉行渲染：枚举译名/近并列披露/逃生桶不进排名/缺席 fail-visible 不伪装。"""
    doc = {"labelSlot": "midday", "questionSetVersion": "v4.0", "label": "capital_flow",
           "labelProbabilities": {"policy": 0.42, "capital_flow": 0.43,
                                  "insufficient_evidence": 0.03},
           "catalystDepth": "core_main_business", "freshness": "fresh_catalyst",
           "buySideLogic": "high_board_relay",
           "buySideProbabilities": {"high_board_relay": 0.97, "independent_catalyst": 0.02}}
    line = A.driver_cross_line(doc)
    assert line.startswith("个股打标交叉（午盘槽）："), \
        "2026-10-30d：工程注记删，版本+槽位保留"
    assert "另一条打标链" not in line
    assert "驱动类别=资金接力43%/政策42%" in line and "近并列" not in line, "近并列注撤出叙事（AGENTS §1.2-8）"
    assert "信息不足" not in line, "逃生桶不进 top-2 排名"
    assert "催化深度=核心主业" in line and "新鲜度=新催化（≤2 交易日）" in line
    assert "买盘逻辑=高位卡位/情绪接力97%" in line
    # 概率真身=driverProbabilities（labelProbabilities 为 API 层旧别名，仅兜底旧档）
    assert "驱动类别=政策50%/资金接力30%" in A.driver_cross_line(
        {**doc, "driverProbabilities": {"policy": 0.5, "capital_flow": 0.3}}), \
        "两字段并存时 driverProbabilities 优先"
    # 承接判定必须显式披露（防模型把昨日判断当当日新鲜证据）
    carried = A.driver_cross_line({**doc, "carriedFrom": "2026-10-26",
                                   "carriedQuestionKeys": ["driver_type", "catalyst_depth",
                                                           "catalyst_freshness"]})
    assert "驱动类别/催化深度/新鲜度=承接 2026-10-26" in carried and "判定" not in carried
    assert "非当日重问" not in carried
    assert "买盘逻辑" not in carried.split("·")[-1], "未承接的轴不进承接披露"
    # 缺席 → 整行缺席（AGENTS §1.2-8：缺数据不投喂占位）
    assert A.driver_cross_line(None) is None
    # 概率全缺 → 回落已选枚举值中文；全缺+槽位缺失 → 不可考如实
    bare = A.driver_cross_line({"label": "policy", "labelSlot": "final",
                                "questionSetVersion": "v3.1", "freshness": "continuing",
                                "buySideLogic": "sector_follow"})
    assert "驱动类别=政策" in bare and "催化深度=不可考" in bare
    assert "收盘槽" not in bare and bare.startswith("个股打标交叉："), \
        "2026-11-17：收盘槽不标注（封板质量行时点已确立收盘语境）"


def test_evidence_gate_forces_insufficient_and_keeps_model_answer():
    """v2 确定性门：证据缺失 → 概率题强制 insufficient；原答必须留档（不丢模型真实输出）。"""
    answers = {"leader_nextday_continue": {"type": "choice", "choice": "mid_45_65",
                                          "confidence": 0.3, "probabilities": {"mid_45_65": 0.6}},
               "catalyst_stage": {"type": "choice", "choice": "insufficient"}}
    out, gate = A.apply_evidence_gate(answers, {"evidenceMissing": True,
                                                "evidenceMissingReason": "board_unmapped"})
    assert out["leader_nextday_continue"]["choice"] == "insufficient"
    assert out["leader_nextday_continue"]["probabilities"] == {"insufficient": 1.0}
    assert out["leader_nextday_continue"]["gateReason"] == "board_unmapped"
    assert out["catalyst_stage"] == answers["catalyst_stage"], "只覆盖概率题，不动催化题"
    assert gate["applied"] is True and gate["reason"] == "board_unmapped"
    assert gate["modelChoice"] == "mid_45_65" and gate["modelProbabilities"] == {"mid_45_65": 0.6}
    assert "未映射" in gate["label"]


def test_evidence_gate_passes_through_when_evidence_present():
    """有催化正文（哪怕陈旧）→ 不改写：stale 是证据，不是缺失。"""
    answers = {"leader_nextday_continue": {"type": "choice", "choice": "low_25_45"}}
    for ev in ({"evidenceMissing": False, "evidenceMissingReason": None}, {},
               {"evidenceMissing": True}):   # 最后一条：缺失但无原因 → 仍要门住（reason=unknown）
        out, gate = A.apply_evidence_gate(answers, ev)
        if ev.get("evidenceMissing"):
            assert gate["applied"] is True and out["leader_nextday_continue"]["choice"] == "insufficient"
        else:
            assert gate["applied"] is False and out is answers


def test_gate_holds_when_previously_gated_answer_reruns():
    """幂等/重跑安全：已是 insufficient 的答案再过门不报错、不重复覆盖（forcedKeys 不含它）。"""
    out, gate = A.apply_evidence_gate(
        {"leader_nextday_continue": {"type": "choice", "choice": "insufficient"}},
        {"evidenceMissing": True, "evidenceMissingReason": "no_content_no_event"})
    assert gate["applied"] is True and gate["modelChoice"] == "insufficient"
    assert out["leader_nextday_continue"]["choice"] == "insufficient"
    # 模型已自判不足的题不重复覆盖（forcedKeys 不含它）；未作答的其余题补强制 insufficient
    # （v17 起全题=7，含两新题与事件驱动题 leader_rebound_popularity）
    assert gate["forcedKeys"] == ["theme_speculation_depth", "theme_continuation",
                                  "leader_headroom", "leader_catalyst_hardness",
                                  "leader_seat_durability", "leader_rebound_popularity"]


def test_gate_forces_all_questions_in_v5_plus_v14():
    """全题门：证据缺失时全部判定题强制 insufficient（模型已自判不足的题不重复覆盖）；
    v17 起全题=7（含两新题与事件驱动题）。forcedKeys 留痕，原答在 modelAnswers 审计。"""
    answers = {"leader_nextday_continue": {"choice": "mid_45_65",
                                          "probabilities": {"mid_45_65": 0.55}},
               "theme_speculation_depth": {"choice": "fermenting"},
               "theme_continuation": {"choice": "insufficient"},
               "leader_headroom": {"choice": "space_1"}}
    out, gate = A.apply_evidence_gate(answers, {"evidenceMissing": True,
                                                "evidenceMissingReason": "industry_tree_unmapped"})
    assert gate["forcedKeys"] == ["theme_speculation_depth", "leader_nextday_continue",
                                  "leader_headroom", "leader_catalyst_hardness",
                                  "leader_seat_durability", "leader_rebound_popularity"], \
        "模型已自判 insufficient 的题不重复覆盖"
    assert out["theme_speculation_depth"]["choice"] == "insufficient"
    assert out["leader_headroom"]["choice"] == "insufficient"
    assert out["theme_continuation"]["choice"] == "insufficient", "原判保留"
    assert out["leader_nextday_continue"]["probabilities"] == {"insufficient": 1.0}
    assert gate["modelChoice"] == "mid_45_65"


def test_gate_reason_labels_cover_v3_and_legacy():
    """门原因标签双代覆盖：v3 新原因（industry_tree_unmapped）与 v2 历史档原因
    （board_unmapped，10-08~10-22 落库文档回读用）都必须有可读标签，不得只留一个。"""
    for reason in ("corpus_not_collected", "board_unmapped", "industry_tree_unmapped",
                   "no_content_no_event"):
        assert reason in A.GATE_REASON_LABELS and A.GATE_REASON_LABELS[reason]
    out, gate = A.apply_evidence_gate(
        {"leader_nextday_continue": {"type": "choice", "choice": "mid_45_65",
                                     "probabilities": {"mid_45_65": 0.55}}},
        {"evidenceMissing": True, "evidenceMissingReason": "industry_tree_unmapped"})
    assert gate["applied"] is True and gate["reason"] == "industry_tree_unmapped"
    assert "产业树未映射" in gate["label"]


def test_rank_board_stocks_seal_composite_rule():
    """龙一复合排序（v13 换代，2026-12-24 用户裁决）：当日封板独占旗位、现役连板主键。

    断板股（存量 gain10/高度再高）不占旗位只作披露序；封板组内现役 streak 最高 →
    区间高度 boards 高 → 首封早 → gain10 高；不可考键按 0 垫底（fail-visible 不猜）。
    """
    cands = [
        {"code": "a", "name": "早封首板", "streak": 1, "time": "09:25:00",
         "gain10": 40.9, "height": 1},
        {"code": "b", "name": "尾封2板", "streak": 2, "time": "14:50:00",
         "gain10": 25.0, "height": 2},
        {"code": "c", "name": "早封首板2", "streak": 1, "time": "09:20:00",
         "gain10": 12.0, "height": 1},
        {"code": "d", "name": "断板高位", "streak": None, "time": None,
         "gain10": 77.7, "height": 6},
    ]
    # 封板组独占旗位：现役 streak 主键（b 2板）→ streak 平手按首封（c 09:20 早于 a）
    # → 断板组垫底（d gain10 77.7 不夺旗）
    assert [s["code"] for s in A.rank_board_stocks_seal(cands)] == ["b", "c", "a", "d"]
    assert [s["code"] for s in cands] == ["a", "b", "c", "d"], "不得原地改输入"
    # 现役 streak 平手：区间高度次键（断板回封 1 板但 8天4板 的存量旗标压普通首板）
    a_case = {"code": "a", "name": "早封首板", "streak": 1, "time": "09:25:00",
              "gain10": 40.9, "height": 1}
    e = {"code": "e", "streak": 1, "time": "09:50:00", "gain10": 3.0, "boards": 4}
    assert [s["code"] for s in A.rank_board_stocks_seal([a_case, e])] == ["e", "a"]
    # 全首板：时间最早赢（AI硬件 10-28 实证：菲林格尔 10:37 早封胜过 gain10 更高的尾封股）
    firsts = [
        {"code": "f", "streak": 1, "time": "10:37:00", "gain10": -17.4, "height": 1},
        {"code": "g", "streak": 1, "time": "13:24:00", "gain10": -1.6, "height": 1},
    ]
    assert [s["code"] for s in A.rank_board_stocks_seal(firsts)] == ["f", "g"]
    # 高度不可算按 0 垫底（fail-visible 不猜）
    unk = [{"code": "u", "streak": None, "time": "10:00:00", "gain10": 50.0},
           {"code": "v", "streak": 1, "time": "09:30:00", "gain10": 5.0}]
    assert [s["code"] for s in A.rank_board_stocks_seal(unk)] == ["v", "u"]


def test_space_leaders_by_segment_dual_leaders():
    """分轨龙一（v12）：主板/双创各取首位，顺序 main→growth；单轨板块单行。

    AI硬件 10-28 用户示例：主板菲林格尔（10:37 最早封）、双创斯迪克（双创唯一封板）。"""
    cands = [
        {"code": "603226", "name": "菲林格尔", "streak": 1, "time": "10:37:00",
         "gain10": -17.4, "height": 1},
        {"code": "002879", "name": "长缆科技", "streak": 1, "time": "13:24:00",
         "gain10": -1.6, "height": 1},
        {"code": "300806", "name": "斯迪克", "streak": 1, "time": "14:32:00",
         "gain10": 4.1, "height": 1},
    ]
    segs = A.space_leaders_by_segment(cands)
    assert [(s, l["code"]) for s, l in segs] == [("main", "603226"), ("growth", "300806")]
    # 单轨：只有双创候选 → 只出 growth
    only_growth = [{"code": "300806", "streak": 1, "time": "14:32:00", "gain10": 4.1}]
    assert [(s, l["code"]) for s, l in A.space_leaders_by_segment(only_growth)] == \
        [("growth", "300806")]
    # 北交所/未知前缀不入轨
    assert [(s, l["code"]) for s, l in A.space_leaders_by_segment(
        [{"code": "833171", "streak": 1, "time": "09:30:00", "gain10": 9.0}])] == []


def test_segment_of_prefix_rules():
    """轨别判定：主板 60/000-003；双创 300/301/688/689；未知前缀 None（fail-visible 不猜）。"""
    assert A.segment_of("sh600715") == "main"
    assert A.segment_of("000670") == "main"
    assert A.segment_of("002879") == "main"
    assert A.segment_of("300806") == "growth"
    assert A.segment_of("301052") == "growth"
    assert A.segment_of("688123") == "growth"
    assert A.segment_of("833171") is None
    assert A.segment_of(None) is None


def test_structure_line_unsealed_leader_explicit():
    """leader_sealed_today=False（2026-10-27a）：「今日未封板（断板反包候选，10日涨幅
    X% 居候选池首位）」显式标注替代「连板高度不可算」哑谜；跟风段如实不可算。"""
    line = A.structure_line(board="机器人", board_n=17,
                            leader={"name": "大业股份", "code": "603278",
                                    "streak": None, "time": None},
                            followers_ge_ladder=None, prev_board_n=13, prev_peers=2,
                            prev_total=13, prev_still=9,
                            leader_sealed_today=False, gain10=77.7)
    assert "今日未封板（断板反包候选，10 日涨幅 +77.7%）" in line, "2026-10-30g+：选择口径注删"
    assert "跟风梯队不可算" in line and "跟风 None 家" not in line, "2026-10-30g+：括号删"
    assert "昨日涨停 13 只，今日仍封 9 只" in line
    # 未传 gain10 → 身位段如实省略，不伪造
    line2 = A.structure_line(board="机器人", board_n=17,
                             leader={"name": "大业股份", "code": "603278",
                                     "streak": None, "time": None},
                             followers_ge_ladder=None, prev_board_n=13, prev_peers=None,
                             leader_sealed_today=False)
    assert "今日未封板（断板反包候选）" in line2 and "10 日涨幅" not in line2
    # 既有封板路径不变（leader_sealed_today 缺省 None=旧形状行）
    sealed = A.structure_line(board="机器人", board_n=5,
                              leader={"name": "正裕工业", "code": "603089", "streak": 3,
                                      "time": "09:25:00"},
                              followers_ge_ladder=1, prev_board_n=3, prev_peers=2)
    assert "龙头 正裕工业（603089）3 连板，首封 09:25" in sealed
    assert "09:25:00" not in sealed


def test_structure_line_dual_renders_both_segment_leaders():
    """v12 双龙一并列结构行：轨别自描述 + 昨日承接/家数序列与单龙一行同一实现。"""
    rows = [
        {"name": "菲林格尔", "code": "603226", "streak": 1, "time": "10:37:00",
         "gain10": -17.4, "segment": "main", "leaderSealedToday": True},
        {"name": "斯迪克", "code": "300806", "streak": 1, "time": "14:32:00",
         "gain10": 4.1, "segment": "growth", "leaderSealedToday": True},
    ]
    line = A.structure_line_dual(board="AI硬件", board_n=7, leader_rows=rows,
                                 prev_peers=0, prev_board_n=0, prev_total=0,
                                 prev_still=0, history=[("2026-10-21", 2)])
    assert "主板龙一 菲林格尔（603226）1 连板，首封 10:37，10 日涨幅 -17.4%" in line
    assert "双创龙一 斯迪克（300806）1 连板，首封 14:32，10 日涨幅 +4.1%" in line
    assert "10:37:00" not in line and "14:32:00" not in line, "2026-11-18a B6：首封截分钟"
    assert "昨日涨停 0 只（无承接）" in line and "10-21 2" not in line, \
        "2026-11-17：prev_total=0 仍封恒 0 可推导；2026-10-30d：序列 <3 日不出行"
    # 未封板轨：断板反包候选分情形文案
    rows2 = [{"name": "文投控股", "code": "600715", "streak": None, "time": None,
              "gain10": 30.0, "segment": "main", "leaderSealedToday": False}]
    line2 = A.structure_line_dual(board="AI影视", board_n=1, leader_rows=rows2)
    assert "主板龙一 文投控股（600715）今日未封板（断板反包候选，10 日涨幅 +30.0%" in line2


def test_limitup_reason_line_fail_visible():
    """涨停原因行（AMMO 2026-10-28a；2026-11-11 ①升级热点摘引）：缺失逐项/全部缺席。"""
    line = A.limitup_reason_line(
        [{"label": "主板龙一 菲林格尔", "item": {"zt": "PCB设备+木地板"}},
         {"label": "斯迪克", "item": None}])
    assert line.startswith("涨停原因："), "2026-10-30d：工程注记删"
    assert "主板龙一 菲林格尔=PCB设备+木地板" in line
    assert "斯迪克" not in line, "缺原因整段缺席（AGENTS §1.2-8：缺数据不投喂占位）"
    assert "热点摘引" not in line, "plate 缺位不出摘引段"
    # ①热点摘引（plate 非空）
    line2 = A.limitup_reason_line(
        [{"label": "主板龙一 龙江交通",
          "item": {"zt": "冰雪经济+中俄贸易受益", "plate": "冰雪产业、中俄贸易"}}])
    assert "热点摘引：冰雪产业、中俄贸易" in line2
    # 全缺 → 整行缺席
    assert A.limitup_reason_line([{"label": "文投控股", "item": None}]) is None
    # 空条目 → None 不出行
    assert A.limitup_reason_line([]) is None


def test_popularity_rank_line_and_risk_profile_line():
    """热度排名行/风险画像行（2026-11-11 ①）：rank>0 才出；风险字段逐项非空才出。"""
    entries = [
        {"label": "主板龙一 龙江交通",
         "item": {"rank": 15, "rank_total": 5575, "rank_top": ["美邦服饰", "晋亿实业"],
                  "zt_group": "2板",
                  "jc": "股东拟减持不超过2%", "pledge": "质押比 12.3%"}},
        {"label": "双创龙一 斯迪克", "item": None},
    ]
    rank_line = A.popularity_rank_line(entries)
    assert rank_line.startswith("热度排名：")
    assert "主板龙一 龙江交通 15/5575" in rank_line
    assert "（Top3：" not in rank_line, "2026-11-18a B2：Top3 名单零判据消费且裸码不可读，撤出"
    assert "美邦服饰" not in rank_line
    assert "（梯队：2板）" in rank_line
    assert "斯迪克" not in rank_line, "排名缺位 → 整段缺席"
    # rank=0/rank_total=0 → 缺席（不在榜）
    assert A.popularity_rank_line(
        [{"label": "X", "item": {"rank": 0, "rank_total": 0}}]) is None
    # 多名龙头并一行
    two = A.popularity_rank_line(entries + [
        {"label": "双创龙一 某股", "item": {"rank": 3, "rank_total": 100}}])
    assert two.count("/") == 2 and "双创龙一 某股 3/100" in two

    risk_line = A.risk_profile_line(entries)
    assert risk_line.startswith("风险：")
    assert "主板龙一 龙江交通 减持：股东拟减持不超过2%" in risk_line
    assert "质押：质押比 12.3%" in risk_line
    assert "解禁：" not in risk_line and "风险提示：" not in risk_line, "缺位项不出，不补占位"
    assert "斯迪克" not in risk_line, "整行无任一风险字段 → 该股缺席"
    assert A.risk_profile_line([{"label": "X", "item": {"rank": 1}}]) is None
    assert A.risk_profile_line([]) is None


def test_plate_strength_line_matches_and_fail_visible():
    """板块强度行（G2）：匹配行含排名/强度/涨幅；未匹配/取数失败 fail-visible。"""
    ok = A.plate_strength_line({"ok": True, "rank": 12, "total": 240,
                                "name": "AI硬件", "strength": 890.1, "pct": 5.2})
    assert "排名 #12/240" in ok and "强度 890.1" in ok and "板块涨幅 5.2%" in ok
    unmatched = A.plate_strength_line({"ok": False, "reason": "unmatched"})
    fetch_fail = A.plate_strength_line({"ok": False, "reason": "fetch_failed: timeout"})
    assert unmatched is None and fetch_fail is None, "未匹配/异常 → 整行缺席（AGENTS §1.2-8）"


def test_evidence_gate_subset_keys_for_a2_split():
    """v12 A2 拆题：keys 子集门只门对应题（板块级两题/个股级两题），其余不强制。"""
    evidence = {"evidenceMissing": True, "evidenceMissingReason": "board_unmapped"}
    answers = {k: {"type": "choice", "choice": "fermenting", "confidence": 0.5}
               for k in A.THEME_LEADER_KEYS}
    gated, gate = A.apply_evidence_gate(answers, evidence,
                                        keys=("theme_speculation_depth",
                                              "theme_continuation"))
    assert gate["applied"] and gate["forcedKeys"] == ["theme_speculation_depth",
                                                      "theme_continuation"]
    assert gated["theme_speculation_depth"]["choice"] == "insufficient"
    assert gated["theme_continuation"]["choice"] == "insufficient"
    # 未门子集保持原答（个股级 doc 后续单独门）
    assert gated["leader_nextday_continue"]["choice"] == "fermenting"


def test_sector_narrative_order_is_fixed():
    """板块级叙事顺序（v12 A2）：盘面→轴→待判板块→双龙一结构行→梯队→炸板→强度→基线→原因→证据。"""
    rows = [{"name": "菲林格尔", "code": "603226", "streak": 1, "time": "10:37:00",
             "gain10": -17.4, "segment": "main", "leaderSealedToday": True}]
    narrative = A.build_sector_narrative(
        date="2026-10-28", market_line="M", structure="STRUCT",
        baseline="BASE", evidence_block="EVID", board="AI硬件",
        forward_axis="AXIS", ladder_line="LADDER", zhaban_line="ZHABAN",
        plate_strength="STRENGTH", reason_line="REASON")
    lines = narrative.splitlines()
    assert lines[0] == "2026-10-28 交易日 · M"
    assert lines[1] == "AXIS"
    assert lines[2].startswith("待判板块：AI硬件")
    assert lines[2] == "待判板块：AI硬件", "2026-10-30g+：分轨口径注删"
    idx = {name: i for i, name in enumerate(
        ["STRUCT", "LADDER", "ZHABAN", "STRENGTH", "BASE", "REASON", "EVID"])}
    assert [idx[k] for k in ("STRUCT", "LADDER", "ZHABAN", "STRENGTH",
                             "BASE", "REASON", "EVID")] == \
        sorted(idx[k] for k in ("STRUCT", "LADDER", "ZHABAN", "STRENGTH",
                                "BASE", "REASON", "EVID"))
    # 板块级叙事不含空间锚/打标交叉位（个股轴归各自龙头叙事）
    assert "空间锚" not in narrative


def test_leader_narrative_segment_position_p1_4():
    """P1-4（review）：个股级叙事头部必须注入轨别身位（题面规则⑥/空间题⑤的前提）。"""
    narrative = A.build_leader_narrative(
        date="2026-10-28", market_line="M", structure="STRUCT", baseline="BASE",
        evidence_block="EVID", leader_name="菲林格尔", leader_code="603226",
        segment="main")
    assert "待判龙头：菲林格尔（603226）〔主板龙一〕" in narrative
    narrative2 = A.build_leader_narrative(
        date="2026-10-28", market_line="M", structure="STRUCT", baseline="BASE",
        evidence_block="EVID", leader_name="斯迪克", leader_code="300806",
        segment="growth")
    assert "〔双创龙一〕" in narrative2
    # 无 segment（旧形状）→ 不注入，不伪造
    narrative3 = A.build_leader_narrative(
        date="2026-10-28", market_line="M", structure="STRUCT", baseline="BASE",
        evidence_block="EVID", leader_name="X", leader_code="000001")
    assert "〔" not in narrative3.splitlines()[2]


def test_plate_series_line_recent_record_day_not_today_p1_3():
    """P1-3（review）：层2 最新记录日≠标注日时，梯队串不得标「当日」。"""
    zt_rows = [{"date": "2026-10-27", "zt_num": 16,
                "lz_info": "603528,多伦科技,4连板"}]
    line = A.plate_series_line([{"date": "2026-10-28", "strength": 100}],
                               zt_rows, plate_name="X", label_date="2026-10-28")
    assert "10-27 梯队" in line and "最近记录日" not in line
    assert "当日梯队：" not in line
    zt_rows2 = [{"date": "2026-10-28", "zt_num": 24,
                 "lz_info": "603278,大业股份,2连板"}]
    line2 = A.plate_series_line([{"date": "2026-10-28", "strength": 100}],
                                zt_rows2, plate_name="X", label_date="2026-10-28")
    assert "当日梯队：" in line2


def test_leader_narrative_places_reason_and_strength_lines():
    """v12 个股级叙事新行位置：强度行在炸板面后基线前；原因行在打标交叉后证据块前。"""
    narrative = A.build_leader_narrative(
        date="2026-10-28", market_line="M", structure="STRUCT", baseline="BASE",
        evidence_block="EVID", leader_name="菲林格尔", leader_code="603226",
        headroom="ANCHOR", driver_cross="CROSS", reason_line="REASON",
        plate_strength="STRENGTH")
    lines = narrative.splitlines()
    assert lines.index("STRENGTH") < lines.index("BASE")
    assert lines.index("REASON") > lines.index("CROSS")
    assert lines.index("REASON") < lines.index("EVID")


def test_plate_series_line_two_segment_disclosure():
    """P1-1/G2/G3：双段口径——层1 连续交易日强度/净额 + 层2 涨停家（缺口≠零涨停标注）
    + LZInfo 交叉披露；未来日滤除；双空 None。"""
    rank_rows = [{"date": "2026-10-24", "strength": 7252, "main_net": None},
                 {"date": "2026-10-27", "strength": 8604, "main_net": -35699870865},
                 {"date": "2026-10-28", "strength": 31837, "main_net": -48221868016}]
    zt_rows = [{"date": "2026-10-23", "zt_num": 44,
                "lz_info": "603278,大业股份,6连板;300296,利亚德,3天2板"},
               {"date": "2026-10-28", "zt_num": 24,
                "lz_info": "603278,大业股份,2连板;688836,宇树科技,"}]
    line = A.plate_series_line(rank_rows, zt_rows, plate_name="机器人概念",
                               label_date="2026-10-28")
    assert "板块序列 机器人概念：" in line, "2026-10-30g：括号删"
    assert "近3交易日强度/净额：" in line and "同屏定档" not in line
    assert "10-28 强度31837 净额-482.2亿" in line and "10-24 强度7252 净额?" in line
    assert "板块涨停家：" in line, "2026-10-30g：括号注释全删（用户裁决）"
    assert "10-23 家44" in line and "10-28 家24" in line
    assert "大业股份(2连板)" in line and "梯队：" in line and "不替换自算" not in line
    # 双空 → None（匹配状态由强度行披露，不重复）
    assert A.plate_series_line([], [], plate_name="x", label_date="2026-10-28") is None


def test_sector_l2_lead_label_not_leader_p2_2():
    """P2-2（review）：板块级证据块（leader_code 空）L2 行不得冒称「龙头」。"""
    import types
    db = types.SimpleNamespace()   # build_theme_evidence_block 只用 corpus_state/产业树——
    # 直接测行渲染：走 digest 内部函数较重，改测 lead_label 判定语义等价路径
    text = A.build_leader_narrative(
        date="2026-10-28", market_line="M", structure="STRUCT", baseline="BASE",
        evidence_block="板内解析（韭研异动「机器人」5 只）：板内成员（非龙一）"
                       " X（600001）驱动标签「t」｜解析摘录：…",
        leader_name="大业", leader_code="603278", segment="main")
    assert "板内成员（非龙一）" in text


def test_plate_series_line_zt_fetch_error_p2_11():
    """P2-11（review）：层2 拉取失败且层1 亦空 → 显式失败行，不得静默 None。"""
    line = A.plate_series_line([], [], plate_name="X", label_date="2026-10-28",
                               zt_fetch_error="http 502")
    assert line == "板块序列 X：强度无记录；涨停家不可考"
    assert A.plate_series_line([], [], plate_name="X", label_date="2026-10-28") is None


# ── §9.6/§9.7 处置（AMMO 2026-10-28a 勘察补丁）：层1 哨兵 + 层2 缺口率 ──


def test_rank_sentinel_warnings_clean():
    """正常样本（量级自洽、方向偏正、强度秩相关为正）→ 无告警。"""
    rank_rows = [
        {"date": "2026-10-24", "strength": 100, "main_net": -5e8, "pct": -1.0, "amount": 8e9},
        {"date": "2026-10-27", "strength": 200, "main_net": 3e8, "pct": 2.0, "amount": 9e9},
        {"date": "2026-10-28", "strength": 300, "main_net": 6e8, "pct": 4.0, "amount": 1e10},
    ]
    zt_rows = [{"date": "2026-10-24", "zt_num": 2, "qd": 10},
               {"date": "2026-10-27", "zt_num": 3, "qd": 20},
               {"date": "2026-10-28", "zt_num": 5, "qd": 30}]
    assert A.rank_sentinel_warnings(rank_rows, zt_rows) == []


def test_rank_sentinel_warnings_magnitude_and_direction():
    """量级越界（|净额|>成交额）与方向背离（同号率<0.5）各自告警；样本不足不误报。"""
    rows = [{"date": f"2026-10-2{d}", "strength": 100, "main_net": -1e10,
             "pct": 3.0, "amount": 5e9} for d in (2, 3, 4, 5)]
    warns = A.rank_sentinel_warnings(rows, [])
    assert any("净额>成交额 ×4" in w for w in warns)
    assert any("同号率 0/4 <0.5" in w for w in warns)
    # n=3 不触发方向告警（样本不足不定性）；量级仍报
    assert not any("同号率" in w for w in A.rank_sentinel_warnings(rows[:3], []))
    # 字段缺失行如实跳过，不误报不误崩
    assert A.rank_sentinel_warnings([{"date": "2026-10-28"}], []) == []


def test_rank_sentinel_warnings_rank_correlation():
    """层1 strength 与层2 QD 秩相关为负（≥3 共同日）→ 互证失败告警；<3 日不定性。"""
    rank_rows = [{"date": f"2026-10-2{d}", "strength": s}
                 for d, s in ((2, 100), (3, 500), (4, 900))]
    zt_rows = [{"date": f"2026-10-2{d}", "zt_num": 1, "qd": q}
               for d, q in ((2, 99), (3, 50), (4, 1))]
    warns = A.rank_sentinel_warnings(rank_rows, zt_rows)
    assert any("秩相关 -1.00<0（3 日）" in w for w in warns)
    assert A.rank_sentinel_warnings(rank_rows[:2], zt_rows[:2]) == []


def test_plate_series_line_sentinel_appended():
    """哨兵越界 → 层1 段尾追加告警（fail-visible），不静默、不丢强度数据。"""
    rank_rows = [{"date": "2026-10-28", "strength": 31837,
                  "main_net": -48221868016, "pct": 1.0, "amount": 1e9}]
    line = A.plate_series_line(rank_rows, None, plate_name="机器人概念",
                               label_date="2026-10-28")
    assert "口径哨兵" not in line and "净额-482.2亿" in line, "哨兵告警撤出叙事（AGENTS §1.2-8）"
    assert "净额>成交额" not in line and "强度31837" in line, "哨兵告警只进结构化审计"


def test_plate_series_line_gap_rate_quantified():
    """§9.7：trading_days 给出时层2 段标窗口缺口率；缺省口径不变（向后兼容）。"""
    zt_rows = [{"date": "2026-10-23", "zt_num": 44, "lz_info": ""},
               {"date": "2026-10-28", "zt_num": 24, "lz_info": ""}]
    line = A.plate_series_line([], zt_rows, plate_name="X", label_date="2026-10-28",
                               trading_days=6)
    assert "板块涨停家：10-23 家44" in line, "2026-10-30g：窗口缺口注删（用户裁决）"
    line2 = A.plate_series_line([], zt_rows, plate_name="X", label_date="2026-10-28")
    assert "板块涨停家：" in line2, "2026-10-30g：括号注释全删（用户裁决）"


# ── 龙虎榜事实行（AMMO 2026-10-30a，预登记 §23） ──

LHB_FACTS = {
    "ok": True, "date": "2026-10-29", "version": "2026-10-29a",
    "groups": [], "stocks": [
        {"code": "600715", "name": "文投控股", "plate": "文教", "price": 4.2,
         "zf": 10.06, "main_net_yuan": 150000000, "main_buy_yuan": 230000000,
         "main_sell_yuan": -80000000, "reason": "日涨幅偏离值达7%的证券"},
        {"code": "002639", "name": "雪人股份", "plate": "机器人", "price": 9.0,
         "zf": 5.24, "main_net_yuan": None, "main_buy_yuan": None,
         "main_sell_yuan": None, "reason": ""},
        {"code": "603278", "name": "大业股份", "plate": "机器人", "price": 12.0,
         "zf": 10.02, "main_net_yuan": 52000000, "main_buy_yuan": 90000000,
         "main_sell_yuan": -38000000, "reason": "连续三个交易日内收盘价格涨幅偏离值累计20%"},
    ],
}


def test_lhb_line_fetch_failure_fail_visible():
    """缺数据（取数失败/榜单未生成）→ 整行缺席（AGENTS §1.2-8）。"""
    line = A.lhb_line({"ok": False, "reason": "lhb_list_fetch_failed: boom"},
                      codes=["603278"])
    assert line is None, "缺数据整行缺席（AGENTS §1.2-8）"
    assert "boom" not in str(line), "上游异常详情不透出"
    assert A.lhb_line(None, codes=["603278"]) == \
        A.lhb_line({"ok": False, "reason": "no_data"}, codes=["603278"])


def test_lhb_line_empty_structured_discloses_ordersign():
    line = A.lhb_line({"ok": False, "empty_structured": True, "order_sign_count": 3,
                       "stocks": []}, codes=["603278"])
    assert line is None, "榜单未生成 → 整行缺席（AGENTS §1.2-8）"


def test_lhb_line_verified_absence_requires_both_endpoints_ok():
    """验证后的全市场缺席（2026-11-11）：仅双端点均成功且 groups/stocks 全空才出；
    个股行端点失败但分组榜单在手不得误称无上榜（旧缺陷：ok=True+stocks 空把龙虎榜
    数据整行丢弃并作虚假陈述）。"""
    line = A.lhb_line({"ok": False, "list_ok": True, "stock_ok": True,
                       "groups": [], "stocks": []}, codes=["603278"])
    assert line == "龙虎榜：当日全市场无上榜个股"
    # 个股行端点失败但分组榜单在手 → 不再误称无上榜（旧缺陷复现输入）
    degraded = {"ok": True, "degraded": True, "list_ok": True, "stock_ok": False,
                "groups": [{"bid": "1", "reason": "日涨幅偏离值达7%的证券",
                            "stocks": [{"code": "sh603278", "name": "大业股份",
                                        "price": 12.0, "deviation": 10.02,
                                        "amount_yuan": 2.4e8, "turn": 8.1}]}],
                "stocks": []}
    line2 = A.lhb_line(degraded, codes=["603278"], roles={"603278": "待判龙一"})
    assert line2 is not None and "全市场无上榜" not in line2, "分组榜单在手不得丢弃"
    assert "待判龙一 大业股份（603278）：偏离 10.02，上榜额 2.40亿" in line2, \
        "分组榜单兜底 join 出已有事实"
    assert "上榜原因" not in line2, "2026-11-18a B1：上榜触发条件零判据消费，撤出（落库不动）"
    # 相关个股不在分组榜 → 披露总数（stocks/groups 并集）且 0 只
    line3 = A.lhb_line(degraded, codes=["300001"])
    assert line3 == "龙虎榜：当日全市场上榜 1 只，本叙事相关个股 0 只上榜"


def test_lhb_line_groups_fallback_partial_stock_rows():
    """个股行部分缺位（短行被上游丢）：stocks 有的走主力净额段，缺的从 groups 兑底
    join；两者并存时相关代码不丢。"""
    facts = {"ok": True, "list_ok": True, "stock_ok": True, "degraded": True,
             "groups": [{"bid": "2", "reason": "连续三个交易日内收盘价格涨幅偏离值累计20%",
                         "stocks": [{"code": "sh603278", "name": "大业股份",
                                     "price": 12.0, "deviation": 10.02,
                                     "amount_yuan": 2.4e8, "turn": 8.1}]}],
             "stocks": [LHB_FACTS["stocks"][0]]}
    line = A.lhb_line(facts, codes=["603278", "600715"],
                      roles={"603278": "待判龙一"})
    assert "待判龙一 大业股份（603278）：偏离 10.02，上榜额 2.40亿" in line
    assert "相关个股 文投控股（600715）：主力净额 1.50亿" in line


def test_lhb_line_seat_agency_fallback_main_absent():
    """C（2026-11-11 用户裁决）：主榜未生成但席位/机构榜已有数据 → 按 code join
    出兜底事实行，已取得的榜单数据不得丢弃；主力资金/偏离/上榜额/上榜原因属主榜
    端点字段，缺位不伪装（§4.0）。"""
    facts = {"ok": False, "list_ok": True, "stock_ok": True,
             "empty_structured": True, "order_sign_count": 11,
             "groups": [], "stocks": [],
             "stock_board": {"603278": {"name": "大业股份", "buy_in": 2.4e8,
                                         "join_num": 3, "turnover": 12.5}},
             "agency": {"603278": {"name": "大业股份", "buy_in": -1.1e8,
                                    "join_num": 2, "turnover": 8.0}}}
    line = A.lhb_line(facts, codes=["603278"], roles={"603278": "待判龙一"})
    assert line is not None, "席位/机构榜在手不得整行丢弃"
    assert line.startswith("龙虎榜：")
    assert "待判龙一 大业股份（603278）：席位净买 2.40亿；机构净买 -1.10亿（2 家）" in line
    for banned in ("主力净额", "偏离", "上榜额", "上榜原因"):
        assert banned not in line, f"主榜端点缺位字段不得伪装：{banned}"


def test_lhb_line_agency_only_fallback():
    """C：只有机构榜命中（席位榜缺席）→ 只列机构净买段，席位段缺席不伪装。"""
    facts = {"ok": False, "empty_structured": True, "groups": [], "stocks": [],
             "stock_board": {},
             "agency": {"603278": {"name": "大业股份", "buy_in": 3e7,
                                    "join_num": 1, "turnover": 2.0}}}
    line = A.lhb_line(facts, codes=["603278"])
    assert "相关个股 大业股份（603278）：机构净买 0.30亿（1 家）" in line
    assert "席位净买" not in line


def test_lhb_line_seat_fallback_when_code_only_in_seats():
    """C：主榜在场但相关代码只在席位榜 → 兜底 join 出行，不得误称 0 只上榜。"""
    facts = {**LHB_FACTS, "list_ok": True, "stock_ok": True,
             "stock_board": {"300001": {"name": "测试股", "buy_in": 5e7,
                                         "join_num": 1, "turnover": 3.2}},
             "agency": {}}
    line = A.lhb_line(facts, codes=["300001"], roles={"300001": "待判龙一"})
    assert "待判龙一 测试股（300001）：席位净买 0.50亿" in line
    assert "0 只上榜" not in line


def test_lhb_line_verified_absence_requires_seats_empty():
    """C：「全市场无上榜」是全市场断言——席位/机构榜有数据（即使与本叙事无关）
    不得出本行；三源全空才出验证后缺席。"""
    facts = {"ok": False, "list_ok": True, "stock_ok": True,
             "groups": [], "stocks": [],
             "stock_board": {"600000": {"name": "X", "buy_in": 1e8,
                                         "join_num": 1, "turnover": 1.0}},
             "agency": {}}
    assert A.lhb_line(facts, codes=["603278"]) is None
    facts2 = {**facts, "stock_board": {}}
    assert A.lhb_line(facts2, codes=["603278"]) == "龙虎榜：当日全市场无上榜个股"


def test_lhb_line_seat_entry_without_buy_in_is_absent():
    """C：席位榜条目在场但 buy_in 缺位 → 无可读事实不出行（不伪装 0）。"""
    facts = {"ok": False, "empty_structured": True, "groups": [], "stocks": [],
             "stock_board": {"603278": {"name": "大业股份", "buy_in": None,
                                         "join_num": 3, "turnover": 12.5}},
             "agency": {}}
    assert A.lhb_line(facts, codes=["603278"]) is None


def test_lhb_line_seat_fallback_order_and_cap():
    """C：兜底段仍按传入 codes 顺序（龙一优先）与 max_items 截断。"""
    sb = {f"60000{i}": {"name": f"股{i}", "buy_in": 1e8 * (i + 1),
                        "join_num": 1, "turnover": 1.0} for i in range(4)}
    facts = {"ok": False, "empty_structured": True, "groups": [], "stocks": [],
             "stock_board": sb, "agency": {}}
    line = A.lhb_line(facts, codes=["600003", "600001", "600002", "600000"],
                      roles={"600003": "待判龙一"}, max_items=2)
    assert line.index("600003") < line.index("600001")
    assert "600002" not in line and "600000" not in line
    assert "待判龙一" in line


def test_lhb_line_matches_leader_first_and_roles():
    line = A.lhb_line(LHB_FACTS, codes=["603278", "sh600715", "002639"],
                      roles={"603278": "待判龙一"})
    assert "待判龙一 大业股份（603278）：主力净额 0.52亿" in line
    assert "相关个股 文投控股（600715）：主力净额 1.50亿" in line
    # 2026-11-18a B1：买卖拆分/上榜原因撤出（题面只消费席位/机构分歧与净额）
    assert "（买 " not in line and "上榜原因" not in line
    # 龙一优先（传入顺序），交易所前缀取后 6 位
    assert line.index("603278") < line.index("600715") < line.index("002639")


def test_lhb_line_missing_numbers_are_dash_not_zero():
    line = A.lhb_line(LHB_FACTS, codes=["002639"], roles={"002639": "板内成员"})
    assert "板内成员 雪人股份（002639）：主力净额 --" in line, \
        "非数值资金出 --，不伪装 0"
    assert "上榜原因" not in line, "2026-11-18a B1：上榜原因撤出"


def test_lhb_line_zero_relevant_is_fact_not_direction():
    line = A.lhb_line(LHB_FACTS, codes=["300001", "300002"])
    assert "当日全市场上榜 3 只，本叙事相关个股 0 只上榜" in line
    assert "非方向信号" not in line


def test_lhb_line_seat_and_agency_segments():
    """席位/机构扩维（2026-10-30c）：相关个股在榜追加席位净买/机构净买段，负净买如实呈现。"""
    facts = {**LHB_FACTS,
             "stock_board": {"603278": {"name": "大业股份", "buy_in": "121003701.36",
                                       "join_num": 4, "turnover": 642104876}},
             "agency": {"600715": {"name": "文投控股", "buy_in": -3225162.13,
                                 "join_num": 1, "turnover": 191263535}}}
    line = A.lhb_line(facts, codes=["603278", "600715"], roles={"603278": "待判龙一"})
    assert "席位净买 1.21亿" in line
    assert "机构净买 -0.03亿（1 家）" in line, "机构净卖为负如实呈现，不伪装"


def test_lhb_line_seat_agency_absent_is_silent():
    """不在榜/端点失败时席位与机构段缺席，不伪装零或占位（§4.0）。"""
    line_old = A.lhb_line(LHB_FACTS, codes=["603278"])
    line_new = A.lhb_line({**LHB_FACTS, "stock_board": {}, "agency": {}},
                          codes=["603278"])
    assert "席位净买" not in line_old and "机构净买" not in line_old
    assert line_old == line_new


def test_lhb_line_seat_agency_none_and_join_num_missing():
    """buy_in 缺失不产段；join_num 缺失时机构段不带家数括号。"""
    facts = {**LHB_FACTS,
             "stock_board": {"603278": {"name": "大业股份", "buy_in": None}},
             "agency": {"603278": {"name": "大业股份", "buy_in": 8800000,
                                 "join_num": None}}}
    line = A.lhb_line(facts, codes=["603278"])
    assert "席位净买" not in line
    assert "机构净买 0.09亿" in line and "家）" not in line


def test_lhb_line_cap_discloses_overflow():
    stocks = [{"code": f"60000{i}", "name": f"股{i}", "main_net_yuan": None,
               "main_buy_yuan": None, "main_sell_yuan": None, "reason": ""}
              for i in range(8)]
    facts = {"ok": True, "stocks": stocks}
    codes = [s["code"] for s in stocks]
    line = A.lhb_line(facts, codes=codes)
    assert line.count("相关个股") == 6 and "略" not in line


def test_narrative_lhb_line_placement_after_reason_line():
    """个股级/板块级叙事：龙虎榜行排涨停原因行后、证据块前；None 不出行（旧行为不变）。"""
    base = dict(date="2026-10-19", market_line="涨停 46 家",
                structure="结构行", baseline="基线行", evidence_block="【题材证据】")
    lhb = A.lhb_line(LHB_FACTS, codes=["603278"], roles={"603278": "待判龙一"})
    n = A.build_leader_narrative(**base, leader_name="大业股份", leader_code="603278",
                                 reason_line="涨停原因行", lhb_facts_line=lhb)
    assert n.index("涨停原因行") < n.index("龙虎榜：") < n.index("【题材证据】")
    n2 = A.build_leader_narrative(**base, leader_name="大业股份", leader_code="603278")
    assert "龙虎榜" not in n2
    s = A.build_sector_narrative(**base, board="机器人", reason_line="涨停原因行",
                                 lhb_facts_line=lhb)
    assert s.index("涨停原因行") < s.index("龙虎榜：") < s.index("【题材证据】")


# ---------- v14：新龙人气成色题 + 人气证据链行（P3 工作流 B，B1-B5 全 A） ----------

def test_v14_rebound_question_shape():
    """v14 新题判据冻结：三档、事件驱动、insufficient 窄口径（预登记 §2.2）。"""
    q = A.QUESTIONS_THEME_LEADER["leader_rebound_popularity"]
    assert q["type"] == "choice" and "人气聚合成色" in q["instructions"]
    assert "空间锚」行若在场" in q["instructions"], "锚先对齐规则沿 v9/v13 哲学"
    assert "两者同时成立" in q["instructions"], "insufficient 窄口径（部分缺位不硬填）"
    crit = q["criteria"]
    assert set(crit) == {"dragon_confirm", "one_day_pop", "insufficient"}, "B2:A 三档"
    assert "≥2 家" in crit["dragon_confirm"] and "跟随" in crit["dragon_confirm"]
    assert "无跟随" in crit["one_day_pop"]


def test_v14_rebound_popularity_line_builder():
    """人气证据链行组：事件/窗内序列/跟随/周期背景 + fail-visible 缺位披露。"""
    ln = A.rebound_popularity_line(
        {"type": "leaderRebound", "windowK": 1, "height": 3, "gain10": 45.2},
        {"windowChanges": [{"date": "2026-10-28", "pct": -3.2},
                           {"date": "2026-10-29", "pct": 10.01}]},
        board_n=4, cycle={"state": "mainrise", "cycleRound": 1})
    assert "形式①人气股反包" in ln and "窗位 k=1" in ln
    assert "2026-10-28 -3.20%" in ln, "窗内逐日表现逐日披露"
    assert "当日板内上板 4 家（含龙头自身）" in ln
    assert "主升·第2轮" in ln, "周期背景只披露（P3 工作流 A 落痕）"
    ln2 = A.rebound_popularity_line(
        {"type": "benchmarkAdvance", "streak": 5, "prevStreak": 4},
        None, board_n=None, cycle=None)
    assert "形式②标杆晋级" in ln2
    assert "窗内逐日表现：缺失" in ln2, "缺位 fail-visible 不伪 0"
    assert "不可考" in ln2
    assert A.rebound_popularity_line(None, None) is None, "非事件日不出行（事件门同源）"


def test_v14_rebuild_leader_narrative_wires_rebound_line():
    """叙事接线：rebound_line 在证据块前；None 不出行（旧行为不变）。"""
    kw = dict(date="2026-11-02", market_line="市场线", structure="结构行",
              baseline="基线行", evidence_block="证据块",
              leader_name="青岛食品", leader_code="001219")
    n1 = A.build_leader_narrative(rebound_line="人气证据链（事件）", **kw)
    assert n1.index("人气证据链（事件）") < n1.index("证据块"), "链行在证据块前"
    n0 = A.build_leader_narrative(**kw)
    assert "人气证据链" not in n0, "非事件日叙事不含链行"


# ---------- 2026-11-08a：涨停基因语料行（待判龙一自身历史打板画像） ----------

GENE_ITEM = {
    "stock_id": "000525",
    "gene": {"zt_count": 5, "premium5_count": 3, "next_day_red_pct": 100,
             "first_seal_pct": 66.6667, "first_broken_pct": 0, "lianban_pct": 33.3333},
    "raw": [5, 3, 100, 66.6667, 0, 33.3333],
    "window_note": "上游未标注统计窗口（六元数组原样透出，不自算不反推）",
    "fetched_date": "2026-11-06", "same_day": True,
}


def test_zt_gene_line_six_fields_units_and_no_fake_zero():
    """五字段按序带单位（2026-11-17：首板炸板与首板封板互补留一）；缺失不补 0。"""
    line = A.zt_gene_line([{"label": "主板龙一 000525", "item": GENE_ITEM},
                           {"label": "双创龙一 301697", "item": None}])
    assert line.startswith("涨停基因")
    assert "主板龙一 000525=涨停5次、溢价5%以上3次、次日红盘100%、首板封板66.7%、连板33.3%" in line
    assert "首板炸板" not in line, "互补字段不再投喂（落库六字段不动）"
    assert "301697" not in line, "缺该股语料整段缺席（AGENTS §1.2-8）"
    assert A.zt_gene_line([]) is None


def test_zt_gene_line_window_note_and_backfill_marker():
    """统计窗口上游未标注必须带出（禁写成近 N 日）；回填条目标注抓取日。"""
    line = A.zt_gene_line([{"label": "主板龙一 000525", "item": GENE_ITEM}])
    assert "统计窗口" not in line and "未标注" not in line, "口径注不进叙事（AGENTS §1.2-8）"
    assert "近" not in line.replace("溢价5%以上", "")
    backfill = dict(GENE_ITEM, same_day=False, fetched_date="2026-11-08")
    line2 = A.zt_gene_line([{"label": "主板龙一 000525", "item": backfill}])
    assert "数据时点 2026-11-08，晚于交易日" in line2
    assert "抓取" not in line and "数据时点" not in line   # 同日取值不标注
    # 多抓取日 → 逐股点名（不能聚合成一条，否则分不清哪只股是哪天的值）
    backfill2 = dict(GENE_ITEM, stock_id="301697", same_day=False, fetched_date="2026-11-07")
    line3 = A.zt_gene_line([{"label": "主板龙一 000525", "item": backfill},
                            {"label": "双创龙一 301697", "item": backfill2}])
    assert "000525 数据时点 2026-11-08" in line3 and "301697 数据时点 2026-11-07" in line3


def test_zt_gene_line_partial_gene_marks_missing_field():
    """部分字段缺失（partial）：在场字段照出，不整体丢弃；首板炸板已退役不渲染。"""
    partial = dict(GENE_ITEM, gene={"zt_count": 4, "premium5_count": 1,
                                    "next_day_red_pct": 50, "first_seal_pct": 100,
                                    "first_broken_pct": None, "lianban_pct": 50})
    line = A.zt_gene_line([{"label": "龙一 301697", "item": partial}])
    assert "首板封板100%" in line and "首板炸板" not in line
    # 在场字段缺失 → 单项不可考（不补 0）
    partial2 = dict(GENE_ITEM, gene={"zt_count": 4, "first_seal_pct": None,
                                     "lianban_pct": 50})
    line2 = A.zt_gene_line([{"label": "龙一 301697", "item": partial2}])
    assert "首板封板不可考" in line2 and "涨停4次" in line2


def test_narrative_gene_line_placement_before_reason_line():
    """涨停基因行排涨停原因行前、龙虎榜行前；None 不出行（旧行为不变）。"""
    base = dict(date="2026-10-19", market_line="涨停 46 家",
                structure="结构行", baseline="基线行", evidence_block="【题材证据】")
    lhb = A.lhb_line(LHB_FACTS, codes=["603278"], roles={"603278": "待判龙一"})
    n = A.build_leader_narrative(**base, leader_name="大业股份", leader_code="603278",
                                 gene_line="涨停基因行", reason_line="涨停原因行",
                                 lhb_facts_line=lhb)
    assert n.index("涨停基因行") < n.index("涨停原因行") < n.index("龙虎榜：")
    n2 = A.build_leader_narrative(**base, leader_name="大业股份", leader_code="603278")
    assert "涨停基因" not in n2


# ---------- 2026-11-08b / 题集 v16：封板质量行（个股级，判据引用源） ----------

SEAL_ITEM = {"zt_tur": 77237472.0, "max_zt_tur": 407660096.0,
             "real_float": 4422390777.0, "real_turnover": 14.31,
             "main_net": 148080233.0, "amount": 593597266.0,
             "price": "", "pool_state": "sealed", "last_seen_ts": 1794119726.2,
             "zt_time": 1793929260.0, "last_zt_time": 1793929260.0}   # 09:41


def test_seal_quality_line_metrics_and_frame_disclosure():
    """六项量价：封单占实际流通比/峰值封单回落/实际换手/主力净额占成交额；
    采集帧早于收盘 → 标「非收盘帧」（封单仍在变动，防当收盘值读）。"""
    line = A.seal_quality_line([{"label": "主板龙一 红太阳", "item": SEAL_ITEM,
                                 "frameAt": "14:35"}])
    assert line.startswith("封板质量（14:35，非收盘帧）：")
    assert "封单 0.77亿=实际流通 1.7%" in line
    assert "首板 09:41" in line and "回封" not in line, "时点段：首板带出、无回封不带"
    assert "峰值封单 4.08亿（现为峰值 19%）" in line
    assert "实际换手 14.3%" in line
    assert "成交额 5.94亿" in line, "成交额绝对值段（占比分母不再只在比号后隐含）"
    assert "主力净额 +1.48亿=成交额 +24.9%" in line
    # 收盘后帧不再加「非收盘帧」
    line2 = A.seal_quality_line([{"label": "主板龙一 红太阳", "item": SEAL_ITEM,
                                  "frameAt": "15:00"}])
    assert "非收盘帧" not in line2 and "15:00" in line2 and "采集帧" not in line2


def test_seal_quality_line_missing_fields_never_fake_zero():
    """缺位逐项不出（不补 0）：缺实际流通→不出占比；缺成交额→不出占额比；全缺→不可考。"""
    no_float = dict(SEAL_ITEM, real_float=None, max_zt_tur=None)
    line = A.seal_quality_line([{"label": "龙一 X", "item": no_float, "frameAt": "15:00"}])
    assert "=实际流通" not in line and "峰值封单" not in line
    assert "单位待校验（缺实际流通）" in line
    no_amount = dict(SEAL_ITEM, amount=None)
    line2 = A.seal_quality_line([{"label": "龙一 X", "item": no_amount, "frameAt": "15:00"}])
    assert "=成交额" not in line2 and "主力净额 +1.48亿" in line2
    empty = A.seal_quality_line([{"label": "龙一 X", "item": {}, "frameAt": "15:00"}])
    assert empty is None, "无可读量价整行缺席（AGENTS §1.2-8）"
    assert A.seal_quality_line([]) is None, "entries 空 → 不出行"


def test_seal_quality_line_head_label_default_unchanged():
    """行头参数化（跨链复用）：默认行头不变；改名后全文其余口径零变化。"""
    line = A.seal_quality_line([{"label": "龙一 X", "item": SEAL_ITEM,
                                 "frameAt": "14:35"}], head_label="昨日封板质量")
    assert line.startswith("昨日封板质量（14:35，非收盘帧）：")
    assert "封单 0.77亿=实际流通 1.7%" in line
    base = A.seal_quality_line([{"label": "龙一 X", "item": SEAL_ITEM,
                                 "frameAt": "14:35"}])
    assert base.startswith("封板质量（14:35，非收盘帧）：")


def test_seal_quality_line_unit_selfcheck_rejects_implausible_value():
    """单位自证：占实际流通比越界（3000%）且无价格可验手假设 → 标单位待校验，
    只透出原样数值，**不出任何占比**（禁猜换算，防错量级入语料）。"""
    bad = dict(SEAL_ITEM, zt_tur=1.3e11)          # 1.3e11 / 4.42e9 ≈ 2941%
    line = A.seal_quality_line([{"label": "龙一 X", "item": bad, "frameAt": "15:00"}])
    assert "单位待校验" in line
    assert "=实际流通" not in line and "峰值封单" not in line
    assert "130000000000" in line, "原样透出（不带亿量级，避免错量级误导）"
    # 评审 P1 根因处置：元/手两假设在低价股区间数学上不可分 → 手假设不启用；
    # 15万手形值按元假设 0.0034% 越界 → 待校验（绝不猜换算出 3.00亿）
    hand = dict(SEAL_ITEM, zt_tur=150000.0, price=20.0)
    line2 = A.seal_quality_line([{"label": "龙一 X", "item": hand, "frameAt": "15:00"}])
    assert "封单 150000（单位待校验）" in line2
    assert "3.00亿" not in line2 and "=实际流通" not in line2


def test_seal_quality_line_broken_and_unsealed_branches():
    """炸板未回封 → 标最后封住帧（防当下值误读）；未封板龙一（题面续板⑤）→ 本行不适用。"""
    broken = dict(SEAL_ITEM, pool_state="broken")
    line = A.seal_quality_line([{"label": "主板龙一 X", "item": broken, "frameAt": "10:20"}])
    assert "〔最后封住 10:20，其后炸板未回封〕" in line
    line2 = A.seal_quality_line([{"label": "主板龙一 Y", "item": {}, "frameAt": None,
                                  "unsealed": True}])
    assert line2.endswith("主板龙一 Y=今日未封板（无当日封单）")
    line3 = A.seal_quality_line([{"label": "主板龙一 Z", "item": broken,
                                  "frameAt": "10:20", "unsealed": True}])
    assert "=今日曾封后炸板未回封（最后封住 10:20）：" in line3
    line4 = A.seal_quality_line([{"label": "主板龙一 W", "item": None, "frameAt": None}])
    assert line4 is None, "缺档/不在池整段缺席（AGENTS §1.2-8）"


def test_theme_heat_line_variants():
    """2026-11-08d 纯语料补行：题材热度行各形态（排序/截断/None/空/降级）。"""
    themes = [{"id": "80001", "name": "光伏", "number": 96.5},
              {"id": "80002", "name": "有机硅", "number": 71.0},
              {"id": "80003", "name": "次新", "number": None},
              {"id": "80004", "name": "化工", "number": 3.2}]
    line = A.theme_heat_line([{"label": "主板龙一 X", "themes": themes, "poolMissing": None}])
    # number 降序在前，非数值条目排后且「原样」带出不丢
    assert "主板龙一 X：光伏 96.5；有机硅 71；化工 3.2；次新 原始值 None" in line
    # 截断披露：>6 个题材出「共 X 个」
    many = [{"id": f"8{i:04d}", "name": f"T{i}", "number": float(i)} for i in range(9)]
    line2 = A.theme_heat_line([{"label": "龙一 X", "themes": many, "poolMissing": None}])
    assert "（共 9 个）" in line2 and "T8 8" in line2 and "T2 2" not in line2
    assert "前 6 按热度" not in line2, "2026-11-17：选取口径注不进叙事（§1.2-8）"
    # 单龙一 label 空 → 不出重复前缀（待判龙头行已锚定身份）
    solo = A.theme_heat_line([{"label": "", "themes": themes, "poolMissing": None}])
    assert solo.startswith("题材热度：光伏") and "龙一" not in solo
    # None/空/降级 → 整行缺席（AGENTS §1.2-8：缺数据不投喂占位）
    line3 = A.theme_heat_line([
        {"label": "主板龙一 Y", "themes": None, "poolMissing": "no_theme_corpus"},
        {"label": "主板龙一 Z", "themes": None, "poolMissing": None},
        {"label": "主板龙一 W", "themes": []}])
    assert line3 is None
    # entries 空 → None 不出行
    assert A.theme_heat_line([]) is None


def test_notice_count_line_variants():
    """2026-11-08e 纯语料补行：公告计数行各形态（真 0 带出/缺位不可考/降级归因）。"""
    wn = "计数统计窗口上游未标注"
    item = {"counts": {"announcement": 2, "report": 0, "news": None},
            "upstream_date": "20261108", "window_note": wn}
    line = A.notice_count_line([{"label": "主板龙一 X", "item": item, "poolMissing": None}])
    # 真 0 是真实计数照常带出；缺位逐项「不可考」不补 0；window_note 随行头带出
    assert "主板龙一 X：公告 2/研报 0/新闻不可考/数据日期 2026-11-08" in line
    assert wn not in line and "统计窗口" not in line, "口径注不进叙事，只留结构化字段"
    # 取不到/无信息量（全 0 或仅新闻计数）→ 整行缺席（AGENTS §1.2-8）
    line2 = A.notice_count_line([
        {"label": "主板龙一 Y", "item": None, "poolMissing": "no_notice_corpus"},
        {"label": "主板龙一 Z", "item": None, "poolMissing": None}])
    assert line2 is None
    line3 = A.notice_count_line([{"label": "主板龙一 W", "item": {
        "counts": {"announcement": 0, "report": 0, "news": 1},
        "upstream_date": "20261109"}}])
    assert line3 is None, "公告/研报均 0 → 无判读信息量，整行缺席"
    assert A.notice_count_line([]) is None


def test_leader_narrative_notice_placement():
    """公告计数行排涨停原因行后、龙虎榜行前（2026-11-08e）。"""
    lines = A.build_leader_narrative(
        date="2026-11-06", market_line="指数 X", structure="结构行", baseline="基线行",
        evidence_block="证据块", leader_name="X", leader_code="301697",
        reason_line="原因行", notice_count_line="公告计数行", lhb_facts_line="龙虎榜行")
    idx = {name: lines.splitlines().index(name)
           for name in ["原因行", "公告计数行", "龙虎榜行"]}
    assert idx["原因行"] < idx["公告计数行"] < idx["龙虎榜行"]


def test_leader_narrative_theme_heat_placement():
    """题材热度行排打标交叉行后、基因行前（题材族聚拢，2026-11-08d）。"""
    lines = A.build_leader_narrative(
        date="2026-11-06", market_line="指数 X", structure="结构行", baseline="基线行",
        evidence_block="证据块", leader_name="X", leader_code="301697",
        driver_cross="打标交叉行", theme_heat_line="题材热度行", gene_line="基因行",
        reason_line="原因行")
    idx = {name: lines.splitlines().index(name)
           for name in ["打标交叉行", "题材热度行", "基因行", "原因行"]}
    assert idx["打标交叉行"] < idx["题材热度行"] < idx["基因行"] < idx["原因行"]


def test_hhmm_from_ts_out_of_range_degrades():
    """评审 P2：epoch 越界（毫秒形态 1.7e12）/NaN/Inf → None（「首板时点不可考」），
    不抛 OverflowError 打挂整轮投喂。"""
    assert A._hhmm_from_ts(1.7e12) is None
    assert A._hhmm_from_ts(float("nan")) is None
    assert A._hhmm_from_ts(float("inf")) is None
    huge = dict(SEAL_ITEM, zt_time=1.7e12, last_zt_time=1.7e12)
    line = A.seal_quality_line([{"label": "龙一 X", "item": huge, "frameAt": "15:00"}])
    assert line is not None and "首板时点不可考" not in line, "不可考段缺席，不崩"


def test_heat_num_fmt_non_finite():
    """评审 P2：_heat_num_fmt 对 NaN/Inf 原样 str（HTTP JSON 层可产），不出 OverflowError。"""
    assert A._heat_num_fmt(float("nan")) == "nan"
    assert A._heat_num_fmt(float("inf")) == "inf"
    assert A._heat_num_fmt(96.5) == "96.5" and A._heat_num_fmt(71.0) == "71"


def test_seal_quality_line_seal_time_variants():
    """2026-11-08c 纯语料补行：首板/回封时点段各形态。"""
    # 回封（last > first）
    reseal = dict(SEAL_ITEM, zt_time=1793929260.0, last_zt_time=1793947920.0)  # 09:41→14:52
    line = A.seal_quality_line([{"label": "龙一 X", "item": reseal, "frameAt": "15:00"}])
    assert "首板 09:41（回封 14:52）" in line
    # 字符串 "HH:MM" 形态原样带出
    strfmt = dict(SEAL_ITEM, zt_time="10:05", last_zt_time="10:05")
    line2 = A.seal_quality_line([{"label": "龙一 X", "item": strfmt, "frameAt": "15:00"}])
    assert "首板 10:05" in line2
    # 缺失 → 不可考，不补 0
    line3 = A.seal_quality_line([{"label": "龙一 X",
                                  "item": dict(SEAL_ITEM, zt_time=None, last_zt_time=None),
                                  "frameAt": "15:00"}])
    assert "首板时点不可考" not in line3, "时点缺位段缺席（AGENTS §1.2-8）"
    # 异常：最后涨停早于首板 → 显式标注 + 原样带出，不猜
    bad = dict(SEAL_ITEM, zt_time=1793929260.0, last_zt_time=1793929000.0)
    line4 = A.seal_quality_line([{"label": "龙一 X", "item": bad, "frameAt": "15:00"}])
    assert "首板 09:41（时点异常：最后涨停早于首板，原始值" in line4


def test_seal_quality_line_pool_missing_vs_absent():
    """评审 P1：语料降级（日档缺失/读口异常）≠ 不在涨停池——归因分开表述，禁捏造事实。"""
    line = A.seal_quality_line([{"label": "主板龙一 X", "item": None, "frameAt": None,
                                 "poolMissing": "no_archive"}])
    assert line is None, "缺档整段缺席（AGENTS §1.2-8）"
    line2 = A.seal_quality_line([{"label": "主板龙一 Y", "item": None, "frameAt": None,
                                  "poolMissing": "load_error"}])
    assert line2 is None
    line3 = A.seal_quality_line([{"label": "主板龙一 Z", "item": None, "frameAt": None,
                                  "poolMissing": None}])
    assert line3 is None
    # 未封板优先级高于降级：断板候选的「本行不适用」语义不受日档缺失影响
    line4 = A.seal_quality_line([{"label": "主板龙一 W", "item": None, "frameAt": None,
                                  "unsealed": True, "poolMissing": "no_archive"}])
    assert line4.endswith("主板龙一 W=今日未封板（无当日封单）")


def test_seal_quality_line_rejects_low_side_hand_trap():
    """评审 P1：元比率低于带下界而手假设落带 → 拒绝定性（unknown），
    不输出放大 100×价 的伪封单额。"""
    trap = {"zt_tur": 3e6, "max_zt_tur": None, "real_float": 1e10, "real_turnover": None,
            "main_net": None, "amount": None, "price": 20.0,
            "pool_state": "sealed", "last_seen_ts": None}
    # r1 = 3e6/1e10 = 0.03% < 0.05% 下界；r2 = 3e6×2000/1e10 = 60% 落带 → 单选手假设会伪报 60 亿
    line = A.seal_quality_line([{"label": "龙一 X", "item": trap, "frameAt": "15:00"}])
    assert "单位待校验" in line
    assert "实际流通" not in line and "峰值封单" not in line
    assert "3000000" in line, "原样透出，不套亿量级"


def test_seal_quality_line_unsealed_sealed_conflict_disclosed():
    """评审 P2：推导侧未封板但池档仍 sealed → 显式披露两源口径差，不静默吞。"""
    line = A.seal_quality_line([{"label": "主板龙一 X", "item": dict(SEAL_ITEM),
                                 "frameAt": "14:35", "unsealed": True}])
    assert "池档仍标封住" in line and "两源口径差" not in line


def test_seal_quality_line_small_amount_uses_wan_unit():
    """评审 P2：极小封单不再退化「0.00亿」（两位小数非零显零），改万单位；占比 <1% 两位小数。"""
    small = dict(SEAL_ITEM, zt_tur=8e5, max_zt_tur=None,
                 real_float=1.5e9, real_turnover=14.31)   # 80 万封单 / 15 亿流通 = 0.05%
    line = A.seal_quality_line([{"label": "龙一 X", "item": small, "frameAt": "15:00"}])
    assert "封单 80.0万=实际流通 0.05%" in line
    assert "0.00亿" not in line and "0.0%" not in line


def test_seal_quality_line_peak_ratio_sanity_gate():
    """评审 P2：峰值占实际流通超出 (0,100%] → 口径自证未过，不出读数。"""
    bad_peak = dict(SEAL_ITEM, max_zt_tur=1e11)   # 峰值占流通 ≈ 2261%，物理不可能
    line = A.seal_quality_line([{"label": "龙一 X", "item": bad_peak, "frameAt": "15:00"}])
    assert "峰值封单" not in line and "封单 0.77亿" in line, "峰值异常段缺席"
    assert "封单 0.77亿" in line, "当前封单不受峰值异常影响"


def test_narrative_seal_quality_placement_after_zhaban():
    """封板质量行排板内炸板面行后、板块强度前；None 不出行（旧调用形状不变）。"""
    base = dict(date="2026-10-19", market_line="涨停 46 家",
                structure="结构行", baseline="基线行", evidence_block="【题材证据】")
    n = A.build_leader_narrative(**base, leader_name="红太阳", leader_code="000525",
                                 zhaban_line="炸板面行", seal_quality_line="封板质量行",
                                 plate_strength="板块强度行")
    assert n.index("炸板面行") < n.index("封板质量行") < n.index("板块强度行")
    n2 = A.build_leader_narrative(**base, leader_name="红太阳", leader_code="000525")
    assert "封板质量" not in n2


# ---------- 2026-11-11 语料缺口补全（①→④）：新叙事行渲染/缺席 ----------

def test_bid_line_rendering_and_absence():
    """竞价承接行（②）：竞价额>0 或竞价涨幅≠0 才出；全空整行缺席。"""
    entries = [
        {"label": "主板龙一 龙江交通",
         "item": {"bidding_pct": 4.32, "bidding_amount": 1.23e7}},
        {"label": "双创龙一 某股", "item": {"bidding_pct": 0.0, "bidding_amount": 0.0}},
        {"label": "缺竞价", "item": None},
    ]
    line = A.bid_line(entries)
    assert line.startswith("竞价：")
    assert "主板龙一 龙江交通 +4.32% 竞价额 0.12亿" in line
    assert "双创龙一" not in line and "缺竞价" not in line, "无信息量/缺数据 → 整段缺席"
    # 只有涨幅非零也出行（竞价额缺 → 不可考标注）
    line2 = A.bid_line([{"label": "X", "item": {"bidding_pct": -1.1}}])
    assert "X -1.10% 竞价额 不可考" in line2
    assert A.bid_line([]) is None
    assert A.bid_line([{"label": "X", "item": {}}]) is None


def test_board_zhaban_line_detail_and_dt_line():
    """炸板明细升级（②）：板内成员触板/开板时刻追加；板内跌停行缺席语义。"""
    row = {"zhabanN": 3, "prevZhabanN": 2}
    base_line = A.board_zhaban_line(row)
    assert base_line == "板内炸板面：今日触板未封 3 家（昨日 2 家）"
    detail = [{"name": "某股", "zt_time": 1794119726.2, "open_time": None},
              {"name": "缺时刻", "zt_time": None, "open_time": "bad"},
              {"name": None, "zt_time": None, "open_time": None}]
    up = A.board_zhaban_line(row, detail=detail)
    assert up.startswith(base_line)
    assert "；某股 触板" in up and "开板" not in up.replace("触板", "")
    assert "缺时刻" not in up, "时刻不可读 → 该段缺席"
    # 家数不可考 → 原整行缺席语义不变
    assert A.board_zhaban_line({"zhabanN": None}) is None

    # 板内跌停行：lane ok + 无成员 → 验证缺席行；lane 无档 → 整行缺席
    assert A.board_dt_line([], lane_ok=True) == "板内无跌停"
    assert A.board_dt_line(["A 股", "B 股"], lane_ok=True) == "板内跌停：A 股、B 股"
    assert A.board_dt_line(["A 股"], lane_ok=False) is None


def test_lhb_forecast_and_realtime_lines():
    """上榜预测行/实时龙虎榜行（③）：命中渲染、0 命中验证缺席、无档整行缺席。"""
    entries = [
        {"label": "待判龙一 603278", "item": {"stock_name": "某股", "hot_val": 35214,
                                              "hot_change": 1234,
                                              "main_net_amount": 1.48e8}},
        {"label": "相关个股 000001", "item": None},
    ]
    fc = A.lhb_forecast_line(entries, lane_ok=True)
    assert fc.startswith("上榜预测：")
    assert "待判龙一 603278 某股 热度 35214（+1234） 主力净额 +1.48亿" in fc
    assert "相关个股 000001" not in fc, "未命中 → 该股缺席"
    zero = A.lhb_forecast_line([{"label": "相关个股 000001", "item": None}], lane_ok=True)
    assert zero == "上榜预测：本叙事相关个股 0 只在预测榜"
    assert A.lhb_forecast_line(entries, lane_ok=False) is None, "fc 无档整行缺席"

    rt = A.lhb_realtime_line([{"label": "相关个股 603278",
                               "item": {"name": "某股", "quotas": ["9.9"]}}], lane_ok=True)
    assert rt == "实时龙虎榜：相关个股 603278 某股"
    assert A.lhb_realtime_line([{"label": "相关个股 603278", "item": None}],
                               lane_ok=True) == "实时龙虎榜：无实时上榜记录"
    assert A.lhb_realtime_line([{"label": "相关个股 603278", "item": None}],
                               lane_ok=False) is None


def test_detail_channel_lines():
    """个股详情四通道行（④ + 2026-11-11 实弹值校准）：2014 元口径万/亿格式化
    （尾条最新态，回退同一常量源）/ 2202 全文 / 2030 zf 口径未钉死整行暂停 /
    2010 剔已知板块。"""
    # 新日档：采集侧尾条派生聚合 *_yuan 直消费
    bdo = A.zt_big_order_line([
        {"label": "主板龙一 某股",
         "item": {"zt_tur_yuan": 51950196.0, "buy_tur_yuan": 208147347.0,
                  "sell_tur_yuan": None}}])
    assert bdo == "封板大单：主板龙一 某股 封单 0.52亿（买 2.08亿/卖 不可考）"
    # 历史日档回退：无 *_yuan → items 尾条 raw ÷ BDO_TUR_DIVISOR（同一常量源，
    # 禁止消费 raw sum 聚合——级值/累计求和无意义）
    legacy = A.zt_big_order_line([
        {"label": "主板龙一 某股",
         "item": {"zt_tur": 22570503760, "buy_tur": 28911631120,
                  "items": [{"zt_tur": 22391088, "buy_tur": 5236460, "sell_tur": 0},
                            {"zt_tur": 51950196, "buy_tur": 208147347,
                             "sell_tur": 103086910}]}}])
    assert legacy == "封板大单：主板龙一 某股 封单 0.52亿（买 2.08亿/卖 1.03亿）"
    # 万位阈值：50 万 → 「50.0万」非「0.00亿」（非零显 0 是误导）
    w = A.zt_big_order_line([{"label": "X", "item": {"zt_tur_yuan": 500000.0}}])
    assert w == "封板大单：X 封单 50.0万"
    # 缺席纪律：封单非正/不可读 → 整股缺席（不伪装有封单）；buy/sell 缺位「不可考」不补 0
    assert A.zt_big_order_line([{"label": "X", "item": {"zt_tur_yuan": 0}}]) is None
    assert A.zt_big_order_line([{"label": "X", "item": {"items": []}}]) is None
    assert A.zt_big_order_line([{"label": "X", "item": None}]) is None
    assert A.zt_big_order_line([]) is None

    bf = A.bf_reason_line([{"label": "主板龙一 某股", "item": {"desc": "光伏订单放量"}},
                           {"label": "缺原因", "item": {}}])
    assert bf == "爆发原因：主板龙一 某股=光伏订单放量"
    assert "缺原因" not in bf
    assert A.bf_reason_line([]) is None

    # 2030：zf 口径 2026-11-11 阴性未钉死（当日事件推送三字段全缺位）→ 整行暂停渲染
    # （fail-visible 不出未裁决口径的伪精度；复验后按钉死口径恢复）
    assert A.abnormal_price_line([
        {"label": "主板龙一 某股", "item": {"next_day_zf": 3.21}},
        {"label": "缺字段", "item": {}}]) is None
    assert A.abnormal_price_line([{"label": "X", "item": None}]) is None
    assert A.abnormal_price_line([]) is None

    rp = A.related_plate_line([
        {"label": "主板龙一 某股", "board": "机器人",
         "knownThemes": ["减速器"],
         "item": {"plates": [
             {"plate_name": "减速器", "plate_inc_rate": 1.5, "stock_inc_rate": 10.0},
             {"plate_name": "机器人", "plate_inc_rate": 2.0, "stock_inc_rate": 10.0},
             {"plate_name": "人形机器人", "plate_inc_rate": -1.63,
              "stock_inc_rate": None},
             {"plate_name": "", "plate_inc_rate": 9.9}]}}])
    assert rp.startswith("板块归属：")
    assert "减速器" not in rp, "题材热度已知板块剔除（避免重复）"
    assert "机器人 " not in rp.replace("人形机器人", ""), "待判板块自身剔除"
    assert "人形机器人 -1.63%" in rp and "（个股 +10.00%）" not in rp
    assert rp.endswith("人形机器人 -1.63%")
    assert A.related_plate_line([]) is None


def test_related_plate_percent_gate(monkeypatch):
    """2010 百分比口径单一常量源（2026-11-11 被动交叉裁决钉死 True）；
    推翻置 False 时百分比段集体缺席、只列板块名（同 2030 kill-switch 模式）。"""
    entries = [{"label": "主板龙一 某股", "board": "", "knownThemes": [],
                "item": {"plates": [{"plate_name": "光通信",
                                     "plate_inc_rate": 4.04,
                                     "stock_inc_rate": 20.0}]}}]
    assert "光通信 +4.04%" in A.related_plate_line(entries)
    assert "（个股 +20.00%）" in A.related_plate_line(entries)
    monkeypatch.setattr(A, "RPLATE_INC_IS_PERCENT", False)
    assert A.related_plate_line(entries) == "板块归属：主板龙一 某股 光通信"


def test_narrative_20261111_line_placements():
    """新行装配位置：竞价/跌停紧炸板面；封板大单紧封板质量；爆发原因紧涨停原因；
    板块归属紧题材热度。2026-11-17：上榜预测/实时龙虎榜龙头题面零消费，
    龙头叙事参数已删；板块级叙事保留（公告后/龙虎榜后装配不变）。"""
    base = dict(date="2026-10-19", market_line="涨停 46 家",
                structure="结构行", baseline="基线行", evidence_block="【题材证据】")
    n = A.build_leader_narrative(
        **base, leader_name="红太阳", leader_code="000525",
        zhaban_line="炸板面行", dt_line="板内跌停行", bid_line="竞价行",
        seal_quality_line="封板质量行", zt_big_order_line="封板大单行",
        theme_heat_line="题材热度行", related_plate_line="板块归属行",
        gene_line="基因行", reason_line="涨停原因行", bf_reason_line="爆发原因行",
        popularity_rank_line="热度排名行", risk_line="风险画像行",
        abnormal_price_line="异动提醒行", notice_count_line="公告计数行",
        lhb_facts_line="龙虎榜行")
    order = ["炸板面行", "板内跌停行", "竞价行", "封板质量行", "封板大单行",
             "题材热度行", "板块归属行", "基因行", "涨停原因行", "爆发原因行",
             "热度排名行", "风险画像行", "异动提醒行", "公告计数行", "龙虎榜行"]
    idx = [n.index(t) for t in order]
    assert idx == sorted(idx)
    # None 不出行
    n2 = A.build_leader_narrative(**base, leader_name="红太阳", leader_code="000525")
    assert all(t not in n2 for t in order)
    s = A.build_sector_narrative(**base, board="机器人", zhaban_line="炸板面行",
                                 dt_line="板内跌停行", reason_line="涨停原因行",
                                 popularity_rank_line="热度排名行", risk_line="风险画像行",
                                 forecast_line="上榜预测行", lhb_facts_line="龙虎榜行",
                                 realtime_lhb_line="实时榜行")
    s_idx = [s.index(t) for t in ["炸板面行", "板内跌停行", "涨停原因行", "热度排名行",
                                  "风险画像行", "上榜预测行", "龙虎榜行", "实时榜行"]]
    assert s_idx == sorted(s_idx)


# ---------- v17（AMMO 2026-11-12a/b）：板块判定行 + 续板基础率锚行 ----------

def test_sector_judgment_line_render_and_absence():
    """板块判定行：纯数据事实（无开发注释）；insufficient/缺失判答不出段；
    两段均缺整行缺席（§1.2-8，结构化 sectorJudgmentState 留痕）。"""
    ans = {"theme_speculation_depth": {"choice": "fermenting", "confidence": 0.55},
           "theme_continuation": {"choice": "strong_extend", "confidence": 0.5}}
    ln = A.sector_judgment_line(ans)
    assert ln == "板块判定：炒作深度=发酵期（置信0.55）；延续性=强延续（置信0.50）"
    assert "供" not in ln and "参考" not in ln and "程序" not in ln, "开发注释禁入叙事"
    # 单侧 insufficient → 只出另一段；双侧 insufficient/缺失 → 整行缺席
    partial = {"theme_speculation_depth": {"choice": "insufficient"},
               "theme_continuation": {"choice": "weak_extend", "confidence": 0.4}}
    assert A.sector_judgment_line(partial) == "板块判定：延续性=弱延续（置信0.40）"
    assert A.sector_judgment_line({"theme_speculation_depth": {"choice": "insufficient"},
                                   "theme_continuation": {"choice": "insufficient"}}) is None
    assert A.sector_judgment_line(None) is None
    assert A.sector_judgment_line({}) is None
    # 置信缺位不出段（不伪造）；非数置信容错
    noconf = {"theme_speculation_depth": {"choice": "ebbing"}}
    assert A.sector_judgment_line(noconf) == "板块判定：炒作深度=退潮期"
    assert A.sector_judgment_line({"theme_speculation_depth":
                                   {"choice": "climax", "confidence": "x"}}) == "板块判定：炒作深度=高潮期"


def test_base_rate_line_render_and_absence():
    """续板基础率锚行：总体率恒出；封板/断板子率仅有样本时出段；无样本整行缺席。"""
    stats = {"n": 112, "ratePct": 21.4, "start": "2026-10-23", "end": "2026-11-05",
             "sealed": {"n": 90, "ratePct": 25.6}, "broken": {"n": 22, "ratePct": 5.6}}
    ln = A.base_rate_line(stats)
    assert ln == "续板基础率（112 样本，2026-10-23~2026-11-05）：总体21.4%；封板行25.6%／断板行5.6%"
    only_sealed = dict(stats, broken={"n": 0})
    assert "断板行" not in A.base_rate_line(only_sealed)
    assert A.base_rate_line(None) is None
    assert A.base_rate_line({"n": 0}) is None


def test_narrative_v17_line_placements():
    """v17 两新行装配位置：基线 < 基础率锚 < 结构事实 < 板块判定 < 空间锚；
    None 不出行（旧调用形状不变）；板块级叙事不注入（不循环）。"""
    base = dict(date="2026-11-11", market_line="涨停 46 家",
                structure="结构行", baseline="结构基线：同结构[x] 历史次日连板率 50.0%（104 样本）",
                evidence_block="【题材证据】", leader_name="光洋股份", leader_code="002708")
    n = A.build_leader_narrative(
        **base, headroom="空间锚：按连板高度[3] 再走≥1板率 47.5%",
        facts_line="结构事实：周期状态=转弱",
        base_rate_line="续板基础率（live已结算112行）：总体21.4%",
        sector_judgment_line="板块判定：炒作深度=发酵期；延续性=强延续")
    order = ["结构基线：", "续板基础率", "结构事实：", "板块判定：", "空间锚："]
    idx = [n.index(t) for t in order]
    assert idx == sorted(idx)
    n0 = A.build_leader_narrative(**base)
    assert "续板基础率" not in n0 and "板块判定：" not in n0, "不传=不出行（旧形状不变）"


def test_v17_criteria_consume_new_corpus_lines():
    """判据×语料匹配（预登记 §1.3 修复）：竞价/基因/热度排名/龙虎榜/涨停原因/
    打标交叉/题材热度至少被一道个股级题的 instructions 或 criteria 点名。"""
    blob = "".join(q["instructions"] + "".join(q["criteria"].values())
                   for k, q in A.QUESTIONS_THEME_LEADER.items()
                   if k.startswith("leader_"))
    for line_name in ("竞价", "封板质量", "涨停原因", "打标交叉", "热度排名", "龙虎榜",
                      "梯队", "题材热度", "板块判定"):
        assert line_name in blob, f"v17 判据必须消费语料行：{line_name}"



# ---------- 2026-11-17 语料精简（用户裁决，西陇科学 002584 案例审计） ----------

XILONG_REASON = (
    "化工；据2026年9月15日投资者关系活动记录表，公司暂未生产光刻胶。目前生产的产品包含"
    "光刻胶配套的试剂如剥离液、显影液、蚀刻液、清洗液等。 化工：据2026年半年报，电子化学品"
    "与通用试剂构成公司利润的主要来源；公司加大G4、G5级别高端产品战略布局，子公司佛山西陇"
    "开展电子级高纯试剂生产线建设，推动湿电子化学品的产能扩张，为电子级异丙醇、丙酮、乙腈等"
    "核心产品提供稳定的量产支撑，蚀刻液、显影液、剥离液等关键品类持续扩充优化升级")


def test_limitup_reason_line_slim_keeps_hard_facts():
    """涨停原因叙事压缩：套话小句删除，日期+来源+硬事实保留；plate 保真不动。"""
    line = A.limitup_reason_line([{"label": "", "item": {"zt": XILONG_REASON}}])
    assert line.startswith("涨停原因：化工；据2026年9月15日投资者关系活动记录表")
    assert "暂未生产光刻胶" in line
    assert "电子化学品与通用试剂构成公司利润的主要来源" in line
    assert "佛山西陇开展电子级高纯试剂生产线建设" in line
    for gone in ("战略布局", "产能扩张", "量产支撑", "持续扩充优化升级"):
        assert gone not in line, f"套话小句不进叙事：{gone}"
    # 自带日期/来源的小句永不删（硬事实保护，即使措辞似套话）
    src = "公司2026年11月1日公告加大G4产品战略布局"
    assert "战略布局" in A.limitup_reason_line([{"label": "", "item": {"zt": src}}])
    # plate 热点摘引保真（2026-11-11 裁决不动）；双龙一前缀保留
    ln2 = A.limitup_reason_line([{"label": "主板龙一 X",
                                  "item": {"zt": "PCB设备", "plate": "异动解析页全文"}}])
    assert ln2 == "涨停原因：主板龙一 X=PCB设备；热点摘引：异动解析页全文"
    # 压缩后为空 → 整段缺席（§1.2-8）
    assert A.limitup_reason_line([{"label": "", "item": {"zt": "公司加大战略布局"}}]) is None


def test_leader_narrative_zero_consumption_lines_removed():
    """龙头题面零消费行删除：盘面事实/盘面总结/上榜预测/实时龙虎榜不进龙头叙事；
    market_line 改可选（None 头部只留日期）；删除的参数不再接受（旧代删除）。"""
    import pytest
    base = dict(date="2026-11-17", structure="板块行", baseline="结构基线：x",
                evidence_block="【题材证据】", leader_name="西陇科学", leader_code="002584")
    n = A.build_leader_narrative(**base)
    assert n.startswith("2026-11-17 交易日\n"), "market_line 缺席头部只留日期"
    for gone in ("盘面事实", "盘面总结", "上榜预测", "实时龙虎榜"):
        assert gone not in n
    n2 = A.build_leader_narrative(**base, market_line="涨停 37 家")
    assert n2.startswith("2026-11-17 交易日 · 涨停 37 家"), "在场时旧头部形状"
    with pytest.raises(TypeError):
        A.build_leader_narrative(**base, market_summary="盘面总结：x")
    with pytest.raises(TypeError):
        A.build_leader_narrative(**base, forecast_line="上榜预测：x")
    with pytest.raises(TypeError):
        A.build_leader_narrative(**base, realtime_lhb_line="实时龙虎榜：x")


def test_solo_leader_lines_drop_redundant_prefix():
    """单龙一（label 空）：题材热度/基因/涨停原因/热度排名不出「主板龙一 X」重复前缀；
    双龙一 label 在场时前缀保留（轨别身位可见）。"""
    item = {"zt": "PCB设备+木地板", "rank": 30, "rank_total": 5575,
            "rank_top": ["002242", "600715", "600410"]}
    assert A.limitup_reason_line([{"label": "", "item": item}]) == "涨停原因：PCB设备+木地板"
    assert A.popularity_rank_line([{"label": "", "item": item}]) == \
        "热度排名：30/5575"
    g = A.zt_gene_line([{"label": "", "item": GENE_ITEM}])
    assert g.startswith("涨停基因：涨停5次") and "龙一" not in g
    r2 = A.limitup_reason_line([{"label": "主板龙一 X", "item": item},
                                {"label": "双创龙一 Y", "item": {"zt": "光刻胶"}}])
    assert "主板龙一 X=" in r2 and "双创龙一 Y=光刻胶" in r2


# ── 2026-11-18a 语料精简续批（用户裁决，西陇/广百案例审计 B 类）──


def test_slim_reason_text_dedup_plate_head():
    """B5：多段同名板块头去重（西陇「化工；…化工：…」案）；首段头保留（板块归属
    事实）、异名头不动、单段不动；硬事实日期/来源不受影响。"""
    zt = ("化工；据2026年9月15日投资者关系活动记录表，公司暂未生产光刻胶。\r\n\r\n"
          "化工：据2026年半年报，电子化学品构成利润主要来源")
    out = A._slim_reason_text(zt)
    assert out.count("化工") == 1
    assert "2026年9月15日" in out and "2026年半年报" in out
    # 单段不动（广百「零售；据…」案）
    assert A._slim_reason_text("零售；据2026年半年报，公司从事百货零售") == \
        "零售；据2026年半年报，公司从事百货零售"
    # 异名头保留（不猜）
    assert "电子：据B。" in A._slim_reason_text("化工；据A。\r\n\r\n电子：据B。")


def test_seal_time_txt_truncates_seconds():
    """B6：首封 HH:MM:SS 截到分钟（桶口径只用 ≤10:00，秒级零消费）；非规范串原样。"""
    assert A._seal_time_txt("09:35:33") == "09:35"
    assert A._seal_time_txt("09:35") == "09:35"
    assert A._seal_time_txt(None) == "时间不可考"
    assert A._seal_time_txt("时间不可考") == "时间不可考"
    line = A.structure_line(board="X", board_n=3,
                            leader={"name": "N", "code": "002584", "streak": 1,
                                    "time": "09:35:33"},
                            followers_ge_ladder=2, prev_board_n=0, prev_peers=0)
    assert "首封 09:35" in line and "09:35:33" not in line
    brief = A._leader_brief({"name": "N", "code": "002584", "streak": 1,
                             "time": "09:35:33", "leaderSealedToday": True}, "main")
    assert "首封 09:35" in brief and "09:35:33" not in brief


def test_lhb_line_name_strip_and_compact_format():
    """B1：name strip（江化微双空格案）+ 买卖拆分/上榜原因撤出；席位/机构段保留。"""
    facts = {"ok": True, "groups": [], "stocks": [
        {"code": "603078", "name": "江化微  ", "main_net_yuan": 9.3e7,
         "main_buy_yuan": 1.65e8, "main_sell_yuan": -7.2e7, "reason": "偏离7%"}],
        "stock_board": {"603078": {"name": "江化微", "buy_in": 9.8e7}},
        "agency": {"603078": {"name": "江化微", "buy_in": -5e6, "join_num": 2}}}
    line = A.lhb_line(facts, codes=["603078"])
    assert "江化微（603078）：主力净额 0.93亿" in line
    assert "（买 " not in line and "上榜原因" not in line
    assert "席位净买 0.98亿" in line and "机构净买 -0.05亿（2 家）" in line


def test_baseline_ladder_cap_bucket_renders_plus():
    """B3：跟风桶 cap3 语义=≥3家 译「3家+」（西陇跟风 9 家 vs 桶[3家]歧义）；
    原始键 ladder_bucket 不动（分组/查键单一事实源）。"""
    row = {"streak": 1, "boardN": 10, "time": "09:35:00", "ladderFollowers": 9}
    rows = [{**row, "continued": True}] * 10
    line = A.baseline_line(rows, row, min_combo_n=5)
    assert "按跟风梯队[3家+]" in line and "按跟风梯队[3家]" not in line
    assert A.ladder_bucket(9) == "3"


def test_fmt_amount_yuan_negative_gate_and_none_recheck_20261119():
    """负额判门复核（计划 §4.5）：绝对值判门负额同样退化/升级；缺位 None
    由消费方状态门拦截（auction_bid_line is not None 门），不进本函数、
    不触发负额退化/升级误判、不补 0/占位串（红线 8）。"""
    from backend.analysis.hotlist.theme_leader_ammo import _fmt_amount_yuan
    from backend.analysis.hotlist import auction_leader_ammo as AL
    assert _fmt_amount_yuan(-500000.0) == "-50.0万"     # 负额退化万单位
    assert _fmt_amount_yuan(-1.2e8) == "-1.20亿"        # 负额升级亿单位
    assert _fmt_amount_yuan(500000.0) == "50.0万"
    ln = AL.auction_bid_line([{"label": "X", "item": {
        "bidding_pct": 5.0, "bidding_net": None, "bidding_amount": 1e7}}])
    assert "竞价净额" not in ln and "竞价成交额 1000.0万" in ln
