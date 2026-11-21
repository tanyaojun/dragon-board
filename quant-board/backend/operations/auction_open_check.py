# -*- coding: utf-8 -*-
"""盘初 60s 确认观测面（2026-11-21 用户裁决 3：腾讯批量 3 发轮询，预算登记）。

目的：09:25-09:30 撤单盲区——开盘前一刻撤单在 09:30 生效，form_tag 基于竞价
时间线看不到开盘后的撤单/崩塌。本面对当日 roster 出榜的 absorb/lock 股观测
盘初 60s，出买入确认层结论（首版只落库披露：不改写 formTag/选股结果——确认
结论属买入确认层，用户裁决）。

触发：collector（8001）run_jiuyan_loop 三槽 09:30:05 / 09:30:35 / 09:31:05
（60s tick 粒度，参照 trial_quote_supplement 闸门槽模式）；窗口门 [09:30,09:32)
窗外零外呼（重启补跑不伪造观测帧，错过槽=缺席披露 fail-visible）。

数据源（裁决 3）：腾讯批量行情 qt.gtimg（get_auction_snapshot_tencent，
force=True 绕 TTL 保新鲜帧）；候选=当日冻结 selection roster 的 absorb/lock
股（≤10 只，冻结缺档回退 roster 纯库读重算），每批 1 发 → 日 ≤3 发。

频控预算（红线 10 轮询型源登记）：
- QPS≤1：每槽 1 批请求；名义槽间隔 30s（跨 tick ≈60s）；60s tick 同 tick
  补跑连发 2–3 槽时由 lastCallAt（meta 持久化，重启仍生效）节奏门控保请求
  起始间隔 ≥1s（有界 sleep ≤1s 是节奏不是重试循环，评审 2026-11-21 P1）；
- 日发数上限 3（requests_n 落日档 meta，弹前门控）；
- 槽内无重试循环：取数失败记 absent 帧，下一槽自愈（退避=槽间隔天然递增）；
  连续 2 槽全失败 → 第 3 槽跳（backoff_skipped 披露，防重连螺旋同哲学）；
- 计数 kpl_api_calls calls.tencent_open_check（record_api_calls，失败请求同样计数）；
- 测试全 mock 禁真调用（红线 7）。

观测字段：现价 price / 买一量 buy1_vol（手，委买代理）/ 开盘价 open_price；
买一额=buy1_vol×100×buy1_price（元，与竞价末帧委买额 last_amount 同语义可比）。

确认判据（首版，锚定 002771 型承接 / 002420 型崩塌；披露层不参与选股，
阈值为初值待观测积累，docs 登记）：
- CONF_DROP=0.02：60s 内现价不破开盘价×(1-CONF_DROP)；
- CONF_FLOOR=0.5：买一额 ≥ 竞价末帧委买额（trial 行 last_amount）×CONF_FLOOR；
- 全部有效帧两条件满足 → confirmed；任一帧违反 → unconfirmed；
- 零有效帧/候选缺/取数失败 → absent（fail-visible，不伪装 unconfirmed）；
- 现价全守但买一额全缺（floor 不可判）→ absent+reason=floor_undecidable
  （确认证据不足不伪装 confirmed）；部分帧（1-2 帧）按在场帧判+frameN 披露。

落库：hotlist_jev_auction_open_check（_id={date}:{code} 观测档 +
_id={date}:meta 日预算/槽态档，docKind 区分）；单写者=collector 槽；
读侧 leaders 读口 join（read_open_check），不改写 formTag。
"""
from __future__ import annotations

import math
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any

COLLECTION = "hotlist_jev_auction_open_check"
_TZ_CST = timezone(timedelta(hours=8))

