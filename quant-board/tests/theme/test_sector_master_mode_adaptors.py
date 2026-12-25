# -*- coding: utf-8 -*-
"""sector_master 模式开关与原语适配（master 读数层）单元测试（全 fake，零真库零网络）。"""
from __future__ import annotations

import pytest

from backend.services.theme.sector_master import adaptors, mode, resolver, readers
from backend.services.theme.sector_master.store import (
    COLLECTION_ALIAS,
    COLLECTION_MASTER,
    COLLECTION_SNAPSHOT,
)


class FakeCol:
    def __init__(self, docs=None):
        self.docs = [dict(d) for d in (docs or [])]

    def find(self, q=None, proj=None):
        return [dict(d) for d in self.docs]

    @staticmethod
    def _match(d, q):
        """查询匹配：等值 + { $lt / $ne } 简单算子（生产代码只用这两种）。"""
        for k, v in (q or {}).items():
            if isinstance(v, dict):
                if "$lt" in v and not (d.get(k) is not None and str(d[k]) < str(v["$lt"])):
                    return False
                if "$ne" in v and d.get(k) == v["$ne"]:
                    return False
            elif d.get(k) != v:
                return False
        return True

    def find_one(self, q=None, proj=None, sort=None, **kw):
        docs = self.docs
        if sort:
            key, direction = sort[0]
            docs = sorted(docs, key=lambda d: str(d.get(key) or ""), reverse=direction < 0)
        for d in docs:
            if self._match(d, q):
                return dict(d)
        return None

    def replace_one(self, q, doc, upsert=False):
        for i, d in enumerate(self.docs):
            if all(d.get(k) == v for k, v in (q or {}).items()):
                self.docs[i] = dict(doc)
                return
        if upsert:
            self.docs.append(dict(doc))


class FakeDB:
    def __init__(self, cols=None):
        self._cols = dict(cols or {})

    def __getitem__(self, name):
        return self._cols.setdefault(name, FakeCol())


class _MasterSettings:
    sector_master_mode = "master"


class _LegacySettings:
    sector_master_mode = "legacy"


@pytest.fixture(autouse=True)
def _clean_cache():
    resolver.reset_sector_master_cache()
    yield
    resolver.reset_sector_master_cache()
    # 原语 legacy 分支的进程内缓存（300s）不跨测试泄漏
    from backend.services.jev import jiuyan_board, jiuyan_industry_root
    jiuyan_board.reset_jiuyan_board_cache()
    jiuyan_industry_root.reset_jiuyan_industry_root_cache()


# ══════════ 模式开关 ══════════

def test_mode_defaults_to_legacy_without_settings():
    class _NoField:
        pass
    assert mode.master_mode(_NoField()) is False
    assert mode.master_mode(_LegacySettings()) is False
    assert mode.master_mode(_MasterSettings()) is True


def test_mode_read_failure_falls_back_to_legacy():
    class _Boom:
        sector_master_mode = property(lambda self: (_ for _ in ()).throw(RuntimeError("x")))
    assert mode.master_mode(_Boom()) is False


# ══════════ 假库注册表（实体/别名/快照） ══════════

def _master_db() -> FakeDB:
    return FakeDB({
        COLLECTION_MASTER: FakeCol([
            {"_id": "sm-0001", "name": "存储芯片", "type": "industry", "status": "active",
             "parents": ["sm-0009"]},
            {"_id": "sm-0002", "name": "光伏组件", "type": "industry", "status": "active",
             "parents": []},
            {"_id": "sm-0009", "name": "半导体", "type": "coarse", "status": "active",
             "parents": []},
            {"_id": "sm-0003", "name": "公告", "type": "event", "status": "active"},
            {"_id": "sm-0004", "name": "退役板", "type": "industry", "status": "retired"},
        ]),
        COLLECTION_ALIAS: FakeCol([
            # 实体标准名自指别名（正交等价，真实库由导入/提案自动落 active）
            {"_id": "存储芯片", "sectorId": "sm-0001", "state": "active"},
            {"_id": "光伏组件", "sectorId": "sm-0002", "state": "active"},
            {"_id": "半导体", "sectorId": "sm-0009", "state": "active"},
            {"_id": "公告", "sectorId": "sm-0003", "state": "active"},
            {"_id": "存储", "sectorId": "sm-0001", "state": "active"},
            {"_id": "组件", "sectorId": "sm-0002", "state": "active"},
            {"_id": "旧名", "sectorId": "sm-0004", "state": "active"},   # 指向退役实体
            {"_id": "弃用", "sectorId": "sm-0001", "state": "rejected"},
        ]),
        COLLECTION_SNAPSHOT: FakeCol([
            {"_id": "2026-12-18", "version": "v1.3",
             "sectors": {
                 "sm-0001": {"codes": ["600001", "600002", "000005"], "n": 3},
                 "sm-0002": {"codes": ["600001", "600003"], "n": 2}},
             "primary": {"600001": "存储芯片", "600002": "存储芯片", "600003": "光伏组件",
                         "000005": "存储芯片"}},
        ]),
    })


def test_root_alias_map_master_maps_active_aliases_to_standard_names():
    out = adaptors.root_alias_map_master(_master_db())
    assert out["存储"] == "存储芯片"
    assert out["组件"] == "光伏组件"
    assert "旧名" not in out and "弃用" not in out


def test_apply_boards_master_primary_top_fallback_and_none(monkeypatch):
    """复盘链板块字段：主归属在场 → sector_master；主归属缺席（归属全为题材
    概念型，产业树择序不覆盖）→ 链顶实体兜底 boardSource='sector_master_top'；
    零实体归属 → board=None 不伪 0。"""
    from backend.services.jev import jiuyan_board
    db = _master_db()
    snap = db[COLLECTION_SNAPSHOT].docs[0]
    # 600010 只属光伏组件（快照成员在场、primary 缺席）→ 主归属规则不覆盖
    snap["sectors"]["sm-0002"]["codes"] = ["600001", "600003", "600010"]
    snap["sectors"]["sm-0002"]["n"] = 3
    snap["sectors"]["sm-0003"] = {"codes": ["600011"], "n": 1}   # 仅事件桶归属
    stocks = [{"code": "600001"}, {"code": "600010"}, {"code": "600011"},
              {"code": "600019"}]
    resolver.reset_sector_master_cache()
    try:
        meta = jiuyan_board.apply_boards_master(stocks, db, "2026-12-18")
        by = {s["code"]: s for s in stocks}
        assert by["600001"]["board"] == "存储芯片"
        assert by["600001"]["boardSource"] == "sector_master"
        assert by["600010"]["board"] == "光伏组件"
        assert by["600010"]["boardSource"] == "sector_master_top"
        assert by["600010"]["boards"] == ["光伏组件"]
        assert by["600011"]["board"] is None            # 事件桶不作归属
        assert by["600011"]["boardSource"] is None
        assert by["600019"]["board"] is None            # 零实体归属
        assert "boards" not in by["600019"]
        assert isinstance(meta, dict)
    finally:
        resolver.reset_sector_master_cache()


