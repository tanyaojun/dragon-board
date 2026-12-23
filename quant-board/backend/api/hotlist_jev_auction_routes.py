# -*- coding: utf-8 -*-
"""竞价龙头投喂读口 + 手动选股 + 单只重跑（vA2 多源选股，预登记
auction-leader-multi-source-selection-preregistration-20261130）。

合同镜像 /theme-leaders（date | start/end | with_narrative；500 档上限+truncated；
sector doc 合入个股行；缺档行 labelMissing 披露——行源 = labels（多源已打标）
∪ 冻结人群档 ∪ picks（手动源待打标 status=pending），打标停跑不阻断清单，
fail-visible）。sourceMeta = 选股源注册表徽章/排序（前端「来源」列与筛选）。

POST /auction-leaders/pick {date, codes[]}：手动选股入链——code 须在当日试盘
列表（rejected 拒绝零 token）；已有 ok 档跳过（already_labeled）；当日 09:25:40
前 pending（晨跑自动带上）；晨跑忙（run_busy）同样 pending 由重试自愈；
09:25:40 后带预算确认即时打标（1 调用/股 + 缺档板块档全成员重建，预算随响应
披露）。POST /auction-leaders/unpick：剔除名单（已落 label 档不删——审计独立）。
"""
from __future__ import annotations

import math
import os
import time
from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from backend.analysis.hotlist.auction_leader_ammo import (
    absorb_metrics, open_at_limit, seal_shape_mismatch)
from backend.data.repositories import repository_factory

router = APIRouter(prefix="/api/hotlist-jev", tags=["hotlist-jev-auction"])

COLLECTION = "hotlist_jev_auction_leader_labels"
LIVE_COLLECTION = "kpl_live_daily"


def _num_or_none(v: Any) -> float | None:
    """quota 值 → float；不可解析/布尔/非有限 → None（不补 0，fail-visible）。"""
    if v is None or isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def _bid_items_by_date(db: Any, dates: set[str]) -> dict[tuple[str, str], dict]:
    """bid 通道日档（kpl_daban_pool lane=bid）→ {(date, code): item}。

    仅供旧档竞价涨幅修复 join（bidding_pct=09:25 匹配价真竞价值）；读失败/无档
    → 空映射（fail-visible，不阻断读口，不伪装 0）。单写者读口，零网络零模型。
    """
    try:
        from backend.services.kpl_daban_archiver import load_day
    except Exception:      # 模块不可达（极端）：不阻断读口
        return {}
    out: dict[tuple[str, str], dict] = {}
    for date in sorted(d for d in dates if d):
        try:
            payload = load_day(db, date, lane="bid")
        except Exception:
            continue
        if not payload.get("ok"):
            continue
        for it in payload.get("items") or []:
            code = str((it or {}).get("stock_id") or "")[-6:]
            if code and (date, code) not in out:
                out[(date, code)] = it
    return out


def _legacy_evidence_fields(db: Any, date: str, board: Any, cache: dict) -> dict:
    """旧档事件列证据三徽章读口重建（新档已落库直读，不走此路径）。

    单一事实源 build_theme_evidence_block（纯库读、零网络零模型）；按 (date, board)
    缓存。重建失败 → 三字段 None/[]（fail-visible，不阻断读口，不伪造证据）。

    已知近似（评审 M3）：leader_code=None → 板块级口径（lead=分组首成员，同 sector
    doc 口径），非打标时逐股值；深分组且唯一 expound 靠后时 evidenceBoardResolved
    可能 True→False（仅影响事件列徽章门，不影响事件/新闻计数）；industry/kwordTags
    按当前语料窗重算。彻底消除需零 token 回填旧档（登记为迁移态收尾项）。
    """
    key = (str(date), str(board or ""))
    if key in cache:
        return cache[key]
    try:
        from backend.analysis.hotlist import theme_event_digest as digest
        block = digest.build_theme_evidence_block(
            db, board_name=str(board or ""), date=str(date), leader_code=None,
            include_morning=True, include_flash=True, include_article=True)
        ev = {"evidenceIndustry": (block.get("industry") or {}).get("name"),
              "evidenceBoardResolved": bool(block.get("boardResolved")),
              "evidenceKwordTags": list(block.get("kwordTags") or [])}
    except Exception:      # noqa: BLE001 — 重建失败不阻断读口
        ev = {"evidenceIndustry": None, "evidenceBoardResolved": None,
              "evidenceKwordTags": []}
    cache[key] = ev
    return ev


