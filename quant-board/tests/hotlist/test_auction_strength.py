# -*- coding: utf-8 -*-
"""竞价试盘强度第三源（auction_strength）测试（TDD 先红后绿；零 jev 零网络零生产写）。

覆盖（预登记 auction-leader-trial-strength-source-preregistration-20261115）：
- 纯函数：board_amt 求和（缺值按 0）、boardOpenMean 聚合、fnum；
- mbl_in_pool 在池谓词与 peak_ratio 排序键边界；
- trial_strength_roster：root 映射全链（direct>bridge>hist）→ 门链
  （ST×在池×板块均值×帧指纹硬剔六条）→
  peakRatio 升序每板前三；
- 软上限/中热额档硬门均拆除（2026-11-28/2026-11-30 裁决）；
  fail-visible（trial 缺→整源缺席不阻断、未映射排除、无合格→0）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.analysis.hotlist import auction_strength as AS
from backend.services.jev import jiuyan_board, jiuyan_industry_root

DATE = "2026-11-13"


class FakeCol:
    def __init__(self):
        self.docs: dict[str, dict] = {}

    def replace_one(self, flt, doc, upsert=False):
        self.docs[flt["_id"]] = dict(doc)

    def find(self, query=None, projection=None):
        out = []
        for d in self.docs.values():
            ok = True
            for k, v in (query or {}).items():
                val = d.get(k)
                if isinstance(v, dict):
                    if "$gt" in v and not (val is not None and val > v["$gt"]):
                        ok = False
                    if "$gte" in v and not (val is not None and val >= v["$gte"]):
                        ok = False
                    if "$lte" in v and not (val is not None and val <= v["$lte"]):
                        ok = False
                    if "$in" in v and val not in v["$in"]:
                        ok = False
                elif val != v:
                    ok = False
            if ok:
                out.append(dict(d))
        return out

    def find_one(self, query=None, projection=None, **kw):
        for d in self.find(query):
            return d
        return None


class FakeDb:
    def __init__(self):
        self.cols: dict[str, FakeCol] = {}

    def __getitem__(self, name):
        return self.cols.setdefault(name, FakeCol())


@pytest.fixture(autouse=True)
def _reset_board_caches():
    """进程内索引/桥缓存随进程存活：换假库前后一律清（jiuyan_board 同规）。"""
    jiuyan_board.reset_jiuyan_board_cache()
    jiuyan_industry_root.reset_jiuyan_industry_root_cache()
    yield
    jiuyan_board.reset_jiuyan_board_cache()
    jiuyan_industry_root.reset_jiuyan_industry_root_cache()


def _seed_tree(db, board, codes):
    db["jiuyan_industry_stocks"].docs[f"node:{board}"] = {
        "_id": f"node:{board}", "name": board, "stockN": len(codes),
        "batchDate": "2026-10-25", "stocks": [{"code": c} for c in codes]}


# ── 纯函数：fnum ──────────────────────────────────────────────

def test_fnum():
    assert AS.fnum("12.5") == 12.5
    assert AS.fnum(None) is None
    assert AS.fnum("abc") is None


def test_fnum_non_finite_to_none():
    """NaN/Inf 非有限值 → None（防板额污染与误纳入）。"""
    assert AS.fnum(float("nan")) is None
    assert AS.fnum(float("inf")) is None
    assert AS.fnum("-inf") is None
    assert AS.fnum("nan") is None


# ── roster：第三源选龙资格链 ─────────────────────────────

def _crow(code, tag="absorb", board=None, **kw):
    """候选行夹具：kw 覆写任意字段。默认值满足门链：
    pct0925=6.0 + jj_amount=1e8 + 在池至撮合。
    lock：pct0925=10.0+大委买额；flee：pct0925=-8.2（均值门下也挡外）；
    none：pct0925 缺位。tag 仅夹具变体标记，不参与判据。"""
    base = {"max_amount": 5.8e7, "last_amount": 6.0e7, "pct0925": 6.0,
            "jj_amount": 1e8, "percent": 5.0,
            # 开盘涨幅来源默认 mbl_terminal；来源专项测试用 kw 覆写 tencent_open
            "open0925Src": "mbl_terminal",
            # §22 在池门默认在池至撮合；掉池专项用 kw 覆写早退时刻
            "end_time": "09:25:00"}
    if tag == "lock":
        base.update(pct0925=10.0, last_amount=2.3e8)
    elif tag == "flee":
        base.update(pct0925=-8.2, last_amount=1.8e7)
    elif tag == "none":
        base.pop("pct0925")
    base.update(kw)
    return {"code": code, "bk_name": board or (code + "板"), **base}


def _form_fixture(db, spec):
    """spec = [(code, tag, board_root, kw?)]：种树（同板聚合一次 seed，防覆盖）
    + 候选行一次成型。"""
    by_board: dict[str, list[str]] = {}
    rows = {}
    for code, tag, root, *kw in spec:
        by_board.setdefault(root, []).append(code)
        rows[code] = _crow(code, tag, **(kw[0] if kw else {}))
    for root, codes in by_board.items():
        _seed_tree(db, root, codes)
    return rows


def test_roster_absorb_and_lock_selected():
    """门链：均值门+peakRatio 板内 top3 排序选股（lock/flee/none 不挡，
    排名靠 peakRatio）。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600101", "absorb", "机器人"),
        ("600100", "lock", "机器人", {"max_amount": 2.9e7}),   # ratio 344.8 排前
        ("600102", "flee", "机器人"),
        ("600103", "none", "机器人", {"max_amount": 1e9}),     # ratio 10 板内第4 cap
        ("600104", "absorb", "国产算力", {"pct0925": 2.5}),
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows)
    # 升序（裁决③）：600103(10) 板内第1、600100(344.8) 板内第4 被 cap
    assert state["selectedN"] == 4 and state["perBoardCappedN"] == 1
    assert out[0]["code"] == "600103" and out[0]["trialStrength"]["peakRatio"] == 10.0


