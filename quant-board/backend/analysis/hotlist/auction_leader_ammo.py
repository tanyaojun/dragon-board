# -*- coding: utf-8 -*-
"""竞价龙头链题集 + 叙事行。选龙人群=多源注册表并集（2026-11-30 用户裁决：手动/直播/机会三源
共存、选股源注册表见 auction_selection_sources；硬编码资格门链退役——
2026-11-15 试盘强度源、2026-11-28 推送源退出选股、韭研龙序源均转历史档）；
身位题措辞「同板推送股」→「同板入选股」（B5 换代）。

代际纪律：独立题集常量/独立 hash/独立 AMMO 戳（跨代不可比）；板块两题与催化硬度题
**原文复用 v17**（import 不复制，单一事实源）；删除 leader_headroom /
leader_rebound_popularity（A2：盘前无当日空间锚 / 事件门以收盘封板确认为前提）。

叙事行只放数据事实（AGENTS §1.2-8）：口径/窗口/判据指引一律留在代码注释与 docs；
缺数据整行缺席（None），行内字段缺位 = 缺位字段不出现（无占位符）。全部新行过
tests/hotlist/test_narrative_hygiene.py 黑名单。
"""
from __future__ import annotations

import math
import re

from typing import Any

from backend.operations.auction_trial_derive import normalize_trial_time

_TIME_PAT = re.compile(r"^\d{2}:\d{2}(:\d{2})?$")   # 规范 hh:mm(:ss)（finding-2 防御）
from backend.analysis.hotlist.theme_leader_ammo import (
    QUESTIONS_THEME_LEADER,
    _qnum,
    _questions_hash,
)

# 题集代际（跨代不可比）：个股四题 = 竞价过程形态四格 / 续板基础 / 催化硬度 /
# 当日封板五档锚定；封板题以「结构锚档」行定概率中枢、只允许凭清单证据移一档。
QUESTION_SET_VERSION_AUCTION_LEADER = "vA10"
# 语料代际（跨代不可比）：个股档龙虎榜行只保留待判龙头自身段，板内同伴上榜
# 折为「板内相关个股 N 只上榜」计数（同伴条目非本股证据）；监管风险行只留
# 待判龙头自身条目；「盘前机会早知道」摘录取锚所在段（待判龙头股名优先、
# 板块锚次之、正文无锚维持开头摘录），不再取文章开头；个股档新增「结构锚档」行
# （五级档位 + 撮合位/过程轴/在池/昨日活跃派生标记 + 同档历史当日封板率）。
AMMO_VERSION_AUCTION_LEADER = "2026-12-05d"

# 板块级子集（原文复用 v17，一字不改）
AUCTION_SECTOR_QUESTIONS = ("theme_speculation_depth", "theme_continuation")

