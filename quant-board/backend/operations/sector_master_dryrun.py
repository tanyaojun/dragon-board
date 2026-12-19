# -*- coding: utf-8 -*-
"""master 模式 dry-run 回放（只读）：生产收盘档作 legacy 基线，master 链在捕获库重算。

回放语义：legacy 侧直接读真实节点档（生产事实，不重跑 legacy 链）；master 侧以
写捕获库执行 settle_day（任何写入落内存，真实库零写入）。逐板块 diff 分类：
nameOnly（同实体名字归一）/ memberUniverse（全成员 vs 打标分组口径差）/
leaderRechoose（成员集变化重选龙一）/ nodeFlip（判据输入变化改档）/
unresolved（分组名未解析）/ masterOnly / legacyOnly（行集进出）。收盘链封板
家数对照即本报告的 count 列（生产链同源重算：快照全成员 × 生产封板二分）。
结果落 data/backups/sector_master/dryrun-<日期>.json，不进业务库。
"""
from __future__ import annotations

import json
from datetime import date as _date
from pathlib import Path
from typing import Any

from backend.analysis.theme import sector_master_rules as rules
from backend.services.theme.sector_master import resolver
from backend.services.theme.sector_master.mode import master_mode
from backend.services.theme.sector_master.store import COLLECTION_SNAPSHOT

_BACKUP_DIR = Path(__file__).resolve().parents[2] / "data" / "backups" / "sector_master"
_NODES_COLLECTION = "hotlist_jev_sector_nodes"

# 行级对照字段（收盘链判据与展示核心读数）
_COMPARE_KEYS = ("count", "prevCount", "prev2Count", "promN", "promGe2",
                 "zhabanN", "brokenN", "node", "prevNode", "leaderState")


class _CaptureCol:
    """写捕获列：读穿透真实库（参数原样透传），任何写落内存副本（dry-run 零落盘）。"""

    def __init__(self, real: Any) -> None:
        self._real = real
        self.written: list[dict] = []

    def find(self, *args: Any, **kw: Any) -> list:
        return list(self._real.find(*args, **kw))

    def find_one(self, *args: Any, **kw: Any) -> Any:
        return self._real.find_one(*args, **kw)

    def replace_one(self, q: Any, doc: dict, upsert: bool = False) -> Any:
        self.written.append(dict(doc))
        return {"matched_count": 0, "upserted": True if upsert else None}

    def update_one(self, q: Any, upd: Any, upsert: bool = False) -> Any:
        self.written.append({"$update": upd})
        return {"matched_count": 0}

    def insert_one(self, doc: dict) -> Any:
        self.written.append(dict(doc))
        return None

    def count_documents(self, q: Any = None) -> int:
        try:
            return int(self._real.count_documents(q or {}))
        except Exception:  # noqa: BLE001 — 旧驱动无此方法按长度
            return len(list(self._real.find(q)))


class _CaptureDB:
    """全集合写捕获库（dry-run 专用：与 _ShadowDB 不同，捕获所有集合的写）。"""

    def __init__(self, db: Any) -> None:
        self._db = db
        self._cols: dict[str, _CaptureCol] = {}

    def __getitem__(self, name: str) -> _CaptureCol:
        if name not in self._cols:
            self._cols[name] = _CaptureCol(self._db[name])
        return self._cols[name]

    def written_docs(self, name: str) -> list[dict]:
        col = self._cols.get(name)
        if not col:
            return []
        return [d for d in col.written if "_id" in d]


def _row_key(row: dict) -> str:
    """行匹配键：sectorId 优先，未解析行按归一名（与对面标准名同键空间）。"""
    sid = str(row.get("sectorId") or "")
    if sid:
        return f"id:{sid}"
    return f"n:{rules.normalize_name(row.get('board'))}"


def _explain(legacy: dict, master: dict) -> list[str]:
    """逐行差异归因（可解释清单）：口径差按成员宇宙/名字归一/龙一重选/判据输入分类。"""
    tags: list[str] = []
    if not master.get("masterBasis"):
        tags.append("unresolved")
        return tags
    if rules.normalize_name(legacy.get("board")) != rules.normalize_name(master.get("board")):
        tags.append("nameOnly")
    for key in ("count", "prevCount", "prev2Count", "promN", "promGe2",
                "zhabanN", "brokenN"):
        if legacy.get(key) != master.get(key):
            tags.append("memberUniverse")
    if (legacy.get("leader") or {}).get("code") != (master.get("leader") or {}).get("code"):
        tags.append("leaderRechoose")
    if legacy.get("node") != master.get("node"):
        tags.append("nodeFlip")
    if legacy.get("prevNode") != master.get("prevNode"):
        tags.append("prevNodeFlip")
    return sorted(set(tags))


