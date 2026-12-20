# -*- coding: utf-8 -*-
"""板块节点·竞价冻结（sector-nodes auction）。

定位：集合竞价撮合后（9:26:35 快照落库 / 9:27:00 冻结）的板块-日竞价节点；
不替代收盘定档 sector_nodes v5 单主链（两口径分集合分用途）。本模块纯函数层，
零 DB 零 IO；原料（竞价涨幅/昨日封板池/T-1 节点档）由 operations 层单源取齐传入。

哲学（照搬 v5「转折强才是真强」）：昨日非弱势不贴竞价先手、昨日非强势不贴竞价
冰点（防标签通胀）；竞价口径语义与收盘不同——竞价冰点必须带「盘中未定」水印；
原料缺一律 unknown 注记，绝不拿 0 冒充冰点。

a2 代际（master 模式出标）：判据档同 a1（先手/冰点/强承接），断零档（冰点）
只在「竞价涨停 0 家」可证时定档——成员行情覆盖达标、非撮合前口径、行情未
预算截断；强承接/先手为下界读法（缺员只会低估家数，保守成立）；T-1 档有行
但昨日封板家数不可考收窄为不可判。a1 路径逐字保持，历史 a1 冻结档不改写。
"""
from __future__ import annotations

from typing import Any

from backend.analysis.hotlist.sector_nodes import WEAK_NODES

AUCTION_NODE_VERSION = "a1"
AUCTION_NODE_VERSION_A2 = "a2"

# 竞价节点枚举与优先级（判据表：从高到低，命中即定档；node=None=不贴标，
# 前端回落 T-1 收盘定档节点；改动须新代际+用户批准）
AUCTION_NODE_ORDER = ("auction_wzs", "auction_ice", "auction_strong",
                      "unknown", "none")
AUCTION_NODE_LABELS_CN = {
    "auction_wzs": "竞价先手",
    "auction_ice": "竞价冰点",
    "auction_strong": "竞价强承接",
    "unknown": "不可判",
    "none": "—",
}
AUCTION_ICE_INTRADAY_NOTE = "竞价冰点为盘中未定口径（开盘后才见分晓），收盘定档以 sector_nodes 为准"

# 断零可证门槛：成员行情覆盖率 knownN/memberN 达标时原始 0 才算真 0，
# 恰等于阈值视为可判；低于阈值 0 不可证伪，按不可考走（不伪 0）
MIN_MEMBER_COVERAGE = 0.9

# 弱势节点（竞价先手的合法昨日端点；与 v5 WEAK_NODES 单源同值）
AUCTION_WEAK_PREV = WEAK_NODES
# 强势节点（竞价冰点的合法昨日端点）
AUCTION_STRONG_PREV = ("mainline", "fermenting")


def board_continuation(*, n1: int | None, n0a_raw: int | None,
                       member_n: int | None, known_n: int | None,
                       min_cov: float = MIN_MEMBER_COVERAGE) -> str:
    """板块竞价承接态五态粗分（纯函数；原料缺一律 unknown，不伪 0）。

    n1 不可考 → unknown；昨日无封板（n1=0）→ none_prev；板块无产业树成员、
    或行情覆盖率 known_n/member_n < min_cov（恰等于 min_cov 视为可判）→
    unknown；可判后按原始竞价涨停家数（不施冰点安全门）分档：
    0 家 → zero；低于昨日封板家数 → partial；不低于昨日 → full。
    """
    if n1 is None:
        return "unknown"
    if n1 == 0:
        return "none_prev"
    if not member_n:
        return "unknown"
    if known_n is None or known_n / member_n < min_cov:
        return "unknown"
    if n0a_raw is None:
        return "unknown"
    if n0a_raw == 0:
        return "zero"
    if n0a_raw < n1:
        return "partial"
    return "full"


