# -*- coding: utf-8 -*-
"""板块主数据证据重算单元测试（纯函数与只读性，全 fake 零真库零网络）。"""
from __future__ import annotations

import backend.operations.sector_master_reevidence as re_ev
from backend.operations.sector_master_reevidence import (
    BUYABLE_AXES,
    GATE_MIN_DELTA_PP,
    GATE_MIN_N_AXIS,
    aggregate_auction,
    aggregate_board_day_outcome,
    aggregate_follow,
    aggregate_sealed,
    axis_gate,
    board_day_state,
    buyable_axis_groups,
    buyable_axis_value,
    buyable_cross_cells,
    buyable_scale_candidates,
    buyable_scale_gate,
    buyable_select_candidate,
    classify_follow_flip,
    diff_auction_reads,
    e1_gate,
    lianban_of_state,
    m5_level,
    outcome_group,
    scale_gate,
    wilson_interval,
)


def _reads(**kw):
    base = {"board": "机器人", "node": None, "cont": "unknown", "n0a": None,
            "n0aRaw": None, "promA": None, "firstA": None, "memberN": 0,
            "knownN": 0}
    base.update(kw)
    return base


def test_diff_auction_reads_marks_judgement_keys():
    legacy = _reads(node="auction_ice", cont="zero", n0a=0, promA=0, memberN=10,
                    knownN=10, n0aRaw=0, firstA=0)
    master = _reads(node="unknown", cont="unknown", n0a=None, promA=0, memberN=12,
                    knownN=12, n0aRaw=None, firstA=None)
    out = diff_auction_reads(legacy, master)
    assert out["changed"] is True
    assert out["fields"]["promA"]["same"] is True          # 披露键不进 changed
    assert out["fields"]["memberN"]["same"] is False       # 规模键不进 changed
    assert out["fields"]["node"] == {"legacy": "auction_ice", "master": "unknown",
                                     "same": False}


def test_diff_auction_reads_identical_is_unchanged():
    a = _reads(node="normal", cont="full", n0a=3, promA=1, memberN=8, knownN=8)
    assert diff_auction_reads(a, dict(a))["changed"] is False


def test_classify_follow_flip_bands():
    assert classify_follow_flip(0, 0) == "same"
    assert classify_follow_flip(0, 2) == "zero->ge1"
    assert classify_follow_flip(3, 1) == "same"
    assert classify_follow_flip(None, 0) == "none->zero"
    assert classify_follow_flip(1, None) == "ge1->none"
    assert classify_follow_flip(0, None) == "zero->none"


def test_aggregate_auction_counts_flips_and_splits_artifacts():
    r1 = diff_auction_reads(_reads(node="auction_ice", cont="zero", n0a=0),
                            _reads(node="normal", cont="partial", n0a=2, promA=1))
    r2 = diff_auction_reads(_reads(node="normal", cont="full", n0a=3),
                            _reads(node="normal", cont="full", n0a=3, memberN=9))
    r3 = diff_auction_reads(_reads(node="normal", cont="full", n0a=3),
                            _reads(node="unknown", cont="unknown", n0a=None))
    r4 = diff_auction_reads(_reads(node="unknown", cont="unknown", n0a=None),
                            _reads(node=None, cont="unknown", n0a=None))
    agg = aggregate_auction([r1, r2, r3, r4])
    assert agg["boards"] == 4 and agg["nodeChanged"] == 3
    assert agg["nodeRealChanged"] == 2        # unknown 也是进 prev_node 链的档位值
    assert agg["nodeRealFlips"] == {"auction_ice->normal": 1, "normal->unknown": 1}
    assert agg["nodeArtifactChanged"] == 1    # unknown->None 可考性差
    assert agg["contChanged"] == 2 and agg["n0aChanged"] == 2   # r1 与 r3
    assert agg["promAChanged"] == 1 and agg["memberNChanged"] == 1   # 仅 r2


def test_aggregate_follow_and_sealed():
    rows = [{"legacyN": 0, "masterN": 2}, {"legacyN": 1, "masterN": 1},
            {"legacyN": 2, "masterN": None}, {"legacyN": 0, "masterN": 0}]
    agg = aggregate_follow(rows)
    assert agg["leaders"] == 4 and agg["bandSame"] == 2
    assert agg["bandFlips"] == {"zero->ge1": 1, "ge1->none": 1}
    assert agg["valueChanged"] == 0
    srows = [{"legacyCount": 2, "masterCount": 3, "legacyPrevCount": 1,
              "masterPrevCount": 1}]
    sagg = aggregate_sealed(srows)
    assert sagg["countChanged"] == 1 and sagg["prevCountChanged"] == 0
    assert sagg["countDeltaHist"] == {1: 1}


def test_aggregate_sealed_counts_prev_count_changes():
    """昨封家数差异按显式键名（legacyPrevCount/masterPrevCount）计数：
    有差异时 prevCountChanged >0，不因键名错位恒 0。"""
    rows = [
        {"legacyCount": 2, "masterCount": 2, "legacyPrevCount": 1,
         "masterPrevCount": 3},
        {"legacyCount": 1, "masterCount": 1, "legacyPrevCount": 0,
         "masterPrevCount": None},
        {"legacyCount": 3, "masterCount": 5, "legacyPrevCount": 2,
         "masterPrevCount": 2},
    ]
    agg = aggregate_sealed(rows)
    assert agg["boards"] == 3
    assert agg["countChanged"] == 1
    assert agg["prevCountChanged"] == 2
    assert agg["countDeltaHist"] == {0: 2, 2: 1}


# ── 龙头档封板率/炸板率分桶 ──────────────────────────────────────────────────

def _bucket_row(**kw):
    base = {"n1": 4, "n0aRaw": 0, "memberN": 10, "knownN": 10,
            "leaderSealed": False}
    base.update(kw)
    return base


def test_leader_bucket_priority_and_fail_visible():
    """龙头-日分桶优先级（龙一续板＞零承接＞部分承接＞龙一未涨停）与
    不可考桶显式命名（原料缺不静默省略）。"""
    assert re_ev._leader_bucket(_bucket_row()) == "昨日有封板·今日板块竞价 0 涨停"
    assert re_ev._leader_bucket(_bucket_row(n0aRaw=2)) == "部分承接"
    assert re_ev._leader_bucket(_bucket_row(n0aRaw=4)) == "龙一未涨停"
    assert re_ev._leader_bucket(_bucket_row(leaderSealed=True)) == "昨日板块龙一今日竞价涨停"
    assert re_ev._leader_bucket(_bucket_row(n0aRaw=4, leaderSealed=None)) == \
        "龙一竞价状态不可考·承接足"
    assert re_ev._leader_bucket(_bucket_row(knownN=8)) == "成员行情覆盖不足"
    assert re_ev._leader_bucket(_bucket_row(memberN=0)) == "成员行情覆盖不足"
    assert re_ev._leader_bucket(_bucket_row(n1=None)) == "昨日封板家数不可考"
    assert re_ev._leader_bucket(_bucket_row(n1=0)) == "昨日无封板"
    assert re_ev._leader_bucket(None) == "无节点行"


def test_aggregate_leader_buckets_dual_caliber():
    """逐桶 master/legacy 双口径结局读数：master 列按 master 读数归桶，
    legacy 列按 legacy 读数归桶，封板率/炸板率分母各自独立。"""
    rows = [
        {"masterBucket": "部分承接", "legacyBucket": "昨日有封板·今日板块竞价 0 涨停",
         "outcome": True, "broke": False},
        {"masterBucket": "部分承接", "legacyBucket": "昨日有封板·今日板块竞价 0 涨停",
         "outcome": False, "broke": True},
        {"masterBucket": "成员行情覆盖不足", "legacyBucket": "部分承接",
         "outcome": None, "broke": None},
    ]
    agg = re_ev._aggregate_leader_buckets(rows)
    m = agg["部分承接"]["master"]
    assert m["n"] == 2 and m["sealedN"] == 1 and m["sealedRate"] == 0.5
    assert m["brokeKnownN"] == 2 and m["brokeN"] == 1 and m["brokeRate"] == 0.5
    z = agg["昨日有封板·今日板块竞价 0 涨停"]["legacy"]
    assert z["n"] == 2 and z["sealedRate"] == 0.5
    cov = agg["成员行情覆盖不足"]["master"]
    assert cov["n"] == 1 and cov["sealedRate"] == 0.0 and cov["brokeRate"] is None
    assert agg["龙一未涨停"]["master"]["n"] == 0


# ── 竞价链「只换成员源」性质 ─────────────────────────────────────────────────

def test_evidence_auction_swaps_member_source_only(monkeypatch):
    """_evidence_auction 核心性质：legacy/master 两侧传给 auction_board_readings
    的其余原料（prev_rows/matched_rows/snap_rows/b_idx/count_hist 等）共享同一
    对象，只有 members_by_board/base_by_board 不同——差异只能来自成员口径。"""
    import backend.operations.auction_sector_nodes as asn

    canon = lambda s: s  # noqa: E731
    inputs = {"date": "2026-12-18",
              "prev_rows": {"机器人": {"count": 2}},
              "matched_rows": {"600002": {"pct": 9.9}},
              "snap_rows": {},
              "b_idx": {"600002": "机器人"},
              "canon": canon,
              "boards": {"机器人"},
              "base_codes": {"600002"},
              "base_by_board": {"机器人": {"600002"}},
              "members_by_board": {"机器人": ["600002"]},
              "count_hist": {},
              "meta": {"prevDate": "2026-12-17"}}
    calls: list[dict] = []

    def fake_readings(inp, b, **kw):
        calls.append(inp)
        return {"board": b, "node": None, "cont": "unknown", "n0a": None,
                "n0aRaw": None, "promA": None, "firstA": None,
                "memberN": len(inp["members_by_board"].get(b) or []),
                "knownN": 0}

    monkeypatch.setattr(asn, "load_auction_board_inputs", lambda db, date: inputs)
    monkeypatch.setattr(asn, "auction_board_readings", fake_readings)
    out = re_ev._evidence_auction(object(), "2026-12-18", {"机器人": ["600001"]})
    assert len(calls) == 2
    legacy_inp, master_inp = calls
    assert legacy_inp is inputs
    for key in ("prev_rows", "matched_rows", "snap_rows", "b_idx", "canon",
                "boards", "base_codes", "count_hist", "meta", "date"):
        assert master_inp[key] is inputs[key], key
    assert master_inp["members_by_board"] is not inputs["members_by_board"]
    assert master_inp["base_by_board"] is not inputs["base_by_board"]
    assert master_inp["members_by_board"]["机器人"] == ["600001"]
    assert master_inp["base_by_board"]["机器人"] == set()
    assert out["aggregate"]["boards"] == 1
    assert out["rows"][0]["fields"]["memberN"]["legacy"] == 1
    assert out["rows"][0]["fields"]["memberN"]["master"] == 1


