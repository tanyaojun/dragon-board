# -*- coding: utf-8 -*-
"""master 模式链读数：成员源 = 板块主数据快照，选序与结构判定复用既有单源。

读数层链侧落位：行集仍由打标分组名选定（解析出的实体
按主数据全成员计读数，未解析原名按分组原成员计并标 unresolved）；封板/触板/
连板高度与龙一择序沿用既有单源（sealed_and_info / jiuyan_streak_map /
rank_board_stocks / space 分轨），只替换「板块名 → 成员」这一层原料。计数在
成员全宇宙上进行——一股属多个实体时各实体各计一次；家数列（boardN）例外：
韭研分组口径；候选池（龙头/梯队输入）自 v13（2026-12-24）起 =（实体成员 ∪ 当日
韭研分组码全集）∩ 封板，与家数列同源（行带 masterMemberN 候选池口径对照）。
"""
from __future__ import annotations

from typing import Any

from backend.analysis.hotlist.jev_driver_ammo import DEFAULT_DATASET_ID
from backend.services.theme.sector_master import resolver
from backend.services.theme.sector_master.adaptors import _label_group_standard_names


def _st_entry(st: dict | None, code: str, streaks: dict[str, Any],
              days_boards_fn: Any) -> dict:
    """股票档 → 龙头候选条目（韭研档缺席字段如实 None，不猜）。"""
    st = st or {}
    _d, _b = days_boards_fn(st) if st else (None, None)
    return {"code": code, "name": st.get("name"), "time": st.get("time"),
            "streak": streaks.get(code), "days": _d, "boards": _b}


