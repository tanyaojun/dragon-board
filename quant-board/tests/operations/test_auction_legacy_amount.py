# -*- coding: utf-8 -*-
"""旧竞价金额方案完整回测测试（合同源 git ad957d26^）——零真外呼。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import diagnose_auction_legacy_amount as LA


def _row(jj=3e8, jp=7.0, first=5e7, last=4e7, pre=10.0, bk="算力"):
    return {"jj_amount": jj, "jj_percent": jp, "first_amount": first,
            "last_amount": last, "pre_percent": pre, "bk_name": bk,
            "end_time": "09:25:00"}


def test_board_tier_five_bounds():
    assert LA.board_tier(4e7) == "冷 <5000万"
    assert LA.board_tier(5e7) == "温 5000万-2亿"      # 左闭右开
    assert LA.board_tier(2e8) == "中热 2-5亿"
    assert LA.board_tier(5e8) == "热 5-10亿"
    assert LA.board_tier(1e9) == "过热 ≥10亿"
    assert LA.board_tier(None) == "未分板块"


def test_tier_jj_relative_sweet_zone():
    """mid50_95=涨停幅的 50-95%（相对甜区）：主板 7%=70% 入档；9.6%=96% top95 排除。"""
    assert LA.tier_jj(7.0, 10.0) == "mid50_95"
    assert LA.tier_jj(5.0, 10.0) == "mid50_95"
    assert LA.tier_jj(4.9, 10.0) == "low_lt50"
    assert LA.tier_jj(9.5, 10.0) == "top95"
    assert LA.tier_jj(14.0, 20.0) == "mid50_95"   # 20cm 14%=70%
    assert LA.tier_jj(None, 10.0) == "no_ratio"


def test_row_basis_st_probe_and_preseal():
    b = LA.row_basis("600001", {"pre_percent": 5.0})
    assert b["limit"] == 5.0 and b["preseal"] is True
    b = LA.row_basis("300001", {"pre_percent": 20.0})
    assert b["limit"] == 20.0 and b["preseal"] is True
    b = LA.row_basis("600001", {"pre_percent": 3.0})
    assert b["limit"] == 10.0 and b["preseal"] is False


def test_legacy_strict_full_gates():
    """中热板∧均值>0∧mid50_95∧撤减∧每板前三；热门额档/弱均值/顶格/维持仓排除。"""
    rows = {
        "600001": _row(jj=1e8, jp=7.0),                      # 板 Σ=3e8 中热 ✓
        "600002": _row(jj=1e8, jp=6.0),                      # ✓
        "600003": _row(jj=1e8, jp=9.6),                      # top95 排除
        "600004": _row(jj=1e8, jp=7.0, last=6e7),            # maintain 排除(strict)
        "600005": _row(jj=1e8, jp=7.0, bk="冷板"),           # 冷板 Σ=1e8 温档排除
        "600006": _row(jj=1e8, jp=-1.0, bk="弱板"),          # 弱板均值<0 排除
        "600007": _row(jj=1e8, jp=-3.0, bk="弱板"),
    }
    picks = LA.pick_legacy(rows, "strict", "jj_percent")
    assert sorted(picks) == ["600001", "600002"]
    # medium 档不限 posture → 600004 入
    assert "600004" in LA.pick_legacy(rows, "medium", "jj_percent")
    # loose 档无个股门 → top95 也入（仍受板门）
    assert "600003" in LA.pick_legacy(rows, "loose", "jj_percent")


def test_legacy_mean_gate_blocks_and_per_board_top3():
    rows = {f"60000{i}": _row(jj=6e7, jp=7.0) for i in range(1, 6)}  # 板 Σ=3e8 中热
    rows["600009"] = _row(jj=6e7, jp=-30.0)   # 拉均值 (7*5-30)/6=0.83>0 仍过
    picks = LA.pick_legacy(rows, "strict", "jj_percent")
    assert len(picks) == 3                    # 每板前三截断
    rows["600009"]["jj_percent"] = -60.0      # 均值 (35-60)/6<0 → 全挡
    assert LA.pick_legacy(rows, "strict", "jj_percent") == []