def test_root_index_master_maps_to_coarse_ancestor_or_self():
    out = adaptors.root_index_master(_master_db())
    assert out["存储芯片"] == "半导体"      # industry → 粗桶祖先
    assert out["半导体"] == "半导体"        # coarse 自指
    assert out["光伏组件"] == "光伏组件"    # 无粗桶祖先 → 自身
    assert out["存储"] == "半导体"          # 别名 → 目标实体粗桶


def test_coarse_ancestor_cycle_guard_returns_none():
    ents = {"a": {"_id": "a", "name": "A", "type": "industry", "status": "active",
                  "parents": ["b"]},
            "b": {"_id": "b", "name": "B", "type": "coarse", "status": "active",
                  "parents": ["a"]}}
    assert adaptors.coarse_ancestor_name("a", ents) == "B"


def test_board_index_master_primary_and_meta():
    idx, meta = adaptors.board_index_master(_master_db(), "2026-12-18", allow_lazy=False)
    assert idx["600001"] == "存储芯片" and idx["600003"] == "光伏组件"
    assert meta["nodes"] == 2 and meta["codes"] == 4
    assert meta["batchDate"] == "2026-12-18"
    missing, mmeta = adaptors.board_index_master(FakeDB(), "2026-12-18", allow_lazy=False)
    assert missing == {} and mmeta["reason"] == "snapshot_missing"


def test_board_attribution_master_primary_bridge_and_label_groups(monkeypatch):
    db = _master_db()

    def fake_action_fields(_db, date):
        if date != "2026-12-18":
            return []
        return [
            {"name": "存储", "stocks": [{"code": "600001"}, {"code": "600003"}]},
            {"name": "公告", "stocks": [{"code": "600002"}]},
            {"name": "全新分组", "stocks": [{"code": "600001"}]},
        ]
    monkeypatch.setattr(
        "backend.services.theme.sector_master.sources.load_action_fields_fallback",
        fake_action_fields)
    out = adaptors.board_attribution_master(db, {"600001": {}, "600003": {}},
                                            "2026-12-18", allow_lazy=False)
    assert out["600001"]["board"] == "存储芯片"
    assert out["600001"]["boardBridge"] == ["光伏组件"]       # 多归属其余实体
    assert out["600001"]["boardHist"] == []
    assert out["600001"]["labelGroups"] == ["存储芯片", "全新分组"]  # 归一名；未解析保留原名
    assert out["600001"]["labelGroups"].count("公告") == 0     # 事件桶排除
    assert out["600003"]["board"] == "光伏组件"
    assert out["600003"]["boardBridge"] == []


def test_board_attribution_master_display_group_first_then_top_membership(monkeypatch):
    """展示归属单源：韭研分组名优先；无分组取所属实体中快照成员数最多者
    （链顶，不要求粗桶）；仅事件桶归属与无实体归属均如实 None（不伪 0）。"""
    db = _master_db()
    monkeypatch.setattr(
        "backend.services.theme.sector_master.sources.load_action_fields_fallback",
        lambda _db, date: [])   # 当日无打标分组 → 全部走链顶
    out = adaptors.board_attribution_master(db, {"600001": {}, "600003": {}, "600009": {}},
                                            "2026-12-18", allow_lazy=False)
    # 600001 属 存储芯片(3) 与 光伏组件(2)：成员多者链顶=存储芯片
    assert out["600001"]["boardDisplay"] == "存储芯片"
    # 600003 仅属 光伏组件(2)：链顶=自身
    assert out["600003"]["boardDisplay"] == "光伏组件"
    # 600009 无任何实体归属：None（未解析如实）
    assert out["600009"]["boardDisplay"] is None
    # 分组名在场时优先于链顶
    monkeypatch.setattr(
        "backend.services.theme.sector_master.sources.load_action_fields_fallback",
        lambda _db, date: [{"name": "存储", "stocks": [{"code": "600003"}]}])
    out = adaptors.board_attribution_master(db, {"600003": {}}, "2026-12-18",
                                            allow_lazy=False)
    assert out["600003"]["boardDisplay"] == "存储芯片"


def test_top_membership_excludes_event_buckets_and_ties_pick_smallest_sector_id():
    from backend.services.theme.sector_master import resolver
    db = _master_db()
    db[COLLECTION_SNAPSHOT].docs[0]["sectors"]["sm-0003"] = {
        "codes": ["600001"], "n": 1}   # 600001 另属事件桶 公告
    resolver.reset_sector_master_cache()
    try:
        # 事件桶不参与：仍取成员更多的实体链顶
        assert resolver.top_membership("600001", "2026-12-18", db,
                                       allow_lazy=False) == "存储芯片"
        # 并列取 sectorId 最小：新增与存储芯片同成员数的实体 sm-0000
        db[COLLECTION_MASTER].docs.append(
            {"_id": "sm-0000", "name": "甲板", "type": "industry", "status": "active"})
        db[COLLECTION_ALIAS].docs.append(
            {"_id": "甲板", "sectorId": "sm-0000", "state": "active"})
        db[COLLECTION_SNAPSHOT].docs[0]["sectors"]["sm-0000"] = {
            "codes": ["600001", "600002", "000005"], "n": 3}
        resolver.reset_sector_master_cache()
        assert resolver.top_membership("600001", "2026-12-18", db,
                                       allow_lazy=False) == "甲板"
    finally:
        resolver.reset_sector_master_cache()


def test_static_members_master_shape_and_unresolved():
    ok = adaptors.static_members_master(_master_db(), "存储芯片", "2026-12-18", allow_lazy=False)
    assert ok["mapped"] is True
    assert ok["codes"] == {"600001", "600002", "000005"}
    assert ok["batchDates"] == ["2026-12-18"] and ok["sharesMedian"] is None
    miss = adaptors.static_members_master(_master_db(), "不存在", "2026-12-18", allow_lazy=False)
    assert miss == {"mapped": False, "reason": "主数据未解析"}


# ══════════ 原语接线（master 模式经主数据；legacy 原样） ══════════

