# -*- coding: utf-8 -*-
"""竞价试盘强度第三源（auction_strength）测试（TDD 先红后绿；零 jev 零网络零生产写）。

覆盖（预登记 auction-leader-trial-strength-source-preregistration-20261115）：
- 纯函数：board_amt 求和（缺值按 0）、board_tier 五档边界、jj_ratio 分母、fnum；
- row_basis 单源（下沉）（limit/ST 探测/preseal）与 posture/tier_jj 边界；
- trial_strength_roster：root 映射全链（direct>bridge>hist）→ 门链
  （ST×MBL 在池×板块均值×中热额档 1-5亿×帧指纹硬剔六条 §19-§20）→
  peakRatio 升序每板前三（§17 裁决③）；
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
    """候选行夹具：tag→form_tag 原料自动配齐（tag 仅披露，不再决定入选）；
    kw 覆写任意字段。默认值满足新门链（2026-11-21 旧方案复活）：
    pct0925=6.0（60%→mid50_95）+ jj_amount=3e8（单股板 Σ=中热档）
    + mbl_terminal 在池。lock：pct0925=9.0（90% 甜区）+大委买额。
    flee：pct0925=-8.2（low 档，新门下也挡外）。none：pct0925 缺位。"""
    base = {"maxBidPct": 10.01, "openZlAmount": 4.7e7, "max_amount": 5.8e7,
            "last_amount": 6.0e7, "pct0925": 6.0, "amtAccel": 3.5,
            "jj_amount": 1e8, "percent": 5.0,
            # 默认 MBL 在池终值（生产合格股两日全 mbl_terminal，夹具与
            # 真实分布一致）；门禁专项测试用 kw 覆写 tencent_open/None
            "open0925Src": "mbl_terminal"}
    if tag == "lock":
        base.update(pct0925=10.0, last_amount=2.3e8)
    elif tag == "flee":
        base.update(openZlAmount=None, pct0925=-8.2, amtAccel=None, last_amount=1.8e7)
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
    """新门链（2026-11-21 裁决②）：中热额档+peakRatio 板内 top3 排序选股；
    form 仅披露（lock/flee/none 不挡，排名靠 peakRatio）。"""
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
    assert out[0]["trialStrength"]["formTag"] is None   # form 仅披露照样出榜
    # formTag 保留披露计数（选股退役但打标照算）
    assert state["formTags"]["flee"] == 1 and state["formTags"]["absorb"] == 2
    assert state["formTags"]["lock"] == 1 and state["formTags"][None] == 1


def test_roster_sorted_by_peak_ratio():
    """新排序键（2026-11-21 裁决②③）：peakRatio=竞价成交额/峰值额×100
    升序（板内 top3）；jjtier/jjRatio 降级披露字段。"""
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
    # jjtier 降级披露照算（对照口径）
    assert all("jjtier" in r["trialStrength"] for r in out)


def test_roster_max_total_truncation_absorb_priority():
    """软上限截断：jjRatio 全局降序保留（旧 form 优先级退役）。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600101", "absorb", "机器人", {"max_amount": 5.8e7}),
        ("600100", "absorb", "机器人", {"max_amount": 2.9e7}),
        ("600102", "absorb", "机器人", {"max_amount": 1e9}),   # ratio 10 最前
        ("600103", "absorb", "机器人", {"max_amount": 1.45e7}),  # 689.7 垫底
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows, max_total=2)
    assert state["cap"] == 2 and state["truncatedN"] == 1
    assert [r["code"] for r in out] == ["600102", "600101"]   # peakRatio 升序 top2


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
    """ST 过滤：ST 股出榜前剔除 stFilteredN 计数披露；对照非 ST 股入选
    （新门链：lock top95 挡外，对照股改 absorb 甜区行）。"""
    db = FakeDb()
    _seed_tree(db, "机器人", ["600100", "600101"])
    db["stock_names"].docs["600100"] = {"code": "600100", "name": "*ST香雪"}
    db["stock_names"].docs["600101"] = {"code": "600101", "name": "盛剑科技"}
    rows = {"600100": _crow("600100", "lock"),          # ST → 剔除（先于门链）
            "600101": _crow("600101", "absorb")}        # 非ST 甜区 → 入选
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert [r["code"] for r in out] == ["600101"]
    assert state["stFilteredN"] == 1
    assert state["formTags"]["lock"] == 1   # 形态层仍计数（打标不受选股退役影响）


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


