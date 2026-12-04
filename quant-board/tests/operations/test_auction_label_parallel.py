# -*- coding: utf-8 -*-
"""竞价龙头并行取数相测试。

锁定口径：槽位 09:25:20；T-1 DB bundle 线程入口即启动（先于 roster）；run 无
MBL 审计线程（直采归档归采集器 09:26 槽），corpusState.mblState=collector_slot
静态披露；worker 失败 fail-visible 不阻断；timings 逐相耗时进返回态。
零真实 jev/零网络。
"""
from __future__ import annotations

import datetime
import functools
import importlib.util
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import auction_leader_label as L

# 复用既有全假 harness（FakeDb/_push/env fixture），避免双份假件漂移
_spec = importlib.util.spec_from_file_location(
    "_auction_label_harness", Path(__file__).with_name("test_auction_leader_label.py"))
_T = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_T)
DATE = _T.DATE


@pytest.fixture()
def env(monkeypatch):
    db, calls = _T.env.__wrapped__(monkeypatch)
    # 并行相专项：窗内 + 腾讯假件（防墙钟真连上游）；MBL 审计直采已移交采集器槽，
    # run 无审计线程，无需 MBL 假件
    monkeypatch.setattr(L, "_in_auction_window", lambda: True)
    monkeypatch.setattr(L, "get_auction_snapshot_tencent",
                        lambda codes: {"ok": True, "items": {}, "missing": list(codes)})
    return db, calls


def test_slot_moved_to_092520():
    from backend.snapshot_collector import scheduler as S
    assert S._AUCTION_LEADER_LABEL_AT == datetime.time(9, 25, 20)
    assert S._AUCTION_LEADER_MAX_ATTEMPTS == 3


def test_basis_worker_ok_and_fail_visible(monkeypatch):
    holder: dict = {}
    monkeypatch.setattr(L, "get_daban_prev_day_basis",
                        lambda date, codes: {"basis": {"600000": {"prev_close": 1.0}}})
    L._basis_worker(DATE, ["600000"], holder)
    assert holder["state"] == "ok" and holder["basis"]["600000"]["prev_close"] == 1.0

    def boom(date, codes):
        raise RuntimeError("tencent down")
    monkeypatch.setattr(L, "get_daban_prev_day_basis", boom)
    holder = {}
    L._basis_worker(DATE, ["600000"], holder)
    assert holder["state"].startswith("fetch_failed:")


def test_bundle_keys_and_error_path(monkeypatch):
    import backend.operations.jev_label_jiuyan as JJ
    monkeypatch.setattr(L.ABM, "load_board_context", lambda db, d: {"ctx": d})
    monkeypatch.setattr(JJ, "market_facts_line", lambda db, d, ds: "line")
    monkeypatch.setattr(L, "day_leader_rows", lambda *a, **k: ([{"code": "600000"}], {}))
    monkeypatch.setattr(L, "fetch_pool_quality", lambda db, d: {"items": {}})
    monkeypatch.setattr(L, "sealed_and_info", lambda db, d: ({"600000"}, {}, "m"))
    monkeypatch.setattr(L, "jiuyan_streak_map", lambda db, d: {"600000": 2})
    monkeypatch.setattr(L, "fetch_daban_lanes", lambda db, d: {"bid": {}})
    monkeypatch.setattr(L, "collect_lhb_facts",
                        lambda d: {"ok": True, "stocks": [], "groups": []})
    holder: dict = {}
    L._prev_context_bundle(None, DATE, ["2026-11-11", "2026-11-12"], "ds", holder)
    assert holder["bctx"] == {"ctx": "2026-11-12"}
    assert holder["market_line"] == "line"
    assert holder["t1_rows"] == {"600000": {"code": "600000"}}
    assert holder["prev_cross"]["state"] == "ok"
    assert holder["streak_map"] == {"600000": 2}
    assert holder["lanes"] == {"bid": {}}
    assert holder["lhb_facts"]["ok"] is True          # T−1 龙虎榜事实随 bundle 取回
    assert "error" not in holder

    def boom(db, d):
        raise RuntimeError("db down")
    monkeypatch.setattr(L.ABM, "load_board_context", boom)
    holder = {}
    L._prev_context_bundle(None, DATE, ["2026-11-12"], "ds", holder)
    assert holder["error"].startswith("prev_context_bundle_failed:")

    # 无 T−1（prev_dates 空）：不发龙虎榜外呼、不产 lhb_facts 键
    def forbidden(date):
        raise AssertionError("无 T−1 不得外呼龙虎榜")
    monkeypatch.setattr(L, "collect_lhb_facts", forbidden)
    holder = {}
    L._prev_context_bundle(None, DATE, [], "ds", holder)
    assert "lhb_facts" not in holder

    # 龙虎榜外呼失败：结构化降级不抛、不阻断 bundle
    def lhb_down(date):
        raise RuntimeError("kpl down")
    monkeypatch.setattr(L, "collect_lhb_facts", lhb_down)
    holder = {}
    L._prev_context_bundle(None, DATE, ["2026-11-12"], "ds", holder)
    assert holder["lhb_facts"]["degraded"] is True
    assert holder["lhb_facts"]["reason"].startswith("fetch_failed:")


