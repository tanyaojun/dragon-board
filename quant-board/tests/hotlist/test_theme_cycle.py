# -*- coding: utf-8 -*-
"""题材周期状态机测试（v5 预登记 §五，P2 立项九裁决，2026-11-02）。

裁决锚：Q1=B 首日按节点定态；Q2=A gain10 创 20 日新高；Q3=A 终态吸收；
Q4=A 窗满复用 P1 池窗（池空即满）；迁移优先级 事件>终结>转弱>主升。
"""
from __future__ import annotations

from backend.analysis.hotlist.theme_cycle import (initial_state, replay,
                                                  step_day)


# ---------- 初始态（Q1=B） ----------

def test_initial_state_mapping():
    assert initial_state("mainline") == "mainrise"
    assert initial_state("brewing") == "mainrise"
    assert initial_state("fermenting") == "mainrise"
    assert initial_state("wzs") == "wzs"
    assert initial_state("weakening") == "weakening"
    assert initial_state("collapse") == "weakening"
    assert initial_state("normal") == "weakening"
    assert initial_state("unknown") == "weakening"
    # ice 首日不得直定终态（Q3:A 吸收性=死锁），归转弱
    assert initial_state("ice") == "weakening"


# ---------- 单步迁移 ----------

def test_event_beats_everything():
    """弱转强事件优先：转弱态事件命中→wzs；主升态事件命中→wzs。"""
    st, tr = step_day("weakening", node="weakening",
                      event_types=["leaderRebound"], leader_broken=False,
                      leader_advanced=False, gain10_new_high=False,
                      window_open=True, window_full=False)
    assert st == "wzs" and tr["trigger"] == "wzs_event"

    st, tr = step_day("mainrise", node="brewing", event_types=["benchmarkAdvance"],
                      leader_broken=False, leader_advanced=True,
                      gain10_new_high=False, window_open=False, window_full=False)
    assert st == "wzs" and tr["evidence"]["events"] == ["benchmarkAdvance"]


def test_terminal_requires_window_full_and_ice():
    """终结=窗满+ice，仅转弱态；窗未满或节点非 ice 都不终结。"""
    st, _ = step_day("weakening", node="ice", event_types=[],
                     leader_broken=False, leader_advanced=False,
                     gain10_new_high=False, window_open=True, window_full=False)
    assert st == "weakening"      # 窗未满
    st, tr = step_day("weakening", node="ice", event_types=[],
                      leader_broken=False, leader_advanced=False,
                      gain10_new_high=False, window_open=True, window_full=True)
    assert st == "terminal" and tr["trigger"] == "window_full_ice"
    # collapse 不触发终结（裁决 7），停留转弱
    st, _ = step_day("weakening", node="collapse", event_types=[],
                     leader_broken=False, leader_advanced=False,
                     gain10_new_high=False, window_open=True, window_full=True)
    assert st == "weakening"
    # 主升态窗满+ice 不终结（无观察窗语境）
    st, _ = step_day("mainrise", node="ice", event_types=[],
                     leader_broken=False, leader_advanced=False,
                     gain10_new_high=False, window_open=True, window_full=True)
    assert st == "mainrise"


def test_terminal_absorbing():
    """Q3=A：终结=终态，任何输入不可迁出。"""
    st, tr = step_day("terminal", node="mainline", event_types=["leaderRebound"],
                      leader_broken=False, leader_advanced=True,
                      gain10_new_high=True, window_open=False, window_full=False)
    assert st == "terminal" and tr is None


def test_weaken_triggers_from_mainrise_and_wzs():
    st, tr = step_day("mainrise", node="normal", event_types=[],
                      leader_broken=True, leader_advanced=False,
                      gain10_new_high=False, window_open=False, window_full=False)
    assert st == "weakening" and tr["trigger"] == "leader_broken"
    st, tr = step_day("mainrise", node="collapse", event_types=[],
                      leader_broken=False, leader_advanced=False,
                      gain10_new_high=False, window_open=False, window_full=False)
    assert st == "weakening" and "node_weakening" in tr["trigger"]
    # wzs 态龙一再断板 → 回转弱（窗重开由 replay 层管）
    st, _ = step_day("wzs", node="normal", event_types=[],
                     leader_broken=True, leader_advanced=False,
                     gain10_new_high=False, window_open=False, window_full=False)
    assert st == "weakening"


def test_mainrise_triggers_from_weakening_and_wzs():
    for trig_kwargs, want in (
            ({"node": "brewing"}, "node_uptrend"),
            ({"node": None, "leader_advanced": True}, "leader_advance"),
            ({"node": None, "gain10_new_high": True}, "gain10_new_high")):
        kw = dict(node=None, event_types=[], leader_broken=False,
                  leader_advanced=False, gain10_new_high=False,
                  window_open=True, window_full=False)
        kw.update(trig_kwargs)
        st, tr = step_day("weakening", **kw)
        assert st == "mainrise" and want in tr["trigger"]
    # wzs 证据续强 → 主升
    st, _ = step_day("wzs", node="mainline", event_types=[],
                     leader_broken=False, leader_advanced=False,
                     gain10_new_high=False, window_open=False, window_full=False)
    assert st == "mainrise"


def test_no_evidence_no_migration():
    """无证据不得迁移：主升无触发停留主升。"""
    st, tr = step_day("mainrise", node="normal", event_types=[],
                      leader_broken=False, leader_advanced=False,
                      gain10_new_high=False, window_open=False, window_full=False)
    assert st == "mainrise" and tr is None


