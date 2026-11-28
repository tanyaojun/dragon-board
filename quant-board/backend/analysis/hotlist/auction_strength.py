# -*- coding: utf-8 -*-
"""竞价试盘强度第三源（预登记 auction-leader-trial-strength-source-preregistration-20261115）。

选龙合同（2026-11-26 用户裁决：MBL 终值门拆；form_tag 形态三分类、mid50_95
甜区对照、marketRegime 温度计披露整体退役，历史口径 git 留档）：资格链 =
  ST 过滤 → 在池门（end_time≥09:25:00，§22：掉池但 App 同屏收录股挡外，
  对齐 §2 回测宇宙与 relay 在池过滤）→ 板块均值门（多归属 any>0）→
  中热额档 [1e8,5e8)（多归属 any）→ 金额地板 jj_amount≥3e7（§22，缺额挡外
  计数；原帧指纹①jj≤0 排单组/⑥假吃穿被地板包含归入 zero/thin 细分计数）→
  帧指纹硬剔层四条（peakFrame：f4 平衡带/f2 瞬崖/f1 后建板/深低开出货，
  §19-§20）→ peakRatio 升序每板前三 → 全局升序。peakRatio=(竞价成交额/峰值额)×100，峰值额=
  全窗委买最高观测 max_amount（口径 A，§16）。开盘涨幅来源不设门：
  pct0925=mbl_terminal 或 tencent_open 补源均同链入资格门，open0925Src 逐行
  披露来源（2026-11-20 补源裁决保留）。判据依赖撮合终值 pct0925
  ——硬闸门 process 口径（终值未到）下全 None → 0 候选 +
  reason=jj_undecidable_no_terminal（fail-visible）。run() 与读口共用单一实现。

单一事实源（AGENTS §1.2-1）：mbl_in_pool/peak_ratio/fnum/assign_root_boards
由本模块承载（禁第二套）；root 映射全链 = jiuyan_board.board_index > 板块名称桥
> 近 60 日打标分组兜底（assign_root_boards，与线上读口 get_auction_trial 同口径）；
桥接 helpers 单源在 services/jev/jiuyan_board（2026-11-15 自 api 下沉）。

fail-visible：trial_rows 缺/空 → 整源缺席 + reason（trial 单源即选股人群，不兜底选龙）；
未映射股排除计 unmappedN；无合格股 → 0 候选 + reason=no_qualified（非错误）。

分层出榜（2026-11-20 用户裁决任务 C，收敛只发生在排序/出榜层）：
- caliber="process"（过程口径）：宇宙=全试盘行，终值未到 → 全 None → 0 候选
  + reason=jj_undecidable_no_terminal（判据需要终值，缺位不伪装）。
- caliber="terminal"（终值口径榜）：宇宙=pct0925 在场行（MBL 覆盖 + 腾讯补源），
  强度输入=pct0925 撮合终值（单主链 MorningBiddingList）；§22 在池门后掉池股
  挡外（end_time≥09:25，001266 锚）。
- 09:25:40 硬闸门（label run 判）：终值到→terminal；未到→process+显式披露
  「终值未到，X 只缺席」，不回退任何替代源。采集/存储宇宙（pid8 全覆盖）不动。
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from backend.services.jev import jiuyan_board, jiuyan_industry_root

# ── 门链常量（102 日回测+消融证据=预登记 §12，alpha 主源=中热额档）──
# 板块 Σjj_amount 中热档（左闭右开，元；消融 abl_no_boardtier -0.12 vs 全门 +0.49）
# 下沿 1e8：002771 真视通 11-20 算力板额 1.x亿 出档误挡裁决放宽（§15）
MID_HOT_LO = 1e8
MID_HOT_HI = 5e8
MID_HOT_NAME = "中热 1-5亿"
# 每板前三（旧合同 max_per_board 默认）
ROSTER_MAX_PER_BOARD = 3
# 金额地板（§22）：jj_amount≥3e7 硬门；原帧指纹①jj≤0 排单组/⑥假吃穿被地板
# 包含，zero/thin 细分计数保留排单/薄单语义披露。
JJ_AMOUNT_FLOOR = 3e7

def mbl_in_pool(row: dict) -> bool:
    """MBL 在池谓词单源（§22，2026-11-24 用户裁决）：end_time≥09:25:00=
    在池观测至撮合（derive _capped_end 归一）；掉池早退/缺位=挡外。
    与 §2 回测宇宙、relay atPoolOnly 过滤同口径；掉池但 App 同屏收录
    （mbl_terminal 早退值）不再保留资格（001266 11-24 反例裁决）。
    非规范串（非 HH:MM:SS 补零格式）视为在池不可证挡外——防止第二来源
    写非补零串（如 "9:25:00"）字典序误放行（review P2，对齐 ammo 同纪律）。"""
    t = str(row.get("end_time") or "")
    return bool(re.fullmatch(r"\d{2}:\d{2}:\d{2}", t)) and t >= "09:25:00"


def peak_ratio(r: dict) -> float | None:
    """排序键单源（2026-11-21 用户裁决，口径 A 定案）：
    (竞价成交额 jj_amount / 峰值额 max_amount) × 100。
    峰值额=竞价窗内委买金额最高观测值（全窗含涨停挂单段，帧级
    zt_buy_amount max，derive 层 max_amount 单源；002771 11-20
    5.81亿 App 对拍吻合）。语义：低=封过板后撤/虚挂，高=无封板
    强承接。缺值/峰值≤0 → None（fail-visible，不伪装）。"""
    ja = fnum(r.get("jj_amount"))
    pk = fnum(r.get("max_amount"))
    if ja is None or pk is None or pk <= 0:
        return None
    return ja / pk * 100


def fnum(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    # 非有限值（NaN/±Inf）→ None（评审 2026-11-15：防 NaN 污染板 Σ 误档、
    # 防 NaN 透传比值；上游 json.loads 默许 NaN 字面量）
    return v if math.isfinite(v) else None


def assign_root_boards(rows: list[dict], db: Any) -> dict:
    """root 板块全链（线上读口同口径单源）：direct > bridge > hist；primary 单值。

    就地写 r["board"]（未归属 None）；返回 jiuyan_board meta。rows 须含 code
    （6 位）与可选 bk_name。桥接原料 300s 进程内缓存（jiuyan_board 同规）。"""
    b_idx, b_meta = jiuyan_board.board_index(db)
    root_idx = jiuyan_industry_root.root_index(db)
    root_alias = jiuyan_industry_root.root_alias_map(db)
    bridge = jiuyan_board._bridge_maps(db)
    need: set[str] = set()
    for r in rows:
        c6 = r["code"]
        b = b_idx.get(c6)
        if b:
            r["board"] = b
            continue
        bb: list[str] = []
        for n in jiuyan_board._bridge_lookup(r.get("bk_name"), bridge["maps"], bridge["inds"]):
            rn = root_idx.get(n) or root_alias.get(n, n)
            if rn and rn not in bb:
                bb.append(rn)
        if bb:
            r["board"] = bb[0]
            continue
        r["board"] = None
        need.add(c6)
    if need and bridge["hist"]:
        hist = jiuyan_board._bridge_hist(bridge["hist"], need)
        for r in rows:
            # 仅兑底本行仍无归属的（need 是 code 级：同 code 跨日多行时，不得用
            # hist 覆盖其他日期已有 direct/bridge 归属的行——2026-11-15 第三源
            # 验收发现的跨日覆盖 bug，单日/全窗口径自此一致）
            if r["code"] in need and not r.get("board") and hist.get(r["code"]):
                seen: list[str] = []
                for n in hist[r["code"]]:
                    rn = root_alias.get(n, n)
                    if rn and rn not in seen:
                        seen.append(rn)
                if seen:
                    r["board"] = seen[0]
    return b_meta


TRIAL_CALIBER_PROCESS = "process"
TRIAL_CALIBER_TERMINAL = "terminal"
TRIAL_CALIBERS = (TRIAL_CALIBER_PROCESS, TRIAL_CALIBER_TERMINAL)


def trial_strength_roster(db: Any, date: str, trial_rows: dict | None, *,
                          max_per_board: int | None = None,   # 退役参数（兼容保留，忽略）
                          tier: str | None = None,             # 退役参数（兼容保留，忽略）
                          caliber: str = TRIAL_CALIBER_PROCESS) -> tuple[list[dict], dict]:
    """第三源选龙（2026-11-26 裁决：资格链见模块头注；form_tag/甜区披露退役）。
    判据依赖撮合终值 pct0925——硬闸门 process 口径（终值未到）下
    全 None → 0 候选 + reason=jj_undecidable_no_terminal（fail-visible）。

    trial_rows = dict[code→试盘行具名字段]（run() 窗内采集 / kpl_bidding_series 派生日档）。
    返回 (rows, state)：rows = [{code, name, board, trialStrength:{rank,
    boardTrialN, caliber, peakRatio, pct0925, open0925Src, endTime,
    boardOpenMean, boardAmt, btier, lastAmount}}]
    （peakRatio 升序全局 rank，tie→code 序，§17 裁决③）；
    state = {state, date, mappedN, unmappedN, selectedN,
    frameGateHits, reason?}。
    全局每日软上限已拆除（2026-11-28 用户裁决：截断股无档页面不可见；
    出榜数=每板前三之和）。max_per_board/tier 参数退役保留兼容（忽略）。
    """
    state: dict = {"state": "ok", "date": date, "mappedN": 0, "unmappedN": 0,
                   "selectedN": 0}
    if caliber not in TRIAL_CALIBERS:
        raise ValueError(f"trial_strength_roster: 未知 caliber {caliber!r}")
    state["caliber"] = caliber
    state["selection"] = ("frame_peak: ST→在池(end_time≥09:25,§22)"
                          "→板块均值门→中热额档[1e8,5e8)→金额地板jj≥3e7(§22)"
                          "→帧指纹硬剔四条(§19-§20,①⑥归入地板)→peakRatio升序每板前三")
    if not trial_rows:
        return [], {**state, "state": "absent", "reason": "no_trial_rows"}
    rows: list[dict] = []
    for code, raw in trial_rows.items():
        c6 = str(code)[-6:]
        r = {"code": c6, **(raw or {})}
        # 过程输入=窗内竞价观测涨幅（末帧 bidding_pct，2026-11-20 裁决）；
        # 缺值 None 自然排除，不伪装 0，不回退 jj_percent（开盘涨幅语义独立）
        r["bid_observed"] = fnum(r.get("percent"))
        # 终值输入=pct0925（derive 单主链 MBL 撮合终值；非覆盖/未到=None）
        r["terminal_pct"] = fnum(r.get("pct0925"))
        rows.append(r)
    if caliber == TRIAL_CALIBER_TERMINAL:
        # 终值口径榜宇宙=pct0925 在场子集（MBL 覆盖 + 腾讯补源）；掉池股有终值
        # 行由在池门判（§22）。full_rows=过滤前全行（板块额/均值聚合用：
        # 全板试盘股求和，缺终值行也占板额）
        full_rows = list(rows)
        full_n = len(rows)
        rows = [r for r in rows if r["terminal_pct"] is not None]
        state["terminalUniverseN"] = len(rows)
        state["terminalExcludedN"] = full_n - len(rows)
    else:
        full_rows = rows
        # 过程口径：终值缺席只披露（判据需要终值，未到→全 None→不可选）
        state["terminalAbsentN"] = sum(1 for r in rows if r["terminal_pct"] is None)
    if not rows:
        return [], {**state, "state": "absent",
                    "reason": "no_terminal_covered_rows" if caliber == TRIAL_CALIBER_TERMINAL
                    else "no_trial_rows"}
    assign_root_boards(rows, db)
    bridge = jiuyan_board._bridge_maps(db)
    names = bridge.get("names") or {}
    # 桥原料降级留痕（§4.0）：stock_names 读失败 → 名称/ST 判定降级，
    # 名称类失败不像映射类有 unmappedN 可见——结构化透出，读口/run() 自然透传
    if bridge.get("sourceErrors"):
        state["bridgeDegraded"] = dict(bridge["sourceErrors"])
    mapped = [r for r in rows if r.get("board")]
    state["mappedN"] = len(mapped)
    state["unmappedN"] = len(rows) - len(mapped)
    # 资格链（2026-11-26 裁决：form_tag/来源门退役）：计数逐级 fail-visible
    # （st/pool/board/hot/frameGate/peakRatioUndecidable）。
    def _is_st(code: str) -> bool:
        return "ST" in str(names.get(code, "")).upper()

    st_n = sum(1 for r in mapped if _is_st(r["code"]))
    if st_n:
        state["stFilteredN"] = st_n
    _base = [r for r in mapped if not _is_st(r["code"])]
    # ② 在池门（§22，2026-11-24 用户裁决）：end_time≥09:25 在池观测至撮合；
    # 掉池股即使 App 同屏收录（mbl_terminal 早退值）也挡外——对齐 §2 回测
    # 宇宙与 relay 在池过滤；001266 11-24 end=09:23:48 但 matched 收录反例裁决。
    pool_n = sum(1 for r in _base if not mbl_in_pool(r))
    if pool_n:
        state["poolGateFilteredN"] = pool_n
    _pool_passed = [r for r in _base if mbl_in_pool(r)]
    # ③ 板块开盘涨幅均值门（多归属任一>0 即过，单源=jiuyan_board.
    # board_attribution；聚合宇宙=全试盘行多归属展开；缺≠≤0 不伪装）。
    # ④ 中热额档：板块 Σjj_amount∈[1e8,5e8)（多归属 any；消融证 alpha 主源）。
    # ⑤ 排序键=peakRatio（竞价成交额/峰值额×100 升序每板 top3；峰值额=
    # 全窗委买最高观测 max_amount，002771 11-20 5.81亿 对拍吻合）
    from backend.services.jev.jiuyan_board import (
        board_attribution, membership_boards)
    _attr = board_attribution(db, {r["code"]: r for r in full_rows}, date=date)
    _bp: dict[str, list[float]] = {}
    _amt: dict[str, float] = {}
    for r in full_rows:
        p = fnum(r.get("terminal_pct"))
        ja = fnum(r.get("jj_amount")) or 0.0
        for b in membership_boards(_attr.get(r["code"], {})):
            if p is not None:
                _bp.setdefault(b, []).append(p)
            _amt[b] = _amt.get(b, 0.0) + ja
    board_open_mean = {b: round(sum(v) / len(v), 4) for b, v in _bp.items()}
    state["boardOpenMean"] = board_open_mean
    state["boardAmount"] = {b: round(v, 2) for b, v in sorted(_amt.items())}

    def _board_gate_ok(r: dict) -> bool:
        return any(board_open_mean.get(b) is not None and board_open_mean[b] > 0
                   for b in membership_boards(_attr.get(r["code"], {})))

    def _hot_tier_ok(r: dict) -> bool:
        return any(MID_HOT_LO <= _amt.get(b, 0.0) < MID_HOT_HI
                   for b in membership_boards(_attr.get(r["code"], {})))

    mean_passed = [r for r in _pool_passed if _board_gate_ok(r)]
    _bn = len(_pool_passed) - len(mean_passed)
    if _bn:
        state["boardGateFilteredN"] = _bn
    hot_passed = [r for r in mean_passed if _hot_tier_ok(r)]
    _hn = len(mean_passed) - len(hot_passed)
    if _hn:
        state["hotTierFilteredN"] = _hn
    # ⑤ 金额地板（§22，2026-11-24 用户裁决）：jj_amount≥3e7 硬门；缺额挡外
    # +计数（fail-visible 不烘 0）；zero=排单组/thin=薄单细分计数（原帧指纹
    # ①⑥语义保留披露，判据单源在本门）。
    _floor_hits: Counter = Counter()
    _floor_missing = 0
    floor_passed: list[dict] = []
    for r in hot_passed:
        ja = fnum(r.get("jj_amount"))
        if ja is None:
            _floor_missing += 1
        elif ja <= 0:
            _floor_hits["zero"] += 1
        elif ja < JJ_AMOUNT_FLOOR:
            _floor_hits["thin"] += 1
        else:
            floor_passed.append(r)
    if _floor_hits:
        state["amountFloorHits"] = dict(_floor_hits)
        state["amountFloorFilteredN"] = sum(_floor_hits.values())
    if _floor_missing:
        state["amountFloorMissingN"] = _floor_missing
    _ratio_passed = []
    _rn = 0
    _gate: Counter = Counter()
    for r in floor_passed:
        pf = r.get("peakFrame") or {}
        _f1 = fnum(pf.get("f1"))
        _f2 = fnum(pf.get("f2"))
        _f4 = fnum(pf.get("f4"))
        _ep = fnum(r.get("terminal_pct"))
        # 帧指纹硬剔层（2026-11-21 §19 冰点 40 例双锚用户裁决；§22 后四条）：
        # ② f4∈[0.9,1.1] 挂吃平衡（4/4 骗）；③ f2≥95 瞬崖（002420 一帧撤光）；
        # ④ f1<10 后建板（开场无单后补挂）；⑤ 末 pct<-2 且 f4<0.7 深低开出货。
        # 原①jj≤0/⑥假吃穿被金额地板包含归入 floor 计数（§22）。
        # peakFrame 缺（旧数据/夹具）→ 全跳不剔（fail-visible，不误杀）。
        hit = None
        if pf and _f4 is not None and 0.9 <= _f4 <= 1.1:
            hit = "balanced"
        elif pf and _f2 is not None and _f2 >= 95:
            hit = "cliff"
        elif pf and _f1 is not None and _f1 < 10:
            hit = "rebuilt"
        elif pf and _f4 is not None and _f4 < 0.7 and _ep is not None and _ep < -2:
            hit = "ship"
        if hit:
            _gate[hit] += 1
            continue
        ratio = peak_ratio(r)
        if ratio is not None:
            r["_peakRatio"] = ratio
            _ratio_passed.append(r)
        else:
            _rn += 1
    if _gate:
        state["frameGateFilteredN"] = sum(_gate.values())
        state["frameGateHits"] = dict(_gate)
    if _rn:
        state["peakRatioUndecidableN"] = _rn   # 峰值额缺/≤0 排序不可判（fail-visible）
    # ⑥ 每板前三：板归属=主板（assign_root_boards 单归属）；
    # 板内 peakRatio 升序取前三，再全局升序出 rank（2026-11-21 用户裁决③：
    # 低 ratio=大单挂板型——002197 甜区 rank1 T+1 -10% 骗炮/002420 天地板
    # 5.6% vs 高 ratio=委买薄杂管 1613%）。
    groups: dict[str, list[tuple[float, dict]]] = {}
    for r in _ratio_passed:
        groups.setdefault(r["board"], []).append((r["_peakRatio"], r))
    _capped = 0
    picked: list[dict] = []
    for b in sorted(groups):
        gg = sorted(groups[b], key=lambda x: (x[0], x[1]["code"]))
        if len(gg) > ROSTER_MAX_PER_BOARD:
            _capped += len(gg) - ROSTER_MAX_PER_BOARD
        picked += [r for _, r in gg[:ROSTER_MAX_PER_BOARD]]
    if _capped:
        state["perBoardCappedN"] = _capped
    picked.sort(key=lambda r: (r["_peakRatio"], r["code"]))
    board_n = Counter(r["board"] for r in mapped)
    # 板内排位原料（全板有值试盘股全集；撮合涨幅/竞价成交额各自独立排）：
    # 同板试盘对比行判据原料，单一事实源在本函数（AMMO 行只渲染）。
    pct_pool: dict[str, list[float]] = {}
    amt_pool: dict[str, list[float]] = {}
    for r in mapped:
        _b = r["board"]
        _p = fnum(r.get("terminal_pct"))
        _ja = fnum(r.get("jj_amount"))
        if _p is not None:
            pct_pool.setdefault(_b, []).append(_p)
        if _ja is not None:
            amt_pool.setdefault(_b, []).append(_ja)
    pct_sorted = {b: sorted(v, reverse=True) for b, v in pct_pool.items()}
    amt_sorted = {b: sorted(v, reverse=True) for b, v in amt_pool.items()}
    out: list[dict] = []
    for rank, r in enumerate(picked, 1):
        _p_me = fnum(r.get("terminal_pct"))
        _ja_me = fnum(r.get("jj_amount"))
        _pp = pct_sorted.get(r["board"]) or []
        _aa = amt_sorted.get(r["board"]) or []
        ts_payload = {"rank": rank,
                      "board": r["board"],
                      "boardTrialN": board_n[r["board"]],
                      "caliber": caliber,
                      "peakRatio": round(r["_peakRatio"], 2),
                      "boardAmt": _amt.get(r["board"]),
                      "btier": MID_HOT_NAME,
                      "pct0925": r.get("terminal_pct"),
                      # 板内排位（同板试盘对比行）：降序序位，并列取最小
                      "pctRank": (_pp.index(_p_me) + 1) if _p_me is not None and _p_me in _pp else None,
                      "pctBoardN": len(_pp),
                      "jjAmount": _ja_me,
                      "amtRank": (_aa.index(_ja_me) + 1) if _ja_me is not None and _ja_me in _aa else None,
                      "amtBoardN": len(_aa),
                      # 开盘涨幅来源逐行披露（mbl_terminal/tencent_open）
                      "open0925Src": r.get("open0925Src"),
                      # 在池门原料逐行披露（§22：end_time≥09:25）
                      "endTime": r.get("end_time"),
                      "boardOpenMean": max(
                          (board_open_mean[b] for b in membership_boards(
                              _attr.get(r["code"], {}))
                           if board_open_mean.get(b) is not None), default=None),
                      # 竞价末帧委买额（盘初确认观测面 floor 判据原料，
                      # auction_open_check 消费）
                      "lastAmount": fnum(r.get("last_amount"))}
        out.append({"code": r["code"], "name": names.get(r["code"]), "board": r["board"],
                    "trialStrength": ts_payload})
    state["selectedN"] = len(out)
    if not out:
        # review F7：缺席计数改 mapped 行内（全局 terminalAbsentN 与 mapped
        # 数巧合相等时会误标 undecidable）
        _mapped_absent = sum(1 for r in mapped if r.get("terminal_pct") is None)
        state["reason"] = ("jj_undecidable_no_terminal"
                           if caliber == TRIAL_CALIBER_PROCESS
                           and mapped and _mapped_absent == len(mapped)
                           else "no_qualified")
    return out, state
