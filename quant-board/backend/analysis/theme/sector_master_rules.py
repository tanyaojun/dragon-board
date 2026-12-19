# -*- coding: utf-8 -*-
"""板块主数据纯函数层：名字归一、成员定源、主归属、快照摘要与批次时效判定。

单一实现约束：任何链不得本地复刻这些规则；输入一律为调用方从镜像集合读出的
纯 dict/set 结构，本模块零 I/O、不依赖服务层与运维层。
"""
from __future__ import annotations

import bisect
import hashlib
import re

# 名字后缀（长的先去；仅当去后缀后非空才生效）
_SUFFIXES = ("概念板块", "概念", "板块")
# 尾部纯数字计数括号，如「半导体(3)」
_TRAILING_COUNT_PAREN = re.compile(r"\(\d+\)$")


def normalize_name(value: object) -> str:
    """板块名归一（别名注册与解析的唯一入口口径）。

    去首尾空白 → 全角括号转半角 → 去尾部纯数字计数括号（「半导体(3)」→「半导体」）
    → 去尾部 概念板块/概念/板块 后缀（长的先去，仅当去后缀后非空）。
    不做大小写折叠，不做运行时模糊匹配。
    """
    name = str(value or "").strip().replace("（", "(").replace("）", ")")
    name = _TRAILING_COUNT_PAREN.sub("", name).strip()
    for suffix in _SUFFIXES:
        if name.endswith(suffix) and len(name) > len(suffix):
            name = name[: -len(suffix)].strip()
            break
    return name


def code6(value: object) -> str:
    """个股代码取后 6 位（兼容 sh/sz/bj 前缀与裸 6 位串）；空值返回空串。"""
    return str(value or "").strip()[-6:]


def member_diff_ratio(a: set, b: set) -> float | None:
    """两组成员的规模差异占比：|len(a)-len(b)| / max(len(a), len(b))。

    用于同名板块跨来源成员集的差异判据；两组皆空返回 None（无可比规模）。
    """
    la, lb = len(a), len(b)
    if la == 0 and lb == 0:
        return None
    return abs(la - lb) / max(la, lb)


def bigram_similarity(a: str, b: str) -> float:
    """名字相似度：字符二元组集合的 Jaccard 系数。

    任一方长度 <2 时无二元组可比：相等记 1.0，否则记 0.0。仅用于离线提案
    打分，不参与运行时解析。
    """
    sa, sb = str(a or ""), str(b or "")
    if len(sa) < 2 or len(sb) < 2:
        return 1.0 if sa == sb else 0.0
    grams_a = {sa[i:i + 2] for i in range(len(sa) - 1)}
    grams_b = {sb[i:i + 2] for i in range(len(sb) - 1)}
    union = grams_a | grams_b
    if not union:
        return 1.0
    return len(grams_a & grams_b) / len(union)


def display_name(entity: dict, entity_by_id: dict[str, dict]) -> str:
    """实体的主归属显示名。

    coarse 实体取自身标准名；industry 实体的 parents 中存在 coarse 实体时取
    该 coarse 的标准名（多个 coarse 父取 sectorId 字典序最小者）；其余取自身
    标准名。parents 中不在 entity_by_id 里的引用跳过。
    """
    entity = entity or {}
    name = str(entity.get("name") or "")
    if entity.get("type") == "coarse":
        return name
    if entity.get("type") == "industry":
        parent_ids = sorted(str(p) for p in entity.get("parents") or [])
        for pid in parent_ids:
            parent = entity_by_id.get(pid)
            if parent is not None and parent.get("type") == "coarse":
                return str(parent.get("name") or "")
    return name


def primary_attribution(ordered_nodes: list[tuple[str, set[str]]],
                        node_entity: dict[str, str],
                        entity_by_id: dict[str, dict]) -> dict[str, str]:
    """个股主归属：依次遍历产业树节点（节点 _id 升序），首个收录该股的节点
    决定归属，值为该节点所属实体的显示名。

    不在 node_entity 里的节点跳过（无主实体）；一股落在多个节点时只保留
    首个归属（主归属单值语义）。
    """
    out: dict[str, str] = {}
    for node_code, codes in ordered_nodes:
        sector_id = node_entity.get(node_code)
        if not sector_id:
            continue
        name = display_name(entity_by_id.get(sector_id) or {}, entity_by_id)
        for code in codes:
            if code and code not in out:
                out[code] = name
    return out


def resolve_node_entities(claims: dict[str, set[str]],
                          entity_by_id: dict[str, dict]) -> tuple[dict[str, str], list[dict]]:
    """产业树节点 → 实体的唯一归属与冲突清单。

    一个节点只归属一个实体。节点同时被产业实体与其 coarse 父实体引用是正常的
    父子结构（粗桶成员含子节点成分）：取 coarse 父实体，不算冲突。其余多归属
    取 sectorId 字典序最小者，并记入 conflicts。
    """
    node_entity: dict[str, str] = {}
    conflicts: list[dict] = []
    for node_code in sorted(claims):
        sector_ids = sorted(str(s) for s in claims.get(node_code) or ())
        if not sector_ids:
            continue
        claimed = set(sector_ids)
        covered = set(sector_ids)
        for sid in sector_ids:
            parents = {str(p) for p in (entity_by_id.get(sid) or {}).get("parents") or []}
            if parents & claimed:
                covered.discard(sid)
        chosen = sorted(covered) or sector_ids
        node_entity[node_code] = chosen[0]
        if len(chosen) > 1:
            conflicts.append({"nodeCode": node_code, "sectorIds": chosen})
    return node_entity, conflicts


