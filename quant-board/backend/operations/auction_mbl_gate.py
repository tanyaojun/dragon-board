# -*- coding: utf-8 -*-
"""MBL 竞价池门禁（明天/直播/机会源投喂前准入；预登记 2026-12-03 用户裁决）。

裁决矩阵：
- 池定义 = 当日 MBL 竞价池「进入过」：kpl_mbl_series 窗内全帧 tabs 并集
  （09:15–09:26 每轮一帧）∪ kpl_morning_bidding_raw 09:26 撮合后冻结档
  （5 页签并集）；中途掉池不豁免，进过即算。
- 受门禁源（auction_selection_sources.gated_source_ids：直播/机会/明天）入选股
  不在池内 → 剔除不投喂（结构化披露 excluded，前端「未入池」可见）；含手动源
  → 降为仅手动保留（droppedSources 披露）；手动源豁免。
- 池不可得（序列档与冻结档均无记录）→ state="unverifiable"：受门禁源整批剔除
  （runner 交调度重试自愈），不伪装通过。

纯库读零外呼；读失败逐源留痕不抛（fail-visible）。
"""
from __future__ import annotations

from typing import Any

from backend.operations.auction_bidding_direct import (
    COLLECTION_MBL_RAW,
    COLLECTION_MBL_SERIES,
)
from backend.operations.auction_selection_sources import (
    SOURCE_MANUAL,
    gated_source_ids,
    primary_source,
)

SERIES_COLLECTION = COLLECTION_MBL_SERIES
FROZEN_COLLECTION = COLLECTION_MBL_RAW


def load_mbl_pool(db: Any, date: str) -> dict:
    """当日 MBL 池读（纯库读）。返回 {codes:{code6:[页签…]}, seriesFrameN, frozen,
    frozenPresent, state, reasons}；state ∈ ok/series_only/frozen_only/unverifiable。

    页签值 = PidType 序号（帧 tabs / 冻结档 tabs 原样）；冻结档 rows 在场但 tabs
    缺失时以页签标签 "raw" 记（仍算入池，成员事实不丢）。frozen_present=True 且
    池空 = 撮合后终值档证实当日无竞价池成员（非不可判，不进 unverifiable）。
    """
    codes: dict[str, list[str]] = {}
    reasons: list[str] = []
    series_frame_n = 0
    try:
        sdoc = db[SERIES_COLLECTION].find_one({"_id": date}, {"frames.tabs": 1})
        for fr in (sdoc or {}).get("frames") or []:
            series_frame_n += 1
            for c, tabs in ((fr or {}).get("tabs") or {}).items():
                c6 = str(c)[-6:]
                if not c6:
                    continue
                cur = codes.setdefault(c6, [])
                for t in tabs or []:
                    ts = str(t)
                    if ts not in cur:
                        cur.append(ts)
    except Exception as exc:  # noqa: BLE001 — 序列档读失败留痕，冻结档仍可用
        reasons.append(f"series_read_failed:{type(exc).__name__}")
    frozen_present = False
    try:
        fdoc = db[FROZEN_COLLECTION].find_one(
            {"_id": date}, {"rows": 1, "tabs": 1})
        frozen_present = fdoc is not None
        if fdoc is not None:
            rows = fdoc.get("rows") or {}
            if rows:
                tabs = fdoc.get("tabs") or {}
                for c in rows:
                    c6 = str(c)[-6:]
                    if not c6:
                        continue
                    cur = codes.setdefault(c6, [])
                    for t in (tabs.get(c) or ["raw"]):
                        ts = str(t)
                        if ts not in cur:
                            cur.append(ts)
    except Exception as exc:  # noqa: BLE001 — 冻结档读失败留痕，序列帧仍可用
        reasons.append(f"frozen_read_failed:{type(exc).__name__}")
    frozen = frozen_present
    if codes:
        if series_frame_n and frozen:
            state = "ok"
        elif frozen:
            state = "frozen_only"
        else:
            state = "series_only"
    elif frozen_present:
        state = "frozen_only"   # 撮合后终值档证实当日无竞价池成员（非不可判）
    elif series_frame_n:
        state = "unverifiable"
        reasons.append("series_frames_without_members")
    else:
        state = "unverifiable"
        if not reasons:
            reasons.append("no_mbl_archive")
    return {"codes": codes, "seriesFrameN": series_frame_n, "frozen": frozen,
            "frozenPresent": frozen_present, "state": state, "reasons": reasons}


def apply_mbl_gate(rows: list[dict], pool: dict,
                   gated_ids: frozenset[str] | None = None) -> tuple[list[dict], list[dict], dict]:
    """人群行过 MBL 池门禁。返回 (kept, excluded, meta)。

    - 池内 → 保留，行写 mblTabs（页签清单，审计/前端用）；
    - 池外且 selectionSources 全为受门禁源 → 剔除进 excluded；
    - 池外但含手动源 → 降为仅手动保留（droppedSources 披露被剔来源，
      selectionSources/primarySource 同步收敛）；
    - pool.state=unverifiable（池空）时受门禁源天然全数进 excluded，
      meta.state 透出 "unverifiable" 供 runner 决定重试自愈。
    """
    gated = gated_ids if gated_ids is not None else gated_source_ids()
    codes = (pool or {}).get("codes") or {}
    kept: list[dict] = []
    excluded: list[dict] = []
    for r in rows or []:
        c6 = str(r.get("code") or "")[-6:]
        srcs = [str(s) for s in (r.get("selectionSources") or []) if s]
        if c6 in codes:
            r["mblTabs"] = list(codes[c6])
            kept.append(r)
            continue
        dropped = [s for s in srcs if s in gated]
        remaining = [s for s in srcs if s not in gated]
        if not remaining:
            excluded.append({"code": c6, "name": r.get("name"),
                             "board": r.get("board"),
                             "selectionSources": srcs})
            continue
        r["selectionSources"] = remaining
        r["droppedSources"] = dropped
        r["primarySource"] = primary_source(remaining)
        kept.append(r)
    meta = {"state": str((pool or {}).get("state") or "unverifiable"),
            "poolN": len(codes),
            "seriesFrameN": (pool or {}).get("seriesFrameN") or 0,
            "frozen": bool((pool or {}).get("frozen")),
            "reasons": (pool or {}).get("reasons") or [],
            "keptN": len(kept), "excludedN": len(excluded),
            "excluded": excluded,
            "exemptSource": SOURCE_MANUAL}
    return kept, excluded, meta
