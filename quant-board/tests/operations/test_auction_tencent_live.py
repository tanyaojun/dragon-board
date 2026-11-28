# -*- coding: utf-8 -*-
"""腾讯补源实时通道测试（假库 + monkeypatch，零网络零 jev）。"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import auction_bidding_direct as M

CST = timezone(timedelta(hours=8))
DATE = "2026-11-26"


class FakeCol:
    def __init__(self):
        self.docs = {}

    def find_one(self, q, projection=None):
        key = q.get("_id")
        if key is not None:
            return self.docs.get(key) or {}
        date = q.get("date")
        return next((d for d in self.docs.values() if d.get("date") == date), {})

    def find(self, q, projection=None):
        date = q.get("date")
        need_it = (q.get("it") or {}).get("$exists") is True
        rows = [d for d in self.docs.values()
                if d.get("date") == date and (not need_it or d.get("it") is not None)]

        class Cur:
            def __iter__(self_inner):
                return iter(rows)

            def sort(self_inner, *a, **k):
                return self_inner
        return Cur()

    def replace_one(self, q, doc, upsert=False):
        self.docs[q.get("_id")] = doc


class FakeDb(dict):
    def __getitem__(self, name):
        return self.setdefault(name, FakeCol())


def _now(h=9, m=20, s=0):
    return datetime(2026, 11, 26, h, m, s, tzinfo=CST)


def _mk(db):
    """序列 tick 码 600001/600002 + raw 600002 + MBL 帧成员 600003 → live 目标=600001。"""
    for i, c in enumerate(("600001", "600002")):
        db["kpl_bidding_series"].docs[f"t{i}"] = {
            "date": DATE, "ts": 100 + i, "it": [{"s": c}]}
    db["kpl_morning_bidding_raw"].docs[DATE] = {"_id": DATE, "rows": {"600002": [1]}}
    db["kpl_mbl_series"].docs[DATE] = {
        "_id": DATE, "frames": [{"ts": "t", "tabs": {"600003": [0]}}]}
    return db


def test_out_of_window_zero_call(monkeypatch):
    called = []
    monkeypatch.setattr(M, "_tencent_snapshot", lambda codes: called.append(codes))
    db = _mk(FakeDb())
    out = M.collect_tencent_supplement_live(db, DATE, now=_now(9, 14, 59))
    assert out["state"] == "skipped_out_of_window" and not called


def test_live_poll_covered_subtract_and_bson_keys(monkeypatch):
    monkeypatch.setattr(M, "_tencent_snapshot", lambda codes: {
        "items": {c: {"bidding_pct": 5.0, "price": 10.0} for c in codes}})
    db = _mk(FakeDb())
    out = M.collect_tencent_supplement_live(db, DATE, now=_now())
    assert out["state"] == "ok" and out["poll_rows"] == 2
    assert out["universe_n"] == 2, "raw/序列成员均进 live；600003(MBL 帧成员)不重复轮询"
    doc = db["kpl_tencent_supplement_live"].docs[DATE]
    assert set(doc["rows"]) == {"600001", "600002"}
    assert all(isinstance(c, str) for c in doc["rows"]), "BSON 键一律串"
    assert doc["pollN"] == 1 and doc["failStreak"] == 0


def test_merged_rows_keep_last_value(monkeypatch):
    calls = {"n": 0}

    def snap(codes):
        calls["n"] += 1
        items = {c: {"bidding_pct": 5.0, "price": 10.0} for c in codes}
        if calls["n"] >= 2:
            items.pop("600001")   # 第二轮 600001 撮合价缺席
        return {"items": items}
    monkeypatch.setattr(M, "_tencent_snapshot", snap)
    db = _mk(FakeDb())
    M.collect_tencent_supplement_live(db, DATE, now=_now())
    out = M.collect_tencent_supplement_live(db, DATE, now=_now(9, 20, 10))
    rows = db["kpl_tencent_supplement_live"].docs[DATE]["rows"]
    assert "600001" in rows, "单轮缺席股保留上次值（合并更新 ≤3s 陈旧）"
    assert out["poll_rows"] == 1 and out["unparsed_n"] == 1


def test_fail_backoff(monkeypatch):
    monkeypatch.setattr(M, "_tencent_snapshot",
                        lambda codes: (_ for _ in ()).throw(RuntimeError("net down")))
    db = _mk(FakeDb())
    o1 = M.collect_tencent_supplement_live(db, DATE, now=_now())
    assert o1["failStreak"] == 1
    assert o1["nextPollAt"] - _now().timestamp() >= 9.0, "首轮退避 ≥10s"
    o2 = M.collect_tencent_supplement_live(db, DATE, now=_now(9, 20, 1))
    assert o2["state"] == "backoff", "退避未到期零外呼"
    # 连续失败退避封顶 30s
    M.collect_tencent_supplement_live(db, DATE, now=_now(9, 20, 31))
    o3 = M.collect_tencent_supplement_live(db, DATE, now=_now(9, 21, 2))
    assert o3["nextPollAt"] - _now(9, 21, 2).timestamp() <= 31.0
    rows = db["kpl_tencent_supplement_live"].docs[DATE]["rows"]
    assert rows == {} and all(isinstance(k, str) for k in db["kpl_tencent_supplement_live"].docs[DATE]), "失败档键位仍全串"


def test_derive_priority():
    """优先级 mbl_terminal > tencent_open > tencent_live；live 只填双源缺位股。"""
    import backend.services.kpl_daban_archiver as arch
    from backend.operations import auction_trial_derive as D
    db = FakeDb()
    db["kpl_auction_matched"].docs[DATE] = {
        "_id": DATE,
        "rows": {"600001": {"pct": 10.0, "price": 11.0}},
        "supplement_rows": {"600002": {"pct": 3.0, "price": 3.3}}}
    db["kpl_tencent_supplement_live"].docs[DATE] = {
        "_id": DATE,
        "rows": {"600001": {"pct": 9.9, "price": 10.9},
                 "600002": {"pct": 2.9, "price": 3.2},
                 "600004": {"pct": 1.0, "price": 1.1, "amount": 12345.0,
                            "turnover": 0.5}},
        "snapshotAt": _now().timestamp(), "state": "ok"}
    orig = arch.load_bidding_series

    def fake_load(db_, date, *, codes_only=False):
        return {"storage": "hot", "codes": ["600001", "600002", "600004"],
                "ticks": [{"ts": _now().timestamp(), "n": 1, "it": [
                    {"s": c, "price": 10.0, "bidding_pct": 1.0, "zt_buy_amount": 1000.0}
                    for c in ("600001", "600002", "600004")]}]}
    arch.load_bidding_series = fake_load
    try:
        rows, census = D.derive_trial_rows_from_series(db, DATE)
    finally:
        arch.load_bidding_series = orig
    assert rows["600001"]["open0925Src"] == "mbl_terminal"
    assert rows["600002"]["open0925Src"] == "tencent_open"
    assert rows["600004"]["open0925Src"] == "tencent_live"
    assert census.get("open0925LiveN") == 1
    # 额/换手兜底：600004 trio 投影缺位（tick 无 bidding_amount）→ live 填充不缺行
    assert rows["600004"].get("jj_amount") == 12345.0, "板块金额聚合不缺行"
    assert rows["600004"].get("jjAmountSrc") == "tencent_live"


def test_derive_inwindow_series_last():
    """gate 终值档缺位（窗内）：在池股开盘涨幅=序列末帧竞价涨幅（过程口径，
    随流刷新）；matched 档在场即退役，双源缺席股保持 None 缺席披露。"""
    import backend.services.kpl_daban_archiver as arch
    from backend.operations import auction_trial_derive as D
    db = FakeDb()
    db["kpl_morning_bidding_raw"].docs[DATE] = {"_id": DATE, "rows": {}}
    orig = arch.load_bidding_series

    def fake_load(db_, date, *, codes_only=False):
        return {"storage": "hot", "codes": ["600001"],
                "ticks": [
                    {"ts": _now(9, 15, 3).timestamp(), "n": 1, "it": [
                        {"s": "600001", "price": 10.0, "bidding_pct": 1.0,
                         "zt_buy_amount": 1000.0}]},
                    {"ts": _now(9, 24, 57).timestamp(), "n": 2, "it": [
                        {"s": "600001", "price": 10.6, "bidding_pct": 6.0,
                         "zt_buy_amount": 2000.0}]}]}
    arch.load_bidding_series = fake_load
    try:
        rows, census = D.derive_trial_rows_from_series(db, DATE)
        assert rows["600001"]["open0925Src"] == "series_last"
        assert rows["600001"]["pct0925"] == 6.0, "窗内过程口径=末帧竞价涨幅"
        assert rows["600001"]["p0925"] == 10.6, "窗内过程价=末帧撮合价"
        assert census.get("open0925SeriesN") == 1
        # matched 档在场 → series_last 退役：matched/sup/live 皆缺 → None 缺席披露
        db["kpl_auction_matched"].docs[DATE] = {
            "_id": DATE, "rows": {"999999": {"pct": 10.0}}, "supplement_rows": {}}
        rows2, census2 = D.derive_trial_rows_from_series(db, DATE)
    finally:
        arch.load_bidding_series = orig
    assert rows2["600001"]["open0925Src"] is None
    assert rows2["600001"]["pct0925"] is None
    assert census2.get("open0925SeriesN") == 0
