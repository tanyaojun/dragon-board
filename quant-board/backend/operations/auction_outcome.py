# -*- coding: utf-8 -*-
"""竞价形态结局回填（2026-11-21 用户裁决批次 3，双口径，买入锚=T 日开盘价）。

目的：form_tag 判据（absorb 承接型/lock 锁死型）的**结局校准人群**——存活率
（当日回封）+ T+1 溢价（次日买入视角），供 marketRegime 日档 outcome 块
（absorbSurvival/t1 溢价分位，写路径 B）与披露诊断（锯齿/阴跌/对倒阈值再议、
open_check CONF 校准）作样本积累。判据零改动（披露/校准层）。

候选人群（上限 ~30 只/日）三轨：
- selection 冻结档 absorb/lock 股（src=selection:<tag>，出榜主人群）；
- roster 重算轨（src=roster:<tag>）：当前 form_tag 判据口径重算的 absorb/lock
  （旧判据时代历史日冻结档 formTag=None → 由本轨补齐校准人群）；
- 披露字段在场的打开过股（derive pctTailDelta 在场，src=disclosure——
  覆盖 flee/None 打开过股，锯齿/阴跌/对倒真伪例对照需要）。

数据源（轮询型源，红线 10 预算登记）：TDX 日线 fetch_daily_bars（offset=15
拿 T−1/T/T+1 三根 K，进程缓存同 (code,offset) 不重拉）；每股 1 发、日 ≤30 发
（meta 弹前门控）、失败不重试循环（None→absent 披露，下一 run 自愈）。
TDX socket 会话型源无客户端频率限流（AGENTS 红线 10），预算约束在取数面。

口径（裁决 2 双口径 + 2026-11-21 阶段 A 对照后买入锚修订，双锚同落）：
- sealedT：T 收盘 ≥ limit_up_price(code, T−1 收盘)×0.99（涨停委托
  backend/core/limit_rules 单一权威源，禁硬编码；0.99 容差同 form_tag 判据）；
- open 锚（既有，保留）：t1OpenPct=(T+1 open/T open−1)×100；
  t1ClosePct=(T+1 close/T open−1)×100；
- **close 锚（新增主口径，用户裁决 2026-11-21：102 日对照实证可交易股
  T 开盘买负期望 -1.88%/日内 -2.91%，T 收盘确认买隔夜 +0.99%——开盘即
  高点，买入锚修订为 T 日收盘确认→隔夜持有）**：
  t1OpenFromClosePct=(T+1 open/T close−1)×100；
  t1CloseFromClosePct=(T+1 close/T close−1)×100（隔夜主收益）。

落库 hotlist_jev_auction_outcome（_id={date}:{code} 观测档 + _id={date}:meta
预算档）：T 缺 K 线/停牌 → sealedT=None + state=absent（不伪装）；T+1 棒未出
（当日 15:30 跑）→ t1 字段 None + state=partial_t1_pending（fail-visible，
次日照 lookback 自愈补齐）。单写者=本任务；幂等 upsert（bars 确定性，重算覆盖，
computedAt 审计）。测试全 mock TDX 零真实网络（红线 7）。

触发：盘后 EOD 槽 15:30 挂 collector scheduler（lookback 3 交易日自愈）+
手动 CLI（python -m backend.operations.auction_outcome [DATE...]）。
"""
from __future__ import annotations

import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

COLLECTION = "hotlist_jev_auction_outcome"
COLLECTION_API_CALLS = "kpl_api_calls"
DAILY_FETCH_CAP = 30          # 日取数上限（红线 10 预算；meta 弹前门控）
BAR_OFFSET = 15               # T−1/T/T+1 三根 K 富余（近 3 周）
SEALED_TOLERANCE = 0.99       # T 收盘 ≥ 涨停价×0.99（同 form_tag 容差语义）
LOOKBACK_DAYS = 3             # 盘后槽自愈回看（T 的 t1 次日补齐）


