# -*- coding: utf-8 -*-
"""MongoDB 集合允许清单与访问扫描器——「非必要不增加数据集」的唯一登记处。

新增集合必须先在本模块登记并在评审中说明必要性：扫描测试对 backend/** 做语法树
检查，凡访问未登记集合名的代码即测试失败。板块域集合分四类：主数据（唯一事实源）、
上游镜像（只读原料，仅采集写方与主数据来源适配可访问）、下游派生档、待删对照。
LEGACY_* 两份现状清单随各链切换逐批清空；待删集合全部 drop 后把 RETIRED_DROP_DONE
置 True，测试随即要求它们零引用。

扫描规则（scan_backend）：
- 库句柄下标：句柄的末段名在 DB_HANDLE_NAMES 内（db["x"]、self._db["x"]）；
- 调用结果下标：get_db()["x"]，字面量须同时符合集合命名族（前缀 + 下划线）；
- 常量定义与引用：名字含 COLLECTION 的赋值取字符串字面量，同文件与跨文件 import
  的引用都归到使用方文件；
- get_collection("x") 调用。
已知盲区：经普通变量间接引用且变量名不含 COLLECTION 的集合名无法静态识别。
"""
from __future__ import annotations

import ast
import re
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

SECTOR_MASTER_COLLECTIONS = (
    "sector_master",
    "sector_master_alias",
    "sector_master_audit",
    "sector_master_snapshot",
)

SECTOR_MIRROR_COLLECTIONS = (
    "jiuyan_action",
    "jiuyan_ai_industry",
    "jiuyan_industry_stocks",
    "kpl_daban_pool",
    "kpl_morning_bidding_raw",
    "theme_stock_mappings",
    "themes",
)

SECTOR_DERIVED_COLLECTIONS = (
    "hotlist_jev_auction_leader_labels",
    "hotlist_jev_auction_leader_selections",
    "hotlist_jev_auction_sector_nodes",
    "hotlist_jev_leader_wzs",
    "hotlist_jev_market_cycle",
    "hotlist_jev_relay_index",
    "hotlist_jev_sector_nodes",
    "hotlist_jev_sector_pulse",
    "hotlist_jev_theme_cycle",
    "hotlist_jev_theme_leader_labels",
    "hotlist_rewrap_pool",
)

SECTOR_RETIRED_COLLECTIONS = (
    "jiuyan_industry_root_mapping",
    "jiuyan_root_alias",
    "sector_industry_mapping",
    "theme_dict_governance",
    "theme_industry_mapping",
)

OTHER_COLLECTIONS = (
    "archive_manifests",
    "backtest_equity_curve",
    "backtest_quality_reports",
    "backtest_result_chunks",
    "backtest_runs",
    "backtest_signals",
    "backtest_trades",
    "big_order_attempts",
    "big_order_current",
    "big_order_revisions",
    "datasets",
    "golden_ranktrend_cases",
    "hotlist_jev_auction_leader_picks",
    "hotlist_jev_auction_open_check",
    "hotlist_jev_crowding_pilot",
    "hotlist_jev_driver_labels",
    "hotlist_jev_label_run_state",
    "hotlist_jev_sentiment",
    "hotlist_jev_zhaban_labels",
    "hotlist_sentiment",
    "jev_market_facts_cache",
    "jiuyan_api_calls",
    "jiuyan_morning_report",
    "kpl_api_calls",
    "kpl_article",
    "kpl_article_calls",
    "kpl_article_meta",
    "kpl_auction_matched",
    "kpl_auction_trial_frozen",
    "kpl_bidding_series",
    "kpl_bidding_series_archive",
    "kpl_live_daily",
    "kpl_mbl_series",
    "kpl_plate_bidding_stocks",
    "kpl_tencent_supplement_live",
    "kpl_theme_calendar",
    "kpl_theme_news",
    "kpl_topic_events",
    "live_refresh_attempts",
    "live_refresh_rounds",
    "live_refresh_state",
    "market_daily_amount",
    "market_daily_limit_down",
    "market_daily_limit_down_stocks",
    "market_daily_rise_stocks",
    "market_quotes_auction",
    "market_true_ladder",
    "migration_audit",
    "optimization_runs",
    "phase_monitor",
    "snapshot_analysis",
    "snapshot_collector_runs",
    "snapshot_collector_state",
    "snapshot_frames",
    "snapshot_records",
    "snapshot_stock_rows",
    "stock_names",
    "theme_factor_frames",
    "theme_market_rows",
    "theme_metadata",
    "theme_quality_reports",
    "theme_signals",
    "theme_stock_exposures",
    "ths_api_calls",
    "ths_flash",
    "ths_flash_meta",
    "trade_journal",
)

