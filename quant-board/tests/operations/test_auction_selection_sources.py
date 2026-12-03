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
    assert ids == [ASS.SOURCE_MANUAL, ASS.SOURCE_PUSH, ASS.SOURCE_OPPORTUNITY,
                   ASS.SOURCE_TOMORROW]
    badges = {s.id: s.badge for s in ASS.active_sources()}
    assert badges == {ASS.SOURCE_MANUAL: "手动", ASS.SOURCE_PUSH: "直播",
                      ASS.SOURCE_OPPORTUNITY: "机会", ASS.SOURCE_TOMORROW: "明"}
    kinds = {s.id: s.kind for s in ASS.active_sources()}
    assert kinds[ASS.SOURCE_MANUAL] == "manual"
    assert all(kinds[s.id] == "auto" for s in ASS.active_sources()
               if s.id != ASS.SOURCE_MANUAL)
    # MBL 门禁标记：手动豁免，三 auto 源受门禁（预登记 2026-12-03 裁决）
    gated = {s.id: s.mbl_gated for s in ASS.active_sources()}
    assert gated[ASS.SOURCE_MANUAL] is False
    assert gated[ASS.SOURCE_PUSH] and gated[ASS.SOURCE_OPPORTUNITY] \
        and gated[ASS.SOURCE_TOMORROW]
    assert ASS.gated_source_ids() == frozenset({
        ASS.SOURCE_PUSH, ASS.SOURCE_OPPORTUNITY, ASS.SOURCE_TOMORROW})


def test_register_duplicate_id_rejected():
    with pytest.raises(ValueError):
        ASS.register(ASS.SelectionSource(
            id=ASS.SOURCE_PUSH, badge="X", kind="auto", collect=lambda *a: ([], {}),
            mbl_gated=True))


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


# ── 明天源 provider ─────────────────────────────────────────────────────

def _topic_doc(day, eid, *, summary=None, summary_fetched=True, event_time=None):
    return {"_id": f"{day}:{eid}", "kind": "kpl_topic_event", "eventId": eid,
            "day": day, "title": f"事件{eid}",
            "eventTime": event_time,
            "summary": summary if summary is not None else [],
            "summaryFetched": summary_fetched}


def test_collect_tomorrow_expands_summary_stocks(db):
    db["kpl_topic_events"].docs = {
        "2026-12-02:2591": _topic_doc(
            "2026-12-02", "2591", event_time="2026-12-02 20:31:05",
            summary=[{"id": "s1", "title": "回购要点", "tName": "机器人",
                      "time": "", "stocks": ["600001", "600002"]},
                     {"id": "s2", "title": "复牌要点", "tName": "机器人",
                      "time": "", "stocks": ["600002", "600001"]}]),
        "2026-12-03:2592": _topic_doc(
            "2026-12-03", "2592", event_time="2026-12-03 06:51:33",
            summary=[{"id": "s3", "title": "算力要点", "tName": "算力",
                      "time": "", "stocks": ["600003"]}]),
        # 期外事件（day > date）不消费；day==date 的事件 09:26 后发布不消费
        "2026-12-04:2593": _topic_doc("2026-12-04", "2593", summary=[]),
        "2026-12-03:2594": _topic_doc(
            "2026-12-03", "2594", event_time="2026-12-03 20:40:00", summary=[]),
    }
    rows, state = ASS._collect_tomorrow(
        db, "2026-12-03", {"prev_dates": ["2026-12-02"]}, None)
    assert state["state"] == "ok"
    assert state["eventN"] == 2 and state["ambiguousSkippedN"] == 1
    assert state["stockAnchorN"] == 5 and state["textAnchorN"] == 0
    # 同 code 首见保留（发布序，事件 2591 的首个要点在先）
    assert [r["code"] for r in rows] == ["600001", "600002", "600003"]
    assert rows[0]["boardHint"] == "机器人"
    assert rows[0]["payload"] == {"title": "事件2591", "ctimeHHMM": "20:31",
                                  "note": "回购要点", "tName": "机器人",
                                  "eventId": "2591", "anchorSrc": "summary"}
    assert rows[2]["payload"]["eventId"] == "2592"


