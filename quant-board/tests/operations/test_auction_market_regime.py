# -*- coding: utf-8 -*-
"""marketRegime 日级终值档测试（2026-11-21 用户裁决，后续项 6 + 项 1 落点）。

写路径 A（盘中，单写者=label run）：正常路径复用 tstate 聚合块；推送缺席日
独立派生（修复项 6：推送源缺席不再连带温度计缺席）；终值未覆盖 →
pending_terminal 披露档不落伪 0；序列缺席 → absent 档照落（fail-visible）。
写路径 B：outcome 块增量更新，不碰基础块；基础块缺席日 outcome 独立落库。
零真实 jev / 零网络（AGENTS §1.2-7），全 monkeypatch/假库。
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import auction_leader_label as L
from backend.operations import auction_market_regime as MR

# 复用既有全假 harness（FakeDb/_push/seed/env fixture），避免双份假件漂移
_spec = importlib.util.spec_from_file_location(
    "_auction_label_harness", Path(__file__).with_name("test_auction_leader_label.py"))
_T = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_T)
DATE = _T.DATE


@pytest.fixture()
def env(monkeypatch):
    db, calls = _T.env.__wrapped__(monkeypatch)
    yield db, calls


# ── 写路径 A：显式块（label run 正常路径）────────────────────────────────────

def test_write_daily_from_block_upsert():
    db = _T.FakeDb()
    block = {"everSealedN": 61, "lockShare": 0.0328, "pureOrderN": 25,
             "pureOrderShare": 0.4098, "ddMedian": 1.1, "ddP75": 1.34,
             "guardHitsTotal": 2, "jjTurnoverMedian": 0.056, "lockMddMax": 45.29}
    r = MR.write_daily_market_regime(db, DATE, block=block, form_tags={"absorb": 1},
                                     guard_hits={"thin": 2}, caliber="terminal",
                                     mapped_n=61, universe_n=183, src="label_run")
    assert r["ok"] and r["state"] == "ok"
    doc = db[MR.COLLECTION].docs[DATE]
    assert doc["_id"] == DATE and doc["src"] == "label_run"
    assert doc["base"] == block and doc["caliber"] == "terminal"
    assert doc["outcome"] is None and doc["outcomeUpdatedAt"] is None
    # 幂等 upsert：重跑覆写基础块；outcome 块不被路径 A 清掉（写路径 B 单独）
    MR.set_outcome_block(db, DATE, {"absorbN": 1, "absorbSurvivalRate": 100.0})
    before = doc["computedAt"]
    MR.write_daily_market_regime(db, DATE, block={**block, "everSealedN": 62},
                                 src="label_run")
    doc2 = db[MR.COLLECTION].docs[DATE]
    assert doc2["base"]["everSealedN"] == 62
    assert doc2["outcome"] == {"absorbN": 1, "absorbSurvivalRate": 100.0}, \
        "路径 A 重写不得清 outcome 块（既有事实保留）"
    assert doc2["computedAt"] >= before


def test_write_daily_block_absent_no_fake():
    """roster 缺席（block=None 非 standalone）→ absent 披露档，不伪装 0。"""
    db = _T.FakeDb()
    r = MR.write_daily_market_regime(db, DATE, block=None, src="label_run")
    assert r["ok"] and r["state"] == "absent"
    doc = db[MR.COLLECTION].docs[DATE]
    assert doc["state"] == "absent" and "base" not in doc


# ── 写路径 A：独立派生（推送缺席日，修复项 6）────────────────────────────────

def test_write_daily_standalone_terminal_regime():
    """推送缺席日：序列+matched 档在场 → 独立派生落终值基础块（纯库读零外呼）。"""
    db = _T.FakeDb()
    rows = {"603135": {"start_time": "09:15:00", "end_time": "09:25:05",
                       "first_amount": 2_116_000.0, "last_amount": 2_116_000.0,
                       "jj_percent": -2.36, "jj_amount": 3_310_000.0}}
    _T._seed_series(db, _T._series_doc(DATE, rows))
    _T._seed_matched(db, DATE, rows)
    r = MR.write_daily_market_regime(db, DATE, src="standalone_push_missing",
                                     standalone=True)
    assert r["ok"] and r["state"] == "ok" and r["src"] == "standalone_push_missing"
    doc = db[MR.COLLECTION].docs[DATE]
    assert doc["caliber"] == "terminal" and doc["base"]["everSealedN"] >= 0
    # 单源：与 trial_strength_roster 直算同值（禁第二套聚合；派生行=derive 产物）
    from backend.analysis.hotlist.auction_strength import trial_strength_roster
    from backend.operations.auction_trial_derive import derive_trial_rows_from_series
    drows, _ = derive_trial_rows_from_series(db, DATE)
    _, tstate = trial_strength_roster(db, DATE, drows, caliber="terminal")
    assert doc["base"] == tstate["marketRegime"]
    # formTags None 键序列化为 "none"（BSON 键合同，读侧注记同义）
    expected_tags = {("none" if k is None else k): v
                     for k, v in tstate["formTags"].items()}
    assert doc["formTags"] == expected_tags


def test_write_daily_standalone_absent_series():
    """序列档缺席 → absent 档照落（缺席是事实，不是无档）。"""
    db = _T.FakeDb()
    r = MR.write_daily_market_regime(db, DATE, src="standalone_push_missing",
                                     standalone=True)
    assert r["ok"] and r["state"] == "absent"
    doc = db[MR.COLLECTION].docs[DATE]
    assert doc["state"] == "absent" and "base" not in doc
    assert doc["deriveState"]["state"] == "absent"


def test_write_daily_standalone_pending_terminal_no_fake_zero():
    """终值未覆盖（matched 缺席）→ pending_terminal 披露档；process 口径
    lockShare/占有率=伪装 0，基础块不落（终值权威语义）。"""
    db = _T.FakeDb()
    rows = {"603135": {"start_time": "09:15:00", "end_time": "09:25:05",
                       "first_amount": 2_116_000.0, "last_amount": 2_116_000.0,
                       "jj_percent": -2.36, "jj_amount": 3_310_000.0}}
    _T._seed_series(db, _T._series_doc(DATE, rows))
    r = MR.write_daily_market_regime(db, DATE, src="standalone_push_missing",
                                     standalone=True)
    assert r["ok"] and r["state"] == "pending_terminal"
    doc = db[MR.COLLECTION].docs[DATE]
    assert doc["caliber"] == "process" and "base" not in doc
    assert doc["note"] and "不伪装" in doc["note"]


# ── 写路径 B：outcome 块 ─────────────────────────────────────────────────────

def test_set_outcome_block_without_base_independent_track():
    """基础块缺席日 outcome 照落（独立轨道不连带清空，§3.1）。"""
    db = _T.FakeDb()
    r = MR.set_outcome_block(db, DATE, {"state": "absent", "reason": "no_candidates"})
    assert r["ok"] and r["hadBase"] is False
    doc = db[MR.COLLECTION].docs[DATE]
    assert doc["outcome"] == {"state": "absent", "reason": "no_candidates"}
    assert doc["outcomeUpdatedAt"]


# ── label run 集成（写路径 A 挂点）───────────────────────────────────────────

def test_label_run_writes_daily_regime_normal_path(env):
    db, calls = env
    rows = {"603135": {"start_time": "09:15:00", "end_time": "09:25:05",
                       "first_amount": 2_116_000.0, "last_amount": 2_116_000.0,
                       "jj_percent": -2.36, "jj_amount": 3_310_000.0}}
    _T._seed_series(db, _T._series_doc(DATE, rows))
    _T._seed_matched(db, DATE, rows)
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"]
    doc = db[MR.COLLECTION].docs[DATE]
    assert doc["src"] == "label_run"
    assert doc["outcome"] is None
    # 单源：日档基础块 == selection 冻结档 marketRegime（同一聚合实现）
    frozen = db[L.SELECTION_FREEZE_COLLECTION].docs[DATE]
    assert doc["base"] == frozen["selection"]["marketRegime"]


def test_label_run_dry_run_no_daily_write(env):
    db, calls = env
    L.run(DATE, dry_run=True)
    assert MR.COLLECTION not in db.cols or db[MR.COLLECTION].docs == {}


def test_push_missing_day_still_writes_daily_regime(env, monkeypatch):
    """修复项 6 核心断言：推送源缺席早退日，温度计日档仍落库（独立派生）。"""
    db, calls = env
    writer_calls: list[dict] = []
    orig = MR.write_daily_market_regime

    def spy(db_, date, **kw):
        writer_calls.append(kw)
        return orig(db_, date, **kw)

    monkeypatch.setattr(L, "write_daily_market_regime", spy)
    rows = {"603135": {"start_time": "09:15:00", "end_time": "09:25:05",
                       "first_amount": 2_116_000.0, "last_amount": 2_116_000.0,
                       "jj_percent": -2.36, "jj_amount": 3_310_000.0}}
    _T._seed_series(db, _T._series_doc(DATE, rows))
    _T._seed_matched(db, DATE, rows)
    db["kpl_live_daily"].docs[DATE]["auctionPush"]["stocks"] = []
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] and res["skippedReason"] == "auction_push_missing"
    assert calls == []                     # 零 jev
    assert writer_calls == [{"src": "standalone_push_missing", "standalone": True}]
    doc = db[MR.COLLECTION].docs[DATE]     # 温度计不再连带缺席（项 6 修复）
    assert doc["src"] == "standalone_push_missing" and doc["state"] == "ok"
    assert doc["caliber"] == "terminal"


def test_push_missing_day_no_series_absent_regime_doc(env):
    """推送缺席且序列也缺席 → absent 披露档照落（缺席是事实不是无档）。"""
    db, calls = env
    db["kpl_live_daily"].docs[DATE]["auctionPush"]["stocks"] = []
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"] and res["skippedReason"] == "auction_push_missing"
    doc = db[MR.COLLECTION].docs[DATE]
    assert doc["state"] == "absent" and "base" not in doc
    assert doc["src"] == "standalone_push_missing"
