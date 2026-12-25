# -*- coding: utf-8 -*-
"""空间龙一 v13 排序单测（2026-12-24 换代，预登记
space-leader-height-primary-preregistration-20261224）。

核心合同：当日封板独占旗位、现役连板主键 → 区间高度 → 首封 → gain10；
断板候选永不回流旗位，只作 spaceAnchor/reboundCandidates 披露。
样本取自 12-24 机器人板块实证（广东鸿图/嘉美包装/铁流股份/粤宏远A）。
"""
from __future__ import annotations

from backend.analysis.hotlist.theme_leader_ammo import (
    rank_board_stocks_seal,
    sealed_today_of,
    space_anchor_and_rebound,
    space_leaders_by_segment,
)


def _c(code, *, streak=None, boards=None, time=None, gain10=None, sealed=None):
    c = {"code": code, "name": f"股{code}"}
    if streak is not None:
        c["streak"] = streak
    if boards is not None:
        c["boards"] = boards
    if time is not None:
        c["time"] = time
    if gain10 is not None:
        c["gain10"] = gain10
    if sealed is not None:
        c["sealed_today"] = sealed
    return c


# 12-24 机器人板块实证形态
HONGTU = dict(code="002101", streak=3, boards=3, time="09:31:34", gain10=37.06)
JIAMEI = dict(code="002969", streak=2, boards=3, time="09:25:00", gain10=29.19)
TIELIU = dict(code="603926", streak=1, boards=4, time="09:36:26", gain10=46.10)
YUEHONGYUAN = dict(code="000573", streak=None, boards=4, time=None, gain10=81.73)


def test_sealed_flag_fallback():
    assert sealed_today_of({"code": "1", "time": "09:30:00"}) is True
    assert sealed_today_of({"code": "1", "time": None}) is False
    assert sealed_today_of({"code": "1", "time": "09:30:00", "sealed_today": False}) is False
    assert sealed_today_of({"code": "1"}) is False


def test_active_streak_beats_broken_high_gain():
    """12-24 实证：断板股存量 gain10 最高不夺旗，现役 3 连板为龙一。"""
    cands = [_c(**HONGTU), _c(**JIAMEI), _c(**TIELIU), _c(**YUEHONGYUAN)]
    ordered = rank_board_stocks_seal(cands)
    assert ordered[0]["code"] == "002101"
    # 断板组排封板组之后（gain10=81.7 不越旗位）
    assert ordered[-1]["code"] == "000573"
    assert all(c["code"] != "000573" for c in ordered[:3])


def test_streak_tie_broken_by_range_boards():
    """现役平手（均 1 板）：区间高度高者在前（铁流 8天4板 压普通首板）。"""
    first = _c("300111", streak=1, boards=1, time="09:30:00", gain10=20.0)
    tieliu = _c(**TIELIU)
    ordered = rank_board_stocks_seal([first, tieliu])
    assert ordered[0]["code"] == "603926"
    assert ordered[1]["code"] == "300111"


def test_streak_primary_not_height_synthesis():
    """现役 streak 是主键：3 连板压 8天4板回封 1 板（存量不压现役）。"""
    hongtu = _c(**HONGTU)
    tieliu = _c(**TIELIU)
    ordered = rank_board_stocks_seal([tieliu, hongtu])
    assert ordered[0]["code"] == "002101"


def test_time_then_gain_tiebreak():
    """streak/boards 全平：首封早者先；再平：gain10 高者先。"""
    a = _c("000001", streak=1, boards=1, time="09:32:00", gain10=10.0)
    b = _c("000002", streak=1, boards=1, time="09:30:00", gain10=5.0)
    assert rank_board_stocks_seal([a, b])[0]["code"] == "000002"
    c = _c("000003", streak=1, boards=1, time="09:30:00", gain10=30.0)
    assert rank_board_stocks_seal([b, c])[0]["code"] == "000003"


def test_uncomputable_keys_sink():
    """streak/boards 不可算按 0 垫底（fail-visible，不猜）。"""
    unk = _c("000004", time="09:25:00", gain10=99.0)   # streak/boards 缺失
    known = _c("000005", streak=1, boards=1, time="10:30:00", gain10=1.0)
    assert rank_board_stocks_seal([unk, known])[0]["code"] == "000005"


def test_space_leaders_by_segment_excludes_broken():
    """分轨旗位只从封板组取：main 轨=鸿图；断板粤宏远不入 picked。"""
    cands = [_c(**HONGTU), _c(**JIAMEI), _c(**YUEHONGYUAN)]
    picked = space_leaders_by_segment(cands)
    seg_by = dict(picked)
    assert seg_by["main"]["code"] == "002101"
    assert all("000573" not in (l.get("code") or "") for _s, l in picked), \
        "断板股不入旗位"


def test_space_leaders_growth_track():
    picked = space_leaders_by_segment([_c(**HONGTU), _c("301119", streak=1, boards=None,
                                                       time="09:49:30", gain10=22.34)])
    seg_by = dict(picked)
    assert seg_by["main"]["code"] == "002101"
    assert seg_by["growth"]["code"] == "301119"


def test_anchor_distinct_from_leader_listed():
    """anchor=铁流（区间高度 4 最高且非龙一）单列；rebound=断板候选。"""
    cands = [_c(**HONGTU), _c(**JIAMEI), _c(**TIELIU), _c(**YUEHONGYUAN)]
    extras = space_anchor_and_rebound(cands, "002101")
    assert extras["spaceAnchor"]["code"] == "603926"
    assert [c["code"] for c in extras["reboundCandidates"]] == ["000573"]


def test_anchor_none_when_same_as_leader():
    """龙一自身区间高度最高时不重复单列。"""
    cands = [_c(**TIELIU), _c("000006", streak=1, boards=1, time="09:40:00", gain10=5.0)]
    extras = space_anchor_and_rebound(cands, "603926")
    assert extras["spaceAnchor"] is None


def test_rebound_cap_and_order():
    """反包候选按区间高度降序 cap 3。"""
    cands = [
        _c("000010", streak=None, boards=6, time=None, gain10=50.0, sealed=False),
        _c("000011", streak=None, boards=2, time=None, gain10=60.0, sealed=False),
        _c("000012", streak=None, boards=4, time=None, gain10=40.0, sealed=False),
        _c("000013", streak=None, boards=3, time=None, gain10=30.0, sealed=False),
        _c(**HONGTU),
    ]
    extras = space_anchor_and_rebound(cands, "002101")
    codes = [c["code"] for c in extras["reboundCandidates"]]
    assert codes == ["000010", "000012", "000013"]   # boards 降序，cap 3
    assert extras["spaceAnchor"]["code"] == "000010"


def test_empty_candidates_no_fabrication():
    extras = space_anchor_and_rebound([], "002101")
    assert extras == {"spaceAnchor": None, "reboundCandidates": []}


def test_pure_sort_no_input_mutation():
    cands = [_c(**YUEHONGYUAN), _c(**HONGTU)]
    snapshot = [dict(c) for c in cands]
    rank_board_stocks_seal(cands)
    assert cands == snapshot
