# -*- coding: utf-8 -*-
"""sector_master proposals（已确认导入与提案生成）单元测试（全 fake，零真库零网络）。"""
from __future__ import annotations

import json

import pytest

from backend.services.theme.sector_master import documents
from backend.services.theme.sector_master import proposals
from backend.services.theme.sector_master import sources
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


@pytest.fixture(autouse=True)
def _patch_board_index(monkeypatch):
    monkeypatch.setattr(
        "backend.services.jev.jiuyan_board.board_index",
        lambda db, **kw: ({"600100": "大消费", "600001": "大消费",
                     "600009": "家电群", "600010": "家电群"}, {}))
    yield


def _tree_docs():
    return [
        {"_id": "0057", "name": "存储芯片", "level": 1, "batchDate": "2026-12-16",
         "stockN": 2, "stocks": [{"code": "sh600001"}, {"code": "sz000002"}]},
        {"_id": "0075", "name": "存储芯片", "level": 1, "batchDate": "2026-10-25",
         "stockN": 1, "stocks": [{"code": "sz600003"}]},
        {"_id": "0090", "name": "机器人", "level": 1, "batchDate": "2026-12-16",
         "stocks": [{"code": "sh600100"}]},
        {"_id": "0100", "name": "家电", "level": 1, "batchDate": "2026-12-16",
         "stocks": [{"code": "sh600009"}]},
        {"_id": "0110", "name": "白电", "level": 1, "batchDate": "2026-12-16",
         "stocks": [{"code": "sh600010"}]},
    ]


def _make_db(*, with_action: bool = False) -> FakeDB:
    cols = {
        sources.COLLECTION_TREE: FakeCol(_tree_docs()),
        sources.COLLECTION_THEMES: FakeCol([
            {"id": "403", "name": "机器人"},
            {"id": "404", "name": "固态电池概念"},
            {"id": "405", "name": "人形机器人"},
            {"id": "406", "name": "宇树机器人"},
        ]),
        sources.COLLECTION_THEME_MAPPINGS: FakeCol([
            {"themeId": "403", "stockCode": "sh600100",
             "updatedAt": "2026-12-16T08:30:00"},
            {"themeId": "403", "stockCode": "000111",
             "updatedAt": "2026-12-16T08:30:00"},
            {"themeId": "404", "stockCode": "sz600003",
             "updatedAt": "2026-12-16T08:30:00"},
        ]),
        "jiuyan_industry_root_mapping": FakeCol([
            {"_id": "机器人", "nodeName": "机器人", "rootName": "大消费",
             "matchType": "manual"},
            {"_id": "大消费", "nodeName": "大消费", "rootName": "大消费",
             "matchType": "manual"},   # 自指行：导入时跳过
            {"_id": "家电", "nodeName": "家电", "rootName": "家电群",
             "matchType": "auto_vote", "top1Ratio": 0.5, "topVotes": 10,
             "totalVotes": 20, "membersTagged": 4, "top3": ["家电群(10)"]},
            {"_id": "白电", "nodeName": "白电", "rootName": "厨电",
             "matchType": "auto_vote", "top1Ratio": 0.55, "topVotes": 22,
             "totalVotes": 40, "membersTagged": 8,
             "top3": ["厨电(22)", "家电群(10)"]},
        ]),
        "sector_industry_mapping": FakeCol([
            {"_id": "家电群", "board": "家电群", "industryNames": ["家电", "白电"],
             "matchType": "manual", "updatedAt": "2026-10-25T10:00:00"},
            {"_id": "白色家电", "board": "白色家电", "industryNames": ["白电"],
             "matchType": "manual"},
            {"_id": "算力新词", "board": "算力新词", "industryNames": ["机器人"],
             "matchType": "contains", "updatedAt": "2026-12-01T00:00:00"},
        ]),
        "theme_industry_mapping": FakeCol([
            {"_id": "固态电池概念", "theme": "固态电池概念",
             "industryNames": ["存储芯片", "家电"], "matchType": "manual"},
        ]),
        "theme_dict_governance": FakeCol([
            {"_id": "THEME_GOV", "version": "gov-v2",
             "excludeThemeNames": ["中证A50成分股"],
             "familyLinks": [
                 {"parent": "人形机器人", "child": "宇树机器人", "evidence": "e1"},
                 {"parent": "不存在父", "child": "机器人", "evidence": "e2"},
             ],
             "crossCutBoards": {"高股息": ["中药", "地产链"]}},
        ]),
    }
    if with_action:
        cols[sources.COLLECTION_SECTOR_NODES] = FakeCol([
            {"_id": "2026-12-16:SECTOR_NODES", "tradingDate": "2026-12-16",
             "rows": [{"board": "并购重组、汽车类"}, {"board": "存储芯片A"},
                      {"board": "白电A"}, {"board": "高股息"},
                      {"board": "其他相关"}, {"board": "次新板观察"},
                      {"board": "机器人"}],
             "aggExtraRows": []},
        ])
        cols[sources.COLLECTION_ACTION] = FakeCol([
            {"_id": "2026-12-16:final", "tradingDate": "2026-12-16",
             "updateKind": "final",
             "fields": [{"name": "减速器", "stocks": [{"code": "sh600100"},
                                                     {"code": "sh600001"}]},
                        {"name": "公告", "stocks": []}]},
        ])
        cols[sources.COLLECTION_BIDDING_RAW] = FakeCol([
            {"_id": "2026-12-16", "rows": {"sh600100": {"plate": "量子标签"}}},
        ])
    return FakeDB(cols)


