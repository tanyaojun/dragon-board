# -*- coding: utf-8 -*-
"""板块主数据命令行：基线、状态、导入、提案、评审表、质检、发布、构建、回填。

只读命令（baseline/status/show）不落库；写命令全走主数据服务层并写审计。
db 句柄经 repository_factory 惰性获取（_get_db 单点，测试可整体替换）。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import date as _date
from typing import Any

from backend.analysis.theme import sector_master_rules as rules
from backend.operations.sector_industry_map import COLLECTION as COL_SECTOR_MAP
from backend.services.jev.jiuyan_industry_root import COLLECTION as COL_ROOT_MAP
from backend.services.jev.jiuyan_industry_root import ROOT_ALIAS_SEED
from backend.services.theme.industry_alias import COLLECTION as COL_THEME_MAP
from backend.services.theme.sector_master import proposals
from backend.services.theme.sector_master import publish as publish_mod
from backend.services.theme.sector_master import qa as qa_mod
from backend.services.theme.sector_master import review
from backend.services.theme.sector_master import sources
from backend.services.theme.sector_master.builder import build_snapshot
from backend.services.theme.sector_master.store import SectorMasterStore

_DATE_STR = re.compile(r"\d{4}-\d{2}-\d{2}")


def _get_db() -> Any:
    from backend.data.repositories.repository_factory import get_runtime_mongodb_database
    return get_runtime_mongodb_database()


def _rows(db: Any, collection: str, errors: dict | None = None) -> list[dict]:
    """整表读取；读失败按空表返回并记 {集合: 异常类型}，不与集合本来为空混同。"""
    try:
        return [d for d in db[collection].find() if isinstance(d, dict)]
    except Exception as exc:  # noqa: BLE001 — 读失败不阻断只读命令，失败原因随输出上报
        if errors is not None:
            errors[collection] = type(exc).__name__
        return []


def _date_str(value: Any) -> str | None:
    if isinstance(value, _date):
        return value.strftime("%Y-%m-%d")
    matched = _DATE_STR.search(str(value or ""))
    return matched.group(0) if matched else None


def _print_json(out: dict) -> None:
    text = json.dumps(out, ensure_ascii=False, indent=1, default=str)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001 — 环境不支持时按默认编码输出
        pass
    print(text)


# ── baseline ──

def _static_members_safe(db: Any, name: str, raw: str) -> set:
    """映射表并集成员（映射表按原始名定位，归一名回落；读失败按空处理）。"""
    from backend.operations import sector_industry_map
    for key in (raw, name):
        if not key:
            continue
        try:
            res = sector_industry_map.static_members(db, key)
        except Exception:  # noqa: BLE001
            return set()
        if res.get("mapped"):
            return set(res.get("codes") or ())
    return set()


def _plate_raw_words(db: Any, up_to: str) -> int:
    """打板页 plate 原始词数（拆分去计数括号后的去重词）。"""
    words: set[str] = set()
    for row in sources.load_plate_rows(db, days=0, up_to=up_to):
        words.update(row.get("tokens") or ())
    return len(words)


def _jaccard(a: set, b: set) -> float | None:
    if not a and not b:
        return None
    union = a | b
    return len(a & b) / len(union) if union else None


def _cmd_baseline(db: Any, args: Any) -> dict:
    since = args.since
    date = args.date or _date.today().isoformat()
    universe = sources.load_name_universe(db, since=since, days=0, up_to=date)
    names = universe.get("names") or {}
    by_system: Counter = Counter()
    for info in names.values():
        for s in (info.get("systems") or {}):
            by_system[str(s)] += 1

    tree = sources.load_tree(db)
    tree_norms = set((tree.get("names") or {}).keys())
    seed_names = ({rules.normalize_name(k) for k in ROOT_ALIAS_SEED}
                  | {rules.normalize_name(v) for v in ROOT_ALIAS_SEED.values()})
    seed_names.discard("")
    table_errors: dict[str, str] = {}
    sector_rows = _rows(db, COL_SECTOR_MAP, table_errors)
    theme_rows = _rows(db, COL_THEME_MAP, table_errors)
    root_rows = _rows(db, COL_ROOT_MAP, table_errors)
    table_keys: set[str] = set()
    table_targets: set[str] = set()
    for rows, key_field in ((sector_rows, "board"), (theme_rows, "theme")):
        for d in rows:
            k = rules.normalize_name(d.get(key_field))
            if k:
                table_keys.add(k)
            for t in d.get("industryNames") or []:
                nt = rules.normalize_name(t)
                if nt:
                    table_targets.add(nt)
    for d in root_rows:
        k = rules.normalize_name(d.get("nodeName"))
        if k:
            table_keys.add(k)
    hit = tree_norms | seed_names | table_keys | table_targets
    misses = sorted(n for n in names if n not in hit)
    miss_by_system: Counter = Counter()
    for n in misses:
        for s in (names[n].get("systems") or {}):
            miss_by_system[str(s)] += 1

    def _table_stats(rows: list[dict]) -> dict:
        match = Counter(str(d.get("matchType") or "") for d in rows)
        updated = [s for s in (_date_str(d.get("updatedAt")) for d in rows) if s]
        return {"rows": len(rows), "matchTypes": dict(sorted(match.items())),
                "latestUpdatedAt": max(updated) if updated else None}

    from backend.services.jev import jiuyan_board
    trial_rows, trial_meta = _load_trial_rows(db, date)
    attribution = jiuyan_board.board_attribution(db, trial_rows, date)
    c1 = c2 = c3 = c4 = 0
    for a in attribution.values():
        if a.get("board"):
            c1 += 1
        elif a.get("boardBridge"):
            c2 += 1
        elif a.get("boardHist"):
            c3 += 1
        else:
            c4 += 1

    kpl = sources.load_kpl_themes(db)
    board_index, board_meta = jiuyan_board.board_index(db)
    close_names = sorted(n for n, info in names.items()
                         if "close_node" in (info.get("systems") or {}))
    definitions: list[dict] = []
    multi_def = jaccard_conflict = no_source = 0
    for n in close_names:
        raw = str((names[n] or {}).get("raw") or n)
        a_set = {c for c, v in (board_index or {}).items()
                 if rules.normalize_name(v) == n}
        b_set = _static_members_safe(db, n, raw)
        c_set: set = set()
        for tid in (kpl.get("byName") or {}).get(n) or []:
            c_set |= set(((kpl.get("themes") or {}).get(str(tid)) or {}).get("codes") or ())
        nonempty = [s for s in (a_set, b_set, c_set) if s]
        if len(nonempty) >= 2:
            multi_def += 1
        if not nonempty:
            no_source += 1
        max_j: float | None = None
        pairs = [(a_set, b_set), (a_set, c_set), (b_set, c_set)]
        for x, y in pairs:
            if x and y:
                j = _jaccard(x, y)
                if j is not None and (max_j is None or j > max_j):
                    max_j = j
        if max_j is not None and max_j < 0.5:
            jaccard_conflict += 1
        definitions.append({"name": n, "A": len(a_set), "B": len(b_set),
                            "C": len(c_set), "nonEmpty": len(nonempty),
                            "maxJaccard": round(max_j, 4) if max_j is not None else None})
    return {"ok": True, "since": since, "date": date,
            "nameSystems": {k: by_system[k] for k in sorted(by_system)},
            "plateRawWords": _plate_raw_words(db, date),
            "universe": len(names),
            "misses": {"count": len(misses),
                       "bySystem": {k: miss_by_system[k] for k in sorted(miss_by_system)},
                       "names": misses},
            "mappingTables": {"sector_industry_mapping": _table_stats(sector_rows),
                              "theme_industry_mapping": _table_stats(theme_rows),
                              "jiuyan_industry_root_mapping": _table_stats(root_rows)},
            "trialAttribution": {"rows": len(attribution), "treeBucket": c1,
                                 "nameBridge": c2, "labelHistory": c3,
                                 "unattributed": c4, "meta": trial_meta},
            "boardIndex": {"nodes": (board_meta or {}).get("nodes"),
                           "codes": (board_meta or {}).get("codes"),
                           "rootMapped": (board_meta or {}).get("rootMapped")},
            "closeBoardDefinitions": definitions,
            "closeBoardSummary": {"names": len(close_names),
                                  "multiDefinition": multi_def,
                                  "jaccardConflict": jaccard_conflict,
                                  "noMemberSource": no_source},
            "errors": {**(universe.get("errors") or {}), **table_errors}}


def _load_trial_rows(db: Any, date: str) -> tuple[dict, dict]:
    from backend.operations.auction_trial_derive import load_trial_rows
    return load_trial_rows(db, date)


# ── status / show ──

def _cmd_status(db: Any, args: Any) -> dict:
    store = SectorMasterStore(db)
    release = store.release()
    entities = store.entities()
    aliases = store.aliases()
    ent_status = Counter(str(e.get("status") or "") for e in entities)
    ent_type = Counter(str(e.get("type") or "") for e in entities)
    alias_state = Counter(str(a.get("state") or "") for a in aliases)
    pending_kind: Counter = Counter()
    for a in aliases:
        if a.get("state") == "pending":
            pending_kind[str((a.get("proposal") or {}).get("kind") or "?")] += 1
    pending_by_kind = {k: pending_kind[k] for k in sorted(pending_kind)}
    pending_by_kind["entityConflict"] = sum(
        1 for e in entities if (e.get("conflictProposal") or {}).get("kind") == "conflict")
    pending_by_kind["entityMembership"] = sum(
        1 for e in entities if (e.get("membershipProposal") or {}).get("kind") == "membership")
    pending_by_kind["entityPendingParents"] = sum(
        len(e.get("pendingParents") or []) for e in entities)
    snap = store.latest_snapshot()
    return {"ok": True,
            "release": ({"version": release.get("version"),
                         "publishedAt": release.get("publishedAt")}
                        if release else None),
            "entities": {"byStatus": dict(sorted(ent_status.items())),
                         "byType": dict(sorted(ent_type.items()))},
            "aliases": {"byState": dict(sorted(alias_state.items()))},
            "pendingByKind": pending_by_kind,
            "latestSnapshot": ({"_id": snap.get("_id"), "builtAt": snap.get("builtAt"),
                                "builtBy": snap.get("builtBy"),
                                "sectors": len(snap.get("sectors") or {}),
                                "digest": snap.get("digest")}) if snap else None}


def _cmd_show(db: Any, args: Any) -> dict:
    store = SectorMasterStore(db)
    key = str(args.name_or_id or "").strip()
    date = args.date or _date.today().isoformat()
    ent = store.entity(key)
    if ent is None:
        alias = store.alias(rules.normalize_name(key))
        if alias is not None and alias.get("sectorId"):
            ent = store.entity(str(alias["sectorId"]))
    if ent is None:
        norm = rules.normalize_name(key)
        for e in store.entities():
            if rules.normalize_name(e.get("name")) == norm:
                ent = e
                break
    if ent is None:
        return {"ok": False, "reason": f"未找到实体或别名: {key}"}
    sid = str(ent["_id"])
    pointing = [{"_id": a.get("_id"), "state": a.get("state"),
                 "sourceSystems": a.get("sourceSystems")}
                for a in store.aliases() if str(a.get("sectorId") or "") == sid]
    snap = store.snapshot(date) or store.latest_snapshot(up_to=date)
    sector_row = ((snap or {}).get("sectors") or {}).get(sid) or {}
    codes = [str(c) for c in sector_row.get("codes") or []]
    tree = sources.load_tree(db)
    node_info = [{"code": str(nc),
                  "n": len((((tree.get("nodes") or {}).get(str(nc)) or {})
                            .get("codes") or ())),
                  "batchDate": ((tree.get("nodes") or {}).get(str(nc)) or {})
                  .get("batchDate")}
                 for nc in (ent.get("membership") or {}).get("nodeCodes") or []]
    kpl = sources.load_kpl_themes(db)
    kpl_info = [{"themeId": str(tid),
                 "n": len((((kpl.get("themes") or {}).get(str(tid)) or {})
                           .get("codes") or ()))}
                for tid in (ent.get("membership") or {}).get("themeIds") or []]
    self_alias = store.alias(rules.normalize_name(ent.get("name")))
    return {"ok": True, "entity": ent, "aliases": pointing,
            "members": {"date": (snap or {}).get("_id"), "n": sector_row.get("n"),
                        "codes": codes[:30],
                        "truncated": len(codes) > 30},
            "crossSource": ((self_alias or {}).get("evidence") or {}).get("crossSource"),
            "treeNodes": node_info, "kplThemes": kpl_info}


# ── 写命令 ──

def _cmd_import_confirmed(db: Any, args: Any) -> dict:
    return proposals.import_confirmed(db, write=not args.dry_run,
                                      operator="legacy-confirmed")


def _cmd_propose(db: Any, args: Any) -> dict:
    return proposals.propose(db, write=not args.dry_run)


def _cmd_sheet(db: Any, args: Any) -> dict:
    return review.render_sheet(db, args.kind, out_dir=args.out)


def _cmd_import_sheet(db: Any, args: Any) -> dict:
    return review.import_sheet(db, args.file, accept_blank=args.accept_blank,
                               operator=args.operator)


def _cmd_qa(db: Any, args: Any) -> dict:
    return qa_mod.evaluate(db, args.date or _date.today().isoformat())


def _cmd_publish(db: Any, args: Any) -> dict:
    return publish_mod.publish(db, date=args.date, operator="cli")


def _cmd_build(db: Any, args: Any) -> dict:
    date = args.date or _date.today().isoformat()
    return build_snapshot(db, date, built_by="manual", force=args.force,
                          write=not args.dry_run)


def _cmd_shadow(db: Any, args: Any) -> dict:
    from backend.operations.sector_master_shadow import run_shadow
    return run_shadow(args.date)


def _cmd_dryrun(db: Any, args: Any) -> dict:
    from backend.operations.sector_master_dryrun import run_dryrun
    dates = [d.strip() for d in str(args.dates).split(",") if d.strip()]
    return run_dryrun(db, dates, args.dataset_id)


def _cmd_observe(db: Any, args: Any) -> dict:
    """切换观察期只读汇总（零写库；--json 落 data/backups/sector_master/）。"""
    from backend.operations import sector_master_observe as observe_mod
    out = observe_mod.observe(db, since=args.since, days=max(1, int(args.days or 5)))
    if getattr(args, "json", False) and out.get("ok"):
        observe_mod.save_json(out)
    return out


def _cmd_backfill(db: Any, args: Any) -> dict:
    store = SectorMasterStore(db)
    days = list(sources.trading_dates(db, start=args.from_date, end=args.to_date))
    built: list[str] = []
    skipped: list[str] = []
    failed: list[dict] = []
    for day in days:
        if store.snapshot(day) is not None and not args.force:
            skipped.append(day)
            continue
        out = build_snapshot(db, day, built_by="backfill", force=args.force)
        if out.get("ok") and out.get("written"):
            built.append(day)
        elif out.get("ok"):
            skipped.append(day)
        else:
            failed.append({"date": day, "reason": out.get("reason")})
    return {"ok": not failed, "axis": days, "built": built,
            "skipped": skipped, "failed": failed}


_COMMANDS = {
    "baseline": _cmd_baseline,
    "status": _cmd_status,
    "import-confirmed": _cmd_import_confirmed,
    "propose": _cmd_propose,
    "sheet": _cmd_sheet,
    "import": _cmd_import_sheet,
    "qa": _cmd_qa,
    "publish": _cmd_publish,
    "build": _cmd_build,
    "shadow": _cmd_shadow,
    "dryrun": _cmd_dryrun,
    "backfill": _cmd_backfill,
    "show": _cmd_show,
    "observe": _cmd_observe,
}


def _build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="sector_master",
                                 description="板块主数据治理链命令行")
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("baseline", help="只读：基线指标")
    p.add_argument("--since", default="2026-12-01", help="名字窗口起点")
    p.add_argument("--date", default=None, help="窗口终点与试盘归属日期")
    sub.add_parser("status", help="只读：发布版本、状态计数、待审计数、最新快照")
    p = sub.add_parser("import-confirmed", help="已确认项导入")
    p.add_argument("--dry-run", action="store_true", help="只算计划不落库")
    p = sub.add_parser("propose", help="生成待审提案")
    p.add_argument("--dry-run", action="store_true", help="只算计划不落库")
    p = sub.add_parser("sheet", help="渲染评审表")
    p.add_argument("--kind", required=True, choices=list(review.SHEET_KINDS))
    p.add_argument("--out", default=None, help="输出目录（默认仓库根 tmp/sector_master）")
    p = sub.add_parser("import", help="导入评审表裁决")
    p.add_argument("--file", required=True, help="评审表 Markdown 路径")
    p.add_argument("--accept-blank", action="store_true", help="留空按同意处理")
    p.add_argument("--operator", default="user", help="操作人")
    p = sub.add_parser("qa", help="质检门禁评估")
    p.add_argument("--date", default=None, help="快照日（默认今天）")
    p = sub.add_parser("publish", help="质检全过后发版")
    p.add_argument("--date", default=None, help="快照日（默认今天）")
    p = sub.add_parser("build", help="构建当日快照")
    p.add_argument("--date", default=None, help="快照日（默认今天）")
    p.add_argument("--force", action="store_true", help="替换当日旧档")
    p.add_argument("--dry-run", action="store_true", help="只算不落库")
    p = sub.add_parser("shadow", help="只读：legacy vs master 影子对比（落备份目录）")
    p = sub.add_parser("dryrun", help="只读：master 链收盘档回放 diff（生产档作 legacy 基线）")
    p.add_argument("--dates", required=True, help="逗号分隔交易日（回填范围内已建快照的日期）")
    p.add_argument("--dataset-id", default="dragonboard_live")
    p.add_argument("--date", default=None, help="对比日（默认今天）")
    p = sub.add_parser("backfill", help="按交易日轴逐日回填补档")
    p.add_argument("--from", dest="from_date", required=True, help="起始日期")
    p.add_argument("--to", dest="to_date", default=None, help="结束日期")
    p.add_argument("--force", action="store_true", help="重写已有档")
    p = sub.add_parser("show", help="实体详情：别名、成员、来源交叉读数")
    p.add_argument("name_or_id")
    p.add_argument("--date", default=None, help="成员日期（默认今天）")
    p = sub.add_parser("observe", help="只读：master 切换观察期逐日披露（signals 只陈述事实）")
    p.add_argument("--since", default=None,
                   help="观察起点（缺省自动侦测收盘节点档最早 master 档；侦测不到非零退出）")
    p.add_argument("--days", type=int, default=5, help="观察交易日数（默认 5）")
    p.add_argument("--json", action="store_true", help="结果落 data/backups/sector_master/")
    return ap


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    out = _COMMANDS[args.command](_get_db(), args)
    _print_json(out)
    return 0 if bool(out.get("ok", True)) else 1


if __name__ == "__main__":
    sys.exit(main())
