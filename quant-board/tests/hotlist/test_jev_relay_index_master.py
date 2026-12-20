# -*- coding: utf-8 -*-
"""接力链 master 视图单元测试（全 fake 库全 monkeypatch，禁触真实 jev）。

master 模式三日板块按关联键归并：别名分组并一实体、行带 sectorId/masterBasis、
未解析名保留原名进档级 unresolvedNames、事件桶不作主线；legacy 路径行形状不变。
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import pytest

import backend.operations.jev_relay_index as relay
from backend.services.theme.sector_master import resolver
from backend.services.theme.sector_master.store import (
    COLLECTION_ALIAS,
    COLLECTION_MASTER,
)


class FakeCol:
    def __init__(self, rows=None):
        self.rows = list(rows or [])
        self.updates: list[tuple] = []

    def find(self, query=None, projection=None):
        q = query or {}

        def match(r):
            for k, v in q.items():
                if isinstance(v, dict):
                    for op, ov in v.items():
                        if op == "$in" and r.get(k) not in ov:
                            return False
                        if op == "$lt" and not (r.get(k) is not None and r.get(k) < ov):
                            return False
                        if op == "$regex" and ov not in str(r.get(k) or ""):
                            return False
                elif r.get(k) != v:
                    return False
            return True
        return [dict(r) for r in self.rows if match(r)]

    def find_one(self, query=None, projection=None, sort=None):
        found = self.find(query)
        return found[0] if found else None

    def replace_one(self, q, doc, upsert=False):
        self.updates.append((q, doc))


class FakeDb:
    def __init__(self, cols):
        self.cols = cols

    def __getitem__(self, k):
        return self.cols.setdefault(k, FakeCol())


_D2, _D1, _D0 = "2026-09-28", "2026-09-29", "2026-09-30"


@pytest.fixture(autouse=True)
def _hermetic(monkeypatch):
    """TDX 全 mock + 解析器缓存清空（缓存条目持 db 强引用，不跨用例泄漏）。"""
    monkeypatch.setattr(relay, "_adj_prev_series", lambda *a, **k: {})
    monkeypatch.setattr(relay, "_daily_bars", lambda code: [])
    resolver.reset_sector_master_cache()
    yield
    resolver.reset_sector_master_cache()


def _frames(dates):
    rows = []
    for d in dates:
        rows.append({"datasetId": "dragonboard_live", "type": "half_hour",
                     "tradingDate": d, "slotTime": "15:00", "snapshotId": f"h:{d}",
                     "timestamp": 2,
                     "limitSummary": {"zhaban": {"ztCount": 50, "count": 0, "rate": 0.0},
                                      "drawdown": {"count": 0},
                                      "continuousBoards": {"maxBoard": 5},
                                      "thsPools": {"ok": True, "degraded": False,
                                                   "date": d.replace("-", ""),
                                                   "pools": {"failed": {"key": "failed",
                                                                        "total": 0,
                                                                        "items": []}}}}})
    return FakeCol(rows)


def _boards(stocks_by_board):
    return {"_id": "_", "fields": [{"name": name, "stocks": list(stocks)}
                                   for name, stocks in stocks_by_board.items()]}


def _master_registry_cols():
    """注册表：存储芯片（别名：存储/存储芯片）、机器人、公告（事件桶）；版本 v9test。"""
    return {
        COLLECTION_MASTER: FakeCol([
            {"_id": "_release", "version": "v9test"},
            {"_id": "sm-0001", "name": "存储芯片", "type": "industry", "status": "active"},
            {"_id": "sm-0002", "name": "机器人", "type": "industry", "status": "active"},
            {"_id": "sm-0003", "name": "公告", "type": "event", "status": "active"},
        ]),
        COLLECTION_ALIAS: FakeCol([
            {"_id": "存储芯片", "sectorId": "sm-0001", "state": "active"},
            {"_id": "存储", "sectorId": "sm-0001", "state": "active"},
            {"_id": "机器人", "sectorId": "sm-0002", "state": "active"},
            {"_id": "公告", "sectorId": "sm-0003", "state": "active"},
        ]),
    }


def _master_db():
    """D2 用标准名 + 别名重复分组（一股多分组），D1 用别名，D0 加未解析名与事件桶。

    公告三日全存活（家数最多的事件桶）→ 主线仍归存储芯片（泛板块傅底披露）。
    """
    return FakeDb({
        "snapshot_frames": _frames([_D2, _D1, _D0]),
        "jiuyan_action": FakeCol([
            dict(_boards({
                "存储芯片": [{"code": "600101", "name": "甲A", "num": "2天2板", "time": "09:40"},
                             {"code": "600102", "name": "甲B", "num": "2天2板", "time": "10:10"}],
                "存储": [{"code": "600101", "name": "甲A", "num": "2天2板", "time": "09:40"},
                         {"code": "600103", "name": "甲C", "num": "1天1板", "time": "13:50"}],
                "公告": [{"code": "600201", "name": "公A", "num": "2天2板", "time": "09:35"},
                         {"code": "600202", "name": "公B", "num": "2天2板", "time": "09:36"},
                         {"code": "600203", "name": "公C", "num": "2天2板", "time": "09:37"}],
            }), _id=f"{_D2}:final", tradingDate=_D2),
            dict(_boards({
                "存储": [{"code": "600101", "name": "甲A", "num": "3天3板", "time": "09:35"},
                         {"code": "600102", "name": "甲B", "num": "3天3板", "time": "10:00"}],
                "公告": [{"code": "600201", "name": "公A", "num": "3天3板", "time": "09:35"},
                         {"code": "600202", "name": "公B", "num": "3天3板", "time": "09:36"},
                         {"code": "600203", "name": "公C", "num": "3天3板", "time": "09:37"}],
            }), _id=f"{_D1}:final", tradingDate=_D1),
            dict(_boards({
                "存储芯片": [{"code": "600101", "name": "甲A", "num": "4天4板", "time": "09:30"},
                             {"code": "600102", "name": "甲B", "num": "4天4板", "time": "10:05"}],
                "公告": [{"code": "600201", "name": "公A", "num": "4天4板", "time": "09:30"},
                         {"code": "600202", "name": "公B", "num": "4天4板", "time": "09:31"},
                         {"code": "600203", "name": "公C", "num": "4天4板", "time": "09:32"}],
                "神秘组合": [{"code": "600301", "name": "神X", "num": "1天1板", "time": "09:31"}],
            }), _id=f"{_D0}:final", tradingDate=_D0),
        ]),
        "snapshot_stock_rows": FakeCol([]),
        "hotlist_jev_driver_labels": FakeCol([]),
        "hotlist_jev_sentiment": FakeCol([]),
        **_master_registry_cols(),
    })


def _legacy_db():
    """同名三日线（无别名漂移、无主数据集合）：legacy 形状对照。"""
    boards = {
        _D2: {"甲板块": [{"code": "600101", "name": "甲A", "num": "2天2板", "time": "09:40"},
                         {"code": "600102", "name": "甲B", "num": "2天2板", "time": "10:10"}]},
        _D1: {"甲板块": [{"code": "600101", "name": "甲A", "num": "3天3板", "time": "09:35"},
                         {"code": "600102", "name": "甲B", "num": "3天3板", "time": "10:00"}]},
        _D0: {"甲板块": [{"code": "600101", "name": "甲A", "num": "4天4板", "time": "09:30"},
                         {"code": "600102", "name": "甲B", "num": "4天4板", "time": "10:05"}]},
    }
    return FakeDb({
        "snapshot_frames": _frames([_D2, _D1, _D0]),
        "jiuyan_action": FakeCol([dict(_boards(boards[d]), _id=f"{d}:final",
                                       tradingDate=d) for d in (_D2, _D1, _D0)]),
        "snapshot_stock_rows": FakeCol([]),
        "hotlist_jev_driver_labels": FakeCol([]),
        "hotlist_jev_sentiment": FakeCol([]),
    })


def test_relay_structure_master_alias_groups_merge(monkeypatch):
    """两个别名分组归并同一实体：单行标准名 + sectorId/masterBasis；同日重复股按 code 去重。"""
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: True)
    struct = relay.relay_structure(_master_db(), _D0)
    row = next(s for s in struct["sectors"] if s["name"] == "存储芯片")
    assert row["sectorId"] == "sm-0001"
    assert row["masterBasis"] is True
    assert row["isEventBucket"] is False
    # D2 同日两个别名分组归并去重：600101 重复只计一次 → 3 只（甲A/甲B/甲C）
    assert row["d2"]["count"] == 3
    assert row["d1"]["count"] == 2 and row["d0"]["count"] == 2
    # 存活名单按关联键归并（跨日别名漂移不断列）
    assert row["survivors"] == 2
    assert row["survivorNames"] == ["甲A", "甲B"]
    main = struct["mainline"]
    assert main["name"] == "存储芯片"
    assert main["basis"] == "three_day_survivors"
    assert main["sectorId"] == "sm-0001"
    # 同桶基线按关联键取当日归并成员（封板口径）
    assert main["sustain"]["boardN"] == 2


def test_relay_structure_master_unresolved_kept_and_reported(monkeypatch):
    """未解析名保留分组原值、sectorId=None、不作事件桶、不作泛板块。"""
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: True)
    struct = relay.relay_structure(_master_db(), _D0)
    row = next(s for s in struct["sectors"] if s["name"] == "神秘组合")
    assert row["sectorId"] is None
    assert row["masterBasis"] is False
    assert row["isEventBucket"] is False


def test_relay_structure_master_event_bucket_not_mainline(monkeypatch):
    """事件桶家数/存活最多也不作主线（pseudoExcluded 披露）；行级 isEventBucket 出行。"""
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: True)
    struct = relay.relay_structure(_master_db(), _D0)
    pub = next(s for s in struct["sectors"] if s["name"] == "公告")
    assert pub["isEventBucket"] is True and pub["sectorId"] == "sm-0003"
    assert pub["survivors"] == 3            # 存活最多仍被排除
    assert struct["mainline"]["name"] == "存储芯片"
    assert struct["mainline"]["pseudoExcluded"] == "公告"
    # 叙事行标签随 isEventBucket（不再查本地词表）
    lines = relay.sector_relay_lines(struct)
    assert any("公告（主线·泛板块）" in ln for ln in lines) or \
        any("公告（泛板块）" in ln for ln in lines)


def test_relay_structure_legacy_rows_shape_unchanged(monkeypatch):
    """legacy 模式：行不带 sectorId/masterBasis/isEventBucket，主线不带 sectorId。"""
    # legacy 行为断言显式钉 legacy（.env.local 可把缺省切到 master，不钉随环境红绿不一）
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: False)
    struct = relay.relay_structure(_legacy_db(), _D0)
    assert struct["mainline"]["name"] == "甲板块"
    assert "sectorId" not in struct["mainline"]
    for s in struct["sectors"]:
        assert "sectorId" not in s and "masterBasis" not in s and "isEventBucket" not in s


def test_run_relay_index_day_master_doc_tuple(monkeypatch):
    """run：master 档级四元组（membershipBasis/masterVersion/unresolvedNames）随档落库。"""
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: True)

    def fake_dispatch(state, questions):
        return ({"result": {"state": "Completed", "result": {
            "model": "jev-test", "usage": {"input_tokens": 10},
            "answers": {
                "relay_phase": {"type": "choice", "choice": "relay_heat", "probabilities": {}},
                "relay_momentum": {"type": "choice", "choice": "holding", "probabilities": {}},
                "ladder_health": {"type": "choice", "choice": "pyramid", "probabilities": {}},
                "money_effect": {"type": "choice", "choice": "strong", "probabilities": {}},
                "relay_index": {"type": "score", "score": 5.0, "legend": list(range(11))},
                "turn_quality": {"type": "choice", "choice": "pending", "probabilities": {}},
                "risk_ahead": {"type": "choice", "choice": "none", "probabilities": {}},
            }}}}, 1)

    monkeypatch.setattr(relay, "_dispatch_jev", fake_dispatch)
    db = _master_db()
    relay.run_relay_index_day(db, [_D0])
    _, doc = db.cols[relay.COLLECTION].updates[0]
    assert doc["membershipBasis"] == "sector_master"
    assert doc["masterVersion"] == "v9test"
    # 三日分组里解析不到实体的名字去重排序（D2 两个别名分组均已解析）
    assert doc["unresolvedNames"] == ["神秘组合"]
    assert doc["relayStructure"]["mainline"]["sectorId"] == "sm-0001"


def test_run_relay_index_day_legacy_doc_no_master_keys(monkeypatch):
    """legacy 模式：文档不带 master 四元组键（行为逐字不变）。"""
    # legacy 行为断言显式钉 legacy（.env.local 可把缺省切到 master，不钉随环境红绿不一）
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: False)

    def fake_dispatch(state, questions):
        return ({"result": {"state": "Completed", "result": {
            "model": "jev-test", "usage": {"input_tokens": 10},
            "answers": {
                "relay_phase": {"type": "choice", "choice": "relay_heat", "probabilities": {}},
                "relay_momentum": {"type": "choice", "choice": "holding", "probabilities": {}},
                "ladder_health": {"type": "choice", "choice": "pyramid", "probabilities": {}},
                "money_effect": {"type": "choice", "choice": "strong", "probabilities": {}},
                "relay_index": {"type": "score", "score": 5.0, "legend": list(range(11))},
                "turn_quality": {"type": "choice", "choice": "pending", "probabilities": {}},
                "risk_ahead": {"type": "choice", "choice": "none", "probabilities": {}},
            }}}}, 1)

    monkeypatch.setattr(relay, "_dispatch_jev", fake_dispatch)
    db = _legacy_db()
    relay.run_relay_index_day(db, [_D0])
    _, doc = db.cols[relay.COLLECTION].updates[0]
    assert "membershipBasis" not in doc and "masterVersion" not in doc \
        and "unresolvedNames" not in doc


def test_theme_ladder_lines_master_standard_names(monkeypatch):
    """题材梯队表 master：别名分组按实体归并展示标准名；主线按展示名强制纳入。"""
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: True)
    db = _master_db()
    lines = relay.theme_ladder_lines(db, _D0, mainline="存储芯片")
    text = "\n".join(lines)
    assert "· 存储芯片（主线）：" in text
    assert "存储（别名" not in text   # 别名分组不单独出行
    assert "· 神秘组合：" in text      # 未解析名保留原值


def test_theme_evidence_lines_master_standard_names(monkeypatch):
    """题材事件行 master：top3 按归并后标准名取数；语料未采集保留例外行。"""
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: True)
    db = _master_db()
    lines = relay.theme_evidence_lines(db, _D0)
    # fake 库语料集合为空 → corpus_state 不可用 → 例外事实行（fail-visible）
    assert lines == ["题材事件：语料未采集"]


# ── 连续 top3 回看窗（视图日期集须覆盖 _sector_top3_streaks 的 9 日回看） ──

_D4, _D3 = "2026-09-26", "2026-09-27"


def _master_db_5day():
    """五日库：存储芯片/公告五日连居家数 top3（前两日仅家数行，轴仍取三日）。"""
    boards_by_day = {
        _D4: {"存储芯片": [{"code": "600101", "name": "甲A", "num": "1天1板", "time": "09:35"},
                           {"code": "600102", "name": "甲B", "num": "1天1板", "time": "09:40"}],
              "公告": [{"code": "600201", "name": "公A", "num": "1天1板", "time": "09:35"},
                       {"code": "600202", "name": "公B", "num": "1天1板", "time": "09:36"},
                       {"code": "600203", "name": "公C", "num": "1天1板", "time": "09:37"}]},
        _D3: {"存储芯片": [{"code": "600101", "name": "甲A", "num": "2天2板", "time": "09:35"},
                           {"code": "600102", "name": "甲B", "num": "2天2板", "time": "09:40"}],
              "公告": [{"code": "600201", "name": "公A", "num": "2天2板", "time": "09:35"},
                       {"code": "600202", "name": "公B", "num": "2天2板", "time": "09:36"},
                       {"code": "600203", "name": "公C", "num": "2天2板", "time": "09:37"}]},
        _D2: {"存储芯片": [{"code": "600101", "name": "甲A", "num": "2天2板", "time": "09:40"},
                           {"code": "600102", "name": "甲B", "num": "2天2板", "time": "10:10"}],
              "公告": [{"code": "600201", "name": "公A", "num": "2天2板", "time": "09:35"},
                       {"code": "600202", "name": "公B", "num": "2天2板", "time": "09:36"},
                       {"code": "600203", "name": "公C", "num": "2天2板", "time": "09:37"}]},
        _D1: {"存储芯片": [{"code": "600101", "name": "甲A", "num": "3天3板", "time": "09:35"},
                           {"code": "600102", "name": "甲B", "num": "3天3板", "time": "10:00"}],
              "公告": [{"code": "600201", "name": "公A", "num": "3天3板", "time": "09:35"},
                       {"code": "600202", "name": "公B", "num": "3天3板", "time": "09:36"},
                       {"code": "600203", "name": "公C", "num": "3天3板", "time": "09:37"}]},
        _D0: {"存储芯片": [{"code": "600101", "name": "甲A", "num": "4天4板", "time": "09:30"},
                           {"code": "600102", "name": "甲B", "num": "4天4板", "time": "10:05"}],
              "公告": [{"code": "600201", "name": "公A", "num": "4天4板", "time": "09:30"},
                       {"code": "600202", "name": "公B", "num": "4天4板", "time": "09:31"},
                       {"code": "600203", "name": "公C", "num": "4天4板", "time": "09:32"}]},
    }
    return FakeDb({
        "snapshot_frames": _frames([_D4, _D3, _D2, _D1, _D0]),
        "jiuyan_action": FakeCol([
            dict(_boards(boards_by_day[d]), _id=f"{d}:final", tradingDate=d)
            for d in (_D4, _D3, _D2, _D1, _D0)]),
        "snapshot_stock_rows": FakeCol([]),
        "hotlist_jev_driver_labels": FakeCol([]),
        "hotlist_jev_sentiment": FakeCol([]),
        **_master_registry_cols(),
    })


def test_relay_structure_master_top3_streak_full_lookback(monkeypatch):
    """行级 top3Streak 回看 9 个交易日：实体五日连榜 → streak=5（视图缺回看日会截断在 3）。"""
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: True)
    struct = relay.relay_structure(_master_db_5day(), _D0)
    row = next(s for s in struct["sectors"] if s["name"] == "存储芯片")
    assert row["top3Streak"] == 5
    assert struct["mainline"]["name"] == "存储芯片"
    assert struct["mainline"]["top3Streak"] == 5


def test_relay_structure_master_registry_read_failure_visible(monkeypatch):
    """注册表读失败：名字解析与事件桶判定不可用的后果入 degraded、档级落
    masterRegistryError，行退名字键（sectorId=None、masterBasis=False），
    不回退名单口径（未解析名不作泛板块）。"""
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: True)
    monkeypatch.setattr(
        resolver, "registry",
        lambda db_: {"version": None, "entities": {}, "aliases": {},
                     "loadedAt": None, "reason": "read_failed: RuntimeError"})
    struct = relay.relay_structure(_master_db(), _D0)
    assert any("主数据注册表读失败" in d and "RuntimeError" in d
               for d in struct["degraded"])
    row = next(s for s in struct["sectors"] if s["name"] == "存储芯片")
    assert row["sectorId"] is None and row["masterBasis"] is False
    assert row["isEventBucket"] is False          # 解析不可用时不猜事件桶
    assert struct["mainline"]["sectorId"] is None

    def fake_dispatch(state, questions):
        return ({"result": {"state": "Completed", "result": {
            "model": "jev-test", "usage": {"input_tokens": 10},
            "answers": {
                "relay_phase": {"type": "choice", "choice": "relay_heat", "probabilities": {}},
                "relay_momentum": {"type": "choice", "choice": "holding", "probabilities": {}},
                "ladder_health": {"type": "choice", "choice": "pyramid", "probabilities": {}},
                "money_effect": {"type": "choice", "choice": "strong", "probabilities": {}},
                "relay_index": {"type": "score", "score": 5.0, "legend": list(range(11))},
                "turn_quality": {"type": "choice", "choice": "pending", "probabilities": {}},
                "risk_ahead": {"type": "choice", "choice": "none", "probabilities": {}},
            }}}}, 1)

    monkeypatch.setattr(relay, "_dispatch_jev", fake_dispatch)
    db = _master_db()
    relay.run_relay_index_day(db, [_D0])
    _, doc = db.cols[relay.COLLECTION].updates[0]
    assert doc["masterVersion"] is None
    assert doc["masterRegistryError"] == "read_failed: RuntimeError"


def test_boards_view_master_keeps_codeless_rows():
    """归并去重不丢无 code 股行：同名去重一次、无 code 行保序并入（与 legacy 计数对齐）。"""
    db = FakeDb({
        "jiuyan_action": FakeCol([
            dict(_boards({
                "存储芯片": [{"code": "600101", "name": "甲A", "num": "1天1板",
                              "time": "09:35"},
                             {"code": "", "name": "无码", "num": "1天1板",
                              "time": "09:36"}],
                "存储": [{"code": "600101", "name": "甲A", "num": "1天1板",
                          "time": "09:35"}],
            }), _id=f"{_D0}:final", tradingDate=_D0)]),
        **_master_registry_cols(),
    })
    view = relay._boards_view_master(db, [_D0])
    stocks = view["by_day"][_D0]["id:sm-0001"]
    assert [s["name"] for s in stocks] == ["甲A", "无码"]
    assert view["display"]["id:sm-0001"] == "存储芯片"