def _row_of(d: dict, sector: dict | None, with_narrative: bool,
            bid_item: dict | None = None, ev_override: dict | None = None) -> dict:
    answers = d.get("answers") or {}
    # 畸形档守卫：modelAnswers 原始值可为 list/非 dict 值，读口提取需 dict 容器且
    # dict 值，否则 AttributeError 整板读 500（读不得硬门禁）。
    model = d.get("modelAnswers")
    model = model if isinstance(model, dict) else {}
    seal = answers.get("auction_leader_seal_today") or {}
    mseal = model.get("auction_leader_seal_today")
    mseal = mseal if isinstance(mseal, dict) else {}
    sec_answers = (sector or {}).get("answers") or {}
    # 板块判定投影：优先读龙头档落库快照（打标时注入的板块判答，与叙事行
    # 同源）；旧档无快照 → 回退读口当下板块档 join（历史行为）。两源不一致属板块档
    # 被重跑的漂移，快照值即模型判答时所见真值。
    _snap = d.get("sectorJudgmentSnapshot")
    _snap = _snap if isinstance(_snap, dict) else {}
    _depth_ans = sec_answers.get("theme_speculation_depth")
    _cont_ans = sec_answers.get("theme_continuation")
    depth_out = _snap.get("depth") or (
        _depth_ans.get("choice") if isinstance(_depth_ans, dict) else d.get("themeSpeculationDepth"))
    cont_out = _snap.get("continuation") or (
        _cont_ans.get("choice") if isinstance(_cont_ans, dict) else d.get("themeContinuation"))
    # 竞价涨幅/实时涨幅（2026-11-14 修复：旧版 auctionPct 误存推送实时 pct）：
    #   新档（含 realtimePct）→ 落库 auctionPct 已是 bid 通道真竞价值，直读；
    #   旧档 → 读口 join bid 通道 bidding_pct 重建竞价涨幅，原 auctionPct 如实
    #   转 realtimePct（不重跑烧 token；bid 无档 → None，前端显 '-'）。
    if "realtimePct" in d:
        auction_pct, realtime_pct = d.get("auctionPct"), d.get("realtimePct")
    else:
        auction_pct = (bid_item or {}).get("bidding_pct")
        realtime_pct = d.get("auctionPct")
    # 两分支统一归一（评审 M2）：bidding_pct/落库值可为空串或非数字串（协议层原样
    # 透传），缺值一律 None（前端排序/显示垫后），不令 "" 被 JS coerce 成 0 参与排序。
    auction_pct = _num_or_none(auction_pct)
    realtime_pct = _num_or_none(realtime_pct)
    # 事件列证据三徽章：新档直读落库；旧档读口重建（ev_override）
    if ev_override is not None:
        ev_industry = ev_override.get("evidenceIndustry")
        ev_resolved = ev_override.get("evidenceBoardResolved")
        ev_tags = ev_override.get("evidenceKwordTags") or []
    else:
        ev_industry = d.get("evidenceIndustry")
        ev_resolved = d.get("evidenceBoardResolved")
        ev_tags = d.get("evidenceKwordTags") or []
    row = {
        "tradingDate": d.get("tradingDate"), "code": d.get("code"),
        "name": d.get("name"), "board": d.get("board"),
        # 板籍口径留痕：boardSource（jiuyan_action_t1/primary_hint/push_concept/
        # kpl_theme）与 boardMapping（pickedBy/kpl 字段）；旧档缺 → None，前端徽章按值判
        "boardSource": d.get("boardSource"),
        "boardMapping": d.get("boardMapping"),
        "auctionPct": auction_pct,
        "realtimePct": realtime_pct,
        "choice": d.get("auctionSealToday"),
        "probabilities": d.get("auctionSealProbabilities"),
        "choiceConfidence": seal.get("confidence"),
        "leaderCatalystHardness": d.get("leaderCatalystHardness"),
        "leaderCatalystHardnessConfidence": (answers.get("leader_catalyst_hardness") or {}).get("confidence"),
        "auctionSeatDurability": d.get("auctionSeatDurability"),
        "auctionSeatDurabilityConfidence": (answers.get("auction_seat_durability") or {}).get("confidence"),
        "auctionProcessShape": d.get("auctionProcessShape"),
        "auctionProcessShapeConfidence": (answers.get("auction_process_shape") or {}).get("confidence"),
        "leaderCarryBase": d.get("leaderCarryBase"),
        "leaderCarryBaseConfidence": (answers.get("leader_carry_base") or {}).get("confidence"),
        "trialSettlementPattern": d.get("trialSettlementPattern"),
        # 偏离依据题已退场：历史档字段照常透传（读不得删）
        "sealDeviationBasis": d.get("sealDeviationBasis"),
        "sealDeviationMismatch": d.get("sealDeviationMismatch"),
        # 档位×形态方向审计：新档直读落库值；无该字段的历史档按档位×形态回算
        "sealShapeMismatch": (d["sealShapeMismatch"] if "sealShapeMismatch" in d
                              else seal_shape_mismatch(d.get("auctionSealToday"),
                                                       d.get("auctionProcessShape"))),
        # 结构锚档（程序直算档位与判档载荷；历史档缺 → None，不改写历史档）
        "structAnchorLevel": d.get("structAnchorLevel"),
        "structAnchorRate": d.get("structAnchorRate"),
        "structAnchorN": d.get("structAnchorN"),
        "structInPool": d.get("structInPool"),
        "structT1Active": d.get("structT1Active"),
        "structFadeKnown": d.get("structFadeKnown"),
        "shapeRule": d.get("shapeRule"),
        "structAnchorState": d.get("structAnchorState"),
        "structFacts": d.get("structFacts"),
        # 封板档位审计四字段（随判答落库；历史档缺 → None）+ 叙事重建留痕
        # （重建链已写在档上，这里只读透传）
        "sealAnchorGap": d.get("sealAnchorGap"),
        "sealAnchorProhibition": d.get("sealAnchorProhibition"),
        "sealMoveSupported": d.get("sealMoveSupported"),
        "shapeRuleMismatch": d.get("shapeRuleMismatch"),
        "rebuiltAt": d.get("rebuiltAt"),
        "rebuildReason": d.get("rebuildReason"),
        # 晨间竞价行留痕（重建链首次改写时落档；历史档缺 → None）
        "bidLineMorning": d.get("bidLineMorning"),
        "themeSpeculationDepth": depth_out,
        "themeContinuation": cont_out,
        "modelChoice": mseal.get("choice"), "modelProbabilities": mseal.get("probabilities"),
        "gate": d.get("gate"), "status": d.get("status"),
        # 撮合终值档就绪（corpusState 同字段审计）：False=当日无竞价涨幅段的降级产出
        "matchedReady": ((d.get("corpusState") or {}).get("matchedReady")
                         if isinstance(d.get("corpusState"), dict) else None),
        "sampleOrigin": d.get("sampleOrigin"), "computedAt": d.get("computedAt"),
        "questionSetVersion": d.get("questionSetVersion"),
        "evidenceMissing": d.get("evidenceMissing"),
        "evidenceMissingReason": d.get("evidenceMissingReason"),
        "evidenceEventTitles": d.get("evidenceEventTitles"),
        "evidenceNewsTitles": d.get("evidenceNewsTitles"),
        # 事件列证据三徽章复刻题材龙头（旧档读口重建，fail-visible）
        "evidenceIndustry": ev_industry,
        "evidenceBoardResolved": ev_resolved,
        "evidenceKwordTags": ev_tags,
        "outcomeSealedToday": d.get("outcomeSealedToday"),
        "outcomeSource": d.get("outcomeSource"), "outcomeCross": d.get("outcomeCross"),
        "corpusState": d.get("corpusState"), "auctionPushState": d.get("auctionPushState"),
        "selectionSources": d.get("selectionSources"),
        "primarySource": d.get("primarySource"),
        "droppedSources": d.get("droppedSources"),
        "sourcePayload": d.get("sourcePayload"),
        "pushBoard": d.get("pushBoard"),
        "opportunityBoard": d.get("opportunityBoard"),
        "topicBoard": d.get("topicBoard"),
        "mblTabs": d.get("mblTabs"),
        "trialStrength": d.get("trialStrength"),
        "lhbState": d.get("lhbState"), "sectorJudgmentState": d.get("sectorJudgmentState"),
        "model": d.get("model"), "usage": d.get("usage"), "latencyMs": d.get("latencyMs"),
        "errorCode": d.get("errorCode"), "errorDetail": d.get("errorDetail"),
        "labelMissing": False,
    }
    if with_narrative:
        row["narrative"] = d.get("narrative")
        # 晨间叙事原文与 narrative 同口径透传（模型判答时所见；历史档缺 → None）
        row["narrativeMorning"] = d.get("narrativeMorning")
        row["questionsRaw"] = d.get("questionsRaw")
        row["responseRaw"] = d.get("responseRaw")
    return row


def _apply_absorb(row: dict, trial_row: dict | None) -> None:
    """行内承接/开盘位/同板块跟风读数（逐行写回）：新规则判档档直读落库判档
    载荷 structFacts（absorbOnRead=False）；旧档按当日试盘行现算承接读数与开盘位
    （absorbOnRead=True；同板块跟风与封顶标记旧档不可判，None）；无试盘行全 None。
    读口不改写历史档。"""
    facts = row.get("structFacts")
    facts = facts if isinstance(facts, dict) else {}
    ts = row.get("trialStrength")
    ts = ts if isinstance(ts, dict) else {}
    on_read = False
    if "absorbThin" in facts:
        m = {k: facts.get(k) for k in (
            "openAtLimit", "openAtLimitSrc", "consumePct", "residualQueue",
            "residualFloatPct", "queueStale", "queueRebuildX", "absorbThin",
            "breakRiskLevel", "caps", "sectorDemoted")}
        m["sectorFollowN"] = (facts.get("sectorFollowN")
                              if facts.get("sectorFollowN") is not None else ts.get("followN"))
        m["sectorFollowState"] = (facts.get("sectorFollowState")
                                  if facts.get("sectorFollowState") is not None
                                  else ts.get("followState"))
    elif isinstance(trial_row, dict):
        am = absorb_metrics(trial_row)
        oal, src = open_at_limit(row.get("code"), trial_row.get("p0925"),
                                 row.get("auctionPct"))
        m = {"openAtLimit": oal, "openAtLimitSrc": src,
             "consumePct": am["consume_pct"], "residualQueue": am["residual_queue"],
             "residualFloatPct": am["residual_float_pct"],
             "queueStale": am["queue_stale"], "queueRebuildX": am["queue_rebuild_x"],
             "absorbThin": am["absorb_thin"], "breakRiskLevel": am["break_risk_level"],
             "caps": None, "sectorDemoted": None,
             "sectorFollowN": None, "sectorFollowState": None}
        on_read = True
    else:
        m = {k: None for k in (
            "openAtLimit", "openAtLimitSrc", "consumePct", "residualQueue",
            "residualFloatPct", "queueStale", "queueRebuildX", "absorbThin",
            "breakRiskLevel", "caps", "sectorDemoted", "sectorFollowN",
            "sectorFollowState")}
    row.update(m)
    row["absorbOnRead"] = on_read


