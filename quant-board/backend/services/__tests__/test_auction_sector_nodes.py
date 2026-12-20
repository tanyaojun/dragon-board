# -*- coding: utf-8 -*-
"""竞价冻结板块节点结算链测试（全 fake，零真库零网络；2026-11-26 方案 B）。

钉住：涨停判定单源 limit_rules、竞价涨幅两源优先级（matched→snapshot）、
T-1 档原料映射、冻结门 9:27:00、读触发结算幂等落库。
"""
from __future__ import annotations

import pytest

from backend.operations import auction_sector_nodes as asn
from backend.operations import auction_market_snapshot as ams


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
    def __init__(self, cols):
        self._cols = cols

    def __getitem__(self, name):
        return self._cols.setdefault(name, FakeCol())


def _prev_nodes_doc():
    return {"tradingDate": "2026-11-25", "status": "ok", "rows": [
        {"board": "算力", "node": "weakening", "count": 2,
         "leader": {"code": "600002", "name": "龙一"},
         "ladderShape": {"first": 1}},
    ]}


@pytest.fixture
def patch_heavy(monkeypatch):
    """重依赖 monkeypatch：板块宇宙/试盘行/晋级池/家数兜底。a1 用例以 fake 库走
    legacy 装配分支，主数据模式显式钉 legacy；a2 用例另以 master_a2 改钉 master。"""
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
    monkeypatch.setattr(tlb, "board_count_history", lambda db, date, days=3: {})


def _fake_db(date: str = "2026-11-26"):
    return FakeDB({
        "hotlist_jev_sector_nodes": FakeCol([_prev_nodes_doc()]),
        "kpl_auction_matched": FakeCol([{"_id": date, "rows": {
            "600002": {"pct": 10.0, "amount": 10_000_000},
            "000002": {"pct": 9.99, "amount": 5_000_000},
        }}]),
        "market_quotes_auction": FakeCol([{"_id": date, "ts": 1790000000,
                                           "late": False, "rows": {
            "600100": {"pct": 9.81, "amount": 20_000_000},
        }}]),
    })


def test_settle_wzs_and_two_source_priority(patch_heavy):
    """池内 matched 权威 + 池外快照补源：昨日转弱板块竞价先手定档；金额观察位聚合。"""
    db = _fake_db()
    doc = asn.settle_auction_sector_nodes(db, "2026-11-26")
    row = next(r for r in doc["rows"] if r["board"] == "算力")
    assert row["node"] == "auction_wzs"
    assert row["n0a"] == 2 and row["n1"] == 2 and row["promA"] == 1
    assert row["firstA"] == 1
    assert row["leaderSealed"] is True
    assert row["prevNode"] == "weakening"
    # 池内 300001（matched, 涨停封 1e7）+ 池外 600100（快照, 2e7）
    assert row["amountObs"] == pytest.approx(30_000_000)
    assert doc["status"] == "ok"
    assert doc["meta"]["srcMatchedN"] == 2 and doc["meta"]["srcSnapshotN"] == 1
    # settle 纯计算；落库在读口链（_persistable=ok 才固化）
    assert asn._persistable(doc)


def test_settle_ice_on_strong_prev(patch_heavy):
    """昨日主升 + 竞价零涨停 + 龙一竞价未涨停 → 竞价冰点（盘中未定）。"""
    db = _fake_db()
    db["hotlist_jev_sector_nodes"].docs[0]["rows"][0].update(
        {"node": "mainline", "count": 5})
    db["kpl_auction_matched"].docs[0]["rows"]["600002"] = {"pct": 1.5, "amount": 1e6}
    db["market_quotes_auction"].docs[0]["rows"]["600100"] = {"pct": 1.0, "amount": 2e6}
    doc = asn.settle_auction_sector_nodes(db, "2026-11-26")
    row = next(r for r in doc["rows"] if r["board"] == "算力")
    assert row["node"] == "auction_ice"
    assert any("盘中未定" in n for n in row["notes"])


def test_snapshot_missing_degrades_fail_visible(patch_heavy):
    """整档原料缺（快照缺档）：整档不产竞价标（node=None，两态不混用——
    unknown 仅限 ok 档内个别板块），原因注记披露；历史日 degraded 固化。"""
    db = _fake_db()
    db["market_quotes_auction"].docs = []
    db["kpl_auction_matched"].docs[0]["rows"] = {
        "600002": {"pct": 10.0, "amount": 1e7}}
    doc = asn.settle_auction_sector_nodes(db, "2026-11-26")
    row = next(r for r in doc["rows"] if r["board"] == "算力")
    assert row["node"] is None and row["basis"] == []
    assert any("整档原料缺" in n and "竞价快照缺档" in n for n in row["notes"])
    assert doc["meta"]["pctMissN"] == 2 and doc["meta"]["unknownN"] == 0
    assert doc["meta"].get("snapshotMissing")
    assert doc["status"] == "degraded"
    # 历史日 degraded 固化（原料终态）；当日 degraded 不固化
    assert asn._persistable(doc, "2020-01-01") is True
    today = asn.shanghai_now().strftime("%Y-%m-%d")
    assert asn._persistable(doc, today) is False


