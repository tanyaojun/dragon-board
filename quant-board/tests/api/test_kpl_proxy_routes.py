# -*- coding: utf-8 -*-
"""KPL 代理路由 `backend/api/kpl_proxy_routes.py` 合同测试（2026-10-27 加）。

钉住 fail-visible 合同（AGENTS §4.0）：
1. 上游 :8002 正常 → 状态原样透传；
2. 上游不可用 → 结构化 502（ok=False + degraded=True + reason），不得空数据伪装成功；
3. 上游异常 JSON/网络错误 → 同样结构化 502。

测试红线：全部 mock 上游（httpx AsyncClient / websockets），零真实连接。
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.api import kpl_proxy_routes


class _FakeResponse:
    def __init__(self, content, status_code=200):
        self._content = content
        self.status_code = status_code

    def json(self):
        return self._content


class _FakeAsyncClient:
    """上下文管理器风格的假 httpx.AsyncClient（共享客户端契约：is_closed 可查）。"""
    responses = []  # 由测试注入
    fail_with = None
    is_closed = False

    def __init__(self, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, timeout=None):
        if _FakeAsyncClient.fail_with:
            raise _FakeAsyncClient.fail_with
        return _FakeAsyncClient.responses.pop(0)

    async def post(self, url, json=None, timeout=None):
        if _FakeAsyncClient.fail_with:
            raise _FakeAsyncClient.fail_with
        return _FakeAsyncClient.responses.pop(0)


@pytest.fixture()
def client(monkeypatch):
    _FakeAsyncClient.responses = []
    _FakeAsyncClient.fail_with = None
    monkeypatch.setattr(kpl_proxy_routes.httpx, "AsyncClient", _FakeAsyncClient)
    kpl_proxy_routes._SHARED_CLIENT = None  # 共享客户端重建（否则跨测试复用真客户端）
    kpl_proxy_routes._DABAN_LIST_CACHE.clear()  # 快照回放缓存隔离（跨测试不漏）
    app = FastAPI()
    app.include_router(kpl_proxy_routes.router)
    return TestClient(app)


def test_status_passthrough(client):
    _FakeAsyncClient.responses = [
        _FakeResponse({"ok": True, "status": "streaming", "sessions": 3})
    ]
    r = client.get("/api/kpl/status")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["status"] == "streaming"
    assert body["sessions"] == 3


def test_upstream_unavailable_is_structured_502(client):
    _FakeAsyncClient.fail_with = OSError("connection refused")
    r = client.get("/api/kpl/status")
    assert r.status_code == 502
    body = r.json()
    assert body["ok"] is False
    assert body["degraded"] is True
    assert "kpl_upstream_unavailable" in body["reason"]


def test_start_stop_post_passthrough(client):
    _FakeAsyncClient.responses = [
        _FakeResponse({"ok": True, "running": True}),
        _FakeResponse({"ok": True, "running": False}),
    ]
    assert client.post("/api/kpl/start").json()["running"] is True
    assert client.post("/api/kpl/stop").json()["running"] is False


def test_subscriptions_passthrough(client):
    _FakeAsyncClient.responses = [
        _FakeResponse({"ok": True, "subscriptions": {"count": 240, "running": True}})
    ]
    r = client.post("/api/kpl/subscriptions", json={"stock_ids": ["801159"]})
    assert r.status_code == 200
    assert r.json()["subscriptions"]["count"] == 240


class TestHistoryReads:
    """历史回看读口（KPL HTTP 三端点）：日期校验 + 服务层结构化错误透出。"""

    def test_missing_date_rejected_400(self, client):
        r = client.get("/api/kpl/sector-ranking")
        assert r.status_code == 400
        assert r.json()["ok"] is False

    def test_malformed_date_rejected_400(self, client):
        assert client.get("/api/kpl/sector-ranking", params={"date": "20261024"}).status_code == 400
        assert client.get(
            "/api/kpl/sector-stocks", params={"plate": "801159", "date": "x"}).status_code == 400

    def test_missing_plate_rejected_400(self, client):
        r = client.get("/api/kpl/sector-stocks", params={"date": "2026-10-24"})
        assert r.status_code == 400
        assert r.json()["reason"] == "missing_plate"

    def test_ranking_ok_passthrough(self, client, monkeypatch):
        monkeypatch.setattr(
            kpl_proxy_routes.kpl_ranking_service, "get_sector_ranking",
            lambda date: {"ok": True, "date": date, "items": [{"plate_id": "801159"}]})
        r = client.get("/api/kpl/sector-ranking", params={"date": "2026-10-24"})
        assert r.status_code == 200
        assert r.json()["items"][0]["plate_id"] == "801159"

    def test_ranking_service_error_structured_502(self, client, monkeypatch):
        from backend.services.kpl_ranking_service import KplRankingError

        def _raise(date):
            raise KplRankingError("kpl_errcode", errorCode="1020")

        monkeypatch.setattr(kpl_proxy_routes.kpl_ranking_service, "get_sector_ranking", _raise)
        r = client.get("/api/kpl/sector-ranking", params={"date": "2026-10-24"})
        assert r.status_code == 502
        body = r.json()
        assert body["ok"] is False and body["degraded"] is True
        assert body["errorCode"] == "1020"

    def test_live_stocks_meta_validation_and_passthrough(self, client, monkeypatch):
        """直播个股 meta 读口（2026-10-29）：日期/缺码校验 + 服务层透传（零外呼查索引）。"""
        r = client.get("/api/kpl/live-stocks-meta", params={"date": "bad", "codes": "600000"})
        assert r.status_code == 400
        r = client.get("/api/kpl/live-stocks-meta", params={"date": "2026-10-29"})
        assert r.status_code == 400 and r.json()["reason"] == "missing_codes"
        captured = {}

        def _fake(codes, date):
            captured["codes"], captured["date"] = list(codes), date
            return {"ok": True, "date": date, "building": False,
                    "hits": {codes[0]: {"rank_title": "龙一", "turnover": 9.9,
                                        "board_status": "首板", "concept": "机器人",
                                        "plate_id": "801159"}},
                    "missed": ["300999"], "failedPlates": [], "indexSize": 1,
                    "error": None}

        monkeypatch.setattr(
            kpl_proxy_routes.kpl_ranking_service, "get_live_stocks_meta", _fake)
        r = client.get("/api/kpl/live-stocks-meta",
                       params={"date": "2026-10-29", "codes": "603278,300999"})
        assert r.status_code == 200
        body = r.json()
        assert captured["codes"] == ["603278", "300999"] and captured["date"] == "2026-10-29"
        assert body["hits"]["603278"]["rank_title"] == "龙一"
        assert body["missed"] == ["300999"]

    def test_stocks_service_error_structured_502(self, client, monkeypatch):
        from backend.services.kpl_ranking_service import KplRankingError

        def _raise(plate, date, page=0):
            raise KplRankingError("empty_list_check_credentials", plate_id=plate)

        monkeypatch.setattr(kpl_proxy_routes.kpl_ranking_service, "get_sector_stocks", _raise)
        r = client.get("/api/kpl/sector-stocks",
                       params={"plate": "801159", "date": "2026-10-24"})
        assert r.status_code == 502
        assert r.json()["reason"] == "empty_list_check_credentials"

    def test_stocks_page_param_passthrough(self, client, monkeypatch):
        captured = {}

        def _fake(plate, date, page=0):
            captured["page"] = page
            return {"ok": True, "items": [], "total": 0}

        monkeypatch.setattr(kpl_proxy_routes.kpl_ranking_service, "get_sector_stocks", _fake)
        client.get("/api/kpl/sector-stocks", params={"plate": "801159", "date": "2026-10-24", "page": 2})
        assert captured["page"] == 2

    def test_stocks_negative_page_rejected_400(self, client):
        r = client.get("/api/kpl/sector-stocks",
                       params={"plate": "801159", "date": "2026-10-24", "page": -1})
        assert r.status_code == 400
        assert r.json()["reason"] == "invalid_page"


class TestWsRelay:
    """WS /api/kpl/ws/kpl-quotes 双向中继：mock 上游 websockets.connect。"""

    def test_ws_relay_downstream_and_upstream(self, client, monkeypatch):
        import asyncio
        import json as jsonlib

        upstream_msgs = [jsonlib.dumps({"type": "ping", "n": 1}),
                         jsonlib.dumps({"type": "stock_quotes", "items": []})]
        upstream_sent = []

        class _FakeUpstream:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def recv(self):
                if upstream_msgs:
                    await asyncio.sleep(0.01)
                    return upstream_msgs.pop(0)
                # 无更多上游消息后挂起，等测试端关闭
                await asyncio.sleep(3600)

            async def send(self, msg):
                upstream_sent.append(msg)

        def _fake_connect(*args, **kwargs):
            return _FakeUpstream()

        monkeypatch.setattr(kpl_proxy_routes.websockets, "connect", _fake_connect)
        with client.websocket_connect("/api/kpl/ws/kpl-quotes") as ws:
            first = ws.receive_json()
            assert first["type"] == "ping"
            second = ws.receive_json()
            assert second["type"] == "stock_quotes"
            # 下行：浏览器 → 上游
            ws.send_text(jsonlib.dumps({"type": "ping", "n": 2}))


def test_daban_list_passthrough(client):
    """2103 打板个股列表快照：pid_type 透传上游，结构原样回浏览器。"""
    _FakeAsyncClient.responses = [
        _FakeResponse({"ok": True, "pid_type": 8, "max_size": 181, "items": []})
    ]
    r = client.get("/api/kpl/daban-list", params={"pid_type": 8})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["max_size"] == 181


def test_zt_reasons_passthrough(client):
    """2203 涨停原因推送快照（试点）：透传 :8002 collector 读口，结构原样回浏览器。"""
    _FakeAsyncClient.responses = [
        _FakeResponse({"ok": True, "count": 1,
                       "reasons": {"301697": {"stock_id": "301697", "zt": "光伏+次新股",
                                              "zt_group": "2连板", "theme": "光伏"}}})
    ]
    r = client.get("/api/kpl/zt-reasons")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["count"] == 1
    assert body["reasons"]["301697"]["zt"] == "光伏+次新股"


def test_zt_reason_detail_validation(client):
    """历史档案单股读口：缺 date/坏 stock_id 均 422 结构化降级。"""
    _FakeAsyncClient.fail_with = None
    r = client.get("/api/kpl/zt-reasons/detail", params={"date": "2026-11-06"})
    assert r.status_code == 422 and r.json()["reason"] == "invalid_stock_id"
    r = client.get("/api/kpl/zt-reasons/detail", params={"date": "bad", "stock_id": "301697"})
    assert r.status_code == 400   # _validate_date 惯例 400（同 lhb-history 族）
    r = client.get("/api/kpl/zt-reasons/detail", params={"date": "2026-11-06", "stock_id": "abc"})
    assert r.status_code == 422


def test_zt_reason_detail_ok_and_upstream_error(client, monkeypatch):
    from backend.services import kpl_zt_reason_history as zt_his
    _FakeAsyncClient.fail_with = None
    monkeypatch.setattr(zt_his, "fetch_stock_zt_reason_raw",
                        lambda sid: {"StockID": sid, "List": [
                            {"ZSCode": ["801070"], "Reason": "光伏+次新股；据……", "Date": "2026-11-06",
                             "SCLT": "日内龙一", "GNSM": "据……全文", "Boom_ZS": "据媒体报道……"}]})
    r = client.get("/api/kpl/zt-reasons/detail", params={"date": "2026-11-06", "stock_id": "301697"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["matched_date"] == "2026-11-06"
    assert body["items"][0]["reason"].startswith("光伏+次新股")
    monkeypatch.setattr(zt_his, "fetch_stock_zt_reason_raw", lambda sid: (
        _ for _ in ()).throw(
        __import__("backend.services.kpl_ranking_service", fromlist=["KplRankingError"]).KplRankingError(
            "kpl_errcode", errorCode="1020", error="严格白名单")))
    r = client.get("/api/kpl/zt-reasons/detail", params={"date": "2026-11-06", "stock_id": "000525"})
    assert r.status_code == 502
    body = r.json()
    assert body["ok"] is False and body["degraded"] is True and body["items"] == []


def test_zt_reasons_upstream_unavailable_structured_502(client):
    _FakeAsyncClient.fail_with = OSError("connection refused")
    r = client.get("/api/kpl/zt-reasons")
    assert r.status_code == 502
    body = r.json()
    assert body["ok"] is False and "kpl_upstream_unavailable" in body["reason"]


def test_daban_list_snapshot_replay_after_collector_restart(client):
    """2103 快照回放（2026-11-23 用户需求）：collector 快照缺席（收场/重启）→
    回放 8000 进程内最近好快照（cached 标记留痕，不入库）；当日多拉一次后快照更新。"""
    _FakeAsyncClient.responses = [
        _FakeResponse({"ok": True, "pid_type": 8, "date": kpl_proxy_routes._shanghai_today(),
                       "max_size": 1, "items": [{"stock_id": "002771", "name": "真视通"}]})]
    r1 = client.get("/api/kpl/daban-list", params={"pid_type": 8})
    assert r1.json()["ok"] is True and "cached" not in r1.json()
    _FakeAsyncClient.responses = [
        _FakeResponse({"ok": False, "degraded": True, "reason": "no_daban_list_snapshot"})]
    r2 = client.get("/api/kpl/daban-list", params={"pid_type": 8})
    body = r2.json()
    assert r2.status_code == 200 and body["ok"] is True and body["cached"] is True
    assert body["items"][0]["stock_id"] == "002771" and "回放" in body["cacheNote"]
    # 回放也走 trio merge（review P2-1）：census/State 披露不因回放丢失（纯库读幂等）
    assert "trioState" in body


def test_daban_list_replay_status_200_on_upstream_error(client):
    """回放忽略上游错误码（review P2-2）：上游非 200 + ok:false JSON →
    合法缓存数据以 200 回放，不被消费方当 HTTP 错误丢弃。"""
    kpl_proxy_routes._DABAN_LIST_CACHE[8] = {
        "ok": True, "pid_type": 8, "date": kpl_proxy_routes._shanghai_today(),
        "max_size": 1, "items": [{"stock_id": "603030"}]}
    _FakeAsyncClient.responses = [
        _FakeResponse({"ok": False, "degraded": True, "reason": "boom"}, status_code=500)]
    r = client.get("/api/kpl/daban-list", params={"pid_type": 8})
    body = r.json()
    assert r.status_code == 200 and body["ok"] is True and body["cached"] is True


def test_daban_list_replay_pid8_only(client):
    """回放门控仅 pid8（review P2-3）：其余池页消费方无 cached 标记且有自己的
    存档回退披露，回放抢占会静默窄化披露面 → 其余 pid 降级原样透传。"""
    kpl_proxy_routes._DABAN_LIST_CACHE[1] = {
        "ok": True, "pid_type": 1, "date": kpl_proxy_routes._shanghai_today(),
        "max_size": 1, "items": [{"stock_id": "000525"}]}
    _FakeAsyncClient.responses = [
        _FakeResponse({"ok": False, "degraded": True, "reason": "no_daban_list_snapshot"})]
    r = client.get("/api/kpl/daban-list", params={"pid_type": 1})
    body = r.json()
    assert body["ok"] is False and body["reason"] == "no_daban_list_snapshot"
    assert "cached" not in body


def test_daban_list_replay_date_guard(client):
    """回放日期守卫：缓存日期≠今日不回放（防隔日清晨昨日快照冒充实时）→ 降级原样透传。"""
    kpl_proxy_routes._DABAN_LIST_CACHE[8] = {
        "ok": True, "pid_type": 8, "date": "2000-01-01", "max_size": 1,
        "items": [{"stock_id": "000001"}]}
    _FakeAsyncClient.responses = [
        _FakeResponse({"ok": False, "degraded": True, "reason": "no_daban_list_snapshot"})]
    r = client.get("/api/kpl/daban-list", params={"pid_type": 8})
    body = r.json()
    assert body["ok"] is False and body["reason"] == "no_daban_list_snapshot"
    assert "cached" not in body


def test_daban_list_upstream_down_replay(client):
    """collector 不可达（连接拒绝）但当日缓存在场 → 回放而非 502（收场后 9:30+ 可看）。"""
    kpl_proxy_routes._DABAN_LIST_CACHE[8] = {
        "ok": True, "pid_type": 8, "date": kpl_proxy_routes._shanghai_today(),
        "max_size": 1, "items": [{"stock_id": "603030"}]}
    _FakeAsyncClient.fail_with = OSError("connection refused")
    r = client.get("/api/kpl/daban-list", params={"pid_type": 8})
    body = r.json()
    assert r.status_code == 200 and body["ok"] is True and body["cached"] is True
    assert body["items"][0]["stock_id"] == "603030"


def test_daban_list_upstream_unavailable_structured_502(client):
    _FakeAsyncClient.fail_with = OSError("connection refused")
    r = client.get("/api/kpl/daban-list")
    assert r.status_code == 502
    body = r.json()
    assert body["ok"] is False and "kpl_upstream_unavailable" in body["reason"]


def test_daban_list_history_date_validation(client):
    r = client.get("/api/kpl/daban-list-history")
    assert r.status_code == 400
    assert r.json()["reason"].startswith("invalid_or_missing_date")
    r = client.get("/api/kpl/daban-list-history", params={"date": "2026-10-24", "pid_type": 99})
    assert r.status_code == 400
    assert r.json()["reason"] == "invalid_pid_type"


def test_daban_list_history_passthrough(client, monkeypatch):
    class _FakeUpstream:
        @staticmethod
        def get_daban_list_history(date, pid_type):
            return {"ok": True, "date": date, "pid_type": pid_type, "items": [{"stock_id": "603028"}]}

    monkeypatch.setattr(kpl_proxy_routes.kpl_ranking_service, "get_daban_list_history",
                        _FakeUpstream.get_daban_list_history)
    r = client.get("/api/kpl/daban-list-history", params={"date": "2026-10-24", "pid_type": 8})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["items"][0]["stock_id"] == "603028"


def test_daban_list_history_service_error_structured_502(client, monkeypatch):
    from backend.services.kpl_ranking_service import KplRankingError

    def _boom(date, pid_type):
        raise KplRankingError("kpl_errcode", errorCode="1020", error="参数出错")

    monkeypatch.setattr(kpl_proxy_routes.kpl_ranking_service, "get_daban_list_history", _boom)
    r = client.get("/api/kpl/daban-list-history", params={"date": "2026-10-24", "pid_type": 8})
    assert r.status_code == 502
    body = r.json()
    assert body["ok"] is False and body["errorCode"] == "1020"


def test_daban_head_validation(client):
    r = client.get("/api/kpl/daban-head")
    assert r.status_code == 400


def test_daban_head_upstream_unreachable_502(client, monkeypatch):
    from backend.services.kpl_ranking_service import KplRankingError

    def _boom(date):
        raise KplRankingError("upstream_unreachable: ConnectError", url="apphis")

    monkeypatch.setattr(kpl_proxy_routes.kpl_ranking_service, "get_daban_head_info", _boom)
    r = client.get("/api/kpl/daban-head", params={"date": "2026-10-27"})
    assert r.status_code == 502
    body = r.json()
    assert body["ok"] is False and "upstream_unreachable" in body["reason"]


def test_daban_head_passthrough(client, monkeypatch):
    from backend.services.kpl_ranking_service import KplRankingError

    class _Up:
        @staticmethod
        def get_daban_head_info(date):
            if date == "2026-10-26":
                raise KplRankingError("kpl_errcode", errorCode="1020", error="参数出错")
            return {"ok": True, "date": date, "raw": {"nums": {"tZhangTing": 84, "lZhangTing": 33, "tFengBan": 87.234, "lFengBan": 58.9286, "tDieTing": 7, "lDieTing": 49}}}

    monkeypatch.setattr(kpl_proxy_routes.kpl_ranking_service, "get_daban_head_info", _Up.get_daban_head_info)
    r = client.get("/api/kpl/daban-head", params={"date": "2026-10-27"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["raw"]["nums"]["tZhangTing"] == 84
    r = client.get("/api/kpl/daban-head", params={"date": "2026-10-26"})
    assert r.status_code == 502 and r.json()["errorCode"] == "1020"


def test_daban_prev_day_basis_passthrough(client, monkeypatch):
    monkeypatch.setattr(
        kpl_proxy_routes.kpl_ranking_service, "get_daban_prev_day_basis",
        lambda date, codes: {"ok": True, "date": date,
                             "basis": {c: {"prev_date": "2026-10-27", "prev_close": 9.66,
                                           "prev_volume_shou": 200000.0} for c in codes},
                             "missing": [], "source": "tencent_ifzq"})
    r = client.get("/api/kpl/daban-prev-day-basis",
                   params={"date": "2026-10-28", "codes": "603028,301660"})
    assert r.status_code == 200
    body = r.json()
    assert body["basis"]["603028"]["prev_close"] == 9.66 and body["missing"] == []


def test_daban_prev_day_basis_validation(client):
    r = client.get("/api/kpl/daban-prev-day-basis")
    assert r.status_code == 400
    r = client.get("/api/kpl/daban-prev-day-basis", params={"date": "2026-10-28"})
    assert r.status_code == 400 and r.json()["reason"] == "missing_codes"


def test_lhb_passthrough_routes(client):
    # lhb-forecast / lhb-realtime 纯透传 :8002（两条路由都断言）
    _FakeAsyncClient.responses = [_FakeResponse({"ok": False, "degraded": True,
                                                 "reason": "no_lhb_forecast_snapshot"}),
                                  _FakeResponse({"ok": False, "degraded": True,
                                                 "reason": "no_lhb_realtime_snapshot"})]
    r = client.get("/api/kpl/lhb-forecast")
    assert r.status_code == 200
    assert r.json()["reason"] == "no_lhb_forecast_snapshot"
    r = client.get("/api/kpl/lhb-realtime")
    assert r.status_code == 200
    assert r.json()["reason"] == "no_lhb_realtime_snapshot"


def test_lhb_history_missing_date_structured_422(client):
    r = client.get("/api/kpl/lhb-history")
    assert r.status_code == 422
    body = r.json()
    assert body["ok"] is False and body["degraded"] is True
    assert body["reason"] == "missing_date"


def test_lhb_history_upstream_error_structured_502(client, monkeypatch):
    from backend.services import kpl_lhb_history as lhb_his
    def boom(date):
        raise RuntimeError("upstream limit")
    monkeypatch.setattr(lhb_his, "fetch_his_lhb_list", boom)
    r = client.get("/api/kpl/lhb-history?date=2026-10-28")
    assert r.status_code == 502
    body = r.json()
    assert body["ok"] is False and body["reason"] == "upstream_error"


def test_lhb_history_ok(client, monkeypatch):
    from backend.services import kpl_lhb_history as lhb_his
    monkeypatch.setattr(lhb_his, "fetch_his_lhb_list",
                        lambda date: {"errcode": "0", "date": date, "YCnum": 1,
                                      "orderSign": [], "info": []})
    monkeypatch.setattr(lhb_his, "fetch_his_lhb_stock",
                        lambda date: {"errcode": "0", "Count": 0, "info": []})
    r = client.get("/api/kpl/lhb-history?date=2026-10-28")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["list"]["date"] == "2026-10-28"
    assert body["list"]["order_sign"] == []      # 结构化空态保留
    assert body["stocks"]["count"] == 0


def test_lhb_sale_missing_date_structured_422(client):
    r = client.get("/api/kpl/lhb-sale")
    assert r.status_code == 422
    body = r.json()
    assert body["ok"] is False and body["degraded"] is True
    assert body["reason"] == "missing_date"


def test_lhb_sale_upstream_error_structured_502(client, monkeypatch):
    from backend.services import kpl_lhb_sale as sale_svc
    def boom(date, type_=0):
        raise RuntimeError("upstream limit")
    monkeypatch.setattr(sale_svc, "fetch_lhb_sale", boom)
    r = client.get("/api/kpl/lhb-sale?date=2026-10-28")
    assert r.status_code == 502
    body = r.json()
    assert body["ok"] is False and body["reason"] == "upstream_error"


def test_lhb_sale_ok_with_empty_note(client, monkeypatch):
    from backend.services import kpl_lhb_sale as sale_svc
    monkeypatch.setattr(sale_svc, "fetch_lhb_sale",
                        lambda date, type_=0: {"errcode": "0", "Time": date,
                                               "Total": 0, "list": []})
    r = client.get("/api/kpl/lhb-sale?date=2026-10-29")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["rows"] == [] and body["total"] == 0
    assert "盘后生成" in body["note"]             # 结构化空态显式提示，不伪装

    monkeypatch.setattr(sale_svc, "fetch_lhb_sale",
                        lambda date, type_=0: {"errcode": "0", "Time": date,
                                               "Total": 1, "list": [
            {"ID": "1", "Name": "华泰证券总部", "Buy": "100.0",
             "Sell": "50.0", "JoinNum": 2}]})
    r = client.get("/api/kpl/lhb-sale?date=2026-10-28")
    assert r.status_code == 200
    body = r.json()
    assert body["rows"][0]["name"] == "华泰证券总部" and "note" not in body



def test_lhb_stock_board_restored_routes(client, monkeypatch):
    """/lhb-stock-board 恢复（2026-10-30 读数入口修正）：当日左列表主源=实际上榜名单。"""
    from backend.services import kpl_lhb_sale as sale_svc
    r = client.get("/api/kpl/lhb-stock-board")
    assert r.status_code == 422 and r.json()["reason"] == "missing_date"

    def boom(date):
        raise RuntimeError("upstream limit")

    monkeypatch.setattr(sale_svc, "fetch_lhb_stock_list", boom)
    r = client.get("/api/kpl/lhb-stock-board?date=2026-10-30")
    assert r.status_code == 502 and r.json()["reason"] == "upstream_error"

    monkeypatch.setattr(sale_svc, "fetch_lhb_stock_list",
                        lambda date: {"errcode": "0", "Time": date, "Total": 1, "list": [
                            {"ID": "603696", "Name": "安记食品", "BuyIn": "121003701.36",
                             "JoinNum": 4, "Turnover": "562678136", "IncreaseAmount": "10.01%"}]})
    r = client.get("/api/kpl/lhb-stock-board?date=2026-10-30")
    body = r.json()
    assert r.status_code == 200 and body["ok"] is True and body["total"] == 1
    assert body["rows"][0]["code"] == "603696"
    assert body["rows"][0]["buy_in"] == "121003701.36"       # 元原样不缩放
    assert body["rows"][0]["increase_amount"] == "10.01%"


def test_lhb_day_fallback_routes(client, monkeypatch):
    """当日无数据回退（2026-10-30 用户裁决）：空日逐日历日回看至上个有数据日，显式标注。"""
    from backend.services import kpl_lhb_sale as sale_svc
    # 2026-11-01（周日）/10-31（周六）空，10-30 有数据
    data = {"errcode": "0", "Time": "2026-10-30", "Total": 1, "list": [
        {"ID": "000678", "Name": "襄阳轴承", "BuyIn": "-134504061",
         "Turnover": "3224592082", "IncreaseAmount": "-3.57%"}]}

    def fake_stock_list(date):
        assert isinstance(date, str) and date >= "2026-10-21"   # 回看不越过 10 日上限
        return data if date == "2026-10-30" else {"errcode": "0", "Time": date,
                                                  "Total": 0, "list": []}

    monkeypatch.setattr(sale_svc, "fetch_lhb_stock_list", fake_stock_list)
    r = client.get("/api/kpl/lhb-stock-board?date=2026-11-01")
    body = r.json()
    assert r.status_code == 200 and body["rows"]
    assert body["effective_date"] == "2026-10-30" and body["requested_date"] == "2026-11-01"
    assert "已回退" in body["note"]

    def fake_sale(date, type_=0):
        return data if date == "2026-10-30" else {"errcode": "0", "Time": date,
                                                  "Total": 0, "list": []}

    monkeypatch.setattr(sale_svc, "fetch_lhb_sale", fake_sale)
    r = client.get("/api/kpl/lhb-sale?date=2026-11-01")
    body = r.json()
    assert r.status_code == 200 and body["rows"][0]["name"] == "襄阳轴承"
    assert body["effective_date"] == "2026-10-30" and "已回退" in body["note"]

    # 回看 10 日全空：不伪装，显式注明未回退
    monkeypatch.setattr(sale_svc, "fetch_lhb_stock_list",
                        lambda date: {"errcode": "0", "Time": date, "Total": 0, "list": []})
    r = client.get("/api/kpl/lhb-stock-board?date=2020-01-01")
    body = r.json()
    assert r.status_code == 200 and body["rows"] == [] and "均为空" in body["note"]


# ── 打板池日档读口（daban-pool/zhaban/dt，2026-11-08 增补炸板/跌停通道；全 mock）──────

def _mock_pool_lane(monkeypatch, lane_payload):
    """mock kpl_daban_pool 日档读取链（load_day/库工厂/settings），零真实 Mongo。"""
    from backend.services import kpl_daban_archiver as arch
    from backend.data.repositories import repository_factory as rf

    class _S:
        storage_backend = "mongodb"

    monkeypatch.setattr(kpl_proxy_routes, "get_settings", lambda: _S())
    monkeypatch.setattr(rf, "get_runtime_mongodb_database", lambda: object())
    monkeypatch.setattr(arch, "load_day", lambda db, date, lane="pool": lane_payload(lane, date))


def test_daban_pool_lane_routes_ok(client, monkeypatch):
    """三读口（涨停/炸板/跌停）共用 _load_daban_lane_day：正常态透传 lane 载荷。"""
    def payload(lane, date):
        return {"ok": True, "source": "local_archive", "lane": lane, "date": date,
                "items": [{"stock_id": "600001", "name": "某股", "pool_state": "sealed"}],
                "max_size": 1, "pages": 1, "pages_expected": 1, "pages_missing": []}
    _mock_pool_lane(monkeypatch, payload)
    for path, lane in (("/api/kpl/daban-pool", "pool"),
                       ("/api/kpl/daban-bidding", "bid"),
                       ("/api/kpl/daban-zhaban", "zb"),
                       ("/api/kpl/daban-dt", "dt")):
        r = client.get(path, params={"date": "2026-11-08"})
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is True and body["lane"] == lane and body["items"][0]["stock_id"] == "600001"


def test_daban_pool_lane_routes_degraded_no_archive(client, monkeypatch):
    """无档/该通道无数据：结构化降级（ok:false + degraded + no_archive），不伪装空列表。"""
    def payload(lane, date):
        return {"ok": False, "degraded": True, "reason": "no_archive",
                "date": date, "lane": lane}
    _mock_pool_lane(monkeypatch, payload)
    for path in ("/api/kpl/daban-pool", "/api/kpl/daban-bidding",
                 "/api/kpl/daban-zhaban", "/api/kpl/daban-dt"):
        r = client.get(path, params={"date": "2026-11-08"})
        assert r.status_code == 200
        assert r.json()["reason"] == "no_archive"


def test_daban_pool_lane_routes_date_validation(client):
    """缺 date / 非法 date：400 结构化降级（实时走 WS，历史需 date=YYYY-MM-DD）。"""
    for path in ("/api/kpl/daban-pool", "/api/kpl/daban-bidding",
                 "/api/kpl/daban-zhaban", "/api/kpl/daban-dt"):
        r = client.get(path)
        assert r.status_code == 400 and r.json()["degraded"] is True
        r = client.get(path, params={"date": "20261108"})
        assert r.status_code == 400


def test_daban_pool_lane_routes_storage_disabled(client, monkeypatch):
    """storage_backend != mongodb：502 结构化降级（sqlite 通道不写库也不读）。"""
    class _S:
        storage_backend = "sqlite"

    monkeypatch.setattr(kpl_proxy_routes, "get_settings", lambda: _S())
    for path in ("/api/kpl/daban-pool", "/api/kpl/daban-bidding",
                 "/api/kpl/daban-zhaban", "/api/kpl/daban-dt",
                 "/api/kpl/regulatory"):
        r = client.get(path, params={"date": "2026-11-08"})
        assert r.status_code == 502
        assert r.json()["reason"] == "storage_backend_disabled"


def test_daban_reasons_route_ok(client, monkeypatch):
    """2203 涨停原因语料读口（2026-11-08）：lane=reason 透传给 jev 投喂原料，字段原文不改写。"""
    def payload(lane, date):
        return {"ok": True, "source": "local_archive", "lane": lane, "date": date,
                "items": [{"stock_id": "301697", "zt": "光伏+次新股",
                           "zt_group": "2连板", "plate": "光伏", "ts": 1794338025}],
                "count": 1, "ts": 1794338025, "archived_at": "2026-11-08T15:05:00+08:00",
                "corpus_source": "socket_2203"}
    _mock_pool_lane(monkeypatch, payload)
    r = client.get("/api/kpl/daban-reasons", params={"date": "2026-11-06"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["lane"] == "reason" and body["count"] == 1
    assert body["items"][0]["zt"] == "光伏+次新股" and body["corpus_source"] == "socket_2203"


def test_daban_reasons_route_no_reason_corpus(client, monkeypatch):
    """日档在但语料未落库：no_reason_corpus（不伪装空语料）。"""
    def payload(lane, date):
        return {"ok": False, "degraded": True, "reason": "no_reason_corpus",
                "date": date, "lane": lane, "item_n": 0}
    _mock_pool_lane(monkeypatch, payload)
    r = client.get("/api/kpl/daban-reasons", params={"date": "2026-11-06"})
    assert r.status_code == 200
    assert r.json()["reason"] == "no_reason_corpus"


def test_daban_reasons_route_date_validation_and_storage(client, monkeypatch):
    r = client.get("/api/kpl/daban-reasons")
    assert r.status_code == 400 and r.json()["degraded"] is True

    class _S:
        storage_backend = "sqlite"

    monkeypatch.setattr(kpl_proxy_routes, "get_settings", lambda: _S())
    r = client.get("/api/kpl/daban-reasons", params={"date": "2026-11-06"})
    assert r.status_code == 502 and r.json()["reason"] == "storage_backend_disabled"


def test_daban_genes_route_ok(client, monkeypatch):
    """涨停基因语料读口（2026-11-08）：lane=gene 走统一读口，六元数组原文 + 时点标记透出。"""
    def payload(lane, date):
        assert lane == "gene"
        return {"ok": True, "source": "local_archive", "lane": lane, "date": date,
                "items": [{"stock_id": "301697",
                           "gene": {"zt_count": 4, "premium5_count": 1, "next_day_red_pct": 50,
                                    "first_seal_pct": 100, "first_broken_pct": 0,
                                    "lianban_pct": 50},
                           "raw": [4, 1, 50, 100, 0, 50], "raw_len": 6,
                           "window_note": "上游未标注统计窗口（六元数组原样透出，不自算不反推）",
                           "fetched_date": "2026-11-06", "same_day": True,
                           "fetched_at": "2026-11-06T15:06:00+08:00",
                           "source": "http_GetZhangTingGene"}],
                "count": 1, "pending_n": 2, "same_day_n": 1, "backfill_n": 0,
                "archived_at": "2026-11-06T15:06:00+08:00",
                "corpus_source": "http_GetZhangTingGene"}
    _mock_pool_lane(monkeypatch, payload)
    r = client.get("/api/kpl/daban-genes", params={"date": "2026-11-06"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["lane"] == "gene" and body["count"] == 1
    assert body["items"][0]["raw"] == [4, 1, 50, 100, 0, 50]
    assert body["pending_n"] == 2                     # 覆盖度未满对消费方可见
    assert body["items"][0]["same_day"] is True and "未标注统计窗口" in body["items"][0]["window_note"]


def test_daban_genes_route_no_gene_corpus_and_validation(client, monkeypatch):
    """日档在但语料未落库 → no_gene_corpus（不伪装空语料）；缺 date → 400 结构化降级。"""
    def payload(lane, date):
        return {"ok": False, "degraded": True, "reason": "no_gene_corpus",
                "date": date, "lane": lane, "item_n": 0,
                "failures": [{"stock_id": "000525", "reason": "1020"}],
                "note": "日档存在但涨停基因语料未落库"}
    _mock_pool_lane(monkeypatch, payload)
    r = client.get("/api/kpl/daban-genes", params={"date": "2026-11-06"})
    assert r.status_code == 200
    assert r.json()["reason"] == "no_gene_corpus"
    assert r.json()["failures"][0]["reason"] == "1020"
    r = client.get("/api/kpl/daban-genes")
    assert r.status_code == 400 and r.json()["degraded"] is True


def test_daban_lead_route(client, monkeypatch):
    """/daban-lead：板块身位读口（2026-11-10），lane=lead 委托 load_day，同款护栏。"""
    def payload(lane, date):
        assert lane == "lead"
        return {"ok": True, "source": "local_archive", "lane": "lead", "date": date,
                "lead_source": "leader_trinity_v1",
                "lead_boards": {"801159": {"items": [
                    {"rank": 1, "label": "龙一", "code": "000001", "sealed_today": True,
                     "leader_basis": "space_main"}], "n": 1, "gain_unavailable": False}}}
    _mock_pool_lane(monkeypatch, payload)
    r = client.get("/api/kpl/daban-lead", params={"date": "2026-11-10"})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["lane"] == "lead"
    assert body["lead_boards"]["801159"]["items"][0]["label"] == "龙一"
    r2 = client.get("/api/kpl/daban-lead", params={"date": ""})
    assert r2.status_code == 400        # 日期校验护栏同款


# ── 监管风险读口（2026-11-15 预登记 theme-leader-regulatory-risk）─────────

class _RegRouteCol:
    def __init__(self, rows=None):
        self.rows = rows or {}

    def find_one(self, q, projection=None, sort=None):
        for r in self.rows.values():
            if all(r.get(k) == v for k, v in q.items()):
                return dict(r)
        return None

    def find(self, q=None, projection=None):
        rows = []
        for r in self.rows.values():
            ok = True
            for k, v in (q or {}).items():
                if isinstance(v, dict) and "$exists" in v:
                    ok = ok and ((k in r) == bool(v["$exists"]))
                else:
                    ok = ok and r.get(k) == v
            if ok:
                rows.append(dict(r))

        class _Cur:
            def __init__(self, rows):
                self._rows = rows

            def sort(self, k, d):
                self._rows.sort(key=lambda r: str(r.get(k) or ""), reverse=d < 0)
                return self

            def limit(self, n):
                self._rows = self._rows[:n]
                return self

            def __iter__(self):
                return iter(self._rows)

        return _Cur(rows)


class _RegRouteDb:
    def __init__(self, rows=None):
        self.cols = {"kpl_daban_pool": _RegRouteCol(rows)}

    def __getitem__(self, name):
        return self.cols.setdefault(name, _RegRouteCol())


_REG_ROW = {"_id": "2026-11-13", "reg_date": "2026-11-13",
            "reg_groups": {"today": [], "tomorrow": [], "recent": [],
                           "monitor_current": [], "monitor_history": []},
            "reg_by_code": {}, "reg_states": {"severe": {"ok": True}}}


def test_regulatory_route_empty_date_defaults_latest(client, monkeypatch):
    from backend.data.repositories import repository_factory as rf
    db = _RegRouteDb({"2026-11-12": dict(_REG_ROW, _id="2026-11-12", reg_date="2026-11-12"),
                      "2026-11-13": dict(_REG_ROW)})
    monkeypatch.setattr(rf, "get_runtime_mongodb_database", lambda: db)
    r = client.get("/api/kpl/regulatory")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["date"] == "2026-11-13"


def test_regulatory_route_explicit_and_invalid_and_missing(client, monkeypatch):
    from backend.data.repositories import repository_factory as rf
    db = _RegRouteDb({"2026-11-13": dict(_REG_ROW)})
    monkeypatch.setattr(rf, "get_runtime_mongodb_database", lambda: db)
    r = client.get("/api/kpl/regulatory", params={"date": "2026-11-13"})
    assert r.status_code == 200 and r.json()["ok"] is True
    r2 = client.get("/api/kpl/regulatory", params={"date": "abc"})
    assert r2.status_code == 400 and r2.json()["ok"] is False
    # 格式合法但无档（含历法非法日）→ 结构化 no_archive，不伪装空列表
    r2b = client.get("/api/kpl/regulatory", params={"date": "2026-13-99"})
    assert r2b.status_code == 200 and r2b.json()["reason"] == "no_archive"
    monkeypatch.setattr(rf, "get_runtime_mongodb_database", lambda: _RegRouteDb())
    r3 = client.get("/api/kpl/regulatory")
    assert r3.json()["ok"] is False and r3.json()["reason"] == "no_archive"


# ══════ 竞价三字段投影合并（2026-11-19 用户裁决；mock 投影零真实连接）══════

def _trio_mocks(monkeypatch, facts=None, census=None, raise_exc=None):
    from backend.operations import auction_bidding_facts as ABF
    from backend.data.repositories import repository_factory as RF
    facts = facts if facts is not None else {
        "600410": {"bidding_amount": 124381050.0, "bidding_amount_src": "mbl_col10_preexit",
                   "bidding_turnover": 0.6132, "bidding_turnover_src": "derived_cap",
                   "bidding_net": None, "bidding_net_state": "missing",
                   "trio_state": "dropped_pre_match", "amount_ts": "09:23:23",
                   "float_cap": 20285151636.0, "reasons": []}}
    census = census if census is not None else {"total_n": 1, "net_missing_n": 1}

    def _resolve(db, date, codes=None):
        if raise_exc:
            raise raise_exc
        return {"facts": facts, "census": census, "state": {"state": "ok"}}

    monkeypatch.setattr(ABF, "resolve_bidding_trio", _resolve)
    monkeypatch.setattr(RF, "get_runtime_mongodb_database", lambda: object())
    monkeypatch.setattr(kpl_proxy_routes, "get_settings",
                        lambda: type("S", (), {"storage_backend": "mongodb"})())


def test_daban_list_pid8_merges_trio(client, monkeypatch):
    """pid8 live 读口：proxy 返回后合并投影（净额缺位 None + src/state + census）。"""
    _trio_mocks(monkeypatch)
    _FakeAsyncClient.responses = [_FakeResponse({
        "ok": True, "pid_type": 8, "date": "2026-11-19",
        "items": [{"stock_id": "600410", "name": "华胜天成", "bidding_pct": 9.99,
                   "bidding_net": 0.0, "bidding_amount": 0.0, "bidding_turnover": 0.0,
                   "zt_buy_amount": 1.25e8, "pct": 9.99}]})]
    r = client.get("/api/kpl/daban-list", params={"pid_type": 8})
    assert r.status_code == 200
    body = r.json()
    it = body["items"][0]
    assert it["bidding_net"] is None and it["bidding_net_state"] == "missing"
    assert it["bidding_amount"] == 124381050.0
    assert it["bidding_amount_src"] == "mbl_col10_preexit"
    assert it["trio_state"] == "dropped_pre_match"
    assert it["zt_buy_amount"] == 1.25e8 and it["pct"] == 9.99   # 非三字段不碰
    assert body["trioCensus"]["net_missing_n"] == 1
    assert body["trioState"]["state"] == "ok"


def test_daban_list_non_pid8_untouched(client, monkeypatch):
    """非 pid8 不碰投影（涨停池/炸板池等字段体系不同）。"""
    _trio_mocks(monkeypatch)
    _FakeAsyncClient.responses = [_FakeResponse({
        "ok": True, "pid_type": 1, "items": [{"stock_id": "600410", "main_net": 0.0}]})]
    r = client.get("/api/kpl/daban-list", params={"pid_type": 1})
    body = r.json()
    assert "trioCensus" not in body and "trioState" not in body
    assert body["items"][0]["main_net"] == 0.0


def test_daban_list_history_pid8_merges_trio(client, monkeypatch):
    """历史读口（HisDaBanList）pid8 同构合并。"""
    _trio_mocks(monkeypatch)
    monkeypatch.setattr(kpl_proxy_routes.kpl_ranking_service, "get_daban_list_history",
                        lambda date, pid_type: {"ok": True, "date": date, "pid_type": pid_type,
                                                "items": [{"stock_id": "600410", "bidding_net": 0.0}]})
    r = client.get("/api/kpl/daban-list-history", params={"date": "2026-11-19", "pid_type": 8})
    body = r.json()
    assert body["items"][0]["bidding_net"] is None
    assert body["trioCensus"]["net_missing_n"] == 1


def test_daban_bidding_archive_merges_trio(client, monkeypatch):
    """竞价页历史模式实际读口 /daban-bidding：同款投影合并（历史回退态）。"""
    from backend.services import kpl_daban_archiver as ARCH
    _trio_mocks(monkeypatch)
    monkeypatch.setattr(ARCH, "load_day", lambda db, date, lane: {
        "ok": True, "lane": lane, "date": date,
        "items": [{"stock_id": "600410", "bidding_net": 0.0, "bidding_amount": 0.0}]})
    r = client.get("/api/kpl/daban-bidding", params={"date": "2026-11-19"})
    body = r.json()
    assert body["items"][0]["bidding_net"] is None
    assert body["items"][0]["bidding_amount"] == 124381050.0
    assert body["trioCensus"]["net_missing_n"] == 1


def test_daban_bidding_non_bid_lane_untouched(client, monkeypatch):
    """涨停池读口 /daban-pool 不接投影（lane≠bid）。"""
    from backend.services import kpl_daban_archiver as ARCH
    _trio_mocks(monkeypatch)
    monkeypatch.setattr(ARCH, "load_day", lambda db, date, lane: {
        "ok": True, "lane": lane, "date": date, "items": [{"stock_id": "600410"}]})
    r = client.get("/api/kpl/daban-pool", params={"date": "2026-11-19"})
    assert "trioCensus" not in r.json()


def test_merge_storage_backend_disabled_skips(client, monkeypatch):
    """存储非 mongodb → 投影跳过留痕，快照原样透传（不阻断）。"""
    _trio_mocks(monkeypatch)
    monkeypatch.setattr(kpl_proxy_routes, "get_settings",
                        lambda: type("S", (), {"storage_backend": "sqlite"})())
    _FakeAsyncClient.responses = [_FakeResponse({
        "ok": True, "pid_type": 8, "items": [{"stock_id": "600410", "bidding_net": 0.0}]})]
    body = client.get("/api/kpl/daban-list", params={"pid_type": 8}).json()
    assert body["trioState"]["reason"] == "storage_backend_disabled"
    assert body["items"][0]["bidding_net"] == 0.0   # 未投影原样


def test_merge_projection_failure_degrades_not_blocks(client, monkeypatch):
    """投影异常 → trioState 留痕，快照照常透传（§4.0 fail-visible）。"""
    _trio_mocks(monkeypatch, raise_exc=RuntimeError("db_down"))
    _FakeAsyncClient.responses = [_FakeResponse({
        "ok": True, "pid_type": 8, "items": [{"stock_id": "600410", "bidding_net": 0.0}]})]
    body = client.get("/api/kpl/daban-list", params={"pid_type": 8}).json()
    assert body["ok"] is True
    assert body["trioState"]["state"] == "trio_failed:RuntimeError"
    assert body["items"][0]["bidding_net"] == 0.0


class TestPlateBiddingReads:
    """板块竞价读口（App GetBKJJ_W36/GetBKJJBL 复刻）：参数校验 + 服务层 mock 透出。"""

    def test_change_realtime_ok(self, client, monkeypatch):
        monkeypatch.setattr(
            kpl_proxy_routes.kpl_plate_bidding, "get_plate_bidding_change",
            lambda date: {"ok": True, "mode": "realtime", "day": "", "state": 1,
                          "sections": [{"key": "today_new", "title": "今日新增竞价异动",
                                        "empty": "", "items": [{"plate_id": "801045"}]}]})
        r = client.get("/api/kpl/plate-bidding")
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is True and body["mode"] == "realtime"
        assert body["sections"][0]["items"][0]["plate_id"] == "801045"

    def test_change_history_date_passthrough(self, client, monkeypatch):
        seen = {}
        monkeypatch.setattr(
            kpl_proxy_routes.kpl_plate_bidding, "get_plate_bidding_change",
            lambda date: seen.update({"date": date}) or {"ok": True, "mode": "history",
                                                         "sections": []})
        r = client.get("/api/kpl/plate-bidding", params={"date": "2026-11-24"})
        assert r.status_code == 200
        assert seen["date"] == "2026-11-24"

    def test_change_malformed_date_rejected_400(self, client):
        assert client.get("/api/kpl/plate-bidding", params={"date": "20261124"}).status_code == 400

    def test_change_service_error_structured_502(self, client, monkeypatch):
        def _raise(date):
            raise kpl_proxy_routes.KplPlateBiddingError("upstream_errcode", errcode="1020")
        monkeypatch.setattr(kpl_proxy_routes.kpl_plate_bidding, "get_plate_bidding_change", _raise)
        r = client.get("/api/kpl/plate-bidding")
        assert r.status_code == 502
        body = r.json()
        assert body["ok"] is False and body["reason"] == "upstream_errcode"

    def test_stocks_ok_with_params(self, client, monkeypatch):
        seen = {}
        monkeypatch.setattr(
            kpl_proxy_routes.kpl_plate_bidding, "get_plate_bidding_stocks",
            lambda **kw: seen.update(kw) or {"ok": True, "plate_id": kw["plate_id"],
                                             "items": [{"stock_id": "002728"}]})
        r = client.get("/api/kpl/plate-bidding-stocks",
                       params={"plate": "801045", "filter": 2, "type_": 3, "order": 0,
                               "index": 30, "count": 30})
        assert r.status_code == 200
        body = r.json()
        assert body["items"][0]["stock_id"] == "002728"
        assert seen["plate_id"] == "801045" and seen["filter_"] == 2
        assert seen["type_"] == 3 and seen["order"] == 0 and seen["index"] == 30

    def test_stocks_missing_plate_400(self, client, monkeypatch):
        monkeypatch.setattr(
            kpl_proxy_routes.kpl_plate_bidding, "get_plate_bidding_stocks",
            lambda **kw: (_ for _ in ()).throw(
                kpl_proxy_routes.KplPlateBiddingError("missing_plate")))
        assert client.get("/api/kpl/plate-bidding-stocks").status_code == 400

    def test_stocks_invalid_filter_400(self, client, monkeypatch):
        monkeypatch.setattr(
            kpl_proxy_routes.kpl_plate_bidding, "get_plate_bidding_stocks",
            lambda **kw: (_ for _ in ()).throw(
                kpl_proxy_routes.KplPlateBiddingError("invalid_filter")))
        assert client.get("/api/kpl/plate-bidding-stocks",
                          params={"plate": "801045", "filter": 9}).status_code == 400

    def test_stocks_upstream_error_502(self, client, monkeypatch):
        monkeypatch.setattr(
            kpl_proxy_routes.kpl_plate_bidding, "get_plate_bidding_stocks",
            lambda **kw: (_ for _ in ()).throw(
                kpl_proxy_routes.KplPlateBiddingError("upstream_unreachable")))
        r = client.get("/api/kpl/plate-bidding-stocks", params={"plate": "801045"})
        assert r.status_code == 502
        assert r.json()["degraded"] is True


class TestMoodLbStrengthRoute:
    """连板强度日线读口（ChangeStatistics 复刻，App 市场情绪页同源）：limit 校验 + 服务 mock。"""

    def test_ok_passthrough(self, client, monkeypatch):
        monkeypatch.setattr(
            kpl_proxy_routes.kpl_ranking_service, "get_mood_lb_strength",
            lambda limit: {"ok": True, "count": 3, "tip": "温馨提示",
                           "items": [{"day": "2026-11-26", "strong": 50, "df_num": 9}],
                           "latest": {"day": "2026-11-26", "strong": 50, "df_num": 9}})
        r = client.get("/api/kpl/mood-lb-strength")
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is True and body["count"] == 3
        assert body["latest"]["strong"] == 50

    def test_limit_passed_to_service(self, client, monkeypatch):
        seen = {}
        monkeypatch.setattr(
            kpl_proxy_routes.kpl_ranking_service, "get_mood_lb_strength",
            lambda limit: seen.update({"limit": limit}) or {"ok": True, "items": [], "count": 0})
        r = client.get("/api/kpl/mood-lb-strength", params={"limit": 120})
        assert r.status_code == 200
        assert seen["limit"] == 120

    def test_invalid_limit_400(self, client):
        assert client.get("/api/kpl/mood-lb-strength", params={"limit": 0}).status_code == 400
        assert client.get("/api/kpl/mood-lb-strength", params={"limit": 1001}).status_code == 400

    def test_upstream_error_structured_502(self, client, monkeypatch):
        def _raise(limit):
            raise kpl_proxy_routes.KplRankingError("upstream_empty_list")
        monkeypatch.setattr(
            kpl_proxy_routes.kpl_ranking_service, "get_mood_lb_strength", _raise)
        r = client.get("/api/kpl/mood-lb-strength")
        assert r.status_code == 502
        body = r.json()
        assert body["ok"] is False and body["reason"] == "upstream_empty_list"
