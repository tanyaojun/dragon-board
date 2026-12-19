# -*- coding: utf-8 -*-
"""板块主数据按日成员快照构建。

原料只读：active 实体 + 发布版本 + 来源镜像（产业树、KPL 题材、涨停池标签、
名字全集近 20 个交易日）。成员定源与主归属规则单源在 rules；写入语义：
历史日档一经写入不改写，显式 force 才替换并留审计。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from backend.analysis.theme import sector_master_rules as rules
from backend.services.theme.sector_master import sources
from backend.services.theme.sector_master.store import SectorMasterStore

UNIVERSE_DAYS = 20        # 名字全集统计窗口（交易日数）
TAG_WINDOW_DAYS = 60      # 标签共现日档窗口（与弱成员判据同窗）
STALE_TREE_MAX_DAYS = 7   # 产业树节点批次落后阈值（交易日数）


def build_snapshot(db: Any, date: str, *, built_by: str = "manual", static_basis: bool = False,
                   force: bool = False, write: bool = True,
                   trading_days: list[str] | None = None) -> dict:
    """构建 date 的按日成员快照（可选落库），返回构建摘要。

    membership 未设 policy 的实体视同 none，不进 sectors。write=False 只计算
    不落库；write=True 且当日档不存在才写入（历史档不改写），已存在且未
    force 时返回 reason="exists"；force=True 替换旧档并写审计（before 记旧
    digest，after 记新 digest）。读库/构建异常返回 {"ok": False, "reason": …}
    且不落库。
    """
    date = str(date or "").strip()
    if not date:
        return {"ok": False, "reason": "missing_date"}
    try:
        store = SectorMasterStore(db)
        entities = store.entities(status="active")
        release = store.release()
        active_alias_names = {str(a.get("_id") or "") for a in store.aliases(state="active")}
        tree = sources.load_tree(db)
        kpl = sources.load_kpl_themes(db)
        tag_errors: dict[str, str] = {}
        tag_days = _tag_days(db, date, errors=tag_errors)
        universe = sources.load_name_universe(db, since="", days=UNIVERSE_DAYS, up_to=date)
        axis_errors: dict[str, str] = {}
        if trading_days is not None:
            axis = [str(d) for d in trading_days]
        else:
            axis_src = sources.trading_dates(db, end=date)
            axis = list(axis_src)
            axis_errors.update(axis_src.errors)
        source_errors: dict[str, str] = {}
        for errs in (tree.get("errors"), kpl.get("errors"), universe.get("errors"),
                     tag_errors, axis_errors):
            source_errors.update(errs or {})
    except Exception as exc:  # noqa: BLE001 — 读库异常不静默：结构化返回且不落库
        return {"ok": False, "reason": f"read_failed: {type(exc).__name__}"}
    try:
        return _assemble(store, date, entities=entities, release=release,
                         active_alias_names=active_alias_names, tree=tree, kpl=kpl,
                         tag_days=tag_days, universe=universe, axis=axis,
                         source_errors=source_errors, built_by=built_by,
                         static_basis=static_basis, force=force, write=write)
    except Exception as exc:  # noqa: BLE001 — 构建异常不静默：结构化返回且不落库
        return {"ok": False, "reason": f"build_failed: {type(exc).__name__}"}


def _tag_days(db: Any, date: str, errors: dict[str, str] | None = None) -> list[dict]:
    """标签共现日档原料：涨停池标签档 ∪ 涨停打标分组档（同一日合并、标签归一）。

    errors 给定时收集两个来源集合的读失败记录（集合 → 异常类型名）。
    """
    merged: dict[str, dict[str, set[str]]] = {}
    source_errors: dict[str, str] = {}
    tag_rows = sources.load_tag_groups(db, days=TAG_WINDOW_DAYS, up_to=date)
    source_errors.update(tag_rows.errors)
    for row in tag_rows:
        for tag, codes in (row.get("tags") or {}).items():
            bucket = merged.setdefault(str(row.get("date")), {})
            bucket.setdefault(rules.normalize_name(tag), set()).update(codes)
    daban_rows = sources.load_daban_groups(db, days=TAG_WINDOW_DAYS, up_to=date)
    source_errors.update(daban_rows.errors)
    for row in daban_rows:
        for group, codes in (row.get("groups") or {}).items():
            bucket = merged.setdefault(str(row.get("date")), {})
            bucket.setdefault(rules.normalize_name(group), set()).update(codes)
    if errors is not None:
        errors.update(source_errors)
    return [{"date": day, "tags": merged[day]} for day in sorted(merged)]


def label_sample(db: Any, date: str, errors: dict[str, str] | None = None) -> dict[str, dict]:
    """标签共现成员样本——与 tag_cooccurrence 成员定源同一原料、同一窗口：
    {归一标签: {"days": 出现日数, "codes": {code…}}}。评审证据按它出数，保证
    「证据里的成员数」就是「同意后实体拿到的成员数」。errors 给定时收集样本
    来源集合的读失败记录。"""
    out: dict[str, dict] = {}
    day_errors: dict[str, str] = {}
    for day in _tag_days(db, date, errors=day_errors):
        for tag, codes in (day.get("tags") or {}).items():
            row = out.setdefault(str(tag), {"days": 0, "codes": set()})
            row["days"] += 1
            row["codes"].update(str(c) for c in codes)
    if errors is not None:
        errors.update(day_errors)
    return out


def _assemble(store: SectorMasterStore, date: str, *, entities: list[dict],
              release: dict | None, active_alias_names: set[str], tree: dict, kpl: dict,
              tag_days: list[dict], universe: dict, axis: list[str],
              source_errors: dict[str, str], built_by: str,
              static_basis: bool, force: bool, write: bool) -> dict:
    """由已读原料装配快照（含写入语义与摘要返回）。"""
    version = str((release or {}).get("version") or "draft")
    entity_by_id = {str(e.get("_id")): e for e in entities if e.get("_id")}
    tree_all = tree.get("nodes") or {}
    # 同名产业树节点的落选者不属主数据：不提供成分，引用它的实体记入 qa.duplicateNodeRefs
    dropped_names = {str(row["code"]): name for name, rows in (tree.get("duplicates") or {}).items()
                     for row in rows if not row.get("chosen")}
    tree_nodes = {code: {"codes": n.get("codes") or set(), "batchDate": n.get("batchDate")}
                  for code, n in tree_all.items() if code not in dropped_names}
    kpl_map = {tid: {"codes": t.get("codes") or set()}
               for tid, t in (kpl.get("themes") or {}).items()}
    tag_counts: dict[str, dict[str, int]] = {}
    for day in tag_days:
        for tag, codes in (day.get("tags") or {}).items():
            bucket = tag_counts.setdefault(str(tag), {})
            for code in codes:
                bucket[code] = bucket.get(code, 0) + 1
    tag_window = None
    if tag_days:
        tag_window = {"from": tag_days[0].get("date"), "to": tag_days[-1].get("date")}

    sectors: dict[str, dict] = {}
    missing_refs: dict[str, list[str]] = {}
    duplicate_refs: dict[str, dict[str, list[str]]] = {}
    for e in entities:
        membership = e.get("membership") or {}
        policy = str(membership.get("policy") or "")
        if not policy or policy == "none":
            continue  # 事件/风格桶与未定源实体不进成员快照
        sid = str(e["_id"])
        node_codes = [str(x) for x in membership.get("nodeCodes") or []]
        for node_code in node_codes:
            if node_code in dropped_names:
                duplicate_refs.setdefault(sid, {}).setdefault(
                    dropped_names[node_code], []).append(node_code)
        result = rules.entity_members(
            policy,
            node_codes=node_codes,
            theme_ids=[str(x) for x in membership.get("themeIds") or []],
            tag_names=[rules.normalize_name(x) for x in membership.get("tagNames") or []],
            window_days=int(membership.get("windowDays") or TAG_WINDOW_DAYS),
            tree_nodes=tree_nodes, kpl_themes=kpl_map, tag_counts=tag_counts)
        codes = sorted(result["codes"])
        sectors[sid] = {"codes": codes, "n": len(codes), "policy": policy,
                        "confidence": result["confidence"], "basisDate": result["basisDate"]}
        if result["missing"]:
            missing_refs[sid] = result["missing"]

    claims: dict[str, set[str]] = {}
    for e in entities:
        if e.get("type") not in ("industry", "coarse"):
            continue
        for node_code in (e.get("membership") or {}).get("nodeCodes") or []:
            code = str(node_code)
            if code not in dropped_names:
                claims.setdefault(code, set()).add(str(e["_id"]))
    node_entity, conflicts = rules.resolve_node_entities(claims, entity_by_id)
    ordered_nodes = [(code, tree_nodes.get(code, {}).get("codes") or set())
                     for code in tree.get("order") or []]
    primary = rules.primary_attribution(ordered_nodes, node_entity, entity_by_id)

    unresolved: list[dict] = []
    for name, info in sorted((universe.get("names") or {}).items()):
        if name in active_alias_names:
            continue
        if not info.get("dates") and info.get("afterUpTo"):
            continue  # 有日期的出现全在快照日之后：不属于该日的未解析面
        unresolved.append({"name": name,
                           "sourceSystems": sorted((info.get("systems") or {}).keys())})

    # 被引用节点的批次表：产业树里已不存在的被引用节点记 None（时效不可考）
    node_batches = tree.get("batches") or {}
    qa = {"staleTreeNodes": rules.stale_tree_nodes(
              {code: node_batches.get(code) for code in sorted(claims)},
              axis, date, max_days=STALE_TREE_MAX_DAYS),
          "emptySectors": sorted(sid for sid, s in sectors.items() if s["n"] == 0),
          "missingRefs": {sid: missing_refs[sid] for sid in sorted(missing_refs)},
          "duplicateNodeRefs": [{"sectorId": sid, "name": name, "nodeCodes": sorted(codes)}
                                for sid, names in sorted(duplicate_refs.items())
                                for name, codes in sorted(names.items())]}
    basis = {"treeBatch": tree.get("latestBatch"),
             "treeBatches": dict(tree.get("batches") or {}),
             "kplRefreshedAt": kpl.get("refreshedAt"),
             "tagWindow": tag_window,
             "backfill": built_by == "backfill",
             "staticBasis": bool(static_basis or built_by in ("lazy", "backfill")),
             # 来源读失败记录（集合 → 异常类型名）：部分来源失败时快照照写，
             # 失败原因随档落库，不静默变「空成员」
             "sourceErrors": dict(sorted(source_errors.items()))}
    digest = rules.snapshot_digest(sectors)
    doc = {"_id": date, "version": version,
           "builtAt": datetime.now().isoformat(timespec="seconds"),
           "builtBy": built_by, "basis": basis, "sectors": sectors,
           "primary": primary, "unresolvedNames": unresolved, "qa": qa, "digest": digest}
    summary = {"ok": True, "date": date, "version": version, "written": False,
               "sectors": len(sectors), "codes": len(primary),
               "sectorSizes": {sid: s["n"] for sid, s in sectors.items()},
               "kplRefreshedAt": kpl.get("refreshedAt"),
               "unresolved": len(unresolved), "digest": digest,
               "nodeEntityConflicts": conflicts, "qa": qa,
               "sourceErrors": basis["sourceErrors"]}
    if not write:
        return summary
    existing = store.snapshot(date)
    if existing is None:
        store.write_snapshot(doc)
        store.audit("build_snapshot", target=date, after={"digest": digest},
                    operator=built_by)
    elif force:
        store.replace_snapshot(doc)
        store.audit("rebuild_snapshot", target=date,
                    before={"digest": existing.get("digest")},
                    after={"digest": digest}, operator=built_by)
    else:
        summary["reason"] = "exists"
        return summary
    store.reset()   # 快照写入后清解析器缓存，读口立即读到新档
    summary["written"] = True
    return summary
