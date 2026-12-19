# -*- coding: utf-8 -*-
"""板块主数据包：实体 / 别名 / 按日成员快照的存储、来源适配、构建与解析。

命名归一、成员定源、主归属与批次时效规则的单一实现位于
backend.analysis.theme.sector_master_rules（纯函数零 I/O）；本包提供存储
读写口（store）、上游镜像只读适配（sources）、按日快照构建（builder）与
唯一解析器（resolver），消费链一律经 resolver 取板块与成员。
"""

from .resolver import (
    event_bucket_names,
    members_of,
    members_of_name,
    primary_index,
    profile,
    reset_sector_master_cache,
    resolve_sector,
    snapshot_for,
)

__all__ = [
    "event_bucket_names",
    "members_of",
    "members_of_name",
    "primary_index",
    "profile",
    "reset_sector_master_cache",
    "resolve_sector",
    "snapshot_for",
]
