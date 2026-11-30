# -*- coding: utf-8 -*-
"""竞价龙头选股源注册表（手动 / 直播 / 机会三源；多源选股预登记 2026-11-30）。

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

import time
from dataclasses import dataclass
from typing import Any, Callable

from backend.analysis.hotlist.auction_opportunity import extract_stock_mentions
from backend.services.kpl_live_archive import load_auction_push

SOURCE_MANUAL = "manual_pick"           # 手动（用户勾选，徽章「手动」）
SOURCE_PUSH = "auction_push"            # 直播（KPL 09:15 竞价看龙头推送，徽章「直播」）
SOURCE_OPPORTUNITY = "preopen_opportunity"  # 机会（盘前机会早知道，徽章「机会」）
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


register(SelectionSource(id=SOURCE_MANUAL, badge="手动", kind="manual",
                         collect=_collect_manual))
register(SelectionSource(id=SOURCE_PUSH, badge="直播", kind="auto",
                         collect=_collect_push))
register(SelectionSource(id=SOURCE_OPPORTUNITY, badge="机会", kind="auto",
                         collect=_collect_opportunity))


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

    直播 = 推送投影 stocks 命中；手动 = picks 命中；机会 = 窗内文章锚点命中。
    仅徽章展示用，不参与人群计算。"""
    want = {str(c)[-6:] for c in codes or []}
    if not want:
        return {}
    hits: dict[str, set[str]] = {c: set() for c in want}
    push = load_auction_push(db, date)
    for s in (push or {}).get("stocks") or []:
        c6 = str((s or {}).get("code") or "")[-6:]
        if c6 in hits:
            hits[c6].add(SOURCE_PUSH)
    for p in load_picks(db, date):
        c6 = str(p.get("code") or "")[-6:]
        if c6 in hits:
            hits[c6].add(SOURCE_MANUAL)
    try:
        rows, _st = _collect_opportunity(db, date, {}, want)
        for r in rows:
            if r["code"] in hits:
                hits[r["code"]].add(SOURCE_OPPORTUNITY)
    except Exception:  # noqa: BLE001 — 芯片展示失败不阻断试盘读口
        pass
    badges = {s.id: s.badge for s in _REGISTRY}
    return {c: [badges.get(sid, sid) for sid in
                (s.id for s in _REGISTRY) if sid in hits[c]]
            for c in want if hits[c]}
