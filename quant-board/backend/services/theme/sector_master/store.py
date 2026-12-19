# -*- coding: utf-8 -*-
"""板块主数据存储：实体 / 别名 / 按日快照 / 审计四个集合的读写口。

集合形状：sector_master 实体（_id=sm-NNNN，"_release" 保留给发布文档）、
sector_master_alias 名称注册（_id=归一名）、sector_master_snapshot 按日成员
快照（_id=交易日）、sector_master_audit 操作审计。实体与别名文档的字段构造
在调用方完成，本类只负责落库与读出。

find 的过滤参数仅为性能提示：返回文档可能未经服务端过滤，本类一律在 Python
侧完成过滤与排序，并把文档按完整文档读取。本类自身不缓存；解析器缓存的
联动清理走 reset()。
"""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any

COLLECTION_MASTER = "sector_master"
COLLECTION_ALIAS = "sector_master_alias"
COLLECTION_SNAPSHOT = "sector_master_snapshot"
COLLECTION_AUDIT = "sector_master_audit"
RELEASE_ID = "_release"

_SECTOR_ID = re.compile(r"sm-(\d+)")


class SectorMasterStore:
    """板块主数据读写口（构建链与解析器共用的唯一存储访问层）。"""

    def __init__(self, db: Any) -> None:
        self._db = db

    # ── 实体 ──

    def entities(self, status: str | None = None) -> list[dict]:
        """实体文档全量（可选按 status 过滤），按 _id 升序；发布文档不在此列。"""
        query = {"status": status} if status else None
        docs = list(self._db[COLLECTION_MASTER].find(query))
        rows = [d for d in docs if isinstance(d, dict)
                and d.get("_id") != RELEASE_ID
                and (status is None or d.get("status") == status)]
        rows.sort(key=lambda d: str(d.get("_id") or ""))
        return rows

    def entity(self, sector_id: str) -> dict | None:
        return self._db[COLLECTION_MASTER].find_one({"_id": sector_id})

    def next_sector_id(self) -> str:
        """下一个实体 _id：sm-0001 起 4 位零填充，取现有最大编号 +1。"""
        nums: list[int] = []
        for doc in self.entities():
            matched = _SECTOR_ID.fullmatch(str(doc.get("_id") or ""))
            if matched:
                nums.append(int(matched.group(1)))
        return f"sm-{(max(nums) + 1) if nums else 1:04d}"

    def upsert_entity(self, doc: dict) -> None:
        self._db[COLLECTION_MASTER].replace_one({"_id": doc["_id"]}, doc, upsert=True)

    # ── 别名 ──

    def aliases(self, state: str | None = None) -> list[dict]:
        """别名注册全量（可选按 state 过滤），按 _id 升序。"""
        query = {"state": state} if state else None
        docs = list(self._db[COLLECTION_ALIAS].find(query))
        rows = [d for d in docs if isinstance(d, dict)
                and (state is None or d.get("state") == state)]
        rows.sort(key=lambda d: str(d.get("_id") or ""))
        return rows

    def alias(self, name: str) -> dict | None:
        """单条别名（name 须已按 normalize_name 归一）。"""
        return self._db[COLLECTION_ALIAS].find_one({"_id": name})

    def upsert_alias(self, doc: dict) -> None:
        self._db[COLLECTION_ALIAS].replace_one({"_id": doc["_id"]}, doc, upsert=True)

    # ── 发布与快照 ──

    def release(self) -> dict | None:
        """发布文档（version/publishedAt/gates）；未发布返回 None。"""
        return self._db[COLLECTION_MASTER].find_one({"_id": RELEASE_ID})

    def write_release(self, doc: dict) -> None:
        doc = dict(doc)
        doc["_id"] = RELEASE_ID
        self._db[COLLECTION_MASTER].replace_one({"_id": RELEASE_ID}, doc, upsert=True)

    def snapshot(self, date: str) -> dict | None:
        return self._db[COLLECTION_SNAPSHOT].find_one({"_id": str(date)})

    def latest_snapshot(self, up_to: str | None = None) -> dict | None:
        """_id ≤ up_to 的最新一档（不取未来）；无 up_to 时取全库最新档。"""
        ids = sorted(str(d.get("_id")) for d in self._db[COLLECTION_SNAPSHOT].find(None, {"_id": 1})
                     if isinstance(d, dict) and d.get("_id") is not None
                     and (up_to is None or str(d.get("_id")) <= str(up_to)))
        if not ids:
            return None
        return self.snapshot(ids[-1])

    def write_snapshot(self, doc: dict) -> None:
        """按日快照只写一次（insert 语义）：当日档已存在时不覆盖，幂等。"""
        if self.snapshot(str(doc.get("_id") or "")) is None:
            self._db[COLLECTION_SNAPSHOT].insert_one(doc)

    def replace_snapshot(self, doc: dict) -> None:
        """显式重算替换当日档（force 路径专用）。"""
        self._db[COLLECTION_SNAPSHOT].replace_one({"_id": doc["_id"]}, doc, upsert=True)

    # ── 审计与缓存联动 ──

    def audit(self, action: str, target: str, before: Any = None, after: Any = None,
              operator: str = "system", batch: str | None = None) -> None:
        """追加一条操作审计（导入/发布/构建/重算共用）。"""
        self._db[COLLECTION_AUDIT].insert_one({
            "at": datetime.now().isoformat(timespec="seconds"),
            "action": action,
            "target": target,
            "before": before,
            "after": after,
            "operator": operator,
            "batch": batch,
        })

    def reset(self) -> None:
        """联动清理解析器进程内缓存（换库 / 导入发布后刷新用）。"""
        from backend.services.theme.sector_master import resolver
        resolver.reset_sector_master_cache()
