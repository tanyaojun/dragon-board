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
        # 韭研公社异动支线（交易日 15:35 final，每日 ≤1 次；
        # 2026-12-10 用户裁决：midday 午盘采集已拆除，只保留收盘后采集；
        # 2026-11-04 用户裁决：15:35 版可能不完整（韭研盘后补名单），完整性由
        # 17:00 盘后链预检 run_jiuyan_preflight 保障：远端探针 vs 落库，不一致先补齐）
        self._jiuyan_task: asyncio.Task[None] | None = None
        self._jiuyan_last: dict[str, Any] | None = None
        self._jiuyan_theme_last: dict[str, Any] | None = None
        # 早报晨间采集最近一次尝试结果（2026-11-14 晨间例外；jiuyan_morning 槽专用）
        self._jiuyan_morning_last: dict[str, Any] | None = None
        # THS 快讯采集最近一次尝试结果（2026-11-14 C 阶段；ths_flash 槽专用）
        self._ths_flash_last: dict[str, Any] | None = None
        # KPL 文章栏目采集最近一次尝试结果（2026-11-30；kpl_article 槽专用）
        self._kpl_article_last: dict[str, Any] | None = None
        # 题材层龙头投喂（17:30，2026-10-30 用户裁决改时；每日 ≈112k tokens 包络
        # （2026-11-11 实测 22 doc，旧 ≈29k 为 13 龙头旧口径），幂等；龙虎榜主榜晚于
        # 挂链生成，由 C 席位兜底 + B 补齐链保障，见 _THEME_LEADER_LHB_BACKFILL_SLOTS）
        self._theme_leader_last: dict[str, Any] | None = None
        # 龙虎榜补齐（B，2026-11-11 用户裁决：00:30 凌晨/07:10 次晨两时点，零 token 探针+定向重跑）
        self._theme_leader_lhb_backfill_last: dict[str, Any] | None = None
        # 竞价龙头晨间链（vA1，2026-11-13 预登记：09:26 投喂；16:10 结局回填/
        # 自愈槽已拆除 2026-11-30 用户裁决——收盘后不再自动跑竞价链）
        self._auction_leader_last: dict[str, Any] | None = None
        self._auction_matched_last: dict[str, Any] | None = None
        self._auction_matched_gate_last: dict[str, Any] | None = None
        # 竞价列表冻结下界档审计槽（原打标链 MBL 审计线程移出，用户裁决）
        self._auction_bidding_audit_last: dict[str, Any] | None = None
        # 盘初确认观测面（2026-11-21 用户裁决 3；三槽最近一次结果）；
        # 独立定时循环 task（2026-11-21 用户裁决：后续项 5 串行解耦，评审 P2-4 关闭）
        self._auction_open_check_last: dict[str, Any] | None = None
        self._open_check_task: asyncio.Task[None] | None = None
        # 直播推送盘中补归档重试（2026-12-11 裁决：晨间失败当日自愈，≤1 次/日）
        self._auction_push_retry_last: dict[str, Any] | None = None
        self._push_retry_task: asyncio.Task[None] | None = None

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
        if self._push_retry_task is None or self._push_retry_task.done():
            self._push_retry_task = loop.create_task(run_auction_push_retry_loop(self))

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
        push_retry_task = self._push_retry_task
        self._push_retry_task = None
        if push_retry_task is not None:
            push_retry_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await push_retry_task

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
            "kplArticle": self._kpl_article_last,
            "themeLeader": self._theme_leader_last,
            "themeLeaderLhbBackfill": self._theme_leader_lhb_backfill_last,
            "auctionLeader": self._auction_leader_last,
            "auctionMatched": self._auction_matched_last,
            "auctionMatchedGate": self._auction_matched_gate_last,
            "auctionBiddingAudit": self._auction_bidding_audit_last,
            "auctionOpenCheck": self._auction_open_check_last,
            "auctionPushRetry": self._auction_push_retry_last,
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




# ── 韭研公社异动每日采集（交易日 15:35 final，每日 ≤1 次） ──────────

