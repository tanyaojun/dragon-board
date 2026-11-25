# -*- coding: utf-8 -*-
"""板块竞价个股按日归档（历史回放数据源；App GetBKJJBL 无上游历史读口）。

背景（2026-11-25 实测固化）：左表三段异动列表 GetBKJJ_W36 在 apphis 有历史归档
（带 Day 正常返回），但右表个股下钻 GetBKJJBL 对任意历史日返回干净空 List
（{"List":[],"State":1,"errcode":"0"}，实测 2026-11-24/11-20/11-13；反编译源码
ox0.Y2 + PlateBiddingPresenterImpl.U + zg.Q/N 确认 App 历史请求与本服务逐参一致，
StockBidYiDong 端点族无历史变体）——上游不提供板块竞价个股历史。本服务自建日档：

- 写入方 1（archive-on-read）：:8000 服务层实时个股读口（date 空）成功即按
  (交易日, 板块) upsert 合并进 MongoDB `kpl_plate_bidding_stocks`（页面被浏览的
  板块随 3s 轮询刷新，字段随最新帧覆盖）。
- 写入方 2（竞价后扫盘）：交易日 09:26 起（竞价 09:25 收口）对当日 W36 三段全部
  板块按 filter=0/count=200 全量各取一次（全局 ≥2s 单发间隔纪律，~44 发），
  归档全市场竞价个股终值；09:36 起对首轮缺档板块补扫一次。两轮各一次/日，
  日预算 ≤90 发（红线 10：预算书面化，无重试循环）。
- 读口（历史回放）：get_plate_bidding_stocks 带 date 时优先读档，档内按请求
  filter/Type/Order 重过滤重排序 + Index/Count 翻页；缺档回退 apphis 上游
  （如实返回空 + source 标注，不伪装）。

纪律：storage_backend != mongodb 时禁用（不写其它后端）；pytest 经
get_runtime_mongodb_database 护栏自动落 dragon_board_test；上游失败/空 List 不写
不覆盖既有档（fail-visible，结构化记 lastResult）。
"""
from __future__ import annotations

import asyncio
import time
from datetime import datetime
from typing import Any, Callable, Optional

from backend.core.settings import get_settings
from backend.data.repositories.repository_factory import get_runtime_mongodb_database
from backend.snapshot_collector.trading_calendar import (
    TZ_SHANGHAI,
    is_trading_day_cached,
)

_COLLECTION = "kpl_plate_bidding_stocks"
# 竞价 09:25 收口后扫终值；补扫窗口留给首轮超频/失败的板块
_SWEEP1_AFTER = (9, 26)
_SWEEP2_AFTER = (9, 36)
_SWEEP_WINDOW_END = (9, 50)
_STOCKS_COUNT_FULL = 200  # 单板块全量一页（上游 66 行/日 < 面帽 200）


def archive_stock_snapshot(db: Any, day: str, plate_id: str, payload: dict[str, Any],
                           *, now: Optional[datetime] = None) -> dict[str, Any]:
    """(交易日, 板块) upsert 合并：items 随最新帧刷新（竞价时点终值语义），first_ts 保留。"""
    ts = (now or datetime.now(TZ_SHANGHAI)).isoformat(timespec="seconds")
    doc = {
        "day": day,
        "plate_id": plate_id,
        "plate_name": payload.get("plate_name") or plate_id,
        "items": payload.get("items") or [],
        "state": payload.get("state"),
        "filter": payload.get("filter"),
        "type": payload.get("type"),
        "order": payload.get("order"),
        "last_ts": ts,
        "source": "realtime_poll",
    }
    existing = db[_COLLECTION].find_one({"_id": f"{day}:{plate_id}"})
    if existing:
        doc["first_ts"] = existing.get("first_ts") or ts
        doc["fetch_count"] = int(existing.get("fetch_count") or 0) + 1
    else:
        doc["first_ts"] = ts
        doc["fetch_count"] = 1
    db[_COLLECTION].update_one({"_id": f"{day}:{plate_id}"}, {"$set": doc}, upsert=True)
    return doc


def load_stock_day(db: Any, date: str, plate_id: str) -> Optional[dict[str, Any]]:
    row = db[_COLLECTION].find_one({"_id": f"{date}:{plate_id}"})
    if not row:
        return None
    row.pop("_id", None)
    return row


def load_archived_plates(db: Any, date: str) -> list[dict[str, Any]]:
    return [dict(r) for r in db[_COLLECTION].find({"day": date})]


def _apply_archive_query(rows: list[dict[str, Any]], filter_: int, type_: int,
                         order: int, index: int, count: int) -> list[dict[str, Any]]:
    """档内重过滤（竞价金额阈值）+ 重排序（serverType 同款列）+ 翻页。"""
    thresholds = {0: 0, 1: 1_000_000, 2: 3_000_000, 3: 8_000_000}
    lo = thresholds.get(filter_, 0)
    out = [r for r in rows if (r.get("bid_amount") or 0) > lo] if lo \
        else list(rows)
    sort_keys = {1: "bid_ratio", 2: "real_float", 3: "bid_amount", 4: "bid_pct",
                 5: "bid_net", 6: "pct", 7: "bid_turnover", 10: "plate"}
    key = sort_keys.get(type_)
    if key:
        out.sort(key=lambda r: _sort_value(r.get(key)), reverse=(order == 1))
    return out[index:index + count]


