# -*- coding: utf-8 -*-
"""甜区宇宙对照（阶段 B1）测试——零真外呼（TDX 全 mock，红线 7）。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import diagnose_auction_sweet_spot as SS


def _row(bp=5.0, ba=1e7):
    return {"bidding_pct": bp, "bidding_amount": ba}


def test_sweet_pickers_range_and_sort():
    rows = {"600001": _row(bp=5.0, ba=9e7), "600002": _row(bp=7.5, ba=5e7),
            "600003": _row(bp=2.5, ba=8e7), "600004": _row(bp=9.95, ba=9e8),
            "600005": _row(bp=3.0, ba=1e7), "600006": _row(bp=None, ba=9e8)}
    assert SS.pick_sweet_3_7(rows) == ["600001", "600005"]  # [3,7] 竞价额降序
    assert SS.pick_sweet_wide(rows) == ["600001", "600003", "600002", "600005"]  # [2,8] 含 7.5
    assert SS.pick_mbl_amount(rows)[0] == "600004"  # 全池含涨停股
    assert "600006" not in SS.pick_sweet_3_7(rows)  # bp 缺不伪装


def test_non_limit_equal_by_code_limit():
    rows = {"600001": _row(bp=9.95),   # 主板涨停 → 排除
            "300001": _row(bp=10.0),   # 20cm 涨 10% 未涨停 → 含
            "300002": _row(bp=19.95),  # 20cm 涨停 → 排除
            "600002": _row(bp=5.0)}
    assert SS.pick_non_limit_equal(rows) == ["300001", "600002"]
    assert SS.pick_mbl_equal(rows) == ["300001", "300002", "600001", "600002"]


def _bars(c1=12.0):
    return {"2026-11-12": {"open": 9.0, "close": 10.0},
            "2026-11-13": {"open": 10.5, "close": 11.0},
            "2026-11-16": {"open": 11.5, "close": c1}}


def test_simulate_overnight_primary_and_tradeable():
    hist = {"2026-11-13": {"600001": _row(bp=5.0, ba=9e7),
                           "600002": _row(bp=9.95, ba=9e8)}}  # 600002 涨停
    # 600001 开盘 +5%（可交易）；600002 开盘 +9.95% 封板（不可交易）
    bars = {"600001": _bars(c1=12.0),
            "600002": {"2026-11-12": {"open": 9.0, "close": 10.0},
                       "2026-11-13": {"open": 10.995, "close": 11.0},
                       "2026-11-16": {"open": 12.0, "close": 12.1}}}
    days = SS.simulate(hist, lambda c: bars.get(c))
    d = days[0]
    sw = d["groups"]["sweet_3_7"]
    assert sw["n"] == 1 and sw["n_tradeable"] == 1
    # 隔夜=(12/11-1)*100=9.09；锚=(12/10.5-1)*100=14.29
    assert round(sw["overnight_tr"], 2) == 9.09
    assert round(sw["anchor_tr"], 2) == 14.29
    ml = d["groups"]["mbl_equal"]
    assert ml["n"] == 2 and ml["n_tradeable"] == 1  # 涨停开盘股被剔


def test_aggregate_excess_paired_overnight():
    hist = {"2026-11-13": {"600001": _row(bp=5.0, ba=9e7),
                           "600002": _row(bp=1.5, ba=1e7)}}  # 甜区外 → sweet 只选 600001
    bars = {"600001": _bars(c1=12.0), "600002": _bars(c1=10.0)}
    days = SS.simulate(hist, lambda c: bars.get(c))
    rep = SS.aggregate(days)
    # sweet_3_7 只选 600001（隔夜 +9.09）；beta 两股隔夜均值 (9.09+(-9.09))/2=0
    # → 超额 +9.09
    assert rep["groups"]["sweet_3_7"]["excess_overnight_tr"] > 0
    assert rep["groups"]["mbl_equal"]["excess_overnight_tr"] == 0.0
    assert rep["cases"]["best"] and rep["cases"]["worst"]