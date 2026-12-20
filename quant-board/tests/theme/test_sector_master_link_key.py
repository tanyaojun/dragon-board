# -*- coding: utf-8 -*-
"""跨档关联键（实体 ID 优先、未挂 ID 的旧档行按别名表解析、解析失败退回归一名）单元测试。"""
from __future__ import annotations

from backend.analysis.theme import sector_master_rules as rules
from backend.services.theme.sector_master import resolver


def test_link_key_prefers_row_sector_id(monkeypatch):
    def boom(name, db):
        raise AssertionError("已挂实体 ID 的行不再按名字解析")

    monkeypatch.setattr(resolver, "resolve_sector", boom)
    assert resolver.link_key("任意名", "S1", object()) == "id:S1"
    assert resolver.link_key("任意名", " S1 ", object()) == "id:S1"


def test_link_key_resolves_legacy_row_by_alias_table(monkeypatch):
    # 同一实体的两个别名（新档名与旧档名）经别名表解析到同一实体
    monkeypatch.setattr(resolver, "resolve_sector",
                        lambda name, db: {"sectorId": "S9"} if name in ("旧名", "新名")
                        else None)
    assert resolver.link_key("旧名", None, object()) == "id:S9"
    assert resolver.link_key("旧名", "", object()) == "id:S9"
    # 已挂 ID 的行与未挂 ID、按别名解析出同一实体的旧档行收敛到同一键
    assert resolver.link_key("新名", "S9", object()) == "id:S9"
    assert resolver.link_key("新名", None, object()) == "id:S9"


def test_link_key_unresolved_falls_back_to_normalized_name(monkeypatch):
    monkeypatch.setattr(resolver, "resolve_sector", lambda name, db: None)
    assert resolver.link_key("半导体(3)", None, object()) == "name:半导体"
    assert resolver.link_key("半导体(3)", None, None) == \
        f"name:{rules.normalize_name('半导体(3)')}"
    assert resolver.link_key(None, None, object()) is None
    assert resolver.link_key("  ", None, object()) is None