def test_jiuyan_board_index_flips_with_mode(monkeypatch):
    from backend.services.jev import jiuyan_board
    # legacy 段显式钉 legacy（.env.local 可把缺省切到 master，不钉随环境红绿不一）
    monkeypatch.setattr(mode, "master_mode", lambda settings=None: False)
    db = _master_db()
    idx, meta = jiuyan_board.board_index(db, "2026-12-18", allow_lazy=False)
    assert idx == {}   # legacy：产业镜像集合无数据 → 空索引
    monkeypatch.setattr(mode, "master_mode", lambda settings=None: True)
    idx2, meta2 = jiuyan_board.board_index(db, "2026-12-18", allow_lazy=False)
    assert idx2["600001"] == "存储芯片"
    assert meta2["nodes"] == 2


def test_root_alias_map_flips_with_mode(monkeypatch):
    from backend.services.jev import jiuyan_industry_root
    # legacy 段显式钉 legacy（.env.local 可把缺省切到 master，不钉随环境红绿不一）
    monkeypatch.setattr(mode, "master_mode", lambda settings=None: False)
    db = FakeDB()   # legacy：种子回落（无库内覆盖行）
    legacy = jiuyan_industry_root.root_alias_map(db)
    assert "康宁概念" in legacy        # 种子仍在
    monkeypatch.setattr(mode, "master_mode", lambda settings=None: True)
    master = jiuyan_industry_root.root_alias_map(_master_db())
    assert master["存储"] == "存储芯片"


# ══════════ 收盘链 master 读数（readers） ══════════

def _patch_chain_sources(monkeypatch, *, sealed, prev_sealed, streaks=None):
    import backend.operations.theme_leader_baseline as baseline
    monkeypatch.setattr(baseline, "sealed_and_info",
                        lambda db, date, dataset_id=None: (
                            (set(sealed), {}, {"thsPoolFound": True}) if date == "2026-12-18"
                            else (set(prev_sealed), {}, {"thsPoolFound": True})))
    import backend.operations.jev_label_jiuyan as jlj
    monkeypatch.setattr(jlj, "jiuyan_streak_map", lambda db, date, dataset_id=None: dict(streaks or {}))


def _action_db() -> FakeDB:
    return FakeDB({"jiuyan_action": FakeCol([
        {"_id": "2026-12-18:final", "fields": [
            {"name": "存储", "stocks": [{"code": "600001", "name": "甲", "time": "09:25:00"}]},
            {"name": "光伏组件", "stocks": [{"code": "600003"}]},
            {"name": "公告", "stocks": [{"code": "600002"}]},
        ]},
        {"_id": "2026-12-17:final", "fields": [
            {"name": "存储", "stocks": [{"code": "600001"}, {"code": "600002"}]},
        ]},
    ])})


def test_day_leader_rows_master_master_members_and_prev_stats(monkeypatch):
    db = _master_db()
    db._cols["jiuyan_action"] = _action_db()._cols["jiuyan_action"]
    # 快照补前一日档：sm-0001 昨日快照成员含 600010（昨日未封，prevTotal 不得计入）
    snap_prev = {"_id": "2026-12-17", "sectors": {
        "sm-0001": {"codes": ["600001", "600002", "600010"], "n": 3},
        "sm-0002": {"codes": ["600003"], "n": 1}},
        "primary": {}}
    db[COLLECTION_SNAPSHOT].docs.append(snap_prev)
    sealed_prev_set = {"600001", "600002"}
    prev_info = {"000005": {"zhaban": True}}   # 昨日触板未封（今日成员之一）
    import backend.operations.theme_leader_baseline as baseline_mod
    orig = baseline_mod.sealed_and_info
    monkeypatch.setattr(baseline_mod, "sealed_and_info",
                        lambda db, date, dataset_id=None: (
                            ({"600001", "000005"}, {}, {"thsPoolFound": True})
                            if date == "2026-12-18"
                            else (set(sealed_prev_set), prev_info, {"thsPoolFound": True})))
    import backend.operations.jev_label_jiuyan as jlj_mod
    monkeypatch.setattr(jlj_mod, "jiuyan_streak_map",
                        lambda db, date, dataset_id=None: {"600001": 2})
    rows, meta = readers.day_leader_rows_master(db, "2026-12-18", prev_date="2026-12-17")
    assert meta.get("masterUnavailable") is None
    by_board = {r["board"]: r for r in rows}
    # 行集=分组名解析出的实体；成员=快照全成员（000005 是主数据成员但不在分组内）
    assert set(by_board) == {"存储芯片", "光伏组件"}
    row = by_board["存储芯片"]
    assert row["masterBasis"] is True and row["sectorId"] == "sm-0001"
    # 家数列=韭研分组口径（分组封板 {600001}）；板内名单/龙头仍实体口径（000005 是
    # 主数据成员但不在分组内），实体口径数随行 masterMemberN 并排透出
    assert row["boardN"] == 1 and sorted(row["boardCodes"]) == ["000005", "600001"]
    assert row["masterMemberN"] == 2 and row["boardNBasis"] == "label_group"
    assert row["code"] == "600001" and row["streak"] == 2
    # prevTotal=当日成员∩昨日封板（600010 昨日未封不计入）；prevStill=其中今日仍封
    assert row["prevTotal"] == 2 and row["prevStill"] == 1
    assert row["prevZhabanN"] == 1   # 000005 当日成员昨日触板未封
    assert by_board["光伏组件"]["masterBasis"] is True


def test_day_leader_rows_master_unresolved_group_keeps_raw_members(monkeypatch):
    db = _master_db()
    db._cols["jiuyan_action"] = FakeCol([
        {"_id": "2026-12-18:final", "fields": [
            {"name": "全新分组", "stocks": [{"code": "600003"}, {"code": "600001"}]}]},
    ])
    _patch_chain_sources(monkeypatch, sealed={"600003", "600001"}, prev_sealed=set(),
                         streaks={})
    rows, _meta = readers.day_leader_rows_master(db, "2026-12-18")
    row = next(r for r in rows if r["board"] == "全新分组")
    assert row["masterBasis"] is False and row["sectorId"] is None
    assert sorted(row["boardCodes"]) == ["600001", "600003"]   # 分组原成员


