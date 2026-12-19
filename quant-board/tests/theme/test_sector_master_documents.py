# -*- coding: utf-8 -*-
"""sector_master documents（实体/别名文档构造与并入）单元测试（全 fake，零真库零网络）。"""
from __future__ import annotations

from backend.services.theme.sector_master import documents
from backend.services.theme.sector_master.store import (
    COLLECTION_ALIAS,
    COLLECTION_AUDIT,
    COLLECTION_MASTER,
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


def _store(db=None):
    db = db if db is not None else FakeDB()
    return db, SectorMasterStore(db)


# ── new_entity ──

def test_new_entity_confidence_defaults():
    db, store = _store()
    cases = {"tree_node": "strong", "children_union": "strong",
             "kpl_theme": "strong", "tag_cooccurrence": "weak", "none": "none"}
    for policy, confidence in cases.items():
        doc = documents.new_entity(store, name=f"名{policy}", type="concept",
                                   policy=policy)
        assert doc["membership"]["confidence"] == confidence
    explicit = documents.new_entity(store, name="显式", type="concept",
                                    policy="tree_node", confidence="weak")
    assert explicit["membership"]["confidence"] == "weak"


def test_new_entity_fields_and_dropped_codes():
    db, store = _store()
    doc = documents.new_entity(store, name="半导体(3)", type="industry",
                               policy="tree_node", node_codes=["0057"],
                               dropped_node_codes=["0075", "0057"], theme_ids=[],
                               tag_names=["减速器(2)"],
                               source_names={"jiuyan": ["半导体", "半导体"]},
                               note="导入")
    assert doc["_id"] == "sm-0001"
    assert doc["name"] == "半导体"          # 归一名为标准名
    assert doc["membership"]["nodeCodes"] == ["0057"]
    assert doc["membership"]["droppedNodeCodes"] == ["0075"]  # 去重升序备查
    assert doc["membership"]["tagNames"] == ["减速器"]
    assert doc["sourceNames"] == {"jiuyan": ["半导体"]}
    assert doc["createdAt"] == doc["updatedAt"] == doc["decidedAt"]
    empty = documents.new_entity(store, name="无落选", type="industry",
                                 policy="tree_node", node_codes=["0057"])
    assert "droppedNodeCodes" not in empty["membership"]


def test_new_alias_normalizes_id_keeps_raw_name():
    db, store = _store()
    doc = documents.new_alias(store, name="固态电池概念", sector_id="sm-0002",
                              source_systems=["kpl_theme"], raw_names=["固态电池(1)"])
    assert doc["_id"] == "固态电池"
    assert doc["name"] == "固态电池概念"
    assert doc["rawNames"] == ["固态电池概念", "固态电池(1)"]
    assert doc["sectorId"] == "sm-0002"
    assert doc["state"] == "active" and doc["proposal"] is None
    assert doc["occurrences"] == {} and doc["firstSeen"] is None
    pending = documents.new_alias(store, name="新名", sector_id="", state="pending",
                                  match_type="similar", confidence="low",
                                  proposal={"kind": "new_entity"}, decided_by="system")
    assert pending["state"] == "pending" and pending["matchType"] == "similar"


# ── merge_entity ──

def _seed_pair(store, *, dst_status="active", dst_extra=None, src_extra=None):
    dst = documents.new_entity(store, name="大消费", type="coarse",
                               policy="children_union", node_codes=["0090"],
                               theme_ids=["401"], status=dst_status)
    if dst_extra:
        dst = dict(dst)
        dst.update(dst_extra)
        store.upsert_entity(dst)
    src = documents.new_entity(store, name="家电", type="industry",
                               policy="tree_node", node_codes=["0100"],
                               theme_ids=["402"], parents=["sm-0009"])
    if src_extra:
        src = dict(src)
        src.update(src_extra)
        store.upsert_entity(src)
    return src, dst


def test_merge_entity_unions_and_retype_coarse():
    db, store = _store()
    src, dst = _seed_pair(store)
    out = documents.merge_entity(store, src, dst, operator="user")
    assert out["membership"]["nodeCodes"] == ["0090", "0100"]
    assert out["membership"]["themeIds"] == ["401", "402"]
    assert out["parents"] == ["sm-0009"]          # src.parents 并入
    assert out["type"] == "coarse" and out["status"] == "active"
    assert out["membership"]["policy"] == "children_union"


def test_merge_entity_single_node_no_children_becomes_industry():
    db, store = _store()
    dst = documents.new_entity(store, name="待定", type="coarse", status="pending",
                               policy="children_union")
    src = documents.new_entity(store, name="源", type="concept",
                               policy="kpl_theme", theme_ids=["404"])
    src_mc = dict(src["membership"])
    src_mc["nodeCodes"] = ["0057"]
    src = dict(src)
    src["membership"] = src_mc
    store.upsert_entity(src)
    out = documents.merge_entity(store, src, dst)
    assert out["type"] == "industry"
    assert out["membership"]["nodeCodes"] == ["0057"]
    assert out["membership"]["themeIds"] == ["404"]
    assert out["status"] == "active"              # pending 并入定义后转 active


def test_merge_entity_pending_with_conflict_stays_pending():
    db, store = _store()
    dst = documents.new_entity(store, name="冲突桶", type="coarse", status="pending",
                               policy="children_union")
    dst = dict(dst)
    dst["conflictProposal"] = {"kind": "conflict", "action": "union"}
    store.upsert_entity(dst)
    src = documents.new_entity(store, name="源", type="industry",
                               policy="tree_node", node_codes=["0090"])
    out = documents.merge_entity(store, src, dst)
    assert out["status"] == "pending"             # 冲突未裁决不翻转
    assert out["membership"]["nodeCodes"] == ["0090"]


def test_merge_entity_retires_src_and_redirects_refs():
    db, store = _store()
    src, dst = _seed_pair(store)
    documents.new_alias(store, name="家电别名", sector_id=src["_id"])
    child = documents.new_entity(store, name="子实体", type="industry",
                                 policy="tree_node", node_codes=["0110"],
                                 parents=[src["_id"]])
    src_doc = dict(store.entity(src["_id"]))
    src_doc["children"] = [child["_id"]]
    store.upsert_entity(src_doc)
    other = documents.new_entity(store, name="引用者", type="coarse",
                                 policy="children_union", children=[src["_id"]])
    out = documents.merge_entity(store, src, dst, operator="user")
    assert store.entity(src["_id"])["status"] == "retired"
    assert store.entity(src["_id"])["mergedInto"] == dst["_id"]
    assert store.alias("家电别名")["sectorId"] == dst["_id"]
    assert store.entity(child["_id"])["parents"] == [dst["_id"]]
    assert store.entity(other["_id"])["children"] == [dst["_id"]]
    assert out["children"] == [child["_id"]]      # src.children 并入 dst.children
    audits = db[COLLECTION_AUDIT].docs
    assert len(audits) == 1
    assert audits[0]["action"] == "merge_entity"
    assert audits[0]["target"] == src["_id"]
    assert audits[0]["operator"] == "user"
    assert audits[0]["before"]["name"] == "家电"
    assert audits[0]["after"] == {"mergedInto": dst["_id"], "status": "retired"}


def test_merge_entity_same_id_is_noop():
    db, store = _store()
    ent = documents.new_entity(store, name="同名", type="industry",
                               policy="tree_node", node_codes=["0057"])
    out = documents.merge_entity(store, ent, dict(ent))
    assert out["_id"] == ent["_id"]
    assert store.entity(ent["_id"])["status"] == "active"


# ── refresh_children ──

def test_refresh_children_recomputes_from_parents():
    db, store = _store()
    coarse = documents.new_entity(store, name="粗桶", type="coarse",
                                  policy="children_union", node_codes=["0090"])
    kid = documents.new_entity(store, name="子一", type="industry",
                               policy="tree_node", node_codes=["0090"],
                               parents=[coarse["_id"]])
    retired = documents.new_entity(store, name="子二", type="industry",
                                   policy="tree_node", node_codes=["0100"],
                                   parents=[coarse["_id"]])
    retired = dict(retired)
    retired["status"] = "retired"
    store.upsert_entity(retired)
    stranger = documents.new_entity(store, name="外实体", type="industry",
                                    policy="tree_node", node_codes=["0110"])
    documents.refresh_children(store)
    assert store.entity(coarse["_id"])["children"] == [kid["_id"]]
    # 非 coarse 实体不动
    assert "children" not in store.entity(stranger["_id"]) or \
        store.entity(stranger["_id"])["children"] == []
    # 父子边变化后重算
    kid = dict(store.entity(kid["_id"]))
    kid["parents"] = []
    store.upsert_entity(kid)
    documents.refresh_children(store)
    assert store.entity(coarse["_id"])["children"] == []
