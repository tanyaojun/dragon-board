# -*- coding: utf-8 -*-
"""MBL 全池历史日档回填（阶段 B1 研究原料，2026-11-21 用户裁决）。

预登记：docs/hotlist-jev/auction-criteria-comparison-preregistration-20261121.md §8
合同：App ui0.java:82 b() 历史=HisHomeDingPan/MorningBiddingList+Date（探针
1 发定案 errcode=0，info=统一数组位 17 列，parse_mbl_rows 单源解析）。
历史档=撮合后全池终值（掉池股不在内=天然在池宇宙；含竞价未涨停股——
试盘页归档没有的增量宇宙，甜区对照原料）。

纪律（红线 1/10）：
- 落盘=文件归档 data/backups/auction_criteria_comparison/mbl_pool_history/
  {date}.json（研究对照数据不进业务库；生产单主链=socket 派生不变）
- 窗口=试盘退役归档 102 交易日（假期冒充档已清，天然交易日历免疫）
- 分页 st=100，QPS≤1（_post_form 全局锁 2s），单发无重试循环；空列表=
  限频瞬时态披露跳过；已有归档跳过（幂等断点续跑）；单日失败不拖垮整批

用法：
    python scripts/backfill_mbl_pool_history.py [--days N] [--date YYYY-MM-DD]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT))

from backend.operations.auction_bidding_direct import parse_mbl_rows  # noqa: E402
from backend.operations.diagnose_auction_criteria_comparison import (  # noqa: E402
    load_archive)
from backend.services.kpl_ranking_service import (  # noqa: E402
    KPL_APP_BASE_PARAMS, _HOST_HISTORY, _UA_STOCKS, _post_form)

OUT_DIR = (_ROOT / "data" / "backups" / "auction_criteria_comparison"
           / "mbl_pool_history")
PAGE_SIZE = 100
MAX_PAGES = 6   # 全池 ≤600 行帽（实测 130-340；超帽披露不静默）


def fetch_day(date: str) -> dict:
    """单日全池分页拉取 → {date, rows:{code:field}, pages, state}。"""
    creds = {k: KPL_APP_BASE_PARAMS[k] for k in ("UserID", "DeviceID", "Token")}
    rows: dict[str, dict] = {}
    pages = 0
    stale = 0   # 连续零新增页计数（容忍 1 页重叠，连续 2 页无新增=分页耗尽）
    for index in range(MAX_PAGES):
        data = _post_form(
            _HOST_HISTORY,
            {"a": "MorningBiddingList", "c": "HisHomeDingPan", "Date": date,
             "Type": 4, "PidType": 0, "Order": 1, "st": PAGE_SIZE, "Index": index,
             "apiv": "w48", "VerSion": "6.3.20.2", "PhoneOSNew": 1, "Red": 0,
             **creds},
            _UA_STOCKS)
        pages += 1
        _ec = data.get("errcode")
        try:
            _ec = int(_ec)
        except (TypeError, ValueError):
            pass
        if _ec not in (0, None):
            return {"date": date, "rows": rows, "pages": pages,
                    "state": f"errcode_{_ec}"}
        info = data.get("info") or []
        if not isinstance(info, list) or not info:
            break
        prev_n = len(rows)
        rows.update(parse_mbl_rows(info))
        stale = stale + 1 if len(rows) == prev_n else 0
        if len(info) < PAGE_SIZE or stale >= 2:
            break   # 末页；或连续 2 页零新增（历史接口分页重叠，去重早停
                    # 防重复页烧预算；容忍 1 页重叠防中间页巧合全重复丢数据）
    state = "ok" if rows else "empty"
    if pages >= MAX_PAGES and len(rows) >= MAX_PAGES * PAGE_SIZE:
        state = "cap_reached"   # 超帽披露（fail-visible）
    return {"date": date, "rows": rows, "pages": pages, "state": state,
            "day_echo": data.get("day")}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="MBL 全池历史日档回填（研究归档）")
    ap.add_argument("--days", type=int, default=None, help="限量最近 N 交易日")
    ap.add_argument("--date", type=str, default=None, help="单日（调试）")
    args = ap.parse_args(argv)
    dates = [args.date] if args.date else sorted(load_archive())
    if args.days:
        dates = dates[-args.days:]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ok = skip = fail = 0
    t0 = time.time()
    for i, date in enumerate(dates, 1):
        out = OUT_DIR / f"{date}.json"
        if out.exists():
            skip += 1
            continue
        try:
            res = fetch_day(date)
            out.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
            if res["state"] == "ok":
                ok += 1
            else:
                fail += 1
            print(f"[{i}/{len(dates)}] {date}: {res['state']} "
                  f"rows={len(res['rows'])} pages={res['pages']}", flush=True)
        except Exception as exc:   # noqa: BLE001 — 单日失败不拖垮整批
            fail += 1
            print(f"[{i}/{len(dates)}] {date}: ERR {type(exc).__name__}: {exc}",
                  flush=True)
    print(f"\n完成: ok={ok} skip={skip} fail={fail} 耗时={time.time()-t0:.0f}s "
          f"归档={OUT_DIR}")
    return 0 if fail == 0 else 2


if __name__ == "__main__":
    sys.exit(main())