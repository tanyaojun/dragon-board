# -*- coding: utf-8 -*-
"""jev_client 瞬时失败重试测试（全 mock，零真实调用，零真实 sleep）。

背景：2026-10-09 上游 typesafe/jev 间歇性执行故障（500/2002），同载荷存在
亚分钟级 ✅→❌→✅ 抖动；秒级退避重试可接住翻转窗口。"""
from __future__ import annotations

import http.client
import io
import json
import ssl
import sys
import urllib.error
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.services.jev import jev_client
from backend.services.jev.jev_client import _envelope_completed, call_jev

OK = {"result": {"state": "Completed",
                 "result": {"model": "jev-1.13.0", "answers": {"q": {"type": "choice", "choice": "start"}}}},
      "success": True}
FAIL = {"success": False, "errors": [{"message": "Model execution failed (Error)"}]}


@pytest.fixture(autouse=True)
def _no_real_sleep(monkeypatch):
    slept: list[float] = []
    monkeypatch.setattr(jev_client.time, "sleep", lambda s: slept.append(s))
    return slept


def test_retry_converts_transient_failure(monkeypatch, _no_real_sleep):
    """前两次失败、第三次成功 → 返回成功；在第三次即收敛，退避 2s/5s。"""
    seq = [dict(FAIL), dict(FAIL), dict(OK)]
    calls: list[int] = []

    def _fake_primary(*args, **kwargs):
        calls.append(1)
        return dict(seq[len(calls) - 1]), 10

    monkeypatch.setattr(jev_client, "_call_primary", _fake_primary)
    envelope, _ = call_jev("acc", "tok", {}, {})
    assert len(calls) == 3  # 第三次成功即停，不耗剩余重试
    assert _envelope_completed(envelope) is True
    assert _no_real_sleep == [2.0, 5.0]  # 退避前缀与 JEV_RETRY_DELAYS 一致


def test_retry_all_fail_returns_last(monkeypatch, _no_real_sleep):
    """全败：尝试次数 = len(JEV_RETRY_DELAYS)+1，按完整退避序列跑完，返回最后一次 failure envelope。"""
    calls: list[int] = []
    monkeypatch.setattr(jev_client, "_call_primary",
                        lambda *a, **k: (calls.append(1) or (dict(FAIL), 10)))
    envelope, _ = call_jev("acc", "tok", {}, {})
    assert len(calls) == len(jev_client.JEV_RETRY_DELAYS) + 1
    assert _no_real_sleep == list(jev_client.JEV_RETRY_DELAYS)
    assert envelope["errors"] == FAIL["errors"]


def test_first_attempt_success_no_retry(monkeypatch):
    """首试即成功：不重试、不 sleep。"""
    calls: list[int] = []
    monkeypatch.setattr(jev_client, "_call_primary",
                        lambda *a, **k: (calls.append(1) or (dict(OK), 8)))
    envelope, ms = call_jev("acc", "tok", {}, {})
    assert len(calls) == 1 and ms == 8
    assert _envelope_completed(envelope) is True


# ── 握手期 EOF 原地重连 ──────────────────────────────────────────────────────

FLAT_OK = {"model": "jev-1.13.0", "answers": {"q": {"type": "choice", "choice": "start"}},
           "usage": {}}


def _connect_eof() -> urllib.error.URLError:
    """握手期对端关闭连接：urllib 把建连阶段的 SSLEOFError 包成 URLError。"""
    return urllib.error.URLError(
        ssl.SSLEOFError("EOF occurred in violation of protocol (_ssl.c:1032)"))


class _Resp:
    def __init__(self, payload):
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return json.dumps(self._payload).encode()


def _patch_typesafe_opener(monkeypatch, outcomes: list) -> list:
    """官方直连 opener 桩：open 逐次取 outcomes（末项重复）；异常实例=抛出，否则=返回。"""
    calls: list = []

    class _Opener:
        def open(self, req, timeout):
            calls.append(1)
            out = outcomes[min(len(calls), len(outcomes)) - 1]
            if isinstance(out, BaseException):
                raise out
            return out

    monkeypatch.setattr(jev_client.urllib.request, "build_opener", lambda *h: _Opener())
    return calls


def test_connect_eof_reconnects_in_place(monkeypatch, _no_real_sleep):
    """握手期 EOF ×2 后第 3 次连通 → 同一退避档内完成，不进入退避 sleep。"""
    calls = _patch_typesafe_opener(monkeypatch, [_connect_eof(), _connect_eof(), _Resp(FLAT_OK)])
    envelope, _ = jev_client.call_jev_typesafe("k", "s", {})
    assert _envelope_completed(envelope) is True
    assert len(calls) == 3
    assert _no_real_sleep == [jev_client.JEV_CONNECT_RETRY_DELAY] * 2


def test_connect_eof_exhausted_keeps_backoff_ladder(monkeypatch, _no_real_sleep):
    """握手期 EOF 持续：每个退避档内用满 JEV_CONNECT_TRIES 次建连后照旧退避，
    全败仍返回 failure envelope（fail-visible，不伪造成功）。"""
    calls = _patch_typesafe_opener(monkeypatch, [_connect_eof()])
    envelope, _ = jev_client.call_jev_typesafe("k", "s", {})
    assert envelope["success"] is False
    msg = envelope["errors"][0]["message"]
    assert msg.startswith("network: URLError:") and "EOF" in msg
    assert len(calls) == (len(jev_client.JEV_RETRY_DELAYS) + 1) * jev_client.JEV_CONNECT_TRIES
    n = jev_client.JEV_CONNECT_TRIES - 1
    expected: list = []
    for delay in jev_client.JEV_RETRY_DELAYS:
        expected += [jev_client.JEV_CONNECT_RETRY_DELAY] * n + [delay]
    expected += [jev_client.JEV_CONNECT_RETRY_DELAY] * n
    assert _no_real_sleep == expected


