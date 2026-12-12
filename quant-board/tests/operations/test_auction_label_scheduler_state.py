# -*- coding: utf-8 -*-
"""竞价龙头调度器三缺陷修复测试（A+B+C，2026-11-19 用户裁决，方案
docs/hotlist-jev/auction-leader-label-scheduler-fix-plan-20261119.md）。

A：日级 run 状态持久化（hotlist_jev_label_run_state）——重启后不再 first_run 补跑；
   失败后依持久化 attempts/lastOk/lastAt 判重试；status attempt 跨重启不回退。
B：窗上界 09:35——窗外一律不跑（含重启 first_run），一次性 abandoned_window 终态；
   09:30:20 重试在窗内可执行。
C：当日人群冻结（hotlist_jev_auction_leader_selections）——首跑成功写冻结档；
   重试人群不变不加新股；dry_run 不写；force 绕过并披露 forcedOutsideSelection。
零真实 jev / 零网络（AGENTS §1.2-7），全 monkeypatch/假库。
"""
from __future__ import annotations

import asyncio
import datetime
import importlib.util
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import auction_leader_label as L
from backend.snapshot_collector import scheduler as S

# 复用既有全假 harness（FakeDb/_push/env fixture），避免双份假件漂移
_spec = importlib.util.spec_from_file_location(
    "_auction_label_harness", Path(__file__).with_name("test_auction_leader_label.py"))
_T = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_T)
DATE = _T.DATE

RUN_STATE_COL = "hotlist_jev_label_run_state"
FREEZE_COL = "hotlist_jev_auction_leader_selections"
KEY = "auction_leader_label"


def _now(h: int, m: int, s: int = 0) -> datetime.datetime:
    return datetime.datetime(2026, 11, 20, h, m, s, tzinfo=S.TZ_SHANGHAI)


def _no_run(date: str) -> dict:
    raise AssertionError("run_once 不得被调用")


def _retry_kwargs(now: datetime.datetime) -> dict:
    return {"max_attempts": S._AUCTION_LEADER_MAX_ATTEMPTS,
            "retry_after_s": S._AUCTION_LEADER_RETRY_AFTER.total_seconds(),
            "now": now}


@pytest.fixture()
def state_db(monkeypatch):
    db = _T.FakeDb()
    monkeypatch.setattr(S, "_label_run_state_db", lambda: db)
    return db


def _fake_sched() -> types.SimpleNamespace:
    return types.SimpleNamespace(_auction_leader_last=None)


# ── A：日级 run 状态持久化 ────────────────────────────────────────────────────

def test_a_persisted_ok_blocks_first_run_after_restart(state_db):
    # 重启前：首跑成功落账
    S._label_state_mark_result(KEY, DATE, attempts=1, ok=True,
                               result={"ok": True, "leaders": 2}, now=_now(9, 26))
    # 重启后：内存 state 全清（模拟重启），first_run 不再为 True（D1 根治）
    first, doc = S._persisted_first_run(KEY, DATE, in_memory_done=False)
    assert first is False and doc is not None
    assert doc["lastOk"] is True and doc["attempts"] == 1
    # lastOk=True 终态 → retry_due 也不满足（不补跑、不烧 jev token）
    assert S._persisted_retry_due(KEY, DATE, **_retry_kwargs(_now(12, 33))) is False


def test_a_failed_attempt_retries_by_persisted_interval_only(state_db):
    # 执行前预写（崩溃也留痕）：attempts=1、lastAt=09:25:20
    S._label_state_mark_attempt(KEY, DATE, now=_now(9, 25, 20))
    S._label_state_mark_result(KEY, DATE, attempts=1, ok=False,
                               result={"ok": False}, now=_now(9, 25, 20))
    # 重启后（内存全清）：已跑标记在场 → 非 first_run
    first, doc = S._persisted_first_run(KEY, DATE, in_memory_done=False)
    assert first is False and doc["attempts"] == 1
    # 重试间隔未满足 → 不重试；满足 → 重试（90s 快速重试，2026-11-25 裁决）
    assert S._persisted_retry_due(KEY, DATE, **_retry_kwargs(_now(9, 26))) is False
    assert S._persisted_retry_due(KEY, DATE, **_retry_kwargs(_now(9, 26, 50))) is True
    # 3 次用尽 → 当日不再重试
    S._label_state_mark_attempt(KEY, DATE, now=_now(9, 26, 50))
    S._label_state_mark_attempt(KEY, DATE, now=_now(9, 28, 20))
    doc = state_db[RUN_STATE_COL].docs[f"{KEY}:{DATE}"]
    assert doc["attempts"] == 3
    assert S._persisted_retry_due(KEY, DATE, **_retry_kwargs(_now(9, 45))) is False


