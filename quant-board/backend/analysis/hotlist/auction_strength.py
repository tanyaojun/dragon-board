# -*- coding: utf-8 -*-
"""竞价试盘强度第三源（预登记 auction-leader-trial-strength-source-preregistration-20261115）。

选龙合同（2026-11-21 用户裁决链终态 §12→§20 + 2026-11-24 §22 预登记）：
  form_tag 仅披露不参与选股；资格链=ST 过滤 → MBL 在池门（open0925Src==
  mbl_terminal 且 end_time≥09:25:00，§22：掉池但 App 同屏收录股挡外，
  对齐 §2 回测宇宙与 relay 在池过滤）→ 板块均值门（多归属 any>0）→
  中热额档 [1e8,5e8)（多归属 any）→ 金额地板 jj_amount≥3e7（§22，缺额挡外
  计数；原帧指纹①jj≤0 排单组/⑥假吃穿被地板包含归入 zero/thin 细分计数）→
  帧指纹硬剔层四条（peakFrame：f4 平衡带/f2 瞬崖/f1 后建板/深低开出货，
  §19-§20）→ peakRatio 升序每板前三 → 全局升序。peakRatio=(竞价成交额/峰值额)×100，峰值额=
  全窗委买最高观测 max_amount（口径 A，§16）。判据依赖撮合终值 pct0925
  ——硬闸门 process 口径（终值未到）下全 None → 0 候选 +
  reason=jj_undecidable_no_terminal（fail-visible）。run() 与读口共用单一实现。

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
  → 0 候选 + reason=jj_undecidable_no_terminal（判据需要终值，缺位不伪装）。
- caliber="terminal"（终值口径榜）：宇宙=MBL 覆盖子集（pct0925 在场行），强度输入
  =pct0925 撮合终值（单主链 MorningBiddingList）；§22 在池门后掉池股挡外
  （end_time≥09:25，001266 锚；002652「掉池终值纠正早退值保留」旧口径作废）。
- 竞价形态三分类 form_tag（2026-11-20 晚用户裁决：002771 真视通承接型=真竞价
  龙头买入标的；掉池与否不作判据——掉池不跟未经验证不实施，掉池仅披露）：
  lock=竞价曾涨停+撮合=涨停价（确认信号，可能买不进）；absorb=撮合价低于涨停
  价 + 委买撤幅≤10%（窗口=打开时刻→末帧，避开 09:15-09:20 可撤单期排单虚高）
  + 竞价额末段加速≥2倍 + 撮合涨幅>-2%（用户裁决 1/2/3）；flee=打开但承接
  条件不满足（排除候选）；None=未涨停/终值缺/时间线缺（不硬判）。
- 骗炮形态守卫全集（2026-11-21 用户裁决：守卫命中一律降 flee；阈值锚定
  11-20 全量分布+形态锚点，docs auction-form-tag-selection-20261120.md
  「骗炮形态全集」节）：
  lock 分支：①端点撤幅>50%（已有，002420 天地板锚）②封单厚度
  last_amount/circulated_value < LOCK_THIN_RATIO(0.02) → flee（薄单伪锁死；
  002420 残余 1.58% vs 603324 真封单 16.1%；circulated_value 缺/≤0 不硬判）。
  降级披露（阶段 0 统计无区分度，不硬定阈值，红线 9）：锯齿 zlMaxDrawdown
  （目标形态唯一在场实例 11-19 000889 为真 lock mdd=71.94）、末段阴跌
  pctTailDelta（正例锚 002771=-8.97 全场最负，打开落差主导）、对倒
  amtTail/zlTailGain（11-19 五只真承接回封股比值 4.18~8.09 与正例锚 2.58
  重叠，absorb 分支零确认伪正例——硬判会误杀发酵日真承接）——三项透传
  trialStrength + state 统计供积累，待样本再议硬判。
  假一字换手分歧：lock 行 jjTurnover/thinRatio 透传披露不硬判（用户裁决 2）。
  guardHits 计数 fail-visible；历史日新原料缺 → 守卫不评估不硬判。
- 09:25:40 硬闸门（label run 判）：终值到→terminal；未到→process+显式披露
  「终值未到，X 只缺席」，不回退任何替代源。采集/存储宇宙（pid8 全覆盖）不动。
"""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from backend.services.jev import jiuyan_board, jiuyan_industry_root

