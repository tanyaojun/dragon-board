# -*- coding: utf-8 -*-
"""节点档归档成员基准披露单元测试（全 fake）。"""
from __future__ import annotations

from backend.operations.sector_series_basis import series_basis


class _Col:
    def __init__(self, docs=None, fail=False):
        self.docs = [dict(d) for d in (docs or [])]
        self.fail = fail

    def find(self, q=None, proj=None):
        if self.fail:
            raise RuntimeError("db down")
        return [dict(d) for d in self.docs
                if all(d.get(k) == v for k, v in (q or {}).items())]


class _DB:
    def __init__(self, col):
        self._col = col

    def __getitem__(self, name):
        assert name == "hotlist_jev_sector_nodes"
        return self._col


def test_series_basis_counts_master_docs_up_to_date():
    col = _Col([{"_id": "2026-12-15:SECTOR_NODES", "membershipBasis": "sector_master"},
                {"_id": "2026-12-16:SECTOR_NODES", "membershipBasis": "sector_master"},
                {"_id": "2026-12-17:SECTOR_NODES", "membershipBasis": "sector_master"},
                {"_id": "2026-12-18:SECTOR_NODES", "membershipBasis": "sector_master"},
                {"_id": "2026-12-14:SECTOR_NODES"}])
    out = series_basis(_DB(col), "2026-12-17", basis="sector_master")
    assert out == {"basis": "sector_master", "windowDays": 21, "masterDocDays": 3,
                   "mixed": True}
    # 切换首日：尚无主数据口径档，归档序列全部为切换前基准
    assert series_basis(_DB(_Col([])), "2026-12-19", basis="sector_master")["mixed"] is True


def test_series_basis_window_closes_after_21_master_days():
    days = [f"2026-01-{d:02d}" for d in range(1, 23)]
    docs = [{"_id": f"{d}:SECTOR_NODES", "membershipBasis": "sector_master"}
            for d in days]
    assert series_basis(_DB(_Col(docs)), days[-1], basis="sector_master")["mixed"] is False
    assert series_basis(_DB(_Col(docs[:21])), days[-1],
                        basis="sector_master")["mixed"] is False
    assert series_basis(_DB(_Col(docs[:20])), days[-1],
                        basis="sector_master")["mixed"] is True


def test_series_basis_read_failure_is_unknown_not_zero():
    out = series_basis(_DB(_Col(fail=True)), "2026-12-19", basis="sector_master")
    assert out["masterDocDays"] is None and out["mixed"] is None