def _seed_matched(db, date: str = DATE, rows: dict | None = None) -> None:
    """撮合终值档种子（就绪屏障判据=kpl_auction_matched.rows 非空）。"""
    db["kpl_auction_matched"].docs[date] = {
        "_id": date, "rows": rows if rows is not None else {"603135": {"pct": 1.0}}}


def test_a_first_run_prewrite_marks_attempt_before_run(state_db):
    state = {"date": DATE, "done": set()}
    ran: list[str] = []

    def run_once(date: str) -> dict:   # 同步可调用（生产为 run_auction_leader_label_once，to_thread）
        # run 执行时预写必须已落库（崩溃窗口内 attempts 可见）
        doc = state_db[RUN_STATE_COL].docs[f"{KEY}:{date}"]
        assert doc["attempts"] == 1 and doc["lastOk"] is False
        ran.append(date)
        return {"ok": True, "leaders": 1}

    _seed_matched(state_db)   # 撮合档就绪：屏障放行
    sched = _fake_sched()
    asyncio.run(S._auction_leader_slot_tick(sched, state, _now(9, 25, 20), DATE, run_once))
    assert ran == [DATE]
    doc = state_db[RUN_STATE_COL].docs[f"{KEY}:{DATE}"]
    assert doc["attempts"] == 1 and doc["lastOk"] is True and doc["firstRunAt"]
    assert state["done"] == {KEY}
    assert sched._auction_leader_last["attempt"] == 1


# ── A（review 补）：读失败与无档严格区分 ─────────────────────────────

def test_a_load_failed_is_undecidable_never_runs(monkeypatch):
    """review 修复（2026-11-19）：读失败与无档严格区分——无档才允许 first_run；
    不可判定（DB 故障叠加重启）本 tick 跳过，防 theme 链（≈112k tokens/次）
    经此侧门误跑（D1 复发向量）。"""
    def boom():
        raise RuntimeError("mongo down")
    monkeypatch.setattr(S, "_label_run_state_db", boom)
    state = {"date": DATE, "done": set()}
    asyncio.run(S._auction_leader_slot_tick(_fake_sched(), state, _now(9, 25, 20),
                                            DATE, _no_run))
    # 未执行、未预写、内存 done 不置位（下一 tick DB 恢复后自然续上）
    assert state["done"] == set()
    assert "auction_leader_attempts" not in state


def test_a_status_seed_restores_attempt_across_restart(state_db):
    # 重启前尝试失败（间隔未到即重启）
    S._label_state_mark_attempt(KEY, DATE, now=_now(9, 25, 20))
    S._label_state_mark_result(KEY, DATE, attempts=1, ok=False,
                               result={"ok": False}, now=_now(9, 25, 21))
    state = {"date": DATE, "done": set()}
    sched = _fake_sched()

    async def run_once(date: str) -> dict:
        raise AssertionError("重试间隔未到不得执行")

    asyncio.run(S._auction_leader_slot_tick(sched, state, _now(9, 26), DATE,
                                            lambda d: (_ for _ in ()).throw(AssertionError("重试间隔未到不得执行"))))
    # status 端点 attempt 跨重启不回退（§4 实弹判据）：持久化 attempt 种子回填
    assert sched._auction_leader_last["attempt"] == 1
    assert sched._auction_leader_last["restoredFromRunState"] is True
    assert sched._auction_leader_last["ok"] is False


# ── B：窗上界 09:35 ──────────────────────────────────────────────────────────

def test_b_out_of_window_abandons_once_and_never_runs(state_db):
    ran: list[str] = []

    def run_once(date: str) -> dict:
        ran.append(date)
        return {"ok": True}

    state = {"date": DATE, "done": set()}
    sched = _fake_sched()
    # 重启后 09:46（窗上界 09:45 后首跑场景）→ 不执行 + abandoned_window 终态落库（D2 根治）
    asyncio.run(S._auction_leader_slot_tick(sched, state, _now(9, 46), DATE, run_once))
    assert ran == []
    doc = state_db[RUN_STATE_COL].docs[f"{KEY}:{DATE}"]
    assert doc["abandonedWindow"] is True
    assert doc["lastResult"]["state"] == "abandoned_window"
    assert doc["lastOk"] is False
    # 终态在场 → 再次 tick（12:33）不重复写、不执行
    asyncio.run(S._auction_leader_slot_tick(sched, state, _now(12, 33), DATE, run_once))
    assert ran == []
    assert len(state_db[RUN_STATE_COL].docs) == 1


