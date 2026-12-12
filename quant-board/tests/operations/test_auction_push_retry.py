# -*- coding: utf-8 -*-
"""直播推送盘中补归档重试槽测试（2026-12-11 裁决：晨间失败当日自愈；零网络零 jev）。"""
from __future__ import annotations

import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import schedule as S  # noqa: E402

DATE = "2026-12-14"          # 周一（测试固定交易日，日历 mock 掉）
LIVE_COL = "kpl_live_daily"
_TZ = ZoneInfo("Asia/Shanghai")


class FakeCol:
    def __init__(self):
        self.docs: dict[str, dict] = {}
        self.upserts: list[str] = []

    def find_one(self, query=None, projection=None):
        d = self.docs.get((query or {}).get("_id"))
        return dict(d) if d else None

    def update_one(self, flt, update, upsert=False):
        d = self.docs.setdefault(flt["_id"], {"_id": flt["_id"]})
        d.update(update.get("$set") or {})


class FakeDb:
    def __init__(self):
        self.cols: dict[str, FakeCol] = {}
        self.archive_calls = 0

    def __getitem__(self, name):
        return self.cols.setdefault(name, FakeCol())


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setattr(S, "is_trading_day_cached", lambda d: (True, "test"))
    monkeypatch.delenv("AUCTION_PUSH_RETRY_ENABLED", raising=False)
    db = FakeDb()

    def fake_archive(db_, date, **kw):
        db.archive_calls += 1
        return {"ok": True, "pushState": "ok", "rosterN": 8, "entryN": 1}

    monkeypatch.setattr("backend.services.kpl_live_archive.archive_morning_live",
                        fake_archive)
    monkeypatch.setattr(S.repository_factory, "get_runtime_mongodb_database",
                        lambda: db)
    return db


def _at(hhmm: str) -> datetime:
    return datetime.strptime(f"{DATE} {hhmm}", "%Y-%m-%d %H:%M").replace(tzinfo=_TZ)


def test_window_retry_archives_once_and_marks_day(env):
    out = S.run_auction_push_retry_once(DATE, now=_at("09:31"))
    assert out["ok"] and out["state"] == "archived" and out["rosterN"] == 8
    assert env.archive_calls == 1
    retry_doc = env["kpl_live_daily"].docs[DATE]
    assert retry_doc["auctionPushRetryAt"].startswith(DATE)   # 当日尝试留痕（幂等锁）


def test_projection_present_short_circuits_zero_http(env):
    from backend.services.kpl_live_archive import LIVE_ARCHIVE_COLLECTION
    env[LIVE_ARCHIVE_COLLECTION].docs[DATE] = {
        "_id": DATE, "auctionPush": {"stocks": [{"code": "603135"}]}}
    out = S.run_auction_push_retry_once(DATE, now=_at("09:31"))
    assert out["ok"] and out["state"] == "already_present"
    assert env.archive_calls == 0


def test_retry_at_present_idempotent_no_second_call(env):
    from backend.services.kpl_live_archive import LIVE_ARCHIVE_COLLECTION
    env[LIVE_ARCHIVE_COLLECTION].docs[DATE] = {
        "_id": DATE, "auctionPushRetryAt": f"{DATE}T09:31:00"}
    out = S.run_auction_push_retry_once(DATE, now=_at("09:35"))
    assert out["ok"] and out["state"] == "already_attempted"
    assert env.archive_calls == 0


def test_out_of_window_skips(env):
    out = S.run_auction_push_retry_once(DATE, now=_at("09:29"))
    assert out["state"] == "out_of_window"
    out2 = S.run_auction_push_retry_once(DATE, now=_at("09:40"))
    assert out2["state"] == "out_of_window"
    assert env.archive_calls == 0


def test_not_today_skips(env):
    out = S.run_auction_push_retry_once("2026-12-07", now=_at("09:31"))
    assert out["state"] == "skipped_not_today"


def test_non_trading_day_skips(monkeypatch, env):
    monkeypatch.setattr(S, "is_trading_day_cached",
                        lambda d: (False, "weekend"))
    out = S.run_auction_push_retry_once(DATE, now=_at("09:31"))
    assert out["state"] == "non_trading_day" and env.archive_calls == 0


def test_disabled_switch(monkeypatch, env):
    monkeypatch.setenv("AUCTION_PUSH_RETRY_ENABLED", "0")
    out = S.run_auction_push_retry_once(DATE, now=_at("09:31"))
    assert out["state"] == "disabled" and env.archive_calls == 0


