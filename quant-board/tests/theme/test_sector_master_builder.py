# -*- coding: utf-8 -*-
"""sector_master builder（按日成员快照构建）单元测试（全 fake，零真库零网络）。"""
from __future__ import annotations

from datetime import datetime

import pytest

from backend.services.theme.sector_master import builder as bm
from backend.services.theme.sector_master import sources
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


class BoomDB:
    """sector_master 读失败、其余集合正常的假库（读异常结构化降级用）。"""

    def __init__(self, cols=None):
        self._cols = dict(cols or {})

    def __getitem__(self, name):
        if name == COLLECTION_MASTER:
            raise RuntimeError("db down")
        return self._cols.setdefault(name, FakeCol())


_AXIS = ["2026-12-04", "2026-12-05", "2026-12-08", "2026-12-09", "2026-12-10",
         "2026-12-11", "2026-12-12", "2026-12-15", "2026-12-16", "2026-12-17"]


def _entities():
    return [
        {"_id": "sm-0001", "name": "存储芯片", "type": "industry", "status": "active",
         "parents": ["sm-0002"],
         "membership": {"policy": "tree_node", "nodeCodes": ["0057"]}},
        {"_id": "sm-0002", "name": "存储", "type": "coarse", "status": "active",
         "parents": [], "children": ["sm-0001"],
         "membership": {"policy": "children_union", "nodeCodes": ["0057", "0075"]}},
        {"_id": "sm-0003", "name": "机器人", "type": "concept", "status": "active",
         "membership": {"policy": "kpl_theme", "themeIds": ["403", "999"]}},
        {"_id": "sm-0004", "name": "减速器", "type": "concept", "status": "active",
         "membership": {"policy": "tag_cooccurrence",
                        "tagNames": ["减速器", "缺标签"], "windowDays": 30}},
        {"_id": "sm-0005", "name": "公告", "type": "event", "status": "active",
         "membership": {"policy": "none"}},
        {"_id": "sm-0006", "name": "固态电池", "type": "concept", "status": "active",
         "membership": {"policy": "kpl_theme", "themeIds": ["404"]}},
        {"_id": "sm-0007", "name": "幽灵板块", "type": "concept", "status": "active",
         "membership": {"policy": "tree_node", "nodeCodes": ["0000"]}},
    ]


