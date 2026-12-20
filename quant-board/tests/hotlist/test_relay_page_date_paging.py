# -*- coding: utf-8 -*-
"""relay_page 顶栏日期分页守卫（档期分页：页面=单日档，框值=所显示数据归属日）。

需求：回退显示方案弃用——选非交易日不得「框值 12-20、
数据显示 12-18」的暗回退；改为按日期分页：
1. 上一日/下一日只在存档交易日序列上翻页（今日实时页不并入翻页候选，
   仅今日为交易日时并入）；
2. 【刷新】按钮接替今日实时页直达（回今日并重载，原今日按钮退役）；
3. requested 无档（主时间轴=情绪档/接力档）→ 框值定位到生效日后重载，
   重载后精确命中；今日实时页例外不定位（当日档随时可能落库）；
4. 次级源（打标/复盘）缺口不在顶栏定位，只在各页按 dateFallback 标注生效日。

本测试是**静态源码守卫**（无浏览器、零网络、零 jev 调用，AGENTS §1.2-7）。
"""
from __future__ import annotations

import re
from pathlib import Path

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

def test_topbar_refresh_replaces_today_button(html: str) -> None:
    """今日按钮与定位提示文案退役；刷新接替「回今日实时页」功能。"""
    topbar = _topbar(html)
    assert "gotoToday()" not in topbar and ">今日<" not in topbar, "今日按钮必须退役"
    assert 'id="dateHint"' not in topbar, "定位提示文案必须退役（不得以文字描述回退关系）"
    assert "refreshNow()" in topbar, "刷新按钮必须接替今日实时页直达功能"
    fn = _fn(html, "refreshNow")
    assert "ymdLocal(new Date())" in fn and "dispatchEvent" in fn, "刷新必须先回今日实时页再走统一 change 链"
    assert "kplGlobalDateRefresh(true)" in fn, "KPL 页保留 force 穿透在途防重（原刷新语义）"


def test_shift_date_pages_archive_days_only(html: str) -> None:
    fn = _fn(html, "shiftDate")
    assert "tradingDate" in fn and "dispatchEvent" in fn, "翻页只认存档交易日并走统一 change 链"
    assert "isTradingDay(today)" in fn, "今日并入翻页候选必须以今日为交易日为前提（节假日/周末不并入）"


# ── 档期定位（snap） ──────────────────────────────────────────────────────

def test_apply_date_snap_contract(html: str) -> None:
    fn = _fn(html, "applyDateSnap")
    assert "dateFallback" in fn, "定位锚=读口 dateFallback 标记（生效日=数据归属日）"
    assert "dispatchEvent" in fn, "定位后走统一 change 链重载（框值与数据同日）"
    assert "dateHint" not in fn and "_snapHintServed" not in fn, "定位不产文字提示（提示文案已退役）"
    # 今日实时页例外=今日且今日为交易日；其余 requested 主轴 fallback 必定位
    # （含未来交易日手工输入/日历窗口外节假日/历史缺档，不得残留暗回退页）
    assert "requested === today && isTradingDay(today)" in fn, "今日交易日例外必须双条件合取"
    assert "!isTradingDay(requested)" not in fn, "非交易日单条件判定会放过交易日缺档与窗口外节假日"


# ── 交易日历接入 ──────────────────────────────────────────────────

def test_trading_calendar_wired(html: str) -> None:
    """节假日分页吃上交所交易日历（通达信官方节假日接口读口）；降级不阻断。"""
    fetch = _fn(html, "calFetch")
    assert "trading-calendar" in fetch, "日历读口必须接入"
    assert "600e3" in fetch, "degraded/网络失败均须写退避窗（不逐轮询重打读口）"
    ensure = _fn(html, "calEnsure")
    assert "fetchedAt" in ensure and "_calFailUntil" in ensure, "日历保鲜：当日复用+失败退避窗口生效"
    day_fn = _fn(html, "isTradingDay")
    assert "getDay" in day_fn and "holidays.has" in day_fn, "周末恒休市+节假日吃日历；日历未到降级周末判定"
    snap = _fn(html, "applyDateSnap")
    assert "isTradingDay" in snap, "定位判定必须走交易日历"
    shift = _fn(html, "shiftDate")
    assert "isTradingDay(today)" in shift, "下一日仅可进交易日今日（节假日不并入翻页候选）"
    app_js = _fn(html, "loadAll")
    assert "calEnsure()" in app_js, "loadAll 必须先保鲜日历（节假日首屏/轮询均定位正确）"


def test_startup_loads_calendar_before_first_load() -> None:
    """启动序：日历先行 → loadAll（节假日打开首屏即定位，避免先渲染错位页）。"""
    app_src = (Path(__file__).resolve().parents[2]
               / "backend" / "relay_page" / "static" / "js" / "app.js").read_text(encoding="utf-8")
    assert re.search(r"calEnsure\(\)\.then\(\(\) => loadAll\(\)\)", app_src), "启动必须日历先行"


def test_load_all_snaps_before_render(html: str) -> None:
    fn = _fn(html, "loadAll")
    assert re.search(r"if \(applyDateSnap\(date, series, slots\)\) return;", fn), \
        "loadAll 必须在渲染前做档期定位（定位重载时本回合渲染作废）"