def test_b_retry_inside_window_runs(state_db):
    # 首跑 09:25:20 失败 → 09:30:20 重试在窗内可执行
    S._label_state_mark_attempt(KEY, DATE, now=_now(9, 25, 20))
    S._label_state_mark_result(KEY, DATE, attempts=1, ok=False,
                               result={"ok": False}, now=_now(9, 25, 20))
    ran: list[str] = []

    def run_once(date: str) -> dict:
        ran.append(date)
        return {"ok": True}

    state = {"date": DATE, "done": set()}
    sched = _fake_sched()
    asyncio.run(S._auction_leader_slot_tick(sched, state, _now(9, 30, 20), DATE, run_once))
    assert ran == [DATE]
    doc = state_db[RUN_STATE_COL].docs[f"{KEY}:{DATE}"]
    assert doc["attempts"] == 2 and doc["lastOk"] is True


def test_b_window_boundary_0945_exactly_abandons(state_db):
    ran: list[str] = []

    def run_once(date: str) -> dict:
        ran.append(date)
        return {"ok": True}

    state = {"date": DATE, "done": set()}
    asyncio.run(S._auction_leader_slot_tick(_fake_sched(), state, _now(9, 45, 0),
                                            DATE, run_once))
    assert ran == []
    assert state_db[RUN_STATE_COL].docs[f"{KEY}:{DATE}"]["abandonedWindow"] is True


def test_b_abandoned_terminal_guard_survives_restart(state_db):
    # 第一次 tick：窗外放弃落终态
    asyncio.run(S._auction_leader_slot_tick(_fake_sched(), {"date": DATE, "done": set()},
                                            _now(9, 46), DATE, _no_run))
    assert state_db[RUN_STATE_COL].docs[f"{KEY}:{DATE}"]["abandonedWindow"] is True
    # 重启：全新 state dict（内存 abandoned 标记丢失），持久层终态守卫仍挡住
    # （不重复写、不执行）——直测 _label_state_terminal，不依赖内存守卫
    fresh = {"date": DATE, "done": set()}
    asyncio.run(S._auction_leader_slot_tick(_fake_sched(), fresh, _now(12, 33),
                                            DATE, _no_run))
    assert len(state_db[RUN_STATE_COL].docs) == 1


def test_b_window_constants_contract():
    assert S._AUCTION_LEADER_LABEL_AT == datetime.time(9, 25, 20)
    assert S._AUCTION_LEADER_WINDOW_END == datetime.time(9, 45)
    assert S._AUCTION_LEADER_MAX_ATTEMPTS == 3
    assert S._AUCTION_LEADER_RETRY_AFTER == datetime.timedelta(seconds=90)


def test_matched_morning_slot_constants_contract():
    """2026-11-20 用户裁决：Type=7 增挂 09:26 早盘槽（撮合 09:25:00 完成后）。
    16:10 结局回填/终值档自愈槽已拆除（2026-11-30 裁决：收盘后不自动跑竞价链）。"""
    assert S._AUCTION_MATCHED_MORNING_AT == datetime.time(9, 26)
    assert not hasattr(S, "_AUCTION_LEADER_SETTLE_AT")


# ── 晨跑槽撮合档就绪屏障（09:30 前未就绪顺延不计 attempt）─────────────────

def test_barrier_not_ready_before_0930_defers_without_attempt(state_db):
    """09:25:34 撮合档缺席 → 不派发、不计 attempt、不置 done；
    sched._auction_leader_last 披露 matched_not_ready。"""
    ran: list[str] = []

    def run_once(date: str) -> dict:
        ran.append(date)
        return {"ok": True}

    state = {"date": DATE, "done": set()}
    sched = _fake_sched()
    asyncio.run(S._auction_leader_slot_tick(sched, state, _now(9, 25, 34), DATE, run_once))
    assert ran == []
    assert KEY not in state["done"]
    assert "auction_leader_attempts" not in state
    assert state_db[RUN_STATE_COL].docs == {}   # 不计 attempt（无预写）
    assert sched._auction_leader_last["matched_not_ready"] is True


def test_barrier_ready_dispatches_immediately(state_db):
    """当日 kpl_auction_matched.rows 非空 → 09:25 槽照常派发（attempt=1）。"""
    _seed_matched(state_db)
    ran: list[str] = []

    def run_once(date: str) -> dict:
        ran.append(date)
        return {"ok": True, "leaders": 1}

    state = {"date": DATE, "done": set()}
    sched = _fake_sched()
    asyncio.run(S._auction_leader_slot_tick(sched, state, _now(9, 25, 34), DATE, run_once))
    assert ran == [DATE]
    doc = state_db[RUN_STATE_COL].docs[f"{KEY}:{DATE}"]
    assert doc["attempts"] == 1 and doc["lastOk"] is True


