# -*- coding: utf-8 -*-
"""KPL 板块竞价 HTTP 数据层测试（App GetBKJJ_W36/GetBKJJBL 复刻，全 mock 零真实 HTTP）。"""
import time

import pytest

from backend.services import kpl_plate_bidding as svc


def _change_payload(**over):
    data = {
        "List1": [["801045", "医药", "4倍", 178000000, 0.5, -13100000]],
        "List2": [["801159", "机器人概念", "6倍", 698000000, 1.2, 57110000]],
        "List3": [],
        "Day": "2026-11-25", "State": 1, "errcode": "0",
    }
    data.update(over)
    return data


def _stock_payload(**over):
    data = {
        "List": [
            ["002728", "特一药业", "18.50", 2.90, 3.52, 3570000, 2.90, 1000000,
             0.85, 4200000000, "医药、业绩增长", 1, "北向", 2],
            ["600436", "片仔癀", "230.00", 0.19, 3.13, 4500000, 0.19, -50000,
             0.12, 12000000000, "医药", 0, "基金 北向", ""],
        ],
        "Day": "2026-11-25", "State": 1, "errcode": "0",
    }
    data.update(over)
    return data


@pytest.fixture(autouse=True)
def _clear_cache():
    svc._cache.clear()
    yield
    svc._cache.clear()


class TestParseChangePayload:
    def test_three_sections_and_row_fields(self):
        out = svc.parse_change_payload(_change_payload())
        assert out["ok"] is True and out["day"] == "2026-11-25" and out["state"] == 1
        assert [s["key"] for s in out["sections"]] == ["today_new", "yesterday_burst", "other"]
        first = out["sections"][0]["items"][0]
        assert first["plate_id"] == "801045" and first["name"] == "医药"
        assert first["bid_burst"] == "4倍" and first["change_amount"] == 178000000
        assert first["main_net"] == -13100000

    def test_empty_section_message_normal(self):
        out = svc.parse_change_payload(_change_payload())
        assert out["sections"][2]["empty"] == "暂无数据"
        assert out["sections"][2]["items"] == []

    def test_empty_section_message_calculating_window(self, monkeypatch):
        """App dg0.S 同款：当日 9:00-9:27 且三段全空 →「竞价异动数据计算中」。"""
        import datetime as dt
        now = dt.datetime(2026, 11, 26, 9, 10, tzinfo=dt.timezone(dt.timedelta(hours=8)))
        empty = _change_payload(List1=[], List2=[], List3=[], Day="2026-11-26")
        out = svc.parse_change_payload(empty, now=now.timestamp())
        for s in out["sections"]:
            assert s["empty"] == "竞价异动数据计算中"
        # 非当日（Day≠今天）同空 → 普通空态文案
        out2 = svc.parse_change_payload(_change_payload(List1=[], List2=[], List3=[]),
                                        now=now.timestamp())
        assert out2["sections"][0]["empty"] == "暂无数据"

    def test_malformed_row_skipped_not_fatal(self):
        data = _change_payload(List1=[["801045", "医药"], "bad", ["801999", "X", "1倍", 100, 0, 0]])
        out = svc.parse_change_payload(data)
        assert [i["plate_id"] for i in out["sections"][0]["items"]] == ["801045", "801999"]


class TestParseStockPayload:
    def test_row_columns_mapped(self):
        out = svc.parse_stock_payload(_stock_payload(), "801045")
        assert out["ok"] is True and out["plate_id"] == "801045" and out["state"] == 1
        a, b = out["items"]
        assert a["stock_id"] == "002728" and a["name"] == "特一药业"
        assert a["bid_ratio"] == 3.52 and a["bid_amount"] == 3570000
        assert a["bid_pct"] == 2.90 and a["pct"] == 2.90
        assert a["bid_net"] == 1000000 and a["real_float"] == 4200000000
        assert a["label_type"] == 1 and a["gang_name"] == "北向" and a["boards"] == "2"
        assert b["label_type"] == 0 and b["bid_net"] == -50000
        assert a["raw"][0] == "002728"

    def test_vip_locked_state_zero(self):
        out = svc.parse_stock_payload(_stock_payload(State=0), "801045")
        assert out["state"] == 0 and out["vip_locked"] is True

    def test_non_numeric_kept_as_string(self):
        data = _stock_payload(List=[["002728", "特一药业", "", "", "爆", "", "", "", "", "", "", "", "", ""]])
        out = svc.parse_stock_payload(data, "801045")
        assert out["items"][0]["bid_ratio"] == "爆"