# 确认判据初值（披露层，待观测积累；锚定 002771 型承接=开盘不破+买一守住 /
# 002420 型崩塌=开盘即破位下杀。2% 破位容忍=开盘瞬间噪声带；50% 买一地板=
# 竞价末帧委买半数仍在即承接未撤。首版只披露不选股，阈值漂移不伤主链。）
CONF_DROP = 0.02
CONF_FLOOR = 0.5
# 候选帽（≤10 只 → 批量 1 发/槽；roster 软上限 6 + 双源重叠余量）
MAX_CANDIDATES = 10
# 日发数上限（三槽各 1 发；弹前门控 fail-visible）
DAILY_CALL_CAP = 3
# QPS≤1 节奏门控：请求起始最小间隔（秒）——同 tick 连发/重启补跑时
# 有界 sleep 补足间隔（≤1s，非重试循环；lastCallAt 落 meta 跨重启生效）
_MIN_CALL_INTERVAL = 1.0
# 观测窗 [09:30,09:32)：盘初 60s 语义，窗外零外呼（重启补跑不伪造帧）
_WINDOW_LO = 9 * 3600 + 30 * 60
_WINDOW_HI = 9 * 3600 + 32 * 60


def _f(v: Any) -> float | None:
    """float 消毒（NaN/Inf→None，与 auction_trial_derive._f 同口径，不伪装 0）。"""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def open_check_enabled() -> bool:
    """盘初确认观测面开关（默认开，AUCTION_OPEN_CHECK_ENABLED=0 关闭）。"""
    return os.environ.get("AUCTION_OPEN_CHECK_ENABLED", "1") != "0"


def _tencent_snapshot(codes: list[str]) -> dict[str, Any]:
    """薄包装（测试 monkeypatch 点；force=True 绕 TTL 保新鲜帧）。"""
    from backend.services.kpl_ranking_service import get_auction_snapshot_tencent
    return get_auction_snapshot_tencent(codes, force=True)


def _candidates(db: Any, date: str) -> tuple[list[dict], str]:
    """候选=当日 roster 出榜 absorb/lock 股（≤MAX_CANDIDATES，absorb 优先）。

    主源=冻结 selection 档（label run 单写者，人群已冻结）；缺档回退=roster
    纯库读重算（load_trial_rows + trial_strength_roster 同读口单实现，零外呼）。
    返回 ([{code, formTag, last_amount}], source)；无候选 → ([], reason)。
    """
    from backend.operations.auction_leader_label import (
        TRIAL_STRENGTH_MAX_PER_DAY, load_frozen_selection)
    rows: list[dict] = []
    src = "frozen_selection"
    fz, _st = load_frozen_selection(db, date)
    if fz:
        rows = fz.get("rows") or []
    else:
        src = "roster_recompute"
        from backend.analysis.hotlist.auction_strength import trial_strength_roster
        from backend.operations.auction_trial_derive import load_trial_rows
        trial_rows, tstate = load_trial_rows(db, date)
        if not trial_rows:
            return [], "no_trial_rows"
        cal = ("terminal" if int(tstate.get("open0925N") or 0) > 0 else "process")
        rows, _rs = trial_strength_roster(
            db, date, trial_rows, max_total=TRIAL_STRENGTH_MAX_PER_DAY, caliber=cal)
    out: list[dict] = []
    _skipped_tag = 0
    for r in rows:
        ts = r.get("trialStrength") or {}
        if ts.get("formTag") not in ("absorb", "lock"):
            # 2026-11-21 review F3：新门链下 formTag=None/flee 行合法出榜
            # （form 仅披露），此处沿用旧语义只观测 absorb/lock——静默排除
            # 违反 §3.1，补计数披露；是否改为全出榜行观测待用户裁决。
            _skipped_tag += 1
            continue
        c6 = str(r.get("code") or "")[-6:]
        if not c6:
            continue
        out.append({"code": c6, "formTag": ts["formTag"],
                    "last_amount": _f(ts.get("lastAmount"))
                    if ts.get("lastAmount") is not None else _f(r.get("last_amount"))})
        if len(out) >= MAX_CANDIDATES:
            break
    if _skipped_tag:
        # 读口不落库（返回值是 (rows, src) 二元组）——计数并进 src 语义外
        # 单独披露会给消费方扩契约；此处选择：src 追加标记（fail-visible 最小面）
        src = f"{src}+skippedNonFormN:{_skipped_tag}" if isinstance(src, str) else src
    return out, src


