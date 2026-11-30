# -*- coding: utf-8 -*-
"""旧竞价金额方案完整回测（2026-11-21 用户裁决「再用历史数据回测验证之前的
竞价金额方案」）。

旧判据合同源=git ad957d26^（form_tag 重写前 production 版，研究层复活纯函数，
**不进生产**——生产单主链=板块均值门+帧指纹硬剔六条+peakRatio 升序
（中热额档与金额地板硬门均拆 2026-11-30：量能中枢上移误挡主线板，
①排单组/⑥假吃穿回归帧层），红线 1；
本脚本 row_basis/tier_jj/posture 第二套实现系历史回放豁免，
与 auction_strength"禁第二套"不冲突）：
- 板块门①：board_amt=板块 Σjj_amount ∈ 中热 [2e8,5e8)（BOARD_TIERS 五档）
- 板块门②：板块 jp 均值>0（公共均值门，三档共用；**旧判据本就有板块均值门**）
- 个股门：tier_jj=mid50_95（jp/denom×100∈[50,95)，denom=preseal?pre_percent:limit；
  **相对甜区=涨停幅的 50-95%**，非 B1 猜测的绝对 3-7%）∧ posture=decrease
  （last<first 撤减，strict 档）；medium 档不限 posture；loose 档无个股门
- 排序：板块内 jj_ratio 降序每板前三（max_per_board=3 旧默认）
- jp 双口径：process=percent（窗内观测末帧）/ terminal=jj_percent（开盘涨幅）

原料=试盘退役归档 102 日（board=bk_name 剥后缀单归属，历史无韭研/打标多归属
原料，局限声明）；Outcome=TDX 只读；隔夜主口径+open 锚+日内+可交易分层
（开盘价口径复用阶段 A）；beta=在池等权（同宇宙）。

用法：
    python -m backend.operations.diagnose_auction_legacy_amount [--days N] [--from-json PATH]
"""
from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import sys
from pathlib import Path

from backend.operations.diagnose_auction_criteria_comparison import (
    _mean, in_pool, is_tradeable, load_archive, outcome_triplet)

_ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = _ROOT / "data" / "backups" / "auction_criteria_comparison"

BOARD_TIERS = [("冷 <5000万", 5e7), ("温 5000万-2亿", 2e8), ("中热 2-5亿", 5e8),
               ("热 5-10亿", 1e9), ("过热 ≥10亿", float("inf"))]
TIER_MID_HOT = "中热 2-5亿"
GROUPS = ("legacy_strict", "legacy_medium", "legacy_loose", "pool_equal")
# 消融变体（alpha 源定位，2026-11-21）：gates 子集组合
ABLATIONS = {
    "abl_full": ("boardtier", "meangate", "mid50", "posture"),
    "abl_no_posture": ("boardtier", "meangate", "mid50"),
    "abl_no_mid50": ("boardtier", "meangate", "posture"),
    "abl_no_boardtier": ("meangate", "mid50", "posture"),
    "abl_no_meangate": ("boardtier", "mid50", "posture"),
    "abl_stock_only": ("mid50", "posture"),
    "abl_board_only": ("boardtier", "meangate"),
}


def _fnum(x):
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _limit(code: str) -> float:
    if code[:2] in ("43", "83", "87", "92"):
        return 30.0
    if code[:2] in ("30", "68"):
        return 20.0
    return 10.0


def row_basis(code: str, r: dict) -> dict:
    """旧合同：ST 探测 pre_percent∈[4.9,5.1]→limit 5；preseal=昨涨停。"""
    lim = _limit(code)
    if 4.9 <= (r.get("pre_percent") or -1) <= 5.1:
        lim = 5.0
    return {"limit": lim, "preseal": (r.get("pre_percent") or 0) >= lim * 0.99}


def tier_jj(jp, denom) -> str:
    if jp is None or not denom:
        return "no_ratio"
    x = jp / denom * 100
    return "top95" if x >= 95 else ("mid50_95" if x >= 50 else "low_lt50")