def test_partial_miss_blocks_fake_ice(patch_heavy):
    """ok 档内部分成员行情缺（快照在档）时 n0a=0 不可证伪为真 0 → 冰点不判
    （unknown），行级 pctMiss 披露。"""
    db = _fake_db()
    db["hotlist_jev_sector_nodes"].docs[0]["rows"][0].update(
        {"node": "mainline", "count": 5})
    db["kpl_auction_matched"].docs[0]["rows"]["600002"] = {"pct": 1.5, "amount": 1e6}
    # 快照在档但缺 600100（部分缺员，非整档缺）：留 000002 保快照非空
    db["market_quotes_auction"].docs[0]["rows"] = {
        "000002": {"pct": 0.5, "amount": 3e6}}
    doc = asn.settle_auction_sector_nodes(db, "2026-11-26")
    row = next(r for r in doc["rows"] if r["board"] == "算力")
    assert row["node"] == "unknown"
    assert row["n0a"] is None and row["pctMiss"] == 1
    assert any("成员行情缺 1 家" in n for n in row["notes"])
    assert doc["status"] == "ok"


def test_leader_unresolvable_strong_prev_unknown(patch_heavy):
    """龙一不在行情档 → leader_sealed 不可考：昨日强势+0 家走 unknown（不伪冰点）。"""
    db = _fake_db()
    db["hotlist_jev_sector_nodes"].docs[0]["rows"][0].update(
        {"node": "mainline", "count": 5, "leader": {"code": "999999", "name": "龙一"}})
    db["kpl_auction_matched"].docs[0]["rows"]["600002"] = {"pct": 1.5, "amount": 1e6}
    db["market_quotes_auction"].docs[0]["rows"]["600100"] = {"pct": 1.0, "amount": 2e6}
    doc = asn.settle_auction_sector_nodes(db, "2026-11-26")
    row = next(r for r in doc["rows"] if r["board"] == "算力")
    assert row["node"] == "unknown"
    assert row["leaderSealed"] is None
    assert any("冰点不可判" in n for n in row["notes"])


def test_prom_pool_not_ok_disclosed(patch_heavy):
    """封板池 ok=False（如韭研 final 缺）→ promPoolError 披露，promA 不可算不伪 0。"""
    import backend.operations.jev_relay_index as jri
    from backend.operations import auction_sector_nodes as _a
    db = _fake_db()
    # patch_heavy 已替换 jri._promotion_stats；直接在 settle 的 import 源上再打 4 参版
    import unittest.mock as mock
    with mock.patch.object(jri, "_promotion_stats",
                           lambda db, pd, d, dataset_id: {"ok": False, "reason": "韭研 final 缺失"}):
        doc = asn.settle_auction_sector_nodes(db, "2026-11-26")
    assert doc["meta"].get("promPoolError") == "韭研 final 缺失"
    row = next(r for r in doc["rows"] if r["board"] == "算力")
    assert row["promA"] is None


def test_settle_prom_a_zero_for_board_without_index_members(patch_heavy):
    """T-1 档有行但 board_index 无成员的板块：冻结档默认口径 promA=0
    （昨日封板池整体可算，池内无该板块成员=真 0，与结算输出逐键等值）；
    节点标签维持不可判（与无成员时 n0a 不可考一致）。"""
    db = _fake_db()
    db["hotlist_jev_sector_nodes"].docs[0]["rows"].append(
        {"board": "JEPA", "node": "weakening", "count": 2,
         "leader": {"code": "700001", "name": "龙一"}})
    doc = asn.settle_auction_sector_nodes(db, "2026-11-26")
    row = next(r for r in doc["rows"] if r["board"] == "JEPA")
    assert row["promA"] == 0
    assert row["node"] == "unknown"
    assert any("不可考" in n for n in row["notes"])
    other = next(r for r in doc["rows"] if r["board"] == "算力")
    assert other["promA"] == 1
    assert other["node"] == "auction_wzs"


def test_prom_a_none_when_no_members_only_via_explicit_flag(patch_heavy):
    """证据对照口径（显式参数 prom_none_when_no_members=True）：板块无产业树
    成员 → promA=None（成员口径不可考不伪 0）；同一输入默认口径仍为 0；
    昨日封板池整体不可算时两种口径均为 None。"""
    db = _fake_db()
    inputs = asn.load_auction_board_inputs(db, "2026-11-26")
    inputs["boards"].add("JEPA")
    rd_evidence = asn.auction_board_readings(inputs, "JEPA",
                                             prom_none_when_no_members=True)
    assert rd_evidence["promA"] is None
    rd_frozen = asn.auction_board_readings(inputs, "JEPA")
    assert rd_frozen["promA"] == 0
    inputs_no_pool = asn.load_auction_board_inputs(db, "2026-11-26")
    inputs_no_pool["base_by_board"] = {}
    rd_no_pool = asn.auction_board_readings(inputs_no_pool, "算力",
                                            prom_none_when_no_members=True)
    assert rd_no_pool["promA"] is None