# ── master 模式拦停 ──────────────────────────────────────────────────────────

def test_reevidence_blocked_in_master_mode(monkeypatch):
    """master 模式下对照两侧装配同源、结果无效：入口拦停返回结构化错误，
    不做任何链对照（假 db 为裸对象，任何读库访问即抛错）。"""
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: True)
    out = re_ev.reevidence(object(), ["2026-12-18"])
    assert out["ok"] is False
    assert "legacy 模式" in out["reason"]
    assert out["auction"] == [] and out["follow"] == []


def test_reevidence_cli_blocked_writes_nothing(monkeypatch, tmp_path, capsys):
    """CLI 在拦停时非零退出：不落 json 产物、不覆盖已出的对照报告。"""
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: True)
    monkeypatch.setattr(
        "backend.data.repositories.repository_factory.get_runtime_mongodb_database",
        lambda: object())
    monkeypatch.setattr(re_ev, "_BACKUP_DIR", tmp_path / "backups")
    monkeypatch.setattr(re_ev, "_DOCS_DIR", tmp_path / "docs")
    (tmp_path / "docs").mkdir()
    existing = tmp_path / "docs" / f"sector-master-reevidence-{re_ev._date.today().isoformat()}.md"
    existing.write_text("既有报告", encoding="utf-8")
    assert re_ev.main(["--dates", "2026-12-18"]) == 1
    assert "legacy 模式" in capsys.readouterr().out
    assert existing.read_text(encoding="utf-8") == "既有报告"
    assert not (tmp_path / "backups").exists()


# ── 全流程只读性 ─────────────────────────────────────────────────────────────

class _WriteRecordingCol:
    def __init__(self, writes):
        self._writes = writes

    def find(self, q=None, proj=None):
        return []

    def find_one(self, q=None, proj=None, **kw):
        return None

    def replace_one(self, *a, **k):
        self._writes.append("replace_one")

    def insert_one(self, *a, **k):
        self._writes.append("insert_one")

    def insert_many(self, *a, **k):
        self._writes.append("insert_many")

    def update_one(self, *a, **k):
        self._writes.append("update_one")

    def update_many(self, *a, **k):
        self._writes.append("update_many")

    def delete_one(self, *a, **k):
        self._writes.append("delete_one")

    def delete_many(self, *a, **k):
        self._writes.append("delete_many")


class _WriteRecordingDB:
    def __init__(self):
        self.writes: list[str] = []
        self._cols: dict = {}

    def __getitem__(self, name):
        if name not in self._cols:
            self._cols[name] = _WriteRecordingCol(self.writes)
        return self._cols[name]


def test_reevidence_full_flow_is_readonly(monkeypatch):
    """证据重算全流程零写库：记录型 fake DB 下断言无任何 insert/replace/update/
    delete 调用，且所有 snapshot_for 调用显式 allow_lazy=False（当日档缺席不触发
    懒构建）。重算入口须在 legacy 模式下运行（master 模式下两侧同源被拦停），
    显式钉 legacy 防红绿随部署环境漂移。"""
    monkeypatch.setattr("backend.services.theme.sector_master.mode.master_mode",
                        lambda settings=None: False)
    import backend.operations.auction_sector_nodes as asn
    import backend.operations.auction_trial_derive as atd
    import backend.operations.diagnose_auction_anchor_reestimate as dg
    import backend.operations.sector_industry_map as sim
    from backend.services.jev import jiuyan_board
    from backend.services.theme.sector_master import resolver, sources

    snap_calls: list[dict] = []

    def fake_snapshot_for(date, db, **kw):
        snap_calls.append(kw)
        return {"sectors": {}}

    def fake_inputs(db, date):
        return {"date": date, "prev_rows": {}, "matched_rows": {}, "snap_rows": {},
                "b_idx": {}, "canon": lambda s: s, "boards": {"甲"},
                "base_codes": set(), "base_by_board": {},
                "members_by_board": {"甲": ["600001"]}, "count_hist": {},
                "meta": {}}

    monkeypatch.setattr(resolver, "snapshot_for", fake_snapshot_for)
    monkeypatch.setattr(resolver, "registry", lambda db: {"entities": {}})
    monkeypatch.setattr(sources, "load_daban_groups", lambda db, days=60, up_to=None: [])
    monkeypatch.setattr(sources, "load_tree", lambda db: {"nodes": {}, "errors": {}})
    monkeypatch.setattr(sources, "load_kpl_themes",
                        lambda db: {"themes": {}, "byName": {}, "errors": {}})
    monkeypatch.setattr(sim, "mapping_of", lambda db, board: None)
    monkeypatch.setattr(jiuyan_board, "board_index", lambda db: ({}, {}))
    monkeypatch.setattr(atd, "load_trial_rows", lambda db, date: ({}, {}))
    monkeypatch.setattr(dg, "load_label_docs", lambda db, qs: [])
    monkeypatch.setattr(asn, "load_auction_board_inputs", fake_inputs)

    db = _WriteRecordingDB()
    out = re_ev.reevidence(db, ["2026-12-18"])
    assert out["ok"] is True
    assert db.writes == []
    # 逐日链与板块日结局链各取一次成员快照，全部显式 allow_lazy=False
    assert snap_calls == [{"allow_lazy": False}, {"allow_lazy": False}]
    # 链级原料缺按原因结构化披露（fail-visible），不静默省略
    assert out["leader"]["reason"] == "无已结算龙头档（outcomeSealedToday 全缺）"
    cand = out["candidates"]["boards"]["大消费"]
    assert cand["coarse"]["reason"] == "粗桶无该名归属"
    assert cand["mappingUnion"]["reason"] == "映射表无该名行"
    assert cand["kplTheme"]["reason"] == "无同名 KPL 题材或成分空"
    assert out["auction"][0]["aggregate"]["boards"] == 1
    assert out["follow"][0]["reason"] == "trial_rows_missing"


# ── ⑥ 板块日结局表：状态分流与聚合 ──────────────────────────────────────────

def test_board_day_state_branches():
    """承接结局态分流：unknown 不可考、zero 零承接、partial/full 按 promA 分三态，
    none_prev 与未知 cont 不计入（None），不伪 0。"""
    assert board_day_state("unknown", 0) == "不可考"
    assert board_day_state("zero", None) == "零承接"
    assert board_day_state("zero", 2) == "零承接"
    assert board_day_state("partial", None) == "有承接·晋级不可考"
    assert board_day_state("full", None) == "有承接·晋级不可考"
    assert board_day_state("partial", 1) == "有承接·有晋级"
    assert board_day_state("full", 3) == "有承接·有晋级"
    assert board_day_state("partial", 0) == "有承接·无晋级"
    assert board_day_state("full", 0) == "有承接·无晋级"
    assert board_day_state("none_prev", 0) is None
    assert board_day_state(None, 0) is None
    assert board_day_state("other", 1) is None


def test_outcome_group_four_groups():
    """收盘节点四组：强势=弱转强/冒头/主升/发酵，弱势=转弱/退潮/冰点，
    normal 平淡，None/unknown/未知档无档。"""
    for node in ("mainline", "fermenting", "wzs", "brewing"):
        assert outcome_group(node) == "强势"
    for node in ("weakening", "collapse", "ice"):
        assert outcome_group(node) == "弱势"
    assert outcome_group("normal") == "平淡"
    assert outcome_group(None) == "无档"
    assert outcome_group("unknown") == "无档"
    assert outcome_group("nope") == "无档"