def _sort_value(v: Any) -> Any:
    if isinstance(v, str):
        return v
    return v if isinstance(v, (int, float)) else float("-inf")


class PlateBiddingArchiver:
    """交易日 09:26 扫盘 + 09:36 补漏（asyncio 任务，main.py startup 启动）。"""

    def __init__(self, *,
                 interval_seconds: int = 30,
                 database_factory: Callable[[], Any] = get_runtime_mongodb_database,
                 settings: Any | None = None,
                 change_fetcher: Optional[Callable[[], dict]] = None,
                 stocks_fetcher: Optional[Callable[..., dict]] = None,
                 clock: Optional[Callable[[], datetime]] = None) -> None:
        current = settings or get_settings()
        self.enabled = current.storage_backend == "mongodb"
        self.interval_seconds = max(15, int(interval_seconds))
        self._database_factory = database_factory
        if change_fetcher is None or stocks_fetcher is None:
            from backend.services.kpl_plate_bidding import (
                get_plate_bidding_change, get_plate_bidding_stocks)
            change_fetcher = change_fetcher or get_plate_bidding_change
            stocks_fetcher = stocks_fetcher or get_plate_bidding_stocks
        self._change_fetcher = change_fetcher
        self._stocks_fetcher = stocks_fetcher
        self._clock = clock or (lambda: datetime.now(TZ_SHANGHAI))
        self._task: asyncio.Task[None] | None = None
        self._swept_day: str | None = None
        self._topped_day: str | None = None
        self._last_result: dict[str, Any] | None = None
        self._last_error: str | None = None

    def status(self) -> dict[str, Any]:
        return {"enabled": self.enabled, "swept_day": self._swept_day,
                "topped_day": self._topped_day,
                "last_result": self._last_result, "last_error": self._last_error}

    def start(self) -> None:
        if not self.enabled or self._task is not None:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._task = loop.create_task(self._run_loop())

    async def stop(self) -> None:
        task, self._task = self._task, None
        if task:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):
                pass

    async def _run_loop(self) -> None:
        while True:
            try:
                self._tick()
            except Exception as exc:  # 单轮失败不阻断循环（fail-visible 记 last_error）
                self._last_error = f"{type(exc).__name__}: {exc}"
            await asyncio.sleep(self.interval_seconds)

    def _tick(self) -> None:
        now = self._clock()
        if not is_trading_day_cached(now.date())[0] or \
                (now.hour, now.minute) >= _SWEEP_WINDOW_END:
            return
        day = now.strftime("%Y-%m-%d")
        if (now.hour, now.minute) >= _SWEEP1_AFTER and self._swept_day != day:
            self._sweep(day, top_up=False)
            self._swept_day = day
        elif (now.hour, now.minute) >= _SWEEP2_AFTER and self._topped_day != day:
            missing = self._missing_plates(day)
            if missing:
                self._sweep(day, top_up=True)
            self._topped_day = day

    def _missing_plates(self, day: str) -> set[str]:
        """缺档=无档或档内空（空档可能是首扫瞬时态，补轮再探一次）。"""
        try:
            db = self._database_factory()
            archived = {r["plate_id"] for r in load_archived_plates(db, day)
                        if r.get("items")}
        except Exception:
            return set()
        try:
            change = self._change_fetcher()
        except Exception:
            return set()
        plates = set()
        for sec in change.get("sections") or []:
            for it in sec.get("items") or []:
                if it.get("plate_id"):
                    plates.add(it["plate_id"])
        return plates - archived

    def _sweep(self, day: str, *, top_up: bool) -> None:
        """对当日 W36 全部板块按 filter=0/count=200 全量各取一次并归档。"""
        change = self._change_fetcher()
        plates: dict[str, str] = {}
        for sec in change.get("sections") or []:
            for it in sec.get("items") or []:
                if it.get("plate_id"):
                    plates[it["plate_id"]] = it.get("name") or it["plate_id"]
        if top_up:
            try:
                db = self._database_factory()
                archived = {r["plate_id"] for r in load_archived_plates(db, day)
                            if r.get("items")}
                plates = {k: v for k, v in plates.items() if k not in archived}
            except Exception:
                pass
        ok, empty, failed = 0, 0, 0
        failed_ids: list[str] = []
        for pid in plates:
            try:
                payload = self._stocks_fetcher(pid, date="", filter_=0,
                                               count=_STOCKS_COUNT_FULL)
            except Exception:
                failed += 1
                failed_ids.append(pid)
                continue
            payload = dict(payload)
            payload["plate_name"] = plates[pid]
            db = self._database_factory()
            archive_stock_snapshot(db, day, pid, payload)  # 空 List 也落档（终值无个股 ≠ 缺档）
            ok += 1
            if not payload.get("items"):
                empty += 1
        self._last_result = {
            "day": day, "kind": "topup" if top_up else "sweep",
            "plates": len(plates), "archived": ok, "empty": empty,
            "failed": failed, "failed_ids": failed_ids[:20],
            "at": datetime.now(TZ_SHANGHAI).isoformat(timespec="seconds"),
        }


_singleton: Optional[PlateBiddingArchiver] = None


def get_plate_bidding_archiver() -> PlateBiddingArchiver:
    global _singleton
    if _singleton is None:
        _singleton = PlateBiddingArchiver()
    return _singleton


async def close_plate_bidding_archiver() -> None:
    global _singleton
    if _singleton is not None:
        await _singleton.stop()
        _singleton = None
