# -*- coding: utf-8 -*-
"""板块主数据提案链：已确认项导入与离线提案生成。

import_confirmed 把既有裁决（三张对照表 manual 行、ROOT_ALIAS_SEED、事件桶停用
词、治理层父子边）按固定顺序落为主数据，幂等可重放；propose 扫描名字全集为
未收录名产出 pending 提案，并给实体登记层级与节点漂移类提案。机器建议只作提
案，一律不直接生效。
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Any

from backend.analysis.hotlist.theme_event_digest import NOT_A_THEME
from backend.analysis.theme import sector_master_rules as rules
from backend.operations.sector_industry_map import COLLECTION as COL_SECTOR_MAP
from backend.operations.sector_industry_map import EXCLUDE_BOARDS
from backend.services.jev.jiuyan_industry_root import COLLECTION as COL_ROOT_MAP
from backend.services.jev.jiuyan_industry_root import ROOT_ALIAS_SEED, VOTE_EXCLUDE
from backend.services.theme import dict_governance
from backend.services.theme.industry_alias import COLLECTION as COL_THEME_MAP
from backend.services.theme.industry_alias import EXCLUDE_WORDS
from backend.services.theme.sector_master import builder
from backend.services.theme.sector_master import documents
from backend.services.theme.sector_master import sources
from backend.services.theme.sector_master.store import (
    COLLECTION_ALIAS,
    COLLECTION_AUDIT,
    COLLECTION_MASTER,
    COLLECTION_SNAPSHOT,
    SectorMasterStore,
)

_COMPOSITE_SEP = re.compile(r"[、，,/]")
_UNIVERSE_DAYS = 20
_TAG_WINDOW_DAYS = 60
_SYSTEM_BY_SOURCE_KEY = {"jiuyan": "tree", "kplTheme": "kpl_theme",
                         "actionGroup": "label_group"}
_SHADOW_COLLECTIONS = (COLLECTION_MASTER, COLLECTION_ALIAS, COLLECTION_SNAPSHOT,
                       COLLECTION_AUDIT)


class _MemCol:
    """内存集合（dry-run 影子库写通道，读写接口与假集合同形）。"""

    def __init__(self, docs: Any = ()) -> None:
        self.docs = [dict(d) for d in docs]

    def find(self, q: Any = None, proj: Any = None) -> list:
        return [dict(d) for d in self.docs]

    def find_one(self, q: dict) -> dict | None:
        for d in self.docs:
            if all(d.get(k) == v for k, v in (q or {}).items()):
                return dict(d)
        return None

    def insert_one(self, doc: dict) -> None:
        self.docs.append(dict(doc))

    def replace_one(self, q: dict, doc: dict, upsert: bool = False) -> None:
        for i, d in enumerate(self.docs):
            if all(d.get(k) == v for k, v in (q or {}).items()):
                self.docs[i] = dict(doc)
                return
        if upsert:
            self.docs.append(dict(doc))


class _ShadowDB:
    """影子库：主数据四集合（实体/别名/快照/审计）落内存副本，来源镜像集合读穿透
    原库——dry-run 与只读预演的任何写入都不得落到真实库。"""

    def __init__(self, db: Any) -> None:
        self._db = db
        self._local: dict[str, _MemCol] = {}

    def __getitem__(self, name: str) -> Any:
        if name in _SHADOW_COLLECTIONS:
            if name not in self._local:
                try:
                    docs = list(self._db[name].find())
                except Exception:  # noqa: BLE001 — 缺集合按空处理
                    docs = []
                self._local[name] = _MemCol(docs)
            return self._local[name]
        return self._db[name]


def _rows(db: Any, collection: str,
          errors: dict[str, str] | None = None) -> list[dict]:
    """对照表行读取（缺集合/读异常结构化降级为空表，不阻断提案链）。

    errors 给定时记录读失败的集合与异常类型名，调用方据此上报，不静默当空表。
    """
    try:
        return [d for d in db[collection].find() if isinstance(d, dict)]
    except Exception as exc:  # noqa: BLE001
        if errors is not None:
            errors[collection] = type(exc).__name__
        return []


_EVENT_WORDS = ("公告",)   # 事件类停用词；其余停用词为属性类风格桶


def _event_vocab(gov: Any) -> dict[str, set[str]]:
    """停用词表（五套词表并集）：{实体名: {原始写法…}}。

    写法按归一名归并；带「相关」后缀且词干同在词表内的写法归并到词干实体
    （ST相关→ST），不另成实体。原始写法全量保留，供别名登记与前端词表过滤。
    """
    raws: dict[str, set[str]] = defaultdict(set)
    for raw in (VOTE_EXCLUDE | set(EXCLUDE_WORDS) | set(EXCLUDE_BOARDS)
                | set(dict_governance.EXCLUDE_THEME_NAMES) | set(gov.exclude_names)
                | set(NOT_A_THEME)):
        norm = rules.normalize_name(raw)
        if norm:
            raws[norm].add(str(raw).strip())
    vocab: dict[str, set[str]] = defaultdict(set)
    for norm, spellings in raws.items():
        stem = norm[:-2] if norm.endswith("相关") else norm
        target = stem if stem in raws and stem != norm else norm
        vocab[target] |= spellings | ({norm} if target != norm else set())
    return dict(vocab)


def _event_word_set(gov: Any) -> set[str]:
    """停用词全集（含归并前的「相关」写法），用于名字包含判定。"""
    words: set[str] = set()
    for target, spellings in _event_vocab(gov).items():
        words.add(target)
        words |= {rules.normalize_name(x) for x in spellings}
    words.discard("")
    return words


def _codes_of_names(tree_names: dict, names: set) -> set[str]:
    """归一名集合 → 被选节点 code 集合（一个归一名只对应被选节点）。"""
    out: set[str] = set()
    for n in names:
        code = tree_names.get(n)
        if code:
            out.add(str(code))
    return out


def _entity_systems(ent: dict) -> list[str]:
    """实体 sourceNames 键 → 别名来源体系名（jiuyan→tree 等）。"""
    out = {_SYSTEM_BY_SOURCE_KEY.get(str(k)) for k in (ent.get("sourceNames") or {})}
    out.discard(None)
    return sorted(out)


def _group_stats(db: Any) -> tuple[Counter, dict[str, set], dict[str, str]]:
    """涨停打标分组的出现日数与成员并集（近 60 档，标签归一名口径），
    附来源集合读失败记录。"""
    days: Counter = Counter()
    members: dict[str, set] = defaultdict(set)
    rows = sources.load_daban_groups(db, days=_TAG_WINDOW_DAYS)
    for row in rows:
        for name, codes in (row.get("groups") or {}).items():
            n = rules.normalize_name(name)
            if not n:
                continue
            days[n] += 1
            members[n] |= {str(c) for c in codes or ()}
    return days, members, dict(rows.errors)


def _membership_proposal(*, name: str, tree: dict, root_rows: list[dict],
                         label_samples: dict[str, dict]) -> dict:
    """pending coarse（无节点）的成员定源提案：按自动投票子节点、标签共现
    规模、包含关系的树节点三类证据择一建议。

    标签共现证据与评审防呆同源（builder.label_sample：涨停池标签 ∪ 打标分组），
    保证「建议给的成员数」就是「同意后防呆会认的成员数」。
    """
    norm = rules.normalize_name(name)
    vote_nodes = sorted({rules.normalize_name(d.get("nodeName")) for d in root_rows
                         if str(d.get("matchType") or "") == "auto_vote"
                         and rules.normalize_name(d.get("rootName")) == norm} - {""})
    containing = sorted(n for n in (tree.get("names") or {}) if n != norm and norm in n)
    sample = label_samples.get(norm) or {}
    tag_days = int(sample.get("days") or 0)
    tag_stocks = len(sample.get("codes") or ())
    evidence = {"voteNodes": vote_nodes, "containingNodes": containing,
                "tagDays": tag_days, "tagStocks": tag_stocks}
    if vote_nodes:
        suggestion = "挂载子节点（按逐条裁决结果取并集）"
    elif tag_days and tag_stocks:
        suggestion = "成员取标签共现"
    else:
        suggestion = "忽略（无成员来源）"
    return {"kind": "membership", "suggestion": suggestion,
            "options": ["挂载子节点", "成员取标签共现", "忽略"], "evidence": evidence}


def _attach_under(store: SectorMasterStore, child: dict, parent: dict,
                  now: str) -> tuple[dict, dict]:
    """把子粗桶挂到父粗桶之下（替换其原有粗桶父节点），父粗桶的成员来源并入子粗桶
    引用的节点；父粗桶原为 pending 且因此有了成员来源时转 active、定源提案作废。
    返回更新后的（子实体，父实体）。"""
    cid, pid = str(child.get("_id") or ""), str(parent.get("_id") or "")
    child = dict(store.entity(cid) or child)
    parent = dict(store.entity(pid) or parent)
    child_parents = {str(p) for p in child.get("parents") or []}
    parent_parents = {str(p) for p in parent.get("parents") or []}
    child_rejected = {rules.normalize_name(x) for x in child.get("rejectedParents") or []}
    if (not cid or not pid or cid == pid or pid in child_parents
            or cid in parent_parents or child.get("coarseDenied")
            or rules.normalize_name(parent.get("name")) in child_rejected):
        # 已是其子节点；父已挂在子之下时不再反向挂；已否决的父名与已裁决
        # 「该名不作粗桶」的实体都不挂接
        return child, parent
    coarse_ids = {str(o.get("_id")) for o in store.entities()
                  if o.get("type") == "coarse" and o.get("status") != "retired"}
    child["parents"] = sorted((child_parents - coarse_ids) | {pid})
    child["updatedAt"] = now
    store.upsert_entity(child)
    mc = dict(parent.get("membership") or {})
    mc["nodeCodes"] = sorted(
        {str(c) for c in mc.get("nodeCodes") or [] if str(c).strip()}
        | {str(c) for c in (child.get("membership") or {}).get("nodeCodes") or []
           if str(c).strip()})
    parent["membership"] = mc
    if (parent.get("status") == "pending" and not parent.get("conflictProposal")
            and (mc["nodeCodes"] or mc.get("themeIds"))):
        parent["status"] = "active"
    if ((mc["nodeCodes"] or mc.get("themeIds"))
            and (parent.get("membershipProposal") or {}).get("kind") == "membership"):
        parent["membershipProposal"] = None
    parent["updatedAt"] = now
    store.upsert_entity(parent)
    return child, parent


def _live_target(store: SectorMasterStore, by_name: dict, name: str) -> dict | None:
    """别名目标对应的存活实体：直取同名实体；该名实体已按另一条同义行并入他实体
    时沿 mergedInto 取最终存活实体。"""
    ent = by_name.get(name)
    if ent is not None:
        return ent if ent.get("status") != "retired" else None
    cur = next((e for e in store.entities()
                if e.get("status") == "retired" and e.get("mergedInto")
                and rules.normalize_name(e.get("name")) == name), None)
    seen: set[str] = set()
    while cur is not None and str(cur.get("_id")) not in seen:
        seen.add(str(cur.get("_id")))
        nxt = store.entity(str(cur.get("mergedInto") or ""))
        if nxt is None:
            return None
        if nxt.get("status") != "retired":
            return nxt
        cur = nxt
    return None


def _is_child_of(child: dict, parent: dict) -> bool:
    """child 是否已是 parent 的子实体（父子边任一方向记录都算）。"""
    cid, pid = str(child.get("_id") or ""), str(parent.get("_id") or "")
    return pid in {str(x) for x in child.get("parents") or []} or (
        cid in {str(x) for x in parent.get("children") or []})


def _plate_members(db: Any, days: int = 24) -> tuple[dict[str, set], dict[str, str]]:
    """打板页 plate 标签的成员股（近 days 档，归一名 → code6 并集），
    附来源集合读失败记录。"""
    out: dict[str, set] = defaultdict(set)
    rows = sources.load_plate_rows(db, days=days)
    for row in rows:
        for code, labels in (row.get("plates") or {}).items():
            for token in labels:
                out[rules.normalize_name(token)].add(code)
    return {k: v for k, v in out.items() if k}, dict(rows.errors)


def _bucket_top3(bucket_index: dict, members: set) -> list[dict]:
    """成员股的产业树粗桶分布 Top3（按只数降序、名字升序并列）。"""
    counts: Counter = Counter()
    for code in members:
        b = bucket_index.get(code)
        if b:
            counts[str(b)] += 1
    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    return [{"name": k, "n": counts[k]} for k, _v in ordered]


def import_confirmed(db: Any, *, write: bool = True,
                     operator: str = "legacy-confirmed") -> dict:
    """已确认项导入（五步固定顺序，幂等）。

    write=False 只在内存影子库上计算计划不落库，摘要分类计数与真跑一致。"""
    if write:
        return _import_confirmed(db, operator=operator)
    summary = _import_confirmed(_ShadowDB(db), operator=operator)
    summary["write"] = False
    return summary


def _import_confirmed(db: Any, *, operator: str) -> dict:
    store = SectorMasterStore(db)
    mapping_errors: dict[str, str] = {}
    tree = sources.load_tree(db)
    kpl = sources.load_kpl_themes(db)
    gov = dict_governance.load_governance(db)
    root_rows = _rows(db, COL_ROOT_MAP, mapping_errors)
    sector_rows = _rows(db, COL_SECTOR_MAP, mapping_errors)
    theme_rows = _rows(db, COL_THEME_MAP, mapping_errors)
    now = documents.now_iso()
    batch = f"import-{now}"
    notes: list[str] = []
    for label, errs in (("tree", tree.get("errors")), ("kpl_theme", kpl.get("errors"))):
        if errs:
            notes.append(f"来源读异常 {label}: {errs}")
    # 标签共现样本与评审防呆同源同窗；读失败记录随摘要上报
    label_errors: dict[str, str] = {}
    label_samples = builder.label_sample(db, documents.now_iso()[:10],
                                         errors=label_errors)
    source_errors: dict[str, str] = {}
    for errs in (tree.get("errors"), kpl.get("errors"), label_errors):
        source_errors.update(errs or {})

    by_name: dict[str, dict] = {}
    for e in store.entities():
        nm = rules.normalize_name(e.get("name"))
        if nm and e.get("status") != "retired" and (
                nm not in by_name or str(e["_id"]) < str(by_name[nm]["_id"])):
            by_name[nm] = e

    created = converted = merged = alias_created = alias_existing = 0
    duplicate_nodes: list[dict] = []
    confirmed_conflicts: list[dict] = []
    skipped: list[str] = []
    cross_source: dict[str, dict] = {}
    taken_names = {rules.normalize_name(e.get("name")) for e in store.entities()}
    taken_names.discard("")

    # ── 第 1 步：来源原生实体 ──
    tree_names = tree.get("names") or {}
    tree_nodes = tree.get("nodes") or {}
    duplicates = tree.get("duplicates") or {}
    for norm in sorted(tree_names):
        if norm in taken_names:
            continue    # 曾用名（含已退役实体）不再重建；择一漂移由 propose 提案
        chosen = str(tree_names[norm])
        dropped = [str(item.get("code")) for item in sorted(duplicates.get(norm) or [],
                                                            key=lambda x: str(x.get("code")))
                   if not item.get("chosen")]
        raw_names = sorted({str((tree_nodes.get(c) or {}).get("name") or "").strip()
                            for c in [chosen] + dropped} - {""})
        doc = documents.new_entity(store, name=norm, type="industry", policy="tree_node",
                                   node_codes=[chosen], dropped_node_codes=dropped,
                                   source_names={"jiuyan": raw_names},
                                   decided_by=operator, note="已确认导入：产业树节点")
        by_name[norm] = doc
        created += 1
        if dropped:
            duplicate_nodes.append({"name": norm, "chosen": chosen, "dropped": dropped})
            store.audit("import_confirmed", target=str(doc["_id"]),
                        after={"chosen": chosen, "droppedNodeCodes": dropped},
                        operator=operator, batch=batch)
    event_vocab = _event_vocab(gov)
    for norm in sorted(kpl.get("byName") or {}):
        if norm in tree_names or norm in event_vocab or norm in taken_names:
            continue
        tids = [str(t) for t in kpl["byName"][norm]]
        raws = sorted({str((kpl["themes"].get(t) or {}).get("name") or "").strip()
                       for t in tids} - {""})
        doc = documents.new_entity(store, name=norm, type="concept", policy="kpl_theme",
                                   theme_ids=tids, source_names={"kplTheme": raws},
                                   decided_by=operator, note="已确认导入：KPL 题材")
        by_name[norm] = doc
        created += 1
    for word in sorted(event_vocab):
        if word in taken_names or word in by_name:
            continue    # 与既有实体或本轮树/KPL 实体同名：一名一实体，写法在收尾登记为其别名
        spellings = sorted(event_vocab[word])
        doc = documents.new_entity(
            store, name=word, type="event" if word in _EVENT_WORDS else "style",
            policy="none", source_names={"actionGroup": spellings},
            decided_by=operator, note="已确认导入：停用词（事件/风格桶）")
        by_name[word] = doc
        created += 1

    # ── 第 2 步：粗桶的已确认定义 ──
    root_bucket: dict[str, set[str]] = defaultdict(set)
    for d in root_rows:
        if str(d.get("matchType") or "") != "manual":
            continue
        node = rules.normalize_name(d.get("nodeName"))
        root = rules.normalize_name(d.get("rootName"))
        if node and root and node != root:
            root_bucket[root].add(node)
    map_bucket: dict[str, set[str]] = defaultdict(set)
    for rows, key_field in ((sector_rows, "board"), (theme_rows, "theme")):
        for d in rows:
            if str(d.get("matchType") or "") != "manual":
                continue
            targets = {rules.normalize_name(t) for t in d.get("industryNames") or []}
            targets.discard("")
            if len(targets) < 2:
                continue
            key = rules.normalize_name(d.get(key_field))
            if key:
                map_bucket[key].update(targets)

    bucket_children: dict[str, set[str]] = {}
    for bucket in sorted(set(root_bucket) | set(map_bucket)):
        names1 = set(root_bucket.get(bucket) or ())
        names2 = set(map_bucket.get(bucket) or ())
        bucket_children[bucket] = (names1 | names2) - {bucket}
        codes1 = _codes_of_names(tree_names, names1)
        codes2 = _codes_of_names(tree_names, names2)
        self_codes = {str(tree_names[bucket])} if bucket in tree_names else set()
        union_codes = codes1 | codes2 | self_codes
        conflict = bool(codes1 - codes2) and bool(codes2 - codes1)
        ent = by_name.get(bucket)
        if ent is None and bucket in taken_names:
            continue    # 曾用名（含已退役实体）不再重建：并集已随并入转入目标实体
        if ent is not None and ent.get("coarseDenied"):
            continue    # 该名不作粗桶（coarseDenied），保持概念型不转换
        if ent is None:
            ent = documents.new_entity(store, name=bucket, type="coarse",
                                       status="active" if union_codes else "pending",
                                       policy="children_union", node_codes=union_codes,
                                       source_names={"jiuyan": [bucket]}
                                       if bucket in tree_names else {"actionGroup": [bucket]},
                                       decided_by=operator, note="已确认导入：人工粗桶定义")
            if not union_codes:
                # 子名均无树节点成分：不出零成员实体，成员定源挂提案待评审
                doc = dict(ent)
                doc["membershipProposal"] = _membership_proposal(
                    name=bucket, tree=tree, root_rows=root_rows,
                    label_samples=label_samples)
                doc["updatedAt"] = now
                store.upsert_entity(doc)
                ent = doc
            by_name[bucket] = ent
            created += 1
        else:
            membership = dict(ent.get("membership") or {})
            changed = False
            old_codes = {str(c) for c in membership.get("nodeCodes") or []}
            if union_codes - old_codes:
                membership["nodeCodes"] = sorted(old_codes | union_codes)
                changed = True
            ent = dict(ent)
            ent["membership"] = membership
            if ent.get("type") in ("industry", "concept"):
                ent["type"] = "coarse"
                if membership.get("nodeCodes"):
                    membership["policy"] = "children_union"
                converted += 1
                changed = True
            if changed:
                ent["updatedAt"] = now
                store.upsert_entity(ent)
            by_name[bucket] = ent
        if conflict:
            proposal = {"kind": "conflict", "action": "union", "suggestion": "取并集",
                        "evidence": {"rootRowsCodes": sorted(codes1),
                                     "mappingRowsCodes": sorted(codes2)}}
            if ent.get("status") != "pending" or (ent.get("conflictProposal") or {}) != proposal:
                ent = dict(ent)
                ent["status"] = "pending"
                ent["conflictProposal"] = proposal
                ent["updatedAt"] = now
                store.upsert_entity(ent)
                by_name[bucket] = ent
            confirmed_conflicts.append({"name": bucket, "rootRows": sorted(names1),
                                        "mappingRows": sorted(names2)})

    # 父子边统一挂接：桶实体全部就位后再挂，前向引用的子桶不因创建次序丢边
    for bucket in sorted(bucket_children):
        bucket_ent = by_name.get(bucket)
        if bucket_ent is None or bucket_ent.get("coarseDenied"):
            continue
        bucket_id = str(bucket_ent["_id"])
        bucket_norm = rules.normalize_name(bucket)
        for child_name in sorted(bucket_children[bucket]):
            child = by_name.get(child_name)
            if child is None or child.get("status") == "retired":
                if child is None:
                    notes.append(f"粗桶 {bucket} 的子名 {child_name} 无实体，未挂接")
                continue
            if bucket_id in {str(p) for p in child.get("parents") or []}:
                continue
            if bucket_norm in {rules.normalize_name(x)
                               for x in (child.get("rejectedParents") or [])}:
                continue    # 该父边已被裁决否决，重导入不重挂
            child = dict(child)
            child["parents"] = sorted({str(p) for p in child.get("parents") or []}
                                      | {bucket_id})
            child["updatedAt"] = now
            store.upsert_entity(child)
            by_name[child_name] = child

    # ── 第 3 步：已确认别名 ──
    alias_defs: dict[str, dict] = {}
    for rows, key_field, system in ((sector_rows, "board", "close_node"),
                                    (theme_rows, "theme", "kpl_theme")):
        for d in rows:
            if str(d.get("matchType") or "") != "manual":
                continue
            targets = [rules.normalize_name(t) for t in d.get("industryNames") or []]
            targets = [t for t in targets if t]
            if len(targets) != 1:
                continue
            key = rules.normalize_name(d.get(key_field))
            raw_key = str(d.get(key_field) or "").strip()
            if not key or key == targets[0]:
                continue
            item = alias_defs.setdefault(key, {"raw": raw_key or key, "targets": set(),
                                               "systems": set()})
            item["targets"].add(targets[0])
            item["systems"].add(system)
    for alias_name, main_name in sorted(ROOT_ALIAS_SEED.items()):
        key = rules.normalize_name(alias_name)
        target = rules.normalize_name(main_name)
        if not key or not target or key == target:
            continue
        item = alias_defs.setdefault(key, {"raw": str(alias_name).strip(),
                                           "targets": set(), "systems": set()})
        item["targets"].add(target)
        item["systems"].add("label_group")

    for key in sorted(alias_defs):
        item = alias_defs[key]
        targets = sorted(item["targets"])
        if len(targets) > 1:
            notes.append(f"别名 {key} 有多个已确认目标，取字典序首个: {targets[0]}")
        target = targets[0]
        if key in bucket_children:
            # 粗桶名下的单目标映射行说的是层级而非同义，不并名：目标已是其子节点
            # 则与定义一致；否则把本粗桶挂到目标粗桶之下（已确认行直接生效）。
            bucket_ent = by_name.get(key)
            if (target not in bucket_children[key] and bucket_ent is not None
                    and bucket_ent.get("status") != "retired"):
                tgt = _live_target(store, by_name, target)
                if tgt is not None and tgt.get("type") != "coarse":
                    pass    # 目标是产业/题材实体而非粗桶：本粗桶保持自身定义，不挂接不并名
                else:
                    if tgt is None:
                        tgt = documents.new_entity(store, name=target, type="coarse",
                                                   policy="children_union",
                                                   source_names={"actionGroup": [target]},
                                                   decided_by=operator,
                                                   note="已确认粗桶的上层粗桶")
                        created += 1
                    bucket_ent, tgt = _attach_under(store, bucket_ent, tgt, now)
                    by_name[target] = tgt
            if bucket_ent is not None:
                by_name[key] = bucket_ent
            notes.append(f"{key} 是已确认粗桶，单目标映射 {target} 按层级处理，不并名")
            continue
        tgt = by_name.get(target)
        if tgt is None or tgt.get("status") == "retired":
            if tgt is not None:
                skipped.append(f"别名 {key} 目标 {target} 已退役且无并入目标，新建待定粗桶")
            tgt = documents.new_entity(store, name=target, type="coarse", status="pending",
                                       policy="children_union", decided_by=operator,
                                       note="已确认别名目标缺实体，成员待定")
            created += 1
            doc = dict(tgt)
            doc["membershipProposal"] = _membership_proposal(
                name=target, tree=tree, root_rows=root_rows,
                label_samples=label_samples)
            doc["updatedAt"] = now
            store.upsert_entity(doc)
            by_name[target] = doc
        if store.alias(key) is not None:
            alias_existing += 1
            continue
        documents.new_alias(store, name=item["raw"], sector_id=str(tgt["_id"]),
                            state="active", source_systems=sorted(item["systems"]),
                            match_type="exact", confidence="confirmed",
                            decided_by=operator, note="已确认导入")
        alias_created += 1

    # ── 同名 KPL 题材：产业树节点为实体，KPL 名为其别名（差异读数备查） ──
    for norm in sorted(kpl.get("byName") or {}):
        ent = by_name.get(norm)
        if ent is None or ent.get("type") not in ("industry", "coarse"):
            continue
        node_codes = [str(c) for c in (ent.get("membership") or {}).get("nodeCodes") or []]
        if not node_codes:
            continue
        tree_codes: set[str] = set()
        for c in node_codes:
            tree_codes |= set((tree_nodes.get(c) or {}).get("codes") or ())
        kpl_codes: set[str] = set()
        for t in kpl["byName"][norm]:
            kpl_codes |= set((kpl["themes"].get(t) or {}).get("codes") or ())
        cross_source[norm] = {"treeN": len(tree_codes), "kplN": len(kpl_codes),
                              "diffRatio": rules.member_diff_ratio(tree_codes, kpl_codes)}

    # ── 第 4 步：并入 ──
    for key in sorted(alias_defs):
        target = sorted(alias_defs[key]["targets"])[0]
        if key == target or key in bucket_children:
            continue    # 粗桶不并入他实体：其单目标映射行已在第 3 步按层级处理
        src = by_name.get(key)
        dst = _live_target(store, by_name, target)
        if src is None or dst is None or str(src["_id"]) == str(dst["_id"]):
            continue
        if src.get("status") == "retired":
            continue
        if _is_child_of(dst, src):
            notes.append(f"{key} 是 {target} 的父粗桶，不反向并入子节点")
            continue
        dst = documents.merge_entity(store, src, dst, operator=operator)
        merged += 1
        by_name[target] = dst
        by_name.pop(key, None)

    # ── 第 5 步：治理层父子边 ──
    for child, parent in sorted(gov.family_links.items()):
        c = rules.normalize_name(child)
        p = rules.normalize_name(parent)
        ce = by_name.get(c)
        pe = by_name.get(p)
        if (ce is None or pe is None or ce.get("status") == "retired"
                or pe.get("status") == "retired"):
            skipped.append(f"父子边 {c}→{p} 两端实体缺失或已退役")
            continue
        if str(ce["_id"]) == str(pe["_id"]):
            continue
        if str(pe["_id"]) in {str(x) for x in ce.get("parents") or []}:
            continue
        ce = dict(ce)
        ce["parents"] = sorted({str(x) for x in ce.get("parents") or []}
                               | {str(pe["_id"])})
        ce["updatedAt"] = now
        store.upsert_entity(ce)
        by_name[c] = ce

    # ── 收尾：每个非退役实体补自指别名 ──
    documents.refresh_children(store)
    for norm in sorted(by_name):
        ent = by_name[norm]
        if ent.get("status") == "retired":
            continue
        systems = set(_entity_systems(ent))
        cross = cross_source.get(norm)
        if cross is not None:
            systems.add("kpl_theme")
        existing = store.alias(norm)
        if existing is None:
            doc = documents.new_alias(store, name=norm, sector_id=str(ent["_id"]),
                                      raw_names=sorted(event_vocab.get(norm) or ()),
                                      state="active", source_systems=sorted(systems),
                                      match_type="exact", confidence="confirmed",
                                      decided_by=operator, note="自指别名")
            if cross is not None:
                doc = dict(doc)
                doc["evidence"] = {"crossSource": cross}
                store.upsert_alias(doc)
            alias_created += 1
        else:
            alias_existing += 1
            changed = False
            updated = dict(existing)
            if cross is not None:
                evidence = dict(updated.get("evidence") or {})
                if evidence.get("crossSource") != cross:
                    evidence["crossSource"] = cross
                    updated["evidence"] = evidence
                    changed = True
                if "kpl_theme" not in {str(s) for s in updated.get("sourceSystems") or []}:
                    updated["sourceSystems"] = sorted(
                        {str(s) for s in updated.get("sourceSystems") or []} | {"kpl_theme"})
                    changed = True
            if changed:
                store.upsert_alias(updated)
        # 归并到词干实体的停用词写法（如 ST相关→ST）登记为该实体的别名
        for spelling in sorted(event_vocab.get(norm) or ()):
            key = rules.normalize_name(spelling)
            if key == norm:
                continue
            if store.alias(key) is not None:
                alias_existing += 1
                continue
            documents.new_alias(store, name=spelling, sector_id=str(ent["_id"]),
                                state="active", source_systems=["label_group"],
                                match_type="exact", confidence="confirmed",
                                decided_by=operator, note="已确认导入：停用词写法")
            alias_created += 1

    store.reset()   # 导入落库后清解析器缓存，读口立即读到新实体与别名
    pending_final = sum(1 for e in store.entities() if e.get("status") == "pending")
    summary = {"ok": True, "write": True, "operator": operator,
               "entities": {"created": created, "converted": converted, "merged": merged,
                            "pending": pending_final},
               "aliases": {"created": alias_created, "existing": alias_existing},
               "duplicateNodes": duplicate_nodes, "confirmedConflicts": confirmed_conflicts,
               "skipped": skipped, "notes": notes,
               "mappingErrors": mapping_errors, "sourceErrors": source_errors}
    store.audit("import_confirmed", target="batch",
                after={"entities": summary["entities"],
                       "aliases": summary["aliases"],
                       "notes": len(notes), "skipped": len(skipped)},
                operator=operator, batch=batch)    # 干净导入（含幂等重放）留批次审计
    return summary


def propose(db: Any, *, write: bool = True, operator: str = "system") -> dict:
    """为无 active 别名的名字生成 pending 提案，并登记实体层级/节点漂移提案。

    write=False 只在内存影子库上计算计划不落库，摘要分类计数与真跑一致。"""
    if write:
        return _propose(db, operator=operator)
    summary = _propose(_ShadowDB(db), operator=operator)
    summary["write"] = False
    return summary


def _auto_rows(rows: list[dict], key_field: str, table: str) -> dict[str, dict]:
    """旧对照表自动行索引（exact/contains/multi-union），键为归一名。

    同一归一名多行时取 _id 升序首行：行选取与环境遍历顺序无关。
    """
    out: dict[str, dict] = {}
    for d in sorted(rows, key=lambda x: str(x.get("_id") or "")):
        if str(d.get("matchType") or "") not in ("exact", "contains", "multi-union"):
            continue
        raw = str(d.get(key_field) or "").strip()
        key = rules.normalize_name(raw)
        if key and key not in out:
            out[key] = {"row": d, "raw": raw, "table": table}
    return out


def _ensure_proposal(store: SectorMasterStore, aliases: dict, name: str, raw: str,
                     proposal: dict, systems: set, operator: str, *,
                     match_type: str = "proposal") -> str:
    """登记 pending 别名提案；返回 created / unchanged / updated / skipped。"""
    existing = aliases.get(name)
    if existing is not None:
        state = str(existing.get("state") or "")
        if state == "pending":
            if (existing.get("proposal") or {}) == proposal:
                return "unchanged"
            updated = dict(existing)
            updated["proposal"] = proposal
            store.upsert_alias(updated)
            aliases[name] = updated
            return "updated"
        return "skipped"
    doc = documents.new_alias(store, name=raw, sector_id="", state="pending",
                              source_systems=sorted(systems), match_type=match_type,
                              confidence="low", proposal=proposal,
                              decided_by=operator, note="提案待审")
    aliases[name] = doc
    return "created"


def _node_info(tree: dict, code: str) -> dict:
    node = (tree.get("nodes") or {}).get(str(code)) or {}
    return {"code": str(code), "n": len(node.get("codes") or ()),
            "batchDate": node.get("batchDate")}


def _propose(db: Any, *, operator: str) -> dict:
    store = SectorMasterStore(db)
    mapping_errors: dict[str, str] = {}
    universe = sources.load_name_universe(db, since="", days=_UNIVERSE_DAYS)
    tree = sources.load_tree(db)
    kpl = sources.load_kpl_themes(db)
    gov = dict_governance.load_governance(db)
    root_rows = _rows(db, COL_ROOT_MAP, mapping_errors)
    sector_rows = _rows(db, COL_SECTOR_MAP, mapping_errors)
    theme_rows = _rows(db, COL_THEME_MAP, mapping_errors)
    group_days, group_members, group_errors = _group_stats(db)
    plate_names = sources.load_plate_names(db).get("names") or {}
    plate_members, plate_errors = _plate_members(db)
    label_errors: dict[str, str] = {}
    label_samples = builder.label_sample(db, documents.now_iso()[:10],
                                         errors=label_errors)
    source_errors: dict[str, str] = {}
    for errs in (universe.get("errors"), tree.get("errors"), kpl.get("errors"),
                 group_errors, plate_errors, label_errors):
        source_errors.update(errs or {})
    try:
        from backend.services.jev import jiuyan_board
        # 提案扫描只读：当日无档不触发懒构建（Top3 证据按已有快照取）
        bucket_index, board_meta = jiuyan_board.board_index(db, allow_lazy=False)
        if isinstance(board_meta, dict) and board_meta.get("reason"):
            # 读失败未抛异常的降级（meta.reason）与抛异常同形上报，不静默当成功空表
            source_errors["jiuyan_board.board_index"] = str(board_meta["reason"])
    except Exception as exc:  # noqa: BLE001 — 粗桶读失败降级，Top3 证据留空并上报
        bucket_index = {}
        source_errors["jiuyan_board.board_index"] = type(exc).__name__
    now = documents.now_iso()

    entities = store.entities()
    entity_by_id = {str(e["_id"]): e for e in entities}
    by_name: dict[str, dict] = {}
    for e in entities:
        nm = rules.normalize_name(e.get("name"))
        if nm and e.get("status") != "retired" and (
                nm not in by_name or str(e["_id"]) < str(by_name[nm]["_id"])):
            by_name[nm] = e
    aliases = {str(a["_id"]): a for a in store.aliases()}
    active_entities = sorted(
        ((rules.normalize_name(e.get("name")), e) for e in entities
         if e.get("status") == "active" and rules.normalize_name(e.get("name"))),
        key=lambda x: str(x[1].get("_id") or ""))
    event_vocab = _event_word_set(gov)
    cross_cut_keys = {rules.normalize_name(k) for k in (gov.cross_cut_boards or {})}
    cross_cut_keys.discard("")
    sector_auto = _auto_rows(sector_rows, "board", "sector")
    theme_auto = _auto_rows(theme_rows, "theme", "theme")

    names: dict[str, dict] = {}
    for norm, info in (universe.get("names") or {}).items():
        names[norm] = {"raw": str(info.get("raw") or norm),
                       "systems": {str(s) for s in (info.get("systems") or {})}}
    for key in sorted(set(sector_auto) | set(theme_auto) | set(plate_names)):
        if key in names:
            continue
        auto = sector_auto.get(key) or theme_auto.get(key)
        raw = str((auto or {}).get("raw") or (plate_names.get(key) or {}).get("raw") or key)
        names[key] = {"raw": raw, "systems": set()}

    created_aliases = created_entities = unchanged = 0
    by_kind: Counter = Counter()
    skipped: list[dict] = []

    # ── 自动投票行 → 节点实体的 pendingParents（非别名提案） ──
    for d in sorted(root_rows, key=lambda x: str(x.get("_id") or "")):
        if str(d.get("matchType") or "") != "auto_vote":
            continue
        node = rules.normalize_name(d.get("nodeName"))
        root = rules.normalize_name(d.get("rootName"))
        if not node or not root or node == root:
            continue
        node_ent = by_name.get(node)
        if node_ent is None:
            skipped.append({"channel": "auto_vote", "node": node, "root": root,
                            "reason": "节点无实体"})
            continue
        root_ent = by_name.get(root)
        if root_ent is None:
            root_ent = documents.new_entity(store, name=root, type="coarse",
                                            status="pending", policy="children_union",
                                            source_names={"actionGroup": [root]},
                                            decided_by=operator, note="自动投票粗桶，成员待定")
            by_name[root] = root_ent
            created_entities += 1
        elif root_ent.get("type") != "coarse":
            skipped.append({"channel": "auto_vote", "node": node, "root": root,
                            "reason": "根非粗桶实体"})
            continue
        if str(root_ent["_id"]) in {str(p) for p in node_ent.get("parents") or []}:
            continue
        if root in {rules.normalize_name(x) for x in node_ent.get("rejectedParents") or []}:
            continue
        entry = {"rootName": root, "suggestion": f"挂到粗桶 {root}",
                 "evidence": {"top1Ratio": d.get("top1Ratio"),
                              "topVotes": d.get("topVotes"),
                              "totalVotes": d.get("totalVotes"),
                              "top3": list(d.get("top3") or [])}}
        pending_parents = list(node_ent.get("pendingParents") or [])
        idx = next((i for i, x in enumerate(pending_parents)
                    if x.get("rootName") == root), None)
        if idx is not None:
            if pending_parents[idx] != entry:
                pending_parents[idx] = entry
                doc = dict(node_ent)
                doc["pendingParents"] = pending_parents
                doc["updatedAt"] = now
                store.upsert_entity(doc)
                by_name[node] = doc
            continue
        pending_parents.append(entry)
        doc = dict(node_ent)
        doc["pendingParents"] = pending_parents
        doc["updatedAt"] = now
        store.upsert_entity(doc)
        by_name[node] = doc

    # ── 节点漂移：实体引用落选节点 → 冲突提案（不自动切换） ──
    _chosen_map, dropped_map = rules.pick_node_per_name(tree.get("nodes") or {})
    dropped_owner: dict[str, str] = {}
    for nm, codes in dropped_map.items():
        for c in codes:
            dropped_owner[str(c)] = nm
    for eid in sorted(entity_by_id):
        ent = entity_by_id[eid]
        if ent.get("type") not in ("industry", "coarse") or ent.get("status") == "retired":
            continue
        node_codes = [str(c) for c in (ent.get("membership") or {}).get("nodeCodes") or []]
        bad = sorted({c for c in node_codes if c in dropped_owner})
        if not bad:
            continue
        chosen_code = str((_chosen_map or {}).get(dropped_owner[bad[0]]) or "")
        proposal = {"kind": "conflict", "action": "adopt_chosen",
                    "suggestion": f"改用当前选中节点 {chosen_code}",
                    "evidence": {"referencedNodes": [_node_info(tree, c) for c in bad],
                                 "chosen": _node_info(tree, chosen_code)}}
        existing = ent.get("conflictProposal") or {}
        if (existing.get("kind") == "conflict"
                and existing.get("action") == "adopt_chosen" and existing == proposal):
            continue
        doc = dict(ent)
        doc["conflictProposal"] = proposal
        doc["updatedAt"] = now
        store.upsert_entity(doc)
        entity_by_id[eid] = doc
        nm = rules.normalize_name(doc.get("name"))
        if nm:
            by_name[nm] = doc

    # ── 名字循环（先判定先命中） ──
    for name in sorted(names):
        info = names[name]
        raw = info["raw"]
        systems = info["systems"]
        existing = aliases.get(name)
        if existing is not None and existing.get("state") in ("active", "rejected"):
            continue
        ent = by_name.get(name)
        if ent is not None and ent.get("status") != "retired":
            if existing is None:
                documents.new_alias(store, name=raw, sector_id=str(ent["_id"]),
                                    state="active", source_systems=_entity_systems(ent),
                                    match_type="exact", confidence="confirmed",
                                    decided_by=operator, note="自指别名")
                created_aliases += 1
            continue
        if _COMPOSITE_SEP.search(name):
            parts = [p.strip() for p in _COMPOSITE_SEP.split(name) if p.strip()]
            suggestion = "忽略（复合名，拆为 " + "、".join(parts) + "）"
            proposal = {"kind": "composite", "suggestion": suggestion,
                        "options": ["忽略", "拆分"], "evidence": {"raw": raw}}
            outcome = _ensure_proposal(store, aliases, name, raw, proposal, systems, operator)
            if outcome == "created":
                created_aliases += 1
            elif outcome == "unchanged":
                unchanged += 1
            by_kind["composite"] += 1
            continue
        auto = sector_auto.get(name) or theme_auto.get(name)
        if auto is not None:
            row = auto["row"]
            targets = sorted({rules.normalize_name(t) for t in row.get("industryNames") or []}
                             - {""})
            match_type = str(row.get("matchType") or "")
            if len(targets) == 1:
                t = targets[0]
                tent = by_name.get(t)
                shown = str(tent.get("name") or t) if tent is not None else t
                suggestion = f"并入 {shown}"
                proposal = {"kind": "synonym", "suggestion": suggestion,
                            "options": [suggestion], "target": t,
                            "evidence": {"table": auto["table"], "matchType": match_type,
                                         "targetEntityFound": tent is not None}}
            else:
                suggestion = "新建粗桶（并集）：" + " + ".join(targets)
                proposal = {"kind": "hierarchy", "suggestion": suggestion,
                            "options": [suggestion], "targets": targets,
                            "evidence": {"table": auto["table"], "matchType": match_type}}
            outcome = _ensure_proposal(store, aliases, name, raw, proposal, systems,
                                       operator, match_type=match_type)
            if outcome == "created":
                created_aliases += 1
            elif outcome == "unchanged":
                unchanged += 1
            by_kind[str(proposal["kind"])] += 1
            continue
        best_name, best_ent, best_sim = "", None, 0.0
        for ename, e in active_entities:
            if ename == name:
                continue
            sim = rules.bigram_similarity(name, ename)
            if sim >= 0.5 and sim > best_sim:
                best_name, best_ent, best_sim = ename, e, sim
        if best_ent is not None:
            suggestion = f"参考：可能是 {best_name} 的同义名"
            proposal = {"kind": "synonym", "suggestion": suggestion,
                        "options": [f"并入 {best_name}"], "target": best_name,
                        "evidence": {"lowConfidence": True,
                                     "similarity": round(best_sim, 4),
                                     "entityId": str(best_ent.get("_id") or "")}}
            outcome = _ensure_proposal(store, aliases, name, raw, proposal, systems,
                                       operator, match_type="similar")
            if outcome == "created":
                created_aliases += 1
            elif outcome == "unchanged":
                unchanged += 1
            by_kind["synonym"] += 1
            continue
        label_only = bool(systems) and systems <= {"label_group"}
        in_plate = name in plate_names
        if label_only or in_plate:
            members: set[str] = set()
            days = 0
            label_days = int(group_days.get(name) or 0)
            plate_days = int((plate_names.get(name) or {}).get("count") or 0)
            if label_only:
                days += label_days
                members |= set(group_members.get(name) or set())
            if in_plate:
                days += plate_days
                members |= set(plate_members.get(name) or set())
            suggestion = (f"新建题材概念型：成员取标签共现（近 60 档出现 {days} 日、"
                          f"{len(members)} 只）")
            proposal = {"kind": "new_entity", "suggestion": suggestion,
                        "options": ["新建", "忽略"],
                        "evidence": {"labelDays": label_days, "plateDays": plate_days,
                                     "stocks": len(members),
                                     "bucketTop3": _bucket_top3(bucket_index, members)}}
            outcome = _ensure_proposal(store, aliases, name, raw, proposal, systems, operator)
            if outcome == "created":
                created_aliases += 1
            elif outcome == "unchanged":
                unchanged += 1
            by_kind["new_entity"] += 1
            continue
        is_style = name in cross_cut_keys
        hit_words = sorted(w for w in event_vocab if w and (w == name or w in name))
        if is_style or hit_words:
            proposal = {"kind": "bucket", "suggestion": "事件/风格桶，不参与板块效应逻辑",
                        "options": ["同意建桶", "否决"],
                        "entityType": ("style" if is_style or not (set(hit_words) & set(_EVENT_WORDS))
                                       else "event"),
                        "evidence": ({"crossCut": True} if is_style
                                     else {"eventWords": hit_words})}
            outcome = _ensure_proposal(store, aliases, name, raw, proposal, systems, operator)
            if outcome == "created":
                created_aliases += 1
            elif outcome == "unchanged":
                unchanged += 1
            by_kind["bucket"] += 1
            continue
        proposal = {"kind": "new_entity", "suggestion": "新建题材概念型或忽略",
                    "options": ["新建", "忽略"],
                    "evidence": {"systems": sorted(systems)}}
        outcome = _ensure_proposal(store, aliases, name, raw, proposal, systems, operator)
        if outcome == "created":
            created_aliases += 1
        elif outcome == "unchanged":
            unchanged += 1
        by_kind["new_entity"] += 1

    # ── pending coarse（无节点）补成员定源提案 ──
    for name in sorted(by_name):
        ent = by_name[name]
        if ent.get("status") != "pending" or ent.get("type") != "coarse":
            continue
        if (ent.get("membership") or {}).get("nodeCodes"):
            continue
        if ent.get("membershipProposal") or ent.get("membershipRejected"):
            continue
        proposal = _membership_proposal(name=name, tree=tree, root_rows=root_rows,
                                        label_samples=label_samples)
        doc = dict(ent)
        doc["membershipProposal"] = proposal
        doc["updatedAt"] = now
        store.upsert_entity(doc)
        by_name[name] = doc

    return {"ok": True, "write": True, "operator": operator,
            "created": {"aliases": created_aliases, "entities": created_entities},
            "byKind": {k: by_kind[k] for k in sorted(by_kind)},
            "unchanged": unchanged, "skipped": skipped,
            "mappingErrors": mapping_errors, "sourceErrors": source_errors}