@pytest.mark.parametrize("exc", [
    http.client.RemoteDisconnected("Remote end closed connection without response"),
    TimeoutError("timed out"),
    urllib.error.URLError(ConnectionResetError("[WinError 10054] reset")),
    urllib.error.URLError(TimeoutError("timed out")),
])
def test_request_stage_failures_not_reconnected_in_place(monkeypatch, _no_real_sleep, exc):
    """请求已发出（读响应）或非 EOF 类建连失败：不原地重连，只走退避档
    （重发请求的裁决统一归 _with_retry）。"""
    calls = _patch_typesafe_opener(monkeypatch, [exc])
    envelope, _ = jev_client.call_jev_typesafe("k", "s", {})
    assert envelope["success"] is False
    assert len(calls) == len(jev_client.JEV_RETRY_DELAYS) + 1
    assert _no_real_sleep == list(jev_client.JEV_RETRY_DELAYS)


def test_cf_channel_connect_eof_reconnects_in_place(monkeypatch, _no_real_sleep):
    """CF 网关通道同一建连重连语义（经 jev_client._CF_OPENER）。"""
    outcomes = [_connect_eof(), _Resp(OK)]
    calls: list = []

    def _open(req, timeout=None):
        calls.append(1)
        out = outcomes[min(len(calls), len(outcomes)) - 1]
        if isinstance(out, BaseException):
            raise out
        return out

    monkeypatch.setattr(jev_client._CF_OPENER, "open", _open)
    envelope, _ = call_jev("acc", "tok", {}, {})
    assert _envelope_completed(envelope) is True
    assert len(calls) == 2 and _no_real_sleep == [jev_client.JEV_CONNECT_RETRY_DELAY]


def test_http_error_passes_through_without_reconnect(monkeypatch, _no_real_sleep):
    """HTTPError 是 URLError 子类：服务端 HTTP 错误（如 401/5xx）不属于建连失败，
    不原地重连，按原路径产出带响应体的 failure envelope 并只走退避档。"""
    calls: list = []

    def _open(req, timeout=None):
        calls.append(1)
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {},
                                     io.BytesIO(b"Unauthorized"))

    monkeypatch.setattr(jev_client._CF_OPENER, "open", _open)
    envelope, _ = call_jev("acc", "tok", {}, {})
    assert envelope == {"success": False, "errors": [{"message": "Unauthorized"}]}
    assert len(calls) == len(jev_client.JEV_RETRY_DELAYS) + 1
    assert _no_real_sleep == list(jev_client.JEV_RETRY_DELAYS)


# ── usage 未知 ≠ 零 usage（CF 通道成功 envelope 缺 usage）─────────────────────

def test_cf_completed_without_usage_marks_usage_unknown():
    """CF 通道网关成功（success=true）但结果体无 usage 键：计费与否不可考 →
    解析结果打 usageUnknown，不当 0；answers 在场与缺题（degraded）两条路径同标记。"""
    ok_no_usage = {"success": True, "result": {"state": "Completed", "result": {
        "model": "jev", "answers": {"q": {"type": "choice", "choice": "start"}}}}}
    parsed = jev_client.parse_jev_response(dict(ok_no_usage), 10)
    assert parsed["ok"] is True and parsed["usageUnknown"] is True
    partial = {"success": True, "result": {"state": "Completed", "result": {
        "model": "jev", "answers": {}}}}
    parsed_bad = jev_client.parse_jev_response(dict(partial), 10)
    assert parsed_bad["ok"] is False and parsed_bad["usageUnknown"] is True
    not_completed = {"success": True, "result": {"state": "Running", "result": {}}}
    parsed_run = jev_client.parse_jev_response(dict(not_completed), 10)
    assert parsed_run["ok"] is False and parsed_run["usageUnknown"] is True


def test_envelope_with_usage_key_not_marked_unknown():
    """usage 键在场（含官方直连适配层恒写的 usage: {}）不标未知：typesafe 主通道
    与既有 CF 成功响应行为不变；网关失败 envelope（success=false）不标未知。"""
    ok = {"success": True, "result": {"state": "Completed", "result": {
        "model": "jev", "answers": {"q": {"type": "choice", "choice": "start"}},
        "usage": {}}}}
    parsed = jev_client.parse_jev_response(dict(ok), 10)
    assert parsed["ok"] is True and "usageUnknown" not in parsed
    typesafe_flat_none = jev_client._typesafe_to_envelope(
        {"model": "jev", "answers": {"q": {"type": "choice", "choice": "start"}},
         "usage": None})
    parsed_ts = jev_client.parse_jev_response(typesafe_flat_none, 10)
    assert parsed_ts["ok"] is True and "usageUnknown" not in parsed_ts
    fail = {"success": False, "errors": [{"message": "boom"}]}
    parsed_fail = jev_client.parse_jev_response(dict(fail), 10)
    assert parsed_fail["ok"] is False and "usageUnknown" not in parsed_fail
