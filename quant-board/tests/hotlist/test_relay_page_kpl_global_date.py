# -*- coding: utf-8 -*-
"""relay_page KPL 各页日期/刷新归口全局【静态守卫】（2026-12-02 用户裁决）。

KPL 行情下 8 页（板块行情/个股行情/竞价试盘/板块竞价/最快风口/直播/龙虎榜/监管风险）
不得再自建页内日期控件与「回实时/回最新/今日/刷新」按钮；统一归口顶部：
- 日期源 = 顶部全局日期（空/今天=实时当日语义，非今天=历史日）；
- 刷新 = 顶部「刷新」（loadAll + 当前 KPL 页 force 重载）。
钉住四件事：
1. 7 个页内日期输入框与页内回退/刷新按钮整体退役（直播页本无）。
2. 各页日期读取统一走 kplSelDate()（kpl-core.js 单一定义），禁止残留旧输入框读取。
3. 回实时态仅作内部模式恢复（kplBackToLive/kplDabanBackToLive），无按钮入口、无死代码。
4. 顶部全局日期 change → kplGlobalDateRefresh() 按当前视图路由；
   顶部「刷新」→ loadAll() + kplGlobalDateRefresh(true)（force 穿透在途防重）。
"""
from __future__ import annotations

import re

import pytest


@pytest.fixture(scope="module")
def html(relay_html: str) -> str:
    return relay_html


@pytest.fixture(scope="module")
def js(relay_js: str) -> str:
    return relay_js


def _fn(js: str, name: str) -> str:
    start = js.index("function " + name)
    seg = js[start:]
    depth = 0
    for i, ch in enumerate(seg):
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return seg[: i + 1]
    raise AssertionError(f"function {name} 未闭合")


_OLD_INPUT_IDS = [
    "kplDate", "kplStockDate", "atDate", "pbDate", "fkDate",
    "kplLhbRtDate", "kplRegDate",
]


def test_per_page_date_inputs_retired(html: str):
    """7 个页内日期输入框整体退役；顶部 #date（含上一日/下一日）唯一。"""
    for el in _OLD_INPUT_IDS:
        assert f'id="{el}"' not in html, f"页内日期控件 {el} 应退役（归口全局）"
    assert 'type="date" id="date"' in html, "顶部全局日期控件应在"
    assert "shiftDate(-1)" in html and "shiftDate(1)" in html, "上一日/下一日快捷键应在"


def test_per_page_refresh_buttons_retired(html: str, js: str):
    """页内「回实时/回最新/今日/刷新」按钮退役；刷新归口顶部「刷新」。

    顶栏「今日」不在此列：那是档期分页的今日实时页直达入口（见
    test_relay_page_date_paging），与已退役的页内今日按钮无关。"""
    topbar = re.search(r'<header class="topbar">.*?</header>', html, re.S).group(0)
    page_html = html.replace(topbar, '')
    for stale in ('onclick="kplBackToLive()"', 'onclick="kplDabanBackToLive(',
                  'onclick="atBackToLatest()"', 'onclick="pbBackToLatest()"',
                  'onclick="fkBackToLatest()"', 'onclick="kplLhbRefresh()"',
                  'onclick="kplLhbTodayBtn()"', 'onclick="kplRegLoad(true)"',
                  '>回实时<', '>回最新<', '>今日<'):
        assert stale not in page_html, f"页内按钮应退役：{stale}"
    # 顶部「刷新」= loadAll + 当前 KPL 页 force 重载
    assert 'onclick="loadAll(); kplGlobalDateRefresh(true)"' in html, \
        "顶部刷新应同时路由当前 KPL 页（force）"
    # 回实时仅剩内部模式恢复入口；kplGoToday 死代码不得残留
    for fn in ("kplBackToLive", "kplDabanBackToLive"):
        assert f"function {fn}" in js, f"{fn} 应保留为内部模式恢复"
    assert "kplGoToday" not in js, "kplGoToday 死代码应随按钮退役删除"


def test_no_stale_reads_of_retired_inputs(js: str):
    """JS 不得残留对退役输入框的读取（含 daban 共享前缀拼接读法）。"""
    for el in _OLD_INPUT_IDS:
        assert f"$('{el}')" not in js, f"仍读取退役输入框 {el}"
    assert "conf.p + 'Date'" not in js, "daban 不得再按 DOM 前缀拼读日期框"


def test_unified_date_source_helpers(js: str):
    """kplSelDate/kplTodayKey 单一定义；各页取数读 kplSelDate。"""
    assert js.count("function kplSelDate()") == 1, "kplSelDate 应单一定义（kpl-core.js）"
    assert js.count("function kplTodayKey()") == 1
    for fn in ("kplDateChange", "kplDabanDateChange", "atLoad", "fkLoad",
               "pbSelDate", "kplLhbDateChange", "kplRegLoad"):
        assert "kplSelDate()" in _fn(js, fn), f"{fn} 日期源应读全局 kplSelDate()"