_JIUYAN_ATTEMPTS = (
    # 15:35 版可能不完整（韭研盘后补名单，2026-11-04 实测 44 只/晚间 136）：
    # 完整性由 17:00 盘后链预检 run_jiuyan_preflight 保障（探针对账，不一致先补齐）。
    # midday 午盘采集已拆除（2026-12-10 用户裁决：drop 午盘数据集，只保留收盘后采集）。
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
# 盘前 KPL 文章栏目两尝试槽（article1/2，2026-11-30 用户需求）：【盘前机会早知道】栏目
# （ForumsMsgColumn 体系，竞价链盘前催化第 3 源）；早刊 07:31 发布，首槽即覆盖；
# 当日 meta ok 档在库即短路零 HTTP；日预算 8（红线 9 已登记）。
_THEME_CORPUS_ATTEMPTS = (
    (datetime.time(8, 30), "morning1", ("jiuyan_morning",)),
    (datetime.time(8, 45), "preopen", ("kpl",)),
    (datetime.time(8, 50), "morning2", ("jiuyan_morning",)),
    (datetime.time(8, 50), "flash1", ("ths_flash",)),
    (datetime.time(8, 50), "article1", ("kpl_article",)),
    (datetime.time(9, 5), "preopen2", ("kpl",)),
    (datetime.time(9, 10), "morning3", ("jiuyan_morning",)),
    (datetime.time(9, 10), "flash2", ("ths_flash",)),
    (datetime.time(9, 10), "article2", ("kpl_article",)),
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
# 2026-11-19 退役，时点依据=pid8 首帧 + MBL 撮合终值档）。失败重试每日最多 3 次、
# 间隔 90s（幂等只补失败 doc；09:30 派发硬截止已拆除 2026-11-30 用户裁决）。
_AUCTION_LEADER_LABEL_AT = datetime.time(9, 25, 20)
# 窗上界（B，2026-11-19 用户裁决；2026-11-30 裁决 09:35→09:45）：窗外一律不跑
# （含重启后 first_run 场景），一次性落 abandoned_window 终态（fail-visible），
# 杜绝午间重启补跑类事故（D2）；放宽给拆截止后的重试链让路（run 无内截止，
# 长跑完成后仍有重试窗）。
_AUCTION_LEADER_WINDOW_END = datetime.time(9, 45)
_AUCTION_LEADER_MAX_ATTEMPTS = 3
# 快速重试：retry_due 自 attempt 开始时刻（lastAt）+90s 到期，首跑耗时 ≥90s 则完成后
# 的下一 tick 即重试；幂等只补失败 doc（done=status ok 跳过）。
_AUCTION_LEADER_RETRY_AFTER = datetime.timedelta(seconds=90)
# 16:10 结局回填/终值档自愈槽已拆除（2026-11-30 用户裁决：收盘后不再自动跑竞价链；
# 结算转手动 scripts/auction_leader_pilot_eval.py --write-outcome，缺档=缺席披露）。
# 竞价撮合终值早盘槽（2026-11-20 用户裁决 + App 源码定案）：09:25:00 撮合完成后
# 09:26 采集 MorningBiddingList 撮合后冻结快照（原 Type=7 幻影退役）——常态零外呼
# 投影 labeling 链 raw 快照，缺档直采兜底 ≤1 发；早盘即有终值权威，derive 开盘涨幅
# 单主链=MBL（2026-11-20 用户裁决 TDX 应急退役）；非覆盖股开盘涨幅缺席披露。
# 直采兜底每次运行 1 轮多页拉取（_post_form ≥2s 锁）；早盘槽窗内未成功逐分钟
# 重试，单日上限=闸门槽 1 轮 + 早盘槽 4 轮。
_AUCTION_MATCHED_MORNING_AT = datetime.time(9, 26)
# 终值闸门槽（2026-11-20 任务 A/C）：09:25:35 供给 matched，保 09:25:40 硬闸门
# （龙头 09:26 前选出硬约束）。常态零外呼=kpl_mbl_series 撮合后帧投影（archiver
# 60s 轮询，实测 09:25:34 帧 pct/amount 89/89 吻合 09:26:20 冻结档；09:24:29 帧
# 仍盘前虚拟态）；无撮合后帧→直采兜底 ≤1 发（同参数无新源，预算 fix-plan §11）。
# 09:26 早盘槽随后 raw 冻结下界档零外呼升级（upgrade_gate）。
_AUCTION_MATCHED_GATE_AT = datetime.time(9, 25, 35)
# 竞价列表冻结下界档审计槽（原打标链 MBL 审计线程移出，run 不等待不采集，
# 归档单写者=本槽）：09:26:00 = 撮合后逐股公布完成实测上界 09:25:50 + 10s 余量。
# 幂等：当日撮合后快照在场零外呼；失败 09:26–09:30 窗内逐分钟重试（≤4 次，
# 同原打标链重试预算），窗外/非交易日静默（endpooint 09:30 后 col2/col3 变实时值，
# 不再适作开盘口径归档）。
_AUCTION_BIDDING_AUDIT_AT = datetime.time(9, 26)
_AUCTION_BIDDING_AUDIT_STOP_AT = datetime.time(9, 30)
# jiuyan 调度循环睡眠上界 60s：槽时点粒度为分钟，另有秒偏移槽（上两常量）；
# 每轮睡到最近的分钟边界或秒级槽时点，槽的秒偏移被如实遵守。
_JIUYAN_LOOP_MAX_SLEEP_S = 60.0
_JIUYAN_SECOND_SLOTS = (_AUCTION_LEADER_LABEL_AT, _AUCTION_MATCHED_GATE_AT)


def jiuyan_loop_sleep_s(now: datetime.datetime) -> float:
    """调度循环本轮睡眠秒数：至最近的分钟边界或当日未到的秒级槽时点（+0.5s 余量），
    上限 60s、下限 1s。"""
    nxt = (now + datetime.timedelta(minutes=1)).replace(second=0, microsecond=0)
    for t in _JIUYAN_SECOND_SLOTS:
        at = now.replace(hour=t.hour, minute=t.minute, second=t.second, microsecond=0)
        if at > now:
            nxt = min(nxt, at)
    return max(1.0, min(_JIUYAN_LOOP_MAX_SLEEP_S, (nxt - now).total_seconds() + 0.5))
# 盘初 60s 确认观测面三槽（2026-11-21 用户裁决 3：腾讯批量 3 发轮询，预算登记
# 见 auction_open_check 头注）：09:25-09:30 撤单盲区观测——roster 出榜股
# 盘初 60s 现价/买一/开盘价，确认结论首版只落库披露不改写选股结果。
# 60s tick 粒度（同闸门槽模式）；窗门 [09:30,09:32) 窗外零外呼，错过槽缺席披露。
_AUCTION_OPEN_CHECK_SLOTS = (datetime.time(9, 30, 5), datetime.time(9, 30, 35),
                             datetime.time(9, 31, 5))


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
    - 窗上界 09:45（2026-11-30 裁决，原 09:35）：窗外一律不跑（含重启 first_run 场景），一次性落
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
    # 撮合档就绪屏障：当日 kpl_auction_matched.rows 非空才派发（与 run 结果
    # matchedReady 同一判据 auction_matched_ready）。未就绪本轮顺延且不计
    # attempt、不置 done（闸门/审计/早盘升级槽仍在供给，下一 tick 复判）；
    # 09:30:00（_AUCTION_BIDDING_AUDIT_STOP_AT，腾讯补源窗与审计重试窗同时
    # 关闭）后仍缺席则照常派发——读侧只认终值来源，产出降级披露不出现撮合前值。
    if now.time() < _AUCTION_BIDDING_AUDIT_STOP_AT:
        from backend.operations.auction_bidding_facts import auction_matched_ready
        try:
            matched_ready = auction_matched_ready(_label_run_state_db(), trading_date)
        except Exception:  # noqa: BLE001 — 就绪不可判按未就绪（下一 tick 复判）
            logger.exception("auction leader matched readiness check failed: %s",
                             trading_date)
            matched_ready = False
        if not matched_ready:
            prev = sched._auction_leader_last or {}
            sched._auction_leader_last = {
                **prev, "matched_not_ready": True,
                "matchedNotReadyAt": now.isoformat(timespec="seconds")}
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


async def _auction_matched_morning_slot_tick(sched: "SnapshotCollectorScheduler",
                                             state: dict, now: datetime.datetime,
                                             trading_date: str) -> None:
    """竞价撮合终值早盘槽决策（可测，同 _auction_leader_slot_tick 范式）：

    - [09:26, 09:30) 窗内未成功逐分钟重试、成功才记 done（同审计槽范式）；
      09:30 窗口关闭——腾讯补源窗门 [09:25,09:30) 同刻失效，此后不再有自动供给
      路径，晨跑槽就绪屏障以此档为派发前提；
    - 重启补跑安全：run 内已有完好档跳过零外呼（doc 存在性幂等）；
    - upgrade_gate：闸门帧投影档 → raw 冻结下界档零外呼升级覆写。
    """
    if not (_AUCTION_MATCHED_MORNING_AT <= now.time() < _AUCTION_BIDDING_AUDIT_STOP_AT):
        return
    mtm_key = "auction_matched_morning"
    if mtm_key in state["done"]:
        return
    from backend.operations.schedule import run_auction_matched_once
    mtm_result = await asyncio.to_thread(
        run_auction_matched_once, trading_date,
        upgrade_gate=True)
    if mtm_result.get("ok"):
        state["done"].add(mtm_key)
    sched._auction_matched_last = {
        **mtm_result, "slot": "morning",
        "at": now.isoformat(timespec="seconds")}
    logger.info("auction matched morning %s: %s", trading_date,
                json.dumps(mtm_result, ensure_ascii=False,
                           default=str)[:300])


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


def _theme_leader_run_satisfied(result: dict | None) -> bool:
    """题材龙头当日投喂是否收口（run 状态档 lastOk 的判据）：子进程成功、未中止、无零 usage
    的 degraded 档。零 usage 失败=请求未送达的纯传输失败，非强制重跑只重投零 usage 的
    degraded 档与未投喂档；有 usage 的 degraded 档不当晚重投，归次晨龙虎榜补齐链。"""
    if not result or not result.get("ok") or result.get("aborted"):
        return False
    return not result.get("degradedZeroUsage")


async def _theme_leader_slot_tick(sched: "SnapshotCollectorScheduler",
                                  state: dict, now: datetime.datetime,
                                  trading_date: str, run_once: Any) -> None:
    """题材层龙头投喂槽决策（17:30 起每日首跑 + 限次退避重试，开关门控由调用方持有）。

    - first_run/retry_due/attempts 走持久化日档，重启不补跑烧 jev；
    - 限次退避重试：通道/取数/子进程失败不一次判死；首跑后仍有零 usage 的 degraded 档、
      或通道中止留有未投喂档，同样不记终态——子进程幂等，非强制重跑只重投零 usage 的
      degraded 档与未投喂档；有 usage 的 degraded 档不当晚重投，归次晨龙虎榜补齐链。
      每日至多 `_THEME_LEADER_MAX_ATTEMPTS` 次，两次间隔 ≥ `_THEME_LEADER_RETRY_AFTER`。
    """
    key = "theme_leader_label"
    th_first, _th_doc = _persisted_first_run(
        key, trading_date, in_memory_done=key in state["done"])
    th_retry = (False if th_first else _persisted_retry_due(
        key, trading_date,
        max_attempts=_THEME_LEADER_MAX_ATTEMPTS,
        retry_after_s=_THEME_LEADER_RETRY_AFTER.total_seconds(),
        now=now))
    if not (th_first or th_retry):
        return
    state["done"].add(key)
    attempts = _label_state_mark_attempt(key, trading_date, now=now)
    state["theme_leader_attempts"] = attempts
    if not th_first:
        logger.info("theme leader label 重试第 %s 次（%s）", attempts, trading_date)
    leader_result = await asyncio.to_thread(run_once, trading_date)
    _label_state_mark_result(
        key, trading_date, attempts=attempts,
        ok=_theme_leader_run_satisfied(leader_result),
        result=leader_result, now=now)
    sched._theme_leader_last = {
        **leader_result, "attempt": attempts,
        "at": now.isoformat(timespec="seconds")}
    logger.info("theme leader label %s: %s", trading_date,
                json.dumps(leader_result, ensure_ascii=False, default=str)[:200])


async def run_jiuyan_loop(sched: "SnapshotCollectorScheduler") -> None:
    """交易日 15:35 采 final（每日 ≤1 次）；authFailed 自愈重试一次
    （清缓存重新解析，可触发浏览器铸造/登录，见 jiuyan_auth），仍失败如实记状态。

    2026-11-03 用户裁决：不投喂不打标。
    2026-12-10 用户裁决：jiuyan 只下载涨停数据，jev 投喂打标链已拆除，采集链无下游打标步；
    midday 午盘采集同步拆除（午盘数据集已 drop），只保留 15:35 收盘后采集。

    与主采集循环互不阻塞（collect 走 asyncio.to_thread）。轮询间隔 ≤60s：分钟粒度槽
    按分钟边界对齐，秒偏移槽（竞价龙头 09:25:20 / 终值闸门 09:25:35）按时点对齐。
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
                            if theme_collectors == ("kpl_article",):
                                from backend.operations.kpl_article_collect import article_enabled
                                if not article_enabled():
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
                            article_res = ((theme_result.get("collectors") or {})
                                           .get("kpl_article"))
                            if article_res is not None:
                                sched._kpl_article_last = {
                                    **article_res, "slot": theme_kind,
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
                # 竞价列表冻结下界档审计槽（09:26:00，advisory 零 token；原打标链
                # MBL 审计线程移出，run 不等待不采集，归档单写者=本槽）：
                # 幂等（当日撮合后快照在场零外呼）；失败窗内逐分钟重试至 09:30。
                if (_AUCTION_BIDDING_AUDIT_AT <= now.time()
                        < _AUCTION_BIDDING_AUDIT_STOP_AT):
                    aba_key = "auction_bidding_audit"
                    if aba_key not in state["done"]:
                        from backend.operations.schedule import (
                            run_auction_bidding_audit_once)
                        aba_result = await asyncio.to_thread(
                            run_auction_bidding_audit_once, trading_date)
                        if aba_result.get("ok"):
                            state["done"].add(aba_key)
                        sched._auction_bidding_audit_last = {
                            **aba_result, "at": now.isoformat(timespec="seconds")}
                        logger.info("auction bidding audit %s: %s", trading_date,
                                    json.dumps(aba_result, ensure_ascii=False,
                                               default=str)[:300])
                # 竞价撮合终值早盘槽（MBL 撮合后快照，09:26，advisory）：
                # 窗内决策在 _auction_matched_morning_slot_tick，此处只保留时点门控。
                if now.time() >= _AUCTION_MATCHED_MORNING_AT:
                    await _auction_matched_morning_slot_tick(sched, state, now,
                                                             trading_date)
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
                # 题材层龙头投喂（17:30）：独立集合/独立题集代际；首跑/限次退避重试/收口判据
                # 在 _theme_leader_slot_tick。
                if now.time() >= _THEME_LEADER_LABEL_AT:
                    from backend.operations.schedule import (
                        run_theme_leader_label_once, theme_leader_label_enabled)
                    if theme_leader_label_enabled():
                        await _theme_leader_slot_tick(
                            sched, state, now, trading_date, run_theme_leader_label_once)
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
            await asyncio.sleep(jiuyan_loop_sleep_s(datetime.datetime.now(TZ_SHANGHAI)))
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


async def run_auction_push_retry_loop(sched: "SnapshotCollectorScheduler") -> None:
    """直播推送盘中补归档重试循环（2026-12-11 裁决：晨间失败当日自愈）。

    30s tick，窗门/预算（2 次/日上限）/幂等（日档 auctionPushRetryAt）单源在
    run_auction_push_retry_once；本循环只做进入窗决策（可测 tick，同
    _auction_open_check_tick 范式），每日一次尝试；投影在场时零 HTTP。
    开关仅 AUCTION_PUSH_RETRY_ENABLED。异常只留痕不退出（fail-visible）。
    """
    from backend.snapshot_collector.trading_calendar import trading_date_from_ts

    state: dict[str, Any] = {"date": None, "done": False}
    while True:
        try:
            now = datetime.datetime.now(TZ_SHANGHAI)
            trading_date = trading_date_from_ts(int(now.timestamp() * 1000))
            if trading_date and state["date"] != trading_date:
                state = {"date": trading_date, "done": False}
            if trading_date:
                await _auction_push_retry_tick(sched, state, now, trading_date)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("auction push retry loop tick failed")
        await asyncio.sleep(30)


async def _auction_push_retry_tick(sched: "SnapshotCollectorScheduler",
                                   state: dict[str, Any], now: datetime.datetime,
                                   trading_date: str) -> None:
    """重试槽单 tick 决策（可测，同 _auction_open_check_tick 范式）：窗内每日一次
    尝试；同日幂等靠 state["done"]（按日重置，重启后由日档 retryAt 兜底不再
    二试）；窗外零调用；开关关闭时照记 done（当日不再尝试）。"""
    from backend.operations.schedule import (
        _AUCTION_PUSH_RETRY_WINDOW, run_auction_push_retry_once,
        auction_push_retry_enabled)
    win_lo, win_hi = _AUCTION_PUSH_RETRY_WINDOW
    if state["done"] or not (win_lo <= now.time() < win_hi):
        return
    state["done"] = True
    if not auction_push_retry_enabled():
        logger.info("auction push retry disabled（%s）", trading_date)
        return
    retry_result = await asyncio.to_thread(run_auction_push_retry_once,
                                           trading_date, now=now)
    sched._auction_push_retry_last = {
        **retry_result, "at": now.isoformat(timespec="seconds")}
    logger.info("auction push retry %s: %s", trading_date,
                json.dumps(retry_result, ensure_ascii=False, default=str)[:300])
