# -*- coding: utf-8 -*-
"""板块主数据来源适配：把上游镜像集合读成纯 dict/set 原料。

只读约束：不改写、不复制落库、不改名。缺集合 / 读异常一律结构化降级：
dict 返回带 "errors"（集合 → 异常类型名），list 返回为 SourceList（列表
透传 + errors 属性），不向调用方主链抛异常。
"""
from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import date as _date
from typing import Any

from backend.analysis.theme.sector_master_rules import (
    code6,
    normalize_name,
    pick_node_per_name,
)

COLLECTION_TREE = "jiuyan_industry_stocks"
COLLECTION_AI_TREE = "jiuyan_ai_industry"
COLLECTION_THEMES = "themes"
COLLECTION_THEME_MAPPINGS = "theme_stock_mappings"
COLLECTION_ACTION = "jiuyan_action"
COLLECTION_DABAN_POOL = "kpl_daban_pool"
COLLECTION_SECTOR_NODES = "hotlist_jev_sector_nodes"
COLLECTION_AUCTION_LABELS = "hotlist_jev_auction_leader_labels"
COLLECTION_THEME_LEADER_LABELS = "hotlist_jev_theme_leader_labels"
COLLECTION_BIDDING_RAW = "kpl_morning_bidding_raw"

_TAG_SPLIT = re.compile(r"[、，,/]")
_TRAILING_COUNT_PAREN = re.compile(r"\(\d+\)$")


class SourceList(list):
    """列表透传载体，附 errors 属性（读异常结构化降级通道，不改变元素形状）。"""

    def __init__(self, items: Any = (), errors: dict[str, str] | None = None) -> None:
        super().__init__(items)
        self.errors: dict[str, str] = dict(errors or {})


def _read(db: Any, collection: str, errors: dict[str, str],
          projection: dict[str, int] | None = None) -> list:
    """集合读为 list；读异常记入 errors 并返回空（缺集合同路径自然为空）。

    projection 仅为读库量优化（只取用到的字段），返回文档一律按完整文档读取，
    逻辑不得依赖投影生效。
    """
    try:
        return [d for d in db[collection].find(None, projection) if isinstance(d, dict)]
    except Exception as exc:  # noqa: BLE001 — 结构化降级，不阻断调用方主链
        errors[collection] = type(exc).__name__
        return []


def _is_final(d: dict) -> bool:
    """涨停打标日档的 final 识别：updateKind=final 或 _id 以 ":final" 结尾。"""
    if d.get("updateKind") == "final":
        return True
    return str(d.get("_id") or "").endswith(":final")


def _action_date(d: dict) -> str:
    """涨停打标日档的交易日：tradingDate 优先，回落 _id 前缀。"""
    day = str(d.get("tradingDate") or "").strip()
    if day:
        return day
    return str(d.get("_id") or "").split(":", 1)[0].strip()


def _date_str(value: Any) -> str | None:
    """updatedAt → 日期串（datetime 与字符串双兼容；解析不出返回 None）。"""
    if isinstance(value, _date):
        return value.strftime("%Y-%m-%d")
    matched = re.search(r"\d{4}-\d{2}-\d{2}", str(value or ""))
    return matched.group(0) if matched else None


def _split_labels(value: Any) -> list[str]:
    """标签串拆分：按 顿号/逗号/斜杠 切开，去尾部计数括号，空标签丢弃。"""
    out: list[str] = []
    for part in _TAG_SPLIT.split(str(value or "")):
        token = part.strip().replace("（", "(").replace("）", ")")
        token = _TRAILING_COUNT_PAREN.sub("", token).strip()
        if token:
            out.append(token)
    return out


def _add_stock_tags(tags: dict[str, set[str]], stock: Any, label: Any) -> None:
    """一个个股行 × 一个标签值 → 逐标签收录该股 code6。"""
    code = code6(stock.get("stock_id")) if isinstance(stock, dict) else ""
    if not code:
        return
    for token in _split_labels(label):
        tags.setdefault(token, set()).add(code)


