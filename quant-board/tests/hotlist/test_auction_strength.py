# -*- coding: utf-8 -*-
"""竞价试盘强度第三源（auction_strength）测试（TDD 先红后绿；零 jev 零网络零生产写）。

覆盖（预登记 auction-leader-trial-strength-source-preregistration-20261115）：
- 纯函数：board_amt 求和（缺值按 0）、board_tier 五档边界、jj_ratio 分母、fnum；
- row_basis 单源（下沉）（limit/ST 探测/preseal）与 posture/tier_jj 边界；
- trial_strength_roster：root 映射全链（direct>bridge>hist）→ 严格筛
  （中热 2-5亿 × mid50_95 × 撤减）→ 每板 jj_ratio 降序前三；
- 软上限截断记账；fail-visible（trial 缺→整源缺席不阻断、未映射排除、无合格→0）。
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


def _row(jj_percent=7.0, jj_amount=3e7, first=1e7, last=5e6, **kw):
    # 2026-11-20 裁决：roster 强度输入=窗内竞价观测涨幅（percent 末帧）；
    # 夹具参数名沿用历史 jj_percent，值同喂 percent（观测）与 jj_percent（开盘
    # 涨幅语义独立，roster 不再读）；kw 可覆写构造「观测≠开盘」分离场景。
    r = {"percent": jj_percent, "jj_percent": jj_percent, "jj_amount": jj_amount,
         "first_amount": first, "last_amount": last,
         "start_time": "09:15:00", "end_time": "09:20:11"}
    if jj_percent is None:
        r.pop("jj_percent")
        r.pop("percent")
    if first is None:
        r.pop("first_amount")
    if last is None:
        r.pop("last_amount")
    r.update(kw)
    return r


# ── 纯函数：fnum / row_basis ─────────────────────────────────────────────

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


def test_row_basis_st_probe_and_preseal():
    b = AS.row_basis("600100", {"pre_percent": 10.0})
    assert b["limit"] == 10.0 and b["preseal"] is True
    b = AS.row_basis("600100", {"pre_percent": 5.0})   # ST 探测（昨涨停 5% 板）
    assert b["limit"] == 5.0 and b["preseal"] is True
    b = AS.row_basis("300100", {})
    assert b["limit"] == 20.0 and b["preseal"] is False
    b = AS.row_basis("600100", {"pre_percent": 3.0})
    assert b["limit"] == 10.0 and b["preseal"] is False


# ── roster：form_tag 形态判据选龙（2026-11-20 晚用户裁决，旧判据退役）──────

def _crow(code, tag="absorb", board=None, **kw):
    """候选行夹具：tag→form_tag 原料自动配齐；kw 覆写任意字段。

    absorb 原料：maxBidPct 10.01（曾涨停）+ openZl 4.7e7 + last 6.0e7（撤幅 0）
    + pct0925 1.04（>-2）+ amtAccel 3.5（≥2）。lock：pct0925=10.0。
    flee：openZl=None 全窗撤幅 79%。none：maxBidPct=9.5（未涨停）。"""
    base = {"maxBidPct": 10.01, "openZlAmount": 4.7e7, "max_amount": 5.8e7,
            "last_amount": 6.0e7, "pct0925": 1.04, "amtAccel": 3.5,
            "jj_amount": 5e7, "percent": 5.0}
    if tag == "lock":
        base.update(pct0925=10.0, last_amount=2.3e8)
    elif tag == "flee":
        base.update(openZlAmount=None, pct0925=-8.2, amtAccel=None, last_amount=1.8e7)
    elif tag == "none":
        base.update(maxBidPct=9.5)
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
    """absorb（买入主标）与 lock（确认信号）入榜；flee/None 排除；absorb 优先排序。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600101", "absorb", "机器人"),
        ("600100", "lock", "机器人"),
        ("600102", "flee", "机器人"),
        ("600103", "none", "机器人"),
        ("600104", "absorb", "国产算力", {"pct0925": 2.5}),
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert state["selectedN"] == 3
    assert [(r["code"], r["trialStrength"]["formTag"]) for r in out] == [
        ("600104", "absorb"), ("600101", "absorb"), ("600100", "lock")]
    assert out[0]["trialStrength"]["rank"] == 1
    assert state["formTags"]["flee"] == 1 and state["formTags"]["absorb"] == 2


