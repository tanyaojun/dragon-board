# -*- coding: utf-8 -*-
"""竞价龙头 pilot 离线评估 + 当日结局回填（**零 jev 调用**，只读库 + 写 outcome 字段）。

结局口径（预登记 auction-leader-vA1 §5）：`outcomeSealedToday` = 当日 daban pool
日档封板成员（单一事实源 `load_day(lane="pool")`）；THS `sealed_and_info` 交叉披露
`outcomeCross`（两源矛盾不仲裁，留痕）；pool 缺 → THS 兜底（outcomeSource=ths）；
双缺 → None 待结算（fail-visible，不计入率）。

验收（≥20 交易日后）：分档真实封板率差 ≥15pp 且 Brier 优于基础率锚；单日只作观察。

用法：
  ./.venv/Scripts/python.exe scripts/auction_leader_pilot_eval.py --date 2026-11-13
  ./.venv/Scripts/python.exe scripts/auction_leader_pilot_eval.py --date 2026-11-13 --write-outcome
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.operations.auction_leader_label import (  # noqa: E402
    COLLECTION, auction_seal_base_rate)
from backend.operations.auction_selection_sources import (  # noqa: E402
    badge_map, primary_source)
from backend.operations.auction_leader_settle import write_outcome  # noqa: E402

MIDPOINTS = {"high_ge65": 0.75, "mid_45_65": 0.55, "low_25_45": 0.35, "verylow_lt25": 0.125}
ACCEPTANCE_GAP_PP = 15.0
ACCEPTANCE_MIN_TRADING_DAYS = 20


def _db():
    from backend.data.repositories.repository_factory import get_runtime_mongodb_database
    return get_runtime_mongodb_database()


def _metrics(docs: list[dict]) -> dict:
    """单代际指标：分档封板率 + Brier（degraded 已在外层剔除）。"""
    buckets: dict[str, list] = {}
    brier_sum = brier_n = 0
    for d in docs:
        choice = d.get("auctionSealToday") or "insufficient"
        buckets.setdefault(choice, []).append(bool(d.get("outcomeSealedToday")))
        probs = d.get("auctionSealProbabilities") or {}
        total = sum(float(probs.get(k) or 0) for k in MIDPOINTS)
        if total > 0.0001:
            p = sum(float(probs.get(k) or 0) * v for k, v in MIDPOINTS.items()) / total
            y = 1.0 if d.get("outcomeSealedToday") else 0.0
            brier_sum += (p - y) ** 2
            brier_n += 1
    rates = {k: {"n": len(v), "sealedRate": round(sum(v) * 100.0 / len(v), 1)}
             for k, v in buckets.items() if v}
    return {"settledDocs": len(docs), "buckets": rates,
            "brier": round(brier_sum / brier_n, 4) if brier_n else None}


def evaluate(db, date: str) -> dict:
    """单日评估。vA2 B5：题集跨代不可比——输出补 byQuestionSetVersion 分代披露，
    验收聚合（≥20 交易日）必须只消费 byQuestionSetVersion，不得混算 vA1/vA2 模型指标；
    顶层 buckets/brier 为全代混合仅观察（混代日防呆，review N2）。"""
    col = db[COLLECTION]
    all_docs = list(col.find({"tradingDate": date, "docKind": "leader"}))
    degraded_n = sum(1 for d in all_docs if d.get("status") == "degraded")
    # degraded 不得混进模型指标（题材链同款口径）：单独计数透出
    docs = [d for d in all_docs
            if d.get("outcomeSealedToday") is not None
            and d.get("status") in (None, "ok")]
    gens: dict[str, list] = {}
    for d in docs:
        gens.setdefault(str(d.get("questionSetVersion") or "unknown"), []).append(d)
    # 选龙源构成披露（多源选股 2026-11-30：主来源互斥优先级=注册表登记序＞历史档）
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


def main() -> None:
    ap = argparse.ArgumentParser(description="竞价龙头结局回填/评估（零 jev）")
    ap.add_argument("--date", required=True)
    ap.add_argument("--write-outcome", action="store_true")
    args = ap.parse_args()
    db = _db()
    if args.write_outcome:
        res = write_outcome(db, args.date)
        print(f"{args.date} → 当日封板结局：settled={res['settled']} "
              f"pending={res['pending']} crossMismatch={res['crossMismatch']}")
        print(json.dumps(res, ensure_ascii=False))
    print(json.dumps(evaluate(db, args.date), ensure_ascii=False))


if __name__ == "__main__":
    main()