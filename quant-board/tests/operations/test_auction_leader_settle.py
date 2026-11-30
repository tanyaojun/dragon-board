# -*- coding: utf-8 -*-
"""竞价龙头结局结算单源测试（write-behind 触发/可结算门/双缺不写；全 mock 零网络）。"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import auction_leader_settle as SL

CST = timezone(timedelta(hours=8))


class FakeCol:
    def __init__(self):
        self.docs: dict = {}

    def find(self, query=None, projection=None):
        def match(d):
            for k, v in (query or {}).items():
                if d.get(k) != v:
                    return False
            return True
        return iter([dict(d) for d in self.docs.values() if match(d)])

    def count_documents(self, query=None):
        return sum(1 for _ in self.find(query))

    def update_one(self, flt, update, upsert=False):
        d = self.docs.get(flt["_id"])
        if d is not None:
            d.update(update.get("$set") or {})


class FakeDb:
    def __init__(self):
        self.cols: dict[str, FakeCol] = {}
        self.pool_docs: dict = {}

    def __getitem__(self, name):
        if name == "kpl_daban_pool":
            return _PoolCol(self.pool_docs)
        return self.cols.setdefault(name, FakeCol())


class _PoolCol:
    def __init__(self, docs):
        self.docs = docs

    def find_one(self, query, projection=None):
        d = self.docs.get(query.get("_id"))
        if d is None:
            return None
        return {"_id": d["_id"], **{k: v for k, v in d.items() if k != "_id"}}


@pytest.fixture()
def env(monkeypatch):
    db = FakeDb()
    labels = db["hotlist_jev_auction_leader_labels"]
    labels.docs["2026-11-27:600001"] = {
        "_id": "2026-11-27:600001", "tradingDate": "2026-11-27",
        "docKind": "leader", "code": "600001", "outcomeSealedToday": None}
    labels.docs["2026-11-27:600002"] = {
        "_id": "2026-11-27:600002", "tradingDate": "2026-11-27",
        "docKind": "leader", "code": "600002", "outcomeSealedToday": None}
    db.pool_docs["2026-11-27"] = {
        "_id": "2026-11-27",
        "items": [{"stock_id": "600001", "pool_state": "sealed"},
                  {"stock_id": "600003", "pool_state": "sealed"}]}
    # THS 缺源（sealed_and_info 返回 None 集合）→ 单源 pool 口径
    monkeypatch.setattr(SL, "sealed_and_info", lambda db_, d: (None, {}, {}))
    return db, labels


def test_write_outcome_pool_single_source(env):
    db, labels = env
    res = SL.write_outcome(db, "2026-11-27")
    assert res["settled"] == 2 and res["poolAvailable"] and not res["thsAvailable"], \
        f"res={res}"
    assert labels.docs["2026-11-27:600001"]["outcomeSealedToday"] is True
    assert labels.docs["2026-11-27:600002"]["outcomeSealedToday"] is False
    assert labels.docs["2026-11-27:600002"]["outcomeSource"] == "daban_pool"


def test_settle_pending_dates_due_gate(env):
    """历史日随时可结算；当日仅 ≥16:00（池档收全）可结算；已结算日零动作。"""
    db, labels = env
    now = datetime(2026, 11, 28, 10, 0, tzinfo=CST)
    out = SL.settle_pending_dates(db, {"2026-11-27", "2026-11-28"}, now=now,
                                  today="2026-11-28")
    assert out["settledDates"] == ["2026-11-27"]   # 历史日不过当日门
    assert out["skippedNotDueN"] == 1              # 当日 11-28 <16:00 不可结算
    assert labels.docs["2026-11-27:600001"]["outcomeSealedToday"] is True
    assert labels.docs["2026-11-27:600002"]["outcomeSealedToday"] is False

    now2 = datetime(2026, 11, 28, 16, 0, tzinfo=CST)
    out2 = SL.settle_pending_dates(db, {"2026-11-27", "2026-11-28"}, now=now2,
                                   today="2026-11-28")
    assert out2["settledDates"] == [] and out2["skippedNoPendingN"] == 2


def test_settle_pending_dates_dual_source_missing_keeps_pending(env, monkeypatch):
    """pool/THS 双缺日不写（保留待结算，fail-visible）。"""
    db, labels = env
    db.pool_docs.clear()
    now = datetime(2026, 11, 28, 16, 0, tzinfo=CST)
    out = SL.settle_pending_dates(db, {"2026-11-27"}, now=now, today="2026-11-28")
    assert out["settledDates"] == []
    assert labels.docs["2026-11-27:600001"]["outcomeSealedToday"] is None


def test_today_settleable_after_gate_only():
    from datetime import time as _t
    assert SL._TODAY_SETTLEABLE_AFTER == _t(16, 0)
