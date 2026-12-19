# -*- coding: utf-8 -*-
"""sector_master qa（质检门禁）单元测试（全 fake，零真库零网络）。"""
from __future__ import annotations

import pytest

from backend.services.theme.sector_master import builder
from backend.services.theme.sector_master import publish as publish_mod
from backend.services.theme.sector_master import qa
from backend.services.theme.sector_master import sources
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


_AXIS = ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18"]
_DATE = "2026-12-18"


def _tree_docs():
    return [
        {"_id": "0057", "name": "存储芯片", "batchDate": "2026-12-16", "stockN": 6,
         "stocks": [{"code": f"sh6000{i:02d}"} for i in range(6)]},
        {"_id": "0075", "name": "存储芯片", "batchDate": "2026-10-25", "stockN": 1,
         "stocks": [{"code": "sh600003"}]},
        {"_id": "0090", "name": "机器人", "batchDate": "2026-12-16", "stockN": 5,
         "stocks": [{"code": f"sz60010{i}"} for i in range(5)]},
    ]


def _make_db() -> FakeDB:
    db = FakeDB({
        sources.COLLECTION_TREE: FakeCol(_tree_docs()),
        sources.COLLECTION_THEMES: FakeCol([
            {"id": "403", "name": "机器人"},
            {"id": "404", "name": "小盘"},
        ]),
        sources.COLLECTION_THEME_MAPPINGS: FakeCol(
            [{"themeId": "403", "stockCode": f"sz60010{i}",
              "updatedAt": "2026-12-18T08:30:00"} for i in range(5)]
            + [{"themeId": "404", "stockCode": "sh600001",
                "updatedAt": "2026-12-18T08:30:00"},
               {"themeId": "404", "stockCode": "sh600002",
                "updatedAt": "2026-12-18T08:30:00"}]),
        sources.COLLECTION_ACTION: FakeCol(
            [{"_id": f"{day}:final", "tradingDate": day, "updateKind": "final",
              "fields": [{"name": "存储芯片",
                          "stocks": [{"code": "sh600001"}]}]} for day in _AXIS]),
        sources.COLLECTION_SECTOR_NODES: FakeCol([
            {"_id": f"{day}:SECTOR_NODES", "tradingDate": day,
             "rows": [{"board": "存储芯片"}, {"board": "未收录名"}],
             "aggExtraRows": []} for day in _AXIS]),
    })
    store = SectorMasterStore(db)
    store.upsert_entity({"_id": "sm-0001", "name": "存储芯片", "type": "industry",
                         "status": "active",
                         "membership": {"policy": "tree_node", "nodeCodes": ["0057"]}})
    store.upsert_entity({"_id": "sm-0002", "name": "机器人", "type": "concept",
                         "status": "active",
                         "membership": {"policy": "kpl_theme", "themeIds": ["403"]}})
    store.upsert_entity({"_id": "sm-0003", "name": "小盘", "type": "concept",
                         "status": "active",
                         "membership": {"policy": "kpl_theme", "themeIds": ["404"]}})
    store.upsert_entity({"_id": "sm-0004", "name": "冲突桶", "type": "coarse",
                         "status": "pending",
                         "conflictProposal": {"kind": "conflict", "action": "union",
                                              "suggestion": "取并集", "evidence": {}},
                         "membership": {"policy": "children_union"}})
    store.upsert_entity({"_id": "sm-0005", "name": "落选引用", "type": "industry",
                         "status": "active",
                         "membership": {"policy": "tree_node", "nodeCodes": ["0075"]}})
    for name, sid in (("存储芯片", "sm-0001"), ("机器人", "sm-0002"), ("小盘", "sm-0003"),
                      ("冲突桶", "sm-0004"), ("落选引用", "sm-0005")):
        store.upsert_alias({"_id": name, "state": "active", "sectorId": sid})
    return db


def _alias(db, name):
    return SectorMasterStore(db).alias(name)


@pytest.fixture(autouse=True)
def _patch_board_index(monkeypatch):
    monkeypatch.setattr("backend.services.jev.jiuyan_board.board_index",
                        lambda db: ({}, {}))
    yield


# ── 解析率门 ──

