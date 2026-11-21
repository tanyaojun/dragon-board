# -*- coding: utf-8 -*-
"""板块开盘涨幅均值门历史验证 + 板块成交额阈值分析（2026-11-21 用户裁决）。

裁决：环境门简化版=MBL 在池后加「板块开盘涨幅均值>0」；更严版带板块
成交额但**阈值须回测/历史分析后裁决**——本脚本出数据不定阈值。

原料：MBL 全池历史归档（mbl_pool_history/，102 日）；板块=plate 剥 (N)
后缀单归属（历史无打标分组/桥多归属原料，口径局限声明）；板块开盘涨幅
均值=成员 bidding_pct（撮合终值=开盘涨幅）平均，缺值不计入；板块成交额
=Σbidding_amount。Outcome=TDX 只读；隔夜主口径+可交易分层（复用 B1）。

用法：
    python -m backend.operations.diagnose_board_gate_history [--days N] [--from-json PATH]
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

from backend.operations.diagnose_auction_criteria_comparison import (
    _fnum, _mean, is_tradeable, outcome_triplet)
from backend.operations.diagnose_auction_sweet_spot import (
    HIST_DIR, OUT_DIR, load_mbl_history, pick_mbl_amount, pick_non_limit_equal,
    pick_sweet_3_7)

GROUPS = ("sweet_3_7", "mbl_amount", "non_limit_equal", "mbl_equal")
PICKERS = {"sweet_3_7": pick_sweet_3_7, "mbl_amount": pick_mbl_amount,
           "non_limit_equal": pick_non_limit_equal, "mbl_equal": lambda r: sorted(r)}


def _norm_plate(bk) -> str:
    return re.sub(r"\(\d+\)$", "", str(bk or "")).strip() or "未分类"


def board_stats(rows: dict) -> dict[str, dict]:
    """板块 → {open_mean, amount_sum, n}；缺值不计入均值（fail-visible）。"""
    acc: dict[str, dict] = {}
    for r in rows.values():
        b = _norm_plate(r.get("plate"))
        a = acc.setdefault(b, {"pcts": [], "amt": 0.0, "n": 0})
        a["n"] += 1
        p, v = _fnum(r.get("bidding_pct")), _fnum(r.get("bidding_amount"))
        if p is not None:
            a["pcts"].append(p)
        if v is not None:
            a["amt"] += v
    return {b: {"open_mean": (sum(a["pcts"]) / len(a["pcts"])) if a["pcts"] else None,
                "amount_sum": a["amt"], "n": a["n"]} for b, a in acc.items()}


def simulate(hist: dict, bars_fn, dates=None) -> list[dict]:
    out = []
    for date in sorted(dates or hist):
        rows = hist.get(date) or {}
        if not rows:
            continue
        bs = board_stats(rows)
        sel = {g: PICKERS[g](rows) for g in GROUPS}
        needed = sorted(set(sum(sel.values(), [])))
        bars = {c: bars_fn(c) for c in needed}
        day = {"date": date, "universe_n": len(rows),
               "boards_positive": sorted(b for b, s in bs.items()
                                         if s["open_mean"] is not None and s["open_mean"] > 0),
               "groups": {}, "missingN": 0}
        for g in GROUPS:
            for gated in (False, True):
                key = g + ("_gated" if gated else "")
                recs, miss = [], 0
                for c in sel[g]:
                    if gated:
                        om = bs[_norm_plate(rows[c].get("plate"))]["open_mean"]
                        if om is None or om <= 0:
                            continue
                    oc = outcome_triplet(bars.get(c), date)
                    if oc is None:
                        miss += 1
                        continue
                    recs.append({"code": c, **oc})
                tr = [x for x in recs if is_tradeable(x)]
                day["groups"][key] = {
                    "n": len(recs), "n_tradeable": len(tr), "rows": recs,
                    "overnight_tr": _mean([x["ret_overnight"] for x in tr]),
                    "anchor_tr": _mean([x["ret_anchor"] for x in tr])}
                day["missingN"] += miss
        out.append(day)
    return out


def aggregate(days: list[dict]) -> dict:
    rep = {"n_days": len(days), "groups": {}}
    for g in GROUPS:
        for gated in (False, True):
            key = g + ("_gated" if gated else "")
            ov, n, wins, nd = [], 0, 0, 0
            for d in days:
                s = d["groups"][key]
                n += s["n_tradeable"]
                if s["overnight_tr"] is not None:
                    ov.append(s["overnight_tr"])
                    nd += 1
                wins += sum(1 for x in s["rows"]
                            if is_tradeable(x) and x["ret_overnight"] > 0)
            rep["groups"][key] = {"n_tradeable": n, "n_days": nd,
                                  "overnight_tr": _mean(ov),
                                  "win_rate": round(wins / n, 4) if n else None}
    # 板块成交额阈值分析：日级板块 amount_sum 三分位桶 × 成员隔夜 outcome
    # （出数据不定阈值——用户裁决阈值须历史分析后定）
    terc = {"low": [], "mid": [], "high": []}
    for d in days:
        rows_hist = None  # 板块成交额需原始 rows；simulate 未存→用 boards 统计重算
        # 从 days 无法回推板块成交额（未存）——改在 simulate 存 board_amount_tercile
        for x in d.get("_board_amount_recs", []):
            terc[x["bucket"]].append(x["ret_overnight"])
    rep["board_amount_terciles"] = {
        k: {"n": len(v), "overnight_mean": _mean(v),
            "win_rate": round(sum(1 for r in v if r > 0) / len(v), 4) if v else None}
        for k, v in terc.items()}
    return rep


def print_report(rep: dict) -> None:
    print(f"\n═══ 板块开盘涨幅均值门历史验证（{rep['n_days']} 交易日，MBL 全池）═══")
    print(f"{'组':<26}{'可交易n':<9}{'隔夜tr%':<10}{'胜率':<8}")
    for g in GROUPS:
        for gated in (False, True):
            key = g + ("_gated" if gated else "")
            s = rep["groups"][key]
            ov = f"{s['overnight_tr']:+.2f}" if s["overnight_tr"] is not None else "-"
            print(f"{key:<26}{s['n_tradeable']:<9}{ov:<10}{(s['win_rate'] or 0):<8.2f}")
    print("\n── 板块成交额三分位桶（成员隔夜，阈值裁决原料）──")
    for k, v in rep["board_amount_terciles"].items():
        om = f"{v['overnight_mean']:+.2f}" if v["overnight_mean"] is not None else "-"
        print(f"  {k}: n={v['n']} 隔夜={om}% 胜率={v['win_rate']}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="板块门历史验证+成交额阈值分析")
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
        print(f"MBL 历史 {len(hist)} 日，实验 {len(dates)} 日；TDX 只读…")
        days = simulate(hist, lambda c: fetch_daily_bars(c, offset=120), dates)
        # 板块成交额三分位 × 成员隔夜（全池可交易股，按当日板块成交额分桶）
        for d in days:
            rows = hist[d["date"]]
            bs = board_stats(rows)
            amts = sorted(s["amount_sum"] for s in bs.values())
            if len(amts) >= 3:
                q1, q2 = amts[len(amts) // 3], amts[2 * len(amts) // 3]
            else:
                q1 = q2 = 0
            recs = []
            for g in ("mbl_equal",):
                for x in d["groups"][g]["rows"]:
                    if not is_tradeable(x):
                        continue
                    amt = bs[_norm_plate(rows[x["code"]].get("plate"))]["amount_sum"]
                    bucket = "low" if amt <= q1 else ("mid" if amt <= q2 else "high")
                    recs.append({"bucket": bucket, "ret_overnight": x["ret_overnight"]})
            d["_board_amount_recs"] = recs
    rep = aggregate(days)
    rep["window"] = {"from": dates[0], "to": dates[-1]}
    print_report(rep)
    out = Path(args.out) if args.out else OUT_DIR / f"board_gate_{dates[0]}_{dates[-1]}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"report": rep, "days": days}, ensure_ascii=False), encoding="utf-8")
    print(f"JSON 归档: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())