def test_n1_fallback_ignores_bool_count(patch_heavy):
    """T-1 行 count 为 bool（True/False 是 int 子类）不当作家数：走家数史兜底
    （有尾值取尾值，无值 None 不伪 0）。"""
    import backend.operations.theme_leader_baseline as tlb
    db = _fake_db()
    db["hotlist_jev_sector_nodes"].docs[0]["rows"][0]["count"] = True
    # 家数史有尾值 → 取尾值 3
    import unittest.mock as mock
    with mock.patch.object(tlb, "board_count_history",
                           lambda db_, date_, days=3: {"算力": [("2026-11-25", 3)]}):
        doc = asn.settle_auction_sector_nodes(db, "2026-11-26")
    row = next(r for r in doc["rows"] if r["board"] == "算力")
    assert row["n1"] == 3
    # 家数史无值 → None（不伪 0、不取 True）
    db2 = _fake_db()
    db2["hotlist_jev_sector_nodes"].docs[0]["rows"][0]["count"] = True
    doc2 = asn.settle_auction_sector_nodes(db2, "2026-11-26")
    row2 = next(r for r in doc2["rows"] if r["board"] == "算力")
    assert row2["n1"] is None


def test_leader_strict_keeps_assembly_snapshot_ts(patch_heavy, monkeypatch):
    """strict 路径 fetch state 的 snapshotTs 为 None（如腾讯窗口全覆盖）时保留
    装配层原快照 ts 披露；有值时照常覆写。"""
    db = _fake_db()
    captured: dict = {}
    real_readings = asn.auction_board_readings

    def spy(inputs, b, **kw):
        captured["ts"] = inputs["meta"]["snapshotTs"]
        return real_readings(inputs, b, **kw)

    monkeypatch.setattr(asn, "auction_board_readings", spy)
    monkeypatch.setattr(asn, "fetch_full_market_pcts",
                        lambda db_, date_, codes, **kw:
                        ({}, {"snapshotTs": None, "missingN": len(codes),
                              "reason": None}))
    _readings, state = asn.leader_board_readings(db, "2026-11-26", ["算力"])
    assert state["snapshotTs"] is None
    assert captured["ts"] == 1790000000          # 装配层 market_quotes_auction ts
    monkeypatch.setattr(asn, "fetch_full_market_pcts",
                        lambda db_, date_, codes, **kw:
                        ({}, {"snapshotTs": 555, "missingN": len(codes),
                              "reason": None}))
    _readings, state = asn.leader_board_readings(db, "2026-11-26", ["算力"])
    assert state["snapshotTs"] == 555
    assert captured["ts"] == 555


def test_freeze_gate(monkeypatch):
    """冻结门 9:27:00：历史日可算、当日未过窗不可算、未来日不可算。"""
    real_now = asn.shanghai_now

    def fake_now(h=10, m=0, s=0):
        n = real_now()
        return n.replace(hour=h, minute=m, second=s, microsecond=0)

    assert asn.auction_nodes_due("2020-01-01") is True
    monkeypatch.setattr(asn, "shanghai_now",
                        lambda: fake_now(9, 26, 59))
    today = real_now().strftime("%Y-%m-%d")
    assert asn.auction_nodes_due(today) is False
    monkeypatch.setattr(asn, "shanghai_now",
                        lambda: fake_now(9, 27, 0))
    assert asn.auction_nodes_due(today) is True
    assert asn.auction_nodes_due("2099-01-01") is False


def test_load_read_then_settle(patch_heavy, monkeypatch):
    """读口单实现：未过窗 not_due；过窗读触发结算落库；冻结档直取。"""
    real_now = asn.shanghai_now
    date = real_now().strftime("%Y-%m-%d")
    db = _fake_db(date=date)
    monkeypatch.setattr(asn, "shanghai_now",
                        lambda: real_now().replace(hour=9, minute=20, second=0,
                                                   microsecond=0))
    doc, state = asn.load_auction_sector_nodes(db, date)
    assert doc is None and state["state"] == "not_due"
    monkeypatch.setattr(asn, "shanghai_now",
                        lambda: real_now().replace(hour=9, minute=30, second=0,
                                                   microsecond=0))
    doc, state = asn.load_auction_sector_nodes(db, date)
    assert doc and state["state"] == "settled"
    assert db[asn.COLLECTION].replaced
    # 二次读直取冻结档（无新结算）
    before = len(db[asn.COLLECTION].replaced)
    doc2, state2 = asn.load_auction_sector_nodes(db, date)
    assert state2["state"] == "frozen"
    assert len(db[asn.COLLECTION].replaced) == before


def test_load_degraded_today_not_persisted(patch_heavy, monkeypatch):
    """当日 degraded 读口返回计算结果但不固化（settled_unpersisted，防污染）。"""
    real_now = asn.shanghai_now
    date = real_now().strftime("%Y-%m-%d")
    db = _fake_db(date=date)
    db["market_quotes_auction"].docs = []
    db["kpl_auction_matched"].docs[0]["rows"] = {
        "600002": {"pct": 10.0, "amount": 1e7}}
    monkeypatch.setattr(asn, "shanghai_now",
                        lambda: real_now().replace(hour=9, minute=30, second=0,
                                                   microsecond=0))
    doc, state = asn.load_auction_sector_nodes(db, date)
    assert doc and doc["status"] == "degraded"
    assert state["state"] == "settled_unpersisted"
    assert not db[asn.COLLECTION].replaced