# 板块镜像的采集写方（对镜像有写入或由采集入口直接访问的模块）
MIRROR_WRITER_FILES = (
    "backend/operations/auction_bidding_direct.py",
    "backend/operations/backfill_zt_reason_corpus.py",
    "backend/operations/jiuyan_mark_sync.py",
    "backend/operations/jiuyan_store.py",
    "backend/operations/jiuyan_theme_collect.py",
    "backend/operations/jiuyan_theme_store.py",
    "backend/services/kpl_daban_archiver.py",
    "backend/services/theme/mapping_refresh.py",
)

# 数据迁移与备份工具：按集合名整库搬运，不消费板块语义
MIRROR_MAINTENANCE_FILES = (
    "backend/data/migrations/mongodb_migration.py",
)

# 主数据来源适配：唯一有权读板块镜像的非采集模块
MASTER_SOURCE_FILE = "backend/services/theme/sector_master/sources.py"

# 仍在直读板块镜像的业务链文件（现状清单，随各链切换只减不增）
LEGACY_MIRROR_READER_FILES = (
    "backend/analysis/hotlist/auction_board_map.py",
    "backend/analysis/hotlist/rewrap_pool.py",
    "backend/analysis/hotlist/theme_event_digest.py",
    "backend/api/hotlist_jev_limitup_routes.py",
    "backend/data/repositories/mongo_theme_repository.py",
    "backend/market_proxy/concepts.py",
    "backend/operations/auction_bidding_facts.py",
    "backend/operations/auction_morning_selfcheck.py",
    "backend/operations/auction_selection_sources.py",
    "backend/operations/auction_trial_derive.py",
    "backend/operations/backfill_limit_evidence.py",
    "backend/operations/backfill_preflight.py",
    "backend/operations/diagnose_auction_anchor_reestimate.py",
    "backend/operations/jev_label_jiuyan.py",
    "backend/operations/jev_relay_index.py",
    "backend/operations/jev_relay_zhaban_verdict.py",
    "backend/operations/leader_wzs.py",
    "backend/operations/market_cycle.py",
    "backend/operations/peak_revalidate.py",
    "backend/operations/rewrap_pool.py",
    "backend/operations/schedule.py",
    "backend/operations/sector_industry_map.py",
    "backend/operations/sector_nodes.py",
    "backend/operations/theme_cycle.py",
    "backend/operations/theme_leader_baseline.py",
    "backend/operations/theme_leader_label.py",
    "backend/services/jev/jev_limitup_labels.py",
    "backend/services/jev/jiuyan_board.py",
    "backend/services/jev/jiuyan_industry_root.py",
    "backend/services/kpl_lead_service.py",
    "backend/services/market/trial_quote_supplement.py",
    "backend/services/theme/heat_service.py",
    "backend/services/theme/industry_alias.py",
)

# 仍在读待删对照集合的文件（现状清单，随各链切换只减不增）
LEGACY_RETIRED_READER_FILES = (
    "backend/operations/sector_industry_map.py",
    "backend/operations/sector_master.py",
    "backend/services/jev/jiuyan_industry_root.py",
    "backend/services/theme/dict_governance.py",
    "backend/services/theme/industry_alias.py",
    "backend/services/theme/sector_master/proposals.py",
)

