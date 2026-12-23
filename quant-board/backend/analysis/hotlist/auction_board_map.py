# -*- coding: utf-8 -*-
"""竞价龙头板块映射（板籍单源）。

板块归属优先级（2026-12-23 用户裁决「板块语义统一=主来源」）：
①主来源线索板块（题材锚）在场直取——线索名与 T−1 涨停分组名归一相等时视为同一
板块（`boardSource=jiuyan_action_t1`，证据层同口径），否则
`boardSource=primary_hint`（板块名=线索锚名；板内解析按分组名精确相等匹配，
异名时该层缺席由题面证据门如实降置信，不烘值）；
②线索缺位 → T−1 涨停分组（`jiuyan_action {T−1}:final` fields 分组反查：单组
直取，多组按分组成员数降序、组名升序；T−1 而非当日：09:26 晨间当日 final
尚未生成，T−1 涨停分组即昨日资金主战场）；
③无线索且不在分组 → KPL 题材库兜底（kpl 给出时按四级确定性序选主题材，
`boardSource=kpl_theme`，序见 `resolve_kpl_primary`）；题材库不可用/无该股映射
→ 归属为空 + `kplState` 留痕；kpl 未给 → 归属为空 + `boardSource=push_concept`
留痕（fail-visible，不伪造映射）。
"""
from __future__ import annotations

from typing import Any

from backend.analysis.hotlist import theme_event_digest as digest

SOURCE_JIUYAN = "jiuyan_action_t1"
SOURCE_PRIMARY_HINT = "primary_hint"
SOURCE_PUSH = "push_concept"
SOURCE_KPL = "kpl_theme"
# KPL 兜底命中层级（kplPickedBy；pickedBy 机制位恒 kpl_theme_fallback）
KPL_PICK_SAME_DAY = "kpl_same_day_label"
KPL_PICK_TEXT = "kpl_text_hit"
KPL_PICK_ACTIVE = "kpl_active"
KPL_PICK_SMALLEST = "kpl_smallest"


def load_board_context(db: Any, prev_date: str | None) -> dict:
    """一次取数全日共用：T−1 涨停分组反查索引 + 组成员数 + final 在场旗标。"""
    doc = (db["jiuyan_action"].find_one({"_id": f"{prev_date}:final"}, {"fields": 1})
           if prev_date else None) or {}
    index: dict[str, list[str]] = {}
    group_n: dict[str, int] = {}
    for f in doc.get("fields") or []:
        name = str(f.get("name") or "")
        if not name:
            continue
        stocks = [s for s in f.get("stocks") or [] if s]
        group_n[name] = len(stocks)
        for s in stocks:
            sc = str(s.get("code") or "")[-6:]
            if sc:
                index.setdefault(sc, []).append(name)
    return {"index": index, "groupN": group_n,
            "t1Final": bool(doc.get("fields")), "prevDate": prev_date}


def build_kpl_context(*, library: Any, t1_names: Any = (), kwords: Any = (),
                      labels: Any = None, news_ok: bool = True) -> dict:
    """KPL 题材库兜底上下文（纯函数组装；library = `load_theme_library` 读口返回值）。

    读口不可用（ok=False）时仍返回带 state 的上下文：resolve 据此落 kplState
    归属缺失原因，不静默退回旧口径。labels = {code: 试盘行 bk_name}（同日主板块
    标签，取首段归一比较）。
    """
    ok = bool(isinstance(library, dict) and library.get("ok"))
    return {"ok": ok,
            "state": "ok" if ok else str((library or {}).get("reason") or "library_missing"),
            "updatedAt": str((library or {}).get("updatedAt") or "") if ok else "",
            "stockThemes": (library or {}).get("stockThemes") or {},
            "members": (library or {}).get("themeMembers") or {},
            "t1Names": {digest.normalize_name(n) for n in (t1_names or ()) if n},
            "kwords": {digest.normalize_name(k) for k in (kwords or ()) if k},
            "labels": {str(c)[-6:]: str(v or "").split("、")[0].strip()
                       for c, v in (labels or {}).items() if v},
            "newsOk": bool(news_ok)}


