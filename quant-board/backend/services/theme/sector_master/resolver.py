# -*- coding: utf-8 -*-
"""板块主数据单一解析器：名字 → 实体 → 按日成员 → 主归属索引。

所有消费链（读口、适配层、提案扫描）一律经本模块取板块与成员，链内不得
自建查找兜底。进程内缓存 300 秒、按 db 实例隔离（缓存条目持有 db 强引用，
防 id 复用串库）；读库失败不进缓存（下次重试），并以 None / 空结构降级，
不向读口主链抛异常。
"""
from __future__ import annotations

import time
from datetime import date as _date
from datetime import datetime as _datetime
from typing import Any

from backend.analysis.theme import sector_master_rules as rules
from backend.services.theme.sector_master.builder import build_snapshot
from backend.services.theme.sector_master.store import SectorMasterStore

_CACHE_TTL_S = 300.0
_CACHE: dict[int, tuple[float, dict]] = {}
_SNAP_CACHE: dict[int, dict[str, tuple[float, dict, dict]]] = {}
# 懒构建重入守卫：(id(db), date) → db（持强引用防 id 复用）。构建链内部再取
# 同一日快照（名字全集→粗桶主名→主索引→懒构建）时不递归构建，直接按旧档回落，
# 防构建环把一次读放大成递归重建。
_BUILDING: dict[tuple[int, str], Any] = {}


def reset_sector_master_cache() -> None:
    """清空解析器进程内缓存（换库 / 导入发布 / 快照写入后刷新用）。"""
    _CACHE.clear()
    _SNAP_CACHE.clear()
    _BUILDING.clear()


def registry(db: Any) -> dict:
    """实体 + 别名 + 发布版本的进程内注册表（300s 缓存）。

    返回 {"version", "entities": {sectorId: 文档}, "aliases": {归一名: 文档},
    "loadedAt", "db"}；version 取发布文档 version（未发布为 draft）。读库失败
    返回空 entities/aliases 且带 reason，不写缓存。
    """
    key = id(db)
    now = time.monotonic()
    hit = _CACHE.get(key)
    if hit is not None and now - hit[0] < _CACHE_TTL_S:
        return hit[1]
    try:
        store = SectorMasterStore(db)
        entities = {str(e.get("_id")): e for e in store.entities() if e.get("_id")}
        aliases = {str(a.get("_id")): a for a in store.aliases() if a.get("_id")}
        version = str((store.release() or {}).get("version") or "draft")
    except Exception as exc:  # noqa: BLE001 — 读库失败结构化降级，不进缓存
        return {"version": None, "entities": {}, "aliases": {}, "loadedAt": None,
                "reason": f"read_failed: {type(exc).__name__}"}
    reg = {"version": version, "entities": entities, "aliases": aliases,
           "loadedAt": _datetime.now().isoformat(timespec="seconds"), "db": db}
    _CACHE[key] = (now, reg)
    return reg


def resolve_sector(name: object, db: Any) -> dict | None:
    """板块名 → 实体（只认 state=active 的别名且目标实体 status=active）。

    未解析如实返回 None，调用方把名字记入快照 unresolvedNames；不做运行时
    模糊兜底。
    """
    norm = rules.normalize_name(name)
    if not norm:
        return None
    reg = registry(db)
    alias = (reg.get("aliases") or {}).get(norm)
    if not alias or alias.get("state") != "active":
        return None
    sector_id = str(alias.get("sectorId") or "")
    entity = (reg.get("entities") or {}).get(sector_id)
    if not entity or entity.get("status") != "active":
        return None
    return {"sectorId": sector_id,
            "name": str(entity.get("name") or ""),
            "type": str(entity.get("type") or ""),
            "policy": str((entity.get("membership") or {}).get("policy") or "")}


def link_key(board: object, sector_id: object = None, db: Any = None) -> str | None:
    """跨档关联键：已挂实体 ID 的行按 ID；未挂 ID 的行（切换前档）按当前别名表把
    板块名解析成实体 ID；解析失败的名字退回归一名精确等值键（不猜）。空名返回 None。
    """
    sid = str(sector_id or "").strip()
    if sid:
        return f"id:{sid}"
    hit = resolve_sector(board, db) if db is not None else None
    if hit is not None:
        return f"id:{hit['sectorId']}"
    norm = rules.normalize_name(board)
    return f"name:{norm}" if norm else None


