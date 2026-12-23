# -*- coding: utf-8 -*-
"""竞价龙头板块映射测试（2026-11-13 用户裁决二次修订：T−1 涨停分组；零网络零 jev）。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.analysis.hotlist import auction_board_map as ABM

DATE = "2026-11-13"
PREV = "2026-11-12"


class FakeCol:
    def __init__(self, docs=None):
        self.docs = docs or {}

    def find(self, query=None, projection=None):
        return list(self.docs.values())

    def find_one(self, query=None, projection=None):
        d = self.docs.get((query or {}).get("_id"))
        return dict(d) if d else None


class FakeDb:
    def __init__(self):
        self.cols = {}

    def __getitem__(self, name):
        return self.cols.setdefault(name, FakeCol())

    def __setitem__(self, name, col):
        self.cols[name] = col


def _ctx(groups, prev=PREV):
    """groups: {组名: [codes]}；prev=None 模拟 T−1 final 缺席。"""
    db = FakeDb()
    if prev is not None:
        db["jiuyan_action"] = FakeCol({
            f"{prev}:final": {"_id": f"{prev}:final",
                              "fields": [{"name": n, "stocks": [{"code": c} for c in cs]}
                                         for n, cs in groups.items()]}})
    return ABM.load_board_context(db, prev)


def test_single_t1_group_wins():
    ctx = _ctx({"光伏": ["603366"], "机器人": ["603135"]})
    r = ABM.resolve_leader_board(ctx, "603366", "光伏")
    assert r["board"] == "光伏" and r["boardSource"] == "jiuyan_action_t1"
    assert r["pickedBy"] == "t1_group" and r["t1Final"] is True
    assert r["candidates"] == [{"name": "光伏", "n": 1}]


def test_primary_hint_wins_over_t1_groups():
    """主来源线索锚直取（2026-12-23 裁决）：与分组异名 → 线索名 primary_hint；
    线索名与分组名归一相等 → 同名互认记 T−1 分组口径（证据层同口径）。"""
    ctx = _ctx({"大消费": ["601188", "600327", "002086"], "冰雪经济": ["601188"]})
    r = ABM.resolve_leader_board(ctx, "601188", "冰雪产业")
    assert r["board"] == "冰雪产业" and r["boardSource"] == "primary_hint"
    assert r["pickedBy"] == "primary_hint"
    assert [c["name"] for c in r["candidates"]] == ["大消费", "冰雪经济"]
    ctx2 = _ctx({"机器人": ["603135"], "大消费": ["603135"]})
    r2 = ABM.resolve_leader_board(ctx2, "603135", "机器人")
    assert r2["board"] == "机器人" and r2["boardSource"] == "jiuyan_action_t1"
    assert r2["pickedBy"] == "t1_group"
    # 同名互认按归一相等（后缀剥除后互认，非精确等串）
    r3 = ABM.resolve_leader_board(ctx2, "603135", "机器人概念")
    assert r3["board"] == "机器人" and r3["pickedBy"] == "t1_group"


def test_group_size_desc_then_name_tiebreak():
    """线索缺位时分组定板：分组成员数降序（主战场）→ 组名升序兜底。"""
    ctx = _ctx({"大消费": ["002086", "600327", "601188"], "医疗医药": ["002086"]})
    r = ABM.resolve_leader_board(ctx, "002086", None)
    assert r["board"] == "大消费" and r["pickedBy"] == "group_size"
    ctx2 = _ctx({"B组": ["002086"], "A组": ["002086"]})
    r2 = ABM.resolve_leader_board(ctx2, "002086", None)
    assert r2["board"] == "A组" and r2["pickedBy"] == "group_size"   # 组名升序兜底


def test_primary_hint_no_group():
    """线索在场但不在 T−1 分组 → 线索直取 primary_hint；线索缺位 + 不在分组
    + kpl 未给 → 归属为空（fail-visible 不伪造）。"""
    ctx = _ctx({"光伏": ["603366"]})
    r = ABM.resolve_leader_board(ctx, "002172", "羊年")
    assert r["board"] == "羊年" and r["boardSource"] == "primary_hint"
    assert r["pickedBy"] == "primary_hint" and r["candidates"] == []
    r2 = ABM.resolve_leader_board(ctx, "002172", None)
    assert r2["board"] is None and r2["boardSource"] == "push_concept"


def test_t1_final_missing_fail_visible():
    ctx = _ctx({"光伏": ["603366"]}, prev=None)
    assert ctx["t1Final"] is False
    # 线索在场 → 线索直取；T−1 final 缺席由 t1Final 结构化披露
    r = ABM.resolve_leader_board(ctx, "603366", "光伏")
    assert r["board"] == "光伏" and r["boardSource"] == "primary_hint"
    assert r["pickedBy"] == "primary_hint" and r["t1Final"] is False
    # 线索缺位 + final 缺席 → 归属为空留痕
    r2 = ABM.resolve_leader_board(ctx, "603366", None)
    assert r2["board"] is None and r2["pickedBy"] == "t1_final_missing"

# ── vA8：KPL 题材库兜底（预登记 auction-leader-vA8-kpl-theme-fallback-preregistration-20261202）──

def _lib(themes_by_code, members=None, updated="2026-11-13 00:30:00"):
    return {"ok": True, "updatedAt": updated, "stockThemes": themes_by_code,
            "themeMembers": members or {}, "reason": None}


def test_kpl_primary_four_levels_in_order():
    lib = _lib({"600001": ["稀土永磁", "涨价概念"]},
               members={"稀土永磁": 10, "涨价概念": 300})
    # ① 同日 KPL 主板块标签（试盘行 bk_name 首段）∈映射题材
    k = ABM.build_kpl_context(library=lib, labels={"600001": "涨价概念、其他"})
    r = ABM.resolve_kpl_primary(k, "600001")
    assert r["board"] == "涨价概念" and r["pickedBy"] == ABM.KPL_PICK_SAME_DAY
    # ② 题材名出现在文本（成员数更大者凭文本命中胜出）；无同日标签干扰
    r2 = ABM.resolve_kpl_primary(ABM.build_kpl_context(library=lib), "600001",
                                 text="生物制造规划发布；稀土永磁出口链异动")
    assert r2["board"] == "稀土永磁" and r2["pickedBy"] == ABM.KPL_PICK_TEXT
    # ③ 活跃题材：昨日涨停分组名（归一相等）
    k3 = ABM.build_kpl_context(library=lib, t1_names=("稀土永磁",))
    r3 = ABM.resolve_kpl_primary(k3, "600001")
    assert r3["board"] == "稀土永磁" and r3["pickedBy"] == ABM.KPL_PICK_ACTIVE
    # ③ 近 3 日题材新闻标签（归一后「涨价概念」=「涨价」）
    k3b = ABM.build_kpl_context(library=lib, kwords=("涨价",))
    assert ABM.resolve_kpl_primary(k3b, "600001")["pickedBy"] == ABM.KPL_PICK_ACTIVE
    # ④ 细分优先（成员数升序）
    r4 = ABM.resolve_kpl_primary(ABM.build_kpl_context(library=lib), "600001")
    assert r4["board"] == "稀土永磁" and r4["pickedBy"] == ABM.KPL_PICK_SMALLEST


def test_kpl_primary_smallest_tie_breaks_by_name():
    lib = _lib({"600001": ["稀土永磁", "涨价概念"]},
               members={"稀土永磁": 5, "涨价概念": 5})
    r = ABM.resolve_kpl_primary(ABM.build_kpl_context(library=lib), "600001")
    assert r["board"] == "涨价概念"          # 同成员数 → 名称升序


def test_kpl_primary_normalization_no_cross_match():
    """归一相等才互认：机器人 ≠ 人形机器人（禁子串/语义推断）。"""
    lib = _lib({"600002": ["人形机器人"]}, members={"人形机器人": 5})
    k = ABM.build_kpl_context(library=lib, t1_names=("机器人",))
    r = ABM.resolve_kpl_primary(k, "600002")
    assert r["board"] == "人形机器人" and r["pickedBy"] == ABM.KPL_PICK_SMALLEST


def test_kpl_resolve_leader_board_precedence():
    k = ABM.build_kpl_context(
        library=_lib({"603135": ["稀土永磁"]}, members={"稀土永磁": 1}))
    # T−1 分组命中 → 不走 KPL
    r = ABM.resolve_leader_board(_ctx({"机器人": ["603135"]}), "603135", "机器人", kpl=k)
    assert r["boardSource"] == "jiuyan_action_t1" and r["board"] == "机器人"
    # 来源线索在场 → 线索直取 primary_hint，不走 KPL
    r2 = ABM.resolve_leader_board(_ctx({}, prev=None), "603135", "算力概念", kpl=k)
    assert r2["boardSource"] == "primary_hint" and r2["board"] == "算力概念"
    # 线索为空 + 分组未命中 → KPL 兜底
    r3 = ABM.resolve_leader_board(_ctx({}, prev=None), "603135", None, kpl=k)
    assert r3["board"] == "稀土永磁" and r3["boardSource"] == "kpl_theme"
    assert r3["pickedBy"] == "kpl_theme_fallback"
    assert r3["kplPickedBy"] == "kpl_smallest" and r3["kplState"] == "ok"
    assert r3["candidates"] == [{"name": "稀土永磁", "n": 1}]
    # 题材库不可用 → 归属为空 + kplState 留痕（不伪造映射）
    r4 = ABM.resolve_leader_board(
        _ctx({}, prev=None), "603135", None,
        kpl=ABM.build_kpl_context(library={"ok": False, "reason": "no_theme_mapping"}))
    assert r4["board"] is None and r4["boardSource"] == "kpl_theme"
    assert r4["pickedBy"] == "kpl_unresolved" and r4["kplState"] == "no_theme_mapping"
    assert r4["candidates"] == []
    # 映射无该股 → 归属为空 + no_mapping
    r5 = ABM.resolve_leader_board(_ctx({}, prev=None), "999999", None, kpl=k)
    assert r5["board"] is None and r5["kplState"] == "no_mapping"


def test_kpl_context_library_unavailable_keeps_state():
    k = ABM.build_kpl_context(library={"ok": False, "reason": "read_error:OSError"},
                              t1_names=("机器人",))
    assert k["ok"] is False and k["state"] == "read_error:OSError"
    assert k["stockThemes"] == {} and k["updatedAt"] == ""
