# -*- coding: utf-8 -*-
"""试盘字段自建派生（kpl_bidding_series 官方 socket 序列 → 试盘语义行）。

背景（2026-11-16 复盘代办 item11「今日必须解决」+ 预登记 §7.7 用户裁决）：
试盘六字段 = WzsLinker 对委买额自采序列的统计（首帧/首加/峰值/末帧），非 KPL
推送字段——我方 kpl_bidding_series（socket pid=8 官方序列，5s tick）可计算同
语义观测值。对拍锚点：11-13 真值 605255 last_amount=8980000 与 MBL col4
（冻结委买额）精确一致 → 委买额同语义。

派生口径（仅消费 roster 实读字段，其余不猜不补 0）：
- jj_percent / pct0925 / p0925（09:25 撮合开盘涨幅/价）**单主链=MBL 撮合后冻结
  快照**（kpl_auction_matched，2026-11-20 App 源码定案：MorningBiddingList 撮合后
  col5/col2；原 Type=7 幻影退役）。**2026-11-20 用户裁决：其他兜底替代源删除**——
  TDX open_pct 应急链整链退役（代码+字段归档删除）；不回退窗内 MBL/bid/末帧观测值
  （过程量≠开盘）；MBL 榜外股=腾讯补源（2026-11-20 用户裁决，open0925Src=
  "tencent_open" 逐股披露）；两源皆缺位股如实 None（缺席优于替代源）；
  掉池股早退值=App 同屏口径（披露）；jjSource/jjFrozen 逐行披露
- pct0915 = 竞价涨幅（09:15 竞价，与 09:25 开盘涨幅两时点分列展示）：权威=pid8
  序列首帧 bidding_pct（3006 退役；B 后 ≤09:15:10，3s 粒度披露）；p0915=首帧 price
  （jj915Src=series_first 逐行披露）
- first/last/max_amount = 首帧/末帧/峰值帧 zt_buy_amount（委买额时序统计）
- first_add         = 首笔观测追加委买增量（tick 分笔首正 delta，2026-11-18
  用户裁决：首加额按 tick 分笔计算，非 KPL 推送字段；稀疏采样观测口径，
  与 Wzs 高频自采统计的粒度差登记于 docs §7.12/§7.15）
- start/end_time    = 观测首帧 ts / 竞价结束（2026-11-20 裁决：末帧≥09:25=撮合
  时刻 09:25:00，末帧<09:25=掉池时刻披露，_capped_end）
- price/percent     = 末帧 price/pct（竞价观测值）
- circulated_value  = 末帧 real_float（bid 口径实际流通，≠Wzs 历史口径，披露）
- pre_percent       = None（昨涨幅无零外呼本地源：日线需外呼，读侧红线 9 禁；
  如需补齐走采集路径预登记，docs §7.15）
- jj_amount/jj_turnover = 竞价三字段单一投影层（auction_bidding_facts，2026-11-19
  用户裁决）：公布值（留池真 0 保留）→ 掉池股 col10 窗内末帧虚拟观测 → 派生换手；
  净额状态门缺位（未公布 None，不烘 0）；jjAmountSrc/jjTurnoverSrc 逐行披露。
  投影全源读失败/无该股 → 缺位 None（2026-11-20 单主链裁决：旧链 MBL冻结→bid冻结→
  序列末帧观测兜底 legacy_fallback 双轨删除，红线 1）
- pre_percent       = None（roster 链 row_basis → preseal=False → 分母=代码口径
  limit；WzsLinker 昨涨停行 pre_percent=limit，比值数学等价；ST 由 bre.st_name_fix
  名称补正，不依赖 pre_percent 探测）
- universe = 序列内 zt_buy_amount>0 的股（委买额可见 ⊇ 试盘页宇宙，语义偏移
  记录于 docs §7.9；roster 自带 中热×mid50_95×撤减 过滤）
- bk_name = 同日 kpl_morning_bidding_raw col11 板块 join（2026-11-19 裁决 1+2 增
  纯库读回退链：同日 raw → 最近前日 raw 档 → 同日 pid8 bid lane plate；逐股源
  bkNameSrc 披露；板块归属主链靠 bk_name
  桥接：11-13 真值验证无 bk_name → mappedN=0 第三源静默死亡；注入后 mappedN/
  归属/入选与 WzsLinker 真值形态完全等价，见 tests test_historical_equivalence_1113）

终值/撮合权威=MBL 撮合后冻结快照（kaipanla MorningBiddingList，复用 auction_bidding_direct；
2026-11-20 App 源码定案，原盯盘 Type=7 幻影退役）；wzslinker 代理退出接入路径。过程序列=pid8 socket。
"""
from __future__ import annotations

