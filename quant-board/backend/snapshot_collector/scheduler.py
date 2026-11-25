"""Automatic background scheduler for snapshot collection.

Uses a next-slot timer: calculates the upcoming snapshot time, sleeps until
then, and collects all slots that become due at that instant.  Falls back to
idle recheck on non-trading days.

The scheduler auto-disables itself when the storage backend is not MongoDB
or when ``snapshot_collector_enabled`` is False.
"""

from __future__ import annotations

import asyncio
import contextlib
import datetime
import json
import logging
import time
from typing import Any

from backend.core.settings import get_settings
from backend.snapshot_collector.trading_calendar import TZ_SHANGHAI


logger = logging.getLogger(__name__)

# Wake exactly at slot time — no advance (avoids busy-loop when slot isn't eligible yet)
_ADVANCE_SECONDS = 0
# Max idle sleep on a non-trading day before re-checking (seconds)
_IDLE_RECHECK_SECONDS = 1800


class SnapshotCollectorScheduler:
    """Background async runner driven by the next-snapshot-slot timer.

    Instead of polling, the scheduler computes the next due slot, sleeps
    precisely until that moment, then fires a collection.  Multiple types
    that share the same ``HH:MM`` are collected in the same wake-up.
    """

    def __init__(self) -> None:
        settings = get_settings()
        backend_ok = settings.storage_backend == "mongodb"
        self.enabled = backend_ok and settings.snapshot_collector_enabled
        self.dataset_id = settings.snapshot_collector_dataset_id
        self.snapshot_types = [
            t.strip() for t in settings.snapshot_collector_types.split(",") if t.strip()
        ]
        self.grace_minutes = settings.snapshot_collector_close_grace_minutes
        # 单槽位采集整体超时：provider 串行（6 个）× 单个 provider 预算 + 落库缓冲。
        # 超时后槽位不标 completed，下一轮定时器在 grace 窗口内自动重试。
        self.collect_timeout_seconds = max(
            60.0,
            float(settings.snapshot_collector_provider_timeout_ms) / 1000.0 * 6 + 60.0,
        )
        self._task: asyncio.Task[None] | None = None
        self._in_flight_slots: set[str] = set()
        self._last_run_at: str | None = None
        self._last_slot_collected: str | None = None
        self._last_error: str | None = None
        self._last_error_at: str | None = None
        self._last_error_slot: str | None = None
        self._collection_count: int = 0
        self._error_count: int = 0
        # 同刻多类型共享一次采集；全局信号量保证不同时刻的槽位不并发（防进程风暴）。
        self._collect_sem = asyncio.Semaphore(1)
        # Tracks collected snapshot_ids for the current trading date so the
        # timer can skip already-persisted slots without a round-trip to Mongo.
        self._completed_today: set[str] = set()
        self._completed_date: str | None = None
        # 韭研公社异动支线（交易日 12:05 midday / 15:35 final，每日各 ≤1 次；
        # 2026-11-03 用户裁决：午盘只采名单，不投喂不打标，盘后链全量投喂；
        # 2026-11-04 用户裁决：15:35 版可能不完整（韭研盘后补名单），完整性由
        # 17:00 盘后链预检 run_jiuyan_preflight 保障：远端探针 vs 落库，不一致先补齐）
        self._jiuyan_task: asyncio.Task[None] | None = None
        self._jiuyan_last: dict[str, Any] | None = None
        self._jiuyan_theme_last: dict[str, Any] | None = None
        # 早报晨间采集最近一次尝试结果（2026-11-14 晨间例外；jiuyan_morning 槽专用）
        self._jiuyan_morning_last: dict[str, Any] | None = None
        # THS 快讯采集最近一次尝试结果（2026-11-14 C 阶段；ths_flash 槽专用）
        self._ths_flash_last: dict[str, Any] | None = None
        # 题材层龙头投喂（17:30，2026-10-30 用户裁决改时；每日 ≈112k tokens 包络
        # （2026-11-11 实测 22 doc，旧 ≈29k 为 13 龙头旧口径），幂等；龙虎榜主榜晚于
        # 挂链生成，由 C 席位兜底 + B 补齐链保障，见 _THEME_LEADER_LHB_BACKFILL_SLOTS）
        self._theme_leader_last: dict[str, Any] | None = None
        # 龙虎榜补齐（B，2026-11-11 用户裁决：00:30 凌晨/07:10 次晨两时点，零 token 探针+定向重跑）
        self._theme_leader_lhb_backfill_last: dict[str, Any] | None = None
        # 竞价龙头晨间链（vA1，2026-11-13 预登记：09:26 投喂 + 16:10 结局回填）
        self._auction_leader_last: dict[str, Any] | None = None
        self._auction_leader_settle_last: dict[str, Any] | None = None
        # 竞价形态结局回填（15:30 EOD，2026-11-21 用户裁决批次 3）
        self._auction_outcome_last: dict[str, Any] | None = None
        self._auction_matched_last: dict[str, Any] | None = None
        self._auction_matched_gate_last: dict[str, Any] | None = None
        # 盘初确认观测面（2026-11-21 用户裁决 3；三槽最近一次结果）；
        # 独立定时循环 task（2026-11-21 用户裁决：后续项 5 串行解耦，评审 P2-4 关闭）
        self._auction_open_check_last: dict[str, Any] | None = None
        self._open_check_task: asyncio.Task[None] | None = None

    # ── lifecycle ──────────────────────────────────────────────────────────

    def start(self) -> None:
        if not self.enabled or (self._task is not None and not self._task.done()):
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._task = loop.create_task(self._run_loop())
        if self._jiuyan_task is None or self._jiuyan_task.done():
            self._jiuyan_task = loop.create_task(run_jiuyan_loop(self))
        if self._open_check_task is None or self._open_check_task.done():
            self._open_check_task = loop.create_task(run_auction_open_check_loop(self))

    async def stop(self) -> None:
        task = self._task
        self._task = None
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        jiuyan_task = self._jiuyan_task
        self._jiuyan_task = None
        if jiuyan_task is not None:
            jiuyan_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await jiuyan_task
        open_check_task = self._open_check_task
        self._open_check_task = None
        if open_check_task is not None:
            open_check_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await open_check_task

    @property
    def running(self) -> bool:
        return self._task is not None and not self._task.done()

    def status(self) -> dict[str, Any]:
        from backend.snapshot_collector.slots import generate_slots
        from backend.snapshot_collector.trading_calendar import trading_date_from_ts

        now_ts = int(time.time() * 1000)
        trading_date = trading_date_from_ts(now_ts)
        is_trading_day = trading_date is not None
        now_dt = datetime.datetime.fromtimestamp(now_ts / 1000, TZ_SHANGHAI)
        minute = now_dt.hour * 60 + now_dt.minute
        in_session = 570 <= minute < 900  # 09:30-15:00
        upcoming_slot = None
        if is_trading_day and trading_date:
            all_slots = generate_slots(trading_date, self.snapshot_types)
            for slot in all_slots:
                if slot.timestamp_ms > now_ts and slot.snapshot_id not in self._completed_today:
                    upcoming_slot = slot.snapshot_id
                    break

        return {
            "enabled": self.enabled,
            "running": self.running,
            "dataset_id": self.dataset_id,
            "snapshot_types": self.snapshot_types,
            "grace_minutes": self.grace_minutes,
            "is_trading_day": is_trading_day,
            "trading_date": trading_date,
            "in_session": in_session,
            "upcoming_slot": upcoming_slot,
            "last_run_at": self._last_run_at,
            "last_slot_collected": self._last_slot_collected,
            "last_error": self._last_error,
            "last_error_at": self._last_error_at,
            "last_error_slot": self._last_error_slot,
            "collection_count": self._collection_count,
            "error_count": self._error_count,
            "in_flight_slots": sorted(self._in_flight_slots),
            "jiuyan": self._jiuyan_last,
            "jiuyanTheme": self._jiuyan_theme_last,
            "jiuyanMorning": self._jiuyan_morning_last,
            "thsFlash": self._ths_flash_last,
            "themeLeader": self._theme_leader_last,
            "themeLeaderLhbBackfill": self._theme_leader_lhb_backfill_last,
            "auctionLeader": self._auction_leader_last,
            "auctionLeaderSettle": self._auction_leader_settle_last,
            "auctionOutcome": self._auction_outcome_last,
            "auctionMatched": self._auction_matched_last,
            "auctionMatchedGate": self._auction_matched_gate_last,
            "auctionOpenCheck": self._auction_open_check_last,
        }

    # ── timer loop ──────────────────────────────────────────────────────────

    async def _run_loop(self) -> None:
        while True:
            try:
                until_next = await self._seconds_until_next_slot()
                await asyncio.sleep(until_next)
                # 唤醒后先做缺失自检再触发采集：机器睡眠/事件循环冻结跨过槽位时，
                # 过期未入库的槽位在此写 blocked run 记录并置 last_error（fail-visible）。
                # 顺序不能反——_collect_due_slots 会把过期槽位静默标记完成，先跑会
                # 掩盖缺失（2026-09-11 复盘：12:00-19:02 待机导致下午 6 槽无痕丢失）。
                await self._record_missed_slots_now()
                await self._collect_due_slots()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._last_error = str(exc)
                self._last_error_at = datetime.datetime.now(TZ_SHANGHAI).isoformat()
                self._last_error_slot = "scheduler_cycle"
                self._error_count += 1
                logger.exception("snapshot collector scheduler cycle failed")
                await asyncio.sleep(30)

    # ── missed-slot visibility ──────────────────────────────────────────────

    async def _record_missed_slots_now(self) -> None:
        """唤醒后自检：当日已过 grace 且未入库的槽位写 blocked run 记录。

        调度器按 next-slot 定时休眠，机器睡眠或进程冻结跨过槽位后不会有任何
        采集动作；此前过期槽位被静默标记完成，数据无痕丢失。此处保证缺失以
        run 记录 + last_error（/api/health degraded 契约）暴露，供 launcher 与
        人工发现、backfill。不做补采决策——补采由 catch-up（收盘定格槽）或
        人工 backfill 承担（盘中槽用收盘数据回填会失真，见 _catchup_cycle）。
        """
        from backend.snapshot_collector.service_factory import (
            create_snapshot_collector_repository,
        )
        from backend.snapshot_collector.slots import generate_slots
        from backend.snapshot_collector.trading_calendar import trading_date_from_ts

        now_ts = int(time.time() * 1000)
        trading_date = await asyncio.to_thread(trading_date_from_ts, now_ts)
        if trading_date is None:
            return
        if trading_date != self._completed_date:
            self._completed_date = trading_date
            self._completed_today.clear()

        grace_ms = self.grace_minutes * 60 * 1000
        repo = await asyncio.to_thread(create_snapshot_collector_repository)
        for slot in generate_slots(trading_date, self.snapshot_types):
            sid = slot.snapshot_id
            if sid in self._completed_today or sid in self._in_flight_slots:
                continue
            if now_ts < slot.timestamp_ms + grace_ms:
                continue  # 未过期：调度器仍在处理或尚未到期
            if await asyncio.to_thread(repo.snapshot_exists, self.dataset_id, sid):
                self._completed_today.add(sid)
                continue
            self._record_missed_slot(repo, slot)
            self._completed_today.add(sid)

    def _record_missed_slot(self, repo: Any, slot: Any) -> None:
        """写单条缺失记录并置 last_error；记录失败不阻断自检循环。"""
        from backend.snapshot_collector.state import record_run as _record_run

        reason = (
            f"slot missed: {self.grace_minutes}m grace window expired with no run "
            f"(scheduler freeze or machine sleep); backfill manually if needed"
        )
        try:
            _record_run(
                repo,
                {
                    "runId": f"missed-{slot.snapshot_id}-{int(time.time() * 1000)}",
                    "datasetId": self.dataset_id,
                    "snapshotId": slot.snapshot_id,
                    "snapshotType": slot.snapshot_type,
                    "tradingDate": slot.trading_date,
                    "slotTime": slot.slot_time,
                    "status": "blocked",
                    "deduped": False,
                    "dryRun": False,
                    "blockingIssues": ["slot_missed_grace_window"],
                    "error": reason,
                },
            )
        except Exception:
            logger.exception("failed to record missed slot %s", slot.snapshot_id)
        self._last_error = reason
        self._last_error_at = datetime.datetime.now(TZ_SHANGHAI).isoformat()
        self._last_error_slot = slot.snapshot_id
        self._error_count += 1

    # ── next-slot calculation ───────────────────────────────────────────────

    async def _seconds_until_next_slot(self) -> float:
        """Return seconds to sleep before the next snapshot slot becomes due.

        On a trading day returns the precise interval; on a non-trading day
        sleeps for ``_IDLE_RECHECK_SECONDS``.  Outside the collection window
        (16:00-09:00 next day) sleeps until the window opens again — no
        pointless polling after close.
        """
        from backend.snapshot_collector.slots import generate_slots
        from backend.snapshot_collector.trading_calendar import (
            TZ_SHANGHAI,
            is_in_collect_window,
            seconds_until_collect_window,
            trading_date_from_ts,
        )

        now_ts = int(time.time() * 1000)
        now_dt = datetime.datetime.fromtimestamp(now_ts / 1000, TZ_SHANGHAI)

        trading_date = await asyncio.to_thread(trading_date_from_ts, now_ts)
        if trading_date is None:
            return float(_IDLE_RECHECK_SECONDS)

        # 非采集窗口（收盘后至次日 09:00）：当日槽位已全部完成，深度休眠到窗口再开，
        # 避免每 30 分钟空转轮询/补采。
        if not is_in_collect_window(now_dt):
            return seconds_until_collect_window(now_dt)

        if trading_date != self._completed_date:
            self._completed_date = trading_date
            self._completed_today.clear()

        all_slots = generate_slots(trading_date, self.snapshot_types)

        for slot in all_slots:
            sid = slot.snapshot_id
            if sid in self._in_flight_slots or sid in self._completed_today:
                continue
            # Target the slot's scheduled time (not the end of grace window)
            wait_ms = slot.timestamp_ms - now_ts
            if wait_ms > -_ADVANCE_SECONDS * 1000:
                return max(0.0, wait_ms / 1000.0 - _ADVANCE_SECONDS)

        # All today's slots are either done or expired — re-check later
        return float(_IDLE_RECHECK_SECONDS)

    # ── collection ──────────────────────────────────────────────────────────

    async def _collect_due_slots(self) -> None:
        """Collect every slot whose timestamp has arrived and whose grace
        window has not yet expired.  Multiple types at the same ``HH:MM``
        are collected together.
        """
        from backend.snapshot_collector.slots import generate_slots
        from backend.snapshot_collector.service_factory import create_snapshot_collector_repository
        from backend.snapshot_collector.trading_calendar import trading_date_from_ts

        now_ts = int(time.time() * 1000)
        trading_date = await asyncio.to_thread(trading_date_from_ts, now_ts)
        if trading_date is None:
            return

        grace_ms = self.grace_minutes * 60 * 1000
        all_slots = generate_slots(trading_date, self.snapshot_types)
        repo = await asyncio.to_thread(create_snapshot_collector_repository)

        groups: dict[int, list[Any]] = {}
        for slot in all_slots:
            sid = slot.snapshot_id
            # Not yet due
            if now_ts < slot.timestamp_ms:
                continue
            # Expired
            if now_ts > slot.timestamp_ms + grace_ms:
                self._completed_today.add(sid)
                continue
            # Already handled
            if sid in self._in_flight_slots or sid in self._completed_today:
                continue
            # Already persisted
            if await asyncio.to_thread(repo.snapshot_exists, self.dataset_id, sid):
                self._completed_today.add(sid)
                continue

            groups.setdefault(slot.timestamp_ms, []).append(slot)

        for group in groups.values():
            for slot in group:
                self._in_flight_slots.add(slot.snapshot_id)
            asyncio.create_task(self._tracked_collect_multi(group))

    # ── per-slot collection ────────────────────────────────────────────────

    async def _tracked_collect(self, slot: Any) -> None:
        await self._tracked_collect_multi([slot])

    async def _tracked_collect_multi(self, group: list[Any]) -> None:
        """同刻一组槽位：全局串行执行，一次采集、按类型派生。"""
        from backend.snapshot_collector.models import CollectorRunRequest
        from backend.snapshot_collector.service_factory import (
            create_snapshot_collector_repository,
            create_snapshot_collector_service,
        )

        try:
            async with self._collect_sem:
                repo = await asyncio.to_thread(create_snapshot_collector_repository)
                pending: list[Any] = []
                for slot in group:
                    exists = await asyncio.to_thread(
                        repo.snapshot_exists, self.dataset_id, slot.snapshot_id
                    )
                    if exists:
                        self._completed_today.add(slot.snapshot_id)
                    else:
                        pending.append(slot)
                if not pending:
                    return
                service = await asyncio.to_thread(create_snapshot_collector_service, repo)
                requests = [
                    CollectorRunRequest(
                        dataset_id=self.dataset_id,
                        snapshot_type=slot.snapshot_type,
                        trading_date=slot.trading_date,
                        slot_time=slot.slot_time,
                        dry_run=False,
                        force=False,
                    )
                    for slot in pending
                ]
                group = pending
                if hasattr(service, "arun_once_multi"):
                    try:
                        results = await asyncio.wait_for(
                            service.arun_once_multi(requests),
                            timeout=self.collect_timeout_seconds * len(requests),
                        )
                    except asyncio.TimeoutError:
                        raise RuntimeError(
                            f"collector group of {len(group)} slots timed out after "
                            f"{self.collect_timeout_seconds * len(group)}s"
                        ) from None
                elif hasattr(service, "arun_once"):
                    results = []
                    for slot, request in zip(group, requests):
                        try:
                            results.append(
                                await asyncio.wait_for(
                                    service.arun_once(request),
                                    timeout=self.collect_timeout_seconds,
                                )
                            )
                        except asyncio.TimeoutError:
                            raise RuntimeError(
                                f"collector slot {slot.snapshot_id} timed out after "
                                f"{self.collect_timeout_seconds}s"
                            ) from None
                else:
                    results = []
                    for slot, request in zip(group, requests):
                        try:
                            results.append(
                                await asyncio.wait_for(
                                    asyncio.to_thread(service.run_once, request),
                                    timeout=self.collect_timeout_seconds,
                                )
                            )
                        except asyncio.TimeoutError:
                            raise RuntimeError(
                                f"collector slot {slot.snapshot_id} timed out after "
                                f"{self.collect_timeout_seconds}s"
                            ) from None
            for slot, result in zip(group, results):
                try:
                    self._apply_slot_result(slot, result)
                except Exception as exc:
                    self._mark_slot_error(slot, exc)
        except Exception as exc:
            for slot in group:
                self._mark_slot_error(slot, exc)
        finally:
            for slot in group:
                self._in_flight_slots.discard(slot.snapshot_id)

    def _apply_slot_result(self, slot: Any, result: Any) -> None:
        self._last_run_at = datetime.datetime.now(TZ_SHANGHAI).isoformat()
        if result.status in ("completed", "deduped"):
            if result.status == "completed":
                self._collection_count += 1
            self._completed_today.add(slot.snapshot_id)
        else:
            raise RuntimeError(
                f"collector slot {slot.snapshot_id} returned {result.status}: "
                f"{result.message or 'no message'}"
            )
        self._last_slot_collected = slot.snapshot_id
        if self._last_error_slot == slot.snapshot_id:
            self._last_error = None
            self._last_error_at = None
            self._last_error_slot = None

    def _mark_slot_error(self, slot: Any, exc: Exception) -> None:
        self._last_error = str(exc)
        self._last_error_at = datetime.datetime.now(TZ_SHANGHAI).isoformat()
        self._last_error_slot = slot.snapshot_id
        self._error_count += 1
        logger.exception("snapshot collector slot failed: %s", slot.snapshot_id)
        self._record_failed_slot(slot, exc)

    def _record_failed_slot(self, slot: Any, exc: Exception) -> None:
        """超时/异常槽位落一条 failed 运行记录（2026-10-09 审计 P2-D）。

        此前超时只更新内存 last_error（进程重启即消失），MongoDB runs 集合无痕——
        09-21 10:30 槽超时后查不到任何记录，违背 fail-visible 的持久可追溯要求。
        写失败不阻断调度循环（MongoDB 不可用时只留日志；此时 run 记录本就无处可写）。
        """
        from backend.snapshot_collector.state import record_run as _record_run

        try:
            from backend.snapshot_collector.service_factory import (
                create_snapshot_collector_repository,
            )

            _record_run(
                create_snapshot_collector_repository(),
                {
                    "runId": f"failed-{slot.snapshot_id}-{int(time.time() * 1000)}",
                    "datasetId": self.dataset_id,
                    "snapshotId": slot.snapshot_id,
                    "snapshotType": slot.snapshot_type,
                    "tradingDate": slot.trading_date,
                    "slotTime": slot.slot_time,
                    "status": "failed",
                    "deduped": False,
                    "dryRun": False,
                    "blockingIssues": ["slot_error"],
                    "error": str(exc)[:500],
                },
            )
        except Exception:
            logger.exception(
                "failed to record failed-slot run record %s", slot.snapshot_id
            )