def test_parallel_threads_start_before_roster(env, monkeypatch):
    """并行取数相合同：T-1 bundle 线程先于 roster 进入；run 无 MBL 审计线程
    （直采移交采集器槽），corpusState.mblState=collector_slot 静态披露。"""
    db, calls = env
    import threading
    events: list[str] = []
    ev_ctx = threading.Event()
    real_ctx, real_roster = L._prev_context_bundle, L.roster_for

    def forbidden_direct(db_, date_):
        raise AssertionError("run 不再直采 MBL 审计源（归档归采集器槽）")

    def ctx(db_, date, prev_dates, ds, holder):
        events.append("ctx_start")
        ev_ctx.set()
        real_ctx(db_, date, prev_dates, ds, holder)

    def roster(db_, date, fetch_missing=True):
        # 线程启动不等于已运行：roster 前线程必须已进入（Event 同步，防调度 race）
        assert ev_ctx.wait(3), "bundle 线程未先于 roster 进入"
        events.append("roster")
        return real_roster(db_, date, fetch_missing=fetch_missing)

    import backend.operations.auction_bidding_direct as ABD
    monkeypatch.setattr(ABD, "collect_auction_bidding_direct", forbidden_direct)
    monkeypatch.setattr(L, "_prev_context_bundle", ctx)
    monkeypatch.setattr(L, "roster_for", roster)
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"], res
    assert events.index("ctx_start") < events.index("roster")
    for k in ("roster_s", "prev_ctx_wait_s", "tencent_s", "basis_wait_s",
              "derive_s", "total_s"):
        assert k in res["timings"], res["timings"]
    assert "mbl_wait_s" not in res["timings"]   # join 预算取消，无等待相
    # 审计源归属静态披露进 doc corpusState
    assert any(((d.get("corpusState") or {}).get("mblState") or {}).get("state")
               == "collector_slot"
               for d in db[L.COLLECTION].docs.values())


def test_selection_absent_early_return_has_total_s(env, monkeypatch):
    """注册源整缺席早退（多源选股，2026-11-30 裁决）也报全程耗时（review nit）。"""
    db, calls = env
    db["kpl_live_daily"].docs[DATE]["auctionPush"]["stocks"] = []
    db["kpl_live_daily"].docs[DATE]["auctionPush"]["entries"] = []
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] and res["skippedReason"] == "selection_absent"
    assert res["timings"]["total_s"] >= 0, "早退路径也报全程耗时（review nit）"


def test_run_never_collects_bidding_direct(env, monkeypatch):
    """run 零 MBL 直采（含窗内 live/dry-run）：归档单写者=采集器审计槽，
    run 误采会与槽双写竞态（单写者纪律）。"""
    db, calls = env
    import backend.operations.auction_bidding_direct as ABD

    def forbidden(*a, **k):
        raise AssertionError("run 不再直采 MBL 审计源")
    monkeypatch.setattr(ABD, "collect_auction_bidding_direct", forbidden)
    monkeypatch.setattr(ABD, "fetch_morning_bidding_list", forbidden)
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] and "mbl_wait_s" not in res["timings"]
    n_calls, n_docs = len(calls), len(db[L.COLLECTION].docs)
    res2 = L.run(DATE, dry_run=True)
    assert res2["ok"] and res2["dryRun"]
    assert len(calls) == n_calls and len(db[L.COLLECTION].docs) == n_docs


