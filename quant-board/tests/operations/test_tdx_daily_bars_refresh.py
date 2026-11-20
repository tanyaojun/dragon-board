# -*- coding: utf-8 -*-
"""tdx_daily_bars refresh_today 缓存穿透测试（2026-11-20 开盘涨幅占位事故修复）。

当日棒 open 09:30 前=昨收占位、09:30 后=真开盘；「历史日线不变」缓存假设对当日棒
不成立 → refresh_today=True 绕过缓存读强制重取并更新缓存。零网络（假 TdxHq_API）。
"""
from __future__ import annotations

import json
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import tdx_daily_bars as T


def test_refresh_today_bypasses_and_updates_cache(monkeypatch, tmp_path):
    import tdxpy.hq as H
    hosts = tmp_path / "hosts.json"
    hosts.write_text(json.dumps({"candidates": [{"ip": "1.2.3.4", "port": 7709}]}),
                     encoding="utf-8")
    monkeypatch.setattr(T, "TDX_HOSTS_PATH", hosts)
    monkeypatch.setattr(T, "_setup_no3", lambda api: None)
    T._BARS_CACHE.clear()
    payload = [{"year": 2026, "month": 11, "day": 19, "open": 11.0, "close": 11.0},
               {"year": 2026, "month": 11, "day": 20, "open": 11.0, "close": 11.0}]

    class FakeApi:
        def __init__(self):
            self.client = types.SimpleNamespace(settimeout=lambda s: None)

        def connect(self, ip, port, time_out=5):
            return True

        def disconnect(self):
            pass

        def get_security_bars(self, cat, market, code, start, count):
            return [dict(b) for b in payload]

    monkeypatch.setattr(H, "TdxHq_API", FakeApi)
    b1 = T.fetch_daily_bars("600100", offset=15, max_probe=1)
    assert b1["2026-11-20"]["open"] == 11.0   # 09:30 前占位棒进缓存
    payload[1]["open"] = 12.1                 # 09:30 后真开盘出现
    b2 = T.fetch_daily_bars("600100", offset=15, max_probe=1)
    assert b2["2026-11-20"]["open"] == 11.0, "缺省命中缓存（历史合同不变）"
    b3 = T.fetch_daily_bars("600100", offset=15, max_probe=1, refresh_today=True)
    assert b3["2026-11-20"]["open"] == 12.1, "refresh_today 穿透占位棒缓存"
    b4 = T.fetch_daily_bars("600100", offset=15, max_probe=1)
    assert b4["2026-11-20"]["open"] == 12.1, "穿透后缓存已更新"
    T._BARS_CACHE.clear()
