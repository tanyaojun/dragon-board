# -*- coding: utf-8 -*-
"""board_count_history master 模式序列键域测试（全 fake，零真库零网络零模型）。

钉住：master 模式序列键 = 实体标准名（同一实体的多个分组名/别名并入一行，
成员按实体全成员计），未解析分组保留原名键；legacy 仍按分组名逐日精确等值。
"""
from __future__ import annotations

import re

import pytest

import backend.operations.theme_leader_baseline as tlb
from backend.services.theme.sector_master import resolver

D0, D1 = "2026-12-18", "2026-12-17"

COL_MASTER = "sector_master"
COL_ALIAS = "sector_master_alias"
COL_SNAPSHOT = "sector_master_snapshot"


class FakeCol:
    def __init__(self, docs=None):
        self.docs = [dict(d) for d in (docs or [])]

    @staticmethod
    def _match(d, q):
        for k, v in (q or {}).items():
            if isinstance(v, dict):
                if "$lt" in v and not (d.get(k) is not None and str(d[k]) < str(v["$lt"])):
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


def _master_db():
    """实体「存储芯片」带两个别名分组名 + 一个未解析分组；快照全成员 3 只。"""
    return FakeDB({
        COL_MASTER: FakeCol([
            {"_id": "sm-0001", "name": "存储芯片", "type": "industry", "status": "active"},
        ]),
        COL_ALIAS: FakeCol([
            {"_id": "存储芯片", "sectorId": "sm-0001", "state": "active"},
            {"_id": "存储", "sectorId": "sm-0001", "state": "active"},
        ]),
        COL_SNAPSHOT: FakeCol([
            {"_id": D1, "version": "v1",
             "sectors": {"sm-0001": {"codes": ["600001", "600002", "600003"], "n": 3}},
             "primary": {}},
        ]),
        "jiuyan_action": FakeCol([
            {"_id": f"{D1}:final", "kind": "jiuyan_action", "tradingDate": D1,
             "fields": [
                 {"name": "存储", "stocks": [{"code": "600001"}]},
                 {"name": "存储芯片", "stocks": [{"code": "600001"}, {"code": "600002"}]},
                 {"name": "全新分组", "stocks": [{"code": "600003"}]},
             ]},
        ]),
    })


def _patch_master(monkeypatch):
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: True)
    monkeypatch.setattr(tlb, "sealed_and_info",
                        lambda db, date, dataset_id=None:
                            ({"600001", "600002", "600003"}, {}, {"thsPoolFound": True}))
    import backend.operations.jev_label_jiuyan as jlj
    monkeypatch.setattr(jlj, "jiuyan_streak_map", lambda db, date, dataset_id=None: {})


def test_board_count_history_master_keys_entity_standard_names(monkeypatch):
    """master：两个分组名同属一个实体 → 序列只有该实体标准名一个键；家数列
    =韭研分组口径（两分组码集并集∩封板，2 只）；未解析分组保留原名键。"""
    _patch_master(monkeypatch)
    hist = tlb.board_count_history(_master_db(), D0, days=5)
    assert set(hist) == {"存储芯片", "全新分组"}
    assert hist["存储芯片"] == [(D1, 2)]   # 分组口径：{600001}∪{600001,600002}
    assert hist["全新分组"] == [(D1, 1)]


def test_board_count_history_legacy_keys_label_group_names(monkeypatch):
    """legacy：分组名逐日精确等值，两个分组名各出一个键（不改旧行为）。"""
    # legacy 行为断言显式钉 legacy（.env.local 可把缺省切到 master，不钉随环境红绿不一）
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: False)
    monkeypatch.setattr(tlb, "sealed_and_info",
                        lambda db, date, dataset_id=None:
                            ({"600001", "600002", "600003"}, {}, {"thsPoolFound": True}))
    import backend.operations.jev_label_jiuyan as jlj
    monkeypatch.setattr(jlj, "jiuyan_streak_map", lambda db, date, dataset_id=None: {})
    hist = tlb.board_count_history(_master_db(), D0, days=5)
    assert set(hist) == {"存储", "存储芯片", "全新分组"}
    assert hist["存储"] == [(D1, 1)]
    assert hist["存储芯片"] == [(D1, 2)]
    assert hist["全新分组"] == [(D1, 1)]
