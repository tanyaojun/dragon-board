# -*- coding: utf-8 -*-
"""竞价龙头读口/重跑 API 合同测试（零 jev / 零网络；FakeDb 注入）。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.api import hotlist_jev_auction_routes as R
from backend.data.repositories import repository_factory
from tests.series_fake import FakeSeriesCol, seed_series

DATE = "2026-11-13"


def _series_col(db):
    """kpl_bidding_series 2026-11-19 逐 tick 文档化：专用假集合（多日共存）。"""
    col = db.cols.get("kpl_bidding_series")
    if not isinstance(col, FakeSeriesCol):
        col = FakeSeriesCol()
        db.cols["kpl_bidding_series"] = col
    return col


def _series_ticks(db, date):
    """活引用 tick 文档（ts 升序；夹具变异用，非读口合同）。"""
    return sorted((d for d in _series_col(db).docs
                   if d.get("date") == date and "it" in d),
                  key=lambda d: d.get("ts") or 0)


def _series_meta(db, date):
    return next(d for d in _series_col(db).docs if d.get("_id") == date)


class FakeCursor:
    def __init__(self, docs):
        self._docs = docs

    def sort(self, *a, **k):
        return self

    def limit(self, n):
        self._docs = self._docs[:n]
        return self

    def __iter__(self):
        return iter(self._docs)


class FakeCol:
    def __init__(self):
        self.docs: dict[str, dict] = {}

    def find(self, query=None, projection=None):
        out = []
        for d in self.docs.values():
            ok = True
            for k, v in (query or {}).items():
                val = d.get(k)
                if isinstance(v, dict):
                    if "$gte" in v and not (val is not None and val >= v["$gte"]):
                        ok = False
                    if "$lte" in v and not (val is not None and val <= v["$lte"]):
                        ok = False
                elif val != v:
                    ok = False
            if ok:
                out.append(dict(d))
        return FakeCursor(out)

    def find_one(self, query=None, projection=None, **kw):
        for d in self.find(query):
            return d
        return None

    def count_documents(self, query=None):
        return sum(1 for _ in self.find(query))

    def update_one(self, flt, update, upsert=False):
        d = self.docs.setdefault(flt.get("_id"), {"_id": flt.get("_id")})
        d.update(update.get("$set") or {})


class FakeDb:
    def __init__(self):
        self.cols: dict[str, FakeCol] = {}

    def __getitem__(self, name):
        return self.cols.setdefault(name, FakeCol())


@pytest.fixture()
def client(monkeypatch):
    db = FakeDb()
    col = db[R.COLLECTION]
    col.docs[f"{DATE}:603135"] = {
        "_id": f"{DATE}:603135", "tradingDate": DATE, "docKind": "leader",
        "code": "603135", "name": "中重科技", "board": "机器人", "auctionPct": 3.0,
        "auctionSealToday": "mid_45_65", "auctionSealProbabilities": {"mid_45_65": 0.6},
        "status": "ok", "questionSetVersion": "vA1", "narrative": "叙事全文",
        "questionsRaw": {"auction_leader_seal_today": {}},
        "answers": {"auction_leader_seal_today": {"choice": "mid_45_65", "confidence": 0.7}},
        "outcomeSealedToday": None, "computedAt": "2026-11-13T09:26:00.000",
        "selectionSources": ["auction_push"], "primarySource": "auction_push",
        "sourcePayload": {"auction_push": {"pct": 3.0}}, "opportunityBoard": None}
    col.docs[f"{DATE}:board:机器人"] = {
        "_id": f"{DATE}:board:机器人", "tradingDate": DATE, "docKind": "sector",
        "board": "机器人", "status": "ok",
        "answers": {"theme_speculation_depth": {"choice": "fermenting"},
                    "theme_continuation": {"choice": "weak_extend"}}}
    db[R.LIVE_COLLECTION].docs[DATE] = {
        "_id": DATE, "auctionPush": {"stocks": [
            {"code": "603135", "name": "中重科技", "board": "机器人", "pct": 3.0},
            {"code": "600327", "name": "大东方", "board": "大消费", "pct": -8.64}]}}
    monkeypatch.setattr(repository_factory, "get_runtime_mongodb_database", lambda: db)
    monkeypatch.delenv("JEV_TYPESAFE_KEY", raising=False)
    monkeypatch.delenv("JEV_CF_TOKEN", raising=False)
    app = FastAPI()
    app.include_router(R.router)
    return TestClient(app), db


def test_get_single_date_merges_sector_and_source_meta(client):
    c, db = client
    r = c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE})
    doc = r.json()
    assert doc["ok"] and not doc.get("no_data")
    rows = {x["code"]: x for x in doc["leaders"]}
    assert rows["603135"]["choice"] == "mid_45_65"
    assert rows["603135"]["themeSpeculationDepth"] == "fermenting"
    assert rows["603135"]["labelMissing"] is False
    # 推送在册但未入选（仅历史行源退役）：不再出行
    assert "600327" not in rows
    assert doc["nodeFilter"]["labelMissingRows"] == 0
    assert doc["sectorCount"] == 1
    # sourceMeta=选股源注册表（前端「来源」列/筛选供数）
    meta = doc["sourceMeta"]
    assert meta["sources"]["manual_pick"]["badge"] == "手动"
    assert meta["sources"]["manual_pick"]["kind"] == "manual"
    assert meta["sources"]["preopen_opportunity"]["badge"] == "机会"
    assert meta["historical"]["auction_trial_strength"]["badge"] == "试盘强度"


def test_leaders_rows_aligned_with_trial_fields(client):
    """2026-11-30 裁决：读口逐行透出试盘同源字段——竞价涨幅 pct0915（09:15 序列
    首帧）/开盘涨幅 pct0925（09:25 撮合终值）/分源 open0925Src/连板 lbState
    （KPL 竞价通道 state），与竞价试盘页同字段同值；试盘行缺席 → None（前端显 -）。"""
    c, db = client
    seed_series(_series_col(db), DATE, [
        {"ts": _cst_ts(DATE, "09:15:06"),
         "it": [{"s": "603135", "zt_buy_amount": 1.2e7, "bidding_pct": 9.97,
                 "price": 10.5}]},
        {"ts": _cst_ts(DATE, "09:25:00"),
         "it": [{"s": "603135", "zt_buy_amount": 1.2e7, "bidding_pct": 6.14,
                 "price": 10.0}]}])
    db["kpl_auction_matched"].docs[DATE] = {
        "_id": DATE, "state": "ok",
        "rows": {"603135": {"pct": 6.14, "price": 10.0, "amount": 5e7, "turnover": 2.0}}}
    db["kpl_daban_pool"].docs[DATE] = {
        "_id": DATE, "bid_items": [{"stock_id": "603135", "plate": "机器人",
                                    "state": "昨日首板"}]}
    doc = c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()
    row = next(x for x in doc["leaders"] if x["code"] == "603135")
    assert row["pct0915"] == 9.97, "竞价涨幅=序列首帧（与试盘页 pct0915 同源）"
    assert row["pct0925"] == 6.14 and row["open0925Src"] == "mbl_terminal"
    assert row["lbState"] == "昨日首板", "连板=KPL 竞价通道 state"
    # 峰值额列原料（与试盘页峰值额同源）及同源试盘行字段：jj_amount/max_amount/end_time 同源透出
    assert row["jjAmount"] == 5e7, "竞价成交额=撮合终值（与试盘页 jj_amount 同源）"
    assert row["maxAmount"] == 1.2e7, "峰值额=序列峰值帧委买额（与试盘页 max_amount 同源）"
    assert row["endTime"] == "09:25:00", "试盘结束=在池至撮合（与试盘页 end_time 同源）"
    # 旧档（判档载荷无承接键）承接读数按当日试盘行现算：消耗率 5e7/1.2e7、absorbOnRead
    assert row["absorbOnRead"] is True
    assert row["consumePct"] == pytest.approx(5e7 / 1.2e7 * 100)
    assert row["absorbThin"] is True and row["residualQueue"] == 0.0
    assert (row["sectorFollowN"], row["sectorFollowState"], row["caps"]) == (None, None, None)
    # 无试盘行的档（旧档日）→ 字段缺位 None，前端显 '-'（不串列不伪装）
    db[R.COLLECTION].docs["2026-11-12:600999"] = {
        "_id": "2026-11-12:600999", "tradingDate": "2026-11-12", "docKind": "leader",
        "code": "600999", "name": "旧档股", "board": "机器人", "status": "ok",
        "realtimePct": 1.0, "auctionPct": 2.0}
    doc2 = c.get("/api/hotlist-jev/auction-leaders", params={"date": "2026-11-12"}).json()
    assert doc2["leaders"], "旧档日须有行（防零迭代恒真）"
    for x in doc2["leaders"]:
        assert x.get("pct0915") is None and x.get("lbState") is None
        assert x.get("jjAmount") is None and x.get("maxAmount") is None and x.get("endTime") is None
        assert x.get("consumePct") is None and x.get("absorbOnRead") is False


def test_apply_absorb_new_doc_reads_struct_facts():
    """新规则判档档：承接/开盘位/跟风读数直读落库判档载荷，不在读口重算。"""
    row = {"code": "603135", "auctionPct": 9.9,
           "structFacts": {"absorbThin": True, "consumePct": 84.9, "openAtLimit": True,
                           "openAtLimitSrc": "price_derived", "residualQueue": 1.0,
                           "residualFloatPct": 0.1, "queueStale": True,
                           "queueRebuildX": 1.31, "breakRiskLevel": None,
                           "caps": ["absorb_thin"], "sectorDemoted": False},
           "trialStrength": {"followN": 3, "followState": "counted"}}
    R._apply_absorb(row, {"jj_amount": 1.0, "last_amount": 2.0})
    assert row["absorbOnRead"] is False and row["consumePct"] == 84.9
    assert row["openAtLimit"] is True and row["openAtLimitSrc"] == "price_derived"
    assert row["caps"] == ["absorb_thin"] and row["absorbThin"] is True
    # 判档载荷无跟风键 → 回退试盘对比载荷
    assert (row["sectorFollowN"], row["sectorFollowState"]) == (3, "counted")


def test_apply_absorb_states():
    """旧档现算：离池行涨停委买额为离池前读数、炸板风险不可判；无试盘行全 None。"""
    row = {"code": "603266", "auctionPct": 10.02}
    R._apply_absorb(row, {"jj_amount": 1.1e7, "last_amount": 1.3e7, "end_time": "09:21:26",
                          "amt0920": 1e7, "circulated_value": 1.5e9})
    assert row["absorbOnRead"] is True and row["queueStale"] is True
    assert row["breakRiskLevel"] is None and row["queueRebuildX"] == pytest.approx(1.3)
    assert row["consumePct"] == pytest.approx(1.1e7 / 1.3e7 * 100)
    assert row["openAtLimit"] is True and row["openAtLimitSrc"] == "pct_threshold"
    row2 = {"code": "600999", "auctionPct": 1.0}
    R._apply_absorb(row2, None)
    assert row2["absorbOnRead"] is False
    assert all(row2[k] is None for k in (
        "openAtLimit", "openAtLimitSrc", "consumePct", "residualQueue", "residualFloatPct",
        "queueStale", "queueRebuildX", "absorbThin", "breakRiskLevel", "caps",
        "sectorDemoted", "sectorFollowN", "sectorFollowState"))


def test_get_selection_caliber_disclosure(client):
    """分层出榜（2026-11-20 任务 C）：selection 口径/硬闸门态自冻结档透传；
    缺档=None 不渲染（fail-visible）；relay alCaliberChip 消费此字段。"""
    c, db = client
    doc0 = c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()
    assert doc0["selection"] is None
    db["hotlist_jev_auction_leader_selections"].docs[DATE] = {
        "_id": DATE, "frozenAt": f"{DATE}T09:25:41+08:00",
        "selection": {"pushN": 2, "unionN": 2, "caliber": "process",
                      "terminalGate": {"state": "terminal_absent", "absentN": 183,
                                       "note": "终值未到，183 只缺席"}}}
    doc = c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()
    sel = doc["selection"]
    assert sel["caliber"] == "process" and sel["selectionFrozen"] is True
    assert sel["terminalGate"]["absentN"] == 183
    assert sel["frozenAt"] == f"{DATE}T09:25:41+08:00"


def test_get_with_narrative(client):
    c, db = client
    doc = c.get("/api/hotlist-jev/auction-leaders",
                params={"date": DATE, "with_narrative": 1}).json()
    row = next(x for x in doc["leaders"] if x["code"] == "603135")
    assert row["narrative"] == "叙事全文"
    assert "auction_leader_seal_today" in row["questionsRaw"]


def test_morning_fields_passthrough(client):
    """晨间叙事/竞价行留痕透传合同：narrativeMorning 与 narrative 同口径
    （仅 with_narrative=1）；bidLineMorning 始终透传；历史档缺 → None。"""
    c, db = client
    col = db[R.COLLECTION]
    col.docs[f"{DATE}:603135"]["narrativeMorning"] = "晨间叙事原文"
    col.docs[f"{DATE}:603135"]["bidLineMorning"] = "竞价（09:25 匹配价）：中重科技"
    row = next(x for x in c.get("/api/hotlist-jev/auction-leaders",
                                params={"date": DATE, "with_narrative": 1}).json()["leaders"]
               if x["code"] == "603135")
    assert row["narrativeMorning"] == "晨间叙事原文"
    assert row["bidLineMorning"] == "竞价（09:25 匹配价）：中重科技"
    row2 = next(x for x in c.get("/api/hotlist-jev/auction-leaders",
                                 params={"date": DATE}).json()["leaders"]
                if x["code"] == "603135")
    assert "narrativeMorning" not in row2
    assert row2["bidLineMorning"] == "竞价（09:25 匹配价）：中重科技"
    col.docs[f"{DATE}:603135"].pop("narrativeMorning")
    col.docs[f"{DATE}:603135"].pop("bidLineMorning")
    row3 = next(x for x in c.get("/api/hotlist-jev/auction-leaders",
                                 params={"date": DATE, "with_narrative": 1}).json()["leaders"]
                if x["code"] == "603135")
    assert row3["narrativeMorning"] is None and row3["bidLineMorning"] is None


def test_get_range_and_no_data(client):
    c, db = client
    doc = c.get("/api/hotlist-jev/auction-leaders",
                params={"start": "2026-11-01", "end": "2026-11-30"}).json()
    assert doc["ok"] and len(doc["leaders"]) == 1
    empty = c.get("/api/hotlist-jev/auction-leaders", params={"date": "2026-11-12"}).json()
    assert empty["no_data"] is True


def test_rerun_missing_token(client):
    c, db = client
    r = c.post("/api/hotlist-jev/auction-leaders/rerun",
               json={"date": DATE, "code": "603135"})
    assert r.json()["errorCode"] == "missing_token"


def test_rerun_bad_payload(client, monkeypatch):
    c, db = client
    import backend.operations.auction_leader_label as AL
    monkeypatch.setattr(AL, "_in_auction_window", lambda: True)
    import os
    os.environ["JEV_CF_TOKEN"] = "x"
    try:
        r = c.post("/api/hotlist-jev/auction-leaders/rerun", json={"date": "", "code": ""})
        assert r.json()["errorCode"] == "bad_payload"
    finally:
        del os.environ["JEV_CF_TOKEN"]


def test_rerun_out_of_window_frozen_member_allowed(client, monkeypatch):
    """盘后重跑恢复（2026-11-30 裁决）：窗外冻结人群内 code 照常重跑，晨间原件
    档保留 live origin。"""
    c, db = client
    import backend.operations.auction_leader_label as AL
    monkeypatch.setenv("JEV_CF_TOKEN", "x")
    monkeypatch.setattr(AL, "_in_auction_window", lambda: False)
    db[AL.SELECTION_FREEZE_COLLECTION].docs[DATE] = {
        "_id": DATE, "rows": [{"code": "603135", "board": "机器人"}]}
    seen = {}

    def fake_run(date, **kw):
        seen.update(kw)
        db[AL.COLLECTION].docs[f"{date}:603135"]["computedAt"] = "2026-11-13T10:00:00.000"
        return {"leaders": 1, "okCount": 1}

    monkeypatch.setattr(AL, "run", fake_run)
    r = c.post("/api/hotlist-jev/auction-leaders/rerun",
               json={"date": DATE, "code": "603135"}).json()
    assert r["ok"] and seen["sample_origin"] == "live"


def test_rerun_out_of_window_non_member_rejected(client, monkeypatch):
    """窗外人群外 code 结构化拒绝零 token（盘后重算出榜会拿终值数据——000158 案）。"""
    c, db = client
    import backend.operations.auction_leader_label as AL
    monkeypatch.setenv("JEV_CF_TOKEN", "x")
    monkeypatch.setattr(AL, "_in_auction_window", lambda: False)
    db[AL.SELECTION_FREEZE_COLLECTION].docs[DATE] = {
        "_id": DATE, "rows": [{"code": "999999", "board": "机器人"}]}
    called = []

    def fake_run(date, **kw):
        called.append(date)
        return {"leaders": 1}

    monkeypatch.setattr(AL, "run", fake_run)
    r = c.post("/api/hotlist-jev/auction-leaders/rerun",
               json={"date": DATE, "code": "603135"}).json()
    assert r["errorCode"] == "code_not_in_frozen_selection" and not called


def test_rerun_out_of_window_rebuilt_doc_downgrades_backfill(client, monkeypatch):
    """窗外重跑盘后重建档（非晨间原件）→ origin 降 backfill，不入 live 锚人群。"""
    c, db = client
    import backend.operations.auction_leader_label as AL
    monkeypatch.setenv("JEV_CF_TOKEN", "x")
    monkeypatch.setattr(AL, "_in_auction_window", lambda: False)
    db[AL.SELECTION_FREEZE_COLLECTION].docs[DATE] = {
        "_id": DATE, "rows": [{"code": "603135", "board": "机器人"}]}
    db[AL.COLLECTION].docs[f"{DATE}:603135"]["computedAt"] = "2026-11-13T14:00:00.000"
    seen = {}

    def fake_run(date, **kw):
        seen.update(kw)
        db[AL.COLLECTION].docs[f"{date}:603135"]["computedAt"] = "2026-11-13T14:05:00.000"
        return {"leaders": 1, "okCount": 1}

    monkeypatch.setattr(AL, "run", fake_run)
    r = c.post("/api/hotlist-jev/auction-leaders/rerun",
               json={"date": DATE, "code": "603135"}).json()
    assert r["ok"] and seen["sample_origin"] == "backfill"


def test_rerun_success_summary_and_force(client, monkeypatch):
    c, db = client
    import backend.operations.auction_leader_label as AL
    monkeypatch.setattr(AL, "_in_auction_window", lambda: True)
    monkeypatch.setenv("JEV_CF_TOKEN", "x")
    seen = {}

    def fake_run(date, **kw):
        seen.update(kw)
        db[AL.COLLECTION].docs[f"{date}:603135"]["computedAt"] = "2026-11-13T09:30:00.000"
        return {"leaders": 1, "okCount": 2, "degraded": 0, "tokensUsed": 240}

    monkeypatch.setattr(AL, "run", fake_run)
    r = c.post("/api/hotlist-jev/auction-leaders/rerun",
               json={"date": DATE, "code": "603135"}).json()
    assert r["ok"] and r["summary"]["labeled"] == 1 and r["summary"]["okCount"] == 2
    assert seen["force"] is True and seen["codes"] == {"603135"}
    assert seen["sample_origin"] == "live"


def test_rerun_not_rerun_when_computedAt_stale(client, monkeypatch):
    c, db = client
    import backend.operations.auction_leader_label as AL
    monkeypatch.setattr(AL, "_in_auction_window", lambda: True)
    monkeypatch.setenv("JEV_CF_TOKEN", "x")
    monkeypatch.setattr(AL, "run", lambda date, **kw: {"leaders": 0})
    r = c.post("/api/hotlist-jev/auction-leaders/rerun",
               json={"date": DATE, "code": "603135"}).json()
    assert r["errorCode"] == "not_rerun"


def test_rerun_not_written(client, monkeypatch):
    c, db = client
    import backend.operations.auction_leader_label as AL
    monkeypatch.setattr(AL, "_in_auction_window", lambda: True)
    monkeypatch.setenv("JEV_CF_TOKEN", "x")

    def fake_run(date, **kw):
        db[AL.COLLECTION].docs.pop(f"{date}:603135", None)
        return {"leaders": 0}

    monkeypatch.setattr(AL, "run", fake_run)
    r = c.post("/api/hotlist-jev/auction-leaders/rerun",
               json={"date": DATE, "code": "603135"}).json()
    assert r["errorCode"] == "not_written"


def test_rerun_backfill_origin_passthrough(client, monkeypatch):
    c, db = client
    import backend.operations.auction_leader_label as AL
    monkeypatch.setattr(AL, "_in_auction_window", lambda: True)
    monkeypatch.setenv("JEV_CF_TOKEN", "x")
    db[AL.COLLECTION].docs[f"{DATE}:603135"]["sampleOrigin"] = "backfill"
    seen = {}

    def fake_run(date, **kw):
        seen.update(kw)
        db[AL.COLLECTION].docs[f"{date}:603135"]["computedAt"] = "2026-11-13T09:31:00.000"
        return {"leaders": 1, "okCount": 1}

    monkeypatch.setattr(AL, "run", fake_run)
    r = c.post("/api/hotlist-jev/auction-leaders/rerun",
               json={"date": DATE, "code": "603135"}).json()
    assert r["ok"] and seen["sample_origin"] == "backfill"


def test_read_settles_pending_outcome_write_behind(client):
    """结局结算 write-behind（2026-11-30 与 16:10 槽解耦）：读口对可结算历史日存在
    待结算档 → 进程内结算落库（outcomeSealedToday），settleState 披露；结算异常
    不阻断清单（fail-visible 由 settle_pending_dates 内部兜底）。"""
    c, db = client
    import backend.operations.auction_leader_label as AL
    db["kpl_daban_pool"].docs[DATE] = {"_id": DATE, "items": [
        {"stock_id": "603135", "pool_state": "sealed"}]}
    r = c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()
    assert r["ok"] and r["nodeFilter"]["settleState"]["settledDates"] == [DATE]
    assert db[AL.COLLECTION].docs[f"{DATE}:603135"]["outcomeSealedToday"] is True


def test_no_param_500_cap_truncated(client):
    c, db = client
    col = db[R.COLLECTION]
    col.docs.pop(f"{DATE}:board:机器人", None)   # sector 档占帽会让 leader 窗=499
    for i in range(501):
        code = f"{i:06d}"
        col.docs[f"{DATE}:{code}"] = {
            "_id": f"{DATE}:{code}", "tradingDate": DATE, "docKind": "leader",
            "code": code, "name": f"股{i}", "board": "机器人", "status": "ok"}
    doc = c.get("/api/hotlist-jev/auction-leaders").json()
    assert doc["truncated"] is True
    labeled = [r for r in doc["leaders"] if not r.get("labelMissing")]
    assert len(labeled) == 500


def test_legacy_doc_auction_pct_joined_from_bid_lane(client):
    """2026-11-14 修复：旧档（auctionPct=推送实时 pct）读口 join bid 通道 bidding_pct。"""
    c, db = client
    db["kpl_daban_pool"].docs[DATE] = {
        "_id": DATE, "bid_date": DATE,
        "bid_items": [{"stock_id": "603135", "bidding_pct": 5.5, "pct": 3.0}]}
    doc = c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()
    row = next(x for x in doc["leaders"] if x["code"] == "603135")
    assert row["auctionPct"] == 5.5       # 真竞价值（bid 通道 join）
    assert row["realtimePct"] == 3.0      # 原 auctionPct（推送实时）转 realtimePct


def test_legacy_doc_no_bid_lane_auction_pct_none(client):
    """旧档无 bid 通道档 → 竞价涨幅 None（fail-visible，不拿实时冒充）。"""
    c, db = client
    doc = c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()
    row = next(x for x in doc["leaders"] if x["code"] == "603135")
    assert row["auctionPct"] is None
    assert row["realtimePct"] == 3.0


def test_new_doc_auction_pct_stored_direct(client):
    """新档（含 realtimePct）→ 直读落库 auctionPct/realtimePct，不再 join。"""
    c, db = client
    d = db[R.COLLECTION].docs[f"{DATE}:603135"]
    d["auctionPct"] = 6.2
    d["realtimePct"] = 3.0
    # 即便 bid 通道给了不同值，新档以落库为准
    db["kpl_daban_pool"].docs[DATE] = {
        "_id": DATE, "bid_items": [{"stock_id": "603135", "bidding_pct": 9.9}]}
    doc = c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()
    row = next(x for x in doc["leaders"] if x["code"] == "603135")
    assert row["auctionPct"] == 6.2
    assert row["realtimePct"] == 3.0


def test_evidence_fields_exposed(client):
    """事件列证据字段透传（复刻题材龙头）。"""
    c, db = client
    d = db[R.COLLECTION].docs[f"{DATE}:603135"]
    d["evidenceIndustry"] = "机器人产业"
    d["evidenceBoardResolved"] = True
    d["evidenceKwordTags"] = ["减速器", "伺服"]
    d["evidenceEventTitles"] = ["某事件"]
    doc = c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()
    row = next(x for x in doc["leaders"] if x["code"] == "603135")
    assert row["evidenceIndustry"] == "机器人产业"
    assert row["evidenceBoardResolved"] is True
    assert row["evidenceKwordTags"] == ["减速器", "伺服"]
    assert row["evidenceEventTitles"] == ["某事件"]


def test_legacy_evidence_reconstructed(client, monkeypatch):
    """旧档事件列证据三徽章读口重建（单一事实源 build_theme_evidence_block）。"""
    c, db = client
    from backend.analysis.hotlist import theme_event_digest as digest
    calls = []
    def fake_block(db_, *, board_name, date, leader_code=None, **kw):
        calls.append((board_name, date))
        return {"industry": {"name": "机器人产业"}, "boardResolved": True,
                "kwordTags": ["减速器"], "events": [], "news": []}
    monkeypatch.setattr(digest, "build_theme_evidence_block", fake_block)
    doc = c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()
    row = next(x for x in doc["leaders"] if x["code"] == "603135")
    assert row["evidenceIndustry"] == "机器人产业"
    assert row["evidenceBoardResolved"] is True
    assert row["evidenceKwordTags"] == ["减速器"]
    assert calls, "旧档应触发证据重建"


def test_new_doc_evidence_no_reconstruction(client, monkeypatch):
    """新档（含 evidenceKwordTags）直读落库，不触发读口重建。"""
    c, db = client
    d = db[R.COLLECTION].docs[f"{DATE}:603135"]
    d["realtimePct"] = 3.0
    d["evidenceIndustry"] = "存储产业"
    d["evidenceBoardResolved"] = True
    d["evidenceKwordTags"] = ["芯片"]
    from backend.analysis.hotlist import theme_event_digest as digest
    def boom(*a, **k):
        raise AssertionError("新档不应触发证据重建")
    monkeypatch.setattr(digest, "build_theme_evidence_block", boom)
    doc = c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()
    row = next(x for x in doc["leaders"] if x["code"] == "603135")
    assert row["evidenceIndustry"] == "存储产业"
    assert row["evidenceKwordTags"] == ["芯片"]


def test_legacy_evidence_reconstruction_failure_fail_visible(client, monkeypatch):
    """证据重建失败 → 三字段 None/[]，不阻断读口（fail-visible）。"""
    c, db = client
    from backend.analysis.hotlist import theme_event_digest as digest
    def boom(*a, **k):
        raise RuntimeError("corpus read boom")
    monkeypatch.setattr(digest, "build_theme_evidence_block", boom)
    doc = c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()
    assert doc["ok"]
    row = next(x for x in doc["leaders"] if x["code"] == "603135")
    assert row["evidenceIndustry"] is None
    assert row["evidenceKwordTags"] == []


def test_pct_normalization_legacy_and_new(client):
    """评审 M2：空串/非数字 bidding_pct 与落库值两分支统一归一 None（不 coerce 成 0）。"""
    c, db = client
    # 旧档：bid 通道 bidding_pct 为空串 → auctionPct=None（垫后，非 0）
    db["kpl_daban_pool"].docs[DATE] = {
        "_id": DATE, "bid_items": [{"stock_id": "603135", "bidding_pct": ""}]}
    doc = c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()
    row = next(x for x in doc["leaders"] if x["code"] == "603135")
    assert row["auctionPct"] is None
    assert row["realtimePct"] == 3.0
    # 新档：落库 auctionPct 空串 / realtimePct 非数字串 → 双双 None
    d = db[R.COLLECTION].docs[f"{DATE}:603135"]
    d["auctionPct"] = ""
    d["realtimePct"] = "abc"
    doc = c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()
    row = next(x for x in doc["leaders"] if x["code"] == "603135")
    assert row["auctionPct"] is None
    assert row["realtimePct"] is None


def _seed_trial_day(db, date=DATE):
    """§7.17 raw 退役：试盘日种子=官方序列档（4 股两帧撤减，与原 raw 同值形态）。"""
    from backend.services.jev import jiuyan_board, jiuyan_industry_root
    jiuyan_board.reset_jiuyan_board_cache()
    jiuyan_industry_root.reset_jiuyan_industry_root_cache()
    db["jiuyan_industry_stocks"].docs["node:机器人"] = {
        "_id": "node:机器人", "name": "机器人", "stockN": 4, "batchDate": "2026-10-25",
        "stocks": [{"code": c} for c in ("600100", "600101", "600102", "600103")]}
    db["stock_names"].docs["600100"] = {"code": "600100", "name": "甲"}
    db["stock_names"].docs["600102"] = {"code": "600102", "name": "丙"}
    _seed_trial_series(db, date)


# ── 行源待打标补行（多源选股，2026-11-30 裁决）：冻结档 + picks ───────────


def test_get_frozen_rows_and_picks_labelmissing(client):
    """行源 ∪ 冻结人群 ∪ picks：冻结档有行无档 → labelMissing 行（源/板籍/
    trialStrength 快照透传）；picks 无档 → status=pending 行；已打标不重复。"""
    c, db = client
    db["hotlist_jev_auction_leader_selections"].docs[DATE] = {
        "_id": DATE, "frozenAt": f"{DATE}T09:26:00+08:00",
        "selection": {"unionN": 1},
        "rows": [{"code": "600100", "name": "甲", "board": "机器人",
                  "selectionSources": ["auction_push"], "primarySource": "auction_push",
                  "pushBoard": "机器人",
                  "trialStrength": {"pct0925": 6.14, "lastAmount": 1.2e7}}]}
    db["hotlist_jev_auction_leader_picks"].docs[DATE] = {
        "_id": DATE, "date": DATE,
        "picks": [{"code": "600100", "name": "甲", "pickedAt": "t1"},
                  {"code": "600200", "name": "手动股", "pickedAt": "t2"}]}
    doc = c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()
    assert doc["ok"]
    rows = {x["code"]: x for x in doc["leaders"]}
    # 冻结档缺档行：labelMissing=True + 快照透传
    fr = rows["600100"]
    assert fr["labelMissing"] is True
    assert fr["selectionSources"] == ["auction_push"]
    assert fr["trialStrength"]["pct0925"] == 6.14
    # picks 待打标行：status=pending（600100 已在冻结行，不重复出行）
    pk = rows["600200"]
    assert pk["status"] == "pending"
    assert pk["selectionSources"] == ["manual_pick"]
    assert pk["primarySource"] == "manual_pick"
    assert doc["nodeFilter"]["labelMissingRows"] == 1, "冻结缺档行计数"
    assert doc["nodeFilter"]["pendingRows"] == 1, "picks 待打标行单独计数"


def test_get_pending_rows_error_fail_visible(client, monkeypatch):
    """补行读失败 → nodeFilter.pendingRowsError 留痕，labels 清单不受阻。"""
    c, db = client

    def boom(*a, **k):
        raise RuntimeError("frozen read boom")

    import backend.operations.auction_leader_label as AL
    monkeypatch.setattr(AL, "load_frozen_selection", boom)
    doc = c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()
    assert doc["ok"] and doc["leaders"]
    assert "frozen read boom" in doc["nodeFilter"]["pendingRowsError"]


# ── 手动选股 pick/unpick（多源选股第 1 源）───────────────────────────────

def test_pick_rejected_when_not_in_trial(client, monkeypatch):
    """试盘列表外 code 结构化拒绝（零 token 零名单写入）。"""
    c, db = client
    monkeypatch.setattr(R, "load_trial_rows",
                        lambda db_, d: ({"600100": {"name": "甲"}}, {}))
    r = c.post("/api/hotlist-jev/auction-leaders/pick",
               json={"date": DATE, "codes": ["600999"]}).json()
    assert r["ok"] is False and r["errorCode"] == "rejected"
    assert r["rejected"] == ["600999"]
    assert DATE not in db["hotlist_jev_auction_leader_picks"].docs, "全拒不得写名单档"


def test_pick_pending_before_gate(client, monkeypatch):
    """窗内（09:25:40 前）只写 picks → pending 交晨跑（硬闸门前选出约束不变）。"""
    c, db = client
    monkeypatch.setattr(R, "load_trial_rows",
                        lambda db_, d: ({"600100": {"name": "甲"}}, {}))
    monkeypatch.setattr(R, "_pick_today", lambda: DATE)
    monkeypatch.setattr(R, "_pick_now_hmss", lambda: "09:25:00")
    r = c.post("/api/hotlist-jev/auction-leaders/pick",
               json={"date": DATE, "codes": ["600100", "600999"]}).json()
    assert r["ok"] and r["action"] == "pending"
    assert r["reason"] == "before_morning_gate"
    assert r["picked"] == ["600100"] and r["rejected"] == ["600999"]
    picks = db["hotlist_jev_auction_leader_picks"].docs[DATE]["picks"]
    assert [p["code"] for p in picks] == ["600100"] and picks[0]["name"] == "甲"


def test_pick_pending_on_run_busy(client, monkeypatch):
    """晨跑持锁（run_busy）→ pending 交重试自愈（名单已落，零 token 折损）。"""
    c, db = client
    monkeypatch.setattr(R, "load_trial_rows",
                        lambda db_, d: ({"600100": {"name": "甲"}}, {}))
    monkeypatch.setattr(R, "_pick_today", lambda: DATE)
    monkeypatch.setattr(R, "_pick_now_hmss", lambda: "09:26:10")
    monkeypatch.setenv("JEV_CF_TOKEN", "x")
    import backend.operations.auction_leader_label as AL
    monkeypatch.setattr(AL, "run", lambda date, **kw: {"busy": True,
                                                       "skippedReason": "run_busy"})
    r = c.post("/api/hotlist-jev/auction-leaders/pick",
               json={"date": DATE, "codes": ["600100"]}).json()
    assert r["ok"] and r["action"] == "pending" and r["reason"] == "run_busy"


def test_pick_labels_immediately_after_gate(client, monkeypatch):
    """窗外 + 锁空闲：confirm_budget 即时打标（codes=名单差集，预算披露）。"""
    c, db = client
    monkeypatch.setattr(R, "load_trial_rows",
                        lambda db_, d: ({"600100": {"name": "甲"}}, {}))
    monkeypatch.setattr(R, "_pick_today", lambda: DATE)
    monkeypatch.setattr(R, "_pick_now_hmss", lambda: "09:31:00")
    monkeypatch.setenv("JEV_CF_TOKEN", "x")
    import backend.operations.auction_leader_label as AL
    seen = {}

    def fake_run(date, **kw):
        seen.update(kw)
        return {"leaders": 1, "okCount": 1, "degraded": 0, "tokensUsed": 220}

    monkeypatch.setattr(AL, "run", fake_run)
    r = c.post("/api/hotlist-jev/auction-leaders/pick",
               json={"date": DATE, "codes": ["600100"]}).json()
    assert r["ok"] and r["action"] == "labeled"
    assert r["summary"]["okCount"] == 1 and r["summary"]["tokensUsed"] == 220
    assert seen["codes"] == {"600100"} and seen["confirm_budget"] is True


def test_pick_already_labeled_skip_refire(client, monkeypatch):
    """已有 ok 个股档 → already_labeled 跳过（幂等不重烧）。"""
    c, db = client
    monkeypatch.setattr(R, "load_trial_rows",
                        lambda db_, d: ({"600100": {"name": "甲"}}, {}))
    monkeypatch.setattr(R, "_pick_today", lambda: DATE)
    monkeypatch.setattr(R, "_pick_now_hmss", lambda: "09:31:00")
    monkeypatch.setenv("JEV_CF_TOKEN", "x")
    import backend.operations.auction_leader_label as AL
    db[AL.COLLECTION].docs[f"{DATE}:600100"] = {
        "_id": f"{DATE}:600100", "tradingDate": DATE, "docKind": "leader",
        "code": "600100", "status": "ok"}
    called = []
    monkeypatch.setattr(AL, "run", lambda date, **kw: called.append(date) or {})
    r = c.post("/api/hotlist-jev/auction-leaders/pick",
               json={"date": DATE, "codes": ["600100"]}).json()
    assert r["ok"] and r["action"] == "already_labeled"
    assert r["alreadyLabeled"] == ["600100"]
    assert not called


def test_pick_token_missing_pending(client, monkeypatch):
    """token 缺失：名单照写（晨跑照跑），即时打标降级 pending 披露。"""
    c, db = client
    monkeypatch.setattr(R, "load_trial_rows",
                        lambda db_, d: ({"600100": {"name": "甲"}}, {}))
    monkeypatch.setattr(R, "_pick_today", lambda: DATE)
    monkeypatch.setattr(R, "_pick_now_hmss", lambda: "09:31:00")
    r = c.post("/api/hotlist-jev/auction-leaders/pick",
               json={"date": DATE, "codes": ["600100"]}).json()
    assert r["ok"] and r["action"] == "pending" and r["reason"] == "token_missing"
    assert db["hotlist_jev_auction_leader_picks"].docs[DATE]["picks"]


def test_pick_history_date_not_pending(client, monkeypatch):
    """历史日补选不落 pending（晨跑不会跑历史日，pending 会永缺档）→
    直接走即时打标路径（token 在场 + 锁空闲）。"""
    c, db = client
    monkeypatch.setattr(R, "load_trial_rows",
                        lambda db_, d: ({"600100": {"name": "甲"}}, {}))
    # 今日真实墙钟无论几点，date=历史日 → 不进 pending 门
    monkeypatch.setenv("JEV_CF_TOKEN", "x")
    import backend.operations.auction_leader_label as AL
    seen = {}

    def fake_run(date, **kw):
        seen.update(kw)
        return {"leaders": 1, "okCount": 1, "tokensUsed": 120}

    monkeypatch.setattr(AL, "run", fake_run)
    r = c.post("/api/hotlist-jev/auction-leaders/pick",
               json={"date": DATE, "codes": ["600100"]}).json()
    assert r["ok"] and r["action"] == "labeled", r
    assert seen["codes"] == {"600100"}


def test_get_picks_read(client, monkeypatch):
    """GET /auction-leaders/picks：名单 + 来源芯片（登记序徽章）；空档日空名单。"""
    c, db = client
    monkeypatch.setattr(R, "load_trial_rows",
                        lambda db_, d: ({"600100": {"name": "甲"}}, {}))
    from backend.operations.auction_selection_sources import add_picks
    add_picks(db, DATE, [{"code": "600100", "name": "甲"}])
    r = c.get("/api/hotlist-jev/auction-leaders/picks", params={"date": DATE}).json()
    assert r["ok"] and [p["code"] for p in r["picks"]] == ["600100"]
    assert r["sourceChips"]["600100"] == ["手动"]
    assert "trialReadError" not in r
    empty = c.get("/api/hotlist-jev/auction-leaders/picks",
                  params={"date": "2026-11-12"}).json()
    assert empty["ok"] and empty["picks"] == []


def test_get_picks_trial_read_error_disclosed(client, monkeypatch):
    """试盘读失败 → trialReadError 留痕（芯片如实缩水，不伪装）。"""
    c, db = client

    def boom(db_, date):
        raise RuntimeError("series down")

    monkeypatch.setattr(R, "load_trial_rows", boom)
    r = c.get("/api/hotlist-jev/auction-leaders/picks", params={"date": DATE}).json()
    assert r["ok"] and "series down" in r["trialReadError"]


def test_unpick_removes_and_keeps_labeled(client, monkeypatch):
    """unpick：名单剔除（已落 label 档 code 保留并披露 labeledKept）。"""
    c, db = client
    from backend.operations.auction_selection_sources import add_picks
    add_picks(db, DATE, [{"code": "600100", "name": "甲"},
                         {"code": "600200", "name": "乙"}])
    import backend.operations.auction_leader_label as AL
    db[AL.COLLECTION].docs[f"{DATE}:600100"] = {
        "_id": f"{DATE}:600100", "tradingDate": DATE, "docKind": "leader",
        "code": "600100", "status": "ok"}
    r = c.post("/api/hotlist-jev/auction-leaders/unpick",
               json={"date": DATE, "codes": ["600100", "600200"]}).json()
    assert r["ok"] and r["removed"] == 2 and r["pickN"] == 0
    assert r["labeledKept"] == ["600100"]


def test_trial_strength_passthrough_labeled_doc(client):
    """已打标 trial 源 doc：selectionSources/trialStrength 直读透传。"""
    c, db = client
    d = db[R.COLLECTION].docs[f"{DATE}:603135"]
    d["selectionSources"] = ["auction_push", "auction_trial_strength"]
    d["trialStrength"] = {"boardAmt": 2.4e8, "btier": "中热 1-5亿", "rank": 3,
                          "boardTrialN": 4, "peakRatio": 172.41}
    doc = c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()
    row = next(x for x in doc["leaders"] if x["code"] == "603135")
    assert row["selectionSources"] == ["auction_push", "auction_trial_strength"]
    assert row["trialStrength"]["rank"] == 3


# ── 竞价试盘日档读口（§7.14 迁链；2026-11-18 §7.17 raw 整集合退役→单主链）──
# 单主链三态 + 日期索引 + 回退 + 行情补全，全 FakeDb 零网络零 jev。

def _cst_ts(date: str, hm: str) -> float:
    from datetime import datetime, timedelta, timezone
    h, m, s = (int(x) for x in hm.split(":"))
    return datetime.strptime(date, "%Y-%m-%d").replace(
        hour=h, minute=m, second=s, tzinfo=timezone(timedelta(hours=8))).timestamp()


def _seed_trial_series(db, date=DATE, codes=None):
    """官方序列档夹具：首/末两帧 + amt 原料帧——
    pct 09:19 涨停 10.01 → 09:23:30 跌破 9.5（打开事件）→ 末帧撮合 pct；
    委买 09:16 1e7 → 09:22 2.4e6 → 打开帧 1.26e7 → 末帧 1.2e7（撤幅 4.8%≤10，
    末段委买增 9.6e6）；竞价额 0.25→0.42→1.0 倍。
    amt 时间线供 peakFrame f3/f4 判据原料；codes 默认 4 股。"""
    pcts = {"600100": 7.0, "600101": 8.0, "600102": 9.0, "600103": 6.5}
    use = codes or list(pcts)
    amt = 6e7
    frames = [
        ("09:16:00", None, 1e7, amt * 0.1),
        ("09:19:00", 10.01, 1.05e7, amt * 0.25),
        ("09:22:00", 10.01, 2.4e6, amt * 0.42),
        ("09:23:30", 9.5, 1.26e7, amt * 0.47),
        ("09:25:00", None, 1.2e7, amt),   # §22：在池至撮合（end_time≥09:25 门）
    ]
    ticks = []
    for hm, pv, zb, av in frames:
        ticks.append({"ts": _cst_ts(date, hm), "it": [
            {"s": c, "bidding_pct": pv if pv is not None else pcts.get(c, 5.0),
             "bidding_amount": av, "bidding_turnover": 1.2, "zt_buy_amount": zb,
             "price": 10.0, "pct": pv if pv is not None else pcts.get(c, 5.0),
             "real_float": 5e9} for c in use]})
    # 单主链（2026-11-20 裁决）：jj_percent 终值=MBL 撮合终值档（TDX 应急退役）
    seed_series(_series_col(db), date, ticks,
                updated_at=f"{date}T09:26:09+08:00",
                window=["09:15:00", "09:27:00"])
    db["kpl_auction_matched"].docs[date] = {
        "_id": date, "state": "ok",
        "rows": {c: {"pct": pcts.get(c, 5.0), "price": 10.0,
                     "amount": amt, "turnover": 1.2} for c in use}}


def test_auction_trial_derived_single_main_chain(client):
    """§7.17 raw 退役 → 官方序列派生单主链（无历史档回退）。"""
    c, db = client
    _seed_trial_series(db)
    try:
        doc = c.get("/api/hotlist-jev/auction-trial", params={"date": DATE}).json()
        assert doc["ok"] and not doc.get("degraded")
        d = doc["doc"]
        assert d["source"] == "kpl_bidding_series_derived"
        assert set(d["rows"]) == {"600100", "600101", "600102", "600103"}
        assert d["nRows"] == 4
        assert d["savedAt"] == f"{DATE}T09:26:09+08:00"
        assert doc["trialState"]["state"] == "ok"
        # 派生行观测值字段在场、无源字段如实缺席（不补 0）
        r = d["rows"]["600102"]
        assert r["first_amount"] == 1e7 and r["last_amount"] == 1.2e7
        assert r["start_time"] == "09:16:00" and r["end_time"] == "09:25:00"
        assert r["first_add"] == 5e5       # 09:16 1e7 → 09:19 1.05e7 首笔追加
        assert r["price"] == 10.0 and r["percent"] == 9.0
        assert r["circulated_value"] == 5e9
        assert r["pre_percent"] is None    # 昨涨幅无零外呼本地源
        # 承接读数随行透出（与龙头读口同一实现）：消耗率=竞价成交额÷撮合时涨停
        # 委买额；成交额超过委买额 → 剩余封单按 0（队列不可为负）
        assert set(("consume_pct", "residual_queue", "residual_float_pct", "queue_stale",
                    "queue_rebuild_x", "break_risk_level")) <= set(r)
        assert r["consume_pct"] == pytest.approx(r["jj_amount"] / r["last_amount"] * 100)
        assert r["residual_queue"] == 0.0 and r["residual_float_pct"] == 0.0
        assert r["queue_stale"] is False
        full = dict(r, jj_amount=3e6, amt0920=6e6)
        am = R.absorb_metrics(full)
        assert am["consume_pct"] == pytest.approx(25.0)
        assert am["residual_float_pct"] == pytest.approx(0.9e7 / 5e9 * 100)
        assert am["queue_rebuild_x"] == pytest.approx(2.0) and am["break_risk_level"] == "mid"
    finally:
        from backend.services.jev import jiuyan_board, jiuyan_industry_root
        jiuyan_board.reset_jiuyan_board_cache()
        jiuyan_industry_root.reset_jiuyan_industry_root_cache()


def test_auction_trial_mbl_tab_membership_exposed(client):
    """MBL 页签成员资格跨帧并集注入行 + 计数（前端勾选过滤供数）。"""
    c, db = client
    _seed_trial_series(db)
    db["kpl_mbl_series"].docs[DATE] = {
        "_id": DATE, "frames": [
            {"tabs": {"600100": [0], "600102": [0]}, "tabCounts": {0: 2}},
            {"tabs": {"600102": [1]}, "tabCounts": {1: 1}}]}
    try:
        d = c.get("/api/hotlist-jev/auction-trial", params={"date": DATE}).json()["doc"]
        assert d["rows"]["600102"]["mblTabs"] == [0, 1], "跨帧并集成员资格"
        assert d["rows"]["600100"]["mblTabs"] == [0]
        assert "mblTabs" not in d["rows"]["600101"], "未被页签跟踪不伪装"
        assert d["mblTabCounts"] == {"0": 2, "1": 1}, "JSON 键为串"
    finally:
        from backend.services.jev import jiuyan_board, jiuyan_industry_root
        jiuyan_board.reset_jiuyan_board_cache()
        jiuyan_industry_root.reset_jiuyan_industry_root_cache()


def test_auction_trial_mbl_tabs_read_error_disclosed(client):
    """MBL series 读取异常不伪装成合法缺席，mblTabsError 结构化留痕。"""
    c, db = client
    _seed_trial_series(db)
    db["kpl_mbl_series"].docs[DATE] = {"_id": DATE, "frames": 5}   # 非 list 触发读取异常
    try:
        d = c.get("/api/hotlist-jev/auction-trial", params={"date": DATE}).json()["doc"]
        assert "TypeError" in d["mblTabsError"]
        assert d["mblTabCounts"] == {}
        assert all("mblTabs" not in r for r in d["rows"].values())
    finally:
        from backend.services.jev import jiuyan_board, jiuyan_industry_root
        jiuyan_board.reset_jiuyan_board_cache()
        jiuyan_industry_root.reset_jiuyan_industry_root_cache()


def test_auction_trial_both_absent_degraded(client):
    """全源无档 → 结构化降级（不伪装成功/不伪造 0）。"""
    c, _db = client
    doc = c.get("/api/hotlist-jev/auction-trial").json()
    assert doc["ok"] and doc["degraded"] and doc["doc"] is None
    assert doc["dates"] == []


def test_auction_trial_latest_series_index(client):
    """日期索引=series；无 date 取最新有档日。"""
    c, db = client
    _seed_trial_day(db, DATE)
    _seed_trial_series(db, "2026-11-18", codes=["600102"])
    try:
        doc = c.get("/api/hotlist-jev/auction-trial").json()
        assert doc["dates"] == [DATE, "2026-11-18"]
        assert doc["doc"]["tradingDate"] == "2026-11-18"
        assert doc["doc"]["source"] == "kpl_bidding_series_derived"
        assert set(doc["doc"]["rows"]) == {"600102"}
    finally:
        from backend.services.jev import jiuyan_board, jiuyan_industry_root
        jiuyan_board.reset_jiuyan_board_cache()
        jiuyan_industry_root.reset_jiuyan_industry_root_cache()


def test_auction_trial_date_fallback_earlier(client):
    """请求日双源皆缺 → 向更早有用日回退并 dateFallback 透出（不冒充当日）。"""
    c, db = client
    _seed_trial_day(db, DATE)
    try:
        doc = c.get("/api/hotlist-jev/auction-trial",
                    params={"date": "2026-11-18"}).json()
        assert doc["dateFallback"] == {"requested": "2026-11-18", "served": DATE}
        assert doc["doc"]["tradingDate"] == DATE
    finally:
        from backend.services.jev import jiuyan_board, jiuyan_industry_root
        jiuyan_board.reset_jiuyan_board_cache()
        jiuyan_industry_root.reset_jiuyan_industry_root_cache()


def test_auction_trial_partial_fields_not_zeroed(client):
    """部分股末帧委买额缺位 → 该股如实缺席，其余股照显（不连带清空/不补 0）。"""
    c, db = client
    _seed_trial_series(db, codes=["600102", "600900"])
    ticks = _series_ticks(db, DATE)
    for it in ticks[-1]["it"]:
        if it["s"] == "600900":
            del it["zt_buy_amount"]
    try:
        doc = c.get("/api/hotlist-jev/auction-trial", params={"date": DATE}).json()
        assert set(doc["doc"]["rows"]) == {"600102"}
        assert doc["trialState"]["state"] == "ok"
    finally:
        from backend.services.jev import jiuyan_board, jiuyan_industry_root
        jiuyan_board.reset_jiuyan_board_cache()
        jiuyan_industry_root.reset_jiuyan_industry_root_cache()


def test_auction_trial_no_date_fallback_when_today_empty(client):
    """评审 M1：最新日序列档零可用行（委买全 0）→ 无 date 也回退历史档，不吞数据。"""
    c, db = client
    _seed_trial_day(db, DATE)
    seed_series(_series_col(db), "2026-11-18",
                [{"ts": _cst_ts("2026-11-18", "09:16:00"),
                  "it": [{"s": "600102", "zt_buy_amount": 0}]}],
                updated_at="2026-11-18T09:26:09+08:00")
    try:
        doc = c.get("/api/hotlist-jev/auction-trial").json()
        assert doc["ok"] and not doc.get("degraded")
        assert doc["dateFallback"] == {"requested": "2026-11-18", "served": DATE}
        assert doc["doc"]["tradingDate"] == DATE
        assert doc["trialState"]["source"] == "kpl_bidding_series_derived"
    finally:
        from backend.services.jev import jiuyan_board, jiuyan_industry_root
        jiuyan_board.reset_jiuyan_board_cache()
        jiuyan_industry_root.reset_jiuyan_industry_root_cache()


def test_auction_trial_derive_exception_degraded(client, monkeypatch):
    """§7.17 无回退：derive 抛异常 → 结构化降级 derive_failed 留痕，不伪装。"""
    c, db = client
    _seed_trial_day(db)
    from backend.operations import auction_trial_derive as D

    def boom(*a, **k):
        raise RuntimeError("derive boom")
    monkeypatch.setattr(D, "derive_trial_rows_from_series", boom)
    doc = c.get("/api/hotlist-jev/auction-trial", params={"date": DATE}).json()
    assert doc["degraded"] and doc["doc"] is None
    assert doc["trialState"]["state"] == "derive_failed:RuntimeError"


def test_auction_trial_both_absent_trialstate(client):
    """评审 m4：双缺降级断言 trialState 在场 + reason 结构化。"""
    c, _db = client
    doc = c.get("/api/hotlist-jev/auction-trial", params={"date": DATE}).json()
    assert doc["degraded"] and doc["doc"] is None
    assert doc["trialState"]["state"] == "absent"
    assert doc["trialState"]["reason"] == "no_series_archive"
    assert DATE in doc["reason"]


def test_auction_trial_fallback_to_series_day(client):
    """评审 m4：跨日回退命中更早日为 series 派生（源序不变）。"""
    c, db = client
    _seed_trial_day(db, DATE)
    _seed_trial_series(db, "2026-11-17", codes=["600102"])
    try:
        doc = c.get("/api/hotlist-jev/auction-trial",
                    params={"date": "2026-11-18"}).json()
        assert doc["dateFallback"] == {"requested": "2026-11-18", "served": "2026-11-17"}
        assert doc["doc"]["source"] == "kpl_bidding_series_derived"
        assert set(doc["doc"]["rows"]) == {"600102"}
    finally:
        from backend.services.jev import jiuyan_board, jiuyan_industry_root
        jiuyan_board.reset_jiuyan_board_cache()
        jiuyan_industry_root.reset_jiuyan_industry_root_cache()


def test_auction_trial_quote_supplement_join(client, monkeypatch):
    """昨涨幅=落库独立源 join；现价=实时快照 join；仅补缺位+miss 计数透出。"""
    c, db = client
    _seed_trial_series(db)
    for t in _series_ticks(db, DATE):
        for it in t["it"]:
            it.pop("price", None)   # 实测 pid=8 price 列空 → 派生 price=None
    _series_meta(db, DATE)["prev_pct"] = {
        "600102": {"pct": 5.5}, "600100": {"pct": -1.2}}
    monkeypatch.setattr(R, "read_realtime_prices",
                        lambda codes: ({"600102": {"price": 12.5}}, 1794965169000))
    try:
        doc = c.get("/api/hotlist-jev/auction-trial", params={"date": DATE}).json()
        rows = doc["doc"]["rows"]
        assert rows["600102"]["pre_percent"] == 5.5
        assert rows["600100"]["pre_percent"] == -1.2
        assert rows["600102"]["price"] == 12.5
        assert rows["600101"]["price"] is None
        assert doc["prevPctMissCount"] == 2
        assert doc["priceMissCount"] == 3
        assert doc["priceFetchedAtMs"] == 1794965169000
    finally:
        from backend.services.jev import jiuyan_board, jiuyan_industry_root
        jiuyan_board.reset_jiuyan_board_cache()
        jiuyan_industry_root.reset_jiuyan_industry_root_cache()


def test_auction_trial_quote_supplement_error_trace(client, monkeypatch):
    """补全读失败 → quoteSupplementError 留痕，主读口不阻断。"""
    c, db = client
    _seed_trial_series(db)

    def boom(codes):
        raise RuntimeError("redis boom")
    monkeypatch.setattr(R, "read_realtime_prices", boom)
    try:
        doc = c.get("/api/hotlist-jev/auction-trial", params={"date": DATE}).json()
        assert doc["ok"] and doc["doc"]
        assert "redis boom" in doc["quoteSupplementError"]
    finally:
        from backend.services.jev import jiuyan_board, jiuyan_industry_root
        jiuyan_board.reset_jiuyan_board_cache()
        jiuyan_industry_root.reset_jiuyan_industry_root_cache()


def test_auction_leaders_trial_rows_aligned_not_population(client):
    """auction-leaders 读口：试盘行仅作逐行字段对齐（pct0915/pct0925/lbState），
    不再作行源补行（多源选股 2026-11-30 裁决——人群=注册表，试盘股不自动入榜）。"""
    c, db = client
    from backend.services.jev import jiuyan_board, jiuyan_industry_root
    _seed_trial_day(db)
    try:
        doc = c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()
        rows = {x["code"]: x for x in doc["leaders"]}
        assert "600102" not in rows, "试盘股不自动出行（待打标行源=冻结档∪picks）"
        assert rows["603135"]["labelMissing"] is False
    finally:
        jiuyan_board.reset_jiuyan_board_cache()
        jiuyan_industry_root.reset_jiuyan_industry_root_cache()


def test_auction_leaders_open_check_join(client):
    """盘初确认观测面读侧 join：openCheck 只披露不改写选股结果；
    无观测档股 openCheck 缺席。"""
    c, db = client
    db["hotlist_jev_auction_open_check"].docs[f"{DATE}:600102"] = {
        "_id": f"{DATE}:600102", "docKind": "observation", "date": DATE,
        "code": "600102", "conclusion": "confirmed",
        "conclusionReason": None, "frameN": 3,
        "frames": [{"slot": "09:30:05", "price": 10.5, "open": 10.5}],
        "src": "tencent_open_check"}
    db["hotlist_jev_auction_open_check"].docs[f"{DATE}:meta"] = {
        "_id": f"{DATE}:meta", "docKind": "meta", "date": DATE, "requests_n": 3}
    db["hotlist_jev_auction_leader_selections"].docs[DATE] = {
        "_id": DATE, "frozenAt": f"{DATE}T09:26:00+08:00",
        "selection": {"sources": {"auction_push": 1}, "unionN": 1},
        "rows": [{"code": "600102", "name": "丙", "board": "机器人",
                  "selectionSources": ["auction_push"], "primarySource": "auction_push",
                  "trialStrength": {"pct0925": 9.0, "lastAmount": 1.2e7,
                                    "open0925Src": "mbl_terminal",
                                    "endTime": "09:25:00"}}]}
    try:
        doc = c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()
        assert doc["ok"]
        rows = {x["code"]: x for x in doc["leaders"]}
        r = rows["600102"]
        assert r["openCheck"]["conclusion"] == "confirmed"
        assert r["openCheck"]["frameN"] == 3
        # 披露字段透传（冻结档快照单链）
        assert r["trialStrength"]["lastAmount"] == 1.2e7
        assert "open0925Src" in r["trialStrength"] and "endTime" in r["trialStrength"]
        assert "openCheck" not in rows["603135"]           # 无观测档=缺席不渲染
        assert doc["selection"]["selectionFrozen"] is True
        assert "openCheckError" not in doc["nodeFilter"]
    finally:
        pass


def test_auction_leaders_open_check_read_error_trace(client, monkeypatch):
    """评审 P2-2：open_check 读失败 → nodeFilter.openCheckError 留痕不阻断清单，
    不得静默转成「该日未观测」（read_open_check 不再内吞）。"""
    c, db = client
    _seed_trial_day(db)
    col = db["hotlist_jev_auction_open_check"]

    def boom(*a, **k):
        raise RuntimeError("oc mongo down")

    monkeypatch.setattr(col, "find", boom)
    try:
        doc = c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()
        assert doc["ok"] and doc["leaders"]
        assert "oc mongo down" in doc["nodeFilter"]["openCheckError"]
        assert all("openCheck" not in x for x in doc["leaders"])
    finally:
        from backend.services.jev import jiuyan_board, jiuyan_industry_root
        jiuyan_board.reset_jiuyan_board_cache()
        jiuyan_industry_root.reset_jiuyan_industry_root_cache()


def test_auction_leaders_live_index_read_error_trace(client, monkeypatch):
    """live 归档日期索引读失败 → nodeFilter.liveIndexError 留痕不阻断清单；
    不得静默缩水 trial 补行日期集（推送源退役后索引是 live 日期唯一来源）。"""
    c, db = client
    _seed_trial_day(db)
    col = db["kpl_live_daily"]

    def boom(*a, **k):
        raise RuntimeError("live mongo down")

    monkeypatch.setattr(col, "find", boom)
    try:
        doc = c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()
        assert doc["ok"] and doc["leaders"]
        assert "live mongo down" in doc["nodeFilter"]["liveIndexError"]
    finally:
        from backend.services.jev import jiuyan_board, jiuyan_industry_root
        jiuyan_board.reset_jiuyan_board_cache()
        jiuyan_industry_root.reset_jiuyan_industry_root_cache()


def test_auction_leaders_zero_leader_day(client):
    """零龙头日（评审 P2-3）：空 rows 冻结档也透传 marketRegime——退潮温度计
    恰在退潮日不缺席；selectionFrozen=True（读口 trial 补行是另一链路不影响）。"""
    c, db = client
    db["hotlist_jev_auction_leader_selections"].docs[DATE] = {
        "_id": DATE, "date": DATE, "rows": [],
        "frozenAt": f"{DATE}T09:26:00+08:00",
        "selection": {"unionN": 0,}}
    try:
        doc = c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()
        assert doc["ok"]
        assert doc["selection"]["unionN"] == 0
        assert doc["selection"]["selectionFrozen"] is True
    finally:
        from backend.services.jev import jiuyan_board, jiuyan_industry_root
        jiuyan_board.reset_jiuyan_board_cache()
        jiuyan_industry_root.reset_jiuyan_industry_root_cache()




def test_auction_trial_read_label_groups_membership(client):
    """归属单源沉底（2026-11-21 裁决 B）：读口 rows 透传 labelGroups
    （当日涨停打标分组多归属），board/bridge/hist 语义不变。"""
    from backend.operations.jiuyan_store import COLLECTION_ACTION, action_doc_id
    c, db = client
    _seed_trial_series(db)
    db[COLLECTION_ACTION].docs[action_doc_id(DATE, "final")] = {
        "_id": action_doc_id(DATE, "final"), "tradingDate": DATE,
        "fields": [{"name": "国产算力", "stocks": [{"code": "600100"}]}]}
    doc = c.get("/api/hotlist-jev/auction-trial", params={"date": DATE}).json()
    assert doc["ok"]
    r = doc["doc"]["rows"]["600100"]
    assert r.get("labelGroups") == ["国产算力"]
    assert "labelGroups" not in doc["doc"]["rows"]["600101"]  # 未入组不伪装


def test_row_of_malformed_model_answers_degraded_no_crash():
    """P0 回归（2026-11-25）：写侧原始畸形值原样存 modelAnswers（list/非 dict 值），
    读口 _row_of 不得 AttributeError 整板 500（§3.1 读不得硬门禁）；降级行如实返回。"""
    base = {"tradingDate": "2026-11-25", "code": "300703", "name": "创源股份",
            "board": "AI应用", "status": "degraded", "docKind": "leader",
            "errorCode": "malformed_answers", "realtimePct": None, "auctionPct": None}
    for ma in ([{"type": "choice"}], {"auction_leader_seal_today": "high_ge65"},
               {"auction_leader_seal_today": None}, None):
        d = {**base, "modelAnswers": ma, "answers": {}}
        row = R._row_of(d, None, False, None, None)
        assert row["code"] == "300703" and row["status"] == "degraded"
        assert row["modelChoice"] is None


def test_row_projects_carry_base_and_shape_audit(client):
    """续板基础/形态判答与置信投影；档位×形态方向审计：新档直读落库值，历史档
    （无该字段）读口即时回算，任一证据不足 → None；偏离依据字段历史档照常透传。"""
    c, db = client
    col = db[R.COLLECTION]
    col.docs[f"{DATE}:603135"].update({
        "auctionSealToday": "high_ge65", "auctionProcessShape": "steady_strong",
        "leaderCarryBase": "carry_strong", "sealShapeMismatch": False,
        "answers": {"auction_leader_seal_today": {"choice": "high_ge65", "confidence": 0.7},
                    "auction_process_shape": {"choice": "steady_strong", "confidence": 0.9},
                    "leader_carry_base": {"choice": "carry_strong", "confidence": 0.6}}})
    old = {"_id": f"{DATE}:600999", "tradingDate": DATE, "docKind": "leader",
           "code": "600999", "name": "旧档股", "board": "机器人", "status": "ok",
           "realtimePct": 1.0, "auctionPct": 2.0, "auctionSealToday": "high_ge65",
           "auctionProcessShape": "weak_open", "sealDeviationBasis": "auction_evidence",
           "sealDeviationMismatch": False,
           "answers": {"auction_process_shape": {"choice": "weak_open", "confidence": 0.8}}}
    col.docs[f"{DATE}:600999"] = old
    rows = {x["code"]: x for x in
            c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()["leaders"]}
    new = rows["603135"]
    assert new["auctionProcessShape"] == "steady_strong"
    assert new["auctionProcessShapeConfidence"] == 0.9
    assert new["leaderCarryBase"] == "carry_strong" and new["leaderCarryBaseConfidence"] == 0.6
    assert new["sealShapeMismatch"] is False, "新档审计值直读落库"
    o = rows["600999"]
    assert o["sealShapeMismatch"] is True, "历史档无落库审计值 → 读口按档位×形态回算"
    assert o["sealDeviationBasis"] == "auction_evidence" and o["sealDeviationMismatch"] is False
    assert o["leaderCarryBase"] is None
    # 形态证据不足 → 不可判（None，不伪装一致）
    old["auctionProcessShape"] = "insufficient"
    rows = {x["code"]: x for x in
            c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()["leaders"]}
    assert rows["600999"]["sealShapeMismatch"] is None


def test_get_excluded_rows_and_count(client):
    """MBL 门禁被剔股（2026-12-04 裁决：不打标不进列表）：不出行，仅计数披露
    nodeFilter.excludedRows；逐股明细仍在 selection.trialGate 结构化披露。"""
    c, db = client
    db["hotlist_jev_auction_leader_selections"].docs[DATE] = {
        "_id": DATE, "frozenAt": f"{DATE}T09:26:10+08:00",
        "selection": {"unionN": 1, "trialGate": {
            "state": "ok", "poolN": 1, "seriesFrameN": 2, "frozen": True,
            "reasons": [], "keptN": 1, "excludedN": 1,
            "excluded": [{"code": "600999", "name": "池外股", "board": "机器人",
                          "selectionSources": ["tomorrow_topic"]}]}},
        "rows": [{"code": "600100", "name": "甲", "board": "机器人",
                  "selectionSources": ["auction_push"], "primarySource": "auction_push"}]}
    doc = c.get("/api/hotlist-jev/auction-leaders", params={"date": DATE}).json()
    assert doc["ok"]
    rows = {x["code"]: x for x in doc["leaders"]}
    assert "600999" not in rows, "被剔股不进列表（不打标不进列表，2026-12-04 裁决）"
    assert doc["nodeFilter"]["excludedRows"] == 1, "被剔股计数披露不缺"
    assert rows["600100"].get("status") != "excluded"
    # selection 披露块透出 trialGate（逐股被剔明细审计可见）
    assert doc["selection"]["trialGate"]["excludedN"] == 1


def test_row_of_struct_anchor_passthrough_and_legacy_none():
    """结构锚档字段读口逐个透传：新档直读落库值；历史档（无该字段）→ None，
    不改写历史档。"""
    d = {"tradingDate": DATE, "code": "603135", "name": "中重科技",
         "board": "机器人", "docKind": "leader", "status": "ok",
         "realtimePct": None, "auctionPct": 2.0,
         "structAnchorLevel": 3, "structAnchorRate": 0.28, "structAnchorN": 25,
         "structInPool": True, "structT1Active": 3, "structFadeKnown": True,
         "shapeRule": "low_flat", "structAnchorState": "ok",
         "structFacts": {"anchorState": "ok", "level": 3, "t1Active": 3}}
    row = R._row_of(d, None, False, None, None)
    assert row["structAnchorLevel"] == 3 and row["structAnchorRate"] == 0.28
    assert row["structAnchorN"] == 25 and row["structInPool"] is True
    assert row["structT1Active"] == 3 and row["structFadeKnown"] is True
    assert row["shapeRule"] == "low_flat" and row["structAnchorState"] == "ok"
    assert row["structFacts"]["level"] == 3
    legacy = {"tradingDate": DATE, "code": "600999", "name": "旧档股",
              "board": "机器人", "docKind": "leader", "status": "ok",
              "realtimePct": 1.0, "auctionPct": 2.0}
    lrow = R._row_of(legacy, None, False, None, None)
    for k in ("structAnchorLevel", "structAnchorRate", "structAnchorN",
              "structInPool", "structT1Active", "structFadeKnown", "shapeRule",
              "structAnchorState", "structFacts"):
        assert lrow[k] is None, k


def test_row_of_seal_anchor_audit_passthrough_and_legacy_none():
    """封板五档审计四字段 + 叙事重建留痕读口透传：新档直读落库值；历史档缺 →
    None；vA10 档 sealShapeMismatch 落库 None（键在场）→ 读口直读 None，不得
    按档位×形态即时回算成 True/False。"""
    d = {"tradingDate": DATE, "code": "603135", "name": "中重科技",
         "board": "机器人", "docKind": "leader", "status": "ok",
         "realtimePct": None, "auctionPct": 2.0,
         "auctionSealToday": "mid_15_35", "auctionProcessShape": "low_flat",
         "sealAnchorGap": 1, "sealAnchorProhibition": False,
         "sealMoveSupported": True, "shapeRuleMismatch": False,
         "sealShapeMismatch": None,
         "rebuiltAt": "2026-12-04T18:00:00", "rebuildReason": "narrative_rebuild"}
    row = R._row_of(d, None, False, None, None)
    assert row["sealAnchorGap"] == 1
    assert row["sealAnchorProhibition"] is False
    assert row["sealMoveSupported"] is True
    assert row["shapeRuleMismatch"] is False
    assert row["rebuiltAt"] == "2026-12-04T18:00:00"
    assert row["rebuildReason"] == "narrative_rebuild"
    # 落库 None（键在场）→ 直读 None，不即时回算（判 high 档×稳强形态也不回算）
    assert row["sealShapeMismatch"] is None
    # vA10 档判答+形态在场但无落库审计键 → sealAnchor 族 None（不伪装不可判为假）
    d2 = {**d, "sealAnchorGap": None, "sealAnchorProhibition": None,
          "sealMoveSupported": None, "shapeRuleMismatch": None,
          "rebuiltAt": None, "rebuildReason": None}
    row2 = R._row_of(d2, None, False, None, None)
    for k in ("sealAnchorGap", "sealAnchorProhibition", "sealMoveSupported",
              "shapeRuleMismatch", "rebuiltAt", "rebuildReason"):
        assert row2[k] is None, k
    legacy = {"tradingDate": DATE, "code": "600999", "name": "旧档股",
              "board": "机器人", "docKind": "leader", "status": "ok",
              "realtimePct": 1.0, "auctionPct": 2.0}
    lrow = R._row_of(legacy, None, False, None, None)
    for k in ("sealAnchorGap", "sealAnchorProhibition", "sealMoveSupported",
              "shapeRuleMismatch", "rebuiltAt", "rebuildReason"):
        assert lrow[k] is None, k