def classify_auction_board_day(*, prev_node: str | None, n1: int | None,
                               n0a: int | None, prom_a: int | None,
                               first_a: int | None,
                               leader_sealed: bool | None,
                               prev_first: int | None) -> dict[str, Any]:
    """单板块-日竞价节点判定（判据表逐字实现）。

    可考性约定（与 v5 同哲学，fail-visible 不伪 0）：n0a=None=竞价涨停集合
    不可考（快照/成员行情缺）→ unknown；n1=None=昨日家数不可考，涉判据不命中
    并注记；prom_a=None=昨日封板池不可算，先手不判并注记；
    leader_sealed=None=龙一竞价状态不可考 → 冰点不可判（unknown）、
    先手首板分支可救（v5 同款「或」分支）。
    返回 {node, basis, notes}；node=None=未命中任何档（回落收盘定档）。
    """
    basis: list[str] = []
    notes: list[str] = []

    if n0a is None:
        notes.append("竞价涨停家数不可考（快照/成员行情缺），节点不可判（不伪装成冰点）")
        return {"node": "unknown", "basis": basis, "notes": notes}

    weak_prev = prev_node in AUCTION_WEAK_PREV
    strong_prev = prev_node in AUCTION_STRONG_PREV
    if n1 is None:
        notes.append("昨日封板家数不可考，先手/强承接判据不命中")
    if prom_a is None and weak_prev:
        notes.append("昨日封板池不可算，先手晋级分支不判")

    # 1 竞价先手：昨日∈{转弱,退潮} 且 家数承接回升 且 竞价晋级>0 且
    # （龙一竞价续板 或 首板倍增收紧：prev_first≥1 且 first_a≥max(2×prev_first,3)）
    if (weak_prev and n1 is not None and n0a >= n1
            and prom_a is not None and prom_a >= 1):
        leader_ok = leader_sealed is True
        first_ok = (prev_first is not None and prev_first >= 1
                    and first_a is not None and first_a >= max(2 * prev_first, 3))
        if leader_ok:
            basis.append(f"昨日节点={prev_node}")
            basis.append(f"竞价涨停 {n1}→{n0a} 承接回升")
            basis.append(f"竞价晋级 {prom_a} 家")
            basis.append("龙一竞价续板")
            return {"node": "auction_wzs", "basis": basis, "notes": notes}
        if first_ok:
            basis.append(f"昨日节点={prev_node}")
            basis.append(f"竞价涨停 {n1}→{n0a} 承接回升")
            basis.append(f"竞价晋级 {prom_a} 家")
            basis.append(f"首板 {first_a} 家 ≥ 昨日 {prev_first} 家×2 且 ≥3（v2d 收紧同构）")
            return {"node": "auction_wzs", "basis": basis, "notes": notes}
        if leader_sealed is None:
            notes.append("龙一竞价状态不可考，先手龙一分支不判")

    # 2 竞价冰点（盘中未定）：昨日∈{主升,发酵} 且 竞价涨停 0 家 且 龙一竞价未涨停
    if strong_prev and n0a == 0:
        if leader_sealed is False:
            basis.append(f"昨日节点={prev_node}")
            basis.append("竞价涨停 0 家")
            basis.append("龙一竞价未涨停（未续板）")
            notes.append(AUCTION_ICE_INTRADAY_NOTE)
            return {"node": "auction_ice", "basis": basis, "notes": notes}
        if leader_sealed is None:
            notes.append("龙一竞价状态不可考，冰点不可判（不伪装成冰点）")
            return {"node": "unknown", "basis": basis, "notes": notes}
        notes.append("龙一竞价续板，冰点不判")

    # 3 竞价强承接：竞价涨停家数不低于昨日封板家数且 ≥2（prom_a 只披露不判）
    if n1 is not None and n0a >= max(n1, 2):
        basis.append(f"竞价涨停 {n0a} 家 ≥ 昨日封板 {n1} 家")
        if prom_a is not None:
            basis.append(f"竞价晋级 {prom_a} 家（披露不判）")
        return {"node": "auction_strong", "basis": basis, "notes": notes}

    # 4 未命中任何档 → 不贴标，前端回落 T-1 收盘定档
    return {"node": None, "basis": basis, "notes": notes}