# ---------- 重放（窗口跟踪 + 首见定态） ----------

def _day(date, nodes=None, events=None, leaders=None, pool=None):
    return {"date": date, "nodes": nodes or {}, "events": events or [],
            "leaders": leaders or [], "pool_boards": pool or set()}


def test_replay_window_full_ice_terminal():
    """重放场景：主升→龙一断板转弱开窗→池在位三日→池空+ice→终结。"""
    ld = {"board": "机器人", "segment": "main", "code": "600111",
          "name": "沪工", "leaderSealedToday": True, "streak": 3}
    broken = dict(ld, leaderSealedToday=False, prevLeaderCode="600111",
                  reboundCodes=["600111"])
    days = [
        _day("2026-10-27", nodes={"机器人": "mainline"}, leaders=[ld]),
        _day("2026-10-28", nodes={"机器人": "normal"},
             leaders=[broken], pool={("机器人", "main")}),        # 断板开窗 k0
        _day("2026-10-29", nodes={"机器人": "weakening"},
             pool={("机器人", "main")}),                          # k1 在池
        _day("2026-10-30", nodes={"机器人": "weakening"},
             pool={("机器人", "main")}),                          # k2 末窗
        _day("2026-10-31", nodes={"机器人": "ice"}),              # 池空=窗满+ice
    ]
    out = replay(days)
    rows = {r["date"]: {(x["board"], x["segment"]): x for x in r["rows"]}
            for r in out}
    assert rows["2026-10-27"][("机器人", "main")]["state"] == "mainrise"
    assert rows["2026-10-28"][("机器人", "main")]["state"] == "weakening"
    assert rows["2026-10-28"][("机器人", "main")]["transition"]["trigger"] \
        == "leader_broken"
    assert rows["2026-10-30"][("机器人", "main")]["state"] == "weakening"
    last = rows["2026-10-31"][("机器人", "main")]
    assert last["state"] == "terminal" and last["migrated"]
    assert last["transition"]["trigger"] == "window_full_ice"


def test_replay_rebound_within_window():
    """窗内反包：转弱→事件命中→wzs；再断板回转弱。"""
    ld = {"board": "机器人", "segment": "main", "code": "600111",
          "name": "沪工", "leaderSealedToday": True, "streak": 3}
    days = [
        _day("d1", nodes={"机器人": "mainline"}, leaders=[ld]),
        _day("d2", nodes={"机器人": "normal"},
             leaders=[dict(ld, leaderSealedToday=False, streak=None,
                           prevLeaderCode="600111", reboundCodes=["600111"])],
             pool={("机器人", "main")}),
        _day("d3", nodes={"机器人": "weakening"},
             events=[{"board": "机器人", "segment": "main",
                      "type": "leaderRebound"}],
             leaders=[dict(ld, streak=4)],
             pool={("机器人", "main")}),
        _day("d4", nodes={"机器人": "weakening"},
             leaders=[dict(ld, leaderSealedToday=False, streak=None,
                           prevLeaderCode="600111", reboundCodes=["600111"])],
             pool={("机器人", "main")}),
    ]
    out = replay(days)
    seq = [r["rows"][0]["state"] for r in out]
    assert seq == ["mainrise", "weakening", "wzs", "weakening"]


def test_replay_first_seen_node_state_and_absent_boards():
    """首见板块按节点定态（Q1=B）；当日缺席板块不留痕但状态记忆保留。"""
    days = [
        _day("d1", nodes={"机器人": "brewing"}),
        _day("d2"),                                    # 板块整体缺席
        _day("d3", nodes={"机器人": "collapse"}),
    ]
    out = replay(days)
    assert out[0]["rows"][0]["state"] == "mainrise"
    assert out[1]["rows"] == []
    assert out[2]["rows"][0]["prev"] == "mainrise"       # 从记忆态迁移
    assert out[2]["rows"][0]["state"] == "weakening"


# ---------- 操作层：终态吸收的续跑语义（Q3:A + 2026-11-02 展示清理裁决） ----------

class _FakeCol:
    def __init__(self):
        self.docs = {}

    def find(self, query, projection=None):
        td = query.get("tradingDate")
        rows = [d for d in self.docs.values()
                if td is None or d.get("tradingDate") == td]
        return list(rows)

    def replace_one(self, q, doc, upsert=False):
        self.docs[doc["_id"]] = doc


class _FakeDb:
    def __init__(self):
        self._cols = {}

    def __getitem__(self, name):
        return self._cols.setdefault(name, _FakeCol())


