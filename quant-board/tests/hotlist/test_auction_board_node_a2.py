# -*- coding: utf-8 -*-
"""竞价冻结板块节点 a2 纯函数判定层测试（判据表逐字钉住；改动须新代际）。

钉住：档同 a1（先手/冰点/强承接）、n0a 不可考按昨日封板家数可考性分流、
不可判收窄与不贴标三型（昨日无封板 / 有封板未命中档 / 新出现板块）、
断零可证门槛常量（恰等于阈值视为可判）。
"""
from __future__ import annotations

from backend.analysis.hotlist.sector_nodes_auction import (
    AUCTION_NODE_LABELS_CN,
    AUCTION_NODE_ORDER,
    AUCTION_NODE_VERSION,
    AUCTION_NODE_VERSION_A2,
    MIN_MEMBER_COVERAGE,
    board_continuation,
    classify_auction_board_day_a2,
)


def test_versions_and_generations():
    """代际合同：a1 常量原样保留（legacy 回退位），a2 为 master 模式出标代际。"""
    assert AUCTION_NODE_VERSION == "a1"
    assert AUCTION_NODE_VERSION_A2 == "a2"
    assert MIN_MEMBER_COVERAGE == 0.9


def test_node_order_and_labels():
    """枚举与中文同 a1：a2 改的是可考性与断零门，不新增档。"""
    assert AUCTION_NODE_ORDER == ("auction_wzs", "auction_ice",
                                  "auction_strong", "unknown", "none")
    assert AUCTION_NODE_LABELS_CN == {
        "auction_wzs": "竞价先手", "auction_ice": "竞价冰点",
        "auction_strong": "竞价强承接", "unknown": "不可判", "none": "—"}


def test_wzs_ice_strong_same_as_a1():
    """判据 1/2/3 与 a1 同款：先手、冰点（盘中未定水印）、强承接。"""
    r = classify_auction_board_day_a2(prev_node="weakening", n1=2, n0a=2,
                                      prom_a=1, first_a=0, leader_sealed=True,
                                      prev_first=1, in_prev_doc=True)
    assert r["node"] == "auction_wzs"
    assert any("龙一竞价续板" in b for b in r["basis"])
    r2 = classify_auction_board_day_a2(prev_node="mainline", n1=5, n0a=0,
                                       prom_a=0, first_a=0,
                                       leader_sealed=False, prev_first=0,
                                       in_prev_doc=True)
    assert r2["node"] == "auction_ice"
    assert any("盘中未定" in n for n in r2["notes"])
    # 冰点龙一不可考 → unknown（a1 同款，不伪装成冰点）
    r3 = classify_auction_board_day_a2(prev_node="mainline", n1=5, n0a=0,
                                       prom_a=0, first_a=0, leader_sealed=None,
                                       prev_first=0, in_prev_doc=True)
    assert r3["node"] == "unknown"
    r4 = classify_auction_board_day_a2(prev_node="normal", n1=2, n0a=3,
                                       prom_a=None, first_a=1,
                                       leader_sealed=None, prev_first=None,
                                       in_prev_doc=True)
    assert r4["node"] == "auction_strong"


def test_n0a_unknownable_routes_by_n1():
    """n0a 不可考分流：档有行且 n1 不可考 → unknown；n1≥1 → unknown；
    n1=0 → 不贴标；新出现板块 → 不贴标。"""
    r = classify_auction_board_day_a2(prev_node="weakening", n1=3, n0a=None,
                                      prom_a=None, first_a=None,
                                      leader_sealed=None, prev_first=None,
                                      in_prev_doc=True)
    assert r["node"] == "unknown"
    assert any("竞价档不可证" in n for n in r["notes"])
    # T-1 档无行但家数史兜底 n1≥1 → 同为 unknown
    r2 = classify_auction_board_day_a2(prev_node=None, n1=3, n0a=None,
                                       prom_a=None, first_a=None,
                                       leader_sealed=None, prev_first=None,
                                       in_prev_doc=False)
    assert r2["node"] == "unknown"
    # 昨日无封板 + 竞价涨停集合不可考 → 不贴标（不冒 unknown）
    r3 = classify_auction_board_day_a2(prev_node=None, n1=0, n0a=None,
                                       prom_a=None, first_a=None,
                                       leader_sealed=None, prev_first=None,
                                       in_prev_doc=True)
    assert r3["node"] is None
    assert any("昨日无封板" in n for n in r3["notes"])
    # 新出现板块（档无行且家数史不可考）→ 不贴标
    r4 = classify_auction_board_day_a2(prev_node=None, n1=None, n0a=None,
                                       prom_a=None, first_a=None,
                                       leader_sealed=None, prev_first=None,
                                       in_prev_doc=False)
    assert r4["node"] is None
    assert any("新出现板块" in n for n in r4["notes"])


