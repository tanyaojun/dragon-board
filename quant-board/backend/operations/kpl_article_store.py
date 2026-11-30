# -*- coding: utf-8 -*-
"""KPL 文章栏目存储层（集合 `kpl_article` + 计数 `kpl_article_calls`；【盘前机会早知道】
竞价链盘前催化第 3 源，只供 09:26 竞价链晨间窗消费）。

单主链：只在 MongoDB `dragon_board_quant`；`kpl_article` 文档 `_id={ctimeDate}:{msgId}`
（ctimeDate=文章发布日，跨日重采天然去重），firstSeenAt 首见不覆盖、正文不可变。
消费窗口 = [T−1 日历日 15:00, 当日 09:26)，与同花顺快讯同窗（早刊 07:31 / 晚刊 20:30 /
午后补充条目均落在窗内）；窗口语义单一事实源 = `ths_flash_store.flash_window_epochs`
（半开区间、显式 UTC+8），本模块 re-export 不另算。
fail-visible：计数/读写异常向上抛（不吞）；窗口查询缺字段容错。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from backend.operations.ths_flash_store import flash_window_epochs

COLLECTION_ARTICLE = "kpl_article"
COLLECTION_META = "kpl_article_meta"
COLLECTION_API_CALLS = "kpl_article_calls"
# 窗口参数单一事实源：ths_flash_store（FLASH_WINDOW_START_HOUR=15 / FLASH_FEED_END=09:26）
article_window_epochs = flash_window_epochs


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def record_api_calls(db: Any, fetch_date: str, n: int = 1) -> int:
    """累加当日栏目端点调用计数（`$inc` 语义；失败请求同样计数）。返回累加后总数。"""
    db[COLLECTION_API_CALLS].update_one(
        {"_id": fetch_date},
        {"$inc": {"calls": int(n)}, "$set": {"lastCallAt": _now()}},
        upsert=True,
    )
    return calls_recorded(db, fetch_date)


def calls_recorded(db: Any, fetch_date: str) -> int:
    doc = db[COLLECTION_API_CALLS].find_one({"_id": fetch_date}, {"calls": 1}) or {}
    try:
        return int(doc.get("calls") or 0)
    except (TypeError, ValueError):
        return 0


def save_articles(db: Any, *, fetch_date: str, items: list[dict]) -> dict:
    """幂等 upsert（首见不覆盖）；返回 {written, skippedExisting}。"""
    written = skipped = 0
    for it in items or []:
        _id = f"{it.get('ctimeDate')}:{it.get('msgId')}"
        if not it.get("msgId") or not it.get("ctimeDate"):
            continue
        existing = db[COLLECTION_ARTICLE].find_one({"_id": _id}, {"firstSeenAt": 1}) or {}
        if existing:
            skipped += 1
            continue
        doc = {**it, "_id": _id, "kind": "kpl_article",
               "firstSeenAt": _now(), "firstSeenDate": fetch_date}
        db[COLLECTION_ARTICLE].replace_one({"_id": _id}, doc, upsert=True)
        written += 1
    return {"written": written, "skippedExisting": skipped}


def article_exists(db: Any, *, msg_id: str, ctime_date: str) -> bool:
    """正文拉取前去重：已在库的条目不再发详情请求。"""
    if not msg_id or not ctime_date:
        return False
    return db[COLLECTION_ARTICLE].find_one(
        {"_id": f"{ctime_date}:{msg_id}"}, {"_id": 1}) is not None


def get_article_window(db: Any, *, start_epoch: int, end_epoch: int,
                       limit: int = 10) -> list[dict]:
    """读半开窗口 [start, end) 内文章（createTime 降序，python 侧排序兼容 fake 库）。

    `end` 为当日 09:26:00 epoch：恰 09:26:00 发布的条目不进晨间窗（半开区间合同同快讯）。
    """
    rows = list(db[COLLECTION_ARTICLE].find({"createTime": {"$gte": int(start_epoch),
                                                            "$lt": int(end_epoch)}}))
    rows.sort(key=lambda d: d.get("createTime") or 0, reverse=True)
    return rows[:limit]


def save_meta(db: Any, *, fetch_date: str, state: str, listed: int, fetched: int,
              written: int, skipped: int = 0, item_errors: int = 0,
              error: str | None = None) -> dict:
    """当日采集覆盖档（`_id={fetchDate}`）：state ok=窗内条目全在库，failed=列表/正文失败。

    覆盖语义可观察（§3.1）：failed 时保留本轮计数，不抹既有事实；重试槽拾取窗内
    仍缺条目（在库去重天然幂等）。
    """
    doc = {"_id": fetch_date, "kind": "kpl_article_meta", "date": fetch_date,
           "state": state, "listed": int(listed), "fetched": int(fetched),
           "written": int(written), "skippedExisting": int(skipped),
           "itemErrors": int(item_errors), "fetchedAt": _now()}
    if error:
        doc["error"] = error[:200]
    db[COLLECTION_META].replace_one({"_id": fetch_date}, doc, upsert=True)
    return doc


def get_meta(db: Any, *, date: str) -> dict | None:
    return db[COLLECTION_META].find_one({"_id": date})
