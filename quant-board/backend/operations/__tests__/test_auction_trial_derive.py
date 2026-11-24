# -*- coding: utf-8 -*-
"""derive_trial_rows_from_series 连板字段 join（kpl_daban_pool lane=bid pos9 state）。

- 试盘行 state=同日 bid 通道日档单源 join（与试盘序列同源 pid8）；
- bid 日档缺席/无该股 → state=None 透出（前端 '--' 披露），不伪装、不阻断主行。

pytest 纪律：零外呼零真实采集（load_bidding_series monkeypatch，db 全假库）。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone as _tz

import pytest

from backend.operations.auction_trial_derive import derive_trial_rows_from_series

_DATE = "2026-11-20"
_CST = _tz(timedelta(hours=8))


def _epoch(h: int, m: int) -> float:
    return datetime(2026, 11, 20, h, m, tzinfo=_CST).timestamp()


class _FakeColl:
    """最小假集合：_id 等值直查 + 通用扫描（$lt/$exists/$gte 同 archiver 假库语义）。"""

    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}

    def find_one(self, q: dict, projection=None, sort=None) -> dict | None:
        if set(q) == {"_id"}:
            row = self.rows.get(q["_id"])
            return dict(row) if row else None
        for row in self.rows.values():
            ok = True
            for f, c in q.items():
                v = row.get(f)
                if isinstance(c, dict):
                    if "$lt" in c and not (v is not None and str(v) < str(c["$lt"])):
                        ok = False
                    elif "$exists" in c and (v is not None) != bool(c["$exists"]):
                        ok = False
                    elif "$gte" in c and not (v is not None and str(v) >= str(c["$gte"])):
                        ok = False
                elif v != c:
                    ok = False
                if not ok:
                    break
            if ok:
                return dict(row)
        return None

    def find(self, q: dict | None = None, projection=None) -> list[dict]:
        out = []
        for row in self.rows.values():
            ok = True
            for f, c in (q or {}).items():
                if row.get(f) != c:
                    ok = False
                    break
            if ok:
                out.append(dict(row))
        return out


class _FakeDb:
    def __init__(self) -> None:
        self._colls: dict[str, _FakeColl] = {}

    def __getitem__(self, name: str) -> _FakeColl:
        if name not in self._colls:
            self._colls[name] = _FakeColl()
        return self._colls[name]


def _ticks() -> list[dict]:
    return [
        {"ts": _epoch(9, 16), "it": [{"s": "000001", "zt_buy_amount": 20_000_000.0,
                                      "bidding_pct": 5.0, "price": 10.0}]},
        {"ts": _epoch(9, 18), "it": [{"s": "000001", "zt_buy_amount": 30_000_000.0,
                                      "bidding_pct": 6.0, "price": 10.1}]},
    ]


@pytest.fixture
def derive_env(monkeypatch):
    monkeypatch.setattr("backend.services.kpl_daban_archiver.load_bidding_series",
                        lambda db, date, **kw: {"ticks": _ticks()})
    return _FakeDb()


def test_state_joined_from_bid_lane(derive_env):
    derive_env["kpl_daban_pool"].rows[_DATE] = {
        "_id": _DATE,
        "bid_items": [{"stock_id": "000001", "plate": "机器人", "state": "2连板"}]}
    rows, meta = derive_trial_rows_from_series(derive_env, _DATE)
    assert meta.get("state") == "ok"
    assert rows["000001"]["state"] == "2连板"


def test_state_absent_disclosed_when_bid_archive_missing(derive_env):
    rows, meta = derive_trial_rows_from_series(derive_env, _DATE)
    assert meta.get("state") == "ok"
    # bid 日档无档：主行仍在（委买额可见即入宇宙），state=None 缺位披露不伪装
    assert rows["000001"]["last_amount"] is not None
    assert rows["000001"]["state"] is None
