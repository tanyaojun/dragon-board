# -*- coding: utf-8 -*-
"""题材周期状态机操作层（P2 立项 v2，2026-11-02 九裁决）。

取料（Q7:A 双轨）：
- 主算：day_leader_rows(space_mode) 重算（rank_board_stocks_seal v13 复合键
  2026-12-24 换代：现役连板主键、当日封板独占旗位，与【题材龙头】打标链同源，
  零 token）；
- 对账：增量日读台账 hotlist_jev_theme_leader_labels 行内结构事实
  （唯一键 (tradingDate, board, segment)，v12 §2.2），code/streak/
  leaderSealedToday 与重算不一致 → cycleReconcileGaps 披露（不静默不覆盖）。

落库：hotlist_jev_theme_cycle，每板块×轨每日一文档（_id={date}:{board}:{segment}），
幂等 upsert。升序重放（状态跨日携带）：单日步进读前一日各板块态。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from backend.data.repositories.repository_factory import get_runtime_mongodb_database  # noqa: E402
from backend.analysis.hotlist.theme_cycle import STATE_LABELS_CN, step_day
from backend.operations.jev_label_jiuyan import trading_dates_before
from backend.operations.leader_wzs import (bars_covering,
                                           covering_day_change_fetcher,
                                           covering_gain_fetcher)
from backend.operations.theme_leader_baseline import day_leader_rows

COLLECTION = "hotlist_jev_theme_cycle"

# Q2=A：龙一 10 日涨幅创近 20 日新高 → gain10(T) > max(gain10(T-19..T-1))，
# 需 30 根日线（T 及其前 29 根）
_GAIN10_HIGH_OFFSET = 40


def _nodes_by_board(db: Any, date: str) -> dict[str, str | None]:
    doc = db["hotlist_jev_sector_nodes"].find_one(
        {"_id": f"{date}:SECTOR_NODES"}, {"rows.board": 1, "rows.node": 1})
    return {str(r.get("board")): r.get("node")
            for r in (doc or {}).get("rows") or [] if r.get("board")}


def _wzs_day(db: Any, date: str) -> dict[str, Any] | None:
    return db["hotlist_jev_leader_wzs"].find_one({"_id": date})


def _pool_boards(wzs_doc: dict[str, Any] | None) -> set[tuple[str, str]]:
    """Q4:A：P1 观察池在位板块×轨（池行 windowK∈{0,1,2} 即全部池行）。"""
    out: set[tuple[str, str]] = set()
    for r in (wzs_doc or {}).get("poolRows") or []:
        out.add((str(r.get("board")), str(r.get("segment") or "main")))
    return out


# 全量回填单档大 offset：一次拉取进程内缓存跨日复用（阶梯式逐档重试每档一次连接）
_BAR_OFFSET = 250


def _state_board_key(db: Any, board: str, sector_id: Any = None) -> str:
    """状态机续态键的板块段：master 模式=link_key（行挂实体 ID 且实体在役 → 按 ID；
    ID 指向退役/未知实体或未挂 ID → 按当前别名表解析取在役实体，再退归一名等值），
    分组名漂移不再劈开同一板块的状态机；legacy=板块名原值（行为逐字不变）。"""
    from backend.services.theme.sector_master.mode import master_mode
    if master_mode():
        from backend.services.theme.sector_master.resolver import link_key, registry
        sid = str(sector_id or "").strip()
        if sid:
            entity = (registry(db).get("entities") or {}).get(sid)
            if entity is not None and entity.get("status") == "active":
                return f"id:{sid}"
        return link_key(board, None, db) or str(board)
    return str(board)


def _gain10_new_high_codes(db: Any, date: str,
                           leader_rows: list[dict]) -> set[str]:
    """Q2=A：龙一 10 日涨幅创近 20 日新高的 code 集合（缺日线如实不算）。"""
    out: set[str] = set()
    for r in leader_rows:
        code = str(r.get("code") or "")
        if not code:
            continue
        bars = bars_covering(code, date, min_dates=30, offsets=(_BAR_OFFSET,))
        if not bars:
            continue
        ds = [d for d in sorted(bars) if d <= date]
        if len(ds) < 21 or ds[-1] != date:
            continue
        closes = [bars[d].get("close") for d in ds]
        if any(not c for c in closes):
            continue
        gains = [closes[i] / closes[i - 10] - 1
                 for i in range(10, len(closes))]
        if len(gains) < 2:
            continue
        if gains[-1] > max(gains[:-1][-19:]):
            out.add(code)
    return out


def _reconcile_with_labels(db: Any, date: str,
                           leader_rows: list[dict]) -> list[str]:
    """Q7:A 双轨对账：重算龙一行 vs 台账行结构事实（漂移披露不覆盖）。

    对账键：legacy=(板块名, 轨) 名字等值；master=续态键（行挂实体 ID 优先、按名
    解析退归一名，分组名≠标准名的板块不再被当「台账未覆盖」跳过），gap 文案板块
    名=重算行名（master=实体标准名）。"""
    from backend.services.theme.sector_master.mode import master_mode
    gaps: list[str] = []
    docs = list(db["hotlist_jev_theme_leader_labels"].find(
        {"tradingDate": date, "status": "ok", "leaderSuperseded": {"$ne": True}},
        {"board": 1, "code": 1, "name": 1, "segmentRows": 1, "structure": 1,
         "sectorId": 1}))

    def _doc_seg(d: dict) -> str:
        seg = None
        for sr in d.get("segmentRows") or []:
            if sr.get("code") == d.get("code"):
                seg = sr.get("segment")
                break
        return seg or "legacy"

    if master_mode():
        from backend.services.theme.sector_master.resolver import link_key

        def _row_key(board: str, sid: Any) -> str:
            return link_key(board, sid, db) or board

        label_by_key: dict[tuple[str, str], dict] = {}
        for d in docs:
            label_by_key[(_row_key(str(d.get("board")), d.get("sectorId")),
                          _doc_seg(d))] = d
        for r in leader_rows:
            key = (_row_key(str(r.get("board")), r.get("sectorId")),
                   str(r.get("segment") or "main"))
            lab = label_by_key.get(key)
            if lab is None:
                continue   # 台账未覆盖该板块/轨（回填样本/门拦截），非漂移
            if str(lab.get("code")) != str(r.get("code")):
                gaps.append(f"{date} {r.get('board')}({key[1]}): 重算龙一 {r.get('code')} "
                            f"vs 台账 {lab.get('code')}（漂移披露，不覆盖）")
        return gaps
    label_by_key = {}
    for d in docs:
        label_by_key[(str(d.get("board")), _doc_seg(d))] = d
    for r in leader_rows:
        key = (str(r.get("board")), str(r.get("segment") or "main"))
        lab = label_by_key.get(key)
        if lab is None:
            continue   # 台账未覆盖该板块/轨（回填样本/门拦截），非漂移
        if str(lab.get("code")) != str(r.get("code")):
            gaps.append(f"{date} {key[0]}({key[1]}): 重算龙一 {r.get('code')} "
                        f"vs 台账 {lab.get('code')}（漂移披露，不覆盖）")
    return gaps


def collect_day_inputs(db: Any, date: str, dataset_id: str,
                       *, reconcile: bool = True) -> dict[str, Any] | None:
    """单日原料（升序重放的一个元素）；龙一行不可算（THS 缺失）→ leaders 空列。"""
    nodes = _nodes_by_board(db, date)
    wzs_doc = _wzs_day(db, date)
    events = [{"board": e["board"], "segment": e.get("segment") or "main",
               "type": e["type"]}
              for e in (wzs_doc or {}).get("events") or []]
    # 深历史回填必传覆盖式 fetcher（默认实现只拉最近 15 根日线，老日期 gain10
    # 全不可算 → 整板块跳过，实证 10-27 前全空）；pool_dates 同 P1 判定链
    # leaders_for 同参（近 3 个封板日）：断板候选进池才能产出 reboundCandidates
    # 披露（v13 弱转强事件门的原料，缺则门如实不判）
    prev_dates = trading_dates_before(db, date, 3, dataset_id)
    rows, _meta = day_leader_rows(
        db, date, dataset_id, space_mode=True,
        prev_date=prev_dates[-1] if prev_dates else None,
        pool_dates=prev_dates,
        gain_fetcher=lambda codes, end: covering_gain_fetcher(
            codes, end, offsets=(_BAR_OFFSET,)),
        day_change_fetcher=covering_day_change_fetcher)
    if rows is None:
        rows = []
    # v5.1 三链合一锚定（2026-11-09 用户裁决）：有当日节点档（v6）时龙一行按档过滤
    # （单龙口径全站一致）；无档（深历史回填）保持原推导，anchored=False 如实随行
    from backend.operations.sector_nodes import ledger_leaders, anchor_rows_to_ledger
    _ledger_err = None
    try:
        _ledger = ledger_leaders(db, date)
    except Exception as exc:
        _ledger = None   # 深历史回填/mock 无节点集合：未锚定，不阻断（异常类型留痕）
        _ledger_err = type(exc).__name__
    rows, anchor_info = anchor_rows_to_ledger(rows, _ledger)
    if _ledger_err:
        anchor_info = {"anchored": False, "error": _ledger_err}
    high_codes = _gain10_new_high_codes(db, date, rows)
    # v13 弱转强事件门原料（2026-12-24 用户裁决，预登记
    # space-leader-height-primary-preregistration-20261224）：龙一恒封板后，
    # 「龙头断板」改判昨日龙一今日断板——昨日龙一读节点台账（同名对位，改名板块
    # 如实缺位不判门）；今日断板证据=行内 reboundCandidates（高度≥2 未跌停保留集）
    prev_date_1 = prev_dates[-1] if prev_dates else None
    prev_leader_by_board: dict[str, str] = {}
    if prev_date_1:
        try:
            for _b, _lead in (ledger_leaders(db, prev_date_1) or {}).items():
                _pc = str((_lead or {}).get("code") or "")[-6:]
                if _pc:
                    prev_leader_by_board[str(_b)] = _pc
        except Exception:
            prev_leader_by_board = {}   # 台账不可得：门不判，不猜
    leaders = [{"board": r["board"], "segment": r.get("segment") or "main",
                "code": r["code"], "name": r.get("name"),
                "leaderSealedToday": r.get("leaderSealedToday"),
                "streak": r.get("streak"),
                "gain10NewHigh": r["code"] in high_codes,
                "prevLeaderCode": prev_leader_by_board.get(r["board"]),
                "reboundCodes": sorted({str((c or {}).get("code") or "")[-6:]
                                        for c in (r.get("reboundCandidates") or [])
                                        if (c or {}).get("code")})}
               for r in rows]
    return {"date": date, "nodes": nodes, "events": events,
            "leaders": leaders, "pool_boards": _pool_boards(wzs_doc),
            "reconcile_gaps": _reconcile_with_labels(db, date, rows)
            if reconcile else [],
            "ledgerAnchor": anchor_info}


def build_and_save_theme_cycle(db: Any, dates: list[str],
                               dataset_id: str = "dragonboard_live",
                               *, force: bool = False) -> dict[str, Any]:
    """升序重放 dates 并落库（幂等 upsert，每来源板块名×轨每日一文档）。

    重放起点状态取库中 dates[0] 前一交易日已落库态（断点续跑）；无 → None
    （首见定态，Q1=B）。master 模式当日 universe 先按续态键归并（同实体多来源名
    一组，每实体×轨每日只步进一次），组内各来源名各出一份同状态文档；legacy 每
    名自成一组（行为逐字不变）。返回汇总。"""
    from backend.services.theme.sector_master.mode import master_mode
    master = master_mode()
    registry_error = None
    if master:
        # 注册表读失败：名字解析不可用，续态键退名字等值；原因随档披露，不阻断落档
        from backend.services.theme.sector_master import resolver
        registry_error = resolver.registry(db).get("reason")
    # 续跑：读首日前一日的库态作为重放起点（master 模式板块段换续态键，见 _state_board_key）
    pre_states: dict[tuple[str, str], dict] = {}
    if dates:
        prev_dates = trading_dates_before(db, dates[0], 1, dataset_id)
        if prev_dates:
            for d in db[COLLECTION].find({"tradingDate": prev_dates[0]},
                                         {"board": 1, "segment": 1, "state": 1,
                                          "sectorId": 1, "windowOpenedOn": 1,
                                          "terminatedOn": 1, "cycleRound": 1}):
                b = str(d["board"])
                pre_states[(_state_board_key(db, b, d.get("sectorId")) if master else b,
                            str(d.get("segment") or "main"))] = d

    inputs = [collect_day_inputs(db, d, dataset_id) for d in dates]

    summary = {"dates": len(dates), "rows": 0, "migrated": 0, "gaps": []}
    states: dict[tuple[str, str], str] = {k: v["state"]
                                          for k, v in pre_states.items()}
    # 续跑恢复窗态：开窗日随文档落痕（windowOpenedOn），无则视为无窗；
    # 终态（Q3:A 吸收）不恢复窗——终结后窗已失效，续跑不再参与窗满判定
    #（否则 terminal 行 evidence.windowFull 恒 True 误导展示）；同时沿用 terminatedOn
    windows: dict[tuple[str, str], Any] = {
        k: v["windowOpenedOn"] for k, v in pre_states.items()
        if v.get("windowOpenedOn") and v.get("state") != "terminal"}
    terminated: dict[tuple[str, str], str] = {
        k: v["terminatedOn"] for k, v in pre_states.items()
        if v.get("terminatedOn")}
    # P3 周期轮次（R4 落痕）：0 起始，cycle_restart 迁移日 +1
    rounds: dict[tuple[str, str], int] = {
        k: int(v.get("cycleRound") or 0) for k, v in pre_states.items()}
    for day, inp in zip(dates, inputs):
        if inp is None:
            summary["gaps"].append(f"{day}: 原料不可得（异常）")
            continue
        # 窗满判定基准：{today, T-1, T-2}（开窗日不在此集=差 ≥3 交易日）
        recent_days = {day, *trading_dates_before(db, day, 2, dataset_id)}
        pool = inp["pool_boards"]
        ev_by_key: dict[tuple[str, str], list[str]] = {}
        for e in inp["events"]:
            ev_by_key.setdefault((e["board"], e["segment"]), []).append(e["type"])
        ld_by_key = {(r["board"], r["segment"]): r for r in inp["leaders"]}
        universe = (set(inp["nodes"])
                    | {b for (b, _s) in ld_by_key}
                    | {b for (b, _s) in ev_by_key})
        # 当日 universe 按续态键归并（master=同实体多来源名一组；legacy=名字等值，
        # 每名自成一组），每个 (续态键, 轨) 当日只步进一次
        groups: dict[str, list[str]] = {}
        for board in sorted(universe):
            sector_id = None
            if master:
                from backend.services.theme.sector_master import resolver
                _hit = resolver.resolve_sector(board, db)
                sector_id = (_hit or {}).get("sectorId")
            state_board = _state_board_key(db, board, sector_id) if master else board
            groups.setdefault(state_board, []).append(board)
        for state_board in sorted(groups):
            names = groups[state_board]   # sorted(universe) 迭代序=名字升序
            sector_id = (state_board[3:]
                         if master and state_board.startswith("id:") else None)
            segs: set[str] = set()
            for b in names:
                segs |= {s for (n, s) in ev_by_key if n == b}
                segs |= {s for (n, s) in ld_by_key if n == b}
            for segment in sorted(segs or {"main"}):
                key = (state_board, segment)
                # 组内当日原料按原始名取数后归并（原料键=名字等值；key=跨日续态键）
                node_vals = {b: inp["nodes"][b] for b in names if b in inp["nodes"]}
                distinct_nodes = list(dict.fromkeys(node_vals.values()))
                node = distinct_nodes[0] if len(distinct_nodes) == 1 else None
                merged_events: list[str] = []
                for b in names:
                    merged_events.extend(ev_by_key.get((b, segment)) or [])
                ld = next((ld_by_key[(b, segment)] for b in names
                           if (b, segment) in ld_by_key), None)
                in_pool = any((b, segment) in pool for b in names)
                opened_on = windows.get(key)
                # Q4:A：窗满=断板开窗后交易日差 ≥3（k≥3 出池当日记窗满）；
                # 不以池在位判窗满（池含任意断板股，热门板块池永非空）
                window_full = (opened_on is not None
                               and opened_on not in recent_days)
                window_open = opened_on is not None
                new_state, transition = step_day(
                    states.get(key), node=node,
                    event_types=merged_events,
                    leader_broken=bool(ld) and bool(ld.get("prevLeaderCode"))
                    and ld["prevLeaderCode"] in (ld.get("reboundCodes") or []),
                    leader_advanced=bool(ld) and ld.get("leaderSealedToday") is True
                    and isinstance(ld.get("streak"), int) and ld["streak"] >= 2,
                    gain10_new_high=bool(ld and ld.get("gain10NewHigh")),
                    window_open=window_open, window_full=window_full,
                    board_present=bool(ld) or in_pool)
                if (bool(ld) and bool(ld.get("prevLeaderCode"))
                        and ld["prevLeaderCode"] in (ld.get("reboundCodes") or [])) \
                        and new_state == "weakening":
                    windows[key] = day    # 昨日龙一断板开窗（含已在转弱态的再断板）
                if new_state in ("wzs", "mainrise"):
                    windows.pop(key, None)
                # Q3:A 吸收态：终结后窗失效（不再参与窗满判定）；终结日随行落痕，
                # 供前端标注「上轮周期」时效语义（重启判据已并入 P3 立项）
                if new_state == "terminal" and transition is not None:
                    terminated[key] = day
                if transition is not None \
                        and transition.get("trigger") == "cycle_restart":
                    rounds[key] = rounds.get(key, 0) + 1
                states[key] = new_state
                evidence = {"node": node,
                            "events": merged_events,
                            "leaderSealedToday": (ld or {}).get("leaderSealedToday"),
                            "streak": (ld or {}).get("streak"),
                            "prevLeaderCode": (ld or {}).get("prevLeaderCode"),
                            "reboundCodes": (ld or {}).get("reboundCodes"),
                            "gain10NewHigh": bool(ld and ld.get("gain10NewHigh")) or None,
                            "inPool": in_pool or None,
                            "windowFull": window_full or None}
                if master and len(node_vals) >= 2:
                    # 组内 ≥2 个名字有节点行：逐名节点值随档披露（冲突=不可判的原料事实）
                    evidence["sourceNodes"] = dict(node_vals)
                window_opened_on = (windows.get(key)
                                    if new_state != "terminal" else None)
                terminated_on = terminated.get(key)
                cycle_round = rounds.get(key, 0)
                generated_at = datetime.now(timezone.utc).isoformat()
                for b in names:
                    doc = {"_id": f"{day}:{b}:{segment}",
                           "tradingDate": day, "board": b, "segment": segment,
                           "state": new_state,
                           "stateCn": STATE_LABELS_CN.get(new_state, new_state),
                           "prev": transition["from"] if transition else new_state,
                           "migrated": transition is not None,
                           "transition": transition,
                           "evidence": dict(evidence),
                           "windowOpenedOn": window_opened_on,
                           "terminatedOn": terminated_on,
                           "cycleRound": cycle_round,
                           "cycleReconcileGaps": inp["reconcile_gaps"] or None,
                           "generatedAt": generated_at}
                    if master:
                        doc["sectorId"] = sector_id or None
                        if registry_error:
                            doc["masterRegistryError"] = str(registry_error)
                        if len(names) >= 2:
                            doc["sourceNames"] = list(names)
                    db[COLLECTION].replace_one({"_id": doc["_id"]}, doc, upsert=True)
                    summary["rows"] += 1
                if transition:
                    summary["migrated"] += 1
        if inp["reconcile_gaps"]:
            summary["gaps"].extend(inp["reconcile_gaps"])
        print(f"[theme-cycle] {day} rows={summary['rows']} migrated={summary['migrated']} "
              f"done={summary['dates'] and dates.index(day) + 1}/{len(dates)}", flush=True)
    return summary


if __name__ == "__main__":   # pragma: no cover — CLI（schedule themeCycle advisory 步）
    import argparse
    import json as _json
    import sys as _sys

    _ap = argparse.ArgumentParser(description="题材周期状态机单日步进（升序链，读前一日库态）")
    _ap.add_argument("--day", help="YYYY-MM-DD（缺省=最近韭研 final 日）")
    _args = _ap.parse_args()
    _db = get_runtime_mongodb_database()
    _day = _args.day
    if not _day:
        _docs = _db["jiuyan_action"].find({"_id": {"$regex": ":final$"}},
                                          {"tradingDate": 1})
        _days = sorted(str(d["tradingDate"]) for d in _docs if d.get("tradingDate"))
        _day = _days[-1] if _days else None
    if not _day:
        print(_json.dumps({"ok": False, "error": "无韭研 final，且未给 --day"}))
        _sys.exit(1)
    _summary = build_and_save_theme_cycle(_db, [_day])
    print(_json.dumps({"ok": True, "date": _day, "rows": _summary["rows"],
                       "migrated": _summary["migrated"],
                       "gaps": len(_summary["gaps"])}, ensure_ascii=False))