def pick_node_per_name(nodes: dict) -> tuple[dict[str, str], dict[str, list[str]]]:
    """产业树同名节点择一：一个归一名只对应一个被选节点。

    择序：批次日期最新 → 成分只数最多 → 节点 code 字典序最小；无批次的节点排在
    有批次的之后。nodes 为 {节点code: {name, codes, batchDate}}，返回 (chosen
    = {归一名: 被选节点 code}, dropped = {归一名: [落选节点 code… 升序]})，dropped
    只含重名。落选节点不进实体引用，由调用方记录备查。
    """
    grouped: dict[str, list[str]] = {}
    for code in sorted(str(c) for c in nodes):
        name = normalize_name((nodes.get(code) or {}).get("name"))
        if name:
            grouped.setdefault(name, []).append(code)
    chosen: dict[str, str] = {}
    dropped: dict[str, list[str]] = {}
    for name, codes in grouped.items():
        best_code, best_key = "", None
        for code in codes:   # code 升序遍历，只有严格更优才替换 → 并列取 code 最小者
            node = nodes.get(code) or {}
            key = (str(node.get("batchDate") or ""), len(node.get("codes") or ()))
            if best_key is None or key > best_key:
                best_code, best_key = code, key
        chosen[name] = best_code
        if len(codes) > 1:
            dropped[name] = [code for code in codes if code != best_code]
    return chosen, dropped


def entity_members(policy: str, *, node_codes: list[str], theme_ids: list[str],
                   tag_names: list[str], window_days: int,
                   tree_nodes: dict[str, dict], kpl_themes: dict[str, dict],
                   tag_counts: dict[str, dict]) -> dict:
    """按成员定源规则计算实体成员集。

    - tree_node / children_union：引用节点的成分并集，置信 strong，basisDate
      取各节点 batchDate 的最小值（全部缺批为 None）；
    - kpl_theme：引用题材的成分并集，置信 strong，basisDate 为 None（刷新时间
      由调用方在快照层记 kplRefreshedAt）；
    - tag_cooccurrence：引用标签出现日数 ≥1 的个股并集（window_days 窗口在
      计数端生效），置信 weak；
    - none 或未知值：空成员、置信 none。
    missing 只收集引用了但不存在的产业树节点与 KPL 题材（标签缺数据不算缺失）。
    """
    codes: set[str] = set()
    missing: list[str] = []
    confidence = "none"
    basis_date: str | None = None
    if policy in ("tree_node", "children_union"):
        confidence = "strong"
        batch_dates: list[str] = []
        for nc in node_codes:
            node = tree_nodes.get(str(nc))
            if node is None:
                missing.append(str(nc))
                continue
            codes |= set(node.get("codes") or ())
            batch = node.get("batchDate")
            if batch:
                batch_dates.append(str(batch))
        basis_date = min(batch_dates) if batch_dates else None
    elif policy == "kpl_theme":
        confidence = "strong"
        for tid in theme_ids:
            theme = kpl_themes.get(str(tid))
            if theme is None:
                missing.append(str(tid))
                continue
            codes |= set(theme.get("codes") or ())
    elif policy == "tag_cooccurrence":
        confidence = "weak"
        for tag in tag_names:
            for code, days in (tag_counts.get(str(tag)) or {}).items():
                try:
                    seen = int(days)
                except (TypeError, ValueError):
                    continue
                if seen >= 1:
                    codes.add(str(code))
    return {"codes": codes, "confidence": confidence,
            "basisDate": basis_date, "missing": sorted(set(missing))}


def snapshot_digest(sectors: dict) -> str:
    """快照摘要指纹：sectorId 升序逐行「sectorId:code,code,…」拼接后取 sha1
    前 16 位（行内 codes 升序）。同输入必同输出，用于快照可复现校验。"""
    lines: list[str] = []
    for sid in sorted(sectors):
        sec = sectors.get(sid) or {}
        codes = ",".join(sorted(str(c) for c in (sec.get("codes") or ()) if c))
        lines.append(f"{sid}:{codes}\n")
    return hashlib.sha1("".join(lines).encode("utf-8")).hexdigest()[:16]


def stale_tree_nodes(tree_batches: dict[str, str | None], trading_dates: list[str],
                     as_of: str, max_days: int = 7) -> list[dict]:
    """产业树节点批次时效：返回批次落后超过 max_days 个交易日的节点。

    交易日轴 = trading_dates 升序且 ≤ as_of 的部分；ageDays = 轴上
    (batchDate, as_of] 的天数，batchDate 不在轴上时自轴上第一个 ≥ batchDate
    的日期起算（含当日）。batchDate 为 None 或轴为空时 ageDays 记 None 且
    节点照常返回（时效不可考，由调用方按不可考处理）。
    """
    axis = sorted({str(d) for d in (trading_dates or []) if d and str(d) <= as_of})
    out: list[dict] = []
    for code in sorted(tree_batches):
        batch = tree_batches.get(code)
        batch_str = str(batch) if batch else None
        if not axis or batch_str is None:
            out.append({"code": code, "batchDate": batch_str, "ageDays": None})
            continue
        age = len(axis) - bisect.bisect_right(axis, batch_str)
        if age > max_days:
            out.append({"code": code, "batchDate": batch_str, "ageDays": age})
    return out
