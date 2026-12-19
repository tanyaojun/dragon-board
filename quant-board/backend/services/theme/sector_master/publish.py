# -*- coding: utf-8 -*-
"""板块主数据发布：质检门禁全过后写发布版本戳，不过门不发版。"""
from __future__ import annotations

import re
from datetime import date as _date
from typing import Any

from backend.services.theme.sector_master import documents
from backend.services.theme.sector_master import qa as qa_mod
from backend.services.theme.sector_master.builder import build_snapshot
from backend.services.theme.sector_master.store import SectorMasterStore

_VERSION = re.compile(r"^v(\d+)(?:\.(\d+))?$")


def _next_version(release: dict | None) -> str:
    """下一个发布版本：首个为 v1，其后小版本号 +1（v1 → v1.1 → v1.2…）。"""
    matched = _VERSION.match(str((release or {}).get("version") or ""))
    if not matched:
        return "v1"
    return f"v{matched.group(1)}.{int(matched.group(2) or 0) + 1}"


def publish(db: Any, *, date: str | None = None, operator: str = "system") -> dict:
    """发布：缺当日快照先构建 → 质检全过 → 写发布文档与审计 → 清解析器缓存。"""
    date = str(date or _date.today().isoformat()).strip()
    store = SectorMasterStore(db)
    if store.snapshot(date) is None:
        built = build_snapshot(db, date, built_by="manual")
        if not built.get("ok"):
            return {"ok": False, "date": date,
                    "reason": str(built.get("reason") or "build_failed")}
    report = qa_mod.evaluate(db, date)
    gates = report.get("gates") or {}
    if not report.get("ok") or not report.get("pass"):
        failing = [name for name, gate in gates.items() if not gate.get("pass")]
        return {"ok": False, "date": date,
                "reason": report.get("reason") or f"qa_failed: {','.join(failing)}",
                "failedGates": failing, "gates": gates, "summary": report.get("summary")}
    previous = store.release()
    version = _next_version(previous)
    store.write_release({"version": version, "publishedAt": documents.now_iso(),
                         "gates": gates, "snapshotDate": date})
    store.audit("publish", target=version,
                before={"version": (previous or {}).get("version")},
                after={"version": version}, operator=operator)
    store.reset()
    return {"ok": True, "version": version, "gates": gates, "date": date}