def test_resolution_weighted_ratio():
    db = _make_db()
    gate = qa.evaluate(db, _DATE, trading_days=_AXIS)["gates"]["resolution"]
    # 分母 = 各名字在各体系的出现次数之和：存储芯片 11（close_node 5 日 + label_group
    # 5 日 + tree 1；tree 两个同名节点只算一个名字）+ 机器人 2（tree/kpl_theme 各 1）
    # + 小盘 1 + 未收录名 5（close_node 5 日）
    assert gate["denominator"] == 19
    assert gate["unresolved"] == 5
    assert gate["ratio"] == round(5 / 19, 4)
    assert gate["names"] == [{"name": "未收录名", "sourceSystems": ["close_node"]}]
    assert gate["pass"] is False
    store = SectorMasterStore(db)
    store.upsert_alias({"_id": "未收录名", "state": "rejected", "sectorId": ""})
    gate2 = qa.evaluate(db, _DATE, trading_days=_AXIS)["gates"]["resolution"]
    assert gate2["rejected"] == 5 and gate2["unresolved"] == 0
    assert gate2["rejectedNames"] == ["未收录名"]
    assert gate2["denominator"] == 14               # 已裁决忽略单列：不进分母
    assert gate2["pass"] is True


def test_resolution_active_alias_with_pending_entity_counts_unresolved():
    db = _make_db()
    store = SectorMasterStore(db)
    store.upsert_entity({"_id": "sm-0001", "name": "存储芯片", "type": "industry",
                         "status": "pending",
                         "membership": {"policy": "tree_node", "nodeCodes": ["0057"]}})
    gate = qa.evaluate(db, _DATE, trading_days=_AXIS)["gates"]["resolution"]
    # 存储芯片 11 + 未收录名 5（未收录名本身始终未解析）
    assert gate["unresolved"] == 16 and gate["pass"] is False


# ── 一名多实体冲突门 ──

def test_alias_conflict_gate():
    db = _make_db()
    assert qa.evaluate(db, _DATE, trading_days=_AXIS)["gates"]["alias_conflict"]["pass"]
    store = SectorMasterStore(db)
    store.upsert_entity({"_id": "sm-0099", "name": "存储芯片", "type": "industry",
                         "status": "active",
                         "membership": {"policy": "tree_node", "nodeCodes": ["0075"]}})
    gate = qa.evaluate(db, _DATE, trading_days=_AXIS)["gates"]["alias_conflict"]
    assert gate["pass"] is False and gate["entityNames"] == ["存储芯片"]


def test_alias_conflict_gate_duplicate_alias_docs():
    db = _make_db()
    db[COLLECTION_ALIAS].insert_one({"_id": "机器人", "state": "active",
                                     "sectorId": "sm-0002"})
    gate = qa.evaluate(db, _DATE, trading_days=_AXIS)["gates"]["alias_conflict"]
    assert gate["pass"] is False and gate["aliasNames"] == ["机器人"]
    db[COLLECTION_ALIAS].docs[-1]["state"] = "rejected"
    gate2 = qa.evaluate(db, _DATE, trading_days=_AXIS)["gates"]["alias_conflict"]
    assert gate2["pass"] is True                    # rejected 别名不计冲突


# ── 成员规模门 ──

def _with_snapshot(db, *, reviewed=False):
    store = SectorMasterStore(db)
    if reviewed:
        small = dict(store.entity("sm-0003"))
        small["membership"] = {**small["membership"], "reviewed": True}
        store.upsert_entity(small)
    db[COLLECTION_SNAPSHOT] = FakeCol([
        {"_id": _DATE, "version": "draft", "builtBy": "manual",
         "basis": {"kplRefreshedAt": "2026-12-18"},
         "qa": {"staleTreeNodes": []},
         "sectors": {"sm-0001": {"codes": [], "n": 6, "policy": "tree_node",
                                 "confidence": "strong", "basisDate": "2026-12-16"},
                     "sm-0002": {"codes": [], "n": 5, "policy": "kpl_theme",
                                 "confidence": "strong", "basisDate": None},
                     "sm-0003": {"codes": [], "n": 2, "policy": "kpl_theme",
                                 "confidence": "strong", "basisDate": None},
                     "sm-0005": {"codes": [], "n": 1, "policy": "tree_node",
                                 "confidence": "strong", "basisDate": "2026-10-25"}}},
    ])


def test_size_gate_violation_and_reviewed_pass():
    db = _make_db()
    _with_snapshot(db)
    gate = qa.evaluate(db, _DATE, trading_days=_AXIS)["gates"]["size"]
    assert gate["pass"] is False
    assert [(v["sectorId"], v["n"]) for v in gate["violations"]] == [("sm-0003", 2),
                                                                     ("sm-0005", 1)]
    store = SectorMasterStore(db)
    small = dict(store.entity("sm-0003"))
    small["membership"] = {**small["membership"], "reviewed": True}
    store.upsert_entity(small)
    gate2 = qa.evaluate(db, _DATE, trading_days=_AXIS)["gates"]["size"]
    assert [v["sectorId"] for v in gate2["violations"]] == ["sm-0005"]


