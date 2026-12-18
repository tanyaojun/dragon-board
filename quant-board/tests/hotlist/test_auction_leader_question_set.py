# -*- coding: utf-8 -*-
"""竞价龙头链题集合同：撮合涨幅单主链、试盘窗掉池标注、形态四格两轴真值表、
封板五档锚定档序、续板基础题证据面。全 mock，零 jev 零网络。"""
from __future__ import annotations

from backend.analysis.hotlist import auction_leader_ammo as AL

# ── 试盘行：撮合前离开试盘池标注 + 撮合涨幅单主链 ─────────────────────────

TRIAL_EXITED = {"start_time": "09:15:03", "end_time": "09:21:43",
                "first_amount": 2.06e8, "first_add": 174_000.0,
                "max_amount": 2.07e8, "last_amount": 4.22e7, "jj_percent": 2.86}
TRIAL_HELD = {"start_time": "09:15:03", "end_time": "09:25:00",
              "first_amount": 2.3e4, "max_amount": 2.3e4, "last_amount": 2.3e4,
              "jj_percent": 5.26}


def test_trial_line_window_ended_before_match_is_labelled():
    """试盘窗早于 09:25:00 结束 → 头部标「撮合前离开试盘池」；撮合涨幅是 09:25
    撮合值，不再挂窗末时点（旧标注与过程事实行末帧同时点异值）。"""
    ln = AL.auction_trial_line(TRIAL_EXITED)
    assert ln.startswith("竞价试盘（09:15:03–09:21:43，撮合前离开试盘池）：")
    assert "首开 2.06亿" in ln and "最终 4220.0万" in ln
    assert "撮合涨幅 +2.86%（09:25 匹配）" in ln
    assert "时点" not in ln and "竞价全程匹配" not in ln


def test_trial_line_held_to_match_has_no_exit_label():
    ln = AL.auction_trial_line(TRIAL_HELD)
    assert ln.startswith("竞价试盘（09:15:03–09:25:00）：")
    assert "离开试盘池" not in ln
    assert "撮合涨幅 +5.26%（09:25 匹配）" in ln


def test_trial_line_omits_matched_when_bid_line_carries_it():
    """撮合涨幅单一事实源=竞价行「竞价涨幅」；竞价行已出该段时试盘行不重复。"""
    ln = AL.auction_trial_line(TRIAL_EXITED, matched_elsewhere=True)
    assert ln.startswith("竞价试盘（09:15:03–09:21:43，撮合前离开试盘池）：")
    assert "撮合涨幅" not in ln and "首开 2.06亿" in ln


def test_matched_pcts_from_trial_keeps_numeric_only():
    rows = {"sh600641": {"jj_percent": 2.86}, "000001": {"jj_percent": "3.0"},
            "300520": {"jj_percent": None}, "688023": {"jj_percent": 1.9},
            "603999": {}, "nan": float("nan")}
    out = AL.matched_pcts_from_trial(rows)
    assert out == {"600641": 2.86, "688023": 1.9}
    assert AL.matched_pcts_from_trial(None) == {}


# ── 撮合读数终值来源门控（单一收口）────────────────────────────────────────

def _live_row(**over):
    """非终值来源行形态（=腾讯实时快照兜底行，值停在窗内早时刻）。"""
    row = {"start_time": "09:15:03", "end_time": "09:25:00",
           "first_amount": 2.06e8, "first_add": 174_000.0,
           "max_amount": 2.07e8, "last_amount": 4.22e7,
           "jj_percent": 9.61, "pct0925": 9.61, "p0925": 10.5,
           "jjSource": "tencent_live", "open0925Src": "tencent_live",
           "price": 9.8, "percent": 8.4, "pctLastTick": 8.4}
    row.update(over)
    return row


