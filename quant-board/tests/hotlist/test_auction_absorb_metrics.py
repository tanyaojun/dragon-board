# -*- coding: utf-8 -*-
"""竞价承接/开盘位/同板跟风/重估判档四纯函数合同测试：阈值边界 + 缺席纪律
（缺=None 不补 0）+ 涨停价取整锚 + 多板归属去重 + 候选判档真值表。
全离线零 jev 零网络零库。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.analysis.hotlist import auction_leader_ammo as AL


# ── absorb_metrics ──────────────────────────────────────────────────────────

def _row(**over):
    kw = dict(jj_amount=2_000_000.0, last_amount=10_000_000.0, amt0920=10_000_000.0,
              max_amount=12_000_000.0, circulated_value=500_000_000.0,
              end_time="09:25:00")
    kw.update(over)
    return kw


def test_absorb_strong_fresh_row():
    m = AL.absorb_metrics(_row())
    assert m["queue_stale"] is False
    assert m["consume_pct"] == 20.0
    assert m["residual_queue"] == 8_000_000.0
    assert m["residual_float_pct"] == 1.6
    assert m["queue_rebuild_x"] == 1.0
    assert m["absorb_thin"] is False
    assert m["break_risk_level"] == "low"


def test_absorb_consume_boundary():
    """消耗恰好 50% 触薄（≥）。"""
    m = AL.absorb_metrics(_row(jj_amount=5_000_000.0))
    assert m["consume_pct"] == 50.0 and m["absorb_thin"] is True
    m2 = AL.absorb_metrics(_row(jj_amount=4_999_999.0))
    assert m2["absorb_thin"] is False


def test_absorb_residual_boundary():
    """残余占流通恰好 0.3% 不触薄（<）；低于触薄；单轴触发即可判薄。"""
    m = AL.absorb_metrics(_row(jj_amount=4_000_000.0, circulated_value=2_000_000_000.0))
    assert m["consume_pct"] == 40.0 and m["residual_float_pct"] == 0.3
    assert m["absorb_thin"] is False
    m2 = AL.absorb_metrics(_row(jj_amount=4_000_000.0, circulated_value=2_000_000_001.0))
    assert m2["residual_float_pct"] < 0.3 and m2["absorb_thin"] is True
    # 消耗可算而流通缺 → 残余百分比缺，消耗 20% 不触薄；消耗 60% 单轴触薄
    m3 = AL.absorb_metrics(_row(circulated_value=None))
    assert m3["residual_queue"] == 8_000_000.0 and m3["residual_float_pct"] is None
    assert m3["absorb_thin"] is False
    m4 = AL.absorb_metrics(_row(jj_amount=6_000_000.0, circulated_value=None))
    assert m4["absorb_thin"] is True


def test_absorb_all_missing_thin_none():
    """双读数皆不可算 → absorb_thin=None（不伪装厚/薄）。"""
    m = AL.absorb_metrics(_row(jj_amount=None))
    assert m["consume_pct"] is None and m["residual_queue"] is None
    assert m["residual_float_pct"] is None and m["absorb_thin"] is None
    m2 = AL.absorb_metrics(None)
    assert m2["absorb_thin"] is None and m2["queue_stale"] is None


def test_absorb_zero_and_bool_inputs():
    """布尔同缺；委买额 ≤0 按缺席（试盘侧 0=缺席）；amt0920 合法 0 → None 不做 inf。"""
    m = AL.absorb_metrics(_row(jj_amount=True, last_amount=False, circulated_value=True))
    assert m["consume_pct"] is None and m["residual_queue"] is None
    assert m["residual_float_pct"] is None and m["absorb_thin"] is None
    m2 = AL.absorb_metrics(_row(last_amount=0))
    assert m2["consume_pct"] is None and m2["residual_queue"] is None
    assert m2["queue_rebuild_x"] is None
    m3 = AL.absorb_metrics(_row(amt0920=0))
    assert m3["queue_rebuild_x"] is None and m3["break_risk_level"] is None
    m4 = AL.absorb_metrics(_row(amt0920=None))
    assert m4["queue_rebuild_x"] is None


def test_break_risk_boundaries():
    """重建倍数恰好 1.25 → mid、恰好 3.0 → high（≥）。"""
    assert AL.absorb_metrics(_row(amt0920=8_000_000.0))["break_risk_level"] == "mid"
    assert AL.absorb_metrics(_row(amt0920=10_000_000.0 / 3.0))["break_risk_level"] == "high"
    assert AL.absorb_metrics(_row(amt0920=20_000_000.0))["break_risk_level"] == "low"


def test_break_risk_stale_lower_bound():
    """离池行倍数=下界：仅 high 可判，<3 不可判。"""
    m = AL.absorb_metrics(_row(end_time="09:21:30", amt0920=8_000_000.0))
    assert m["queue_stale"] is True and m["queue_rebuild_x"] == 1.25
    assert m["break_risk_level"] is None
    m2 = AL.absorb_metrics(_row(end_time="092130", amt0920=2_500_000.0))
    assert m2["queue_stale"] is True and m2["break_risk_level"] == "high"
    m3 = AL.absorb_metrics(_row(end_time="09:24"))
    assert m3["queue_stale"] is True
    m4 = AL.absorb_metrics(_row(end_time=None))
    assert m4["queue_stale"] is None
    m5 = AL.absorb_metrics(_row(end_time="早上"))
    assert m5["queue_stale"] is None


# ── open_at_limit ───────────────────────────────────────────────────────────

def test_open_at_limit_price_basis_rounding():
    """仅前收+开盘价（撮合涨幅缺席）→ price_basis；10.05×1.1=11.055：Decimal
    四舍五入到分=11.06（内置银行家舍入低 1 分即误判）。"""
    assert AL.open_at_limit("600120", 11.06, None, prev_close=10.05) == (True, "price_basis")
    assert AL.open_at_limit("600120", 11.05, None, prev_close=10.05) == (False, "price_basis")
    # 15.53×1.1=17.083→17.08：开盘 17.08 恰封；17.02 未到
    assert AL.open_at_limit("600120", 17.08, None, prev_close=15.53) == (True, "price_basis")
    assert AL.open_at_limit("600120", 17.02, None, prev_close=15.53) == (False, "price_basis")


def test_open_at_limit_price_derived():
    """开盘价+撮合涨幅在场 → 反推前收后按交易所涨停价同判（取整到分）。"""
    pct = round((11.06 / 10.05 - 1) * 100, 2)
    assert pct == 10.05
    assert AL.open_at_limit("600120", 11.06, pct) == (True, "price_derived")
    assert AL.open_at_limit("600120", 11.05, 9.55) == (False, "price_derived")


def test_open_at_limit_derived_precedence_over_basis():
    """来源优先级 derived → basis → threshold：开盘价+撮合涨幅与前收同时在场且
    结论相左时 derived 胜——反推前收与撮合涨幅同源自洽，外部昨收在除权日不是
    交易所涨停价基准，只作兜底。"""
    # derived：11.05/1.1014→10.03 → 涨停价 11.03 → True；basis：昨收 10.05 涨停价 11.06 → False
    assert AL.open_at_limit("600120", 11.05, 10.14, prev_close=10.05) == (True, "price_derived")
    # derived：11.06/1.01→10.95 → 涨停价 12.05 → False；basis：昨收 9.00 涨停价 9.90 → True
    assert AL.open_at_limit("600120", 11.06, 1.0, prev_close=9.00) == (False, "price_derived")
    # 两源结论一致时同为 derived 判
    assert AL.open_at_limit("600120", 17.08, 10.05, prev_close=15.53)[0] is True
    assert AL.open_at_limit("600120", 17.02, 9.62, prev_close=15.53)[0] is False


def test_open_at_limit_pct_threshold_fallback():
    """仅撮合涨幅在场 → 涨停判定线兜底（主板 9.8 含容差）。"""
    assert AL.open_at_limit("600120", None, 9.9) == (True, "pct_threshold")
    assert AL.open_at_limit("600120", None, 9.62) == (False, "pct_threshold")
    assert AL.open_at_limit("600120", None, None) == (None, None)
    assert AL.open_at_limit("600120", 11.0, None) == (None, None)


def test_open_at_limit_20cm_board():
    """创业板限制 20：10% 开盘未到涨停价。"""
    assert AL.open_at_limit("300001", None, 10.0) == (False, "pct_threshold")
    assert AL.open_at_limit("300001", None, 19.9) == (True, "pct_threshold")


# ── sector_follow_count ─────────────────────────────────────────────────────

def _boards():
    return {"600001": ["机器人", "减速器"], "600002": ["机器人", "减速器"],
            "600003": ["机器人"], "600004": ["减速器"], "600005": ["其他"],
            "600006": ["机器人"], "600007": ["机器人"], "600008": ["机器人"]}


def test_sector_follow_multi_membership_once():
    """一股计一次：600002 双板共属只计一次；涨幅降序；同分按代码升序。"""
    pcts = {"600002": 5.0, "600003": 5.2, "600004": 5.1, "600005": 9.0,
            "600006": None, "600007": 4.99, "600008": 5.0}
    r = AL.sector_follow_count("600001", _boards(), pcts, lambda c: 5.0)
    assert r["follow_n"] == 4
    assert r["follow"] == [("600003", 5.2), ("600004", 5.1),
                           ("600002", 5.0), ("600008", 5.0)]


def test_sector_follow_exclusions():
    """涨幅 None / 低于限制一半 / 无共属板 / 龙头自身 均不计。"""
    pcts = {"600002": 4.9, "600005": 9.0, "600001": 9.9, "600003": 5.0}
    r = AL.sector_follow_count("600001", _boards(), pcts, lambda c: 5.0)
    assert r["follow_n"] == 1 and r["follow"] == [("600003", 5.0)]
    # 阈值不可判（limit_half_of 返回 None）→ 该股不进可数池；池空 = 占池比例
    # 不可判 → missing（不伪装 counted 真 0）
    r2 = AL.sector_follow_count("600001", _boards(), {"600002": 9.9}, lambda c: None)
    assert r2["follow_n"] is None and r2["follow"] == [] and r2["state"] == "missing"


def test_sector_follow_unresolved_leader():
    """龙头无板块归属 → follow_n=None、state="no_board"（不可判不伪装 0）。"""
    r = AL.sector_follow_count("600001", {"600002": ["机器人"]}, {"600002": 9.0},
                               lambda c: 5.0)
    assert r["follow_n"] is None and r["follow"] == [] and r["state"] == "no_board"
    r2 = AL.sector_follow_count("600001", {"600001": []}, {}, lambda c: 5.0)
    assert r2["follow_n"] is None and r2["state"] == "no_board"


def test_sector_follow_states():
    """三态：no_board（龙头无归属）/ missing（有板块但当日无可数撮合涨幅）/
    counted（follow_n 为 int，可为 0）。"""
    boards = {"600001": ["机器人"], "600002": ["机器人"]}
    r = AL.sector_follow_count("600001", boards, {"600002": 5.0}, lambda c: 5.0)
    assert r["state"] == "counted" and r["follow_n"] == 1
    r0 = AL.sector_follow_count("600001", boards, {"600002": 4.9}, lambda c: 5.0)
    assert r0["state"] == "counted" and r0["follow_n"] == 0
    rm = AL.sector_follow_count("600001", boards, {}, lambda c: 5.0)
    assert rm["state"] == "missing" and rm["follow_n"] is None
    rm2 = AL.sector_follow_count("600001", boards, {"600002": None}, lambda c: 5.0)
    assert rm2["state"] == "missing" and rm2["follow_n"] is None


def test_sector_follow_leader_only_pct_is_missing():
    """仅龙头自身涨幅在场、板内其他成员全缺 → missing（不以 0 伪装）。"""
    boards = {"600001": ["机器人"], "600002": ["机器人"]}
    r = AL.sector_follow_count("600001", boards, {"600001": 9.9}, lambda c: 5.0)
    assert r["state"] == "missing" and r["follow_n"] is None and r["follow"] == []


# ── reanchor_level ──────────────────────────────────────────────────────────

def _rea(**over):
    kw = dict(high=None, faded=None, in_pool=None, t1_active=0,
              open_at_limit=None, absorb_thin=None, sector_follow_n=None,
              use_sector=True)
    kw.update(over)
    return AL.reanchor_level(**kw)


def test_reanchor_low_region_parity_vA10():
    """低位区与 vA10（struct_anchor）逐字同规；新轴不参与低位判档。"""
    assert _rea(high=False, in_pool=True, t1_active=3)["level"] == 3
    assert _rea(high=False, in_pool=True, t1_active=2)["level"] == 2
    assert _rea(high=False, in_pool=False, t1_active=3)["level"] == 2
    assert _rea(high=False, in_pool=False, t1_active=2)["level"] == 1
    assert _rea(high=False, in_pool=None, t1_active=3)["level"] is None
    r = _rea(high=False, in_pool=True, t1_active=2, open_at_limit=False,
             absorb_thin=True, sector_follow_n=0)
    assert r == {"level": 2, "caps": [], "sector_demoted": False}
    # 活跃项非整数 → 不可比 → None
    assert _rea(high=False, in_pool=False, t1_active=None)["level"] is None


def test_reanchor_high_region_baseline():
    assert _rea(high=True, faded=False) == {"level": 5, "caps": [], "sector_demoted": False}
    assert _rea(high=True, faded=True) == {"level": 4, "caps": [], "sector_demoted": False}


def test_reanchor_caps():
    """封顶轴：未知（None）不触发；已 4 不再降；caps 按判据顺序记录。"""
    r = _rea(high=True, faded=False, open_at_limit=False)
    assert r["level"] == 4 and r["caps"] == ["below_limit"] and not r["sector_demoted"]
    r2 = _rea(high=True, faded=False, absorb_thin=True)
    assert r2["level"] == 4 and r2["caps"] == ["absorb_thin"]
    r3 = _rea(high=True, faded=False, open_at_limit=False, absorb_thin=True)
    assert r3["level"] == 4 and r3["caps"] == ["below_limit", "absorb_thin"]
    r4 = _rea(high=True, faded=True, open_at_limit=False)
    assert r4["level"] == 4 and r4["caps"] == ["below_limit"]
    assert _rea(high=True, faded=False, open_at_limit=True, absorb_thin=False)["level"] == 5
    # 封单不稳封顶：仅 "high" 触发；"mid"/"low"/None（不可判）不触发
    r5 = _rea(high=True, faded=False, break_risk="high")
    assert r5["level"] == 4 and r5["caps"] == ["queue_rebuilt"]
    r6 = _rea(high=True, faded=False, open_at_limit=False, break_risk="high")
    assert r6["level"] == 4 and r6["caps"] == ["below_limit", "queue_rebuilt"]
    for v in ("mid", "low", None):
        assert _rea(high=True, faded=False, break_risk=v)["level"] == 5
    # 低位区不参与
    assert _rea(high=False, in_pool=True, t1_active=4,
                break_risk="high")["caps"] == []


def test_reanchor_sector_demotion():
    """板块降档只在 use_sector 且跟风=0 且档位仍为 5 时发生（非封顶、单独旗）。"""
    assert _rea(high=True, faded=False, sector_follow_n=0) == \
        {"level": 4, "caps": [], "sector_demoted": True}
    assert _rea(high=True, faded=False, sector_follow_n=1)["level"] == 5
    assert _rea(high=True, faded=False, sector_follow_n=None)["level"] == 5
    assert _rea(high=True, faded=False, sector_follow_n=0, use_sector=False)["level"] == 5
    # 先被 below_limit 封 4 → 不再触发板块降档
    r = _rea(high=True, faded=False, open_at_limit=False, sector_follow_n=0)
    assert r["level"] == 4 and r["sector_demoted"] is False


# ── sector_breadth ──────────────────────────────────────────────────────────

def test_sector_breadth_no_board():
    """龙头无板块归属 → None（宽度不可定义）。"""
    assert AL.sector_breadth("600001", {"600002": ["机器人"]},
                             {"600002": {}}) is None
    assert AL.sector_breadth("600001", {}, {}) is None


def test_sector_breadth_pool_membership_once():
    """poolN 含自身、多归属共享计一次；非共享板块不计；无读数行各键独立缺席。"""
    boards = {"600001": ["机器人", "减速器"], "600002": ["机器人"],
              "600003": ["减速器"], "600004": ["其他"]}
    rows = {k: {} for k in ("600001", "600002", "600003", "600004")}
    r = AL.sector_breadth("600001", boards, rows)
    assert r["poolN"] == 3
    assert r["nearN"] is None and r["strongN"] is None and r["amtRank"] is None


def test_sector_breadth_near_threshold():
    """nearN=板内其他成员撮合涨幅达各自涨停判定线的家数（10 板 9.9 计 9.7 不计，
    20 板 19.9 计 19.5 不计）。"""
    boards = {"600001": ["机器人"], "600002": ["机器人"], "600003": ["机器人"],
              "300001": ["机器人"], "300002": ["机器人"]}
    rows = {"600001": {"pct0925": 10.0}, "600002": {"pct0925": 9.9},
            "600003": {"pct0925": 9.7}, "300001": {"pct0925": 19.9},
            "300002": {"pct0925": 19.5}}
    r = AL.sector_breadth("600001", boards, rows)
    assert r["poolN"] == 5 and r["nearN"] == 2


def test_sector_breadth_strong_threshold_and_rank():
    """strongN 阈值边界（2000 万整计、差 1 元不计）；amtRank 并列取最小序位。"""
    boards = {"600001": ["机器人"], "600002": ["机器人"], "600003": ["机器人"]}
    rows = {"600001": {"jj_amount": 3195e4},
            "600002": {"jj_amount": 5e7, "max_amount": 19999999.0},
            "600003": {"jj_amount": 3195e4, "max_amount": 2e7}}
    r = AL.sector_breadth("600001", boards, rows)
    assert r["strongN"] == 1 and r["amtRank"] == 2
    r2 = AL.sector_breadth("600001", boards,
                           {"600001": {"jj_amount": 9e7},
                            "600002": {"jj_amount": 1e7},
                            "600003": {"jj_amount": 2e7}})
    assert r2["amtRank"] == 1


def test_sector_breadth_missing_propagation():
    """各读数独立缺席：成员涨幅全缺 → nearN=None；峰值全缺 → strongN=None；
    自身成交缺 → amtRank=None；poolN 仍可判。"""
    boards = {"600001": ["机器人"], "600002": ["机器人"]}
    r = AL.sector_breadth("600001", boards,
                          {"600001": {}, "600002": {"max_amount": 3e7}})
    assert r["poolN"] == 2 and r["nearN"] is None \
        and r["strongN"] == 1 and r["amtRank"] is None
    solo = AL.sector_breadth("600001", boards, {"600001": {"jj_amount": 1e7}})
    assert solo["poolN"] == 1 and solo["nearN"] is None \
        and solo["strongN"] is None and solo["amtRank"] == 1
