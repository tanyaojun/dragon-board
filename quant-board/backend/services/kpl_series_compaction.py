# -*- coding: utf-8 -*-
"""kpl_bidding_series tick 日档分层存储（热→压缩→R2 冷归档）。

背景（2026-11-23 用户裁决）：逐 tick 文档化后单日 80-150MB（11-20 实测 147.8MB），
全量 BSON 常驻 Mongo 磁盘压力大；且试盘读口已有日终冻结派生档（auction_trial_derive
读穿），冻结日的主消费方不再触碰 tick。本模块提供：

- **压缩层**（Mongo 内）：`kpl_bidding_series_archive` 单日单文档，blob=
  gzip(自界 BSON 流)——bson 文档自前 4 字节长度自界，无需分隔符；压缩比
  实测 ~1:10。安全序=红线 4：先建 blob → 回读验证（逐条 bson 相等+tick_n 对齐）
  → 才删 tick 文档（留日 meta 供日期索引/口径字段）；验证失败不删不删源。
  跨日帧门=ts 日期≠日档键的 tick 拒绝压缩（页重推错标帧不冻结成档，
  不写不删源，结构化计数留痕）。
- **冷层**（R2）：压缩档超 7 天 → 单对象上传（sha256 复核回读）→ manifest
  台账（archive_manifests，scope=kpl_series_archive）→ Mongo 留 stub
  （r2_key/sha/tick_n，blob $unset）。复用既有 ObjectBackupStore（boto3）。
- **读穿透明层**：唯一读口 load_bidding_series 合并读 hot 残留 tick 与压缩档
  （压缩后回补/重推并存不丢帧；同帧重复条目 hot 后置后写覆盖），消费合同
  同形（ticks/codes），provenance=meta["storage"]（hot/compressed/r2，blob
  参与合并时取 blob 层）+blobTicksMerged 计数；blob 跨日帧（ts 日期≠日档键）
  剔除并 offDateTicksFiltered 计数，全跨日且无 hot 帧 → RuntimeError
  （fail-visible，由各消费方派生层结构化留痕，不伪装空档）。读历史档代价=
  一次解压 ~1-2s（进程缓存内零成本）；sha 不符/解耦失败抛 RuntimeError
  （fail-visible）。

触发：serve_kpl_socket（8002，数据属主）startup 维护循环（KPL_SERIES_COMPACTION
门控，默认开；30min 周期+启动 5min 首跑）；压缩门=date < today（冻结档 09:26
即就位，次日压缩天然满足「冻结后」）；R2 门=compressed_at 超 7 天 + object_backup_enabled。
"""
from __future__ import annotations

import datetime as _dt
import gzip
import hashlib
import time as _time
from typing import Any

COLLECTION_SERIES = "kpl_bidding_series"
COLLECTION_ARCHIVE = "kpl_bidding_series_archive"
COLLECTION_MANIFEST = "archive_manifests"
_R2_OFFLOAD_DAYS = 7
_BLOB_CACHE: dict[str, tuple[float, list[dict]]] = {}   # date → (expiry, ticks)
_BLOB_CACHE_TTL = 600.0
_BLOB_CACHE_MAX = 4
_TZ = _dt.timezone(_dt.timedelta(hours=8))


def _now() -> _dt.datetime:
    return _dt.datetime.now(_TZ)


# ── blob 编解码（bson 自界流 + gzip）────────────────────────────────────

def encode_series_blob(docs: list[dict]) -> bytes:
    import bson
    return gzip.compress(b"".join(bson.encode(d) for d in docs))


def encode_series_raw(docs: list[dict]) -> bytes:
    import bson
    return b"".join(bson.encode(d) for d in docs)


def decode_series_blob(blob: bytes) -> list[dict]:
    import bson
    out: list[dict] = []
    raw = gzip.decompress(blob)
    off = 0
    while off < len(raw):
        if off + 4 > len(raw):
            raise RuntimeError("series_blob_truncated")
        size = int.from_bytes(raw[off:off + 4], "little")
        if size < 5 or off + size > len(raw):
            raise RuntimeError("series_blob_corrupt_frame")
        out.append(bson.decode(raw[off:off + size]))
        off += size
    return out


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _cache_get(date: str) -> tuple[list[dict], str] | None:
    hit = _BLOB_CACHE.get(date)
    return (hit[1], hit[2]) if hit and hit[0] > _time.monotonic() else None