def load_tree(db: Any) -> dict:
    """韭研产业树原料（成分节点 + AI 树一级层级）。

    返回 {"nodes": {节点code: {name, codes, batchDate, stockN}},
    "names": {归一名: 被选节点code}（同名节点按 rules.pick_node_per_name 择一）,
    "duplicates": {归一名: [{code, n, batchDate, chosen}…]}（只有重名才有，code 升序）,
    "order": [节点code…]（按 _id 升序，主归属择序用）,
    "batches": {节点code: batchDate}, "latestBatch": 最新批次日期,
    "aiLevel1": {归一名: {code, parentCode}}（AI 树 level=1 节点，同名取被选节点）,
    "errors": {集合: 异常类型名}}。成分 code 统一取后 6 位。
    """
    errors: dict[str, str] = {}
    nodes: dict[str, dict] = {}
    for d in _read(db, COLLECTION_TREE, errors,
                   {"name": 1, "batchDate": 1, "stockN": 1, "stocks.code": 1}):
        node_code = str(d.get("_id") or "").strip()
        name = str(d.get("name") or "").strip()
        if not node_code or not name:
            continue
        codes = {c for c in (code6(s.get("code")) for s in (d.get("stocks") or [])
                             if isinstance(s, dict)) if c}
        stock_n = d.get("stockN")
        if isinstance(stock_n, bool) or not isinstance(stock_n, int):
            stock_n = len(codes)
        batch = str(d.get("batchDate") or "").strip() or None
        nodes[node_code] = {"name": name, "codes": codes, "batchDate": batch,
                            "stockN": stock_n}
    names, dropped = pick_node_per_name(nodes)
    duplicates = {name: [{"code": code, "n": len(nodes[code]["codes"]),
                         "batchDate": nodes[code]["batchDate"],
                         "chosen": code == names[name]}
                        for code in sorted([names[name]] + dropped[name])]
                  for name in sorted(dropped)}
    batches = {code: nodes[code]["batchDate"] for code in sorted(nodes)}
    dated = [b for b in batches.values() if b]
    ai_rows: dict[str, list[dict]] = {}
    for d in _read(db, COLLECTION_AI_TREE, errors,
                   {"code": 1, "name": 1, "level": 1, "parentCode": 1}):
        try:
            level = int(d.get("level") or 0)
        except (TypeError, ValueError):
            continue
        if level != 1:
            continue
        name = normalize_name(d.get("name"))
        if not name:
            continue
        ai_rows.setdefault(name, []).append(
            {"code": str(d.get("code") or ""), "parentCode": str(d.get("parentCode") or "")})
    ai: dict[str, dict] = {}
    for name, rows in ai_rows.items():
        rows.sort(key=lambda r: r["code"])
        picked = names.get(name)
        ai[name] = next((r for r in rows if picked and r["code"] == picked), rows[0])
    return {"nodes": nodes, "names": names, "duplicates": duplicates,
            "order": sorted(nodes),
            "batches": batches, "latestBatch": max(dated) if dated else None,
            "aiLevel1": ai, "errors": errors}


def load_kpl_themes(db: Any) -> dict:
    """KPL 题材名录与成分原料。

    返回 {"themes": {themeId: {name, codes}}, "byName": {归一名: [themeId…]},
    "refreshedAt": 成分最近刷新日期（theme_stock_mappings.updatedAt 最大值的
    日期部分，datetime/字符串双兼容）, "errors": {集合: 异常类型名}}。
    """
    errors: dict[str, str] = {}
    themes: dict[str, dict] = {}
    for d in _read(db, COLLECTION_THEMES, errors, {"id": 1, "name": 1}):
        raw_id = d.get("id")
        tid = str(raw_id if raw_id is not None else d.get("_id") or "").strip()
        name = str(d.get("name") or "").strip()
        if tid and name:
            themes[tid] = {"name": name, "codes": set()}
    refreshed: list[str] = []
    for d in _read(db, COLLECTION_THEME_MAPPINGS, errors,
                   {"themeId": 1, "stockCode": 1, "updatedAt": 1}):
        tid = str(d.get("themeId") or "").strip()
        if tid in themes:
            code = code6(d.get("stockCode"))
            if code:
                themes[tid]["codes"].add(code)
        ds = _date_str(d.get("updatedAt"))
        if ds:
            refreshed.append(ds)
    by_name: dict[str, list[str]] = {}
    for tid in sorted(themes):
        by_name.setdefault(normalize_name(themes[tid]["name"]), []).append(tid)
    return {"themes": themes, "byName": by_name,
            "refreshedAt": max(refreshed) if refreshed else None, "errors": errors}


