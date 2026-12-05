# -*- coding: utf-8 -*-
"""竞价三字段单一投影层测试（2026-11-19 用户裁决彻底版）。

fixture = 今日实档切片回放（tests/operations/fixtures/auction_trio_20261119.json，
只读勘察生成：bid_items 299 + mbl 8 帧 + 冻结 89 + series 关键帧压缩 + 15 labels doc）。
锚点（计划 §1/§2 实证）：600410 掉池 col10=124381050@09:23:23 / 派生换手 0.6132；
603030 公布 26669214/1.07/11109148；002685 公布 420443307/5.86/-8183651。
实施轮实证修正（见计划实施偏差记录）：census 净额缺位=218（非计划预期 36——
136 只深市掉池股虚拟额非零但净额未公布 + 34 沪市/早退 + 47 series-only + 002729
公布帧掉池）；留池真 0=40 保留；陈旧页（300857 终帧回放早退虚拟值）由 mbl 公布帧
优先 + series 公布后帧对拍剔除。零 jev 零外呼（AGENTS §1.2-7）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.operations import auction_bidding_facts as M
from tests.series_fake import FakeSeriesCol, seed_series, seed_series_legacy

DATE = "2026-11-19"
FIXTURE = Path(__file__).parent / "fixtures" / "auction_trio_20261119.json"


def _col_for(name, v):
    """kpl_bidding_series 2026-11-19 逐 tick 文档化：旧嵌入 fixture 适配新形态。"""
    if name == "kpl_bidding_series":
        return seed_series_legacy(FakeSeriesCol(), v)
    return FakeCol(doc=v)


class FakeCol:
    def __init__(self, doc=None, docs=None):
        self.doc = doc
        self.docs = {str(d["_id"]): dict(d) for d in (docs or [])}
        self.updates = []

    @staticmethod
    def _flt_ok(d, flt):
        """等值 + $exists 筛选（重建入口并发「首次」判据所需的最小查询面）。"""
        for k, v in (flt or {}).items():
            if isinstance(v, dict) and set(v) == {"$exists"}:
                if (k in d) != bool(v["$exists"]):
                    return False
            elif d.get(k) != v:
                return False
        return True

    def find_one(self, q=None, projection=None):
        if self.doc is not None:
            return json.loads(json.dumps(self.doc))
        for d in self.docs.values():
            if all(d.get(k) == v for k, v in (q or {}).items()):
                return json.loads(json.dumps(d))
        return None

    def find(self, q=None, projection=None):
        out = []
        for d in self.docs.values():
            if all(d.get(k) == v for k, v in (q or {}).items()):
                out.append(json.loads(json.dumps(d)))
        return out

    def update_one(self, flt, update, upsert=False):
        self.updates.append((flt, update))
        cur = self.docs.get(flt["_id"])
        if cur is not None and not self._flt_ok(cur, flt):
            return type("UpdRes", (), {"matched_count": 0})()
        d = self.docs.setdefault(flt["_id"], {"_id": flt["_id"]})
        d.update(update.get("$set") or {})
        return type("UpdRes", (), {"matched_count": 1})()


class FakeDb:
    def __init__(self, cols=None):
        self.cols = cols or {}
        self.raises = set()

    def __getitem__(self, name):
        if name in self.raises:
            class Boom:
                def find_one(self, *a, **k):
                    raise RuntimeError("read_failed_simulated")

                def find(self, *a, **k):
                    raise RuntimeError("read_failed_simulated")
            return Boom()
        return self.cols.setdefault(name, FakeCol())


@pytest.fixture(scope="module")
def fx():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def real(fx):
    db = FakeDb({k: _col_for(k, v) for k, v in fx.items()
                 if k != "hotlist_jev_auction_leader_labels"})
    db.cols["hotlist_jev_auction_leader_labels"] = FakeCol(
        docs=fx["hotlist_jev_auction_leader_labels"])
    return M.resolve_bidding_trio(db, DATE)


def _mk_db(bid_items=None, frames=None, frozen=None, ticks=None, bid_ts=None,
           fetched_at="2026-11-19T09:28:17+08:00"):
    cols = {}
    if bid_items is not None:
        cols["kpl_daban_pool"] = FakeCol({"_id": DATE, "bid_ts": bid_ts,
                                          "bid_items": bid_items})
    if frames is not None:
        cols["kpl_mbl_series"] = FakeCol({"_id": DATE, "frames": frames})
    if frozen is not None:
        cols["kpl_morning_bidding_raw"] = FakeCol(
            {"_id": DATE, "fetchedAt": fetched_at, "rows": frozen})
    if ticks is not None:
        cols["kpl_bidding_series"] = seed_series(FakeSeriesCol(), DATE, ticks)
    return FakeDb(cols)


def _raw(code, net=0, tur=0, amt=0, col10=0, cap=0):
    return [code, "", "", "", "", "", net, tur, amt, 0, col10, "", cap, "", 0, 0, ""]


def _frame(hmss, rows):
    return {"ts": f"{DATE}T{hmss}+08:00", "rows": rows}


def _tick(hmss, items):
    import datetime as dt
    ts = dt.datetime.fromisoformat(f"{DATE}T{hmss}+08:00").timestamp()
    return {"ts": ts, "it": items}


def _it(code, net=0.0, tur=0.0, amt=0.0, ztb=1e6, cap=None):
    d = {"s": code, "bidding_net": net, "bidding_turnover": tur,
         "bidding_amount": amt, "zt_buy_amount": ztb}
    if cap is not None:
        d["real_float"] = cap
    return d


# ══════ 实档回放（计划 §7-1/2/4/5/10 + 实施轮实证修正）══════

def test_replay_603030_in_pool_matched(real):
    f = real["facts"]["603030"]
    assert f["trio_state"] == "in_pool_matched"
    assert f["bidding_amount"] == 26669214.0
    assert f["bidding_amount_src"] == "mbl_postmatch"
    assert f["amount_ts"] == "09:26:20"
    assert f["bidding_turnover"] == 1.07
    assert f["bidding_net"] == 11109148.0
    assert f["bidding_net_state"] == "published"


def test_replay_600410_dropped_pre_match(real):
    """计划 §7-2 期望值：额=1.24 亿观测@09:23:23、换手派生 0.6132、净额缺位。"""
    f = real["facts"]["600410"]
    assert f["trio_state"] == "dropped_pre_match"
    assert f["bidding_amount"] == 124381050.0
    assert f["bidding_amount_src"] == "mbl_col10_preexit"
    assert f["amount_ts"] == "09:23:23"
    assert f["bidding_turnover"] == 0.6132
    assert f["bidding_turnover_src"] == "derived_cap"
    assert f["float_cap"] == 20285151636.0
    assert f["bidding_net"] is None and f["bidding_net_state"] == "missing"


def test_replay_002685_negative_net_published(real):
    f = real["facts"]["002685"]
    assert f["bidding_amount"] == 420443307.0
    assert f["bidding_turnover"] == 5.86           # 公布值优先于派生
    assert f["bidding_net"] == -8183651.0          # 负额公布事实保留
    assert f["bidding_net_state"] == "published"


def test_replay_census(real):
    """实施轮实证 census（计划预期 36 被原料证伪：136 深市掉池虚拟额股净额
    未公布 + 47 series-only + 002729 边界；按投影口径断言，计划 §7-10）。"""
    c = real["census"]
    assert c["total_n"] == 346          # bid 299 ∪ series 342 ∪ mbl/frozen
    assert c["matched_n"] == 128        # 留池到公布后（last_seen ≫ 公布锚）
    assert c["preexit_n"] == 218
    assert c["virtual_n"] == 0          # 盘后日无窗内态
    assert c["net_missing_n"] == 218
    assert c["true_zero_net_n"] == 40   # 真 0 保留（39 买卖平衡 + 1 冻结 col14/15=0）
    assert c["derived_tur_n"] == 191
    assert c["no_cap_n"] == 16
    assert real["state"]["tsPub"] == "09:25:13"
    assert real["state"]["noMblSeriesDay"] is False


def test_replay_true_zero_preserved(real):
    """状态门而非值门：留池撮合后真 0 是事实（一字无对手盘 + 买卖平衡）。"""
    for c in ("600671", "600615"):      # 一字板：全日 (0,0,0)
        f = real["facts"][c]
        assert f["trio_state"] == "in_pool_matched"
        assert f["bidding_amount"] == 0.0 and f["bidding_net"] == 0.0
        assert f["bidding_net_state"] == "published"
    f = real["facts"]["002123"]         # 买卖平衡：577 帧净额恒 0，虚拟额收敛=公布额
    assert f["bidding_net"] == 0.0 and f["bidding_net_state"] == "published"
    assert f["bidding_amount"] == 512502.0
    assert "pub_values_equal_virtual" in f["reasons"]   # 不可值门区分形态披露


def test_replay_stale_page_rescued_by_mbl(fx):
    """陈旧页案（300857，12:55 实证快照注入：终帧回放 09:19:05 虚拟值
    8086800/net0；生产库持续自愈，13:08 帧已覆写为公布值——投影对两种终态
    均正确）：mbl 公布帧 101707289/27741379 权威优先 + 对拍不一致披露。"""
    db = _labels_db(fx)
    bi = next(i for i in db.cols["kpl_daban_pool"].doc["bid_items"]
              if i["stock_id"] == "300857")
    bi["bidding_amount"] = 8086800.0   # 12:55 观测陈旧终态（实证锚）
    bi["bidding_net"] = 0.0
    bi["bidding_turnover"] = 0.0
    out = M.resolve_bidding_trio(db, DATE)
    f = out["facts"]["300857"]
    assert f["bidding_amount"] == 101707289.0
    assert f["bidding_net"] == 27741379.0
    assert f["bidding_amount_src"] == "mbl_postmatch"
    assert "amount_mismatch_bid_frozen" in f["reasons"]


def test_replay_exit_at_pub_frame(real):
    """002729：恰在公布帧（09:25:13）掉池，该帧仍携带早退值 → 缺位不烘 0。"""
    f = real["facts"]["002729"]
    assert f["trio_state"] == "dropped_pre_match"
    assert "exit_at_pub_frame" in f["reasons"]
    assert f["bidding_net"] is None
    assert f["bidding_amount"] == 283176.0   # col10 掉池前观测（09:24:51）


def test_replay_early_exit_no_virtual_match(real):
    """002799/002571：早退+无虚拟撮合（col10=0）→ 三字段保守缺位（计划 §10）。"""
    for c in ("002799", "002571"):
        f = real["facts"][c]
        assert f["trio_state"] == "dropped_pre_match"
        assert f["bidding_amount"] is None
        assert f["bidding_turnover"] is None
        assert f["bidding_net"] is None


# ══════ 合成边界（状态机/派生/回退/降级）══════

def test_live_pre_match_window_net_missing():
    """实时窗内（无公布锚）：留池股 net=None 不伪 0，额=col10 虚拟、换手派生。"""
    db = _mk_db(
        bid_items=[{"stock_id": "002685", "bidding_amount": 19641609.0,
                    "bidding_net": 0.0, "bidding_turnover": 0.0,
                    "real_float": 7172168867.0, "last_seen_ts": 1.0}],
        frames=[_frame("09:15:35", [_raw("002685", col10=19641609, cap=7172168867)]),
                _frame("09:17:11", [_raw("002685", col10=23274889, cap=7172168867)])],
        ticks=[_tick("09:15:35", [_it("002685", amt=19641609.0)]),
               _tick("09:17:11", [_it("002685", amt=23274889.0)])],
        bid_ts=1.0)
    # bid last_seen 设为末帧时点（在池）
    import datetime as dt
    ts = dt.datetime.fromisoformat(f"{DATE}T09:17:11+08:00").timestamp()
    db.cols["kpl_daban_pool"].doc["bid_items"][0]["last_seen_ts"] = ts
    db.cols["kpl_daban_pool"].doc["bid_ts"] = ts
    out = M.resolve_bidding_trio(db, DATE)
    f = out["facts"]["002685"]
    assert f["trio_state"] == "in_pool_pre_match"
    assert f["bidding_amount"] == 23274889.0
    assert f["bidding_amount_src"] == "mbl_col10_virtual"
    assert f["bidding_net"] is None and f["bidding_net_state"] == "missing"
    assert f["bidding_turnover"] == round(23274889 / 7172168867 * 100, 4)
    assert out["census"]["virtual_n"] == 1 and out["census"]["net_missing_n"] == 1


def test_derived_turnover_anchors():
    """派生换手锚（计划 §2-2）：002685→5.8622≡公布 5.86；603030→1.0668≡1.07。"""
    assert M._derive_turnover(420443307, 7172168867) == 5.8622
    assert M._derive_turnover(26669214, 2499813743) == 1.0668
    assert M._derive_turnover(124381050, 20285151636) == 0.6132
    assert M._derive_turnover(None, 1e9) is None
    assert M._derive_turnover(1e6, None) is None
    assert M._derive_turnover(1e6, 0) is None


def test_no_float_cap_reason():
    """掉池股有额无市值 → 换手 None + no_float_cap（census no_cap_n）。"""
    db = _mk_db(
        bid_items=[{"stock_id": "600410", "bidding_amount": 0.0,
                    "last_seen_ts": 1.0}],
        frames=[_frame("09:15:35", [_raw("600410", col10=124381050)]),
                _frame("09:24:51", [])])
    out = M.resolve_bidding_trio(db, DATE)
    f = out["facts"]["600410"]
    assert f["bidding_amount"] == 124381050.0
    assert f["bidding_turnover"] is None
    assert "no_float_cap" in f["reasons"]
    assert out["census"]["no_cap_n"] == 1


def test_no_mbl_series_day_fallback_state_gate():
    """历史日回退（≤11-16）：>0 保留；==0 留池真 0 保留；==0 掉池 → None。"""
    import datetime as dt
    t925 = dt.datetime.fromisoformat(f"{DATE}T09:26:00+08:00").timestamp()
    t916 = dt.datetime.fromisoformat(f"{DATE}T09:16:00+08:00").timestamp()
    db = _mk_db(bid_items=[
        {"stock_id": "603030", "bidding_amount": 26669214.0, "bidding_net": 0.0,
         "bidding_turnover": 1.07, "last_seen_ts": t925, "content_ts": t925,
         "real_float": 2499813743.0},
        {"stock_id": "600410", "bidding_amount": 0.0, "bidding_net": 0.0,
         "bidding_turnover": 0.0, "last_seen_ts": t916, "content_ts": t916,
         "real_float": 20285151636.0},
        {"stock_id": "002685", "bidding_amount": 420443307.0, "bidding_net": -8183651.0,
         "bidding_turnover": 5.86, "last_seen_ts": t916, "content_ts": t916}])
    out = M.resolve_bidding_trio(db, DATE)
    assert out["state"]["noMblSeriesDay"] is True
    a = out["facts"]["603030"]   # 留池：真 0 净额保留
    assert a["trio_state"] == "no_mbl_series_day"
    assert a["bidding_net"] == 0.0 and a["bidding_net_state"] == "published"
    assert a["bidding_amount"] == 26669214.0
    b = out["facts"]["600410"]   # 掉池：零值缺位
    assert b["bidding_amount"] is None and b["bidding_net"] is None
    assert b["bidding_net_state"] == "missing"
    c = out["facts"]["002685"]   # 掉池但非 0 = 公布事实保留
    assert c["bidding_net"] == -8183651.0 and c["bidding_amount"] == 420443307.0


def test_no_mbl_series_day_no_content_ts_not_fresh():
    """旧档无 content_ts（仅 last_seen_ts）→ 不可判新鲜：0 值缺位（不回退
    last_seen_ts 冒充留池证据），非 0 公布事实照常保留，读旧档不抛错。"""
    import datetime as dt
    t925 = dt.datetime.fromisoformat(f"{DATE}T09:26:00+08:00").timestamp()
    db = _mk_db(bid_items=[
        {"stock_id": "603030", "bidding_amount": 26669214.0, "bidding_net": 0.0,
         "bidding_turnover": 1.07, "last_seen_ts": t925, "real_float": 2499813743.0},
        {"stock_id": "600410", "bidding_amount": 0.0, "bidding_net": 0.0,
         "bidding_turnover": 0.0, "last_seen_ts": t925, "real_float": 20285151636.0}])
    out = M.resolve_bidding_trio(db, DATE)
    a = out["facts"]["603030"]
    assert a["bidding_amount"] == 26669214.0   # 非 0 公布事实保留
    assert a["bidding_net"] is None            # 0 值不可证留池 → 缺位
    assert a["bidding_turnover"] == 1.07
    b = out["facts"]["600410"]
    assert b["bidding_amount"] is None and b["bidding_net"] is None \
        and b["bidding_turnover"] is None


def test_not_in_auction_pool_and_tencent_privilege_retired():
    """榜外入选股三 None；腾讯注入项与普通项同语义（2026-11-21 sup_live_only
    清退，红线 1：投影值权威，缺席优于替代源）。有投影 fact → 投影值覆写；
    无投影 fact → 原样保留。"""
    db = _mk_db(bid_items=[{"stock_id": "603030", "bidding_amount": 1.0,
                            "last_seen_ts": 1.0}])
    out = M.resolve_bidding_trio(db, DATE, codes=["999999"])
    f = out["facts"]["999999"]
    assert f["trio_state"] == "not_in_auction_pool"
    assert f["bidding_amount"] is None and f["bidding_net"] is None
    assert out["census"]["not_in_pool_n"] == 1
    # 有投影 fact（not_in_auction_pool 三 None）：腾讯实测值被投影缺位覆写，
    # 不再有 sup_live_only 特权标记与 tencent_auction src 留痕
    items = {"999999": {"source": "tencent_auction", "bidding_pct": 10.0,
                        "bidding_amount": 5e6, "bidding_turnover": 0.5,
                        "bidding_net": -1e5, "zt_buy_amount": 8e6}}
    M.apply_trio(items, out["facts"])
    it = items["999999"]
    assert it["bidding_amount"] is None and it["bidding_net"] is None
    assert it["trio_state"] == "not_in_auction_pool"
    assert it["bidding_net_state"] == "missing"
    assert "sup_live_only" not in (it.get("trio_reasons") or [])
    assert it.get("bidding_amount_src") != "tencent_auction"
    assert it["zt_buy_amount"] == 8e6   # 非三字段不碰
    # 无投影 fact：注入项原样保留（fail-visible，不伪装已投影）
    items2 = {"888888": {"source": "tencent_auction", "bidding_amount": 7e6}}
    M.apply_trio(items2, out["facts"])
    assert items2["888888"]["bidding_amount"] == 7e6


def test_read_failure_degrades_not_blocks():
    """单集合读异常 → 该源降级 + reason，其余源照常投影（§4.0）。"""
    db = _mk_db(bid_items=[{"stock_id": "603030", "bidding_amount": 26669214.0,
                            "bidding_net": 11109148.0, "bidding_turnover": 1.07,
                            "last_seen_ts": 1.0}])
    db.raises.add("kpl_mbl_series")
    out = M.resolve_bidding_trio(db, DATE)
    assert any(r.startswith("read_failed:kpl_mbl_series") for r in out["state"]["reasons"])
    f = out["facts"]["603030"]   # 无 mbl 帧 → 历史回退态，值仍可读
    assert f["bidding_amount"] == 26669214.0
    assert f["bidding_net"] == 11109148.0


def test_apply_trio_preserves_non_trio_fields(real):
    """apply_trio 只覆写三字段 + src/state；quotas/price/pct/委买额 raw 保全。"""
    item = {"stock_id": "600410", "name": "华胜天成", "bidding_pct": 9.98811,
            "bidding_amount": 0.0, "bidding_net": 0.0, "bidding_turnover": 0.0,
            "zt_buy_amount": 124802850.0, "pct": 9.99, "price": 12.3,
            "quotas": ["0"] * 28, "plate": "AI硬件"}
    M.apply_trio([item], real["facts"])
    assert item["bidding_amount"] == 124381050.0
    assert item["bidding_net"] is None
    assert item["bidding_net_state"] == "missing"
    assert item["trio_state"] == "dropped_pre_match"
    assert item["amount_ts"] == "09:23:23"
    assert item["zt_buy_amount"] == 124802850.0
    assert item["pct"] == 9.99 and item["price"] == 12.3
    assert item["quotas"] == ["0"] * 28 and item["plate"] == "AI硬件"
    assert item["bidding_pct"] == 9.98811   # 竞价涨幅 raw 不碰（早退观测语义独立）


def test_stale_bid_final_rescued_by_series_pick():
    """bid 终态陈旧 + 无 mbl 公布帧 → series 公布后首个净额非零帧对拍 rescue。"""
    import datetime as dt
    t_pub = dt.datetime.fromisoformat(f"{DATE}T09:25:13+08:00").timestamp()
    t_net = dt.datetime.fromisoformat(f"{DATE}T09:25:50+08:00").timestamp()
    t_end = dt.datetime.fromisoformat(f"{DATE}T11:29:01+08:00").timestamp()
    db = _mk_db(
        bid_items=[{"stock_id": "300857", "bidding_amount": 8086800.0,
                    "bidding_net": 0.0, "bidding_turnover": 0.0,
                    "last_seen_ts": t_end, "content_ts": t_end}],
        ticks=[_tick("09:24:36", [_it("300857", amt=39435400.0)]),
               _tick("09:25:13", [_it("300857", amt=101707289.0, tur=0.23),
                                  _it("603030", amt=26669214.0, tur=1.07)]),
               _tick("09:25:50", [_it("300857", amt=101707289.0, tur=0.23,
                                      net=27741379.0)]),
               _tick("11:29:01", [_it("300857", amt=8086800.0)])],
        bid_ts=t_end)
    out = M.resolve_bidding_trio(db, DATE)
    f = out["facts"]["300857"]
    assert f["bidding_amount"] == 101707289.0
    assert f["bidding_net"] == 27741379.0
    assert f["bidding_amount_src"] == "series_postmatch"
    assert "bid_frozen_stale_diff" in f["reasons"]


# ══════ 语料外科重建（计划 §4.8/§7-12）══════

def test_terminal_matched_pct_map_priority_sources():
    """撮合涨幅终值映射唯一构造：按 (a) 撮合档 rows → (b) supplement_rows →
    (c) runner 腾讯竞价补源 → 终值来源试盘行取首个命中；非终值来源试盘行与
    非补源 bid item 不进映射。"""
    pcts, srcs = M.terminal_matched_pct_map(
        matched_rows={"600120": {"pct": 4.9}},
        matched_sup_rows={"600198": {"pct": 2.9}},
        bid_supplement_items={"603135": {"source": "tencent_auction",
                                         "bidding_pct": 3.0},
                              "603999": {"source": "kpl_bid_lane",
                                         "bidding_pct": 9.9}},
        trial_rows={"600120": {"jj_percent": 4.9, "jjSource": "mbl_terminal"},
                    "600641": {"jj_percent": 5.14, "jjSource": "tencent_open"},
                    "600520": {"jj_percent": 9.61, "jjSource": "tencent_live"}})
    assert pcts == {"600120": 4.9, "600198": 2.9, "603135": 3.0, "600641": 5.14}
    assert srcs == {"600120": "mbl_terminal", "600198": "tencent_open",
                    "603135": "tencent_auction", "600641": "tencent_open"}
    assert "600520" not in pcts and "603999" not in pcts
    # 优先级：同码多来源取首类（rows 压过补源与试盘行）
    p2, s2 = M.terminal_matched_pct_map(
        matched_rows={"600120": {"pct": 4.9}},
        matched_sup_rows={"600120": {"pct": 4.8}},
        bid_supplement_items={"600120": {"source": "tencent_auction",
                                         "bidding_pct": 4.7}},
        trial_rows={"600120": {"jj_percent": 4.6, "jjSource": "mbl_terminal"}})
    assert p2 == {"600120": 4.9} and s2 == {"600120": "mbl_terminal"}
    assert M.terminal_matched_pct_map() == ({}, {})


def _labels_db(fx):
    db = FakeDb({k: _col_for(k, v) for k, v in fx.items()
                 if k != "hotlist_jev_auction_leader_labels"})
    db.cols["hotlist_jev_auction_leader_labels"] = FakeCol(
        docs=fx["hotlist_jev_auction_leader_labels"])
    return db


def _seed_trial_frozen(db, rows: dict) -> None:
    """冻结试盘档种子（schema=4 读穿）：终值来源行=撮合涨幅映射唯一原料。"""
    db.cols["kpl_auction_trial_frozen"] = FakeCol(doc={
        "_id": DATE, "schema": 4,
        "rows": {c: {"jj_percent": p, "jjSource": "mbl_terminal"}
                 for c, p in rows.items()}})


def _leader_codes(fx) -> list[str]:
    return [str(d.get("code"))[-6:]
            for d in fx["hotlist_jev_auction_leader_labels"]
            if d.get("docKind") == "leader" and d.get("code")]


def test_rebuild_path_b_fallback_600410(fx):
    """今日存量档（无 bidLine）路径 B：600410 行无「竞价净额」、有「竞价成交额
    1.24亿」观测串；伪 0 竞昨比（旧额 0 派生）剔除；竞价涨幅=撮合冻结值；
    其余行零漂移。"""
    db = _labels_db(fx)
    # 撮合涨幅单主链种子：600410 自身 + 同板 peer 002685 华东重机（+10.04）
    _seed_trial_frozen(db, {"600410": 2.5, "002685": 10.04})
    doc0 = next(d for d in fx["hotlist_jev_auction_leader_labels"]
                if d.get("code") == "600410")
    rep = M.rebuild_auction_bid_lines(db, DATE)
    assert rep["ok"] and rep["fallback_n"] >= 1
    col = db.cols["hotlist_jev_auction_leader_labels"]
    new = col.docs[f"{DATE}:600410"]
    bid_lines = [ln for ln in new["narrative"].split("\n") if ln.startswith("竞价（")]
    assert len(bid_lines) == 1
    ln = bid_lines[0]
    assert "竞价净额" not in ln            # 缺位整段缺席（红线 8）
    assert "竞价成交额 1.24亿" in ln       # col10 掉池前观测
    assert "竞价换手 0.61%" in ln        # 派生换手
    assert "竞价涨幅 +2.50%" in ln, "重建后竞价涨幅=撮合冻结值（非池档快照列）"
    assert "竞昨比" not in ln              # 旧 ratio 0.00% 由缺位额派生 = 伪 0 → 剔除
    assert "同板竞价对比 华东重机 +10.04% 额 4.20亿" in ln   # peers 映射值
    assert new["bidLine"] == ln
    assert new["bidLineState"]["codes"]["600410"]["net_state"] == "missing"
    assert new["rebuiltAt"] and new["rebuildReason"]
    # 其余行零漂移（逐行对照，仅六件套行替换）
    old_lines = doc0["narrative"].split("\n")
    new_lines = new["narrative"].split("\n")
    assert len(old_lines) == len(new_lines)
    diff = [(a, b) for a, b in zip(old_lines, new_lines) if a != b]
    assert len(diff) == 1 and diff[0][0].startswith("竞价（")


def test_rebuild_matched_pct_absent_no_segment(fx):
    """映射缺席 → 该股竞价涨幅段缺席（池档快照列不回退）；同板对比只出名与额。"""
    db = _labels_db(fx)
    rep = M.rebuild_auction_bid_lines(db, DATE)
    col = db.cols["hotlist_jev_auction_leader_labels"]
    new = col.docs[f"{DATE}:600410"]
    ln = next(x for x in new["narrative"].split("\n") if x.startswith("竞价（"))
    assert "竞价涨幅" not in ln, "映射缺席=段缺席，池档快照列值不出场"
    # 同板 peer（002685 华东重机，日档在）无映射 → 只出名与额
    assert "华东重机 额 4.20亿" in ln and "华东重机 +" not in ln


def test_rebuild_valid_ratio_carryover(fx):
    """留池股旧竞昨比（旧额>0 派生）原串保留（basis 离线不可恢复，零外呼）；
    映射缺席 → 竞价涨幅段缺席（池档快照列不回退）。"""
    db = _labels_db(fx)
    doc0 = next(d for d in fx["hotlist_jev_auction_leader_labels"]
                if d.get("code") == "603030")
    old_ln = next(ln for ln in doc0["narrative"].split("\n") if ln.startswith("竞价（"))
    import re
    m = re.search(r"竞昨比 ([\d.]+)%", old_ln)
    rep = M.rebuild_auction_bid_lines(db, DATE)
    new = db.cols["hotlist_jev_auction_leader_labels"].docs[f"{DATE}:603030"]
    new_ln = new["bidLine"]
    if m and float(m.group(1)) > 0:
        assert f"竞昨比 {m.group(1)}%" in new_ln
    assert "竞价净额 1110.9万" in new_ln   # 公布净额照出（11109148 → 1110.9万）
    assert "竞价涨幅" not in new_ln, "无映射不出竞价涨幅段"
    assert rep["ok"]


def test_rebuild_path_a_exact_replace_and_remove(fx):
    """路径 A：doc.bidLine 精确整行替换；投影后全缺 → 删行；answers/outcome 不碰。"""
    db = _labels_db(fx)
    col = db.cols["hotlist_jev_auction_leader_labels"]
    # 600410 档注入 bidLine（路径 A）+ answers/outcome 守卫值
    doc = col.docs[f"{DATE}:600410"]
    old_ln = next(ln for ln in doc["narrative"].split("\n") if ln.startswith("竞价（"))
    doc["bidLine"] = old_ln
    doc["answers"] = {"auction_leader_seal_today": {"choice": "mid_45_65"}}
    doc["outcomeSealedToday"] = True
    rep = M.rebuild_auction_bid_lines(db, DATE)
    new = col.docs[f"{DATE}:600410"]
    assert new["answers"] == doc["answers"]
    assert new["outcomeSealedToday"] is True
    assert new["bidLine"] != old_ln and "竞价净额" not in new["bidLine"]
    entry = next(d for d in rep["per_doc"] if d["_id"] == f"{DATE}:600410")
    assert entry["fallback"] is False and entry["action"] == "replaced"
    # 删行路径：榜外股（投影全缺）doc → new=None → 整行移除
    ghost = {"_id": f"{DATE}:999999", "tradingDate": DATE, "docKind": "leader",
             "code": "999999", "name": "榜外股", "board": "测试板",
             "boardSource": "jiuyan_action_t1",
             "narrative": f"{DATE} 交易日 · 竞价龙头盘前投喂\n待判龙头：榜外股（999999）\n"
                          "竞价（09:25 匹配价）：榜外股 竞价涨幅 +5.00%\n题材证据块：测试",
             "bidLine": "竞价（09:25 匹配价）：榜外股 竞价涨幅 +5.00%"}
    col.docs[ghost["_id"]] = ghost
    rep2 = M.rebuild_auction_bid_lines(db, DATE)
    g2 = col.docs[ghost["_id"]]
    assert "竞价（" not in g2["narrative"]
    assert g2["bidLine"] is None
    e2 = next(d for d in rep2["per_doc"] if d["_id"] == ghost["_id"])
    assert e2["action"] == "removed" and rep2["removed_n"] >= 1
    # 补源股守卫：bidSource=tencent_auction 的档 new=None 不删行（补源数值盘后
    # 不可重采，删行=丢晨间已取得事实）
    supp = {**ghost, "_id": f"{DATE}:999998", "code": "999998",
            "corpusState": {"bidSource": "tencent_auction", "bidIn": True}}
    supp["narrative"] = (f"{DATE} 交易日 · 竞价龙头盘前投喂\n待判龙头：榜外股（999998）\n"
                         "竞价（09:25 匹配价）：榜外股 竞价涨幅 +5.00%\n题材证据块：测试")
    supp["bidLine"] = "竞价（09:25 匹配价）：榜外股 竞价涨幅 +5.00%"
    col.docs[supp["_id"]] = supp
    rep3 = M.rebuild_auction_bid_lines(db, DATE)
    g3 = col.docs[supp["_id"]]
    assert "竞价（09:25 匹配价）：榜外股 竞价涨幅 +5.00%" in g3["narrative"]
    assert g3["bidLine"] == supp["bidLine"]
    e3 = next(d for d in rep3["per_doc"] if d["_id"] == supp["_id"])
    assert e3["action"] == "preserved_supplement" and rep3["preserved_supplement_n"] >= 1


def test_rebuild_supplement_item_restore_and_peers(fx):
    """补源恢复链：corpusState.bidSupplementItem 注入重建宇宙——主股行全字段
    恢复，同板 peers 从 peer doc 的补源 item 取值（序=冻结人群序）。"""
    db = _labels_db(fx)
    col = db.cols["hotlist_jev_auction_leader_labels"]
    # 两只同板档：600410（日档在）与 999997（榜外补源，数值在 corpusState）
    base = {"tradingDate": DATE, "docKind": "leader", "board": "国产算力",
            "boardSource": "jiuyan_action_t1"}
    main_doc = {**base, "_id": f"{DATE}:600410", "code": "600410", "name": "华胜天成",
                "narrative": (next(x for x in fx["hotlist_jev_auction_leader_labels"]
                                   if str(x.get("_id")).endswith("600410"))["narrative"]),
                "corpusState": {}}
    supp_doc = {**base, "_id": f"{DATE}:999997", "code": "999997", "name": "补源股",
                "narrative": (f"{DATE} 交易日 · 竞价龙头盘前投喂\n待判龙头：补源股（999997）\n"
                              "竞价（09:25 匹配价）：补源股 竞价涨幅 +2.01% 竞价成交额 498.0万\n题材证据块：测试"),
                "bidLine": "竞价（09:25 匹配价）：补源股 竞价涨幅 +2.01% 竞价成交额 498.0万",
                "corpusState": {"bidSource": "tencent_auction", "bidIn": True,
                                "bidSupplementItem": {"source": "tencent_auction",
                                                      "bidding_pct": 2.01,
                                                      "bidding_amount": 4980000.0}}}
    col.docs[main_doc["_id"]] = main_doc
    col.docs[supp_doc["_id"]] = supp_doc
    # 冻结人群序：补源股在前（冻结序重建后 peers 也应此序）
    db.cols["hotlist_jev_auction_leader_selections"] = FakeCol(doc={
        "date": DATE, "rows": [{"code": "999997", "board": "国产算力"},
                               {"code": "600410", "board": "国产算力"}]})
    rep = M.rebuild_auction_bid_lines(db, DATE)
    m2 = col.docs[main_doc["_id"]]
    ln = next(x for x in m2["narrative"].split("\n") if x.startswith("竞价（"))
    # peers 补源值恢复 + 冻结序（补源股在前）
    assert "同板竞价对比 补源股 +2.01% 额 498.0万" in ln
    s2 = col.docs[supp_doc["_id"]]
    s_ln = next(x for x in s2["narrative"].split("\n") if x.startswith("竞价（"))
    # 补源主股行全字段重建（非 preserved：数值已可恢复）
    assert s_ln == s2["bidLine"] and "竞价涨幅 +2.01%" in s_ln \
        and "竞价成交额 498.0万" in s_ln


def test_rebuild_frozen_guard_default_deny(fx):
    """冻结守卫：corpusFrozen 默认拒绝；显式授权才绕过（留痕）。"""
    db = _labels_db(fx)
    col = db.cols["hotlist_jev_auction_leader_labels"]
    col.docs[f"{DATE}:600410"]["corpusFrozen"] = True
    rep = M.rebuild_auction_bid_lines(db, DATE)
    assert rep["skipped_frozen_n"] >= 1
    e = next(d for d in rep["per_doc"] if d["_id"] == f"{DATE}:600410")
    assert e["action"] == "skipped_frozen"
    assert "rebuiltAt" not in col.docs[f"{DATE}:600410"]
    rep2 = M.rebuild_auction_bid_lines(db, DATE, authorize_frozen_bypass=True,
                                       rebuild_reason="用户授权测试")
    e2 = next(d for d in rep2["per_doc"] if d["_id"] == f"{DATE}:600410")
    assert e2["action"] == "replaced"
    assert col.docs[f"{DATE}:600410"]["rebuildReason"] == "用户授权测试"


def test_rebuild_zero_jev_zero_external(fx, monkeypatch):
    """重建零 jev（§1.2-7）：_dispatch_jev 被调即炸；重建照常完成。"""
    def _boom(*a, **k):
        raise AssertionError("rebuild 禁止 jev 调用")
    monkeypatch.setattr("backend.services.jev.jev_sentiment_compute._dispatch_jev", _boom)
    db = _labels_db(fx)
    rep = M.rebuild_auction_bid_lines(db, DATE)
    assert rep["ok"] and rep["docs_n"] == 15
    assert rep["replaced_n"] + rep["removed_n"] + rep["no_change_n"] == 15


def test_rebuild_idempotent_second_run(fx):
    """二次重建幂等：首轮后 doc 带 bidLine（路径 A），新串==旧串 → no_change。"""
    db = _labels_db(fx)
    rep1 = M.rebuild_auction_bid_lines(db, DATE)
    assert rep1["replaced_n"] > 0
    rep2 = M.rebuild_auction_bid_lines(db, DATE)
    assert rep2["replaced_n"] == 0 and rep2["removed_n"] == 0
    assert rep2["no_change_n"] == rep2["docs_n"]


def test_rebuild_first_rewrite_saves_morning_fields(fx):
    """首次改写留存晨间叙事：narrativeMorning=改写前全文、bidLineMorning=改写前
    竞价行（路径 B 前缀定位行），报告 morningSaved=true；再次真改写不覆盖。"""
    db = _labels_db(fx)
    _seed_trial_frozen(db, {"600410": 2.5})
    doc0 = next(d for d in fx["hotlist_jev_auction_leader_labels"]
                if d.get("code") == "600410")
    old_line = next(ln for ln in doc0["narrative"].split("\n")
                    if ln.startswith("竞价（"))
    rep = M.rebuild_auction_bid_lines(db, DATE)
    col = db.cols["hotlist_jev_auction_leader_labels"]
    new = col.docs[f"{DATE}:600410"]
    assert new["narrativeMorning"] == doc0["narrative"]
    assert new["bidLineMorning"] == old_line
    e = next(d for d in rep["per_doc"] if d["_id"] == f"{DATE}:600410")
    assert e["morningSaved"] is True
    # 二次真改写（映射值已变 → 行再变）：晨间两字段保持首轮留存值
    _seed_trial_frozen(db, {"600410": 3.3})
    rep2 = M.rebuild_auction_bid_lines(db, DATE)
    new2 = col.docs[f"{DATE}:600410"]
    assert new2["narrativeMorning"] == doc0["narrative"]
    assert new2["bidLineMorning"] == old_line
    assert "竞价涨幅 +3.30%" in new2["narrative"], "第二次改写照常生效"
    e2 = next(d for d in rep2["per_doc"] if d["_id"] == f"{DATE}:600410")
    assert e2["morningSaved"] is False


def test_rebuild_already_rebuilt_doc_keeps_morning_absent(fx):
    """已带重建留痕的档（有 rebuiltAt 无晨间字段）：档上叙事已非晨间原文，
    不冒充——两字段保持缺席，报告 morningSaved=false。"""
    db = _labels_db(fx)
    _seed_trial_frozen(db, {"600410": 2.5})
    col = db.cols["hotlist_jev_auction_leader_labels"]
    doc = col.docs[f"{DATE}:600410"]
    old_narrative = doc["narrative"]
    doc["rebuiltAt"] = "2026-11-19T20:54:00"
    doc["rebuildReason"] = "legacy_rebuild"
    rep = M.rebuild_auction_bid_lines(db, DATE)
    new = col.docs[f"{DATE}:600410"]
    assert "narrativeMorning" not in new and "bidLineMorning" not in new
    assert new["narrative"] != old_narrative, "改写本身照常完成"
    e = next(d for d in rep["per_doc"] if d["_id"] == f"{DATE}:600410")
    assert e["morningSaved"] is False


def test_rebuild_sector_saves_morning_fields(fx):
    """sector 档同样首次留存晨间叙事与竞价行。"""
    db = _labels_db(fx)
    _seed_trial_frozen(db, {"002916": 5.0})
    sid = f"{DATE}:board:AI硬件"
    doc0 = next(d for d in fx["hotlist_jev_auction_leader_labels"] if d["_id"] == sid)
    old_line = next(ln for ln in doc0["narrative"].split("\n")
                    if ln.startswith("竞价（"))
    rep = M.rebuild_auction_bid_lines(db, DATE)
    col = db.cols["hotlist_jev_auction_leader_labels"]
    new = col.docs[sid]
    assert new["narrativeMorning"] == doc0["narrative"]
    assert new["bidLineMorning"] == old_line
    e = next(d for d in rep["per_doc"] if d["_id"] == sid)
    assert e["morningSaved"] is True and e["docKind"] == "sector"


def test_rebuild_no_prior_line_bid_morning_none(fx):
    """旧叙事无竞价行（old_line=None）→ 首次改写 bidLineMorning=None（缺席如实
    留痕），晨间叙事仍全文留存。"""
    db = _labels_db(fx)
    _seed_trial_frozen(db, {"600410": 2.5})
    col = db.cols["hotlist_jev_auction_leader_labels"]
    doc = col.docs[f"{DATE}:600410"]
    stripped = "\n".join(ln for ln in doc["narrative"].split("\n")
                         if not ln.startswith("竞价（"))
    doc["narrative"] = stripped
    rep = M.rebuild_auction_bid_lines(db, DATE)
    new = col.docs[f"{DATE}:600410"]
    assert new["bidLineMorning"] is None
    assert new["narrativeMorning"] == stripped
    e = next(d for d in rep["per_doc"] if d["_id"] == f"{DATE}:600410")
    assert e["morningSaved"] is True and e["action"] == "inserted"


def test_rebuild_concurrent_first_miss_falls_back(fx):
    """并发首次判据：带 rebuiltAt 不在场的筛选未命中（已被并发写者重建）→
    退回不带晨间字段的普通更新，改写完成且晨间两字段不写。"""
    db = _labels_db(fx)
    _seed_trial_frozen(db, {"600410": 2.5})
    col = db.cols["hotlist_jev_auction_leader_labels"]
    real_update = col.update_one

    def racy_update(flt, update, upsert=False):
        # 模拟并发写者：带「首次」筛选的更新一律判不命中，且档上已先被写入 rebuiltAt
        if any(isinstance(v, dict) and "$exists" in v for v in (flt or {}).values()):
            col.docs[flt["_id"]]["rebuiltAt"] = "2026-11-19T21:13:00"
            return type("UpdRes", (), {"matched_count": 0})()
        return real_update(flt, update, upsert)

    col.update_one = racy_update
    rep = M.rebuild_auction_bid_lines(db, DATE)
    new = col.docs[f"{DATE}:600410"]
    assert "narrativeMorning" not in new and "bidLineMorning" not in new
    assert "竞价涨幅 +2.50%" in new["narrative"], "退回更新仍完成改写"
    e = next(d for d in rep["per_doc"] if d["_id"] == f"{DATE}:600410")
    assert e["morningSaved"] is False


# ══════ 撮合后同屏占位行兜底（2026-11-30 形态：col7/col8 双 0、col10 撮合收敛）══════

def test_postmatch_placeholder_row_col10_rescued():
    """撮合后同屏占位行（col7/col8 双 0、col10 撮合收敛>0、净额已公布）：额=col10、
    换手=派生、净额保留公布。掉池 0 是缺位非事实（状态门裁决）；锚=2026-11-30
    603236（col8=0/col10=106555515；272 行 col8>0 者与 col10 逐值全等）。"""
    frames = [
        _frame("09:23:37", [_raw("603236", col10=92580572, cap=29111282967)]),
        _frame("09:26:01", [_raw("600000", amt=5.0e7, tur=2.5),
                            _raw("603236", net=3704129, col10=106555515,
                                 cap=29111282967)]),
    ]
    facts = M.resolve_bidding_trio(_mk_db(frames=frames), DATE)["facts"]
    r = facts["603236"]
    assert r["bidding_amount"] == 106555515.0
    assert r["bidding_amount_src"] == "mbl_postmatch"
    assert r["bidding_turnover"] == round(106555515.0 / 29111282967.0 * 100, 4)
    assert r["bidding_turnover_src"] == "derived_cap"
    assert r["bidding_net"] == 3704129.0 and r["bidding_net_state"] == "published"
    assert "col8_placeholder_col10_converged" in r["reasons"]
    r0 = facts["600000"]
    assert r0["bidding_amount"] == 5.0e7 and r0["bidding_turnover"] == 2.5
    assert r0["reasons"] == []   # col8>0 公布行原值不动


def test_postmatch_true_zero_preserved():
    """col7/col8/col10 全 0 且净额 0：留池真 0 保留（状态门不翻、不烘 col10）。"""
    frames = [_frame("09:26:01", [_raw("600000", amt=5.0e7, tur=2.5, net=123),
                                  _raw("603236", col10=0, cap=29111282967)])]
    r = M.resolve_bidding_trio(_mk_db(frames=frames), DATE)["facts"]["603236"]
    assert r["bidding_amount"] == 0 and r["bidding_turnover"] == 0
    assert r["bidding_amount_src"] == "mbl_postmatch"
    assert r["reasons"] == []


def test_frozen_branch_placeholder_col10_rescued():
    """无撮合后帧日：MBL 冻结占位行（col7/col8 双 0、col10>0）同样兜底。"""
    frames = [_frame("09:23:37", [_raw("603236", col10=92580572, cap=29111282967)])]
    frozen = {"603236": {"code": "603236", "bidding_amount": 0, "bidding_turnover": 0,
                         "bidding_net": 3704129, "col10": 106555515,
                         "circulated_value": 29111282967}}
    r = M.resolve_bidding_trio(
        _mk_db(frames=frames, frozen=frozen), DATE)["facts"]["603236"]
    assert r["bidding_amount"] == 106555515.0 and r["bidding_amount_src"] == "mbl_frozen"
    assert r["bidding_turnover"] == round(106555515.0 / 29111282967.0 * 100, 4)
    assert "col8_placeholder_col10_converged" in r["reasons"]


# ══════ 页内容时刻分离（P1-5）：新鲜度判断一律 content_ts，last_seen_ts 仅留痕 ══════

def test_no_content_ts_bid_not_fresh_no_mismatch_disclosure(fx):
    """旧档 bid 成员无 content_ts → 不可判新鲜：bid 冻结值不与公布锚对拍
    （无 amount_mismatch_bid_frozen 披露），值仍取 mbl 公布帧，读旧档不抛错。"""
    fx2 = json.loads(json.dumps(fx))
    bi = next(i for i in fx2["kpl_daban_pool"]["bid_items"]
              if i["stock_id"] == "300857")
    bi["bidding_amount"] = 8086800.0   # 陈旧终态（300857 案形态）
    bi["bidding_net"] = 0.0
    bi["bidding_turnover"] = 0.0
    bi.pop("content_ts", None)         # 旧档形态：无内容时刻
    db = FakeDb({k: _col_for(k, v) for k, v in fx2.items()
                 if k != "hotlist_jev_auction_leader_labels"})
    db.cols["hotlist_jev_auction_leader_labels"] = FakeCol(
        docs=fx2["hotlist_jev_auction_leader_labels"])
    out = M.resolve_bidding_trio(db, DATE)
    f = out["facts"]["300857"]
    assert f["bidding_amount"] == 101707289.0   # 公布帧权威值不变
    assert f["bidding_amount_src"] == "mbl_postmatch"
    assert "amount_mismatch_bid_frozen" not in f["reasons"]   # 不可判新鲜 → 不对拍


def test_in_pool_wide_judgement_requires_no_bid_record(fx):
    """①支在池宽判边界：bid 有在场记录但缺 content_ts（不可判新鲜）→ 不宽判，
    trio_state=dropped_post_match；bid_ls/bid_cts 皆缺（无任何在场记录）才宽判
    in_pool_matched。"""
    fx2 = json.loads(json.dumps(fx))
    bi = next(i for i in fx2["kpl_daban_pool"]["bid_items"]
              if i["stock_id"] == "300857")
    bi.pop("content_ts", None)   # 有记录、无内容时刻 → 不可判新鲜
    db = FakeDb({k: _col_for(k, v) for k, v in fx2.items()
                 if k != "hotlist_jev_auction_leader_labels"})
    db.cols["hotlist_jev_auction_leader_labels"] = FakeCol(
        docs=fx2["hotlist_jev_auction_leader_labels"])
    out = M.resolve_bidding_trio(db, DATE)
    assert out["facts"]["300857"]["trio_state"] == "dropped_post_match"
    # 对照：完全无在场记录（成员不在 bid_items）→ 保留在池宽判
    fx3 = json.loads(json.dumps(fx))
    fx3["kpl_daban_pool"]["bid_items"] = [
        i for i in fx3["kpl_daban_pool"]["bid_items"]
        if i["stock_id"] != "300857"]
    db3 = FakeDb({k: _col_for(k, v) for k, v in fx3.items()
                  if k != "hotlist_jev_auction_leader_labels"})
    db3.cols["hotlist_jev_auction_leader_labels"] = FakeCol(
        docs=fx3["hotlist_jev_auction_leader_labels"])
    out3 = M.resolve_bidding_trio(db3, DATE)
    assert out3["facts"]["300857"]["trio_state"] == "in_pool_matched"


def test_no_content_ts_stale_bid_rescued_via_series_without_stale_diff():
    """无 content_ts 时 bid 留池证据不成立（不回退 last_seen_ts 冒充）：
    陈旧 bid 终态改经 series 公布后帧 rescue（⑤ 正值证据路径），无
    bid_frozen_stale_diff 披露，读旧档不抛错。"""
    import datetime as dt
    t_pub = dt.datetime.fromisoformat(f"{DATE}T09:25:13+08:00").timestamp()
    t_end = dt.datetime.fromisoformat(f"{DATE}T11:29:01+08:00").timestamp()
    db = _mk_db(
        bid_items=[{"stock_id": "300857", "bidding_amount": 8086800.0,
                    "bidding_net": 0.0, "bidding_turnover": 0.0,
                    "last_seen_ts": t_end}],   # 无 content_ts
        ticks=[_tick("09:24:36", [_it("300857", amt=39435400.0)]),
               _tick("09:25:13", [_it("300857", amt=101707289.0, tur=0.23),
                                  _it("603030", amt=26669214.0, tur=1.07)]),
               _tick("09:25:50", [_it("300857", amt=101707289.0, tur=0.23,
                                      net=27741379.0)]),
               _tick("11:29:01", [_it("300857", amt=8086800.0)])],
        bid_ts=t_end)
    out = M.resolve_bidding_trio(db, DATE)
    f = out["facts"]["300857"]
    assert f["bidding_amount"] == 101707289.0   # 公布后选取帧 rescue 照常
    assert f["bidding_net"] == 27741379.0
    assert f["bidding_amount_src"] == "series_postmatch"
    assert "bid_frozen_stale_diff" not in f["reasons"]   # 留池证据不成立 → 无该披露


def test_freshness_comparisons_use_content_ts_only():
    """源码守卫：新鲜度比较不得以 last_seen_ts 为基准（`bid_ls > ts_pub_amt` /
    `_hmss(bid_ls) >= _MATCH_HMSS` 全模块消失）；last_seen_ts 保留的合法用法
    =末帧在池判断（bid_final_ts 比较）与时序留痕。"""
    import inspect
    src = inspect.getsource(M)
    assert "bid_ls > ts_pub_amt" not in src
    assert "_hmss(bid_ls) >= _MATCH_HMSS" not in src
    assert 'bi.get("content_ts")' in src   # 新鲜度基准=content_ts 在场
