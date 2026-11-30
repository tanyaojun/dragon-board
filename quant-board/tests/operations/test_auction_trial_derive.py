# -*- coding: utf-8 -*-
"""试盘字段自建派生测试（kpl_bidding_series → 试盘语义行）。

锚点：11-13 真值 605255 last_amount=8980000 == MBL col4（委买额同语义）；
roster 消费字段 = jj_amount、first/last/max_amount（peakRatio 分母）、
pct0925（matched 撮合终值单主链）、peakFrame/amt0920（帧指纹判据原料）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import auction_trial_derive as M
from tests.series_fake import FakeSeriesCol, seed_series_legacy


class _Coll:
    """集合作用域视图（pymongo 语义：find_one 归属集合，非 filter 区分）。"""

    def __init__(self, owner, name):
        self.owner, self.name = owner, name

    def find(self, q=None, projection=None):
        if self.name == "kpl_bidding_series":
            return self.owner.series.find(q, projection)
        return []

    def find_one(self, q, projection=None, sort=None):
        import copy
        if self.name == "kpl_bidding_series":
            return self.owner.series.find_one(q, projection)
        if self.name == "kpl_auction_trial_frozen":
            # 冻结派生档（2026-11-23 读穿缓存）：按 _id 直取
            d = self.owner.frozen.get(str(q.get("_id")))
            return copy.deepcopy(d) if d else None
        if self.name == "kpl_morning_bidding_raw":
            # 2026-11-19 裁决 1+2：_id<date 倒序查询=前日回退源
            if isinstance(q.get("_id"), dict) and "$lt" in q["_id"]:
                return copy.deepcopy(self.owner.mbl_prev) if self.owner.mbl_prev else None
            return copy.deepcopy(self.owner.mbl) if self.owner.mbl else None
        if self.name == "kpl_auction_matched":
            return copy.deepcopy(self.owner.matched) if self.owner.matched else None
        if self.name == "kpl_daban_pool":
            return {"bid_items": copy.deepcopy(self.owner.bid_items or [])}
        return None

    def update_one(self, q, update, upsert=False):
        if self.name == "kpl_bidding_series":
            return self.owner.series.update_one(q, update, upsert)
        raise AssertionError(f"unexpected update_one on {self.name}")

    def replace_one(self, q, doc, upsert=False):
        import copy
        if self.name == "kpl_auction_trial_frozen":
            self.owner.frozen[str(q["_id"])] = copy.deepcopy(doc)
            return
        raise AssertionError(f"unexpected replace_one on {self.name}")

    def count_documents(self, q=None):
        if self.name == "kpl_bidding_series":
            return self.owner.series.count_documents(q or {})
        return 0


class FakeSeriesDb:
    """三集合假库：kpl_bidding_series（2026-11-19 逐 tick 文档化，旧嵌入
    fixture 经 seed_series_legacy 适配为新形态）+ kpl_morning_bidding_raw
    （bk_name join）+ kpl_auction_matched（Type=7 终值）。"""

    def __init__(self, doc=None, mbl_rows=None, mbl_prev=None,
                 bid_items=None, matched=None, supplement=None):
        self.series = FakeSeriesCol()
        if doc:
            seed_series_legacy(self.series, doc)
        self.frozen = {}
        self.mbl = {"rows": mbl_rows} if mbl_rows is not None else None
        self.matched = ({"rows": matched, "supplement_rows": supplement}
                        if (matched is not None or supplement is not None) else None)
        self.mbl_prev = {"rows": mbl_prev} if mbl_prev is not None else None
        self.bid_items = bid_items

    def __getitem__(self, name):
        return _Coll(self, name)


def _tick(ts, items):
    return {"ts": ts, "it": items}


import datetime as _dt
_TZ = _dt.timezone(_dt.timedelta(hours=8))
_BASE = _dt.datetime(2026, 11, 17, 9, 16, tzinfo=_TZ).timestamp()


def _doc():
    return {"_id": "2026-11-17", "ticks": [
        _tick(_BASE + 0, [{"s": "605255", "bidding_pct": 4.0, "bidding_amount": 1.0e6,
                        "bidding_turnover": 0.1, "zt_buy_amount": 7.0e6},
                       {"s": "600000", "bidding_pct": 2.0, "bidding_amount": 5.0e5,
                        "bidding_turnover": 0.05, "zt_buy_amount": None}]),
        _tick(_BASE + 10, [{"s": "605255", "bidding_pct": 4.5, "bidding_amount": 1.2e6,
                        "bidding_turnover": 0.12, "zt_buy_amount": 9.0e6}]),
        _tick(_BASE + 20, [{"s": "605255", "bidding_pct": 4.78, "bidding_amount": 1.3979616e7,
                        "bidding_turnover": 0.15, "zt_buy_amount": 8.98e6}]),
    ]}


def _mbl_rows():
    return {"605255": {"code": "605255", "plate": "机器人"},
            "600000": {"code": "600000", "plate": "银行"}}


def test_derive_fields_from_series():
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(_doc(), _mbl_rows()), "2026-11-17")
    assert state["state"] == "ok" and state["n_rows"] == 1 and state["tickN"] == 3
    assert state["plateJoinedN"] == 1
    r = rows["605255"]
    assert r["bk_name"] == "机器人", "MBL col11 板块 join 注入 bk_name（桥接主链）"
    # 委买额时序统计：首帧/峰值/末帧
    assert r["first_amount"] == 7.0e6 and r["max_amount"] == 9.0e6
    assert r["last_amount"] == 8.98e6
    # 终值链无 matched 档 → 窗内过程口径：pct0925/jj_percent=序列末帧竞价
    # 涨幅（open0925Src/jjSource="series_last"）；jj_amount/jj_turnover 接投影层
    # （无公布锚→series 窗内虚拟观测；换手缺市值→None+no_float_cap）
    assert r["jj_percent"] == 4.78 and r["jjSource"] == "series_last"
    assert r["jj_amount"] == 1.3979616e7
    assert r["jjAmountSrc"] == "series_virtual"
    assert r["jj_turnover"] is None and r["jjTurnoverSrc"] is None


def test_derive_excludes_no_ztbuy():
    """委买额不可见（None/0/非有限）→ 不在试盘宇宙，如实缺席。"""
    doc = _doc()
    doc["ticks"][0]["it"][0]["zt_buy_amount"] = None
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(doc, _mbl_rows()), "2026-11-17")
    assert state["state"] == "ok"
    assert set(rows.keys()) == {"605255"}  # 600000 委买额 None 被排除


def test_derive_plate_missing_fail_visible():
    """MBL raw 无档（历史日）→ plateMissing=True 结构化留痕；bk_name=None 不猜。"""
    rows, state = M.derive_trial_rows_from_series(FakeSeriesDb(_doc()), "2026-11-17")
    assert state["state"] == "ok" and state["plateMissing"] is True
    assert rows["605255"]["bk_name"] is None


def test_bk_name_src_same_day_disclosure():
    """2026-11-19 裁决 1+2：同日 MBL 命中 → bkNameSrc=mbl_same + plateSrcN 计数。"""
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(_doc(), _mbl_rows()), "2026-11-17")
    assert rows["605255"]["bkNameSrc"] == "mbl_same"
    assert state["plateSrcN"] == {"mbl_same": 1}


def test_bk_name_fallback_prev_mbl():
    """同日 raw 缺席（09:26 读口）→ 前日 MBL 档回退，桥接不再静默死亡。"""
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(_doc(), mbl_prev={"605255": {"plate": "机器人"}}), "2026-11-17")
    assert rows["605255"]["bk_name"] == "机器人"
    assert rows["605255"]["bkNameSrc"] == "mbl_prev"
    assert state["plateSrcN"] == {"mbl_prev": 1}
    assert state["plateMissing"] is True   # 同日源缺席仍披露


def test_bk_name_fallback_bid_plate():
    """同日+前日 MBL 均缺席 → pid8 bid lane plate（pos11）回退。"""
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(_doc(), bid_items=[{"stock_id": "605255", "plate": "机器人",
                                        "bidding_pct": 4.78}]), "2026-11-17")
    assert rows["605255"]["bk_name"] == "机器人"
    assert rows["605255"]["bkNameSrc"] == "bid_plate"
    assert state["plateSrcN"] == {"bid_plate": 1}


def test_derive_absent_states():
    rows, state = M.derive_trial_rows_from_series(FakeSeriesDb(None), "2026-11-17")
    assert rows == {} and state["state"] == "absent"
    assert state["reason"] == "no_series_archive"
    rows, state = M.derive_trial_rows_from_series(FakeSeriesDb({"_id": "2026-11-17", "ticks": []}),
                                                  "2026-11-17")
    assert state["reason"] == "no_ztbuy_visible"


def test_derive_nan_not_zero():
    """NaN/Inf 消毒 → None（不伪装 0，与 auction_strength.fnum 同口径）。"""
    doc = _doc()
    doc["ticks"][0]["it"][0]["bidding_pct"] = float("nan")
    rows, _ = M.derive_trial_rows_from_series(FakeSeriesDb(doc), "2026-11-17")
    # NaN 污染首帧 bidding_pct → pct0915=None（不伪装 0）；窗内过程口径取
    # 末帧（未污染）→ jj_percent=4.78
    assert rows["605255"]["pct0915"] is None
    assert rows["605255"]["jj_percent"] == 4.78


def test_derive_jj_terminal_matched_priority():
    """裁决②：Type=7 终值（kpl_auction_matched）为 jj_percent/额/换手第一权威，
    掉池股亦有；MBL/bid/末帧不再入 jj 链（3006 退役、单主链对齐 App）。"""
    matched = {"605255": {"pct": 0.0, "price": 4.40, "amount": 1.925e7,
                          "turnover": 0.58, "end_time": "09:25:00"}}
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(_doc(), _mbl_rows(), matched=matched), "2026-11-17")
    r = rows["605255"]
    assert r["jj_percent"] == 0.0 and r["jjSource"] == "mbl_terminal"
    assert r["jj_amount"] == 1.925e7 and r["jjAmountSrc"] == "mbl_terminal"
    assert r["jj_turnover"] == 0.58 and r["jjTurnoverSrc"] == "mbl_terminal"
    assert r["jjFrozen"] is True and r["end_time"] == "09:25:00"
    assert state["frozenJoinedN"] == 1
    assert r["last_amount"] == 8.98e6


def test_derive_jj_bid_frozen_for_mbl_absent():
    """MBL 榜外掉池股 → bid 通道公布后终态兑底（投影 bid_frozen，jjSource=bid_frozen）。
    公布锚 = mbl 完整公布帧（603030 沪市非零）；605255 不在公布帧但 bid last_seen
    严格晚于额锚 → 留池持久证据分支。"""
    import datetime as _dt
    tz = _dt.timezone(_dt.timedelta(hours=8))
    t_pub = _dt.datetime(2026, 11, 17, 9, 26, 20, tzinfo=tz).timestamp()
    t_ls = _dt.datetime(2026, 11, 17, 9, 27, 0, tzinfo=tz).timestamp()
    pub_raw = ["603030", "", "", "", "", "", 11109148, 1.07, 26669214, 0,
               26669214, "", 2499813743, "", 0, 0, ""]

    class DbWithBid(FakeSeriesDb):
        def __getitem__(self, name):
            if name == "kpl_daban_pool":
                class C:
                    def find_one(self, q, projection=None):
                        return {"bid_ts": t_ls, "bid_items": [
                            {"stock_id": "605255", "bidding_pct": 6.6,
                             "bidding_amount": 3e7, "bidding_turnover": 0.3,
                             "last_seen_ts": t_ls}]}
                return C()
            if name == "kpl_mbl_series":
                class C:
                    def find_one(self, q, projection=None):
                        return {"frames": [{"ts": "2026-11-17T09:26:20+08:00",
                                            "rows": [pub_raw]}]}
                return C()
            return super().__getitem__(name)
    rows, state = M.derive_trial_rows_from_series(
        DbWithBid(_doc(), _mbl_rows()), "2026-11-17")
    r = rows["605255"]
    assert r["jj_amount"] == 3e7 and r["jjAmountSrc"] == "bid_frozen"
    # jj_percent 不回退 bid（终值链=matched 档；缺档=窗内过程口径 series_last）
    assert r["jj_percent"] == 4.78 and r["jjSource"] == "series_last"


def test_derive_jj_frozen_partial_fallback():
    """冻结值逐字段不连坐：pct 在（mbl_frozen）/amount 缺 → 投影窗内虚拟观测
    兜底（series_virtual，无公布锚 fixture 形态），pct 链不受影响。"""
    mbl = _mbl_rows()
    mbl["605255"]["bidding_pct"] = 5.5
    rows, _ = M.derive_trial_rows_from_series(
        FakeSeriesDb(_doc(), mbl), "2026-11-17")
    r = rows["605255"]
    # MBL 不再入 jj 链；matched 缺档 → 窗内过程口径=末帧 4.78（非 MBL raw 5.5）
    assert r["jj_percent"] == 4.78 and r["jjSource"] == "series_last"
    assert r["jj_amount"] == 1.3979616e7
    assert r["jjAmountSrc"] == "series_virtual"


def test_derive_jj_amount_turnover_projection_600410():
    """投影层锚（2026-11-19 实档回放切片）：掉池股 600410 额=col10 掉池前
    虚拟观测 124381050@09:23:23、换手=派生 0.6132（额/流通市值×100）、
    净额缺位 None（jj_percent 链独立不接投影）。"""
    import datetime as _dt
    tz = _dt.timezone(_dt.timedelta(hours=8))
    t0 = _dt.datetime(2026, 11, 19, 9, 15, 35, tzinfo=tz).timestamp()
    t1 = _dt.datetime(2026, 11, 19, 9, 23, 23, tzinfo=tz).timestamp()
    doc = {"_id": "2026-11-19", "ticks": [
        _tick(t0, [{"s": "600410", "bidding_pct": 9.99, "bidding_amount": 0.0,
                    "bidding_net": 0.0, "bidding_turnover": 0.0,
                    "zt_buy_amount": 1.2e8, "real_float": 20285151636.0}]),
        _tick(t1, [{"s": "600410", "bidding_pct": 9.99, "bidding_amount": 0.0,
                    "bidding_net": 0.0, "bidding_turnover": 0.0,
                    "zt_buy_amount": 1.248e8, "real_float": 20285151636.0}]),
        _tick(t1 + 88, [])]}   # 09:24:51 空帧：600410 掉池证据（末帧不在场）
    raw10 = ["600410", "华胜天成", "", "", "", "", 0, 0, 0, 0, 124381050,
             "", 20285151636, "", 0, 0, ""]
    mbl_ser = {"_id": "2026-11-19", "frames": [
        {"ts": "2026-11-19T09:15:35+08:00", "rows": [raw10]},
        {"ts": "2026-11-19T09:23:23+08:00", "rows": [raw10]},
        {"ts": "2026-11-19T09:24:51+08:00", "rows": []}]}
    pool = {"_id": "2026-11-19", "bid_ts": t1 + 88, "bid_items": [
        {"stock_id": "600410", "name": "华胜天成", "bidding_pct": 9.98811,
         "bidding_net": 0.0, "bidding_turnover": 0.0, "bidding_amount": 0.0,
         "zt_buy_amount": 124802850.0, "real_float": 20285151636.0,
         "last_seen_ts": t1}]}

    class Db(FakeSeriesDb):
        def __getitem__(self, name):
            if name == "kpl_mbl_series":
                class C:
                    def find_one(self, q, projection=None):
                        return mbl_ser
                return C()
            if name == "kpl_daban_pool":
                class C:
                    def find_one(self, q, projection=None):
                        return pool
                return C()
            return super().__getitem__(name)

    rows, state = M.derive_trial_rows_from_series(Db(doc), "2026-11-19")
    r = rows["600410"]
    assert r["jj_amount"] == 124381050.0
    assert r["jjAmountSrc"] == "mbl_col10_preexit"
    assert r["jj_turnover"] == 0.6132 and r["jjTurnoverSrc"] == "derived_cap"
    assert state["trioCensus"]["net_missing_n"] == 1
    assert state["trioState"]["tsPub"] is None   # 无公布锚（掉池股-only 切片）


def test_derive_jj_matched_placeholder_falls_to_projection():
    """matched 终值行 col7/col8 双 0=App 撮合后同屏掉池占位（2026-11-30 形态，
    掉池 0 是缺位非事实）：jj 链让位投影层 col10 撮合收敛兜底（额+派生换手）；
    开盘涨幅链不受影响（col5 pct 同屏终值仍 mbl_terminal）。"""
    import datetime as _dt
    tz = _dt.timezone(_dt.timedelta(hours=8))
    t0 = _dt.datetime(2026, 11, 19, 9, 15, 35, tzinfo=tz).timestamp()
    doc = {"_id": "2026-11-19", "ticks": [
        _tick(t0, [{"s": "603236", "bidding_pct": 10.01, "bidding_amount": 0.0,
                    "bidding_net": 0.0, "bidding_turnover": 0.0,
                    "zt_buy_amount": 1.2e8, "real_float": 29111282967.0}])]}
    raw236 = ["603236", "移远通信", "", "", "", "", 3704129, 0, 0, 0,
              106555515.0, "机器人", 29111282967.0, 0, 0, 0, ""]
    raw_ref = ["600000", "锚", "", "", "", "", 11109148, 1.07, 26669214, 0,
               26669214.0, "银行", 2499813743.0, 0, 0, 0, ""]
    mbl_ser = {"_id": "2026-11-19", "frames": [
        {"ts": "2026-11-19T09:23:37+08:00", "rows": [raw236]},
        {"ts": "2026-11-19T09:26:01+08:00", "rows": [raw_ref, raw236]}]}
    matched = {"603236": {"pct": 6.47, "price": None, "amount": 0,
                          "turnover": 0, "end_time": None}}

    class Db(FakeSeriesDb):
        def __getitem__(self, name):
            if name == "kpl_mbl_series":
                class C:
                    def find_one(self, q, projection=None):
                        return mbl_ser
                return C()
            return super().__getitem__(name)

    rows, state = M.derive_trial_rows_from_series(
        Db(doc, matched=matched), "2026-11-19")
    r = rows["603236"]
    assert r["jj_amount"] == 106555515.0 and r["jjAmountSrc"] == "mbl_postmatch"
    assert r["jj_turnover"] == round(106555515.0 / 29111282967.0 * 100, 4)
    assert r["jjTurnoverSrc"] == "derived_cap"
    assert r["pct0925"] == 6.47 and r["open0925Src"] == "mbl_terminal"


def test_derive_first_add_tick_delta():
    """首加额=首笔观测追加委买增量（tick 分笔，2026-11-18 用户裁决）；
    起止=观测首末帧时点；现价/涨幅/流通值=末帧观测值；昨涨幅无源=None。"""
    doc = _doc()  # 7e6 → 9e6 → 8.98e6：首正 delta=2e6
    doc["ticks"][-1]["it"][0].update({"price": 12.3, "pct": 4.78, "real_float": 6e9})
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(doc, _mbl_rows()), "2026-11-17")
    r = rows["605255"]
    assert r["first_add"] == 2.0e6
    assert r["start_time"] == "09:16:00" and r["end_time"] == "09:16:20"
    assert r["price"] == 12.3 and r["percent"] == 4.78
    assert r["circulated_value"] == 6e9
    assert r["pre_percent"] is None
    assert state["firstAddN"] == 1 and state["floatJoinedN"] == 1


def test_derive_first_add_none_when_monotone_decrease():
    """全撤减无追加 → first_add=None（不补 0）。"""
    doc = {"_id": "2026-11-17", "ticks": [
        _tick(_BASE + 0, [{"s": "605255", "zt_buy_amount": 9e6}]),
        _tick(_BASE + 10, [{"s": "605255", "zt_buy_amount": 8e6}]),
        _tick(_BASE + 20, [{"s": "605255", "zt_buy_amount": 7e6}])]}
    rows, state = M.derive_trial_rows_from_series(FakeSeriesDb(doc), "2026-11-17")
    assert rows["605255"]["first_add"] is None
    assert state["firstAddN"] == 0


def test_derive_first_add_skips_missing_frames():
    """缺值帧不配对（不猜）：7e6→None→9e6 不产生跨帧 delta。"""
    doc = {"_id": "2026-11-17", "ticks": [
        _tick(_BASE + 0, [{"s": "605255", "zt_buy_amount": 7e6}]),
        _tick(_BASE + 10, [{"s": "605255", "zt_buy_amount": None}]),
        _tick(_BASE + 20, [{"s": "605255", "zt_buy_amount": 9e6}])]}
    rows, _ = M.derive_trial_rows_from_series(FakeSeriesDb(doc), "2026-11-17")
    assert rows["605255"]["first_add"] is None


def test_label_wiring_series_primary():
    """主链接线守卫（2026-11-17 正名）：主链=官方 socket 序列试盘行（先行），
    raw 日档回读为次；WzsLinker 退役出链（判据链零第三方代理依赖）。"""
    from backend.operations import auction_leader_label as L
    src = open(L.__file__, encoding="utf-8").read()
    assert "derive_trial_rows_from_series" in src, "官方序列主链必须在判据链"
    assert "COLLECTION_TRIAL_RAW" not in src and "auction_trial_fetch" not in src, \
        "§7.17 raw 整集合退役：判据链零代码引用（注释提及不受限）"
    assert "fetch_auction_trial" not in src and "TRIAL_HOST" not in src, \
        "WzsLinker 已退役出链（endpoint/采集函数不在判据链）"
    assert "kpl_bidding_series_derived" in open(
        "backend/operations/auction_trial_derive.py", encoding="utf-8").read()


def test_derive_amt0920():
    """amt0920（2026-11-23 用户需求：实时过程表「20分后委买额」列原料）＝09:20 撤单
    截止后首个观测帧委买额（观测值）；09:20 前无帧→None 不补 0。"""
    import datetime as dt
    TZ = dt.timezone(dt.timedelta(hours=8))
    def _doc_at(stamps):   # stamps=[(时,分,秒, zt_buy_amount)]
        return {"_id": "2026-11-23", "ticks": [
            _tick(dt.datetime(2026, 11, 23, h, m, s, tzinfo=TZ).timestamp(),
                  [{"s": "605255", "bidding_pct": 4.0, "bidding_amount": 1.0e6,
                    "bidding_turnover": 0.1, "zt_buy_amount": zb}])
            for (h, m, s, zb) in stamps]}
    # 常规：09:19:59 可撤期不取，09:20:03 首帧取值，后续帧不覆盖
    doc = _doc_at([(9, 19, 59, 5.0e6), (9, 20, 3, 6.5e6), (9, 21, 0, 7.0e6)])
    rows, _ = M.derive_trial_rows_from_series(FakeSeriesDb(doc, _mbl_rows()), "2026-11-23")
    assert rows["605255"]["amt0920"] == 6.5e6
    # 恰好 09:20:00 整点帧即取（>= 截止）
    doc = _doc_at([(9, 19, 30, 4.0e6), (9, 20, 0, 5.5e6)])
    rows, _ = M.derive_trial_rows_from_series(FakeSeriesDb(doc, _mbl_rows()), "2026-11-23")
    assert rows["605255"]["amt0920"] == 5.5e6
    # 全帧在 09:20 前 → None（不补 0）
    doc = _doc_at([(9, 16, 0, 3.0e6), (9, 19, 59, 4.0e6)])
    rows, _ = M.derive_trial_rows_from_series(FakeSeriesDb(doc, _mbl_rows()), "2026-11-23")
    assert rows["605255"]["amt0920"] is None


def test_derive_filters_late_ticks():
    """迟到 tick 防御：09:27 后 tick（冻结后/连续竞价 regime）不进派生，计数留痕。

    2026-11-17 对拍实证：09:32:10 开盘后 tick 混入使 selectedN 1→0（last 语义被
    连续竞价 zt_buy 污染）。"""
    import datetime as dt
    TZ = dt.timezone(dt.timedelta(hours=8))
    doc = _doc()
    # _doc 的 tick ts 是小整数（会被判 1970 年）→ 全部过滤；先给合法早盘 ts
    base = dt.datetime(2026, 11, 17, 9, 16, tzinfo=TZ).timestamp()
    doc["ticks"][0]["ts"] = base
    doc["ticks"][1]["ts"] = base + 10
    doc["ticks"][2]["ts"] = base + 20
    late = dict(doc["ticks"][2])
    late["ts"] = dt.datetime(2026, 11, 17, 9, 32, 10, tzinfo=TZ).timestamp()
    late["it"] = [{"s": "605255", "bidding_pct": 99.0, "bidding_amount": 1.0,
                   "bidding_turnover": 0.0, "zt_buy_amount": 1.0}]
    doc["ticks"].append(late)
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(doc, _mbl_rows()), "2026-11-17")
    assert state["state"] == "ok" and state["lateTicksFiltered"] == 1
    assert state["tickN"] == 3
    r = rows["605255"]
    assert r["last_amount"] == 8980000.0, "末帧必须是 09:16:20 tick，非 09:32 开盘后污染帧"
    assert r["jj_percent"] == 4.78  # 窗内过程口径取窗内末帧，非 09:32 污染帧


def test_derive_filters_early_ticks():
    """早 tick 防御：09:15 前盘前陈旧态（09:00 门禁后会话爆发推昨日终态页）
    不进派生，计数留痕（防污染 first 基线）。"""
    import datetime as dt
    TZ = dt.timezone(dt.timedelta(hours=8))
    doc = _doc()
    early = dict(doc["ticks"][0])
    early["ts"] = dt.datetime(2026, 11, 17, 9, 11, 30, tzinfo=TZ).timestamp()
    early["it"] = [{"s": "605255", "bidding_pct": -5.0, "bidding_amount": 1.0,
                    "bidding_turnover": 0.0, "zt_buy_amount": 999.0e6}]
    doc["ticks"].insert(0, early)
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(doc, _mbl_rows()), "2026-11-17")
    assert state["state"] == "ok" and state["earlyTicksFiltered"] == 1
    r = rows["605255"]
    assert r["first_amount"] == 7.0e6, "首帧必须是 09:16:00 竞价帧，非 09:11 盘前陈旧帧"


# test_historical_equivalence_1113 随 §7.17 raw 退役删除（2026-11-18）：
# 11-13 真值等价性结论已存档 docs §7.9（映射 74/74、入选集合一致）；raw 归档 backups。


# ── 09:15/09:25 价格存档权威（2026-11-18 用户裁决：掉池股真 09:25 = 撮合开盘涨幅）──

def test_derive_jj_authority_mbl_terminal():
    """MBL 撮合终值在 → jj_percent/p0925/pct0925 权威（掉池股早退值=App 同屏
    口径）；09:15 仍=pid8 首帧（3006 退役）。锚：002652 09:25=0.00%。"""
    matched = {"605255": {"price": 4.40, "pct": 0.0}}
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(_doc(), _mbl_rows(), matched=matched), "2026-11-17")
    r = rows["605255"]
    assert r["jj_percent"] == 0.0 and r["jjSource"] == "mbl_terminal"
    assert r["p0925"] == 4.40 and r["pct0925"] == 0.0
    assert r["pct0915"] == 4.0 and r["jj915Src"] == "series_first"
    assert state["open0925N"] == 1 and state["open0925MissingN"] == 0


def test_derive_pct0915_series_first():
    """竞价涨幅（0915）权威=pid8 序列首帧（3006 退役）；p0915=首帧 price，
    首帧无 price 则缺席不伪。与 0925 开盘涨幅两时点分列。"""
    rows, st = M.derive_trial_rows_from_series(
        FakeSeriesDb(_doc(), _mbl_rows()), "2026-11-17")
    r = rows["605255"]
    assert r["pct0915"] == 4.0 and r["jj915Src"] == "series_first"
    assert r["p0915"] is None, "首帧无 price → p0915 缺席（不伪）"
    assert st["seriesFirst0915N"] == 1 and "open0915N" not in st, "死计数器已随 3006 退役删除"
    doc = _doc()
    doc["ticks"][0]["it"][0]["price"] = 4.84
    rows2, _ = M.derive_trial_rows_from_series(FakeSeriesDb(doc, _mbl_rows()), "2026-11-17")
    assert rows2["605255"]["p0915"] == 4.84


def test_derive_open0925_missing_single_source_disclosure():
    """matched 终值档缺位（窗内）→ 开盘涨幅=序列末帧竞价涨幅过程口径
    （open0925Src/jjSource="series_last" 随流刷新）；TDX 应急链保持退役。"""
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(_doc(), _mbl_rows()), "2026-11-17")
    assert state["open0925N"] == 1 and state["open0925MissingN"] == 0
    assert state["open0925SeriesN"] == 1 and state["open0925TerminalN"] == 0
    assert "open0925TdxN" not in state, "TDX 计数器随应急链退役删除"
    assert rows["605255"]["jjSource"] == "series_last"
    assert rows["605255"]["pct0925"] == 4.78
    assert rows["605255"]["open0925Src"] == "series_last"


def test_derive_open0925_legacy_open_pct_field_ignored():
    """单主链回归：历史残留 open_pct 字段（TDX 应急退役前落库）不再被消费——
    即使带值，MBL 终值缺=缺席（字段已归档 $unset，代码双保险不读）。"""
    doc = _doc()
    doc["open_pct"] = {"605255": {"price": 4.40, "pct": 0.0, "src": "tdx_bar"}}
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(doc, _mbl_rows()), "2026-11-17")
    r = rows["605255"]
    # 残留字段不消费：值来自序列末帧过程口径（4.78），非 legacy 0.0/4.40
    assert r["pct0925"] == 4.78 and r["open0925Src"] == "series_last"
    assert r["jjSource"] == "series_last"
    assert state["open0925N"] == 1 and state["open0925TerminalN"] == 0


def test_derive_open0925_price_without_pct_not_half_broken():
    """半缺位防制：MBL 终值行只带 price 缺 pct → pct0925/p0925/open0925Src
    整行缺席（price 仅在 pct 在场时顺带取，不产半缺位行）。"""
    matched = {"605255": {"price": 4.40}}
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(_doc(), _mbl_rows(), matched=matched), "2026-11-17")
    r = rows["605255"]
    assert r["pct0925"] is None and r["p0925"] is None
    assert r["open0925Src"] is None
    assert state["open0925N"] == 0 and state["open0925MissingN"] == 1


def test_derive_open0925_matched_single_source():
    """MBL 撮合终值=唯一权威；残留 open_pct 字段不被消费（单主链裁决）。"""
    doc = _doc()
    doc["open_pct"] = {"605255": {"price": 4.40, "pct": 0.0, "src": "tdx_bar"}}
    matched = {"605255": {"price": 4.50, "pct": 2.27}}
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(doc, _mbl_rows(), matched=matched), "2026-11-17")
    r = rows["605255"]
    assert r["pct0925"] == 2.27 and r["p0925"] == 4.50
    assert r["open0925Src"] == "mbl_terminal"
    assert state["open0925N"] == 1 and state["open0925MissingN"] == 0


# ── 腾讯补源（2026-11-20 用户裁决：MBL 榜外股 09:26 前补开盘撮合价）──

def test_derive_tencent_supplement_absent_mbl():
    """MBL 榜外股（603030 类掉池）→ pct0925/jj_percent 来自 supplement_rows，
    open0925Src="tencent_open" 逐股披露；成交额/换手同源；state.open0925SupN 计数。"""
    sup = {"605255": {"pct": -9.83, "price": 2.11, "amount": 1.2e7,
                      "turnover": 0.4, "end_time": None}}
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(_doc(), _mbl_rows(), supplement=sup), "2026-11-17")
    r = rows["605255"]
    assert r["pct0925"] == -9.83 and r["p0925"] == 2.11
    assert r["open0925Src"] == "tencent_open"
    assert r["jj_percent"] == -9.83 and r["jjSource"] == "tencent_open"
    assert r["jj_amount"] == 1.2e7 and r["jjAmountSrc"] == "tencent_open"
    assert r["jj_turnover"] == 0.4 and r["jjTurnoverSrc"] == "tencent_open"
    assert r["jjFrozen"] is True
    assert state["open0925N"] == 1 and state["open0925SupN"] == 1
    assert state["open0925MissingN"] == 0


def test_derive_tencent_supplement_mbl_priority():
    """主源优先：同股 MBL 与补源同时在场 → MBL 终值胜，补源不消费（SupN=0）。"""
    matched = {"605255": {"pct": 0.0, "price": 4.40, "amount": 1.925e7,
                          "turnover": 0.58, "end_time": "09:25:00"}}
    sup = {"605255": {"pct": 9.99, "price": 4.40, "amount": 9e9,
                      "turnover": 9.0, "end_time": None}}
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(_doc(), _mbl_rows(), matched=matched, supplement=sup),
        "2026-11-17")
    r = rows["605255"]
    assert r["pct0925"] == 0.0 and r["open0925Src"] == "mbl_terminal"
    assert r["jj_amount"] == 1.925e7 and r["jjAmountSrc"] == "mbl_terminal"
    assert state["open0925SupN"] == 0


def test_derive_tencent_supplement_exclusive_jj(monkeypatch):
    """2026-11-20 用户裁决：补源股（open0925Src=tencent_open）额/换手=腾讯源独占
    ——补源行无额/换手（EOD 逐笔缺）时不得回退 trio 投影/池兜底（其值不对），
    None 缺席披露。monkeypatch trio 投影返回假值，若走了兜底断言即炸。"""
    sup = {"605255": {"pct": -9.83, "price": 2.11,
                      "amount": None, "turnover": None, "end_time": None}}
    import backend.operations.auction_bidding_facts as BF
    monkeypatch.setattr(BF, "resolve_bidding_trio", lambda db, date: {
        "facts": {"605255": {"bidding_amount": 999.0,
                             "bidding_amount_src": "pool_fallback",
                             "bidding_turnover": 9.9,
                             "bidding_turnover_src": "pool_fallback"}},
        "state": {"state": "ok"}, "census": {}})
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(_doc(), _mbl_rows(), supplement=sup), "2026-11-17")
    r = rows["605255"]
    assert r["open0925Src"] == "tencent_open"
    assert r["jj_amount"] is None and r["jjAmountSrc"] is None   # 未走池兜底
    assert r["jj_turnover"] is None and r["jjTurnoverSrc"] is None


def test_derive_end_time_capped_at_match():
    """2026-11-20 用户裁决：竞价结束=撮合股 09:25:00（末帧≥09:25 采集窗尾观测
    无信息量）；掉池/撤单股（末帧<09:25）保留末帧作掉池时刻披露（603030 锚）。"""
    import copy
    doc = _doc()
    # 605255 末帧补一帧 09:26:57（采集窗尾在池观测）→ end=撮合时刻 09:25:00
    import datetime as _dt
    t_tail = _dt.datetime(2026, 11, 17, 9, 26, 57, tzinfo=_TZ).timestamp()
    doc["ticks"].append(_tick(t_tail, [{"s": "605255",
                                        "zt_buy_amount": 8.98e6,
                                        "bidding_pct": 4.78, "pct": 4.78,
                                        "price": 4.40}]))
    rows, _ = M.derive_trial_rows_from_series(FakeSeriesDb(doc), "2026-11-17")
    assert rows["605255"]["end_time"] == "09:25:00"
    assert rows["605255"]["last_amount"] == 8.98e6      # 末帧统计口径不变
    # 掉池股（末帧 09:21:12 < 09:25）→ 保留掉池时刻
    doc2 = _doc()
    doc2["ticks"] = [t for t in doc2["ticks"][:2]]      # 截到 09:16:10 前两帧
    rows2, _ = M.derive_trial_rows_from_series(FakeSeriesDb(doc2), "2026-11-17")
    assert rows2["605255"]["end_time"] == "09:16:10"


# ── pctGap 末帧撑价披露 ──


def test_pct_gap_fields():
    """pctLastTick/pctGap（掉池股末帧撑价 vs 撮合终值落差）；pct0925 缺 →
    pctGap None（pctLastTick 仍在），不伪装。"""
    t0 = _dt.datetime(2026, 11, 17, 9, 15, 3, tzinfo=_TZ).timestamp()
    doc = {"_id": "2026-11-17", "ticks": [
        _tick(t0, [{"s": "605997", "bidding_pct": 10.0, "bidding_amount": 0.0,
                    "zt_buy_amount": 5e7}]),
        _tick(t0 + 120, [{"s": "605997", "bidding_pct": 10.0, "bidding_amount": 0.0,
                          "zt_buy_amount": 2e7}]),        # 09:17:03 断流（掉池）
    ]}
    mbl = {"605997": {"code": "605997", "plate": "化工"}}
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(doc, mbl,
                     matched={"605997": {"pct": -8.2, "price": 8.17,
                                         "amount": None, "turnover": None}}),
        "2026-11-17")
    r = rows["605997"]
    assert r["pctLastTick"] == 10.0
    assert r["pctGap"] == pytest.approx(10.0 - (-8.2))    # 末帧撑价假象 18.2pp
    # matched 缺档（窗内）→ pct0925=末帧过程口径 → pctGap=0（同源无落差）
    rows2, _ = M.derive_trial_rows_from_series(FakeSeriesDb(doc, mbl), "2026-11-17")
    assert rows2["605997"]["pctGap"] == pytest.approx(0.0)
    assert rows2["605997"]["pct0925"] == 10.0
    assert rows2["605997"]["open0925Src"] == "series_last"
    assert rows2["605997"]["pctLastTick"] == 10.0


def test_peak_frame_features_20261121():
    """§18 峰值额过程特征族（真旗/骗炮区分原料，fail-visible None）。"""
    from backend.operations.auction_trial_derive import _peak_frame_features
    # 平滑撤+回升型（002771 缩微）：委买 5.81→4.67→3.12→1.85→0.37→0.70 亿
    zb = [5.81e8, 4.67e8, 3.12e8, 1.85e8, 0.37e8, 0.70e8]
    amt = {"09:15": 0.11e8, "09:20": 0.30e8, "09:25": 1.14e8}
    pf = _peak_frame_features(zb, amt)
    assert pf["f1"] == 100.0                      # 开场即满额挂单
    assert pf["f2"] == pytest.approx((1.85e8 - 0.37e8) / 1.85e8 * 100)
    assert pf["f3"] == pytest.approx((1.14e8 - 0.30e8) / 1.14e8 * 100)
    assert pf["f4"] == pytest.approx(0.70e8 / 1.14e8)
    assert pf["f5"] == pytest.approx((0.70e8 - 0.37e8) / 0.37e8 * 100)
    # 后建板型（002420-11-19 缩微）：首帧 0.02 亿 → 冲 1.86 亿
    pf2 = _peak_frame_features([0.02e8, 1.86e8, 1.60e8, 1.62e8], {"09:15": 0.01e8, "09:26": 0.11e8})
    assert pf2["f1"] == pytest.approx(0.02e8 / 1.86e8 * 100)   # ≈1% 后建板指纹
    # 帧缺 → 全 None 不伪装
    assert all(v is None for v in _peak_frame_features([], {}).values())
    # 行注入：派生行含 peakFrame 字段（f1 首帧占比可算：_doc() 首帧委买 7e6/峰 9e6）
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(_doc(), _mbl_rows()), "2026-11-17")
    assert state["state"] == "ok"
    r = rows["605255"]
    assert set(r["peakFrame"]) == {"f1", "f2", "f3", "f4", "f5"}
    assert r["peakFrame"]["f1"] == pytest.approx(7.0e6 / 9.0e6 * 100)


# ── 日终冻结派生档读穿缓存（2026-11-23 用户裁决：9:25 后刷新读冻结档，
#    免逐 tick 拼接现算；派生算法单源不动，frozen=缓存投影非第二事实源）──

class _BrokenFrozenColl(_Coll):
    """冻结档写故障注入（fail-visible 验证）。"""
    def replace_one(self, q, doc, upsert=False):
        raise RuntimeError("mongo down")


class _BrokenFrozenDb(FakeSeriesDb):
    def __getitem__(self, name):
        if name == "kpl_auction_trial_frozen":
            return _BrokenFrozenColl(self, name)
        return super().__getitem__(name)


def test_load_trial_rows_freeze_readthrough(monkeypatch):
    """历史日首读派生+冻结，再读直取冻结档不再派生（tick 压缩后读不受影响）。"""
    monkeypatch.setattr(M, "_shanghai_now",
                        lambda: _dt.datetime(2026, 11, 23, 10, 0, tzinfo=_TZ))
    db = FakeSeriesDb(_doc(), _mbl_rows())
    rows, meta = M.load_trial_rows(db, "2026-11-17")
    assert rows and meta.get("frozen") is True          # 派生照旧 + 冻结成功披露
    fdoc = db["kpl_auction_trial_frozen"].find_one({"_id": "2026-11-17"})
    assert fdoc and fdoc["tick_n_at_freeze"] == 3 and fdoc["schema"] == M._FROZEN_SCHEMA
    calls = []
    orig = M.derive_trial_rows_from_series
    monkeypatch.setattr(M, "derive_trial_rows_from_series",
                        lambda d, dt: calls.append(1) or ({}, {}))
    rows2, meta2 = M.load_trial_rows(db, "2026-11-17")
    assert not calls                                    # 不再触碰 tick 派生
    assert rows2 == rows
    assert meta2["state"] == "frozen" and meta2["source"] == "kpl_auction_trial_frozen"
    assert meta2["tickNAtFreeze"] == 3 and "open0925N" in meta2   # provenance + leaders 消费字段保留


def test_load_trial_rows_live_window_no_freeze(monkeypatch):
    """当日窗口未闭合（09:35 前）不冻结：每次读实时派生（09:25-09:35 定格期值仍新鲜）。"""
    monkeypatch.setattr(M, "_shanghai_now",
                        lambda: _dt.datetime(2026, 11, 17, 9, 20, tzinfo=_TZ))
    # 终值档在场才冻结（_freeze_due 输入闭合门，WIP 合同）
    db = FakeSeriesDb(_doc(), _mbl_rows(),
                      matched={"605255": {"pct": 6.0, "price": 10.6}})
    rows, meta = M.load_trial_rows(db, "2026-11-17")
    assert rows and "frozen" not in meta and "freezeError" not in meta
    assert db["kpl_auction_trial_frozen"].find_one({"_id": "2026-11-17"}) is None
    # 09:35 后同日再读 → 冻结
    monkeypatch.setattr(M, "_shanghai_now",
                        lambda: _dt.datetime(2026, 11, 17, 9, 36, tzinfo=_TZ))
    rows2, meta2 = M.load_trial_rows(db, "2026-11-17")
    assert rows2 and meta2.get("frozen") is True


def test_load_trial_rows_freeze_write_failure_fail_visible(monkeypatch):
    """冻结写失败：派生结果照常返回，freezeError 结构化留痕（fail-visible，
    不阻断不伪装）；下次读重试派生。"""
    monkeypatch.setattr(M, "_shanghai_now",
                        lambda: _dt.datetime(2026, 11, 23, 10, 0, tzinfo=_TZ))
    db = _BrokenFrozenDb(_doc(), _mbl_rows())
    rows, meta = M.load_trial_rows(db, "2026-11-17")
    assert rows and meta.get("freezeError") == "RuntimeError"


def test_load_trial_rows_freeze_after_stream_quiet(monkeypatch):
    """当日冻结门=推送流静默（2026-11-23 用户裁决：9:25 后即冻结，不等 09:35）：
    09:25:30 地板前/流活跃不冻结；静默 ≥15s 秒级冻结。"""
    now = _dt.datetime(2026, 11, 17, 9, 25, 45, tzinfo=_TZ)
    monkeypatch.setattr(M, "_shanghai_now", lambda: now)
    # 终值档在场才冻结（_freeze_due 输入闭合门，WIP 合同）
    db = FakeSeriesDb(_doc(), _mbl_rows(),
                      matched={"605255": {"pct": 6.0, "price": 10.6}})
    # 09:25:45 且流活跃（末帧 5s 前）→ 不冻结（等终值帧落档窗口）
    db["kpl_bidding_series"].update_one(
        {"_id": "2026-11-17"}, {"$set": {"last_ts": now.timestamp() - 5}})
    rows, meta = M.load_trial_rows(db, "2026-11-17")
    assert rows and "frozen" not in meta
    assert db["kpl_auction_trial_frozen"].find_one({"_id": "2026-11-17"}) is None
    # 地板前（09:25:20）即使静默也不冻结
    monkeypatch.setattr(M, "_shanghai_now",
                        lambda: _dt.datetime(2026, 11, 17, 9, 25, 20, tzinfo=_TZ))
    db["kpl_bidding_series"].update_one(
        {"_id": "2026-11-17"}, {"$set": {"last_ts": now.timestamp() - 20}})
    _, meta_early = M.load_trial_rows(db, "2026-11-17")
    assert "frozen" not in meta_early
    # 静默 ≥15s（末帧 20s 前）→ 冻结（09:25 后秒级）
    monkeypatch.setattr(M, "_shanghai_now", lambda: now)
    rows2, meta2 = M.load_trial_rows(db, "2026-11-17")
    assert rows2 and meta2.get("frozen") is True