def _entity_by_name(db, name):
    store = SectorMasterStore(db)
    from backend.analysis.theme import sector_master_rules as rules
    for e in store.entities():
        if rules.normalize_name(e.get("name")) == name:
            return e
    return None


def _alias(db, name):
    return SectorMasterStore(db).alias(name)


def _snapshot_cols(db):
    out = {}
    for col in (COLLECTION_MASTER, COLLECTION_ALIAS, COLLECTION_AUDIT):
        out[col] = json.dumps(sorted(json.dumps(d, sort_keys=True, default=str)
                                     for d in db[col].docs), default=str)
    return out


# ── import_confirmed：五步固定顺序 ──

def test_import_confirmed_five_steps():
    db = _make_db()
    summary = proposals.import_confirmed(db, operator="legacy-confirmed")
    assert summary["ok"] is True and summary["write"] is True

    # 第 1 步：产业树节点 → industry（重名节点择一，落选进备查）
    baidian = _entity_by_name(db, "白电")
    assert baidian["type"] == "industry"
    assert baidian["membership"]["nodeCodes"] == ["0110"]
    assert baidian["status"] == "active"
    store_chip = _entity_by_name(db, "存储芯片")
    assert store_chip["status"] == "retired"     # 种子别名把节点实体并入「存储」
    assert store_chip["membership"]["nodeCodes"] == ["0057"]
    assert store_chip["membership"]["droppedNodeCodes"] == ["0075"]
    storage = _entity_by_name(db, "存储")
    assert storage["status"] == "active" and storage["type"] == "industry"
    assert storage["membership"]["nodeCodes"] == ["0057"]
    # KPL 题材不与树节点同名 → concept
    human = _entity_by_name(db, "人形机器人")
    assert human["type"] == "concept" and human["membership"]["themeIds"] == ["405"]
    # 停用词：事件类（公告）→ event，属性类 → style
    notice = _entity_by_name(db, "公告")
    assert notice["type"] == "event" and notice["membership"]["policy"] == "none"
    gov_word = _entity_by_name(db, "中证A50成分股")
    assert gov_word is not None and gov_word["type"] == "style"

    # 第 2 步：人工粗桶对照行 → coarse + 子节点 parents；多目标映射行 → 转换
    daxiaofei = _entity_by_name(db, "大消费")
    assert daxiaofei["type"] == "coarse"
    robot = _entity_by_name(db, "机器人")
    assert str(daxiaofei["_id"]) in robot["parents"]
    jiadianqun = _entity_by_name(db, "家电群")
    assert jiadianqun["membership"]["nodeCodes"] == ["0100", "0110"]
    assert str(jiadianqun["_id"]) in baidian["parents"]
    # 固态电池 有人工多目标定义（粗桶）：种子别名「固态电池 → 电池产业链」按层级
    # 生效——挂在 电池产业链 之下，自身定义保留，不并名
    battery = _entity_by_name(db, "固态电池")
    chain = _entity_by_name(db, "电池产业链")
    assert battery["status"] == "active" and battery["type"] == "coarse"
    assert battery.get("mergedInto") is None
    assert str(chain["_id"]) in battery["parents"]
    assert chain["type"] == "coarse" and chain["status"] == "active"
    assert chain["membership"]["nodeCodes"] == ["0057", "0100"]
    assert chain["membership"]["themeIds"] == []
    assert battery["membership"]["themeIds"] == ["404"]
    assert _alias(db, "固态电池")["sectorId"] == str(battery["_id"])

    # 第 3 步：单目标映射行与种子 → 已确认别名；目标缺实体 → pending coarse
    alias_baiye = _alias(db, "白色家电")
    assert alias_baiye["state"] == "active"
    assert alias_baiye["sectorId"] == str(_entity_by_name(db, "白电")["_id"])
    assert alias_baiye["sourceSystems"] == ["close_node"]
    alias_yiyao = _alias(db, "医药医疗")
    assert alias_yiyao["state"] == "active"
    yiyao = _entity_by_name(db, "医疗医药")
    assert yiyao["status"] == "pending" and yiyao["type"] == "coarse"
    alias_yiyan = _alias(db, "AI散热")
    assert alias_yiyan["state"] == "active"
    lengque = _entity_by_name(db, "液冷散热")
    assert lengque["status"] == "pending"
    prop = lengque["membershipProposal"]
    assert prop["kind"] == "membership"
    assert prop["suggestion"] == "忽略（无成员来源）"

    # 同名 KPL 题材：不建 concept，自指别名记 crossSource
    alias_robot = _alias(db, "机器人")
    assert "kpl_theme" in alias_robot["sourceSystems"]
    cross = alias_robot["evidence"]["crossSource"]
    assert cross["treeN"] == 1 and cross["kplN"] == 2 and cross["diffRatio"] == 0.5

    # 第 4 步：并入（种子把树节点实体并入粗桶）
    assert _alias(db, "存储芯片")["sectorId"] == str(storage["_id"])
    jiadian = _entity_by_name(db, "家电")
    assert jiadian["status"] == "retired" and jiadian["mergedInto"] == str(daxiaofei["_id"])
    assert _alias(db, "家电")["sectorId"] == str(daxiaofei["_id"])
    assert daxiaofei["membership"]["nodeCodes"] == ["0090", "0100"]

    # 第 5 步：治理层父子边挂上，缺失端跳过
    yushu = _entity_by_name(db, "宇树机器人")
    assert str(human["_id"]) in yushu["parents"]
    assert any("机器人→不存在父" in s for s in summary["skipped"])

    # 收尾：自指别名补齐；摘要与审计
    assert _alias(db, "大消费")["sectorId"] == str(daxiaofei["_id"])
    assert summary["duplicateNodes"] == [{"name": "存储芯片", "chosen": "0057",
                                          "dropped": ["0075"]}]
    assert summary["confirmedConflicts"] == []
    assert summary["entities"]["created"] > 0 and summary["entities"]["merged"] >= 2
    assert summary["entities"]["converted"] >= 1
    audits = [a for a in db[COLLECTION_AUDIT].docs
              if a["action"] == "import_confirmed" and a["target"] != "batch"]
    assert len(audits) == 1
    assert audits[0]["after"]["droppedNodeCodes"] == ["0075"]
    assert audits[0]["batch"].startswith("import-")
    # 收尾批次审计一条：干净导入也留痕
    batch_audits = [a for a in db[COLLECTION_AUDIT].docs
                    if a["action"] == "import_confirmed" and a["target"] == "batch"]
    assert len(batch_audits) == 1
    assert batch_audits[0]["batch"] == audits[0]["batch"]
    assert batch_audits[0]["after"]["entities"]["created"] == summary["entities"]["created"]