def test_aggregate_board_day_outcome_rates_and_daily():
    """聚合口径：落弱势/强势率分母=该状态全部行（平淡/无档计入分母）；逐日同向
    只在当日零承接与有承接都非空的日子计；state None 行不计入（excludedN 披露）。"""
    rows = [
        {"date": "d1", "stateMaster": "零承接", "stateLegacy": "不可考",
         "outcome": "弱势", "snapshotProxy": False},
        {"date": "d1", "stateMaster": "有承接·有晋级", "stateLegacy": "零承接",
         "outcome": "强势", "snapshotProxy": False},
        {"date": "d1", "stateMaster": "有承接·无晋级", "stateLegacy": "有承接·无晋级",
         "outcome": "平淡", "snapshotProxy": False},
        {"date": "d2", "stateMaster": "零承接", "stateLegacy": "零承接",
         "outcome": "弱势", "snapshotProxy": True},
        {"date": "d2", "stateMaster": "有承接·晋级不可考", "stateLegacy": "零承接",
         "outcome": "无档", "snapshotProxy": True},
        {"date": "d3", "stateMaster": "零承接", "stateLegacy": "零承接",
         "outcome": "强势", "snapshotProxy": False},
        {"date": "d3", "stateMaster": None, "stateLegacy": None,
         "outcome": "弱势", "snapshotProxy": False},
    ]
    agg = aggregate_board_day_outcome(rows)
    assert agg["boardDays"] == 7
    m = agg["master"]
    zero = m["states"]["零承接"]
    assert zero["n"] == 3 and zero["weakN"] == 2 and zero["strongN"] == 1
    assert zero["weakRate"] == round(2 / 3, 4) and zero["strongRate"] == round(1 / 3, 4)
    assert m["states"]["有承接·有晋级"]["n"] == 1
    assert m["states"]["有承接·无晋级"]["n"] == 1
    assert m["states"]["有承接·晋级不可考"]["n"] == 1
    assert m["anySeal"]["n"] == 3 and m["anySeal"]["weakRate"] == 0.0
    assert m["zeroBoardDays"] == 3 and m["excludedN"] == 1
    # 逐日：d1 零承接弱势 1.0 > 有承接 0.0 同向；d2 同向（无档计入分母不抬率）；
    # d3 有承接空不计
    assert m["daily"]["sameDays"] == 2 and m["daily"]["oppositeDays"] == 0
    assert m["daily"]["evaluableDays"] == 2
    # legacy 列独立分母
    l = agg["legacy"]
    assert l["states"]["零承接"]["n"] == 4 and l["states"]["零承接"]["weakN"] == 1
    assert l["zeroBoardDays"] == 4 and l["excludedN"] == 1
    # d1 legacy 两态率相等（0.0 vs 0.0）→ 可评但不同向不同反
    assert l["daily"]["evaluableDays"] == 1
    assert l["daily"]["sameDays"] == 0 and l["daily"]["oppositeDays"] == 0


def test_aggregate_board_day_outcome_post_match_filter():
    """post_match_only=True 只聚合 snapshotProxy 为 False 的行，True/缺键不入选。"""
    rows = [
        {"date": "d1", "stateMaster": "零承接", "stateLegacy": "零承接",
         "outcome": "弱势", "snapshotProxy": False},
        {"date": "d2", "stateMaster": "零承接", "stateLegacy": "零承接",
         "outcome": "强势", "snapshotProxy": True},
        {"date": "d3", "stateMaster": "零承接", "stateLegacy": "零承接",
         "outcome": "弱势", "snapshotProxy": None},
    ]
    agg = aggregate_board_day_outcome(rows, post_match_only=True)
    assert agg["boardDays"] == 1
    assert agg["master"]["zeroBoardDays"] == 1
    full = aggregate_board_day_outcome(rows)
    assert full["boardDays"] == 3 and full["master"]["zeroBoardDays"] == 3


def test_e1_gate_reads_master_aggregate():
    """E1 门读聚合指定口径列：率差与同向照算，零承接板块日不足门槛不过门。"""
    agg = aggregate_board_day_outcome([
        {"date": "d1", "stateMaster": "零承接", "stateLegacy": "零承接",
         "outcome": "弱势", "snapshotProxy": False},
        {"date": "d1", "stateMaster": "有承接·有晋级", "stateLegacy": "有承接·有晋级",
         "outcome": "强势", "snapshotProxy": False},
        {"date": "d2", "stateMaster": "零承接", "stateLegacy": "零承接",
         "outcome": "弱势", "snapshotProxy": False},
        {"date": "d2", "stateMaster": "有承接·无晋级", "stateLegacy": "有承接·无晋级",
         "outcome": "强势", "snapshotProxy": False},
    ])
    g = e1_gate(agg, "master")
    assert g["gapPp"] == 100.0
    assert g["sameDays"] == 2 and g["evaluableDays"] == 2
    assert g["zeroBoardDays"] == 2
    assert g["passed"] is False          # 零承接板块日 2 < 门槛 20
    gl = e1_gate(agg, "legacy")
    assert gl["zeroN"] == 2 and gl["anyN"] == 2


# ── ④ M5（M4 + 龙一续板上调） ───────────────────────────────────────────────

def test_m5_level_leader_upgrade():
    """续板上调（L4→L5）、被跟风降档不上调、龙一不可考/未涨停不触发、非 4 档
    不动、m4 None/布尔不触发。"""
    assert m5_level(4, False, True) == {"level": 5, "leader_upgrade": True}
    # 已是 L5 或低位档：不动
    assert m5_level(5, False, True) == {"level": 5, "leader_upgrade": False}
    assert m5_level(3, False, True) == {"level": 3, "leader_upgrade": False}
    # 被跟风降档不上调
    assert m5_level(4, True, True) == {"level": 4, "leader_upgrade": False}
    # 龙一不可考 / 未涨停不触发
    assert m5_level(4, False, None) == {"level": 4, "leader_upgrade": False}
    assert m5_level(4, False, False) == {"level": 4, "leader_upgrade": False}
    # m4 None / 布尔
    assert m5_level(None, False, True) == {"level": None, "leader_upgrade": False}
    assert m5_level(True, False, True) == {"level": None, "leader_upgrade": False}


def test_snapshot_is_proxy_three_states():
    """快照早于撮合门=真、不早于=假；ts 缺席或非数值=None（无快照不等于撮合后
    口径，不入仅撮合后口径聚合）。"""
    assert re_ev.snapshot_is_proxy(99, 100) is True
    assert re_ev.snapshot_is_proxy(100, 100) is False
    assert re_ev.snapshot_is_proxy(101, 100) is False
    assert re_ev.snapshot_is_proxy(None, 100) is None
    assert re_ev.snapshot_is_proxy("99", 100) is None
    assert re_ev.snapshot_is_proxy(True, 100) is None


def _gate_rows(date: str, n_true: int, n_false: int, n_none: int = 0) -> list[dict]:
    rows = [{"date": date, "outcome": True} for _ in range(n_true)]
    rows += [{"date": date, "outcome": False} for _ in range(n_false)]
    rows += [{"date": date, "outcome": None} for _ in range(n_none)]
    return rows


def test_axis_gate_pass():
    """轴门通过：方向×差值达门槛、逐日全同向、两组可评样本足。"""
    test = _gate_rows("d1", 3, 1) + _gate_rows("d2", 3, 1) + _gate_rows("d3", 3, 1)
    ctrl = _gate_rows("d1", 1, 3) + _gate_rows("d2", 1, 3) + _gate_rows("d3", 1, 3)
    g = axis_gate(test, ctrl, 1, GATE_MIN_DELTA_PP, GATE_MIN_N_AXIS)
    assert g["passed"] is True
    assert g["gapPp"] == 50.0
    assert (g["sameDays"], g["oppositeDays"], g["evaluableDays"]) == (3, 0, 3)
    assert g["testKnownN"] == 12 and g["ctrlKnownN"] == 12
    # 方向反转：direction=-1 时零承接（更低）为 test 应通过
    g2 = axis_gate(ctrl, test, -1, GATE_MIN_DELTA_PP, GATE_MIN_N_AXIS)
    assert g2["passed"] is True and g2["gapPp"] == -50.0


def test_axis_gate_failures():
    """轴门失败分支：差值不足 / 样本不足 / 同向不足 / 无可评日；None 不伪 0。"""
    # 差值不足（10pp < 15pp）
    test = _gate_rows("d1", 2, 2) + _gate_rows("d2", 2, 2) + _gate_rows("d3", 2, 2)
    ctrl = _gate_rows("d1", 2, 3) + _gate_rows("d2", 2, 3) + _gate_rows("d3", 2, 3)
    g = axis_gate(test, ctrl, 1, GATE_MIN_DELTA_PP, GATE_MIN_N_AXIS)
    assert g["gapPp"] == 10.0 and g["passed"] is False
    # 样本不足（test 可评 9 < 10）
    test9 = _gate_rows("d1", 3, 0) + _gate_rows("d2", 3, 0) + _gate_rows("d3", 3, 0)
    ctrl12 = _gate_rows("d1", 1, 3) + _gate_rows("d2", 1, 3) + _gate_rows("d3", 1, 3)
    g2 = axis_gate(test9, ctrl12, 1, GATE_MIN_DELTA_PP, GATE_MIN_N_AXIS)
    assert g2["testKnownN"] == 9 and g2["passed"] is False
    # 同向不足（3 日中仅 1 日同向，整体差值仍达标）
    t = _gate_rows("d1", 10, 0) + _gate_rows("d2", 0, 2) + _gate_rows("d3", 0, 2)
    c = _gate_rows("d1", 0, 10) + _gate_rows("d2", 2, 0) + _gate_rows("d3", 2, 0)
    g3 = axis_gate(t, c, 1, GATE_MIN_DELTA_PP, GATE_MIN_N_AXIS)
    assert g3["gapPp"] == round((10 / 14 - 4 / 14) * 100, 1)
    assert (g3["sameDays"], g3["evaluableDays"]) == (1, 3)
    assert g3["passed"] is False
    # 无可评日（两组日期不相交）
    g4 = axis_gate(_gate_rows("d1", 5, 0) + _gate_rows("d2", 5, 0),
                   _gate_rows("d3", 0, 5) + _gate_rows("d4", 0, 5),
                   1, GATE_MIN_DELTA_PP, 1)
    assert g4["evaluableDays"] == 0 and g4["passed"] is False
    # None 不伪 0：outcome None 不进封板率分母，也不计为未封板
    t5 = _gate_rows("d1", 10, 0, n_none=2)
    c5 = _gate_rows("d1", 0, 10, n_none=2)
    g5 = axis_gate(t5, c5, 1, GATE_MIN_DELTA_PP, GATE_MIN_N_AXIS)
    assert g5["testN"] == 12 and g5["testKnownN"] == 10
    assert g5["testRate"] == 1.0 and g5["ctrlRate"] == 0.0
    assert g5["passed"] is True


