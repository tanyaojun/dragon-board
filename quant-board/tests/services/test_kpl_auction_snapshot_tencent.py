# -*- coding: utf-8 -*-
"""腾讯竞价快照服务层直测（评审 P2-5）：buy1_price/buy1_vol 解析透传 +
force=True 绕 TTL 读仍写缓存（盘初观测面三槽新鲜帧语义）。零网络全 mock。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.services import kpl_ranking_service as K


def _raw(price=10.5, buy1p=10.49, buy1v=30000.0):
    f = [""] * 46
    f[1], f[2] = "浦发银行", "600000"
    f[3], f[4], f[5] = str(price), "10.0", "10.2"
    f[7], f[8] = "12000", "8000"
    f[9], f[10] = str(buy1p), str(buy1v)
    f[32], f[37], f[38], f[44] = "5.0", "1000", "1.2", "20"
    return 'v_sh600000="' + "~".join(f) + '";'


@pytest.fixture()
def clean_cache():
    with K._AUCTION_SNAP_LOCK:
        K._AUCTION_SNAP_CACHE.clear()
    yield
    with K._AUCTION_SNAP_LOCK:
        K._AUCTION_SNAP_CACHE.clear()


def test_buy1_fields_parse_passthrough(clean_cache, monkeypatch):
    """买一价/量(手)无条件透传（open_check 委买代理原料）+ 既有字段同构。"""
    monkeypatch.setattr(K, "_http_get_text", lambda url: _raw())
    r = K.get_auction_snapshot_tencent(["600000"])
    assert r["ok"]
    it = r["items"]["600000"]
    assert it["buy1_price"] == 10.49 and it["buy1_vol"] == 30000.0
    assert it["price"] == 10.5 and it["open_price"] == 10.2
    assert it["bidding_amount"] == 1000 * 1e4
    assert it["source"] == "tencent_auction"


def test_buy1_missing_not_faked(clean_cache, monkeypatch):
    """买一字段缺（空串解析 None）→ 键缺席不伪装 0（fail-visible）。"""
    monkeypatch.setattr(K, "_http_get_text", lambda url: _raw(buy1p="", buy1v=""))
    r = K.get_auction_snapshot_tencent(["600000"])
    it = r["items"]["600000"]
    assert "buy1_price" not in it and "buy1_vol" not in it


def test_force_bypasses_ttl_reads_but_writes_cache(clean_cache, monkeypatch):
    """force=True 绕 TTL 读（三槽新鲜帧）仍写缓存；默认 force=False TTL 内命中。"""
    calls = {"n": 0, "price": 10.5}

    def fake_http(url):
        calls["n"] += 1
        return _raw(price=calls["price"])

    monkeypatch.setattr(K, "_http_get_text", fake_http)
    r1 = K.get_auction_snapshot_tencent(["600000"])
    assert calls["n"] == 1 and r1["items"]["600000"]["price"] == 10.5
    calls["price"] = 10.8
    r2 = K.get_auction_snapshot_tencent(["600000"])            # TTL 命中旧帧
    assert calls["n"] == 1 and r2["items"]["600000"]["price"] == 10.5
    r3 = K.get_auction_snapshot_tencent(["600000"], force=True)  # 绕读新帧
    assert calls["n"] == 2 and r3["items"]["600000"]["price"] == 10.8
    r4 = K.get_auction_snapshot_tencent(["600000"])            # force 仍写缓存
    assert calls["n"] == 2 and r4["items"]["600000"]["price"] == 10.8