def posture(r: dict) -> str:
    f, l = _fnum(r.get("first_amount")), _fnum(r.get("last_amount"))
    if f is None or l is None:
        return "no_data"
    return "maintain" if l >= f else "decrease"


def board_tier(amt) -> str:
    if amt is None:
        return "未分板块"
    for name, hi in BOARD_TIERS:
        if amt < hi:
            return name
    return BOARD_TIERS[-1][0]


def _norm(bk) -> str:
    return re.sub(r"\(\d+\)$", "", str(bk or "")).strip() or "未分类"


def pick_legacy(rows: dict, tier: str, jp_key: str, max_per_board: int = 3,
                gates: tuple | None = None, mid_lo: float = 2e8) -> list[str]:
    """旧判据完整复活：中热板∧均值门∧个股门(按档)∧每板 jj_ratio 前三。

    gates=None → 按 tier 派生（strict=全四门 / medium=无撤减 / loose=仅板
    两门，旧合同）；显式 gates=消融开关（2026-11-21 alpha 源定位）：
    boardtier=中热额档 / meangate=板块均值>0 / mid50=相对甜区 / posture=撤减。
    mid_lo=额档下沿（2026-11-21 用户裁决放宽 2e8→1e8 对照用）。"""
    if gates is None:
        gates = {"strict": ("boardtier", "meangate", "mid50", "posture"),
                 "medium": ("boardtier", "meangate", "mid50"),
                 "loose": ("boardtier", "meangate")}[tier]
    prepared = []
    amts: dict[str, float] = {}
    means: dict[str, list[float]] = {}
    for c, r in rows.items():
        b = _norm(r.get("bk_name"))
        basis = row_basis(c, r)
        jp = _fnum(r.get(jp_key))
        amts[b] = amts.get(b, 0.0) + (_fnum(r.get("jj_amount")) or 0.0)
        if jp is not None:
            means.setdefault(b, []).append(jp)
        prepared.append((c, r, b, basis, jp))
    groups: dict[str, list[tuple[float, str]]] = {}
    for c, r, b, basis, jp in prepared:
        if "boardtier" in gates and not (mid_lo <= amts.get(b, 0.0) < 5e8):
            continue
        mv = means.get(b)
        m = sum(mv) / len(mv) if mv else None
        if "meangate" in gates and (m is None or m <= 0):
            continue
        denom = r.get("pre_percent") if basis["preseal"] else basis["limit"]
        jt = tier_jj(jp, denom)
        po = posture(r)
        if "mid50" in gates and jt != "mid50_95":
            continue
        if "posture" in gates and po != "decrease":
            continue
        ratio = (jp / denom * 100) if (jp is not None and denom) else None
        groups.setdefault(b, []).append((ratio if ratio is not None else 0.0, c))
    out: list[str] = []
    for b in sorted(groups):
        out += [c for _, c in sorted(groups[b], key=lambda x: (-x[0], x[1]))[:max_per_board]]
    return out


def simulate(arch: dict, bars_fn, dates=None, mid_lo: float = 2e8) -> list[dict]:
    out = []
    for date in sorted(dates or arch):
        rows = arch.get(date) or {}
        if not rows:
            continue
        sel = {}
        for tier in ("strict", "medium", "loose"):
            sel[f"legacy_{tier}"] = pick_legacy(rows, tier, "jj_percent", mid_lo=mid_lo)
        for name, gates in ABLATIONS.items():
            sel[name] = pick_legacy(rows, "loose", "jj_percent", gates=gates, mid_lo=mid_lo)
        sel["pool_equal"] = sorted(c for c, r in rows.items() if in_pool(r))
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
                "intraday_tr": _mean([x["intraday"] for x in tr])}
        out.append(day)
    return out


