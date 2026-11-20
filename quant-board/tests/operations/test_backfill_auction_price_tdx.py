# -*- coding: utf-8 -*-
"""TDX 日线回补 kpl_bidding_series.open_pct 应急兜底测试（tmp .day + 假库，零外呼）。

2026-11-19 裁决①：kpl_auction_price 退役，改补 open_pct。锚：002652 11-18 开4.40/0.00%；
prevclose=前一棒 close；已有 open_pct 不覆盖；缺棒/停牌不伪值（fail-visible）。
"""
from __future__ import annotations

import os
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from scripts.backfill_auction_price_tdx import backfill, open_pct_for_date

_REC = struct.Struct("<IIIIIfII")


def _write_day(path, bars):
    """bars = [(dateint, open, high, low, close), ...] 价格×100。"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        for d, o, h, l, c in bars:
            fh.write(_REC.pack(d, o, h, l, c, 1.0, 1, 0))


def _mkdb(series, open_store):
    """series = {date: [codes]}；open_store 模拟 kpl_bidding_series.open_pct 点键 $set。"""

    class Coll:
        def __init__(self, owner, name):
            self.owner, self.name = owner, name

        def find(self, q, p=None):
            # 逐 tick 文档化：meta（无 it）/tick（有 it）两形态
            if (q.get("it") or {}).get("$exists") is False:
                return iter([{"_id": d} for d in sorted(self.owner.series)])
            date = q.get("date")
            dates = [date] if date else sorted(self.owner.series)
            return iter([{"date": d, "ts": 1,
                          "it": [{"s": c} for c in self.owner.series.get(d, [])]}
                         for d in dates])

        def update_one(self, q, u, upsert=False):
            self.owner.open.setdefault(q["_id"], {}).update(u["$set"])

        def find_one(self, q, projection=None, sort=None):
            d = q.get("_id")
            if d not in self.owner.series:
                return None
            doc = {"_id": d, "date": d, "tick_n": 1}
            for k, v in (self.owner.open.get(d) or {}).items():
                cur = doc
                parts = k.split(".")
                for p in parts[:-1]:
                    cur = cur.setdefault(p, {})
                cur[parts[-1]] = v
            return doc

    class DB:
        def __init__(self):
            self.series, self.open = series, open_store

        def __getitem__(self, name):
            return Coll(self, name)

    return DB()


def test_open_pct_basic(tmp_path):
    path = str(tmp_path / "vipdoc" / "sz" / "lday" / "sz002652.day")
    _write_day(path, [(20261117, 484, 484, 440, 440),
                      (20261118, 440, 441, 428, 428)])
    rec = open_pct_for_date(path, "2026-11-18")
    assert rec["price"] == 4.40 and rec["pct"] == 0.0 and rec["src"] == "tdx_lday"
    rec17 = open_pct_for_date(path, "2026-11-17")
    assert rec17 is None, "首棒无 prevclose → None（不伪值）"


def test_open_pct_short_file_no_negative_seek(tmp_path):
    path = str(tmp_path / "vipdoc" / "sz" / "lday" / "sz300999.day")
    _write_day(path, [(20261118, 200, 201, 199, 200)])  # 新上市仅 1 棒
    assert open_pct_for_date(path, "2026-11-18") is None


def test_backfill_fills_missing_skips_live(tmp_path):
    root = str(tmp_path)
    _write_day(os.path.join(root, "vipdoc", "sz", "lday", "sz002652.day"),
               [(20261117, 484, 484, 440, 440),
                (20261118, 440, 441, 428, 428)])
    db = _mkdb({"2026-11-18": ["002652", "600000"]}, {})
    s = backfill(db, ["2026-11-18"], root=root)
    assert s["2026-11-18"]["filled"] == 1 and s["2026-11-18"]["writeOk"]
    assert s["2026-11-18"]["noBar"] == 1 and "600000" in s["2026-11-18"]["noBarSamples"]
    doc = db["kpl_bidding_series"].find_one({"_id": "2026-11-18"})
    assert doc["open_pct"]["002652"]["pct"] == 0.0
    # 已有 open_pct → 不覆盖，filled=0
    db2 = _mkdb({"2026-11-18": ["002652"]},
                {"2026-11-18": {"open_pct.002652": {"price": 9.9, "pct": 5.0}}})
    s2 = backfill(db2, ["2026-11-18"], root=root)
    assert s2["2026-11-18"]["filled"] == 0 and s2["2026-11-18"]["skippedExisting"] == 1
    doc2 = db2["kpl_bidding_series"].find_one({"_id": "2026-11-18"})
    assert doc2["open_pct"]["002652"]["pct"] == 5.0, "已有值不被 TDX 回补覆盖"


def test_backfill_ex_rights_band_suspect_skipped(tmp_path):
    """review B1：除权日 raw 前收 pct 系统性错（10送10 → 伪 -50%）——
    limit_rules 真实涨/跌停价 band 校验拦截，宁缺勿错只披露（不污染打分链）。"""
    root = str(tmp_path)
    _write_day(os.path.join(root, "vipdoc", "sz", "lday", "sz002652.day"),
               [(20261117, 2000, 2010, 1990, 2000),   # 前收 20.00
                (20261118, 1000, 1010, 990, 1000)])    # 除权开 10.00 → raw pct -50%
    db = _mkdb({"2026-11-18": ["002652"]}, {})
    s = backfill(db, ["2026-11-18"], root=root)["2026-11-18"]
    assert s["filled"] == 0 and s["bandSuspectN"] == 1
    assert s["bandSuspectSamples"][0]["code"] == "002652"
    doc = db["kpl_bidding_series"].find_one({"_id": "2026-11-18"})
    assert "002652" not in (doc.get("open_pct") or {}), "嫌疑值不写库"


def test_backfill_band_allows_tick_rounding_low_price(tmp_path):
    """低价股 tick 取整：真实涨停 pct 可超名义 10%（1.05→1.16=10.48%）——
    band 用真实涨停价（limit_rules 单源）而非名义百分比，不误杀。"""
    root = str(tmp_path)
    _write_day(os.path.join(root, "vipdoc", "sz", "lday", "sz002652.day"),
               [(20261117, 105, 106, 104, 105),
                (20261118, 116, 116, 115, 116)])   # round(1.05*1.1,2)=1.16 真实涨停
    db = _mkdb({"2026-11-18": ["002652"]}, {})
    s = backfill(db, ["2026-11-18"], root=root)["2026-11-18"]
    assert s["filled"] == 1 and s["bandSuspectN"] == 0


def test_open_pct_window_head_prev_available(tmp_path):
    """review n2：目标日恰为 TAKE 窗首棒时多读 1 棒保 prevclose（不保守漏填）。"""
    path = str(tmp_path / "vipdoc" / "sz" / "lday" / "sz002652.day")
    bars = [(20261001 + i, 400 + i, 410 + i, 390 + i, 400 + i) for i in range(31)]
    _write_day(path, bars)
    rec = open_pct_for_date(path, "2026-10-02")   # 倒数第 30 棒（旧 TAKE=30 窗首 → 漏）
    assert rec is not None and rec["prevClose"] == 4.0
    assert rec["pct"] == round((4.01 / 4.0 - 1) * 100, 4)


def test_open_pct_bad_price_none(tmp_path):
    path = str(tmp_path / "vipdoc" / "sz" / "lday" / "sz002652.day")
    _write_day(path, [(20261117, 484, 484, 440, 440),
                      (20261118, 0, 0, 0, 0)])   # 坏价（停牌零棒）
    assert open_pct_for_date(path, "2026-11-18") is None


def test_intraday_forbidden_guard():
    """review n2：当日 15:00 CST 前禁跑（单写者=live collector）。"""
    from datetime import datetime, timedelta, timezone
    from scripts.backfill_auction_price_tdx import _intraday_forbidden
    tz = timezone(timedelta(hours=8))
    assert _intraday_forbidden("2026-11-18", datetime(2026, 11, 18, 10, 0, tzinfo=tz))
    assert not _intraday_forbidden("2026-11-18", datetime(2026, 11, 18, 15, 0, tzinfo=tz))
    assert not _intraday_forbidden("2026-11-17", datetime(2026, 11, 18, 10, 0, tzinfo=tz))


def test_backfill_noop_writeok_and_prevclose_not_persisted(tmp_path):
    """review n2：无可填=无操作成功（writeOk=True 与真失败区分）；prevClose 仅校验不落库。"""
    root = str(tmp_path)
    _write_day(os.path.join(root, "vipdoc", "sz", "lday", "sz002652.day"),
               [(20261117, 484, 484, 440, 440),
                (20261118, 440, 441, 428, 428)])
    db = _mkdb({"2026-11-18": ["002652"]}, {})
    s = backfill(db, ["2026-11-18"], root=root)["2026-11-18"]
    assert s["writeOk"] and s["filled"] == 1
    rec = db["kpl_bidding_series"].find_one({"_id": "2026-11-18"})["open_pct"]["002652"]
    assert "prevClose" not in rec and rec["src"] == "tdx_lday"
    s2 = backfill(db, ["2026-11-18"], root=root)["2026-11-18"]
    assert s2["filled"] == 0 and s2["writeOk"], "全已存 → 无操作成功非失败"


# ── --repair-placeholder 占位零值显式修复（2026-11-20 用户裁决③，零网络注入 fetch）──

def test_repair_placeholder_overwrites_only_zero_eq_prevclose():
    """仅覆写 pct==0 且 price==昨收的占位行；非零行不动；真平开重取确认仍 0；
    无 prev 参照跳过披露；审计落 open_pct_state.repair。"""
    from scripts.backfill_auction_price_tdx import repair_placeholder
    date = "2026-11-20"
    open_store = {date: {
        "open_pct.600100": {"price": 11.0, "pct": 0.0, "src": "tdx_bar"},   # 占位→修
        "open_pct.600101": {"price": 12.0, "pct": 9.09, "src": "tdx_bar"},  # 非零不动
        "open_pct.600102": {"price": 10.0, "pct": 0.0, "src": "tdx_bar"},   # 真平开
        "open_pct.600103": {"price": 9.0, "pct": 0.0, "src": "tdx_bar"},    # 无 prev 参照
        "prev_pct.600100": {"prevClose": 11.0},
        "prev_pct.600101": {"prevClose": 11.0},
        "prev_pct.600102": {"prevClose": 10.0},
    }}
    db = _mkdb({date: ["600100", "600101", "600102", "600103"]}, open_store)
    bars = {
        "600100": {"2026-11-19": {"close": 11.0}, date: {"open": 12.1, "close": 12.1}},
        "600102": {"2026-11-19": {"close": 10.0}, date: {"open": 10.0, "close": 10.0}},
    }
    r = repair_placeholder(db, date, fetch=lambda c: bars.get(c))
    assert r["candidates"] == 2 and r["repaired"] == 2
    assert r["skippedNoPrev"] == 1 and r["writeOk"] is True
    doc = db["kpl_bidding_series"].find_one({"_id": date})
    assert doc["open_pct"]["600100"]["pct"] == 10.0
    assert doc["open_pct"]["600100"]["price"] == 12.1
    assert doc["open_pct"]["600101"]["pct"] == 9.09, "非零行不覆盖"
    assert doc["open_pct"]["600102"]["pct"] == 0.0, "真平开重取确认仍 0"
    assert doc["open_pct_state"]["repair"]["repairedN"] == 2


def test_repair_placeholder_mismatch_and_band_skip():
    """重取前收与 prev_pct 档不符（除权嫌疑）/band 越界 → 宁缺勿错只披露不写。"""
    from scripts.backfill_auction_price_tdx import repair_placeholder
    date = "2026-11-20"
    open_store = {date: {
        "open_pct.600100": {"price": 11.0, "pct": 0.0, "src": "tdx_bar"},
        "open_pct.600101": {"price": 11.0, "pct": 0.0, "src": "tdx_bar"},
        "prev_pct.600100": {"prevClose": 11.0},
        "prev_pct.600101": {"prevClose": 11.0},
    }}
    db = _mkdb({date: ["600100", "600101"]}, open_store)
    bars = {
        "600100": {"2026-11-19": {"close": 5.5}, date: {"open": 6.0}},    # 前收不符
        "600101": {"2026-11-19": {"close": 11.0}, date: {"open": 20.0}},  # band 越界
    }
    r = repair_placeholder(db, date, fetch=lambda c: bars.get(c))
    assert r["repaired"] == 0 and r["skippedMismatch"] == 1
    assert r["bandSuspectN"] == 1 and r["writeOk"] is True
    doc = db["kpl_bidding_series"].find_one({"_id": date})
    assert doc["open_pct"]["600100"]["pct"] == 0.0, "嫌疑行不覆盖"