def test_roster_state_bson_encodable_no_none_key():
    """根因回归：退役 formTags 聚合曾以 None 为键→整份龙头档 replace_one 被 BSON
    拒写（晨间全量派生链 9 龙头零写入真凶；FakeDb 不做 BSON 编码故旧测试漏网）。
    formTags 聚合已删（零生产消费）；state 须可 bson.encode（文档键全字符串）。"""
    import bson
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600101", "absorb", "机器人"),
        ("600103", "none", "机器人", {"max_amount": 1e9}),
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert "formTags" not in state   # 退役聚合计数已删（红线 1/2）
    bson.encode(state)   # None 键在此抛 InvalidDocument——零写入真凶的精确守卫


def test_roster_sorted_by_peak_ratio():
    """排序键：peakRatio=竞价成交额/峰值额×100 升序（板内 top3）。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600101", "absorb", "机器人", {"max_amount": 5.8e7}),  # ratio 172.4
        ("600100", "absorb", "机器人", {"max_amount": 2.9e7}),  # ratio 344.8
        ("600103", "absorb", "机器人", {"max_amount": 1.45e7}), # ratio 689.7 垫底
        ("600102", "lock", "机器人", {"max_amount": 1e9}),      # ratio 10 最前
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert [r["code"] for r in out] == ["600102", "600101", "600100"]  # 升序 top3
    assert state["perBoardCappedN"] == 1   # 600103(689.7) 板内第4 cap
    assert out[0]["trialStrength"]["peakRatio"] == 10.0


def test_roster_no_global_cap_per_board_top3_only():
    """全局软上限已拆除（2026-11-28 裁决）：出榜=每板前三之和，无 cap/truncatedN。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600101", "absorb", "机器人", {"max_amount": 5.8e7}),
        ("600100", "absorb", "机器人", {"max_amount": 2.9e7}),
        ("600102", "absorb", "机器人", {"max_amount": 1e9}),   # ratio 10 最前
        ("600103", "absorb", "机器人", {"max_amount": 1.45e7}),  # 板内第 4 被 top3 挡
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert [r["code"] for r in out] == ["600102", "600101", "600100"]
    assert "cap" not in state and "truncatedN" not in state


