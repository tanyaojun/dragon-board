# -*- coding: utf-8 -*-
"""竞价龙头判据对照实验（阶段 A 日档级，2026-11-21）。

预登记：docs/hotlist-jev/auction-criteria-comparison-preregistration-20261121.md
触发：11-19 八只 T+1 负超额 → 用户裁决全面重审判据（MBL 池=服务端风控，
池内选股判据待数据裁决）。本脚本回答：金额派（板块共振）vs 形态近似派
（撤幅守卫+浅回落）vs 朴素金额派 vs 在池等权 beta，102 交易日历史 outcome。

原料（红线 1：对照数据文件归档不进业务库）：
- 试盘日档=data/backups/auction_trial_raw_retire_20261118 bson.gz 退役归档
  （102 交易日 06-12→11-17，9648 行；单主链裁决退役前的 mongodump 归档）
- outcome=TDX fetch_daily_bars 只读（offset=120 覆盖窗；进程缓存共享）

纪律：
- 零 KPL/WzsLinker 外呼；TDX 只读免审批（量级预登记 §1）
- T 日 09:25 信息集选股（end_time/jj_amount/max/last 均为当日竞价终态），
  无未来函数；T+1 outcome=日线实际相邻棒
- 缺棒/缺字段跳过+计数（fail-visible 不伪装）；ST 不特判（日档无 names，
  局限声明）；②无 amtAccel（日档无时序）比生产形态派弱，阶段 B 补验
- 产物 stdout 报告 + JSON 归档 data/backups/auction_criteria_comparison/

用法：
    python -m backend.operations.diagnose_auction_criteria_comparison [--days N] [--out PATH]
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

import bson

_ROOT = Path(__file__).resolve().parents[2]
ARCHIVE_PATH = (_ROOT / "data" / "backups" / "auction_trial_raw_retire_20261118"
                / "dragon_board_quant" / "auction_trial_raw.bson.gz")
OUT_DIR = _ROOT / "data" / "backups" / "auction_criteria_comparison"

GROUPS = ("amount_sector", "form_approx", "amount_naive", "pool_equal")


# ── 原料读口 ─────────────────────────────────────────────────────────────

def load_archive(path: Path = ARCHIVE_PATH) -> dict[str, dict[str, dict]]:
    """退役归档 bson.gz → {date: {code: row}}；无 rows 的补字段档跳过。"""
    docs = bson.decode_all(gzip.decompress(Path(path).read_bytes()))
    return {d["_id"]: d["rows"] for d in docs
            if d.get("rows") and isinstance(d["rows"], dict)}


def _fnum(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None  # NaN → None


def in_pool(row: dict) -> bool:
    """在池资格单源=auction_strength.mbl_in_pool（§22 生产/回测同口径）。"""
    from backend.analysis.hotlist.auction_strength import mbl_in_pool
    return mbl_in_pool(row)


def _norm_board(bk: str | None) -> str:
    """KPL 板块原词剥 (N) 后缀（历史韭研桥不可回溯，预登记局限声明）。"""
    s = re.sub(r"\(\d+\)$", "", str(bk or "")).strip()
    return s or "未分类"


def drawdown_pct(row: dict) -> float | None:
    """全窗撤幅%=(max−last)/max×100；max 缺/≤0 → None（不硬判）。"""
    mx, last = _fnum(row.get("max_amount")), _fnum(row.get("last_amount"))
    if mx is None or mx <= 0 or last is None:
        return None
    return (mx - last) / mx * 100.0


def _limit_by_code(code: str) -> float:
    """涨跌幅制度按代码前缀（ST 5% 日档无 names 不可判，局限声明）。"""
    c = str(code)
    if c.startswith(("300", "301", "688", "689")):
        return 20.0
    if c.startswith(("8", "4", "92")):
        return 30.0
    return 10.0


def is_one_word(code: str, jj_percent) -> bool:
    """疑似一字板=竞价撮合涨幅≥涨停幅×0.99（开盘即涨停不可买，
    回测绝对收益 inflated 的偏差源；精确制度口径替代 ≥9.9 粗估）。"""
    jp = _fnum(jj_percent)
    return jp is not None and jp >= _limit_by_code(code) * 0.99


# ── 四组选股（T 日 09:25 信息集） ────────────────────────────────────────

def pick_amount_sector(rows: dict[str, dict], top_boards: int = 3,
                       per_board: int = 2) -> list[str]:
    """①金额派·板块共振：在池→板块 Σjj_amount top3→板块内 jj_ratio top2。"""
    pool = {c: r for c, r in rows.items() if in_pool(r)}
    boards: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for c, r in pool.items():
        jj = _fnum(r.get("jj_amount"))
        if jj is not None:
            boards[_norm_board(r.get("bk_name"))].append((c, jj))
    ranked = sorted(boards.items(), key=lambda kv: -sum(v for _, v in kv[1]))
    picks: list[str] = []
    for _b, items in ranked[:top_boards]:
        mean = sum(v for _, v in items) / len(items)
        if mean <= 0:
            continue
        for c, jj in sorted(items, key=lambda x: -(x[1] / mean))[:per_board]:
            picks.append(c)
    return picks


def pick_form_approx(rows: dict[str, dict], cap: int = 6) -> list[str]:
    """②形态近似派：在池+全窗撤幅≤50%+jj_percent>−2→jj_percent 降序 top6。

    无 amtAccel（日档无时序）——比生产形态派弱，预登记局限声明。"""
    cand = []
    for c, r in rows.items():
        if not in_pool(r):
            continue
        dd, jp = drawdown_pct(r), _fnum(r.get("jj_percent"))
        if dd is not None and dd <= 50.0 and jp is not None and jp > -2.0:
            cand.append((jp, c))
    return [c for _, c in sorted(cand, key=lambda x: (-x[0], x[1]))[:cap]]


def pick_amount_naive(rows: dict[str, dict], cap: int = 6) -> list[str]:
    """③朴素金额派：在池 jj_amount 绝对值降序 top6（对照：板块相对是否必要）。"""
    cand = [(c, _fnum(r.get("jj_amount"))) for c, r in rows.items() if in_pool(r)]
    cand = [(c, v) for c, v in cand if v is not None]
    return [c for c, _ in sorted(cand, key=lambda x: (-x[1], x[0]))[:cap]]


def pick_pool_equal(rows: dict[str, dict]) -> list[str]:
    """④在池等权 beta：在池全体。"""
    return sorted(c for c, r in rows.items() if in_pool(r))


PICKERS = {"amount_sector": pick_amount_sector, "form_approx": pick_form_approx,
           "amount_naive": pick_amount_naive, "pool_equal": pick_pool_equal}


# ── outcome（TDX 日线双口径） ────────────────────────────────────────────

def outcome_triplet(bars: dict[str, dict] | None, date: str) -> dict | None:
    """{anchor=T open, t_close, t1_close, t1_date, open_pct}；缺棒/无 T+1 → None。

    open_pct=T 开盘涨幅（vs T-1 收盘，bars 实际相邻棒）——可交易性判定
    原料（开盘即涨停不可买）；首日无 T-1 → open_pct=None（回退 jj_percent
    口径，fail-visible）。买入动作 09:30 发生时开盘价已知，非未来函数。"""
    if not bars or date not in bars:
        return None
    dates = sorted(bars)
    i = dates.index(date)
    if i + 1 >= len(dates):
        return None
    t, t1 = bars[date], bars[dates[i + 1]]
    a, tc, t1c = _fnum(t.get("open")), _fnum(t.get("close")), _fnum(t1.get("close"))
    if not a or a <= 0 or tc is None or t1c is None:
        return None
    open_pct = None
    if i > 0:
        pc = _fnum(bars[dates[i - 1]].get("close"))
        if pc and pc > 0:
            open_pct = (a / pc - 1) * 100
    return {"anchor": a, "t_close": tc, "t1_close": t1c, "t1_date": dates[i + 1],
            "open_pct": open_pct,
            "ret_anchor": (t1c / a - 1) * 100, "ret_overnight": (t1c / tc - 1) * 100,
            "intraday": (tc / a - 1) * 100}


def is_tradeable(rec: dict) -> bool:
    """可交易=开盘未封涨停（open_pct < limit×0.99）；open_pct 缺→回退
    竞价终值口径（jj_percent < limit×0.99， auction 未涨停⇒开盘大概率
    未涨停）；两者均缺→保守视为可交易（不静默剔除）。"""
    lim = _limit_by_code(rec["code"]) * 0.99
    op = _fnum(rec.get("open_pct"))
    if op is not None:
        return op < lim
    return not is_one_word(rec["code"], rec.get("jj_percent"))


def simulate(archive: dict[str, dict[str, dict]], bars_fn,
             dates: list[str] | None = None) -> list[dict]:
    """逐日四组选股+outcome；bars_fn(code)→{date:{open,close}}|None。"""
    out = []
    for date in sorted(dates or archive):
        rows = archive.get(date) or {}
        if not rows:
            continue
        sel = {g: PICKERS[g](rows) for g in GROUPS}
        needed = sorted(set(sum(sel.values(), [])))
        bars = {c: bars_fn(c) for c in needed}
        day: dict = {"date": date, "universe_n": len(rows),
                     "pool_n": len(sel["pool_equal"]),
                     "dropped_share": round(1 - len(sel["pool_equal"]) / len(rows), 4),
                     "groups": {}, "missingN": 0}
        for g in GROUPS:
            recs, miss = [], 0
            for c in sel[g]:
                oc = outcome_triplet(bars.get(c), date)
                if oc is None:
                    miss += 1
                    continue
                recs.append({"code": c, "jj_percent": _fnum(rows[c].get("jj_percent")), **oc})
            day["missingN"] += miss
            day["groups"][g] = {"n": len(recs), "missingN": miss, "rows": recs,
                                "ret_anchor": _mean([r["ret_anchor"] for r in recs]),
                                "ret_overnight": _mean([r["ret_overnight"] for r in recs]),
                                "intraday": _mean([r["intraday"] for r in recs])}
        out.append(day)
    return out


def _mean(xs: list[float]) -> float | None:
    return round(statistics.mean(xs), 4) if xs else None


# ── 聚合报告 ─────────────────────────────────────────────────────────────

def aggregate(days: list[dict]) -> dict:
    """组级统计+配对超额（vs beta）+分月+环境桶+头尾案例。

    环境桶=当日掉池率中位数动态分割（试盘宇宙掉池率恒高，固定 50% 阈
    无区分度——102 日全落同桶教训）；疑似一字板披露（jj_percent≥9.9，
    主板口径，20cm 低估）：开盘即涨停不可买，回测假设可买→绝对收益
     inflated，组间超额相对公平（预登记局限声明）。"""
    rep: dict = {"n_days": len(days), "groups": {}, "monthly": {}, "env": {},
                 "cases": {"best": [], "worst": []}}
    beta_by_date = {d["date"]: d["groups"]["pool_equal"]["ret_anchor"] for d in days}
    # 可交易分层：排除一字板（开盘即涨停不可买）——beta_tradeable 为
    # 在池非一字等权日收益，各组 tradeable 超额对其配对（真 alpha 口径）。
    beta_tr_by_date = {}
    for d in days:
        tr = [x["ret_anchor"] for x in d["groups"]["pool_equal"]["rows"]
              if is_tradeable(x)]
        beta_tr_by_date[d["date"]] = _mean(tr)
    drops = sorted(d["dropped_share"] for d in days)
    drop_med = statistics.median(drops) if drops else 0.5
    rep["env_drop_median"] = drop_med
    for g in GROUPS:
        rets, overs, wins, n, ow = [], [], 0, 0, 0
        tr_rets, tr_overs, tr_wins, tr_n = [], [], 0, 0
        tr_overnight, tr_intraday, tr_ow_wins = [], [], 0
        for d in days:
            r = d["groups"][g]["ret_anchor"]
            if r is None:
                continue
            rets.append(r)
            n += d["groups"][g]["n"]
            b = beta_by_date.get(d["date"])
            if b is not None:
                overs.append(r - b)
            wins += sum(1 for x in d["groups"][g]["rows"] if x["ret_anchor"] > 0)
            ow += sum(1 for x in d["groups"][g]["rows"]
                      if not is_tradeable(x))
            tr = [x for x in d["groups"][g]["rows"] if is_tradeable(x)]
            if tr:
                trm = statistics.mean(x["ret_anchor"] for x in tr)
                tr_rets.append(trm)
                tr_n += len(tr)
                tr_wins += sum(1 for x in tr if x["ret_anchor"] > 0)
                bt = beta_tr_by_date.get(d["date"])
                if bt is not None:
                    tr_overs.append(trm - bt)
                tr_overnight.append(statistics.mean(x["ret_overnight"] for x in tr))
                tr_intraday.append(statistics.mean(x["intraday"] for x in tr))
                tr_ow_wins += sum(1 for x in tr if x["ret_overnight"] > 0)
        rep["groups"][g] = {
            "n_stocks": n, "n_days": len(rets),
            "mean": _mean(rets), "median": round(statistics.median(rets), 4) if rets else None,
            "win_rate_day": round(sum(1 for r in rets if r > 0) / len(rets), 4) if rets else None,
            "win_rate_stock": round(wins / n, 4) if n else None,
            "worst_day": round(min(rets), 4) if rets else None,
            "excess_vs_beta": _mean(overs),
            "one_word_n": ow,  # 不可买数（开盘封涨停，open_pct 口径）
            "tradeable": {"n_stocks": tr_n, "n_days": len(tr_rets),
                          "mean": _mean(tr_rets),
                          "win_rate_stock": round(tr_wins / tr_n, 4) if tr_n else None,
                          "excess_vs_beta_tradeable": _mean(tr_overs),
                          "mean_overnight": _mean(tr_overnight),
                          "win_rate_overnight": round(tr_ow_wins / tr_n, 4) if tr_n else None,
                          "mean_intraday": _mean(tr_intraday)},
            "mean_overnight": _mean([d["groups"][g]["ret_overnight"] for d in days
                                     if d["groups"][g]["ret_overnight"] is not None]),
            "mean_intraday": _mean([d["groups"][g]["intraday"] for d in days
                                    if d["groups"][g]["intraday"] is not None])}
    # 分月 / 环境桶（掉池率中位数分割）
    for key, bucket_fn in (("monthly", lambda d: d["date"][:7]),
                           ("env", lambda d: "high_drop" if d["dropped_share"] >= drop_med else "low_drop")):
        buckets: dict[str, list[dict]] = defaultdict(list)
        for d in days:
            buckets[bucket_fn(d)].append(d)
        rep[key] = {k: {g: _mean([x["groups"][g]["ret_anchor"] for x in v
                                  if x["groups"][g]["ret_anchor"] is not None])
                        for g in GROUPS} | {"n_days": len(v)}
                    for k, v in sorted(buckets.items())}
    # 头尾案例（非 beta 组，逐股）
    flat = [(g, d["date"], r) for d in days for g in GROUPS[:3]
            for r in d["groups"][g]["rows"]]
    flat.sort(key=lambda x: x[2]["ret_anchor"])
    rep["cases"]["worst"] = [{"group": g, "date": dt, "code": r["code"],
                              "ret_anchor": round(r["ret_anchor"], 2)} for g, dt, r in flat[:5]]
    rep["cases"]["best"] = [{"group": g, "date": dt, "code": r["code"],
                             "ret_anchor": round(r["ret_anchor"], 2)} for g, dt, r in flat[-5:]]
    return rep


def print_report(rep: dict) -> None:
    print(f"\n═══ 竞价龙头判据对照（阶段 A，{rep['n_days']} 交易日）═══")
    print(f"{'组':<16}{'股数':<7}{'均值%':<9}{'中位%':<9}{'日胜率':<8}{'股胜率':<8}{'超额%':<9}{'最差日%':<9}{'隔夜%':<9}{'日内%':<8}{'疑似一字':<8}")
    for g in GROUPS:
        s = rep["groups"][g]
        def f(v): return f"{v:+.2f}" if v is not None else "-"
        print(f"{g:<16}{s['n_stocks']:<7}{f(s['mean']):<9}{f(s['median']):<9}"
              f"{(s['win_rate_day'] or 0):<8.2f}{(s['win_rate_stock'] or 0):<8.2f}"
              f"{f(s['excess_vs_beta']):<9}{f(s['worst_day']):<9}"
              f"{f(s['mean_overnight']):<9}{f(s['mean_intraday']):<8}"
              f"{s.get('one_word_n', 0):<8}")
    print(f"\n── 可交易分层（排除开盘封涨停；真 alpha 口径）──")
    print(f"{'组':<16}{'股数':<7}{'锚收益%':<9}{'股胜率':<8}{'超额%':<9}{'隔夜%':<9}{'隔夜胜率':<9}{'日内%':<8}")
    for g in GROUPS:
        t = rep["groups"][g]["tradeable"]
        def f2(v): return f"{v:+.2f}" if v is not None else "-"
        print(f"{g:<16}{t['n_stocks']:<7}{f2(t['mean']):<9}"
              f"{(t['win_rate_stock'] or 0):<8.2f}{f2(t['excess_vs_beta_tradeable']):<9}"
              f"{f2(t.get('mean_overnight')):<9}{(t.get('win_rate_overnight') or 0):<9.2f}"
              f"{f2(t.get('mean_intraday')):<8}")
    print(f"\n── 环境桶（掉池率中位数 {rep.get('env_drop_median', 0):.2f} 分割）──")
    for k, v in rep["env"].items():
        print(f"  {k}({v['n_days']}日): " + " | ".join(
            f"{g}={v[g]:+.2f}" if v[g] is not None else f"{g}=-" for g in GROUPS))
    print("\n── 分月均值（ret_anchor）──")
    for k, v in rep["monthly"].items():
        print(f"  {k}({v['n_days']}日): " + " | ".join(
            f"{g}={v[g]:+.2f}" if v[g] is not None else f"{g}=-" for g in GROUPS))
    print("\n── 最差 5 案例 ──")
    for c in rep["cases"]["worst"]:
        print(f"  {c['date']} {c['code']} [{c['group']}] {c['ret_anchor']:+.2f}%")
    print("── 最好 5 案例 ──")
    for c in rep["cases"]["best"]:
        print(f"  {c['date']} {c['code']} [{c['group']}] {c['ret_anchor']:+.2f}%")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="竞价龙头判据对照实验（阶段 A 日档级）")
    ap.add_argument("--days", type=int, default=None, help="限量最近 N 交易日（调试）")
    ap.add_argument("--out", type=str, default=None, help="JSON 归档路径（默认 data/backups/）")
    ap.add_argument("--from-json", type=str, default=None,
                    help="从已有 JSON 归档重聚合（免 TDX 重拉；报告口径修订用）")
    args = ap.parse_args(argv)
    if args.from_json:
        payload = json.loads(Path(args.from_json).read_text(encoding="utf-8"))
        days = payload["days"]
        dates = sorted(d["date"] for d in days)
        print(f"重聚合 {len(days)} 日（{dates[0]}→{dates[-1]}），源={args.from_json}")
    else:
        archive = load_archive()
        dates = sorted(archive)
        if args.days:
            dates = dates[-args.days:]
        from backend.operations.tdx_daily_bars import fetch_daily_bars
        print(f"归档 {len(archive)} 日，实验 {len(dates)} 日（{dates[0]}→{dates[-1]}）；TDX 只读 outcome…")
        days = simulate(archive, lambda c: fetch_daily_bars(c, offset=120), dates)
    rep = aggregate(days)
    rep["window"] = {"from": dates[0], "to": dates[-1]}
    rep["missing_total"] = sum(d["missingN"] for d in days)
    print_report(rep)
    print(f"\n缺棒跳过合计: {rep['missing_total']}（fail-visible）")
    out = Path(args.out) if args.out else OUT_DIR / f"comparison_stage_a_{dates[0]}_{dates[-1]}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"report": rep, "days": days}, ensure_ascii=False), encoding="utf-8")
    print(f"JSON 归档: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())