def test_collect_tomorrow_theme_anchor(db):
    """题材映射锚（P2 探针定案）：新题材事件 ThemeID 非空 → theme_stock_mappings
    全量映射（App「题材库」同口径）；首见保留锚序：题材 > 要点 > 正文行首。"""
    db["themes"].docs = {"t1": {"_id": "t1", "id": "219", "name": "量子科技"}}
    db["stock_names"].docs = {"s1": {"code": "601869", "name": "长飞光纤"}}
    db["theme_stock_mappings"].docs = {
        "m1": {"_id": "m1", "themeId": "219", "stockCode": "603232",
               "stockReason": "公司与国内多所大学就抗量子密码开展研发合作",
               "stockTags": [{"Name": "抗量子密码"}]},
        "m2": {"_id": "m2", "themeId": "219", "stockCode": "000555",
               "stockReason": "量子通信网络建设", "stockTags": [{"Name": "应用"}]},
        "m3": {"_id": "m3", "themeId": "219", "stockCode": "idx001"}}   # 非数字剔
    db["kpl_topic_events"].docs = {
        "2026-12-02:2592": {**_topic_doc(
            "2026-12-02", "2592", event_time="2026-12-02 20:41:20",
            summary=[], summary_fetched=True),
            "themeID": "219", "content": "全筑股份：复牌公告。"},   # 文本锚同 code 不在映射
        "2026-12-02:2591": {**_topic_doc(
            "2026-12-02", "2591", event_time="2026-12-02 18:00:00",
            summary=[], summary_fetched=True),
            "content": "长飞光纤：4天3板。"}}   # 公告类事件无 themeID
    rows, state = ASS._collect_tomorrow(
        db, "2026-12-03", {"prev_dates": ["2026-12-02"]}, None)
    assert state["themeIdN"] == 1 and state["themeAnchorN"] == 2
    assert state["textAnchorN"] == 1
    # 发布序（day,eventId 升序）跨事件首见保留：2591 先于 2592，
    # 长飞光纤（2591 文本锚）在前，2592 题材映射锚在后
    assert [r["code"] for r in rows] == ["601869", "603232", "000555"]
    assert rows[0]["payload"]["anchorSrc"] == "content_line"
    assert rows[1]["boardHint"] == "量子科技"
    assert rows[1]["payload"]["anchorSrc"] == "theme_mapping"
    assert rows[1]["payload"]["tags"] == ["抗量子密码"]
    assert rows[1]["payload"]["themeId"] == "219"
    assert rows[1]["payload"]["note"].startswith("公司与国内多所大学")


def test_collect_tomorrow_event_order_independent(db):
    """发布序排序（review major-1）：落库顺序（natural order）不影响跨事件
    首见保留的胜出行（payload 随最早发布者，不随落库序漂移）。"""
    db["themes"].docs = {"t1": {"_id": "t1", "id": "219", "name": "量子科技"}}
    db["stock_names"].docs = {"s1": {"code": "601869", "name": "长飞光纤"}}
    db["theme_stock_mappings"].docs = {
        "m1": {"_id": "m1", "themeId": "219", "stockCode": "601869",
               "stockReason": "量子科技成分股", "stockTags": []}}
    # 落库顺序 2592 → 2591（新→旧，同真库 natural order 方向）
    db["kpl_topic_events"].docs = {
        "2026-12-02:2592": {**_topic_doc(
            "2026-12-02", "2592", event_time="2026-12-02 20:41:20",
            summary=[], summary_fetched=True), "themeID": "219"},
        "2026-12-02:2591": {**_topic_doc(
            "2026-12-02", "2591", event_time="2026-12-02 18:00:00",
            summary=[], summary_fetched=True),
            "content": "长飞光纤：4天3板。"}}
    rows, _ = ASS._collect_tomorrow(
        db, "2026-12-03", {"prev_dates": ["2026-12-02"]}, None)
    assert len(rows) == 1
    # 发布序 2591 先行 → 文本锚胜出，题材映射锚不占坑
    assert rows[0]["payload"]["anchorSrc"] == "content_line"
    assert rows[0]["payload"]["note"] == "长飞光纤：4天3板。"


def test_collect_tomorrow_sub_read_error_disclosed(db):
    """子读失败留痕（review major-2）：stock_names 读失败 → 文本锚缺席但
    subReadErrors 结构化归因，与「真无数据」可区分。"""

    class _BoomCol:
        def find(self, *a, **k):
            raise RuntimeError("boom")

    db._cols["stock_names"] = _BoomCol()
    db["kpl_topic_events"].docs = {
        "2026-12-02:2591": {**_topic_doc(
            "2026-12-02", "2591", event_time="2026-12-02 18:00:00",
            summary=[], summary_fetched=True),
            "content": "长飞光纤：4天3板。"}}
    rows, state = ASS._collect_tomorrow(
        db, "2026-12-03", {"prev_dates": ["2026-12-02"]}, None)
    assert rows == []
    assert state["textAnchorN"] == 0
    assert any(e.startswith("stock_names:") for e in state.get("subReadErrors", []))


