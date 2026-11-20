# -*- coding: utf-8 -*-
"""竞价试盘强度第三源（预登记 auction-leader-trial-strength-source-preregistration-20261115）。

选龙合同（2026-11-20 晚用户裁决：旧判据退役——中热板档×jj_ratio 档位×posture
  姿态×板块均值门全废；新判据=竞价形态三分类 form_tag 单源，本模块承载）：
  absorb（承接型，买入主标）与 lock（锁死型，龙头确认信号，可能买不进）入榜，
  absorb 优先排序；flee/None 排除。判据依赖撮合终值 pct0925——硬闸门 process
  口径（终值未到）下全 None → 0 候选 + reason=form_undecidable_no_terminal
  （fail-visible，不伪装替代判据）。run() 与读口共用单一实现。

单一事实源（AGENTS §1.2-1；2026-11-18 raw 退役 sweep：原 bre 评估脚本共享纯函数
limit_pct/row_basis/st_name_fix/tier_jj/posture 下沉本模块单源，脚本随退役删除，
历史口径存档 docs auction-leader-vA3-base-rate-60d-evaluation-20261114.md）：
- limit_pct/row_basis/st_name_fix/form_tag/_zl_drawdown_pct 由本模块承载（禁第二套）；
- root 映射全链 = jiuyan_board.board_index > 板块名称桥 > 近 60 日打标分组兜底
  （assign_root_boards，与线上读口 get_auction_trial / 评估脚本同口径）；
  桥接 helpers 单源在 services/jev/jiuyan_board（2026-11-15 自 api 下沉）。

退役函数 tier_jj/jj_ratio/posture/board_amt/board_tier/BOARD_TIERS 及板块均值门
随 2026-11-20 晚裁决删除（历史口径存档 docs
auction-trial-premium-100d-evaluation-20261115.md §2.1）。

fail-visible：trial_rows 缺/空 → 整源缺席 + reason（双源不受影响，不兜底选龙）；
未映射股排除计 unmappedN；无合格股 → 0 候选 + reason=no_qualified（非错误）。

分层出榜（2026-11-20 用户裁决任务 C，收敛只发生在排序/出榜层）：
- caliber="process"（过程口径）：宇宙=全试盘行，终值未到 → form_tag 全 None
  → 0 候选 + reason=form_undecidable_no_terminal（判据需要终值，缺位不伪装）。
- caliber="terminal"（终值口径榜）：宇宙=MBL 覆盖子集（pct0925 在场行），强度输入
  =pct0925 撮合终值（单主链 MorningBiddingList）；掉池股保留——是否在候选内只看
  matched 快照有无该行（002652 掉池但终值纠正早退值）。
- 竞价形态三分类 form_tag（2026-11-20 晚用户裁决：002771 真视通承接型=真竞价
  龙头买入标的；掉池与否不作判据——掉池不跟未经验证不实施，掉池仅披露）：
  lock=竞价曾涨停+撮合=涨停价（确认信号，可能买不进）；absorb=撮合价低于涨停
  价 + 委买撤幅≤10%（窗口=打开时刻→末帧，避开 09:15-09:20 可撤单期排单虚高）
  + 竞价额末段加速≥2倍 + 撮合涨幅>-2%（用户裁决 1/2/3）；flee=打开但承接
  条件不满足（排除候选）；None=未涨停/终值缺/时间线缺（不硬判）。
- 09:25:40 硬闸门（label run 判）：终值到→terminal；未到→process+显式披露
  「终值未到，X 只缺席」，不回退任何替代源。采集/存储宇宙（pid8 全覆盖）不动。
"""
from __future__ import annotations

import math
from collections import Counter
from typing import Any

from backend.services.jev import jiuyan_board, jiuyan_industry_root

def limit_pct(code: str) -> float:
    """涨跌幅限制（按代码前缀；900=沪 B 10%，北交所 43/83/87/92→30，30/68→20，其余 10）。
    原 bre 评估脚本单源，2026-11-18 退役下沉。"""
    if code[:2] in ("43", "83", "87", "92"):
        return 30.0
    if code[:2] in ("30", "68"):
        return 20.0
    return 10.0


