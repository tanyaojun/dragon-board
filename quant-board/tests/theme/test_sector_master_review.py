# -*- coding: utf-8 -*-
"""sector_master review（评审表渲染与裁决导入）单元测试（全 fake，零真库零网络）。"""
from __future__ import annotations

import json

import pytest

from backend.services.theme.sector_master import documents
from backend.services.theme.sector_master import review
from backend.services.theme.sector_master import sources
from backend.services.theme.sector_master.store import (
    COLLECTION_ALIAS,
    COLLECTION_AUDIT,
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


class BoomCol:
    """find 即抛异常的集合（来源读失败场景）。"""

    def find(self, q=None, proj=None):
        raise RuntimeError("db down")


def _entity(db, name):
    from backend.analysis.theme import sector_master_rules as rules
    store = SectorMasterStore(db)
    matches = [e for e in store.entities()
               if rules.normalize_name(e.get("name")) == name]
    return matches[0] if matches else None


def _alias(db, name):
    return SectorMasterStore(db).alias(name)


def _make_db() -> FakeDB:
    db = FakeDB({
        sources.COLLECTION_TREE: FakeCol([
            {"_id": "0057", "name": "存储芯片", "batchDate": "2026-12-16",
             "stockN": 2, "stocks": [{"code": "sh600001"}, {"code": "sz000002"}]},
            {"_id": "0075", "name": "存储芯片", "batchDate": "2026-10-25",
             "stockN": 1, "stocks": [{"code": "sz600003"}]},
            {"_id": "0090", "name": "机器人", "batchDate": "2026-12-16",
             "stocks": [{"code": "sh600100"}]},
            {"_id": "0100", "name": "家电", "batchDate": "2026-12-16",
             "stocks": [{"code": "sh600009"}]},
        ]),
        sources.COLLECTION_THEMES: FakeCol([
            {"id": "403", "name": "机器人"},
            {"id": "404", "name": "存储芯片"},
        ]),
        sources.COLLECTION_THEME_MAPPINGS: FakeCol([
            {"themeId": "403", "stockCode": "sh600100",
             "updatedAt": "2026-12-16T08:30:00"},
            {"themeId": "403", "stockCode": "000111",
             "updatedAt": "2026-12-16T08:30:00"},
            {"themeId": "404", "stockCode": "sz600003",
             "updatedAt": "2026-12-16T08:30:00"},
        ]),
    })
    store = SectorMasterStore(db)
    documents.new_entity(store, name="存储芯片", type="industry", policy="tree_node",
                         node_codes=["0057"], dropped_node_codes=["0075"])       # sm-0001
    documents.new_entity(store, name="机器人", type="concept", policy="kpl_theme",
                         theme_ids=["403"])                                       # sm-0002
    conflict = documents.new_entity(store, name="冲突桶", type="coarse",
                                    status="pending", policy="children_union")    # sm-0003
    conflict = dict(conflict)
    conflict["conflictProposal"] = {
        "kind": "conflict", "action": "union", "suggestion": "取并集",
        "evidence": {"rootRowsCodes": ["0057"], "mappingRowsCodes": ["0075"]}}
    store.upsert_entity(conflict)
    pending = documents.new_entity(store, name="待定桶", type="coarse", status="pending",
                                   policy="children_union")                       # sm-0004
    pending = dict(pending)
    pending["membershipProposal"] = {
        "kind": "membership", "suggestion": "挂载子节点 机器人 + 家电",
        "options": ["挂载子节点"], "evidence": {"voteNodes": ["机器人", "家电"]}}
    store.upsert_entity(pending)
    documents.new_entity(store, name="大消费", type="coarse", status="pending",
                         policy="children_union")                                 # sm-0005
    tag_bucket = documents.new_entity(store, name="标签桶", type="coarse",
                                      status="pending", policy="children_union")  # sm-0006
    tag_bucket = dict(tag_bucket)
    tag_bucket["membershipProposal"] = {
        "kind": "membership", "suggestion": "成员取标签共现", "options": ["成员取标签共现"],
        "evidence": {"tagDays": 3}}
    store.upsert_entity(tag_bucket)
    jiadian = documents.new_entity(store, name="家电", type="industry",
                                   policy="tree_node", node_codes=["0100"])       # sm-0007
    other_bucket = documents.new_entity(store, name="其他桶", type="coarse",
                                        policy="children_union",
                                        node_codes=["0100"])                      # sm-0008
    jiadian = dict(jiadian)
    jiadian["parents"] = [str(other_bucket["_id"])]
    jiadian["pendingParents"] = [{"rootName": "大消费", "suggestion": "挂到粗桶 大消费",
                                  "evidence": {"top1Ratio": 0.6}}]
    store.upsert_entity(jiadian)
    small = documents.new_entity(store, name="小盘", type="concept", policy="kpl_theme",
                                 theme_ids=["404"])                               # sm-0009
    db[COLLECTION_SNAPSHOT] = FakeCol([
        {"_id": "2026-12-17", "version": "draft", "builtBy": "manual",
         "sectors": {str(small["_id"]): {"codes": ["600001", "600002"], "n": 2,
                                         "policy": "kpl_theme",
                                         "confidence": "strong", "basisDate": None}}},
    ])
    storage_alias = documents.new_alias(
        store, name="存储芯片", sector_id=str(_entity(db, "存储芯片")["_id"]),
        state="active", source_systems=["tree"])
    storage_alias = dict(storage_alias)
    storage_alias["evidence"] = {"crossSource": {"treeN": 2, "kplN": 1,
                                                 "diffRatio": 0.5}}
    store.upsert_alias(storage_alias)
    documents.new_alias(store, name="机器人",
                        sector_id=str(_entity(db, "机器人")["_id"]),
                        state="active", source_systems=["tree", "kpl_theme"])
    documents.new_alias(store, name="同义名", sector_id="", state="pending",
                        match_type="contains", confidence="low",
                        proposal={"kind": "synonym", "target": "机器人",
                                  "suggestion": "并入 机器人", "options": ["并入 机器人"],
                                  "evidence": {"table": "sector"}})
    documents.new_alias(store, name="新名", sector_id="", state="pending",
                        confidence="low",
                        proposal={"kind": "new_entity", "suggestion": "新建题材概念型或忽略",
                                  "options": ["新建"], "evidence": {"systems": ["close_node"]}})
    documents.new_alias(store, name="复合名", sector_id="", state="pending",
                        confidence="low",
                        proposal={"kind": "composite",
                                  "suggestion": "忽略（复合名，拆为 并购重组、汽车类）",
                                  "options": ["忽略"], "evidence": {"raw": "并购|重组"}})
    documents.new_alias(store, name="风格桶", sector_id="", state="pending",
                        confidence="low",
                        proposal={"kind": "bucket", "entityType": "style",
                                  "suggestion": "事件/风格桶，不参与板块效应逻辑",
                                  "options": ["同意建桶"], "evidence": {"crossCut": True}})
    documents.new_alias(store, name="改指名", sector_id="", state="pending",
                        confidence="low",
                        proposal={"kind": "synonym", "target": "不存在实体",
                                  "suggestion": "并入 不存在实体", "options": [],
                                  "evidence": {}})
    documents.new_alias(store, name="家电", sector_id=str(_entity(db, "家电")["_id"]),
                        state="active")
    return db


def _sheet_file(db, tmp_path, kind, verdicts):
    rows = review.sheet_rows(db, kind)
    lines = ["| 编号 | 对象 | 证据 | 建议 | 裁决 |", "| --- | --- | --- | --- | --- |"]
    for r in rows:
        cells = [str(x).replace("|", "\\|").replace("\n", " ")
                 for x in (r["id"], r["target"], r["evidence"], r["suggestion"])]
        cells.append(str(verdicts.get(r["id"], "")))
        lines.append("| " + " | ".join(cells) + " |")
    path = tmp_path / f"{kind}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _row_id(db, kind, target=None, *, role=None, entity_id=None):
    """按对象/角色查评审表行编号：编号随排序变化，测试不写死位置。"""
    for r in review.sheet_rows(db, kind):
        if target is not None and r["target"] != target:
            continue
        if role is not None and r["ref"].get("role") != role:
            continue
        if entity_id is not None and str(r["ref"].get("id")) != entity_id:
            continue
        return r["id"]
    raise AssertionError(f"未找到评审表行: {kind} {target} {role} {entity_id}")


def _seed_tags(db, groups, day="2026-12-16"):
    """涨停打标分组 final 档（标签共现成员样本的原料）：{组名: [code…]}。"""
    db[sources.COLLECTION_ACTION] = FakeCol([
        {"_id": f"{day}:final", "tradingDate": day, "updateKind": "final",
         "fields": [{"name": name, "stocks": [{"code": code} for code in codes]}
                    for name, codes in groups.items()]}])


@pytest.fixture(autouse=True)
def _patch_loads(monkeypatch):
    monkeypatch.setattr("backend.services.jev.jiuyan_board.board_index",
                        lambda db, **kw: ({}, {}))
    yield


# ── sheet_rows：四张表内容与编号稳定 ──

def test_sheet_rows_synonyms_and_buckets():
    db = _make_db()
    rows = review.sheet_rows(db, "synonyms")
    # 夹具里名字都不进解析率（权重 0）：同在第二节，节内按提案类型再按对象名
    assert [(r["section"], r["ref"]["role"], r["target"]) for r in rows] == [
        (2, "composite", "复合名"), (2, "new_entity", "新名"),
        (2, "synonym", "同义名"), (2, "synonym", "改指名")]
    assert rows[0]["id"] == "synonyms-001"
    synonym = next(r for r in rows if r["target"] == "同义名")
    assert synonym["ref"] == {"id": "同义名", "kind": "alias", "role": "synonym",
                              "weight": 0, "sectionWeight": 0}
    assert synonym["suggestion"] == "并入 机器人" and "table=sector" in synonym["evidence"]
    fresh = next(r for r in rows if r["target"] == "新名")
    assert fresh["suggestion"] == "无标签共现成员，不能新建：改为 <实体名> 或忽略"
    buckets = review.sheet_rows(db, "buckets")
    assert [r["target"] for r in buckets] == ["风格桶"]
    assert buckets[0]["ref"]["role"] == "bucket"


def test_sheet_rows_conflicts_and_duplicate_readonly():
    db = _make_db()
    rows = review.sheet_rows(db, "conflicts")
    assert [r["id"] for r in rows] == ["conflicts-001", "conflicts-002",
                                       "conflicts-003"]
    by_ref = {(r["ref"]["id"], r["ref"]["role"]): r for r in rows}
    assert ("sm-0003", "conflict") in by_ref
    dup = by_ref[("sm-0001", "duplicate")]
    assert "0057" in dup["evidence"] and "0075" in dup["evidence"]
    cross = by_ref[("sm-0001", "cross_source")]
    assert "diffRatio=0.5" in cross["evidence"]
    assert "改为KPL成分" in cross["suggestion"]


def test_sheet_rows_hierarchy_and_size():
    db = _make_db()
    rows = review.sheet_rows(db, "hierarchy")
    by_role = {}
    for r in rows:
        by_role.setdefault(r["ref"]["role"], []).append(r)
    assert [r["ref"]["id"] for r in by_role["membership"]] == ["sm-0004", "sm-0006"]
    pp = by_role["pending_parent"][0]
    assert pp["ref"]["id"] == "sm-0007" and pp["ref"]["rootName"] == "大消费"
    assert pp["target"] == "家电 → 大消费"
    size = by_role["size"][0]
    assert size["ref"]["id"] == "sm-0009" and "n=2" in size["evidence"]


def test_sheet_rows_ids_stable_across_calls():
    db = _make_db()
    for kind in review.SHEET_KINDS:
        assert review.sheet_rows(db, kind) == review.sheet_rows(db, kind)


# ── render_sheet：文件格式 ──

def test_render_sheet_writes_markdown(tmp_path):
    db = _make_db()
    out = review.render_sheet(db, "conflicts", out_dir=str(tmp_path))
    assert out["ok"] is True and out["rows"] == 3
    text = (tmp_path / "conflicts.md").read_text(encoding="utf-8")
    assert text.startswith("# 板块主数据评审表：conflicts")
    assert "裁决列可填：同意 / 否决 / 改为 <实体名或实体ID> / 退役；留空表示仍待定" in text
    assert "| 编号 | 对象 | 证据 | 建议 | 裁决 |" in text
    # 分节：必须裁决 → 差异只读备查 → 重名择一只读备查；每节各有一张表头
    assert text.count("| 编号 | 对象 | 证据 | 建议 | 裁决 |") == 3
    assert text.index("## 一、必须裁决的冲突") < text.index("## 二、同名产业树节点")         < text.index("## 三、产业树同名节点择一")
    readonly_line = next(line for line in text.splitlines()
                         if line.startswith("| conflicts-003 "))
    assert readonly_line.endswith("| 只读备查 |")
    non_readonly = next(line for line in text.splitlines()
                        if line.startswith("| conflicts-001 "))
    assert non_readonly.endswith("|  |")
    review.render_sheet(db, "synonyms", out_dir=str(tmp_path))
    syn_text = (tmp_path / "synonyms.md").read_text(encoding="utf-8")
    assert "raw=并购\\|重组" in syn_text        # 证据竖线已转义


def test_render_sheet_default_dir_is_repo_tmp():
    assert review.DEFAULT_SHEET_DIR == review.DEFAULT_SHEET_DIR
    assert str(review.DEFAULT_SHEET_DIR).endswith("tmp\\sector_master") or \
        str(review.DEFAULT_SHEET_DIR).endswith("tmp/sector_master")


# ── import_sheet：裁决执行 ──

def test_import_alias_decisions(tmp_path):
    db = _make_db()
    _seed_tags(db, {"新名": ["sh600001", "sz000002"]})    # 新名有标签共现成员，可新建
    path = _sheet_file(db, tmp_path, "synonyms", {
        _row_id(db, "synonyms", "同义名"): "同意",          # 并入 机器人
        _row_id(db, "synonyms", "复合名"): "同意",          # 复合名 → rejected
        _row_id(db, "synonyms", "改指名"): "改为 存储芯片",
        _row_id(db, "synonyms", "新名"): "同意",            # 新名 → 建实体
    })
    out = review.import_sheet(db, path, operator="user")
    assert out["ok"] is True and out["decisions"] == 4 and out["applied"] == 4
    assert out["blank"] == 0 and out["errors"] == []
    assert _alias(db, "同义名")["state"] == "active"
    assert _alias(db, "同义名")["sectorId"] == "sm-0002"
    assert _alias(db, "复合名")["state"] == "rejected"
    assert _alias(db, "改指名")["sectorId"] == "sm-0001"
    new_ent = _entity(db, "新名")
    assert new_ent["type"] == "concept"
    assert new_ent["membership"]["policy"] == "tag_cooccurrence"
    assert new_ent["membership"]["tagNames"] == ["新名"]
    assert new_ent["membership"]["windowDays"] == 60
    assert _alias(db, "新名")["sectorId"] == str(new_ent["_id"])
    audits = db[COLLECTION_AUDIT].docs
    assert len(audits) == 4
    assert all(a["action"] == "review_decision" and a["operator"] == "user"
               for a in audits)
    assert all(str(a["batch"]).startswith("review-") for a in audits)


def test_import_bucket_decision(tmp_path):
    db = _make_db()
    path = _sheet_file(db, tmp_path, "buckets", {"buckets-001": "同意"})
    out = review.import_sheet(db, path)
    assert out["applied"] == 1
    style = _entity(db, "风格桶")
    assert style["type"] == "style" and style["membership"]["policy"] == "none"
    assert _alias(db, "风格桶")["state"] == "active"
    assert _alias(db, "风格桶")["sectorId"] == str(style["_id"])


def test_import_reject_reject_and_unrecognized(tmp_path):
    db = _make_db()
    path = _sheet_file(db, tmp_path, "synonyms", {
        _row_id(db, "synonyms", "同义名"): "否决",
        _row_id(db, "synonyms", "新名"): "随便写",
    })
    out = review.import_sheet(db, path)
    assert out["ok"] is False
    assert out["applied"] == 1 and len(out["errors"]) == 1
    assert out["errors"][0]["id"] == _row_id(db, "synonyms", "新名")
    assert _alias(db, "同义名")["state"] == "rejected"
    assert _alias(db, "复合名")["state"] == "pending"   # 未生效不改动


def test_import_blank_and_accept_blank(tmp_path):
    db = _make_db()
    path = tmp_path / "synonyms.md"
    path.write_text("| 编号 | 对象 | 证据 | 建议 | 裁决 |\n"
                    "| --- | --- | --- | --- | --- |\n"
                    f"| {_row_id(db, 'synonyms', '同义名')} | 同义名 | e | 并入 机器人 |  |\n",
                    encoding="utf-8")
    out = review.import_sheet(db, path)
    assert out["blank"] == 1 and out["applied"] == 0 and out["decisions"] == 0
    assert _alias(db, "同义名")["state"] == "pending"
    out2 = review.import_sheet(db, path, accept_blank=True)
    assert out2["applied"] == 1 and out2["blank"] == 1
    assert _alias(db, "同义名")["state"] == "active"


def test_import_pending_parent_decisions(tmp_path):
    db = _make_db()
    path = _sheet_file(db, tmp_path, "hierarchy", {
        _row_id(db, "hierarchy", role="pending_parent"): "同意"})
    out = review.import_sheet(db, path, operator="user")
    assert out["applied"] == 1
    jiadian = _entity(db, "家电")
    daxiaofei = _entity(db, "大消费")
    # 原 coarse 父被替换为裁决粗桶
    assert jiadian["parents"] == [str(daxiaofei["_id"])]
    assert jiadian["pendingParents"] == []
    assert daxiaofei["membership"]["nodeCodes"] == ["0100"]
    assert daxiaofei["status"] == "active"      # 有节点即激活


def test_import_pending_parent_reject_tombstones(tmp_path):
    db = _make_db()
    path = _sheet_file(db, tmp_path, "hierarchy", {
        _row_id(db, "hierarchy", role="pending_parent"): "否决"})
    out = review.import_sheet(db, path)
    assert out["applied"] == 1
    jiadian = _entity(db, "家电")
    assert jiadian["pendingParents"] == []
    assert jiadian["rejectedParents"] == ["大消费"]
    assert _entity(db, "大消费")["status"] == "pending"   # 粗桶未被激活


def test_import_membership_decisions(tmp_path):
    db = _make_db()
    _seed_tags(db, {"标签桶": ["sh600001", "sz000002", "sh600003", "sh600004",
                              "sh600005"]})
    path = _sheet_file(db, tmp_path, "hierarchy", {
        _row_id(db, "hierarchy", role="membership", entity_id="sm-0004"): "同意",
        _row_id(db, "hierarchy", role="membership", entity_id="sm-0006"): "同意",
        _row_id(db, "hierarchy", role="size"): "同意",      # 小盘规模越界：置 reviewed
    })
    out = review.import_sheet(db, path, operator="user")
    assert out["applied"] == 3
    pending = _entity(db, "待定桶")
    assert pending["status"] == "active"
    assert pending["membership"]["policy"] == "children_union"
    assert pending["membership"]["nodeCodes"] == ["0090", "0100"]
    assert pending["membershipProposal"] is None
    tag_bucket = _entity(db, "标签桶")
    assert tag_bucket["status"] == "active"
    assert tag_bucket["membership"]["policy"] == "tag_cooccurrence"
    assert tag_bucket["membership"]["tagNames"] == ["标签桶"]
    small = _entity(db, "小盘")
    assert small["membership"]["reviewed"] is True


def test_import_membership_reject_tombstone(tmp_path):
    db = _make_db()
    path = _sheet_file(db, tmp_path, "hierarchy", {
        _row_id(db, "hierarchy", role="membership", entity_id="sm-0004"): "否决"})
    out = review.import_sheet(db, path)
    assert out["applied"] == 1
    pending = _entity(db, "待定桶")
    assert pending["membershipProposal"] is None
    assert pending["membershipRejected"] is True
    assert pending["status"] == "pending"


def test_import_membership_unparsable_suggestion(tmp_path):
    db = _make_db()
    store = SectorMasterStore(db)
    pending = dict(_entity(db, "待定桶"))
    pending["membershipProposal"]["suggestion"] = "不知道怎么办"
    store.upsert_entity(pending)
    path = _sheet_file(db, tmp_path, "hierarchy", {
        _row_id(db, "hierarchy", role="membership", entity_id="sm-0004"): "同意"})
    out = review.import_sheet(db, path)
    assert out["ok"] is False and len(out["errors"]) == 1
    assert _entity(db, "待定桶")["status"] == "pending"


def test_import_conflict_and_duplicate_rows(tmp_path):
    db = _make_db()
    path = _sheet_file(db, tmp_path, "conflicts", {
        _row_id(db, "conflicts", role="duplicate"): "只读备查",   # 重名节点只读行：无操作
        _row_id(db, "conflicts", role="conflict"): "同意",        # 冲突桶取并集
    })
    out = review.import_sheet(db, path)
    assert out["ok"] is True and out["applied"] == 1
    assert out["decisions"] == 1      # 只读备查标记不计入裁决数
    conflict = _entity(db, "冲突桶")
    assert conflict["status"] == "active"
    assert conflict["membership"]["nodeCodes"] == ["0057", "0075"]
    assert conflict["membership"]["reviewed"] is True
    assert conflict["conflictProposal"] is None
    dup = _entity(db, "存储芯片")
    assert dup["membership"]["nodeCodes"] == ["0057"]   # 只读行不改动


def test_import_duplicate_row_rejects_adjudication(tmp_path):
    db = _make_db()
    path = _sheet_file(db, tmp_path, "conflicts", {
        _row_id(db, "conflicts", role="duplicate"): "只取0057"})
    out = review.import_sheet(db, path)
    assert out["ok"] is False and len(out["errors"]) == 1
    assert _entity(db, "存储芯片")["membership"]["nodeCodes"] == ["0057"]


def test_import_cross_source_kpl_override(tmp_path):
    db = _make_db()
    path = _sheet_file(db, tmp_path, "conflicts", {
        _row_id(db, "conflicts", role="cross_source"): "改为KPL成分",
        _row_id(db, "conflicts", role="duplicate"): "改为KPL成分",   # 只读重名行不支持
    })
    out = review.import_sheet(db, path)
    assert out["ok"] is False and len(out["errors"]) == 1
    storage = _entity(db, "存储芯片")
    assert storage["membership"]["policy"] == "kpl_theme"
    assert storage["membership"]["themeIds"] == ["404"]
    assert storage["type"] == "industry"       # 类型不随成员定源改写


def test_import_cross_source_agree_is_noop(tmp_path):
    db = _make_db()
    before = dict(_entity(db, "存储芯片"))
    path = _sheet_file(db, tmp_path, "conflicts", {
        _row_id(db, "conflicts", role="cross_source"): "同意"})
    out = review.import_sheet(db, path)
    assert out["applied"] == 1
    after = _entity(db, "存储芯片")
    assert after["membership"]["policy"] == before["membership"]["policy"]
    assert after["membership"]["nodeCodes"] == before["membership"]["nodeCodes"]


def test_import_unknown_id_and_size_reject(tmp_path):
    db = _make_db()
    path = tmp_path / "hierarchy.md"
    path.write_text("| 编号 | 对象 | 证据 | 建议 | 裁决 |\n"
                    "| --- | --- | --- | --- | --- |\n"
                    "| hierarchy-004 | 小盘 | n=2 | 确认规模 | 否决 |\n"
                    "| hierarchy-099 | 幽灵 | e | s | 同意 |\n", encoding="utf-8")
    out = review.import_sheet(db, path)
    assert out["ok"] is False and len(out["errors"]) == 1
    assert out["errors"][0]["id"] == "hierarchy-099"
    assert _entity(db, "小盘")["membership"].get("reviewed") is not True


def test_import_resets_resolver_cache(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "backend.services.theme.sector_master.resolver.reset_sector_master_cache",
        lambda: calls.append(1))
    db = _make_db()
    path = _sheet_file(db, tmp_path, "synonyms", {"synonyms-001": "同意"})
    review.import_sheet(db, path)
    assert calls == [1]


def test_import_bad_kind_row_and_blank_lines(tmp_path):
    db = _make_db()
    path = tmp_path / "synonyms.md"
    path.write_text("# 评审表\n\n说明行\n\n"
                    "| 编号 | 对象 | 证据 | 建议 | 裁决 |\n"
                    "| --- | --- | --- | --- | --- |\n"
                    f"| {_row_id(db, 'synonyms', '同义名')} | 同义名 | e | s | 同意 |\n"
                    "| --- | --- | --- | --- | --- |\n"
                    "| nonsense | x | y | z | 同意 |\n", encoding="utf-8")
    out = review.import_sheet(db, path)
    assert out["applied"] == 1 and len(out["errors"]) == 1
    assert out["errors"][0]["id"] == "nonsense"
    assert _alias(db, "同义名")["state"] == "active"


def test_import_reports_missing_alias(tmp_path):
    db = _make_db()
    store = SectorMasterStore(db)
    store.upsert_alias({"_id": "幽灵行", "state": "pending", "sectorId": "",
                        "proposal": {"kind": "synonym", "target": "机器人"}})
    rows = json.loads(json.dumps(review.sheet_rows(db, "synonyms")))
    assert any(r["ref"]["id"] == "幽灵行" for r in rows)



def test_sheet_rows_buckets_list_imported_event_and_style_entities_readonly(tmp_path):
    db = _make_db()
    SectorMasterStore(db).upsert_entity(
        {"_id": "sm-0031", "name": "ST", "type": "style", "status": "active",
         "membership": {"policy": "none"}, "sourceNames": {"actionGroup": ["ST", "ST板块"]}})
    rows = review.sheet_rows(db, "buckets")
    readonly = [r for r in rows if r["ref"]["role"] == "readonly"]
    assert readonly and readonly[0]["target"] == "ST" and "ST板块" in readonly[0]["evidence"]
    assert "不参与板块效应逻辑" in readonly[0]["suggestion"]
    path = _sheet_file(db, tmp_path, "buckets", {readonly[0]["id"]: "同意"})
    out = review.import_sheet(db, path)
    assert out["ok"] is False and "只读备查" in out["errors"][0]["error"]


def _set_stale(db, *codes):
    db[COLLECTION_SNAPSHOT].docs[0]["qa"] = {
        "staleTreeNodes": [{"code": c, "batchDate": "2026-10-25", "ageDays": 12}
                           for c in codes]}


def _stale_rows(db):
    return [r for r in review.sheet_rows(db, "hierarchy")
            if r["ref"]["role"] == "stale_node"]


def test_stale_node_rows_cover_every_referencing_entity():
    db = _make_db()
    assert _stale_rows(db) == []
    _set_stale(db, "0100")
    rows = _stale_rows(db)
    # 家电（industry）与其他桶（coarse）都引用节点 0100，逐实体各一行
    assert sorted((r["ref"]["id"], r["ref"]["nodeCode"]) for r in rows) == [
        ("sm-0007", "0100"), ("sm-0008", "0100")]
    assert "ageDays=12" in rows[0]["evidence"] and "batchDate=2026-10-25" in rows[0]["evidence"]
    assert "2026-12-17" in rows[0]["evidence"]


def test_stale_node_agree_then_membership_source_or_retire(tmp_path):
    db = _make_db()
    _set_stale(db, "0057")
    row = _stale_rows(db)[0]
    assert (row["ref"]["id"], row["ref"]["nodeCode"]) == ("sm-0001", "0057")
    assert "改为KPL成分" in row["suggestion"]          # 夹具里有同名 KPL 题材 404
    out = review.import_sheet(db, _sheet_file(db, tmp_path, "hierarchy", {row["id"]: "同意"}))
    assert out["ok"] is True and out["applied"] == 1
    store = SectorMasterStore(db)
    ent = store.entity("sm-0001")
    assert ent["membership"]["nodeCodes"] == [] and ent["membership"]["policy"] == "none"
    assert ent["status"] == "pending"                  # 无成员来源：不出空成员实体
    assert ent["membershipProposal"]["suggestion"].startswith("成员取标签共现")
    assert ent["membershipProposal"]["evidence"] == {"removedNodes": ["0057"]}
    assert _stale_rows(db) == []
    # 后续成员定源行：退役 → 实体退役、别名转已裁决忽略、名字不再可解析
    from backend.services.theme.sector_master import resolver
    follow = [r for r in review.sheet_rows(db, "hierarchy")
              if r["ref"]["role"] == "membership" and r["ref"]["id"] == "sm-0001"]
    assert len(follow) == 1
    out = review.import_sheet(db, _sheet_file(db, tmp_path, "hierarchy",
                                              {follow[0]["id"]: "退役"}))
    assert out["ok"] is True and out["applied"] == 1
    assert store.entity("sm-0001")["status"] == "retired"
    assert store.alias("存储芯片")["state"] == "rejected"
    assert resolver.resolve_sector("存储芯片", db) is None
    assert _stale_rows(db) == []


def test_stale_node_agree_then_tag_cooccurrence_members(tmp_path):
    db = _make_db()
    _set_stale(db, "0057")
    assert review.import_sheet(db, _sheet_file(db, tmp_path, "hierarchy",
                                               {_stale_rows(db)[0]["id"]: "同意"}))["ok"]
    follow = [r for r in review.sheet_rows(db, "hierarchy")
              if r["ref"]["role"] == "membership" and r["ref"]["id"] == "sm-0001"]
    out = review.import_sheet(db, _sheet_file(db, tmp_path, "hierarchy",
                                              {follow[0]["id"]: "同意"}))
    # 没有标签共现成员时不落空实体：拒绝并提示退役
    assert out["ok"] is False and "没有成员" in out["errors"][0]["error"]
    _seed_tags(db, {"存储芯片": ["sh600001", "sz000002"]})
    out = review.import_sheet(db, _sheet_file(db, tmp_path, "hierarchy",
                                              {follow[0]["id"]: "同意"}))
    assert out["ok"] is True
    ent = SectorMasterStore(db).entity("sm-0001")
    assert ent["status"] == "active" and ent["membership"]["policy"] == "tag_cooccurrence"
    assert ent["membership"]["tagNames"] == ["存储芯片"]


def test_stale_node_reject_keeps_node_and_records(tmp_path):
    db = _make_db()
    _set_stale(db, "0100")
    row = next(r for r in _stale_rows(db) if r["ref"]["id"] == "sm-0007")
    out = review.import_sheet(db, _sheet_file(db, tmp_path, "hierarchy", {row["id"]: "否决"}))
    assert out["ok"] is True and out["applied"] == 1
    ent = SectorMasterStore(db).entity("sm-0007")
    assert ent["membership"]["nodeCodes"] == ["0100"] and ent["status"] == "active"
    assert ent["rejectedStaleNodes"] == ["0100"]
    kept = next(r for r in _stale_rows(db) if r["ref"]["id"] == "sm-0007")
    assert kept["suggestion"].startswith("已否决移除")
    # 家电无同名 KPL 题材：行内不提供改为KPL成分，强行填写则拒绝且不落库
    assert "改为KPL成分" not in kept["suggestion"]
    out = review.import_sheet(db, _sheet_file(db, tmp_path, "hierarchy",
                                              {kept["id"]: "改为KPL成分"}))
    assert out["ok"] is False and "无同名 KPL 题材" in out["errors"][0]["error"]
    assert SectorMasterStore(db).entity("sm-0007")["membership"]["nodeCodes"] == ["0100"]


def test_stale_node_switch_to_kpl_members(tmp_path):
    db = _make_db()
    _set_stale(db, "0057")
    row = _stale_rows(db)[0]
    out = review.import_sheet(db, _sheet_file(db, tmp_path, "hierarchy",
                                              {row["id"]: "改为KPL成分"}))
    assert out["ok"] is True and out["applied"] == 1
    ent = SectorMasterStore(db).entity("sm-0001")
    assert ent["membership"]["policy"] == "kpl_theme"
    assert ent["membership"]["themeIds"] == ["404"]
    assert ent["membership"]["nodeCodes"] == [] and ent["status"] == "active"


def test_stale_node_retire_directly(tmp_path):
    db = _make_db()
    _set_stale(db, "0057")
    row = _stale_rows(db)[0]
    out = review.import_sheet(db, _sheet_file(db, tmp_path, "hierarchy", {row["id"]: "退役"}))
    assert out["ok"] is True and out["applied"] == 1
    store = SectorMasterStore(db)
    assert store.entity("sm-0001")["status"] == "retired"
    assert store.alias("存储芯片")["state"] == "rejected"
    assert _stale_rows(db) == []


def test_import_new_entity_refused_without_label_members(tmp_path):
    db = _make_db()
    row_id = _row_id(db, "synonyms", "新名")
    out = review.import_sheet(db, _sheet_file(db, tmp_path, "synonyms", {row_id: "同意"}))
    assert out["ok"] is False and "不能新建" in out["errors"][0]["error"]
    assert _alias(db, "新名")["state"] == "pending"
    assert _entity(db, "新名") is None


def test_import_rejects_row_whose_target_changed(tmp_path):
    db = _make_db()
    row_id = _row_id(db, "synonyms", "同义名")
    path = tmp_path / "synonyms.md"
    path.write_text("| 编号 | 对象 | 证据 | 建议 | 裁决 |\n| --- | --- | --- | --- | --- |\n"
                    f"| {row_id} | 别的名字 | e | s | 同意 |\n", encoding="utf-8")
    out = review.import_sheet(db, path)
    assert out["ok"] is False and out["applied"] == 0
    assert "评审表过期" in out["errors"][0]["error"]
    assert _alias(db, "同义名")["state"] == "pending"


def test_import_reports_malformed_and_duplicate_rows(tmp_path):
    """畸形行（列数不足）与重复编号行不参与裁决，行数以 notes 上报；重复行以
    最后一行为准。"""
    db = _make_db()
    row_id = _row_id(db, "synonyms", "同义名")
    path = tmp_path / "synonyms.md"
    path.write_text(
        "| 编号 | 对象 | 证据 | 建议 | 裁决 |\n| --- | --- | --- | --- | --- |\n"
        f"| {row_id} | 同义名 | e | s | 同意 |\n"
        "| 孤行 |\n"
        f"| {row_id} | 同义名 | e | s | 否决 |\n", encoding="utf-8")
    out = review.import_sheet(db, path)
    assert out["ok"] is True and out["applied"] == 1 and out["errors"] == []
    assert any("1 行列数不足" in n for n in out["notes"])
    assert any("1 个重复编号" in n for n in out["notes"])
    assert _alias(db, "同义名")["state"] == "rejected"   # 重复编号以后一行为准


def test_sheet_evidence_shows_source_read_failures():
    """证据来源集合读失败在评审行证据可见，不伪装成「0 日 0 只」。"""
    db = _make_db()
    db[sources.COLLECTION_BIDDING_RAW] = BoomCol()
    rows = review.sheet_rows(db, "synonyms")
    assert rows
    assert all("来源读失败=kpl_morning_bidding_raw(RuntimeError)" in r["evidence"]
               for r in rows)


def test_new_entity_refusal_distinguishes_unreadable_sample(tmp_path):
    """新建防呆：样本来源读失败时拒绝理由为「样本不可考」，与「没有成员」区分。"""
    db = _make_db()
    row_id = _row_id(db, "synonyms", "新名")
    out = review.import_sheet(db, _sheet_file(db, tmp_path, "synonyms", {row_id: "同意"}))
    assert "没有成员" in out["errors"][0]["error"]
    db2 = _make_db()
    db2[sources.COLLECTION_ACTION] = BoomCol()
    row_id2 = _row_id(db2, "synonyms", "新名")
    out2 = review.import_sheet(db2, _sheet_file(db2, tmp_path, "synonyms",
                                                {row_id2: "同意"}))
    assert "样本不可考" in out2["errors"][0]["error"]
    assert _alias(db2, "新名")["state"] == "pending"


def test_membership_refusal_distinguishes_unreadable_sample(tmp_path):
    """标签共现定源防呆：样本来源读失败时拒绝理由为「样本不可考」。"""
    db = _make_db()
    row_id = _row_id(db, "hierarchy", role="membership", entity_id="sm-0006")
    out = review.import_sheet(db, _sheet_file(db, tmp_path, "hierarchy", {row_id: "同意"}))
    assert "没有成员" in out["errors"][0]["error"]
    db2 = _make_db()
    db2[sources.COLLECTION_ACTION] = BoomCol()
    row_id2 = _row_id(db2, "hierarchy", role="membership", entity_id="sm-0006")
    out2 = review.import_sheet(db2, _sheet_file(db2, tmp_path, "hierarchy",
                                                {row_id2: "同意"}))
    assert "样本不可考" in out2["errors"][0]["error"]


def test_conflicts_cross_source_diff_listed_for_small_ratio():
    """跨来源差异读数全量列出：小差异同样进只读备查（未决项才进门）。"""
    db = _make_db()
    store = SectorMasterStore(db)
    alias = dict(store.alias("机器人"))
    alias["evidence"] = {"crossSource": {"treeN": 10, "kplN": 9, "diffRatio": 0.1}}
    store.upsert_alias(alias)
    rows = review.sheet_rows(db, "conflicts")
    row = next(r for r in rows if r["ref"]["role"] == "cross_source"
               and r["ref"]["id"] == str(_entity(db, "机器人")["_id"]))
    assert "diffRatio=0.1" in row["evidence"]


def test_synonyms_sheet_sections_by_resolution_weight(tmp_path):
    db = _make_db()
    # 「新名」在收盘节点档出现 2 日 → 进解析率（第一节）；其余名字权重 0（第二节）
    db[sources.COLLECTION_SECTOR_NODES] = FakeCol([
        {"_id": "2026-12-16:SECTOR_NODES", "tradingDate": "2026-12-16",
         "rows": [{"board": "新名"}], "aggExtraRows": []},
        {"_id": "2026-12-17:SECTOR_NODES", "tradingDate": "2026-12-17",
         "rows": [{"board": "新名"}], "aggExtraRows": []},
    ])
    _seed_tags(db, {"新名": ["sh600001", "sz000002", "sh600003", "sh600004", "sh600005"]})
    rows = review.sheet_rows(db, "synonyms")
    assert [(r["section"], r["target"]) for r in rows] == [
        (1, "新名"), (2, "复合名"), (2, "同义名"), (2, "改指名")]
    fresh = rows[0]
    # 权重 = 各体系出现次数之和：收盘节点 2 日 + 打标分组 1 日
    assert fresh["ref"]["weight"] == 3
    assert fresh["ref"]["sectionWeight"] == 3
    assert "出现=收盘节点×2、打标分组×1" in fresh["evidence"]
    assert "标签共现=1日/5只" in fresh["evidence"] and "竞价板块标签=0日/0只" in fresh["evidence"]
    assert fresh["suggestion"] == "新建题材概念型：成员取标签共现（1 日、5 只）"
    # 样本成员落在已建快照的小盘（600001、600002）里：夹具快照只有小盘两个代码入样
    assert "成员落点=" in fresh["evidence"] and "已建实体中无落点" not in fresh["evidence"]
    out = review.render_sheet(db, "synonyms", out_dir=str(tmp_path))
    assert out["rows"] == 4
    text = (tmp_path / "synonyms.md").read_text(encoding="utf-8")
    assert text.index("## 一、进解析率的名字") < text.index("## 二、其余来源出现的名字")


def test_synonyms_sections_use_three_in_resolution_systems_only(tmp_path):
    """分节判据只计 收盘节点/竞价龙头/打标分组 三体系：仅题材龙头出现的名字进第二节，
    节标题与判据一致。"""
    db = _make_db()
    db[sources.COLLECTION_THEME_LEADER_LABELS] = FakeCol([
        {"_id": "s1", "docKind": "sector", "board": "龙头名", "tradingDate": "2026-12-16"},
        {"_id": "s2", "docKind": "sector", "board": "龙头名", "tradingDate": "2026-12-17"},
    ])
    db[sources.COLLECTION_TREE].docs.append(
        {"_id": "9001", "name": "树名", "batchDate": "2026-12-16", "stockN": 1,
         "stocks": [{"code": "sh600999"}]})
    store = SectorMasterStore(db)
    documents.new_alias(store, name="龙头名", sector_id="", state="pending",
                        confidence="low",
                        proposal={"kind": "new_entity", "suggestion": "新建题材概念型或忽略",
                                  "options": ["新建", "忽略"], "evidence": {}})
    documents.new_alias(store, name="树名", sector_id="", state="pending",
                        confidence="low",
                        proposal={"kind": "new_entity", "suggestion": "新建题材概念型或忽略",
                                  "options": ["新建", "忽略"], "evidence": {}})
    rows = review.sheet_rows(db, "synonyms")
    leader = next(r for r in rows if r["target"] == "龙头名")
    tree_row = next(r for r in rows if r["target"] == "树名")
    assert leader["section"] == 2 and tree_row["section"] == 2
    assert leader["ref"]["sectionWeight"] == 0 and leader["ref"]["weight"] == 2
    assert "题材龙头×2" in leader["evidence"]
    assert tree_row["ref"]["sectionWeight"] == 0 and tree_row["ref"]["weight"] == 1
    out = review.render_sheet(db, "synonyms", out_dir=str(tmp_path))
    text = (tmp_path / "synonyms.md").read_text(encoding="utf-8")
    # 本表只有第二节行；第一节标题（收盘节点 / 竞价龙头 / 打标分组）由分节口径测试覆盖
    assert text.index("## 二、其余来源出现的名字") < text.index("| synonyms-001 | 龙头名")


def test_synonyms_sections_auction_and_label_group_in_section_one():
    """竞价龙头与打标分组出现的名字进第一节（拦发布节）。"""
    db = _make_db()
    db[sources.COLLECTION_AUCTION_LABELS] = FakeCol([
        {"_id": "a1", "docKind": "sector", "board": "竞价名", "tradingDate": "2026-12-16"}])
    _seed_tags(db, {"竞价名": ["sh600001"]})
    store = SectorMasterStore(db)
    documents.new_alias(store, name="竞价名", sector_id="", state="pending",
                        confidence="low",
                        proposal={"kind": "new_entity", "suggestion": "s",
                                  "options": ["新建"], "evidence": {}})
    rows = review.sheet_rows(db, "synonyms")
    row = next(r for r in rows if r["target"] == "竞价名")
    assert row["section"] == 1 and row["ref"]["sectionWeight"] == 2
    assert "出现=竞价龙头×1、打标分组×1" in row["evidence"]


def test_vote_based_membership_row_takes_accepted_children_only(tmp_path):
    db = _make_db()
    store = SectorMasterStore(db)
    bucket = dict(_entity(db, "待定桶"))
    bucket["membershipProposal"] = {
        "kind": "membership", "suggestion": "挂载子节点（按逐条裁决结果取并集）",
        "options": ["挂载子节点"], "evidence": {"voteNodes": ["机器人", "家电", "PET铜箔"]}}
    store.upsert_entity(bucket)
    rows = [r for r in review.sheet_rows(db, "hierarchy") if r["ref"]["role"] == "membership"]
    row = next(r for r in rows if r["ref"]["id"] == str(bucket["_id"]))
    assert "已同意归入本粗桶的子节点并集" in row["suggestion"]
    assert "自动投票子节点=3" in row["evidence"] and "名单=机器人、家电、PET铜箔" in row["evidence"]
    # 同意前没有任何已同意的子节点：拒绝并提示
    out = review.import_sheet(db, _sheet_file(db, tmp_path, "hierarchy", {row["id"]: "同意"}))
    assert out["ok"] is False and "尚无已同意归入本粗桶的子节点" in out["errors"][0]["error"]
    assert _entity(db, "待定桶")["status"] == "pending"
    # 家电（节点 0100）已同意归入待定桶（等价于此前裁过的「挂到粗桶」行）：成员只含已同意的子节点
    jiadian = dict(_entity(db, "家电"))
    jiadian["parents"] = [str(bucket["_id"])]
    store.upsert_entity(jiadian)
    row_id = _row_id(db, "hierarchy", role="membership", entity_id=str(bucket["_id"]))
    out = review.import_sheet(db, _sheet_file(db, tmp_path, "hierarchy", {row_id: "同意"}))
    assert out["ok"] is True
    settled = _entity(db, "待定桶")
    assert settled["status"] == "active" and settled.get("membershipProposal") is None
    assert settled["membership"]["nodeCodes"] == ["0100"]     # 不含未同意的 机器人 0090
    sections = [r["section"] for r in review.sheet_rows(db, "hierarchy")]
    assert sections == sorted(sections) and set(sections) == {1, 3, 5}   # 标签桶定源行仍在，待定桶已消


def test_hierarchy_sheet_lists_coarse_union_proposals():
    db = _make_db()
    store = SectorMasterStore(db)
    store.upsert_alias({"_id": "新粗桶", "state": "pending", "sectorId": "",
                        "proposal": {"kind": "hierarchy",
                                     "suggestion": "新建粗桶（并集）：机器人 + 家电",
                                     "options": ["新建粗桶（并集）：机器人 + 家电"],
                                     "targets": ["机器人", "家电"],
                                     "evidence": {"table": "sector",
                                                  "matchType": "multi-union"}}})
    rows = review.sheet_rows(db, "hierarchy")
    row = next(r for r in rows if r["target"] == "新粗桶")
    assert row["section"] == 2 and row["ref"]["role"] == "hierarchy"
    assert "新建粗桶（并集）：机器人 + 家电" in row["suggestion"]
