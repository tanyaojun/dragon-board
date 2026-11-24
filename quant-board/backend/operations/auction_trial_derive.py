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
- 竞价形态原料（2026-11-20 晚用户裁决：002771 承接型=真竞价龙头买入标的，
  判据与标签判定在 strength.form_tag 单源，掉池不作判据仅披露）：
  maxBidPct=竞价期最高涨幅（曾涨停判据原料）；amtAccel/amtTail=竞价额末段
  加速比/末段增量（09:19→09:22 vs 09:22→末帧，3 分钟对 3 分钟，head≤0 不
  伪装倍数）；openTs/openZlAmount=打开事件（竞价期 pct 首破涨停幅×0.99 时刻
  +该时刻委买额，撤幅窗口起点；ST 5cm 盲区由 form_tag 层 maxBidPct 先杀，
  无害）；历史日（11-19 前）bidding_amount 未启用 → amtAccel=None 不可判
- 骗炮形态守卫原料（2026-11-21 用户裁决形态全集，阈值锚定见 docs
  auction-form-tag-selection-20261120.md「骗炮形态全集」节）：
  zlMaxDrawdown=委买时间线全窗 peak→trough 最大回撤 %（撤了再挂锯齿披露；
  含 09:15-09:20 可撤单期——锯齿语义全窗，与撤幅窗口哲学不同）；
  zlTailGain=09:22→末帧委买增量（对倒比值分母；≤0 保留原值不伪装）；
  pctTailDelta=pct 时间线 09:23→末帧首尾变化（百分点，末段阴跌披露；
  09:23 后无帧→None）。三项均帧缺→None 不硬判（历史日 zt_buy_amount/
  bidding_pct 在场即可算，bidding_amount 缺只影响 amtAccel/amtTail）
- price/percent     = 末帧 price/pct（竞价观测值）
- amt0920          = 09:20 撤单截止后首个观测帧的委买额（观测值；09:20 前无帧→
  None，不补 0；实时过程表「20分后委买额」列原料，2026-11-23 用户需求）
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


def _amt_accel_ratio(amt_seq: dict) -> tuple[float | None, float | None]:
    """竞价额末段加速比（2026-11-20 晚用户裁决 absorb 判据 2）：tail=09:22→末帧
    增量 / head=09:19→09:22 增量（3 分钟对 3 分钟）；head≤0 或帧缺 → (None, tail)
    （未放量/异常不伪装倍数，fail-visible）。amt_seq: hm→amount。"""
    keys = sorted(amt_seq)

    def _at(cut: str) -> float | None:
        prev = None
        for k in keys:
            if k > cut:
                break
            prev = amt_seq[k]
        return prev

    a19, a22, aend = _at("09:19:00"), _at("09:22:00"), _at("09:25:30")
    if a19 is None or a22 is None or aend is None:
        return None, None
    head, tail = a22 - a19, aend - a22
    if head <= 0:
        return None, tail
    return tail / head, tail


def _zl_max_drawdown(zl_seq: dict) -> float | None:
    """委买时间线全窗 peak→trough 最大回撤 %（撤了再挂锯齿原料，2026-11-21
    形态全集）：遍历 hmss 字典序时序，跟踪运行峰值，max((peak-v)/peak×100)。
    全窗含 09:15-09:20 可撤单期（锯齿语义=任意时点大回撤，与 _zl_drawdown_pct
    端点撤幅窗口哲学不同）。空时间线/峰值≤0 → None（缺帧不伪装）。
    锚点：002420-11-20 两段结构 5.95 亿阴撤→瞬撤 mdd=95.7；真 lock 603324
    mdd=43.2；11-19 真 lock 000889 mdd=71.94（目标形态唯一在场实例为真锁死
    → 无区分度，strength 层降级披露不硬判，docs 登记待积累）。"""
    peak: float | None = None
    mdd = 0.0
    for hm in sorted(zl_seq):
        v = zl_seq[hm]
        if peak is None or v > peak:
            peak = v
        if peak is not None and peak > 0:
            dd = (peak - v) / peak * 100.0
            if dd > mdd:
                mdd = dd
    return mdd if (peak is not None and peak > 0) else None