def test_barrier_after_0930_dispatches_degraded(state_db):
    """09:30:00 复用审计窗止点：仍未就绪照常派发（读侧只认终值来源，产出降级
    披露不出现撮合前值，宁产不弃）；09:30 后屏障不再拦截。"""
    ran: list[str] = []

    def run_once(date: str) -> dict:
        ran.append(date)
        return {"ok": True, "leaders": 1}

    state = {"date": DATE, "done": set()}
    sched = _fake_sched()
    asyncio.run(S._auction_leader_slot_tick(sched, state, _now(9, 31), DATE, run_once))
    assert ran == [DATE]
    assert not sched._auction_leader_last.get("matched_not_ready")


def test_barrier_read_failure_treated_as_not_ready(state_db, monkeypatch):
    """就绪判据读不可判（DB 故障）→ 按未就绪顺延，调度循环不炸、不派发。"""
    def boom():
        raise RuntimeError("mongo down")
    monkeypatch.setattr(S, "_label_run_state_db", boom)
    ran: list[str] = []

    def run_once(date: str) -> dict:
        ran.append(date)
        return {"ok": True}

    state = {"date": DATE, "done": set()}
    asyncio.run(S._auction_leader_slot_tick(_fake_sched(), state, _now(9, 25, 34),
                                            DATE, run_once))
    assert ran == [] and KEY not in state["done"]
    assert "auction_leader_attempts" not in state


# ── 早盘升级槽窗内重试（[09:26, 09:30) 未成功逐分钟重试，成功才记 done）─────

def _mtm_state() -> dict:
    return {"date": DATE, "done": set()}


def test_morning_slot_retries_until_success(monkeypatch):
    """未成功 09:27 逐分钟重试；成功后才记 done 不再触发。"""
    calls: list[dict] = []
    results = iter([{"ok": False, "state": "fetch_failed"},
                    {"ok": False, "state": "fetch_failed"},
                    {"ok": True}])

    def fake_run(date, upgrade_gate=False):
        calls.append({"date": date, "upgrade_gate": upgrade_gate})
        return next(results)

    monkeypatch.setattr("backend.operations.schedule.run_auction_matched_once", fake_run)
    sched = types.SimpleNamespace(_auction_matched_last=None)
    state = _mtm_state()
    asyncio.run(S._auction_matched_morning_slot_tick(sched, state, _now(9, 26), DATE))
    asyncio.run(S._auction_matched_morning_slot_tick(sched, state, _now(9, 27), DATE))
    asyncio.run(S._auction_matched_morning_slot_tick(sched, state, _now(9, 28), DATE))
    asyncio.run(S._auction_matched_morning_slot_tick(sched, state, _now(9, 29), DATE))
    assert len(calls) == 3, "成功后不再触发"
    assert all(c["upgrade_gate"] for c in calls)
    assert state["done"] == {"auction_matched_morning"}
    assert sched._auction_matched_last["ok"] is True
    assert sched._auction_matched_last["slot"] == "morning"


def test_morning_slot_stops_after_0930(monkeypatch):
    """09:30 窗口关闭：窗外（含 09:30:00 整点）不再触发，done 不置位。"""
    calls: list = []

    def fake_run(date, upgrade_gate=False):
        calls.append(date)
        return {"ok": False}

    monkeypatch.setattr("backend.operations.schedule.run_auction_matched_once", fake_run)
    sched = types.SimpleNamespace(_auction_matched_last=None)
    state = _mtm_state()
    for hm in ((9, 30, 0), (9, 31, 0)):
        asyncio.run(S._auction_matched_morning_slot_tick(sched, state, _now(*hm), DATE))
    assert calls == [] and state["done"] == set()


def test_morning_slot_before_0926_never_fires(monkeypatch):
    """09:26 前不触发（闸门槽 09:25:35 先供给）。"""
    def fake_run(date, upgrade_gate=False):
        raise AssertionError("09:26 前不得触发")
    monkeypatch.setattr("backend.operations.schedule.run_auction_matched_once", fake_run)
    sched = types.SimpleNamespace(_auction_matched_last=None)
    state = _mtm_state()
    asyncio.run(S._auction_matched_morning_slot_tick(sched, state, _now(9, 25, 40), DATE))
    assert state["done"] == set()


def test_matched_gate_slot_constants_contract():
    """09:25:35 闸门槽先于 09:26 晨盘槽供给终值（撮合终值档先于试盘读窗冻结）。"""
    assert S._AUCTION_MATCHED_GATE_AT == datetime.time(9, 25, 35)
    assert S._AUCTION_MATCHED_GATE_AT < S._AUCTION_MATCHED_MORNING_AT