def test_scale_gate_pass_and_failures():
    """S 刻度门：三档带与 Brier 全过才 PASS；各失败分支与缺值不过门。"""
    cells = {"L5": {"n": 10, "rate": 70.0}, "L4": {"n": 20, "rate": 50.0},
             "LOW": {"n": 30, "rate": 10.0}}
    ok = scale_gate(cells, {"brier": 0.11, "n": 60}, {"brier": 0.10, "n": 60})
    assert ok["passed"] is True
    assert ok["brierM4"] == 0.11 and ok["brierM5"] == 0.10
    assert scale_gate({**cells, "L5": {"n": 10, "rate": 60.0}},
                      {"brier": 0.1}, {"brier": 0.1})["checks"]["L5geMin"] is False
    assert scale_gate({**cells, "L4": {"n": 20, "rate": 70.0}},
                      {"brier": 0.1}, {"brier": 0.1})["checks"]["L4inBand"] is False
    assert scale_gate({**cells, "L4": {"n": 20, "rate": 30.0}},
                      {"brier": 0.1}, {"brier": 0.1})["checks"]["L4inBand"] is False
    assert scale_gate({**cells, "LOW": {"n": 30, "rate": 20.0}},
                      {"brier": 0.1}, {"brier": 0.1})["checks"]["LOWltMax"] is False
    # LOW 空档（n=0 rate None）不过门
    assert scale_gate({**cells, "LOW": {"n": 0, "rate": None}},
                      {"brier": 0.1}, {"brier": 0.1})["checks"]["LOWltMax"] is False
    # Brier 变差 / 缺失不过门；任一档缺值整门不过
    assert scale_gate(cells, {"brier": 0.10}, {"brier": 0.12})["checks"]["brierNotWorse"] is False
    assert scale_gate(cells, {"brier": None}, {"brier": 0.10})["checks"]["brierNotWorse"] is False
    assert scale_gate({**cells, "L5": {"n": 10, "rate": 60.0}},
                      {"brier": 0.10}, {"brier": 0.10})["passed"] is False


def test_leader4_and_cont_cells_grouping():
    """cont 分桶与 m4=4 续板×封顶拆分：按口径读数归桶、m4!=4 不入拆分格。"""
    rows = [
        {"m4": 4, "contMaster": "zero", "contLegacy": "partial",
         "leaderSealedMaster": True, "leaderSealedLegacy": False,
         "m4_caps": ["below_limit"], "outcome": True, "broke": False},
        {"m4": 4, "contMaster": "partial", "contLegacy": "unknown",
         "leaderSealedMaster": None, "leaderSealedLegacy": None,
         "m4_caps": [], "outcome": False, "broke": None},
        {"m4": 5, "contMaster": "zero", "contLegacy": "zero",
         "leaderSealedMaster": False, "leaderSealedLegacy": False,
         "m4_caps": [], "outcome": True, "broke": True},
    ]
    cont_m = re_ev._cont_cells(rows, "contMaster")
    assert cont_m["零承接"]["n"] == 2 and cont_m["部分承接"]["n"] == 1
    assert cont_m["昨日无封板"]["n"] == 0 and cont_m["不可考"]["n"] == 0
    cont_l = re_ev._cont_cells(rows, "contLegacy")
    assert cont_l["部分承接"]["n"] == 1 and cont_l["不可考"]["n"] == 1
    assert cont_l["零承接"]["n"] == 1
    l4_m = re_ev._leader4_cells(rows, "leaderSealedMaster", "m4_caps")
    assert l4_m["龙一续板·带个股封顶"]["n"] == 1
    assert l4_m["龙一续板·带个股封顶"]["sealedN"] == 1
    assert l4_m["龙一续板·无个股封顶"]["n"] == 0
    assert l4_m["龙一未涨停或不可考·无个股封顶"]["n"] == 1
    l4_l = re_ev._leader4_cells(rows, "leaderSealedLegacy", "m4_caps")
    assert l4_l["龙一未涨停或不可考·带个股封顶"]["n"] == 1
    assert l4_l["龙一未涨停或不可考·无个股封顶"]["n"] == 1
    assert l4_l["龙一续板·带个股封顶"]["n"] == 0


def test_three_band_cells_by_uses_diagnose_mapping():
    """三档格经 dg.three_band 映射：5→L5 / 4→L4 / 低位→LOW / None 不计入。"""
    rows = [{"m4": 5, "outcome": True}, {"m4": 5, "outcome": False},
            {"m4": 4, "outcome": False}, {"m4": 2, "outcome": True},
            {"m4": None, "outcome": True}]
    cells = re_ev._three_band_cells_by(rows, lambda r: r.get("m4"))
    assert cells["L5"]["n"] == 2 and cells["L5"]["rate"] == 50.0
    assert cells["L4"]["n"] == 1 and cells["L4"]["rate"] == 0.0
    assert cells["LOW"]["n"] == 1 and cells["LOW"]["rate"] == 100.0


def test_buyable_split_cells_three_kinds():
    """竞价可买拆分：可买（撮合价未到涨停价）/ 一字（已在涨停价）/ 开盘位不可考
    三型各自按三档出格；空格 n=0、rate None。"""
    rows = [
        {"buyable": True, "band": "L4", "outcome": True},
        {"buyable": True, "band": "L4", "outcome": False},
        {"buyable": True, "band": "LOW", "outcome": False},
        {"buyable": False, "band": "L5", "outcome": True},
        {"buyable": False, "band": "L5", "outcome": True},
        {"buyable": False, "band": "L4", "outcome": False},
        {"buyable": None, "band": "LOW", "outcome": True},
    ]
    cells = re_ev.buyable_split_cells(rows)
    assert list(cells) == ["可买", "一字", "开盘位不可考"]
    assert cells["可买"]["L4"] == {"n": 2, "sealed": 1, "rate": 50.0}
    assert cells["可买"]["L5"]["n"] == 0 and cells["可买"]["L5"]["rate"] is None
    assert cells["一字"]["L5"]["rate"] == 100.0 and cells["一字"]["L4"]["rate"] == 0.0
    assert cells["开盘位不可考"]["LOW"]["n"] == 1


def test_buyable_high_cells_filters_buyable_only():
    """可买高位区拆分：只取可买行；按档位 × 龙一续板、按过程形态（首帧是否在
    涨停价 × 回落幅度）分桶；一字行与开盘位不可考行不混入。"""
    rows = [
        {"buyable": True, "m4": 4, "leaderSealedMaster": True,
         "firstAtLimit": True, "fadePp": 0.5, "outcome": True},
        {"buyable": True, "m4": 4, "leaderSealedMaster": True,
         "firstAtLimit": True, "fadePp": 2.0, "outcome": False},
        {"buyable": True, "m4": 4, "leaderSealedMaster": None,
         "firstAtLimit": True, "fadePp": 3.0, "outcome": True},
        {"buyable": True, "m4": 4, "leaderSealedMaster": False,
         "firstAtLimit": False, "fadePp": 0.0, "outcome": True},
        {"buyable": True, "m4": 5, "firstAtLimit": None,
         "fadePp": None, "outcome": False},
        {"buyable": False, "m4": 5, "leaderSealedMaster": True,
         "firstAtLimit": True, "fadePp": 0.0, "outcome": True},
        {"buyable": None, "m4": 4, "leaderSealedMaster": True,
         "firstAtLimit": True, "fadePp": 0.0, "outcome": True},
    ]
    out = re_ev.buyable_high_cells(rows, "leaderSealedMaster")
    lv = out["byLevel"]
    assert lv["L5"]["n"] == 1 and lv["L5"]["rate"] == 0.0
    assert lv["L4·龙一续板"]["n"] == 2 and lv["L4·龙一续板"]["rate"] == 50.0
    assert lv["L4·龙一未涨停或不可考"]["n"] == 2
    assert lv["L4·龙一未涨停或不可考"]["rate"] == 100.0
    fd = out["byFade"]
    assert list(fd) == list(re_ev._BUYABLE_FADE_BUCKETS)
    assert fd["首帧涨停·回落<1pp"]["n"] == 1 and fd["首帧涨停·回落1~3pp"]["n"] == 1
    assert fd["首帧涨停·回落≥3pp"]["n"] == 1 and fd["首帧未涨停"]["n"] == 1
    assert fd["首帧缺席"]["n"] == 1
    assert sum(c["n"] for c in fd.values()) == 5


# ── ⑦ 竞价可买人群候选轴 ─────────────────────────────────────────────────────

def _axis_row(**kw):
    base = {"date": "d1", "code": "000001", "outcome": True, "m4": 4,
            "leaderSealedMaster": None, "firstAtLimit": None, "fadePp": None,
            "contMaster": None, "followState": None, "followRatio": None,
            "absorbThin": None, "consumePct": None, "residualFloatPct": None,
            "breakRiskLevel": None, "rankTopQ": None, "prevLianban": None,
            "prevLbAvailable": True}
    base.update(kw)
    return base