def test_collect_tomorrow_text_anchor_line_prefix(db):
    """文本锚（2026-12-03 探针定案）：公告要点 digest 行首个股名匹配韭研股名字典；
    结构化 summary 锚缺席时文本锚独立供人群。"""
    db["stock_names"].docs = {
        "s1": {"code": "603030", "name": "全筑股份"},
        "s2": {"code": "600001", "name": "甲股"},
        "s3": {"code": "600002", "name": "甲股股份"},   # 最长名优先防短名截胡
        "s4": {"code": "600999", "name": "歧义股"},
        "s5": {"code": "600998", "name": "歧义股"},      # 同名多码 → 名字剔除披露
        "s6": {"code": "601857", "name": "中国石油"}}
    db["kpl_topic_events"].docs = {
        "2026-12-02:1": {**_topic_doc(
            "2026-12-02", "1", event_time="2026-12-02 18:41:25",
            summary=[], summary_fetched=True),
            "content": "【异动相关】\n全筑股份：10天8板，30日公司公布异动公告。\n"
                       "甲股股份：2次异动公告，公司人工职能全流程完善。\n"
                       "歧义股：同名多码不猜，整行缺席。\n"
                       "中国石油和化学工业联合会公告：机构名前缀不命中（中国石油在典）。\n"
                       "12月2日，国务院国资委公告：无个股名前缀不命中。\n"}}
    rows, state = ASS._collect_tomorrow(
        db, "2026-12-03", {"prev_dates": ["2026-12-02"]}, None)
    assert state["state"] == "ok" and state["textAnchorN"] == 2
    assert state["ambiguousNamesN"] == 1
    assert [r["code"] for r in rows] == ["603030", "600002"]
    assert rows[0]["name"] == "全筑股份" and rows[0]["boardHint"] is None
    assert rows[0]["payload"]["anchorSrc"] == "content_line"
    assert rows[0]["payload"]["note"].startswith("全筑股份：10天8板")
    assert rows[1]["name"] == "甲股股份"   # longest-prefix：非「甲股」600001


def test_collect_tomorrow_absent_states(db):
    # 无事件
    rows, state = ASS._collect_tomorrow(db, "2026-12-03", {"prev_dates": ["2026-12-02"]}, None)
    assert state["state"] == "absent" and state["reason"] == "no_topic_events"
    # 事件在场但要点未拉（summary_missing）
    db["kpl_topic_events"].docs = {
        "2026-12-02:1": _topic_doc("2026-12-02", "1", summary_fetched=False)}
    rows, state = ASS._collect_tomorrow(db, "2026-12-03", {"prev_dates": ["2026-12-02"]}, None)
    assert state["state"] == "absent" and state["reason"] == "summary_missing"
    assert state["summaryMissingN"] == 1
    # 事件+要点在场但无个股（no_topic_stocks）
    db["kpl_topic_events"].docs = {
        "2026-12-02:1": _topic_doc("2026-12-02", "1", summary=[])}
    rows, state = ASS._collect_tomorrow(db, "2026-12-03", {"prev_dates": ["2026-12-02"]}, None)
    assert state["state"] == "absent" and state["reason"] == "no_topic_stocks"


def test_collect_tomorrow_weekend_window_covers_monday(db):
    """周一消费窗=前一交易日（周五）起：周末期号不漏。"""
    db["kpl_topic_events"].docs = {
        "2026-12-05:1": _topic_doc(
            "2026-12-05", "1", summary=[{"id": "s", "title": "周末要点", "tName": "消费",
                                         "time": "", "stocks": ["600011"]}]),
        "2026-12-06:2": _topic_doc(
            "2026-12-06", "2", summary=[{"id": "s", "title": "周日要点", "tName": "消费",
                                         "time": "", "stocks": ["600012"]}])}
    # 2026-12-07 是周一；prev_dates 尾=2026-12-04（周五）
    rows, state = ASS._collect_tomorrow(db, "2026-12-07",
                                        {"prev_dates": ["2026-12-03", "2026-12-04"]}, None)
    assert state["state"] == "ok"
    assert [r["code"] for r in rows] == ["600011", "600012"]