def test_day_leader_rows_master_board_n_label_group_merges_alias_fields(monkeypatch):
    """家数列=韭研分组口径：同实体多个分组名按码集累加不双计。"""
    db = _master_db()
    db._cols["jiuyan_action"] = FakeCol([
        {"_id": "2026-12-18:final", "fields": [
            {"name": "存储", "stocks": [{"code": "600001", "name": "甲", "time": "09:25:00"}]},
            {"name": "存储芯片", "stocks": [{"code": "000005"}]},
            {"name": "存储芯片", "stocks": [{"code": "000005"}]},
        ]},
    ])
    _patch_chain_sources(monkeypatch, sealed={"600001", "000005"}, prev_sealed=set(),
                         streaks={})
    rows, _meta = readers.day_leader_rows_master(db, "2026-12-18")
    by_board = {r["board"]: r for r in rows}
    assert set(by_board) == {"存储芯片"}   # 行集仍按实体去重，别名分组不派生第二行
    row = by_board["存储芯片"]
    assert row["boardN"] == 2 and sorted(row["boardCodes"]) == ["000005", "600001"]
    assert row["masterMemberN"] == 2 and row["boardNBasis"] == "label_group"


def test_day_leader_rows_master_snapshot_missing_degrades_whole_day(monkeypatch):
    db = _master_db()
    db._cols["jiuyan_action"] = _action_db()._cols["jiuyan_action"]
    db._cols.pop(COLLECTION_SNAPSHOT)
    _patch_chain_sources(monkeypatch, sealed={"600001"}, prev_sealed=set())
    rows, meta = readers.day_leader_rows_master(db, "2026-12-18")
    assert rows is None and meta["masterUnavailable"] == "snapshot_missing"


def test_promotion_by_board_master_dedupes_entities(monkeypatch):
    """同日两个分组名解析到同一实体：晋级只计一次（行集=实体）。"""
    db = _master_db()
    db._cols["jiuyan_action"] = FakeCol([
        {"_id": "2026-12-18:final", "fields": [
            {"name": "存储", "stocks": [{"code": "600001"}]},
            {"name": "存储芯片", "stocks": [{"code": "600001"}]},
        ]},
        {"_id": "2026-12-17:final", "fields": [
            {"name": "存储", "stocks": [{"code": "600001"}]},
        ]},
    ])
    db[COLLECTION_SNAPSHOT].docs.append(
        {"_id": "2026-12-17", "sectors": {"sm-0001": {"codes": ["600001"], "n": 1}},
         "primary": {}})
    import backend.operations.jev_label_jiuyan as jlj_d
    monkeypatch.setattr(jlj_d, "jiuyan_streak_map",
                        lambda db, date, dataset_id=None: {"600001": 2})
    import backend.operations.theme_leader_baseline as baseline_d
    monkeypatch.setattr(baseline_d, "sealed_and_info",
                        lambda db, date, dataset_id=None: ({"600001"}, {}, {"thsPoolFound": True}))
    out = readers.promotion_by_board_master(db, "2026-12-17", "2026-12-18")
    assert out["ok"] is True
    assert out["byBoard"] == {"存储芯片": 1}   # 两个分组名同实体，不双计


def test_promotion_by_board_master_counts_per_entity(monkeypatch):
    db = _master_db()
    db._cols["jiuyan_action"] = _action_db()._cols["jiuyan_action"]
    # 当日快照补 600009（昨日池外晋级样本，属存储芯片实体）
    db[COLLECTION_SNAPSHOT].docs[0]["sectors"]["sm-0001"]["codes"].append("600009")
    snap_prev = {"_id": "2026-12-17", "sectors": {
        "sm-0001": {"codes": ["600001", "600002", "600009"], "n": 3},
        "sm-0002": {"codes": ["600001"], "n": 1}},
        "primary": {}}
    db[COLLECTION_SNAPSHOT].docs.append(snap_prev)
    import backend.operations.jev_label_jiuyan as jlj
    monkeypatch.setattr(jlj, "jiuyan_streak_map",
                        lambda db, date, dataset_id=None: {"600001": 2, "600009": 1})
    import backend.operations.theme_leader_baseline as baseline
    monkeypatch.setattr(baseline, "sealed_and_info",
                        lambda db, date, dataset_id=None: (
                            {"600001", "600002", "600009", "600077"}, {},
                            {"thsPoolFound": True}))
    out = readers.promotion_by_board_master(db, "2026-12-17", "2026-12-18")
    assert out["ok"] is True
    # 600001 昨封今封且属两实体 → 各计一次；600009 晋级但昨日不在韭研名单池 → 池外披露
    assert out["byBoard"] == {"存储芯片": 3, "光伏组件": 1}
    assert out["ge2ByBoard"] == {"存储芯片": 1, "光伏组件": 1}
    assert out["outByBoard"] == {"存储芯片": 1}
    assert out["unattributed"] == ["600077"]   # 昨封今封但不属任何行集实体


def test_day_leader_rows_master_space_pool_candidates(monkeypatch):
    """space_mode：近池候选=同实体近池封板成员；v13 旗位=当日封板股独占，断板反包
    候选只作 reboundCandidates 披露。"""
    db = _master_db()
    db._cols["jiuyan_action"] = _action_db()._cols["jiuyan_action"]
    # 近池日快照（成员按实体取：12-17 档含 600002）
    db[COLLECTION_SNAPSHOT].docs.append(
        {"_id": "2026-12-17", "sectors": {"sm-0001": {"codes": ["600001", "600002"], "n": 2}},
         "primary": {}})
    import backend.operations.jev_label_jiuyan as jlj_s
    monkeypatch.setattr(jlj_s, "jiuyan_streak_map",
                        lambda db, date, dataset_id=None: (
                            {"600001": 1} if date == "2026-12-18" else {"600002": 2}))
    import backend.operations.theme_leader_baseline as baseline_s
    monkeypatch.setattr(baseline_s, "sealed_and_info",
                        lambda db, date, dataset_id=None: (
                            ({"600001"}, {}, {"thsPoolFound": True})
                            if date == "2026-12-18" else
                            ({"600002"}, {}, {"thsPoolFound": True})))
    rows, meta = readers.day_leader_rows_master(
        db, "2026-12-18", space_mode=True, pool_dates=["2026-12-17"],
        gain_fetcher=lambda codes, date: {c: 1.0 for c in codes},
        day_change_fetcher=lambda codes, date: {c: 2.0 for c in codes})
    by = {r["board"]: r for r in rows}
    row = by["存储芯片"]
    # 旗位=当日封板 600001（现役 streak 1）；600002 当日未封但近池真连板高度 2，
    # 只作反包候选披露（poolDay=最近封板日），gain10 再高也不夺旗
    assert row["code"] == "600001"
    assert row["leaderSealedToday"] is True and row["streak"] == 1
    rb = row["reboundCandidates"] or []
    assert [c["code"] for c in rb] == ["600002"] and rb[0]["poolDay"] == "2026-12-17"
    assert rb[0]["gain10"] == 1.0
    assert meta["leaderMode"] == "space"
    assert meta["leaderAttribution"] == {"version": "sector-master"}


