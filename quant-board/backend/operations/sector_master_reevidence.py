# -*- coding: utf-8 -*-
"""板块主数据证据重算（只读）：证据链在 master 成员口径上重算并与 legacy 对照。

只换成员源，其余原料（竞价涨幅、昨日封板池、T-1 行、试盘行）逐键相同，差异全部
来自成员口径：①跟风轴（试盘池同板跟风 0 只 vs ≥1 只）；②竞价承接五态与
n0a/promA/firstA；③竞价节点判据（classify_auction_board_day 逐字重判）；
④龙头档封板率/炸板率分桶（零承接/龙一续板两读数，已结算档 × vA11 高位区，
master 与 legacy 双口径并列）；⑤冲突板块候选成员口径诊断（粗桶/映射并集/
KPL 同名题材三候选集逐板块-日 n1/n0a/承接，仅诊断不挑选主源）。另附收盘链
封板家数对照（legacy 侧先按同原料重建并与档内值校验，校验通过才出对照）。
试盘行经共享读 helper（load_trial_rows）读取：冻结档缺席的日期会按该 helper 的
幂等规则补写试盘冻结缓存（kpl_auction_trial_frozen），除此之外不写任何集合。
输出 JSON 落 data/backups/sector_master/，报告 md 落 docs/hotlist-jev/。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date as _date
from pathlib import Path
from typing import Any

from backend.analysis.theme import sector_master_rules as rules

_BACKUP_DIR = Path(__file__).resolve().parents[2] / "data" / "backups" / "sector_master"
_DOCS_DIR = Path(__file__).resolve().parents[2] / "docs" / "hotlist-jev"

_AUCTION_READ_KEYS = ("node", "cont", "n0a", "n0aRaw", "promA", "firstA",
                      "memberN", "knownN")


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


def _evidence_leader(db: Any, dates: list[str]) -> dict:
    """龙头档封板率/炸板率分桶（§11 第二条证据）：已结算龙头档 × vA11 高位区
    （M4 L4+L5）× 板块节点读数分桶，master 成员口径与 legacy 粗桶口径并列。
    封板结局=hotlist_jev_auction_leader_labels 的结算字段；炸板=kpl_daban_pool
    zb_items（经 diagnose 只读 helper）；样本装配（M4 特征）沿用其只读装配链，
    零 jev 零写库零外呼。"""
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
            rows.append({"date": date, "code": f.get("code"),
                         "board": f.get("board"),
                         "outcome": f.get("outcome"), "broke": f.get("broke"),
                         "legacyBucket": _leader_bucket(legacy),
                         "masterBucket": _leader_bucket(master)})
    out["rows"] = rows
    out["dates"] = sorted(by_date)
    out["aggregate"] = _aggregate_leader_buckets(rows)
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
                "leader": {}, "candidates": {}}
    node_dates = sorted({str(d.get("tradingDate"))
                         for d in db["hotlist_jev_sector_nodes"].find({}, {"tradingDate": 1})
                         if d.get("tradingDate")})
    from backend.services.theme.sector_master.resolver import snapshot_for
    if not dates:
        dates = [d for d in node_dates if snapshot_for(d, db, allow_lazy=False) is not None]
    sealed = _sealed_sets(db, dates)
    out: dict[str, Any] = {"ok": True, "dates": [], "auction": [], "follow": [],
                           "sealed": [], "leader": {}, "candidates": {}}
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
        out["leader"] = _evidence_leader(db, dates)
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
    lines.append("- 收盘链家数对照的 legacy 重建校验率低（收盘链池为 space_mode+3日池"
                 "语义，未逐字重建），本表只作参考；消费链切换时以生产链同源重算为准，"
                 "dry-run 回放报告随消费链切换另行出具。")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sector_master_reevidence",
                                     description="板块主数据证据重算（只读）")
    parser.add_argument("--dates", default=None, help="逗号分隔日期；缺省=节点档日期∩快照窗口")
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
    _BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    json_path = _BACKUP_DIR / f"reevidence-{_date.today().isoformat()}.json"
    json_path.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str),
                         encoding="utf-8")
    report = render_report(out)
    report_path = _DOCS_DIR / f"sector-master-reevidence-{_date.today().isoformat()}.md"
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
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
