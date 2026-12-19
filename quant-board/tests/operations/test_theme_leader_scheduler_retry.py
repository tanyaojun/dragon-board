# -*- coding: utf-8 -*-
"""题材龙头挂链（theme_leader_label）调度槽的重试门控。

首跑后仍有零 usage 的 degraded 档（请求未送达的纯传输失败）、或通道中止留有未投喂档
→ 不记终态，按限次退避重试补齐（子进程幂等，非强制重跑只重投零 usage 的 degraded 档
与未投喂档）；全量收口才记终态。零真实 jev / 零网络，全 monkeypatch/假库。
"""
from __future__ import annotations

import asyncio
import datetime
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.snapshot_collector import scheduler as S

KEY = "theme_leader_label"
DATE = "2026-12-15"
RUN_STATE_COL = S._LABEL_RUN_STATE_COLLECTION

PARTIAL = {"ok": True, "date": DATE, "labeled": 14, "degraded": 2, "degradedZeroUsage": 2,
           "tokensUsed": 70458}
HEALED = {"ok": True, "date": DATE, "labeled": 2, "degraded": 0, "degradedZeroUsage": 0,
          "tokensUsed": 11000}
ABORTED = {"ok": True, "date": DATE, "labeled": 3, "degraded": 2, "degradedZeroUsage": 2,
           "aborted": "channel_unreachable", "remaining": 5}


class _Col:
    def __init__(self):
        self.docs: dict[str, dict] = {}

    def find_one(self, flt, *args, **kwargs):
        return self.docs.get(flt["_id"])

    def update_one(self, flt, update, upsert=False):
        self.docs.setdefault(flt["_id"], {"_id": flt["_id"]}).update(update.get("$set") or {})


class _Db:
    def __init__(self):
        self.cols: dict[str, _Col] = {}

    def __getitem__(self, name):
        return self.cols.setdefault(name, _Col())


def _now(h: int, m: int, s: int = 0) -> datetime.datetime:
    return datetime.datetime(2026, 12, 15, h, m, s, tzinfo=S.TZ_SHANGHAI)


@pytest.fixture()
def state_db(monkeypatch):
    db = _Db()
    monkeypatch.setattr(S, "_label_run_state_db", lambda: db)
    return db


def _tick(state, now, results: list, runs: list) -> types.SimpleNamespace:
    """跑一次调度槽；results 逐次作为 run_once 返回值（末项重复）。"""
    sched = types.SimpleNamespace(_theme_leader_last=None)

    def run_once(date):
        runs.append(date)
        return results[min(len(runs), len(results)) - 1]

    asyncio.run(S._theme_leader_slot_tick(sched, state, now, DATE, run_once))
    return sched


def _retry_kwargs(now: datetime.datetime) -> dict:
    return {"max_attempts": S._THEME_LEADER_MAX_ATTEMPTS,
            "retry_after_s": S._THEME_LEADER_RETRY_AFTER.total_seconds(),
            "now": now}


# ── 收口判据 ───────────────────────────────────────────────────────────────

def test_satisfied_only_when_fully_recovered():
    """收口 = 子进程成功 ∧ 未中止 ∧ 无零 usage 的 degraded 档。"""
    assert S._theme_leader_run_satisfied(HEALED) is True
    assert S._theme_leader_run_satisfied(
        {"ok": True, "skipped": True, "reason": "non_trading_day"}) is True
    # 有 usage 的 degraded（模型侧异常）：重投同样耗 token，不当晚重试，归龙虎榜补齐链
    assert S._theme_leader_run_satisfied(
        {"ok": True, "labeled": 3, "degraded": 1, "degradedZeroUsage": 0}) is True
    # 旧形状结果（无 degradedZeroUsage 字段）兼容
    assert S._theme_leader_run_satisfied({"ok": True, "labeled": 3, "degraded": 0}) is True


def test_not_satisfied_when_zero_usage_degraded_or_aborted_or_failed():
    assert S._theme_leader_run_satisfied(PARTIAL) is False
    assert S._theme_leader_run_satisfied(ABORTED) is False
    assert S._theme_leader_run_satisfied(
        {"ok": False, "date": DATE, "error": {"code": "theme_leader_failed"}}) is False
    assert S._theme_leader_run_satisfied(None) is False


