# -*- coding: utf-8 -*-
"""板块主数据切换观察工具单元测试（全 fake 库：零真库零网络零写库）。"""
from __future__ import annotations

import json

import pytest

from backend.operations import sector_master_observe as obs
from backend.services.theme.sector_master import resolver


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


class BoomCol:
    """读失败假件：find 抛异常（读失败与集合为空分开上报的触发器）。"""

    def find(self, q=None, proj=None):
        raise RuntimeError("db down")

    def find_one(self, q=None, proj=None, **kw):
        raise RuntimeError("db down")


class FakeDB:
    def __init__(self, cols=None):
        self._cols = dict(cols or {})

    def __getitem__(self, name):
        return self._cols.setdefault(name, FakeCol())


_D0, _D1, _D2, _D3 = "2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17"
_VER = "v2"


@pytest.fixture(autouse=True)
def _clean_cache():
    resolver.reset_sector_master_cache()
    yield
    resolver.reset_sector_master_cache()


def _close_doc(day, *, basis=None, version=None, unresolved=None, rows=None,
               series=None, meta=None):
    doc = {"_id": f"{day}:SECTOR_NODES", "tradingDate": day, "status": "ok",
           "rows": rows if rows is not None else [{"board": "存储芯片", "count": 2}]}
    if basis is not None:
        doc["membershipBasis"] = basis
    if version is not None:
        doc["masterVersion"] = version
    if unresolved is not None:
        doc["unresolvedNames"] = unresolved
    if series is not None:
        doc["seriesBasis"] = series
    if meta is not None:
        doc["meta"] = meta
    return doc


def _auction_doc(day, *, meta=None, basis=None, version=None):
    doc = {"_id": f"{day}:AUCTION_NODES", "tradingDate": day, "status": "ok",
           "rows": [{"board": "存储芯片", "sectorId": "sm-0001", "n0a": 1}]}
    if meta is not None:
        doc["meta"] = meta
    if basis is not None:
        doc["membershipBasis"] = basis
    if version is not None:
        doc["masterVersion"] = version
    return doc


def _label_doc(day, board, *, version=None, status="ok", usage=None):
    doc = {"_id": f"{day}:{board}:leader", "tradingDate": day, "board": board,
           "status": status, "sectorId": "sm-0001"}
    if version is not None:
        doc["masterVersion"] = version
    if usage is not None:
        doc["usage"] = usage
    return doc


def _relay_doc(day, *, basis=None, version=None, unresolved=None, sectors=None):
    doc = {"_id": f"{day}:RELAY", "tradingDate": day, "status": "ok",
           "relayStructure": {"sectors": sectors if sectors is not None
                              else [{"name": "存储芯片", "sectorId": "sm-0001"}]}}
    if basis is not None:
        doc["membershipBasis"] = basis
    if version is not None:
        doc["masterVersion"] = version
    if unresolved is not None:
        doc["unresolvedNames"] = unresolved
    return doc


