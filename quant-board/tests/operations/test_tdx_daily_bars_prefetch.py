# -*- coding: utf-8 -*-
"""TDX 日线批量预热并发：未命中缓存的 code 并发拉取，结果/负缓存语义与逐股串行一致；
已命中（含负缓存 None）不重拉；单股异常不连带其余股。零真实 TDX（fetch_daily_bars 全假）。"""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import tdx_daily_bars as T  # noqa: E402

_BAR = {"2026-12-01": {"open": 10.0, "close": 10.5},
        "2026-12-02": {"open": 10.5, "close": 11.0},
        "2026-12-03": {"open": 11.0, "close": 11.5}}


def _reset(monkeypatch, fn):
    monkeypatch.setattr(T, "_BARS_CACHE", {})
    monkeypatch.setattr(T, "fetch_daily_bars", fn)


def test_prefetch_runs_misses_concurrently_and_keeps_results(monkeypatch):
    lock = threading.Lock()
    state = {"live": 0, "peak": 0, "calls": []}

    def fake(code, offset=15, **kw):
        with lock:
            state["live"] += 1
            state["peak"] = max(state["peak"], state["live"])
            state["calls"].append((code, offset))
        time.sleep(0.15)
        with lock:
            state["live"] -= 1
        T._BARS_CACHE[(code, offset)] = _BAR
        return _BAR

    _reset(monkeypatch, fake)
    codes = [f"{300000 + i:06d}" for i in range(6)]
    T.prefetch_daily_bars(codes)
    assert sorted(c for c, _ in state["calls"]) == sorted(codes)
    assert 1 < state["peak"] <= T._PREFETCH_WORKERS   # 并发且有界
    assert all((c, 15) in T._BARS_CACHE for c in codes)
    # 再次预热：全部命中缓存，零外呼
    n = len(state["calls"])
    T.prefetch_daily_bars(codes)
    assert len(state["calls"]) == n


def test_prefetch_single_failure_does_not_block_others(monkeypatch):
    def fake(code, offset=15, **kw):
        if code == "300001":
            raise RuntimeError("node down")
        T._BARS_CACHE[(code, offset)] = _BAR
        return _BAR

    _reset(monkeypatch, fake)
    T.prefetch_daily_bars(["300000", "300001", "300002"])
    assert ("300000", 15) in T._BARS_CACHE and ("300002", 15) in T._BARS_CACHE
    assert ("300001", 15) not in T._BARS_CACHE   # 失败股不写假值


def test_negative_cache_not_refetched(monkeypatch):
    calls = []

    def fake(code, offset=15, **kw):
        calls.append(code)
        T._BARS_CACHE[(code, offset)] = None   # 拉不到=负缓存
        return None

    _reset(monkeypatch, fake)
    T.prefetch_daily_bars(["600001"])
    T.prefetch_daily_bars(["600001"])
    assert calls == ["600001"]


def test_fetch_gains10_values_unchanged_with_prefetch(monkeypatch):
    seen = []

    def fake(code, offset=15, **kw):
        key = (str(code)[-6:], offset)
        if key in T._BARS_CACHE:      # 与真实读口同语义：命中缓存不再外呼
            return T._BARS_CACHE[key]
        seen.append(code)
        T._BARS_CACHE[key] = _BAR
        return _BAR

    _reset(monkeypatch, fake)
    # 尾部 4 位/带前缀代码归一为 6 位
    out = T.fetch_gains10(["300009", "sz000001"], "2026-12-03", window=2)
    assert out == {"300009": 9.52, "sz000001": 9.52}   # 11.5/10.5-1
    assert sorted(seen) == ["000001", "300009"] and len(seen) == 2   # 预热后取数全命中
    chg = T.covering_day_change_fetcher(["300009"], "2026-12-03")
    assert chg == {"300009": 4.55}                     # 11.5/11.0-1