QUESTIONS_AUCTION_LEADER = {
    "theme_speculation_depth": QUESTIONS_THEME_LEADER["theme_speculation_depth"],
    "theme_continuation": QUESTIONS_THEME_LEADER["theme_continuation"],
    "auction_leader_seal_today": {
        "type": "choice",
        "instructions": "仅依据所给证据，判断该竞价龙头在**当日**（本交易日）封板"
                        "（涨停）的概率落在哪一档。只判概率档位，不预测价格、不给买卖"
                        "建议。硬规则：①锚定：概率中枢=「结构锚档」行的锚档（L1 极低～"
                        "L5 极高，行内给出同档历史当日封板率），默认判锚档所在档；锚档行"
                        "缺席时以「竞价封板基础率」行的历史封板率所在档为中枢（该行也"
                        "缺席则按在场证据判档），confidence ≤0.6；②移档：只允许相对锚档"
                        "上移或下移一档，且须至少 2 条同方向的清单证据同时在场——上调"
                        "证据：「竞价」行涨停委买额 ≥1 亿、「同板试盘对比」行撮合涨幅"
                        "排位前 1/4（板内排名 ≤ 板内只数的四分之一）；下调证据：「竞价」"
                        "行涨停委买额 <0.1 亿、「同板试盘对比」行撮合涨幅排位后 1/4"
                        "（板内排名 > 板内只数的四分之三）、「昨日结构」行昨日未封板；"
                        "同向证据不足 2 条时判锚档所在档；清单外证据（竞价净额、竞价"
                        "换手、题材、同板均值、整体行情等）只调 confidence，不移档；"
                        "行缺席时不得以该行为由移档，也不得自行补 0；③禁令：锚档 L1、"
                        "L2 不得判 high_35_65 或 vhigh_ge65；锚档 L5 不得判 vlow_lt8 或 "
                        "low_8_15；④一字分支：09:25 匹配价≈当日涨跌幅限制且竞价成交/"
                        "换手为零时按硬一字读法，竞价零值是「无对手盘」而非抛压，不得"
                        "作负证据或据此下移，涨停委买额作封队强度证据；⑤背景披露："
                        "「竞价封板基础率」行与题材证据块只作背景，不得作移档依据；"
                        "⑥缺失门：「竞价」行、「竞价试盘」行、竞价过程事实行全部缺席判 "
                        "insufficient；锚档行缺席本身不是 insufficient 的理由。",
        "criteria": {
            "vhigh_ge65": "极高 ≥65%：锚档 L5；或锚档 L4 且两条上调证据同时在场",
            "high_35_65": "高 35%–65%：锚档 L4；或锚档 L3 且两条上调证据同时在场；"
                          "或锚档 L5 且至少两条下调证据同时在场",
            "mid_15_35": "中 15%–35%：锚档 L3；或锚档 L2 且两条上调证据同时在场；"
                         "或锚档 L4 且至少两条下调证据同时在场",
            "low_8_15": "低 8%–15%：锚档 L2；或锚档 L1 且两条上调证据同时在场；"
                        "或锚档 L3 且至少两条下调证据同时在场",
            "vlow_lt8": "极低 <8%：锚档 L1；或锚档 L2 且至少两条下调证据同时在场",
            "insufficient": "证据不足：「竞价」行、「竞价试盘」行、竞价过程事实行"
                            "全部缺席；锚档行缺席本身不是 insufficient 理由",
        },
    },
    # 方向解耦（vA3 裁决保留）：负面硬事实按硬事实计档，本题只判「有多可证实」不判方向。
    "leader_catalyst_hardness": {
        **QUESTIONS_THEME_LEADER["leader_catalyst_hardness"],
        # 竞价叙事无爆发原因行/打标交叉行（题材链专属装配位），证据清单收窄防悬空引用；
        # ③交叉参考规则保留（条件式，行缺席不触发）。判答只有选项与概率、无理由字段：
        # 题面不设「理由」义务，硬事实的日期与来源以叙事写明者为准。
        "instructions": QUESTIONS_THEME_LEADER["leader_catalyst_hardness"]["instructions"]
                        .replace("（涨停原因行/爆发原因行/板内解析/题材证据块/打标交叉行/"
                                 "公告计数行）",
                                 "（涨停原因行/板内解析/题材证据块/公告计数行）")
                        .replace("按 sector_story 判；理由必须点名硬事实的日期与来源",
                                 "按 sector_story 判；硬事实以叙事中写明的日期与来源为准")
                        .replace("蹭概念）并存时理由必须披露，但不降低硬事实档位",
                                 "蹭概念）与硬事实并存时不降低硬事实档位")
                        + "⑥方向解耦：负面硬事实（风险提示、股东减持等公司级可证实事实）"
                        "若为驱动事实同样按硬事实计档——硬度只判「可证实性」，不判利好"
                        "利空方向；本题不得因方向利空而降档至软催化（澄清/否认类按①"
                        "驱动归因处理）。",
    },
    # 过程形态题：主轴=撮合涨幅相对当日涨跌幅限制，过程轴=首帧→撮合回落；两轴定档、
    # 四格互斥，试盘窗止点/板内排位/涨停委买额只作档内合读。
    "auction_process_shape": {
        "type": "choice",
        "instructions": "仅依据所给证据（竞价行：竞价涨幅/竞价成交额/竞价换手/"
                        "涨停委买额；竞价试盘行：试盘窗起止时点、首开额/首加额/"
                        "最大额/最终额；竞价过程事实行：首帧涨幅/委买额峰值/末帧涨幅"
                        "与时点；同板试盘对比行：板内撮合涨幅与成交额排位；当日涨跌幅"
                        "限制行），判断该股当日集合竞价的**过程形态**属哪一档。形态档"
                        "全部为 09:25 前可观测事实，不涉及对日内走势或收盘的预测，"
                        "不给买卖建议。硬规则：①撮合涨幅=09:25 撮合开盘涨幅，只取竞价"
                        "行「竞价涨幅」；该段缺席时取竞价试盘行「撮合涨幅」；两处皆"
                        "缺席不得用末帧涨幅或试盘金额代替，也不得自行补 0；②主轴="
                        "撮合涨幅相对当日涨跌幅限制的位置（不低于一半 / 低于一半），"
                        "限制值以「当日涨跌幅限制」行为准；③过程轴=首帧涨幅（竞价"
                        "过程事实行）减撮合涨幅：差 ≥3 个百分点=回落；首帧段缺席时"
                        "过程轴按未回落读且 confidence ≤0.6；④两轴定档、四格互斥："
                        "撮合不低于限制一半且未回落=稳强型；撮合不低于限制一半且回落"
                        "=高位回落型；撮合低于限制一半且未回落=低位平稳型；撮合低于"
                        "限制一半且回落=低位回落型；⑤档内合读只调置信不改档：试盘窗"
                        "早于 09:25:00 结束=撮合前离开试盘池，板内排位落后、涨停委买额"
                        "偏小为承接偏弱佐证；委买额轨迹（首开→首加→最大→最终）撤减"
                        "不等于弱、维持不等于强，不得单凭增减定档；⑥竞价行、竞价试盘"
                        "行、竞价过程事实行全部缺席，或撮合涨幅两处皆缺席，判 "
                        "insufficient。",
        "criteria": {
            "steady_strong": "稳强型：撮合涨幅不低于当日限制一半，且首帧涨幅减撮合涨幅"
                             " <3 个百分点（高位开盘、过程平稳）",
            "high_fade": "高位回落型：撮合涨幅不低于当日限制一半，且首帧涨幅减撮合涨幅"
                         " ≥3 个百分点（高位回落后仍守住限制一半之上）",
            "low_flat": "低位平稳型：撮合涨幅低于当日限制一半，且首帧涨幅减撮合涨幅"
                        " <3 个百分点（全程低位、未冲高）",
            "low_fade": "低位回落型：撮合涨幅低于当日限制一半，且首帧涨幅减撮合涨幅"
                        " ≥3 个百分点（曾冲高后回落至限制一半之下）",
            "insufficient": "竞价行、竞价试盘行、竞价过程事实行全部缺席，或撮合涨幅"
                            "两处皆缺席",
        },
    },
    # 续板基础题：只读待判龙头自身的 T−1 事实（昨日结构/封板质量/涨停基因/龙虎榜自身段
    # /监管点名），判昨日已成立事实对今日续板的支撑强弱；同伴事实与行缺席都不是证据。
    "leader_carry_base": {
        "type": "choice",
        "instructions": "仅依据所给证据（昨日结构行、昨日封板质量行、板块梯队行、"
                        "涨停基因行、热度排名行、公告计数行、龙虎榜行中「待判龙头」"
                        "自身段、监管风险行中「待判龙头」自身条目），判断该竞价龙头"
                        "**今日续板的昨日基础**——昨日已成立的事实对今日再度涨停的"
                        "支撑强弱——属哪一档。只判昨日基础的强弱，不判今日竞价承接、"
                        "不判题材催化、不预测价格、"
                        "不给买卖建议。硬规则：①只读待判龙头自身的事实；龙虎榜行的"
                        "「板内相关个股 N 只上榜」计数是板内同伴事实，不作本股证据；"
                        "②强档须多项在场证据同向：昨日封板且封板质量扎实（封单占"
                        "实际流通比高、主力净额为正、未炸板）、涨停基因活跃（近期"
                        "涨停次数多、次日红盘率或连板率高）、热度排名靠前、公告或"
                        "研报在场、龙虎榜自身机构净买或席位净买为正；③弱档须多项"
                        "在场证据同向：昨日未封板或炸板未回封、涨停基因沉寂、龙虎榜"
                        "自身机构净买为负；④在场证据强弱相抵或仅有单一中性事实=中性；"
                        "⑤行缺席不是证据：缺位行不得当作「没有」计入弱档；监管风险行"
                        "点名待判龙头（如明日涨停即触发严重异动）属高风险约束，只披露"
                        "不单独定档；⑥昨日结构行、昨日封板质量行、涨停基因行、龙虎榜行、"
                        "热度排名行、公告计数行全部缺席判 insufficient。",
        "criteria": {
            "carry_strong": "强：昨日封板且封板质量扎实，叠加涨停基因活跃/热度排名靠前/"
                            "公告研报在场/龙虎榜自身机构或席位净买为正中多项同向",
            "carry_normal": "中性：在场证据强弱相抵，或仅有单一中性事实（如仅昨日"
                            "封板成立而封板质量行缺席）",
            "carry_weak": "弱：昨日未封板或炸板未回封，叠加涨停基因沉寂/龙虎榜自身"
                          "机构净买为负等多项同向",
            "insufficient": "证据不足：昨日结构行、昨日封板质量行、涨停基因行、龙虎榜行、"
                            "热度排名行、公告计数行全部缺席",
        },
    },
}
QUESTION_SET_HASH_AUCTION_LEADER = _questions_hash(QUESTIONS_AUCTION_LEADER)
AUCTION_LEADER_KEYS = tuple(QUESTIONS_AUCTION_LEADER)
# 个股级子集（同调用判答零额外调用次数）：两面证据题与催化硬度在前，封板档位压轴合读
AUCTION_LEADER_QUESTIONS = ("auction_process_shape", "leader_carry_base",
                            "leader_catalyst_hardness", "auction_leader_seal_today")


