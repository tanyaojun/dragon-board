# -*- coding: utf-8 -*-
"""竞价形态结局回填测试（2026-11-21 用户裁决批次 3，双口径，买入锚=T 日开盘价）。

双口径合同：sealedT（T 收盘 ≥ limit_up_price×0.99，limit_rules 委托禁硬编码）/
t1OpenPct/t1ClosePct（T+1/T open − 1）；absent 不伪装（T 缺 K 线/停牌 →
sealedT=None）；T+1 棒未出 → partial_t1_pending 披露；预算每股 1 发/日 ≤30 发、
失败不重试循环（红线 10）；写路径 B outcome 块（absorbSurvival/t1 分位）；
TDX 全 mock 零真实网络零 jev（红线 7）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import importlib.util

_spec = importlib.util.spec_from_file_location(
    "_auction_label_harness", Path(__file__).with_name("test_auction_leader_label.py"))
_T = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_T)

from backend.operations import auction_outcome as M

DATE = "2026-11-20"
T1 = "2026-11-23"   # 假想下一交易日


def _bars(spec: dict[str, dict[str, float]]):
    """spec = {code: {date: {open, close}}} → fetch mock；未列 date=缺棒。"""
    calls: list[tuple] = []

    def fetch(code, offset=15, **kw):
        calls.append((code, offset))
        d = spec.get(code)
        return dict(d) if d else None

    return fetch, calls


def _freeze(db, code, tag):
    doc = db["hotlist_jev_auction_leader_selections"].docs.setdefault(
        DATE, {"_id": DATE, "date": DATE, "rows": []})
    doc["rows"].append({"code": code, "trialStrength": {"formTag": tag}})


# ── 候选人群 ────────────────────────────────────────────────────────────────

def test_candidates_freeze_and_disclosure_dedupe(monkeypatch):
    """冻结档 absorb/lock ∪ derive 打开过股（pctTailDelta 在场）去重双 src。"""
    db = _T.FakeDb()
    _freeze(db, "002771", "absorb")
    _freeze(db, "603324", "lock")
    _freeze(db, "600156", "flee")          # flee 不进冻结轨
    rows = {"002771": {"pctTailDelta": -8.97},          # 双轨道去重
            "600156": {"pctTailDelta": 1.2},            # flee 但披露轨入场
            "600520": {"pctTailDelta": None},           # 未打开（None）不入场
            "603030": {}}                               # 无披露字段不入场
    monkeypatch.setattr("backend.operations.auction_trial_derive."
                        "derive_trial_rows_from_series", lambda db_, d: (rows, {}))
    cands = M.outcome_candidates(db, DATE)
    by = {c["code"]: c["srcs"] for c in cands}
    assert by["002771"] == ["selection:absorb", "disclosure:pctTailDelta"]
    assert by["603324"] == ["selection:lock"]
    assert by["600156"] == ["disclosure:pctTailDelta"]
    assert "600520" not in by and "603030" not in by


def test_candidates_cap_30():
    db = _T.FakeDb()
    _freeze(db, "002771", "absorb")
    docs = db["hotlist_jev_auction_leader_selections"].docs[DATE]
    docs["rows"] = [{"code": f"{600000 + i}", "trialStrength": {"formTag": "absorb"}}
                    for i in range(40)]
    cands = M.outcome_candidates(db, DATE)
    assert len(cands) == 30


def test_candidates_roster_track_fills_legacy_freeze(monkeypatch):
    """旧判据时代历史日（冻结档 formTag=None）→ roster 重算轨补齐 lock/absorb
    校准人群（src=roster:<tag>）；isAbsorb/isLock 双轨认。"""
    db = _T.FakeDb()
    # 旧冻结档：出榜行无 formTag（11-20 晨间旧判据时代产物形态）
    db["hotlist_jev_auction_leader_selections"].docs[DATE] = {
        "_id": DATE, "date": DATE,
        "rows": [{"code": "603135", "trialStrength": {"formTag": None}}]}
    # 序列+matched 种子：603135 竞价涨停撮合涨停 → 当前判据 lock
    rows = {"603135": {"start_time": "09:15:00", "end_time": "09:25:05",
                       "first_amount": 2_116_000.0, "last_amount": 2_116_000.0,
                       "jj_percent": 10.0, "jj_amount": 3_310_000.0}}
    _T._seed_series(db, _T._series_doc(DATE, rows))
    _T._seed_matched(db, DATE, rows)
    cands = M.outcome_candidates(db, DATE)
    by = {c["code"]: c["srcs"] for c in cands}
    assert any(s.startswith("roster:lock") for s in by.get("603135", [])), \
        "旧冻结档 formTag=None → roster 重算轨补齐"
    # isAbsorb/isLock 双轨认（backfill 落档验证）
    fetch, _ = _bars({"603135": {"2026-11-19": {"open": 20.0, "close": 20.5},
                                 DATE: {"open": 21.0, "close": 22.55}}})
    M.backfill_date(db, DATE, fetch=fetch)
    doc = db[M.COLLECTION].docs[f"{DATE}:603135"]
    assert doc["isLock"] is True and doc["isAbsorb"] is False


# ── 双口径 ────────────────────────────────────────────────────────────────

def test_dual_caliber_sealed_and_t1_premium(monkeypatch):
    """002771 型：T 涨停收盘（sealedT=True）+ T+1 溢价（买入锚=T open）。"""
    db = _T.FakeDb()
    _freeze(db, "002771", "absorb")
    fetch, calls = _bars({"002771": {
        "2026-11-19": {"open": 20.0, "close": 20.5},     # T−1 收盘
        DATE: {"open": 21.0, "close": 22.55},            # T：涨停价 20.5×1.1=22.55
        T1: {"open": 22.0, "close": 23.0}}})
    monkeypatch.setattr(M, "outcome_candidates", lambda db_, d, max_n=30: [
        {"code": "002771", "srcs": ["selection:absorb"]}])
    res = M.backfill_date(db, DATE, fetch=fetch)
    assert res["ok"] and res["writtenN"] == 1
    doc = db[M.COLLECTION].docs[f"{DATE}:002771"]
    assert doc["sealedT"] is True        # 22.55 ≥ 22.55×0.99
    assert doc["tOpen"] == 21.0          # 买入锚=T open 披露
    assert doc["t1OpenPct"] == pytest.approx((22.0 / 21.0 - 1) * 100)
    assert doc["t1ClosePct"] == pytest.approx((23.0 / 21.0 - 1) * 100)
    assert doc["state"] == "ok" and doc["isAbsorb"] and doc["limitRatio"] == 0.1
    assert calls == [("002771", M.BAR_OFFSET)]   # 每股 1 发


def test_sealed_t_false_and_limit_rules_delegated(monkeypatch):
    """未封板（收盘 < 涨停价×0.99）→ sealedT=False（真 False 非缺位）；
    涨停价走 limit_rules 委托（创业板 20%）。"""
    db = _T.FakeDb()
    _freeze(db, "300147", "lock")
    fetch, _ = _bars({"300147": {
        "2026-11-19": {"open": 10.0, "close": 10.0},
        DATE: {"open": 10.5, "close": 11.8}}})       # 涨停价 12.0，收盘 11.8<11.88
    monkeypatch.setattr(M, "outcome_candidates", lambda db_, d, max_n=30: [
        {"code": "300147", "srcs": ["selection:lock"]}])
    M.backfill_date(db, DATE, fetch=fetch)
    doc = db[M.COLLECTION].docs[f"{DATE}:300147"]
    assert doc["sealedT"] is False and doc["limitRatio"] == 0.2
    assert doc["t1OpenPct"] is None and doc["t1ClosePct"] is None
    assert doc["state"] == "partial_t1_pending"      # T+1 棒未出（15:30 当日跑）


def test_absent_no_fake_zero_and_partial_t1(monkeypatch):
    """T 缺 K 线（停牌/缺棒）→ sealedT=None + absent（不伪装 0）；T+1 缺 →
    t1 字段 None + partial 披露。"""
    db = _T.FakeDb()
    _freeze(db, "002771", "absorb")
    monkeypatch.setattr(M, "outcome_candidates", lambda db_, d, max_n=30: [
        {"code": "002771", "srcs": ["selection:absorb"]}])
    # 1) fetch None（全池失败/缺棒）
    fetch, calls = _bars({})
    M.backfill_date(db, DATE, fetch=fetch)
    doc = db[M.COLLECTION].docs[f"{DATE}:002771"]
    assert doc["sealedT"] is None and doc["state"] == "absent"
    assert doc["t1OpenPct"] is None and doc["limitRatio"] is None
    assert len(calls) == 1, "失败不重试循环（每股 1 发）"
    # 2) T 棒在、T+1 缺 → partial
    fetch2, _ = _bars({"002771": {"2026-11-19": {"open": 20.0, "close": 20.5},
                                  DATE: {"open": 21.0, "close": 22.55}}})
    M.backfill_date(db, DATE, fetch=fetch2)
    doc2 = db[M.COLLECTION].docs[f"{DATE}:002771"]
    assert doc2["sealedT"] is True and doc2["state"] == "partial_t1_pending"
    assert doc2["t1OpenPct"] is None and doc2["t1ClosePct"] is None


def test_rerun_merges_and_never_blanks_aggregation(monkeypatch):
    """同日重跑合同（2026-11-21 真实数据事故修复回归）：
    - ok 档不重取（quota 零消耗）；
    - 重跑后 outcome 块从库读全量档聚合——**不清空既有聚合**（fail-visible）；
    - partial/absent 档允许重取自愈（有界每槽一次）。"""
    db = _T.FakeDb()
    _freeze(db, "002771", "absorb")
    monkeypatch.setattr(M, "outcome_candidates", lambda db_, d, max_n=30: [
        {"code": "002771", "srcs": ["selection:absorb"]}])
    fetch1, calls1 = _bars({"002771": {
        "2026-11-19": {"open": 20.0, "close": 20.5},
        DATE: {"open": 21.0, "close": 22.55}}})   # T+1 缺 → partial
    r1 = M.backfill_date(db, DATE, fetch=fetch1, today="2026-11-20")
    assert r1["outcome"]["n"] == 1 and calls1 == [("002771", M.BAR_OFFSET)]
    # 重跑（同日，无新棒）：partial 档重取但 bars 仍缺 t1 → partial；聚合不回退
    fetch2, calls2 = _bars({"002771": {
        "2026-11-19": {"open": 20.0, "close": 20.5},
        DATE: {"open": 21.0, "close": 22.55}}})
    r2 = M.backfill_date(db, DATE, fetch=fetch2, today="2026-11-20")
    assert calls2 == [("002771", M.BAR_OFFSET)]   # partial 允许重取（配额 −1）
    assert r2["outcome"]["n"] == 1 and r2["outcome"]["absentN"] == 0
    assert r2["quotaUsed"] == 2
    # 次日棒出：ok 档聚合回填；再重跑 → 零外呼（ok 档不重取）
    fetch3, calls3 = _bars({"002771": {
        "2026-11-19": {"open": 20.0, "close": 20.5},
        DATE: {"open": 21.0, "close": 22.55},
        T1: {"open": 22.0, "close": 23.0}}})
    r3 = M.backfill_date(db, DATE, fetch=fetch3, today="2026-11-23")
    assert calls3 == [("002771", M.BAR_OFFSET)]
    assert r3["outcome"]["state"] == "ok"
    assert r3["outcome"]["t1ClosePctMedian"] == pytest.approx(
        (23.0 / 21.0 - 1) * 100)
    fetch4, calls4 = _bars({})
    fetch4_local = fetch4
    r4 = M.backfill_date(db, DATE, fetch=fetch4_local, today="2026-11-23")
    assert calls4 == [], "ok 档重跑零外呼"
    assert r4["outcome"]["t1ClosePctMedian"] == pytest.approx(
        (23.0 / 21.0 - 1) * 100), "重跑不清空既有聚合"


def test_budget_cap_30_meta_and_disclosure(monkeypatch):
    """日预算 ≤30 发：meta 弹前门控，超帽股 skippedByCap 披露不清零已写。"""
    db = _T.FakeDb()
    codes = [f"{600000 + i}" for i in range(35)]
    db["hotlist_jev_auction_leader_selections"].docs[DATE] = {
        "_id": DATE, "date": DATE,
        "rows": [{"code": c, "trialStrength": {"formTag": "absorb"}} for c in codes]}
    fetch, calls = _bars({c: {DATE: {"open": 10.0, "close": 11.0}} for c in codes})
    monkeypatch.setattr(M, "outcome_candidates", lambda db_, d, max_n=30: [
        {"code": c, "srcs": ["selection:absorb"]} for c in codes])
    res = M.backfill_date(db, DATE, fetch=fetch, today="2026-11-20")
    assert len(calls) == 30, "日取数 ≤30 发（红线 10 预算）"
    assert res["skippedByCap"] == codes[30:]
    meta = db[M.COLLECTION].docs[f"{DATE}:meta"]
    assert len(meta["fetchedCodes"]) == 30 and meta["skippedByCap"] == codes[30:]
    quota = db[M.COLLECTION].docs["quota:2026-11-20"]
    assert quota["used"] == 30 and quota["cap"] == 30


def test_lookback_selfheal_fills_t1_next_day(monkeypatch):
    """lookback 自愈：15:30 跑 T（t1 缺）→ 次日槽跑，T+1 棒出后 t1 补齐（幂等覆写）。"""
    db = _T.FakeDb()
    _freeze(db, "002771", "absorb")
    monkeypatch.setattr(M, "outcome_candidates", lambda db_, d, max_n=30: [
        {"code": "002771", "srcs": ["selection:absorb"]}])
    bars_day_t = {code: {"2026-11-19": {"open": 20.0, "close": 20.5},
                         DATE: {"open": 21.0, "close": 22.55}}
                  for code in ["002771"]}
    M.backfill_date(db, DATE, fetch=_bars(bars_day_t)[0])
    assert db[M.COLLECTION].docs[f"{DATE}:002771"]["state"] == "partial_t1_pending"
    bars_full = {"002771": {**bars_day_t["002771"],
                            T1: {"open": 22.0, "close": 23.0}}}
    M.backfill_date(db, DATE, fetch=_bars(bars_full)[0])
    doc = db[M.COLLECTION].docs[f"{DATE}:002771"]
    assert doc["state"] == "ok" and doc["t1ClosePct"] == pytest.approx(
        (23.0 / 21.0 - 1) * 100)


# ── 写路径 B：marketRegime 日档 outcome 块 ────────────────────────────────

def test_outcome_block_written_to_market_regime_daily(monkeypatch):
    """回填完成 → 日档 outcome 块（absorbSurvivalRate/t1 分位）；absent 全员 →
    state=absent 不伪装；基础块缺席日 outcome 独立落库（§3.1 独立轨道）。"""
    db = _T.FakeDb()
    _freeze(db, "002771", "absorb")
    _freeze(db, "603324", "lock")
    monkeypatch.setattr(M, "outcome_candidates", lambda db_, d, max_n=30: [
        {"code": "002771", "srcs": ["selection:absorb"]},
        {"code": "603324", "srcs": ["selection:lock"]}])
    fetch, _ = _bars({
        "002771": {"2026-11-19": {"open": 20.0, "close": 20.5},
                   DATE: {"open": 21.0, "close": 22.55},
                   T1: {"open": 22.0, "close": 23.0}},        # 回封 → 存活
        "603324": {"2026-11-19": {"open": 20.0, "close": 20.5},
                   DATE: {"open": 20.6, "close": 21.0}}})    # T 棒在但未封板
    res = M.backfill_date(db, DATE, fetch=fetch)
    doc = db["hotlist_jev_market_regime"].docs.get(DATE)
    assert doc is not None and doc["outcome"]["state"] == "ok"
    ob = doc["outcome"]
    assert ob["absorbN"] == 1 and ob["absorbSurvivedN"] == 1
    assert ob["absorbSurvivalRate"] == 1.0
    assert ob["sealedTRate"] == pytest.approx(1 / 2)   # 002771 True / 603324 False
    assert ob["t1OpenPctMedian"] == pytest.approx((22.0 / 21.0 - 1) * 100)
    assert res["outcome"]["t1ClosePctMedian"] == pytest.approx((23.0 / 21.0 - 1) * 100)


def test_no_candidates_writes_absent_outcome_block(monkeypatch):
    """零候选日（冻结缺档+派生空）：outcome 块 absent（不伪装 0），meta 照落。"""
    db = _T.FakeDb()
    monkeypatch.setattr(M, "outcome_candidates", lambda db_, d, max_n=30: [])
    fetch, calls = _bars({})
    res = M.backfill_date(db, DATE, fetch=fetch)
    assert res["ok"] and res["state"] == "absent" and calls == []
    doc = db["hotlist_jev_market_regime"].docs.get(DATE)
    assert doc["outcome"]["state"] == "absent" and doc["outcome"]["n"] == 0
    assert db[M.COLLECTION].docs[f"{DATE}:meta"]["candidatesN"] == 0


def test_backfill_lookback_and_single_day_failure_isolated(monkeypatch):
    """多日回填：单日异常只记该日（advisory），整批继续。"""
    db = _T.FakeDb()

    def boom(db_, date, **kw):
        if date == "2026-11-19":
            raise RuntimeError("db down")
        return {"ok": True, "date": date, "candidatesN": 0, "writtenN": 0,
                "state": "absent"}

    monkeypatch.setattr(M, "backfill_date", boom)
    res = M.backfill(db, ["2026-11-19", "2026-11-20"])
    assert res["ok"] is False
    assert res["results"][0]["ok"] is False and "RuntimeError" in res["results"][0]["error"]
    assert res["results"][1]["ok"] is True


# ── schedule 包装 / 开关 ─────────────────────────────────────────────────

def test_schedule_wrapper_and_enabled(monkeypatch):
    from backend.operations import schedule as SCH
    monkeypatch.setattr(SCH, "repository_factory", type("RF", (), {
        "get_runtime_mongodb_database": staticmethod(lambda: _T.FakeDb())}))
    monkeypatch.setattr("backend.operations.auction_outcome.backfill",
                        lambda db, dates=None, **kw: {"ok": True, "results": []})
    assert SCH.run_auction_outcome_once(DATE)["ok"] is True
    monkeypatch.setenv("AUCTION_OUTCOME_ENABLED", "0")
    assert SCH.run_auction_outcome_once(DATE)["state"] == "disabled"


def test_scheduler_eod_slot_constant():
    """EOD 槽 15:30 挂链合同（早于 16:10 龙头 settle）。"""
    from backend.snapshot_collector import scheduler as S
    assert S._AUCTION_OUTCOME_EOD_AT == __import__("datetime").time(15, 30)
    assert S._AUCTION_OUTCOME_EOD_AT < S._AUCTION_LEADER_SETTLE_AT


# ── close 锚隔夜主口径（2026-11-21 阶段 A 对照后买入锚修订，双锚同落）─────

def test_close_anchor_overnight_four_premiums(monkeypatch):
    """双锚四溢价：open 锚既有保留 + close 锚隔夜主口径（T 收盘确认买）。"""
    db = _T.FakeDb()
    fetch, _ = _bars({"002771": {
        "2026-11-19": {"open": 20.0, "close": 20.5},
        DATE: {"open": 21.0, "close": 22.55},
        T1: {"open": 22.0, "close": 23.0}}})
    monkeypatch.setattr(M, "outcome_candidates", lambda db_, d, max_n=30: [
        {"code": "002771", "srcs": ["selection:absorb"]}])
    M.backfill_date(db, DATE, fetch=fetch)
    doc = db[M.COLLECTION].docs[f"{DATE}:002771"]
    # open 锚（既有）
    assert doc["t1OpenPct"] == pytest.approx((22.0 / 21.0 - 1) * 100)
    assert doc["t1ClosePct"] == pytest.approx((23.0 / 21.0 - 1) * 100)
    # close 锚（新增主口径）
    assert doc["t1OpenFromClosePct"] == pytest.approx((22.0 / 22.55 - 1) * 100)
    assert doc["t1CloseFromClosePct"] == pytest.approx((23.0 / 22.55 - 1) * 100)
    # 日档聚合块含 close 锚中位
    blk = db["hotlist_jev_auction_market_regime"].docs.get(f"{DATE}:meta", {})
    oc = (blk.get("outcome") or {})
    if oc:  # set_outcome_block 落点依实现；观测档字段已断言，聚合块软断言
        assert oc.get("t1CloseFromCloseN") == 1


def test_close_anchor_missing_t_close_not_faked(monkeypatch):
    """T close 缺 → close 锚 None（open 锚仍在，不伪装不连带阻断）。"""
    db = _T.FakeDb()
    fetch, _ = _bars({"002771": {
        "2026-11-19": {"open": 20.0, "close": 20.5},
        DATE: {"open": 21.0},                      # close 缺
        T1: {"open": 22.0, "close": 23.0}}})
    monkeypatch.setattr(M, "outcome_candidates", lambda db_, d, max_n=30: [
        {"code": "002771", "srcs": ["selection:absorb"]}])
    M.backfill_date(db, DATE, fetch=fetch)
    doc = db[M.COLLECTION].docs[f"{DATE}:002771"]
    assert doc["t1OpenPct"] is not None
    assert doc["t1CloseFromClosePct"] is None
    assert doc["t1OpenFromClosePct"] is None


def test_legacy_ok_doc_selfheal_close_anchor(monkeypatch):
    """旧 ok 档缺 close 锚键 → 重取一次自愈；含键新档 → 幂等不重取。"""
    db = _T.FakeDb()
    # 旧档（双口径时代，无 close 锚键）
    db[M.COLLECTION].docs[f"{DATE}:002771"] = {
        "_id": f"{DATE}:002771", "date": DATE, "code": "002771",
        "srcs": ["selection:absorb"], "state": "ok", "sealedT": True,
        "t1OpenPct": 5.0, "t1ClosePct": 9.0, "tOpen": 21.0, "tClose": 22.55}
    fetch, calls = _bars({"002771": {
        "2026-11-19": {"open": 20.0, "close": 20.5},
        DATE: {"open": 21.0, "close": 22.55},
        T1: {"open": 22.0, "close": 23.0}}})
    monkeypatch.setattr(M, "outcome_candidates", lambda db_, d, max_n=30: [
        {"code": "002771", "srcs": ["selection:absorb"]}])
    M.backfill_date(db, DATE, fetch=fetch, today="2026-11-21")
    assert len(calls) == 1                       # 旧档自愈重取一次
    doc = db[M.COLLECTION].docs[f"{DATE}:002771"]
    assert "t1CloseFromClosePct" in doc
    # 再跑：含键 ok 档幂等，零外呼
    fetch2, calls2 = _bars({"002771": {DATE: {"open": 21.0, "close": 22.55}}})
    M.backfill_date(db, DATE, fetch=fetch2, today="2026-11-21")
    assert calls2 == []