def test_roster_negative_max_total_clamped():
    """负 max_total → 钳 0（截断记账不得虚增/负切片）。"""
    db = FakeDb()
    rows = _form_fixture(db, [("600100", "absorb", "机器人"),
                              ("600101", "absorb", "机器人", {"pct0925": 7.0})])
    out, state = AS.trial_strength_roster(db, DATE, rows, max_total=-2)
    assert out == []
    assert state["cap"] == 0 and state["truncatedN"] == 2
    assert state["selectedN"] == 0 and state["reason"] == "no_qualified"


def test_roster_nan_row_excluded_not_misincluded():
    """NaN 终值 → jjtier/jjRatio 披露 None（不伪装），排序不受影响照常入选
    （2026-11-21 裁决②：涨幅率退役出排序键，NaN 只降披露）。"""
    db = FakeDb()
    _seed_tree(db, "机器人", ["600100", "600101", "600102"])
    rows = {"600100": _crow("600100", "absorb"),
            "600101": _crow("600101", "absorb", max_amount=2.9e7),  # ratio 排前
            "600102": _crow("600102", "absorb", pct0925=float("nan"))}
    out, state = AS.trial_strength_roster(db, DATE, rows)
    # 升序 3 股板全入（无 cap）：600101(344.8) 垫底末位
    assert [r["code"] for r in out] == ["600100", "600102", "600101"]
    nan_row = [r for r in out if r["code"] == "600102"][0]["trialStrength"]
    assert nan_row["jjtier"] is None and nan_row["jjRatio"] is None
    assert nan_row["peakRatio"] == 172.41


# ── 分层出榜（2026-11-20 任务 C）：终值口径/过程口径 ──────────────────────