def test_buyable_axis_value_three_states():
    """轴取值三态：True=test / False=对照 / None=不可考（两侧都不入）；
    布尔形态的数值原料与缺席键一律不可考，不补 0。"""
    assert buyable_axis_value({"leaderSealedMaster": True}, "X1") is True
    assert buyable_axis_value({"leaderSealedMaster": False}, "X1") is False
    assert buyable_axis_value({"leaderSealedMaster": None}, "X1") is None
    assert buyable_axis_value({}, "X1") is None
    # X2：回落 <1pp test、≥1pp 对照、首帧未涨停对照、首帧缺席/开盘位缺席不可考
    assert buyable_axis_value({"firstAtLimit": True, "fadePp": 0.5}, "X2") is True
    assert buyable_axis_value({"firstAtLimit": True, "fadePp": 1.0}, "X2") is False
    assert buyable_axis_value({"firstAtLimit": False, "fadePp": 0.5}, "X2") is False
    assert buyable_axis_value({"firstAtLimit": False, "fadePp": None}, "X2") is False
    assert buyable_axis_value({"firstAtLimit": True, "fadePp": None}, "X2") is None
    assert buyable_axis_value({"firstAtLimit": None, "fadePp": 0.5}, "X2") is None
    # X4：none_prev/zero/unknown 不入
    assert buyable_axis_value({"contMaster": "full"}, "X4") is True
    assert buyable_axis_value({"contMaster": "partial"}, "X4") is False
    for v in ("zero", "none_prev", "unknown", None):
        assert buyable_axis_value({"contMaster": v}, "X4") is None
    assert buyable_axis_value({"absorbThin": False}, "X6") is True
    assert buyable_axis_value({"absorbThin": True}, "X6") is False
    assert buyable_axis_value({"absorbThin": None}, "X6") is None
    assert buyable_axis_value({"breakRiskLevel": "low"}, "X9") is True
    assert buyable_axis_value({"breakRiskLevel": "mid"}, "X9") is False
    assert buyable_axis_value({"breakRiskLevel": "high"}, "X9") is False
    assert buyable_axis_value({"breakRiskLevel": None}, "X9") is None
    assert buyable_axis_value({"rankTopQ": True}, "X10") is True
    assert buyable_axis_value({"rankTopQ": False}, "X10") is False
    assert buyable_axis_value({"rankTopQ": None}, "X10") is None
    # X11：0/1 对照、≥2 test、缺席不可考、布尔不算数
    assert buyable_axis_value({"prevLianban": 0}, "X11") is False
    assert buyable_axis_value({"prevLianban": 1}, "X11") is False
    assert buyable_axis_value({"prevLianban": 2}, "X11") is True
    assert buyable_axis_value({"prevLianban": None}, "X11") is None
    assert buyable_axis_value({"prevLianban": True}, "X11") is None


def test_buyable_axis_value_thresholds_imported_from_ammo():
    """X5/X7/X8 阈值取自 auction_leader_ammo 常量（不复制数值）：跨线方向与
    缺席三态。"""
    from backend.analysis.hotlist.auction_leader_ammo import (
        ABSORB_CONSUME_THIN_PCT,
        ABSORB_RESIDUAL_THIN_FLOAT_PCT,
        SECTOR_FOLLOW_RATIO_TH,
    )
    th = SECTOR_FOLLOW_RATIO_TH
    assert buyable_axis_value({"followState": "counted",
                               "followRatio": th + 0.01}, "X5") is True
    assert buyable_axis_value({"followState": "counted",
                               "followRatio": th - 0.01}, "X5") is False
    assert buyable_axis_value({"followState": "counted",
                               "followRatio": None}, "X5") is None
    assert buyable_axis_value({"followState": "missing",
                               "followRatio": 0.9}, "X5") is None
    assert buyable_axis_value({"followState": None,
                               "followRatio": 0.9}, "X5") is None
    c = ABSORB_CONSUME_THIN_PCT
    assert buyable_axis_value({"consumePct": c - 0.5}, "X7") is True
    assert buyable_axis_value({"consumePct": c}, "X7") is False
    assert buyable_axis_value({"consumePct": None}, "X7") is None
    assert buyable_axis_value({"consumePct": True}, "X7") is None
    r = ABSORB_RESIDUAL_THIN_FLOAT_PCT
    assert buyable_axis_value({"residualFloatPct": r}, "X8") is True
    assert buyable_axis_value({"residualFloatPct": r - 0.01}, "X8") is False
    assert buyable_axis_value({"residualFloatPct": None}, "X8") is None


def test_buyable_axis_x3_merge_and_ctrl_caliber():
    """X3 合并：test 侧=X1/X2 任一 test；对照侧=两侧都可考且均为对照；任一侧
    不可考且无 test 侧 → 不可考。"""
    assert buyable_axis_value({"leaderSealedMaster": True, "firstAtLimit": None,
                               "fadePp": None}, "X3") is True
    assert buyable_axis_value({"leaderSealedMaster": None, "firstAtLimit": True,
                               "fadePp": 0.5}, "X3") is True
    assert buyable_axis_value({"leaderSealedMaster": False, "firstAtLimit": True,
                               "fadePp": 2.0}, "X3") is False
    assert buyable_axis_value({"leaderSealedMaster": False, "firstAtLimit": False,
                               "fadePp": None}, "X3") is False
    assert buyable_axis_value({"leaderSealedMaster": False, "firstAtLimit": True,
                               "fadePp": None}, "X3") is None
    assert buyable_axis_value({"leaderSealedMaster": None, "firstAtLimit": False,
                               "fadePp": None}, "X3") is None


def test_buyable_axis_groups_counts_and_order():
    """分组：test/ctrl 行集与 unknown 计数；轴序=BUYABLE_AXES 定义序。"""
    rows = [_axis_row(leaderSealedMaster=True),
            _axis_row(leaderSealedMaster=False, outcome=False),
            _axis_row(leaderSealedMaster=None, outcome=False)]
    g = buyable_axis_groups(rows)
    assert list(g) == [ax["code"] for ax in BUYABLE_AXES]
    assert g["X1"]["test"] == [rows[0]] and g["X1"]["ctrl"] == [rows[1]]
    assert g["X1"]["unknown"] == 1


def test_buyable_cross_cells_four_cells_and_overlap():
    """X1×X2 交叉：四格 n/封板率、双向重叠度、任一侧不可考不入格。"""
    rows = [
        _axis_row(leaderSealedMaster=True, firstAtLimit=True, fadePp=0.5,
                  outcome=True),
        _axis_row(leaderSealedMaster=True, firstAtLimit=True, fadePp=2.0,
                  outcome=False),
        _axis_row(leaderSealedMaster=False, firstAtLimit=True, fadePp=0.5,
                  outcome=True),
        _axis_row(leaderSealedMaster=False, firstAtLimit=True, fadePp=3.0,
                  outcome=False),
        _axis_row(leaderSealedMaster=True, firstAtLimit=None, fadePp=None,
                  outcome=True),
    ]
    cells = buyable_cross_cells(rows)
    assert cells["bothTest"]["n"] == 1 and cells["bothTest"]["rate"] == 100.0
    assert cells["x1TestX2Ctrl"]["n"] == 1 and cells["x1TestX2Ctrl"]["rate"] == 0.0
    assert cells["x1CtrlX2Test"]["n"] == 1 and cells["x1CtrlX2Test"]["rate"] == 100.0
    assert cells["bothCtrl"]["n"] == 1 and cells["bothCtrl"]["rate"] == 0.0
    ov = cells["overlap"]
    assert ov["x1TestN"] == 2 and ov["x2TestInX1Test"] == 0.5
    assert ov["x2TestN"] == 2 and ov["x1TestInX2Test"] == 0.5
    assert ov["unknownN"] == 1


def test_buyable_scale_candidates_upgrades_test_rows_only():
    """刻度候选：只把 H（m4=4）的 test 行升 L5，其余行档位不变（低位 test 行留
    低位）；基线=现行 M4（可买人群现行无 L5，L5 空格 n=0 率 None）；轴门未过的
    候选不出 gate。"""
    rows = [
        _axis_row(date="d1", leaderSealedMaster=True, outcome=True),
        _axis_row(date="d1", leaderSealedMaster=False, outcome=False),
        _axis_row(date="d1", m4=2, leaderSealedMaster=True, outcome=True),
        _axis_row(date="d2", m4=3, leaderSealedMaster=None, outcome=False),
        _axis_row(date="d2", m4=None, leaderSealedMaster=True, outcome=False),
    ]
    out = buyable_scale_candidates(rows, {"X1": True})
    c = out["X1"]["cells"]
    assert c["L5"] == {"n": 1, "sealed": 1, "rate": 100.0}
    assert c["L4"] == {"n": 1, "sealed": 0, "rate": 0.0}
    assert c["LOW"] == {"n": 2, "sealed": 1, "rate": 50.0}
    base = out["baseline"]["cells"]
    assert base["L5"] == {"n": 0, "sealed": 0, "rate": None}
    assert base["L4"]["n"] == 2 and base["LOW"]["n"] == 2
    assert out["X1"]["axisGatePassed"] is True
    assert out["X1"]["gate"] is not None
    assert out["X1"]["bandEvaluableN"] == {"L5": 1, "L4": 1, "LOW": 2}
    # 稳健性口径：档位不可判行不计入三档格，仅可判档行 Brier 分母更小
    assert out["X1"]["brier"]["n"] == 5
    assert out["X1"]["brierJudgeOnly"]["n"] == 4
    assert out["baseline"]["brierJudgeOnly"]["n"] == 4
    # Wilson 区间：L5 单格 1/1 → (20.7, 100.0)；L4 单格 0/1 → (0.0, 79.3)
    assert out["X1"]["wilson"]["L5"] == (20.7, 100.0)
    assert out["X1"]["wilson"]["L4"] == (0.0, 79.3)
    not_passed = buyable_scale_candidates(rows, {"X1": False})
    assert not_passed["X1"]["axisGatePassed"] is False
    assert not_passed["X1"]["gate"] is None
    assert not_passed["X1"]["cells"] == c   # 三档格照出，只列作披露