def test_import_confirmed_conflict_between_two_sources():
    db = FakeDB({
        sources.COLLECTION_TREE: FakeCol([
            {"_id": "0090", "name": "机器人", "batchDate": "2026-12-16",
             "stocks": [{"code": "sh600100"}]},
            {"_id": "0100", "name": "白电", "batchDate": "2026-12-16",
             "stocks": [{"code": "sh600010"}]},
            {"_id": "0057", "name": "存储芯片", "batchDate": "2026-12-16",
             "stocks": [{"code": "sh600001"}]},
        ]),
        sources.COLLECTION_THEMES: FakeCol(),
        sources.COLLECTION_THEME_MAPPINGS: FakeCol(),
        "jiuyan_industry_root_mapping": FakeCol([
            {"_id": "机器人", "nodeName": "机器人", "rootName": "桶X",
             "matchType": "manual"},
            {"_id": "白电", "nodeName": "白电", "rootName": "桶X",
             "matchType": "manual"},
        ]),
        "sector_industry_mapping": FakeCol(),
        "theme_industry_mapping": FakeCol([
            {"_id": "桶X", "theme": "桶X", "industryNames": ["存储芯片", "机器人"],
             "matchType": "manual"},
        ]),
        "theme_dict_governance": FakeCol(),
    })
    summary = proposals.import_confirmed(db)
    bucket = _entity_by_name(db, "桶X")
    assert bucket["status"] == "pending"
    prop = bucket["conflictProposal"]
    assert prop["kind"] == "conflict" and prop["action"] == "union"
    assert prop["evidence"]["rootRowsCodes"] == ["0090", "0100"]
    assert prop["evidence"]["mappingRowsCodes"] == ["0057", "0090"]
    assert summary["confirmedConflicts"] == [{"name": "桶X", "rootRows": ["机器人", "白电"],
                                              "mappingRows": ["存储芯片", "机器人"]}]


def _cols_without_batch_audit(db):
    """主数据与别名集合全量 + 审计集合去掉收尾批次审计行（每轮导入各留一条）。"""
    return {
        "sector_master": json.dumps(sorted(json.dumps(d, sort_keys=True, default=str)
                                           for d in db[COLLECTION_MASTER].docs)),
        "sector_master_alias": json.dumps(sorted(json.dumps(d, sort_keys=True, default=str)
                                                 for d in db[COLLECTION_ALIAS].docs)),
        "sector_master_audit": json.dumps(sorted(
            json.dumps(d, sort_keys=True, default=str)
            for d in db[COLLECTION_AUDIT].docs
            if not (d.get("action") == "import_confirmed" and d.get("target") == "batch"))),
    }


def test_import_confirmed_idempotent():
    db = _make_db()
    first = proposals.import_confirmed(db)
    snapshot1 = _cols_without_batch_audit(db)
    second = proposals.import_confirmed(db)
    snapshot2 = _cols_without_batch_audit(db)
    assert second["entities"]["created"] == 0
    assert second["entities"]["converted"] == 0
    assert second["entities"]["merged"] == 0
    assert second["aliases"]["created"] == 0
    assert second["aliases"]["existing"] == first["aliases"]["created"] \
        + first["aliases"]["existing"]
    assert second["entities"]["pending"] == first["entities"]["pending"]
    assert snapshot1 == snapshot2                # 实体/别名/逐条审计逐字段一致
    batch_audits = [d for d in db[COLLECTION_AUDIT].docs
                    if d.get("action") == "import_confirmed"
                    and d.get("target") == "batch"]
    assert len(batch_audits) == 2                # 每轮导入各留一条批次审计
    assert batch_audits[0]["after"]["entities"]["created"] == \
        first["entities"]["created"]
    assert batch_audits[1]["after"]["entities"]["created"] == 0   # 重放零新建
    assert batch_audits[1]["after"]["aliases"]["created"] == 0