@router.get("/auction-leaders")
def get_auction_leaders(date: str | None = None, start: str | None = None,
                        end: str | None = None, with_narrative: int = 0) -> Any:
    """竞价龙头投喂读口（合同镜像 theme-leaders；行源 = labels ∪ 冻结人群 ∪ picks）。"""
    try:
        db = repository_factory.get_runtime_mongodb_database()
    except Exception as exc:  # noqa: BLE001 — 读库降级结构化（不伪装空）
        return {"ok": False, "degraded": True, "reason": f"mongodb_unavailable: {exc}"}
    col = db[COLLECTION]
    query: dict[str, Any] = {}
    if date:
        query["tradingDate"] = date
    else:
        rng: dict[str, Any] = {}
        if start:
            rng["$gte"] = start
        if end:
            rng["$lte"] = end
        if rng:
            query["tradingDate"] = rng
    cursor = col.find(query).sort([("tradingDate", -1), ("board", 1), ("code", 1)])
    if not query:
        cursor = cursor.limit(500)
    docs = list(cursor)
    truncated = bool(not query) and len(docs) >= 500
    sector_docs = {(str(d.get("tradingDate")), str(d.get("board"))): d
                   for d in docs if d.get("docKind") == "sector"}
    leader_docs = [d for d in docs if d.get("docKind") != "sector"]
    # 旧档竞价涨幅修复：join bid 通道 bidding_pct（评审 N1：仅旧档日期需要 join，
    # 新档直读落库值；避免新档窗口每次 60s 轮询白读整日档）
    bid_map = _bid_items_by_date(
        db, {str(d.get("tradingDate")) for d in leader_docs if "realtimePct" not in d})
    ev_cache: dict = {}
    rows = []
    for d in leader_docs:
        d_date = str(d.get("tradingDate")); d_code = str(d.get("code") or "")[-6:]
        # 旧档事件列证据三徽章读口重建（新档含 evidenceKwordTags 直读，零重建开销）
        ev_override = (None if "evidenceKwordTags" in d
                       else _legacy_evidence_fields(db, d_date, d.get("board"), ev_cache))
        rows.append(_row_of(d, sector_docs.get((d_date, str(d.get("board")))),
                            bool(with_narrative), bid_map.get((d_date, d_code)), ev_override))
    # 日期枚举（2026-11-28 裁决：推送源退出选股——live 归档仅作日期索引，
    # 推送缺档行循环拆除，行源 = labels ∪ trial roster）
    live_q: dict[str, Any] = {"_id": date} if date else {}
    if not date:
        rng2: dict[str, Any] = {}
        if start:
            rng2["$gte"] = start
        if end:
            rng2["$lte"] = end
        if rng2:
            live_q = {"_id": rng2}
    missing = 0
    excluded_n = 0
    roster_truncated = False
    live_index_error = None
    live_docs: list[dict] = []
    try:
        # 投影只取 _id（重文档不进读口）；无参模式 500 帽与 labels 同口径
        live_docs = sorted(db[LIVE_COLLECTION].find(live_q, {"_id": 1}),
                           key=lambda d: str(d.get("_id") or ""), reverse=True)
        if not date and not start and not end:
            roster_truncated = len(live_docs) > 500
            live_docs = live_docs[:500]
    except Exception as exc:  # noqa: BLE001 — 归档读失败不阻断 labels 清单（fail-visible 留痕）
        live_docs = []
        live_index_error = f"{type(exc).__name__}: {exc}"
    # 缺档行日期集 = live 归档日 ∪ labels 日（单 date 模式即该日）；trial 按需补行
    # （vA4：jiuyan 龙序源已退役 2026-11-15，不再补 jiuyan 缺档行）
    dates = ({date} if date else
             {str(ld.get("_id")) for ld in live_docs}
             | {str(r.get("tradingDate")) for r in rows})
    # 结局结算 write-behind（2026-11-30 裁决：与 16:10 自愈槽解耦）：查看本读口时
    # 对可结算日存在待结算档才结算（单源 auction_leader_settle，零 token 零外呼，
    # 当日需过 16:00 池档收全）；失败结构化披露不阻断清单（fail-visible）。
    # 候选日只取本页 labels 行日期（leader 档只存在于 labels 日；live 归档日无档，
    # 不做逐日空扫）
    settle_err = None
    settle_state = None
    try:
        from backend.operations.auction_leader_settle import settle_pending_dates
        settle_state = settle_pending_dates(
            db, {str(r.get("tradingDate")) for r in rows})
        if settle_state.get("error"):
            settle_err = settle_state["error"]
    except Exception as exc:  # noqa: BLE001 — 结算异常不阻断清单
        settle_err = f"{type(exc).__name__}: {exc}"
    seen = {(r["tradingDate"], r["code"]) for r in rows}
    nf: dict[str, Any] = {"labelMissingRows": 0, "pendingRows": 0, "excludedRows": 0}
    pending_n = 0
    # 试盘行同源加载（load_trial_rows 单实现，§7.17 raw 退役，与打标链/试盘读口
    # 同序，禁第二套）：逐行对齐字段（竞价涨幅 pct0915/开盘涨幅 pct0925+分源/
    # 连板 state，与竞价试盘页同名字段同值）
    trial_by_date: dict[str, dict[str, dict]] = {}
    try:
        for d0 in sorted(dates):
            if not d0:
                continue
            trial_rows0, _src_state = load_trial_rows(db, d0)
            trial_by_date[d0] = {str(k)[-6:]: (v or {})
                                 for k, v in (trial_rows0 or {}).items()}
    except Exception as exc:  # noqa: BLE001 — 试盘行读失败不阻断 labels 清单
        trial_by_date = {}
        nf["trialReadError"] = f"{type(exc).__name__}: {exc}"
    # 待打标行补行（多源选股，2026-11-30 裁决；打标停跑不阻断清单 fail-visible）：
    # ① 冻结人群档有行无档 → labelMissing（试盘行同源对齐 + last_amount）
    # ② picks 日档无档无冻结行 → status=pending（手动源待晨跑/即时打标；
    #    09:25:40 前 pending 属正常时序）
    try:
        from backend.operations.auction_leader_label import load_frozen_selection
        from backend.operations.auction_selection_sources import load_picks
        for d0 in sorted(dates):
            if not d0:
                continue
            frozen, _fst = load_frozen_selection(db, d0)
            for fr in ((frozen or {}).get("rows") or []):
                c6 = str(fr.get("code") or "")[-6:]
                if not c6 or (d0, c6) in seen:
                    continue
                seen.add((d0, c6))
                missing += 1
                rows.append({"tradingDate": d0, "code": c6,
                             "name": fr.get("name"), "board": fr.get("board"),
                             "auctionPct": None,
                             "selectionSources": fr.get("selectionSources"),
                             "primarySource": fr.get("primarySource"),
                             "pushBoard": fr.get("pushBoard"),
                             "trialStrength": fr.get("trialStrength"),
                             "labelMissing": True})
            for p in load_picks(db, d0):
                c6 = str(p.get("code") or "")[-6:]
                if not c6 or (d0, c6) in seen:
                    continue
                seen.add((d0, c6))
                pending_n += 1
                rows.append({"tradingDate": d0, "code": c6, "name": p.get("name"),
                             "board": None, "auctionPct": None,
                             "selectionSources": ["manual_pick"],
                             "primarySource": "manual_pick",
                             "status": "pending", "labelMissing": False})
            # ③ MBL 门禁被剔股（2026-12-04 裁决：不打标不进列表）：不出行，仅计数
            # 披露；逐股结构化披露仍在冻结档 selection.trialGate.excluded（审计可见）
            _sel = (frozen or {}).get("selection") or {}
            excluded_n += len((_sel.get("trialGate") or {}).get("excluded") or [])
    except Exception as exc:  # noqa: BLE001 — 补行读失败不阻断 labels 清单
        nf["pendingRowsError"] = f"{type(exc).__name__}: {exc}"
    # 试盘同源字段逐行对齐（labels 行与 roster 行同构；trial 行缺席=None，前端显 '-'）
    # 峰值额列原料（max_amount）与竞价试盘页峰值额同源；jj_amount/end_time 为同源
    # 试盘行字段，随行透出供详情卡原始 JSON
    for r in rows:
        tr0 = (trial_by_date.get(str(r.get("tradingDate") or "")) or {}).get(
            str(r.get("code") or "")[-6:])
        r["pct0915"] = (tr0 or {}).get("pct0915")
        r["pct0925"] = (tr0 or {}).get("pct0925")
        r["open0925Src"] = (tr0 or {}).get("open0925Src")
        r["lbState"] = (tr0 or {}).get("state")
        r["jjAmount"] = (tr0 or {}).get("jj_amount")
        r["maxAmount"] = (tr0 or {}).get("max_amount")
        r["endTime"] = (tr0 or {}).get("end_time")
        _apply_absorb(r, tr0)
    rows.sort(key=lambda r: (str(r.get("tradingDate") or ""), str(r.get("board") or ""),
                             str(r.get("code") or "")), reverse=False)
    rows.sort(key=lambda r: str(r.get("tradingDate") or ""), reverse=True)
    # 盘初确认观测面读侧 join（纯库读零外呼，不改写选股结果——确认结论属
    # 买入确认层首版只披露；缺档=该日未观测不渲染，join 失败留痕不阻断清单，
    # fail-visible）
    open_check_error = None
    try:
        from backend.operations.auction_open_check import read_open_check
        _oc_map: dict[tuple[str, str], dict] = {}
        for d0 in sorted({str(r.get("tradingDate")) for r in rows if r.get("tradingDate")}):
            for c6, oc in read_open_check(db, d0).items():
                _oc_map[(d0, c6)] = oc
        for r in rows:
            oc = _oc_map.get((str(r.get("tradingDate")), str(r.get("code") or "")[-6:]))
            if oc:
                r["openCheck"] = oc
    except Exception as exc:  # noqa: BLE001 — join 失败不阻断 labels 清单
        open_check_error = f"{type(exc).__name__}: {exc}"
    nf["labelMissingRows"] = missing
    nf["pendingRows"] = pending_n
    nf["excludedRows"] = excluded_n  # 被剔股计数（不进列表，逐股明细见 selection 披露）
    if settle_state is not None and (settle_state.get("results")
                                     or settle_state.get("error")):
        nf["settleState"] = {"settledDates": settle_state["settledDates"],
                             "results": settle_state["results"]}
    if settle_err:
        nf["settleError"] = settle_err
    if live_index_error:
        nf["liveIndexError"] = live_index_error
    if open_check_error:
        nf["openCheckError"] = open_check_error
    if roster_truncated:
        nf["rosterTruncated"] = True
    # 人群构成披露：selection 来自冻结档（单写者=label run）；sourceMeta=注册表
    # 徽章/排序（前端「来源」列与筛选）；缺档/读失败=None 不渲染（fail-visible）
    selection_out = None
    try:
        from backend.operations.auction_leader_label import load_frozen_selection
        _d0 = date or max((str(r.get("tradingDate") or "") for r in rows), default="")
        if _d0:
            _fz, _fst = load_frozen_selection(db, _d0)
            if _fz:
                selection_out = {**(_fz.get("selection") or {}),
                                 "selectionFrozen": True,
                                 "frozenAt": _fz.get("frozenAt")}
    except Exception:  # noqa: BLE001 — 披露读失败不阻断清单
        selection_out = None
    try:
        from backend.operations.auction_selection_sources import source_meta
        source_meta_out: Any = source_meta()
    except Exception:  # noqa: BLE001 — 注册表元数据读失败不阻断清单
        source_meta_out = None
    if master_mode():
        # 归口 additive：leaders[].sectorId（档自带优先，旧档名字按当前别名表解析）
        for r in rows:
            _rs = resolver.resolve_sector(str(r.get("board") or ""), db)
            r["sectorId"] = (_rs or {}).get("sectorId")
    if not rows:
        return {"ok": True, "no_data": True, "leaders": [], "sectorCount": len(sector_docs),
                "nodeFilter": nf, "truncated": truncated, "selection": selection_out,
                "sourceMeta": source_meta_out}
    return {"ok": True, "leaders": rows, "sectorCount": len(sector_docs),
            "nodeFilter": nf, "truncated": truncated, "selection": selection_out,
            "sourceMeta": source_meta_out}


