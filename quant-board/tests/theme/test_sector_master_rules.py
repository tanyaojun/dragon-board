# -*- coding: utf-8 -*-
"""sector_master_rules（板块主数据纯函数层）单元测试（全 fake，零 I/O）。"""
from __future__ import annotations

import hashlib

import pytest

from backend.analysis.theme.sector_master_rules import (
    bigram_similarity,
    code6,
    display_name,
    entity_members,
    member_diff_ratio,
    normalize_name,
    primary_attribution,
    snapshot_digest,
    stale_tree_nodes,
)


# ── normalize_name ──

def test_normalize_name_strip_and_empty():
    assert normalize_name("  半导体 ") == "半导体"
    assert normalize_name("") == ""
    assert normalize_name(None) == ""
    assert normalize_name("   ") == ""


def test_normalize_name_trailing_count_paren():
    assert normalize_name("半导体(3)") == "半导体"
    assert normalize_name("半导体（3）") == "半导体"
    assert normalize_name("机器人(12)") == "机器人"


def test_normalize_name_fullwidth_paren_converted():
    assert normalize_name("光刻机（胶）") == "光刻机(胶)"
    assert normalize_name("光刻机(胶)") == "光刻机(胶)"
    assert normalize_name("机器人（东风）") == "机器人(东风)"


def test_normalize_name_suffix_strip():
    assert normalize_name("固态电池概念") == "固态电池"
    assert normalize_name("寒潮概念板块") == "寒潮"
    assert normalize_name("存储芯片板块") == "存储芯片"
    assert normalize_name("半导体概念板块") == "半导体"


def test_normalize_name_suffix_not_stripped_to_empty():
    assert normalize_name("概念") == "概念"
    assert normalize_name("板块") == "板块"
    assert normalize_name("概念板块") == "概念"  # 最长后缀留空不生效，逐级落到「板块」


def test_normalize_name_no_case_folding():
    assert normalize_name("PCB") == "PCB"
    assert normalize_name("pcb") == "pcb"


# ── code6 ──

def test_code6_variants():
    assert code6("sh600000") == "600000"
    assert code6("sz000001") == "000001"
    assert code6("000001") == "000001"
    assert code6(600000) == "600000"
    assert code6("") == ""
    assert code6(None) == ""


# ── member_diff_ratio ──

def test_member_diff_ratio():
    assert member_diff_ratio(set(), set()) is None
    assert member_diff_ratio({1, 2, 3, 4, 5}, {1, 2, 3}) == pytest.approx(0.4)
    assert member_diff_ratio({1}, set()) == 1.0
    assert member_diff_ratio({1, 2}, {1, 2}) == 0.0


# ── bigram_similarity ──

def test_bigram_similarity():
    assert bigram_similarity("半导体", "半导体") == 1.0
    assert bigram_similarity("AB", "AB") == 1.0
    assert bigram_similarity("ABC", "ABD") == pytest.approx(1 / 3)
    assert bigram_similarity("ABC", "XYZ") == 0.0
    assert bigram_similarity("A", "A") == 1.0
    assert bigram_similarity("A", "B") == 0.0
    assert bigram_similarity("", "") == 1.0


# ── display_name ──

def _entity(sid: str, name: str, etype: str, parents=None) -> dict:
    return {"_id": sid, "name": name, "type": etype, "parents": list(parents or [])}


def test_display_name_variants():
    by_id = {
        "sm-0001": _entity("sm-0001", "存储芯片", "industry", ["sm-0002", "sm-0009"]),
        "sm-0002": _entity("sm-0002", "存储", "coarse"),
        "sm-0003": _entity("sm-0003", "大存储", "coarse"),
        "sm-0004": _entity("sm-0004", "孤儿产业", "industry", ["sm-9999"]),
        "sm-0005": _entity("sm-0005", "普通产业", "industry", ["sm-0004"]),
        "sm-0006": _entity("sm-0006", "机器人概念", "concept", ["sm-0002"]),
    }
    assert display_name(by_id["sm-0002"], by_id) == "存储"        # coarse 取自身名
    assert display_name(by_id["sm-0001"], by_id) == "存储"        # industry 有 coarse 父
    assert display_name(by_id["sm-0004"], by_id) == "孤儿产业"    # 父引用缺失取自身名
    assert display_name(by_id["sm-0005"], by_id) == "普通产业"    # 父非 coarse 取自身名
    assert display_name(by_id["sm-0006"], by_id) == "机器人概念"  # 非 industry 不取父


def test_display_name_multiple_coarse_parents_smallest_id():
    by_id = {
        "sm-0001": _entity("sm-0001", "AI", "industry", ["sm-0010", "sm-0002"]),
        "sm-0002": _entity("sm-0002", "硬件桶", "coarse"),
        "sm-0010": _entity("sm-0010", "算力桶", "coarse"),
    }
    assert display_name(by_id["sm-0001"], by_id) == "硬件桶"  # sm-0002 字典序最小


# ── primary_attribution ──