def test_ops_resume_from_terminal_no_window_and_terminated_on(monkeypatch):
    """终态续跑：重启命中（节点回暖+龙一在场，R1/R2/R3:A）→ cycleRound+1；
    上一轮 terminatedOn 保留为上轮终态记录；终态不恢复窗。"""
    import backend.operations.theme_cycle as ops

    db = _FakeDb()
    col = db[ops.COLLECTION]
    col.docs["2026-11-01:大消费:main"] = {
        "_id": "2026-11-01:大消费:main", "tradingDate": "2026-11-01",
        "board": "大消费", "segment": "main", "state": "terminal",
        "windowOpenedOn": None, "terminatedOn": "2026-06-16",
        "cycleRound": 0}

    monkeypatch.setattr(ops, "trading_dates_before",
                        lambda db_, date, n, ds: ["2026-11-01"])
    # 当日节点回暖+龙一在场：P3 重启判据命中 → mainrise（第 2 轮）
    monkeypatch.setattr(ops, "collect_day_inputs", lambda *a, **k: {
        "date": "2026-11-02", "nodes": {"大消费": "brewing"},
        "events": [], "pool_boards": set(), "reconcile_gaps": [],
        "leaders": [{"board": "大消费", "segment": "main", "code": "001219",
                     "leaderSealedToday": True, "streak": 6,
                     "gain10NewHigh": True}]})
    summary = ops.build_and_save_theme_cycle(db, ["2026-11-02"])
    doc = col.docs["2026-11-02:大消费:main"]
    assert summary["rows"] == 1
    assert doc["state"] == "mainrise"              # P3 重启
    assert doc["transition"]["trigger"] == "cycle_restart"
    assert doc["cycleRound"] == 1                  # 第 2 轮
    assert doc["terminatedOn"] == "2026-06-16"     # 上一轮终结日保留
    assert doc["windowOpenedOn"] is None           # 新周期窗全新


def test_ops_terminal_absorbs_without_restart_evidence(monkeypatch):
    """终态+无重启证据（节点 ice、无龙一）→ 吸收维持，terminatedOn 沿用。"""
    import backend.operations.theme_cycle as ops

    db = _FakeDb()
    col = db[ops.COLLECTION]
    col.docs["2026-11-01:某板块:main"] = {
        "_id": "2026-11-01:某板块:main", "tradingDate": "2026-11-01",
        "board": "某板块", "segment": "main", "state": "terminal",
        "windowOpenedOn": None, "terminatedOn": "2026-06-16",
        "cycleRound": 0}

    monkeypatch.setattr(ops, "trading_dates_before",
                        lambda db_, date, n, ds: ["2026-11-01"])
    monkeypatch.setattr(ops, "collect_day_inputs", lambda *a, **k: {
        "date": "2026-11-02", "nodes": {"某板块": "ice"},
        "events": [], "pool_boards": set(), "reconcile_gaps": [],
        "leaders": []})
    ops.build_and_save_theme_cycle(db, ["2026-11-02"])
    doc = col.docs["2026-11-02:某板块:main"]
    assert doc["state"] == "terminal"
    assert doc["cycleRound"] == 0
    assert doc["terminatedOn"] == "2026-06-16"


def test_ops_terminal_transition_records_day_and_clears_window(monkeypatch):
    """终结发生日：落 terminatedOn=当日，windowOpenedOn 清空。"""
    import backend.operations.theme_cycle as ops

    db = _FakeDb()
    col = db[ops.COLLECTION]
    col.docs["2026-11-01:某板块:main"] = {
        "_id": "2026-11-01:某板块:main", "tradingDate": "2026-11-01",
        "board": "某板块", "segment": "main", "state": "weakening",
        "windowOpenedOn": "2026-10-28", "terminatedOn": None}

    def _dates(db_, date, n, ds):
        return ["2026-10-30", "2026-11-01"][-n:]

    monkeypatch.setattr(ops, "trading_dates_before", _dates)
    monkeypatch.setattr(ops, "collect_day_inputs", lambda *a, **k: {
        "date": "2026-11-02", "nodes": {"某板块": "ice"},
        "events": [], "pool_boards": set(), "reconcile_gaps": [],
        "leaders": []})
    ops.build_and_save_theme_cycle(db, ["2026-11-02"])
    doc = col.docs["2026-11-02:某板块:main"]
    assert doc["state"] == "terminal"
    assert doc["transition"]["trigger"] == "window_full_ice"
    assert doc["terminatedOn"] == "2026-11-02"
    assert doc["windowOpenedOn"] is None


# ---------- P3 周期重启（R1-R4 全 A，2026-11-02） ----------

def test_restart_node_uptrend_with_board_present():
    """R1:A+R2:A：终态+节点回暖+板块在场→重启 mainrise（cycle_restart）。"""
    st, tr = step_day("terminal", node="brewing", event_types=[],
                      leader_broken=False, leader_advanced=False,
                      gain10_new_high=False, window_open=False,
                      window_full=False, board_present=True)
    assert st == "mainrise" and tr["trigger"] == "cycle_restart"
    assert tr["from"] == "terminal" and tr["evidence"]["boardPresent"] is True


def test_restart_blocked_without_board_presence():
    """R2:A 反例：节点回暖但无龙一行、不在池→吸收维持（防节点噪声误重启）。"""
    st, tr = step_day("terminal", node="fermenting", event_types=[],
                      leader_broken=False, leader_advanced=False,
                      gain10_new_high=False, window_open=False,
                      window_full=False, board_present=False)
    assert st == "terminal" and tr is None


def test_restart_leader_advanced_and_gain10_and_event_target():
    """R1:A：龙一晋级/新高均可触发；事件命中→wzs（事件语义优先）。"""
    st, tr = step_day("terminal", node="weakening", event_types=[],
                      leader_broken=False, leader_advanced=True,
                      gain10_new_high=True, window_open=False,
                      window_full=False, board_present=True)
    assert st == "mainrise" and tr["trigger"] == "cycle_restart"

    st, tr = step_day("terminal", node="ice", event_types=["leaderRebound"],
                      leader_broken=False, leader_advanced=False,
                      gain10_new_high=False, window_open=False,
                      window_full=False, board_present=True)
    assert st == "wzs" and tr["trigger"] == "cycle_restart"