def day_leader_rows_master(db: Any, date: str,
                           dataset_id: str = DEFAULT_DATASET_ID,
                           prev_date: str | None = None, *,
                           space_mode: bool = False,
                           pool_dates: list[str] | None = None,
                           gain_fetcher=None,
                           day_change_fetcher=None) -> tuple[list[dict] | None, dict]:
    """当日各板块龙头结构事实行（master 成员源，签名与返回形状同 legacy）。

    成员源：解析出的实体取快照全成员 M(S,T)（与封板集合二分、触板集合计数）；
    未解析分组保留分组原成员（行带 masterBasis=False、sectorId=None，缺口透出）。
    昨日统计以当日成员集为基准（|M(S,T) ∩ 昨日封板/触板集合|，按实体关联，
    改名不断列）；space_mode 断板反包候选池=同实体近池封板成员并入（未解析行
    不带近池候选，如实缺位）。快照缺失整日降级
    （meta.masterUnavailable=snapshot_missing，不回退 legacy 成员混口径）；
    实体成员本身即确定性单归属，无需分组首板块约定。
    """
    from backend.operations.jev_label_jiuyan import _jiuyan_days_boards, jiuyan_streak_map
    from backend.operations.theme_leader_baseline import _space_pick_leaders, sealed_and_info
    from backend.analysis.hotlist.theme_leader_ammo import rank_board_stocks
    from backend.services.theme.sector_master import sources

    sealed, info, meta = sealed_and_info(db, date, dataset_id)
    if sealed is None:
        return None, meta
    snap = resolver.snapshot_for(date, db)
    if snap is None:
        meta["masterUnavailable"] = "snapshot_missing"
        return None, meta
    streaks = jiuyan_streak_map(db, date, dataset_id)
    touched = {c for c, i in info.items() if i.get("zhaban")}

    # 行集分组与龙头候选富集原料（镜像经 sources 适配层，业务链不直读）
    need_dates = {date} | ({prev_date} if prev_date else set())
    if space_mode:
        need_dates |= {pd for pd in (pool_dates or []) if pd}
    fields_by_date = sources.load_action_fields(db, need_dates)
    doc = {"fields": fields_by_date.get(date) or []}
    st_by_code: dict[str, dict] = {}
    for field in doc.get("fields") or []:
        for st in field.get("stocks") or []:
            c = str(st.get("code") or "")[-6:]
            if c and c not in st_by_code:
                st_by_code[c] = st

    members_cache: dict[str, set[str]] = {}

    def _members(sid: str, day: str) -> set[str]:
        key = f"{sid}@{day}"
        if key not in members_cache:
            m = resolver.members_of(sid, day, db)
            members_cache[key] = {str(c)[-6:] for c in (m or {}).get("codes") or []}
        return members_cache[key]

    std = _label_group_standard_names(
        db, [str((f or {}).get("name") or "") for f in doc.get("fields") or []])
    resolved: dict[str, str] = {}   # sid → 标准名（行集实体，保持分组出现序）
    unresolved_groups: list[str] = []
    group_fields: dict[str, dict] = {}
    # 韭研分组口径封板码集（节点家数列口径）与分组码全集（候选池并集口径）：
    # 键与行集对齐——resolved=sectorId，unresolved=原分组名；同实体异名分组 set 累加
    # 防双计。全集不限当日封板：断板股（今日未封的昨日分组成员）也要进近池候选，
    # 否则反包披露漏当日断板的昨日旗帆（12-24 粤宏远A 实证）
    group_sealed: dict[str, set[str]] = {}
    group_all: dict[str, set[str]] = {}
    for field in doc.get("fields") or []:
        bname = str(field.get("name") or "").strip()
        if not bname or bname in group_fields:
            continue
        group_fields[bname] = field
        sid = resolver.resolve_sector(bname, db)
        gkey = sid["sectorId"] if sid else bname
        codes6 = [str(st.get("code") or "")[-6:]
                  for st in field.get("stocks") or [] if st.get("code")]
        group_all.setdefault(gkey, set()).update(codes6)
        group_sealed.setdefault(gkey, set()).update(
            c for c in codes6 if c in sealed)
        if sid is None:
            unresolved_groups.append(bname)
        else:
            resolved.setdefault(sid["sectorId"], sid["name"])

    prev_sealed: set[str] | None = None
    prev_info: dict = {}
    prev_touched: set[str] = set()
    if prev_date:
        prev_sealed, prev_info, _pm = sealed_and_info(db, prev_date, dataset_id)
        prev_touched = {c for c, i in prev_info.items() if i.get("zhaban")}

    # 每行成员与板内统计：resolved=实体全成员；unresolved=分组原成员。
    # 昨日统计以当日成员集为基准：昨封家数/昨日炸板数 = |当日成员 ∩ 昨日集合|，
    # 断板分母不含昨日未封的成员，迁移股不虚增
    rows_src: list[tuple[str, str | None, list[dict], int, dict | None]] = []
    for sid, std_name in resolved.items():
        members = _members(sid, date)
        # 候选池分组同源（2026-12-24 用户裁决，预登记
        # space-leader-height-primary-preregistration-20261224）：龙头候选与家数列
        # （boardNBasis=label_group）同源——实体成员 ∪ 当日韭研分组封板码；主数据
        # 成员合同不动（产业树/KPL 题材/tag 轨政策演进另立预登记）。昨日统计/触板
        # 计数仍用实体口径（语义同名实体，保持最小侵入）
        union = members | (group_all.get(sid) or set())
        stocks = [_st_entry(st_by_code.get(c), c, streaks, _jiuyan_days_boards)
                  for c in sorted(union & sealed)]
        prev_pack = None
        if prev_sealed is not None:
            prev_pack = {"sealedPrev": members & prev_sealed,
                         "zhaban": len(members & prev_touched)}
        rows_src.append((std_name, sid, stocks,
                         len(members & touched), prev_pack))
    for bname in unresolved_groups:
        field = group_fields[bname]
        codes = [str(st.get("code") or "")[-6:] for st in field.get("stocks") or []]
        codes = [c for c in codes if c]
        stocks = [_st_entry(st_by_code.get(c), c, streaks, _jiuyan_days_boards)
                  for c in codes if c in sealed]
        zhaban_n = sum(1 for c in codes if c not in sealed
                       and (info.get(c) or {}).get("zhaban"))
        prev_pack = None
        if prev_sealed is not None:
            prev_codes: set[str] = set()
            prev_zhaban = 0
            for pfield in fields_by_date.get(prev_date) or []:
                if str(pfield.get("name") or "").strip() != bname:
                    continue
                for st in pfield.get("stocks") or []:
                    pc = str(st.get("code") or "")[-6:]
                    if not pc:
                        continue
                    if pc in prev_sealed:
                        prev_codes.add(pc)
                    elif (prev_info.get(pc) or {}).get("zhaban"):
                        prev_zhaban += 1
            prev_pack = {"codes": prev_codes, "zhaban": prev_zhaban,
                         "sameName": True}
        rows_src.append((bname, None, stocks, zhaban_n, prev_pack))

    # space_mode 近池候选（断板反包入口）：resolved=同实体近池封板成员；
    # unresolved 行不带近池候选（无实体可关联，如实缺位）
    pool_prev: dict[str, list[dict]] = {}
    if space_mode:
        for sid, std_name in resolved.items():
            entries: list[dict] = []
            # 近池候选同一并集口径（实体成员 ∪ 当日分组码全集）：分组并入的新题材股
            # 断板后仍留本板块候选池，与旗位候选同源；不限当日封板，昨日分组成员今日
            # 断板才进得了反包披露
            union_codes = (_members(sid, date) | (group_all.get(sid) or set()))
            for pd in reversed(pool_dates or []):
                if not pd or pd == date:
                    continue
                p_sealed, _pi, _pmt = sealed_and_info(db, pd, dataset_id)
                if not p_sealed:
                    continue
                p_streaks = jiuyan_streak_map(db, pd, dataset_id)
                p_st: dict[str, dict] = {}
                for pfield in fields_by_date.get(pd) or []:
                    for st in pfield.get("stocks") or []:
                        pc = str(st.get("code") or "")[-6:]
                        if pc and pc not in p_st:
                            p_st[pc] = st
                have = {c["code"] for c in entries}
                for code in sorted(union_codes & p_sealed):
                    if code in have:
                        continue
                    _pd, _pb = _jiuyan_days_boards(p_st.get(code) or {})
                    entries.append({"code": code, "name": (p_st.get(code) or {}).get("name"),
                                    "time": None, "streak": None,
                                    "days": _pd, "boards": _pb,
                                    "histStreak": p_streaks.get(code), "poolDay": pd})
                    have.add(code)
            if entries:
                pool_prev[std_name] = entries
        meta["leaderAttribution"] = {"version": "sector-master"}

    rows: list[dict] = []
    for board, sid, stocks, zhaban_n, prev_pack in rows_src:
        if not stocks:
            continue
        today_codes = {s["code"] for s in stocks}
        if space_mode:
            cands = list(stocks) + [c for c in pool_prev.get(board, [])
                                    if c["code"] not in today_codes]
            picked, extras = _space_pick_leaders(
                cands, board, today_codes, date,
                pool_prev.get(board, []), meta,
                gain_fetcher=gain_fetcher,
                day_change_fetcher=day_change_fetcher)
            if not picked:
                continue
            leaders_iter = [(seg, ld, ld["code"] in sealed) for seg, ld in picked]
        else:
            extras = {"spaceAnchor": None, "reboundCandidates": []}
            leaders_iter = [(None, rank_board_stocks(stocks)[0], True)]
        prev_members = (prev_pack or {}).get("sealedPrev") or (prev_pack or {}).get("codes")
        # 家数列口径：resolved 行=韭研分组口径；unresolved 行 stocks 本就是
        # 分组原成员，口径不变。候选池口径（实体∪当日分组，v13 同源改造）随行带
        # masterMemberN 并排透出，不伪装一致。
        if sid is not None:
            group_n = len(group_sealed.get(sid) or set())
            board_n, master_n = group_n, len(stocks)
            board_n_basis = "label_group"
        else:
            board_n, master_n = len(stocks), len(stocks)
            board_n_basis = "label_group"
        for seg, leader, sealed_today in leaders_iter:
            leader_streak = leader["streak"] if sealed_today else None
            leader_time = leader["time"] if sealed_today else None
            others = [s for s in stocks if s["code"] != leader["code"]]
            prev_peers = (sum(1 for s in others if s["code"] in prev_sealed)
                          if prev_sealed is not None else None)
            shape = {"first": 0, "two": 0, "threePlus": 0, "unknown": 0}
            for s in stocks:
                sv = s["streak"]
                if sv is None:
                    shape["unknown"] += 1
                elif sv == 1:
                    shape["first"] += 1
                elif sv == 2:
                    shape["two"] += 1
                else:
                    shape["threePlus"] += 1
            second_streak = max((s["streak"] for s in others
                                 if isinstance(s["streak"], int)), default=None)
            prev_total = (len(prev_members or set())
                          if prev_sealed is not None else None)
            prev_still = (len((prev_members or set()) & sealed)
                          if prev_sealed is not None else None)
            row = {
                "date": date, "board": board, "segment": seg,
                "sectorId": sid,
                "masterBasis": sid is not None,
                "code": leader["code"], "name": leader.get("name"),
                "streak": leader_streak, "time": leader_time,
                "boardN": board_n, "othersN": len(others),
                "masterMemberN": master_n, "boardNBasis": board_n_basis,
                "ladderFollowers": (None if not sealed_today else sum(
                    1 for s in others
                    if (s["streak"] or 0) >= max(1, (leader_streak or 1) - 1))),
                "prevPeers": prev_peers,
                "prevBoardN": (sum(1 for s in stocks if s["code"] in prev_sealed)
                               if prev_sealed is not None else None),
                "prevTotal": prev_total,
                "prevStill": prev_still,
                "zhabanN": zhaban_n,
                "prevZhabanN": ((prev_pack or {}).get("zhaban")
                                if prev_sealed is not None else None),
                "ladderShape": shape,
                "secondStreak": second_streak,
                "peerCodes": [s["code"] for s in others],
                "boardCodes": [s["code"] for s in stocks],
                "gain10": (leader.get("gain10") if space_mode else None),
                "days": (leader.get("days") if space_mode else None),
                "boards": (leader.get("boards") if space_mode else None),
                "leaderSealedToday": sealed_today,
                "poolDay": (leader.get("poolDay") if space_mode else None),
                # v13 分层披露（2026-12-24 用户裁决）：空间锚/反包候选随龙一行落库；
                # 非 space_mode 恒空（不伪造）
                "spaceAnchor": (extras.get("spaceAnchor") if space_mode else None),
                "reboundCandidates": (extras.get("reboundCandidates")
                                      if space_mode else []),
            }
            rows.append(row)
    if space_mode:
        meta["leaderMode"] = "space"
    return rows, meta