def _zl_tail_gain(zl_seq: dict) -> float | None:
    """09:22→末帧委买增量（对倒比值分母，2026-11-21 形态全集）：末帧值 −
    ≤09:22:00 末值；任一端帧缺/末帧≤09:22（末段窗无观测）→ None（不配对
    不伪装）；≤0 保留原值（委买不增=卖压主导语义，strength 层 washRatio 披露）。"""
    keys = sorted(zl_seq)
    if not keys or keys[-1] <= "09:22:00":
        return None
    a22 = None
    for k in keys:
        if k > "09:22:00":
            break
        a22 = zl_seq[k]
    if a22 is None:
        return None
    return zl_seq[keys[-1]] - a22


def _pct_tail_delta(pct_seq: dict) -> float | None:
    """pct 时间线 09:23→末帧首尾变化（百分点，末段阴跌披露原料，2026-11-21
    形态全集）：末帧值 − ≥09:23:00 首帧值；09:23 后无帧 → None。
    披露不硬判：正例锚 002771-11-20 ptd=-8.97 为全场最负（打开 09:24:05 晚于
    窗起点，首尾差被打开落差主导，非阴跌）——无区分度，docs 登记待积累。"""
    keys = sorted(pct_seq)
    if not keys:
        return None
    start = None
    for k in keys:
        if k >= "09:23:00":
            start = pct_seq[k]
            break
    if start is None:
        return None
    return pct_seq[keys[-1]] - start


_FROZEN_COLLECTION = "kpl_auction_trial_frozen"
# 冻结档合同版本（派生输出字段集变更时 bump：旧版缓存读侧忽略自动重建，非第二事实源）
_FROZEN_SCHEMA = 2


_FREEZE_QUIET_SECONDS = 15.0   # 推送流静默判定窗（App 3s 节奏 × 5）


def _shanghai_now():
    from datetime import datetime, timedelta, timezone
    return datetime.now(timezone(timedelta(hours=8)))


def _series_last_ts(db: Any, date: str) -> float | None:
    """series 日 meta last_ts（best-effort：不可读按已静默，空行日本就不冻结）。"""
    try:
        meta = db[COLLECTION_SERIES].find_one({"_id": date}, {"last_ts": 1}) or {}
        ts = meta.get("last_ts")
        return float(ts) if isinstance(ts, (int, float)) else None
    except Exception:  # noqa: BLE001
        return None


def _freeze_due(db: Any, date: str) -> bool:
    """冻结写入门：历史日（<今日）首读即冻结；当日=竞价结束后推送流静默
    （2026-11-23 用户裁决：9:25 后即冻结，不等 09:35）：
    ① 09:25:30 地板——卡 09:25:00 整点会把 MBL 撮合档/公布值帧（09:25 后
       随流落档）缺席状态固化，故地板 30s 给终值帧落档窗口；
    ② 软门=series 推送流静默 ≥15s（末次推送后 MBL 撮合档/公布值帧均已
       落档，同源同流，静默⇒输入闭合）→ 实测 09:25~09:26 间冻结；
    ③ 09:28 硬兜底（消费窗 09:27 闭合后必冻结，防采集早停后永不冻结）。
    未来日不冻结。"""
    now = _shanghai_now()
    today = now.strftime("%Y-%m-%d")
    if date < today:
        return True
    if date != today:
        return False
    if (now.hour, now.minute, now.second) < (9, 25, 30):
        return False
    if (now.hour, now.minute) >= (9, 28):
        return True
    last = _series_last_ts(db, date)
    return last is None or (now.timestamp() - last) >= _FREEZE_QUIET_SECONDS