def test_day_leader_rows_master_group_union_candidates(monkeypatch):
    """v13 候选池分组同源（2026-12-24，预登记 §三）：当日韭研分组并入码（不在主数据
    快照成员）进候选池可当选龙一；分组内今日断板股（近池封板）进近池反包披露——
    12-24 粤宏远A 实证（标的在分组/涨停原因均在机器人，快照成员外）。"""
    db = _master_db()
    action = FakeCol([
        {"_id": "2026-12-18:final", "fields": [
            {"name": "存储芯片", "stocks": [
                {"code": "600001", "name": "甲", "time": "09:25:00"},
                {"code": "600077", "name": "新题材股", "time": "09:30:00"},
                {"code": "600088", "name": "断板股", "time": "09:26:00"}]}]},
        {"_id": "2026-12-17:final", "fields": [
            {"name": "存储芯片",
             "stocks": [{"code": "600088", "name": "断板股"}]}]},
    ])
    db._cols["jiuyan_action"] = action
    import backend.operations.jev_label_jiuyan as jlj_u
    monkeypatch.setattr(jlj_u, "jiuyan_streak_map",
                        lambda db, date, dataset_id=None: (
                            {"600001": 1, "600077": 2} if date == "2026-12-18"
                            else {"600088": 2}))
    import backend.operations.theme_leader_baseline as baseline_u
    monkeypatch.setattr(baseline_u, "sealed_and_info",
                        lambda db, date, dataset_id=None: (
                            ({"600001", "600077"}, {}, {"thsPoolFound": True})
                            if date == "2026-12-18" else
                            ({"600088"}, {}, {"thsPoolFound": True})))
    rows, meta = readers.day_leader_rows_master(
        db, "2026-12-18", space_mode=True, pool_dates=["2026-12-17"],
        gain_fetcher=lambda codes, date: {c: 1.0 for c in codes},
        day_change_fetcher=lambda codes, date: {c: 2.0 for c in codes})
    row = {r["board"]: r for r in rows}["存储芯片"]
    assert row["code"] == "600077", "分组并入码（快照成员外）进候选池可当选龙一"
    assert row["streak"] == 2 and row["leaderSealedToday"] is True
    assert row["masterMemberN"] == 2 and row["boardN"] == 2
    rb = row["reboundCandidates"] or []
    assert [c["code"] for c in rb] == ["600088"], "分组内今日断板股进近池反包披露"
    assert rb[0]["poolDay"] == "2026-12-17"
    assert meta["leaderMode"] == "space"


# ══════════ 六路名字同轴契约 ══════════

def test_axis_contract_all_names_resolve_to_one_standard_name():
    """同轴：任一名字（实体名/别名）经归一表与经解析器得到同一标准名与同一实体。"""
    db = _master_db()
    alias = adaptors.root_alias_map_master(db)
    entities = resolver.registry(db).get("entities") or {}
    for name in set(alias) | {str(e.get("name")) for e in entities.values()
                              if e.get("status") == "active"}:
        resolved = resolver.resolve_sector(name, db)
        assert resolved is not None, name
        # 归一表值（未命中回落原值）与解析器标准名一致
        assert alias.get(name, name) == resolved["name"], name
        # 同一实体的全部别名收敛到同一 sectorId
        ent = entities[resolved["sectorId"]]
        assert ent.get("status") == "active"


def test_axis_contract_attribution_index_and_alias_agree(monkeypatch):
    """同轴：board_attribution 主归属 ∈ board_index 值域；labelGroups 名经归一表可得。"""
    db = _master_db()
    monkeypatch.setattr(
        "backend.services.theme.sector_master.sources.load_action_fields_fallback",
        lambda _db, date: [{"name": "存储", "stocks": [{"code": "600001"}]}]
        if date == "2026-12-18" else [])
    idx, _meta = adaptors.board_index_master(db, "2026-12-18", allow_lazy=False)
    attr = adaptors.board_attribution_master(db, {"600001": {}}, "2026-12-18",
                                             allow_lazy=False)
    assert attr["600001"]["board"] == idx["600001"]
    alias = adaptors.root_alias_map_master(db)
    for g in attr["600001"]["labelGroups"]:
        assert resolver.resolve_sector(alias.get(g, g), db) is not None


# ══════════ 收盘档 master 写入口形状 ══════════

def test_settle_day_master_doc_shape(monkeypatch):
    """master 模式收盘档：档级 membershipBasis/masterVersion/unresolvedNames +
    行级 sectorId/masterBasis；legacy 模式不新增任何键。"""
    import backend.operations.sector_nodes as sn

    master_rows = [
        {"board": "存储芯片", "sectorId": "sm-0001", "masterBasis": True,
         "code": "600001", "name": "甲", "streak": 2, "time": "09:25:00",
         "boardN": 2, "othersN": 1, "zhabanN": 0, "ladderShape": {"first": 1},
         "peerCodes": ["600005"], "boardCodes": ["600001", "600005"],
         "leaderSealedToday": True, "segment": "main"},
        {"board": "全新分组", "sectorId": None, "masterBasis": False,
         "code": "600003", "name": "丙", "streak": 1, "time": "09:31:00",
         "boardN": 1, "othersN": 0, "zhabanN": 0,
         "ladderShape": {"first": 1}, "peerCodes": [], "boardCodes": ["600003"],
         "leaderSealedToday": True, "segment": "main"},
    ]
    prom = {"ok": True, "byBoard": {}, "ge2ByBoard": {}, "outByBoard": {},
            "outGe2ByBoard": {}, "unattributed": []}
    monkeypatch.setattr(sn, "trading_dates_before", lambda db, date, n, dataset_id=None: [])
    monkeypatch.setattr(sn, "day_leader_rows",
                        lambda db, date, dataset_id, prev_date=None, **kw: (
                            list(master_rows), {"jiuyanFinalFound": True}))
    monkeypatch.setattr(sn, "_leader_day_states", lambda db, date, rows, dataset_id: {})
    monkeypatch.setattr(sn, "_promotion_by_board",
                        lambda db, prev_date, date, dataset_id: dict(prom))
    monkeypatch.setattr(sn, "board_count_history", lambda db, date, days=21, dataset_id=None: {})
    monkeypatch.setattr(sn, "_member_ratio_history",
                        lambda db, date, days=21, dataset_id=None: {})
    monkeypatch.setattr(sn, "_prev_nodes_of", lambda db, prev_date: None)
    monkeypatch.setattr(sn, "_agg_rows_compute", lambda db, date, dataset_id: [])
    monkeypatch.setattr(sn, "_static_rows_compute", lambda db, date, boards: {})
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: True)

    db = _master_db()
    db._cols["jiuyan_action"] = FakeCol([])
    out = sn.settle_day(db, "2026-12-18")
    assert out["status"] == "ok"
    nodes_doc = db._cols["hotlist_jev_sector_nodes"].docs[0]
    assert nodes_doc["membershipBasis"] == "sector_master"
    assert nodes_doc["masterVersion"] == resolver.registry(db).get("version")
    assert nodes_doc["unresolvedNames"] == ["全新分组"]
    row_by_board = {r["board"]: r for r in nodes_doc["rows"]}
    assert row_by_board["存储芯片"]["sectorId"] == "sm-0001"
    assert row_by_board["全新分组"]["masterBasis"] is False