# Module-level singleton — start/stop via the FastAPI lifespan or CLI.
snapshot_collector_scheduler = SnapshotCollectorScheduler()




# ── 韭研公社异动每日采集（交易日 12:05 midday / 15:35 final，每日各 ≤1 次） ──────────

_JIUYAN_ATTEMPTS = (
    (datetime.time(12, 5), "midday"),
    # 15:35 版可能不完整（韭研盘后补名单，2026-11-04 实测 44 只/晚间 136）：
    # 完整性由 17:00 盘后链预检 run_jiuyan_preflight 保障（探针对账，不一致先补齐）。
    (datetime.time(15, 35), "final"),
)

# 题材语料采集时点（2026-10-23 v4 换源）：事件层唯一权威源=开盘啦（韭研 timeline/早报退役，
# 重叠实测见 theme-corpus-extra-sources-survey-20261023.md §8；晨间例外见
# auction-preopen-catalyst-preregistration-20261114.md）。
# 盘前 08:45：开盘啦题材事件+新闻流+日历（当日炒事件池 + 前瞻）；
# 盘前 09:05（preopen2，2026-11-14 用户裁决 A 阶段）：KPL 二次刷新——覆盖 08:45–09:25
# 发布窗（基线实测 11-03 09:21 发布新闻 11:46 才入库），末次最坏 09:05+8min=09:13 < 09:26 竞价投喂；
# 盘前早报三尝试槽（morning1/2/3，2026-11-14 晨间例外裁决 B 阶段）：韭研早报
# `timeline/news` 只供 09:26 竞价链；当日 ok 档在库即短路零 HTTP，not_published 等下一槽；
# 首槽发布时点校准规则见预登记 §3（首槽=max(08:30, 发布+5min)，≤3 次、末次 ≤09:15）。
# 盘前 THS 快讯两尝试槽（flash1/2，2026-11-14 C 阶段裁决）：同花顺 7×24 隔夜快讯兑底层，
# 当日 meta ok 档在库即短路零 HTTP；日预算 8（红线 9 已登记）。
# 盘中 11:45（2026-11-02 用户裁决 B）：KPL 刷新——当日新闻流尽早进语料
#（盘中新出题材新闻如 10:41 研讨会此前要等 16:10 才进语料）；
# 收盘后 16:10：开盘啦刷新（当日新闻流收全）+ 韭研产业树正文（无 KPL 对应物，保留）。
_THEME_CORPUS_ATTEMPTS = (
    (datetime.time(8, 30), "morning1", ("jiuyan_morning",)),
    (datetime.time(8, 45), "preopen", ("kpl",)),
    (datetime.time(8, 50), "morning2", ("jiuyan_morning",)),
    (datetime.time(8, 50), "flash1", ("ths_flash",)),
    (datetime.time(9, 5), "preopen2", ("kpl",)),
    (datetime.time(9, 10), "morning3", ("jiuyan_morning",)),
    (datetime.time(9, 10), "flash2", ("ths_flash",)),
    (datetime.time(11, 45), "midday", ("kpl",)),
    (datetime.time(16, 10), "postclose", ("kpl", "jiuyan")),
)

