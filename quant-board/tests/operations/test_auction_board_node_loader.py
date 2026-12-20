# -*- coding: utf-8 -*-
"""板块节点读数装配与撮合后行情源测试（全 fake：FakeDB + 注入 fetch_fn/now；
零真库、零网络、零真实模型）。

钉住：原料装配单源（load_auction_board_inputs 注入行情行不再读竞价快照档）、
单板块读数纯函数与冻结结算行逐键等值、竞价承接五态、行情源优先级
（matched → 腾讯竞价窗口 → 快照 09:25 门）与预算（≤300 码/批、≤10 批/轮、
无重试）、打标链读数入口 strict 双口径（撮合后口径 / 读口展示口径）。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from backend.analysis.hotlist.sector_nodes_auction import board_continuation
from backend.operations import auction_sector_nodes as asn

_SH = timezone(timedelta(hours=8))
_DATE = "2026-11-26"


@pytest.fixture(autouse=True)
def _pin_legacy_master_mode(monkeypatch):
    """本文件断言 legacy 口径行为：读数层模式随部署环境变量切换，须显式钉
    legacy，防红绿随环境漂移（master 口径另有专项用例）。"""
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: False)


class FakeCol:
    def __init__(self, docs=None):
        self.docs = list(docs or [])
        self.replaced: list[dict] = []

    def find_one(self, q=None, proj=None, sort=None, **kw):
        docs = self.docs
        if sort:
            key, direction = sort[0]
            docs = sorted(docs, key=lambda d: str(d.get(key) or ""),
                          reverse=direction < 0)
        for d in docs:
            ok = True
            for k, v in (q or {}).items():
                if isinstance(v, dict) and "$lt" in v:
                    if not (d.get(k) and str(d[k]) < str(v["$lt"])):
                        ok = False
                elif isinstance(v, dict) and "$ne" in v:
                    if d.get(k) == v["$ne"]:
                        ok = False
                elif d.get(k) != v:
                    ok = False
            if ok:
                return dict(d)
        return None

    def replace_one(self, q, doc, upsert=False):
        self.replaced.append(doc)
        self.docs = [d for d in self.docs if d.get("_id") != q.get("_id")]
        self.docs.append(dict(doc))


class FakeDB:
    def __init__(self, cols=None):
        self._cols = dict(cols or {})

    def __getitem__(self, name):
        return self._cols.setdefault(name, FakeCol())


def _gate_ms(date=_DATE):
    return asn._auction_day_gate_ms(date)


def _prev_nodes_doc():
    return {"tradingDate": "2026-11-25", "status": "ok", "rows": [
        {"board": "算力", "node": "weakening", "count": 2,
         "leader": {"code": "600002", "name": "龙一", "streak": 2},
         "ladderShape": {"first": 1, "two": 1, "threePlus": 0},
         "countSeries": [["2026-11-21", 1], ["2026-11-24", 2],
                         ["2026-11-25", 2]]},
    ]}


@pytest.fixture
def patch_heavy(monkeypatch):
    """重依赖 monkeypatch：板块宇宙/试盘行/晋级池/家数史。本文件以 fake 库走
    legacy 成员装配分支，主数据模式显式钉 legacy（断言不随运行环境漂移）。"""
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: False)
    monkeypatch.setattr("backend.services.jev.jiuyan_board.board_index",
                        lambda db, **kw: (
                            {"600002": "算力", "600100": "算力",
                             "000002": "机器人"},
                            {"nodes": 2, "codes": 3}))
    monkeypatch.setattr("backend.services.jev.jiuyan_board.board_attribution",
                        lambda db, rows, date=None: {})
    import backend.operations.auction_trial_derive as atd
    monkeypatch.setattr(atd, "load_trial_rows",
                        lambda db, date: ({}, {"state": "ok"}))
    import backend.operations.jev_relay_index as jri
    monkeypatch.setattr(jri, "_promotion_stats",
                        lambda db, prev_date, date, dataset_id: {
                            "ok": True, "base": ["600002", "000002"]})
    import backend.operations.jev_label_jiuyan as jl
    monkeypatch.setattr(jl, "trading_dates_before",
                        lambda db, date, n, **kw: ["2026-11-25"])
    import backend.operations.theme_leader_baseline as tlb
    monkeypatch.setattr(tlb, "board_count_history",
                        lambda db, date, days=3: {"机器人": [("2026-11-25", 3)]})


def _fake_db(matched=None, snap_ts=None, snap_rows=None):
    matched = {"600002": {"pct": 10.0, "amount": 10_000_000},
               "000002": {"pct": 9.99, "amount": 5_000_000}} \
        if matched is None else matched
    cols = {"hotlist_jev_sector_nodes": FakeCol([_prev_nodes_doc()]),
            "kpl_auction_matched": FakeCol([{"_id": _DATE, "rows": matched}])}
    if snap_ts is not None:
        cols["market_quotes_auction"] = FakeCol([
            {"_id": _DATE, "ts": snap_ts, "late": False,
             "rows": snap_rows or {}}])
    else:
        cols["market_quotes_auction"] = FakeCol([])
    return FakeDB(cols)


def _recorder(pcts_by_code=None, fail_on_call=()):
    """腾讯 fetch 假件：记录每批入参；fail_on_call 中的第 N 次调用抛异常。"""
    calls: list[list[str]] = []

    def fn(chunk):
        calls.append(list(chunk))
        if len(calls) in fail_on_call:
            raise RuntimeError("boom")
        items = {c: {"bidding_pct": p} for c, p in (pcts_by_code or {}).items()
                 if c in set(chunk)}
        return {"ok": True, "items": items, "missing": []}

    fn.calls = calls
    return fn


# ── 竞价承接五态 ──

def test_board_continuation_states_and_min_cov_boundary():
    assert board_continuation(n1=None, n0a_raw=2, member_n=5, known_n=5) == "unknown"
    assert board_continuation(n1=0, n0a_raw=0, member_n=5, known_n=5) == "none_prev"
    assert board_continuation(n1=3, n0a_raw=1, member_n=0, known_n=0) == "unknown"
    assert board_continuation(n1=3, n0a_raw=1, member_n=10, known_n=8) == "unknown"
    # 恰 0.9 覆盖率判可判；9/10 与 0.9 同为双精度最近值，边界成立
    assert board_continuation(n1=3, n0a_raw=1, member_n=10, known_n=9) == "partial"
    assert board_continuation(n1=3, n0a_raw=0, member_n=10, known_n=10) == "zero"
    assert board_continuation(n1=3, n0a_raw=3, member_n=10, known_n=10) == "full"
    assert board_continuation(n1=3, n0a_raw=4, member_n=10, known_n=10) == "full"


# ── 行情源优先级与预算 ──

def test_fetch_matched_priority_and_no_fetch_for_matched_codes(patch_heavy):
    db = _fake_db(snap_ts=_gate_ms() + 60_000,
                  snap_rows={"600100": {"pct": 9.81}})
    rec = _recorder({"600002": 7.7, "600100": 9.81})
    now = datetime(2026, 11, 26, 9, 26, 10, tzinfo=_SH)
    pcts, state = asn.fetch_full_market_pcts(
        db, _DATE, ["600002", "000002", "600100"], now=now, fetch_fn=rec)
    # matched 权威优先：600002 保持 matched 值，不落腾讯值
    assert pcts["600002"] == 10.0 and pcts["000002"] == 9.99
    # 仅缺码 600100 发外呼；快照在腾讯全覆盖后不再消费
    assert rec.calls == [["600100"]]
    assert pcts["600100"] == 9.81
    assert state["matchedN"] == 2 and state["tencentN"] == 1
    assert state["snapshotN"] == 0 and state["snapshotUsed"] is False
    assert state["requests"] == 1 and state["missingN"] == 0
    assert state["truncatedN"] == 0 and state["reason"] is None


def test_fetch_window_chunking_budget(patch_heavy):
    db = _fake_db(matched={})
    codes = [f"{i:06d}" for i in range(1, 651)]        # 650 码 → 3 批
    rec = _recorder({c: 5.0 for c in codes})
    now = datetime(2026, 11, 26, 9, 26, 30, tzinfo=_SH)
    pcts, state = asn.fetch_full_market_pcts(db, _DATE, codes, now=now,
                                             fetch_fn=rec)
    assert [len(c) for c in rec.calls] == [300, 300, 50]
    assert all(len(c) <= 300 for c in rec.calls)
    assert rec.calls[0][0] == "000001" and rec.calls[2][-1] == "000650"
    assert state["requests"] == 3 and state["tencentN"] == 650
    assert state["missingN"] == 0 and state["reason"] is None


def test_fetch_truncates_above_3000_and_discloses(patch_heavy):
    db = _fake_db(matched={})
    codes = [f"{i:06d}" for i in range(1, 3501)]       # 3500 码 → 截 3000
    rec = _recorder({c: 5.0 for c in codes})
    now = datetime(2026, 11, 26, 9, 26, 30, tzinfo=_SH)
    pcts, state = asn.fetch_full_market_pcts(db, _DATE, codes, now=now,
                                             fetch_fn=rec)
    assert state["truncatedN"] == 500
    assert state["requests"] == 10                     # ≤10 批预算
    assert all(len(c) == 300 for c in rec.calls)
    assert len(pcts) == 3000 and state["tencentN"] == 3000
    # 截断码落入快照补源；快照缺档 → 保持缺席并披露
    assert state["missingN"] == 500
    assert state["snapshotUsed"] is False
    assert "快照缺档" in (state["reason"] or "")


def test_fetch_dry_run_never_calls_outbound(patch_heavy):
    db = _fake_db(snap_ts=_gate_ms() + 60_000,
                  snap_rows={"600100": {"pct": 9.81}})
    rec = _recorder({"600100": 9.81})
    pcts, state = asn.fetch_full_market_pcts(
        db, _DATE, ["600002", "600100"], dry_run=True,
        now=datetime(2026, 11, 26, 9, 26, 10, tzinfo=_SH), fetch_fn=rec)
    assert rec.calls == []
    assert state["requests"] == 0 and state["tencentN"] == 0
    # dry_run 允许 ts ≥ 09:25 的快照档补源
    assert pcts["600100"] == 9.81
    assert state["snapshotN"] == 1 and state["snapshotUsed"] is True


def test_fetch_snapshot_ts_gate(patch_heavy):
    # ts ≥ 当日 09:25 → 可用
    db_ok = _fake_db(matched={}, snap_ts=_gate_ms(),
                     snap_rows={"600100": {"pct": 9.0}})
    pcts, state = asn.fetch_full_market_pcts(
        db_ok, _DATE, ["600100"], dry_run=True,
        now=datetime(2026, 11, 26, 9, 0, 0, tzinfo=_SH), fetch_fn=_recorder())
    assert pcts == {"600100": 9.0}
    assert state["snapshotUsed"] is True and state["missingN"] == 0
    # ts < 当日 09:25（9:20 虚拟匹配口径）→ 不可判，缺席披露
    db_stale = _fake_db(matched={}, snap_ts=_gate_ms() - 60_000,
                        snap_rows={"600100": {"pct": 9.0}})
    pcts2, state2 = asn.fetch_full_market_pcts(
        db_stale, _DATE, ["600100"], dry_run=True,
        now=datetime(2026, 11, 26, 9, 0, 0, tzinfo=_SH), fetch_fn=_recorder())
    assert pcts2 == {} and state2["snapshotUsed"] is False
    assert state2["missingN"] == 1
    assert "09:25" in (state2["reason"] or "")


def test_fetch_out_of_window_no_outbound_snapshot_still_gated(patch_heavy):
    db = _fake_db(matched={}, snap_ts=_gate_ms() + 60_000,
                  snap_rows={"600100": {"pct": 9.0}})
    rec = _recorder({"600100": 9.0})
    # 窗外（09:31）不发外呼；ts 达标的快照档仍可补源
    pcts, state = asn.fetch_full_market_pcts(
        db, _DATE, ["600100"], now=datetime(2026, 11, 26, 9, 31, 0, tzinfo=_SH),
        fetch_fn=rec)
    assert rec.calls == [] and state["requests"] == 0
    assert pcts == {"600100": 9.0} and state["snapshotN"] == 1
    # now 非当日 → 同样不外呼（历史日无竞价窗口）
    rec2 = _recorder({"600100": 9.0})
    pcts2, state2 = asn.fetch_full_market_pcts(
        db, _DATE, ["600100"],
        now=datetime(2026, 11, 27, 9, 26, 0, tzinfo=_SH), fetch_fn=rec2)
    assert rec2.calls == [] and state2["requests"] == 0
    assert pcts2 == {"600100": 9.0}


def test_fetch_error_keeps_partial_and_no_retry(patch_heavy):
    db = _fake_db(matched={})
    codes = [f"{i:06d}" for i in range(1, 601)]        # 600 码 → 2 批
    rec = _recorder({c: 5.0 for c in codes}, fail_on_call={2})
    now = datetime(2026, 11, 26, 9, 26, 10, tzinfo=_SH)
    pcts, state = asn.fetch_full_market_pcts(db, _DATE, codes, now=now,
                                             fetch_fn=rec)
    # 第 1 批已得保留；第 2 批异常即停，无重试（调用次数=已发批数）
    assert len(rec.calls) == 2 and state["requests"] == 2
    assert len(pcts) == 300
    assert state["tencentN"] == 300 and state["missingN"] == 300
    assert "tencent_fetch_failed" in (state["reason"] or "")


# ── 装配层注入位 ──

def test_load_inputs_injected_snap_rows_bypasses_snapshot(patch_heavy):
    db = _fake_db()                                    # 快照档在库但应被绕开
    db["market_quotes_auction"].docs = []
    inputs = asn.load_auction_board_inputs(
        db, _DATE, snap_rows={"600100": {"pct": 9.81}})
    assert inputs["snap_rows"] == {"600100": {"pct": 9.81}}
    assert inputs["meta"]["snapshotN"] == 1
    rd = asn.auction_board_readings(inputs, "算力")
    assert rd["n0aRaw"] == 2 and rd["pctMiss"] == 0    # 注入行充当池外补源
    # 注入空行=池外补源缺席，fail-visible 披露不伪 0
    inputs_empty = asn.load_auction_board_inputs(db, _DATE, snap_rows={})
    assert inputs_empty["meta"]["snapshotN"] == 0
    assert inputs_empty["meta"].get("snapshotMissing")


# ── 读数与冻结结算行逐键等值 ──

_ROW_KEYS = asn._SETTLE_ROW_KEYS


def test_auction_board_readings_matches_settle_rows_wzs(patch_heavy):
    db = _fake_db(snap_ts=_gate_ms() + 60_000,
                  snap_rows={"600100": {"pct": 9.81, "amount": 20_000_000}})
    doc = asn.settle_auction_sector_nodes(db, _DATE)
    inputs = asn.load_auction_board_inputs(db, _DATE)
    for row in doc["rows"]:
        rd = asn.auction_board_readings(inputs, row["board"])
        for k in _ROW_KEYS:
            assert rd[k] == row[k], (row["board"], k)
    row = doc["rows"][0]
    assert row["node"] == "auction_wzs" and row["promA"] == 1
    assert row["amountObs"] == pytest.approx(30_000_000)


def test_auction_board_readings_matches_settle_rows_ice_and_partial(patch_heavy):
    # 冰点场景：昨日主升 + 竞价零涨停 + 龙一未续
    db = _fake_db(snap_ts=_gate_ms() + 60_000,
                  snap_rows={"600100": {"pct": 1.0, "amount": 2e6}})
    db["hotlist_jev_sector_nodes"].docs[0]["rows"][0].update(
        {"node": "mainline", "count": 5})
    db["kpl_auction_matched"].docs[0]["rows"]["600002"] = {
        "pct": 1.5, "amount": 1e6}
    doc = asn.settle_auction_sector_nodes(db, _DATE)
    inputs = asn.load_auction_board_inputs(db, _DATE)
    for row in doc["rows"]:
        rd = asn.auction_board_readings(inputs, row["board"])
        for k in _ROW_KEYS:
            assert rd[k] == row[k], (row["board"], k)
    assert doc["rows"][0]["node"] == "auction_ice"
    # 部分缺员场景：n0a=0 不可证伪 → 行 n0a=None 而 n0aRaw 保留原始 0
    db2 = _fake_db(snap_ts=_gate_ms() + 60_000,
                   snap_rows={"000002": {"pct": 0.5, "amount": 3e6}})
    db2["hotlist_jev_sector_nodes"].docs[0]["rows"][0].update(
        {"node": "mainline", "count": 5})
    db2["kpl_auction_matched"].docs[0]["rows"]["600002"] = {
        "pct": 1.5, "amount": 1e6}
    doc2 = asn.settle_auction_sector_nodes(db2, _DATE)
    inputs2 = asn.load_auction_board_inputs(db2, _DATE)
    for row in doc2["rows"]:
        rd = asn.auction_board_readings(inputs2, row["board"])
        for k in _ROW_KEYS:
            assert rd[k] == row[k], (row["board"], k)
    assert doc2["rows"][0]["node"] == "unknown"
    rd2 = asn.auction_board_readings(inputs2, "算力")
    assert rd2["n0a"] is None and rd2["n0aRaw"] == 0
    # 覆盖率 1/2 < 0.9 → 承接态不可考（零涨停也不可证伪为真 0）
    assert rd2["cont"] == "unknown"
    assert rd2["knownN"] == 1 and rd2["memberN"] == 2


# ── 打标链读数入口 ──

def test_leader_strict_injects_outbound_pcts_into_readings(patch_heavy):
    db = _fake_db(snap_ts=_gate_ms() + 60_000,
                  snap_rows={"600100": {"pct": 9.81}})
    rec = _recorder({"600100": 9.81})
    now = datetime(2026, 11, 26, 9, 26, 10, tzinfo=_SH)
    readings, state = asn.leader_board_readings(
        db, _DATE, ["算力"], strict=True, now=now, fetch_fn=rec)
    rd = readings["算力"]
    # 需行情码=成员 ∪ 龙一；matched 覆盖龙一 600002，仅缺码 600100 外呼
    assert rec.calls == [["600100"]]
    # 注入行进入读数：n0aRaw/cont/leaderSealed 均含撮合后口径
    assert rd["n0aRaw"] == 2 and rd["n0a"] == 2
    assert rd["cont"] == "full"
    assert rd["leaderSealed"] is True                  # matched 权威优先
    assert rd["promA"] == 1 and rd["node"] == "auction_wzs"
    assert rd["ladder"] == {"first": 1, "two": 1, "threePlus": 0}
    assert rd["prevLeader"] == {"code": "600002", "name": "龙一", "streak": 2}
    assert rd["countSeries"] == [["2026-11-21", 1], ["2026-11-24", 2],
                                 ["2026-11-25", 2]]
    assert rd["inPrevDoc"] is True
    assert rd["prevDate"] == "2026-11-25"
    assert state["proxy"] is False                     # strict 恒 False
    assert state["requests"] == 1 and state["readingsN"] == 1
    assert state["boardsN"] == 1


def test_leader_display_uses_history_snapshot_with_proxy_flag(patch_heavy):
    # 快照 ts 早于 09:25（9:20 虚拟匹配口径）：读口展示照用，proxy=True
    db = _fake_db(snap_ts=_gate_ms() - 60_000,
                  snap_rows={"600100": {"pct": 9.81}})
    rec = _recorder({"600100": 9.81})
    readings, state = asn.leader_board_readings(
        db, _DATE, ["算力"], strict=False, fetch_fn=rec)
    assert rec.calls == [] and state["requests"] == 0  # 零外呼
    rd = readings["算力"]
    assert rd["n0aRaw"] == 2 and rd["leaderSealed"] is True
    assert state["proxy"] is True
    assert state["snapshotUsed"] is True
    assert state["snapshotTs"] == _gate_ms() - 60_000
    # 快照 ts 达标（≥09:25）→ proxy=False
    db2 = _fake_db(snap_ts=_gate_ms() + 60_000,
                   snap_rows={"600100": {"pct": 9.81}})
    _, state2 = asn.leader_board_readings(db2, _DATE, ["算力"], strict=False)
    assert state2["proxy"] is False


def test_leader_board_outside_rows_set_produces_reading(patch_heavy):
    # 机器人不在 T-1 行集（无行无龙头，家数史兜底 n1=3）：成员行情照取
    # （000002 已在 matched，零外呼），读数仍产出
    db = _fake_db(snap_ts=_gate_ms() + 60_000)
    rec = _recorder({"000002": 9.99})
    readings, state = asn.leader_board_readings(
        db, _DATE, ["机器人"], strict=True,
        now=datetime(2026, 11, 26, 9, 26, 10, tzinfo=_SH), fetch_fn=rec)
    assert rec.calls == []
    rd = readings["机器人"]
    assert rd is not None
    assert rd["inPrevDoc"] is False and rd["prevLeader"] is None
    assert rd["memberN"] == 1 and rd["knownN"] == 1 and rd["n0aRaw"] == 1
    assert rd["n1"] == 3                               # 家数史尾值兜底
    assert rd["cont"] == "partial"                     # 1 < 3
    assert rd["prevNode"] is None and rd["prevFirst"] is None
    assert rd["ladder"] == {"first": None, "two": None, "threePlus": None}
    assert rd["countSeries"] == []
    assert state["boardsN"] == 1 and state["readingsN"] == 1
    assert state["proxy"] is False


def test_leader_board_count_hist_only_members_fetched(patch_heavy):
    """T-1 档无行但家数史可考的板块：成员进需码集，窗内缺码走腾讯补齐后承接态可判。"""
    db = _fake_db(matched={"600002": {"pct": 10.0, "amount": 10_000_000}},
                  snap_ts=_gate_ms() - 60_000)       # 快照=虚拟匹配口径，严格口径不可用
    rec = _recorder({"000002": 1.2})
    readings, state = asn.leader_board_readings(
        db, _DATE, ["机器人"], strict=True,
        now=datetime(2026, 11, 26, 9, 26, 10, tzinfo=_SH), fetch_fn=rec)
    assert rec.calls == [["000002"]]
    rd = readings["机器人"]
    assert rd["inPrevDoc"] is False and rd["n1"] == 3
    assert rd["knownN"] == 1 and rd["n0aRaw"] == 0 and rd["cont"] == "zero"
    assert state["tencentN"] == 1 and state["snapshotUsed"] is False
    # 昨日封板家数全不可考的板块（不在 T-1 档、无家数史）不取成员行情
    rec2 = _recorder({"600100": 5.0})
    readings2, _state2 = asn.leader_board_readings(
        db, _DATE, ["未知板块"], strict=True,
        now=datetime(2026, 11, 26, 9, 26, 10, tzinfo=_SH), fetch_fn=rec2)
    assert rec2.calls == [] and readings2["未知板块"]["cont"] == "unknown"


# ── a2 需码集优先序与整板块截断 ──

def test_needed_quote_codes_in_order_priority(patch_heavy):
    """需码集优先序：T-1 档行序优先（板块内龙一代码优先、其后成员升序、
    matched 码剔除），其次不在档行但家数史可考的行集板块按名排序；
    跨板块去重保持首次出现序。"""
    db = _fake_db(matched={"600002": {"pct": 10.0, "amount": 1e7}})
    db["hotlist_jev_sector_nodes"].docs[0]["rows"] = [
        {"board": "乙板块", "node": "weakening", "count": 1,
         "leader": {"code": "700001", "name": "龙一"}},
        {"board": "算力", "node": "weakening", "count": 2,
         "leader": {"code": "600002", "name": "龙一"}},
    ]
    inputs = asn.load_auction_board_inputs(db, _DATE)
    # 机器人不在 T-1 档行集（行集=T-1 行 ∪ 试盘归属）：先不在需码序
    assert asn.needed_quote_codes_in_order(inputs) == ["700001", "600100"]
    # 试盘归属把家数史可考的机器人并入行集 → 第二优先层（按名排序）纳入
    inputs["boards"].add("机器人")
    assert asn.needed_quote_codes_in_order(inputs) == \
        ["700001", "600100", "000002"]


def _cap_inputs(matched):
    """整板块截断用例装配：T-1 档两行（乙板块/算力）+ 家数史可考的机器人。"""
    db = _fake_db(matched=matched)
    db["hotlist_jev_sector_nodes"].docs[0]["rows"] = [
        {"board": "乙板块", "node": "weakening", "count": 1,
         "leader": {"code": "700001", "name": "龙一"}},
        {"board": "算力", "node": "weakening", "count": 2,
         "leader": {"code": "600002", "name": "龙一"}},
    ]
    inputs = asn.load_auction_board_inputs(db, _DATE)
    inputs["boards"].add("机器人")
    return inputs


def test_cap_codes_by_board_whole_board(patch_heavy):
    """整板块截断：加入下一板块会超预算即停止，其后需要新行情码的板块全部进
    truncated_boards（不做板块内部分截取）；其后无需新码的板块不列入截断。"""
    inputs = _cap_inputs({"600002": {"pct": 10.0, "amount": 1e7}})
    ordered = ["乙板块", "算力", "机器人"]
    codes, truncated = asn.cap_codes_by_board(inputs, ordered, 2)
    assert codes == ["700001", "600100"] and truncated == ["机器人"]
    codes2, truncated2 = asn.cap_codes_by_board(inputs, ordered, 1)
    assert codes2 == ["700001"] and truncated2 == ["算力", "机器人"]
    codes3, truncated3 = asn.cap_codes_by_board(inputs, ordered, 10)
    assert codes3 == ["700001", "600100", "000002"] and truncated3 == []
    # 溢出点之后成员行情已全部在 matched 档的板块：不占预算、不列入截断
    inputs_m = _cap_inputs({"600002": {"pct": 10.0, "amount": 1e7},
                            "000002": {"pct": 9.99, "amount": 5e6}})
    codes_m, truncated_m = asn.cap_codes_by_board(inputs_m, ordered, 1)
    assert codes_m == ["700001"] and truncated_m == ["算力"]


# ── a2 读数层断零门（generation 参数） ──

def test_a2_readings_zero_carry_gates_vs_a1_default(patch_heavy):
    """generation 门：a2 覆盖达标判真 0（竞价涨停 0 家可证，不设承接档故同为
    不贴标）；撮合前口径门与预算截断门只作用 a2 且注记披露。"""
    db = _fake_db(snap_ts=_gate_ms() + 60_000,
                  snap_rows={"600100": {"pct": 1.0}})
    db["kpl_auction_matched"].docs[0]["rows"]["600002"] = {
        "pct": 1.5, "amount": 1e6}
    inputs = asn.load_auction_board_inputs(db, _DATE)
    rd_a2 = asn.auction_board_readings(inputs, "算力", generation="a2")
    assert rd_a2["node"] is None and rd_a2["n0a"] == 0    # 覆盖 2/2 → 真 0 可证
    rd_a1 = asn.auction_board_readings(inputs, "算力")
    assert rd_a1["node"] is None                    # a1 默认同；差在断零门
    inputs_p = asn.load_auction_board_inputs(db, _DATE)
    inputs_p["snapshot_proxy"] = True
    rd_p = asn.auction_board_readings(inputs_p, "算力", generation="a2")
    assert rd_p["node"] == "unknown" and rd_p["n0a"] is None
    assert rd_p["cont"] == "unknown"            # 承接态与断零门同口径
    assert any("快照为撮合前口径，竞价涨停 0 家不可证" in n for n in rd_p["notes"])
    rd_p1 = asn.auction_board_readings(inputs_p, "算力")
    assert rd_p1["node"] is None                    # a1 默认不受该门影响
    inputs_t = asn.load_auction_board_inputs(db, _DATE)
    inputs_t["fetch_truncated_boards"] = {"算力"}
    rd_t = asn.auction_board_readings(inputs_t, "算力", generation="a2")
    assert rd_t["node"] == "unknown" and rd_t["n0a"] is None
    assert any("行情预算截断，成员竞价涨幅不可考" in n for n in rd_t["notes"])
    # 下界读法不设门：撮合前口径只阻断原始 0，n0a≥1 读数照出
    db2 = _fake_db(snap_ts=_gate_ms() + 60_000,
                   snap_rows={"600100": {"pct": 1.0}})
    db2["kpl_auction_matched"].docs[0]["rows"]["600002"] = {
        "pct": 9.95, "amount": 1e6}
    inputs2 = asn.load_auction_board_inputs(db2, _DATE)
    inputs2["snapshot_proxy"] = True
    rd2 = asn.auction_board_readings(inputs2, "算力", generation="a2")
    assert rd2["n0a"] == 1 and rd2["node"] is None
    # 预算截断门无条件：被截板块即使原始有涨停也按不可考走
    inputs2["fetch_truncated_boards"] = {"算力"}
    rd3 = asn.auction_board_readings(inputs2, "算力", generation="a2")
    assert rd3["n0a"] is None and rd3["node"] == "unknown"
    assert any("行情预算截断，成员竞价涨幅不可考" in n for n in rd3["notes"])


def test_a2_readings_coverage_gate_boundary(patch_heavy, monkeypatch):
    """断零覆盖门（读数层）：恰 0.9 覆盖可判（真 0），低于 → 不可考 unknown。"""
    codes = [str(600100 + i) for i in range(10)]

    def _idx(db_, **kw):
        return {c: "算力" for c in codes}, {"nodes": 1, "codes": 10}

    monkeypatch.setattr("backend.services.jev.jiuyan_board.board_index", _idx)
    db = _fake_db(snap_ts=_gate_ms() + 60_000,
                  snap_rows={"999999": {"pct": 1.0}})
    db["kpl_auction_matched"].docs[0]["rows"] = {
        c: {"pct": 1.0} for c in codes[:9]}
    db["hotlist_jev_sector_nodes"].docs[0]["rows"][0].update({"count": 5})
    inputs = asn.load_auction_board_inputs(db, _DATE)
    rd = asn.auction_board_readings(inputs, "算力", generation="a2")
    assert rd["memberN"] == 10 and rd["knownN"] == 9
    assert rd["n0a"] == 0 and rd["node"] is None
    db2 = _fake_db(snap_ts=_gate_ms() + 60_000,
                   snap_rows={"999999": {"pct": 1.0}})
    db2["kpl_auction_matched"].docs[0]["rows"] = {
        c: {"pct": 1.0} for c in codes[:8]}
    db2["hotlist_jev_sector_nodes"].docs[0]["rows"][0].update({"count": 5})
    inputs2 = asn.load_auction_board_inputs(db2, _DATE)
    rd2 = asn.auction_board_readings(inputs2, "算力", generation="a2")
    assert rd2["knownN"] == 8 and rd2["n0a"] is None and rd2["n0aRaw"] == 0
    assert rd2["node"] == "unknown"


# ── 打标链读数 generation 与截断披露 ──

def _wire_inputs():
    """打标链读数走线夹具（load_auction_board_inputs 打桩返回值）。"""
    return {
        "date": _DATE,
        "prev_rows": {"甲板块": {"leader": {"code": "600002", "name": "龙一"}},
                      "乙板块": {"leader": {"code": "700001", "name": "龙二"}}},
        "matched_rows": {},
        "snap_rows": {},
        "b_idx": {}, "b_meta": {},
        "canon": lambda s: s,
        "boards": {"甲板块", "乙板块"},
        "base_codes": set(), "base_by_board": {},
        "members_by_board": {"甲板块": ["600002", "600100"],
                             "乙板块": ["700001"]},
        "count_hist": {}, "meta": {"prevDate": "2026-11-25"},
    }


def test_leader_generation_and_truncation_disclosed(patch_heavy, monkeypatch):
    """打标链读数：state 带 generation（master 模式=a2）与 truncatedBoards
    （整板块截断披露；展示路径不设预算恒空）。"""
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: True)
    monkeypatch.setattr(asn, "load_auction_board_inputs",
                        lambda db, date: _wire_inputs())
    captured: dict = {}

    def fake_fetch(db_, date_, codes, **kw):
        captured["codes"] = list(codes)
        return ({c: 5.0 for c in codes},
                {"matchedN": 0, "tencentN": len(codes), "snapshotN": 0,
                 "requests": 1, "snapshotUsed": False, "snapshotTs": None,
                 "missingN": 0, "truncatedN": 0, "reason": None})

    monkeypatch.setattr(asn, "fetch_full_market_pcts", fake_fetch)
    monkeypatch.setattr(asn, "_PCT_FETCH_CHUNK", 2)
    monkeypatch.setattr(asn, "_PCT_FETCH_MAX_REQUESTS", 1)     # 预算=2 码
    # canon_boards 按名排序=[乙板块, 甲板块]：乙整块 1 码保留，甲整块 2 码截断
    readings, state = asn.leader_board_readings(
        FakeDB({}), _DATE, ["甲板块", "乙板块"], strict=True)
    assert captured["codes"] == ["700001"]
    assert state["generation"] == "a2"
    assert state["truncatedBoards"] == ["甲板块"]
    assert state["tencentN"] == 1 and state["requests"] == 1
    assert state["readingsN"] == 2 and state["proxy"] is False
    # 被截板块整体不可考（截断经 state.truncatedBoards 披露）
    cut = readings["甲板块"]
    assert cut["n0a"] is None and cut["node"] == "unknown"
    assert cut["knownN"] == 0
    # 展示路径（strict=False）零外呼、不设预算、truncatedBoards 恒空
    readings2, state2 = asn.leader_board_readings(
        FakeDB({}), _DATE, ["乙板块"], strict=False)
    assert state2["generation"] == "a2"
    assert state2["truncatedBoards"] == [] and state2["requests"] == 0


def test_leader_truncated_board_unjudgeable_with_matched_limit_up(
        patch_heavy, monkeypatch):
    """预算截断门：被截板块即使成员在 matched 档有涨停行（原始读数 ≥1）也整体
    记不可考，不按下界读法出数；注记披露截断原因。"""
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: True)

    def _inputs(db, date):
        wire = _wire_inputs()
        wire["matched_rows"] = {"600002": {"pct": 10.0, "amount": 1e6}}
        return wire

    src_empty = {"matchedN": 0, "tencentN": 0, "snapshotN": 0, "requests": 0,
                 "snapshotUsed": False, "snapshotTs": None,
                 "missingN": 0, "truncatedN": 0, "reason": None}
    monkeypatch.setattr(asn, "load_auction_board_inputs", _inputs)
    monkeypatch.setattr(asn, "fetch_full_market_pcts",
                        lambda db_, date_, codes, **kw: ({}, dict(src_empty)))
    monkeypatch.setattr(asn, "_PCT_FETCH_CHUNK", 1)
    monkeypatch.setattr(asn, "_PCT_FETCH_MAX_REQUESTS", 1)     # 预算=1 码
    readings, state = asn.leader_board_readings(
        FakeDB({}), _DATE, ["甲板块", "乙板块"], strict=True)
    assert state["generation"] == "a2"
    assert state["truncatedBoards"] == ["甲板块"]
    cut = readings["甲板块"]
    assert cut["knownN"] == 1 and cut["n0aRaw"] == 1    # matched 行计入原始读数
    assert cut["n0a"] is None and cut["node"] == "unknown"
    assert cut["cont"] == "unknown"
    assert any("行情预算截断，成员竞价涨幅不可考" in n for n in cut["notes"])


def test_leader_generation_legacy_default(patch_heavy, monkeypatch):
    """legacy 模式打标链读数：generation=a1，readings 与既有 a1 语义逐字一致。"""
    monkeypatch.setattr(asn, "load_auction_board_inputs",
                        lambda db, date: _wire_inputs())
    readings, state = asn.leader_board_readings(
        FakeDB({}), _DATE, ["乙板块"], strict=False)
    assert state["generation"] == "a1" and state["truncatedBoards"] == []
