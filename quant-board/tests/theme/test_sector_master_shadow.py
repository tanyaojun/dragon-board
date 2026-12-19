# -*- coding: utf-8 -*-
"""板块主数据影子对比单元测试（纯函数与只读性，全 fake 零真库零网络）。"""
from __future__ import annotations

from backend.operations.sector_master_shadow import compare_trial


def test_compare_trial_classification_and_rate():
    attribution = {
        "600001": {"board": "AI硬件"},
        "600002": {"board": "AI硬件"},
        "600003": {"board": "算力"},
        "600004": {"board": "大消费"},
        "600005": {"board": ""},
        "600006": {"board": "军工"},
    }
    primary = {"600001": "AI硬件", "600002": "AI硬件", "600003": "AI硬件",
               "600005": "机器人"}
    out = compare_trial(attribution, primary, sorted(attribution))
    assert out["agree"] == 2
    assert out["different"] == 1          # 算力 vs AI硬件
    assert out["legacyOnly"] == 2         # 大消费、军工 legacy 有 master 无
    assert out["masterOnly"] == 1         # 机器人 master 有 legacy 无
    assert out["neither"] == 0
    assert out["agreementRate"] == round(2 / 6, 4)
    kinds = sorted(d["kind"] for d in out["diffs"])
    assert kinds == ["different", "legacy_only", "legacy_only", "master_only"]


def test_compare_trial_empty_inputs():
    out = compare_trial({}, {}, [])
    assert out["codes"] == 0 and out["agreementRate"] is None


def test_compare_trial_normalizes_names():
    out = compare_trial({"600001": {"board": "存储芯片(3)"}}, {"600001": "存储芯片"},
                        ["600001"])
    assert out["agree"] == 1 and out["agreementRate"] == 1.0


class _WriteRecordingCol:
    def __init__(self, writes, docs=None):
        self._writes = writes
        self._docs = list(docs or [])

    def find(self, q=None, proj=None):
        return list(self._docs)

    def find_one(self, q=None, proj=None, **kw):
        return None

    def replace_one(self, *a, **k):
        self._writes.append("replace_one")

    def insert_one(self, *a, **k):
        self._writes.append("insert_one")

    def update_one(self, *a, **k):
        self._writes.append("update_one")

    def delete_one(self, *a, **k):
        self._writes.append("delete_one")

    def delete_many(self, *a, **k):
        self._writes.append("delete_many")


class _WriteRecordingDB:
    def __init__(self, docs_by_col=None):
        self.writes: list[str] = []
        self._docs = dict(docs_by_col or {})
        self._cols: dict = {}

    def __getitem__(self, name):
        if name not in self._cols:
            self._cols[name] = _WriteRecordingCol(self.writes, self._docs.get(name))
        return self._cols[name]


def test_shadow_is_readonly_for_any_date(monkeypatch):
    """影子对比对任何日期（含今天）零写库：快照解析器调用全部显式只读
    （allow_lazy=False，当日档缺席不触发懒构建），且不写任何集合。"""
    import backend.operations.auction_trial_derive as atd
    import backend.operations.sector_master_shadow as shadow_mod
    from backend.services.jev import jiuyan_board

    resolver_calls: list[tuple] = []

    def fake_primary_index(date, db, **kw):
        resolver_calls.append(("primary_index", kw))
        return {"600001": "AI硬件"}, {"snapshotDate": date, "codes": 1}

    def fake_members_of_name(name, date, db, **kw):
        resolver_calls.append(("members_of_name", kw))
        return {"codes": ["600001"], "n": 1}

    def fake_resolve_sector(name, db):
        return {"sectorId": "s1", "name": name, "type": "industry", "policy": ""}

    monkeypatch.setattr(shadow_mod, "primary_index", fake_primary_index)
    monkeypatch.setattr(shadow_mod, "members_of_name", fake_members_of_name)
    monkeypatch.setattr(shadow_mod, "resolve_sector", fake_resolve_sector)
    monkeypatch.setattr(atd, "load_trial_rows",
                        lambda db, date: ({"600001": {"pct0925": 5.0}},
                                          {"state": "ok"}))
    monkeypatch.setattr(jiuyan_board, "board_attribution",
                        lambda db, rows, date=None: {"600001": {"board": "AI硬件"}})
    monkeypatch.setattr(jiuyan_board, "board_index",
                        lambda db: ({"600001": "AI硬件"}, {"codes": 1}))

    db = _WriteRecordingDB({"hotlist_jev_sector_nodes": [
        {"tradingDate": "2026-12-19", "rows": [{"board": "AI硬件"}]}]})
    out = shadow_mod.shadow(db, "2026-12-19")
    assert out["ok"] is True
    kinds = [k for k, _kw in resolver_calls]
    assert kinds.count("primary_index") == 1
    assert kinds.count("members_of_name") >= 1
    assert all(kw == {"allow_lazy": False} for _k, kw in resolver_calls)
    assert db.writes == []
