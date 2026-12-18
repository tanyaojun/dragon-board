# -*- coding: utf-8 -*-
"""竞价龙头 pilot 离线评估 + 当日结局回填（**零 jev 调用**，只读库 + 写 outcome 字段）。

结局口径（预登记 auction-leader-vA1 §5）：`outcomeSealedToday` = 当日 daban pool
日档封板成员（单一事实源 `load_day(lane="pool")`）；THS `sealed_and_info` 交叉披露
`outcomeCross`（两源矛盾不仲裁，留痕）；pool 缺 → THS 兜底（outcomeSource=ths）；
双缺 → None 待结算（fail-visible，不计入率）。

档位代表概率（单一事实源，按题集代际取表）：现行代（QUESTION_SET_VERSION_
AUCTION_LEADER）取 `STRUCT_ANCHOR_LEVELS` 同档 bandKey 费率；vA10 取冻结表
`STRUCT_ANCHOR_LEVELS_VA10`——同名档键（high_35_65/vhigh_ge65）跨代际费率
不同，禁止混用一张表；更早代际四档沿用旧中点常量（跨代不可比，只供旧档回算）。
代际缺省/未知回落旧四档表：未知档键总权重 0 → 代表概率 None（不计入 Brier，
不抛异常）。锚档 level→bandKey 映射同样按代际取表（vA10 的 L3=mid_15_35，
不与现行代 low_lt15 混用）。

三基线同口径对比（只用同时有 `auctionSealProbabilities` 与已结局的档）：
model = 概率加权代表概率；anchor = 锚档代表概率（无锚档的档回落 baseRate）；
baseRate = 留一日封板率（该档所在交易日之外全部已结局档的封板率；只有一个交易日
→ 全样本率，输出标 `looDay: false`）。

验收（≥20 交易日后）：分档真实封板率差 ≥15pp 且 Brier 优于基础率锚；单日只作观察。

用法：
  ./.venv/Scripts/python.exe scripts/auction_leader_pilot_eval.py --date 2026-11-13
  ./.venv/Scripts/python.exe scripts/auction_leader_pilot_eval.py --date 2026-11-13 --write-outcome
  ./.venv/Scripts/python.exe scripts/auction_leader_pilot_eval.py --start 2026-11-13 --end 2026-12-05 --question-set vA11
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.analysis.hotlist.auction_leader_ammo import (  # noqa: E402
    QUESTION_SET_VERSION_AUCTION_LEADER,
    STRUCT_ANCHOR_LEVELS,
    STRUCT_ANCHOR_LEVELS_VA10)
from backend.operations.auction_leader_label import (  # noqa: E402
    COLLECTION, auction_seal_base_rate)
from backend.operations.auction_selection_sources import (  # noqa: E402
    badge_map, primary_source)
from backend.operations.auction_leader_settle import write_outcome  # noqa: E402

# 历史代际四档旧中点常量（vA10 之前旧档档键；跨代不可比，只供旧档回算）
LEGACY_MIDPOINTS = {"high_ge65": 0.75, "mid_45_65": 0.55, "low_25_45": 0.35,
                    "verylow_lt25": 0.125}
ACCEPTANCE_GAP_PP = 15.0
ACCEPTANCE_MIN_TRADING_DAYS = 20


def _midpoints_for(question_set: str | None) -> dict:
    """档位代表概率按题集代际取表（同名档键跨代际费率不同，禁止混用一张表）：
    现行代 → STRUCT_ANCHOR_LEVELS；vA10 → 冻结表 STRUCT_ANCHOR_LEVELS_VA10；
    更早代际/缺省/未知 → 旧四档旧中点常量。未知档键（如未来代际新键落在旧表）
    总权重 0 → _model_p 返回 None 不计入 Brier（不抛异常、可解释）。"""
    if question_set == QUESTION_SET_VERSION_AUCTION_LEADER:
        return {meta["bandKey"]: meta["rate"] for meta in STRUCT_ANCHOR_LEVELS.values()}
    if question_set == "vA10":
        return {meta["bandKey"]: meta["rate"]
                for meta in STRUCT_ANCHOR_LEVELS_VA10.values()}
    return dict(LEGACY_MIDPOINTS)


def _anchor_band(level: object, question_set: str | None) -> str | None:
    """锚档 level→bandKey 按代际取表（vA10 的 L3=mid_15_35，不与现行代
    low_lt15 混用）；无锚档表的代际（structAnchorLevel 未启用的旧档）或
    非法 level → None（anchor 基线回落 baseRate，不抛异常）。"""
    table = {QUESTION_SET_VERSION_AUCTION_LEADER: STRUCT_ANCHOR_LEVELS,
             "vA10": STRUCT_ANCHOR_LEVELS_VA10}.get(question_set)
    meta = (table or {}).get(level) if (table and isinstance(level, int)) else None
    return meta["bandKey"] if meta else None


def _db():
    from backend.data.repositories.repository_factory import get_runtime_mongodb_database
    return get_runtime_mongodb_database()


def _model_p(probs: dict, question_set: str | None = None) -> float | None:
    """概率加权代表概率（按档代际表）；分布未覆盖该代任何已知档（全 0/全缺）
    → None（不计入 Brier）。"""
    mid = _midpoints_for(question_set)
    total = sum(float(probs.get(k) or 0) for k in mid)
    if total <= 0.0001:
        return None
    return sum(float(probs.get(k) or 0) * v for k, v in mid.items()) / total


def _baseline_compare(docs: list[dict]) -> dict:
    """三基线同口径 Brier（只用同时有 auctionSealProbabilities 与已结局的档）。

    baseRate = 留一日：被评档所在交易日之外全部已结局档的封板率；只有一个交易日
    → 全样本率（looDay=False）。anchor = 锚档代表概率（按档代际取锚档表同档率），
    无锚档的档回落 baseRate。"""
    scored = [d for d in docs
              if d.get("auctionSealProbabilities")
              and d.get("outcomeSealedToday") is not None]
    dates = {str(d.get("tradingDate")) for d in scored}
    loo = len(dates) > 1

    def _day_rate(target: str) -> float:
        pool = [d for d in scored if str(d.get("tradingDate")) != target] \
            if loo else scored
        if not pool:
            pool = scored
        return sum(1 for d in pool if d.get("outcomeSealedToday")) / len(pool)

    model_sum = model_n = 0
    anchor_sum = anchor_n = 0
    base_sum = base_n = 0
    for d in scored:
        qs = str(d.get("questionSetVersion") or "") or None
        y = 1.0 if d.get("outcomeSealedToday") else 0.0
        p = _model_p(d.get("auctionSealProbabilities") or {}, qs)
        if p is not None:
            model_sum += (p - y) ** 2
            model_n += 1
        base = _day_rate(str(d.get("tradingDate")))
        base_sum += (base - y) ** 2
        base_n += 1
        band = _anchor_band(d.get("structAnchorLevel"), qs)
        pa = _midpoints_for(qs).get(band) if band else None
        if pa is None:
            pa = base   # 无锚档的档回落 baseRate
        anchor_sum += (pa - y) ** 2
        anchor_n += 1

    def _out(s: float, k: int) -> dict:
        return {"brier": round(s / k, 4), "n": k} if k else {"brier": None, "n": 0}

    return {"model": _out(model_sum, model_n), "anchor": _out(anchor_sum, anchor_n),
            "baseRate": _out(base_sum, base_n), "looDay": loo}


def _rate_bucket(groups: dict) -> dict:
    """分桶统计（n / 封板数 / 封板率；风格对齐 anchorBuckets）。"""
    return {k: {"n": len(v), "sealedN": sum(1 for s in v if s),
                "sealedRate": round(sum(v) * 100.0 / len(v), 1)}
            for k, v in groups.items() if v}


def _new_axis_buckets(docs: list[dict]) -> dict:
    """新轴分桶（开盘位/承接厚薄/同板块跟风/炸板风险/封顶轴/板块降档/板块宽度/
    距限制距离/涨停价开盘×板内资金）：只统计带 structFacts.openAtLimit 等新键的
    档，旧档（无该键）自然跳过。breadth* 与 nearLimitDist/limitOpenStrongGe3 为
    预登记遗留候选的监控桶（详见 vA11 预登记遗留节）。"""
    def _ib(v) -> bool:
        return isinstance(v, int) and not isinstance(v, bool)

    def _nf(v):
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    axis: dict[str, dict] = {k: {} for k in
                             ("openAtLimit", "absorbThin", "sectorFollow",
                              "breakRiskLevel", "caps", "sectorDemoted",
                              "breadthPoolN", "breadthNearN", "breadthStrongN",
                              "breadthAmtRank", "nearLimitDist",
                              "limitOpenStrongGe3", "matchedBand")}
    for d in docs:
        fa = d.get("structFacts")
        if not isinstance(fa, dict) or "openAtLimit" not in fa:
            continue
        y = bool(d.get("outcomeSealedToday"))
        oal = fa.get("openAtLimit")
        axis["openAtLimit"].setdefault(
            "at_limit" if oal is True else "below_limit" if oal is False
            else "unknown", []).append(y)
        thin = fa.get("absorbThin")
        axis["absorbThin"].setdefault(
            "thin" if thin is True else "thick" if thin is False
            else "unknown", []).append(y)
        fs, fn = fa.get("sectorFollowState"), fa.get("sectorFollowN")
        if fs == "no_board":
            sfk = "no_board"
        elif fs == "counted" and isinstance(fn, int) and not isinstance(fn, bool):
            sfk = "0" if fn <= 0 else ("1_2" if fn <= 2
                                       else "3_5" if fn <= 5 else "6_plus")
        else:
            sfk = "unknown"
        axis["sectorFollow"].setdefault(sfk, []).append(y)
        br = fa.get("breakRiskLevel")
        axis["breakRiskLevel"].setdefault(
            br if br in ("low", "mid", "high") else "unknown", []).append(y)
        caps = fa.get("caps")
        cap_list = caps if isinstance(caps, list) else []
        for cap in ("below_limit", "absorb_thin", "queue_rebuilt"):
            if cap in cap_list:
                axis["caps"].setdefault(cap, []).append(y)
        if not cap_list:
            axis["caps"].setdefault("none", []).append(y)
        dem = fa.get("sectorDemoted")
        axis["sectorDemoted"].setdefault(
            "true" if dem is True else "false" if dem is False else "unknown",
            []).append(y)
        sbd = fa.get("sectorBreadth")
        sbd = sbd if isinstance(sbd, dict) else {}
        pn = sbd.get("poolN")
        if _ib(pn):
            axis["breadthPoolN"].setdefault(
                "1_5" if pn <= 5 else "6_15" if pn <= 15
                else "16_30" if pn <= 30 else "31_plus", []).append(y)
        else:
            axis["breadthPoolN"].setdefault("unknown", []).append(y)
        nn = sbd.get("nearN")
        if _ib(nn):
            axis["breadthNearN"].setdefault(
                "0" if nn <= 0 else "1_2" if nn <= 2 else "3_plus", []).append(y)
        else:
            axis["breadthNearN"].setdefault("unknown", []).append(y)
        sn2 = sbd.get("strongN")
        if _ib(sn2):
            axis["breadthStrongN"].setdefault(
                "0" if sn2 <= 0 else "1_2" if sn2 <= 2
                else "3_5" if sn2 <= 5 else "6_plus", []).append(y)
        else:
            axis["breadthStrongN"].setdefault("unknown", []).append(y)
        ar = sbd.get("amtRank")
        if _ib(ar) and _ib(pn) and pn >= 4:
            axis["breadthAmtRank"].setdefault(
                "top1" if ar == 1 else "top_quarter" if ar <= pn / 4 else "other",
                []).append(y)
        else:
            axis["breadthAmtRank"].setdefault("unknown", []).append(y)
        # 遗留候选①：未到涨停价开盘且距限制 ≤1.5pp；候选③：涨停价开盘且板内
        # 峰值额达标家数 ≥3
        lim, mpc = fa.get("limitPct"), fa.get("matchPct")
        dist = (lim - mpc) if (isinstance(lim, (int, float))
                               and not isinstance(lim, bool)
                               and isinstance(mpc, (int, float))
                               and not isinstance(mpc, bool)) else None
        if oal is False:
            axis["nearLimitDist"].setdefault(
                "le1p5" if dist is not None and dist <= 1.5
                else "gt1p5" if dist is not None else "unknown", []).append(y)
        else:
            axis["nearLimitDist"].setdefault("na", []).append(y)
        if oal is True:
            axis["limitOpenStrongGe3"].setdefault(
                "ge3" if _ib(sn2) and sn2 >= 3
                else "lt3" if _ib(sn2) else "unknown", []).append(y)
        else:
            axis["limitOpenStrongGe3"].setdefault("na", []).append(y)
        # 低位区撮合涨幅带（预登记四档候选「3.5%~半限」的监控桶；区域由
        # matchPct/limitPct 派生，不依赖 structFacts.high 是否落库）
        if oal is not None:
            if _nf(lim) is None or _nf(mpc) is None:
                mbk = "unknown"
            elif mpc >= lim / 2:
                mbk = "high_region"
            else:
                mbk = "lt3p5" if mpc < 3.5 else "3p5_to_half"
            axis["matchedBand"].setdefault(mbk, []).append(y)
    return {k: _rate_bucket(v) for k, v in axis.items()}


def _metrics(docs: list[dict]) -> dict:
    """单代际指标：分档封板率 + Brier + 档位审计计数 + 新轴分桶 + 三基线
    （degraded 已在外层剔除）。"""
    buckets: dict[str, list] = {}
    anchor_buckets: dict[int, list] = {}
    gap_stats: dict[str, int] = {}
    brier_sum = brier_n = 0
    prohibition_n = unsupported_move_n = shape_rule_mismatch_n = 0
    for d in docs:
        choice = d.get("auctionSealToday") or "insufficient"
        buckets.setdefault(choice, []).append(bool(d.get("outcomeSealedToday")))
        p = _model_p(d.get("auctionSealProbabilities") or {},
                     str(d.get("questionSetVersion") or "") or None)
        if p is not None:
            y = 1.0 if d.get("outcomeSealedToday") else 0.0
            brier_sum += (p - y) ** 2
            brier_n += 1
        level = d.get("structAnchorLevel")
        if isinstance(level, int) and 1 <= level <= 5:
            anchor_buckets.setdefault(level, []).append(bool(d.get("outcomeSealedToday")))
        gap = d.get("sealAnchorGap")
        gk = "None" if gap is None else ("0" if gap == 0 else f"{gap:+d}")
        gap_stats[gk] = gap_stats.get(gk, 0) + 1
        if d.get("sealAnchorProhibition") is True:
            prohibition_n += 1
        if isinstance(gap, int) and gap != 0 and d.get("sealMoveSupported") is False:
            unsupported_move_n += 1
        if d.get("shapeRuleMismatch") is True:
            shape_rule_mismatch_n += 1
    rates = {k: {"n": len(v), "sealedRate": round(sum(v) * 100.0 / len(v), 1)}
             for k, v in buckets.items() if v}
    anchor_rates = {f"L{k}": {"n": len(v), "sealedRate": round(sum(v) * 100.0 / len(v), 1)}
                    for k, v in sorted(anchor_buckets.items()) if v}
    return {"settledDocs": len(docs), "buckets": rates,
            "anchorBuckets": anchor_rates, "gapStats": gap_stats,
            "prohibitionN": prohibition_n, "unsupportedMoveN": unsupported_move_n,
            "shapeRuleMismatchN": shape_rule_mismatch_n,
            "newAxisBuckets": _new_axis_buckets(docs),
            "brier": round(brier_sum / brier_n, 4) if brier_n else None,
            "baselines": _baseline_compare(docs)}


def _settled_docs(db, query: dict, question_set: str | None) -> tuple[list, int]:
    """已结局 ok 档 + degraded 计数（degraded 不得混进模型指标，题材链同款口径）。"""
    all_docs = list(db[COLLECTION].find({**query, "docKind": "leader"}))
    degraded_n = sum(1 for d in all_docs if d.get("status") == "degraded")
    docs = [d for d in all_docs
            if d.get("outcomeSealedToday") is not None
            and d.get("status") in (None, "ok")]
    if question_set:
        docs = [d for d in docs
                if str(d.get("questionSetVersion") or "") == question_set]
    return docs, degraded_n


def _group_by_generation(docs: list[dict]) -> dict[str, list]:
    gens: dict[str, list] = {}
    for d in docs:
        gens.setdefault(str(d.get("questionSetVersion") or "unknown"), []).append(d)
    return gens


def evaluate(db, date: str, question_set: str | None = None) -> dict:
    """单日评估。题集跨代不可比——输出补 byQuestionSetVersion 分代披露，
    验收聚合（≥20 交易日）必须只消费 byQuestionSetVersion，不得混算各代模型指标；
    顶层 buckets/brier 为全代混合仅观察（混代日防呆）。"""
    docs, degraded_n = _settled_docs(db, {"tradingDate": date}, question_set)
    gens = _group_by_generation(docs)
    # 选龙源构成披露（多源选股：主来源互斥优先级=注册表登记序＞历史档）
    src_groups: dict[str, list] = {}
    for d in docs:
        src_groups.setdefault(primary_source(d.get("selectionSources")), []).append(d)
    # 锚按主来源分桶披露（个股档锚=同主来源已结算档；手动/机会起步缺席→None）
    anchors: dict[str, dict | None] = {}
    for s in sorted(src_groups):
        anchors[s] = auction_seal_base_rate(db, before=date, bucket=s)
    return {"date": date, **_metrics(docs), "degradedDocs": degraded_n,
            "topLevelCaliber": "all_generations_mixed_observe_only",
            "byQuestionSetVersion": {g: _metrics(ds) for g, ds in sorted(gens.items())},
            "bySelectionSource": {
                s: {"badge": badge_map().get(s, s),
                    "settledDocs": len(ds),
                    "sealedRate": round(sum(1 for d in ds if d.get("outcomeSealedToday"))
                                        * 100.0 / len(ds), 1)}
                for s, ds in sorted(src_groups.items())},
            "baseRateAnchors": anchors,
            "acceptanceMinTradingDays": ACCEPTANCE_MIN_TRADING_DAYS,
            "acceptanceGapPp": ACCEPTANCE_GAP_PP}


def evaluate_range(db, start: str, end: str,
                   question_set: str | None = None) -> dict:
    """多日区间评估（含端点）：分代披露 + 三基线；跨代不可比，不产顶层混合指标。"""
    docs, degraded_n = _settled_docs(
        db, {"tradingDate": {"$gte": start, "$lte": end}}, question_set)
    gens = _group_by_generation(docs)
    return {"start": start, "end": end,
            "tradingDates": sorted({str(d.get("tradingDate")) for d in docs}),
            "settledDocs": len(docs), "degradedDocs": degraded_n,
            "topLevelCaliber": "by_question_set_version_only",
            "byQuestionSetVersion": {g: _metrics(ds) for g, ds in sorted(gens.items())},
            "acceptanceMinTradingDays": ACCEPTANCE_MIN_TRADING_DAYS,
            "acceptanceGapPp": ACCEPTANCE_GAP_PP}


def main() -> None:
    ap = argparse.ArgumentParser(description="竞价龙头结局回填/评估（零 jev）")
    period = ap.add_mutually_exclusive_group()
    period.add_argument("--date", default=None, help="单日评估（与 --start/--end 互斥）")
    period.add_argument("--start", default=None, help="区间评估起点（含）")
    ap.add_argument("--end", default=None, help="区间评估终点（含，与 --start 成对）")
    ap.add_argument("--question-set", default=None,
                    help="按题集代际过滤（如 vA11）")
    ap.add_argument("--write-outcome", action="store_true")
    args = ap.parse_args()
    if not args.date and not (args.start and args.end):
        ap.error("--date 或 --start/--end 必须给一个")
    if args.end and not args.start:
        ap.error("--end 需与 --start 成对")
    db = _db()
    if args.write_outcome:
        if not args.date:
            ap.error("--write-outcome 需 --date（结局按日回填）")
        res = write_outcome(db, args.date)
        print(f"{args.date} → 当日封板结局：settled={res['settled']} "
              f"pending={res['pending']} crossMismatch={res['crossMismatch']}")
        print(json.dumps(res, ensure_ascii=False))
    if args.date:
        print(json.dumps(evaluate(db, args.date, question_set=args.question_set),
                         ensure_ascii=False))
    else:
        print(json.dumps(evaluate_range(db, args.start, args.end,
                                        question_set=args.question_set),
                         ensure_ascii=False))


if __name__ == "__main__":
    main()
