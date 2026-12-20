# -*- coding: utf-8 -*-
"""收盘节点链 master 跨档关联与档级基准披露测试（全 fake，零真库零网络零模型）。

覆盖：昨日节点 prevNode 跨档按关联键（link_key）取（别名旧档可关联/两边未解析
归一名等值/单边解析失败不关联）、legacy 名字精确等值逐字不变、档级 seriesBasis
随主数据档数变化。
"""
from __future__ import annotations

import re

import pytest

from backend.operations import sector_nodes as ops

from backend.services.theme.sector_master import resolver

D0, D1 = "2026-12-18", "2026-12-17"

COL_MASTER = "sector_master"
COL_ALIAS = "sector_master_alias"
COL_NODES = "hotlist_jev_sector_nodes"


class FakeCol:
    def __init__(self, docs=None):
        self.docs = [dict(d) for d in (docs or [])]

    @staticmethod
    def _match(d, q):
        for k, v in (q or {}).items():
            if isinstance(v, dict):
                if "$lt" in v and not (d.get(k) is not None and str(d[k]) < str(v["$lt"])):
                    return False
                if "$ne" in v and d.get(k) == v["$ne"]:
                    return False
                if "$regex" in v and not re.search(str(v["$regex"]), str(d.get(k) or "")):
                    return False
            elif d.get(k) != v:
                return False
        return True

    def find(self, q=None, proj=None):
        return [dict(d) for d in self.docs if self._match(d, q)]

    def find_one(self, q=None, proj=None, **kw):
        for d in self.docs:
            if self._match(d, q):
                return dict(d)
        return None

    def replace_one(self, q, doc, upsert=False):
        for i, d in enumerate(self.docs):
            if self._match(d, q):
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
def _clean_resolver_cache():
    resolver.reset_sector_master_cache()
    yield
    resolver.reset_sector_master_cache()


def _patch_master(monkeypatch):
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: True)


def _master_db(prev_rows):
    """实体/别名注册表 + 昨日节点档（rows 由用例给）。"""
    return FakeDB({
        COL_MASTER: FakeCol([
            {"_id": "sm-0001", "name": "存储芯片", "type": "industry", "status": "active"},
            {"_id": "sm-0002", "name": "光伏组件", "type": "industry", "status": "active"},
        ]),
        COL_ALIAS: FakeCol([
            {"_id": "存储芯片", "sectorId": "sm-0001", "state": "active"},
            {"_id": "存储", "sectorId": "sm-0001", "state": "active"},
            {"_id": "光伏组件", "sectorId": "sm-0002", "state": "active"},
        ]),
        COL_NODES: FakeCol([
            {"_id": f"{D1}:SECTOR_NODES", "tradingDate": D1, "status": "ok",
             "rows": [dict(r) for r in prev_rows]},
        ]),
    })


# ══════════ T1：prevNode 跨档按关联键取 ══════════

def test_prev_nodes_alias_name_links_master(monkeypatch):
    """旧档无 sectorId 但名字是别名 → 按当前别名表解析成实体 ID 关联。"""
    db = _master_db([{"board": "存储", "node": "weakening"}])
    _patch_master(monkeypatch)
    keyed = ops._prev_nodes_of(db, D1)
    assert keyed == {"id:sm-0001": "weakening"}
    linked = ops._prev_nodes_linked(db, keyed, {"存储芯片": "sm-0001"})
    assert linked == {"存储芯片": "weakening"}


def test_prev_nodes_unresolved_both_sides_normalized_name_equal(monkeypatch):
    """两边都未解析 → 归一名精确等值关联（计数括号等写法差异归一后相等）。"""
    db = _master_db([{"board": "神秘板(3)", "node": "brewing"}])
    _patch_master(monkeypatch)
    keyed = ops._prev_nodes_of(db, D1)
    assert keyed == {"name:神秘板": "brewing"}
    linked = ops._prev_nodes_linked(db, keyed, {"神秘板": ""})
    assert linked == {"神秘板": "brewing"}