def test_fetch_missing_state_attempted(env, monkeypatch):
    def archive_missing(db_, date, **kw):
        env.archive_calls += 1
        return {"ok": True, "pushState": "missing", "rosterN": 0, "entryN": 0}
    monkeypatch.setattr("backend.services.kpl_live_archive.archive_morning_live",
                        archive_missing)
    out = S.run_auction_push_retry_once(DATE, now=_at("09:33"))
    assert out["ok"] and out["state"] == "attempted" and out["rosterN"] == 0


def test_fetch_failed_state_attempted_failed(env, monkeypatch):
    monkeypatch.setattr("backend.services.kpl_live_archive.archive_morning_live",
                        lambda db_, date, **kw: {
                            "ok": False, "pushState": "fetch_failed",
                            "rosterN": 0, "entryN": 0,
                            "reason": "fetch_failed: fetch_deadline_12s_exceeded"})
    out = S.run_auction_push_retry_once(DATE, now=_at("09:33"))
    assert out["ok"] is False and out["state"] == "attempted_failed"
    assert "fetch_deadline" in (out.get("reason") or "")
    # 失败同样记尝试：当日不二试（预算 ≤1 次/日本槽）
    out2 = S.run_auction_push_retry_once(DATE, now=_at("09:36"))
    assert out2["state"] == "already_attempted"


def test_db_error_structured(env, monkeypatch):
    def boom():
        raise RuntimeError("mongo down")
    monkeypatch.setattr(S.repository_factory, "get_runtime_mongodb_database", boom)
    out = S.run_auction_push_retry_once(DATE, now=_at("09:31"))
    assert out["ok"] is False
    assert out["error"]["code"] == "auction_push_retry_failed"


# ── scheduler tick 决策（可测层）──

def _run(coro):
    import asyncio
    return asyncio.run(coro)


def test_tick_window_calls_once_then_done(monkeypatch):
    from backend.snapshot_collector import scheduler as SCH
    calls = []

    async def fake_to_thread(fn, *a, **kw):
        calls.append((fn, a, kw))
        return {"ok": True, "state": "archived"}
    monkeypatch.setattr(SCH.asyncio, "to_thread", fake_to_thread)

    class Sched:
        _auction_push_retry_last = None

    sched = Sched()
    state = {"date": DATE, "done": False}
    now = _at("09:31")
    _run(SCH._auction_push_retry_tick(sched, state, now, DATE))
    assert len(calls) == 1 and state["done"] is True
    assert calls[0][0] is S.run_auction_push_retry_once
    assert calls[0][2].get("now") is now or calls[0][2].get("now") == now
    assert sched._auction_push_retry_last["state"] == "archived"
    # 同日第二 tick 不再调用（state done）
    _run(SCH._auction_push_retry_tick(sched, state, _at("09:35"), DATE))
    assert len(calls) == 1


def test_tick_outside_window_zero_calls(monkeypatch):
    from backend.snapshot_collector import scheduler as SCH
    calls = []

    async def fake_to_thread(fn, *a, **kw):
        calls.append(fn)
        return {"ok": True, "state": "archived"}
    monkeypatch.setattr(SCH.asyncio, "to_thread", fake_to_thread)

    class Sched:
        _auction_push_retry_last = None

    sched = Sched()
    state = {"date": DATE, "done": False}
    _run(SCH._auction_push_retry_tick(sched, state, _at("09:20"), DATE))
    _run(SCH._auction_push_retry_tick(sched, state, _at("09:41"), DATE))
    assert calls == [] and state["done"] is False


def test_tick_disabled_marks_done_zero_calls(monkeypatch):
    from backend.snapshot_collector import scheduler as SCH
    monkeypatch.setenv("AUCTION_PUSH_RETRY_ENABLED", "0")
    calls = []

    async def fake_to_thread(fn, *a, **kw):
        calls.append(fn)
        return {"ok": True, "state": "archived"}
    monkeypatch.setattr(SCH.asyncio, "to_thread", fake_to_thread)

    class Sched:
        _auction_push_retry_last = None

    sched = Sched()
    state = {"date": DATE, "done": False}
    _run(SCH._auction_push_retry_tick(sched, state, _at("09:31"), DATE))
    assert calls == [] and state["done"] is True


# ── roster_for 晨间补归档 fetch marker（预算 2 次/日硬上界的晨跑侧）──