def test_import_confirmed_dry_run_matches_real_summary():
    db_dry = _make_db()
    dry = proposals.import_confirmed(db_dry, write=False)
    assert db_dry[COLLECTION_MASTER].docs == []
    assert db_dry[COLLECTION_ALIAS].docs == []
    assert db_dry[COLLECTION_AUDIT].docs == []
    db_real = _make_db()
    real = proposals.import_confirmed(db_real)
    dry.pop("write")
    real.pop("write")
    assert dry == real


# ── propose ──

def _imported_db():
    db = _make_db(with_action=True)
    proposals.import_confirmed(db)
    return db


def test_propose_kinds_and_entity_level_entries():
    db = _imported_db()
    summary = proposals.propose(db, operator="system")
    assert summary["ok"] is True and summary["write"] is True
    assert summary["created"]["entities"] == 1    # 自动投票粗桶「厨电」
    assert summary["byKind"] == {"bucket": 2, "composite": 1,
                                 "new_entity": 3, "synonym": 2}
    assert summary["created"]["aliases"] == 8

    # composite：归一名仍含顿号
    alias = _alias(db, "并购重组、汽车类")
    assert alias["state"] == "pending"
    assert alias["proposal"]["kind"] == "composite"
    assert alias["proposal"]["suggestion"].startswith("忽略（复合名，拆为 ")

    # 旧对照表自动行单目标 → synonym；多目标 → hierarchy
    alias = _alias(db, "算力新词")
    assert alias["proposal"]["kind"] == "synonym"
    assert alias["proposal"]["target"] == "机器人"
    assert alias["proposal"]["suggestion"] == "并入 机器人"

    # 字面相似 → 低置信 synonym（活跃实体才作候选）
    alias = _alias(db, "白电A")
    assert alias["proposal"]["kind"] == "synonym"
    assert alias["proposal"]["target"] == "白电"
    assert alias["proposal"]["evidence"]["lowConfidence"] is True

    # 其余未收录名 → new_entity（附来源体系）
    alias = _alias(db, "存储芯片A")
    assert alias["proposal"]["kind"] == "new_entity"
    assert alias["proposal"]["suggestion"] == "新建题材概念型或忽略"
    assert alias["proposal"]["evidence"]["systems"] == ["close_node"]

    # 只在打标分组出现 → new_entity（标签共现证据 + 粗桶 Top3）
    alias = _alias(db, "减速器")
    assert alias["proposal"]["kind"] == "new_entity"
    assert alias["proposal"]["evidence"]["labelDays"] == 1
    assert alias["proposal"]["evidence"]["stocks"] == 2
    assert alias["proposal"]["evidence"]["bucketTop3"] == [{"name": "大消费", "n": 2}]
    assert "出现 1 日、2 只" in alias["proposal"]["suggestion"]

    # 只在 KPL 板块标签出现 → new_entity
    alias = _alias(db, "量子标签")
    assert alias["proposal"]["evidence"]["plateDays"] == 1
    assert alias["proposal"]["evidence"]["stocks"] == 1

    # 横切题材 → bucket（style）；属性类停用词包含 → bucket（style）
    assert _alias(db, "高股息")["proposal"]["entityType"] == "style"
    assert _alias(db, "次新板观察")["proposal"]["entityType"] == "style"

    # 自动投票行 → 节点实体 pendingParents + 粗桶 pending coarse
    baidian = _entity_by_name(db, "白电")
    entries = baidian["pendingParents"]
    assert len(entries) == 1
    assert entries[0]["rootName"] == "厨电"
    assert entries[0]["suggestion"] == "挂到粗桶 厨电"
    assert entries[0]["evidence"]["top1Ratio"] == 0.55
    chudian = _entity_by_name(db, "厨电")
    assert chudian["status"] == "pending" and chudian["type"] == "coarse"
    # 实体同名名字不重复提案（自指别名已在导入补齐）
    assert _alias(db, "大消费")["state"] == "active"


def test_propose_membership_proposal_supplement_and_tombstone():
    db = _imported_db()
    store = SectorMasterStore(db)
    lengque = _entity_by_name(db, "液冷散热")
    doc = dict(lengque)
    doc["membershipProposal"] = None
    doc["membershipRejected"] = True
    store.upsert_entity(doc)
    yiyao = _entity_by_name(db, "医疗医药")
    doc = dict(yiyao)
    doc["membershipProposal"] = None
    store.upsert_entity(doc)
    proposals.propose(db)
    yiyao = _entity_by_name(db, "医疗医药")
    assert yiyao["membershipProposal"]["kind"] == "membership"
    lengque = _entity_by_name(db, "液冷散热")
    assert lengque.get("membershipProposal") is None   # 已否决不复活


def test_propose_pending_parent_tombstone():
    db = _imported_db()
    store = SectorMasterStore(db)
    baidian = _entity_by_name(db, "白电")
    doc = dict(baidian)
    doc["pendingParents"] = []
    doc["rejectedParents"] = ["厨电"]
    store.upsert_entity(doc)
    proposals.propose(db)
    baidian = _entity_by_name(db, "白电")
    assert baidian.get("pendingParents") in ([], None)