def aggregate(days: list[dict]) -> dict:
    rep = {"n_days": len(days), "groups": {}, "monthly": {}}
    beta = {d["date"]: d["groups"]["pool_equal"]["overnight_tr"] for d in days}
    for g in GROUPS + tuple(ABLATIONS):
        ov, overs, n, wins, nd = [], [], 0, 0, 0
        for d in days:
            s = d["groups"][g]
            n += s["n_tradeable"]
            wins += sum(1 for x in s["rows"] if is_tradeable(x) and x["ret_overnight"] > 0)
            if s["overnight_tr"] is not None:
                ov.append(s["overnight_tr"])
                nd += 1
                b = beta.get(d["date"])
                if b is not None:
                    overs.append(s["overnight_tr"] - b)
        rep["groups"][g] = {
            "n_tradeable": n, "n_days": nd, "overnight_tr": _mean(ov),
            "excess_tr": _mean(overs),
            "win_rate": round(wins / n, 4) if n else None,
            "anchor_tr": _mean([d["groups"][g]["anchor_tr"] for d in days
                                if d["groups"][g]["anchor_tr"] is not None]),
            "overnight_all": _mean([d["groups"][g]["overnight_all"] for d in days
                                    if d["groups"][g]["overnight_all"] is not None])}
    from collections import defaultdict
    buckets = defaultdict(list)
    for d in days:
        buckets[d["date"][:7]].append(d)
    rep["monthly"] = {k: {g: _mean([x["groups"][g]["overnight_tr"] for x in v
                                    if x["groups"][g]["overnight_tr"] is not None])
                          for g in GROUPS} | {"n_days": len(v)}
                      for k, v in sorted(buckets.items())}
    return rep


def print_report(rep: dict) -> None:
    print(f"\n═══ 旧竞价金额方案完整回测（{rep['n_days']} 交易日，terminal 口径 jp=jj_percent）═══")
    print(f"{'组':<16}{'可交易n':<9}{'有效日':<7}{'隔夜tr%':<10}{'超额tr%':<10}{'胜率':<8}{'锚tr%':<9}{'隔夜全%':<9}")
    for g in GROUPS + tuple(ABLATIONS):
        s = rep["groups"][g]
        def f(v): return f"{v:+.2f}" if v is not None else "-"
        print(f"{g:<16}{s['n_tradeable']:<9}{s['n_days']:<7}{f(s['overnight_tr']):<10}"
              f"{f(s['excess_tr']):<10}{(s['win_rate'] or 0):<8.2f}"
              f"{f(s['anchor_tr']):<9}{f(s['overnight_all']):<9}")
    print("\n── 分月隔夜 tr ──")
    for k, v in rep["monthly"].items():
        print(f"  {k}({v['n_days']}日): " + " | ".join(
            f"{g}={v[g]:+.2f}" if v[g] is not None else f"{g}=-" for g in GROUPS))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="旧竞价金额方案完整回测")
    ap.add_argument("--days", type=int, default=None)
    ap.add_argument("--from-json", type=str, default=None)
    ap.add_argument("--out", type=str, default=None)
    ap.add_argument("--mid-lo", type=float, default=2e8, help="额档下沿（2026-11-21 放宽对照）")
    args = ap.parse_args(argv)
    if args.from_json:
        days = json.loads(Path(args.from_json).read_text(encoding="utf-8"))["days"]
        dates = sorted(d["date"] for d in days)
    else:
        arch = load_archive()
        dates = sorted(arch)
        if args.days:
            dates = dates[-args.days:]
        from backend.operations.tdx_daily_bars import fetch_daily_bars
        print(f"归档 {len(arch)} 日，实验 {len(dates)} 日；TDX 只读…")
        days = simulate(arch, lambda c: fetch_daily_bars(c, offset=120), dates,
                        mid_lo=args.mid_lo)
    rep = aggregate(days)
    rep["window"] = {"from": dates[0], "to": dates[-1]}
    rep["missing_total"] = sum(d["missingN"] for d in days)
    print_report(rep)
    print(f"\n缺棒跳过合计: {rep['missing_total']}（fail-visible）")
    out = Path(args.out) if args.out else OUT_DIR / f"legacy_amount_{dates[0]}_{dates[-1]}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"report": rep, "days": days}, ensure_ascii=False), encoding="utf-8")
    print(f"JSON 归档: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())