def load_daban_groups(db: Any, days: int = 60, up_to: str | None = None) -> SourceList:
    """涨停打标分组日档原料：[{"date", "groups": {组名: set(code6)}}]。

    只取 final 档，按日期升序取尾部 days 档；up_to 截断未来档。
    """
    errors: dict[str, str] = {}
    rows: list[dict] = []
    for d in _read(db, COLLECTION_ACTION, errors,
                   {"tradingDate": 1, "updateKind": 1,
                    "fields.name": 1, "fields.stocks.code": 1}):
        if not _is_final(d):
            continue
        day = _action_date(d)
        if not day or (up_to and day > up_to):
            continue
        groups: dict[str, set[str]] = {}
        for field in d.get("fields") or []:
            if not isinstance(field, dict):
                continue
            name = str(field.get("name") or "").strip()
            if not name:
                continue
            members = groups.setdefault(name, set())
            for stock in field.get("stocks") or []:
                code = code6(stock.get("code")) if isinstance(stock, dict) else ""
                if code:
                    members.add(code)
        rows.append({"date": day, "groups": groups})
    rows.sort(key=lambda r: r["date"])
    return SourceList(rows[-days:] if days else rows, errors)


def load_tag_groups(db: Any, days: int = 60, up_to: str | None = None) -> SourceList:
    """涨停池标签日档原料：[{"date", "tags": {标签: set(code6)}}]。

    三处标签源：items[].zt_reason、fc_items[].plate、rt_items[].quotas；
    标签按 顿号/逗号/斜杠 拆分并去尾部计数括号，空标签不入。
    """
    errors: dict[str, str] = {}
    rows: list[dict] = []
    for d in _read(db, COLLECTION_DABAN_POOL, errors,
                   {"items.stock_id": 1, "items.zt_reason": 1,
                    "fc_items.stock_id": 1, "fc_items.plate": 1,
                    "rt_items.stock_id": 1, "rt_items.quotas": 1}):
        day = str(d.get("_id") or d.get("tradingDate") or "").strip()
        if not day or (up_to and day > up_to):
            continue
        tags: dict[str, set[str]] = {}
        for item in d.get("items") or []:
            label = item.get("zt_reason") if isinstance(item, dict) else None
            _add_stock_tags(tags, item, label)
        for item in d.get("fc_items") or []:
            label = item.get("plate") if isinstance(item, dict) else None
            _add_stock_tags(tags, item, label)
        for item in d.get("rt_items") or []:
            quotas = item.get("quotas") if isinstance(item, dict) else None
            for quota in quotas or []:
                _add_stock_tags(tags, item, quota)
        rows.append({"date": day, "tags": tags})
    rows.sort(key=lambda r: r["date"])
    return SourceList(rows[-days:] if days else rows, errors)


def _is_midday(d: dict) -> bool:
    """涨停打标日档的 midday 识别（与 _is_final 同形）。"""
    if d.get("updateKind") == "midday":
        return True
    return str(d.get("_id") or "").endswith(":midday")


def load_action_fields_fallback(db: Any, date: str) -> list[dict]:
    """单日打标 fields 原料：final 优先，缺 final 回落 midday（股票档原字段透传）。

    供读口侧的当日分组归属（当日打标事实以最终档为准，午间档只是兜底）；
    只读不归一；两档皆缺返回空表。
    """
    errors: dict[str, str] = {}
    midday: list[dict] | None = None
    for d in _read(db, COLLECTION_ACTION, errors,
                   {"tradingDate": 1, "updateKind": 1, "fields": 1}):
        day = _action_date(d)
        if day != date:
            continue
        fields = [f for f in d.get("fields") or [] if isinstance(f, dict)]
        if _is_final(d):
            return fields
        if midday is None and _is_midday(d):
            midday = fields
    return midday or []


def load_action_fields(db: Any, dates: set[str] | None = None) -> dict[str, list[dict]]:
    """涨停打标日档 fields 原料（final 档，股票档原字段透传）：{date: [field]}。

    供 master 读数链的行集选定与龙头候选富集（name/time/num 原样保留）；
    只读不归一；dates 给定时只取这些交易日，None=全史。
    """
    errors: dict[str, str] = {}
    out: dict[str, list[dict]] = {}
    for d in _read(db, COLLECTION_ACTION, errors,
                   {"tradingDate": 1, "updateKind": 1, "fields": 1}):
        if not _is_final(d):
            continue
        day = _action_date(d)
        if not day or (dates is not None and day not in dates):
            continue
        out[day] = [f for f in d.get("fields") or [] if isinstance(f, dict)]
    return out


def trading_dates(db: Any, start: str | None = None, end: str | None = None) -> SourceList:
    """交易日轴（纯库读）：涨停打标 final 档 tradingDate 去重升序，
    可按 start/end 截断窗口。"""
    errors: dict[str, str] = {}
    dates: set[str] = set()
    for d in _read(db, COLLECTION_ACTION, errors, {"tradingDate": 1, "updateKind": 1}):
        if not _is_final(d):
            continue
        day = _action_date(d)
        if not day:
            continue
        if start and day < start:
            continue
        if end and day > end:
            continue
        dates.add(day)
    return SourceList(sorted(dates), errors)


