# -*- coding: utf-8 -*-
"""sector_master store（板块主数据读写口）单元测试（全 fake，零真库零网络）。"""
from __future__ import annotations

import pytest

from backend.services.theme.sector_master import resolver
from backend.services.theme.sector_master.store import (
    COLLECTION_ALIAS,
    COLLECTION_AUDIT,
    COLLECTION_MASTER,
    COLLECTION_SNAPSHOT,
    RELEASE_ID,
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


@pytest.fixture(autouse=True)
def _clean_cache():
    resolver.reset_sector_master_cache()
    yield
    resolver.reset_sector_master_cache()


def test_next_sector_id_increments():
    db = FakeDB({COLLECTION_MASTER: FakeCol([
        {"_id": "sm-0001", "name": "半导体", "status": "active"},
        {"_id": "sm-0007", "name": "机器人", "status": "retired"},
    ])})
    assert SectorMasterStore(db).next_sector_id() == "sm-0008"


def test_next_sector_id_ignores_release_doc_and_non_matching_ids():
    db = FakeDB({COLLECTION_MASTER: FakeCol([
        {"_id": "sm-0002", "status": "active"},
        {"_id": "别的集合文档", "status": "active"},
        {"_id": RELEASE_ID, "version": "v1"},
    ])})
    assert SectorMasterStore(db).next_sector_id() == "sm-0003"


def test_next_sector_id_starts_at_0001():
    assert SectorMasterStore(FakeDB()).next_sector_id() == "sm-0001"


def test_entities_filter_and_sort_python_side():
    db = FakeDB({COLLECTION_MASTER: FakeCol([
        {"_id": "sm-0003", "status": "retired"},
        {"_id": "sm-0001", "name": "半导体", "status": "active"},
        {"_id": "sm-0002", "status": "active"},
        {"_id": RELEASE_ID, "version": "v1"},  # 发布文档不算实体
    ])})
    store = SectorMasterStore(db)
    assert [e["_id"] for e in store.entities(status="active")] == ["sm-0001", "sm-0002"]
    assert [e["_id"] for e in store.entities()] == ["sm-0001", "sm-0002", "sm-0003"]
    assert store.entity("sm-0001")["name"] == "半导体"
    assert store.entity("sm-9999") is None
    assert store.release()["version"] == "v1"


def test_aliases_filter_sort_and_lookup():
    db = FakeDB({COLLECTION_ALIAS: FakeCol([
        {"_id": "固态电池", "state": "active", "sectorId": "sm-0002"},
        {"_id": "半导体", "state": "active", "sectorId": "sm-0001"},
        {"_id": "旧名", "state": "rejected", "sectorId": "sm-0001"},
    ])})
    store = SectorMasterStore(db)
    assert [a["_id"] for a in store.aliases()] == ["半导体", "固态电池", "旧名"]
    assert [a["_id"] for a in store.aliases(state="active")] == ["半导体", "固态电池"]
    assert store.alias("半导体")["sectorId"] == "sm-0001"
    assert store.alias("不存在") is None


def test_snapshot_write_idempotent_and_replace():
    db = FakeDB()
    store = SectorMasterStore(db)
    store.write_snapshot({"_id": "2026-12-17", "digest": "a"})
    store.write_snapshot({"_id": "2026-12-17", "digest": "b"})  # 已存在不覆盖
    assert db[COLLECTION_SNAPSHOT].find_one({"_id": "2026-12-17"})["digest"] == "a"
    store.replace_snapshot({"_id": "2026-12-17", "digest": "c"})
    assert db[COLLECTION_SNAPSHOT].find_one({"_id": "2026-12-17"})["digest"] == "c"


def test_latest_snapshot_not_future():
    db = FakeDB({COLLECTION_SNAPSHOT: FakeCol([
        {"_id": "2026-12-16"}, {"_id": "2026-12-19"}, {"_id": "2026-12-21"},
    ])})
    store = SectorMasterStore(db)
    assert store.snapshot("2026-12-19")["_id"] == "2026-12-19"
    assert store.snapshot("2026-12-15") is None
    assert store.latest_snapshot(up_to="2026-12-18")["_id"] == "2026-12-16"
    assert store.latest_snapshot(up_to="2026-12-20")["_id"] == "2026-12-19"
    assert store.latest_snapshot(up_to="2026-12-01") is None
    assert store.latest_snapshot()["_id"] == "2026-12-21"


def test_write_release_and_upserts():
    db = FakeDB()
    store = SectorMasterStore(db)
    store.write_release({"version": "v1"})
    assert store.release()["version"] == "v1"
    assert db[COLLECTION_MASTER].find_one({"_id": RELEASE_ID})["_id"] == RELEASE_ID
    store.upsert_entity({"_id": "sm-0001", "name": "半导体", "status": "active"})
    store.upsert_entity({"_id": "sm-0001", "name": "半导体新", "status": "active"})
    assert store.entity("sm-0001")["name"] == "半导体新"
    store.upsert_alias({"_id": "半导体", "sectorId": "sm-0001", "state": "active"})
    assert store.alias("半导体")["sectorId"] == "sm-0001"


def test_audit_writes_row():
    db = FakeDB()
    SectorMasterStore(db).audit("build_snapshot", target="2026-12-17",
                                before={"digest": "old"}, after={"digest": "new"},
                                operator="scheduler", batch="b1")
    row = db[COLLECTION_AUDIT].docs[0]
    assert row["action"] == "build_snapshot"
    assert row["target"] == "2026-12-17"
    assert row["before"] == {"digest": "old"}
    assert row["after"] == {"digest": "new"}
    assert row["operator"] == "scheduler"
    assert row["batch"] == "b1"
    assert row["at"]


def test_reset_links_resolver_cache():
    db = FakeDB()
    store = SectorMasterStore(db)
    assert resolver.registry(db)["version"] == "draft"
    store.upsert_entity({"_id": "sm-0001", "name": "半导体", "status": "active"})
    assert len(resolver.registry(db)["entities"]) == 0  # 注册表仍在缓存内
    store.reset()
    assert len(resolver.registry(db)["entities"]) == 1