def test_buyable_scale_gate_band_n_threshold():
    """可买 S 门的 n 门：带与 Brier 全过但三档任一格结局可评 n < 门槛 → FAIL。"""
    cells = {"L5": {"n": 10, "rate": 70.0}, "L4": {"n": 20, "rate": 50.0},
             "LOW": {"n": 30, "rate": 10.0}}
    ok = buyable_scale_gate(cells, {"L5": 10, "L4": 20, "LOW": 30},
                            {"brier": 0.11, "n": 60}, {"brier": 0.10, "n": 60})
    assert ok["passed"] is True
    assert ok["checks"]["bandNEvaluable"] is True
    short = buyable_scale_gate(cells, {"L5": 5, "L4": 20, "LOW": 30},
                               {"brier": 0.11}, {"brier": 0.10})
    assert short["checks"]["bandNEvaluable"] is False and short["passed"] is False
    # 带门与 n 门独立：带门挂照样 FAIL
    bad_band = buyable_scale_gate({**cells, "L5": {"n": 10, "rate": 60.0}},
                                  {"L5": 10, "L4": 20, "LOW": 30},
                                  {"brier": 0.10}, {"brier": 0.10})
    assert bad_band["passed"] is False


def test_buyable_axis_empty_rows_no_zero_fabrication():
    """空样本不出 0：分组空集、轴门率 None 不过门、刻度候选全空格、Brier n=0、
    交叉重叠度缺值 None。"""
    g = buyable_axis_groups([])
    assert g["X1"] == {"test": [], "ctrl": [], "unknown": 0}
    gate = axis_gate(g["X1"]["test"], g["X1"]["ctrl"], 1,
                     GATE_MIN_DELTA_PP, GATE_MIN_N_AXIS)
    assert gate["passed"] is False and gate["testRate"] is None
    scale = buyable_scale_candidates([], {"X1": True})
    assert scale["baseline"]["cells"]["L5"] == {"n": 0, "sealed": 0, "rate": None}
    assert scale["X1"]["brier"] == {"brier": None, "n": 0, "looDay": False}
    assert scale["X1"]["gate"]["passed"] is False
    cross = buyable_cross_cells([])
    assert cross["overlap"]["x1TestN"] == 0
    assert cross["overlap"]["x2TestInX1Test"] is None


def test_lianban_of_state_parse():
    """涨停池 state → 连板数：首板=1、k连板=k、N天M板末段连板不可考、其余缺席
    不可考；不回溯重算。"""
    assert lianban_of_state("首板") == 1
    assert lianban_of_state("2连板") == 2
    assert lianban_of_state("10连板") == 10
    assert lianban_of_state("10天7板") is None
    assert lianban_of_state("昨日首板") is None
    assert lianban_of_state("") is None
    assert lianban_of_state(None) is None
    assert lianban_of_state(3) is None


def test_wilson_interval_known_values_and_empty():
    """Wilson 95% 区间：5/10 = 23.7–76.3；空格与非法入参不出区间（不伪）。"""
    assert wilson_interval(5, 10) == (23.7, 76.3)
    assert wilson_interval(0, 10) == (0.0, 27.8)
    assert wilson_interval(10, 10)[1] == 100.0 and wilson_interval(10, 10)[0] > 69.0
    assert wilson_interval(3, 0) is None
    assert wilson_interval(None, 5) is None
    assert wilson_interval(True, 5) is None
    # 区间含点估计
    lo, hi = wilson_interval(7, 10)
    assert lo < 70.0 < hi


def test_buyable_select_candidate_order():
    """多候选选定排序：留一日 Brier(P 全量) 最低 → test 行数多 → 代号靠前；
    Brier 缺失排最后。"""
    out = buyable_select_candidate(
        ["X3", "X1", "X6"], {"X3": 0.0969, "X1": 0.0985, "X6": 0.0969},
        {"X3": 15, "X1": 8, "X6": 12})
    assert out == ["X3", "X6", "X1"]          # X3/X6 同 Brier → test 行数多者先
    assert buyable_select_candidate(["X2", "X3"], {"X2": 0.0977},
                                    {"X2": 9, "X3": 15}) == ["X2", "X3"]
    assert buyable_select_candidate(["X9", "X1"], {"X9": None, "X1": 0.1},
                                    {"X9": 5, "X1": 8}) == ["X1", "X9"]


def test_render_report_section7_without_data():
    """报告 ⑦ 节在龙头档链无数据时不出 0、不抛。"""
    out = {"follow": [], "auction": [], "sealed": [],
           "leader": {"reason": "无已结算龙头档（outcomeSealedToday 全缺）"},
           "candidates": {}, "boardDay": {}}
    text = re_ev.render_report(out)
    assert "⑦ 竞价可买人群候选轴" in text
    assert "不可算：无已结算龙头档（outcomeSealedToday 全缺）" in text


def test_render_report_section7_with_minimal_axes():
    """报告 ⑦ 节在空候选轴数据（全 0 行）下渲染不抛、总判定走「无法钉版」。"""
    ba = {"axes": [dict(ax) for ax in BUYABLE_AXES],
          "sample": {"pRows": 0, "pEvaluable": 0, "hRows": 0, "hEvaluable": 0},
          "axisCounts": {}, "axisGates": {}, "cross": {"overlap": {}},
          "scale": {"baseline": {"cells": {}, "brier": {"brier": None}}}, "daily": [],
          "x11": {"kinds": {}, "missingDates": []}, "yizi": {},
          "overall": {"anyPassed": False, "axes": []}}
    out = {"follow": [], "auction": [], "sealed": [],
           "leader": {"buyableAxes": ba}, "candidates": {}, "boardDay": {}}
    text = re_ev.render_report(out)
    assert "候选轴、阈值与方向先于计算写定" in text
    assert "可买人群刻度无法钉版" in text


# ── ⑧ 历史扩样验证 ───────────────────────────────────────────────────────────

def test_expansion_level_branches():
    """档位重算（与现行判档同一组纯函数）：可买高位→4（未到涨停价开盘封顶）、
    一字未回落无封顶→5、一字+承接薄→封顶 4、低位开盘（high 非 True）→档位
    不可判、撮合涨幅缺→不可判、首帧缺席按未回落。"""
    # 可买（三级档：6.0 未达涨停判定线 9.8）且 high → below_limit 封顶 4
    lv = re_ev.expansion_level(code="600001", auction_pct=6.0, limit_pct=10,
                               first_pct=9.5, trial_row=None, follow_n=1)
    assert lv["high"] is True and lv["faded"] is True
    assert lv["openAtLimit"] is False and lv["openAtLimitSrc"] == "pct_threshold"
    assert lv["firstAtLimit"] is False and lv["fadePp"] == 3.5
    assert lv["level"] == 4
    # 一字未回落、无封顶轴 → 5
    lv5 = re_ev.expansion_level(code="600002", auction_pct=10.0, limit_pct=10,
                                first_pct=10.0, trial_row=None, follow_n=1)
    assert lv5["openAtLimit"] is True and lv5["faded"] is False
    assert lv5["level"] == 5
    # 一字 + 承接薄（消耗率 ≥50%）→ 封顶 4
    lv4 = re_ev.expansion_level(code="600003", auction_pct=10.0, limit_pct=10,
                                first_pct=10.5,
                                trial_row={"jj_amount": 100.0, "last_amount": 100.0},
                                follow_n=1)
    assert lv4["absorbThin"] is True and lv4["level"] == 4
    # 低位开盘（high 非 True）：在池/昨日活跃不可考 → 档位不可判
    lvlow = re_ev.expansion_level(code="600004", auction_pct=2.0, limit_pct=10,
                                  first_pct=1.0, trial_row=None, follow_n=0)
    assert lvlow["high"] is False and lvlow["openAtLimit"] is False
    assert lvlow["level"] is None
    # 撮合涨幅缺 → 档位不可判；首帧缺席按未回落
    assert re_ev.expansion_level(code="600005", auction_pct=None, limit_pct=10,
                                 first_pct=3.0, trial_row=None, follow_n=None)["level"] \
        is None
    lvnf = re_ev.expansion_level(code="600006", auction_pct=9.0, limit_pct=10,
                                 first_pct=None, trial_row=None, follow_n=1)
    assert lvnf["faded"] is False and lvnf["level"] == 4


class _ListCol:
    def __init__(self, items):
        self._items = items

    def find(self, q=None, proj=None):
        out = []
        for d in self._items:
            if not proj:
                out.append(dict(d))
                continue
            doc = {}
            for key in proj:
                if "." in key:
                    top, sub = key.split(".", 1)
                    v = d.get(top)
                    if isinstance(v, dict) and sub in v:
                        doc[top] = {sub: v[sub]}
                elif key in d:
                    doc[key] = d[key]
            out.append(doc)
        return out

    def find_one(self, q=None, proj=None, **kw):
        want = (q or {}).get("_id")
        for d in self._items:
            if d.get("_id") == want:
                return d
        return None


class _MapDB:
    def __init__(self, cols):
        self._cols = cols

    def __getitem__(self, name):
        return self._cols.get(name, _ListCol([]))