def test_terminal_absorbs_without_evidence():
    """无重启证据（节点 ice/normal+无龙一）→ 吸收维持（Q3:A 残余语义）。"""
    st, tr = step_day("terminal", node="normal", event_types=[],
                      leader_broken=False, leader_advanced=False,
                      gain10_new_high=False, window_open=False,
                      window_full=False, board_present=True)
    assert st == "terminal" and tr is None


def test_replay_restart_rounds_and_fresh_window():
    """replay：重启后 cycleRound+1 且逐日沿用；新周期窗全新（旧窗不复用）。"""
    days = [
        # 第 0 轮：断板开窗→冰点终结
        {"date": "D1", "nodes": {"甲": "fermenting"}, "events": [],
         "leaders": [{"board": "甲", "segment": "main", "code": "1",
                      "leaderSealedToday": True, "streak": 2}]},
        {"date": "D2", "nodes": {"甲": "weakening"}, "events": [],
         "leaders": [{"board": "甲", "segment": "main", "code": "1",
                      "leaderSealedToday": False, "streak": 2,
                      "prevLeaderCode": "1", "reboundCodes": ["1"]}]},
        {"date": "D3", "nodes": {"甲": "ice"}, "events": [], "leaders": []},
        {"date": "D4", "nodes": {"甲": "ice"}, "events": [], "leaders": []},
        {"date": "D5", "nodes": {"甲": "ice"}, "events": [], "leaders": []},
        # D6=开窗后第 3 交易日+ice → 终结
        {"date": "D6", "nodes": {"甲": "ice"}, "events": [], "leaders": []},
        # D7：节点回暖+龙一在场 → 重启（round=1）
        {"date": "D7", "nodes": {"甲": "brewing"}, "events": [],
         "leaders": [{"board": "甲", "segment": "main", "code": "9",
                      "leaderSealedToday": True, "streak": 1}]},
        # D8：round 沿用
        {"date": "D8", "nodes": {"甲": "brewing"}, "events": [],
         "leaders": [{"board": "甲", "segment": "main", "code": "9",
                      "leaderSealedToday": True, "streak": 2}]},
    ]
    recs = replay(days)
    by_date = {r["date"]: r for r in recs}
    rows_d6 = [r for r in by_date["D6"]["rows"] if r["board"] == "甲"]
    assert rows_d6[0]["state"] == "terminal"
    assert rows_d6[0]["cycleRound"] == 0
    rows_d7 = [r for r in by_date["D7"]["rows"] if r["board"] == "甲"]
    assert rows_d7[0]["state"] == "mainrise"
    assert rows_d7[0]["transition"]["trigger"] == "cycle_restart"
    assert rows_d7[0]["cycleRound"] == 1
    rows_d8 = [r for r in by_date["D8"]["rows"] if r["board"] == "甲"]
    assert rows_d8[0]["state"] == "mainrise"
    assert rows_d8[0]["cycleRound"] == 1


# ---------- 操作层：master 跨日按实体续态 ----------

class _RegistryCol:
    """注册表假件：find 全量（registry 无过滤查询）、find_one 按 _id 等值（release）。"""

    def __init__(self, docs=None):
        self.docs = [dict(d) for d in (docs or [])]

    def find(self, q=None, proj=None):
        return [dict(d) for d in self.docs]

    def find_one(self, q=None, proj=None, **kw):
        for d in self.docs:
            if all(d.get(k) == v for k, v in (q or {}).items()):
                return dict(d)
        return None


def _master_ops_db(entities=(), aliases=()):
    """ops 假库 + 主数据注册表（实体/别名）。"""
    import backend.operations.theme_cycle as ops
    db = _FakeDb()
    db._cols["sector_master"] = _RegistryCol(list(entities))
    db._cols["sector_master_alias"] = _RegistryCol(list(aliases))
    return db


_STORAGE_ENTITIES = [{"_id": "_release", "version": "v9t"},
                     {"_id": "sm-0001", "name": "存储芯片", "type": "industry",
                      "status": "active"}]
_STORAGE_ALIASES = [{"_id": "存储芯片", "sectorId": "sm-0001", "state": "active"},
                    {"_id": "存储", "sectorId": "sm-0001", "state": "active"}]


def test_ops_master_alias_drift_continues_state(monkeypatch):
    """master：分组名漂移（旧名→新名同实体）跨日续态；文档带 sectorId、board 存原值。"""
    import backend.operations.theme_cycle as ops
    from backend.services.theme.sector_master import resolver
    resolver.reset_sector_master_cache()
    db = _master_ops_db(_STORAGE_ENTITIES, _STORAGE_ALIASES)
    col = db[ops.COLLECTION]
    # 旧档无 sectorId：续态键按当前别名表解析（旧名→实体）
    col.docs["2026-11-01:存储:main"] = {
        "_id": "2026-11-01:存储:main", "tradingDate": "2026-11-01",
        "board": "存储", "segment": "main", "state": "mainrise",
        "windowOpenedOn": None, "terminatedOn": None, "cycleRound": 0}
    monkeypatch.setattr(ops, "trading_dates_before",
                        lambda db_, date, n, ds=None: ["2026-11-01"])
    monkeypatch.setattr(ops, "collect_day_inputs", lambda *a, **k: {
        "date": "2026-11-02", "nodes": {"存储芯片": "normal"}, "events": [],
        "pool_boards": set(), "reconcile_gaps": [], "leaders": []})
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: True)
    summary = ops.build_and_save_theme_cycle(db, ["2026-11-02"])
    try:
        doc = col.docs["2026-11-02:存储芯片:main"]
        assert summary["rows"] == 1
        assert doc["board"] == "存储芯片"                  # 来源原值
        assert doc["sectorId"] == "sm-0001"                # 解析到实体随档落库
        # 续态：mainrise 无证据不迁移（漂移名未劈开状态机）
        assert doc["state"] == "mainrise" and doc["prev"] == "mainrise"
        assert doc["migrated"] is False
    finally:
        resolver.reset_sector_master_cache()


