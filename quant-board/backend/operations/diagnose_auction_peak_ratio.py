# -*- coding: utf-8 -*-
"""用户独门绝技回测（2026-11-21）：(竞价成交额/高峰额)*100 每日 top5。

截图定义（用户提供 App 字段说明）：高峰额=竞价期间(9:15-9:25)最大一笔撮合
成交额；竞价成交额=9:25 结束撮合成交额。ratio=峰→终撮合保留率（低=峰后
撤单塌方假强，高=真承接）。
【已改判 2026-11-21】本脚本方向（降序 top5）与峰值口径（撮合成交峰值候选列）
均已被生产裁决③推翻——生产 peakRatio=jj/全窗委买峰 max_amount、升序每板
top3（auction_strength.peak_ratio 单源，§16/§17/§19）；本脚本仅 §13 历史
证据存档，禁止按其方向/口径复用。

MBL 17 列中高峰额列位未由源码定案（adapter 无列赋值，动态配额配置层），
col9/col13/col14 三候选并行回测，**以胜率/期望本身做口径验证**（用户实战
预期正确口径胜率显著高）；col10/col13 与 col8/col6 部分重合已披露。
原料=MBL 历史回填 102 日（data/backups/.../mbl_pool_history）；Outcome=TDX
只读；隔夜主口径+open 锚+日内+可交易分层；beta=池等权。

用法：python -m backend.operations.diagnose_auction_peak_ratio [--from-json PATH]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from backend.operations.diagnose_auction_criteria_comparison import (
    _mean, is_tradeable, outcome_triplet)
from backend.operations.diagnose_auction_sweet_spot import load_mbl_history

_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = _ROOT / "data" / "backups" / "auction_criteria_comparison"
CANDIDATES = ("col9", "col13", "col14")
TOP_N = 5


def pick_peak_ratio(rows: dict, peak_key: str, top_n: int = TOP_N) -> list[str]:
    """ratio=竞价成交额/高峰额*100 降序 topN；高峰额缺/<=0 排除（不伪装）。"""
    scored = []
    for c, r in rows.items():
        amt, peak = r.get("bidding_amount"), r.get(peak_key)
        try:
            amt, peak = float(amt), float(peak)
        except (TypeError, ValueError):
            continue
        if not (amt > 0 and peak > 0):
            continue
        scored.append((amt / peak * 100, c))
    return [c for _, c in sorted(scored, key=lambda x: (-x[0], x[1]))[:top_n]]


def simulate(hist: dict, bars_fn, dates=None) -> list[dict]:
    out = []
    for date in sorted(dates or hist):
        rows = hist.get(date) or {}
        if not rows:
            continue
        sel = {f"peak_{k}": pick_peak_ratio(rows, k) for k in CANDIDATES}
        sel["pool_equal"] = sorted(rows)
        needed = sorted(set(sum(sel.values(), [])))
        bars = {c: bars_fn(c) for c in needed}
        day = {"date": date, "universe_n": len(rows), "groups": {}, "missingN": 0}
        for g, codes in sel.items():
            recs, miss = [], 0
            for c in codes:
                oc = outcome_triplet(bars.get(c), date)
                if oc is None:
                    miss += 1
                    continue
                recs.append({"code": c, **oc})
            tr = [x for x in recs if is_tradeable(x)]
            day["missingN"] += miss
            day["groups"][g] = {
                "n": len(recs), "n_tradeable": len(tr), "rows": recs,
                "overnight_tr": _mean([x["ret_overnight"] for x in tr]),
                "overnight_all": _mean([x["ret_overnight"] for x in recs]),
                "anchor_tr": _mean([x["ret_anchor"] for x in tr]),
                "intraday_tr": _mean([x["intraday"] for x in tr]),
                "win_tr": (sum(1 for x in tr if x["ret_overnight"] > 0) / len(tr)) if tr else None,
                "win_all": (sum(1 for x in recs if x["ret_overnight"] > 0) / len(recs)) if recs else None}
        out.append(day)
    return out


def aggregate(days: list[dict]) -> dict:
    groups = [f"peak_{k}" for k in CANDIDATES] + ["pool_equal"]
    rep = {"n_days": len(days), "groups": {}, "monthly": {}}
    for g in groups:
        ov, n, wins, wins_all, n_all, nd, anch, intr = [], 0, 0, 0, 0, 0, [], []
        for d in days:
            s = d["groups"][g]
            n += s["n_tradeable"]
            n_all += s["n"]
            wins += sum(1 for x in s["rows"] if is_tradeable(x) and x["ret_overnight"] > 0)
            wins_all += sum(1 for x in s["rows"] if x["ret_overnight"] > 0)
            if s["overnight_tr"] is not None:
                ov.append(s["overnight_tr"])
                nd += 1
            if s["anchor_tr"] is not None:
                anch.append(s["anchor_tr"])
            if s["intraday_tr"] is not None:
                intr.append(s["intraday_tr"])
        rep["groups"][g] = {
            "n_tradeable": n, "n_all": n_all, "n_days": nd,
            "overnight_tr": _mean(ov), "anchor_tr": _mean(anch), "intraday_tr": _mean(intr),
            "win_tr": round(wins / n, 4) if n else None,
            "win_all": round(wins_all / n_all, 4) if n_all else None,
            "overnight_all": _mean([d["groups"][g]["overnight_all"] for d in days
                                    if d["groups"][g]["overnight_all"] is not None])}
    from collections import defaultdict
    buckets = defaultdict(list)
    for d in days:
        buckets[d["date"][:7]].append(d)
    rep["monthly"] = {k: {g: {"ov": _mean([x["groups"][g]["overnight_tr"] for x in v
                                           if x["groups"][g]["overnight_tr"] is not None]),
                              "win": _mean([x["groups"][g]["win_tr"] for x in v
                                            if x["groups"][g]["win_tr"] is not None])}
                          for g in groups} | {"n_days": len(v)}
                      for k, v in sorted(buckets.items())}
    return rep


def print_report(rep: dict) -> None:
    print(f"\n═══ 独门绝技 (竞价成交额/高峰额)*100 top5（{rep['n_days']} 交易日）═══")
    print(f"{'组':<14}{'可交易n':<9}{'隔夜tr%':<10}{'胜率tr':<9}{'胜率全':<9}{'锚tr%':<9}{'日内tr%':<9}{'隔夜全%':<9}")
    for g, s in rep["groups"].items():
        def f(v): return f"{v:+.2f}" if v is not None else "-"
        print(f"{g:<14}{s['n_tradeable']:<9}{f(s['overnight_tr']):<10}"
              f"{(s['win_tr'] or 0):<9.2f}{(s['win_all'] or 0):<9.2f}"
              f"{f(s['anchor_tr']):<9}{f(s['intraday_tr']):<9}{f(s['overnight_all']):<9}")
    print("\n── 分月（隔夜tr / 胜率tr）──")
    for k, v in rep["monthly"].items():
        print(f"  {k}({v['n_days']}日): " + " | ".join(
            f"{g}={v[g]['ov']:+.2f}/{(v[g]['win'] or 0):.2f}" if v[g]["ov"] is not None
            else f"{g}=-" for g in rep["groups"]))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="竞价成交额/高峰额 top5 回测")
    ap.add_argument("--from-json", type=str, default=None)
    ap.add_argument("--out", type=str, default=None)
    args = ap.parse_args(argv)
    if args.from_json:
        days = json.loads(Path(args.from_json).read_text(encoding="utf-8"))["days"]
        dates = sorted(d["date"] for d in days)
    else:
        hist = load_mbl_history()
        dates = sorted(hist)
        from backend.operations.tdx_daily_bars import fetch_daily_bars
        print(f"MBL 历史 {len(hist)} 日；TDX 只读…")
        days = simulate(hist, lambda c: fetch_daily_bars(c, offset=120), dates)
    rep = aggregate(days)
    rep["window"] = {"from": dates[0], "to": dates[-1]}
    rep["missing_total"] = sum(d["missingN"] for d in days)
    print_report(rep)
    print(f"\n缺棒跳过合计: {rep['missing_total']}（fail-visible）")
    out = Path(args.out) if args.out else OUT_DIR / f"peak_ratio_{dates[0]}_{dates[-1]}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"report": rep, "days": days}, ensure_ascii=False), encoding="utf-8")
    print(f"JSON 归档: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())