def _judge(frames: list[dict], last_amount: float | None) -> tuple[str, str | None]:
    """确认结论（首版披露层）：confirmed/unconfirmed/absent + reason。

    有效帧=price/open 在场；floor 检查需 buy1Amount 与 last_amount 在场。
    任一帧破位/买一破地板 → unconfirmed；全守且 floor 至少一帧可判 → confirmed；
    零有效帧 → absent；floor 全不可判 → absent+floor_undecidable（不伪装）。
    """
    valid = [f for f in frames if f.get("price") is not None and f.get("open") is not None]
    if not valid:
        return "absent", "no_valid_frames"
    floor_seen = False
    for f in valid:
        if f["price"] < f["open"] * (1 - CONF_DROP):
            return "unconfirmed", "price_broke_open"
        ba, la = f.get("buy1Amount"), last_amount
        if ba is not None and la is not None and la > 0:
            floor_seen = True
            if ba < la * CONF_FLOOR:
                return "unconfirmed", "buy1_below_floor"
    if not floor_seen:
        return "absent", "floor_undecidable"
    return "confirmed", None


def run_open_check_once(db: Any, date: str, slot: str, *,
                        now: datetime | None = None) -> dict[str, Any]:
    """单槽观测（collector 单写者；失败留痕不抛，fail-visible）。

    slot ∈ {"09:30:05","09:30:35","09:31:05"}（scheduler 传入）；同槽幂等
    （帧按 slot 覆盖不重复追加）。窗外/预算尽/退避/无候选 → 零外呼结构化 skip；
    同 tick 连发由 lastCallAt 节奏门控保 QPS≤1（有界 sleep ≤1s）。
    ok_n=有效帧数（price+open 双在场，与 _judge 同口径，评审 N10）。
    """
    dt = now or datetime.now(_TZ_CST)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_TZ_CST)
    dt = dt.astimezone(_TZ_CST)
    secs = dt.hour * 3600 + dt.minute * 60 + dt.second
    base = {"date": date, "slot": slot, "source": "tencent_open_check"}
    if not open_check_enabled():
        return {**base, "ok": True, "state": "disabled", "requests_n": 0}
    if not (_WINDOW_LO <= secs < _WINDOW_HI):
        return {**base, "ok": True, "state": "out_of_window", "requests_n": 0}
    col = db[COLLECTION]
    meta_id = f"{date}:meta"
    meta = col.find_one({"_id": meta_id}) or {}
    requests_n = int(meta.get("requests_n") or 0)
    consec_fail = int(meta.get("consec_fail") or 0)
    slots = dict(meta.get("slots") or {})
    if slot in slots:   # 同槽幂等（重启补跑不重发）
        return {**base, "ok": True, "state": "already_observed",
                "requests_n": requests_n, "slotState": slots[slot]}
    if requests_n >= DAILY_CALL_CAP:
        return {**base, "ok": True, "state": "budget_exhausted",
                "requests_n": requests_n}
    if consec_fail >= 2:
        return {**base, "ok": True, "state": "backoff_skipped",
                "requests_n": requests_n, "consec_fail": consec_fail}
    try:
        cands, cand_src = _candidates(db, date)
    except Exception as exc:  # noqa: BLE001 — 候选读失败零外呼，结构化透出
        return {**base, "ok": False, "state": f"candidates_read_failed:{type(exc).__name__}",
                "requests_n": requests_n}
    if not cands:
        return {**base, "ok": True, "state": "no_candidates",
                "reason": cand_src, "requests_n": requests_n}
    codes = [c["code"] for c in cands]
    fetched_at = dt.isoformat(timespec="seconds")
    # QPS≤1 节奏门控（评审 P1）：距上发 <1s → 有界 sleep 补足（≤1s，非重试）；
    # lastCallAt 持久化 meta，同 tick 连发/重启补跑均生效
    last_call = float(meta.get("lastCallAt") or 0)
    if last_call > 0:
        gap = time.time() - last_call
        if gap < _MIN_CALL_INTERVAL:
            time.sleep(_MIN_CALL_INTERVAL - gap)
    try:
        snap = _tencent_snapshot(codes)
        items = (snap or {}).get("items") or {}
        fetch_err = None
    except Exception as exc:  # noqa: BLE001 — 单槽失败隔离，下一槽自愈
        items, fetch_err = {}, f"{type(exc).__name__}: {exc}"
    # 逐发计数（失败请求同样计数，红线 10 预算审计）
    try:
        from backend.operations.kpl_theme_store import record_api_calls
        record_api_calls(db, date, ("tencent_open_check",))
    except Exception:  # noqa: BLE001 — 计数失败不阻断观测落库
        pass
    requests_n += 1
    ok_n = 0
    conclusions: dict[str, str] = {}
    for c in cands:
        code = c["code"]
        it = items.get(code) or {}
        price, op = _f(it.get("price")), _f(it.get("open_price"))
        b1p, b1v = _f(it.get("buy1_price")), _f(it.get("buy1_vol"))
        buy1_amount = (b1v * 100 * b1p) if (b1v is not None and b1p is not None) else None
        # 有效帧口径与 _judge 对齐（评审 N10）：price+open 双在场才计 ok；
        # price 在场/open 缺 → absent+open_missing（原始帧仍落库披露）
        frame = {"slot": slot, "fetchedAt": fetched_at,
                 "price": price, "open": op,
                 "buy1Vol": b1v, "buy1Price": b1p, "buy1Amount": buy1_amount,
                 "state": "ok" if (price is not None and op is not None) else "absent"}
        if fetch_err:
            frame["state"] = "absent"
            frame["reason"] = "fetch_failed"
        elif price is None:
            frame["reason"] = "code_missing_or_unparsed"
        elif op is None:
            frame["reason"] = "open_missing"
        doc_id = f"{date}:{code}"
        doc = col.find_one({"_id": doc_id}) or {}
        frames = [f for f in (doc.get("frames") or []) if f.get("slot") != slot]
        frames.append(frame)
        frames.sort(key=lambda f: str(f.get("slot") or ""))
        conclusion, reason = _judge(frames, c["last_amount"])
        conclusions[code] = conclusion
        if frame["state"] == "ok":
            ok_n += 1
        new_doc = {"_id": doc_id, "docKind": "observation",
                   "date": date, "code": code,
                   "formTag": c["formTag"], "lastAmountAuction": c["last_amount"],
                   "frames": frames, "frameN": len(frames),
                   "conclusion": conclusion, "conclusionReason": reason,
                   "confDrop": CONF_DROP, "confFloor": CONF_FLOOR,
                   "src": "tencent_open_check", "candidateSource": cand_src,
                   "updatedAt": fetched_at}
        col.replace_one({"_id": doc_id}, new_doc, upsert=True)
    all_failed = ok_n == 0
    consec_fail = consec_fail + 1 if all_failed else 0
    slots[slot] = {"state": "ok" if not all_failed else "all_failed",
                   "fetchError": fetch_err, "n_ok": ok_n, "n": len(cands),
                   "fetchedAt": fetched_at}
    col.replace_one({"_id": meta_id}, {
        "_id": meta_id, "docKind": "meta", "date": date,
        "requests_n": requests_n, "consec_fail": consec_fail,
        "lastCallAt": time.time(),
        "slots": slots, "candidateSource": cand_src,
        "confDrop": CONF_DROP, "confFloor": CONF_FLOOR,
        "updatedAt": fetched_at}, upsert=True)
    return {**base, "ok": not all_failed,
            "state": "ok" if not all_failed else "all_failed",
            "fetchError": fetch_err, "candidates_n": len(cands),
            "frames_ok_n": ok_n, "requests_n": requests_n,
            "conclusions": conclusions}


def read_open_check(db: Any, date: str) -> dict[str, dict]:
    """读侧 join（leaders 读口消费，纯库读零外呼）：{code: 观测档}。

    无档 → {}（缺席=该日未观测，前端不渲染）；读失败向上抛由 routes 既有
    except 捕获留痕 openCheckError（评审 P2-2：不得静默转成「没有数据」，
    §3.1 fail-visible）。
    """
    out: dict[str, dict] = {}
    for d in db[COLLECTION].find({"date": date, "docKind": "observation"}):
        c = str(d.get("code") or "")[-6:]
        if c:
            out[c] = {k: v for k, v in d.items() if k != "_id"}
    return out
