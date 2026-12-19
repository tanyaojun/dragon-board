# -*- coding: utf-8 -*-
"""板块节点·竞价冻结（sector-nodes auction）。

定位：集合竞价撮合后（9:26:35 快照落库 / 9:27:00 冻结）的板块-日竞价节点；
不替代收盘定档 sector_nodes v5 单主链（两口径分集合分用途）。本模块纯函数层，
零 DB 零 IO；原料（竞价涨幅/昨日封板池/T-1 节点档）由 operations 层单源取齐传入。

哲学（照搬 v5「转折强才是真强」）：昨日非弱势不贴竞价先手、昨日非强势不贴竞价
冰点（防标签通胀）；竞价口径语义与收盘不同——竞价冰点必须带「盘中未定」水印；
原料缺一律 unknown 注记，绝不拿 0 冒充冰点。
"""
from __future__ import annotations

from typing import Any

from backend.analysis.hotlist.sector_nodes import WEAK_NODES

AUCTION_NODE_VERSION = "a1"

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

# 弱势节点（竞价先手的合法昨日端点；与 v5 WEAK_NODES 单源同值）
AUCTION_WEAK_PREV = WEAK_NODES
# 强势节点（竞价冰点的合法昨日端点）
AUCTION_STRONG_PREV = ("mainline", "fermenting")


def board_continuation(*, n1: int | None, n0a_raw: int | None,
                       member_n: int | None, known_n: int | None,
                       min_cov: float = 0.9) -> str:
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
