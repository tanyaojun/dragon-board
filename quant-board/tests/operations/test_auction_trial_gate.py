# -*- coding: utf-8 -*-
"""试盘池门禁测试（试盘冻结档 ∪ 序列在库观测派生 / 手动豁免 / 混合来源降为
仅手动 / 不可得 unverifiable / 读失败留痕）。全离线零外呼。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import auction_trial_gate as G
from backend.operations import auction_selection_sources as ASS

DATE = "2026-12-03"


class FakeCol:
    def __init__(self):
        self.docs: dict = {}

    def find_one(self, query, projection=None):
        return self.docs.get(query.get("_id"))


class FakeDb:
    def __init__(self):
        self.cols: dict[str, FakeCol] = {}

    def __getitem__(self, name):
        return self.cols.setdefault(name, FakeCol())


class BrokenDb:
    """冻结档读抛异常的假库（读失败留痕路径）。"""

    def __getitem__(self, name):
        raise RuntimeError("db down")


def _trial_db(*, frozen_rows=None):
    db = FakeDb()
    if frozen_rows is not None:
        db["kpl_auction_trial_frozen"].docs[DATE] = {"_id": DATE, "rows": frozen_rows}
    return db


def _row(code, srcs, name="甲股"):
    return {"code": code, "name": name, "board": "机器人",
            "selectionSources": list(srcs), "primarySource": srcs[0] if srcs else None}


def _load(db, monkeypatch, derived_rows=None, derived_state=None):
    if derived_rows is not None:
        import backend.operations.auction_trial_derive as TD
        monkeypatch.setattr(TD, "derive_trial_rows_from_series",
                            lambda db_, d: (derived_rows, derived_state or {"state": "ok"}))
    return G.load_trial_pool(db, DATE)


def test_pool_union_frozen_and_derived(monkeypatch):
    db = _trial_db(frozen_rows={"600002": {}, "600003": {}})
    pool = _load(db, monkeypatch, derived_rows={"600001": {}, "600002": {}})
    assert pool["state"] == "ok" and pool["frozenPresent"] and pool["derivedRowN"] == 2
    assert pool["codes"] == {"600001", "600002", "600003"}


def test_pool_frozen_only_and_derived_only(monkeypatch):
    pool = _load(_trial_db(frozen_rows={"600003": {}}), monkeypatch,
                 derived_rows={}, derived_state={"state": "absent",
                                                 "reason": "no_series_archive"})
    assert pool["state"] == "frozen_only" and "600003" in pool["codes"]
    assert any(r.startswith("derived:") for r in pool["reasons"])
    pool = _load(_trial_db(), monkeypatch, derived_rows={"600001": {}})
    assert pool["state"] == "derived_only" and pool["codes"] == {"600001"}


def test_pool_unverifiable_when_no_archive(monkeypatch):
    pool = _load(_trial_db(), monkeypatch, derived_rows={})
    assert pool["state"] == "unverifiable"
    assert any(r.startswith("derived:") or r == "no_trial_pool_archive"
               for r in pool["reasons"])


def test_pool_frozen_present_but_empty_means_no_members(monkeypatch):
    """试盘冻结档在场但空 = 派生档证实当日无试盘池成员（非不可判）。"""
    pool = _load(_trial_db(frozen_rows={}), monkeypatch, derived_rows={})
    assert pool["state"] == "frozen_only" and pool["codes"] == set()


def test_pool_read_failure_leaves_trace(monkeypatch):
    pool = G.load_trial_pool(BrokenDb(), DATE)
    assert pool["state"] == "unverifiable"
    assert any(r.startswith("frozen_read_failed:") for r in pool["reasons"])
    # 派生层自带异常捕获 → 以结构化 reason 留痕（而非异常冒泡）
    assert any(r.startswith("derived:") for r in pool["reasons"])


def test_gate_keeps_pool_members():
    pool = {"codes": {"600001"}, "frozenPresent": True, "derivedRowN": 3,
            "state": "ok", "reasons": []}
    rows = [_row("600001", ["auction_push"]), _row("600009", ["manual_pick"])]
    kept, excluded, meta = G.apply_trial_gate(rows, pool)
    assert [r["code"] for r in kept] == ["600001", "600009"]
    assert excluded == [] and meta["excludedN"] == 0 and meta["poolN"] == 1


def test_gate_drops_gated_only_stock_out_of_pool():
    pool = {"codes": {"600001"}, "frozenPresent": False, "derivedRowN": 1,
            "state": "derived_only", "reasons": []}
    rows = [_row("600001", ["auction_push"]),
            _row("600010", ["preopen_opportunity", "tomorrow_topic"], name="乙股")]
    kept, excluded, meta = G.apply_trial_gate(rows, pool)
    assert [r["code"] for r in kept] == ["600001"]
    assert excluded == [{"code": "600010", "name": "乙股", "board": "机器人",
                         "selectionSources": ["preopen_opportunity", "tomorrow_topic"]}]
    assert meta["state"] == "derived_only" and meta["excludedN"] == 1


def test_gate_mixed_sources_downgrade_to_manual_only():
    pool = {"codes": set(), "frozenPresent": False, "derivedRowN": 0,
            "state": "unverifiable", "reasons": ["no_trial_pool_archive"]}
    rows = [_row("600011", ["auction_push", "manual_pick"], name="丙股")]
    kept, excluded, meta = G.apply_trial_gate(rows, pool)
    assert [r["code"] for r in kept] == ["600011"]
    assert kept[0]["selectionSources"] == ["manual_pick"]
    assert kept[0]["droppedSources"] == ["auction_push"]
    assert kept[0]["primarySource"] == "manual_pick"
    assert excluded == [] and meta["state"] == "unverifiable"


def test_gate_manual_exempt_and_unverifiable_drops_all_gated():
    pool = {"codes": set(), "frozenPresent": False, "derivedRowN": 0,
            "state": "unverifiable", "reasons": ["no_trial_pool_archive"]}
    rows = [_row("600012", ["tomorrow_topic"]), _row("600013", ["manual_pick"])]
    kept, excluded, meta = G.apply_trial_gate(rows, pool)
    assert [r["code"] for r in kept] == ["600013"]
    assert meta["excludedN"] == 1 and meta["exemptSource"] == "manual_pick"


def test_gate_reads_registry_gated_ids():
    assert G.gated_source_ids() == ASS.gated_source_ids()
    assert ASS.SOURCE_MANUAL not in G.gated_source_ids()


def test_gate_first_board_source_gated_like_other_auto_sources():
    """首板源同明天源受试盘池门禁：池外单源行剔除不投喂；池内保留；与手动同股时
    降为仅手动（被剔来源披露）。"""
    assert ASS.SOURCE_FIRST_BOARD in G.gated_source_ids()
    pool = {"codes": {"600001"}, "frozenPresent": True, "derivedRowN": 1,
            "state": "ok", "reasons": []}
    rows = [_row("600001", [ASS.SOURCE_FIRST_BOARD]),
            _row("600012", [ASS.SOURCE_FIRST_BOARD], name="乙股"),
            _row("600013", [ASS.SOURCE_FIRST_BOARD, "manual_pick"], name="丙股")]
    kept, excluded, meta = G.apply_trial_gate(rows, pool)
    assert [r["code"] for r in kept] == ["600001", "600013"]
    assert kept[1]["selectionSources"] == ["manual_pick"]
    assert kept[1]["droppedSources"] == [ASS.SOURCE_FIRST_BOARD]
    assert [e["code"] for e in excluded] == ["600012"] and meta["excludedN"] == 1


# ── 一字板闸（2026-12-08 用户裁决）────────────────────────────────────────

def test_open_lock_predicate():
    """一字板判定（公告函数）：竞价涨幅==开盘涨幅（容差仅吸浮点表示差）→ True；
    一个 tick 价差 / 任一涨幅缺席或非数值 → False（不可判不剔，不得把缺数当成相等）。"""
    assert G.is_auction_open_lock(10.02, 10.02) is True
    assert G.is_auction_open_lock(9.98, 9.980000000001) is True   # 容差内=相等
    assert G.is_auction_open_lock(9.98, 9.99) is False            # 一个 tick ≠ 一字板
    assert G.is_auction_open_lock(10.02, None) is False
    assert G.is_auction_open_lock(None, 10.02) is False
    assert G.is_auction_open_lock(None, None) is False
    assert G.is_auction_open_lock("abc", 1.0) is False
    assert G.is_auction_open_lock(10.02, float("nan")) is False


def test_open_lock_gate_excludes_and_discloses():
    """一字板闸：一字板股剔除并逐股披露（涨幅随披露）；含手动源的行豁免
    （manualExemptN）；涨幅缺席/试盘行缺席股不可判保留（unjudgedN）；
    试盘行整缺席 → state 显式披露（不伪装通过也不误剔）。"""
    rows = [_row("600001", [ASS.SOURCE_FIRST_BOARD]),
            _row("600002", ["manual_pick"], name="乙股"),
            _row("600003", [ASS.SOURCE_FIRST_BOARD], name="丙股"),
            _row("600004", ["manual_pick"], name="丁股")]
    trial = {"600001": {"pct0915": 10.02, "pct0925": 10.02},
             "600002": {"pct0915": 5.1, "pct0925": 7.0},
             "600003": {"pct0915": 3.0}}   # pct0925 缺 → 不可判
    kept, excluded, meta = G.apply_open_lock_gate(rows, trial)
    assert [r["code"] for r in kept] == ["600002", "600003", "600004"]
    assert meta["excludedN"] == 1 and meta["excluded"] == [
        {"code": "600001", "name": "甲股", "jjPct": 10.02, "openPct": 10.02}]
    assert meta["unjudgedN"] == 1 and meta["keptN"] == 3 and meta["state"] == "ok"
    # 手动勾选的一字板股豁免（含手动源混合行同样豁免），manualExemptN 披露
    rows2 = [_row("600001", [ASS.SOURCE_FIRST_BOARD], name="一字板甲"),
             _row("600005", ["manual_pick"], name="手动一字板"),
             _row("600006", [ASS.SOURCE_FIRST_BOARD, "manual_pick"], name="混合一字板")]
    trial2 = {"600001": {"pct0915": 10.02, "pct0925": 10.02},
              "600005": {"pct0915": 10.02, "pct0925": 10.02},
              "600006": {"pct0915": 10.02, "pct0925": 10.02}}
    kept2, excluded2, meta2 = G.apply_open_lock_gate(rows2, trial2)
    assert [r["code"] for r in kept2] == ["600005", "600006"]
    assert meta2["excludedN"] == 1 and meta2["manualExemptN"] == 2
    # 试盘行整缺席：全数不可判保留，state 显式披露（不伪装通过也不误剔；
    # 手动行豁免不计入 unjudged）
    kept3, excluded3, meta3 = G.apply_open_lock_gate(rows, None)
    assert len(kept3) == 4 and excluded3 == []
    assert meta3["state"] == "trial_rows_absent" and meta3["unjudgedN"] == 2
    assert meta3["manualExemptN"] == 2
