# -*- coding: utf-8 -*-
"""页面板块逻辑防回潮守卫：客户端二次推导退役后不得回流（合同 §10.6/§10.7-6）。"""
from __future__ import annotations

from pathlib import Path

_RELAY_JS = Path(__file__).resolve().parents[2] / "backend" / "relay_page" / "static" / "js"


def _js(name: str) -> str:
    return (_RELAY_JS / name).read_text(encoding="utf-8")


def test_lianban_no_fuzzy_stem_matching():
    """连板页不得自造泛词干模糊匹配（经济↔产业类后缀扩展退役；跨 API 关联按 sectorId）。"""
    src = _js("lianban.js")
    assert "GENERIC" not in src, "泛词干模糊匹配已退役，不得回流"
    assert "lbNameKeys" in src   # KPL plate 匹配桥保留（单键精确）


def test_kpl_trial_no_alias_lookup_and_consumes_server_flags():
    """试盘页板块名归一由读口后端单源（客户端不得再查 aliasMap 表）；
    事件桶与多归属消费读口字段（isEventBucket / boardsAll）；展示归属消费
    boardDisplay（韭研分组名 > 链顶实体，每股一行一板块，多归属悬停披露）。"""
    src = _js("kpl-trial.js")
    assert "aliasMap" not in src, "客户端别名查表已退役，不得回流"
    assert "isEventBucket" in src and "boardsAll" in src
    assert "boardDisplay" in src


def test_leaders_tl_no_local_pseudo_vocab_primary():
    """题材龙头页泛板块判定以读口 isEventBucket 字段优先。"""
    src = _js("leaders-tl.js")
    assert "isEventBucket" in src


def test_reviews_board_single_source():
    """复盘页板块名只读归一后的 board（boardName 双源兜底退役）。"""
    src = _js("reviews.js")
    assert "boardName" not in src, "boardName 双源兜底已退役，不得回流"
