# -*- coding: utf-8 -*-
"""竞价龙头判据对照实验（阶段 A）测试——零真外呼（TDX 全 mock，红线 7）。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import diagnose_auction_criteria_comparison as DC


def _row(jj=1e7, jp=3.0, mx=5e7, last=4e7, end="09:25:00", bk="机器人"):
    return {"jj_amount": jj, "jj_percent": jp, "max_amount": mx,
            "last_amount": last, "end_time": end, "bk_name": bk}


# ── 资格/原料纯函数 ──────────────────────────────────────────────────────

def test_in_pool_boundary():
    assert DC.in_pool(_row(end="09:25:00")) is True
    assert DC.in_pool(_row(end="09:25:03")) is True
    assert DC.in_pool(_row(end="09:24:59")) is False
    assert DC.in_pool(_row(end=None)) is False


def test_drawdown_pct():
    assert DC.drawdown_pct(_row(mx=1e8, last=2e7)) == 80.0
    assert DC.drawdown_pct(_row(mx=0)) is None
    assert DC.drawdown_pct(_row(mx=None, last=1e7)) is None
    assert DC.drawdown_pct({"max_amount": 1e8}) is None  # last 缺


def test_norm_board_strips_suffix():
    assert DC._norm_board("包装印刷(1)") == "包装印刷"
    assert DC._norm_board("机器人(12)") == "机器人"
    assert DC._norm_board(None) == "未分类"


# ── 四组选股 ─────────────────────────────────────────────────────────────

def test_pick_amount_sector_board_resonance():
    """板块 Σjj_amount top3 → 板块内 jj_ratio top2；掉池股不参与。"""
    rows = {
        "600001": _row(jj=9e7, bk="算力"), "600002": _row(jj=1e7, bk="算力"),
        "600003": _row(jj=5e7, bk="算力"),
        "600004": _row(jj=8e7, bk="机器人"), "600005": _row(jj=2e7, bk="机器人"),
        "600006": _row(jj=1e6, bk="冷门"),
        "600008": _row(jj=2e7, bk="新能源"),  # 第四板块挤掉冷门出 top3
        "600007": _row(jj=9e8, bk="算力", end="09:19:51"),  # 掉池：巨额也不进
    }
    picks = DC.pick_amount_sector(rows)
    assert "600007" not in picks
    assert picks[:2] == ["600001", "600003"]  # 算力板块 jj_ratio 前二
    assert "600004" in picks and "600006" not in picks  # top3 板块外排除


def test_pick_form_approx_guard_and_sort():
    rows = {
        "600010": _row(jp=5.0, mx=1e8, last=9.5e7),   # dd=5% 通过
        "600011": _row(jp=8.0, mx=1e8, last=2e7),     # dd=80% 塌方排除
        "600012": _row(jp=-3.0, mx=1e8, last=9e7),    # jj≤-2 排除
        "600013": _row(jp=2.0, mx=1e8, last=9e7),     # 通过但 jp 低排后
        "600014": _row(jp=9.0, end="09:19:51"),       # 掉池排除
    }
    assert DC.pick_form_approx(rows) == ["600010", "600013"]


def test_pick_amount_naive_and_pool_equal():
    rows = {"600020": _row(jj=5e7), "600021": _row(jj=9e7),
            "600022": _row(jj=1e8, end="09:19:51")}
    assert DC.pick_amount_naive(rows) == ["600021", "600020"]
    assert DC.pick_pool_equal(rows) == ["600020", "600021"]


def test_pickers_missing_fields_not_faked():
    """jj_amount 缺→金额派跳过；max 缺→形态派跳过；不伪装 0。"""
    rows = {"600030": {"end_time": "09:25:00", "bk_name": "X", "jj_percent": 3.0},
            "600031": _row(jj=1e7)}
    assert DC.pick_amount_naive(rows) == ["600031"]
    assert DC.pick_form_approx(rows) == ["600031"]  # 600030 max 缺 dd=None
    assert DC.pick_pool_equal(rows) == ["600030", "600031"]  # beta 仍含


# ── outcome / simulate / aggregate ──────────────────────────────────────

def _bars(o=10.0, c=11.0, o1=11.5, c1=12.0):
    return {"2026-11-13": {"open": o, "close": c},
            "2026-11-16": {"open": o1, "close": c1}}  # T+1=实际相邻棒（跨周末）


def test_outcome_triplet_dual_caliber():
    oc = DC.outcome_triplet(_bars(), "2026-11-13")
    assert oc["t1_date"] == "2026-11-16"
    assert round(oc["ret_anchor"], 2) == 20.0    # 12/10-1
    assert round(oc["ret_overnight"], 2) == 9.09  # 12/11-1
    assert round(oc["intraday"], 2) == 10.0
    assert DC.outcome_triplet(_bars(), "2026-11-16") is None  # 无 T+1
    assert DC.outcome_triplet(None, "2026-11-13") is None
    assert DC.outcome_triplet({"2026-11-13": {"open": 0, "close": 1}}, "2026-11-13") is None


def test_simulate_missing_disclosed():
    archive = {"2026-11-13": {"600040": _row(jj=9e7), "600041": _row(jj=1e7)}}
    bars = {"600040": _bars(), "600041": None}  # 600041 TDX 缺
    days = DC.simulate(archive, lambda c: bars.get(c))
    d = days[0]
    assert d["pool_n"] == 2 and d["dropped_share"] == 0.0
    assert d["groups"]["amount_naive"]["n"] == 1
    assert d["groups"]["amount_naive"]["missingN"] == 1
    assert d["missingN"] >= 1  # fail-visible 计数不静默


def test_aggregate_excess_paired_and_env():
    archive = {
        "2026-11-13": {"600050": _row(jj=9e7, jp=5.0),
                       "600051": _row(jj=1e7, jp=1.0, mx=5e7, last=1e7,
                                      end="09:19:51")},  # 掉池 50% + dd=80%
        "2026-11-16": {"600050": _row(jj=9e7, jp=5.0),
                       "600051": _row(jj=1e7, jp=1.0, mx=5e7, last=1e7)},
    }
    bars = {"600050": _bars(c1=12.0), "600051": _bars(c1=10.0)}
    days = DC.simulate(archive, lambda c: bars.get(c))
    rep = DC.aggregate(days)
    assert rep["n_days"] == 2
    # form_approx 排除 dd=80% 的 600051 → 11-13 只选 600050(+20%)，
    # beta 在池仅 600050（600051 掉池）→ 配对超额同日同选=0；
    # 11-16 beta 含两股但无 T+1 → 该日不计。验证配对逻辑不跨日错配。
    assert rep["groups"]["form_approx"]["excess_vs_beta"] == 0.0
    assert rep["groups"]["form_approx"]["n_days"] == 1  # 11-16 无 T+1 不计
    assert "high_drop" in rep["env"] and "low_drop" in rep["env"]
    assert rep["env"]["high_drop"]["n_days"] == 1
    assert rep["cases"]["best"] and rep["cases"]["worst"]

# ── 可交易分层（一字板偏差，2026-11-21 阶段 A 实测 93% 一字教训）─────────

def test_is_one_word_by_code_limit():
    assert DC.is_one_word("600000", 9.95) is True    # 主板 10cm
    assert DC.is_one_word("600000", 9.8) is False
    assert DC.is_one_word("300001", 19.9) is True    # 创业 20cm
    assert DC.is_one_word("300001", 10.0) is False   # 20cm 涨 10% 非一字
    assert DC.is_one_word("688001", 19.95) is True
    assert DC.is_one_word("830001", 29.9) is True    # 北交 30cm
    assert DC.is_one_word("600000", None) is False   # 缺不硬判


def test_aggregate_tradeable_stratum():
    """一字板剔除后：beta_tradeable 只含非一字股，组超额对其配对。"""
    archive = {"2026-11-13": {
        "600060": _row(jj=9e7, jp=9.95),   # 一字板（不可买）
        "600061": _row(jj=5e7, jp=3.0),    # 可交易
        "600062": _row(jj=1e7, jp=1.0),    # 可交易
    }}
    bars = {"600060": _bars(c1=12.1),   # 一字 +21%（虚高不可买）
            "600061": _bars(c1=11.0),   # +10%
            "600062": _bars(c1=10.0)}   # 0%
    days = DC.simulate(archive, lambda c: bars.get(c))
    rep = DC.aggregate(days)
    assert rep["groups"]["pool_equal"]["one_word_n"] == 1
    t = rep["groups"]["pool_equal"]["tradeable"]
    assert t["n_stocks"] == 2
    assert t["mean"] == 5.0             # (10+0)/2，一字 +21% 被剔
    assert t["excess_vs_beta_tradeable"] == 0.0  # beta 对自身超额=0
    # amount_naive top6 含全部三股；可交易层剔一字后与 beta_tradeable 同
    tn = rep["groups"]["amount_naive"]["tradeable"]
    assert tn["n_stocks"] == 2 and tn["excess_vs_beta_tradeable"] == 0.0


def test_outcome_open_pct_and_tradeable_open_caliber():
    """open_pct=T open vs T-1 close；可交易性优先开盘口径（竞价涨停但
    低开=可买，假一字；竞价未涨停但开盘封板=不可买）。"""
    bars = {"2026-11-12": {"open": 9.0, "close": 10.0},
            "2026-11-13": {"open": 10.5, "close": 11.0},
            "2026-11-16": {"open": 11.5, "close": 12.0}}
    oc = DC.outcome_triplet(bars, "2026-11-13")
    assert round(oc["open_pct"], 2) == 5.0  # 10.5/10-1
    # 竞价涨停 jj=9.95 但开盘 +5% → 可交易（假一字，open 口径救回）
    assert DC.is_tradeable({"code": "600000", "jj_percent": 9.95, "open_pct": 5.0}) is True
    # 竞价未涨停 jj=3 但开盘 +9.95% 封板 → 不可交易
    assert DC.is_tradeable({"code": "600000", "jj_percent": 3.0, "open_pct": 9.95}) is False
    # open_pct 缺 → 回退竞价口径
    assert DC.is_tradeable({"code": "600000", "jj_percent": 9.95, "open_pct": None}) is False
    assert DC.is_tradeable({"code": "600000", "jj_percent": 3.0}) is True
    # 首日无 T-1 → open_pct None（fail-visible 不伪装）
    assert DC.outcome_triplet(bars, "2026-11-12")["open_pct"] is None