def load_name_universe(db: Any, since: str, days: int = 60,
                        up_to: str | None = None) -> dict:
    """七个板块名体系的名字全集（提案与未解析名单的原料）。

    返回 {"names": {归一名: {"raw", "systems", "dates"}}, "errors": {集合: 异常类型名或降级原因}}。
    systems 计数口径：close_node / label_group 每个 (交易日, 名) 计 1；
    auction_leader / theme_leader 每条 sector 文档计 1；tree / kpl_theme /
    coarse_root 无日期各计 1（coarse_root 取 jiuyan_board.board_index 值域）。
    dated 体系只统计 since 之后、不晚于 up_to、最近 days 个交易日内出现的名字；
    无日期体系 dates 为空列表。afterUpTo 标记只出现在 up_to 之后的名字（有日期的
    出现全在快照日之后，不属于该日的名字面）。raw 取该归一名最常见的原始写法（同票数取字典序最小）。
    """
    errors: dict[str, str] = {}
    raw_counts: dict[str, Counter] = defaultdict(Counter)
    events: list[tuple[str, str, str]] = []   # (体系, 归一名, 日期；无日期体系日期为空串)
    dedup: set[tuple[str, str, str]] = set()  # (交易日, 名) 去重体系
    after: set[str] = set()                   # 只在 up_to 之后出现的名字
    seen_tree: set[str] = set()               # 产业树已收录的归一名

    def _bind(system: str, raw: Any, day: str = "", once_per_day: bool = False) -> None:
        raw_str = str(raw or "").strip()
        if not raw_str:
            return
        norm = normalize_name(raw_str)
        if not norm:
            return
        if up_to and day and day > up_to:
            after.add(norm)
            return
        raw_counts[norm][raw_str] += 1
        if once_per_day and day:
            dedup.add((system, norm, day))
        else:
            events.append((system, norm, day))

    for d in _read(db, COLLECTION_SECTOR_NODES, errors,
                   {"tradingDate": 1, "rows.board": 1, "aggExtraRows.board": 1}):
        day = str(d.get("tradingDate") or "").strip()
        if not day or (since and day < since):
            continue
        boards = {str((r or {}).get("board") or "").strip() for r in (d.get("rows") or [])}
        boards |= {str((r or {}).get("board") or "").strip()
                   for r in (d.get("aggExtraRows") or [])}
        boards.discard("")
        for board in sorted(boards):
            _bind("close_node", board, day, once_per_day=True)
    for d in _read(db, COLLECTION_AUCTION_LABELS, errors,
                   {"docKind": 1, "board": 1, "tradingDate": 1}):
        if d.get("docKind") != "sector":
            continue
        day = str(d.get("tradingDate") or "").strip()
        if since and day and day < since:
            continue
        _bind("auction_leader", d.get("board"), day)
    for d in _read(db, COLLECTION_TREE, errors, {"name": 1}):
        tree_name = normalize_name(d.get("name"))
        if not tree_name or tree_name in seen_tree:
            continue   # 同名节点在名字全集里只算一个名字
        seen_tree.add(tree_name)
        _bind("tree", d.get("name"))
    for d in _read(db, COLLECTION_THEMES, errors):
        _bind("kpl_theme", d.get("name"))
    for d in _read(db, COLLECTION_THEME_LEADER_LABELS, errors,
                   {"docKind": 1, "board": 1, "tradingDate": 1}):
        if d.get("docKind") != "sector":
            continue
        day = str(d.get("tradingDate") or "").strip()
        if since and day and day < since:
            continue
        _bind("theme_leader", d.get("board"), day)
    try:
        from backend.services.jev import jiuyan_board
        # 名字全集扫描只读：当日无档不触发懒构建（粗桶名体系按已有快照取）
        index, board_meta = jiuyan_board.board_index(db, allow_lazy=False)
        if isinstance(board_meta, dict) and board_meta.get("reason"):
            # 读失败未抛异常的降级（meta.reason）与抛异常同形上报，不静默当成功空表
            errors["jiuyan_board.board_index"] = str(board_meta["reason"])
    except Exception as exc:  # noqa: BLE001 — 粗桶名缺失降级，不阻断名字全集
        errors["jiuyan_board.board_index"] = type(exc).__name__
        index = {}
    for root_name in sorted({str(v or "").strip() for v in (index or {}).values()}):
        if root_name:
            _bind("coarse_root", root_name)
    for d in _read(db, COLLECTION_ACTION, errors,
                   {"tradingDate": 1, "updateKind": 1, "fields.name": 1}):
        if not _is_final(d):
            continue
        day = _action_date(d)
        if not day or (since and day < since):
            continue
        group_names = {str((f or {}).get("name") or "").strip() for f in (d.get("fields") or [])}
        group_names.discard("")
        for name in sorted(group_names):
            _bind("label_group", name, day, once_per_day=True)

    all_dates = sorted({day for _, _, day in events if day} | {day for _, _, day in dedup if day})
    window: set[str] | None = None
    if days and len(all_dates) > days:
        window = set(all_dates[-days:])
    counts: Counter = Counter()
    for system, norm, day in events:
        if day and window is not None and day not in window:
            continue
        counts[(norm, system)] += 1
    for system, norm, day in dedup:
        if day and window is not None and day not in window:
            continue
        counts[(norm, system)] += 1
    dates_by: dict[str, set[str]] = defaultdict(set)
    for _, norm, day in events:
        if day and (window is None or day in window):
            dates_by[norm].add(day)
    for _, norm, day in dedup:
        if day and (window is None or day in window):
            dates_by[norm].add(day)
    names: dict[str, dict] = {}
    for norm in sorted(raw_counts):
        top = sorted(raw_counts[norm].items(), key=lambda kv: (-kv[1], kv[0]))
        names[norm] = {"raw": top[0][0],
                       "systems": {sys_name: n for (nm, sys_name), n in sorted(counts.items())
                                   if nm == norm},
                       "dates": sorted(dates_by.get(norm) or ()),
                       "afterUpTo": norm in after}
    return {"names": names, "errors": errors}