# ── 骗炮形态守卫阈值（2026-11-21 用户裁决形态全集；阶段 0 只读统计定案，
# 分布快照+锚点推导见 docs auction-form-tag-selection-20261120.md「骗炮形态全集」）──
# 封单厚度（lock 分支）：last_amount/circulated_value 低于此值=薄单伪锁死。
# 锚点：002420-11-20 残余 3348 万/流通 21.16 亿=1.58%（伪锁死，天地板）vs
# 603324 封单 2.29 亿/流通 14.22 亿=16.1%（真锁死）；11-20/11-19 两日全部
# 真 lock 行厚度≥2.55%（非 ST 最小 7.64%），0.02 居伪锚之上、真 lock 之下零误伤。
LOCK_THIN_RATIO = 0.02

# ── 旧方案复活门链常量（2026-11-21 用户裁决：form_tag 选股退役，换
# 中热额档+mid50_95；102 日回测+消融证据=预登记 §12，alpha 主源=中热档
# [2e8,5e8)（去之转负）+次源=相对甜区 mid50_95（去之掉 0.39pp））──
# 板块 Σjj_amount 中热档（左闭右开，元；消融 abl_no_boardtier -0.12 vs 全门 +0.49）
# 2026-11-21 用户裁决：下沿 2e8→1e8（002771 真视通 11-20 算力板额 1.x亿
# 出档误挡；回测证据覆盖 [2e8,5e8)，放宽段见 §15 登记）
MID_HOT_LO = 1e8
MID_HOT_HI = 5e8
MID_HOT_NAME = "中热 1-5亿"
# 相对甜区=涨停幅的 50-95%（jp/denom×100；非绝对 3-7%，消融 abl_no_mid50 +0.10）
JJ_TIER_MID50 = 50.0
JJ_TIER_MID95 = 95.0
# 每板前三（旧合同 max_per_board 默认）
ROSTER_MAX_PER_BOARD = 3
# 金额地板（2026-11-24 用户裁决 §22：001266 宏英智能 11-24 jj=125.8万/峰委
# 92.4万 薄单股走 f4∈[0.7,0.9) 盲带入榜；§16.3 峰值额地板留白裁决为
# jj_amount≥3e7 硬门。原帧指纹①jj≤0 排单组/⑥f4<0.7 假吃穿均被地板包含，
# 随退役删除（红线 1/2），zero/thin 细分计数保留排单/薄单语义披露。
JJ_AMOUNT_FLOOR = 3e7
# absorb 主门撤幅上限（行为阈值，非涨跌幅——撤幅=委买额回落比例，与个股
# 涨跌幅制度无关，不绑 limit_rules）：锚 002771-11-20 打开窗不撤 0%。
ABSORB_DD_MAX = 10.0
# lock 塔方守卫撤幅上限：锚 002420-11-20 瞬撒 94.4% vs 603324 真封单 20.2%。
LOCK_DD_COLLAPSE = 50.0
# absorb 兜底（2026-11-21 用户裁决，锚=002579 中京电子一进二压价吸筹型：
# 11-19 首板（昨涨幅 10.04%）→ 11-20 竞价深 V 尾段爆量压价 → 回封涨停；
# 主门 dd=10.53 刚超 ABSORB_DD_MAX + amtAccel head=0 双盲区）：dd 略超主门
# （≤11，锚 10.53+余量）但打开后 pct 回抽（rebound>0.5pp，锚 002579=1.48 vs
# 002077 骗炮=0.00）且竞价额尾段爆量（amtTail≥2e7，锚 002579=3764万 vs
# 002077=0）→ 承接。两日全量模拟零误伤：11-20 仅 002579 新增；11-19 七只
# 真承接全走主门不变。
ABSORB_DD_RESCUE = 11.0
RESCUE_REBOUND_MIN = 0.5
RESCUE_AMT_TAIL_MIN = 2e7
# 锯齿/阴跌/对倒三项阶段 0 统计无区分度 → 降级披露不硬判（不立阈值常量，
# 红线 9 禁盲猜）：锯齿目标形态唯一在场实例 11-19 000889 为真 lock（mdd=71.94）；
# 阴跌正例锚 002771 ptd=-8.97 全场最负（打开落差主导）；对倒 11-19 五只真承接
# 回封股（000158/002212/000815/301391/002683，均当日涨停池成员）比值 4.18~8.09
# 与正例锚 2.58 重叠，absorb 分支零确认伪正例——硬判会误杀发酵日真承接。
# zlMaxDrawdown/pctTailDelta/washRatio 透传 trialStrength 供样本积累，docs 登记。

