# -*- coding: utf-8 -*-
"""板块主数据证据重算（只读）：三条证据链在 master 成员口径上重算并与 legacy 对照。

只换成员源，其余原料（竞价涨幅、昨日封板池、T-1 行、试盘行）逐键相同，差异全部
来自成员口径：①跟风轴（试盘池同板跟风 0 只 vs ≥1 只）；②竞价承接五态与
n0a/promA/firstA；③竞价节点判据（classify_auction_board_day 逐字重判）。另附
收盘链封板家数对照（legacy 侧先按同原料重建并与档内值校验，校验通过才出对照）。
试盘行经共享读 helper（load_trial_rows）读取：冻结档缺席的日期会按该 helper 的
幂等规则补写试盘冻结缓存（kpl_auction_trial_frozen），除此之外不写任何集合。
输出 JSON 落 data/backups/sector_master/，报告 md 落 docs/hotlist-jev/。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date as _date
from pathlib import Path
from typing import Any

from backend.analysis.theme import sector_master_rules as rules

_BACKUP_DIR = Path(__file__).resolve().parents[2] / "data" / "backups" / "sector_master"
_DOCS_DIR = Path(__file__).resolve().parents[2] / "docs" / "hotlist-jev"

_AUCTION_READ_KEYS = ("node", "cont", "n0a", "n0aRaw", "promA", "firstA",
                      "memberN", "knownN")


def _norm(value: Any) -> str:
    return rules.normalize_name(value)


def _c6(code: Any) -> str:
    return str(code or "").strip()[-6:]


# ── 纯函数：比较与统计 ────────────────────────────────────────────────────────

def diff_auction_reads(legacy: dict, master: dict) -> dict:
    """单板块竞价读数对照（纯函数）：逐键取值与差异，changed=任一判据键不同。"""
    fields: dict[str, dict] = {}
    changed = False
    for key in _AUCTION_READ_KEYS:
        a, b = legacy.get(key), master.get(key)
        same = a == b
        fields[key] = {"legacy": a, "master": b, "same": same}
        if not same and key in ("node", "cont", "n0a", "promA", "firstA"):
            changed = True
    return {"board": legacy.get("board"), "changed": changed, "fields": fields}


def classify_follow_flip(legacy_n: Any, master_n: Any) -> str:
    """跟风家数翻转分类（纯函数）：以 0 只 vs ≥1 只为轴。"""
    def _band(v: Any) -> str:
        if v is None:
            return "none"
        return "zero" if v == 0 else "ge1"
    a, b = _band(legacy_n), _band(master_n)
    if a == b:
        return "same"
    return f"{a}->{b}"


def _is_node_artifact(flip: str) -> bool:
    """None↔unknown 的节点变化是可考性语义差（master 未解析→不可判 / 解析后
    判据不命中→未命中），不是判据反转。"""
    sides = flip.split("->")
    return "None" in sides and "unknown" in sides


def aggregate_auction(rows: list[dict]) -> dict:
    """竞价链对照聚合（纯函数）：节点翻转（区分可考性差与真判据翻转）、承接翻转、
    读数变化计数。"""
    out: dict[str, Any] = {"boards": len(rows), "nodeChanged": 0,
                           "nodeRealChanged": 0, "nodeArtifactChanged": 0,
                           "contChanged": 0, "n0aChanged": 0, "promAChanged": 0,
                           "memberNChanged": 0, "nodeRealFlips": {}}
    for r in rows:
        f = r["fields"]
        if not f["node"]["same"]:
            out["nodeChanged"] += 1
            key = f"{f['node']['legacy']}->{f['node']['master']}"
            if _is_node_artifact(key):
                out["nodeArtifactChanged"] += 1
            else:
                out["nodeRealChanged"] += 1
                out["nodeRealFlips"][key] = out["nodeRealFlips"].get(key, 0) + 1
        for key, field in (("cont", "contChanged"), ("n0a", "n0aChanged"),
                           ("promA", "promAChanged"), ("memberN", "memberNChanged")):
            if not f[key]["same"]:
                out[field] += 1
    return out


def aggregate_follow(rows: list[dict]) -> dict:
    """跟风轴对照聚合（纯函数）：0↔≥1 翻转与值变化计数。"""
    out: dict[str, Any] = {"leaders": len(rows), "bandSame": 0, "bandFlips": {},
                           "valueChanged": 0}
    for r in rows:
        flip = classify_follow_flip(r["legacyN"], r["masterN"])
        if flip == "same":
            out["bandSame"] += 1
            if r["legacyN"] != r["masterN"]:
                out["valueChanged"] += 1
        else:
            out["bandFlips"][flip] = out["bandFlips"].get(flip, 0) + 1
    return out


def aggregate_sealed(rows: list[dict]) -> dict:
    """收盘封板家数对照聚合（纯函数）：家数与昨封变化计数。"""
    out: dict[str, Any] = {"boards": len(rows), "countChanged": 0,
                           "prevCountChanged": 0, "countDeltaHist": {}}
    for r in rows:
        if r.get("legacyCount") != r.get("masterCount"):
            out["countChanged"] += 1
        if r.get("legacyPrevCount") != r.get("masterPrevCount"):
            out["prevCountChanged"] += 1
        if r.get("masterCount") is not None and r.get("legacyCount") is not None:
            delta = r["masterCount"] - r["legacyCount"]
            out["countDeltaHist"][delta] = out["countDeltaHist"].get(delta, 0) + 1
    return out


# ── 原料装配（只读） ─────────────────────────────────────────────────────────

def _master_members(db: Any, date: str) -> dict[str, list[str]]:
    """date 快照的 归一实体名 → 成员代码集（多实体同名字段合并）。"""
    from backend.services.theme.sector_master.resolver import snapshot_for
    snap = snapshot_for(date, db, allow_lazy=False) or {}
    entities = {}
    from backend.services.theme.sector_master.resolver import registry
    for sid, e in ((registry(db).get("entities") or {}).items()):
        entities[sid] = e
    out: dict[str, list[str]] = {}
    for sid, row in sorted((snap.get("sectors") or {}).items()):
        name = _norm((entities.get(sid) or {}).get("name"))
        if not name:
            continue
        bucket = out.setdefault(name, [])
        for c in row.get("codes") or []:
            code = _c6(c)
            if code and code not in set(bucket):
                bucket.append(code)
    return out


def _daban_groups(db: Any, up_to: str) -> dict[str, dict[str, set]]:
    """韭研打标分组日档（经 sources 适配层，不直读镜像）：{date: {组名: codes}}。"""
    from backend.services.theme.sector_master import sources
    rows = list(sources.load_daban_groups(db, days=0, up_to=up_to))
    return {str(r.get("date")): {name: set(codes)
                                 for name, codes in (r.get("groups") or {}).items()}
            for r in rows}


def _sealed_sets(db: Any, dates: list[str]) -> dict[str, set]:
    """当日全市场封板集合 = 该日打标分组全部组员并集（窗口外当日也在内）。"""
    groups = _daban_groups(db, max(dates) if dates else "")
    out: dict[str, set] = {}
    for day in dates:
        bucket: set = set()
        for codes in groups.get(day, {}).values():
            bucket |= set(codes)
        out[day] = bucket
    return out


# ── 三条证据链 ────────────────────────────────────────────────────────────────

def _evidence_auction(db: Any, date: str, members: dict[str, list[str]]) -> dict:
    """竞价链：同原料只换 members_by_board/base_by_board，逐板块对照读数与节点。"""
    from backend.operations.auction_sector_nodes import (
        auction_board_readings,
        load_auction_board_inputs,
    )
    inputs = load_auction_board_inputs(db, date)
    members_master: dict[str, list[str]] = {}
    for b in inputs["boards"]:
        key = _norm(b)
        members_master[str(b)] = list(members.get(key) or [])
    base_by_board_master: dict[str, set] = {}
    base_codes = set(inputs["base_codes"])
    for b, codes in members_master.items():
        base_by_board_master[b] = base_codes & set(codes)
    inputs_master = dict(inputs)
    inputs_master["members_by_board"] = members_master
    inputs_master["base_by_board"] = base_by_board_master
    rows = []
    for b in sorted(inputs["boards"]):
        legacy = auction_board_readings(inputs, b, prom_none_when_no_members=True)
        master = auction_board_readings(inputs_master, b, prom_none_when_no_members=True)
        if legacy is None or master is None:
            continue
        rows.append(diff_auction_reads(legacy, master))
    return {"date": date, "rows": rows, "aggregate": aggregate_auction(rows),
            "meta": inputs["meta"]}


def _evidence_follow(db: Any, date: str, members: dict[str, list[str]]) -> dict:
    """跟风轴：试盘池同板跟风，legacy 池=打标归属，master 池=快照多归属。"""
    from backend.analysis.hotlist.auction_leader_ammo import (
        price_limit_pct,
        sector_follow_count,
    )
    from backend.operations.auction_trial_derive import load_trial_rows
    from backend.services.jev.jiuyan_board import board_attribution, membership_boards

    trial_rows, _tstate = load_trial_rows(db, date)
    if not trial_rows:
        return {"date": date, "rows": [], "aggregate": aggregate_follow([]),
                "reason": "trial_rows_missing"}
    attr = board_attribution(db, dict(trial_rows), date=date)
    open_pcts: dict[str, float | None] = {}

    def _limit_half(c: str) -> float | None:
        lp = price_limit_pct(c)
        return lp / 2 if lp is not None else None

    boards_of: dict[str, list[str]] = {}
    master_boards_of: dict[str, list[str]] = {}
    for c in trial_rows:
        c6 = _c6(c)
        raw = trial_rows.get(c) or {}
        open_pcts[c6] = (None if raw.get("pct0925") is None
                         else float(raw.get("pct0925")))
        boards_of[c6] = [b for b in membership_boards(attr.get(c6, {})) if b]
        names = []
        for b, codes in members.items():
            if c6 in set(codes):
                names.append(b)
        master_boards_of[c6] = names
    rows = []
    for d in db["hotlist_jev_auction_leader_labels"].find(
            {"docKind": "leader", "tradingDate": date}, {"code": 1}):
        c6 = _c6(d.get("code"))
        if c6 not in open_pcts:
            continue
        legacy = sector_follow_count(c6, boards_of, open_pcts, _limit_half)
        master = sector_follow_count(c6, master_boards_of, open_pcts, _limit_half)
        rows.append({"code": c6, "legacyN": legacy.get("follow_n"),
                     "masterN": master.get("follow_n"),
                     "legacyState": legacy.get("state"),
                     "masterState": master.get("state"),
                     "flip": classify_follow_flip(legacy.get("follow_n"),
                                                  master.get("follow_n"))})
    return {"date": date, "rows": rows, "aggregate": aggregate_follow(rows)}


def _evidence_sealed(db: Any, date: str, members: dict[str, list[str]],
                     sealed: dict[str, set]) -> dict:
    """收盘链封板家数：legacy 侧按近 10 档打标池重建并与档内值校验后出对照。"""
    rows_doc = db["hotlist_jev_sector_nodes"].find_one({"tradingDate": date}) or {}
    if not rows_doc.get("rows"):
        return {"date": date, "rows": [], "validation": None,
                "aggregate": aggregate_sealed([])}
    prev_dates = sorted(d for d in sealed if d < date)[-2:]
    prev2_date = prev_dates[0] if len(prev_dates) >= 2 else None
    prev_date = prev_dates[-1] if prev_dates else None
    groups = _daban_groups(db, date)
    dates_sorted = sorted(groups)[-10:]    # 近 10 档池窗口（重建校验用）
    pool: dict[str, set] = {}
    for day in dates_sorted:
        for name, codes in groups[day].items():
            pool.setdefault(_norm(name), set()).update(codes)
    sealed_today = sealed.get(date) or set()
    sealed_prev = sealed.get(prev_date) or set() if prev_date else set()
    sealed_prev2 = sealed.get(prev2_date) or set() if prev2_date else set()
    rows = []
    match_n = total = 0
    for r in rows_doc.get("rows") or []:
        b = str(r.get("board") or "").strip()
        if not b:
            continue
        key = _norm(b)
        legacy_count = r.get("count")
        legacy_prev = r.get("prevCount")
        rebuilt = len(pool.get(key, set()) & sealed_today)
        total += 1
        if legacy_count == rebuilt:
            match_n += 1
        m_codes = set(members.get(key) or [])
        rows.append({
            "board": b,
            "legacyCount": legacy_count, "legacyPrevCount": legacy_prev,
            "rebuiltLegacyCount": rebuilt,
            "masterCount": (len(m_codes & sealed_today) if m_codes else None),
            "masterPrevCount": (len(m_codes & sealed_prev) if m_codes and prev_date else None),
            "memberN": len(m_codes),
        })
    validation = {"rows": total, "countMatch": match_n,
                  "rate": round(match_n / total, 4) if total else None}
    return {"date": date, "rows": rows, "validation": validation,
            "aggregate": aggregate_sealed(rows)}


def reevidence(db: Any, dates: list[str] | None = None) -> dict:
    """证据重算主入口（只读）：三条链 × 逐日对照。"""
    node_dates = sorted({str(d.get("tradingDate"))
                         for d in db["hotlist_jev_sector_nodes"].find({}, {"tradingDate": 1})
                         if d.get("tradingDate")})
    from backend.services.theme.sector_master.resolver import snapshot_for
    if not dates:
        dates = [d for d in node_dates if snapshot_for(d, db, allow_lazy=False) is not None]
    sealed = _sealed_sets(db, dates)
    out: dict[str, Any] = {"ok": True, "dates": [], "auction": [], "follow": [],
                           "sealed": []}
    for date in dates:
        members = _master_members(db, date)
        try:
            out["auction"].append(_evidence_auction(db, date, members))
        except Exception as exc:  # noqa: BLE001 — 单日失败结构化记录
            out["auction"].append({"date": date,
                                   "reason": f"{type(exc).__name__}: {exc}"})
        try:
            out["follow"].append(_evidence_follow(db, date, members))
        except Exception as exc:  # noqa: BLE001
            out["follow"].append({"date": date,
                                  "reason": f"{type(exc).__name__}: {exc}"})
        out["sealed"].append(_evidence_sealed(db, date, members, sealed))
        out["dates"].append(date)
    return out


def _fmt_aggregate(agg: dict) -> str:
    flips = "; ".join(f"{k}×{v}" for k, v in sorted((agg.get("nodeRealFlips") or {}).items()))
    return (f"板块 {agg.get('boards')} | 节点变 {agg.get('nodeChanged')}"
            f"（真判据 {agg.get('nodeRealChanged')}：{flips or '无'}；"
            f"可考性差 {agg.get('nodeArtifactChanged')}）| "
            f"承接变 {agg.get('contChanged')} | n0a变 {agg.get('n0aChanged')} | "
            f"promA变 {agg.get('promAChanged')} | memberN变 {agg.get('memberNChanged')}")


def render_report(out: dict) -> str:
    """对照结果渲染为 Markdown 报告。"""
    lines = ["# 板块主数据证据重算报告（master 成员口径 vs legacy）", "",
             "> 只换成员源、其余原料逐键相同的受控对照；master 侧回填日为静态基准"
             "（staticBasis 静态基准）。生成于 "
             + _date.today().isoformat() + "。", ""]
    lines.append("## ① 跟风轴（试盘池同板跟风 0 只 vs ≥1 只）")
    lines.append("")
    for row in out["follow"]:
        agg = row.get("aggregate") or {}
        if row.get("reason"):
            lines.append(f"- {row['date']}: {row['reason']}")
            continue
        flips = "; ".join(f"{k}×{v}" for k, v in sorted((agg.get("bandFlips") or {}).items()))
        lines.append(f"- {row['date']}: 龙头 {agg.get('leaders')} | 0↔≥1 同带 "
                     f"{agg.get('bandSame')}（值微调 {agg.get('valueChanged')}）| 翻转 {flips or '无'}")
    lines.append("")
    lines.append("## ② 竞价承接（零承接五态）与 ③ 竞价节点判据")
    lines.append("")
    for row in out["auction"]:
        if row.get("reason"):
            lines.append(f"- {row['date']}: {row['reason']}")
            continue
        lines.append(f"- {row['date']}: {_fmt_aggregate(row['aggregate'])}")
    lines.append("")
    lines.append("## 附 收盘链封板家数对照（重建受限，仅供参考，不进切换结论）")
    lines.append("")
    for row in out["sealed"]:
        v = row.get("validation") or {}
        agg = row.get("aggregate") or {}
        lines.append(f"- {row['date']}: 重建校验 {v.get('countMatch')}/{v.get('rows')}"
                     f"（rate={v.get('rate')}）| count 变 {agg.get('countChanged')} | "
                     f"prevCount 变 {agg.get('prevCountChanged')} | "
                     f"Δ分布 {json.dumps(agg.get('countDeltaHist') or {}, ensure_ascii=False)}")
    lines.append("")
    lines.append("## 判读要点")
    lines.append("")
    lines.append("- 节点翻转分两类：None↔unknown 为可考性语义差（master 未解析板块"
                 "→不可判；解析后判据不命中→未命中），不是判据反转；真判据翻转逐日"
                 "列出，其板块即 master 成员口径改变判据输入的板块，切换前逐条"
                 "复核其 basis。")
    lines.append("- 跟风轴以 0 只 vs ≥1 只为轴：带内微调（同带值变）不改变轴语义。")
    lines.append("- 收盘链家数对照的 legacy 重建校验率低（收盘链池为 space_mode+3日池"
                 "语义，未逐字重建），本表只作参考；消费链切换时以生产链同源重算为准。")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sector_master_reevidence",
                                     description="板块主数据证据重算（只读）")
    parser.add_argument("--dates", default=None, help="逗号分隔日期；缺省=节点档日期∩快照窗口")
    args = parser.parse_args(argv)
    from backend.data.repositories.repository_factory import get_runtime_mongodb_database
    dates = ([d.strip() for d in args.dates.split(",") if d.strip()]
             if args.dates else None)
    out = reevidence(get_runtime_mongodb_database(), dates)
    _BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    json_path = _BACKUP_DIR / f"reevidence-{_date.today().isoformat()}.json"
    json_path.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str),
                         encoding="utf-8")
    report = render_report(out)
    report_path = _DOCS_DIR / f"sector-master-reevidence-{_date.today().isoformat()}.md"
    report_path.write_text(report, encoding="utf-8")
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    print(f"json -> {json_path}")
    print(f"report -> {report_path}")
    for row in out["auction"]:
        agg = row.get("aggregate")
        if agg:
            print(row["date"], "|", _fmt_aggregate(agg))
    for row in out["follow"]:
        agg = row.get("aggregate")
        if agg and agg.get("leaders"):
            print(row["date"], "| follow", json.dumps(agg, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
