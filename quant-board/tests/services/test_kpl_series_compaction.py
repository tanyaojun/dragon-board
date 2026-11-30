# -*- coding: utf-8 -*-
"""tick 日档分层存储测试：压缩（安全序=先建 blob 回读验证再删源）、
R2 offload（sha 复核+manifest+stub）、读穿透明回放（合同同形）。
pytest 纪律：全假库/假 store，不触真实 Mongo/R2（红线 7 同源）。"""
from __future__ import annotations

import copy
import datetime as dt
import io
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from backend.services import kpl_series_compaction as M
from backend.services.kpl_daban_archiver import load_bidding_series
from tests.series_fake import FakeSeriesCol, _match, seed_series

_TZ = dt.timezone(dt.timedelta(hours=8))


class _GenCol:
    """通用假集合（archive/manifest）：find/find_one/replace_one/update_one/delete/count。"""

    def __init__(self):
        self.docs = []

    def find(self, q=None, projection=None):
        return [copy.deepcopy(d) for d in self.docs if _match(d, q)]

    def find_one(self, q=None, projection=None):
        for d in self.docs:
            if _match(d, q):
                return copy.deepcopy(d)
        return None

    def replace_one(self, q, doc, upsert=False):
        for i, d in enumerate(self.docs):
            if _match(d, q):
                self.docs[i] = copy.deepcopy(doc)
                return
        if upsert:
            self.docs.append(copy.deepcopy(doc))

    def update_one(self, q, update, upsert=False):
        for d in self.docs:
            if _match(d, q):
                for k, v in (update.get("$set") or {}).items():
                    d[k] = copy.deepcopy(v)
                for k in (update.get("$unset") or {}):
                    d.pop(k, None)
                return
        if upsert:
            self.docs.append({})

    def delete_one(self, q):
        for i, d in enumerate(self.docs):
            if _match(d, q):
                del self.docs[i]
                return

    def delete_many(self, q=None):
        self.docs = [d for d in self.docs if not _match(d, q)]

    def count_documents(self, q=None):
        return sum(1 for d in self.docs if _match(d, q))


class _FakeArchiveDb:
    """series=FakeSeriesCol（真种子），archive/manifest=通用假集合。"""

    def __init__(self, date: str, ticks: list[dict]):
        self.series = FakeSeriesCol()
        seed_series(self.series, date, ticks)
        self.archive = _GenCol()
        self.manifest = _GenCol()

    def __getitem__(self, name):
        return {"kpl_bidding_series": self.series,
                "kpl_bidding_series_archive": self.archive,
                "archive_manifests": self.manifest}[name]


class _FakeStore:
    bucket = "test-bucket"
    prefix = ""

    def __init__(self):
        self.objects = {}
        self.put_n = 0
        self.get_n = 0

    def full_key(self, key):
        return key

    @property
    def client(self):
        outer = self

        class _Client:
            def put_object(_s, Bucket, Key, Body):
                outer.put_n += 1
                outer.objects[Key] = bytes(Body)

            def get_object(_s, Bucket, Key):
                outer.get_n += 1
                return {"Body": io.BytesIO(outer.objects[Key])}

        return _Client()


def _cst_ts(date: str, hm: str) -> float:
    return dt.datetime.strptime(f"{date} {hm}", "%Y-%m-%d %H:%M:%S").replace(
        tzinfo=_TZ).timestamp()


def _ticks(date: str):
    return [{"ts": _cst_ts(date, "09:15:10"), "it": [{"s": "605255", "zt_buy_amount": 5.0e6,
                                                      "bidding_pct": 4.0}]},
            {"ts": _cst_ts(date, "09:15:40"), "it": [{"s": "605255", "zt_buy_amount": 6.5e6,
                                                      "bidding_pct": 4.2}]}]


@pytest.fixture(autouse=True)
def _clear_cache():
    M._BLOB_CACHE.clear()
    yield
    M._BLOB_CACHE.clear()


def test_compress_day_and_readthrough_contract():
    """压缩：blob 建档+回读验证+删 tick 文档留 meta；读穿合同同形
    （ticks ts/n/it 与热读逐字段相等），provenance storage=compressed。"""
    db = _FakeArchiveDb("2026-11-20", _ticks("2026-11-20"))
    hot = load_bidding_series(db, "2026-11-20")
    assert hot["storage"] == "hot" and len(hot["ticks"]) == 2
    r = M.compress_series_day(db, "2026-11-20")
    assert r["ok"] is True and r["tick_n"] == 2 and r["ticks_deleted"] is True
    assert r["compression_ratio"] > 1
    # tick 文档已删、日 meta 保留（日期索引/last_ts 供口径）
    assert db["kpl_bidding_series"].count_documents(
        {"date": "2026-11-20", "it": {"$exists": True}}) == 0
    assert db["kpl_bidding_series"].find_one({"_id": "2026-11-20"}) is not None
    # 读穿：合同同形 + provenance
    cold = load_bidding_series(db, "2026-11-20")
    assert cold["storage"] == "compressed"
    assert [(t["ts"], t["n"], t["it"]) for t in cold["ticks"]] == \
           [(t["ts"], t["n"], t["it"]) for t in hot["ticks"]]
    # codes_only 路径同样读穿
    codes = load_bidding_series(db, "2026-11-20", codes_only=True)
    assert codes["codes"] == ["605255"] and codes["storage"] == "compressed"
    # 幂等：已压缩 skip
    r2 = M.compress_series_day(db, "2026-11-20")
    assert r2.get("skipped") is True


