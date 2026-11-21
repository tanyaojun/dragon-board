# -*- coding: utf-8 -*-
"""板块门历史验证测试——零真外呼（TDX 全 mock，红线 7）。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import diagnose_board_gate_history as BG


def _row(bp=5.0, ba=1e7, plate="算力"):
    return {"bidding_pct": bp, "bidding_amount": ba, "plate": plate}


def test_board_stats_missing_not_counted():
    rows = {"600001": _row(bp=2.0, ba=3e7), "600002": _row(bp=None, ba=1e7),
            "600003": _row(bp=4.0, ba=2e7, plate="算力(2)")}  # 后缀归一
    bs = BG.board_stats(rows)
    assert bs["算力"]["open_mean"] == 3.0      # (2+4)/2，缺值不计入
    assert bs["算力"]["n"] == 3
    assert bs["算力"]["amount_sum"] == 6e7


def test_gate_blocks_weak_board_keeps_strong():
    hist = {"2026-11-13": {
        "600001": _row(bp=5.0, ba=9e7, plate="强板"),
        "600002": _row(bp=4.0, ba=8e7, plate="弱板"),
        "600003": _row(bp=-6.0, ba=1e7, plate="弱板"),   # 弱板均值 -1
    }}
    bars = {c: {"2026-11-12": {"open": 9.0, "close": 10.0},
                "2026-11-13": {"open": 10.5, "close": 11.0},
                "2026-11-16": {"open": 11.5, "close": 12.0}} for c in hist["2026-11-13"]}
    days = BG.simulate(hist, lambda c: bars.get(c))
    d = days[0]
    assert d["boards_positive"] == ["强板"]
    assert d["groups"]["mbl_equal"]["n"] == 3
    assert d["groups"]["mbl_equal_gated"]["n"] == 1     # 弱板两股挡外
    assert d["groups"]["mbl_equal_gated"]["rows"][0]["code"] == "600001"


def test_gate_missing_mean_blocks_not_faked():
    hist = {"2026-11-13": {"600001": _row(bp=None, ba=9e7, plate="缺板")}}
    bars = {"600001": {"2026-11-12": {"open": 9.0, "close": 10.0},
                       "2026-11-13": {"open": 10.5, "close": 11.0},
                       "2026-11-16": {"open": 11.5, "close": 12.0}}}
    days = BG.simulate(hist, lambda c: bars.get(c))
    assert days[0]["groups"]["mbl_equal_gated"]["n"] == 0   # 均值缺挡外
    assert days[0]["boards_positive"] == []
