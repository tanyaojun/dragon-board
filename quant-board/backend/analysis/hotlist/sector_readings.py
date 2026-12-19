# -*- coding: utf-8 -*-
"""板块读数统一实现：输入 = 板块日成员集与各行情集合，输出 = 读数。

读数定义的唯一来源是板块主数据合同的读数语义统一表：成员一律由调用方从主数据
解析器取好（members_of / profile），本模块零 I/O、不解析板块名、不推导成员。
计数在成员全宇宙上进行——一只股票属于多个实体时各实体各计一次。行情集合不可考
（None）时对应读数返回 None，不以 0 代替。代码统一取后 6 位，由调用方保证。

家数序列、行集与名字解析属于归档与服务层，不在本模块；活跃成员与全成分的横
截面聚合继续由 sector_agg.aggregate_day 计算，调用方把本模块给出的成员集传入。
"""
from __future__ import annotations

from typing import Any, Iterable

from backend.analysis.hotlist.auction_leader_ammo import sector_breadth, sector_follow_count

# 同板块池的共享标签：把成员池适配成跟风/宽度判定所需的「code → 板块名列表」形状
_POOL_LABEL = "同板块池"


def _codes(values: Any) -> set[str]:
    """集合统一为后 6 位代码集合（空值按空集）。"""
    return {str(c).strip()[-6:] for c in (values or ()) if c and str(c).strip()}


def _c6(code: Any) -> str:
    return str(code or "").strip()[-6:]


def count_in(members: Any, universe: Any) -> int | None:
    """成员落在某个行情集合里的家数：|M ∩ U|；U 不可考返回 None。"""
    if universe is None:
        return None
    return len(_codes(members) & _codes(universe))


def sealed_counts(members: Any, sealed_today: Any, sealed_prev: Any,
                  sealed_prev2: Any) -> dict[str, int | None]:
    """封板家数三读数：今封 count、昨封 n1、前日 n2，各自不可考为 None。"""
    return {"count": count_in(members, sealed_today),
            "n1": count_in(members, sealed_prev),
            "n2": count_in(members, sealed_prev2)}


def auction_counts(members: Any, auction_up: Any, sealed_prev: Any) -> dict[str, int | None]:
    """竞价读数：n0a = 成员中竞价涨停家数；firstA = 其中昨日未封板的家数；
    promA = 其中昨日封板的家数（竞价晋级）。

    竞价涨停集合不可考 → 三者 None；昨日封板集合不可考 → n0a 仍可考，firstA /
    promA 为 None。
    """
    if auction_up is None:
        return {"n0a": None, "firstA": None, "promA": None}
    up = _codes(members) & _codes(auction_up)
    if sealed_prev is None:
        return {"n0a": len(up), "firstA": None, "promA": None}
    prev = _codes(sealed_prev)
    return {"n0a": len(up), "firstA": len(up - prev), "promA": len(up & prev)}


def touched_counts(members: Any, touched_today: Any, touched_prev: Any) -> dict[str, int | None]:
    """炸板家数：今日 zhabanN、昨日 prevZhabanN（触板未封集合口径），不可考为 None。"""
    return {"zhabanN": count_in(members, touched_today),
            "prevZhabanN": count_in(members, touched_prev)}


def _streak_at_least(streaks: Any, code: str, threshold: int) -> bool:
    """连板高度是否达到阈值；高度缺失或非整数按不可知处理（不计入）。"""
    value = (streaks or {}).get(code)
    if isinstance(value, bool) or not isinstance(value, int):
        return False
    return value >= threshold


