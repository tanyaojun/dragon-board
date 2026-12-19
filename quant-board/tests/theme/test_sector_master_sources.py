# -*- coding: utf-8 -*-
"""sector_master sources（上游镜像只读适配）单元测试（全 fake，零真库零网络）。"""
from __future__ import annotations

from datetime import datetime

import pytest

from backend.services.theme.sector_master import sources


class FakeCol:
    """find 返回全量 list（忽略过滤/投影）：生产代码必须 Python 侧二次过滤。"""

    def __init__(self, docs=None):
        self.docs = [dict(d) for d in (docs or [])]

    def find(self, q=None, proj=None):
        return [dict(d) for d in self.docs]


class FakeDB:
    def __init__(self, cols=None):
        self._cols = dict(cols or {})

    def __getitem__(self, name):
        return self._cols.setdefault(name, FakeCol())


class BoomCol:
    def find(self, q=None, proj=None):
        raise RuntimeError("db down")


@pytest.fixture(autouse=True)
def _patch_board_index(monkeypatch):
    monkeypatch.setattr("backend.services.jev.jiuyan_board.board_index",
                        lambda db, **kw: ({"sh600001": "存储芯片"}, {}))
    yield


# ── load_tree ──

def _tree_db():
    tree = FakeCol([
        {"_id": "0075", "name": "存储芯片", "level": 1, "batchDate": "2026-12-16",
         "stockN": 1, "stocks": [{"code": "sh600003"}]},
        {"_id": "0057", "name": "存储芯片", "level": 1, "batchDate": "2026-10-25",
         "stockN": 2, "stocks": [{"code": "sh600001"}, {"code": "000002"}]},
        {"_id": "0090", "name": "机器人", "level": 1, "batchDate": "2026-12-16",
         "stocks": [{"code": "sz600100"}]},
    ])
    ai = FakeCol([
        {"_id": "a1", "code": "A001", "name": "存储芯片", "level": 1, "parentCode": ""},
        {"_id": "a2", "code": "A002", "name": "存储颗粒", "level": 2, "parentCode": "A001"},
        {"_id": "a3", "code": "A003", "name": "机器人", "level": "1", "parentCode": ""},
    ])
    return FakeDB({sources.COLLECTION_TREE: tree, sources.COLLECTION_AI_TREE: ai})


def test_load_tree_shapes():
    out = sources.load_tree(_tree_db())
    assert set(out["nodes"]) == {"0057", "0075", "0090"}
    assert out["nodes"]["0057"]["codes"] == {"600001", "000002"}  # 前缀 code 取后 6 位
    assert out["nodes"]["0075"]["stockN"] == 1
    assert out["nodes"]["0090"]["batchDate"] == "2026-12-16"
    assert out["names"] == {"存储芯片": "0075", "机器人": "0090"}  # 同名节点择一：批次最新者
    assert out["duplicates"] == {"存储芯片": [
        {"code": "0057", "n": 2, "batchDate": "2026-10-25", "chosen": False},
        {"code": "0075", "n": 1, "batchDate": "2026-12-16", "chosen": True}]}
    assert out["order"] == ["0057", "0075", "0090"]      # 按 _id 升序；落选节点仍在节点全集里备查
    assert out["batches"]["0075"] == "2026-12-16"
    assert out["latestBatch"] == "2026-12-16"
    assert set(out["aiLevel1"]) == {"存储芯片", "机器人"}  # level=2 不入；字符串 level 兼容
    assert out["aiLevel1"]["存储芯片"] == {"code": "A001", "parentCode": ""}  # AI 树 code 与成分节点不同 → 取 code 最小者
    assert out["errors"] == {}


def test_load_tree_duplicate_pick_rules():
    """同名节点择一：批次最新 → 成分最全 → code 最小；AI 树同名取被选节点。"""
    def node(code, name, batch, n):
        return {"_id": code, "name": name, "batchDate": batch,
                "stocks": [{"code": f"sh{600000 + i:06d}"} for i in range(n)]}

    tree = FakeCol([
        node("0057", "存储芯片", "2026-12-19", 3),   # 与 0075 同批次、成分更多 → 被选
        node("0075", "存储芯片", "2026-12-19", 2),
        node("0090", "机器人", "2026-12-19", 1),     # 与 0091 全同 → code 最小者被选
        node("0091", "机器人", "2026-12-19", 1),
        node("0100", "无批次", None, 3),             # 无批次排在有批次之后
        node("0101", "无批次", "2026-01-01", 1),
        node("0200", "半导体", "2026-12-19", 4),     # 非重名不进 duplicates
    ])
    ai = FakeCol([
        {"code": "0075", "name": "存储芯片", "level": 1, "parentCode": ""},
        {"code": "0057", "name": "存储芯片", "level": 1, "parentCode": ""},
    ])
    out = sources.load_tree(FakeDB({sources.COLLECTION_TREE: tree, sources.COLLECTION_AI_TREE: ai}))
    assert out["names"] == {"存储芯片": "0057", "机器人": "0090", "无批次": "0101", "半导体": "0200"}
    assert set(out["duplicates"]) == {"存储芯片", "机器人", "无批次"}
    assert [(r["code"], r["chosen"]) for r in out["duplicates"]["存储芯片"]] == \
        [("0057", True), ("0075", False)]
    assert out["aiLevel1"]["存储芯片"] == {"code": "0057", "parentCode": ""}