# 午盘投喂已于 2026-11-03 用户裁决移除：午盘只采名单不投喂不打标，盘后链全量投喂。
# 题材层龙头投喂时点（2026-10-20 用户裁决「每日自动投喂、累积到 20 交易日」；
# **2026-10-30 用户裁决改 17:30**：晚于 16:10 题材语料刷新 + 15:35 收盘名单（名单完整性
# 由 17:00 盘后链预检补齐保障，2026-11-04）。**2026-11-11 推翻注**：原改时动机「龙虎榜榜
# 约 17:00 盘后生成、当日事实行当日可得」对主榜 HisBeOnTheLHB 不成立（17:30~21:37 实证仍空，
# 约 17:00 生成的是席位榜）；主榜事实由 C 席位兜底 + B 补齐链（00:30/07:10）保障，见 §5.4。
# 每日 1 call/龙头（2026-11-11 实测 22 doc ≈112k tokens/日，旧 13 只 ≈29k 为旧口径），
# 子进程幂等（同股同日不重复投喂）。
_THEME_LEADER_LABEL_AT = datetime.time(17, 30)
# 失败重试：每日最多 3 次，间隔 ≥10 分钟（防一次通道抖动吃掉整天 pilot 样本）
_THEME_LEADER_MAX_ATTEMPTS = 3
_THEME_LEADER_RETRY_AFTER = datetime.timedelta(minutes=10)
# 龙虎榜补齐时点（B，2026-11-11 用户裁决；时点经 11-11 夜实测钉死）：HisBeOnTheLHB
# 主榜凌晨批处理生成——11-11 23:42 仍结构化空态，00:08 实测到达（探针 00:12 捕获
# groups=18/stocks=123），生成窗口 (23:42, 00:12]。故 00:30 凌晨时点同夜补齐（主榜
# 到达后、次日竞价前）+ 07:10 次晨保险（生成延迟时承接）；旧 21:30 晚间时点实证必空跑
# 已废。函数内 lookback=5 自愈，任一时点可补历史 pending 日；零 token 探针，有新数据
# 才定向重跑；每时点每日一次尝试，失败由下一时点/次日自愈（进程重启后当前时点自动补）。
_THEME_LEADER_LHB_BACKFILL_SLOTS = (
    (datetime.time(0, 30), "night"),
    (datetime.time(7, 10), "morning"),
)