def test_propose_does_not_override_adjudicated():
    db = _imported_db()
    proposals.propose(db)
    store = SectorMasterStore(db)
    alias = dict(store.alias("算力新词"))
    alias["state"] = "rejected"
    alias["decidedBy"] = "user"
    store.upsert_alias(alias)
    summary = proposals.propose(db)
    assert store.alias("算力新词")["state"] == "rejected"
    assert store.alias("算力新词")["decidedBy"] == "user"
    assert summary["created"]["aliases"] == 0


def test_propose_idempotent():
    db = _imported_db()
    first = proposals.propose(db)
    snapshot1 = _snapshot_cols(db)
    second = proposals.propose(db)
    snapshot2 = _snapshot_cols(db)
    assert second["created"] == {"aliases": 0, "entities": 0}
    assert second["unchanged"] == first["created"]["aliases"]
    assert snapshot1 == snapshot2


def test_propose_dry_run_matches_real_summary():
    db_dry = _imported_db()
    before_master = [dict(d) for d in db_dry[COLLECTION_MASTER].docs]
    before_alias = [dict(d) for d in db_dry[COLLECTION_ALIAS].docs]
    dry = proposals.propose(db_dry, write=False)
    # 影子库不落库：主数据与别名集合在 propose 前后不变
    assert [dict(d) for d in db_dry[COLLECTION_MASTER].docs] == before_master
    assert [dict(d) for d in db_dry[COLLECTION_ALIAS].docs] == before_alias
    db_real = _imported_db()
    real = proposals.propose(db_real)
    dry.pop("write")
    real.pop("write")
    assert dry == real


def test_propose_node_drift_conflict_without_auto_switch():
    db = _make_db()
    proposals.import_confirmed(db)
    tree = db[sources.COLLECTION_TREE]
    for i, d in enumerate(tree.docs):
        if d["_id"] == "0075":
            tree.docs[i] = {"_id": "0075", "name": "存储芯片", "level": 1,
                            "batchDate": "2026-12-18", "stockN": 6,
                            "stocks": [{"code": f"sh60000{i}"} for i in range(6)]}
    storage_entity = _entity_by_name(db, "存储")
    proposals.propose(db)
    # 上游刷新后择一变化：登记冲突提案，不自动切换引用
    target = _entity_by_name(db, "存储")
    prop = target["conflictProposal"]
    assert prop["kind"] == "conflict" and prop["action"] == "adopt_chosen"
    assert prop["suggestion"] == "改用当前选中节点 0075"
    assert prop["evidence"]["referencedNodes"] == [{"code": "0057", "n": 2,
                                                    "batchDate": "2026-12-16"}]
    assert prop["evidence"]["chosen"] == {"code": "0075", "n": 6,
                                          "batchDate": "2026-12-18"}
    assert storage_entity["membership"]["nodeCodes"] == ["0057"]
    again = proposals.propose(db)
    assert again["created"] == {"aliases": 0, "entities": 0}


def test_stopword_lists_merge_into_event_and_style_entities():
    """五套停用词并成一个词表：每个原始写法都能解析，带「相关」后缀的写法归并到词干实体。"""
    from backend.analysis.hotlist.theme_event_digest import NOT_A_THEME
    from backend.operations.sector_industry_map import EXCLUDE_BOARDS
    from backend.services.jev.jiuyan_industry_root import VOTE_EXCLUDE
    from backend.services.theme import dict_governance
    from backend.services.theme.sector_master import resolver
    from backend.services.theme.industry_alias import EXCLUDE_WORDS

    db = _make_db()
    proposals.import_confirmed(db, operator="legacy-confirmed")
    resolver.reset_sector_master_cache()
    every = (set(VOTE_EXCLUDE) | set(EXCLUDE_WORDS) | set(EXCLUDE_BOARDS)
             | set(NOT_A_THEME) | set(dict_governance.EXCLUDE_THEME_NAMES))
    assert len(every) > 13
    for raw in sorted(every):
        got = resolver.resolve_sector(raw, db)
        assert got is not None, raw
        assert got["type"] in ("event", "style"), (raw, got)
    # 事件类只有公告，其余为属性类风格桶
    assert _entity_by_name(db, "公告")["type"] == "event"
    for name in ("ST", "北交所", "转债", "中证A50成分股", "其他"):
        assert _entity_by_name(db, name)["type"] == "style", name
    # 「相关」后缀归并到词干实体，不另建实体
    assert _entity_by_name(db, "ST相关") is None
    for variant, stem in (("ST相关", "ST"), ("摘帽相关", "摘帽"), ("其他相关", "其他")):
        got = resolver.resolve_sector(variant, db)
        assert got["sectorId"] == _entity_by_name(db, stem)["_id"], variant
    # 自指别名保留全部原始写法；词表出口覆盖每个原始写法
    assert set(_alias(db, "ST")["rawNames"]) >= {"ST", "ST板块"}
    assert resolver.event_bucket_names(db) >= every