def snapshot_for(date: str, db: Any, *, today: str | None = None,
                 allow_lazy: bool = True) -> dict | None:
    """date 的板块日成员快照（当日 08:50 档口径，历史重放不取未来）。

    当日档存在直接返回；date 恰为 today（默认本地日期）、allow_lazy 开启且
    当日为交易日而无档时懒构建（builtBy=lazy）；其余情形取 _id ≤ date 的
    最新一档；皆无返回 None（历史无档 = 不可考）。
    """
    return _get(date, db, today=today, allow_lazy=allow_lazy)[0]


def _is_trading_day(date: str) -> bool:
    """当日是否交易日（日历不可用按非交易日处理：不触发懒构建）。"""
    try:
        from backend.snapshot_collector.trading_calendar import is_trading_day_cached
        return bool(is_trading_day_cached(_date.fromisoformat(date))[0])
    except Exception:  # noqa: BLE001
        return False


def _cached(db: Any, key: str, loader: Any) -> tuple[dict | None, dict]:
    """快照档及其反向索引（code6 → sectorId 列表）的进程内缓存。

    同一档在一次进程内只读库一次；无档 / 读失败不进缓存，下次重试。
    缓存条目持有 db 强引用（与 registry 同规），防 db 对象回收后 id 复用串档。
    """
    now = time.monotonic()
    per_db = _SNAP_CACHE.setdefault(id(db), {})
    hit = per_db.get(key)
    if hit is not None and now - hit[0] < _CACHE_TTL_S and hit[3] is db:
        return hit[1], hit[2]
    try:
        snap = loader()
    except Exception:  # noqa: BLE001 — 读库失败降级为无快照，不进缓存
        return None, {}
    if snap is None:
        return None, {}
    reverse: dict[str, list[str]] = {}
    for sid in sorted((snap.get("sectors") or {})):
        for code in (snap.get("sectors") or {})[sid].get("codes") or []:
            reverse.setdefault(str(code), []).append(str(sid))
    per_db[key] = (now, snap, reverse, db)
    return snap, reverse


def _get(date: str, db: Any, *, today: str | None = None,
         allow_lazy: bool = True) -> tuple[dict | None, dict]:
    """取板块日成员快照（档 + 反向索引），懒构建与旧档回落的次序在此单点。

    构建进行中对同一日的再入不重复构建（旧档回落，无旧档 = 不可考），防
    构建链内部取名字全集/粗桶主名时形成 sources→resolver→builder 递归环。
    """
    date = str(date or "").strip()
    if not date:
        return None, {}
    store = SectorMasterStore(db)
    snap, reverse = _cached(db, date, lambda: store.snapshot(date))
    if snap is not None:
        return snap, reverse
    lazy_ok = bool(allow_lazy and date == (today or _date.today().isoformat())
                   and _is_trading_day(date))
    build_key = (id(db), date)
    if lazy_ok and build_key not in _BUILDING:
        _BUILDING[build_key] = db
        built = False
        try:
            try:
                result = build_snapshot(db, date, built_by="lazy")
                built = bool(result.get("ok"))
            except Exception:  # noqa: BLE001 — 懒构建失败回落旧档
                built = False
        finally:
            _BUILDING.pop(build_key, None)
        if built:
            _SNAP_CACHE.pop(id(db), None)
            snap, reverse = _cached(db, date, lambda: store.snapshot(date))
            if snap is not None:
                return snap, reverse
    return _cached(db, f"<={date}", lambda: store.latest_snapshot(up_to=date))


