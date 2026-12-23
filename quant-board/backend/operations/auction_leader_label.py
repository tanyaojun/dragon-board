# -*- coding: utf-8 -*-
"""竞价龙头晨间投喂 runner（vA2，预登记 auction-leader-vA2-preregistration-20261114）。

定位：每条投喂 = 当日选股源注册表并集人群（2026-11-30 用户裁决：手动/直播/机会
三源共存、注册表见 auction_selection_sources，硬编码资格门链退役；历史档
selectionSources——试盘强度/推送/韭研龙序——仅锚桶与徽章读取用）。板块级 doc
判深度/延续（v12 A2 拆题同款）。09:26 挂链（9:25 竞价冻结 + archiver ≤60s
轮询 lag），失败限次退避（scheduler 侧）。

与题材龙头链关系：独立集合 `hotlist_jev_auction_leader_labels`、独立题集 vA2；
复刻骨架（dry-run/estimate/confirm-budget/幂等/单只重跑/stdout 标记行）与语料读口
（fetch_* 单一事实源复用 theme_leader_label，禁第二套取数）。

花 token 的口子只有一个：`_label_one` 里的 `_dispatch_jev`；`--dry-run`/`--estimate`
全程零调用。真实开火必须 `--confirm-budget`（AGENTS §1.2-7）。
跨进程互斥：Redis 实例锁 `auction-leader-label`（抢不到 → run_busy 结构化返回）。

用法：
  ./.venv/Scripts/python.exe -m backend.operations.auction_leader_label --date 2026-11-13 --dry-run
  ./.venv/Scripts/python.exe -m backend.operations.auction_leader_label --date 2026-11-13 --confirm-budget
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
import threading
import time
import traceback
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor
from concurrent.futures import wait as cf_wait
from datetime import datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.analysis.hotlist import auction_board_map as ABM
from backend.analysis.hotlist import theme_event_digest as digest
from backend.analysis.hotlist.auction_leader_ammo import (
    AMMO_VERSION_AUCTION_LEADER,
    AUCTION_LEADER_QUESTIONS,
    AUCTION_SECTOR_QUESTIONS,
    QUESTION_SET_HASH_AUCTION_LEADER,
    QUESTION_SET_VERSION_AUCTION_LEADER,
    QUESTIONS_AUCTION_LEADER,
    auction_base_rate_line,
    auction_bid_line,
    auction_board_structure_line,
    auction_absorb_line,
    auction_opportunity_line,
    auction_push_line,
    auction_limit_line,
    auction_sector_follow_line,
    auction_structure_line,
    auction_struct_anchor_line,
    auction_trial_line,
    auction_trial_peer_line,
    auction_theme_library_line,
    build_auction_leader_narrative,
    build_auction_sector_narrative,
    price_limit_pct,
    sector_breadth,
    sector_follow_count,
    struct_anchor,
    terminal_match_view,
    seal_anchor_gap,
    seal_anchor_prohibition,
    seal_move_supported,
    shape_rule_mismatch,
)
from backend.analysis.hotlist.jev_driver_ammo import DEFAULT_DATASET_ID
from backend.services.kpl_ranking_service import (
    derive_bid_ratio_prev_vol,
    get_auction_snapshot_tencent,
    get_daban_prev_day_basis,
)
from backend.analysis.hotlist.jev_lhb_ammo import collect_lhb_facts
from backend.analysis.hotlist.theme_leader_ammo import (
    apply_evidence_gate,
    board_ladder_line,
    limitup_reason_line,
    lhb_line,
    lhb_on_board_codes,
    notice_count_line,
    popularity_rank_line,
    regulatory_risk_line,
    sector_judgment_line,
    seal_quality_line,
    theme_heat_line,
    zt_gene_line,
)
from backend.operations.auction_bidding_facts import (
    _bid_line_state as _trio_line_state,
    apply_trio,
    auction_matched_ready,
    matched_pcts_for_date,
    resolve_bidding_trio,
    terminal_matched_pct_map)
from backend.operations.auction_trial_gate import apply_trial_gate, load_trial_pool
from backend.operations.auction_selection_sources import (
    PICKS_COLLECTION,
    SOURCE_JIUYAN_DRAGON,
    SOURCE_MANUAL,
    SOURCE_OPPORTUNITY,
    SOURCE_PUSH,
    SOURCE_TOMORROW,
    SOURCE_TRIAL_STRENGTH,
    badge_map,
    collect_population,
    load_picks,
    primary_source,
    selection_source_line,
)
from backend.operations.auction_trial_derive import derive_trial_rows_from_series
from backend.operations.theme_leader_baseline import (day_leader_rows, sealed_and_info,
                                                      trading_dates)
from backend.operations.jev_label_jiuyan import jiuyan_streak_map
from backend.operations.theme_leader_label import (
    DOC_KIND_LEADER,
    DOC_KIND_SECTOR,
    _lhb_codes_roles,
    _lhb_state_payload,
    fetch_daban_lanes,
    fetch_gene_corpus,
    fetch_notice_corpus,
    fetch_pool_quality,
    fetch_reason_corpus,
    fetch_regulatory_corpus,
    fetch_theme_heat,
    regulatory_entries_for_codes,
    _regulatory_state,
    estimate_tokens,
    gene_entries_for_leaders,
    notice_entries_for_leaders,
    reason_entries_for_leaders,
    theme_heat_entries_for_leaders,
    trading_dates_before,
)
from backend.services.jev.jev_client import parse_jev_response
from backend.services.jev.jev_sentiment_compute import _dispatch_jev
from backend.services.theme.sector_master import resolver
from backend.services.theme.sector_master.mode import master_mode
from backend.services.kpl_live_archive import (
    LIVE_ARCHIVE_COLLECTION, archive_morning_live, load_auction_push)

logger = logging.getLogger(__name__)

COLLECTION = "hotlist_jev_auction_leader_labels"
# 当日人群冻结档（C，2026-11-19 裁决 D3）：晨间首跑成功执行后冻结 selection rows，
# 当日重试直接以冻结 rows 为人群（板籍/来源/对比载荷快照原样，不重算并集，
# 防数据修正致人群漂移→加法漂移落新 doc）；派生字段（jj_percent/basis/
# ammo 等）重试照常取最新库值——人群冻结、数据新鲜。单写者=label run（§1.2-1）；
# dry_run 不读不写；force 绕过（单股重跑可跑任意 code，披露 forcedOutsideSelection）；
# 冻结档只含 auto 源人群（manual 源单写者=pick/unpick 路由，不进冻结）。
SELECTION_FREEZE_COLLECTION = "hotlist_jev_auction_leader_selections"
# 重跑覆盖归档（2026-11-21 修复：11-20 晨间原版被 14:26/17:36 重跑覆盖不可审计）：
# _label_one 全量覆写前旧档追加落 data/backups JSONL（每日一份，红线 4 对照数据
# 文件归档不进业务库）；归档失败不阻塞打标（advisory，logger.exception 留痕）。
OVERWRITE_ARCHIVE_DIR = (Path(__file__).resolve().parents[2] / "data" / "backups"
                         / "auction_leader_label_overwrites")
FREEZE_SLOT = "s0925"
ORIGIN = "auction_leader_label_v1"
RESULT_MARKER = "AUCTION_LEADER_RESULT_JSON:"
SAMPLE_ORIGIN_LIVE = "live"
SAMPLE_ORIGIN_BACKFILL = "backfill"
# 基础率锚窗起点（投产日；防 look-ahead 右边界=before 当日排除）
BASE_RATE_START = "2026-11-13"
BOARD_SOURCE_TRIAL = "jiuyan_root_trial"
# ABM 口径 trial：pickedBy 来自 T−1 涨停分组解析（与打标链同口径）；仅用于 peers
# 同口径分桶（历史冻结档）——板块覆盖/判答注入不分口径（root 回退同建板块档）。
_ABM_CALIBER_PICKED_BY = frozenset({"t1_group", "push_bridge", "group_size"})


def _is_abm_trial(r: dict) -> bool:
    """trial 行是否 ABM 口径（T−1 涨停分组解析命中）——决定 peers 同口径分桶。"""
    return (r.get("boardSource") == BOARD_SOURCE_TRIAL
            and (r.get("boardMapping") or {}).get("pickedBy") in _ABM_CALIBER_PICKED_BY)


def _fnum(x: Any) -> float | None:
    """数值消毒（NaN/Inf → None，不伪装 0；与 auction_trial_derive._f 同口径）。"""
    import math
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _trial_peer_payloads(db: Any, date: str, trial_rows: dict, rows: list[dict],
                         prev_date: str | None) -> dict[str, dict]:
    """同板试盘对比行载荷（板内排位单源；无资格门——多源选股后选股与强度解耦，
    本载荷只供叙事对比行与盘初确认观测面 lastAmount）。

    板归属 = board_attribution 多归属（韭研粗桶单源）；排位池 = 当日全试盘行
    （撮合涨幅 pct0925 / 竞价成交额 jj_amount 各自独立降序序位，并列取最小）；
    缺值行不计入池（缺位披露，不烘 0）。rows 中无试盘行的 code 不产载荷。
    同板跟风家数载荷（followN/followState/sectorFollow）= sector_follow_count
    产物：state 三态 counted（follow_n 可为 0，真 0 是事实）/ no_board（无板块
    归属）/ missing（无可数撮合涨幅），前两态之外不伪装 0。板块宽度四读数
    （sectorBreadth）= sector_breadth 产物（并集口径，披露用，不进判档）。"""
    from backend.services.jev.jiuyan_board import (board_attribution, entity_membership_boards,
                                                   membership_boards)
    if not trial_rows or not rows:
        return {}
    attr = board_attribution(db, dict(trial_rows), date=prev_date or date)
    _entity_pool = master_mode()   # master 同板池=实体成员（打标分组事实不入池）
    pct_pool: dict[str, list[float]] = {}
    amt_pool: dict[str, list[float]] = {}
    member_n: dict[str, int] = {}
    boards_of: dict[str, list[str]] = {}
    open_pcts: dict[str, float | None] = {}

    def _limit_half(c: str) -> float | None:
        lp = price_limit_pct(c)
        return lp / 2 if lp is not None else None

    for c, raw in trial_rows.items():
        c6 = str(c)[-6:]
        p = _fnum((raw or {}).get("pct0925"))
        ja = _fnum((raw or {}).get("jj_amount"))
        entry = attr.get(c6, {})
        boards = membership_boards(entry)
        pool = entity_membership_boards(entry) if _entity_pool else boards
        boards_of[c6] = pool
        open_pcts[c6] = p
        for b in pool:
            member_n[b] = member_n.get(b, 0) + 1
            if p is not None:
                pct_pool.setdefault(b, []).append(p)
            if ja is not None:
                amt_pool.setdefault(b, []).append(ja)
    pct_sorted = {b: sorted(v, reverse=True) for b, v in pct_pool.items()}
    amt_sorted = {b: sorted(v, reverse=True) for b, v in amt_pool.items()}
    out: dict[str, dict] = {}
    for r in rows:
        c6 = str(r.get("code") or "")[-6:]
        raw = trial_rows.get(c6)
        if raw is None:
            continue
        boards = membership_boards(attr.get(c6, {}))
        board = boards[0] if boards else None
        if _entity_pool:
            pool = entity_membership_boards(attr.get(c6, {}))
            board = pool[0] if pool else None
        p = _fnum(raw.get("pct0925"))
        ja = _fnum(raw.get("jj_amount"))
        pp = pct_sorted.get(board) or []
        aa = amt_sorted.get(board) or []
        _mean = (sum(pct_pool[board]) / len(pct_pool[board])
                 if board and pct_pool.get(board) else None)
        follow = sector_follow_count(c6, boards_of, open_pcts, _limit_half)
        out[c6] = {"board": board,
                   "boardTrialN": member_n.get(board, 0),
                   "pct0925": p,
                   "pctRank": (pp.index(p) + 1) if p is not None and p in pp else None,
                   "pctBoardN": len(pp),
                   "jjAmount": ja,
                   "amtRank": (aa.index(ja) + 1) if ja is not None and ja in aa else None,
                   "amtBoardN": len(aa),
                   "boardOpenMean": round(_mean, 4) if _mean is not None else None,
                   "lastAmount": _fnum(raw.get("last_amount")),
                   "followN": follow["follow_n"],
                   "followState": follow["state"],
                   "sectorFollow": follow,
                   "sectorBreadth": sector_breadth(c6, boards_of, trial_rows)}
    return out


def _db():
    from backend.data.repositories.repository_factory import get_runtime_mongodb_database
    return get_runtime_mongodb_database()


def load_frozen_selection(db: Any, date: str) -> tuple[dict | None, dict]:
    """读当日冻结人群档（C，2026-11-19 裁决 D3）。返回 (doc, state)；读失败
    fail-visible 不阻断（降级为重算语义，state 留痕 load_failed:*）。"""
    try:
        doc = db[SELECTION_FREEZE_COLLECTION].find_one({"_id": date})
    except Exception as exc:  # noqa: BLE001
        logger.exception("auction selection freeze load failed: %s", date)
        return None, {"state": f"load_failed:{type(exc).__name__}"}
    return doc, {"state": "frozen_hit" if doc else "absent"}


def save_frozen_selection(db: Any, date: str, rows: list, selection: dict) -> dict:
    """MBL 门禁后冻结当日人群（单写者=label run；2026-12-03 起冻结档=门禁后
    人群快照，被剔者不入档；仍先于 jev 叙事标注，保龙头 09:26 前选出硬约束）。
    写失败 fail-visible 不阻断返回（freezeState 留痕 save_failed:*）。"""
    try:
        db[SELECTION_FREEZE_COLLECTION].update_one(
            {"_id": date},
            {"$set": {"date": date, "rows": [dict(r) for r in rows],
                      "unionN": len(rows), "slot": FREEZE_SLOT,
                      "selection": dict(selection),
                      "frozenAt": datetime.now().astimezone().isoformat(timespec="seconds"),
                      "computedBy": ORIGIN}},
            upsert=True)
        return {"state": "ok", "rows": len(rows)}
    except Exception as exc:  # noqa: BLE001
        logger.exception("auction selection freeze save failed: %s", date)
        return {"state": f"save_failed:{type(exc).__name__}"}


def auction_seal_base_rate(db: Any, before: str,
                           bucket: str | None = None) -> dict | None:
    """竞价封板基础率锚（滚动直算，零 jev 零写入）：已结算竞价龙头当日封板率。

    人群：docKind=leader、status=ok、sampleOrigin=live、outcomeSealedToday 非空、
    tradingDate ∈ [BASE_RATE_START, before)——排除当日及以后（防 look-ahead）。
    bucket 给出时只计主来源=该源的档（多源选股预登记：按主来源分别锚，手动与
    机会源积累后自动出现）；None = 合并全人群锚（板块档用）。
    无已结算行 → None（锚行整行缺席，封板题 confidence ≤0.6 规则承接）。
    """
    n = ok = 0
    dates: list[str] = []
    for d in db[COLLECTION].find({}, {"tradingDate": 1, "docKind": 1, "status": 1,
                                      "sampleOrigin": 1, "outcomeSealedToday": 1,
                                      "selectionSources": 1}):
        date = str(d.get("tradingDate") or "")
        if not (BASE_RATE_START <= date < before):
            continue
        if d.get("docKind") == DOC_KIND_SECTOR or d.get("status") != "ok":
            continue
        if (d.get("sampleOrigin") or SAMPLE_ORIGIN_LIVE) != SAMPLE_ORIGIN_LIVE:
            continue
        outcome = d.get("outcomeSealedToday")
        if outcome is None:
            continue
        if bucket is not None and primary_source(d.get("selectionSources")) != bucket:
            continue
        n += 1
        ok += 1 if outcome else 0
        dates.append(date)
    if not n:
        return None
    return {"n": n, "rate": ok * 100.0 / n,
            "start": min(dates), "end": max(dates)}


def _resolve_population_rows(db: Any, raw_rows: list[dict], bctx: dict,
                             prev_date: str | None, *,
                             trial_rows: dict | None = None,
                             kpl: dict | None = None) -> list[dict]:
    """注册表并集行 → 打标人群行（板籍解析 ABM 单源；名称补齐韭研股名字典）。

    板籍 = 主来源线索锚直取（与 T−1 涨停分组同名互认记分组口径；异名记
    primary_hint，boardSource 结构化留痕）；线索缺位回退 T−1 涨停分组；逐源线索分键
    保留（叙事口径桥：pushBoard=推送概念 / opportunityBoard=文章题材锚 /
    topicBoard=明天炒什么要点题材）；对比载荷 last_amount 透传。线索为空且不在
    T−1 分组时走 KPL 题材库兜底（kpl=ABM.build_kpl_context 产物；kpl_text=机会文章
    标题+说明、明天源事件标题+要点说明文本，供四级序第②级）；kpl 字段随
    boardMapping 落库（kplThemes/kplPickedBy/kplState/kplUpdatedAt/kplNewsOk）。
    """
    names: dict = {}
    try:
        from backend.services.jev.jiuyan_board import _bridge_maps
        names = _bridge_maps(db).get("names") or {}
    except Exception:  # noqa: BLE001 — 名称字典读失败不阻断（name 缺席披露）
        names = {}
    out: list[dict] = []
    for r in raw_rows:
        code = str(r.get("code") or "")[-6:]
        if not code:
            continue
        srcs = [str(s) for s in (r.get("selectionSources") or []) if s]
        prim = primary_source(srcs)
        hints = r.get("hints") or {}
        hint = hints.get(prim)
        opp_payload = (r.get("sources") or {}).get(SOURCE_OPPORTUNITY) or {}
        _opp_parts = [str(opp_payload.get(k) or "").strip()
                      for k in ("title", "note")]
        topic_payload = (r.get("sources") or {}).get(SOURCE_TOMORROW) or {}
        _topic_parts = [str(topic_payload.get(k) or "").strip()
                        for k in ("title", "note")]
        kpl_text = "；".join(p for p in (_opp_parts + _topic_parts) if p) or None
        res = ABM.resolve_leader_board(bctx, code, hint, kpl=kpl, kpl_text=kpl_text)
        # master 模式板籍名字归一（人群成员与四级序机制不变，只把名字换成主数据
        # 标准名；未解析保留原值）；逐源线索字段保留原值作披露
        row_sector_id = None
        if master_mode() and res.get("board"):
            _resolved = resolver.resolve_sector(res["board"], db)
            if _resolved is not None:
                row_sector_id = _resolved["sectorId"]
                res["board"] = _resolved["name"]
        push_payload = (r.get("sources") or {}).get(SOURCE_PUSH) or {}
        bm = {"pickedBy": res["pickedBy"],
              "candidates": res["candidates"],
              "t1Final": res["t1Final"],
              "t1Date": prev_date,
              "sourceHint": hint,
              "hintSource": prim if hint else None}
        for k in ("kplThemes", "kplPickedBy", "kplState", "kplUpdatedAt", "kplNewsOk"):
            if res.get(k) is not None:
                bm[k] = res[k]
        out.append({"code": code,
                    "name": r.get("name") or names.get(code),
                    "board": res["board"],
                    "sectorId": row_sector_id,
                    "pct": push_payload.get("pct"),
                    "selectionSources": srcs,
                    "primarySource": prim,
                    "boardSource": res["boardSource"],
                    "boardMapping": bm,
                    "pushBoard": hints.get(SOURCE_PUSH),
                    "opportunityBoard": hints.get(SOURCE_OPPORTUNITY),
                    "topicBoard": hints.get(SOURCE_TOMORROW),
                    "sourcePayload": r.get("sources") or {},
                    "last_amount": r.get("last_amount")})
    return out


# 跨进程互斥锁（晨跑 / pick 即时打标 / rerun 共用一把；TTL 覆盖 900s 子进程超时
# + 余量）。Redis 不可用 fail-open（RedisInstanceLock 同语义）。
_RUN_LOCK_NAME = "auction-leader-label"
_RUN_LOCK_TTL_S = 960


def _acquire_run_lock() -> Any | None:
    """抢跨进程运行锁；抢不到返回 None（调用方 run_busy 结构化返回）。"""
    try:
        from backend.market_proxy.redis_client import get_hotlist_redis_client
        from backend.snapshot_collector.instance_lock import RedisInstanceLock
        lock = RedisInstanceLock(get_hotlist_redis_client(), _RUN_LOCK_NAME,
                                 ttl_seconds=_RUN_LOCK_TTL_S)
        return lock if lock.acquire() else None
    except Exception:  # noqa: BLE001 — Redis 不可用 fail-open（不阻断晨跑）
        logger.exception("auction leader run lock acquire failed（fail-open）")
        return object()   # 占位锁对象：本地互斥语义由调度防重入承担


def roster_for(db: Any, date: str, *, fetch_missing: bool = True) -> tuple[dict | None, dict]:
    """推送源（2026-11-28 裁决退出选股，仅语料推送行/披露用）：kpl_live_daily.auctionPush 投影；当日缺投影时晨间补归档一次。

    历史日无投影 → (None, {reason})（直播不可回放，不伪造名单；jiuyan 源仍可跑，B3）；
    当日补归档失败同样结构化返回（fail-visible）。fetch_missing=False（dry-run）纯只读：
    不发起直播 HTTP、不写归档（频控预算与零副作用）。
    晨间补归档当日一次硬上界（2026-12-12 评审 P1，预算 2 次/日硬上界的晨跑侧）：
    发 HTTP 前写日档 auctionPushFetchAt（成败均计），后续 run（含零档重试链的
    attempt）看到 marker 不再发，pushState=fetch_already_attempted；盘中接力 =
    schedule.run_auction_push_retry_once（自带 retryAt 幂等，≤1 发）。
    """
    push = load_auction_push(db, date)
    if push is not None:
        return push, {"source": "archive"}
    if not fetch_missing:
        return None, {"reason": "auction_push_missing", "dryRun": True}
    if date != time.strftime("%Y-%m-%d"):
        return None, {"reason": "auction_push_missing_history"}
    prior = db[LIVE_ARCHIVE_COLLECTION].find_one(
        {"_id": date}, {"auctionPushFetchAt": 1}) or {}
    if prior.get("auctionPushFetchAt"):
        return None, {"reason": "auction_push_missing",
                      "pushState": "fetch_already_attempted"}
    db[LIVE_ARCHIVE_COLLECTION].update_one(
        {"_id": date},
        {"$set": {"auctionPushFetchAt": time.strftime("%Y-%m-%dT%H:%M:%S")}},
        upsert=True)
    state = archive_morning_live(db, date)
    push = load_auction_push(db, date)
    if push is None:
        return None, {"reason": state.get("reason") or "auction_push_missing",
                      "pushState": state.get("pushState")}
    return push, {"source": "morning_fetch", "pushState": state.get("pushState")}


def _hhmm(ts: Any) -> str | None:
    from backend.analysis.hotlist.theme_leader_ammo import _hhmm_from_ts
    return _hhmm_from_ts(ts)


def _inject_auction_sector_judgment(narrative: str, line: str) -> str:
    """板块判定行注入固定位置：基础率锚行前（无锚行则板块归属行后）；先剔陈旧行。"""
    lines = [ln for ln in narrative.split("\n") if not ln.startswith("板块判定：")]
    idx = next((i for i, ln in enumerate(lines) if ln.startswith("竞价封板基础率：")), None)
    if idx is None:
        idx = next((i for i, ln in enumerate(lines) if ln.startswith("板块归属：")), None)
        idx = idx + 1 if idx is not None else len(lines)
    lines.insert(idx, line)
    return "\n".join(lines)


def _sealed_prev_cross(pool_prev: dict, hit: dict, cross: dict | None,
                       code: str) -> tuple[bool | None, str]:
    """昨日封板事实 + 来源留痕（2026-11-14b 原料层修复 P1，天普 605255 复盘）。

    KPL 池是截断排序榜（max_size 分页；11-12 档漏 605255 → 假事实「昨日未封板」）：
    **缺席 ≠ 未封板**。交叉源 = sealed_and_info（韭研 final ∪ THS 炸板二分 + TDX
    回封补证，题材链单一实现复用，纯 DB 读零新采集）。判定矩阵：
    - 池降级 → None（不判，不变）；
    - 池命中 sealed → True（pool）；
    - 池命中 broken：交叉源证封板 → None（冲突不伪造）；否则 False（pool）；
    - 池缺席：交叉源不可用（THS 缺/取数失败）→ False（pool_only 旧口径+留痕）；
      交叉源证封板 → True（jiuyan_ths，池漏档）；证炸板 → False（jiuyan_ths_zhaban）；
      全源无触板记录 → False（pool）。
    """
    deg = pool_prev.get("degraded")
    if deg is not None:
        return None, "pool_degraded"
    state = (hit.get("item") or {}).get("pool_state")
    sealed_set = (cross or {}).get("sealed")
    info = (cross or {}).get("info") or {}
    if hit and state == "sealed":
        return True, "pool"
    if hit and state == "broken":
        if sealed_set is not None and code in sealed_set:
            return None, "conflict_pool_broken_cross_sealed"
        return False, "pool"
    if sealed_set is None:
        return False, "pool_only"
    if code in sealed_set:
        return True, "jiuyan_ths"
    if (info.get(code) or {}).get("zhaban"):
        return False, "jiuyan_ths_zhaban"
    return False, "pool"


def _sealed_prev(pool_prev: dict, hit: dict) -> bool | None:
    """旧口径兼容入口（池单源）；新代码走 _sealed_prev_cross（多源交叉+留痕）。"""
    return _sealed_prev_cross(pool_prev, hit, None, "")[0]


def _in_auction_window() -> bool:
    """竞价补源有效窗 [09:25, 09:30)：09:30 起连续竞价，现价已非竞价冻结值，不补。"""
    return "09:25" <= time.strftime("%H:%M") < "09:30"


def is_morning_original(doc: dict | None, date: str) -> bool:
    """档叙事是否晨间原件（冻结复用资格）：当日 ≤09:40（含）落档（含降级档——降级档
    叙事同为晨间真值）或先前重跑已冻结复用档（corpusFrozen）。盘后重建档
    （09:41 抢救/更晚重跑/跨日改写产物）叙事混有盘后数据，不是晨间预测，
    重跑不得二次冻结。"""
    if not doc:
        return False
    if doc.get("corpusFrozen"):
        return True
    computed_at = str(doc.get("computedAt") or "")
    return (computed_at[:10] == date
            and computed_at[11:16] <= "09:40")


def _auction_ladder_line(t1_row: dict | None, prev_date: str | None) -> str | None:
    """梯队行消费点卫生（2026-11-13 用户竞价链加严裁决，review 2026-11-13f finding-2）：
    theme 共享 board_ladder_line 的「不可算」占位段在竞价叙事剔除（缺数据段不出现），
    可算事实段保留（龙头高度可算、次高缺位 → 仅保龙头段）。"""
    if not t1_row:
        return None
    line = board_ladder_line(t1_row)
    if not line:
        return None
    segs = []
    for seg in line.split("；"):
        if "不可算" not in seg:
            segs.append(seg)
        elif "龙头" in seg and "次高" in seg:
            segs.append(seg.split("，")[0])
    out = "；".join(segs)
    return f"昨日（{prev_date}）{out}" if out else None


def load_series_facts(db: Any, date: str) -> tuple[dict | None, dict]:
    """当日竞价序列档一次性读取 + 逐股过程事实派生（一轮投喂内逐股共用）。

    返回 (逐股事实 | None, 状态)：no_series_archive=当日无序列档 /
    series_read_failed:*=读口异常；读失败不抛，由逐股行按缺席处理。"""
    try:
        from backend.services.kpl_daban_archiver import (
            derive_stock_series_facts, load_bidding_series)
        sdoc = load_bidding_series(db, date)
        if not sdoc:
            return None, {"state": "no_series_archive"}
        return derive_stock_series_facts(sdoc.get("ticks") or []), {"state": "ok"}
    except Exception as exc:  # noqa: BLE001 — 语料行缺席不阻断投喂；原因进 corpusState
        return None, {"state": f"series_read_failed:{type(exc).__name__}"}


def _bidding_series_line_for(db: Any, date: str, code: str,
                             state_out: dict | None = None,
                             matched_pct: float | None = None,
                             series: tuple[dict | None, dict] | None = None) -> str | None:
    """竞价过程事实行（kpl_bidding_series 派生；纯库读零外呼；缺档/异常=None 整行缺席）。

    matched_pct = 当日撮合涨幅（形态题过程轴差读数锚，取值序见 build_one）。
    series = load_series_facts 产物（一轮内共用，免逐股重复读全量序列档）；缺省现读。
    state_out 缺席原因结构化透出（§4.0：缺席与缺档不可静默合并）：
    no_series_archive=当日无序列档 / stock_absent=序列档无该股 /
    series_read_failed:*=读口异常。
    """
    facts_all, state = series if series is not None else load_series_facts(db, date)
    if state_out is not None:
        state_out.update(state)
    if facts_all is None:
        return None
    from backend.analysis.hotlist.auction_leader_ammo import bidding_series_line
    line = bidding_series_line(facts_all.get(str(code)[-6:]), matched_pct=matched_pct)
    if state_out is not None:
        state_out["state"] = "ok" if line else "stock_absent"
    return line


def _leader_lhb_line(lhb_facts: dict | None, *, lhb_codes: list[str],
                     lhb_roles: dict[str, str], self_code: str,
                     prev_date: str | None) -> tuple[str | None, int | None]:
    """个股档龙虎榜行：只渲染待判龙头自身段，板内同伴折叠为计数。

    同伴龙虎榜条目是板内同伴事实而非本股证据（「续板基础」题只消费自身资金），
    故同伴上榜数以「板内相关个股 N 只上榜」附注（自身在榜时行文「另 N 只」）。
    上榜判据与共享 lhb_line 的 ordered 成员同一口径（lhb_on_board_codes）；
    自身未上榜仅在双端点成功（list_ok+stock_ok，验证后缺席）时写「未上榜」，
    端点失败等不可验证情形只出计数不断言缺席；自身与同伴均未在榜沿用共享行
    既有验证后缺席文案（「当日全市场上榜 N 只…0 只上榜」/整行缺席）。
    返回 (行文本, 同伴上榜数)；facts=None → (None, None)（不可验证）。
    """
    if lhb_facts is None:
        return None, None
    self_key = str(self_code)[-6:]
    peer_keys = [k for k in lhb_codes if k != self_key]
    on_board = lhb_on_board_codes(lhb_facts, lhb_codes)
    peer_n = sum(1 for k in peer_keys if k in on_board)
    head = f"龙虎榜（{prev_date} 榜单）：" if prev_date else "龙虎榜："
    if self_key in on_board:
        txt = lhb_line(lhb_facts, codes=[self_key],
                       roles={self_key: lhb_roles.get(self_key, "待判龙头")})
        if txt:
            if peer_n:
                txt += f"；板内相关个股另 {peer_n} 只上榜"
            txt = txt.replace("龙虎榜：", head, 1)
        return txt, peer_n
    if peer_n:
        verified = bool(lhb_facts.get("list_ok")) and bool(lhb_facts.get("stock_ok"))
        lead_txt = "待判龙头未上榜；" if verified else ""
        return head + lead_txt + f"板内相关个股 {peer_n} 只上榜", peer_n
    txt = lhb_line(lhb_facts, codes=lhb_codes, roles=lhb_roles)
    if txt and prev_date:
        txt = txt.replace("龙虎榜：", head, 1)
    return txt, peer_n


def build_one(db: Any, date: str, prev_date: str | None, row: dict,
              *, t1_row: dict | None, pool_prev: dict, lanes: dict, mbl_state: dict | None = None,
              gene_corpus: dict, notice_corpus: dict, heat_corpus: dict,
              reason_corpus: dict, lhb_facts: dict | None,
              base_rate_stats: dict | None,
              sector_judgment: dict | None, board_codes: list[str],
              basis_map: dict | None = None, basis_state: str = "missing",
              bid_supplement: str | None = None,
              prev_cross: dict | None = None, streak_map: dict | None = None,
              trial: dict | None = None, reg_corpus: dict | None = None,
              trial_strength: dict | None = None,
              series_facts: tuple[dict | None, dict] | None = None,
              matched_pcts: dict | None = None,
              matched_srcs: dict | None = None,
              matched_ready: bool = True) -> dict:
    """个股级投喂组装（零网络零模型）：T−1 语料 + 当日竞价 + 推送行。

    matched_ready = 当日撮合终值档就绪（auction_matched_ready 判据，与晨跑槽
    屏障同一实现）；缺席日产出带 corpusState.matchedReady=False 降级审计。
    series_facts = load_series_facts 产物（当日竞价序列逐股事实，一轮内共用；缺省现读）。
    matched_pcts/matched_srcs = 当日 09:25 撮合涨幅终值映射与逐股来源
    （terminal_matched_pct_map 产物，一轮内共用）：竞价行「竞价涨幅」与同板竞价
    对比的撮合涨幅单主链；None = 仅由本股试盘行推导（直接调用缺省）；映射无该股
    = 竞价涨幅缺席（不回退竞价池快照列）。

    trial = 试盘源载荷（增量2 骨架，合同定案前恒 None → trialState=contract_pending，
    叙事无试盘行；定案后 = {"row": 试盘行具名字段, "source", "fetchedAt",
    "prevPercentCross"}）。
    trial_strength = 第三源 trialStrength 载荷（trial 源 leader 传入）。"""
    code = str(row.get("code") or "")
    board = row.get("board")
    rows = [row]
    # 昨日结构事实：T−1 龙头行命中 → 高度/10日涨幅；池档+交叉源 → 昨日封板/首封时点
    hit = (pool_prev.get("items") or {}).get(code) or {}
    item = hit.get("item") or {}
    sealed_prev, sealed_src = _sealed_prev_cross(pool_prev, hit, prev_cross, code)
    facts = {
        "streak": (t1_row or {}).get("streak") or (streak_map or {}).get(code),
        "gain10": (t1_row or {}).get("gain10"),
        "sealedPrev": sealed_prev,
        "ztTime": _hhmm(item.get("zt_time")),
    }
    # 池漏档但交叉源证封板 → 首封时点取韭研（纯事实补全，来源留痕 prevPoolCross）
    if not facts["ztTime"] and sealed_prev is True and prev_cross:
        jt = ((prev_cross.get("info") or {}).get(code) or {}).get("time")
        if isinstance(jt, str) and jt:
            facts["ztTime"] = jt[:5]
    bid_items = lanes.get("bid") or {}
    if matched_pcts is None:
        trow0 = (trial or {}).get("row") or {}
        matched_pcts, matched_srcs = terminal_matched_pct_map(
            trial_rows=({code: trow0} if isinstance(trow0, dict) else {}))

    def _lane_pct(c: str) -> Any:
        return (bid_items.get(c) or {}).get("bidding_pct")

    # board=None（未归属）不出 peers：「同板竞价对比」名不副实（review nit）
    peers = [{"name": r.get("name"), "code": r.get("code"),
              "pct": matched_pcts.get(str(r.get("code"))[-6:]),
              "amount": (bid_items.get(str(r.get("code"))) or {}).get("bidding_amount")}
             for r in board_codes if str(r.get("code")) != code] if board else []
    bid_item = bid_items.get(code)
    bid_source = None
    # 竞价池快照列原值（2103 竞价池日档 bidding_pct；撮合前掉池股会冻结在撤单前
    # 虚拟价，不作撮合值）：仅留痕审计
    bid_lane_pct = _lane_pct(code)
    # 撮合涨幅单主链：只取终值来源映射（mbl_terminal/tencent_open/tencent_auction），
    # 缺席即缺席（竞价行不出「竞价涨幅」段、同板对比只出名与额、过程事实行不出
    # 撮合差段、落库 auctionPct=None）
    matched_pct = matched_pcts.get(code[-6:])
    matched_src = ((matched_srcs or {}).get(code[-6:])
                   if matched_pct is not None else None)
    if bid_item is not None:
        bid_item = {**bid_item, "bidding_pct": matched_pct}
    # 补源原始 item 留痕（腾讯榜外补源数值盘后不可重采，落库后 rebuild 可重建
    # 主股行与同板 peers，消「重跑冻结语料永不更新」与「rebuild 盲区」复合缺陷）
    supplement_item = None
    if bid_item is not None:
        bid_source = str(bid_item.get("source") or "kpl_bid_lane")
        if bid_source == "tencent_auction":
            supplement_item = dict(bid_item)
        bid_item = {**bid_item, "ratio_prev_vol": derive_bid_ratio_prev_vol(
            bid_item, (basis_map or {}).get(code))}
    bid_entries = [{"label": f"{row.get('name') or code}",
                    "item": bid_item, "peers": peers}]
    bid_line_txt = auction_bid_line(bid_entries)
    # 昨日封板质量行：单一事实源=T−1 池档（fetch_pool_quality，与题材链封板质量行
    # 同源同口径）；item 缺席/全员无量价 → 整行缺席不占位，不伪装「不在池」
    prev_seal_txt = seal_quality_line(
        [{"label": f"待判龙头 {row.get('name') or code}", "item": hit.get("item"),
          "frameAt": hit.get("frameAt")}]
        if isinstance(hit, dict) and hit.get("item") else [],
        head_label="昨日封板质量")
    lhb_codes, lhb_roles = _lhb_codes_roles(
        [str(r.get("code")) for r in board_codes], [(code, "待判龙头")])
    lhb_txt, lhb_peer_on_board_n = _leader_lhb_line(
        lhb_facts, lhb_codes=lhb_codes, lhb_roles=lhb_roles, self_code=code,
        prev_date=prev_date)
    # 监管风险行：T−1 收盘档 reg_by_code；个股档只渲染待判龙头自身条目
    # （同伴监管条目非本股证据），同伴命中折计数落 corpusState
    self_key = code[-6:]
    reg_entries = regulatory_entries_for_codes(lhb_codes, lhb_roles, reg_corpus or {})
    reg_line = regulatory_risk_line(
        [e for e in reg_entries if str(e.get("code") or "") == self_key])
    reg_peer_hit_n = (sum(1 for e in reg_entries
                          if str(e.get("code") or "") != self_key)
                      if (reg_corpus or {}).get("laneOk") else None)
    block = digest.build_theme_evidence_block(
        db, board_name=board or "", date=date, leader_code=code, sealed_codes=None,
        l2_fallback_date=prev_date, leader_expound_chars=1200, include_morning=True,
        include_flash=True, include_article=True, leader_name=row.get("name"))
    series_state: dict = {}
    # 多源叙事行：入选来源（主来源徽章在首）+ 机会文章行（机会源载荷）；
    # 锚按主来源分桶（无同源已结算样本 → None 整行缺席，置信度≤0.6 承接）
    _prim = row.get("primarySource") or primary_source(row.get("selectionSources"))
    _bucket_badge = badge_map().get(_prim)
    opportunity_payload = (row.get("sourcePayload") or {}).get(SOURCE_OPPORTUNITY)
    topic_payload = (row.get("sourcePayload") or {}).get(SOURCE_TOMORROW)
    # 题材库归属行：仅题材库兜底归属股出行（主板块+另属题材，人群构成事实）
    _bm = row.get("boardMapping") or {}
    theme_library_line = (auction_theme_library_line(_bm.get("kplThemes"), board)
                          if row.get("boardSource") == ABM.SOURCE_KPL else None)
    # 2026-11-18a：涨停原因/热度排名共用条目（同源 reason_corpus，零新采集）
    reason_entries = reason_entries_for_leaders(rows, reason_corpus)
    # 结构锚档原料行（在场=事实，判档与叙事共用同一渲染产物）
    structure_txt = auction_structure_line(facts, prev_date=prev_date)
    gene_txt = zt_gene_line(gene_entries_for_leaders(rows, gene_corpus))
    popularity_txt = popularity_rank_line(reason_entries)
    notice_txt = notice_count_line(notice_entries_for_leaders(rows, notice_corpus))
    # 首帧涨幅（竞价过程事实首帧；序列档缺席/该股无帧 → None，过程轴按未回落读）
    _sf_all = ((series_facts or (None, {}))[0] or {}) if series_facts else {}
    first_pct = (((_sf_all.get(code[-6:]) or {}).get("first") or {}).get("bidding_pct"))
    # 结构锚档（程序直算；撮合涨幅缺席 → anchorState=no_matched_pct 整行缺席）
    _ts = trial_strength or {}
    _anchor = struct_anchor(
        code=code, matched_pct=matched_pct, matched_src=matched_src,
        first_pct=first_pct, sealed_prev=facts.get("sealedPrev"),
        structure_line=structure_txt, gene_line=gene_txt,
        popularity_rank_line=popularity_txt, notice_count_line=notice_txt,
        trial_row=(trial or {}).get("row"),
        zt_buy_amount=(bid_item or {}).get("zt_buy_amount"),
        rank=_ts.get("pctRank"),
        rank_n=_ts.get("pctBoardN"),
        prev_close=((basis_map or {}).get(code) or {}).get("prev_close"),
        sector_follow_n=_ts.get("followN"),
        sector_follow_state=_ts.get("followState"),
        sector_follow_ratio=(_ts.get("sectorFollow") or {}).get("follow_ratio"),
        sector_breadth=_ts.get("sectorBreadth"))
    struct_line = auction_struct_anchor_line(_anchor)
    narrative = build_auction_leader_narrative(
        date=date, prev_date=prev_date,
        leader_name=str(row.get("name") or ""), leader_code=code, board=board,
        push_board=row.get("pushBoard"),
        trial_board=(trial_strength or {}).get("board"),
        opportunity_board=row.get("opportunityBoard"),
        topic_board=row.get("topicBoard"),
        industry_name=(block.get("industry") or {}).get("name"),
        theme_library_line=theme_library_line,
        source_line=selection_source_line(row.get("selectionSources")),
        opportunity_line=auction_opportunity_line(opportunity_payload,
                                                  board_hint=row.get("opportunityBoard")),
        topic_line=auction_opportunity_line(topic_payload,
                                            board_hint=row.get("topicBoard"),
                                            head="明天炒什么："),
        push_line=None,   # 推送行由 run() 注入（全日共用 entries，个股级只列自身）
        bid_line=bid_line_txt,
        absorb_line=auction_absorb_line((trial or {}).get("row")),
        sector_follow_line=auction_sector_follow_line(_ts.get("sectorFollow"),
                                                      _ts.get("sectorBreadth")),
        # 撮合涨幅单主链=竞价行；竞价行未出该段时试盘行承载
        trial_line=auction_trial_line(
            (trial or {}).get("row"),
            matched_elsewhere="竞价涨幅 " in (bid_line_txt or "")),
        bidding_series_line=_bidding_series_line_for(db, date, code, series_state,
                                                     matched_pct=matched_pct,
                                                     series=series_facts),
        peer_line=auction_trial_peer_line(trial_strength),
        limit_line=auction_limit_line(code),
        structure=structure_txt,
        seal_quality_line=prev_seal_txt,
        ladder_line=_auction_ladder_line(t1_row, prev_date),
        struct_anchor_line=struct_line,
        base_rate=auction_base_rate_line(base_rate_stats, bucket_badge=_bucket_badge),
        sector_judgment=sector_judgment_line(sector_judgment),
        theme_heat_line=theme_heat_line(theme_heat_entries_for_leaders(rows, heat_corpus)),
        gene_line=gene_txt,
        reason_line=limitup_reason_line(reason_entries),
        popularity_rank_line=popularity_txt,
        notice_count_line=notice_txt,
        regulatory_line=reg_line,
        lhb_facts_line=lhb_txt,
        evidence_block=block["text"])
    return {"docKind": DOC_KIND_LEADER, "row": row, "narrative": narrative,
            "evidence": block,
            # 结构锚档判档结果（落库字段与 structFacts 审计载荷的单一来源）
            "structAnchor": _anchor,
            # 六件套行结构化留痕（2026-11-19 投影层：供 rebuild 路径 A 精确换行）
            "bidLine": bid_line_txt,
            "bidLineState": _trio_line_state(lanes.get("bidTrioCensus") or {},
                                             lanes.get("bidTrio") or {}, [code],
                                             lanes.get("bidTrioState")),
            # 09:25 撮合涨幅（撮合冻结单主链，映射缺席=None），落库 auctionPct
            "auctionBidPct": matched_pct,
            "lhbState": _lhb_state_payload(lhb_facts, line_rendered=lhb_txt is not None),
            "regulatoryState": _regulatory_state(reg_corpus or {}, reg_entries),
            "corpusState": {"prevDate": prev_date, "bidLane": lanes.get("bidLane"),
                            "bidIn": code in bid_items, "bidSource": bid_source,
                            "bidLanePct": _fnum(bid_lane_pct),
                            # 撮合涨幅来源（终值三类，None=缺席）；bidLanePct 为
                            # 2103 池档快照列原值留痕，不作撮合值
                            "matchedPctSrc": matched_src,
                            "trialJJSource": (((trial or {}).get("row") or {}).get("jjSource")
                                              if isinstance((trial or {}).get("row"), dict)
                                              else None),
                            "matchedReady": matched_ready,
                            "bidSupplement": bid_supplement,
                            "bidSupplementItem": supplement_item,
                            "bidTrio": (lanes.get("bidTrio") or {}).get(code),
                            "basisState": basis_state,
                            "prevPool": pool_prev.get("degraded"),
                            "prevPoolCross": sealed_src,
                            "prevSealRendered": prev_seal_txt is not None,
                            "l2Date": block.get("l2Date"),
                            "l2FallbackUsed": block.get("l2FallbackUsed"),
                            # 龙虎榜/监管同伴计数（同伴条目非本股证据，叙事只留自身段；
                            # None=不可验证：facts 缺席 / 监管 lane 未成功）
                            "lhbPeerOnBoardN": lhb_peer_on_board_n,
                            "regulatoryPeerHitN": reg_peer_hit_n,
                            "lhbDate": prev_date,
                            "morningState": block.get("morningState"),
                            "morningDate": block.get("morningDate"),
                            "flashState": block.get("flashState"),
                            "flashDate": block.get("flashDate"),
                            "flashCoverage": block.get("flashCoverage"),
                            "articleState": block.get("articleState"),
                            "articleDate": block.get("articleDate"),
                            "articleCoverage": block.get("articleCoverage"),
                            "trialState": ({"state": "ok",
                                            "source": trial.get("source"),
                                            "fetchedAt": trial.get("fetchedAt"),
                                            "prevPercentCross": trial.get("prevPercentCross")}
                                           if trial else {"state": "contract_pending"}),
                            "mblState": mbl_state or None,
                            "seriesState": series_state or None},
            "chars": len(narrative), "estimatedTokens": estimate_tokens(len(narrative))}


def build_sector_one(db: Any, date: str, prev_date: str | None, board: str,
                     rows: list[dict], *, t1_rows: dict, pool_prev: dict,
                     lanes: dict, reason_corpus: dict, lhb_facts: dict | None,
                     market_line: str, base_rate_stats: dict | None,
                     push_entries: list[dict],
                     basis_map: dict | None = None, basis_state: str = "missing",
                     prev_cross: dict | None = None, reg_corpus: dict | None = None,
                     matched_pcts: dict | None = None,
                     matched_ready: bool = True) -> dict:
    """板块级投喂组装（深度/延续两题；板内入选股并列事实）。

    matched_pcts = 当日 09:25 撮合涨幅映射（个股档同款单主链）；映射缺席股
    竞价涨幅段缺席（不回退竞价池快照列）。matched_ready 同个股档。"""
    members = []
    for r in rows:
        code = str(r.get("code") or "")
        hit = (pool_prev.get("items") or {}).get(code) or {}
        members.append({"streak": (t1_rows.get(code) or {}).get("streak"),
                        "sealedPrev": _sealed_prev_cross(pool_prev, hit, prev_cross, code)[0]})
    bid_items = lanes.get("bid") or {}
    bid_entries = []
    for r in rows:
        _bi = bid_items.get(str(r.get("code")))
        if _bi is not None:
            # 撮合涨幅单主链：只写映射值，映射缺席置 None（段缺席，不回退池档快照列）
            _bi = {**_bi, "bidding_pct": (matched_pcts or {}).get(
                str(r.get("code") or "")[-6:])}
            _bi = {**_bi, "ratio_prev_vol": derive_bid_ratio_prev_vol(
                _bi, (basis_map or {}).get(str(r.get("code"))))}
        bid_entries.append({"label": str(r.get("name") or r.get("code")), "item": _bi})
    codes = [str(r.get("code")) for r in rows]
    bid_line_txt = auction_bid_line(bid_entries)
    lhb_codes, lhb_roles = _lhb_codes_roles(codes, [(c, "入选龙头") for c in codes])
    lhb_txt = lhb_line(lhb_facts, codes=lhb_codes, roles=lhb_roles) \
        if lhb_facts is not None else None
    if lhb_txt and prev_date:
        lhb_txt = lhb_txt.replace("龙虎榜：", f"龙虎榜（{prev_date} 榜单）：", 1)
    reg_entries = regulatory_entries_for_codes(lhb_codes, lhb_roles, reg_corpus or {})
    reg_line = regulatory_risk_line(reg_entries)
    block = digest.build_theme_evidence_block(
        db, board_name=board, date=date, leader_code=codes[0] if codes else "",
        sealed_codes=None, l2_fallback_date=prev_date, include_morning=True,
        include_flash=True, include_article=True)
    narrative = build_auction_sector_narrative(
        date=date, prev_date=prev_date, market_line=market_line,
        board=board,
        push_line=auction_push_line(push_entries, codes=codes),
        board_structure=auction_board_structure_line(members, prev_date=prev_date),
        bid_line=bid_line_txt,
        base_rate=auction_base_rate_line(base_rate_stats),
        reason_line=limitup_reason_line(reason_entries_for_leaders(rows, reason_corpus)),
        regulatory_line=reg_line,
        lhb_facts_line=lhb_txt,
        evidence_block=block["text"])
    return {"docKind": DOC_KIND_SECTOR, "rows": rows, "board": board,
            "narrative": narrative, "evidence": block,
            "bidLine": bid_line_txt,
            "bidLineState": _trio_line_state(lanes.get("bidTrioCensus") or {},
                                             lanes.get("bidTrio") or {}, codes,
                                             lanes.get("bidTrioState")),
            "lhbState": _lhb_state_payload(lhb_facts, line_rendered=lhb_txt is not None),
            "regulatoryState": _regulatory_state(reg_corpus or {}, reg_entries),
            "corpusState": {"prevDate": prev_date, "bidLane": lanes.get("bidLane"),
                            "bidIn": any(str(r.get("code") or "") in bid_items
                                         for r in rows),   # review 2026-11-13f：板块级=任一成员在榜
                            "basisState": basis_state,
                            "prevPool": pool_prev.get("degraded"), "lhbDate": prev_date,
                            "morningState": block.get("morningState"),
                            "morningDate": block.get("morningDate"),
                            "flashState": block.get("flashState"),
                            "flashDate": block.get("flashDate"),
                            "flashCoverage": block.get("flashCoverage"),
                            "articleState": block.get("articleState"),
                            "articleDate": block.get("articleDate"),
                            "articleCoverage": block.get("articleCoverage"),
                            "matchedReady": matched_ready},
            "chars": len(narrative), "estimatedTokens": estimate_tokens(len(narrative))}


def _archive_overwritten_doc(old: dict, *, archive_dir: Path | None = None) -> str | None:
    """覆写前旧档追加归档（每日 JSONL；单写者=label run，§1.2-1）。

    返回归档路径；失败 logger.exception 留痕返回 None（advisory，不阻塞打标）。
    并发前提：并行打标下同进程多线程追加用 _ARCHIVE_LOCK 串行保护
    （Windows O_APPEND 大字符串多次底层 write 非原子，可致 JSONL 行交错）；
    跨进程靠调度防重入。"""
    try:
        root = Path(archive_dir) if archive_dir is not None else OVERWRITE_ARCHIVE_DIR
        root.mkdir(parents=True, exist_ok=True)
        path = root / f"{old.get('tradingDate') or 'unknown'}.jsonl"
        line = json.dumps({"archivedAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
                           "collection": COLLECTION, "doc": old},
                          ensure_ascii=False,
                          default=lambda o: o.isoformat()
                          if isinstance(o, datetime) else str(o)) + "\n"
        with _ARCHIVE_LOCK:
            with open(path, "a", encoding="utf-8") as f:
                f.write(line)
        return str(path)
    except Exception:  # noqa: BLE001 — 归档失败不得连带阻断打标链路
        logger.exception("auction label 覆盖归档失败：%s", old.get("_id"))
        return None


def _label_one(db, col, date: str, built: dict, *,
               sample_origin: str = SAMPLE_ORIGIN_LIVE) -> tuple[bool, int]:
    """单条真实 jev 调用（唯一花 token 的路径）；按 docKind 分流题面子集。"""
    doc_kind = built.get("docKind", DOC_KIND_LEADER)
    questions = ({k: QUESTIONS_AUCTION_LEADER[k] for k in AUCTION_SECTOR_QUESTIONS}
                 if doc_kind == DOC_KIND_SECTOR else
                 {k: QUESTIONS_AUCTION_LEADER[k] for k in AUCTION_LEADER_QUESTIONS})
    narrative = built["narrative"]
    env, ms = _dispatch_jev(narrative, questions)
    parsed = parse_jev_response(env, ms, expected_keys=set(questions))
    raw_answers = parsed.get("answers")
    # 畸形响应守卫：answers 非 dict（list/None）或 dict 值非 dict（str/None/list）→
    # 过滤后供下游 .get 提取；原始值原样存 modelAnswers/responseRaw 审计（不丢真实输出）。
    answers_src = ({k: v for k, v in raw_answers.items() if isinstance(v, dict)}
                   if isinstance(raw_answers, dict) else {})
    answers, gate = apply_evidence_gate(answers_src, built.get("evidence") or {},
                                        keys=(("leader_catalyst_hardness",)
                                              if doc_kind == DOC_KIND_LEADER
                                              else tuple(questions)),
                                        prob_key="auction_leader_seal_today") \
        if parsed["ok"] else (answers_src, {"applied": False, "reason": None})
    # 证据门范围：个股档只强制催化硬度题，封板/形态/
    # 续板基础三题交模型按各自证据判（题材证据仅作封板题③背景）；板块档仍门两题。
    # 结构锚档判档结果（个股档专有；板块档一律 None）
    _sa = built.get("structAnchor") if doc_kind == DOC_KIND_LEADER else None
    _sa = _sa if isinstance(_sa, dict) else None
    seal = answers.get("auction_leader_seal_today") or {}
    hard = answers.get("leader_catalyst_hardness") or {}
    pshape = answers.get("auction_process_shape") or {}
    carry = answers.get("leader_carry_base") or {}
    depth = answers.get("theme_speculation_depth") or {}
    contn = answers.get("theme_continuation") or {}
    if doc_kind == DOC_KIND_SECTOR:
        rows = built.get("rows") or []
        if not rows:
            raise ValueError("_label_one: sector doc 缺 rows")
        doc = {"_id": f"{date}:board:{built['board']}", "origin": ORIGIN,
               "tradingDate": date, "docKind": DOC_KIND_SECTOR,
               "code": None, "name": None, "board": built["board"],
               "boardSources": sorted({str(r.get("boardSource")) for r in rows}),
               "segmentRows": [{"code": r.get("code"), "name": r.get("name"),
                                "pct": r.get("pct"),
                                "pushBoard": r.get("pushBoard"),
                                "sources": r.get("selectionSources")}
                               for r in rows]}
    else:
        row = built["row"]
        doc = {"_id": f"{date}:{row['code']}", "origin": ORIGIN, "tradingDate": date,
               "docKind": DOC_KIND_LEADER, "code": row["code"],
               "name": row.get("name"), "board": row.get("board"),
               "pushBoard": row.get("pushBoard"),
               "opportunityBoard": row.get("opportunityBoard"),
               "boardSource": row.get("boardSource"),
               "boardMapping": row.get("boardMapping"),
               "selectionSources": row.get("selectionSources") or [SOURCE_PUSH],
               "primarySource": row.get("primarySource")
               or primary_source(row.get("selectionSources")),
               # 混合来源降级披露（被剔来源清单；手动豁免路径行才有）
               "droppedSources": row.get("droppedSources"),
               "topicBoard": row.get("topicBoard"),
               "mblTabs": row.get("mblTabs"),
               # 逐源载荷（机会文章 title/note 等；旧档缺 → {}）
               "sourcePayload": row.get("sourcePayload") or {},
               # 试盘对比载荷（板内排位；读口/relay 徽章透传，旧档缺→None）
               "trialStrength": row.get("trialStrength"),
               # 竞价涨幅=bid 通道真竞价值（bidding_pct）；实时涨幅=推送芯片 pct。
               # 2026-11-14 修复：旧版把推送实时 pct 误存为 auctionPct（读口对历史档 join 兜底）
               "auctionPct": built.get("auctionBidPct"),
               "realtimePct": row.get("pct")}
    if master_mode():
        # 写入口归一：板块档成员=选股人群按板块分组（label_group 基准）；
        # masterVersion 与 sectorId 供跨档按实体关联（历史档不改写）
        doc["membershipBasis"] = "label_group"
        doc["masterVersion"] = resolver.registry(db).get("version")
        _rs = resolver.resolve_sector(str(doc.get("board") or ""), db)
        doc["sectorId"] = _rs["sectorId"] if _rs is not None else None
        doc["boardSystem"] = doc.get("boardSource") or "auction_board_map"
    doc.update({
        "ammoVersion": AMMO_VERSION_AUCTION_LEADER,
        "questionSetVersion": QUESTION_SET_VERSION_AUCTION_LEADER,
        "questionSetHash": QUESTION_SET_HASH_AUCTION_LEADER,
        "lhbState": built.get("lhbState"),
        "regulatoryState": built.get("regulatoryState"),
        "corpusState": built.get("corpusState"),
        "corpusFrozen": bool(built.get("corpusFrozen")),
        # 六件套行结构化字段（2026-11-19 投影层；旧档缺→None，rebuild 路径 B fallback）
        "bidLine": built.get("bidLine"),
        "bidLineState": built.get("bidLineState"),
        "auctionPushState": built.get("auctionPushState"),
        "sectorJudgmentState": (built.get("sectorJudgmentState")
                                if doc_kind == DOC_KIND_LEADER else None),
        "evidenceState": built["evidence"]["state"],
        "evidenceMissing": bool((built.get("evidence") or {}).get("evidenceMissing")),
        "evidenceMissingReason": (built.get("evidence") or {}).get("evidenceMissingReason"),
        "evidenceEventTitles": [e.get("title") for e in built["evidence"].get("events") or []],
        "evidenceNewsTitles": [n.get("title") for n in built["evidence"].get("news") or []],
        # 2026-11-18：日历命中镜像（「无匹配」占位行撤出叙事，随题材同批）
        "evidenceCalendarTitles": [e.get("brief") for e in built["evidence"].get("calendar") or []],
        # 事件列证据三徽章（复刻题材龙头 tlRowHtml evid；读口透传，旧档缺→fail-visible）
        "evidenceIndustry": (built["evidence"].get("industry") or {}).get("name"),
        "evidenceBoardResolved": bool(built["evidence"].get("boardResolved")),
        "evidenceKwordTags": list(built["evidence"].get("kwordTags") or []),
        "narrative": narrative, "questionsRaw": questions,
        "answers": answers, "modelAnswers": raw_answers, "gate": gate,
        "auctionSealToday": seal.get("choice") if doc_kind == DOC_KIND_LEADER else None,
        "auctionSealProbabilities": seal.get("probabilities") if doc_kind == DOC_KIND_LEADER else None,
        "leaderCatalystHardness": hard.get("choice") if doc_kind == DOC_KIND_LEADER else None,
        "auctionProcessShape": pshape.get("choice") if doc_kind == DOC_KIND_LEADER else None,
        "auctionProcessShapeProbabilities": pshape.get("probabilities") if doc_kind == DOC_KIND_LEADER else None,
        "leaderCarryBase": carry.get("choice") if doc_kind == DOC_KIND_LEADER else None,
        # 档位×形态方向审计：现行题集不按形态方向审计（恒 None）；历史代际档由读口
        # 对无落库值的档即时回算
        "sealShapeMismatch": None,
        # 封板档位审计（随每次判答重算，不入冻结清单；板块档一律 None）：
        # gap=判答档−锚档档序；prohibition=是否触锚档禁令；moveSupported=移档是否有
        # ≥2 条同向清单证据；shapeRuleMismatch=形态判答与程序两轴读数是否相左
        "sealAnchorGap": None if doc_kind != DOC_KIND_LEADER else seal_anchor_gap(
            seal.get("choice"), (_sa or {}).get("level")),
        "sealAnchorProhibition": None if doc_kind != DOC_KIND_LEADER else seal_anchor_prohibition(
            seal.get("choice"), (_sa or {}).get("level")),
        "sealMoveSupported": None if doc_kind != DOC_KIND_LEADER else seal_move_supported(
            seal.get("choice"), (_sa or {}).get("level"), _sa),
        "shapeRuleMismatch": None if doc_kind != DOC_KIND_LEADER else shape_rule_mismatch(
            pshape.get("choice"), _sa),
        # 结构锚档（程序直算，撮合截面事实；板块档一律 None）：
        # structFacts=判档完整载荷（两轴/在池/活跃四项/微调证据读数）供审计
        "structAnchorLevel": (_sa or {}).get("level"),
        "structAnchorRate": (_sa or {}).get("rate"),
        "structAnchorN": (_sa or {}).get("n"),
        "structInPool": (_sa or {}).get("inPool"),
        "structT1Active": (_sa or {}).get("t1Active"),
        "structFadeKnown": (_sa or {}).get("fadeKnown"),
        "shapeRule": (_sa or {}).get("shapeRule"),
        "structAnchorState": (_sa or {}).get("anchorState"),
        "structFacts": _sa,
        "sectorJudgmentSnapshot": built.get("sectorJudgmentSnapshot"),

        "themeSpeculationDepth": depth.get("choice") if doc_kind == DOC_KIND_SECTOR else None,
        "themeContinuation": contn.get("choice") if doc_kind == DOC_KIND_SECTOR else None,
        "status": "ok" if parsed["ok"] else "degraded",
        "model": parsed.get("model"), "usage": parsed.get("usage"), "latencyMs": ms,
        "errorCode": parsed.get("errorCode"), "errorDetail": parsed.get("errorDetail"),
        "responseRaw": None if parsed["ok"] else env,
        "computedAt": time.strftime("%Y-%m-%dT%H:%M:%S")
        + ".%03d" % (int(time.time() * 1000) % 1000),
        "sampleOrigin": sample_origin,
        # 结局留空：当日收盘后由结算链回填（防 look-ahead）；重跑重建原样带走
        "outcomeSealedToday": None,
    })
    old = col.find_one({"_id": doc["_id"]}) or {}
    if old:
        arc_path = _archive_overwritten_doc(old)
        if arc_path:
            logger.info("auction label 覆盖归档：%s → %s", old.get("_id"), arc_path)
    for k, v in old.items():
        if k.startswith("outcome"):
            doc[k] = v
    # 冻结重跑（叙事原样复用）承接重建留痕：被复用叙事可能已是盘后重建形态，
    # 其晨间原文与重建时间/原因不可随整档覆写丢失；非冻结重跑叙事从头重建
    # （新档=模型所见），重建标记归零不承接
    if built.get("corpusFrozen"):
        for k in ("narrativeMorning", "bidLineMorning", "rebuiltAt", "rebuildReason"):
            if k in old:
                doc[k] = old[k]
    # 2026-11-18 bug 修复（广百案审计）：判答回写 built——run() 板块标注循环
    # 以 b.get("answers") 收集板块判答供龙头注入；此前不回写 → 恒 {} → 首跑
    # 龙头叙事板块判定行全链悬空（sectorJudgmentState 恒 sector_missing）。
    built["answers"] = answers
    col.replace_one({"_id": doc["_id"]}, doc, upsert=True)
    from backend.analysis.hotlist.jev_driver_ammo import _usage_tokens
    return bool(parsed["ok"]), _usage_tokens(parsed.get("usage"))


# ── 并行取数相（2026-11-19 用户裁决 1+2 的现行形态）──
# 旧串行链实测：09:26 槽 → roster HTTP ≈16s → T-1 DB bundle/basis/腾讯串行 ≈120s。
# 现：T-1 DB bundle 线程在 run 入口即启动与 roster HTTP 并行；basis 与腾讯榜外补源
# 并行。原 MBL 审计线程（睡到冻结下界后直采归档）已整体移出 run：run 不等待不采集
# （join 预算取消，用户裁决），归档由采集器 09:26:00 独立槽完成
# （schedule.run_auction_bidding_audit_once）；下界依据=撮合后逐股公布完成实测
# 上界 09:25:50（2026-11-19 kpl_auction_matched 净额最晚股到齐，额/换手 ~09:25:13
# 起分批）+ 10s 余量；更早帧仍盘前虚拟态。timings 逐相耗时进返回态。


def _basis_worker(date: str, codes: list, holder: dict) -> None:
    """竞昨比原料线程（内部已并发+12h 缓存）；与腾讯榜外补源并行。"""
    try:
        bp = get_daban_prev_day_basis(date, codes)
        holder["basis"] = bp.get("basis") or {}
        holder["state"] = "ok" if holder["basis"] else "missing"
    except Exception as exc:  # noqa: BLE001 — 原料失败不阻断投喂（竞昨比缺席）
        holder["state"] = f"fetch_failed:{exc}"


def _prev_context_bundle(db: Any, date: str, prev_dates: list,
                         dataset_id: str, holder: dict) -> None:
    """T-1 语料/池/交叉源/lanes 纯 DB bundle（与 roster HTTP 并行；原串行块原样移入）。"""
    from backend.operations.jev_label_jiuyan import market_facts_line
    prev_date = prev_dates[-1] if prev_dates else None
    lhb_thread = None
    if prev_date:
        lhb_thread = threading.Thread(target=_lhb_worker, args=(prev_date, holder),
                                      daemon=True)
        lhb_thread.start()
    try:
        holder["bctx"] = ABM.load_board_context(db, prev_date)
        holder["market_line"] = (market_facts_line(db, prev_date, dataset_id)
                                 if prev_date else None)
        t1_rows: dict[str, dict] = {}
        if prev_date:
            t1_all, _meta = day_leader_rows(db, prev_date, dataset_id,
                                            prev_date=prev_dates[-2] if len(prev_dates) > 1 else None,
                                            space_mode=True, pool_dates=prev_dates)
            for r in t1_all or []:
                t1_rows[str(r.get("code"))] = r
        holder["t1_rows"] = t1_rows
        holder["pool_prev"] = (fetch_pool_quality(db, prev_date) if prev_date
                               else {"items": {}, "degraded": "no_prev_date"})
        # P1 交叉源（2026-11-14b）：韭研+THS 封板二分（纯 DB 读零外呼）
        prev_cross: dict = {"sealed": None, "info": {}, "state": "no_prev_date"}
        streak_map: dict = {}
        if prev_date:
            try:
                _s, _i, _m = sealed_and_info(db, prev_date)
                prev_cross = {"sealed": _s, "info": _i,
                              "state": "ok" if _s is not None else "ths_missing"}
            except Exception as exc:  # noqa: BLE001 — 交叉源失败不阻断投喂
                prev_cross = {"sealed": None, "info": {}, "state": f"fetch_failed:{exc}"}
            try:
                streak_map = jiuyan_streak_map(db, prev_date) or {}
            except Exception:  # noqa: BLE001 — 连板补全失败不阻断（streak 缺位省略）
                streak_map = {}
        holder["prev_cross"] = prev_cross
        holder["streak_map"] = streak_map
        holder["lanes"] = fetch_daban_lanes(db, date)
        # 龙虎榜事实（T−1 外呼，秒级）独立线程取回，与 T−1 日线/池档库读并行，
        # 不占 join 后主线程串行段
        if lhb_thread is not None:
            lhb_thread.join()
    except Exception as exc:  # noqa: BLE001 — bundle 意外异常结构化上抛（run join 后 raise）
        holder["error"] = f"prev_context_bundle_failed:{type(exc).__name__}: {exc}"


def _lhb_worker(prev_date: str, holder: dict) -> None:
    """龙虎榜事实线程（T−1 榜单）：失败结构化降级不抛（fail-visible 不阻断投喂）。"""
    try:
        holder["lhb_facts"] = collect_lhb_facts(prev_date)
    except Exception as exc:  # noqa: BLE001 — fail-visible 不阻断投喂
        holder["lhb_facts"] = {"ok": False, "degraded": True,
                               "reason": f"fetch_failed: {exc}"}


# 叙事构建并发度：板块档/个股档组装为纯库读 + 文本拼装（零网络零模型），逐档独立。
_BUILD_CONCURRENCY = 4


def _build_pool(jobs: list[Any]) -> list[dict]:
    """叙事构建有界并发：jobs=[callable]（已绑定参数），返回与 jobs 同序的构建产物；
    单档异常原样上抛（与串行构建同语义）。"""
    if len(jobs) <= 1:
        return [job() for job in jobs]
    with ThreadPoolExecutor(max_workers=min(_BUILD_CONCURRENCY, len(jobs))) as ex:
        return list(ex.map(lambda job: job(), jobs))


# ── 派发并发（2026-11-24 延迟优化）────────────────────────────────────
# 背景：_with_retry 退避（2+5+15+30s 睡眠）+调用 ≈54-78s/doc，串行 22 doc
# 在通道故障日拖过当时 09:35 窗上界（11-23 实测：6 板块×78s→整日 abandoned
# 弃标、龙头 0 档）；健康日 22 发串行也 ≈1min。并发派发不增 token（按调用
# 计费），有界默认 12。单 doc 异常隔离（11-24 实测：run1 个股相一崩全 run
# 弃→run2 重启烧 6min，且失败证据被 run_state 单槽覆写）。
# 上限 16 依据 typesafe 官方限流（组织级 100k tok/s + 80 req/s，docs.typesafe.ai
# models §Rate limits）：单发 ≈6k tok、单发延迟 ≈1.4s，并发 16 峰值占用
# ≈70k tok/s、≈11 req/s，余量充足不触发 429。
# 派发硬截止 09:30（2026-11-24 裁决）已拆除（2026-11-30 用户裁决：修复后
# 正常日 ~09:27 前完成、异常日宁产不弃，越线档以 computedAt 自然披露；
# 竞价数据面腾讯补源仅窗内、试盘池门禁 09:26:00 冻结，盘后派发无现价污染面）。
_LABEL_CONCURRENCY_ENV = "AUCTION_LEADER_LABEL_CONCURRENCY"
_LABEL_CONCURRENCY_DEFAULT = 12
_LABEL_CONCURRENCY_MAX = 16
# 覆写归档 JSONL 追加锁：并行打标下多线程追加同日 JSONL，Windows O_APPEND 大 write
# 非原子可致行交错，锁保护审计档完整。
_ARCHIVE_LOCK = threading.Lock()


def _label_concurrency() -> int:
    try:
        n = int(os.environ.get(_LABEL_CONCURRENCY_ENV, "") or _LABEL_CONCURRENCY_DEFAULT)
    except ValueError:
        n = _LABEL_CONCURRENCY_DEFAULT
    return max(1, min(n, _LABEL_CONCURRENCY_MAX))


def _label_pipeline(db, col, date: str, built_sectors: list[dict],
                    built_leaders: list[dict], sample_origin: str,
                    errors: dict[str, str] | None = None, *,
                    sector_answers: dict[str, dict],
                    inject: Any) -> dict:
    """板块→个股流水线派发（单池有界并发，全局并发帽共用）：板块档先派；
    板块档不涉入的个股即时派发；涉入个股按板等该板块档派发完成——判答 ok
    注入判答行后再派发，非 ok 按 sector_missing 剖行（与先板块后个股串行
    同语义）。单 doc 异常隔离留痕继续（degraded 计数，run 不弃）；errors：
    异常身份 {code/board: "ExcType: msg"} 随 run 结果落 attemptHistory——
    子进程 stderr 在 returncode=0 时被调度层丢弃，异常身份进 DB 后不依赖
    日志即可归因。返回计数与两相窗口耗时（两窗重叠，audit 用）。"""
    empty = {"okN": 0, "degradedN": 0, "tokens": 0, "leaderOkN": 0,
             "leaderDispatchedN": 0, "sectorLabelS": 0.0, "leaderLabelS": 0.0}
    if not built_sectors and not built_leaders:
        return empty
    agg = {"ok": 0, "degraded": 0, "tokens": 0, "leader_ok": 0, "leader_n": 0}
    agg_lock = threading.Lock()

    def _one(b: dict, is_leader: bool) -> None:
        try:
            ok, tk = _label_one(db, col, date, b, sample_origin=sample_origin)
        except Exception as exc:
            traceback.print_exc()
            if errors is not None:
                key = str((b.get("row") or {}).get("code")
                          or b.get("board") or f"?")
                errors[key] = f"{type(exc).__name__}: {exc}"[:300]
            ok, tk = False, 0
        with agg_lock:
            agg["ok"] += 1 if ok else 0
            agg["degraded"] += 0 if ok else 1
            agg["tokens"] += tk
            if is_leader:
                agg["leader_n"] += 1
                agg["leader_ok"] += 1 if ok else 0
        if not is_leader and ok:
            sector_answers[str(b["board"])] = b.get("answers") or {}

    t0p = time.monotonic()
    pending_boards = {str(b["board"]) for b in built_sectors}
    sector_futs: dict[Any, dict] = {}
    leader_futs: list[Any] = []
    groups: dict[str, list[dict]] = {}
    with ThreadPoolExecutor(max_workers=max(1, _label_concurrency())) as ex:
        for b in built_sectors:
            sector_futs[ex.submit(_one, b, False)] = b
        for b in built_leaders:
            board = str((b.get("row") or {}).get("board") or "未归属")
            if board in pending_boards:
                groups.setdefault(board, []).append(b)
            else:
                # 板块档缺席（未归属/非涨停分组板/重跑跳过）：判答行注入即时终判，
                # 不等板块相（原串行同语义，只是不再排队在板块相后）
                inject(b, sector_answers.get(board))
                leader_futs.append(ex.submit(_one, b, True))
        remaining = set(sector_futs)
        while remaining:
            done, remaining = cf_wait(remaining, return_when=FIRST_COMPLETED)
            for f in done:
                for lb in groups.pop(str(sector_futs[f]["board"]), []):
                    inject(lb, sector_answers.get(str(sector_futs[f]["board"])))
                    leader_futs.append(ex.submit(_one, lb, True))
        sector_s = round(time.monotonic() - t0p, 2)
        if leader_futs:
            cf_wait(leader_futs)
    return {**empty, "okN": agg["ok"], "degradedN": agg["degraded"],
            "tokens": agg["tokens"], "leaderOkN": agg["leader_ok"],
            "leaderDispatchedN": agg["leader_n"],
            "sectorLabelS": sector_s,
            "leaderLabelS": round(time.monotonic() - t0p, 2)}


def run(date: str, *, dry_run: bool = False, confirm_budget: bool = False,
        max_leaders: int | None = None, force: bool = False,
        codes: set[str] | None = None, dataset_id: str = DEFAULT_DATASET_ID,
        sample_origin: str | None = None) -> dict:
    """当日晨间投喂主流程入口（跨进程互斥锁包装）。

    真实开火路径（confirm_budget）与非 dry 写路径先抢 Redis 实例锁
    `auction-leader-label`（晨跑 / pick 即时打标 / rerun 共用一把，防并发双写
    冻结档与覆盖归档）；抢不到 → {ok: False, busy: True, skippedReason:
    "run_busy"} 结构化返回，调用方（pick 路由/调度重试）择机重入。
    dry_run 零副作用不进锁。锁 TTL 960s 覆盖子进程 900s 超时 + 余量；
    Redis 不可用 fail-open（不阻断晨跑，本地互斥由调度防重入承担）。
    """
    if dry_run:
        return _run_impl(date, dry_run=True, confirm_budget=confirm_budget,
                         max_leaders=max_leaders, force=force, codes=codes,
                         dataset_id=dataset_id, sample_origin=sample_origin)
    lock: Any | None = None
    try:
        lock = _acquire_run_lock()
        if lock is None:
            return {"ok": False, "date": date, "busy": True,
                    "skippedReason": "run_busy", "leaders": 0,
                    "questionSetVersion": QUESTION_SET_VERSION_AUCTION_LEADER}
        return _run_impl(date, dry_run=False, confirm_budget=confirm_budget,
                         max_leaders=max_leaders, force=force, codes=codes,
                         dataset_id=dataset_id, sample_origin=sample_origin)
    finally:
        if lock is not None:
            try:
                lock.release()
            except Exception:  # noqa: BLE001 — 释放失败留痕（TTL 兜底过期）
                logger.exception("auction leader run lock release failed")


def _run_impl(date: str, *, dry_run: bool = False, confirm_budget: bool = False,
              max_leaders: int | None = None, force: bool = False,
              codes: set[str] | None = None, dataset_id: str = DEFAULT_DATASET_ID,
              sample_origin: str | None = None) -> dict:
    """当日晨间投喂主流程。dry_run 全程零 jev 调用零写入（含不补拉直播/不写归档）。

    sample_origin 缺省自动裁决：当日=live、历史日=backfill（防事后补跑混入 live 锚人群）；
    显式传入（rerun 路由保留原 origin）优先。
    """
    db = _db()
    # 撮合终值档就绪（与晨跑槽就绪屏障同一判据）：档缺席=当日叙事无竞价涨幅段、
    # 降级产出（corpusState.matchedReady/run 结果透传）
    matched_ready = auction_matched_ready(db, date)
    if sample_origin is None:
        sample_origin = (SAMPLE_ORIGIN_LIVE if date == time.strftime("%Y-%m-%d")
                         else SAMPLE_ORIGIN_BACKFILL)
    # 并行取数相：T-1 DB bundle 线程入口即启动，与 roster HTTP 并行
    # （MBL 审计直采已移交采集器 09:26 槽，run 无审计线程不等待不采集）；
    # dry_run 零外呼零写入（bundle 纯 DB 读保留）。
    _t0 = time.monotonic()
    timings: dict = {}
    prev_dates = trading_dates_before(db, date, 2, dataset_id)
    prev_date = prev_dates[-1] if prev_dates else None
    ctx_holder: dict = {}
    ctx_thread = threading.Thread(target=_prev_context_bundle,
                                  args=(db, date, prev_dates, dataset_id, ctx_holder),
                                  daemon=True)
    ctx_thread.start()
    _ts = time.monotonic()
    # 直播源投影（晨间补归档单点；HTTP 预算 = 晨跑 1 次 + 盘中补归档重试 1 次）：
    # 人群并集（直播 provider 纯读）与语料推送行共用一份投影；缺席不阻断选股
    # （其余源照跑），只降级叙事推送行。rosterMeta（source/reason/pushState，含
    # 补归档失败异常名）随 run 级 result 与个股档 auctionPushState 落库，晨间取数
    # 失败在 run_state/档级审计面可见，不再只留在被子进程吞掉的 stderr。
    push, push_meta = roster_for(db, date, fetch_missing=not dry_run)
    timings["roster_s"] = round(time.monotonic() - _ts, 2)
    if push is None and not dry_run:
        print(f"{date} 直播源缺席（{(push_meta or {}).get('reason') or 'unknown'}）"
              "——推送行缺席披露，直播源人群缺席")
    # 试盘行（2026-11-17 正名，用户裁决）：**主链 = KPL socket 官方推送序列**
    # （pid=8 竞价池实时页，trial_rows_from_series 即官方序列的试盘行加工层）。
    # 多源后试盘行不再是选股源：手动源人群宇宙（picks×试盘行）与同板试盘对比
    # 载荷共用一份派生行；纯库读，dry-run 亦可用。
    _ts = time.monotonic()
    try:
        derived_rows, derived_state = derive_trial_rows_from_series(db, date)
    except Exception as exc:  # noqa: BLE001 派生失败不阻断（fail-visible 留痕）
        derived_rows, derived_state = {}, {"state": f"derive_failed:{type(exc).__name__}"}
    # 撮合读数终值来源门控（单一收口）：非终值来源行（tencent_live/series_last/
    # 来源缺位）撮合三读数置 None、过程字段保留；池门/同板对比/叙事/映射统一
    # 消费门控行，撮合值只认终值来源（mbl_terminal/tencent_open）
    derived_rows = terminal_match_view(derived_rows)
    timings["derive_s"] = round(time.monotonic() - _ts, 2)
    trial_state: dict = {"state": "skipped_dry_run" if dry_run else "skipped_out_of_window"}
    trial_rows: dict = {}
    if derived_rows:
        trial_rows = derived_rows
        trial_state = derived_state
    elif str(derived_state.get("state") or "").startswith("derive_failed"):
        trial_state = derived_state   # 派生异常留痕不丢（无回退后唯一审计面）
    # 2026-11-13 用户裁决（二次修订）：板块归属取 jiuyan 打标链 **T−1 涨停分组**
    # 板块名（产业树成分反查映射不上，作废）；无命中回退推送概念 + boardSource 留痕
    _ts = time.monotonic()
    ctx_thread.join()   # bundle 为必需输入，无预算上限（耗时进 timings 披露）
    timings["prev_ctx_wait_s"] = round(time.monotonic() - _ts, 2)
    if ctx_holder.get("error"):
        raise RuntimeError(ctx_holder["error"])
    bctx = ctx_holder["bctx"]
    market_line = ctx_holder["market_line"]
    t1_rows = ctx_holder["t1_rows"]
    pool_prev = ctx_holder["pool_prev"]
    prev_cross = ctx_holder["prev_cross"]
    streak_map = ctx_holder["streak_map"]
    lanes = ctx_holder["lanes"]
    # KPL 题材库兜底上下文：纯库读零外呼；读口不可用 → 兜底跳过、kplState
    # 留痕不阻断人群；同日主板块标签取试盘行 bk_name 首段。
    try:
        from backend.services.kpl_daban_archiver import load_theme_library
        kpl_library = load_theme_library(db)
    except Exception as exc:   # noqa: BLE001 — 读口异常折叠为不可用态
        kpl_library = {"ok": False, "reason": f"read_error:{type(exc).__name__}"}
    try:
        from backend.operations import kpl_theme_store as _KTS
        kpl_kwords = {str(n.get("kword") or "").strip()
                      for n in _KTS.get_news_items(db, date=date,
                                                   include_past_recent=3,
                                                   window_days=0) if n.get("kword")}
        kpl_news_ok = True
    except Exception:          # noqa: BLE001 — 新闻标签读失败仅降级第③级活跃判定
        kpl_kwords = set()
        kpl_news_ok = False
    kpl_ctx = ABM.build_kpl_context(
        library=kpl_library,
        t1_names=(bctx.get("groupN") or {}).keys(),
        kwords=kpl_kwords,
        labels={str(c)[-6:]: (t or {}).get("bk_name")
                for c, t in (trial_rows or {}).items() if (t or {}).get("bk_name")},
        news_ok=kpl_news_ok)
    forced_outside: list[str] | None = None
    # ── 人群相（多源注册表，2026-11-30 用户裁决）：手动/直播/机会并集 ──
    # C 冻结人群（2026-11-19 裁决 D3）：冻结命中 → 冻结 rows 为人群（板籍/来源/
    # 对比载荷快照原样，不重算并集）；codes 请求含冻结外 code → 注册表按 codes
    # 现算补入（不写冻结档，selection.extendedCodes 披露）。全日 force（无 codes）
    # 绕过冻结有意重建；dry_run 不读不写。
    frozen_doc: dict | None = None
    freeze_state: dict = {"state": "skipped_dry_run" if dry_run else "absent"}
    if not dry_run and (not force or codes):
        frozen_doc, freeze_state = load_frozen_selection(db, date)
    selection: dict = {}
    population_rows: list[dict] = []
    rows: list[dict] = []
    source_states: dict = {}
    reg_ctx = {"trial_rows": trial_rows, "dry_run": dry_run,
               "prev_dates": prev_dates}
    if frozen_doc is not None:
        frozen_rows = [dict(r) for r in (frozen_doc.get("rows") or [])]
        selection = {**(frozen_doc.get("selection") or {}),
                     "selectionFrozen": True, "frozenAt": frozen_doc.get("frozenAt")}
        source_states = dict((frozen_doc.get("selection") or {}).get("sourceStates") or {})
        population_rows = list(frozen_rows)
        if codes:
            rows = [r for r in frozen_rows if r["code"] in codes]
            outside = sorted(set(codes) - {r["code"] for r in rows})
            if outside:
                extra_raw, extra_states = collect_population(
                    db, date, ctx=reg_ctx, codes=set(outside))
                extra_rows = _resolve_population_rows(db, extra_raw, bctx, prev_date,
                                          trial_rows=trial_rows, kpl=kpl_ctx)
                # 扩展行过当日 MBL 池门禁（受门禁源须入池过；手动源豁免）：
                # 被剔者只披露不投喂；冻结人群已在冻结前过门，不重判
                _kept_x, _exc_x, _meta_x = apply_trial_gate(
                    extra_rows, load_trial_pool(db, date))
                # 扩展门禁披露嵌套在冻结档原披露下（原 excluded 保留可见，
                # 扩展人群被剔名单在 trialGate.extended.excluded）
                selection["trialGate"] = {
                    **(selection.get("trialGate") or {}),
                    "extended": _meta_x, "scope": "extended_codes"}
                extra_rows = _kept_x
                population_rows = population_rows + extra_rows
                rows = rows + extra_rows
                selection["extendedCodes"] = outside
                selection["extendedStates"] = extra_states
                # 扩展行落档 corpusState.sourceStates 取当场逐源态（旧冻结态仅
                # 覆盖冻结人群；合并以当场为准，缺源如实披露）
                source_states = {**source_states, **extra_states}
        else:
            rows = list(frozen_rows)
            # 冻结命中全日跑收尾补投（与 fresh 分支同语义）：picks − 冻结人群
            # → codes 限定收集即时入列（不写冻结档；pick 路由 pending 的
            # 「交晨跑/重试自愈」承诺由本分支承接，防补投缺口）
            pick_codes_f = sorted({str(p.get("code") or "")[-6:]
                                   for p in load_picks(db, date)}
                                  - {r["code"] for r in rows})
            if pick_codes_f:
                mraw_f, mstates_f = collect_population(db, date, ctx=reg_ctx,
                                                       codes=set(pick_codes_f))
                manual_rows_f = _resolve_population_rows(db, mraw_f, bctx, prev_date,
                                          trial_rows=trial_rows, kpl=kpl_ctx)
                population_rows = population_rows + manual_rows_f
                rows = rows + manual_rows_f
                selection["manualPicks"] = pick_codes_f
                selection["manualStates"] = mstates_f
                source_states = {**source_states, **mstates_f}
    else:
        raw_rows, source_states = collect_population(db, date, ctx=reg_ctx)
        auto_rows: list[dict] = []
        if raw_rows:
            auto_rows = _resolve_population_rows(db, raw_rows, bctx, prev_date,
                                      trial_rows=trial_rows, kpl=kpl_ctx)
        # 手动补投（全量跑收尾语义）：picks − auto 人群 → codes 限定收集即时入列
        # （manual 源 kind=manual 仅 codes 给出时参与；不进冻结档，单写者=pick 路由；
        # auto 源全缺席日 picks 仍独立成人群——三源之一，不因其余源缺席被吞）
        pick_codes = sorted({str(p.get("code") or "")[-6:]
                             for p in (load_picks(db, date) if not dry_run else [])}
                            - {r["code"] for r in auto_rows})
        manual_rows: list[dict] = []
        if pick_codes:
            mraw, mstates = collect_population(db, date, ctx=reg_ctx,
                                               codes=set(pick_codes))
            manual_rows = _resolve_population_rows(db, mraw, bctx, prev_date,
                                   trial_rows=trial_rows, kpl=kpl_ctx)
            selection["manualPicks"] = pick_codes
            selection["manualStates"] = mstates
        if not raw_rows and not manual_rows:
            # 三注册源整缺席且 picks 无可入列（fail-visible；缺席不冻结——瞬态缺档重试自愈）
            timings["total_s"] = round(time.monotonic() - _t0, 2)
            return {"ok": True, "date": date, "timings": timings, "leaders": 0,
                    "skippedReason": "selection_absent",
                    "selection": {"sourceStates": source_states},
                    "sourceStates": source_states,
                    "selectionFrozen": False, "freezeState": freeze_state,
                    **({"dryRun": True} if dry_run else {})}
        population_rows = auto_rows + manual_rows
        rows = list(population_rows)
        if codes:
            rows = [r for r in rows if r["code"] in codes]
        # 人群构成披露 + C 冻结快照（首跑即冻结，先于 jev 叙事标注；只含 auto
        # 人群；force/load_failed/codes 不覆写，单写者=label run 全日跑）。
        # 零 auto 人群日不冻结（picks 补投名单独立单写者，重试自愈 auto 源）。
        selection["sources"] = {}
        for r in auto_rows:
            for s in r.get("selectionSources") or []:
                selection["sources"][s] = selection["sources"].get(s, 0) + 1
        selection["unionN"] = len(auto_rows)
        selection["sourceStates"] = source_states
        # C 冻结后移至 MBL 门禁之后（2026-12-03 裁决：冻结档=门禁后人群快照，
        # 被剔者不入档）；此处只记资格，落库在门禁后统一执行
        should_freeze = (codes is None and not dry_run and not force
                         and bool(auto_rows)
                         and freeze_state.get("state") == "absent")
        auto_codes = {r["code"] for r in auto_rows}
    # 同板试盘对比载荷（板内排位单源，无资格门）：新式行（无 trialStrength）
    # 补载荷；历史冻结档 trialStrength 快照原样（不重算）；冻结时缺席的载荷
    # 重试按当时库值自愈补齐
    need_peer = [r for r in population_rows
                 if r.get("trialStrength") is None
                 and str(r.get("code")) in trial_rows]
    peer_map = _trial_peer_payloads(db, date, trial_rows, need_peer, prev_date)
    for r in population_rows:
        if r.get("trialStrength") is None and peer_map.get(str(r.get("code"))):
            r["trialStrength"] = peer_map[str(r.get("code"))]
    rows.sort(key=lambda r: (str(r.get("board") or ""), str(r.get("code"))))
    if force and codes:
        # C：force 不受冻结限制；未命中人群的 code 如实披露
        have = {r["code"] for r in rows}
        forced_outside = sorted(c for c in codes if c not in have)
    if not rows:
        return {"ok": True, "date": date, "timings": timings, "leaders": 0,
                "skippedReason": "no_leaders", "selection": selection,
                "sourceStates": source_states,
                "matchedReady": matched_ready,
                "selectionFrozen": frozen_doc is not None,
                "freezeState": freeze_state, "forcedOutsideSelection": forced_outside}
    # 竞昨比原料（腾讯日K，按日 12h 缓存与页面共享；≤入选股数/日、
    # 单股失败 10min 退避——红线 9 预算见 vA2 预登记 §6）；dry-run 零外呼
    basis_holder: dict = {}
    basis_thread = None
    if not dry_run:
        basis_thread = threading.Thread(target=_basis_worker,
                                        args=(date, [r["code"] for r in rows], basis_holder),
                                        daemon=True)
        basis_thread.start()
    # 竞价榜外补源（2026-11-13 用户裁决：KPL 竞价榜非全市场）：腾讯竞价快照，
    # 仅 09:25–09:30 窗口、仅榜外缺码、单条批量 URL；失败不阻断（榜外照旧缺席）
    bid_items = lanes.get("bid") or {}
    bid_supplement = "skipped_dry_run" if dry_run else "skipped_out_of_window"
    sup_items: dict = {}
    _ts = time.monotonic()
    if not dry_run and _in_auction_window():
        missing = [r["code"] for r in rows if r["code"] not in bid_items]
        if missing:
            try:
                sup = get_auction_snapshot_tencent(missing)
                sup_items = dict(sup.get("items") or {})
                for c, it in sup_items.items():
                    bid_items[c] = it
                bid_supplement = "tencent_auction" if sup.get("items") else "sup_missing"
            except Exception as exc:   # noqa: BLE001 补源失败不阻断
                bid_supplement = f"fetch_failed:{exc}"
    timings["tencent_s"] = round(time.monotonic() - _ts, 2)
    if bid_items:
        lanes["bid"] = bid_items   # 写回（lanes 假件可能无 bid 键：保证注入传播）
    # 09:25 撮合涨幅终值映射（一轮内共用，唯一取值实现）：(a) 撮合档 rows →
    # (b) 撮合档 supplement_rows → (c) 竞价窗腾讯补源 → 终值来源试盘行，按优先级
    # 取首个命中；个股/板块叙事竞价行「竞价涨幅」与同板竞价对比逐股取值，映射
    # 缺席即缺席（不回退竞价池快照列）
    matched_pcts, matched_srcs = matched_pcts_for_date(
        db, date, trial_rows=trial_rows, bid_supplement_items=sup_items)
    basis_map: dict = {}
    basis_state = "dry_run_skipped" if dry_run else "missing"
    if basis_thread is not None:
        _ts = time.monotonic()
        basis_thread.join()
        timings["basis_wait_s"] = round(time.monotonic() - _ts, 2)
        basis_map = basis_holder.get("basis") or {}
        basis_state = basis_holder.get("state") or "missing"
    # 试盘源（2026-11-17 正名，用户裁决）：**主链 = KPL socket 官方推送序列**
    # （pid=8 竞价池实时页，下方 trial_rows_from_series 即官方序列的试盘行加工层，
    # 主链一环）。WzsLinker（第三方非官方代理，11-16 实证故障）**已退役出链**：
    # 判据链零依赖；auction_trial_raw 已于 2026-11-18 整集合退役（§7.17，归档 backups）。
    # 竞价列表真源头直采（2026-11-16 MITM 定案合同：kaipanla.com MorningBiddingList
    # Type=4 PidType=0；冻结态全量快照落 kpl_morning_bidding_raw）已移交采集器
    # 09:26 审计槽（run 不等待不采集，join 预算取消）；本档静态披露审计源归属，
    # 三字段投影读库内既有源（raw 档落库前用序列过程值，来源留痕如实披露）。
    mbl_state: dict = {"state": "collector_slot", "floor": "09:26:00",
                       "note": "审计直采归档由采集器 09:26 槽完成，run 不等待不采集"}
    # 竞价三字段单一投影层（2026-11-19 用户裁决）：腾讯补源合并 + 语料构造前调
    # apply_trio → 龙头/板块两条叙事链同修（peers 对比段同用投影值）。投影值权威
    # （2026-11-21 sup_live_only 清退，红线 1）：腾讯注入项与普通项同语义，
    # 有投影 fact → 投影值覆写，无 fact → 原样保留。
    # 纯库读零外呼，dry-run 亦可用；raw 档未落库时投影读既有源（mbl_series 帧/
    # bid/series），缺位如实披露，不等待不阻断。
    try:
        _trio = resolve_bidding_trio(db, date)
        if bid_items:
            apply_trio(bid_items, _trio["facts"])
        lanes["bidTrio"] = _trio["facts"]
        lanes["bidTrioCensus"] = _trio["census"]
        lanes["bidTrioState"] = _trio["state"]
    except Exception as exc:  # noqa: BLE001 — 投影失败不阻断（raw 值照旧+留痕）
        lanes["bidTrioState"] = {"state": f"trio_failed:{type(exc).__name__}"}
    # ── 试盘池门禁（2026-12-04 二次裁决，覆盖 12-03 初版 MBL 池口径）：
    # 受门禁源（直播/机会/明天/首板）入选股须进入过当日试盘池（试盘冻结档 ∪ 序列在库观测
    # 派生行）才投喂；手动源豁免。冻结命中全日跑不重判（冻结档=门禁后快照）；
    # 现算人群统一过门。
    if frozen_doc is None:
        kept_rows, _excluded_rows, gate_meta = apply_trial_gate(
            population_rows,
            load_trial_pool(db, date, derived_rows=derived_rows))
        selection["trialGate"] = gate_meta
        if not kept_rows:
            # 受门禁源全被剔（含池不可得）：不冻结、零 jev，交调度重试自愈
            timings["total_s"] = round(time.monotonic() - _t0, 2)
            return {"ok": True, "date": date, "timings": timings, "leaders": 0,
                    "skippedReason": ("trial_gate_unverifiable"
                                      if gate_meta.get("state") == "unverifiable"
                                      else "trial_gate_excluded_all"),
                    "selection": selection, "sourceStates": source_states,
                    "matchedReady": matched_ready,
                    "selectionFrozen": False, "freezeState": freeze_state,
                    "forcedOutsideSelection": forced_outside,
                    **({"dryRun": True} if dry_run else {})}
        population_rows = kept_rows
        rows = [r for r in kept_rows if codes is None or r["code"] in codes]
        rows.sort(key=lambda r: (str(r.get("board") or ""), str(r.get("code"))))
        if force and codes:
            have = {r["code"] for r in rows}
            forced_outside = sorted(c for c in codes if c not in have)
        # C 冻结落档（首跑即冻结，先于 jev）：只收门禁后的 auto 人群
        if should_freeze and any(r["code"] in auto_codes for r in population_rows):
            freeze_state = save_frozen_selection(
                db, date,
                [dict(r) for r in population_rows if r["code"] in auto_codes],
                dict(selection))
    gene_corpus = fetch_gene_corpus(db, prev_date) if prev_date else {}
    notice_corpus = fetch_notice_corpus(db, prev_date) if prev_date else {}
    heat_corpus = fetch_theme_heat(db, prev_date) if prev_date else {}
    reason_corpus = fetch_reason_corpus(db, prev_date) if prev_date else {}
    # 监管风险语料（2026-11-15 预登记）：T−1 收盘档（17:00 槽），晨间投喂消费
    reg_corpus = (fetch_regulatory_corpus(db, prev_date) if prev_date
                  else {"byCode": {}, "laneOk": False, "reason": "no_prev_date", "states": {}})
    lhb_facts = ctx_holder.get("lhb_facts")   # bundle 线程并行取回；失败已结构化降级
    # 基础率锚（多源分桶，2026-11-30 预登记）：板块档=合并全人群锚；个股档=按
    # 主来源分别锚（distinct bucket 一次直算缓存）。手动/机会源起步无同源已结算
    # 样本 → 锚缺席（封板题 confidence ≤0.6 规则承接），积累后自动出现。
    base_rate_stats = auction_seal_base_rate(db, before=date)
    anchor_cache: dict[str, dict | None] = {}

    def _anchor_for(row: dict) -> dict | None:
        b = row.get("primarySource") or primary_source(row.get("selectionSources"))
        if b not in anchor_cache:
            anchor_cache[b] = auction_seal_base_rate(db, before=date, bucket=b)
        return anchor_cache[b]

    push_entries = (push or {}).get("entries") or []
    by_board: dict[str, list[dict]] = {}
    by_board_trial: dict[str, list[dict]] = {}
    by_board_all: dict[str, list[dict]] = {}
    for r in population_rows:
        # peers 同口径隔离：root 回退 trial 互为 peers（by_board_trial），ABM 口径
        # （t1_group 等）与推送源互为 peers（by_board）；板块档覆盖不分口径，按
        # 板名全成员建档（by_board_all）。分组输入=人群全成员（codes 重跑只过滤
        # 个股 todo；板块档成员资格不随单股重跑缩水——11-27 segmentN=1 案）。
        if r.get("boardSource") == BOARD_SOURCE_TRIAL and not _is_abm_trial(r):
            by_board_trial.setdefault(str(r.get("board") or "未归属"), []).append(r)
        else:
            by_board.setdefault(str(r.get("board") or "未归属"), []).append(r)
        by_board_all.setdefault(str(r.get("board") or "未归属"), []).append(r)
    col = db[COLLECTION]
    done = {str(d.get("code")) for d in col.find({"tradingDate": date, "status": "ok"})
            if d.get("code")}
    done_boards = {str(d.get("board")) for d in col.find(
        {"tradingDate": date, "status": "ok", "docKind": DOC_KIND_SECTOR}) if d.get("board")}
    todo = [r for r in rows if force or r["code"] not in done]
    if max_leaders is not None and len(todo) > max_leaders:
        print(f"{date} {len(todo)} 只超上限 {max_leaders}，截断（其余记账，fail-visible）")
        todo = todo[:max_leaders]
    # 板块覆盖：全口径按板名建档（root 板名判答同样落板块档；板名非 T−1 涨停分组
    # 时板内解析层缺席，由题面三层证据门如实降置信/insufficient，不烘值）。
    # codes 重跑（2026-11-30 板块档保护）：ok 板块档不重建不覆写（板块判答注入
    # 读既有档，盘后重判会拿盘后 lanes 重建叙事=look-ahead 且单股重跑曾产出
    # 单成员板块档覆写——11-27 国产算力 segmentN=1 案）；仅缺档/降级板块以
    # by_board_all 全成员重建一次（自愈语义同题材链 P2-4）。
    if codes:
        _rerun_boards = {str(r.get("board") or "未归属") for r in rows}
        todo_boards = (_rerun_boards - done_boards) | {
            str(d.get("board")) for d in col.find(
                {"tradingDate": date, "docKind": DOC_KIND_SECTOR, "status": "degraded"})
            if d.get("board") and str(d.get("board")) in _rerun_boards}
    else:
        todo_boards = ({str(r.get("board") or "未归属") for r in todo}
                       - done_boards)
    # v17 同款：板块判答预载（库读兜底；同轮新跑由标注循环先板块后个股注入）
    sector_answers: dict[str, dict] = {}
    for d in col.find({"tradingDate": date, "docKind": DOC_KIND_SECTOR, "status": "ok"}):
        if d.get("board"):
            sector_answers[str(d["board"])] = d.get("answers") or {}
    # 当日竞价序列逐股事实一轮内只读一次（逐股叙事共用同一快照）
    series_facts = load_series_facts(db, date)
    built_sectors = _build_pool([
        partial(build_sector_one,
                db, date, prev_date, board, brows, t1_rows=t1_rows,
                pool_prev=pool_prev, lanes=lanes, reason_corpus=reason_corpus,
                lhb_facts=lhb_facts, market_line=market_line,
                base_rate_stats=base_rate_stats, push_entries=push_entries,
                basis_map=basis_map, basis_state=basis_state,
                prev_cross=prev_cross, reg_corpus=reg_corpus,
                matched_pcts=matched_pcts, matched_ready=matched_ready)
        for board, brows in by_board_all.items()
        if board in todo_boards and board != "未归属"])
    pre_leaders: list[tuple[dict, dict | None, dict | None]] = []
    build_jobs: list[Any] = []
    for r in todo:
        board = str(r.get("board") or "未归属")
        is_trial = r.get("boardSource") == BOARD_SOURCE_TRIAL
        # 〇 重跑语料冻结（2026-11-14b；2026-11-30 扩展到降级档）：单只重跑
        # （codes+force）复用晨间原件 narrative/corpusState，防盘后重跑用当日
        # final 重建注入 look-ahead（天普 11-13 21:10 重跑教训）——降级档叙事
        # 同为晨间真值，is_morning_original 判晨间落档/已冻结；盘后重建档不冻。
        # 全日 force 不受影响（有意重建）。
        # 命名 rerun_doc：与外层 C 冻结人群档 frozen_doc（2026-11-19 裁决 D3）区分
        rerun_doc = col.find_one({"_id": f"{date}:{r['code']}"}) if (codes and force) else None
        trow = trial_rows.get(r["code"])
        # review F6：saved_at 是已退役 trial_fetch/raw 归档键，derive 派生链
        # 无此值——恒 None 的审计字段不再落库（fetchedAt 缺席=序列档派生）
        trial = ({"row": trow, "source": "kpl_bidding_series_derived",
                  "prevPercentCross": None} if trow else None)
        pre_leaders.append((r, rerun_doc, trial))
        build_jobs.append(partial(
            build_one, db, date, prev_date, r,
            t1_row=t1_rows.get(r["code"]), pool_prev=pool_prev,
            lanes=lanes, gene_corpus=gene_corpus,
            notice_corpus=notice_corpus, heat_corpus=heat_corpus,
            reason_corpus=reason_corpus, lhb_facts=lhb_facts,
            base_rate_stats=_anchor_for(r),
            basis_map=basis_map, basis_state=basis_state,
            bid_supplement=bid_supplement,
            sector_judgment=sector_answers.get(board),
            board_codes=(by_board_trial if (is_trial and not _is_abm_trial(r)) else by_board).get(board, [r]),
            prev_cross=prev_cross, streak_map=streak_map,
            trial=trial, reg_corpus=reg_corpus,
            mbl_state=mbl_state,
            trial_strength=r.get("trialStrength"),
            series_facts=series_facts, matched_pcts=matched_pcts,
            matched_srcs=matched_srcs, matched_ready=matched_ready))
    built_leaders: list[dict] = []
    for (r, rerun_doc, trial), built in zip(pre_leaders, _build_pool(build_jobs)):
        board = str(r.get("board") or "未归属")
        if (rerun_doc and rerun_doc.get("narrative")
                and is_morning_original(rerun_doc, date)):
            built["narrative"] = rerun_doc["narrative"]
            built["corpusState"] = rerun_doc.get("corpusState") or built["corpusState"]
            built["corpusFrozen"] = True
            # 冻结叙事配套冻结六件套行（旧档无 bidLine → None，rebuild 路径 B 承接）
            built["bidLine"] = rerun_doc.get("bidLine")
            built["bidLineState"] = rerun_doc.get("bidLineState") or built.get("bidLineState")
            # 顶层竞价涨幅同冻结（补源股盘后 rerun 现算必丢：窗外无腾讯补源，
            # 晨间补源值 2.01 被 None 覆写 → 列表竞价涨幅列退化 '-'）
            if rerun_doc.get("auctionPct") is not None:
                built["auctionBidPct"] = rerun_doc["auctionPct"]
            # 结构锚档同冻结：叙事里的「结构锚档」行是晨间判档产物，落库字段与封板
            # 审计须对同一份判档载荷（旧档无该载荷 → None，叙事亦无锚档行）
            built["structAnchor"] = rerun_doc.get("structFacts")
            built["chars"] = len(built["narrative"])
            built["estimatedTokens"] = estimate_tokens(built["chars"])
        else:
            # runner 级 trialState：有试盘行=骨架 ok 态上叠采集观测；无行= runner 态
            # （skipped_dry_run / skipped_out_of_window / fetch_failed / fallback / no_row）
            if trial is not None:
                built["corpusState"]["trialState"] = {
                    **(built["corpusState"].get("trialState") or {}), **trial_state}
            else:
                built["corpusState"]["trialState"] = (
                    {**trial_state, "state": "no_row"}
                    if trial_state.get("state") == "ok" else trial_state)
            # 选股源注册表逐源状态（缺席/降级原因）随档落库：原仅随 run() 返回值
            # 透传、历史不可追溯（2026-11-16 复盘代办⑤同款纪律）
            built["corpusState"]["sourceStates"] = source_states
        built["auctionPushState"] = {"source": push_meta.get("source"),
                                     "entryN": len(push_entries),
                                     "reason": push_meta.get("reason"),
                                     "pushState": push_meta.get("pushState")}
        # 推送行注入（全日共用 entries；个股级只列自身）
        push_txt = auction_push_line(push_entries, codes=[r["code"]])
        if push_txt and not built.get("corpusFrozen"):
            # 按行首定位插入（板块归属行可能带推送概念后缀，精确串 replace 会失配）
            _lines = built["narrative"].split("\n")
            for _i, _ln in enumerate(_lines):
                if _ln.startswith("板块归属："):
                    _lines.insert(_i + 1, push_txt)
                    break
            built["narrative"] = "\n".join(_lines)
        # 板块判定态预置：随板块档在场与否；流水线派发时判答回填后注入终判。
        built["sectorJudgmentState"] = (
            "injected" if sector_answers.get(board) else "sector_missing")
        built_leaders.append(built)
    built_all = built_sectors + built_leaders
    est = sum(b["estimatedTokens"]["budgetGuard"] for b in built_all)
    if dry_run:
        for b in built_all:
            print(f"----- {b.get('docKind')} {b.get('board') or (b.get('row') or {}).get('code')} "
                  f"chars={b['chars']} -----")
            print(b["narrative"])
        return {"ok": True, "date": date, "timings": timings, "dryRun": True,
                "leaders": len(todo), "docs": len(built_all), "estimatedTokens": est,
                "matchedReady": matched_ready, "rosterMeta": push_meta,
                "selection": selection, "sourceStates": source_states,
                "selectionFrozen": frozen_doc is not None,
                "freezeState": freeze_state, "forcedOutsideSelection": forced_outside}
    if not confirm_budget:
        print(f"{date} 预计 {len(built_all)} 调用 ≈{est} tokens；真实开火需 --confirm-budget")
        raise SystemExit(2)
    # 板块→个股流水线（板块判答注入个股叙事，v17 同款；判答依赖序以板为粒度
    # 保留）：板块档先派，板块档不涉入的个股即时派发，涉入个股等该板块判答
    # 回填后注入再派发。单池有界并发，全局并发帽共用。
    ok_n = degraded_n = tokens = 0
    doc_errors: dict[str, str] = {}

    def _inject_sector_judgment(b: dict, sa: dict | None) -> None:
        # 板块判定行注入幂等（先剔陈旧行），冻结档亦刷新：冻结保护的是原始语料行，
        # 板块判定是派生判答行（T−1 题材结构，非未来信息）；晨间无板块档致冻结
        # 叙事缺该行，重跑补入；状态随当前板块档在场与否重判（与冻结无关）。
        _sa = sa or {}
        _d = _sa.get("theme_speculation_depth") or {}
        _c = _sa.get("theme_continuation") or {}
        b["sectorJudgmentSnapshot"] = {
            "depth": _d.get("choice"), "depthConfidence": _d.get("confidence"),
            "continuation": _c.get("choice"), "continuationConfidence": _c.get("confidence")}
        line = sector_judgment_line(sa)
        if line:
            b["narrative"] = _inject_auction_sector_judgment(b["narrative"], line)
            b["sectorJudgmentState"] = "injected"
        else:
            b["narrative"] = "\n".join(ln for ln in b["narrative"].split("\n")
                                       if not ln.startswith("板块判定："))
            b["sectorJudgmentState"] = "sector_missing"
        b["chars"] = len(b["narrative"])
        b["estimatedTokens"] = estimate_tokens(b["chars"])

    pipeline = _label_pipeline(db, col, date, built_sectors, built_leaders,
                               sample_origin, doc_errors,
                               sector_answers=sector_answers,
                               inject=_inject_sector_judgment)
    ok_n = pipeline["okN"]
    degraded_n = pipeline["degradedN"]
    tokens = pipeline["tokens"]
    leader_ok_n = pipeline["leaderOkN"]
    leader_dispatched_n = pipeline["leaderDispatchedN"]
    timings["sector_label_s"] = pipeline["sectorLabelS"]
    timings["leader_label_s"] = pipeline["leaderLabelS"]
    timings["total_s"] = round(time.monotonic() - _t0, 2)
    # C 冻结落档（首跑即冻结，2026-11-19 裁决 D3）：成功执行后写；冻结命中重试/
    # 单股重跑（codes）/force 均不覆写（单写者=label run 全日跑，§1.2-1）。
    # 读失败（load_failed）≠ 档缺席：不可判定时不写，防读失败窗口内重算人群
    # 覆写已有冻结档（D3 经「瞬时 Mongo 读失败」复发向量，review 修复）。
    # 冻结已前移至选择段（任务 C，先于 jev）；此处仅汇总态（单写者语义不变：
    # force/load_failed/dry_run/codes 重跑不覆写）。
    selection_frozen = frozen_doc is not None or freeze_state.get("state") == "ok"
    # ok 语义：个股相有开火且零 ok → run 失败（ok=False）交调度快速重试（幂等只补
    # 失败 doc）；部分降级仍 ok=True；零开火（人群缺席/无候选）→ 调度层按零落档
    # 不记终态（2026-11-30 裁决，重试自愈）。
    run_ok = not (leader_dispatched_n > 0 and leader_ok_n == 0)
    # 未就绪产出计入 degraded（撮合档缺席日的降级产出在 run 级聚合可见；
    # 档级审计走 corpusState.matchedReady，doc status 不因此降级——避免重试链
    # 对降级日整批重烧 token）
    degraded_total = degraded_n + (0 if matched_ready else len(built_all))
    result = {"ok": run_ok, "date": date, "timings": timings,
              "leaders": len(todo), "docs": len(built_all),
              "okCount": ok_n, "leaderOkCount": leader_ok_n,
              "leaderDispatched": leader_dispatched_n, "degraded": degraded_total,
              "matchedReady": matched_ready, "rosterMeta": push_meta,
              "tokensUsed": tokens,
              "estimatedTokensBudgetGuard": est,
              "selection": selection, "sourceStates": source_states,
              "questionSetVersion": QUESTION_SET_VERSION_AUCTION_LEADER,
              "selectionFrozen": selection_frozen, "freezeState": freeze_state,
              "forcedOutsideSelection": forced_outside,
              # 单 doc 异常身份随 attemptHistory 落库，不依赖子进程 stderr 即可归因
              "docErrors": doc_errors or None}
    return result


def main() -> None:
    ap = argparse.ArgumentParser(description="竞价龙头晨间投喂（vA2）")
    ap.add_argument("--date", required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--estimate", action="store_true")
    ap.add_argument("--confirm-budget", action="store_true")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--max-leaders", type=int, default=None)
    ap.add_argument("--codes", default=None, help="逗号分隔单只重跑")
    ap.add_argument("--sample-origin", default=None, choices=["live", "backfill"],
                    help="缺省自动：当日 live / 历史日 backfill")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO)
    result = run(args.date, dry_run=args.dry_run or args.estimate,
                 confirm_budget=args.confirm_budget, force=args.force,
                 max_leaders=args.max_leaders,
                 codes=set(args.codes.split(",")) if args.codes else None,
                 sample_origin=args.sample_origin)
    # 标记行统一在 main 打（覆盖 skip/失败外全部返回路径；调度只认标记行）
    if not (args.dry_run or args.estimate):
        print(RESULT_MARKER + json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()