def test_roster_empty_trial_absent():
    db = FakeDb()
    out, state = AS.trial_strength_roster(db, DATE, {})
    assert out == [] and state["state"] == "absent"
    assert state["reason"] == "no_trial_rows"
    assert state["selectedN"] == 0 and state["mappedN"] == 0
    out2, state2 = AS.trial_strength_roster(db, DATE, None)
    assert out2 == [] and state2["state"] == "absent"


def test_roster_no_qualified_not_error():
    db = FakeDb()
    _seed_tree(db, "冷板", ["600300"])
    out, state = AS.trial_strength_roster(db, DATE, {"600300": _crow("600300", "none")})
    assert out == [] and state["state"] == "ok"
    # none 夹具=终值缺位 → 判据不可判（fail-visible 语义，非门挡外）
    assert state["selectedN"] == 0 and state["reason"] == "jj_undecidable_no_terminal"
    assert state["mappedN"] == 1


def test_roster_retired_tier_params_ignored():
    """退役参数 tier/max_per_board 兼容保留：传旧值不炸、不影响判据。"""
    db = FakeDb()
    rows = _form_fixture(db, [("600100", "absorb", "机器人", {"jj_amount": 3e8})])
    out, _ = AS.trial_strength_roster(db, DATE, rows, tier="strict", max_per_board=3)
    assert [r["code"] for r in out] == ["600100"]