# 竞价龙头晨间投喂时点（vA1，2026-11-13 预登记 A1；2026-11-19 用户裁决 1+2 前移）：
# 09:25:20 = 9:25 撮合冻结 + pid8 首帧实测 09:25:13 在库（3006 竞价 lane 已于
# 2026-11-19 退役，时点依据=pid8 首帧 + MBL 撮合终值档）；run 内并行取数 + 40s join 预算保 09:26 deadline（实测旧 09:26 槽因 run 串行
# 耗时投喂完成 09:28:28–09:29:14，见预登记增补三）。失败重试每日最多 3 次、间隔 90s
# （赶在 09:30 派发硬截止前幂等补失败 doc；越截止重试全跳过即终态）。
_AUCTION_LEADER_LABEL_AT = datetime.time(9, 25, 20)
# 窗上界（B，2026-11-19 用户裁决）：窗外一律不跑（含重启后 first_run 场景），
# 一次性落 abandoned_window 终态（fail-visible），杜绝 12:33 重启补跑类事故（D2）。
_AUCTION_LEADER_WINDOW_END = datetime.time(9, 35)
_AUCTION_LEADER_MAX_ATTEMPTS = 3
# 快速重试：retry_due 自 attempt 开始时刻（lastAt）+90s 到期，首跑耗时 ≥90s 则完成后
# 的下一 tick 即重试，赶在 09:30 派发硬截止前；幂等只补失败 doc（done=status ok 跳过）；
# 越截止后重试全跳过 → run_ok=True 终态停（宁缺不拖，skippedDeadline 披露）。
_AUCTION_LEADER_RETRY_AFTER = datetime.timedelta(seconds=90)
# 当日结局回填时点（16:10 盘后：daban pool 日档已收全；零 token，lookback 自愈）
_AUCTION_LEADER_SETTLE_AT = datetime.time(16, 10)
# 竞价撮合终值早盘槽（2026-11-20 用户裁决 + App 源码定案）：09:25:00 撮合完成后
# 09:26 采集 MorningBiddingList 撮合后冻结快照（原 Type=7 幻影退役）——常态零外呼
# 投影 labeling 链 raw 快照，缺档直采兜底 ≤1 发；早盘即有终值权威，derive 开盘涨幅
# 单主链=MBL（2026-11-20 用户裁决 TDX 应急退役）；非覆盖股开盘涨幅缺席披露。
# 16:10 保留缺档/partial 档自愈（已有完好档跳过零外呼）；直采预算 ≤2 发/日，_post_form ≥2s 锁。
_AUCTION_MATCHED_MORNING_AT = datetime.time(9, 26)
# 终值闸门槽（2026-11-20 任务 A/C）：09:25:35 供给 matched，保 09:25:40 硬闸门
# （龙头 09:26 前选出硬约束）。常态零外呼=kpl_mbl_series 撮合后帧投影（archiver
# 60s 轮询，实测 09:25:34 帧 pct/amount 89/89 吻合 09:26:20 冻结档；09:24:29 帧
# 仍盘前虚拟态）；无撮合后帧→直采兜底 ≤1 发（同参数无新源，预算 fix-plan §11）。
# 09:26 早盘槽随后 raw 冻结下界档零外呼升级（upgrade_gate）。
_AUCTION_MATCHED_GATE_AT = datetime.time(9, 25, 35)
# 盘初 60s 确认观测面三槽（2026-11-21 用户裁决 3：腾讯批量 3 发轮询，预算登记
# 见 auction_open_check 头注）：09:25-09:30 撤单盲区观测——roster 出榜 absorb/lock
# 股盘初 60s 现价/买一/开盘价，确认结论首版只落库披露不改写 formTag。
# 60s tick 粒度（同闸门槽模式）；窗门 [09:30,09:32) 窗外零外呼，错过槽缺席披露。
_AUCTION_OPEN_CHECK_SLOTS = (datetime.time(9, 30, 5), datetime.time(9, 30, 35),
                             datetime.time(9, 31, 5))


