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
    fn = html[html.index("function atNodeCellHtml("):html.index("function frzPin(")]
    assert "lbPrevNodeOf(nr, AT.nodesFb)" in fn, "与连板行情同口径同源"
    assert "AT.nodesRows[row.board] = row;" in html, "sector-nodes 读口单源取数"
    assert "昨日（T-1）节点不可考" in fn, "prevNode 缺 fail-visible 显 --"
    assert "当日板块节点池无该板块" in fn, "板块池无该板块显 -- 不伪装"


def test_node_archive_request_contract_dated(html):
    """节点档请求合同：试盘/连板 sector-nodes 请求恒带选中日 date（空输入归一今天）。

    不带 date 时读口取「最新档」且无 dateFallback 标记，lbPrevNodeOf 走 prevNode
    分支取到 T-2 档期；恒带 date 后选中日档缺由读口回退标记触发 fb → 取档内
    node（真 T-1）。回退判定另以 served≠requested 守卫兜底，不依赖读口标记。
    """
    trial = html[html.index("async function atLoad("):html.index("const AT_PCT_TIP")]
    assert "'/api/hotlist-jev/sector-nodes?days=5&date=' + encodeURIComponent(sel)" in trial, \
        "试盘 sector-nodes 恒带选中日 date（不带 date=最新档无回退标记→T-2）"
    assert "nr.doc.tradingDate !== sel" in trial, "served≠requested 回退守卫（不依赖读口标记）"

    lb = html[html.index("async function lbLoad("):html.index("function lbView(")]
    assert "ymdLocal(new Date())" in lb, "连板顶栏空日期归一今天（与 loadAll 同合同）"
    assert "'/api/hotlist-jev/sector-nodes?days=5&date=' + encodeURIComponent(date)" in lb, \
        "连板 sector-nodes 恒带日期"
    assert "nr.doc.tradingDate !== date" in lb, "连板 served≠requested 回退守卫"


def test_trial_stock_table_has_board_column(html):
    assert "lbThSort('板块', 'board', AT.stockSort, 'atStockSortBy'" in html, \
        "竞价试盘个股列表【板块】列"
    assert "boardStr: model.master ? (AT.codeDisp[r.code6] || '')" in html, \
        "master 展示板块取 boardDisplay 单源（韭研分组名 > 链顶实体）"
    assert ": (AT.codeBoards[r.code6] || []).join('·')" in html, \
        "legacy 板块归属仍取 AT.codeBoards 多归属并集（逐字不变）"
    assert "skey === 'board' ? String(a.boardStr || '')" in html, "板块列排序键"
    assert "r.boardStr ? esc(r.boardStr) : '--'" in html, "未分板块显 -- 不伪装"


def test_trial_board_node_auction_freeze(html):
    """竞价冻结节点（sector-nodes auction 方案 B，2026-11-26 用户裁决）：
    当日 9:27 冻结档有值优先展示；unknown/缺档回落 T-1 收盘节点不冒充。"""
    assert "/api/hotlist-jev/auction-sector-nodes" in html, "竞价冻结节点读口接入"
    assert "AT.auctionRows[row.board] = row;" in html, "冻结档 rows 单源取数"
    # 整档原料缺（doc.degraded）→ 整列回落 T-1，不出「不可判」（两态不混用）
    assert "if (AT.auctionDegraded) AT.auctionRows = {};" in html,         "degraded 档整列回落 T-1"
    assert "竞价节点原料缺，显示 T-1 收盘定档" in html, "状态栏披露回落原因"
    assert "AUCTION_NODE_CN = { auction_wzs: '竞价先手'" in html, "竞价档枚举"
    assert "unknown: '不可判'" in html, "unknown 显式档不冒充"
    assert "auction_ice: 'b-red'" in html, "冰点档徽章"
    fn_start = html.index("function atNodeCellHtml(")
    fn = html[fn_start:html.index("function frzPin(")]
    assert "AUCTION_NODE_CN[ar.node]" in fn, "冻结档优先渲染"
    assert "竞价冻结节点（9:27 定档）" in fn, "tooltip 口径标注"
    # 冻结档缺/unknown 时仍回落 T-1（lbPrevNodeOf 分支保留）
    assert "lbPrevNodeOf(nr, AT.nodesFb)" in fn, "回落 T-1 收盘定档"
    # 冻结档分支须先于 T-1 回落分支（优先序钉住）
    i_auction = fn.index("AUCTION_NODE_CN[ar.node]")
    i_fallback = fn.index("lbPrevNodeOf(nr, AT.nodesFb)")
    assert i_auction < i_fallback, "竞价冻结档优先渲染，回落 T-1 在后"
    assert "AUCTION_NODE_ORD[ar.node]" in html, "节点列排序键含竞价档"