def _save_frozen_trial(db: Any, date: str, rows: dict, meta: dict) -> None:
    """冻结写（replace 幂等，upsert）：provenance 齐备；tick 计数 best-effort
    （计数失败不阻断冻结，None 留痕）。"""
    tick_n = None
    try:
        tick_n = db[COLLECTION_SERIES].count_documents(
            {"date": date, "it": {"$exists": True}})
    except Exception:  # noqa: BLE001 — provenance best-effort
        pass
    db[_FROZEN_COLLECTION].replace_one({"_id": date}, {
        "_id": date, "date": date, "rows": rows, "meta": meta,
        "frozen_at": _shanghai_now().timestamp(),
        "frozen_phase": "ended_or_hist", "tick_n_at_freeze": tick_n,
        "schema": _FROZEN_SCHEMA}, upsert=True)


def _amt0920(zl_seq: dict) -> float | None:
    """09:20 撤单截止后首个观测帧的委买额（观测值，缺帧如实 None，不补 0）。
    实时过程表「20分后委买额」列原料（2026-11-23 用户需求）。"""
    for hm in sorted(zl_seq):
        if hm >= "09:20:00":
            return zl_seq[hm]
    return None


def _peak_frame_features(zb_seq: list, amt_seq: dict) -> dict:
    """峰值额过程特征族（2026-11-21 用户裁决：真旗/骗炮必须从竞价试盘
    过程分开，§18 帧形态对照镇定）。全部 fail-visible None，本层只出原料，
    门/排序/阈值待 20 日样本分组回测后裁决。

    输入：zb_seq=帧级委买序列（hist，含 None 帧，与首末帧同源）；
    amt_seq={hm: bidding_amount} 时间序（累计成交额）。
    f1 首帧委买占比（后建板检测：002420-11-19 骗炮首帧仅峰 1%）
    f2 单帧最大撤幅（瞬撤检测：002420-11-20 单帧 -95.6% vs 002771 平滑撤）
    f3 尾段成交增量占比（末段抢筹；末两不同时刻帧；<2 帧 None）
    f4 末委/成交比（挂吃平衡：1.0=挂多少吃多少承接虚 vs 高=封死/积压）
    f5 撤后回升幅度（低点→末帧回升）"""
    zb = [v for v in zb_seq if v is not None]
    out = {"f1": None, "f2": None, "f3": None, "f4": None, "f5": None}
    if not zb:
        return out
    peak = max(zb)
    if peak > 0:
        out["f1"] = zb[0] / peak * 100
        out["f5"] = (zb[-1] - min(zb)) / min(zb) * 100 if min(zb) > 0 else None
    drops = [(zb[i - 1] - zb[i]) / zb[i - 1] * 100 for i in range(1, len(zb))
             if zb[i - 1] is not None and zb[i - 1] > 1e6 and zb[i] is not None]
    if drops:
        out["f2"] = max(drops)
    # review F11：显式时序排序（同族 _amt_accel_ratio/_zl_max_drawdown 一致，
    # 防未来重构引入乱序）
    vals = sorted((hm, v) for hm, v in amt_seq.items() if v is not None)
    if len(vals) >= 2 and vals[-1][1] > 0:
        out["f3"] = (vals[-1][1] - vals[-2][1]) / vals[-1][1] * 100
    if zb_seq and zb_seq[-1] is not None and vals and vals[-1][1] > 0:
        out["f4"] = zb_seq[-1] / vals[-1][1]
    return out