class AuctionLeaderRerunPayload(BaseModel):
    date: str
    code: str
    datasetId: str | None = None


@router.post("/auction-leaders/rerun")
def post_auction_leader_rerun(payload: AuctionLeaderRerunPayload) -> dict[str, Any]:
    """单只竞价龙头-日重跑（force 覆盖幂等；computedAt 真重判校验，F6 同款）。

    盘后重跑恢复（2026-11-30 用户裁决，替代 11-28 竞价窗硬限制）：叙事/人群/
    板籍一律取晨间冻结原件复用（runner 层 corpus freeze + 冻结人群档）；窗外
    仅限当日冻结人群 ∪ picks 内 code——人群外 code 盘后重算会拿终值数据重排
    人群（11-27 000158 案），结构化拒绝零 token，竞价窗内仍可补标。
    预算披露：个股档 1 次 jev 调用；所属板块档仅缺档/降级时全成员重建（ok
    板块档不重判不覆写）。
    """
    if not ((os.environ.get("JEV_TYPESAFE_KEY") or "").strip()
            or (os.environ.get("JEV_CF_TOKEN") or "").strip()):
        return {"ok": False, "errorCode": "missing_token",
                "error": "JEV_TYPESAFE_KEY / JEV_CF_TOKEN not configured"}
    date = (payload.date or "").strip()
    code = (payload.code or "").strip()[-6:]
    if not date or not code:
        return {"ok": False, "errorCode": "bad_payload", "error": "date and code required"}
    try:
        db = repository_factory.get_runtime_mongodb_database()
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "degraded": True, "reason": f"mongodb_unavailable: {exc}"}
    try:
        from backend.analysis.hotlist.jev_driver_ammo import DEFAULT_DATASET_ID
        from backend.operations.auction_leader_label import (
            COLLECTION as COL, SAMPLE_ORIGIN_BACKFILL, SAMPLE_ORIGIN_LIVE,
            SELECTION_FREEZE_COLLECTION, _in_auction_window, is_morning_original,
            run)
        col = db[COL]
        in_window = _in_auction_window()
        before = col.find_one({"_id": f"{date}:{code}"})
        before_at = (before or {}).get("computedAt")
        # 冻结人群守卫（替代旧窗硬限制）：窗外非冻结人群/手动名单 code 拒绝
        # （fail-fast 零 token）
        if not in_window:
            frozen = db[SELECTION_FREEZE_COLLECTION].find_one({"_id": date})
            frozen_codes = {str(r.get("code")) for r in ((frozen or {}).get("rows") or [])}
            from backend.operations.auction_selection_sources import load_picks
            pick_codes = {str(p.get("code") or "")[-6:] for p in load_picks(db, date)}
            if code not in frozen_codes and code not in pick_codes:
                return {"ok": False, "errorCode": "code_not_in_frozen_selection",
                        "error": (f"{code} 不在 {date} 晨间冻结人群"
                                  f"（{len(frozen_codes)} 只出榜股）也不在手动选股名单"
                                  "：盘后重算会引入终值数据，仅竞价窗 09:25-09:30 "
                                  "内可补标（或先在试盘页手动选股）")}
        # 样本 origin：已有档保留原值（晨间原件冻结复用=仍属晨间预测，可留 live；
        # 旧档无 origin 键视同 live，base_rate 缺省同款）；盘后重建档（非晨间原件）
        # 与全新盘后补档降 backfill——不入 live 锚人群
        if before is not None:
            origin = before.get("sampleOrigin") or SAMPLE_ORIGIN_LIVE
        else:
            origin = SAMPLE_ORIGIN_LIVE if in_window else SAMPLE_ORIGIN_BACKFILL
        if origin == SAMPLE_ORIGIN_LIVE and not in_window \
                and not is_morning_original(before, date):
            origin = SAMPLE_ORIGIN_BACKFILL
        summary = run(date, confirm_budget=True, force=True, codes={code},
                      dataset_id=payload.datasetId or DEFAULT_DATASET_ID,
                      sample_origin=origin)
        doc = col.find_one({"_id": f"{date}:{code}"})
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "degraded": True, "reason": f"auction_leader_rerun_failed: {exc}"}
    if doc is None:
        return {"ok": False, "errorCode": "not_written",
                "error": f"{date}:{code} 无存档（该 code 不在当日多源选股人群）"}
    if before is not None and doc.get("computedAt") == before_at:
        return {"ok": False, "errorCode": "not_rerun",
                "error": f"{date}:{code} computedAt 未刷新（入口跳过或幂等命中，未真重判）"}
    return {"ok": True,
            "summary": {"labeled": summary.get("leaders"), "okCount": summary.get("okCount"),
                        "degraded": summary.get("degraded"),
                        "tokensUsed": summary.get("tokensUsed"),
                        "busy": bool(summary.get("busy"))},
            "doc": {"tradingDate": doc.get("tradingDate"), "code": doc.get("code"),
                    "name": doc.get("name"), "board": doc.get("board"),
                    "status": doc.get("status"), "sampleOrigin": doc.get("sampleOrigin"),
                    "choice": doc.get("auctionSealToday"), "gate": doc.get("gate"),
                    "model": doc.get("model"), "usage": doc.get("usage"),
                    "latencyMs": doc.get("latencyMs"), "errorCode": doc.get("errorCode"),
                    "errorDetail": doc.get("errorDetail"),
                    "computedAt": doc.get("computedAt")}}