def test_primary_attribution_first_node_wins_and_skips_unmapped():
    by_id = {
        "sm-0001": _entity("sm-0001", "存储芯片", "industry"),
        "sm-0002": _entity("sm-0002", "存储", "coarse"),
    }
    ordered = [("0057", {"600001", "600002"}), ("0075", {"600002", "600003"}),
               ("0090", {"600100"})]
    node_entity = {"0057": "sm-0001", "0075": "sm-0002"}  # 0090 无主实体 → 跳过
    out = primary_attribution(ordered, node_entity, by_id)
    assert out == {"600001": "存储芯片", "600002": "存储芯片", "600003": "存储"}


# ── entity_members ──

def _tree_nodes() -> dict:
    return {"0057": {"codes": {"600001", "600002"}, "batchDate": "2026-12-16"},
            "0075": {"codes": {"600003"}, "batchDate": "2026-12-02"},
            "0090": {"codes": {"600100"}, "batchDate": None}}


def test_entity_members_tree_node():
    out = entity_members("tree_node", node_codes=["0057", "9999"], theme_ids=[],
                         tag_names=[], window_days=30, tree_nodes=_tree_nodes(),
                         kpl_themes={}, tag_counts={})
    assert out["codes"] == {"600001", "600002"}
    assert out["confidence"] == "strong"
    assert out["basisDate"] == "2026-12-16"
    assert out["missing"] == ["9999"]


def test_entity_members_children_union_min_batch():
    out = entity_members("children_union", node_codes=["0057", "0075", "0090"],
                         theme_ids=[], tag_names=[], window_days=30,
                         tree_nodes=_tree_nodes(), kpl_themes={}, tag_counts={})
    assert out["codes"] == {"600001", "600002", "600003", "600100"}
    assert out["confidence"] == "strong"
    assert out["basisDate"] == "2026-12-02"  # 各节点批次最小值；无批次节点不参与


def test_entity_members_kpl_theme():
    themes = {"403": {"codes": {"600100", "000111"}}}
    out = entity_members("kpl_theme", node_codes=[], theme_ids=["403", "888"],
                         tag_names=[], window_days=30, tree_nodes={}, kpl_themes=themes,
                         tag_counts={})
    assert out["codes"] == {"600100", "000111"}
    assert out["confidence"] == "strong"
    assert out["basisDate"] is None
    assert out["missing"] == ["888"]


def test_entity_members_tag_cooccurrence():
    counts = {"机器人": {"600100": 3, "600003": 0}, "减速器": {"600002": 1}}
    out = entity_members("tag_cooccurrence", node_codes=[], theme_ids=[],
                         tag_names=["机器人", "减速器", "幽灵标签"], window_days=60,
                         tree_nodes={}, kpl_themes={}, tag_counts=counts)
    assert out["codes"] == {"600100", "600002"}  # 出现日数 0 不入；缺标签不算 missing
    assert out["confidence"] == "weak"
    assert out["basisDate"] is None
    assert out["missing"] == []


def test_entity_members_none_and_unknown_policy():
    for policy in ("none", "未知策略", ""):
        out = entity_members(policy, node_codes=["0057"], theme_ids=["403"],
                             tag_names=["机器人"], window_days=30,
                             tree_nodes=_tree_nodes(),
                             kpl_themes={"403": {"codes": {"600100"}}},
                             tag_counts={"机器人": {"600100": 1}})
        assert out == {"codes": set(), "confidence": "none",
                       "basisDate": None, "missing": []}


# ── snapshot_digest ──

def test_snapshot_digest_stable_and_order_insensitive():
    a = {"sm-0001": {"codes": ["600002", "600001"]}, "sm-0002": {"codes": ["600100"]}}
    b = {"sm-0002": {"codes": ["600100"]}, "sm-0001": {"codes": ["600001", "600002"]}}
    assert snapshot_digest(a) == snapshot_digest(b)
    assert len(snapshot_digest(a)) == 16
    assert snapshot_digest({}) == snapshot_digest({})
    assert snapshot_digest(a) != snapshot_digest({"sm-0001": {"codes": ["600001"]}})


def test_snapshot_digest_known_value():
    expect = hashlib.sha1("sm-0001:600001\n".encode("utf-8")).hexdigest()[:16]
    assert snapshot_digest({"sm-0001": {"codes": ["600001"]}}) == expect


# ── stale_tree_nodes ──

_AXIS = ["2026-12-01", "2026-12-02", "2026-12-03", "2026-12-04", "2026-12-05",
         "2026-12-08", "2026-12-09", "2026-12-10", "2026-12-11", "2026-12-12",
         "2026-12-15", "2026-12-16", "2026-12-17", "2026-12-18", "2026-12-19"]


