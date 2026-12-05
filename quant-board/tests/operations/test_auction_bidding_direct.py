# -*- coding: utf-8 -*-
"""竞价列表真源头直采器（MorningBiddingList @ kaipanla.com）测试——纯假库/假 POST。

合同锁定（2026-11-16 雷电模拟器 mitmproxy 实抓 + st=100 重放验证）：
1. POST form a=MorningBiddingList&c=HomeDingPan&Type=4&PidType=0&Order=1&st=N&Index=M；
2. 17 列统一数组位 → 具名字段映射，未破译列保 colN 原名不猜，raw 全行保留；
3. 翻页 Index 按页长偏移，rows < st 即末页，≤MAX_PAGES；
4. 持久化 _id=日期、rows 键=code6、source=kpl_direct_morning_bidding。
"""
from __future__ import annotations

import pytest

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import auction_bidding_direct as M


def _assert_bson_keys(obj: object) -> None:
    """BSON 键位对齐守卫：任意层级 dict 键必须为串（pymongo 同拒绝非串键）。"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            assert isinstance(k, str), f"BSON 非串键: {k!r}"
            _assert_bson_keys(v)
    elif isinstance(obj, (list, tuple)):
        for v in obj:
            _assert_bson_keys(v)


class FakeMblDb:
    def __init__(self):
        self.docs: dict[str, dict] = {}

    def __getitem__(self, name):
        return self

    def replace_one(self, q, doc, upsert=False):
        _assert_bson_keys(doc)
        self.docs[q["_id"]] = doc

    def find_one(self, q, projection=None):
        return self.docs.get(q["_id"])


def _row(code: str, extra: float = 1.0) -> list:
    return [code, "测试股", 10.0 + extra, 5.0, 1000000.0 * extra, 10, 500000.0, 0.5,
            2000000.0, 800000.0, 2000000.0, "测试板块", 1e9, -50000.0, 900000.0,
            -40000.0, "首板"]


def test_parse_mbl_rows_named_and_raw():
    rows = M.parse_mbl_rows([_row("000831")])
    r = rows["000831"]
    assert r["name"] == "测试股" and r["zt_buy_amount"] == 1000000.0
    assert r["plate"] == "测试板块" and r["state"] == "首板"
    assert r["col9"] == 800000.0, "未破译列保原名不猜"
    assert r["raw"][0] == "000831", "raw 全行保留"
    assert len(r["raw"]) == 17
    # 缺列如实缺（短行）
    rows2 = M.parse_mbl_rows([["600715", "短行"]])
    assert rows2["600715"]["name"] == "短行" and rows2["600715"]["plate"] is None


def test_parse_mbl_rows_skips_bad():
    rows = M.parse_mbl_rows([None, [], ["", "空码"], _row("000831")])
    assert set(rows.keys()) == {"000831"}


def test_fetch_pagination_until_short_page(monkeypatch):
    calls = []

    def fake_post(url, params):
        calls.append(params["Index"])
        idx = params["Index"]
        n = 100 if idx == 0 else 14   # 第二页 14 行 < st=100 → 末页
        return {"errcode": "0", "info": [_row(f"60{i:04d}") for i in range(idx, idx + n)],
                "day": "2026-11-17", "time": 1, "status": 1}

    monkeypatch.setattr(M, "_post", fake_post)
    res = M.fetch_morning_bidding_list()
    n_tabs = len(M.MBL_TABS)
    assert res["state"] == "ok" and res["n_rows"] == 114, "跨页签同码去重"
    assert res["pages"] == 2 * n_tabs
    assert calls == [0, 100] * n_tabs, "每页签内 Index 按页长偏移"
    assert res["day"] == "2026-11-17"


def test_fetch_multi_tab_union_keeps_dropped_leader(monkeypatch):
    """炸板/撤单龙头掉出涨停委买页签后仍留撮合成交页签 → 并集不得漏。"""
    def fake_post(url, params):
        pid = params["PidType"]
        if pid == 0:      # 涨停委买：龙头已掉出
            return {"errcode": "0", "info": [_row("603030")]}
        if pid == 1:      # 撮合成交>2000w：龙头仍在
            return {"errcode": "0", "info": [_row("600814")]}
        return {"errcode": "0", "info": []}
    monkeypatch.setattr(M, "_post", fake_post)
    res = M.fetch_morning_bidding_list()
    assert res["state"] == "ok"
    assert set(res["rows"]) == {"603030", "600814"}, "掉出涨停委买的龙头由撮合成交页签保留"
    assert res["tabs"]["600814"] == [1] and res["tabs"]["603030"] == [0]
    assert res["tabCounts"]["0"] == 1 and res["tabCounts"]["1"] == 1


def test_mbl_frame_persists_tab_membership(monkeypatch):
    """落帧携带页签成员资格/计数（前端勾选过滤供数）。"""
    import datetime as dt
    db = _fake_series_db()
    monkeypatch.setattr(M, "fetch_morning_bidding_list", lambda **k: {
        "state": "ok", "n_rows": 1, "day": "2026-11-25",
        "rows": {"600814": {"code": "600814", "raw": [1]}},
        "tabs": {"600814": [1]}, "tabCounts": {"0": 0, "1": 1}})
    out = M.collect_mbl_frame_series(db, "2026-11-25", dt.datetime(2026, 11, 25, 9, 26, 0))
    assert out["state"] == "ok"
    fr = db.docs["2026-11-25"]["frames"][0]
    assert fr["tabs"] == {"600814": [1]} and fr["tabCounts"]["1"] == 1


def test_fetch_union_partial_flag_on_tab_failure(monkeypatch):
    """任一页签失败 + 其余 ok → partial=true（不冒充全量）。"""
    def fake_post(url, params):
        if params["PidType"] == 3:
            raise RuntimeError("tab3 boom")
        return {"errcode": "0", "info": [_row("600001")]}
    monkeypatch.setattr(M, "_post", fake_post)
    res = M.fetch_morning_bidding_list()
    assert res["state"] == "ok" and res["partial"] is True


def test_fetch_partial_tab_failure_fail_visible(monkeypatch):
    """单页签失败不阻断其余页签（结构化留痕），错误进 attempts 留痕。"""
    def fake_post(url, params):
        if params["PidType"] == 1:
            raise RuntimeError("tab1 boom")
        return {"errcode": "0", "info": [_row("603030")]}
    monkeypatch.setattr(M, "_post", fake_post)
    res = M.fetch_morning_bidding_list()
    assert res["state"] == "ok" and "603030" in res["rows"]
    assert any(a.get("tab") == 1 and a["state"].startswith("http_error")
               for a in res["attempts"])


def test_collect_partial_tab_failure_marks_partial(monkeypatch):
    """页签粒度部分失败：整体 ok 仍打 partial=true（自愈槽可重采补齐）。"""
    db = FakeMblDb()

    def fake_post(url, params):
        if params["PidType"] == 1:
            raise RuntimeError("tab1 boom")
        return {"errcode": "0", "info": [_row("603030")]}

    monkeypatch.setattr(M, "_post", fake_post)
    out = M.collect_auction_bidding_direct(db, "2026-11-17")
    assert out["state"] == "ok" and out["persistState"]["partial"] is True
    doc = db.docs["2026-11-17"]
    assert doc["partial"] is True and doc["n_rows"] >= 1


def test_fetch_http_error_structured(monkeypatch):
    def fake_post(url, params):
        raise RuntimeError("boom")

    monkeypatch.setattr(M, "_post", fake_post)
    res = M.fetch_morning_bidding_list()
    assert res["state"] == "http_error:RuntimeError" and res["rows"] == {}


def test_persist_and_load_roundtrip():
    db = FakeMblDb()
    res = {"state": "ok", "rows": M.parse_mbl_rows([_row("000831")]),
           "n_rows": 1, "pages": 1, "day": "2026-11-17", "time": 1, "status": 1,
           "attempts": [{"index": 0, "state": "ok"}]}
    p = M.persist_morning_bidding_raw(db, "2026-11-17", res)
    assert p["ok"] is True and p["n_rows"] == 1
    rows = M.load_morning_bidding_raw(db, "2026-11-17")
    assert rows["000831"]["bidding_pct"] == 10
    assert M.load_morning_bidding_raw(db, "2099-01-01") is None


def test_bidding_series_line_rendering():
    from backend.analysis.hotlist.auction_leader_ammo import bidding_series_line
    facts = {"first": {"ts": 1765275305, "bidding_pct": 2.1},
             "max": {"ts": 1765275760, "zt_buy_amount": 3.0e8},
             "last": {"ts": 1765275910, "bidding_pct": 4.2}}
    line = bidding_series_line(facts)
    assert line and line.startswith("竞价过程事实：")
    assert "首帧涨幅 2.10%" in line and "委买额峰值 3.00亿" in line
    assert line.index("首帧涨幅") < line.index("委买额峰值")   # 维度分组：涨幅组在前
    assert "观测值口径" not in line and "socket" not in line, "§1.2-8 开发注释禁进行文"
    assert bidding_series_line(None) is None
    assert bidding_series_line({"first": {"ts": 1, "bidding_pct": None}}) is None


def _fake_series_db():
    class FakeSeriesDb:
        def __init__(self):
            self.docs = {}
        def __getitem__(self, name):
            return self
        def find_one(self, q):
            import copy
            doc = self.docs.get(q["_id"])
            return copy.deepcopy(doc) if doc else None  # pymongo 快照语义（非活引用）
        def update_one(self, q, upd, upsert=False):
            doc = self.docs.setdefault(q["_id"], {"_id": q["_id"], "frames": []})
            for fr in upd["$push"]["frames"]["$each"]:
                _assert_bson_keys(fr)
                doc["frames"].append(fr)
            doc["frames"] = doc["frames"][-15:]
            doc["updatedAt"] = upd["$set"]["updatedAt"]
    return FakeSeriesDb()


def test_mbl_frame_window_gate(monkeypatch):
    import datetime as dt
    from backend.operations import auction_bidding_direct as M
    db = _fake_series_db()
    # 窗外（10:00）静默跳过，零外呼
    called = []
    monkeypatch.setattr(M, "fetch_morning_bidding_list", lambda **k: called.append(1))
    out = M.collect_mbl_frame_series(db, "2026-11-17", dt.datetime(2026, 11, 17, 10, 0, 0))
    assert out["state"] == "skipped_out_of_window" and not called
    # 预算耗尽
    db.docs["2026-11-17"] = {"_id": "2026-11-17", "frames": [{"n": i} for i in range(15)]}
    out = M.collect_mbl_frame_series(db, "2026-11-17", dt.datetime(2026, 11, 17, 9, 20, 0))
    assert out["state"] == "skipped_budget_exhausted"


def test_mbl_frame_append(monkeypatch):
    import datetime as dt
    from backend.operations import auction_bidding_direct as M
    db = _fake_series_db()
    monkeypatch.setattr(M, "fetch_morning_bidding_list", lambda **k: {
        "state": "ok", "n_rows": 2, "day": "2026-11-17",
        "rows": {"000831": {"code": "000831", "raw": [1, 2, 3]},
                 "002242": {"code": "002242", "raw": [4, 5, 6]}}})
    out = M.collect_mbl_frame_series(db, "2026-11-17", dt.datetime(2026, 11, 17, 9, 21, 0))
    assert out["state"] == "ok" and out["frameN"] == 1 and out["n_rows"] == 2
    doc = db.docs["2026-11-17"]
    assert len(doc["frames"]) == 1 and doc["frames"][0]["rows"][0] == [1, 2, 3]
    # 第二帧追加 + $slice 保持
    out = M.collect_mbl_frame_series(db, "2026-11-17", dt.datetime(2026, 11, 17, 9, 22, 0))
    assert out["frameN"] == 2 and len(db.docs["2026-11-17"]["frames"]) == 2


def test_fetch_errcode_nonzero_structured(monkeypatch):
    """红线 1：上游业务错误（errcode≠0）不得记为 ok/0 行空档。"""
    monkeypatch.setattr(M, "_post", lambda u, p: {"errcode": "1002", "msg": "token 失效"})
    res = M.fetch_morning_bidding_list()
    assert res["state"] == "kpl_errcode:1002" and res["rows"] == {}
    assert res["attempts"][0]["state"] == "kpl_errcode:1002"
    assert "token 失效" in res["message"]


def test_fetch_info_not_list_structured(monkeypatch):
    monkeypatch.setattr(M, "_post", lambda u, p: {"errcode": "0", "info": {"bad": 1}})
    res = M.fetch_morning_bidding_list()
    assert res["state"] == "parse_error:info_not_list" and res["rows"] == {}
    assert res["attempts"][0]["got"] == "dict"


def test_fetch_truncated_flag_on_page_exhaustion(monkeypatch):
    """MAX_PAGES 耗尽且末页满页 → truncated=True（审计可见，不冒充全量）。"""
    monkeypatch.setattr(M, "_post", lambda u, p: {
        "errcode": "0", "info": [_row(f"60{i:04d}") for i in range(100)]})
    res = M.fetch_morning_bidding_list()
    assert res["state"] == "ok" and res["pages"] == M.MAX_PAGES * len(M.MBL_TABS)
    assert res["truncated"] is True
    # 正常末页 → truncated=False
    monkeypatch.setattr(M, "_post", lambda u, p: {
        "errcode": "0", "info": [_row("600001")]})
    assert M.fetch_morning_bidding_list()["truncated"] is False


def test_collect_partial_rows_persisted_with_marker(monkeypatch):
    """红线 1：翻页中途失败但已取回 rows → 落库 + partial=true（不丢部分成功数据）。"""
    db = FakeMblDb()
    calls = []

    def fake_post(url, params):
        calls.append(params["Index"])
        if params["Index"] == 0:
            # 满页 100 行 → 翻页继续；第二页抛错，首页 100 行 partial 保留
            return {"errcode": "0", "info": [_row(f"60{i:04d}") for i in range(100)]}
        raise RuntimeError("page2 boom")

    monkeypatch.setattr(M, "_post", fake_post)
    out = M.collect_auction_bidding_direct(db, "2026-11-17")
    assert out["state"] == "http_error:RuntimeError"
    assert out["persistState"]["partial"] is True
    doc = db.docs["2026-11-17"]
    assert doc["partial"] is True and doc["state"] == "http_error:RuntimeError"
    assert doc["n_rows"] == 100 and doc["pages"] == 2 * len(M.MBL_TABS)
    assert doc["rows"]["600000"]["code"] == "600000", "首页部分数据保留在 partial 档"


def test_collect_error_zero_rows_no_overwrite(monkeypatch):
    """红线 1：非 ok 且 0 行 → 不写库、不覆盖同日既有好档。"""
    db = FakeMblDb()
    db.docs["2026-11-17"] = {"_id": "2026-11-17", "n_rows": 114, "rows": {"000831": {}}}
    monkeypatch.setattr(M, "_post", lambda u, p: {"errcode": "1002", "msg": "x"})
    out = M.collect_auction_bidding_direct(db, "2026-11-17")
    assert "persistState" not in out
    assert db.docs["2026-11-17"]["n_rows"] == 114, "好档未被 0 行覆盖"


def test_collect_ok_empty_market_still_persisted(monkeypatch):
    """ok 且 0 行（当日无竞价股）也是事实，照写空档。"""
    db = FakeMblDb()
    monkeypatch.setattr(M, "_post", lambda u, p: {"errcode": "0", "info": []})
    out = M.collect_auction_bidding_direct(db, "2026-11-17")
    assert out["state"] == "ok" and out["persistState"]["n_rows"] == 0
    assert db.docs["2026-11-17"]["partial"] is False


def test_persist_fields_attempts_native_and_fetched_at_ts():
    """评审 P2：attempts 原生数组可聚合；fetchedAt 是真时间戳（CST 带时区）。"""
    db = FakeMblDb()
    res = {"state": "ok", "rows": {}, "n_rows": 0, "pages": 1,
           "attempts": [{"index": 0, "state": "ok", "n_rows": 0}]}
    M.persist_morning_bidding_raw(db, "2026-11-17", res)
    doc = db.docs["2026-11-17"]
    assert isinstance(doc["attempts"], list) and doc["attempts"][0]["index"] == 0
    assert doc["fetchedAt"].endswith("+08:00") and doc["updatedAt"].endswith("+08:00")


def test_fetch_matched_mbl_params_and_info_key(monkeypatch):
    """2026-11-20 App 源码定案：终值直采=MorningBiddingList（PidType=0 Type=4
    Order=1，MorningBiddingModel 默认 g/h/i），行键 info（MBL 同族合同）。
    原 DaBanList&Type=7&PidType=8 幻影参数退役（水印占位行实证）。"""
    seen = {}

    def fake_post(url, params):
        if params["PidType"] == 0:
            seen.update(params)
            return {"errcode": "0", "info": [_row("603324")], "day": "2026-11-19"}
        return {"errcode": "0", "info": []}

    monkeypatch.setattr(M, "_post", fake_post)
    res = M.fetch_auction_matched_list()
    assert res["state"] == "ok" and res["n_rows"] == 1
    assert seen["a"] == "MorningBiddingList" and seen["c"] == "HomeDingPan"
    assert seen["Type"] == 4 and seen["PidType"] == 0 and seen["Order"] == 1


def test_matched_terminal_contract_and_roundtrip():
    """跨会话合同 rows[code]={pct,price,amount,turnover,end_time}；end_time 无列=None。"""
    db = FakeMblDb()
    res = {"state": "ok", "rows": M.parse_mbl_rows([_row("603324")]),
           "n_rows": 1, "pages": 1, "day": "2026-11-19",
           "attempts": [{"index": 0, "state": "ok"}]}
    p = M.persist_auction_matched(db, "2026-11-19", res)
    assert p["ok"] and p["n_rows"] == 1
    rows = M.load_auction_matched(db, "2026-11-19")
    r = rows["603324"]
    assert r["pct"] == 10 and r["price"] == 11.0
    assert r["amount"] == 2000000.0 and r["turnover"] == 0.5
    assert r["end_time"] is None   # 17 列无时点列，fail-visible
    assert M.load_auction_matched(db, "2099-01-01") is None


def test_matched_terminal_placeholder_col10_rescue():
    """col7/col8 双 0=App 撮合后同屏掉池占位（掉池 0 是缺位非事实）→ 额=col10
    撮合收敛兜底（撮合帧 col10=col8，603030/002685 锚）、换手=col10÷col12×100
    派生；col8>0 公布行原值不动；col10 缺/0 保持原值（留池真 0 保留）。"""
    rows = M.parse_mbl_rows([
        ["603236", "移远通信", 91.19, 6.47, 1.0e8, 6.47, 3704129, 0, 0, 0,
         106555515.0, "机器人", 29111282967.0, 0, 0, 0, "首板"],
        ["600000", "真零股", 10.0, 1.0, 1e6, 1.0, 0, 0, 0, 0, 0, "银行", 1e9,
         0, 0, 0, "首板"],
        ["601138", "公布股", 20.0, 2.0, 1e6, 2.0, 5e6, 1.2, 3.0e7, 0, 3.0e7,
         "电子", 2e9, 0, 0, 0, "首板"],
    ])
    out = M._matched_terminal_rows(rows)
    assert out["603236"]["amount"] == 106555515.0
    assert out["603236"]["turnover"] == round(106555515.0 / 29111282967.0 * 100, 4)
    assert out["603236"]["pct"] == 6.47 and out["603236"]["price"] == 91.19
    assert out["600000"]["amount"] == 0 and out["600000"]["turnover"] == 0
    assert out["601138"]["amount"] == 3.0e7 and out["601138"]["turnover"] == 1.2


def test_persist_preserves_open_price_across_post930_snapshot():
    """≥09:30 快照 col2=实时价（priceValid=False）：既有 <09:30 快照开盘价逐股
    保留不被覆盖，多次 ≥09:30 写档连击不清盘价；pct/amount/turnover 照新快照
    刷新；<09:30 快照整档走新 col2。"""
    db = FakeMblDb()
    morning = {"state": "ok", "rows": M.parse_mbl_rows([_row("603324")]),
               "n_rows": 1, "day": "2026-11-19", "priceValid": True,
               "attempts": []}
    M.persist_auction_matched(db, "2026-11-19", morning)
    assert M.load_auction_matched(db, "2026-11-19")["603324"]["price"] == 11.0
    late = {"state": "ok", "rows": M.parse_mbl_rows([_row("603324")]),
            "n_rows": 1, "day": "2026-11-19", "priceValid": False,
            "attempts": []}
    M.persist_auction_matched(db, "2026-11-19", late)
    r = M.load_auction_matched(db, "2026-11-19")["603324"]
    assert r["price"] == 11.0
    assert db.docs["2026-11-19"]["priceValid"] is False
    # 第二次 ≥09:30 写档（True→False→False 连击）：开盘价仍保留，额/换手照刷新
    late2_rows = M.parse_mbl_rows([
        ["603324", "测试股", 12.0, 5.0, 2e6, 10, 500000.0, 0.9, 3000000.0,
         800000.0, 3000000.0, "测试板块", 1e9, 0, 0, 0, "首板"]])
    late2 = {"state": "ok", "rows": late2_rows,
             "n_rows": 1, "day": "2026-11-19", "priceValid": False,
             "attempts": []}
    M.persist_auction_matched(db, "2026-11-19", late2)
    r2 = M.load_auction_matched(db, "2026-11-19")["603324"]
    assert r2["price"] == 11.0
    assert r2["amount"] == 3000000.0 and r2["turnover"] == 0.9
    # 新快照 <09:30：整档走新 col2 开盘价
    fresh = {"state": "ok", "rows": M.parse_mbl_rows([_row("603324", extra=3.0)]),
             "n_rows": 1, "day": "2026-11-19", "priceValid": True,
             "attempts": []}
    M.persist_auction_matched(db, "2026-11-19", fresh)
    assert M.load_auction_matched(db, "2026-11-19")["603324"]["price"] == 13.0


class _EmptyRaw:
    """raw 集合空视图（投影读 kpl_morning_bidding_raw 不得命中 matched 档）。"""

    def find_one(self, q, projection=None):
        return None


class FakeMatchedDb(FakeMblDb):
    """带 count_documents/find_one 的假库（run_auction_matched_once 缺档/partial 判定用）。"""

    def __getitem__(self, name):
        if name == M.COLLECTION_MBL_RAW:
            return _EmptyRaw()
        return self

    def count_documents(self, q):
        return 1 if q.get("_id") in self.docs else 0

    def find_one(self, q, projection=None):
        d = self.docs.get((q or {}).get("_id"))
        return dict(d) if d else None


def test_collect_matched_day_mismatch_no_write(monkeypatch):
    """review B1：MBL 实时端点无日期参数（仅返回最近交易日），请求日≠返回日
    一律不落库，防当日数据错标成历史日污染终值权威档（fail-visible）。"""
    monkeypatch.setattr(M, "_post", lambda url, params: {
        "errcode": "0", "info": [_row("603324")], "day": "2026-11-19"})
    db = FakeMatchedDb()
    out = M.collect_auction_matched_direct(db, "2026-11-18")
    assert out["state"] == "day_mismatch" and out["fetchedDay"] == "2026-11-19"
    assert out["requested"] == "2026-11-18" and "persistState" not in out
    assert db.docs == {}, "错档不写库"


def test_collect_matched_day_missing_no_write(monkeypatch):
    """响应缺 day 元数据无法核对归属日 → 不落库（fail-visible）。"""
    monkeypatch.setattr(M, "_post", lambda url, params: {
        "errcode": "0", "info": [_row("603324")]})
    db = FakeMatchedDb()
    out = M.collect_auction_matched_direct(db, "2026-11-19")
    assert out["state"] == "day_missing" and db.docs == {}


def _patch_run(monkeypatch, db, dates):
    """run_auction_matched_once 测试脚手架：假库 + 假交易日历 + 假 _post（记录外呼）。"""
    from backend.operations import schedule as S
    from backend.operations import theme_leader_baseline as TB
    calls: list[dict] = []

    def fake_post(url, params):
        calls.append(params)
        return {"errcode": "0", "info": [_row("603324")], "day": "2026-11-19"}

    monkeypatch.setattr(M, "_post", fake_post)
    monkeypatch.setattr(S.repository_factory, "get_runtime_mongodb_database",
                        lambda: db)
    monkeypatch.setattr(TB, "trading_dates", lambda db_, start, end: list(dates))
    return calls


def test_run_matched_once_single_call_and_persist(monkeypatch):
    """多个缺档日也只直采 1 次（页签并集请求，目标=最近缺档日），当日命中即落库。"""
    db = FakeMatchedDb()
    db.docs["2026-11-18"] = {"_id": "2026-11-18", "rows": {}}   # 昨日已有档
    calls = _patch_run(monkeypatch, db, ["2026-11-17", "2026-11-18", "2026-11-19"])
    from backend.operations import schedule as S
    out = S.run_auction_matched_once(today="2026-11-19")
    assert len(calls) == len(M.MBL_TABS), "1 次直采/日（多页签）：缺档多个也只直采 1 次"
    assert out["ok"] is True and out["matchedDays"][0]["state"] == "ok"
    assert "2026-11-19" in db.docs and db.docs["2026-11-19"]["day"] == "2026-11-19"
    assert "2026-11-17" not in db.docs, "更早缺档日不写错档（端点补不了，走 TDX 应急）"


def test_run_matched_once_stale_missing_no_pollution(monkeypatch):
    """最新交易日已有档、更早日缺档 → 1 次外呼 day_mismatch 零写入（B1 污染防护）。"""
    db = FakeMatchedDb()
    db.docs["2026-11-19"] = {"_id": "2026-11-19", "rows": {}}
    calls = _patch_run(monkeypatch, db, ["2026-11-18", "2026-11-19"])
    from backend.operations import schedule as S
    out = S.run_auction_matched_once(today="2026-11-19")
    assert len(calls) == len(M.MBL_TABS)
    assert out["ok"] is True and out["matchedDays"][0]["state"] == "day_mismatch"
    assert set(db.docs) == {"2026-11-19"}, "不把 11-19 数据错标成 11-18"


def test_run_matched_once_no_missing_zero_call(monkeypatch):
    """近 5 交易日档齐全 → 零外呼（no_missing 短路）。"""
    db = FakeMatchedDb()
    for d in ("2026-11-17", "2026-11-18", "2026-11-19"):
        db.docs[d] = {"_id": d, "rows": {}}
    calls = _patch_run(monkeypatch, db, ["2026-11-17", "2026-11-18", "2026-11-19"])
    from backend.operations import schedule as S
    out = S.run_auction_matched_once(today="2026-11-19")
    assert calls == [] and out["ok"] is True and out["state"] == "no_missing"


def test_run_matched_once_partial_no_refetch_and_flag_retired(monkeypatch):
    """partial/truncated 档早盘槽不重采（零外呼）；16:10 自愈槽已拆除（2026-11-30
    裁决：收盘后不再自动跑竞价链，缺档日=缺席披露），refresh_partial 参数退役防复活。"""
    import inspect

    from backend.operations import schedule as S
    db = FakeMatchedDb()
    db.docs["2026-11-19"] = {"_id": "2026-11-19", "rows": {}, "partial": True}
    calls = _patch_run(monkeypatch, db, ["2026-11-19"])
    out = S.run_auction_matched_once(today="2026-11-19")
    assert calls == [] and out["state"] == "no_missing", "partial 档不重采"
    assert "refresh_partial" not in inspect.signature(S.run_auction_matched_once).parameters


def test_run_matched_once_today_not_in_calendar_still_targeted(monkeypatch):
    """2026-11-20 早盘槽首采实证：交易日历滞后止于昨日 → 当日直入候选，
    目标=今日（非更早日 day_mismatch 空转）；day 守卫仍防非交易日错档。"""
    from backend.operations import schedule as S
    from backend.operations import theme_leader_baseline as TB
    db = FakeMatchedDb()
    db.docs["2026-11-19"] = {"_id": "2026-11-19", "rows": {}}
    calls = _patch_run(monkeypatch, db, ["2026-11-17", "2026-11-18", "2026-11-19"])
    monkeypatch.setattr(M, "_post", lambda url, params: (
        calls.append(params),
        {"errcode": "0", "info": [_row("603324")], "day": "2026-11-20"})[1])
    out = S.run_auction_matched_once(today="2026-11-20")
    assert len(calls) == len(M.MBL_TABS)
    assert out["matchedDays"][0]["date"] == "2026-11-20"
    assert out["matchedDays"][0]["state"] == "ok"
    assert "2026-11-20" in db.docs, "当日缺档直采落库"


def test_collect_matched_watermark_rows_rejected(monkeypatch):
    """2026-11-20 探针实证留存防御：错误端点/参数形态返回水印占位行（37 列全
    kaipanla.com，parse 键="la.com"）→ parse_error:no_valid_code_rows 零写入
    （不写垃圾进终值权威档，fail-visible 样本留痕）。"""
    monkeypatch.setattr(M, "_post", lambda url, params: {
        "errcode": "0", "info": [["kaipanla.com"] * 37], "day": "2026-11-19"})
    db = FakeMatchedDb()
    out = M.collect_auction_matched_direct(db, "2026-11-19")
    assert out["state"] == "parse_error:no_valid_code_rows"
    assert db.docs == {}, "水印档不写库"
    assert out["attempts"][-1]["n_raw"] == 1
    assert "kaipanla.com" in out["attempts"][-1]["sample"]


class FakeRawDb(FakeMatchedDb):
    """matched + raw 双集合假库（投影族测试；raw 按 _id 匹配，防错档投影）。"""

    def __init__(self, raw_doc=None):
        super().__init__()
        self.raw_doc = raw_doc

    def __getitem__(self, name):
        if name == M.COLLECTION_MBL_RAW:
            outer = self

            class _Raw:
                def find_one(self, q, projection=None):
                    rd = outer.raw_doc
                    if rd and rd.get("_id") == (q or {}).get("_id"):
                        return dict(rd)
                    return None

            return _Raw()
        return self


def _raw_doc(date, fetched_at, rows=None):
    return {"_id": date, "date": date, "state": "ok", "day": date,
            "fetchedAt": fetched_at,
            "rows": rows if rows is not None else M.parse_mbl_rows([_row("603324")])}


def test_collect_matched_projection_zero_call(monkeypatch):
    """2026-11-20 App 源码定案：raw 冻结快照（09:26:20≥09:25）→ 零外呼投影终值档；
    pct=col5 撮合终值、price 在场（快照<09:30）、mode=mbl_raw_projection。"""
    def boom(url, params):
        raise AssertionError("投影路径不得外呼")

    monkeypatch.setattr(M, "_post", boom)
    db = FakeRawDb(_raw_doc("2026-11-20", "2026-11-20T09:26:20+08:00"))
    out = M.collect_auction_matched_direct(db, "2026-11-20")
    assert out["state"] == "ok" and out["mode"] == "mbl_raw_projection"
    doc = db.docs["2026-11-20"]
    assert doc["source"] == "kpl_mbl_postmatch_terminal"
    assert doc["priceValid"] is True and doc["snapshotAt"] == "2026-11-20T09:26:20+08:00"
    r = doc["rows"]["603324"]
    assert r["pct"] == 10 and r["price"] == 11.0 and r["amount"] == 2000000.0


def test_collect_matched_projection_pre_match_falls_through(monkeypatch):
    """raw 快照撮合前（09:24）≠终值 → 投影拒绝，直采兜底（fail-visible 不伪装）。"""
    calls = []
    monkeypatch.setattr(M, "_post", lambda url, params: (
        calls.append(params),
        {"errcode": "0", "info": [_row("603324")], "day": "2026-11-20"})[1])
    db = FakeRawDb(_raw_doc("2026-11-20", "2026-11-20T09:24:50+08:00"))
    out = M.collect_auction_matched_direct(db, "2026-11-20")
    assert len(calls) == len(M.MBL_TABS) and out["mode"] == "direct_fetch"
    assert db.docs["2026-11-20"]["mode"] == "direct_fetch"


def test_collect_matched_projection_post0930_price_absent(monkeypatch):
    """raw 快照≥09:30：col2 已变实时价 → price 缺席披露（None），pct/amount 仍终值。"""
    monkeypatch.setattr(M, "_post", lambda u, p: (_ for _ in ()).throw(
        AssertionError("投影路径不得外呼")))
    db = FakeRawDb(_raw_doc("2026-11-20", "2026-11-20T09:31:05+08:00"))
    out = M.collect_auction_matched_direct(db, "2026-11-20")
    assert out["state"] == "ok"
    doc = db.docs["2026-11-20"]
    assert doc["priceValid"] is False
    r = doc["rows"]["603324"]
    assert r["pct"] == 10 and r["price"] is None and r["amount"] == 2000000.0


def test_collect_matched_projection_day_mismatch_falls_through(monkeypatch):
    """raw 档 day 元数据≠请求日 → 不投影（防错档），直采兜底 day 守卫仍生效。"""
    calls = []
    monkeypatch.setattr(M, "_post", lambda url, params: (
        calls.append(params),
        {"errcode": "0", "info": [_row("603324")], "day": "2026-11-20"})[1])
    raw = _raw_doc("2026-11-19", "2026-11-19T09:26:20+08:00")
    db = FakeRawDb(raw)
    out = M.collect_auction_matched_direct(db, "2026-11-20")
    assert len(calls) == len(M.MBL_TABS) and out["state"] == "ok"
    assert db.docs["2026-11-20"]["mode"] == "direct_fetch"


# ── 闸门帧投影（2026-11-20 任务 A/C：09:25:40 硬闸门前提，零外呼常态）──

class FakeFrameDb(FakeRawDb):
    """matched + raw + mbl_series 三集合假库。"""

    def __init__(self, frames=None, raw_doc=None):
        super().__init__(raw_doc)
        self.frames = frames

    def __getitem__(self, name):
        if name == M.COLLECTION_MBL_SERIES:
            outer = self

            class _S:
                def find_one(self, q, projection=None):
                    return {"_id": (q or {}).get("_id"), "frames": outer.frames or []}

            return _S()
        return super().__getitem__(name)


def _frame(ts, rows=None, day="2026-11-20"):
    return {"ts": ts, "day": day, "n_rows": 1,
            "rows": rows if rows is not None else [_row("603324")]}


def test_project_matched_from_postmatch_frame():
    """撮合后帧（09:25:34）→ 终值合同；撮合前帧（09:24:29）跳过；price<09:30 在场。"""
    db = FakeFrameDb(frames=[_frame("2026-11-20T09:24:29+08:00"),
                             _frame("2026-11-20T09:25:34+08:00")])
    res = M.project_matched_from_mbl_frame(db, "2026-11-20")
    assert res["mode"] == "mbl_series_gate_projection"
    assert res["snapshotAt"] == "2026-11-20T09:25:34+08:00"
    assert res["priceValid"] is True
    r = M._matched_terminal_rows(res["rows"])["603324"]
    assert r["pct"] == 10 and r["price"] == 11.0 and r["amount"] == 2000000.0


def test_project_matched_frame_pre_match_only_none():
    db = FakeFrameDb(frames=[_frame("2026-11-20T09:24:29+08:00")])
    assert M.project_matched_from_mbl_frame(db, "2026-11-20") is None


def test_project_matched_frame_day_mismatch_none():
    db = FakeFrameDb(frames=[_frame("2026-11-20T09:25:34+08:00", day="2026-11-19")])
    assert M.project_matched_from_mbl_frame(db, "2026-11-20") is None


def test_collect_matched_gate_frame_zero_call(monkeypatch):
    """闸门槽常态=帧投影零外呼（实测 09:25:34 帧终值 89/89 吻合冻结档）。"""
    def boom(u, p):
        raise AssertionError("闸门帧投影不得外呼")
    monkeypatch.setattr(M, "_post", boom)
    db = FakeFrameDb(frames=[_frame("2026-11-20T09:25:34+08:00")])
    out = M.collect_auction_matched_gate(db, "2026-11-20")
    assert out["state"] == "ok" and out["mode"] == "mbl_series_gate_projection"
    assert db.docs["2026-11-20"]["mode"] == "mbl_series_gate_projection"


def test_collect_matched_gate_no_frame_direct_fallback(monkeypatch):
    """无撮合后帧 → 直采兜底 ≤1 发（同参数无新源；day 守卫仍生效）。"""
    calls = []

    def fake_post(url, params):
        calls.append(params)
        return {"errcode": "0", "info": [_row("603324")], "day": "2026-11-20"}

    monkeypatch.setattr(M, "_post", fake_post)
    db = FakeFrameDb(frames=[_frame("2026-11-20T09:24:29+08:00")])
    out = M.collect_auction_matched_gate(db, "2026-11-20")
    assert len(calls) == len(M.MBL_TABS) and out["mode"] == "direct_fetch"
    assert db.docs["2026-11-20"]["mode"] == "direct_fetch"


def test_run_matched_gate_once_and_morning_upgrade(monkeypatch):
    """闸门槽落帧投影档 → 09:26 早盘槽 upgrade_gate 用 raw 冻结档零外呼升级；
    无 upgrade_gate 时完好档零外呼（no_missing）。"""
    from backend.operations import schedule as S
    from backend.operations import theme_leader_baseline as TB

    def boom(u, p):
        raise AssertionError("全程零外呼")

    db = FakeFrameDb(frames=[_frame("2026-11-20T09:25:34+08:00")])
    db.docs["2026-11-19"] = {"_id": "2026-11-19", "rows": {}}
    monkeypatch.setattr(M, "_post", boom)
    monkeypatch.setattr(S.repository_factory, "get_runtime_mongodb_database",
                        lambda: db)
    monkeypatch.setattr(TB, "trading_dates",
                        lambda db_, s, e: ["2026-11-19", "2026-11-20"])
    out = S.run_auction_matched_gate_once(today="2026-11-20")
    assert out["ok"] and out["mode"] == "mbl_series_gate_projection"
    db.raw_doc = _raw_doc("2026-11-20", "2026-11-20T09:26:20+08:00")
    out2 = S.run_auction_matched_once(today="2026-11-20", upgrade_gate=True)
    assert out2["ok"]
    assert db.docs["2026-11-20"]["mode"] == "mbl_raw_projection"
    assert db.docs["2026-11-20"]["snapshotAt"] == "2026-11-20T09:26:20+08:00"
    out3 = S.run_auction_matched_once(today="2026-11-20")
    assert out3["state"] == "no_missing"


# ── 腾讯补源（2026-11-20 用户裁决：MBL 榜外股 09:26 前补开盘撮合价/涨幅）──

def _sup_now():
    import datetime as _dt
    return _dt.datetime(2026, 11, 20, 9, 25, 35,
                        tzinfo=_dt.timezone(_dt.timedelta(hours=8)))


def test_supplement_matched_from_tencent_ok(monkeypatch):
    """缺口=宇宙−covered；腾讯快照 → 终值合同行；缺价股缺席不猜；missing 留痕。"""
    monkeypatch.setattr(M, "_trial_universe",
                        lambda db_, date_: ["603030", "600001", "600002"])
    monkeypatch.setattr(M, "_tencent_snapshot", lambda codes: {"items": {
        "603030": {"bidding_pct": -9.83, "price": 2.11, "bidding_amount": 2.14e8,
                   "bidding_turnover": 1.2, "source": "tencent_auction"},
        "600001": {"bidding_pct": None, "price": None},
        "600002": {"bidding_pct": 5.0, "price": 10.0}}})
    sup = M.supplement_matched_from_tencent(FakeMatchedDb(), "2026-11-20",
                                            covered_codes=["600002"],
                                            now=_sup_now())
    assert sup["state"] == "ok" and sup["source"] == "tencent_open"
    assert sup["n_requested"] == 2 and sup["n_rows"] == 1
    r = sup["rows"]["603030"]
    assert r["pct"] == -9.83 and r["price"] == 2.11
    assert r["amount"] == 2.14e8 and r["turnover"] == 1.2 and r["end_time"] is None
    assert sup["missing"] == ["600001"]   # 撮合价未更新 → 缺席披露


def test_supplement_window_gate_zero_call(monkeypatch):
    """窗口门 [09:25,09:30)：窗外（16:10 自愈/夜间）一律零外呼。"""
    import datetime as _dt
    monkeypatch.setattr(M, "_tencent_snapshot",
                        lambda codes: (_ for _ in ()).throw(
                            AssertionError("窗外不得外呼")))
    sup = M.supplement_matched_from_tencent(
        FakeMatchedDb(), "2026-11-20", covered_codes=[],
        now=_dt.datetime(2026, 11, 20, 16, 10,
                         tzinfo=_dt.timezone(_dt.timedelta(hours=8))))
    assert sup["state"] == "out_of_window" and sup["rows"] == {}


def test_supplement_no_missing_zero_call(monkeypatch):
    monkeypatch.setattr(M, "_trial_universe",
                        lambda db_, date_: ["603030"])
    monkeypatch.setattr(M, "_tencent_snapshot",
                        lambda codes: (_ for _ in ()).throw(
                            AssertionError("无缺口不得外呼")))
    sup = M.supplement_matched_from_tencent(FakeMatchedDb(), "2026-11-20",
                                            covered_codes=["603030"],
                                            now=_sup_now())
    assert sup["state"] == "no_missing" and sup["n_rows"] == 0


def test_supplement_batch_split(monkeypatch):
    """批量 100 码/请求：250 缺码 → 3 批。"""
    calls = []
    monkeypatch.setattr(M, "_trial_universe",
                        lambda db_, date_: [f"{600000 + i}" for i in range(250)])
    monkeypatch.setattr(M, "_tencent_snapshot",
                        lambda codes: (calls.append(len(codes)),
                                       {"items": {c: {"bidding_pct": 1.0,
                                                      "price": 2.0}
                                                  for c in codes}})[1])
    sup = M.supplement_matched_from_tencent(FakeMatchedDb(), "2026-11-20",
                                            covered_codes=[], now=_sup_now())
    assert calls == [100, 100, 50] and sup["n_rows"] == 250


def test_supplement_eod_mode_out_of_window(monkeypatch):
    """EOD 补源（2026-11-20 用户裁决）：窗外 allow_eod=True 用今开/昨收现算 pct
    （全天有效语义），额/换手盘后不成立→None 不伪装；mode 审计披露。"""
    import datetime as _dt
    monkeypatch.setattr(M, "_trial_universe",
                        lambda db_, date_: ["603030", "600001"])
    monkeypatch.setattr(M, "_tencent_snapshot", lambda codes: {"items": {
        "603030": {"bidding_pct": -7.8, "price": 2.05,          # 盘后实时值（不得消费）
                   "bidding_amount": 9e8, "bidding_turnover": 9.9,
                   "open_price": 2.11, "prev_close": 2.34, "float_mktcap_yi": 27.79},
        "600001": {"open_price": None, "prev_close": 5.0,       # 无今开 → 缺席
                   "float_mktcap_yi": 10.0}}})
    # EOD 额/换手=逐笔首页 09:25 竞价 tick（002420 page0=pid8 冻结值实证语义）
    monkeypatch.setattr(M, "_tencent_ticks_page0", lambda code: {
        "ok": True, "ticks": [
            {"time": "09:25:01", "price": 2.11, "volume": 154120.0,
             "amount": 32519320.0, "side": "S"},
            {"time": "09:30:02", "price": 2.17, "volume": 186536.0,
             "amount": 39799212.0, "side": "B"}]})   # 09:30 后不计入
    sup = M.supplement_matched_from_tencent(
        FakeMatchedDb(), "2026-11-20", covered_codes=[],
        now=_dt.datetime(2026, 11, 20, 14, 30,
                         tzinfo=_dt.timezone(_dt.timedelta(hours=8))),
        allow_eod=True)
    assert sup["state"] == "ok" and sup["mode"] == "eod_open_field5"
    r = sup["rows"]["603030"]
    assert r["pct"] == pytest.approx((2.11 - 2.34) / 2.34 * 100)
    assert r["price"] == 2.11
    assert r["amount"] == 32519320.0                # 仅 <09:30 竞价 tick
    assert r["turnover"] == pytest.approx(32519320.0 / (27.79e8) * 100)
    assert sup["missing"] == ["600001"]


def test_supplement_eod_ticks_missing_disclosed(monkeypatch):
    """EOD 逐笔缺（ok=False/空竞价段）→ 额/换手缺席披露（None，不伪装不入行）。"""
    import datetime as _dt
    monkeypatch.setattr(M, "_trial_universe",
                        lambda db_, date_: ["603030"])
    monkeypatch.setattr(M, "_tencent_snapshot", lambda codes: {"items": {
        "603030": {"open_price": 2.11, "prev_close": 2.34,
                   "float_mktcap_yi": 27.79}}})
    monkeypatch.setattr(M, "_tencent_ticks_page0",
                        lambda code: {"ok": False, "ticks": [],
                                      "error": "format:..."})
    sup = M.supplement_matched_from_tencent(
        FakeMatchedDb(), "2026-11-20", covered_codes=[],
        now=_dt.datetime(2026, 11, 20, 14, 30,
                         tzinfo=_dt.timezone(_dt.timedelta(hours=8))),
        allow_eod=True)
    assert sup["state"] == "no_items" and sup["rows"] == {}
    assert sup["missing"] == ["603030"]
    # allow_eod=False 维持窗外零外呼
    sup2 = M.supplement_matched_from_tencent(
        FakeMatchedDb(), "2026-11-20", covered_codes=[], now=None)
    assert sup2["state"] == "out_of_window"


def test_persist_supplement_write_and_preserve():
    """补源行落库；no_items/None 不覆写既有补源行（早盘档不被后续槽清掉）。"""
    db = FakeMblDb()
    res = {"state": "ok", "rows": M.parse_mbl_rows([_row("603324")]),
           "n_rows": 1, "pages": 1, "day": "2026-11-19"}
    sup_ok = {"state": "ok", "source": "tencent_open", "n_requested": 1,
              "n_rows": 1, "rows": {"600100": {"pct": -9.83, "price": 2.11,
                                               "amount": None, "turnover": None,
                                               "end_time": None}},
              "missing": [], "fetchedAt": "2026-11-20T09:25:36+08:00"}
    M.persist_auction_matched(db, "2026-11-19", res, supplement=sup_ok)
    doc = db.docs["2026-11-19"]
    assert doc["supplement_rows"]["600100"]["pct"] == -9.83
    assert doc["supplement_state"]["state"] == "ok"
    # no_items：rows 保留，state 更新（fail-visible 只透出不在库行）
    sup_none = {**sup_ok, "state": "no_items", "n_rows": 0, "rows": {}}
    M.persist_auction_matched(db, "2026-11-19", res, supplement=sup_none)
    doc = db.docs["2026-11-19"]
    assert doc["supplement_rows"]["600100"]["pct"] == -9.83
    assert doc["supplement_state"]["state"] == "no_items"
    # supplement=None（未启用链）：整字段原样保留
    M.persist_auction_matched(db, "2026-11-19", res)
    doc = db.docs["2026-11-19"]
    assert doc["supplement_rows"]["600100"]["pct"] == -9.83
    assert doc["supplement_state"]["state"] == "no_items"


def test_collect_gate_supplement_enabled_end_to_end(monkeypatch):
    """闸门槽 supplement_enabled=True：帧投影主源 + 腾讯补源榜外缺口，同档落库。"""
    monkeypatch.setattr(M, "_in_tencent_supplement_window", lambda now=None: True)
    monkeypatch.setattr(M, "_trial_universe",
                        lambda db_, date_: ["603324", "603030"])
    monkeypatch.setattr(M, "_tencent_snapshot", lambda codes: {"items": {
        "603030": {"bidding_pct": -9.83, "price": 2.11,
                   "bidding_amount": None, "bidding_turnover": None}}})
    db = FakeFrameDb(frames=[_frame("2026-11-20T09:25:34+08:00")])
    out = M.collect_auction_matched_gate(db, "2026-11-20", supplement_enabled=True)
    assert out["state"] == "ok" and out["supplement"]["n_rows"] == 1
    doc = db.docs["2026-11-20"]
    assert doc["mode"] == "mbl_series_gate_projection"
    assert doc["rows"]["603324"]["pct"] == 10            # 主源不动
    assert doc["supplement_rows"]["603030"]["pct"] == -9.83   # 榜外补源
    assert doc["supplement_state"]["source"] == "tencent_open"


# ── 采集器 09:26 审计槽（原打标链 MBL 审计线程移出，run 不等待不采集）──

def test_run_auction_bidding_audit_once_skips_when_frozen(monkeypatch):
    """幂等：当日 raw 档已为撮合后快照（fetchedAt ≥ 09:25 同日）→ 零外呼跳过。"""
    from backend.operations import schedule as S
    db = FakeMblDb()
    db.docs["2026-11-20"] = {"_id": "2026-11-20", "rows": {"603324": {}},
                             "state": "ok", "fetchedAt": "2026-11-20T09:26:12"}

    def boom(*a, **k):
        raise AssertionError("已有撮合后快照不得外呼")
    monkeypatch.setattr(M, "fetch_morning_bidding_list", boom)
    monkeypatch.setattr(S.repository_factory, "get_runtime_mongodb_database",
                        lambda: db)
    out = S.run_auction_bidding_audit_once(today="2026-11-20")
    assert out["ok"] and out["state"] == "already_frozen"
    assert out["fetchedAt"] == "2026-11-20T09:26:12"


def test_run_auction_bidding_audit_once_prefetch_refetches(monkeypatch):
    """当日 raw 档为撮合前快照（fetchedAt < 09:25）→ 重采（终值口径覆盖）。"""
    from backend.operations import schedule as S
    db = FakeMblDb()
    db.docs["2026-11-20"] = {"_id": "2026-11-20", "rows": {"603324": {}},
                             "fetchedAt": "2026-11-20T09:24:59"}
    monkeypatch.setattr(M, "fetch_morning_bidding_list", lambda: {
        "state": "ok", "rows": {"603324": {"name": "x"}}, "pages": 1,
        "n_rows": 1, "day": "2026-11-20"})
    monkeypatch.setattr(S.repository_factory, "get_runtime_mongodb_database",
                        lambda: db)
    out = S.run_auction_bidding_audit_once(today="2026-11-20")
    assert out["ok"] and out["state"] == "ok" and out["n_rows"] == 1
    assert db.docs["2026-11-20"]["fetchedAt"] >= "2026-11-20T09:25"


def test_run_auction_bidding_audit_once_fetch_failed_visible(monkeypatch):
    """直采失败：结构化返回不抛（advisory，调用方窗内重试）；坏档不落库。"""
    from backend.operations import schedule as S
    db = FakeMblDb()
    monkeypatch.setattr(M, "fetch_morning_bidding_list",
                        lambda: {"state": "upstream_5xx", "rows": {}})
    monkeypatch.setattr(S.repository_factory, "get_runtime_mongodb_database",
                        lambda: db)
    out = S.run_auction_bidding_audit_once(today="2026-11-20")
    assert out["ok"] is False and out["state"] == "upstream_5xx"
    assert "2026-11-20" not in db.docs   # 非 ok 且 0 行不写


def test_run_auction_bidding_audit_once_partial_refetches(monkeypatch):
    """幂等仅认撮合后完好档：partial（部分页签失败，state≠ok 且有 rows）档不算
    已冻结 → 窗内重采覆写（与 matched 投影拒收非 ok 档同口径）。"""
    from backend.operations import schedule as S
    db = FakeMblDb()
    db.docs["2026-11-20"] = {"_id": "2026-11-20", "rows": {"603324": {}},
                             "state": "partial_page_failed",
                             "fetchedAt": "2026-11-20T09:26:10"}
    monkeypatch.setattr(M, "fetch_morning_bidding_list", lambda: {
        "state": "ok", "rows": {"603324": {"name": "x"}, "603325": {"name": "y"}},
        "pages": 1, "n_rows": 2, "day": "2026-11-20"})
    monkeypatch.setattr(S.repository_factory, "get_runtime_mongodb_database",
                        lambda: db)
    out = S.run_auction_bidding_audit_once(today="2026-11-20")
    assert out["ok"] and out["state"] == "ok" and out["n_rows"] == 2
    assert db.docs["2026-11-20"]["state"] == "ok"   # 覆写为完好档


# ── 闸门帧投影盘前虚拟态判别（纯函数 frame_is_premarket_virtual + 选帧接入）──


def _virtual_row(code: str) -> list:
    """成交额（17 列位 8）=0 的行（ts≥09:25 但数值未翻转的盘前虚拟态）。"""
    r = _row(code)
    return r[:8] + [0] + r[9:]


def test_frame_is_premarket_virtual_pure():
    """纯函数判别：全部条目成交额 0/缺列/不可判 → True；任一非零 → False。"""
    assert M.frame_is_premarket_virtual([_virtual_row("603324")]) is True
    assert M.frame_is_premarket_virtual([_row("603324")]) is False
    # 混合帧：存在任一非零成交额即已翻转
    assert M.frame_is_premarket_virtual(
        [_virtual_row("603324"), _row("600519")]) is False
    # 成交额列缺失（短行）/空帧/非列表 → 虚拟态
    assert M.frame_is_premarket_virtual([_row("603324")[:8]]) is True
    assert M.frame_is_premarket_virtual([]) is True
    assert M.frame_is_premarket_virtual(None) is True
    assert M.frame_is_premarket_virtual("junk") is True


def test_project_matched_frame_virtual_postmatch_none():
    """ts≥09:25 但成交额全 0（盘前虚拟态帧）→ None，不落终值档。"""
    db = FakeFrameDb(frames=[_frame("2026-11-20T09:25:34+08:00",
                                    rows=[_virtual_row("603324")])])
    assert M.project_matched_from_mbl_frame(db, "2026-11-20") is None


def test_project_matched_frame_mixed_amounts_projects():
    """混合帧（存在任一非零成交额）照常投影。"""
    db = FakeFrameDb(frames=[_frame("2026-11-20T09:25:34+08:00",
                                    rows=[_virtual_row("603324"),
                                          _row("600519")])])
    res = M.project_matched_from_mbl_frame(db, "2026-11-20")
    assert res is not None and res["state"] == "ok"
    assert res["n_rows"] == 2


def test_project_matched_frame_virtual_skipped_uses_real_frame():
    """虚拟态帧不参与选帧：晚时刻虚拟帧不遮蔽早时刻真实帧。"""
    db = FakeFrameDb(frames=[_frame("2026-11-20T09:25:34+08:00"),
                             _frame("2026-11-20T09:25:40+08:00",
                                    rows=[_virtual_row("603324")])])
    res = M.project_matched_from_mbl_frame(db, "2026-11-20")
    assert res["snapshotAt"] == "2026-11-20T09:25:34+08:00"


def test_collect_matched_gate_all_virtual_falls_to_direct(monkeypatch):
    """全部候选帧均盘前虚拟态 → 投影 None → 既有 raw 投影/直采兜底链
    （不新增外呼面；此处 raw 缺档 → 直采 ≤MAX_PAGES×页签数，预算不变）。"""
    calls = []

    def fake_post(url, params):
        calls.append(params)
        return {"errcode": "0", "info": [_row("603324")], "day": "2026-11-20"}

    monkeypatch.setattr(M, "_post", fake_post)
    db = FakeFrameDb(frames=[_frame("2026-11-20T09:25:34+08:00",
                                    rows=[_virtual_row("603324")])])
    out = M.collect_auction_matched_gate(db, "2026-11-20")
    assert len(calls) == len(M.MBL_TABS) and out["mode"] == "direct_fetch"
    assert db.docs["2026-11-20"]["mode"] == "direct_fetch"