# ══════════ 竞价板块读数 master 装配 ══════════

def _auction_master_env(monkeypatch):
    """竞价板块装配 master 夹具：T-1 档两行（一行带 sectorId、一行 legacy 名）、
    试盘归属、昨日封板池；重依赖全部打桩。"""
    db = _master_db()
    # 快照补 600004（仅属光伏组件）供多实体/成员宇宙断言
    db[COLLECTION_SNAPSHOT].docs[0]["sectors"]["sm-0002"]["codes"].append("600004")
    db[COLLECTION_SNAPSHOT].docs[0]["primary"]["600004"] = "光伏组件"
    db._cols["hotlist_jev_sector_nodes"] = FakeCol([{
        "tradingDate": "2026-12-17", "status": "ok", "rows": [
            {"board": "存储芯片", "node": "weakening", "count": 2,
             "sectorId": "sm-0001",
             "leader": {"code": "600001", "name": "甲", "streak": 2},
             "ladderShape": {"first": 1, "two": 0, "threePlus": 0},
             "countSeries": [["2026-12-16", 1], ["2026-12-17", 2]]},
            {"board": "存储", "node": "fermenting", "count": 1,   # legacy 旧档名
             "leader": {"code": "600002"}, "ladderShape": {"first": 1},
             "countSeries": []},
        ]}])
    db._cols["kpl_auction_matched"] = FakeCol([{
        "_id": "2026-12-18", "rows": {
            "600001": {"pct": 10.0, "amount": 10_000_000},
            "600003": {"pct": 5.0, "amount": 3_000_000},
            "600004": {"pct": 20.0, "amount": 1_000_000},
        }}])
    db._cols["market_quotes_auction"] = FakeCol([{
        "_id": "2026-12-18", "ts": 0, "late": False, "rows": {}}])
    import backend.operations.auction_trial_derive as atd
    monkeypatch.setattr(atd, "load_trial_rows", lambda db, date: ({}, {"state": "ok"}))
    import backend.operations.jev_relay_index as jri
    monkeypatch.setattr(jri, "_promotion_stats",
                        lambda db, prev_date, date, dataset_id: {
                            "ok": True, "base": ["600001", "600004"]})
    import backend.operations.jev_label_jiuyan as jl
    monkeypatch.setattr(jl, "trading_dates_before",
                        lambda db, date, n, **kw: ["2026-12-17"])
    import backend.operations.theme_leader_baseline as tlb
    monkeypatch.setattr(tlb, "board_count_history", lambda db, date, days=3: {})
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: True)
    return db


class _ReadFailCol:
    """registry 来源集合读失败假件：find 抛异常，走解析器读失败结构化降级路径。"""

    def find(self, q=None, proj=None):
        raise RuntimeError("db down")


def test_auction_inputs_master_universe_and_prev_rows_by_sector(monkeypatch):
    """master 装配：成员宇宙=快照全成员；T-1 档行按 sectorId/别名归一到标准名键；
    行集=T-1 标准名 ∪ 试盘实体归属；昨日封板池按实体归属分板（一股多实体各计一次）。"""
    from backend.operations import auction_sector_nodes as asn
    db = _auction_master_env(monkeypatch)
    inputs = asn.load_auction_board_inputs(db, "2026-12-18")
    assert inputs["meta"]["membershipBasis"] == "sector_master"
    assert "masterUnavailable" not in inputs["meta"]
    # 档级宇宙计数与 master 分支实际使用的同一快照口径（结算日）
    assert inputs["meta"]["boardIndexUniverseN"] == inputs["meta"]["universeN"]
    # 成员宇宙：存储芯片={600001,600002,000005}，光伏组件={600001,600003,600004}
    assert sorted(inputs["members_by_board"]["存储芯片"]) == ["000005", "600001", "600002"]
    assert sorted(inputs["members_by_board"]["光伏组件"]) == ["600001", "600003", "600004"]
    # T-1 档行：新档 sectorId 行与旧档别名行归一到同一标准名（后者不覆盖前者）
    assert set(inputs["prev_rows"]) == {"存储芯片"}
    assert inputs["prev_rows"]["存储芯片"].get("sectorId") == "sm-0001"
    # 行集 = T-1 标准名 ∪ 试盘实体归属（试盘行为空 → 只含 T-1 标准名）
    assert set(inputs["boards"]) == {"存储芯片"}
    # 昨日封板池：600001 属两实体 → 各计一次；600004 仅属光伏组件
    assert sorted(inputs["base_by_board"]["存储芯片"]) == ["600001"]
    assert sorted(inputs["base_by_board"]["光伏组件"]) == ["600001", "600004"]


def test_auction_inputs_master_snapshot_missing_degrades(monkeypatch):
    """快照缺席：宇宙为空 + masterUnavailable，整档降级不回退产业树宇宙。"""
    from backend.operations import auction_sector_nodes as asn
    db = _auction_master_env(monkeypatch)
    db._cols.pop(COLLECTION_SNAPSHOT)
    resolver.reset_sector_master_cache()
    inputs = asn.load_auction_board_inputs(db, "2026-12-18")
    assert inputs["b_idx"] == {}
    assert inputs["meta"]["masterUnavailable"] == "snapshot_missing"
    doc = asn.settle_auction_sector_nodes(db, "2026-12-18")
    assert doc["status"] == "degraded"
    assert doc["rows"] == []