def test_roster_absorb_sorted_by_pct0925_lock_by_last_amount():
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600101", "absorb", "机器人", {"pct0925": 0.5}),
        ("600100", "absorb", "机器人", {"pct0925": 3.0}),    # 浅回落更强 → 排前
        ("600103", "lock", "机器人", {"last_amount": 1.0e8}),
        ("600102", "lock", "机器人", {"last_amount": 2.5e8}),  # 封单大 → 排前
    ])
    out, _ = AS.trial_strength_roster(db, DATE, rows)
    assert [r["code"] for r in out] == ["600100", "600101", "600102", "600103"]
    assert out[2]["trialStrength"]["formTag"] == "lock"


def test_roster_max_total_truncation_absorb_priority():
    """软上限截断：absorb 优先保留（旧 jj_ratio 全局降序退役）。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600101", "lock", "机器人", {"last_amount": 3.0e8}),
        ("600100", "absorb", "机器人"),
        ("600102", "absorb", "国产算力", {"pct0925": 2.0}),
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows, max_total=2)
    assert state["cap"] == 2 and state["truncatedN"] == 1
    assert [r["code"] for r in out] == ["600102", "600100"]   # pct0925 降序（2.0>1.04），lock 截断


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
    assert state["selectedN"] == 0 and state["reason"] == "no_qualified"
    assert state["mappedN"] == 1


def test_roster_retired_tier_params_ignored():
    """退役参数 tier/max_per_board 兼容保留：传旧值不炸、不影响判据。"""
    db = FakeDb()
    rows = _form_fixture(db, [("600100", "absorb", "机器人")])
    out, _ = AS.trial_strength_roster(db, DATE, rows, tier="strict", max_per_board=3)
    assert [r["code"] for r in out] == ["600100"]


def test_roster_bridge_mapping():
    db = FakeDb()
    # 产业树节点存在（供 inds）但试盘股未收录 → bk_name 治理桥 → root 对照归一
    _seed_tree(db, "机器人产业", ["600001"])
    db["theme_industry_mapping"].docs["机器人概念"] = {
        "_id": "机器人概念", "industryNames": ["机器人产业"]}
    db["jiuyan_industry_root_mapping"].docs["机器人产业"] = {
        "_id": "机器人产业", "rootName": "机器人"}
    rows = {"601000": _crow("601000", "absorb", bk_name="机器人概念"),
            "601001": _crow("601001", "absorb", bk_name="机器人概念", pct0925=2.0)}
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert state["mappedN"] == 2 and state["unmappedN"] == 0
    assert [(r["code"], r["board"], r["trialStrength"]["rank"]) for r in out] == [
        ("601001", "机器人", 1), ("601000", "机器人", 2)]   # pct0925 降序


def test_roster_hist_fallback_mapping():
    db = FakeDb()
    db["jiuyan_action"].docs["2026-11-12:final"] = {
        "_id": "2026-11-12:final", "tradingDate": "2026-11-12",
        "fields": [{"name": "机器人", "stocks": [{"code": "602000"}]}]}
    rows = {"602000": _crow("602000", "absorb")}
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert state["mappedN"] == 1 and state["unmappedN"] == 0
    assert out[0]["board"] == "机器人" and out[0]["trialStrength"]["rank"] == 1


def test_roster_names_joined_from_stock_names():
    db = FakeDb()
    _seed_tree(db, "机器人", ["600100"])
    db["stock_names"].docs["600100"] = {"code": "600100", "name": "甲"}
    out, _ = AS.trial_strength_roster(db, DATE, {"600100": _crow("600100", "absorb")})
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


def test_roster_st_name_fix_form_tag():
    """ST 名称补正 limit=5 单源：ST 股撤幅超限 flee 被剔、对照股 absorb 入选。"""
    db = FakeDb()
    _seed_tree(db, "机器人", ["600100", "600101"])
    db["stock_names"].docs["600100"] = {"code": "600100", "name": "ST某某"}
    db["stock_names"].docs["600101"] = {"code": "600101", "name": "乙"}
    rows = {"600100": _crow("600100", "absorb", maxBidPct=5.0, pct0925=3.0,
                            openZlAmount=None, max_amount=1e8, last_amount=3e7,
                            amtAccel=None),   # ST 5cm 打开 + 全窗撤 70% → flee
            "600101": _crow("600101", "absorb")}
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert [r["code"] for r in out] == ["600101"]
    assert state["formTags"]["flee"] == 1 and state["formTags"]["absorb"] == 1


def test_roster_st_filtered_20261121():
    """ST 过滤（2026-11-21 用户裁决）：ST 形态合格股（lock）也被剔出榜，
    stFilteredN 计数披露；对照非 ST 股正常入选。"""
    db = FakeDb()
    _seed_tree(db, "机器人", ["600100", "600101"])
    db["stock_names"].docs["600100"] = {"code": "600100", "name": "*ST香雪"}
    db["stock_names"].docs["600101"] = {"code": "600101", "name": "盛剑科技"}
    rows = {"600100": _crow("600100", "lock"),   # 形态合格（lock）但 ST → 剔除
            "600101": _crow("600101", "lock")}
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert [r["code"] for r in out] == ["600101"]
    assert state["stFilteredN"] == 1
    assert state["formTags"]["lock"] == 2   # 形态层仍计数（过滤在出榜层）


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
            "600101": _crow("600101", "absorb", pct0925=2.0)}
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert state["bridgeDegraded"] == {"stock_names": "stock_names:RuntimeError"}
    assert state["selectedN"] == 2
    assert all(r["name"] is None for r in out)   # 名称缺位缺位披露（不阻断）


def test_roster_negative_max_total_clamped():
    """负 max_total → 钳 0（截断记账不得虚增/负切片）。"""
    db = FakeDb()
    rows = _form_fixture(db, [("600100", "absorb", "机器人"),
                              ("600101", "absorb", "机器人", {"pct0925": 2.0})])
    out, state = AS.trial_strength_roster(db, DATE, rows, max_total=-2)
    assert out == []
    assert state["cap"] == 0 and state["truncatedN"] == 2
    assert state["selectedN"] == 0 and state["reason"] == "no_qualified"


def test_roster_nan_row_excluded_not_misincluded():
    """NaN 委买/涨幅 → form_tag 原料缺 → None 排除（不硬判不误纳）。"""
    db = FakeDb()
    _seed_tree(db, "机器人", ["600100", "600101", "600102"])
    rows = {"600100": _crow("600100", "absorb"),
            "600101": _crow("600101", "absorb", pct0925=2.0),
            "600102": _crow("600102", "absorb", maxBidPct=float("nan"))}
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert [r["code"] for r in out] == ["600101", "600100"]
    assert state["formTags"][None] == 1


# ── 分层出榜（2026-11-20 任务 C）：终值口径/过程口径 ──────────────────────

def test_roster_terminal_caliber_universe():
    """终值口径榜：宇宙=pct0925 在场子集；form_tag 在终值上判定；掉池股有终值行即保留。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600100", "absorb", "机器人"),                                  # 有终值 → absorb
        ("600101", "absorb", "机器人", {"pct0925": None}),              # 无终值 → None
        ("600102", "lock", "国产算力"),                                  # 有终值 → lock
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows, caliber="terminal")
    assert state["caliber"] == "terminal"
    assert state["terminalUniverseN"] == 2 and state["terminalExcludedN"] == 1
    assert [r["code"] for r in out] == ["600100", "600102"]
    assert out[0]["trialStrength"]["formTag"] == "absorb"
    assert all(r["trialStrength"]["caliber"] == "terminal" for r in out)