def _make_db(*, with_release: bool = False) -> FakeDB:
    master_docs = list(_entities())
    if with_release:
        master_docs.append({"_id": RELEASE_ID, "version": "v1"})
    return FakeDB({
        COLLECTION_MASTER: FakeCol(master_docs),
        COLLECTION_ALIAS: FakeCol([
            {"_id": "存储芯片", "sectorId": "sm-0001", "state": "active"},
            {"_id": "存储", "sectorId": "sm-0002", "state": "active"},
            {"_id": "机器人", "sectorId": "sm-0003", "state": "active"},
        ]),
        sources.COLLECTION_TREE: FakeCol([
            {"_id": "0057", "name": "存储芯片", "level": 1, "batchDate": "2026-12-16",
             "stockN": 2, "stocks": [{"code": "sh600001"}, {"code": "sz000002"}]},
            {"_id": "0075", "name": "存储", "level": 1, "batchDate": "2026-12-02",
             "stockN": 1, "stocks": [{"code": "sh600003"}]},
            {"_id": "0090", "name": "机器人", "level": 1, "batchDate": "2026-12-16",
             "stocks": [{"code": "sh600100"}]},
        ]),
        sources.COLLECTION_AI_TREE: FakeCol([
            {"_id": "a1", "code": "A001", "name": "存储芯片", "level": 1, "parentCode": ""},
        ]),
        sources.COLLECTION_THEMES: FakeCol([
            {"id": "403", "name": "机器人", "updatedAt": datetime(2026, 12, 16, 8, 30)},
            {"id": "404", "name": "固态电池", "updatedAt": datetime(2026, 12, 16, 8, 30)},
        ]),
        sources.COLLECTION_THEME_MAPPINGS: FakeCol([
            {"themeId": "403", "stockCode": "sh600100",
             "updatedAt": datetime(2026, 12, 16, 8, 30)},
            {"themeId": "403", "stockCode": "000111",
             "updatedAt": datetime(2026, 12, 16, 8, 30)},
            {"themeId": "404", "stockCode": "sh600003", "updatedAt": "2026-12-17T09:00:00"},
        ]),
        sources.COLLECTION_DABAN_POOL: FakeCol([
            {"_id": "2026-12-16",
             "items": [{"stock_id": "sh600100", "zt_reason": "机器人、减速器(3)"}],
             "fc_items": [{"stock_id": "sz000002", "plate": "存储芯片"}],
             "rt_items": [{"stock_id": "sh600001", "quotas": ["存储芯片"]}]},
            {"_id": "2026-12-17",
             "items": [{"stock_id": "sh600100", "zt_reason": "机器人"}]},
        ]),
        sources.COLLECTION_ACTION: FakeCol([
            {"_id": "2026-12-16:final", "tradingDate": "2026-12-16", "updateKind": "final",
             "fields": [{"name": "机器人", "stocks": [{"code": "sh600100"}]}]},
            {"_id": "2026-12-17:final", "tradingDate": "2026-12-17", "updateKind": "final",
             "fields": [{"name": "存储芯片",
                         "stocks": [{"code": "sh600001"}, {"code": "sh600003"}]}]},
            {"_id": "2026-12-17:midday", "tradingDate": "2026-12-17", "updateKind": "midday",
             "fields": [{"name": "中盘名", "stocks": []}]},
        ]),
        sources.COLLECTION_SECTOR_NODES: FakeCol([
            {"_id": "2026-12-18:SECTOR_NODES", "tradingDate": "2026-12-18",
             "rows": [{"board": "算力新词"}], "aggExtraRows": []},
        ]),
    })


@pytest.fixture(autouse=True)
def _patch_board_index(monkeypatch):
    monkeypatch.setattr("backend.services.jev.jiuyan_board.board_index",
                        lambda db, **kw: ({"sh600001": "存储芯片", "sh600100": "算力新词"}, {}))
    yield


def test_build_snapshot_compute_only_no_write():
    db = _make_db()
    out = bm.build_snapshot(db, "2026-12-17", write=False, trading_days=_AXIS)
    assert out["ok"] is True and out["written"] is False
    assert "reason" not in out
    assert out["version"] == "draft"
    assert out["sectors"] == 6       # sm-0005（none 策略）不进快照
    assert out["codes"] == 3
    assert out["unresolved"] == 1
    assert out["nodeEntityConflicts"] == []   # 子节点被粗桶父实体一并引用属父子结构
    assert db[COLLECTION_SNAPSHOT].docs == [] and db[COLLECTION_AUDIT].docs == []


def test_build_snapshot_write_and_doc_shape():
    db = _make_db()
    out = bm.build_snapshot(db, "2026-12-17", trading_days=_AXIS)
    assert out["ok"] is True and out["written"] is True
    doc = SectorMasterStore(db).snapshot("2026-12-17")
    assert doc["version"] == "draft" and doc["builtBy"] == "manual"
    assert doc["sectors"]["sm-0001"] == {"codes": ["000002", "600001"], "n": 2,
                                         "policy": "tree_node", "confidence": "strong",
                                         "basisDate": "2026-12-16"}  # sz000002 取后 6 位
    assert doc["sectors"]["sm-0002"]["basisDate"] == "2026-12-02"  # 节点批次最小值
    assert doc["sectors"]["sm-0003"]["codes"] == ["000111", "600100"]
    assert doc["sectors"]["sm-0004"]["confidence"] == "weak"
    assert doc["sectors"]["sm-0004"]["codes"] == ["600100"]
    assert "sm-0005" not in doc["sectors"]
    assert doc["primary"] == {"600001": "存储", "000002": "存储", "600003": "存储"}
    assert doc["unresolvedNames"] == [{"name": "固态电池", "sourceSystems": ["kpl_theme"]}]
    assert doc["basis"] == {"treeBatch": "2026-12-16",
                            "treeBatches": {"0057": "2026-12-16",
                                            "0075": "2026-12-02",
                                            "0090": "2026-12-16"},
                            "kplRefreshedAt": "2026-12-17",
                            "tagWindow": {"from": "2026-12-16", "to": "2026-12-17"},
                            "backfill": False, "staticBasis": False,
                            "sourceErrors": {}}
    assert doc["qa"]["staleTreeNodes"] == [{"code": "0075", "batchDate": "2026-12-02",
                                            "ageDays": 10}]
    assert doc["qa"]["emptySectors"] == ["sm-0007"]
    assert doc["qa"]["missingRefs"] == {"sm-0003": ["999"], "sm-0007": ["0000"]}
    assert len(doc["digest"]) == 16
    audits = db[COLLECTION_AUDIT].docs
    assert len(audits) == 1
    assert audits[0]["action"] == "build_snapshot"
    assert audits[0]["target"] == "2026-12-17"
    assert audits[0]["operator"] == "manual"