def resolve_kpl_primary(kpl: dict, code: str, text: str | None = None) -> dict:
    """KPL 题材库主题材四级序（确定性，归一比较，无语义别名）。

    逐级取首个命中，同池成员数升序、名称升序：
    ① 同日 KPL 主板块标签（试盘行 bk_name 首段）∈该股映射题材 → kpl_same_day_label
    ② 题材名（归一）出现在机会文章标题+说明文本 → kpl_text_hit
    ③ 题材名（归一相等）=昨日涨停分组名 或 近 3 日题材新闻标签 → kpl_active
    ④ 其余候选 → kpl_smallest
    映射无该股 → board=None + state=no_mapping。
    """
    c6 = str(code or "")[-6:]
    themes = [str(t).strip() for t in ((kpl or {}).get("stockThemes") or {}).get(c6) or []
              if str(t or "").strip()]
    if not themes:
        return {"board": None, "pickedBy": None, "candidates": [], "themes": [],
                "state": "no_mapping"}
    nrm = digest.normalize_name
    members = (kpl or {}).get("members") or {}
    cand = [{"name": t, "n": int(members.get(t, 0) or 0)} for t in themes]

    def _pick(pool: list[dict]) -> str:
        return sorted(pool, key=lambda c: (c["n"], c["name"]))[0]["name"]

    label = nrm(((kpl or {}).get("labels") or {}).get(c6) or "")
    if label and label in {nrm(t) for t in themes}:
        return {"board": next(t for t in themes if nrm(t) == label),
                "pickedBy": KPL_PICK_SAME_DAY, "candidates": cand,
                "themes": themes, "state": "ok"}
    txt = nrm(str(text or ""))
    if txt:
        hits = [c for c in cand if nrm(c["name"]) and nrm(c["name"]) in txt]
        if hits:
            return {"board": _pick(hits), "pickedBy": KPL_PICK_TEXT,
                    "candidates": cand, "themes": themes, "state": "ok"}
    t1n = (kpl or {}).get("t1Names") or set()
    kws = (kpl or {}).get("kwords") or set()
    hits = [c for c in cand
            if nrm(c["name"]) in t1n or nrm(c["name"]) in kws]
    if hits:
        return {"board": _pick(hits), "pickedBy": KPL_PICK_ACTIVE,
                "candidates": cand, "themes": themes, "state": "ok"}
    return {"board": _pick(cand), "pickedBy": KPL_PICK_SMALLEST,
            "candidates": cand, "themes": themes, "state": "ok"}


def resolve_leader_board(ctx: dict, code: str, push_board: str | None,
                         kpl: dict | None = None,
                         kpl_text: str | None = None) -> dict:
    """返回 {board, boardSource, pickedBy, pushBoard, candidates, t1Final[, kpl*]}。

    板块=主来源线索锚优先（优先级合同见模块 docstring）；pickedBy 机制位：
    primary_hint（线索直取，同名互认时为 t1_group）/ t1_group（单组）/ group_size
    （多组无线索）；KPL 兜底恒 kpl_theme_fallback + kplPickedBy 四级序机制位。
    """
    push = str(push_board or "").strip() or None
    names = list((ctx.get("index") or {}).get(str(code)[-6:], []))
    cands = [{"name": n, "n": (ctx.get("groupN") or {}).get(n, 0)} for n in names]
    base = {"pushBoard": push, "candidates": cands,
            "t1Final": bool(ctx.get("t1Final"))}
    nrm = digest.normalize_name
    if push:
        same = next((c for c in cands if nrm(c["name"]) == nrm(push)), None)
        if same is not None:
            return {**base, "board": same["name"], "boardSource": SOURCE_JIUYAN,
                    "pickedBy": "t1_group"}
        return {**base, "board": push, "boardSource": SOURCE_PRIMARY_HINT,
                "pickedBy": "primary_hint"}
    if not cands:
        if kpl is not None:
            if not kpl.get("ok"):
                return {**base, "board": None, "boardSource": SOURCE_KPL,
                        "pickedBy": "kpl_unresolved", "candidates": [],
                        "kplThemes": [], "kplPickedBy": None,
                        "kplState": str(kpl.get("state") or "library_missing"),
                        "kplUpdatedAt": "", "kplNewsOk": kpl.get("newsOk")}
            r = resolve_kpl_primary(kpl, code, text=kpl_text)
            if r["board"]:
                return {**base, "board": r["board"], "boardSource": SOURCE_KPL,
                        "pickedBy": "kpl_theme_fallback",
                        "kplPickedBy": r["pickedBy"],
                        "candidates": r["candidates"],
                        "kplThemes": r["themes"], "kplState": "ok",
                        "kplUpdatedAt": str(kpl.get("updatedAt") or ""),
                        "kplNewsOk": kpl.get("newsOk")}
            return {**base, "board": None, "boardSource": SOURCE_KPL,
                    "pickedBy": "kpl_unresolved", "candidates": [],
                    "kplThemes": r["themes"], "kplPickedBy": None,
                    "kplState": r["state"],
                    "kplUpdatedAt": str(kpl.get("updatedAt") or ""),
                    "kplNewsOk": kpl.get("newsOk")}
        return {**base, "board": None, "boardSource": SOURCE_PUSH,
                "pickedBy": "push_fallback" if ctx.get("t1Final") else "t1_final_missing"}
    pick = sorted(cands, key=lambda c: (-c["n"], c["name"]))[0]
    return {**base, "board": pick["name"], "boardSource": SOURCE_JIUYAN,
            "pickedBy": "t1_group" if len(cands) == 1 else "group_size"}