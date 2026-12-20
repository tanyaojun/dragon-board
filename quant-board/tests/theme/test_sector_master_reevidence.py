# -*- coding: utf-8 -*-
"""板块主数据证据重算单元测试（纯函数与只读性，全 fake 零真库零网络）。"""
from __future__ import annotations

import backend.operations.sector_master_reevidence as re_ev
from backend.operations.sector_master_reevidence import (
    aggregate_auction,
    aggregate_follow,
    aggregate_sealed,
    classify_follow_flip,
    diff_auction_reads,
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
    assert snap_calls == [{"allow_lazy": False}]
    # 链级原料缺按原因结构化披露（fail-visible），不静默省略
    assert out["leader"]["reason"] == "无已结算龙头档（outcomeSealedToday 全缺）"
    cand = out["candidates"]["boards"]["大消费"]
    assert cand["coarse"]["reason"] == "粗桶无该名归属"
    assert cand["mappingUnion"]["reason"] == "映射表无该名行"
    assert cand["kplTheme"]["reason"] == "无同名 KPL 题材或成分空"
    assert out["auction"][0]["aggregate"]["boards"] == 1
    assert out["follow"][0]["reason"] == "trial_rows_missing"