def test_auction_inputs_master_snapshot_stale_disclosed(monkeypatch):
    """当日档缺、旧档在：成员宇宙回落 ≤date 最新旧档照常产出，档级 meta
    披露 masterStale/membershipSnapshotDate（boardMeta.stale 同真），不整档降级。"""
    from backend.operations import auction_sector_nodes as asn
    db = _auction_master_env(monkeypatch)
    db[COLLECTION_SNAPSHOT].docs[0]["_id"] = "2026-12-17"
    resolver.reset_sector_master_cache()
    inputs = asn.load_auction_board_inputs(db, "2026-12-18")
    assert inputs["meta"]["masterStale"] is True
    assert inputs["meta"]["membershipSnapshotDate"] == "2026-12-17"
    assert inputs["meta"]["boardMeta"]["stale"] is True
    assert "masterUnavailable" not in inputs["meta"]
    # 行情快照补一行 → 无其余原料缺：档照常 ok 产出（旧档回落不降级）
    db._cols["market_quotes_auction"].docs[0]["rows"] = {"600002": {"pct": 3.0}}
    doc = asn.settle_auction_sector_nodes(db, "2026-12-18")
    assert doc["status"] == "ok"
    assert doc["meta"]["masterStale"] is True
    assert doc["meta"]["membershipSnapshotDate"] == "2026-12-17"
    assert doc["meta"]["boardMeta"]["stale"] is True
    assert [r["board"] for r in doc["rows"]] == ["存储芯片"]


def test_auction_inputs_master_registry_read_failure_degrades(monkeypatch):
    """实体注册表读失败：名字解析与成员名全不可用 → universe_missing（原因带
    read_failed）整档降级，不落「ok 但成员全空」档；快照本身在档（boardMeta
    带快照日，缺席原因不是 snapshot_missing）。"""
    from backend.operations import auction_sector_nodes as asn
    db = _auction_master_env(monkeypatch)
    db._cols[COLLECTION_MASTER] = _ReadFailCol()
    resolver.reset_sector_master_cache()
    inputs = asn.load_auction_board_inputs(db, "2026-12-18")
    assert "read_failed" in inputs["meta"]["masterUnavailable"]
    assert inputs["meta"]["masterUnavailable"] != "snapshot_missing"
    assert inputs["meta"]["boardMeta"]["batchDate"] == "2026-12-18"
    doc = asn.settle_auction_sector_nodes(db, "2026-12-18")
    assert doc["status"] == "degraded"
    assert doc["rows"] == []


def test_auction_inputs_master_rowset_includes_trial_attribution(monkeypatch):
    """试盘归属行集：试盘行按主数据标准名归属并入 master 行集，结算出对应板块行。"""
    from backend.operations import auction_sector_nodes as asn
    import backend.operations.auction_trial_derive as atd
    db = _auction_master_env(monkeypatch)
    monkeypatch.setattr(atd, "load_trial_rows",
                        lambda db, date: ({"600003": {"pct0925": 5.0}},
                                          {"state": "ok"}))
    monkeypatch.setattr("backend.services.jev.jiuyan_board.board_attribution",
                        lambda db, rows, date=None: {"600003": {"board": "光伏组件"}})
    inputs = asn.load_auction_board_inputs(db, "2026-12-18")
    assert inputs["boards"] == {"存储芯片", "光伏组件"}
    doc = asn.settle_auction_sector_nodes(db, "2026-12-18")
    assert {r["board"] for r in doc["rows"]} == {"存储芯片", "光伏组件"}


def test_auction_settle_master_row_sector_id_outside_frozen_keys(monkeypatch):
    """master 结算：行级 sectorId/masterBasis 是冻结行键集之外的新增键，既有行键不变；
    档级带 membershipBasis、masterVersion、unresolvedNames、seriesBasis。"""
    from backend.operations import auction_sector_nodes as asn
    db = _auction_master_env(monkeypatch)
    doc = asn.settle_auction_sector_nodes(db, "2026-12-18")
    assert doc["meta"]["membershipBasis"] == "sector_master"
    assert doc["masterVersion"] == resolver.registry(db).get("version")
    for r in doc["rows"]:
        assert set(asn._SETTLE_ROW_KEYS) <= set(r)
        assert r["sectorId"] is not None
        assert r["masterBasis"] is True   # 行板块解析到实体 = 读数按主数据成员宇宙
    # 行集=T-1 标准名（试盘行为空）：只出存储芯片一行
    assert [r["board"] for r in doc["rows"]] == ["存储芯片"]
    assert doc["rows"][0]["sectorId"] == "sm-0001"
    # 全部行解析到实体、试盘行为空 → 档级未解析名为空集
    assert doc["unresolvedNames"] == []
    # 归档基准披露：结构四键（masterDocDays/mixed 按库内实档计数，此处只钉形状）
    assert set(doc["seriesBasis"]) == {"basis", "windowDays", "masterDocDays", "mixed"}
    assert doc["seriesBasis"]["basis"] == "sector_master"
    assert doc["seriesBasis"]["windowDays"] == 21
    # 成员宇宙按快照全成员：存储芯片 3 只成员、600001 竞价涨停 → n0a=1、promA=1
    # （600001 在昨日封板池）；光伏组件不在行集不出行（600004 的涨停不计入）
    inputs = asn.load_auction_board_inputs(db, "2026-12-18")
    rd = asn.auction_board_readings(inputs, "存储芯片")
    assert rd["memberN"] == 3 and rd["knownN"] == 1
    assert rd["n0a"] == 1 and rd["promA"] == 1


class _FilterCol(FakeCol):
    """find 按等值/$lt/$ne 过滤的假集合（series_basis 档数计数须真过滤）。"""

    def find(self, q=None, proj=None):
        return [dict(d) for d in self.docs if self._match(d, q)]


