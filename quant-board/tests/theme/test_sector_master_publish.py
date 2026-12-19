# -*- coding: utf-8 -*-
"""sector_master publish（发布链）单元测试（全 fake，零真库零网络）。"""
from __future__ import annotations

import pytest

from backend.services.theme.sector_master import builder
from backend.services.theme.sector_master import publish as publish_mod
from backend.services.theme.sector_master import sources
from backend.services.theme.sector_master.store import (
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

    def __setitem__(self, name, col):
        self._cols[name] = col


_AXIS = ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18"]
_DATE = "2026-12-18"


def _clean_db() -> FakeDB:
    db = FakeDB({
        sources.COLLECTION_TREE: FakeCol([
            {"_id": "0057", "name": "存储芯片", "batchDate": "2026-12-16",
             "stockN": 6, "stocks": [{"code": f"sh6000{i:02d}"} for i in range(6)]},
            {"_id": "0075", "name": "存储芯片", "batchDate": "2026-10-25",
             "stockN": 1, "stocks": [{"code": "sh600003"}]},
        ]),
        sources.COLLECTION_THEMES: FakeCol([{"id": "403", "name": "存储芯片"}]),
        sources.COLLECTION_THEME_MAPPINGS: FakeCol(
            [{"themeId": "403", "stockCode": f"sh6000{i:02d}",
              "updatedAt": "2026-12-18T08:30:00"} for i in range(6)]),
        sources.COLLECTION_ACTION: FakeCol(
            [{"_id": f"{day}:final", "tradingDate": day, "updateKind": "final",
              "fields": [{"name": "存储芯片",
                          "stocks": [{"code": "sh600001"}]}]} for day in _AXIS]),
        sources.COLLECTION_SECTOR_NODES: FakeCol([
            {"_id": f"{day}:SECTOR_NODES", "tradingDate": day,
             "rows": [{"board": "存储芯片"}], "aggExtraRows": []} for day in _AXIS]),
    })
    store = SectorMasterStore(db)
    store.upsert_entity({"_id": "sm-0001", "name": "存储芯片", "type": "industry",
                         "status": "active",
                         "membership": {"policy": "tree_node", "nodeCodes": ["0057"]}})
    store.upsert_alias({"_id": "存储芯片", "state": "active", "sectorId": "sm-0001"})
    return db


@pytest.fixture(autouse=True)
def _patch_board_index(monkeypatch):
    monkeypatch.setattr("backend.services.jev.jiuyan_board.board_index",
                        lambda db: ({}, {}))
    yield


def test_publish_blocked_by_gate_writes_no_release():
    db = _clean_db()
    store = SectorMasterStore(db)
    store.upsert_entity({"_id": "sm-0002", "name": "落选引用", "type": "industry",
                         "status": "active",
                         "membership": {"policy": "tree_node", "nodeCodes": ["0075"]}})
    out = publish_mod.publish(db, date=_DATE, operator="user")
    assert out["ok"] is False and out["date"] == _DATE
    assert out["gates"]["node_choice"]["pass"] is False
    assert store.release() is None
    assert all(d["_id"] != RELEASE_ID for d in db[COLLECTION_MASTER].docs)


def test_publish_writes_v1_and_increments_minor():
    db = _clean_db()
    assert builder.build_snapshot(db, _DATE, trading_days=_AXIS)["ok"] is True
    out = publish_mod.publish(db, date=_DATE, operator="user")
    assert out["ok"] is True and out["version"] == "v1" and out["date"] == _DATE
    release = SectorMasterStore(db).release()
    assert release["_id"] == RELEASE_ID
    assert release["version"] == "v1" and release["snapshotDate"] == _DATE
    assert release["gates"]["reproducible"]["pass"] is True
    assert release["publishedAt"]
    audits = db[COLLECTION_AUDIT].docs
    assert len(audits) == 2                      # 先构建后发布：build_snapshot + publish
    assert audits[-1]["action"] == "publish" and audits[-1]["target"] == "v1"
    assert audits[-1]["before"] == {"version": None}
    assert audits[-1]["operator"] == "user"
    out2 = publish_mod.publish(db, date=_DATE, operator="user")
    assert out2["ok"] is True and out2["version"] == "v1.1"
    out3 = publish_mod.publish(db, date=_DATE, operator="user")
    assert out3["version"] == "v1.2"
    assert SectorMasterStore(db).release()["version"] == "v1.2"


def test_publish_builds_missing_day_snapshot_first():
    db = _clean_db()
    assert db[COLLECTION_SNAPSHOT].docs == []
    out = publish_mod.publish(db, date="2026-12-19", operator="user")
    assert out["ok"] is True and out["version"] == "v1"
    snap = SectorMasterStore(db).snapshot("2026-12-19")
    assert snap["builtBy"] == "manual"
    assert snap["basis"]["staticBasis"] is False
    assert SectorMasterStore(db).release()["snapshotDate"] == "2026-12-19"


def test_publish_reports_build_failure():
    db = _clean_db()
    db[sources.COLLECTION_TREE] = type(
        "BoomCol", (), {"find": lambda self, q=None, p=None: (_ for _ in ()).throw(
            RuntimeError("db down"))})()
    out = publish_mod.publish(db, date=_DATE, operator="user")
    # 构建失败属门禁未过（快照缺失门拦截），不写发布文档
    assert out["ok"] is False
    assert SectorMasterStore(db).release() is None


def test_next_version_parsing():
    assert publish_mod._next_version(None) == "v1"
    assert publish_mod._next_version({}) == "v1"
    assert publish_mod._next_version({"version": "v1"}) == "v1.1"
    assert publish_mod._next_version({"version": "v1.9"}) == "v1.10"
    assert publish_mod._next_version({"version": "v3.2"}) == "v3.3"
    assert publish_mod._next_version({"version": "怪格式"}) == "v1"