def test_roster_process_no_terminal_undecidable():
    """硬闸门 process 口径（终值未到）→ form_tag 全 None → 0 候选 +
    reason=form_undecidable_no_terminal（判据需要终值，fail-visible 不伪装）。"""
    db = FakeDb()
    rows = _form_fixture(db, [("600100", "absorb", "机器人", {"pct0925": None}),
                              ("600101", "lock", "机器人", {"pct0925": None})])
    out, state = AS.trial_strength_roster(db, DATE, rows)   # 默认 process
    assert out == []
    assert state["terminalAbsentN"] == 2
    assert state["reason"] == "form_undecidable_no_terminal"
    assert state["formTags"][None] == 2


def test_roster_terminal_no_covered_absent():
    db = FakeDb()
    rows = _form_fixture(db, [("600100", "absorb", "机器人", {"pct0925": None})])
    out, state = AS.trial_strength_roster(db, DATE, rows, caliber="terminal")
    assert out == [] and state["state"] == "absent"
    assert state["reason"] == "no_terminal_covered_rows"


def test_roster_bad_caliber_raises():
    with pytest.raises(ValueError):
        AS.trial_strength_roster(FakeDb(), DATE, {}, caliber="bogus")


# ── 竞价形态三分类（2026-11-20 晚用户裁决：002771 承接型=真竞价龙头买入标的；
# 掉池不作判据仅披露；先打标不改选股行为，接入待验收）──


