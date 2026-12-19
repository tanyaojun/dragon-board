# -*- coding: utf-8 -*-
"""板块主数据影子对比（只读）：legacy 归属/成员 vs master 解析/成员，同轴出一致率。

三路对照，全部只读、不改任何行为：①试盘池逐码 legacy board vs master 主归属；
②收盘节点档板块名两边的解析与成员规模；③竞价龙头档板块名解析。归一等值按
normalize_name 比较；快照解析一律只读（不触发当日档懒构建）。试盘行经共享读
helper（load_trial_rows）读取：冻结档缺席的日期会按该 helper 的幂等规则补写
试盘冻结缓存（kpl_auction_trial_frozen）。对照结果落
data/backups/sector_master/shadow-<日期>.json，不进业务库。
"""
from __future__ import annotations

import json
from datetime import date as _date
from pathlib import Path
from typing import Any

from backend.analysis.theme import sector_master_rules as rules
from backend.services.theme.sector_master import sources
from backend.services.theme.sector_master.resolver import (
    members_of_name,
    primary_index,
    resolve_sector,
)

_BACKUP_DIR = Path(__file__).resolve().parents[2] / "data" / "backups" / "sector_master"


def _norm(value: Any) -> str:
    return rules.normalize_name(value)


def compare_trial(attribution: dict, primary: dict, codes: list[str]) -> dict:
    """试盘池逐码归属对比（纯函数）。

    legacy=board_attribution 的 board 主名；master=快照 primary 主归属标准名。
    一致 = 两者归一相等且都非空。分类：agree / different / legacy_only /
    master_only / neither。
    """
    buckets: dict[str, list[str]] = {"agree": [], "different": [], "legacyOnly": [],
                                     "masterOnly": [], "neither": []}
    diffs: list[dict] = []
    for code in codes:
        legacy = _norm((attribution.get(code) or {}).get("board"))
        master = _norm(primary.get(code))
        if not legacy and not master:
            buckets["neither"].append(code)
        elif legacy and master:
            if legacy == master:
                buckets["agree"].append(code)
            else:
                buckets["different"].append(code)
                diffs.append({"code": code, "legacy": legacy, "master": master,
                              "kind": "different"})
        elif legacy:
            buckets["legacyOnly"].append(code)
            diffs.append({"code": code, "legacy": legacy, "master": "", "kind": "legacy_only"})
        else:
            buckets["masterOnly"].append(code)
            diffs.append({"code": code, "legacy": "", "master": master, "kind": "master_only"})
    compared = len(buckets["agree"]) + len(buckets["different"]) \
        + len(buckets["legacyOnly"]) + len(buckets["masterOnly"])
    rate = (len(buckets["agree"]) / compared) if compared else None
    return {"codes": len(codes), "agree": len(buckets["agree"]),
            "different": len(buckets["different"]),
            "legacyOnly": len(buckets["legacyOnly"]),
            "masterOnly": len(buckets["masterOnly"]),
            "neither": len(buckets["neither"]),
            "agreementRate": round(rate, 4) if rate is not None else None,
            "diffs": diffs}


def _board_resolution(names: list[str], date: str, db: Any,
                      legacy_members: dict[str, set]) -> dict:
    """板块名集合两边的解析与成员规模对比。"""
    rows: list[dict] = []
    resolved = 0
    for name in sorted({n for n in (_norm(x) for x in names) if n}):
        master = resolve_sector(name, db)
        m_n = None
        if master is not None:
            members = members_of_name(name, date, db, allow_lazy=False)
            # 快照缺席 → masterN=None（缺席≠0，不与「已解析且 0 成员」混同）
            m_n = None if members is None else int(members.get("n") or 0)
            resolved += 1
        legacy_n = len(legacy_members.get(name) or set()) if name in legacy_members else None
        rows.append({"name": name, "masterResolved": master is not None,
                     "masterType": (master or {}).get("type"), "masterN": m_n,
                     "legacyN": legacy_n,
                     "nDiff": (None if m_n is None or legacy_n is None
                               else abs(m_n - legacy_n))})
    return {"names": len(rows), "masterResolved": resolved,
            "scaleDiffRows": sum(1 for r in rows if r["nDiff"] is not None),
            "rows": rows}


