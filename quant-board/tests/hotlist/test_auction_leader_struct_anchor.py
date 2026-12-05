# -*- coding: utf-8 -*-
"""竞价龙头结构锚档五级（程序直算，零模型）合同测试：规则表驱动 + 边界 +
叙事行渲染与行序 + 试盘行行头共用判据回归。全离线零 jev 零网络。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.analysis.hotlist import auction_leader_ammo as AL


def _anchor(**over):
    """基准原料：主板码、撮合 +4.0%（低于 10% 限制一半）、在池、首帧 +4.5、
    试盘观测至撮合、无 T−1 活跃行、无微调证据读数。"""
    kw = dict(code="600120", matched_pct=4.0, matched_src="mbl_terminal",
              first_pct=4.5, sealed_prev=None, structure_line=None,
              gene_line=None, popularity_rank_line=None, notice_count_line=None,
              trial_row={"start_time": "09:15:00", "end_time": "09:25:00"},
              zt_buy_amount=None, rank=None, rank_n=None)
    kw.update(over)
    return AL.struct_anchor(**kw)


# ── 规则表驱动：五级各至少 1 例 ─────────────────────────────────────────────

def test_rule_table_five_levels():
    a5 = _anchor(matched_pct=9.0, first_pct=9.5)
    assert (a5["level"], a5["levelLabel"], a5["levelName"], a5["bandKey"]) == \
        (5, "L5", "极高", "vhigh_ge65")
    assert (a5["rate"], a5["n"]) == (0.789, 19)
    assert a5["high"] is True and a5["faded"] is False
    assert a5["shapeRule"] == "steady_strong"

    a4 = _anchor(matched_pct=9.0, first_pct=12.5)
    assert (a4["level"], a4["levelLabel"], a4["bandKey"]) == (4, "L4", "high_35_65")
    assert a4["faded"] is True and a4["fadePp"] == 3.5
    assert a4["shapeRule"] == "high_fade"

    a3 = _anchor(sealed_prev=True, structure_line="昨日（2026-12-03）结构：昨日封板",
                 gene_line="涨停基因：涨停5次",
                 popularity_rank_line="热度排名：28/5575")
    assert (a3["level"], a3["bandKey"]) == (3, "mid_15_35")
    assert a3["t1Active"] == 3 and a3["t1"]["sealedPrev"] and a3["t1"]["gene"]
    assert a3["inPool"] is True and a3["shapeRule"] == "low_flat"

    a2 = _anchor(gene_line="涨停基因：涨停5次", popularity_rank_line="热度排名：28/5575")
    assert (a2["level"], a2["bandKey"]) == (2, "low_8_15")
    assert a2["t1Active"] == 2 and a2["inPool"] is True

    a1 = _anchor(matched_src="tencent_open")
    assert (a1["level"], a1["bandKey"]) == (1, "vlow_lt8")
    assert a1["inPool"] is False and a1["t1Active"] == 0
    assert a1["shapeRule"] == "low_flat"


# ── 边界 ───────────────────────────────────────────────────────────────────

def test_boundary_exactly_half_limit():
    """撮合涨幅恰好=限制一半 → 主轴「不低于一半」（≥）。"""
    a = _anchor(matched_pct=5.0)
    assert a["high"] is True and a["level"] == 5
    # 688/30 开头限制 20：9.99 < 10 → 低于一半 → 走 T−1/在池轴
    b = _anchor(code="300001", matched_pct=9.99)
    assert b["limitPct"] == 20 and b["high"] is False and b["level"] == 2
    # 北交所 4/8 开头限制 30
    c = _anchor(code="430047", matched_pct=15.0)
    assert c["limitPct"] == 30 and c["high"] is True and c["level"] == 5


def test_boundary_exactly_three_pp_fade():
    """首帧→撮合差恰好 3.0 个百分点 → 回落（≥）；2.99 → 未回落。"""
    a = _anchor(matched_pct=9.0, first_pct=12.0)
    assert a["faded"] is True and a["fadePp"] == 3.0 and a["level"] == 4
    b = _anchor(matched_pct=9.0, first_pct=11.99)
    assert b["faded"] is False and b["level"] == 5
    # 回落可越涨停虚拟位：首帧更高、差更大（榜外+零活跃 → L1 低位回落）
    c = _anchor(matched_pct=4.0, first_pct=10.5, matched_src="tencent_open")
    assert c["faded"] is True and c["fadePp"] == 6.5
    assert c["level"] == 1 and c["shapeRule"] == "low_fade"


def test_boundary_t1_active_exactly_three():
    """昨日活跃恰好 3 项 + 在池 + 低于一半 → L3；2 项 → L2；首帧缺席走未回落。"""
    three = _anchor(notice_count_line="公告计数：公告 1/研报 0",
                    popularity_rank_line="热度排名：28/5575",
                    gene_line="涨停基因：涨停5次")
    assert three["t1Active"] == 3 and three["level"] == 3
    two = _anchor(popularity_rank_line="热度排名：28/5575",
                  gene_line="涨停基因：涨停5次")
    assert two["t1Active"] == 2 and two["level"] == 2


def test_boundary_zt_buy_amount_thresholds():
    """涨停委买额恰好 1 亿 → 上调候选；恰好 0.1 亿 → 双标记均否；缺席 → 双 None。"""
    a = _anchor(zt_buy_amount=1e8)
    assert a["ztBuyGe1Yi"] is True and a["ztBuyLt01Yi"] is False
    assert a["ztBuyYi"] == 1.0
    b = _anchor(zt_buy_amount=0.1e8)
    assert b["ztBuyGe1Yi"] is False and b["ztBuyLt01Yi"] is False
    c = _anchor(zt_buy_amount=9999999.0)
    assert c["ztBuyGe1Yi"] is False and c["ztBuyLt01Yi"] is True
    d = _anchor(zt_buy_amount=None)
    assert d["ztBuyGe1Yi"] is None and d["ztBuyLt01Yi"] is None and d["ztBuyYi"] is None
    e = _anchor(zt_buy_amount="n/a")
    assert e["ztBuyGe1Yi"] is None and e["ztBuyLt01Yi"] is None


def test_boundary_rank_quarters_and_small_board():
    """排位四分位：板内只数 ≥4 才可判；恰在边界（排名=只数/4 / 只数×3/4）。"""
    a = _anchor(rank=1, rank_n=4)
    assert a["rankTopQ"] is True and a["rankBottomQ"] is False
    b = _anchor(rank=4, rank_n=4)
    assert b["rankTopQ"] is False and b["rankBottomQ"] is True
    c = _anchor(rank=2, rank_n=8)
    assert c["rankTopQ"] is True and c["rankBottomQ"] is False
    d = _anchor(rank=6, rank_n=8)
    assert d["rankTopQ"] is False and d["rankBottomQ"] is False
    e = _anchor(rank=7, rank_n=8)
    assert e["rankBottomQ"] is True
    # 板内只数 <4 → 不可判（None，不伪装 False）
    f = _anchor(rank=1, rank_n=3)
    assert f["rankTopQ"] is None and f["rankBottomQ"] is None
    g = _anchor(rank=None, rank_n=None)
    assert g["rankTopQ"] is None and g["rankBottomQ"] is None and g["rank"] is None


def test_first_pct_absent_reads_not_faded():
    """首帧缺席 → 过程轴按未回落读且 fadeKnown=False；叙事行过程轴段标「首帧缺席」。"""
    a = _anchor(matched_pct=9.0, first_pct=None)
    assert a["fadeKnown"] is False and a["faded"] is False and a["fadePp"] is None
    assert a["level"] == 5 and a["shapeRule"] == "steady_strong"
    assert "撮合位不低于限制一半、首帧缺席、撮合时竞价榜内" in AL.auction_struct_anchor_line(a)


def test_matched_pct_absent_no_anchor():
    """撮合涨幅缺席 → 无锚档 + shapeRule insufficient；不回退、不补 0。"""
    a = _anchor(matched_pct=None)
    assert a["anchorState"] == "no_matched_pct"
    assert a["level"] is None and a["shapeRule"] == "insufficient"
    assert a["matchPct"] is None and a["high"] is None
    assert AL.auction_struct_anchor_line(a) is None


def test_limit_unavailable():
    """代码段判不出限制（非 6 位数字码）→ anchorState=no_limit。"""
    a = _anchor(code="")
    assert a["anchorState"] == "no_limit" and a["limitPct"] is None
    assert a["level"] is None and a["shapeRule"] == "insufficient"
    assert a["matchPct"] == 4.0, "撮合涨幅在场原样保留（缺席只在锚档级）"


def test_in_pool_by_matched_source():
    """在池=撮合终值来源 mbl_terminal；腾讯补源两档=榜外；来源缺位 → None。"""
    assert _anchor(matched_src="mbl_terminal")["inPool"] is True
    assert _anchor(matched_src="tencent_open")["inPool"] is False
    assert _anchor(matched_src="tencent_auction")["inPool"] is False
    # 来源不可判：L1–L3 条件均不命中 → level=None（不伪装在池/榜外）
    u = _anchor(matched_src=None)
    assert u["inPool"] is None and u["level"] is None


def test_trial_survive_shares_exit_judgement():
    """trialSurvive 与试盘行行头「撮合前离开试盘池」同一实现：
    规范时点 ≥09:25:00 → True；< → False；不可读（缺/非规范）→ None。"""
    assert _anchor(trial_row={"end_time": "09:25:00"})["trialSurvive"] is True
    assert _anchor(trial_row={"end_time": "09:26:58"})["trialSurvive"] is True
    assert _anchor(trial_row={"end_time": "09:21:43"})["trialSurvive"] is False
    assert _anchor(trial_row={"end_time": "092143"})["trialSurvive"] is False
    assert _anchor(trial_row={})["trialSurvive"] is None
    assert _anchor(trial_row={"end_time": "9:25:00"})["trialSurvive"] is None
    assert _anchor(trial_row=None)["trialSurvive"] is None


def test_trial_line_header_text_unchanged():
    """共用判据抽取后试盘行行头输出逐字不变（回归）。"""
    exited = {"start_time": "09:15:03", "end_time": "09:21:43",
              "first_amount": 2.06e8, "last_amount": 4.22e7, "jj_percent": 2.86}
    ln = AL.auction_trial_line(exited)
    assert ln.startswith("竞价试盘（09:15:03–09:21:43，撮合前离开试盘池）：")
    assert "撮合涨幅 +2.86%（09:25 匹配）" in ln
    held = {"start_time": "09:15:03", "end_time": "09:25:00",
            "first_amount": 2.3e4, "last_amount": 2.3e4, "jj_percent": 5.26}
    ln2 = AL.auction_trial_line(held)
    assert ln2.startswith("竞价试盘（09:15:03–09:25:00）：")
    assert "离开试盘池" not in ln2
    # 起止时点不可锚 → 头部只出可锚一端，离池标注不出（原行为）
    ln3 = AL.auction_trial_line({"start_time": "09:15", "end_time": "9:21"})
    assert ln3 is None or "撮合前离开试盘池" not in ln3


# ── 数值缺席不补 0 ─────────────────────────────────────────────────────────

def test_missing_values_stay_none():
    a = _anchor(first_pct="x", matched_pct=float("nan"), rank="1", rank_n=0,
                zt_buy_amount=True)
    assert a["anchorState"] == "no_matched_pct"
    assert a["firstPct"] is None and a["rank"] is None and a["rankN"] is None
    assert a["ztBuyYi"] is None and a["faded"] is None


# ── 叙事行 ─────────────────────────────────────────────────────────────────

def test_anchor_line_five_renderings():
    l5 = AL.auction_struct_anchor_line(_anchor(matched_pct=9.0, first_pct=9.5))
    assert l5 == ("结构锚档：L5 极高；撮合位不低于限制一半、首帧→撮合回落未达 3 个百分点、"
                  "撮合时竞价榜内、昨日活跃 0/4；同档历史当日封板率 78.9%（19 样本）")
    l4 = AL.auction_struct_anchor_line(_anchor(
        matched_pct=9.0, first_pct=12.5, matched_src="tencent_open",
        gene_line="涨停基因：涨停5次", popularity_rank_line="热度排名：28/5575",
        notice_count_line="公告计数：公告 1/研报 0"))
    assert l4 == ("结构锚档：L4 高；撮合位不低于限制一半、首帧→撮合回落达 3 个百分点、"
                  "撮合时竞价榜外、昨日活跃 3/4；同档历史当日封板率 37.5%（8 样本）")
    l3 = AL.auction_struct_anchor_line(_anchor(
        sealed_prev=True, structure_line="昨日（2026-12-03）结构：昨日封板",
        gene_line="涨停基因：涨停5次", popularity_rank_line="热度排名：28/5575"))
    assert l3 == ("结构锚档：L3 中；撮合位低于限制一半、首帧→撮合回落未达 3 个百分点、"
                  "撮合时竞价榜内、昨日活跃 3/4；同档历史当日封板率 28.0%（25 样本）")
    l2 = AL.auction_struct_anchor_line(_anchor(
        gene_line="涨停基因：涨停5次", popularity_rank_line="热度排名：28/5575"))
    assert l2 == ("结构锚档：L2 低；撮合位低于限制一半、首帧→撮合回落未达 3 个百分点、"
                  "撮合时竞价榜内、昨日活跃 2/4；同档历史当日封板率 9.5%（63 样本）")
    l1 = AL.auction_struct_anchor_line(_anchor(matched_src="tencent_open"))
    assert l1 == ("结构锚档：L1 极低；撮合位低于限制一半、首帧→撮合回落未达 3 个百分点、"
                  "撮合时竞价榜外、昨日活跃 0/4；同档历史当日封板率 4.9%（41 样本）")
    # 在池轴=竞价榜内外（MBL 竞价榜成员），不得写成试盘池——试盘池存续是另一轴，
    # 写成试盘池会与试盘行「撮合前离开试盘池」同篇互斥
    for txt in (l5, l4, l3, l2, l1):
        assert "试盘池" not in txt
    # 不写回落具体数字、不写涨停委买额/板内排位（数字在竞价过程事实行与竞价行）
    for txt in (l5, l4, l3, l2, l1):
        assert "个百分点" in txt and "涨停委买额" not in txt and "板内第" not in txt


def test_anchor_line_absent_when_no_anchor():
    assert AL.auction_struct_anchor_line(None) is None
    no_match = _anchor(matched_pct=None)
    assert AL.auction_struct_anchor_line(no_match) is None
    no_limit = _anchor(code="")
    assert AL.auction_struct_anchor_line(no_limit) is None


def test_anchor_line_position_before_base_rate():
    """行位置：ladder_line 之后、竞价封板基础率之前；缺席时整行不出。"""
    line = AL.auction_struct_anchor_line(_anchor(
        sealed_prev=True, structure_line="昨日（2026-12-03）结构：昨日封板",
        gene_line="涨停基因：涨停5次"))
    narr = AL.build_auction_leader_narrative(
        date="2026-12-04", prev_date="2026-12-03", leader_name="甲股",
        leader_code="600120", board="量子科技", push_line=None, bid_line=None,
        structure="昨日（2026-12-03）结构：昨日封板",
        ladder_line="昨日（2026-12-03）板块梯队形态：首板 3 家",
        struct_anchor_line=line,
        base_rate="竞价封板基础率：历史竞价龙头当日封板率 21.7%（143 样本，"
                  "窗 2026-11-13~2026-12-03）",
        evidence_block="【题材证据】\n题材语料未采集。")
    lines = narr.split("\n")
    assert lines.index("昨日（2026-12-03）板块梯队形态：首板 3 家") \
        < lines.index(line) < lines.index(
            "竞价封板基础率：历史竞价龙头当日封板率 21.7%（143 样本，"
            "窗 2026-11-13~2026-12-03）")
    # 锚档缺席 → 整行缺席，其余行序不变
    narr2 = AL.build_auction_leader_narrative(
        date="2026-12-04", prev_date="2026-12-03", leader_name="甲股",
        leader_code="600120", board="量子科技", push_line=None, bid_line=None,
        structure=None, ladder_line=None, struct_anchor_line=None,
        base_rate="竞价封板基础率：历史竞价龙头当日封板率 21.7%（143 样本，"
                  "窗 2026-11-13~2026-12-03）",
        evidence_block="【题材证据】\n题材语料未采集。")
    assert "结构锚档" not in narr2
    assert narr2.split("\n").index(
        "竞价封板基础率：历史竞价龙头当日封板率 21.7%（143 样本，"
        "窗 2026-11-13~2026-12-03）") >= 0


def test_sector_narrative_has_no_anchor_line():
    """板块叙事不出结构锚档行（个股档专有）。"""
    sec = AL.build_auction_sector_narrative(
        date="2026-12-04", prev_date="2026-12-03", market_line="涨停 53 家",
        board="量子科技", push_line=None, board_structure=None,
        bid_line=None, base_rate="竞价封板基础率：历史竞价龙头当日封板率 21.7%（10 样本，"
                                 "窗 2026-11-13~2026-12-03）",
        evidence_block="【题材证据】\n题材语料未采集。")
    assert "结构锚档" not in sec


# ── 封板五档审计纯函数（封板档序 0–4 对应结构锚档 L1–L5）────────────────────

def test_prev_not_sealed_flag():
    """prevNotSealed=昨日结构行在场且明示昨日未封板（封板题移档下调证据判读
    原料）：结构行缺席或昨日封板 → False（下调证据不成立）。"""
    a = _anchor(sealed_prev=False,
                structure_line="昨日（2026-12-03）结构：昨日未封板")
    assert a["prevNotSealed"] is True
    assert _anchor(sealed_prev=False, structure_line=None)["prevNotSealed"] is False
    assert _anchor(sealed_prev=True,
                   structure_line="昨日（2026-12-03）结构：昨日封板")["prevNotSealed"] is False
    assert _anchor(sealed_prev=None, structure_line=None)["prevNotSealed"] is False


def test_seal_anchor_gap_truth_table():
    """档位偏移=判答档序−锚档档序；判答不在五档（insufficient/缺位/旧代际键）
    或锚档非 L1–L5 → None。"""
    f = AL.seal_anchor_gap
    assert f("vlow_lt8", 1) == 0 and f("vhigh_ge65", 5) == 0
    assert f("low_8_15", 1) == 1 and f("vlow_lt8", 2) == -1
    assert f("mid_15_35", 3) == 0 and f("vhigh_ge65", 1) == 4
    assert f("insufficient", 3) is None
    assert f("high_ge65", 3) is None, "旧代际四档键不在封板五档"
    assert f("mid_15_35", None) is None and f(None, 3) is None
    assert f("mid_15_35", True) is None, "布尔不算档位"
    assert f("mid_15_35", 6) is None and f("mid_15_35", 0) is None


def test_seal_anchor_prohibition_truth_table():
    """禁令：锚档 L1/L2 判 high_35_65/vhigh_ge65，或锚档 L5 判 vlow_lt8/low_8_15
    → True；可判且未触禁令 → False；不可判 → None。"""
    f = AL.seal_anchor_prohibition
    assert f("high_35_65", 1) is True and f("vhigh_ge65", 2) is True
    assert f("vlow_lt8", 5) is True and f("low_8_15", 5) is True
    assert f("mid_15_35", 1) is False and f("high_35_65", 5) is False
    assert f("vlow_lt8", 1) is False and f("vhigh_ge65", 4) is False
    assert f("insufficient", 1) is None and f("mid_15_35", None) is None
    assert f("high_ge65", 3) is None, "旧代际键不可判"


def test_seal_move_supported_truth_table():
    """移档支撑：偏移 0 → None；|偏移|≥2 → False；偏移 +1 需 ≥2 条上调证据、
    偏移 −1 需 ≥2 条下调证据（facts 缺键/None 按不命中）。"""
    f = AL.seal_move_supported
    assert f("vlow_lt8", 1, {"ztBuyGe1Yi": True, "rankTopQ": True}) is None
    assert f("vhigh_ge65", 1, {"ztBuyGe1Yi": True, "rankTopQ": True}) is False
    # +1：两条上调证据齐 → True；只一条/全缺 → False
    assert f("low_8_15", 1, {"ztBuyGe1Yi": True, "rankTopQ": True}) is True
    assert f("low_8_15", 1, {"ztBuyGe1Yi": True, "rankTopQ": None}) is False
    assert f("low_8_15", 1, None) is False
    # −1：下调证据三条取二（含 prevNotSealed）→ True；不足 → False
    assert f("vlow_lt8", 2, {"ztBuyLt01Yi": True, "rankBottomQ": True,
                             "prevNotSealed": True}) is True
    assert f("vlow_lt8", 2, {"ztBuyLt01Yi": True, "rankBottomQ": False,
                             "prevNotSealed": True}) is True
    assert f("vlow_lt8", 2, {"ztBuyLt01Yi": True, "prevNotSealed": False}) is False
    # 偏移不可判 → None
    assert f("insufficient", 2, {}) is None
    assert f("mid_15_35", None, {"ztBuyGe1Yi": True}) is None


def test_shape_rule_mismatch_truth_table():
    """形态判答与程序两轴读数（facts.shapeRule）一致性：同属四格且不同 → True；
    相同 → False；任一 insufficient/缺位/旧代际键 → None。"""
    f = AL.shape_rule_mismatch
    assert f("steady_strong", {"shapeRule": "steady_strong"}) is False
    assert f("high_fade", {"shapeRule": "steady_strong"}) is True
    assert f("low_fade", {"shapeRule": "low_flat"}) is True
    assert f("low_flat", {"shapeRule": "low_flat"}) is False
    assert f("insufficient", {"shapeRule": "low_flat"}) is None
    assert f("steady_strong", {"shapeRule": "insufficient"}) is None
    assert f("steady_strong", None) is None
    assert f(None, {"shapeRule": "low_flat"}) is None
    assert f("spike_fade", {"shapeRule": "steady_strong"}) is None, "旧代际三档键不可判"
    assert f("weak_open", {"shapeRule": "weak_open"}) is None