def test_auction_settle_series_basis_counts_master_docs(monkeypatch):
    """归档基准披露按实档计数：窗口内 membershipBasis=sector_master 的收盘节点档
    2 档 → masterDocDays=2、mixed=True（不足 21，序列仍跨两种成员基准）；读失败
    → masterDocDays=None、mixed=None（不伪 0）。"""
    from backend.operations import auction_sector_nodes as asn
    db = _auction_master_env(monkeypatch)
    db._cols["hotlist_jev_sector_nodes"] = _FilterCol([
        {"_id": "2026-12-17:SECTOR_NODES", "tradingDate": "2026-12-17", "rows": [
            {"board": "存储芯片", "node": "weakening", "count": 2,
             "leader": {"code": "600001"}, "ladderShape": {"first": 1},
             "countSeries": []}]},
        {"_id": "2026-12-15:SECTOR_NODES", "tradingDate": "2026-12-15",
         "membershipBasis": "sector_master", "rows": []},
        {"_id": "2026-12-16:SECTOR_NODES", "tradingDate": "2026-12-16",
         "membershipBasis": "sector_master", "rows": []},
    ])
    resolver.reset_sector_master_cache()
    doc = asn.settle_auction_sector_nodes(db, "2026-12-18")
    assert doc["seriesBasis"] == {"basis": "sector_master", "windowDays": 21,
                                  "masterDocDays": 2, "mixed": True}

    class _BoomCol:
        """整表读取（归档档数计数）抛错；单档读取照常缺档，失败只落在计数一处。"""

        def find(self, q=None, proj=None):
            raise RuntimeError("db down")

        def find_one(self, q=None, proj=None, **kw):
            return None

    db2 = _auction_master_env(monkeypatch)
    db2._cols["hotlist_jev_sector_nodes"] = _BoomCol()
    resolver.reset_sector_master_cache()
    doc2 = asn.settle_auction_sector_nodes(db2, "2026-12-18")
    assert doc2["seriesBasis"]["masterDocDays"] is None
    assert doc2["seriesBasis"]["mixed"] is None


def test_auction_settle_unresolved_names_union(monkeypatch):
    """档级未解析名 = T-1 行未解析名 ∪ 试盘行集未解析名（去重排序）；未解析行
    masterBasis=False 不伪装主数据口径。"""
    from backend.operations import auction_sector_nodes as asn
    import backend.operations.auction_trial_derive as atd
    db = _auction_master_env(monkeypatch)
    db._cols["hotlist_jev_sector_nodes"] = _FilterCol([
        {"_id": "2026-12-17:SECTOR_NODES", "tradingDate": "2026-12-17", "rows": [
            {"board": "旧名", "node": "weakening", "count": 1,   # 指向退役实体的别名
             "sectorId": "sm-0004",
             "leader": {"code": "600002"}, "ladderShape": {"first": 1},
             "countSeries": []}]},
        {"_id": "2026-12-15:SECTOR_NODES", "tradingDate": "2026-12-15",
         "membershipBasis": "sector_master", "rows": []},
    ])
    resolver.reset_sector_master_cache()
    monkeypatch.setattr(atd, "load_trial_rows",
                        lambda db_, date: ({"600003": {"pct0925": 5.0}}, {"state": "ok"}))
    monkeypatch.setattr("backend.services.jev.jiuyan_board.board_attribution",
                        lambda db_, rows, date=None: {
                            "600003": {"board": "全新分组", "boardBridge": ["光伏组件"]}})
    doc = asn.settle_auction_sector_nodes(db, "2026-12-18")
    row_by_board = {r["board"]: r for r in doc["rows"]}
    # 「旧名」别名目标实体已退役 → 按名重解析仍失败：原名出行、不标主数据口径
    assert row_by_board["旧名"]["masterBasis"] is False
    assert row_by_board["旧名"]["sectorId"] is None
    # boardBridge（光伏组件）不入行集：多归属成员仍在宇宙内分板计数，不派生行
    assert "光伏组件" not in row_by_board
    assert row_by_board["全新分组"]["masterBasis"] is False
    assert doc["unresolvedNames"] == ["全新分组", "旧名"]


def test_universe_master_rowset_sources_disclosure(monkeypatch):
    """行集来源披露：prevRows=T-1 归一标准名数、trialDisplay=boardDisplay 展示
    归属（boardDisplay 缺席回落 board 主归属，计入 trialBoardFallback）；多归属
    boardBridge 不入行集（成员仍在宇宙内分板计数）；试盘行未解析名单列披露。"""
    from backend.services.theme.sector_master import readers
    db = _master_db()
    prev_rows = {"存储芯片": {"board": "存储芯片", "sectorId": "sm-0001", "count": 2}}
    attr = {"600003": {"board": "光伏组件", "boardBridge": ["存储芯片"],
                      "boardDisplay": "光伏组件"},
            "600009": {"board": "全新分组"}}
    out = readers.auction_board_universe_master(db, "2026-12-18", prev_rows, set(), attr)
    assert out["meta"]["rowsetSources"] == {"prevRows": 1, "trialDisplay": 1,
                                            "trialBoardFallback": 1}
    # boardBridge 的存储芯片不入行集（prevRows 已有同名行）；多归属不派生行
    assert out["boards"] == {"存储芯片", "光伏组件", "全新分组"}
    assert out["meta"]["trialRowsUnresolved"] == ["全新分组"]
    assert out["meta"]["prevRowsUnresolved"] == []
    # 试盘行为空：trial 两键计数为 0（结构化在案，不缺席）
    out2 = readers.auction_board_universe_master(db, "2026-12-18", prev_rows, set(), {})
    assert out2["meta"]["rowsetSources"] == {"prevRows": 1, "trialDisplay": 0,
                                             "trialBoardFallback": 0}
    # 宇宙缺席（无快照）：整层降级，不落伪行集来源计数
    db3 = _master_db()
    db3._cols.pop(COLLECTION_SNAPSHOT)
    out3 = readers.auction_board_universe_master(db3, "2026-12-18", prev_rows, set(), attr)
    assert out3.get("universe_missing") and out3["meta"] == {}


def test_universe_master_retired_sector_id_row_reresolved():
    """T-1 行 sectorId 指向退役实体：按行板块名重解析取在役实体出行（行挂新
    sectorId）；重解析不到按原名出行并计入未解析，不沿用退役实体名；旧档无 ID
    行经别名补挂在役实体。"""
    from backend.services.theme.sector_master import readers
    db = _master_db()
    prev_rows = {
        # sectorId 指向退役实体 sm-0004，但名字「存储」是在役别名 → 重解析到 sm-0001
        "存储": {"board": "存储", "sectorId": "sm-0004", "count": 2},
        # 旧档无 ID：别名「组件」解析到 sm-0002
        "组件": {"board": "组件", "count": 1},
        # 别名目标实体已退役且名字解析不到：原名出行 + 未解析计数
        "旧名": {"board": "旧名", "sectorId": "sm-0004", "count": 1},
    }
    out = readers.auction_board_universe_master(db, "2026-12-18", prev_rows, set(), {})
    assert set(out["prev_rows"]) == {"存储芯片", "光伏组件", "旧名"}
    assert out["prev_rows"]["存储芯片"]["sectorId"] == "sm-0001"
    assert out["prev_rows"]["光伏组件"]["sectorId"] == "sm-0002"
    assert out["prev_rows"]["旧名"]["sectorId"] is None
    assert out["meta"]["prevRowsUnresolved"] == ["旧名"]