def seal_shape_mismatch(seal_choice: Any, shape_choice: Any) -> bool | None:
    """封板档位与过程形态的方向一致性：档位判高概率而形态非稳强，或档位判低/
    极低而形态稳强 → True；同向或中档 → False；任一为证据不足或缺位 → None。
    仅历史代际档使用；现行题集档位不再按形态方向审计。"""
    if seal_choice in (None, "", "insufficient") or shape_choice in (None, "", "insufficient"):
        return None
    shape_strong = shape_choice == "steady_strong"
    return ((seal_choice == "high_ge65" and not shape_strong)
            or (seal_choice in ("low_25_45", "verylow_lt25") and shape_strong))


# ── 叙事行（纯数据事实；None=整行缺席） ─────────────────────────────────────

def auction_push_line(entries: list[dict] | None, *,
                      codes: list[str] | None = None) -> str | None:
    """09:15 竞价看龙头推送行：推送原文 + 每股竞价涨幅（芯片 pct）。

    entries = parse_auction_push 产物 entries（升序）；codes 给出时只列相关股
    （个股级=待判股自身；板块级=板内推送股）。无条目 → None（整行缺席）。
    """
    if not entries:
        return None
    parts: list[str] = []
    for e in entries:
        stocks = e.get("stocks") or []
        if codes is not None:
            stocks = [s for s in stocks if s.get("code") in set(codes)]
        if not stocks:
            continue
        seg = "、".join(
            f"{s.get('name') or s.get('code')} {s['pct']:+.2f}%"
            if isinstance(s.get("pct"), (int, float)) else f"{s.get('name') or s.get('code')}"
            for s in stocks)
        parts.append((f"{e.get('time')} " if e.get('time') else "") + seg)
    if not parts:
        return None
    # 时点语义标注（2026-11-13 用户裁决：09:15 试盘与 09:25 匹配两时点并存，
    # 裸并置矛盾锚致 jev 自判 insufficient——002172 当日 -10.06% vs -0.90% 实证；
    # 市场机制语义属数据事实，非口径/采集开发注释，红线 8 用户显式裁决豁免）
    return "竞价看龙头推送（09:15 试盘价）：" + "；".join(parts)


def _auction_amount(v: Any) -> str | None:
    """竞价链金额统一刻度：缺 None；≥1亿=X.XX亿，否则=X.X万（与试盘行同刻度，
    消「652万→0.07亿」式非零显零误导）。"""
    if v is None or isinstance(v, bool) or v == "":
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f"{f / 1e8:.2f}亿" if abs(f) >= 1e8 else f"{f / 1e4:.1f}万"


def price_limit_pct(code: Any) -> int | None:
    """当日涨跌幅限制（%）：688/30 开头（科创板/创业板）20、4/8 开头（北交所）30、
    其余主板 10。ST 证券 5% 档不由代码段承载（代码段判不出 ST 身份）。"""
    c = str(code or "").strip()[-6:]
    if not (len(c) == 6 and c.isdigit()):
        return None
    if c.startswith(("688", "30")):
        return 20
    if c[0] in "48":
        return 30
    return 10


def auction_limit_line(code: Any) -> str | None:
    """当日涨跌幅限制行：形态题主轴读数锚（程序直算）。"""
    pct = price_limit_pct(code)
    return f"当日涨跌幅限制：{pct}%" if pct else None


def auction_trial_peer_line(strength: dict | None) -> str | None:
    """同板试盘对比行（试盘板块 root 口径）：板内撮合涨幅/成交额排位 + 板均值。

    排位载荷单一事实源 = auction_leader_label._trial_peer_payloads（trialStrength
    载荷 pctRank/pctBoardN/amtRank/amtBoardN/board/boardOpenMean/jjAmount）；
    旧冻结档无新字段 → None 整行缺席（fail-visible）。"""
    if not isinstance(strength, dict):
        return None
    board = str(strength.get("board") or "").strip()
    pct_n = strength.get("pctBoardN")
    pct_rank = strength.get("pctRank")
    pct = strength.get("pct0925")
    if not board or not (isinstance(pct_n, int) and pct_n > 0
                         and isinstance(pct_rank, int) and isinstance(pct, (int, float))):
        return None
    segs = [f"撮合涨幅 {pct:+.2f}% 板内第 {pct_rank}/{pct_n}"]
    amt_rank, amt_n, amt = (strength.get("amtRank"), strength.get("amtBoardN"),
                            strength.get("jjAmount"))
    if (isinstance(amt_rank, int) and isinstance(amt_n, int) and amt_n > 0
            and isinstance(amt, (int, float))):
        segs.append(f"竞价成交额 {_auction_amount(amt)} 板内第 {amt_rank}/{amt_n}")
    mean = strength.get("boardOpenMean")
    if isinstance(mean, (int, float)):
        segs.append(f"板均值 {mean:+.2f}%")
    return f"同板试盘对比（试盘板块「{board}」{pct_n} 只）：" + "；".join(segs)


