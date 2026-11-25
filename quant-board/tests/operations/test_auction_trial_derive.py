# -*- coding: utf-8 -*-
"""试盘字段自建派生测试（kpl_bidding_series → 试盘语义行）。

锚点：11-13 真值 605255 last_amount=8980000 == MBL col4（委买额同语义）；
roster 消费字段 = jj_percent/first_amount/last_amount/max_amount（posture）/
jj_amount（board_amt），pre_percent=None → 分母=代码口径 limit（与 WzsLinker
昨涨停行 pre_percent=limit 数学等价）。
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
    # 终值语义（2026-11-19 裁决②）：jj_percent=Type=7→TDX 应急；本 fixture 无
    # matched/open_pct → 如实 None（不回退末帧）；jj_amount/jj_turnover 接投影层
    # （无公布锚→series 窗内虚拟观测；换手缺市值→None+no_float_cap）
    assert r["jj_percent"] is None and r["jjSource"] is None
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
    # NaN 污染首帧 bidding_pct → pct0915=None（不伪装 0）；终值无源 jj_percent=None
    assert rows["605255"]["pct0915"] is None
    assert rows["605255"]["jj_percent"] is None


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
    # jj_percent 不再回退 bid（终值链=Type=7→TDX）；无源→None
    assert r["jj_percent"] is None and r["jjSource"] is None


def test_derive_jj_frozen_partial_fallback():
    """冻结值逐字段不连坐：pct 在（mbl_frozen）/amount 缺 → 投影窗内虚拟观测
    兜底（series_virtual，无公布锚 fixture 形态），pct 链不受影响。"""
    mbl = _mbl_rows()
    mbl["605255"]["bidding_pct"] = 5.5
    rows, _ = M.derive_trial_rows_from_series(
        FakeSeriesDb(_doc(), mbl), "2026-11-17")
    r = rows["605255"]
    assert r["jj_percent"] is None and r["jjSource"] is None  # MBL 不再入 jj 链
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


def test_derive_equivalence_row_basis_math():
    """row_basis 等价性（2026-11-20 晚旧判据退役后保留的存续部分）：WzsLinker 昨涨停行
    preseal=True ≡ 派生行 preseal=False（分母同为 limit；历史口径 docs 评估文档 §2.1）。"""
    from backend.analysis.hotlist import auction_strength as AS
    wzs = {"code": "605255", "pre_percent": 10.0}
    wzs.update(AS.row_basis("605255", wzs))
    drv = {"code": "605255", "pre_percent": None}
    drv.update(AS.row_basis("605255", drv))
    assert wzs["preseal"] is True and drv["preseal"] is False
    assert wzs["limit"] == drv["limit"] == 10.0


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
    assert r["jj_percent"] is None  # 终值无源（末帧不再入 jj 链）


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
    """单主链（2026-11-20 用户裁决）：MBL 终值缺 → 开盘涨幅列如实缺席
    （TDX 应急退役，不回退 MBL/bid/末帧观测）；jj 链同源缺席（jjSource=None）。"""
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(_doc(), _mbl_rows()), "2026-11-17")
    assert state["open0925N"] == 0 and state["open0925MissingN"] == 1
    assert "open0925TdxN" not in state, "TDX 计数器随应急链退役删除"
    assert rows["605255"]["jjSource"] is None
    assert rows["605255"]["pct0925"] is None and rows["605255"]["p0925"] is None
    assert rows["605255"]["open0925Src"] is None


def test_derive_open0925_legacy_open_pct_field_ignored():
    """单主链回归：历史残留 open_pct 字段（TDX 应急退役前落库）不再被消费——
    即使带值，MBL 终值缺=缺席（字段已归档 $unset，代码双保险不读）。"""
    doc = _doc()
    doc["open_pct"] = {"605255": {"price": 4.40, "pct": 0.0, "src": "tdx_bar"}}
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(doc, _mbl_rows()), "2026-11-17")
    r = rows["605255"]
    assert r["pct0925"] is None and r["p0925"] is None
    assert r["open0925Src"] is None and r["jjSource"] is None
    assert state["open0925N"] == 0 and state["open0925MissingN"] == 1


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


# ── 竞价形态原料（2026-11-20 晚用户裁决 absorb 判据）──


def _absorb_doc():
    """002771 真视通 11-20 承接型缩微样板：涨停竞价 → 09:24:05 首破涨停幅
    （打开）→ 委买不撤反增 → 竞价额末段爆量 → 撮合 +1.04。
    2026-11-21 形态全集：委买增量忠实锚点额委同向齐增（真 002771 amtTail/
    zlTailGain=2.58）——09:22 委买 4.2e7→末帧 6.9e7 增 2.7e7，比值 6.6/2.7=2.44
    贴近正例锚（washRatio 披露语义；原夹具增 1.0e7 比值 6.6 属额独涨形态）。"""
    t0 = _dt.datetime(2026, 11, 17, 9, 19, tzinfo=_TZ).timestamp()
    return {"_id": "2026-11-17", "ticks": [
        _tick(t0, [{"s": "605999", "bidding_pct": 10.01, "bidding_amount": 2.9e7,
                    "zt_buy_amount": 5.2e7}]),                                     # 09:19:00
        _tick(t0 + 180, [{"s": "605999", "bidding_pct": 10.01, "bidding_amount": 4.8e7,
                          "zt_buy_amount": 4.2e7}]),                               # 09:22:00
        _tick(t0 + 305, [{"s": "605999", "bidding_pct": 9.87, "bidding_amount": 5.3e7,
                          "zt_buy_amount": 4.7e7}]),                               # 09:24:05 首破
        _tick(t0 + 360, [{"s": "605999", "bidding_pct": 2.99, "bidding_amount": 1.14e8,
                          "zt_buy_amount": 6.9e7}]),                               # 09:25:00
    ]}


def test_derive_absorb_inputs(monkeypatch):
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(_absorb_doc(), {"605999": {"code": "605999", "plate": "国产算力"}},
                     matched={"605999": {"pct": 1.04, "price": 14.53,
                                         "amount": 1.14e8, "turnover": 4.59}}), "2026-11-17")
    r = rows["605999"]
    assert r["maxBidPct"] == 10.01
    assert r["openTs"] == "09:24:05" and r["openZlAmount"] == 4.7e7
    # head=09:19→09:22 增 1.9e7；tail=09:22→末帧 增 6.6e7 → 3.47 倍
    assert r["amtAccel"] == (1.14e8 - 4.8e7) / (4.8e7 - 2.9e7)
    assert r["amtTail"] == 1.14e8 - 4.8e7
    # strength 判定（单源）：dd=(4.7e7-6.9e7)负→0≤10 + acc 3.47≥2 + 1.04>-2
    # + washRatio 6.6e7/2.7e7=2.44 披露（贴近正例锚 2.58）→ absorb
    from backend.analysis.hotlist.auction_strength import form_tag, row_basis
    rr = {**r, **row_basis("605999", r)}
    assert rr["formTag"] if False else form_tag(rr) == "absorb"


def test_derive_flee_inputs_no_break():
    """600156-11-20 撤退型缩微：竞价锁死 10% 从未跌破 + 委买 8.6e7→1.8e7 撤 79%
    + 竞价额全 0（无承接）→ openTs=None（撮合瞬间打开）→ 全窗 dd → flee。"""
    t0 = _dt.datetime(2026, 11, 17, 9, 15, 3, tzinfo=_TZ).timestamp()
    doc = {"_id": "2026-11-17", "ticks": [
        _tick(t0, [{"s": "605998", "bidding_pct": 10.0, "bidding_amount": 0.0,
                    "zt_buy_amount": 8.6e7}]),
        _tick(t0 + 120, [{"s": "605998", "bidding_pct": 10.0, "bidding_amount": 0.0,
                          "zt_buy_amount": 3.8e7}]),                               # 09:17
        _tick(t0 + 253, [{"s": "605998", "bidding_pct": 10.0, "bidding_amount": 0.0,
                          "zt_buy_amount": 1.8e7}]),                               # 09:19:16 断流
    ]}
    rows, _ = M.derive_trial_rows_from_series(
        FakeSeriesDb(doc, {"605998": {"code": "605998", "plate": "化工"}},
                     matched={"605998": {"pct": -8.2, "price": 8.17,
                                         "amount": None, "turnover": None}}), "2026-11-17")
    r = rows["605998"]
    assert r["openTs"] is None and r["openZlAmount"] is None
    assert r["maxBidPct"] == 10.0 and r["amtAccel"] is None   # head=0 不伪装倍数
    from backend.analysis.hotlist.auction_strength import form_tag, row_basis
    rr = {**r, **row_basis("605998", r)}
    assert form_tag(rr) == "flee"


def test_open_event_unit():
    f = M._open_event
    assert f({"09:24:05": 9.87, "09:23:00": 10.01}, {"09:24:05": 4.7e7}, 10.0) == ("09:24:05", 4.7e7)
    assert f({"09:23:00": 10.01}, {}, 10.0) == (None, None)          # 全程未破
    # 打开=曾涨停之后的首破：首帧即低于涨停、拉升封板再破 → openTs 记封板后首破
    #（非首帧；从未封板 → (None,None)，与 form_tag 层 maxBidPct 曾涨停判据一致）
    assert f({"09:16:10": 9.5, "09:18:00": 10.01, "09:24:00": 9.8},
             {"09:24:00": 1e7}, 10.0) == ("09:24:00", 1e7)
    assert f({"09:15:00": 7.0, "09:19:00": 10.01, "09:24:05": 9.87},
             {"09:24:05": 4.7e7}, 10.0) == ("09:24:05", 4.7e7)
    # ST 5cm 探测盲区：lim=10 下 pct 5.1 从未达 floor → 从未封板 → (None,None)
    #（form_tag 层 maxBidPct(5.1)<lim×0.99 同判 None，两层一致，derive 不猜 ST）
    assert f({"09:20:00": 5.1}, {"09:20:00": 1e7}, 10.0) == (None, None)


def test_amt_accel_unit():
    f = M._amt_accel_ratio
    assert f({"09:19:00": 2.9e7, "09:22:00": 4.8e7, "09:24:00": 1.14e8}) == (
        (1.14e8 - 4.8e7) / 1.9e7, 6.6e7)
    assert f({"09:19:00": 0.0, "09:22:00": 0.0, "09:24:00": 0.0}) == (None, 0.0)  # 无承接
    assert f({"09:22:00": 5e7}) == (None, None)                                    # 帧缺
    assert f({"09:19:00": 3e7, "09:22:00": 2e7, "09:24:00": 9e7}) == (None, 7e7)   # head<0


# ── 骗炮形态守卫原料（2026-11-21 用户裁决形态全集阶段 1）──


def test_zl_max_drawdown_unit():
    f = M._zl_max_drawdown
    # 002420 两段结构缩微：5.95 亿峰值 → 阴撤 5.56 亿 → 瞬撤 3300 万（mdd≈94.5）
    seq = {"09:15:14": 5.95e8, "09:18:00": 5.56e8, "09:20:00": 3.3e7, "09:24:00": 3.35e7}
    assert abs(f(seq) - (5.95e8 - 3.3e7) / 5.95e8 * 100) < 1e-9
    # 撤了再挂锯齿：端点撤幅小（末帧≈峰值）但峰→谷大回撤（saw 披露原料）
    assert f({"09:16:00": 1e8, "09:18:00": 2e7, "09:22:00": 9.5e7}) == 80.0
    assert f({"09:16:00": 1e8, "09:22:00": 1.2e8}) == 0.0   # 单边加单无回撤
    assert f({}) is None                                     # 空时间线不伪装
    assert f({"09:16:00": 0.0}) is None                      # 峰值≤0 不可判


def test_zl_tail_gain_unit():
    f = M._zl_tail_gain
    # 002771 型：09:22 委买 4.2e7 → 末帧 6.9e7 增 2.7e7（对倒比值分母）
    assert f({"09:19:00": 5.2e7, "09:22:00": 4.2e7, "09:25:00": 6.9e7}) == 2.7e7
    # ≤0 保留原值不伪装（委买不增=卖压主导语义，strength washRatio 披露）
    assert f({"09:22:00": 5e7, "09:25:00": 4e7}) == -1e7
    assert f({"09:22:00": 5e7, "09:25:00": 5e7}) == 0.0
    assert f({"09:16:00": 5e7}) is None                      # 末帧≤09:22 末段窗无观测
    assert f({"09:23:00": 5e7}) is None                      # 09:22 前无帧不配对
    assert f({}) is None


def test_pct_tail_delta_unit():
    f = M._pct_tail_delta
    # 002771 实录缩微：09:23 仍涨停 10.01 → 09:24:05 打开 → 末帧 1.04（-8.97，
    # 打开落差主导——正例锚最负，披露不硬判的统计依据）
    seq = {"09:23:01": 10.01, "09:24:05": 9.87, "09:25:00": 1.04}
    assert abs(f(seq) - (1.04 - 10.01)) < 1e-9
    assert f({"09:23:00": 5.0, "09:24:30": 6.2}) == pytest.approx(1.2)  # 末段回升正差
    assert f({"09:22:00": 10.0}) is None                     # 09:23 后无帧→None
    assert f({}) is None
    assert f({"09:24:00": 7.0}) == 0.0                       # 单帧首尾同值=真 0


def test_derive_guard_inputs_saw_slope_wash():
    """锯齿/阴跌/对倒原料逐股聚合 + state 计数（缺帧 None 不伪装）。"""
    t0 = _dt.datetime(2026, 11, 17, 9, 15, tzinfo=_TZ).timestamp()

    def ts(hm):
        h, m, s = (int(x) for x in hm.split(":"))
        return _dt.datetime(2026, 11, 17, h, m, s, tzinfo=_TZ).timestamp()

    doc = {"_id": "2026-11-17", "ticks": [
        # 605997 锯齿型：峰 1e8 → 谷 2e7 → 挂回 9.5e7（端点小撤幅，mdd=80）
        _tick(ts("09:16:00"), [{"s": "605997", "bidding_pct": 10.01,
                                "bidding_amount": 1e7, "zt_buy_amount": 1e8}]),
        _tick(ts("09:18:00"), [{"s": "605997", "bidding_pct": 10.01,
                                "bidding_amount": 2e7, "zt_buy_amount": 2e7}]),
        _tick(ts("09:22:00"), [{"s": "605997", "bidding_pct": 10.01,
                                "bidding_amount": 3e7, "zt_buy_amount": 4e7}]),
        _tick(ts("09:23:30"), [{"s": "605997", "bidding_pct": 9.0,
                                "bidding_amount": 4e7, "zt_buy_amount": 9.5e7}]),
        _tick(ts("09:25:00"), [{"s": "605997", "bidding_pct": 8.0,
                                "bidding_amount": 5e7, "zt_buy_amount": 9.5e7}]),
        # 605996 缺帧型：仅 09:22 前一帧（09:23 后无 pct 帧、无 09:22 锚）
        _tick(ts("09:16:00"), [{"s": "605996", "bidding_pct": 10.01,
                                "bidding_amount": 1e7, "zt_buy_amount": 5e7}]),
    ]}
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(doc, {"605997": {"plate": "机器人"}, "605996": {"plate": "机器人"}}),
        "2026-11-17")
    r = rows["605997"]
    assert r["zlMaxDrawdown"] == 80.0
    assert r["zlTailGain"] == 9.5e7 - 4e7          # 09:22→末帧增量
    assert r["pctTailDelta"] == 8.0 - 9.0          # 09:23:30 首帧→末帧（阴跌 -1）
    r2 = rows["605996"]
    assert r2["zlMaxDrawdown"] == 0.0              # 单帧无回撤=真 0
    assert r2["zlTailGain"] is None                # 09:22 前无锚帧不配对
    assert r2["pctTailDelta"] is None              # 09:23 后无帧
    assert state["zlTimelineN"] == 2 and state["zlTailGainN"] == 1
    assert state["pctTailN"] == 1


def test_derive_guard_inputs_historical_none():
    """历史日形态（11-19 前 bidding_amount 未启用）：amtAccel/amtTail=None，
    zl/pct 时间线在场仍可算（washRatio 披露原料；硬判守卫仅 thin 用既有字段）。"""
    rows, state = M.derive_trial_rows_from_series(
        FakeSeriesDb(_doc(), _mbl_rows()), "2026-11-17")
    r = rows["605255"]
    assert r["amtAccel"] is None                   # _doc 无 09:19/09:22 锚帧
    assert "zlMaxDrawdown" in r and "zlTailGain" in r and "pctTailDelta" in r


# ── 纯排单指纹 / pctGap / 打开后回抽原料（2026-11-21 五样本登记候选 7/8/9）──


def test_amt_all_zero_unit():
    f = M._amt_all_zero
    assert f({}) is None                                   # 无帧（历史日未启用）不硬判
    assert f({"09:16:00": None}) is None                   # 仅缺值帧
    assert f({"09:16:00": 0.0, "09:17:00": 0.0}) is True   # 全 0=排单表演指纹
    assert f({"09:16:00": 0.0, "09:17:00": 5e5}) is False  # 涨停价有成交


def test_pct_low_after_open_unit():
    f = M._pct_low_after_open
    seq = {"09:19:00": 10.01, "09:24:05": 9.87, "09:24:42": 1.07, "09:25:05": 2.55}
    assert f(seq, "09:24:05") == 1.07   # 打开后最低（002579 型二次崩塌）
    assert f(seq, "09:26:00") is None   # 打开时刻晚于全部帧
    assert f(seq, None) is None         # 未打开
    assert f({}, "09:20:00") is None    # 无帧


def test_amt_all_zero_and_pct_gap_fields():
    """五样本登记候选 8/9 行级披露：amtAllZero（竞价额全 0=纯排单指纹）+
    pctLastTick/pctGap（掉池股末帧撑价 vs 撮合终值落差）；pct0925 缺 →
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
    assert r["amtAllZero"] is True
    assert r["pctLastTick"] == 10.0
    assert r["pctGap"] == pytest.approx(10.0 - (-8.2))    # 末帧撑价假象 18.2pp
    assert state["amtAllZeroN"] == 1
    # 撮合终值缺（无 matched）→ pctGap None；pctLastTick 仍在
    rows2, _ = M.derive_trial_rows_from_series(FakeSeriesDb(doc, mbl), "2026-11-17")
    assert rows2["605997"]["pctGap"] is None
    assert rows2["605997"]["pctLastTick"] == 10.0
    # 有成交（absorb 夹具）→ amtAllZero=False，不进纯排单计数
    rows3, state3 = M.derive_trial_rows_from_series(
        FakeSeriesDb(_absorb_doc(), {"605999": {"code": "605999", "plate": "国产算力"}},
                     matched={"605999": {"pct": 1.04, "price": 14.53,
                                         "amount": 1.14e8, "turnover": 4.59}}),
        "2026-11-17")
    assert rows3["605999"]["amtAllZero"] is False
    assert state3["amtAllZeroN"] == 0