# ══════════ 手动选股（多源选股第 1 源，2026-11-30 用户裁决）══════════
# picks 日档单写者=本路由（§1.2-1）；人群计算/冻结/打标全在 label run（注册表
# manual provider 消费 picks×试盘行）。即时打标与 rerun 共用 run() 运行锁
# （run_busy → pending 交晨跑/重试自愈，零 token 拒绝不折损）。


class AuctionLeaderPickPayload(BaseModel):
    date: str
    codes: list[str]


def _pick_now_hmss() -> str:
    """墙钟时点（本地时区 hh:mm:ss；独立 helper 供测试注入，不污染 time.strftime）。"""
    return time.strftime("%H:%M:%S")


def _pick_today() -> str:
    """今日日期（YYYY-MM-DD；独立 helper 供测试注入）。"""
    return time.strftime("%Y-%m-%d")


@router.get("/auction-leaders/picks")
def get_auction_leader_picks(date: str) -> dict[str, Any]:
    """手动选股名单读口（试盘页勾选态供数）：picks + 来源芯片（手动/直播/机会/明天/首板
    并集徽章，登记序，覆盖试盘宇宙+名单）。date=YYYY-MM-DD 必填（缺档 → 空名单
    不伪装；试盘读失败 → trialReadError 留痕，芯片如实缩水）。"""
    try:
        db = repository_factory.get_runtime_mongodb_database()
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "degraded": True, "reason": f"mongodb_unavailable: {exc}"}
    from backend.operations.auction_selection_sources import load_picks, source_chips
    date = (date or "").strip()
    try:
        picks = load_picks(db, date)
        trial_codes, trial_err = _trial_codes_by_date(db, date)
        chips = source_chips(db, date,
                             list(trial_codes) + [str(p.get("code") or "")[-6:]
                                                  for p in picks])
    except Exception as exc:  # noqa: BLE001 — 名单读失败结构化（不阻断试盘页）
        return {"ok": False, "degraded": True, "reason": f"picks_read_failed: {exc}"}
    return {"ok": True, "date": date, "picks": picks, "sourceChips": chips or {},
            **({"trialReadError": trial_err} if trial_err else {})}


def _trial_codes_by_date(db: Any, date: str) -> tuple[dict[str, dict], str | None]:
    """当日试盘行（load_trial_rows 单实现，纯库读零外呼）：{code6: 行}。"""
    try:
        rows, _state = load_trial_rows(db, date)
        return {str(k)[-6:]: (v or {}) for k, v in (rows or {}).items()}, None
    except Exception as exc:  # noqa: BLE001 — 试盘读失败结构化拒绝（不猜不补）
        return {}, f"{type(exc).__name__}: {exc}"


