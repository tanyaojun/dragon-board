# -*- coding: utf-8 -*-
"""TDX 日线回补 kpl_bidding_series.open_pct（历史日 09:25 开盘涨幅应急兜底）。

2026-11-19 裁决①/②：kpl_auction_price（3006 s0915/s0925）退役；终值权威=
kpl_auction_matched（MBL 撮合后冻结快照，2026-11-20 App 源码定案），TDX open_pct 降应急兜底（仅披露）。
本脚本为历史日补 open_pct 应急源（收盘后本地 TDX 日线零外呼）；09:15=pid8
series_first，无本地回补源（fail-visible，不伪造）。

纪律：
- 只填缺失：已有 open_pct 不覆盖。
- **例外：--repair-placeholder（2026-11-20 用户裁决③）**：显式修复占位零值行
  （pct==0.0 且 price==prev_pct 档昨收）——根因：09:30 前 TDX 当日棒 open=昨收占位
  + _BARS_CACHE 无 TTL 冻结（见 auction-open-pct-placeholder-fix-plan-20261120.md）。
  修复源=fetch_daily_bars(use_cache=False) 网络重取（盘后当日棒已真；本地 lday
  盘后可能未下载），src=tdx_bar 与 live 同源；band 校验镜像 live；prevClose 与
  prev_pct 档交叉核对（不符=除权嫌疑跳过披露）；审计落 open_pct_state.repair。
  预算：≤宇宙 1 发/股（TDX 会话型，max_probe=3 镜像 live）；当日 15:00 前禁跑同规。
- 回补行带 src=tdx_lday 审计标记（与 live 快照区分）。
- 停牌/缺棒/坏价：跳过并计数披露，不伪 0。
- **除权 band 校验（review 2026-11-18 B1）**：TDX lday 不复权，除权日 raw 前收算出的
  pct 系统性错误（如 10 送 10 → 伪 -50%）且会压过 MBL 冻结值进打分链。用
  limit_rules 单源真实涨/跌停价校验 open：越界=除权/无涨跌幅限制新股嫌疑 →
  跳过并计 bandSuspectN 披露（宁缺勿错，fail-visible）。
- 当日盘中禁跑（单写者=live collector）：main 入口拒绝 15:00 CST 前的当日日期。
- 用法：.venv python -m scripts.backfill_auction_price_tdx [YYYY-MM-DD ...]
  （缺省 = 全部 kpl_bidding_series 日档）
"""
from __future__ import annotations

import os
import sys
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from backend.core.limit_rules import limit_down_price, limit_up_price  # noqa: E402
from backend.operations.market_dieban_tdx import _iso, read_lday, resolve_root  # noqa: E402
# kpl_auction_price 退役（2026-11-19）：改补 kpl_bidding_series.open_pct 应急兜底

TAKE = 30  # 回补日必在尾部 30 棒内；多读 1 棒保 prevclose（目标日恰为窗首时不保守漏填）


def _lday_path(root: str, code: str) -> str | None:
    # review n3：92→北交所（镜像 limit_rules 43/8/92 前缀单源；早期 9 笼统归 sh 误路由 920）
    mkt = "bj" if code.startswith(("4", "8", "92")) else (
        "sh" if code.startswith(("6", "9", "5")) else "sz")
    path = os.path.join(root, "vipdoc", mkt, "lday", f"{mkt}{code}.day")
    return path if os.path.isfile(path) else None


