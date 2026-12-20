# -*- coding: utf-8 -*-
"""relay_page 顶栏日期分页守卫（档期分页：页面=单日档，框值=所显示数据归属日）。

需求（2026-12-20 用户裁决）：回退显示方案弃用——选非交易日不得「框值 12-20、
数据显示 12-18」的暗回退；改为按日期分页：
1. 上一日/下一日只在存档交易日序列上翻页（今日实时页不并入翻页候选）；
2. 「今日」按钮直达今日实时页；
3. requested 无档（主时间轴=情绪档/接力档）→ 框值定位到生效日并显式提示，
   重载后精确命中；今日实时页例外不定位（当日档随时可能落库），周末除外；
4. 次级源（打标/复盘）缺口不在顶栏定位，只在各页按 dateFallback 标注生效日。

本测试是**静态源码守卫**（无浏览器、零网络、零 jev 调用，AGENTS §1.2-7）。
"""
from __future__ import annotations

import re

import pytest

@pytest.fixture(scope="module")
def html(relay_html: str, relay_js: str) -> str:
    return relay_html + "\n" + relay_js


def _fn(html: str, name: str) -> str:
    """按花括号配平抽取函数体（JS 缩进块）。"""
    start = html.index("function " + name + "(")
    i = html.index("{", start)
    depth = 0
    while i < len(html):
        if html[i] == "{":
            depth += 1
        elif html[i] == "}":
            depth -= 1
            if depth == 0:
                return html[start:i + 1]
        i += 1
    raise AssertionError(f"{name} 函数体未闭合")


def _topbar(html: str) -> str:
    return re.search(r'<header class="topbar">.*?</header>', html, re.S).group(0)


# ── 顶栏挂载 ──────────────────────────────────────────────────────────────

def test_topbar_has_today_button_and_snap_hint(html: str) -> None:
    topbar = _topbar(html)
    assert "gotoToday()" in topbar, "「今日」按钮必须在顶栏（今日实时页直达）"
    assert 'id="dateHint"' in topbar, "档期定位提示位必须在顶栏（定位关系显式可见）"


def test_shift_date_pages_archive_days_only(html: str) -> None:
    fn = _fn(html, "shiftDate")
    assert "tradingDate" in fn and "dispatchEvent" in fn, "翻页只认存档交易日并走统一 change 链"
    assert "concat(" not in fn, "今日实时页不得并入翻页候选（翻页=存档档期分页）"


# ── 档期定位（snap） ──────────────────────────────────────────────────────

def test_apply_date_snap_contract(html: str) -> None:
    fn = _fn(html, "applyDateSnap")
    assert "dateFallback" in fn, "定位锚=读口 dateFallback 标记（生效日=数据归属日）"
    assert "dateHint" in fn, "定位必须显式提示（requested → served）"
    assert "dispatchEvent" in fn, "定位后走统一 change 链重载（框值与数据同日）"
    assert "getDay" in fn, "周末永无当日档 → 打开即定位最近存档交易日"


def test_load_all_snaps_before_render(html: str) -> None:
    fn = _fn(html, "loadAll")
    assert re.search(r"if \(applyDateSnap\(date, series, slots\)\) return;", fn), \
        "loadAll 必须在渲染前做档期定位（定位重载时本回合渲染作废）"
