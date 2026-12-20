# -*- coding: utf-8 -*-
"""板块主数据链的集合访问面：构建与解析只触达允许的集合（全 fake，零真库零网络）。"""
from __future__ import annotations

import pytest

from backend.data import collections as registry
from backend.services.jev.jiuyan_board import reset_jiuyan_board_cache
from backend.services.jev.jiuyan_industry_root import reset_jiuyan_industry_root_cache
from backend.services.theme.sector_master import builder, resolver
from backend.services.theme.sector_master.store import (
    COLLECTION_ALIAS,
    COLLECTION_AUDIT,
    COLLECTION_MASTER,
    COLLECTION_SNAPSHOT,
    RELEASE_ID,
)

_DATE = "2026-12-17"
_AXIS = ["2026-12-15", "2026-12-16", _DATE]

_SECTOR_DOMAIN = (set(registry.SECTOR_MASTER_COLLECTIONS)
                  | set(registry.SECTOR_MIRROR_COLLECTIONS)
                  | set(registry.SECTOR_DERIVED_COLLECTIONS)
                  | set(registry.SECTOR_RETIRED_COLLECTIONS))


class FakeCol:
    """find 返回全量 list（忽略过滤/投影）：生产代码必须 Python 侧二次过滤。"""

    def __init__(self):
        self.docs: list[dict] = []

    def find(self, q=None, proj=None):
        return [dict(d) for d in self.docs]

    def find_one(self, q=None, proj=None):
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


class RecordingDB:
    """记录被访问的集合名；访问不存在的集合按空集合处理（与真库缺集合同形）。"""

    def __init__(self):
        self.cols: dict[str, FakeCol] = {}
        self.touched: set[str] = set()

    def __getitem__(self, name):
        self.touched.add(name)
        return self.cols.setdefault(name, FakeCol())

    def col(self, name):
        return self[name]


@pytest.fixture(autouse=True)
def _reset_caches():
    resolver.reset_sector_master_cache()
    reset_jiuyan_board_cache()
    reset_jiuyan_industry_root_cache()
    yield
    resolver.reset_sector_master_cache()
    reset_jiuyan_board_cache()
    reset_jiuyan_industry_root_cache()


def _seeded() -> RecordingDB:
    db = RecordingDB()
    db.col(COLLECTION_MASTER).docs = [
        {"_id": "sm-0001", "name": "机器人", "type": "industry", "status": "active",
         "parents": [], "membership": {"policy": "tree_node", "nodeCodes": ["0090"]}},
        {"_id": "sm-0002", "name": "公告", "type": "event", "status": "active",
         "membership": {"policy": "none"}},
    ]
    db.col(COLLECTION_ALIAS).docs = [
        {"_id": "机器人", "sectorId": "sm-0001", "state": "active"},
        {"_id": "公告", "sectorId": "sm-0002", "state": "active"},
    ]
    return db


def test_build_snapshot_touches_only_sector_domain_collections(monkeypatch):
    """legacy 模式精确访问面：粗桶名体系走旧对照表（根映射 + 别名种子）；
    master 模式访问面另有专项用例。多读任何一个集合都要先改这里。"""
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: False)
    db = _seeded()
    out = builder.build_snapshot(db, _DATE, trading_days=_AXIS)
    assert out["ok"] is True and out["written"] is True
    assert db.touched <= _SECTOR_DOMAIN, sorted(db.touched - _SECTOR_DOMAIN)
    # 主数据四集合与构建必需的六个镜像来源都必须被触达
    assert db.touched >= set(registry.SECTOR_MASTER_COLLECTIONS)
    assert db.touched >= {"jiuyan_industry_stocks", "jiuyan_ai_industry", "jiuyan_action",
                          "kpl_daban_pool", "themes", "theme_stock_mappings"}
    # 精确访问面：多读任何一个集合都要先改这里
    assert db.touched == {
        "sector_master", "sector_master_alias", "sector_master_snapshot", "sector_master_audit",
        "jiuyan_industry_stocks", "jiuyan_ai_industry", "jiuyan_action", "kpl_daban_pool",
        "themes", "theme_stock_mappings",
        "hotlist_jev_sector_nodes", "hotlist_jev_auction_leader_labels",
        "hotlist_jev_theme_leader_labels",
        "jiuyan_industry_root_mapping", "jiuyan_root_alias",
    }, sorted(db.touched)


