# -*- coding: utf-8 -*-
"""sector_master resolver（单一解析器）单元测试（全 fake，零真库零网络）。"""
from __future__ import annotations

import pytest

from backend.snapshot_collector import trading_calendar
from backend.services.theme.sector_master import resolver
from backend.services.theme.sector_master.store import (
    COLLECTION_ALIAS,
    COLLECTION_MASTER,
    COLLECTION_SNAPSHOT,
    SectorMasterStore,
)


class FakeCol:
    """find 返回全量 list（忽略过滤/投影）：生产代码必须 Python 侧二次过滤。"""

    def __init__(self, docs=None):
        self.docs = [dict(d) for d in (docs or [])]

    def find(self, q=None, proj=None):
        return [dict(d) for d in self.docs]

    def find_one(self, q):
        for d in self.docs:
            if all(d.get(k) == v for k, v in (q or {}).items()):
                return dict(d)
        return None

    def insert_one(self, doc):
        self.docs.append(dict(doc))

    def replace_one(self, q, doc, upsert=False):
        for i, d in enumerate(self.docs):
            if all(d.get(k) == v for k, v in (q or {}).items()):
                self.docs[i] = dict(doc)
                return
        if upsert:
            self.docs.append(dict(doc))


class FakeDB:
    def __init__(self, cols=None):
        self._cols = dict(cols or {})

    def __getitem__(self, name):
        return self._cols.setdefault(name, FakeCol())

    def __setitem__(self, name, col):
        self._cols[name] = col


class BoomCol:
    def find(self, q=None, proj=None):
        raise RuntimeError("db down")


@pytest.fixture(autouse=True)
def _clean_cache():
    resolver.reset_sector_master_cache()
    yield
    resolver.reset_sector_master_cache()


@pytest.fixture(autouse=True)
def _patch_board_index(monkeypatch):
    monkeypatch.setattr("backend.services.jev.jiuyan_board.board_index",
                        lambda db: ({"sh600001": "存储芯片"}, {}))
    yield


def _registry_db() -> FakeDB:
    return FakeDB({
        COLLECTION_MASTER: FakeCol([
            {"_id": "sm-0001", "name": "存储芯片", "type": "industry", "status": "active",
             "membership": {"policy": "tree_node", "nodeCodes": ["0057"]}},
            {"_id": "sm-0002", "name": "待定板块", "type": "concept", "status": "pending",
             "membership": {"policy": "kpl_theme"}},
            {"_id": "sm-0003", "name": "机器人", "type": "concept", "status": "active",
             "membership": {"policy": "kpl_theme"}},
            {"_id": "sm-0004", "name": "退役板块", "type": "industry", "status": "retired"},
            {"_id": "sm-0005", "name": "公告", "type": "event", "status": "active",
             "membership": {"policy": "none"}},
            {"_id": "sm-0006", "name": "微盘风格", "type": "style", "status": "active",
             "membership": {"policy": "none"}},
        ]),
        COLLECTION_ALIAS: FakeCol([
            {"_id": "半导体", "sectorId": "sm-0001", "state": "active"},
            {"_id": "存储芯片", "sectorId": "sm-0001", "state": "active"},
            {"_id": "待定名", "sectorId": "sm-0002", "state": "active"},
            {"_id": "拒绝名", "sectorId": "sm-0001", "state": "rejected"},
            {"_id": "停用名", "sectorId": "sm-0004", "state": "active"},
            {"_id": "事件别名", "sectorId": "sm-0005", "state": "active"},
            {"_id": "小市值", "sectorId": "sm-0006", "state": "active"},
        ]),
    })


