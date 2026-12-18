# -*- coding: utf-8 -*-
"""relay_page 池页刷新优先上报收窄板块行情页【静态守卫】。

合同（链通道+显示通道两段式，12-19）：`POST /api/kpl/pool-view` 为显示通道旗，
只随板块行情页（view='kpl'）进出+驻留心跳——KPL 组内其它页（个股行情/竞价试盘/
板块竞价/风口/直播）不得开/关池旗。误开后果已由采集侧结构化消除（窗内显示附加
帧帽叠加在 pid=8 链通道之上，不参与链竞争），但仍不得误开（窗外占显示通道/预算）。
钉三件事：
1. kplViewEnter/kplViewLeave 不再无条件上报（组入口共享，无条件上报=组内任意
   页进页即开池旗且组内切换永不开关）。
2. setView 内上报按 prevMain/main 精确 scoped：进 'kpl' 报 on、离 'kpl' 报 off，
   载荷方向钉死。
3. 驻留心跳 20s 续期（采集侧 TTL 90s 自愈），仅在 view='kpl' 时发。
"""
from __future__ import annotations

import pytest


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


def test_pool_view_report_scoped_to_kpl_view(js: str):
    """pool-view 上报落点=setView 内 prevMain/main scoped 分支 + 驻留心跳。"""
    assert js.count("/pool-view") == 3, "pool-view 上报恰 3 处：setView on/off + 心跳续期"
    enter = _fn(js, "kplViewEnter")
    leave = _fn(js, "kplViewLeave")
    assert "/pool-view" not in enter, "kplViewEnter 为 KPL 组共享入口，不得无条件开池旗"
    assert "/pool-view" not in leave, "kplViewLeave 不得无条件关（组内它页离开会误关）"
    set_view = _fn(js, "setView")
    assert "main === 'kpl' && prevMain !== 'kpl'" in set_view, "进板块行情页报 on"
    assert "prevMain === 'kpl' && main !== 'kpl'" in set_view, "离板块行情页报 off"
    assert "{on: true}" in set_view and "{on: false}" in set_view, "on/off 载荷方向钉死（防两分支对调仍全绿）"
    assert "window.__poolViewHb" in js, "驻留心跳定时器应存在（TTL 续期）"
    assert "if (STATE.view === 'kpl') jpost(KPL_API + '/pool-view', {on: true})" in js, \
        "心跳仅板块行情页驻留期发"