def test_build_snapshot_unresolved_future_names_excluded():
    db = _make_db()
    out = bm.build_snapshot(db, "2026-12-18", write=False,
                            trading_days=_AXIS + ["2026-12-18"])
    assert out["unresolved"] == 2  # 算力新词（12-18 出现）在 12-18 也计入


def test_build_snapshot_basis_flags_by_builder():
    db_lazy = _make_db()
    bm.build_snapshot(db_lazy, "2026-12-17", built_by="lazy", trading_days=_AXIS)
    basis = SectorMasterStore(db_lazy).snapshot("2026-12-17")["basis"]
    assert basis["staticBasis"] is True and basis["backfill"] is False

    db_backfill = _make_db()
    bm.build_snapshot(db_backfill, "2026-12-17", built_by="backfill", trading_days=_AXIS)
    basis2 = SectorMasterStore(db_backfill).snapshot("2026-12-17")["basis"]
    assert basis2["backfill"] is True and basis2["staticBasis"] is True

    db_manual = _make_db()
    bm.build_snapshot(db_manual, "2026-12-17", static_basis=True, trading_days=_AXIS)
    assert SectorMasterStore(db_manual).snapshot("2026-12-17")["basis"]["staticBasis"] is True


def test_build_snapshot_version_from_release():
    db = _make_db(with_release=True)
    out = bm.build_snapshot(db, "2026-12-17", write=False, trading_days=_AXIS)
    assert out["version"] == "v1"


def test_build_snapshot_idempotent_and_force():
    db = _make_db()
    first = bm.build_snapshot(db, "2026-12-17", trading_days=_AXIS)
    assert first["written"] is True
    second = bm.build_snapshot(db, "2026-12-17", trading_days=_AXIS)
    assert second["written"] is False and second["reason"] == "exists"
    assert len(db[COLLECTION_AUDIT].docs) == 1
    doc = SectorMasterStore(db).snapshot("2026-12-17")
    forced = bm.build_snapshot(db, "2026-12-17", trading_days=_AXIS, force=True)
    assert forced["written"] is True
    assert len(db[COLLECTION_AUDIT].docs) == 2
    rebuild = db[COLLECTION_AUDIT].docs[1]
    assert rebuild["action"] == "rebuild_snapshot"
    assert rebuild["before"] == {"digest": doc["digest"]}
    assert rebuild["after"] == {"digest": forced["digest"]}
    assert SectorMasterStore(db).snapshot("2026-12-17")["builtBy"] == "manual"


def test_build_snapshot_digest_reproducible():
    db1, db2 = _make_db(), _make_db()
    a = bm.build_snapshot(db1, "2026-12-17", trading_days=_AXIS)
    b = bm.build_snapshot(db2, "2026-12-17", trading_days=_AXIS)
    assert a["digest"] == b["digest"] and a["digest"]


def test_build_snapshot_read_failure_structured():
    db = BoomDB(dict(_make_db()._cols))
    out = bm.build_snapshot(db, "2026-12-17", trading_days=_AXIS)
    assert out["ok"] is False and "read_failed" in out["reason"]
    assert db._cols.get(COLLECTION_SNAPSHOT) is None  # 未落库


