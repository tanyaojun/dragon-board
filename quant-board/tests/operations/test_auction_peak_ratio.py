# -*- coding: utf-8 -*-
"""独门绝技 (竞价成交额/高峰额)*100 top5 回测测试——零真外呼。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import diagnose_auction_peak_ratio as PR


def test_top5_desc_and_truncation():
    rows = {f"60000{i}": {"bidding_amount": 1e7, "col9": float(11 - i) * 1e6}
            for i in range(1, 9)}   # ratio=100/(11-i) 随 i 增
    picks = PR.pick_peak_ratio(rows, "col9")
    assert picks == ["600008", "600007", "600006", "600005", "600004"]


def test_missing_or_nonpositive_peak_excluded():
    rows = {"600001": {"bidding_amount": 1e7, "col9": 0},
            "600002": {"bidding_amount": 1e7, "col9": None},
            "600003": {"bidding_amount": 0, "col9": 1e6},
            "600004": {"bidding_amount": 1e7, "col9": 2e6}}
    assert PR.pick_peak_ratio(rows, "col9") == ["600004"]