def shadow(db: Any, date: str) -> dict:
    """单日三路影子对比（只读）。"""
    from backend.operations.auction_trial_derive import load_trial_rows
    from backend.services.jev import jiuyan_board

    out: dict[str, Any] = {"ok": True, "date": date}
    trial_rows, trial_meta = load_trial_rows(db, date)
    codes = sorted(trial_rows or {})
    attribution = jiuyan_board.board_attribution(db, trial_rows or {}, date)
    primary, primary_meta = primary_index(date, db, allow_lazy=False)
    result = compare_trial(attribution, primary, codes)
    # 差异分类：legacy 根名在 master 里的成员集包含该码 = 同分支的更细子板归属
    # （master 主归属取最具体的节点实体），不算口径分歧
    sub = 0
    members_cache: dict[str, set] = {}
    for d in result["diffs"]:
        if d["kind"] != "different":
            continue
        root = d["legacy"]
        if root not in members_cache:
            members = members_of_name(root, date, db, allow_lazy=False) or {}
            members_cache[root] = {str(c) for c in members.get("codes") or []}
        if rules.code6(d["code"]) in members_cache[root]:
            d["kind"] = "subBoard"
            sub += 1
    result["subBoard"] = sub
    result["different"] -= sub
    comparable = (result["agree"] + sub + result["different"]
                  + result["legacyOnly"] + result["masterOnly"])
    result["comparable"] = comparable
    result["agreeOrSubRate"] = (round((result["agree"] + sub) / comparable, 4)
                                if comparable else None)
    out["trial"] = {"meta": trial_meta, "primaryMeta": primary_meta, **result}
    # 差值列（合同 §11）：试盘池逐码的归属修复方向计数（板块名成员规模差见
    # closeBoards/leaderBoards 的 nDiff 行级列与 scaleDiffRows 计数）
    out["diffSummary"] = {
        "legacyMissingMasterHas": result["masterOnly"],
        "legacyHasMasterMissing": result["legacyOnly"],
    }
    # 六路名字同轴核对：本脚本取数面只有试盘池/收盘节点档/竞价龙头档三路，
    # 六路 API 读口的同行核对无原料，如实写不可考
    out["sixWayNameAxisCheck"] = {
        "status": "不可考",
        "reason": "影子对比取数面仅试盘池/收盘节点档/竞价龙头档三路，"
                  "六路 API 读口的同行核对原料不在本脚本取数范围",
    }

    # 收盘节点档板块名：legacy 成员 = board_index 主归属并集（一股一板）
    node_rows: list[str] = []
    for d in db["hotlist_jev_sector_nodes"].find({"tradingDate": date}):
        for r in (d.get("rows") or []):
            if isinstance(r, dict) and r.get("board"):
                node_rows.append(str(r["board"]))
        for r in (d.get("aggExtraRows") or []):
            if isinstance(r, dict) and r.get("board"):
                node_rows.append(str(r["board"]))
    try:
        b_idx, _meta = jiuyan_board.board_index(db)
        legacy_index_error = None
    except Exception as exc:  # noqa: BLE001 — legacy 侧读失败按空处理并显式标记
        b_idx = {}
        legacy_index_error = f"{type(exc).__name__}: {exc}"
    out["legacyIndexError"] = legacy_index_error
    legacy_by_root: dict[str, set] = {}
    for code, root in (b_idx or {}).items():
        legacy_by_root.setdefault(_norm(root), set()).add(str(code))
    out["closeBoards"] = _board_resolution(node_rows, date, db, legacy_by_root)

    # 竞价龙头档板块名
    leader_rows: list[str] = []
    for d in db["hotlist_jev_auction_leader_labels"].find(
            {"docKind": "sector", "tradingDate": date}):
        if d.get("board"):
            leader_rows.append(str(d["board"]))
    out["leaderBoards"] = _board_resolution(leader_rows, date, db, legacy_by_root)
    return out


def run_shadow(date: str | None = None, *, save: bool = True) -> dict:
    """CLI 入口：跑单日影子对比并落备份目录。"""
    from backend.data.repositories.repository_factory import get_runtime_mongodb_database
    date = str(date or _date.today().isoformat()).strip()
    try:
        out = shadow(get_runtime_mongodb_database(), date)
    except Exception as exc:  # noqa: BLE001 — 结构化返回不抛
        return {"ok": False, "date": date, "reason": f"{type(exc).__name__}: {exc}"}
    if save:
        _BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        path = _BACKUP_DIR / f"shadow-{date}.json"
        path.write_text(json.dumps(out, ensure_ascii=False, indent=1, default=str),
                        encoding="utf-8")
        out["savedTo"] = str(path)
    return out