def auction_bid_line(entries: list[dict] | None) -> str | None:
    """当日集合竞价六件套行（09:25 匹配冻结；2026-11-13 用户裁决补齐六字段）：
    竞价涨幅%/竞价净额/竞价换手%/竞价成交额/竞昨比/涨停委买额 + 同板对比。

    entries = [{"label", "item", "peers"}]；item = bid 日档具名字段（bidding_pct/
    bidding_net/bidding_turnover/bidding_amount/zt_buy_amount）+ 派生
    ratio_prev_vol（竞昨比，runner 经 get_daban_prev_day_basis 原料派生）+ real_float
    （实际流通，2103 quotas 列 15 随竞价档自带，元）；
    peers = 同板其他入选股 [{name, pct, amount}]（对比事实，缺省不出对比段）。
    三字段状态门（2026-11-19 投影层裁决）：item 经 apply_trio 合并后，净额 None=
    未公布缺位 → 净额段整段缺席（无占位符）；**留池撮合后真 0 是事实照出**
    （「竞价净额 0」仅当 in_pool_matched 真 0）；额=公布值或 col10 掉池前虚拟
    观测、换手=公布值或派生，缺位同规则缺席。src/时点/口径只进结构化字段与
    页面 tooltip，不进叙事（红线 8）。
    信息量门槛：六字段任一可读且非 0 才出该股段；全缺 → None（整行缺席）。
    单字段缺位 = 缺位字段不出现（无占位符；2026-11-13 用户裁决：叙事禁「不可考」噪声）。
    覆盖边界与补源：bid 通道 = KPL 竞价榜 top N（max_size 百余只）；榜外入选股由
    runner 在 09:25–09:30 窗内经腾讯竞价快照补齐（source=tencent_auction；
    2026-11-21 sup_live_only 清退后注入值仅在投影无 fact 时保留，投影有 fact →
    投影值覆写），窗外/补源失败仍缺席 → 整行缺席 + corpusState.bidIn/bidSource
    留痕，不伪造。
    """
    if not entries:
        return None
    parts: list[str] = []
    for entry in entries:
        item = (entry or {}).get("item")
        if not isinstance(item, dict):
            continue
        pct = _qnum(item.get("bidding_pct"))
        net = _qnum(item.get("bidding_net"))
        tur = _qnum(item.get("bidding_turnover"))
        amt = _qnum(item.get("bidding_amount"))
        ratio = _qnum(item.get("ratio_prev_vol"))
        ztb = _qnum(item.get("zt_buy_amount"))
        rf = _qnum(item.get("real_float"))
        six = (pct, net, tur, amt, ratio, ztb)
        if not any(v is not None and v != 0 for v in six):
            continue
        seg = f"{entry.get('label') or '该股'} "
        seg += f"竞价涨幅 {pct:+.2f}%" if pct is not None else ""
        seg += f" 竞价净额 {_auction_amount(net)}" if net is not None else ""
        seg += f" 竞价换手 {tur:.2f}%" if tur is not None else ""
        seg += f" 竞价成交额 {_auction_amount(amt)}" if amt is not None else ""
        # 行内公式（与题面 vA8 定义逐字同口径）：模型合读不依赖题面记忆
        seg += (f" 竞昨比 {ratio:.2f}%（竞价成交量÷昨日全日成交量）"
                if ratio is not None else "")
        seg += f" 涨停委买额 {_auction_amount(ztb)}" if ztb is not None else ""
        # 实际流通（2103 quotas 列 15，元，当日实时口径随竞价档刷新）：换手/成交额
        # 的分母锚；缺位段缺席；单独在场不触发行（行门槛仍=六件套任一可读）
        seg += f" 实际流通 {_auction_amount(rf)}" if rf is not None and rf > 0 else ""
        peers = [p for p in (entry.get("peers") or []) if isinstance(p, dict)]
        if peers:
            # 身位题硬规则②引用「高开幅度与竞价额均落后」→ peers 额可读必须入叙事
            #（2026-11-13 review minor：判据不得引用叙事没有的证据）
            def _peer_txt(p: dict) -> str:
                # 名称缺位用代码兑底（review 2026-11-13f finding-5），名码全缺不列
                txt = str(p.get("name") or p.get("code") or "")
                if not txt:
                    return ""
                if isinstance(p.get("pct"), (int, float)):
                    txt += f" {p['pct']:+.2f}%"
                amt = _qnum(p.get("amount"))
                if amt is not None:
                    txt += f" 额 {_auction_amount(amt)}"
                return txt
            cmp_txt = "、".join(t for t in (_peer_txt(p) for p in peers[:3]) if t)
            seg += f"；同板竞价对比 {cmp_txt}"
        parts.append(seg.strip())
    # 时点语义标注（2026-11-13 用户裁决）：与 09:15 试盘推送行区分，消解同叙事
    # 双竞价涨幅矛盾锚；市场机制语义属数据事实，非口径开发注释
    return "竞价（09:25 匹配价）：" + "；".join(parts) if parts else None


def _trial_amount(v: Any) -> str | None:
    """试盘金额：数值（元）→ 亿/万双门槛（与 _auction_amount 同刻度）；
    「961万」等上游串 → 原样透传；缺/0 → None（试盘侧 0=缺席）。"""
    if v is None or isinstance(v, bool) or v == "" or v == 0:
        return None
    if isinstance(v, (int, float)):
        f = float(v)
        return f"{f / 1e8:.2f}亿" if abs(f) >= 1e8 else f"{f / 1e4:.1f}万"
    s = str(v).strip()
    return s or None


def _trial_pct(v: Any) -> str | None:
    """试盘百分：数值 → +X.XX%（撮合涨幅）形态；上游串原样透传；缺/0 → None。"""
    if v is None or isinstance(v, bool) or v == "" or v == 0:
        return None
    if isinstance(v, (int, float)):
        return f"{float(v):+.2f}%"
    s = str(v).strip()
    return s or None


def bidding_series_line(facts: dict | None, matched_pct: float | None = None) -> str | None:
    """竞价过程事实行（socket 序列观测值；与 WzsLinker 试盘行并列不互替）。

    facts = 逐股过程事实（kpl_bidding_series 派生：first/max/last 观测帧）。
    语义纪律（只留 docstring/结构化字段，§1.2-8 开发注释禁进行文）：first=观测首帧、
    max=委买额观测峰值、last=末帧——观测值事实，非 KPL 委托簿统计语义（首开/首加/
    撤后余额），不冒充试盘行；缺帧/缺字段整段缺席（不补 0，§红线8）；来源与时点
    溯源走 corpusState.mblState/trialState 与序列读口。
    按维度分组：涨幅组（首帧→末帧，组内「→」链）与委买额组以「；」分隔。
    matched_pct = 当日撮合涨幅（撮合冻结单主链值；映射缺席=None，不回退替代源）：
    首帧段在场且差两位非零时给「首帧→撮合回落/抬升 N 个百分点」
    程序读数（形态题过程轴=首帧与撮合之差，读数兜底跨行作差）；首帧段缺席
    （缺时点/缺值）→ 差段不出，不引叙事外事实。
    """
    if not isinstance(facts, dict):
        return None
    def _ts(v):
        try:
            import datetime as _dt
            cst = _dt.timezone(_dt.timedelta(hours=8))   # 序列层/归档层同为 CST 口径
            return _dt.datetime.fromtimestamp(float(v), cst).strftime("%H:%M:%S")
        except (TypeError, ValueError, OSError):
            return None
    def _pct(v):
        try:
            return f"{float(v):.2f}%"
        except (TypeError, ValueError):
            return None
    def _yi(v):
        try:
            return _auction_amount(v)
        except (TypeError, ValueError):
            return None
    first, mx, last = facts.get("first"), facts.get("max"), facts.get("last")
    if not first and not last:
        return None
    first_seg = None
    if first:
        p = _pct(first.get("bidding_pct"))
        t = _ts(first.get("ts"))
        if p and t:
            first_seg = f"首帧涨幅 {p}（{t}）"
    last_seg = None
    if last:
        p = _pct(last.get("bidding_pct"))
        t = _ts(last.get("ts"))
        if p and t:
            last_seg = f"末帧 {p}（{t}）"
    diff_seg = None
    if first_seg:
        fp = first.get("bidding_pct")
        if (isinstance(fp, (int, float)) and not isinstance(fp, bool)
                and isinstance(matched_pct, (int, float)) and not isinstance(matched_pct, bool)):
            d = round(float(fp) - float(matched_pct), 2)
            if d > 0:
                diff_seg = f"首帧→撮合回落 {d:.2f} 个百分点"
            elif d < 0:
                diff_seg = f"首帧→撮合抬升 {abs(d):.2f} 个百分点"
    amt_seg = None
    if mx:
        y = _yi(mx.get("zt_buy_amount"))
        t = _ts(mx.get("ts"))
        if y and t:
            amt_seg = f"委买额峰值 {y}（{t}）"
    groups = []
    pct_segs = [s for s in (first_seg, last_seg) if s]
    if pct_segs:
        g = " → ".join(pct_segs)
        if diff_seg:
            g += "，" + diff_seg
        groups.append(g)
    if amt_seg:
        groups.append(amt_seg)
    if not groups:
        return None
    return "竞价过程事实：" + "；".join(groups)