def _amt_all_zero(amt_seq: dict) -> bool | None:
    """纯排单指纹原料（2026-11-21 五样本登记候选 8，docs 五样本节规律二）：
    竞价窗内 bidding_amount 时间线全 0 = 曾涨停股排单表演（涨停价上无人成交
    也无人卖，委买巨量纯表演；tick pct 钉死是残余排单撑出的假参考价）。时间
    线无有效帧（历史日 bidding_amount 未启用）→ None 不硬判；任一帧 >0 →
    False；否则 True。锚点：600770/603931/600520-11-20 全 0=True；002579/
    002077 有成交=False。判据/聚合消费在 strength 层（marketRegime 纯排单
    占比），本层只出原料。"""
    vals = [v for v in amt_seq.values() if v is not None]
    if not vals:
        return None
    return all(v <= 0 for v in vals)


def _pct_low_after_open(pct_seq: dict, open_ts: str | None) -> float | None:
    """打开事件后 pct 最低点（002579 实锤 pctTailDelta 端点失真的变体原料，
    2026-11-21 五样本登记候选 7）：打开时刻（openTs，_open_event 产出）之后的
    pct 最低帧值；末帧回抽幅度=末帧 tick pct − 本值（rebound）。openTs 缺
    （未封板/未打开）→ None；无 pct 帧 → None。诊断脚本观察变体消费，不进
    form_tag 硬判。"""
    if not open_ts:
        return None
    vals = [v for hm, v in sorted(pct_seq.items()) if hm >= open_ts]
    return min(vals) if vals else None