def test_compress_verify_mismatch_keeps_source(monkeypatch):
    """回读验证失败：删档不删源（红线 4 安全序），结构化返回 verify_mismatch。"""
    db = _FakeArchiveDb("2026-11-20", _ticks("2026-11-20"))
    monkeypatch.setattr(M, "bson_docs_equal", lambda a, b: False)
    r = M.compress_series_day(db, "2026-11-20")
    assert r["ok"] is False and r["reason"] == "verify_mismatch"
    assert db["kpl_bidding_series"].count_documents(
        {"date": "2026-11-20", "it": {"$exists": True}}) == 2   # 源数据未动
    assert db["kpl_bidding_series_archive"].find_one({"_id": "2026-11-20"}) is None


def test_r2_offload_after_retention(monkeypatch):
    """压缩档超 7 天 → R2 上传+sha 回读复核+manifest 台账+stub；读穿走 R2
    下载路径（storage=r2）；7 天内 skip；R2 关闭 skip。"""
    db = _FakeArchiveDb("2026-11-16", _ticks("2026-11-16"))
    assert M.compress_series_day(db, "2026-11-16")["ok"] is True
    fake_store = _FakeStore()
    monkeypatch.setattr("backend.core.settings.get_settings",
                        lambda: types.SimpleNamespace(object_backup_enabled=True))
    monkeypatch.setattr("backend.data.archive.object_store.get_object_backup_store",
                        lambda: fake_store)
    # 7 天内 skip
    r0 = M.offload_series_day_to_r2(db, "2026-11-16", max_age_days=7, store=fake_store)
    assert r0.get("skipped") is True and r0["reason"] == "within_retention"
    # 回拨 compressed_at 8 天 → offload
    old = (dt.datetime.now(_TZ) - dt.timedelta(days=8)).isoformat()
    db["kpl_bidding_series_archive"].update_one(
        {"_id": "2026-11-16"}, {"$set": {"compressed_at": old}})
    r = M.offload_series_day_to_r2(db, "2026-11-16", max_age_days=7, store=fake_store)
    assert r["ok"] is True and fake_store.put_n == 1 and fake_store.get_n == 1
    stub = db["kpl_bidding_series_archive"].find_one({"_id": "2026-11-16"})
    assert "blob" not in stub and stub["storage"] == "r2" and stub["r2_key"]
    assert db["archive_manifests"].find_one({"archiveId": "kpl_series_2026-11-16"})["status"] == "uploaded"
    # 读穿走 R2 下载：合同同形 + storage=r2
    cold = load_bidding_series(db, "2026-11-16")
    assert cold["storage"] == "r2" and len(cold["ticks"]) == 2
    # 已 offload 幂等 skip
    r2 = M.offload_series_day_to_r2(db, "2026-11-16", max_age_days=7, store=fake_store)
    assert r2.get("skipped") is True and r2["reason"] == "already_offloaded"


def test_r2_disabled_skip(monkeypatch):
    """object_backup 关闭：offload 结构化 skip，blob 保留。"""
    db = _FakeArchiveDb("2026-11-16", _ticks("2026-11-16"))
    M.compress_series_day(db, "2026-11-16")
    monkeypatch.setattr("backend.core.settings.get_settings",
                        lambda: types.SimpleNamespace(object_backup_enabled=False))
    r = M.offload_series_day_to_r2(db, "2026-11-16", max_age_days=0,
                                   store=_FakeStore())
    assert r.get("skipped") is True and r["reason"] == "object_backup_disabled"
    assert db["kpl_bidding_series_archive"].find_one({"_id": "2026-11-16"}).get("blob") is not None


def test_run_series_maintenance_two_layers(monkeypatch):
    """维护入口：date<today 才扫描（今日热档不动）；压缩+offload 两层贯通。"""
    today = dt.datetime.now(_TZ).date()
    hot = today.isoformat()
    archived = (today - dt.timedelta(days=7)).isoformat()
    db = _FakeArchiveDb(archived, _ticks(archived))
    seed_series(db.series, hot, _ticks(hot))            # 今日热档
    fake_store = _FakeStore()
    monkeypatch.setattr("backend.core.settings.get_settings",
                        lambda: types.SimpleNamespace(object_backup_enabled=True))
    monkeypatch.setattr("backend.data.archive.object_store.get_object_backup_store",
                        lambda: fake_store)
    # 历史档压缩 + 压缩时间回拨 8 天后：单轮维护完成两日分层
    old = (dt.datetime.now(_TZ) - dt.timedelta(days=8)).isoformat()
    r = M.run_series_maintenance(db, store=fake_store)
    assert r["scanned"] == 1 and r["compressed"][0]["date"] == archived
    assert hot not in [d.get("date") for d in r["compressed"]]
    assert r["ok"] is True
    db["kpl_bidding_series_archive"].update_one(
        {"_id": archived}, {"$set": {"compressed_at": old}})
    r2 = M.run_series_maintenance(db, store=fake_store)
    assert archived in r2["offloaded"] and fake_store.put_n == 1


