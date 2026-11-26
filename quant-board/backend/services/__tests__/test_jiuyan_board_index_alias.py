# -*- coding: utf-8 -*-
"""jiuyan_board.board_index unmapped 节点名同义别名归一单元测试（全 fake，零真库零网络）。

2026-11-26 用户裁决（康宁概念→光通信→AI硬件）：产业树一级节点 康宁概念 unmapped
时兜底不再裸保原值——先过 ROOT_ALIAS_SEED 同义归一再保留原值（同义归一单源同时
覆盖打标链组名与 unmapped 节点名，康宁概念直连主名不经光通信中转）。
"""
from __future__ import annotations

import pytest

from backend.services.jev import jiuyan_board
from backend.services.jev import jiuyan_industry_root as mir


class FakeCol:
    def __init__(self, docs=None):
        self.docs = list(docs or [])

    def find(self, q=None, proj=None):
        return [dict(d) for d in self.docs]

    def find_one(self, q):
        for d in self.docs:
            if all(d.get(k) == v for k, v in (q or {}).items()):
                return dict(d)
        return None


class FakeDB:
    def __init__(self, cols):
        self._cols = cols

    def __getitem__(self, name):
        return self._cols.setdefault(name, FakeCol())

    def list_collection_names(self):
        return list(self._cols)


@pytest.fixture(autouse=True)
def _clean_cache():
    mir.reset_jiuyan_industry_root_cache()
    jiuyan_board.reset_jiuyan_board_cache()
    yield
    mir.reset_jiuyan_industry_root_cache()
    jiuyan_board.reset_jiuyan_board_cache()


def _db(mapping_docs=None):
    industry = [
        # 康宁概念＝产业树一级节点（unmapped，别名种子康宁概念→AI硬件）
        {"_id": "0030", "name": "康宁概念", "batchDate": "2026-10-25",
         "stocks": [{"code": "sh600100"}]},
        # unmapped 且无别名键的节点 → 兜底保留一级原值（不猜）
        {"_id": "0031", "name": "大农业", "batchDate": "2026-10-25",
         "stocks": [{"code": "sh600101"}]},
    ]
    return FakeDB({
        "jiuyan_industry_stocks": FakeCol(industry),
        "jiuyan_industry_root_mapping": FakeCol(mapping_docs or []),
        "jiuyan_action": FakeCol(),
    })


def test_unmapped_node_name_via_alias_seed():
    """unmapped 节点名过同义别名：康宁概念→AI硬件；无别名键的原值保留。"""
    idx, meta = jiuyan_board.board_index(_db())
    assert idx["600100"] == "AI硬件"
    assert idx["600101"] == "大农业"
    assert meta["rootMapped"] == 0


def test_mapped_node_takes_precedence_over_alias():
    """对照层已映射的节点取 rootName（manual/auto 不被别名兜底改写）。"""
    db = _db([{"_id": "大农业", "rootName": "其他主名", "matchType": "manual"}])
    idx, meta = jiuyan_board.board_index(db)
    assert idx["600101"] == "其他主名"
    assert idx["600100"] == "AI硬件"
    assert meta["rootMapped"] == 1