def outcome_enabled() -> bool:
    """结局回填开关（默认开，AUCTION_OUTCOME_ENABLED=0 关闭）。"""
    import os
    return os.environ.get("AUCTION_OUTCOME_ENABLED", "1") != "0"


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _fnum(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if v == v else None   # NaN → None


def outcome_candidates(db: Any, date: str, max_n: int = DAILY_FETCH_CAP) -> list[dict]:
    """候选人群（纯库读零外呼）三轨去重封顶：

    - 冻结档轨（src=selection:<tag>）：出榜主人群（当日权威记录，优先保帽）；
    - roster 重算轨（src=roster:<tag>）：当前 form_tag 判据口径对 derive 行重算的
      absorb/lock（旧判据时代历史日冻结档 formTag=None → 由本轨补齐校准人群，
      如 11-20 002771/603324）；
    - 披露轨（src=disclosure:pctTailDelta）：打开过股（flee/None 人群，
      锯齿/阴跌/对倒真伪例对照需要）。
    """
    seen: dict[str, list[str]] = {}
    try:
        frozen = db["hotlist_jev_auction_leader_selections"].find_one({"_id": date})
        for r in (frozen or {}).get("rows") or []:
            tag = ((r or {}).get("trialStrength") or {}).get("formTag")
            code = str((r or {}).get("code") or "")[-6:]
            if tag in ("absorb", "lock") and code:
                seen.setdefault(code, []).append(f"selection:{tag}")
    except Exception:
        pass   # 冻结档读失败降级（roster/披露轨仍在，fail-visible）
    try:
        from backend.operations.auction_trial_derive import derive_trial_rows_from_series
        rows, _ = derive_trial_rows_from_series(db, date)
        if rows:
            try:
                from backend.analysis.hotlist.auction_strength import (
                    TRIAL_CALIBER_PROCESS, TRIAL_CALIBER_TERMINAL, trial_strength_roster)
                # 口径与 label run gate 同判据：matched 覆盖在场 → terminal
                covered = sum(1 for r in rows.values()
                              if _fnum((r or {}).get("pct0925")) is not None)
                caliber = (TRIAL_CALIBER_TERMINAL if covered > 0
                           else TRIAL_CALIBER_PROCESS)
                trows, ts = trial_strength_roster(db, date, rows, caliber=caliber,
                                                  return_all_tags=True)
                for code6, tag in (ts.get("evaluatedTags") or {}).items():
                    if tag in ("absorb", "lock"):
                        seen.setdefault(str(code6)[-6:], []).append(f"roster:{tag}")
            except Exception:
                pass   # roster 重算失败降级（披露轨仍在）
        for code in sorted(rows):
            c6 = str(code)[-6:]
            row = rows.get(code) or {}
            if _fnum(row.get("pctTailDelta")) is not None:
                seen.setdefault(c6, []).append("disclosure:pctTailDelta")
    except Exception:
        pass   # 派生失败降级（冻结档人群仍在）
    out = []
    for code, srcs in seen.items():
        if len(out) >= max_n:
            break
        out.append({"code": code, "srcs": srcs})
    return out


def _sealed_t(code: str, bars: dict[str, dict], date: str) -> bool | None:
    """sealedT：T 收盘 ≥ limit_up_price(code, T−1 收盘)×0.99；T 或 T−1 棒缺 → None。"""
    from backend.core.limit_rules import limit_up_price
    t = bars.get(date) if bars else None
    if not t:
        return None
    prev_dates = sorted(d for d in (bars or {}) if d < date)
    if not prev_dates:
        return None
    prev_close = _fnum(bars[prev_dates[-1]].get("close"))
    t_close = _fnum(t.get("close"))
    if prev_close is None or t_close is None or prev_close <= 0:
        return None
    return t_close >= limit_up_price(code, prev_close) * SEALED_TOLERANCE


def _t1_block(code: str, bars: dict[str, dict], date: str) -> dict:
    """T+1 双锚四溢价（open 锚既有 + close 锚隔夜主口径，裁决 2026-11-21）；
    T+1 棒未出/锚缺 → 字段 None（不伪装）。"""
    _none = {"t1OpenPct": None, "t1ClosePct": None,
             "t1OpenFromClosePct": None, "t1CloseFromClosePct": None}
    t = (bars or {}).get(date)
    if not t:
        return dict(_none)
    t_open, t_close = _fnum(t.get("open")), _fnum(t.get("close"))
    t1_dates = sorted(d for d in (bars or {}) if d > date)
    if t_open is None or not t1_dates:
        return dict(_none)
    t1 = bars[t1_dates[0]]
    t1_open, t1_close = _fnum(t1.get("open")), _fnum(t1.get("close"))
    if t_open <= 0:
        return dict(_none)
    _fc_ok = t_close is not None and t_close > 0
    return {"t1OpenPct": (None if t1_open is None else (t1_open / t_open - 1) * 100),
            "t1ClosePct": (None if t1_close is None else (t1_close / t_open - 1) * 100),
            "t1OpenFromClosePct": (None if (t1_open is None or not _fc_ok)
                                   else (t1_open / t_close - 1) * 100),
            "t1CloseFromClosePct": (None if (t1_close is None or not _fc_ok)
                                    else (t1_close / t_close - 1) * 100)}


def backfill_date(db: Any, date: str, *, fetch=None, max_n: int = DAILY_FETCH_CAP,
                  today: str | None = None) -> dict:
    """单日回填：候选 → TDX 日线 → 双口径 → 落库 + 日档 outcome 块（写路径 B）。

    fetch 参数=测试注入（默认 tdx_daily_bars.fetch_daily_bars，进程缓存）；
    预算（红线 10 轮询型源）：每股 1 发零重试循环；**实际外呼配额按调用日**
    （quota:{today} 弹前门控，lookback 跨目标日共享，日 ≤30 发）；目标日已 ok 档
    不重取；absent/partial 档每 EOD 槽允许一次重取（次日自愈补 t1/补棒，有界
    非循环）；超帽 skippedByCap 披露。
    """
    if fetch is None:
        from backend.operations import tdx_daily_bars
        fetch = tdx_daily_bars.fetch_daily_bars
    run_day = today or time.strftime("%Y-%m-%d")
    quota_id = f"quota:{run_day}"
    quota = db[COLLECTION].find_one({"_id": quota_id}) or {}
    used = int(quota.get("used") or 0)
    meta_id = f"{date}:meta"
    meta = db[COLLECTION].find_one({"_id": meta_id}) or {}
    fetched_codes: list[str] = list(meta.get("fetchedCodes") or [])
    existing: dict[str, dict] = {}
    try:
        for d in db[COLLECTION].find({"date": date}):
            c6 = str(d.get("code") or "")[-6:]
            if c6:
                existing[c6] = d
    except Exception:
        pass   # 读失败降级：重跑仅增量（fail-visible，不阻断）
    candidates = outcome_candidates(db, date, max_n=max_n)
    if not candidates and not existing:
        block = {"state": "absent", "reason": "no_candidates", "n": 0}
        from backend.operations.auction_market_regime import set_outcome_block
        set_outcome_block(db, date, block)
        db[COLLECTION].replace_one(
            {"_id": meta_id},
            {"_id": meta_id, "date": date, "fetchedN": 0, "candidatesN": 0,
             "updatedAt": _now_iso()}, upsert=True)
        return {"ok": True, "date": date, "candidatesN": 0, "writtenN": 0,
                "state": "absent"}
    skipped_cap: list[str] = []
    ok_n = absent_n = 0
    for cand in candidates:
        code = cand["code"]
        prev = existing.get(code)
        if (prev is not None and prev.get("state") == "ok"
                and "t1CloseFromClosePct" in prev):
            continue   # 已有 ok 档且含 close 锚：不重取（幂等，bars 确定性）；
                       # 旧档缺 close 锚键→重取一次自愈（双锚同落裁决迁移）；
                       # absent/partial 档每 EOD 槽允许一次重取（有界非循环）
        if used >= max_n:
            skipped_cap.append(code)
            continue
        try:
            from backend.operations.kpl_theme_store import record_api_calls
            record_api_calls(db, date, ("tdx_outcome",))
        except Exception:
            pass   # 计数失败不阻断回填（advisory）
        bars = fetch(code, offset=BAR_OFFSET) or {}
        used += 1
        fetched_codes.append(code)
        t_bar = (bars or {}).get(date)
        sealed_t = _sealed_t(code, bars, date)
        t1 = _t1_block(code, bars, date)
        t_open = _fnum((t_bar or {}).get("open"))
        doc = {"_id": f"{date}:{code}", "date": date, "code": code,
               "srcs": cand["srcs"],
               "isAbsorb": ("selection:absorb" in cand["srcs"]
                            or "roster:absorb" in cand["srcs"]),
               "isLock": ("selection:lock" in cand["srcs"]
                          or "roster:lock" in cand["srcs"]),
               "sealedT": sealed_t, **t1,
               "tOpen": t_open,
               "tClose": _fnum((t_bar or {}).get("close")),
               "state": ("absent" if sealed_t is None
                         else ("partial_t1_pending" if t1["t1OpenPct"] is None
                               and t1["t1ClosePct"] is None else "ok")),
               "limitRatio": None, "fetchedAt": _now_iso()}
        if sealed_t is not None:
            from backend.core.limit_rules import limit_ratio
            doc["limitRatio"] = limit_ratio(code)
        if doc["state"] == "absent":
            absent_n += 1
        else:
            ok_n += 1
        existing[code] = doc
        db[COLLECTION].replace_one({"_id": doc["_id"]}, doc, upsert=True)
    db[COLLECTION].replace_one(
        {"_id": quota_id},
        {"_id": quota_id, "runDay": run_day, "used": used,
         "cap": max_n, "updatedAt": _now_iso()}, upsert=True)
    db[COLLECTION].replace_one(
        {"_id": meta_id},
        {"_id": meta_id, "date": date, "fetchedCodes": fetched_codes,
         "fetchedN": len(fetched_codes), "candidatesN": len(candidates),
         "writtenN": ok_n + absent_n, "skippedByCap": skipped_cap,
         "quotaId": quota_id, "updatedAt": _now_iso()}, upsert=True)
    # 写路径 B：marketRegime 日档 outcome 块（absorb 存活率 + t1 溢价分位）——
    # **从库读全量档聚合**（单源）：同日重跑/预算耗尽日不清空既有聚合
    # （fail-visible：既有事实保留），增量取数后合并重算
    sealed_list: list[bool] = []
    absorb_sealed: list[bool] = []
    t1_opens: list[float] = []
    t1_closes: list[float] = []
    t1_closes_fc: list[float] = []
    absent_n = 0
    for code, d in existing.items():
        st = d.get("sealedT")
        if st is None:
            absent_n += 1
        else:
            sealed_list.append(st)
            if d.get("isAbsorb"):
                absorb_sealed.append(st)
        if d.get("t1OpenPct") is not None:
            t1_opens.append(d["t1OpenPct"])
        if d.get("t1ClosePct") is not None:
            t1_closes.append(d["t1ClosePct"])
        if d.get("t1CloseFromClosePct") is not None:
            t1_closes_fc.append(d["t1CloseFromClosePct"])
    total_n = len(existing)
    from backend.analysis.hotlist.auction_strength import _quantile
    block = {"state": "ok" if total_n else "absent", "n": total_n, "absentN": absent_n,
             "sealedTN": len(sealed_list),
             "sealedTRate": (sum(1 for v in sealed_list if v) / len(sealed_list))
             if sealed_list else None,
             "absorbN": len(absorb_sealed),
             "absorbSurvivedN": sum(1 for v in absorb_sealed if v),
             "absorbSurvivalRate": (sum(1 for v in absorb_sealed if v)
                                    / len(absorb_sealed)) if absorb_sealed else None,
             "t1OpenPctMedian": _quantile(t1_opens, 0.5),
             "t1ClosePctMedian": _quantile(t1_closes, 0.5),
             "t1OpenN": len(t1_opens), "t1CloseN": len(t1_closes),
             # close 锚隔夜主口径（裁决 2026-11-21 双锚同落）
             "t1CloseFromClosePctMedian": _quantile(t1_closes_fc, 0.5),
             "t1CloseFromCloseN": len(t1_closes_fc)}
    try:
        from backend.operations.auction_market_regime import set_outcome_block
        set_outcome_block(db, date, block)
    except Exception:
        pass   # 日档块失败不阻断观测档落库（fail-visible，独立轨道）
    return {"ok": True, "date": date, "candidatesN": len(candidates),
            "writtenN": ok_n + absent_n, "absentN": absent_n,
            "totalN": total_n, "fetchedN": ok_n + absent_n,
            "quotaUsed": used, "skippedByCap": skipped_cap, "outcome": block}


def backfill(db: Any, dates: list[str] | None = None, *,
             lookback: int = LOOKBACK_DAYS) -> dict:
    """多日回填（盘后槽 lookback 自愈 / CLI 显式日期）；单日失败只记该日。"""
    if dates is None:
        from backend.operations.theme_leader_baseline import trading_dates
        today = time.strftime("%Y-%m-%d")
        all_days = trading_dates(db, "2000-01-01", today)
        dates = list(all_days)[-lookback:]
    results = []
    for d in dates:
        try:
            results.append(backfill_date(db, d))
        except Exception as exc:   # noqa: BLE001 — 单日失败不拖垮整批（advisory）
            results.append({"ok": False, "date": d,
                            "error": f"{type(exc).__name__}: {exc}"})
    return {"ok": all(r.get("ok") for r in results), "results": results}


def main(argv: list[str] | None = None) -> int:   # pragma: no cover - CLI 入口
    """CLI：python -m backend.operations.auction_outcome [DATE ...]（缺省=lookback 自愈）。"""
    import argparse
    from backend.data.repositories.repository_factory import (
        get_runtime_mongodb_database)
    p = argparse.ArgumentParser(description="竞价形态结局回填（双口径，TDX 日线）")
    p.add_argument("dates", nargs="*", help="交易日（缺省=最近 3 交易日自愈）")
    args = p.parse_args(argv)
    if not outcome_enabled():
        print("AUCTION_OUTCOME_ENABLED=0，结局回填关闭")
        return 1
    res = backfill(get_runtime_mongodb_database(), args.dates or None)
    print(res)
    return 0 if res["ok"] else 2


if __name__ == "__main__":   # pragma: no cover
    sys.exit(main())
