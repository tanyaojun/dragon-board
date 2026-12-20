# -*- coding: utf-8 -*-
"""master 模式原语适配：以主数据解析器为单一事实源，输出与 legacy 原语同形。

各适配只换名字/成员来源，不改编读数定义；未解析名如实
返回空 / None 并按 reason 披露，不做运行时模糊兜底。日期缺省 = 当日（懒构建
口径与解析器一致），历史回放显式传 date。
"""
from __future__ import annotations

from datetime import date as _date
from typing import Any

from backend.services.theme.sector_master import resolver

# 事件/风格桶实体类型（event_bucket_names 的实体域）
_BUCKET_TYPES = {"event", "style"}


def _entities(db: Any) -> dict:
    return resolver.registry(db).get("entities") or {}


def _today() -> str:
    return _date.today().isoformat()


def coarse_ancestor_name(sector_id: str, entities: dict) -> str | None:
    """实体 → 最近粗桶祖先标准名（自身是 coarse 即自指；无粗桶祖先返回 None）。

    沿 parents 上溯，环与缺席按不可考处理（返回 None），不做模糊兜底。
    """
    seen: set[str] = set()
    current = str(sector_id or "")
    while current and current not in seen:
        seen.add(current)
        ent = entities.get(current)
        if not ent or ent.get("status") != "active":
            return None
        if ent.get("type") == "coarse":
            return str(ent.get("name") or "") or None
        parents = [str(p) for p in (ent.get("parents") or []) if p]
        current = sorted(parents)[0] if parents else ""
    return None


def root_alias_map_master(db: Any) -> dict[str, str]:
    """active 别名 → 目标实体标准名（root_alias_map 的 master 形）。

    实体标准名自身不在表内（调用方 alias.get(s, s) 未命中回落原值同效）；
    解析失败返回空表（registry 降级时 entities/aliases 为空），不抛异常。
    """
    reg = resolver.registry(db)
    entities = reg.get("entities") or {}
    out: dict[str, str] = {}
    for alias_id, alias in (reg.get("aliases") or {}).items():
        if alias.get("state") != "active":
            continue
        ent = entities.get(str(alias.get("sectorId") or ""))
        if not ent or ent.get("status") != "active":
            continue
        name = str(ent.get("name") or "")
        if name:
            out[str(alias_id)] = name
    return out


def root_index_master(db: Any) -> dict[str, str]:
    """实体名/别名 → 粗桶祖先标准名（root_index 的 master 形）。

    有粗桶祖先映射到祖先标准名，无粗桶祖先（含 coarse 自身）映射到自身标准名；
    供「名字 → 粗桶口径」的调用点归一（与 root_alias_map 的标准名归一分层）。
    """
    entities = _entities(db)
    out: dict[str, str] = {}
    for sid, ent in entities.items():
        if ent.get("status") != "active":
            continue
        name = str(ent.get("name") or "")
        if not name:
            continue
        # 有粗桶祖先归到祖先；无粗桶祖先（含 coarse 自身）映射到自身标准名
        out[name] = coarse_ancestor_name(sid, entities) or name
    for alias_id, target in root_alias_map_master(db).items():
        ent = _by_name(target, entities)
        if ent is None:
            continue
        coarse = coarse_ancestor_name(str(ent.get("_id") or ""), entities)
        if coarse:
            out[str(alias_id)] = coarse
    return out


def _by_name(name: str, entities: dict) -> dict | None:
    for ent in entities.values():
        if ent.get("status") == "active" and str(ent.get("name") or "") == name:
            return ent
    return None


def board_index_master(db: Any, date: str | None = None,
                       allow_lazy: bool = True) -> tuple[dict[str, str], dict[str, Any]]:
    """code6 → 主归属标准名（board_index 的 master 形，快照 primary 直取）。

    meta 键与 legacy 对齐：batchDate=快照日（成员基准日）、nodes=快照实体数、
    codes=可归属个股数；快照缺失 → 空索引 + reason=snapshot_missing（不抛异常）。
    """
    day = str(date or _today())
    primary, pmeta = resolver.primary_index(day, db, allow_lazy=allow_lazy)
    if not primary:
        return {}, {"batchDate": None, "nodes": 0, "codes": 0,
                    "reason": pmeta.get("reason") or "snapshot_missing"}
    snap = resolver.snapshot_for(day, db, allow_lazy=allow_lazy)
    meta: dict[str, Any] = {"batchDate": str((snap or {}).get("_id") or ""),
                            "nodes": len((snap or {}).get("sectors") or {}),
                            "codes": len(primary)}
    if pmeta.get("stale"):
        meta["stale"] = True   # 历史重放取到旧档（≤date 最新档）
    return dict(primary), meta