def test_roster_terminal_caliber_universe():
    """终值口径榜：宇宙=pct0925 在场子集；form_tag 在终值上判定；掉池股有终值行即保留。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600100", "absorb", "机器人"),                                  # 有终值 → 甜区合格
        ("600101", "absorb", "机器人", {"pct0925": None}),              # 无终值 → 缺位挡外
        ("600102", "lock", "国产算力", {"jj_amount": 3e8}),              # 拢合涨停 → top95 挡外
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows, caliber="terminal")
    assert state["caliber"] == "terminal"
    assert state["terminalUniverseN"] == 2 and state["terminalExcludedN"] == 1
    # 甜区门退役：600102 lock（ratio 517）反而排前，涨幅不参与选股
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


# ── 骗炮形态守卫全集（2026-11-21 用户裁决；阈值锚定 docs 形态全集节）──


def test_form_tag_lock_thin_guard_20261121():
    """封单厚度守卫：603324 厚封单保持 lock；002420 薄单伪锁死 → flee；
    原料缺（circulated_value 缺/≤0、last_amount 缺）不硬判维持 lock。"""
    # 603324 缩微：封单 2.29 亿/流通 14.22 亿=16.1%（厚），全窗撤 20.2%≤50
    thick = _frow(pct0925=10.0, openZlAmount=None, last_amount=2.29e8,
                  max_amount=2.87e8, circulated_value=1.42e9)
    assert AS.form_tag(thick) == "lock"
    assert AS.form_guard_hits(thick)["thin"] is False
    # 002420 薄单缩微：残余 3350 万/流通 21.2 亿=1.58%<2%，端点撤幅 4.3%≤50
    #（隔离厚度守卫——端点塌方守卫不命中）→ flee
    thin = _frow(pct0925=9.97, openZlAmount=None, last_amount=3.35e7,
                 max_amount=3.5e7, circulated_value=2.12e9)
    assert AS.form_tag(thin) == "flee"
    assert AS.form_guard_hits(thin)["thin"] is True
    # 原料缺不硬判（fail-visible 维持 lock）
    assert AS.form_tag(_frow(pct0925=10.0, openZlAmount=None)) == "lock"            # cv 缺
    assert AS.form_guard_hits(_frow(pct0925=10.0, openZlAmount=None))["thin"] is None
    assert AS.form_tag(_frow(pct0925=10.0, openZlAmount=None, circulated_value=0)) == "lock"
    assert AS.form_tag(_frow(pct0925=10.0, openZlAmount=None, circulated_value=-1)) == "lock"
    assert AS.form_tag(_frow(pct0925=10.0, openZlAmount=None, last_amount=None,
                             circulated_value=1e9)) == "lock"


def test_form_tag_lock_saw_disclosure_only():
    """锯齿降级披露（阶段 0 无区分度：11-19 000889 真 lock mdd=71.94 反例）：
    zlMaxDrawdown 再大也不硬判，维持 lock（透传披露供积累）。"""
    r = _frow(pct0925=10.0, openZlAmount=None, zlMaxDrawdown=95.7)
    assert AS.form_tag(r) == "lock"
    assert "saw" not in AS.form_guard_hits(r)     # 披露项不入硬判 hits


def test_form_tag_absorb_wash_disclosure_only():
    """对倒降级披露（阶段 0 无区分度：11-19 五只真承接回封股比值 4.18~8.09
    与正例锚 002771=2.58 重叠，absorb 分支零确认伪正例）：比值再高也不硬判，
    维持 absorb（washRatio 透传供积累）。"""
    # 002771 缩微：amtTail 7211 万 / 委买增 2791 万 = 2.58（正例锚）
    good = _frow(amtTail=7.2e7, zlTailGain=2.8e7)
    assert AS.form_tag(good) == "absorb"
    # 002579 型高比值 48.6 / 000158-11-19 型 4.18（真承接回封）→ 均不硬判
    assert AS.form_tag(_frow(amtTail=3.76e7, zlTailGain=7.75e5)) == "absorb"
    assert AS.form_tag(_frow(amtTail=2.88e7, zlTailGain=6.9e6)) == "absorb"
    # 分母不增（委买减）+ 额独涨 → 披露不硬判（原拟畸高命中，阶段 0 降级）
    assert AS.form_tag(_frow(amtTail=3e6, zlTailGain=-4e6)) == "absorb"
    assert "wash" not in AS.form_guard_hits(_frow(amtTail=5e7))


def test_roster_absorb_wash_ratio_disclosure():
    """absorb 行 washRatio/zlTailGain 透传（gain>0 算比值；gain≤0/原料缺 None）。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600101", "absorb", "机器人", {"amtTail": 7.2e7, "zlTailGain": 2.8e7}),
        ("600104", "absorb", "机器人", {"amtTail": 3e6, "zlTailGain": -4e6}),
        ("600105", "absorb", "机器人", {}),
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows, caliber="terminal")
    by_code = {r["code"]: r["trialStrength"] for r in out}
    assert by_code["600101"]["washRatio"] == pytest.approx(7.2e7 / 2.8e7)
    assert by_code["600101"]["zlTailGain"] == 2.8e7
    assert by_code["600104"]["washRatio"] is None     # gain≤0 比值不可算
    assert by_code["600104"]["zlTailGain"] == -4e6    # 原值透传不伪装
    assert by_code["600105"]["washRatio"] is None and by_code["600105"]["zlTailGain"] is None
    assert "washRatio" not in by_code.get("600100", {})  # lock 行不带（分支披露）


def test_form_tag_absorb_slope_disclosure_only():
    """阴跌降级披露（阶段 0 无区分度：正例锚 002771 ptd=-8.97 全场最负，
    打开落差主导）：pctTailDelta 再负也不硬判，维持 absorb。"""
    r = _frow(pctTailDelta=-8.97)
    assert AS.form_tag(r) == "absorb"
    assert "slope" not in AS.form_guard_hits(r)