def test_roster_no_board_amount_tier_gate():
    """中热额档硬门已拆除（2026-11-30 用户裁决：3 万亿量能市场板块 Σjj 普遍
    破 5 亿，[1e8,5e8) 上界把真实主线板整板挡外）：高热板（Σ≥5e8）与低热板
    （Σ<1e8）均按均值门+帧层正常出榜，板块热度仅 boardAmount 披露不设门。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        # 高热主线板：Σ=3×2e8=6e8（旧门 ≥5e8 整板挡外）
        ("600100", "absorb", "算力", {"jj_amount": 2e8, "max_amount": 5.8e8}),
        ("600101", "absorb", "算力", {"jj_amount": 2e8, "max_amount": 4e8}),
        ("600102", "absorb", "算力", {"jj_amount": 2e8, "max_amount": 6e8}),
        # 低热小板：Σ=5e7（旧门 <1e8 挡外）
        ("600200", "absorb", "固态电池", {"jj_amount": 5e7, "max_amount": 1e8}),
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows)
    # 全局升序：600102(33.3)<600100(34.5)<600101(50)<600200(50)（tie→code 序）
    assert [o["code"] for o in out] == ["600102", "600100", "600101", "600200"]
    assert "hotTierFilteredN" not in state
    # 固态电池树 root 归一=电池产业链；热度仅披露（高热 6e8 / 低热 5e7 同榜）
    assert state["boardAmount"]["算力"] == 6e8
    assert state["boardAmount"]["电池产业链"] == 5e7


def test_roster_bridge_mapping():
    db = FakeDb()
    # 产业树节点存在（供 inds）但试盘股未收录 → bk_name 治理桥 → root 对照归一
    _seed_tree(db, "机器人产业", ["600001"])
    db["theme_industry_mapping"].docs["机器人概念"] = {
        "_id": "机器人概念", "industryNames": ["机器人产业"]}
    db["jiuyan_industry_root_mapping"].docs["机器人产业"] = {
        "_id": "机器人产业", "rootName": "机器人"}
    rows = {"601000": _crow("601000", "absorb", bk_name="机器人概念"),
            "601001": _crow("601001", "absorb", bk_name="机器人概念",
                            max_amount=2.9e7)}   # ratio 344.8>172.4
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert state["mappedN"] == 2 and state["unmappedN"] == 0
    assert [(r["code"], r["board"], r["trialStrength"]["rank"]) for r in out] == [
        ("601000", "机器人", 1), ("601001", "机器人", 2)]   # peakRatio 升序


def test_roster_hist_fallback_mapping():
    db = FakeDb()
    db["jiuyan_action"].docs["2026-11-12:final"] = {
        "_id": "2026-11-12:final", "tradingDate": "2026-11-12",
        "fields": [{"name": "机器人", "stocks": [{"code": "602000"}]}]}
    rows = {"602000": _crow("602000", "absorb", jj_amount=3e8)}
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert state["mappedN"] == 1 and state["unmappedN"] == 0
    assert out[0]["board"] == "机器人" and out[0]["trialStrength"]["rank"] == 1


def test_roster_names_joined_from_stock_names():
    db = FakeDb()
    _seed_tree(db, "机器人", ["600100"])
    db["stock_names"].docs["600100"] = {"code": "600100", "name": "甲"}
    out, _ = AS.trial_strength_roster(db, DATE, {"600100": _crow("600100", "absorb", jj_amount=3e8)})
    assert out[0]["name"] == "甲"


def test_assign_root_boards_hist_no_cross_date_overwrite():
    """跨日覆盖 bug 回归（2026-11-15 验收发现）：hist 不得覆盖已有桥归属的行。"""
    db = FakeDb()
    db["jiuyan_action"].docs["2026-11-12:final"] = {
        "_id": "2026-11-12:final", "tradingDate": "2026-11-12",
        "fields": [{"name": "历史板", "stocks": [{"code": "603039"}]}]}
    db["theme_industry_mapping"].docs["测试桥"] = {
        "_id": "测试桥", "industryNames": ["桥板"]}
    rows = [
        {"code": "603039", "bk_name": "测试桥(5)"},   # 桥命中 → 桥板
        {"code": "603039", "bk_name": "军工"},          # 桥 miss → hist 历史板
        {"code": "603039"},                              # 无 bk → hist 历史板
    ]
    AS.assign_root_boards(rows, db)
    assert [r["board"] for r in rows] == ["桥板", "历史板", "历史板"]


def test_roster_st_filtered_20261121():
    """ST 过滤：ST 股出榜前剔除 stFilteredN 计数披露；对照非 ST 股入选。"""
    db = FakeDb()
    _seed_tree(db, "机器人", ["600100", "600101"])
    db["stock_names"].docs["600100"] = {"code": "600100", "name": "*ST香雪"}
    db["stock_names"].docs["600101"] = {"code": "600101", "name": "盛剑科技"}
    rows = {"600100": _crow("600100", "lock"),          # ST → 剔除（先于门链）
            "600101": _crow("600101", "absorb")}        # 非ST → 入门链
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert [r["code"] for r in out] == ["600101"]
    assert state["stFilteredN"] == 1


def test_roster_bridge_degraded_fail_visible(monkeypatch):
    """桥原料源失败（stock_names 读失败 → ST 补正空转）→ state.bridgeDegraded 留痕，
    选龙不阻断（§4.0 部分失败暴露）。"""
    db = FakeDb()
    _seed_tree(db, "机器人", ["600100", "600101"])
    real = jiuyan_board._bridge_maps

    def degraded(db_):
        out = real(db_)
        return {**out, "names": {},
                "sourceErrors": {"stock_names": "stock_names:RuntimeError"}}

    monkeypatch.setattr(jiuyan_board, "_bridge_maps", degraded)
    rows = {"600100": _crow("600100", "absorb"),
            "600101": _crow("600101", "absorb", pct0925=7.0)}
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert state["bridgeDegraded"] == {"stock_names": "stock_names:RuntimeError"}
    assert state["selectedN"] == 2
    assert all(r["name"] is None for r in out)   # 名称缺位缺位披露（不阻断）


def test_roster_retired_params_ignored():
    """退役参数（max_per_board/tier）保留兼容忽略，不影响出榜。"""
    db = FakeDb()
    rows = _form_fixture(db, [("600100", "absorb", "机器人"),
                              ("600101", "absorb", "机器人", {"pct0925": 7.0})])
    out, state = AS.trial_strength_roster(db, DATE, rows, max_per_board=1, tier="x")
    assert len(out) == 2 and state["selectedN"] == 2


def test_roster_nan_row_excluded_not_misincluded():
    """NaN 终值 → 不进板块均值聚合，排序不受影响照常入选。"""
    db = FakeDb()
    _seed_tree(db, "机器人", ["600100", "600101", "600102"])
    rows = {"600100": _crow("600100", "absorb"),
            "600101": _crow("600101", "absorb", max_amount=2.9e7),  # ratio 排前
            "600102": _crow("600102", "absorb", pct0925=float("nan"))}
    out, state = AS.trial_strength_roster(db, DATE, rows)
    # 升序 3 股板全入（无 cap）：600101(344.8) 垫底末位
    assert [r["code"] for r in out] == ["600100", "600102", "600101"]
    nan_row = [r for r in out if r["code"] == "600102"][0]["trialStrength"]
    assert nan_row["peakRatio"] == 172.41


# ── 分层出榜（2026-11-20 任务 C）：终值口径/过程口径 ──────────────────────

def test_roster_terminal_caliber_universe():
    """终值口径榜：宇宙=pct0925 在场子集（MBL 覆盖 + 腾讯补源）；掉池股由在池门判。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600100", "absorb", "机器人"),                                  # 有终值 → 板块均值合格
        ("600101", "absorb", "机器人", {"pct0925": None}),              # 无终值 → 缺位挡外
        ("600102", "lock", "国产算力", {"jj_amount": 3e8}),              # 拢合涨停：涨幅不参与判据，照常入宇宙
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows, caliber="terminal")
    assert state["caliber"] == "terminal"
    assert state["terminalUniverseN"] == 2 and state["terminalExcludedN"] == 1
    # 甜区门退役：600102 lock 照常入选；peakRatio 升序 600100(172)<600102(517)
    assert [r["code"] for r in out] == ["600100", "600102"]
    assert out[0]["trialStrength"]["peakRatio"] == 172.41   # 升序
    assert all(r["trialStrength"]["caliber"] == "terminal" for r in out)