def test_import_confirmed_bucket_single_target_row_is_hierarchy_not_synonym():
    """有人工多目标定义的粗桶，其单目标映射行按层级处理：目标是其子节点则与定义
    一致（不并名、不建别名）；目标在外则把该粗桶挂到目标粗桶之下，自身定义保留。"""
    db = FakeDB({
        sources.COLLECTION_TREE: FakeCol([
            {"_id": "0001", "name": "甲节点", "batchDate": "2026-12-16",
             "stocks": [{"code": "sh600001"}]},
            {"_id": "0002", "name": "乙节点", "batchDate": "2026-12-16",
             "stocks": [{"code": "sh600002"}]},
            {"_id": "0003", "name": "丙节点", "batchDate": "2026-12-16",
             "stocks": [{"code": "sh600003"}]},
        ]),
        sources.COLLECTION_THEMES: FakeCol([{"id": "501", "name": "硬件桶"}]),
        sources.COLLECTION_THEME_MAPPINGS: FakeCol([
            {"themeId": "501", "stockCode": "sh600009", "updatedAt": "2026-12-16T08:30:00"}]),
        "jiuyan_industry_root_mapping": FakeCol(),
        "sector_industry_mapping": FakeCol([
            {"_id": "硬件桶", "board": "硬件桶", "industryNames": ["甲节点", "乙节点"],
             "matchType": "manual"},
        ]),
        "theme_industry_mapping": FakeCol([
            {"_id": "硬件桶", "theme": "硬件桶", "industryNames": ["甲节点"],
             "matchType": "manual"},
            {"_id": "丙桶", "theme": "丙桶", "industryNames": ["丙节点", "甲节点"],
             "matchType": "manual"},
            {"_id": "丙桶上", "theme": "丙桶", "industryNames": ["顶层桶"],
             "matchType": "manual"},
        ]),
        "theme_dict_governance": FakeCol(),
    })
    summary = proposals.import_confirmed(db)
    hardware = _entity_by_name(db, "硬件桶")
    assert hardware["status"] == "active" and hardware["type"] == "coarse"
    assert hardware["membership"]["nodeCodes"] == ["0001", "0002"]
    assert hardware.get("mergedInto") is None and hardware["parents"] == []
    assert _alias(db, "硬件桶")["sectorId"] == str(hardware["_id"])   # 名字仍指自己
    jia = _entity_by_name(db, "甲节点")
    assert jia["status"] == "active"                                  # 未被并进子节点
    bucket = _entity_by_name(db, "丙桶")
    top = _entity_by_name(db, "顶层桶")
    assert bucket["status"] == "active" and bucket.get("mergedInto") is None
    assert bucket["membership"]["nodeCodes"] == ["0001", "0003"]
    assert bucket["parents"] == [str(top["_id"])]
    assert top["type"] == "coarse" and top["status"] == "active"
    assert top["membership"]["nodeCodes"] == ["0001", "0003"]
    assert top.get("membershipProposal") is None                      # 已有成员来源，定源提案作废
    assert _alias(db, "丙桶")["sectorId"] == str(bucket["_id"])
    assert summary["entities"]["merged"] == 0
    assert sum("按层级处理" in n for n in summary["notes"]) == 2


def test_import_confirmed_merge_follows_merged_into_chain():
    """并入目标已按另一条同义行并入他实体时，沿 mergedInto 取最终存活实体
    （键序上「乙→丁」先于「甲→乙」处理）。"""
    db = FakeDB({
        sources.COLLECTION_TREE: FakeCol([
            {"_id": "0001", "name": "丁", "batchDate": "2026-12-16", "stocks": [{"code": "sh600001"}]},
            {"_id": "0002", "name": "乙", "batchDate": "2026-12-16", "stocks": [{"code": "sh600002"}]},
            {"_id": "0003", "name": "甲", "batchDate": "2026-12-16", "stocks": [{"code": "sh600003"}]},
        ]),
        sources.COLLECTION_THEMES: FakeCol(),
        sources.COLLECTION_THEME_MAPPINGS: FakeCol(),
        "jiuyan_industry_root_mapping": FakeCol(),
        "sector_industry_mapping": FakeCol(),
        "theme_industry_mapping": FakeCol([
            {"_id": "乙", "theme": "乙", "industryNames": ["丁"], "matchType": "manual"},
            {"_id": "甲", "theme": "甲", "industryNames": ["乙"], "matchType": "manual"},
        ]),
        "theme_dict_governance": FakeCol(),
    })
    proposals.import_confirmed(db)
    ding = _entity_by_name(db, "丁")
    assert ding["status"] == "active" and ding["type"] == "coarse"
    assert ding["membership"]["nodeCodes"] == ["0001", "0002", "0003"]
    for name in ("乙", "甲"):
        ent = _entity_by_name(db, name)
        assert ent["status"] == "retired" and ent["mergedInto"] == str(ding["_id"])
        assert _alias(db, name)["sectorId"] == str(ding["_id"])


def test_attach_under_honours_rejected_parents():
    """rejectedParents 在案的粗桶不再被单目标映射行挂接（同级不挂接）。"""
    from backend.services.theme.sector_master.documents import now_iso
    from backend.services.theme.sector_master.store import SectorMasterStore
    db = FakeDB({
        sources.COLLECTION_TREE: FakeCol([
            {"_id": "0001", "name": "甲", "batchDate": "2026-12-16",
             "stocks": [{"code": "sh600001"}]},
            {"_id": "0002", "name": "乙", "batchDate": "2026-12-16",
             "stocks": [{"code": "sh600002"}]},
        ]),
        sources.COLLECTION_THEMES: FakeCol(),
        sources.COLLECTION_THEME_MAPPINGS: FakeCol(),
        "jiuyan_industry_root_mapping": FakeCol(),
        "sector_industry_mapping": FakeCol(),
        "theme_industry_mapping": FakeCol(),
        "theme_dict_governance": FakeCol(),
    })
    store = SectorMasterStore(db)
    parent = documents.new_entity(store, name="上层桶", type="coarse",
                                  policy="children_union", node_codes=["0001"])
    child = documents.new_entity(store, name="同级桶", type="coarse",
                                 policy="children_union", node_codes=["0002"])
    child = dict(child)
    child["rejectedParents"] = ["上层桶"]
    store.upsert_entity(child)
    from backend.services.theme.sector_master import proposals as pm
    c, p = pm._attach_under(store, child, parent, now_iso())
    assert c["parents"] == [] and p["membership"]["nodeCodes"] == ["0001"]
    assert store.entity(str(child["_id"]))["parents"] == []