def _snapshot_db() -> FakeDB:
    db = _registry_db()
    db[COLLECTION_SNAPSHOT] = FakeCol([
        {"_id": "2026-12-17", "version": "v1", "builtBy": "scheduler",
         "primary": {"600001": "存储芯片", "600100": "存储芯片"},
         "sectors": {
             "sm-0001": {"codes": ["600001"], "n": 1, "policy": "tree_node",
                         "confidence": "strong", "basisDate": "2026-12-16"},
             "sm-0003": {"codes": ["600001", "600100"], "n": 2, "policy": "kpl_theme",
                         "confidence": "strong", "basisDate": None}}},
        {"_id": "2026-12-19", "version": "v1", "builtBy": "scheduler",
         "primary": {"600001": "存储芯片"},
         "sectors": {"sm-0001": {"codes": ["600001"], "n": 1, "policy": "tree_node",
                                 "confidence": "strong", "basisDate": "2026-12-16"}}},
    ])
    return db


# ── resolve_sector ──

def test_resolve_sector_only_active():
    db = _registry_db()
    assert resolver.resolve_sector("半导体", db) == {
        "sectorId": "sm-0001", "name": "存储芯片", "type": "industry",
        "policy": "tree_node"}
    assert resolver.resolve_sector(" 半导体(3) ", db)["sectorId"] == "sm-0001"  # 归一后命中
    assert resolver.resolve_sector("待定名", db) is None   # 别名 active 但实体 pending
    assert resolver.resolve_sector("拒绝名", db) is None   # 别名 rejected
    assert resolver.resolve_sector("停用名", db) is None   # 实体 retired
    assert resolver.resolve_sector("未知板块", db) is None
    assert resolver.resolve_sector("", db) is None
    assert resolver.resolve_sector(None, db) is None


def test_resolve_read_failure_returns_none():
    db = _registry_db()
    db[COLLECTION_MASTER] = BoomCol()
    assert resolver.resolve_sector("半导体", db) is None
    assert resolver.event_bucket_names(db) == set()


# ── snapshot_for ──

def test_snapshot_for_exact_and_latest_no_future():
    db = _snapshot_db()
    assert resolver.snapshot_for("2026-12-17", db)["_id"] == "2026-12-17"
    assert resolver.snapshot_for("2026-12-18", db)["_id"] == "2026-12-17"  # 不取未来
    assert resolver.snapshot_for("2026-12-19", db)["_id"] == "2026-12-19"
    assert resolver.snapshot_for("2026-12-20", db, allow_lazy=False)["_id"] == "2026-12-19"


def test_snapshot_for_lazy_build_on_trading_today(monkeypatch):
    db = _registry_db()
    monkeypatch.setattr(trading_calendar, "is_trading_day_cached",
                        lambda d: (True, "test"))
    snap = resolver.snapshot_for("2026-12-21", db, today="2026-12-21")
    assert snap is not None and snap["builtBy"] == "lazy"
    assert SectorMasterStore(db).snapshot("2026-12-21") is not None


def test_snapshot_for_lazy_guards(monkeypatch):
    db = _registry_db()
    monkeypatch.setattr(trading_calendar, "is_trading_day_cached",
                        lambda d: (True, "test"))
    assert resolver.snapshot_for("2026-12-21", db, today="2026-12-22") is None
    assert resolver.snapshot_for("2026-12-21", db, today="2026-12-21",
                                 allow_lazy=False) is None
    monkeypatch.setattr(trading_calendar, "is_trading_day_cached",
                        lambda d: (False, "test"))
    assert resolver.snapshot_for("2026-12-22", db, today="2026-12-22") is None
    # 历史日无档 = 不可考，不懒构建
    monkeypatch.setattr(trading_calendar, "is_trading_day_cached",
                        lambda d: (True, "test"))
    assert resolver.snapshot_for("2026-12-10", db, today="2026-12-21") is None
    assert SectorMasterStore(db).snapshot("2026-12-21") is None


# ── members_of / members_of_name / profile ──