def trial_exit_before_match(trial: dict | None) -> bool | None:
    """试盘行撮合前离池判据（试盘行行头标注与结构锚档 trialSurvive 共用同一实现）：
    end_time 为规范 hh:mm(:ss) 时点且早于 09:25:00 → True（撮合前离开试盘池）；
    规范且不早于 09:25:00 → False（被观测至撮合）；end_time 缺/非规范格式 →
    None（时点不可锚，不猜）。start_time 不参与本判据（行头标注另要求起止双端
    规范，见 auction_trial_line）。"""
    end = normalize_trial_time((trial or {}).get("end_time"))
    if not (end and _TIME_PAT.match(str(end))):
        return None
    return str(end) < "09:25"


def auction_trial_line(trial: dict | None, *,
                       matched_elsewhere: bool = False) -> str | None:
    """当日竞价试盘行（试盘源载荷）。

    trial = 试盘行具名字段（start_time/end_time/first_amount/first_add/max_amount/
    last_amount/jj_percent；数值元或上游「961万」串均可，串原样透传）。缺位字段
    不出现；全缺 → None（整行缺席）。零值口径：试盘侧 0=缺席（无信息量不占位），
    与竞价侧「真零=事实」不同，两行口径不同是有意设计。

    start_time/end_time = 观测首帧 / 竞价结束时刻：末帧不早于 09:25:00 = 被观测至
    撮合（在池），早于 09:25:00 = 撮合前已离开试盘池（行头标注）。start/end 任一
    缺或非 hh:mm(:ss) 规范格式 → 时点不可锚，头部只出可锚一端、撮合段不出。
    jj_percent = 09:25 撮合开盘涨幅（撮合冻结值，与试盘窗止点无关）。撮合涨幅的
    单一事实源是竞价行「竞价涨幅」；matched_elsewhere=True（竞价行已出该段）时
    本行不重复，仅在竞价行缺位时由本行承载。
    成交/换手不进试盘行（竞价行是判据引用的单一事实源）；jj_amount/jj_turnover
    只随试盘结构化载荷流转（同板对比行的板内排位继续消费 roster 聚合值）。
    first/first_add/max/last_amount 只出原名数值、不解释含义；pre_percent 不进叙事。
    """
    if not isinstance(trial, dict):
        return None
    start = normalize_trial_time(trial.get("start_time"))
    end = normalize_trial_time(trial.get("end_time"))
    # 时点语义（≥09:25 比较与行头标注）仅对规范 hh:mm(:ss) 开放；非规范串（含未补零
    # 带冒号）不得参与字典序比较——时点不可锚 = 撮合段不出
    canon = bool(start and _TIME_PAT.match(str(start))) and bool(end and _TIME_PAT.match(str(end)))
    amounts = "，".join(
        txt for txt in (
            _trial_amount(trial.get("first_amount")) and
            f"首开 {_trial_amount(trial.get('first_amount'))}",
            _trial_amount(trial.get("first_add")) and
            f"首加 {_trial_amount(trial.get('first_add'))}",
            _trial_amount(trial.get("max_amount")) and
            f"最大 {_trial_amount(trial.get('max_amount'))}",
            _trial_amount(trial.get("last_amount")) and
            f"最终 {_trial_amount(trial.get('last_amount'))}") if txt)
    auction_seg = None
    if canon and not matched_elsewhere:
        pct = _trial_pct(trial.get("jj_percent"))
        if pct:
            auction_seg = f"；撮合涨幅 {pct}（09:25 匹配）"
    body = amounts + (auction_seg or "")
    if not body:
        return None
    head = "竞价试盘"
    if canon:
        head += f"（{start}–{end}" + ("，撮合前离开试盘池"
                                      if trial_exit_before_match(trial) else "") + "）"
    elif start:
        head += f"（{start} 起）"
    return head + "：" + body


def matched_pcts_from_trial(trial_rows: dict | None) -> dict[str, float]:
    """09:25 撮合涨幅映射（代码后 6 位→%）：取试盘行 jj_percent，非有限数值不收。"""
    out: dict[str, float] = {}
    for code, row in (trial_rows or {}).items():
        v = row.get("jj_percent") if isinstance(row, dict) else None
        if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v \
                and abs(v) != float("inf"):
            out[str(code)[-6:]] = float(v)
    return out


# 撮合读数终值来源集（单一门控收口）：mbl_terminal=MBL 撮合后冻结快照、
# tencent_open=MBL 榜外股腾讯开盘补源；其余来源（tencent_live=09:26 前实时
# 快照、series_last=窗内末帧过程观测）与来源缺位行不承载撮合读数
# （过程量≠开盘，缺席优于替代源）。
MATCH_TERMINAL_SOURCES = ("mbl_terminal", "tencent_open")


def terminal_match_view(trial_rows: dict | None) -> dict:
    """终值来源门控视图（返回新 dict，不改输入）：非终值来源行的撮合三读数
    （jj_percent/pct0925/p0925）置 None；首开/首加/最大/最终额、起止时点等
    过程字段与 jjSource/open0925Src 来源留痕原样保留——行不删，缺席只体现在
    撮合读数缺席，试盘行/同板试盘对比/撮合涨幅映射等消费点经此一层统一收口。"""
    out: dict = {}
    for code, row in (trial_rows or {}).items():
        if not isinstance(row, dict):
            out[code] = row
            continue
        if row.get("jjSource") in MATCH_TERMINAL_SOURCES \
                or row.get("open0925Src") in MATCH_TERMINAL_SOURCES:
            out[code] = row
            continue
        out[code] = {**row, "jj_percent": None, "pct0925": None, "p0925": None}
    return out


def auction_theme_library_line(themes: list | None, primary: str | None = None) -> str | None:
    """KPL 题材库归属行（仅题材库兜底归属股出行；纯人群构成事实）。

    themes = 该股题材库映射题材名全集（映射原序）；primary = 主板块名（板块归属
    行已出示，不在另属重复）；另属最多列 6 个，余量以「等 N 个题材」计数披露。
    全空 → None（整行缺席）。"""
    names: list[str] = []
    for t in (themes or []):
        s = str(t or "").strip()
        if s and s not in names:
            names.append(s)
    if not names:
        return None
    prim = str(primary or "").strip()
    head = prim if prim in names else names[0]
    others = [t for t in names if t != head]
    seg = f"题材库归属：{head}"
    if others:
        body = "、".join(others[:6])
        if len(others) > 6:
            body += f" 等 {len(others)} 个题材"
        seg += "；另属：" + body
    return seg


def auction_opportunity_line(payload: dict | None,
                             board_hint: str | None = None,
                             head: str = "盘前机会早知道：") -> str | None:
    """机会/明天源叙事行（sourcePayload 纯数据事实；head=栏目名，调用方可覆写）。

    payload = {title, ctimeHHMM, note}（机会源 sourcePayload 载荷；msgId 审计走
    落库字段不进叙事）；board_hint = 正文题材锚名。分段缺席规则：标题/时点/题材
    /原文要点各自缺位不出现（无占位符）；payload 缺或四段全缺 → None（整行缺席）。
    note = 文章/事件里该股锚点后的原文首段，标签写明出处（区别于叙事其他行的
    程序直读事实）。
    """
    if not isinstance(payload, dict):
        return None
    title = str(payload.get("title") or "").strip()
    hm = str(payload.get("ctimeHHMM") or "").strip()
    note = str(payload.get("note") or "").strip()
    concept = str(board_hint or "").strip()
    head += f"《{title}》" if title else ""
    head += f"（{hm}）" if hm else ""
    head += f"【{concept}】" if concept else ""
    segs = [head] if (title or hm or concept) else []
    if note:
        segs.append(f"原文要点：{note}")
    return "；".join(segs) if segs else None