def promotion_by_board_master(db: Any, prev_date: str | None, date: str,
                              dataset_id: str = DEFAULT_DATASET_ID) -> dict[str, Any]:
    """晋级链按板块（master 成员源，返回形状同 legacy _promotion_by_board）。

    晋级集合 = M(S,T) ∩ Sealed(T-1) ∩ Sealed(T)（全成员）；promGe2 = 其中真连板
    ≥2；池外晋级（昨日不在韭研名单池）合并进 byBoard 并单列披露（V4 条款 1）。
    行集实体与未解析分组都参与（未解析分组按当日分组原成员计）。
    """
    from backend.operations.jev_label_jiuyan import jiuyan_streak_map
    from backend.operations.theme_leader_baseline import sealed_and_info
    from backend.services.theme.sector_master import sources

    empty = {"ok": False, "reason": None, "byBoard": {}, "ge2ByBoard": {},
             "outByBoard": {}, "outGe2ByBoard": {}, "unattributed": []}
    if not prev_date:
        empty["reason"] = "无昨日交易日"
        return empty
    sealed_prev, _pi, _pm = sealed_and_info(db, prev_date, dataset_id)
    sealed_today, _ti, _tm = sealed_and_info(db, date, dataset_id)
    if sealed_prev is None or sealed_today is None:
        empty["reason"] = "封板集合不可二分"
        return empty
    snap = resolver.snapshot_for(date, db)
    if snap is None:
        empty["reason"] = "snapshot_missing"
        return empty
    streaks = jiuyan_streak_map(db, date, dataset_id)
    # 韭研名单池（昨日池，作池外披露分母）：昨日 final 分组股票并集
    prev_pool_codes: set[str] = set()
    for field in sources.load_action_fields(db, {prev_date}).get(prev_date) or []:
        for st in field.get("stocks") or []:
            c = str(st.get("code") or "")[-6:]
            if c:
                prev_pool_codes.add(c)

    from backend.analysis.hotlist import sector_readings

    def _rows_spec() -> list[tuple[str, str | None, set[str]]]:
        from backend.services.theme.sector_master.adaptors import _label_group_standard_names as _std
        doc = {"fields": sources.load_action_fields(db, {date}).get(date) or []}
        names = [str((f or {}).get("name") or "").strip() for f in doc.get("fields") or []]
        std = _std(db, names)
        spec: list[tuple[str, str | None, set[str]]] = []
        seen_rows: set[str] = set()
        for field in doc.get("fields") or []:
            bname = str(field.get("name") or "").strip()
            if not bname:
                continue
            resolved = resolver.resolve_sector(bname, db)
            if resolved is not None:
                # 行集=分组名解析出的实体：同日多个分组名解析到同一实体只出一行
                key = f"id:{resolved['sectorId']}"
                if key in seen_rows:
                    continue
                seen_rows.add(key)
                m = resolver.members_of(resolved["sectorId"], date, db)
                codes = {str(c)[-6:] for c in (m or {}).get("codes") or []}
                spec.append((resolved["name"], resolved["sectorId"], codes))
            else:
                if f"n:{bname}" in seen_rows:
                    continue
                seen_rows.add(f"n:{bname}")
                codes = {str(st.get("code") or "")[-6:]
                         for st in field.get("stocks") or []}
                spec.append((bname, None, codes))
        return spec

    by_board: dict[str, int] = {}
    ge2_by_board: dict[str, int] = {}
    out_by_board: dict[str, int] = {}
    out_ge2_by_board: dict[str, int] = {}
    attributed: set[str] = set()
    for board, _sid, members in _rows_spec():
        out = sector_readings.promotion(members, sealed_prev, sealed_today, streaks,
                                        in_prev_pool=prev_pool_codes)
        if out.get("promN"):
            by_board[board] = by_board.get(board, 0) + out["promN"]
            attributed |= members & sealed_prev & sealed_today
        if out.get("promGe2"):
            ge2_by_board[board] = ge2_by_board.get(board, 0) + out["promGe2"]
        if out.get("promOutOfPoolN"):
            out_by_board[board] = out_by_board.get(board, 0) + out["promOutOfPoolN"]
        if out.get("promOutOfPoolGe2"):
            out_ge2_by_board[board] = (out_ge2_by_board.get(board, 0)
                                       + out["promOutOfPoolGe2"])
    unattributed = sorted((sealed_prev & sealed_today) - attributed)
    return {"ok": True, "byBoard": by_board, "ge2ByBoard": ge2_by_board,
            "outByBoard": out_by_board, "outGe2ByBoard": out_ge2_by_board,
            "unattributed": unattributed}