def test_build_snapshot_compute_only_writes_nothing(monkeypatch):
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: False)
    db = _seeded()
    out = builder.build_snapshot(db, _DATE, write=False, trading_days=_AXIS)
    assert out["ok"] is True and out["written"] is False
    assert COLLECTION_AUDIT not in db.touched and COLLECTION_SNAPSHOT not in db.touched
    assert db.col(COLLECTION_SNAPSHOT).docs == []


def test_build_snapshot_master_mode_access_face(monkeypatch):
    """master 模式精确访问面：粗桶名体系改读主数据快照（board_index master
    分支），不触达旧对照表；写入口带审计，快照读在 compute-only 也发生
    （复现校验与 mode 分支读已存档）。"""
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: True)
    db = _seeded()
    out = builder.build_snapshot(db, _DATE, trading_days=_AXIS)
    assert out["ok"] is True and out["written"] is True
    assert db.touched <= _SECTOR_DOMAIN, sorted(db.touched - _SECTOR_DOMAIN)
    assert db.touched >= set(registry.SECTOR_MASTER_COLLECTIONS)
    assert db.touched == {
        "sector_master", "sector_master_alias", "sector_master_snapshot", "sector_master_audit",
        "jiuyan_industry_stocks", "jiuyan_ai_industry", "jiuyan_action", "kpl_daban_pool",
        "themes", "theme_stock_mappings",
        "hotlist_jev_sector_nodes", "hotlist_jev_auction_leader_labels",
        "hotlist_jev_theme_leader_labels",
    }, sorted(db.touched)


def test_build_snapshot_master_mode_compute_only_no_audit_write(monkeypatch):
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: True)
    db = _seeded()
    out = builder.build_snapshot(db, _DATE, write=False, trading_days=_AXIS)
    assert out["ok"] is True and out["written"] is False
    assert COLLECTION_AUDIT not in db.touched
    assert db.col(COLLECTION_SNAPSHOT).docs == []


def test_resolver_reads_only_master_collections_when_snapshot_exists():
    db = _seeded()
    db.col(COLLECTION_SNAPSHOT).docs = [{
        "_id": _DATE, "version": "draft", "sectors": {"sm-0001": {"codes": ["600100"], "n": 1,
                                                                   "policy": "tree_node"}},
        "primary": {"600100": "机器人"}}]
    resolver.reset_sector_master_cache()
    db.touched.clear()

    got = resolver.members_of_name("机器人", _DATE, db, allow_lazy=False)
    assert got is not None and got["codes"] == ["600100"]
    assert db.touched == {COLLECTION_MASTER, COLLECTION_ALIAS, COLLECTION_SNAPSHOT}

    db.touched.clear()
    assert resolver.profile("600100", _DATE, db, allow_lazy=False)[0]["sectorId"] == "sm-0001"
    assert resolver.primary_index(_DATE, db, allow_lazy=False)[0] == {"600100": "机器人"}
    assert resolver.event_bucket_names(db) == {"公告"}
    assert db.touched <= set(registry.SECTOR_MASTER_COLLECTIONS)


def test_resolver_without_snapshot_degrades_without_touching_other_collections():
    db = RecordingDB()
    assert resolver.snapshot_for(_DATE, db, allow_lazy=False) is None
    assert resolver.members_of_name("机器人", _DATE, db, allow_lazy=False) is None
    assert resolver.resolve_sector("机器人", db) is None
    assert db.touched <= set(registry.SECTOR_MASTER_COLLECTIONS)