def _label_group_standard_names(db: Any, group_names: list[str]) -> dict[str, str]:
    """打标分组名 → 标准名（未解析保留原名；事件/风格桶不在表内，调用方按缺席排除）。"""
    out: dict[str, str] = {}
    entities = _entities(db)
    for raw in group_names:
        name = str(raw or "").strip()
        if not name or name in out:
            continue
        resolved = resolver.resolve_sector(name, db)
        if resolved is None:
            out[name] = name
            continue
        ent = entities.get(resolved["sectorId"]) or {}
        if ent.get("type") in _BUCKET_TYPES:
            continue
        out[name] = resolved["name"]
    return out


def board_attribution_master(db: Any, rows: dict, date: str | None = None,
                             allow_lazy: bool = True) -> dict[str, dict]:
    """{code6: {board, boardBridge, boardHist, labelGroups}} 的 master 形。

    board=快照主归属标准名；boardBridge=其余主数据归属标准名（含题材概念）；
    boardHist 退役为空（历史档读侧按别名表解析）；labelGroups=当日打标分组名
    解析出的标准名（事件/风格桶排除，未解析保留原名）；boardDisplay=展示归属
    单源（韭研打标分组名优先，无分组时取所属实体中快照成员数最多者，即链顶，
    不要求粗桶；事件/风格桶不参与；均无= None）。快照缺失 → 全部
    board=None（reason 由 meta 口径另行披露），不做模糊兜底。
    """
    day = str(date or _today())
    primary, _pmeta = resolver.primary_index(day, db, allow_lazy=allow_lazy)
    out: dict[str, dict] = {}
    for code in (rows or {}):
        c6 = str(code)[-6:]
        prof = resolver.profile(c6, day, db, allow_lazy=allow_lazy)
        names = [str(p.get("name") or "") for p in prof if p.get("name")]
        board = primary.get(c6)
        bridge = [n for n in names if n != board]
        out[c6] = {"board": board, "boardBridge": bridge, "boardHist": [],
                   "labelGroups": []}
    if not out:
        return out
    try:
        from backend.services.theme.sector_master import sources
        fields = sources.load_action_fields_fallback(db, day)
    except Exception:  # noqa: BLE001 — 打标档读取失败 labelGroups 留空，不阻断主链
        fields = []
    if fields:
        std = _label_group_standard_names(
            db, [str((f or {}).get("name") or "") for f in fields])
        for field in fields:
            gname = std.get(str((field or {}).get("name") or "").strip())
            if not gname:
                continue   # 事件/风格桶：缺席即排除
            for s in field.get("stocks") or []:
                c6 = str((s or {}).get("code") or "")[-6:]
                if c6 in out and gname not in out[c6]["labelGroups"]:
                    out[c6]["labelGroups"].append(gname)
    for c6, e in out.items():
        # 展示归属单源：分组名优先（fields 序即韭研 final 序，首个在先）；
        # 无分组取链顶实体（成员数最多，不要求粗桶）；均无= None 如实未解析
        e["boardDisplay"] = (e["labelGroups"][0] if e["labelGroups"]
                             else resolver.top_membership(c6, day, db,
                                                          allow_lazy=allow_lazy))
    return out


def static_members_master(db: Any, board: str, date: str | None = None,
                          allow_lazy: bool = True) -> dict:
    """板块静态全成分（static_members 的 master 形）：解析板块名后取快照成员。

    返回键与 legacy 对齐：mapped/codes(set)/industries/batchDates/sharesMedian
    （master 无股本次口径，sharesMedian=None）；未解析 → mapped=False + reason。
    """
    day = str(date or _today())
    m = resolver.members_of_name(board, day, db, allow_lazy=allow_lazy)
    if m is None:
        return {"mapped": False, "reason": "主数据未解析"}
    return {"mapped": True, "codes": {str(c)[-6:] for c in m.get("codes") or []},
            "industries": [f"{board}({m.get('n') or 0})"],
            "batchDates": [str(m.get("snapshotDate") or "")],
            "sharesMedian": None}
