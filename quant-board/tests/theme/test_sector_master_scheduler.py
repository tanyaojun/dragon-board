# -*- coding: utf-8 -*-
"""sector_master scheduler（日更调度器）单元测试（全 fake，零真库零网络、不真睡）。"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any

import pytest

from backend.services.theme.sector_master import scheduler as scheduler_mod
from backend.services.theme.sector_master.scheduler import (
    KPL_REBUILD_POLL_SECONDS,
    KPL_WAIT_POLL_SECONDS,
    SectorMasterScheduler,
    at_or_after_slot,
    kpl_refresh_pending,
    seconds_until_next_slot,
    should_run_now,
)
from backend.services.theme.sector_master.store import COLLECTION_SNAPSHOT


class FakeCol:
    def __init__(self, docs=None):
        self.docs = [dict(d) for d in (docs or [])]

    def find(self, q=None, proj=None):
        return [dict(d) for d in self.docs]

    def find_one(self, q):
        for d in self.docs:
            if all(d.get(k) == v for k, v in (q or {}).items()):
                return dict(d)
        return None


class FakeDB:
    def __init__(self, cols=None):
        self._cols = dict(cols or {})

    def __getitem__(self, name):
        return self._cols.setdefault(name, FakeCol())


class _Clock:
    """可推进的假时钟（本地 naive）。"""

    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


class _Settings:
    storage_backend = "mongodb"


class _DisabledSettings:
    storage_backend = "sqlite"


def _make_scheduler(clock: _Clock, db: FakeDB, calls: list[str], *,
                    trading: bool = True,
                    build_result: dict | None = None,
                    rebuild_result: dict | None = None):
    def build_fn(database, day: str) -> dict:
        calls.append(f"build:{day}")
        return dict(build_result or {"ok": True})

    def rebuild_fn(database, day: str) -> dict:
        calls.append(f"rebuild:{day}")
        return dict(rebuild_result or {"ok": True})

    def propose_fn(database) -> dict:
        calls.append("propose")
        return {"ok": True}

    def qa_fn(database, day: str) -> dict:
        calls.append(f"qa:{day}")
        return {"ok": True, "pass": True}

    sleeps: list[float] = []
    scheduler = SectorMasterScheduler(
        settings=_Settings(),
        database_factory=lambda: db,
        build_fn=build_fn,
        propose_fn=propose_fn,
        qa_fn=qa_fn,
        is_trading_day_fn=lambda day: trading,
        now_fn=clock,
        sleep_fn=lambda seconds: sleeps.append(seconds) or asyncio.sleep(0),
        kpl_complete_date_fn=lambda: clock.now.date().isoformat(),
        block_fn=clock.advance,
        rebuild_fn=rebuild_fn,
    )
    return scheduler, sleeps


def _snapshot_db(refreshed: str) -> FakeDB:
    """当日快照已在、KPL 成分基准为 refreshed 的假库。"""
    return FakeDB({COLLECTION_SNAPSHOT: FakeCol([
        {"_id": "2026-12-18", "basis": {"kplRefreshedAt": refreshed}}])})


def test_should_run_now_pure_function():
    slot = datetime(2026, 12, 18, 8, 50, 0)
    assert should_run_now(slot, is_trading_day=True, has_snapshot=False) is True
    assert should_run_now(datetime(2026, 12, 18, 8, 49, 59),
                          is_trading_day=True, has_snapshot=False) is False
    assert should_run_now(datetime(2026, 12, 18, 10, 0),
                          is_trading_day=True, has_snapshot=False) is True
    assert should_run_now(slot, is_trading_day=False, has_snapshot=False) is False
    assert should_run_now(slot, is_trading_day=True, has_snapshot=True) is False
    assert at_or_after_slot(datetime(2026, 12, 18, 8, 50, 0)) is True
    assert at_or_after_slot(datetime(2026, 12, 18, 8, 49, 59)) is False


def test_seconds_until_next_slot():
    assert seconds_until_next_slot(datetime(2026, 12, 18, 8, 0)) == 3000.0
    assert seconds_until_next_slot(datetime(2026, 12, 18, 9, 0)) == 23 * 3600 + 50 * 60
    # 恰在 08:50 唤醒：睡到次日 08:50
    assert seconds_until_next_slot(datetime(2026, 12, 18, 8, 50, 0)) == 86400.0


def test_cycle_before_window_waits_until_slot():
    clock = _Clock(datetime(2026, 12, 18, 8, 0))
    db = FakeDB()
    calls: list[str] = []
    scheduler, sleeps = _make_scheduler(clock, db, calls)
    asyncio.run(scheduler._run_cycle())
    assert calls == []
    assert sleeps == [3000.0]
    assert scheduler.status()["nextRunAt"] == "2026-12-18T08:50:00"


def test_cycle_after_window_catches_up_when_no_snapshot():
    clock = _Clock(datetime(2026, 12, 18, 10, 0))
    db = FakeDB()
    calls: list[str] = []
    scheduler, sleeps = _make_scheduler(clock, db, calls)
    asyncio.run(scheduler._run_cycle())
    assert calls == ["build:2026-12-18", "propose", "qa:2026-12-18"]
    status = scheduler.status()
    assert status["lastRunAt"] is not None
    assert status["lastError"] is None
    assert status["lastResult"]["build"]["ok"] is True
    assert set(status) == {"enabled", "running", "targetHour", "targetMinute",
                           "lastRunAt", "lastResult", "lastError", "nextRunAt",
                           "lastRebuildAt"}


def test_cycle_skips_when_snapshot_exists():
    """当日快照已在且 KPL 成分基准为当日：不补跑、不重建。"""
    clock = _Clock(datetime(2026, 12, 18, 10, 0))
    calls: list[str] = []
    scheduler, sleeps = _make_scheduler(clock, _snapshot_db("2026-12-18"), calls)
    asyncio.run(scheduler._run_cycle())
    assert calls == []
    assert sleeps and sleeps[0] > KPL_REBUILD_POLL_SECONDS


def test_cycle_rebuilds_once_when_kpl_completes_after_snapshot():
    """当日快照建在 KPL 成分刷新完成之前（基准早于当日）、KPL 其后才完成：重建一次
    当日快照并复检门禁；当日至多重建一次。"""
    clock = _Clock(datetime(2026, 12, 18, 10, 0))
    calls: list[str] = []
    scheduler, sleeps = _make_scheduler(clock, _snapshot_db("2026-12-17"), calls)
    asyncio.run(scheduler._run_cycle())
    assert calls == ["rebuild:2026-12-18", "qa:2026-12-18"]
    status = scheduler.status()
    assert status["lastRebuildAt"] == "2026-12-18T10:00:00"
    assert status["lastResult"]["kplRebuild"]["build"]["ok"] is True
    assert status["lastError"] is None
    assert sleeps[0] > KPL_REBUILD_POLL_SECONDS       # 重建后回到常规槽等待
    asyncio.run(scheduler._run_cycle())
    assert calls.count("rebuild:2026-12-18") == 1


def test_cycle_polls_while_kpl_late_and_stops_after_cutoff():
    """KPL 当日刷新尚未完成：不重建，按短间隔轮询；过截止时刻后停止轮询。"""
    clock = _Clock(datetime(2026, 12, 18, 10, 0))
    calls: list[str] = []
    scheduler, sleeps = _make_scheduler(clock, _snapshot_db("2026-12-17"), calls)
    scheduler._kpl_complete_date_fn = lambda: "2026-12-17"    # KPL 当日尚未完成
    asyncio.run(scheduler._run_cycle())
    assert calls == [] and sleeps == [KPL_REBUILD_POLL_SECONDS]
    clock.advance(KPL_REBUILD_POLL_SECONDS)
    asyncio.run(scheduler._run_cycle())
    assert calls == [] and sleeps == [KPL_REBUILD_POLL_SECONDS] * 2
    clock.now = datetime(2026, 12, 18, 15, 1)
    asyncio.run(scheduler._run_cycle())
    assert calls == [] and sleeps[-1] > KPL_REBUILD_POLL_SECONDS


def test_rebuild_failure_surfaces_error_and_is_not_retried():
    clock = _Clock(datetime(2026, 12, 18, 10, 0))
    calls: list[str] = []
    scheduler, _sleeps = _make_scheduler(clock, _snapshot_db("2026-12-17"), calls,
                                         rebuild_result={"ok": False, "reason": "boom"})
    asyncio.run(scheduler._run_cycle())
    assert scheduler.status()["lastError"] == "build: boom"
    asyncio.run(scheduler._run_cycle())
    assert calls.count("rebuild:2026-12-18") == 1


def test_rebuild_skipped_on_non_trading_day():
    clock = _Clock(datetime(2026, 12, 18, 10, 0))
    calls: list[str] = []
    scheduler, sleeps = _make_scheduler(clock, _snapshot_db("2026-12-17"), calls,
                                        trading=False)
    asyncio.run(scheduler._run_cycle())
    assert calls == [] and sleeps[0] > KPL_REBUILD_POLL_SECONDS


def test_scheduler_default_rebuild_fn_forces_replace(monkeypatch):
    """默认重建函数替换当日旧档（force），构建者标 scheduler。"""
    seen: dict[str, Any] = {}

    def fake_build(db, day, **kw):
        seen.update(kw)
        return {"ok": True}

    monkeypatch.setattr(scheduler_mod, "build_snapshot", fake_build)
    scheduler = SectorMasterScheduler(
        settings=_Settings(), database_factory=lambda: FakeDB(),
        now_fn=_Clock(datetime(2026, 12, 18, 9, 0)),
        sleep_fn=lambda seconds: asyncio.sleep(0))
    scheduler._rebuild_fn(FakeDB(), "2026-12-18")
    assert seen == {"built_by": "scheduler", "force": True}


def test_cycle_skips_on_non_trading_day():
    clock = _Clock(datetime(2026, 12, 19, 10, 0))   # 周六
    db = FakeDB()
    calls: list[str] = []
    scheduler, sleeps = _make_scheduler(clock, db, calls, trading=False)
    asyncio.run(scheduler._run_cycle())
    assert calls == []


def test_cycle_records_task_error():
    clock = _Clock(datetime(2026, 12, 18, 10, 0))
    db = FakeDB()
    calls: list[str] = []
    scheduler, sleeps = _make_scheduler(clock, db, calls,
                                        build_result={"ok": False, "reason": "boom"})
    asyncio.run(scheduler._run_cycle())
    assert scheduler.status()["lastError"] == "build: boom"


def test_run_jobs_runs_three_tasks_in_order():
    clock = _Clock(datetime(2026, 12, 18, 9, 0))
    db = FakeDB()
    calls: list[str] = []
    scheduler, _sleeps = _make_scheduler(clock, db, calls)
    result = scheduler._run_jobs()
    assert calls == ["build:2026-12-18", "propose", "qa:2026-12-18"]
    assert set(result) == {"kplRefresh", "build", "propose", "qa"}
    assert result["kplRefresh"] == {"complete": True, "waitedSeconds": 0.0,
                                    "completeDate": "2026-12-18"}


def test_kpl_refresh_pending_pure_function():
    assert kpl_refresh_pending("2026-12-17", "2026-12-18") is True
    assert kpl_refresh_pending(None, "2026-12-18") is True
    assert kpl_refresh_pending("2026-12-18", "2026-12-18") is False


def test_run_jobs_waits_for_kpl_refresh_before_build():
    clock = _Clock(datetime(2026, 12, 18, 9, 0))
    calls: list[str] = []
    scheduler, _sleeps = _make_scheduler(clock, FakeDB(), calls)
    polls: list[str] = []

    def kpl_complete_date_fn() -> str:
        polls.append("poll")
        return "2026-12-18" if len(polls) >= 3 else "2026-12-17"

    scheduler._kpl_complete_date_fn = kpl_complete_date_fn
    result = scheduler._run_jobs()
    assert polls == ["poll"] * 3            # 两轮轮询后刷新完成，其间不构建
    assert calls == ["build:2026-12-18", "propose", "qa:2026-12-18"]
    assert result["kplRefresh"] == {"complete": True,
                                    "waitedSeconds": 2 * KPL_WAIT_POLL_SECONDS,
                                    "completeDate": "2026-12-18"}


def test_run_jobs_builds_after_kpl_wait_timeout_and_reports_it():
    clock = _Clock(datetime(2026, 12, 18, 9, 0))
    calls: list[str] = []
    scheduler, _sleeps = _make_scheduler(clock, FakeDB(), calls)
    scheduler._kpl_complete_date_fn = lambda: "2026-12-17"
    scheduler.kpl_wait_max_seconds = 100.0
    result = scheduler._run_jobs()
    assert calls == ["build:2026-12-18", "propose", "qa:2026-12-18"]
    assert result["kplRefresh"] == {"complete": False, "waitedSeconds": 120.0,
                                    "completeDate": "2026-12-17"}
    asyncio.run(scheduler._run_once())
    assert scheduler.status()["lastError"] == "kplRefresh: wait_timeout"


def test_run_once_surfaces_failed_qa_gates():
    clock = _Clock(datetime(2026, 12, 18, 9, 0))
    scheduler, _sleeps = _make_scheduler(clock, FakeDB(), [])
    scheduler._qa_fn = lambda database, day: {
        "ok": True, "pass": False,
        "gates": {"resolution": {"pass": True}, "freshness": {"pass": False},
                  "reproducible": {"pass": False}}}
    asyncio.run(scheduler._run_once())
    status = scheduler.status()
    assert status["lastError"] == "qa gates failed: freshness,reproducible"
    assert status["lastResult"]["qa"]["pass"] is False


def test_start_runs_one_cycle_and_stop_cancels():
    clock = _Clock(datetime(2026, 12, 18, 8, 52))
    db = FakeDB()
    calls: list[str] = []
    scheduler, sleeps = _make_scheduler(clock, db, calls)

    async def _sleep_then_cancel(seconds: float) -> None:
        sleeps.append(seconds)          # 首次休眠即结束循环：只跑一轮补跑
        raise asyncio.CancelledError

    scheduler._sleep_fn = _sleep_then_cancel

    async def _drive() -> None:
        scheduler.start()
        while scheduler._task is not None and not scheduler._task.done():
            await asyncio.sleep(0.005)
        await scheduler.stop()

    asyncio.run(_drive())
    assert calls == ["build:2026-12-18", "propose", "qa:2026-12-18"]
    assert len(sleeps) == 1 and sleeps[0] > 0
    assert scheduler.status()["running"] is False


def test_start_disabled_when_storage_backend_not_mongodb():
    clock = _Clock(datetime(2026, 12, 18, 8, 52))
    calls: list[str] = []
    scheduler, _sleeps = _make_scheduler(clock, FakeDB(), calls)
    scheduler.enabled = False
    asyncio.run(_noop_start(scheduler))
    assert scheduler.status()["running"] is False


async def _noop_start(scheduler: SectorMasterScheduler) -> None:
    scheduler.start()
    await asyncio.sleep(0)
    await scheduler.stop()


def test_module_level_singleton_exists():
    assert isinstance(scheduler_mod.sector_master_scheduler, SectorMasterScheduler)


def test_scheduler_default_task_fns_shape():
    """默认任务函数包装：build 用 built_by=scheduler、propose 落库、qa 只读。"""
    clock = _Clock(datetime(2026, 12, 18, 9, 0))
    seen: dict[str, Any] = {}

    def build_fn(db, day):
        seen["build"] = day
        return {"ok": True}

    scheduler = SectorMasterScheduler(
        settings=_Settings(),
        database_factory=lambda: FakeDB(),
        build_fn=build_fn,
        now_fn=clock,
        sleep_fn=lambda seconds: asyncio.sleep(0),
    )
    assert scheduler.enabled is True
    assert scheduler.target_hour == 8 and scheduler.target_minute == 50
    seen["build"] = None
    scheduler._build_fn(FakeDB(), "2026-12-18")
    assert seen["build"] == "2026-12-18"


def test_scheduler_default_clock_is_shanghai():
    """默认时钟固定 Asia/Shanghai（带时区），槽位判定不随机器时区漂移。"""
    scheduler = SectorMasterScheduler(
        settings=_Settings(), database_factory=lambda: FakeDB(),
        sleep_fn=lambda seconds: asyncio.sleep(0))
    now = scheduler._now_fn()
    assert now.tzinfo is not None
    assert now.utcoffset().total_seconds() == 8 * 3600.0


def test_main_build_exception_not_retried_same_day():
    """主构建抛异常：当日不再重试（登记先于执行），次日常规槽兜底；异常经
    调度循环进 lastError。"""
    clock = _Clock(datetime(2026, 12, 18, 10, 0))
    db = FakeDB()
    calls: list[str] = []

    def boom_build(database, day: str) -> dict:
        calls.append(f"build:{day}")
        raise RuntimeError("mongo down")

    sleeps: list[float] = []
    scheduler = SectorMasterScheduler(
        settings=_Settings(), database_factory=lambda: db,
        build_fn=boom_build,
        propose_fn=lambda database: {"ok": True},
        qa_fn=lambda database, day: {"ok": True, "pass": True},
        is_trading_day_fn=lambda day: True,
        now_fn=clock,
        sleep_fn=lambda seconds: sleeps.append(seconds) or asyncio.sleep(0),
        kpl_complete_date_fn=lambda: clock.now.date().isoformat(),
        block_fn=clock.advance,
    )
    with pytest.raises(RuntimeError):
        asyncio.run(scheduler._run_cycle())
    asyncio.run(scheduler._run_cycle())      # 异常后当日不重试，直接睡到次日 08:50
    assert calls == ["build:2026-12-18"]
    assert sleeps[-1] > KPL_REBUILD_POLL_SECONDS   # 常规槽等待而非 60 秒重试循环


def test_run_loop_records_exception_and_keeps_running():
    """调度循环吞单轮异常进 lastError 后继续运行：当日构建不重试，下轮直接睡到
    次日常规槽。"""
    clock = _Clock(datetime(2026, 12, 18, 10, 0))
    calls: list[str] = []

    def boom_build(database, day: str) -> dict:
        calls.append(f"build:{day}")
        raise RuntimeError("mongo down")

    sleeps: list[float] = []

    async def _sleep_then_cancel(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) >= 2:            # 第二轮休眠（异常后的常规槽等待）即退出循环
            raise asyncio.CancelledError
        await asyncio.sleep(0)

    scheduler = SectorMasterScheduler(
        settings=_Settings(), database_factory=lambda: FakeDB(),
        build_fn=boom_build,
        propose_fn=lambda database: {"ok": True},
        qa_fn=lambda database, day: {"ok": True, "pass": True},
        is_trading_day_fn=lambda day: True,
        now_fn=clock,
        sleep_fn=_sleep_then_cancel,
        kpl_complete_date_fn=lambda: clock.now.date().isoformat(),
        block_fn=clock.advance,
    )
    asyncio.run(scheduler._run_loop())
    assert calls == ["build:2026-12-18"]
    assert sleeps[0] == 60.0                     # 异常路径的短等待
    assert sleeps[1] > KPL_REBUILD_POLL_SECONDS  # 次日常规槽等待，非重试循环
    assert scheduler.status()["lastError"] == "mongo down"
