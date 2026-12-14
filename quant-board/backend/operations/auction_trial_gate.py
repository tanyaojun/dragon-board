# -*- coding: utf-8 -*-
"""投喂闸（试盘池门禁 + 一字板闸；均先于冻结与 jev 投喂执行）。

试盘池门禁（明天/直播/机会源投喂前准入；2026-12-04 用户裁决，覆盖 12-03
初版「MBL 竞价池」口径）。

裁决矩阵：
- 池定义 = 当日试盘池「进入过」：kpl_auction_trial_frozen 试盘冻结档派生行
  ∪ 竞价序列在库观测派生行（derive_trial_rows_from_series 纯库读，冻结档
  未落库时覆盖 09:25 run 时点）；两源成员并集，进过即算。
- 受门禁源（auction_selection_sources.gated_source_ids：直播/机会/明天/首板）入选股
  不在池内 → 剔除不投喂（结构化披露 excluded）；含手动源 → 降为仅手动保留
  （droppedSources 披露）；手动源豁免。
- 池不可得（冻结档缺席且序列观测为空）→ state="unverifiable"：受门禁源整批
  剔除（runner 交调度重试自愈），不伪装通过。

纯库读零外呼；读失败逐源留痕不抛（fail-visible）。

一字板闸：竞价涨幅 == 开盘涨幅（集合竞价结束即封死，无买入机会）→ 剔除不投喂；
判定收口在公告函数 is_auction_open_lock（阈值/容差为命名常量，调用点禁止内联
硬编码）；含手动源的行豁免（用户自主提名单不受行情形态闸约束，manualExemptN
计数披露）；涨幅缺席不可判保留。
"""
from __future__ import annotations

import math

from typing import Any

from backend.operations.auction_selection_sources import (
    SOURCE_MANUAL,
    gated_source_ids,
    primary_source,
)

FROZEN_COLLECTION = "kpl_auction_trial_frozen"

# ── 一字板闸 ───────────────────────────────────────────────

# 竞价/开盘涨幅相等的判定容差：仅吸收浮点表示差。最小变动价位 0.01 元折算的涨幅
# 步长对任意正常股价 ≥ ~6.7e-6，远大于该容差——容差内相等即 09:15→09:25 撮合价未移动。
OPEN_LOCK_EQUAL_TOL = 1e-6


def is_auction_open_lock(jj_pct: Any, open_pct: Any) -> bool:
    """一字板判定（公告函数；调用点禁止内联硬编码阈值）：竞价涨幅（09:15 集合竞价
    撮合，pct0915）== 开盘涨幅（09:25 撮合终值，pct0925）→ 集合竞价结束即封死，
    无买入机会。任一涨幅缺席/非数值 → False：不可判不剔（缺席由 unjudgedN 披露），
    不得把缺数当成相等。"""
    try:
        a = float(jj_pct)
        b = float(open_pct)
    except (TypeError, ValueError):
        return False
    if not (math.isfinite(a) and math.isfinite(b)):
        return False
    return abs(a - b) <= OPEN_LOCK_EQUAL_TOL


def apply_open_lock_gate(rows: list[dict],
                         trial_rows: dict | None) -> tuple[list[dict], list[dict], dict]:
    """一字板闸：按试盘行 pct0915/pct0925 判 is_auction_open_lock，一字板股剔除
    不投喂（逐股结构化披露 excluded）；含手动源的行豁免（用户自主提名单不受
    行情形态闸约束，manualExemptN 计数披露）。涨幅缺席或试盘
    行缺席 → 不可判保留（unjudgedN 计数披露）。返回 (kept, excluded, meta)；
    meta = {state, excludedN, excluded[{code, name, jjPct, openPct}], unjudgedN,
    manualExemptN, keptN}，state ∈ ok / trial_rows_absent。纯库读零外呼。"""
    kept: list[dict] = []
    excluded: list[dict] = []
    unjudged = 0
    manual_exempt = 0
    trial = trial_rows or {}
    for r in rows or []:
        if SOURCE_MANUAL in (r.get("selectionSources") or []):
            manual_exempt += 1
            kept.append(r)
            continue
        trow = trial.get(str(r.get("code") or "")[-6:])
        jj = (trow or {}).get("pct0915")
        op = (trow or {}).get("pct0925")
        if jj is None or op is None:
            unjudged += 1
            kept.append(r)
            continue
        if is_auction_open_lock(jj, op):
            excluded.append({"code": str(r.get("code") or "")[-6:],
                             "name": r.get("name"),
                             "jjPct": jj, "openPct": op})
            continue
        kept.append(r)
    meta = {"state": "ok" if trial else "trial_rows_absent",
            "excludedN": len(excluded), "excluded": excluded,
            "unjudgedN": unjudged, "manualExemptN": manual_exempt,
            "keptN": len(kept)}
    return kept, excluded, meta


