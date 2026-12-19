# -*- coding: utf-8 -*-
"""板块主数据日更调度器：交易日 08:50 构建快照、提案增量与质检，带补跑。

补跑判定：当日为交易日、已过当日 08:50、当日无快照且当日未尝试过 → 立即执行
当日任务；否则睡到下一个 08:50。构建前先等当日 KPL 题材成分刷新完成（有上限，
超时照常构建并如实记录），避免与 KPL 补跑并发时取到前一日的题材成分。当日快照
建在 KPL 成分刷新完成之前、而 KPL 其后才完成的，重建一次当日快照（替换旧档并
留审计，当日至多一次；待定期间按短间隔轮询，收盘后不再重建）。时钟、休眠、库
句柄与各任务函数均可注入。
"""
from __future__ import annotations

import asyncio
import contextlib
import time
from datetime import date as _date
from datetime import datetime, timedelta
from typing import Any, Callable

from backend.core.settings import get_settings
from backend.data.repositories.repository_factory import get_runtime_mongodb_database
from backend.services.theme import mapping_scheduler
from backend.services.theme.sector_master import proposals
from backend.services.theme.sector_master import qa as qa_mod
from backend.services.theme.sector_master.builder import build_snapshot
from backend.services.theme.sector_master.store import SectorMasterStore
from backend.snapshot_collector.trading_calendar import TZ_SHANGHAI

TARGET_HOUR = 8
TARGET_MINUTE = 50
KPL_WAIT_POLL_SECONDS = 30.0        # 等待当日 KPL 题材成分刷新的轮询间隔
KPL_WAIT_MAX_SECONDS = 40 * 60.0    # 08:50 起最长等待上限（至 09:30）
KPL_REBUILD_POLL_SECONDS = 300.0    # 等 KPL 晚到后重建当日快照的轮询间隔
KPL_REBUILD_CUTOFF = (15, 0)        # 此时刻之后不再因 KPL 晚到重建当日快照


def at_or_after_slot(now: datetime, hour: int = TARGET_HOUR,
                     minute: int = TARGET_MINUTE) -> bool:
    """now 是否已到当日 hour:minute（含当分）。"""
    return (now.hour, now.minute, now.second) >= (hour, minute, 0)


def should_run_now(now: datetime, *, is_trading_day: bool, has_snapshot: bool,
                   target_hour: int = TARGET_HOUR,
                   target_minute: int = TARGET_MINUTE) -> bool:
    """补跑判定纯函数：交易日、已过当日 08:50、当日无快照 → 立即执行。"""
    if not is_trading_day or has_snapshot:
        return False
    return at_or_after_slot(now, target_hour, target_minute)


def seconds_until_next_slot(now: datetime, hour: int = TARGET_HOUR,
                            minute: int = TARGET_MINUTE) -> float:
    """距下一个 hour:minute 的秒数（当日未到即当日，已过则次日）。"""
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return max(1.0, (target - now).total_seconds())


def kpl_refresh_pending(complete_date: str | None, day: str) -> bool:
    """当日 KPL 题材成分刷新是否尚未完成（最近完成日期 ≠ 当日）。"""
    return complete_date != day


def _default_is_trading_day(day: _date) -> bool:
    """交易日判定（日历不可用按非交易日处理：不触发补跑）。"""
    try:
        from backend.snapshot_collector.trading_calendar import is_trading_day_cached
        return bool(is_trading_day_cached(day)[0])
    except Exception:  # noqa: BLE001
        return False


