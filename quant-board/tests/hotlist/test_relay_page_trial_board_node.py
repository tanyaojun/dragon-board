# -*- coding: utf-8 -*-
"""relay_page 板块列表【节点】列 T-1 口径 + 竞价试盘个股【板块】列静态守卫（零浏览器零网络）。

钉住三件事：
1. 昨节点＝T-1 板块情绪节点：选中日档案在场→row.prevNode（T-1 定档值）；回退档
   （served<requested）→row.node 本身即最近可得 T-1。禁拿档案当日节点冒充昨节点
   （2026-11-26 用户裁决：原实现取最近档案 row.node，历史日/盘后显示当日节点）。
2. 竞价试盘板块列表新增【节点】列：与连板行情同口径同源（lbPrevNodeOf 单实现）。
3. 竞价试盘个股（成分股）列表新增【板块】列（板块归属数据 AT.codeBoards，纯展示）。
"""
from __future__ import annotations

import pytest


@pytest.fixture(scope="module")
def html(relay_html: str, relay_js: str) -> str:
    return relay_html + "\n" + relay_js


def test_prev_node_resolver_t1_semantics(html):
    assert "function lbPrevNodeOf(" in html, "T-1 节点解析单实现（连板行情/竞价试盘共用）"
    fn_start = html.index("function lbPrevNodeOf(")
    fn = html[fn_start:html.index("}", html.index("{", fn_start)) + 1]
    assert "nr.prevNode" in fn, "档案在场→prevNode（T-1 定档值）"
    assert "fb ? nr.node : nr.prevNode" in fn, "回退档→node 本身即最近可得 T-1"


def test_lianban_board_node_uses_prev_node(html):
    assert "const pNode = lbPrevNodeOf(nr, LB.nodesFb);" in html, \
        "连板行情昨节点走 T-1 解析"
    body = html[html.index("function lbRenderBoards("):html.index("function lbSelectAt(")]
    assert "NODE_BADGE[pNode]" in body, "昨节点徽章渲染 T-1 值"
    assert "NODE_BADGE[nr.node]" not in body, "禁拿档案当日节点冒充昨节点"
    assert "ynode: pNode ? (NODE_ORD[pNode]" in body, "昨节点排序键同为 T-1 值"


def test_trial_board_table_has_node_column(html):
    assert "lbThSort('节点', 'node', AT.boardSort, 'atBoardSortBy'" in html, \
        "竞价试盘板块列表【节点】列"
    assert "function atNodeCellHtml(" in html
    fn_start = html.index("function atNodeCellHtml(")
    fn = html[fn_start:html.index("}", html.index("{", fn_start)) + 1]
    assert "lbPrevNodeOf(nr, AT.nodesFb)" in fn, "与连板行情同口径同源"
    assert "AT.nodesRows[row.board] = row;" in html, "sector-nodes 读口单源取数"
    assert "昨日（T-1）节点不可考" in fn, "prevNode 缺 fail-visible 显 --"
    assert "当日板块节点池无该板块" in fn, "板块池无该板块显 -- 不伪装"


def test_trial_stock_table_has_board_column(html):
    assert "lbThSort('板块', 'board', AT.stockSort, 'atStockSortBy'" in html, \
        "竞价试盘个股列表【板块】列"
    assert "boardStr: (AT.codeBoards[r.code6] || []).join('·')" in html, \
        "板块归属取 AT.codeBoards 多归属并集"
    assert "skey === 'board' ? String(a.boardStr || '')" in html, "板块列排序键"
    assert "r.boardStr ? esc(r.boardStr) : '--'" in html, "未分板块显 -- 不伪装"