def test_mbl_frozen_floor_contract():
    """冻结下界槽时点两侧合同（审计直采已移交采集器 09:26 槽）：
    ≥ 撮合后逐股公布完成实测上界（更早=盘前虚拟态入档风险），≤ 上界 + 10s 余量
    （过晚则审计档滞后）。实测上界 = 2026-11-19 净额最晚股 09:25:50 到齐
    （额/换手 ~09:25:13 起分批）。"""
    audit_s = (S._AUCTION_BIDDING_AUDIT_AT.hour * 3600
               + S._AUCTION_BIDDING_AUDIT_AT.minute * 60
               + S._AUCTION_BIDDING_AUDIT_AT.second)
    pub_done_ub_s = 9 * 3600 + 25 * 60 + 50
    assert pub_done_ub_s <= audit_s <= pub_done_ub_s + 10
    assert S._AUCTION_BIDDING_AUDIT_STOP_AT == datetime.time(9, 30)   # 09:30 后 col2/col3 变实时值


# ── C：当日人群冻结 ──────────────────────────────────────────────────────────

@pytest.fixture()
def env(monkeypatch):
    db, calls = _T.env.__wrapped__(monkeypatch)
    return db, calls


def test_c_first_run_writes_freeze_doc(env):
    db, calls = env
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"], res
    assert res["selectionFrozen"] is True
    assert res["freezeState"]["state"] == "ok"
    doc = db[FREEZE_COL].docs[DATE]
    assert doc["slot"] == "s0925" and doc["frozenAt"] and doc["unionN"] >= 1
    assert [r["code"] for r in doc["rows"]] == ["603135"]
    assert doc["rows"][0]["selectionSources"] == ["auction_push"]


def test_c_frozen_rows_survive_underlying_drift(env):
    db, calls = env
    db[FREEZE_COL].docs[DATE] = {
        "_id": DATE, "date": DATE, "unionN": 1, "slot": "s0925",
        "frozenAt": "2026-11-19T09:26:00+08:00",
        "selection": {"unionN": 1},
        "rows": [{"code": "603135", "name": "中重科技", "board": "机器人",
                  "boardSource": "jiuyan_root_trial", "pushBoard": None,
                  "pct": None, "selectionSources": ["auction_trial_strength"]}]}
    # 人为篡改底层选择原料（roster 漂移场景替身：env mock roster 无法篡改，
    # 冻结命中即不走重算——板籍/来源/trialStrength 快照原样，D3 根治）
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"], res
    assert res["selectionFrozen"] is True
    assert res["selection"]["selectionFrozen"] is True
    assert res["selection"]["frozenAt"] == "2026-11-19T09:26:00+08:00"
    # 重试人群=冻结档：不加新股、不随原料漂移（D3 根治）
    codes = {d.get("code") for d in db[L.COLLECTION].docs.values() if d.get("code")}
    assert codes == {"603135"}
    assert res["leaders"] == 1


def test_c_dry_run_never_reads_or_writes_freeze(env):
    db, calls = env
    res = L.run(DATE, dry_run=True)
    assert res["dryRun"] and res["selectionFrozen"] is False
    assert res["freezeState"]["state"] == "skipped_dry_run"
    assert FREEZE_COL not in db.cols, "dry_run 不得读写冻结档"


def test_c_load_failed_never_overwrites_freeze(env):
    """review 修复（2026-11-19）：冻结档读失败 ≠ 档缺席——读失败窗口内重算
    人群成功后不得覆写已有冻结档（D3 经「瞬时 Mongo 读失败」复发向量）。"""
    import copy
    db, calls = env
    frozen_doc = {
        "_id": DATE, "date": DATE, "unionN": 1, "slot": "s0925",
        "frozenAt": "2026-11-19T09:26:00+08:00",
        "selection": {"pushN": 1, "unionN": 1},
        "rows": [{"code": "603135", "name": "中重科技", "board": "机器人",
                  "boardSource": "auction_push", "pushBoard": "机器人",
                  "pct": 3.0, "selectionSources": ["auction_push"]}]}
    db[FREEZE_COL].docs[DATE] = copy.deepcopy(frozen_doc)
    col = db[FREEZE_COL]

    def boom(*a, **k):
        raise RuntimeError("transient mongo")
    col.find_one = boom   # 仅冻结集合读失败（load_frozen_selection 捕获 → load_failed）
    res = L.run(DATE, confirm_budget=True)
    assert res["ok"], res
    # fail-visible：load_failed 原样透出，不伪装成缺席
    assert res["freezeState"]["state"].startswith("load_failed")
    assert res["selectionFrozen"] is False
    # 冻结档一字未动（含 frozenAt/rows/selection，防重算人群覆写）
    assert db[FREEZE_COL].docs[DATE] == frozen_doc