def promotion(members: Any, sealed_prev: Any, sealed_today: Any, streaks: Any, *,
              in_prev_pool: Any = None) -> dict[str, int | None]:
    """晋级读数：晋级集合 = 成员中昨日封板且今日仍封板的股票。

    promN = 晋级家数；promGe2 = 其中真连板 ≥2 的家数（连板高度不可考时 promN 可考
    而 promGe2 为 None）；promOutOfPoolN / promOutOfPoolGe2 = 其中昨日不在韭研名单池
    的家数，只作披露，名单池未给出时为 None。任一封板集合不可考 → 全部 None。
    """
    if sealed_prev is None or sealed_today is None:
        return {"promN": None, "promGe2": None, "promOutOfPoolN": None, "promOutOfPoolGe2": None}
    promoted = _codes(members) & _codes(sealed_prev) & _codes(sealed_today)
    ge2 = ({c for c in promoted if _streak_at_least(streaks, c, 2)}
           if streaks is not None else None)
    out = {"promN": len(promoted), "promGe2": len(ge2) if ge2 is not None else None,
           "promOutOfPoolN": None, "promOutOfPoolGe2": None}
    if in_prev_pool is not None:
        out_of_pool = promoted - _codes(in_prev_pool)
        out["promOutOfPoolN"] = len(out_of_pool)
        out["promOutOfPoolGe2"] = len(out_of_pool & ge2) if ge2 is not None else None
    return out


def ladder_shape(members: Any, sealed: Any, streaks: Any) -> dict[str, int] | None:
    """板内梯队形态：成员中今日封板股票按连板高度分布。

    first = 首板、two = 2 板、threePlus = 3 板及以上、unknown = 高度不可知（缺失、
    非整数或小于 1）。封板集合不可考返回 None。
    """
    if sealed is None:
        return None
    shape = {"first": 0, "two": 0, "threePlus": 0, "unknown": 0}
    for code in sorted(_codes(members) & _codes(sealed)):
        value = (streaks or {}).get(code)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            shape["unknown"] += 1
        elif value == 1:
            shape["first"] += 1
        elif value == 2:
            shape["two"] += 1
        else:
            shape["threePlus"] += 1
    return shape


def active_members(members: Any, sealed_by_day: Any, *, window: int = 10) -> dict[str, Any]:
    """活跃成员：成员中在最近 window 个池可得日里任一日封板的股票。

    sealed_by_day = (日期, 当日封板集合或 None) 的可迭代对象，任意顺序；None 表示
    该日池缺失，不计入窗口。返回 codes（后 6 位代码集合）、windowDays（实际取到的
    可得日数）、daysShort（可得日不足 window 个）。
    """
    days = sorted(((str(d), s) for d, s in (sealed_by_day or ()) if s is not None),
                  key=lambda x: x[0], reverse=True)[:max(0, int(window))]
    union: set[str] = set()
    for _day, sealed in days:
        union |= _codes(sealed)
    return {"codes": _codes(members) & union, "windowDays": len(days),
            "daysShort": len(days) < int(window)}


def _pool_boards(leader_code: Any, peers: Any) -> dict[str, list[str]]:
    """成员池 → 跟风/宽度判定所需的形状：池内每个成员（含龙头）共享同一板块标签。"""
    pool = _codes(peers)
    pool.add(_c6(leader_code))
    return {code: [_POOL_LABEL] for code in pool}


def follow_count(leader_code: Any, peers: Any, open_pcts: dict[str, Any],
                 limit_half_of: Any) -> dict:
    """跟风家数：同板块池内撮合涨幅不低于当日限制一半的其他成员家数。

    判定与返回形状沿用 sector_follow_count（三态 no_board / missing / counted），
    同板块池 = peers（龙头主归属实体的成员集）。空池 → no_board。
    """
    if not _codes(peers):
        return {"follow_n": None, "follow": [], "state": "no_board",
                "follow_pool": None, "follow_ratio": None}
    return sector_follow_count(leader_code, _pool_boards(leader_code, peers), open_pcts,
                               limit_half_of)


def breadth(leader_code: Any, peers: Any, trial_rows: dict) -> dict | None:
    """板块宽度四读数（poolN / nearN / strongN / amtRank），判定与返回形状沿用
    sector_breadth，同板块池 = peers。空池 → None（宽度不可定义）。"""
    if not _codes(peers):
        return None
    return sector_breadth(leader_code, _pool_boards(leader_code, peers), trial_rows)
