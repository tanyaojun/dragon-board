# -*- coding: utf-8 -*-
"""上交所交易日历适配层与读口测试（relay_page 日期分页依赖）。

覆盖：TDX 官方节假日文本解析（GBK 日期|节日|国家|交易所）、中国/上海过滤、
进程内缓存频控预算（成功 24h / 失败退避 600s，稳定态每日 1 请求）、
读口 degraded 透出（fail-visible，前端降级周末判定）。
全 monkeypatch，禁真实网络调用（AGENTS §1.2-7）。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.market_proxy import tdx_calendar

_SAMPLE = (
    '<textarea id="data" style="display:none;">'
    "20260101|元旦|中国|上海证券交易所|1\n"
    "20260102|元旦|中国|上海证券交易所|1\n"
    "20260101|元旦|美国|纽约证券交易所|1\n"
    "20260102|元旦|中国|香港交易所|1\n"
    "20260501|劳动节|中国|上海证券交易所|1\n"
    "badrow|xx|中国|上海证券交易所\n"
    "20261301|越界|中国|上海证券交易所|1\n"
    "</textarea>"
)


@pytest.fixture()
def reset_cache():
    tdx_calendar.reset_cache_for_tests()
    yield
    tdx_calendar.reset_cache_for_tests()


def _mock_http(monkeypatch, text=_SAMPLE, fail=False):
    calls = {"n": 0}

    def fake_get(url, timeout=None, trust_env=None):
        calls["n"] += 1
        if fail:
            raise ConnectionError("boom")
        class _R:
            def __init__(self):
                self.text = text
        return _R()

    monkeypatch.setattr(tdx_calendar.httpx, "get", fake_get)
    return calls


# ── 解析 ──────────────────────────────────────────────────────────────────

def test_parse_filters_china_sse_and_bad_rows():
    days = tdx_calendar._parse(_SAMPLE)
    assert days == ["2026-01-01", "2026-01-02", "2026-05-01"]


def test_parse_no_textarea_returns_empty():
    assert tdx_calendar._parse("<html/>") == []


# ── 缓存与频控预算 ────────────────────────────────────────────────────────

def test_success_cached_no_extra_http(reset_cache, monkeypatch):
    calls = _mock_http(monkeypatch)
    first = tdx_calendar.sse_holidays()
    second = tdx_calendar.sse_holidays()
    assert first == second and first["holidays"][0] == "2026-01-01"
    assert first["fetchedAt"]
    assert calls["n"] == 1, "成功结果 24h 缓存内不得重复打源（每日 1 请求预算）"


def test_failure_returns_none_and_backs_off(reset_cache, monkeypatch):
    calls = _mock_http(monkeypatch, fail=True)
    assert tdx_calendar.sse_holidays() is None
    assert tdx_calendar.sse_holidays() is None
    assert calls["n"] == 1, "失败退避窗口内不得重试打源"


def test_fail_backoff_does_not_shadow_later_success(reset_cache, monkeypatch):
    _mock_http(monkeypatch, fail=True)
    assert tdx_calendar.sse_holidays() is None
    # 退避窗口自然到期后（模拟时钟越过 fail_until）恢复取源成功
    tdx_calendar._cache["fail_until"] = 0.0
    _mock_http(monkeypatch)
    assert tdx_calendar.sse_holidays() is not None


# ── 读口 ─────────────────────────────────────────────────────────────────

@pytest.fixture()
def client(monkeypatch):
    return TestClient(app)


def test_route_ok(client, reset_cache, monkeypatch):
    _mock_http(monkeypatch)
    r = client.get("/api/hotlist-jev/trading-calendar")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["source"] == "tdx_sse_holiday"
    assert body["holidays"] == ["2026-01-01", "2026-01-02", "2026-05-01"]
    assert body["fetchedAt"]


def test_route_degraded_when_source_down(client, reset_cache, monkeypatch):
    monkeypatch.setattr("backend.api.trading_calendar_routes.sse_holidays", lambda: None)
    r = client.get("/api/hotlist-jev/trading-calendar")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False and body["degraded"] is True
    assert body["reason"]
