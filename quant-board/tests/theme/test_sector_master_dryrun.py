# -*- coding: utf-8 -*-
"""sector_master dryrun（master 链收盘档回放）单元测试（全 fake，零真库零网络）。"""
from __future__ import annotations

import pytest

from backend.operations.sector_master_dryrun import (
    _CaptureCol,
    _CaptureDB,
    _explain,
    _row_key,
)


class FakeRealCol:
    def __init__(self, docs=None):
        self.docs = [dict(d) for d in (docs or [])]

    def find(self, q=None, proj=None):
        return [dict(d) for d in self.docs]

    def find_one(self, q, proj=None):
        for d in self.docs:
            if all(d.get(k) == v for k, v in (q or {}).items()):
                return dict(d)
        return None


class FakeDB:
    def __init__(self, cols=None):
        self._cols = dict(cols or {})

    def __getitem__(self, name):
        return self._cols.setdefault(name, FakeRealCol())


def test_capture_db_reads_passthrough_and_writes_captured():
    db = FakeDB({"hotlist_jev_sector_nodes": FakeRealCol(
        [{"_id": "2026-12-17:SECTOR_NODES", "rows": []}])})
    cap = _CaptureDB(db)
    assert cap["hotlist_jev_sector_nodes"].find_one(
        {"_id": "2026-12-17:SECTOR_NODES"}) is not None
    doc = {"_id": "2026-12-18:SECTOR_NODES", "rows": []}
    cap["hotlist_jev_sector_nodes"].replace_one({"_id": doc["_id"]}, doc, upsert=True)
    # 写入只进捕获库：真实集合零变更
    assert db["hotlist_jev_sector_nodes"].find_one(
        {"_id": "2026-12-18:SECTOR_NODES"}) is None
    assert cap.written_docs("hotlist_jev_sector_nodes") == [doc]


def test_row_key_prefers_sector_id():
    assert _row_key({"sectorId": "sm-0001"}) == "id:sm-0001"
    assert _row_key({"board": "存储芯片"}) == "n:存储芯片"


def test_explain_categories():
    legacy = {"board": "存储", "count": 5, "prevCount": 3, "node": "mainline",
              "leader": {"code": "600001"}, "masterBasis": False}
    master_unresolved = {"board": "存储芯片", "masterBasis": False}
    assert _explain(legacy, master_unresolved) == ["unresolved"]
    master = {"board": "存储芯片", "masterBasis": True, "count": 7, "prevCount": 3,
              "node": "mainline", "leader": {"code": "600001"}}
    assert _explain(legacy, master) == ["memberUniverse", "nameOnly"]
    master_node = dict(master, node="wzs", count=5)
    assert _explain(legacy, master_node) == ["nameOnly", "nodeFlip"]
    master_leader = dict(master, count=5,
                         leader={"code": "600002"})
    assert _explain(legacy, master_leader) == ["leaderRechoose", "nameOnly"]