def _db() -> FakeDB:
    """三日窗口库：收盘/竞价节点档、两套打标档、接力/周期档 + 注册表（v2）+ 快照。

    D3 无收盘/竞价/接力档（缺档信号）；D1 无快照（缺席）；D2/D3 快照回落 D2 档（stale）。
    """
    return FakeDB({
        "jiuyan_action": FakeCol([{"_id": f"{d}:final", "tradingDate": d,
                                   "updateKind": "final"}
                                  for d in (_D1, _D2, _D3)]),
        "sector_master": FakeCol([{"_id": "_release", "version": _VER}]),
        "sector_master_alias": FakeCol(),
        "sector_master_snapshot": FakeCol([
            {"_id": _D0, "version": _VER, "sectors": {}, "primary": {}},
            {"_id": _D2, "version": _VER, "sectors": {
                "sm-0001": {"codes": ["600001"], "n": 1}},
             "primary": {"600001": "存储芯片"}}]),
        obs.CLOSE_NODES_COLLECTION: FakeCol([
            _close_doc(_D1, basis="sector_master", version=_VER,
                       unresolved=["旧名"], series={"mixed": True}),
            _close_doc(_D2, version="v1", unresolved=[]),   # 切换起点后旧基准 + 版本过期
        ]),
        obs.AUCTION_NODES_COLLECTION: FakeCol([
            _auction_doc(_D1, meta={"masterUnavailable": "snapshot_missing"},
                         basis="sector_master", version=_VER),
        ]),
        obs.AUCTION_LABELS_COLLECTION: FakeCol([
            _label_doc(_D1, "存储芯片", version="v1"),
            _label_doc(_D2, "存储芯片", version=_VER),
        ]),
        obs.THEME_LABELS_COLLECTION: FakeCol([
            _label_doc(_D2, "存储芯片", status="degraded", usage={}),
        ]),
        obs.RELAY_COLLECTION: FakeCol([
            _relay_doc(_D1, basis="sector_master", version=_VER, unresolved=["旧名"]),
        ]),
        obs.CYCLE_COLLECTION: FakeCol([
            {"_id": f"{_D2}:存储芯片:main", "tradingDate": _D2,
             "board": "存储芯片", "sectorId": "sm-0001"},
            {"_id": f"{_D2}:核聚变:main", "tradingDate": _D2,
             "board": "核聚变", "sectorId": "sm-0001",
             "sourceNames": ["核聚变", "可控核聚变"]},
        ]),
    })


def _signals_of(out: dict, kind: str) -> list[dict]:
    return [s for s in out.get("signals") or [] if s.get("kind") == kind]


# ══════════ 切换起点侦测 ══════════

def test_detect_switch_start_earliest_master_doc():
    db = FakeDB({obs.CLOSE_NODES_COLLECTION: FakeCol([
        _close_doc(_D2, basis="sector_master"),
        _close_doc(_D1, basis="sector_master"),
        _close_doc(_D0),   # 旧基准档不参与侦测
    ])})
    start, errors = obs.detect_switch_start(db)
    assert start == _D1 and errors == {}


def test_detect_switch_start_read_failure_not_reported_as_no_switch():
    db = FakeDB({obs.CLOSE_NODES_COLLECTION: BoomCol()})
    start, errors = obs.detect_switch_start(db)
    assert start is None
    assert errors == {obs.CLOSE_NODES_COLLECTION: "RuntimeError"}
    # 无 --since 且侦测读失败：ok=False 且原因区分「读失败」与「未挂载」
    out = obs.observe(db)
    assert out["ok"] is False
    assert "侦测读失败" in out["reason"] and "未侦测到切换" not in out["reason"]


def test_observe_not_detected_no_switch():
    db = _db()
    db._cols[obs.CLOSE_NODES_COLLECTION] = FakeCol([_close_doc(_D1)])  # 全为旧基准
    out = obs.observe(db)
    assert out["ok"] is False
    assert "未侦测到切换" in out["reason"]
    assert out["savedTo"] is None and "daysRows" not in out


# ══════════ 单日六路段 ══════════

def test_observe_day_sections_all_six_paths():
    row = obs.observe_day(_db(), _D2, current_version=_VER)
    # 主数据快照段（回落 D2 当日档）
    assert row["master"]["present"] is True
    assert row["master"]["snapshotDate"] == _D2 and row["master"]["stale"] is False
    assert row["master"]["registryVersion"] == _VER
    # 收盘节点档段：旧基准档（无 membershipBasis）→ 未挂载披露
    assert row["closeNodes"]["present"] is True
    assert row["closeNodes"]["membershipBasis"] is None
    assert row["closeNodes"]["masterVersion"] == "v1"
    assert row["closeNodes"]["rows"] == 1
    assert row["closeNodes"]["seriesBasisMixed"] is None
    # 竞价节点档段：缺档 + meta 降级键透出
    assert row["auctionNodes"]["present"] is False
    assert row["auctionNodes"]["masterUnavailable"] is None
    # 两套打标档段：版本分布与 usage 记账（usage 缺席=零 usage）
    assert row["auctionLabels"]["docs"] == 1
    assert row["auctionLabels"]["masterVersionDist"] == {_VER: 1}
    assert row["themeLabels"]["statusDist"] == {"degraded": 1}
    assert row["themeLabels"]["degradedZeroUsage"] == 1
    # 接力档段
    assert row["relay"]["present"] is False
    # 题材周期档段
    assert row["themeCycle"]["docs"] == 2
    assert row["themeCycle"]["sectorIdMissingDocs"] == 0
    assert row["themeCycle"]["aliasMergedDocs"] == 1   # 带 sourceNames 的归并档数
    assert row["readFailed"] == []


