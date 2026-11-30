# -*- coding: utf-8 -*-
"""竞价龙头链早盘自检（读口零外呼零 jev）：09:26:30 后一命令核验全链当日档。

断点=任何一环当日档缺席/空档/状态非 ok。每项结构化披露（present/缺失原因），
不伪装 ok；全绿 only when 每环均闭合。CLI：
    .\\.venv\\Scripts\\python.exe -m backend.operations.auction_morning_selfcheck [YYYY-MM-DD]
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone as _tz
from typing import Any, Callable

_CST = _tz(timedelta(hours=8))


def _cst_now() -> datetime:
    return datetime.now(_CST)


def _check_bidding_ticks(db: Any, date: str) -> dict:
    """socket 竞价 tick 分笔：分钟档须覆盖 09:15~09:26（空窗=漏采）。"""
    cur = db["kpl_bidding_series"].find({"date": date, "ts": {"$exists": True}},
                                        {"ts": 1, "_id": 0})
    ts = sorted(x.get("ts") for x in cur if isinstance(x.get("ts"), (int, float)))
    if not ts:
        return {"state": "missing", "detail": "当日 0 条 tick（socket 采集断链）"}
    mins = sorted({datetime.fromtimestamp(t, _CST).strftime("%H:%M") for t in ts})
    expect = [f"{h:02d}:{m:02d}" for h in range(9, 10) for m in range(15, 27)]
    lost = [m for m in expect if m not in mins]
    if lost:
        return {"state": "gapped", "detail": f"tick {len(ts)} 条，缺分钟档 {lost}"}
    return {"state": "ok", "detail": f"tick {len(ts)} 条，{mins[0]}~{mins[-1]} 连续"}


def _check_mbl_frames(db: Any, date: str) -> dict:
    """MBL 帧档（多页签并集）：至少 1 帧且最新帧行数>0。"""
    doc = db["kpl_mbl_series"].find_one({"_id": date}) or {}
    frames = doc.get("frames") or []
    if not frames:
        return {"state": "missing", "detail": "0 帧（采集未跑或全崩，见 scheduler frame_failed）"}
    last = frames[-1]
    if not last.get("n_rows"):
        return {"state": "empty", "detail": f"最新帧 {last.get('ts')} 0 行"}
    tabs = last.get("tabCounts") or {}
    if not tabs:
        return {"state": "degraded", "detail": "帧无页签计数（旧代码采的帧）"}
    return {"state": "ok", "detail": f"{len(frames)} 帧，最新 {last.get('ts')} n={last.get('n_rows')} tabs={tabs}"}


def _check_mbl_raw(db: Any, date: str) -> dict:
    """打标链竞价直采日档：state=ok 且行数>0（partial 披露不判死）。"""
    doc = db["kpl_morning_bidding_raw"].find_one({"_id": date}) or {}
    if not doc:
        return {"state": "missing", "detail": "当日档缺失（label 链直采未落）"}
    state = doc.get("state")
    n = doc.get("n_rows") or 0
    if state != "ok" or n == 0:
        return {"state": "failed", "detail": f"state={state} n_rows={n} partial={doc.get('partial')}"}
    extra = "（partial）" if doc.get("partial") else ""
    return {"state": "ok", "detail": f"n_rows={n}{extra}"}


def _check_matched(db: Any, date: str) -> dict:
    """撮合终值档：rows 非空（腾讯补源行数一并披露）。"""
    doc = db["kpl_auction_matched"].find_one({"_id": date}) or {}
    rows = doc.get("rows") or {}
    if not rows:
        return {"state": "missing", "detail": "终值档缺/空（gate 槽未落或崩）"}
    sup = doc.get("supplement_rows") or {}
    return {"state": "ok", "detail": f"rows={len(rows)} 腾讯补源={len(sup)} mode={doc.get('mode')} snapshotAt={doc.get('snapshotAt')}"}


def _check_trial(db: Any, date: str) -> dict:
    """试盘派生：冻结档 pct0925 在场数>0；未冻结且已过 09:27=冻结门未闭合。"""
    doc = db["kpl_auction_trial_frozen"].find_one({"_id": date}) or {}
    rows = doc.get("rows") or {}
    if not rows:
        now = _cst_now()
        if (now.hour, now.minute) >= (9, 27):
            return {"state": "missing", "detail": "已过 09:27 无冻结档（冻结门未闭合，查 matched 档）"}
        return {"state": "pending", "detail": "未冻结（竞价未结束属正常）"}
    n = sum(1 for r in rows.values() if r.get("pct0925") is not None)
    if n == 0:
        return {"state": "poisoned", "detail": f"冻结 {len(rows)} 行全 None（终值档缺席时被固化，删除冻结档重建）"}
    return {"state": "ok", "detail": f"冻结 {len(rows)} 行，pct0925 在场 {n}"}


def _check_leader_selection(db: Any, date: str) -> dict:
    """龙头打标冻结档：frozenAt 在场。"""
    doc = db["hotlist_jev_auction_leader_selections"].find_one({"date": date}) or {}
    if not doc.get("frozenAt"):
        return {"state": "missing", "detail": "打标档缺/未冻结（查 label 重试 attemptHistory）"}
    sel = doc.get("selection") or {}
    return {"state": "ok", "detail": f"slot={doc.get('slot')} frozenAt={doc.get('frozenAt')} sources={sel.get('sources')} unionN={sel.get('unionN')}"}


def _check_open_check(db: Any, date: str) -> dict:
    """盘初三槽：09:30:05/35/09:31:05 全 ok。"""
    doc = db["hotlist_jev_auction_open_check"].find_one({"_id": f"{date}:meta"}) or {}
    slots = doc.get("slots") or {}
    bad = {k: (v.get("state"), v.get("fetchError")) for k, v in slots.items() if v.get("state") != "ok"}
    if len(slots) < 3:
        return {"state": "missing", "detail": f"仅 {len(slots)} 槽（观测循环未跑全）"}
    if bad:
        return {"state": "failed", "detail": f"非 ok 槽：{bad}"}
    return {"state": "ok", "detail": "3 槽全 ok（" + "；".join(
        f"{k} n_ok={v.get('n_ok')}" for k, v in slots.items()) + "）"}


CHECKS: tuple[tuple[str, Callable[[Any, str], dict]], ...] = (
    ("bidding_ticks", _check_bidding_ticks),
    ("mbl_frames", _check_mbl_frames),
    ("mbl_raw", _check_mbl_raw),
    ("auction_matched", _check_matched),
    ("trial_frozen", _check_trial),
    ("leader_selection", _check_leader_selection),
    ("open_check_slots", _check_open_check),
)


def run_morning_selfcheck(db: Any, date: str | None = None) -> dict:
    """全链自检：结果与是否全绿结构化返回（纯库读，零外呼）。"""
    date = date or _cst_now().strftime("%Y-%m-%d")
    results = [{"name": name, **fn(db, date)} for name, fn in CHECKS]
    ok = all(r["state"] == "ok" for r in results)
    return {"date": date, "checkedAt": _cst_now().isoformat(timespec="seconds"),
            "ok": ok, "checks": results}


def main(date: str | None = None) -> int:
    from backend.data.repositories.repository_factory import get_runtime_mongodb_database
    db = get_runtime_mongodb_database()
    out = run_morning_selfcheck(db, date)
    for r in out["checks"]:
        mark = "✓" if r["state"] == "ok" else "✗"
        print(f"{mark} {r['name']:<18} {r['state']:<10} {r['detail']}")
    print(f"{'全链闭合' if out['ok'] else '存在断点（见 ✗ 项）'} @ {out['date']} {out['checkedAt']}")
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1] if len(sys.argv) > 1 else None))
