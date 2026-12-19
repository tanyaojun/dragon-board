"""每日定时从 longhuvip API 刷新 theme_stock_mappings 的后台调度器。

在 FastAPI lifespan 中注册，交易日 08:30 执行一次；
交易日 08:30 之后（含盘中）启动且当日尚未完成时，立即补跑一次（每日至多一次）。
"""

from __future__ import annotations

import asyncio
import contextlib
from datetime import datetime, timedelta
from typing import Any, Callable

from backend.services.theme.mapping_refresh import refresh_theme_stock_mappings
from backend.core.settings import get_settings
from backend.data.repositories.repository_factory import get_runtime_mongodb_database
from backend.snapshot_collector.trading_calendar import TZ_SHANGHAI

# 补跑与常规槽共用 08:30 起点，不设截止时刻：常规槽已过而当日未完成即补跑，
# 盘中补跑与常规槽晚触发（系统休眠后唤醒）等效。
_CATCHUP_START_HOUR = 8
_CATCHUP_START_MINUTE = 30


def _seconds_until_slot(now: datetime, hour: int, minute: int) -> float:
    """计算距下一个 hour:minute 时刻的秒数（今天未到即今天，已到则明天）。"""
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return max(1.0, (target - now).total_seconds())


def _past_slot_start(now: datetime) -> bool:
    """常规槽时刻（08:30）是否已过（含当刻）。"""
    start = now.replace(
        hour=_CATCHUP_START_HOUR, minute=_CATCHUP_START_MINUTE, second=0, microsecond=0
    )
    return now >= start


def _plan(
    now: datetime,
    *,
    complete_date: str | None,
    catchup_done_date: str | None,
    is_trading_day: bool,
) -> tuple[str, float]:
    """唤醒判定纯函数：返回（"catchup" | "wait"，距下一个 08:30 常规槽的秒数）。

    补跑须同时满足：交易日、08:30 常规槽时刻已过、当日尚未完成、本进程今日未补跑过。
    """
    seconds_to_slot = _seconds_until_slot(now, _CATCHUP_START_HOUR, _CATCHUP_START_MINUTE)
    today = now.date().isoformat()
    if (
        is_trading_day
        and _past_slot_start(now)
        and complete_date != today
        and catchup_done_date != today
    ):
        return "catchup", seconds_to_slot
    return "wait", seconds_to_slot


def _last_complete_date(database_factory: Callable[[], Any]) -> str | None:
    """读取 theme_metadata.lastCompleteAt 并转为本地日期（YYYY-MM-DD）。

    读库异常、字段缺失或非法值一律返回 None，按「当日尚未完成」处理。
    """
    try:
        doc = database_factory()["theme_metadata"].find_one({"key": "lastCompleteAt"})
        value = (doc or {}).get("value")
        if not value:
            return None
        return datetime.fromisoformat(str(value)).astimezone(TZ_SHANGHAI).date().isoformat()
    except Exception:
        return None


def last_complete_date(
    database_factory: Callable[[], Any] = get_runtime_mongodb_database,
) -> str | None:
    """KPL 题材成分最近一次刷新完成的本地日期（YYYY-MM-DD）；从未完成或读库失败返回 None。"""
    return _last_complete_date(database_factory)


class ThemeMappingRefreshScheduler:
    """后台异步调度器，交易日 08:30 刷新 theme_stock_mappings，常规槽已过而当日未完成时补跑。

    启动后先做补跑判定，再 sleep 到下一个 08:30 执行刷新，之后每轮刷新后重新判定。
    """

    def __init__(
        self,
        *,
        settings: Any | None = None,
        database_factory: Callable[[], Any] = get_runtime_mongodb_database,
        refresh_fn: Callable[[], dict[str, Any]] = refresh_theme_stock_mappings,
        now_fn: Callable[[], datetime] | None = None,
        sleep_fn: Callable[[float], Any] | None = None,
    ) -> None:
        current_settings = settings or get_settings()
        self.enabled = current_settings.storage_backend == "mongodb"
        self.target_hour = _CATCHUP_START_HOUR
        self.target_minute = _CATCHUP_START_MINUTE
        self._database_factory = database_factory
        self._refresh_fn = refresh_fn
        self._now_fn = now_fn or (lambda: datetime.now(TZ_SHANGHAI))
        self._sleep_fn = sleep_fn or asyncio.sleep
        self._task: asyncio.Task[None] | None = None
        self._last_run_at: str | None = None
        self._last_result: dict[str, Any] | None = None
        self._last_error: str | None = None
        self._catchup_done_date: str | None = None
        self._last_catchup_at: str | None = None
        self._next_run_at: str | None = None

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

    def status(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "running": self._task is not None,
            "targetHour": self.target_hour,
            "targetMinute": self.target_minute,
            "lastRunAt": self._last_run_at,
            "lastResult": self._last_result,
            "lastError": self._last_error,
            "catchUpWindow": f"{_CATCHUP_START_HOUR:02d}:{_CATCHUP_START_MINUTE:02d}-24:00",
            "lastCatchUpAt": self._last_catchup_at,
            "lastCatchUpDate": self._catchup_done_date,
            "nextRunAt": self._next_run_at,
        }

    async def _run_loop(self) -> None:
        while True:
            try:
                await self._run_cycle()
            except asyncio.CancelledError:
                return
            except Exception as exc:
                self._last_error = str(exc)

    async def _run_cycle(self) -> None:
        """一次唤醒：先判定是否补跑（判定里的桥 HTTP 与库读走线程池，不阻塞事件
        循环），再睡到下一个 08:30 常规槽并刷新。"""
        decision, sleep_seconds = await asyncio.to_thread(self._decide)
        if decision == "catchup":
            await self._refresh_once(is_catchup=True)
            decision, sleep_seconds = await asyncio.to_thread(self._decide)
        self._next_run_at = (self._now_fn() + timedelta(seconds=sleep_seconds)).isoformat()
        await self._sleep_fn(sleep_seconds)
        await self._refresh_once(is_catchup=False)

    def _decide(self) -> tuple[str, float]:
        """补跑判定只在常规槽时刻已过后进行；此前不做交易日与元数据读取，直接等待常规槽。"""
        now = self._now_fn()
        if not _past_slot_start(now):
            return "wait", _seconds_until_slot(now, self.target_hour, self.target_minute)
        return _plan(
            now,
            complete_date=_last_complete_date(self._database_factory),
            catchup_done_date=self._catchup_done_date,
            is_trading_day=self._is_trading_day_today(),
        )

    def _is_trading_day_today(self) -> bool:
        from backend.snapshot_collector.trading_calendar import is_trading_day_cached

        trading, _source = is_trading_day_cached(self._now_fn().date())
        return trading

    async def _refresh_once(self, *, is_catchup: bool = False) -> None:
        """执行一次刷新（在线程池中运行以不阻塞事件循环）。"""
        if is_catchup:
            # 补跑先登记当日已补，刷新失败也不连续重试（每日至多一次）。
            self._catchup_done_date = self._now_fn().date().isoformat()
            self._last_catchup_at = self._now_fn().isoformat()
        result = await asyncio.to_thread(self._refresh_fn)
        self._last_run_at = self._now_fn().isoformat()
        self._last_result = result
        self._last_error = None if result.get("ok") else result.get("errors", ["unknown"])[0]


# 模块级单例
theme_mapping_refresh_scheduler = ThemeMappingRefreshScheduler()