def classify_auction_board_day_a2(*, prev_node: str | None, n1: int | None,
                                  n0a: int | None, prom_a: int | None,
                                  first_a: int | None,
                                  leader_sealed: bool | None,
                                  prev_first: int | None,
                                  in_prev_doc: bool) -> dict[str, Any]:
    """单板块-日竞价节点判定（a2 判据表，从高到低命中即定档；档同 a1，断零
    须可证、不可判收窄）。

    记号：n1=昨日封板家数（T-1 收盘节点档行 count，缺则家数史尾值）；
    n0a=板块成员今日竞价涨停家数（原始值经覆盖率门/撮合前口径门/预算截断门
    后传入）；prom_a=昨日封板池∩成员中今日竞价涨停数；leader_sealed=T-1 龙一
    今日竞价是否涨停；in_prev_doc=T-1 收盘节点档是否有该板块行。

    可考性约定（fail-visible 不伪 0）：n0a=None=竞价涨停集合不可考，竞价档均
    不可证，按昨日封板家数分流：档有行但 n1 不可考 → unknown、n1≥1 →
    unknown、昨日无封板或新出现板块 → 不贴标；n0a≥1 为下界读法（缺员只会
    低估家数，承接类保守成立）；n1=None=昨日家数不可考，涉判据不命中并注记；
    prom_a=None=昨日封板池不可算，先手不判并注记；leader_sealed=None=龙一
    竞价状态不可考 → 冰点不可判（unknown）、先手首板分支可救。
    返回 {node, basis, notes}；node=None=未命中任何档（回落收盘定档）。
    """
    basis: list[str] = []
    notes: list[str] = []
    weak_prev = prev_node in AUCTION_WEAK_PREV
    strong_prev = prev_node in AUCTION_STRONG_PREV

    # 竞价涨停集合不可考：竞价档均不可证，按昨日封板家数可考性分流
    if n0a is None:
        if in_prev_doc and n1 is None:
            notes.append("T-1 档有行但昨日封板家数不可考，节点不可判")
            return {"node": "unknown", "basis": basis, "notes": notes}
        if n1 is not None and n1 >= 1:
            notes.append("竞价涨停家数不可考（成员行情缺/撮合前口径），"
                         "竞价档不可证（不伪装成冰点/强承接）")
            return {"node": "unknown", "basis": basis, "notes": notes}
        if n1 == 0:
            notes.append("昨日无封板，不贴竞价标")
            return {"node": None, "basis": basis, "notes": notes}
        notes.append("新出现板块（T-1 无节点档且家数史不可考），不贴竞价标")
        return {"node": None, "basis": basis, "notes": notes}

    if n1 is None:
        notes.append("昨日封板家数不可考，先手/承接判据不命中")
    if prom_a is None and weak_prev:
        notes.append("昨日封板池不可算，先手晋级分支不判")

    # 1 竞价先手（a1 判据 1 同款）：昨日∈{转弱,退潮} 且 家数承接回升 且
    # 竞价晋级>0 且（龙一竞价续板 或 首板倍增收紧）
    if (weak_prev and n1 is not None and n0a >= n1
            and prom_a is not None and prom_a >= 1):
        leader_ok = leader_sealed is True
        first_ok = (prev_first is not None and prev_first >= 1
                    and first_a is not None and first_a >= max(2 * prev_first, 3))
        if leader_ok:
            basis.append(f"昨日节点={prev_node}")
            basis.append(f"竞价涨停 {n1}→{n0a} 承接回升")
            basis.append(f"竞价晋级 {prom_a} 家")
            basis.append("龙一竞价续板")
            return {"node": "auction_wzs", "basis": basis, "notes": notes}
        if first_ok:
            basis.append(f"昨日节点={prev_node}")
            basis.append(f"竞价涨停 {n1}→{n0a} 承接回升")
            basis.append(f"竞价晋级 {prom_a} 家")
            basis.append(f"首板 {first_a} 家 ≥ 昨日 {prev_first} 家×2 且 ≥3（v2d 收紧同构）")
            return {"node": "auction_wzs", "basis": basis, "notes": notes}
        if leader_sealed is None:
            notes.append("龙一竞价状态不可考，先手龙一分支不判")

    # 2 竞价冰点·盘中未定（a1 判据 2 同款）：昨日∈{主升,发酵} 且 竞价涨停
    # 0 家 且 龙一竞价未涨停
    if strong_prev and n0a == 0:
        if leader_sealed is False:
            basis.append(f"昨日节点={prev_node}")
            basis.append("竞价涨停 0 家")
            basis.append("龙一竞价未涨停（未续板）")
            notes.append(AUCTION_ICE_INTRADAY_NOTE)
            return {"node": "auction_ice", "basis": basis, "notes": notes}
        if leader_sealed is None:
            notes.append("龙一竞价状态不可考，冰点不可判（不伪装成冰点）")
            return {"node": "unknown", "basis": basis, "notes": notes}
        notes.append("龙一竞价续板，冰点不判")

    # 3 竞价强承接（a1 判据 3 同款）：竞价涨停家数不低于昨日封板家数且 ≥2
    if n1 is not None and n0a >= max(n1, 2):
        basis.append(f"竞价涨停 {n0a} 家 ≥ 昨日封板 {n1} 家")
        if prom_a is not None:
            basis.append(f"竞价晋级 {prom_a} 家（披露不判）")
        return {"node": "auction_strong", "basis": basis, "notes": notes}

    # 4 不可判收窄：T-1 档有行但昨日封板家数不可考（判据 1/3 均消费 n1）
    if in_prev_doc and n1 is None:
        notes.append("T-1 档有行但昨日封板家数不可考，节点不可判")
        return {"node": "unknown", "basis": basis, "notes": notes}

    # 5 不贴标：昨日无封板；昨日有封板但竞价承接未命中档；新出现板块
    if n1 == 0:
        notes.append("昨日无封板，不贴竞价标")
    elif n1 is not None:
        notes.append(f"昨日封板 {n1} 家、竞价涨停 {n0a} 家，未命中竞价档，不贴竞价标")
    else:
        notes.append("新出现板块（T-1 无节点档且家数史不可考），不贴竞价标")
    return {"node": None, "basis": basis, "notes": notes}
