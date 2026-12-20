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
    """重依赖 monkeypatch：板块宇宙/试盘行/晋级池/家数史。"""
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