class TestReadEndpoints:
    def _mock_post(self, monkeypatch, responses):
        calls = []

        def fake_post(url, params, ua=svc._UA):
            calls.append({"url": url, "params": dict(params)})
            return responses.pop(0)

        monkeypatch.setattr(svc, "_post_form", fake_post)
        return calls

    def test_change_realtime_params_and_host(self, monkeypatch):
        calls = self._mock_post(monkeypatch, [_change_payload()])
        out = svc.get_plate_bidding_change()
        assert out["ok"] is True and out["mode"] == "realtime"
        c = calls[0]
        assert "apphq.longhuvip.com" in c["url"]
        assert c["params"]["a"] == "GetBKJJ_W36" and c["params"]["c"] == "StockBidYiDong"
        assert "Day" not in c["params"]
        assert c["params"]["UserID"] and c["params"]["Token"] and c["params"]["DeviceID"]
        assert c["params"]["apiv"] and c["params"]["PhoneOSNew"] == 1

    def test_change_history_uses_apphis_with_day(self, monkeypatch):
        calls = self._mock_post(monkeypatch, [_change_payload()])
        out = svc.get_plate_bidding_change(date="2026-11-24")
        assert out["mode"] == "history"
        assert "apphis.longhuvip.com" in calls[0]["url"]
        assert calls[0]["params"]["Day"] == "2026-11-24"

    def test_stocks_params_app_baseline(self, monkeypatch):
        """App 基线：filter=1/Type=1/Order=1/Isst=1/IsLB=0/IsZT=0/Index=0/STAT_SDK_TYPE=count。"""
        calls = self._mock_post(monkeypatch, [_stock_payload()])
        out = svc.get_plate_bidding_stocks("801045", count=30)
        assert out["ok"] is True and len(out["items"]) == 2
        p = calls[0]["params"]
        assert p["a"] == "GetBKJJBL" and p["c"] == "StockBidYiDong" and p["StockID"] == "801045"
        assert p["filter"] == 1 and p["Type"] == 1 and p["Order"] == 1
        assert p["Isst"] == 1 and p["IsLB"] == 0 and p["IsZT"] == 0
        assert p["Index"] == 0 and p["STAT_SDK_TYPE"] == 30
        assert "Day" not in p

    def test_stocks_history_with_day(self, monkeypatch):
        calls = self._mock_post(monkeypatch, [_stock_payload()])
        svc.get_plate_bidding_stocks("801045", date="2026-11-24")
        assert "apphis.longhuvip.com" in calls[0]["url"]
        assert calls[0]["params"]["Day"] == "2026-11-24"

    @pytest.mark.parametrize("kwargs, reason", [
        ({"filter_": 4}, "invalid_filter"),
        ({"type_": 8}, "invalid_type"),
        ({"order": 2}, "invalid_order"),
        ({"index": -1}, "invalid_index"),
        ({"index": 2001}, "invalid_index"),
        ({"count": 0}, "invalid_count"),
        ({"count": 201}, "invalid_count"),
        ({"isst": 2}, "invalid_flag"),
        ({"is_lb": -1}, "invalid_flag"),
        ({"is_zt": 5}, "invalid_flag"),
        ({"plate_id": ""}, "missing_plate"),
    ])
    def test_param_validation_fail_fast_no_upstream(self, monkeypatch, kwargs, reason):
        calls = self._mock_post(monkeypatch, [])
        with pytest.raises(svc.KplPlateBiddingError) as ei:
            svc.get_plate_bidding_stocks(**{"plate_id": "801045", **kwargs})
        assert ei.value.reason == reason
        assert calls == []

    def test_state_invalid_structured_error(self):
        with pytest.raises(svc.KplPlateBiddingError) as ei:
            svc.parse_stock_payload(_stock_payload(State="abc"), "801045")
        assert ei.value.reason == "invalid_state"

    def test_state_missing_is_unknown_not_vip_lock(self):
        out = svc.parse_stock_payload(_stock_payload(State=None), "801045")
        assert out["state"] is None and out["vip_locked"] is False
        out2 = svc.parse_change_payload(_change_payload(State=""))
        assert out2["state"] is None

    def test_errcode_structured_error(self, monkeypatch):
        self._mock_post(monkeypatch, [{"errcode": "1020", "msg": "超频"}])
        with pytest.raises(svc.KplPlateBiddingError) as ei:
            svc.get_plate_bidding_change()
        assert ei.value.reason == "upstream_errcode"
        assert ei.value.to_payload()["errcode"] == "1020"

    def test_realtime_ttl_cache_hit_no_second_call(self, monkeypatch):
        calls = self._mock_post(monkeypatch, [_change_payload(), _change_payload()])
        svc.get_plate_bidding_change()
        svc.get_plate_bidding_change()
        assert len(calls) == 1

    def test_history_cache_keyed_by_date(self, monkeypatch):
        calls = self._mock_post(monkeypatch, [_change_payload(), _change_payload(Day="2026-11-24")])
        svc.get_plate_bidding_change(date="2026-11-24")
        svc.get_plate_bidding_change(date="2026-11-25")
        assert len(calls) == 2

    def test_expired_cache_refetches(self, monkeypatch):
        calls = self._mock_post(monkeypatch, [_change_payload(), _change_payload()])
        svc.get_plate_bidding_change()
        # 把缓存时间戳改成已过期
        key = "pb_change:rt"
        exp, payload = svc._cache[key]
        svc._cache[key] = (time.time() - 1, payload)
        svc.get_plate_bidding_change()
        assert len(calls) == 2

    def test_error_not_cached(self, monkeypatch):
        calls = self._mock_post(monkeypatch, [{"errcode": "1020"}])
        with pytest.raises(svc.KplPlateBiddingError):
            svc.get_plate_bidding_change()
        assert svc._cached("pb_change:rt") is None
        assert len(calls) == 1

    def test_empty_change_payload_not_cached(self, monkeypatch):
        calls = self._mock_post(monkeypatch, [_change_payload(List1=[], List2=[], List3=[])])
        out = svc.get_plate_bidding_change()
        assert out["ok"] is True
        assert svc._cached("pb_change:rt") is None
        assert len(calls) == 1

    def test_empty_stock_list_not_cached(self, monkeypatch):
        calls = self._mock_post(monkeypatch, [_stock_payload(List=[])])
        out = svc.get_plate_bidding_stocks("801045")
        assert out["items"] == []
        assert svc._cached("pb_stocks:801045:rt:1:1:1:0:30:1:0:0") is None
        assert len(calls) == 1

    def test_post_form_http_error_structured(self, monkeypatch):
        import urllib.error
        def _raise(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 503, "Service Unavailable", None, None)
        monkeypatch.setattr(svc.urllib.request, "urlopen", _raise)
        with pytest.raises(svc.KplPlateBiddingError) as ei:
            svc._post_form(svc._HOST_REALTIME, {"a": "1"})
        assert ei.value.reason == "upstream_http_503"

    def test_post_form_unreachable_structured(self, monkeypatch):
        import urllib.error
        def _raise(req, timeout):
            raise urllib.error.URLError("connection refused")
        monkeypatch.setattr(svc.urllib.request, "urlopen", _raise)
        with pytest.raises(svc.KplPlateBiddingError) as ei:
            svc._post_form(svc._HOST_REALTIME, {"a": "1"})
        assert ei.value.reason.startswith("upstream_unreachable")