def auction_structure_line(facts: dict | None, *, prev_date: str) -> str | None:
    """昨日结构事实行（T−1 池档/龙头行直读）：高度/首封时点/昨日封板与否。

    facts = {streak, ztTime, sealedPrev, gain10}；全缺 → None（整行缺席）；
    prev_date 缺 → None（事实必随 T−1）。字段缺位 = 缺位字段不出现（无占位符）。
    """
    if not isinstance(facts, dict) or not prev_date:
        return None
    streak = facts.get("streak")
    sealed = facts.get("sealedPrev")
    zt = facts.get("ztTime")
    if streak is None and sealed is None and not zt:
        return None
    segs: list[str] = []
    if isinstance(streak, int):
        segs.append(f"连板 {streak} 板")
    if sealed is True:
        segs.append("昨日封板" + (f"（首封 {zt}）" if zt else ""))
    elif sealed is False:
        segs.append("昨日未封板")
    gain = facts.get("gain10")
    if isinstance(gain, (int, float)):
        segs.append(f"10 日涨幅 {gain:g}%")
    return f"昨日（{prev_date}）结构：" + "，".join(segs)


def auction_board_structure_line(members: list[dict] | None, *,
                                 prev_date: str | None) -> str | None:
    """板块级昨日结构行：板内入选股昨日封板家数 + 高度分布（纯事实）；prev_date 缺 → None。

    成员 = 当日入选股全集（竞价强度单源人群），措辞「推送 N 只」→「入选 N 只」。
    """
    if not prev_date:
        return None
    members = [m for m in (members or []) if isinstance(m, dict)]
    if not members:
        return None
    sealed_n = sum(1 for m in members if m.get("sealedPrev") is True)
    heights: dict[int, int] = {}
    for m in members:
        s = m.get("streak")
        if isinstance(s, int):
            heights[s] = heights.get(s, 0) + 1
    dist = "、".join(f"{h} 板 {n} 家" for h, n in sorted(heights.items(), reverse=True))
    seg = f"昨日（{prev_date}）板内结构：入选 {len(members)} 只，昨日封板 {sealed_n} 只"
    if dist:
        seg += f"；高度分布 {dist}"
    return seg


def auction_base_rate_line(stats: dict | None, bucket_badge: str | None = None) -> str | None:
    """竞价封板基础率锚行（程序直算滚动；无已结算样本 → None 整行缺席）。

    bucket_badge = 锚人群主来源徽章（手动/直播/机会/试盘强度）——按主来源分别
    锚（多源选股预登记：个股档锚=同主来源已结算档）；None=合并全人群锚（板块档）。
    """
    if not isinstance(stats, dict):
        return None
    n = stats.get("n")
    rate = stats.get("rate")
    if not isinstance(n, int) or n <= 0 or not isinstance(rate, (int, float)):
        return None
    head = "竞价封板基础率" + (f"（{bucket_badge}入选）" if bucket_badge else "")
    return (f"{head}：历史竞价龙头当日封板率 {rate:.1f}%（{n} 样本，"
            f"窗 {stats.get('start') or '?'}~{stats.get('end') or '?'}）")


# ── 结构锚档（程序直算五级锚档，零模型；刻度常量不随日滚动） ─────────────

# 五级刻度：级 → 档位标签/中文名/档位键/历史当日封板率/样本数（率与样本数取自
# 历史已结算档，是固定常量：只随版本重估更新，不做每日滚动）
STRUCT_ANCHOR_LEVELS = {
    5: {"label": "L5", "name": "极高", "bandKey": "vhigh_ge65", "rate": 0.789, "n": 19},
    4: {"label": "L4", "name": "高", "bandKey": "high_35_65", "rate": 0.375, "n": 8},
    3: {"label": "L3", "name": "中", "bandKey": "mid_15_35", "rate": 0.280, "n": 25},
    2: {"label": "L2", "name": "低", "bandKey": "low_8_15", "rate": 0.095, "n": 63},
    1: {"label": "L1", "name": "极低", "bandKey": "vlow_lt8", "rate": 0.049, "n": 41},
}
# 封板五档（自低至高；档序 0–4 对应结构锚档 L1–L5）
SEAL_BANDS_AUCTION_LEADER = ("vlow_lt8", "low_8_15", "mid_15_35", "high_35_65", "vhigh_ge65")
# 阈值：首帧→撮合回落（百分点）、昨日活跃项下限、板内排位四分位可判下限（板内
# 只数）、涨停委买额上调/下调候选阈值（元）
STRUCT_FADE_PP = 3.0
STRUCT_T1_ACTIVE_MIN = 3
STRUCT_RANK_QUARTER_MIN_N = 4
STRUCT_ZT_BUY_GE = 1e8
STRUCT_ZT_BUY_LT = 0.1e8
# 在池判据：撮合涨幅终值来源=MBL 撮合档（该码在竞价榜内）；腾讯补源两档=榜外
STRUCT_POOL_SOURCE_IN = "mbl_terminal"
STRUCT_POOL_SOURCES_OUT = ("tencent_open", "tencent_auction")


def _finite_num(v: Any) -> float | None:
    """数值消毒：非数/NaN/Inf/布尔 → None（缺席不补 0）。"""
    if isinstance(v, bool):
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) else None