def open_pct_for_date(path: str, date: str) -> dict | None:
    """目标日 open/prevclose → {price, pct, prevClose}；缺棒/停牌/坏价 → None（不伪值）。

    prevClose 供调用方做除权 band 校验（review B1），落库前由 backfill 剔除。
    不复权局限：除权日 pct 错，由 band 校验拦截；本函数不单独对外承诺 pct 正确。"""
    total = max(os.path.getsize(path) // 32, 1)  # 新上市股总棒数可能 < TAKE，防负 seek
    recs = read_lday(path, min(TAKE + 1, total))
    for i, rec in enumerate(recs):
        if _iso(rec[0]) != date:
            continue
        open_ = rec[1] / 100.0
        prev = recs[i - 1][4] / 100.0 if i > 0 else 0.0
        if open_ <= 0 or prev <= 0:
            return None
        return {"price": round(open_, 4), "pct": round((open_ / prev - 1) * 100, 4),
                "prevClose": round(prev, 4), "src": "tdx_lday"}
    return None


def _intraday_forbidden(date: str, now: Any = None) -> bool:
    """当日 15:00 CST 前禁跑（单写者=live collector，盘中回补会竞态）。"""
    from datetime import datetime, timedelta, timezone
    dt = now or datetime.now(timezone(timedelta(hours=8)))
    return date == dt.strftime("%Y-%m-%d") and dt.hour < 15


def backfill(db: Any, dates: list[str] | None = None, *, root: str | None = None) -> dict:
    """逐日回补 open_pct 缺失股 → 汇总 {date: {filled, skippedExisting, noBar, samples}}。"""
    if dates is None:
        dates = sorted(d["_id"] for d in db["kpl_bidding_series"].find(
            {"_id": {"$type": "string"}}, {"_id": 1}))   # meta _id=日期串（review S4，走 _id 索引）
    if root is None:
        root, _ = resolve_root()
    summary: dict[str, dict] = {}
    for date in dates:
        universe: set[str] = set()
        # 2026-11-19 逐 tick 文档化：走 load_bidding_series(codes_only=True) 轻量读
        from backend.services.kpl_daban_archiver import load_bidding_series
        sdoc = load_bidding_series(db, date, codes_only=True) or {}
        universe.update(sdoc.get("codes") or [])
        existing = (db["kpl_bidding_series"].find_one(
            {"_id": date}, {"open_pct": 1}) or {}).get("open_pct") or {}
        filled: dict[str, dict] = {}
        no_bar: list[str] = []
        band_suspect: list[dict] = []
        for code in sorted(universe):
            if code in existing:
                continue  # 已有 open_pct，不覆盖
            if not root:
                no_bar.append(code)
                continue
            path = _lday_path(root, code)
            rec = open_pct_for_date(path, date) if path else None
            if rec is None:
                no_bar.append(code)
                continue
            # review B1：除权/无限制新股 band 校验（limit_rules 单源真实涨/跌停价，
            # 含低价股 tick 取整浮动）：越界 → 宁缺勿错，不写值只披露
            prev = rec.pop("prevClose")
            if (rec["price"] > limit_up_price(code, prev) + 0.001
                    or rec["price"] < limit_down_price(code, prev) - 0.001):
                band_suspect.append({"code": code, "pct": rec["pct"]})
                continue
            filled[code] = rec
        r: dict = {"ok": True, "n": 0}   # 无可填=无操作成功（与真失败区分）
        err = None
        if filled:
            try:
                db["kpl_bidding_series"].update_one(
                    {"_id": date},
                    {"$set": {f"open_pct.{c}": v for c, v in filled.items()}})
                r = {"ok": True, "n": len(filled)}
            except Exception as exc:  # noqa: BLE001 — 逐日隔离，一日失败不中断整轮
                r, err = {"ok": False}, f"{type(exc).__name__}: {exc}"
        summary[date] = {"universe": len(universe), "filled": r.get("n", 0) if r.get("ok") else 0,
                         "skippedExisting": len(universe & set(existing)),
                         "noBar": len(no_bar), "noBarSamples": no_bar[:8],
                         "bandSuspectN": len(band_suspect), "bandSuspectSamples": band_suspect[:8],
                         "writeOk": bool(r.get("ok")),
                         **({"writeError": err} if err else {})}
    return summary


def repair_placeholder(db: Any, date: str, *, fetch: Any = None) -> dict:
    """显式修复占位零值（2026-11-20 用户裁决③）：仅覆写 pct==0.0 且 price==昨收的行。

    非占位行（真平开/非零）一律不动；无 prev_pct 昨收参照的行跳过披露（不猜）。
    fetch 可注入（测试）；缺省 fetch_daily_bars(use_cache=False, max_probe=3)。
    返回 {candidates, repaired, skippedNoPrev, skippedMismatch, bandSuspectN,
    noBar, writeOk, samples}（fail-visible 全计数）。
    """
    from datetime import datetime, timedelta, timezone
    if fetch is None:
        from backend.operations.tdx_daily_bars import fetch_daily_bars

        def fetch(c):
            return fetch_daily_bars(c, offset=15, max_probe=3, use_cache=False)
    doc = db["kpl_bidding_series"].find_one(
        {"_id": date}, {"open_pct": 1, "prev_pct": 1, "open_pct_state": 1}) or {}
    open_rows = doc.get("open_pct") or {}
    prev_rows = doc.get("prev_pct") or {}
    zero_rows = [c for c, v in open_rows.items()
                 if isinstance(v, dict) and v.get("pct") == 0.0]
    skipped_no_prev = [c for c in zero_rows if c not in prev_rows]
    candidates = [c for c in zero_rows
                  if c in prev_rows
                  and abs(float(open_rows[c].get("price") or 0)
                          - float(prev_rows[c].get("prevClose") or -1)) < 1e-9]
    repaired: dict[str, dict] = {}
    skipped_mismatch: list[str] = []
    band_suspect: list[str] = []
    no_bar: list[str] = []
    for c in sorted(candidates):
        prev_close = float(prev_rows[c]["prevClose"])
        bars = fetch(c) or {}
        ob = bars.get(date) or {}
        closes = sorted((d, float(b["close"])) for d, b in bars.items()
                        if d < date and isinstance((b or {}).get("close"), (int, float)))
        fresh_prev = closes[-1][1] if closes else 0.0
        try:
            open_ = float(ob.get("open") or 0)
        except (TypeError, ValueError):
            open_ = 0.0
        if open_ <= 0 or fresh_prev <= 0:
            no_bar.append(c)
            continue
        if abs(fresh_prev - prev_close) > 0.001:
            skipped_mismatch.append(c)   # 除权/前收变动嫌疑：宁缺勿错
            continue
        if (open_ > limit_up_price(c, prev_close) + 0.001
                or open_ < limit_down_price(c, prev_close) - 0.001):
            band_suspect.append(c)
            continue
        repaired[c] = {"price": round(open_, 4),
                       "pct": round((open_ / prev_close - 1) * 100.0, 4),
                       "src": "tdx_bar"}
    r: dict = {"ok": True, "n": 0}
    err = None
    if repaired:
        try:
            now_iso = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")
            state = dict(doc.get("open_pct_state") or {})
            state["repair"] = {"repairedN": len(repaired), "at": now_iso,
                               "reason": "placeholder_zero_pre0930_cache",
                               "samples": sorted(repaired)[:8]}
            db["kpl_bidding_series"].update_one(
                {"_id": date},
                {"$set": {**{f"open_pct.{c}": v for c, v in repaired.items()},
                          "open_pct_state": state}})
            r = {"ok": True, "n": len(repaired)}
        except Exception as exc:  # noqa: BLE001 — 结构化留痕不抛
            r, err = {"ok": False}, f"{type(exc).__name__}: {exc}"
    return {"candidates": len(candidates),
            "repaired": r.get("n", 0) if r.get("ok") else 0,
            "skippedNoPrev": len(skipped_no_prev),
            "skippedMismatch": len(skipped_mismatch),
            "skippedMismatchSamples": skipped_mismatch[:8],
            "bandSuspectN": len(band_suspect), "noBar": len(no_bar),
            "noBarSamples": no_bar[:8], "writeOk": bool(r.get("ok")),
            **({"writeError": err} if err else {})}


def main() -> None:
    from backend.data.repositories import repository_factory
    db = repository_factory.get_runtime_mongodb_database()
    argv = sys.argv[1:]
    repair = "--repair-placeholder" in argv
    dates = [a for a in argv if not a.startswith("--")] or None
    if dates is None:
        dates = sorted(d["_id"] for d in db["kpl_bidding_series"].find(
            {"_id": {"$type": "string"}}, {"_id": 1}))   # meta _id=日期串（review S4）
    run = [d for d in dates if not _intraday_forbidden(d)]
    for d in dates:
        if d not in run:
            print(d, {"skipped": "intraday_forbidden（当日 15:00 CST 前禁跑，单写者=live collector）"})
    if repair:
        for date in run:
            print(date, {"repair_placeholder": repair_placeholder(db, date)})
        return
    for date, s in backfill(db, run).items():
        print(date, s)


if __name__ == "__main__":
    main()