def _cache_put(date: str, ticks: list[dict], storage: str) -> None:
    if len(_BLOB_CACHE) >= _BLOB_CACHE_MAX:
        oldest = min(_BLOB_CACHE, key=lambda k: _BLOB_CACHE[k][0])
        _BLOB_CACHE.pop(oldest, None)
    _BLOB_CACHE[date] = (_time.monotonic() + _BLOB_CACHE_TTL, ticks, storage)


# ── 跨日帧校验（ts 属期=日档键合同，压缩写侧与读穿读侧共用）──────────────

def filter_series_ticks_by_date(ticks: list[dict], date: str) -> tuple[list[dict], int]:
    """ts 日期≠日档键的帧剔除并计数（页重推错标类污染帧不进压缩档不进读）；
    无 ts 帧不可判，原样保留（时间窗过滤交由派生层）。返回 (有效 ticks, 剔除数)。"""
    valid: list[dict] = []
    off_n = 0
    for t in ticks or []:
        ts = t.get("ts")
        if (isinstance(ts, (int, float)) and not isinstance(ts, bool)
                and _dt.datetime.fromtimestamp(ts, _TZ).strftime("%Y-%m-%d") != date):
            off_n += 1
            continue
        valid.append(t)
    return valid, off_n


# ── 压缩层 ────────────────────────────────────────────────────────────────

def compress_series_day(db: Any, date: str, *, delete_ticks: bool = True) -> dict:
    """单日 tick 文档 → 压缩档。安全序（红线 4）：建 blob → 回读验证 → 删 tick
    文档（留 meta）；验证失败/写失败不动源数据，结构化返回。幂等：已有压缩档
    skip（重压缩属显式运维：删 archive 文档）。"""
    if db[COLLECTION_ARCHIVE].find_one({"_id": date}):
        return {"ok": True, "skipped": True, "reason": "already_compressed", "date": date}
    docs = list(db[COLLECTION_SERIES].find({"date": date, "it": {"$exists": True}})
                .sort([("ts", 1), ("_id", 1)]))
    if not docs:
        return {"ok": False, "reason": "no_tick_docs", "date": date}
    off_n = filter_series_ticks_by_date(docs, date)[1]
    if off_n:
        return {"ok": False, "reason": "tick_date_mismatch", "date": date,
                "tick_n": len(docs), "offdate_n": off_n}
    # 剥 _id 入 blob（读穿侧合同同形只投影 ts/n/it，_id 不需要）：
    # 兼容 ObjectId 与测试假库自定义 id 类型，bson 编码恒可编码
    raw_docs = [{k: v for k, v in d.items() if k != "_id"} for d in docs]
    meta = db[COLLECTION_SERIES].find_one({"_id": date}, {"last_ts": 1}) or {}
    blob = encode_series_blob(raw_docs)
    doc = {"_id": date, "date": date, "blob": blob, "blob_sha256": _sha256(blob),
           "tick_n": len(docs), "blob_bytes": len(blob),
           "plain_bytes": len(encode_series_raw(raw_docs)),
           "last_ts": meta.get("last_ts"), "storage": "compressed_mongo",
           "compressed_at": _now().isoformat(), "schema": 1}
    try:
        db[COLLECTION_ARCHIVE].replace_one({"_id": date}, doc, upsert=True)
        # 回读验证：解压逐条 bson 相等 + 计数对齐（失败=删档不删源）
        back = decode_series_blob(db[COLLECTION_ARCHIVE].find_one({"_id": date})["blob"])
        ok = (len(back) == len(raw_docs)
              and all(bson_docs_equal(a, b) for a, b in zip(back, raw_docs)))
        if not ok:
            db[COLLECTION_ARCHIVE].delete_one({"_id": date})
            return {"ok": False, "reason": "verify_mismatch", "date": date,
                    "tick_n": len(docs), "back_n": len(back)}
        if delete_ticks:
            db[COLLECTION_SERIES].delete_many({"date": date, "it": {"$exists": True}})
        _cache_put(date, back, "compressed")
        ratio = round(doc["plain_bytes"] / len(blob), 2) if len(blob) else None
        return {"ok": True, "date": date, "tick_n": len(docs),
                "blob_bytes": len(blob), "compression_ratio": ratio,
                "ticks_deleted": bool(delete_ticks)}
    except Exception as exc:  # noqa: BLE001 — 失败不动源数据（fail-visible 由调用方留痕）
        try:
            db[COLLECTION_ARCHIVE].delete_one({"_id": date})
        except Exception:  # noqa: BLE001
            pass
        return {"ok": False, "reason": f"compress_failed:{type(exc).__name__}", "date": date}


