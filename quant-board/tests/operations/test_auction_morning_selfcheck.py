# -*- coding: utf-8 -*-
"""竞价链早盘自检测试（纯假库，零网络零 jev）。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import auction_morning_selfcheck as S

DATE = "2026-11-26"


def _base_ts() -> int:
    from datetime import datetime, timezone, timedelta
    _CST = timezone(timedelta(hours=8))
    return int(datetime(2026, 11, 26, 9, 15, 0, tzinfo=_CST).timestamp())


class FakeCol:
    def __init__(self, docs: list[dict]):
        self.docs = docs

    def find_one(self, q, projection=None):
        key = q.get("_id")
        if key is not None:
            return next((d for d in self.docs if d.get("_id") == key), {})
        date = q.get("date")
        return next((d for d in self.docs if d.get("date") == date), {})

    def find(self, q, projection=None):
        date = q.get("date")
        return iter([d for d in self.docs if d.get("date") == date])


class FakeDb:
    def __init__(self, cols: dict[str, list[dict]]):
        self._cols = cols

    def __getitem__(self, name):
        return FakeCol(self._cols.get(name, []))


def _good_db() -> FakeDb:
    base = _base_ts()
    ticks = [{"date": DATE, "ts": base + i * 30, "it": []} for i in range(24)]
    frame = {"ts": f"{DATE}T09:26:33+08:00", "n_rows": 222,
             "tabCounts": {"0": 147, "1": 105}}
    return FakeDb({
        "kpl_bidding_series": ticks,
        "kpl_mbl_series": [{"_id": DATE, "frames": [frame]}],
        "kpl_morning_bidding_raw": [{"_id": DATE, "state": "ok", "n_rows": 222}],
        "kpl_auction_matched": [{"_id": DATE, "rows": {"600814": {"pct": 10.06}},
                                 "supplement_rows": {"000011": {}}}],
        "kpl_auction_trial_frozen": [{"_id": DATE, "rows": {
            f"60010{i}": {"pct0925": 5.0} for i in range(4)}}],
        "hotlist_jev_auction_leader_selections": [
            {"date": DATE, "slot": "s0925", "frozenAt": "t", "selection": {}}],
        "hotlist_jev_auction_open_check": [
            {"_id": f"{DATE}:meta", "slots": {t: {"state": "ok", "n_ok": 9}
                                              for t in ("09:30:05", "09:30:35", "09:31:05")}}],
    })


def test_all_green():
    out = S.run_morning_selfcheck(_good_db(), DATE)
    assert out["ok"] is True and len(out["checks"]) == len(S.CHECKS)
    assert all(c["state"] == "ok" for c in out["checks"])


def test_missing_matched_fails_chain():
    db = _good_db()
    db._cols["kpl_auction_matched"] = []
    out = S.run_morning_selfcheck(db, DATE)
    assert out["ok"] is False
    m = next(c for c in out["checks"] if c["name"] == "auction_matched")
    assert m["state"] == "missing"


def test_poisoned_frozen_disclosed():
    db = _good_db()
    db._cols["kpl_auction_trial_frozen"] = [
        {"_id": DATE, "rows": {"600814": {"pct0925": None}}}]
    out = S.run_morning_selfcheck(db, DATE)
    t = next(c for c in out["checks"] if c["name"] == "trial_frozen")
    assert t["state"] == "poisoned", "全 None 冻结档必须点名，不伪装 ok"
    assert "删除冻结档重建" in t["detail"]


def test_tick_gap_disclosed():
    db = _good_db()
    db._cols["kpl_bidding_series"] = [
        {"date": DATE, "ts": _base_ts()}]   # 仅 09:15 一分钟档
    out = S.run_morning_selfcheck(db, DATE)
    t = next(c for c in out["checks"] if c["name"] == "bidding_ticks")
    assert t["state"] == "gapped" and "缺分钟档" in t["detail"]