# ── load_kpl_themes ──

def _kpl_db():
    themes = FakeCol([
        {"id": "404", "name": "固态电池概念", "updatedAt": datetime(2026, 12, 15, 8, 30)},
        {"id": "403", "name": "机器人", "updatedAt": datetime(2026, 12, 16, 8, 30)},
    ])
    mappings = FakeCol([
        {"themeId": "403", "stockCode": "sh600100",
         "updatedAt": datetime(2026, 12, 16, 8, 30)},
        {"themeId": "403", "stockCode": "000111",
         "updatedAt": datetime(2026, 12, 16, 8, 30)},
        {"themeId": "404", "stockCode": "sz600003", "updatedAt": "2026-12-17T09:00:00"},
    ])
    return FakeDB({sources.COLLECTION_THEMES: themes,
                   sources.COLLECTION_THEME_MAPPINGS: mappings})


def test_load_kpl_themes():
    out = sources.load_kpl_themes(_kpl_db())
    assert out["themes"]["403"]["codes"] == {"600100", "000111"}
    assert out["themes"]["404"]["codes"] == {"600003"}
    assert out["byName"]["机器人"] == ["403"]
    assert out["byName"]["固态电池"] == ["404"]     # 归一去「概念」后缀
    assert out["refreshedAt"] == "2026-12-17"       # datetime 与 str 双兼容取最大
    assert out["errors"] == {}


# ── load_daban_groups / trading_dates ──

def _action_db():
    return FakeDB({sources.COLLECTION_ACTION: FakeCol([
        {"_id": "2026-12-14:final", "tradingDate": "2026-12-14",
         "fields": [{"name": "大消费", "stocks": [{"code": "sh600009"}]}]},
        {"_id": "2026-12-15:final", "tradingDate": "2026-12-15", "updateKind": "final",
         "fields": [{"name": "机器人", "stocks": [{"code": "sh600100"}]}]},
        {"_id": "2026-12-16:midday", "tradingDate": "2026-12-16", "updateKind": "midday",
         "fields": [{"name": "机器人", "stocks": [{"code": "sh600100"}]}]},
        {"_id": "2026-12-16:final", "tradingDate": "2026-12-16", "updateKind": "final",
         "fields": [{"name": "存储芯片", "stocks": [{"code": "sz600001"}, {"code": "600002"}]}]},
        {"_id": "2026-12-17:final", "tradingDate": "2026-12-17", "updateKind": "final",
         "fields": []},
    ])})


def test_load_daban_groups_final_only_tail_days():
    out = sources.load_daban_groups(_action_db(), days=2)
    assert [r["date"] for r in out] == ["2026-12-16", "2026-12-17"]  # 只取 final、升序、尾 N 档
    assert out[0]["groups"] == {"存储芯片": {"600001", "600002"}}
    assert out[1]["groups"] == {}
    out_all = sources.load_daban_groups(_action_db(), days=10)
    assert [r["date"] for r in out_all] == ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17"]
    out_cut = sources.load_daban_groups(_action_db(), days=10, up_to="2026-12-16")
    assert [r["date"] for r in out_cut] == ["2026-12-14", "2026-12-15", "2026-12-16"]


def test_trading_dates_final_sorted_window():
    assert list(sources.trading_dates(_action_db())) == \
        ["2026-12-14", "2026-12-15", "2026-12-16", "2026-12-17"]
    assert list(sources.trading_dates(_action_db(), start="2026-12-15")) == \
        ["2026-12-15", "2026-12-16", "2026-12-17"]
    assert list(sources.trading_dates(_action_db(), end="2026-12-15")) == \
        ["2026-12-14", "2026-12-15"]
    assert list(sources.trading_dates(_action_db(), start="2026-12-15", end="2026-12-16")) == \
        ["2026-12-15", "2026-12-16"]


# ── load_tag_groups ──

def _pool_db():
    return FakeDB({sources.COLLECTION_DABAN_POOL: FakeCol([
        {"_id": "2026-12-16",
         "items": [{"stock_id": "sh600100", "zt_reason": "机器人、减速器(3)"}],
         "fc_items": [{"stock_id": "sz000002", "plate": "存储芯片、机器人"}],
         "rt_items": [{"stock_id": "sh600001", "quotas": ["存储芯片", "国产算力"]}]},
        {"_id": "2026-12-17",
         "items": [{"stock_id": "sh600100", "zt_reason": ""}]},
    ])})