def test_load_degraded_historical_persisted(patch_heavy):
    """历史日 degraded 固化（原料终态，快照永不再来）：首次读落库，二次读直取。"""
    db = _fake_db()
    db["market_quotes_auction"].docs = []
    db["kpl_auction_matched"].docs[0]["rows"] = {
        "600002": {"pct": 10.0, "amount": 1e7}}
    doc, state = asn.load_auction_sector_nodes(db, "2026-11-26")
    assert doc and doc["status"] == "degraded"
    assert state["state"] == "settled"
    assert db[asn.COLLECTION].replaced
    doc2, state2 = asn.load_auction_sector_nodes(db, "2026-11-26")
    assert state2["state"] == "frozen"


def test_load_concurrent_reads_settle_once(patch_heavy, monkeypatch):
    """同日结算串行：并发读口（多标签页轮询）只结算并落库一次，其余读直取冻结档。"""
    import threading
    import time
    real_now = asn.shanghai_now
    date = real_now().strftime("%Y-%m-%d")
    db = _fake_db(date=date)
    monkeypatch.setattr(asn, "shanghai_now",
                        lambda: real_now().replace(hour=9, minute=30, second=0,
                                                   microsecond=0))
    calls: list[str] = []

    def slow_settle(db_, date_, *, now=None, fetch_fn=None):
        calls.append(date_)
        time.sleep(0.05)
        return {"_id": f"{date_}:AUCTION_SECTOR_NODES", "tradingDate": date_,
                "kind": "auction_sector_nodes", "version": "a1", "status": "ok",
                "degraded": False, "rows": [{"board": "算力", "node": None}],
                "meta": {}}

    monkeypatch.setattr(asn, "settle_auction_sector_nodes", slow_settle)
    results: list = []

    def read():
        results.append(asn.load_auction_sector_nodes(db, date))

    threads = [threading.Thread(target=read) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert calls == [date]
    assert len(db[asn.COLLECTION].replaced) == 1
    assert sorted(s["state"] for _d, s in results) == ["frozen"] * 7 + ["settled"]
    assert all(d is not None for d, _s in results)


# ── 全市场竞价快照落库 ──

class FakeRedis:
    def __init__(self, rows, ts):
        self._rows = rows
        self._ts = ts

    def hgetall(self, key):
        return self._rows

    def get(self, key):
        return self._ts


def test_capture_snapshot_writes_db(monkeypatch):
    """9:26:35 快照抄写：Redis 全市场快照 → market_quotes_auction 落库（幂等）。"""
    import json
    rows = {"600002": json.dumps({"f2": 10.5, "f3": 10.0, "f6": 1e7}),
            "sz600100": json.dumps({"f2": 10.5, "f3": 9.81, "f6": 2e7}),
            "bad": "not-json"}
    monkeypatch.setattr("backend.market_proxy.redis_client.get_hotlist_redis_client",
                        lambda: FakeRedis(rows, 1790000000))
    monkeypatch.setattr("backend.market_proxy.quotes.market_quotes_redis_key",
                        lambda prefix=None: "market:quotes")
    db = FakeDB({})
    r = ams.capture_auction_snapshot(db, date="2026-11-26")
    assert r["ok"] and r["captured"] == 2
    doc = db["market_quotes_auction"].docs[0]
    assert doc["rows"]["600100"]["pct"] == 9.81
    assert doc["ts"] == 1790000000
    # 空快照不落库（不伪快照）
    monkeypatch.setattr("backend.market_proxy.redis_client.get_hotlist_redis_client",
                        lambda: FakeRedis({}, None))
    assert ams.capture_auction_snapshot(db, date="2026-11-27")["ok"] is False


# ── a2 结算（master 模式出标代际；legacy 逐字保持 a1） ──

_SM_MASTER = "sector_master"
_SM_ALIAS = "sector_master_alias"
_SM_SNAPSHOT = "sector_master_snapshot"


class _MasterCol(FakeCol):
    """主数据假列：store.entities/aliases 走 find 全量读。"""

    def find(self, q=None, proj=None):
        return [dict(d) for d in self.docs]


def _master_db(date: str):
    """a2 结算夹具库：主数据两实体（算力 sm-0001 / 光伏 sm-0002）+ T-1 档两行
    （一行带 sectorId、一行旧名走别名解析）+ matched/snapshot 行情。"""
    gate = asn._auction_day_gate_ms(date)
    return FakeDB({
        _SM_MASTER: _MasterCol([
            {"_id": "_release", "version": "v1"},
            {"_id": "sm-0001", "name": "算力", "type": "industry",
             "status": "active", "parents": []},
            {"_id": "sm-0002", "name": "光伏", "type": "industry",
             "status": "active", "parents": []},
        ]),
        _SM_ALIAS: _MasterCol([
            {"_id": "算力", "sectorId": "sm-0001", "state": "active"},
            {"_id": "光伏", "sectorId": "sm-0002", "state": "active"},
        ]),
        _SM_SNAPSHOT: _MasterCol([
            {"_id": date, "version": "v1",
             "sectors": {"sm-0001": {"codes": ["600002", "600101"], "n": 2},
                         "sm-0002": {"codes": ["600100", "000002"], "n": 2}},
             "primary": {"600002": "算力", "600101": "算力",
                         "600100": "光伏", "000002": "光伏"}},
        ]),
        "hotlist_jev_sector_nodes": FakeCol([{
            "tradingDate": "2026-11-25", "status": "ok", "rows": [
                {"board": "算力", "node": "weakening", "count": 2,
                 "sectorId": "sm-0001",
                 "leader": {"code": "600002", "name": "龙一"},
                 "ladderShape": {"first": 1}},
                {"board": "光伏", "node": "fermenting", "count": 1,
                 "leader": {"code": "000002", "name": "龙二"},
                 "ladderShape": {"first": 1}},
            ]}]),
        "kpl_auction_matched": FakeCol([{"_id": date, "rows": {
            "600002": {"pct": 1.5, "amount": 10_000_000},
        }}]),
        "market_quotes_auction": FakeCol([{"_id": date, "ts": gate + 60_000,
                                           "late": False, "rows": {
            "600101": {"pct": 1.0, "amount": 20_000_000},
            "600100": {"pct": 1.0, "amount": 5_000_000},
            "000002": {"pct": 9.99, "amount": 3_000_000},
        }}]),
    })


@pytest.fixture
def master_a2(monkeypatch):
    """a2 出标环境：master 模式 + 主数据解析缓存隔离。"""
    from backend.services.theme.sector_master import resolver
    resolver.reset_sector_master_cache()
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: True)
    yield
    resolver.reset_sector_master_cache()