# 竞价形态结局回填 EOD 槽（2026-11-21 用户裁决批次 3，15:30，零 token）：双口径
# （sealedT/t1 溢价，买入锚=T open）；TDX 日线预算每股 1 发/日 ≤30 发（红线 10）。
# 15:30 跑当日（t1 棒未出 → partial_t1_pending 披露）；lookback 3 交易日自愈
# ——T−1/T−2 的 t1 字段次日棒出后由同槽补齐（幂等 upsert）。
_AUCTION_OUTCOME_EOD_AT = datetime.time(15, 30)


def _parse_iso(v: Any) -> datetime.datetime | None:
    try:
        return datetime.datetime.fromisoformat(str(v)) if v else None
    except (TypeError, ValueError):
        return None


# ── 日级 run 状态持久化（A，2026-11-19 用户裁决 D1）────────────────────────────
# scheduler 纯内存 state（{date, done}）任何重启后 first_run=True → 补跑（事故：
# 12:33:10 重启 → 12:33:40 补跑竞价链烧 jev token + 双龙头）。本节把两链
# （auction_leader_label / theme_leader_label）的 first_run /
# retry_due 判定与 attempts 记账搬到 MongoDB 日档，内存 state["done"] 降级为缓存。
# 两链同构共用一集合，doc _id="{chain}:{date}"（勘察结论：missed-slot 走的
# record_run 是快照槽专用通道，不复用；无 kpl_collector_events 集合）。
# 单写者 = scheduler 本循环（§1.2-1）；读写失败 logger.exception 留痕不静默
# （fail-visible）。读失败 = 「不可判定」，与「无档」严格区分：无档才允许按
# first_run 处理；不可判定时本 tick 跳过（宁可不跑，不冒重启+DB 故障叠加
# 误跑烧 jev 的风险——theme 链单次 ≈112k tokens），下一 tick DB 恢复后自然续上。
_LABEL_RUN_STATE_COLLECTION = "hotlist_jev_label_run_state"
_LOAD_FAILED: dict = {"__label_run_state_load_failed__": True}  # 读失败哨兵


def _label_run_state_db() -> Any:
    from backend.data.repositories.repository_factory import get_runtime_mongodb_database
    return get_runtime_mongodb_database()


def _label_state_iso(now: datetime.datetime) -> str:
    return now.astimezone(TZ_SHANGHAI).isoformat(timespec="seconds")


def _label_state_load(key: str, date: str) -> dict | None:
    try:
        return _label_run_state_db()[_LABEL_RUN_STATE_COLLECTION].find_one(
            {"_id": f"{key}:{date}"})
    except Exception:
        logger.exception("label run state load failed: %s %s", key, date)
        return _LOAD_FAILED


def _label_state_terminal(doc: dict | None) -> bool:
    """当日终态：已 ok 或已窗外放弃——first_run/retry_due 均不再触发。"""
    return bool(doc and (doc.get("lastOk") or doc.get("abandonedWindow")))


def _persisted_first_run(key: str, date: str, *,
                         in_memory_done: bool) -> tuple[bool, dict | None]:
    """first_run = 持久层无当日 ok/已跑标记（attempts>0 也算已跑）；返回 (first_run, doc)。

    读失败（不可判定）时：内存 done 则按内存语义不跑；否则本 tick 跳过（False），
    防重启+DB 故障叠加误跑烧 token（D1 侧门，2026-11-19 review 修复）。
    """
    if in_memory_done:
        return False, None
    doc = _label_state_load(key, date)
    if doc is _LOAD_FAILED:
        logger.warning("label run state 不可判定（读失败），本 tick 跳过：%s %s",
                       key, date)
        return False, None
    if doc is None:
        return True, None
    if _label_state_terminal(doc) or int(doc.get("attempts") or 0) > 0:
        return False, doc
    return True, doc


def _persisted_retry_due(key: str, date: str, *, max_attempts: int,
                         retry_after_s: float, now: datetime.datetime) -> bool:
    """retry_due 依持久化 attempts/lastOk/lastAt（重启后不失真）。"""
    doc = _label_state_load(key, date)
    if doc is None or doc is _LOAD_FAILED or _label_state_terminal(doc):
        return False
    if int(doc.get("attempts") or 0) >= max_attempts:
        return False
    last_at = _parse_iso(doc.get("lastAt"))
    return last_at is None or (now - last_at).total_seconds() >= retry_after_s


def _label_state_mark_attempt(key: str, date: str, *, now: datetime.datetime) -> int:
    """执行前预写 attempts+1 / lastOk=False / lastAt（崩溃也留痕，重启依 lastAt 判重试）。"""
    doc = _label_state_load(key, date)
    if doc is None or doc is _LOAD_FAILED:
        doc = {}
    attempts = int(doc.get("attempts") or 0) + 1
    iso = _label_state_iso(now)
    try:
        _label_run_state_db()[_LABEL_RUN_STATE_COLLECTION].update_one(
            {"_id": f"{key}:{date}"},
            {"$set": {"chain": key, "tradingDate": date,
                      "firstRunAt": doc.get("firstRunAt") or iso,
                      "attempts": attempts, "lastOk": False,
                      "lastAt": iso, "updatedAt": iso}},
            upsert=True)
    except Exception:
        logger.exception("label run state mark attempt failed: %s %s", key, date)
    return attempts