@router.post("/auction-leaders/pick")
def post_auction_leader_pick(payload: AuctionLeaderPickPayload) -> dict[str, Any]:
    """手动选股入竞价龙头打标链（徽章「手动」）。

    ① code 必须在当日试盘列表（唯一资格：行情载荷可组装；无名单/无币种门），
    不在 → rejected 结构化返回零 token；② 已有当日 ok 个股档 → already_labeled
    跳过；③ 当日 09:25:40 前或晨跑忙（run_busy）→ 只写 picks 返回 pending，
    由晨跑自动带上（硬闸门前选出的硬约束不变）；④ 09:25:40 后且锁空闲 →
    confirm_budget 即时打标（个股 1 调用 + 缺档/降级板块档全成员重建，预算
    随响应披露）。token 缺失时仍写 picks（晨跑照跑），即时打标降级 pending+披露。
    """
    date = (payload.date or "").strip()
    codes = [str(c or "").strip()[-6:] for c in (payload.codes or [])]
    codes = [c for c in codes if c]
    if not date or not codes:
        return {"ok": False, "errorCode": "bad_payload",
                "error": "date and codes[] required"}
    try:
        db = repository_factory.get_runtime_mongodb_database()
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "degraded": True, "reason": f"mongodb_unavailable: {exc}"}
    trial_rows, trial_err = _trial_codes_by_date(db, date)
    in_trial = [c for c in dict.fromkeys(codes) if c in trial_rows]
    rejected = [c for c in dict.fromkeys(codes) if c not in trial_rows]
    if not in_trial:
        return {"ok": False, "errorCode": "rejected",
                "error": ("所选代码均不在当日竞价试盘列表"
                          + (f"（试盘读失败：{trial_err}）" if trial_err else "")),
                "rejected": rejected,
                "pickN": 0}
    names = {c: trial_rows[c].get("name") for c in in_trial}
    from backend.operations.auction_selection_sources import add_picks
    save = add_picks(db, date, [{"code": c, "name": names.get(c)} for c in in_trial])
    out: dict[str, Any] = {"ok": True, "date": date,
                           "picked": in_trial, "rejected": rejected,
                           "pickN": save["pickN"], "addedN": save["added"]}
    col = db[COLLECTION]
    # 幂等：已有 ok 个股档不再重烧
    todo = [c for c in in_trial
            if (col.find_one({"_id": f"{date}:{c}"}) or {}).get("status") != "ok"]
    out["alreadyLabeled"] = sorted(set(in_trial) - set(todo))
    if not todo:
        out["action"] = "already_labeled"
        return out
    gate = "09:25:40"
    # pending 门只对当日生效（历史日补选走即时打标路径——晨跑不会跑历史日，
    # 返回 pending 会永缺档）；历史日/窗外依赖 rerun 同款冻结∪picks 守卫
    if date == _pick_today() and _pick_now_hmss() < gate:
        # 晨跑窗内：写名单即完成（晨跑注册表 manual provider 自动带上）
        out["action"] = "pending"
        out["reason"] = "before_morning_gate"
        return out
    if not ((os.environ.get("JEV_TYPESAFE_KEY") or "").strip()
            or (os.environ.get("JEV_CF_TOKEN") or "").strip()):
        out["action"] = "pending"
        out["reason"] = "token_missing"
        return out
    try:
        from backend.operations.auction_leader_label import run
        summary = run(date, confirm_budget=True, codes=set(todo),
                      dataset_id=_default_dataset())
        if summary.get("busy"):
            out["action"] = "pending"
            out["reason"] = "run_busy"
            return out
        out["action"] = "labeled"
        out["summary"] = {"labeled": summary.get("leaders"),
                          "okCount": summary.get("okCount"),
                          "degraded": summary.get("degraded"),
                          "tokensUsed": summary.get("tokensUsed"),
                          "docErrors": summary.get("docErrors")}
    except Exception as exc:  # noqa: BLE001 — 即时打标失败：名单已落，pending 交重试
        out["action"] = "pending"
        out["reason"] = f"label_failed:{type(exc).__name__}"
        out["error"] = str(exc)[:300]
    return out


def _default_dataset() -> str:
    from backend.analysis.hotlist.jev_driver_ammo import DEFAULT_DATASET_ID
    return DEFAULT_DATASET_ID


class AuctionLeaderUnpickPayload(BaseModel):
    date: str
    codes: list[str]


@router.post("/auction-leaders/unpick")
def post_auction_leader_unpick(payload: AuctionLeaderUnpickPayload) -> dict[str, Any]:
    """剔除手动选股名单（零 token 零打标）：已落 label 档的 code 不删
    （打标审计独立于入选名单），仅从后续人群补投中移除。"""
    date = (payload.date or "").strip()
    codes = [str(c or "").strip()[-6:] for c in (payload.codes or [])]
    codes = [c for c in codes if c]
    if not date or not codes:
        return {"ok": False, "errorCode": "bad_payload",
                "error": "date and codes[] required"}
    try:
        db = repository_factory.get_runtime_mongodb_database()
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "degraded": True, "reason": f"mongodb_unavailable: {exc}"}
    from backend.operations.auction_selection_sources import remove_picks
    res = remove_picks(db, date, set(codes))
    labeled = sorted(c for c in codes
                     if db[COLLECTION].find_one({"_id": f"{date}:{c}"}))
    return {"ok": True, "date": date, **res, "labeledKept": labeled}


# ══════════ 竞价试盘日档读口（2026-11-14 勘察 §6；§7.14 迁链；2026-11-18 §7.17
# auction_trial_raw 整集合退役→官方序列派生单主链，无历史档回退）══════════
# 数据源=本地 MongoDB kpl_bidding_series（collector 单写者推送即落库）派生单主链；
# 昨涨幅=同档 prev_pct 加字段（archiver 单写者 TDX 日线懒取）；历史视图收敛至
# 序列有档日（≤11-16 Wzs 历史对拍数据已 mongodump 归档 data/backups/，红线 4）。
# 本读口**纯读零上游外呼**（红线 9：页面刷新不触发任何外呼）。
# rows 键=6 位代码（KPL param.code），无名称列——名称 join stock_names 全 A 字典、
# board join 韭研产业树一级节点（jiuyan_board 单一事实源，未收录置 None 前端「未分板块」），
# miss 不伪装：None 透出，前端标注。跨日回退只向更早
# 有档日回退并 dateFallback 透出（不冒充当日，天普 11-12 池漏档同级教训）。


def _root_event_buckets(db: Any = None) -> list[str]:
    """事件桶名单（前端当日打标分组过滤用，VOTE_EXCLUDE 单源透出）。

    master 模式改读主数据事件/风格桶实体词表（active 实体标准名 ∪ 指向它们的
    active 别名及原始写法），与各链过滤同一单源。
    """
    try:
        from backend.services.theme.sector_master.mode import master_mode
        if master_mode() and db is not None:
            from backend.services.theme.sector_master import resolver
            return sorted(resolver.event_bucket_names(db))
        from backend.services.jev.jiuyan_industry_root import VOTE_EXCLUDE
        return sorted(VOTE_EXCLUDE)
    except Exception:
        return ["公告", "其他", "新股", "次新", "ST", "B股", "转债", "其他相关",
                "ST板块", "北交所", "摘帽", "摘帽相关", "ST相关"]


# ══════════ jiuyan↔KPL 板块名称桥（2026-11-15 下沉 services/jev/jiuyan_board 单源：
# 本读口 / 竞价强度第三源 / 评估脚本共用；签名/行为不变，消除 analysis→api 耦合）══════════
from backend.services.jev.jiuyan_board import (  # noqa: E402
    _bridge_hist, _bridge_lookup, _bridge_maps, _norm_bk, entity_membership_boards)