def test_c_force_bypasses_freeze_and_discloses_outside(env):
    """2026-11-30 裁决修订：单股重跑人群源=冻结档（盘后重算出榜会拿终值数据——
    000158 11-27 案），人群外 code 不重算（skip + 披露，窗内才回退重算）。"""
    db, calls = env
    db[FREEZE_COL].docs[DATE] = {
        "_id": DATE, "date": DATE, "unionN": 1, "slot": "s0925",
        "frozenAt": "2026-11-19T09:26:00+08:00",
        "selection": {"pushN": 1, "unionN": 1},
        "rows": [{"code": "603135", "name": "中重科技", "board": "机器人",
                  "boardSource": "auction_push", "pct": 3.0,
                  "selectionSources": ["auction_push"]}]}
    # force 单股重跑任意 code（不在冻结人群）→ 以冻结档为人群源，过滤后空 skip 披露
    res = L.run(DATE, confirm_budget=True, force=True, codes={"600000"})
    assert res["forcedOutsideSelection"] == ["600000"]
    assert res["skippedReason"] == "no_leaders"
    assert res["selectionFrozen"] is True
    # force 不覆写冻结档（单写者=label run 全日跑）
    assert db[FREEZE_COL].docs[DATE]["rows"][0]["code"] == "603135"
    assert calls == []   # 600000 不在冻结人群 → 零 jev 调用（skip no_leaders）


# ── 盘初确认观测面槽位（2026-11-21 用户裁决 3）──────────────────────────────

def test_open_check_slot_constants_contract():
    """三槽 09:30:05/09:30:35/09:31:05（间隔 30s，QPS≤1 预算）；日发数帽 3、
    候选帽 10 与 auction_open_check 单源一致；槽在 09:26 早盘槽后（候选依赖
    冻结 roster）。"""
    assert S._AUCTION_OPEN_CHECK_SLOTS == (
        datetime.time(9, 30, 5), datetime.time(9, 30, 35), datetime.time(9, 31, 5))
    a, b, c = S._AUCTION_OPEN_CHECK_SLOTS
    secs = lambda t: t.hour * 3600 + t.minute * 60 + t.second
    assert secs(b) - secs(a) == 30 and secs(c) - secs(b) == 30
    assert S._AUCTION_MATCHED_MORNING_AT < a
    from backend.operations import auction_open_check as OC
    assert OC.DAILY_CALL_CAP == 3 and OC.MAX_CANDIDATES == 10


def test_open_check_schedule_wrapper(monkeypatch):
    """schedule 包装透传槽位/结果；开关默认开、env=0 关（advisory 失败结构化）。"""
    from backend.operations import schedule as SCH
    from backend.operations import auction_open_check as OC
    monkeypatch.setattr(SCH, "repository_factory", types.SimpleNamespace(
        get_runtime_mongodb_database=lambda: _T.FakeDb()))
    seen = {}

    def fake_run(db, date, slot):
        seen["date"], seen["slot"] = date, slot
        return {"ok": True, "state": "ok", "requests_n": 1,
                "candidates_n": 2, "frames_ok_n": 2, "conclusions": {"600101": "confirmed"}}

    monkeypatch.setattr(OC, "run_open_check_once", fake_run)
    assert SCH.auction_open_check_enabled() is True
    r = SCH.run_auction_open_check_once(DATE, "09:30:35")
    assert r["ok"] and r["slot"] == "09:30:35"
    assert seen == {"date": DATE, "slot": "09:30:35"}
    assert r["conclusions"] == {"600101": "confirmed"}
    monkeypatch.setenv("AUCTION_OPEN_CHECK_ENABLED", "0")
    assert SCH.auction_open_check_enabled() is False

    def boom(db, date, slot):
        raise RuntimeError("db down")

    monkeypatch.setattr(OC, "run_open_check_once", boom)
    r = SCH.run_auction_open_check_once(DATE, "09:30:05")
    assert r["ok"] is False and "RuntimeError" in r["error"]


# ── 盘初观测面串行解耦（2026-11-21 用户裁决，后续项 5 / 评审 P2-4 关闭）──────