def _label_state_mark_result(key: str, date: str, *, attempts: int, ok: bool,
                             result: Any, now: datetime.datetime,
                             abandoned: bool = False) -> None:
    """执行后落账 lastOk/lastResult(截断)/lastAt；abandoned=True 写窗外放弃终态。"""
    doc = _label_state_load(key, date)
    if doc is None or doc is _LOAD_FAILED:
        doc = {}
    iso = _label_state_iso(now)
    # lastResult 存结构化 dict（供查询/审计）；非 dict 结果截断 JSON 串兑底
    if isinstance(result, dict):
        last_result: Any = result
    else:
        last_result = json.dumps(result, ensure_ascii=False, default=str)[:2000]
    patch: dict[str, Any] = {
        "chain": key, "tradingDate": date,
        "firstRunAt": doc.get("firstRunAt") or iso,
        "attempts": max(int(attempts or 0), 1),
        "lastOk": bool(ok),
        "lastResult": last_result,
        "lastAt": iso, "updatedAt": iso}
    if abandoned:
        patch["abandonedWindow"] = True
    # attempt 历史（2026-11-24）：lastResult 单槽会被下一次 attempt 覆写——
    # 11-24 实测 run1 个股相异常退出后证据丢失无法归因，重启烧 6min。逐次
    # 追加摘要（读改写 $set，不依赖 $push；过大结果截断，审计面可归因）。
    history_entry = {"attempt": max(int(attempts or 0), 1), "ok": bool(ok),
                     "at": iso,
                     "result": last_result if isinstance(last_result, dict)
                     else str(last_result)[:600]}
    history = list(doc.get("attemptHistory") or [])
    history.append(history_entry)
    patch["attemptHistory"] = history
    try:
        _label_run_state_db()[_LABEL_RUN_STATE_COLLECTION].update_one(
            {"_id": f"{key}:{date}"}, {"$set": patch}, upsert=True)
    except Exception:
        logger.exception("label run state mark result failed: %s %s", key, date)


async def _auction_leader_slot_tick(sched: "SnapshotCollectorScheduler",
                                    state: dict, now: datetime.datetime,
                                    trading_date: str, run_once: Any) -> None:
    """竞价龙头晨间投喂槽决策（A 持久化 + B 窗上界，2026-11-19 用户裁决）。

    - first_run/retry_due/attempts 全走持久化日档，重启不再失忆补跑（D1）；
    - 窗上界 09:35：窗外一律不跑（含重启 first_run 场景），一次性落
      abandoned_window 终态（D2，fail-visible）；
    - status 种子：持久化 attempt 回填 sched._auction_leader_last，status 端点
      attempt 跨重启不回退（§4 实弹判据）。
    """
    key = "auction_leader_label"
    if now.time() >= _AUCTION_LEADER_WINDOW_END:
        if not state.get("auction_leader_abandoned"):
            state["auction_leader_abandoned"] = True
            doc = _label_state_load(key, trading_date)
            if doc is _LOAD_FAILED:
                # 读失败：当日状态不可判定，不落放弃终态（防 $set 覆写未知 ok 终态）；
                # 下一 tick DB 恢复后由 terminal 守卫补齐（读失败已在 load 内留痕）
                logger.warning("auction leader label 窗外放弃读状态失败，终态延后：%s",
                               trading_date)
            elif not _label_state_terminal(doc):
                _label_state_mark_result(
                    key, trading_date,
                    attempts=max(int((doc or {}).get("attempts") or 0), 1),
                    ok=False,
                    result={"state": "abandoned_window",
                            "reason": "attempt/restart after window end "
                                      f"{_AUCTION_LEADER_WINDOW_END.isoformat()}; "
                                      "no run, no jev tokens"},
                    abandoned=True, now=now)
                logger.info("auction leader label 窗外放弃（%s 已过窗上界 %s）",
                            trading_date, _AUCTION_LEADER_WINDOW_END.isoformat())
        return
    if now.time() < _AUCTION_LEADER_LABEL_AT:
        return
    first_run, run_doc = _persisted_first_run(
        key, trading_date, in_memory_done=key in state["done"])
    if run_doc and not sched._auction_leader_last:
        sched._auction_leader_last = {
            "ok": bool(run_doc.get("lastOk")),
            "attempt": int(run_doc.get("attempts") or 0),
            "at": run_doc.get("lastAt"),
            "restoredFromRunState": True}
    retry_due = (False if first_run else _persisted_retry_due(
        key, trading_date, max_attempts=_AUCTION_LEADER_MAX_ATTEMPTS,
        retry_after_s=_AUCTION_LEADER_RETRY_AFTER.total_seconds(), now=now))
    if not (first_run or retry_due):
        return
    state["done"].add(key)
    attempts = _label_state_mark_attempt(key, trading_date, now=now)
    state["auction_leader_attempts"] = attempts
    if not first_run:
        logger.info("auction leader label 重试第 %s 次（%s）", attempts, trading_date)
    auction_result = await asyncio.to_thread(run_once, trading_date)
    _label_state_mark_result(key, trading_date, attempts=attempts,
                             ok=bool(auction_result.get("ok")),
                             result=auction_result, now=now)
    sched._auction_leader_last = {**auction_result, "attempt": attempts,
                                  "at": now.isoformat(timespec="seconds")}
    logger.info("auction leader label %s: %s", trading_date,
                json.dumps(auction_result, ensure_ascii=False, default=str)[:200])


def jiuyan_enabled() -> bool:
    import os

    return os.environ.get("JIUYAN_ENABLED", "1") != "0"


def jiuyan_theme_collect_enabled() -> bool:
    """题材语料采集开关（L3；默认开，`JIUYAN_THEME_COLLECT_ENABLED=0` 关闭）。"""
    import os

    return os.environ.get("JIUYAN_THEME_COLLECT_ENABLED", "1") != "0"


async def run_jiuyan_attempt(date: str, kind: str) -> dict:
    from backend.operations.jiuyan_collect import collect_and_store

    return await asyncio.to_thread(collect_and_store, date, kind)