def bson_docs_equal(a: dict, b: dict) -> bool:
    """bson 往返相等（datetime/tz 细节由 bson 编解码保证，不做宽松比较）。"""
    return a == b


def offload_series_day_to_r2(db: Any, date: str, *, max_age_days: int = _R2_OFFLOAD_DAYS,
                             store: Any | None = None) -> dict:
    """压缩档超 N 天 → R2 单对象上传 + sha256 回读复核 + manifest 台账 →
    Mongo 留 stub（blob $unset）。幂等：已 offload/stub skip；R2 未启用 skip。"""
    adoc = db[COLLECTION_ARCHIVE].find_one({"_id": date})
    if not adoc:
        return {"ok": False, "reason": "no_archive", "date": date}
    if adoc.get("blob") is None:
        return {"ok": True, "skipped": True, "reason": "already_offloaded", "date": date}
    from backend.core.settings import get_settings
    if not get_settings().object_backup_enabled:
        return {"ok": True, "skipped": True, "reason": "object_backup_disabled", "date": date}
    compressed_at = adoc.get("compressed_at")
    try:
        age_days = (_now() - _dt.datetime.fromisoformat(str(compressed_at))).total_seconds() / 86400.0
    except Exception:  # noqa: BLE001
        return {"ok": False, "reason": "bad_compressed_at", "date": date}
    if age_days < max_age_days:
        return {"ok": True, "skipped": True, "reason": "within_retention",
                "date": date, "age_days": round(age_days, 2)}
    if store is None:
        from backend.data.archive.object_store import get_object_backup_store
        store = get_object_backup_store()
    blob = adoc["blob"]
    sha = adoc.get("blob_sha256") or _sha256(blob)
    key = store.full_key(f"kpl-series/date={date}/ticks.bson.gz")
    try:
        store.client.put_object(Bucket=store.bucket, Key=key, Body=blob)
        back = store.client.get_object(Bucket=store.bucket, Key=key)["Body"].read()
        if _sha256(back) != sha:
            return {"ok": False, "reason": "r2_verify_sha_mismatch", "date": date, "key": key}
        manifest_id = f"kpl_series_{date}"
        db[COLLECTION_MANIFEST].replace_one(
            {"archiveId": manifest_id},
            {"archiveId": manifest_id, "scope": "kpl_series_archive", "status": "uploaded",
             "date": date, "key": key, "sha256": sha, "tickN": adoc.get("tick_n"),
             "bytes": len(blob), "uploadedAt": _now().isoformat(),
             "storage": "r2_object_backup"},
            upsert=True)
        db[COLLECTION_ARCHIVE].update_one(
            {"_id": date},
            {"$unset": {"blob": ""}, "$set": {"storage": "r2", "r2_key": key,
                                              "r2_sha256": sha,
                                              "r2_offloaded_at": _now().isoformat()}})
        _BLOB_CACHE.pop(date, None)   # 位置变更：清进程缓存防 provenance 陈旧
        return {"ok": True, "date": date, "key": key, "bytes": len(blob),
                "tick_n": adoc.get("tick_n"), "age_days": round(age_days, 2)}
    except Exception as exc:  # noqa: BLE001 — 上传/复核失败保 blob 原样（可重试）
        return {"ok": False, "reason": f"r2_offload_failed:{type(exc).__name__}",
                "date": date, "key": key, "error": str(exc)[:200]}