def load_plate_rows(db: Any, days: int = 24, up_to: str | None = None) -> SourceList:
    """打板页 plate 标签日档原料：[{"date", "plates": {code6: [标签词…]}, "tokens": [标签词…]}]。

    rows 为 code→行 动态 map；标签按 顿号/逗号/斜杠 拆分并去尾部计数括号。plates 只收
    code6 可取的行，tokens 收当档全部标签词。按日期升序取尾部 days 档（days=0 不截断）；
    up_to 截断未来档。
    """
    errors: dict[str, str] = {}
    rows: list[dict] = []
    for d in _read(db, COLLECTION_BIDDING_RAW, errors, {"rows": 1}):
        day = str(d.get("_id") or d.get("tradingDate") or "").strip()
        if not day or (up_to and day > up_to):
            continue
        plates: dict[str, list[str]] = {}
        tokens: list[str] = []
        raw = d.get("rows")
        if isinstance(raw, dict):
            for key, row in raw.items():
                if not isinstance(row, dict):
                    continue
                labels = _split_labels(row.get("plate"))
                tokens.extend(labels)
                code = code6(row.get("stock_id") or key)
                if code and labels:
                    plates[code] = labels
        rows.append({"date": day, "plates": plates, "tokens": tokens})
    rows.sort(key=lambda r: r["date"])
    return SourceList(rows[-days:] if days else rows, errors)


def load_plate_names(db: Any, days: int = 24, up_to: str | None = None) -> dict:
    """KPL 板块标签词（打板页 plate，仅作后续提案来源，不进解析率分母）。

    返回 {"names": {归一名: {"raw", "count"}}, "errors": {集合: 异常类型名}}；
    count = 出现该归一名的日档数（rows 为 code→行 动态 map，须整取后拆顿号）。
    """
    errors: dict[str, str] = {}
    docs: list[tuple[str, dict]] = []
    for d in _read(db, COLLECTION_BIDDING_RAW, errors, {"rows": 1}):
        day = str(d.get("_id") or d.get("tradingDate") or "").strip()
        if not day or (up_to and day > up_to):
            continue
        docs.append((day, d))
    docs.sort(key=lambda x: x[0])
    if days:
        docs = docs[-days:]
    counts: Counter = Counter()
    raw_counts: dict[str, Counter] = defaultdict(Counter)
    for _day, d in docs:
        rows = d.get("rows")
        if not isinstance(rows, dict):
            continue
        per_doc: dict[str, set[str]] = {}
        for row in rows.values():
            label = row.get("plate") if isinstance(row, dict) else None
            for token in _split_labels(label):
                norm = normalize_name(token)
                if norm:
                    per_doc.setdefault(norm, set()).add(token)
        for norm, tokens in per_doc.items():
            counts[norm] += 1
            for token in tokens:
                raw_counts[norm][token] += 1
    names: dict[str, dict] = {}
    for norm, raw_counter in sorted(raw_counts.items()):
        top = sorted(raw_counter.items(), key=lambda kv: (-kv[1], kv[0]))
        names[norm] = {"raw": top[0][0], "count": counts[norm]}
    return {"names": names, "errors": errors}
