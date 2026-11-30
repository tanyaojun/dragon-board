# -*- coding: utf-8 -*-
"""竞价龙头结局结算单源（预登记 auction-leader-vA1 §5 口径）。

结算 = 纯库读 + 写 outcome 字段，零 token 零外呼：`outcomeSealedToday` = 当日
daban pool 日档封板成员（pool_state=sealed，炸板 broken 不算封板，kpl_lead_service
权威口径同源）；THS `sealed_and_info` 交叉披露 `outcomeCross`（两源矛盾不仲裁，
留痕）；pool 缺 → THS 兜底（outcomeSource=ths）；双缺 → None 待结算（fail-visible，
不计入率）。`pilot_eval.py --write-outcome` 与读口 write-behind 共用本单源（禁第二套）。

触发（2026-11-30 用户裁决拆解 16:10 绑定）：读口 write-behind——查看竞价龙头读口时
对可结算日（date < 当日，或当日 ≥16:00 池档收全）存在待结算档才结算；已结算日
零动作；无档可看时不跑（无收盘后定时槽）。写内容由当日归档决定（幂等覆写），
并发读触发写同值（良性）。
"""
from __future__ import annotations

from datetime import datetime as _dt, time as _dtime, timedelta, timezone
from typing import Any

from backend.operations.auction_leader_label import COLLECTION
from backend.operations.theme_leader_baseline import sealed_and_info
from backend.operations.theme_leader_label import DOC_KIND_LEADER

# 当日可结算下限：daban pool 日档收盘缓冲后收全（socket 门 15:35 + archiver lag）
_TODAY_SETTLEABLE_AFTER = _dtime(16, 0)

_TZ_CST = timezone(timedelta(hours=8))


def _now_cst(now: Any = None) -> _dt:
    if now is None:
        return _dt.now(_TZ_CST)
    if now.tzinfo is None:
        return now.replace(tzinfo=_TZ_CST)
    return now.astimezone(_TZ_CST)


def sealed_sets(db: Any, date: str) -> tuple[set[str] | None, set[str] | None]:
    """(daban pool 封板集合, THS 封板集合)；缺源 → None（不伪装空集）。"""
    from backend.services.kpl_daban_archiver import load_day
    pool: set[str] | None = None
    try:
        payload = load_day(db, date, lane="pool")
        if payload.get("ok") and not payload.get("empty"):
            pool = {str(it.get("stock_id") or "")[-6:]
                    for it in payload.get("items") or []
                    if isinstance(it, dict) and it.get("pool_state") == "sealed"}
        elif payload.get("ok") and payload.get("empty"):
            pool = set()
    except Exception:  # noqa: BLE001 — 读口异常 → 缺源（fail-visible）
        pool = None
    ths, _info, _meta = sealed_and_info(db, date)
    return pool, ths


def write_outcome(db: Any, date: str) -> dict:
    """单日结局结算（对全部 leader 档重算覆写 outcome 字段；双缺日原样 pending）。"""
    pool, ths = sealed_sets(db, date)
    col = db[COLLECTION]
    n = settled = pending = cross = 0
    for d in col.find({"tradingDate": date, "docKind": DOC_KIND_LEADER}):
        code = str(d.get("code") or "")[-6:]
        if not code:
            continue
        n += 1
        if pool is not None:
            outcome, source = code in pool, "daban_pool"
        elif ths is not None:
            outcome, source = code in ths, "ths"
        else:
            outcome, source = None, None
        if outcome is None:
            pending += 1
            continue
        settled += 1
        update = {"outcomeSealedToday": bool(outcome),
                  "outcomeSettledAt": _now_cst().strftime("%Y-%m-%dT%H:%M:%S"),
                  "outcomeSource": source}
        if pool is not None and ths is not None:
            same = (code in pool) == (code in ths)
            update["outcomeCross"] = same
            cross += 0 if same else 1
        col.update_one({"_id": d["_id"]}, {"$set": update})
    return {"date": date, "docs": n, "settled": settled, "pending": pending,
            "crossMismatch": cross,
            "poolAvailable": pool is not None, "thsAvailable": ths is not None}


def settle_pending_dates(db: Any, dates: Any, *, now: Any = None,
                         today: str | None = None) -> dict:
    """读口 write-behind 结算（可结算日存在待结算档才写，幂等）。

    可结算 = date < today，或 date == today 且 ≥16:00（当日池档收全）；
    双缺日（pool/THS 均不可用）不写、不计已结算（保留待结算，fail-visible）。
    返回 {settledDates, skippedNotDueN, skippedNoPendingN, results, error?}
    —— error=本 pass 异常身份（调用方结构化披露，不阻断读口）。
    """
    out: dict[str, Any] = {"settledDates": [], "skippedNotDueN": 0,
                           "skippedNoPendingN": 0, "results": []}
    try:
        now_cst = _now_cst(now)
        today = today or now_cst.strftime("%Y-%m-%d")
        col = db[COLLECTION]
        for date in sorted({str(d) for d in dates or [] if d}):
            if date > today or (date == today
                                and now_cst.time() < _TODAY_SETTLEABLE_AFTER):
                out["skippedNotDueN"] += 1
                continue
            pending = col.count_documents({"tradingDate": date,
                                           "docKind": DOC_KIND_LEADER,
                                           "outcomeSealedToday": None})
            if not pending:
                out["skippedNoPendingN"] += 1
                continue
            res = write_outcome(db, date)
            res["pendingBefore"] = pending
            out["results"].append(res)
            if res["settled"]:
                out["settledDates"].append(date)
        return out
    except Exception as exc:  # noqa: BLE001 — 结算失败不阻断读口（fail-visible）
        out["error"] = f"{type(exc).__name__}: {exc}"
        return out
