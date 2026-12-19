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


def test_shadow_subboard_reclassification_and_rates(monkeypatch):
    """subBoard 重分类：legacy 根名的 master 成员集包含该码 → 归同分支子板
    （kind=subBoard，不计分歧）；严格同名率分母不含子板、含子板率
    agreeOrSubRate 的分母 comparable = agree + sub + different + legacyOnly +
    masterOnly。"""
    import backend.operations.auction_trial_derive as atd
    import backend.operations.sector_master_shadow as shadow_mod
    from backend.services.jev import jiuyan_board

    member_calls: list[tuple] = []

    def fake_primary_index(date, db, **kw):
        return {"600001": "存储芯片", "600002": "军工"}, {"snapshotDate": date}

    def fake_members_of_name(name, date, db, **kw):
        member_calls.append((name, kw))
        if name == "AI硬件":
            return {"codes": ["600001"], "n": 1}      # 600001 ∈ 根名成员 → 子板
        return {"codes": [], "n": 0}                   # 真分歧

    monkeypatch.setattr(shadow_mod, "primary_index", fake_primary_index)
    monkeypatch.setattr(shadow_mod, "members_of_name", fake_members_of_name)
    monkeypatch.setattr(shadow_mod, "resolve_sector",
                        lambda name, db: {"sectorId": "s", "name": name,
                                          "type": "industry"})
    monkeypatch.setattr(atd, "load_trial_rows", lambda db, date: (
        {"600001": {"pct0925": 5.0}, "600002": {"pct0925": 3.0}}, {"state": "ok"}))
    monkeypatch.setattr(jiuyan_board, "board_attribution",
                        lambda db, rows, date=None: {
                            "600001": {"board": "AI硬件"},
                            "600002": {"board": "算力"}})
    monkeypatch.setattr(jiuyan_board, "board_index", lambda db: ({}, {}))

    db = _WriteRecordingDB()
    out = shadow_mod.shadow(db, "2026-12-18")
    trial = out["trial"]
    assert trial["subBoard"] == 1
    assert trial["different"] == 1          # 600002 算力→军工 不入子板
    kinds = sorted(d["kind"] for d in trial["diffs"])
    assert kinds == ["different", "subBoard"]
    assert trial["comparable"] == 2         # 0 agree + 1 sub + 1 different
    assert trial["agreementRate"] == 0.0    # 严格同名率：agree/原 compared
    assert trial["agreeOrSubRate"] == round(1 / 2, 4)
    # 子板重分类的成员查询同样显式只读
    assert member_calls and all(kw == {"allow_lazy": False} for _n, kw in member_calls)
    assert out["legacyIndexError"] is None
    assert out["diffSummary"] == {"legacyMissingMasterHas": 0,
                                  "legacyHasMasterMissing": 0}
    assert out["sixWayNameAxisCheck"]["status"] == "不可考"


def test_board_resolution_master_n_none_when_snapshot_missing(monkeypatch):
    """已解析但快照缺档：masterN 记 None（缺席≠0，不与「0 成员」混同）。"""
    import backend.operations.sector_master_shadow as shadow_mod

    monkeypatch.setattr(shadow_mod, "resolve_sector",
                        lambda name, db: {"sectorId": "s", "name": name,
                                          "type": "coarse"})
    monkeypatch.setattr(shadow_mod, "members_of_name",
                        lambda name, date, db, **kw: None)
    out = shadow_mod._board_resolution(["某板块"], "2026-12-18", object(), {})
    row = out["rows"][0]
    assert row["masterResolved"] is True
    assert row["masterN"] is None
    assert row["nDiff"] is None
    assert out["scaleDiffRows"] == 0
