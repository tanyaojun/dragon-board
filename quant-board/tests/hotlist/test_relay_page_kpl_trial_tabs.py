# -*- coding: utf-8 -*-
"""relay_page 竞价试盘页【App 同款五页签勾选过滤】静态守卫（无浏览器零网络）。

对齐 App：默认不勾=显示多页签并集全集；勾选=只显示所选页签跟踪的个股。
原「MBL在池」单勾选退役（单页签在池口径漏炸板龙头，改页签成员资格过滤）。
"""
from __future__ import annotations

import pytest


@pytest.fixture(scope="module")
def html(relay_html: str, relay_js: str) -> str:
    return relay_html + "\n" + relay_js


def test_tab_filter_container_replaces_pool_only(html):
    assert 'id="atTabDD"' in html, "页签筛选容器=多选下拉"
    assert "atDDMount('tab', 'atTabDD', '页签'" in html, "下拉开合在册（通用多选组件）"
    assert "atPoolOnly" not in html, "单页签在池勾选退役"
    assert "AT.poolOnly" not in html


def test_five_app_tabs_defined(html):
    for label in ("涨停委买", "撮合成交>2000w", "近期热门股", "主力净额>1000w", "竞价砸盘"):
        assert label in html, f"缺页签 {label}"
    assert "const MBL_TAB_DEFS" in html
    assert "function atRenderTabFilters(" in html


def test_default_union_and_tab_filter_logic(html):
    assert "tabFilter: []" in html, "默认不勾=全并集"
    assert "(r.mblTabs || []).some(t => AT.tabFilter.includes(t))" in html
    assert "if (AT.tabFilter.length)" in html, "仅勾选时才过滤"
    assert "mblTabCounts" in html, "页签计数供数"


def test_tab_membership_absent_fail_visible(html):
    assert "当日无页签成员数据" in html, "历史帧无页签成员→禁用勾选不伪装"
    assert "disabled" in html
    assert "!has && AT.tabFilter.length" in html, "无成员数据日重置勾选，防禁用态下过滤吞全量"