from backend.services.theme.sector_master import resolver  # noqa: E402
from backend.services.theme.sector_master.mode import master_mode  # noqa: E402
from backend.operations.auction_trial_derive import (  # noqa: E402
    COLLECTION_SERIES, load_trial_rows)
from backend.services.market.trial_quote_supplement import (  # noqa: E402
    read_realtime_prices)


@router.get("/auction-trial")
def get_auction_trial(date: str | None = None) -> dict[str, Any]:
    """竞价试盘日档读口（纯读）：官方序列派生单主链（§7.17 raw 退役）；
    无 date → 最新有档日（series 日期索引）+ 全部日期索引。"""
    try:
        db = repository_factory.get_runtime_mongodb_database()
    except Exception as exc:
        return {"ok": False, "degraded": True, "reason": f"mongodb_unavailable: {exc}"}
    try:
        # 2026-11-19 逐 tick 文档化：日期索引只取日 meta。判别用 _id 类型
        # （meta _id=日期串、tick _id=ObjectId，review S4：$exists:false 无法走
        # 索引会全集合扫 tick 文档；$type 走 _id 天然索引，同 backfill/migrate 口径）
        dates = sorted(str(d["_id"]) for d in db[COLLECTION_SERIES].find(
            {"_id": {"$type": "string"}}, {"_id": 1}))
    except Exception as exc:
        return {"ok": False, "degraded": True, "reason": f"auction_trial_read_failed: {exc}"}
    target = (date or "").strip() or (dates[-1] if dates else "")
    date_fallback = None
    rows, trial_state = load_trial_rows(db, target)
    target_state = trial_state   # 审计锚定请求日（回退穷尽时不被末日 state 错位）
    served = target
    # 跨日回退只向更早有行日（不冒充当日）；无 date 同样回退（评审 M1：
    # 最新日序列档零可用行不得吞掉可用历史档，§4.0）。
    if not rows:
        for earlier in reversed([d for d in dates if d < target]):
            rows, trial_state = load_trial_rows(db, earlier)
            if rows:
                served = earlier
                date_fallback = {"requested": target, "served": earlier}
                break
    if not rows:
        return {"ok": True, "dates": dates, "doc": None, "degraded": True,
                "reason": f"{target} 无可用试盘行（{target_state.get('reason') or target_state.get('state') or '未采集或非交易日'}）",
                "trialState": target_state}
    try:
        # 板块归属 join（2026-11-14 用户裁决：未入涨停打标分组的试盘股并入韭研板块分组，
        # 不单独成组）：① board = 韭研产业树一级节点名（jiuyan_board 单一事实源，与
        # 上涨/下跌复盘同源）；② 产业树未收录 → **板块名称桥**（2026-11-14 用户指路：
        # jiuyan↔KPL 桥未接是未分组主因之一）：bk_name 归一 → theme_industry_mapping
        # （P4 治理桥）→ sector_industry_mapping（板块节点 V3 桥）→ industry_alias.
        # suggest_for 同引擎实时建议（exact/contains/multi-union，确定性不猜）；
        # ③ 仍无 → 近 60 日打标链涨停分组最近归属兑底（打标链个股身位，事件桶
        # 公告/其他等停用词不入）。④全 miss → board 缺失透出（前端「未分板块」，
        # 不回推 KPL bk_name 原名，2026-11-06 用户裁决）。当日涨停打标分组归属由
        # 前端 jiuyan-action 读口叠加（多组各计一次，本口不重复建设）。
        bridge = _bridge_maps(db)
        # 粗桶对照（2026-11-14 用户裁决实施）：产业树一级节点太细（单日机器人拆 4-5
        # 节点）而打标链分组名粗——board/boardBridge 归一到打标链粗桶口径（
        # jiuyan_industry_root_mapping 对照层，非物理加层：上游周频全量刷新会冲掉
        # 物理结构）；unmapped 节点保留 level-1 原值兑底（不猜）；boardHist/当日打标
        # 分组本身已是粗桶名，不动。board 保留 level-1 原值作审计字段。
        try:
            from backend.services.jev import jiuyan_industry_root
            root_idx = jiuyan_industry_root.root_index(db)
            root_alias = jiuyan_industry_root.root_alias_map(db)
        except Exception:
            root_idx, root_alias = {}, {}
        try:
            from backend.services.jev import jiuyan_board
            _b_idx, b_meta = jiuyan_board.board_index(db)
            # 归属单源沉底（2026-11-21 用户裁决 B）：board/bridge/hist/打标组
            # 统一由 board_attribution 计算（原 inline join 退役，门禁同消费）
            attr = jiuyan_board.board_attribution(db, rows, date=served)
        except Exception:
            _b_idx, b_meta = {}, {"nodes": 0, "codes": 0, "reason": "jiuyan_board_import_failed"}
            attr = {}
        named_rows: dict[str, dict] = {}
        n_name_miss = 0
        n_board_miss = 0
        for code, row in rows.items():
            r = dict(row or {})
            c6 = str(code)[-6:]
            r["name"] = bridge["names"].get(c6)
            if not r["name"]:
                n_name_miss += 1
            a = attr.get(c6) or {}
            r["board"] = a.get("board")   # 已在 board_index 内单点归一到粗桶主名
            if a.get("boardBridge"):
                r["boardBridge"] = a["boardBridge"]
            if a.get("boardHist"):
                r["boardHist"] = a["boardHist"]
            if a.get("labelGroups"):
                r["labelGroups"] = a["labelGroups"]
            if master_mode():
                # 归口 additive：boardsAll=多归属实体全集（主归属首位）；sectorId 供
                # 页面按实体关联（主归属未解析如实 None）；boardDisplay=展示归属
                # 单源（韭研分组名优先，否则链顶实体），页面每股一行一板块用
                r["boardsAll"] = entity_membership_boards(a)
                r["boardDisplay"] = a.get("boardDisplay")
                _rs = resolver.resolve_sector(str(r.get("board") or ""), db)
                r["sectorId"] = (_rs or {}).get("sectorId")
            am = absorb_metrics(row)
            r["consume_pct"] = am["consume_pct"]
            r["residual_queue"] = am["residual_queue"]
            r["residual_float_pct"] = am["residual_float_pct"]
            r["queue_stale"] = am["queue_stale"]
            r["queue_rebuild_x"] = am["queue_rebuild_x"]
            r["break_risk_level"] = am["break_risk_level"]
            named_rows[str(code)] = r
        unmapped_bk: set[str] = set()
        try:   # 事件桶词表单源（review minor-4）：与 _bridge_hist/_root_event_buckets 同用 VOTE_EXCLUDE
            from backend.services.jev.jiuyan_industry_root import VOTE_EXCLUDE as _EXCL
        except Exception:
            _EXCL = {"公告", "其他", "新股", "次新", "ST", "B股", "转债", "其他相关"}
        for r in named_rows.values():
            if not r.get("board") and not r.get("boardBridge") and not r.get("boardHist"):
                n_board_miss += 1
                bk = _norm_bk(r.get("bk_name"))
                if bk and bk not in _EXCL:
                    unmapped_bk.add(bk)   # 事件桶词不是桥候选（治理口径），不入未收录清单
        # 行情补全（2026-11-18 用户裁决）：昨涨幅=落库独立源 join；现价=共享 Redis
        # 实时快照 join（读侧零外呼）；仅补缺位（历史档自有值不覆盖），miss 计数透出
        quote_err = None
        n_prev_miss = n_price_miss = 0
        price_ts = None
        try:
            prev_rows = (db[COLLECTION_SERIES].find_one(
                {"_id": served}, {"prev_pct": 1}) or {}).get("prev_pct") or {}
            prices, price_ts = read_realtime_prices(list(named_rows))
            for c, r in named_rows.items():
                if r.get("pre_percent") is None:
                    pv = (prev_rows.get(c) or {}).get("pct")
                    if pv is not None:
                        r["pre_percent"] = pv
                if r.get("price") is None:
                    pp = (prices.get(c) or {}).get("price")
                    if pp is not None:
                        r["price"] = pp
                if r.get("pre_percent") is None:
                    n_prev_miss += 1
                if r.get("price") is None:
                    n_price_miss += 1
        except Exception as exc:  # noqa: BLE001 — 补全失败不阻断主读口（fail-visible）
            quote_err = f"{type(exc).__name__}: {exc}"
        # MBL 页签成员资格（对齐 App 多页签勾选过滤）：跨帧并集=该股曾被哪些
        # 页签跟踪；历史帧无 tabs 字段→缺席（不伪装在池），读取异常结构化留痕。
        mbl_tabs: dict[str, set] = {}
        mbl_tabs_err: str | None = None
        try:
            from backend.operations.auction_bidding_direct import COLLECTION_MBL_SERIES
            mdoc = db[COLLECTION_MBL_SERIES].find_one({"_id": served}) or {}
            for fr in (mdoc.get("frames") or []):
                for c6, tids in (fr.get("tabs") or {}).items():
                    mbl_tabs.setdefault(str(c6)[-6:], set()).update(tids or [])
        except Exception as exc:
            mbl_tabs_err = f"{type(exc).__name__}: {exc}"
            mbl_tabs = {}
        for c, r in named_rows.items():
            tids = mbl_tabs.get(str(c)[-6:])
            if tids:
                r["mblTabs"] = sorted(tids)
        mbl_tab_counts: dict[int, int] = {}
        for tids in mbl_tabs.values():
            for t in tids:
                mbl_tab_counts[t] = mbl_tab_counts.get(t, 0) + 1
        # 档元数据：序列 updated_at 作档龄（单主链，无历史 envelope）
        sdoc = db[COLLECTION_SERIES].find_one({"_id": served}, {"ticks": 0}) or {}
        doc = {"tradingDate": served, "source": "kpl_bidding_series_derived",
               "state": "ok", "savedAt": sdoc.get("updated_at"),
               "nRows": len(rows)}
        doc["rows"] = named_rows
        doc["mblTabCounts"] = mbl_tab_counts
        if mbl_tabs_err:
            doc["mblTabsError"] = mbl_tabs_err
        result: dict[str, Any] = {"ok": True, "dates": dates, "doc": doc,
                                  "trialState": trial_state,
                                  "prevPctMissCount": n_prev_miss,
                                  "priceMissCount": n_price_miss,
                                  "priceFetchedAtMs": price_ts,
                                  "priceSource": "tencent_redis_snapshot",
                                  **({"quoteSupplementError": quote_err} if quote_err else {}),
                                  "nameMissCount": n_name_miss,
                                  "boardMissCount": n_board_miss,
                                  "bridgeUnmapped": sorted(unmapped_bk),
                                  **({"bridgeDegraded": sorted(bridge["sourceErrors"].keys())}
                                     if bridge.get("sourceErrors") else {}),
                                  "boardMeta": b_meta,
                                  "rootMeta": {"mappedNodes": len(root_idx),
                                               "collection": "jiuyan_industry_root_mapping",
                                               "aliasMap": root_alias,
                                               "eventBuckets": _root_event_buckets(db)}}
        if date_fallback:
            result["dateFallback"] = date_fallback
        return result
    except Exception as exc:
        return {"ok": False, "degraded": True, "reason": f"auction_trial_read_failed: {exc}"}


