# -*- coding: utf-8 -*-
"""竞价冻结板块节点（sector-nodes auction）结算与读口。

单一事实源分轨：收盘定档=sector_nodes v5（16:20 盘后链）不动；本模块=9:27:00
冻结的竞价口径节点（集合 `hotlist_jev_auction_sector_nodes`，
`_id={date}:AUCTION_SECTOR_NODES`，确定性输出幂等覆盖）。

原料单源：kpl_auction_matched（池内竞价终值权威）→ market_quotes_auction
（9:26:35 全市场快照落库，池外补源）→ T-1 SECTOR_NODES rows
（prev_node/n1/prev_first/龙一）→ _promotion_stats（昨日二分封板池）→
jiuyan_board.board_index（板块成员宇宙，产业树一级单点归属粗桶主名；
master 模式下该成员宇宙经 board_index 派发改读板块主数据按结算日的
成员快照 primary）。
涨停判定线=core/limit_rules 单源（9.8/19.8/29.8），禁硬编码。

装配分两层共用（单一实现）：load_auction_board_inputs（原料单源装配；
snap_rows 注入位=撮合后行情，注入即不读竞价快照档）+ auction_board_readings
（单板块读数纯计算）。settle_auction_sector_nodes=装配→逐板块读数→冻结档；
leader_board_readings=竞价龙头打标链同构入口（strict=撮合后口径，缺码走
fetch_full_market_pcts：matched → 腾讯 qt 竞价窗口批量行情（现价=竞价匹配价，
预算 ≤300 码/批、≤10 批/轮、单轮无重试）→ 竞价快照档（ts ≥ 当日 09:25:00
才可作撮合终值，早于它=9:20 虚拟匹配口径）。

代际：master 模式出标 a2（判据见 classify_auction_board_day_a2；结算窗内
按板块优先序整板块补撮合后行情，每交易日每进程至多一轮，其后读走快照
路径；窗外/历史日快照路径带撮合前口径标记）；legacy 模式逐字保持 a1，
历史 a1 冻结档不改写。
"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone
from typing import Any

from backend.analysis.hotlist.jev_driver_ammo import DEFAULT_DATASET_ID
from backend.analysis.hotlist.sector_nodes_auction import (
    AUCTION_NODE_VERSION,
    AUCTION_NODE_VERSION_A2,
    MIN_MEMBER_COVERAGE,
    board_continuation,
    classify_auction_board_day,
    classify_auction_board_day_a2,
)
from backend.core.limit_rules import is_limit_up_pct
from backend.operations.auction_market_snapshot import load_auction_snapshot
from backend.operations.sector_series_basis import series_basis

COLLECTION = "hotlist_jev_auction_sector_nodes"

# 冻结门：9:26:35 快照落库 → 9:27:00 起可冻结
_FREEZE_GATE = (9, 27, 0)

# 腾讯竞价窗口批量行情预算：单批 ≤300 码、单轮 ≤10 批，超出按升序截断披露
_PCT_FETCH_CHUNK = 300
_PCT_FETCH_MAX_REQUESTS = 10
# 撮合窗口（上海时刻）：现价=竞价匹配价；窗外不发外呼
_PCT_FETCH_WINDOW = ((9, 25, 0), (9, 30, 0))

# 冻结档行键（读数装配层输出其超集；行形变更须新代际+用户批准）
_SETTLE_ROW_KEYS = ("board", "node", "basis", "notes", "prevNode", "n1",
                    "n0a", "promA", "firstA", "leaderSealed", "leader",
                    "prevFirst", "amountObs", "pctMiss")
# a2 冻结档追加行键（既有键顺序与取值不变，新键追加在后）：断零原始家数、
# 成员宇宙数、行情可考数、竞价承接五态
_SETTLE_ROW_KEYS_A2 = ("n0aRaw", "memberN", "knownN", "cont")

# 懒触发读口的重复读防护（进程内）：窗内撮合后行情补源每交易日至多一轮
# （其后读走快照路径，冻结路径外呼恒不超过一轮预算）；同日结算串行
_WINDOW_FETCH_CLAIMED: set[str] = set()
_WINDOW_FETCH_LOCK = threading.Lock()
_SETTLE_LOCKS: dict[str, threading.Lock] = {}
_SETTLE_LOCKS_GUARD = threading.Lock()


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


def _recount_pct_sources(inputs: dict[str, Any]) -> None:
    """全宇宙单遍扫描行情源计数（pctMissN/srcMatchedN/srcSnapshotN）；
    行情行注入后重扫保持披露与实际消费行一致。"""
    n_pct_miss = n_src_matched = n_src_snapshot = 0
    for code in inputs["b_idx"]:
        pct, src = _auction_pct_of(code, inputs["matched_rows"],
                                   inputs["snap_rows"])
        if pct is None:
            n_pct_miss += 1
        elif src == "matched":
            n_src_matched += 1
        else:
            n_src_snapshot += 1
    inputs["meta"].update({"pctMissN": n_pct_miss, "srcMatchedN": n_src_matched,
                           "srcSnapshotN": n_src_snapshot})


def load_auction_board_inputs(db: Any, date: str, *,
                              snap_rows: dict[str, Any] | None = None,
                              ) -> dict[str, Any]:
    """竞价板块读数原料单源装配（冻结结算与打标链共用；取数即披露）。

    返回：prev_doc/prev_rows（板块名→T-1 行）、matched_rows、snap_rows、
    b_idx/b_meta、canon（板块名别名归一）、boards（行集）、base_codes、
    base_by_board（板块→昨日封板池成员）、members_by_board（板块→成员代码，
    保持 b_idx 宇宙序）、count_hist（板块家数史，n1 兜底）、
    meta（prevDate/prevRowCount/prevDocMissing/snapshotTs/snapshotLate/
    matchedN/snapshotN/snapshotMissing/boardMeta/trialRowsetError/promPrevDate/
    promPoolError/promBaseN/promBaseUnattributedN/pctMissN/srcMatchedN/
    srcSnapshotN/boardIndexUniverseN/amountObsNote）。
    master 模式档级 meta 另带：membershipBasis=sector_master、universeN
    （成员宇宙=主数据快照全成员计数）、membershipSnapshotDate（成员宇宙
    所依据的快照日；全无快照为 None）、prevRowsUnresolved（T-1 档未解析名）、
    trialRowsUnresolved（试盘行集未解析名）、rowsetSources（行集各来源入集
    计数）、masterStale=当日档缺回落 ≤date 最新旧档的披露（boardMeta.stale
    同真）、masterUnavailable（≤date 全无快照/注册表读失败原因，整档降级）。
    snap_rows 给定（含空 dict）→ 直接用作全市场行情行（撮合后行情注入位），
    不再读 market_quotes_auction；None → 现行竞价快照路径。
    """
    injected = snap_rows is not None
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
    if injected:
        snap_rows = dict(snap_rows or {})
        meta["snapshotTs"] = None
        meta["snapshotLate"] = False
    else:
        snap_doc = load_auction_snapshot(db, date) or {}
        snap_rows = snap_doc.get("rows") or {}
        meta["snapshotTs"] = snap_doc.get("ts")
        meta["snapshotLate"] = bool(snap_doc.get("late"))
    meta["matchedN"] = len(matched_rows)
    meta["snapshotN"] = len(snap_rows)
    if not snap_rows:
        meta["snapshotMissing"] = (
            "行情注入行为空（池外成员竞价涨幅不可考）" if injected
            else "竞价快照缺档（market_quotes_auction 无当日档，池外成员竞价涨幅不可考）")

    try:
        from backend.services.jev import jiuyan_board
        # 板块成员宇宙按结算日取（与读数行集同一日期口径；当日无档仍保留
        # board_index 既有兜底行为）
        b_idx, b_meta = jiuyan_board.board_index(db, date=date)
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
    attr: dict[str, dict] = {}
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

    # 板块→产业树成员（保持 b_idx 宇宙序；逐板块聚合与源计数同序不漂移）
    members_by_board: dict[str, list[str]] = {}
    for code, b in b_idx.items():
        members_by_board.setdefault(b, []).append(code)

    # n1 兜底单源一次取齐：rows 不在档板块按家数史尾值（无值 None 不伪 0）
    try:
        from backend.operations.theme_leader_baseline import board_count_history
        count_hist = board_count_history(db, date, days=3) or {}
    except Exception:
        count_hist = {}

    # 全宇宙单遍扫描：源计数与缺员披露（逐板块聚合在 auction_board_readings；
    # 可考性约定：成员行情全可考 → 0 是真 0；部分缺 → 0 不可证伪；
    # 宇宙内无成员 → 原始家数 None 不可考，均不伪 0）
    _recount_pct_sources({"b_idx": b_idx, "matched_rows": matched_rows,
                          "snap_rows": snap_rows, "meta": meta})
    meta.update({"boardIndexUniverseN": len(b_idx),
                 "amountObsNote": "竞价成交额观察位，不进判据"})

    from backend.services.theme.sector_master.mode import master_mode
    if master_mode():
        # 成员宇宙换主数据快照（全成员，一股多实体各计一次）；行集与 T-1 档行
        # 按 sectorId / 别名归一到标准名。当日档缺 → 回落 ≤date 最新档并在
        # meta 披露 masterStale/membershipSnapshotDate（boardMeta.stale 同步在档）；
        # 全无快照 → 宇宙为空整档降级，不回退产业树宇宙混口径
        from backend.services.theme.sector_master import readers as sm_readers
        universe = sm_readers.auction_board_universe_master(db, date, prev_rows, base_codes, attr)
        if universe.get("universe_missing"):
            meta["masterUnavailable"] = universe["universe_missing"]
        meta.update(universe["meta"])
        master_b_meta = meta.get("boardMeta") or {}
        if master_b_meta.get("stale"):
            meta["masterStale"] = True
        meta["membershipSnapshotDate"] = master_b_meta.get("batchDate")
        meta["membershipBasis"] = "sector_master"
        return {"date": date, "prev_doc": prev_doc, "prev_rows": universe["prev_rows"],
                "matched_rows": matched_rows, "snap_rows": snap_rows,
                "b_idx": universe["b_idx"], "b_meta": master_b_meta, "canon": _canon,
                "boards": universe["boards"], "base_codes": base_codes,
                "base_by_board": universe["base_by_board"],
                "members_by_board": universe["members_by_board"],
                "count_hist": count_hist, "meta": meta}

    return {"date": date, "prev_doc": prev_doc, "prev_rows": prev_rows,
            "matched_rows": matched_rows, "snap_rows": snap_rows,
            "b_idx": b_idx, "b_meta": b_meta, "canon": _canon,
            "boards": boards, "base_codes": base_codes,
            "base_by_board": base_by_board,
            "members_by_board": members_by_board,
            "count_hist": count_hist, "meta": meta}


def _board_quote_codes(inputs: dict[str, Any], board: str) -> list[str]:
    """单板块需行情码：昨日龙一代码优先、其后成员升序；已在 matched 档的码
    剔除（matched 行由装配层自读，优先级不变）。"""
    p = inputs["prev_rows"].get(board) or {}
    leader = p.get("leader") if isinstance(p.get("leader"), dict) else {}
    lcode = str(leader.get("code") or "").strip()[-6:]
    codes = ([lcode] if lcode else []) \
        + sorted(inputs["members_by_board"].get(board) or [])
    matched = inputs["matched_rows"]
    out: list[str] = []
    for c in codes:
        if c and c not in out and c not in matched:
            out.append(c)
    return out


def _needed_quote_codes_in_order(inputs: dict[str, Any],
                                 ordered_boards: list[str]) -> list[str]:
    """按板块优先序展开需行情码集（跨板块去重保持首次出现序）；昨日封板家数
    不可考（无 T-1 行且无家数史）的板块不取成员行情（承接态无从判）。"""
    codes: list[str] = []
    seen: set[str] = set()
    prev_rows = inputs["prev_rows"]
    count_hist = inputs["count_hist"]
    for b in ordered_boards:
        p = prev_rows.get(b) or {}
        if not p and not count_hist.get(b):
            continue
        for c in _board_quote_codes(inputs, b):
            if c not in seen:
                seen.add(c)
                codes.append(c)
    return codes


def _settle_board_order(inputs: dict[str, Any]) -> list[str]:
    """结算需码板块优先序：T-1 档行序优先，其次不在档行但家数史可考的
    行集板块（按名排序）。"""
    ordered = list(inputs["prev_rows"])
    ordered += sorted(b for b in inputs["boards"]
                      if b not in inputs["prev_rows"]
                      and inputs["count_hist"].get(b))
    return ordered


def needed_quote_codes_in_order(inputs: dict[str, Any]) -> list[str]:
    """冻结需码集（带优先序，不设预算）：T-1 档行序优先，其次不在档行但家数史
    可考的行集板块（按名排序）。"""
    return _needed_quote_codes_in_order(inputs, _settle_board_order(inputs))


def cap_codes_by_board(inputs: dict[str, Any], ordered_boards: list[str],
                       cap: int) -> tuple[list[str], list[str]]:
    """需码集整板块预算截断：按板块优先序逐板块累加，加入下一板块会超预算即
    停止，其后需要新行情码的板块全部进 truncated_boards（整板块截断并披露
    被截板块名，不做板块内部分截取）；其后无需新码的板块（成员行情已全部
    在位）不占预算，不列入截断。"""
    codes: list[str] = []
    seen: set[str] = set()
    total = 0
    for i, b in enumerate(ordered_boards):
        b_codes = _needed_quote_codes_in_order(inputs, [b])
        b_new = [c for c in b_codes if c not in seen]
        if total + len(b_new) > cap:
            return codes, [
                x for x in ordered_boards[i:]
                if any(c not in seen for c in _needed_quote_codes_in_order(inputs, [x]))]
        seen.update(b_new)
        codes.extend(b_new)
        total += len(b_new)
    return codes, []


def auction_board_readings(inputs: dict[str, Any],
                           board: Any, *,
                           prom_none_when_no_members: bool = False,
                           generation: str = "a1",
                           ) -> dict[str, Any] | None:
    """单板块竞价读数（纯计算零 IO；board 名先经 inputs["canon"] 归一，
    不必在 inputs["boards"] 行集内；空名 → None）。

    a1 冻结档行全键与结算输出逐键等值；另含打标链读数键：
    n0aRaw=可考成员竞价涨停原始家数（不施断零门；无可考成员 None）、
    memberN/knownN=成员数/行情可考数、ladder={first,two,threePlus}
    （T-1 ladderShape，各缺 None）、prevLeader={code,name,streak}（T-1 龙一，
    streak 缺 None；无 T-1 行 None）、countSeries=T-1 家数史尾 3、
    inPrevDoc、cont=竞价承接五态、prevDate。

    generation="a2"（master 模式）改走 a2 判据，断零门换为三道：覆盖率门
    （原始 0 须 knownN/memberN ≥ MIN_MEMBER_COVERAGE，恰等于阈值视为可判）、
    撮合前口径门（inputs["snapshot_proxy"] 为真时原始 0 不可证）、预算截断门
    （板块在 inputs["fetch_truncated_boards"] 内则家数不可考）；n0a≥1 为下界
    读法不设门。返回键集与 a1 相同。

    prom_none_when_no_members：板块无产业树成员时 promA 的口径。默认
    False=冻结档/打标链行形（无成员=0，与结算输出逐键等值）；True=证据
    对照口径（无成员=None，成员口径不可考不伪 0）。昨日封板池整体不可算
    时两种口径均为 None。
    """
    b = str(board or "").strip()
    if not b:
        return None
    prev_rows = inputs["prev_rows"]
    matched_rows = inputs["matched_rows"]
    snap_rows = inputs["snap_rows"]
    p = prev_rows.get(b) or {}
    in_prev = b in prev_rows
    members = inputs["members_by_board"].get(b) or []
    member_n = len(members)
    base_codes = inputs["base_codes"]
    n0a_raw = 0
    known_n = 0
    first_a = 0
    amount_obs: float | None = None
    for code in members:
        pct, src = _auction_pct_of(code, matched_rows, snap_rows)
        if pct is None:
            continue
        known_n += 1
        amt = ((matched_rows.get(code) or {}).get("amount") if src == "matched"
               else (snap_rows.get(code) or {}).get("amount"))
        if is_limit_up_pct(pct, code):
            n0a_raw += 1
            if code not in base_codes:
                first_a += 1
            if isinstance(amt, (int, float)):
                amount_obs = (amount_obs or 0.0) + float(amt)
        elif isinstance(amt, (int, float)):
            amount_obs = (amount_obs or 0.0) + float(amt)
    pct_miss = member_n - known_n

    prev_node = str(p.get("node") or "").strip() or None
    n1 = p.get("count")
    if not (isinstance(n1, int) and not isinstance(n1, bool)):
        hist = inputs["count_hist"].get(b) or []
        try:
            n1 = int(hist[-1][1]) if hist else None
        except Exception:
            n1 = None
    leader = p.get("leader") if isinstance(p.get("leader"), dict) else {}
    lcode = str(leader.get("code") or "").strip()[-6:]
    l_pct, _lsrc = (_auction_pct_of(lcode, matched_rows, snap_rows)
                    if lcode else (None, None))
    leader_sealed = (None if l_pct is None else is_limit_up_pct(l_pct, lcode))
    prev_first = None
    shape = p.get("ladderShape")
    if isinstance(shape, dict) and isinstance(shape.get("first"), int):
        prev_first = int(shape["first"])
    # promA：昨日封板池不可算 → None；有池=池内该板块成员今日竞价涨停数
    # （有成员无一在池=真 0）；板块无产业树成员按口径参数取值：默认 0
    # （冻结档行形），True=证据对照口径 None（成员口径不可考不伪 0）
    if not inputs["base_by_board"]:
        prom_a = None
    elif prom_none_when_no_members and member_n == 0:
        prom_a = None
    else:
        prom_a = 0
        for c in inputs["base_by_board"].get(b, set()):
            bpct, _bsrc = _auction_pct_of(c, matched_rows, snap_rows)
            if bpct is not None and is_limit_up_pct(bpct, c):
                prom_a += 1
    # 断零门：a1=冰点安全门（n0a=0 须成员行情全可考；部分缺时 0 不可证伪，
    # 按不可考走；wzs/strong 为下界判据，缺员只会低估，保守成立）；a2=覆盖率门
    # + 撮合前口径门 + 预算截断门（n0a≥1 为下界读法不设门）
    n0a = n0a_raw if known_n else None
    gate_notes: list[str] = []
    if generation == "a2":
        if n0a == 0 and (member_n == 0
                         or known_n / member_n < MIN_MEMBER_COVERAGE):
            n0a = None
        if n0a == 0 and inputs.get("snapshot_proxy"):
            n0a = None
            gate_notes.append("快照为撮合前口径，竞价涨停 0 家不可证")
        if b in (inputs.get("fetch_truncated_boards") or ()):
            n0a = None
            gate_notes.append("行情预算截断，成员竞价涨幅不可考")
        res = classify_auction_board_day_a2(
            prev_node=prev_node, n1=n1, n0a=n0a, prom_a=prom_a,
            first_a=first_a if known_n else None, leader_sealed=leader_sealed,
            prev_first=prev_first, in_prev_doc=in_prev)
        notes = gate_notes + res["notes"]
    else:
        if n0a == 0 and pct_miss > 0:
            n0a = None
        res = classify_auction_board_day(
            prev_node=prev_node, n1=n1, n0a=n0a, prom_a=prom_a,
            first_a=first_a if known_n else None, leader_sealed=leader_sealed,
            prev_first=prev_first)
        notes = res["notes"]
    if pct_miss > 0:
        notes.append(f"成员行情缺 {pct_miss} 家（竞价涨停家数可能低估）")
    ladder: dict[str, int | None] = {}
    for k in ("first", "two", "threePlus"):
        v = shape.get(k) if isinstance(shape, dict) else None
        ladder[k] = int(v) if isinstance(v, int) else None
    prev_leader = None
    if in_prev and leader:
        prev_leader = {"code": leader.get("code"), "name": leader.get("name"),
                       "streak": leader.get("streak")}
    cs = p.get("countSeries")
    count_series = list(cs)[-3:] if isinstance(cs, list) else []
    # 承接态与断零门同口径：a2 下家数被判不可考（撮合前口径/预算截断）时同为 unknown
    cont_raw = n0a_raw if known_n else None
    if generation == "a2" and n0a is None:
        cont_raw = None
    cont = board_continuation(n1=n1, n0a_raw=cont_raw,
                              member_n=member_n, known_n=known_n)
    return {"board": b, "node": res["node"], "basis": res["basis"],
            "notes": notes, "prevNode": prev_node, "n1": n1, "n0a": n0a,
            "promA": prom_a, "firstA": first_a if known_n else None,
            "leaderSealed": leader_sealed,
            "leader": {"code": lcode, "name": leader.get("name")} if lcode else None,
            "prevFirst": prev_first, "amountObs": amount_obs,
            "pctMiss": pct_miss, "n0aRaw": n0a_raw if known_n else None,
            "memberN": member_n, "knownN": known_n, "ladder": ladder,
            "prevLeader": prev_leader, "countSeries": count_series,
            "inPrevDoc": in_prev, "cont": cont,
            "prevDate": inputs["meta"].get("prevDate")}


def _apply_snapshot_proxy(inputs: dict[str, Any], date: str) -> None:
    """快照路径口径标记（a2）：快照缺档记 None（无快照不等于撮合后口径）；快照
    ts 早于当日 09:25:00 为 9:20 虚拟匹配口径，竞价涨停 0 家不可证（冰点不判）；
    需码集为空（成员与龙一行情全部在 matched 档、读数不依赖快照行）记 False。
    标记进装配与档级 meta，断零门在读数层落 unknown。"""
    meta = inputs["meta"]
    ts = meta.get("snapshotTs")
    if not (isinstance(ts, (int, float)) and not isinstance(ts, bool)):
        proxy = None
    elif not needed_quote_codes_in_order(inputs):
        proxy = False
        meta["pctSourceState"] = {
            "snapshotTs": ts,
            "reason": "需码集为空（成员与龙一行情全部在 matched 档），读数不依赖快照"}
    else:
        proxy = bool(ts < _auction_day_gate_ms(date))
    inputs["snapshot_proxy"] = proxy
    meta["snapshotProxy"] = proxy
    if proxy:
        meta["pctSourceState"] = {
            "snapshotTs": ts,
            "reason": "快照早于当日 09:25:00（虚拟匹配口径），竞价涨停 0 家不可证"}


def _claim_window_fetch(date: str) -> bool:
    """认领当日窗内撮合后行情补源轮次：每交易日每进程至多一轮，已认领返回 False。"""
    with _WINDOW_FETCH_LOCK:
        if date in _WINDOW_FETCH_CLAIMED:
            return False
        _WINDOW_FETCH_CLAIMED.add(date)
        return True


def settle_auction_sector_nodes(db: Any, date: str, *,
                                now: datetime | None = None,
                                fetch_fn: Any = None) -> dict[str, Any]:
    """竞价冻结节点结算（原料装配→逐板块读数→落库幂等覆盖；原料缺不伪 0）。

    master 模式升代 a2：当日撮合窗口（09:25:00 ≤ 时刻 < 09:30:00）按板块
    优先序整板块取需码集走 fetch_full_market_pcts 补撮合后行情并注入同一份
    装配（预算 ≤300 码/批 × ≤10 批，整板块截断披露 truncatedBoards；补源
    每交易日每进程至多一轮，轮次已用则走快照路径并记 windowFetchSkipped）；
    窗外/历史日/窗内补源为空走竞价快照档，快照 ts 早于当日 09:25:00 为撮合
    前口径（snapshotProxy），竞价涨停 0 家不可证（冰点不判）。legacy 模式
    保持 a1 逐字不变，历史冻结档不改写。
    """
    from backend.services.theme.sector_master.mode import master_mode
    a2 = master_mode()
    now = now or shanghai_now()
    inputs = load_auction_board_inputs(db, date)
    meta = inputs["meta"]
    if a2 and _in_auction_fetch_window(now, date) and _claim_window_fetch(date):
        codes, truncated = cap_codes_by_board(
            inputs, _settle_board_order(inputs),
            _PCT_FETCH_CHUNK * _PCT_FETCH_MAX_REQUESTS)
        pcts, src = fetch_full_market_pcts(db, date, codes, now=now,
                                           fetch_fn=fetch_fn)
        if src.get("tencentN", 0) > 0 or src.get("snapshotN", 0) > 0:
            # 行情行原地注入同一份装配（matched 仍由装配层自读，优先级不变）
            inputs["snap_rows"] = {c: {"pct": pc} for c, pc in pcts.items()
                                   if c not in inputs["matched_rows"]}
            src_ts = src.get("snapshotTs")
            if src_ts is not None:
                # 快照档缺席（如腾讯全覆盖）时保留装配层原快照 ts 披露
                meta["snapshotTs"] = src_ts
            meta["snapshotLate"] = False
            meta["snapshotN"] = len(inputs["snap_rows"])
            meta.pop("snapshotMissing", None)
            _recount_pct_sources(inputs)
            meta["pctSource"] = {**src, "truncatedBoards": truncated}
            inputs["snapshot_proxy"] = False
            meta["snapshotProxy"] = False
            inputs["fetch_truncated_boards"] = set(truncated)
        else:
            # 腾讯与快照都没补到：不注入，按快照路径处理（不因注入为空整档降级）
            _apply_snapshot_proxy(inputs, date)
    elif a2:
        if _in_auction_fetch_window(now, date):
            # 当日窗内补源轮次已用：本次读走快照路径，不重复外呼
            meta["windowFetchSkipped"] = True
        _apply_snapshot_proxy(inputs, date)
    generation = "a2" if a2 else "a1"
    row_keys = _SETTLE_ROW_KEYS + _SETTLE_ROW_KEYS_A2 if a2 else _SETTLE_ROW_KEYS
    # 逐板块读数（判据见判据表；node=None=不贴标回落收盘定档）
    rows: list[dict[str, Any]] = []
    n_unknown = 0
    for b in sorted(inputs["boards"]):
        rd = auction_board_readings(inputs, b, generation=generation)
        if rd is None:      # 行集板块名非空，读数恒有值；此路只护合同
            continue
        if rd["node"] == "unknown":
            n_unknown += 1
        rows.append({k: rd[k] for k in row_keys})
    status = "ok" if (inputs["snap_rows"] and inputs["b_idx"]
                      and not meta.get("trialRowsetError")) else "degraded"
    if status != "ok":
        # 整档原料缺（快照缺/宇宙缺）：竞价口径当日整体不存在，不产竞价标
        # （node=None 前端整列回落 T-1 收盘定档；unknown 仅留给 ok 档内
        # 个别板块的真不可判，两种状态不混用）
        reason = (meta.get("masterUnavailable") or meta.get("snapshotMissing")
                  or inputs["b_meta"].get("reason")
                  or meta.get("trialRowsetError") or "原料缺")
        for r in rows:
            r["node"] = None
            r["basis"] = []
            r["notes"] = [f"整档原料缺，不产出竞价节点（回落 T-1 收盘定档）：{reason}"]
        n_unknown = 0
    out = {"_id": f"{date}:AUCTION_SECTOR_NODES", "tradingDate": date,
           "kind": "auction_sector_nodes",
           "version": AUCTION_NODE_VERSION_A2 if a2 else AUCTION_NODE_VERSION,
           "status": status, "degraded": status != "ok",
           "frozenAt": now.isoformat(timespec="seconds"),
           "rows": rows, "meta": {**meta, "unknownN": n_unknown}}
    if meta.get("membershipBasis") == "sector_master":
        # 实体关联键：行级 sectorId/masterBasis（冻结行键集之外的新增键，既有行键
        # 不变；masterBasis=该行读数按主数据成员宇宙计算，行板块解析到实体才 True）
        # + 档级 basis/版本、未解析名（T-1 行 ∪ 试盘行集）与家数序列跨基准披露（竞价档
        # n1/countSeries 尾段取自 T-1 收盘节点档，切换后窗口内跨两种成员基准）
        from backend.services.theme.sector_master import resolver
        out["membershipBasis"] = "sector_master"
        out["masterVersion"] = resolver.registry(db).get("version")
        unresolved: set[str] = set(meta.get("prevRowsUnresolved") or [])
        unresolved.update(meta.get("trialRowsUnresolved") or [])
        for r in rows:
            hit = resolver.resolve_sector(str(r.get("board") or ""), db)
            r["sectorId"] = (hit or {}).get("sectorId")
            r["masterBasis"] = hit is not None
        out["unresolvedNames"] = sorted(unresolved)
        out["seriesBasis"] = series_basis(db, date, basis="sector_master")
    return out


def _in_auction_fetch_window(now: datetime, date: str) -> bool:
    """撮合窗口：当日（上海）09:25:00 ≤ 时刻 < 09:30:00 才允许竞价窗口外呼。"""
    try:
        if now.strftime("%Y-%m-%d") != date:
            return False
    except Exception:
        return False
    t = (now.hour, now.minute, now.second)
    return _PCT_FETCH_WINDOW[0] <= t < _PCT_FETCH_WINDOW[1]


def _auction_day_gate_ms(date: str) -> int:
    """当日 09:25:00（上海）毫秒 epoch：快照 ts 早于它=9:20 虚拟匹配口径，
    不可作撮合终值（只在读口展示口径放行）。"""
    dt = datetime.strptime(date, "%Y-%m-%d").replace(
        hour=9, minute=25, second=0, microsecond=0,
        tzinfo=timezone(timedelta(hours=8)))
    return int(dt.timestamp() * 1000)


def fetch_full_market_pcts(db: Any, date: str, codes: Any, *,
                           dry_run: bool = False, now: datetime | None = None,
                           fetch_fn: Any = None,
                           ) -> tuple[dict[str, float], dict]:
    """全市场竞价涨幅装配（只取涨幅；matched 权威 → 腾讯竞价窗口 → 快照门）。

    优先级：① kpl_auction_matched 当日档 rows.pct（池内权威终值）；
    ② 缺码且非 dry_run 且 now（缺省 shanghai_now）落在当日撮合窗口 →
    腾讯 qt 竞价窗口批量行情 items[code].bidding_pct（码去重升序，每批
    ≤300、≤10 批，超出按升序截断披露；单轮无重试，任一批异常即停后续批，
    已得结果保留并记原因）；③ 仍缺码 → market_quotes_auction 档，仅当
    ts ≥ 当日 09:25:00（上海）才取 rows.pct；其余缺码保持缺席。
    dry_run=True 时绝不外呼。返回 (pcts, state)；state 键：
    matchedN/tencentN/snapshotN/requests/snapshotUsed/snapshotTs/missingN/
    truncatedN/reason（失败/不可用原因，无则 None）。
    """
    uniq = sorted({c for c in (str(x or "").strip()[-6:] for x in (codes or []))
                   if c})
    now = now or shanghai_now()
    state: dict[str, Any] = {"matchedN": 0, "tencentN": 0, "snapshotN": 0,
                             "requests": 0, "snapshotUsed": False,
                             "snapshotTs": None, "missingN": 0,
                             "truncatedN": 0, "reason": None}
    reasons: list[str] = []
    pcts: dict[str, float] = {}
    mdoc = db["kpl_auction_matched"].find_one({"_id": date}) or {}
    matched_rows = mdoc.get("rows") or {}
    for c in uniq:
        m = matched_rows.get(c)
        if isinstance(m, dict) and isinstance(m.get("pct"), (int, float)):
            pcts[c] = float(m["pct"])
            state["matchedN"] += 1
    missing = [c for c in uniq if c not in pcts]
    if missing and not dry_run and _in_auction_fetch_window(now, date):
        if fetch_fn is None:
            from backend.services import kpl_ranking_service as _krs
            fetch_fn = _krs.get_auction_snapshot_tencent
        cap = _PCT_FETCH_CHUNK * _PCT_FETCH_MAX_REQUESTS
        if len(missing) > cap:
            state["truncatedN"] = len(missing) - cap
            missing = missing[:cap]
        for i in range(0, len(missing), _PCT_FETCH_CHUNK):
            chunk = missing[i:i + _PCT_FETCH_CHUNK]
            state["requests"] += 1
            try:
                res = fetch_fn(chunk) or {}
            except Exception as exc:  # noqa: BLE001 — 单轮无重试，已得保留
                reasons.append(
                    f"tencent_fetch_failed:{type(exc).__name__}:{str(exc)[:120]}")
                break
            items = res.get("items") or {}
            for c in chunk:
                item = items.get(c)
                if isinstance(item, dict) and isinstance(
                        item.get("bidding_pct"), (int, float)):
                    pcts[c] = float(item["bidding_pct"])
                    state["tencentN"] += 1
    missing = [c for c in uniq if c not in pcts]
    if missing:
        snap_doc = load_auction_snapshot(db, date) or {}
        ts = snap_doc.get("ts")
        state["snapshotTs"] = ts
        snap_rows_f = snap_doc.get("rows") or {}
        if not isinstance(ts, (int, float)):
            reasons.append("竞价快照缺档（池外成员竞价涨幅不可补）")
        elif ts >= _auction_day_gate_ms(date):
            for c in missing:
                r = snap_rows_f.get(c)
                if isinstance(r, dict) and isinstance(r.get("pct"), (int, float)):
                    pcts[c] = float(r["pct"])
                    state["snapshotN"] += 1
        else:
            reasons.append("快照 ts 早于当日 09:25（虚拟匹配口径），不可作撮合终值")
    state["snapshotUsed"] = state["snapshotN"] > 0
    state["missingN"] = sum(1 for c in uniq if c not in pcts)
    if state["missingN"] and not reasons:
        reasons.append("matched/腾讯/快照均未覆盖")
    state["reason"] = "；".join(reasons) or None
    return pcts, state


def _display_pcts_no_gate(db: Any, date: str,
                          codes: list[str],
                          ) -> tuple[dict[str, float], dict, bool]:
    """读口展示行情（零外呼）：matched → 历史竞价快照（不做 09:25 门）。

    返回 (pcts, state, proxy)；proxy=True=所用快照早于当日 09:25:00
    （9:20 虚拟匹配口径，仅展示披露，不作撮合终值）。
    """
    uniq = sorted({c for c in codes if c})
    state: dict[str, Any] = {"matchedN": 0, "tencentN": 0, "snapshotN": 0,
                             "requests": 0, "snapshotUsed": False,
                             "snapshotTs": None, "missingN": 0,
                             "truncatedN": 0, "reason": None}
    reasons: list[str] = []
    pcts: dict[str, float] = {}
    mdoc = db["kpl_auction_matched"].find_one({"_id": date}) or {}
    matched_rows = mdoc.get("rows") or {}
    for c in uniq:
        m = matched_rows.get(c)
        if isinstance(m, dict) and isinstance(m.get("pct"), (int, float)):
            pcts[c] = float(m["pct"])
            state["matchedN"] += 1
    missing = [c for c in uniq if c not in pcts]
    proxy = False
    if missing:
        snap_doc = load_auction_snapshot(db, date) or {}
        ts = snap_doc.get("ts")
        state["snapshotTs"] = ts
        snap_rows_f = snap_doc.get("rows") or {}
        if not isinstance(ts, (int, float)):
            reasons.append("竞价快照缺档（池外成员竞价涨幅不可补）")
        else:
            for c in missing:
                r = snap_rows_f.get(c)
                if isinstance(r, dict) and isinstance(r.get("pct"), (int, float)):
                    pcts[c] = float(r["pct"])
                    state["snapshotN"] += 1
            proxy = state["snapshotN"] > 0 and ts < _auction_day_gate_ms(date)
    state["snapshotUsed"] = state["snapshotN"] > 0
    state["missingN"] = sum(1 for c in uniq if c not in pcts)
    if state["missingN"] and not reasons:
        reasons.append("matched/快照均未覆盖")
    state["reason"] = "；".join(reasons) or None
    return pcts, state, proxy


def leader_board_readings(db: Any, date: str, boards: Any, *,
                          dry_run: bool = False, strict: bool = True,
                          now: datetime | None = None, fetch_fn: Any = None,
                          ) -> tuple[dict[str, dict[str, Any] | None], dict]:
    """打标链板块读数入口（与冻结结算共用同一装配实现，单一事实源）。

    boards 经别名归一逐板块出读数（含不在冻结行集内的板块）。strict=True
    （打标判档，撮合后口径）：需行情码按板块优先序整板块预算截断、被截板块
    读数记不可考（板块序=canon_boards 顺序；龙一代码优先、其后成员升序、
    matched 码剔除；昨日封板家数不可考的板块不取成员行情），缺码按
    fetch_full_market_pcts 优先级补（窗内走腾讯竞价窗口），不在 matched 档的
    码注入装配层行情行（matched 仍由装配层自读，优先级不变）。strict=False
    （读口展示）：零外呼，历史竞价快照照用（不做 09:25 门），proxy=True 标记
    9:20 虚拟匹配口径。
    dry_run=True 时绝不外呼。返回 (readings_by_board, state)；state=行情源
    state + boardsN/readingsN/proxy（strict 恒 False）+ generation +
    truncatedBoards（整板块截断披露，展示路径不设预算恒空）。
    """
    from backend.services.theme.sector_master.mode import master_mode
    generation = "a2" if master_mode() else "a1"
    inputs = load_auction_board_inputs(db, date)
    canon = inputs["canon"]
    canon_boards = sorted({cb for cb in (canon(x) for x in (boards or []))
                           if cb})
    truncated: list[str] = []
    if strict:
        codes, truncated = cap_codes_by_board(
            inputs, canon_boards,
            _PCT_FETCH_CHUNK * _PCT_FETCH_MAX_REQUESTS)
        # 被截板块整体不可考（同冻结结算的预算截断门），不按下界读法出数
        inputs["fetch_truncated_boards"] = set(truncated)
        pcts, src = fetch_full_market_pcts(db, date, codes,
                                           dry_run=dry_run, now=now,
                                           fetch_fn=fetch_fn)
        proxy = False
    else:
        codes = _needed_quote_codes_in_order(inputs, canon_boards)
        pcts, src, proxy = _display_pcts_no_gate(db, date, codes)
    # 行情行原地注入同一份装配（matched 行仍由装配层自读，优先级不变）
    inputs["snap_rows"] = {c: {"pct": pc} for c, pc in pcts.items()
                           if c not in inputs["matched_rows"]}
    src_ts = src.get("snapshotTs")
    if src_ts is not None:
        # 快照档缺席（如腾讯全覆盖）时保留装配层原快照 ts 披露
        inputs["meta"]["snapshotTs"] = src_ts
    readings = {b: auction_board_readings(inputs, b, generation=generation)
                for b in canon_boards}
    state = {**src, "boardsN": len(canon_boards),
             "readingsN": sum(1 for v in readings.values() if v is not None),
             "proxy": proxy, "generation": generation,
             "truncatedBoards": truncated}
    return readings, state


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


def _settle_lock(date: str) -> threading.Lock:
    """同日结算串行锁：懒触发读口下并发读只结算一次，其余读直取其落库结果。"""
    with _SETTLE_LOCKS_GUARD:
        lock = _SETTLE_LOCKS.get(date)
        if lock is None:
            lock = _SETTLE_LOCKS[date] = threading.Lock()
        return lock


def load_auction_sector_nodes(db: Any, date: str, *, now: datetime | None = None,
                              fetch_fn: Any = None,
                              ) -> tuple[dict[str, Any] | None, dict[str, Any]]:
    """读口单实现：冻结档直取；过窗未冻结 → 结算落库（幂等）+返回；未过窗 → not_due。
    同日结算串行（进程内每日期锁，锁内复核冻结档）。"""
    try:
        doc = db[COLLECTION].find_one({"_id": f"{date}:AUCTION_SECTOR_NODES"})
        if doc and doc.get("rows") is not None:
            return doc, {"state": "frozen", "source": COLLECTION}
    except Exception as exc:  # noqa: BLE001 — 读失败不阻断
        return None, {"state": f"read_failed:{type(exc).__name__}"}
    if not auction_nodes_due(date):
        return None, {"state": "not_due", "freezeGate": "09:27:00",
                      "now": shanghai_now().isoformat(timespec="seconds")}
    with _settle_lock(date):
        try:
            again = db[COLLECTION].find_one({"_id": f"{date}:AUCTION_SECTOR_NODES"})
        except Exception:  # noqa: BLE001 — 复核读失败按未冻结处理，交结算
            again = None
        if again and again.get("rows") is not None:
            return again, {"state": "frozen", "source": COLLECTION}
        try:
            doc = settle_auction_sector_nodes(db, date, now=now, fetch_fn=fetch_fn)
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