def limit_pct(code: str) -> float:
    """涨跌幅限制（百分点）——委托公共权威源 backend.core.limit_rules.limit_ratio
    （主板 10 / 创业板·科创板 20 / 北交所 30，无 ST 特判；ST 5% 由 row_basis/
    st_name_fix 竞价链口径另行探测）。禁本地硬编码板块阈值（单一事实源）。
    原 bre 评估脚本单源 2026-11-18 退役下沉；2026-11-21 改委托公共函数。"""
    from backend.core.limit_rules import limit_ratio
    return limit_ratio(code) * 100.0


def mbl_in_pool(row: dict) -> bool:
    """MBL 在池谓词单源（§22，2026-11-24 用户裁决）：end_time≥09:25:00=
    在池观测至撮合（derive _capped_end 归一）；掉池早退/缺位=挡外。
    与 §2 回测宇宙、relay atPoolOnly 过滤同口径；掉池但 App 同屏收录
    （mbl_terminal 早退值）不再保留资格（001266 11-24 反例裁决）。
    非规范串（非 HH:MM:SS 补零格式）视为在池不可证挡外——防止第二来源
    写非补零串（如 "9:25:00"）字典序误放行（review P2，对齐 ammo 同纪律）。"""
    t = str(row.get("end_time") or "")
    return bool(re.fullmatch(r"\d{2}:\d{2}:\d{2}", t)) and t >= "09:25:00"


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


def jj_tier_ratio(r: dict) -> tuple[str | None, float | None]:
    """相对甜区对照披露（旧合同 tier_jj+jj_ratio 合体；mid50_95 门 2026-11-21
    裁决②退役，本函数降级为披露字段 jjtier/jjRatio 消费单源，不参与选股）：
    jp=terminal_pct（撮合终值开盘涨幅，回测 terminal 口径）；
    denom=preseal?pre_percent:limit（昨涨停用昨涨幅否则限价）。
    返回 (tier, ratio)；缺值 → (None, None)（fail-visible，不伪装）。"""
    jp = fnum(r.get("terminal_pct"))
    denom = fnum(r.get("pre_percent")) if r.get("preseal") else fnum(r.get("limit"))
    if jp is None or not denom:
        return None, None
    ratio = jp / denom * 100
    tier = ("top95" if ratio >= JJ_TIER_MID95
            else "mid50_95" if ratio >= JJ_TIER_MID50 else "low_lt50")
    return tier, ratio


