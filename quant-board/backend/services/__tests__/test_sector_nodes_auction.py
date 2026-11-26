# -*- coding: utf-8 -*-
"""竞价冻结板块节点纯函数判定层测试（方案 B，2026-11-26 预登记 §三判据表逐字钉住）。"""
from __future__ import annotations

from backend.analysis.hotlist.sector_nodes_auction import (
    AUCTION_NODE_VERSION,
    classify_auction_board_day,
)


def test_version_a1_pinned():
    assert AUCTION_NODE_VERSION == "a1"


def test_wzs_leader_branch():
    """竞价先手·龙一续板分支：昨日转弱 + 竞价承接回升 + 晋级≥1 + 龙一竞价续板。"""
    r = classify_auction_board_day(prev_node="weakening", n1=2, n0a=2, prom_a=1,
                                   first_a=0, leader_sealed=True, prev_first=1)
    assert r["node"] == "auction_wzs"
    assert any("龙一竞价续板" in b for b in r["basis"])


def test_wzs_first_board_branch():
    """竞价先手·首板倍增分支（v2d 收紧同构：prev_first≥1 且 first_a≥max(2×prev_first,3)）。"""
    r = classify_auction_board_day(prev_node="collapse", n1=1, n0a=1, prom_a=2,
                                   first_a=3, leader_sealed=False, prev_first=1)
    assert r["node"] == "auction_wzs"
    assert any("首板" in b for b in r["basis"])
    # 不达标（first_a=2 < max(2,3) 且龙一未续）→ 不贴标
    r2 = classify_auction_board_day(prev_node="collapse", n1=1, n0a=1, prom_a=2,
                                    first_a=2, leader_sealed=False, prev_first=1)
    assert r2["node"] is None


def test_wzs_requires_weak_prev():
    """防通胀：昨日非弱势不贴竞价先手（延续强归承接档）。"""
    r = classify_auction_board_day(prev_node="mainline", n1=2, n0a=3, prom_a=1,
                                   first_a=1, leader_sealed=True, prev_first=1)
    assert r["node"] != "auction_wzs"


def test_ice_intraday_watermark():
    """竞价冰点：昨日主升 + 竞价 0 家 + 龙一竞价未涨停；必须带盘中未定注记。"""
    r = classify_auction_board_day(prev_node="mainline", n1=5, n0a=0, prom_a=0,
                                   first_a=0, leader_sealed=False, prev_first=0)
    assert r["node"] == "auction_ice"
    assert any("盘中未定" in n for n in r["notes"])
    # 昨日非强势不贴冰点
    r2 = classify_auction_board_day(prev_node="weakening", n1=5, n0a=0, prom_a=0,
                                    first_a=0, leader_sealed=False, prev_first=0)
    assert r2["node"] != "auction_ice"


def test_strong_carry():
    """竞价强承接：竞价涨停 ≥ 昨日封板家数且 ≥2；prom_a 只披露不判。"""
    r = classify_auction_board_day(prev_node="normal", n1=2, n0a=2, prom_a=None,
                                   first_a=1, leader_sealed=None, prev_first=None)
    assert r["node"] == "auction_strong"
    # n0a < max(n1,2) → 不贴标
    r2 = classify_auction_board_day(prev_node="normal", n1=3, n0a=2, prom_a=None,
                                    first_a=1, leader_sealed=None, prev_first=None)
    assert r2["node"] is None


def test_missing_inputs_fail_visible():
    """原料缺一律 unknown/不贴标注记，绝不拿 0 冒充冰点。"""
    r = classify_auction_board_day(prev_node="mainline", n1=5, n0a=None, prom_a=0,
                                   first_a=0, leader_sealed=False, prev_first=0)
    assert r["node"] == "unknown"
    assert any("不可考" in n for n in r["notes"])
    # n0a=0 但龙一状态不可考 → 冰点不可判 unknown（判据表 §三.2）
    r2 = classify_auction_board_day(prev_node="mainline", n1=5, n0a=0, prom_a=0,
                                    first_a=0, leader_sealed=None, prev_first=0)
    assert r2["node"] == "unknown"
    assert any("冰点不可判" in n for n in r2["notes"])
    # 龙一竞价续板（True）→ 冰点不判，注记说明而非冒充
    r3 = classify_auction_board_day(prev_node="mainline", n1=5, n0a=0, prom_a=0,
                                    first_a=0, leader_sealed=True, prev_first=0)
    assert r3["node"] is None
    assert any("龙一竞价续板" in n for n in r3["notes"])


def test_missing_n1_and_prom_a_notes():
    """n1/prom_a 不可考：涉判据不命中并注记（不在行级静默空 notes）。"""
    r = classify_auction_board_day(prev_node="weakening", n1=None, n0a=1, prom_a=None,
                                   first_a=0, leader_sealed=True, prev_first=1)
    assert r["node"] is None
    assert any("昨日封板家数不可考" in n for n in r["notes"])
    assert any("昨日封板池不可算" in n for n in r["notes"])
    # 冰点判据不消费 n1：n1 不可考只注记，不阻断冰点（判据原料闭合即判）
    r2 = classify_auction_board_day(prev_node="fermenting", n1=None, n0a=0,
                                    prom_a=0, first_a=0, leader_sealed=False,
                                    prev_first=0)
    assert r2["node"] == "auction_ice"
    assert any("昨日封板家数不可考" in n for n in r2["notes"])
    # 强承接判据消费 n1：n1 不可考 → 不命中且注记
    r3 = classify_auction_board_day(prev_node="normal", n1=None, n0a=2,
                                    prom_a=0, first_a=0, leader_sealed=False,
                                    prev_first=0)
    assert r3["node"] is None
    assert any("昨日封板家数不可考" in n for n in r3["notes"])
