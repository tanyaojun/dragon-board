# -*- coding: utf-8 -*-
""":8002 进程启动自动拉起采集线程（与 POST /api/kpl/start 同语义，幂等）。

- KPL_AUTO_START 未设/1 → startup 时 is_running=False 则 start() 恰一次
- KPL_AUTO_START=0 → startup 不触碰采集线程
- 已在运行 → 不重复 start()

pytest 纪律：_service 替换为 mock 实例，不构造真实采集线程/真实 codec
（TestClient 会触发 startup 事件，故 KPL_SERIES_COMPACTION 同步置 0）。
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


class _MockService:
    def __init__(self, running: bool = False):
        self.running = running
        self.start_n = 0

    def is_running(self) -> bool:
        return self.running

    def start(self) -> None:
        self.start_n += 1
        self.running = True

    def status(self) -> dict:
        return {"status": "mock"}


@pytest.fixture
def serve_app(monkeypatch):
    monkeypatch.setenv("KPL_SERIES_COMPACTION", "0")   # 测试不走日档维护 startup
    import backend.serve_kpl_socket as serve
    return serve


class TestAutoStart:
    def test_auto_start_on_startup(self, serve_app, monkeypatch):
        monkeypatch.delenv("KPL_AUTO_START", raising=False)
        svc = _MockService()
        monkeypatch.setattr(serve_app, "_service", svc)
        with TestClient(serve_app.app):
            pass
        assert svc.start_n == 1

    def test_auto_start_disabled(self, serve_app, monkeypatch):
        monkeypatch.setenv("KPL_AUTO_START", "0")
        svc = _MockService()
        monkeypatch.setattr(serve_app, "_service", svc)
        with TestClient(serve_app.app):
            pass
        assert svc.start_n == 0

    def test_auto_start_idempotent_when_running(self, serve_app, monkeypatch):
        monkeypatch.delenv("KPL_AUTO_START", raising=False)
        svc = _MockService(running=True)
        monkeypatch.setattr(serve_app, "_service", svc)
        with TestClient(serve_app.app):
            pass
        assert svc.start_n == 0
