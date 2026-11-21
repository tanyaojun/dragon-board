# -*- coding: utf-8 -*-
"""marketRegime 日级终值档（2026-11-21 用户裁决，后续项 6 + 项 1 落点）。

背景：selection 冻结档内 marketRegime 是**盘中时点快照**（随 label run 冻结
携带）；推送源缺席日（auction_push_missing 早退）整链早退 → 温度计当日缺席
（docs 后续项 6 登记的缺口）。本模块落**日级档** `hotlist_jev_market_regime`
（_id=date）为温度计**终值权威**：

- 写路径 A（盘中，单写者=label run）：
  - 正常路径：复用 trial_strength_roster 已算出的 state["marketRegime"] 基础块
    （聚合单源 compute_market_regime，禁第二套），src=label_run；
  - 推送缺席路径：run() 早退前独立派生（derive_trial_rows_from_series 纯库读
    → trial_strength_roster）——推送源缺席不再连带温度计缺席（修复项 6）；
    终值未覆盖（matched 缺席/过程口径）→ state=pending_terminal 披露档，
    **不落伪 0 基础块**（lockShare/占有率在 process 口径下是伪装）。
- 写路径 B（盘后）：outcome 回填（backend/operations/auction_outcome.py）完成后
  set_outcome_block 增量更新 outcome 块（absorbSurvival/t1 溢价分位），不碰基础块。

双份语义（docs 明示，非双源）：selection 冻结档内 marketRegime=盘中时点快照
（冻结时刻语料状态），日档=当日终值（最后一次 label run/独立派生的终值口径
聚合）；两份写入时点不同，读口/UI/jev 消费日档。

单写者=label run（写路径 A）/ outcome 回填（写路径 B）；幂等 upsert（同日
重跑 $set 覆盖，computedAt 审计）；写失败不阻断打标链（fail-visible 留痕，
与既有 advisory 路径同规）。测试零外呼零 jev（红线 7）。
"""
from __future__ import annotations

import time
from typing import Any

COLLECTION = "hotlist_jev_market_regime"


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _upsert(db: Any, doc: dict) -> None:
    db[COLLECTION].replace_one({"_id": doc["_id"]}, doc, upsert=True)


def _sanitize_form_tags(tags: Any) -> Any:
    """formTags 的 None 键（未判行）序列化为 "none"（BSON 不收 None 键）；
    读侧注记同义（docs 明示）。"""
    if isinstance(tags, dict):
        return {("none" if k is None else str(k)): v for k, v in tags.items()}
    return tags