def test_import_confirmed_respects_coarse_denied():
    """coarseDenied 实体遇人工粗桶定义行不转换类型。"""
    db = FakeDB({
        sources.COLLECTION_TREE: FakeCol([
            {"_id": "0001", "name": "甲", "batchDate": "2026-12-16",
             "stocks": [{"code": "sh600001"}]},
            {"_id": "0002", "name": "乙", "batchDate": "2026-12-16",
             "stocks": [{"code": "sh600002"}]},
        ]),
        sources.COLLECTION_THEMES: FakeCol([{"id": "601", "name": "概念桶"}]),
        sources.COLLECTION_THEME_MAPPINGS: FakeCol([
            {"themeId": "601", "stockCode": "sh600009", "updatedAt": "2026-12-16T08:30:00"}]),
        "jiuyan_industry_root_mapping": FakeCol(),
        "sector_industry_mapping": FakeCol(),
        "theme_industry_mapping": FakeCol([
            {"_id": "概念桶", "theme": "概念桶", "industryNames": ["甲", "乙"],
             "matchType": "manual"},
        ]),
        "theme_dict_governance": FakeCol(),
    })
    store = SectorMasterStore(db)
    documents.new_entity(store, name="概念桶", type="concept", policy="kpl_theme",
                         theme_ids=["601"])
    ent = next(e for e in store.entities() if e.get("name") == "概念桶")
    ent = dict(ent)
    ent["coarseDenied"] = True
    store.upsert_entity(ent)
    proposals.import_confirmed(db)
    after = next(e for e in store.entities() if e.get("name") == "概念桶")
    assert after["type"] == "concept" and after["coarseDenied"] is True
    assert after["membership"]["themeIds"] == ["601"]
    assert after["membership"]["policy"] == "kpl_theme"


# ── 挂接守卫、一名一实体与前向引用 ──

class BoomCol:
    """find 即抛异常的集合（读失败结构化上报场景）。"""

    def find(self, q=None, proj=None):
        raise RuntimeError("db down")


def _bare_cols(tree=(), sector_rows=(), theme_rows=(), themes=()):
    return {
        sources.COLLECTION_TREE: FakeCol(list(tree)),
        sources.COLLECTION_THEMES: FakeCol(list(themes)),
        sources.COLLECTION_THEME_MAPPINGS: FakeCol(),
        "jiuyan_industry_root_mapping": FakeCol(),
        "sector_industry_mapping": FakeCol(list(sector_rows)),
        "theme_industry_mapping": FakeCol(list(theme_rows)),
        "theme_dict_governance": FakeCol(),
    }


def _bucket_node(_id, name, codes):
    return {"_id": _id, "name": name, "batchDate": "2026-12-16",
            "stocks": [{"code": c} for c in codes]}


def test_import_confirmed_step2_honours_rejected_parents():
    """第 2 步子桶挂接与单目标行同口径：rejectedParents 在案的父边重导入不重挂。"""
    db = FakeDB(_bare_cols(
        tree=[_bucket_node("0001", "甲", ["sh600001"]),
              _bucket_node("0002", "乙", ["sh600002"])],
        theme_rows=[{"_id": "上层桶", "theme": "上层桶",
                     "industryNames": ["甲", "乙"], "matchType": "manual"}],
    ))
    proposals.import_confirmed(db)
    store = SectorMasterStore(db)
    yi = _entity_by_name(db, "乙")
    top = _entity_by_name(db, "上层桶")
    doc = dict(yi)
    doc["parents"] = [p for p in doc.get("parents") or [] if p != str(top["_id"])]
    doc["rejectedParents"] = ["上层桶"]
    store.upsert_entity(doc)
    proposals.import_confirmed(db)
    yi = _entity_by_name(db, "乙")
    assert str(_entity_by_name(db, "上层桶")["_id"]) not in (yi.get("parents") or [])


def test_import_confirmed_stopword_name_shares_entity_with_tree_and_kpl():
    """停用词与产业树节点/KPL 题材同名：一名一实体，停用词写法登记为该实体的别名。"""
    from backend.analysis.theme import sector_master_rules as rules
    db = FakeDB(_bare_cols(
        tree=[_bucket_node("0001", "其他", ["sh600001"])],
        themes=[{"id": "901", "name": "新股"}],
    ))
    proposals.import_confirmed(db)
    store = SectorMasterStore(db)
    qita = [e for e in store.entities()
            if rules.normalize_name(e.get("name")) == "其他"]
    assert len(qita) == 1 and qita[0]["type"] == "industry"
    xingu = [e for e in store.entities()
             if rules.normalize_name(e.get("name")) == "新股"]
    assert len(xingu) == 1 and xingu[0]["type"] == "style"
    alias = _alias(db, "其他相关")
    assert alias is not None and alias["sectorId"] == str(qita[0]["_id"])


