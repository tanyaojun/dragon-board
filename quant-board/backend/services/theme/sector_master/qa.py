# -*- coding: utf-8 -*-
"""板块主数据质检门禁：发布前的只读评估。

门：解析率（按出现次数加权 ≤2%）、一名多实体冲突、成员规模、跨来源成员差异、
同名节点择一、来源时效、快照可复现。当日无快照时以不落库口径现算
size/freshness 原料，reproducible 如实记缺档。
"""
from __future__ import annotations

from collections import Counter
from datetime import date as _date
from typing import Any

from backend.analysis.theme import sector_master_rules as rules
from backend.services.theme.sector_master import builder
from backend.services.theme.sector_master import sources
from backend.services.theme.sector_master.store import SectorMasterStore

_RESOLUTION_MAX_RATIO = 0.02   # 加权未解析占比门限
_SIZE_MIN = 5                  # 成员规模下限（越界须评审结论）
_SIZE_MAX = 500                # 成员规模上限（越界须评审结论）
_KPL_MAX_TRAILING_DAYS = 1     # KPL 成分刷新距快照日的交易日上限


def evaluate(db: Any, date: str, *, trading_days: list[str] | None = None) -> dict:
    """评估七道门；返回 {ok, date, pass, gates, summary}。"""
    date = str(date or "").strip()
    if not date:
        return {"ok": False, "reason": "missing_date"}
    try:
        gates = _gates(db, date, trading_days)
    except Exception as exc:  # noqa: BLE001 — 质检异常结构化返回，不静默
        return {"ok": False, "reason": f"evaluate_failed: {type(exc).__name__}"}
    passed = all(bool(g.get("pass")) for g in gates.values())
    return {"ok": True, "date": date, "pass": passed, "gates": gates,
            "summary": _summary(gates)}


def _gates(db: Any, date: str, trading_days: list[str] | None) -> dict:
    store = SectorMasterStore(db)
    entities = store.entities()
    entity_by_id = {str(e["_id"]): e for e in entities}
    alias_list = store.aliases()
    aliases = {str(a["_id"]): a for a in alias_list}
    snap = store.snapshot(date)
    axis = ([str(d) for d in trading_days] if trading_days is not None
            else list(sources.trading_dates(db, end=date)))
    computed = None
    if snap is None:
        computed = _computed_view(db, date, axis)
    return {
        "resolution": _gate_resolution(db, date, aliases, entity_by_id),
        "alias_conflict": _gate_alias_conflict(alias_list, entities),
        "size": _gate_size(snap, computed, entity_by_id),
        "cross_source": _gate_cross_source(aliases, alias_list, entities),
        "node_choice": _gate_node_choice(db, entities),
        "freshness": _gate_freshness(snap, computed, date, axis),
        "reproducible": _gate_reproducible(db, date, trading_days),
    }


def _gate_resolution(db: Any, date: str, aliases: dict, entity_by_id: dict) -> dict:
    """解析率：名字全集按各体系出现次数之和加权，未解析占比 ≤2%。

    已裁决忽略（rejected）单列：不进分母也不进未解析，名单单独列出。
    """
    universe = sources.load_name_universe(db, since="", days=builder.UNIVERSE_DAYS,
                                          up_to=date)
    denominator = resolved = rejected = unresolved = 0
    names: list[dict] = []
    rejected_names: list[str] = []
    for name, info in sorted((universe.get("names") or {}).items()):
        if info.get("afterUpTo") and not info.get("dates"):
            continue    # 有日期的出现全在快照日之后：不属于该日的名字面
        weight = sum(int(v) for v in (info.get("systems") or {}).values())
        alias = aliases.get(name)
        if alias is not None and alias.get("state") == "rejected":
            rejected += weight    # 已裁决忽略：单列，不进分母与未解析
            rejected_names.append(name)
            continue
        denominator += weight
        target = entity_by_id.get(str((alias or {}).get("sectorId") or ""))
        if (alias is not None and alias.get("state") == "active"
                and target is not None and target.get("status") == "active"):
            resolved += weight
            continue
        unresolved += weight
        names.append({"name": name,
                      "sourceSystems": sorted((info.get("systems") or {}).keys())})
    ratio = (unresolved / denominator) if denominator else 0.0
    return {"pass": ratio <= _RESOLUTION_MAX_RATIO, "denominator": denominator,
            "resolved": resolved, "rejected": rejected,
            "rejectedNames": rejected_names, "unresolved": unresolved,
            "ratio": round(ratio, 4), "names": names}


