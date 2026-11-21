# -*- coding: utf-8 -*-
"""竞价披露字段观察变体诊断（2026-11-21 五样本登记候选 7，只读纯库读零外呼）。

目的（docs auction-form-tag-selection-20261120.md「五样本 tick 分析登记」）：
002579-11-20 实锤 pctTailDelta 端点失真（末段撮合回抽污染：09:24:42 pct 1.07
→09:25:05 2.55 被大单顶回，delta=+1.48 正值掩盖打开后阴跌）与 amtAccel
结构性失效（head≤0 → None，尾段爆发吸筹形态漏判）。本脚本输出两个候选变体
的全场分布与锚点对照，供样本积累后裁决（单例不改判据，红线 9）：

- 变体 A「打开后 pct 最低→末帧回抽」（rebound）：末帧 tick pct − 打开事件后
  pct 最低点。锚点：002579=+1.48（回抽，真承接回封）vs 002077=0.00（无回抽，
  骗炮）；002771 打开后无更低（打开即低点，回抽=末帧-打开价）。
- 变体 B「amtTail 绝对量」（amtAccel=None 但 amtTail 显著 → 爆量成立？）：
  锚点：002579 amtTail=3764 万（真承接回封）vs 002077 amtTail=0（骗炮）；
  002771 amtAccel=3.8 既有判据已接住，不依赖本变体。

用法：cd quant-board && .venv/Scripts/python.exe -m backend.operations.diagnose_auction_disclosure_variants \
    --date 2026-11-20 [--codes 002579,002077,...]

只读不写库；缺字段如实 None（fail-visible 不伪装）。
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone
from typing import Any

from backend.operations.auction_trial_derive import (
    _pct_low_after_open, load_trial_rows)

ANCHORS = ["002771", "002579", "002077", "002420", "600770",
           "603931", "600520"]


def _pct_timeline(db: Any, date: str) -> dict[str, dict]:
    """序列档 → 逐股 pct 时间线（hm→pct；窗 [09:15,09:27) 同 derive 过滤）。"""
    from backend.services.kpl_daban_archiver import load_bidding_series
    sdoc = load_bidding_series(db, date)
    cst = timezone(timedelta(hours=8))
    tl: dict[str, dict] = {}
    for t in sdoc.get("ticks") or []:
        ts = t.get("ts")
        if not isinstance(ts, (int, float)):
            continue
        try:
            hm = datetime.fromtimestamp(ts, cst).strftime("%H:%M:%S")
        except Exception:
            continue
        if not ("09:15:00" <= hm < "09:27:00"):
            continue
        for it in t.get("it") or []:
            sid = str(it.get("s") or "")
            v = it.get("bidding_pct")
            if sid and isinstance(v, (int, float)):
                tl.setdefault(sid, {})[hm] = v
    return tl


def variant_row(r: dict, pct_tl: dict) -> dict:
    """行 → 两变体观测（纯库字段+时间线，缺如实 None）。"""
    open_ts = r.get("openTs")
    low = _pct_low_after_open(pct_tl, open_ts)
    last = r.get("pctLastTick")
    rebound = (last - low) if (low is not None and last is not None) else None
    return {
        "code": r["code"], "bk": r.get("bk_name"),
        "openTs": open_ts, "pctLowAfterOpen": low,
        "pctLastTick": last, "rebound": rebound,
        "pctTailDelta": r.get("pctTailDelta"),
        "amtAccel": r.get("amtAccel"), "amtTail": r.get("amtTail"),
        "amtAllZero": r.get("amtAllZero"),
        "pct0925": r.get("pct0925"), "pctGap": r.get("pctGap"),
        "zlMaxDrawdown": r.get("zlMaxDrawdown"),
        "formTag": r.get("formTag")}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="竞价披露变体诊断（只读）")
    ap.add_argument("--date", required=True)
    ap.add_argument("--codes", default=",".join(ANCHORS),
                    help="逗号分隔锚点股（默认五样本+002771/002420）")
    ap.add_argument("--db", default="mongodb://127.0.0.1:27017")
    ap.add_argument("--database", default="dragon_board_quant")
    args = ap.parse_args(argv)
    from pymongo import MongoClient
    db = MongoClient(args.db)[args.database]
    rows, state = load_trial_rows(db, args.date)
    if not rows:
        print(f"[absent] {args.date}: {state}")
        return 1
    pct_tl = _pct_timeline(db, args.date)
    anchors = [c for c in args.codes.split(",") if c]
    opened = [r for r in rows.values() if r.get("openTs")]
    print(f"date={args.date} rows={len(rows)} openedRows={len(opened)} "
          f"state={ {k: v for k, v in state.items() if k.endswith('N')} }")
    print("\n== 锚点对照 ==")
    print(f"{'code':<8}{'tag':>6}{'open':>9}{'lowOpen':>9}{'lastTk':>8}"
          f"{'rebound':>9}{'ptd':>8}{'amtAcc':>7}{'amtTail万':>10}"
          f"{'amt0':>5}{'撮合%':>8}{'gap':>7}")
    for c in anchors:
        r = rows.get(c)
        if not r:
            print(f"{c:<8} 无行"); continue
        v = variant_row(r, pct_tl.get(c) or {})
        fv = lambda x, d=2: f"{x:.{d}f}" if isinstance(x, (int, float)) else "-"
        print(f"{v['code']:<8}{str(v['formTag']):>6}{str(v['openTs']):>9}"
              f"{fv(v['pctLowAfterOpen']):>9}{fv(v['pctLastTick']):>8}"
              f"{fv(v['rebound']):>9}{fv(v['pctTailDelta']):>8}"
              f"{fv(v['amtAccel']):>7}{fv((v['amtTail'] or 0)/1e4, 0):>10}"
              f"{str(v['amtAllZero']):>5}{fv(v['pct0925']):>8}"
              f"{fv(v['pctGap']):>7}")
    # 全场分布（打开过股）：两变体分位 + amtAllZero 占比
    rebs = sorted(v["rebound"] for v in
                  (variant_row(r, pct_tl.get(r["code"]) or {})
                   for r in opened) if v["rebound"] is not None)
    az = sum(1 for r in rows.values() if r.get("amtAllZero") is True)
    print(f"\n== 打开过股变体分布 n={len(opened)} ==")
    if rebs:
        n = len(rebs)
        print(f"rebound: min={rebs[0]:.2f} P25={rebs[n//4]:.2f} "
              f"med={rebs[n//2]:.2f} P75={rebs[3*n//4]:.2f} max={rebs[-1]:.2f}")
    else:
        print("rebound: 无可用样本")
    print(f"amtAllZero=True 占全行: {az}/{len(rows)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
