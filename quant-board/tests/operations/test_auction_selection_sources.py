# -*- coding: utf-8 -*-
"""选股源注册表单测（三源并集 / 主来源优先级 / manual kind 语义 / picks 存取）。"""
import pytest

from backend.operations import auction_selection_sources as ASS


class FakeCol:
    def __init__(self):
        self.docs = {}

    def find_one(self, q, *a, **k):
        return self.docs.get(q.get("_id"))

    def update_one(self, q, upd, upsert=False):
        _id = q.get("_id")
        cur = self.docs.setdefault(_id, {"_id": _id})
        sets = upd.get("$set") or {}
        cur.update(sets)

    def find(self, q=None, *a, **k):
        return list(self.docs.values())


class FakeDb:
    def __init__(self):
        self._cols = {}

    def __getitem__(self, name):
        return self._cols.setdefault(name, FakeCol())


@pytest.fixture()
def db():
    return FakeDb()


# ── 注册表合同 ──────────────────────────────────────────────────────────

def test_registry_three_sources_in_priority_order():
    ids = [s.id for s in ASS.active_sources()]
    assert ids == [ASS.SOURCE_MANUAL, ASS.SOURCE_PUSH, ASS.SOURCE_OPPORTUNITY]
    badges = {s.id: s.badge for s in ASS.active_sources()}
    assert badges == {ASS.SOURCE_MANUAL: "手动", ASS.SOURCE_PUSH: "直播",
                      ASS.SOURCE_OPPORTUNITY: "机会"}
    kinds = {s.id: s.kind for s in ASS.active_sources()}
    assert kinds[ASS.SOURCE_MANUAL] == "manual"
    assert kinds[ASS.SOURCE_PUSH] == "auto"
    assert kinds[ASS.SOURCE_OPPORTUNITY] == "auto"


def test_register_duplicate_id_rejected():
    with pytest.raises(ValueError):
        ASS.register(ASS.SelectionSource(
            id=ASS.SOURCE_PUSH, badge="X", kind="auto", collect=lambda *a: ([], {})))


def test_source_meta_contains_historical_badges():
    meta = ASS.source_meta()
    assert meta["historical"][ASS.SOURCE_TRIAL_STRENGTH]["badge"] == "试盘强度"
    assert meta["historical"][ASS.SOURCE_JIUYAN_DRAGON]["badge"] == "龙序"
    assert meta["sources"][ASS.SOURCE_MANUAL]["order"] == 0


# ── primary_source ──────────────────────────────────────────────────────

def test_primary_source_priority_registry_then_historical():
    assert ASS.primary_source(["manual_pick", "auction_push"]) == "manual_pick"
    assert ASS.primary_source(["auction_push", "preopen_opportunity"]) == "auction_push"
    # 历史档源殿后（登记源优先）：push+trial 双源重叠档主来源=直播（预登记优先级）
    assert ASS.primary_source(["auction_push", "auction_trial_strength"]) \
        == "auction_push"
    assert ASS.primary_source(["auction_trial_strength"]) == "auction_trial_strength"
    assert ASS.primary_source(["auction_push", "jiuyan_dragon_t1"]) == "auction_push"
    assert ASS.primary_source(["jiuyan_dragon_t1"]) == "jiuyan_dragon_t1"


def test_primary_source_empty_falls_back_push():
    assert ASS.primary_source(None) == "auction_push"
    assert ASS.primary_source([]) == "auction_push"
    assert ASS.primary_source(["unknown_src"]) == "auction_push"


# ── collect_population 并集 ─────────────────────────────────────────────

def test_collect_population_merges_multi_source_rows(db):
    ASS._collect_push.__module__  # sanity import
    import backend.services.kpl_live_archive as arc
    db["kpl_live_daily"].docs["2026-12-01"] = {
        "_id": "2026-12-01",
        "auctionPush": {"stocks": [
            {"code": "600001", "name": "甲股", "pct": 5.1, "board": "机器人"},
            {"code": "600002", "name": "乙股", "pct": 2.0, "board": "算力"}],
            "parseState": {"entryN": 1}}}
    db["kpl_article"].docs["a1"] = {
        "createTime": 1796000000, "title": "机会文",
        "ctimeHHMM": "08:31", "msgId": "a1",
        "contentHtml": '<p><a onclick="kplarticle.redirect(1, \'9\',\'算力\')">【算力】</a>'
                       '算力消息段</p>'
                       '<p><a data-id="600002" data-name="乙股">乙股</a>，算力服务器</p>'}
    from backend.operations.kpl_article_store import article_window_epochs
    s, e = article_window_epochs("2026-12-01")
    db["kpl_article"].docs["a1"]["createTime"] = (s + e) // 2
    rows, states = ASS.collect_population(db, "2026-12-01", ctx={"dry_run": True})
    by = {r["code"]: r for r in rows}
    assert set(by) == {"600001", "600002"}
    assert by["600001"]["selectionSources"] == ["auction_push"]
    # 乙股多源：直播 + 机会（登记序），hints/sources 按源 id 分键
    assert by["600002"]["selectionSources"] == ["auction_push", "preopen_opportunity"]
    assert by["600002"]["hints"]["preopen_opportunity"] == "算力"
    assert by["600002"]["sources"]["auction_push"]["pct"] == 2.0
    assert states["auction_push"]["state"] == "ok"
    assert states["preopen_opportunity"]["state"] == "ok"
    # manual 源 codes 未给出 → skipped 不入人群
    assert states["manual_pick"]["state"] == "skipped_manual_only"