def test_diagnosis_variant_row_002579():
    """诊断脚本变体行（002579-11-20 缩微）：打开后最低 1.07（二次崩塌）→
    末帧 2.55 回抽 rebound=+1.48；对照 pctTailDelta=+1.48 被撮合回抽污染的
    失真——两变体同值但语义相反（rebound 用打开后最低点，ptd 用 09:23 端点）。"""
    from backend.operations.diagnose_auction_disclosure_variants import variant_row
    r = {"code": "002579", "bk_name": "PCB", "openTs": "09:16:20",
         "pctLastTick": 2.55, "pctTailDelta": 1.479, "amtAccel": None,
         "amtTail": 3.764e7, "amtAllZero": False, "pct0925": 2.55,
         "pctGap": 0.0, "zlMaxDrawdown": 96.3, "formTag": None}
    pct_tl = {"09:15:03": 10.02, "09:17:26": 3.70, "09:24:42": 1.07, "09:25:05": 2.55}
    v = variant_row(r, pct_tl)
    assert v["pctLowAfterOpen"] == 1.07
    assert v["rebound"] == pytest.approx(2.55 - 1.07)
    # 002077 对照：无回抽（最低=末帧）→ rebound=0
    r2 = {"code": "002077", "bk_name": "先进封装", "openTs": "09:18:30",
          "pctLastTick": 4.13, "pctTailDelta": None, "amtAccel": None,
          "amtTail": 0.0, "amtAllZero": False, "pct0925": -2.48,
          "pctGap": 6.61, "zlMaxDrawdown": 95.4, "formTag": None}
    pct_tl2 = {"09:19:00": 5.78, "09:19:57": 4.13}
    v2 = variant_row(r2, pct_tl2)
    assert v2["pctLowAfterOpen"] == 4.13 and v2["rebound"] == 0.0