def test_members_of_and_by_name():
    db = _snapshot_db()
    assert resolver.members_of("sm-0003", "2026-12-17", db) == {
        "sectorId": "sm-0003", "codes": ["600001", "600100"], "n": 2,
        "policy": "kpl_theme", "confidence": "strong", "basisDate": None,
        "snapshotDate": "2026-12-17"}
    by_name = resolver.members_of_name("半导体", "2026-12-17", db)
    assert by_name is not None and by_name["sectorId"] == "sm-0001"
    assert resolver.members_of("sm-9999", "2026-12-17", db) is None
    assert resolver.members_of_name("未知板块", "2026-12-17", db) is None


def test_profile_lists_all_sectors_sorted():
    db = _snapshot_db()
    assert resolver.profile("sh600001", "2026-12-17", db) == [
        {"sectorId": "sm-0001", "name": "存储芯片", "type": "industry"},
        {"sectorId": "sm-0003", "name": "机器人", "type": "concept"}]
    assert resolver.profile("600999", "2026-12-17", db) == []
    assert resolver.profile("", "2026-12-17", db) == []


# ── primary_index ──

def test_primary_index_meta_and_stale():
    db = _snapshot_db()
    primary, meta = resolver.primary_index("2026-12-17", db)
    assert primary == {"600001": "存储芯片", "600100": "存储芯片"}
    assert meta == {"snapshotDate": "2026-12-17", "version": "v1",
                    "codes": 2, "stale": False}
    primary2, meta2 = resolver.primary_index("2026-12-18", db)
    assert primary2 == primary
    assert meta2["stale"] is True and meta2["snapshotDate"] == "2026-12-17"


def test_primary_index_missing_snapshot():
    db = _registry_db()
    primary, meta = resolver.primary_index("2026-12-17", db, allow_lazy=False)
    assert primary == {} and meta == {"reason": "snapshot_missing"}


# ── event_bucket_names ──

def test_event_bucket_names():
    db = _registry_db()
    assert resolver.event_bucket_names(db) == {"公告", "事件别名", "微盘风格", "小市值"}


# ── 缓存行为 ──

def test_registry_cache_hit_and_reset():
    db = _registry_db()
    r1 = resolver.registry(db)
    db[COLLECTION_MASTER].docs.append({"_id": "sm-0009", "name": "新板块",
                                       "status": "active"})
    assert resolver.registry(db) is r1  # 命中缓存：读不到新实体
    assert "sm-0009" not in r1["entities"]
    resolver.reset_sector_master_cache()
    assert "sm-0009" in resolver.registry(db)["entities"]


def test_cache_keyed_by_db_instance():
    db1, db2 = _registry_db(), _registry_db()
    db2[COLLECTION_MASTER].docs.append({"_id": "sm-0008", "name": "另一库实体",
                                        "status": "active"})
    r1 = resolver.registry(db1)
    r2 = resolver.registry(db2)
    assert "sm-0008" in r2["entities"] and "sm-0008" not in r1["entities"]


def test_failure_not_cached():
    db = _registry_db()
    db[COLLECTION_MASTER] = BoomCol()
    reg = resolver.registry(db)
    assert reg["entities"] == {} and "read_failed" in (reg.get("reason") or "")
    db[COLLECTION_MASTER] = FakeCol([
        {"_id": "sm-0001", "name": "存储芯片", "type": "industry", "status": "active"}])
    reg2 = resolver.registry(db)  # 失败未进缓存：重试读到实体
    assert reg2.get("entities", {}).get("sm-0001") is not None


# ── 复核补充：懒构建优先于旧档回落、快照档进程内只读库一次 ──

class _CountingSnapCol(FakeCol):
    def __init__(self, docs=None):
        super().__init__(docs)
        self.find_one_calls = 0

    def find_one(self, q):
        self.find_one_calls += 1
        return super().find_one(q)