def test_open_check_tick_fires_due_slots_once(monkeypatch):
    """独立循环 tick：到点未跑槽逐个补跑（≤3 槽连发由 run 内 lastCallAt 节奏门
    控），同槽幂等（第二次 tick 零重跑），未到点槽不跑。"""
    import backend.operations.schedule as SCH
    from backend.operations import auction_open_check as OC
    fired: list[str] = []

    def fake_run(date, slot):
        fired.append(slot)
        return {"ok": True, "state": "ok", "slot": slot}

    monkeypatch.setattr(OC, "run_open_check_once", fake_run)
    monkeypatch.setattr(SCH, "run_auction_open_check_once", fake_run)
    sched = types.SimpleNamespace(_auction_open_check_last=None)
    state = {"date": DATE, "done": set()}
    now = _now(9, 31, 10)
    asyncio.run(S._auction_open_check_tick(sched, state, now, DATE))
    assert fired == ["09:30:05", "09:30:35", "09:31:05"]
    assert sched._auction_open_check_last["slot"] == "09:31:05"
    assert state["done"] == {"09:30:05", "09:30:35", "09:31:05"}
    asyncio.run(S._auction_open_check_tick(sched, state, now, DATE))
    assert fired == ["09:30:05", "09:30:35", "09:31:05"], "同槽幂等：tick 重入零重跑"


def test_open_check_tick_skips_future_and_disabled(monkeypatch):
    """未到点槽不跑；开关关闭时槽位照记 done（当日不再尝试，不打观察窗）。"""
    import backend.operations.schedule as SCH
    fired: list[str] = []
    monkeypatch.setattr(SCH, "run_auction_open_check_once",
                        lambda date, slot: fired.append(slot) or {})
    monkeypatch.setattr(SCH, "auction_open_check_enabled", lambda: False)
    sched = types.SimpleNamespace(_auction_open_check_last=None)
    state = {"date": DATE, "done": set()}
    asyncio.run(S._auction_open_check_tick(sched, state, _now(9, 30, 20), DATE))
    assert fired == [] and sched._auction_open_check_last is None
    assert state["done"] == {"09:30:05"}, "到点销档（含关闭开关）；未到点槽不记"


def test_open_check_loop_day_reset_and_error_resilience(monkeypatch):
    """槽内异常向上抛（由独立循环层留痕自愈，不退出进程）；跨日 done 重置
    （幂等按日）。对照原串行块：异常会连带跳过同循环后续槽与整个 jiuyan 链。"""
    import backend.operations.schedule as SCH
    from backend.operations import auction_open_check as OC
    calls = {"n": 0}

    def fake_run(date, slot):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("db down")
        return {"ok": True, "slot": slot}

    monkeypatch.setattr(OC, "run_open_check_once", fake_run)
    monkeypatch.setattr(SCH, "run_auction_open_check_once", fake_run)
    monkeypatch.setattr(SCH, "auction_open_check_enabled", lambda: True)
    sched = types.SimpleNamespace(_auction_open_check_last=None)
    state = {"date": DATE, "done": set()}
    with pytest.raises(RuntimeError):
        asyncio.run(S._auction_open_check_tick(sched, state, _now(9, 31, 10), DATE))
    assert calls["n"] == 1 and sched._auction_open_check_last is None, "异常槽不写 last"
    assert state["done"] == {"09:30:05"}, "异常槽已销档（下一槽自愈，本槽当日不再重试）"
    # 次日：done 重置后三槽重新可跑
    state = {"date": "2026-11-21", "done": set()}
    asyncio.run(S._auction_open_check_tick(sched, state, _now(9, 31, 10), "2026-11-21"))
    assert calls["n"] == 4


def test_open_check_loop_task_wired_in_start_stop(monkeypatch):
    """start() 拉起独立观测面 task（与 jiuyan loop 并行，串行解耦落地）；
    stop() 取消三 task。"""
    from backend.snapshot_collector import trading_calendar as TC

    async def _stub_loop(self):   # 主采集循环 stub：避免拉起全量采集依赖
        await asyncio.sleep(3600)

    monkeypatch.setattr(S.SnapshotCollectorScheduler, "_run_loop", _stub_loop)
    monkeypatch.setattr(TC, "trading_date_from_ts", lambda ts: None)

    async def scenario():
        sched = S.SnapshotCollectorScheduler.__new__(S.SnapshotCollectorScheduler)
        # 最小 start/stop 状态（绕开全量 __init__）：只填 task 相关字段
        sched.enabled = True
        sched._task = None
        sched._jiuyan_task = None
        sched._open_check_task = None
        sched._push_retry_task = None
        sched.start()
        try:
            assert sched._task is not None and not sched._task.done()
            assert sched._jiuyan_task is not None and not sched._jiuyan_task.done()
            assert sched._open_check_task is not None and not sched._open_check_task.done()
            assert sched._push_retry_task is not None and not sched._push_retry_task.done()
        finally:
            await sched.stop()
        assert sched._open_check_task is None
        assert sched._push_retry_task is None
        assert sched._jiuyan_task is None and sched._task is None

    asyncio.run(scenario())