def test_roster_guard_hits_and_lock_disclosure():
    """guardHits 计数 fail-visible + lock 行 jjTurnover/thinRatio 透传（假一字
    换手分歧披露不硬判）+ 锯齿/阴跌原料透传 + lockTurnoverStats。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600101", "absorb", "机器人"),
        ("600100", "lock", "机器人", {"last_amount": 2.29e8, "max_amount": 2.87e8,
                                     "openZlAmount": None,
                                     "circulated_value": 1.42e9, "jj_turnover": 1.55,
                                     "zlMaxDrawdown": 43.2}),
        ("600102", "lock", "机器人", {"last_amount": 3.35e7, "max_amount": 3.5e7,
                                     "openZlAmount": None,
                                     "circulated_value": 2.12e9, "jj_turnover": 9.9}),
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows, caliber="terminal")
    assert state["guardHits"] == {"thin": 1}
    assert state["guardsDisclosureOnly"] == ["saw", "slope", "wash"]
    # 甜区门退役：3 股板内 top3 全入；lock 披露随行透传+state 统计
    assert state["selectedN"] == 3
    by_code = {r["code"]: r["trialStrength"] for r in out}
    assert by_code["600100"]["formTag"] == "lock"
    assert by_code["600100"]["jjTurnover"] == 1.55
    assert by_code["600100"]["thinRatio"] == pytest.approx(2.29e8 / 1.42e9)
    assert by_code["600100"]["lastAmount"] == 2.29e8
    assert "jjTurnover" not in by_code["600101"]   # 换手披露仅 lock 行（裁决 2）
    assert by_code["600101"]["zlMaxDrawdown"] is None   # 缺=None 不伪装
    assert state["lockTurnoverStats"] == {"n": 1, "median": 1.55, "max": 1.55}
    assert state["formTags"]["lock"] == 1 and state["formTags"]["flee"] == 1  # 600102 thin→flee


def test_roster_market_regime_20261121():
    """退潮温度计聚合数值断言（纯 mapped 行统计零外呼）。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600101", "absorb", "机器人", {"jj_turnover": 4.59}),
        ("600100", "lock", "机器人", {"last_amount": 2.29e8, "max_amount": 2.87e8,
                                     "openZlAmount": None,
                                     "circulated_value": 1.42e9, "jj_turnover": 1.55,
                                     "zlMaxDrawdown": 43.2}),
        ("600102", "lock", "机器人", {"last_amount": 3.35e7, "max_amount": 3.5e7,
                                     "openZlAmount": None,
                                     "circulated_value": 2.12e9, "jj_turnover": 1.58}),
        ("600103", "none", "机器人", {"jj_turnover": 0.5}),
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows, caliber="terminal")
    mr = state["marketRegime"]
    assert mr["everSealedN"] == 3                  # 101/100/102 曾涨停（103 未及）
    assert mr["lockShare"] == pytest.approx(1 / 3)  # 终值 lock 1 / 曾涨停 3
    dd100 = (2.87e8 - 2.29e8) / 2.87e8 * 100
    dd102 = (3.5e7 - 3.35e7) / 3.5e7 * 100
    # 有效 dd 2 行（600103 none 终值缺不计；600101 max<last 撤幅负不计）：
    # [dd102, dd100]
    assert mr["ddMedian"] == pytest.approx(dd102)
    assert mr["ddP75"] == pytest.approx(dd102 + (dd100 - dd102) * 0.5)
    assert mr["guardHitsTotal"] == 1               # thin 命中 1（600102）
    assert mr["jjTurnoverMedian"] == pytest.approx(1.58)  # 4 值线性插值 i=2 → s[2]
    assert mr["lockMddMax"] == 43.2                # 锯齿披露积累锚
    # 甜区门退役：600103 none 终值缺被 terminal 宇宙滤出，余 3 股板内全入
    assert state["selectedN"] == 3
    assert state["terminalUniverseN"] == 3 and state["terminalExcludedN"] == 1


def test_roster_market_regime_empty_universe_absent():
    """空宇宙 absent：无 marketRegime（不伪装统计）；无 mapped 行分位 None。"""
    db = FakeDb()
    out, state = AS.trial_strength_roster(db, DATE, {}, caliber="terminal")
    assert state["state"] == "absent" and "marketRegime" not in state
    # 有行但全未映射 → mapped 分位 None（不伪装 0），曾涨停计数仍全行口径
    rows = {"600100": _crow("600100", "lock", board=None)}
    out, state = AS.trial_strength_roster(db, DATE, rows, caliber="terminal")
    mr = state["marketRegime"]
    assert mr["ddMedian"] is None and mr["ddP75"] is None
    assert mr["jjTurnoverMedian"] is None
    assert mr["everSealedN"] == 1 and mr["lockShare"] == 1.0