# ── 读穿透明层（load_bidding_series 唯一消费点）───────────────────────────

def load_series_ticks_from_archive(db: Any, date: str) -> dict | None:
    """压缩档/R2 读穿：返回 {"ticks": [...], "storage": "compressed"|"r2"} 或
    None（无压缩档）。blob 在 Mongo → 直接解压；stub → R2 下载（进程 LRU+TTL）。
    sha 不符/解码失败抛 RuntimeError（fail-visible，不伪装空档）。"""
    cached = _cache_get(date)
    if cached is not None:
        return {"ticks": cached[0], "storage": cached[1]}
    adoc = db[COLLECTION_ARCHIVE].find_one({"_id": date})
    if not adoc:
        return None
    if adoc.get("blob") is not None:
        blob, storage, key = adoc["blob"], "compressed", None
    elif adoc.get("r2_key"):
        from backend.data.archive.object_store import get_object_backup_store
        store = get_object_backup_store()
        blob = store.client.get_object(Bucket=store.bucket, Key=adoc["r2_key"])["Body"].read()
        expect = adoc.get("r2_sha256") or adoc.get("blob_sha256")
        if expect and _sha256(blob) != expect:
            raise RuntimeError(f"series_r2_sha_mismatch:{date}")
        storage, key = "r2", adoc["r2_key"]
    else:
        return None
    ticks = decode_series_blob(blob)
    expect = adoc.get("blob_sha256")
    if expect and _sha256(blob) != expect:
        raise RuntimeError(f"series_blob_sha_mismatch:{date}")
    if adoc.get("tick_n") is not None and len(ticks) != int(adoc["tick_n"]):
        raise RuntimeError(f"series_blob_tick_n_mismatch:{date}")
    _cache_put(date, ticks, storage)
    return {"ticks": ticks, "storage": storage, "key": key}


# ── 维护入口（8002 startup 循环调用）─────────────────────────────────────

def run_series_maintenance(db: Any, *, offload_days: int = _R2_OFFLOAD_DAYS,
                           store: Any | None = None) -> dict:
    """周期维护：date < today 的 tick 文档逐日压缩；压缩档超 7 天逐日 R2 offload。
    逐日独立 try（单日失败不影响其余日），结构化汇总（fail-visible）。"""
    today = _now().strftime("%Y-%m-%d")
    dates = sorted(str(d["_id"]) for d in db[COLLECTION_SERIES].find(
        {"_id": {"$type": "string"}}, {"_id": 1}) if str(d["_id"]) < today)
    compressed, compress_failed, offloaded, offload_failed = [], [], [], []
    for date in dates:
        try:
            r = compress_series_day(db, date)
            if r.get("ok") and not r.get("skipped"):
                compressed.append({"date": date, **r})
            elif not r.get("ok"):
                compress_failed.append({"date": date, **r})
        except Exception as exc:  # noqa: BLE001
            compress_failed.append({"date": date, "reason": type(exc).__name__})
    try:
        arc_dates = sorted(str(d["_id"]) for d in db[COLLECTION_ARCHIVE].find(
            {"blob": {"$ne": None}}, {"_id": 1}))
    except Exception:  # noqa: BLE001
        arc_dates = []
    for date in arc_dates:
        try:
            r = offload_series_day_to_r2(db, date, max_age_days=offload_days, store=store)
            if r.get("ok") and not r.get("skipped"):
                offloaded.append(date)
            elif not r.get("ok"):
                offload_failed.append({"date": date, "reason": r.get("reason")})
        except Exception as exc:  # noqa: BLE001
            offload_failed.append({"date": date, "reason": type(exc).__name__})
    return {"ok": not (compress_failed or offload_failed), "scanned": len(dates),
            "compressed": compressed, "compress_failed": compress_failed,
            "offloaded": offloaded, "offload_failed": offload_failed}