# ── 调度槽行为 ─────────────────────────────────────────────────────────────

def test_partial_degraded_first_run_stays_retry_due_until_healed(state_db):
    """部分 degraded：首跑不记终态 → 间隔满后重试（只补未投喂与零 usage degraded 档）→ 补齐后终态。"""
    state, runs = {"done": set()}, []
    sched = _tick(state, _now(17, 30), [PARTIAL, PARTIAL, HEALED], runs)
    assert runs == [DATE] and "theme_leader_label" in state["done"]
    assert state["theme_leader_attempts"] == 1
    # 状态展示如实：有档成功（ok=True）且有 degraded，不伪装成整链失败
    assert sched._theme_leader_last["ok"] is True and sched._theme_leader_last["degraded"] == 2
    doc = state_db[RUN_STATE_COL].docs[f"{KEY}:{DATE}"]
    assert doc["attempts"] == 1 and doc["lastOk"] is False, "部分 degraded 不得记终态"

    _tick(state, _now(17, 39, 59), [PARTIAL, PARTIAL, HEALED], runs)
    assert len(runs) == 1, "重试间隔未满不派发"
    _tick(state, _now(17, 40, 0), [PARTIAL, PARTIAL, HEALED], runs)
    assert len(runs) == 2 and state["theme_leader_attempts"] == 2
    _tick(state, _now(17, 50, 0), [PARTIAL, PARTIAL, HEALED], runs)
    assert len(runs) == 3

    _tick(state, _now(19, 0), [PARTIAL, PARTIAL, HEALED], runs)
    assert len(runs) == 3, "补齐收口后为终态，不再派发"
    doc = state_db[RUN_STATE_COL].docs[f"{KEY}:{DATE}"]
    assert doc["lastOk"] is True and doc["attempts"] == 3
    assert [h["ok"] for h in doc["attemptHistory"]] == [False, False, True]
    assert doc["attemptHistory"][0]["result"]["degradedZeroUsage"] == 2


def test_aborted_run_with_remaining_docs_is_retried(state_db):
    """通道中止但已有成功档（ok=True）：仍有未投喂档，不得记终态。"""
    state, runs = {"done": set()}, []
    _tick(state, _now(17, 30), [ABORTED, HEALED], runs)
    doc = state_db[RUN_STATE_COL].docs[f"{KEY}:{DATE}"]
    assert doc["lastOk"] is False
    assert S._persisted_retry_due(KEY, DATE, **_retry_kwargs(_now(17, 30, 30))) is False
    assert S._persisted_retry_due(KEY, DATE, **_retry_kwargs(_now(17, 40, 30))) is True
    _tick(state, _now(17, 41), [ABORTED, HEALED], runs)
    assert len(runs) == 2
    assert state_db[RUN_STATE_COL].docs[f"{KEY}:{DATE}"]["lastOk"] is True


def test_fully_ok_first_run_is_terminal(state_db):
    """全量 ok：首跑即终态，不重试（防重复烧 jev token）。"""
    state, runs = {"done": set()}, []
    _tick(state, _now(17, 30), [HEALED], runs)
    _tick(state, _now(17, 45), [HEALED], runs)
    _tick(state, _now(23, 0), [HEALED], runs)
    assert len(runs) == 1
    assert state_db[RUN_STATE_COL].docs[f"{KEY}:{DATE}"]["lastOk"] is True


def test_attempts_exhausted_stops_retrying(state_db):
    """重试用尽（_THEME_LEADER_MAX_ATTEMPTS）：不再派发，留待龙虎榜补齐链。"""
    state, runs = {"done": set()}, []
    _tick(state, _now(17, 30), [PARTIAL], runs)
    for minute in (40, 50):
        _tick(state, _now(17, minute), [PARTIAL], runs)
    assert len(runs) == S._THEME_LEADER_MAX_ATTEMPTS == 3
    _tick(state, _now(18, 10), [PARTIAL], runs)
    assert len(runs) == 3
    doc = state_db[RUN_STATE_COL].docs[f"{KEY}:{DATE}"]
    assert doc["attempts"] == 3 and doc["lastOk"] is False
