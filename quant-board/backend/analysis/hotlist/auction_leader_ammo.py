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

import re

from typing import Any

from backend.operations.auction_trial_derive import normalize_trial_time

_TIME_PAT = re.compile(r"^\d{2}:\d{2}(:\d{2})?$")   # 规范 hh:mm(:ss)（finding-2 防御）
from backend.analysis.hotlist.theme_leader_ammo import (
    QUESTIONS_THEME_LEADER,
    _qnum,
    _questions_hash,
)

QUESTION_SET_VERSION_AUCTION_LEADER = "vA8"   # 2026-12-02 证据门收窄换代（预登记 auction-leader-vA8-kpl-theme-fallback-preregistration-20261202，用户裁决）：封板题④「三层题材证据缺失判 insufficient」改为「竞价三类证据行全部缺席判 insufficient，题材证据缺席不是 insufficient 理由」（题材证据仅作③背景，与门控收窄同口径；程序门只强制催化硬度题）；板块归属增 KPL 题材库兜底（叙事新增题材库归属行，题面不变）。前版 vA7 = 2026-11-28 过程形态换代（预登记 auction-leader-vA7-process-shape-seat-retirement-20261128，用户裁决）：身位题退役（85 份已结算档 core/contested 差 4.6pp 且必引证据 0 在场）、trial_settlement_pattern 换 auction_process_shape（一字/非一字 72%/48% 主轴保留、时点轴退役）、封板题竞昨比改正+催化升档确证删除（soft_meme 73%>hard_fact 36% 反直觉）+偏离依据结构化小题 seal_deviation_basis。前版 vA6 = f945412269fd（跨代不可比）
AMMO_VERSION_AUCTION_LEADER = "2026-12-04a"   # 第4源「明天炒什么」接入（预登记 auction-leader-tomorrow-topic-mbl-gate-preregistration-20261203）：明天源入选股增叙事行（事件标题/时点/题材名/要点说明，纯数据事实）+板块归属口径桥增明天炒什么题材轨（题面 hash 不动）。前版 2026-12-03b = 竞价语料可读性修正（竞昨比行内公式+精度统一；题面 hash 不动）。再前 2026-12-02a = 题材库兜底换代（预登记 auction-leader-vA8-kpl-theme-fallback-preregistration-20261202，用户裁决）：题材库归属行（仅题材库兜底归属股：主板块+另属题材清单，板内解析/产业树各轨归位不变）。前版 2026-11-30b = 多源选股换代（预登记 auction-leader-multi-source-selection-preregistration-20261130，用户裁决）：入选来源行（主来源徽章）+盘前机会早知道行（文章标题/时点/题材锚/个股说明）+基础率锚按主来源分桶（行带来源徽章）+口径桥增机会概念；「竞价强度入选」行随资格门链退役删除。再前 2026-11-30a = 盘前机会早知道栏目节接入（题材证据块 include_article 可选节，窗口/匹配口径同快讯，题面 hash 不动）。更前 2026-11-28b = B2 竞价事实行整理：试盘行只留委买额轨迹（成交/换手归竞价行单一事实源）+过程事实行按维度分组并给首帧→撮合差读数+板块归属行口径桥（推送概念/试盘板块/产业树各轨异名才出）。最早 2026-11-19a = 竞价三字段单一投影层

# 板块级子集（原文复用 v17，一字不改）
AUCTION_SECTOR_QUESTIONS = ("theme_speculation_depth", "theme_continuation")