def _gate_alias_conflict(alias_list: list[dict], entities: list[dict]) -> dict:
    """一名多实体冲突：同一归一名下 ≥2 个非 rejected 别名 / 非 retired 实体 = 0。"""
    alias_counts: Counter = Counter()
    for a in alias_list:
        if a.get("state") != "rejected":
            alias_counts[str(a.get("_id") or "")] += 1
    entity_counts: Counter = Counter()
    for e in entities:
        if e.get("status") != "retired":
            entity_counts[rules.normalize_name(e.get("name"))] += 1
    alias_names = sorted(n for n, c in alias_counts.items() if n and c >= 2)
    entity_names = sorted(n for n, c in entity_counts.items() if n and c >= 2)
    return {"pass": not alias_names and not entity_names,
            "aliasNames": alias_names, "entityNames": entity_names}


def _gate_size(snap: dict | None, computed: dict | None, entity_by_id: dict) -> dict:
    """成员规模：快照成员数越界且无评审结论（membership.reviewed）的实体。"""
    source = snap if snap is not None else (computed or {})
    violations: list[dict] = []
    for sid in sorted(source.get("sectors") or {}):
        n = int((source.get("sectors", {}).get(sid) or {}).get("n") or 0)
        if _SIZE_MIN <= n <= _SIZE_MAX:
            continue
        ent = entity_by_id.get(sid) or {}
        if (ent.get("membership") or {}).get("reviewed"):
            continue
        violations.append({"sectorId": sid, "name": ent.get("name"), "n": n})
    return {"pass": not violations, "violations": violations}


def _gate_cross_source(aliases: dict, alias_list: list[dict],
                       entities: list[dict]) -> dict:
    """跨来源成员差异：必须裁决的冲突数 = 0；同名树/KPL 差异只读备查全列。"""
    must: list[dict] = []
    for e in entities:
        if (e.get("status") == "pending"
                and (e.get("conflictProposal") or {}).get("kind") == "conflict"):
            must.append({"sectorId": str(e["_id"]), "name": e.get("name")})
    for a in alias_list:
        if (a.get("state") == "pending"
                and (a.get("proposal") or {}).get("kind") == "conflict"):
            must.append({"alias": str(a["_id"])})
    readonly: list[dict] = []
    for e in entities:
        cross = (((aliases.get(rules.normalize_name(e.get("name"))) or {})
                  .get("evidence")) or {}).get("crossSource") or {}
        ratio = cross.get("diffRatio")
        if isinstance(ratio, (int, float)):    # 差异读数全量列出（未决项才进门）
            readonly.append({"sectorId": str(e["_id"]), "name": e.get("name"),
                             "treeN": cross.get("treeN"), "kplN": cross.get("kplN"),
                             "diffRatio": ratio})
    return {"pass": not must, "mustAdjudicate": must, "readonly": readonly}


def _gate_node_choice(db: Any, entities: list[dict]) -> dict:
    """同名节点择一：active/pending 实体引用落选节点 = 0。"""
    tree = sources.load_tree(db)
    _chosen, dropped_map = rules.pick_node_per_name(tree.get("nodes") or {})
    dropped = {str(c) for codes in dropped_map.values() for c in codes}
    violations: list[dict] = []
    for e in entities:
        if e.get("status") not in ("active", "pending"):
            continue
        node_codes = [str(c) for c in (e.get("membership") or {}).get("nodeCodes") or []]
        bad = sorted({c for c in node_codes if c in dropped})
        if bad:
            violations.append({"sectorId": str(e["_id"]), "name": e.get("name"),
                               "nodeCodes": bad})
    return {"pass": not violations, "violations": violations}