def test_ops_master_pre_doc_sector_id_preferred(monkeypatch):
    """master：续跑读前一日档时已落库 sectorId 优先（不重复按名解析）。"""
    import backend.operations.theme_cycle as ops
    from backend.services.theme.sector_master import resolver

    def only_std(name, db_):
        # 续跑档已挂 sectorId → 续态键不再按名解析；当日板块名仍需解析（出 sectorId）
        if name == "存储芯片":
            return {"sectorId": "sm-0001", "name": "存储芯片"}
        raise AssertionError(f"已挂实体 ID 的续跑档不应按名字解析：{name}")

    resolver.reset_sector_master_cache()
    monkeypatch.setattr(resolver, "resolve_sector", only_std)
    db = _master_ops_db(_STORAGE_ENTITIES, _STORAGE_ALIASES)
    col = db[ops.COLLECTION]
    col.docs["2026-11-01:存储:main"] = {
        "_id": "2026-11-01:存储:main", "tradingDate": "2026-11-01",
        "board": "存储", "segment": "main", "state": "wzs", "sectorId": "sm-0001",
        "windowOpenedOn": None, "terminatedOn": None, "cycleRound": 0}
    monkeypatch.setattr(ops, "trading_dates_before",
                        lambda db_, date, n, ds=None: ["2026-11-01"])
    monkeypatch.setattr(ops, "collect_day_inputs", lambda *a, **k: {
        "date": "2026-11-02", "nodes": {"存储芯片": "normal"}, "events": [],
        "pool_boards": set(), "reconcile_gaps": [], "leaders": []})
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: True)
    try:
        ops.build_and_save_theme_cycle(db, ["2026-11-02"])
        doc = col.docs["2026-11-02:存储芯片:main"]
        assert doc["prev"] == "wzs" and doc["migrated"] is False   # 跨名续态
        assert doc["sectorId"] == "sm-0001"
    finally:
        resolver.reset_sector_master_cache()


def test_ops_legacy_board_key_and_doc_unchanged(monkeypatch):
    """legacy：漂移名不续态（名字键劈开），文档不带 sectorId（行为逐字不变）。"""
    import backend.operations.theme_cycle as ops
    db = _master_ops_db(_STORAGE_ENTITIES, _STORAGE_ALIASES)
    col = db[ops.COLLECTION]
    col.docs["2026-11-01:旧名:main"] = {
        "_id": "2026-11-01:旧名:main", "tradingDate": "2026-11-01",
        "board": "旧名", "segment": "main", "state": "mainrise",
        "windowOpenedOn": None, "terminatedOn": None, "cycleRound": 0}
    monkeypatch.setattr(ops, "trading_dates_before",
                        lambda db_, date, n, ds=None: ["2026-11-01"])
    monkeypatch.setattr(ops, "collect_day_inputs", lambda *a, **k: {
        "date": "2026-11-02", "nodes": {"新名": "normal"}, "events": [],
        "pool_boards": set(), "reconcile_gaps": [], "leaders": []})
    # legacy 行为断言显式钉 legacy（.env.local 可把缺省切到 master，不钉随环境红绿不一）
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: False)
    summary = ops.build_and_save_theme_cycle(db, ["2026-11-02"])
    doc = col.docs["2026-11-02:新名:main"]
    assert summary["rows"] == 1
    assert doc["state"] == "weakening"                  # 首见按节点定态（未续态）
    assert doc["transition"]["trigger"] == "init"
    assert "sectorId" not in doc


def test_ops_master_inputs_bind_by_name_state_by_entity(monkeypatch):
    """master：当日原料（节点/龙一行/事件）仍按当日名字取，跨日续态按实体键——
    漂移名下龙一断板照常开窗并迁移（原料键与续态键分离）。"""
    import backend.operations.theme_cycle as ops
    from backend.services.theme.sector_master import resolver
    resolver.reset_sector_master_cache()
    db = _master_ops_db(_STORAGE_ENTITIES, _STORAGE_ALIASES)
    col = db[ops.COLLECTION]
    col.docs["2026-11-01:存储:main"] = {
        "_id": "2026-11-01:存储:main", "tradingDate": "2026-11-01",
        "board": "存储", "segment": "main", "state": "mainrise",
        "windowOpenedOn": None, "terminatedOn": None, "cycleRound": 0}
    monkeypatch.setattr(ops, "trading_dates_before",
                        lambda db_, date, n, ds=None: ["2026-11-01"])
    monkeypatch.setattr(ops, "collect_day_inputs", lambda *a, **k: {
        "date": "2026-11-02", "nodes": {"存储芯片": "normal"}, "events": [],
        "pool_boards": set(), "reconcile_gaps": [],
        "leaders": [{"board": "存储芯片", "segment": "main", "code": "600101",
                     "leaderSealedToday": False, "streak": None,
                     "gain10NewHigh": False, "prevLeaderCode": "600101",
                     "reboundCodes": ["600101"]}]})
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: True)
    try:
        ops.build_and_save_theme_cycle(db, ["2026-11-02"])
        doc = col.docs["2026-11-02:存储芯片:main"]
        assert doc["state"] == "weakening"                 # 昨日 mainrise → 转弱
        assert doc["prev"] == "mainrise"                   # 漂移名未劈开状态机
        assert doc["transition"]["trigger"] == "leader_broken"
        assert doc["windowOpenedOn"] == "2026-11-02"       # 断板开窗
        assert doc["sectorId"] == "sm-0001"
    finally:
        resolver.reset_sector_master_cache()


