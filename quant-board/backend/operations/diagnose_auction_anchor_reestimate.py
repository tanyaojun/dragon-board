# -*- coding: utf-8 -*-
"""结构锚档重估诊断（只读）：vA10 五级结构锚档样本外失准后的重估原料盘整。

零 jev 调用、零写库、零外呼：只读 Mongo find/find_one（打标档 / 试盘冻结档 /
daban 日档 / 韭研板块归属），判档与聚合全部走 auction_leader_ammo 纯函数。
问题背景：样本外 L5 封板 65.0%（名义 78.9%）、L3 封板 6.0%（名义 28%）、
L1>L2≈L3 非单调；三条 09:26 前可观测的分离轴——开盘位置
（是否涨停价开盘）、竞价承接（成交消耗率=竞价成交额÷撮合时涨停委买额；
剩余封单厚度=(撮合时涨停委买额−竞价成交额)÷实际流通）、同板块高开跟风家数；
审计信号=09:20 后队列重建倍数（撮合时÷09:20 后首帧委买额，≥3 封单不稳）。

产出（stdout 报告 + --out JSON 归档）：
1 旧 L5 合理性对拍（旧承接度分桶 / 开盘位）
2 高位区（旧 L4/L5）单轴 + 联合表（炸板率随重建倍数档披露）
3 候选映射 M1/M2（reanchor_level，低位区不动）与 M3（三档合并）分档封板率 +
  单调/带内检查；低位区（旧 L1–L3）探索切分
4 留一日 Brier（vA10 常量锚 / 候选映射 / 基础率）
5 建议刻度表 + 门旗（G-sector / G-high / G-low；G-low 不过 → 三档合并回退）
6 指定案例特征行（未结算档只进本节，不入任何率表）

用法：
    ./.venv/Scripts/python.exe -m backend.operations.diagnose_auction_anchor_reestimate \
        [--start YYYY-MM-DD] [--end YYYY-MM-DD] [--question-set vA10] [--out PATH]
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from backend.analysis.hotlist.auction_leader_ammo import (
    STRUCT_ANCHOR_LEVELS_VA10,
    _finite_num,
    absorb_metrics,
    open_at_limit,
    price_limit_pct,
    reanchor_level,
    sector_follow_count,
)

COLLECTION_LABELS = "hotlist_jev_auction_leader_labels"
COLLECTION_TRIAL_FROZEN = "kpl_auction_trial_frozen"
COLLECTION_DABAN_POOL = "kpl_daban_pool"
DEFAULT_QUESTION_SET = "vA10"
OUT_DIR = Path(__file__).resolve().parents[2] / "data" / "backups" / "auction_anchor_reestimate"
# 案例特征行（未结算档只进本节）：固定名单，不在场则不出
EXAMPLE_DOCS = (("2026-12-17", "002641"), ("2026-12-17", "000546"),
                ("2026-12-18", "603266"), ("2026-12-18", "603758"))
# 名义带（百分点）：级 → (下界, 上界)，L1 上开区间
NOMINAL_BANDS = {5: (65.0, 100.0), 4: (35.0, 65.0), 3: (15.0, 35.0),
                 2: (8.0, 15.0), 1: (0.0, 8.0)}
BAND_TOL_PP = 5.0
HIGH_L5_MIN_PP = 75.0
HIGH_L4_BAND = (35.0, 65.0)
SECTOR_GATE_GAP_PP = 15.0
LEGACY_BUCKETS = ("<5", "5–10", "10–30", "30–100", "≥100", "不可判")
# 参照值（口径略异，仅方向对拍，非同口径复现目标）
REFERENCE_APPROX = {"legacy": {"<5": "8/10", "5–10": "8/13", "10–30": "13/17",
                                    "30–100": "8/15", "≥100": "2/5"},
                         "open": {"涨停价开盘": "23/32", "未到": "16/28"}}


def _db():
    from backend.data.repositories.repository_factory import get_runtime_mongodb_database
    return get_runtime_mongodb_database()


def _code6(doc: dict) -> str:
    return str((doc or {}).get("code") or "")[-6:]


def _doc_key(doc: dict) -> tuple[str, str]:
    return str((doc or {}).get("tradingDate") or ""), _code6(doc)


def _half_limit(code) -> float | None:
    """当日限制一半（百分点）：限制不可判 → None。"""
    p = price_limit_pct(code)
    return p / 2 if p else None


# ── 只读加载 ────────────────────────────────────────────────────────────────

def load_label_docs(db, question_set: str, start: str | None = None,
                    end: str | None = None) -> list[dict]:
    """已结算 ok 档（docKind=leader / status=ok / sampleOrigin=live / 结局非空）。"""
    q: dict = {"docKind": "leader", "status": "ok", "sampleOrigin": "live",
               "questionSetVersion": question_set,
               "outcomeSealedToday": {"$ne": None}}
    if start:
        q.setdefault("tradingDate", {})["$gte"] = start
    if end:
        q.setdefault("tradingDate", {})["$lte"] = end
    return sorted(db[COLLECTION_LABELS].find(q), key=_doc_key)


def load_example_docs(db, question_set: str, pairs=EXAMPLE_DOCS) -> list[dict]:
    """指定案例档（不限结算状态；按日取回后代码后 6 位过滤）。"""
    by_date: dict[str, set[str]] = {}
    for date, code in pairs:
        by_date.setdefault(date, set()).add(str(code)[-6:])
    out: list[dict] = []
    for date, codes in sorted(by_date.items()):
        for d in db[COLLECTION_LABELS].find(
                {"docKind": "leader", "status": "ok", "sampleOrigin": "live",
                 "questionSetVersion": question_set, "tradingDate": date}):
            if _code6(d) in codes:
                out.append(d)
    return sorted(out, key=_doc_key)


def load_frozen_dates(db) -> list[str]:
    """有试盘冻结档的日期全集（升序）——前日板块归属的日轴来源。"""
    return sorted(str(d["_id"]) for d in db[COLLECTION_TRIAL_FROZEN].find({}, {"_id": 1})
                  if d.get("_id"))


def load_trial_days(db, dates) -> dict[str, dict]:
    """试盘冻结档 {date: {code6: row}}；无档/无 rows 的日期不占位。"""
    out: dict[str, dict] = {}
    for date in dates:
        doc = db[COLLECTION_TRIAL_FROZEN].find_one({"_id": date})
        rows = (doc or {}).get("rows")
        if isinstance(rows, dict) and rows:
            out[date] = rows
    return out


def load_broke_sets(db, dates) -> dict[str, set[str] | None]:
    """日内曾炸板集合（zb_items stock_id）；日档缺席或 zb_items 缺 → None。"""
    out: dict[str, set[str] | None] = {}
    for date in dates:
        doc = db[COLLECTION_DABAN_POOL].find_one({"_id": date})
        zb = (doc or {}).get("zb_items")
        out[date] = None if not isinstance(zb, list) else \
            {str(it.get("stock_id") or "")[-6:] for it in zb if isinstance(it, dict)}
    return out


def prev_frozen_map(frozen_dates: list[str], label_dates) -> dict[str, str]:
    """打标日 → 前一冻结日（板块归属的 rows/date 口径）。"""
    out: dict[str, str] = {}
    for d in label_dates:
        prevs = [p for p in frozen_dates if p < d]
        if prevs:
            out[d] = prevs[-1]
    return out


def membership_lists(entry: dict) -> list[str]:
    from backend.services.jev.jiuyan_board import membership_boards
    return membership_boards(entry if isinstance(entry, dict) else {})


def load_boards(db, prev_map: dict[str, str], trial_days: dict[str, dict],
                attribution_fn) -> tuple[dict[str, dict], list[str]]:
    """{打标日: {code6: 板块列表}}——生产 `_trial_peer_payloads` 同一口径：
    归属 rows=打标当日试盘行，date=前一冻结日（仅 labelGroups 取前日，无前日
    回退当日）；membership_boards 多归属并集。归属异常按打标日留痕
    （不静默吞）。"""
    out: dict[str, dict] = {}
    errors: list[str] = []
    for d in sorted(prev_map):
        try:
            attr = attribution_fn(db, trial_days.get(d) or {},
                                  date=prev_map.get(d) or d)
            out[d] = {str(c)[-6:]: membership_lists(v)
                      for c, v in (attr or {}).items()}
        except Exception as exc:  # noqa: BLE001 — 单日归属失败不阻断其余日期
            out[d] = {}
            errors.append(f"{d}: {type(exc).__name__}: {exc}")
    return out, errors


# ── 特征装配（纯函数，假数据可驱动） ────────────────────────────────────────

def open_pcts_of(rows: dict) -> dict[str, float]:
    """{code6: 撮合涨幅%}（行 pct0925；非有限数值不收）。"""
    out: dict[str, float] = {}
    for code, row in (rows or {}).items():
        v = (row or {}).get("pct0925") if isinstance(row, dict) else None
        if isinstance(v, (int, float)) and not isinstance(v, bool) \
                and v == v and abs(v) != float("inf"):
            out[str(code)[-6:]] = float(v)
    return out


def doc_features(doc: dict, row, boards_of: dict | None,
                 open_pcts: dict | None, broke_set: set | None) -> dict:
    """单档特征行（纯函数）：旧锚轴 + 三新轴 + 审计信号 + 候选映射档位。

    row=当日试盘冻结行（缺档 → 新轴全部不可判，旧锚轴仍可判）；
    broke=当日 zb_items 在场才可判（None=日档缺，不伪装未炸板）。
    """
    code = _code6(doc)
    row = row if isinstance(row, dict) else None
    facts = doc.get("structFacts") if isinstance(doc.get("structFacts"), dict) else {}
    am = absorb_metrics(row)
    at_limit, at_src = open_at_limit(code, (row or {}).get("p0925"), doc.get("auctionPct"))
    fc = sector_follow_count(code, boards_of or {}, open_pcts or {}, _half_limit)
    jj_n = _finite_num((row or {}).get("jj_amount"))
    mx_n = _finite_num((row or {}).get("max_amount"))
    broke = None
    if broke_set is not None and code:
        broke = code in broke_set
    kw = dict(high=facts.get("high"), faded=facts.get("faded"),
              in_pool=facts.get("inPool"), t1_active=facts.get("t1Active"),
              open_at_limit=at_limit, absorb_thin=am["absorb_thin"],
              sector_follow_n=fc["follow_n"])
    m1 = reanchor_level(**kw, use_sector=True)
    m2 = reanchor_level(**kw, use_sector=False)
    # M4 = M1 加「封单不稳」封顶（队列重建 ≥3 倍封顶 L4）
    m4 = reanchor_level(**kw, use_sector=True, break_risk=am["break_risk_level"])
    return {"date": str(doc.get("tradingDate") or ""), "code": code,
            "name": doc.get("name"), "board": doc.get("board"),
            "level": doc.get("structAnchorLevel"),
            "outcome": doc.get("outcomeSealedToday"), "broke": broke,
            "auction_pct": _finite_num(doc.get("auctionPct")),
            "high": facts.get("high"), "faded": facts.get("faded"),
            "in_pool": facts.get("inPool"), "t1_active": facts.get("t1Active"),
            "match_pct": _finite_num(facts.get("matchPct")),
            "open_at_limit": at_limit, "open_src": at_src,
            "queue_stale": am["queue_stale"], "consume_pct": am["consume_pct"],
            "residual_queue": am["residual_queue"],
            "residual_float_pct": am["residual_float_pct"],
            "queue_rebuild_x": am["queue_rebuild_x"],
            "absorb_thin": am["absorb_thin"],
            "break_risk_level": am["break_risk_level"],
            "follow_n": fc["follow_n"], "follow": fc["follow"],
            "follow_state": fc["state"],
            "follow_pool": fc["follow_pool"], "follow_ratio": fc["follow_ratio"],
            "legacy_ratio_pct": (jj_n / mx_n * 100)
            if (jj_n is not None and mx_n is not None and mx_n > 0) else None,
            "trial_missing": row is None,
            "m1": m1["level"], "m2": m2["level"],
            "m1_caps": m1["caps"], "m1_demoted": m1["sector_demoted"],
            "m4": m4["level"], "m4_caps": m4["caps"],
            "m4_demoted": m4["sector_demoted"]}


def build_features(docs: list[dict], trial_days: dict[str, dict],
                   boards_by_date: dict[str, dict], broke_sets: dict) -> list[dict]:
    out = []
    for d in docs:
        date = str(d.get("tradingDate") or "")
        rows = trial_days.get(date) or {}
        out.append(doc_features(d, rows.get(_code6(d)),
                                boards_by_date.get(date) or {},
                                open_pcts_of(rows), broke_sets.get(date)))
    return out


# ── 分桶与率表（纯函数） ────────────────────────────────────────────────────

def cell(rows: list[dict]) -> dict:
    """n / 封板数 / 封板率%（已结算行；空桶 n=0、rate=None）。"""
    n = len(rows)
    sealed = sum(1 for r in rows if r["outcome"] is True)
    return {"n": n, "sealed": sealed,
            "rate": round(sealed * 100.0 / n, 1) if n else None}


def broke_cell(rows: list[dict]) -> dict:
    """cell + 炸板率%（zb_items 在场的行；缺档行不计入分母，缺率=None）+
    净封（封板且日内未炸）/ 未封未炸（未封板且未炸）。"""
    c = cell(rows)
    known = [r for r in rows if r["broke"] is not None]
    c["brokeN"] = len(known)
    c["brokeRate"] = round(sum(1 for r in known if r["broke"]) * 100.0 / len(known), 1) \
        if known else None
    c["netSealed"] = sum(1 for r in rows if r["outcome"] is True and r["broke"] is False)
    c["unsealedUnbroke"] = sum(1 for r in rows
                               if r["outcome"] is False and r["broke"] is False)
    return c


def tabulate(rows: list[dict], key_fn, order=None, cell_fn=cell) -> dict[str, dict]:
    """按 key_fn 分桶率表；order 给定时空桶也出（n=0），不给定按键名排序。"""
    groups: dict[str, list[dict]] = {}
    for r in rows:
        groups.setdefault(key_fn(r), []).append(r)
    keys = list(order) if order else sorted(groups)
    return {k: cell_fn(groups.get(k) or []) for k in keys}


def level_cells(rows: list[dict], level_fn) -> dict[int, dict]:
    by: dict[int, list[dict]] = {}
    for r in rows:
        lv = level_fn(r)
        if lv is None:
            continue
        by.setdefault(lv, []).append(r)
    return {lv: cell(by[lv]) for lv in sorted(by)}


def three_band(level) -> str | None:
    """三档合并映射（低位三档合并回退口径）：1–3 → LOW；None 透传。"""
    return {5: "L5", 4: "L4", 3: "LOW", 2: "LOW", 1: "LOW"}.get(level)


def three_band_cells(rows: list[dict], level_key: str) -> dict[str, dict]:
    by: dict[str, list[dict]] = {}
    for r in rows:
        lv = three_band(r[level_key])
        if lv is None:
            continue
        by.setdefault(lv, []).append(r)
    return {k: cell(by.get(k) or []) for k in ("L5", "L4", "LOW")}


def rates_of(cells: dict) -> dict:
    return {lv: c["rate"] for lv, c in cells.items() if c["rate"] is not None}


def monotone_ok(rates: dict) -> bool:
    """升档封板率单调不减（只看在场的级；单级视为单调）。"""
    present = [lv for lv in sorted(rates) if rates.get(lv) is not None]
    return all(rates[a] <= rates[b] + 1e-9 for a, b in zip(present, present[1:]))


def band_ok(level: int, rate_pp) -> bool:
    """名义带内（±5pp 容差）：L5≥65 / L4 35–65 / L3 15–35 / L2 8–15 / L1 <8。"""
    if rate_pp is None:
        return False
    lo, hi = NOMINAL_BANDS[level]
    return rate_pp >= lo - BAND_TOL_PP and rate_pp <= hi + BAND_TOL_PP


def loo_brier(rows: list[dict], level_fn, fixed_rates: dict | None = None) -> dict:
    """留一日 Brier（rows=已结算特征行）：级率按「排除该档所在日」重算；
    fixed_rates 给定（vA10 常量锚）按级取常量率；缺级/无级回落留一日基础率；
    仅一个交易日 → 全样本率（looDay=False）。"""
    if not rows:
        return {"brier": None, "n": 0, "looDay": False}
    dates = sorted({r["date"] for r in rows})
    loo = len(dates) > 1

    def _rates(exclude):
        pool = [r for r in rows if r["date"] != exclude] if loo else rows
        if not pool:
            pool = rows
        overall = sum(1 for r in pool if r["outcome"] is True) / len(pool)
        by_level: dict = {}
        for r in pool:
            lv = level_fn(r)
            if lv is None:
                continue
            by_level.setdefault(lv, []).append(1.0 if r["outcome"] is True else 0.0)
        return {lv: sum(v) / len(v) for lv, v in by_level.items()}, overall

    total = 0.0
    n = 0
    for d in dates:
        rates, overall = _rates(d if loo else None)
        for r in rows:
            if r["date"] != d:
                continue
            lv = level_fn(r)
            p = fixed_rates.get(lv) if fixed_rates is not None else rates.get(lv)
            if p is None:
                p = overall
            y = 1.0 if r["outcome"] is True else 0.0
            total += (p - y) ** 2
            n += 1
    return {"brier": round(total / n, 4) if n else None, "n": n, "looDay": loo}


# ── 分桶键 ──────────────────────────────────────────────────────────────────

def legacy_key(r: dict) -> str:
    """旧承接度分桶（%）：竞价成交额÷峰值委买额（已退役轴，合理性对拍用）。"""
    v = r["legacy_ratio_pct"]
    if v is None:
        return "不可判"
    if v < 5:
        return "<5"
    if v < 10:
        return "5–10"
    if v < 30:
        return "10–30"
    if v < 100:
        return "30–100"
    return "≥100"


def open_pos_key(r: dict) -> str:
    return {True: "涨停价开盘", False: "未到", None: "不可判"}[r["open_at_limit"]]


def thin_key(r: dict) -> str:
    return {True: "薄", False: "厚", None: "不可判"}[r["absorb_thin"]]


def stale_key(r: dict) -> str:
    return {True: "撮合前离池(下界)", False: "观测至撮合", None: "时点不可锚"}[r["queue_stale"]]


def follow_key(r: dict) -> str:
    """跟风分桶（三态拆桶）：可数按家数，无归属/无可数涨幅分别出桶。"""
    if r["follow_state"] == "no_board":
        return "无板块归属(no_board)"
    if r["follow_state"] == "missing":
        return "不可判(missing)"
    n = r["follow_n"]
    if n == 0:
        return "0"
    return "1–2" if n <= 2 else "≥3"


def follow01_key(r: dict) -> str:
    if r["follow_state"] == "no_board":
        return "无板块归属(no_board)"
    if r["follow_state"] == "missing":
        return "不可判(missing)"
    return "0" if r["follow_n"] == 0 else "≥1"


def break_key(r: dict) -> str:
    return {"high": "high", "mid": "mid", "low": "low",
            None: "不可判"}[r["break_risk_level"]]


def joint_key(r: dict) -> str:
    """联合键：开盘位 × 承接厚薄 × 跟风 0/≥1。"""
    return f"{open_pos_key(r)}×承接{thin_key(r)}×跟风{follow01_key(r)}"


def low_pct_key(r: dict) -> str:
    """低位区撮合涨幅分桶（百分点）：≤2 / 2–3.5 / 3.5–半限内 / 半限以上。"""
    v = r["match_pct"] if r["match_pct"] is not None else r["auction_pct"]
    half = _half_limit(r["code"])
    if v is None or half is None:
        return "不可判"
    if v <= 2:
        return "≤2"
    if v <= 3.5:
        return "2–3.5"
    return "3.5–半限内" if v < half else "半限以上"


def pool_key(r: dict) -> str:
    return {True: "榜内", False: "榜外", None: "不可判"}[r["in_pool"]]


def t1_key(r: dict) -> str:
    v = r["t1_active"]
    return str(v) if isinstance(v, int) and not isinstance(v, bool) else "不可判"


# ── 门旗 ────────────────────────────────────────────────────────────────────

def sector_gate(rows_l5: list[dict]) -> dict:
    """G-sector：旧 L5 内同板跟风 0 只 vs ≥1 只封板率差 ≥15pp 且 0 只更低；
    perDay=逐日稳健性行（每交易日 0只:a/b ≥1只:c/d，a/c=封板数、b/d=只数）。"""
    c0 = cell([r for r in rows_l5 if r["follow_n"] == 0])
    c1 = cell([r for r in rows_l5 if r["follow_n"] is not None and r["follow_n"] >= 1])
    gap = None if (c0["rate"] is None or c1["rate"] is None) \
        else round(c1["rate"] - c0["rate"], 1)
    per_day: list[str] = []
    for d in sorted({r["date"] for r in rows_l5}):
        day = [r for r in rows_l5 if r["date"] == d]
        f0 = [r for r in day if r["follow_n"] == 0]
        f1 = [r for r in day if r["follow_n"] is not None and r["follow_n"] >= 1]
        per_day.append(f"{d} 0只:{sum(1 for r in f0 if r['outcome'] is True)}/{len(f0)}"
                       f" ≥1只:{sum(1 for r in f1 if r['outcome'] is True)}/{len(f1)}")
    return {"pass": gap is not None and gap >= SECTOR_GATE_GAP_PP,
            "gapPp": gap, "follow0": c0, "followGe1": c1, "perDay": per_day}


def high_gate(rates: dict) -> dict:
    """G-high：L1→L5 单调；L5 ≥75%；L4 在 35–65%。"""
    l5 = rates.get(5)
    l4 = rates.get(4)
    checks = {"monotone": monotone_ok(rates),
              "L5ge75": l5 is not None and l5 >= HIGH_L5_MIN_PP,
              "L4inBand": l4 is not None and HIGH_L4_BAND[0] <= l4 <= HIGH_L4_BAND[1]}
    return {"pass": all(checks.values()), "checks": checks, "L5": l5, "L4": l4}


def low_gate(rates: dict) -> dict:
    """G-low：五带各自名义带 ±5pp 内且单调（缺级不可判 → FAIL）。"""
    flags = {f"L{lv}": band_ok(lv, rates.get(lv)) for lv in (1, 2, 3, 4, 5)}
    flags["monotone"] = monotone_ok(rates)
    return {"pass": all(flags.values()), "flags": flags}


def candidate_block(rows: list[dict], level_key: str) -> dict:
    cells = level_cells(rows, lambda r: r[level_key])
    rates = rates_of(cells)
    return {"cells": cells, "rates": rates, "monotone": monotone_ok(rates),
            "bands": {lv: band_ok(lv, rates.get(lv)) for lv in cells},
            "noLevel": sum(1 for r in rows if r[level_key] is None)}


def proposed_levels(rows: list[dict], level_key: str) -> dict:
    """建议 STRUCT_ANCHOR_LEVELS 刻度（率=小数三位，随版本重估更新的常量形状）。"""
    cells = level_cells(rows, lambda r: r[level_key])
    out = {}
    for lv in (5, 4, 3, 2, 1):
        c = cells.get(lv) or {"n": 0, "sealed": 0, "rate": None}
        meta = STRUCT_ANCHOR_LEVELS_VA10[lv]
        out[str(lv)] = {"label": meta["label"], "name": meta["name"],
                        "bandKey": meta["bandKey"], "n": c["n"], "sealed": c["sealed"],
                        "rate": round(c["rate"] / 100, 3) if c["rate"] is not None else None}
    return out


# ── 报告 ────────────────────────────────────────────────────────────────────

def _fmt_cell(c: dict) -> str:
    if not c["n"]:
        return "n=0"
    return f"n={c['n']} 封板={c['sealed']} {c['rate']:.1f}%"


def _pp(v) -> str:
    return "不可判" if v is None else f"{v:.1f}"


def _x(v) -> str:
    return "不可判" if v is None else f"{v:.2f}"


def _yn(v) -> str:
    return {True: "是", False: "否", None: "不可判"}[v]


def print_report(rep: dict) -> None:
    print(f"\n═══ 结构锚档重估诊断（{rep['questionSet']}，已结算 {rep['nSettled']}/"
          f"{rep['nDocs']}，{rep['window']['dataStart'] or '…'}~"
          f"{rep['window']['dataEnd'] or '…'}）═══")
    print(f"试盘行缺档 {rep['nTrialMissing']}；旧锚无档（已结算）{rep['nNoLevel']}；"
          f"归属失败日 {len(rep['attributionErrors'])}"
          + (f"：{'；'.join(rep['attributionErrors'])}" if rep["attributionErrors"] else ""))

    s = rep["sanity"]
    print("\n── 1 旧 L5 合理性对拍（旧承接度=竞价成交额÷峰值委买额，已退役轴；"
          "开盘位=新轴）──")
    for k, approx in REFERENCE_APPROX["legacy"].items():
        print(f"  承接度{k:<8}{_fmt_cell(s['legacy'][k]):<28}参照(口径略异)≈{approx}")
    for k, approx in REFERENCE_APPROX["open"].items():
        print(f"  {k:<12}{_fmt_cell(s['open'][k]):<28}参照(口径略异)≈{approx}")
    print(f"  不可判(开盘位){_fmt_cell(s['open']['不可判'])}")

    h = rep["highRegion"]
    print("\n── 2 高位区（旧 L4/L5）单轴表 ──")
    print("  [开盘位]")
    for k, c in h["open"].items():
        print(f"    {k:<12}{_fmt_cell(c)}")
    print("  [承接厚薄 × 队列时点]")
    for stale_label, sub in h["thinByStale"].items():
        body = "  ".join(f"{k}={_fmt_cell(c)}" for k, c in sub.items())
        print(f"    {stale_label}：{body}")
    print("  [同板跟风]")
    for k, c in h["follow"].items():
        print(f"    跟风{k:<8}{_fmt_cell(c)}")
    print("  [队列重建倍数（含炸板率）]")
    for k, c in h["breakRisk"].items():
        broke = f" 炸板率={_pp(c.get('brokeRate'))}%" if c.get("brokeRate") is not None \
            else " 炸板率=不可判"
        print(f"    {k:<8}{_fmt_cell(c)}{broke}"
              f" 净封={c.get('netSealed')} 未封未炸={c.get('unsealedUnbroke')}")
    print("  [旧承接度]")
    for k in LEGACY_BUCKETS:
        print(f"    {k:<8}{_fmt_cell(h['legacy'][k])}")
    print("  [联合：开盘位 × 承接 × 跟风0/≥1]（n>0 组合按 n 降序）")
    for k, c in sorted(h["joint"].items(), key=lambda kv: (-kv[1]["n"], kv[0])):
        if c["n"]:
            print(f"    {k}：{_fmt_cell(c)}")

    cd = rep["candidates"]
    for name, title in (("M1", "M1 = reanchor（板块轴开，低位区不动）"),
                        ("M2", "M2 = reanchor（板块轴关，低位区不动）"),
                        ("M4", "M4 = M1 + 封单不稳封顶（队列重建 ≥3 倍封顶 L4）")):
        b = cd[name]
        print(f"\n── 3{name} {title} ──")
        for lv in sorted(b["cells"], reverse=True):
            print(f"  L{lv}  {_fmt_cell(b['cells'][lv])}  带内={b['bands'].get(lv)}")
        print(f"  无档（轴不可判）：{b['noLevel']}"
              f"  单调={'PASS' if b['monotone'] else 'FAIL'}"
              f"  全带内={'PASS' if all(b['bands'].values()) else 'FAIL'}")
        cells = cd[f"{name}Three"]
        body = "  ".join(f"{k}={_fmt_cell(c)}" for k, c in cells.items())
        print(f"  {name} 三档合并（M3）：{body}")

    low = rep["lowCuts"]
    print("\n── 3 低位区探索切分（旧 L1–L3，找 15–35% 子群 n≥30）──")
    for title, tbl in (("撮合涨幅桶", low["pct"]), ("在池", low["pool"]),
                       ("跟风0/≥1", low["follow"]), ("承接厚薄", low["thin"]),
                       ("昨日活跃", low["t1"])):
        body = "  ".join(f"{k}={_fmt_cell(c)}" for k, c in tbl.items())
        print(f"  [{title}] {body}")

    br = rep["brier"]
    print("\n── 4 留一日 Brier（越低越好）──")
    for k in ("anchor_vA10", "M1", "M2", "M4", "M1_three_band", "M2_three_band",
              "M4_three_band", "baseRate"):
        v = br[k]
        loo = "留一日" if v["looDay"] else "单日全样本"
        print(f"  {k:<16}brier={v['brier']}  n={v['n']}  {loo}")

    g = rep["gates"]
    print("\n── 5 门旗 ──")
    v = g["G_sector_oldL5"]
    print(f"  G_sector_oldL5：{'PASS' if v['pass'] else 'FAIL'}"
          f"（跟风0 [{_fmt_cell(v['follow0'])}] vs ≥1 [{_fmt_cell(v['followGe1'])}]，"
          f"差 {v['gapPp']}pp，门槛 ≥{SECTOR_GATE_GAP_PP:g}pp 且 0 只更低）")
    for line in v.get("perDay") or []:
        print(f"    逐日 {line}")
    for name in ("G_high_M1", "G_high_M2", "G_high_M4",
                 "G_low_M1", "G_low_M2", "G_low_M4"):
        v = g[name]
        detail = v.get("checks") or v.get("flags") or {}
        flag_txt = "  ".join(f"{k}={'PASS' if val else 'FAIL'}" for k, val in detail.items())
        print(f"  {name}：{'PASS' if v['pass'] else 'FAIL'}（{flag_txt}）")
    if g["threeBandFallbackApplies"]:
        print("  G-low 未过 → 三档合并回退生效；建议带键：L5=vhigh_ge65 / "
              "L4=high_35_65 / LOW=low_lt15（旧 L1–L3 合并；合并档观察率见上 M3 行）")
    else:
        print("  G-low 通过 → 五带保留；带键沿用 vlow_lt8/low_8_15/mid_15_35/"
              "high_35_65/vhigh_ge65")

    print("\n── 5 建议刻度表（率=小数三位，供选型对照）──")
    for name in ("M1", "M2", "M4"):
        print(f"  [{name}]")
        for lv in ("5", "4", "3", "2", "1"):
            t = rep["proposed"][name][lv]
            print(f"    {t['label']} {t['name']}（{t['bandKey']}）："
                  f"n={t['n']} sealed={t['sealed']} rate={t['rate']}")

    print("\n── 6 案例特征行（未结算只进本节）──")
    for f in rep["examples"]:
        outcome = ("已结算·封板" if f["outcome"] is True
                   else "已结算·未封板" if f["outcome"] is False else "未结算")
        print(f"  {f['date']} {f['code']} {f.get('name') or '?'}"
              f"［{f.get('board') or '板归属缺'}］{outcome} 旧档L{f['level']}"
              f" 开盘位={open_pos_key(f)}({f['open_src']})"
              f" 消耗={_pp(f['consume_pct'])}% 残余流通={_pp(f['residual_float_pct'])}%"
              f" 重建={_x(f['queue_rebuild_x'])}x({stale_key(f)})"
              f" 跟风={f['follow_n'] if f['follow_n'] is not None else '不可判'}"
              f" 薄={_yn(f['absorb_thin'])} 风险={f['break_risk_level'] or '不可判'}"
              f" 炸板={_yn(f['broke'])} 旧承接度={_pp(f['legacy_ratio_pct'])}%"
              f" M1=L{f['m1']} M2=L{f['m2']} M4=L{f['m4']}"
              + (f" caps={f['m4_caps']}" if f["m4_caps"] else ""))
    if not rep["examples"]:
        print("  （指定案例均不在场）")


def assemble_report(features: list[dict], examples: list[dict], *,
                    question_set: str, start: str | None, end: str | None,
                    attr_errors: list[str] | None = None) -> dict:
    """聚合（纯函数）：全部率表只吃已结算特征行；未结算只进案例节。"""
    settled = [r for r in features if r["outcome"] is not None]
    l5 = [r for r in settled if r["level"] == 5]
    high = [r for r in settled if r["level"] in (4, 5)]
    low = [r for r in settled if r["level"] in (1, 2, 3)]
    anchor_fixed = {lv: meta["rate"] for lv, meta in STRUCT_ANCHOR_LEVELS_VA10.items()}
    cands = {"M1": candidate_block(settled, "m1"),
             "M2": candidate_block(settled, "m2"),
             "M4": candidate_block(settled, "m4"),
             "M1Three": three_band_cells(settled, "m1"),
             "M2Three": three_band_cells(settled, "m2"),
             "M4Three": three_band_cells(settled, "m4")}
    gates = {
        "G_sector_oldL5": sector_gate(l5),
        "G_high_M1": high_gate(cands["M1"]["rates"]),
        "G_high_M2": high_gate(cands["M2"]["rates"]),
        "G_high_M4": high_gate(cands["M4"]["rates"]),
        "G_low_M1": low_gate(cands["M1"]["rates"]),
        "G_low_M2": low_gate(cands["M2"]["rates"]),
        "G_low_M4": low_gate(cands["M4"]["rates"]),
    }
    gates["threeBandFallbackApplies"] = \
        not gates["G_low_M1"]["pass"] or not gates["G_low_M2"]["pass"] \
        or not gates["G_low_M4"]["pass"]
    return {
        "questionSet": question_set,
        "window": {"start": start, "end": end,
                   "dataStart": min((r["date"] for r in features), default=None),
                   "dataEnd": max((r["date"] for r in features), default=None)},
        "nDocs": len(features), "nSettled": len(settled),
        "nTrialMissing": sum(1 for r in features if r["trial_missing"]),
        "nNoLevel": sum(1 for r in settled if r["level"] is None),
        "dates": sorted({r["date"] for r in features}),
        "attributionErrors": list(attr_errors or []),
        "sanity": {"legacy": tabulate(l5, legacy_key, order=LEGACY_BUCKETS),
                   "open": tabulate(l5, open_pos_key,
                                    order=("涨停价开盘", "未到", "不可判"))},
        "highRegion": {
            "open": tabulate(high, open_pos_key, order=("涨停价开盘", "未到", "不可判")),
            "thinByStale": {sl: tabulate([r for r in high if stale_key(r) == sl],
                                         thin_key, order=("薄", "厚", "不可判"))
                            for sl in ("观测至撮合", "撮合前离池(下界)", "时点不可锚")},
            "follow": tabulate(high, follow_key,
                               order=("0", "1–2", "≥3", "无板块归属(no_board)",
                                      "不可判(missing)")),
            "breakRisk": tabulate(high, break_key, order=("low", "mid", "high", "不可判"),
                                  cell_fn=broke_cell),
            "legacy": tabulate(high, legacy_key, order=LEGACY_BUCKETS),
            "joint": tabulate(high, joint_key)},
        "candidates": cands,
        "lowCuts": {"pct": tabulate(low, low_pct_key,
                                    order=("≤2", "2–3.5", "3.5–半限内", "半限以上",
                                           "不可判")),
                    "pool": tabulate(low, pool_key, order=("榜内", "榜外", "不可判")),
                    "follow": tabulate(low, follow01_key,
                                       order=("0", "≥1", "无板块归属(no_board)",
                                              "不可判(missing)")),
                    "thin": tabulate(low, thin_key, order=("薄", "厚", "不可判")),
                    "t1": tabulate(low, t1_key,
                                   order=("0", "1", "2", "3", "4", "不可判"))},
        "brier": {
            "anchor_vA10": loo_brier(settled, lambda r: r["level"],
                                     fixed_rates=anchor_fixed),
            "M1": loo_brier(settled, lambda r: r["m1"]),
            "M2": loo_brier(settled, lambda r: r["m2"]),
            "M1_three_band": loo_brier(settled, lambda r: three_band(r["m1"])),
            "M2_three_band": loo_brier(settled, lambda r: three_band(r["m2"])),
            "M4": loo_brier(settled, lambda r: r["m4"]),
            "M4_three_band": loo_brier(settled, lambda r: three_band(r["m4"])),
            "baseRate": loo_brier(settled, lambda r: None)},
        "gates": gates,
        "proposed": {"M1": proposed_levels(settled, "m1"),
                     "M2": proposed_levels(settled, "m2"),
                     "M4": proposed_levels(settled, "m4")},
        "examples": examples,
        "docs": features,
    }


def run_diagnosis(db, *, question_set: str = DEFAULT_QUESTION_SET,
                  start: str | None = None, end: str | None = None,
                  attribution_fn=None) -> dict:
    """只读诊断主链：加载 → 特征装配 → 聚合 → 报告 dict（stdout 打印另走 print_report）。
    原料日轴 = 已结算打标日 ∪ 案例日（未结算的案例日同样装配试盘行/归属/炸板集合）。"""
    if attribution_fn is None:
        from backend.services.jev.jiuyan_board import board_attribution
        attribution_fn = board_attribution
    docs = load_label_docs(db, question_set, start, end)
    example_docs = load_example_docs(db, question_set)
    dates = sorted({str(d.get("tradingDate") or "") for d in docs}
                   | {str(d.get("tradingDate") or "") for d in example_docs})
    frozen_dates = load_frozen_dates(db)
    trial_days = load_trial_days(db, dates)
    broke_sets = load_broke_sets(db, dates)
    prev_map = prev_frozen_map(frozen_dates, dates)
    boards_by_date, attr_errors = load_boards(db, prev_map, trial_days, attribution_fn)
    features = build_features(docs, trial_days, boards_by_date, broke_sets)
    examples = build_features(example_docs, trial_days, boards_by_date, broke_sets)
    return assemble_report(features, examples, question_set=question_set,
                           start=start, end=end, attr_errors=attr_errors)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="结构锚档重估诊断（只读，零 jev 零写库）")
    ap.add_argument("--start", default=None, help="打标日起（含，YYYY-MM-DD）")
    ap.add_argument("--end", default=None, help="打标日止（含，YYYY-MM-DD）")
    ap.add_argument("--question-set", default=DEFAULT_QUESTION_SET,
                    help=f"题集代际（默认 {DEFAULT_QUESTION_SET}）")
    ap.add_argument("--out", default=None, help="JSON 归档路径（默认 data/backups/ 下）")
    args = ap.parse_args(argv)
    db = _db()
    rep = run_diagnosis(db, question_set=args.question_set,
                        start=args.start, end=args.end)
    if not rep["nDocs"]:
        print("无已结算档（检查题集代际与日期窗）")
        return 1
    print_report(rep)
    if args.out:
        out = Path(args.out)
    else:
        out = OUT_DIR / (f"anchor_reestimate_{rep['window']['dataStart']}_"
                         f"{rep['window']['dataEnd']}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(rep, ensure_ascii=False, default=str), encoding="utf-8")
    print(f"\nJSON 归档: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