def test_limit_pct_delegates_common_limit_rules():
    """用户裁决（2026-11-21）：涨跌停阈值禁硬编码——limit_pct 委托公共权威源
    backend.core.limit_rules.limit_ratio（评审 N8 委托缝直测）。"""
    from backend.core.limit_rules import limit_ratio
    for code in ("600000", "000001", "900901", "200011", "300750",
                 "688981", "689009", "430047", "830799", "870204", "920002"):
        assert AS.limit_pct(code) == limit_ratio(code) * 100.0
    assert AS.limit_pct("830799") == 30.0    # 北交所
    assert AS.limit_pct("689009") == 20.0    # 科创板 CDR
    assert AS.limit_pct("900901") == 10.0    # 沪 B


def test_roster_market_regime_pure_order_share():
    """纯排单占比（2026-11-21 五样本登记候选 8）：曾涨停且竞价额时间线全 0
    （amtAllZero=True）行占曾涨停比；None（历史日 bidding_amount 未启用）行
    不计入不否认（不硬判语义）。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600101", "lock", "机器人", {"amtAllZero": True}),
        ("600100", "lock", "机器人", {"amtAllZero": False}),
        ("600102", "absorb", "机器人", {}),   # amtAllZero 缺=None 语义
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows, caliber="terminal")
    mr = state["marketRegime"]
    assert mr["everSealedN"] == 3
    assert mr["pureOrderN"] == 1
    assert mr["pureOrderShare"] == pytest.approx(1 / 3)


def test_form_tag_absorb_rescue_002579():
    """兜底判据（2026-11-21 用户裁决，002579 中京电子一进二压价吸筹锚）：
    dd=10.53 略超 ABSORB_DD_MAX(10) + amtAccel=None（head=0）双盲区，但
    打开后回抽 1.48 + 竞价额尾段 3764 万 → absorb；002077 反例（rebound=0/
    tail=0）仍 flee；边界：rebound 恰 0.5 不触发、dd>11 不触发。"""
    # 002579 缩微：打开窗 dd 10.53（openZl 1136万→末帧 1016万）
    r2579 = _frow(pct0925=2.55, openZlAmount=1.136e7, last_amount=1.016e7,
                  max_amount=1.647e8, amtAccel=None, amtTail=3.764e7,
                  pctRebound=1.48)
    assert AS.form_tag(r2579) == "absorb"
    # 002077 反例：rebound=0 → 兜底不触发 → flee
    r077 = _frow(pct0925=-2.48, openZlAmount=9.0e6, last_amount=6.6e6,
                 max_amount=1.4e8, amtAccel=None, amtTail=0.0, pctRebound=0.0)
    assert AS.form_tag(r077) == "flee"        # 深低开门（-2.48≤-2）独立拦截
    r077b = _frow(pct0925=1.0, openZlAmount=9.0e6, last_amount=6.6e6,
                  max_amount=1.4e8, amtAccel=None, amtTail=0.0, pctRebound=0.0)
    assert AS.form_tag(r077b) == "flee"       # 浅撮合但无回抽无爆量
    # 边界：rebound 恰 0.5（不>）→ 不触发
    assert AS.form_tag(_frow(pct0925=2.55, openZlAmount=1.136e7, last_amount=1.016e7,
                             max_amount=1.647e8, amtAccel=None, amtTail=3.764e7,
                             pctRebound=0.5)) == "flee"
    # 边界：dd 12 超 ABSORB_DD_RESCUE → flee
    assert AS.form_tag(_frow(pct0925=2.55, openZlAmount=1.0e7, last_amount=8.8e6,
                             max_amount=1.647e8, amtAccel=None, amtTail=3.764e7,
                             pctRebound=1.48)) == "flee"
    # 主门不受影响：dd≤10 + acc≥2 仍走主门（无需 pctRebound）
    assert AS.form_tag(_frow()) == "absorb"


def test_roster_rescue_selection_002579_rank():
    """裁决② 排序替代后无兜底特权：三单股板全过板门，peakRatio 降序出
    rank；002771（ratio 689.7）rank1、002579/603324（172.4 tie）。
    兜底机制退役=002579 与普通候选同池排序（form 仅披露）。"""
    db = FakeDb()
    _seed_tree(db, "PCB", ["002579"])
    _seed_tree(db, "算力", ["002771"])
    _seed_tree(db, "半导体", ["603324"])
    rows = {
        "002579": _crow("002579", "absorb", pct0925=2.55, openZlAmount=1.136e7,
                        last_amount=1.016e7, max_amount=1.647e8, amtAccel=None,
                        amtTail=3.764e7, pctRebound=1.48, jj_amount=3e8),
        "002771": _crow("002771", "absorb", jj_amount=3e8, max_amount=1.45e7),
        "603324": _crow("603324", "lock", jj_amount=3e8),
    }
    out, state = AS.trial_strength_roster(db, DATE, rows, caliber="terminal")
    assert [o["code"] for o in out] == ["002579", "603324", "002771"]  # 升序
    assert out[0]["trialStrength"]["peakRatio"] == 182.15   # 002579 rank1
    assert out[1]["trialStrength"]["peakRatio"] == 517.24
    assert state["formTags"]["absorb"] == 2        # form 打标照算（披露层）


# ── MBL 在池终值门禁（2026-11-21 用户裁决）──────────────────────────────

def test_form_tag_mbl_gate_blocks_tencent_and_missing_src():
    """腾讯补源股 / src 缺位股：形态合格也挡外，mblGateFilteredN 计数披露。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600100", "absorb", "机器人"),                            # mbl_terminal 在池
        ("600101", "absorb", "机器人", {"open0925Src": "tencent_open"}),  # 补源
        ("600102", "lock", "机器人", {"open0925Src": None}),        # src 缺位
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert [o["code"] for o in out] == ["600100"]
    assert state["mblGateFilteredN"] == 2
    # 载荷透传终值来源（fail-visible 每行披露）
    assert out[0]["trialStrength"]["open0925Src"] == "mbl_terminal"