def test_global_date_change_routes_to_active_kpl_page(js: str):
    """顶部 #date change → kplGlobalDateRefresh() → 按当前视图路由对应页刷新。"""
    assert "function kplGlobalDateRefresh(force)" in js, "路由函数应在（nav.js）"
    router = _fn(js, "kplGlobalDateRefresh")
    for view, fn in (("kpl", "kplDateChange"), ("kpltrial", "atDateChange"),
                     ("kplpb", "pbDateChange"), ("kplfk", "fkDateChange"),
                     ("kpllhb", "kplLhbDateChange"), ("kplreg", "kplRegLoad")):
        assert view in router and fn in router, f"路由应含 {view}→{fn}"
    assert "DABAN_PAGE" in router and "kplDabanDateChange" in router, "个股行情应入路由"
    assert "kplGlobalDateRefresh()" in js.split("addEventListener('change'")[1][:300], \
        "顶部日期 change 监听应触发 KPL 页刷新"


def test_loadall_normalizes_empty_date(js: str):
    """顶部日期手动清空后 loadAll 仍按今天取数：rise/dieban/labels 读口 date 必填。"""
    fn = _fn(js, "loadAll")
    assert "|| ymdLocal(new Date())" in fn, "loadAll 空日期应归一为今天（必填 date 读口不 422）"


def test_global_refresh_carries_force(js: str):
    """顶部「刷新」force 语义：穿透 atLoad/fkLoad 在途防重；reg 强制重拉。"""
    router = _fn(js, "kplGlobalDateRefresh")
    assert "force" in router, "路由应接收 force 参数"
    assert "atDateChange(force)" in router and "fkDateChange(force)" in router, \
        "trial/fk 刷新应穿透在途防重"
    assert "kplRegLoad(!!force)" in router, "监管风险刷新应强制重拉"
    assert "function atDateChange(force)" in js and "atLoad(force)" in _fn(js, "atDateChange"), \
        "atDateChange 应透传 force"
    assert "function fkLoad(force)" in js and "!force" in _fn(js, "fkLoad"), \
        "fkLoad 应支持 force"


def test_gate_toggle_lives_in_topbar(html: str):
    """订阅开关（原时段门控改名）归口顶栏：位于全局日期左侧；页头不再有门控按钮/小字。"""
    assert 'id="kplGateBtn"' in html, "订阅开关应在顶栏"
    assert html.index('id="kplGateBtn"') < html.index('type="date" id="date"'), "订阅开关应在全局日期左侧"
    assert "kplToggleGate()" in html, "订阅开关应接 kplToggleGate"
    header = html[html.index('<header'):html.index('</header>')]
    assert header.count('kplToggleGate') == 1, "订阅开关顶栏唯一"
    assert 'onclick="kplOpenGateEditor()"' in header, "订阅时段设置入口应迁到顶栏（改名「设置」）"
    page_start = html.index('id="tab-kpl"')
    page_gate_row = html[page_start:html.index('id="tab-', page_start + 9)]
    assert "kplOpenGateEditor" not in page_gate_row, "板块行情页头不应再有设置入口"
    # 编辑器迁到 tabbar 下方全局条（任意视图可编辑），页内无残留
    editor_pos = html.index('id="kplGateEditor"')
    assert editor_pos < html.index('id="content"'), "订阅时段编辑器应在全局区（tabbar 下方）"
    for gone in ('id="kplStats"', '>时段门控<', '开启门控', '关闭门控', '订阅时段设置'):
        assert gone not in html, f"旧门控按钮/小字应退役：{gone}"


def test_per_page_stats_spans_retired(html: str):
    """个股行情/竞价试盘/板块竞价/最强风口页头小字整体退役（保持页头干净）。"""
    for el in ("kplStockStats", "kplStockSource", "atStats", "pbStats", "fkStats"):
        assert f'id="{el}"' not in html, f"页头小字 {el} 应退役"


def test_enter_aligns_mode_with_global_date(js: str):
    """进页按顶部日期对齐实时/历史（防别页改日期后回来吃到陈旧模式）。"""
    enter = _fn(js, "kplViewEnter")
    assert "KPL.date = kplSelDate()" in enter, "板块行情进页应对齐全局日期"
    assert "kplDateChange()" in enter or "kplBackToLive()" in enter, \
        "模式不一致时应归一"
    denter = _fn(js, "kplDabanEnter")
    assert "kplSelDate()" in denter and "dabanMode[view]" in denter, \
        "个股行情进页应按全局日期对齐实时/历史"
    lenter = _fn(js, "kplLhbEnter")
    assert "selDate !== kplSelDate()" in lenter, "龙虎榜进页应在全局日期变更后对齐视图"