# ── 派发硬截止 + attempt 历史（2026-11-24 用户裁决/延迟优化）────────────────

def test_dispatch_deadline_removed_contract():
    """派发硬截止 09:30 已拆除（2026-11-30 用户裁决：11-27 全日零档根因之一，
    正常日 ~09:27 前完成、异常日宁产不弃，越线档以 computedAt 自然披露）。"""
    from backend.operations import schedule as SCH
    from backend.operations import auction_leader_label as L
    import inspect
    assert not hasattr(SCH, "_AUCTION_LEADER_DISPATCH_DEADLINE")
    assert "dispatch-deadline" not in inspect.signature(L.run).parameters
    assert "dispatch_deadline_hm" not in inspect.signature(L.run).parameters


def test_attempt_history_append_not_overwritten(state_db):
    """run1 失败证据不再被 run2 成功覆写（11-24 实测归因丢失教训）：逐次追加。"""
    S._label_state_mark_result(KEY, DATE, attempts=1, ok=False,
                               result={"ok": False, "error": "boom1"}, now=_now(9, 26))
    S._label_state_mark_result(KEY, DATE, attempts=2, ok=True,
                               result={"ok": True, "leaders": 2}, now=_now(9, 31))
    doc = state_db[RUN_STATE_COL].docs[f"{KEY}:{DATE}"]
    hist = doc["attemptHistory"]
    assert len(hist) == 2
    assert hist[0]["ok"] is False and hist[0]["result"]["error"] == "boom1"
    assert hist[1]["ok"] is True and doc["lastOk"] is True   # last 槽语义不变


def test_attempt_history_abandoned_also_recorded(state_db):
    """abandoned 终态也追加 history（窗外放弃条目可归因）。"""
    S._label_state_mark_result(KEY, DATE, attempts=1, ok=False,
                               result={"state": "abandoned_window"}, now=_now(9, 36),
                               abandoned=True)
    doc = state_db[RUN_STATE_COL].docs[f"{KEY}:{DATE}"]
    assert doc["abandonedWindow"] is True
    assert len(doc["attemptHistory"]) == 1
    assert doc["attemptHistory"][0]["result"]["state"] == "abandoned_window"


def test_jiuyan_loop_sleep_honors_second_offset_slots():
    """调度循环睡眠：秒偏移槽（竞价龙头 09:25:20）前的最后一轮睡到槽时点而非整分钟，
    槽的秒偏移不被 60s 轮询吞掉；无秒级槽时按分钟边界对齐，上限 60s 下限 1s。"""
    def d(h, m, s=0, us=0):
        return datetime.datetime(2026, 12, 4, h, m, s, us, tzinfo=S.TZ_SHANGHAI)

    # 09:24:19 起的一轮：下一分钟边界 09:25:00 早于槽时点 → 睡到 09:25:00
    assert S.jiuyan_loop_sleep_s(d(9, 24, 19)) == pytest.approx(41.5)
    # 09:25:00 整：最近的唤醒目标=槽 09:25:20（+0.5s 余量）
    assert S.jiuyan_loop_sleep_s(d(9, 25, 0)) == pytest.approx(20.5)
    # 09:25:10 → 距槽 10s
    assert S.jiuyan_loop_sleep_s(d(9, 25, 10)) == pytest.approx(10.5)
    # 龙头槽时点已过 → 下一秒级槽=闸门槽 09:25:35
    assert S.jiuyan_loop_sleep_s(d(9, 25, 20)) == pytest.approx(15.5)
    assert S.jiuyan_loop_sleep_s(d(9, 25, 34)) == pytest.approx(1.5)
    # 两秒级槽均已过 → 回到下一分钟边界
    assert S.jiuyan_loop_sleep_s(d(9, 25, 35)) == pytest.approx(25.5)
    assert S.jiuyan_loop_sleep_s(d(9, 25, 59, 900000)) == 1.0   # 下限 1s
    # 远离秒级槽的时段：恒为到下一分钟边界，上限 60s
    assert S.jiuyan_loop_sleep_s(d(14, 3, 0)) == 60.0                      # 上限 60s
    assert S.jiuyan_loop_sleep_s(d(14, 3, 1)) == pytest.approx(59.5)
    assert S.jiuyan_loop_sleep_s(d(14, 3, 59, 900000)) == 1.0