# ══════════ 竞价冻结板块节点读口（sector-nodes auction）══════════
# 冻结门 9:27:00（快照 9:26:35 由 8001 落库）；读触发结算写冻结档
# （load_trial_rows 同款 write-behind 先例）；判定/取数单源 operations/auction_sector_nodes。


@router.get("/auction-sector-nodes")
def get_auction_sector_nodes(date: str | None = None) -> dict[str, Any]:
    """竞价冻结板块节点读口：冻结档直取 / 过窗结算落库 / 未过窗 not_due。master 模式
    当日撮合窗口内首次读补撮合后行情（≤300 码/批 × ≤10 批，每交易日至多一轮），
    其余情形纯读零外呼。"""
    from datetime import datetime, timedelta, timezone
    date = (date or "").strip()
    if not date:
        date = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
    try:
        db = repository_factory.get_runtime_mongodb_database()
    except Exception as exc:
        return {"ok": False, "degraded": True, "reason": f"mongodb_unavailable: {exc}"}
    try:
        from backend.operations.auction_sector_nodes import (
            load_auction_sector_nodes,
        )
        doc, state = load_auction_sector_nodes(db, date)
    except Exception as exc:
        return {"ok": False, "degraded": True,
                "reason": f"auction_sector_nodes_read_failed: {exc}"}
    result: dict[str, Any] = {"ok": True, "date": date,
                              **(state if isinstance(state, dict) else {})}
    if doc:
        result["doc"] = doc
    elif result.get("state") in ("settled", "frozen"):
        pass
    return result


# ══════════ 竞价过程事实序列读口（2026-11-16，用户裁决「页面实时看竞价过程」）══════════
# 数据源 = kpl_bidding_series 日档（collector 单写者推送即全量落库；2026-11-18
# 窗门控+节流已拆，§3.9；竞价语义窗过滤在本读口派生层，计数留痕）；纯库读零外呼。
# 派生逐股过程事实（first/max/last 观测值），
# 不冒充 WzsLinker 试盘字段语义（fail-visible：first=观测首帧，max=观测峰值）。

_BIDDING_SERIES_COLLECTION = "kpl_bidding_series"

from backend.services.kpl_daban_archiver import (  # noqa: E402
    derive_stock_series_facts as _derive_stock_series_facts,
)


@router.get("/auction-bidding-series")
def get_auction_bidding_series(date: str | None = None) -> dict[str, Any]:
    """竞价过程事实序列读口：日档 ticks + 逐股 first/max/last 派生（纯库读零外呼）。"""
    from datetime import datetime as _dt
    date = date or _dt.now().strftime("%Y-%m-%d")
    try:
        db = repository_factory.get_runtime_mongodb_database()
        from backend.services.kpl_daban_archiver import load_bidding_series
        doc = load_bidding_series(db, date)
    except Exception as exc:
        return {"ok": False, "degraded": True, "reason": f"bidding_series_read_failed: {exc}"}
    if not doc:
        return {"ok": True, "date": date, "absent": True,
                "reason": "no_series_today（采集窗未运行或 collector 未升级到序列落库）",
                "ticks": [], "stockFacts": {}}
    ticks = doc.get("ticks") or []
    return {"ok": True, "date": date, "absent": False,
            "tickN": len(ticks), "lastTs": doc.get("last_ts"),
            "fields": doc.get("fields") or [],
            "window": doc.get("window") or [],
            "ticks": ticks,
            "stockFacts": _derive_stock_series_facts(ticks)}