def test_observe_day_master_snapshot_fallback_stale():
    row = obs.observe_day(_db(), _D1, current_version=_VER)
    assert row["master"]["present"] is True
    assert row["master"]["snapshotDate"] == _D0 and row["master"]["stale"] is True
    row3 = obs.observe_day(_db(), _D3, current_version=_VER)
    assert row3["master"]["snapshotDate"] == _D2 and row3["master"]["stale"] is True


# ══════════ signals 各类 ══════════

def test_observe_signals_fact_kinds():
    out = obs.observe(_db())
    assert out["ok"] is True
    kinds = {s["kind"] for s in out["signals"]}
    kinds_expected = {"master_snapshot_unavailable",        # D1 快照缺席
                      "master_unavailable",                 # D1 竞价档 meta 降级
                      "node_doc_without_membership_basis",  # D2 收盘档旧基准
                      "master_version_mismatch",            # D2 收盘档 v1 ≠ v2
                      "unresolved_names_changed",           # D1["旧名"] → D2[]
                      "close_nodes_missing",                # D3 缺收盘档
                      "auction_nodes_missing"}              # D3 缺竞价档
    assert kinds_expected <= kinds, kinds
    mismatches = _signals_of(out, "master_version_mismatch")
    assert any("收盘节点档" in s["detail"] for s in mismatches)
    assert any("竞价打标档" in s["detail"] for s in mismatches)
    # signals 只陈述事实：无阈值/结论类字段
    assert all(set(s) == {"date", "kind", "detail"} for s in out["signals"])
    # 切换起点后旧基准信号只对起点后旧档产出（D1 带 membershipBasis 不产出）
    assert [s["date"] for s in _signals_of(out, "node_doc_without_membership_basis")] == [_D2]


def test_observe_registry_read_failed_signal():
    db = _db()
    db._cols["sector_master"] = BoomCol()
    out = obs.observe(db)
    assert out["ok"] is True
    assert out["registryVersion"] is None
    assert out["registryReadError"] == "read_failed: RuntimeError"
    reg_signals = _signals_of(out, "registry_read_failed")
    assert len(reg_signals) == 1 and "RuntimeError" in reg_signals[0]["detail"]
    # 版本未知 → 版本过期类信号不产出（不猜）
    assert _signals_of(out, "master_version_mismatch") == []


def test_observe_read_failure_reported_in_errors_not_as_missing_chain():
    db = _db()
    db._cols[obs.CLOSE_NODES_COLLECTION] = BoomCol()
    out = obs.observe(db, since=_D1)
    assert out["ok"] is True
    assert out["errors"] == {obs.CLOSE_NODES_COLLECTION: "RuntimeError"}
    row = out["daysRows"][0]
    assert row["readFailed"] == [obs.CLOSE_NODES_COLLECTION]
    # 读失败不当「收盘链停」事实源：信号不产出，errors 上报
    assert _signals_of(out, "close_nodes_missing") == []


def test_observe_axis_source_failure_surfaced():
    db = _db()
    db._cols["jiuyan_action"] = BoomCol()
    out = obs.observe(db, since=_D1)
    assert out["ok"] is True
    assert out["axisErrors"] == {"jiuyan_action": "RuntimeError"}
    assert out["axis"] == [] and out["observedDays"] == 0
    assert out["daysComplete"] is False