def _classify(r: dict) -> tuple[str | None, dict]:
    """form_tag 单源实现（tag + 守卫命中明细）。hits={thin: bool|None}：
    True=命中降 flee，False=评估未命中，None=原料缺/分支不适用（不硬判）。
    锯齿/阴跌/对倒降级披露不硬判（阶段 0 无区分度，见模块头注），不入 hits。"""
    hits: dict = {"thin": None}
    lim = fnum(r.get("limit"))
    m925 = fnum(r.get("pct0925"))
    maxp = fnum(r.get("maxBidPct"))
    acc = fnum(r.get("amtAccel"))
    if not lim or m925 is None or maxp is None or maxp < lim * 0.99:
        return None, hits           # 竞价未涨停 / 终值缺 / NaN 消毒 → 不可判（披露）
    if m925 >= lim * 0.99:
        # 撤单塌方守卫（2026-11-21 用户裁决，阈值锚=002420 毅昌科技 11-20 天地板
        # 反例：09:15:14 挂 5.95 亿涨停排单 → 09:20:00 可撤单期最后一刻瞬撤 94.4%
        # → 残余单把撮合价顶在 9.97% 伪装锁死 → 开盘无承接天地板）。撤幅
        # _zl_drawdown_pct 同窗口（未打开→全窗峰值→末帧；打开→openZl→末帧）。
        # 对照 603324 真封单撤 20.2%。>50% → 撤退型（flee）；dd 缺（时间线缺）
        # 不硬剔，维持 lock（确认信号本就带买不进风险披露）。
        dd_lock = _zl_drawdown_pct(r)
        if dd_lock is not None and dd_lock > LOCK_DD_COLLAPSE:
            return "flee", hits
        # 封单厚度守卫（2026-11-21 形态全集：薄单伪锁死——残余薄单把撮合顶在
        # 涨停价，002420 型端点撤幅守卫的厚度维补充）。circulated_value 缺/≤0
        # 或 last_amount 缺 → 不硬判维持 lock（fail-visible）。
        cv = fnum(r.get("circulated_value"))
        la = fnum(r.get("last_amount"))
        if cv is not None and cv > 0 and la is not None:
            hits["thin"] = (la / cv) < LOCK_THIN_RATIO
            if hits["thin"]:
                return "flee", hits
        return "lock", hits         # 撮合=涨停价（锁死）
    dd = _zl_drawdown_pct(r)
    if (dd is not None and dd <= ABSORB_DD_MAX
            and acc is not None and acc >= 2.0
            and m925 > -2.0):
        # 对倒比值降级披露（阶段 0：11-19 五只真承接回封股比值 4.18~8.09 与
        # 正例锚 2.58 重叠，零确认伪正例——不硬判；washRatio 透传供积累）。
        return "absorb", hits       # 承接型（用户裁决 1/2/3 全满足）
    # 兜底（2026-11-21 用户裁决，002579 一进二压价吸筹锚）：dd 略超主门但
    # 打开后 pct 回抽 + 竞价额尾段爆量 → 承接（amtAccel head=0 盲区修正）
    reb = fnum(r.get("pctRebound"))
    tail = fnum(r.get("amtTail"))
    if (dd is not None and dd <= ABSORB_DD_RESCUE
            and reb is not None and reb > RESCUE_REBOUND_MIN
            and tail is not None and tail >= RESCUE_AMT_TAIL_MIN
            and m925 > -2.0):
        return "absorb", hits
    return "flee", hits


def form_tag(r: dict) -> str | None:
    """竞价形态三分类（2026-11-20 晚用户裁决：002771 真视通承接型=真竞价龙头
    买入标的；掉池与否不作判据——掉池不跟未经验证，掉池仅披露）：
    - lock：竞价曾涨停 + 撮合=涨停价 + 全窗撤幅≤50%（撤单塌方守卫，2026-11-21
      用户裁决，阈值锚=002420-11-20 天地板反例）+ 封单厚度≥LOCK_THIN_RATIO
      （薄单伪锁死守卫，2026-11-21 形态全集；原料缺不硬判维持 lock）；
    - absorb：撮合价低于涨停价（用户裁决 1）且委买撤幅≤10% + 竞价额末段加速
      ≥2倍（用户裁决 2）+ 撮合涨幅>-2%（用户裁决 3）——承接型买入主标
      （对倒比值降级披露不硬判）；兜底（2026-11-21 用户裁决，002579 一进二
      压价吸筹锚）：dd≤11 + 打开后 pct 回抽>0.5pp + 竞价额尾段≥2e7 +
      撮合>-2%（amtAccel head=0 盲区修正）；
    - flee：打开但承接条件不满足 / 守卫命中（撤退型，排除候选）；
    - None：竞价未涨停 / 撮合终值缺（硬闸门 process 口径）/ ST 5cm 探测盲区 /
      委买或竞价额时间线缺（历史日 11-19 前 bidding_amount 未启用）——不硬判。
    守卫命中明细另见 form_guard_hits（同 _classify 单源，禁第二套）。"""
    return _classify(r)[0]


def form_guard_hits(r: dict) -> dict:
    """守卫命中明细（与 form_tag 同 _classify 单源）：{thin: bool|None}。
    True=命中（该行已降 flee），False=评估未命中，None=原料缺/分支不适用。
    roster guardHits 计数消费（fail-visible 不静默吞）。"""
    return _classify(r)[1]


