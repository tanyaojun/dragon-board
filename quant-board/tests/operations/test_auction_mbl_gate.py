# -*- coding: utf-8 -*-
"""MBL 竞价池门禁测试（帧并集 ∪ 09:26 冻结档 / 手动豁免 / 混合来源降为仅手动 /
不可得 unverifiable / 读失败留痕）。全离线零外呼。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import auction_mbl_gate as G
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
    """序列档/冻结档读都抛异常的假库（读失败留痕路径）。"""

    def __getitem__(self, name):
        raise RuntimeError("db down")


def _mbl_db(*, series_tabs=None, frozen_rows=None, frozen_tabs=None,
            series_frames=2):
    db = FakeDb()
    if series_tabs is not None:
        db["kpl_mbl_series"].docs[DATE] = {
            "_id": DATE,
            "frames": [{"ts": "t1", "tabs": series_tabs},
                       {"ts": "t2", "tabs": series_tabs}][:series_frames]}
    if frozen_rows is not None:
        db["kpl_morning_bidding_raw"].docs[DATE] = {
            "_id": DATE, "rows": frozen_rows, "tabs": frozen_tabs or {}}
    return db


def _row(code, srcs, name="甲股"):
    return {"code": code, "name": name, "board": "机器人",
            "selectionSources": list(srcs), "primarySource": srcs[0] if srcs else None}


def test_pool_union_series_frames_and_frozen():
    db = _mbl_db(series_tabs={"600001": ["0", "1"], "600002": ["1"]},
                 frozen_rows={"600002": {}, "600003": {}},
                 frozen_tabs={"600002": ["1", "3"]})
    pool = G.load_mbl_pool(db, DATE)
    assert pool["state"] == "ok" and pool["seriesFrameN"] == 2 and pool["frozen"]
    assert pool["codes"]["600001"] == ["0", "1"]
    assert pool["codes"]["600002"] == ["1", "3"]
    assert pool["codes"]["600003"] == ["raw"]


def test_pool_series_only_and_frozen_only():
    pool = G.load_mbl_pool(_mbl_db(series_tabs={"600001": ["0"]}), DATE)
    assert pool["state"] == "series_only" and pool["frozen"] is False
    pool = G.load_mbl_pool(_mbl_db(frozen_rows={"600003": {}}), DATE)
    assert pool["state"] == "frozen_only" and pool["codes"]["600003"] == ["raw"]


def test_pool_unverifiable_when_no_archive():
    pool = G.load_mbl_pool(_mbl_db(), DATE)
    assert pool["state"] == "unverifiable" and pool["reasons"] == ["no_mbl_archive"]


def test_pool_read_failure_leaves_trace():
    pool = G.load_mbl_pool(BrokenDb(), DATE)
    assert pool["state"] == "unverifiable"
    assert any(r.startswith("series_read_failed:") for r in pool["reasons"])
    assert any(r.startswith("frozen_read_failed:") for r in pool["reasons"])


def test_gate_keeps_pool_members_and_writes_tabs():
    pool = {"codes": {"600001": ["0"]}, "seriesFrameN": 3, "frozen": True,
            "state": "ok", "reasons": []}
    rows = [_row("600001", ["auction_push"]), _row("600009", ["manual_pick"])]
    kept, excluded, meta = G.apply_mbl_gate(rows, pool)
    assert [r["code"] for r in kept] == ["600001", "600009"]
    assert kept[0]["mblTabs"] == ["0"]
    assert excluded == [] and meta["excludedN"] == 0 and meta["poolN"] == 1


def test_gate_drops_gated_only_stock_out_of_pool():
    pool = {"codes": {"600001": ["0"]}, "seriesFrameN": 1, "frozen": False,
            "state": "series_only", "reasons": []}
    rows = [_row("600001", ["auction_push"]),
            _row("600010", ["preopen_opportunity", "tomorrow_topic"], name="乙股")]
    kept, excluded, meta = G.apply_mbl_gate(rows, pool)
    assert [r["code"] for r in kept] == ["600001"]
    assert excluded == [{"code": "600010", "name": "乙股", "board": "机器人",
                         "selectionSources": ["preopen_opportunity", "tomorrow_topic"]}]
    assert meta["state"] == "series_only" and meta["excludedN"] == 1


def test_gate_mixed_sources_downgrade_to_manual_only():
    pool = {"codes": {}, "seriesFrameN": 0, "frozen": False,
            "state": "unverifiable", "reasons": ["no_mbl_archive"]}
    rows = [_row("600011", ["auction_push", "manual_pick"], name="丙股")]
    kept, excluded, meta = G.apply_mbl_gate(rows, pool)
    assert [r["code"] for r in kept] == ["600011"]
    assert kept[0]["selectionSources"] == ["manual_pick"]
    assert kept[0]["droppedSources"] == ["auction_push"]
    assert kept[0]["primarySource"] == "manual_pick"
    assert excluded == [] and meta["state"] == "unverifiable"


def test_gate_manual_exempt_and_unverifiable_drops_all_gated():
    pool = {"codes": {}, "seriesFrameN": 0, "frozen": False,
            "state": "unverifiable", "reasons": ["no_mbl_archive"]}
    rows = [_row("600012", ["tomorrow_topic"]), _row("600013", ["manual_pick"])]
    kept, excluded, meta = G.apply_mbl_gate(rows, pool)
    assert [r["code"] for r in kept] == ["600013"]
    assert meta["excludedN"] == 1 and meta["exemptSource"] == "manual_pick"


def test_gate_reads_registry_gated_ids():
    assert G.gated_source_ids() == ASS.gated_source_ids()
    assert ASS.SOURCE_MANUAL not in G.gated_source_ids()