def test_expansion_rows_assembles_and_filters_h_e(monkeypatch):
    """扩样装配：H 键（日期×代码）排除、档位重算、H_E=可买∧档位4 筛选、
    原料缺档按日期×题集版本计数、主数据快照缺日期不出 X1/X4 读数、试盘行缺席
    计数；写法与 ⑦ 可买行同形状（X 轴键齐备）。"""
    import backend.operations.auction_sector_nodes as asn
    import backend.operations.diagnose_auction_anchor_reestimate as dg
    from backend.services.jev import jiuyan_board

    docs = [
        {"tradingDate": "d1", "code": "600001", "board": "甲",
         "questionSetVersion": "vA4", "auctionPct": 9.0,
         "outcomeSealedToday": True},
        {"tradingDate": "d1", "code": "600002", "board": "甲",
         "questionSetVersion": "vA4", "auctionPct": 10.0,
         "structFacts": {"rankTopQ": True}, "outcomeSealedToday": False},
        {"tradingDate": "d1", "code": "600003", "board": "甲",
         "questionSetVersion": "vA4", "auctionPct": None,
         "outcomeSealedToday": True},
        {"tradingDate": "d2", "code": "600001", "board": "甲",
         "questionSetVersion": "vA6", "auctionPct": 9.0,
         "outcomeSealedToday": True},
        {"tradingDate": "d2", "code": "600009", "board": "乙",
         "questionSetVersion": "vA6", "auctionPct": 2.0,
         "outcomeSealedToday": True},
        {"tradingDate": "d2", "code": "600010", "board": "甲",
         "questionSetVersion": "vA7", "auctionPct": 9.9,
         "outcomeSealedToday": True},
    ]
    db = _MapDB({"hotlist_jev_auction_leader_labels": _ListCol(docs)})
    trial_days = {"d1": {"600001": {"pct0915": 9.5, "pct0925": 9.0,
                                    "jj_amount": 100.0, "last_amount": 1000.0},
                         "600004": {"pct0925": 9.9}}}
    monkeypatch.setattr(dg, "load_trial_days", lambda db_, dates: trial_days)
    monkeypatch.setattr(dg, "load_frozen_dates", lambda db_: ["d0"])
    monkeypatch.setattr(dg, "load_boards",
                        lambda db_, pm, td, fn: ({"d1": {"600001": ["甲"],
                                                         "600004": ["甲"]}}, []))
    monkeypatch.setattr(re_ev, "_prev_lianban_states",
                        lambda db_, dates: {d: {"available": d == "d1",
                                                "lianban": {"600001": 3}}
                                            for d in dates})
    monkeypatch.setattr(re_ev, "_master_members",
                        lambda db_, d: {"甲": ["600001"]} if d == "d1" else {})
    monkeypatch.setattr(asn, "load_auction_board_inputs",
                        lambda db_, date: {"canon": lambda s: s,
                                           "boards": {"甲"},
                                           "members_by_board": {"甲": ["600001"]},
                                           "base_by_board": {},
                                           "base_codes": set()})
    monkeypatch.setattr(asn, "auction_board_readings",
                        lambda inp, b, **kw: {"leaderSealed": True,
                                              "cont": "full"})
    out = re_ev.expansion_rows(db, {("d2", "600001")})
    assert out["candidateN"] == 5
    assert len(out["rows"]) == 5
    rows_by = {(r["date"], r["code"]): r for r in out["rows"]}
    r1 = rows_by[("d1", "600001")]
    assert r1["m4"] == 4 and r1["openAtLimit"] is False
    assert r1["outcome"] is True   # 结局随投影带出（缺键即全行不可评）
    assert r1["leaderSealedMaster"] is True and r1["contMaster"] == "full"
    assert r1["followState"] == "counted" and r1["followRatio"] == 1.0
    assert r1["consumePct"] == 10.0 and r1["breakRiskLevel"] is None
    assert r1["firstAtLimit"] is False and r1["fadePp"] == 0.5
    assert r1["prevLianban"] == 3 and r1["prevLbAvailable"] is True
    assert r1["trialMissing"] is False
    # 一字（三级档判定）与低位开盘、原料缺均不入 H_E
    assert rows_by[("d1", "600002")]["openAtLimit"] is True
    assert rows_by[("d1", "600002")]["rankTopQ"] is True
    assert rows_by[("d2", "600009")]["m4"] is None
    assert rows_by[("d2", "600009")]["leaderSealedMaster"] is None
    assert rows_by[("d2", "600009")]["prevLbAvailable"] is False
    assert rows_by[("d2", "600010")]["openAtLimit"] is True
    he = [r for r in out["rows"]
          if r.get("openAtLimit") is False and r.get("m4") == 4]
    assert [(r["date"], r["code"], r["questionSetVersion"]) for r in he] == \
        [("d1", "600001", "vA4")]
    assert out["unjudgeableByDateVersion"] == {"d1|vA4": 1}
    assert out["masterUnavailableDates"] == ["d2"]
    assert out["trialMissingN"] == 4
    assert out["boardAttributionErrors"] == []


def _verify_row(code, x1, outcome, m4=4, first=(None, None)):
    return {"date": "d1", "code": code, "outcome": outcome, "m4": m4,
            "openAtLimit": False,
            "leaderSealedMaster": x1, "firstAtLimit": first[0],
            "fadePp": first[1], "contMaster": None, "followState": None,
            "followRatio": None, "absorbThin": None, "consumePct": None,
            "residualFloatPct": None, "breakRiskLevel": None,
            "rankTopQ": None, "prevLianban": None, "prevLbAvailable": True}


def test_expansion_verify_all_pass_conclusion():
    """V1 不反向 + V2 合并轴门过 + V3 合并刻度门过 → 「选定候选经扩样验证」。"""
    he = [_verify_row(f"9{i:02d}", True, True) for i in range(10)]
    he += [_verify_row(f"8{i:02d}", False, i < 4, first=(False, None))
           for i in range(10)]
    h = [_verify_row(f"7{i:02d}", None, True) for i in range(4)]   # X3 不可考，不入组
    p = h + [_verify_row(f"6{i:02d}", False, i < 4, first=(False, None))
             for i in range(10)]
    p += [_verify_row(f"5{i:02d}", None, i < 1, m4=2) for i in range(10)]
    cur_cells = {"L5": {"n": 0, "sealed": 0, "rate": None},
                 "L4": {"n": 10, "sealed": 4, "rate": 40.0},
                 "LOW": {"n": 10, "sealed": 1, "rate": 10.0}}
    out = re_ev.expansion_verify("X3", h, he, p, cur_cells,
                                 {"L5": 0, "L4": 10, "LOW": 10})
    assert out["v1"]["status"] == "pass"
    assert out["v1"]["testEvaluable"] == 10 and out["v1"]["ctrlEvaluable"] == 10
    assert out["v2"]["passed"] is True
    assert (out["v2"]["testKnownN"], out["v2"]["ctrlKnownN"]) == (10, 10)
    assert out["v3"]["passed"] is True
    assert out["v3"]["checks"]["bandNEvaluable"] is True
    assert out["v3"]["bandEvaluableN"] == {"L5": 10, "L4": 24, "LOW": 10}
    assert out["v3"]["brierRows"] == 44
    assert out["conclusionKind"] == "verified"
    assert out["conclusion"] == "选定候选经扩样验证"


def test_expansion_verify_v1_reverse_and_gate_failures():
    """V1 反向 / V2 不过 / V3 不过各自 → 「选定候选仅现窗通过、扩样未过」。"""
    he = [_verify_row(f"9{i:02d}", True, False) for i in range(10)]
    he += [_verify_row(f"8{i:02d}", False, True, first=(False, None))
           for i in range(10)]
    p = [_verify_row(f"6{i:02d}", False, i < 4, first=(False, None))
         for i in range(10)]
    p += [_verify_row(f"5{i:02d}", None, i < 1, m4=2) for i in range(10)]
    cur_cells = {"L5": {"n": 0, "sealed": 0, "rate": None},
                 "L4": {"n": 10, "sealed": 4, "rate": 40.0},
                 "LOW": {"n": 10, "sealed": 1, "rate": 10.0}}
    cur_n = {"L5": 0, "L4": 10, "LOW": 10}
    out = re_ev.expansion_verify("X3", [], he, p, cur_cells, cur_n)
    assert out["v1"]["status"] == "reverse"
    assert out["conclusionKind"] == "not_extended"
    # V2 不过（H_E test 可评 3 < 两组样本门槛 10）
    he_short = [_verify_row(f"9{i:02d}", True, True) for i in range(3)]
    out2 = re_ev.expansion_verify("X3", [], he_short, p, cur_cells, cur_n)
    assert out2["v1"]["status"] == "unverifiable"
    assert out2["v2"]["passed"] is False
    assert out2["conclusionKind"] == "not_extended"
    # V3 不过（L4 出带：合并对照行封板率 70% > 65）；V1 用 test 通过的独立行集
    he_pass = [_verify_row(f"9{i:02d}", True, True) for i in range(10)]
    he_pass += [_verify_row(f"8{i:02d}", False, i < 4, first=(False, None))
                for i in range(10)]
    p_hi = [_verify_row(f"6{i:02d}", False, True, first=(False, None))
            for i in range(10)]
    p_hi += [_verify_row(f"5{i:02d}", None, i < 1, m4=2) for i in range(10)]
    out3 = re_ev.expansion_verify("X3", [], he_pass, p_hi, cur_cells, cur_n)
    assert out3["v1"]["status"] == "pass"
    assert out3["v3"]["passed"] is False
    assert out3["v3"]["checks"]["L4inBand"] is False
    assert out3["conclusionKind"] == "not_extended"


def test_expansion_verify_v1_pending_and_no_candidate():
    """V1 未能验证但 V2/V3 过 → 验证成立且显著标注（H_E test 可评 3 < 5，
    轴门样本量由 H 补足）；无选定候选 → 扩样未验证、两侧门均不评。"""
    he = [_verify_row(f"9{i:02d}", True, True) for i in range(3)]
    he += [_verify_row(f"8{i:02d}", False, False, first=(False, None))
           for i in range(2)]
    h = [_verify_row(f"7{i:02d}", True, True) for i in range(10)]
    h += [_verify_row(f"6{i:02d}", False, i < 5, first=(False, None))
          for i in range(10)]
    p = h + [_verify_row(f"5{i:02d}", None, i < 1, m4=2) for i in range(10)]
    cur_cells = {"L5": {"n": 0, "sealed": 0, "rate": None},
                 "L4": {"n": 10, "sealed": 5, "rate": 50.0},
                 "LOW": {"n": 10, "sealed": 1, "rate": 10.0}}
    out = re_ev.expansion_verify("X3", h, he, p, cur_cells,
                                 {"L5": 0, "L4": 10, "LOW": 10})
    assert out["v1"]["status"] == "unverifiable"
    assert "test 可评 3" in (out["v1"]["reason"] or "")
    assert out["v2"]["passed"] is True
    assert out["v3"]["passed"] is True
    assert out["conclusionKind"] == "verified_v1_pending"
    assert "未能验证" in out["conclusion"]
    nc = re_ev.expansion_verify(None, h, he, p, cur_cells, {"L5": 0, "L4": 10, "LOW": 10})
    assert nc["selected"] is None and nc["v1"] is None and nc["v2"] is None
    assert nc["conclusionKind"] == "no_candidate"