def test_form_tag_mbl_gate_keeps_dropped_mbl_row():
    """掉池身份不进门禁：掉池但被 App 同屏收录（mbl_terminal）保留资格——
    与「掉池仅披露」裁决解耦（锚 11-20 掉池 mbl_terminal 2 只）。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600200", "absorb", "机器人", {"end_time": "09:19:16"}),
        ("600201", "absorb", "机器人", {"end_time": "09:19:16",
                                        "open0925Src": "tencent_open"}),
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert [o["code"] for o in out] == ["600200"]
    assert state["mblGateFilteredN"] == 1


def test_form_tag_mbl_gate_no_count_when_all_in_pool():
    """全员在池：门禁零介入，无 mblGateFilteredN 键（不加无值噪音）。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600300", "absorb", "机器人"),
        ("600301", "absorb", "机器人", {"pct0925": 7.0}),
    ])
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert len(out) == 2 and "mblGateFilteredN" not in state
    assert all(o["trialStrength"]["open0925Src"] == "mbl_terminal" for o in out)


# ── 板块开盘涨幅均值门（2026-11-21 用户裁决：环境门简化版）───────────────

def test_board_open_mean_gate_blocks_weak_board():
    """板块开盘涨幅均值≤0 → 形态合格+在池也挡外；均值含板块全体成员
    （flee 行拉低均值=板块整体开盘弱语义），计数披露。"""
    db = FakeDb()
    rows = _form_fixture(db, [
        ("600100", "absorb", "机器人", {"pct0925": 2.0}),
        ("600101", "flee", "机器人", {"pct0925": -8.2}),   # 成员拉低均值→-3.1
        ("600102", "absorb", "算力", {"pct0925": 6.0, "jj_amount": 3e8}),  # 均值 6.0 过+中热档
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
        ("600200", "absorb", "机器人", {"pct0925": None}),  # 主门 m925 缺→form None?
    ])
    # pct0925=None 时 form_tag=None 不进合格集——构造 lock 行终值缺场景：
    # 用 kw 覆写 terminal 前原料使 form=lock 但 terminal_pct 缺不可行（lock
    # 需 pct0925≥lim）；改验混合板块：一股有效一股缺，缺值不计入均值。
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
        ("600101", "flee", "算力", {"pct0925": -8.2}),     # 算力均值 -3.1
        ("600102", "absorb", "国产算力", {"pct0925": 6.0}),  # 打标组成员（强板均值 4.0）
    ])
    # 600100 同时入当日打标分组「国产算力」（多归属背书）
    db[COLLECTION_ACTION].docs[action_doc_id(DATE, "final")] = {
        "_id": action_doc_id(DATE, "final"), "tradingDate": DATE,
        "fields": [{"name": "国产算力", "stocks": [{"code": "600100"}, {"code": "600102"}]}]}
    out, state = AS.trial_strength_roster(db, DATE, rows)
    # 甜区门退役：600100（背书过均值门，ratio 172）与 600102 均入选
    assert [o["code"] for o in out] == ["600100", "600102"]  # ratio tie → code 序
    assert state["boardGateFilteredN"] == 1   # 600101 flee 被均值门挡（无背书）
    assert state["boardOpenMean"]["国产算力"] == 4.0   # (2+6)/2 多归属聚合
    assert state["boardOpenMean"]["算力"] == -3.1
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
    assert out == []                      # 算力 -3.1 / 国产算力 (2-9)/2=-3.5 全弱
    assert state["boardGateFilteredN"] == 3   # 挡外统计=mbl 后全集