async def run_jiuyan_loop(sched: "SnapshotCollectorScheduler") -> None:
    """交易日 12:05 采 midday、15:35 采 final（每日各 ≤1 次）；authFailed 自愈重试一次
    （清缓存重新解析，可触发浏览器铸造/登录，见 jiuyan_auth），仍失败如实记状态。

    2026-11-03 用户裁决：午盘只采名单（落 `jiuyan_action` 供盘中读口），不投喂不打标；
    投喂打标统一在 17:00 盘后链 `jiuyanLabel` 步全量执行（单日每股一次幂等保留）。

    与主采集循环互不阻塞（collect 走 asyncio.to_thread）。60s 轮询足够（时点粒度=分钟）。
    """
    from backend.snapshot_collector.trading_calendar import trading_date_from_ts

    state: dict[str, Any] = {"date": None, "done": set()}
    while True:
        try:
            if not jiuyan_enabled():
                await asyncio.sleep(300)
                continue
            now = datetime.datetime.now(TZ_SHANGHAI)
            trading_date = trading_date_from_ts(int(now.timestamp() * 1000))
            if trading_date:
                if state["date"] != trading_date:
                    state = {"date": trading_date, "done": set()}
                for attempt_time, kind in _JIUYAN_ATTEMPTS:
                    if kind in state["done"]:
                        continue
                    if (now.hour, now.minute) >= (attempt_time.hour, attempt_time.minute):
                        state["done"].add(kind)
                        result = await run_jiuyan_attempt(trading_date, kind)
                        sched._jiuyan_last = {**result, "at": now.isoformat(timespec="seconds")}
                        logger.info("jiuyan collect %s %s: %s", kind, trading_date,
                                    json.dumps(result, ensure_ascii=False, default=str)[:200])
                        break
                # 题材/事件语料（L3，2026-10-20）：盘前 08:45 取当日+未来事件日历，
                # 盘中 11:45 KPL 刷新（2026-11-02 用户裁决 B：当日新闻流尽早进语料），
                # 收盘后 16:10 刷新板块催化正文。失败只记状态，不影响异动采集与打标。
                if jiuyan_theme_collect_enabled():
                    for theme_time, theme_kind, theme_collectors in _THEME_CORPUS_ATTEMPTS:
                        key = f"theme:{theme_kind}"
                        if key in state["done"]:
                            continue
                        if (now.hour, now.minute) >= (theme_time.hour, theme_time.minute):
                            # 早报/快讯槽独立开关：关闭时不占子进程
                            if theme_collectors == ("jiuyan_morning",):
                                from backend.operations.jiuyan_morning_collect import morning_enabled
                                if not morning_enabled():
                                    state["done"].add(key)
                                    continue
                            if theme_collectors == ("ths_flash",):
                                from backend.operations.ths_flash_collect import flash_enabled
                                if not flash_enabled():
                                    state["done"].add(key)
                                    continue
                            state["done"].add(key)
                            from backend.operations.schedule import run_theme_corpus_collect_once
                            theme_result = await asyncio.to_thread(
                                run_theme_corpus_collect_once, trading_date,
                                collectors=theme_collectors)
                            sched._jiuyan_theme_last = {
                                **theme_result, "at": now.isoformat(timespec="seconds")}
                            morning_res = ((theme_result.get("collectors") or {})
                                           .get("jiuyan_morning"))
                            if morning_res is not None:
                                sched._jiuyan_morning_last = {
                                    **morning_res, "slot": theme_kind,
                                    "at": now.isoformat(timespec="seconds")}
                            flash_res = ((theme_result.get("collectors") or {})
                                         .get("ths_flash"))
                            if flash_res is not None:
                                sched._ths_flash_last = {
                                    **flash_res, "slot": theme_kind,
                                    "at": now.isoformat(timespec="seconds")}
                            logger.info("jiuyan theme corpus %s %s: %s", theme_kind, trading_date,
                                        json.dumps(theme_result, ensure_ascii=False,
                                                   default=str)[:200])
                            break
                # 终值闸门槽（09:25:35，任务 A/C，advisory）：09:25:40 硬闸门前提；
                # 常态零外呼帧投影，缺帧直采兜底 ≤1 发；重启补跑=投影幂等零外呼。
                if now.time() >= _AUCTION_MATCHED_GATE_AT:
                    mtg_key = "auction_matched_gate"
                    if mtg_key not in state["done"]:
                        state["done"].add(mtg_key)
                        from backend.operations.schedule import run_auction_matched_gate_once
                        mtg_result = await asyncio.to_thread(
                            run_auction_matched_gate_once, trading_date)
                        sched._auction_matched_gate_last = {
                            **mtg_result,
                            "at": now.isoformat(timespec="seconds")}
                        logger.info("auction matched gate %s: %s", trading_date,
                                    json.dumps(mtg_result, ensure_ascii=False,
                                               default=str)[:300])
                # 竞价撮合终值早盘槽（MBL 撮合后快照，2026-11-20 用户裁决，09:26，advisory）；
                # 重启补跑安全：run 内已有完好档跳过零外呼（doc 存在性幂等）；
                # upgrade_gate：闸门帧投影档 → raw 冻结下界档零外呼升级覆写。
                if now.time() >= _AUCTION_MATCHED_MORNING_AT:
                    mtm_key = "auction_matched_morning"
                    if mtm_key not in state["done"]:
                        state["done"].add(mtm_key)
                        from backend.operations.schedule import run_auction_matched_once
                        mtm_result = await asyncio.to_thread(
                            run_auction_matched_once, trading_date,
                            upgrade_gate=True)
                        sched._auction_matched_last = {
                            **mtm_result, "slot": "morning",
                            "at": now.isoformat(timespec="seconds")}
                        logger.info("auction matched morning %s: %s", trading_date,
                                    json.dumps(mtm_result, ensure_ascii=False,
                                               default=str)[:300])
                # 盘初 60s 确认观测面：已挪至独立定时循环 run_auction_open_check_loop
                # （2026-11-21 用户裁决，后续项 5 串行解耦）：原串行块内龙头打标
                # （jev ~3–4min + 重试）可挡观测窗（评审 P2-4 残余风险），解耦后
                # 打标阻塞不再波及观测槽。
                # 竞价龙头晨间投喂（09:25:20，vA1 预登记 A1；2026-11-19 裁决 1+2 前移）
                # + A 持久化 / B 窗上界（2026-11-19 用户裁决）：决策逻辑抽到
                # _auction_leader_slot_tick（可测），此处只保留开关门控。
                if now.time() >= _AUCTION_LEADER_LABEL_AT:
                    from backend.operations.schedule import (
                        run_auction_leader_label_once, auction_leader_label_enabled)
                    if auction_leader_label_enabled():
                        await _auction_leader_slot_tick(
                            sched, state, now, trading_date,
                            run_auction_leader_label_once)
                # 题材层龙头投喂（17:30，2026-10-30 用户裁决改时）：独立集合/独立题集代际。
                # **限次退避重试**：失败（通道/取数/子进程）不一次判死——否则 8001 重启撞上
                # 通道短暂不可用就会让那一天永远补不上（2026-10-20 实测：代理挂 → 9/9 degraded）。
                # 规则：每日最多 `_THEME_LEADER_MAX_ATTEMPTS` 次，两次间隔 ≥ `_THEME_LEADER_RETRY_AFTER`。
                if now.time() >= _THEME_LEADER_LABEL_AT:
                    from backend.operations.schedule import (
                        run_theme_leader_label_once, theme_leader_label_enabled)
                    if theme_leader_label_enabled():
                        # A 持久化（2026-11-19 用户裁决，同构推广）：同上，防重启补跑
                        # 重烧 jev（本链每日 ≈112k tokens，重启失忆代价最大）。
                        th_first, _th_doc = _persisted_first_run(
                            "theme_leader_label", trading_date,
                            in_memory_done="theme_leader_label" in state["done"])
                        th_retry = (False if th_first else _persisted_retry_due(
                            "theme_leader_label", trading_date,
                            max_attempts=_THEME_LEADER_MAX_ATTEMPTS,
                            retry_after_s=_THEME_LEADER_RETRY_AFTER.total_seconds(),
                            now=now))
                        if th_first or th_retry:
                            state["done"].add("theme_leader_label")
                            attempts = _label_state_mark_attempt(
                                "theme_leader_label", trading_date, now=now)
                            state["theme_leader_attempts"] = attempts
                            if not th_first:
                                logger.info("theme leader label 重试第 %s 次（%s）",
                                            attempts, trading_date)
                            leader_result = await asyncio.to_thread(
                                run_theme_leader_label_once, trading_date)
                            _label_state_mark_result(
                                "theme_leader_label", trading_date,
                                attempts=attempts, ok=bool(leader_result.get("ok")),
                                result=leader_result, now=now)
                            sched._theme_leader_last = {
                                **leader_result, "attempt": attempts,
                                "at": now.isoformat(timespec="seconds")}
                            logger.info("theme leader label %s: %s", trading_date,
                                        json.dumps(leader_result, ensure_ascii=False,
                                                   default=str)[:200])
                # 龙虎榜补齐（B，2026-11-11 用户裁决）：00:30 凌晨 / 07:10 次晨，
                # 零 token 探针 + 有新数据才定向重跑（lookback 自愈在函数内）。
                for bf_time, bf_slot in _THEME_LEADER_LHB_BACKFILL_SLOTS:
                    bf_key = f"theme_leader_lhb_backfill:{bf_slot}"
                    if bf_key in state["done"] or now.time() < bf_time:
                        continue
                    state["done"].add(bf_key)
                    from backend.operations.schedule import (
                        run_theme_leader_lhb_backfill_once, theme_leader_label_enabled)
                    if not theme_leader_label_enabled():
                        break
                    bf_result = await asyncio.to_thread(
                        run_theme_leader_lhb_backfill_once, trading_date)
                    sched._theme_leader_lhb_backfill_last = {
                        **bf_result, "slot": bf_slot,
                        "at": now.isoformat(timespec="seconds")}
                    logger.info("theme leader lhb backfill %s %s: %s", bf_slot, trading_date,
                                json.dumps(bf_result, ensure_ascii=False, default=str)[:300])
                    break
                # 竞价形态结局回填（15:30 EOD，2026-11-21 用户裁决批次 3，零 token；
                # lookback 3 日自愈）：TDX 日线双口径 sealedT/t1 溢价 →
                # hotlist_jev_auction_outcome + marketRegime 日档 outcome 块。
                if now.time() >= _AUCTION_OUTCOME_EOD_AT:
                    oc_out_key = "auction_outcome"
                    if oc_out_key not in state["done"]:
                        state["done"].add(oc_out_key)
                        from backend.operations.schedule import run_auction_outcome_once
                        oc_out_result = await asyncio.to_thread(
                            run_auction_outcome_once, trading_date)
                        sched._auction_outcome_last = {
                            **oc_out_result, "at": now.isoformat(timespec="seconds")}
                        logger.info("auction outcome %s: %s", trading_date,
                                    json.dumps(oc_out_result, ensure_ascii=False,
                                               default=str)[:300])
                # 竞价龙头当日结局回填（16:10，零 token；lookback 5 日自愈）
                if now.time() >= _AUCTION_LEADER_SETTLE_AT:
                    st_key = "auction_leader_settle"
                    if st_key not in state["done"]:
                        state["done"].add(st_key)
                        from backend.operations.schedule import (
                            run_auction_leader_settle_once, auction_leader_label_enabled)
                        if auction_leader_label_enabled():
                            st_result = await asyncio.to_thread(
                                run_auction_leader_settle_once, trading_date)
                            sched._auction_leader_settle_last = {
                                **st_result, "at": now.isoformat(timespec="seconds")}
                            logger.info("auction leader settle %s: %s", trading_date,
                                        json.dumps(st_result, ensure_ascii=False,
                                                   default=str)[:300])
                # 竞价撮合终值（MBL 撮合后快照；2026-11-19 裁决②；2026-11-20 增挂 09:26 早盘槽，
                # 16:10 降缺档/partial 档自愈，refresh_partial=True，advisory）
                if now.time() >= _AUCTION_LEADER_SETTLE_AT:
                    mt_key = "auction_matched"
                    if mt_key not in state["done"]:
                        state["done"].add(mt_key)
                        from backend.operations.schedule import run_auction_matched_once
                        mt_result = await asyncio.to_thread(
                            run_auction_matched_once, trading_date,
                            refresh_partial=True)
                        sched._auction_matched_last = {
                            **mt_result, "slot": "postclose",
                            "at": now.isoformat(timespec="seconds")}
                        logger.info("auction matched %s: %s", trading_date,
                                    json.dumps(mt_result, ensure_ascii=False,
                                               default=str)[:300])
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("jiuyan scheduler cycle failed")
            sched._jiuyan_last = {"status": "loop_error", "at": datetime.datetime.now(TZ_SHANGHAI).isoformat()}
            await asyncio.sleep(60)


