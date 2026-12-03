# -*- coding: utf-8 -*-
"""竞价龙头选股源注册表（手动/直播/机会/明天四源；多源选股预登记 2026-11-30 +
明天炒什么源与 MBL 门禁预登记 2026-12-03）。

新增第 4/5/6 源 = 新增一个 provider 函数 + 一条 ``register(SelectionSource(...))``
登记，注册表之外零改动（人群并集/主来源/前端徽章自动随登记生效）。

源合同：
- ``id`` 全局唯一且与历史档 ``selectionSources`` 取值同语义（不可复用退役 id）；
- ``badge`` = 前端徽章/叙事「入选来源」行文案；``kind``：
  ``"auto"`` = 晨跑自动并入人群；``"manual"`` = 仅用户操作写入（晨跑收尾补投、
  pick 路由即时打标，collect_population 仅在 codes 给出时消费）；
- ``collect(db, date, ctx, codes) -> (rows, state)``：rows =
  ``[{code(6位), name, boardHint, payload, last_amount}]``；state 结构化披露
  源缺席/降级（§3.1 fail-visible，缺席不伪造名单，不抛异常——异常折叠为
  collect_failed 留痕不阻断其余源）。
- 登记序 = 主来源优先级（``primary_source`` 多源同行取登记序最前）。

collect_population：注册源按 code 并集 →
``[{code, name, selectionSources[], hints{id: 线索}, sources{id: 载荷}, last_amount}]``
+ ``states{id: state}``；板籍解析/试盘对比载荷/锚计算归 auction_leader_label.run()。

picks 日档 `hotlist_jev_auction_leader_picks`（手动源人群）：``_id=date``、
``picks=[{code, name, pickedAt}]``；单写者 = pick/unpick 路由（§1.2-1）。
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Callable

from backend.analysis.hotlist.auction_opportunity import extract_stock_mentions
from backend.services.kpl_live_archive import load_auction_push

SOURCE_MANUAL = "manual_pick"           # 手动（用户勾选，徽章「手动」）
SOURCE_PUSH = "auction_push"            # 直播（KPL 09:15 竞价看龙头推送，徽章「直播」）
SOURCE_OPPORTUNITY = "preopen_opportunity"  # 机会（盘前机会早知道，徽章「机会」）
SOURCE_TOMORROW = "tomorrow_topic"      # 明天（KPL 热点话题「明天炒什么」，徽章「明」）
# 历史档源（不再产出新人群；锚桶/前端徽章/叙事桥读取用）
SOURCE_TRIAL_STRENGTH = "auction_trial_strength"
SOURCE_JIUYAN_DRAGON = "jiuyan_dragon_t1"

PICKS_COLLECTION = "hotlist_jev_auction_leader_picks"


@dataclass(frozen=True)
class SelectionSource:
    id: str
    badge: str
    kind: str   # "auto" 晨跑自动并入 | "manual" 仅用户操作写入
    collect: Callable[[Any, str, dict, set | None], tuple[list[dict], dict]]
    # MBL 池门禁：True = 入选股须当日 MBL 竞价池（kpl_mbl_series 帧 ∪ 09:26 冻结档）
    # 入池过才投喂 jev（中途掉池不豁免）；手动源豁免。新源默认 False，开启需用户裁决
    # （AGENTS 红线：每加一道门控须依据或裁决）。
    mbl_gated: bool = False


_REGISTRY: list[SelectionSource] = []


def register(spec: SelectionSource) -> None:
    """登记选股源（重复 id 报错防两源同键污染历史档语义）。"""
    if any(s.id == spec.id for s in _REGISTRY):
        raise ValueError(f"selection source id 重复登记: {spec.id}")
    _REGISTRY.append(spec)


def active_sources() -> list[SelectionSource]:
    """登记源快照（登记序 = 主来源优先级）。"""
    return list(_REGISTRY)


def source_meta() -> dict:
    """前端徽章/筛选元数据：登记源 {id: {badge, kind, order}} + 历史档徽章。"""
    return {"sources": {s.id: {"badge": s.badge, "kind": s.kind, "order": i}
                        for i, s in enumerate(_REGISTRY)},
            "historical": {SOURCE_TRIAL_STRENGTH: {"badge": "试盘强度"},
                           SOURCE_JIUYAN_DRAGON: {"badge": "龙序"}}}


def badge_map() -> dict[str, str]:
    """源 id → 徽章文案（登记源 + 历史档源；叙事入选来源行/前端徽章共用）。"""
    out = {s.id: s.badge for s in _REGISTRY}
    out.update({SOURCE_TRIAL_STRENGTH: "试盘强度", SOURCE_JIUYAN_DRAGON: "龙序"})
    return out


def selection_source_line(selection_sources: list | None) -> str | None:
    """叙事「入选来源」行：当日入选该股的选股源徽章（按 selectionSources 序，
    主来源在首）；空/全未知 → None（行缺席）。纯人群构成数据事实，无判据指引。"""
    badges = badge_map()
    parts = [badges.get(s, str(s)) for s in (selection_sources or []) if s]
    return "入选来源：" + "、".join(parts) if parts else None


# 历史档主来源序（登记源之后；trial > jiuyan 同退役锚桶旧序，锚桶历史口径一致）
_ORDER_HISTORICAL = (SOURCE_TRIAL_STRENGTH, SOURCE_JIUYAN_DRAGON)


def primary_source(selection_sources: list | None) -> str:
    """主来源（互斥优先级 = 登记序，历史档源殿后）。

    空/全未知 → auction_push（vA1 旧档缺 selectionSources 的语义，锚桶历史
    口径不变）。"""
    srcs = [s for s in (selection_sources or []) if s]
    for s in _REGISTRY:
        if s.id in srcs:
            return s.id
    for s in _ORDER_HISTORICAL:
        if s in srcs:
            return s
    return SOURCE_PUSH


# ── 源 provider ──────────────────────────────────────────────────────────

def _collect_manual(db: Any, date: str, ctx: dict,
                    codes: set[str] | None) -> tuple[list[dict], dict]:
    """手动源：picks 日档 × 当日试盘行。

    不在试盘行宇宙的 pick 挡外（notInTrial 计数披露，不伪造行情载荷）；
    boardHint = 试盘行 bk_name（试盘板块，板籍解析与推送概念同桥）。
    """
    picks = load_picks(db, date)
    trial_rows = (ctx or {}).get("trial_rows") or {}
    rows: list[dict] = []
    not_in_trial: list[str] = []
    for p in picks or []:
        c6 = str(p.get("code") or "")[-6:]
        if not c6:
            continue
        tr = trial_rows.get(c6)
        if tr is None:
            not_in_trial.append(c6)
            continue
        rows.append({"code": c6, "name": tr.get("name") or p.get("name"),
                     "boardHint": tr.get("bk_name"),
                     "payload": {"pickedAt": p.get("pickedAt")},
                     "last_amount": tr.get("last_amount")})
    state: dict = {"state": "ok" if rows else ("absent" if picks else "no_picks"),
                   "pickN": len(picks or []), "rowN": len(rows)}
    if not_in_trial:
        state["notInTrial"] = sorted(not_in_trial)
    if not rows and picks:
        state["reason"] = "picks_not_in_trial_rows"
    return rows, state


def _collect_push(db: Any, date: str, ctx: dict,
                  codes: set[str] | None) -> tuple[list[dict], dict]:
    """直播源：kpl_live_daily.auctionPush 投影 stocks（09:15-09:25 窗推送并集）。

    纯库读（晨间补归档归 label run 的 roster_for 单点，保 1 次 HTTP/日预算）；
    缺投影结构化返回不阻断其余源。boardHint = 推送解析板块概念。"""
    push = load_auction_push(db, date)
    if push is None:
        return [], {"state": "absent", "reason": "auction_push_missing"}
    stocks = [s for s in (push.get("stocks") or []) if isinstance(s, dict)]
    rows: list[dict] = []
    for s in stocks:
        c6 = str(s.get("code") or "")[-6:]
        if not c6 or (codes is not None and c6 not in codes):
            continue
        rows.append({"code": c6, "name": s.get("name"),
                     "boardHint": s.get("board"),
                     "payload": {"pct": s.get("pct")}, "last_amount": None})
    ps = push.get("parseState") or {}
    state: dict = {"state": "ok" if rows else "absent",
                   "stockN": len(stocks), "rowN": len(rows),
                   "entryN": ps.get("entryN")}
    if not rows:
        state["reason"] = "no_push_stocks"
    return rows, state


def _collect_opportunity(db: Any, date: str, ctx: dict,
                         codes: set[str] | None) -> tuple[list[dict], dict]:
    """机会源：消费窗 [T−1 15:00, 当日 09:26) 内【盘前机会早知道】文章正文锚点。

    纯库读零外呼（文章由采集槽落库 kpl_article）；同 code 多篇文章命中取
    窗内最新一篇（get_article_window createTime 降序首见优先）；boardHint =
    正文题材锚点名；payload = {title, ctimeHHMM, note, msgId}（叙事机会行原料）。
    """
    from backend.operations.kpl_article_store import (
        article_window_epochs, get_article_window)
    start, end = article_window_epochs(date)
    arts = get_article_window(db, start_epoch=start, end_epoch=end, limit=10)
    merged: dict[str, dict] = {}
    state: dict = {"state": "absent", "articleN": len(arts), "noContentN": 0,
                   "stockAnchorN": 0, "dupSkipped": 0, "noteMissing": 0}
    for art in arts:
        res = extract_stock_mentions(art.get("contentHtml"))
        ps = res.get("parseState") or {}
        state["stockAnchorN"] += int(ps.get("stockAnchorN") or 0)
        state["dupSkipped"] += int(ps.get("dupSkipped") or 0)
        state["noteMissing"] += int(ps.get("noteMissing") or 0)
        if not art.get("contentHtml"):
            state["noContentN"] += 1
        for s in res.get("stocks") or []:
            c6 = str(s.get("code") or "")[-6:]
            if not c6 or c6 in merged or (codes is not None and c6 not in codes):
                continue
            merged[c6] = {
                "code": c6, "name": s.get("name"), "boardHint": s.get("boardHint"),
                "payload": {"title": art.get("title"),
                            "ctimeHHMM": art.get("ctimeHHMM"),
                            "note": s.get("note"), "msgId": art.get("msgId")},
                "last_amount": None}
    rows = list(merged.values())
    if rows:
        state["state"] = "ok"
    else:
        state["reason"] = "no_article_stocks" if arts else "no_articles_in_window"
    state["rowN"] = len(rows)
    return rows, state


def _collect_tomorrow(db: Any, date: str, ctx: dict,
                      codes: set[str] | None) -> tuple[list[dict], dict]:
    """明天源：KPL 热点话题「明天炒什么」事件个股（纯库读零外呼）。

    语料由 kpl 采集槽落库 kpl_topic_events。个股锚三级（2026-12-03 探针 P1/P2 定案，
    预登记 §3/§7）：①题材映射锚——事件详情 ThemeID 非空（新题材事件专有，公告类
    为空）→ theme_stock_mappings 按 themeId 全量映射（App「题材库」页签同口径；
    08:30 每日刷新先于 09:25 run 槽），行级 stockTags 披露子题材；②结构化要点
    summary（Topic/InfoJiYao）；③正文行首名匹配（公告要点 digest 逐行
    「个股名：要点」为正文事实，韭研股名字典 longest-prefix 匹配，歧义名剔除
    披露）。同 code 首见保留（锚序即优先序）。boardHint：题材名（锚①）/
    要点题材名 TName（锚②）/ None（锚③，板籍走 kpl_text）；payload =
    {title, ctimeHHMM, note, tName, eventId, anchorSrc, themeId?, tags?}。
    """
    from backend.operations.kpl_theme_store import COLLECTION_TOPIC
    prev_day = _prev_day_for_window(db, date, ctx)
    days = _day_range(prev_day, date)
    try:
        docs = list(db[COLLECTION_TOPIC].find(
            {"day": {"$in": days}},
            {"day": 1, "eventId": 1, "title": 1, "eventTime": 1, "firstSeenAt": 1,
             "content": 1, "summary": 1, "summaryFetched": 1, "themeID": 1}))
    except Exception as exc:  # noqa: BLE001 — 读失败留痕不阻断其余源
        return [], {"state": f"read_failed:{type(exc).__name__}", "detail": str(exc)[:160]}
    events, ambiguous_n = events_for_trading_day(docs, date, prev_day)
    name_to_code, ambiguous_n_names, names_err = _stock_name_index(db)
    theme_names, themes_err = _theme_names(db)
    merged: dict[str, dict] = {}
    state: dict = {"state": "absent", "eventN": len(events), "summaryMissingN": 0,
                   "noContentN": 0, "themeIdN": 0, "themeAnchorN": 0,
                   "stockAnchorN": 0, "textAnchorN": 0,
                   "ambiguousSkippedN": ambiguous_n,
                   "ambiguousNamesN": ambiguous_n_names}
    sub_read_errors = [e for e in (names_err, themes_err) if e]
    for ev in events:
        theme_id = str(ev.get("themeID") or "")
        if theme_id:
            state["themeIdN"] += 1
            hits, maps_err = _theme_mapping_stocks(db, theme_id, theme_names)
            if maps_err:
                sub_read_errors.append(f"{maps_err}@{theme_id}")
            for hit in hits:
                state["themeAnchorN"] += 1
                c6 = hit["code"]
                if c6 in merged or (codes is not None and c6 not in codes):
                    continue
                merged[c6] = {
                    "code": c6, "name": None, "boardHint": hit.get("tName") or None,
                    "payload": {"title": ev.get("title"),
                                "ctimeHHMM": _event_hhmm(ev),
                                "note": hit.get("note"),
                                "tName": hit.get("tName") or None,
                                "eventId": ev.get("eventId"),
                                "anchorSrc": "theme_mapping",
                                "themeId": theme_id,
                                "tags": hit.get("tags") or []},
                    "last_amount": None}
        if not ev.get("summaryFetched"):
            state["summaryMissingN"] += 1
        for item in (ev.get("summary") or []):
            state["stockAnchorN"] += len(item.get("stocks") or [])
            for c6 in item.get("stocks") or []:
                if c6 in merged or (codes is not None and c6 not in codes):
                    continue
                merged[c6] = {
                    "code": c6, "name": None, "boardHint": item.get("tName") or None,
                    "payload": {"title": ev.get("title"),
                                "ctimeHHMM": _event_hhmm(ev),
                                "note": item.get("title") or None,
                                "tName": item.get("tName") or None,
                                "eventId": ev.get("eventId"),
                                "anchorSrc": "summary"},
                    "last_amount": None}
        content = str(ev.get("content") or "")
        if not content:
            state["noContentN"] += 1
        parsed = extract_topic_text_stocks(content, name_to_code)
        state["textAnchorN"] += len(parsed)
        for hit in parsed:
            c6 = hit["code"]
            if c6 in merged or (codes is not None and c6 not in codes):
                continue
            merged[c6] = {
                "code": c6, "name": hit.get("name"), "boardHint": None,
                "payload": {"title": ev.get("title"),
                            "ctimeHHMM": _event_hhmm(ev),
                            "note": hit.get("note"),
                            "tName": None,
                            "eventId": ev.get("eventId"),
                            "anchorSrc": "content_line"},
                "last_amount": None}
    rows = list(merged.values())
    if rows:
        state["state"] = "ok"
    elif state["summaryMissingN"]:
        state["reason"] = "summary_missing"
    elif not events:
        state["reason"] = "no_topic_events"
    else:
        state["reason"] = "no_topic_stocks"
    state["rowN"] = len(rows)
    if sub_read_errors:
        state["subReadErrors"] = sub_read_errors  # 子读失败留痕：锚缺席可归因
    return rows, state


def _stock_name_index(db: Any) -> tuple[dict[str, str], int, str]:
    """韭研股名字典 → {name: code6}（同名多码的名字剔除，返回歧义名数）。

    仅 type=stock（指数/板块名不进文本锚字典，防单码指数名误报）；
    第三返回值 = 读失败原因（空串=成功，fail-visible 归因披露）。"""
    name_to_codes: dict[str, set[str]] = {}
    try:
        for s in db["stock_names"].find({"type": "stock"}, {"code": 1, "name": 1}):
            c6 = str(s.get("code") or "")[-6:]
            nm = str(s.get("name") or "").strip()
            if c6 and nm:
                name_to_codes.setdefault(nm, set()).add(c6)
    except Exception as exc:  # noqa: BLE001 — 读失败留痕不阻断（锚缺席归因可见）
        return {}, 0, f"stock_names:{type(exc).__name__}"
    index = {nm: next(iter(cs)) for nm, cs in name_to_codes.items() if len(cs) == 1}
    return index, sum(1 for cs in name_to_codes.values() if len(cs) > 1), ""


def _theme_names(db: Any) -> tuple[dict[str, str], str]:
    """themes 集合 {themeId(kpl id): 题材名}；读失败→(空表, 失败原因)留痕不阻断。"""
    out: dict[str, str] = {}
    try:
        for t in db["themes"].find({"id": {"$exists": True}}, {"id": 1, "name": 1}):
            tid = str(t.get("id") or "")
            if tid:
                out[tid] = str(t.get("name") or "")
    except Exception as exc:  # noqa: BLE001 — 读失败留痕不阻断
        return {}, f"themes:{type(exc).__name__}"
    return out, ""


def _theme_mapping_stocks(db: Any, theme_id: str,
                          theme_names: dict[str, str]) -> tuple[list[dict], str]:
    """theme_stock_mappings 按 themeId → 题材映射锚行；读失败→(空表, 失败原因)留痕。

    note=stockReason（逐股关联理由）；tags=stockTags 名列表（子题材，如
    抗量子密码）。"""
    tname = theme_names.get(str(theme_id)) or None
    out: list[dict] = []
    try:
        for m in db["theme_stock_mappings"].find({"themeId": str(theme_id)},
                                                  {"stockCode": 1, "stockReason": 1,
                                                   "stockTags": 1}):
            c6 = str(m.get("stockCode") or "")[-6:]
            if not c6.isdigit():
                continue
            tags = [str(t.get("Name") or "") for t in (m.get("stockTags") or [])
                    if isinstance(t, dict) and t.get("Name")]
            out.append({"code": c6, "note": str(m.get("stockReason") or "")[:120] or None,
                        "tName": tname, "tags": tags})
    except Exception as exc:  # noqa: BLE001 — 读失败留痕不阻断
        return [], f"theme_stock_mappings:{type(exc).__name__}"
    return out, ""


def extract_topic_text_stocks(content: str, name_to_code: dict[str, str],
                              *, note_max: int = 120) -> list[dict]:
    """事件正文行首个股名匹配（纯函数；明天源文本锚单源）。

    正文事实（2026-12-03 探针样本）：公告要点 digest 逐行「个股名：要点」。
    规则：逐非空行剥段首【…】类标签后，取首个标点（冒号/逗号/句号）前的候选段，
    与字典名做 longest-prefix 匹配（候选段以名字开头即命中，最长名优先，防
    短名截胡）；候选段长度须 ≤ 名字长度+2（防机构名/复合短语前缀误报，如
    「中国石油和化学工业联合会」≠ 中国石油）；命中行 note=整行文本（截 120）。
    无字典/无命中 → 空表（缺席披露，不伪造名单）。
    """
    if not content or not name_to_code:
        return []
    by_first: dict[str, list[str]] = {}
    for nm in name_to_code:
        by_first.setdefault(nm[0], []).append(nm)
    for lst in by_first.values():
        lst.sort(key=len, reverse=True)
    out: list[dict] = []
    seen: set[str] = set()
    for line in re.split(r"[\r\n]+", content):
        txt = line.strip()
        while True:
            m = re.match(r"^[【\[][^【\]]{1,30}[】\]]", txt)
            if not m:
                break
            txt = txt[m.end():].lstrip()
        cand = re.split(r"[：:，。；,;）〕\)]", txt, 1)[0].strip()
        if len(cand) < 2:
            continue
        hit = next((nm for nm in by_first.get(cand[0], [])
                    if cand.startswith(nm) and len(cand) <= len(nm) + 2), None)
        if hit is None or name_to_code[hit] in seen:
            continue
        seen.add(name_to_code[hit])
        out.append({"code": name_to_code[hit], "name": hit,
                    "note": txt[:note_max] or None})
    return out


def _prev_day_for_window(db: Any, date: str, ctx: dict) -> str:
    """消费窗起点 = 前一交易日（ctx.prev_dates 优先；缺省库算，再退回历日 T-1）。"""
    pd = (ctx or {}).get("prev_dates") or []
    if pd:
        return str(pd[-1])
    try:
        from backend.analysis.hotlist.jev_driver_ammo import DEFAULT_DATASET_ID
        from backend.operations.theme_leader_baseline import trading_dates_before
        prev = trading_dates_before(db, date, 1, DEFAULT_DATASET_ID)
        if prev:
            return str(prev[-1])
    except Exception:  # noqa: BLE001 — 交易日历不可用退回历日
        pass
    try:
        return (datetime.strptime(date, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
    except ValueError:
        return date


def _day_range(start: str, end: str) -> list[str]:
    """闭区间日期序列（YYYY-MM-DD；解析失败退 [end]）。"""
    try:
        d0 = datetime.strptime(start, "%Y-%m-%d")
        d1 = datetime.strptime(end, "%Y-%m-%d")
    except ValueError:
        return [end]
    if d0 > d1:
        d0 = d1
    return [(d0 + timedelta(days=i)).strftime("%Y-%m-%d")
            for i in range((d1 - d0).days + 1)]


def _event_instant(ev: dict) -> datetime | None:
    """事件发布时刻：eventTime（详情精确时间「YYYY-MM-DD HH:MM:SS」）优先，
    缺则 firstSeenAt（本方采集时刻）兜底；均缺 → None。"""
    for k in ("eventTime", "firstSeenAt"):
        v = str(ev.get(k) or "")
        try:
            return datetime.fromisoformat(v)
        except ValueError:
            continue
    return None


def _event_hhmm(ev: dict) -> str | None:
    dt = _event_instant(ev)
    return dt.strftime("%H:%M") if dt else None


def events_for_trading_day(events: list[dict], date: str, prev_day: str
                           ) -> tuple[list[dict], int]:
    """事件日归属过滤（纯函数，预登记 §2 裁定）：day ∈ [prev_day, date]；
    day==date 的事件仅 eventTime 日期==date 且 <09:26 才消费，时刻不可判的
    day==date 事件跳过；返回 (保留事件, ambiguousSkippedN)。保留事件按
    (day, eventId) 升序（发布序）：跨事件同 code 首见保留的锚序优先级不依赖
    落库 natural order。"""
    out: list[dict] = []
    ambiguous = 0
    for ev in events:
        day = str(ev.get("day") or "")
        if not day or not (prev_day <= day <= date):
            continue
        if day == date:
            dt = _event_instant(ev)
            if dt is None or dt.strftime("%Y-%m-%d") != date \
                    or dt.strftime("%H:%M") >= "09:26":
                ambiguous += 1
                continue
        out.append(ev)
    out.sort(key=lambda e: (str(e.get("day") or ""), str(e.get("eventId") or "")))
    return out, ambiguous


register(SelectionSource(id=SOURCE_MANUAL, badge="手动", kind="manual",
                         collect=_collect_manual))
register(SelectionSource(id=SOURCE_PUSH, badge="直播", kind="auto",
                         collect=_collect_push, mbl_gated=True))
register(SelectionSource(id=SOURCE_OPPORTUNITY, badge="机会", kind="auto",
                         collect=_collect_opportunity, mbl_gated=True))
register(SelectionSource(id=SOURCE_TOMORROW, badge="明", kind="auto",
                         collect=_collect_tomorrow, mbl_gated=True))


def gated_source_ids() -> frozenset[str]:
    """受 MBL 门禁的登记源（门禁实现统一读此，不硬编码源 id）。"""
    return frozenset(s.id for s in _REGISTRY if s.mbl_gated)


# ── 人群并集 ─────────────────────────────────────────────────────────────

def collect_population(db: Any, date: str, *, ctx: dict | None = None,
                       codes: set[str] | None = None) -> tuple[list[dict], dict]:
    """注册源并集人群（登记序遍历；manual 源仅 codes 给出时参与）。

    返回 (rows, states)：rows 按 code 合并——
    ``{code, name, selectionSources[], hints{id: 线索}, sources{id: 载荷},
    last_amount}``，selectionSources 随登记序排列；states = {源id: state}。
    """
    rows_by_code: dict[str, dict] = {}
    states: dict[str, dict] = {}
    for s in _REGISTRY:
        if s.kind == "manual" and codes is None:
            states[s.id] = {"state": "skipped_manual_only"}
            continue
        try:
            src_rows, state = s.collect(db, date, ctx or {}, codes)
        except Exception as exc:  # noqa: BLE001 — 单源失败折叠留痕不阻断其余源
            src_rows, state = [], {
                "state": f"collect_failed:{type(exc).__name__}", "detail": str(exc)[:200]}
        states[s.id] = state
        for r in src_rows or []:
            c6 = str(r.get("code") or "")[-6:]
            if not c6:
                continue
            row = rows_by_code.setdefault(c6, {
                "code": c6, "name": None, "selectionSources": [],
                "hints": {}, "sources": {}, "last_amount": None})
            row["selectionSources"].append(s.id)
            if r.get("name") and not row.get("name"):
                row["name"] = r.get("name")
            if r.get("boardHint"):
                row["hints"][s.id] = r["boardHint"]
            if isinstance(r.get("payload"), dict):
                row["sources"][s.id] = r["payload"]
            if row["last_amount"] is None and r.get("last_amount") is not None:
                row["last_amount"] = r.get("last_amount")
    return list(rows_by_code.values()), states


# ── picks 日档存取（单写者 = pick/unpick 路由） ──────────────────────────

def load_picks(db: Any, date: str) -> list[dict]:
    doc = db[PICKS_COLLECTION].find_one({"_id": str(date)}) or {}
    return [p for p in (doc.get("picks") or []) if isinstance(p, dict)]


def add_picks(db: Any, date: str, rows: list[dict]) -> dict:
    """并入 picks（同 code 首见 pickedAt 不覆盖；幂等）；单写者 = pick 路由。"""
    date = str(date)
    existing = {str(p.get("code")): p for p in load_picks(db, date)}
    added = 0
    for r in rows or []:
        c6 = str(r.get("code") or "")[-6:]
        if not c6 or c6 in existing:
            continue
        existing[c6] = {"code": c6, "name": r.get("name"),
                        "pickedAt": time.strftime("%Y-%m-%dT%H:%M:%S")}
        added += 1
    picks = sorted(existing.values(), key=lambda p: str(p.get("pickedAt") or ""))
    db[PICKS_COLLECTION].update_one(
        {"_id": date},
        {"$set": {"date": date, "picks": picks,
                  "updatedAt": time.strftime("%Y-%m-%dT%H:%M:%S")}},
        upsert=True)
    return {"added": added, "pickN": len(picks)}


def remove_picks(db: Any, date: str, codes: set[str]) -> dict:
    """剔除 picks（已落 label 档不删——打标审计独立于入选名单）。"""
    date = str(date)
    norm = {str(c)[-6:] for c in codes}
    picks = [p for p in load_picks(db, date) if str(p.get("code")) not in norm]
    removed = len(load_picks(db, date)) - len(picks)
    db[PICKS_COLLECTION].update_one(
        {"_id": date},
        {"$set": {"date": date, "picks": picks,
                  "updatedAt": time.strftime("%Y-%m-%dT%H:%M:%S")}},
        upsert=True)
    return {"removed": removed, "pickN": len(picks)}


def source_chips(db: Any, date: str, codes: list[str] | set[str]) -> dict[str, list[str]]:
    """试盘页来源芯片：{code(6位): [badge 徽章文案按登记序]}（纯库读并集）。

    注册表 auto 源逐源 collect 命中（直播/机会/明天）；手动 = picks 命中。
    仅徽章展示用，不参与人群计算。"""
    want = {str(c)[-6:] for c in codes or []}
    if not want:
        return {}
    hits: dict[str, set[str]] = {c: set() for c in want}
    for s in _REGISTRY:
        if s.kind != "auto":
            continue   # 手动源走 picks 直读（collect 需试盘行上下文，芯片不适用）
        try:
            rows, _st = s.collect(db, date, {}, want)
            for r in rows:
                if r["code"] in hits:
                    hits[r["code"]].add(s.id)
        except Exception:  # noqa: BLE001 — 单源芯片失败不阻断其余源展示
            continue
    for p in load_picks(db, date):
        c6 = str(p.get("code") or "")[-6:]
        if c6 in hits:
            hits[c6].add(SOURCE_MANUAL)
    badges = {s.id: s.badge for s in _REGISTRY}
    return {c: [badges.get(sid, sid) for sid in
                (s.id for s in _REGISTRY) if sid in hits[c]]
            for c in want if hits[c]}