# ── 帧指纹硬剔层（2026-11-21 §19 冰点 40 例用户裁决）──────────────────────

def test_roster_frame_gate_hard_filters_20261121():
    """§19 六条硬剔：排单/平衡/瞬崖/后建板/出货/假吃穿；peakFrame 缺不误剔。"""
    db = FakeDb()
    _seed_tree(db, "机器人", ["600100", "600101", "600102", "600103",
                              "600104", "600105", "600106", "600107"])
    rows = {
        # 排单组：jj=0（帧形态存在）
        "600100": _crow("600100", "lock", jj_amount=0,
                        peakFrame={"f1": 100.0, "f2": 30.0, "f3": None, "f4": None, "f5": 10.0}),
        # 挂吃平衡：f4=1.00（002420-11-20 锚）
        "600101": _crow("600101", "lock", jj_amount=5e7, peakFrame={"f1": 100.0, "f2": 96.0, "f3": 11.0, "f4": 1.0, "f5": 32.0}),
        # 瞬崖：f2=96
        "600102": _crow("600102", "lock", jj_amount=5e7, peakFrame={"f1": 100.0, "f2": 96.0, "f3": None, "f4": 8.0, "f5": 30.0}),
        # 后建板：f1=1%（002420-11-19 锚）
        "600103": _crow("600103", "lock", jj_amount=5e7, peakFrame={"f1": 1.0, "f2": 12.0, "f3": 33.0, "f4": 22.9, "f5": None}),
        # 深低开出货：末 pct -8.2 + f4<0.7
        "600104": _crow("600104", "flee", peakFrame={"f1": 100.0, "f2": 4.0, "f3": 56.0, "f4": 0.41, "f5": 614.0}),
        # 假吃穿：f4<0.7 但 jj<0.3 亿（002165 0.20 亿锚）
        "600105": _crow("600105", "absorb", jj_amount=2e7,
                        peakFrame={"f1": 100.0, "f2": 67.0, "f3": 48.0, "f4": 0.31, "f5": 58.0}),
        # 合格真旗：吃穿+成交额足（002771 锚 缩微）
        "600106": _crow("600106", "absorb", jj_amount=1.14e8, max_amount=5.81e8,
                        peakFrame={"f1": 100.0, "f2": 80.0, "f3": 54.0, "f4": 0.61, "f5": 89.0}),
        # peakFrame 缺（旧数据）→ 不误剔
        "600107": _crow("600107", "absorb", jj_amount=5e7),
    }
    out, state = AS.trial_strength_roster(db, DATE, rows)
    assert state["frameGateHits"] == {"jj_zero": 1, "balanced": 1, "cliff": 1,
                                      "rebuilt": 1, "ship": 1, "thin_chi": 1}
    assert state["frameGateFilteredN"] == 6
    out_codes = [o["code"] for o in out]
    assert "600100" not in out_codes and "600101" not in out_codes
    assert "600102" not in out_codes and "600103" not in out_codes
    assert "600104" not in out_codes and "600105" not in out_codes
    assert "600106" in out_codes and "600107" in out_codes   # 真旗+缺帧不误剔