# ---------- 操作层：master 当日归并（同实体多来源名一组、每键单步） ----------

import backend.operations.theme_cycle as ops   # noqa: E402

_AXIS5 = ["2026-11-01", "2026-11-02", "2026-11-03", "2026-11-04", "2026-11-05"]

# 别名对（与生产同名形态：分组名「国产算力」与标准名「算力」同属一实体）
_COMPUTE_ENTITIES = [{"_id": "_release", "version": "v9t"},
                     {"_id": "sm-0001", "name": "算力", "type": "industry",
                      "status": "active"}]
_COMPUTE_ALIASES = [{"_id": "算力", "sectorId": "sm-0001", "state": "active"},
                    {"_id": "国产算力", "sectorId": "sm-0001", "state": "active"}]


def _patch_axis5(monkeypatch):
    monkeypatch.setattr(ops, "trading_dates_before",
                        lambda db_, date, n, ds=None:
                            [d for d in _AXIS5 if d < date][-n:])


def _patch_master_on(monkeypatch):
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: True)


def test_ops_master_events_evidence_and_wzs(monkeypatch):
    """事件证据按原始名取数：master 下 evidence.events 非空且事件命中迁移 wzs。"""
    from backend.services.theme.sector_master import resolver
    resolver.reset_sector_master_cache()
    db = _master_ops_db(_STORAGE_ENTITIES, _STORAGE_ALIASES)
    col = db[ops.COLLECTION]
    col.docs["2026-11-04:存储芯片:main"] = {
        "_id": "2026-11-04:存储芯片:main", "tradingDate": "2026-11-04",
        "board": "存储芯片", "segment": "main", "state": "weakening",
        "sectorId": "sm-0001", "windowOpenedOn": "2026-11-04",
        "terminatedOn": None, "cycleRound": 0}
    _patch_axis5(monkeypatch)
    monkeypatch.setattr(ops, "collect_day_inputs", lambda *a, **k: {
        "date": "2026-11-05", "nodes": {"存储芯片": "normal"},
        "events": [{"board": "存储芯片", "segment": "main",
                    "type": "leaderRebound"}],
        "pool_boards": set(), "reconcile_gaps": [], "leaders": []})
    _patch_master_on(monkeypatch)
    try:
        summary = ops.build_and_save_theme_cycle(db, ["2026-11-05"])
        doc = col.docs["2026-11-05:存储芯片:main"]
        assert summary["rows"] == 1
        assert doc["state"] == "wzs"
        assert doc["transition"]["trigger"] == "wzs_event"
        assert doc["evidence"]["events"] == ["leaderRebound"]   # 事件证据非空
        assert doc["sectorId"] == "sm-0001"
    finally:
        resolver.reset_sector_master_cache()


def test_ops_master_same_day_alias_single_step(monkeypatch):
    """同日两名字同实体：每键单步，两份文档状态字段一致，rows=2 而 migrated 只计 1。"""
    from backend.services.theme.sector_master import resolver
    resolver.reset_sector_master_cache()
    db = _master_ops_db(_COMPUTE_ENTITIES, _COMPUTE_ALIASES)
    col = db[ops.COLLECTION]
    col.docs["2026-11-04:算力:main"] = {
        "_id": "2026-11-04:算力:main", "tradingDate": "2026-11-04",
        "board": "算力", "segment": "main", "state": "weakening",
        "sectorId": "sm-0001", "windowOpenedOn": None,
        "terminatedOn": None, "cycleRound": 0}
    _patch_axis5(monkeypatch)
    # 事件挂在别名「国产算力」、龙一行挂在标准名「算力」：组内归并后单次步进
    monkeypatch.setattr(ops, "collect_day_inputs", lambda *a, **k: {
        "date": "2026-11-05", "nodes": {"算力": "normal"},
        "events": [{"board": "国产算力", "segment": "main",
                    "type": "leaderRebound"}],
        "pool_boards": set(), "reconcile_gaps": [],
        "leaders": [{"board": "算力", "segment": "main", "code": "600101",
                     "leaderSealedToday": True, "streak": None,
                     "gain10NewHigh": False}]})
    _patch_master_on(monkeypatch)
    try:
        summary = ops.build_and_save_theme_cycle(db, ["2026-11-05"])
        assert summary["rows"] == 2
        assert summary["migrated"] == 1        # 每键单步：迁移计数不随别名放大
        d_std = col.docs["2026-11-05:算力:main"]
        d_alias = col.docs["2026-11-05:国产算力:main"]
        for k in ("state", "prev", "migrated", "transition", "windowOpenedOn",
                  "terminatedOn", "cycleRound"):
            assert d_std[k] == d_alias[k]
        assert d_std["state"] == "wzs" and d_std["prev"] == "weakening"
        assert d_std["evidence"]["events"] == ["leaderRebound"]
        assert d_std["sourceNames"] == ["国产算力", "算力"]
        assert d_alias["sourceNames"] == ["国产算力", "算力"]
        assert d_std["sectorId"] == "sm-0001" == d_alias["sectorId"]
    finally:
        resolver.reset_sector_master_cache()


