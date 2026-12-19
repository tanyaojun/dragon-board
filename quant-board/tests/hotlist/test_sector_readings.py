# -*- coding: utf-8 -*-
"""板块读数统一实现单元测试（全 fake，零真库零网络）。"""
from __future__ import annotations

from backend.analysis.hotlist import sector_readings as sr
from backend.analysis.hotlist.auction_leader_ammo import sector_breadth, sector_follow_count

MEMBERS = {"600001", "600002", "600003", "000001"}


def _half(_code: str) -> float:
    return 5.0


# ── 封板家数 ──

def test_sealed_counts_definition_and_partial_availability():
    out = sr.sealed_counts(MEMBERS, {"600001", "000009", "000001"}, {"600003"}, {"000002"})
    assert out == {"count": 2, "n1": 1, "n2": 0}          # 集合外的股票不计；空交集是可考的 0
    assert sr.sealed_counts(MEMBERS, None, set(), None) == {"count": None, "n1": 0, "n2": None}
    assert sr.sealed_counts(set(), {"600001"}, {"600001"}, None) == {"count": 0, "n1": 0, "n2": None}


def test_count_in_normalizes_codes():
    assert sr.count_in({"sh600001", "sz000001"}, {"600001"}) == 1
    assert sr.count_in(MEMBERS, None) is None


# ── 竞价读数 ──

def test_auction_counts_definition():
    out = sr.auction_counts(MEMBERS, {"600003", "000005"}, {"600001", "000001"})
    assert out == {"n0a": 1, "firstA": 1, "promA": 0}


def test_auction_counts_missing_material_is_none_not_zero():
    assert sr.auction_counts(MEMBERS, None, {"600001"}) == {"n0a": None, "firstA": None, "promA": None}
    # 昨日封板不可考：n0a 仍可考，firstA / promA 不可考
    assert sr.auction_counts(MEMBERS, {"600003"}, None) == {"n0a": 1, "firstA": None, "promA": None}


# ── 炸板家数 ──

def test_touched_counts():
    assert sr.touched_counts(MEMBERS, {"600002", "000009"}, {"000001"}) == \
        {"zhabanN": 1, "prevZhabanN": 1}
    assert sr.touched_counts(MEMBERS, None, None) == {"zhabanN": None, "prevZhabanN": None}


# ── 晋级 ──

def test_promotion_definition_and_out_of_pool_disclosure():
    out = sr.promotion(MEMBERS, {"600001", "000001", "600010"}, {"600001", "600003", "000009"},
                       {"600001": 2, "000001": 3}, in_prev_pool={"600010"})
    assert out == {"promN": 1, "promGe2": 1, "promOutOfPoolN": 1, "promOutOfPoolGe2": 1}
    # 名单池未给出：披露项不可考
    out = sr.promotion(MEMBERS, {"600001", "000001"}, {"600001", "000001"},
                       {"600001": 1, "000001": "2"})
    assert out == {"promN": 2, "promGe2": 0, "promOutOfPoolN": None, "promOutOfPoolGe2": None}


def test_promotion_missing_material():
    none_all = {"promN": None, "promGe2": None, "promOutOfPoolN": None, "promOutOfPoolGe2": None}
    assert sr.promotion(MEMBERS, None, {"600001"}, {}) == none_all
    assert sr.promotion(MEMBERS, {"600001"}, None, {}) == none_all
    # 连板高度不可考：promN 可考，promGe2 不可考
    assert sr.promotion(MEMBERS, {"600001"}, {"600001"}, None) == {
        "promN": 1, "promGe2": None, "promOutOfPoolN": None, "promOutOfPoolGe2": None}


# ── 梯队形态 ──

def test_ladder_shape_buckets_and_unknown():
    out = sr.ladder_shape(MEMBERS, {"600001", "600002", "600003", "000001", "000009"},
                          {"600001": 1, "600002": 2, "600003": 3, "000001": None, "000009": 5})
    assert out == {"first": 1, "two": 1, "threePlus": 1, "unknown": 1}
    assert sr.ladder_shape(MEMBERS, {"000001", "000002"}, {"000001": True, "000002": 0}) == \
        {"first": 0, "two": 0, "threePlus": 0, "unknown": 1}
    assert sr.ladder_shape(MEMBERS, None, {}) is None


# ── 活跃成员（窗口并集） ──