def test_terminal_match_view_gates_non_terminal_sources():
    """tencent_live / series_last / 来源缺位行：撮合三读数置 None，首开/首加/
    最大/最终与起止时点等过程字段、来源留痕原样保留；终值来源行原样透传。"""
    rows = {"600120": _live_row(),
            "600198": _live_row(jjSource="series_last", open0925Src="series_last",
                                jj_percent=3.2, pct0925=3.2),
            "600100": _live_row(jjSource=None, open0925Src=None),
            "600101": _live_row(jjSource="mbl_terminal", open0925Src="mbl_terminal"),
            "600102": _live_row(jjSource="tencent_open", open0925Src="tencent_open")}
    view = AL.terminal_match_view(rows)
    for c in ("600120", "600198", "600100"):
        r = view[c]
        assert r["jj_percent"] is None and r["pct0925"] is None and r["p0925"] is None
        assert r["first_amount"] == 2.06e8 and r["last_amount"] == 4.22e7
        assert r["max_amount"] == 2.07e8 and r["first_add"] == 174_000.0
        assert r["start_time"] == "09:15:03" and r["end_time"] == "09:25:00"
        assert r["jjSource"] == rows[c]["jjSource"], "来源留痕不抹（trialJJSource 审计原料）"
    assert view["600101"]["jj_percent"] == 9.61 and view["600102"]["pct0925"] == 9.61
    assert rows["600120"]["jj_percent"] == 9.61, "视图不改输入"
    assert AL.terminal_match_view(None) == {}


def test_matched_pcts_terminal_excludes_non_terminal_rows():
    """撮合涨幅映射只收终值来源行；非终值行即使带数值也不进映射。"""
    rows = {"600120": _live_row(),
            "600198": _live_row(jjSource="series_last", jj_percent=3.2),
            "600101": _live_row(jjSource="mbl_terminal"),
            "600102": _live_row(jjSource="tencent_open")}
    assert AL.matched_pcts_from_trial(AL.terminal_match_view(rows)) == \
        {"600101": 9.61, "600102": 9.61}
    assert AL.matched_pcts_from_trial(AL.terminal_match_view(None)) == {}


def test_trial_line_non_terminal_source_has_no_match_segment():
    """门控行（撮合读数缺席）的试盘行：无「撮合涨幅」段，过程额段照出。"""
    gated = AL.terminal_match_view({"600120": _live_row()})["600120"]
    ln = AL.auction_trial_line(gated)
    assert ln is not None and "撮合涨幅" not in ln
    assert "首开 2.06亿" in ln and "最终 4220.0万" in ln


# ── 封板档位 × 过程形态 方向审计（仅历史代际档；读口对旧档即时回算）────────

def test_seal_shape_mismatch_truth_table():
    """档位判高而形态非稳强 / 档位判低·极低而形态稳强 → True；同向或中档 → False；
    任一证据不足或缺位 → None（不可判，不伪装一致）。仅历史代际档函数。"""
    f = AL.seal_shape_mismatch
    assert f("high_ge65", "weak_open") is True
    assert f("high_ge65", "spike_fade") is True
    assert f("low_25_45", "steady_strong") is True
    assert f("verylow_lt25", "steady_strong") is True
    assert f("high_ge65", "steady_strong") is False
    assert f("low_25_45", "weak_open") is False
    assert f("mid_45_65", "weak_open") is False
    assert f("mid_45_65", "steady_strong") is False
    assert f("insufficient", "steady_strong") is None
    assert f("high_ge65", "insufficient") is None
    assert f(None, "steady_strong") is None and f("high_ge65", None) is None


# ── 题面合同 ───────────────────────────────────────────────────────────────

def test_shape_question_single_matched_source_and_exclusive_axes():
    ins = AL.QUESTIONS_AUCTION_LEADER["auction_process_shape"]["instructions"]
    assert "只取竞价行「竞价涨幅」" in ins and "竞价试盘行「撮合涨幅」" in ins
    assert "撮合前离开试盘池" in ins, "试盘窗止点进档内合读"
    assert "板内排位" in ins and "涨停委买额" in ins
    assert "四格互斥" in ins and "只调置信不改档" in ins
    assert "oneword_seal" not in ins
    crit = AL.QUESTIONS_AUCTION_LEADER["auction_process_shape"]["criteria"]
    assert set(crit) == {"steady_strong", "high_fade", "low_flat", "low_fade",
                         "insufficient"}, "四格互斥（三档互斥旧键退役）"


def test_shape_four_cells_axis_truth_table():
    """两轴真值表逐格：撮合位（不低于/低于限制一半）×是否回落 → 唯一格，
    程序两轴读数（struct_anchor.shapeRule）与题面四格同表。"""
    for high, faded, cell in ((True, False, "steady_strong"),
                              (True, True, "high_fade"),
                              (False, False, "low_flat"),
                              (False, True, "low_fade")):
        a = AL.struct_anchor(
            code="600120",
            matched_pct=9.0 if high else 4.0,
            matched_src="mbl_terminal",
            first_pct={True: {False: 9.5, True: 13.0},
                       False: {False: 4.5, True: 9.0}}[high][faded])
        assert (a["high"], a["faded"]) == (high, faded), (high, faded)
        assert a["shapeRule"] == cell, (high, faded)


