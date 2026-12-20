# -*- coding: utf-8 -*-
"""板块主数据证据重算（只读）：证据链在 master 成员口径上重算并与 legacy 对照。

只换成员源，其余原料（竞价涨幅、昨日封板池、T-1 行、试盘行）逐键相同，差异全部
来自成员口径：①跟风轴（试盘池同板跟风 0 只 vs ≥1 只）；②竞价承接五态与
n0a/promA/firstA；③竞价节点判据（classify_auction_board_day 逐字重判）；
④龙头档封板率/炸板率分桶（零承接/龙一续板两读数，已结算档 × vA11 高位区，
master 与 legacy 双口径并列）+ M5（M4 + 龙一续板 L4 上调 L5，可解除个股封顶）
三档刻度与门旗；⑤冲突板块候选成员口径
诊断（粗桶/映射并集/KPL 同名题材三候选集逐板块-日 n1/n0a/承接，仅诊断不挑选
主源）；⑥板块日结局表（竞价承接零承接/有承接两档 × 当日收盘节点组的板块-日
结局，双口径并列 + E1 门）；⑦竞价可买人群候选轴（P=已结算可买行、H=P 中 M4=4
行：候选轴逐日表 / X1×X2 交叉表 / 三档格与留一日 Brier / 轴门与 S 门）；
⑧历史扩样验证（全部题集版本已结算档按现行判档纯函数重算档位，扩展可买高位区
H_E 与选定候选的 V1/V2/V3 评门与结论映射）。另附收盘链
封板家数对照（legacy 侧先按同原料重建并与档内值校验，校验通过才出对照）。
试盘行经共享读 helper（load_trial_rows）读取：冻结档缺席的日期会按该 helper 的
幂等规则补写试盘冻结缓存（kpl_auction_trial_frozen），除此之外不写任何集合。
输出 JSON 落 data/backups/sector_master/，报告 md 落 docs/hotlist-jev/。
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from datetime import date as _date
from pathlib import Path
from typing import Any

from backend.analysis.theme import sector_master_rules as rules
from backend.core.limit_rules import is_limit_up_pct

_BACKUP_DIR = Path(__file__).resolve().parents[2] / "data" / "backups" / "sector_master"
_DOCS_DIR = Path(__file__).resolve().parents[2] / "docs" / "hotlist-jev"

_AUCTION_READ_KEYS = ("node", "cont", "n0a", "n0aRaw", "promA", "firstA",
                      "memberN", "knownN")

# 板块日结局三组（收盘节点 → 组）：强势=弱转强/冒头/主升/发酵，弱势=转弱/退潮/
# 冰点。与 sector_nodes.WEAK_NODES（弱转强的合法昨日端点，不含冰点）语义不同，
# 不复用该常量。
OUTCOME_STRONG_NODES = ("mainline", "fermenting", "wzs", "brewing")
OUTCOME_WEAK_NODES = ("weakening", "collapse", "ice")

# 证据门阈值（组间差/逐日同向占比/样本量），结果不过门如实披露
GATE_MIN_DELTA_PP = 15.0            # 轴两档组间差门槛（百分点）
GATE_SAME_DIRECTION_RATIO = 2 / 3   # 逐日同向日数占比门槛
GATE_MIN_N_ZERO_BOARD_DAY = 20      # E1：零承接板块日总数门槛
GATE_MIN_N_AXIS = 10                # 轴门两组可评样本门槛（A1 零承接龙头 / A2 续板龙头）

# M5 三档刻度（封板率，百分点）：L5 下限 / L4 带 / LOW 上限
SCALE_L5_MIN_PP = 65.0
SCALE_L4_BAND_PP = (35.0, 65.0)
SCALE_LOW_MAX_PP = 15.0


def _norm(value: Any) -> str:
    return rules.normalize_name(value)


def _c6(code: Any) -> str:
    return str(code or "").strip()[-6:]


# ── 纯函数：比较与统计 ────────────────────────────────────────────────────────

def diff_auction_reads(legacy: dict, master: dict) -> dict:
    """单板块竞价读数对照（纯函数）：逐键取值与差异，changed=任一判据键不同。"""
    fields: dict[str, dict] = {}
    changed = False
    for key in _AUCTION_READ_KEYS:
        a, b = legacy.get(key), master.get(key)
        same = a == b
        fields[key] = {"legacy": a, "master": b, "same": same}
        if not same and key in ("node", "cont", "n0a", "promA", "firstA"):
            changed = True
    return {"board": legacy.get("board"), "changed": changed, "fields": fields}


def classify_follow_flip(legacy_n: Any, master_n: Any) -> str:
    """跟风家数翻转分类（纯函数）：以 0 只 vs ≥1 只为轴。"""
    def _band(v: Any) -> str:
        if v is None:
            return "none"
        return "zero" if v == 0 else "ge1"
    a, b = _band(legacy_n), _band(master_n)
    if a == b:
        return "same"
    return f"{a}->{b}"


def _is_node_artifact(flip: str) -> bool:
    """None↔unknown 的节点变化是可考性语义差（master 未解析→不可判 / 解析后
    判据不命中→未命中），不是判据反转。"""
    sides = flip.split("->")
    return "None" in sides and "unknown" in sides


def aggregate_auction(rows: list[dict]) -> dict:
    """竞价链对照聚合（纯函数）：节点翻转（区分可考性差与真判据翻转）、承接翻转、
    读数变化计数。"""
    out: dict[str, Any] = {"boards": len(rows), "nodeChanged": 0,
                           "nodeRealChanged": 0, "nodeArtifactChanged": 0,
                           "contChanged": 0, "n0aChanged": 0, "promAChanged": 0,
                           "memberNChanged": 0, "nodeRealFlips": {}}
    for r in rows:
        f = r["fields"]
        if not f["node"]["same"]:
            out["nodeChanged"] += 1
            key = f"{f['node']['legacy']}->{f['node']['master']}"
            if _is_node_artifact(key):
                out["nodeArtifactChanged"] += 1
            else:
                out["nodeRealChanged"] += 1
                out["nodeRealFlips"][key] = out["nodeRealFlips"].get(key, 0) + 1
        for key, field in (("cont", "contChanged"), ("n0a", "n0aChanged"),
                           ("promA", "promAChanged"), ("memberN", "memberNChanged")):
            if not f[key]["same"]:
                out[field] += 1
    return out


def aggregate_follow(rows: list[dict]) -> dict:
    """跟风轴对照聚合（纯函数）：0↔≥1 翻转与值变化计数。"""
    out: dict[str, Any] = {"leaders": len(rows), "bandSame": 0, "bandFlips": {},
                           "valueChanged": 0}
    for r in rows:
        flip = classify_follow_flip(r["legacyN"], r["masterN"])
        if flip == "same":
            out["bandSame"] += 1
            if r["legacyN"] != r["masterN"]:
                out["valueChanged"] += 1
        else:
            out["bandFlips"][flip] = out["bandFlips"].get(flip, 0) + 1
    return out


def aggregate_sealed(rows: list[dict]) -> dict:
    """收盘封板家数对照聚合（纯函数）：家数与昨封变化计数。"""
    out: dict[str, Any] = {"boards": len(rows), "countChanged": 0,
                           "prevCountChanged": 0, "countDeltaHist": {}}
    for r in rows:
        if r.get("legacyCount") != r.get("masterCount"):
            out["countChanged"] += 1
        if r.get("legacyPrevCount") != r.get("masterPrevCount"):
            out["prevCountChanged"] += 1
        if r.get("masterCount") is not None and r.get("legacyCount") is not None:
            delta = r["masterCount"] - r["legacyCount"]
            out["countDeltaHist"][delta] = out["countDeltaHist"].get(delta, 0) + 1
    return out


# ── ⑥ 板块日结局表：纯函数 ──────────────────────────────────────────────────

def board_day_state(cont: Any, prom_a: Any) -> str | None:
    """板块日承接结局态（纯函数）：竞价承接五态 × 竞价晋级 promA 分流。

    unknown→不可考；zero→零承接；partial/full 且 prom_a None→有承接·晋级不可考；
    prom_a ≥1→有承接·有晋级；prom_a=0→有承接·无晋级；其余（none_prev=昨日
    无封板、未知 cont 值）→None 不计入结局表：昨日无封板板块不构成承接轴样本，
    其缺席由行级读数字段披露，不伪装成任何一态。
    """
    if cont == "unknown":
        return "不可考"
    if cont == "zero":
        return "零承接"
    if cont in ("partial", "full"):
        if prom_a is None:
            return "有承接·晋级不可考"
        if prom_a >= 1:
            return "有承接·有晋级"
        if prom_a == 0:
            return "有承接·无晋级"
    return None


def outcome_group(node: Any) -> str:
    """收盘节点 → 板块日结局组（纯函数）：强势/弱势/平淡/无档。

    强势=mainline/fermenting/wzs/brewing，弱势=weakening/collapse/ice，
    normal→平淡；None/unknown/未知档→无档（当日收盘节点档无该板块行或不贴标）。
    """
    if node in OUTCOME_STRONG_NODES:
        return "强势"
    if node in OUTCOME_WEAK_NODES:
        return "弱势"
    if node == "normal":
        return "平淡"
    return "无档"


_BOARD_DAY_STATE_ORDER = ("零承接", "有承接·有晋级", "有承接·无晋级",
                          "有承接·晋级不可考", "不可考")
_OUTCOME_ANY_STATES = ("有承接·有晋级", "有承接·无晋级", "有承接·晋级不可考")


def _outcome_cell(rows: list[dict]) -> dict:
    """结局组读数（纯函数）：n/弱势数/强势数/平淡数/无档数与两率。

    落弱势率/落强势率分母=全部行（平淡与无档结局计入分母，与板块日基线口径
    一致）；空组率 None 不伪 0。"""
    n = len(rows)
    weak = sum(1 for r in rows if r.get("outcome") == "弱势")
    strong = sum(1 for r in rows if r.get("outcome") == "强势")
    plain = sum(1 for r in rows if r.get("outcome") == "平淡")
    return {"n": n, "weakN": weak, "strongN": strong, "plainN": plain,
            "noNodeN": n - weak - strong - plain,
            "weakRate": (round(weak / n, 4) if n else None),
            "strongRate": (round(strong / n, 4) if n else None)}


def aggregate_board_day_outcome(rows: list[dict],
                                post_match_only: bool = False) -> dict:
    """板块日结局聚合（纯函数）：双口径 × 承接结局态的 n/落弱势率/落强势率 +
    逐日同向统计。

    rows 键：date/stateMaster/stateLegacy/outcome（outcome_group 组名）/
    snapshotProxy。state None 的行不计入该口径任何统计（excludedN 披露）。
    post_match_only=True 只聚合 snapshotProxy 为 False 的行（排除撮合前虚拟
    匹配口径日）。逐日同向只取当日「零承接」与「有承接三态合并」都非空的日子：
    零承接落弱势率更高计同向、更低计反向、相等计可评但不计同反。
    """
    if post_match_only:
        used = [r for r in rows if r.get("snapshotProxy") is False]
    else:
        used = list(rows)
    out: dict[str, Any] = {"boardDays": len(used)}
    for caliber, key in (("master", "stateMaster"), ("legacy", "stateLegacy")):
        states: dict[str, list[dict]] = {}
        zero_rows: list[dict] = []
        any_rows: list[dict] = []
        per_day: dict[str, dict[str, list[dict]]] = {}
        excluded = 0
        for r in used:
            st = r.get(key)
            if st is None:
                excluded += 1
                continue
            states.setdefault(st, []).append(r)
            if st == "零承接":
                zero_rows.append(r)
                per_day.setdefault(str(r.get("date")), {}).setdefault(
                    "zero", []).append(r)
            elif st in _OUTCOME_ANY_STATES:
                any_rows.append(r)
                per_day.setdefault(str(r.get("date")), {}).setdefault(
                    "any", []).append(r)
        same = opposite = evaluable = 0
        days: list[dict] = []
        for d in sorted(per_day):
            z = per_day[d].get("zero") or []
            a = per_day[d].get("any") or []
            if not z or not a:
                continue
            evaluable += 1
            zr = _outcome_cell(z)["weakRate"]
            ar = _outcome_cell(a)["weakRate"]
            if zr is not None and ar is not None and zr > ar:
                same += 1
                verdict = "同向"
            elif zr is not None and ar is not None and zr < ar:
                opposite += 1
                verdict = "反向"
            else:
                verdict = "持平"
            days.append({"date": d, "zeroN": len(z), "zeroWeakRate": zr,
                         "anyN": len(a), "anyWeakRate": ar, "verdict": verdict})
        out[caliber] = {
            "states": {st: _outcome_cell(states.get(st) or [])
                       for st in _BOARD_DAY_STATE_ORDER},
            "anySeal": _outcome_cell(any_rows),
            "zeroBoardDays": len(zero_rows),
            "excludedN": excluded,
            "daily": {"sameDays": same, "oppositeDays": opposite,
                      "evaluableDays": evaluable, "days": days}}
    return out


def e1_gate(agg: dict, caliber: str = "master") -> dict:
    """E1 板块日两档门（纯函数）：读板块日结局聚合的指定口径列——零承接 vs
    有承接（三态合并）落弱势率差 ≥ GATE_MIN_DELTA_PP、逐日同向占比 ≥
    GATE_SAME_DIRECTION_RATIO、零承接板块日 ≥ GATE_MIN_N_ZERO_BOARD_DAY；
    率缺（任一组空）不过门，读数原样带出。"""
    m = (agg or {}).get(caliber) or {}
    zero = (m.get("states") or {}).get("零承接") or {}
    anys = m.get("anySeal") or {}
    daily = m.get("daily") or {}
    zr, ar = zero.get("weakRate"), anys.get("weakRate")
    raw_gap = None if (zr is None or ar is None) else (zr - ar) * 100
    ev = daily.get("evaluableDays") or 0
    same = daily.get("sameDays") or 0
    zero_days = m.get("zeroBoardDays") or 0
    passed = (raw_gap is not None and raw_gap >= GATE_MIN_DELTA_PP - 1e-9
              and ev > 0 and same / ev >= GATE_SAME_DIRECTION_RATIO - 1e-9
              and zero_days >= GATE_MIN_N_ZERO_BOARD_DAY)
    return {"passed": passed, "zeroWeakRate": zr, "anyWeakRate": ar,
            "zeroN": zero.get("n"), "anyN": anys.get("n"),
            "gapPp": None if raw_gap is None else round(raw_gap, 1),
            "sameDays": same, "oppositeDays": daily.get("oppositeDays"),
            "evaluableDays": ev, "zeroBoardDays": zero_days}


# ── ④ M5（M4 + 龙一续板上调）：纯函数 ───────────────────────────────────────

def m5_level(m4: Any, demoted: Any, leader_sealed: Any) -> dict:
    """M5 = M4 + 龙一续板上调（纯函数）：档位 4 且昨日龙一今日竞价涨停可考为真
    且未被跟风降档 → 档位 5（可解除个股封顶）。

    龙一不可考（None）、未涨停或被跟风降档不触发；m4 None → level None。
    leader_upgrade 仅在上调实际改变档位时为真。承接态不进本判定：L5 的前提是
    个股竞价涨停，个股在板块成员内时板块竞价涨停家数必然 ≥1，零承接封顶轴
    在全成员口径下无行可作用。"""
    level = m4 if isinstance(m4, int) and not isinstance(m4, bool) else None
    if level is None:
        return {"level": None, "leader_upgrade": False}
    leader_upgrade = bool(level == 4 and leader_sealed is True and not demoted)
    return {"level": 5 if leader_upgrade else level,
            "leader_upgrade": leader_upgrade}


def axis_gate(test_rows: list[dict], ctrl_rows: list[dict], direction: int,
              min_delta_pp: float, min_n: int) -> dict:
    """轴门（纯函数）：test/ctrl 行含 outcome（True/False/None）与 date。

    封板率分母=组内结局可评行（outcome True/False）；outcome None 不伪 0，
    不计入分母，全组不可评则率 None。差值 pp=test 率−ctrl 率。逐日同向只在
    当日两组都非空且双方可评的日子计：direction 方向上 test 更高（+1）或更低
    （−1）计同向，相反计反向，相等计可评但不计同反。passed=方向×差值
    ≥ min_delta_pp 且 同向占比 ≥ GATE_SAME_DIRECTION_RATIO 且 两组可评数
    ≥ min_n；无可评日或率缺不过门。direction 仅 ±1。
    """
    if direction not in (1, -1):
        raise ValueError("direction 须为 +1/-1")

    def _known(rs: list[dict]) -> list[dict]:
        return [r for r in rs if r.get("outcome") is True
                or r.get("outcome") is False]

    def _rate(rs: list[dict]):
        k = _known(rs)
        if not k:
            return None
        return sum(1 for r in k if r["outcome"] is True) / len(k)

    test_rate, ctrl_rate = _rate(test_rows), _rate(ctrl_rows)
    raw_gap = (None if test_rate is None or ctrl_rate is None
               else (test_rate - ctrl_rate) * 100)
    dates = sorted({str(r.get("date")) for r in list(test_rows) + list(ctrl_rows)
                    if r.get("date") is not None})
    same = opposite = evaluable = 0
    days: list[dict] = []
    for d in dates:
        t = [r for r in test_rows if str(r.get("date")) == d]
        c = [r for r in ctrl_rows if str(r.get("date")) == d]
        if not t or not c:
            continue
        tr, cr = _rate(t), _rate(c)
        if tr is None or cr is None:
            continue
        evaluable += 1
        diff = tr - cr
        if diff * direction > 1e-12:
            same += 1
            verdict = "同向"
        elif diff * direction < -1e-12:
            opposite += 1
            verdict = "反向"
        else:
            verdict = "持平"
        days.append({"date": d, "testN": len(_known(t)), "testRate": tr,
                     "ctrlN": len(_known(c)), "ctrlRate": cr,
                     "verdict": verdict})
    tk, ck = len(_known(test_rows)), len(_known(ctrl_rows))
    passed = (raw_gap is not None
              and direction * raw_gap >= min_delta_pp - 1e-9
              and evaluable > 0
              and same / evaluable >= GATE_SAME_DIRECTION_RATIO - 1e-9
              and tk >= min_n and ck >= min_n)
    return {"passed": passed, "direction": direction,
            "testN": len(test_rows), "ctrlN": len(ctrl_rows),
            "testKnownN": tk, "ctrlKnownN": ck,
            "testRate": test_rate, "ctrlRate": ctrl_rate,
            "gapPp": None if raw_gap is None else round(raw_gap, 1),
            "sameDays": same, "oppositeDays": opposite,
            "evaluableDays": evaluable, "days": days,
            "minDeltaPp": min_delta_pp, "minN": min_n}


def scale_gate(cells_m5: dict, brier_m4: Any, brier_m5: Any) -> dict:
    """S 刻度门（纯函数）：M5 三档封板率带（L5 ≥ SCALE_L5_MIN_PP、L4 在
    SCALE_L4_BAND_PP 内、LOW < SCALE_LOW_MAX_PP，百分点）且 Brier(M5) ≤
    Brier(M4)；率缺（空档 n=0）或 Brier 缺不过门，读数原样带出。
    brier_* 为 loo_brier 形（{"brier","n","looDay"}）或数值。"""
    def _rate(key: str):
        return ((cells_m5 or {}).get(key) or {}).get("rate")

    def _brier(v: Any):
        if isinstance(v, dict):
            return v.get("brier")
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    l5, l4, low = _rate("L5"), _rate("L4"), _rate("LOW")
    b4, b5 = _brier(brier_m4), _brier(brier_m5)
    checks = {"L5geMin": l5 is not None and l5 >= SCALE_L5_MIN_PP,
              "L4inBand": (l4 is not None
                           and SCALE_L4_BAND_PP[0] <= l4 <= SCALE_L4_BAND_PP[1]),
              "LOWltMax": low is not None and low < SCALE_LOW_MAX_PP,
              "brierNotWorse": (b4 is not None and b5 is not None and b5 <= b4)}
    return {"passed": all(checks.values()), "checks": checks,
            "L5": l5, "L4": l4, "LOW": low, "brierM4": b4, "brierM5": b5}


# ── 原料装配（只读） ─────────────────────────────────────────────────────────

def _master_members(db: Any, date: str) -> dict[str, list[str]]:
    """date 快照的 归一实体名 → 成员代码集（多实体同名字段合并）。"""
    from backend.services.theme.sector_master.resolver import snapshot_for
    snap = snapshot_for(date, db, allow_lazy=False) or {}
    entities = {}
    from backend.services.theme.sector_master.resolver import registry
    for sid, e in ((registry(db).get("entities") or {}).items()):
        entities[sid] = e
    out: dict[str, list[str]] = {}
    for sid, row in sorted((snap.get("sectors") or {}).items()):
        name = _norm((entities.get(sid) or {}).get("name"))
        if not name:
            continue
        bucket = out.setdefault(name, [])
        for c in row.get("codes") or []:
            code = _c6(c)
            if code and code not in set(bucket):
                bucket.append(code)
    return out


def _daban_groups(db: Any, up_to: str) -> dict[str, dict[str, set]]:
    """韭研打标分组日档（经 sources 适配层，不直读镜像）：{date: {组名: codes}}。"""
    from backend.services.theme.sector_master import sources
    rows = list(sources.load_daban_groups(db, days=0, up_to=up_to))
    return {str(r.get("date")): {name: set(codes)
                                 for name, codes in (r.get("groups") or {}).items()}
            for r in rows}


def _sealed_sets(db: Any, dates: list[str]) -> dict[str, set]:
    """当日全市场封板集合 = 该日打标分组全部组员并集（窗口外当日也在内）。"""
    groups = _daban_groups(db, max(dates) if dates else "")
    out: dict[str, set] = {}
    for day in dates:
        bucket: set = set()
        for codes in groups.get(day, {}).values():
            bucket |= set(codes)
        out[day] = bucket
    return out


# ── 三条证据链 ────────────────────────────────────────────────────────────────

def _master_inputs(inputs: dict[str, Any], members: dict[str, list[str]],
                   extra_boards: tuple[str, ...] = ()) -> dict[str, Any]:
    """同原料只换成员源：浅拷贝 inputs，仅替换 members_by_board/base_by_board，
    其余键（prev_rows/matched_rows/snap_rows/b_idx/canon/boards/base_codes/
    count_hist/meta）与 legacy 侧共享同一对象，差异只能来自成员口径。
    extra_boards 供行集外板块（龙头档板块名）补成员位。"""
    members_master: dict[str, list[str]] = {}
    for b in sorted(set(inputs["boards"]) | {b for b in extra_boards if b}):
        key = _norm(b)
        members_master[str(b)] = list(members.get(key) or [])
    base_by_board_master: dict[str, set] = {}
    base_codes = set(inputs["base_codes"])
    for b, codes in members_master.items():
        base_by_board_master[b] = base_codes & set(codes)
    inputs_master = dict(inputs)
    inputs_master["members_by_board"] = members_master
    inputs_master["base_by_board"] = base_by_board_master
    return inputs_master


def _evidence_auction(db: Any, date: str, members: dict[str, list[str]]) -> dict:
    """竞价链：同原料只换 members_by_board/base_by_board，逐板块对照读数与节点。"""
    from backend.operations.auction_sector_nodes import (
        auction_board_readings,
        load_auction_board_inputs,
    )
    inputs = load_auction_board_inputs(db, date)
    inputs_master = _master_inputs(inputs, members)
    rows = []
    for b in sorted(inputs["boards"]):
        legacy = auction_board_readings(inputs, b, prom_none_when_no_members=True)
        master = auction_board_readings(inputs_master, b, prom_none_when_no_members=True)
        if legacy is None or master is None:
            continue
        rows.append(diff_auction_reads(legacy, master))
    return {"date": date, "rows": rows, "aggregate": aggregate_auction(rows),
            "meta": inputs["meta"]}


def _evidence_follow(db: Any, date: str, members: dict[str, list[str]]) -> dict:
    """跟风轴：试盘池同板跟风，legacy 池=打标归属，master 池=快照多归属。"""
    from backend.analysis.hotlist.auction_leader_ammo import (
        price_limit_pct,
        sector_follow_count,
    )
    from backend.operations.auction_trial_derive import load_trial_rows
    from backend.services.jev.jiuyan_board import board_attribution, membership_boards

    trial_rows, _tstate = load_trial_rows(db, date)
    if not trial_rows:
        return {"date": date, "rows": [], "aggregate": aggregate_follow([]),
                "reason": "trial_rows_missing"}
    attr = board_attribution(db, dict(trial_rows), date=date)
    open_pcts: dict[str, float | None] = {}

    def _limit_half(c: str) -> float | None:
        lp = price_limit_pct(c)
        return lp / 2 if lp is not None else None

    boards_of: dict[str, list[str]] = {}
    master_boards_of: dict[str, list[str]] = {}
    for c in trial_rows:
        c6 = _c6(c)
        raw = trial_rows.get(c) or {}
        open_pcts[c6] = (None if raw.get("pct0925") is None
                         else float(raw.get("pct0925")))
        boards_of[c6] = [b for b in membership_boards(attr.get(c6, {})) if b]
        names = []
        for b, codes in members.items():
            if c6 in set(codes):
                names.append(b)
        master_boards_of[c6] = names
    rows = []
    for d in db["hotlist_jev_auction_leader_labels"].find(
            {"docKind": "leader", "tradingDate": date}, {"code": 1}):
        c6 = _c6(d.get("code"))
        if c6 not in open_pcts:
            continue
        legacy = sector_follow_count(c6, boards_of, open_pcts, _limit_half)
        master = sector_follow_count(c6, master_boards_of, open_pcts, _limit_half)
        rows.append({"code": c6, "legacyN": legacy.get("follow_n"),
                     "masterN": master.get("follow_n"),
                     "legacyState": legacy.get("state"),
                     "masterState": master.get("state"),
                     "flip": classify_follow_flip(legacy.get("follow_n"),
                                                  master.get("follow_n"))})
    return {"date": date, "rows": rows, "aggregate": aggregate_follow(rows)}


def _evidence_sealed(db: Any, date: str, members: dict[str, list[str]],
                     sealed: dict[str, set]) -> dict:
    """收盘链封板家数：legacy 侧按近 10 档打标池重建并与档内值校验后出对照。"""
    rows_doc = db["hotlist_jev_sector_nodes"].find_one({"tradingDate": date}) or {}
    if not rows_doc.get("rows"):
        return {"date": date, "rows": [], "validation": None,
                "aggregate": aggregate_sealed([])}
    prev_dates = sorted(d for d in sealed if d < date)[-2:]
    prev2_date = prev_dates[0] if len(prev_dates) >= 2 else None
    prev_date = prev_dates[-1] if prev_dates else None
    groups = _daban_groups(db, date)
    dates_sorted = sorted(groups)[-10:]    # 近 10 档池窗口（重建校验用）
    pool: dict[str, set] = {}
    for day in dates_sorted:
        for name, codes in groups[day].items():
            pool.setdefault(_norm(name), set()).update(codes)
    sealed_today = sealed.get(date) or set()
    sealed_prev = sealed.get(prev_date) or set() if prev_date else set()
    sealed_prev2 = sealed.get(prev2_date) or set() if prev2_date else set()
    rows = []
    match_n = total = 0
    for r in rows_doc.get("rows") or []:
        b = str(r.get("board") or "").strip()
        if not b:
            continue
        key = _norm(b)
        legacy_count = r.get("count")
        legacy_prev = r.get("prevCount")
        rebuilt = len(pool.get(key, set()) & sealed_today)
        total += 1
        if legacy_count == rebuilt:
            match_n += 1
        m_codes = set(members.get(key) or [])
        rows.append({
            "board": b,
            "legacyCount": legacy_count, "legacyPrevCount": legacy_prev,
            "rebuiltLegacyCount": rebuilt,
            "masterCount": (len(m_codes & sealed_today) if m_codes else None),
            "masterPrevCount": (len(m_codes & sealed_prev) if m_codes and prev_date else None),
            "memberN": len(m_codes),
        })
    validation = {"rows": total, "countMatch": match_n,
                  "rate": round(match_n / total, 4) if total else None}
    return {"date": date, "rows": rows, "validation": validation,
            "aggregate": aggregate_sealed(rows)}


# ── 龙头档封板率/炸板率分桶（零承接 / 龙一续板两读数） ──────────────────────

# 桶名沿用证据笔记 §5 基线口径；固定顺序供报告表渲染
_LEADER_BUCKET_ORDER = (
    "昨日有封板·今日板块竞价 0 涨停",
    "部分承接",
    "昨日板块龙一今日竞价涨停",
    "龙一未涨停",
    "龙一竞价状态不可考·承接足",
    "昨日无封板",
    "昨日封板家数不可考",
    "成员行情覆盖不足",
    "无节点行",
)


def _leader_bucket(row: dict | None) -> str:
    """单龙头-日按板块节点读数分桶（纯函数，桶名=证据笔记 §5 表）。

    优先级：龙一续板（只需龙一竞价涨幅可考）＞零承接＞部分承接＞龙一未涨停；
    零承接判 0 要求成员行情覆盖 ≥0.9（0 不可证伪时不入率桶）；原料缺按原因
    单列，不静默省略。n0aRaw=原始竞价涨停家数（不施冰点安全门）。
    """
    if row is None:
        return "无节点行"
    n1 = row.get("n1")
    if n1 is None:
        return "昨日封板家数不可考"
    if n1 == 0:
        return "昨日无封板"
    if row.get("leaderSealed") is True:
        return "昨日板块龙一今日竞价涨停"
    member_n = row.get("memberN") or 0
    known_n = row.get("knownN") or 0
    n0a_raw = row.get("n0aRaw")
    if not member_n or known_n == 0 or n0a_raw is None:
        return "成员行情覆盖不足"
    if known_n / member_n < 0.9:
        return "成员行情覆盖不足"
    if n0a_raw == 0:
        return "昨日有封板·今日板块竞价 0 涨停"
    if n0a_raw < n1:
        return "部分承接"
    if row.get("leaderSealed") is False:
        return "龙一未涨停"
    return "龙一竞价状态不可考·承接足"


def _bucket_cell(rows: list[dict]) -> dict:
    """单桶结局读数（纯函数）：n/封板数/封板率/炸板数/炸板率。

    封板率分母=该桶全部行；炸板率分母=炸板结局可考行（当日 daban 日档或
    zb_items 缺时该行炸板不可考，不计入分母）；两率缺行时为 None 不伪 0。"""
    n = len(rows)
    sealed = sum(1 for r in rows if r.get("outcome") is True)
    broke_known = [r for r in rows if r.get("broke") is not None]
    broke_n = sum(1 for r in broke_known if r.get("broke"))
    return {"n": n, "sealedN": sealed,
            "sealedRate": (round(sealed / n, 4) if n else None),
            "brokeKnownN": len(broke_known), "brokeN": broke_n,
            "brokeRate": (round(broke_n / len(broke_known), 4)
                          if broke_known else None)}


def _aggregate_leader_buckets(rows: list[dict]) -> dict:
    """逐桶 master/legacy 双口径结局读数（纯函数）：master 列按 master 读数
    归桶、legacy 列按 legacy 读数归桶，结局为同一份结算数据。"""
    out: dict[str, dict] = {}
    for bucket in _LEADER_BUCKET_ORDER:
        m_rows = [r for r in rows if r["masterBucket"] == bucket]
        l_rows = [r for r in rows if r["legacyBucket"] == bucket]
        out[bucket] = {"master": _bucket_cell(m_rows), "legacy": _bucket_cell(l_rows)}
    return out


# cont 分桶与 m4=4 续板拆分的桶名（固定顺序供报告表渲染）
_CONT_BUCKET_ORDER = ("零承接", "部分承接", "承接足", "昨日无封板", "不可考")
_CONT_BUCKET_OF = {"zero": "零承接", "partial": "部分承接", "full": "承接足",
                   "none_prev": "昨日无封板", "unknown": "不可考"}
_LEADER4_LABELS = ("龙一续板·带个股封顶", "龙一续板·无个股封顶",
                   "龙一未涨停或不可考·带个股封顶", "龙一未涨停或不可考·无个股封顶")


def _cont_cells(rows: list[dict], key: str) -> dict:
    """竞价承接 cont 分桶结局读数（纯函数）：零承接=当日板块竞价 0 涨停且成员
    行情覆盖 ≥0.9；部分承接=竞价涨停家数低于昨日封板家数；承接足=不低于昨日；
    昨日无封板（none_prev）与不可考（覆盖不足/原料缺）单列，未知 cont 值并入
    不可考。封板率分母=桶内全部行；炸板率分母=炸板结局可考行。"""
    out: dict[str, dict] = {}
    for bucket in _CONT_BUCKET_ORDER:
        out[bucket] = _bucket_cell(
            [r for r in rows if _CONT_BUCKET_OF.get(r.get(key), "不可考") == bucket])
    return out


def _leader4_cells(rows: list[dict], sealed_key: str, caps_key: str) -> dict:
    """m4==4 内龙一续板 × 个股封顶拆分结局读数（纯函数）：续板=龙一竞价涨停
    可考为真（leaderSealed True）；未涨停或不可考=leaderSealed 非 True；
    带个股封顶=M4 caps 非空（个股封顶原因集）。"""
    groups: dict[str, list[dict]] = {label: [] for label in _LEADER4_LABELS}
    for r in rows:
        if r.get("m4") != 4:
            continue
        sealed = r.get(sealed_key) is True
        capped = bool(r.get(caps_key))
        label = ("龙一续板·" if sealed else "龙一未涨停或不可考·") + \
                ("带个股封顶" if capped else "无个股封顶")
        groups[label].append(r)
    return {label: _bucket_cell(groups[label]) for label in _LEADER4_LABELS}


def _three_band_cells_by(rows: list[dict], level_of) -> dict:
    """三档格（纯函数）：档位经 dg.three_band 映射（5→L5 / 4→L4 / 1–3→LOW /
    None 不计入），格读数用 dg.cell（n/封板数/封板率%，空格 n=0、rate None）。"""
    from backend.operations.diagnose_auction_anchor_reestimate import cell, three_band
    by: dict[str, list[dict]] = {}
    for r in rows:
        lv = three_band(level_of(r))
        if lv is None:
            continue
        by.setdefault(lv, []).append(r)
    return {k: cell(by.get(k) or []) for k in ("L5", "L4", "LOW")}


# 竞价可买三型（固定顺序供报告表渲染）：True=撮合价未到涨停价，竞价阶段可买；
# False=一字（撮合价已在涨停价，竞价阶段买不进）；None=开盘位不可考
_BUYABLE_KINDS = (("可买", True), ("一字", False), ("开盘位不可考", None))
# 可买行的过程形态桶：首帧（9:15 起第一帧）是否在涨停价 × 回落幅度
_BUYABLE_FADE_BUCKETS = ("首帧涨停·回落<1pp", "首帧涨停·回落1~3pp", "首帧涨停·回落≥3pp",
                         "首帧未涨停", "首帧缺席")


def _buyable_fade_bucket(r: dict) -> str:
    """可买行的过程形态桶：首帧涨幅缺席 → 首帧缺席；首帧不在涨停价 → 首帧未涨停；
    首帧在涨停价按回落幅度（首帧涨幅−撮合涨幅，pp）分 <1 / 1~3 / ≥3。"""
    pp = r.get("fadePp")
    if not isinstance(pp, (int, float)) or isinstance(pp, bool):
        return "首帧缺席"
    if r.get("firstAtLimit") is not True:
        return "首帧未涨停"
    return ("首帧涨停·回落<1pp" if pp < 1
            else ("首帧涨停·回落1~3pp" if pp < 3 else "首帧涨停·回落≥3pp"))


def buyable_split_cells(rows: list[dict]) -> dict:
    """竞价可买拆分（纯函数）：个股撮合价是否在涨停价 × 现行档位三档的封板率。

    rows 键：buyable（True/False/None，见 _BUYABLE_KINDS）、band（L5/L4/LOW）、
    outcome；格读数用 dg.cell，空格 n=0、rate None。"""
    from backend.operations.diagnose_auction_anchor_reestimate import cell
    out: dict[str, dict] = {}
    for name, val in _BUYABLE_KINDS:
        sub = [r for r in rows if r.get("buyable") is val]
        out[name] = {b: cell([r for r in sub if r.get("band") == b])
                     for b in ("L5", "L4", "LOW")}
    return out


def buyable_high_cells(rows: list[dict], sealed_key: str) -> dict:
    """可买高位区拆分（纯函数）：rows=高位区龙头行，只取 buyable 为真的行，
    按现行档位 × 龙一竞价续板、按过程形态（首帧是否在涨停价 × 回落幅度）分桶
    出封板率。rows 键：buyable/m4/sealed_key/firstAtLimit/fadePp/outcome。"""
    from backend.operations.diagnose_auction_anchor_reestimate import cell
    buy = [r for r in rows if r.get("buyable") is True]

    def _sealed(r: dict) -> bool:
        return r.get(sealed_key) is True

    by_level = {
        "L5": [r for r in buy if r.get("m4") == 5],
        "L4·龙一续板": [r for r in buy if r.get("m4") == 4 and _sealed(r)],
        "L4·龙一未涨停或不可考": [r for r in buy if r.get("m4") == 4 and not _sealed(r)]}
    by_fade: dict[str, list[dict]] = {}
    for r in buy:
        by_fade.setdefault(_buyable_fade_bucket(r), []).append(r)
    return {"byLevel": {k: cell(v) for k, v in by_level.items()},
            "byFade": {k: cell(by_fade.get(k) or []) for k in _BUYABLE_FADE_BUCKETS}}


# ── ⑦ 竞价可买人群候选轴 ─────────────────────────────────────────────────────

# ⑦ 候选轴定义（vA12）：test=假设封板率更强的一侧；任一原料不可考的行两侧都
# 不入；阈值常量一律 import 自 auction_leader_ammo。
BUYABLE_AXES = (
    {"code": "X1", "name": "龙一竞价续板", "material": "行级既有键（master 列）",
     "test": "leaderSealedMaster=True", "ctrl": "leaderSealedMaster=False"},
    {"code": "X2", "name": "首帧涨停·回落<1pp",
     "material": "行级既有键；1pp 档沿用 _BUYABLE_FADE_BUCKETS；首帧缺席不入",
     "test": "firstAtLimit=True 且 fadePp<1",
     "ctrl": "firstAtLimit=True 且 fadePp≥1，或 firstAtLimit=False（首帧未涨停）"},
    {"code": "X3", "name": "X1∪X2 合并", "material": "派生轴（X1/X2 取或）",
     "test": "X1 test 或 X2 test", "ctrl": "X1、X2 均可考且均为对照"},
    {"code": "X4", "name": "板块承接足", "material": "行级既有键；none_prev/zero/unknown 不入",
     "test": "contMaster='full'", "ctrl": "contMaster='partial'"},
    {"code": "X5", "name": "同板跟风占池比",
     "material": "试盘冻结行重建（与 M4 同源：sector_follow_count）",
     "test": "followState='counted' 且 followRatio≥SECTOR_FOLLOW_RATIO_TH",
     "ctrl": "counted 且 <SECTOR_FOLLOW_RATIO_TH"},
    {"code": "X6", "name": "承接不薄",
     "material": "试盘冻结行重建（与 M4 同源：absorb_metrics）",
     "test": "absorbThin=False", "ctrl": "absorbThin=True"},
    {"code": "X7", "name": "成交消耗率低",
     "material": "试盘冻结行重建（与 M4 同源：absorb_metrics）",
     "test": "consumePct<ABSORB_CONSUME_THIN_PCT", "ctrl": "≥ABSORB_CONSUME_THIN_PCT"},
    {"code": "X8", "name": "剩余封单占流通足",
     "material": "试盘冻结行重建（与 M4 同源：absorb_metrics）",
     "test": "residualFloatPct≥ABSORB_RESIDUAL_THIN_FLOAT_PCT",
     "ctrl": "<ABSORB_RESIDUAL_THIN_FLOAT_PCT"},
    {"code": "X9", "name": "队列稳定",
     "material": "试盘冻结行重建（与 M4 同源：absorb_metrics）",
     "test": "breakRiskLevel='low'", "ctrl": "'mid' 或 'high'"},
    {"code": "X10", "name": "板内排位前四分位", "material": "已结算档 structFacts",
     "test": "rankTopQ=True", "ctrl": "rankTopQ=False"},
    {"code": "X11", "name": "连板高度",
     "material": "前一交易日 kpl_daban_pool 涨停池日档 items 的 state 读数："
                 "首板→1 / k连板→k / N天M板→不可考 / 不在场→0；日档缺→不可考",
     "test": "连板数≥2", "ctrl": "连板数≤1"},
)

_STATE_CONSEC_RE = re.compile(r"(\d+)连板")


def lianban_of_state(state: Any) -> int | None:
    """涨停池 items 行 state → 连板数（纯函数）：首板→1；k连板→k；N天M板=窗内
    总板数、末段连板数不可考→None；其余形态/缺席→None。不回溯重算。"""
    if not isinstance(state, str):
        return None
    s = state.strip()
    if s == "首板":
        return 1
    m = _STATE_CONSEC_RE.fullmatch(s)
    return int(m.group(1)) if m else None


def _prev_lianban_states(db: Any, dates: list[str]) -> dict[str, dict]:
    """打标日 → 前一交易日涨停池日档连板读数（只读）：{"prevDate", "available",
    "lianban": {code6: 连板数|None}}。前一交易日取涨停池日档日期全集的最近前日；
    无前日或该日档无 items → available=False（该打标日全行连板不可考）。"""
    from backend.operations.diagnose_auction_anchor_reestimate import (
        COLLECTION_DABAN_POOL,
    )
    pool_dates = sorted({str(d["_id"]) for d in db[COLLECTION_DABAN_POOL].find({}, {"_id": 1})
                         if d.get("_id")})
    prev_cache: dict[str, dict] = {}
    out: dict[str, dict] = {}
    for date in dates:
        prevs = [d for d in pool_dates if d < date]
        if not prevs:
            out[date] = {"prevDate": None, "available": False, "lianban": {}}
            continue
        prev = prevs[-1]
        if prev not in prev_cache:
            doc = db[COLLECTION_DABAN_POOL].find_one({"_id": prev}) or {}
            items = doc.get("items")
            if not isinstance(items, list):
                prev_cache[prev] = {"prevDate": prev, "available": False, "lianban": {}}
            else:
                lianban: dict[str, int | None] = {}
                for it in items:
                    code6 = str((it or {}).get("stock_id") or "")[-6:]
                    if code6:
                        lianban[code6] = lianban_of_state((it or {}).get("state"))
                prev_cache[prev] = {"prevDate": prev, "available": True,
                                    "lianban": lianban}
        out[date] = prev_cache[prev]
    return out


def buyable_axis_value(row: dict, code: str) -> bool | None:
    """单行候选轴取值（纯函数）：True=test 侧 / False=对照侧 / None=原料不可考
    （两侧都不入）。数值原料布尔与非数一律不可考，不补 0。"""
    from backend.analysis.hotlist.auction_leader_ammo import (
        ABSORB_CONSUME_THIN_PCT,
        ABSORB_RESIDUAL_THIN_FLOAT_PCT,
        SECTOR_FOLLOW_RATIO_TH,
    )

    def _num(v: Any) -> float | None:
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    if code == "X1":
        v = row.get("leaderSealedMaster")
        return True if v is True else (False if v is False else None)
    if code == "X2":
        at = row.get("firstAtLimit")
        if at is False:
            return False
        fp = _num(row.get("fadePp"))
        if at is True and fp is not None:
            return fp < 1
        return None
    if code == "X3":
        x1 = buyable_axis_value(row, "X1")
        x2 = buyable_axis_value(row, "X2")
        if x1 is True or x2 is True:
            return True
        return False if (x1 is False and x2 is False) else None
    if code == "X4":
        v = row.get("contMaster")
        return True if v == "full" else (False if v == "partial" else None)
    if code == "X5":
        if row.get("followState") != "counted":
            return None
        v = _num(row.get("followRatio"))
        return None if v is None else v >= SECTOR_FOLLOW_RATIO_TH
    if code == "X6":
        v = row.get("absorbThin")
        return True if v is False else (False if v is True else None)
    if code == "X7":
        v = _num(row.get("consumePct"))
        return None if v is None else v < ABSORB_CONSUME_THIN_PCT
    if code == "X8":
        v = _num(row.get("residualFloatPct"))
        return None if v is None else v >= ABSORB_RESIDUAL_THIN_FLOAT_PCT
    if code == "X9":
        v = row.get("breakRiskLevel")
        if v == "low":
            return True
        return False if v in ("mid", "high") else None
    if code == "X10":
        v = row.get("rankTopQ")
        return True if v is True else (False if v is False else None)
    if code == "X11":
        v = row.get("prevLianban")
        if isinstance(v, int) and not isinstance(v, bool):
            return v >= 2
        return None
    raise ValueError(f"未知候选轴 {code}")


def buyable_axis_groups(rows: list[dict]) -> dict[str, dict]:
    """候选轴分组（纯函数）：每轴出 test 行集 / 对照行集 / 不可考行数。"""
    out: dict[str, dict] = {}
    for ax in BUYABLE_AXES:
        code = ax["code"]
        test: list[dict] = []
        ctrl: list[dict] = []
        unknown = 0
        for r in rows:
            v = buyable_axis_value(r, code)
            if v is True:
                test.append(r)
            elif v is False:
                ctrl.append(r)
            else:
                unknown += 1
        out[code] = {"test": test, "ctrl": ctrl, "unknown": unknown}
    return out


def buyable_cross_cells(rows: list[dict]) -> dict:
    """X1×X2 交叉表（纯函数）：四格 n/封板数/封板率 + 重叠度；任一侧不可考的行
    不入格（overlap.unknownN 披露）。"""
    from backend.operations.diagnose_auction_anchor_reestimate import cell
    cells: dict[str, list[dict]] = {"bothTest": [], "x1TestX2Ctrl": [],
                                    "x1CtrlX2Test": [], "bothCtrl": []}
    unknown = 0
    for r in rows:
        x1 = buyable_axis_value(r, "X1")
        x2 = buyable_axis_value(r, "X2")
        if x1 is None or x2 is None:
            unknown += 1
            continue
        key = ("bothTest" if x1 and x2
               else "x1TestX2Ctrl" if x1
               else "x1CtrlX2Test" if x2 else "bothCtrl")
        cells[key].append(r)
    out: dict[str, Any] = {k: cell(v) for k, v in cells.items()}
    x1_test = cells["bothTest"] + cells["x1TestX2Ctrl"]
    x2_test = cells["bothTest"] + cells["x1CtrlX2Test"]
    both = len(cells["bothTest"])
    out["overlap"] = {
        "x1TestN": len(x1_test),
        "x2TestInX1Test": (round(both / len(x1_test), 4) if x1_test else None),
        "x2TestN": len(x2_test),
        "x1TestInX2Test": (round(both / len(x2_test), 4) if x2_test else None),
        "unknownN": unknown}
    return out


# 封板率 Wilson 95% 区间的双侧正态分位
WILSON_Z_95 = 1.959964


def wilson_interval(sealed: Any, n: Any, z: float = WILSON_Z_95) -> tuple | None:
    """封板率 Wilson 95% 区间（纯函数，百分点）：两态格读数 sealed/n；n 或
    sealed 非正整数（含空格 n=0）→ None，不伪区间。返回 (下限, 上限)。"""
    def _count(v: Any) -> int | None:
        return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None

    ns, ks = _count(n), _count(sealed)
    if not ns or ks is None or ks > ns:
        return None
    p = ks / ns
    denom = 1 + z * z / ns
    center = (p + z * z / (2 * ns)) / denom
    half = z * math.sqrt(p * (1 - p) / ns + z * z / (4 * ns * ns)) / denom
    lo = max(0.0, center - half) * 100
    hi = min(1.0, center + half) * 100
    return (round(lo, 1), round(hi, 1))


def buyable_select_candidate(passed_codes: list[str], brier_full: dict,
                             test_n: dict) -> list[str]:
    """多候选选定排序（纯函数）：留一日 Brier（P 全量口径）最低 → test 行数多
    → 代号靠前；Brier 缺失排在最后。"""
    def _key(code: str):
        b = brier_full.get(code)
        b_ok = isinstance(b, (int, float)) and not isinstance(b, bool)
        return (b if b_ok else math.inf, -(test_n.get(code) or 0), code)

    return sorted(passed_codes, key=_key)


def buyable_scale_gate(cells: dict, band_evaluable_n: dict,
                       brier_current: Any, brier_candidate: Any) -> dict:
    """可买人群 S 门（纯函数）：scale_gate 四项（L5/L4/LOW 带与 Brier 不劣于现行）
    且三档各格结局可评 n ≥ GATE_MIN_N_AXIS；任一项不过即 FAIL。"""
    g = scale_gate(cells, brier_current, brier_candidate)
    ns = {b: int((band_evaluable_n or {}).get(b) or 0) for b in ("L5", "L4", "LOW")}
    n_ok = all(v >= GATE_MIN_N_AXIS for v in ns.values())
    g["bandEvaluableN"] = ns
    g["checks"]["bandNEvaluable"] = n_ok
    g["passed"] = bool(g["passed"]) and n_ok
    return g


def buyable_scale_candidates(rows: list[dict], axis_passed: dict) -> dict:
    """可买人群刻度候选（纯函数）：每候选轴在 P 上把其 test 行（M4=4）升 L5、
    其余行档位不变，出三档格、各格结局可评数与留一日 Brier；基线=现行 M4 三档
    （可买人群现行无 L5）。只有轴门通过的候选作 S 门判定，其余只披露
    （axisGatePassed=False、gate=None）。另出「仅可判档行」（现行 M4 非空）的
    留一日 Brier 稳健性读数（judgeOnly）与候选 L5/L4 格的 Wilson 95% 区间
    （披露，不进门）；档位不可判行不在任何三档格，但按缺级回落留一日基础率
    计入 P 全量 Brier。"""
    from backend.operations import diagnose_auction_anchor_reestimate as dg

    def _evaluable_by_band(level_fn) -> dict[str, int]:
        by: dict[str, list[dict]] = {}
        for r in rows:
            b = dg.three_band(level_fn(r))
            if b is not None:
                by.setdefault(b, []).append(r)
        return {b: sum(1 for r in (by.get(b) or [])
                       if r.get("outcome") is True or r.get("outcome") is False)
                for b in ("L5", "L4", "LOW")}

    rows_judge = [r for r in rows if r.get("m4") is not None]
    cells_m4 = _three_band_cells_by(rows, lambda r: r.get("m4"))
    brier_m4 = dg.loo_brier(rows, lambda r: r.get("m4"))
    brier_m4_judge = dg.loo_brier(rows_judge, lambda r: r.get("m4"))
    out: dict[str, Any] = {"baseline": {"cells": cells_m4, "brier": brier_m4,
                                        "brierJudgeOnly": brier_m4_judge}}
    for ax in BUYABLE_AXES:
        code = ax["code"]

        def level_fn(r: dict, _code: str = code):
            if r.get("m4") == 4 and buyable_axis_value(r, _code) is True:
                return 5
            return r.get("m4")

        cells = _three_band_cells_by(rows, level_fn)
        brier = dg.loo_brier(rows, level_fn)
        entry: dict[str, Any] = {
            "axisGatePassed": bool(axis_passed.get(code)),
            "cells": cells,
            "bandEvaluableN": _evaluable_by_band(level_fn),
            "brier": brier,
            "brierJudgeOnly": dg.loo_brier(rows_judge, level_fn),
            "wilson": {b: wilson_interval((cells.get(b) or {}).get("sealed"),
                                          (cells.get(b) or {}).get("n"))
                       for b in ("L5", "L4")}}
        if entry["axisGatePassed"]:
            entry["gate"] = buyable_scale_gate(cells, entry["bandEvaluableN"],
                                               brier_m4, brier)
        else:
            entry["gate"] = None
        out[code] = entry
    return out


# ── ⑧ 历史扩样验证 ────────────────────────────────────────────────────────────

# V1 预留不反向的 test 组结局可评行下限：低于该值或任一组无可评行 → 未能验证
V1_MIN_TEST_EVALUABLE = 5


def expansion_level(*, code: str, auction_pct: Any, limit_pct: Any,
                    first_pct: Any, trial_row: Any, follow_n: Any) -> dict:
    """扩展档四格与档位重算（纯函数，与现行判档同一组函数）：
    high=撮合涨幅≥限制一半（任一不可得→None）；faded=首帧涨幅−撮合涨幅
    ≥STRUCT_FADE_PP（首帧缺席按未回落；撮合涨幅缺席→None）；开盘位=
    open_at_limit(code, 行.p0925, 撮合涨幅)（行缺席→三级档按涨幅判）；承接/封单
    读数=absorb_metrics(行)；首帧涨停=is_limit_up_pct(首帧涨幅, code)。
    档位=reanchor_level（现行 M4：未到涨停价开盘/承接薄/封单不稳封顶 + 同板跟风
    降档；在池与昨日活跃不可考 → 低位区（high 非 True）档位不可判）。
    level=None 即档位不可判。"""
    from backend.analysis.hotlist.auction_leader_ammo import (
        STRUCT_FADE_PP,
        absorb_metrics,
        open_at_limit,
        reanchor_level,
    )

    def _num(v: Any) -> float | None:
        return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    mp, fp, lp = _num(auction_pct), _num(first_pct), _num(limit_pct)
    high = (mp >= lp / 2) if (mp is not None and lp is not None) else None
    fade_pp = (fp - mp) if (fp is not None and mp is not None) else None
    if mp is None:
        faded = None
    elif fp is None:
        faded = False   # 首帧缺席按未回落读
    else:
        faded = fade_pp >= STRUCT_FADE_PP
    row = trial_row if isinstance(trial_row, dict) else None
    oal, src = open_at_limit(code, (row or {}).get("p0925"), mp)
    am = absorb_metrics(row)
    first_at_limit = is_limit_up_pct(fp, code) if fp is not None else None
    level = reanchor_level(high=high, faded=faded, in_pool=None, t1_active=None,
                           open_at_limit=oal, absorb_thin=am["absorb_thin"],
                           sector_follow_n=follow_n,
                           break_risk=am["break_risk_level"])["level"]
    return {"high": high, "faded": faded, "fadePp": fade_pp,
            "firstAtLimit": first_at_limit, "openAtLimit": oal,
            "openAtLimitSrc": src, "absorbThin": am["absorb_thin"],
            "consumePct": am["consume_pct"],
            "residualFloatPct": am["residual_float_pct"],
            "queueRebuildX": am["queue_rebuild_x"],
            "breakRiskLevel": am["break_risk_level"], "level": level}


def expansion_rows(db: Any, exclude_keys: set) -> dict:
    """⑧ 扩样只读装配（零 jev 零写库零外呼）：全部题集版本的已结算 ok live 龙头档
    中，不在 H（键=日期×代码）的档，按现行判档纯函数重算四格与档位；行形状与
    ⑦ 可买行一致（另带 questionSetVersion / openAtLimit / trialMissing）。
    首帧涨幅=试盘冻结行 pct0915；主数据快照缺的日期不出 X1/X4 读数（不可考）；
    X10 取档内 structFacts.rankTopQ（早期档无此键→不可考）。
    撮合涨幅或限制不可得的档按日期×题集版本计数披露（不入任何格）。"""
    from backend.analysis.hotlist.auction_leader_ammo import (
        _finite_num,
        price_limit_pct,
        sector_follow_count,
    )
    from backend.operations import diagnose_auction_anchor_reestimate as dg
    from backend.operations.auction_sector_nodes import (
        auction_board_readings,
        load_auction_board_inputs,
    )
    from backend.services.jev import jiuyan_board

    candidates = [d for d in db["hotlist_jev_auction_leader_labels"].find(
        {"docKind": "leader", "status": "ok", "sampleOrigin": "live",
         "outcomeSealedToday": {"$ne": None}},
        {"tradingDate": 1, "code": 1, "board": 1, "questionSetVersion": 1,
         "auctionPct": 1, "outcomeSealedToday": 1, "structFacts.rankTopQ": 1})
        if _c6(d.get("code"))
        and (str(d.get("tradingDate") or ""), _c6(d.get("code"))) not in exclude_keys]
    exp_dates = sorted({str(d.get("tradingDate") or "") for d in candidates})
    trial_days = dg.load_trial_days(db, exp_dates)
    frozen = dg.load_frozen_dates(db)
    boards_by_date, board_errors = dg.load_boards(
        db, dg.prev_frozen_map(frozen, exp_dates), trial_days,
        jiuyan_board.board_attribution)
    prev_lb = _prev_lianban_states(db, exp_dates)
    members_by_date = {d: _master_members(db, d) for d in exp_dates}
    inputs_cache: dict[str, tuple] = {}
    readings_cache: dict[tuple, Any] = {}

    def _master_readings(date: str, board: Any) -> Any:
        if not board or not members_by_date.get(date):
            return None
        pair = inputs_cache.get(date)
        if pair is None:
            inputs = load_auction_board_inputs(db, date)
            inputs_master = _master_inputs(inputs, members_by_date[date])
            pair = (inputs_master, inputs["canon"])
            inputs_cache[date] = pair
        inputs_master, canon = pair
        key = (date, canon(board))
        if key not in readings_cache:
            readings_cache[key] = auction_board_readings(
                inputs_master, canon(board), prom_none_when_no_members=True)
        return readings_cache[key]

    def _limit_half(c: str) -> float | None:
        p = price_limit_pct(c)
        return p / 2 if p else None

    rows: list[dict] = []
    unjudgeable: dict[str, int] = {}
    for d in candidates:
        date = str(d.get("tradingDate") or "")
        code = _c6(d.get("code"))
        row = (trial_days.get(date) or {}).get(code)
        auction_pct = _finite_num(d.get("auctionPct"))
        limit_pct = price_limit_pct(code)
        first_pct = _finite_num((row or {}).get("pct0915")) if row else None
        fc = sector_follow_count(code, boards_by_date.get(date) or {},
                                 dg.open_pcts_of(trial_days.get(date) or {}),
                                 _limit_half)
        lv = expansion_level(code=code, auction_pct=auction_pct,
                             limit_pct=limit_pct, first_pct=first_pct,
                             trial_row=row, follow_n=fc["follow_n"])
        master = _master_readings(date, d.get("board"))
        lb = prev_lb.get(date) or {}
        version = str(d.get("questionSetVersion") or "")
        if auction_pct is None or limit_pct is None:
            key = f"{date}|{version}"
            unjudgeable[key] = unjudgeable.get(key, 0) + 1
        rows.append({
            "date": date, "code": code, "questionSetVersion": version,
            "outcome": d.get("outcomeSealedToday"), "m4": lv["level"],
            "openAtLimit": lv["openAtLimit"],
            "leaderSealedMaster": (master or {}).get("leaderSealed"),
            "contMaster": (master or {}).get("cont"),
            "firstAtLimit": lv["firstAtLimit"], "fadePp": lv["fadePp"],
            "followState": fc["state"], "followRatio": fc["follow_ratio"],
            "absorbThin": lv["absorbThin"], "consumePct": lv["consumePct"],
            "residualFloatPct": lv["residualFloatPct"],
            "breakRiskLevel": lv["breakRiskLevel"],
            "rankTopQ": ((d.get("structFacts") or {}).get("rankTopQ")
                         if isinstance(d.get("structFacts"), dict) else None),
            "prevLianban": (None if not lb.get("available")
                            else (lb.get("lianban") or {}).get(code, 0)),
            "prevLbAvailable": bool(lb.get("available")),
            "trialMissing": row is None})
    return {"rows": rows, "candidateN": len(candidates),
            "boardAttributionErrors": board_errors,
            "masterUnavailableDates": [d for d in exp_dates
                                       if not members_by_date.get(d)],
            "unjudgeableByDateVersion": unjudgeable,
            "trialMissingN": sum(1 for r in rows if r.get("trialMissing"))}


def _expansion_v1(selected: str, he_rows: list[dict]) -> dict:
    """V1 预留不反向（纯函数）：H_E 上选定候选 test 组封板率 ≥ 对照组封板率。
    test 结局可评行 < V1_MIN_TEST_EVALUABLE 或任一组无可评行 → 未能验证
    （不计通过不计失败，如实标注），格读数原样带出。"""
    from backend.operations.diagnose_auction_anchor_reestimate import cell
    test_rows = [r for r in he_rows if buyable_axis_value(r, selected) is True]
    ctrl_rows = [r for r in he_rows if buyable_axis_value(r, selected) is False]
    test = cell(test_rows)
    ctrl = cell(ctrl_rows)
    tk = sum(1 for r in test_rows
             if r.get("outcome") is True or r.get("outcome") is False)
    ck = sum(1 for r in ctrl_rows
             if r.get("outcome") is True or r.get("outcome") is False)
    out: dict[str, Any] = {"selected": selected, "test": test, "ctrl": ctrl,
                           "testEvaluable": tk, "ctrlEvaluable": ck,
                           "minTestEvaluable": V1_MIN_TEST_EVALUABLE,
                           "reason": None}
    if tk < V1_MIN_TEST_EVALUABLE or ck == 0:
        out["status"] = "unverifiable"
        out["reason"] = (f"test 可评 {tk} < {V1_MIN_TEST_EVALUABLE}"
                         if tk < V1_MIN_TEST_EVALUABLE
                         else "对照组无结局可评行")
    elif test["rate"] is None or ctrl["rate"] is None:
        out["status"] = "unverifiable"
        out["reason"] = "封板率不可评"
    else:
        out["status"] = "pass" if test["rate"] >= ctrl["rate"] else "reverse"
    return out


def expansion_verify(selected: str | None, h_rows: list[dict],
                     he_rows: list[dict], p_rows: list[dict],
                     cur_cells: dict | None,
                     cur_band_evaluable_n: dict | None) -> dict:
    """⑧ 验证标准评门（纯函数）：
    V1 预留不反向=_expansion_v1；V2 合并轴门=H∪H_E 上选定候选 axis_gate
    （direction=+1，阈值同 ⑦）；V3 合并刻度门=L5/L4 取「P 的可判档行 ∪ H_E」
    （H_E 的 test 行升 L5，与 ⑦ 同一升档规则）、LOW 格沿用现窗，scale_gate 四项
    与三档各格结局可评 n 门按合并后评，留一日 Brier 按仅可判档行同一人群重算
    （候选 vs 现行）。结论映射：V2、V3 全过且 V1 不反向（未能验证不算反向）→
    「选定候选经扩样验证」（V1 未能验证须显著标注）；V1 反向或 V2/V3 任一不过 →
    「选定候选仅现窗通过、扩样未过」；无选定候选 → 扩样未验证。"""
    from backend.operations import diagnose_auction_anchor_reestimate as dg
    if not selected:
        return {"selected": None, "v1": None, "v2": None, "v3": None,
                "conclusion": "无选定候选（现窗无轴门与刻度门同时通过的候选），扩样未验证",
                "conclusionKind": "no_candidate"}
    v1 = _expansion_v1(selected, he_rows)
    hh = h_rows + he_rows
    v2 = axis_gate([r for r in hh if buyable_axis_value(r, selected) is True],
                   [r for r in hh if buyable_axis_value(r, selected) is False],
                   1, GATE_MIN_DELTA_PP, GATE_MIN_N_AXIS)
    merged = [r for r in p_rows if r.get("m4") is not None] + he_rows

    def level_fn(r: dict):
        if r.get("m4") == 4 and buyable_axis_value(r, selected) is True:
            return 5
        return r.get("m4")

    cells_m = _three_band_cells_by(merged, level_fn)
    empty = {"n": 0, "sealed": 0, "rate": None}
    cells = {"L5": cells_m.get("L5") or empty, "L4": cells_m.get("L4") or empty,
             "LOW": (cur_cells or {}).get("LOW") or empty}
    by_band: dict[str, int] = {}
    for r in merged:
        b = dg.three_band(level_fn(r))
        if b is None or not (r.get("outcome") is True or r.get("outcome") is False):
            continue
        by_band[b] = by_band.get(b, 0) + 1
    band_n = {"L5": by_band.get("L5", 0), "L4": by_band.get("L4", 0),
              "LOW": by_band.get("LOW", 0)}
    brier_cur = dg.loo_brier(merged, lambda r: r.get("m4"))
    brier_cand = dg.loo_brier(merged, level_fn)
    v3 = buyable_scale_gate(cells, band_n, brier_cur, brier_cand)
    v3["brierRows"] = len(merged)
    if v1["status"] == "reverse" or not v2["passed"] or not v3["passed"]:
        conclusion = "选定候选仅现窗通过、扩样未过"
        kind = "not_extended"
    elif v1["status"] == "unverifiable":
        conclusion = ("选定候选经扩样验证（V1 未能验证：H_E 可评样本不足，"
                      "不计反向，须显著标注）")
        kind = "verified_v1_pending"
    else:
        conclusion = "选定候选经扩样验证"
        kind = "verified"
    return {"selected": selected, "v1": v1, "v2": v2, "v3": v3,
            "conclusion": conclusion, "conclusionKind": kind}


def leader_expansion(db: Any, h_rows: list[dict], p_rows: list[dict],
                     selected: str | None, cur_cells: dict | None,
                     cur_band_evaluable_n: dict | None) -> dict:
    """⑧ 扩样装配与验证（只读）：H_E=全部题集版本已结算档（不在 H）中开盘位
    可买且重算档位=4 的行；C* 为 ⑦ 选定候选。出 V1/V2/V3 与结论、逐日表、
    按题集版本分布与其余候选轴分桶披露（披露不评门）。结构化失败不抛，
    ⑦ 侧结果不受影响。"""
    try:
        exp = expansion_rows(db, {(r["date"], r.get("code")) for r in h_rows})
        he = [r for r in exp["rows"]
              if r.get("openAtLimit") is False and r.get("m4") == 4]
        from backend.operations.diagnose_auction_anchor_reestimate import cell
        verify = expansion_verify(selected, h_rows, he, p_rows,
                                  cur_cells, cur_band_evaluable_n)
        by_date: dict[str, list] = {}
        for r in he:
            by_date.setdefault(r["date"], []).append(r)
        daily = []
        for date in sorted(by_date):
            day = by_date[date]
            t = ([r for r in day if buyable_axis_value(r, selected) is True]
                 if selected else [])
            c = ([r for r in day if buyable_axis_value(r, selected) is False]
                 if selected else [])
            daily.append({"date": date, "rows": len(day),
                          "evaluableN": sum(1 for r in day if r.get("outcome") is True
                                            or r.get("outcome") is False),
                          "selTest": cell(t), "selCtrl": cell(c)})
        by_version: dict[str, dict] = {}
        for r in he:
            e = by_version.setdefault(r.get("questionSetVersion") or "?",
                                      {"rows": 0, "evaluableN": 0})
            e["rows"] += 1
            if r.get("outcome") is True or r.get("outcome") is False:
                e["evaluableN"] += 1
        cand_by_version: dict[str, int] = {}
        for r in exp["rows"]:
            v = r.get("questionSetVersion") or "?"
            cand_by_version[v] = cand_by_version.get(v, 0) + 1
        # 可买低位分两类：现窗行（已在 P 内分型，低位判档见 ⑦）与扩样行
        # （在池/昨日活跃未落库，低位档位无法重算）
        p_keys = {(r.get("date"), r.get("code")) for r in p_rows}
        open_kinds = {"yizi": 0, "openUnknown": 0, "lowInWindow": 0, "lowUnknown": 0}
        for r in exp["rows"]:
            if r.get("openAtLimit") is True:
                open_kinds["yizi"] += 1
            elif r.get("openAtLimit") is None:
                open_kinds["openUnknown"] += 1
            elif r.get("m4") is None:
                kind = ("lowInWindow" if (r.get("date"), r.get("code")) in p_keys
                        else "lowUnknown")
                open_kinds[kind] += 1
        groups = buyable_axis_groups(he)
        axis_disclosure = {ax["code"]: {
            "name": ax["name"],
            "test": cell(groups[ax["code"]]["test"]),
            "ctrl": cell(groups[ax["code"]]["ctrl"]),
            "unknownN": groups[ax["code"]]["unknown"]} for ax in BUYABLE_AXES}
        return {"selected": selected, "v1": verify["v1"], "v2": verify["v2"],
                "v3": verify["v3"], "conclusion": verify["conclusion"],
                "conclusionKind": verify["conclusionKind"],
                "sample": {"candidateN": exp["candidateN"],
                           "heRows": len(he),
                           "heEvaluable": sum(1 for r in he if r.get("outcome") is True
                                              or r.get("outcome") is False),
                           "trialMissingN": exp["trialMissingN"],
                           "heTrialMissing": sum(1 for r in he if r.get("trialMissing")),
                           "unjudgeableN": sum(exp["unjudgeableByDateVersion"].values()),
                           "unjudgeableByDateVersion": exp["unjudgeableByDateVersion"],
                           "openKinds": open_kinds,
                           "candidateNByVersion": cand_by_version},
                "byDate": daily, "byVersion": by_version,
                "axisDisclosure": axis_disclosure,
                "masterUnavailableDates": exp["masterUnavailableDates"],
                "boardAttributionErrors": exp["boardAttributionErrors"]}
    except Exception as exc:  # noqa: BLE001 — 扩样失败结构化披露，不阻断 ⑦ 结果
        return {"reason": f"扩样装配失败 {type(exc).__name__}: {exc}"}


def _evidence_leader(db: Any, dates: list[str],
                     board_day: dict | None = None) -> dict:
    """龙头档封板率/炸板率分桶（§11 第二条证据）：已结算龙头档 × vA11 高位区
    （M4 L4+L5）× 板块节点读数分桶，master 成员口径与 legacy 粗桶口径并列。
    行级带 M4 档位与双口径板块节点读数（cont/leaderSealed/n1/n0aRaw/memberN/
    knownN）及 M5（M4 + 龙一续板上调）。分桶外另出
    cont 分桶、m4=4 龙一续板×个股封顶、M4/M5 三档格、留一日 Brier 与门旗
    （E1 读板块日结局聚合 master 列；A1/A2/S 以 master 列判定，legacy 列并列
    披露不判定）。封板结局=hotlist_jev_auction_leader_labels 的结算字段；炸板=
    kpl_daban_pool zb_items（经 diagnose 只读 helper）；样本装配（M4 特征）
    沿用其只读装配链，零 jev 零写库零外呼。"""
    from backend.operations import diagnose_auction_anchor_reestimate as dg
    from backend.operations.auction_sector_nodes import (
        auction_board_readings,
        load_auction_board_inputs,
    )
    from backend.services.jev import jiuyan_board
    out: dict[str, Any] = {"dates": [], "rows": [], "aggregate": {}}
    try:
        docs = dg.load_label_docs(db, "vA10")
    except Exception as exc:  # noqa: BLE001 — 结构化失败不抛
        out["reason"] = f"龙头档读失败 {type(exc).__name__}: {exc}"
        return out
    if not docs:
        out["reason"] = "无已结算龙头档（outcomeSealedToday 全缺）"
        return out
    window = set(dates)
    label_dates = sorted({str(d.get("tradingDate") or "") for d in docs})
    used = [d for d in label_dates if d in window]
    skipped = [d for d in label_dates if d not in window]
    if skipped:
        out["datesOutsideWindow"] = skipped
    trial_days = dg.load_trial_days(db, used)
    frozen = dg.load_frozen_dates(db)
    prev_map = dg.prev_frozen_map(frozen, used)
    broke_sets = dg.load_broke_sets(db, used)
    boards_by_date, board_errors = dg.load_boards(db, prev_map, trial_days,
                                                  jiuyan_board.board_attribution)
    if board_errors:
        out["boardAttributionErrors"] = board_errors
    broke_missing = [d for d in used if broke_sets.get(d) is None]
    if broke_missing:
        out["brokeUnknownDates"] = broke_missing
    feats = dg.build_features(docs, trial_days, boards_by_date, broke_sets)
    hi = [f for f in feats if f["m4"] in (4, 5) and f["date"] in window]
    out["sample"] = {"settledDocs": len(feats), "highZoneDocs": len(hi)}
    by_date: dict[str, list] = {}
    for f in hi:
        by_date.setdefault(f["date"], []).append(f)
    rows: list[dict] = []
    inputs_cache: dict[str, tuple] = {}
    for date in sorted(by_date):
        pair = inputs_cache.get(date)
        if pair is None:
            members = _master_members(db, date)
            inputs = load_auction_board_inputs(db, date)
            inputs_master = _master_inputs(inputs, members)
            pair = (inputs, inputs_master, inputs["canon"])
            inputs_cache[date] = pair
        inputs, inputs_master, canon = pair
        for f in by_date[date]:
            b = canon(f.get("board"))
            legacy = auction_board_readings(inputs, b, prom_none_when_no_members=True)
            master = auction_board_readings(inputs_master, b, prom_none_when_no_members=True)
            rows.append({
                "date": date, "code": f.get("code"), "board": f.get("board"),
                "outcome": f.get("outcome"), "broke": f.get("broke"),
                "m4": f.get("m4"), "m4_caps": f.get("m4_caps"),
                "m4_demoted": f.get("m4_demoted"),
                "contMaster": (master or {}).get("cont"),
                "leaderSealedMaster": (master or {}).get("leaderSealed"),
                "n1Master": (master or {}).get("n1"),
                "n0aRawMaster": (master or {}).get("n0aRaw"),
                "memberNMaster": (master or {}).get("memberN"),
                "knownNMaster": (master or {}).get("knownN"),
                "contLegacy": (legacy or {}).get("cont"),
                "leaderSealedLegacy": (legacy or {}).get("leaderSealed"),
                "n1Legacy": (legacy or {}).get("n1"),
                "n0aRawLegacy": (legacy or {}).get("n0aRaw"),
                "memberNLegacy": (legacy or {}).get("memberN"),
                "knownNLegacy": (legacy or {}).get("knownN"),
                "m5Master": m5_level(f.get("m4"), f.get("m4_demoted"),
                                     (master or {}).get("leaderSealed")),
                "m5Legacy": m5_level(f.get("m4"), f.get("m4_demoted"),
                                     (legacy or {}).get("leaderSealed")),
                "legacyBucket": _leader_bucket(legacy),
                "masterBucket": _leader_bucket(master)})
    out["rows"] = rows
    out["dates"] = sorted(by_date)
    out["aggregate"] = _aggregate_leader_buckets(rows)
    out["contCells"] = {"master": _cont_cells(rows, "contMaster"),
                        "legacy": _cont_cells(rows, "contLegacy")}
    out["leader4Cells"] = {
        "master": _leader4_cells(rows, "leaderSealedMaster", "m4_caps"),
        "legacy": _leader4_cells(rows, "leaderSealedLegacy", "m4_caps")}
    # 低位区行（档位 1–3）：上调轴只改档位 4，低位档两模型同批行；三档格与
    # 留一日 Brier 以全结算样本评，高位区单独披露
    low_rows = [{"date": f["date"], "outcome": f.get("outcome"), "m4": f.get("m4"),
                 "m5Master": {"level": f.get("m4")},
                 "m5Legacy": {"level": f.get("m4")}}
                for f in feats if f["m4"] in (1, 2, 3) and f["date"] in window]
    full_rows = rows + low_rows
    out["sample"]["lowZoneDocs"] = len(low_rows)
    # 竞价可买拆分：个股撮合价未到涨停价=可买；已在涨停价=一字（竞价阶段买不进）
    oal_by: dict[tuple, Any] = {}
    facts_by: dict[tuple, dict] = {}
    for f, d in zip(feats, docs):
        key = (f["date"], f["code"])
        oal_by[key] = f.get("open_at_limit")
        facts_by[key] = (d.get("structFacts") if isinstance(d.get("structFacts"), dict)
                         else {})
    for r in rows:
        oal = oal_by.get((r["date"], r["code"]))
        r["buyable"] = None if oal is None else oal is False
        facts = facts_by.get((r["date"], r["code"])) or {}
        fp, mp = facts.get("firstPct"), facts.get("matchPct")
        fp_ok = isinstance(fp, (int, float)) and not isinstance(fp, bool)
        r["fadePp"] = (fp - mp) if (fp_ok and isinstance(mp, (int, float))
                                    and not isinstance(mp, bool)) else None
        r["firstAtLimit"] = (is_limit_up_pct(fp, r["code"])
                             if fp_ok and r.get("code") else None)
    out["buyableSplit"] = buyable_split_cells([
        {"outcome": f.get("outcome"), "band": dg.three_band(f.get("m4")),
         "buyable": (None if f.get("open_at_limit") is None
                     else f.get("open_at_limit") is False)}
        for f in feats if f["date"] in window])
    out["buyableHigh"] = buyable_high_cells(rows, "leaderSealedMaster")
    out["threeBand"] = {
        "master": {"M4": _three_band_cells_by(full_rows, lambda r: r.get("m4")),
                   "M5": _three_band_cells_by(
                       full_rows, lambda r: (r.get("m5Master") or {}).get("level"))},
        "legacy": {"M4": _three_band_cells_by(full_rows, lambda r: r.get("m4")),
                   "M5": _three_band_cells_by(
                       full_rows, lambda r: (r.get("m5Legacy") or {}).get("level"))}}
    out["brierHighZone"] = {
        "master": {"M4": dg.loo_brier(rows, lambda r: r.get("m4")),
                   "M5": dg.loo_brier(rows, lambda r: (r.get("m5Master") or {}).get("level"))},
        "legacy": {"M4": dg.loo_brier(rows, lambda r: r.get("m4")),
                   "M5": dg.loo_brier(rows, lambda r: (r.get("m5Legacy") or {}).get("level"))}}
    brier_m4 = dg.loo_brier(full_rows, lambda r: r.get("m4"))
    out["brier"] = {
        "master": {"M4": brier_m4,
                   "M5": dg.loo_brier(full_rows, lambda r: (r.get("m5Master") or {}).get("level"))},
        "legacy": {"M4": brier_m4,
                   "M5": dg.loo_brier(full_rows, lambda r: (r.get("m5Legacy") or {}).get("level"))}}
    gates: dict[str, Any] = {}
    bd = board_day or {}
    e1_master = e1_gate(bd.get("aggregate") or {}, "master")
    gates["E1"] = {"passed": e1_master["passed"], "master": e1_master,
                   "judgeSource": "boardDay.aggregate.master",
                   "disclosure": {
                       "masterPostMatch": e1_gate(bd.get("aggregatePostMatch") or {}, "master"),
                       "legacy": e1_gate(bd.get("aggregate") or {}, "legacy"),
                       "legacyPostMatch": e1_gate(bd.get("aggregatePostMatch") or {}, "legacy")}}
    if bd.get("reason"):
        gates["E1"]["reason"] = bd["reason"]
    a1_master = axis_gate([r for r in rows if r.get("contMaster") == "zero"],
                          [r for r in rows if r.get("contMaster") == "partial"],
                          -1, GATE_MIN_DELTA_PP, GATE_MIN_N_AXIS)
    a1_legacy = axis_gate([r for r in rows if r.get("contLegacy") == "zero"],
                          [r for r in rows if r.get("contLegacy") == "partial"],
                          -1, GATE_MIN_DELTA_PP, GATE_MIN_N_AXIS)
    gates["A1"] = {"passed": a1_master["passed"],
                   "master": a1_master, "legacy": a1_legacy,
                   "zeroAtL5": {
                       "master": sum(1 for r in rows if r.get("m4") == 5
                                     and r.get("contMaster") == "zero"),
                       "legacy": sum(1 for r in rows if r.get("m4") == 5
                                     and r.get("contLegacy") == "zero")}}
    a2_master = axis_gate(
        [r for r in rows if r.get("m4") == 4 and r.get("leaderSealedMaster") is True],
        [r for r in rows if r.get("m4") == 4 and r.get("leaderSealedMaster") is not True],
        1, GATE_MIN_DELTA_PP, GATE_MIN_N_AXIS)
    a2_legacy = axis_gate(
        [r for r in rows if r.get("m4") == 4 and r.get("leaderSealedLegacy") is True],
        [r for r in rows if r.get("m4") == 4 and r.get("leaderSealedLegacy") is not True],
        1, GATE_MIN_DELTA_PP, GATE_MIN_N_AXIS)
    gates["A2"] = {"passed": a2_master["passed"],
                   "master": a2_master, "legacy": a2_legacy}
    s_master = scale_gate(out["threeBand"]["master"]["M5"],
                          out["brier"]["master"]["M4"],
                          out["brier"]["master"]["M5"])
    s_legacy = scale_gate(out["threeBand"]["legacy"]["M5"],
                          out["brier"]["legacy"]["M4"],
                          out["brier"]["legacy"]["M5"])
    gates["S"] = {"passed": s_master["passed"],
                  "master": s_master, "legacy": s_legacy}
    out["gates"] = gates
    # ⑦ 竞价可买人群候选轴：P=已结算可买行（open_at_limit=False，含低位区），
    # H=P 中 M4=4 行；轴门在 H 上评，刻度候选在 P 上评（H 的 test 行升 L5）。
    # 行级读数键（leaderSealedMaster/contMaster/首帧）只在高位区行装配，低位行
    # 不可考；X5–X9 取试盘冻结行重建读数（与 M4 判档同源），X10 取已结算档
    # structFacts。
    m4_unknown_by_date: dict[str, int] = {}
    for f in feats:
        if f.get("m4") is None:
            m4_unknown_by_date[f["date"]] = m4_unknown_by_date.get(f["date"], 0) + 1
    out["sample"]["m4Unknown"] = sum(m4_unknown_by_date.values())
    out["sample"]["m4UnknownByDate"] = m4_unknown_by_date
    prev_lb = _prev_lianban_states(db, used)
    rows_by_key = {(r["date"], r.get("code")): r for r in rows}
    p_rows: list[dict] = []
    for f in feats:
        if f["date"] not in window or f.get("open_at_limit") is not False:
            continue
        hi = rows_by_key.get((f["date"], f.get("code"))) or {}
        lb = prev_lb.get(f["date"]) or {}
        p_rows.append({
            "date": f["date"], "code": f.get("code"), "outcome": f.get("outcome"),
            "m4": f.get("m4"),
            "leaderSealedMaster": hi.get("leaderSealedMaster"),
            "contMaster": hi.get("contMaster"),
            "firstAtLimit": hi.get("firstAtLimit"),
            "fadePp": hi.get("fadePp"),
            "followState": f.get("follow_state"),
            "followRatio": f.get("follow_ratio"),
            "absorbThin": f.get("absorb_thin"),
            "consumePct": f.get("consume_pct"),
            "residualFloatPct": f.get("residual_float_pct"),
            "breakRiskLevel": f.get("break_risk_level"),
            "rankTopQ": (facts_by.get((f["date"], f.get("code")))
                         or {}).get("rankTopQ"),
            "prevLianban": (None if not lb.get("available")
                            else (lb.get("lianban") or {}).get(f.get("code"), 0)),
            "prevLbAvailable": bool(lb.get("available"))})
    h_rows = [r for r in p_rows if r.get("m4") == 4]
    groups = buyable_axis_groups(h_rows)
    axis_gates = {ax["code"]: axis_gate(groups[ax["code"]]["test"],
                                        groups[ax["code"]]["ctrl"], 1,
                                        GATE_MIN_DELTA_PP, GATE_MIN_N_AXIS)
                  for ax in BUYABLE_AXES}
    daily: list[dict] = []
    for date in sorted({r["date"] for r in h_rows}):
        day = [r for r in h_rows if r["date"] == date]
        entry = {"date": date, "hN": len(day),
                 "evaluableN": sum(1 for r in day if r.get("outcome") is True
                                   or r.get("outcome") is False),
                 "axes": {}}
        for ax in BUYABLE_AXES:
            code = ax["code"]
            t = [r for r in day if buyable_axis_value(r, code) is True]
            c = [r for r in day if buyable_axis_value(r, code) is False]
            entry["axes"][code] = {"test": dg.cell(t), "ctrl": dg.cell(c)}
        daily.append(entry)
    x11_kinds = {"absent": 0, "first": 0, "consecutive": 0, "nDayM": 0,
                 "archiveMissing": 0}
    for r in h_rows:
        v = r.get("prevLianban")
        if not r.get("prevLbAvailable"):
            x11_kinds["archiveMissing"] += 1
        elif v is None:
            x11_kinds["nDayM"] += 1
        elif v == 1:
            x11_kinds["first"] += 1
        elif v >= 2:
            x11_kinds["consecutive"] += 1
        else:
            x11_kinds["absent"] += 1
    scale = buyable_scale_candidates(p_rows,
                                     {c: g["passed"] for c, g in axis_gates.items()})
    unj_by_date: dict[str, int] = {}
    for r in p_rows:
        if r.get("m4") is None:
            unj_by_date[r["date"]] = unj_by_date.get(r["date"], 0) + 1
    scale["unjudgeableN"] = sum(unj_by_date.values())
    scale["unjudgeableByDate"] = unj_by_date
    overall_axes = buyable_select_candidate(
        [ax["code"] for ax in BUYABLE_AXES
         if ((scale.get(ax["code"]) or {}).get("gate") or {}).get("passed")],
        {c: ((scale.get(c) or {}).get("brier") or {}).get("brier")
         for c in (ax["code"] for ax in BUYABLE_AXES)},
        {c: ((axis_gates.get(c) or {}).get("testN") or 0)
         for c in (ax["code"] for ax in BUYABLE_AXES)})
    out["buyableAxes"] = {
        "axes": [dict(ax) for ax in BUYABLE_AXES],
        "sample": {
            "pRows": len(p_rows),
            "pEvaluable": sum(1 for r in p_rows if r.get("outcome") is True
                              or r.get("outcome") is False),
            "hRows": len(h_rows),
            "hEvaluable": sum(1 for r in h_rows if r.get("outcome") is True
                              or r.get("outcome") is False)},
        "axisCounts": {code: {"testN": len(g["test"]), "ctrlN": len(g["ctrl"]),
                              "unknownN": g["unknown"]}
                       for code, g in groups.items()},
        "axisGates": axis_gates,
        "cross": buyable_cross_cells(h_rows),
        "scale": scale,
        "daily": daily,
        "x11": {"kinds": x11_kinds,
                "missingDates": [d for d in used
                                 if not (prev_lb.get(d) or {}).get("available")]},
        "yizi": (out.get("buyableSplit") or {}).get("一字") or {},
        "overall": {"anyPassed": bool(overall_axes), "axes": overall_axes,
                    "selected": (overall_axes[0] if overall_axes else None)}}
    # ⑧ 历史扩样验证：H 与 P 直接传入（避免重复读库），选定候选=⑦ 选定刻度候选
    sel = out["buyableAxes"]["overall"]["selected"]
    sel_scale = (scale.get(sel) or {}) if sel else {}
    out["expansion"] = leader_expansion(db, h_rows, p_rows, sel,
                                        sel_scale.get("cells") or None,
                                        sel_scale.get("bandEvaluableN") or None)
    return out


# ── ⑥ 板块日结局表（竞价承接两档 × 当日收盘节点组） ─────────────────────────

def snapshot_is_proxy(ts: Any, gate_ms: Any) -> bool | None:
    """竞价快照是否为撮合前口径（纯函数）：ts 早于当日撮合门（09:25:00）为真；
    ts 缺席（当日无快照档）为 None——无快照不等于撮合后口径，不入仅撮合后
    口径聚合。"""
    if not isinstance(ts, (int, float)) or isinstance(ts, bool):
        return None
    return bool(ts < gate_ms)


def _evidence_board_day(db: Any, dates: list[str]) -> dict:
    """⑥ 板块日结局表：竞价承接（零承接/有承接）× 当日收盘节点组的板块-日
    结局对照，master 成员口径与 legacy 粗桶口径并列。

    行集=inputs["boards"] 中 inPrevDoc 为真且 n1 已知整数 ≥1 的板块（T-1 收盘
    节点档有行且昨日封板 ≥1）；结局=当日 hotlist_jev_sector_nodes 档
    （tradingDate==date）同名板块行的 node（板块名经 canon 归一）；
    snapshotProxy=当日竞价快照 ts 早于当日 09:25（撮合前虚拟匹配口径），
    快照缺档为 None。
    收盘节点档缺/读失败或原料装配失败的日期整日不入结局聚合并记结构化原因，
    不伪无档。"""
    from backend.operations.auction_sector_nodes import (
        _auction_day_gate_ms,
        auction_board_readings,
        load_auction_board_inputs,
    )
    out: dict[str, Any] = {"dates": [], "days": [], "rows": [],
                           "aggregate": {}, "aggregatePostMatch": {}}
    for date in dates:
        record: dict[str, Any] = {"date": date, "rows": 0, "reason": None,
                                  "snapshotProxy": None}
        try:
            inputs = load_auction_board_inputs(db, date)
            members = _master_members(db, date)
            inputs_master = _master_inputs(inputs, members)
        except Exception as exc:  # noqa: BLE001 — 单日原料失败结构化记录
            record["reason"] = f"原料装配失败 {type(exc).__name__}: {exc}"
            out["days"].append(record)
            continue
        try:
            doc = db["hotlist_jev_sector_nodes"].find_one({"tradingDate": date}) or {}
            close_rows = doc.get("rows")
        except Exception as exc:  # noqa: BLE001
            record["reason"] = f"收盘节点档读失败 {type(exc).__name__}: {exc}"
            out["days"].append(record)
            continue
        if not close_rows:
            record["reason"] = "收盘节点档缺（当日结局不可考，整日不入结局聚合）"
            out["days"].append(record)
            continue
        canon = inputs["canon"]
        close_node = {canon(r.get("board")): r.get("node")
                      for r in close_rows if r.get("board")}
        meta = inputs["meta"] or {}
        ts = meta.get("snapshotTs")
        proxy = snapshot_is_proxy(ts, _auction_day_gate_ms(date))
        record["snapshotProxy"] = proxy
        record["snapshotMissing"] = meta.get("snapshotMissing")
        record["matchedN"] = meta.get("matchedN")
        record["snapshotN"] = meta.get("snapshotN")
        for b in sorted(inputs["boards"]):
            legacy = auction_board_readings(inputs, b, prom_none_when_no_members=True)
            master = auction_board_readings(inputs_master, b, prom_none_when_no_members=True)
            if legacy is None or master is None:
                continue
            n1 = legacy.get("n1")
            if not legacy.get("inPrevDoc") or not (
                    isinstance(n1, int) and not isinstance(n1, bool) and n1 >= 1):
                continue
            node = close_node.get(canon(b))
            out["rows"].append({
                "date": date, "board": legacy.get("board"), "node": node,
                "outcome": outcome_group(node), "snapshotProxy": proxy,
                "stateMaster": board_day_state(master.get("cont"), master.get("promA")),
                "stateLegacy": board_day_state(legacy.get("cont"), legacy.get("promA")),
                "n1": n1,
                "contMaster": master.get("cont"), "contLegacy": legacy.get("cont"),
                "promAMaster": master.get("promA"), "promALegacy": legacy.get("promA"),
                "n0aRawMaster": master.get("n0aRaw"),
                "n0aRawLegacy": legacy.get("n0aRaw"),
                "memberNMaster": master.get("memberN"),
                "memberNLegacy": legacy.get("memberN"),
                "knownNMaster": master.get("knownN"),
                "knownNLegacy": legacy.get("knownN")})
            record["rows"] += 1
        out["days"].append(record)
        out["dates"].append(date)
    out["aggregate"] = aggregate_board_day_outcome(out["rows"])
    out["aggregatePostMatch"] = aggregate_board_day_outcome(
        out["rows"], post_match_only=True)
    return out


# ── 冲突板块候选成员口径诊断（不用于挑选主源） ────────────────────────────────

_CANDIDATE_BOARDS = ("大消费", "半导体", "机器人", "电池产业链", "医疗医药",
                     "AI应用", "端侧AI", "商业航天", "AI硬件")
_CANDIDATE_SOURCES = ("coarse", "mappingUnion", "kplTheme")
_CANDIDATE_SOURCE_LABELS = {"coarse": "粗桶", "mappingUnion": "映射并集",
                            "kplTheme": "KPL同名题材"}


def _candidate_member_sets(db: Any) -> dict[str, Any]:
    """典型冲突板块的三套候选成员集（来源适配层可得的最新态静态口径）：
    粗桶=board_index 一级单点归属；映射并集=sector_industry_mapping 行指向的
    产业节点成分并集；KPL 同名题材=theme_stock_mappings 成分。取不到的口径
    记缺失原因，不静默省略。"""
    from backend.operations.sector_industry_map import mapping_of
    from backend.services.jev import jiuyan_board
    from backend.services.theme.sector_master import sources
    errors: dict[str, str] = {}
    tree = sources.load_tree(db)
    errors.update({f"tree:{k}": v for k, v in (tree.get("errors") or {}).items()})
    kpl = sources.load_kpl_themes(db)
    errors.update({f"kpl:{k}": v for k, v in (kpl.get("errors") or {}).items()})
    coarse: dict[str, set] | None
    try:
        b_idx, _meta = jiuyan_board.board_index(db)
        coarse = {}
        for code, root in (b_idx or {}).items():
            coarse.setdefault(_norm(root), set()).add(str(code)[-6:])
    except Exception as exc:  # noqa: BLE001 — 结构化失败不抛
        coarse = None
        errors["coarse"] = f"{type(exc).__name__}: {exc}"
    boards: dict[str, dict[str, Any]] = {}
    for name in _CANDIDATE_BOARDS:
        key = _norm(name)
        cands: dict[str, Any] = {}
        if coarse is None:
            cands["coarse"] = {"codes": None, "reason": "board_index 读失败"}
        else:
            codes = coarse.get(key)
            cands["coarse"] = ({"codes": sorted(codes)} if codes
                               else {"codes": None, "reason": "粗桶无该名归属"})
        node_codes = [str(c) for c in ((mapping_of(db, name) or {}).get("codes") or [])]
        if not node_codes:
            cands["mappingUnion"] = {"codes": None, "reason": "映射表无该名行"}
        else:
            codes: set = set()
            missing_nodes: list[str] = []
            for nc in node_codes:
                node = (tree.get("nodes") or {}).get(nc)
                if node:
                    codes |= node["codes"]
                else:
                    missing_nodes.append(nc)
            cands["mappingUnion"] = (
                {"codes": sorted(codes)} if codes
                else {"codes": None,
                      "reason": "映射行产业成分空"
                                + (f"（节点缺档 {','.join(missing_nodes)}）" if missing_nodes else "")})
        tids = (kpl.get("byName") or {}).get(key) or []
        codes = set()
        for tid in tids:
            codes |= ((kpl.get("themes") or {}).get(tid) or {}).get("codes") or set()
        cands["kplTheme"] = ({"codes": sorted(codes)} if codes
                             else {"codes": None, "reason": "无同名 KPL 题材或成分空"})
        boards[name] = cands
    return {"boards": boards, "errors": errors}


def _candidate_cont(n1: int | None, n0a: int | None) -> str:
    """候选口径板块-日承接分类（纯函数）：零承接/部分承接/承接足，原料缺不可考。"""
    if n1 is None or n0a is None:
        return "不可考"
    if n1 == 0:
        return "昨日无封板"
    if n0a == 0:
        return "零承接"
    if n0a < n1:
        return "部分承接"
    return "承接足"


def _auction_up_codes(db: Any, date: str) -> set[str]:
    """当日集合竞价涨停码集（matched 池内权威 → 竞价快照回落，涨停判定
    单源 limit_rules；与前两条证据链同一原料优先级）。"""
    from backend.core.limit_rules import is_limit_up_pct
    from backend.operations.auction_market_snapshot import load_auction_snapshot
    from backend.operations.auction_sector_nodes import _auction_pct_of
    matched = ((db["kpl_auction_matched"].find_one({"_id": date}) or {}).get("rows")) or {}
    snap = (load_auction_snapshot(db, date) or {}).get("rows") or {}
    out: set[str] = set()
    for code in sorted(set(matched) | set(snap)):
        c = str(code)
        pct, _src = _auction_pct_of(c, matched, snap)
        if pct is not None and is_limit_up_pct(pct, c):
            out.add(c[-6:])
    return out


def _evidence_candidates(db: Any, dates: list[str],
                         sealed: dict[str, set]) -> dict:
    """冲突板块候选成员口径诊断（§11）：每板块 × 每候选口径逐板块-日算
    n1（候选 ∩ 昨日打标封板并集）、n0a（候选 ∩ 当日竞价涨停码集）与承接
    分类计数。候选成员集为最新态静态口径（与回填日快照同一限制），行情缺码
    只会低估 n0a；仅作诊断并列呈现，不用于挑选主源。"""
    sets = _candidate_member_sets(db)
    up_cache: dict[str, set] = {}
    boards_out: dict[str, dict[str, Any]] = {}
    for name in _CANDIDATE_BOARDS:
        per_source: dict[str, Any] = {}
        for src in _CANDIDATE_SOURCES:
            entry = ((sets.get("boards") or {}).get(name) or {}).get(src) or {}
            codes = entry.get("codes")
            if not codes:
                per_source[src] = {"reason": entry.get("reason") or "候选集不可得",
                                   "memberN": None, "boardDays": 0}
                continue
            cs = set(codes)
            hist: dict[str, int] = {"零承接": 0, "部分承接": 0, "承接足": 0,
                                    "昨日无封板": 0, "不可考": 0}
            n1_sum = n0a_sum = days = 0
            for date in dates:
                prevs = [d for d in dates if d < date]
                sealed_prev = sealed.get(prevs[-1]) if prevs else None
                n1 = len(cs & sealed_prev) if sealed_prev is not None else None
                up = up_cache.get(date)
                if up is None:
                    up = _auction_up_codes(db, date)
                    up_cache[date] = up
                n0a = len(cs & up)
                days += 1
                if n1 is not None:
                    n1_sum += n1
                n0a_sum += n0a
                hist[_candidate_cont(n1, n0a)] += 1
            per_source[src] = {"memberN": len(cs), "boardDays": days,
                               "n1Sum": n1_sum, "n0aSum": n0a_sum,
                               "contHist": hist}
        boards_out[name] = per_source
    return {"boards": boards_out, "errors": sets.get("errors") or {},
            "note": "候选口径仅作诊断并列呈现，不用于挑选主源"}


def reevidence(db: Any, dates: list[str] | None = None) -> dict:
    """证据重算主入口（只读）：三条链 × 逐日对照（须在 legacy 模式下运行）。"""
    from backend.services.theme.sector_master.mode import master_mode
    if master_mode():
        # master 模式下 legacy 侧与 master 侧成员装配同源，两侧无差异可比对，
        # 对照结果无效：入口拦停并返回结构化错误
        return {"ok": False,
                "reason": "证据重算须在 legacy 模式下运行（master 模式下对照两侧同源，结果无效）",
                "dates": [], "auction": [], "follow": [], "sealed": [],
                "boardDay": {}, "leader": {}, "candidates": {}}
    node_dates = sorted({str(d.get("tradingDate"))
                         for d in db["hotlist_jev_sector_nodes"].find({}, {"tradingDate": 1})
                         if d.get("tradingDate")})
    from backend.services.theme.sector_master.resolver import snapshot_for
    if not dates:
        dates = [d for d in node_dates if snapshot_for(d, db, allow_lazy=False) is not None]
    sealed = _sealed_sets(db, dates)
    out: dict[str, Any] = {"ok": True, "dates": [], "auction": [], "follow": [],
                           "sealed": [], "boardDay": {}, "leader": {},
                           "candidates": {}}
    for date in dates:
        members = _master_members(db, date)
        try:
            out["auction"].append(_evidence_auction(db, date, members))
        except Exception as exc:  # noqa: BLE001 — 单日失败结构化记录
            out["auction"].append({"date": date,
                                   "reason": f"{type(exc).__name__}: {exc}"})
        try:
            out["follow"].append(_evidence_follow(db, date, members))
        except Exception as exc:  # noqa: BLE001
            out["follow"].append({"date": date,
                                  "reason": f"{type(exc).__name__}: {exc}"})
        out["sealed"].append(_evidence_sealed(db, date, members, sealed))
        out["dates"].append(date)
    try:
        out["boardDay"] = _evidence_board_day(db, dates)
    except Exception as exc:  # noqa: BLE001 — 整链失败结构化记录
        out["boardDay"] = {"reason": f"{type(exc).__name__}: {exc}",
                           "dates": [], "days": [], "rows": []}
    try:
        out["leader"] = _evidence_leader(db, dates, board_day=out["boardDay"])
    except Exception as exc:  # noqa: BLE001 — 整链失败结构化记录
        out["leader"] = {"reason": f"{type(exc).__name__}: {exc}",
                         "dates": [], "rows": [], "aggregate": {}}
    try:
        out["candidates"] = _evidence_candidates(db, dates, sealed)
    except Exception as exc:  # noqa: BLE001
        out["candidates"] = {"reason": f"{type(exc).__name__}: {exc}"}
    return out


def _fmt_aggregate(agg: dict) -> str:
    flips = "; ".join(f"{k}×{v}" for k, v in sorted((agg.get("nodeRealFlips") or {}).items()))
    return (f"板块 {agg.get('boards')} | 节点变 {agg.get('nodeChanged')}"
            f"（真判据 {agg.get('nodeRealChanged')}：{flips or '无'}；"
            f"可考性差 {agg.get('nodeArtifactChanged')}）| "
            f"承接变 {agg.get('contChanged')} | n0a变 {agg.get('n0aChanged')} | "
            f"promA变 {agg.get('promAChanged')} | memberN变 {agg.get('memberNChanged')}")


def _pct(rate: Any) -> str:
    return f"{round(rate * 100, 1)}%" if isinstance(rate, (int, float)) else "—"


def _pp_rate(rate_pp: Any) -> str:
    """百分点刻度率（dg.cell 输出）渲染：缺值不伪 0。"""
    return f"{rate_pp:.1f}%" if isinstance(rate_pp, (int, float)) else "—"


def render_report(out: dict) -> str:
    """对照结果渲染为 Markdown 报告。"""
    lines = ["# 板块主数据证据重算报告（master 成员口径 vs legacy）", "",
             "> 只换成员源、其余原料逐键相同的受控对照；master 侧回填日为静态基准"
             "（basis.staticBasis）。生成于 "
             + _date.today().isoformat() + "。", ""]
    lines.append("## ① 跟风轴（试盘池同板跟风 0 只 vs ≥1 只）")
    lines.append("")
    lines.append("> 本节为跟风绝对家数口径；占池比例口径（合同 §1 G3 ②）随消费链"
                 "切换落地后需同窗重算刷新本节。")
    lines.append("")
    for row in out["follow"]:
        agg = row.get("aggregate") or {}
        if row.get("reason"):
            lines.append(f"- {row['date']}: {row['reason']}")
            continue
        flips = "; ".join(f"{k}×{v}" for k, v in sorted((agg.get("bandFlips") or {}).items()))
        lines.append(f"- {row['date']}: 龙头 {agg.get('leaders')} | 0↔≥1 同带 "
                     f"{agg.get('bandSame')}（值微调 {agg.get('valueChanged')}）| 翻转 {flips or '无'}")
    lines.append("")
    lines.append("## ② 竞价承接（零承接五态）与 ③ 竞价节点判据")
    lines.append("")
    for row in out["auction"]:
        if row.get("reason"):
            lines.append(f"- {row['date']}: {row['reason']}")
            continue
        lines.append(f"- {row['date']}: {_fmt_aggregate(row['aggregate'])}")
    lines.append("")
    lines.append("## ④ 龙头档封板率/炸板率分桶（零承接 / 龙一续板两读数）")
    lines.append("")
    leader = out.get("leader") or {}
    if leader.get("reason"):
        lines.append(f"- 不可算：{leader['reason']}")
    else:
        sample = leader.get("sample") or {}
        lines.append(f"> 样本=已结算龙头档 × vA11 高位区（M4 L4+L5）：结算 "
                     f"{sample.get('settledDocs')} 份 / 高位区 {sample.get('highZoneDocs')} 份，"
                     "日期 " + ",".join(leader.get("dates") or []) + "。"
                     "master 列=master 读数归桶、legacy 列=legacy 粗桶读数归桶，"
                     "结局为同一份结算数据；桶名与读数沿用证据笔记 §5 基线口径"
                     "（基线：零承接 26/46.2%/50.0%、部分承接 29/69.0%/20.7%、"
                     "龙一续板 22/81.8%/22.7%、龙一未涨停 56/53.6%/39.3%，"
                     "其窗口为 12-04→12-18 vA10 结算档，与本表窗口差异见行集）。")
        lines.append("> 封板率分母=桶内全部行；炸板率分母=炸板结局可考行"
                     "（当日打板日档或 zb_items 缺 → 该行炸板不可考）；"
                     "零承接判 0 要求成员行情覆盖 ≥0.9。")
        mu4 = sample.get("m4Unknown") or 0
        if mu4:
            byd4 = sample.get("m4UnknownByDate") or {}
            lines.append(f"- 现行档位不可判 {mu4} 份（"
                         + "、".join(f"{d}×{n}" for d, n in sorted(byd4.items()))
                         + "；该日档无结构锚读数），不入三档格；结算 headline "
                         f"{sample.get('settledDocs')} 份，三档各表实际消费 "
                         f"{(sample.get('settledDocs') or 0) - mu4} 份。")
        lines.append("")
        lines.append("| 桶 | master n | master 封板率 | master 炸板率 | "
                     "legacy n | legacy 封板率 | legacy 炸板率 |")
        lines.append("|---|---|---|---|---|---|---|")
        agg = leader.get("aggregate") or {}
        for bucket in _LEADER_BUCKET_ORDER:
            c = agg.get(bucket) or {}
            m, l = c.get("master") or {}, c.get("legacy") or {}
            lines.append(
                f"| {bucket} | {m.get('n')} | {_pct(m.get('sealedRate'))} | "
                f"{_pct(m.get('brokeRate'))}（可考 {m.get('brokeKnownN')}） | "
                f"{l.get('n')} | {_pct(l.get('sealedRate'))} | "
                f"{_pct(l.get('brokeRate'))}（可考 {l.get('brokeKnownN')}） |")
        for key in ("brokeUnknownDates", "datesOutsideWindow",
                    "boardAttributionErrors"):
            if leader.get(key):
                lines.append(f"- {key}: {leader[key]}")
        cont_cells = leader.get("contCells") or {}
        lines.append("")
        lines.append("### ④-1 竞价承接 cont 分桶封板率/炸板率")
        lines.append("")
        lines.append("> 零承接=当日板块竞价 0 涨停且成员行情覆盖 ≥0.9；部分承接=竞价涨停"
                     "家数低于昨日封板家数；承接足=不低于昨日；昨日无封板（none_prev）与"
                     "不可考（覆盖不足/原料缺）单列。分母口径同 ④ 主表。")
        lines.append("")
        lines.append("| 桶 | master n | master 封板率 | master 炸板率 | "
                     "legacy n | legacy 封板率 | legacy 炸板率 |")
        lines.append("|---|---|---|---|---|---|---|")
        for bucket in _CONT_BUCKET_ORDER:
            m = (cont_cells.get("master") or {}).get(bucket) or {}
            l = (cont_cells.get("legacy") or {}).get(bucket) or {}
            lines.append(
                f"| {bucket} | {m.get('n')} | {_pct(m.get('sealedRate'))} | "
                f"{_pct(m.get('brokeRate'))}（可考 {m.get('brokeKnownN')}） | "
                f"{l.get('n')} | {_pct(l.get('sealedRate'))} | "
                f"{_pct(l.get('brokeRate'))}（可考 {l.get('brokeKnownN')}） |")
        l4cells = leader.get("leader4Cells") or {}
        lines.append("")
        lines.append("### ④-2 m4=4 内龙一续板 × 个股封顶（封板率/炸板率）")
        lines.append("")
        lines.append("> 续板=龙一竞价涨停可考为真（leaderSealed True）；未涨停或不可考="
                     "leaderSealed 非 True；带个股封顶=M4 caps 非空（个股封顶原因集）。"
                     "A2 轴=龙一续板 vs 未涨停或不可考。")
        lines.append("")
        lines.append("| 桶 | master n | master 封板率 | master 炸板率 | "
                     "legacy n | legacy 封板率 | legacy 炸板率 |")
        lines.append("|---|---|---|---|---|---|---|")
        for label in _LEADER4_LABELS:
            m = (l4cells.get("master") or {}).get(label) or {}
            l = (l4cells.get("legacy") or {}).get(label) or {}
            lines.append(
                f"| {label} | {m.get('n')} | {_pct(m.get('sealedRate'))} | "
                f"{_pct(m.get('brokeRate'))}（可考 {m.get('brokeKnownN')}） | "
                f"{l.get('n')} | {_pct(l.get('sealedRate'))} | "
                f"{_pct(l.get('brokeRate'))}（可考 {l.get('brokeKnownN')}） |")
        tb = leader.get("threeBand") or {}
        lines.append("")
        lines.append("### ④-3 M4/M5 三档格（封板率，全结算样本）")
        lines.append("")
        lines.append("> M5=M4+龙一续板 L4 上调 L5（可解除个股封顶）；L5/L4 行=高位区，"
                     "LOW 行=低位区（上调轴只改档位 4，低位档两模型同批行）。率为封板率"
                     "百分点。")
        lines.append("")
        lines.append("| 档 | master M4 n / 封板率 | master M5 n / 封板率 | "
                     "legacy M4 n / 封板率 | legacy M5 n / 封板率 |")
        lines.append("|---|---|---|---|---|")
        for band in ("L5", "L4", "LOW"):
            row_cells = []
            for caliber in ("master", "legacy"):
                for key in ("M4", "M5"):
                    c = (((tb.get(caliber) or {}).get(key) or {}).get(band) or {})
                    row_cells.append(f"{c.get('n')} / {_pp_rate(c.get('rate'))}")
            lines.append(f"| {band} | " + " | ".join(row_cells) + " |")
        for title, brier_key in (("全结算样本", "brier"), ("仅高位区", "brierHighZone")):
            br = leader.get(brier_key) or {}
            lines.append("")
            lines.append(f"### ④-4 留一日 Brier（M4 vs M5，越低越好；{title}）")
            lines.append("")
            for caliber in ("master", "legacy"):
                for key in ("M4", "M5"):
                    v = (br.get(caliber) or {}).get(key) or {}
                    loo = "留一日" if v.get("looDay") else "单日全样本"
                    lines.append(f"- {caliber} {key}: brier={v.get('brier')} "
                                 f"n={v.get('n')} {loo}")
        gates = leader.get("gates") or {}
        lines.append("")
        lines.append("### ④-5 门旗（判定口径=master 列；legacy 列只披露不判定；"
                     "阈值固定，不过门如实披露）")
        lines.append("")

        def _axis_lines(name, title, test_label, ctrl_label, g) -> None:
            m = g.get("master") or {}
            l = g.get("legacy") or {}
            lines.append(f"- {name}（{title}）：{'PASS' if g.get('passed') else 'FAIL'}")
            lines.append(f"  - master：{test_label} n={m.get('testN')}"
                         f"（可评 {m.get('testKnownN')}）封板 {_pct(m.get('testRate'))}"
                         f" vs {ctrl_label} n={m.get('ctrlN')}"
                         f"（可评 {m.get('ctrlKnownN')}）封板 {_pct(m.get('ctrlRate'))}"
                         f" | 差 {m.get('gapPp')}pp（门槛 ≥{GATE_MIN_DELTA_PP:g}）| "
                         f"同向 {m.get('sameDays')} / 反向 {m.get('oppositeDays')} / "
                         f"可评 {m.get('evaluableDays')}"
                         f"（门槛 ≥{GATE_SAME_DIRECTION_RATIO:.2f}）| "
                         f"两组可评样本门槛 ≥{GATE_MIN_N_AXIS}")
            lines.append(f"  - legacy（披露）：{test_label} n={l.get('testN')}"
                         f"（可评 {l.get('testKnownN')}）封板 {_pct(l.get('testRate'))}"
                         f" vs {ctrl_label} n={l.get('ctrlN')}"
                         f"（可评 {l.get('ctrlKnownN')}）封板 {_pct(l.get('ctrlRate'))}"
                         f" | 差 {l.get('gapPp')}pp | 同向 {l.get('sameDays')} / 反向 "
                         f"{l.get('oppositeDays')} / 可评 {l.get('evaluableDays')}")

        e1 = gates.get("E1") or {}
        em = e1.get("master") or {}
        lines.append(f"- E1 板块日两档门（读 ⑥ master 全部日聚合）："
                     f"{'PASS' if e1.get('passed') else 'FAIL'}")
        lines.append(f"  - 零承接 n={em.get('zeroN')} 落弱势 {_pct(em.get('zeroWeakRate'))}"
                     f" vs 有承接 n={em.get('anyN')} 落弱势 {_pct(em.get('anyWeakRate'))}"
                     f" | 差 {em.get('gapPp')}pp（门槛 ≥{GATE_MIN_DELTA_PP:g}）| "
                     f"同向 {em.get('sameDays')} / 反向 {em.get('oppositeDays')} / "
                     f"可评 {em.get('evaluableDays')}"
                     f"（门槛 ≥{GATE_SAME_DIRECTION_RATIO:.2f}）| "
                     f"零承接板块日 {em.get('zeroBoardDays')}"
                     f"（门槛 ≥{GATE_MIN_N_ZERO_BOARD_DAY}）")
        if e1.get("reason"):
            lines.append(f"  - 板块日结局链不可算：{e1['reason']}")
        disc = e1.get("disclosure") or {}
        d_mpm = disc.get("masterPostMatch") or {}
        d_legacy = disc.get("legacy") or {}
        d_lpm = disc.get("legacyPostMatch") or {}
        lines.append(f"  - 披露（不判定）：仅撮合后口径日 master 差 {d_mpm.get('gapPp')}pp"
                     f"（同向 {d_mpm.get('sameDays')}/{d_mpm.get('evaluableDays')}，"
                     f"零承接板块日 {d_mpm.get('zeroBoardDays')}）| legacy 差 "
                     f"{d_legacy.get('gapPp')}pp（同向 {d_legacy.get('sameDays')}/"
                     f"{d_legacy.get('evaluableDays')}，零承接板块日 "
                     f"{d_legacy.get('zeroBoardDays')}）| legacy 仅撮合后口径日 差 "
                     f"{d_lpm.get('gapPp')}pp（同向 {d_lpm.get('sameDays')}/"
                     f"{d_lpm.get('evaluableDays')}）")
        _axis_lines("A1", "龙头轴·零承接 vs 部分承接（方向零承接封板率更低）",
                    "零承接", "部分承接", gates.get("A1") or {})
        z5 = ((gates.get("A1") or {}).get("zeroAtL5") or {})
        lines.append(f"  - 零承接封顶可作用行（L5 且零承接）：master {z5.get('master')} / "
                     f"legacy {z5.get('legacy')}（L5 前提=个股撮合价在涨停价，个股在"
                     f"板块成员内则板块竞价涨停家数必然 ≥1）")
        _axis_lines("A2", "龙头轴·m4=4 龙一续板 vs 未涨停或不可考（方向续板更高）",
                    "续板", "未涨停或不可考", gates.get("A2") or {})
        s = gates.get("S") or {}
        sm = s.get("master") or {}
        sl = s.get("legacy") or {}
        lines.append(f"- S M5 刻度门：{'PASS' if s.get('passed') else 'FAIL'}")
        lines.append(f"  - master：L5 {_pp_rate(sm.get('L5'))}"
                     f"（≥{SCALE_L5_MIN_PP:g}）/ L4 {_pp_rate(sm.get('L4'))}"
                     f"（{SCALE_L4_BAND_PP[0]:g}–{SCALE_L4_BAND_PP[1]:g}）/ "
                     f"LOW {_pp_rate(sm.get('LOW'))}（<{SCALE_LOW_MAX_PP:g}）| "
                     f"Brier M5 {sm.get('brierM5')} vs M4 {sm.get('brierM4')}（须 ≤）")
        lines.append(f"  - legacy（披露）：L5 {_pp_rate(sl.get('L5'))} / "
                     f"L4 {_pp_rate(sl.get('L4'))} / LOW {_pp_rate(sl.get('LOW'))} | "
                     f"Brier M5 {sl.get('brierM5')} vs M4 {sl.get('brierM4')}")
        bs = leader.get("buyableSplit") or {}
        lines.append("")
        lines.append("### ④-6 竞价可买拆分（封板率，全结算样本）")
        lines.append("")
        lines.append("> 可买=个股撮合价未到涨停价（竞价阶段可买）；一字=撮合价已在涨停价"
                     "（竞价阶段买不进）；开盘位不可考单列。档位=现行判档 M4 三档。")
        lines.append("")
        lines.append("| 类型 | L5 n / 封板率 | L4 n / 封板率 | LOW n / 封板率 |")
        lines.append("|---|---|---|---|")
        for name, _val in _BUYABLE_KINDS:
            c = bs.get(name) or {}
            lines.append(f"| {name} | " + " | ".join(
                f"{(c.get(b) or {}).get('n')} / {_pp_rate((c.get(b) or {}).get('rate'))}"
                for b in ("L5", "L4", "LOW")) + " |")
        bh = leader.get("buyableHigh") or {}
        lines.append("")
        lines.append("### ④-7 可买高位区拆分（封板率，master 口径）")
        lines.append("")
        lines.append("> 行集=高位区且可买的龙头行。按档位 × 龙一竞价续板、按过程形态"
                     "（首帧是否在涨停价 × 回落幅度=首帧涨幅−撮合涨幅）分桶。")
        lines.append("")
        lines.append("| 桶 | n | 封板率 |")
        lines.append("|---|---|---|")
        for k, c in ((bh.get("byLevel") or {}).items()):
            lines.append(f"| {k} | {c.get('n')} | {_pp_rate(c.get('rate'))} |")
        for k in _BUYABLE_FADE_BUCKETS:
            c = ((bh.get("byFade") or {}).get(k)) or {}
            lines.append(f"| {k} | {c.get('n')} | {_pp_rate(c.get('rate'))} |")
    lines.append("")
    lines.append("## ⑤ 冲突板块候选成员口径诊断（不用于挑选主源）")
    lines.append("")
    cand = out.get("candidates") or {}
    if cand.get("reason"):
        lines.append(f"- 不可算：{cand['reason']}")
    else:
        lines.append("> 候选成员集=来源适配层最新态静态口径：粗桶（board_index 一级"
                     "单点归属）/ 映射并集（映射表行指向的产业节点成分并集）/ "
                     "KPL 同名题材成分；n1=候选∩昨日打标封板并集、n0a=候选∩当日竞价"
                     "涨停码集（matched 权威→快照回落），承接分类按 n1/n0a 粗分；"
                     "缺码只会低估 n0a。**候选口径仅作诊断并列呈现，不用于挑选主源。**")
        lines.append("")
        lines.append("| 板块 | 口径 | 成员数 | 板块日 | n1合计 | n0a合计 | "
                     "零承接 | 部分承接 | 承接足 | 昨日无封板 | 不可考 |")
        lines.append("|---|---|---|---|---|---|---|---|---|---|---|")
        boards = cand.get("boards") or {}
        for name in _CANDIDATE_BOARDS:
            for src in _CANDIDATE_SOURCES:
                cell = (boards.get(name) or {}).get(src) or {}
                if cell.get("reason"):
                    lines.append(f"| {name} | {_CANDIDATE_SOURCE_LABELS[src]} | "
                                 f"缺失 | — | — | — | — | — | — | — | "
                                 f"{cell['reason']} |")
                    continue
                h = cell.get("contHist") or {}
                lines.append(
                    f"| {name} | {_CANDIDATE_SOURCE_LABELS[src]} | {cell.get('memberN')} | "
                    f"{cell.get('boardDays')} | {cell.get('n1Sum')} | {cell.get('n0aSum')} | "
                    f"{h.get('零承接')} | {h.get('部分承接')} | {h.get('承接足')} | "
                    f"{h.get('昨日无封板')} | {h.get('不可考')} |")
        if cand.get("errors"):
            lines.append(f"- 来源读失败：{cand['errors']}")
    lines.append("")
    lines.append("## ⑥ 板块日结局表（竞价承接两档 × 当日收盘节点组）")
    lines.append("")
    bd = out.get("boardDay") or {}
    if bd.get("reason"):
        lines.append(f"- 不可算：{bd['reason']}")
    else:
        lines.append("> 行集=T-1 收盘节点档有行（inPrevDoc）且昨日封板家数 n1 已知 ≥1 的"
                     "板块；零承接=当日板块竞价 0 涨停且成员行情覆盖 ≥0.9，有承接=竞价有"
                     "涨停（三态：有晋级/无晋级/晋级不可考）；结局=当日收盘节点档同名板块"
                     "行的收盘节点（强势=弱转强/冒头/主升/发酵，弱势=转弱/退潮/冰点）；"
                     "落弱势率/落强势率分母=该状态全部行（平淡与无档计入分母）。"
                     "snapshotProxy=当日竞价快照 ts 早于当日 09:25（撮合前虚拟匹配口径）。"
                     "E1 门读本表 master 全部日聚合。")
        for title, agg_key in (("全部日", "aggregate"),
                               ("仅撮合后口径日（仅 snapshotProxy=假 的行，"
                                "快照缺档日不入）",
                                "aggregatePostMatch")):
            agg = bd.get(agg_key) or {}
            lines.append("")
            lines.append(f"### {title}（板块日 {agg.get('boardDays')}）")
            lines.append("")
            lines.append("| 状态 | master n | master 落弱势 | master 落强势 | "
                         "legacy n | legacy 落弱势 | legacy 落强势 |")
            lines.append("|---|---|---|---|---|---|---|")
            for st in _BOARD_DAY_STATE_ORDER:
                m = (((agg.get("master") or {}).get("states") or {}).get(st) or {})
                l = (((agg.get("legacy") or {}).get("states") or {}).get(st) or {})
                lines.append(
                    f"| {st} | {m.get('n')} | {_pct(m.get('weakRate'))}"
                    f"（弱势 {m.get('weakN')}） | {_pct(m.get('strongRate'))}"
                    f"（强势 {m.get('strongN')}） | {l.get('n')} | "
                    f"{_pct(l.get('weakRate'))}（弱势 {l.get('weakN')}） | "
                    f"{_pct(l.get('strongRate'))}（强势 {l.get('strongN')}） |")
            for caliber in ("master", "legacy"):
                c = agg.get(caliber) or {}
                daily = c.get("daily") or {}
                lines.append(f"- 逐日同向（{caliber}）：同向 {daily.get('sameDays')} / "
                             f"反向 {daily.get('oppositeDays')} / 可评 "
                             f"{daily.get('evaluableDays')}（零承接落弱势率更高的日计同向）"
                             f"| 零承接板块日 {c.get('zeroBoardDays')} | "
                             f"未计入行 {c.get('excludedN')}")
        agg_all = bd.get("aggregate") or {}
        day_rows = ((agg_all.get("master") or {}).get("daily") or {}).get("days") or []
        if day_rows:
            lines.append("")
            lines.append("### 逐日两态对照（master 口径，全部日）")
            lines.append("")
            for d in day_rows:
                lines.append(f"- {d['date']}: 零承接 n={d['zeroN']} 落弱势 "
                             f"{_pct(d['zeroWeakRate'])} | 有承接 n={d['anyN']} 落弱势 "
                             f"{_pct(d['anyWeakRate'])} | {d['verdict']}")
        reasons = [f"{rec.get('date')}: {rec.get('reason')}"
                   for rec in (bd.get("days") or []) if rec.get("reason")]
        if reasons:
            lines.append("")
            lines.append("- 原料缺披露（该日不入结局聚合）：")
            for line in reasons:
                lines.append(f"  - {line}")
        proxy_days = [str(rec.get("date")) for rec in (bd.get("days") or [])
                      if rec.get("snapshotProxy") is True]
        if proxy_days:
            lines.append("")
            lines.append("- 撮合前虚拟匹配口径日（snapshotProxy=真）："
                         + "、".join(proxy_days))
    lines.append("")
    lines.append("## ⑦ 竞价可买人群候选轴（vA12）")
    lines.append("")
    ba = leader.get("buyableAxes") or {}
    if not ba:
        lines.append(f"- 不可算：{leader.get('reason') or '龙头档链无数据'}")
    else:
        from backend.analysis.hotlist.auction_leader_ammo import (
            ABSORB_CONSUME_THIN_PCT,
            ABSORB_RESIDUAL_THIN_FLOAT_PCT,
            SECTOR_FOLLOW_RATIO_TH,
        )
        lines.append("> 人群 P=已结算龙头档中竞价可买行（撮合价未到涨停价，开盘位不可考"
                     "行不出锚档不入 P）；高位区 H=P 中现行档位 M4=4 行。轴门在 H 上评"
                     f"（direction=+1，阈值同 ④：差 ≥{GATE_MIN_DELTA_PP:g}pp、逐日同向 "
                     f"≥{GATE_SAME_DIRECTION_RATIO:.2f}、两组可评 ≥{GATE_MIN_N_AXIS}）；"
                     "刻度候选在 P 上评（H 的 test 行由 L4 升 L5、其余行档位不变；基线="
                     "现行 M4，可买人群现行无 L5，如实披露）。"
                     "**候选轴、阈值与方向先于计算写定**；任一原料不可考的行两侧都不入；"
                     "结局 None 不入分母不伪 0；空格 n=0、率 —。")
        lines.append(f"> 阈值常量（import 自 auction_leader_ammo）："
                     f"SECTOR_FOLLOW_RATIO_TH={SECTOR_FOLLOW_RATIO_TH} / "
                     f"ABSORB_CONSUME_THIN_PCT={ABSORB_CONSUME_THIN_PCT} / "
                     f"ABSORB_RESIDUAL_THIN_FLOAT_PCT={ABSORB_RESIDUAL_THIN_FLOAT_PCT}")
        lines.append("> 原料出处：X1–X4、X10 取已结算档与行级读数；X5–X9 取试盘冻结行"
                     "重建读数（与 M4 判档同源：absorb_metrics 承接/队列、"
                     "sector_follow_count 同板跟风）；X11 取前一交易日涨停池日档 state"
                     " 读数。按已结算档 structFacts 取 X5–X9 时五轴全行不可考"
                     "（该键未落库）。")
        lines.append("")
        lines.append("| 代号 | 轴 | test 侧 | 对照侧 | 原料 |")
        lines.append("|---|---|---|---|---|")
        for ax in ba.get("axes") or []:
            lines.append(f"| {ax.get('code')} | {ax.get('name')} | {ax.get('test')} | "
                         f"{ax.get('ctrl')} | {ax.get('material')} |")
        sample = ba.get("sample") or {}
        daily = ba.get("daily") or []
        axes7 = ba.get("axes") or []
        lines.append("")
        lines.append(f"- 样本：P {sample.get('pRows')} 行（结局可评 "
                     f"{sample.get('pEvaluable')}）｜H {sample.get('hRows')} 行（可评 "
                     f"{sample.get('hEvaluable')}）｜交易日 {len(daily)} 天。")
        lsample = leader.get("sample") or {}
        mu = lsample.get("m4Unknown") or 0
        if mu:
            byd = lsample.get("m4UnknownByDate") or {}
            lines.append(f"- 已结算档中现行档位不可判 {mu} 份（"
                         + "、".join(f"{d}×{n}" for d, n in sorted(byd.items()))
                         + "；该日档无结构锚读数），不入三档格；结算 headline "
                         f"{lsample.get('settledDocs')} 份，三档各表实际消费 "
                         f"{(lsample.get('settledDocs') or 0) - mu} 份。")
        counts7 = ba.get("axisCounts") or {}
        gates7 = ba.get("axisGates") or {}
        lines.append("")
        lines.append("### ⑦-1 轴门（H 上评，direction=+1）")
        lines.append("")
        lines.append("| 轴 | test n / 封板率 | 对照 n / 封板率 | 不可考 n | 差 pp | "
                     "同向 / 反向 / 可评日 | 轴门 |")
        lines.append("|---|---|---|---|---|---|---|")
        for ax in axes7:
            code = ax.get("code")
            c = counts7.get(code) or {}
            g = gates7.get(code) or {}
            lines.append(
                f"| {code} {ax.get('name')} | {c.get('testN')} / "
                f"{_pct(g.get('testRate'))} | {c.get('ctrlN')} / "
                f"{_pct(g.get('ctrlRate'))} | {c.get('unknownN')} | "
                f"{g.get('gapPp')} | {g.get('sameDays')} / {g.get('oppositeDays')} / "
                f"{g.get('evaluableDays')} | {'PASS' if g.get('passed') else 'FAIL'} |")
        cx = ba.get("cross") or {}
        lines.append("")
        lines.append("### ⑦-2 X1×X2 交叉（H）")
        lines.append("")
        lines.append("| 格 | n | 封板数 | 封板率 |")
        lines.append("|---|---|---|---|")
        for key, label in (("bothTest", "X1 test ∩ X2 test"),
                           ("x1TestX2Ctrl", "X1 test ∩ X2 对照"),
                           ("x1CtrlX2Test", "X1 对照 ∩ X2 test"),
                           ("bothCtrl", "X1 对照 ∩ X2 对照")):
            c = cx.get(key) or {}
            lines.append(f"| {label} | {c.get('n')} | {c.get('sealed')} | "
                         f"{_pp_rate(c.get('rate'))} |")
        ov = cx.get("overlap") or {}
        lines.append(f"- 重叠度：X1 test 中 X2 test 占 {_pct(ov.get('x2TestInX1Test'))}"
                     f"（X1 test {ov.get('x1TestN')} 行）｜X2 test 中 X1 test 占 "
                     f"{_pct(ov.get('x1TestInX2Test'))}（X2 test {ov.get('x2TestN')} 行）｜"
                     f"任一侧不可考 {ov.get('unknownN')} 行")
        sc = ba.get("scale") or {}
        base = sc.get("baseline") or {}
        bcells = base.get("cells") or {}
        bbrier = (base.get("brier") or {}).get("brier")
        lines.append("")
        lines.append(f"### ⑦-3 刻度候选与 S 门（P；S 门=④ 四项 + 三档各格结局可评 n "
                     f"≥ {GATE_MIN_N_AXIS}）")
        lines.append("")
        lines.append("| 轴 | 轴门 | L5 n / 率（可评 n） | L4 n / 率（可评 n） | "
                     "LOW n / 率（可评 n） | Brier 候选 / 现行（留一日） | S 门 |")
        lines.append("|---|---|---|---|---|---|---|")

        def _band_txt(c, e) -> str:
            return (f"{(c or {}).get('n')} / {_pp_rate((c or {}).get('rate'))}"
                    f"（可评 {e}）")

        lines.append("| 基线（现行 M4） | — | "
                     + " | ".join(_band_txt(bcells.get(b), "—")
                                  for b in ("L5", "L4", "LOW"))
                     + f" | {bbrier} | — |")
        for ax in axes7:
            code = ax.get("code")
            e = sc.get(code) or {}
            cells7 = e.get("cells") or {}
            ev = e.get("bandEvaluableN") or {}
            br = (e.get("brier") or {}).get("brier")
            gate7 = e.get("gate")
            verdict = ("轴门未过·不判定" if gate7 is None
                       else ("PASS" if gate7.get("passed") else "FAIL"))
            lines.append(
                f"| {code} {ax.get('name')} | "
                f"{'PASS' if e.get('axisGatePassed') else 'FAIL'} | "
                + " | ".join(_band_txt(cells7.get(b), ev.get(b))
                             for b in ("L5", "L4", "LOW"))
                + f" | {br} / {bbrier} | {verdict} |")
        unj_n = sc.get("unjudgeableN") or 0
        unj_byd = sc.get("unjudgeableByDate") or {}
        bcur_j = ((base.get("brierJudgeOnly") or {}).get("brier"))
        lines.append("")
        lines.append(
            f"- P 全量留一日 Brier 含现行档位不可判行 {unj_n} 份（"
            + "、".join(f"{d}×{n}" for d, n in sorted(unj_byd.items()))
            + "；不在任何三档格，按缺级回落留一日基础率计入；S 门判定按 P 全量口径"
              "不变）。仅可判档行稳健性口径（现行 M4 非空）：基线 Brier "
            f"{bcur_j}｜" + "｜".join(
                f"{ax.get('code')} {((sc.get(ax.get('code')) or {}).get('brierJudgeOnly') or {}).get('brier')}"
                for ax in axes7))
        flips = []
        for ax in axes7:
            code = ax.get("code")
            e = sc.get(code) or {}
            bf = (e.get("brier") or {}).get("brier")
            bj = (e.get("brierJudgeOnly") or {}).get("brier")
            if None not in (bf, bj, bbrier, bcur_j) and (bf <= bbrier) != (bj <= bcur_j):
                flips.append(str(code))
        lines.append("- 候选与现行的 Brier 大小关系在两口径下"
                     + ("翻转的候选：" + "、".join(flips) if flips else "无翻转"))
        lines.append("")
        lines.append("### ⑦-3 附：候选 L5/L4 封板率 Wilson 95% 区间（披露，不进门）")
        lines.append("")
        lines.append("| 轴 | L5 封板率（Wilson 95%） | L4 封板率（Wilson 95%） |")
        lines.append("|---|---|---|")

        def _wilson_txt(code, band) -> str:
            e = sc.get(code) or {}
            c = (e.get("cells") or {}).get(band) or {}
            rate = c.get("rate")
            iv = ((e.get("wilson") or {}).get(band))
            if not isinstance(rate, (int, float)) or iv is None:
                return f"{_pp_rate(rate)}（—）"
            return (f"{rate:.1f}%（{iv[0]:.1f}–{iv[1]:.1f}）")

        for ax in axes7:
            code = ax.get("code")
            lines.append(f"| {code} {ax.get('name')} | {_wilson_txt(code, 'L5')} | "
                         f"{_wilson_txt(code, 'L4')} |")
        overall = ba.get("overall") or {}
        lines.append("")
        if overall.get("anyPassed"):
            passed7 = [str(c) for c in (overall.get("axes") or [])]
            sel = overall.get("selected")
            rule = ("；排序=留一日 Brier(P 全量) 最低 → test 行数多 → 代号靠前"
                    if len(passed7) > 1 else "")
            sel_txt = (f"（选定候选：{sel}{rule}）" if sel else "")
            lines.append("- **总判定：存在轴门与 S 门同时通过的候选："
                         + "、".join(passed7) + f"** {sel_txt}".rstrip())
        else:
            lines.append("- **总判定：可买人群刻度无法钉版"
                         "（无轴门与 S 门同时通过的候选）**")
        lines.append("")
        lines.append("### ⑦-4 逐日表（H）")
        lines.append("")
        lines.append("| 日期 | H n | 可评 | "
                     + " | ".join(str(ax.get("code")) for ax in axes7) + " |")
        lines.append("|---|---|---|" + "---|" * len(axes7))
        for d in daily:
            cols = []
            for ax in axes7:
                a = (d.get("axes") or {}).get(ax.get("code")) or {}
                t, c = a.get("test") or {}, a.get("ctrl") or {}
                cols.append(f"t {t.get('n')}/{_pp_rate(t.get('rate'))} "
                            f"c {c.get('n')}/{_pp_rate(c.get('rate'))}")
            lines.append(f"| {d.get('date')} | {d.get('hN')} | "
                         f"{d.get('evaluableN')} | " + " | ".join(cols) + " |")
        lines.append("")
        lines.append("### ⑦-5 一字行基础率与 X11 连板原料披露")
        lines.append("")
        yz = ba.get("yizi") or {}
        lines.append("- 一字行（撮合价已在涨停价，不进刻度，基础率披露不另判）："
                     + "｜".join(f"{b} {(yz.get(b) or {}).get('n')} / "
                                 f"{_pp_rate((yz.get(b) or {}).get('rate'))}"
                                 for b in ("L5", "L4", "LOW")))
        x11 = ba.get("x11") or {}
        kinds = x11.get("kinds") or {}
        lines.append(f"- X11 原料（H 行前一交易日涨停池日档 state 读数）：不在场→0 "
                     f"{kinds.get('absent')}｜首板 {kinds.get('first')}｜k连板 "
                     f"{kinds.get('consecutive')}｜N天M板不可考 {kinds.get('nDayM')}｜"
                     f"前一交易日日档缺 {kinds.get('archiveMissing')}")
        if x11.get("missingDates"):
            lines.append("- 前一交易日涨停池日档缺的打标日："
                         + "、".join(str(d) for d in x11["missingDates"]))
    lines.append("")
    lines.append("## ⑧ 历史扩样验证（预留验证）")
    lines.append("")
    exp = leader.get("expansion") or {}
    if leader.get("reason") and not exp:
        lines.append(f"- 不可算：{leader['reason']}")
    elif exp.get("reason"):
        lines.append(f"- 不可算：{exp['reason']}")
    else:
        sel8 = exp.get("selected")
        sample8 = exp.get("sample") or {}
        daily8 = exp.get("byDate") or []
        axes8 = ba.get("axes") or []
        lines.append(
            "> 扩样人群=全部题集版本的已结算 ok live 龙头档（不重跑打标、不含 "
            "backfill / degraded）中，不在 ⑦ 高位区 H（键=日期×代码）的档；四格与"
            "档位按现行判档纯函数重算（撮合涨幅=档内 auctionPct、限制=按代码规则、"
            "首帧涨幅=当日试盘冻结行 pct0915、开盘位=open_at_limit、承接/封单="
            "absorb_metrics、同板跟风=sector_follow_count、档位=reanchor_level 现行 "
            "M4）。扩展可买高位区 H_E=其中开盘位可买且重算档位=4 的行。")
        lines.append(
            "> 来源差异（与本报告 ⑦ 相对）：①首帧涨幅取试盘冻结行 pct0915（⑦ 现窗"
            "取打标时点 structFacts.firstPct，两源同为 pid8 序列首帧但落库时点不同）；"
            "②跨题集版本复用档（结局与特征不依赖题集，题集只管叙事与判答）；"
            "③低位区档位依赖在池与昨日活跃四项（未落库）无法扩样，可买低位行不入；"
            "④主数据快照缺的日期 X1/X4 不可考；⑤早期档无 structFacts.rankTopQ，"
            "X10 不可考、不另造。")
        lines.append(
            "> 验证标准（先于计算写定，C*=⑦ 选定候选 "
            f"{sel8 or '无'}）：V1 预留不反向=H_E 上 C* 的 test 组封板率 ≥ 对照组"
            f"（test 可评 <{V1_MIN_TEST_EVALUABLE} 或任一组无可评行 → 未能"
            "验证，不计通过不计失败）；V2 合并轴门=H∪H_E 上 axis_gate"
            f"（direction=+1，差 ≥{GATE_MIN_DELTA_PP:g}pp、逐日同向 "
            f"≥{GATE_SAME_DIRECTION_RATIO:.2f}、两组可评 ≥{GATE_MIN_N_AXIS}）；"
            "V3 合并刻度门=L5/L4 取「P 的可判档行∪H_E」（H_E 的 test 行升 L5）、"
            "LOW 沿用现窗，scale_gate 四项 + 三档各格结局可评 n 门按合并后评，"
            "留一日 Brier 按仅可判档行同一人群重算（候选 vs 现行）。结论映射："
            "V2、V3 全过且 V1 不反向（未能验证不算反向、显著标注）→「选定候选经"
            "扩样验证」；V1 反向或 V2/V3 任一不过 →「选定候选仅现窗通过、扩样未过」。"
            "其余候选轴在 H_E 上的分桶只作披露，不评门、不据此改选定候选。")
        lines.append("")
        lines.append(
            f"- 扩样候选 {sample8.get('candidateN')} 档（不重算档位不可判 "
            f"{sample8.get('unjudgeableN')}："
            + "、".join(f"{k}×{v}" for k, v in sorted(
                (sample8.get("unjudgeableByDateVersion") or {}).items()))
            + "）｜试盘行缺席 " + str(sample8.get("trialMissingN"))
            + "｜开盘位一字 " + str((sample8.get("openKinds") or {}).get("yizi"))
            + "｜开盘位不可考 " + str((sample8.get("openKinds") or {}).get("openUnknown"))
            + "｜可买低位现窗行 " + str((sample8.get("openKinds") or {}).get("lowInWindow"))
            + "（已在 ⑦ 分型，低位判档见 ⑦）｜可买低位扩样行 "
            + str((sample8.get("openKinds") or {}).get("lowUnknown"))
            + "（在池/昨日活跃未落库，低位档位无法重算）")
        lines.append(
            f"- **H_E {sample8.get('heRows')} 行（结局可评 "
            f"{sample8.get('heEvaluable')}）**，交易日 {len(daily8)} 天")
        if sample8.get("heTrialMissing"):
            lines.append(
                f"- H_E 中试盘行缺席 {sample8.get('heTrialMissing')} 行：承接/封单读数"
                "与首帧不可考（未知不触发封顶、首帧按未回落读），开盘位按撮合涨幅判")
        if exp.get("masterUnavailableDates"):
            lines.append("- 主数据快照缺的扩样日期（X1/X4 不可考）："
                         + "、".join(str(d) for d in exp["masterUnavailableDates"]))
        if exp.get("boardAttributionErrors"):
            lines.append("- 板块归属异常日：" + "；".join(
                str(e) for e in exp["boardAttributionErrors"]))
        lines.append("")
        lines.append("### ⑧-1 H_E 逐日表（C* 分桶）")
        lines.append("")
        lines.append("| 日期 | H_E n | 可评 | C* test n / 封板率 | C* 对照 n / 封板率 |")
        lines.append("|---|---|---|---|---|")
        for d in daily8:
            t, c = d.get("selTest") or {}, d.get("selCtrl") or {}
            lines.append(f"| {d.get('date')} | {d.get('rows')} | {d.get('evaluableN')} | "
                         f"{t.get('n')} / {_pp_rate(t.get('rate'))} | "
                         f"{c.get('n')} / {_pp_rate(c.get('rate'))} |")
        lines.append("")
        lines.append("### ⑧-2 按题集版本分布（H_E；候选数括注）")
        lines.append("")
        cnv = sample8.get("candidateNByVersion") or {}
        bv = exp.get("byVersion") or {}
        lines.append("| 题集版本 | H_E n / 可评 | 扩样候选 n |")
        lines.append("|---|---|---|")
        for v in sorted(set(bv) | set(cnv)):
            e = bv.get(v) or {}
            lines.append(f"| {v} | {e.get('rows', 0)} / {e.get('evaluableN', 0)} | "
                         f"{cnv.get(v, 0)} |")
        lines.append("")
        lines.append("### ⑧-3 验证标准评门")
        lines.append("")
        v1, v2, v3 = exp.get("v1") or {}, exp.get("v2") or {}, exp.get("v3") or {}
        v1s = (v1.get("status") or "—") if sel8 else "—"
        v1_txt = {
            "pass": (f"不反向：test {v1.get('test', {}).get('n')} / "
                     f"{_pp_rate((v1.get('test') or {}).get('rate'))} ≥ 对照 "
                     f"{v1.get('ctrl', {}).get('n')} / "
                     f"{_pp_rate((v1.get('ctrl') or {}).get('rate'))}"),
            "reverse": (f"**反向**：test {v1.get('test', {}).get('n')} / "
                        f"{_pp_rate((v1.get('test') or {}).get('rate'))} < 对照 "
                        f"{v1.get('ctrl', {}).get('n')} / "
                        f"{_pp_rate((v1.get('ctrl') or {}).get('rate'))}"),
            "unverifiable": (f"**未能验证**（{v1.get('reason')}；test "
                             f"{(v1.get('test') or {}).get('n')} / "
                             f"{_pp_rate((v1.get('test') or {}).get('rate'))}｜对照 "
                             f"{(v1.get('ctrl') or {}).get('n')} / "
                             f"{_pp_rate((v1.get('ctrl') or {}).get('rate'))}）"),
        }.get(v1s, "—")
        lines.append(f"- **V1（预留不反向）**：{v1_txt}")
        if sel8:
            lines.append(
                f"- **V2（合并轴门，H∪H_E）**："
                f"{'PASS' if v2.get('passed') else 'FAIL'}——test {v2.get('testN')} / "
                f"{_pct(v2.get('testRate'))} 对对照 {v2.get('ctrlN')} / "
                f"{_pct(v2.get('ctrlRate'))}，差 {v2.get('gapPp')}pp，"
                f"同向 {v2.get('sameDays')} / 反向 {v2.get('oppositeDays')} / "
                f"可评日 {v2.get('evaluableDays')}")
            cells3 = {b: (v3.get(b) if isinstance(v3.get(b), (int, float)) else None)
                      for b in ("L5", "L4", "LOW")}
            checks3 = v3.get("checks") or {}
            bn3 = v3.get("bandEvaluableN") or {}
            lines.append(
                "- **V3（合并刻度门）**："
                f"{'PASS' if v3.get('passed') else 'FAIL'}——"
                + "｜".join(f"{b} {_pp_rate(cells3.get(b))}（可评 {bn3.get(b)}）"
                            for b in ("L5", "L4", "LOW"))
                + f"｜带门 L5≥65={checks3.get('L5geMin')} / "
                f"L4 35–65={checks3.get('L4inBand')} / "
                f"LOW<15={checks3.get('LOWltMax')} / 各格可评 n≥{GATE_MIN_N_AXIS}="
                f"{checks3.get('bandNEvaluable')}｜留一日 Brier 候选 "
                f"{v3.get('brierM5')} vs 现行 {v3.get('brierM4')}"
                f"（{v3.get('brierRows')} 行，仅可判档行）")
        else:
            lines.append("- V2 / V3：无选定候选，不评")
        lines.append(f"- **总判定：{exp.get('conclusion') or '—'}**")
        lines.append("")
        lines.append("### ⑧-4 其余候选轴在 H_E 上的分桶（披露，不评门）")
        lines.append("")
        disc = exp.get("axisDisclosure") or {}
        lines.append("| 轴 | test n / 封板率 | 对照 n / 封板率 | 不可考 n |")
        lines.append("|---|---|---|---|")
        for ax in axes8:
            d8 = disc.get(ax.get("code")) or {}
            t8, c8 = d8.get("test") or {}, d8.get("ctrl") or {}
            mark = "（C*）" if ax.get("code") == sel8 else ""
            lines.append(f"| {ax.get('code')} {ax.get('name')}{mark} | "
                         f"{t8.get('n')} / {_pp_rate(t8.get('rate'))} | "
                         f"{c8.get('n')} / {_pp_rate(c8.get('rate'))} | "
                         f"{d8.get('unknownN')} |")
    lines.append("")
    lines.append("## 附 收盘链封板家数对照（重建受限，仅供参考，不进切换结论）")
    lines.append("")
    lines.append("> prevCount 列=legacy 与 master 昨封家数逐行不等的板块数"
                 "（显式键名统计）。")
    lines.append("")
    for row in out["sealed"]:
        v = row.get("validation") or {}
        agg = row.get("aggregate") or {}
        lines.append(f"- {row['date']}: 重建校验 {v.get('countMatch')}/{v.get('rows')}"
                     f"（rate={v.get('rate')}）| count 变 {agg.get('countChanged')} | "
                     f"prevCount 变 {agg.get('prevCountChanged')} | "
                     f"Δ分布 {json.dumps(agg.get('countDeltaHist') or {}, ensure_ascii=False)}")
    lines.append("")
    lines.append("## 判读要点")
    lines.append("")
    lines.append("- 节点翻转分两类：None↔unknown 为可考性语义差（master 未解析板块"
                 "→不可判；解析后判据不命中→未命中），不是判据反转；真判据翻转逐日"
                 "列出，其板块即 master 成员口径改变判据输入的板块，切换前逐条"
                 "复核其 basis。")
    lines.append("- 跟风轴以 0 只 vs ≥1 只为轴：带内微调（同带值变）不改变轴语义。")
    lines.append("- 龙头档分桶的 master/legacy 双列读数差异即成员口径差异的结局面"
                 "投影；桶间封板率/炸板率的方向性对照以合同 §11 的门形式另行裁决。")
    lines.append("- ⑥ 板块日结局表与 ④ M5 门旗以 master 列为判定口径、legacy 列并列"
                 "披露；门阈值固定，结果不过门如实披露。")
    lines.append("- 收盘链家数对照的 legacy 重建校验率低（收盘链池为 space_mode+3日池"
                 "语义，未逐字重建），本表只作参考；消费链切换时以生产链同源重算为准，"
                 "dry-run 回放报告随消费链切换另行出具。")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sector_master_reevidence",
                                     description="板块主数据证据重算（只读）")
    parser.add_argument("--dates", default=None, help="逗号分隔日期；缺省=节点档日期∩快照窗口")
    parser.add_argument("--tag", default=None,
                        help="产物文件名后缀（如 a2）；不传=默认名，既有报告不被本参数覆盖")
    args = parser.parse_args(argv)
    from backend.data.repositories.repository_factory import get_runtime_mongodb_database
    dates = ([d.strip() for d in args.dates.split(",") if d.strip()]
             if args.dates else None)
    out = reevidence(get_runtime_mongodb_database(), dates)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    if not out.get("ok"):
        # 入口拦停（对照两侧同源等）：原因打到 stdout，不落产物、不覆盖既有报告
        print(f"reevidence 未执行：{out.get('reason')}")
        return 1
    suffix = f"-{args.tag}" if args.tag else ""
    _BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    json_path = _BACKUP_DIR / f"reevidence-{_date.today().isoformat()}{suffix}.json"
    json_path.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str),
                         encoding="utf-8")
    report = render_report(out)
    report_path = _DOCS_DIR / f"sector-master-reevidence-{_date.today().isoformat()}{suffix}.md"
    report_path.write_text(report, encoding="utf-8")
    print(f"json -> {json_path}")
    print(f"report -> {report_path}")
    for row in out["auction"]:
        agg = row.get("aggregate")
        if agg:
            print(row["date"], "|", _fmt_aggregate(agg))
    for row in out["follow"]:
        agg = row.get("aggregate")
        if agg and agg.get("leaders"):
            print(row["date"], "| follow", json.dumps(agg, ensure_ascii=False))
    gates = ((out.get("leader") or {}).get("gates") or {})
    for name in ("E1", "A1", "A2", "S"):
        g = gates.get(name)
        if g:
            print(f"gate {name} (master): {'PASS' if g.get('passed') else 'FAIL'}")
    ba7 = ((out.get("leader") or {}).get("buyableAxes") or {})
    if ba7:
        ov = ba7.get("overall") or {}
        print("buyableAxes 总判定: "
              + ("存在轴门与 S 门同时通过的候选: " + "、".join(ov.get("axes") or [])
                 if ov.get("anyPassed") else "可买人群刻度无法钉版"))
    exp8 = ((out.get("leader") or {}).get("expansion") or {})
    if exp8:
        he8 = (exp8.get("sample") or {}).get("heRows")
        print(f"expansion: H_E {he8} 行｜结论: "
              + str(exp8.get("conclusion") or exp8.get("reason") or "—"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