async def run_auction_open_check_loop(sched: "SnapshotCollectorScheduler") -> None:
    """盘初 60s 确认观测面独立定时循环（2026-11-21 用户裁决：后续项 5 串行解耦）。

    三槽 09:30:05/09:30:35/09:31:05 从 run_jiuyan_loop 串行块挪出（评审 P2-4
    残余风险关闭）：同循环内龙头打标含 jev 叙事（~3–4min）+ 重试可挡观测窗，
    极端时第 3 槽缺席；本循环独立 task（同进程同 DB，单写者不变），打标阻塞
    不再波及观测窗。

    合同原样迁移：30s tick 粒度（第 3 槽 09:31:05 距窗尾 09:32 仅 55s，tick 须
    ＜55s 保相位不利时仍caught；60s tick 最坏延迟≈60s 会漏第 3 槽）；同槽幂等
    （重启补跑不重发，done 按日重置）；窗门 [09:30,09:32) 与预算 ≤3 发/lastCallAt
    节奏门控单源在 run_open_check_once（本循环只做槽位决策，窗外零外呼缺席披露不变）。
    开关仅 AUCTION_OPEN_CHECK_ENABLED（解耦后不再继承 JIUYAN_ENABLED 门）。
    失败下一槽自愈；本层异常只留痕不退出（fail-visible）。"""
    from backend.snapshot_collector.trading_calendar import trading_date_from_ts

    state: dict[str, Any] = {"date": None, "done": set()}
    while True:
        try:
            now = datetime.datetime.now(TZ_SHANGHAI)
            trading_date = trading_date_from_ts(int(now.timestamp() * 1000))
            if trading_date:
                if state["date"] != trading_date:
                    state = {"date": trading_date, "done": set()}
                await _auction_open_check_tick(sched, state, now, trading_date)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("auction open check loop tick failed")
        await asyncio.sleep(30)


async def _auction_open_check_tick(sched: "SnapshotCollectorScheduler",
                                   state: dict[str, Any],
                                   now: datetime.datetime,
                                   trading_date: str) -> None:
    """观测面单 tick 槽位决策（可测，同 _auction_leader_slot_tick 范式）：
    到点未跑的槽逐个补跑；同槽幂等靠 state["done"]（按日重置）；开关关闭时
    槽位照记 done（当日不再尝试）；窗外/预算/节奏门控单源在 run_open_check_once。"""
    for oc_slot in _AUCTION_OPEN_CHECK_SLOTS:
        oc_key = oc_slot.isoformat()
        if oc_key in state["done"] or now.time() < oc_slot:
            continue
        state["done"].add(oc_key)
        from backend.operations.schedule import (
            run_auction_open_check_once, auction_open_check_enabled)
        if not auction_open_check_enabled():
            continue
        oc_result = await asyncio.to_thread(
            run_auction_open_check_once, trading_date, oc_key)
        sched._auction_open_check_last = {
            **oc_result, "at": now.isoformat(timespec="seconds")}
        logger.info("auction open check %s %s: %s", trading_date, oc_key,
                    json.dumps(oc_result, ensure_ascii=False, default=str)[:300])
