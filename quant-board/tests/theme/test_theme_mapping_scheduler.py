"""ThemeMappingRefreshScheduler 补跑判定与调度循环测试（全 fake，零真库零网络）。"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest

from backend.snapshot_collector import trading_calendar
from backend.snapshot_collector.trading_calendar import TZ_SHANGHAI
from backend.services.theme.mapping_scheduler import (
    ThemeMappingRefreshScheduler,
    _last_complete_date,
    _plan,
)


class _Settings:
    storage_backend = "mongodb"


class _Clock:
    """可推进的假时钟（上海时区）。"""

    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class _FakeMetadataDatabase:
    """theme_metadata 假库：仅支持 lastCompleteAt 键读取。"""

    def __init__(self, complete_at: str | None = None) -> None:
        self.complete_at = complete_at

    def __getitem__(self, name: str) -> "_FakeMetadataDatabase":
        assert name == "theme_metadata"
        return self

    def find_one(self, query: dict[str, Any]) -> dict[str, Any] | None:
        if query.get("key") != "lastCompleteAt" or self.complete_at is None:
            return None
        return {"key": "lastCompleteAt", "value": self.complete_at}


_TODAY = datetime(2026, 12, 19, tzinfo=TZ_SHANGHAI)


def _at(hour: int, minute: int, *, day_offset: int = 0) -> datetime:
    return _TODAY + timedelta(days=day_offset, hours=hour, minutes=minute)


def _utc_iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


_YESTERDAY_COMPLETE = _utc_iso(_at(8, 32, day_offset=-1))
_TODAY_COMPLETE = _utc_iso(_at(8, 31))
_TODAY_TEXT = "2026-12-19"


def _make_scheduler(
    clock: _Clock,
    database: _FakeMetadataDatabase,
    refresh_calls: list[datetime],
    *,
    refresh_partial: bool = False,
) -> tuple[ThemeMappingRefreshScheduler, list[float]]:
    def refresh_fn() -> dict[str, Any]:
        refresh_calls.append(clock.now)
        if not refresh_partial:
            database.complete_at = _utc_iso(clock.now)
        return {"ok": not refresh_partial, "errors": [] if not refresh_partial else ["boom"]}

    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        clock.advance(seconds)
        await asyncio.sleep(0)

    scheduler = ThemeMappingRefreshScheduler(
        settings=_Settings(),
        database_factory=lambda: database,
        refresh_fn=refresh_fn,
        now_fn=clock,
        sleep_fn=fake_sleep,
    )
    return scheduler, sleeps


@pytest.fixture
def trading_day(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(trading_calendar, "is_trading_day_cached", lambda date: (True, "test"))


@pytest.fixture
def non_trading_day(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(trading_calendar, "is_trading_day_cached", lambda date: (False, "test"))


def test_plan_catchup_start_boundary_no_end() -> None:
    """08:30 起即可能补跑，不设截止时刻（盘中、晚间启动同样补跑）。"""
    kwargs = dict(complete_date="2026-12-18", catchup_done_date=None, is_trading_day=True)
    assert _plan(_at(8, 29), **kwargs)[0] == "wait"
    assert _plan(_at(8, 30), **kwargs)[0] == "catchup"
    assert _plan(_at(8, 59), **kwargs)[0] == "catchup"
    assert _plan(_at(9, 30), **kwargs)[0] == "catchup"
    assert _plan(_at(14, 0), **kwargs)[0] == "catchup"
    assert _plan(_at(23, 59), **kwargs)[0] == "catchup"


def test_plan_blocks_catchup_when_day_complete_or_done_or_non_trading() -> None:
    day_complete = dict(complete_date=_TODAY_TEXT, catchup_done_date=None, is_trading_day=True)
    day_done = dict(complete_date="2026-12-18", catchup_done_date=_TODAY_TEXT, is_trading_day=True)
    non_trading = dict(complete_date="2026-12-18", catchup_done_date=None, is_trading_day=False)
    assert _plan(_at(8, 40), **day_complete)[0] == "wait"
    assert _plan(_at(8, 40), **day_done)[0] == "wait"
    assert _plan(_at(8, 40), **non_trading)[0] == "wait"


def test_plan_seconds_point_to_next_regular_slot() -> None:
    kwargs = dict(complete_date="2026-12-18", catchup_done_date=None, is_trading_day=True)
    assert _plan(_at(8, 0), **kwargs) == ("wait", 1800.0)
    assert _plan(_at(8, 40), **kwargs) == ("catchup", 85800.0)
    assert _plan(_at(9, 30), **kwargs) == ("catchup", 82800.0)


def test_last_complete_date_converts_utc_iso_to_local_date() -> None:
    database = _FakeMetadataDatabase(complete_at="2026-12-18T16:32:02+00:00")
    assert _last_complete_date(lambda: database) == _TODAY_TEXT


def test_last_complete_date_returns_none_for_missing_or_invalid() -> None:
    assert _last_complete_date(lambda: _FakeMetadataDatabase(None)) is None
    assert _last_complete_date(lambda: _FakeMetadataDatabase("not-a-date")) is None


def test_last_complete_date_returns_none_when_database_unavailable() -> None:
    def _boom() -> Any:
        raise RuntimeError("mongo down")

    assert _last_complete_date(_boom) is None


def test_cycle_before_window_runs_regular_slot_only(trading_day) -> None:
    clock = _Clock(_at(8, 0))
    database = _FakeMetadataDatabase(_YESTERDAY_COMPLETE)
    calls: list[datetime] = []
    scheduler, sleeps = _make_scheduler(clock, database, calls)

    asyncio.run(scheduler._run_cycle())

    assert calls == [_at(8, 30)]
    assert sleeps == [1800.0]
    status = scheduler.status()
    assert status["lastCatchUpDate"] is None
    assert status["lastCatchUpAt"] is None
    assert status["lastRunAt"] is not None
    assert status["nextRunAt"] == _at(8, 30).isoformat()


def test_cycle_in_window_catches_up_when_day_incomplete(trading_day) -> None:
    clock = _Clock(_at(8, 40))
    database = _FakeMetadataDatabase(_YESTERDAY_COMPLETE)
    calls: list[datetime] = []
    scheduler, sleeps = _make_scheduler(clock, database, calls)

    asyncio.run(scheduler._run_cycle())

    assert calls[0] == _at(8, 40)
    assert calls[1] == _at(8, 30, day_offset=1)
    assert sleeps == [85800.0]
    status = scheduler.status()
    assert status["lastCatchUpDate"] == _TODAY_TEXT
    assert status["lastCatchUpAt"] is not None
    assert status["lastError"] is None
    assert status["nextRunAt"] == _at(8, 30, day_offset=1).isoformat()


def test_cycle_in_window_skips_catchup_when_day_complete(trading_day) -> None:
    clock = _Clock(_at(8, 40))
    database = _FakeMetadataDatabase(_TODAY_COMPLETE)
    calls: list[datetime] = []
    scheduler, sleeps = _make_scheduler(clock, database, calls)

    asyncio.run(scheduler._run_cycle())

    assert calls == [_at(8, 30, day_offset=1)]
    assert sleeps == [85800.0]
    status = scheduler.status()
    assert status["lastCatchUpDate"] is None
    assert status["lastCatchUpAt"] is None


def test_cycle_intraday_start_catches_up_when_day_incomplete(trading_day) -> None:
    clock = _Clock(_at(14, 0))
    database = _FakeMetadataDatabase(_YESTERDAY_COMPLETE)
    calls: list[datetime] = []
    scheduler, sleeps = _make_scheduler(clock, database, calls)

    asyncio.run(scheduler._run_cycle())

    assert calls[0] == _at(14, 0)
    assert calls[1] == _at(8, 30, day_offset=1)
    assert sleeps == [66600.0]
    status = scheduler.status()
    assert status["lastCatchUpDate"] == _TODAY_TEXT
    assert status["nextRunAt"] == _at(8, 30, day_offset=1).isoformat()


def test_cycle_intraday_start_skips_catchup_when_day_complete(trading_day) -> None:
    clock = _Clock(_at(14, 0))
    database = _FakeMetadataDatabase(_TODAY_COMPLETE)
    calls: list[datetime] = []
    scheduler, sleeps = _make_scheduler(clock, database, calls)

    asyncio.run(scheduler._run_cycle())

    assert calls == [_at(8, 30, day_offset=1)]
    assert sleeps == [66600.0]
    assert scheduler.status()["lastCatchUpDate"] is None


def test_cycle_intraday_non_trading_day_waits_for_regular_slot(non_trading_day) -> None:
    clock = _Clock(_at(14, 0))
    database = _FakeMetadataDatabase(_YESTERDAY_COMPLETE)
    calls: list[datetime] = []
    scheduler, sleeps = _make_scheduler(clock, database, calls)

    asyncio.run(scheduler._run_cycle())

    assert calls == [_at(8, 30, day_offset=1)]
    assert sleeps == [66600.0]
    assert scheduler.status()["lastCatchUpDate"] is None


def test_cycle_non_trading_day_waits_for_regular_slot(non_trading_day) -> None:
    clock = _Clock(_at(8, 40))
    database = _FakeMetadataDatabase(_YESTERDAY_COMPLETE)
    calls: list[datetime] = []
    scheduler, sleeps = _make_scheduler(clock, database, calls)

    asyncio.run(scheduler._run_cycle())

    assert calls == [_at(8, 30, day_offset=1)]
    assert sleeps == [85800.0]
    assert scheduler.status()["lastCatchUpDate"] is None


def test_partial_catchup_does_not_retry_same_day(trading_day) -> None:
    clock = _Clock(_at(8, 40))
    database = _FakeMetadataDatabase(_YESTERDAY_COMPLETE)
    calls: list[datetime] = []
    scheduler, sleeps = _make_scheduler(clock, database, calls, refresh_partial=True)

    asyncio.run(scheduler._run_cycle())

    assert calls[0] == _at(8, 40)
    assert calls[1] == _at(8, 30, day_offset=1)
    assert sleeps == [85800.0]
    status = scheduler.status()
    assert status["lastCatchUpDate"] == _TODAY_TEXT
    assert status["lastError"] == "boom"


def test_status_keeps_original_keys_and_adds_catch_up_keys() -> None:
    scheduler = ThemeMappingRefreshScheduler(settings=_Settings())
    status = scheduler.status()
    for key in (
        "enabled",
        "running",
        "targetHour",
        "targetMinute",
        "lastRunAt",
        "lastResult",
        "lastError",
    ):
        assert key in status
    assert status["enabled"] is True
    assert status["running"] is False
    assert status["targetHour"] == 8
    assert status["targetMinute"] == 30
    assert status["catchUpWindow"] == "08:30-24:00"
    assert status["lastCatchUpAt"] is None
    assert status["lastCatchUpDate"] is None
    assert status["nextRunAt"] is None


def test_start_runs_catch_up_and_stop_cancels(trading_day) -> None:
    clock = _Clock(_at(8, 40))
    database = _FakeMetadataDatabase(_YESTERDAY_COMPLETE)
    calls: list[datetime] = []
    scheduler, _sleeps = _make_scheduler(clock, database, calls)

    async def _drive() -> None:
        scheduler.start()
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 5.0
        try:
            while scheduler.status()["lastRunAt"] is None:
                if loop.time() > deadline:
                    raise AssertionError("调度循环未在时限内完成补跑刷新")
                await asyncio.sleep(0.005)
        finally:
            await scheduler.stop()

    asyncio.run(_drive())

    assert calls[0] == _at(8, 40)
    status = scheduler.status()
    assert status["running"] is False
    assert status["lastCatchUpDate"] == _TODAY_TEXT