def test_collect_population_codes_filter_and_manual_kind(db):
    db["kpl_live_daily"].docs["d"] = {
        "_id": "d", "auctionPush": {"stocks": [
            {"code": "600001", "name": "甲股", "board": "机器人"}], "parseState": {}}}
    rows, states = ASS.collect_population(db, "d", ctx={"dry_run": True},
                                          codes={"600001", "600999"})
    assert [r["code"] for r in rows] == ["600001"]
    # codes 给出 → manual 源参与（无 picks → no_picks，不报错）
    assert states["manual_pick"]["state"] == "no_picks"


def test_collect_population_provider_exception_folded(db, monkeypatch):
    def boom(db, date, ctx, codes):
        raise RuntimeError("boom")
    monkeypatch.setitem(ASS.__dict__, "_REGISTRY", [
        ASS.SelectionSource(id="src_bad", badge="坏", kind="auto", collect=boom),
        ASS.SelectionSource(id="src_ok", badge="好", kind="auto",
                            collect=lambda db, d, c, k: (
                                [{"code": "600001", "name": "甲", "boardHint": None,
                                  "payload": {}, "last_amount": None}], {"state": "ok"})),
    ])
    rows, states = ASS.collect_population(db, "d", ctx={})
    assert [r["code"] for r in rows] == ["600001"]
    assert states["src_bad"]["state"] == "collect_failed:RuntimeError"
    assert states["src_ok"]["state"] == "ok"


# ── 手动源 provider ─────────────────────────────────────────────────────

def test_manual_provider_not_in_trial_disclosed(db):
    db[ASS.PICKS_COLLECTION].docs["d"] = {
        "_id": "d", "picks": [{"code": "600001", "name": "甲股", "pickedAt": "t1"},
                              {"code": "600999", "name": "外股", "pickedAt": "t2"}]}
    rows, state = ASS._collect_manual(db, "d", {"trial_rows": {
        "600001": {"bk_name": "机器人", "last_amount": 3.0e7}}}, None)
    assert [r["code"] for r in rows] == ["600001"]
    assert rows[0]["boardHint"] == "机器人"
    assert rows[0]["last_amount"] == 3.0e7
    assert state["notInTrial"] == ["600999"]


# ── picks 存取 ──────────────────────────────────────────────────────────

def test_add_and_remove_picks_idempotent(db):
    r1 = ASS.add_picks(db, "d", [{"code": "600001", "name": "甲股"}])
    assert r1 == {"added": 1, "pickN": 1}
    r2 = ASS.add_picks(db, "d", [{"code": "600001", "name": "甲股"},
                                 {"code": "sz600002", "name": "乙股"}])
    assert r2 == {"added": 1, "pickN": 2}
    picks = ASS.load_picks(db, "d")
    assert [p["code"] for p in picks] == ["600001", "600002"]
    r3 = ASS.remove_picks(db, "d", {"600001"})
    assert r3 == {"removed": 1, "pickN": 1}
    assert [p["code"] for p in ASS.load_picks(db, "d")] == ["600002"]


def test_source_chips_registry_order_badges(db):
    db["kpl_live_daily"].docs["d"] = {
        "_id": "d", "auctionPush": {"stocks": [
            {"code": "600001", "name": "甲股", "board": "机器人"}], "parseState": {}}}
    ASS.add_picks(db, "d", [{"code": "600001", "name": "甲股"},
                            {"code": "600002", "name": "乙股"}])
    chips = ASS.source_chips(db, "d", ["600001", "600002", "600003"])
    assert chips == {"600001": ["手动", "直播"], "600002": ["手动"]}