def test_roster_process_no_terminal_undecidable():
    """硬闸门 process 口径（终值未到）→ 判据不可判 → 0 候选 +
    reason=jj_undecidable_no_terminal（判据需要终值，fail-visible 不伪装）。"""
    db = FakeDb()
    rows = _form_fixture(db, [("600100", "absorb", "机器人", {"pct0925": None}),
                              ("600101", "lock", "机器人", {"pct0925": None})])
    out, state = AS.trial_strength_roster(db, DATE, rows)   # 默认 process
    assert out == []
    assert state["terminalAbsentN"] == 2
    assert state["reason"] == "jj_undecidable_no_terminal"


def test_roster_terminal_no_covered_absent():
    db = FakeDb()
    rows = _form_fixture(db, [("600100", "absorb", "机器人", {"pct0925": None})])
    out, state = AS.trial_strength_roster(db, DATE, rows, caliber="terminal")
    assert out == [] and state["state"] == "absent"
    assert state["reason"] == "no_terminal_covered_rows"


def test_roster_bad_caliber_raises():
    with pytest.raises(ValueError):
        AS.trial_strength_roster(FakeDb(), DATE, {}, caliber="bogus")


# ── 在池门（§22）与开盘涨幅来源披露 ─────────────────────────────

def test_roster_source_gate_removed_tencent_enters():
    """MBL 终值门拆（2026-11-26 裁决）：腾讯补源股同链入资格门，不设来源门；
    open0925Src 逐行披露保留（fail-visible）。src/pct0925 缺位行由口径宇宙挡外
    （terminal caliber terminalExcludedN 披露，缺≠挡不可混）。"""
    db = FakeDb()
    _seed_tree(db, "机器人", ["600100", "600101", "600102"])
    rows = {
        "600100": _crow("600100", "absorb"),
        "600101": _crow("600101", "absorb", open0925Src="tencent_open"),   # 补源
        "600102": _crow("600102", "absorb", open0925Src=None, pct0925=None),  # 双缺位
    }
    out, state = AS.trial_strength_roster(db, DATE, rows, caliber="terminal")
    assert [o["code"] for o in out] == ["600100", "600101"]   # 升序 tie→code 序
    by_code = {o["code"]: o["trialStrength"] for o in out}
    assert by_code["600100"]["open0925Src"] == "mbl_terminal"
    assert by_code["600101"]["open0925Src"] == "tencent_open"
    assert "mblGateFilteredN" not in state
    assert state["terminalUniverseN"] == 2 and state["terminalExcludedN"] == 1