@pytest.fixture(autouse=True)
def _reset_window_fetch_claims():
    """窗内补源轮次认领是进程内状态：逐用例清空，使用例互不串扰。"""
    asn._WINDOW_FETCH_CLAIMED.clear()
    yield


def _recorder(pcts_by_code=None, fail=False):
    """腾讯 fetch 假件：记录每批入参；fail=True 时每次调用抛异常。"""
    calls: list[list[str]] = []

    def fn(chunk):
        calls.append(list(chunk))
        if fail:
            raise RuntimeError("tencent down")
        items = {c: {"bidding_pct": p} for c, p in (pcts_by_code or {}).items()
                 if c in set(chunk)}
        return {"ok": True, "items": items, "missing": []}

    fn.calls = calls
    return fn


def test_a2_settle_version_rowkeys_and_carry_readings(patch_heavy, master_a2):
    """a2 结算：version=a2、行键=既有 14 键+4 新键+sectorId+masterBasis；昨日有
    封板但未命中档（竞价 0 涨停 / 低于强承接线）不贴标，承接读数随行落档；
    历史日结算绝不外呼。"""
    db = _master_db("2026-11-26")
    rec = _recorder()
    doc = asn.settle_auction_sector_nodes(db, "2026-11-26", fetch_fn=rec)
    assert rec.calls == []
    assert doc["version"] == "a2"
    zero = next(r for r in doc["rows"] if r["board"] == "算力")
    assert zero["node"] is None
    assert zero["n0a"] == 0 and zero["n0aRaw"] == 0
    assert zero["memberN"] == 2 and zero["knownN"] == 2 and zero["cont"] == "zero"
    assert any("昨日封板 2 家、竞价涨停 0 家，未命中竞价档" in n for n in zero["notes"])
    part = next(r for r in doc["rows"] if r["board"] == "光伏")
    assert part["node"] is None
    assert part["n0a"] == 1 and part["n1"] == 1
    assert any("昨日封板 1 家、竞价涨停 1 家，未命中竞价档" in n for n in part["notes"])
    for r in doc["rows"]:
        assert set(r) == set(asn._SETTLE_ROW_KEYS + asn._SETTLE_ROW_KEYS_A2
                             + ("sectorId", "masterBasis"))
        assert r["sectorId"] is not None and r["masterBasis"] is True
    assert doc["masterVersion"] == "v1"
    assert doc["meta"]["membershipBasis"] == "sector_master"
    # 历史日快照路径：ts ≥ 当日 09:25 → 撮合后口径，无口径标记
    assert doc["meta"]["snapshotProxy"] is False
    assert "pctSourceState" not in doc["meta"]
    assert "pctSource" not in doc["meta"]
    assert doc["status"] == "ok"


def test_a2_settle_in_window_fetches_and_injects(patch_heavy, master_a2):
    """当日撮合窗内结算：需码集按板块优先序（T-1 档行序，龙一优先、matched 剔除）
    走 fetch_fn 补撮合后行情并注入装配；meta.pctSource 披露且预算 ≤10 批。"""
    real_now = asn.shanghai_now
    today = real_now().strftime("%Y-%m-%d")
    db = _master_db(today)
    db["kpl_auction_matched"].docs[0]["rows"]["600002"] = {
        "pct": 10.0, "amount": 10_000_000}
    rec = _recorder({"600101": 9.95, "000002": 9.99, "600100": 1.0})
    now = real_now().replace(hour=9, minute=26, second=30, microsecond=0)
    doc = asn.settle_auction_sector_nodes(db, today, now=now, fetch_fn=rec)
    # fetch_full_market_pcts 内部按码升序分批（优先序只决定码集与整板块截断）
    assert rec.calls == [["000002", "600100", "600101"]]
    assert doc["meta"]["pctSource"]["requests"] == 1
    assert doc["meta"]["pctSource"]["requests"] <= 10
    assert doc["meta"]["pctSource"]["tencentN"] == 3
    assert doc["meta"]["pctSource"]["truncatedBoards"] == []
    assert doc["meta"]["srcMatchedN"] == 1 and doc["meta"]["srcSnapshotN"] == 3
    wzs = next(r for r in doc["rows"] if r["board"] == "算力")
    assert wzs["node"] == "auction_wzs" and wzs["n0a"] == 2
    assert wzs["amountObs"] == 10_000_000      # 注入行无成交额，不加总
    assert doc["meta"]["snapshotProxy"] is False
    assert "pctSourceState" not in doc["meta"]
    assert doc["status"] == "ok"