def test_compress_rejects_offdate_ticks():
    """压缩跨日帧门：ts 日期≠日档键的 tick（页重推错标帧）拒绝压缩——不写
    blob、不删源，offdate_n 结构化留痕（fail-visible），当日帧不受影响。"""
    db = _FakeArchiveDb("2026-11-20", _ticks("2026-11-20") + [
        {"ts": _cst_ts("2026-11-19", "09:16:00"),
         "it": [{"s": "605255", "zt_buy_amount": 1.0e6, "bidding_pct": 3.0}]}])
    r = M.compress_series_day(db, "2026-11-20")
    assert r["ok"] is False and r["reason"] == "tick_date_mismatch" and r["offdate_n"] == 1
    assert db["kpl_bidding_series_archive"].find_one({"_id": "2026-11-20"}) is None
    assert db["kpl_bidding_series"].count_documents(
        {"date": "2026-11-20", "it": {"$exists": True}}) == 3   # 源未动


def _seed_offdate_blob(db, date: str, off_date: str, n: int = 2) -> None:
    """直写跨日 blob（模拟页重推错标帧冻结成的压缩档）。"""
    blob = M.encode_series_blob([
        {"ts": _cst_ts(off_date, "09:16:00"), "it": [{"s": "300999", "zt_buy_amount": 9e6}]},
        {"ts": _cst_ts(off_date, "09:16:30"), "it": [{"s": "300998", "zt_buy_amount": 8e6}]},
    ][:n])
    db["kpl_bidding_series_archive"].replace_one({"_id": date}, {
        "_id": date, "date": date, "blob": blob, "blob_sha256": M._sha256(blob),
        "tick_n": n, "storage": "compressed_mongo", "schema": 1}, upsert=True)


def test_readthrough_merges_hot_renant_with_blob():
    """hot 残留 + blob 并存（压缩后回补）→ 合并读不丢帧：blob 帧 ∪ hot 帧、
    storage 取 blob 层、blobTicksMerged 留痕；codes_only 宇宙同样合并。"""
    db = _FakeArchiveDb("2026-11-20", _ticks("2026-11-20"))
    assert M.compress_series_day(db, "2026-11-20")["ok"] is True
    db["kpl_bidding_series"].insert_one({
        "date": "2026-11-20", "ts": _cst_ts("2026-11-20", "09:16:30"), "n": 1,
        "it": [{"s": "000001", "zt_buy_amount": 2.0e6, "bidding_pct": 5.0}]})
    doc = load_bidding_series(db, "2026-11-20")
    assert [t["ts"] for t in doc["ticks"]] == [
        _cst_ts("2026-11-20", "09:15:10"), _cst_ts("2026-11-20", "09:15:40"),
        _cst_ts("2026-11-20", "09:16:30")]
    assert doc["storage"] == "compressed" and doc["blobTicksMerged"] == 2
    assert "offDateTicksFiltered" not in doc
    codes = load_bidding_series(db, "2026-11-20", codes_only=True)
    assert codes["codes"] == ["000001", "605255"] and codes["storage"] == "compressed"


def test_readthrough_offdate_blob_filtered_with_hot():
    """blob 跨日帧读侧门：与 hot 并存 → 只回 hot 帧（污染帧不混入），
    offDateTicksFiltered 计数留痕（fail-visible 不伪装）；codes_only 同门。"""
    date, off = "2026-11-20", "2026-11-19"
    db = _FakeArchiveDb(date, _ticks(date))
    _seed_offdate_blob(db, date, off)
    doc = load_bidding_series(db, date)
    assert [t["ts"] for t in doc["ticks"]] == [t["ts"] for t in _ticks(date)]
    assert doc["storage"] == "hot" and doc["offDateTicksFiltered"] == 2
    assert "blobTicksMerged" not in doc
    codes = load_bidding_series(db, date, codes_only=True)
    assert codes["codes"] == ["605255"] and codes["offDateTicksFiltered"] == 2


def test_readthrough_all_offdate_blob_without_hot_raises():
    """blob 全跨日帧且无 hot 帧 → RuntimeError（fail-visible，不伪装空档）。"""
    date, off = "2026-11-20", "2026-11-19"
    db = _FakeArchiveDb(date, _ticks(date))
    _seed_offdate_blob(db, date, off, n=1)
    db["kpl_bidding_series"].delete_many({"date": date, "it": {"$exists": True}})
    with pytest.raises(RuntimeError, match="series_blob_date_mismatch"):
        load_bidding_series(db, date)
    with pytest.raises(RuntimeError, match="series_blob_date_mismatch"):
        load_bidding_series(db, date, codes_only=True)