def write_daily_market_regime(db: Any, date: str, *, block: dict | None = None,
                              form_tags: dict | None = None,
                              guard_hits: dict | None = None,
                              caliber: str | None = None,
                              mapped_n: int | None = None,
                              universe_n: int | None = None,
                              roster_state: dict | None = None,
                              src: str = "label_run",
                              standalone: bool = False) -> dict:
    """写路径 A：基础块 upsert（幂等，不碰 outcome 块）。

    standalone=True（独立派生路径，推送缺席日）：derive_trial_rows_from_series →
    gate 口径判定（covered>0 → terminal，与 label run 同判据）→
    trial_strength_roster → 基础块；终值未覆盖 → pending_terminal 披露档
    （不伪装 0）。block=None 且非 standalone（label run 正常路径 roster 缺席）→
    absent 披露档。序列档缺席 → state=absent（缺席是事实，档照落）。
    返回写入摘要供日志/审计。
    """
    doc: dict = {"_id": date, "date": date, "computedAt": _now_iso(),
                 "src": src, "outcome": None, "outcomeUpdatedAt": None}
    prev = db[COLLECTION].find_one({"_id": date})
    if prev is not None:
        # 幂等覆写保留既有 outcome 块（写路径 B 事实不被路径 A 清零，fail-visible）
        doc["outcome"] = prev.get("outcome")
        doc["outcomeUpdatedAt"] = prev.get("outcomeUpdatedAt")
    if standalone:
        rows, dstate = {}, {"state": "absent"}
        try:
            from backend.operations.auction_trial_derive import (
                derive_trial_rows_from_series)
            rows, dstate = derive_trial_rows_from_series(db, date)
        except Exception as exc:  # noqa: BLE001 — 派生失败结构化留痕（fail-visible）
            dstate = {"state": f"derive_failed:{type(exc).__name__}"}
        doc["deriveState"] = dstate
        if not rows:
            doc["state"] = ("absent" if str(dstate.get("state")) == "absent"
                            else "derive_failed")
            doc["note"] = ("序列档缺席，温度计无原料（缺席披露，不伪装）"
                           if doc["state"] == "absent"
                           else "派生失败，温度计缺席（留痕自愈下轮）")
            _upsert(db, doc)
            return {"ok": True, "date": date, "state": doc["state"], "src": src}
        covered = int(dstate.get("open0925N") or 0)
        doc["caliber"] = "terminal" if covered > 0 else "process"
        try:
            from backend.analysis.hotlist.auction_strength import trial_strength_roster
            _, tstate = trial_strength_roster(db, date, rows, caliber=doc["caliber"])
        except Exception as exc:  # noqa: BLE001 — roster 失败留痕（fail-visible）
            doc["state"] = f"roster_failed:{type(exc).__name__}"
            doc["note"] = f"roster 计算失败：{exc}"
            _upsert(db, doc)
            return {"ok": True, "date": date, "state": doc["state"], "src": src}
        if covered <= 0:
            # 终值未覆盖：基础块不落（process 口径 lockShare/占有率=伪装 0），
            # pending_terminal 披露档；下一轮终值到后覆写
            doc["state"] = "pending_terminal"
            doc["note"] = (f"终值未覆盖（open0925N=0，{len(rows)} 只试盘行），"
                           "基础块缺席披露，不伪装 0")
            _upsert(db, doc)
            return {"ok": True, "date": date, "state": doc["state"], "src": src}
        block = tstate.get("marketRegime")
        form_tags = tstate.get("formTags")
        guard_hits = tstate.get("guardHits")
        caliber = doc["caliber"]
        mapped_n = tstate.get("mappedN")
        universe_n = len(rows)
        roster_state = {k: tstate.get(k) for k in
                        ("state", "reason", "terminalUniverseN", "terminalAbsentN")
                        if tstate.get(k) is not None}
    if not block:
        doc["state"] = "absent"
        doc["note"] = "聚合块缺席（空宇宙/空样本），不伪装"
        _upsert(db, doc)
        return {"ok": True, "date": date, "state": doc["state"], "src": src}
    doc.update({"state": "ok", "base": block,
                "formTags": _sanitize_form_tags(form_tags),
                "guardHits": guard_hits, "caliber": caliber,
                "mappedN": mapped_n, "universeN": universe_n,
                "rosterState": roster_state})
    _upsert(db, doc)
    return {"ok": True, "date": date, "state": "ok", "src": src,
            "everSealedN": block.get("everSealedN"),
            "lockShare": block.get("lockShare")}


def set_outcome_block(db: Any, date: str, outcome: dict) -> dict:
    """写路径 B：outcome 块增量更新（盘后回填完成后调用；不碰基础块）。

    outcome=None/缺 → 保持既有 outcome（不清零既有事实，fail-visible）；
    写失败抛出由调用方留痕（本函数不吞）。"""
    doc = db[COLLECTION].find_one({"_id": date})
    if doc is None:
        # 基础块缺席日（如全链缺席）outcome 照落（独立轨道不连带清空，§3.1）
        doc = {"_id": date, "date": date, "state": "absent",
               "note": "基础块缺席，outcome 块独立落库", "computedAt": _now_iso(),
               "src": "outcome_backfill"}
    doc["outcome"] = outcome
    doc["outcomeUpdatedAt"] = _now_iso()
    _upsert(db, doc)
    return {"ok": True, "date": date,
            "hadBase": doc.get("state") == "ok"}


def read_daily_market_regime(db: Any, date: str) -> dict | None:
    """读口：日档终值（缺档返回 None，由读上层披露 absent，不伪装）。"""
    return db[COLLECTION].find_one({"_id": date})