def test_a2_settle_window_fetch_fail_falls_back_to_snapshot(patch_heavy, master_a2):
    """窗内腾讯失败且快照为撮合前口径：不注入、按快照路径处理（不整档降级），
    断零档落 unknown 并注记；有涨停的板块读数照出（n0a≥1 为下界读法）。"""
    real_now = asn.shanghai_now
    today = real_now().strftime("%Y-%m-%d")
    db = _master_db(today)
    db["market_quotes_auction"].docs[0]["ts"] = \
        asn._auction_day_gate_ms(today) - 60_000
    rec = _recorder(fail=True)
    now = real_now().replace(hour=9, minute=26, second=30, microsecond=0)
    doc = asn.settle_auction_sector_nodes(db, today, now=now, fetch_fn=rec)
    assert rec.calls == [["000002", "600100", "600101"]]
    assert doc["status"] == "ok"
    assert doc["meta"]["snapshotProxy"] is True
    assert doc["meta"]["pctSourceState"]["reason"]
    assert "pctSource" not in doc["meta"]
    row = next(r for r in doc["rows"] if r["board"] == "算力")
    assert row["node"] == "unknown" and row["n0a"] is None and row["n0aRaw"] == 0
    assert row["cont"] == "unknown"          # 承接态与断零门同口径
    assert any("快照为撮合前口径，竞价涨停 0 家不可证" in n for n in row["notes"])
    assert any("竞价档不可证" in n for n in row["notes"])
    part = next(r for r in doc["rows"] if r["board"] == "光伏")
    assert part["node"] is None and part["n0a"] == 1    # 下界读法：读数照出
    assert part["cont"] == "full"


def test_a2_window_fetch_once_per_day_then_snapshot_path(patch_heavy, master_a2):
    """窗内补源每交易日每进程至多一轮：同日窗内二次结算不再外呼，走快照路径
    并记 windowFetchSkipped；另一交易日的窗内读照常认领。"""
    from datetime import timedelta
    real_now = asn.shanghai_now
    today = real_now().strftime("%Y-%m-%d")
    now = real_now().replace(hour=9, minute=26, second=30, microsecond=0)
    rec = _recorder({"600101": 9.95, "000002": 9.99, "600100": 1.0})
    first = asn.settle_auction_sector_nodes(_master_db(today), today, now=now,
                                            fetch_fn=rec)
    assert rec.calls == [["000002", "600100", "600101"]]
    assert first["meta"]["pctSource"]["requests"] == 1
    assert "windowFetchSkipped" not in first["meta"]
    # 同日再读：不重复外呼、无 pctSource，按竞价快照档结算（ts ≥ 09:25 撮合后口径）
    second = asn.settle_auction_sector_nodes(_master_db(today), today, now=now,
                                             fetch_fn=rec)
    assert rec.calls == [["000002", "600100", "600101"]]
    assert second["meta"]["windowFetchSkipped"] is True
    assert "pctSource" not in second["meta"]
    assert second["meta"]["snapshotProxy"] is False
    assert second["status"] == "ok"
    # 另一交易日的窗内读照常认领补源轮次
    other_now = now + timedelta(days=1)
    other = other_now.strftime("%Y-%m-%d")
    third = asn.settle_auction_sector_nodes(_master_db(other), other, now=other_now,
                                            fetch_fn=rec)
    assert rec.calls == [["000002", "600100", "600101"]] * 2
    assert third["meta"]["pctSource"]["requests"] == 1


def test_a2_settle_window_boundaries(patch_heavy, master_a2):
    """结算级撮合窗口边界（上海时刻）：09:24:59 与 09:30:00 不外呼；09:25:00 与
    09:29:59 外呼（各用不同交易日，互不占当日补源轮次）。"""
    from datetime import datetime, timedelta, timezone
    sh = timezone(timedelta(hours=8))

    def _settle_at(date, h, m, s):
        rec = _recorder({"600101": 9.95, "000002": 9.99, "600100": 1.0})
        now = datetime.strptime(date, "%Y-%m-%d").replace(
            hour=h, minute=m, second=s, microsecond=0, tzinfo=sh)
        doc = asn.settle_auction_sector_nodes(_master_db(date), date, now=now,
                                              fetch_fn=rec)
        return rec.calls, doc

    calls, doc = _settle_at("2026-11-26", 9, 24, 59)
    assert calls == [] and "pctSource" not in doc["meta"]
    calls, doc = _settle_at("2026-11-27", 9, 25, 0)
    assert calls == [["000002", "600100", "600101"]]
    assert doc["meta"]["pctSource"]["requests"] == 1
    calls, doc = _settle_at("2026-11-30", 9, 29, 59)
    assert calls == [["000002", "600100", "600101"]]
    calls, doc = _settle_at("2026-12-01", 9, 30, 0)
    assert calls == [] and "pctSource" not in doc["meta"]


