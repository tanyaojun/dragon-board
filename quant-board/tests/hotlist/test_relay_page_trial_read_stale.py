# -*- coding: utf-8 -*-
"""relay_page 竞价试盘页【读口降级保留上次好数据 + 心跳停摆兜底】静态守卫（无浏览器零网络）。

偶发本机建连扰动 → :8008 代理 20s 超时回 502/降级包 → 页面此前一次失败即清成
「等待当日试盘数据」空态，且 jget 无超时 + 在途标记无 finally 兜底会让自动刷新
永久停摆（空态持续到 F5）。守卫合同：
① jget/jpost 支持可选超时（毫秒，不传行为不变）；
② 试盘读口/实时过程读口带页面超时（大于代理 GET 上限）；
③ AT.loading / AT.live.fetching finally 兜底（seq 守卫，旧调用不碰新调用标记）；
④ 同请求域降级保留 AT.doc + 横幅披露原因与数据时刻；换日不保留（不冒充）。
"""
from __future__ import annotations

import pytest


@pytest.fixture(scope="module")
def html(relay_html: str, relay_js: str) -> str:
    return relay_html + "\n" + relay_js


def test_jget_jpost_optional_timeout(relay_js):
    assert "async function jget(path, timeoutMs)" in relay_js, "jget 可选超时（毫秒，不传不变）"
    assert "async function jpost(path, body, timeoutMs)" in relay_js, "jpost 可选超时（毫秒，不传不变）"
    assert "AbortSignal.timeout" in relay_js, "超时经 AbortSignal 实现"


def test_trial_reads_page_bounded(relay_js):
    js = relay_js
    # 页面超时 > :8008 代理 GET 上限（hotlist 20s、kpl 30s），结构化降级包先行；
    # 六个读口逐一在册，防后续改动漏带超时回退无界 fetch
    assert "jget('/api/hotlist-jev/auction-trial' + qs, 25000)" in js
    assert "jget('/api/hotlist-jev/jiuyan-action' + qs, 25000)" in js
    assert "+ encodeURIComponent(sel), 25000)" in js, "sector-nodes 读口带页面超时"
    assert "+ encodeURIComponent(date) : ''), 25000)" in js, "auction-sector-nodes 读口带页面超时"
    assert "+ encodeURIComponent(atDay), 25000)" in js, "picks 名单读口带页面超时"
    assert "jget('/api/kpl/daban-list?pid_type=8', 35000)" in js


def test_inflight_flags_reset_in_finally(relay_js):
    js = relay_js
    assert "if (seq === AT.seq) AT.loading = false" in js, "在途标记 finally 兜底（seq 守卫）"
    assert "AT.live.fetching = false" in js


def test_same_request_scope_degraded_keeps_last_good_doc(relay_js):
    js = relay_js
    assert "AT.docReqDay" in js, "请求域（选中日）与档绑定"
    assert "const keepStale = !(r && r.doc) && !!AT.doc && (AT.docReqDay || '') === (date || '');" in js
    assert "AT.readStale = true" in js, "同域降级置降级态"
    assert "AT.lastGoodAt" in js, "披露上次成功刷新时刻"


def test_stale_banner_discloses_reason_and_time(html):
    assert 'id="atReadStale"' in html, "降级横幅容器在册"
    assert "仍展示上次成功刷新" in html, "横幅披露沿用数据时刻（非实时声明）"
    assert "下轮心跳自动重试" in html, "横幅披露自愈路径"
