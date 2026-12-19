# -*- coding: utf-8 -*-
"""竞价龙头结构锚档合同测试：五级判档 + 封板三档刻度（低位 L1–L3 同档）+ 高位区
三轴（开盘位/承接/同板块跟风）真值 + 叙事行渲染（含 L4/L5 括注）与行序 +
seal 审计纯函数真值表。全离线零 jev 零网络。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.analysis.hotlist import auction_leader_ammo as AL


def _anchor(**over):
    """基准原料：主板码、撮合 +4.0%（低于 10% 限制一半）、在池、首帧 +4.5、
    试盘观测至撮合、无 T−1 活跃行、无微调证据读数与三轴载荷。"""
    kw = dict(code="600120", matched_pct=4.0, matched_src="mbl_terminal",
              first_pct=4.5, sealed_prev=None, structure_line=None,
              gene_line=None, popularity_rank_line=None, notice_count_line=None,
              trial_row={"start_time": "09:15:00", "end_time": "09:25:00"},
              zt_buy_amount=None, rank=None, rank_n=None,
              prev_close=None, sector_follow_n=None, sector_follow_state=None)
    kw.update(over)
    return AL.struct_anchor(**kw)


def _thin_row(**over):
    """承接薄原料：消耗率 60%（≥50%）且残余占流通 0.28%（<0.3%）。"""
    row = {"start_time": "09:15:00", "end_time": "09:25:00",
           "jj_amount": 6e6, "last_amount": 1e7, "amt0920": 1e7,
           "circulated_value": 5e8}
    row.update(over)
    return row


# ── 刻度表：封板三档（低位 L1–L3 同档）+ 上一代五档冻结 ─────────────────────

def test_scale_tables_three_band_and_frozen_five():
    assert AL.SEAL_BANDS_AUCTION_LEADER == ("low_lt15", "high_35_65", "vhigh_ge65")
    cur = AL.STRUCT_ANCHOR_LEVELS
    assert cur[5] == {"label": "L5", "name": "极高", "bandKey": "vhigh_ge65",
                      "rate": 0.824, "n": 17}
    assert cur[4] == {"label": "L4", "name": "高", "bandKey": "high_35_65",
                      "rate": 0.500, "n": 74}
    for lv in (1, 2, 3):
        assert cur[lv] == {"label": f"L{lv}", "name": "低", "bandKey": "low_lt15",
                           "rate": 0.072, "n": 346}, "低位 L1–L3 同属低档"
    frozen = AL.STRUCT_ANCHOR_LEVELS_VA10
    assert frozen[5]["rate"] == 0.789 and frozen[5]["n"] == 19
    assert frozen[4]["rate"] == 0.375 and frozen[4]["n"] == 8
    assert frozen[3]["bandKey"] == "mid_15_35" and frozen[2]["bandKey"] == "low_8_15" \
        and frozen[1]["bandKey"] == "vlow_lt8"
    assert {m["bandKey"] for m in frozen.values()} == {
        "vhigh_ge65", "high_35_65", "mid_15_35", "low_8_15", "vlow_lt8"}


# ── 规则表驱动：五级各至少 1 例 ─────────────────────────────────────────────

def test_rule_table_five_levels():
    a5 = _anchor(matched_pct=9.9, first_pct=9.95)
    assert (a5["level"], a5["levelLabel"], a5["levelName"], a5["bandKey"]) == \
        (5, "L5", "极高", "vhigh_ge65")
    assert (a5["rate"], a5["n"]) == (0.824, 17)
    assert a5["high"] is True and a5["faded"] is False
    assert a5["shapeRule"] == "steady_strong"
    assert a5["caps"] == [] and a5["sectorDemoted"] is False
    assert a5["openAtLimit"] is True and a5["openAtLimitSrc"] == "pct_threshold"

    a4 = _anchor(matched_pct=9.9, first_pct=13.0)
    assert (a4["level"], a4["levelLabel"], a4["bandKey"]) == (4, "L4", "high_35_65")
    assert a4["faded"] is True and a4["fadePp"] == 3.1
    assert a4["shapeRule"] == "high_fade"

    a3 = _anchor(sealed_prev=True, structure_line="昨日（2026-12-03）结构：昨日封板",
                 gene_line="涨停基因：涨停5次",
                 popularity_rank_line="热度排名：28/5575")
    assert (a3["level"], a3["bandKey"]) == (3, "low_lt15")
    assert a3["t1Active"] == 3 and a3["t1"]["sealedPrev"] and a3["t1"]["gene"]
    assert a3["inPool"] is True and a3["shapeRule"] == "low_flat"

    a2 = _anchor(gene_line="涨停基因：涨停5次", popularity_rank_line="热度排名：28/5575")
    assert (a2["level"], a2["bandKey"]) == (2, "low_lt15")
    assert a2["t1Active"] == 2 and a2["inPool"] is True

    a1 = _anchor(matched_src="tencent_open")
    assert (a1["level"], a1["bandKey"]) == (1, "low_lt15")
    assert a1["inPool"] is False and a1["t1Active"] == 0
    assert a1["shapeRule"] == "low_flat"


# ── 边界 ───────────────────────────────────────────────────────────────────

def test_boundary_exactly_half_limit():
    """撮合涨幅恰好=限制一半 → 主轴「不低于一半」（≥）；未到涨停判定线 → 高位区
    封顶 L4（开盘位轴 pct 兜底读 False）。"""
    a = _anchor(matched_pct=5.0)
    assert a["high"] is True and a["shapeRule"] == "steady_strong"
    assert a["level"] == 4 and a["caps"] == ["below_limit"]
    # 688/30 开头限制 20：9.99 < 10 → 低于一半 → 走 T−1/在池轴
    b = _anchor(code="300001", matched_pct=9.99)
    assert b["limitPct"] == 20 and b["high"] is False and b["level"] == 2
    # 北交所 4/8 开头限制 30：恰好一半 → 高位区，15 < 29.8 → 封顶 L4
    c = _anchor(code="430047", matched_pct=15.0)
    assert c["limitPct"] == 30 and c["high"] is True and c["level"] == 4 \
        and c["caps"] == ["below_limit"]


def test_boundary_exactly_three_pp_fade():
    """首帧→撮合差恰好 3.0 个百分点 → 回落（≥）；2.99 → 未回落（撮合 9.9 过涨停
    判定线，开盘位轴不封顶，基础档差异可见）。"""
    a = _anchor(matched_pct=9.9, first_pct=12.9)
    assert a["faded"] is True and a["fadePp"] == 3.0 and a["level"] == 4
    b = _anchor(matched_pct=9.9, first_pct=11.99)
    assert b["faded"] is False and b["fadePp"] == 2.09 and b["level"] == 5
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
    a = _anchor(matched_pct=9.9, first_pct=None)
    assert a["fadeKnown"] is False and a["faded"] is False and a["fadePp"] is None
    assert a["level"] == 5 and a["shapeRule"] == "steady_strong"
    ln = AL.auction_struct_anchor_line(a)
    assert "撮合位不低于限制一半、首帧缺席、撮合时竞价榜内" in ln
    assert ln.startswith("结构锚档：L5 极高（涨停价开盘）")


def test_matched_pct_absent_no_anchor():
    """撮合涨幅缺席 → 无锚档 + shapeRule insufficient；不回退、不补 0；不判档。"""
    a = _anchor(matched_pct=None)
    assert a["anchorState"] == "no_matched_pct"
    assert a["level"] is None and a["shapeRule"] == "insufficient"
    assert a["matchPct"] is None and a["high"] is None
    assert a["caps"] == [] and a["sectorDemoted"] is False
    assert a["openAtLimit"] is None and a["openAtLimitSrc"] is None
    assert AL.auction_struct_anchor_line(a) is None


def test_limit_unavailable():
    """代码段判不出限制（非 6 位数字码）→ anchorState=no_limit，不判档。"""
    a = _anchor(code="")
    assert a["anchorState"] == "no_limit" and a["limitPct"] is None
    assert a["level"] is None and a["shapeRule"] == "insufficient"
    assert a["matchPct"] == 4.0, "撮合涨幅在场原样保留（缺席只在锚档级）"
    assert a["caps"] == [] and a["sectorDemoted"] is False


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


# ── 高位区四轴：开盘位 / 承接 / 同板块跟风 / 封单稳定性 ──────────────────────────────────

def test_high_region_below_limit_cap():
    """未到涨停价开盘（开盘位轴 False）→ 高位区封顶 L4，caps 留痕；承接/跟风
    未知不叠加触发。"""
    a = _anchor(matched_pct=9.0, first_pct=9.5)
    assert a["high"] is True and a["faded"] is False
    assert (a["openAtLimit"], a["openAtLimitSrc"]) == (False, "pct_threshold")
    assert (a["level"], a["caps"], a["sectorDemoted"]) == (4, ["below_limit"], False)
    # 回落基础档本就是 L4：封顶后档位不变、caps 仍留痕
    b = _anchor(matched_pct=9.0, first_pct=12.5)
    assert b["level"] == 4 and b["caps"] == ["below_limit"]


def test_high_region_absorb_thin_cap():
    """承接薄（消耗率 ≥50% 或残余占流通 <0.3%）→ 高位区封顶 L4；开盘位 True 时不
    叠加 below_limit。"""
    a = _anchor(matched_pct=9.9, first_pct=9.95, trial_row=_thin_row())
    assert a["absorbThin"] is True and a["consumePct"] == 60.0
    assert (a["level"], a["caps"]) == (4, ["absorb_thin"])
    assert a["openAtLimit"] is True and a["openAtLimitSrc"] == "pct_threshold"
    # 双轴齐触：caps 按判据顺序留痕
    b = _anchor(matched_pct=9.0, first_pct=9.5, trial_row=_thin_row())
    assert b["level"] == 4 and b["caps"] == ["below_limit", "absorb_thin"]


def test_high_region_queue_rebuilt_cap():
    """封单不稳（09:20 后队列重建 ≥3 倍）→ 高位区封顶 L4；承接厚亦不豁免；
    重建 <3 倍（low/mid）与不可判（离池行下界）不触发。"""
    def _row(amt0920, **over):
        row = {"start_time": "09:15:00", "end_time": "09:25:00",
               "jj_amount": 1e6, "last_amount": 1e7, "amt0920": amt0920,
               "circulated_value": 5e8}
        row.update(over)
        return row
    a = _anchor(matched_pct=9.9, first_pct=9.95, trial_row=_row(2e6))
    assert (a["queueRebuildX"], a["breakRiskLevel"], a["absorbThin"]) == (5.0, "high", False)
    assert (a["level"], a["caps"], a["sectorDemoted"]) == (4, ["queue_rebuilt"], False)
    mid = _anchor(matched_pct=9.9, first_pct=9.95, trial_row=_row(5e6))
    assert (mid["breakRiskLevel"], mid["level"], mid["caps"]) == ("mid", 5, [])
    low = _anchor(matched_pct=9.9, first_pct=9.95, trial_row=_row(1e7))
    assert (low["breakRiskLevel"], low["level"]) == ("low", 5)
    # 离池行：重建倍数只是下界，未达 high 线不可判 → 不触发
    stale = _anchor(matched_pct=9.9, first_pct=9.95,
                    trial_row=_row(4e6, end_time="09:21:26"))
    assert (stale["breakRiskLevel"], stale["level"], stale["caps"]) == (None, 5, [])
    # 离池行达到 high 线仍可判 → 触发
    stale_hi = _anchor(matched_pct=9.9, first_pct=9.95,
                       trial_row=_row(2e6, end_time="09:21:26"))
    assert (stale_hi["breakRiskLevel"], stale_hi["level"]) == ("high", 4)
    # 三封顶叠加：caps 按判据顺序留痕
    both = _anchor(matched_pct=9.0, first_pct=9.5, trial_row=_thin_row(amt0920=2e6))
    assert both["level"] == 4 and both["caps"] == ["below_limit", "absorb_thin", "queue_rebuilt"]
    # 回落基础档本就是 L4：封顶后档位不变、caps 仍留痕
    fade = _anchor(matched_pct=9.9, first_pct=13.0, trial_row=_row(2e6))
    assert fade["level"] == 4 and fade["caps"] == ["queue_rebuilt"]


def test_high_region_sector_follow_demotion():
    """同板块跟风 0 只 → L5 降 L4（sectorDemoted 单独旗，非封顶、caps 不留痕）；
    no_board/missing 不触发（不可判不伪装 0 只）；state 缺省且家数为 int 亦可数。"""
    thick = {"start_time": "09:15:00", "end_time": "09:25:00",
             "jj_amount": 2e6, "last_amount": 1e7, "circulated_value": 5e8}
    base = dict(matched_pct=9.9, first_pct=9.95, trial_row=thick)
    d = _anchor(**base, sector_follow_n=0, sector_follow_state="counted")
    assert (d["level"], d["caps"], d["sectorDemoted"]) == (4, [], True)
    assert d["sectorFollowN"] == 0 and d["sectorFollowState"] == "counted"
    assert _anchor(**base, sector_follow_n=1,
                   sector_follow_state="counted")["level"] == 5
    assert _anchor(**base, sector_follow_n=None,
                   sector_follow_state="no_board")["level"] == 5
    n = _anchor(**base, sector_follow_n=None,
                sector_follow_state="no_board")
    assert n["sectorFollowN"] is None and n["sectorFollowState"] == "no_board"
    m = _anchor(**base, sector_follow_n=None, sector_follow_state="missing")
    assert m["level"] == 5 and m["sectorFollowN"] is None
    # state 缺省 + 整数家数 → 视同可数（历史调用方兼容）
    imp = _anchor(**base, sector_follow_n=0)
    assert imp["level"] == 4 and imp["sectorDemoted"] is True
    # 布尔家数不是可数形状
    bl = _anchor(**base, sector_follow_n=True)
    assert bl["level"] == 5 and bl["sectorFollowN"] is None
    # 先被 below_limit 封 4 → 板块降档不再触发
    c = _anchor(matched_pct=9.0, first_pct=9.5, trial_row=thick,
                sector_follow_n=0, sector_follow_state="counted")
    assert c["level"] == 4 and c["sectorDemoted"] is False


def test_low_region_immune_to_new_axes():
    """低位区（L1–L3）判档不受三轴影响：开盘位 False/承接薄/跟风 0 只均不改档、
    不留 caps。"""
    a = _anchor(gene_line="涨停基因：涨停5次", popularity_rank_line="热度排名：28/5575",
                prev_close=10.05, sector_follow_n=0, sector_follow_state="counted",
                trial_row=_thin_row())
    assert a["level"] == 2 and a["bandKey"] == "low_lt15"
    assert a["caps"] == [] and a["sectorDemoted"] is False
    assert a["openAtLimit"] is False and a["absorbThin"] is True


def test_struct_anchor_derived_open_position():
    """开盘位原料=试盘行 p0925 + 前收；开盘价与撮合涨幅同场时反推前收优先
    （price_derived）。"""
    row = {"end_time": "09:25:00", "p0925": 11.06}
    a = _anchor(matched_pct=10.05, first_pct=10.1, trial_row=row, prev_close=10.05)
    assert (a["openAtLimit"], a["openAtLimitSrc"]) == (True, "price_derived")
    assert a["level"] == 5 and a["caps"] == []


def test_struct_anchor_no_trial_row_new_keys_none():
    """无试盘行：承接类新键全 None（不补 0）；开盘位退撮合涨幅判定线兜底
    （只依撮合涨幅可判，不依赖试盘行）。"""
    a = _anchor(trial_row=None)
    for k in ("consumePct", "residualQueue", "residualFloatPct", "queueStale",
              "queueRebuildX", "absorbThin", "breakRiskLevel", "sectorFollowN",
              "sectorFollowState"):
        assert a[k] is None, k
    assert (a["openAtLimit"], a["openAtLimitSrc"]) == (False, "pct_threshold")
    assert a["level"] == 2 and a["caps"] == [], "低位区不受开盘位轴影响"
    b = _anchor(trial_row=None, matched_pct=9.9, first_pct=9.95)
    assert (b["openAtLimit"], b["openAtLimitSrc"]) == (True, "pct_threshold")
    assert b["level"] == 5 and b["caps"] == []


def test_struct_anchor_non_ok_state_no_level():
    """anchorState 非 ok：不判档（level=None、caps=[]、sectorDemoted=False）；
    试盘行在场时承接读数仍透传（只判档停，读数不停）。"""
    a = _anchor(matched_pct=None,
                trial_row=_thin_row(), sector_follow_n=0,
                sector_follow_state="counted")
    assert a["anchorState"] == "no_matched_pct"
    assert (a["level"], a["caps"], a["sectorDemoted"]) == (None, [], False)
    assert a["consumePct"] == 60.0 and a["absorbThin"] is True


def test_struct_anchor_new_keys_complete():
    """判档载荷新键齐全（生产消费面固定）。"""
    keys = set(_anchor())
    assert {"openAtLimit", "openAtLimitSrc", "consumePct", "residualQueue",
            "residualFloatPct", "queueStale", "queueRebuildX", "absorbThin",
            "breakRiskLevel", "sectorFollowN", "sectorFollowState", "caps",
            "sectorDemoted", "sectorBreadth"} <= keys


def test_struct_anchor_sector_breadth_passthrough_no_anchor_effect():
    """sectorBreadth 原样透传（非 dict → None）；宽度披露不影响判档结果。"""
    base = dict(code="600000", matched_pct=10.05, matched_src="mbl_terminal",
                first_pct=10.0, trial_row=None)
    a = AL.struct_anchor(**base)
    sb = {"poolN": 61, "nearN": 0, "strongN": 8, "amtRank": 3}
    b = AL.struct_anchor(**base, sector_breadth=sb)
    assert b["sectorBreadth"] == sb
    assert {k: v for k, v in a.items() if k != "sectorBreadth"} == \
        {k: v for k, v in b.items() if k != "sectorBreadth"}
    assert AL.struct_anchor(**base, sector_breadth="bad")["sectorBreadth"] is None


# ── 叙事行 ─────────────────────────────────────────────────────────────────

def test_anchor_line_five_renderings():
    l5 = AL.auction_struct_anchor_line(_anchor(matched_pct=9.9, first_pct=9.95))
    assert l5 == ("结构锚档：L5 极高（涨停价开盘）；撮合位不低于限制一半、"
                  "首帧→撮合回落未达 3 个百分点、撮合时竞价榜内、昨日活跃 0/4；"
                  "同档历史当日封板率 82.4%（17 样本）")
    l4 = AL.auction_struct_anchor_line(_anchor(
        matched_pct=9.0, first_pct=12.5, matched_src="tencent_open",
        gene_line="涨停基因：涨停5次", popularity_rank_line="热度排名：28/5575",
        notice_count_line="公告计数：公告 1/研报 0"))
    assert l4 == ("结构锚档：L4 高（未到涨停价开盘）；撮合位不低于限制一半、"
                  "首帧→撮合回落达 3 个百分点、撮合时竞价榜外、昨日活跃 3/4；"
                  "同档历史当日封板率 50.0%（74 样本）")
    l3 = AL.auction_struct_anchor_line(_anchor(
        sealed_prev=True, structure_line="昨日（2026-12-03）结构：昨日封板",
        gene_line="涨停基因：涨停5次", popularity_rank_line="热度排名：28/5575"))
    assert l3 == ("结构锚档：L3 低；撮合位低于限制一半、首帧→撮合回落未达 3 个百分点、"
                  "撮合时竞价榜内、昨日活跃 3/4；同档历史当日封板率 7.2%（346 样本）")
    l2 = AL.auction_struct_anchor_line(_anchor(
        gene_line="涨停基因：涨停5次", popularity_rank_line="热度排名：28/5575"))
    assert l2 == ("结构锚档：L2 低；撮合位低于限制一半、首帧→撮合回落未达 3 个百分点、"
                  "撮合时竞价榜内、昨日活跃 2/4；同档历史当日封板率 7.2%（346 样本）")
    l1 = AL.auction_struct_anchor_line(_anchor(matched_src="tencent_open"))
    assert l1 == ("结构锚档：L1 低；撮合位低于限制一半、首帧→撮合回落未达 3 个百分点、"
                  "撮合时竞价榜外、昨日活跃 0/4；同档历史当日封板率 7.2%（346 样本）")
    # 在池轴=竞价榜内外（MBL 竞价榜成员），不得写成试盘池——试盘池存续是另一轴，
    # 写成试盘池会与试盘行「撮合前离开试盘池」同篇互斥
    for txt in (l5, l4, l3, l2, l1):
        assert "试盘池" not in txt
    # 不写回落具体数字、不写涨停委买额/板内排位（数字在竞价过程事实行与竞价行）
    for txt in (l5, l4, l3, l2, l1):
        assert "个百分点" in txt and "涨停委买额" not in txt and "板内第" not in txt
    # 低位区（L1–L3）行头不带括注
    for txt in (l3, l2, l1):
        assert "（" not in txt.split("；")[0]


def _anchor_dict(**over):
    d = {"anchorState": "ok", "level": 4, "high": True, "faded": True,
         "fadeKnown": True, "inPool": True, "t1Active": 2}
    d.update(over)
    return d


def test_anchor_line_bracket_forms():
    """高位区（L4/L5）行头括注只列可判项：开盘位/承接厚薄/同板块跟风；missing
    不列；全不可判不加括注；低位区无括注。"""
    ln = AL.auction_struct_anchor_line(_anchor_dict(
        openAtLimit=False, absorbThin=True,
        sectorFollowState="counted", sectorFollowN=0))
    assert ln.startswith("结构锚档：L4 高（未到涨停价开盘、承接薄、同板块跟风 0 只）；")
    ln = AL.auction_struct_anchor_line(_anchor_dict(
        level=5, openAtLimit=True, absorbThin=False,
        sectorFollowState="no_board", sectorFollowN=None))
    assert ln.startswith("结构锚档：L5 极高（涨停价开盘、承接厚、无板块归属）；")
    ln = AL.auction_struct_anchor_line(_anchor_dict(
        openAtLimit=False, absorbThin=None,
        sectorFollowState="missing", sectorFollowN=None))
    assert ln.startswith("结构锚档：L4 高（未到涨停价开盘）；")
    ln = AL.auction_struct_anchor_line(_anchor_dict())
    assert ln.startswith("结构锚档：L4 高；"), "四轴全不可判 → 无括注"
    ln = AL.auction_struct_anchor_line(_anchor_dict(
        level=5, openAtLimit=True, absorbThin=False, breakRiskLevel="high"))
    assert ln.startswith("结构锚档：L5 极高（涨停价开盘、承接厚、封单不稳）；")
    assert "封单不稳" not in AL.auction_struct_anchor_line(
        _anchor_dict(breakRiskLevel="mid"))
    ln = AL.auction_struct_anchor_line(_anchor_dict(
        level=1, openAtLimit=False, absorbThin=True,
        sectorFollowState="counted", sectorFollowN=0))
    assert ln.startswith("结构锚档：L1 低；"), "低位区不加括注"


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


# ── 封板三档审计纯函数（封板档序 0–2 = low_lt15/high_35_65/vhigh_ge65）──────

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
    """档位偏移=判答档序−锚档档序（封板三档自低至高档序 0–2，锚档档序按同档
    bandKey 取）：判答不在三档（insufficient/缺位/其他代际键）或锚档非 L1–L5
    → None。"""
    f = AL.seal_anchor_gap
    assert f("low_lt15", 1) == 0 and f("vhigh_ge65", 5) == 0
    assert f("high_35_65", 1) == 1 and f("low_lt15", 4) == -1
    assert f("high_35_65", 3) == 1 and f("high_35_65", 5) == -1
    assert f("vhigh_ge65", 4) == 1 and f("low_lt15", 5) == -2
    assert f("vhigh_ge65", 1) == 2, "±2 = 禁令格（L1→vhigh / L5→low）"
    assert f("insufficient", 3) is None
    assert f("mid_15_35", 3) is None, "其他代际五档键不在封板三档"
    assert f("mid_15_35", None) is None and f(None, 3) is None
    assert f("mid_15_35", True) is None, "布尔不算档位"
    assert f("mid_15_35", 6) is None and f("mid_15_35", 0) is None


def test_seal_anchor_prohibition_truth_table():
    """禁令：锚档 L1/L2/L3 判 vhigh_ge65，或锚档 L5 判 low_lt15 → True；
    可判且未触禁令 → False；不可判 → None。"""
    f = AL.seal_anchor_prohibition
    assert f("vhigh_ge65", 1) is True and f("vhigh_ge65", 2) is True \
        and f("vhigh_ge65", 3) is True
    assert f("low_lt15", 5) is True
    assert f("high_35_65", 1) is False and f("low_lt15", 1) is False
    assert f("vhigh_ge65", 4) is False and f("high_35_65", 5) is False
    assert f("low_lt15", 3) is False and f("high_35_65", 4) is False
    assert f("low_lt15", 2) is False and f("vhigh_ge65", 5) is False
    assert f("insufficient", 1) is None and f("mid_15_35", 3) is None
    assert f("vhigh_ge65", None) is None and f(None, 5) is None


def test_seal_move_supported_truth_table():
    """移档支撑：偏移 0 → None；|偏移|≥2 → False（违反只移一档，含禁令格）；
    偏移 +1 需 ≥2 条上调证据、偏移 −1 需 ≥2 条下调证据（facts 缺键/None 按不命中）。"""
    f = AL.seal_move_supported
    up2 = {"ztBuyGe1Yi": True, "rankTopQ": True}
    assert f("low_lt15", 1, up2) is None
    # +1：两条上调证据齐 → True；只一条/全缺 → False
    assert f("high_35_65", 1, up2) is True
    assert f("high_35_65", 1, {"ztBuyGe1Yi": True, "rankTopQ": None}) is False
    assert f("high_35_65", 1, None) is False
    assert f("high_35_65", 3, up2) is True, "L3→L4（低→高）"
    assert f("vhigh_ge65", 4, up2) is True, "L4→L5"
    # −1：下调证据三条取二（含 prevNotSealed）→ True；不足 → False
    assert f("low_lt15", 4, {"ztBuyLt01Yi": True, "rankBottomQ": True,
                             "prevNotSealed": True}) is True
    assert f("low_lt15", 4, {"ztBuyLt01Yi": True, "prevNotSealed": True,
                             "rankBottomQ": False}) is True
    assert f("low_lt15", 4, {"ztBuyLt01Yi": True}) is False
    assert f("high_35_65", 5, {"ztBuyLt01Yi": True, "rankBottomQ": True}) is True
    # |偏移|=2：禁令格一律 False
    assert f("vhigh_ge65", 1, up2) is False and f("low_lt15", 5, up2) is False
    # 偏移不可判 → None
    assert f("insufficient", 2, {}) is None
    assert f("high_35_65", None, up2) is None


def test_shape_rule_mismatch_truth_table():
    """形态判答与程序两轴读数（facts.shapeRule）一致性：同属四格且不同 → True；
    相同 → False；任一 insufficient/缺位/旧代际键 → None（不可判）。"""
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


def test_high_region_sector_follow_ratio_axis():
    """跟风轴占池比例语义：ratio < 阈值判无有效跟风（L5 降 L4），
    ratio 达阈值不降；比例缺席回落绝对家数口径（follow_n==0 降档）。"""
    thick = {"start_time": "09:15:00", "end_time": "09:25:00",
             "jj_amount": 2e6, "last_amount": 1e7, "circulated_value": 5e8}
    base = dict(matched_pct=9.9, first_pct=9.95, trial_row=thick)
    # 池 10 只可数、1 只跟风 → ratio 0.1 < 0.2 → 降档
    d = _anchor(**base, sector_follow_n=1, sector_follow_state="counted",
                sector_follow_ratio=0.1)
    assert d["level"] == 4 and d["sectorDemoted"] is True
    assert d["sectorFollowRatio"] == 0.1
    # 池 10 只、3 只跟风 → ratio 0.3 达阈值 → 不降（绝对家数口径下 1 只即不降，
    # 比例口径要求跟风成势）
    d = _anchor(**base, sector_follow_n=3, sector_follow_state="counted",
                sector_follow_ratio=0.3)
    assert d["level"] == 5 and d["sectorDemoted"] is False
    # follow_n=0、ratio 0.0 → 降档
    d = _anchor(**base, sector_follow_n=0, sector_follow_state="counted",
                sector_follow_ratio=0.0)
    assert d["level"] == 4 and d["sectorDemoted"] is True
    # 比例缺席 → 回落绝对家数口径：follow_n=0 降档（历史行为兼容）
    d = _anchor(**base, sector_follow_n=0, sector_follow_state="counted")
    assert d["level"] == 4 and d["sectorDemoted"] is True
    # 比例缺席 + follow_n=None（不可判）→ 不触发
    d = _anchor(**base, sector_follow_n=None, sector_follow_state="missing")
    assert d["level"] == 5 and d["sectorDemoted"] is False
    # 比例在判时绝对家数为 0 不再单独触发（单一语义源=比例）
    d = _anchor(**base, sector_follow_n=0, sector_follow_state="counted",
                sector_follow_ratio=0.5)
    assert d["level"] == 5 and d["sectorDemoted"] is False