def test_ops_master_node_conflict_undecidable(monkeypatch):
    """legacy 节点档双名 + 窗满：节点值冲突（ice/brewing）→ node=None 不可判，
    不择一不猜 → 不得终结；逐名节点值随 evidence.sourceNodes 披露。"""
    from backend.services.theme.sector_master import resolver
    resolver.reset_sector_master_cache()
    db = _master_ops_db(_COMPUTE_ENTITIES, _COMPUTE_ALIASES)
    col = db[ops.COLLECTION]
    col.docs["2026-11-04:算力:main"] = {
        "_id": "2026-11-04:算力:main", "tradingDate": "2026-11-04",
        "board": "算力", "segment": "main", "state": "weakening",
        "sectorId": "sm-0001", "windowOpenedOn": "2026-11-01",
        "terminatedOn": None, "cycleRound": 0}
    _patch_axis5(monkeypatch)
    # 节点档两行=两个来源名各一值（重放切换前日子的真实形态）；无龙一行
    monkeypatch.setattr(ops, "collect_day_inputs", lambda *a, **k: {
        "date": "2026-11-05", "nodes": {"国产算力": "ice", "算力": "brewing"},
        "events": [], "pool_boards": set(), "reconcile_gaps": [], "leaders": []})
    _patch_master_on(monkeypatch)
    try:
        summary = ops.build_and_save_theme_cycle(db, ["2026-11-05"])
        assert summary["rows"] == 2 and summary["migrated"] == 0
        for did in ("2026-11-05:算力:main", "2026-11-05:国产算力:main"):
            doc = col.docs[did]
            assert doc["state"] == "weakening"     # 冲突不择一 → 不终结不迁主升
            assert doc["evidence"]["node"] is None
            assert doc["terminatedOn"] is None
            assert doc["evidence"]["sourceNodes"] == {"国产算力": "ice",
                                                      "算力": "brewing"}
            assert doc["sourceNames"] == ["国产算力", "算力"]
    finally:
        resolver.reset_sector_master_cache()


def test_ops_master_alias_node_standard_leader_one_step(monkeypatch):
    """别名只有节点行、龙一行挂在标准名下：断板信号驱动那一次步进并开窗，
    两份文档同带 windowOpenedOn；单名有节点 → 取该值且不出 sourceNodes。"""
    from backend.services.theme.sector_master import resolver
    resolver.reset_sector_master_cache()
    db = _master_ops_db(_STORAGE_ENTITIES, _STORAGE_ALIASES)
    col = db[ops.COLLECTION]
    col.docs["2026-11-04:存储芯片:main"] = {
        "_id": "2026-11-04:存储芯片:main", "tradingDate": "2026-11-04",
        "board": "存储芯片", "segment": "main", "state": "mainrise",
        "sectorId": "sm-0001", "windowOpenedOn": None,
        "terminatedOn": None, "cycleRound": 0}
    _patch_axis5(monkeypatch)
    monkeypatch.setattr(ops, "collect_day_inputs", lambda *a, **k: {
        "date": "2026-11-05", "nodes": {"存储": "brewing"},
        "events": [], "pool_boards": set(), "reconcile_gaps": [],
        "leaders": [{"board": "存储芯片", "segment": "main", "code": "600101",
                     "leaderSealedToday": False, "streak": None,
                     "gain10NewHigh": False, "prevLeaderCode": "600101",
                     "reboundCodes": ["600101"]}]})
    _patch_master_on(monkeypatch)
    try:
        summary = ops.build_and_save_theme_cycle(db, ["2026-11-05"])
        assert summary["rows"] == 2 and summary["migrated"] == 1
        for did in ("2026-11-05:存储芯片:main", "2026-11-05:存储:main"):
            doc = col.docs[did]
            assert doc["state"] == "weakening" and doc["prev"] == "mainrise"
            assert doc["transition"]["trigger"] == "leader_broken"
            assert doc["windowOpenedOn"] == "2026-11-05"
            assert doc["evidence"]["node"] == "brewing"
            assert "sourceNodes" not in doc["evidence"]   # 单名有节点不披露
        assert col.docs["2026-11-05:存储芯片:main"]["sourceNames"] == \
            ["存储", "存储芯片"]
    finally:
        resolver.reset_sector_master_cache()


def test_ops_master_pre_doc_retired_sector_id_reresolve(monkeypatch):
    """续跑档 sectorId 指向注册表没有的实体 → 按名重解析取在役实体续态，
    不沿用退役 ID 劈开状态机。"""
    from backend.services.theme.sector_master import resolver
    resolver.reset_sector_master_cache()
    db = _master_ops_db(_STORAGE_ENTITIES, _STORAGE_ALIASES)
    col = db[ops.COLLECTION]
    col.docs["2026-11-04:存储:main"] = {
        "_id": "2026-11-04:存储:main", "tradingDate": "2026-11-04",
        "board": "存储", "segment": "main", "state": "mainrise",
        "sectorId": "sm-9999",              # 注册表无此实体（退役/未知）
        "windowOpenedOn": None, "terminatedOn": None, "cycleRound": 0}
    _patch_axis5(monkeypatch)
    monkeypatch.setattr(ops, "collect_day_inputs", lambda *a, **k: {
        "date": "2026-11-05", "nodes": {"存储芯片": "normal"},
        "events": [], "pool_boards": set(), "reconcile_gaps": [], "leaders": []})
    _patch_master_on(monkeypatch)
    try:
        ops.build_and_save_theme_cycle(db, ["2026-11-05"])
        doc = col.docs["2026-11-05:存储芯片:main"]
        assert doc["prev"] == "mainrise" and doc["migrated"] is False
        assert doc["sectorId"] == "sm-0001"
    finally:
        resolver.reset_sector_master_cache()