class _BoomCol:
    """find 即抛异常的集合（单来源读失败场景）。"""

    def find(self, q=None, proj=None):
        raise RuntimeError("db down")


def _boom_db(missing: str) -> FakeDB:
    db = _make_db()
    db._cols[missing] = _BoomCol()
    return db


@pytest.mark.parametrize("missing", [
    sources.COLLECTION_TREE,
    sources.COLLECTION_DABAN_POOL,
    sources.COLLECTION_ACTION,
    sources.COLLECTION_SECTOR_NODES,
])
def test_build_snapshot_source_read_failure_recorded_not_silent(missing):
    """单个来源读失败：构建照常完成落库，失败集合名随档进 basis.sourceErrors
    与构建 summary，不静默变「空成员」。"""
    db = _boom_db(missing)
    out = bm.build_snapshot(db, "2026-12-17", trading_days=_AXIS)
    assert out["ok"] is True and out["written"] is True
    assert out["sourceErrors"].get(missing) == "RuntimeError"
    doc = SectorMasterStore(db).snapshot("2026-12-17")
    assert doc["basis"]["sourceErrors"] == {missing: "RuntimeError"}


def test_build_snapshot_axis_read_failure_recorded():
    """交易日轴取自涨停打标档：该档读失败同样进 sourceErrors。"""
    db = _boom_db(sources.COLLECTION_ACTION)
    out = bm.build_snapshot(db, "2026-12-17", trading_days=None)
    assert out["ok"] is True
    assert out["sourceErrors"].get(sources.COLLECTION_ACTION) == "RuntimeError"


def test_build_snapshot_missing_date():
    assert bm.build_snapshot(_make_db(), "") == {"ok": False, "reason": "missing_date"}


# ── 复核补充：标签共现并入打标分组、时效只看被引用节点 ──

class _CountingCol(FakeCol):
    """记录 find 的投影参数（验证读库量优化只取用到的字段）。"""

    def __init__(self, docs=None):
        super().__init__(docs)
        self.projections: list = []

    def find(self, q=None, proj=None):
        self.projections.append(proj)
        return super().find(q, proj)


def test_build_snapshot_tag_counts_include_daban_groups():
    db = _make_db()
    db[COLLECTION_MASTER].docs.append(
        {"_id": "sm-0008", "name": "黄金", "type": "concept", "status": "active",
         "membership": {"policy": "tag_cooccurrence", "tagNames": ["存储芯片"], "windowDays": 60}})
    bm.build_snapshot(db, "2026-12-17", trading_days=_AXIS)
    doc = SectorMasterStore(db).snapshot("2026-12-17")
    # 打标分组「存储芯片」在 12-17 final 档的成员并入标签共现成员
    assert doc["sectors"]["sm-0008"]["codes"] == ["000002", "600001", "600003"]
    assert doc["sectors"]["sm-0008"]["confidence"] == "weak"
    # 标签键两侧归一：实体写全角括号、来源写半角计数括号也命中同一标签
    db2 = _make_db()
    db2[COLLECTION_MASTER].docs.append(
        {"_id": "sm-0008", "name": "减速器", "type": "concept", "status": "active",
         "membership": {"policy": "tag_cooccurrence", "tagNames": ["减速器(3)"], "windowDays": 60}})
    bm.build_snapshot(db2, "2026-12-17", trading_days=_AXIS)
    assert SectorMasterStore(db2).snapshot("2026-12-17")["sectors"]["sm-0008"]["codes"] == ["600100"]


def test_build_snapshot_stale_nodes_only_referenced():
    db = _make_db()
    tree = db[sources.COLLECTION_TREE]
    tree.docs.append({"_id": "0001", "name": "未被引用的旧节点", "level": 1,
                      "batchDate": "2026-01-01", "stockN": 1, "stocks": [{"code": "sh600999"}]})
    bm.build_snapshot(db, "2026-12-17", trading_days=_AXIS)
    doc = SectorMasterStore(db).snapshot("2026-12-17")
    stale = [row["code"] for row in doc["qa"]["staleTreeNodes"]]
    assert stale == ["0075"]            # 0001 无实体引用，不计入时效面
    assert "600999" not in doc["primary"]


