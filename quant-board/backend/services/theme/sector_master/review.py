# -*- coding: utf-8 -*-
"""板块主数据评审表：四张 Markdown 评审表的渲染与裁决导入。

表格式固定五列（编号 | 对象 | 证据 | 建议 | 裁决），按节分段；裁决取 同意 /
否决 / 改为 <实体名或实体ID> / 退役 / 留空待定。编号按排序后分配，同一数据
两次渲染编号稳定。导入按编号重建行索引、并核对编号对应的对象与表内一致
（数据变了则拒绝该行），逐条执行，每条生效裁决写审计。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from backend.analysis.theme import sector_master_rules as rules
from backend.services.theme.sector_master import builder
from backend.services.theme.sector_master import documents
from backend.services.theme.sector_master import sources
from backend.services.theme.sector_master.store import SectorMasterStore

SHEET_KINDS = ("synonyms", "conflicts", "buckets", "hierarchy")

# 评审表默认输出目录：仓库根 tmp/sector_master
DEFAULT_SHEET_DIR = Path(__file__).resolve().parents[5] / "tmp" / "sector_master"

_SIZE_MIN = 5
_SIZE_MAX = 500
_READONLY_MARK = "只读备查"
_CELL_SPLIT = re.compile(r"(?<!\\)\|")
_SECTOR_ID = re.compile(r"sm-\d+")
PLATE_SAMPLE_DAYS = 24      # 竞价板块标签样本窗口（档数）
_SYSTEM_LABELS = {"close_node": "收盘节点", "auction_leader": "竞价龙头",
                  "theme_leader": "题材龙头", "label_group": "打标分组",
                  "coarse_root": "粗桶主名", "kpl_theme": "KPL题材", "tree": "产业树"}
# 同义词表第一节的分节体系（未解析会拦发布的三类在用名）；其余体系只进证据展示
_SECTION1_SYSTEMS = ("close_node", "auction_leader", "label_group")
_SECTION_TITLES = {
    ("synonyms", 1): "一、进解析率的名字（收盘节点 / 竞价龙头 / 打标分组在用；未解析会拦发布，须裁决）",
    ("synonyms", 2): "二、其余来源出现的名字（题材龙头 / 竞价板块标签 / 产业树 / KPL题材 / 粗桶主名；留空不影响发布）",
    ("conflicts", 1): "一、必须裁决的冲突（一名多套已确认定义）",
    ("conflicts", 2): "二、同名产业树节点与 KPL 题材的成员差异（只读备查，可填 改为KPL成分）",
    ("conflicts", 3): "三、产业树同名节点择一（只读备查）",
    ("buckets", 1): "一、待审的事件/风格桶",
    ("buckets", 2): "二、已导入的事件/风格桶（只读备查）",
    ("hierarchy", 1): "一、挂到粗桶（自动投票行，逐节点裁决：同意 = 该节点归入此粗桶）",
    ("hierarchy", 2): "二、新建粗桶提案（多目标自动行，同意 = 按并集新建粗桶）",
    ("hierarchy", 3): "三、粗桶定成员",
    ("hierarchy", 4): "四、来源时效不过的被引用节点",
    ("hierarchy", 5): "五、规模越界",
}


def _cell(value: Any) -> str:
    """单元格转义：竖线与换行不破坏 Markdown 表格结构。"""
    return str(value if value is not None else "").replace("|", "\\|").replace("\n", " ")


def _fmt_evidence(value: Any) -> str:
    """证据对象压缩为「k=v; k2=v2」短文本（空值省略，列表以 、 连接）。"""
    if value is None or value == "" or value == [] or value == {}:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        parts = [f"{k}={_fmt_evidence(v)}" for k, v in sorted(value.items())
                 if v is not None and v != [] and v != {}]
        return "; ".join(p for p in parts if p)
    if isinstance(value, (list, tuple)):
        return "、".join(_fmt_evidence(v) for v in value if v is not None)
    return str(value)


def _entity_snapshot(ent: dict) -> dict:
    """实体关键字段快照（审计 before/after 记录用）。"""
    mc = ent.get("membership") or {}
    return {"status": ent.get("status"), "type": ent.get("type"),
            "policy": mc.get("policy"), "nodeCodes": mc.get("nodeCodes") or [],
            "themeIds": mc.get("themeIds") or [],
            "parents": ent.get("parents") or [], "reviewed": mc.get("reviewed")}


def _overlap_top(codes: set, sector_names: dict, *, limit: int = 3) -> str:
    """样本成员在已建快照各实体里的落点 Top（按只数降序、名字升序），形如
    「AI影视×11/19、算力×2/19」；无落点如实写明。"""
    counts: dict[str, int] = {}
    for code in codes:
        for ent_name in sector_names.get(str(code)) or ():
            counts[ent_name] = counts.get(ent_name, 0) + 1
    if not counts:
        return "已建实体中无落点"
    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
    return "、".join(f"{ent_name}×{n}/{len(codes)}" for ent_name, n in ordered)


def _alias_row(alias: dict, prop: dict, ctx: dict | None = None) -> dict:
    """别名提案行。给了 ctx（同义词表）时证据按评审口径出：各体系出现次数、与成员
    定源同原料的成员样本（标签共现）及其在已建快照里的落点；新建类建议按样本
    成员数给出。weight 计全部体系，sectionWeight 只计进解析率的三体系（分节判据）。"""
    name = str(alias.get("_id") or "")
    suggestion = str(prop.get("suggestion") or "")
    kind = str(prop.get("kind") or "")
    weight = 0
    section_weight = 0
    if ctx is None:
        evidence = _fmt_evidence({"systems": alias.get("sourceSystems") or [],
                                  **(prop.get("evidence") or {})})
    else:
        counts = (ctx.get("weights") or {}).get(name) or {}
        weight = sum(int(v) for v in counts.values())
        section_weight = sum(int(v) for sys, v in counts.items()
                             if sys in _SECTION1_SYSTEMS)
        sample = (ctx.get("samples") or {}).get(name) or {}
        label_codes = set(sample.get("labelCodes") or ())
        plate_codes = set(sample.get("plateCodes") or ())
        label_days = int(sample.get("labelDays") or 0)
        plate_days = int(sample.get("plateDays") or 0)
        parts: list[str] = []
        source_errors = ctx.get("source_errors") or {}
        if source_errors:
            parts.append("来源读失败=" + "、".join(
                f"{col}({etype})" for col, etype in sorted(source_errors.items())))
        if counts:
            parts.append("出现=" + "、".join(
                f"{_SYSTEM_LABELS.get(sys, sys)}×{int(v)}" for sys, v in sorted(counts.items())))
        if sample:
            parts.append(f"标签共现={label_days}日/{len(label_codes)}只")
            parts.append(f"竞价板块标签={plate_days}日/{len(plate_codes)}只")
        if label_codes or plate_codes:
            parts.append("成员落点=" + _overlap_top(label_codes or plate_codes,
                                                    ctx.get("sector_names") or {}))
        if kind == "new_entity":
            if len(label_codes) >= _SIZE_MIN:
                suggestion = (f"新建题材概念型：成员取标签共现（{label_days} 日、"
                              f"{len(label_codes)} 只）")
            elif label_codes:
                suggestion = (f"新建题材概念型：成员取标签共现仅 {len(label_codes)} 只"
                              f"（低于规模下限 {_SIZE_MIN}，须确认规模）；或改为 <实体名>")
            else:
                suggestion = "无标签共现成员，不能新建：改为 <实体名> 或忽略"
        else:
            base = _fmt_evidence(prop.get("evidence") or {})
            if base:
                parts.append(base)
        evidence = "; ".join(part for part in parts if part)
    return {"id": "", "target": name, "evidence": evidence, "suggestion": suggestion,
            "ref": {"id": name, "kind": "alias", "role": kind, "weight": weight,
                    "sectionWeight": section_weight}}


def _sheet_context(db: Any, store: SectorMasterStore) -> dict:
    """同义词表的证据原料：近 20 个交易日各体系的出现次数、成员样本（标签共现与
    成员定源同原料同窗；竞价板块标签单列不混算）、已建快照的 code → 实体名、
    证据来源集合的读失败记录（样本不可考在证据行可见，不伪装成「0 日 0 只」）。"""
    snap = store.latest_snapshot() or {}
    date = str(snap.get("_id") or documents.now_iso()[:10])
    source_errors: dict[str, str] = {}
    universe = sources.load_name_universe(db, since="", days=builder.UNIVERSE_DAYS,
                                          up_to=date)
    source_errors.update(universe.get("errors") or {})
    weights = {str(name): {str(sys): int(v) for sys, v in (info.get("systems") or {}).items()}
               for name, info in (universe.get("names") or {}).items()}
    samples: dict[str, dict] = {}
    label_errors: dict[str, str] = {}
    for tag, row in builder.label_sample(db, date, errors=label_errors).items():
        samples[str(tag)] = {"labelDays": int(row.get("days") or 0),
                             "labelCodes": set(row.get("codes") or ()),
                             "plateDays": 0, "plateCodes": set()}
    source_errors.update(label_errors)
    plate_rows = sources.load_plate_rows(db, days=PLATE_SAMPLE_DAYS, up_to=date)
    source_errors.update(plate_rows.errors)
    plate_days: dict[str, set] = {}
    for row in plate_rows:
        for code, labels in (row.get("plates") or {}).items():
            for token in labels:
                tag = rules.normalize_name(token)
                if not tag:
                    continue
                sample = samples.setdefault(tag, {"labelDays": 0, "labelCodes": set(),
                                                  "plateDays": 0, "plateCodes": set()})
                sample["plateCodes"].add(rules.code6(code))
                plate_days.setdefault(tag, set()).add(str(row.get("date")))
    for tag, days in plate_days.items():
        samples[tag]["plateDays"] = len(days)
    sector_names: dict[str, list[str]] = {}
    for sid, sector in (snap.get("sectors") or {}).items():
        ent_name = str((store.entity(str(sid)) or {}).get("name") or sid)
        for code in sector.get("codes") or ():
            sector_names.setdefault(str(code), []).append(ent_name)
    return {"weights": weights, "samples": samples, "sector_names": sector_names,
            "source_errors": source_errors}


def _section(kind: str, row: dict) -> int:
    """行所属的节（表内分段的先后次序）。"""
    role = str(row["ref"].get("role") or "")
    if kind == "synonyms":
        return 1 if int(row["ref"].get("sectionWeight") or 0) > 0 else 2
    if kind == "conflicts":
        return {"conflict": 1, "cross_source": 2}.get(role, 3)
    if kind == "buckets":
        return 2 if role == "readonly" else 1
    return {"pending_parent": 1, "hierarchy": 2, "membership": 3,
            "stale_node": 4}.get(role, 5)


def _row_sort_key(kind: str, row: dict) -> tuple:
    ref = row["ref"]
    return (_section(kind, row), -int(ref.get("weight") or 0),
            str(ref.get("role") or ""), str(ref.get("rootName") or ""),
            str(row.get("target") or ""), str(ref.get("id") or ""))


def _membership_row(eid: str, name: str, prop: dict) -> dict:
    """粗桶定成员行。自动投票给出的子节点名单不整体生效：成员取逐条裁决后已
    归入本粗桶的子节点并集。"""
    suggestion = str(prop.get("suggestion") or "")
    evidence = prop.get("evidence") or {}
    rest = suggestion[len("挂载子节点"):].strip() if suggestion.startswith("挂载子节点") else None
    if rest is None or rest and not rest.startswith("（"):
        return {"id": "", "target": name, "evidence": _fmt_evidence(evidence),
                "suggestion": suggestion,
                "ref": {"id": eid, "kind": "entity", "role": "membership"}}
    votes = [str(v) for v in evidence.get("voteNodes") or ()]
    shown = "、".join(votes[:12]) + ("…" if len(votes) > 12 else "")
    return {"id": "", "target": name,
            "evidence": _fmt_evidence({
                "自动投票子节点": len(votes), "名单": shown,
                "标签共现": f"{evidence.get('tagDays') or 0} 日 / "
                            f"{evidence.get('tagStocks') or 0} 只"}),
            "suggestion": "成员 = 已同意归入本粗桶的子节点并集（逐条裁决第一节各"
                          f"「→ {name}」行后填 同意）；全部否决则填 退役",
            "ref": {"id": eid, "kind": "entity", "role": "membership"}}


def _conflict_rows(store: SectorMasterStore, db: Any) -> list[dict]:
    """必须裁决的冲突行 + 同名节点只读备查行 + 同名树/KPL 差异只读备查行。"""
    tree = sources.load_tree(db)
    duplicates = tree.get("duplicates") or {}
    aliases = {str(a["_id"]): a for a in store.aliases()}
    rows: list[dict] = []
    for e in store.entities():
        eid = str(e.get("_id") or "")
        name = str(e.get("name") or "")
        prop = e.get("conflictProposal") or {}
        if prop.get("kind") == "conflict" and e.get("status") == "pending":
            rows.append({"id": "", "target": name,
                         "evidence": _fmt_evidence(prop.get("evidence") or {}),
                         "suggestion": str(prop.get("suggestion") or ""),
                         "ref": {"id": eid, "kind": "entity", "role": "conflict"}})
        dup = duplicates.get(rules.normalize_name(name)) or []
        if dup:
            chosen = next((str(item.get("code")) for item in dup if item.get("chosen")), "")
            rows.append({"id": "", "target": name,
                         "evidence": _fmt_evidence({"nodes": dup}),
                         "suggestion": f"同名节点已择一（被选 {chosen}），落选节点不参与"
                                       "成员与主归属",
                         "ref": {"id": eid, "kind": "entity", "role": "duplicate"}})
        cross = ((aliases.get(rules.normalize_name(name)) or {}).get("evidence")
                 or {}).get("crossSource") or {}
        ratio = cross.get("diffRatio")
        if isinstance(ratio, (int, float)):
            rows.append({"id": "", "target": name,
                         "evidence": _fmt_evidence(cross),
                         "suggestion": "按规则：产业树节点（可填 改为KPL成分）",
                         "ref": {"id": eid, "kind": "entity", "role": "cross_source"}})
    return rows


def _hierarchy_rows(store: SectorMasterStore, db: Any) -> list[dict]:
    """层级与粗桶行：pendingParents、pending coarse 的成员定源提案、来源时效不过的
    被引用节点、规模越界实体。"""
    rows: list[dict] = []
    for e in store.entities():
        eid = str(e.get("_id") or "")
        name = str(e.get("name") or "")
        for entry in e.get("pendingParents") or []:
            rows.append({"id": "", "target": f"{name} → {entry.get('rootName')}",
                         "evidence": _fmt_evidence(entry.get("evidence") or {}),
                         "suggestion": str(entry.get("suggestion") or ""),
                         "ref": {"id": eid, "kind": "entity", "role": "pending_parent",
                                 "rootName": str(entry.get("rootName") or "")}})
        prop = e.get("membershipProposal") or {}
        if prop.get("kind") == "membership":
            rows.append(_membership_row(eid, name, prop))
    snap = store.latest_snapshot()
    rows.extend(_stale_node_rows(store, snap, sources.load_kpl_themes(db)))
    for sid in sorted((snap or {}).get("sectors") or {}):
        row = (snap or {}).get("sectors", {}).get(sid) or {}
        n = int(row.get("n") or 0)
        if _SIZE_MIN <= n <= _SIZE_MAX:
            continue
        ent = store.entity(sid) or {}
        if (ent.get("membership") or {}).get("reviewed"):
            continue
        rows.append({"id": "", "target": str(ent.get("name") or sid),
                     "evidence": f"n={n}（快照 {(snap or {}).get('_id')}）",
                     "suggestion": "确认规模（同意后放行）",
                     "ref": {"id": sid, "kind": "entity", "role": "size"}})
    return rows


def _stale_node_rows(store: SectorMasterStore, snap: dict | None, kpl: dict) -> list[dict]:
    """来源时效不过的节点行：最新快照 qa.staleTreeNodes 里仍被非退役实体引用的节点，
    逐实体逐节点一行；批次落后与时效不可考（无成分档）同表。"""
    stale = {str(r.get("code")): r
             for r in ((snap or {}).get("qa") or {}).get("staleTreeNodes") or []}
    rows: list[dict] = []
    if not stale:
        return rows
    kpl_names = set(kpl.get("byName") or {})
    sizes = (snap or {}).get("sectors") or {}
    for e in store.entities():
        if e.get("status") == "retired":
            continue
        eid = str(e.get("_id") or "")
        rejected = {str(x) for x in e.get("rejectedStaleNodes") or []}
        for node_code in (e.get("membership") or {}).get("nodeCodes") or []:
            info = stale.get(str(node_code))
            if info is None:
                continue
            age = info.get("ageDays")
            options = "同意 = 从成员来源移除；否决 = 保留，时效门继续不过；退役 = 实体退役"
            if rules.normalize_name(e.get("name")) in kpl_names:
                options += "；改为KPL成分 = 成员改取同名 KPL 题材"
            if str(node_code) in rejected:
                options = "已否决移除（节点保留）。" + options
            rows.append({
                "id": "", "target": f"{e.get('name')} ← 节点 {node_code}",
                "evidence": _fmt_evidence({
                    "batchDate": info.get("batchDate") or "无成分档",
                    "ageDays": age if age is not None else "时效不可考",
                    "成员数": (sizes.get(eid) or {}).get("n"),
                    "快照": (snap or {}).get("_id")}),
                "suggestion": options,
                "ref": {"id": eid, "kind": "entity", "role": "stale_node",
                        "nodeCode": str(node_code)}})
    return rows


def sheet_rows(db: Any, kind: str) -> list[dict]:
    """评审表行：[{id, target, evidence, suggestion, ref, section}]，先按节、
    节内按权重与对象排序后编号，同一数据两次渲染编号稳定。"""
    if kind not in SHEET_KINDS:
        raise ValueError(f"unknown sheet kind: {kind}")
    store = SectorMasterStore(db)
    rows: list[dict] = []
    if kind == "synonyms":
        ctx = _sheet_context(db, store)
        for a in store.aliases(state="pending"):
            prop = a.get("proposal") or {}
            if prop.get("kind") in ("synonym", "new_entity", "composite"):
                rows.append(_alias_row(a, prop, ctx))
    elif kind == "buckets":
        for e in store.entities():
            if e.get("status") == "active" and e.get("type") in ("event", "style"):
                rows.append({"id": "", "target": str(e.get("name") or ""),
                             "evidence": _fmt_evidence(
                                 {"type": e.get("type"),
                                  "写法": ((e.get("sourceNames") or {}).get("actionGroup")
                                           or [])}),
                             "suggestion": "已确认导入的事件/风格桶，不参与板块效应逻辑",
                             "ref": {"id": str(e["_id"]), "kind": "entity",
                                     "role": "readonly"}})
        for a in store.aliases(state="pending"):
            prop = a.get("proposal") or {}
            if prop.get("kind") == "bucket":
                rows.append(_alias_row(a, prop))
    elif kind == "conflicts":
        rows.extend(_conflict_rows(store, db))
    elif kind == "hierarchy":
        rows.extend(_hierarchy_rows(store, db))
        for a in store.aliases(state="pending"):
            prop = a.get("proposal") or {}
            if prop.get("kind") == "hierarchy":
                rows.append(_alias_row(a, prop))
    rows.sort(key=lambda r: _row_sort_key(kind, r))
    for i, r in enumerate(rows, 1):
        r["id"] = f"{kind}-{i:03d}"
        r["section"] = _section(kind, r)
    return rows


def render_sheet(db: Any, kind: str, *, out_dir: str | None = None) -> dict:
    """渲染评审表 Markdown 到 out_dir（默认仓库根 tmp/sector_master）。"""
    rows = sheet_rows(db, kind)
    out = Path(out_dir) if out_dir else DEFAULT_SHEET_DIR
    out.mkdir(parents=True, exist_ok=True)
    lines = [f"# 板块主数据评审表：{kind}", "",
             "裁决列可填：同意 / 否决 / 改为 <实体名或实体ID> / 退役；留空表示仍待定。"]
    section = None
    for r in rows:
        if r.get("section") != section:
            section = r.get("section")
            lines += ["", f"## {_SECTION_TITLES.get((kind, section), '')}", "",
                      "| 编号 | 对象 | 证据 | 建议 | 裁决 |",
                      "| --- | --- | --- | --- | --- |"]
        verdict = _READONLY_MARK if r["ref"].get("role") in ("duplicate", "readonly") else ""
        lines.append("| " + " | ".join(_cell(x) for x in
                     (r["id"], r["target"], r["evidence"], r["suggestion"], verdict))
                     + " |")
    path = out / f"{kind}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"ok": True, "kind": kind, "path": str(path), "rows": len(rows)}


def _parse_decisions(text: str) -> tuple[dict[str, tuple[str, str]], list[str]]:
    """解析评审表 Markdown：编号 → (裁决列原文, 对象列原文)（跳过节标题、表头
    与分隔行）；畸形行（列数不足）与重复编号行不参与裁决，以 notes 上报。"""
    out: dict[str, tuple[str, str]] = {}
    dropped = duplicated = 0
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [c.strip().replace("\\|", "|")
                 for c in _CELL_SPLIT.split(stripped.strip("|"))]
        if not cells or cells[0] in ("编号", "") or cells[0].startswith("-"):
            continue
        if len(cells) < 5:
            dropped += 1
            continue
        if cells[0] in out:
            duplicated += 1
        out[cells[0]] = (cells[4], cells[1])
    notes: list[str] = []
    if dropped:
        notes.append(f"评审表含 {dropped} 行列数不足，未参与裁决")
    if duplicated:
        notes.append(f"评审表含 {duplicated} 个重复编号，以最后一行为准")
    return out, notes


def import_sheet(db: Any, path: Any, *, accept_blank: bool = False,
                 operator: str = "user") -> dict:
    """导入评审表裁决：逐条执行并写审计，结束时清解析器缓存。"""
    store = SectorMasterStore(db)
    text = Path(path).read_text(encoding="utf-8")
    decisions, parse_notes = _parse_decisions(text)
    row_index: dict[str, dict] = {}
    for kind in SHEET_KINDS:
        for r in sheet_rows(db, kind):
            row_index[r["id"]] = r
    batch = f"review-{documents.now_iso()}"
    applied = blank = decided = 0
    errors: list[dict] = []
    ctx: dict = {}
    for sid in sorted(decisions):
        decision, shown_target = decisions[sid]
        decision = decision.strip()
        row = row_index.get(sid)
        if row is None:
            errors.append({"id": sid, "error": "编号不在当前评审表行内"})
            continue
        if shown_target != str(row.get("target") or ""):
            errors.append({"id": sid, "error": f"编号对应的对象已变化（表内「{shown_target}」、"
                                               f"当前「{row.get('target')}」）：评审表过期，请重新渲染"})
            continue
        if decision == _READONLY_MARK:
            continue    # 只读备查行不设裁决
        if decision == "":
            blank += 1
            if not accept_blank:
                continue
            decision = "同意"
        else:
            decided += 1
        outcome = _apply(store, db, row, decision, operator=operator, batch=batch,
                         ctx=ctx)
        if outcome is True:
            applied += 1
        else:
            errors.append({"id": sid, "error": str(outcome)})
    store.reset()
    return {"ok": not errors, "path": str(path), "decisions": decided,
            "applied": applied, "blank": blank, "errors": errors,
            "notes": parse_notes}


def _find_entity(store: SectorMasterStore, key: str) -> dict | None:
    """按实体 ID 或归一名找实体（同名取 _id 最小者）。"""
    key = str(key or "").strip()
    if not key:
        return None
    if _SECTOR_ID.fullmatch(key):
        ent = store.entity(key)
        if ent is not None:
            return ent
    norm = rules.normalize_name(key)
    for e in store.entities():
        if rules.normalize_name(e.get("name")) == norm:
            return e
    return None


def _tree_codes(db: Any, names: list[str]) -> set[str]:
    """产业树归一名集合 → 被选节点 code 集合。"""
    tree = sources.load_tree(db)
    tree_names = tree.get("names") or {}
    out: set[str] = set()
    for n in names:
        code = tree_names.get(n)
        if code:
            out.add(str(code))
    return out


def _audit(store: SectorMasterStore, target: Any, before: Any, after: Any,
           operator: str, batch: str) -> None:
    store.audit("review_decision", target=str(target), before=before, after=after,
                operator=operator, batch=batch)


def _label_samples(db: Any, ctx: dict | None) -> dict[str, dict]:
    """标签共现成员样本（一次导入内只算一次）：{归一标签: {"days", "codes"}}。"""
    memo = ctx if ctx is not None else {}
    if "label_samples" not in memo:
        snap = SectorMasterStore(db).latest_snapshot() or {}
        errors: dict[str, str] = {}
        memo["label_samples"] = builder.label_sample(
            db, str(snap.get("_id") or documents.now_iso()[:10]), errors=errors)
        memo["label_errors"] = errors
    return memo["label_samples"]


def _label_sample_errors(db: Any, ctx: dict | None) -> dict[str, str]:
    """标签共现样本的来源读失败记录（与样本同一次计算；无读失败为空）。"""
    _label_samples(db, ctx)
    memo = ctx if ctx is not None else {}
    return memo.get("label_errors") or {}


def _apply(store: SectorMasterStore, db: Any, row: dict, decision: str, *,
           operator: str, batch: str, ctx: dict | None = None) -> bool | str:
    ref = row["ref"]
    if ref.get("kind") == "alias":
        return _apply_alias(store, db, row, decision, operator=operator, batch=batch,
                            ctx=ctx)
    role = str(ref.get("role") or "")
    if role == "pending_parent":
        return _apply_pending_parent(store, row, decision, operator=operator, batch=batch)
    if role == "membership":
        return _apply_membership(store, db, row, decision, operator=operator,
                                 batch=batch, ctx=ctx)
    if role == "conflict":
        return _apply_conflict(store, row, decision, operator=operator, batch=batch)
    if role in ("duplicate", "readonly"):
        return "该行为只读备查，不设裁决"
    if role == "stale_node":
        return _apply_stale_node(store, db, row, decision, operator=operator,
                                 batch=batch)
    if role == "cross_source":
        return _apply_cross_source(store, db, row, decision, operator=operator, batch=batch)
    if role == "size":
        return _apply_size(store, row, decision, operator=operator, batch=batch)
    return f"未知行角色: {role}"


def _activate_alias(store: SectorMasterStore, alias: dict, ent: dict, alias_id: str,
                    before: dict, operator: str, batch: str) -> bool:
    updated = dict(alias)
    updated["state"] = "active"
    updated["sectorId"] = str(ent["_id"])
    updated["decidedBy"] = operator
    updated["decidedAt"] = documents.now_iso()
    store.upsert_alias(updated)
    _audit(store, alias_id, before,
           {"state": "active", "sectorId": str(ent["_id"])}, operator, batch)
    return True


def _reject_alias(store: SectorMasterStore, alias: dict, alias_id: str, before: dict,
                  operator: str, batch: str) -> bool:
    updated = dict(alias)
    updated["state"] = "rejected"
    updated["decidedBy"] = operator
    updated["decidedAt"] = documents.now_iso()
    updated["note"] = "已裁决忽略"
    store.upsert_alias(updated)
    _audit(store, alias_id, before, {"state": "rejected"}, operator, batch)
    return True


def _apply_alias(store: SectorMasterStore, db: Any, row: dict, decision: str, *,
                 operator: str, batch: str, ctx: dict | None = None) -> bool | str:
    alias_id = str(row["ref"]["id"])
    alias = store.alias(alias_id)
    if alias is None:
        return "别名不存在"
    before = {"state": alias.get("state"), "sectorId": alias.get("sectorId")}
    prop = alias.get("proposal") or {}
    if decision == "同意":
        kind = str(prop.get("kind") or "")
        if kind == "synonym":
            target = str(prop.get("target") or "")
            ent = _find_entity(store, target)
            if ent is None:
                return f"建议目标实体不存在: {target}"
            if ent.get("status") != "active":
                return f"建议目标实体非 active: {target}"
            return _activate_alias(store, alias, ent, alias_id, before, operator, batch)
        if kind == "new_entity":
            sample = _label_samples(db, ctx).get(alias_id) or {}
            if not sample.get("codes"):
                if _label_sample_errors(db, ctx):
                    return ("标签共现样本来源读失败，样本不可考：请重试导入，"
                            "或人工核对后再裁决（勿按「无成员」处理）")
                return (f"该名在近 {builder.TAG_WINDOW_DAYS} 档涨停池标签/打标分组里没有成员，"
                        "不能新建：请填 改为 <实体名> 或 否决")
            ent = documents.new_entity(store, name=alias_id, type="concept",
                                       policy="tag_cooccurrence", tag_names=[alias_id],
                                       window_days=60, decided_by=operator,
                                       note="评审同意新建")
            return _activate_alias(store, alias, ent, alias_id, before, operator, batch)
        if kind == "composite":
            return _reject_alias(store, alias, alias_id, before, operator, batch)
        if kind == "bucket":
            etype = str(prop.get("entityType") or "event")
            ent = documents.new_entity(store, name=alias_id, type=etype, policy="none",
                                       decided_by=operator, note="评审同意建桶")
            return _activate_alias(store, alias, ent, alias_id, before, operator, batch)
        if kind == "hierarchy":
            targets = [str(t) for t in prop.get("targets") or []]
            codes = _tree_codes(db, targets)
            if not codes:
                return "并集目标无产业树节点成分"
            ent = documents.new_entity(store, name=alias_id, type="coarse",
                                       policy="children_union", node_codes=codes,
                                       decided_by=operator, note="评审同意新建粗桶")
            return _activate_alias(store, alias, ent, alias_id, before, operator, batch)
        return f"提案类型不支持同意: {kind}"
    if decision == "否决":
        return _reject_alias(store, alias, alias_id, before, operator, batch)
    if decision.startswith("改为"):
        target = decision[len("改为"):].strip().lstrip("：:").strip()
        ent = _find_entity(store, target)
        if ent is None:
            return f"目标实体不存在: {target}"
        if ent.get("status") == "retired":
            return f"目标实体已退役: {target}"
        return _activate_alias(store, alias, ent, alias_id, before, operator, batch)
    return f"无法识别的裁决: {decision}"


def _apply_pending_parent(store: SectorMasterStore, row: dict, decision: str, *,
                          operator: str, batch: str) -> bool | str:
    ent = store.entity(str(row["ref"]["id"]))
    if ent is None:
        return "实体不存在"
    bucket = _find_entity(store, str(row["ref"].get("rootName") or ""))
    if bucket is not None and bucket.get("type") != "coarse":
        return f"挂接目标 {bucket.get('name')} 非粗桶实体（已按裁决转概念），不能挂接"
    root_name = str(row["ref"].get("rootName") or "")
    before = _entity_snapshot(ent)
    now = documents.now_iso()
    if decision == "同意":
        bucket = _find_entity(store, root_name)
        if bucket is None:
            return f"粗桶实体不存在: {root_name}"
        bucket_id = str(bucket["_id"])
        coarse_ids = {str(o["_id"]) for o in store.entities()
                      if o.get("type") == "coarse" and o.get("status") != "retired"}
        parents = ({str(p) for p in ent.get("parents") or []} - coarse_ids) | {bucket_id}
        updated = dict(ent)
        updated["parents"] = sorted(parents)
        updated["pendingParents"] = [x for x in ent.get("pendingParents") or []
                                     if x.get("rootName") != root_name]
        updated["updatedAt"] = now
        updated["decidedBy"] = operator
        updated["decidedAt"] = now
        store.upsert_entity(updated)
        bucket_doc = dict(store.entity(bucket_id) or bucket)
        mc = dict(bucket_doc.get("membership") or {})
        mc["nodeCodes"] = sorted({str(c) for c in mc.get("nodeCodes") or []
                                  if str(c).strip()}
                                 | {str(c) for c in (ent.get("membership") or {})
                                    .get("nodeCodes") or [] if str(c).strip()})
        bucket_doc["membership"] = mc
        if mc.get("nodeCodes") and bucket_doc.get("status") == "pending":
            bucket_doc["status"] = "active"
        if (mc.get("nodeCodes") and bucket_doc.get("status") == "active"
                and (bucket_doc.get("membershipProposal") or {}).get("kind") == "membership"):
            bucket_doc["membershipProposal"] = None    # 已有成员来源，定源提案作废
        bucket_doc["updatedAt"] = now
        store.upsert_entity(bucket_doc)
        _audit(store, row["id"], before, _entity_snapshot(updated), operator, batch)
        return True
    if decision == "否决":
        updated = dict(ent)
        rejected = {rules.normalize_name(x) for x in updated.get("rejectedParents") or []}
        rejected.add(root_name)
        updated["rejectedParents"] = sorted(rejected)
        updated["pendingParents"] = [x for x in updated.get("pendingParents") or []
                                     if x.get("rootName") != root_name]
        updated["updatedAt"] = now
        store.upsert_entity(updated)
        _audit(store, row["id"], before, _entity_snapshot(updated), operator, batch)
        return True
    return f"无法识别的裁决: {decision}"


def _accepted_child_codes(store: SectorMasterStore, ent: dict) -> set[str]:
    """已归入本粗桶的子节点引用：parents 含本粗桶的非退役实体所引用的产业树节点
    并集。"""
    eid = str(ent.get("_id") or "")
    out: set[str] = set()
    for other in store.entities():
        if str(other.get("_id")) == eid or other.get("status") == "retired":
            continue
        if eid in {str(p) for p in other.get("parents") or []}:
            out |= {str(c) for c in (other.get("membership") or {}).get("nodeCodes") or []}
    return out


def _apply_membership(store: SectorMasterStore, db: Any, row: dict, decision: str, *,
                      operator: str, batch: str, ctx: dict | None = None) -> bool | str:
    ent = store.entity(str(row["ref"]["id"]))
    if ent is None:
        return "实体不存在"
    prop = ent.get("membershipProposal") or {}
    before = _entity_snapshot(ent)
    now = documents.now_iso()
    if decision == "同意" and not prop:
        mc = ent.get("membership") or {}
        if ent.get("status") == "active" and mc.get("policy") not in (None, "", "none"):
            return True    # 同一评审批次的前行已定源并激活，本行无事可做
        return "成员定源提案已不存在"
    if decision == "同意":
        suggestion = str(prop.get("suggestion") or row.get("suggestion") or "")
        mc = dict(ent.get("membership") or {})
        if suggestion.startswith("挂载子节点"):
            rest = suggestion[len("挂载子节点"):].strip()
            if not rest or rest.startswith("（"):
                codes = _accepted_child_codes(store, ent)    # 取逐条裁决同意的子节点
                if not codes:
                    return "尚无已同意归入本粗桶的子节点：先裁决各「挂到粗桶」行，或填 退役"
            else:
                names = sorted({rules.normalize_name(x) for x in re.split(r"[+、]", rest)}
                               - {""})
                codes = _tree_codes(db, names)
                if len(codes) != len(names):
                    return f"挂载子节点含非产业树节点名: {names}"
            mc["policy"] = "children_union"
            mc["nodeCodes"] = sorted({str(c) for c in mc.get("nodeCodes") or []} | codes)
        elif suggestion.startswith("成员取标签共现"):
            tag = rules.normalize_name(ent.get("name"))
            sample = _label_samples(db, ctx).get(tag) or {}
            if not sample.get("codes"):
                if _label_sample_errors(db, ctx):
                    return (f"「{tag}」的标签共现样本来源读失败，样本不可考："
                            "请重试导入后再裁决（勿按「无成员」处理）")
                return (f"「{tag}」在近 {builder.TAG_WINDOW_DAYS} 档涨停池标签/打标分组里"
                        "没有成员，不能取标签共现：请填 退役")
            mc["policy"] = "tag_cooccurrence"
            mc["tagNames"] = [rules.normalize_name(ent.get("name"))]
        elif suggestion.startswith("忽略"):
            mc["policy"] = "none"
        else:
            return f"无法识别的成员建议: {suggestion}"
        updated = dict(ent)
        updated["membership"] = mc
        updated["membershipProposal"] = None
        updated["status"] = "active"
        updated["updatedAt"] = now
        updated["decidedBy"] = operator
        updated["decidedAt"] = now
        store.upsert_entity(updated)
        _audit(store, row["id"], before, _entity_snapshot(updated), operator, batch)
        return True
    if decision == "退役":
        return _retire_entity(store, ent, row["id"], operator=operator, batch=batch)
    if decision == "否决":
        updated = dict(ent)
        updated["membershipProposal"] = None
        updated["membershipRejected"] = True
        updated["updatedAt"] = now
        store.upsert_entity(updated)
        _audit(store, row["id"], before, _entity_snapshot(updated), operator, batch)
        return True
    return f"无法识别的裁决: {decision}"


def _apply_conflict(store: SectorMasterStore, row: dict, decision: str, *,
                    operator: str, batch: str) -> bool | str:
    ent = store.entity(str(row["ref"]["id"]))
    if ent is None:
        return "实体不存在"
    prop = ent.get("conflictProposal") or {}
    before = _entity_snapshot(ent)
    now = documents.now_iso()
    if decision != "同意":
        return "冲突行须以 同意 裁决"
    mc = dict(ent.get("membership") or {})
    updated = dict(ent)
    if str(prop.get("action") or "union") == "adopt_chosen":
        evidence = prop.get("evidence") or {}
        chosen_code = str((evidence.get("chosen") or {}).get("code") or "")
        if not chosen_code:
            return "提案缺少被选节点"
        referenced = {str(item.get("code"))
                      for item in evidence.get("referencedNodes") or []}
        kept = {str(c) for c in mc.get("nodeCodes") or []} - referenced
        mc["nodeCodes"] = sorted(kept | {chosen_code})
        if mc.get("droppedNodeCodes"):
            mc["droppedNodeCodes"] = sorted({str(c) for c in mc["droppedNodeCodes"]}
                                            - referenced)
    else:
        evidence = prop.get("evidence") or {}
        codes = {str(c) for c in mc.get("nodeCodes") or []}
        codes |= {str(c) for c in evidence.get("rootRowsCodes") or []}
        codes |= {str(c) for c in evidence.get("mappingRowsCodes") or []}
        mc["nodeCodes"] = sorted(codes)
        if not mc.get("policy") or mc.get("policy") == "none":
            mc["policy"] = "children_union"
    mc["reviewed"] = True
    updated["membership"] = mc
    updated["conflictProposal"] = None
    updated["status"] = "active"
    updated["updatedAt"] = now
    updated["decidedBy"] = operator
    updated["decidedAt"] = now
    store.upsert_entity(updated)
    _audit(store, row["id"], before, _entity_snapshot(updated), operator, batch)
    return True


def _apply_stale_node(store: SectorMasterStore, db: Any, row: dict, decision: str, *,
                       operator: str, batch: str) -> bool | str:
    """来源时效不过的节点去留。

    同意 = 从成员来源移除该节点（移除后无成员来源的实体转 pending 并挂成员定源提案）；
    改为KPL成分 = 移除该节点且成员改取同名 KPL 题材；否决 = 保留并登记，时效门继续
    不过；退役 = 实体退役。
    """
    ent = store.entity(str(row["ref"]["id"]))
    if ent is None:
        return "实体不存在"
    if ent.get("status") == "retired":
        return True    # 实体已按同一评审批次的前行退役，本行无事可做
    node_code = str(row["ref"].get("nodeCode") or "")
    before = _entity_snapshot(ent)
    now = documents.now_iso()
    updated = dict(ent)
    if decision == "否决":
        rejected = {str(x) for x in updated.get("rejectedStaleNodes") or []}
        rejected.add(node_code)
        updated["rejectedStaleNodes"] = sorted(rejected)
        updated["updatedAt"] = now
        updated["decidedBy"] = operator
        updated["decidedAt"] = now
        store.upsert_entity(updated)
        _audit(store, row["id"], before, {"rejectedStaleNodes": sorted(rejected)},
               operator, batch)
        return True
    if decision == "退役":
        return _retire_entity(store, ent, row["id"], operator=operator, batch=batch)
    if decision not in ("同意", "改为KPL成分"):
        return f"无法识别的裁决: {decision}"
    membership = dict(updated.get("membership") or {})
    if decision == "改为KPL成分":
        theme_ids = {str(t) for t in (sources.load_kpl_themes(db).get("byName") or {})
                     .get(rules.normalize_name(ent.get("name"))) or []}
        if not theme_ids:
            return "无同名 KPL 题材，不能改为KPL成分"
        membership["policy"] = "kpl_theme"
        membership["themeIds"] = sorted({str(t) for t in membership.get("themeIds") or []}
                                        | theme_ids)
    membership["nodeCodes"] = [c for c in membership.get("nodeCodes") or []
                               if str(c) != node_code]
    updated["membership"] = membership
    updated["rejectedStaleNodes"] = [c for c in updated.get("rejectedStaleNodes") or []
                                     if str(c) != node_code]
    if not membership["nodeCodes"] and membership.get("policy") in ("tree_node",
                                                                    "children_union"):
        membership["policy"] = "none"
        updated["status"] = "pending"
        removed = {str(x) for x in ((updated.get("membershipProposal") or {})
                                    .get("evidence") or {}).get("removedNodes") or []}
        updated["membershipProposal"] = {
            "kind": "membership",
            "suggestion": "成员取标签共现（原成员来源已移除）",
            "options": ["成员取标签共现", "退役"],
            "evidence": {"removedNodes": sorted(removed | {node_code})}}
    updated["updatedAt"] = now
    updated["decidedBy"] = operator
    updated["decidedAt"] = now
    store.upsert_entity(updated)
    documents.refresh_children(store)
    _audit(store, row["id"], before, _entity_snapshot(updated), operator, batch)
    return True


def _retire_entity(store: SectorMasterStore, ent: dict, row_id: str, *,
                   operator: str, batch: str) -> bool:
    """实体退役：status=retired、提案清空；指向它的 active 别名转 rejected（已裁决
    忽略）；其他实体对它的父子引用摘除。"""
    eid = str(ent.get("_id") or "")
    now = documents.now_iso()
    before = _entity_snapshot(ent)
    updated = dict(ent)
    updated["status"] = "retired"
    updated["membershipProposal"] = None
    updated["conflictProposal"] = None
    updated["pendingParents"] = []
    updated["updatedAt"] = now
    updated["decidedBy"] = operator
    updated["decidedAt"] = now
    store.upsert_entity(updated)
    for alias in store.aliases(state="active"):
        if str(alias.get("sectorId") or "") != eid:
            continue
        rejected = dict(alias)
        rejected["state"] = "rejected"
        rejected["note"] = "已裁决忽略：实体退役"
        rejected["decidedBy"] = operator
        rejected["decidedAt"] = now
        store.upsert_alias(rejected)
        _audit(store, alias["_id"], {"state": "active", "sectorId": eid},
               {"state": "rejected"}, operator, batch)
    for other in store.entities():
        if str(other.get("_id")) == eid:
            continue
        old_parents = [str(p) for p in other.get("parents") or []]
        parents = [p for p in old_parents if p != eid]
        if parents == old_parents:
            continue
        doc = dict(other)
        doc["parents"] = parents
        doc["updatedAt"] = now
        store.upsert_entity(doc)
    documents.refresh_children(store)
    _audit(store, row_id, before, _entity_snapshot(updated), operator, batch)
    return True


def _apply_cross_source(store: SectorMasterStore, db: Any, row: dict, decision: str, *,
                        operator: str, batch: str) -> bool | str:
    ent = store.entity(str(row["ref"]["id"]))
    if ent is None:
        return "实体不存在"
    before = _entity_snapshot(ent)
    now = documents.now_iso()
    if decision == "同意":
        _audit(store, row["id"], before, before, operator, batch)
        return True    # 只读行按规则维持产业树节点，同意即无操作
    if decision.replace(" ", "") == "改为KPL成分":
        norm = rules.normalize_name(ent.get("name"))
        kpl = sources.load_kpl_themes(db)
        tids = {str(t) for t in (kpl.get("byName") or {}).get(norm) or []}
        mc = dict(ent.get("membership") or {})
        mc["policy"] = "kpl_theme"
        mc["themeIds"] = sorted({str(t) for t in mc.get("themeIds") or []} | tids)
        updated = dict(ent)
        updated["membership"] = mc
        updated["updatedAt"] = now
        updated["decidedBy"] = operator
        updated["decidedAt"] = now
        store.upsert_entity(updated)
        _audit(store, row["id"], before, _entity_snapshot(updated), operator, batch)
        return True
    if decision.startswith("改为"):
        return "只读行仅支持 改为KPL成分"
    return f"无法识别的裁决: {decision}"


def _apply_size(store: SectorMasterStore, row: dict, decision: str, *,
                operator: str, batch: str) -> bool | str:
    ent = store.entity(str(row["ref"]["id"]))
    if ent is None:
        return "实体不存在"
    before = _entity_snapshot(ent)
    if decision == "同意":
        mc = dict(ent.get("membership") or {})
        mc["reviewed"] = True
        updated = dict(ent)
        updated["membership"] = mc
        updated["updatedAt"] = documents.now_iso()
        updated["decidedBy"] = operator
        updated["decidedAt"] = documents.now_iso()
        store.upsert_entity(updated)
        _audit(store, row["id"], before, _entity_snapshot(updated), operator, batch)
        return True
    if decision == "否决":
        _audit(store, row["id"], before, before, operator, batch)
        return True    # 维持越界待审，不放行
    return f"无法识别的裁决: {decision}"