class _LabelFakeCol(FakeCol):
    pass


class _LabelFakeDb(FakeDb):
    """带 label 链测试同款 archive_morning_live stub 挂点。"""
    archive_calls = 0

    def bump(self):
        self.archive_calls += 1
        return {"ok": False, "pushState": "fetch_failed", "rosterN": 0,
                "entryN": 0, "reason": "fetch_failed: boom"}


def test_roster_for_fetch_marker_one_shot(monkeypatch):
    """投影缺+无 marker → 写 marker + 补归档 1 发；同日再次调用（含零档重试链
    attempt2/3）看到 marker → 不再发 HTTP，pushState=fetch_already_attempted。"""
    import time
    from backend.operations import auction_leader_label as L
    db = _LabelFakeDb()
    monkeypatch.setattr(L, "archive_morning_live", lambda db_, date: db.bump())
    monkeypatch.setattr(L.time, "strftime",
                        lambda fmt, *a, **kw: (DATE if fmt == "%Y-%m-%d"
                                               else "2026-12-14T09:25:40"))
    # 第一次：写 marker + 发 HTTP（失败）
    push, meta = L.roster_for(db, DATE)
    assert push is None and meta["pushState"] == "fetch_failed"
    assert db.archive_calls == 1
    assert db[LIVE_COL].docs[DATE]["auctionPushFetchAt"].startswith(DATE)
    # 第二次（同日 run/重试链）：零 HTTP 短路
    push2, meta2 = L.roster_for(db, DATE)
    assert push2 is None and meta2["pushState"] == "fetch_already_attempted"
    assert db.archive_calls == 1


def test_roster_for_archive_hit_no_marker_write(monkeypatch):
    """投影在场 → 直接返回，不发 HTTP 也不写 fetch marker。"""
    from backend.operations import auction_leader_label as L
    db = _LabelFakeDb()
    db[LIVE_COL].docs[DATE] = {"_id": DATE,
                               "auctionPush": {"stocks": [{"code": "603135"}]}}
    monkeypatch.setattr(L, "archive_morning_live", lambda db_, date: db.bump())
    push, meta = L.roster_for(db, DATE)
    assert push is not None and meta == {"source": "archive"}
    assert db.archive_calls == 0
    assert "auctionPushFetchAt" not in db[LIVE_COL].docs.get(DATE, {})


def test_roster_for_dry_run_no_marker(monkeypatch):
    from backend.operations import auction_leader_label as L
    db = _LabelFakeDb()
    monkeypatch.setattr(L, "archive_morning_live", lambda db_, date: db.bump())
    push, meta = L.roster_for(db, DATE, fetch_missing=False)
    assert push is None and meta["reason"] == "auction_push_missing"
    assert meta["dryRun"] is True
    assert db.archive_calls == 0
    assert LIVE_COL not in db.cols or "auctionPushFetchAt" not in \
        db[LIVE_COL].docs.get(DATE, {})


def test_status_exposes_auction_push_retry(monkeypatch):
    """status 暴露重试槽最近结果（评审 minor-4：暴露面有测试锁定）。"""
    from backend.snapshot_collector import scheduler as SCH
    from backend.snapshot_collector import trading_calendar as TC
    monkeypatch.setattr(TC, "trading_date_from_ts", lambda ts: None)
    sched = SCH.SnapshotCollectorScheduler.__new__(SCH.SnapshotCollectorScheduler)
    sched.enabled = True
    sched._task = None
    sched.dataset_id = "test"
    sched.snapshot_types = []
    sched.grace_minutes = 0
    for attr in ("_last_run_at", "_last_slot_collected", "_last_error",
                 "_last_error_at", "_last_error_slot", "_jiuyan_last",
                 "_jiuyan_theme_last", "_jiuyan_morning_last", "_ths_flash_last",
                 "_kpl_article_last", "_theme_leader_last",
                 "_theme_leader_lhb_backfill_last", "_auction_leader_last",
                 "_auction_matched_last", "_auction_matched_gate_last",
                 "_auction_bidding_audit_last", "_auction_open_check_last",
                 "_auction_push_retry_last"):
        setattr(sched, attr, None)
    sched._collection_count = 0
    sched._error_count = 0
    sched._in_flight_slots = []
    sched._auction_push_retry_last = {"ok": True, "state": "archived"}
    st = sched.status()
    assert st["auctionPushRetry"] == {"ok": True, "state": "archived"}
