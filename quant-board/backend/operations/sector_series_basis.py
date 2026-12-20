# -*- coding: utf-8 -*-
"""节点档归档的成员基准披露。

切换后 21 个交易日内，按日归档的板块家数序列跨切换前后两种成员基准（切换前档无
membershipBasis 键 = 各链自有打标分组口径），带跨日读数的档逐档披露：截至本档日期
已按主数据口径落档的收盘节点档数，与归档窗口是否仍跨两种基准。
"""
from __future__ import annotations

from typing import Any

NODE_COLLECTION = "hotlist_jev_sector_nodes"
WINDOW_DAYS = 21
MASTER_BASIS = "sector_master"


def series_basis(db: Any, date: str, *, basis: str) -> dict[str, Any]:
    """本档读数的成员基准与归档窗口披露。

    masterDocDays = 日期 ≤ date、membershipBasis=sector_master 的收盘节点档数（读失败
    记 None，不伪 0）；mixed = 该数不足 WINDOW_DAYS，归档家数序列仍跨两种基准。
    """
    days: int | None
    try:
        days = sum(1 for d in db[NODE_COLLECTION].find(
            {"membershipBasis": MASTER_BASIS}, {"_id": 1})
            if str(d.get("_id") or "").split(":", 1)[0] <= date)
    except Exception:  # noqa: BLE001 — 披露读失败不阻断落档
        days = None
    return {"basis": basis, "windowDays": WINDOW_DAYS, "masterDocDays": days,
            "mixed": None if days is None else days < WINDOW_DAYS}