def test_load_tag_groups_three_sources():
    out = sources.load_tag_groups(_pool_db(), days=10)
    assert [r["date"] for r in out] == ["2026-12-16", "2026-12-17"]
    tags = out[0]["tags"]
    assert tags["机器人"] == {"600100", "000002"}    # zt_reason 与 plate 双源归并
    assert tags["减速器"] == {"600100"}              # 计数括号已去
    assert tags["存储芯片"] == {"000002", "600001"}  # fc 与 rt 双源归并
    assert tags["国产算力"] == {"600001"}
    assert out[1]["tags"] == {}                      # 空标签不入
    out_cut = sources.load_tag_groups(_pool_db(), days=10, up_to="2026-12-16")
    assert [r["date"] for r in out_cut] == ["2026-12-16"]


# ── load_name_universe ──

def _universe_db():
    return FakeDB({
        sources.COLLECTION_SECTOR_NODES: FakeCol([
            {"_id": "2026-12-01:SECTOR_NODES", "tradingDate": "2026-12-01",
             "rows": [{"board": "机器人"}, {"board": "机器人"}],
             "aggExtraRows": [{"board": "大消费"}]},
            {"_id": "2026-12-02:SECTOR_NODES", "tradingDate": "2026-12-02",
             "rows": [{"board": "机器人"}], "aggExtraRows": []},
        ]),
        sources.COLLECTION_AUCTION_LABELS: FakeCol([
            {"_id": "d1", "docKind": "sector", "tradingDate": "2026-12-01", "board": "算力"},
            {"_id": "d2", "docKind": "leader", "tradingDate": "2026-12-01", "board": "不算"},
            {"_id": "d3", "docKind": "sector", "tradingDate": "2026-11-20", "board": "算力"},
        ]),
        sources.COLLECTION_TREE: FakeCol([
            {"_id": "0057", "name": "存储芯片", "stocks": [{"code": "sh600001"}]},
            {"_id": "0075", "name": "存储芯片", "stocks": []},
            {"_id": "0090", "name": "机器人", "stocks": []},
        ]),
        sources.COLLECTION_THEMES: FakeCol([
            {"id": "403", "name": "机器人"},
            {"id": "404", "name": "固态电池概念"},
            {"id": "405", "name": "固态电池"},
        ]),
        sources.COLLECTION_THEME_LEADER_LABELS: FakeCol([
            {"_id": "t1", "docKind": "sector", "tradingDate": "2026-12-02", "board": "算力"},
            {"_id": "t2", "tradingDate": "2026-12-02", "board": "不算"},  # docKind 缺 → 跳过
        ]),
        sources.COLLECTION_ACTION: FakeCol([
            {"_id": "2026-12-01:final", "tradingDate": "2026-12-01", "updateKind": "final",
             "fields": [{"name": "机器人", "stocks": []}, {"name": "公告"}]},
            {"_id": "2026-12-01:midday", "tradingDate": "2026-12-01", "updateKind": "midday",
             "fields": [{"name": "中盘名"}]},
        ]),
    })


def test_load_name_universe_counts(monkeypatch):
    monkeypatch.setattr("backend.services.jev.jiuyan_board.board_index",
                        lambda db, **kw: ({"sh600001": "存储芯片", "sz000002": "大消费",
                                     "sz000003": "算力"}, {}))
    out = sources.load_name_universe(_universe_db(), since="2026-12-01", days=20)
    names = out["names"]
    assert names["机器人"]["systems"] == {"close_node": 2, "tree": 1,
                                         "kpl_theme": 1, "label_group": 1}
    assert names["机器人"]["dates"] == ["2026-12-01", "2026-12-02"]
    assert names["机器人"]["raw"] == "机器人"
    assert names["存储芯片"]["systems"] == {"tree": 1, "coarse_root": 1}  # 同名树节点只算一个名字
    assert names["存储芯片"]["dates"] == []  # 无日期体系 dates 为空
    assert names["大消费"]["systems"] == {"close_node": 1, "coarse_root": 1}
    assert names["算力"]["systems"] == {"auction_leader": 1, "theme_leader": 1,
                                       "coarse_root": 1}
    assert names["算力"]["dates"] == ["2026-12-01", "2026-12-02"]
    assert names["固态电池"]["systems"] == {"kpl_theme": 2}
    assert names["固态电池"]["raw"] == "固态电池"  # 同票数取字典序最小原始写法
    assert names["公告"]["systems"] == {"label_group": 1}
    assert "不算" not in names and "中盘名" not in names
    assert out["errors"] == {}


