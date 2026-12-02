# -*- coding: utf-8 -*-
"""竞价龙头板块映射（2026-11-13 用户裁决二次修订）：取 **jiuyan 打标链 T−1 涨停分组
板块名**（`jiuyan_action {T−1}:final` fields 分组反查）。

病案链：①KPL 推送板块前缀是题材炒作概念（光伏/冰雪产业/羊年），与证据层口径错位；
②首版改韭研产业树全成分反查仍映射不上（产业树节点名/成分覆盖与涨停分组脱节，
2026-11-13 用户裁决作废）。**涨停分组名才是证据层单一口径**：板内解析
（board_snapshot fields name 精确相等）、产业树匹配、热度序列别名桥都消费它。

T−1 而非当日：09:26 晨间当日 final 尚未生成；T−1 涨停分组即昨日资金主战场。
多候选确定性序：①推送概念桥（归一包含/别名关键词，复用 digest 单实现）→
②分组成员数降序（主战场）→③组名升序。无命中/ T−1 final 缺席 → 回退推送概念 +
`boardSource=push_concept` 结构化留痕（fail-visible，不伪造映射）。

KPL 题材库兜底：
不在 T−1 涨停分组且来源线索为空时（机会文章无题材锚的典型），按题材库映射选主题材
作板块归属，`boardSource=kpl_theme`；四级确定性序见 `resolve_kpl_primary`。
映射无该股/题材库读口不可用 → 归属为空 + `kplState` 留痕，仍不伪造映射。
"""
from __future__ import annotations

from typing import Any

from backend.analysis.hotlist import theme_event_digest as digest

SOURCE_JIUYAN = "jiuyan_action_t1"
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


def _push_bridge(push_board: str, cand_name: str) -> bool:
    p = digest.normalize_name(push_board)
    c = digest.normalize_name(cand_name)
    if not p or not c:
        return False
    if p == c or p in c or c in p:
        return True
    return any(digest.normalize_name(k) in c
               for k in digest.board_keywords(push_board))


def resolve_leader_board(ctx: dict, code: str, push_board: str | None,
                         kpl: dict | None = None,
                         kpl_text: str | None = None) -> dict:
    """返回 {board, boardSource, pickedBy, pushBoard, candidates, t1Final[, kpl*]}。

    kpl 给出时：T−1 分组与来源线索均未命中 → 题材库兜底选主题材；
    题材库不可用/无该股映射 → board=None，kplState 留痕归属缺失原因。
    """
    push = str(push_board or "").strip() or None
    names = list((ctx.get("index") or {}).get(str(code)[-6:], []))
    cands = [{"name": n, "n": (ctx.get("groupN") or {}).get(n, 0)} for n in names]
    base = {"pushBoard": push, "candidates": cands,
            "t1Final": bool(ctx.get("t1Final"))}
    if not cands:
        if not push and kpl is not None:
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
        return {**base, "board": push, "boardSource": SOURCE_PUSH,
                "pickedBy": "push_fallback" if ctx.get("t1Final") else "t1_final_missing"}
    if len(cands) == 1:
        pick, by = cands[0], "t1_group"
    else:
        bridge = [c for c in cands if push and _push_bridge(push, c["name"])]
        pool, by = ((bridge, "push_bridge") if bridge else (cands, "group_size"))
        pick = sorted(pool, key=lambda c: (-c["n"], c["name"]))[0]
    return {**base, "board": pick["name"], "boardSource": SOURCE_JIUYAN,
            "pickedBy": by}