def _open_event(pct_seq: dict, zl_seq: dict, lim: float) -> tuple[str | None, float | None]:
    """打开事件（2026-11-20 晚用户裁决 absorb 判据 1 的竞价期原料）：竞价期内
    pct **曾达涨停幅×0.99 之后**首次跌破的时刻与该时刻委买额（打开后撤幅窗口
    起点）。首帧即低于涨停、后拉升封板再破的形态（夹具 605999 型）打开时刻=封
    板后的首破，非首帧；从未封板（603030 型）→ (None, None)（配合 form_tag 层
    maxBidPct 曾涨停判据一致）。ST 5cm 探测盲区（lim 按代码前缀，ST 名修正仅
    在 strength 层）→ 打开事件不触发，form_tag=None 披露。"""
    floor = lim * 0.99
    sealed = False
    for hm in sorted(pct_seq):
        v = pct_seq[hm]
        if not sealed:
            if v >= floor:
                sealed = True
            continue
        if v < floor:
            return hm, zl_seq.get(hm)
    return None, None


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
    # 竞价形态原料时间线（2026-11-20 晚用户裁决 absorb 判据）：pct→竞价期最高
    # 涨幅（曾涨停判据）；amt→末段加速比（承接判据）。同帧多页拼合同股重复
    # 条目后写覆盖（较新页快照）；hmss 字典序=时序。
    pct_tl: dict[str, dict] = {}
    amt_tl: dict[str, dict] = {}
    zl_tl: dict[str, dict] = {}
    for t in ticks:
        _ts = t.get("ts")
        try:
            _hm = datetime.fromtimestamp(_ts, _CST).strftime("%H:%M:%S")
        except Exception:
            _hm = None
        for it in t.get("it") or []:
            sid = str(it.get("s") or "")
            if sid:
                hist.setdefault(sid, []).append(_f(it.get("zt_buy_amount")))
                last_it[sid] = it
                if _hm:
                    _pv = _f(it.get("bidding_pct"))
                    if _pv is not None:
                        pct_tl.setdefault(sid, {})[_hm] = _pv
                    _av = _f(it.get("bidding_amount"))
                    if _av is not None:
                        amt_tl.setdefault(sid, {})[_hm] = _av
                    _zv = _f(it.get("zt_buy_amount"))
                    if _zv is not None:
                        zl_tl.setdefault(sid, {})[_hm] = _zv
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
    # bid 通道日档 join（kpl_daban_pool lane=bid，与试盘序列同源 pid8）：plate=pos11
    # 板块名（bk_name 回退源）、state=pos9 连板状态（试盘行连板字段单源）
    bid_lane: dict[str, dict] = {}
    try:
        pool = db["kpl_daban_pool"].find_one({"_id": date}, {"bid_items": 1}) or {}
        for i in pool.get("bid_items") or []:
            c6 = str((i or {}).get("stock_id") or "")[-6:]
            if c6:
                bid_lane[c6] = {
                    "plate": str((i or {}).get("plate") or "").strip() or None,
                    "state": (i or {}).get("state") or None}
    except Exception:  # noqa: BLE001 — bid 读失败不阻断（MBL/序列仍可用）
        bid_lane = {}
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
    zl_timeline_n = 0
    zl_tail_gain_n = 0
    pct_tail_n = 0
    amt_all_zero_n = 0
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
            plate = (bid_lane.get(c6p) or {}).get("plate") or None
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
        # 竞价形态原料（2026-11-20 晚用户裁决 absorb 判据）：maxBidPct=竞价期
        # 最高涨幅（曾涨停判据，涨停幅探测/标签判定在 strength 层单源）；
        # amtAccel/amtTail=竞价额末段加速比与末段增量（承接判据原料）；
        # openTs/openZlAmount=打开事件（首破涨停幅时刻+该时刻委买额，撤幅窗口起点）
        maxp = None
        for _pv in (pct_tl.get(code) or {}).values():
            maxp = _pv if maxp is None or _pv > maxp else maxp
        acc, amt_tail = _amt_accel_ratio(amt_tl.get(code) or {})
        # 骗炮形态守卫原料（2026-11-21 形态全集）：锯齿全窗回撤/对倒分母/
        # 末段 pct 首尾差（帧缺 None 不硬判；判据与披露裁决在 strength 层单源）
        _zl_seq = zl_tl.get(code) or {}
        _pct_seq = pct_tl.get(code) or {}
        zl_mdd = _zl_max_drawdown(_zl_seq)
        zl_gain = _zl_tail_gain(_zl_seq)
        pct_td = _pct_tail_delta(_pct_seq)
        amt_az = _amt_all_zero(amt_tl.get(code) or {})
        # 末帧 tick pct（pctGap 披露原料，2026-11-21 五样本登记候选 9）：
        # 掉池股末帧参考价与撮合终值落差=「末帧撑价假象」量化，与 end_time
        # 掉池披露互补；在池股（末帧≥09:25）gap≈0 无信息量。
        pct_last = _pct_seq[max(_pct_seq)] if _pct_seq else None
        if amt_az is True:
            amt_all_zero_n += 1
        if _zl_seq:
            zl_timeline_n += 1
        if zl_gain is not None:
            zl_tail_gain_n += 1
        if pct_td is not None:
            pct_tail_n += 1
        from backend.analysis.hotlist.auction_strength import limit_pct
        _ots, _ozl = _open_event(pct_tl.get(code) or {}, zl_tl.get(code) or {},
                                 limit_pct(str(code)[-6:]))
        # 打开后回抽幅度（2026-11-21 五样本登记候选 7 → 用户裁决兜底判据原料）：
        # 末帧 tick pct − 打开事件后 pct 最低点（002579 二次崩塌后回抽 +1.48；
        # 002077 阴跌无回抽 0.00——pctTailDelta 端点失真的修正变体）
        _pct_low = _pct_low_after_open(_pct_seq, _ots)
        pct_rebound = ((pct_last - _pct_low)
                       if (pct_last is not None and _pct_low is not None) else None)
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
            # pid8 pos9 连板状态（bid 通道日档单源）；缺位透 None → 前端 '--' 披露
            "state": (bid_lane.get(c6) or {}).get("state"),
            "jj_percent": jj_pct,
            "jj_amount": jj_amt,
            "jj_turnover": jj_tur,
            "jjAmountSrc": jj_amt_src,
            "jjTurnoverSrc": jj_tur_src,
            "jjSource": jj_src,
            "jjFrozen": is_frozen,
            "p0915": _f((first or {}).get("price")), "pct0915": pct915, "jj915Src": src915,
            "p0925": open_pr, "pct0925": open_pct, "open0925Src": open_src,
            "pctGap": ((pct_last - open_pct)
                       if (pct_last is not None and open_pct is not None) else None),
            "first_amount": _f(first.get("zt_buy_amount")) if first else None,
            "first_add": first_add,
            "max_amount": _f(mx.get("zt_buy_amount")) if mx else None,
            "last_amount": last_amount,
            "amt0920": _amt0920(zl_tl.get(code) or {}),
            "maxBidPct": maxp,
            "amtAccel": acc,
            "amtTail": amt_tail,
            "amtAllZero": amt_az,
            "pctLastTick": pct_last,
            "pctRebound": pct_rebound,
            # 峰值额过程特征族（2026-11-21 §18，真旗/骗炮区分原料，fail-visible）
            "peakFrame": _peak_frame_features(h, amt_tl.get(code) or {}),
            "openTs": _ots,
            "openZlAmount": _ozl,
            "zlMaxDrawdown": zl_mdd,
            "zlTailGain": zl_gain,
            "pctTailDelta": pct_td,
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
           "zlTimelineN": zl_timeline_n,
           "zlTailGainN": zl_tail_gain_n,
           "pctTailN": pct_tail_n,
           "amtAllZeroN": amt_all_zero_n,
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
    auction_trial_raw 整集合退役，docs §7.17；无历史档回退）+ 日终冻结派生档
    读穿缓存（2026-11-23 用户裁决：9:25 后刷新读冻结档，免逐 tick 拼接现算）。

    冻结档定位：**派生输出的缓存投影，非第二事实源**（派生算法单源不动）。
    冻结门=_freeze_due：竞价结束后推送流静默（用户裁决 2026-11-23：9:25 后
    即冻结，不等 09:35——静默时窗内 tick/MBL 撮合档/公布值帧均已随流落档，
    冻结不引入陈旧化）。冻结后该日读口直取，tick 压缩/清理不再影响试盘读；
    补录/重算属显式运维：删除对应 frozen 文档后下次读自动重建。
    provenance（frozenAt/frozenPhase/tickNAtFreeze + 原派生 meta）随 trialState
    逐次披露；缓存读/写失败透明降级实时派生并结构化留痕（fail-visible，
    不阻断不伪装）。异常结构化留痕不抛。"""
    fdoc = None
    frozen_err = None
    try:
        fdoc = db[_FROZEN_COLLECTION].find_one({"_id": date})
    except Exception as exc:  # noqa: BLE001 — 缓存读失败降级实时派生
        frozen_err = type(exc).__name__
    if fdoc and fdoc.get("rows") is not None and fdoc.get("schema") == _FROZEN_SCHEMA:
        return fdoc["rows"], {**(fdoc.get("meta") or {}),
                              "state": "frozen", "source": _FROZEN_COLLECTION,
                              "frozenAt": fdoc.get("frozen_at"),
                              "frozenPhase": fdoc.get("frozen_phase"),
                              "tickNAtFreeze": fdoc.get("tick_n_at_freeze")}
    try:
        rows, meta = derive_trial_rows_from_series(db, date)
    except Exception as exc:  # noqa: BLE001 — 派生失败不阻断（fail-visible）
        out = {"state": f"derive_failed:{type(exc).__name__}",
               "source": "kpl_bidding_series_derived"}
        if frozen_err:
            out["frozenReadError"] = frozen_err
        return {}, out
    if _freeze_due(db, date) and rows:
        try:
            _save_frozen_trial(db, date, rows, meta)
            meta = {**meta, "frozen": True}
        except Exception as exc:  # noqa: BLE001 — 冻结写失败不丢派生结果
            meta = {**meta, "freezeError": type(exc).__name__}
    if frozen_err:
        meta = {**meta, "frozenReadError": frozen_err}
    return rows, meta
