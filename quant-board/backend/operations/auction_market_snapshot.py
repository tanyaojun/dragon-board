# -*- coding: utf-8 -*-
"""全市场竞价快照落库（sector-nodes auction 原料）。

竞价冻结节点判定需要**当日全市场**竞价涨幅（board_index 全成分宇宙），KPL 池内
股走 kpl_auction_matched 权威终值，池外股走腾讯补源——共享 Redis 行情快照是滚动
现价，9:30 后读取就不再是竞价口径，故采集进程在 9:26:35 将其抄写落库
（`market_quotes_auction`，{_id=date, rows{code:{price,pct,amount}}}）。

抄写零上游外呼（快照已在 Redis，红线 9）；落库幂等覆盖；迟到补采带 late 标记；
非交易日跳过（交易日历单源 snapshot_collector.trading_calendar）。
"""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

logger = logging.getLogger(__name__)

COLLECTION_AUCTION_QUOTES = "market_quotes_auction"

# 抄写窗口：9:26:35 起（快照=撮合完成后行情），9:35 后现价偏离竞价口径、
# 补采至 9:40 止（late 标记；超窗不落，该日冻结节点池外成员全 unknown，
# fail-visible 由冻结判定链披露）
_CAPTURE_START = (9, 26, 35)
_CAPTURE_END = (9, 40, 0)
_LATE_MARK = (9, 27, 0)
_RETRY_SECONDS = 15.0


def shanghai_now() -> datetime:
    return datetime.now(timezone(timedelta(hours=8)))


def _code6(value: Any) -> str | None:
    """哈希键 → 6 位代码：裸 6 位数字直取；带 sh/sz/bj 前缀取末 6 位数字。"""
    s = str(value or "").strip()
    tail = s[-6:]
    return tail if tail.isdigit() and len(s) >= 6 else None


def capture_auction_snapshot(db: Any, *, date: str | None = None,
                             late: bool = False) -> dict[str, Any]:
    """共享 Redis 全市场行情快照 → market_quotes_auction 落库（幂等覆盖）。

    返回 {ok, captured, missing, ts, late}；Redis 不可用/空快照 → ok=False 不落库
    （不伪快照）；rows 空 → 不落库（冻结判定按快照缺走 unknown 链）。
    """
    from backend.market_proxy.quotes import market_quotes_redis_key
    from backend.market_proxy.redis_client import get_hotlist_redis_client
    client = get_hotlist_redis_client()
    if client is None:
        return {"ok": False, "reason": "redis_unavailable"}
    key = market_quotes_redis_key()
    raw = client.hgetall(key)
    ts_raw = client.get(key + ":ts")
    rows: dict[str, dict[str, Any]] = {}
    for code_key, payload in (raw or {}).items():
        c6 = _code6(code_key)
        if not c6:
            continue
        try:
            import json
            item = json.loads(payload) if isinstance(payload, (str, bytes)) else payload
        except (TypeError, ValueError, UnicodeDecodeError):
            continue
        if not isinstance(item, dict) or item.get("f2") is None:
            continue
        rows[c6] = {"price": item.get("f2"), "pct": item.get("f3"),
                    "amount": item.get("f6")}
    if not rows:
        return {"ok": False, "reason": "empty_snapshot"}
    d = date or shanghai_now().strftime("%Y-%m-%d")
    db[COLLECTION_AUCTION_QUOTES].replace_one(
        {"_id": d},
        {"_id": d, "tradingDate": d,
         "capturedAt": shanghai_now().isoformat(timespec="seconds"),
         "ts": int(ts_raw) if ts_raw else None,
         "late": bool(late), "rows": rows},
        upsert=True)
    return {"ok": True, "captured": len(rows), "ts": ts_raw, "late": bool(late)}


def load_auction_snapshot(db: Any, date: str) -> dict[str, Any] | None:
    """竞价快照读口：缺档/rows 空 → None（调用方按原料缺走 unknown，不伪 0）。"""
    doc = db[COLLECTION_AUCTION_QUOTES].find_one({"_id": date}) or {}
    rows = doc.get("rows")
    return doc if rows else None


async def run_auction_snapshot_loop(db: Any, *, stop_event: asyncio.Event
                                    ) -> None:
    """采集进程常驻任务：交易日 9:26:35 落库全市场竞价快照（幂等，已有档不重采）。

    窗口 [9:26:35, 9:40:00) 内每 _RETRY_SECONDS 尝试一次（9:27 后补采带
    late 标记）；非交易日跳过（交易日历不可用时 fail-open 保守采集）；窗口外
    睡眠到明日窗口；落库成功/窗口超时即退出当日循环（迟到未落=该日节点池外
    成员 unknown，fail-visible 由冻结判定链披露）。
    """
    while not stop_event.is_set():
        now = shanghai_now()
        today = now.strftime("%Y-%m-%d")
        start = now.replace(hour=_CAPTURE_START[0], minute=_CAPTURE_START[1],
                            second=_CAPTURE_START[2], microsecond=0)
        end = now.replace(hour=_CAPTURE_END[0], minute=_CAPTURE_END[1],
                          second=_CAPTURE_END[2], microsecond=0)
        late_mark = now.replace(hour=_LATE_MARK[0], minute=_LATE_MARK[1],
                                second=_LATE_MARK[2], microsecond=0)
        try:
            from backend.snapshot_collector.trading_calendar import is_trading_day
            trading = is_trading_day(now.date())
        except Exception:
            trading = True   # 日历不可用时不误跳过（保守采集，落库幂等无害）
        if not trading:
            tomorrow_start = start + timedelta(days=1)
            await asyncio.sleep(min((tomorrow_start - now).total_seconds(), 600.0))
            continue
        if now < start:
            await asyncio.sleep(min((start - now).total_seconds() + 1.0, 300.0))
            continue
        if now >= end:
            # 今日窗口已过且无档：窗口超时披露，睡到明日
            try:
                have = db[COLLECTION_AUCTION_QUOTES].find_one(
                    {"_id": today}, {"_id": 1})
            except Exception:
                have = None
            if not have:
                logger.warning(
                    "auction snapshot window missed for %s (no doc; auction "
                    "sector nodes will degrade to unknown for pool-external "
                    "members)", today)
            tomorrow_start = start + timedelta(days=1)
            await asyncio.sleep(min((tomorrow_start - now).total_seconds(), 600.0))
            continue
        try:
            have = db[COLLECTION_AUCTION_QUOTES].find_one({"_id": today}, {"_id": 1})
            if have:
                await asyncio.sleep(min((end - now).total_seconds() + 1.0, 600.0))
                continue
            result = await asyncio.to_thread(capture_auction_snapshot, db,
                                             date=today,
                                             late=now >= late_mark)
            if result.get("ok"):
                logger.info("auction snapshot captured %s rows=%s ts=%s late=%s",
                            today, result.get("captured"), result.get("ts"),
                            result.get("late"))
            else:
                logger.warning("auction snapshot capture not ok (%s); retrying",
                               result.get("reason"))
        except Exception:
            logger.exception("auction snapshot capture failed")
        await asyncio.sleep(_RETRY_SECONDS)