def test_lazy_build_takes_precedence_over_stale_snapshot(monkeypatch):
    """当日无档、昨日有档：交易日先懒构建当日档，而不是直接拿昨日档。"""
    monkeypatch.setattr(trading_calendar, "is_trading_day_cached", lambda d: (True, "test"))
    db = _snapshot_db()
    db[COLLECTION_SNAPSHOT] = _CountingSnapCol(db[COLLECTION_SNAPSHOT].docs)
    snap = resolver.snapshot_for("2026-12-22", db, today="2026-12-22")
    assert snap["_id"] == "2026-12-22" and snap["builtBy"] == "lazy"
    # 不允许懒构建时才回落到不晚于该日的最新档
    stale = resolver.snapshot_for("2026-12-23", db, today="2026-12-23", allow_lazy=False)
    assert stale["_id"] == "2026-12-22"


def test_lazy_build_failure_falls_back_to_latest(monkeypatch):
    monkeypatch.setattr(trading_calendar, "is_trading_day_cached", lambda d: (True, "test"))
    db = _snapshot_db()
    monkeypatch.setattr(resolver, "build_snapshot",
                        lambda *a, **k: {"ok": False, "reason": "read_failed: X"})
    snap = resolver.snapshot_for("2026-12-22", db, today="2026-12-22")
    assert snap["_id"] == "2026-12-19"


def test_snapshot_doc_read_once_per_cache(monkeypatch):
    monkeypatch.setattr(trading_calendar, "is_trading_day_cached", lambda d: (False, "test"))
    db = _snapshot_db()
    col = _CountingSnapCol(db[COLLECTION_SNAPSHOT].docs)
    col.find = lambda q=None, proj=None: [dict(d) for d in col.docs]   # 回落路径只取 id 再读一档
    db[COLLECTION_SNAPSHOT] = col
    for _ in range(5):
        resolver.members_of("sm-0003", "2026-12-17", db)
        resolver.profile("600001", "2026-12-17", db)
    assert col.find_one_calls == 1
    resolver.reset_sector_master_cache()
    resolver.members_of("sm-0003", "2026-12-17", db)
    assert col.find_one_calls == 2


def test_snapshot_cache_holds_db_reference():
    """快照档缓存条目持有 db 强引用：db 对象回收后 id 复用不会串到旧库数据。"""
    db = _snapshot_db()
    resolver.snapshot_for("2026-12-17", db)
    per_db = resolver._SNAP_CACHE.get(id(db))
    assert per_db is not None
    assert per_db["2026-12-17"][3] is db


def test_lazy_build_reentry_guard_breaks_source_ring(monkeypatch):
    """构建期间对同一日的再入（名字全集→粗桶主名→主索引→懒构建环）不递归构建：
    按旧档回落（无旧档 = 不可考），当日档仍由最外层构建写出一次。"""
    monkeypatch.setattr(trading_calendar, "is_trading_day_cached", lambda d: (True, "test"))
    db = _registry_db()
    calls = {"build": 0}
    real_build = resolver.build_snapshot

    def counting_build(*args, **kwargs):
        calls["build"] += 1
        return real_build(*args, **kwargs)

    monkeypatch.setattr(resolver, "build_snapshot", counting_build)

    import backend.services.jev.jiuyan_board as jiuyan_board

    def ring_board_index(db_, allow_lazy=True):
        # master 读链形态：粗桶主名经主归属索引取当日快照（当日无档触发懒构建）
        primary, _meta = resolver.primary_index("2026-12-21", db_, today="2026-12-21")
        return dict(primary), {}

    monkeypatch.setattr(jiuyan_board, "board_index", ring_board_index)
    snap = resolver.snapshot_for("2026-12-21", db, today="2026-12-21")
    assert snap is not None and snap["builtBy"] == "lazy"
    assert calls["build"] == 1          # 再入未递归构建
    assert resolver._BUILDING == {}     # 构建结束守卫已释放


def test_profile_uses_reverse_index():
    db = _snapshot_db()
    assert resolver.profile("sh600100", "2026-12-17", db) == [
        {"sectorId": "sm-0003", "name": "机器人", "type": "concept"}]
