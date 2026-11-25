# -*- coding: utf-8 -*-
"""盘初 60s 确认观测面测试（2026-11-21 用户裁决 3；零网络零 jev，全 mock）。

覆盖：三帧 confirmed / 破位 unconfirmed / 买一破地板 unconfirmed / 取数失败
absent + 连续失败退避 / 日预算 ≤3 发 / 窗外零外呼 / 同槽幂等 / 无候选 /
floor 不可判 absent / 读侧 join / 开关。预算纪律（红线 10）：requests_n 与
kpl_api_calls 计数双断言，失败请求同样计数。
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import auction_open_check as M

DATE = "2026-11-20"
TZ = timezone(timedelta(hours=8))
FREEZE_COL = "hotlist_jev_auction_leader_selections"


def _now(h, m, s):
    return datetime(2026, 11, 20, h, m, s, tzinfo=TZ)


class FakeCol:
    def __init__(self):
        self.docs: dict[str, dict] = {}

    def find_one(self, q=None, projection=None, **kw):
        for d in self.docs.values():
            if all(d.get(k) == v for k, v in (q or {}).items()):
                return dict(d)
        return None

    def find(self, q=None, projection=None):
        return [dict(d) for d in self.docs.values()
                if all(d.get(k) == v for k, v in (q or {}).items())]

    def replace_one(self, flt, doc, upsert=False):
        self.docs[flt["_id"]] = dict(doc)

    def update_one(self, flt, update, upsert=False):
        d = self.docs.setdefault(flt["_id"], {"_id": flt["_id"]})
        for k, v in (update.get("$set") or {}).items():
            d[k] = v
        for k, v in (update.get("$inc") or {}).items():
            parts = k.split(".")
            cur = d
            for p in parts[:-1]:
                cur = cur.setdefault(p, {})
            cur[parts[-1]] = (cur.get(parts[-1]) or 0) + v


class FakeDb:
    def __init__(self):
        self.cols: dict[str, FakeCol] = {}

    def __getitem__(self, name):
        return self.cols.setdefault(name, FakeCol())


def _seed_freeze(db, codes=(("600101", "absorb", 6e7), ("600100", "lock", 2.29e8))):
    db[FREEZE_COL].docs[DATE] = {
        "_id": DATE, "date": DATE,
        "rows": [{"code": c, "trialStrength": {"formTag": t, "lastAmount": la}}
                 for c, t, la in codes]}


def _snap(price=10.5, op=10.5, b1p=10.5, b1v=30000):
    """腾讯快照 mock：买一额=30000 手×100×10.5=3.15e7（≥6e7×0.5 地板）。"""
    return {"ok": True, "items": {
        "600101": {"price": price, "open_price": op, "buy1_price": b1p, "buy1_vol": b1v},
        "600100": {"price": price, "open_price": op, "buy1_price": b1p, "buy1_vol": b1v},
    }, "missing": [], "fetchedAt": "2026-11-20T09:30:05"}


@pytest.fixture()
def env(monkeypatch):
    db = FakeDb()
    _seed_freeze(db)
    calls = {"n": 0}

    def fake_snap(codes):
        calls["n"] += 1
        assert len(codes) <= M.MAX_CANDIDATES
        return _snap()

    monkeypatch.setattr(M, "_tencent_snapshot", fake_snap)
    monkeypatch.setattr(M.time, "sleep", lambda s: None)  # QPS 节奏有界 sleep 离线 no-op
    monkeypatch.delenv("AUCTION_OPEN_CHECK_ENABLED", raising=False)
    return db, calls


def test_three_slots_confirmed_budget(env):
    """三槽各 1 发 → 日 3 发；全帧守住 → confirmed；计数双断言（红线 10）。"""
    db, calls = env
    for slot, t in (("09:30:05", _now(9, 30, 5)), ("09:30:35", _now(9, 30, 35)),
                    ("09:31:05", _now(9, 31, 5))):
        r = M.run_open_check_once(db, DATE, slot, now=t)
        assert r["state"] == "ok" and r["requests_n"] <= 3
    assert calls["n"] == 3                          # 日 ≤3 发
    meta = db[M.COLLECTION].docs[f"{DATE}:meta"]
    assert meta["requests_n"] == 3 and meta["consec_fail"] == 0
    doc = db[M.COLLECTION].docs[f"{DATE}:600101"]
    assert doc["conclusion"] == "confirmed" and doc["frameN"] == 3
    assert [f["slot"] for f in doc["frames"]] == ["09:30:05", "09:30:35", "09:31:05"]
    assert doc["frames"][0]["buy1Amount"] == 30000 * 100 * 10.5
    assert doc["src"] == "tencent_open_check" and doc["formTag"] == "absorb"
    assert db["kpl_api_calls"].docs[DATE]["calls"]["tencent_open_check"] == 3


def test_third_slot_tick_margin_within_window(env):
    """时序裕度回归：第 3 槽 09:31:05 距窗尾 09:32 仅 55s。循环 30s tick 最坏
    相位（09:31:35 才处理）仍在窗内→ok；旧 60s tick 最坏（09:32:05）越窗→
    out_of_window 漏第 3 槽（修复前相位依赖缺陷）。"""
    db, calls = env
    r = M.run_open_check_once(db, DATE, "09:31:05", now=_now(9, 31, 35))
    assert r["state"] != "out_of_window" and r["ok"]
    r2 = M.run_open_check_once(db, DATE, "09:31:05", now=_now(9, 32, 5))
    assert r2["state"] == "out_of_window"


def test_price_broke_open_unconfirmed(env):
    """002420 型崩塌：第 2 帧现价破开盘价×(1-2%) → unconfirmed（不改写 formTag）。"""
    db, calls = env
    M.run_open_check_once(db, DATE, "09:30:05", now=_now(9, 30, 5))
    import backend.operations.auction_open_check as mod
    orig = mod._tencent_snapshot
    mod._tencent_snapshot = lambda codes: _snap(price=10.0)   # 10.0 < 10.5×0.98=10.29
    try:
        M.run_open_check_once(db, DATE, "09:30:35", now=_now(9, 30, 35))
    finally:
        mod._tencent_snapshot = orig
    doc = db[M.COLLECTION].docs[f"{DATE}:600101"]
    assert doc["conclusion"] == "unconfirmed"
    assert doc["conclusionReason"] == "price_broke_open"
    assert doc["formTag"] == "absorb"               # 确认层不改写形态标签


def test_buy1_below_floor_unconfirmed(env):
    """买一额 < 竞价末帧委买×50% → unconfirmed（委买撤光伪承接）。"""
    db, calls = env
    # 600101 lastAmount 6e7 → 地板 3e7；买一 10000 手×100×10.5=1.05e7 < 3e7
    import backend.operations.auction_open_check as mod
    mod._tencent_snapshot = lambda codes: _snap(b1v=10000)
    r = M.run_open_check_once(db, DATE, "09:30:05", now=_now(9, 30, 5))
    assert r["state"] == "ok"
    doc = db[M.COLLECTION].docs[f"{DATE}:600101"]
    assert doc["conclusion"] == "unconfirmed"
    assert doc["conclusionReason"] == "buy1_below_floor"


def test_fetch_failed_absent_and_backoff(env):
    """取数失败 → absent 帧（fail-visible 不伪装 unconfirmed）；连续 2 槽失败
    → 第 3 槽退避跳（零外呼）；失败请求同样计数（预算审计）。"""
    db, calls = env

    def boom(codes):
        calls["n"] += 1
        raise RuntimeError("connection reset")

    import backend.operations.auction_open_check as mod
    mod._tencent_snapshot = boom
    r1 = M.run_open_check_once(db, DATE, "09:30:05", now=_now(9, 30, 5))
    assert r1["state"] == "all_failed" and r1["ok"] is False
    doc = db[M.COLLECTION].docs[f"{DATE}:600101"]
    assert doc["conclusion"] == "absent"
    assert doc["frames"][0]["state"] == "absent"
    assert doc["frames"][0]["reason"] == "fetch_failed"
    M.run_open_check_once(db, DATE, "09:30:35", now=_now(9, 30, 35))
    assert calls["n"] == 2
    r3 = M.run_open_check_once(db, DATE, "09:31:05", now=_now(9, 31, 5))
    assert r3["state"] == "backoff_skipped"         # 第 3 槽零外呼
    assert calls["n"] == 2
    assert db["kpl_api_calls"].docs[DATE]["calls"]["tencent_open_check"] == 2


def test_budget_exhausted_zero_call(env):
    """日发数上限 3 弹前门控（requests_n 持久化跨重启生效）。"""
    db, calls = env
    db[M.COLLECTION].docs[f"{DATE}:meta"] = {
        "_id": f"{DATE}:meta", "docKind": "meta", "requests_n": 3, "slots": {}}
    r = M.run_open_check_once(db, DATE, "09:30:05", now=_now(9, 30, 5))
    assert r["state"] == "budget_exhausted" and calls["n"] == 0


def test_out_of_window_zero_call(env):
    """窗外（09:29 盘前 / 09:35 盘初窗外）零外呼——重启补跑不伪造观测帧。"""
    db, calls = env
    for t in (_now(9, 29, 59), _now(9, 35, 0), _now(16, 10, 0)):
        r = M.run_open_check_once(db, DATE, "09:30:05", now=t)
        assert r["state"] == "out_of_window"
    assert calls["n"] == 0


def test_same_slot_idempotent(env):
    """同槽幂等：重启补跑不重发（requests_n 不增）。"""
    db, calls = env
    M.run_open_check_once(db, DATE, "09:30:05", now=_now(9, 30, 5))
    r = M.run_open_check_once(db, DATE, "09:30:05", now=_now(9, 30, 20))
    assert r["state"] == "already_observed" and calls["n"] == 1
    assert db[M.COLLECTION].docs[f"{DATE}:600101"]["frameN"] == 1


def test_no_candidates_zero_call(env):
    """无冻结档且无序列档 → no_candidates 零外呼（fail-visible reason）。"""
    db, calls = env
    db[FREEZE_COL].docs.clear()
    r = M.run_open_check_once(db, DATE, "09:30:05", now=_now(9, 30, 5))
    assert r["state"] == "no_candidates" and calls["n"] == 0


def test_floor_undecidable_absent(env):
    """现价全守但买一字段全缺 → absent+floor_undecidable（确认证据不足不伪装）。"""
    db, calls = env
    import backend.operations.auction_open_check as mod
    mod._tencent_snapshot = lambda codes: {"ok": True, "items": {
        c: {"price": 10.5, "open_price": 10.5} for c in codes}, "missing": []}
    M.run_open_check_once(db, DATE, "09:30:05", now=_now(9, 30, 5))
    doc = db[M.COLLECTION].docs[f"{DATE}:600101"]
    assert doc["conclusion"] == "absent"
    assert doc["conclusionReason"] == "floor_undecidable"


def test_code_missing_absent_frame(env):
    """候选股快照缺码 → absent 帧披露（不伪装价格）。"""
    db, calls = env
    import backend.operations.auction_open_check as mod
    mod._tencent_snapshot = lambda codes: {"ok": True, "items": {
        "600101": {"price": 10.5, "open_price": 10.5,
                   "buy1_price": 10.5, "buy1_vol": 30000}}, "missing": ["600100"]}
    M.run_open_check_once(db, DATE, "09:30:05", now=_now(9, 30, 5))
    doc = db[M.COLLECTION].docs[f"{DATE}:600100"]
    assert doc["conclusion"] == "absent"
    assert doc["frames"][0]["reason"] == "code_missing_or_unparsed"


def test_read_open_check_join(env):
    """读侧 join：{code: 观测档}（meta 不入；读失败 {} 不阻断）。"""
    db, calls = env
    M.run_open_check_once(db, DATE, "09:30:05", now=_now(9, 30, 5))
    out = M.read_open_check(db, DATE)
    assert set(out) == {"600101", "600100"}
    assert out["600101"]["conclusion"] == "confirmed"
    assert "_id" not in out["600101"]
    assert M.read_open_check(db, "2026-11-19") == {}


def test_disabled_zero_call(env, monkeypatch):
    db, calls = env
    monkeypatch.setenv("AUCTION_OPEN_CHECK_ENABLED", "0")
    r = M.run_open_check_once(db, DATE, "09:30:05", now=_now(9, 30, 5))
    assert r["state"] == "disabled" and calls["n"] == 0


def test_candidates_cap_and_frozen_source(env):
    """候选帽 ≤10 + 冻结档主源（form_tag 退役 2026-11-21：全出榜行入观测面，
    formTag 仅披露）。"""
    db, calls = env
    # 600200 flee 出榜行置首：form 退役后入观测面（帽 10 内），证明不再被筛
    codes = [("600200", "flee", 1e7)] + [(f"6001{i:02d}", "absorb", 6e7) for i in range(11)]
    _seed_freeze(db, codes)
    seen = {}

    def snap(codes):
        seen["codes"] = list(codes)
        return {"ok": True, "items": {c: {"price": 10.5, "open_price": 10.5,
                                          "buy1_price": 10.5, "buy1_vol": 30000}
                                      for c in codes}, "missing": []}

    import backend.operations.auction_open_check as mod
    mod._tencent_snapshot = snap
    r = M.run_open_check_once(db, DATE, "09:30:05", now=_now(9, 30, 5))
    assert r["candidates_n"] == M.MAX_CANDIDATES == 10
    assert "600200" in seen["codes"]                # form 退役：flee 出榜行入观测
    assert db[M.COLLECTION].docs[f"{DATE}:meta"]["candidateSource"] == "frozen_selection"


def test_push_candidate_without_formtag_no_keyerror(env):
    """根因回归：推送源候选行无 trialStrength.formTag（form_tag 仅 trial 股有），
    旧 ts["formTag"] 直接键访问 KeyError→盘初确认链 candidates_read_failed 全断
    （独立于 formTags 写库 bug）。改 .get 后 push 股 formTag=None 披露不筛。"""
    db, calls = env
    db[FREEZE_COL].docs[DATE] = {
        "_id": DATE, "date": DATE,
        "rows": [{"code": "600101", "trialStrength": {"formTag": "absorb", "lastAmount": 6e7}},
                 {"code": "600300", "selectionSources": ["auction_push"]}]}
    import backend.operations.auction_open_check as mod
    mod._tencent_snapshot = lambda codes: {"ok": True, "items": {
        c: {"price": 10.5, "open_price": 10.5, "buy1_price": 10.5, "buy1_vol": 30000}
        for c in codes}, "missing": []}
    r = M.run_open_check_once(db, DATE, "09:30:05", now=_now(9, 30, 5))
    assert r["ok"] and r["candidates_n"] == 2
    push_doc = db[M.COLLECTION].docs[f"{DATE}:600300"]
    assert push_doc["formTag"] is None   # push 股无形态标签，披露 None 不伪装


def test_qps_pacing_same_tick(env, monkeypatch):
    """评审 P1：同 tick 连发两槽 → lastCallAt 节奏门控有界 sleep（QPS≤1），
    请求数/结论不受影响；lastCallAt 落 meta 跨重启生效。"""
    db, calls = env
    sleeps: list[float] = []
    monkeypatch.setattr(M.time, "sleep", lambda s: sleeps.append(s))
    r1 = M.run_open_check_once(db, DATE, "09:30:05", now=_now(9, 30, 5))
    assert r1["state"] == "ok" and sleeps == []          # 首发无节奏 sleep
    r2 = M.run_open_check_once(db, DATE, "09:30:35", now=_now(9, 30, 5))
    assert r2["state"] == "ok" and calls["n"] == 2
    assert len(sleeps) == 1 and 0 < sleeps[0] <= M._MIN_CALL_INTERVAL
    meta = db[M.COLLECTION].docs[f"{DATE}:meta"]
    assert meta["requests_n"] == 2 and meta["lastCallAt"] > 0


def test_qps_pacing_gap_already_satisfied(env, monkeypatch):
    """距上发 ≥1s（跨 tick 正常节奏）→ 零 sleep 不浪费时间。"""
    import time as _t
    db, calls = env
    db[M.COLLECTION].docs[f"{DATE}:meta"] = {
        "_id": f"{DATE}:meta", "docKind": "meta", "date": DATE,
        "requests_n": 1, "lastCallAt": _t.time() - 5.0}
    sleeps: list[float] = []
    monkeypatch.setattr(M.time, "sleep", lambda s: sleeps.append(s))
    r = M.run_open_check_once(db, DATE, "09:30:35", now=_now(9, 30, 35))
    assert r["state"] == "ok" and sleeps == []


def test_open_missing_frame_absent_not_ok(env, monkeypatch):
    """评审 N10：price 在场/open 缺 → 帧 absent+open_missing（原始帧仍落库），
    ok_n 与 _judge 有效帧口径对齐 → 结论 absent(no_valid_frames)。"""
    db, calls = env
    snap = _snap()
    for it in snap["items"].values():
        it["open_price"] = None
    monkeypatch.setattr(M, "_tencent_snapshot", lambda codes: snap)
    r = M.run_open_check_once(db, DATE, "09:30:05", now=_now(9, 30, 5))
    assert r["frames_ok_n"] == 0 and r["state"] == "all_failed"
    doc = db[M.COLLECTION].docs[f"{DATE}:600101"]
    f = doc["frames"][0]
    assert f["state"] == "absent" and f["reason"] == "open_missing"
    assert f["price"] is not None                      # 原始观测不丢
    assert doc["conclusion"] == "absent"
    assert doc["conclusionReason"] == "no_valid_frames"


def test_read_open_check_db_error_raises(env):
    """评审 P2-2：读失败向上抛（routes 既有 except 留痕 openCheckError），
    不得静默转成「该日未观测」。"""
    db, calls = env

    class BoomCol:
        def find(self, *a, **k):
            raise RuntimeError("mongo down")

    db.cols[M.COLLECTION] = BoomCol()
    with pytest.raises(RuntimeError, match="mongo down"):
        M.read_open_check(db, DATE)