def test_a2_all_codes_matched_reads_do_not_depend_on_snapshot(patch_heavy, master_a2):
    """需码集为空（成员与龙一行情全部在 matched 档）：读数不依赖快照行，即使
    快照 ts 早于当日 09:25 也不设撮合前口径标记，原始 0 按可证处理。"""
    gate = asn._auction_day_gate_ms("2026-11-26")
    db = _master_db("2026-11-26")
    db["market_quotes_auction"].docs[0]["ts"] = gate - 60_000
    db["kpl_auction_matched"].docs[0]["rows"] = {
        "600002": {"pct": 1.5, "amount": 1e6}, "600101": {"pct": 1.0, "amount": 1e6},
        "600100": {"pct": 1.0, "amount": 1e6}, "000002": {"pct": 1.0, "amount": 1e6}}
    rec = _recorder()
    doc = asn.settle_auction_sector_nodes(db, "2026-11-26", fetch_fn=rec)
    assert rec.calls == []
    assert doc["meta"]["snapshotProxy"] is False
    assert "需码集为空" in doc["meta"]["pctSourceState"]["reason"]
    zero = next(r for r in doc["rows"] if r["board"] == "算力")
    assert zero["n0a"] == 0 and zero["node"] is None
    assert zero["cont"] == "zero"
    assert any("昨日封板 2 家、竞价涨停 0 家，未命中竞价档" in n for n in zero["notes"])


def test_a2_pre_auction_snapshot_blocks_zero_labels_only(patch_heavy, master_a2):
    """窗外/历史日 + 快照为撮合前口径（9:20 虚拟匹配价）：竞价 0 家与冰点落
    unknown 并注记；有涨停的板块读数照出；meta.snapshotProxy=True 且
    pctSourceState 披露。"""
    gate = asn._auction_day_gate_ms("2026-11-26")
    rec = _recorder()
    db = _master_db("2026-11-26")
    db["market_quotes_auction"].docs[0]["ts"] = gate - 60_000
    doc = asn.settle_auction_sector_nodes(db, "2026-11-26", fetch_fn=rec)
    assert doc["meta"]["snapshotProxy"] is True
    assert doc["meta"]["pctSourceState"]["snapshotTs"] == gate - 60_000
    assert "快照早于当日 09:25:00" in doc["meta"]["pctSourceState"]["reason"]
    zero_row = next(r for r in doc["rows"] if r["board"] == "算力")
    assert zero_row["node"] == "unknown"
    assert zero_row["cont"] == "unknown"      # 承接态与断零门同口径
    assert any("快照为撮合前口径，竞价涨停 0 家不可证" in n for n in zero_row["notes"])
    # 冰点场景：昨日强势 + 竞价全非涨停 → 冰点不冒充，落 unknown
    db3 = _master_db("2026-11-26")
    db3["market_quotes_auction"].docs[0]["ts"] = gate - 60_000
    db3["hotlist_jev_sector_nodes"].docs[0]["rows"][0].update(
        {"node": "mainline", "count": 5})
    doc3 = asn.settle_auction_sector_nodes(db3, "2026-11-26", fetch_fn=rec)
    ice_row = next(r for r in doc3["rows"] if r["board"] == "算力")
    assert ice_row["node"] == "unknown"
    # 有涨停场景：matched 1 家涨停（下界读法）→ 读数照出，不因口径门落 unknown
    db2 = _master_db("2026-11-26")
    db2["market_quotes_auction"].docs[0]["ts"] = gate - 60_000
    db2["kpl_auction_matched"].docs[0]["rows"]["600002"] = {
        "pct": 9.95, "amount": 1e6}
    doc2 = asn.settle_auction_sector_nodes(db2, "2026-11-26", fetch_fn=rec)
    part_row = next(r for r in doc2["rows"] if r["board"] == "算力")
    assert part_row["node"] is None
    assert part_row["n0a"] == 1 and part_row["n0aRaw"] == 1
    assert part_row["cont"] == "partial"
    assert any("昨日封板 2 家、竞价涨停 1 家，未命中竞价档" in n for n in part_row["notes"])
    assert doc2["meta"]["snapshotProxy"] is True
    assert rec.calls == []                     # 历史日结算绝不外呼


def test_a2_coverage_gate_true_zero_and_below(patch_heavy, master_a2):
    """断零覆盖门：9/10（恰 0.9）→ 真 0（竞价涨停 0 家可证）；8/10 → 0 不可证
    unknown。"""
    codes = ["600101", "600102", "600103", "600104", "600105",
             "600106", "600107", "600108", "600109"]

    def _widen(db):
        snap = db[_SM_SNAPSHOT].docs[0]
        snap["sectors"]["sm-0001"]["codes"] = ["600002"] + codes
        snap["sectors"]["sm-0001"]["n"] = 10
        for c in codes:
            snap["primary"][c] = "算力"

    db = _master_db("2026-11-26")
    _widen(db)
    db["kpl_auction_matched"].docs[0]["rows"] = {
        **{c: {"pct": 1.0} for c in codes[:8]}, "600002": {"pct": 1.5}}
    doc = asn.settle_auction_sector_nodes(db, "2026-11-26")
    row = next(r for r in doc["rows"] if r["board"] == "算力")
    assert row["memberN"] == 10 and row["knownN"] == 9
    assert row["n0a"] == 0 and row["n0aRaw"] == 0
    assert row["node"] is None
    assert doc["status"] == "ok"
    db2 = _master_db("2026-11-26")
    _widen(db2)
    db2["kpl_auction_matched"].docs[0]["rows"] = {
        **{c: {"pct": 1.0} for c in codes[:7]}, "600002": {"pct": 1.5}}
    doc2 = asn.settle_auction_sector_nodes(db2, "2026-11-26")
    row2 = next(r for r in doc2["rows"] if r["board"] == "算力")
    assert row2["knownN"] == 8 and row2["n0a"] is None and row2["n0aRaw"] == 0
    assert row2["node"] == "unknown"
    assert any("成员行情缺 2 家" in n for n in row2["notes"])
    assert any("竞价档不可证" in n for n in row2["notes"])