def test_pool_gate_blocks_dropped_mbl_row():
    """§22（2026-11-24 用户裁决，001266 反例）：掉池但 App 同屏收录
    （mbl_terminal 早退值）也挡外——end_time≥09:25 在池门与 §2 回测宇宙/
    relay 在池过滤同口径；poolGateFilteredN 独立计数披露。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600200", "absorb", "机器人", {"end_time": "09:19:16"}),
        ("600201", "absorb", "机器人", {"end_time": "09:19:16",
                                        "open0925Src": "tencent_open"}),
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert out == []
    assert state["poolGateFilteredN"] == 2    # 掉池挡（含补源股，来源不设门）


def test_pool_gate_missing_end_time_blocks():
    """§22：end_time 缺位=在池不可证→挡外+计数（fail-visible 不默认在池）；
    非规范串（非补零 HH:MM:SS）同挡外（review P2：防 "9:25:00" 字典序误放行）。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600200", "absorb", "机器人", {"end_time": None}),
        ("600202", "absorb", "机器人", {"end_time": "9:25:00"}),   # 非规范串
        ("600201", "absorb", "机器人"),
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert [o["code"] for o in out] == ["600201"]
    assert state["poolGateFilteredN"] == 2
    assert out[0]["trialStrength"]["endTime"] == "09:25:00"


def test_amount_floor_gate_removed_jj_zero_and_undecidable():
    """金额地板 jj≥3e7 门已拆（2026-11-30 裁决）：薄单/盲带不再一刀切挡外；
    ①jj≤0 排单组回归帧层挡外；jj 缺额不经门、由排序键不可判挡外
    （peakRatioUndecidableN，fail-visible 保留）。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        # 001266 11-24 反例缩微：f4=0.855 盲带+jj 125.8万——§22 靠地板挡外，
        # 地板拆除+⑥(f4<0.7 才剔)不命中 → 重新可入榜（裁决接受面）
        ("001266", "absorb", "机器人", {"jj_amount": 1.258e6,
                                        "peakFrame": {"f1": 98.9, "f2": None,
                                                      "f3": 0.0, "f4": 0.855,
                                                      "f5": 1.06}}),
        ("600100", "lock", "机器人", {"jj_amount": 0}),          # 排单组→①挡外
        ("600101", "absorb", "机器人", {"jj_amount": 2e7}),      # 薄单无帧→放行
        ("600102", "absorb", "机器人", {"jj_amount": None}),     # 缺额→排序不可判
        ("600103", "absorb", "机器人", {"jj_amount": 3e7}),      # 原地板边界→放行
        ("600104", "absorb", "机器人", {"jj_amount": 1e8}),
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows)
    # peakRatio 升序：001266(2.2)<600101(34.5)<600103(51.7)<600104(172.4 板内第4 cap)
    assert [o["code"] for o in out] == ["001266", "600101", "600103"]
    assert state["perBoardCappedN"] == 1
    assert state["frameGateHits"] == {"jj_zero": 1}
    assert state["peakRatioUndecidableN"] == 1
    assert "amountFloorHits" not in state and "amountFloorFilteredN" not in state
    assert "amountFloorMissingN" not in state


def test_pool_gate_no_count_when_all_in_pool():
    """全员在池：门禁零介入，无 poolGateFilteredN/mblGateFilteredN 键（不加无值噪音）。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600300", "absorb", "机器人"),
        ("600301", "absorb", "机器人", {"pct0925": 7.0}),
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert len(out) == 2 and "mblGateFilteredN" not in state
    assert "poolGateFilteredN" not in state
    assert all(o["trialStrength"]["open0925Src"] == "mbl_terminal" for o in out)


# ── 板块开盘涨幅均值门（2026-11-21 用户裁决：环境门简化版）───────────────