def test_expansion_verify_empty_rows_no_zero_fabrication():
    """空样本不出 0：V1 未能验证（无可评行）、V2/V3 率缺不过门，结论走未过、
    全程不抛。"""
    out = re_ev.expansion_verify("X3", [], [], [], None, None)
    assert out["v1"]["status"] == "unverifiable"
    assert out["v1"]["test"]["n"] == 0 and out["v1"]["test"]["rate"] is None
    assert out["v2"]["passed"] is False and out["v2"]["testRate"] is None
    assert out["v3"]["passed"] is False
    assert out["v3"]["bandEvaluableN"] == {"L5": 0, "L4": 0, "LOW": 0}
    assert out["conclusionKind"] == "not_extended"


def test_expansion_verify_v3_uses_current_window_low_cell():
    """V3 的 LOW 格沿用现窗（cur_cells）：H_E 只升 L5/L4，LOW 读数与可评数取
    现窗口径，不受扩样行影响。"""
    he = [_verify_row(f"9{i:02d}", True, True) for i in range(10)]
    he += [_verify_row(f"8{i:02d}", False, False, first=(False, None))
           for i in range(10)]
    cur_low = {"n": 373, "sealed": 28, "rate": 7.5}
    cur_cells = {"L5": {"n": 0, "sealed": 0, "rate": None},
                 "L4": {"n": 67, "sealed": 31, "rate": 46.3},
                 "LOW": cur_low}
    out = re_ev.expansion_verify("X3", [], he, [], cur_cells,
                                 {"L5": 0, "L4": 67, "LOW": 373})
    assert out["v3"]["LOW"] == 7.5
    assert out["v3"]["bandEvaluableN"]["LOW"] == 0   # P 无可判档行 → LOW 可评 0


def test_leader_expansion_wraps_failures_and_discloses(monkeypatch):
    """装配失败结构化披露不抛；正常路径出样本计数、逐日表、版本分布与十一轴
    分桶披露（含 C* 标记）。"""
    from backend.operations.diagnose_auction_anchor_reestimate import cell

    def boom(db, exclude_keys):
        raise RuntimeError("原料读失败")

    monkeypatch.setattr(re_ev, "expansion_rows", boom)
    out = re_ev.leader_expansion(object(), [], [], "X3", None, None)
    assert "扩样装配失败" in (out.get("reason") or "")

    he = [_verify_row(f"9{i:02d}", True, True) for i in range(6)]
    he[0]["questionSetVersion"] = "vA4"
    he[1]["trialMissing"] = True
    for r in he[1:]:
        r["questionSetVersion"] = "vA6"
    monkeypatch.setattr(re_ev, "expansion_rows",
                        lambda db, exclude_keys: {
                            "rows": he + [_verify_row("600099", None, True, m4=None)],
                            "candidateN": 7,
                            "boardAttributionErrors": [],
                            "masterUnavailableDates": ["d0"],
                            "unjudgeableByDateVersion": {"d0|vA3": 1},
                            "trialMissingN": 0})
    cells = {"L5": {"n": 0, "sealed": 0, "rate": None},
             "L4": {"n": 1, "sealed": 1, "rate": 100.0},
             "LOW": {"n": 1, "sealed": 0, "rate": 0.0}}
    band_n = {"L5": 0, "L4": 1, "LOW": 1}
    out2 = re_ev.leader_expansion(object(), [], [], "X3", cells, band_n)
    assert out2["sample"]["candidateN"] == 7
    assert out2["sample"]["heRows"] == 6 and out2["sample"]["heEvaluable"] == 6
    assert out2["sample"]["heTrialMissing"] == 1
    assert out2["sample"]["unjudgeableN"] == 1
    # 可买低位扩样行：不在现窗 P 内 → lowUnknown；同一行在 P 内 → lowInWindow
    assert out2["sample"]["openKinds"]["lowUnknown"] == 1
    assert out2["sample"]["openKinds"]["lowInWindow"] == 0
    out3 = re_ev.leader_expansion(object(), [],
                                  [{"date": "d1", "code": "600099", "m4": 3,
                                    "outcome": True}], "X3", cells, band_n)
    assert out3["sample"]["openKinds"]["lowUnknown"] == 0
    assert out3["sample"]["openKinds"]["lowInWindow"] == 1
    assert out2["byDate"][0]["date"] == "d1"
    assert out2["byDate"][0]["selTest"]["n"] == 6
    assert out2["byVersion"] == {"vA4": {"rows": 1, "evaluableN": 1},
                                 "vA6": {"rows": 5, "evaluableN": 5}}
    assert set(out2["axisDisclosure"]) == {ax["code"] for ax in BUYABLE_AXES}
    assert out2["axisDisclosure"]["X1"]["test"]["n"] == 6
    assert cell([he[0]])["n"] == 1
    assert out2["masterUnavailableDates"] == ["d0"]
    assert out2["conclusionKind"] in ("verified", "not_extended",
                                      "verified_v1_pending")


def test_render_report_section8_without_data():
    """报告 ⑧ 节在龙头链无数据 / 扩样失败时不出 0、不抛。"""
    out = {"follow": [], "auction": [], "sealed": [],
           "leader": {"reason": "无已结算龙头档（outcomeSealedToday 全缺）"},
           "candidates": {}, "boardDay": {}}
    text = re_ev.render_report(out)
    assert "⑧ 历史扩样验证" in text
    assert "不可算：无已结算龙头档（outcomeSealedToday 全缺）" in text
    out2 = {"follow": [], "auction": [], "sealed": [],
            "leader": {"buyableAxes": {"axes": [dict(ax) for ax in BUYABLE_AXES],
                                       "overall": {"anyPassed": True,
                                                   "axes": ["X3"],
                                                   "selected": "X3"}},
                       "expansion": {"reason": "扩样装配失败 RuntimeError: x"}},
            "candidates": {}, "boardDay": {}}
    text2 = re_ev.render_report(out2)
    assert "不可算：扩样装配失败" in text2


def test_render_report_section8_with_minimal_expansion():
    """报告 ⑧ 节在空扩样数据（0 行）下渲染不抛、逐日/版本/轴表为空壳、
    结论按未过映射渲染。"""
    exp = {"selected": "X3",
           "v1": {"selected": "X3", "status": "unverifiable",
                  "reason": "test 可评 0 < 5",
                  "test": {"n": 0, "sealed": 0, "rate": None},
                  "ctrl": {"n": 0, "sealed": 0, "rate": None},
                  "testEvaluable": 0, "ctrlEvaluable": 0,
                  "minTestEvaluable": re_ev.V1_MIN_TEST_EVALUABLE},
           "v2": {"passed": False, "testN": 0, "ctrlN": 0, "testRate": None,
                  "ctrlRate": None, "gapPp": None, "sameDays": 0,
                  "oppositeDays": 0, "evaluableDays": 0},
           "v3": {"passed": False, "L5": None, "L4": None, "LOW": None,
                  "checks": {"L5geMin": False, "L4inBand": False,
                             "LOWltMax": False, "brierNotWorse": False,
                             "bandNEvaluable": False},
                  "bandEvaluableN": {"L5": 0, "L4": 0, "LOW": 0},
                  "brierM4": None, "brierM5": None, "brierRows": 0},
           "conclusion": "选定候选仅现窗通过、扩样未过",
           "conclusionKind": "not_extended",
           "sample": {"candidateN": 0, "heRows": 0, "heEvaluable": 0,
                      "trialMissingN": 0, "heTrialMissing": 0, "unjudgeableN": 0,
                      "unjudgeableByDateVersion": {},
                      "openKinds": {"yizi": 0, "openUnknown": 0, "lowInWindow": 0,
                                    "lowUnknown": 0},
                      "candidateNByVersion": {}},
           "byDate": [], "byVersion": {},
           "axisDisclosure": {ax["code"]: {"name": ax["name"],
                                           "test": {"n": 0, "sealed": 0,
                                                    "rate": None},
                                           "ctrl": {"n": 0, "sealed": 0,
                                                    "rate": None},
                                           "unknownN": 0}
                              for ax in BUYABLE_AXES},
           "masterUnavailableDates": [], "boardAttributionErrors": []}
    out = {"follow": [], "auction": [], "sealed": [],
           "leader": {"buyableAxes": {"axes": [dict(ax) for ax in BUYABLE_AXES],
                                      "overall": {"anyPassed": True,
                                                  "axes": ["X3"],
                                                  "selected": "X3"}},
                      "expansion": exp},
           "candidates": {}, "boardDay": {}}
    text = re_ev.render_report(out)
    assert "⑧ 历史扩样验证" in text
    assert "验证标准（先于计算写定" in text
    assert "H_E 0 行（结局可评 0）" in text
    assert "可买低位现窗行 0" in text and "可买低位扩样行 0" in text
    assert "H_E 中试盘行缺席" not in text
    assert "总判定：选定候选仅现窗通过、扩样未过" in text
    assert "其余候选轴在 H_E 上的分桶" in text
    # H_E 含试盘行缺席行时披露该行（承接/封单读数与首帧不可考）
    exp["sample"]["heTrialMissing"] = 1
    text2 = re_ev.render_report(out)
    assert "H_E 中试盘行缺席 1 行" in text2