def test_size_gate_computed_view_when_snapshot_missing():
    db = _make_db()
    out = qa.evaluate(db, _DATE, trading_days=_AXIS)
    assert out["ok"] is True
    gate = out["gates"]["size"]
    assert gate["pass"] is False                     # write=False 现算口径
    assert {v["sectorId"] for v in gate["violations"]} == {"sm-0003", "sm-0005"}
    assert db[COLLECTION_SNAPSHOT].docs == []        # 评估不落库


# ── 跨来源成员差异门 ──

def test_cross_source_gate_must_adjudicate_and_readonly():
    db = _make_db()
    gate = qa.evaluate(db, _DATE, trading_days=_AXIS)["gates"]["cross_source"]
    assert gate["pass"] is False
    assert gate["mustAdjudicate"] == [{"sectorId": "sm-0004", "name": "冲突桶"}]
    assert gate["readonly"] == []
    store = SectorMasterStore(db)
    alias = dict(store.alias("存储芯片"))
    alias["evidence"] = {"crossSource": {"treeN": 6, "kplN": 3, "diffRatio": 0.5}}
    store.upsert_alias(alias)
    resolved = dict(store.entity("sm-0004"))
    resolved["status"] = "active"
    resolved.pop("conflictProposal")
    store.upsert_entity(resolved)
    gate2 = qa.evaluate(db, _DATE, trading_days=_AXIS)["gates"]["cross_source"]
    assert gate2["pass"] is True                     # 冲突清零后只读清单不拦门
    assert gate2["readonly"] == [{"sectorId": "sm-0001", "name": "存储芯片",
                                  "treeN": 6, "kplN": 3, "diffRatio": 0.5}]
    # 小差异同样全量列出（未决项才进门）
    alias2 = dict(store.alias("机器人"))
    alias2["evidence"] = {"crossSource": {"treeN": 10, "kplN": 9, "diffRatio": 0.1}}
    store.upsert_alias(alias2)
    gate3 = qa.evaluate(db, _DATE, trading_days=_AXIS)["gates"]["cross_source"]
    assert {row["name"] for row in gate3["readonly"]} == {"存储芯片", "机器人"}
    assert {row["diffRatio"] for row in gate3["readonly"]} == {0.5, 0.1}


# ── 同名节点择一门 ──

def test_node_choice_gate_flags_dropped_reference():
    db = _make_db()
    gate = qa.evaluate(db, _DATE, trading_days=_AXIS)["gates"]["node_choice"]
    assert gate["pass"] is False
    assert gate["violations"] == [{"sectorId": "sm-0005", "name": "落选引用",
                                   "nodeCodes": ["0075"]}]
    store = SectorMasterStore(db)
    fixed = dict(store.entity("sm-0005"))
    fixed["membership"] = {**fixed["membership"], "nodeCodes": ["0057"]}
    store.upsert_entity(fixed)
    gate2 = qa.evaluate(db, _DATE, trading_days=_AXIS)["gates"]["node_choice"]
    assert gate2["pass"] is True and gate2["violations"] == []


# ── 来源时效门 ──

def test_freshness_stale_and_unknowable_nodes():
    db = _make_db()
    _with_snapshot(db)
    store = SectorMasterStore(db)
    snap = dict(store.snapshot(_DATE))
    snap["qa"] = {"staleTreeNodes": [
        {"code": "0075", "batchDate": "2026-10-25", "ageDays": 10},
        {"code": "0123", "batchDate": None, "ageDays": None}]}
    db[COLLECTION_SNAPSHOT] = FakeCol([snap])
    gate = qa.evaluate(db, _DATE, trading_days=_AXIS)["gates"]["freshness"]
    assert gate["pass"] is False
    assert gate["staleNodes"] == [{"code": "0075", "batchDate": "2026-10-25",
                                   "ageDays": 10}]
    assert gate["unknowableNodes"] == [{"code": "0123", "batchDate": None,
                                        "ageDays": None}]   # ageDays=None 归不可考单列
    snap["qa"] = {"staleTreeNodes": [{"code": "0123", "batchDate": None,
                                      "ageDays": None}]}
    db[COLLECTION_SNAPSHOT] = FakeCol([snap])
    gate2 = qa.evaluate(db, _DATE, trading_days=_AXIS)["gates"]["freshness"]
    # 时效不可考的节点同样不过门（不可考 ≠ 可考且合格）
    assert gate2["pass"] is False and len(gate2["unknowableNodes"]) == 1