def test_series_facts_loaded_once_per_run(env, monkeypatch):
    """当日竞价序列逐股事实一轮内只读一次：逐股叙事共用同一快照（不再每股重读
    全量序列档）；缺席态照样逐股落 corpusState.seriesState。"""
    db, calls = env
    push = db["kpl_live_daily"].docs[DATE]["auctionPush"]
    push["stocks"] = push["stocks"] + [{"code": "603136", "name": "中重科技二",
                                        "pct": 2.0, "board": "机器人",
                                        "boardRaw": "机器人"}]
    loads: list[str] = []
    real = L.load_series_facts

    def counting(db_, date):
        loads.append(date)
        return real(db_, date)

    monkeypatch.setattr(L, "load_series_facts", counting)
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"], res
    leaders = [d for d in db[L.COLLECTION].docs.values()
               if d.get("docKind") == L.DOC_KIND_LEADER]
    assert len(leaders) >= 2, "夹具需 ≥2 只个股才构成『共用』证明"
    assert loads == [DATE]
    assert all("seriesState" in (d.get("corpusState") or {}) for d in leaders)


def test_bidding_series_line_with_shared_facts_states():
    """共用快照下的逐股状态：无档/读失败=整行缺席且状态透出；在档出行；无该股=
    stock_absent；快照已在手时不再触库。"""
    class _NoDb:
        def __getattr__(self, name):
            raise AssertionError("共用快照时不得触库")

    ts = 1798070700.0
    facts = {"600001": {"first": {"ts": ts, "bidding_pct": 1.0, "zt_buy_amount": 1000.0},
                        "max": None, "last": {"ts": ts, "bidding_pct": 2.0,
                                              "zt_buy_amount": 2000.0}}}
    st: dict = {}
    assert L._bidding_series_line_for(_NoDb(), DATE, "600001", st, series=(facts, {"state": "ok"}))
    assert st["state"] == "ok"
    st = {}
    assert L._bidding_series_line_for(_NoDb(), DATE, "999999", st,
                                      series=(facts, {"state": "ok"})) is None
    assert st["state"] == "stock_absent"
    for state in ({"state": "no_series_archive"}, {"state": "series_read_failed:RuntimeError"}):
        st = {}
        assert L._bidding_series_line_for(_NoDb(), DATE, "600001", st,
                                          series=(None, state)) is None
        assert st == state


def test_load_series_facts_fail_visible(monkeypatch):
    import backend.services.kpl_daban_archiver as arch
    monkeypatch.setattr(arch, "load_bidding_series", lambda db, date, **k: None)
    assert L.load_series_facts(None, DATE) == (None, {"state": "no_series_archive"})

    def boom(db, date, **k):
        raise RuntimeError("cursor lost")
    monkeypatch.setattr(arch, "load_bidding_series", boom)
    assert L.load_series_facts(None, DATE) == (None, {"state": "series_read_failed:RuntimeError"})


def test_build_pool_bounded_concurrency_order_and_exception():
    """叙事构建有界并发：结果与任务同序、并发 ≤ _BUILD_CONCURRENCY；单任务运行 ≤1
    时就地执行；任务异常原样上抛（与串行构建同语义）。"""
    import threading
    lock = threading.Lock()
    live = {"n": 0, "peak": 0}

    def job(i):
        with lock:
            live["n"] += 1
            live["peak"] = max(live["peak"], live["n"])
        time.sleep(0.05)
        with lock:
            live["n"] -= 1
        return {"i": i}

    n = L._BUILD_CONCURRENCY * 2 + 1
    out = L._build_pool([functools.partial(job, i) for i in range(n)])
    assert [o["i"] for o in out] == list(range(n))          # 同序
    assert 1 < live["peak"] <= L._BUILD_CONCURRENCY         # 有界并发
    assert L._build_pool([]) == []
    assert L._build_pool([functools.partial(job, 7)]) == [{"i": 7}]   # 单任务就地执行

    def boom():
        raise ValueError("build failed")
    with pytest.raises(ValueError):
        L._build_pool([functools.partial(job, 1), boom, functools.partial(job, 2)])