def auction_board_universe_master(db: Any, date: str, prev_rows: dict[str, Any],
                                 base_codes: set[str],
                                 attr: dict[str, dict] | None) -> dict[str, Any]:
    """竞价板块读数的 master 原料：成员宇宙、行集与昨日封板池归属（纯计算层不改）。

    成员宇宙 = 按结算日快照全部实体的成员（一股属多个实体时各实体各计一次），
    以主归属标准名为键；行集 = T-1 档板块（按 sectorId / 别名解析到标准名，
    sectorId 指向退役实体或旧档无 ID 时按名字重解析取在役实体；多条档行归一到
    同一实体时保留 T-1 档行序的首条）∪ 当日试盘行展示归属（boardDisplay 单值：
    韭研分组名＞链顶实体，缺席回落 board 主归属；不展开多归属——多归属成员
    仍在成员宇宙内按实体分板计数，只是不派生行）；昨日封板池成员按实体归属分板。
    返回键与 legacy 装配层同形：b_idx（主归属）、boards、members_by_board、
    base_by_board、prev_rows（标准名键）、meta（prevRowsUnresolved/universeN/
    rowsetSources 各来源入集计数/trialRowsUnresolved/boardMeta）。当日档缺回落
    ≤date 最新旧档（boardMeta.stale 披露，由调用方透出到档级 meta）；≤date 全无
    快照或实体注册表读失败 → universe_missing（带原因），调用方整档降级不回退
    legacy 宇宙混口径。
    """
    from backend.services.theme.sector_master import adaptors

    b_idx, b_meta = adaptors.board_index_master(db, date, allow_lazy=False)
    if not b_idx:
        return {"universe_missing": b_meta.get("reason") or "snapshot_missing",
                "b_idx": {}, "boards": set(), "members_by_board": {},
                "base_by_board": {}, "prev_rows": {}, "meta": {}}
    reg = resolver.registry(db)
    if reg.get("reason"):
        # 注册表读失败 → 实体名与别名解析全不可用，宇宙按缺席处理（原因透出），
        # 不落成员全空的 ok 档
        return {"universe_missing": str(reg["reason"]),
                "b_idx": {}, "boards": set(), "members_by_board": {},
                "base_by_board": {}, "prev_rows": {}, "meta": {}}
    snap = resolver.snapshot_for(date, db, allow_lazy=False) or {}
    entities = reg.get("entities") or {}
    name_by_id = {sid: str((e or {}).get("name") or "")
                  for sid, e in entities.items()}
    members_by_board: dict[str, list[str]] = {}
    for sid, row in (snap.get("sectors") or {}).items():
        name = name_by_id.get(sid) or ""
        if not name:
            continue
        bucket = members_by_board.setdefault(name, [])
        for c in row.get("codes") or []:
            bucket.append(str(c)[-6:])

    # T-1 档行键归一：新档自带 sectorId 且实体在役 → 标准名；sectorId 指向退役
    # 实体或旧档无 ID → 按当前别名表重解析取在役实体；解析不到按原名出行并计入
    # 未解析（fail-visible），不沿用退役实体名
    std_prev: dict[str, dict[str, Any]] = {}
    unresolved: list[str] = []
    for raw_name, row in (prev_rows or {}).items():
        sid = str(row.get("sectorId") or "")
        entity = entities.get(sid) if sid else None
        name = (str((entity or {}).get("name") or "")
                if entity is not None and entity.get("status") == "active" else "")
        resolved_sid = sid if name else None
        if not name:
            hit = resolver.resolve_sector(raw_name, db)
            if hit is not None:
                name = hit["name"]
                resolved_sid = hit["sectorId"]
        if not name:
            unresolved.append(str(raw_name))
            name = str(raw_name)
        std_prev.setdefault(name, {**row, "board": name, "sectorId": resolved_sid})

    # 行集 = T-1 标准名 ∪ 当日试盘行展示归属（boardDisplay 单值，不展开多归属；
    # 多归属成员仍在成员宇宙内按实体分板计数，只是不派生行）；boardDisplay 缺席
    # （旧调用方）回落 board 主归属；各来源入集计数结构化披露
    boards: set[str] = set(std_prev)
    trial_names: dict[str, set[str]] = {"display": set(), "board": set()}
    for a in (attr or {}).values():
        disp = a.get("boardDisplay")
        if disp:
            trial_names["display"].add(str(disp))
            boards.add(str(disp))
        elif a.get("board"):
            trial_names["board"].add(str(a["board"]))
            boards.add(str(a["board"]))
    base_by_board: dict[str, set[str]] = {}
    for c in base_codes:
        for b in resolver.profile(c, date, db, allow_lazy=False):
            name = str(b.get("name") or "")
            if name:
                base_by_board.setdefault(name, set()).add(str(c)[-6:])
    meta = {"universeN": len(b_idx), "prevRowsUnresolved": sorted(set(unresolved)),
            "rowsetSources": {"prevRows": len(std_prev),
                              "trialDisplay": len(trial_names["display"]),
                              "trialBoardFallback": len(trial_names["board"])},
            "trialRowsUnresolved": sorted(
                n for n in trial_names["display"] | trial_names["board"]
                if resolver.resolve_sector(n, db) is None),
            "boardMeta": b_meta}
    return {"b_idx": b_idx, "boards": boards, "members_by_board": members_by_board,
            "base_by_board": base_by_board, "prev_rows": std_prev, "meta": meta}
