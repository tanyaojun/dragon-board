# -*- coding: utf-8 -*-
"""板块主数据切换观察期只读工具。

逐交易日披露六路档的 master 挂载状态与缺口事实：主数据快照/注册表、竞价节点档、
竞价/题材两套打标档、收盘节点档、接力档、题材周期档。signals 只陈述事实不做裁决。
观察起点缺省自动侦测（收盘节点档最早 membershipBasis=sector_master 的日期），
--since 显式覆盖；侦测不到即非零退出且不落产物。零写库：主数据快照一律
allow_lazy=False，各档集合全部只读；--json 结果落 data/backups/sector_master/
（对照产物，不进业务库）。键缺席（档尚未带 master 键）按未挂载如实披露，不当错误；
集合读失败与集合为空分开上报（读失败不当「未挂载/链停」事实源）。
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from backend.analysis.hotlist.jev_driver_ammo import _usage_tokens
from backend.services.theme.sector_master import sources
from backend.services.theme.sector_master.resolver import (
    registry as _registry,
    reset_sector_master_cache,
    snapshot_for,
)

CLOSE_NODES_COLLECTION = "hotlist_jev_sector_nodes"
AUCTION_NODES_COLLECTION = "hotlist_jev_auction_sector_nodes"
AUCTION_LABELS_COLLECTION = "hotlist_jev_auction_leader_labels"
THEME_LABELS_COLLECTION = "hotlist_jev_theme_leader_labels"
RELAY_COLLECTION = "hotlist_jev_relay_index"
CYCLE_COLLECTION = "hotlist_jev_theme_cycle"

MASTER_BASIS = "sector_master"

_BACKUP_DIR = Path(__file__).resolve().parents[2] / "data" / "backups" / "sector_master"


def _find_all(db: Any, collection: str, errors: dict[str, str]) -> list[dict]:
    """整集合读取；读失败按空表返回并记 {集合: 异常类型}，不与集合为空混同。"""
    try:
        return [d for d in db[collection].find() if isinstance(d, dict)]
    except Exception as exc:  # noqa: BLE001 — 读失败不阻断观察，失败原因随输出上报
        errors[collection] = type(exc).__name__
        return []


def _doc_date(doc: dict) -> str:
    day = str(doc.get("tradingDate") or "").strip()
    if day:
        return day
    return str(doc.get("_id") or "").split(":", 1)[0].strip()


def detect_switch_start(db: Any) -> tuple[str | None, dict[str, str]]:
    """切换起点自动侦测：收盘节点档最早带 membershipBasis=sector_master 的日期。

    返回 (起点 | None, 读失败集合)；读失败与「确实无 master 档」由调用方区分陈述。
    """
    errors: dict[str, str] = {}
    days = sorted({_doc_date(d) for d in _find_all(db, CLOSE_NODES_COLLECTION, errors)
                   if d.get("membershipBasis") == MASTER_BASIS} - {""})
    return (days[0] if days else None), errors


def trading_axis(db: Any, since: str, days: int) -> tuple[list[str], dict[str, str]]:
    """交易日窗口轴（口径同 theme_leader_baseline.board_count_history：
    jiuyan_action final 档交易日，≥since 升序取前 days 个）；轴源读失败随 errors 上报。"""
    axis = sources.trading_dates(db, start=since)
    return list(axis)[:days], dict(axis.errors)


def _node_section(doc: dict | None, *, row_keys_missing: list[str]) -> dict:
    """节点档披露段（收盘/竞价共用骨架）；键缺席按未挂载披露。"""
    if doc is None:
        return {"present": False, "status": None, "membershipBasis": None,
                "masterVersion": None, "unresolvedNames": None,
                "rows": None, "sectorIdMissingRows": None,
                "seriesBasis": None, "seriesBasisMixed": None,
                "meta": {}, "missingRowKeys": row_keys_missing}
    rows = [r for r in (doc.get("rows") or []) if isinstance(r, dict)]
    series = doc.get("seriesBasis")
    unresolved = doc.get("unresolvedNames")
    return {
        "present": True,
        "status": doc.get("status"),
        "membershipBasis": doc.get("membershipBasis"),
        "masterVersion": doc.get("masterVersion"),
        "unresolvedNames": len(unresolved) if isinstance(unresolved, list) else None,
        "rows": len(rows),
        "sectorIdMissingRows": sum(1 for r in rows if not r.get("sectorId")),
        "seriesBasis": series if isinstance(series, dict) else None,
        "seriesBasisMixed": series.get("mixed") if isinstance(series, dict) else None,
        "meta": doc.get("meta") if isinstance(doc.get("meta"), dict) else {},
        "missingRowKeys": row_keys_missing,
    }


def _label_section(docs: list[dict], *, current_version: str | None) -> dict:
    """打标档披露段：status / membershipBasis / masterVersion 分布、sectorId 覆盖、
    degraded 档的 usage 记账（usage 非对象=未知；tokens 为 0=零 usage）。"""
    status = Counter(str(d.get("status") or "absent") for d in docs)
    basis = Counter(str(d.get("membershipBasis") or "absent") for d in docs)
    version = Counter(str(d.get("masterVersion") or "absent") for d in docs)
    degraded = [d for d in docs if d.get("status") == "degraded"]
    mismatched = sorted({str(d.get("masterVersion")) for d in docs
                         if current_version is not None
                         and d.get("masterVersion") not in (None, current_version)})
    return {
        "docs": len(docs),
        "statusDist": dict(sorted(status.items())),
        "membershipBasisDist": dict(sorted(basis.items())),
        "masterVersionDist": dict(sorted(version.items())),
        "sectorIdMissingDocs": sum(1 for d in docs if not d.get("sectorId")),
        "degradedUsageUnknown": sum(1 for d in degraded
                                    if d.get("usageUnknown") is True
                                    or not isinstance(d.get("usage"), dict)),
        "degradedZeroUsage": sum(1 for d in degraded
                                 if isinstance(d.get("usage"), dict)
                                 and _usage_tokens(d.get("usage")) <= 0),
        "supersededDocs": sum(1 for d in docs if d.get("leaderSuperseded")),
        "versionsMismatchCurrent": mismatched,
    }


def _relay_section(doc: dict | None) -> dict:
    if doc is None:
        return {"present": False, "status": None, "membershipBasis": None,
                "masterVersion": None, "unresolvedNames": None,
                "sectorRows": None, "sectorIdMissingRows": None}
    sectors = [r for r in ((doc.get("relayStructure") or {}).get("sectors") or [])
               if isinstance(r, dict)]
    unresolved = doc.get("unresolvedNames")
    return {
        "present": True,
        "status": doc.get("status"),
        "membershipBasis": doc.get("membershipBasis"),
        "masterVersion": doc.get("masterVersion"),
        "unresolvedNames": len(unresolved) if isinstance(unresolved, list) else None,
        "sectorRows": len(sectors),
        "sectorIdMissingRows": sum(1 for r in sectors if not r.get("sectorId")),
    }


def _cycle_section(docs: list[dict]) -> dict:
    return {"docs": len(docs),
            "sectorIdMissingDocs": sum(1 for d in docs if not d.get("sectorId")),
            "aliasMergedDocs": sum(1 for d in docs if d.get("sourceNames"))}


def observe_day(db: Any, day: str, *, current_version: str | None,
                registry_error: str | None = None) -> dict:
    """单日六路档披露（只读）；readFailed=当日读失败的集合（与档缺席分开陈述）。"""
    errors: dict[str, str] = {}
    close_docs = [d for d in _find_all(db, CLOSE_NODES_COLLECTION, errors)
                  if _doc_date(d) == day and str(d.get("_id") or "").endswith(":SECTOR_NODES")]
    auction_docs = [d for d in _find_all(db, AUCTION_NODES_COLLECTION, errors)
                    if _doc_date(d) == day]
    auction_doc = auction_docs[0] if auction_docs else None
    relay_docs = [d for d in _find_all(db, RELAY_COLLECTION, errors)
                  if str(d.get("_id") or "") == f"{day}:RELAY"]
    cycle_docs = [d for d in _find_all(db, CYCLE_COLLECTION, errors)
                  if _doc_date(d) == day]
    auction_labels = [d for d in _find_all(db, AUCTION_LABELS_COLLECTION, errors)
                      if _doc_date(d) == day]
    theme_labels = [d for d in _find_all(db, THEME_LABELS_COLLECTION, errors)
                    if _doc_date(d) == day]
    snap = snapshot_for(day, db, allow_lazy=False)
    master = {
        "present": snap is not None,
        "snapshotDate": str(snap.get("_id")) if snap else None,
        "stale": bool(snap) and str(snap.get("_id")) != day,
        "registryVersion": current_version,
        "registryReadError": registry_error,
    }
    close = _node_section(close_docs[0] if close_docs else None,
                          row_keys_missing=[])
    auction = _node_section(auction_doc, row_keys_missing=[])
    meta = auction.get("meta") or {}
    auction.update({
        "masterUnavailable": meta.get("masterUnavailable"),
        "masterStale": meta.get("masterStale"),
        "membershipSnapshotDate": meta.get("membershipSnapshotDate"),
    })
    return {"date": day, "errors": dict(errors),
            "readFailed": sorted(errors),
            "master": master,
            "closeNodes": close,
            "auctionNodes": auction,
            "auctionLabels": _label_section(auction_labels,
                                            current_version=current_version),
            "themeLabels": _label_section(theme_labels,
                                          current_version=current_version),
            "relay": _relay_section(relay_docs[0] if relay_docs else None),
            "themeCycle": _cycle_section(cycle_docs)}


def _label_mismatch_signals(day: str, section: dict, name: str,
                            current_version: str | None) -> list[dict]:
    out = []
    for v in section.get("versionsMismatchCurrent") or []:
        out.append({"date": day, "kind": "master_version_mismatch",
                    "detail": f"{name} masterVersion={v} ≠ 当前注册表版本 {current_version}"})
    return out


def _collect_signals(day_rows: list[dict], *, switch_start: str | None,
                     registry_error: str | None,
                     current_version: str | None) -> list[dict]:
    """事实信号（只陈述，不设阈值不下结论）。

    当日读失败的集合不产出「链停/缺档」信号（读失败不是链的事实，随 errors 上报）；
    「切换起点后旧基准」只以自动侦测起点为依据（--since 手给起点不作为该判定依据）。
    """
    signals: list[dict] = []
    if registry_error:
        signals.append({"date": None, "kind": "registry_read_failed",
                        "detail": f"主数据注册表读失败：{registry_error}"})
    prev: dict | None = None
    for row in day_rows:
        day = row["date"]
        failed = set(row.get("readFailed") or [])
        if CLOSE_NODES_COLLECTION not in failed \
                and not row["closeNodes"]["present"]:
            signals.append({"date": day, "kind": "close_nodes_missing",
                            "detail": "交易日缺收盘节点档（收盘链停）"})
        if AUCTION_NODES_COLLECTION not in failed \
                and not row["auctionNodes"]["present"]:
            signals.append({"date": day, "kind": "auction_nodes_missing",
                            "detail": "交易日缺竞价节点档（竞价链停）"})
        if row["master"]["stale"] or not row["master"]["present"]:
            state = ("快照缺席" if not row["master"]["present"]
                     else f"回落 {row['master']['snapshotDate']}")
            signals.append({"date": day, "kind": "master_snapshot_unavailable",
                            "detail": f"主数据快照非当日档：{state}"})
        if row["auctionNodes"].get("masterUnavailable"):
            signals.append({"date": day, "kind": "master_unavailable",
                            "detail": ("竞价节点档 meta.masterUnavailable="
                                       f"{row['auctionNodes']['masterUnavailable']}")})
        for arch, name in (("closeNodes", "收盘节点档"),
                           ("auctionNodes", "竞价节点档"),
                           ("relay", "接力档")):
            v = row[arch].get("masterVersion")
            if v is not None and current_version is not None \
                    and str(v) != str(current_version):
                signals.append({"date": day, "kind": "master_version_mismatch",
                                "detail": (f"{name} masterVersion={v} ≠ "
                                           f"当前注册表版本 {current_version}")})
        for arch, name in (("closeNodes", "收盘节点档"),
                           ("auctionNodes", "竞价节点档")):
            if switch_start is not None and arch not in failed \
                    and row[arch]["present"] \
                    and row[arch]["membershipBasis"] is None \
                    and day >= switch_start:
                signals.append({"date": day,
                                "kind": "node_doc_without_membership_basis",
                                "detail": f"{name} 无 membershipBasis（切换起点后仍为旧基准）"})
        signals.extend(_label_mismatch_signals(day, row["auctionLabels"], "竞价打标档",
                                               current_version))
        signals.extend(_label_mismatch_signals(day, row["themeLabels"], "题材打标档",
                                               current_version))
        if prev is not None:
            for arch, name in (("closeNodes", "收盘节点档"),
                               ("auctionNodes", "竞价节点档"),
                               ("relay", "接力档")):
                a = prev[arch].get("unresolvedNames")
                b = row[arch].get("unresolvedNames")
                if a is not None and b is not None and a != b:
                    signals.append({"date": day, "kind": "unresolved_names_changed",
                                    "detail": f"{name} unresolvedNames {a}→{b}"})
        prev = row
    return signals


def observe(db: Any, *, since: str | None = None, days: int = 5) -> dict:
    """观察期汇总（只读；入参 days=观察交易日数）。"""
    reset_sector_master_cache()
    detected, detect_errors = detect_switch_start(db)
    switch_start = str(since or "").strip() or detected
    if not switch_start:
        if detect_errors:
            reason = ("切换起点侦测读失败：" + json.dumps(detect_errors, ensure_ascii=False)
                      + "（未给 --since，不落产物）")
        else:
            reason = ("未侦测到切换：收盘节点档无 membershipBasis=sector_master 的档，"
                      "且未给 --since（不落产物）")
        return {"ok": False, "reason": reason,
                "detectErrors": detect_errors, "savedTo": None}
    axis, axis_errors = trading_axis(db, switch_start, max(1, int(days)))
    reg = _registry(db)
    reg_error = reg.get("reason")
    current_version = reg.get("version")
    day_rows = [observe_day(db, day, current_version=current_version,
                            registry_error=reg_error) for day in axis]
    errors: dict[str, str] = dict(axis_errors)
    for row in day_rows:
        for col, exc in (row.get("errors") or {}).items():
            errors.setdefault(col, exc)
    signals = _collect_signals(day_rows, switch_start=detected,
                               registry_error=reg_error,
                               current_version=current_version)
    return {"ok": True,
            "switchStart": switch_start,
            "autoDetectedStart": detected,
            "since": switch_start,
            "days": max(1, int(days)),
            "axis": axis,
            "axisErrors": axis_errors,
            "registryVersion": current_version,
            "registryReadError": reg_error,
            "observedDays": len(axis),
            "daysComplete": bool(axis) and len(axis) >= max(1, int(days)),
            "daysRows": day_rows,
            "signals": signals,
            "errors": errors,
            "savedTo": None}


def render_lines(out: dict) -> list[str]:
    """中文表格（stdout；键缺席=未挂载如实以 - 显示）。"""
    lines: list[str] = []
    head = ("板块主数据切换观察  since={switchStart}  自动侦测起点={auto}  "
            "窗口 {days} 交易日  注册表版本 {ver}").format(
        switchStart=out.get("switchStart") or "-",
        auto=str(out.get("autoDetectedStart") or "-"),
        days=out.get("days"),
        ver=str(out.get("registryVersion") or ("读取失败" if out.get("registryReadError") else "draft")))
    lines.append(head)
    if not out.get("ok"):
        lines.append(str(out.get("reason")))
        return lines
    lines.append("日期         快照        收盘节点档                  竞价节点档                  "
                 "竞价打标    题材打标    接力    周期    信号")
    for row in out.get("daysRows") or []:
        master = "缺席" if not row["master"]["present"] else (
            "当日" if not row["master"]["stale"] else f"旧{row['master']['snapshotDate']}")
        close = _node_cell(row["closeNodes"])
        auction = _node_cell(row["auctionNodes"])
        al = _label_cell(row["auctionLabels"])
        tl = _label_cell(row["themeLabels"])
        relay = "-" if not row["relay"]["present"] else (
            f"{row['relay'].get('membershipBasis') or '-'}/"
            f"{row['relay'].get('masterVersion') or '-'} 行{row['relay'].get('sectorRows')}"
            f" 未解{row['relay'].get('unresolvedNames') if row['relay'].get('unresolvedNames') is not None else '-'}"
            f" 缺{row['relay'].get('sectorIdMissingRows') if row['relay'].get('sectorIdMissingRows') is not None else '-'}")
        cyc = str(row["themeCycle"]["docs"])
        day_signals = [s for s in out.get("signals") or [] if s.get("date") == row["date"]]
        lines.append(f"{row['date']}  {master:<8}  {close:<24}  {auction:<24}  "
                     f"{al:<10} {tl:<10} {relay}  {cyc}  {len(day_signals)}")
    lines.append(f"汇总：已观察 {out.get('observedDays')}/{out.get('days')} 交易日"
                 + ("（窗口已满）" if out.get("daysComplete") else "（窗口未满）"))
    signals = out.get("signals") or []
    if not signals:
        lines.append("signals：无")
    else:
        lines.append(f"signals：{len(signals)} 条（只陈述事实，不设阈值）")
        for s in signals:
            lines.append(f"  [{s.get('date') or '-'}] {s.get('kind')}  {s.get('detail')}")
    if out.get("errors"):
        lines.append(f"读失败集合：{json.dumps(out['errors'], ensure_ascii=False)}")
    return lines


def _node_cell(sec: dict) -> str:
    if not sec.get("present"):
        return "缺档"
    basis = sec.get("membershipBasis") or "-"
    version = sec.get("masterVersion") or "-"
    unresolved = sec.get("unresolvedNames")
    unresolved = "-" if unresolved is None else str(unresolved)
    mixed = sec.get("seriesBasisMixed")
    mixed_s = "-" if mixed is None else ("混" if mixed else "纯")
    return (f"{basis}/{version} 行{sec.get('rows')} 未解{unresolved} "
            f"缺{sec.get('sectorIdMissingRows')} 序列{mixed_s}")


def _label_cell(sec: dict) -> str:
    degraded = (sec.get("statusDist") or {}).get("degraded", 0)
    return (f"{sec.get('docs')}档 降{degraded}"
            f" 零u{sec.get('degradedZeroUsage', 0)}"
            f"/未{sec.get('degradedUsageUnknown', 0)}")


def save_json(out: dict) -> Path:
    """结果落 data/backups/sector_master/observe-<起>-<止>.json（对照产物，不进业务库）；
    savedTo 随文件内容一并落盘。"""
    _BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    axis = out.get("axis") or []
    last = axis[-1] if axis else out.get("since") or "unknown"
    path = _BACKUP_DIR / f"observe-{out.get('since')}-{last}.json"
    out["savedTo"] = str(path)
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str),
                    encoding="utf-8")
    return path


def run_cli(args: Any) -> int:
    """sector_master observe 子命令入口（只读；侦测不到切换非零退出）。"""
    from backend.data.repositories.repository_factory import get_runtime_mongodb_database
    out = observe(get_runtime_mongodb_database(), since=args.since,
                  days=max(1, int(getattr(args, "days", 5) or 5)))
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001 — 环境不支持时按默认编码输出
        pass
    for line in render_lines(out):
        print(line)
    if getattr(args, "json", False) and out.get("ok"):
        path = save_json(out)
        print(f"结果已落盘：{path}")
    return 0 if bool(out.get("ok")) else 1


if __name__ == "__main__":  # pragma: no cover — 诊断直跑入口（与 CLI 子命令同语义）
    import argparse
    ap = argparse.ArgumentParser(description="板块主数据切换观察期只读工具")
    ap.add_argument("--since", default=None)
    ap.add_argument("--days", type=int, default=5)
    ap.add_argument("--json", action="store_true")
    sys.exit(run_cli(ap.parse_args()))
