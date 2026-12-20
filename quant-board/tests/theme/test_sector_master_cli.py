# -*- coding: utf-8 -*-
"""sector_master CLI 单元测试（全 fake，零真库零网络；main([...]) 直跑）。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.operations import sector_master as cli
from backend.services.theme.sector_master import sources
from backend.services.theme.sector_master.store import (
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


def _make_db(*, with_extra_board: bool = True) -> FakeDB:
    extra = [{"board": "减速器"}] if with_extra_board else []
    return FakeDB({
        sources.COLLECTION_TREE: FakeCol([
            {"_id": "0057", "name": "存储芯片", "batchDate": "2026-12-16",
             "stockN": 6, "stocks": [{"code": f"sh6000{i:02d}"} for i in range(6)]},
            {"_id": "0075", "name": "存储芯片", "batchDate": "2026-10-25",
             "stockN": 1, "stocks": [{"code": "sh600003"}]},
            {"_id": "0090", "name": "机器人", "batchDate": "2026-12-16",
             "stockN": 5, "stocks": [{"code": f"sz60010{i}"} for i in range(5)]},
        ]),
        sources.COLLECTION_THEMES: FakeCol([
            {"id": "403", "name": "存储芯片"},
            {"id": "404", "name": "机器人"},
        ]),
        sources.COLLECTION_THEME_MAPPINGS: FakeCol(
            [{"themeId": "403", "stockCode": f"sh6000{i:02d}",
              "updatedAt": "2026-12-18T08:30:00"} for i in range(6)]
            + [{"themeId": "404", "stockCode": "sz600100",
                "updatedAt": "2026-12-18T08:30:00"}]),
        sources.COLLECTION_ACTION: FakeCol(
            [{"_id": f"{day}:final", "tradingDate": day, "updateKind": "final",
              "fields": [{"name": "存储芯片", "stocks": [{"code": "sh600001"}]},
                         {"name": "机器人", "stocks": [{"code": "sz600100"}]}]}
             for day in _AXIS]),
        sources.COLLECTION_SECTOR_NODES: FakeCol([
            {"_id": f"{day}:SECTOR_NODES", "tradingDate": day,
             "rows": [{"board": "存储芯片"}, {"board": "机器人"}] + extra,
             "aggExtraRows": []} for day in _AXIS]),
        "sector_industry_mapping": FakeCol([
            {"_id": "存储芯片", "board": "存储芯片", "industryNames": ["存储芯片"],
             "industryCodes": ["0057"],
             "matchType": "manual", "updatedAt": "2026-10-25T00:00:00"},
            {"_id": "白色家电", "board": "白色家电", "industryNames": ["机器人"],
             "matchType": "manual", "updatedAt": "2026-10-25T00:00:00"},
        ]),
        "theme_industry_mapping": FakeCol([
            {"_id": "机器人", "theme": "机器人", "industryNames": ["机器人"],
             "matchType": "exact", "updatedAt": "2026-12-17T00:00:00"},
        ]),
        "jiuyan_industry_root_mapping": FakeCol([
            {"_id": "机器人", "nodeName": "机器人", "rootName": "存储芯片",
             "matchType": "manual"},
        ]),
        "theme_dict_governance": FakeCol(),
    })


def _run(argv, db, monkeypatch, capsys):
    monkeypatch.setattr("backend.operations.sector_master._get_db", lambda: db)
    code = cli.main(argv)
    out = json.loads(capsys.readouterr().out)
    return code, out


@pytest.fixture(autouse=True)
def _patch_board_index(monkeypatch):
    monkeypatch.setattr(
        "backend.services.jev.jiuyan_board.board_index",
        lambda db: ({**{f"6000{i:02d}": "存储芯片" for i in range(6)},
                     **{f"60010{i}": "机器人" for i in range(5)}},
                    {"nodes": 2, "codes": 11, "rootMapped": 1}))
    yield


def test_cli_baseline(capsys, monkeypatch):
    # legacy 行为断言显式钉 legacy（.env.local 可把缺省切到 master，不钉随环境红绿不一）
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: False)
    db = _make_db()
    code, out = _run(["baseline", "--since", "2026-12-01", "--date", _DATE],
                     db, monkeypatch, capsys)
    assert code == 0 and out["ok"] is True
    assert out["nameSystems"]["close_node"] == 3
    assert out["nameSystems"]["tree"] == 2
    assert out["nameSystems"]["kpl_theme"] == 2
    assert out["universe"] > 0
    assert out["mappingTables"]["sector_industry_mapping"]["rows"] == 2
    assert out["mappingTables"]["theme_industry_mapping"]["matchTypes"] == {"exact": 1}
    assert out["mappingTables"]["jiuyan_industry_root_mapping"]["matchTypes"] == \
        {"manual": 1}
    assert set(out["trialAttribution"]) == {"rows", "treeBucket", "nameBridge",
                                            "labelHistory", "unattributed", "meta"}
    definitions = {d["name"]: d for d in out["closeBoardDefinitions"]}
    assert definitions["存储芯片"]["A"] == 6
    assert definitions["存储芯片"]["B"] == 6
    assert definitions["存储芯片"]["C"] == 6
    assert definitions["机器人"]["A"] == 5
    assert out["closeBoardSummary"]["names"] == 3    # 减速器（12-18 close_node）也在列


class _ReadFailCol:
    def find(self, *a, **k):
        raise RuntimeError("collection unreadable")


def test_cli_baseline_reports_mapping_table_read_failure(capsys, monkeypatch):
    """对照表读失败：行数按 0，同时顶层 errors 记 {集合: 异常类型}，不与空表混同。"""
    db = _make_db()
    db["theme_industry_mapping"] = _ReadFailCol()
    code, out = _run(["baseline", "--since", "2026-12-01", "--date", _DATE],
                     db, monkeypatch, capsys)
    assert code == 0 and out["ok"] is True
    assert out["mappingTables"]["theme_industry_mapping"]["rows"] == 0
    assert out["errors"]["theme_industry_mapping"] == "RuntimeError"
    assert out["mappingTables"]["sector_industry_mapping"]["rows"] == 2
    assert "sector_industry_mapping" not in out["errors"]


def test_cli_status(capsys, monkeypatch):
    db = _make_db()
    store = SectorMasterStore(db)
    store.upsert_entity({"_id": "sm-0001", "name": "存储芯片", "type": "industry",
                         "status": "active",
                         "membership": {"policy": "tree_node", "nodeCodes": ["0057"]}})
    store.upsert_alias({"_id": "存储芯片", "state": "active", "sectorId": "sm-0001"})
    store.write_release({"version": "v1", "publishedAt": "t", "gates": {}})
    code, out = _run(["status"], db, monkeypatch, capsys)
    assert code == 0 and out["ok"] is True
    assert out["release"]["version"] == "v1"
    assert out["entities"]["byStatus"] == {"active": 1}
    assert out["aliases"]["byState"] == {"active": 1}
    assert out["latestSnapshot"] is None


def test_cli_import_confirmed_dry_run(capsys, monkeypatch):
    db = _make_db()
    code, out = _run(["import-confirmed", "--dry-run"], db, monkeypatch, capsys)
    assert code == 0
    assert out["ok"] is True and out["write"] is False
    assert db[COLLECTION_MASTER].docs == []
    code2, out2 = _run(["import-confirmed"], db, monkeypatch, capsys)
    assert code2 == 0 and out2["write"] is True and out2["entities"]["created"] > 0
    assert db[COLLECTION_MASTER].docs


def test_cli_propose_dry_run(capsys, monkeypatch):
    db = _make_db()
    _run(["import-confirmed"], db, monkeypatch, capsys)
    before = [dict(d) for d in db[COLLECTION_MASTER].docs]
    code, out = _run(["propose", "--dry-run"], db, monkeypatch, capsys)
    assert code == 0 and out["ok"] is True and out["write"] is False
    assert [dict(d) for d in db[COLLECTION_MASTER].docs] == before
    code2, out2 = _run(["propose"], db, monkeypatch, capsys)
    assert code2 == 0 and out2["ok"] is True


def test_cli_sheet_and_import(tmp_path, capsys, monkeypatch):
    db = _make_db()
    _run(["import-confirmed"], db, monkeypatch, capsys)
    _run(["propose"], db, monkeypatch, capsys)
    code, out = _run(["sheet", "--kind", "synonyms", "--out", str(tmp_path)],
                     db, monkeypatch, capsys)
    assert code == 0 and out["ok"] is True
    assert (tmp_path / "synonyms.md").exists()
    lines = (tmp_path / "synonyms.md").read_text(encoding="utf-8").splitlines()
    data_rows = [line for line in lines if line.startswith("| synonyms-")]
    assert data_rows, "评审表应含数据行"
    cells = data_rows[0].split("|")
    first_id, first_target = cells[1].strip(), cells[2].strip()
    verdict_path = tmp_path / "verdict.md"
    # 裁决行须带上表内的对象列：导入时核对编号与对象一致
    verdict_path.write_text(
        "| 编号 | 对象 | 证据 | 建议 | 裁决 |\n| --- | --- | --- | --- | --- |\n"
        f"| {first_id} | {first_target} | e | s | 否决 |\n", encoding="utf-8")
    code2, out2 = _run(["import", "--file", str(verdict_path), "--operator", "tester"],
                       db, monkeypatch, capsys)
    assert code2 == 0 and out2["ok"] is True and out2["applied"] == 1
    assert SectorMasterStore(db).alias(first_target)["state"] == "rejected"


def test_cli_qa(capsys, monkeypatch):
    db = _make_db()
    from backend.services.theme.sector_master.builder import build_snapshot
    assert build_snapshot(db, _DATE)["ok"] is True
    code, out = _run(["qa", "--date", _DATE], db, monkeypatch, capsys)
    assert code == 0 and out["ok"] is True
    assert set(out["gates"]) == {"resolution", "alias_conflict", "size",
                                 "cross_source", "node_choice", "freshness",
                                 "reproducible"}


def test_cli_publish_exit_codes(capsys, monkeypatch):
    db = _make_db(with_extra_board=False)
    _run(["import-confirmed"], db, monkeypatch, capsys)
    from backend.services.theme.sector_master.builder import build_snapshot
    assert build_snapshot(db, _DATE)["ok"] is True
    code, out = _run(["publish", "--date", _DATE], db, monkeypatch, capsys)
    assert code == 0 and out["ok"] is True and out["version"] == "v1"
    broken = _make_db(with_extra_board=False)
    _run(["import-confirmed"], broken, monkeypatch, capsys)
    assert build_snapshot(broken, _DATE)["ok"] is True
    store = SectorMasterStore(broken)
    store.upsert_entity({"_id": "sm-0099", "name": "落选引用", "type": "industry",
                         "status": "active",
                         "membership": {"policy": "tree_node", "nodeCodes": ["0075"]}})
    code2, out2 = _run(["publish", "--date", _DATE], broken, monkeypatch, capsys)
    assert code2 == 1 and out2["ok"] is False


def test_cli_build_dry_run_and_force(capsys, monkeypatch):
    db = _make_db()
    code, out = _run(["build", "--date", _DATE, "--dry-run"], db, monkeypatch, capsys)
    assert code == 0 and out["ok"] is True and out["written"] is False
    assert db[COLLECTION_SNAPSHOT].docs == []
    code2, out2 = _run(["build", "--date", _DATE, "--force"], db, monkeypatch, capsys)
    assert code2 == 0 and out2["written"] is True
    assert db[COLLECTION_SNAPSHOT].docs


def test_cli_backfill(capsys, monkeypatch):
    db = _make_db()
    code, out = _run(["backfill", "--from", "2026-12-16", "--to", "2026-12-17"],
                     db, monkeypatch, capsys)
    assert code == 0 and out["ok"] is True
    assert out["axis"] == ["2026-12-16", "2026-12-17"]
    assert out["built"] == ["2026-12-16", "2026-12-17"]
    snap = SectorMasterStore(db).snapshot("2026-12-16")
    assert snap["builtBy"] == "backfill" and snap["basis"]["staticBasis"] is True
    code2, out2 = _run(["backfill", "--from", "2026-12-16", "--to", "2026-12-17"],
                       db, monkeypatch, capsys)
    assert code2 == 0 and out2["built"] == [] and out2["skipped"] == \
        ["2026-12-16", "2026-12-17"]
    code3, out3 = _run(["backfill", "--from", "2026-12-16", "--to", "2026-12-17",
                        "--force"], db, monkeypatch, capsys)
    assert code3 == 0 and out3["built"] == ["2026-12-16", "2026-12-17"]


def test_cli_show(capsys, monkeypatch):
    db = _make_db(with_extra_board=False)
    _run(["import-confirmed"], db, monkeypatch, capsys)
    from backend.services.theme.sector_master.builder import build_snapshot
    assert build_snapshot(db, _DATE)["ok"] is True
    code, out = _run(["show", "机器人", "--date", _DATE], db, monkeypatch, capsys)
    assert code == 0 and out["ok"] is True
    assert out["entity"]["name"] == "机器人"
    assert out["members"]["n"] == 5 and len(out["members"]["codes"]) <= 30
    assert out["treeNodes"] and out["treeNodes"][0]["code"] == "0090"
    assert out["aliases"]
    assert out["crossSource"]["diffRatio"] == 0.8    # 同名树/KPL 读数（tree5 vs kpl1）
    code2, out2 = _run(["show", "不存在的板块"], db, monkeypatch, capsys)
    assert code2 == 1 and out2["ok"] is False


def test_cli_output_is_utf8_json(capsys, monkeypatch):
    db = _make_db()
    monkeypatch.setattr("backend.operations.sector_master._get_db", lambda: db)
    code = cli.main(["show", "不存在的板块"])
    text = capsys.readouterr().out
    out = json.loads(text)
    assert out["ok"] is False and code == 1
    assert "未找到实体或别名" in text   # ensure_ascii=False：中文按原文输出


# ══════════ observe（切换观察期，只读） ══════════

def test_cli_observe_not_detected_exit_nonzero(capsys, monkeypatch):
    """收盘节点档全为旧基准且未给 --since → ok=False 非零退出（不落产物）。"""
    db = _make_db()
    code, out = _run(["observe"], db, monkeypatch, capsys)
    assert code == 1 and out["ok"] is False
    assert "未侦测到切换" in out["reason"]
    assert out["savedTo"] is None


def test_cli_observe_ok_with_json_backup(tmp_path, capsys, monkeypatch):
    """侦测到起点 → 逐日披露；--json 落 data/backups/sector_master/（测试内改指向 tmp）。"""
    from backend.operations import sector_master_observe as observe_mod
    db = _make_db()
    db._cols[sources.COLLECTION_SECTOR_NODES].docs.append({
        "_id": f"{_AXIS[0]}:SECTOR_NODES", "tradingDate": _AXIS[0],
        "membershipBasis": "sector_master", "masterVersion": "v1",
        "rows": [{"board": "存储芯片", "count": 1}], "aggExtraRows": []})
    monkeypatch.setattr(observe_mod, "_BACKUP_DIR", tmp_path)
    code, out = _run(["observe", "--days", "2", "--json"], db, monkeypatch, capsys)
    assert code == 0 and out["ok"] is True
    assert out["switchStart"] == _AXIS[0]
    assert out["observedDays"] == 2
    assert out["daysRows"] and out["daysRows"][0]["date"] == _AXIS[0]
    assert out["savedTo"] and Path(out["savedTo"]).exists()
