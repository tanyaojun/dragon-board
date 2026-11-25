# -*- coding: utf-8 -*-
"""kpl_plate_bidding_archiver 单测（上游 GetBKJJBL 无历史归档 → 自建日档合同）。

口径：archive-on-read + 交易日 09:26 扫盘/09:36 补漏；档内重过滤/重排序/翻页；
pytest 纪律：全部注入假库/假 settings，不发真实 HTTP、不触真实 Mongo。
"""
from datetime import datetime

import pytest

from backend.services import kpl_plate_bidding as svc
from backend.services import kpl_plate_bidding_archiver as arc
from backend.snapshot_collector.trading_calendar import TZ_SHANGHAI


class _FakeCollection:
    def __init__(self) -> None:
        self.rows: dict[str, dict] = {}

    def update_one(self, q, update, upsert=False):
        assert "_id" not in update["$set"], "$set 不得改写 _id"
        row = self.rows.setdefault(q["_id"], {"_id": q["_id"]}) if upsert \
            else self.rows.get(q["_id"])
        assert upsert or row is not None
        row.update(update["$set"])

    def find_one(self, q, sort=None):
        row = self.rows.get(q["_id"])
        return dict(row) if row else None

    def find(self, q=None):
        out = []
        for row in self.rows.values():
            if all(row.get(k) == v for k, v in (q or {}).items()):
                out.append(dict(row))
        return out


class _FakeDB(dict):
    def __getitem__(self, key):
        if key not in self:
            dict.__setitem__(self, key, _FakeCollection())
        return dict.__getitem__(self, key)


class _FakeSettings:
    storage_backend = "mongodb"


def _payload(**over):
    p = {"ok": True, "plate_id": "801045", "day": "2026-12-01", "state": 1,
         "items": [{"stock_id": "002728", "name": "特一药业", "bid_amount": 1_500_000,
                    "bid_ratio": 3.52, "bid_pct": 2.9, "pct": 2.9, "bid_net": 1_000_000,
                    "bid_turnover": 0.85, "real_float": 4_200_000_000,
                    "plate": "医药", "label_type": 1, "gang_name": "北向", "boards": "2"},
                   {"stock_id": "600436", "name": "片仔癀", "bid_amount": 8_500_000,
                    "bid_ratio": 3.13, "bid_pct": 0.19, "pct": 0.19, "bid_net": -50_000,
                    "bid_turnover": 0.12, "real_float": 12_000_000_000,
                    "plate": "医药", "label_type": 0, "gang_name": "", "boards": ""}],
         "vip_locked": False, "filter": 0, "type": 1, "order": 1, "index": 0,
         "count": 200}
    p.update(over)
    return p


@pytest.fixture()
def db():
    return _FakeDB()


class TestArchiveSnapshot:
    def test_upsert_fields_and_first_ts_kept(self, db):
        t1 = datetime(2026, 12, 1, 9, 25, 10, tzinfo=TZ_SHANGHAI)
        arc.archive_stock_snapshot(db, "2026-12-01", "801045", _payload(), now=t1)
        t2 = datetime(2026, 12, 1, 9, 26, 40, tzinfo=TZ_SHANGHAI)
        p2 = _payload(items=_payload()["items"][:1])
        arc.archive_stock_snapshot(db, "2026-12-01", "801045", p2, now=t2)
        row = arc.load_stock_day(db, "2026-12-01", "801045")
        assert row["first_ts"] == t1.isoformat(timespec="seconds")
        assert row["last_ts"] == t2.isoformat(timespec="seconds")
        assert row["fetch_count"] == 2
        assert len(row["items"]) == 1 and row["items"][0]["stock_id"] == "002728"

    def test_empty_items_still_archived_as_empty_day(self, db):
        """空 List 也可落档（空=终值无个股，回放时不误判缺档）。"""
        arc.archive_stock_snapshot(db, "2026-12-01", "801159", _payload(items=[]))
        row = arc.load_stock_day(db, "2026-12-01", "801159")
        assert row is not None and row["items"] == []

    def test_missing_day_returns_none(self, db):
        assert arc.load_stock_day(db, "2026-12-02", "801045") is None


class TestArchiveQuery:
    def test_filter_thresholds(self, db):
        rows = arc._apply_archive_query(_payload()["items"], 2, 1, 1, 0, 30)
        assert [r["stock_id"] for r in rows] == ["600436"]  # 仅 >300万

    def test_sort_desc_order1(self, db):
        rows = arc._apply_archive_query(_payload()["items"], 0, 3, 1, 0, 30)
        assert rows[0]["stock_id"] == "600436"  # 竞价金额降序

    def test_pagination(self, db):
        rows = arc._apply_archive_query(_payload()["items"], 0, 1, 1, 1, 1)
        assert [r["stock_id"] for r in rows] == ["600436"]


def _archiver(clock_at, db, change=None, stocks=None):
    def _change():
        return {"ok": True, "sections": [
            {"key": "today_new", "items": [{"plate_id": "801045", "name": "医药"},
                                            {"plate_id": "801159", "name": "机器人概念"}]},
            {"key": "yesterday_burst", "items": []},
            {"key": "other", "items": []}]}
    stocks_map = stocks or {}
    return arc.PlateBiddingArchiver(
        settings=_FakeSettings(), database_factory=lambda: db,
        change_fetcher=change or _change,
        stocks_fetcher=lambda pid, **kw: stocks_map[pid],
        clock=lambda: clock_at)