def test_ops_master_doc_then_legacy_resume(monkeypatch):
    """跨模式回退：master 档（带 sectorId）之后切回 legacy → 按原始名键续态，
    文档不带 sectorId。"""
    from backend.services.theme.sector_master import resolver
    resolver.reset_sector_master_cache()
    db = _master_ops_db(_STORAGE_ENTITIES, _STORAGE_ALIASES)
    col = db[ops.COLLECTION]
    col.docs["2026-11-04:存储芯片:main"] = {
        "_id": "2026-11-04:存储芯片:main", "tradingDate": "2026-11-04",
        "board": "存储芯片", "segment": "main", "state": "mainrise",
        "sectorId": "sm-0001", "windowOpenedOn": None,
        "terminatedOn": None, "cycleRound": 0}
    monkeypatch.setattr(ops, "trading_dates_before",
                        lambda db_, date, n, ds=None: ["2026-11-04"])
    monkeypatch.setattr(ops, "collect_day_inputs", lambda *a, **k: {
        "date": "2026-11-05", "nodes": {"存储芯片": "normal"},
        "events": [], "pool_boards": set(), "reconcile_gaps": [], "leaders": []})
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: False)
    try:
        ops.build_and_save_theme_cycle(db, ["2026-11-05"])
        doc = col.docs["2026-11-05:存储芯片:main"]
        assert doc["prev"] == "mainrise" and doc["migrated"] is False
        assert "sectorId" not in doc
    finally:
        resolver.reset_sector_master_cache()


def test_ops_master_reconcile_by_entity_for_legacy_label_rows(monkeypatch):
    """master 重放切换前日子——台账行=legacy 形态（board=分组名「核聚变」、
    无 sectorId），重算行 board=标准名「可控核聚变」→ 按实体键对账命中，
    龙一代码不一致照常产出 gap；legacy 名字等值键对不上、照旧跳过。"""
    from backend.services.theme.sector_master import resolver
    resolver.reset_sector_master_cache()
    ents = [{"_id": "_release", "version": "v9t"},
            {"_id": "sm-0001", "name": "可控核聚变", "type": "industry",
             "status": "active"}]
    aliases = [{"_id": "可控核聚变", "sectorId": "sm-0001", "state": "active"},
               {"_id": "核聚变", "sectorId": "sm-0001", "state": "active"}]
    db = _master_ops_db(ents, aliases)
    db["hotlist_jev_theme_leader_labels"].docs["2026-11-05:核聚变"] = {
        "_id": "2026-11-05:核聚变", "tradingDate": "2026-11-05",
        "board": "核聚变", "status": "ok", "code": "600102",
        "segmentRows": [{"code": "600102", "segment": "main"}]}
    rows = [{"board": "可控核聚变", "segment": "main", "code": "600101"}]
    _patch_master_on(monkeypatch)
    try:
        gaps = ops._reconcile_with_labels(db, "2026-11-05", rows)
        assert gaps == ["2026-11-05 可控核聚变(main): 重算龙一 600101 "
                        "vs 台账 600102（漂移披露，不覆盖）"]
    finally:
        resolver.reset_sector_master_cache()
    # legacy：名字等值对不上（核聚变 ≠ 可控核聚变）→ 按旧口径跳过
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: False)
    assert ops._reconcile_with_labels(db, "2026-11-05", rows) == []


def test_ops_master_registry_read_failure_disclosed_not_blocked(monkeypatch):
    """注册表读失败：不阻断落档——续态键退名字等值、文档 sectorId=None 并随档带
    masterRegistryError；legacy 模式不读注册表、文档不带该键。"""
    import backend.services.theme.sector_master.resolver as resolver
    resolver.reset_sector_master_cache()
    db = _master_ops_db(_STORAGE_ENTITIES, _STORAGE_ALIASES)
    col = db[ops.COLLECTION]
    _patch_axis5(monkeypatch)
    monkeypatch.setattr(ops, "collect_day_inputs", lambda *a, **k: {
        "date": "2026-11-05", "nodes": {"存储芯片": "normal"}, "events": [],
        "pool_boards": set(), "reconcile_gaps": [], "leaders": []})
    monkeypatch.setattr(resolver, "registry",
                        lambda db_: {"version": None, "entities": {}, "aliases": {},
                                     "loadedAt": None, "reason": "read_failed: RuntimeError"})
    _patch_master_on(monkeypatch)
    try:
        summary = ops.build_and_save_theme_cycle(db, ["2026-11-05"])
        doc = col.docs["2026-11-05:存储芯片:main"]
        assert summary["rows"] == 1 and doc["state"] == "weakening"   # 首见按节点定态，照常落档
        assert doc["sectorId"] is None
        assert doc["masterRegistryError"] == "read_failed: RuntimeError"
    finally:
        resolver.reset_sector_master_cache()
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: False)
    ops.build_and_save_theme_cycle(db, ["2026-11-05"])
    assert "masterRegistryError" not in col.docs["2026-11-05:存储芯片:main"]