def test_board_open_mean_gate_blocks_weak_board():
    """板块开盘涨幅均值≤0 → 形态合格+在池也挡外；均值含板块全体成员
    （flee 行拉低均值=板块整体开盘弱语义），计数披露。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600100", "absorb", "机器人", {"pct0925": 2.0}),
        ("600101", "flee", "机器人", {"pct0925": -8.2}),   # 成员拉低均值→-3.1
        ("600102", "absorb", "算力", {"pct0925": 6.0, "jj_amount": 3e8}),  # 均值 6.0 过
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert [o["code"] for o in out] == ["600102"]
    assert state["boardGateFilteredN"] == 2   # 600100+600101 挡外统计=mbl 后全集
    assert state["boardOpenMean"]["机器人"] == -3.1
    assert out[0]["trialStrength"]["boardOpenMean"] == 6.0


def test_board_open_mean_gate_missing_not_faked_negative():
    """板块无有效终值 → 均值缺（不伪装负值），挡外+计数；boardOpenMean
    无该板块键（fail-visible 缺与负可区分）。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600200", "absorb", "机器人", {"pct0925": 6.0, "jj_amount": 3e8}),
        ("600201", "none", "机器人", {"pct0925": None}),   # 缺值不计入
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows)
    # 缺终值行不进均值（6.0 非 (6+0)/2），peakRatio 照排：升序 600201(172)<600200(517)
    assert [o["code"] for o in out] == ["600201", "600200"]
    assert state["boardOpenMean"]["机器人"] == 6.0   # 非 (6+0)/2
    assert "boardGateFilteredN" not in state