def test_a2_fetch_truncation_whole_board_disclosed(patch_heavy, master_a2,
                                                   monkeypatch):
    """预算截断按整板块：被截板块整块不取码，行级注记 +
    meta.pctSource.truncatedBoards 披露被截板块名。"""
    monkeypatch.setattr(asn, "_PCT_FETCH_CHUNK", 1)
    monkeypatch.setattr(asn, "_PCT_FETCH_MAX_REQUESTS", 2)     # 预算=2 码
    real_now = asn.shanghai_now
    today = real_now().strftime("%Y-%m-%d")
    db = _master_db(today)
    db["kpl_auction_matched"].docs[0]["rows"] = {}
    rec = _recorder({"600002": 9.95, "600101": 1.0})
    now = real_now().replace(hour=9, minute=26, second=30, microsecond=0)
    doc = asn.settle_auction_sector_nodes(db, today, now=now, fetch_fn=rec)
    # 算力（T-1 档行序在前）整块 2 码占满预算；光伏整块截断
    assert rec.calls == [["600002"], ["600101"]]
    assert doc["meta"]["pctSource"]["truncatedBoards"] == ["光伏"]
    part = next(r for r in doc["rows"] if r["board"] == "算力")
    assert part["node"] is None and part["n0a"] == 1
    cut = next(r for r in doc["rows"] if r["board"] == "光伏")
    assert cut["node"] == "unknown" and cut["n0a"] is None
    assert cut["cont"] == "unknown"          # 承接态与断零门同口径
    assert any("行情预算截断，成员竞价涨幅不可考" in n for n in cut["notes"])
    assert doc["status"] == "ok"


def test_legacy_settle_output_unchanged(patch_heavy):
    """legacy 回退位：同一假库 legacy 结算输出与改动前逐键相同——行键恰为既有
    14 键、version=a1、无 a2 meta 新键、不外呼、a1 缺员即不可考门不变。"""
    rec = _recorder({"600100": 9.81})
    db = _fake_db()
    doc = asn.settle_auction_sector_nodes(db, "2026-11-26", now=asn.shanghai_now(),
                                          fetch_fn=rec)
    assert rec.calls == []                     # legacy 不外呼
    assert doc["version"] == "a1"
    for r in doc["rows"]:
        assert set(r) == set(asn._SETTLE_ROW_KEYS)
        assert "n0aRaw" not in r and "cont" not in r
    meta = doc["meta"]
    for k in ("snapshotProxy", "pctSource", "pctSourceState"):
        assert k not in meta
    row = next(r for r in doc["rows"] if r["board"] == "算力")
    assert row == {"board": "算力", "node": "auction_wzs",
                   "basis": ["昨日节点=weakening", "竞价涨停 2→2 承接回升",
                             "竞价晋级 1 家", "龙一竞价续板"],
                   "notes": [], "prevNode": "weakening", "n1": 2, "n0a": 2,
                   "promA": 1, "firstA": 1, "leaderSealed": True,
                   "leader": {"code": "600002", "name": "龙一"},
                   "prevFirst": 1, "amountObs": 30_000_000, "pctMiss": 0}
    # 行集=T-1 档行板块（试盘行为空）：只出算力一行
    assert [r["board"] for r in doc["rows"]] == ["算力"]


def test_load_passes_now_and_fetch_fn_to_settle(patch_heavy, monkeypatch):
    """读口透传：load_auction_sector_nodes 的 now/fetch_fn 原样传给结算。"""
    real_now = asn.shanghai_now
    date = real_now().strftime("%Y-%m-%d")
    db = _fake_db(date=date)
    seen: dict = {}

    def spy(d, dd, **kw):
        seen.update(kw)
        return {"_id": f"{dd}:AUCTION_SECTOR_NODES", "rows": [],
                "status": "ok", "degraded": False, "meta": {}}

    rec = _recorder()
    monkeypatch.setattr(asn, "settle_auction_sector_nodes", spy)
    monkeypatch.setattr(asn, "shanghai_now",
                        lambda: real_now().replace(hour=9, minute=30, second=0,
                                                   microsecond=0))
    now = real_now().replace(hour=9, minute=26, second=0, microsecond=0)
    _doc, state = asn.load_auction_sector_nodes(db, date, now=now, fetch_fn=rec)
    assert state["state"] == "settled"
    assert seen["now"] == now and seen["fetch_fn"] is rec