def test_load_name_universe_days_window(monkeypatch):
    monkeypatch.setattr("backend.services.jev.jiuyan_board.board_index",
                        lambda db, **kw: ({"sz000002": "大消费"}, {}))
    out = sources.load_name_universe(_universe_db(), since="2026-12-01", days=1)
    names = out["names"]
    # 窗口仅含 12-02：close_node 机器人 只计 12-02；label_group（12-01）出局
    assert names["机器人"]["systems"]["close_node"] == 1
    assert "label_group" not in names["机器人"]["systems"]
    assert names["公告"]["systems"] == {}
    assert names["存储芯片"]["systems"]["tree"] == 1  # 无日期体系不受窗口影响
    assert names["大消费"]["systems"] == {"coarse_root": 1}


def test_load_name_universe_since_filter():
    out = sources.load_name_universe(_universe_db(), since="2026-12-02", days=20)
    assert "auction_leader" not in out["names"]["算力"]["systems"]
    assert out["names"]["算力"]["systems"]["theme_leader"] == 1
    # 大消费只出现在 12-01，since 之后无 dated 计数（补丁也无该粗桶名）
    assert "close_node" not in out["names"].get("大消费", {}).get("systems", {})
    assert out["names"]["机器人"]["systems"]["close_node"] == 1


def test_load_name_universe_board_index_readonly(monkeypatch):
    """名字全集扫描只读：board_index 调用显式 allow_lazy=False（当日无档不触发懒构建）。"""
    seen: list[dict] = []

    def _stub(db, **kw):
        seen.append(dict(kw))
        return ({"sh600001": "存储芯片"}, {})

    monkeypatch.setattr("backend.services.jev.jiuyan_board.board_index", _stub)
    sources.load_name_universe(_universe_db(), since="2026-12-01", days=20)
    assert seen == [{"allow_lazy": False}]


# ── load_plate_names ──

def _bidding_db():
    return FakeDB({sources.COLLECTION_BIDDING_RAW: FakeCol([
        {"_id": "2026-12-17", "rows": {
            "sh600100": {"plate": "机器人、减速器(2)"},
            "sz000002": {"plate": "机器人概念"},
        }},
        {"_id": "2026-12-16", "rows": {
            "sh600001": {"plate": "存储芯片/国产算力"},
        }},
        {"_id": "2026-12-15", "rows": {}},
    ])})


def test_load_plate_names_split_and_window():
    out = sources.load_plate_names(_bidding_db(), days=10)
    names = out["names"]
    assert names["机器人"] == {"raw": "机器人", "count": 1}  # 同档两原始词归一同名计 1 档
    assert names["减速器"]["count"] == 1
    assert names["存储芯片"]["count"] == 1
    assert names["国产算力"]["count"] == 1
    out_cut = sources.load_plate_names(_bidding_db(), days=1, up_to="2026-12-17")
    assert set(out_cut["names"]) == {"机器人", "减速器"}
    out_up = sources.load_plate_names(_bidding_db(), days=10, up_to="2026-12-16")
    assert set(out_up["names"]) == {"存储芯片", "国产算力"}


# ── 读异常结构化降级 ──

def test_read_error_structured_degradation(monkeypatch):
    monkeypatch.setattr("backend.services.jev.jiuyan_board.board_index",
                        lambda db, **kw: ({}, {}))
    db = FakeDB({
        sources.COLLECTION_TREE: BoomCol(),
        sources.COLLECTION_THEMES: BoomCol(),
        sources.COLLECTION_ACTION: BoomCol(),
        sources.COLLECTION_DABAN_POOL: BoomCol(),
        sources.COLLECTION_SECTOR_NODES: BoomCol(),
        sources.COLLECTION_BIDDING_RAW: BoomCol(),
    })
    tree = sources.load_tree(db)
    assert tree["nodes"] == {}
    assert tree["errors"][sources.COLLECTION_TREE] == "RuntimeError"
    kpl = sources.load_kpl_themes(db)
    assert kpl["themes"] == {} and kpl["refreshedAt"] is None
    assert kpl["errors"][sources.COLLECTION_THEMES] == "RuntimeError"
    groups = sources.load_daban_groups(db, days=5)
    assert list(groups) == []
    assert groups.errors[sources.COLLECTION_ACTION] == "RuntimeError"
    tags = sources.load_tag_groups(db, days=5)
    assert list(tags) == []
    assert tags.errors[sources.COLLECTION_DABAN_POOL] == "RuntimeError"
    days = sources.trading_dates(db)
    assert list(days) == []
    assert days.errors[sources.COLLECTION_ACTION] == "RuntimeError"
    uni = sources.load_name_universe(db, since="2026-12-01")
    assert uni["names"] == {} and uni["errors"]
    plates = sources.load_plate_names(db, days=5)
    assert plates["names"] == {}
    assert plates["errors"][sources.COLLECTION_BIDDING_RAW] == "RuntimeError"