def test_pct_rebound_field():
    """兜底判据原料（2026-11-21 用户裁决，002579 一进二锚）：行级
    pctRebound=末帧 tick pct−打开事件后 pct 最低点；002579 缩微：打开
    09:16:20 → 最低 1.07（二次崩塌）→ 末帧 2.55 → rebound=1.48；002077 缩微
    （最低=末帧无回抽）→ 0.0；未打开 → None。"""
    t0 = _dt.datetime(2026, 11, 17, 9, 15, 3, tzinfo=_TZ).timestamp()
    doc = {"_id": "2026-11-17", "ticks": [
        _tick(t0, [{"s": "605996", "bidding_pct": 10.02, "bidding_amount": 1.2e7,
                    "zt_buy_amount": 1.4e7}]),                                # 09:15:03
        _tick(t0 + 80, [{"s": "605996", "bidding_pct": 9.86, "bidding_amount": 1.1e7,
                         "zt_buy_amount": 1.1e7}]),                           # 09:16:23 打开
        _tick(t0 + 145, [{"s": "605996", "bidding_pct": 3.70, "bidding_amount": 6e6,
                          "zt_buy_amount": 6e6}]),                            # 09:17:28 阴跌
        _tick(t0 + 200, [{"s": "605996", "bidding_pct": 6.41, "bidding_amount": 9.8e6,
                          "zt_buy_amount": 9.8e6}]),                          # 09:18:23 回抽
        _tick(t0 + 240, [{"s": "605996", "bidding_pct": 1.07, "bidding_amount": 2.0e7,
                          "zt_buy_amount": 8e6}]),                            # 09:19:03 二次崩塌（最低）
        _tick(t0 + 300, [{"s": "605996", "bidding_pct": 2.55, "bidding_amount": 4.7e7,
                          "zt_buy_amount": 1e7}]),                            # 09:20:03 末帧（回抽）
    ]}
    rows, _ = M.derive_trial_rows_from_series(
        FakeSeriesDb(doc, {"605996": {"code": "605996", "plate": "PCB"}},
                     matched={"605996": {"pct": 2.55, "price": 12.48,
                                         "amount": 4.7e7, "turnover": 0.9}}),
        "2026-11-17")
    r = rows["605996"]
    assert r["openTs"] == "09:16:23"
    assert r["pctLastTick"] == 2.55 and r["pctRebound"] == pytest.approx(2.55 - 1.07)
    # 未打开 → pctRebound None（flee 主门夹具 605998 型无打开事件）
    rows2, _ = M.derive_trial_rows_from_series(
        FakeSeriesDb({"_id": "2026-11-17", "ticks": [
            _tick(t0, [{"s": "605995", "bidding_pct": 10.0, "bidding_amount": 0.0,
                        "zt_buy_amount": 5e7}])]},
            {"605995": {"code": "605995", "plate": "化工"}},
            matched={"605995": {"pct": -8.2, "price": 8.17,
                                "amount": None, "turnover": None}}), "2026-11-17")
    assert rows2["605995"]["pctRebound"] is None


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
    db = FakeSeriesDb(_doc(), _mbl_rows())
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
    db = FakeSeriesDb(_doc(), _mbl_rows())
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