def test_seal_question_anchor_locked_bands():
    ins = AL.QUESTIONS_AUCTION_LEADER["auction_leader_seal_today"]["instructions"]
    assert "偏离依据" not in ins, "偏离依据题退场后不得留悬空引用"
    assert "概率中枢=「结构锚档」行的锚档" in ins, "封板题以结构锚档定中枢"
    assert "L1–L3 低、L4 高、L5 极高" in ins, "低位三档合并刻度进题面"
    assert "只允许相对锚档所在档上移或下移一档" in ins
    assert "清单外证据" in ins and "只调 confidence，不移档" in ins
    assert "「竞价承接」行与「板块竞价跟风」行只调 confidence，不作移档证据" in ins
    assert "锚档 L1、L2、L3 不得判 vhigh_ge65" in ins and "锚档 L5 不得判 low_lt15" in ins
    assert "「昨日结构」行昨日未封板" in ins
    assert "硬一字" in ins, "一字板分支保留（零值=无对手盘非抛压）"
    # 协议事实：choice 题对同一叙事独立判答，题面不得引用其他题的判答
    for other in ("「过程形态」题判答", "「续板基础」题判答", "「催化硬度」题判答"):
        assert other not in ins, other
    crit = AL.QUESTIONS_AUCTION_LEADER["auction_leader_seal_today"]["criteria"]
    assert list(crit) == ["vhigh_ge65", "high_35_65", "low_lt15", "insufficient"]
    assert AL.SEAL_BANDS_AUCTION_LEADER == ("low_lt15", "high_35_65", "vhigh_ge65")
    # 三档刻度单一事实源：封板档位键 = 结构锚档 bandKey 全集（低位三档同键）
    assert set(crit) - {"insufficient"} == {
        m["bandKey"] for m in AL.STRUCT_ANCHOR_LEVELS.values()}


def test_seal_criteria_matches_seal_audit_functions():
    """三档 criteria 与 seal_anchor_gap/prohibition/move_supported 逐格一致：
    同档不偏移；可判移档恰 ±1 且需 ≥2 条同向清单证据；L1–L3→vhigh、L5→low
    触禁令（criteria 不列该路径、move_supported 判 False）。"""
    crit = AL.QUESTIONS_AUCTION_LEADER["auction_leader_seal_today"]["criteria"]
    assert crit["vhigh_ge65"] == "极高 ≥65%：锚档 L5（未触发移档时）；或锚档 L4 且两条上调证据同时在场"
    assert crit["high_35_65"] == ("高 35%–65%：锚档 L4（未触发移档时）；或锚档 L5 且至少两条下调证据"
                                  "同时在场；或锚档 L1–L3 且两条上调证据同时在场")
    assert crit["low_lt15"] == ("低 <15%：锚档 L1、L2、L3（未触发移档时）；或锚档 L4 且至少两条下调"
                                "证据同时在场")
    up2 = {"ztBuyGe1Yi": True, "rankTopQ": True}
    up1 = {"ztBuyGe1Yi": True, "rankTopQ": None}
    down2 = {"ztBuyLt01Yi": True, "rankBottomQ": True, "prevNotSealed": False}
    for lv in range(1, 6):
        band = AL.STRUCT_ANCHOR_LEVELS[lv]["bandKey"]
        assert AL.seal_anchor_gap(band, lv) == 0
        assert AL.seal_anchor_prohibition(band, lv) is False
        assert AL.seal_move_supported(band, lv, up2) is None
        for choice in AL.SEAL_BANDS_AUCTION_LEADER:
            gap = AL.seal_anchor_gap(choice, lv)
            proh = AL.seal_anchor_prohibition(choice, lv)
            assert proh == ((lv in (1, 2, 3) and choice == "vhigh_ge65")
                            or (lv == 5 and choice == "low_lt15"))
            if proh:
                assert abs(gap) == 2
                assert AL.seal_move_supported(choice, lv, up2) is False
            elif gap == 1:
                assert AL.seal_move_supported(choice, lv, up2) is True
                assert AL.seal_move_supported(choice, lv, up1) is False
            elif gap == -1:
                assert AL.seal_move_supported(choice, lv, down2) is True
                assert AL.seal_move_supported(choice, lv, up1) is False