class SectorMasterScheduler:
    """板块主数据后台调度器：交易日 08:50 快照 + 提案 + 质检，带当日补跑。"""

    def __init__(self, *, settings: Any | None = None,
                 database_factory: Callable[[], Any] | None = None,
                 build_fn: Callable[[Any, str], dict] | None = None,
                 propose_fn: Callable[[Any], dict] | None = None,
                 qa_fn: Callable[[Any, str], dict] | None = None,
                 is_trading_day_fn: Callable[[_date], bool] | None = None,
                 now_fn: Callable[[], datetime] | None = None,
                 sleep_fn: Callable[[float], Any] | None = None,
                 kpl_complete_date_fn: Callable[[], str | None] | None = None,
                 block_fn: Callable[[float], None] | None = None,
                 kpl_wait_max_seconds: float = KPL_WAIT_MAX_SECONDS,
                 rebuild_fn: Callable[[Any, str], dict] | None = None) -> None:
        current_settings = settings or get_settings()
        self.enabled = current_settings.storage_backend == "mongodb"
        self.target_hour = TARGET_HOUR
        self.target_minute = TARGET_MINUTE
        self._database_factory = database_factory or get_runtime_mongodb_database
        self._kpl_complete_date_fn = kpl_complete_date_fn or (
            lambda: mapping_scheduler.last_complete_date(self._database_factory))
        self._block_fn = block_fn or time.sleep
        self.kpl_wait_max_seconds = float(kpl_wait_max_seconds)
        self._build_fn = build_fn or (
            lambda db, day: build_snapshot(db, day, built_by="scheduler"))
        self._rebuild_fn = rebuild_fn or (
            lambda db, day: build_snapshot(db, day, built_by="scheduler", force=True))
        self._propose_fn = propose_fn or (lambda db: proposals.propose(db, write=True))
        self._qa_fn = qa_fn or (lambda db, day: qa_mod.evaluate(db, day))
        self._is_trading_day_fn = is_trading_day_fn or _default_is_trading_day
        self._now_fn = now_fn or (lambda: datetime.now(TZ_SHANGHAI))
        self._sleep_fn = sleep_fn or asyncio.sleep
        self._task: asyncio.Task | None = None
        self._last_run_at: str | None = None
        self._last_result: dict | None = None
        self._last_error: str | None = None
        self._next_run_at: str | None = None
        self._kpl_rebuilt_date: str | None = None
        self._last_rebuild_at: str | None = None
        self._attempted_date: str | None = None

    def start(self) -> None:
        if not self.enabled or self._task is not None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._task = loop.create_task(self._run_loop())

    async def stop(self) -> None:
        task = self._task
        self._task = None
        if task is None:
            return
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    def status(self) -> dict:
        return {"enabled": self.enabled, "running": self._task is not None,
                "targetHour": self.target_hour, "targetMinute": self.target_minute,
                "lastRunAt": self._last_run_at, "lastResult": self._last_result,
                "lastError": self._last_error, "nextRunAt": self._next_run_at,
                "lastRebuildAt": self._last_rebuild_at}

    def _should_run(self, now: datetime) -> bool:
        day = now.date()
        if self._attempted_date == day.isoformat():
            return False    # 当日主构建已尝试过（成败都不重试），防异常路径全天重试
        if not self._is_trading_day_fn(day):
            return False
        return should_run_now(now, is_trading_day=True,
                              has_snapshot=self._has_snapshot(day.isoformat()))

    def _has_snapshot(self, day: str) -> bool:
        try:
            return SectorMasterStore(self._database_factory()).snapshot(day) is not None
        except Exception:  # noqa: BLE001 — 读库异常按无档处理（触发补跑）
            return False

    def _run_jobs(self) -> dict:
        """当日任务：等当日 KPL 题材成分刷新完成 → 快照 → 提案增量 → 质检。"""
        db = self._database_factory()
        today = self._now_fn().date().isoformat()
        return {"kplRefresh": self._wait_kpl_refresh(today),
                "build": self._build_fn(db, today),
                "propose": self._propose_fn(db),
                "qa": self._qa_fn(db, today)}

    def _wait_kpl_refresh(self, today: str) -> dict:
        """构建前等待当日 KPL 题材成分刷新完成，有上限；超时照常构建并如实记录
        （快照 basis.kplRefreshedAt 记实际刷新时间，来源时效门据此判定）。"""
        started = self._now_fn()
        complete = self._kpl_complete_date_fn()
        while kpl_refresh_pending(complete, today):
            waited = (self._now_fn() - started).total_seconds()
            if waited >= self.kpl_wait_max_seconds:
                return {"complete": False, "waitedSeconds": round(waited, 1),
                        "completeDate": complete}
            self._block_fn(KPL_WAIT_POLL_SECONDS)
            complete = self._kpl_complete_date_fn()
        waited = (self._now_fn() - started).total_seconds()
        return {"complete": True, "waitedSeconds": round(waited, 1),
                "completeDate": complete}

    @staticmethod
    def _first_error(result: dict) -> str | None:
        """首个异常摘要：任务失败（ok=False）→ 质检门未过 → 等待 KPL 刷新超时。"""
        for key in ("build", "propose", "qa"):
            row = result.get(key) or {}
            if not row.get("ok", True):
                return f"{key}: {row.get('reason') or 'not_ok'}"
        failed = [name for name, gate in ((result.get("qa") or {}).get("gates") or {}).items()
                  if not gate.get("pass")]
        if failed:
            return f"qa gates failed: {','.join(failed)}"
        if not (result.get("kplRefresh") or {}).get("complete", True):
            return "kplRefresh: wait_timeout"
        return None

    async def _run_once(self) -> None:
        # 主构建先登记当日已尝试再执行：执行抛异常时不重入 60 秒重试循环，次日常规槽兜底
        self._attempted_date = self._now_fn().date().isoformat()
        result = await asyncio.to_thread(self._run_jobs)
        self._last_run_at = self._now_fn().isoformat(timespec="seconds")
        self._last_result = result
        self._last_error = self._first_error(result)

    def _kpl_rebuild_pending(self, today: str) -> bool:
        """当日快照已建、但其 KPL 成分基准早于当日、且尚未为此重建过。"""
        if self._kpl_rebuilt_date == today:
            return False
        try:
            snap = SectorMasterStore(self._database_factory()).snapshot(today)
        except Exception:  # noqa: BLE001 — 读库异常按无需重建处理（下轮再查）
            return False
        refreshed = str(((snap or {}).get("basis") or {}).get("kplRefreshedAt") or "")[:10]
        return snap is not None and refreshed != today

    def _rebuild_for_kpl(self, today: str) -> dict | None:
        """KPL 成分在当日快照之后才刷新完成：重建一次当日快照并复检门禁。
        KPL 当日刷新仍未完成 → None（继续等）。"""
        if self._kpl_complete_date_fn() != today:
            return None
        self._kpl_rebuilt_date = today    # 当日至多重建一次，成败都不再重试
        db = self._database_factory()
        return {"build": self._rebuild_fn(db, today), "qa": self._qa_fn(db, today)}

    async def _run_kpl_rebuild(self, today: str) -> None:
        result = await asyncio.to_thread(self._rebuild_for_kpl, today)
        if result is None:
            return
        self._last_rebuild_at = self._now_fn().isoformat(timespec="seconds")
        self._last_result = {**(self._last_result or {}), "kplRebuild": result}
        self._last_error = self._first_error(result)

    def _rebuild_polling(self, now: datetime) -> bool:
        """是否处于「等 KPL 晚到后重建」的轮询状态（交易日内、截止时刻前）。"""
        if (now.hour, now.minute) >= KPL_REBUILD_CUTOFF:
            return False
        return (self._is_trading_day_fn(now.date())
                and self._kpl_rebuild_pending(now.date().isoformat()))

    async def _run_cycle(self) -> None:
        """一次唤醒：补跑当日任务；或 KPL 晚到后重建一次当日快照；再睡到下一个
        08:50（重建待定期间改按短间隔轮询）。判定段的桥 HTTP 与库读走线程池，
        不阻塞事件循环。"""
        now = self._now_fn()
        today = now.date().isoformat()
        if await asyncio.to_thread(self._should_run, now):
            await self._run_once()
        elif (await asyncio.to_thread(self._is_trading_day_fn, now.date())
                and await asyncio.to_thread(self._kpl_rebuild_pending, today)):
            await self._run_kpl_rebuild(today)
        now = self._now_fn()
        seconds = seconds_until_next_slot(now, self.target_hour, self.target_minute)
        if await asyncio.to_thread(self._rebuild_polling, now):
            seconds = min(seconds, KPL_REBUILD_POLL_SECONDS)
        self._next_run_at = (now
                             + timedelta(seconds=seconds)).isoformat(timespec="seconds")
        await self._sleep_fn(seconds)

    async def _run_loop(self) -> None:
        while True:
            try:
                await self._run_cycle()
            except asyncio.CancelledError:
                return
            except Exception as exc:  # noqa: BLE001 — 单轮异常不终止调度循环
                self._last_error = str(exc)
                await self._sleep_fn(60.0)


# 模块级单例
sector_master_scheduler = SectorMasterScheduler()
