# -*- coding: utf-8 -*-
"""甜区宇宙对照（阶段 B1，2026-11-21 用户裁决「1/2 请实施」）。

预登记：docs/hotlist-jev/auction-criteria-comparison-preregistration-20261121.md §8
阶段 A 结论：试盘页在池宇宙 97% 一字板不可买，可交易 T 开盘买负期望；
隔夜口径（T 收买）反转正。B1 扩宇宙=MBL 全池历史终值（含竞价未涨停股），
检验「竞价强势但未涨停」甜区（bidding_pct 3-7%）的隔夜期望。

原料：data/backups/auction_criteria_comparison/mbl_pool_history/{date}.json
（scripts/backfill_mbl_pool_history.py 回填，102 交易日；历史接口 ~105 行帽，
尾段弱股截断披露——11-16 缺 9 股竞价额 max 289 万 << 全池中位 1605 万）。
Outcome=TDX 只读（offset=120）；隔夜主口径+open 锚副+日内；可交易过滤=
开盘价口径（复用阶段 A is_tradeable）。零 KPL/WzsLinker 外呼。

用法：
    python -m backend.operations.diagnose_auction_sweet_spot [--days N] [--from-json PATH]
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

from backend.core.limit_rules import limit_ratio
from backend.operations.diagnose_auction_criteria_comparison import (
    _fnum, _mean, is_tradeable, outcome_triplet)

_ROOT = Path(__file__).resolve().parents[2]
HIST_DIR = (_ROOT / "data" / "backups" / "auction_criteria_comparison"
            / "mbl_pool_history")
OUT_DIR = _ROOT / "data" / "backups" / "auction_criteria_comparison"

GROUPS = ("sweet_3_7", "sweet_wide", "mbl_amount", "non_limit_equal", "mbl_equal")


def load_mbl_history(dir_path: Path = HIST_DIR) -> dict[str, dict[str, dict]]:
    out = {}
    for f in sorted(Path(dir_path).glob("*.json")):
        d = json.loads(f.read_text(encoding="utf-8"))
        if d.get("rows"):
            out[d["date"]] = d["rows"]
    return out


def _bp(row: dict) -> float | None:
    return _fnum(row.get("bidding_pct"))


def _ba(row: dict) -> float | None:
    return _fnum(row.get("bidding_amount"))


def _sweet(rows: dict, lo: float, hi: float, cap: int = 6) -> list[str]:
    cand = [(c, _ba(r)) for c, r in rows.items()
            if _bp(r) is not None and lo <= _bp(r) <= hi and _ba(r) is not None]
    return [c for c, _ in sorted(cand, key=lambda x: (-x[1], x[0]))[:cap]]


def pick_sweet_3_7(rows): return _sweet(rows, 3.0, 7.0)
def pick_sweet_wide(rows): return _sweet(rows, 2.0, 8.0)


def pick_mbl_amount(rows, cap: int = 6) -> list[str]:
    cand = [(c, _ba(r)) for c, r in rows.items() if _ba(r) is not None]
    return [c for c, _ in sorted(cand, key=lambda x: (-x[1], x[0]))[:cap]]


def pick_non_limit_equal(rows) -> list[str]:
    """全部竞价未涨停在池股（bidding_pct < limit×0.99，制度比例单源 limit_rules）。"""
    return sorted(c for c, r in rows.items()
                  if _bp(r) is not None and _bp(r) < limit_ratio(c) * 100 * 0.99)


def pick_mbl_equal(rows) -> list[str]:
    return sorted(rows)


PICKERS = {"sweet_3_7": pick_sweet_3_7, "sweet_wide": pick_sweet_wide,
           "mbl_amount": pick_mbl_amount, "non_limit_equal": pick_non_limit_equal,
           "mbl_equal": pick_mbl_equal}


def simulate(hist: dict, bars_fn, dates: list[str] | None = None) -> list[dict]:
    out = []
    for date in sorted(dates or hist):
        rows = hist.get(date) or {}
        if not rows:
            continue
        sel = {g: PICKERS[g](rows) for g in GROUPS}
        needed = sorted(set(sum(sel.values(), [])))
        bars = {c: bars_fn(c) for c in needed}
        day = {"date": date, "universe_n": len(rows), "groups": {}, "missingN": 0}
        for g in GROUPS:
            recs, miss = [], 0
            for c in sel[g]:
                oc = outcome_triplet(bars.get(c), date)
                if oc is None:
                    miss += 1
                    continue
                recs.append({"code": c, "bidding_pct": _bp(rows[c]), **oc})
            day["missingN"] += miss
            tr = [x for x in recs if is_tradeable(x)]
            day["groups"][g] = {
                "n": len(recs), "missingN": miss, "rows": recs,
                "n_tradeable": len(tr),
                "overnight": _mean([x["ret_overnight"] for x in recs]),
                "overnight_tr": _mean([x["ret_overnight"] for x in tr]),
                "anchor": _mean([x["ret_anchor"] for x in recs]),
                "anchor_tr": _mean([x["ret_anchor"] for x in tr]),
                "intraday_tr": _mean([x["intraday"] for x in tr])}
        out.append(day)
    return out


def aggregate(days: list[dict]) -> dict:
    """隔夜主口径聚合；超额=对 mbl_equal 可交易隔夜配对。"""
    rep = {"n_days": len(days), "groups": {}, "monthly": {},
           "cases": {"best": [], "worst": []}}
    beta_tr = {d["date"]: d["groups"]["mbl_equal"]["overnight_tr"] for d in days}
    for g in GROUPS:
        ov, ov_tr, overs, n, ntr, wins = [], [], [], 0, 0, 0
        for d in days:
            s = d["groups"][g]
            n += s["n"]
            ntr += s["n_tradeable"]
            if s["overnight"] is not None:
                ov.append(s["overnight"])
            if s["overnight_tr"] is not None:
                ov_tr.append(s["overnight_tr"])
                b = beta_tr.get(d["date"])
                if b is not None:
                    overs.append(s["overnight_tr"] - b)
            wins += sum(1 for x in s["rows"]
                        if is_tradeable(x) and x["ret_overnight"] > 0)
        rep["groups"][g] = {
            "n_stocks": n, "n_tradeable": ntr, "n_days": len(ov_tr),
            "overnight_all": _mean(ov), "overnight_tr": _mean(ov_tr),
            "excess_overnight_tr": _mean(overs),
            "win_rate_overnight_tr": round(wins / ntr, 4) if ntr else None,
            "anchor_tr": _mean([d["groups"][g]["anchor_tr"] for d in days
                                if d["groups"][g]["anchor_tr"] is not None]),
            "intraday_tr": _mean([d["groups"][g]["intraday_tr"] for d in days
                                  if d["groups"][g]["intraday_tr"] is not None])}
    buckets = defaultdict(list)
    for d in days:
        buckets[d["date"][:7]].append(d)
    rep["monthly"] = {k: {g: _mean([x["groups"][g]["overnight_tr"] for x in v
                                    if x["groups"][g]["overnight_tr"] is not None])
                          for g in GROUPS} | {"n_days": len(v)}
                      for k, v in sorted(buckets.items())}
    flat = [(g, d["date"], x) for d in days for g in GROUPS[:3]
            for x in d["groups"][g]["rows"] if is_tradeable(x)]
    flat.sort(key=lambda t: t[2]["ret_overnight"])
    rep["cases"]["worst"] = [{"group": g, "date": dt, "code": x["code"],
                              "overnight": round(x["ret_overnight"], 2)} for g, dt, x in flat[:5]]
    rep["cases"]["best"] = [{"group": g, "date": dt, "code": x["code"],
                             "overnight": round(x["ret_overnight"], 2)} for g, dt, x in flat[-5:]]
    return rep


def print_report(rep: dict) -> None:
    print(f"\n═══ 甜区宇宙对照（阶段 B1，{rep['n_days']} 交易日，MBL 全池历史）═══")
    print("隔夜主口径（T 收盘确认买→T+1 收盘卖）；tr=可交易（开盘未封涨停）")
    print(f"{'组':<17}{'股数':<7}{'可交易':<7}{'隔夜全%':<9}{'隔夜tr%':<9}{'超额tr%':<9}{'隔夜胜率':<9}{'锚tr%':<9}{'日内tr%':<8}")
    for g in GROUPS:
        s = rep["groups"][g]
        def f(v): return f"{v:+.2f}" if v is not None else "-"
        print(f"{g:<17}{s['n_stocks']:<7}{s['n_tradeable']:<7}"
              f"{f(s['overnight_all']):<9}{f(s['overnight_tr']):<9}"
              f"{f(s['excess_overnight_tr']):<9}{(s['win_rate_overnight_tr'] or 0):<9.2f}"
              f"{f(s['anchor_tr']):<9}{f(s['intraday_tr']):<8}")
    print("\n── 分月隔夜 tr 均值 ──")
    for k, v in rep["monthly"].items():
        print(f"  {k}({v['n_days']}日): " + " | ".join(
            f"{g}={v[g]:+.2f}" if v[g] is not None else f"{g}=-" for g in GROUPS))
    print("\n── 可交易最差 5 ──")
    for c in rep["cases"]["worst"]:
        print(f"  {c['date']} {c['code']} [{c['group']}] {c['overnight']:+.2f}%")
    print("── 可交易最好 5 ──")
    for c in rep["cases"]["best"]:
        print(f"  {c['date']} {c['code']} [{c['group']}] {c['overnight']:+.2f}%")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="甜区宇宙对照（阶段 B1）")
    ap.add_argument("--days", type=int, default=None)
    ap.add_argument("--from-json", type=str, default=None)
    ap.add_argument("--out", type=str, default=None)
    args = ap.parse_args(argv)
    if args.from_json:
        days = json.loads(Path(args.from_json).read_text(encoding="utf-8"))["days"]
        dates = sorted(d["date"] for d in days)
    else:
        hist = load_mbl_history()
        dates = sorted(hist)
        if args.days:
            dates = dates[-args.days:]
        from backend.operations.tdx_daily_bars import fetch_daily_bars
        print(f"MBL 历史 {len(hist)} 日，实验 {len(dates)} 日；TDX 只读 outcome…")
        days = simulate(hist, lambda c: fetch_daily_bars(c, offset=120), dates)
    rep = aggregate(days)
    rep["window"] = {"from": dates[0], "to": dates[-1]}
    rep["missing_total"] = sum(d["missingN"] for d in days)
    print_report(rep)
    print(f"\n缺棒跳过合计: {rep['missing_total']}（fail-visible）")
    out = Path(args.out) if args.out else OUT_DIR / f"sweet_spot_b1_{dates[0]}_{dates[-1]}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"report": rep, "days": days}, ensure_ascii=False), encoding="utf-8")
    print(f"JSON 归档: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())