def test_prev_doc_row_but_n1_unknown_is_unknown():
    """不可判收窄：T-1 档有行但昨日封板家数不可考（竞价有涨停）→ unknown。"""
    r = classify_auction_board_day_a2(prev_node="weakening", n1=None, n0a=1,
                                      prom_a=None, first_a=0,
                                      leader_sealed=True, prev_first=1,
                                      in_prev_doc=True)
    assert r["node"] == "unknown"
    assert any("T-1 档有行但昨日封板家数不可考" in n for n in r["notes"])
    # 同场景竞价涨停集合也不可考 → n0a 不可考分流同款 unknown
    r2 = classify_auction_board_day_a2(prev_node="weakening", n1=None, n0a=None,
                                       prom_a=None, first_a=None,
                                       leader_sealed=None, prev_first=None,
                                       in_prev_doc=True)
    assert r2["node"] == "unknown"
    assert any("T-1 档有行但昨日封板家数不可考" in n for n in r2["notes"])


def test_sealed_prev_but_no_tier_unlabeled():
    """昨日有封板但未命中档：竞价涨停 0 家或低于强承接线 → 不贴标，notes 带家数
    对照的数据事实（不设承接档）。"""
    # 昨日弱势端点、竞价 0 涨停、晋级 0 → 非先手
    r = classify_auction_board_day_a2(prev_node="weakening", n1=3, n0a=0,
                                      prom_a=0, first_a=0, leader_sealed=False,
                                      prev_first=0, in_prev_doc=True)
    assert r["node"] is None
    assert any("昨日封板 3 家、竞价涨停 0 家，未命中竞价档" in n for n in r["notes"])
    # 昨日强势 + 龙一续板：冰点不判后同样不贴标
    r2 = classify_auction_board_day_a2(prev_node="fermenting", n1=4, n0a=0,
                                       prom_a=0, first_a=0, leader_sealed=True,
                                       prev_first=0, in_prev_doc=True)
    assert r2["node"] is None
    assert any("龙一竞价续板，冰点不判" in n for n in r2["notes"])
    assert any("昨日封板 4 家、竞价涨停 0 家，未命中竞价档" in n for n in r2["notes"])
    # 有涨停但低于 max(n1, 2)：n1=1、n0a=1；n1=4、n0a=2
    r3 = classify_auction_board_day_a2(prev_node="collapse", n1=1, n0a=1,
                                       prom_a=2, first_a=2, leader_sealed=False,
                                       prev_first=1, in_prev_doc=True)
    assert r3["node"] is None
    r4 = classify_auction_board_day_a2(prev_node="weakening", n1=4, n0a=2,
                                       prom_a=0, first_a=2, leader_sealed=False,
                                       prev_first=1, in_prev_doc=True)
    assert r4["node"] is None
    # n0a 达 max(n1, 2) → 强承接
    r5 = classify_auction_board_day_a2(prev_node="weakening", n1=4, n0a=4,
                                       prom_a=1, first_a=2, leader_sealed=False,
                                       prev_first=1, in_prev_doc=True)
    assert r5["node"] == "auction_strong"
    r6 = classify_auction_board_day_a2(prev_node="weakening", n1=1, n0a=2,
                                       prom_a=0, first_a=2, leader_sealed=False,
                                       prev_first=1, in_prev_doc=True)
    assert r6["node"] == "auction_strong"


def test_no_seal_and_new_board_unlabeled():
    """不贴标两型：昨日无封板（n1=0）、新出现板块；竞价 ≥2 家仍归强承接（判据序在先）。"""
    r = classify_auction_board_day_a2(prev_node=None, n1=0, n0a=1, prom_a=None,
                                      first_a=1, leader_sealed=False,
                                      prev_first=0, in_prev_doc=True)
    assert r["node"] is None
    assert any("昨日无封板" in n for n in r["notes"])
    # 新出现板块竞价有涨停也不贴标
    r2 = classify_auction_board_day_a2(prev_node=None, n1=None, n0a=2,
                                       prom_a=None, first_a=2,
                                       leader_sealed=None, prev_first=None,
                                       in_prev_doc=False)
    assert r2["node"] is None
    assert any("新出现板块" in n for n in r2["notes"])
    # 昨日无封板但竞价 ≥2 家 → 强承接仍定档
    r3 = classify_auction_board_day_a2(prev_node=None, n1=0, n0a=2, prom_a=None,
                                      first_a=2, leader_sealed=None,
                                      prev_first=None, in_prev_doc=True)
    assert r3["node"] == "auction_strong"


def test_min_member_coverage_boundary():
    """断零可证门槛：恰等于 0.9 可判（board_continuation 默认门同常量）。"""
    assert board_continuation(n1=3, n0a_raw=0, member_n=10, known_n=9) == "zero"
    assert board_continuation(n1=3, n0a_raw=1, member_n=10, known_n=9) == "partial"
    assert board_continuation(n1=3, n0a_raw=0, member_n=10, known_n=8) == "unknown"
    assert board_continuation(n1=3, n0a_raw=0, member_n=0, known_n=0) == "unknown"
