# -*- coding: utf-8 -*-
"""全库集合允许清单守卫（「非必要不增加数据集」）：语法树扫描 backend/** 的集合访问。"""
from __future__ import annotations

import time
from pathlib import Path

import pytest

from backend.data import collections as reg

_BACKEND_ROOT = Path(__file__).resolve().parents[2] / "backend"


@pytest.fixture(scope="module")
def scan():
    started = time.monotonic()
    result = reg.scan_backend(_BACKEND_ROOT)
    result.elapsed = time.monotonic() - started
    return result


def test_scan_parses_everything_and_is_fast(scan):
    assert scan.errors == [], scan.errors
    assert scan.accesses, "扫描结果为空：扫描规则失效"
    assert scan.elapsed < 60.0, f"扫描耗时 {scan.elapsed:.1f}s"


def test_registry_is_well_formed():
    groups = {
        "SECTOR_MASTER_COLLECTIONS": reg.SECTOR_MASTER_COLLECTIONS,
        "SECTOR_MIRROR_COLLECTIONS": reg.SECTOR_MIRROR_COLLECTIONS,
        "SECTOR_DERIVED_COLLECTIONS": reg.SECTOR_DERIVED_COLLECTIONS,
        "SECTOR_RETIRED_COLLECTIONS": reg.SECTOR_RETIRED_COLLECTIONS,
        "OTHER_COLLECTIONS": reg.OTHER_COLLECTIONS,
    }
    seen: dict[str, str] = {}
    for label, group in groups.items():
        assert list(group) == sorted(set(group)), label
        for name in group:
            assert reg.COLLECTION_NAME_PATTERN.match(name), name
            assert seen.setdefault(name, label) == label, f"{name} 重复登记"
    assert reg.all_registered_collections() == frozenset(seen)


def test_every_accessed_collection_is_registered(scan):
    unregistered = sorted(scan.names() - reg.all_registered_collections())
    assert unregistered == [], (
        f"未登记的集合名 {unregistered}：新增数据集须先在 backend/data/collections.py 登记"
        "并说明必要性")


def test_registered_collections_are_still_accessed(scan):
    stale = sorted(reg.all_registered_collections() - scan.names())
    assert stale == [], f"已登记但代码里不再访问的集合名（清单腐化）: {stale}"


def test_mirror_collections_only_touched_by_allowed_files(scan):
    allowed = (set(reg.MIRROR_WRITER_FILES) | set(reg.MIRROR_MAINTENANCE_FILES)
               | {reg.MASTER_SOURCE_FILE} | set(reg.LEGACY_MIRROR_READER_FILES))
    offenders = {}
    for name in reg.SECTOR_MIRROR_COLLECTIONS:
        extra = sorted(scan.files_of(name) - allowed)
        if extra:
            offenders[name] = extra
    assert offenders == {}, (
        f"板块镜像集合出现新的读方文件 {offenders}：业务链不得直读镜像，"
        "请经 backend/services/theme/sector_master/sources.py 取数")


def test_retired_collections_only_read_by_legacy_list(scan):
    allowed = set(reg.LEGACY_RETIRED_READER_FILES)
    offenders = {}
    for name in reg.SECTOR_RETIRED_COLLECTIONS:
        extra = sorted(scan.files_of(name) - allowed)
        if extra:
            offenders[name] = extra
    assert offenders == {}, f"待删对照集合出现新的读方文件 {offenders}"
    if reg.RETIRED_DROP_DONE:
        assert not [a for a in scan.accesses if a.name in reg.SECTOR_RETIRED_COLLECTIONS], \
            "待删集合已 drop，代码不得再引用"


def test_legacy_lists_do_not_rot(scan):
    mirror_touch = set()
    for name in reg.SECTOR_MIRROR_COLLECTIONS:
        mirror_touch |= scan.files_of(name)
    retired_touch = set()
    for name in reg.SECTOR_RETIRED_COLLECTIONS:
        retired_touch |= scan.files_of(name)
    dead_mirror = sorted(set(reg.LEGACY_MIRROR_READER_FILES) - mirror_touch)
    dead_retired = sorted(set(reg.LEGACY_RETIRED_READER_FILES) - retired_touch)
    assert dead_mirror == [], f"已不再读镜像的文件应从现状清单移除: {dead_mirror}"
    assert dead_retired == [], f"已不再读对照表的文件应从现状清单移除: {dead_retired}"


def test_allowed_file_lists_exist():
    listed = (set(reg.MIRROR_WRITER_FILES) | set(reg.MIRROR_MAINTENANCE_FILES)
              | set(reg.LEGACY_MIRROR_READER_FILES) | set(reg.LEGACY_RETIRED_READER_FILES)
              | {reg.MASTER_SOURCE_FILE})
    missing = sorted(p for p in listed if not (Path(__file__).resolve().parents[2] / p).is_file())
    assert missing == [], f"清单里的文件不存在: {missing}"


def test_scan_rules_recognize_each_access_form(tmp_path):
    """五种访问写法各一例：常量定义、跨文件 import 的常量引用、句柄下标、调用结果下标、
    get_collection；不符合集合命名族的调用结果下标不计。"""
    root = tmp_path / "backend" / "pkg"
    root.mkdir(parents=True)
    (tmp_path / "backend" / "data").mkdir()
    (root / "__init__.py").write_text("", encoding="utf-8")
    (root / "store.py").write_text(
        'COLLECTION_DEMO = "kpl_demo_a"\n'
        'COLLECTION_ALL = ("kpl_demo_b", "kpl_demo_c")\n',
        encoding="utf-8")
    (root / "use.py").write_text(
        'from backend.pkg.store import COLLECTION_DEMO, COLLECTION_ALL\n'
        'def f(db, factory):\n'
        '    db["kpl_demo_d"].find_one({})\n'
        '    db[COLLECTION_DEMO].find({})\n'
        '    db[COLLECTION_ALL[0]].find({})\n'
        '    factory()["kpl_demo_e"].find({})\n'
        '    db.get_collection("kpl_demo_f")\n'
        '    y = factory()["not_a_collection"]\n', encoding="utf-8")
    result = reg.scan_backend(tmp_path / "backend")
    assert result.errors == []
    assert result.names() == {"kpl_demo_a", "kpl_demo_b", "kpl_demo_c", "kpl_demo_d",
                              "kpl_demo_e", "kpl_demo_f"}
    assert result.files_of("kpl_demo_a") == {"backend/pkg/store.py", "backend/pkg/use.py"}
    assert result.files_of("kpl_demo_c") == {"backend/pkg/store.py", "backend/pkg/use.py"}