class TestSweep:
    def test_sweep_after_0926_archives_all_plates(self, db):
        stocks = {"801045": _payload(), "801159": _payload(plate_id="801159", items=[])}
        a = _archiver(datetime(2026, 12, 1, 9, 27, tzinfo=TZ_SHANGHAI), db,
                      stocks=stocks)
        a._tick()
        assert arc.load_stock_day(db, "2026-12-01", "801045")["items"]
        assert arc.load_stock_day(db, "2026-12-01", "801159")["items"] == []
        res = a.status()["last_result"]
        assert res["kind"] == "sweep" and res["plates"] == 2 and res["archived"] == 2

    def test_sweep_once_per_day(self, db):
        a = _archiver(datetime(2026, 12, 1, 9, 27, tzinfo=TZ_SHANGHAI), db,
                      stocks={"801045": _payload(), "801159": _payload(plate_id="801159")})
        a._tick()
        snap = db["kpl_plate_bidding_stocks"].rows["2026-12-01:801045"]
        a._tick()
        assert db["kpl_plate_bidding_stocks"].rows["2026-12-01:801045"] is snap

    def test_topup_only_missing_plates(self, db):
        stocks = {"801045": _payload(), "801159": _payload(plate_id="801159")}
        # 首轮 801159 拉取失败（缺档），补轮应补它
        flaky = {"call": 0}

        def fetch(pid, **kw):
            flaky["call"] += 1
            if pid == "801159" and flaky["call"] == 2:
                raise svc.KplPlateBiddingError("upstream_http_503")
            return stocks[pid]
        a = _archiver(datetime(2026, 12, 1, 9, 27, tzinfo=TZ_SHANGHAI), db,
                      stocks=stocks)
        a._stocks_fetcher = fetch
        a._tick()  # sweep: 801045 ok, 801159 fail
        assert a.status()["last_result"]["failed_ids"] == ["801159"]
        # 补轮（09:36）：只剩 801159
        a._clock = lambda: datetime(2026, 12, 1, 9, 37, tzinfo=TZ_SHANGHAI)
        a._stocks_fetcher = lambda pid, **kw: stocks[pid]
        a._tick()
        res = a.status()["last_result"]
        assert res["kind"] == "topup" and res["plates"] == 1 and res["archived"] == 1

    def test_non_trading_day_or_window_noop(self, db):
        a = _archiver(datetime(2026, 12, 6, 9, 27, tzinfo=TZ_SHANGHAI), db,  # 周日
                      stocks={})
        a._tick()
        assert a.status()["last_result"] is None
        a2 = _archiver(datetime(2026, 12, 1, 9, 10, tzinfo=TZ_SHANGHAI), db, stocks={})
        a2._tick()
        assert a2.status()["last_result"] is None


class TestDisabledBackend:
    def test_start_noop_when_not_mongodb(self):
        class _S:
            storage_backend = "sqlite"
        a = arc.PlateBiddingArchiver(settings=_S(), database_factory=lambda: _FakeDB(),
                                     change_fetcher=lambda: {}, stocks_fetcher=lambda *a, **k: {})
        a.start()
        assert a._task is None


class TestServiceArchiveHook:
    def test_history_reads_archive_before_upstream(self, db, monkeypatch):
        arc.archive_stock_snapshot(db, "2026-12-01", "801045", _payload())
        monkeypatch.setattr(
            "backend.data.repositories.repository_factory.get_runtime_mongodb_database",
            lambda: db)
        calls = []
        monkeypatch.setattr(svc, "_post_form",
                            lambda *a, **k: calls.append(a) or (_ for _ in ()).throw(
                                AssertionError("archive hit 不应发上游")))
        svc._cache.clear()
        out = svc.get_plate_bidding_stocks("801045", date="2026-12-01", filter_=2)
        assert out["source"] == "archive" and len(out["items"]) == 1
        assert out["items"][0]["stock_id"] == "600436"
        assert out["archived_at"]
        assert not calls

    def test_history_miss_falls_back_upstream(self, db, monkeypatch):
        monkeypatch.setattr(
            "backend.data.repositories.repository_factory.get_runtime_mongodb_database",
            lambda: db)
        monkeypatch.setattr(svc, "_post_form",
                            lambda url, params: {"List": [], "Day": "2026-12-02",
                                                 "State": 1, "errcode": "0"})
        svc._cache.clear()
        out = svc.get_plate_bidding_stocks("801045", date="2026-12-02")
        assert out["source"] == "upstream" and out["items"] == []

    def test_realtime_success_archives(self, db, monkeypatch):
        monkeypatch.setattr(
            "backend.data.repositories.repository_factory.get_runtime_mongodb_database",
            lambda: db)
        monkeypatch.setattr(svc, "_post_form", lambda url, params:
                            {"List": [["002728", "特一药业", "18.50", 2.9, 3.52, 3570000,
                                       2.9, 1000000, 0.85, 4200000000, "医药", 1, "北向", "2"]],
                             "Day": "2026-12-01", "State": 1, "errcode": "0"})
        svc._cache.clear()
        out = svc.get_plate_bidding_stocks("801045")
        assert out["source"] == "upstream"
        row = arc.load_stock_day(db, "2026-12-01", "801045")
        assert row and row["items"][0]["stock_id"] == "002728"

    def test_realtime_archive_write_failure_not_fatal(self, monkeypatch):
        def _boom():
            raise RuntimeError("db down")
        monkeypatch.setattr(
            "backend.data.repositories.repository_factory.get_runtime_mongodb_database",
            _boom)
        monkeypatch.setattr(svc, "_post_form", lambda url, params:
                            {"List": [["002728", "特一药业", "18.50", 2.9, 3.52, 3570000,
                                       2.9, 1000000, 0.85, 4200000000, "医药", 1, "北向", "2"]],
                             "Day": "2026-12-01", "State": 1, "errcode": "0"})
        svc._cache.clear()
        out = svc.get_plate_bidding_stocks("801045")
        assert out["items"][0]["stock_id"] == "002728"  # 读路不受归档失败影响