def test_stale_tree_nodes_axis_available():
    batches = {"0100": "2026-12-16",  # (12-16, 12-19] 3 天 → 未超阈值不返回
               "0101": "2026-12-10",  # 7 天 → 边界内不返回
               "0102": "2026-12-09",  # 8 天 → 落后
               "0103": "2026-11-20",  # 早于轴 → 全轴 15 天 → 落后
               "0104": "2026-12-14",  # 非交易日不在轴上 → 自 12-15 起算 5 天 → 不返回
               "0105": None,          # 批次缺 → ageDays None 照常返回
               "0106": "2026-12-22"}  # 晚于 as_of → age 0 不返回
    out = stale_tree_nodes(batches, _AXIS, "2026-12-19", max_days=7)
    got = {r["code"]: r for r in out}
    assert "0100" not in got and "0101" not in got
    assert "0104" not in got and "0106" not in got
    assert got["0102"]["ageDays"] == 8
    assert got["0103"]["ageDays"] == 15
    assert got["0105"]["ageDays"] is None and got["0105"]["batchDate"] is None
    assert [r["code"] for r in out] == ["0102", "0103", "0105"]


def test_stale_tree_nodes_axis_empty_all_unverifiable():
    out = stale_tree_nodes({"0100": "2026-12-16", "0101": None}, [], "2026-12-19")
    assert out == [{"code": "0100", "batchDate": "2026-12-16", "ageDays": None},
                   {"code": "0101", "batchDate": None, "ageDays": None}]


def test_stale_tree_nodes_as_of_truncates_axis():
    assert stale_tree_nodes({"0100": "2026-12-16"}, _AXIS, "2026-12-17", max_days=1) == []
    out = stale_tree_nodes({"0100": "2026-12-12"}, _AXIS, "2026-12-17", max_days=1)
    assert out == [{"code": "0100", "batchDate": "2026-12-12", "ageDays": 3}]


# ── 复核补充：节点 → 实体归属 ──

def test_resolve_node_entities_parent_child_not_conflict():
    from backend.analysis.theme import sector_master_rules as rules

    entities = {
        "sm-0001": {"_id": "sm-0001", "type": "industry", "parents": ["sm-0002"]},
        "sm-0002": {"_id": "sm-0002", "type": "coarse", "parents": []},
        "sm-0003": {"_id": "sm-0003", "type": "industry", "parents": []},
        "sm-0004": {"_id": "sm-0004", "type": "coarse", "parents": []},
    }
    # 子节点被产业实体与其 coarse 父实体同时引用：取父实体，不算冲突
    node_entity, conflicts = rules.resolve_node_entities({"0057": {"sm-0001", "sm-0002"}}, entities)
    assert node_entity == {"0057": "sm-0002"} and conflicts == []
    # 无父子关系的多归属：取 sectorId 字典序最小者并记冲突
    node_entity, conflicts = rules.resolve_node_entities(
        {"0075": {"sm-0003", "sm-0004"}, "0090": {"sm-0003"}}, entities)
    assert node_entity == {"0075": "sm-0003", "0090": "sm-0003"}
    assert conflicts == [{"nodeCode": "0075", "sectorIds": ["sm-0003", "sm-0004"]}]
    # 互为父节点的环：全部保留并记冲突
    cyc = {"sm-0001": {"type": "coarse", "parents": ["sm-0002"]},
           "sm-0002": {"type": "coarse", "parents": ["sm-0001"]}}
    node_entity, conflicts = rules.resolve_node_entities({"0001": {"sm-0001", "sm-0002"}}, cyc)
    assert conflicts == [{"nodeCode": "0001", "sectorIds": ["sm-0001", "sm-0002"]}]
    assert rules.resolve_node_entities({}, entities) == ({}, [])


# ── 同名产业树节点择一 ──

def test_pick_node_per_name_order():
    from backend.analysis.theme import sector_master_rules as rules

    def node(name, batch, n):
        return {"name": name, "codes": {f"{i:06d}" for i in range(n)}, "batchDate": batch}

    nodes = {
        "a": node("存储芯片", "2026-12-16", 9), "b": node("存储芯片", "2026-12-19", 2),  # 批次最新优先
        "c": node("机器人", "2026-12-19", 5), "d": node("机器人", "2026-12-19", 7),      # 同批次取成分多者
        "e": node("固态电池", "2026-12-19", 3), "f": node("固态电池", "2026-12-19", 3),   # 全同取 code 最小者
        "g": node("磷化铟", None, 9), "h": node("磷化铟", "2026-01-01", 1),               # 无批次排在有批次之后
        "i": node("半导体", "2026-12-19", 4),                                           # 非重名不进 dropped
        "j": node("", "2026-12-19", 1),                                                 # 空名忽略
    }
    chosen, dropped = rules.pick_node_per_name(nodes)
    assert chosen == {"存储芯片": "b", "机器人": "d", "固态电池": "e", "磷化铟": "h", "半导体": "i"}
    assert dropped == {"存储芯片": ["a"], "机器人": ["c"], "固态电池": ["f"], "磷化铟": ["g"]}
    assert rules.pick_node_per_name({}) == ({}, {})
    # 归一后同名（仅后缀不同）也是重名，同样只留一个
    chosen2, dropped2 = rules.pick_node_per_name(
        {"x": node("固态电池", "2026-12-19", 2), "y": node("固态电池概念", "2026-12-19", 4)})
    assert chosen2 == {"固态电池": "y"} and dropped2 == {"固态电池": ["x"]}
