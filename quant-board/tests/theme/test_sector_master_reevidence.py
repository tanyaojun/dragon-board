# -*- coding: utf-8 -*-
"""板块主数据证据重算单元测试（纯函数部分，全 fake 零真库零网络）。"""
from __future__ import annotations

from backend.operations.sector_master_reevidence import (
    aggregate_auction,
    aggregate_follow,
    aggregate_sealed,
    classify_follow_flip,
    diff_auction_reads,
)


def _reads(**kw):
    base = {"board": "机器人", "node": None, "cont": "unknown", "n0a": None,
            "n0aRaw": None, "promA": None, "firstA": None, "memberN": 0,
            "knownN": 0}
    base.update(kw)
    return base


def test_diff_auction_reads_marks_judgement_keys():
    legacy = _reads(node="auction_ice", cont="zero", n0a=0, promA=0, memberN=10,
                    knownN=10, n0aRaw=0, firstA=0)
    master = _reads(node="unknown", cont="unknown", n0a=None, promA=0, memberN=12,
                    knownN=12, n0aRaw=None, firstA=None)
    out = diff_auction_reads(legacy, master)
    assert out["changed"] is True
    assert out["fields"]["promA"]["same"] is True          # 披露键不进 changed
    assert out["fields"]["memberN"]["same"] is False       # 规模键不进 changed
    assert out["fields"]["node"] == {"legacy": "auction_ice", "master": "unknown",
                                     "same": False}


def test_diff_auction_reads_identical_is_unchanged():
    a = _reads(node="normal", cont="full", n0a=3, promA=1, memberN=8, knownN=8)
    assert diff_auction_reads(a, dict(a))["changed"] is False


def test_classify_follow_flip_bands():
    assert classify_follow_flip(0, 0) == "same"
    assert classify_follow_flip(0, 2) == "zero->ge1"
    assert classify_follow_flip(3, 1) == "same"
    assert classify_follow_flip(None, 0) == "none->zero"
    assert classify_follow_flip(1, None) == "ge1->none"
    assert classify_follow_flip(0, None) == "zero->none"


def test_aggregate_auction_counts_flips_and_splits_artifacts():
    r1 = diff_auction_reads(_reads(node="auction_ice", cont="zero", n0a=0),
                            _reads(node="normal", cont="partial", n0a=2, promA=1))
    r2 = diff_auction_reads(_reads(node="normal", cont="full", n0a=3),
                            _reads(node="normal", cont="full", n0a=3, memberN=9))
    r3 = diff_auction_reads(_reads(node="normal", cont="full", n0a=3),
                            _reads(node="unknown", cont="unknown", n0a=None))
    r4 = diff_auction_reads(_reads(node="unknown", cont="unknown", n0a=None),
                            _reads(node=None, cont="unknown", n0a=None))
    agg = aggregate_auction([r1, r2, r3, r4])
    assert agg["boards"] == 4 and agg["nodeChanged"] == 3
    assert agg["nodeRealChanged"] == 2        # unknown 也是进 prev_node 链的档位值
    assert agg["nodeRealFlips"] == {"auction_ice->normal": 1, "normal->unknown": 1}
    assert agg["nodeArtifactChanged"] == 1    # unknown->None 可考性差
    assert agg["contChanged"] == 2 and agg["n0aChanged"] == 2   # r1 与 r3
    assert agg["promAChanged"] == 1 and agg["memberNChanged"] == 1   # 仅 r2


def test_aggregate_follow_and_sealed():
    rows = [{"legacyN": 0, "masterN": 2}, {"legacyN": 1, "masterN": 1},
            {"legacyN": 2, "masterN": None}, {"legacyN": 0, "masterN": 0}]
    agg = aggregate_follow(rows)
    assert agg["leaders"] == 4 and agg["bandSame"] == 2
    assert agg["bandFlips"] == {"zero->ge1": 1, "ge1->none": 1}
    assert agg["valueChanged"] == 0
    srows = [{"legacyCount": 2, "masterCount": 3, "legacyPrevCount": 1,
              "masterPrevCount": 1}]
    sagg = aggregate_sealed(srows)
    assert sagg["countChanged"] == 1 and sagg["prevCountChanged"] == 0
    assert sagg["countDeltaHist"] == {1: 1}


def test_aggregate_sealed_counts_prev_count_changes():
    """昨封家数差异按显式键名（legacyPrevCount/masterPrevCount）计数：
    有差异时 prevCountChanged >0，不因键名错位恒 0。"""
    rows = [
        {"legacyCount": 2, "masterCount": 2, "legacyPrevCount": 1,
         "masterPrevCount": 3},
        {"legacyCount": 1, "masterCount": 1, "legacyPrevCount": 0,
         "masterPrevCount": None},
        {"legacyCount": 3, "masterCount": 5, "legacyPrevCount": 2,
         "masterPrevCount": 2},
    ]
    agg = aggregate_sealed(rows)
    assert agg["boards"] == 3
    assert agg["countChanged"] == 1
    assert agg["prevCountChanged"] == 2
    assert agg["countDeltaHist"] == {0: 2, 2: 1}