def test_build_snapshot_dropped_duplicate_node_not_a_member_source():
    """实体引用了同名落选节点：该节点不提供成分，违例记入 qa.duplicateNodeRefs。"""
    db = _make_db()
    db[sources.COLLECTION_TREE].docs.append(
        {"_id": "0058", "name": "存储芯片", "level": 1, "batchDate": "2026-12-16",
         "stockN": 1, "stocks": [{"code": "sh600004"}]})   # 与 0057 同批次、成分更少 → 落选
    db[COLLECTION_MASTER].docs.append(
        {"_id": "sm-0009", "name": "旧存储芯片", "type": "industry", "status": "active",
         "membership": {"policy": "tree_node", "nodeCodes": ["0058"]}})
    bm.build_snapshot(db, "2026-12-17", trading_days=_AXIS)
    doc = SectorMasterStore(db).snapshot("2026-12-17")
    assert doc["sectors"]["sm-0001"]["codes"] == ["000002", "600001"]   # 被选节点照常
    assert doc["sectors"]["sm-0009"]["codes"] == []
    assert "600004" not in doc["primary"]
    assert doc["qa"]["duplicateNodeRefs"] == [
        {"sectorId": "sm-0009", "name": "存储芯片", "nodeCodes": ["0058"]}]
    assert doc["qa"]["missingRefs"]["sm-0009"] == ["0058"]
    assert "sm-0009" in doc["qa"]["emptySectors"]


def test_build_snapshot_reads_only_needed_fields():
    db = _make_db()
    db._cols[sources.COLLECTION_AI_TREE] = _CountingCol(db[sources.COLLECTION_AI_TREE].docs)
    db._cols[sources.COLLECTION_THEME_MAPPINGS] = _CountingCol(
        db[sources.COLLECTION_THEME_MAPPINGS].docs)
    bm.build_snapshot(db, "2026-12-17", write=False, trading_days=_AXIS)
    assert db[sources.COLLECTION_AI_TREE].projections
    assert all(p is not None and "name" in p and "content" not in p
               for p in db[sources.COLLECTION_AI_TREE].projections)
    assert all(p is not None and "stockCode" in p and "stockReason" not in p
               for p in db[sources.COLLECTION_THEME_MAPPINGS].projections)


def test_build_snapshot_universe_window_relative_to_date():
    """回填历史日：未解析名单按快照日截断，快照日之后才出现的名字不进该日名单。"""
    db = _make_db()
    db[sources.COLLECTION_SECTOR_NODES].docs += [
        {"_id": "2026-11-20:SECTOR_NODES", "tradingDate": "2026-11-20",
         "rows": [{"board": "十一月旧词"}], "aggExtraRows": []},
    ] + [{"_id": f"2026-12-{d:02d}:SECTOR_NODES", "tradingDate": f"2026-12-{d:02d}",
          "rows": [{"board": f"十二月词{d}"}], "aggExtraRows": []}
         for d in range(1, 19)]
    out = bm.build_snapshot(db, "2026-11-20", trading_days=_AXIS + ["2026-11-20"])
    assert out["written"] is True
    names = {row["name"] for row in SectorMasterStore(db).snapshot("2026-11-20")["unresolvedNames"]}
    assert "十一月旧词" in names
    assert not any(n.startswith("十二月词") for n in names)
    # 快照日之后才出现、且同时来自无日期体系（粗桶值域）的名字，同样不属于该日
    assert "算力新词" not in names


def test_build_snapshot_write_invalidates_resolver_cache():
    db = _make_db()
    from backend.services.theme.sector_master import resolver
    assert resolver.members_of_name("存储芯片", "2026-12-17", db, allow_lazy=False) is None
    bm.build_snapshot(db, "2026-12-17", trading_days=_AXIS)
    got = resolver.members_of_name("存储芯片", "2026-12-17", db, allow_lazy=False)
    assert got is not None and got["n"] == 2