def load_trial_pool(db: Any, date: str, *, derived_rows: dict | None = None) -> dict:
    """当日试盘池读（纯库读）。返回 {codes:set(code6), frozenPresent, derivedRowN,
    state, reasons}；state ∈ ok/frozen_only/derived_only/unverifiable。

    derived_rows = 调用方已算派生产物（同轮免二次全量派生，如晨跑 run 的
    trial_rows 阶段）；缺省现派生。冻结档 rows 在场但为空 = 派生档证实当日无
    试盘池成员（非不可判，不进 unverifiable）。"""
    codes: set[str] = set()
    reasons: list[str] = []
    frozen_present = False
    try:
        fdoc = db[FROZEN_COLLECTION].find_one({"_id": date}, {"rows": 1})
        frozen_present = fdoc is not None
        if fdoc is not None:
            for c in (fdoc.get("rows") or {}):
                c6 = str(c)[-6:]
                if c6.isdigit():
                    codes.add(c6)
    except Exception as exc:  # noqa: BLE001 — 冻结档读失败留痕，序列观测仍可用
        reasons.append(f"frozen_read_failed:{type(exc).__name__}")
    derived_row_n = 0
    if derived_rows is not None:
        derived_row_n = len(derived_rows or {})
        codes.update(str(c)[-6:] for c in (derived_rows or {})
                     if str(c)[-6:].isdigit())
    else:
        try:
            from backend.operations.auction_trial_derive import (
                derive_trial_rows_from_series,
            )
            derived, dstate = derive_trial_rows_from_series(db, date)
            derived_row_n = len(derived or {})
            codes.update(str(c)[-6:] for c in (derived or {})
                         if str(c)[-6:].isdigit())
            if not derived and dstate.get("reason"):
                reasons.append(f"derived:{dstate['reason']}")
        except Exception as exc:  # noqa: BLE001 — 序列观测读失败留痕，冻结档仍可用
            reasons.append(f"derived_read_failed:{type(exc).__name__}")
    if codes:
        state = "ok" if (frozen_present and derived_row_n) else (
            "frozen_only" if frozen_present else "derived_only")
    elif frozen_present:
        state = "frozen_only"   # 试盘冻结档证实当日无试盘池成员（非不可判）
    elif derived_row_n == 0 and not reasons:
        state = "unverifiable"
        reasons.append("no_trial_pool_archive")
    else:
        state = "unverifiable"
        if not any(r.startswith("derived") or r.startswith("frozen_read")
                   for r in reasons):
            reasons.append("no_trial_pool_archive")
    return {"codes": codes, "frozenPresent": frozen_present,
            "derivedRowN": derived_row_n, "state": state, "reasons": reasons}


def apply_trial_gate(rows: list[dict], pool: dict,
                     gated_ids: frozenset[str] | None = None) -> tuple[list[dict], list[dict], dict]:
    """人群行过试盘池门禁。返回 (kept, excluded, meta)。

    - 池内 → 保留；
    - 池外且 selectionSources 全为受门禁源 → 剔除进 excluded；
    - 池外但含手动源 → 降为仅手动保留（droppedSources 披露被剔来源，
      selectionSources/primarySource 同步收敛）；
    - pool.state=unverifiable（池空）时受门禁源天然全数进 excluded，
      meta.state 透出 "unverifiable" 供 runner 决定重试自愈。
    """
    gated = gated_ids if gated_ids is not None else gated_source_ids()
    codes = (pool or {}).get("codes") or set()
    kept: list[dict] = []
    excluded: list[dict] = []
    for r in rows or []:
        c6 = str(r.get("code") or "")[-6:]
        srcs = [str(s) for s in (r.get("selectionSources") or []) if s]
        if c6 in codes:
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
            "frozenPresent": bool((pool or {}).get("frozenPresent")),
            "derivedRowN": (pool or {}).get("derivedRowN") or 0,
            "reasons": (pool or {}).get("reasons") or [],
            "keptN": len(kept), "excludedN": len(excluded),
            "excluded": excluded,
            "exemptSource": SOURCE_MANUAL}
    return kept, excluded, meta