def struct_anchor(*, code: Any, matched_pct: Any, matched_src: Any = None,
                  first_pct: Any = None, sealed_prev: Any = None,
                  structure_line: str | None = None, gene_line: str | None = None,
                  popularity_rank_line: str | None = None,
                  notice_count_line: str | None = None,
                  trial_row: dict | None = None, zt_buy_amount: Any = None,
                  rank: Any = None, rank_n: Any = None) -> dict:
    """结构锚档判档（纯函数，入参=原始事实，零 IO）：形态四格两轴 + 在池 +
    T−1 活跃项 + 试盘存续 + 微调证据读数（涨停委买额/板内排位，不进判档）。

    主轴 high = 撮合涨幅 ≥ 当日限制一半；过程轴 faded = 首帧涨幅 − 撮合涨幅
    ≥ 3 个百分点（首帧缺席按未回落读且 fadeKnown=False）；在池 inPool 按撮合
    终值来源判（竞价榜内外：MBL 竞价榜成员，非试盘池——试盘池存续是另一轴
    trialSurvive）；T−1 活跃四项=昨日结构行含「昨日封板」（sealedPrev 为真且昨日
    结构行在场）/涨停基因行/热度排名行/公告计数行在场。锚档自上而下取首个命中：
    L5=不低于一半且未回落；L4=不低于一半且回落；L3=低于一半且昨日活跃 ≥3 且在池；
    L2=低于一半且（在池且活跃<3 或 不在池且活跃≥3）；L1=低于一半且不在池且
    活跃<3。撮合涨幅缺席 → level=None、anchorState="no_matched_pct"；限制值
    不可得 → anchorState="no_limit"；两态 shapeRule 均 insufficient（四格两轴
    不齐不可判）。数值缺席一律 None，不补 0。prevNotSealed=昨日结构行在场且明示
    昨日未封板（封板题移档下调证据判读原料）。
    """
    limit_pct = price_limit_pct(code)
    mp = _finite_num(matched_pct)
    fp = _finite_num(first_pct)
    if mp is None:
        state = "no_matched_pct"
    elif limit_pct is None:
        state = "no_limit"
    else:
        state = "ok"
    high = (mp >= limit_pct / 2) if state == "ok" else None
    fade_pp = (fp - mp) if (fp is not None and mp is not None) else None
    fade_known = fp is not None
    if mp is None:
        faded = None   # 撮合缺席：过程轴不可判，不按未回落伪装
    elif fp is None:
        faded = False   # 首帧缺席按未回落读
    else:
        faded = fade_pp >= STRUCT_FADE_PP
    # 在池 = 竞价榜内外（MBL 竞价榜，≠试盘池；试盘池存续另见 trialSurvive）：
    # 撮合终值来源判；来源缺位/未知 → None（不可判，不伪装榜内/榜外）
    if mp is not None and matched_src == STRUCT_POOL_SOURCE_IN:
        in_pool: bool | None = True
    elif mp is not None and matched_src in STRUCT_POOL_SOURCES_OUT:
        in_pool = False
    else:
        in_pool = None
    # T−1 活跃四项（行在场=事实；缺位行不作证据也不作反证）
    t1_sealed = sealed_prev is True and structure_line is not None
    t1 = {"sealedPrev": t1_sealed, "gene": gene_line is not None,
          "popularityRank": popularity_rank_line is not None,
          "notice": notice_count_line is not None}
    t1_active = sum(1 for v in t1.values() if v)
    # 试盘池存续：与试盘行行头「撮合前离开试盘池」同一实现（trial_exit_before_match）
    exit_before = trial_exit_before_match(trial_row)
    trial_survive = None if exit_before is None else not exit_before
    # 板内排位四分位（微调证据读数，不进判档）：板内只数 ≥4 才可判
    rk = rank if isinstance(rank, int) and not isinstance(rank, bool) else None
    rn = rank_n if isinstance(rank_n, int) and not isinstance(rank_n, bool) and rank_n > 0 else None
    rank_computable = rk is not None and rn is not None and rn >= STRUCT_RANK_QUARTER_MIN_N
    rank_top_q = rk <= rn / 4 if rank_computable else None
    rank_bottom_q = rk > rn * 3 / 4 if rank_computable else None
    zb = _finite_num(zt_buy_amount)
    # 锚档自上而下取首个命中；来源不可判时 L1–L3 条件均不命中 → level=None
    level = None
    if state == "ok":
        if high:
            level = 4 if faded else 5
        elif in_pool is True and t1_active >= STRUCT_T1_ACTIVE_MIN:
            level = 3
        elif ((in_pool is True and t1_active < STRUCT_T1_ACTIVE_MIN)
              or (in_pool is False and t1_active >= STRUCT_T1_ACTIVE_MIN)):
            level = 2
        elif in_pool is False and t1_active < STRUCT_T1_ACTIVE_MIN:
            level = 1
    meta = STRUCT_ANCHOR_LEVELS.get(level)
    shape = "insufficient" if state != "ok" else (
        ("high_fade" if faded else "steady_strong") if high
        else ("low_fade" if faded else "low_flat"))
    return {"anchorState": state,
            "level": level,
            "levelLabel": meta["label"] if meta else None,
            "levelName": meta["name"] if meta else None,
            "bandKey": meta["bandKey"] if meta else None,
            "rate": meta["rate"] if meta else None,
            "n": meta["n"] if meta else None,
            "shapeRule": shape,
            "matchPct": mp, "limitPct": limit_pct, "high": high,
            "firstPct": fp,
            "fadePp": round(fade_pp, 4) if fade_pp is not None else None,
            "fadeKnown": fade_known, "faded": faded,
            "inPool": in_pool, "trialSurvive": trial_survive,
            "t1": t1, "t1Active": t1_active,
            "prevNotSealed": sealed_prev is False and structure_line is not None,
            "rank": rk, "rankN": rn, "rankTopQ": rank_top_q,
            "rankBottomQ": rank_bottom_q,
            "ztBuyYi": round(zb / 1e8, 4) if zb is not None else None,
            "ztBuyGe1Yi": None if zb is None else zb >= STRUCT_ZT_BUY_GE,
            "ztBuyLt01Yi": None if zb is None else zb < STRUCT_ZT_BUY_LT}


def seal_anchor_gap(seal_choice: Any, anchor_level: Any) -> int | None:
    """封板判答档相对结构锚档的档位偏移（判答档序 − 锚档档序，封板五档自低至高
    档序 0–4）：判答不在五档（insufficient/缺位/旧代际键）或锚档非 L1–L5 → None
    （不可判，不伪装同档）。"""
    if seal_choice not in SEAL_BANDS_AUCTION_LEADER:
        return None
    if not (isinstance(anchor_level, int) and not isinstance(anchor_level, bool)
            and 1 <= anchor_level <= 5):
        return None
    return SEAL_BANDS_AUCTION_LEADER.index(seal_choice) - (anchor_level - 1)


def seal_anchor_prohibition(seal_choice: Any, anchor_level: Any) -> bool | None:
    """封板判答是否触题面禁令：锚档 L1/L2 判 high_35_65/vhigh_ge65，或锚档 L5 判
    vlow_lt8/low_8_15 → True；可判且未触禁令 → False；判答不在五档或锚档非
    L1–L5 → None（不可判）。"""
    gap = seal_anchor_gap(seal_choice, anchor_level)
    if gap is None:
        return None
    return ((anchor_level in (1, 2) and seal_choice in ("high_35_65", "vhigh_ge65"))
            or (anchor_level == 5 and seal_choice in ("vlow_lt8", "low_8_15")))


def seal_move_supported(seal_choice: Any, anchor_level: Any,
                        facts: dict | None) -> bool | None:
    """封板判答移档是否有清单证据支撑（题面移档规则：上/下移一档须 ≥2 条同向清单
    证据）：偏移 0 → None（判锚档所在档，无移档可言）；偏移 +1 → 上调证据 ≥2 条
    为 True 否则 False；偏移 −1 → 下调证据 ≥2 条为 True 否则 False；|偏移| ≥2 →
    False（违反只移一档）；偏移不可判 → None。facts = structFacts 判档载荷
    （None/缺键按不命中）：上调证据 = ztBuyGe1Yi、rankTopQ；下调证据 =
    ztBuyLt01Yi、rankBottomQ、prevNotSealed。"""
    gap = seal_anchor_gap(seal_choice, anchor_level)
    if gap is None:
        return None
    if gap == 0:
        return None
    if abs(gap) >= 2:
        return False
    f = facts if isinstance(facts, dict) else {}
    if gap > 0:
        up = sum(1 for v in (f.get("ztBuyGe1Yi"), f.get("rankTopQ")) if v is True)
        return up >= 2
    down = sum(1 for v in (f.get("ztBuyLt01Yi"), f.get("rankBottomQ"),
                           f.get("prevNotSealed")) if v is True)
    return down >= 2