def test_board_open_mean_gate_boundary_zero_blocks():
    """均值恰 0 不满足 >0 → 挡外（边界）。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600300", "absorb", "机器人", {"pct0925": 2.0}),
        ("600301", "flee", "机器人", {"pct0925": -2.0}),   # 均值恰 0
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert out == []
    assert state["boardGateFilteredN"] == 2   # 挡外统计=mbl 后全集（含 flee 行）
    assert state["boardOpenMean"]["机器人"] == 0.0


def test_board_gate_multi_membership_any_positive():
    """裁决 B：多归属任一板块均值>0 即过——弱产业树板+强打标组背书→过。"""
    from backend.operations.jiuyan_store import COLLECTION_ACTION, action_doc_id
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600100", "absorb", "算力", {"pct0925": 2.0}),    # 产业树=算力（弱）
        ("600101", "flee", "算力", {"pct0925": -8.2}),
        ("600102", "absorb", "国产算力", {"pct0925": 6.0}),  # 产业树=国产算力（别名归一算力）+打标组成员
    ])
    # 600100 同时入当日打标分组「国产算力」（多归属背书）
    db[COLLECTION_ACTION].docs[action_doc_id(DATE, "final")] = {
        "_id": action_doc_id(DATE, "final"), "tradingDate": DATE,
        "fields": [{"name": "国产算力", "stocks": [{"code": "600100"}, {"code": "600102"}]}]}
    out, state = AS.trial_strength_roster(db, DATE, rows)
    # 甜区门退役：600100（背书过均值门，ratio 172）与 600102 均入选
    assert [o["code"] for o in out] == ["600100", "600102"]  # ratio tie → code 序
    assert state["boardGateFilteredN"] == 1   # 600101 flee 被均值门挡（无背书）
    assert state["boardOpenMean"]["国产算力"] == 4.0   # (2+6)/2 多归属聚合（打标组）
    # 2026-11-26 用户裁决国产算力归一算力：产业树均值门并入 600102 → (2-8.2+6)/3
    assert state["boardOpenMean"]["算力"] == pytest.approx(-0.2 / 3, abs=1e-4)
    # 透传=最强背书板均值（600102 归属算力+国产算力，最强=国产算力 4.0）
    assert out[0]["trialStrength"]["boardOpenMean"] == 4.0


def test_board_gate_multi_membership_all_weak_blocks():
    """多归属全弱板 → 挡外（any 语义不放大通过率）。"""
    from backend.operations.jiuyan_store import COLLECTION_ACTION, action_doc_id
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600200", "absorb", "算力", {"pct0925": 2.0}),
        ("600201", "flee", "算力", {"pct0925": -8.2}),
        ("600202", "flee", "国产算力", {"pct0925": -9.0}),  # 打标组也弱
    ])
    db[COLLECTION_ACTION].docs[action_doc_id(DATE, "final")] = {
        "_id": action_doc_id(DATE, "final"), "tradingDate": DATE,
        "fields": [{"name": "国产算力", "stocks": [{"code": "600200"}, {"code": "600202"}]}]}
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert out == []                      # 算力 (2-8.2-9)/3≈-5.07（国产算力归一）/ 国产算力打标组 (2-9)/2=-3.5 全弱
    assert state["boardGateFilteredN"] == 3   # 挡外统计=mbl 后全集


# ── 帧指纹硬剔层（2026-11-21 §19 冰点 40 例用户裁决）──────────────────────

def test_roster_frame_gate_hard_filters_20261121():
    """§20 帧指纹硬剔六条原形（2026-11-30 裁决①排单组/⑥假吃穿回归帧层，
    金额地板门拆除）：①jj≤0/②平衡/③瞬崖/④后建板/⑤出货/⑥假吃穿全剔计数；
    peakFrame 缺不误剔。"""
    db = FakeDb()
    _seed_tree(db, "机器人", ["600100", "600101", "600102", "600103",
                              "600104", "600105", "600106", "600107"])
    rows = {
        # 排单组：jj=0（帧形态存在）→①
        "600100": _crow("600100", "lock", jj_amount=0,
                        peakFrame={"f1": 100.0, "f2": 30.0, "f3": None, "f4": None, "f5": 10.0}),
        # 挂吃平衡：f4=1.00（002420-11-20 锚）→②
        "600101": _crow("600101", "lock", jj_amount=5e7, peakFrame={"f1": 100.0, "f2": 96.0, "f3": 11.0, "f4": 1.0, "f5": 32.0}),
        # 瞬崖：f2=96 →③
        "600102": _crow("600102", "lock", jj_amount=5e7, peakFrame={"f1": 100.0, "f2": 96.0, "f3": None, "f4": 8.0, "f5": 30.0}),
        # 后建板：f1=1%（002420-11-19 锚）→④
        "600103": _crow("600103", "lock", jj_amount=5e7, peakFrame={"f1": 1.0, "f2": 12.0, "f3": 33.0, "f4": 22.9, "f5": None}),
        # 深低开出货：末 pct -8.2 + f4<0.7 →⑤
        "600104": _crow("600104", "flee", peakFrame={"f1": 100.0, "f2": 4.0, "f3": 56.0, "f4": 0.41, "f5": 614.0}),
        # 假吃穿：f4<0.7 但 jj<0.3 亿（002165 0.20 亿锚）→⑥
        "600105": _crow("600105", "absorb", jj_amount=2e7,
                        peakFrame={"f1": 100.0, "f2": 67.0, "f3": 48.0, "f4": 0.31, "f5": 58.0}),
        # 合格真旗：吃穿+成交额足（002771 锚 缩微）
        "600106": _crow("600106", "absorb", jj_amount=1.14e8, max_amount=5.81e8,
                        peakFrame={"f1": 100.0, "f2": 80.0, "f3": 54.0, "f4": 0.61, "f5": 89.0}),
        # peakFrame 缺（旧数据）→ 不误剔
        "600107": _crow("600107", "absorb", jj_amount=5e7),
    }
    out, state = AS.trial_strength_roster(db, DATE, rows)
    # 六条恢复 §20 原形：①⑥回归帧层（①先于②判定，jj=0 优先计数 jj_zero）
    assert state["frameGateHits"] == {"jj_zero": 1, "balanced": 1, "cliff": 1,
                                      "rebuilt": 1, "ship": 1, "thin_chi": 1}
    assert state["frameGateFilteredN"] == 6
    assert "amountFloorHits" not in state
    out_codes = [o["code"] for o in out]
    assert "600100" not in out_codes and "600101" not in out_codes
    assert "600102" not in out_codes and "600103" not in out_codes
    assert "600104" not in out_codes and "600105" not in out_codes
    assert "600106" in out_codes and "600107" in out_codes   # 真旗+缺帧不误剔