def test_carry_question_cites_only_lines_the_narrative_emits():
    """续板基础题证据清单逐行可对上叙事行名（防悬空引用）；同伴事实不作本股证据；
    行缺席不是证据；全部 T−1 行缺席才判不足。"""
    q = AL.QUESTIONS_AUCTION_LEADER["leader_carry_base"]
    ins = q["instructions"]
    for name in ("昨日结构行", "昨日封板质量行", "板块梯队行", "涨停基因行", "热度排名行",
                 "公告计数行", "龙虎榜行", "监管风险行"):
        assert name in ins, name
    assert "「板内相关个股 N 只上榜」" in ins and "不作本股证据" in ins
    assert "行缺席不是证据" in ins
    assert "只披露不单独定档" in ins, "监管点名只披露"
    # 叙事行名对齐：各行的行首在叙事构建器产物中可出现
    narr = AL.build_auction_leader_narrative(
        date="2026-12-04", prev_date="2026-12-03",
        leader_name="浙江东方", leader_code="600120", board="量子科技",
        push_line=None, bid_line=None,
        structure="昨日（2026-12-03）结构：昨日未封板",
        seal_quality_line="昨日封板质量（16:40）：待判龙头 捷昌驱动：封单 1.12亿=实际流通 2.2%",
        ladder_line="昨日（2026-12-03）板块梯队形态：首板 3 家 / 2板 1 家",
        gene_line="涨停基因：涨停5次、次日红盘66.7%",
        popularity_rank_line="热度排名：28/5575",
        notice_count_line="公告计数：龙一 中京电子：公告 1/研报 0",
        regulatory_line="监管风险：待判龙头 中京电子002579 明日涨停即触发严重异动 昨5连板",
        lhb_facts_line="龙虎榜（2026-12-03 榜单）：待判龙头 捷昌驱动：主力净额 0.86亿；"
                       "相关个股 格尔软件（603232）：主力净额 0.73亿",
        evidence_block="【题材证据】")
    for head in ("昨日（2026-12-03）结构：", "昨日封板质量（", "板块梯队形态：", "涨停基因：",
                 "热度排名：", "公告计数：", "监管风险：", "龙虎榜（", "待判龙头 ", "相关个股 "):
        assert head in narr, head


def test_dispatch_order_facets_before_seal_band():
    """两面证据题（形态/续板基础）与催化硬度在前，封板档位压轴合读。"""
    q = AL.AUCTION_LEADER_QUESTIONS
    assert q[-1] == "auction_leader_seal_today"
    assert q.index("auction_process_shape") < q.index("auction_leader_seal_today")
    assert q.index("leader_carry_base") < q.index("auction_leader_seal_today")


def test_leader_questions_no_rationale_duty_no_cross_question_pointer():
    """协议约束：个股四题各自独立判答，判答只有选项与概率、无理由字段——题面与判据
    不得设「理由」义务，也不得指向其他题（判答单题时看不到其他题）。催化题文本承接自
    题材链题集（通篇「理由必须点名」义务写法），须在竞价链本地改写，防上游措辞回流。"""
    for key in AL.AUCTION_LEADER_QUESTIONS:
        q = AL.QUESTIONS_AUCTION_LEADER[key]
        text = q["instructions"] + "\n" + "\n".join(q["criteria"].values())
        for duty in ("理由必须", "理由中", "须在理由", "在理由", "引用义务"):
            assert duty not in text, f"{key} 残留理由义务：{duty}"
        for other in ("封板题", "形态题", "续板基础题", "催化硬度题"):
            assert other not in text, f"{key} 指向其他题：{other}"
    cat = AL.QUESTIONS_AUCTION_LEADER["leader_catalyst_hardness"]["instructions"]
    # 改写只撤义务、不动证据标准：硬事实以叙事写明的日期与来源为准；软成分并存不降档
    assert "硬事实以叙事中写明的日期与来源为准" in cat
    assert "与硬事实并存时不降低硬事实档位" in cat
    assert "本题不得因方向利空而降档至软催化" in cat