def dryrun_date(db: Any, date: str, dataset_id: str) -> dict[str, Any]:
    """单日回放：真实档作 legacy 基线，master 链写捕获库后取档 diff。"""
    legacy_doc = db[_NODES_COLLECTION].find_one({"_id": f"{date}:SECTOR_NODES"})
    if legacy_doc is None:
        return {"date": date, "ok": False,
                "reason": "legacy 收盘档缺失（先跑盘后链 sectorNodes）"}
    capture = _CaptureDB(db)
    from backend.services.theme.sector_master import mode as mode_mod
    original = mode_mod.master_mode
    mode_mod.master_mode = lambda settings=None: True
    try:
        from backend.operations.sector_nodes import settle_day
        settle_day(capture, date, dataset_id)
    finally:
        mode_mod.master_mode = original
    master_docs = capture.written_docs(_NODES_COLLECTION)
    if not master_docs:
        return {"date": date, "ok": False, "reason": "master settle 未落档"}
    master_doc = master_docs[-1]

    legacy_rows = {str(r.get("board") or ""): r for r in legacy_doc.get("rows") or []}
    master_rows = {str(r.get("board") or ""): r for r in master_doc.get("rows") or []}
    key_by_name: dict[str, str] = {}
    for name, row in master_rows.items():
        key_by_name[name] = _row_key(row)
    matched: list[dict] = []
    master_seen: set[str] = set()
    legacy_only: list[str] = []
    for lname, lrow in legacy_rows.items():
        mname = None
        resolved = resolver.resolve_sector(lname, db)
        if resolved is not None:
            want = f"id:{resolved['sectorId']}"
            for name, key in key_by_name.items():
                if key == want and name not in master_seen:
                    mname = name
                    break
        if mname is None and lname in master_rows and lname not in master_seen:
            mname = lname
        if mname is None:
            legacy_only.append(lname)
            continue
        master_seen.add(mname)
        mrow = master_rows[mname]
        field_diffs = [{"key": k, "legacy": lrow.get(k), "master": mrow.get(k)}
                       for k in _COMPARE_KEYS if lrow.get(k) != mrow.get(k)]
        if (lrow.get("leader") or {}).get("code") != (mrow.get("leader") or {}).get("code"):
            field_diffs.append({"key": "leader",
                                "legacy": (lrow.get("leader") or {}).get("code"),
                                "master": (mrow.get("leader") or {}).get("code")})
        matched.append({
            "legacyBoard": lname, "masterBoard": mname,
            "sectorId": mrow.get("sectorId"),
            "masterBasis": bool(mrow.get("masterBasis")),
            "explain": _explain(lrow, mrow),
            "diffs": field_diffs,
        })
    master_only = sorted(set(master_rows) - master_seen)
    changed = [m for m in matched if m["explain"]]
    # 收盘链封板家数生产链同源重算对照表（legacy 档 count vs master 重算）
    count_changes = []
    for m in matched:
        for d in m["diffs"]:
            if d["key"] == "count" and d["legacy"] != d["master"]:
                count_changes.append({"legacyBoard": m["legacyBoard"],
                                      "masterBoard": m["masterBoard"],
                                      "legacy": d["legacy"], "master": d["master"],
                                      "explain": m["explain"]})
                break
    summary = {
        "rows": len(matched), "changed": len(changed),
        "legacyOnly": legacy_only, "masterOnly": master_only,
        "unresolved": [m["masterBoard"] for m in changed
                       if "unresolved" in m["explain"]],
        "countChanges": count_changes,
    }
    return {"date": date, "ok": True, "summary": summary, "rows": matched,
            "masterMeta": {"membershipBasis": master_doc.get("membershipBasis"),
                           "masterVersion": master_doc.get("masterVersion"),
                           "unresolvedNames": master_doc.get("unresolvedNames")},
            "capture": {"collectionsWritten": sorted({k for k, v in capture._cols.items()
                                                      if v.written})}}


def run_dryrun(db: Any, dates: list[str], dataset_id: str,
               *, write_backup: bool = True) -> dict[str, Any]:
    """多日回放 + 备份落盘；返回汇总（叙事 diff 逐条可解释清单）。"""
    resolver.reset_sector_master_cache()
    assert master_mode() is False, "dry-run 须在 legacy 进程态运行（master 态由回放内部显式切换）"
    results = [dryrun_date(db, d, dataset_id) for d in dates]
    ok_days = [r for r in results if r.get("ok")]
    out = {"dates": dates, "datasetId": dataset_id,
           "days": len(results), "okDays": len(ok_days),
           "totalChanged": sum(r["summary"]["changed"] for r in ok_days),
           "results": results}
    if write_backup:
        _BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        path = _BACKUP_DIR / f"dryrun-{dates[0]}-{dates[-1]}.json" if dates else None
        if path:
            path.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str),
                            encoding="utf-8")
            out["backup"] = str(path)
    return out