def members_of(sector_id: str, date: str, db: Any, **kw: Any) -> dict | None:
    """实体在板块日 date 的成员（无快照或快照无该实体返回 None）。"""
    sid = str(sector_id or "")
    if not sid:
        return None
    snap = snapshot_for(date, db, **kw)
    row = ((snap or {}).get("sectors") or {}).get(sid)
    if not isinstance(row, dict):
        return None
    return {"sectorId": sid,
            "codes": list(row.get("codes") or []),
            "n": int(row.get("n") or 0),
            "policy": row.get("policy"),
            "confidence": row.get("confidence"),
            "basisDate": row.get("basisDate"),
            "snapshotDate": str((snap or {}).get("_id") or "")}


def members_of_name(name: object, date: str, db: Any, **kw: Any) -> dict | None:
    """板块名解析后取成员（未解析返回 None）。"""
    resolved = resolve_sector(name, db)
    if resolved is None:
        return None
    return members_of(resolved["sectorId"], date, db, **kw)


def profile(code: object, date: str, db: Any, **kw: Any) -> list[dict]:
    """个股多归属清单（快照内所有包含该股的实体），按 sectorId 升序。"""
    code6 = rules.code6(code)
    if not code6:
        return []
    _snap, reverse = _get(date, db, **kw)
    entities = (registry(db).get("entities") or {})
    return [{"sectorId": sid,
             "name": str((entities.get(sid) or {}).get("name") or ""),
             "type": str((entities.get(sid) or {}).get("type") or "")}
            for sid in reverse.get(code6) or []]


def top_membership(code: object, date: str, db: Any, **kw: Any) -> str | None:
    """个股展示归属：所属实体中快照成员数最多者的标准名（链顶，不要求粗桶）。

    展示行每股只出一个板块名的单源（试盘页等展示面用；计数/筛选仍用全归属
    profile）。事件/风格桶不参与（泛板块不作展示归属）；并列取 sectorId 最小；
    无实体归属返回 None（展示面如实未解析，不伪 0）。
    """
    code6 = rules.code6(code)
    if not code6:
        return None
    snap, reverse = _get(date, db, **kw)
    ids = reverse.get(code6) or []
    if not ids or snap is None:
        return None
    entities = (registry(db).get("entities") or {})
    sectors = snap.get("sectors") or {}
    best: tuple | None = None
    for sid in ids:
        ent = entities.get(sid) or {}
        if ent.get("type") in ("event", "style") or not ent.get("name"):
            continue
        n = len((sectors.get(sid) or {}).get("codes") or [])
        key = (-n, str(sid))
        if best is None or key < best[0]:
            best = (key, str(ent.get("name") or ""))
    return (best[1] or None) if best else None


def primary_index(date: str, db: Any, **kw: Any) -> tuple[dict[str, str], dict]:
    """板块日主归属索引（构建时按择序算好，适配层直接取用）。

    返回 (primary 拷贝, {"snapshotDate", "version", "codes", "stale"})；
    stale=快照日 ≠ date（历史重放取到旧档）。无快照 → ({}, {"reason":
    "snapshot_missing"})。
    """
    snap = snapshot_for(date, db, **kw)
    if not snap:
        return {}, {"reason": "snapshot_missing"}
    primary = dict(snap.get("primary") or {})
    snap_date = str(snap.get("_id") or "")
    return primary, {"snapshotDate": snap_date, "version": snap.get("version"),
                     "codes": len(primary), "stale": snap_date != str(date)}


def event_bucket_names(db: Any) -> set[str]:
    """事件/风格桶词表（active 实体标准名 ∪ 指向它们的 active 别名及其原始写法）。

    供事件桶过滤的调用点统一取用；读库失败返回空集。
    """
    reg = registry(db)
    entities = reg.get("entities") or {}
    bucket_ids = {sid for sid, e in entities.items()
                  if e.get("status") == "active" and e.get("type") in ("event", "style")}
    out: set[str] = set()
    for sid in bucket_ids:
        name = str(entities[sid].get("name") or "")
        if name:
            out.add(name)
    for alias_id, alias in (reg.get("aliases") or {}).items():
        if alias.get("state") == "active" and str(alias.get("sectorId") or "") in bucket_ids:
            out.add(str(alias_id))
            out.update(str(r) for r in (alias.get("rawNames") or ()) if r)
    return out
