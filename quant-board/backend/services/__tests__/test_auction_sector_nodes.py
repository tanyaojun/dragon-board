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
    """重依赖 monkeypatch：板块宇宙/试盘行/晋级池/家数兜底。"""
    monkeypatch.setattr("backend.services.jev.jiuyan_board.board_index",
                        lambda db: (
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