def _frow(**kw):
    r = {"limit": 10.0, "pct0925": 1.04, "maxBidPct": 10.01,
         "openZlAmount": 4.7e7, "max_amount": 5.8e7, "last_amount": 6.0e7,
         "amtAccel": 3.5}
    r.update(kw)
    return r


def test_form_tag_absorb():
    assert AS.form_tag(_frow()) == "absorb"          # 002771 样板：全条件满足


def test_form_tag_lock():
    assert AS.form_tag(_frow(pct0925=10.0)) == "lock"        # 撮合=涨停价
    assert AS.form_tag(_frow(pct0925=9.92)) == "lock"        # ≥lim×0.99 锁死


def test_form_tag_lock_drawdown_guard_20261121():
    """撤单塔方守卫（2026-11-21 用户裁决，阈值锚=002420 11-20 天地板反例）：
    撮合涨停但全窗撤幅>50% → flee（002420：5.95亿排单瞬擞 94.4% 伪装锁死）；
    603324 真封单撤 20.2% 保持 lock；dd 缺（时间线缺）不硬剔维持 lock。"""
    # 002420 缩微样板：撮合 9.97 涨停 + 全窗峰值 5.95亿 → 末帧 3348万（撒 94.4%）
    assert AS.form_tag(_frow(pct0925=9.97, openZlAmount=None,
                             max_amount=5.9551e8, last_amount=3.348e6)) == "flee"
    # 603324 样板：max 2.87亿 → last 2.29亿（撒 20.2%）→ lock
    assert AS.form_tag(_frow(pct0925=10.0, openZlAmount=None,
                             max_amount=2.87e8, last_amount=2.29e6 * 100)) == "lock"
    # 边界：恰好 50% → lock（守卫只剔塔方）
    assert AS.form_tag(_frow(pct0925=10.0, openZlAmount=None,
                             max_amount=2e8, last_amount=1e8)) == "lock"
    # dd 不可判（max_amount 缺）→ 维持 lock（确认信号，不硬判）
    assert AS.form_tag(_frow(pct0925=10.0, openZlAmount=None,
                             max_amount=None)) == "lock"


def test_form_tag_flee_windows():
    # 竞价期未打开（openZl 缺）→ 全窗峰值：600156-11-20 撤 79% → flee
    assert AS.form_tag(_frow(openZlAmount=None, pct0925=-8.2, amtAccel=None)) == "flee"
    # 打开后撤幅超限 → flee
    assert AS.form_tag(_frow(openZlAmount=4.7e7, last_amount=2.0e7)) == "flee"
    # 承接不足（acc<2）→ flee
    assert AS.form_tag(_frow(amtAccel=1.3)) == "flee"
    # 撮合深低开 ≤-2%（用户裁决 3）→ flee
    assert AS.form_tag(_frow(pct0925=-2.5)) == "flee"


def test_form_tag_none_undecidable():
    assert AS.form_tag(_frow(maxBidPct=9.5)) is None     # 竞价未涨停（603030 型）
    assert AS.form_tag(_frow(pct0925=None)) is None      # 终值缺（硬闸门前/掉池历史）
    assert AS.form_tag(_frow(maxBidPct=None)) is None    # 时间线缺
    # ST 5cm 盲区：maxBidPct 5.1 < 9.9 → None（不硬判）
    assert AS.form_tag(_frow(maxBidPct=5.1, pct0925=4.9)) is None


def test_form_tag_dd_none_guard():
    # 全窗峰值缺/0 → dd None → 不满足 dd≤10 → flee（打开已确认）
    assert AS.form_tag(_frow(openZlAmount=None, max_amount=None)) == "flee"