QUESTIONS_AUCTION_LEADER = {
    "theme_speculation_depth": QUESTIONS_THEME_LEADER["theme_speculation_depth"],
    "theme_continuation": QUESTIONS_THEME_LEADER["theme_continuation"],
    "auction_leader_seal_today": {
        "type": "choice",
        "instructions": "仅依据所给证据，判断该竞价龙头在**当日**（本交易日）继续封板"
                        "（涨停）的概率落在哪一档。只判概率档位，不预测价格、不给买卖"
                        "建议。硬规则：①锚对齐：概率中枢=「竞价封板基础率」锚行（程序"
                        "直算、随窗滚动的历史竞价龙头当日封板率）；档位偏离中枢一档以上"
                        "（上调或下调）须在「偏离依据」题选对应证据类型，偏离不得凭整体"
                        "行情乐观或悲观；锚行缺席时按在场证据判档且 confidence ≤0.6，"
                        "不得以「无历史锚」判 insufficient；②量化证据：「竞价」行（竞价"
                        "涨幅/竞价净额/竞价换手/竞价成交额/竞昨比/涨停委买额/同板竞价"
                        "对比；竞昨比=竞价成交量/昨日成交量×100，涨停委买额=一字封队"
                        "强度）、「竞价试盘」行（撮合涨幅、首开额/首加额/最大额/最终额）"
                        "与「同板试盘对比」行（板内撮合涨幅与成交额排位、板均值）是当日"
                        "承接的三条可量化判据源，时点语义与轨迹合读详见形态题。一字板"
                        "分支：09:25 匹配价≈涨停限制且竞价成交/换手为零时按硬一字读法，"
                        "竞价零值是「无对手盘」而非抛压，不得作负证据，涨停委买额作封队"
                        "强度证据；试盘行缺席时回退按竞价行判据，不得悬空引用缺席行。"
                        "竞价放量高开且净额为正=承接强；竞价缩量低开或净额大幅为负=承接"
                        "弱。偏离而引用时必须点名具体数字；行缺席时不得以该行为由调档，"
                        "也不得自行补 0；③背景披露：题材证据块、「催化硬度」题判答、昨日"
                        "结构事实（连板高度/首封时点/昨日封板与否）与涨停基因行（历史"
                        "打板画像）只作背景佐证——催化硬度与当日封板在已结算样本上无"
                        "稳定同向关系，不得以催化硬度或身位类结构特征升降档；④缺失门："
                        "竞价行、竞价试盘行、竞价过程事实行全部缺席判 insufficient；"
                        "题材证据缺席不是 insufficient 的理由，不得用结构特征硬填空档。",
        "criteria": {
            "high_ge65": "高概率≥65%：竞价放量高开且净额为正（承接强），或硬一字"
                         "（撮合≈限价且成交/换手为零、涨停委买额成封队）；同板试盘"
                         "对比排位靠前或板均值显著为正可作佐证",
            "mid_45_65": "中等 45%-65%：承接证据一强一弱，或与锚中枢同档；典型：竞价"
                         "强但净额/首加额偏弱，或高开但同板试盘对比落后",
            "low_25_45": "偏低 25%-45%：竞价缩量低开或净额大幅为负（承接弱），或同板"
                         "试盘对比全面落后且无独立承接证据",
            "verylow_lt25": "很低<25%：竞价大幅低开+净额大幅流出，且题材退潮（板块判定"
                            "=退潮期/临近结束）或昨日断板今日无承接",
            "insufficient": "证据不足：竞价行、竞价试盘行、竞价过程事实行全部缺席；"
                            "题材证据缺席不是 insufficient 的理由；锚行缺席本身不是 "
                            "insufficient 理由",
        },
    },
    # 方向解耦（vA3 裁决保留）：负面硬事实按硬事实计档，本题只判「有多可证实」不判方向。
    "leader_catalyst_hardness": {
        **QUESTIONS_THEME_LEADER["leader_catalyst_hardness"],
        # 竞价叙事无爆发原因行/打标交叉行（题材链专属装配位），证据清单收窄防悬空引用；
        # ③交叉参考规则保留（条件式，行缺席不触发）。
        "instructions": QUESTIONS_THEME_LEADER["leader_catalyst_hardness"]["instructions"]
                        .replace("（涨停原因行/爆发原因行/板内解析/题材证据块/打标交叉行/"
                                 "公告计数行）",
                                 "（涨停原因行/板内解析/题材证据块/公告计数行）")
                        + "⑥方向解耦：负面硬事实（风险提示、股东减持等公司级可证实事实）"
                        "若为驱动事实同样按硬事实计档——硬度只判「可证实性」，不判利好"
                        "利空方向；其对封板/形态的影响由封板题与形态题合读，本题不得因"
                        "方向利空而降档至软催化（澄清/否认类按①驱动归因处理）。",
    },
    # 过程形态题（vA7，预登记 §2 A2）：主轴=撮合涨幅相对当日涨跌幅限制（一字/非一字
    # 分裂为已结算档最强单变量）；过程轴=首帧→撮合回落（探索性，判据不嵌率值分布）。
    "auction_process_shape": {
        "type": "choice",
        "instructions": "仅依据所给证据（竞价试盘行：撮合涨幅、首开额/首加额/最大额/"
                        "最终额；竞价过程事实行：首帧涨幅/委买额峰值/末帧涨幅与时点；"
                        "竞价行：竞价涨幅/竞价成交额/竞价换手；当日涨跌幅限制行），判断"
                        "该股当日集合竞价的**过程形态**属哪一档。形态档全部为 09:25 前"
                        "可观测事实，不涉及对日内走势或收盘的预测，不给买卖建议。硬规则："
                        "①主轴=撮合涨幅相对当日涨跌幅限制的位置（顶近限制/一半以上/"
                        "一半以下/为负），限制值以「当日涨跌幅限制」行为准；②过程轴="
                        "首帧涨幅与撮合涨幅之差：首帧明显高于撮合（差 ≥3 个百分点）为"
                        "冲高回落形态，理由须点名首帧与撮合两个数字；委买额轨迹（首开→"
                        "首加→最大→最终）只作档内合读——撤减不等于弱、维持不等于强，"
                        "不得单凭增减定档；③撮合涨幅以竞价行/试盘行为准，首帧涨幅以"
                        "竞价过程事实行为准，行缺席时该轴不得引用，也不得自行补 0；"
                        "④竞价试盘行、竞价过程事实行、竞价行全部缺席判 insufficient。",
        "criteria": {
            "oneword_seal": "一字封板型：撮合涨幅顶近当日涨停限制（≥95%）且竞价成交/"
                            "换手≈零（无对手盘），涨停委买额成封队",
            "steady_strong": "稳强型：撮合涨幅不低于当日限制一半，且首帧涨幅与撮合涨幅"
                             "之差 <3 个百分点（过程平稳，未大幅冲高回落）",
            "spike_fade": "冲高回落型：首帧涨幅比撮合涨幅高 ≥3 个百分点（竞价曾冲高后"
                          "回落承接）；合读委买额轨迹与撮合涨幅绝对水平",
            "weak_open": "弱开型：撮合涨幅低于当日限制一半或为负",
            "insufficient": "竞价试盘行、竞价过程事实行、竞价行全部缺席",
        },
    },
    # 偏离依据题（vA7，预登记 §2 A3）：把封板题「偏离须点名证据」义务结构化，可审计。
    "seal_deviation_basis": {
        "type": "choice",
        "instructions": "与「当日封板概率」题同调用：你的封板档位相对「竞价封板基础率」"
                        "锚行所处档位，偏离（上调/下调）所依据的证据类型是哪一类。只选"
                        "依据类型，不重复判概率。封板档位与锚行档位相同 → 选 "
                        "anchor_aligned；偏离时必须能在叙事中点名对应证据行的具体数字，"
                        "点不出具体数字选 other；锚行缺席时按实际依据类型选。",
        "criteria": {
            "anchor_aligned": "与锚同档，未偏离",
            "auction_evidence": "竞价承接证据：竞价六件套（净额/成交额/竞昨比/涨停委买"
                                "额）或同板试盘对比排位的具体数字",
            "process_evidence": "过程形态证据：首帧→撮合涨幅回落、委买额轨迹、一字形态"
                                "的具体数字",
            "catalyst_evidence": "当日新增催化证据：当日题材事件/新闻/公告的具体条目",
            "other": "其他证据或无法点名具体数字",
        },
    },
}
QUESTION_SET_HASH_AUCTION_LEADER = _questions_hash(QUESTIONS_AUCTION_LEADER)
AUCTION_LEADER_KEYS = tuple(QUESTIONS_AUCTION_LEADER)
# 个股级子集（同调用判答零额外调用次数；vA7 = 4 题：身位题退役，过程形态+偏离依据进场）
AUCTION_LEADER_QUESTIONS = ("auction_leader_seal_today", "leader_catalyst_hardness",
                            "auction_process_shape", "seal_deviation_basis")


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
    matched_pct = 当日撮合涨幅（bid 通道 bidding_pct 优先，试盘行 jj_percent 兜底；
    非数值不参与）：首帧段在场且差两位非零时给「首帧→撮合回落/抬升 N 个百分点」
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