import math
from typing import Any

COLLECTION_SERIES = "kpl_bidding_series"
COLLECTION_MBL_RAW = "kpl_morning_bidding_raw"



def _f(v: Any) -> float | None:
    """数值消毒（与 auction_strength.fnum 同口径：NaN/Inf → None，不伪装 0）。"""
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def derive_trial_rows_from_series(db: Any, date: str) -> tuple[dict[str, dict], dict]:
    """序列档 → 试盘语义行（纯库读零外呼零写）。

    返回 (rows, state)：rows = dict[code→字段]（与历史试盘行同形，可直接
    进 trial_strength_roster）；state 结构化透出缺席/降级原因（§4.0）。
    """
    state: dict[str, Any] = {"state": "absent", "source": "kpl_bidding_series_derived"}
    try:
        from backend.services.kpl_daban_archiver import (
            derive_stock_series_facts, load_bidding_series)
        sdoc = load_bidding_series(db, date)
    except Exception as exc:  # noqa: BLE001 — 读失败结构化透出，不阻断调用方
        return {}, {**state, "reason": f"series_read_failed:{type(exc).__name__}"}
    if not sdoc:
        return {}, {**state, "reason": "no_series_archive"}
    all_ticks = sdoc.get("ticks") or []
    # tick 时效窗防御 [09:15, 09:27)（2026-11-17 双教训，档内已污染时保护重导出）：
    # ① 早于 09:15 = 盘前陈旧态（09:00 交易门禁后会话爆发推昨日终态页，污染
    #   first 基线）；② 晚于 09:27 = 冻结后/连续竞价 regime（09:32 tick 使
    #   selectedN 1→0 实证，污染 last 口径）。early/lateTicksFiltered 计数留痕。
    from datetime import datetime, timedelta, timezone as _tz
    _CST = _tz(timedelta(hours=8))
    _LO, _CUT = 9 * 3600 + 15 * 60, 9 * 3600 + 27 * 60
    ticks, n_early, n_late = [], 0, 0
    for t in all_ticks:
        ts = t.get("ts")
        if not isinstance(ts, (int, float)):
            continue
        dt = datetime.fromtimestamp(ts, _CST)
        hm = dt.hour * 3600 + dt.minute * 60 + dt.second
        if hm < _LO:
            n_early += 1
        elif hm >= _CUT:
            n_late += 1
        else:
            ticks.append(t)
    ticks.sort(key=lambda t: t.get("ts") or 0)   # 时序确定（first_add 分笔依赖）
    facts = derive_stock_series_facts(ticks)
    # 逐股有序委买额历史（first_add=首正增量；缺值帧不配对，不猜）
    hist: dict[str, list] = {}
    last_it: dict[str, dict] = {}   # 末帧原始行（real_float 不在 facts 白名单，直读）
    for t in ticks:
        for it in t.get("it") or []:
            sid = str(it.get("s") or "")
            if sid:
                hist.setdefault(sid, []).append(_f(it.get("zt_buy_amount")))
                last_it[sid] = it
    # bk_name 板块 join（同日 MBL raw col11）：缺 bk_name → 桥接失败 → mappedN=0
    # 第三源静默死亡（11-13 真值验证发现的要害，历史验证见测试）
    plates: dict[str, str] = {}
    plate_source_error = None
    try:
        mbl = db[COLLECTION_MBL_RAW].find_one({"_id": date}, {"rows": 1}) or {}
        for c, r in (mbl.get("rows") or {}).items():
            c6 = str(c)[-6:]
            p = str((r or {}).get("plate") or "").strip()
            if p:
                plates[c6] = p
    except Exception as exc:  # noqa: BLE001 — join 失败结构化留痕，不阻断派生
        plate_source_error = f"mbl_plate_join_failed:{type(exc).__name__}"
    # 2026-11-19 裁决 1+2：bk_name 纯库读回退源①=最近前日 MBL raw 档（09:26 读口
    # 同日 raw 未落库时板块桥接不再静默死亡；_id<date 倒序首条=最近归档日）
    plates_prev: dict[str, str] = {}
    try:
        pm = db[COLLECTION_MBL_RAW].find_one({"_id": {"$lt": date}},
                                             sort=[("_id", -1)],
                                             projection={"rows": 1}) or {}
        for c, r in (pm.get("rows") or {}).items():
            p = str((r or {}).get("plate") or "").strip()
            if p:
                plates_prev[str(c)[-6:]] = p
    except Exception:  # noqa: BLE001 — 回退源失败不阻断（同日源仍可用）
        plates_prev = {}
    # bid 通道 plate join（2026-11-19 裁决 1+2：bk_name 回退源②=pid8 bid lane
    # plate pos11；jj 终值兜底已随 2026-11-20 单主链裁决删除，仅板块 join 保留）
    bid_frozen: dict[str, dict] = {}
    try:
        pool = db["kpl_daban_pool"].find_one({"_id": date}, {"bid_items": 1}) or {}
        for i in pool.get("bid_items") or []:
            c6 = str((i or {}).get("stock_id") or "")[-6:]
            if c6:
                bid_frozen[c6] = {
                    "plate": str((i or {}).get("plate") or "").strip() or None}
    except Exception:  # noqa: BLE001 — bid 读失败不阻断（MBL/序列仍可用）
        bid_frozen = {}
    # 终值权威=MBL 撮合后冻结快照（kpl_auction_matched，2026-11-20 App 源码定案：
    # MorningBiddingList 撮合后 col5/8/7；原 Type=7 幻影退役；全面对齐 App、单主链）。
    # 供给=raw 冻结快照零外呼投影/直采兜底（auction_bidding_direct）；未落库/
    # 非覆盖股=缺位披露（2026-11-20 单主链裁决：TDX 应急链退役，无替代源）。
    # 跨会话合同：rows[code]={pct,price,amount,turnover,end_time}（pct=撮合终值；
    # price 仅快照<09:30 在场；掉池股早退值=App 同屏口径披露）。
    matched: dict = {}
    matched_sup: dict = {}
    try:
        mdoc = db["kpl_auction_matched"].find_one(
            {"_id": date}, {"rows": 1, "supplement_rows": 1}) or {}
        matched = mdoc.get("rows") or {}
        # 腾讯补源（2026-11-20 用户裁决）：MBL 榜外股开盘撮合价/涨幅；
        # 主源优先（同股 MBL 在场时补源行不消费），逐股 open0925Src="tencent_open" 披露
        matched_sup = mdoc.get("supplement_rows") or {}
    except Exception:  # noqa: BLE001 — 读失败不阻断（缺位+披露）
        matched = {}
    # 竞价三字段单一投影层（2026-11-19 用户裁决：净额/成交额/换手状态门投影，
    # 纯库读零外呼；jj_percent 链不接投影——开盘涨幅语义独立，见头注）
    trio_facts: dict = {}
    trio_state: dict = {}
    try:
        from backend.operations.auction_bidding_facts import resolve_bidding_trio
        _trio = resolve_bidding_trio(db, date)
        trio_facts, trio_state = _trio["facts"], _trio["state"]
        trio_census = _trio["census"]
    except Exception as exc:  # noqa: BLE001 — 投影失败不阻断（旧链兜底+披露）
        trio_census = {}
        trio_state = {"state": f"trio_failed:{type(exc).__name__}"}

    def _hmss(ts: Any) -> str | None:
        if not isinstance(ts, (int, float)):
            return None
        return datetime.fromtimestamp(ts, _CST).strftime("%H:%M:%S")

    def _capped_end(last: dict) -> str | None:
        """竞价结束（2026-11-20 用户裁决）：末帧≥09:25:00 = 在池观测至采集窗尾
        → 撮合时刻 09:25:00；末帧<09:25 = 掉池/撤单断流 → 末帧（掉池时刻披露）。"""
        hm = _hmss((last or {}).get("ts"))
        if hm is None:
            return None
        return "09:25:00" if hm >= "09:25:00" else hm

    rows: dict[str, dict] = {}
    plate_hit = 0
    plate_src_n: dict = {}
    first_add_n = 0
    float_n = 0
    frozen_n = 0
    open_n = 0
    open_sup_n = 0
    first0915_n = 0
    for code, f in facts.items():
        first, last, mx = f.get("first"), f.get("last"), f.get("max")
        last_amount = _f((last or {}).get("zt_buy_amount"))
        if not last or last_amount is None or last_amount <= 0:
            continue  # 委买额不可见 → 不在试盘宇宙（如实缺席，不补 0）
        c6p = str(code)[-6:]
        plate = plates.get(c6p)
        bk_src = "mbl_same" if plate else None
        if not plate:
            plate = plates_prev.get(c6p)
            bk_src = "mbl_prev" if plate else None
        if not plate:
            plate = (bid_frozen.get(c6p) or {}).get("plate") or None
            bk_src = "bid_plate" if plate else None
        if plate:
            plate_hit += 1
            plate_src_n[bk_src] = plate_src_n.get(bk_src, 0) + 1
        # 首加额=首笔观测追加委买增量（连续两帧均有限且后>前）
        h = hist.get(code) or []
        first_add = next((b - a for a, b in zip(h, h[1:])
                          if a is not None and b is not None and b > a), None)
        if first_add is not None:
            first_add_n += 1
        rf = _f((last_it.get(code) or {}).get("real_float"))
        if rf is not None:
            float_n += 1
        c6 = str(code)[-6:]
        mt = matched.get(c6) or {}
        st = matched_sup.get(c6) or {}
        # 开盘涨幅（09:25 撮合开盘）主源=MBL 撮合终值（2026-11-20 用户裁决：
        # TDX 应急/窗内观测回退全删）；MBL 榜外股=腾讯补源（2026-11-20 用户裁决：
        # 09:26 前补开盘撮合价，qt.gtimg 窗口实测语义，supplement_state 审计）；
        # 两源皆缺位 → None（缺席披露）
        if _f(mt.get("pct")) is not None:
            open_pct = _f(mt.get("pct"))
            # 半缺位防制：price 仅在 pct 在场时顺带取（pct 缺=整行缺席披露）
            open_pr = _f(mt.get("price"))
            open_src = "mbl_terminal"
        elif _f(st.get("pct")) is not None:
            open_pct = _f(st.get("pct"))
            open_pr = _f(st.get("price"))
            open_src = "tencent_open"
            open_sup_n += 1
        else:
            open_pct = open_pr = open_src = None
        if open_src is not None:
            open_n += 1
        # jj_percent 与开盘涨幅同链（终值语义独立于 trio 投影，见头注）
        jj_pct = open_pct
        jj_src = open_src
        # 竞价成交额/换手：接投影层（公布值→col10 虚拟观测→派生换手；净额状态门
        # 缺位不烘 0）；投影无该股（全源读失败降级）→ 旧链观测兜底 + 披露
        fact = trio_facts.get(c6)
        if _f(mt.get("amount")) is not None or _f(mt.get("turnover")) is not None:
            # MBL 撮合终值优先（掉池股早退值=App 同屏口径，socket 无此块）
            jj_amt = _f(mt.get("amount"))
            jj_amt_src = "mbl_terminal" if jj_amt is not None else None
            jj_tur = _f(mt.get("turnover"))
            jj_tur_src = "mbl_terminal" if jj_tur is not None else None
        elif open_src == "tencent_open":
            # 2026-11-20 用户裁决：补源股额/换手=腾讯源独占（池兜底计算结果不对，
            # 不回退 trio 投影/bid 通道）；逐笔缺 → None 缺席披露，不伪装
            jj_amt = _f(st.get("amount"))
            jj_amt_src = "tencent_open" if jj_amt is not None else None
            jj_tur = _f(st.get("turnover"))
            jj_tur_src = "tencent_open" if jj_tur is not None else None
        elif _f(st.get("amount")) is not None or _f(st.get("turnover")) is not None:
            # 腾讯补源成交额/换手（field37/38 窗口实测语义，来源逐股披露）
            jj_amt = _f(st.get("amount"))
            jj_amt_src = "tencent_open" if jj_amt is not None else None
            jj_tur = _f(st.get("turnover"))
            jj_tur_src = "tencent_open" if jj_tur is not None else None
        elif fact is not None:
            jj_amt = fact["bidding_amount"]
            jj_amt_src = fact["bidding_amount_src"]
            jj_tur = fact["bidding_turnover"]
            jj_tur_src = fact["bidding_turnover_src"]
        else:
            # 单主链裁决（2026-11-20）：旧链观测兜底（legacy_fallback）删除，
            # 投影无该股=缺位 None + src None（fail-visible，不烘替代源值）
            jj_amt = jj_tur = None
            jj_amt_src = jj_tur_src = None
        is_frozen = jj_src is not None
        if is_frozen:
            frozen_n += 1
        # 竞价涨幅（09:15 竞价）：权威=pid8 序列首帧（3006 退役，B 后 ≤09:15:10，
        # 3s 粒度披露）；p0915 同取首帧 price
        pct915 = _f(first.get("bidding_pct"))
        src915 = "series_first" if pct915 is not None else None
        if src915 == "series_first":
            first0915_n += 1
        rows[code] = {
            "code": code,
            "bk_name": plate,   # 桥接主链靠它；缺 → 板块归属缺席（fail-visible）
            "bkNameSrc": bk_src,   # 同日 MBL/前日 MBL/pid8 plate/None（裁决 1+2 披露）
            "jj_percent": jj_pct,
            "jj_amount": jj_amt,
            "jj_turnover": jj_tur,
            "jjAmountSrc": jj_amt_src,
            "jjTurnoverSrc": jj_tur_src,
            "jjSource": jj_src,
            "jjFrozen": is_frozen,
            "p0915": _f((first or {}).get("price")), "pct0915": pct915, "jj915Src": src915,
            "p0925": open_pr, "pct0925": open_pct, "open0925Src": open_src,
            "first_amount": _f(first.get("zt_buy_amount")) if first else None,
            "first_add": first_add,
            "max_amount": _f(mx.get("zt_buy_amount")) if mx else None,
            "last_amount": last_amount,
            "start_time": _hmss((first or {}).get("ts")),
            # 竞价结束（2026-11-20 用户裁决）：撮合在 09:25:00 结构性结束——末帧
            # 晚于撮合时刻=在池被观测至采集窗尾（[09:15,09:27) 3s 重请求，窗尾
            # 09:26:57 同值无信息量）→ 显示撮合时刻 09:25:00；末帧早于 09:25 =
            # 掉池/撤单断流 → 保留末帧作掉池时刻披露（603030 锚）。MBL 主源 17
            # 列无时点列（end_time 恒 None）→ 实际全走本回退。
            "end_time": (mt.get("end_time") or _capped_end(last)),
            "price": _f(last.get("price")),
            "percent": _f(last.get("pct")),
            "circulated_value": rf,
            "pre_percent": None,   # 无零外呼本地源（§7.15，不猜不补 0）
        }
    if not rows:
        return {}, {**state, "reason": "no_ztbuy_visible"}
    out = {**state, "state": "ok", "n_rows": len(rows),
           "tickN": len(ticks),
           "earlyTicksFiltered": n_early, "lateTicksFiltered": n_late,
           "plateJoinedN": plate_hit,
           "firstAddN": first_add_n, "floatJoinedN": float_n,
           "frozenJoinedN": frozen_n,
           "open0925N": open_n,
           "open0925SupN": open_sup_n,
           "open0925MissingN": len(rows) - open_n,
           "seriesFirst0915N": first0915_n,
           "trioCensus": trio_census, "trioState": trio_state}
    if plate_source_error:
        out["plateSourceError"] = plate_source_error
    out["plateSrcN"] = plate_src_n   # 逐股板块源计数（裁决 1+2 披露）
    if not plates:
        out["plateMissing"] = True   # 同日 MBL raw 缺席（回退链仍可用，见 plateSrcN）
    return rows, out


def normalize_trial_time(val: object) -> object | None:
    """时间归一化（原 auction_trial_fetch 单源，2026-11-18 raw 退役下沉）：
    HHMMSS→hh:mm:ss；已带冒号原样；不可判原样返回（fail-visible 不猜不丢）。"""
    s = str(val or "").strip()
    if not s:
        return None
    if ":" in s:
        return s
    digits = s.replace(".", "")
    if digits.isdigit() and len(digits) in (5, 6):
        digits = digits.zfill(6)
        return f"{digits[:2]}:{digits[2:4]}:{digits[4:6]}"
    return s


def load_trial_rows(db: Any, date: str) -> tuple[dict[str, dict], dict]:
    """试盘行单实现（读口/leaders 共用）：官方序列派生单主链（2026-11-18
    auction_trial_raw 整集合退役，docs §7.17；无历史档回退）。异常结构化留痕不抛。"""
    try:
        return derive_trial_rows_from_series(db, date)
    except Exception as exc:  # noqa: BLE001 — 派生失败不阻断（fail-visible）
        return {}, {"state": f"derive_failed:{type(exc).__name__}",
                    "source": "kpl_bidding_series_derived"}