def row_basis(code: str, r: dict) -> dict:
    """limit/preseal 口径单源：ST 探测 pre_percent∈[4.9,5.1]→limit 5；
    preseal = pre_percent ≥ limit×0.99（昨涨停）。"""
    lim = limit_pct(code)
    if 4.9 <= (r.get("pre_percent") or -1) <= 5.1:
        lim = 5.0
    return {"limit": lim, "preseal": (r.get("pre_percent") or 0) >= lim * 0.99}


def st_name_fix(rows: list[dict], names: dict[str, str]) -> int:
    """ST 名称补正：stock_names 名含 ST 且 limit≠5 → limit=5 + 重算 preseal/sealed。"""
    n = 0
    for r in rows:
        if "ST" in str(names.get(r["code"], "")).upper() and r["limit"] != 5.0:
            r["limit"] = 5.0
            r["preseal"] = (r.get("pre_percent") or 0) >= 5.0 * 0.99
            if "sealed" in r:
                r["sealed"] = (None if r.get("percent") is None
                               else r["percent"] >= 5.0 * 0.99)
            n += 1
    return n


def _zl_drawdown_pct(r: dict) -> float | None:
    """委买撤幅 %（absorb 判据 2a）：窗口=竞价期打开时刻→末帧（002771 打开后
    委买 4666万→6981万不撤=0%，与 600156-11-20 全窗撤 78% 区分）；竞价期未打
    开（撮合瞬间打开）→ 全窗峰值→末帧（600156-11-20 正杀）。基点缺/≤0 → None。
    09:15-09:20 可撤单期排单虚高（002771 峰值 5.8 亿撤至 09:20 后 3700 万）
    不进窗口——只有竞价期从未打开时才用全窗。"""
    base = r.get("openZlAmount")
    if base is None:
        base = r.get("max_amount")     # 竞价期未打开 → 全窗峰值
    last = r.get("last_amount")
    try:
        base, last = float(base), float(last)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(base) and math.isfinite(last)) or base <= 0:
        return None
    return max(0.0, (base - last) / base * 100.0)


def form_tag(r: dict) -> str | None:
    """竞价形态三分类（2026-11-20 晚用户裁决：002771 真视通承接型=真竞价龙头
    买入标的；掉池与否不作判据——掉池不跟未经验证，掉池仅披露）：
    - lock：竞价曾涨停 + 撮合=涨停价 + 全窗撤幅≤50%（撤单塌方守卫，2026-11-21
      用户裁决，阈值锚=002420-11-20 天地板反例：5.95 亿排单瞬撤 94.4% 伪装锁
      死；对照 603324 真封单撤 20.2%；撤幅不可判不硬剔，维持 lock）；
    - absorb：撮合价低于涨停价（用户裁决 1）且委买撤幅≤10% + 竞价额末段加速
      ≥2倍（用户裁决 2）+ 撮合涨幅>-2%（用户裁决 3）——承接型买入主标；
    - flee：打开但承接条件不满足（撤退型，600156-11-20/603030 型，排除候选）；
    - None：竞价未涨停 / 撮合终值缺（硬闸门 process 口径）/ ST 5cm 探测盲区 /
      委买或竞价额时间线缺（历史日 11-19 前 bidding_amount 未启用）——不硬判。"""
    lim = fnum(r.get("limit"))
    m925 = fnum(r.get("pct0925"))
    maxp = fnum(r.get("maxBidPct"))
    acc = fnum(r.get("amtAccel"))
    if not lim or m925 is None or maxp is None or maxp < lim * 0.99:
        return None                 # 竞价未涨停 / 终值缺 / NaN 消毒 → 不可判（披露）
    if m925 >= lim * 0.99:
        # 撤单塌方守卫（2026-11-21 用户裁决，阈值锚=002420 毅昌科技 11-20 天地板
        # 反例：09:15:14 挂 5.95 亿涨停排单 → 09:20:00 可撤单期最后一刻瞬撤 94.4%
        # → 残余单把撮合价顶在 9.97% 伪装锁死 → 开盘无承接天地板）。撤幅
        # _zl_drawdown_pct 同窗口（未打开→全窗峰值→末帧；打开→openZl→末帧）。
        # 对照 603324 真封单撤 20.2%。>50% → 撤退型（flee）；dd 缺（时间线缺）
        # 不硬剔，维持 lock（确认信号本就带买不进风险披露）。
        dd_lock = _zl_drawdown_pct(r)
        if dd_lock is not None and dd_lock > 50.0:
            return "flee"
        return "lock"               # 撮合=涨停价（锁死）
    dd = _zl_drawdown_pct(r)
    if (dd is not None and dd <= 10.0
            and acc is not None and acc >= 2.0
            and m925 > -2.0):
        return "absorb"             # 承接型（用户裁决 1/2/3 全满足）
    return "flee"