def auction_trial_line(trial: dict | None) -> str | None:
    """当日竞价试盘行（KPL 竞价页 MorningBiddingList；2026-11-14c 骨架，合同定案前不接线）。

    trial = 盯盘试盘行具名字段（start_time/end_time/first_amount/first_add/
    max_amount/last_amount/jj_percent/jj_amount/jj_turnover；数值元或上游
    「961万」串均可，串原样透传）。缺位字段不出现；全缺 → None（整行缺席）。
    零值口径（review finding-8 裁决留痕）：试盘侧 0=缺席（无信息量不占位，
    §红线8 缺数据处理），与竞价侧「真零=事实」（一字板分支供给）不同，两行
    口径不同是有意设计。

    时点纪律（勘察 §4 语义警示）：jj_percent 是 end_time 时点快照——end_time ≥ 09:25
    标「竞价全程匹配」，早于则标「{end} 时点」；start/end 任一缺或非 hh:mm 规范
    格式 → 时点不可锚，撮合涨幅段整组不出（非规范串不得参与 ≥09:25 语义比较，
    事实不可出）。「撮合涨幅」（vA7 正名）：该值自换源起=MBL 撮合冻结开盘涨幅
    （jj_percent），旧名「试盘涨幅」失真。
    成交/换手不进试盘行（竞价行「竞价成交额/竞价换手」是判据引用的单一事实源，
    避免同一撮合时点量值双行重复投喂）；jj_amount/jj_turnover 只随试盘结构化
    载荷流转（同板对比行的板内排位继续消费 roster 聚合值）。
    语义警示：first/first_add/max/last_amount 语义待窗内与 App 同屏核对，
    只出 App 原名数值、不解释含义；pre_percent 不进叙事（结构行已覆盖昨日
    事实，交叉值走 corpusState.trialState.prevPercentCross 结构化留痕）。
    """
    if not isinstance(trial, dict):
        return None
    start = normalize_trial_time(trial.get("start_time"))
    end = normalize_trial_time(trial.get("end_time"))
    # 时点语义（≥09:25 比较与快照注）仅对规范 hh:mm(:ss) 开放；非规范串（含未补零
    # 带冒号）不得参与字典序比较——时点不可锚 = 快照事实不可出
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
    if canon:
        note = "竞价全程匹配" if end >= "09:25" else f"{end} 时点"
        pct = _trial_pct(trial.get("jj_percent"))
        if pct:
            auction_seg = f"；撮合涨幅 {pct}（{note}）"
    body = amounts + (auction_seg or "")
    if not body:
        return None
    head = "竞价试盘"
    if canon:
        head += f"（{start}–{end}）"
    elif start:
        head += f"（{start} 起）"
    return head + "：" + body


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
    /说明各自缺位不出现（无占位符）；payload 缺或四段全缺 → None（整行缺席）。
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
        segs.append(f"说明：{note}")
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
               seal_quality_line, ladder_line,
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