RETIRED_DROP_DONE = False

# 库句柄的末段名：凡以这些名字为基的字面量下标都视为集合访问
DB_HANDLE_NAMES = frozenset({"db", "database", "mongo_db", "_db"})

# 调用结果下标认定为集合访问所需的命名族（前缀 + 下划线）
_CALL_SUBSCRIPT_PREFIXES = (
    "backtest", "big_order", "datasets", "golden", "hotlist", "jev", "jiuyan", "kpl",
    "live", "market", "migration", "optimization", "sector", "snapshot", "stock",
    "theme", "ths", "trade",
)

COLLECTION_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
_SCAN_ROOT_REL = "backend"


@dataclass(frozen=True)
class CollectionAccess:
    """一处集合访问：集合名、文件（相对路径，正斜杠）、行号、识别规则。"""

    name: str
    path: str
    line: int
    rule: str


@dataclass
class ScanResult:
    accesses: list[CollectionAccess] = field(default_factory=list)
    errors: list[tuple[str, str]] = field(default_factory=list)

    def names(self) -> set[str]:
        return {a.name for a in self.accesses}

    def files_of(self, name: str) -> set[str]:
        return {a.path for a in self.accesses if a.name == name}


def _module_name(path: Path) -> str:
    parts = list(path.with_suffix("").parts)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _iter_backend_files(root: Path) -> Iterator[Path]:
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if "/__pycache__/" in f"/{rel}/" or rel.startswith("__tests__/") or "/__tests__/" in rel:
            continue
        if rel == "data/collections.py":
            continue
        yield path


