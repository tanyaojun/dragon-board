# -*- coding: utf-8 -*-
"""板块主数据实体与别名文档的构造、并入与父子结构维护。

文档形状：实体 sector_master（_id=sm-NNNN）、别名
sector_master_alias（_id=归一名）。本模块只负责文档形状、引用改指与审计，
不做名字提案、不算成员。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from backend.analysis.theme import sector_master_rules as rules
from backend.services.theme.sector_master.store import SectorMasterStore

# policy → confidence 缺省（与成员定源规则的置信语义一致；none 为事件/风格桶）
_CONFIDENCE_BY_POLICY = {
    "tree_node": "strong",
    "children_union": "strong",
    "kpl_theme": "strong",
    "tag_cooccurrence": "weak",
}


def now_iso() -> str:
    """本地时间 ISO 串（秒级），createdAt/decidedAt 等时间戳统一口径。"""
    return datetime.now().isoformat(timespec="seconds")


def _sorted_str(values: Any) -> list[str]:
    """去重去空后的字符串升序列表（引用 id / 名称字段的统一形状）。"""
    return sorted({str(v).strip() for v in (values or ()) if str(v).strip()})


def new_entity(store: SectorMasterStore, *, name: str, type: str, status: str = "active",
               policy: str = "none", node_codes: Any = (), dropped_node_codes: Any = (),
               theme_ids: Any = (), tag_names: Any = (), window_days: int = 60,
               parents: Any = (), children: Any = (), source_names: dict | None = None,
               confidence: str | None = None, reviewed: bool = False,
               decided_by: str = "system", note: str = "") -> dict:
    """构造实体文档并落库：_id 顺序分配，membership 按 policy 记成员定源。

    confidence 缺省按 policy 取 strong/weak/none；droppedNodeCodes 为产业树同名
    落选节点的备查字段（不参与成员计算），仅非空时写入。"""
    now = now_iso()
    norm = rules.normalize_name(name) or str(name or "").strip()
    policy = str(policy or "none")
    membership: dict[str, Any] = {
        "policy": policy,
        "nodeCodes": _sorted_str(node_codes),
        "themeIds": _sorted_str(theme_ids),
        "tagNames": sorted({rules.normalize_name(t) for t in (tag_names or ())
                            if rules.normalize_name(t)}),
        "windowDays": int(window_days),
        "confidence": confidence if confidence is not None
        else _CONFIDENCE_BY_POLICY.get(policy, "none"),
        "reviewed": bool(reviewed),
        "decidedBy": decided_by,
        "decidedAt": now,
    }
    dropped = [c for c in _sorted_str(dropped_node_codes)
               if c not in set(membership["nodeCodes"])]
    if dropped:
        membership["droppedNodeCodes"] = dropped
    doc = {
        "_id": store.next_sector_id(),
        "name": norm,
        "type": str(type or ""),
        "status": str(status or "active"),
        "parents": _sorted_str(parents),
        "children": _sorted_str(children),
        "membership": membership,
        "sourceNames": {str(k): sorted({str(v) for v in (vals or ()) if str(v).strip()})
                        for k, vals in sorted((source_names or {}).items())},
        "createdAt": now,
        "updatedAt": now,
        "decidedBy": decided_by,
        "decidedAt": now,
        "note": str(note or ""),
    }
    store.upsert_entity(doc)
    return doc


def new_alias(store: SectorMasterStore, *, name: str, sector_id: str,
              state: str = "active", source_systems: Any = (), raw_names: Any = (),
              match_type: str = "exact", confidence: str = "confirmed",
              proposal: dict | None = None, decided_by: str = "system",
              note: str = "") -> dict:
    """构造别名文档并落库：_id 为归一名，name 保留原始写法。

    occurrences/firstSeen/lastSeen 为出现次数与首末次出现（注册时无出现数据，
    置空待补）。"""
    now = now_iso()
    raw = str(name or "").strip()
    norm = rules.normalize_name(raw) or raw
    raws = [raw]
    for item in (raw_names or ()):
        item = str(item).strip()
        if item and item not in raws:
            raws.append(item)
    doc = {
        "_id": norm,
        "name": raw,
        "rawNames": raws,
        "sectorId": str(sector_id or ""),
        "sourceSystems": _sorted_str(source_systems),
        "occurrences": {},
        "firstSeen": None,
        "lastSeen": None,
        "matchType": str(match_type or "exact"),
        "confidence": str(confidence or "confirmed"),
        "state": str(state or "active"),
        "proposal": proposal,
        "evidence": {},
        "decidedBy": decided_by,
        "decidedAt": now,
        "note": str(note or ""),
    }
    store.upsert_alias(doc)
    return doc


def merge_entity(store: SectorMasterStore, src: dict, dst: dict, *,
                 operator: str = "system") -> dict:
    """源实体并入目标实体：成员引用、父子边与别名指向统一改指，源实体退役。

    目标类型重算：恰好 1 个节点且无子实体 → industry，否则 coarse；coarse 且
    有节点时成员定源为 children_union，单节点 industry 为 tree_node。目标原为
    pending 且无冲突提案、并入了成员定义时转 active（定义已齐，不再待定），
    其「成员待定」提案随之作废。"""
    now = now_iso()
    src_id = str((src or {}).get("_id") or "")
    dst_id = str((dst or {}).get("_id") or "")
    if not src_id or not dst_id or src_id == dst_id:
        return dict(dst or {})
    src = dict(store.entity(src_id) or src or {})
    dst = dict(store.entity(dst_id) or dst or {})
    src_membership = dict(src.get("membership") or {})
    dst_membership = dict(dst.get("membership") or {})
    dst_membership["nodeCodes"] = sorted(
        {str(c) for c in dst_membership.get("nodeCodes") or [] if str(c).strip()}
        | {str(c) for c in src_membership.get("nodeCodes") or [] if str(c).strip()})
    dst_membership["themeIds"] = sorted(
        {str(t) for t in dst_membership.get("themeIds") or [] if str(t).strip()}
        | {str(t) for t in src_membership.get("themeIds") or [] if str(t).strip()})
    parents = ({str(p) for p in dst.get("parents") or []}
               | {str(p) for p in src.get("parents") or []}) - {src_id, dst_id}
    children = ({str(c) for c in dst.get("children") or []}
                | {str(c) for c in src.get("children") or []}) - {src_id, dst_id}
    dst["parents"] = sorted(parents)
    dst["children"] = sorted(children)
    node_n = len(dst_membership["nodeCodes"])
    dst["type"] = "industry" if node_n == 1 and not children else "coarse"
    if node_n:
        dst_membership["policy"] = ("tree_node" if dst["type"] == "industry"
                                    else "children_union")
    elif dst_membership["themeIds"]:
        dst_membership["policy"] = "kpl_theme"    # 只有题材来源：按题材定成员，不出空成员实体
    dst["membership"] = dst_membership
    if (dst.get("status") == "pending" and not dst.get("conflictProposal")
            and (node_n or dst_membership.get("themeIds"))):
        dst["status"] = "active"
    if (node_n or dst_membership.get("themeIds")) and (
            dst.get("membershipProposal") or {}).get("kind") == "membership":
        dst["membershipProposal"] = None
    dst["updatedAt"] = now
    dst["decidedBy"] = operator
    dst["decidedAt"] = now
    before = {"name": src.get("name"), "type": src.get("type"),
              "status": src.get("status"),
              "nodeCodes": src_membership.get("nodeCodes") or []}
    src["status"] = "retired"
    src["mergedInto"] = dst_id
    src["updatedAt"] = now
    src["decidedBy"] = operator
    src["decidedAt"] = now
    store.upsert_entity(src)
    for alias_doc in store.aliases():
        if str(alias_doc.get("sectorId") or "") == src_id:
            moved = dict(alias_doc)
            moved["sectorId"] = dst_id
            store.upsert_alias(moved)
    for other in store.entities():
        oid = str(other.get("_id") or "")
        if oid in (src_id, dst_id):
            continue
        old_parents = {str(p) for p in other.get("parents") or []}
        old_children = {str(c) for c in other.get("children") or []}
        if src_id not in old_parents and src_id not in old_children:
            continue
        new_parents = (old_parents - {src_id}) | ({dst_id} if src_id in old_parents else set())
        new_children = (old_children - {src_id}) | ({dst_id} if src_id in old_children else set())
        updated = dict(other)
        updated["parents"] = sorted(new_parents)
        updated["children"] = sorted(new_children)
        updated["updatedAt"] = now
        store.upsert_entity(updated)
    store.audit("merge_entity", target=src_id, before=before,
                after={"mergedInto": dst_id, "status": "retired"}, operator=operator)
    store.upsert_entity(dst)
    return dst


def refresh_children(store: SectorMasterStore) -> None:
    """重算全部 coarse 实体的 children：parents 含该 coarse 的非退役实体 id 列表。"""
    entities = store.entities()
    parent_sets = {str(e.get("_id") or ""): {str(p) for p in e.get("parents") or []}
                   for e in entities}
    status_by = {str(e.get("_id") or ""): str(e.get("status") or "") for e in entities}
    for coarse in entities:
        cid = str(coarse.get("_id") or "")
        if not cid or coarse.get("type") != "coarse" or status_by.get(cid) == "retired":
            continue
        kids = sorted(eid for eid, ps in parent_sets.items()
                      if eid != cid and cid in ps and status_by.get(eid) != "retired")
        if kids != [str(c) for c in coarse.get("children") or []]:
            doc = dict(coarse)
            doc["children"] = kids
            doc["updatedAt"] = now_iso()
            store.upsert_entity(doc)