def shape_rule_mismatch(shape_choice: Any, facts: dict | None) -> bool | None:
    """形态判答与程序两轴读数（facts.shapeRule）的一致性：同属形态四格
    （steady_strong/high_fade/low_flat/low_fade）且不同 → True；相同 → False；
    任一为 insufficient/缺位/旧代际键 → None（不可判）。"""
    rule = (facts or {}).get("shapeRule") if isinstance(facts, dict) else None
    cells = ("steady_strong", "high_fade", "low_flat", "low_fade")
    if shape_choice not in cells or rule not in cells:
        return None
    return shape_choice != rule


def auction_struct_anchor_line(anchor: dict | None) -> str | None:
    """结构锚档叙事行（纯渲染）：锚档缺席/不可判 → None 整行缺席（状态只在
    structFacts 结构化字段）。只放事实与派生标记，不写回落具体数字（数字已在
    竞价过程事实行）、不写涨停委买额与板内排位（已在竞价/同板试盘对比行）。"""
    if not isinstance(anchor, dict) or anchor.get("anchorState") != "ok":
        return None
    meta = STRUCT_ANCHOR_LEVELS.get(anchor.get("level"))
    if not meta:
        return None
    pos = "不低于" if anchor.get("high") else "低于"
    if anchor.get("faded"):
        fade_seg = f"首帧→撮合回落达 {STRUCT_FADE_PP:g} 个百分点"
    elif anchor.get("fadeKnown"):
        fade_seg = f"首帧→撮合回落未达 {STRUCT_FADE_PP:g} 个百分点"
    else:
        fade_seg = "首帧缺席"
    segs = [f"撮合位{pos}限制一半", fade_seg]
    in_pool = anchor.get("inPool")
    if in_pool is not None:
        segs.append("撮合时竞价榜内" if in_pool else "撮合时竞价榜外")
    segs.append(f"昨日活跃 {anchor.get('t1Active')}/4")
    return (f"结构锚档：{meta['label']} {meta['name']}；" + "、".join(segs)
            + f"；同档历史当日封板率 {meta['rate'] * 100:.1f}%（{meta['n']} 样本）")


def build_auction_leader_narrative(*, date: str, prev_date: str,
                                   leader_name: str, leader_code: str, board: str | None,
                                   push_line: str | None, bid_line: str | None,
                                   structure: str | None,
                                   seal_quality_line: str | None = None,
                                   source_line: str | None = None,
                                   opportunity_line: str | None = None,
                                   topic_line: str | None = None,
                                   trial_line: str | None = None,
                                   bidding_series_line: str | None = None,
                                   peer_line: str | None = None,
                                   limit_line: str | None = None,
                                   ladder_line: str | None = None,
                                   struct_anchor_line: str | None = None,
                                   base_rate: str | None = None,
                                   sector_judgment: str | None = None,
                                   theme_heat_line: str | None = None,
                                   gene_line: str | None = None,
                                   reason_line: str | None = None,
                                   popularity_rank_line: str | None = None,
                                   notice_count_line: str | None = None,
                                   regulatory_line: str | None = None,
                                   lhb_facts_line: str | None = None,
                                   push_board: str | None = None,
                                   trial_board: str | None = None,
                                   opportunity_board: str | None = None,
                                   topic_board: str | None = None,
                                   industry_name: str | None = None,
                                   theme_library_line: str | None = None,
                                   evidence_block: str) -> str:
    """个股级晨间叙事（顺序固定，便于逐字复现与回归比对）。

    板块归属行口径桥：归属板名外的同股异名各轨并列——push_board（KPL 推送的
    题材炒作概念，2026-11-13 裁决：板块归属取韭研板块名，推送概念作事实并列
    披露）、trial_board（试盘板块 root 名，与 ABM 归属分轨）、opportunity_board
    （盘前机会早知道正文题材锚名）、topic_board（明天炒什么要点题材名）、
    industry_name（产业树节点名）；各轨仅在与归属板名异名时出现（产业树名另与
    试盘板块名去重），同名不占位。
    source_line = 入选来源行（多源选股：主来源徽章在首，人群构成数据事实）。
    `popularity_rank_line` 接线（身位题证据清单/Top3 例外此前悬空）：与涨停原因行
    同源 reason_corpus，零新采集；None 不出行。
    `seal_quality_line` = 昨日封板质量行（T−1 池档直读，与题材链封板质量行同源
    同口径）；纯语料补行，题面 hash 不动，None 不出行。
    """
    belong = f"板块归属：{board}" if board else None
    lines = [f"{date} 交易日 · 竞价龙头盘前投喂"]
    lines.append(f"待判龙头：{leader_name}（{leader_code}）")
    if belong:
        bridges = []
        if push_board and push_board != board:
            bridges.append(f"竞价推送概念：{push_board}")
        if trial_board and trial_board != board:
            bridges.append(f"试盘板块：{trial_board}")
        if opportunity_board and opportunity_board != board:
            bridges.append(f"机会概念：{opportunity_board}")
        if topic_board and topic_board != board:
            bridges.append(f"明天炒什么题材：{topic_board}")
        if industry_name and industry_name != board and industry_name != trial_board:
            bridges.append(f"产业树：{industry_name}")
        if bridges:
            belong += f"（{'；'.join(bridges)}）"
        lines.append(belong)
    if theme_library_line:
        lines.append(theme_library_line)
    for ln in (source_line, push_line, opportunity_line, topic_line, limit_line,
               trial_line, bidding_series_line, peer_line, bid_line, structure,
               seal_quality_line, ladder_line, struct_anchor_line,
               base_rate, sector_judgment, theme_heat_line, gene_line, reason_line,
               popularity_rank_line, notice_count_line, regulatory_line, lhb_facts_line):
        if ln:
            lines.append(ln)
    if evidence_block:   # review R1：空块（无内容行）不出裸头/空行
        lines.append(evidence_block)
    return "\n".join(lines)


def build_auction_sector_narrative(*, date: str, prev_date: str, market_line: str,
                                   board: str, push_line: str | None,
                                   board_structure: str | None,
                                   bid_line: str | None = None,
                                   base_rate: str | None = None,
                                   lhb_facts_line: str | None = None,
                                   reason_line: str | None = None,
                                   regulatory_line: str | None = None,
                                   evidence_block: str) -> str:
    """板块级晨间叙事（深度/延续两题；双源入选股并列事实）。"""
    lines = [f"{date} 交易日 · 竞价龙头盘前投喂"]
    if market_line:
        lines.append(f"昨日（{prev_date}）{market_line}")
    lines.append(f"待判板块：{board}")
    for ln in (push_line, board_structure, bid_line, base_rate, reason_line,
               regulatory_line, lhb_facts_line):
        if ln:
            lines.append(ln)
    if evidence_block:   # review R1：空块（无内容行）不出裸头/空行
        lines.append(evidence_block)
    return "\n".join(lines)