def test_prev_nodes_half_resolved_not_linked(monkeypatch):
    """单边解析失败 → 键不相等不关联（prevNode 缺席，不伪值）；双向同规。"""
    # 昨日档行挂实体 ID、当日同名未解析：昨日=id 键，当日=归一名键 → 不关联
    db = _master_db([{"board": "神秘板", "node": "normal", "sectorId": "sm-9999"}])
    _patch_master(monkeypatch)
    keyed = ops._prev_nodes_of(db, D1)
    assert keyed == {"id:sm-9999": "normal"}
    assert ops._prev_nodes_linked(db, keyed, {"神秘板": ""}) == {}
    # 反向：昨日未解析、当日挂实体 ID → 同样不关联
    db2 = _master_db([{"board": "神秘板", "node": "normal"}])
    keyed2 = ops._prev_nodes_of(db2, D1)
    assert keyed2 == {"name:神秘板": "normal"}
    assert ops._prev_nodes_linked(db2, keyed2, {"神秘板": "sm-9999"}) == {}


def test_prev_nodes_legacy_name_keyed_unchanged(monkeypatch):
    """legacy 逐字不变：不管 sectorId、不做别名解析，按板块名精确等值。"""
    # legacy 行为断言显式钉 legacy（.env.local 可把缺省切到 master，不钉随环境红绿不一）
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: False)
    db = _master_db([{"board": "存储", "node": "weakening"},
                     {"board": "神秘板", "node": "ice", "sectorId": "sm-0001"}])
    assert ops._prev_nodes_of(db, D1) == {"存储": "weakening", "神秘板": "ice"}


def test_prev_nodes_doc_missing_none_both_modes(monkeypatch):
    db = _master_db([])
    db._cols[COL_NODES] = FakeCol([])
    assert ops._prev_nodes_of(db, D1) is None
    _patch_master(monkeypatch)
    assert ops._prev_nodes_of(db, D1) is None
    assert ops._prev_nodes_of(db, None) is None


def _settle_env(monkeypatch, master_rows):
    """settle_day 依赖全桩（聚合/晋级/龙头状态/序列），assemble_rows 走真实现；
    交易日轴给足昨日（D1），昨日节点档才参与装配。"""
    monkeypatch.setattr(ops, "trading_dates_before",
                        lambda db, date, n=1, dataset_id=None: [D1] if date == D0 else [])
    monkeypatch.setattr(ops, "day_leader_rows",
                        lambda db, date, dataset_id, prev_date=None, **kw:
                            (list(master_rows), {"jiuyanFinalFound": True}))
    monkeypatch.setattr(ops, "_leader_day_states", lambda db, date, rows, dataset_id: {})
    monkeypatch.setattr(ops, "_promotion_by_board",
                        lambda db, prev_date, date, dataset_id:
                            {"ok": True, "byBoard": {}, "ge2ByBoard": {},
                             "outByBoard": {}, "outGe2ByBoard": {}, "unattributed": []})
    monkeypatch.setattr(ops, "board_count_history", lambda db, date, days=21, dataset_id=None: {})
    monkeypatch.setattr(ops, "_member_ratio_history",
                        lambda db, date, days=21, dataset_id=None: {})
    monkeypatch.setattr(ops, "_agg_rows_compute", lambda db, date, dataset_id: [])
    monkeypatch.setattr(ops, "_static_rows_compute", lambda db, date, boards: {})


def _master_row():
    return {"board": "存储芯片", "sectorId": "sm-0001", "masterBasis": True,
            "code": "600001", "name": "甲", "streak": 2, "time": "09:25:00",
            "boardN": 2, "othersN": 1, "zhabanN": 0,
            "ladderShape": {"first": 1, "two": 1, "threePlus": 0, "unknown": 0},
            "peerCodes": ["600005"], "boardCodes": ["600001", "600005"],
            "leaderSealedToday": True, "segment": "main"}