def test_active_members_window_skips_missing_days():
    by_day = [("2026-12-16", {"600002"}), ("2026-12-19", None), ("2026-12-18", {"600001"}),
              ("2026-12-17", {"000001", "600009"})]
    out = sr.active_members(MEMBERS, by_day, window=2)
    assert out == {"codes": {"600001", "000001"}, "windowDays": 2, "daysShort": False}
    out = sr.active_members(MEMBERS, by_day, window=5)
    assert out == {"codes": {"600001", "000001", "600002"}, "windowDays": 3, "daysShort": True}
    assert sr.active_members(MEMBERS, [("2026-12-19", None)]) == \
        {"codes": set(), "windowDays": 0, "daysShort": True}
    assert sr.active_members(MEMBERS, None) == {"codes": set(), "windowDays": 0, "daysShort": True}


# ── 成员宇宙：一股属多个实体时各计一次 ──

def test_member_universe_counts_each_entity_separately():
    sealed = {"600001"}
    assert sr.count_in({"600001", "600002"}, sealed) == 1      # 产业实体「甲」
    assert sr.count_in({"600001", "600003"}, sealed) == 1      # 粗桶「乙」含同一只股票
    assert sr.count_in({"600002", "600003"}, sealed) == 0      # 不含该股的实体不计


# ── 跟风 / 宽度：与既有判定同一实现 ──

LEADER = "600001"
PEERS = {"600001", "600002", "600003", "600009"}
BOARDS_OF = {"600001": ["机器人"], "600002": ["机器人"], "600003": ["机器人", "算力"],
             "600009": ["机器人"], "000001": ["算力"], "600010": ["半导体"]}
OPEN_PCTS = {"600001": 9.9, "600002": 6.0, "600003": None, "000001": 9.0, "600009": 3.0,
             "600010": 8.0}
TRIAL_ROWS = {"600001": {"pct0925": 10.0, "max_amount": 5e7, "jj_amount": 3e7},
              "600002": {"pct0925": 10.02, "max_amount": 1e7, "jj_amount": 1e7},
              "600009": {"pct0925": 1.0, "max_amount": 3e7, "jj_amount": 5e7},
              "000001": {"pct0925": 2.0, "max_amount": 2e8, "jj_amount": 9e7}}


def test_follow_count_matches_legacy_shared_board_judgement():
    legacy = sector_follow_count(LEADER, BOARDS_OF, OPEN_PCTS, _half)
    assert legacy["state"] == "counted" and legacy["follow_n"] == 1
    assert sr.follow_count(LEADER, PEERS, OPEN_PCTS, _half) == legacy


def test_follow_count_states():
    assert sr.follow_count(LEADER, set(), OPEN_PCTS, _half) == \
        {"follow_n": None, "follow": [], "state": "no_board",
         "follow_pool": None, "follow_ratio": None}
    # 池内除龙头自身外无任何可数撮合涨幅 → missing（占池比例不可判，不伪装 0）
    assert sr.follow_count(LEADER, PEERS, {"600001": 9.0, "600002": None}, _half) == \
        {"follow_n": None, "follow": [], "state": "missing",
         "follow_pool": None, "follow_ratio": None}
    # 可数池 1 只、无一达限制一半 → counted 真 0，占池比例 0.0
    assert sr.follow_count(LEADER, PEERS, {"600002": 4.9}, _half) == \
        {"follow_n": 0, "follow": [], "state": "counted",
         "follow_pool": 1, "follow_ratio": 0.0}
    # 同板成员缺席撮合涨幅不进可数池（000001 属另一板块也不进）：pool 只含共板可数成员
    out = sr.follow_count(LEADER, PEERS, {"600002": 4.9, "600003": None,
                                          "000001": 5.0}, _half)
    assert out["follow_pool"] == 1 and out["follow_n"] == 0
    assert out["follow_ratio"] == 0.0


def test_breadth_matches_legacy_shared_board_judgement():
    legacy = sector_breadth(LEADER, BOARDS_OF, TRIAL_ROWS)
    assert legacy is not None and legacy["poolN"] == 3       # 池 = 池内试盘行 + 龙头自身
    assert sr.breadth(LEADER, PEERS, TRIAL_ROWS) == legacy
    assert sr.breadth(LEADER, set(), TRIAL_ROWS) is None


def test_outputs_are_deterministic():
    args = (MEMBERS, {"600001"}, {"600002"}, {"600001": 1})
    assert sr.sealed_counts(*args) == sr.sealed_counts(*args)
    assert sr.ladder_shape(MEMBERS, MEMBERS, {"600001": 1, "000001": 2}) == \
        sr.ladder_shape(MEMBERS, MEMBERS, {"000001": 2, "600001": 1})
    assert sr.follow_count(LEADER, PEERS, OPEN_PCTS, _half) == \
        sr.follow_count(LEADER, list(PEERS), OPEN_PCTS, _half)
