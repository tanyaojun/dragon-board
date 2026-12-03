# -*- coding: utf-8 -*-
"""交易时段门控运行时控制 API 合同（前端页面控制，无需重启）。

- :8002 serve_kpl_socket POST /api/kpl/trading-gate：开关/窗口/周末运行时生效，
  非法值 400 fail-fast，status 暴露 trading_gate 单一出口。
- :8000 kpl_proxy_routes POST /api/kpl/trading-gate：透传 :8002（上游不可用 502 fail-visible）。

pytest 纪律：不启动真实采集线程/真实 codec（构造无副作用，_service 替换为 mock 实例）。
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.services.kpl_collector_service import KplCollectorService


@pytest.fixture
def serve_client(monkeypatch):
    monkeypatch.setenv("KPL_SERIES_COMPACTION", "0")   # 测试不走日档维护 startup
    monkeypatch.setenv("KPL_AUTO_START", "0")          # 测试不自动拉起真实采集线程
    import backend.serve_kpl_socket as serve
    svc = KplCollectorService(object(), device_id="d", user_id="0", token="")
    monkeypatch.setattr(serve, "_service", svc)
    with TestClient(serve.app) as client:
        yield client, svc


class TestServeTradingGate:
    def test_toggle_enforce_runtime(self, serve_client):
        client, svc = serve_client
        r = client.post("/api/kpl/trading-gate", json={"enforce": False})
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is True
        assert body["trading_gate"]["enforce"] is False
        assert svc._enforce_trading_hours is False      # 运行时生效，无需重启
        # status 单一出口同步
        st = client.get("/api/kpl/status").json()
        assert st["trading_gate"]["enforce"] is False
        assert st["enforce_trading_hours"] is False

    def test_windows_and_weekends_runtime(self, serve_client):
        client, svc = serve_client
        r = client.post("/api/kpl/trading-gate",
                        json={"windows": [["10:00", "12:00"]], "weekends_off": False})
        assert r.status_code == 200
        g = r.json()["trading_gate"]
        assert g["windows"] == [["10:00", "12:00"]]
        assert g["weekends_off"] is False

    def test_empty_body_keeps_current(self, serve_client):
        client, _svc = serve_client
        r = client.post("/api/kpl/trading-gate", json={})
        assert r.status_code == 200
        g = r.json()["trading_gate"]
        assert g["enforce"] is True
        assert g["windows"] == [["09:00", "11:30"], ["13:00", "15:35"]]

    @pytest.mark.parametrize("body", [
        {"enforce": "yes"},
        {"windows": []},
        {"windows": [["09:00", "08:00"]]},
        {"windows": [["09:00", "11:00"], ["10:00", "12:00"]]},
        {"weekends_off": 1},
    ])
    def test_invalid_400_fail_fast(self, serve_client, body):
        client, svc = serve_client
        r = client.post("/api/kpl/trading-gate", json=body)
        assert r.status_code == 400
        assert r.json()["ok"] is False
        assert r.json()["reason"]
        assert svc._enforce_trading_hours is True       # 非法值不污染现值
        assert svc.trading_gate_status()["windows"] == [["09:00", "11:30"], ["13:00", "15:35"]]

    def test_reset_clears_override(self, serve_client):
        """2026-12-03：POST {"reset": true} 清除运行时覆盖回落默认值。"""
        client, svc = serve_client
        client.post("/api/kpl/trading-gate", json={"enforce": False})
        r = client.post("/api/kpl/trading-gate", json={"reset": True})
        assert r.status_code == 200 and r.json()["ok"] is True
        g = svc.trading_gate_status()
        assert g["enforce"] is True and g["source"] == "default"


class TestServeDabanVisible:
    def test_report_pid(self, serve_client):
        """2026-12-03 daban_refresh 单页可见：可见页上报 → collector 状态可观测。"""
        client, svc = serve_client
        r = client.post("/api/kpl/daban-visible", json={"pid": 1})
        assert r.status_code == 200 and r.json()["ok"] is True
        face = r.json()["daban_refresh"]
        assert face["visible_pid"] == 1

    def test_clear_report_with_null(self, serve_client):
        client, svc = serve_client
        client.post("/api/kpl/daban-visible", json={"pid": 8})
        r = client.post("/api/kpl/daban-visible", json={"pid": None})
        assert r.status_code == 200
        assert r.json()["daban_refresh"]["visible_pid"] is None

    @pytest.mark.parametrize("body", [
        {"pid": "8"},
        {"pid": 9},
        {"pid": [8]},
    ])
    def test_invalid_400(self, serve_client, body):
        client, _svc = serve_client
        r = client.post("/api/kpl/daban-visible", json=body)
        assert r.status_code == 400
        assert r.json()["ok"] is False


class _FakeResp:
    status_code = 200

    def json(self):
        return {"ok": True, "trading_gate": {"enforce": False}}


class _FakeClient:
    def __init__(self, exc=None):
        self.exc = exc
        self.last = None

    async def post(self, url, json=None, timeout=None):
        self.last = (url, json)
        if self.exc:
            raise self.exc
        return _FakeResp()


@pytest.fixture
def proxy_client(monkeypatch):
    import backend.api.kpl_proxy_routes as routes
    fake = _FakeClient()
    monkeypatch.setattr(routes, "_get_client", lambda: fake)
    app = FastAPI()
    app.include_router(routes.router)
    with TestClient(app) as client:
        yield client, fake


class TestProxyTradingGate:
    def test_passthrough_body_and_path(self, proxy_client):
        client, fake = proxy_client
        r = client.post("/api/kpl/trading-gate", json={"enforce": False})
        assert r.status_code == 200
        assert r.json()["ok"] is True
        url, body = fake.last
        assert url.endswith("/api/kpl/trading-gate")
        assert body == {"enforce": False}

    def test_upstream_unavailable_502_fail_visible(self, monkeypatch):
        import backend.api.kpl_proxy_routes as routes
        fake = _FakeClient(exc=ConnectionError("refused"))
        monkeypatch.setattr(routes, "_get_client", lambda: fake)
        app = FastAPI()
        app.include_router(routes.router)
        with TestClient(app) as client:
            r = client.post("/api/kpl/trading-gate", json={"enforce": False})
        assert r.status_code == 502
        body = r.json()
        assert body["ok"] is False and body["degraded"] is True
        assert "kpl_upstream_unavailable" in body["reason"]