def test_settle_day_master_prev_node_linked_by_sector(monkeypatch):
    """装配集成：昨日档行=别名旧名（无 sectorId），今日行挂实体 ID → prevNode 按
    实体关联成功；行级 sectorId 照常挂载。"""
    _settle_env(monkeypatch, [_master_row()])
    _patch_master(monkeypatch)
    db = _master_db([{"board": "存储", "node": "weakening"}])
    db._cols[COL_NODES].docs.append(
        {"_id": f"{D1}:SECTOR_NODES", "tradingDate": D1, "status": "ok",
         "rows": [{"board": "存储", "node": "weakening"}]})
    ops.settle_day(db, D0)
    doc = db._cols[COL_NODES].find_one({"_id": f"{D0}:SECTOR_NODES"})
    row = doc["rows"][0]
    assert row["prevNode"] == "weakening"
    assert not any("昨日节点不可考" in n for n in row["notes"])
    assert row["sectorId"] == "sm-0001"


def test_settle_day_legacy_prev_node_still_name_exact(monkeypatch):
    """legacy：昨日档行名「存储」≠ 今日板块名「存储芯片」→ prevNode 缺席（逐字不变）。"""
    # legacy 行为断言显式钉 legacy（.env.local 可把缺省切到 master，不钉随环境红绿不一）
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: False)
    _settle_env(monkeypatch, [{k: v for k, v in _master_row().items()
                               if k not in ("sectorId", "masterBasis")}])
    db = _master_db([{"board": "存储", "node": "weakening"}])
    ops.settle_day(db, D0)
    doc = db._cols[COL_NODES].find_one({"_id": f"{D0}:SECTOR_NODES"})
    assert doc["rows"][0]["prevNode"] is None
    assert "membershipBasis" not in doc and "seriesBasis" not in doc


# ══════════ T2：档级归档基准披露 ══════════

def test_settle_day_master_doc_series_basis_mixed(monkeypatch):
    """档级 seriesBasis 在场：masterDocDays=已按主数据口径落档数，不足窗口 → mixed。"""
    _settle_env(monkeypatch, [_master_row()])
    _patch_master(monkeypatch)
    docs = [{"_id": f"2026-12-{d:02d}:SECTOR_NODES", "membershipBasis": "sector_master"}
            for d in range(1, 4)]                       # 3 个主数据口径档
    docs.append({"_id": "2026-12-10:SECTOR_NODES"})     # 切换前档（无基准键）
    db = FakeDB({
        COL_MASTER: FakeCol([{"_id": "_release", "version": "v1"}]),
        COL_ALIAS: FakeCol([]),
        COL_NODES: FakeCol(docs),
    })
    ops.settle_day(db, D0)
    doc = db._cols[COL_NODES].find_one({"_id": f"{D0}:SECTOR_NODES"})
    assert doc["membershipBasis"] == "sector_master"
    assert doc["seriesBasis"] == {"basis": "sector_master", "windowDays": 21,
                                  "masterDocDays": 3, "mixed": True}


def test_settle_day_master_doc_series_basis_window_closed(monkeypatch):
    """主数据口径档数达窗口天数 → mixed=False（归档序列不再跨两种基准）。"""
    _settle_env(monkeypatch, [_master_row()])
    _patch_master(monkeypatch)
    dates = (["2026-11-2%d" % d for d in range(5, 10)]
             + [f"2026-12-{d:02d}" for d in range(1, 17)])   # 21 个 ≤ D0 的档期
    docs = [{"_id": f"{d}:SECTOR_NODES", "membershipBasis": "sector_master"}
            for d in dates]
    db = FakeDB({
        COL_MASTER: FakeCol([{"_id": "_release", "version": "v1"}]),
        COL_ALIAS: FakeCol([]),
        COL_NODES: FakeCol(docs),
    })
    ops.settle_day(db, D0)
    doc = db._cols[COL_NODES].find_one({"_id": f"{D0}:SECTOR_NODES"})
    assert doc["seriesBasis"]["masterDocDays"] == 21
    assert doc["seriesBasis"]["mixed"] is False