def _gate_freshness(snap: dict | None, computed: dict | None, date: str,
                    axis: list[str]) -> dict:
    """来源时效：被引用节点批次落后 >7 交易日 = 0 且无时效不可考节点；KPL 成分刷新距
    快照日 ≤1 交易日。"""
    source = snap if snap is not None else (computed or {})
    qa_block = source.get("qa") or {}
    stale = [row for row in qa_block.get("staleTreeNodes") or []
             if row.get("ageDays") is not None]
    unknowable = [row for row in qa_block.get("staleTreeNodes") or []
                  if row.get("ageDays") is None]
    refreshed = (source.get("basis") or {}).get("kplRefreshedAt")
    kpl_ok = True
    kpl_reason = None
    distance = None
    if not refreshed:
        kpl_ok = False
        kpl_reason = "kpl_refresh_missing"
    elif axis:
        distance = len([d for d in axis if str(d) > str(refreshed)])
        kpl_ok = distance <= _KPL_MAX_TRAILING_DAYS
    else:
        try:
            distance = (_date.fromisoformat(date)
                        - _date.fromisoformat(str(refreshed))).days
        except ValueError:
            distance = None
        if distance is None:
            kpl_ok = False
            kpl_reason = "kpl_refresh_unparsable"
        else:
            kpl_ok = distance <= _KPL_MAX_TRAILING_DAYS
    return {"pass": not stale and not unknowable and kpl_ok, "staleNodes": stale,
            "unknowableNodes": unknowable, "kplRefreshedAt": refreshed,
            "kplTrailingDays": distance, "kplReason": kpl_reason}


def _gate_reproducible(db: Any, date: str, trading_days: list[str] | None) -> dict:
    """快照可复现：同输入重建的 digest 与已存快照一致；无档如实记缺。"""
    stored = SectorMasterStore(db).snapshot(date)
    if stored is None:
        return {"pass": False, "reason": "snapshot_missing"}
    rebuilt = builder.build_snapshot(db, date, write=False, trading_days=trading_days)
    if not rebuilt.get("ok"):
        return {"pass": False, "reason": str(rebuilt.get("reason") or "build_failed")}
    same = rebuilt.get("digest") == stored.get("digest")
    return {"pass": same, "reason": None if same else "digest_mismatch",
            "storedDigest": stored.get("digest"),
            "rebuiltDigest": rebuilt.get("digest")}


def _computed_view(db: Any, date: str, axis: list[str]) -> dict:
    """当日无快照时用构建器按同口径现算（不落库）规模与时效原料，不另写一套装配。"""
    built = builder.build_snapshot(db, date, write=False, trading_days=axis)
    if not built.get("ok"):
        return {"sectors": {}, "qa": {"staleTreeNodes": []}, "basis": {},
                "reason": built.get("reason")}
    return {"sectors": {sid: {"n": n} for sid, n in (built.get("sectorSizes") or {}).items()},
            "qa": built.get("qa") or {},
            "basis": {"kplRefreshedAt": built.get("kplRefreshedAt")}}


def _summary(gates: dict) -> dict:
    resolution = gates.get("resolution") or {}
    conflict = gates.get("alias_conflict") or {}
    freshness = gates.get("freshness") or {}
    return {"unresolved": resolution.get("unresolved"),
            "denominator": resolution.get("denominator"),
            "unresolvedRatio": resolution.get("ratio"),
            "aliasNameConflicts": len(conflict.get("aliasNames") or []),
            "entityNameConflicts": len(conflict.get("entityNames") or []),
            "sizeViolations": len((gates.get("size") or {}).get("violations") or []),
            "mustAdjudicate": len((gates.get("cross_source") or {})
                                  .get("mustAdjudicate") or []),
            "nodeChoiceViolations": len((gates.get("node_choice") or {})
                                        .get("violations") or []),
            "staleNodes": len(freshness.get("staleNodes") or []),
            "unknowableNodes": len(freshness.get("unknowableNodes") or []),
            "kplRefreshedAt": freshness.get("kplRefreshedAt")}