def test_freshness_kpl_trailing_trading_days():
    db = _make_db()
    _with_snapshot(db)
    store = SectorMasterStore(db)
    snap = dict(store.snapshot(_DATE))
    for refreshed, expect_pass in (("2026-12-18", True), ("2026-12-15", False)):
        snap["basis"] = {"kplRefreshedAt": refreshed}
        db[COLLECTION_SNAPSHOT] = FakeCol([dict(snap)])
        gate = qa.evaluate(db, _DATE, trading_days=_AXIS)["gates"]["freshness"]
        assert gate["kplTrailingDays"] == (0 if expect_pass else 3)
        assert gate["pass"] is expect_pass
    snap["basis"] = {"kplRefreshedAt": None}
    db[COLLECTION_SNAPSHOT] = FakeCol([dict(snap)])
    gate = qa.evaluate(db, _DATE, trading_days=_AXIS)["gates"]["freshness"]
    assert gate["pass"] is False and gate["kplReason"] == "kpl_refresh_missing"


def test_freshness_natural_days_when_axis_missing():
    db = _make_db()
    db[sources.COLLECTION_ACTION] = FakeCol()
    _with_snapshot(db)
    store = SectorMasterStore(db)
    snap = dict(store.snapshot(_DATE))
    snap["basis"] = {"kplRefreshedAt": "2026-12-16"}
    db[COLLECTION_SNAPSHOT] = FakeCol([dict(snap)])
    gate = qa.evaluate(db, _DATE, trading_days=[])["gates"]["freshness"]
    assert gate["kplTrailingDays"] == 2 and gate["pass"] is False


# ── 快照可复现门 ──

def test_reproducible_missing_snapshot_and_digest_mismatch():
    db = _make_db()
    out = qa.evaluate(db, _DATE, trading_days=_AXIS)
    assert out["gates"]["reproducible"] == {"pass": False, "reason": "snapshot_missing"}
    _with_snapshot(db)
    out2 = qa.evaluate(db, _DATE, trading_days=_AXIS)
    assert out2["gates"]["reproducible"]["pass"] is False
    assert out2["gates"]["reproducible"]["storedDigest"] != \
        out2["gates"]["reproducible"]["rebuiltDigest"]


def test_reproducible_pass_after_real_build():
    db = _make_db()
    built = builder.build_snapshot(db, _DATE, trading_days=_AXIS)
    assert built["ok"] is True
    out = qa.evaluate(db, _DATE, trading_days=_AXIS)
    gate = out["gates"]["reproducible"]
    assert gate["pass"] is True
    assert gate["storedDigest"] == gate["rebuiltDigest"] == built["digest"]


# ── 整体评估 ──

def test_evaluate_shape_and_missing_date():
    db = _make_db()
    out = qa.evaluate(db, _DATE, trading_days=_AXIS)
    assert out["ok"] is True and out["date"] == _DATE
    assert out["pass"] is False
    assert set(out["gates"]) == {"resolution", "alias_conflict", "size",
                                 "cross_source", "node_choice", "freshness",
                                 "reproducible"}
    assert out["summary"]["unresolved"] == 5
    assert qa.evaluate(db, "") == {"ok": False, "reason": "missing_date"}


# ── 发布 ──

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


def test_publish_writes_version_and_increments_minor():
    db = _clean_db()
    assert builder.build_snapshot(db, _DATE, trading_days=_AXIS)["ok"] is True
    out = publish_mod.publish(db, date=_DATE, operator="user")
    assert out["ok"] is True and out["version"] == "v1"
    assert out["gates"]["reproducible"]["pass"] is True
    release = SectorMasterStore(db).release()
    assert release["version"] == "v1" and release["snapshotDate"] == _DATE
    assert release["gates"] == out["gates"]
    audits = db["sector_master_audit"].docs
    assert audits[-1]["action"] == "publish" and audits[-1]["operator"] == "user"
    out2 = publish_mod.publish(db, date=_DATE, operator="user")
    assert out2["version"] == "v1.1"
    out3 = publish_mod.publish(db, date=_DATE, operator="user")
    assert out3["version"] == "v1.2"


def test_publish_blocked_by_gate_writes_no_release():
    db = _clean_db()
    assert builder.build_snapshot(db, _DATE, trading_days=_AXIS)["ok"] is True
    store = SectorMasterStore(db)
    store.upsert_entity({"_id": "sm-0002", "name": "落选引用", "type": "industry",
                         "status": "active",
                         "membership": {"policy": "tree_node", "nodeCodes": ["0075"]}})
    out = publish_mod.publish(db, date=_DATE, operator="user")
    assert out["ok"] is False
    assert out["gates"]["node_choice"]["pass"] is False
    assert SectorMasterStore(db).release() is None


def test_publish_builds_missing_day_snapshot_first():
    db = _clean_db()
    out = publish_mod.publish(db, date="2026-12-19", operator="user")
    assert out["ok"] is True and out["version"] == "v1"
    snap = SectorMasterStore(db).snapshot("2026-12-19")
    assert snap["builtBy"] == "manual" and snap["version"] == "draft"