def fnum(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    # 非有限值（NaN/±Inf）→ None（评审 2026-11-15：防 NaN 污染板 Σ 误档、
    # 防 NaN 透传 posture/比值；上游 json.loads 默许 NaN 字面量）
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
            rn = root_idx.get(n) or n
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
                          max_total: int | None = None,
                          tier: str | None = None,             # 退役参数（兼容保留，忽略）
                          caliber: str = TRIAL_CALIBER_PROCESS) -> tuple[list[dict], dict]:
    """第三源选龙（2026-11-20 晚用户裁决：旧判据退役——中热板档×jj_ratio 档位
    ×posture 姿态×板块均值门全废；新判据=竞价形态三分类 form_tag 单源）：
    absorb（承接型，买入主标）与 lock（锁死型，龙头确认信号，可能买不进）入榜，
    absorb 优先排序；flee（撤退型）与 None（未涨停/终值缺/时间线缺）排除。
    判据依赖撮合终值 pct0925——硬闸门 process 口径（终值未到）下全 None →
    0 候选 + reason=form_undecidable_no_terminal（fail-visible，不伪装替代判据）。

    trial_rows = dict[code→试盘行具名字段]（run() 窗内采集 / kpl_bidding_series 派生日档）。
    返回 (rows, state)：rows = [{code, name, board, trialStrength:{formTag, rank,
    boardTrialN, caliber, pct0925, openTs, amtAccel}}]（absorb 先 lock 后，类内
    absorb 按 pct0925 降序 / lock 按末帧委买额降序）；state = {state, date,
    mappedN, unmappedN, formTags, selectedN, reason?}。max_total = 每日软上限
    （超限截断记账，fail-visible）。max_per_board/tier 参数退役保留兼容（忽略）。
    """
    state: dict = {"state": "ok", "date": date, "mappedN": 0, "unmappedN": 0,
                   "hotBoards": [], "selectedN": 0}
    if caliber not in TRIAL_CALIBERS:
        raise ValueError(f"trial_strength_roster: 未知 caliber {caliber!r}")
    state["caliber"] = caliber
    state["selection"] = "form_tag: absorb+lock 入榜，absorb 优先（旧判据 2026-11-20 晚退役）"
    if max_total is not None:
        max_total = max(0, max_total)   # 负值钳 0（评审：截断记账不得虚增/负切片）
    if not trial_rows:
        return [], {**state, "state": "absent", "reason": "no_trial_rows"}
    rows: list[dict] = []
    for code, raw in trial_rows.items():
        c6 = str(code)[-6:]
        r = {"code": c6, **(raw or {})}
        r.update(row_basis(c6, r))   # limit/preseal 单源（含 ST 探测）
        # 过程输入=窗内竞价观测涨幅（末帧 bidding_pct，2026-11-20 裁决）；
        # 缺值 None 自然排除，不伪装 0，不回退 jj_percent（开盘涨幅语义独立）
        r["bid_observed"] = fnum(r.get("percent"))
        # 终值输入=pct0925（derive 单主链 MBL 撮合终值；非覆盖/未到=None）
        r["terminal_pct"] = fnum(r.get("pct0925"))
        rows.append(r)
    if caliber == TRIAL_CALIBER_TERMINAL:
        # 终值口径榜宇宙=MBL 覆盖子集（pct0925 在场）；掉池股有终值行即保留
        #（掉池不作判据，2026-11-20 晚裁决：不跟未经验证不实施，仅披露）
        full_n = len(rows)
        rows = [r for r in rows if r["terminal_pct"] is not None]
        state["terminalUniverseN"] = len(rows)
        state["terminalExcludedN"] = full_n - len(rows)
    else:
        # 过程口径：终值缺席只披露（form_tag 判据依赖 pct0925，未到→全 None→不可选）
        state["terminalAbsentN"] = sum(1 for r in rows if r["terminal_pct"] is None)
    if not rows:
        return [], {**state, "state": "absent",
                    "reason": "no_terminal_covered_rows" if caliber == TRIAL_CALIBER_TERMINAL
                    else "no_trial_rows"}
    assign_root_boards(rows, db)
    bridge = jiuyan_board._bridge_maps(db)
    names = bridge.get("names") or {}
    # 桥原料降级留痕（评审 2026-11-15，§4.0）：stock_names 读失败 → ST 补正空转，
    # 名称类失败不像映射类有 unmappedN 可见——结构化透出，读口/run() 自然透传
    if bridge.get("sourceErrors"):
        state["bridgeDegraded"] = dict(bridge["sourceErrors"])
    # ST 名称修正（与评估脚本 main 同口径单源：非昨涨停 ST 行 pre_percent 探测
    # 不覆盖，靠 stock_names 名称补正 limit=5，防比值污染）
    st_name_fix(rows, names)
    # 竞价形态三分类（2026-11-20 晚用户裁决：absorb/lock/flee/None，掉池不作判据
    # 仅披露）：在 ST 名称补正后计算（limit=5 修正参与判据，否则 ST 5cm 误判）
    for r in rows:
        r["formTag"] = form_tag(r)
    _ft = Counter(r.get("formTag") for r in rows)
    state["formTags"] = {k: _ft.get(k, 0) for k in ("absorb", "lock", "flee", None)}
    mapped = [r for r in rows if r.get("board")]
    state["mappedN"] = len(mapped)
    state["unmappedN"] = len(rows) - len(mapped)
    # 形态判据入选（旧判据退役：中热门/均值门/jj_ratio/posture 全废）：
    # absorb 优先于 lock；类内 absorb 按 pct0925 降序（浅回落者承接强）、
    # lock 按末帧委买额降序（封单大者强）；flee/None 排除（fail-visible 计数在 formTags）
    # ST 股过滤（2026-11-21 用户裁决：形态判据不适用于 ST 5cm——同一撤单薄
    # 形态在 10cm/5cm 下语义失真，11-20 000838/300147 lock 反例）：出榜前剔除，
    # 计数披露（fail-visible，不静默吞）。
    def _is_st(code: str) -> bool:
        return "ST" in str(names.get(code, "")).upper()

    st_n = sum(1 for r in mapped if _is_st(r["code"]))
    if st_n:
        state["stFilteredN"] = st_n
    picked = [r for r in mapped if r.get("formTag") in ("absorb", "lock")
              and not _is_st(r["code"])]
    picked.sort(key=lambda r: (
        0 if r["formTag"] == "absorb" else 1,
        -(r.get("terminal_pct") or 0) if r["formTag"] == "absorb" else -(r.get("last_amount") or 0),
        r["code"],
    ))
    board_n = Counter(r["board"] for r in mapped)
    out: list[dict] = []
    for rank, r in enumerate(picked[:max_total] if max_total is not None else picked, 1):
        out.append({"code": r["code"], "name": names.get(r["code"]), "board": r["board"],
                    "trialStrength": {"formTag": r["formTag"], "rank": rank,
                                      "boardTrialN": board_n[r["board"]],
                                      "caliber": caliber,
                                      "pct0925": r.get("terminal_pct"),
                                      "openTs": r.get("openTs"),
                                      "amtAccel": r.get("amtAccel")}})
    if max_total is not None and len(picked) > max_total:
        state["cap"] = max_total
        state["truncatedN"] = len(picked) - max_total
    state["selectedN"] = len(out)
    if not out:
        state["reason"] = ("form_undecidable_no_terminal"
                           if caliber == TRIAL_CALIBER_PROCESS
                           and state.get("terminalAbsentN") == len(mapped) and mapped
                           else "no_qualified")
    return out, state