def fnum(x: Any) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    # 非有限值（NaN/±Inf）→ None（评审 2026-11-15：防 NaN 污染板 Σ 误档、
    # 防 NaN 透传 posture/比值；上游 json.loads 默许 NaN 字面量）
    return v if math.isfinite(v) else None


def _quantile(vals: list[float], p: float) -> float | None:
    """分位数（线性插值，空样本 → None 不伪装 0；lockTurnoverStats 等聚合消费）。"""
    if not vals:
        return None
    s = sorted(vals)
    i = (len(s) - 1) * p
    lo, hi = int(math.floor(i)), int(math.ceil(i))
    return s[lo] + (s[hi] - s[lo]) * (i - lo)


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
                          caliber: str = TRIAL_CALIBER_PROCESS,
                          return_all_tags: bool = False) -> tuple[list[dict], dict]:
    """第三源选龙（2026-11-21 裁决链终态 §12→§20）：资格链见模块头注；
    form_tag 全域打标仅披露（formTags/guardHits 不受选股退役
    影响）。判据依赖撮合终值 pct0925——硬闸门 process 口径（终值未到）下
    全 None → 0 候选 + reason=jj_undecidable_no_terminal（fail-visible）。

    trial_rows = dict[code→试盘行具名字段]（run() 窗内采集 / kpl_bidding_series 派生日档）。
    返回 (rows, state)：rows = [{code, name, board, trialStrength:{formTag, rank,
    boardTrialN, caliber, pct0925, openTs, amtAccel, zlMaxDrawdown, pctTailDelta,
    lastAmount, lock 行另 jjTurnover/thinRatio（假一字换手/厚度披露不硬判），
    absorb 行另 washRatio/zlTailGain（对倒披露不硬判，2026-11-21），
    peakRatio/jjtier/jjRatio/boardAmt/btier（排序键与对照披露，§16/§17）}}]
    （peakRatio 升序全局 rank，tie→code 序，§17 裁决③）；
    state = {state, date, mappedN, unmappedN, formTags, selectedN, guardHits,
    lockTurnoverStats, frameGateHits, reason?}。
    max_total = 每日软上限（超限截断记账，fail-visible）。max_per_board/tier
    参数退役保留兼容（忽略）。
    """
    state: dict = {"state": "ok", "date": date, "mappedN": 0, "unmappedN": 0,
                   "selectedN": 0}
    if caliber not in TRIAL_CALIBERS:
        raise ValueError(f"trial_strength_roster: 未知 caliber {caliber!r}")
    state["caliber"] = caliber
    state["selection"] = ("frame_peak: ST→MBL在池(mbl_terminal+end_time≥09:25,§22)"
                          "→板块均值门→中热额档[1e8,5e8)→金额地板jj≥3e7(§22)"
                          "→帧指纹硬剔四条(§19-§20,①⑥归入地板)→peakRatio升序每板前三"
                          "（formTag/涨幅率退役仅披露，2026-11-21 裁决链）")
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
        # full_rows=过滤前全行（板块额聚合用：旧合同 board_amt=全板试盘股求和，
        # 缺终值行也占板额，2026-11-21 新门链口径修正）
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
    # 桥原料降级留痕（评审 2026-11-15，§4.0）：stock_names 读失败 → ST 补正空转，
    # 名称类失败不像映射类有 unmappedN 可见——结构化透出，读口/run() 自然透传
    if bridge.get("sourceErrors"):
        state["bridgeDegraded"] = dict(bridge["sourceErrors"])
    # ST 名称修正（与评估脚本 main 同口径单源：非昨涨停 ST 行 pre_percent 探测
    # 不覆盖，靠 stock_names 名称补正 limit=5，防比值污染）
    st_name_fix(rows, names)
    # 竞价形态三分类（2026-11-20 晚用户裁决：absorb/lock/flee/None，掉池不作判据
    # 仅披露）：在 ST 名称补正后计算（limit=5 修正参与判据，否则 ST 5cm 误判）。
    # 2026-11-21 形态全集：_classify 单源同出 tag+守卫命中明细（禁第二套）。
    guard_hits = {"thin": 0}
    for r in rows:
        tag, hits = _classify(r)
        r["formTag"] = tag
        r["_guardHits"] = hits
        for k in guard_hits:
            if hits.get(k):
                guard_hits[k] += 1
    state["guardHits"] = guard_hits   # 守卫命中计数（fail-visible 不静默吞）
    # 锯齿/阴跌/对倒降级披露登记（阶段 0 无区分度不硬判，docs 待积累；结构化
    # 透出供读口/审计面可见，非静默退役）
    state["guardsDisclosureOnly"] = ["saw", "slope", "wash"]
    _ft = Counter(r.get("formTag") for r in rows)
    # formTag=None（未定形态）计数落字符串键 untagged：BSON 文档键须为字符串，
    # None 键致整份龙头档 replace_one 拒写（晨间全量派生链写库失败真凶）。
    state["formTags"] = {("untagged" if k is None else k): _ft.get(k, 0)
                         for k in ("absorb", "lock", "flee", None)}
    mapped = [r for r in rows if r.get("board")]
    state["mappedN"] = len(mapped)
    state["unmappedN"] = len(rows) - len(mapped)
    # 资格链（2026-11-21 裁决链终态 §12→§20）：form_tag 仅披露不参与选股。
    # 计数逐级 fail-visible（st/mbl/board/hot/frameGate/peakRatioUndecidable）。
    def _is_st(code: str) -> bool:
        return "ST" in str(names.get(code, "")).upper()

    st_n = sum(1 for r in mapped if _is_st(r["code"]))
    if st_n:
        state["stFilteredN"] = st_n
    _base = [r for r in mapped if not _is_st(r["code"])]
    # ② MBL 在池终值门禁：open0925Src=="mbl_terminal"（服务端跟踪至撮合并
    # 冻结收录）才可入选；腾讯补源股/src 缺位股挡外（fail-visible）。
    mbl_n = sum(1 for r in _base if r.get("open0925Src") != "mbl_terminal")
    if mbl_n:
        state["mblGateFilteredN"] = mbl_n
    _mbl_passed = [r for r in _base if r.get("open0925Src") == "mbl_terminal"]
    # ②b 在池终值门（§22，2026-11-24 用户裁决）：掉池股即使 App 同屏收录
    # （mbl_terminal 早退值）也挡外——对齐 §2 回测宇宙 end_time≥09:25 与
    # relay 在池过滤；001266 11-24 end=09:23:48 但 matched 收录反例裁决。
    pool_n = sum(1 for r in _mbl_passed if not mbl_in_pool(r))
    if pool_n:
        state["poolGateFilteredN"] = pool_n
    _pool_passed = [r for r in _mbl_passed if mbl_in_pool(r)]
    # ③ 板块开盘涨幅均值门（多归属任一>0 即过，单源=jiuyan_board。
    # board_attribution；聚合宇宙=全试盘行多归属展开；缺≠≤0 不伪装）。
    # ④ 中热额档：板块 Σjj_amount∈[1e8,5e8)（多归属 any，旧合同 board_amt
    # 复活；消融证 alpha 主源；下沿 2026-11-21 用户裁决放宽，§15）。
    # ⑤⑥ 排序键=peakRatio（2026-11-21 裁决②③：mid50_95 甜区门退役，
    # 改（竞价成交额/峰值额）×100 升序每板 top3（§17 终态）；峰值额=
    # 全窗委买最高观测 max_amount，002771 11-20 5.81亿 对拍吻合；
    # 无回测阈值，原料积累+分组回测见 §18-§20）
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
    # ⑥ 每板前三：板归属=主板（assign_root_boards 单归属，与旧合同一致）；
    # 板内 peakRatio 升序取前三，再全局升序出 rank（2026-11-21 用户裁决③：
    # 低 ratio=大单挂板型——002197 甜区 rank1 T+1 -10% 骗炮/002420 天地板
    # 5.6% vs 高 ratio=委买薄杂管 1613%；骗炮靠 form 塔方守卫披露区分，
    # 试跑 20 日后首次分组回测定升降序终案）。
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
    out: list[dict] = []
    for rank, r in enumerate(picked[:max_total] if max_total is not None else picked, 1):
        _jt, _jr = jj_tier_ratio(r)
        ts_payload = {"formTag": r["formTag"], "rank": rank,
                      "boardTrialN": board_n[r["board"]],
                      "caliber": caliber,
                      "peakRatio": round(r["_peakRatio"], 2),
                      # 甜区门退役后保留为披露字段（涨幅率口径对照）
                      "jjtier": _jt,
                      "jjRatio": _jr,
                      "boardAmt": _amt.get(r["board"]),
                      "btier": MID_HOT_NAME,
                      "pct0925": r.get("terminal_pct"),
                      "open0925Src": r.get("open0925Src"),
                      # 在池终值披露（§22：end_time≥09:25 门禁原料逐行透传）
                      "endTime": r.get("end_time"),
                      "boardOpenMean": max(
                          (board_open_mean[b] for b in membership_boards(
                              _attr.get(r["code"], {}))
                           if board_open_mean.get(b) is not None), default=None),
                      "openTs": r.get("openTs"),
                      "amtAccel": r.get("amtAccel"),
                      # 骗炮形态披露原料（2026-11-21 形态全集：锯齿/阴跌降级
                      # 披露不硬判，透传供样本积累；缺=None 不伪装）
                      "zlMaxDrawdown": fnum(r.get("zlMaxDrawdown")),
                      "pctTailDelta": fnum(r.get("pctTailDelta")),
                      # 竞价末帧委买额（lock 排序原料透传 + 盘初确认观测面
                      # floor 判据原料，2026-11-21 auction_open_check 消费）
                      "lastAmount": fnum(r.get("last_amount"))}
        if r["formTag"] == "lock":
            # 假一字换手分歧披露（用户裁决 2：不硬判）+封单厚度比值透传
            _cv, _la = fnum(r.get("circulated_value")), fnum(r.get("last_amount"))
            ts_payload["jjTurnover"] = fnum(r.get("jj_turnover"))
            ts_payload["thinRatio"] = (_la / _cv) if (_cv and _cv > 0 and _la is not None) else None
        if r["formTag"] == "absorb":
            # 对倒比值披露（降级不硬判：11-19 真承接群 4.18~8.09 与正例锚重叠；
            # gain≤0 比值不可算 → None，zlTailGain 原值透传供审计）
            _at, _g = fnum(r.get("amtTail")), fnum(r.get("zlTailGain"))
            ts_payload["washRatio"] = (_at / _g) if (_at is not None and _g is not None and _g > 0) else None
            ts_payload["zlTailGain"] = _g
        out.append({"code": r["code"], "name": names.get(r["code"]), "board": r["board"],
                    "trialStrength": ts_payload})
    if max_total is not None and len(picked) > max_total:
        state["cap"] = max_total
        state["truncatedN"] = len(picked) - max_total
    state["selectedN"] = len(out)
    # lock 行换手统计（假一字换手分歧披露：lock 但竞价换手高=封单背后有卖压；
    # 首版不硬判，中位数/最大值供观察积累，2026-11-21 用户裁决 2）
    _lock_tur = [fnum(r.get("jj_turnover")) for r in rows if r.get("formTag") == "lock"]
    _lock_tur = [v for v in _lock_tur if v is not None]
    state["lockTurnoverStats"] = {
        "n": len(_lock_tur),
        "median": _quantile(_lock_tur, 0.5),
        "max": max(_lock_tur) if _lock_tur else None}
    # 温度计退役（2026-11-21 用户裁决：板块竞价总额守门=中热额档已承担
    # 环境守门，marketRegime 日级聚合块+日级终值档整体退役，§21；guardHits/
    # formTags/lockTurnoverStats 行级披露保留）
    if not out:
        # review F7：缺席计数改 mapped 行内（全局 terminalAbsentN 与 mapped
        # 数巧合相等时会误标 undecidable）
        _mapped_absent = sum(1 for r in mapped if r.get("terminal_pct") is None)
        state["reason"] = ("jj_undecidable_no_terminal"
                           if caliber == TRIAL_CALIBER_PROCESS
                           and mapped and _mapped_absent == len(mapped)
                           else "no_qualified")
    # 全行形态标签（return_all_tags=True 供结局回填候选轨消费：picked 仅含
    # mapped 出榜行，absorb/lock 校准人群需含无板籍行；单源 _classify 不复制管道）
    if return_all_tags:
        state["evaluatedTags"] = {r["code"]: r.get("formTag") for r in rows}
    return out, state