def test_observe_since_overrides_detection():
    out = obs.observe(_db(), since=_D1, days=3)
    assert out["ok"] is True
    assert out["switchStart"] == _D1
    assert out["autoDetectedStart"] == _D1
    assert out["axis"] == [_D1, _D2, _D3] and out["daysComplete"] is True


# ══════════ 渲染与落盘 ══════════

def test_render_lines_ok_and_not_ok():
    out = obs.observe(_db())
    lines = obs.render_lines(out)
    assert any("板块主数据切换观察" in ln for ln in lines)
    assert any("汇总：已观察" in ln for ln in lines)
    assert any(ln.startswith("signals：") for ln in lines)
    # 未侦测到：渲染不报错且如实给原因
    db = _db()
    db._cols[obs.CLOSE_NODES_COLLECTION] = FakeCol([_close_doc(_D1)])
    lines2 = obs.render_lines(obs.observe(db))
    assert any("未侦测到切换" in ln for ln in lines2)
    assert len(lines2) == 2


def test_save_json_writes_backup_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(obs, "_BACKUP_DIR", tmp_path)
    out = obs.observe(_db())
    path = obs.save_json(out)
    assert path.exists() and path.name == f"observe-{_D1}-{_D3}.json"
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["savedTo"] == str(path)
    assert saved["switchStart"] == _D1


def test_run_cli_not_detected_exit_nonzero_no_file(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(obs, "_BACKUP_DIR", tmp_path)
    monkeypatch.setattr(
        "backend.data.repositories.repository_factory.get_runtime_mongodb_database",
        lambda: _db_with_no_master())
    args = type("A", (), {"since": None, "days": 5, "json": True})()
    assert obs.run_cli(args) == 1
    assert list(tmp_path.iterdir()) == []   # 不落产物
    assert "未侦测到切换" in capsys.readouterr().out


def test_run_cli_ok_saves_when_json_flag(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(obs, "_BACKUP_DIR", tmp_path)
    monkeypatch.setattr(
        "backend.data.repositories.repository_factory.get_runtime_mongodb_database",
        lambda: _db())
    args = type("A", (), {"since": None, "days": 5, "json": True})()
    assert obs.run_cli(args) == 0
    files = list(tmp_path.iterdir())
    assert len(files) == 1
    assert "结果已落盘" in capsys.readouterr().out


def _db_with_no_master() -> FakeDB:
    db = _db()
    db._cols[obs.CLOSE_NODES_COLLECTION] = FakeCol([_close_doc(_D1)])
    return db


def test_observe_since_earlier_than_detection_no_pre_switch_signal():
    """--since 早于自动侦测起点：切换前旧基准档（早于侦测起点）不产出
    「切换起点后仍为旧基准」信号；侦测起点之后的旧档照常产出。"""
    db = _db()
    db._cols["jiuyan_action"].docs.append(
        {"_id": f"{_D0}:final", "tradingDate": _D0, "updateKind": "final"})
    db._cols[obs.CLOSE_NODES_COLLECTION].docs.append(_close_doc(_D0))
    out = obs.observe(db, since=_D0, days=4)
    assert out["ok"] is True
    assert out["axis"][0] == _D0
    dates = [s["date"] for s in _signals_of(out, "node_doc_without_membership_basis")]
    assert dates == [_D2]      # _D0 早于侦测起点 _D1：不产出；_D2 仍产出


def test_label_section_usage_unknown_by_flag():
    """degraded 档 usage 记账：usageUnknown=True 旗标计「未知」；usage 对象在场
    （零 token）的档照旧计「零 usage」——旗标不吞并零 usage 计数。"""
    db = _db()
    d = _label_doc(_D2, "旧名", status="degraded", usage={})
    d["usageUnknown"] = True
    db._cols[obs.THEME_LABELS_COLLECTION].docs.append(d)
    row = obs.observe_day(db, _D2, current_version=_VER)
    assert row["themeLabels"]["degradedUsageUnknown"] == 1
    assert row["themeLabels"]["degradedZeroUsage"] == 2   # 两档 usage={} 零 token
