# -*- coding: utf-8 -*-
"""结构锚档重估诊断合同测试：特征装配 / 分桶（含空桶）/ 单调与带内旗 /
留一日 Brier 手算对拍 / 门旗 / 未知轴中性 / 只读加载（写方法显式 raise）。
全离线零 jev 零网络零写库。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import diagnose_auction_anchor_reestimate as DG


# ── 只读假库（任何写方法/未知属性显式 raise） ───────────────────────────────

def _match(doc: dict, query: dict | None) -> bool:
    for k, v in (query or {}).items():
        val = doc.get(k)
        if isinstance(v, dict):
            for op, ov in v.items():
                if op == "$ne":
                    if not (val is not ov if ov is None else val != ov):
                        return False
                elif op == "$gte":
                    if not (val is not None and val >= ov):
                        return False
                elif op == "$lte":
                    if not (val is not None and val <= ov):
                        return False
                else:
                    raise AssertionError(f"未支持查询算子：{op}")
        elif val != v:
            return False
    return True


class ReadOnlyCol:
    """只暴露 find/find_one；其余属性访问 → AssertionError（只读护栏）。"""

    def __init__(self, docs):
        self._docs = list(docs)

    def find(self, query=None, projection=None):
        return [dict(d) for d in self._docs if _match(d, query)]

    def find_one(self, query=None, projection=None):
        for d in self._docs:
            if _match(d, query):
                return dict(d)
        return None

    def __getattr__(self, name):
        raise AssertionError(f"非只读集合方法被调用：{name}")


class FakeDb:
    def __init__(self, cols=None):
        self._cols = dict(cols or {})

    def __getitem__(self, name):
        return self._cols.setdefault(name, ReadOnlyCol([]))


def _doc(**over):
    d = {"_id": "x", "docKind": "leader", "status": "ok", "sampleOrigin": "live",
         "questionSetVersion": "vA10", "tradingDate": "2026-12-08",
         "code": "600120", "name": "甲", "board": "机器人", "auctionPct": 10.05,
         "structAnchorLevel": 5,
         "structFacts": {"high": True, "faded": False, "inPool": True,
                         "t1Active": 2, "matchPct": 10.05},
         "outcomeSealedToday": True}
    d.update(over)
    return d


def _row(**over):
    r = {"jj_amount": 2e6, "last_amount": 1e7, "amt0920": 1e7,
         "max_amount": 4e7, "circulated_value": 5e8, "end_time": "09:25:00",
         "p0925": 11.06, "pct0925": 10.05}
    r.update(over)
    return r


# ── 特征装配 ────────────────────────────────────────────────────────────────

def test_doc_features_assembly():
    boards = {"600120": ["机器人"], "600121": ["机器人"], "600122": ["机器人"]}
    pcts = {"600120": 10.05, "600121": 5.2, "600122": 2.0}
    f = DG.doc_features(_doc(), _row(), boards, pcts, {"600120"})
    # 开盘位：开盘 11.06 + 撮合 10.05% 反推前收 10.05 → 涨停价 11.06（price_derived）
    assert f["open_at_limit"] is True and f["open_src"] == "price_derived"
    assert f["consume_pct"] == 20.0 and f["absorb_thin"] is False
    assert f["follow_n"] == 1 and f["follow"] == [("600121", 5.2)]
    assert f["follow_state"] == "counted"
    assert f["follow_pool"] == 2 and f["follow_ratio"] == 0.5
    assert f["legacy_ratio_pct"] == 5.0
    assert f["broke"] is True and f["outcome"] is True
    assert f["m1"] == 5 and f["m2"] == 5
    assert f["trial_missing"] is False


def test_doc_features_unknown_axis_neutral():
    """试盘行缺档：新轴全不可判，判档只由旧锚轴决定（未知不封顶）。"""
    f = DG.doc_features(_doc(), None, {}, {}, None)
    assert f["trial_missing"] is True
    assert (f["open_at_limit"], f["open_src"]) == (True, "pct_threshold")
    assert f["consume_pct"] is None and f["absorb_thin"] is None
    assert f["follow_n"] is None and f["follow_state"] == "no_board"   # 龙头无归属
    assert f["broke"] is None
    assert f["legacy_ratio_pct"] is None
    assert f["m1"] == 5 and f["m2"] == 5
    # 撮合涨幅也缺 → 开盘位不可判且不作负证据
    f2 = DG.doc_features(_doc(auctionPct=None), None, {}, {}, set())
    assert (f2["open_at_limit"], f2["open_src"]) == (None, None)
    assert f2["broke"] is False   # zb_items 在场且不含该股 → 未炸板可判
    # 有板块归属但当日无可数撮合涨幅 → missing（与无归属分桶，均不伪装 0）
    f3 = DG.doc_features(_doc(), None, {"600120": ["机器人"]}, {}, None)
    assert f3["follow_n"] is None and f3["follow_state"] == "missing"
    assert f["follow_pool"] is None and f["follow_ratio"] is None
    assert f3["follow_pool"] is None and f3["follow_ratio"] is None


# ── 分桶 / 单调 / 带内 ──────────────────────────────────────────────────────

def test_tabulate_includes_empty_bucket():
    rows = [{"k": "a", "outcome": True}, {"k": "a", "outcome": False}]
    t = DG.tabulate(rows, lambda r: r["k"], order=("a", "b", "c"))
    assert t["a"] == {"n": 2, "sealed": 1, "rate": 50.0}
    assert t["b"] == {"n": 0, "sealed": 0, "rate": None}
    assert t["c"] == {"n": 0, "sealed": 0, "rate": None}
    # 无 order → 只出现出现过的键
    t2 = DG.tabulate(rows, lambda r: r["k"])
    assert set(t2) == {"a"}


def test_monotone_and_band_flags():
    assert DG.monotone_ok({1: 4.0, 2: 9.5, 3: 28.0, 4: 37.5, 5: 78.9}) is True
    assert DG.monotone_ok({1: 4.0, 2: 9.5, 3: 6.0, 4: 37.5, 5: 78.9}) is False
    assert DG.monotone_ok({5: 65.0}) is True
    assert DG.band_ok(5, 65.0) is True
    assert DG.band_ok(5, 60.0) is True      # −5pp 容差内
    assert DG.band_ok(5, 59.9) is False
    assert DG.band_ok(4, 66.0) is True and DG.band_ok(4, 70.1) is False
    assert DG.band_ok(1, 7.9) is True and DG.band_ok(1, 13.1) is False
    assert DG.band_ok(3, None) is False


def test_three_band_merge():
    assert DG.three_band(5) == "L5" and DG.three_band(4) == "L4"
    assert DG.three_band(3) == "LOW" and DG.three_band(1) == "LOW"
    assert DG.three_band(None) is None


# ── 留一日 Brier（手算对拍） ────────────────────────────────────────────────

def test_loo_brier_hand_computed():
    rows = [
        {"date": "D1", "outcome": True, "m1": 5},
        {"date": "D1", "outcome": False, "m1": 4},
        {"date": "D2", "outcome": True, "m1": 5},
        {"date": "D2", "outcome": False, "m1": 5},
    ]
    cand = DG.loo_brier(rows, lambda r: r["m1"])
    assert cand["n"] == 4 and cand["looDay"] is True
    # 排 D1 → L5 率=0.5（D2 一封一未封）、L4 缺级回落全样 0.5；排 D2 → L5 率=1.0（D1 L5 单封）、
    # L4 率=0.0（D1 L4 未封）；brier = (0.25 + 0.25 + 0 + 1.0) / 4
    assert cand["brier"] == pytest.approx(0.375, abs=1e-4)
    base = DG.loo_brier(rows, lambda r: None)
    assert base["brier"] == pytest.approx(0.25, abs=1e-4)
    fixed = {5: 0.789, 4: 0.375, 3: 0.28, 2: 0.095, 1: 0.049}
    anchor = DG.loo_brier(rows, lambda r: r["m1"], fixed_rates=fixed)
    exp = ((1 - 0.789) ** 2 + 0.375 ** 2 + (1 - 0.789) ** 2 + 0.789 ** 2) / 4
    assert anchor["brier"] == pytest.approx(exp, abs=1e-4)
    assert DG.loo_brier([], lambda r: None)["brier"] is None


# ── 门旗 ────────────────────────────────────────────────────────────────────

def test_sector_gate():
    rows = ([{"date": "D1", "follow_n": 0, "outcome": True}] * 3
            + [{"date": "D1", "follow_n": 0, "outcome": False}] * 7
            + [{"date": "D1", "follow_n": 1, "outcome": True}] * 8
            + [{"date": "D1", "follow_n": 1, "outcome": False}] * 2)
    g = DG.sector_gate(rows)
    assert g["pass"] is True and g["gapPp"] == 50.0
    assert g["follow0"]["rate"] == 30.0 and g["followGe1"]["rate"] == 80.0
    g_bad = DG.sector_gate([{"date": "D1", "follow_n": 0, "outcome": True},
                            {"date": "D1", "follow_n": 1, "outcome": False}])
    assert g_bad["pass"] is False and g_bad["gapPp"] == -100.0
    g_none = DG.sector_gate([{"date": "D1", "follow_n": None, "outcome": True}])
    assert g_none["pass"] is False and g_none["gapPp"] is None
    assert g_none["perDay"] == ["D1 0只:0/0 ≥1只:0/0"]


def test_high_and_low_gates():
    rates = {1: 4.0, 2: 9.0, 3: 20.0, 4: 40.0, 5: 80.0}
    assert DG.high_gate(rates)["pass"] is True
    assert DG.low_gate(rates)["pass"] is True
    assert DG.high_gate({1: 4.0, 2: 9.0, 3: 20.0, 4: 40.0, 5: 70.0})["pass"] is False
    assert DG.high_gate({1: 4.0, 2: 9.0, 3: 20.0, 4: 30.0, 5: 80.0})["pass"] is False
    assert DG.high_gate({5: 80.0})["pass"] is False          # L4 缺 → 不可判
    assert DG.low_gate({1: 4.0, 2: 9.0, 3: 6.0, 4: 40.0, 5: 80.0})["pass"] is False
    assert DG.low_gate({1: 4.0, 2: 9.0, 3: 20.0, 5: 80.0})["pass"] is False  # L4 缺


# ── 只读加载主链 ────────────────────────────────────────────────────────────

def _fake_db():
    labels = [
        _doc(),
        _doc(_id="y", tradingDate="2026-12-09", code="600121", name="乙",
             outcomeSealedToday=False, structAnchorLevel=4,
             structFacts={"high": True, "faded": True, "inPool": True,
                          "t1Active": 1, "matchPct": 9.0}, auctionPct=9.0),
        _doc(_id="z", tradingDate="2026-12-08", code="600130", name="丙",
             outcomeSealedToday=False, structAnchorLevel=2,
             structFacts={"high": False, "faded": False, "inPool": True,
                          "t1Active": 1, "matchPct": 3.0}, auctionPct=3.0),
        _doc(_id="unsettled", tradingDate="2026-12-08", code="002641", name="丁",
             outcomeSealedToday=None, structAnchorLevel=2,
             structFacts={"high": False, "faded": False, "inPool": True,
                          "t1Active": 0, "matchPct": 1.0}, auctionPct=1.0),
        _doc(_id="ex", tradingDate="2026-12-17", code="002641", name="丁",
             outcomeSealedToday=None, structAnchorLevel=2,
             structFacts={"high": False, "faded": False, "inPool": True,
                          "t1Active": 0, "matchPct": 1.0}, auctionPct=1.0),
    ]
    frozen = [
        {"_id": "2026-12-07", "rows": {}},
        {"_id": "2026-12-08", "rows": {"600120": _row(), "600121": _row(),
                                       "600130": _row(p0925=10.5, pct0925=3.0)}},
        {"_id": "2026-12-09", "rows": {}},
    ]
    daban = [{"_id": "2026-12-08", "items": [{"stock_id": "600120",
                                              "pool_state": "sealed"}],
              "zb_items": [{"stock_id": "600120"}]}]
    return FakeDb({"hotlist_jev_auction_leader_labels": ReadOnlyCol(labels),
                   "kpl_auction_trial_frozen": ReadOnlyCol(frozen),
                   "kpl_daban_pool": ReadOnlyCol(daban)})


def _fake_attr(db, rows, date=None):
    return {c: {"board": "机器人", "boardBridge": [], "boardHist": [],
                "labelGroups": []} for c in (rows or {})}


def test_run_diagnosis_attribution_caliber_own_day_rows_prev_date():
    """归属口径=生产 _trial_peer_payloads：rows=打标当日试盘行，date=前一冻结日
    （labelGroups 口径，无前日回退当日）。假归属函数记录入参断言。"""
    calls: list[tuple[str | None, list[str]]] = []

    def rec_attr(db, rows, date=None):
        calls.append((date, sorted(rows)))
        return {c: {"board": "机器人", "boardBridge": [], "boardHist": [],
                    "labelGroups": []} for c in rows}

    DG.run_diagnosis(_fake_db(), attribution_fn=rec_attr)
    # 原料日轴 = 已结算打标日（12-08 / 12-09）∪ 案例日（12-17）：各归属一次，
    # rows=当日试盘行，date=前一冻结日
    assert calls == [("2026-12-07", ["600120", "600121", "600130"]),   # 12-08：当日行+前日
                     ("2026-12-08", []),                              # 12-09：当日无 rows
                     ("2026-12-09", [])]                              # 12-17 案例日：前日=12-09


def test_run_diagnosis_read_only_and_counts():
    rep = DG.run_diagnosis(_fake_db(), attribution_fn=_fake_attr)
    # 未结算档不入率表；已结算 3 份
    assert rep["nDocs"] == 3 and rep["nSettled"] == 3
    assert rep["window"]["dataStart"] == "2026-12-08"
    assert rep["nTrialMissing"] == 1          # 12-09 冻结档无 rows
    assert [f["code"] for f in rep["docs"]] == ["600120", "600130", "600121"]
    # 案例节只收固定名单（2026-12-17 002641 未结算档在场即收，不入率表）
    assert len(rep["examples"]) == 1 and rep["examples"][0]["outcome"] is None
    assert rep["examples"][0]["code"] == "002641"
    # 只读护栏在 ReadOnlyCol.__getattr__ 上：主链跑完即证明零写调用


def test_run_diagnosis_board_attribution_failure_visible():
    """归属函数异常 → 计数留痕不阻断。"""

    def bad_attr(db, rows, date=None):
        raise RuntimeError("boom")

    rep = DG.run_diagnosis(_fake_db(), attribution_fn=bad_attr)
    assert rep["attributionErrors"] and "RuntimeError" in rep["attributionErrors"][0]
    assert rep["nSettled"] == 3
    # 归属全失败 → 跟风不可判（不伪装 0）
    assert all(f["follow_n"] is None for f in rep["docs"])


def test_broke_cell_net_sealed():
    """净封=封板且未炸；未封未炸=未封板且未炸；broke 缺位行不计炸板率分母。"""
    rows = [{"outcome": True, "broke": False}, {"outcome": True, "broke": True},
            {"outcome": False, "broke": False}, {"outcome": None, "broke": True},
            {"outcome": False, "broke": None}]
    c = DG.broke_cell(rows)
    assert c["netSealed"] == 1 and c["unsealedUnbroke"] == 1
    assert c["brokeN"] == 4 and c["brokeRate"] == 50.0


def test_sector_gate_per_day():
    """G-sector 附逐日稳健性行：0只:a/b ≥1只:c/d（a=0只封板数、b=0只只数）。"""
    rows = [{"date": "D1", "follow_n": 0, "outcome": True},
            {"date": "D1", "follow_n": 0, "outcome": False},
            {"date": "D1", "follow_n": 1, "outcome": True},
            {"date": "D2", "follow_n": 1, "outcome": False},
            {"date": "D2", "follow_n": None, "outcome": True}]
    g = DG.sector_gate(rows)
    assert g["perDay"] == ["D1 0只:1/2 ≥1只:1/1", "D2 0只:0/0 ≥1只:0/1"]


def test_report_tables_from_fake_data():
    rep = DG.run_diagnosis(_fake_db(), attribution_fn=_fake_attr)
    assert rep["sanity"]["open"]["涨停价开盘"]["n"] == 1        # 600120 旧 L5（price_derived 判到涨停价）
    assert rep["highRegion"]["open"]["未到"]["n"] == 1          # 600121 旧 L4（pct 兜底 9.0 < 9.8）
    m1 = rep["candidates"]["M1"]
    assert set(m1["cells"]) == {5, 4, 2}   # L5 无封顶维持 5；L4 below_limit 封顶仍 4；低位区不动
    assert m1["noLevel"] == 0
    assert rep["proposed"]["M1"]["5"]["n"] == 1
    # M4 = M1 + 封单不稳封顶；假数据重建倍数 1.0（low）不触发 → 与 M1 逐格相同
    assert rep["candidates"]["M4"]["cells"] == m1["cells"]
    assert rep["gates"]["G_high_M4"]["pass"] is rep["gates"]["G_high_M1"]["pass"]
    assert rep["brier"]["M4_three_band"]["n"] == 3
    assert rep["proposed"]["M1"]["5"]["n"] + rep["proposed"]["M1"]["4"]["n"] \
        + rep["proposed"]["M1"]["2"]["n"] == 3
    # 跟风表三态分桶（600120 当日归属可数 1 只；600121 当日无 rows → no_board）；
    # 600130 旧 L2 只进低位区切分（同板高开 2 只 → ≥1）
    assert rep["highRegion"]["follow"]["1–2"]["n"] == 1
    assert rep["highRegion"]["follow"]["无板块归属(no_board)"]["n"] == 1
    assert rep["lowCuts"]["follow"]["≥1"]["n"] == 1
    joint = rep["highRegion"]["joint"]
    assert joint["涨停价开盘×承接厚×跟风≥1"]["n"] == 1
    assert joint["未到×承接不可判×跟风无板块归属(no_board)"]["n"] == 1
    assert len(joint) == 2
    assert rep["lowCuts"]["pool"]["榜内"]["n"] == 1
    assert rep["lowCuts"]["pct"]["2–3.5"]["n"] == 1
    assert rep["examples"][0]["follow_state"] == "no_board"
