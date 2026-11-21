# -*- coding: utf-8 -*-
"""竞价披露字段校准诊断（2026-11-21 用户裁决批次 3，后续项 2+3，只读不改判据）。

纯库读 + outcome join（backend/operations/auction_outcome 产物），输出：
1. 锯齿 zlMaxDrawdown / 阴跌 pctTailDelta / 对倒 washRatio / lock 竞价换手 /
   封单厚度 thinRatio 在「真例（sealedT=True 回封）vs 伪例（sealedT=False）」
   上的分布对照（分位数表）；样本不足 → 「待积累」结论不硬定阈值（红线 9）；
2. open_check confirmed/unconfirmed × 结局校准表（CONF_DROP/CONF_FLOOR 观测
   校准材料，首版初值只披露不选股）。

判据零改动：本脚本只出分布与对照，硬判阈值再议须样本积累后用户裁决
（红线 9 禁盲猜；降级披露登记见 auction-form-tag-selection-20261120.md）。
零外呼零写入零 jev（AGENTS §1.2-7）；姊妹脚本 diagnose_auction_disclosure_variants
（amtAccel 盲区两变体观察）职责互补不重叠。

CLI：python -m backend.operations.auction_disclosure_diagnosis 2026-11-20 [--out PATH]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from backend.operations.auction_trial_derive import derive_trial_rows_from_series

_MIN_GROUP_N = 3          # 分组样本下限：任一侧 <3 → 待积累不硬定阈值（红线 9）


def _fnum(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def _quantiles(vals: list[float]) -> dict:
    from backend.analysis.hotlist.auction_strength import _quantile
    vs = sorted(v for v in vals if v is not None)
    if not vs:
        return {"n": 0}
    return {"n": len(vs), "min": vs[0], "p25": _quantile(vs, 0.25),
            "median": _quantile(vs, 0.5), "p75": _quantile(vs, 0.75),
            "max": vs[-1]}


def _fmt_q(q: dict) -> str:
    if not q.get("n"):
        return "n=0"
    f = lambda v: f"{v:.2f}" if isinstance(v, (int, float)) else "None"
    return (f"n={q['n']} min={f(q['min'])} P25={f(q['p25'])} "
            f"P50={f(q['median'])} P75={f(q['p75'])} max={f(q['max'])}")


def collect_rows(db: Any, date: str) -> dict:
    """derive 行 + outcome/open_check join（纯库读零外呼）。"""
    rows, dstate = derive_trial_rows_from_series(db, date)
    outcome: dict[str, dict] = {}
    try:
        for d in db["hotlist_jev_auction_outcome"].find({"date": date}):
            code = str(d.get("code") or "")[-6:]
            if code:
                outcome[code] = d
    except Exception:
        pass   # outcome 缺席 → 真伪例分组不可判（披露，不阻断披露字段统计）
    open_check: dict[str, dict] = {}
    try:
        for d in db["hotlist_jev_auction_open_check"].find(
                {"date": date, "docKind": "observation"}):
            code = str(d.get("code") or "")[-6:]
            if code:
                open_check[code] = d
    except Exception:
        pass
    return {"rows": rows, "deriveState": dstate, "outcome": outcome,
            "openCheck": open_check}


def _metrics(rows: dict[str, dict]) -> dict[str, dict[str, list[float]]]:
    """披露字段抽取（缺=None 不伪装；washRatio=amtTail/zlTailGain 与 strength
    roster 同式单源语义）。"""
    out: dict[str, dict[str, list[float]]] = {}
    for code, r in rows.items():
        mdd = _fnum(r.get("zlMaxDrawdown"))
        pt = _fnum(r.get("pctTailDelta"))
        at, g = _fnum(r.get("amtTail")), _fnum(r.get("zlTailGain"))
        wash = (at / g) if (at is not None and g is not None and g > 0) else None
        tur = _fnum(r.get("jj_turnover"))
        cv, la = _fnum(r.get("circulated_value")), _fnum(r.get("last_amount"))
        thin = (la / cv) if (cv and cv > 0 and la is not None) else None
        out[code] = {"mdd": mdd, "pctTail": pt, "wash": wash,
                     "jjTurnover": tur, "thin": thin}
    return out


def diagnose(db: Any, date: str) -> dict:
    data = collect_rows(db, date)
    rows, outcome = data["rows"], data["outcome"]
    mets = _metrics(rows)
    # 真伪例分组（sealedT True=回封真例 / False=打开未回封伪例 / None=absent 排除）
    groups: dict[str, dict[str, list[float]]] = {}
    for metric in ("mdd", "pctTail", "wash", "jjTurnover", "thin"):
        groups[metric] = {"true": [], "false": []}
    sealed_state: dict[str, int] = {"true": 0, "false": 0, "absent": 0,
                                    "no_outcome": 0}
    for code, m in mets.items():
        o = outcome.get(code)
        if o is None:
            sealed_state["no_outcome"] += 1
            continue
        st = o.get("sealedT")
        key = "true" if st is True else ("false" if st is False else "absent")
        sealed_state[key] += 1
        if key in ("true", "false"):
            for metric, v in m.items():
                if v is not None:
                    groups[metric][key].append(v)
    # open_check × 结局校准表
    oc_matrix: dict[str, dict[str, int]] = {}
    for code, d in data["openCheck"].items():
        concl = str(d.get("conclusion") or "absent")
        o = outcome.get(code)
        st = ("no_outcome" if o is None else
              ("sealed" if o.get("sealedT") is True else
               ("unsealed" if o.get("sealedT") is False else "absent")))
        oc_matrix.setdefault(concl, {"sealed": 0, "unsealed": 0, "absent": 0,
                                     "no_outcome": 0})
        oc_matrix[concl][st] += 1
    insufficient = [metric for metric, g in groups.items()
                    if len(g["true"]) < _MIN_GROUP_N or len(g["false"]) < _MIN_GROUP_N]
    return {"date": date, "universeN": len(rows),
            "deriveState": data["deriveState"], "groups": groups,
            "sealedState": sealed_state, "ocMatrix": oc_matrix,
            "insufficient": insufficient}


def render_markdown(rep: dict) -> str:
    lines = [f"# 竞价披露字段校准诊断（{rep['date']}，只读不改判据）", "",
             f"- 试盘宇宙 n={rep['universeN']}；deriveState={rep['deriveState'].get('state')}",
             f"- 结局分组：sealedT=True（回封真例）={rep['sealedState']['true']} / "
             f"False（伪例）={rep['sealedState']['false']} / absent={rep['sealedState']['absent']} / "
             f"无 outcome 档={rep['sealedState']['no_outcome']}", "",
             "## 披露字段真伪例分布对照", ""]
    labels = {"mdd": "锯齿 zlMaxDrawdown（全窗回撤 %）",
              "pctTail": "阴跌 pctTailDelta（打开后末段 pct 变化 pp）",
              "wash": "对倒 washRatio（竞价额/委买增量）",
              "jjTurnover": "lock 行竞价换手 %（假一字分歧观察）",
              "thin": "封单厚度 thinRatio（last_amount/circulated_value）"}
    for metric, g in rep["groups"].items():
        lines += [f"### {labels[metric]}", "",
                  f"- 真例（回封）：{_fmt_q(_quantiles(g['true']))}",
                  f"- 伪例（未回封）：{_fmt_q(_quantiles(g['false']))}"]
        if metric in rep["insufficient"]:
            lines += ["", f"> **待积累（红线 9）**：真/伪例任一侧 n<{_MIN_GROUP_N}，"
                          "不硬定阈值；样本积累后另行裁决。"]
        lines.append("")
    lines += ["## open_check 结论 × 结局校准（CONF_DROP/CONF_FLOOR 观测材料）", "",
              "| conclusion | sealedT=True | sealedT=False | sealedT=absent | 无 outcome 档 |",
              "|---|---|---|---|---|"]
    for concl, m in sorted(rep["ocMatrix"].items()):
        lines.append(f"| {concl} | {m['sealed']} | {m['unsealed']} | "
                     f"{m['absent']} | {m['no_outcome']} |")
    lines += ["", "> 校准判读待样本积累（首版初值只披露不选股，后续项 3）。", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:   # pragma: no cover - CLI 入口
    p = argparse.ArgumentParser(description="竞价披露字段校准诊断（只读）")
    p.add_argument("date", help="交易日 YYYY-MM-DD")
    p.add_argument("--out", help="markdown 输出路径（缺省=stdout）")
    args = p.parse_args(argv)
    from backend.data.repositories.repository_factory import (
        get_runtime_mongodb_database)
    rep = diagnose(get_runtime_mongodb_database(), args.date)
    md = render_markdown(rep)
    if args.out:
        Path(args.out).write_text(md, encoding="utf-8")
        print(f"written: {args.out}")
    else:
        print(md)
    return 0


if __name__ == "__main__":   # pragma: no cover
    sys.exit(main())
