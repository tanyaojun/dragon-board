# -*- coding: utf-8 -*-
"""竞价冻结板块节点（sector-nodes auction）结算与读口。

单一事实源分轨：收盘定档=sector_nodes v5（16:20 盘后链）不动；本模块=9:27:00
冻结的竞价口径节点（集合 `hotlist_jev_auction_sector_nodes`，
`_id={date}:AUCTION_SECTOR_NODES`，确定性输出幂等覆盖）。

原料单源：kpl_auction_matched（池内竞价终值权威）→ market_quotes_auction
（9:26:35 全市场快照落库，池外补源）→ T-1 SECTOR_NODES rows
（prev_node/n1/prev_first/龙一）→ _promotion_stats（昨日二分封板池）→
jiuyan_board.board_index（板块成员宇宙，产业树一级单点归属粗桶主名）。
涨停判定线=core/limit_rules 单源（9.8/19.8/29.8），禁硬编码。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from backend.analysis.hotlist.jev_driver_ammo import DEFAULT_DATASET_ID
from backend.analysis.hotlist.sector_nodes_auction import (
    AUCTION_NODE_VERSION,
    classify_auction_board_day,
)
from backend.core.limit_rules import is_limit_up_pct
from backend.operations.auction_market_snapshot import load_auction_snapshot

COLLECTION = "hotlist_jev_auction_sector_nodes"

# 冻结门：9:26:35 快照落库 → 9:27:00 起可冻结
_FREEZE_GATE = (9, 27, 0)


def shanghai_now() -> datetime:
    return datetime.now(timezone(timedelta(hours=8)))


def auction_nodes_due(date: str) -> bool:
    """冻结门：历史日=可算（原料在档）；当日=≥9:27:00；未来日=不可算。"""
    now = shanghai_now()
    today = now.strftime("%Y-%m-%d")
    if date < today:
        return True
    if date != today:
        return False
    return (now.hour, now.minute, now.second) >= _FREEZE_GATE


def _prev_nodes_doc(db: Any, date: str) -> dict[str, Any]:
    """T-1 节点档（tradingDate < date 最新档；缺档返回空 doc，fail-visible 注记）。"""
    return db["hotlist_jev_sector_nodes"].find_one(
        {"tradingDate": {"$lt": date, "$ne": None}},
        sort=[("tradingDate", -1)]) or {}


def _auction_pct_of(code: str, matched_rows: dict[str, Any],
                    snap_rows: dict[str, Any]) -> tuple[float | None, str | None]:
    """单股竞价涨幅：matched（池内权威）→ 快照（腾讯补源）→ None（fail-visible）。"""
    m = matched_rows.get(code)
    if isinstance(m, dict) and isinstance(m.get("pct"), (int, float)):
        return float(m["pct"]), "matched"
    s = snap_rows.get(code)
    if isinstance(s, dict) and isinstance(s.get("pct"), (int, float)):
        return float(s["pct"]), "snapshot"
    return None, None


def _prev_count_of(db: Any, date: str, board: str) -> int | None:
    """rows 不在档板块的 n1 兜底：board_count_history 尾值（无值 None 不伪 0）。"""
    try:
        from backend.operations.theme_leader_baseline import board_count_history
        hist = (board_count_history(db, date, days=3) or {}).get(board) or []
        return int(hist[-1][1]) if hist else None
    except Exception:
        return None


def _prom_a_of(b: str, base_by_board: dict[str, set[str]],
               matched_rows: dict[str, Any], snap_rows: dict[str, Any]) -> int | None:
    """竞价晋级数：昨日封板池∩板块 中今日竞价涨停家数；池不可算 → None。"""
    if not base_by_board:
        return None
    n = 0
    for c in base_by_board.get(b, set()):
        pct, _ = _auction_pct_of(c, matched_rows, snap_rows)
        if pct is not None and is_limit_up_pct(pct, c):
            n += 1
    return n


def settle_auction_sector_nodes(db: Any, date: str) -> dict[str, Any]:
    """竞价冻结节点结算（取数→判定→落库幂等覆盖；原料缺 fail-visible 不伪 0）。"""
    now = shanghai_now()
    meta: dict[str, Any] = {}
    # ── 原料 ──
    prev_doc = _prev_nodes_doc(db, date)
    prev_rows: dict[str, dict[str, Any]] = {}
    for r in (prev_doc.get("rows") or []):
        b = str(r.get("board") or "").strip()
        if b:
            prev_rows[b] = r
    meta["prevDate"] = prev_doc.get("tradingDate")
    meta["prevRowCount"] = len(prev_rows)
    if not prev_rows:
        meta["prevDocMissing"] = "T-1 SECTOR_NODES 档缺（prev_node 不可考，先手/冰点不判）"
    mdoc = db["kpl_auction_matched"].find_one({"_id": date}) or {}
    matched_rows: dict[str, Any] = mdoc.get("rows") or {}
    snap_doc = load_auction_snapshot(db, date) or {}
    snap_rows: dict[str, Any] = snap_doc.get("rows") or {}
    meta["snapshotTs"] = snap_doc.get("ts")
    meta["snapshotLate"] = bool(snap_doc.get("late"))
    meta["matchedN"] = len(matched_rows)
    meta["snapshotN"] = len(snap_rows)
    if not snap_rows:
        meta["snapshotMissing"] = "竞价快照缺档（market_quotes_auction 无当日档，池外成员竞价涨幅不可考）"

    try:
        from backend.services.jev import jiuyan_board
        b_idx, b_meta = jiuyan_board.board_index(db)
    except Exception as exc:  # noqa: BLE001 — 板块宇宙不可得 → 整档 degraded
        b_idx, b_meta = {}, {"nodes": 0, "codes": 0,
                             "reason": f"{type(exc).__name__}: {exc}"}
    meta["boardMeta"] = b_meta
    # 粗桶同义归一（v5 读口同款；b_idx 已是主名，此表供试盘归属名归一）
    try:
        from backend.services.jev import jiuyan_industry_root
        alias = jiuyan_industry_root.root_alias_map(db)
    except Exception:
        alias = {}

    def _canon(s: Any) -> str:
        t = str(s or "").strip()
        return alias.get(t, t)

    # 行集 = T-1 rows 板块 ∪ 当日试盘归属行集
    boards: set[str] = set(prev_rows)
    try:
        from backend.operations.auction_trial_derive import load_trial_rows
        trial_rows, _tstate = load_trial_rows(db, date)
        if trial_rows:
            from backend.services.jev import jiuyan_board
            attr = jiuyan_board.board_attribution(db, trial_rows, date=date)
            for a in (attr or {}).values():
                for key in ("board", "boardBridge", "boardHist", "labelGroups"):
                    vals = a.get(key)
                    for n in (vals if isinstance(vals, list) else [vals]):
                        cn = _canon(n)
                        if cn:
                            boards.add(cn)
    except Exception as exc:  # noqa: BLE001 — 试盘行集缺 → 行集只含 T-1 板块
        meta["trialRowsetError"] = f"{type(exc).__name__}: {exc}"

    # 昨日封板池（二分封板集合，relay_structure 同款）按 board_index 宇宙归属
    base_codes: set[str] = set()
    base_unattributed = 0
    try:
        from backend.operations.jev_relay_index import _promotion_stats
        from backend.operations.jev_label_jiuyan import trading_dates_before
        prev_dates = trading_dates_before(db, date, 1)
        if prev_dates:
            stats = _promotion_stats(db, prev_dates[-1], date,
                                     dataset_id=DEFAULT_DATASET_ID)
            if stats.get("ok"):
                base_codes = {str(c)[-6:] for c in stats.get("base") or []}
                meta["promPrevDate"] = prev_dates[-1]
            else:
                meta["promPoolError"] = stats.get("reason") or "昨日封板池不可算"
    except Exception as exc:  # noqa: BLE001 — 池缺 → 晋级/首板判据不命中
        meta["promPoolError"] = f"{type(exc).__name__}: {exc}"
    base_by_board: dict[str, set[str]] = {}
    for c in base_codes:
        b = b_idx.get(c)
        if b:
            base_by_board.setdefault(b, set()).add(c)
        else:
            base_unattributed += 1
    meta["promBaseN"] = len(base_codes)
    meta["promBaseUnattributedN"] = base_unattributed

    # 全宇宙单遍扫描：n0a / first_a / 竞价成交额观察位 / 源计数
    # 可考性约定：宇宙内成员行情全可考 → n0a=0 是真 0（可判冰点）；
    # 有成员但部分行情缺 → n0a=0 不可证伪为真 0（冰点不判，防伪 0）；
    # 宇宙内无成员 → n0a=None（不可考，不伪 0）
    n0a: dict[str, int] = {}
    n_seen: dict[str, int] = {}
    n_members: dict[str, int] = {}
    first_a: dict[str, int] = {}
    amount_obs: dict[str, float] = {}
    n_pct_miss = n_src_matched = n_src_snapshot = 0
    for code, b in b_idx.items():
        n_members[b] = n_members.get(b, 0) + 1
        pct, src = _auction_pct_of(code, matched_rows, snap_rows)
        if pct is None:
            n_pct_miss += 1
            continue
        n_seen[b] = n_seen.get(b, 0) + 1
        amt = ((matched_rows.get(code) or {}).get("amount") if src == "matched"
               else (snap_rows.get(code) or {}).get("amount"))
        if is_limit_up_pct(pct, code):
            n0a[b] = n0a.get(b, 0) + 1
            if code not in base_codes:
                first_a[b] = first_a.get(b, 0) + 1
            if isinstance(amt, (int, float)):
                amount_obs[b] = amount_obs.get(b, 0.0) + float(amt)
        elif isinstance(amt, (int, float)):
            amount_obs[b] = amount_obs.get(b, 0.0) + float(amt)
        if src == "matched":
            n_src_matched += 1
        elif src == "snapshot":
            n_src_snapshot += 1
    n0a = {b: n0a.get(b, 0) for b in n_seen}   # 有可考成员才有真 0
    first_a = {b: first_a.get(b, 0) for b in n_seen}
    meta.update({"pctMissN": n_pct_miss, "srcMatchedN": n_src_matched,
                 "srcSnapshotN": n_src_snapshot,
                 "boardIndexUniverseN": len(b_idx),
                 "amountObsNote": "竞价成交额观察位，不进判据"})

    # 逐板块判定（判据见判据表；node=None=不贴标回落收盘定档）
    rows: list[dict[str, Any]] = []
    n_unknown = 0
    for b in sorted(boards):
        p = prev_rows.get(b) or {}
        prev_node = str(p.get("node") or "").strip() or None
        n1 = p.get("count")
        n1 = int(n1) if isinstance(n1, int) else _prev_count_of(db, date, b)
        leader = p.get("leader") if isinstance(p.get("leader"), dict) else {}
        lcode = str(leader.get("code") or "").strip()[-6:]
        l_pct, _lsrc = (_auction_pct_of(lcode, matched_rows, snap_rows)
                        if lcode else (None, None))
        leader_sealed = (None if l_pct is None
                         else is_limit_up_pct(l_pct, lcode))
        prev_first = None
        shape = p.get("ladderShape")
        if isinstance(shape, dict) and isinstance(shape.get("first"), int):
            prev_first = int(shape["first"])
        prom_a = _prom_a_of(b, base_by_board, matched_rows, snap_rows)
        n0a_b = n0a.get(b)
        b_miss = n_members.get(b, 0) - n_seen.get(b, 0)
        # 冰点安全门：n0a=0 须成员行情全可考；部分缺时 0 不可证伪（防伪 0 冰点），
        # 按不可考走（wzs/strong 为下界判据，缺员只会低估，保守成立，注记披露）
        if n0a_b == 0 and b_miss > 0:
            n0a_b = None
        res = classify_auction_board_day(
            prev_node=prev_node, n1=n1, n0a=n0a_b, prom_a=prom_a,
            first_a=first_a.get(b), leader_sealed=leader_sealed,
            prev_first=prev_first)
        if b_miss > 0:
            res["notes"].append(
                f"成员行情缺 {b_miss} 家（竞价涨停家数可能低估）")
        if res["node"] == "unknown":
            n_unknown += 1
        rows.append({
            "board": b, "node": res["node"], "basis": res["basis"],
            "notes": res["notes"], "prevNode": prev_node, "n1": n1,
            "n0a": n0a_b, "promA": prom_a, "firstA": first_a.get(b),
            "leaderSealed": leader_sealed,
            "leader": {"code": lcode, "name": leader.get("name")} if lcode else None,
            "prevFirst": prev_first, "amountObs": amount_obs.get(b),
            "pctMiss": b_miss,
        })
    status = "ok" if (snap_rows and b_idx and not meta.get("trialRowsetError")) \
        else "degraded"
    if status != "ok":
        # 整档原料缺（快照缺/宇宙缺）：竞价口径当日整体不存在，不产竞价标
        # （node=None 前端整列回落 T-1 收盘定档；unknown 仅留给 ok 档内
        # 个别板块的真不可判，两种状态不混用）
        reason = (meta.get("snapshotMissing") or b_meta.get("reason")
                  or meta.get("trialRowsetError") or "原料缺")
        for r in rows:
            r["node"] = None
            r["basis"] = []
            r["notes"] = [f"整档原料缺，不产出竞价节点（回落 T-1 收盘定档）：{reason}"]
        n_unknown = 0
    return {"_id": f"{date}:AUCTION_SECTOR_NODES", "tradingDate": date,
            "kind": "auction_sector_nodes", "version": AUCTION_NODE_VERSION,
            "status": status, "degraded": status != "ok",
            "frozenAt": now.isoformat(timespec="seconds"),
            "rows": rows, "meta": {**meta, "unknownN": n_unknown}}


def _persistable(doc: dict[str, Any], date: str | None = None) -> bool:
    """冻结产物落库门：
    - ok 档固化；
    - 当日 degraded 不固化（快照窗口未关死，到位后下次读重算，防污染）；
    - 历史日 degraded 固化（原料终态，快照永不再来；固化避免每读重算）。
    """
    if doc.get("status") == "ok":
        return True
    if date and doc.get("degraded"):
        try:
            return date < shanghai_now().strftime("%Y-%m-%d")
        except Exception:
            return False
    return False


def load_auction_sector_nodes(db: Any, date: str) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """读口单实现：冻结档直取；过窗未冻结 → 结算落库（幂等）+返回；未过窗 → not_due。"""
    try:
        doc = db[COLLECTION].find_one({"_id": f"{date}:AUCTION_SECTOR_NODES"})
        if doc and doc.get("rows") is not None:
            return doc, {"state": "frozen", "source": COLLECTION}
    except Exception as exc:  # noqa: BLE001 — 读失败不阻断
        return None, {"state": f"read_failed:{type(exc).__name__}"}
    if not auction_nodes_due(date):
        return None, {"state": "not_due", "freezeGate": "09:27:00",
                      "now": shanghai_now().isoformat(timespec="seconds")}
    try:
        doc = settle_auction_sector_nodes(db, date)
    except Exception as exc:  # noqa: BLE001 — 结算失败 fail-visible
        return None, {"state": f"settle_failed:{type(exc).__name__}",
                      "reason": str(exc)[:200]}
    if not _persistable(doc, date):
        return doc, {"state": "settled_unpersisted", "source": "computed_on_read",
                     "reason": "原料未闭合（快照缺/板块宇宙缺），不落库固化；下次读重算"}
    try:
        db[COLLECTION].replace_one({"_id": doc["_id"]}, doc, upsert=True)
    except Exception as exc:  # noqa: BLE001 — 落库失败不丢计算结果
        return doc, {"state": "settled", "source": "computed_on_read",
                     "persistError": type(exc).__name__}
    return doc, {"state": "settled", "source": "computed_on_read"}