def test_import_confirmed_forward_reference_bucket_edge_not_dropped():
    """桶实体全部建好后统一挂接：按名字序先处理的桶引用后处理的子桶不丢边，
    首跑与重放的实体图一致。"""
    db = FakeDB(_bare_cols(
        tree=[_bucket_node("0001", "甲节点", ["sh600001"]),
              _bucket_node("0002", "乙节点", ["sh600002"])],
        sector_rows=[
            {"_id": "r1", "board": "上层桶",
             "industryNames": ["甲节点", "中桶"], "matchType": "manual"},
            {"_id": "r2", "board": "中桶",
             "industryNames": ["乙节点", "甲节点"], "matchType": "manual"},
        ],
    ))
    summary = proposals.import_confirmed(db)
    zhong = _entity_by_name(db, "中桶")
    shang = _entity_by_name(db, "上层桶")
    assert shang["status"] == "active" and zhong["status"] == "active"
    # 中桶按名字序排在 上层桶 之后（前向引用），首跑即挂上父子边
    assert str(shang["_id"]) in (zhong.get("parents") or [])
    assert not any("无实体，未挂接" in n for n in summary["notes"])
    graph1 = _cols_without_batch_audit(db)
    proposals.import_confirmed(db)
    assert _cols_without_batch_audit(db) == graph1    # 重放不改图


def test_import_confirmed_empty_union_bucket_pending_with_membership():
    """多目标行的子名均无树节点成分：不出零成员 active 粗桶，pending + 成员定源
    提案；重放保留提案不改状态。"""
    db = FakeDB(_bare_cols(
        tree=[_bucket_node("0001", "甲节点", ["sh600001"])],
        theme_rows=[{"_id": "r1", "theme": "虚构桶",
                     "industryNames": ["子名A", "子名B"], "matchType": "manual"}],
    ))
    proposals.import_confirmed(db)
    bucket = _entity_by_name(db, "虚构桶")
    assert bucket["status"] == "pending" and bucket["type"] == "coarse"
    assert bucket["membership"]["nodeCodes"] == []
    prop = bucket["membershipProposal"]
    assert prop["kind"] == "membership" and prop["evidence"]["tagDays"] == 0
    proposals.import_confirmed(db)
    bucket2 = _entity_by_name(db, "虚构桶")
    assert bucket2["status"] == "pending"
    assert bucket2["membershipProposal"]["kind"] == "membership"


def test_attach_under_skips_coarse_denied_child():
    """coarseDenied 实体不作粗桶层级挂接：父边不挂、父成员来源不变。"""
    db = FakeDB(_bare_cols(
        tree=[_bucket_node("0001", "甲", ["sh600001"]),
              _bucket_node("0002", "乙", ["sh600002"])],
    ))
    store = SectorMasterStore(db)
    parent = documents.new_entity(store, name="上层桶", type="coarse",
                                  policy="children_union", node_codes=["0001"])
    child = documents.new_entity(store, name="同级桶", type="coarse",
                                 policy="children_union", node_codes=["0002"])
    child = dict(child)
    child["coarseDenied"] = True
    store.upsert_entity(child)
    c, p = proposals._attach_under(store, child, parent, documents.now_iso())
    assert c["parents"] == []
    assert store.entity(str(child["_id"]))["parents"] == []
    assert p["membership"]["nodeCodes"] == ["0001"]


def test_import_confirmed_reports_mapping_read_failure():
    """人工对照表读失败：mappingErrors 记集合与异常类型名，不静默当空表。"""
    db = FakeDB(_bare_cols(
        tree=[_bucket_node("0001", "甲节点", ["sh600001"])],
        theme_rows=[{"_id": "r1", "theme": "甲桶",
                     "industryNames": ["甲节点", "乙节点"], "matchType": "manual"}],
    ))
    db._cols["theme_industry_mapping"] = BoomCol()
    summary = proposals.import_confirmed(db)
    assert summary["ok"] is True
    assert summary["mappingErrors"] == {"theme_industry_mapping": "RuntimeError"}


def test_propose_reports_source_read_failures():
    """镜像源读失败进 propose 摘要 sourceErrors，不静默变「0 日 0 只」。"""
    db = _imported_db()
    db._cols[sources.COLLECTION_ACTION] = BoomCol()
    summary = proposals.propose(db)
    assert summary["ok"] is True
    assert summary["sourceErrors"].get("jiuyan_action") == "RuntimeError"
    assert summary["mappingErrors"] == {}


def test_propose_board_index_readonly(monkeypatch):
    """提案扫描只读：board_index 全部调用（提案扫描与名字全集扫描两处）均显式
    allow_lazy=False（当日无档不触发懒构建）。"""
    seen: list[dict] = []

    def _stub(db, **kw):
        seen.append(dict(kw))
        return ({"600100": "大消费"}, {})

    monkeypatch.setattr("backend.services.jev.jiuyan_board.board_index", _stub)
    summary = proposals.propose(_imported_db(), write=False)
    assert summary["ok"] is True
    assert seen and all(kw.get("allow_lazy") is False for kw in seen)