def _string_literals(node: ast.expr | None) -> list[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return [node.value]
    if isinstance(node, (ast.Tuple, ast.List, ast.Set)):
        return [e.value for e in node.elts
                if isinstance(e, ast.Constant) and isinstance(e.value, str)]
    return []


def _target_name(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _is_call_subscript_name(literal: str) -> bool:
    return "." not in literal and literal.split("_", 1)[0] in _CALL_SUBSCRIPT_PREFIXES \
        and "_" in literal and bool(COLLECTION_NAME_PATTERN.match(literal))


def scan_backend(root: Path) -> ScanResult:
    """扫描 root（backend 目录）下全部 .py 的集合访问；解析失败记入 errors。"""
    result = ScanResult()
    parsed: list[tuple[Path, str, ast.AST]] = []
    for path in _iter_backend_files(root):
        rel = path.relative_to(root.parent).as_posix()
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                parsed.append((path, rel, ast.parse(path.read_text(encoding="utf-8"))))
        except (SyntaxError, ValueError, UnicodeDecodeError) as exc:
            result.errors.append((rel, f"{type(exc).__name__}: {exc}"))
    const_by_module: dict[tuple[str, str], str] = {}
    per_file: list[tuple[str, ast.AST, dict[str, str], dict[str, tuple[str, str, int]]]] = []
    for path, rel, tree in parsed:
        module = _module_name(path.relative_to(root.parent))
        consts: dict[str, str] = {}
        imports: dict[str, tuple[str, str]] = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports[alias.asname or alias.name] = (alias.name, "", node.lineno)
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    pkg = module.split(".")
                    base = ".".join(pkg[:len(pkg) - node.level] + ([base] if base else []))
                for alias in node.names:
                    imports[alias.asname or alias.name] = (base, alias.name, node.lineno)
            elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    name = _target_name(target)
                    if "COLLECTION" not in name.upper():
                        continue
                    for literal in _string_literals(node.value):
                        consts[name] = literal
                        const_by_module[(module, name)] = literal
                        result.accesses.append(
                            CollectionAccess(literal, rel, node.lineno, "constant"))
        per_file.append((rel, tree, consts, imports))

    def _resolve_const(name: str, consts: dict[str, str],
                       imports: dict[str, tuple[str, str, int]]) -> str | None:
        if name in consts:
            return consts[name]
        if name in imports:
            src_module, orig, _line = imports[name]
            for key in ((src_module + "." + orig, name), (src_module, orig), (src_module, name)):
                if key in const_by_module:
                    return const_by_module[key]
        return None

    for rel, tree, consts, imports in per_file:
        for alias, (src_module, orig, line) in imports.items():
            if "COLLECTION" not in orig.upper():
                continue
            literal = (const_by_module.get((src_module, orig))
                       or const_by_module.get((f"{src_module}.{orig}", alias)))
            if literal is not None:
                result.accesses.append(
                    CollectionAccess(literal, rel, line, "imported_constant"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                    and node.func.attr == "get_collection" and node.args:
                for literal in _string_literals(node.args[0]):
                    result.accesses.append(CollectionAccess(literal, rel, node.lineno,
                                                            "get_collection"))
                continue
            if not isinstance(node, ast.Subscript):
                continue
            sl = node.value
            if isinstance(node.slice, ast.Constant) and isinstance(node.slice.value, str):
                literal = node.slice.value
                handle = (isinstance(sl, ast.Name) and sl.id in DB_HANDLE_NAMES) or \
                         (isinstance(sl, ast.Attribute) and sl.attr in DB_HANDLE_NAMES)
                if handle and COLLECTION_NAME_PATTERN.match(literal):
                    result.accesses.append(CollectionAccess(literal, rel, node.lineno,
                                                            "subscript"))
                elif isinstance(sl, ast.Call) and _is_call_subscript_name(literal):
                    result.accesses.append(CollectionAccess(literal, rel, node.lineno,
                                                            "call_subscript"))
                continue
            name = _target_name(node.slice)
            if not name:
                continue
            attr = node.slice.attr if isinstance(node.slice, ast.Attribute) else name
            if "COLLECTION" not in attr.upper():
                continue
            if isinstance(node.slice, ast.Attribute) and isinstance(node.slice.value, ast.Name) \
                    and node.slice.value.id in imports:
                src_module, orig, _line = imports[node.slice.value.id]
                literal = const_by_module.get((f"{src_module}.{orig}", attr))
            else:
                literal = _resolve_const(name, consts, imports)
            if literal is not None:
                result.accesses.append(CollectionAccess(literal, rel, node.lineno,
                                                        "constant_ref"))
    return result


def all_registered_collections() -> frozenset[str]:
    """允许清单全集（各组之并）。"""
    return frozenset(SECTOR_MASTER_COLLECTIONS + SECTOR_MIRROR_COLLECTIONS
                     + SECTOR_DERIVED_COLLECTIONS + SECTOR_RETIRED_COLLECTIONS
                     + OTHER_COLLECTIONS)


def _self_check() -> None:
    named = {
        "SECTOR_MASTER_COLLECTIONS": SECTOR_MASTER_COLLECTIONS,
        "SECTOR_MIRROR_COLLECTIONS": SECTOR_MIRROR_COLLECTIONS,
        "SECTOR_DERIVED_COLLECTIONS": SECTOR_DERIVED_COLLECTIONS,
        "SECTOR_RETIRED_COLLECTIONS": SECTOR_RETIRED_COLLECTIONS,
        "OTHER_COLLECTIONS": OTHER_COLLECTIONS,
    }
    seen: dict[str, str] = {}
    for label, group in named.items():
        assert list(group) == sorted(set(group)), f"{label} 须升序且不重复"
        for name in group:
            assert COLLECTION_NAME_PATTERN.match(name), f"集合名不合法: {name}"
            assert name not in seen, f"集合 {name} 同时登记在 {seen[name]} 与 {label}"
            seen[name] = label


_self_check()
